"""Exercise the real quality command parser with cJSON; no device operations."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def run(root, cjson):
    root, cjson = Path(root).resolve(), Path(cjson).resolve()
    source = (root / 'firmware/main/quality_link.c').read_text(encoding='utf-8')
    parser = source[source.index('static void quality_link_apply('):source.index('static void quality_link_task(')]
    header = (root / 'firmware/main/quality_link.h').read_text(encoding='utf-8')
    declarations = header[header.index('#define QUALITY_LINK_SESSION_MAX'):header.index('// 启动通道任务')]
    preamble = r'''
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "cJSON.h"
#include "quality_check.h"
#include "piano_key_geometry.h"
#define portMAX_DELAY 0
#define xSemaphoreTake(a,b) ((void)0)
#define xSemaphoreGive(a) ((void)0)
'''
    harness = r'''
static uint64_t now = 1000000, s_lease_until_us;
static char s_boot_id[17] = "boot1", s_session_id[QUALITY_LINK_SESSION_MAX];
static bool s_pending_valid;
static quality_link_command_t s_pending;
static int64_t esp_timer_get_time(void) { return now; }
'''
    tests = r'''
static void locate(const char *notes)
{
    char json[1024];
    snprintf(json, sizeof(json), "{\"protocol\":1,\"boot_id\":\"boot1\",\"session_id\":\"s1\",\"lease_ms\":3000,\"command\":{\"id\":1,\"action\":\"mode\",\"mode\":\"locate\",\"color\":[12,12,12],\"session_id\":\"s1\",\"targets\":[%s]}}", notes);
    quality_link_apply(json, now);
}
static void calibrate(unsigned width)
{
    char json[2048];
    unsigned i;
    size_t used = (size_t)snprintf(json, sizeof(json), "{\"protocol\":1,\"boot_id\":\"boot1\",\"session_id\":\"s1\",\"lease_ms\":3000,\"command\":{\"id\":2,\"action\":\"calibrate\",\"mode\":\"off\",\"color\":[0,0,0],\"session_id\":\"s1\",\"calibration\":{\"anchors\":[175,95,0],\"width\":%u,\"offsets\":[", width);
    for (i = 0; i < 88; i++)
        used += (size_t)snprintf(json + used, sizeof(json) - used, "%s0", i ? "," : "");
    snprintf(json + used, sizeof(json) - used, "]}}}");
    quality_link_apply(json, now);
}
int main(void)
{
    unsigned i;
    const char *start = "{\"protocol\":1,\"boot_id\":\"boot1\",\"session_id\":\"s1\",\"lease_ms\":3000,\"command\":{\"id\":1,\"action\":\"start\",\"mode\":\"off\",\"color\":[0,0,0],\"session_id\":\"s1\"}}";
    quality_link_apply(start, 500000);
    assert(s_pending_valid && s_lease_until_us == 3500000);
    now = 4000000;
    quality_link_apply(start, 500000);
    assert(!s_pending_valid && s_lease_until_us <= now);
    quality_link_apply("{\"protocol\":1,\"boot_id\":\"wrong\",\"session_id\":\"s1\",\"lease_ms\":3000}", now);
    assert(!s_pending_valid && !s_lease_until_us);
    calibrate(3);
    assert(s_pending_valid && s_pending.action == QUALITY_LINK_CALIBRATE);
    assert(s_pending.calibration.width == 3 && s_pending.calibration.anchors[0] == 175 &&
           s_pending.calibration.anchors[1] == 95 && s_pending.calibration.anchors[2] == 0);
    for (i = 0; i < 88; i++) assert(s_pending.calibration.offsets[i] == 0);
    calibrate(2);
    assert(!s_pending_valid && !s_lease_until_us);
    calibrate(4);
    assert(s_pending_valid && s_pending.calibration.width == 4);
    locate("60,64,67,72");
    assert(s_pending_valid && s_pending.target_count == 4 && s_pending.target_notes[3] == 72);
    locate("60,64,67,72,76");
    assert(!s_pending_valid && !s_lease_until_us);
    locate("60,64,67,60");
    assert(!s_pending_valid && !s_lease_until_us);
    locate("20");
    assert(!s_pending_valid && !s_lease_until_us);
    locate("109");
    assert(!s_pending_valid && !s_lease_until_us);
    locate("60.5");
    assert(!s_pending_valid && !s_lease_until_us);
    puts("real quality parser: four targets, overflow, duplicates, pitch bounds, expired lease and boot mismatch passed");
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix='piano-command-host-') as temp:
        work = Path(temp)
        test = work / 'test.c'
        test.write_text(preamble + declarations + harness + parser + tests, encoding='utf-8')
        experimental = root / 'firmware/experimental'
        exe = work / 'test'
        subprocess.run(['gcc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-I' + str(cjson), '-I' + str(experimental),
                        str(test), str(cjson / 'cJSON.c'), str(experimental / 'quality_check.c'),
                        str(experimental / 'practice_input_sequence.c'), str(experimental / 'piano_key_mapping.c'),
                        '-lm', '-o', str(exe)], check=True, timeout=60)
        subprocess.run([str(exe)], check=True, timeout=30)


if __name__ == '__main__':
    args = argparse.ArgumentParser()
    args.add_argument('--root', default=str(Path(__file__).resolve().parents[1]))
    args.add_argument('--cjson', required=True)
    options = args.parse_args()
    run(options.root, options.cjson)
