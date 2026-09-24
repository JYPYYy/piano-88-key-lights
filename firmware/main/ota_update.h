// 双槽 OTA。下载前先校验 manifest，下载后由 ESP-IDF 验签，启动后自检通过且服务器心跳成功一次才 mark valid。
// TLS 与 SHA256 只保证传输完整，不能代替签名；签名由 CONFIG_SECURE_SIGNED_ON_UPDATE 强制。
#pragma once

#include "app_common.h"

#ifdef __cplusplus
extern "C" {
#endif

// 启动 OTA 任务。同时处理"这次是新版本试运行启动"的自检、等首次成功心跳与 mark valid。
esp_err_t ota_update_start(void);

// 请求更新到指定版本。只登记请求，实际下载由 OTA 任务在空闲时执行。
// 设备正忙或版本与当前相同时返回错误，由调用方 ack 拒绝。
esp_err_t ota_update_request(const char *target_version);

// 手动回到另一个槽。用于新版本自检通过但网络功能坏掉时的串口自救。
// 另一槽无有效应用时返回错误，不会把设备推进无法启动的状态。
esp_err_t ota_update_rollback(void);

// 当前是否正在下载或写入。心跳与自检据此判断设备是否空闲。
bool ota_update_busy(void);

// 本次启动是否处于新版本待确认状态。
bool ota_update_pending_verify(void);

#ifdef __cplusplus
}
#endif
