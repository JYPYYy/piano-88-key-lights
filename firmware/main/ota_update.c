#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "ota_update.h"
#include "manifest_verify.h"

#include "cloud_client.h"
#include "device_id.h"
#include "self_test.h"
#include "status_led.h"

#include "cJSON.h"
#include "esp_app_desc.h"
#include "esp_crt_bundle.h"
#include "esp_http_client.h"
#include "esp_flash_encrypt.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "ota";

#define OTA_TASK_STACK      10240
#define OTA_TASK_PRIO       3
#define OTA_MANIFEST_MAX    1536
#define OTA_VERSION_MAX     32
// 公网下载中途没数据不等于失败。按通用超时，6 次空读约合 90 秒真静默才判死。
#define OTA_READ_STALL_MAX  6
// 一次下载里允许的断线续传次数。槽只擦一次，每次带 Range 从已收字节接着下。
#define OTA_FETCH_TRIES     6
// 消耗防重放序列之前允许整包重来的次数；序列一旦消耗就必须重新授权，不再自试。
#define OTA_DOWNLOAD_TRIES  2
// 试运行确认期限（从上电算）：本地自检通过后，还必须在期限内和服务器成功心跳一次才 mark valid。
// 设备装在用户家里，唯一的升级通道就是网络；连不上服务器的新版本一旦 mark valid，
// 就只能等人拿串口救。这次试运行是刚通过网络下发的，旧版本当时连得上，到期仍连不上就回滚，
// 最坏结果是退回能联网的旧版本（同一序列已消耗，重推需要更高序列）。
// 15 分钟覆盖 Wi-Fi 重连、对时、换令牌和联网退避（单次最长约 6 分钟）的几轮重试。
#define OTA_TRIAL_ONLINE_DEADLINE_MS (15LL * 60 * 1000)
#define OTA_TRIAL_POLL_MS            1000

typedef enum
{
    OTA_TRIAL_WAIT = 0,
    OTA_TRIAL_CONFIRM,
    OTA_TRIAL_ROLLBACK,
} ota_trial_step_t;

static volatile bool s_busy;
static volatile bool s_request_pending;
static bool          s_pending_verify;
static char          s_target_version[OTA_VERSION_MAX];
// 取运行槽之外的那个槽。下载写入的目标就是它。
static const esp_partition_t *ota_target_partition(void)
{
    return esp_ota_get_next_update_partition(NULL);
}

// Schema 1 unsigned manifests are retired; schema 2 verifies before any slot write.

