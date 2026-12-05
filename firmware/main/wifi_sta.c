#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "wifi_sta.h"

#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "nvs.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

static const char *TAG = "wifi";

#define WIFI_NVS_KEY_SSID   "ssid"
#define WIFI_NVS_KEY_PASS   "pass"
// 两组配置的槽位键；旧的单组键保留不动，回退到旧固件时仍能连上原网络。
#define WIFI_NVS_KEY_PREF     "pref"   // 首选槽位
#define WIFI_NVS_KEY_OK       "ok"     // 最近确认能联系服务器的槽位
#define WIFI_NVS_KEY_PENDING  "pend"   // 正在试切、尚未确认的槽位

// 退避从 2 秒起翻倍，上限由 Kconfig 控制。频繁重连既费电也打扰路由器。
#define WIFI_BACKOFF_START_S    2

// 单槽连接尝试的上限。超时就换另一组，不永久卡在密码错误的那一组。
#define WIFI_ATTEMPT_TIMEOUT_US   15000000ULL
// 试切后必须在这段时间内确认能联系服务器，否则回退到原来可用的那一组。
// 必须明显大于 CONFIG_PIANO_HEARTBEAT_INTERVAL_S（默认 60 秒）：取 60 秒时
// 确认赶不上心跳，连得上的网络也会被误判回退，实测踩过。
#define WIFI_TRIAL_CONFIRM_US    180000000ULL
// 监督定时器周期。只做单调时间比较，不在回调里做重活。
#define WIFI_SUPERVISOR_US         1000000ULL
// 断线后换到另一组的等待。只为把驱动调用挪出事件回调，不是退避。
#define WIFI_ROTATE_DELAY_US       1000000ULL

// 一组配置。口令只在内存里停留到写进驱动为止，不打印也不上报。
typedef struct
{
    char ssid[PIANO_WIFI_SSID_MAX];
    char pass[PIANO_WIFI_PASS_MAX];
    bool present;
} wifi_slot_creds_t;

static bool             s_connected;
static bool             s_started;
static uint32_t         s_disconnect_count;
static uint32_t         s_backoff_s = WIFI_BACKOFF_START_S;
static esp_timer_handle_t s_retry_timer;
static esp_timer_handle_t s_supervisor_timer;

static uint8_t          s_active_slot;         // 正在尝试或已连接的槽位，0 表示没有可用配置
static uint8_t          s_tried_mask;          // 本轮已试过的槽位位图，两组都试过才加退避
static uint64_t         s_attempt_deadline_us; // 本次连接尝试的截止，0 表示不在尝试
static uint8_t          s_trial_slot;          // 正在试切的槽位，0 表示不在试切
static uint64_t         s_trial_deadline_us;   // 试切确认截止
static uint8_t          s_last_result;         // 最近一次试切结果，用于上报
static SemaphoreHandle_t s_lock;

static void wifi_lock(void)
{
    if (s_lock == NULL)
    {
        s_lock = xSemaphoreCreateMutex();
    }
    if (s_lock != NULL)
    {
        (void)xSemaphoreTake(s_lock, portMAX_DELAY);
    }
}

static void wifi_unlock(void)
{
    if (s_lock != NULL)
    {
        (void)xSemaphoreGive(s_lock);
    }
}

static void wifi_sta_try_connect_locked(void);
static void wifi_sta_attempt_slot_locked(uint8_t slot);

static uint8_t wifi_slot_u8(const char *key, uint8_t fallback)
{
    nvs_handle_t h;
    uint8_t      value;

    if (nvs_open(PIANO_NVS_NS_WIFI, NVS_READONLY, &h) != ESP_OK)
    {
        return fallback;
    }
    if (nvs_get_u8(h, key, &value) != ESP_OK)
    {
        value = fallback;
    }
    nvs_close(h);
    return value;
}

