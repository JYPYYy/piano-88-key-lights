#include <inttypes.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

#include "cloud_client.h"

#include "board_info.h"
#include "device_id.h"
#include "log_ring.h"
#include "ota_update.h"
#ifdef CONFIG_PIANO_QUALITY_CHECK
#include "practice_score.h"
#include "quality_link.h"
#endif
#include "status_led.h"
#include "wifi_sta.h"

#include "cJSON.h"
#include "esp_crt_bundle.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_netif_sntp.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "lwip/sockets.h"
#include "lwip/tcp.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "cloud";

#define CLOUD_RESP_MAX          2048
#define CLOUD_BODY_MAX          1024
#define CLOUD_LOG_BODY_MAX      2048
#define CLOUD_TASK_STACK        8192
#define CLOUD_TASK_PRIO         4
#define CLOUD_SNTP_WAIT_MS      15000

// 质检同步负责维持浏览器会话租约（服务器单次给 3 秒，设备侧带 10 秒 QUALITY_NETWORK_GRACE_US 宽限）。
// 隔墙弱信号（-77 dBm）经公网回源偶发 1.8~2.4 秒抖动，复用长连接放宽至 3.4 秒避免误杀重连；
// 新建连接含完整 TLS 握手，弱网常需 5~7 秒，恢复至 12 秒避免 6 秒掐死陷入 0x7002 握手死循环。
#define CLOUD_QUALITY_SYNC_PATH     "/api/v1/device/quality/sync"
#define CLOUD_QUALITY_SYNC_TIMEOUT_MS 3400
#define CLOUD_QUALITY_CONNECT_TIMEOUT_MS 12000

// 墙钟早于该时刻即视为未同步。TLS 证书有效期校验需要可信时间。
#define CLOUD_TIME_VALID_FLOOR  1735689600  // 2025-01-01T00:00:00Z

// 命令类型白名单。没有任意远程 shell、任意 URL 或脚本执行。
typedef enum
{
    CLOUD_CMD_UNKNOWN = 0,
    CLOUD_CMD_STATUS,
    CLOUD_CMD_SET_LOG_LEVEL,
    CLOUD_CMD_APPLY_UPDATE,
    CLOUD_CMD_REBOOT,
    CLOUD_CMD_WIFI_SLOT,
} cloud_cmd_type_t;

// 认证失败与网络失败必须分开退避：401 反复重试换令牌只会被服务器当攻击，
// 而网络抖动则应该较快重试。两个计数各自独立，互不影响。
#define CLOUD_AUTH_BACKOFF_BASE_S   30
#define CLOUD_AUTH_BACKOFF_MAX_S    1800
#define CLOUD_NET_BACKOFF_BASE_S    5
#define CLOUD_NET_BACKOFF_MAX_S     300

static char     s_resp[CLOUD_RESP_MAX];
static char     s_body[CLOUD_LOG_BODY_MAX];
static char     s_base_url[PIANO_URL_MAX];
static portMUX_TYPE s_endpoint_lock = portMUX_INITIALIZER_UNLOCKED;
static _Atomic uint32_t s_log_batch_lines; // 已出环但尚未获得服务器确认的行数。
static _Atomic uint32_t s_log_target_dropped; // 更换目标时未确认旧批次的丢弃行数。
static bool     s_online;
static uint32_t s_heartbeat_ok;
static bool     s_time_synced;
static uint32_t s_ntp_cursor;
static bool     s_reboot_pending;
static uint32_t s_auth_fail;    // 连续认证失败次数
static uint32_t s_net_fail;     // 连续网络失败次数

static const char *const CLOUD_NTP_SERVERS[] = {
    "ntp.aliyun.com",
    "ntp.tencent.com",
    "cn.pool.ntp.org",
    "pool.ntp.org",
};
#define CLOUD_NTP_SERVER_COUNT (sizeof(CLOUD_NTP_SERVERS) / sizeof(CLOUD_NTP_SERVERS[0]))

static bool cloud_time_is_valid(void)
{
    if (s_time_synced)
    {
        return true;
    }
    if (time(NULL) > CLOUD_TIME_VALID_FLOOR)
    {
        s_time_synced = true;
        return true;
    }
    return false;
}

// 退避加抖动，避免多台设备在同一秒集体重连。
static uint32_t cloud_backoff_s(uint32_t fails, uint32_t base_s, uint32_t max_s)
{
    uint32_t shift;
    uint32_t value;

    shift = (fails > 6) ? 6 : fails;
    value = base_s << shift;
    if (value > max_s)
    {
        value = max_s;
    }
    return value + (esp_random() % ((value / 4) + 1));
}

static cloud_cmd_type_t cloud_cmd_type_of(const char *name)
{
    if (name == NULL)
    {
        return CLOUD_CMD_UNKNOWN;
    }
    if (strcmp(name, "status") == 0)
    {
        return CLOUD_CMD_STATUS;
    }
    if (strcmp(name, "set_log_level") == 0)
    {
        return CLOUD_CMD_SET_LOG_LEVEL;
    }
    if (strcmp(name, "apply_update") == 0)
    {
        return CLOUD_CMD_APPLY_UPDATE;
    }
    if (strcmp(name, "reboot") == 0)
    {
        return CLOUD_CMD_REBOOT;
    }
    if (strcmp(name, "wifi_slot") == 0)
    {
        return CLOUD_CMD_WIFI_SLOT;
    }
    return CLOUD_CMD_UNKNOWN;
}

