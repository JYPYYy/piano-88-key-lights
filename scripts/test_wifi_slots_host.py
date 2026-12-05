"""Compile real wifi_sta.c slot logic with host stubs; no IDF, no radio, no NVS flash."""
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
#define ESP_ERR_NVS_NOT_FOUND 0x1102
""",
    'esp_log.h': """#pragma once
#include <stdio.h>
#define ESP_LOGE(tag, fmt, ...) printf("E %s: " fmt "\\n", tag, ##__VA_ARGS__)
#define ESP_LOGW(tag, fmt, ...) printf("W %s: " fmt "\\n", tag, ##__VA_ARGS__)
#define ESP_LOGI(tag, fmt, ...) printf("I %s: " fmt "\\n", tag, ##__VA_ARGS__)
#define ESP_ERROR_CHECK(x) do { esp_err_t rc_ = (x); (void)rc_; } while (0)
""",
    'esp_event.h': """#pragma once
#include <stdint.h>
#include "esp_err.h"
typedef const char *esp_event_base_t;
extern esp_event_base_t WIFI_EVENT;
extern esp_event_base_t IP_EVENT;
#define ESP_EVENT_ANY_ID -1
typedef void (*esp_event_handler_t)(void *, esp_event_base_t, int32_t, void *);
esp_err_t esp_event_loop_create_default(void);
esp_err_t esp_event_handler_instance_register(esp_event_base_t b, int32_t id,
                                              esp_event_handler_t h, void *arg, void **ctx);
""",
    'esp_netif.h': """#pragma once
#include "esp_err.h"
esp_err_t esp_netif_init(void);
void *esp_netif_create_default_wifi_sta(void);
""",
    'esp_random.h': """#pragma once
#include <stdint.h>
static inline uint32_t esp_random(void) { return 0; }
""",
    'esp_timer.h': """#pragma once
#include <stdint.h>
#include "esp_err.h"
typedef struct esp_timer *esp_timer_handle_t;
typedef struct { void (*callback)(void *); const char *name; void *arg; } esp_timer_create_args_t;
int64_t esp_timer_get_time(void);
esp_err_t esp_timer_create(const esp_timer_create_args_t *args, esp_timer_handle_t *out);
esp_err_t esp_timer_start_once(esp_timer_handle_t t, uint64_t us);
esp_err_t esp_timer_start_periodic(esp_timer_handle_t t, uint64_t us);
esp_err_t esp_timer_stop(esp_timer_handle_t t);
""",
    'esp_wifi.h': """#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"
#define WIFI_AUTH_WPA2_PSK 3
#define WIFI_MODE_STA 1
#define WIFI_IF_STA 0
#define WIFI_STORAGE_RAM 1
#define WIFI_PS_NONE 0
#define WIFI_INIT_CONFIG_DEFAULT() ((wifi_init_config_t){0})
typedef struct { int unused; } wifi_init_config_t;
typedef struct { bool capable; bool required; } wifi_pmf_config_t;
typedef struct {
    uint8_t ssid[32];
    uint8_t password[64];
    struct { int authmode; } threshold;
    wifi_pmf_config_t pmf_cfg;
} wifi_sta_config_t;
typedef struct { wifi_sta_config_t sta; } wifi_config_t;
typedef struct { int rssi; } wifi_ap_record_t;
typedef struct { uint8_t reason; } wifi_event_sta_disconnected_t;
#define WIFI_EVENT_STA_START 0
#define WIFI_EVENT_STA_DISCONNECTED 5
#define IP_EVENT_STA_GOT_IP 0
esp_err_t esp_wifi_init(const wifi_init_config_t *cfg);
esp_err_t esp_wifi_set_storage(int s);
esp_err_t esp_wifi_set_mode(int m);
esp_err_t esp_wifi_set_config(int iface, wifi_config_t *cfg);
esp_err_t esp_wifi_set_ps(int ps);
esp_err_t esp_wifi_start(void);
esp_err_t esp_wifi_connect(void);
esp_err_t esp_wifi_disconnect(void);
esp_err_t esp_wifi_sta_get_ap_info(wifi_ap_record_t *ap);
""",
    'nvs.h': """#pragma once
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
#define NVS_READONLY 0
#define NVS_READWRITE 1
typedef int nvs_handle_t;
esp_err_t nvs_open(const char *ns, int mode, nvs_handle_t *out);
void nvs_close(nvs_handle_t h);
esp_err_t nvs_commit(nvs_handle_t h);
esp_err_t nvs_get_str(nvs_handle_t h, const char *key, char *out, size_t *len);
esp_err_t nvs_set_str(nvs_handle_t h, const char *key, const char *value);
esp_err_t nvs_get_u8(nvs_handle_t h, const char *key, uint8_t *out);
esp_err_t nvs_set_u8(nvs_handle_t h, const char *key, uint8_t value);
esp_err_t nvs_erase_key(nvs_handle_t h, const char *key);
""",
    'freertos/FreeRTOS.h': "#pragma once\n#include <stdint.h>\n#define pdMS_TO_TICKS(x) (x)\n#define portMAX_DELAY UINT32_MAX\ntypedef int BaseType_t;\n#define pdTRUE 1\n",
    'freertos/task.h': "#pragma once\nvoid vTaskDelay(int ticks);\n",
    'freertos/semphr.h': """#pragma once
