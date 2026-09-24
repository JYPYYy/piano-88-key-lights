"""Compile real ota_update.c download and trial-verify paths with host stubs; no IDF, no network, no signing."""
import argparse
from pathlib import Path
import subprocess
import tempfile

HEADERS = {
    'esp_err.h': """#pragma once
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_NO_MEM 0x101
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_INVALID_SIZE 0x104
#define ESP_ERR_NOT_FOUND 0x105
#define ESP_ERR_NOT_SUPPORTED 0x106
#define ESP_ERR_TIMEOUT 0x107
#define ESP_ERR_INVALID_RESPONSE 0x108
#define ESP_ERR_INVALID_CRC 0x109
#define ESP_ERR_INVALID_VERSION 0x10A
""",
    'esp_log.h': """#pragma once
#include <stdio.h>
#define ESP_LOGE(tag, fmt, ...) printf("E %s: " fmt "\\n", tag, ##__VA_ARGS__)
#define ESP_LOGW(tag, fmt, ...) printf("W %s: " fmt "\\n", tag, ##__VA_ARGS__)
#define ESP_LOGI(tag, fmt, ...) printf("I %s: " fmt "\\n", tag, ##__VA_ARGS__)
""",
    'esp_partition.h': """#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
typedef struct { const char *label; size_t size; } esp_partition_t;
esp_err_t esp_partition_read(const esp_partition_t *p, size_t off, void *dst, size_t n);
""",
    'esp_app_desc.h': """#pragma once
typedef struct { char version[32]; } esp_app_desc_t;
""",
    'esp_crt_bundle.h': """#pragma once
#include "esp_err.h"
static inline esp_err_t esp_crt_bundle_attach(void *conf) { (void)conf; return 0; }
""",
    'esp_flash_encrypt.h': """#pragma once
#include <stdbool.h>
static inline bool esp_flash_encryption_enabled(void) { return false; }
""",
    'esp_system.h': """#pragma once
void esp_restart(void);
""",
    'esp_timer.h': """#pragma once
#include <stdint.h>
int64_t esp_timer_get_time(void);
""",
    'cJSON.h': "#pragma once\n",
    'esp_http_client.h': """#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
typedef enum { HTTP_METHOD_GET = 0, HTTP_METHOD_POST } esp_http_client_method_t;
typedef enum { HTTP_TRANSPORT_OVER_SSL = 2 } esp_http_client_transport_t;
typedef struct esp_http_client *esp_http_client_handle_t;
typedef struct {
    const char *url; esp_http_client_method_t method; int timeout_ms;
    esp_err_t (*crt_bundle_attach)(void *); bool skip_cert_common_name_check;
    bool disable_auto_redirect; esp_http_client_transport_t transport_type;
} esp_http_client_config_t;
esp_http_client_handle_t esp_http_client_init(const esp_http_client_config_t *cfg);
esp_err_t esp_http_client_set_header(esp_http_client_handle_t c, const char *k, const char *v);
esp_err_t esp_http_client_open(esp_http_client_handle_t c, int write_len);
int esp_http_client_fetch_headers(esp_http_client_handle_t c);
int esp_http_client_get_status_code(esp_http_client_handle_t c);
int64_t esp_http_client_get_content_length(esp_http_client_handle_t c);
int esp_http_client_read(esp_http_client_handle_t c, char *buf, int len);
int esp_http_client_read_response(esp_http_client_handle_t c, char *buf, int len);
bool esp_http_client_is_complete_data_received(esp_http_client_handle_t c);
esp_err_t esp_http_client_close(esp_http_client_handle_t c);
esp_err_t esp_http_client_cleanup(esp_http_client_handle_t c);
""",
    'esp_ota_ops.h': """#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_app_desc.h"
#include "esp_err.h"
#include "esp_partition.h"
typedef uint32_t esp_ota_handle_t;
typedef enum { ESP_OTA_IMG_NEW = 0, ESP_OTA_IMG_PENDING_VERIFY = 1, ESP_OTA_IMG_VALID = 2,
               ESP_OTA_IMG_INVALID = 3, ESP_OTA_IMG_ABORTED = 4 } esp_ota_img_states_t;
const esp_partition_t *esp_ota_get_next_update_partition(const esp_partition_t *start);
const esp_partition_t *esp_ota_get_running_partition(void);
esp_err_t esp_ota_get_state_partition(const esp_partition_t *p, esp_ota_img_states_t *s);
esp_err_t esp_ota_begin(const esp_partition_t *p, size_t size, esp_ota_handle_t *out);
esp_err_t esp_ota_write_with_offset(esp_ota_handle_t h, const void *data, size_t size, uint32_t offset);
esp_err_t esp_ota_end(esp_ota_handle_t h);
esp_err_t esp_ota_abort(esp_ota_handle_t h);
esp_err_t esp_ota_set_boot_partition(const esp_partition_t *p);
esp_err_t esp_ota_get_partition_description(const esp_partition_t *p, esp_app_desc_t *desc);
esp_err_t esp_ota_mark_app_valid_cancel_rollback(void);
esp_err_t esp_ota_mark_app_invalid_rollback_and_reboot(void);
""",
    'freertos/FreeRTOS.h': """#pragma once
#define pdPASS 1
#define pdMS_TO_TICKS(x) (x)
typedef int BaseType_t;
""",
    'freertos/task.h': """#pragma once
#include "FreeRTOS.h"
void vTaskDelay(int ticks);
BaseType_t xTaskCreate(void (*fn)(void *), const char *name, int stack, void *arg, int prio, void *handle);
""",
}