// 取服务器暂存的一组待配置 Wi-Fi 并写入指定槽位。口令只在本函数的局部缓冲里
// 停留到交给 wifi_sta 为止：不进命令表、不进日志、不进心跳。
// 只保存不切换；要不要切网由单独的 try 命令决定。
static bool cloud_wifi_slot_fetch(uint8_t slot, const char *token, const char **reason)
{
    char   response[512];
    cJSON *root;
    cJSON *ssid_item;
    cJSON *pass_item;
    cJSON *slot_item;
    int    status;
    bool   ok = false;

    status = cloud_client_request(HTTP_METHOD_GET, "/api/v1/device/wifi/pending", token, NULL,
                                  response, sizeof(response));
    if (status != 200)
    {
        *reason = (status == 404) ? "服务器没有待下发的配置" : "取配置失败";
        memset(response, 0, sizeof(response));
        return false;
    }
    root = cJSON_Parse(response);
    memset(response, 0, sizeof(response));
    if (root == NULL)
    {
        *reason = "配置内容无法解析";
        return false;
    }
    slot_item = cJSON_GetObjectItem(root, "slot");
    ssid_item = cJSON_GetObjectItem(root, "ssid");
    pass_item = cJSON_GetObjectItem(root, "password");
    if (cJSON_IsNumber(slot_item) && (uint8_t)slot_item->valuedouble == slot &&
        cJSON_IsString(ssid_item) && cJSON_IsString(pass_item))
    {
        ok = (wifi_sta_slot_save(slot, ssid_item->valuestring, pass_item->valuestring, false) == ESP_OK);
        if (!ok)
        {
            *reason = "配置无法写入该槽位";
        }
    }
    else
    {
        *reason = "待下发配置与目标槽位不符";
    }
    // 解析树里有明文口令，用完立即销毁，不留给后面的代码。
    cJSON_Delete(root);
    return ok;
}

// 发一次 HTTPS 请求。响应写入调用方缓冲，返回 HTTP 状态码；传输失败返回负值。
// 只在这一处配置 TLS，保证所有出站通道走同一套证书校验策略。
int cloud_client_request(esp_http_client_method_t method, const char *path, const char *bearer,
                         const char *body, char *response, size_t response_size)
{
    esp_http_client_handle_t connection = NULL;
    int status = cloud_client_request_reuse(&connection, method, path, bearer, body,
                                           response, response_size);
    if (connection != NULL) esp_http_client_cleanup(connection);
    return status;
}

// normalized_url 中 scheme://host:port 那一段的长度。没有路径时就是整条。
static size_t cloud_origin_len(const char *normalized)
{
    const char *slash = strchr(normalized + strlen("https://"), '/');
    return (slash != NULL) ? (size_t)(slash - normalized) : strlen(normalized);
}

