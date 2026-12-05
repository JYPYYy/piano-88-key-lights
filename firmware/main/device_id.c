#include <stdio.h>
#include <string.h>

#include "device_id.h"

#include "esp_log.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "ident";

#define DEVICE_NVS_KEY_URL      "url"
#define DEVICE_NVS_KEY_SECRET   "secret"
#define DEVICE_NVS_KEY_CMDHIST  "cmdhist"

// 令牌过期前留出的提前量，避免刚好卡在边界上被服务器拒。
#define DEVICE_TOKEN_SKEW_S     30

static char    s_device_id[PIANO_DEVICE_ID_LEN];
static portMUX_TYPE s_token_lock = portMUX_INITIALIZER_UNLOCKED;
static char    s_token[PIANO_TOKEN_MAX];
static int64_t s_token_expire_us;   // esp_timer 单调时钟，不依赖尚未同步的墙钟

// 命令去重表：环形覆盖，最多记 PIANO_CMD_HISTORY_LEN 条。
typedef struct
{
    uint16_t next;                                              // 下一个写入位置
    char     ids[PIANO_CMD_HISTORY_LEN][PIANO_CMD_ID_MAX];
} device_cmd_hist_t;

esp_err_t device_id_init(void)
{
    uint8_t   mac[6];
    esp_err_t err;

    err = esp_read_mac(mac, ESP_MAC_WIFI_STA);
    if (err != ESP_OK)
    {
        return err;
    }
    snprintf(s_device_id, sizeof(s_device_id), "p%02x%02x%02x%02x%02x%02x",
             mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);

    ESP_LOGI(TAG, "+++ device_id=%s", s_device_id);
    return ESP_OK;
}

const char *device_id_get(void)
{
    return s_device_id;
}

esp_err_t device_cred_load(char *url, size_t url_len, char *secret, size_t secret_len)
{
    nvs_handle_t h;
    esp_err_t    err;

    err = nvs_open(PIANO_NVS_NS_IDENTITY, NVS_READONLY, &h);
    if (err != ESP_OK)
    {
        return err;
    }
    err = nvs_get_str(h, DEVICE_NVS_KEY_URL, url, &url_len);
    if (err == ESP_OK)
    {
        err = nvs_get_str(h, DEVICE_NVS_KEY_SECRET, secret, &secret_len);
    }
    nvs_close(h);
    return err;
}

esp_err_t device_cred_save(const char *url, const char *secret)
{
    nvs_handle_t h;
    esp_err_t    err;

    if (url == NULL || secret == NULL)
    {
        return ESP_ERR_INVALID_ARG;
    }
    // 只接受 https。禁止明文回落，也不给一个"临时先用 http"的口子。
    if (strncmp(url, "https://", 8) != 0)
    {
        ESP_LOGE(TAG, "!!! 服务器地址必须以 https:// 开头，已拒绝登记");
        return ESP_ERR_INVALID_ARG;
    }
    if (strlen(url) >= PIANO_URL_MAX || strlen(secret) >= PIANO_SECRET_MAX)
    {
        return ESP_ERR_INVALID_SIZE;
    }

    err = nvs_open(PIANO_NVS_NS_IDENTITY, NVS_READWRITE, &h);
    if (err != ESP_OK)
    {
        return err;
    }
    err = nvs_set_str(h, DEVICE_NVS_KEY_URL, url);
    if (err == ESP_OK)
    {
        err = nvs_set_str(h, DEVICE_NVS_KEY_SECRET, secret);
    }
    if (err == ESP_OK)
    {
        err = nvs_commit(h);
    }
    nvs_close(h);

    device_token_invalidate();

    // 只确认登记成功，不回显地址长度以外的任何凭据信息。
    ESP_LOGI(TAG, "+++ 已登记服务器与设备密钥（密钥不回显）");
    return err;
}

esp_err_t device_cred_clear(void)
{
    nvs_handle_t h;
    esp_err_t    err;

    err = nvs_open(PIANO_NVS_NS_IDENTITY, NVS_READWRITE, &h);
    if (err != ESP_OK)
    {
        return err;
    }
    nvs_erase_key(h, DEVICE_NVS_KEY_URL);
    nvs_erase_key(h, DEVICE_NVS_KEY_SECRET);
    err = nvs_commit(h);
    nvs_close(h);

    device_token_invalidate();
    ESP_LOGI(TAG, "+++ 已清除服务器登记信息");
    return err;
}

bool device_cred_present(void)
{
    char url[PIANO_URL_MAX];
    char secret[PIANO_SECRET_MAX];

    return device_cred_load(url, sizeof(url), secret, sizeof(secret)) == ESP_OK;
}

