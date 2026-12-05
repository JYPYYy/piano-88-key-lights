// 主机侧回归：编译真实 wifi_sta.c 的槽位逻辑，只桩掉 NVS/Wi-Fi/定时器。
// 盯住换网最怕的几件事：旧单组能迁移、首选错了要换另一组、试切没确认要回退、
// 切换中掉电重启要回到原来能用的那一组，以及口令不出这个模块。
#define _GNU_SOURCE
#include <assert.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "wifi_sta.c"

// ---- 被桩函数观察到的行为 ----
extern char     g_applied_ssid[PIANO_WIFI_SSID_MAX];
extern char     g_applied_pass[PIANO_WIFI_PASS_MAX];
extern unsigned g_connect_calls;
extern void     nvs_test_reset(void);
extern void     nvs_test_put_str(const char *key, const char *value);
extern bool     nvs_test_has(const char *key);
extern void     nvs_test_get(const char *key, char *out, size_t n);
extern void     nvs_test_set_write_hook(void (*hook)(const char *key));

// 模拟一次重启：清掉所有 RAM 状态，NVS 保留。
static void reboot_device(void)
{
    s_connected = false;
    s_started = false;
    s_disconnect_count = 0;
    s_backoff_s = WIFI_BACKOFF_START_S;
    s_active_slot = 0;
    s_tried_mask = 0;
    s_attempt_deadline_us = 0;
    s_trial_slot = 0;
    s_trial_deadline_us = 0;
    s_last_result = 0;
    g_connect_calls = 0;
    g_applied_ssid[0] = '\0';
    g_applied_pass[0] = '\0';
}

// 开机连接路径，绕开需要真实 IDF 的 wifi_sta_init。
static void boot(void)
{
    uint8_t stale;

    reboot_device();
    stale = wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0);
    if (stale != 0)
    {
        uint8_t confirmed = wifi_slot_u8(WIFI_NVS_KEY_OK, 0);
        (void)wifi_slot_set_u8(WIFI_NVS_KEY_PENDING, 0);
        if (confirmed >= 1 && confirmed <= WIFI_SLOT_COUNT)
        {
            (void)wifi_slot_set_u8(WIFI_NVS_KEY_PREF, confirmed);
        }
        s_last_result = WIFI_TRIAL_ROLLED_BACK;
    }
    wifi_sta_try_connect_locked();
}

static void got_ip(void)
{
    wifi_lock();
    s_connected = true;
    s_tried_mask = 0;
    s_attempt_deadline_us = 0;
    wifi_unlock();
}

static _Atomic int g_rollback_triggered;
static pthread_t g_supervisor_tid;

static void *supervisor_race(void *arg)
{
    (void)arg;
    wifi_lock();
    s_trial_deadline_us = 1;
    wifi_unlock();
    wifi_sta_supervisor_cb(NULL);
    return NULL;
}

static void on_nvs_write_trigger_rollback(const char *key)
{
    if (strcmp(key, WIFI_NVS_KEY_PREF) == 0 && !atomic_exchange(&g_rollback_triggered, 1))
    {
        pthread_create(&g_supervisor_tid, NULL, supervisor_race, NULL);
        usleep(5000);
    }
}