int cloud_client_request_reuse(esp_http_client_handle_t *connection,
                              esp_http_client_method_t method, const char *path,
                              const char *bearer, const char *body,
                              char *response, size_t response_size)
{
    esp_http_client_config_t cfg;
    esp_http_client_handle_t client;
    char                     previous_url[PIANO_URL_MAX + 64];
    char                     normalized_url[PIANO_URL_MAX + 72];
    const char              *authority_end;
    char                     url[PIANO_URL_MAX + 64];
    char                     auth[PIANO_TOKEN_MAX + 16];
    int                      status;
    int                      read_len;
    int                      body_len;
    int64_t                  started_at, opened_at, written_at, headers_at, finished_at;
    static int64_t           quality_timing_at;
    esp_err_t                err;
    bool                     reused;          // 本次是否复用了已建立的连接
    bool                     quality_sync;    // 本次是否是带 3 秒租约的质检同步

    if (response == NULL || response_size == 0)
    {
        return -1;
    }
    // 固件下载期间整条链路让给 OTA。半秒一次的质检同步会不断重建 TLS 连接，
    // 和 1MB 镜像抢带宽，实测能把整包拖死；这时租约本来就该断，灯必须灭。
    if (strcmp(path, CLOUD_QUALITY_SYNC_PATH) == 0 && ota_update_busy())
    {
        if (*connection != NULL)
        {
            esp_http_client_cleanup(*connection);
            *connection = NULL;
        }
        return -7;
    }

    portENTER_CRITICAL(&s_endpoint_lock);
    snprintf(url, sizeof(url), "%s%s", s_base_url, path);
    status = s_base_url[0] != '\0';
    portEXIT_CRITICAL(&s_endpoint_lock);
    if (!status) return -1;

    memset(&cfg, 0, sizeof(cfg));
    cfg.url = url;
    cfg.method = method;
    cfg.timeout_ms = CONFIG_PIANO_HTTP_TIMEOUT_MS;
    cfg.crt_bundle_attach = esp_crt_bundle_attach;   // 校验证书链
    cfg.skip_cert_common_name_check = false;         // 同时校验主机名
    cfg.disable_auto_redirect = true;                // 不跟随重定向，避免被引到任意地址
    cfg.transport_type = HTTP_TRANSPORT_OVER_SSL;
    cfg.keep_alive_enable = true;
    cfg.keep_alive_idle = 15;
    cfg.keep_alive_interval = 5;
    cfg.keep_alive_count = 3;

    snprintf(normalized_url, sizeof(normalized_url), "%s", url);
    authority_end = strchr(url + strlen("https://"), '/');
    if (authority_end != NULL &&
        memchr(url + strlen("https://"), ':', authority_end - url - strlen("https://")) == NULL)
    {
        snprintf(normalized_url, sizeof(normalized_url), "%.*s:443%s",
                 (int)(authority_end - url), url, authority_end);
    }
    client = *connection;
    if (client != NULL)
    {
        // 只比 scheme://host:port。比整条 URL 的话，同一台服务器换个路径就会重建连接，
        // 一次 TLS 握手这条链路要好几秒；取谱七页曾因此白白重建七次。
        size_t origin = cloud_origin_len(normalized_url);
        if (esp_http_client_get_url(client, previous_url, sizeof(previous_url)) != ESP_OK ||
            strlen(previous_url) < origin ||
            strncmp(previous_url, normalized_url, origin) != 0 ||
            // 前缀相同还不够：a.example.com 不能匹配上 a.example.com.evil.com。
            (previous_url[origin] != '\0' && previous_url[origin] != '/') ||
            esp_http_client_set_url(client, normalized_url) != ESP_OK)
        {
            esp_http_client_cleanup(client);
            client = NULL;
            *connection = NULL;
        }
    }
    reused = (client != NULL);
    if (client == NULL) client = esp_http_client_init(&cfg);
    if (client == NULL) return -1;
    *connection = client;
    quality_sync = (strcmp(path, CLOUD_QUALITY_SYNC_PATH) == 0);
    // 每次请求都显式设定，避免同一连接换路径后沿用上一次的超时。
    esp_http_client_set_timeout_ms(client, quality_sync ?
                                   (reused ? CLOUD_QUALITY_SYNC_TIMEOUT_MS : CLOUD_QUALITY_CONNECT_TIMEOUT_MS)
                                   : CONFIG_PIANO_HTTP_TIMEOUT_MS);
    esp_http_client_set_method(client, method);
    esp_http_client_delete_header(client, "Authorization");
    esp_http_client_set_header(client, "Content-Type", "application/json");
    if (bearer != NULL)
    {
        snprintf(auth, sizeof(auth), "Bearer %s", bearer);
        esp_http_client_set_header(client, "Authorization", auth);
    }

    body_len = (body != NULL) ? (int)strlen(body) : 0;
    started_at = esp_timer_get_time();
    err = esp_http_client_open(client, body_len);
    opened_at = esp_timer_get_time();
    if (err != ESP_OK)
    {
        // 仅 SDK 错误码；不打印 URL、请求头、请求体或响应，沿用调用侧退避。
        ESP_LOGW(TAG, "!!! HTTPS open err=0x%x（连接/TLS阶段，非HTTP状态）", (unsigned)err);
        esp_http_client_cleanup(client);
        *connection = NULL;
        return -2;
    }
    if (quality_sync)
    {
        // 请求头与快照分开写入，质检小包不能等上一包确认后再发送。
        int no_delay = 1;
        int socket_fd = esp_http_client_get_socket(client);
        if (socket_fd < 0 || setsockopt(socket_fd, IPPROTO_TCP, TCP_NODELAY,
                                        &no_delay, sizeof(no_delay)) != 0)
        {
            esp_http_client_cleanup(client);
            *connection = NULL;
            return -6;
        }
    }
    if (body_len > 0 && esp_http_client_write(client, body, body_len) != body_len)
    {
        esp_http_client_close(client);
        esp_http_client_cleanup(client);
        *connection = NULL;
        return -3;
    }
    written_at = esp_timer_get_time();
    if (esp_http_client_fetch_headers(client) < 0)
    {
        esp_http_client_close(client);
        esp_http_client_cleanup(client);
        *connection = NULL;
        return -4;
    }

    headers_at = esp_timer_get_time();
    status = esp_http_client_get_status_code(client);
    read_len = esp_http_client_read_response(client, response, (int)response_size - 1);
    finished_at = esp_timer_get_time();
    if (quality_sync &&
        finished_at - started_at >= 1000000 &&
        (quality_timing_at == 0 || started_at - quality_timing_at >= 5000000))
    {
        ESP_LOGW(TAG, "质检HTTP分段 status=%d open=%" PRId64 " write=%" PRId64
                 " headers=%" PRId64 " read=%" PRId64 " ms",
                 status, (opened_at - started_at) / 1000, (written_at - opened_at) / 1000,
                 (headers_at - written_at) / 1000, (finished_at - headers_at) / 1000);
        quality_timing_at = started_at;
    }
    response[(read_len > 0) ? read_len : 0] = '\0';

    if (read_len < 0 || !esp_http_client_is_complete_data_received(client))
    {
        esp_http_client_cleanup(client);
        *connection = NULL;
        response[0] = '\0';
        return -5;
    }
    if (status >= 200 && status < 300)
    {
        // 拿到 IP 不算数，能跟服务器走完一个来回才算这组配置可用。
        // 用任意一次成功往返而不是只等心跳：心跳默认 60 秒一次，试切等不起。
        wifi_sta_notify_server_reachable();
    }
    return status;
}

