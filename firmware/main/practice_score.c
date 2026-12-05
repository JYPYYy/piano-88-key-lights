#include "practice_score.h"

#include <stdatomic.h>
#include <stdio.h>
#include <string.h>

#include "cloud_client.h"
#include "esp_heap_caps.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "mbedtls/sha256.h"
#include "ota_update.h"

static const char *TAG = "practice_score";

#define PRACTICE_SCORE_PATH_MAX 64
// 取失败后的退避，避免一直占着链路重试；换曲或取成功都会清零。
#define PRACTICE_RETRY_FIRST_US 30000000ULL
#define PRACTICE_RETRY_MAX_US 300000000ULL

static practice_target_group_t *s_groups;     // PSRAM，整首曲子
static uint8_t *s_page;                       // PSRAM，一页的收包缓冲
static practice_score_loader_t s_loader;
static atomic_flag s_owner = ATOMIC_FLAG_INIT; // 下载或复制独占普通 PSRAM，绝不自旋

static uint8_t s_wanted[PRACTICE_PAGE_SCORE_ID_BYTES];   // 服务器说该弹哪一首
static uint8_t s_holding[PRACTICE_PAGE_SCORE_ID_BYTES];  // 手里那一首
static bool s_have_wanted;
static atomic_flag s_wanted_lock = ATOMIC_FLAG_INIT;
#define WANTED_LOCK()   do { while (atomic_flag_test_and_set_explicit(&s_wanted_lock, memory_order_acquire)) {} } while (0)
#define WANTED_UNLOCK() atomic_flag_clear_explicit(&s_wanted_lock, memory_order_release)
// 指派由 cloud 单独更新；原子就绪位让它不必等输入复制就能使旧谱失效。
static atomic_bool s_ready = ATOMIC_VAR_INIT(false);
static uint16_t s_count;
static uint64_t s_retry_at_us;
static uint64_t s_retry_backoff_us;

static void score_sha256(const uint8_t *data, size_t length, uint8_t out[32])
{
    mbedtls_sha256(data, length, out, 0);
}

static bool parse_hex32(const char *text, uint8_t out[PRACTICE_PAGE_SCORE_ID_BYTES])
{
    int i;

    if (text == NULL || strlen(text) != PRACTICE_PAGE_SCORE_ID_BYTES * 2)
    {
        return false;
    }
    for (i = 0; i < PRACTICE_PAGE_SCORE_ID_BYTES * 2; i++)
    {
        char c = text[i];
        uint8_t nibble;
        if (c >= '0' && c <= '9') nibble = (uint8_t)(c - '0');
        else if (c >= 'a' && c <= 'f') nibble = (uint8_t)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F') nibble = (uint8_t)(c - 'A' + 10);
        else return false;
        if ((i & 1) == 0) out[i / 2] = (uint8_t)(nibble << 4);
        else out[i / 2] |= nibble;
    }
    return true;
}

// 缓冲一次性分配，失败就整条功能关掉：宁可不跟弹，也不要半首曲子。
static bool ensure_buffers(void)
{
    if (s_groups != NULL && s_page != NULL)
    {
        return true;
    }
    if (s_groups == NULL)
    {
        s_groups = heap_caps_malloc(PRACTICE_SCORE_MAX_GROUPS * sizeof(*s_groups), MALLOC_CAP_SPIRAM);
    }
    if (s_page == NULL)
    {
        // cloud_client 会在末尾补一个 '\0'，缓冲要比一页多一字节。
        s_page = heap_caps_malloc(PRACTICE_PAGE_MAX_BYTES + 1, MALLOC_CAP_SPIRAM);
    }
    if (s_groups == NULL || s_page == NULL)
    {
        ESP_LOGE(TAG, "!!! PSRAM 取不到曲目缓冲，本次启动不下发曲子");
        return false;
    }
    ESP_LOGI(TAG, "+++ 曲目缓冲就绪 %u 组（PSRAM %u 字节）+ 收包 %u 字节",
             (unsigned)PRACTICE_SCORE_MAX_GROUPS,
             (unsigned)(PRACTICE_SCORE_MAX_GROUPS * sizeof(*s_groups)),
             (unsigned)(PRACTICE_PAGE_MAX_BYTES + 1));
    return true;
}

