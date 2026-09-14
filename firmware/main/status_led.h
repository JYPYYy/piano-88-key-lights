// 板载单颗 WS2812 状态灯。只驱动 S3-Zero 板上那一颗，外部灯带本阶段不驱动。
// 统一限亮度，上限由 CONFIG_PIANO_STATUS_LED_MAX_LEVEL 控制。
#pragma once

#include "app_common.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum
{
    STATUS_LED_BOOT = 0,        // 刚上电，尚未自检
    STATUS_LED_NO_WIFI_CONFIG,  // 没有配网信息，等待串口登记
    STATUS_LED_WIFI_CONNECTING,
    STATUS_LED_ONLINE,          // 已连上服务器
    STATUS_LED_OFFLINE,         // 有配网但连不上，本地功能不受影响
    STATUS_LED_OTA_BUSY,
    STATUS_LED_FAULT,
} status_led_state_t;

// 初始化 RMT 通道。未启用或初始化失败时后续调用静默忽略，不影响主流程。
esp_err_t status_led_init(void);

// 切换状态色。同一状态重复设置不重发波形。
void status_led_set(status_led_state_t state);

// 把外部灯带数据脚置成安全默认（输入带下拉，不驱动）。
// 阶段1 不接灯带，必须保证上电不误驱动。
void status_led_ext_pin_safe(void);

#ifdef __cplusplus
}
#endif