static int cloud_http_do(esp_http_client_method_t method, const char *path,
                         const char *bearer, const char *body)
{
    static esp_http_client_handle_t s_cloud_conn;
    bool had_conn;
    int status;
    if (ota_update_busy())
    {
        if (s_cloud_conn != NULL)
        {
            esp_http_client_cleanup(s_cloud_conn);
            s_cloud_conn = NULL;
        }
        return cloud_client_request(method, path, bearer, body, s_resp, sizeof(s_resp));
    }
    had_conn = (s_cloud_conn != NULL);
    status = cloud_client_request_reuse(&s_cloud_conn, method, path, bearer, body, s_resp, sizeof(s_resp));
    if (status < 0 && had_conn)
    {
        status = cloud_client_request_reuse(&s_cloud_conn, method, path, bearer, body, s_resp, sizeof(s_resp));
    }
    return status;
}

// 用 bootstrap 密钥换短寿访问令牌。密钥只从 NVS 读到栈上，用完即清。
static bool cloud_token_refresh(int *out_status)
{
    char      secret[PIANO_SECRET_MAX];
    char      url[PIANO_URL_MAX];
    cJSON    *root;
    cJSON    *tok;
    cJSON    *exp;
    int       status;
    bool      ok;

    ok = false;
    if (out_status != NULL)
    {
        *out_status = -1;
    }
    if (device_cred_load(url, sizeof(url), secret, sizeof(secret)) != ESP_OK)
    {
        return false;
    }
    snprintf(s_body, sizeof(s_body),
             "{\"device_id\":\"%s\",\"secret\":\"%s\",\"board\":\"%s\",\"app_version\":\"%s\"}",
             device_id_get(), secret, PIANO_BOARD_ID, piano_fw_version());
    memset(secret, 0, sizeof(secret));

    status = cloud_http_do(HTTP_METHOD_POST, "/api/v1/device/token", NULL, s_body);
    if (out_status != NULL)
    {
        *out_status = status;
    }
    memset(s_body, 0, sizeof(s_body));

    if (status != 200)
    {
        ESP_LOGW(TAG, "!!! 换取令牌失败 status=%d", status);
        return false;
    }

    root = cJSON_Parse(s_resp);
    if (root == NULL)
    {
        return false;
    }
    tok = cJSON_GetObjectItem(root, "access_token");
    exp = cJSON_GetObjectItem(root, "expires_in");
    if (cJSON_IsString(tok) && cJSON_IsNumber(exp))
    {
        device_token_set(tok->valuestring, exp->valueint);
        ok = true;
        ESP_LOGI(TAG, "+++ 已取得短寿令牌，有效 %d 秒（令牌不回显）", exp->valueint);
    }
    cJSON_Delete(root);
    return ok;
}