// 取一段镜像写进目标槽。*total 是已收字节数，既是续传起点也是写入偏移；
// 函数返回后 *total 就是这次之后的进度，失败也保留，交给上层带 Range 接着下。
static esp_err_t ota_fetch_from(const ota_manifest_t *mf, const char *base_url, const char *token,
                                const esp_partition_t *target, esp_ota_handle_t *handle,
                                bool *began, uint32_t *total)
{
    esp_http_client_config_t cfg = {0};
    esp_http_client_handle_t client = NULL;
    char url[PIANO_URL_MAX + 128];
    char auth[PIANO_TOKEN_MAX + 16];
    char range[48];
    static uint8_t buffer[4096];
    int count;
    int stalls = 0;        // 连续读到 0 字节的次数，收到数据后清零
    int status;
    int64_t content_length;
    int64_t expected;
    esp_err_t err = ESP_FAIL;

    snprintf(url, sizeof(url), "%s%s", base_url, mf->image_path);
    snprintf(auth, sizeof(auth), "Bearer %s", token);
    cfg.url = url;
    cfg.timeout_ms = CONFIG_PIANO_HTTP_TIMEOUT_MS;
    cfg.crt_bundle_attach = esp_crt_bundle_attach;
    cfg.skip_cert_common_name_check = false;
    cfg.disable_auto_redirect = true;
    cfg.transport_type = HTTP_TRANSPORT_OVER_SSL;
    client = esp_http_client_init(&cfg);
    if (!client) return ESP_ERR_NO_MEM;
    if (esp_http_client_set_header(client, "Authorization", auth) != ESP_OK) goto done;
    if (*total > 0)
    {
        snprintf(range, sizeof(range), "bytes=%" PRIu32 "-", *total);
        if (esp_http_client_set_header(client, "Range", range) != ESP_OK) goto done;
    }
    // Manual open/fetch/read: exactly one origin request. Never call perform,
    // set_redirection or esp_https_ota's response loop, which follows 3xx itself.
    if (esp_http_client_open(client, 0) != ESP_OK || esp_http_client_fetch_headers(client) < 0)
    {
        ESP_LOGE(TAG, "!!! 镜像连接或响应头失败（连接/TLS阶段），已收 %" PRIu32 " 字节", *total);
        goto done;
    }
    status = esp_http_client_get_status_code(client);
    if (*total > 0 && status == 200)
    {
        // 服务器没理会 Range，整包重发；退回从头写，不比原来差。
        ESP_LOGW(TAG, "!!! 服务器不支持断点续传，本次从头下载");
        if (*began) { esp_ota_abort(*handle); *began = false; } *total = 0;
    }
    else if (status != ((*total > 0) ? 206 : 200))
    {
        ESP_LOGE(TAG, "!!! 镜像下载 status=%d（已收 %" PRIu32 " 字节）", status, *total);
        goto done;
    }
    content_length = esp_http_client_get_content_length(client);
    expected = (int64_t)mf->size - (int64_t)*total;
    if (content_length != expected)
    {
        ESP_LOGE(TAG, "!!! 本段长度与预期不符：响应 %" PRId64 "，应为 %" PRId64,
                 content_length, expected);
        err = ESP_ERR_INVALID_SIZE;
        goto done;
    }
    // 响应确认可用之后才擦目标槽：那里装着回滚用的上一版固件，
    // 请求失败时不能白擦。续传时只擦这一次。
    if (!*began)
    {
        err = esp_ota_begin(target, mf->size, handle);
        if (err != ESP_OK)
        {
            ESP_LOGE(TAG, "!!! 打开目标槽失败 err=0x%x", (unsigned)err);
            goto done;
        }
        *began = true;
    }

    while (*total < mf->size)
    {
        size_t wanted = mf->size - *total;
        if (wanted > sizeof(buffer)) wanted = sizeof(buffer);
        count = esp_http_client_read(client, (char *)buffer, wanted);
        if (count < 0)
        {
            ESP_LOGE(TAG, "!!! 镜像读取出错，已收 %" PRIu32 "/%" PRIu32 " 字节", *total, mf->size);
            err = ESP_ERR_INVALID_RESPONSE;
            goto done;
        }
        if (count == 0)
        {
            // IDF 里读到 0 是本次超时内没等到数据（EAGAIN），连接还在，必须接着读。
            // 早先把 0 当致命错误，公网一次停顿就让整包白下，而且不留任何日志。
            if (esp_http_client_is_complete_data_received(client))
            {
                ESP_LOGE(TAG, "!!! 镜像提前结束，只收到 %" PRIu32 "/%" PRIu32 " 字节",
                         *total, mf->size);
                err = ESP_ERR_INVALID_SIZE;
                goto done;
            }
            if (++stalls > OTA_READ_STALL_MAX)
            {
                ESP_LOGE(TAG, "!!! 镜像下载持续无数据，已收 %" PRIu32 "/%" PRIu32 " 字节",
                         *total, mf->size);
                err = ESP_ERR_TIMEOUT;
                goto done;
            }
            ESP_LOGW(TAG, "!!! 镜像下载停顿 %d/%d，已收 %" PRIu32 "/%" PRIu32 " 字节，继续等待",
                     stalls, OTA_READ_STALL_MAX, *total, mf->size);
            continue;
        }
        stalls = 0;
        // 按偏移写：续传时前面的字节上一轮已经落盘，不能从头顺序写。
        err = esp_ota_write_with_offset(*handle, buffer, count, *total);
        if (err != ESP_OK)
        {
            ESP_LOGE(TAG, "!!! 写目标槽失败 err=0x%x，偏移 %" PRIu32, (unsigned)err, *total);
            goto done;
        }
        *total += count;
    }
    if (!esp_http_client_is_complete_data_received(client))
    {
        ESP_LOGE(TAG, "!!! 镜像字节数够但响应未完整结束");
        err = ESP_ERR_INVALID_SIZE;
        goto done;
    }
    err = ESP_OK;
done:
    esp_http_client_close(client);
    esp_http_client_cleanup(client);
    return err;
}