static esp_err_t wifi_slot_set_u8(const char *key, uint8_t value)
{
    nvs_handle_t h;
    esp_err_t    err;

    err = nvs_open(PIANO_NVS_NS_WIFI, NVS_READWRITE, &h);
    if (err != ESP_OK)
    {
        return err;
    }
    err = nvs_set_u8(h, key, value);
    if (err == ESP_OK)
    {
        err = nvs_commit(h);
    }
    nvs_close(h);
    return err;
}

// 读一个槽位。没登记时返回 present=false，调用方据此跳过该槽。
static void wifi_slot_load(uint8_t slot, wifi_slot_creds_t *out)
{
    nvs_handle_t h;
    size_t       len;
    char         key[8];

    memset(out, 0, sizeof(*out));
    if (slot < 1 || slot > WIFI_SLOT_COUNT)
    {
        return;
    }
    if (nvs_open(PIANO_NVS_NS_WIFI, NVS_READONLY, &h) != ESP_OK)
    {
        return;
    }
    snprintf(key, sizeof(key), "s%u", (unsigned)slot);
    len = sizeof(out->ssid);
    if (nvs_get_str(h, key, out->ssid, &len) == ESP_OK && out->ssid[0] != '\0')
    {
        out->present = true;
        snprintf(key, sizeof(key), "p%u", (unsigned)slot);
        len = sizeof(out->pass);
        if (nvs_get_str(h, key, out->pass, &len) != ESP_OK)
        {
            out->pass[0] = '\0';
        }
    }
    nvs_close(h);
}

// 写一个槽位。SSID 与口令一起提交，避免只写一半导致该槽半坏。
static esp_err_t wifi_slot_store(uint8_t slot, const char *ssid, const char *pass)
{
    nvs_handle_t h;
    esp_err_t    err;
    char         key[8];

    if (slot < 1 || slot > WIFI_SLOT_COUNT || ssid == NULL || ssid[0] == '\0' ||
        strlen(ssid) >= PIANO_WIFI_SSID_MAX)
    {
        return ESP_ERR_INVALID_ARG;
    }
    if (pass != NULL && strlen(pass) >= PIANO_WIFI_PASS_MAX)
    {
        return ESP_ERR_INVALID_SIZE;
    }
    err = nvs_open(PIANO_NVS_NS_WIFI, NVS_READWRITE, &h);
    if (err != ESP_OK)
    {
        return err;
    }
    snprintf(key, sizeof(key), "s%u", (unsigned)slot);
    err = nvs_set_str(h, key, ssid);
    if (err == ESP_OK)
    {
        snprintf(key, sizeof(key), "p%u", (unsigned)slot);
        err = nvs_set_str(h, key, (pass != NULL) ? pass : "");
    }
    if (err == ESP_OK)
    {
        err = nvs_commit(h);
    }
    nvs_close(h);
    return err;
}

// 旧版本只存一组 ssid/pass。首次运行迁到槽1，迁移成功前不动旧键；
// 旧键之后也保留，万一回退到旧固件仍然连得上原来的网络。
static void wifi_slots_migrate(void)
{
    wifi_slot_creds_t slot1;
    nvs_handle_t      h;
    size_t            len;
    char              ssid[PIANO_WIFI_SSID_MAX];
    char              pass[PIANO_WIFI_PASS_MAX];

    wifi_slot_load(1, &slot1);
    if (slot1.present)
    {
        return;
    }
    if (nvs_open(PIANO_NVS_NS_WIFI, NVS_READONLY, &h) != ESP_OK)
    {
        return;
    }
    len = sizeof(ssid);
    if (nvs_get_str(h, WIFI_NVS_KEY_SSID, ssid, &len) != ESP_OK || ssid[0] == '\0')
    {
        nvs_close(h);
        return;
    }
    len = sizeof(pass);
    if (nvs_get_str(h, WIFI_NVS_KEY_PASS, pass, &len) != ESP_OK)
    {
        pass[0] = '\0';
    }
    nvs_close(h);

    if (wifi_slot_store(1, ssid, pass) == ESP_OK)
    {
        (void)wifi_slot_set_u8(WIFI_NVS_KEY_PREF, 1);
        (void)wifi_slot_set_u8(WIFI_NVS_KEY_OK, 1);
        ESP_LOGW(TAG, "[state] 旧单组配置已迁到槽1，旧键保留以便回退");
    }
}