// 校验并执行一条命令。任一校验不过都只 ack 拒绝，不执行。
static void cloud_cmd_handle(cJSON *cmd)
{
    cJSON           *id_item;
    cJSON           *type_item;
    cJSON           *dev_item;
    cJSON           *exp_item;
    cJSON           *param_item;
    cloud_cmd_type_t type;
    const char      *cmd_id;
    const char      *reason;
    const char      *token;
    const char      *action;      // wifi_slot 参数，形如 save2 / try2
    uint8_t          slot;        // 上述参数解析出的槽位
    char             ack[256];
    time_t           now;
    bool             accepted;

    reason = NULL;
    accepted = false;

    id_item = cJSON_GetObjectItem(cmd, "command_id");
    type_item = cJSON_GetObjectItem(cmd, "type");
    dev_item = cJSON_GetObjectItem(cmd, "device_id");
    exp_item = cJSON_GetObjectItem(cmd, "expires_at");
    param_item = cJSON_GetObjectItem(cmd, "param");

    if (!cJSON_IsString(id_item) || strlen(id_item->valuestring) >= PIANO_CMD_ID_MAX)
    {
        return;   // 连 command_id 都没有就无法 ack，直接忽略
    }
    cmd_id = id_item->valuestring;

    if (!cJSON_IsString(dev_item) || strcmp(dev_item->valuestring, device_id_get()) != 0)
    {
        reason = "device_id 不匹配";
    }
    else if (!cJSON_IsNumber(exp_item))
    {
        reason = "缺少 expires_at";
    }
    else if (!s_time_synced)
    {
        reason = "设备时钟未同步，无法判断有效期";
    }
    else if ((now = time(NULL), (double)now > exp_item->valuedouble))
    {
        reason = "命令已过期";
    }
    else if (device_cmd_seen(cmd_id))
    {
        // 重复下发同一条命令只执行一次，但仍要回 ack，让服务器能收敛。
        reason = "已执行过，幂等忽略";
    }
    else
    {
        type = cloud_cmd_type_of(cJSON_IsString(type_item) ? type_item->valuestring : NULL);
        switch (type)
        {
        case CLOUD_CMD_STATUS:
            accepted = true;
            board_info_log();
            break;

        case CLOUD_CMD_SET_LOG_LEVEL:
            if (cJSON_IsString(param_item))
            {
                if (strcmp(param_item->valuestring, "error") == 0)
                {
                    esp_log_level_set("*", ESP_LOG_ERROR);
                    accepted = true;
                }
                else if (strcmp(param_item->valuestring, "warn") == 0)
                {
                    esp_log_level_set("*", ESP_LOG_WARN);
                    accepted = true;
                }
                else if (strcmp(param_item->valuestring, "info") == 0)
                {
                    esp_log_level_set("*", ESP_LOG_INFO);
                    accepted = true;
                }
                else
                {
                    reason = "日志级别不在白名单内";
                }
            }
            else
            {
                reason = "缺少日志级别参数";
            }
            break;

        case CLOUD_CMD_APPLY_UPDATE:
            if (!cJSON_IsString(param_item))
            {
                reason = "缺少目标版本";
            }
            else
            {
                // 只在设备空闲时激活。这里的空闲判断是本地状态，不是服务器说了算。
                accepted = (ota_update_request(param_item->valuestring) == ESP_OK);
                if (!accepted)
                {
                    reason = "设备当前不接受更新";
                }
            }
            break;

        case CLOUD_CMD_REBOOT:
            // 重启独立持久化；ACK 由本轮心跳结束后的待确认路径发送。
            if (exp_item->valuedouble > 0 && exp_item->valuedouble < 9007199254740992.0 &&
                (double)(int64_t)exp_item->valuedouble == exp_item->valuedouble)
            {
                (void)device_reboot_prepare(cmd_id, (int64_t)exp_item->valuedouble, (int64_t)now);
            }
            return;

        case CLOUD_CMD_WIFI_SLOT:
            // 参数只带动作和槽位，例如 save2 / try2；口令另走鉴权通道取。
            if (!cJSON_IsString(param_item))
            {
                reason = "缺少槽位动作参数";
            }
            else
            {
                action = param_item->valuestring;
                slot = 0;
                if (strncmp(action, "save", 4) == 0)
                {
                    slot = (uint8_t)(action[4] - '0');
                }
                else if (strncmp(action, "try", 3) == 0)
                {
                    slot = (uint8_t)(action[3] - '0');
                }

                if (slot < 1 || slot > WIFI_SLOT_COUNT)
                {
                    reason = "槽位动作不在白名单内";
                }
                else if (strncmp(action, "save", 4) == 0)
                {
                    token = device_token_get();
                    if (token == NULL)
                    {
                        reason = "尚未取得令牌，稍后重试";
                    }
                    else
                    {
                        reason = "保存失败";
                        accepted = cloud_wifi_slot_fetch(slot, token, &reason);
                    }
                }
#ifdef CONFIG_PIANO_QUALITY_CHECK
                else if (quality_link_lease_ms() > 0)
                {
                    // 质检还在被浏览器控制时不换网，避免切网中旧控制继续。
                    reason = "质检进行中，先停止再试切";
                }
#endif
                else
                {
                    accepted = (wifi_sta_slot_try(slot) == ESP_OK);
                    if (!accepted)
                    {
                        reason = "该槽位没有可用配置";
                    }
                }
            }
            break;

        case CLOUD_CMD_UNKNOWN:
        default:
            reason = "命令类型不在白名单内";
            break;
        }
    }

    if (accepted)
    {
        device_cmd_remember(cmd_id);
        ESP_LOGI(TAG, "[state] 命令 %s 已接受", cmd_id);
    }
    else
    {
        ESP_LOGW(TAG, "!!! 命令 %s 被拒绝：%s", cmd_id, (reason != NULL) ? reason : "未知原因");
    }

    token = device_token_get();
    if (token != NULL)
    {
        snprintf(ack, sizeof(ack),
                 "{\"device_id\":\"%s\",\"command_id\":\"%s\",\"status\":\"%s\",\"detail\":\"%s\"}",
                 device_id_get(), cmd_id, accepted ? "done" : "rejected",
                 (reason != NULL) ? reason : "");
        cloud_http_do(HTTP_METHOD_POST, "/api/v1/device/commands/ack", token, ack);
    }
}

static void cloud_reboot_ack(void)
{
    char command_id[PIANO_CMD_ID_MAX];
    int64_t expires_at;
    const char *token;
    cJSON *body;
    cJSON *reply;
    cJSON *id;
    cJSON *status;
    char *text;
    int http_status;
    bool confirmed;

    if (s_reboot_pending || !s_time_synced ||
        !device_reboot_pending(command_id, sizeof(command_id), &expires_at))
    {
        return;
    }
    if ((int64_t)time(NULL) >= expires_at)
    {
        device_reboot_finish();
        return;
    }
    token = device_token_get();
    if (token == NULL)
    {
        return;
    }
    body = cJSON_CreateObject();
    if (body == NULL)
    {
        return;
    }
    if (cJSON_AddStringToObject(body, "device_id", device_id_get()) == NULL ||
        cJSON_AddStringToObject(body, "command_id", command_id) == NULL ||
        cJSON_AddStringToObject(body, "status", "done") == NULL)
    {
        cJSON_Delete(body);
        return;
    }
    text = cJSON_PrintUnformatted(body);
    cJSON_Delete(body);
    if (text == NULL)
    {
        return;
    }
    http_status = cloud_http_do(HTTP_METHOD_POST, "/api/v1/device/commands/ack", token, text);
    cJSON_free(text);
    if (http_status != 200)
    {
        return;
    }
    reply = cJSON_Parse(s_resp);
    if (reply == NULL)
    {
        return;
    }
    id = cJSON_GetObjectItemCaseSensitive(reply, "command_id");
    status = cJSON_GetObjectItemCaseSensitive(reply, "status");
    confirmed = cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(reply, "ok")) &&
                cJSON_IsString(id) && strcmp(id->valuestring, command_id) == 0 &&
                cJSON_IsString(status) && strcmp(status->valuestring, "done") == 0;
    cJSON_Delete(reply);
    if (confirmed && s_time_synced && (int64_t)time(NULL) < expires_at)
    {
        device_reboot_finish();
        s_reboot_pending = true;
    }
}

