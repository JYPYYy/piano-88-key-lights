#ifndef PIANO_QUALITY_REPORT_H
#define PIANO_QUALITY_REPORT_H

#include <stddef.h>
#include "quality_check.h"

// 一份完整快照的 JSON 上限；88 键加 3 踏板按最坏计数估算后留余量。
#define QUALITY_REPORT_MAX 12288

typedef enum
{
    QUALITY_ACK_NONE,
    QUALITY_ACK_EXECUTED,
    QUALITY_ACK_REJECTED
} quality_ack_t;

// 上报时才有、质检核心不持有的字段。字符串只允许服务器 schema 认的字符集。
typedef struct
{
    const char *boot_id;
    const char *firmware;
    const char *session_id;   // 没有会话时传空串
    uint64_t snapshot_sequence;
    uint64_t ack_id;
    quality_ack_t ack_status;
    bool light_fault;
    bool input_connected;
    uint64_t live_input_epoch;
    uint64_t live_input_sequence;
    uint64_t live_sampled_us;
    int16_t live_pedals[3];   // 延音、保持音、柔音；-1 表示本次连接尚未收到消息。
} quality_report_meta_t;

// 写出设备快照 JSON，返回写入长度；缓冲不足或字段非法返回 0，绝不截断后上报。
size_t quality_report_json(const quality_check_t *check, const quality_report_meta_t *meta,
                           uint64_t now, char *out, size_t size);

#endif