// 退避定时器回调。只发起一次连接尝试，不在回调里做重活。
static void wifi_sta_retry_cb(void *arg)
{
    (void)arg;
    wifi_lock();
    wifi_sta_try_connect_locked();
    wifi_unlock();
}

static void wifi_sta_schedule_retry_locked(unsigned reason)
{
    uint32_t delay_s;

    if (s_retry_timer == NULL)
    {
        return;
    }
    // 退避加抖动，避免路由器重启后多台设备在同一秒集体重连。
    delay_s = s_backoff_s + (esp_random() % ((s_backoff_s / 4) + 1));

    esp_timer_stop(s_retry_timer);
    esp_timer_start_once(s_retry_timer, (uint64_t)delay_s * 1000000ULL);

    // 只记录 IDF 原因码，不含 SSID/BSSID/口令；沿用重连退避事件频率。
    ESP_LOGI(TAG, "[state] 断线 reason=%u，%" PRIu32 " 秒后重试", reason, delay_s);

    s_backoff_s *= 2;
    if (s_backoff_s > (uint32_t)CONFIG_PIANO_WIFI_MAX_BACKOFF_S)
    {
        s_backoff_s = (uint32_t)CONFIG_PIANO_WIFI_MAX_BACKOFF_S;
    }
}

// 本轮还没试过、且已登记的下一个槽位；两组都试过返回 0，由调用方加退避。
static uint8_t wifi_sta_next_slot_locked(void)
{
    wifi_slot_creds_t creds;
    uint8_t           preferred;
    uint8_t           order[WIFI_SLOT_COUNT];
    unsigned          i;

    // 试切期间唯一候选就是目标槽。切换自身会触发一次断开事件，这时若还按常规
    // 轮转，1 秒后就把连接抢去另一组，试切必然失败（实测 err=0x3006）。
    if (s_trial_slot != 0)
    {
        return s_trial_slot;
    }
    preferred = wifi_slot_u8(WIFI_NVS_KEY_PREF, 1);
    if (preferred < 1 || preferred > WIFI_SLOT_COUNT)
    {
        preferred = 1;
    }
    order[0] = preferred;
    order[1] = (preferred == 1) ? 2 : 1;
    for (i = 0; i < WIFI_SLOT_COUNT; i++)
    {
        if (s_tried_mask & (uint8_t)(1u << order[i]))
        {
            continue;
        }
        wifi_slot_load(order[i], &creds);
        if (creds.present)
        {
            return order[i];
        }
        s_tried_mask |= (uint8_t)(1u << order[i]);
    }
    return 0;
}

// 把某一槽写进驱动并发起连接。口令只进驱动配置，任何日志都不打印它。
static void wifi_sta_attempt_slot_locked(uint8_t slot)
{
    wifi_config_t     cfg;
    wifi_slot_creds_t creds;
    esp_err_t         err;

    wifi_slot_load(slot, &creds);
    if (!creds.present)
    {
        return;
    }

    // 驱动结构里 ssid 32 字节、password 64 字节，且不要求以 0 结尾。
    // cfg 已整体清零，按字段容量拷贝即可，不用 snprintf 去凑结尾。
    memset(&cfg, 0, sizeof(cfg));
    memcpy(cfg.sta.ssid, creds.ssid, strnlen(creds.ssid, sizeof(cfg.sta.ssid)));
    memcpy(cfg.sta.password, creds.pass, strnlen(creds.pass, sizeof(cfg.sta.password)));
    cfg.sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    cfg.sta.pmf_cfg.capable = true;
    memset(&creds, 0, sizeof(creds));

    err = esp_wifi_set_config(WIFI_IF_STA, &cfg);
    memset(&cfg, 0, sizeof(cfg));
    if (err != ESP_OK)
    {
        // 现场没有串口可救，配网失败只记录并等下一轮，绝不 abort 重启。
        ESP_LOGE(TAG, "!!! 槽%u 写入驱动失败 err=0x%x，本轮跳过",
                 (unsigned)slot, (unsigned)err);
        return;
    }

    s_active_slot = slot;
    s_tried_mask |= (uint8_t)(1u << slot);
    s_attempt_deadline_us = (uint64_t)esp_timer_get_time() + WIFI_ATTEMPT_TIMEOUT_US;

    if (!s_started)
    {
        err = esp_wifi_start();
        if (err != ESP_OK)
        {
            ESP_LOGE(TAG, "!!! Wi-Fi 启动失败 err=0x%x", (unsigned)err);
            return;
        }
        // IDF 默认的最小省电会跟着 DTIM 周期休眠，小包往返出现秒级抖动，
        // 质检 3 秒租约和 OTA 下载都撑不住。本机长期 USB 供电，直接关省电。
        (void)esp_wifi_set_ps(WIFI_PS_NONE);
        s_started = true;
    }
    else
    {
        esp_wifi_disconnect();
        esp_wifi_connect();
    }
    ESP_LOGI(TAG, "[state] 开始连接槽%u 的 Wi-Fi", (unsigned)slot);
}