// 一次心跳。上报诊断状态，取回待执行命令与服务器时间。
#ifdef CONFIG_PIANO_QUALITY_CHECK
// 心跳捎回的曲目线索：只有 score_id、组数、页数，谱子本体另走一条请求。
// 字段缺失或格式不对就当没带，手里那首照旧。
static void cloud_practice_hint(const cJSON *root)
{
    const cJSON *practice = cJSON_GetObjectItem(root, "practice");
    const cJSON *score;
    const cJSON *groups;
    const cJSON *pages;

    if (!cJSON_IsObject(practice))
    {
        practice_score_note_none();
        return;
    }
    score = cJSON_GetObjectItem(practice, "score_id");
    groups = cJSON_GetObjectItem(practice, "group_count");
    pages = cJSON_GetObjectItem(practice, "page_count");
    if (!cJSON_IsString(score) || !cJSON_IsNumber(groups) || !cJSON_IsNumber(pages))
    {
        practice_score_note_none();
        return;
    }
    practice_score_note_assignment(score->valuestring, (uint16_t)groups->valuedouble,
                                   (uint16_t)pages->valuedouble);
}
#endif

static bool cloud_heartbeat(const char *token)
{
    board_info_t info;
    cJSON       *root;
    cJSON       *cmds;
    cJSON       *item;
    wifi_sta_slots_t slots;
    uint32_t     sync_failures = 0;
    uint32_t     sync_fail_total = 0;
    int          sync_status = 0;
    char         board_json[512];
    int          status;
    int          i;
    int          count;

    (void)info;
    if (board_info_to_json(board_json, sizeof(board_json)) == 0)
    {
        return false;
    }

    wifi_sta_slots_read(&slots);
#ifdef CONFIG_PIANO_QUALITY_CHECK
    // 质检通道卡住时设备日志可能还没传上来，心跳是另一条能看见它的路。
    quality_link_sync_health(&sync_failures, &sync_status, &sync_fail_total);
#endif
    snprintf(s_body, sizeof(s_body),
             "{\"device_id\":\"%s\",%s,\"uptime_s\":%" PRId64 ",\"wifi_rssi\":%d,"
             "\"wifi_disconnects\":%" PRIu32 ",\"log_pending\":%u,\"log_dropped\":%" PRIu32 ","
             "\"quality_sync_fail\":%" PRIu32 ",\"quality_sync_status\":%d,"
             "\"quality_sync_fail_total\":%" PRIu32 ","
             "\"wifi_slots\":{\"preferred\":%u,\"confirmed\":%u,\"pending\":%u,\"active\":%u,"
             "\"last_result\":%u,\"ssid1\":\"%s\",\"ssid2\":\"%s\"}}",
             device_id_get(), board_json, esp_timer_get_time() / 1000000LL,
             wifi_sta_rssi(), wifi_sta_disconnect_count(),
             (unsigned)cloud_client_log_pending(), cloud_client_log_dropped(),
             sync_failures, sync_status, sync_fail_total,
             (unsigned)slots.preferred, (unsigned)slots.confirmed, (unsigned)slots.pending,
             (unsigned)slots.active, (unsigned)slots.last_result,
             slots.present[0] ? slots.ssid[0] : "", slots.present[1] ? slots.ssid[1] : "");

    status = cloud_http_do(HTTP_METHOD_POST, "/api/v1/device/heartbeat", token, s_body);
    if (status == 401 || status == 403)
    {
        // 被拒是认证问题，不是网络问题，走认证退避那条线。
        ESP_LOGW(TAG, "!!! 心跳被拒 status=%d，作废本地令牌并按认证退避重试", status);
        device_token_invalidate();
        s_auth_fail++;
        return false;
    }
    if (status != 200)
    {
        ESP_LOGW(TAG, "!!! 心跳失败 status=%d", status);
        return false;
    }

    s_heartbeat_ok++;

    root = cJSON_Parse(s_resp);
    if (root == NULL)
    {
        return true;   // 心跳本身成功，只是响应体不可解析，不影响在线判定
    }
    if (!s_time_synced)
    {
        cJSON *srv_time = cJSON_GetObjectItem(root, "server_time");
        if (!cJSON_IsNumber(srv_time)) srv_time = cJSON_GetObjectItem(root, "timestamp");
        if (cJSON_IsNumber(srv_time) && (time_t)srv_time->valuedouble > CLOUD_TIME_VALID_FLOOR)
        {
            struct timeval tv = {.tv_sec = (time_t)srv_time->valuedouble, .tv_usec = 0};
            settimeofday(&tv, NULL);
            s_time_synced = true;
            ESP_LOGI(TAG, "+++ 通过心跳响应回退同步时钟");
        }
    }
#ifdef CONFIG_PIANO_QUALITY_CHECK
    cloud_practice_hint(root);
#endif
    cmds = cJSON_GetObjectItem(root, "commands");
    if (cJSON_IsArray(cmds))
    {
        count = cJSON_GetArraySize(cmds);
        for (i = 0; i < count; i++)
        {
            item = cJSON_GetArrayItem(cmds, i);
            if (cJSON_IsObject(item))
            {
                cloud_cmd_handle(item);
            }
        }
    }
    cJSON_Delete(root);
    return true;
}