# Globals the trial-verify regression steers; defined in SUPPORT below.
STEER = """#pragma once
#include <stdint.h>
#include "esp_err.h"
#include "esp_ota_ops.h"
extern esp_ota_img_states_t g_running_state;
extern esp_err_t g_self_test_result;
extern esp_err_t g_mark_valid_result;
extern uint32_t g_heartbeat_ok;
extern int64_t g_now_us;
extern int64_t g_heartbeat_at_us;
extern int g_mark_valid_calls;
extern int g_mark_invalid_calls;
extern int64_t g_mark_valid_at_us;
extern int64_t g_mark_invalid_at_us;
"""

# Stubs the download regression does not steer; the steered ones live in the test file itself.
SUPPORT = """#include <stdio.h>
#include <string.h>
#include "esp_http_client.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_system.h"
#include "freertos/task.h"
#include "manifest_verify.h"
#include "cloud_client.h"
#include "self_test.h"
#include "status_led.h"
#include "esp_timer.h"
#include "ota_host_steer.h"

static esp_partition_t s_slot = { "ota_0", 0x190000 };

// Trial-verify steering (ota_trial_host.c); defaults keep the download test unaffected.
esp_ota_img_states_t g_running_state = ESP_OTA_IMG_VALID;
esp_err_t g_self_test_result = ESP_OK;
esp_err_t g_mark_valid_result = ESP_OK;
uint32_t g_heartbeat_ok;
int64_t g_now_us;
int64_t g_heartbeat_at_us = -1;   // fake clock time when the first heartbeat succeeds; -1 = never
int g_mark_valid_calls;
int g_mark_invalid_calls;
int64_t g_mark_valid_at_us = -1;
int64_t g_mark_invalid_at_us = -1;

const esp_partition_t *esp_ota_get_next_update_partition(const esp_partition_t *s) { (void)s; return &s_slot; }
const esp_partition_t *esp_ota_get_running_partition(void) { return &s_slot; }
esp_err_t esp_ota_get_state_partition(const esp_partition_t *p, esp_ota_img_states_t *s) { (void)p; *s = g_running_state; return ESP_OK; }
esp_err_t esp_ota_begin(const esp_partition_t *p, size_t size, esp_ota_handle_t *out) { (void)p; (void)size; *out = 1; return ESP_OK; }
esp_err_t esp_ota_mark_app_valid_cancel_rollback(void) { g_mark_valid_calls++; g_mark_valid_at_us = g_now_us; return g_mark_valid_result; }
esp_err_t esp_ota_mark_app_invalid_rollback_and_reboot(void) { g_mark_invalid_calls++; g_mark_invalid_at_us = g_now_us; return ESP_FAIL; }
esp_err_t esp_partition_read(const esp_partition_t *p, size_t off, void *dst, size_t n) { (void)p; (void)off; memset(dst, 0, n); return ESP_OK; }

esp_err_t esp_http_client_open(esp_http_client_handle_t c, int w) { (void)c; (void)w; return ESP_OK; }
int esp_http_client_fetch_headers(esp_http_client_handle_t c) { (void)c; return 0; }
int esp_http_client_read_response(esp_http_client_handle_t c, char *b, int l) { (void)c; (void)b; (void)l; return 0; }
esp_err_t esp_http_client_close(esp_http_client_handle_t c) { (void)c; return ESP_OK; }
esp_err_t esp_http_client_cleanup(esp_http_client_handle_t c) { (void)c; return ESP_OK; }

bool manifest_verify(const char *j, size_t n, ota_manifest_t *o, const char **r) { (void)j; (void)n; (void)o; (void)r; return false; }
esp_err_t manifest_read_floor(uint32_t *s, uint32_t *e) { *s = 0; *e = 1; return ESP_OK; }
bool cloud_client_get_endpoint(char *url, size_t n, const char **token) { (void)url; (void)n; (void)token; return false; }
const char *piano_fw_version(void) { return "0.1.17"; }
esp_err_t self_test_run(void) { return g_self_test_result; }
uint32_t cloud_client_heartbeat_ok(void) { return g_heartbeat_ok; }
int64_t esp_timer_get_time(void) { return g_now_us; }
void status_led_set(status_led_state_t state) { (void)state; }
void esp_restart(void) { }
void vTaskDelay(int t)
{
    g_now_us += (int64_t)t * 1000;
    if (g_heartbeat_at_us >= 0 && g_now_us >= g_heartbeat_at_us && g_heartbeat_ok == 0) g_heartbeat_ok = 1;
}
BaseType_t xTaskCreate(void (*fn)(void *), const char *n, int s, void *a, int p, void *h)
{ (void)fn; (void)n; (void)s; (void)a; (void)p; (void)h; return pdPASS; }
"""