// 选下一个候选槽并连接。两组都试过就退避后从首选重新轮转。
static void wifi_sta_try_connect_locked(void)
{
    uint8_t slot;

    wifi_slots_migrate();
    slot = wifi_sta_next_slot_locked();
    if (slot == 0)
    {
        s_tried_mask = 0;
        s_attempt_deadline_us = 0;
        slot = wifi_sta_next_slot_locked();
        if (slot == 0)
        {
            s_active_slot = 0;
            ESP_LOGW(TAG, "+++ 未登记 Wi-Fi，等待串口 wifi-set 命令；本地功能不受影响");
            return;
        }
        wifi_sta_schedule_retry_locked(0);
        return;
    }
    wifi_sta_attempt_slot_locked(slot);
}

// 试切没在期限内确认时回到原来可用的那一组，避免换网后永久失联。
static void wifi_sta_trial_rollback_locked(const char *why)
{
    uint8_t fallback;

    fallback = wifi_slot_u8(WIFI_NVS_KEY_OK, 0);
    ESP_LOGW(TAG, "!!! 槽%u 试切未确认（%s），回退到槽%u",
             (unsigned)s_trial_slot, why, (unsigned)fallback);
    s_trial_slot = 0;
    s_trial_deadline_us = 0;
    s_last_result = WIFI_TRIAL_ROLLED_BACK;
    (void)wifi_slot_set_u8(WIFI_NVS_KEY_PENDING, 0);
    if (fallback >= 1 && fallback <= WIFI_SLOT_COUNT)
    {
        (void)wifi_slot_set_u8(WIFI_NVS_KEY_PREF, fallback);
    }
    s_tried_mask = 0;
    s_backoff_s = WIFI_BACKOFF_START_S;
    wifi_sta_try_connect_locked();
}

// 一秒一次的监督。只比较单调时间，超时就换槽或回退，不在这里做网络重活。
static void wifi_sta_supervisor_cb(void *arg)
{
    uint64_t now;

    (void)arg;
    wifi_lock();
    now = (uint64_t)esp_timer_get_time();

    if (!s_connected && s_attempt_deadline_us != 0 && now >= s_attempt_deadline_us)
    {
        // 这一组连不上（超时，多半是找不到或密码不对），换另一组。
        ESP_LOGW(TAG, "!!! 槽%u 连接超时，改试另一组", (unsigned)s_active_slot);
        s_attempt_deadline_us = 0;
        wifi_sta_try_connect_locked();
        wifi_unlock();
        return;
    }
    if (s_trial_slot != 0 && s_trial_deadline_us != 0 && now >= s_trial_deadline_us)
    {
        wifi_sta_trial_rollback_locked("超时未联系到服务器");
    }
    wifi_unlock();
}

