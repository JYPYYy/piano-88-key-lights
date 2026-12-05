"""Compile real cloud_client.c with and without CONFIG_PIANO_QUALITY_CHECK on host."""
import argparse
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]

COMMON_HEADERS = {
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
typedef enum { ESP_LOG_NONE = 0, ESP_LOG_ERROR, ESP_LOG_WARN, ESP_LOG_INFO } esp_log_level_t;
static inline void esp_log_level_set(const char *t, esp_log_level_t l) { (void)t; (void)l; }
#define ESP_LOGE(tag, fmt, ...) do { if (0) printf("%s" fmt, tag, ##__VA_ARGS__); } while (0)
#define ESP_LOGW(tag, fmt, ...) do { if (0) printf("%s" fmt, tag, ##__VA_ARGS__); } while (0)
#define ESP_LOGI(tag, fmt, ...) do { if (0) printf("%s" fmt, tag, ##__VA_ARGS__); } while (0)
""",
    'esp_crt_bundle.h': """#pragma once
#include "esp_err.h"
static inline esp_err_t esp_crt_bundle_attach(void *conf) { (void)conf; return 0; }
""",
    'esp_netif_sntp.h': """#pragma once
#include <stddef.h>
#include "esp_err.h"
#ifndef CONFIG_LWIP_SNTP_MAX_SERVERS
#define CONFIG_LWIP_SNTP_MAX_SERVERS 4
#endif
typedef struct {
    size_t num_of_servers;
    const char *servers[CONFIG_LWIP_SNTP_MAX_SERVERS];
} esp_sntp_config_t;
#define ESP_NETIF_SNTP_DEFAULT_CONFIG(server) ((esp_sntp_config_t){ .num_of_servers = 1, .servers = { (server) } })
esp_err_t esp_netif_sntp_init(const esp_sntp_config_t *c);
esp_err_t esp_netif_sntp_sync_wait(int t);
void esp_netif_sntp_deinit(void);
""",
    'esp_random.h': """#pragma once
#include <stdint.h>
static inline uint32_t esp_random(void) { return 0; }
""",
    'esp_system.h': """#pragma once
static inline void esp_restart(void) {}
""",
    'esp_timer.h': """#pragma once
#include <stdint.h>
static inline int64_t esp_timer_get_time(void) { return 1000000; }
""",
    'esp_http_client.h': """#pragma once
#include <stdbool.h>
#include <stddef.h>
#include "esp_err.h"
typedef enum { HTTP_METHOD_GET = 0, HTTP_METHOD_POST } esp_http_client_method_t;
typedef enum { HTTP_TRANSPORT_OVER_SSL = 2 } esp_http_client_transport_t;
typedef struct {
    const char *url;
    esp_http_client_method_t method;
    int timeout_ms;
    void *crt_bundle_attach;
    bool skip_cert_common_name_check;
    bool disable_auto_redirect;
    esp_http_client_transport_t transport_type;
    bool keep_alive_enable;
    int keep_alive_idle;
    int keep_alive_interval;
    int keep_alive_count;
} esp_http_client_config_t;
typedef struct esp_http_client *esp_http_client_handle_t;
esp_http_client_handle_t esp_http_client_init(const esp_http_client_config_t *c);
esp_err_t esp_http_client_cleanup(esp_http_client_handle_t c);
esp_err_t esp_http_client_get_url(esp_http_client_handle_t c, char *u, int l);
esp_err_t esp_http_client_set_url(esp_http_client_handle_t c, const char *u);
esp_err_t esp_http_client_set_timeout_ms(esp_http_client_handle_t c, int m);
esp_err_t esp_http_client_set_method(esp_http_client_handle_t c, esp_http_client_method_t m);
esp_err_t esp_http_client_delete_header(esp_http_client_handle_t c, const char *k);
esp_err_t esp_http_client_set_header(esp_http_client_handle_t c, const char *k, const char *v);
esp_err_t esp_http_client_open(esp_http_client_handle_t c, int len);
int esp_http_client_get_socket(esp_http_client_handle_t c);
int esp_http_client_write(esp_http_client_handle_t c, const char *b, int l);
esp_err_t esp_http_client_close(esp_http_client_handle_t c);
int esp_http_client_fetch_headers(esp_http_client_handle_t c);
int esp_http_client_get_status_code(esp_http_client_handle_t c);
int esp_http_client_read_response(esp_http_client_handle_t c, char *b, int l);
bool esp_http_client_is_complete_data_received(esp_http_client_handle_t c);
""",
    'lwip/sockets.h': """#pragma once
#define IPPROTO_TCP 6
static inline int setsockopt(int s, int l, int o, const void *v, unsigned n) { (void)s;(void)l;(void)o;(void)v;(void)n; return 0; }
""",
    'lwip/tcp.h': "#pragma once\n#define TCP_NODELAY 1\n",
    'freertos/FreeRTOS.h': """#pragma once
typedef int BaseType_t;
typedef int portMUX_TYPE;
#define pdPASS 1
#define pdMS_TO_TICKS(x) (x)
#define portMAX_INITIALIZER_UNLOCKED 0
#define portMUX_INITIALIZER_UNLOCKED 0
#define portENTER_CRITICAL(m) ((void)(m))
#define portEXIT_CRITICAL(m) ((void)(m))
void esp_restart(void);
""",
    'freertos/task.h': """#pragma once
void vTaskDelay(int t);
static inline BaseType_t xTaskCreate(void (*fn)(void *), const char *n, unsigned s, void *a, unsigned p, void **h) { (void)fn;(void)n;(void)s;(void)a;(void)p;(void)h; return 1; }
""",
    'app_common.h': (ROOT / 'firmware/main/app_common.h').read_text(encoding='utf-8'),
    'cloud_client.h': (ROOT / 'firmware/main/cloud_client.h').read_text(encoding='utf-8'),
    'board_info.h': """#pragma once
#include <stddef.h>
typedef struct { int unused; } board_info_t;
static inline void board_info_log(void) {}
static inline size_t board_info_to_json(char *b, size_t n) { if (n < 8) return 0; return (size_t)snprintf(b, n, "\\"board\\":1"); }
""",
    'device_id.h': """#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"
const char *device_id_get(void);
esp_err_t device_cred_load(char *u, size_t ul, char *s, size_t sl);
void device_token_set(const char *t, int v);
const char *device_token_get(void);
bool device_token_refresh_due(uint32_t m);
void device_token_invalidate(void);
bool device_cmd_seen(const char *id);
esp_err_t device_cmd_remember(const char *id);
esp_err_t device_reboot_prepare(const char *id, int64_t exp, int64_t now);
bool device_reboot_pending(char *id, size_t cap, int64_t *exp);
void device_reboot_finish(void);
""",
    'log_ring.h': """#pragma once
#include <stddef.h>
#include <stdint.h>
size_t log_ring_take_json(char *b, size_t n, size_t max_lines, size_t *out);
uint32_t log_ring_dropped(void);
size_t log_ring_pending(void);
""",
    'ota_update.h': """#pragma once
#include <stdbool.h>
#include "esp_err.h"
bool ota_update_busy(void);
esp_err_t ota_update_request(const char *v);
""",
    'status_led.h': """#pragma once
typedef enum { STATUS_LED_NO_WIFI_CONFIG = 1, STATUS_LED_WIFI_CONNECTING, STATUS_LED_ONLINE, STATUS_LED_OFFLINE } status_led_state_t;
static inline void status_led_set(status_led_state_t s) { (void)s; }
""",
    'wifi_sta.h': """#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#include "app_common.h"
#define WIFI_SLOT_COUNT 2
typedef struct { uint8_t preferred, confirmed, pending, active, last_result; bool present[2]; char ssid[2][PIANO_WIFI_SSID_MAX]; } wifi_sta_slots_t;
static inline bool wifi_sta_creds_present(void) { return true; }
static inline esp_err_t wifi_sta_slots_read(wifi_sta_slots_t *out) { memset(out, 0, sizeof(*out)); return 0; }
esp_err_t wifi_sta_slot_save(uint8_t slot, const char *ssid, const char *pass, bool switch_now);
esp_err_t wifi_sta_slot_try(uint8_t slot);
static inline void wifi_sta_notify_server_reachable(void) {}
static inline int wifi_sta_rssi(void) { return -50; }
static inline uint32_t wifi_sta_disconnect_count(void) { return 0; }
static inline bool wifi_sta_is_connected(void) { return true; }
""",
}

QUALITY_HEADERS = {
    'quality_link.h': """#pragma once
#include <stdint.h>
uint32_t quality_link_lease_ms(void);
void quality_link_sync_health(uint32_t *f, int *s, uint32_t *t);
""",
    'practice_score.h': """#pragma once
#include <stdbool.h>
#include <stdint.h>
void practice_score_note_assignment(const char *id, uint16_t g, uint16_t p);
void practice_score_note_none(void);
bool practice_score_needs_round(void);
void practice_score_round(const char *token);
""",
}

HARNESS = r'''
#include <assert.h>
#include <inttypes.h>
#include <setjmp.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>
#include "cJSON.h"

static time_t g_mock_now = 1763294400;
static time_t mock_time(time_t *t) { if (t != NULL) *t = g_mock_now; return g_mock_now; }
#define time mock_time
#include "cloud_client.c"
#undef time

struct esp_http_client { char url[256]; };

static unsigned g_try_calls;
static uint8_t g_last_slot;
static unsigned g_remember_calls;
static size_t g_last_sntp_num;
static const char *g_last_sntp_servers[8];
static unsigned g_sntp_init_calls;
static esp_err_t g_sntp_wait_rc = ESP_OK;

static int g_last_timeout_ms;
static esp_err_t g_http_open_rc = ESP_FAIL;
static unsigned g_http_open_calls;
static int g_http_status = 200;
static const char *g_http_resp = "{}";

static bool g_cred_ok;
static bool g_has_token = true;
static bool g_refresh_due;
static int g_last_delay_ms;
static unsigned g_delay_calls;
static unsigned g_stop_after_delays;
static jmp_buf g_task_jmp;

esp_err_t esp_netif_sntp_init(const esp_sntp_config_t *c)
{
    size_t i;
    g_sntp_init_calls++;
    g_last_sntp_num = c->num_of_servers;
    for (i = 0; i < c->num_of_servers && i < 8; i++) g_last_sntp_servers[i] = c->servers[i];
    return ESP_OK;
}
esp_err_t esp_netif_sntp_sync_wait(int t) { (void)t; return g_sntp_wait_rc; }
void esp_netif_sntp_deinit(void) {}

esp_http_client_handle_t esp_http_client_init(const esp_http_client_config_t *c)
{
    esp_http_client_handle_t h = (esp_http_client_handle_t)calloc(1, sizeof(*h));
    const char *u = c->url != NULL ? c->url : "";
    const char *slash = strncmp(u, "https://", 8) == 0 ? strchr(u + 8, '/') : NULL;
    assert(h != NULL);
    if (slash != NULL && memchr(u + 8, ':', (size_t)(slash - (u + 8))) == NULL)
        snprintf(h->url, sizeof(h->url), "%.*s:443%s", (int)(slash - u), u, slash);
    else
        snprintf(h->url, sizeof(h->url), "%s", u);
    return h;
}
esp_err_t esp_http_client_cleanup(esp_http_client_handle_t c) { free(c); return ESP_OK; }
esp_err_t esp_http_client_get_url(esp_http_client_handle_t c, char *u, int l)
{
    snprintf(u, (size_t)l, "%s", c->url);
    return ESP_OK;
}
esp_err_t esp_http_client_set_url(esp_http_client_handle_t c, const char *u)
{
    snprintf(c->url, sizeof(c->url), "%s", u);
    return ESP_OK;
}
esp_err_t esp_http_client_set_timeout_ms(esp_http_client_handle_t c, int m) { (void)c; g_last_timeout_ms = m; return ESP_OK; }
esp_err_t esp_http_client_set_method(esp_http_client_handle_t c, esp_http_client_method_t m) { (void)c; (void)m; return ESP_OK; }
esp_err_t esp_http_client_delete_header(esp_http_client_handle_t c, const char *k) { (void)c; (void)k; return ESP_OK; }
esp_err_t esp_http_client_set_header(esp_http_client_handle_t c, const char *k, const char *v) { (void)c; (void)k; (void)v; return ESP_OK; }
esp_err_t esp_http_client_open(esp_http_client_handle_t c, int len) { (void)c; (void)len; g_http_open_calls++; return g_http_open_rc; }
int esp_http_client_get_socket(esp_http_client_handle_t c) { (void)c; return 3; }
int esp_http_client_write(esp_http_client_handle_t c, const char *b, int l) { (void)c; (void)b; return l; }
esp_err_t esp_http_client_close(esp_http_client_handle_t c) { (void)c; return ESP_OK; }
int esp_http_client_fetch_headers(esp_http_client_handle_t c) { (void)c; return 0; }
int esp_http_client_get_status_code(esp_http_client_handle_t c) { (void)c; return g_http_status; }
int esp_http_client_read_response(esp_http_client_handle_t c, char *b, int l)
{
    size_t n = strlen(g_http_resp);
    (void)c;
    if ((int)n > l) n = (size_t)l;
    memcpy(b, g_http_resp, n);
    return (int)n;
}
bool esp_http_client_is_complete_data_received(esp_http_client_handle_t c) { (void)c; return true; }

void vTaskDelay(int t)
{
    g_last_delay_ms = t;
    g_delay_calls++;
    if (g_stop_after_delays > 0 && g_delay_calls >= g_stop_after_delays)
    {
        longjmp(g_task_jmp, 1);
    }
}

#ifdef CONFIG_PIANO_QUALITY_CHECK
static uint32_t g_lease_ms;
uint32_t quality_link_lease_ms(void) { return g_lease_ms; }
void quality_link_sync_health(uint32_t *f, int *s, uint32_t *t) { *f = 0; *s = 0; *t = 0; }
void practice_score_note_assignment(const char *id, uint16_t g, uint16_t p) { (void)id;(void)g;(void)p; }
void practice_score_note_none(void) {}
bool practice_score_needs_round(void) { return false; }
void practice_score_round(const char *token) { (void)token; }
#endif

const char *piano_fw_version(void) { return "0.1.36"; }
void esp_restart(void) {}
const char *device_id_get(void) { return "p0123456789ab"; }
esp_err_t device_cred_load(char *u, size_t ul, char *s, size_t sl)
{
    if (!g_cred_ok) return ESP_ERR_NVS_NOT_FOUND;
    snprintf(u, ul, "https://piano.example.com");
    snprintf(s, sl, "sec");
    return ESP_OK;
}
void device_token_set(const char *t, int v) { (void)t;(void)v; g_has_token = true; g_refresh_due = false; }
const char *device_token_get(void) { return g_has_token ? "tok" : NULL; }
bool device_token_refresh_due(uint32_t m) { (void)m; return g_refresh_due; }
void device_token_invalidate(void) { g_has_token = false; g_refresh_due = true; }
bool device_cmd_seen(const char *id) { (void)id; return false; }
esp_err_t device_cmd_remember(const char *id) { (void)id; g_remember_calls++; return ESP_OK; }
esp_err_t device_reboot_prepare(const char *id, int64_t exp, int64_t now) { (void)id;(void)exp;(void)now; return ESP_OK; }
bool device_reboot_pending(char *id, size_t cap, int64_t *exp) { (void)id;(void)cap;(void)exp; return false; }
void device_reboot_finish(void) {}
size_t log_ring_take_json(char *b, size_t n, size_t max_lines, size_t *out) { (void)b;(void)n;(void)max_lines; *out = 0; return 0; }
uint32_t log_ring_dropped(void) { return 0; }
size_t log_ring_pending(void) { return 0; }
bool ota_update_busy(void) { return false; }
esp_err_t ota_update_request(const char *v) { (void)v; return ESP_OK; }
esp_err_t wifi_sta_slot_save(uint8_t slot, const char *ssid, const char *pass, bool sw) { (void)slot;(void)ssid;(void)pass;(void)sw; return ESP_OK; }
esp_err_t wifi_sta_slot_try(uint8_t slot) { g_try_calls++; g_last_slot = slot; return ESP_OK; }

static cJSON *make_wifi_try_cmd(const char *id)
{
    cJSON *cmd = cJSON_CreateObject();
    cJSON_AddStringToObject(cmd, "command_id", id);
    cJSON_AddStringToObject(cmd, "device_id", "p0123456789ab");
    cJSON_AddStringToObject(cmd, "type", "wifi_slot");
    cJSON_AddStringToObject(cmd, "param", "try2");
    cJSON_AddNumberToObject(cmd, "expires_at", 4102444800.0);
    return cmd;
}

static void run_one_task_sleep(void)
{
    g_delay_calls = 0;
    g_stop_after_delays = 1;
    if (setjmp(g_task_jmp) == 0)
    {
        cloud_client_task(NULL);
    }
    g_stop_after_delays = 0;
}

int main(void)
{
    esp_http_client_handle_t conn = NULL;
    char resp[256];

    assert(CLOUD_QUALITY_CONNECT_TIMEOUT_MS == 12000);
    assert(CLOUD_QUALITY_SYNC_TIMEOUT_MS == 3400);

    // 1) Multi-NTP domestic priority + fallback rotation when MAX_SERVERS == 1 or 4.
    s_time_synced = false;
    s_ntp_cursor = 0;
    g_mock_now = 15;
    g_sntp_wait_rc = ESP_FAIL;
    g_sntp_init_calls = 0;
    cloud_sync_time();
#if CONFIG_LWIP_SNTP_MAX_SERVERS >= 4
    assert(g_last_sntp_num == 4);
    assert(strcmp(g_last_sntp_servers[0], "ntp.aliyun.com") == 0);
    assert(strcmp(g_last_sntp_servers[1], "ntp.tencent.com") == 0);
    assert(strcmp(g_last_sntp_servers[2], "cn.pool.ntp.org") == 0);
    assert(strcmp(g_last_sntp_servers[3], "pool.ntp.org") == 0);
    cloud_sync_time();
    assert(strcmp(g_last_sntp_servers[0], "ntp.tencent.com") == 0);
#else
    assert(g_last_sntp_num == 1 && strcmp(g_last_sntp_servers[0], "ntp.aliyun.com") == 0);
    cloud_sync_time();
    assert(g_last_sntp_num == 1 && strcmp(g_last_sntp_servers[0], "ntp.tencent.com") == 0);
    cloud_sync_time();
    assert(g_last_sntp_num == 1 && strcmp(g_last_sntp_servers[0], "cn.pool.ntp.org") == 0);
    cloud_sync_time();
    assert(g_last_sntp_num == 1 && strcmp(g_last_sntp_servers[0], "pool.ntp.org") == 0);
#endif

    // 2) Weak-WiFi TLS timeouts: 12000ms fresh handshake vs 3400ms reused sync.
    snprintf(s_base_url, sizeof(s_base_url), "https://piano.example.com");
    g_http_open_rc = ESP_OK;
    g_http_status = 200;
    g_http_resp = "{}";
    assert(cloud_client_request_reuse(&conn, HTTP_METHOD_POST, "/api/v1/device/quality/sync",
                                      "tok", "{}", resp, sizeof(resp)) == 200);
    assert(conn != NULL && g_last_timeout_ms == 12000);
    assert(cloud_client_request_reuse(&conn, HTTP_METHOD_POST, "/api/v1/device/quality/sync",
                                      "tok", "{}", resp, sizeof(resp)) == 200);
    assert(conn != NULL && g_last_timeout_ms == 3400);
    assert(cloud_client_request_reuse(&conn, HTTP_METHOD_POST, "/api/v1/device/heartbeat",
                                      "tok", "{}", resp, sizeof(resp)) == 200);
    assert(g_last_timeout_ms == CONFIG_PIANO_HTTP_TIMEOUT_MS);
    esp_http_client_cleanup(conn);
    conn = NULL;

    // 3) Wi-Fi slot command guard with/without CONFIG_PIANO_QUALITY_CHECK.
    g_mock_now = 1763294400;
    s_time_synced = true;
    g_http_open_rc = ESP_FAIL;
    cJSON *cmd = make_wifi_try_cmd("cmd-1");
#ifdef CONFIG_PIANO_QUALITY_CHECK
    g_lease_ms = 1000;
    cloud_cmd_handle(cmd);
    assert(g_try_calls == 0 && g_remember_calls == 0);
    g_lease_ms = 0;
#endif
    cloud_cmd_handle(cmd);
    assert(g_try_calls == 1 && g_last_slot == 2 && g_remember_calls == 1);
    cJSON_Delete(cmd);

    // 4) Cold-boot 1970 & non-401/403 token errors must use CLOUD_NET_BACKOFF (5s base),
    //    never CLOUD_AUTH_BACKOFF (30s base).
    g_cred_ok = true;
    g_has_token = false;
    g_refresh_due = true;
    s_time_synced = false;
    g_mock_now = 15;
    g_sntp_wait_rc = ESP_FAIL;
    s_auth_fail = 0;
    s_net_fail = 0;
    g_http_open_calls = 0;
    run_one_task_sleep();
    assert(g_http_open_calls == 0);
    assert(s_auth_fail == 0 && s_net_fail == 1 && g_last_delay_ms == 10000);

    // Clock valid, but transport/502/429 fail -> still CLOUD_NET_BACKOFF (10s, 20s, 40s), s_auth_fail == 0.
    g_mock_now = 1763294400;
    s_time_synced = true;
    s_auth_fail = 0;
    s_net_fail = 0;
    g_http_open_rc = ESP_FAIL;
    run_one_task_sleep();
    assert(s_auth_fail == 0 && s_net_fail == 1 && g_last_delay_ms == 10000);

    g_http_open_rc = ESP_OK;
    g_http_status = 502;
    g_http_resp = "bad gateway";
    run_one_task_sleep();
    assert(s_auth_fail == 0 && s_net_fail == 2 && g_last_delay_ms == 20000);

    g_http_status = 429;
    g_http_resp = "rate limited";
    run_one_task_sleep();
    assert(s_auth_fail == 0 && s_net_fail == 3 && g_last_delay_ms == 40000);

    // Genuine HTTP 401 / 403 -> CLOUD_AUTH_BACKOFF (60s, 120s).
    g_http_status = 401;
    g_http_resp = "unauthorized";
    run_one_task_sleep();
    assert(s_auth_fail == 1 && g_last_delay_ms == 60000);

    g_http_status = 403;
    g_http_resp = "forbidden";
    run_one_task_sleep();
    assert(s_auth_fail == 2 && g_last_delay_ms == 120000);

    // Recovery on HTTP 200 clears s_auth_fail and s_net_fail.
    g_http_status = 200;
    g_http_resp = "{\"access_token\":\"fresh\",\"expires_in\":600}";
    run_one_task_sleep();
    assert(s_auth_fail == 0 && s_net_fail == 0 && s_online);

    puts("cloud_client host build/link/ntp/timeout/backoff PASS");
    return 0;
}
'''


def run(root, cjson):
    root, cjson = Path(root).resolve(), Path(cjson).resolve()
    for with_quality in (False, True):
        for max_ntp in (4, 1):
            with tempfile.TemporaryDirectory(prefix='piano-cloud-host-') as temp:
                work = Path(temp)
                (work / 'lwip').mkdir()
                (work / 'freertos').mkdir()
                for name, text in COMMON_HEADERS.items():
                    (work / name).write_text(text, encoding='utf-8')
                if with_quality:
                    for name, text in QUALITY_HEADERS.items():
                        (work / name).write_text(text, encoding='utf-8')
                (work / 'cloud_client.c').write_text(
                    (root / 'firmware/main/cloud_client.c').read_text(encoding='utf-8'),
                    encoding='utf-8',
                )
                harness = work / 'test_cloud.c'
                harness.write_text(HARNESS, encoding='utf-8')
                exe = work / 'cloud-test'
                cmd = [
                    'gcc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                    '-Wno-format', '-fsanitize=address,undefined',
                    '-DCONFIG_PIANO_HTTP_TIMEOUT_MS=5000',
                    '-DCONFIG_PIANO_HEARTBEAT_INTERVAL_S=60',
                    '-DCONFIG_PIANO_CLOUD_CMD_ACK_URL=1',
                    '-DCONFIG_PIANO_LOG_UPLOAD_BATCH=20',
                    f'-DCONFIG_LWIP_SNTP_MAX_SERVERS={max_ntp}',
                ]
                if with_quality:
                    cmd.append('-DCONFIG_PIANO_QUALITY_CHECK=1')
                cmd.extend([
                    '-I' + str(work),
                    '-I' + str(cjson),
                    str(harness),
                    str(cjson / 'cJSON.c'),
                    '-o', str(exe),
                ])
                subprocess.run(cmd, check=True, timeout=60)
                subprocess.run([str(exe)], check=True, timeout=30)
    print('PASS: cloud_client compiles/links/passes with/without CONFIG_PIANO_QUALITY_CHECK and MAX_SERVERS=4/1')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', default=str(ROOT))
    parser.add_argument('--cjson', required=True)
    args = parser.parse_args()
    run(args.root, args.cjson)
