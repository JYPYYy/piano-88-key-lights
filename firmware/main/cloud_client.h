// 设备主动出站 HTTPS 管理通道：换取短寿令牌、心跳、批量日志、白名单命令。
// 全程强制校验服务器证书与主机名，没有任何跳过校验的开关。
// 云端只做管理，实时判琴与灯光逻辑不在这条链路上。
#pragma once

#include "app_common.h"
#include "esp_http_client.h"

#ifdef __cplusplus
extern "C" {
#endif

// 复用同一套 TLS 与超时配置的出站请求；响应写入调用方缓冲，返回 HTTP 状态码，
// 传输阶段失败返回负值。各调用方自带缓冲，可由不同任务各自使用。
int cloud_client_request(esp_http_client_method_t method, const char *path, const char *bearer,
                         const char *body, char *response, size_t response_size);

// 连接由单个调用任务持有；失败或目标变化时销毁，响应必须完整读完才能复用。
int cloud_client_request_reuse(esp_http_client_handle_t *connection,
                              esp_http_client_method_t method, const char *path,
                              const char *bearer, const char *body,
                              char *response, size_t response_size);

// 启动管理通道任务。未登记服务器或未配网时任务空转，不影响本地功能。
esp_err_t cloud_client_start(void);

// 最近一次心跳是否成功。状态灯和自检据此显示在线状态。
bool cloud_client_is_online(void);

// 自启动以来成功心跳次数，用于验收统计。
uint32_t cloud_client_heartbeat_ok(void);

// 诊断计数包含未确认批次及换目标时放弃的批次；不是持久化或无损保证。
uint32_t cloud_client_log_pending(void);
uint32_t cloud_client_log_dropped(void);

// 系统墙钟是否已由 SNTP 同步。未同步时带有效期的命令一律拒绝执行。
bool cloud_client_time_synced(void);

// 供 OTA 模块复用的已登记服务器地址与当前有效令牌。
// 返回 false 表示尚不具备下载条件。
bool cloud_client_get_endpoint(char *url, size_t url_len, const char **token);

#ifdef __cplusplus
}
#endif