static void wifi_sta_event_handler(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    const wifi_event_sta_disconnected_t *disconnected;

    (void)arg;

    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START)
    {
        esp_wifi_connect();
    }
    else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED)
    {
        wifi_lock();
        if (s_connected)
        {
            s_disconnect_count++;
        }
        s_connected = false;
        disconnected = (const wifi_event_sta_disconnected_t *)data;
        // 还有没试过的槽就很快换一组，不必等完整退避；两组都试过才退避。
        // 两条路径都只是排定时器：驱动调用一律留在定时器任务里执行。
        if (wifi_sta_next_slot_locked() != 0)
        {
            if (s_retry_timer != NULL)
            {
                esp_timer_stop(s_retry_timer);
                esp_timer_start_once(s_retry_timer, WIFI_ROTATE_DELAY_US);
            }
        }
        else
        {
            s_tried_mask = 0;
            s_attempt_deadline_us = 0;
            wifi_sta_schedule_retry_locked((disconnected != NULL) ? disconnected->reason : 0);
        }
        wifi_unlock();
    }
    else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP)
    {
        wifi_lock();
        s_connected = true;
        s_backoff_s = WIFI_BACKOFF_START_S;
        s_tried_mask = 0;
        s_attempt_deadline_us = 0;
        // 拿到 IP 只说明进了这个网络，还不算这组配置可用；确认要等联系上服务器。
        ESP_LOGI(TAG, "[state] 已连接并取得 IP，累计断线 %" PRIu32 " 次", s_disconnect_count);
        wifi_unlock();
    }
}

esp_err_t wifi_sta_init(void)
{
    wifi_init_config_t   init_cfg = WIFI_INIT_CONFIG_DEFAULT();
    esp_timer_create_args_t timer_args;
    uint8_t              stale;

    if (s_lock == NULL)
    {
        s_lock = xSemaphoreCreateMutex();
        if (s_lock == NULL)
        {
            return ESP_ERR_NO_MEM;
        }
    }

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    ESP_ERROR_CHECK(esp_wifi_init(&init_cfg));

    // 配网信息由本模块自己存 NVS，不用驱动自带存储，避免两处状态不一致。
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));

    ESP_ERROR_CHECK(esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                                        wifi_sta_event_handler, NULL, NULL));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                                        wifi_sta_event_handler, NULL, NULL));

    memset(&timer_args, 0, sizeof(timer_args));
    timer_args.callback = wifi_sta_retry_cb;
    timer_args.name = "wifi_retry";
    ESP_ERROR_CHECK(esp_timer_create(&timer_args, &s_retry_timer));

    memset(&timer_args, 0, sizeof(timer_args));
    timer_args.callback = wifi_sta_supervisor_cb;
    timer_args.name = "wifi_super";
    ESP_ERROR_CHECK(esp_timer_create(&timer_args, &s_supervisor_timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(s_supervisor_timer, WIFI_SUPERVISOR_US));

    wifi_lock();
    // 上一次试切没确认就掉电了：按未确认处理，回到已确认的那一组再开机连。
    stale = wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0);
    if (stale != 0)
    {
        uint8_t confirmed = wifi_slot_u8(WIFI_NVS_KEY_OK, 0);
        ESP_LOGW(TAG, "!!! 上次槽%u 试切未确认就掉电，按已确认的槽%u 启动",
                 (unsigned)stale, (unsigned)confirmed);
        (void)wifi_slot_set_u8(WIFI_NVS_KEY_PENDING, 0);
        if (confirmed >= 1 && confirmed <= WIFI_SLOT_COUNT)
        {
            (void)wifi_slot_set_u8(WIFI_NVS_KEY_PREF, confirmed);
        }
        s_last_result = WIFI_TRIAL_ROLLED_BACK;
    }

    wifi_sta_try_connect_locked();
    wifi_unlock();
    return ESP_OK;
}