#include <pthread.h>
#include <stdlib.h>
typedef pthread_mutex_t *SemaphoreHandle_t;
static inline SemaphoreHandle_t xSemaphoreCreateMutex(void)
{
    pthread_mutex_t *m = (pthread_mutex_t *)malloc(sizeof(*m));
    if (m != NULL && pthread_mutex_init(m, NULL) != 0) { free(m); return NULL; }
    return m;
}
static inline int xSemaphoreTake(SemaphoreHandle_t m, uint32_t ticks)
{
    (void)ticks;
    return (m != NULL && pthread_mutex_lock(m) == 0) ? 1 : 0;
}
static inline int xSemaphoreGive(SemaphoreHandle_t m)
{
    return (m != NULL && pthread_mutex_unlock(m) == 0) ? 1 : 0;
}
""",
}

SUPPORT = """#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "nvs.h"

esp_event_base_t WIFI_EVENT = "wifi";
esp_event_base_t IP_EVENT = "ip";

// ---- 内存 NVS：键值都按字符串存，u8 也存成字符串，够测状态机 ----
#define KV_MAX 32
#define KV_KEY 20
#define KV_VAL 80
static struct { char key[KV_KEY]; char val[KV_VAL]; int used; } kv[KV_MAX];
static pthread_mutex_t kv_mu = PTHREAD_MUTEX_INITIALIZER;
static void (*g_nvs_write_hook)(const char *key);

void nvs_test_set_write_hook(void (*hook)(const char *key))
{
    pthread_mutex_lock(&kv_mu);
    g_nvs_write_hook = hook;
    pthread_mutex_unlock(&kv_mu);
}

void nvs_test_reset(void)
{
    pthread_mutex_lock(&kv_mu);
    memset(kv, 0, sizeof(kv));
    g_nvs_write_hook = NULL;
    pthread_mutex_unlock(&kv_mu);
}

static int kv_find(const char *key)
{
    for (int i = 0; i < KV_MAX; i++) if (kv[i].used && strcmp(kv[i].key, key) == 0) return i;
    return -1;
}
static int kv_slot(const char *key)
{
    int i = kv_find(key);
    if (i >= 0) return i;
    for (i = 0; i < KV_MAX; i++) if (!kv[i].used) { kv[i].used = 1; snprintf(kv[i].key, KV_KEY, "%s", key); return i; }
    return -1;
}
void nvs_test_put_str(const char *key, const char *value)
{
    pthread_mutex_lock(&kv_mu);
    int i = kv_slot(key);
    snprintf(kv[i].val, KV_VAL, "%s", value);
    pthread_mutex_unlock(&kv_mu);
}
bool nvs_test_has(const char *key)
{
    pthread_mutex_lock(&kv_mu);
    bool r = kv_find(key) >= 0;
    pthread_mutex_unlock(&kv_mu);
    return r;
}
void nvs_test_get(const char *key, char *out, size_t n)
{
    pthread_mutex_lock(&kv_mu);
    int i = kv_find(key);
    snprintf(out, n, "%s", i >= 0 ? kv[i].val : "");
    pthread_mutex_unlock(&kv_mu);
}

esp_err_t nvs_open(const char *ns, int mode, nvs_handle_t *out) { (void)ns; (void)mode; *out = 1; return ESP_OK; }
void nvs_close(nvs_handle_t h) { (void)h; }
esp_err_t nvs_commit(nvs_handle_t h) { (void)h; return ESP_OK; }
esp_err_t nvs_get_str(nvs_handle_t h, const char *key, char *out, size_t *len)
{
    (void)h;
    pthread_mutex_lock(&kv_mu);
    int i = kv_find(key);
    if (i < 0) { pthread_mutex_unlock(&kv_mu); return ESP_ERR_NVS_NOT_FOUND; }
    snprintf(out, *len, "%s", kv[i].val);
    *len = strlen(out) + 1;
    pthread_mutex_unlock(&kv_mu);
    return ESP_OK;
}
esp_err_t nvs_set_str(nvs_handle_t h, const char *key, const char *value) { (void)h; nvs_test_put_str(key, value); return ESP_OK; }
esp_err_t nvs_get_u8(nvs_handle_t h, const char *key, uint8_t *out)
{
    (void)h;
    pthread_mutex_lock(&kv_mu);
    int i = kv_find(key);
    if (i < 0) { pthread_mutex_unlock(&kv_mu); return ESP_ERR_NVS_NOT_FOUND; }
    *out = (uint8_t)atoi(kv[i].val);
    pthread_mutex_unlock(&kv_mu);
    return ESP_OK;
}
esp_err_t nvs_set_u8(nvs_handle_t h, const char *key, uint8_t value)
{
    char text[8];
    void (*hook)(const char *);
    (void)h;
    pthread_mutex_lock(&kv_mu);
    hook = g_nvs_write_hook;
    pthread_mutex_unlock(&kv_mu);
    if (hook != NULL) hook(key);
    snprintf(text, sizeof(text), "%u", (unsigned)value);
    nvs_test_put_str(key, text);
    return ESP_OK;
}
esp_err_t nvs_erase_key(nvs_handle_t h, const char *key)
{
    (void)h;
    pthread_mutex_lock(&kv_mu);
    int i = kv_find(key);
    if (i >= 0) kv[i].used = 0;
    pthread_mutex_unlock(&kv_mu);
    return ESP_OK;
}

