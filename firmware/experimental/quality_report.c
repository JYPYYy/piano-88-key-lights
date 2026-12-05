#include "quality_report.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

static const char *const ACK_NAMES[] = {"none", "executed", "rejected"};

// 服务器 schema 只收这些字符；含别的字符宁可不上报，也不拼出非法 JSON。
static bool valid_token(const char *text, bool allow_empty, const char *extra)
{
    size_t i;

    if (text == NULL)
    {
        return false;
    }
    if (text[0] == '\0')
    {
        return allow_empty;
    }
    for (i = 0; text[i] != '\0'; i++)
    {
        char c = text[i];
        if (i >= 64)
        {
            return false;
        }
        if ((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
            c == '_' || c == '-')
        {
            continue;
        }
        if (extra != NULL && strchr(extra, c) != NULL)
        {
            continue;
        }
        return false;
    }
    return true;
}

static bool append(char *out, size_t size, size_t *used, const char *format, ...)
{
    va_list args;
    int written;

    if (*used >= size)
    {
        return false;
    }
    va_start(args, format);
    written = vsnprintf(out + *used, size - *used, format, args);
    va_end(args);
    if (written < 0 || (size_t)written >= size - *used)
    {
        return false;
    }
    *used += (size_t)written;
    return true;
}

static bool append_controls(char *out, size_t size, size_t *used,
                            const quality_control_t *controls, unsigned count)
{
    unsigned i;

    // 线上顺序固定：保持、完成、力度、按下次数、释放次数、消息数。
    for (i = 0; i < count; i++)
    {
        if (!append(out, size, used,
                    "%s[%s,%s,%u,%lu,%lu,%lu]",
                    i == 0 ? "" : ",",
                    controls[i].held ? "true" : "false",
                    controls[i].complete ? "true" : "false",
                    (unsigned)controls[i].value,
                    (unsigned long)controls[i].presses,
                    (unsigned long)controls[i].releases,
                    (unsigned long)controls[i].messages))
        {
            return false;
        }
    }
    return true;
}

static unsigned long remaining_ms(bool active, uint64_t deadline, uint64_t now)
{
    if (!active || deadline <= now)
    {
        return 0;
    }
    return (unsigned long)((deadline - now) / 1000ULL);
}

size_t quality_report_json(const quality_check_t *check, const quality_report_meta_t *meta,
                           uint64_t now, char *out, size_t size)
{
    size_t used = 0;
    bool lights;
    if (check == NULL || meta == NULL || out == NULL || size == 0)
    {
        return 0;
    }
    if (meta->ack_status < QUALITY_ACK_NONE || meta->ack_status > QUALITY_ACK_REJECTED)
    {
        return 0;
    }
    if (!valid_token(meta->boot_id, false, NULL) ||
        !valid_token(meta->firmware, true, ".+") ||
        !valid_token(meta->session_id, true, NULL))
    {
        return 0;
    }
    lights = quality_check_lights_running(check, now);
    if (!append(out, size, &used,
                "{\"protocol\":1,\"supports_locate\":true,\"supports_calibration\":true,\"supports_follow\":true,\"supports_follow_seek\":true,\"follow\":{\"index\":%u,\"total\":%u,\"notes\":%u,\"wrong\":%u,\"wrong_total\":%u},\"boot_id\":\"%s\",\"firmware\":\"%s\","
                "\"snapshot_sequence\":%llu,\"active\":%s,\"interrupted\":%s,"
                "\"light_fault\":%s,\"input_connected\":%s,\"mode\":\"%s\",\"session_id\":\"%s\","
                "\"input_epoch\":%llu,\"input_sequence\":%llu,\"max_held\":%lu,"
                "\"lease_ms\":%lu,\"run_ms\":%lu,\"ack_id\":%llu,\"ack_status\":\"%s\",",
                (unsigned)check->follow_index, (unsigned)check->follow_total,
                (unsigned)check->follow_notes,
                (unsigned)check->follow_wrong, (unsigned)check->follow_wrong_total,
                meta->boot_id, meta->firmware,
                (unsigned long long)meta->snapshot_sequence,
                check->active ? "true" : "false",
                check->interrupted ? "true" : "false",
                meta->light_fault ? "true" : "false",
                meta->input_connected ? "true" : "false",
                // 报当前真正在显示的模式；灯输出只受质检租约约束。
                lights ? quality_mode_name(check->mode) : quality_mode_name(QUALITY_OFF),
                meta->session_id,
                (unsigned long long)check->input.epoch,
                (unsigned long long)check->input.sequence,
                (unsigned long)check->max_held,
                remaining_ms(check->active, check->lease_until, now),
                remaining_ms(check->active, check->stop_at, now),
                (unsigned long long)meta->ack_id,
                ACK_NAMES[meta->ack_status]))
    {
        return 0;
    }
    if (!append(out, size, &used,
                "\"supports_local_test\":true,\"supports_brightness\":true,\"supports_breath\":true,"
                "\"local_test\":%s,\"local_remaining_ms\":%lu,\"brightness\":%u,\"actual_brightness\":%u,",
                check->local_test ? "true" : "false",
                remaining_ms(check->active && check->local_test, check->stop_at, now),
                (unsigned)check->brightness,
                (unsigned)check->actual_brightness)) return 0;
    if (!append(out, size, &used,
                "\"supports_calibration_preview\":true,\"calibration_preview\":%s,"
                "\"software_timing\":{\"rmt_last_us\":%llu,\"rmt_max_us\":%llu,"
                "\"rmt_failures\":%lu,\"rmt_skipped\":%lu,"
                "\"input_to_submit_last_us\":%llu,\"input_to_submit_max_us\":%llu},\"keys\":[",
                check->calibration_preview ? "true" : "false",
                (unsigned long long)check->rmt_last_us, (unsigned long long)check->rmt_max_us,
                (unsigned long)check->rmt_failures, (unsigned long)check->rmt_skipped,
                (unsigned long long)check->input_to_submit_last_us,
                (unsigned long long)check->input_to_submit_max_us)) return 0;
    if (!append_controls(out, size, &used, check->keys, QUALITY_KEYS) ||
        !append(out, size, &used, "],\"pedals\":[") ||
        !append_controls(out, size, &used, check->pedals, 3) ||
        !append(out, size, &used,
                "],\"live_input\":{\"epoch\":%llu,\"sequence\":%llu,\"sample_age_ms\":%llu,"
                "\"pedals\":[%d,%d,%d]}}",
                (unsigned long long)meta->live_input_epoch,
                (unsigned long long)meta->live_input_sequence,
                (unsigned long long)(now >= meta->live_sampled_us ?
                    (now - meta->live_sampled_us) / 1000ULL : UINT32_MAX),
                (int)meta->live_pedals[0], (int)meta->live_pedals[1], (int)meta->live_pedals[2]))
    {
        return 0;
    }
    return used;
}
