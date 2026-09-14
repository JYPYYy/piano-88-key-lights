// 新版本试运行时的有界本地自检。
// 刻意不依赖公网在线，也不依赖钢琴插入——否则正常离线使用会被误判成失败而回滚。
#pragma once

#include "app_common.h"

#ifdef __cplusplus
extern "C" {
#endif

// 全部通过返回 ESP_OK。任一项失败或超时都返回错误，由调用方决定回滚。
esp_err_t self_test_run(void);

#ifdef __cplusplus
}
#endif