// 下载整个镜像并切槽。槽只擦一次，中途断线带 Range 接着下，不从头重来。
// consumed 置位表示本次已经消耗防重放序列，调用方不得再自行重下。
// 每条失败路径都留一行原因，OTA 不允许再出现无日志的静默退出。
static esp_err_t ota_download_and_write(const ota_manifest_t *mf, const char *base_url,
                                        const char *token, bool *consumed)
{
    esp_ota_handle_t handle = 0;
    esp_app_desc_t desc;
    const esp_partition_t *target = ota_target_partition();
    uint32_t total = 0;
    uint32_t previous;
    int attempt;
    esp_err_t err = ESP_FAIL;
    bool writing = false;   // 目标槽是否已擦；擦过才需要 abort

    // This P0 hash-before-end path is only validated for immediate plaintext writes.
    if (esp_flash_encryption_enabled())
    {
        ESP_LOGE(TAG, "!!! 已开启 Flash 加密，本下载路径不适用，拒绝更新");
        return ESP_ERR_NOT_SUPPORTED;
    }
    if (!target || mf->size > target->size || mf->slot_min_size > target->size)
    {
        ESP_LOGE(TAG, "!!! 目标槽放不下镜像：需要 %" PRIu32 " 字节，槽 %" PRIu32 " 字节",
                 mf->size, target ? (uint32_t)target->size : 0U);
        return ESP_ERR_INVALID_SIZE;
    }
    if (strncmp(base_url, "https://", 8) != 0)
    {
        ESP_LOGE(TAG, "!!! 服务器地址不是 https，拒绝下载");
        return ESP_ERR_INVALID_ARG;
    }

    for (attempt = 1; attempt <= OTA_FETCH_TRIES; attempt++)
    {
        previous = total;
        err = ota_fetch_from(mf, base_url, token, target, &handle, &writing, &total);
        if (err == ESP_OK)
        {
            break;
        }
        if (attempt < OTA_FETCH_TRIES)
        {
            ESP_LOGW(TAG, "!!! 第 %d/%d 段下载中断，已收 %" PRIu32 "/%" PRIu32 " 字节，续传重试",
                     attempt, OTA_FETCH_TRIES, total, mf->size);
            // 一点没收到就别急着立刻重连，给网络一点恢复时间。
            vTaskDelay(pdMS_TO_TICKS((total > previous) ? 1000 : 4000));
        }
    }
    if (err != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 镜像未下全，已收 %" PRIu32 "/%" PRIu32 " 字节", total, mf->size);
        goto done;
    }

    err = manifest_check_image(target, mf);
    if (err != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 回读目标槽校验不通过 err=0x%x（下载内容与清单摘要不一致）", (unsigned)err);
        goto done;
    }
    err = esp_ota_get_partition_description(target, &desc);
    if (err != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 目标槽没有可识别的应用描述 err=0x%x", (unsigned)err);
        goto done;
    }
    if (strncmp(desc.version, mf->version, sizeof(desc.version)))
    {
        ESP_LOGE(TAG, "!!! 镜像内版本与清单不符，拒绝切换");
        err = ESP_ERR_INVALID_VERSION;
        goto done;
    }
    // Consume before independent image verification/boot selection: even failed
    // end, set_boot or power loss needs a NEW higher sequence, never same retry.
    *consumed = true;
    err = manifest_record_attempt(mf);
    if (err != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 记录防重放序列失败 err=0x%x", (unsigned)err);
        goto done;
    }
    err = esp_ota_end(handle); // IDF independently verifies the signed image.
    writing = false; // esp_ota_end frees the handle even on verification failure.
    if (err == ESP_OK) err = esp_ota_set_boot_partition(target);
    if (err != ESP_OK)
        ESP_LOGE(TAG, "!!! OTA_ATTEMPT_CONSUMED: 请授权更高序列且不低于当前epoch的恢复版本 err=0x%x", err);
done:
    if (writing) esp_ota_abort(handle);
    return err;
}