void practice_score_note_assignment(const char *score_id_hex, uint16_t group_count,
                                    uint16_t page_count)
{
    uint8_t wanted[PRACTICE_PAGE_SCORE_ID_BYTES];
    bool same = false;

    if (!parse_hex32(score_id_hex, wanted))
    {
        return;
    }
    WANTED_LOCK();
    if (s_have_wanted && memcmp(s_wanted, wanted, sizeof(wanted)) == 0)
    {
        same = true;
    }
    else
    {
        if (memcmp(s_holding, wanted, sizeof(wanted)) != 0)
        {
            atomic_store_explicit(&s_ready, false, memory_order_release);
        }
        memcpy(s_wanted, wanted, sizeof(wanted));
        s_have_wanted = true;
        s_retry_at_us = 0;
        s_retry_backoff_us = 0;
    }
    WANTED_UNLOCK();
    if (same)
    {
        return;
    }
    // 只打前 16 位十六进制：够区分是哪一首，又不必把整串塞进日志。
    ESP_LOGI(TAG, "+++ 指派曲目 score=%.16s 组=%u 页=%u",
             score_id_hex, (unsigned)group_count, (unsigned)page_count);
}

void practice_score_note_none(void)
{
    // 取不到摘要不等于曲子没了；手里那首留着，只是不再安排新的下载。
    WANTED_LOCK();
    s_have_wanted = false;
    WANTED_UNLOCK();
}

bool practice_score_copy(practice_target_group_t *destination, uint16_t capacity,
                         uint16_t *count)
{
    bool ok = false;

    if (count == NULL) return false;
    *count = 0;
    if (destination == NULL) return false;
    if (atomic_flag_test_and_set_explicit(&s_owner, memory_order_acquire)) return false;

    if (atomic_load_explicit(&s_ready, memory_order_acquire) && capacity >= s_count)
    {
        memcpy(destination, s_groups, (size_t)s_count * sizeof(*s_groups));
        // 指派不用等这次复制；若复制期间旧谱失效，调用方必须丢掉这一份。
        if (atomic_load_explicit(&s_ready, memory_order_acquire))
        {
            *count = s_count;
            ok = true;
        }
    }
    atomic_flag_clear_explicit(&s_owner, memory_order_release);
    return ok;
}

static bool fetch_all(const char *token)
{
    // 整轮共用一条连接：一首曲子七页，每页各自建一次 TLS 的话，时间几乎全花在握手上。
    // 连接只属于本任务，出口统一销毁。
    esp_http_client_handle_t connection = NULL;
    char path[PRACTICE_SCORE_PATH_MAX];
    uint16_t page = 0;
    uint64_t started = (uint64_t)esp_timer_get_time();
    size_t length;
    int status;
    bool ok = false;
    practice_page_result_t result;

    // round 已取得所有权；从 reset 前到本轮退出都不允许输入读取缓冲。
    atomic_store_explicit(&s_ready, false, memory_order_release);
    s_count = 0;
    if (!practice_score_loader_reset(&s_loader, s_groups, PRACTICE_SCORE_MAX_GROUPS))
    {
        goto done;
    }
    do
    {
        snprintf(path, sizeof(path), "/api/v1/device/practice/targets?page=%u", (unsigned)page);
        // 取前清零：页长由页头自述，声称的字节要是没收到，读到的就是这片零，
        // 摘要随即对不上，不会把残页当成一首曲子。
        memset(s_page, 0, PRACTICE_PAGE_MAX_BYTES + 1);
        status = cloud_client_request_reuse(&connection, HTTP_METHOD_GET, path, token, NULL,
                                            (char *)s_page, PRACTICE_PAGE_MAX_BYTES + 1);
        if (status != 200)
        {
            ESP_LOGW(TAG, "!!! 曲目第 %u 页取回失败 status=%d", (unsigned)page, status);
            goto done;
        }
        length = practice_page_expected_length(s_page, PRACTICE_PAGE_MAX_BYTES);
        result = (length == 0) ? PRACTICE_PAGE_BAD_LENGTH
                               : practice_score_loader_accept(&s_loader, s_page, length, score_sha256);
        if (result != PRACTICE_PAGE_OK)
        {
            ESP_LOGE(TAG, "!!! 曲目第 %u 页不合法 reason=%s", (unsigned)page,
                     practice_page_reason(result));
            goto done;
        }
        page++;
    } while (!practice_score_loader_complete(&s_loader) && page < s_loader.page_count);

    if (!practice_score_loader_complete(&s_loader))
    {
        ESP_LOGE(TAG, "!!! 曲目只收到 %u/%u 组，不算一首完整的曲子",
                 (unsigned)s_loader.received, (unsigned)s_loader.total);
        goto done;
    }
    // 页摘要和页间 ID 一致仍不代表是当前指派，不能把服务器的旧谱交给输入。
    {
        uint8_t wanted_snap[PRACTICE_PAGE_SCORE_ID_BYTES];
        WANTED_LOCK();
        memcpy(wanted_snap, s_wanted, sizeof(wanted_snap));
        WANTED_UNLOCK();
        if (memcmp(s_loader.score_id, wanted_snap, sizeof(wanted_snap)) != 0)
        {
            ESP_LOGW(TAG, "!!! 曲目与当前指派不符，等待重取");
            goto done;
        }
    }
    memcpy(s_holding, s_loader.score_id, sizeof(s_holding));
    s_count = s_loader.received;
    atomic_store_explicit(&s_ready, true, memory_order_release);
    ok = true;
    ESP_LOGI(TAG, "+++ 曲目已载入 组=%u 页=%u 用时=%u ms",
             (unsigned)s_count, (unsigned)s_loader.page_count,
             (unsigned)(((uint64_t)esp_timer_get_time() - started) / 1000));

done:
    // 复用只在这一轮内有意义：留着一条闲置的 TLS 连接白占内存，也会被对端先关。
    if (connection != NULL) esp_http_client_cleanup(connection);
    return ok;
}