// 单一cloud任务保留未确认批次；响应丢失时可能重复，复位仍会丢失RAM日志。
uint32_t cloud_client_log_pending(void)
{
    return (uint32_t)log_ring_pending() + atomic_load(&s_log_batch_lines);
}

uint32_t cloud_client_log_dropped(void)
{
    return log_ring_dropped() + atomic_load(&s_log_target_dropped);
}

static bool cloud_upload_logs(const char *token)
{
    static char pending[CLOUD_LOG_BODY_MAX];
    static char destination[PIANO_URL_MAX];
    char   lines[CLOUD_LOG_BODY_MAX - 256];
    size_t taken;
    int status;

    // 旧批次不跨服务器重发；计入丢弃后允许新目标继续上传。
    if (pending[0] != '\0' && strcmp(destination, s_base_url) != 0)
    {
        s_log_target_dropped += s_log_batch_lines;
        s_log_batch_lines = 0;
        pending[0] = '\0';
    }
    if (pending[0] == '\0')
    {
        if (log_ring_pending() == 0)
        {
            return false;
        }
        log_ring_take_json(lines, sizeof(lines), CONFIG_PIANO_LOG_UPLOAD_BATCH, &taken);
        if (taken == 0)
        {
            return false;
        }
        s_log_batch_lines = taken;
        snprintf(destination, sizeof(destination), "%s", s_base_url);
        snprintf(pending, sizeof(pending),
                 "{\"device_id\":\"%s\",\"dropped\":%" PRIu32 ",\"lines\":%s}",
                 device_id_get(), cloud_client_log_dropped(), lines);
    }
    status = cloud_http_do(HTTP_METHOD_POST, "/api/v1/device/logs", token, pending);
    if (status == 200)
    {
        pending[0] = '\0';
        s_log_batch_lines = 0;
        return true;
    }
    return false;
}

static void cloud_upload_log_round(const char *token)
{
    // 重启优先于日志；最多两批，避免持续产生日志拖住云任务。
    for (unsigned batch = 0; batch < 2 && !s_reboot_pending; batch++)
    {
        if (!cloud_upload_logs(token))
        {
            break;
        }
    }
}

// SNTP 多源对时（国内源优先 + 海外池兜底）。TLS 证书有效期校验需要可信时间，冷启动先解决这一步。
static void cloud_sync_time(void)
{
    esp_sntp_config_t cfg = ESP_NETIF_SNTP_DEFAULT_CONFIG(CLOUD_NTP_SERVERS[0]);
    size_t            max_slots = sizeof(cfg.servers) / sizeof(cfg.servers[0]);
    size_t            count = CLOUD_NTP_SERVER_COUNT < max_slots ? CLOUD_NTP_SERVER_COUNT : max_slots;
    size_t            i;

    if (cloud_time_is_valid())
    {
        return;
    }
    cfg.num_of_servers = count;
    for (i = 0; i < count; i++)
    {
        cfg.servers[i] = CLOUD_NTP_SERVERS[(s_ntp_cursor + i) % CLOUD_NTP_SERVER_COUNT];
    }
    s_ntp_cursor = (s_ntp_cursor + 1U) % CLOUD_NTP_SERVER_COUNT;
    if (esp_netif_sntp_init(&cfg) != ESP_OK)
    {
        ESP_LOGW(TAG, "!!! SNTP 初始化失败，本轮未对时");
        return;
    }
    if (esp_netif_sntp_sync_wait(pdMS_TO_TICKS(CLOUD_SNTP_WAIT_MS)) == ESP_OK &&
        cloud_time_is_valid())
    {
        ESP_LOGI(TAG, "+++ 时钟已同步");
    }
    else
    {
        // 对不上时间时不降级、不跳过证书校验，只如实报告并继续重试。
        ESP_LOGW(TAG, "!!! SNTP 对时超时，证书有效期校验可能失败；不会因此跳过 TLS 校验");
    }
    esp_netif_sntp_deinit();
}

