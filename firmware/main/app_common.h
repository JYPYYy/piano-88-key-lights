// 阶段1 固件公共定义。只放跨模块共享的边界值与短工具宏。
#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

// 硬件基线：本固件按 ESP32-S3 4MB Flash 分区表构建。
// 实际 Flash 容量由 board_info 在启动时检测；不一致时只报错不静默继续。
#define PIANO_EXPECTED_FLASH_BYTES      (4 * 1024 * 1024)

// 设备 ID 由 eFuse MAC 派生：前缀 p 加 12 个十六进制字符共 13 字符，再加结尾。
#define PIANO_DEVICE_ID_LEN             14

// NVS 命名空间。配网、身份、命令去重各自独立，避免互相误删。
#define PIANO_NVS_NS_WIFI               "piano_wifi"
#define PIANO_NVS_NS_IDENTITY           "piano_id"
#define PIANO_NVS_NS_CMD                "piano_cmd"

// 服务器地址与凭据长度上限。凭据只进 NVS，不进日志、不进源码。
#define PIANO_URL_MAX                   128
#define PIANO_TOKEN_MAX                 256
#define PIANO_SECRET_MAX                96
#define PIANO_WIFI_SSID_MAX             33
#define PIANO_WIFI_PASS_MAX             65

// 命令去重表长度。重放/重复下发的同一 command_id 只执行一次。
#define PIANO_CMD_HISTORY_LEN           16
#define PIANO_CMD_ID_MAX                41

// 版本字符串来自 CMake 的 PROJECT_VER，构建脚本与 manifest 共用同一来源。
const char *piano_fw_version(void);

// 硬件型号标识。manifest 的 board 字段必须与之完全相等才允许更新。
#define PIANO_BOARD_ID                  "esp32s3-zero-4mb"

#ifdef __cplusplus
}
#endif
