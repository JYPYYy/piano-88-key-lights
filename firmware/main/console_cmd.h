// 串口控制台。首次配网、设备登记、诊断和自救都从这里走。
// release 构建保留最小诊断命令，只裁掉调试用入口。
#pragma once

#include "app_common.h"

#ifdef __cplusplus
extern "C" {
#endif

esp_err_t console_cmd_start(void);

#ifdef __cplusplus
}
#endif