void device_token_set(const char *token, int valid_s)
{
    if (token == NULL || valid_s <= DEVICE_TOKEN_SKEW_S)
    {
        device_token_invalidate();
        return;
    }
    portENTER_CRITICAL(&s_token_lock);
    snprintf(s_token, sizeof(s_token), "%s", token);
    s_token_expire_us = esp_timer_get_time() + ((int64_t)(valid_s - DEVICE_TOKEN_SKEW_S) * 1000000LL);
    portEXIT_CRITICAL(&s_token_lock);
}

bool device_token_copy(char *token, size_t size)
{
    bool valid;
    if (token == NULL || size < PIANO_TOKEN_MAX) return false;
    portENTER_CRITICAL(&s_token_lock);
    valid = s_token[0] != '\0' && esp_timer_get_time() < s_token_expire_us;
    if (valid) memcpy(token, s_token, sizeof(s_token));
    else token[0] = '\0';
    portEXIT_CRITICAL(&s_token_lock);
    return valid;
}

bool device_token_refresh_due(uint32_t margin_s)
{
    bool due;
    portENTER_CRITICAL(&s_token_lock);
    due = s_token[0] == '\0' || s_token_expire_us - esp_timer_get_time() <=
          (int64_t)margin_s * 1000000LL;
    portEXIT_CRITICAL(&s_token_lock);
    return due;
}

const char *device_token_get(void)
{
    static char s_token_snap[PIANO_TOKEN_MAX];
    bool valid;
    portENTER_CRITICAL(&s_token_lock);
    valid = (s_token[0] != '\0' && esp_timer_get_time() < s_token_expire_us);
    if (valid) memcpy(s_token_snap, s_token, sizeof(s_token_snap));
    portEXIT_CRITICAL(&s_token_lock);
    return valid ? s_token_snap : NULL;
}

void device_token_invalidate(void)
{
    portENTER_CRITICAL(&s_token_lock);
    memset(s_token, 0, sizeof(s_token));
    s_token_expire_us = 0;
    portEXIT_CRITICAL(&s_token_lock);
}

// 读取去重表。没有记录时返回全零表，视为没执行过任何命令。
typedef struct
{
    uint32_t version;
    uint32_t reserved;
    int64_t retired_until;
    int64_t expires_at;
    char command_id[PIANO_CMD_ID_MAX];
} device_reboot_record_t;

static device_reboot_record_t s_reboot_record;
static bool s_reboot_loaded;
static bool s_reboot_storage_failed;
static bool s_reboot_local_pending;

static esp_err_t device_reboot_load(void)
{
    nvs_handle_t h;
    size_t size = sizeof(s_reboot_record);
    esp_err_t err;

    if (s_reboot_storage_failed)
    {
        return ESP_ERR_INVALID_STATE;
    }
    if (s_reboot_loaded)
    {
        return ESP_OK;
    }
    err = nvs_open(PIANO_NVS_NS_CMD, NVS_READONLY, &h);
    if (err == ESP_ERR_NVS_NOT_FOUND)
    {
        s_reboot_loaded = true;
        return ESP_OK;
    }
    if (err == ESP_OK)
    {
        err = nvs_get_blob(h, "reboot_v1", &s_reboot_record, &size);
        nvs_close(h);
        if (err == ESP_ERR_NVS_NOT_FOUND)
        {
            memset(&s_reboot_record, 0, sizeof(s_reboot_record));
            s_reboot_loaded = true;
            return ESP_OK;
        }
        if (err == ESP_OK && (size != sizeof(s_reboot_record) ||
            s_reboot_record.version != 1 || s_reboot_record.reserved != 0 ||
            s_reboot_record.retired_until < 0 ||
            s_reboot_record.expires_at <= s_reboot_record.retired_until ||
            s_reboot_record.command_id[0] == '\0' ||
            memchr(s_reboot_record.command_id, '\0', sizeof(s_reboot_record.command_id)) == NULL))
        {
            err = ESP_ERR_INVALID_STATE;
        }
    }
    s_reboot_storage_failed = (err != ESP_OK);
    s_reboot_loaded = (err == ESP_OK);
    return err;
}

