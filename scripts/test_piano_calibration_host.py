"""Compile real calibration/mapping C with temporary transactional NVS stubs.

Run with --root /path/to/repo --cc gcc (or clang). No ESP device or NVS I/O.
Each scenario starts in a fresh process to isolate production static state.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]

STUB = r'''
#ifndef CALIBRATION_HOST_NVS_H
#define CALIBRATION_HOST_NVS_H
#include <stddef.h>
#include <stdint.h>
typedef int esp_err_t;
typedef unsigned nvs_handle_t;
typedef enum { NVS_READONLY, NVS_READWRITE } nvs_open_mode_t;
#define ESP_OK 0
#define ESP_ERR_NVS_NOT_FOUND 17
esp_err_t nvs_open(const char *, nvs_open_mode_t, nvs_handle_t *);
esp_err_t nvs_get_blob(nvs_handle_t, const char *, void *, size_t *);
esp_err_t nvs_set_blob(nvs_handle_t, const char *, const void *, size_t);
esp_err_t nvs_commit(nvs_handle_t);
void nvs_close(nvs_handle_t);
#endif
'''

HARNESS = r'''
#include "piano_calibration.h"
#include "nvs.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* The persisted v1 wire layout, not a replacement calibration implementation. */
typedef struct {
    uint32_t version;
    piano_key_calibration_t config;
} saved_t;
static saved_t durable, staged;
static bool exists, opened, pending;
static nvs_open_mode_t mode;
static int opens, gets, sets, commits, closes;
static int fail_open, fail_set, fail_commit;

enum { OPEN_ERROR = 31, SET_ERROR = 32, COMMIT_ERROR = 33 };

esp_err_t nvs_open(const char *name, nvs_open_mode_t requested, nvs_handle_t *handle)
{
    assert(strcmp(name, "piano_geometry") == 0 && !opened);
    opens++;
    if (fail_open) return OPEN_ERROR;
    if (requested == NVS_READONLY && !exists) return ESP_ERR_NVS_NOT_FOUND;
    opened = true;
    pending = false;
    mode = requested;
    *handle = 7;
    return ESP_OK;
}
esp_err_t nvs_get_blob(nvs_handle_t handle, const char *key, void *out, size_t *size)
{
    assert(opened && handle == 7 && strcmp(key, "calibration") == 0);
    gets++;
    if (!exists) return ESP_ERR_NVS_NOT_FOUND;
    assert(*size >= sizeof(durable));
    memcpy(out, &durable, sizeof(durable));
    *size = sizeof(durable);
    return ESP_OK;
}
esp_err_t nvs_set_blob(nvs_handle_t handle, const char *key, const void *data, size_t size)
{
    assert(opened && handle == 7 && mode == NVS_READWRITE);
    assert(strcmp(key, "calibration") == 0 && size == sizeof(staged));
    sets++;
    if (fail_set) return SET_ERROR;
    memcpy(&staged, data, size);
    assert(staged.version == 1);
    pending = true;
    return ESP_OK;
}
esp_err_t nvs_commit(nvs_handle_t handle)
{
    assert(opened && handle == 7 && mode == NVS_READWRITE && pending);
    commits++;
    if (fail_commit) return COMMIT_ERROR;
    durable = staged;
    exists = true;
    pending = false;
    return ESP_OK;
}
void nvs_close(nvs_handle_t handle)
{
    assert(opened && handle == 7);
    closes++;
    opened = false;
    pending = false;
}

static piano_key_calibration_t config(unsigned index)
{
    piano_key_calibration_t value = {0};
    value.anchors[0] = index == 0 ? 3.0f : (index == 1 ? 172.0f : 10.0f);
    value.anchors[1] = index == 0 ? 80.0f : (index == 1 ? 95.0f : 86.0f);
    value.anchors[2] = index == 0 ? 171.0f : (index == 1 ? 4.0f : 165.0f);
    value.width = index == 1 ? 4 : 3;
    return value;
}

/* Observe every single key and an all-held chord in both orientations. */
static void expect_mapping(const piano_key_calibration_t *expected)
{
    float centres[88];
    bool held[88];
    int16_t actual[176], wanted[176];
    assert(piano_key_mapping_calibrated() == (expected != NULL));
    for (unsigned direction = 0; direction < 2; ++direction) {
        if (expected) assert(piano_key_centres(expected, centres));
        else piano_nominal_centres(direction != 0, centres);
        for (unsigned key = 0; key <= 88; ++key) {
            memset(held, 0, sizeof(held));
            if (key < 88) held[key] = true;
            else for (unsigned i = 0; i < 88; ++i) held[i] = true;
            piano_key_owners(centres, expected ? expected->width : 0, held, wanted);
            piano_key_mapping_owners(held, direction != 0, actual);
            assert(memcmp(actual, wanted, sizeof(actual)) == 0);
        }
    }
}
static int io_count(void) { return opens + gets + sets + commits + closes; }
static void expect_config_equal(const piano_key_calibration_t *a,
                                const piano_key_calibration_t *b)
{
    assert(memcmp(a->anchors, b->anchors, sizeof(a->anchors)) == 0);
    assert(memcmp(a->offsets, b->offsets, sizeof(a->offsets)) == 0);
    assert(a->width == b->width);
}
static void expect_preview(const piano_key_calibration_t *candidate)
{
    int before = io_count();
    assert(piano_calibration_preview(candidate));
    assert(piano_calibration_preview_active());
    expect_mapping(candidate);
    assert(io_count() == before && "preview must not access NVS");
}
static void expect_end(const piano_key_calibration_t *expected)
{
    int before = io_count();
    piano_calibration_preview_end();
    assert(!piano_calibration_preview_active());
    expect_mapping(expected);
    piano_calibration_preview_end();
    expect_mapping(expected);
    assert(io_count() == before && "ending preview must restore memory, not NVS");
}
static void reject_invalid(const piano_key_calibration_t *expected, bool active)
{
    piano_key_calibration_t bad = config(1);
    int before = io_count();
    for (unsigned i = 0; i < 5; ++i) {
        bad = config(1);
        if (i == 1) bad.width = 2;
        if (i == 2) bad.anchors[1] = bad.anchors[0];
        if (i == 3) bad.offsets[40] = NAN;
        if (i == 4) bad.offsets[0] = 1000.0f;
        assert(!piano_calibration_preview(i == 0 ? NULL : &bad));
        assert(piano_calibration_preview_active() == active);
        expect_mapping(expected);
        assert(!piano_calibration_apply(i == 0 ? NULL : &bad));
        assert(piano_calibration_preview_active() == active);
        expect_mapping(expected);
    }
    assert(io_count() == before);
}
int main(int argc, char **argv)
{
    assert(argc == 3);
    bool saved = atoi(argv[1]) != 0;
    int failure = atoi(argv[2]);
    piano_key_calibration_t original = config(0), preview = config(1), next = config(2);
    const piano_key_calibration_t *baseline = saved ? &original : NULL;
    if (saved) {
        durable.version = 1;
        durable.config = original;
        exists = true;
    }
    piano_calibration_load();
    assert(!opened && !piano_calibration_preview_active());
    expect_mapping(baseline);
    reject_invalid(baseline, false);
    expect_end(baseline);
    expect_preview(&preview);
    reject_invalid(&preview, true);
    expect_end(baseline);
    expect_preview(&preview);
    expect_preview(&next);
    expect_preview(&preview);
    expect_end(baseline);
    expect_preview(&preview);

    int old_opens = opens, old_sets = sets, old_commits = commits, old_closes = closes;
    saved_t old_durable = durable;
    fail_open = failure == 1;
    fail_set = failure == 2;
    fail_commit = failure == 3;
    bool applied = piano_calibration_apply(&next);
    assert(opens == old_opens + 1);
    assert(sets == old_sets + (failure == 1 ? 0 : 1));
    assert(commits == old_commits + (failure == 1 || failure == 2 ? 0 : 1));
    assert(closes == old_closes + (failure == 1 ? 0 : 1));
    assert(!opened);
    if (failure) {
        assert(!applied && piano_calibration_preview_active());
        expect_mapping(&preview);
        assert(exists == saved);
        assert(memcmp(&durable, &old_durable, sizeof(durable)) == 0);
        /* Keep injected failure enabled: restoring must not try to read NVS. */
        expect_end(baseline);
        fail_open = fail_set = fail_commit = 0;
        expect_preview(&preview);
        assert(piano_calibration_apply(&next));
    } else assert(applied);
    assert(!piano_calibration_preview_active() && exists && durable.version == 1);
    expect_config_equal(&durable.config, &next);
    expect_mapping(&next);
    expect_end(&next); /* A successful apply must not resurrect the old baseline. */
    expect_preview(&original);
    expect_end(&next); /* Subsequent previews restore the updated saved shadow. */
    piano_key_mapping_clear();
    piano_calibration_load();
    expect_mapping(&next);
    assert(!piano_calibration_preview_active() && !opened);
    printf("calibration: saved=%d failure=%d passed\n", saved, failure);
    return 0;
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT,
                        help='Repository root (default: parent of scripts)')
    parser.add_argument('--cc', default='gcc', help='Host C compiler executable or path')
    args = parser.parse_args()
    root = args.root.resolve()
    with tempfile.TemporaryDirectory(prefix='piano-calibration-host-') as temp:
        work = Path(temp)
        (work / 'nvs.h').write_text(STUB, encoding='utf-8')
        (work / 'test.c').write_text(HARNESS, encoding='utf-8')
        exe = work / 'calibration-test.exe'
        subprocess.run([
            args.cc, '-std=c11', '-Wall', '-Wextra', '-Werror',
            '-I' + str(work), '-I' + str(root / 'firmware/main'),
            '-I' + str(root / 'firmware/experimental'),
            str(root / 'firmware/main/piano_calibration.c'),
            str(root / 'firmware/experimental/piano_key_mapping.c'),
            str(work / 'test.c'), '-lm', '-o', str(exe),
        ], check=True, timeout=60)
        for saved in (0, 1):
            for failure in range(4):
                subprocess.run([str(exe), str(saved), str(failure)],
                               check=True, timeout=30)
    print('Calibration preview/NVS: all 8 isolated scenarios passed')


if __name__ == '__main__':
    main()
