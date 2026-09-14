// 有界日志环形缓冲。只在内存里保留最近若干行供批量上传，绝不写 Flash。
// 缓冲满了丢最旧的并累加丢弃计数；服务器慢或返回 503 都不能把关键任务堵住。
#pragma once

#include "app_common.h"

#ifdef __cplusplus
extern "C" {
#endif

// 接管 ESP_LOG 输出。串口打印照常，额外复制一份进环形缓冲。
// 只在启动时调用一次，内部一次性分配，之后不再动态申请。
esp_err_t log_ring_init(void);

// 取出最多 max_lines 行，写成 JSON 数组字符串（含首尾方括号）。
// 取出即从缓冲移除；上传失败的行不回滚，避免上传链路卡死时无限堆积。
// out_taken 返回本次取走的行数。
size_t log_ring_take_json(char *buf, size_t buf_len, size_t max_lines, size_t *out_taken);

// 自初始化以来累计丢弃行数。上传时一并报给服务器，便于判断是否漏日志。
// 总数为两类原子读数之和，不保证同一时刻的联合快照；重启清零。
uint32_t log_ring_dropped(void);
uint32_t log_ring_dropped_overflow(void);
uint32_t log_ring_dropped_lock(void);

// 当前待上传行数。
size_t log_ring_pending(void);

#ifdef __cplusplus
}
#endif