bool practice_score_needs_round(void)
{
    uint8_t wanted_snap[PRACTICE_PAGE_SCORE_ID_BYTES];
    bool have_wanted;
    uint64_t retry_at;

    if (ota_update_busy())
    {
        return false;
    }
    WANTED_LOCK();
    have_wanted = s_have_wanted;
    memcpy(wanted_snap, s_wanted, sizeof(wanted_snap));
    retry_at = s_retry_at_us;
    WANTED_UNLOCK();
    if (!have_wanted)
    {
        return false;
    }
    if (atomic_load_explicit(&s_ready, memory_order_acquire) &&
        memcmp(s_holding, wanted_snap, sizeof(s_holding)) == 0)
    {
        return false;
    }
    return (uint64_t)esp_timer_get_time() >= retry_at;
}

void practice_score_round(const char *token)
{
    uint8_t wanted_snap[PRACTICE_PAGE_SCORE_ID_BYTES];
    bool have_wanted;
    uint64_t now;
    bool ok;

    WANTED_LOCK();
    have_wanted = s_have_wanted;
    memcpy(wanted_snap, s_wanted, sizeof(wanted_snap));
    WANTED_UNLOCK();
    if (token == NULL || !have_wanted)
    {
        return;
    }
    if (atomic_load_explicit(&s_ready, memory_order_acquire) &&
        memcmp(s_holding, wanted_snap, sizeof(s_holding)) == 0)
    {
        return;   // 手里就是服务器要的那一首
    }
    // 下固件期间整条链路让给镜像；曲子晚几分钟没关系，镜像下不完要重来。
    if (ota_update_busy())
    {
        return;
    }
    now = (uint64_t)esp_timer_get_time();
    if (now < s_retry_at_us)
    {
        return;
    }
    // 输入最多复制一首；争用不是下载失败，不消耗指派，也不进入失败退避。
    if (atomic_flag_test_and_set_explicit(&s_owner, memory_order_acquire)) return;
    if (!ensure_buffers())
    {
        s_have_wanted = false;   // 没有缓冲就别反复试
        atomic_flag_clear_explicit(&s_owner, memory_order_release);
        return;
    }
    ok = fetch_all(token);
    atomic_flag_clear_explicit(&s_owner, memory_order_release);
    if (ok)
    {
        s_retry_backoff_us = 0;
        s_retry_at_us = 0;
        return;
    }
    s_retry_backoff_us = (s_retry_backoff_us == 0) ? PRACTICE_RETRY_FIRST_US
                                                   : s_retry_backoff_us * 2;
    if (s_retry_backoff_us > PRACTICE_RETRY_MAX_US) s_retry_backoff_us = PRACTICE_RETRY_MAX_US;
    s_retry_at_us = (uint64_t)esp_timer_get_time() + s_retry_backoff_us;
    ESP_LOGW(TAG, "曲目取回未完成，%u 秒后再试", (unsigned)(s_retry_backoff_us / 1000000ULL));
}