static void cloud_client_task(void *arg)
{
    const char *token;
    char        url[PIANO_URL_MAX];
    char        secret[PIANO_SECRET_MAX];
    uint32_t    wait_s;
    int         token_status;

    (void)arg;

    for (;;)
    {
        if (!wifi_sta_is_connected())
        {
            s_online = false;
            status_led_set(wifi_sta_creds_present() ? STATUS_LED_WIFI_CONNECTING
                                                    : STATUS_LED_NO_WIFI_CONFIG);
            vTaskDelay(pdMS_TO_TICKS(2000));
            continue;
        }

        if (device_cred_load(url, sizeof(url), secret, sizeof(secret)) != ESP_OK)
        {
            memset(secret, 0, sizeof(secret));
            status_led_set(STATUS_LED_NO_WIFI_CONFIG);
            vTaskDelay(pdMS_TO_TICKS(5000));
            continue;
        }
        memset(secret, 0, sizeof(secret));
        portENTER_CRITICAL(&s_endpoint_lock);
        snprintf(s_base_url, sizeof(s_base_url), "%s", url);
        portEXIT_CRITICAL(&s_endpoint_lock);

        cloud_sync_time();
        if (!cloud_time_is_valid())
        {
            cloud_sync_time();
            if (!cloud_time_is_valid() && device_token_get() == NULL)
            {
                s_net_fail++;
                wait_s = cloud_backoff_s(s_net_fail, CLOUD_NET_BACKOFF_BASE_S,
                                         CLOUD_NET_BACKOFF_MAX_S);
                ESP_LOGW(TAG, "!!! 时钟尚未同步，跳过冷启动令牌握手，%" PRIu32 " 秒后快重试对时",
                         wait_s);
                s_online = false;
                status_led_set(STATUS_LED_OFFLINE);
                vTaskDelay(pdMS_TO_TICKS(wait_s * 1000));
                continue;
            }
        }

        token = device_token_get();
        // 提前两轮心跳续期；失败时仍允许使用尚未过期的旧令牌。
        if (device_token_refresh_due(180))
        {
            bool refreshed = cloud_token_refresh(&token_status);
            token = device_token_get();
            if (!refreshed && token == NULL)
            {
                // 仅真 HTTP 401/403 且时钟可信时走认证长退避；未对时/TLS/网络/5xx 一律走 5s 网络快退避。
                if ((token_status == 401 || token_status == 403) && cloud_time_is_valid())
                {
                    s_auth_fail++;
                    wait_s = cloud_backoff_s(s_auth_fail, CLOUD_AUTH_BACKOFF_BASE_S,
                                             CLOUD_AUTH_BACKOFF_MAX_S);
                    ESP_LOGW(TAG, "!!! 连续第 %" PRIu32 " 次换取令牌被拒(status=%d)，%" PRIu32 " 秒后再试",
                             s_auth_fail, token_status, wait_s);
                }
                else
                {
                    s_net_fail++;
                    wait_s = cloud_backoff_s(s_net_fail, CLOUD_NET_BACKOFF_BASE_S,
                                             CLOUD_NET_BACKOFF_MAX_S);
                    ESP_LOGW(TAG, "!!! 换取令牌网络/服务暂不可用(status=%d)，%" PRIu32 " 秒后快重试",
                             token_status, wait_s);
                }
                s_online = false;
                status_led_set(STATUS_LED_OFFLINE);
                vTaskDelay(pdMS_TO_TICKS(wait_s * 1000));
                continue;
            }
            if (refreshed)
            {
                s_auth_fail = 0;
            }
            token = device_token_get();
        }

        if (token != NULL && cloud_heartbeat(token))
        {
            if (!s_online)
            {
                ESP_LOGI(TAG, "[state] 心跳HTTP成功，累计成功 %" PRIu32, s_heartbeat_ok);
            }
            s_online = true;
            s_net_fail = 0;
            status_led_set(STATUS_LED_ONLINE);
            cloud_reboot_ack();
            cloud_upload_log_round(token);
#ifdef CONFIG_PIANO_QUALITY_CHECK
            // 心跳之后才取谱：那时才知道服务器指派的是哪一首。
            practice_score_round(token);
#endif
        }
        else
        {
            s_online = false;
            s_net_fail++;
            status_led_set(STATUS_LED_OFFLINE);
        }

        if (s_reboot_pending)
        {
            ESP_LOGW(TAG, "[state] 收到已批准的重启命令，2 秒后重启");
            vTaskDelay(pdMS_TO_TICKS(2000));
            esp_restart();
        }

        if (s_net_fail > 0)
        {
            wait_s = cloud_backoff_s(s_net_fail, CLOUD_NET_BACKOFF_BASE_S, CLOUD_NET_BACKOFF_MAX_S);
        }
        else
        {
            // 正常心跳也带抖动，避免多台设备踩同一秒。
            wait_s = (uint32_t)CONFIG_PIANO_HEARTBEAT_INTERVAL_S;
            wait_s += esp_random() % ((wait_s / 5) + 1);
        }
        for (uint32_t slice = 0; slice < wait_s * 2 && !s_reboot_pending; slice++)
        {
#ifdef CONFIG_PIANO_QUALITY_CHECK
            if (s_online && practice_score_needs_round())
            {
                token = device_token_get();
                if (token != NULL) practice_score_round(token);
            }
#endif
            vTaskDelay(pdMS_TO_TICKS(500));
        }
    }
}

esp_err_t cloud_client_start(void)
{
    BaseType_t ok;

    ok = xTaskCreate(cloud_client_task, "cloud", CLOUD_TASK_STACK, NULL, CLOUD_TASK_PRIO, NULL);
    return (ok == pdPASS) ? ESP_OK : ESP_ERR_NO_MEM;
}

bool cloud_client_is_online(void)
{
    return s_online;
}

uint32_t cloud_client_heartbeat_ok(void)
{
    return s_heartbeat_ok;
}

bool cloud_client_time_synced(void)
{
    return s_time_synced;
}

bool cloud_client_get_endpoint(char *url, size_t url_len, const char **token)
{
    const char *t;

    if (url == NULL || token == NULL || s_base_url[0] == '\0')
    {
        return false;
    }
    t = device_token_get();
    if (t == NULL)
    {
        return false;
    }
    snprintf(url, url_len, "%s", s_base_url);
    *token = t;
    return true;
}
