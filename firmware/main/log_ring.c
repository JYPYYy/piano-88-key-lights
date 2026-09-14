#include <stdarg.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "log_ring.h"

#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

#define LOG_RING_LINES      CONFIG_PIANO_LOG_RING_LINES
#define LOG_RING_LINE_MAX   CONFIG_PIANO_LOG_LINE_MAX

static char             *s_lines;          // LOG_RING_LINES * LOG_RING_LINE_MAX，启动时一次性分配
static size_t            s_head;           // 下一个写入位置
static size_t            s_count;          // 当前待上传行数
static _Atomic uint32_t  s_dropped_overflow;
static _Atomic uint32_t  s_dropped_lock;
static SemaphoreHandle_t s_lock;
static vprintf_like_t    s_orig_vprintf;
static bool              s_ready;

// JSON 字符串转义。只处理会破坏 JSON 的字符，其余原样保留。
// 写不下时截断并返回已写长度，宁可少写也不产出坏 JSON。
static size_t log_ring_escape(const char *src, char *dst, size_t dst_len)
{
    size_t i;
    size_t w;
    char   c;

    if (dst_len == 0)
    {
        return 0;
    }
    w = 0;
    for (i = 0; src[i] != '\0'; i++)
    {
        c = src[i];
        if (c == '"' || c == '\\')
        {
            if (w + 2 >= dst_len)
            {
                break;
            }
            dst[w++] = '\\';
            dst[w++] = c;
        }
        else if ((unsigned char)c < 0x20)
        {
            // 控制字符统一压成空格，避免生成非法 JSON，也避免 ANSI 颜色码污染。
            if (w + 1 >= dst_len)
            {
                break;
            }
            dst[w++] = ' ';
        }
        else
        {
            if (w + 1 >= dst_len)
            {
                break;
            }
            dst[w++] = c;
        }
    }
    dst[w] = '\0';
    return w;
}

// 写入一行。已持锁时调用。缓冲满则覆盖最旧一行并计一次丢弃。
static void log_ring_push_locked(const char *text)
{
    char *slot;

    slot = s_lines + (s_head * LOG_RING_LINE_MAX);
    snprintf(slot, LOG_RING_LINE_MAX, "%s", text);

    s_head = (s_head + 1) % LOG_RING_LINES;
    if (s_count < LOG_RING_LINES)
    {
        s_count++;
    }
    else
    {
        atomic_fetch_add_explicit(&s_dropped_overflow, 1, memory_order_relaxed);
    }
}

// ESP_LOG 输出钩子。先原样转给串口，再尽力复制一份进缓冲。
// 取不到锁就直接丢并计数，绝不在日志路径上阻塞调用者。
static int log_ring_vprintf(const char *fmt, va_list args)
{
    static char staging[LOG_RING_LINE_MAX];
    va_list     copy;
    int         ret;
    int         len;

    va_copy(copy, args);
    ret = (s_orig_vprintf != NULL) ? s_orig_vprintf(fmt, args) : 0;

    if (s_ready && xSemaphoreTake(s_lock, 0) == pdTRUE)
    {
        len = vsnprintf(staging, sizeof(staging), fmt, copy);
        if (len > 0)
        {
            // vsnprintf 返回未截断长度；只检查实际存入的字符，串口输出不变。
            if ((size_t)len >= sizeof(staging))
            {
                len = (int)sizeof(staging) - 1;
            }
            // ESP_LOG 每行自带换行，存之前去掉，JSON 里不需要。
            while (len > 0 && (staging[len - 1] == '\n' || staging[len - 1] == '\r'))
            {
                staging[--len] = '\0';
            }
            if (len > 0)
            {
                log_ring_push_locked(staging);
            }
        }
        xSemaphoreGive(s_lock);
    }
    else if (s_ready)
    {
        atomic_fetch_add_explicit(&s_dropped_lock, 1, memory_order_relaxed);
    }
    va_end(copy);

    return ret;
}

esp_err_t log_ring_init(void)
{
    if (s_ready)
    {
        return ESP_OK;
    }

    s_lines = calloc(LOG_RING_LINES, LOG_RING_LINE_MAX);
    if (s_lines == NULL)
    {
        return ESP_ERR_NO_MEM;
    }
    s_lock = xSemaphoreCreateMutex();
    if (s_lock == NULL)
    {
        free(s_lines);
        s_lines = NULL;
        return ESP_ERR_NO_MEM;
    }

    s_head = 0;
    s_count = 0;
    atomic_store_explicit(&s_dropped_overflow, 0, memory_order_relaxed);
    atomic_store_explicit(&s_dropped_lock, 0, memory_order_relaxed);
    s_ready = true;
    s_orig_vprintf = esp_log_set_vprintf(log_ring_vprintf);

    return ESP_OK;
}

size_t log_ring_take_json(char *buf, size_t buf_len, size_t max_lines, size_t *out_taken)
{
    char   escaped[LOG_RING_LINE_MAX * 2];
    size_t taken;
    size_t written;
    size_t oldest;
    int    n;

    if (out_taken != NULL)
    {
        *out_taken = 0;
    }
    if (!s_ready || buf == NULL || buf_len < 3)
    {
        return 0;
    }

    written = 0;
    taken = 0;
    buf[written++] = '[';

    if (xSemaphoreTake(s_lock, pdMS_TO_TICKS(200)) != pdTRUE)
    {
        buf[written++] = ']';
        buf[written] = '\0';
        return written;
    }

    while (taken < max_lines && s_count > 0)
    {
        oldest = (s_head + LOG_RING_LINES - s_count) % LOG_RING_LINES;
        log_ring_escape(s_lines + (oldest * LOG_RING_LINE_MAX), escaped, sizeof(escaped));

        // 为收尾方括号留一字节；snprintf 自留结束符，逗号计入格式长度。
        // 最小三字节缓冲也不发生 size_t 下溢，装不下的行留给下轮。
        n = snprintf(buf + written, buf_len - written - 1, "%s\"%s\"",
                     (taken > 0) ? "," : "", escaped);
        if (n < 0 || (size_t)n >= buf_len - written - 1)
        {
            break;
        }
        written += (size_t)n;
        s_count--;
        taken++;
    }
    xSemaphoreGive(s_lock);

    buf[written++] = ']';
    buf[written] = '\0';

    if (out_taken != NULL)
    {
        *out_taken = taken;
    }
    return written;
}

uint32_t log_ring_dropped_overflow(void)
{
    return atomic_load_explicit(&s_dropped_overflow, memory_order_relaxed);
}

uint32_t log_ring_dropped_lock(void)
{
    return atomic_load_explicit(&s_dropped_lock, memory_order_relaxed);
}

uint32_t log_ring_dropped(void)
{
    return log_ring_dropped_overflow() + log_ring_dropped_lock();
}

size_t log_ring_pending(void)
{
    return s_count;
}