def run(root):
    root = Path(root).resolve()
    with tempfile.TemporaryDirectory(prefix='piano-ota-host-') as temp:
        work = Path(temp)
        (work / 'freertos').mkdir()
        for name, text in HEADERS.items():
            (work / name).write_text(text, encoding='utf-8')
        (work / 'support.c').write_text(SUPPORT, encoding='utf-8')
        (work / 'ota_host_steer.h').write_text(STEER, encoding='utf-8')
        exe = work / 'ota-download-test'
        cmd = ['gcc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-g',
               '-fsanitize=address,undefined',
               '-DCONFIG_PIANO_HTTP_TIMEOUT_MS=15000',
               '-DCONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT=1',
               '-I' + str(work), '-I' + str(root / 'firmware/main'),
               str(root / 'firmware/tests/ota_download_host.c'), str(work / 'support.c'),
               '-o', str(exe)]
        subprocess.run(cmd, check=True, timeout=180)
        subprocess.run([str(exe)], check=True, timeout=60)
        # Trial verify: a new image must reach the server once before mark valid.
        trial = work / 'ota-trial-test'
        cmd = cmd[:-4] + [str(root / 'firmware/tests/ota_trial_host.c'), str(work / 'support.c'),
                          '-o', str(trial)]
        subprocess.run(cmd, check=True, timeout=180)
        subprocess.run([str(trial)], check=True, timeout=60)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', nargs='?', default=str(Path(__file__).resolve().parents[1]))
    run(parser.parse_args().root)