esp_err_t wifi_sta_creds_save(const char *ssid, const char *pass)
{
    nvs_handle_t h;
    esp_err_t    err;

    if (ssid == NULL || ssid[0] == '\0' || strlen(ssid) >= PIANO_WIFI_SSID_MAX)
    {
        return ESP_ERR_INVALID_ARG;
    }
    if (pass != NULL && strlen(pass) >= PIANO_WIFI_PASS_MAX)
    {
        return ESP_ERR_INVALID_SIZE;
    }

    wifi_lock();
    err = nvs_open(PIANO_NVS_NS_WIFI, NVS_READWRITE, &h);
    if (err != ESP_OK)
    {
        wifi_unlock();
        return err;
    }
    err = nvs_set_str(h, WIFI_NVS_KEY_SSID, ssid);
    if (err == ESP_OK)
    {
        err = nvs_set_str(h, WIFI_NVS_KEY_PASS, (pass != NULL) ? pass : "");
    }
    if (err == ESP_OK)
    {
        err = nvs_commit(h);
    }
    nvs_close(h);

    // 串口登记仍然是"这就是要用的那一组"：同时写槽1 并设为首选，
    // 两处不会分叉；旧键继续保留给回退用。
    if (err == ESP_OK)
    {
        err = wifi_slot_store(1, ssid, pass);
    }
    if (err == ESP_OK)
    {
        (void)wifi_slot_set_u8(WIFI_NVS_KEY_PREF, 1);
        (void)wifi_slot_set_u8(WIFI_NVS_KEY_PENDING, 0);
        s_trial_slot = 0;
        s_trial_deadline_us = 0;
        s_tried_mask = 0;
        s_backoff_s = WIFI_BACKOFF_START_S;
        wifi_sta_try_connect_locked();
    }
    wifi_unlock();
    return err;
}

esp_err_t wifi_sta_creds_clear(void)
{
    nvs_handle_t h;
    esp_err_t    err;
    char         key[8];
    unsigned     slot;

    wifi_lock();
    err = nvs_open(PIANO_NVS_NS_WIFI, NVS_READWRITE, &h);
    if (err != ESP_OK)
    {
        wifi_unlock();
        return err;
    }
    nvs_erase_key(h, WIFI_NVS_KEY_SSID);
    nvs_erase_key(h, WIFI_NVS_KEY_PASS);
    for (slot = 1; slot <= WIFI_SLOT_COUNT; slot++)
    {
        snprintf(key, sizeof(key), "s%u", slot);
        nvs_erase_key(h, key);
        snprintf(key, sizeof(key), "p%u", slot);
        nvs_erase_key(h, key);
    }
    nvs_erase_key(h, WIFI_NVS_KEY_PREF);
    nvs_erase_key(h, WIFI_NVS_KEY_OK);
    nvs_erase_key(h, WIFI_NVS_KEY_PENDING);
    err = nvs_commit(h);
    nvs_close(h);

    if (s_retry_timer != NULL)
    {
        esp_timer_stop(s_retry_timer);
    }
    esp_wifi_disconnect();
    s_connected = false;
    s_active_slot = 0;
    s_trial_slot = 0;
    s_trial_deadline_us = 0;
    wifi_unlock();
    return err;
}

bool wifi_sta_creds_present(void)
{
    wifi_slot_creds_t creds;
    unsigned          slot;
    bool              present = false;

    wifi_lock();
    for (slot = 1; slot <= WIFI_SLOT_COUNT; slot++)
    {
        wifi_slot_load((uint8_t)slot, &creds);
        if (creds.present)
        {
            memset(&creds, 0, sizeof(creds));
            present = true;
            break;
        }
    }
    wifi_unlock();
    return present;
}

esp_err_t wifi_sta_slots_read(wifi_sta_slots_t *out)
{
    wifi_slot_creds_t creds;
    unsigned          slot;

    if (out == NULL)
    {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    wifi_lock();
    out->preferred = wifi_slot_u8(WIFI_NVS_KEY_PREF, 1);
    out->confirmed = wifi_slot_u8(WIFI_NVS_KEY_OK, 0);
    out->pending = wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0);
    out->active = s_active_slot;
    out->connected = s_connected;
    out->last_result = s_last_result;
    for (slot = 1; slot <= WIFI_SLOT_COUNT; slot++)
    {
        wifi_slot_load((uint8_t)slot, &creds);
        out->present[slot - 1] = creds.present;
        // 只回 SSID；口令永远不出这个模块。
        snprintf(out->ssid[slot - 1], PIANO_WIFI_SSID_MAX, "%s", creds.ssid);
        memset(&creds, 0, sizeof(creds));
    }
    wifi_unlock();
    return ESP_OK;
}