// 取 manifest 再下载。整个流程任一步失败都保持当前版本继续运行。
static void ota_run_once(void)
{
    ota_manifest_t mf;
    char           base_url[PIANO_URL_MAX];
    char           manifest[OTA_MANIFEST_MAX];
    const char    *token;
    const char    *reason;
    esp_http_client_config_t cfg;
    esp_http_client_handle_t client;
    char           url[PIANO_URL_MAX + 64];
    char           auth[PIANO_TOKEN_MAX + 16];
    int            status;
    int            len;
    int            attempt;
    bool           consumed;   // 本次下载是否已消耗防重放序列
    esp_err_t      err;

    reason = "未知";
#if !defined(CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT) && !defined(CONFIG_SECURE_BOOT)
    // A build without independent ESP-IDF image signature verification cannot OTA.
    ESP_LOGE(TAG, "!!! 本构建未启用镜像验签，拒绝 OTA");
    return;
#endif
    if (!cloud_client_get_endpoint(base_url, sizeof(base_url), &token))
    {
        ESP_LOGW(TAG, "!!! 尚未取得服务器地址或令牌，本轮不更新");
        return;
    }

    snprintf(url, sizeof(url), "%s/api/v1/device/update/manifest", base_url);
    snprintf(auth, sizeof(auth), "Bearer %s", token);

    memset(&cfg, 0, sizeof(cfg));
    cfg.url = url;
    cfg.method = HTTP_METHOD_GET;
    cfg.timeout_ms = CONFIG_PIANO_HTTP_TIMEOUT_MS;
    cfg.crt_bundle_attach = esp_crt_bundle_attach;
    cfg.skip_cert_common_name_check = false;
    cfg.disable_auto_redirect = true;
    cfg.transport_type = HTTP_TRANSPORT_OVER_SSL;

    client = esp_http_client_init(&cfg);
    if (client == NULL)
    {
        return;
    }
    esp_http_client_set_header(client, "Authorization", auth);

    if (esp_http_client_open(client, 0) != ESP_OK || esp_http_client_fetch_headers(client) < 0)
    {
        esp_http_client_cleanup(client);
        ESP_LOGW(TAG, "!!! 取 manifest 失败");
        return;
    }
    status = esp_http_client_get_status_code(client);
    len = esp_http_client_read_response(client, manifest, sizeof(manifest) - 1);
    manifest[(len > 0) ? len : 0] = '\0';
    esp_http_client_close(client);
    esp_http_client_cleanup(client);

    if (len <= 0 || len >= (int)sizeof(manifest) - 1)
    {
        ESP_LOGW(TAG, "!!! manifest 长度无效");
        return;
    }
    if (status != 200)
    {
        ESP_LOGW(TAG, "!!! manifest status=%d", status);
        return;
    }
    if (!manifest_verify(manifest, (size_t)len, &mf, &reason))
    {
        ESP_LOGE(TAG, "!!! manifest 校验不通过：%s", reason);
        return;
    }
    if (strcmp(mf.version, piano_fw_version()) == 0)
    {
        ESP_LOGI(TAG, "+++ 服务器版本与当前一致，无需更新");
        return;
    }
    if (s_target_version[0] != '\0' && strcmp(mf.version, s_target_version) != 0)
    {
        ESP_LOGW(TAG, "!!! 命令指定 %s 但服务器清单是 %s，拒绝执行",
                 s_target_version, mf.version);
        return;
    }

    status_led_set(STATUS_LED_OTA_BUSY);
    for (attempt = 1; attempt <= OTA_DOWNLOAD_TRIES; attempt++)
    {
        consumed = false;
        err = ota_download_and_write(&mf, base_url, token, &consumed);
        if (err == ESP_OK)
        {
            ESP_LOGW(TAG, "[state] 更新完成，2 秒后重启进入新版本试运行");
            vTaskDelay(pdMS_TO_TICKS(2000));
            esp_restart();
        }
        // 序列已消耗就不能再自行重下，必须重新授权更高序列的版本。
        if (consumed)
        {
            break;
        }
        ESP_LOGW(TAG, "!!! 第 %d/%d 次下载未成功 err=0x%x，授权序列未消耗",
                 attempt, OTA_DOWNLOAD_TRIES, (unsigned)err);
        vTaskDelay(pdMS_TO_TICKS(3000));
    }
    ESP_LOGE(TAG, "!!! 更新未安装，继续运行 %s", piano_fw_version());
}

// 试运行每一轮的判定：本次上电有过成功心跳就确认；超过期限还没有就回滚；否则继续等。
static ota_trial_step_t ota_trial_step(uint32_t heartbeat_ok, int64_t uptime_ms)
{
    if (heartbeat_ok > 0)
    {
        return OTA_TRIAL_CONFIRM;
    }
    if (uptime_ms >= OTA_TRIAL_ONLINE_DEADLINE_MS)
    {
        return OTA_TRIAL_ROLLBACK;
    }
    return OTA_TRIAL_WAIT;
}