// ---- Wi-Fi 驱动桩：只记录最后一次被写进驱动的配置 ----
char     g_applied_ssid[33];
char     g_applied_pass[65];
unsigned g_connect_calls;

esp_err_t esp_wifi_init(const wifi_init_config_t *cfg) { (void)cfg; return ESP_OK; }
esp_err_t esp_wifi_set_storage(int s) { (void)s; return ESP_OK; }
esp_err_t esp_wifi_set_mode(int m) { (void)m; return ESP_OK; }
esp_err_t esp_wifi_set_config(int iface, wifi_config_t *cfg)
{
    (void)iface;
    memset(g_applied_ssid, 0, sizeof(g_applied_ssid));
    memset(g_applied_pass, 0, sizeof(g_applied_pass));
    memcpy(g_applied_ssid, cfg->sta.ssid, 32);
    memcpy(g_applied_pass, cfg->sta.password, 64);
    return ESP_OK;
}
esp_err_t esp_wifi_set_ps(int ps) { (void)ps; return ESP_OK; }
esp_err_t esp_wifi_start(void) { g_connect_calls++; return ESP_OK; }
esp_err_t esp_wifi_connect(void) { g_connect_calls++; return ESP_OK; }
esp_err_t esp_wifi_disconnect(void) { return ESP_OK; }
esp_err_t esp_wifi_sta_get_ap_info(wifi_ap_record_t *ap) { ap->rssi = -50; return ESP_OK; }

// ---- 其余桩 ----
static _Atomic int64_t s_clock_us = 1000;
int64_t esp_timer_get_time(void) { return (s_clock_us += 1000); }
esp_err_t esp_timer_create(const esp_timer_create_args_t *a, esp_timer_handle_t *out) { (void)a; *out = (esp_timer_handle_t)1; return ESP_OK; }
esp_err_t esp_timer_start_once(esp_timer_handle_t t, uint64_t us) { (void)t; (void)us; return ESP_OK; }
esp_err_t esp_timer_start_periodic(esp_timer_handle_t t, uint64_t us) { (void)t; (void)us; return ESP_OK; }
esp_err_t esp_timer_stop(esp_timer_handle_t t) { (void)t; return ESP_OK; }
esp_err_t esp_netif_init(void) { return ESP_OK; }
void *esp_netif_create_default_wifi_sta(void) { return (void *)1; }
esp_err_t esp_event_loop_create_default(void) { return ESP_OK; }
esp_err_t esp_event_handler_instance_register(esp_event_base_t b, int32_t id,
                                              esp_event_handler_t h, void *arg, void **ctx)
{ (void)b; (void)id; (void)h; (void)arg; (void)ctx; return ESP_OK; }
void vTaskDelay(int ticks) { (void)ticks; }
"""


def run(root):
    root = Path(root).resolve()
    with tempfile.TemporaryDirectory(prefix='piano-wifi-host-') as temp:
        work = Path(temp)
        (work / 'freertos').mkdir()
        for name, text in HEADERS.items():
            (work / name).write_text(text, encoding='utf-8')
        (work / 'support.c').write_text(SUPPORT, encoding='utf-8')
        exe = work / 'wifi-slots-test'
        cmd = ['gcc', '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-g',
               '-fsanitize=address,undefined', '-pthread',
               '-DCONFIG_PIANO_WIFI_MAX_BACKOFF_S=300',
               '-I' + str(work), '-I' + str(root / 'firmware/main'),
               str(root / 'firmware/tests/wifi_slots_host.c'), str(work / 'support.c'),
               '-o', str(exe)]
        subprocess.run(cmd, check=True, timeout=180)
        subprocess.run([str(exe)], check=True, timeout=60)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', nargs='?', default=str(Path(__file__).resolve().parents[1]))
    run(parser.parse_args().root)