esp_err_t device_reboot_prepare(const char *command_id, int64_t expires_at, int64_t now)
{
    device_reboot_record_t next = {0};
    nvs_handle_t h;
    esp_err_t err;

    if (command_id == NULL || command_id[0] == '\0' ||
        strlen(command_id) >= PIANO_CMD_ID_MAX || now <= 0 || expires_at <= now)
    {
        return ESP_ERR_INVALID_ARG;
    }
    err = device_reboot_load();
    if (err != ESP_OK)
    {
        return err;
    }
    if (expires_at <= s_reboot_record.retired_until)
    {
        return ESP_ERR_INVALID_STATE;
    }
    if (strcmp(command_id, s_reboot_record.command_id) == 0)
    {
        return (s_reboot_local_pending && expires_at == s_reboot_record.expires_at)
               ? ESP_OK : ESP_ERR_INVALID_STATE;
    }
    if (s_reboot_record.command_id[0] != '\0' && now <= s_reboot_record.expires_at)
    {
        return ESP_ERR_INVALID_STATE;
    }
    next.version = 1;
    next.retired_until = s_reboot_record.expires_at > s_reboot_record.retired_until
                         ? s_reboot_record.expires_at : s_reboot_record.retired_until;
    if (expires_at <= next.retired_until)
    {
        return ESP_ERR_INVALID_STATE;
    }
    next.expires_at = expires_at;
    snprintf(next.command_id, sizeof(next.command_id), "%s", command_id);
    err = nvs_open(PIANO_NVS_NS_CMD, NVS_READWRITE, &h);
    if (err == ESP_OK)
    {
        err = nvs_set_blob(h, "reboot_v1", &next, sizeof(next));
        if (err == ESP_OK)
        {
            err = nvs_commit(h);
        }
        nvs_close(h);
    }
    if (err != ESP_OK)
    {
        // 写入结果不确定时本次开机拒绝继续，不能假定旧记录仍在。
        s_reboot_storage_failed = true;
        s_reboot_local_pending = false;
        return err;
    }
    s_reboot_record = next;
    s_reboot_local_pending = true;
    return ESP_OK;
}

bool device_reboot_pending(char *command_id, size_t capacity, int64_t *expires_at)
{
    if (!s_reboot_local_pending || s_reboot_storage_failed || command_id == NULL ||
        expires_at == NULL || capacity <= strlen(s_reboot_record.command_id))
    {
        return false;
    }
    snprintf(command_id, capacity, "%s", s_reboot_record.command_id);
    *expires_at = s_reboot_record.expires_at;
    return true;
}

void device_reboot_finish(void)
{
    s_reboot_local_pending = false;
}

static esp_err_t device_cmd_hist_load(device_cmd_hist_t *hist)
{
    nvs_handle_t h;
    esp_err_t    err;
    size_t       len;

    memset(hist, 0, sizeof(*hist));

    err = nvs_open(PIANO_NVS_NS_CMD, NVS_READONLY, &h);
    if (err != ESP_OK)
    {
        return (err == ESP_ERR_NVS_NOT_FOUND) ? ESP_OK : err;
    }
    len = sizeof(*hist);
    err = nvs_get_blob(h, DEVICE_NVS_KEY_CMDHIST, hist, &len);
    nvs_close(h);

    if (err == ESP_ERR_NVS_NOT_FOUND || len != sizeof(*hist))
    {
        memset(hist, 0, sizeof(*hist));
        return ESP_OK;
    }
    return err;
}

bool device_cmd_seen(const char *command_id)
{
    device_cmd_hist_t hist;
    int               i;

    if (command_id == NULL || command_id[0] == '\0')
    {
        return false;
    }
    if (device_cmd_hist_load(&hist) != ESP_OK)
    {
        // 读不出历史时按"没见过"处理会放行重放，按"见过"处理会卡死正常命令。
        // 选择保守拒绝：宁可这轮不执行，等下轮服务器重发。
        ESP_LOGW(TAG, "!!! 命令去重表读取失败，本轮拒绝执行以防重放");
        return true;
    }
    for (i = 0; i < PIANO_CMD_HISTORY_LEN; i++)
    {
        if (strncmp(hist.ids[i], command_id, PIANO_CMD_ID_MAX - 1) == 0 && hist.ids[i][0] != '\0')
        {
            return true;
        }
    }
    return false;
}

esp_err_t device_cmd_remember(const char *command_id)
{
    device_cmd_hist_t hist;
    nvs_handle_t      h;
    esp_err_t         err;

    if (command_id == NULL || command_id[0] == '\0')
    {
        return ESP_ERR_INVALID_ARG;
    }
    err = device_cmd_hist_load(&hist);
    if (err != ESP_OK)
    {
        return err;
    }

    snprintf(hist.ids[hist.next % PIANO_CMD_HISTORY_LEN], PIANO_CMD_ID_MAX, "%s", command_id);
    hist.next = (uint16_t)((hist.next + 1) % PIANO_CMD_HISTORY_LEN);

    err = nvs_open(PIANO_NVS_NS_CMD, NVS_READWRITE, &h);
    if (err != ESP_OK)
    {
        return err;
    }
    err = nvs_set_blob(h, DEVICE_NVS_KEY_CMDHIST, &hist, sizeof(hist));
    if (err == ESP_OK)
    {
        err = nvs_commit(h);
    }
    nvs_close(h);
    return err;
}
