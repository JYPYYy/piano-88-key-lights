// Wi-Fi STA 连接。SSID 与口令绝不硬编码进源码，只能通过串口控制台或已鉴权的
// 云端命令登记到 NVS。断线自动指数退避重连，重连过程不阻塞任何本地任务。
// 两组配置掉电保留：开机先试首选，失败试另一组；试切要确认能联系服务器才算数。
#pragma once

#include "app_common.h"

#ifdef __cplusplus
extern "C" {
#endif

#define WIFI_SLOT_COUNT 2

// 最近一次试切的结果，随状态上报。
typedef enum
{
    WIFI_TRIAL_NONE = 0,
    WIFI_TRIAL_PENDING,
    WIFI_TRIAL_CONFIRMED,
    WIFI_TRIAL_ROLLED_BACK
} wifi_trial_result_t;

// 两槽状态。只含槽位、SSID 和状态，口令不出 wifi_sta 模块。
typedef struct
{
    uint8_t preferred;                            // 首选槽位
    uint8_t confirmed;                            // 最近确认能联系服务器的槽位，0 表示还没有
    uint8_t pending;                              // 正在试切、尚未确认的槽位，0 表示没有
    uint8_t active;                               // 当前正在尝试或已连接的槽位
    bool    connected;                            // 当前是否已拿到 IP
    uint8_t last_result;                          // wifi_trial_result_t
    bool    present[WIFI_SLOT_COUNT];             // 各槽是否已登记
    char    ssid[WIFI_SLOT_COUNT][PIANO_WIFI_SSID_MAX];
} wifi_sta_slots_t;

// 初始化网络栈与 Wi-Fi 驱动。没有登记配网信息时只初始化不连接。
esp_err_t wifi_sta_init(void);

// 登记 SSID 与口令并立即尝试连接。口令不回显、不写日志。
esp_err_t wifi_sta_creds_save(const char *ssid, const char *pass);

// 清除配网信息并断开。
esp_err_t wifi_sta_creds_clear(void);

// 是否已登记配网信息。
bool wifi_sta_creds_present(void);

// 读两槽状态用于上报。永不返回口令。
esp_err_t wifi_sta_slots_read(wifi_sta_slots_t *out);

// 保存一组配置到指定槽位。switch_now 为 false 时只落盘，不动当前连接。
esp_err_t wifi_sta_slot_save(uint8_t slot, const char *ssid, const char *pass, bool switch_now);

// 试切到已保存的槽位。先把"正在试切"落盘再切换，确认前不改首选；
// 期限内没联系上服务器就回退到原来可用的那一组。
esp_err_t wifi_sta_slot_try(uint8_t slot);

// 云通道成功联系到服务器时调用。只有这时才把试切中的槽位确认为首选。
void wifi_sta_notify_server_reachable(void);

// 当前是否已拿到 IP。
bool wifi_sta_is_connected(void);

// 已连接时的信号强度，未连接返回 0。只用于诊断上报。
int wifi_sta_rssi(void);

// 累计断线次数。断网重连测试直接看这个数。
uint32_t wifi_sta_disconnect_count(void);

#ifdef __cplusplus
}
#endif