static esp_err_t wifi_sta_slot_try_locked(uint8_t slot)
{
    wifi_slot_creds_t creds;
    esp_err_t         err;

    if (slot < 1 || slot > WIFI_SLOT_COUNT)
    {
        return ESP_ERR_INVALID_ARG;
    }
    wifi_slot_load(slot, &creds);
    if (!creds.present)
    {
        return ESP_ERR_NOT_FOUND;
    }
    memset(&creds, 0, sizeof(creds));

    // 先把"正在试切"落盘再切换：切换中掉电也能在下次开机认出来并回退。
    err = wifi_slot_set_u8(WIFI_NVS_KEY_PENDING, slot);
    if (err != ESP_OK)
    {
        return err;
    }
    s_trial_slot = slot;
    s_trial_deadline_us = (uint64_t)esp_timer_get_time() + WIFI_TRIAL_CONFIRM_US;
    s_last_result = WIFI_TRIAL_PENDING;
    s_tried_mask = 0;
    s_backoff_s = WIFI_BACKOFF_START_S;
    ESP_LOGW(TAG, "[state] 开始试切到槽%u，确认前不改首选", (unsigned)slot);
    wifi_sta_attempt_slot_locked(slot);
    return ESP_OK;
}

esp_err_t wifi_sta_slot_save(uint8_t slot, const char *ssid, const char *pass, bool switch_now)
{
    esp_err_t err;

    wifi_lock();
    err = wifi_slot_store(slot, ssid, pass);
    if (err != ESP_OK)
    {
        wifi_unlock();
        return err;
    }
    ESP_LOGW(TAG, "[state] 槽%u 配置已保存%s", (unsigned)slot,
             switch_now ? "，准备试切" : "，当前网络不动");
    if (switch_now)
    {
        err = wifi_sta_slot_try_locked(slot);
    }
    wifi_unlock();
    return err;
}

esp_err_t wifi_sta_slot_try(uint8_t slot)
{
    esp_err_t err;

    wifi_lock();
    err = wifi_sta_slot_try_locked(slot);
    wifi_unlock();
    return err;
}

void wifi_sta_notify_server_reachable(void)
{
    uint8_t confirmed_slot;

    wifi_lock();
    confirmed_slot = s_trial_slot;
    if (confirmed_slot == 0)
    {
        wifi_unlock();
        return;
    }
    // 有 IP 还不算数，能联系上服务器才认这组配置可用，这时才改首选并落盘。
    ESP_LOGW(TAG, "[state] 槽%u 已联系到服务器，确认为首选", (unsigned)confirmed_slot);
    (void)wifi_slot_set_u8(WIFI_NVS_KEY_PREF, confirmed_slot);
    (void)wifi_slot_set_u8(WIFI_NVS_KEY_OK, confirmed_slot);
    (void)wifi_slot_set_u8(WIFI_NVS_KEY_PENDING, 0);
    s_last_result = WIFI_TRIAL_CONFIRMED;
    s_trial_slot = 0;
    s_trial_deadline_us = 0;
    wifi_unlock();
}

bool wifi_sta_is_connected(void)
{
    bool connected;

    wifi_lock();
    connected = s_connected;
    wifi_unlock();
    return connected;
}

int wifi_sta_rssi(void)
{
    wifi_ap_record_t ap;
    bool             connected;

    wifi_lock();
    connected = s_connected;
    wifi_unlock();
    if (!connected || esp_wifi_sta_get_ap_info(&ap) != ESP_OK)
    {
        return 0;
    }
    return ap.rssi;
}

uint32_t wifi_sta_disconnect_count(void)
{
    uint32_t count;

    wifi_lock();
    count = s_disconnect_count;
    wifi_unlock();
    return count;
}