// 新版本试运行启动时的处理：本地自检通过、并且和服务器成功心跳一次，才 mark valid；
// 否则回滚。等待期间任何复位（看门狗、崩溃、断电）都由 bootloader 回滚到上一版。
static void ota_handle_pending_verify(void)
{
    const esp_partition_t *running;
    esp_ota_img_states_t   state;
    ota_trial_step_t       step;
    esp_err_t              err;

    running = esp_ota_get_running_partition();
    if (running == NULL || esp_ota_get_state_partition(running, &state) != ESP_OK)
    {
        return;
    }
    if (state != ESP_OTA_IMG_PENDING_VERIFY)
    {
        return;
    }
    s_pending_verify = true;
    ESP_LOGW(TAG, "[state] 新版本试运行中，开始本地自检（不依赖钢琴插入）");

    if (self_test_run() != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 自检失败，不 mark valid；立即回滚到上一个已批准版本");
        esp_ota_mark_app_invalid_rollback_and_reboot();
        // 只有另一槽不可用时才会返回；保持待确认，下次复位仍由 bootloader 处理。
        ESP_LOGE(TAG, "!!! 回滚未执行（另一槽不可用？），保持试运行待确认");
        return;
    }
    ESP_LOGW(TAG, "[state] 本地自检通过；等待与服务器成功心跳一次再 mark valid（期限 %lld 秒）",
             (long long)(OTA_TRIAL_ONLINE_DEADLINE_MS / 1000));

    for (;;)
    {
        step = ota_trial_step(cloud_client_heartbeat_ok(), esp_timer_get_time() / 1000);
        if (step == OTA_TRIAL_CONFIRM)
        {
            err = esp_ota_mark_app_valid_cancel_rollback();
            if (err != ESP_OK)
            {
                ESP_LOGE(TAG, "!!! mark valid 失败 err=0x%x，保持试运行待确认", (unsigned)err);
                return;
            }
            s_pending_verify = false;
            ESP_LOGW(TAG, "[state] 自检通过且服务器心跳成功，已 mark valid，本版本正式生效");
            return;
        }
        if (step == OTA_TRIAL_ROLLBACK)
        {
            ESP_LOGE(TAG, "!!! 试运行 %lld 秒内没有一次成功心跳，不 mark valid；回滚到上一版本",
                     (long long)(OTA_TRIAL_ONLINE_DEADLINE_MS / 1000));
            esp_ota_mark_app_invalid_rollback_and_reboot();
            ESP_LOGE(TAG, "!!! 回滚未执行（另一槽不可用？），保持试运行待确认");
            return;
        }
        vTaskDelay(pdMS_TO_TICKS(OTA_TRIAL_POLL_MS));
    }
}

static void ota_task(void *arg)
{
    (void)arg;

    ota_handle_pending_verify();

    for (;;)
    {
        if (s_request_pending)
        {
            s_request_pending = false;
            s_busy = true;
            ota_run_once();
            s_busy = false;
            s_target_version[0] = '\0';
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
}

esp_err_t ota_update_start(void)
{
    BaseType_t ok;

    ok = xTaskCreate(ota_task, "ota", OTA_TASK_STACK, NULL, OTA_TASK_PRIO, NULL);
    return (ok == pdPASS) ? ESP_OK : ESP_ERR_NO_MEM;
}

esp_err_t ota_update_request(const char *target_version)
{
    if (target_version == NULL || strlen(target_version) >= OTA_VERSION_MAX)
    {
        return ESP_ERR_INVALID_ARG;
    }
    if (s_busy || s_request_pending)
    {
        return ESP_ERR_INVALID_STATE;
    }
    // 试运行未确认时不叠加新的更新，避免把可回滚的旧版本冲掉。
    if (s_pending_verify)
    {
        return ESP_ERR_INVALID_STATE;
    }
    if (strcmp(target_version, piano_fw_version()) == 0)
    {
        return ESP_ERR_INVALID_VERSION;
    }

    snprintf(s_target_version, sizeof(s_target_version), "%s", target_version);
    s_request_pending = true;
    return ESP_OK;
}

esp_err_t ota_update_rollback(void)
{
    const esp_partition_t *other;
    esp_ota_img_states_t   state;
    esp_err_t              err;

    other = esp_ota_get_next_update_partition(NULL);
    if (other == NULL)
    {
        return ESP_ERR_NOT_FOUND;
    }
    if (esp_ota_get_state_partition(other, &state) != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 另一槽没有记录状态，可能从未写入过，拒绝切换");
        return ESP_ERR_NOT_FOUND;
    }
    if (state == ESP_OTA_IMG_INVALID || state == ESP_OTA_IMG_ABORTED)
    {
        ESP_LOGE(TAG, "!!! 另一槽标记为无效，拒绝切换过去");
        return ESP_ERR_INVALID_STATE;
    }

    err = esp_ota_set_boot_partition(other);
    if (err == ESP_OK)
    {
        ESP_LOGW(TAG, "[state] 已切换到 %s，请手动复位生效", other->label);
    }
    return err;
}

bool ota_update_busy(void)
{
    return s_busy;
}

bool ota_update_pending_verify(void)
{
    return s_pending_verify;
}
