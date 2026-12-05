"""Run real practice_score.c + page decoder with host-only network/heap/hash stubs.
Requires an existing C11 compiler and pthreads (Linux/macOS or compatible host).
No IDF, downloads, installations, or source instrumentation. --cc selects compiler.
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile

HARNESS = r'''
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include "practice_score.c"

static atomic_bool entered, resume_download;
static bool pause_download, fail_download;
static int requests;
static int64_t clock_us;
static unsigned char response_id = 0x11;
static practice_target_group_t output[PRACTICE_SCORE_MAX_GROUPS];
static pthread_mutex_t gate = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t condition = PTHREAD_COND_INITIALIZER;

void *heap_caps_malloc(size_t n, int caps) { (void)caps; return calloc(1, n); }
int64_t esp_timer_get_time(void) { return clock_us; }
bool ota_update_busy(void) { return false; }
int esp_http_client_cleanup(void *p) { (void)p; return 0; }
int mbedtls_sha256(const unsigned char *p, size_t n, unsigned char out[32], int x)
{ (void)p; (void)n; (void)x; memset(out, 0, 32); return 0; }
static void put16(unsigned char *p, unsigned n) { p[0] = n; p[1] = n >> 8; }
int cloud_client_request_reuse(void **connection, int method, const char *path,
                              const char *token, const char *body, char *response, size_t capacity)
{
    unsigned page, offset, count, i;
    unsigned char *p = (unsigned char *)response;
    (void)method; (void)token; (void)body; (void)capacity;
    *connection = (void *)1;
    requests++;
    assert(sscanf(path, "/api/v1/device/practice/targets?page=%u", &page) == 1);
    if (pause_download && page == 1)
    {
        pthread_mutex_lock(&gate);
        atomic_store(&entered, true);
        pthread_cond_broadcast(&condition);
        while (!atomic_load(&resume_download)) pthread_cond_wait(&condition, &gate);
        pthread_mutex_unlock(&gate);
    }
    if (fail_download) return 503;
    offset = page * PRACTICE_PAGE_MAX_RECORDS;
    count = PRACTICE_SCORE_MAX_GROUPS - offset;
    if (count > PRACTICE_PAGE_MAX_RECORDS) count = PRACTICE_PAGE_MAX_RECORDS;
    memcpy(p, "PTG1", 4);
    put16(p + 4, offset); put16(p + 6, count);
    put16(p + 8, PRACTICE_SCORE_MAX_GROUPS);
    put16(p + 10, (PRACTICE_SCORE_MAX_GROUPS + 255) / 256);
    memset(p + 12, response_id, 32);
    for (i = 0; i < count; i++)
    {
        unsigned char *r = p + 76 + i * 25;
        unsigned time = offset + i + 1;
        r[0] = time; r[1] = time >> 8;
        r[8] = 1; r[9] = 60;
    }
    return 200;
}
static void assign(unsigned char id)
{
    char text[65]; unsigned i;
    for (i = 0; i < 32; i++) snprintf(text + i * 2, 3, "%02x", id);
    practice_score_note_assignment(text, PRACTICE_SCORE_MAX_GROUPS, 12);
}
static void *download(void *unused) { (void)unused; practice_score_round("token"); return NULL; }
static void complete_copy(void)
{
    uint16_t count = 0; unsigned i;
    assert(practice_score_copy(output, PRACTICE_SCORE_MAX_GROUPS, &count));
    assert(count == PRACTICE_SCORE_MAX_GROUPS);
    for (i = 0; i < count; i++)
    {
        assert(output[i].original_score_us == i + 1);
        assert(output[i].count == 1 && output[i].pitches[0] == 60);
    }
}
int main(void)
{
    pthread_t thread; uint16_t count = 42; unsigned i; int before;
    assert(!practice_score_copy(output, PRACTICE_SCORE_MAX_GROUPS, &count) && count == 0);
    assert(!practice_score_copy(NULL, 1, &count));
    assert(!practice_score_copy(output, 1, NULL));
    assign(0x11);
    /* Hold the REAL ownership flag: contention must not schedule failure backoff. */
    assert(!atomic_flag_test_and_set(&s_owner));
    practice_score_round("token");
    assert(requests == 0 && s_retry_at_us == 0 && s_have_wanted);
    atomic_flag_clear(&s_owner);
    pause_download = true;
    assert(pthread_create(&thread, NULL, download, NULL) == 0);
    pthread_mutex_lock(&gate);
    while (!atomic_load(&entered)) pthread_cond_wait(&condition, &gate);
    pthread_mutex_unlock(&gate);
    /* Writer is paused AFTER the first real page was decoded; no half-score escapes.
       A blocking copy deadlocks here and the runner's process timeout fails the test. */
    for (i = 0; i < 10000; i++)
    {
        count = 42;
        assert(!practice_score_copy(output, PRACTICE_SCORE_MAX_GROUPS, &count) && count == 0);
    }
    pthread_mutex_lock(&gate);
    atomic_store(&resume_download, true); pthread_cond_broadcast(&condition);
    pthread_mutex_unlock(&gate);
    assert(pthread_join(thread, NULL) == 0);
    pause_download = false;
    complete_copy();
    assert(!practice_score_copy(output, PRACTICE_SCORE_MAX_GROUPS - 1, &count) && count == 0);
    assert(!practice_score_copy(output, 0, &count));
    complete_copy();
    practice_score_note_none(); complete_copy();
    assign(0x22);
    assert(!practice_score_copy(output, PRACTICE_SCORE_MAX_GROUPS, &count));
    /* Valid complete pages, but wrong assignment ID: reject, release, back off. */
    practice_score_round("token");
    assert(!practice_score_copy(output, PRACTICE_SCORE_MAX_GROUPS, &count));
    assert(!atomic_flag_test_and_set(&s_owner)); atomic_flag_clear(&s_owner);
    assert(s_retry_at_us > 0);
    before = requests; practice_score_round("token"); assert(requests == before);
    clock_us = s_retry_at_us; fail_download = true;
    practice_score_round("token");
    assert(!atomic_flag_test_and_set(&s_owner)); atomic_flag_clear(&s_owner);
    assert(!practice_score_copy(output, PRACTICE_SCORE_MAX_GROUPS, &count));
    clock_us = s_retry_at_us; fail_download = false; response_id = 0x22;
    practice_score_round("token"); complete_copy();
    assert(s_retry_at_us == 0 && s_retry_backoff_us == 0);
    free(s_groups); free(s_page);
    puts("PASS real score handoff: full/capacity/empty/busy/partial/retry/failure/wanted/none");
    return 0;
}
'''


def run(root, cc):
    compiler = shutil.which(cc)
    if compiler is None:
        raise SystemExit(f"PENDING_EVIDENCE: existing compiler {cc!r} not found; run on a pthread host")
    with tempfile.TemporaryDirectory(prefix="piano-score-handoff-") as temporary:
        work = Path(temporary)
        # Copy unchanged real sources so quoted platform headers can be stubbed locally.
        for name in ("practice_score.c", "practice_score.h"):
            shutil.copyfile(root / "firmware/main" / name, work / name)
        for name in ("practice_score_page.c", "practice_score_page.h", "practice_session.h", "midi_packet.h"):
            candidates = [root / "firmware/main" / name, root / "firmware/experimental" / name]
            shutil.copyfile(next(p for p in candidates if p.exists()), work / name)
        headers = {
            "cloud_client.h": '#pragma once\n#include <stddef.h>\n#include "esp_http_client.h"\nint cloud_client_request_reuse(void **, int, const char *, const char *, const char *, char *, size_t);\n',
            "esp_http_client.h": '#pragma once\ntypedef void *esp_http_client_handle_t;\n#define HTTP_METHOD_GET 0\nint esp_http_client_cleanup(void *);\n',
            "esp_heap_caps.h": '#include <stddef.h>\n#define MALLOC_CAP_SPIRAM 1\nvoid *heap_caps_malloc(size_t, int);\n',
            "esp_timer.h": '#include <stdint.h>\nint64_t esp_timer_get_time(void);\n',
            "ota_update.h": '#include <stdbool.h>\nbool ota_update_busy(void);\n',
            "esp_log.h": '#include <stdio.h>\n#define ESP_LOGI(tag, ...) do { (void)(tag); if (0) printf(__VA_ARGS__); } while (0)\n#define ESP_LOGE ESP_LOGI\n#define ESP_LOGW ESP_LOGI\n',
            "mbedtls/sha256.h": '#include <stddef.h>\nint mbedtls_sha256(const unsigned char *, size_t, unsigned char [32], int);\n',
        }
        for name, text in headers.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (work / "test.c").write_text(HARNESS, encoding="utf-8")
        exe = work / "handoff-test"
        subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pthread",
                        "-I" + str(work), str(work / "test.c"),
                        str(work / "practice_score_page.c"), "-o", str(exe)], check=True, timeout=60)
        subprocess.run([str(exe)], check=True, timeout=20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    run(args.root.resolve(), args.cc)
