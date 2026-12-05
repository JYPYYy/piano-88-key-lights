// 设备身份与凭据。每台设备独立 ID 与独立 bootstrap 密钥，不嵌通用万能 key。
// bootstrap 密钥只进 NVS，短寿访问令牌只留内存，掉电即失效。
#pragma once

#include "app_common.h"

#ifdef __cplusplus
extern "C" {
#endif

// 由 eFuse MAC 派生设备 ID。启动最早期调用一次。
esp_err_t device_id_init(void);

// 形如 p3c8412ab34cd。全局唯一且不随重启变化。
const char *device_id_get(void);

// 读取已登记的服务器地址与 bootstrap 密钥。未登记返回 ESP_ERR_NVS_NOT_FOUND。
esp_err_t device_cred_load(char *url, size_t url_len, char *secret, size_t secret_len);

// 登记服务器地址与 bootstrap 密钥。只接受 https:// 开头的地址。
esp_err_t device_cred_save(const char *url, const char *secret);

// 清除登记信息。令牌被撤销或换服务器时用。
esp_err_t device_cred_clear(void);

// 是否已登记服务器与密钥。
bool device_cred_present(void);

// 保存本次换到的短寿访问令牌。valid_s 为服务器给出的有效秒数。
void device_token_set(const char *token, int valid_s);

// 取当前令牌；已过期或未取得返回 NULL。调用方据此决定是否重新换取。
const char *device_token_get(void);
// 并发网络任务使用自己的副本，避免换令牌时读到半段数据。
bool device_token_copy(char *token, size_t size);
// 在有效期内提前续期，不改变旧令牌的可用期限。
bool device_token_refresh_due(uint32_t margin_s);

// 主动作废本地令牌。收到 401 时调用，下一轮重新换取。
void device_token_invalidate(void);

// 命令去重：该 command_id 是否已执行过。
bool device_cmd_seen(const char *command_id);

// 记录已执行的 command_id，写入 NVS 以便重启后仍能防重放。
esp_err_t device_cmd_remember(const char *command_id);

// 仅云任务调用；持久记录跨启动防重放，待确认项仅在本次开机有效。
esp_err_t device_reboot_prepare(const char *command_id, int64_t expires_at, int64_t now);
bool device_reboot_pending(char *command_id, size_t capacity, int64_t *expires_at);
void device_reboot_finish(void);

#ifdef __cplusplus
}
#endif