int main(void)
{
    wifi_sta_slots_t slots;

    // 1) 旧单组配置开机时迁到槽1，旧键保留给回退用。
    nvs_test_reset();
    nvs_test_put_str("ssid", "old-home");
    nvs_test_put_str("pass", "old-secret");
    boot();
    assert(strcmp(g_applied_ssid, "old-home") == 0);
    assert(nvs_test_has("s1") && nvs_test_has("p1"));
    assert(nvs_test_has("ssid") && nvs_test_has("pass"));   // 旧键没被删
    assert(wifi_slot_u8(WIFI_NVS_KEY_PREF, 0) == 1);
    assert(wifi_sta_slots_read(&slots) == ESP_OK);
    assert(slots.present[0] && !slots.present[1]);
    assert(strcmp(slots.ssid[0], "old-home") == 0);
    // 上报结构体里不能出现口令。
    assert(memmem(&slots, sizeof(slots), "old-secret", 10) == NULL);

    // 2) 只保存备用，不动当前连接。
    assert(wifi_sta_slot_save(2, "away-net", "away-secret", false) == ESP_OK);
    assert(strcmp(g_applied_ssid, "old-home") == 0);        // 仍是原网络
    assert(wifi_slot_u8(WIFI_NVS_KEY_PREF, 0) == 1);
    assert(wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0) == 0);
    assert(wifi_sta_slots_read(&slots) == ESP_OK);
    assert(slots.present[0] && slots.present[1]);
    assert(memmem(&slots, sizeof(slots), "away-secret", 11) == NULL);

    // 3) 首选连不上时换另一组；两组都试过才进退避。
    boot();
    assert(strcmp(g_applied_ssid, "old-home") == 0);
    s_attempt_deadline_us = 1;                               // 逼出"尝试超时"
    wifi_sta_supervisor_cb(NULL);
    assert(strcmp(g_applied_ssid, "away-net") == 0);
    assert(strcmp(g_applied_pass, "away-secret") == 0);
    unsigned before = g_connect_calls;
    s_attempt_deadline_us = 1;
    wifi_sta_supervisor_cb(NULL);
    assert(g_connect_calls == before);                       // 两组都试过，改为退避不立即重连

    // 4) 试切：确认前不改首选；掉电重启回到原来能用的那一组。
    boot();
    got_ip();
    assert(wifi_sta_slot_try(2) == ESP_OK);
    assert(strcmp(g_applied_ssid, "away-net") == 0);
    assert(wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0) == 2);
    assert(wifi_slot_u8(WIFI_NVS_KEY_PREF, 0) == 1);         // 还没确认，首选没动
    boot();                                                  // 试切中掉电
    assert(wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0) == 0);
    assert(wifi_slot_u8(WIFI_NVS_KEY_PREF, 0) == 1);
    assert(strcmp(g_applied_ssid, "old-home") == 0);
    assert(s_last_result == WIFI_TRIAL_ROLLED_BACK);

    // 5) 只拿到 IP 不算成功；联系上服务器才确认为首选。
    boot();
    got_ip();
    assert(wifi_sta_slot_try(2) == ESP_OK);
    got_ip();
    assert(wifi_slot_u8(WIFI_NVS_KEY_PREF, 0) == 1);         // 有 IP 仍不算数
    wifi_sta_notify_server_reachable();
    assert(wifi_slot_u8(WIFI_NVS_KEY_PREF, 0) == 2);
    assert(wifi_slot_u8(WIFI_NVS_KEY_OK, 0) == 2);
    assert(wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0) == 0);
    assert(s_last_result == WIFI_TRIAL_CONFIRMED);
    // 确认之后重启按新首选开机。
    boot();
    assert(strcmp(g_applied_ssid, "away-net") == 0);

    // 6) 试切超时没联系上服务器就回退到已确认的那一组。
    assert(wifi_sta_slot_try(1) == ESP_OK);
    assert(strcmp(g_applied_ssid, "old-home") == 0);
    s_trial_deadline_us = 1;
    wifi_sta_supervisor_cb(NULL);
    assert(s_last_result == WIFI_TRIAL_ROLLED_BACK);
    assert(wifi_slot_u8(WIFI_NVS_KEY_PREF, 0) == 2);         // 回到确认过的槽2
    assert(wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0) == 0);

    // 7) 空槽不能试切；重复试切同一槽是幂等的。
    nvs_test_reset();
    nvs_test_put_str("s1", "only-one");
    nvs_test_put_str("p1", "only-secret");
    boot();
    assert(wifi_sta_slot_try(2) == ESP_ERR_NOT_FOUND);
    assert(wifi_sta_slot_try(0) == ESP_ERR_INVALID_ARG);
    assert(wifi_sta_slot_try(3) == ESP_ERR_INVALID_ARG);
    assert(wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0) == 0);      // 失败不留 pending
    assert(wifi_sta_slot_try(1) == ESP_OK);
    assert(wifi_sta_slot_try(1) == ESP_OK);
    assert(wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0) == 1);

    // 8) 一组都没有时安静等待，不崩也不乱连。
    nvs_test_reset();
    boot();
    assert(g_connect_calls == 0);
    assert(!wifi_sta_creds_present());
    assert(wifi_sta_slots_read(&slots) == ESP_OK);
    assert(!slots.present[0] && !slots.present[1]);

    // 9) 超长 SSID / 口令按驱动边界拒收。
    char too_long_ssid[PIANO_WIFI_SSID_MAX + 8];
    char too_long_pass[PIANO_WIFI_PASS_MAX + 8];
    memset(too_long_ssid, 'a', sizeof(too_long_ssid) - 1);
    too_long_ssid[sizeof(too_long_ssid) - 1] = '\0';
    memset(too_long_pass, 'b', sizeof(too_long_pass) - 1);
    too_long_pass[sizeof(too_long_pass) - 1] = '\0';
    assert(wifi_sta_slot_save(1, too_long_ssid, "ok-secret", false) == ESP_ERR_INVALID_ARG);
    assert(wifi_sta_slot_save(1, "ok-ssid", too_long_pass, false) == ESP_ERR_INVALID_SIZE);
    assert(wifi_sta_slot_save(1, "", "ok-secret", false) == ESP_ERR_INVALID_ARG);

    // 10) 串口登记仍然可用，并且和槽1 保持一致，不分叉。
    nvs_test_reset();
    assert(wifi_sta_creds_save("serial-net", "serial-secret") == ESP_OK);
    {
        char stored[PIANO_WIFI_SSID_MAX];
        nvs_test_get("s1", stored, sizeof(stored));
        assert(strcmp(stored, "serial-net") == 0);
        nvs_test_get("ssid", stored, sizeof(stored));
        assert(strcmp(stored, "serial-net") == 0);
    }
    assert(wifi_slot_u8(WIFI_NVS_KEY_PREF, 0) == 1);

    // 11) 试切期间掉线只重试目标槽，不能被轮转抢去另一组。
    //     现场踩过：切换自身触发的断开让轮转 1 秒后去连另一组，err=0x3006。
    nvs_test_reset();
    nvs_test_put_str("s1", "home-net");
    nvs_test_put_str("p1", "home-secret");
    nvs_test_put_str("s2", "away-net");
    nvs_test_put_str("p2", "away-secret");
    nvs_test_put_str("pref", "1");
    nvs_test_put_str("ok", "1");
    boot();
    got_ip();
    assert(wifi_sta_slot_try(2) == ESP_OK);
    assert(strcmp(g_applied_ssid, "away-net") == 0);
    {
        wifi_event_sta_disconnected_t gone = {0};
        wifi_sta_event_handler(NULL, WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, &gone);
        wifi_sta_retry_cb(NULL);                 // 定时器到点，真正发起下一次连接
    }
    assert(strcmp(g_applied_ssid, "away-net") == 0);   // 仍然是试切目标，没被抢走
    assert(wifi_slot_u8(WIFI_NVS_KEY_PENDING, 0) == 2);
    assert(wifi_slot_u8(WIFI_NVS_KEY_PREF, 0) == 1);   // 未确认前首选不动

    // 12) 确认窗口必须明显长于心跳间隔，否则连得上的网络会被误判回退。
    assert(WIFI_TRIAL_CONFIRM_US > 2ULL * 60ULL * 1000000ULL);

    // 13) 并发竞争回归：试切确认(notify) 与 定时器监督回调(supervisor) 并发抢占，
    //     绝不允许出现 s_trial_slot 在写 NVS PREF/OK 前被清零导致槽位被写坏为 0。
    {
        atomic_store(&g_rollback_triggered, 0);
        nvs_test_reset();
        nvs_test_put_str("s1", "home-net");
        nvs_test_put_str("p1", "home-secret");
        nvs_test_put_str("s2", "away-net");
        nvs_test_put_str("p2", "away-secret");
        nvs_test_put_str("pref", "1");
        nvs_test_put_str("ok", "1");
        boot();
        got_ip();
        assert(wifi_sta_slot_try(2) == ESP_OK);
        nvs_test_set_write_hook(on_nvs_write_trigger_rollback);
        wifi_sta_notify_server_reachable();
        pthread_join(g_supervisor_tid, NULL);
        nvs_test_set_write_hook(NULL);
        uint8_t pref = wifi_slot_u8(WIFI_NVS_KEY_PREF, 0);
        uint8_t ok = wifi_slot_u8(WIFI_NVS_KEY_OK, 0);
        assert(pref >= 1 && pref <= WIFI_SLOT_COUNT);
        assert(ok >= 1 && ok <= WIFI_SLOT_COUNT);
        assert(pref == ok);
    }

    printf("wifi slots host regression: 13/13 passed\n");
    return 0;
}
