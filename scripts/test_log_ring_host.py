"""Compile real log_ring.c with host stubs in an isolated temporary directory; no IDF/signing."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def run(root):
    root = Path(root).resolve()
    with tempfile.TemporaryDirectory(prefix='piano-log-host-') as temp:
        work = Path(temp)
        (work / 'freertos').mkdir()
        (work / 'esp_err.h').write_text('typedef int esp_err_t;\n#define ESP_OK 0\n#define ESP_ERR_NO_MEM 1\n')
        (work / 'esp_log.h').write_text('#pragma once\n#include <stdarg.h>\ntypedef int (*vprintf_like_t)(const char *, va_list);\nvprintf_like_t esp_log_set_vprintf(vprintf_like_t);\n')
        (work / 'freertos/FreeRTOS.h').write_text('#define pdTRUE 1\n#define pdMS_TO_TICKS(x) (x)\n')
        (work / 'freertos/semphr.h').write_text('typedef void *SemaphoreHandle_t;\nstatic inline void *xSemaphoreCreateMutex(void) { return (void*)1; }\nstatic inline int xSemaphoreTake(void *m, int t) { (void)m; (void)t; return 1; }\nstatic inline void xSemaphoreGive(void *m) { (void)m; }\n')
        exe = work / 'log-ring-test'
        cmd = ['gcc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-g', '-fsanitize=address,undefined',
               '-DCONFIG_PIANO_LOG_RING_LINES=4', '-DCONFIG_PIANO_LOG_LINE_MAX=160',
               '-I'+str(work), '-I'+str(root/'firmware/main'),
               str(root/'firmware/tests/log_ring_host.c'), '-o', str(exe)]
        subprocess.run(cmd, check=True, timeout=60)
        subprocess.run([str(exe)], check=True, timeout=30)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', nargs='?', default=str(Path(__file__).resolve().parents[1]))
    run(parser.parse_args().root)
