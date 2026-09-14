#include <inttypes.h>
#include <string.h>

#include "self_test.h"

#include "board_info.h"
#include "log_ring.h"

#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "nvs.h"

static const char *TAG = "selftest";

// 自检门槛。定得太高会把正常版本判失败，太低就失去意义。
// 这些是本项目的建议值，不是厂商保证，首烧实测后按 board-info 的实际余量再校准。
#define SELFTEST_MIN_INTERNAL_FREE      (40 * 1024)
#define SELFTEST_MIN_LARGEST_BLOCK      (16 * 1024)

#define SELFTEST_NVS_NS                 "piano_st"
#define SELFTEST_NVS_KEY                "probe"

// NVS 读写探针。存储坏了会导致配网和身份全部失效，必须在 mark valid 前发现。
static bool self_test_nvs(void)
{
    nvs_handle_t h;
    uint32_t     wrote;
    uint32_t     readback;

    if (nvs_open(SELFTEST_NVS_NS, NVS_READWRITE, &h) != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 自检失败：NVS 打不开");
        return false;
    }
    wrote = (uint32_t)(esp_timer_get_time() & 0xFFFFFFFF);
    readback = 0;

    if (nvs_set_u32(h, SELFTEST_NVS_KEY, wrote) != ESP_OK || nvs_commit(h) != ESP_OK
        || nvs_get_u32(h, SELFTEST_NVS_KEY, &readback) != ESP_OK || readback != wrote)
    {
        nvs_close(h);
        ESP_LOGE(TAG, "!!! 自检失败：NVS 写入后读回不一致");
        return false;
    }
    nvs_erase_key(h, SELFTEST_NVS_KEY);
    nvs_commit(h);
    nvs_close(h);
    return true;
}

// 分区一致性。终址越过实际 Flash 说明分区表和硬件对不上，绝不能继续 OTA。
static bool self_test_partitions(const board_info_t *info)
{
    if (esp_ota_get_running_partition() == NULL)
    {
        ESP_LOGE(TAG, "!!! 自检失败：找不到运行分区");
        return false;
    }
    if (esp_ota_get_next_update_partition(NULL) == NULL)
    {
        ESP_LOGE(TAG, "!!! 自检失败：找不到另一个 OTA 槽，双槽回滚不成立");
        return false;
    }
    if (esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_SPIFFS,
                                 "storage") == NULL)
    {
        ESP_LOGE(TAG, "!!! 自检失败：storage 分区缺失");
        return false;
    }
    if (info->flash_bytes > 0 && info->partition_end_addr > info->flash_bytes)
    {
        ESP_LOGE(TAG, "!!! 自检失败：分区终址 0x%" PRIx32 " 超出实际 Flash 0x%" PRIx32,
                 info->partition_end_addr, info->flash_bytes);
        return false;
    }
    return true;
}

// 内存余量。最大连续块单独看，因为 TLS 握手一次要一大块连续内存。
static bool self_test_memory(const board_info_t *info)
{
    if (info->heap_internal_free < SELFTEST_MIN_INTERNAL_FREE)
    {
        ESP_LOGE(TAG, "!!! 自检失败：内部堆空闲 %u 低于门槛 %d",
                 (unsigned)info->heap_internal_free, SELFTEST_MIN_INTERNAL_FREE);
        return false;
    }
    if (info->heap_internal_largest_block < SELFTEST_MIN_LARGEST_BLOCK)
    {
        ESP_LOGE(TAG, "!!! 自检失败：最大连续块 %u 低于门槛 %d，TLS 握手可能分配不到",
                 (unsigned)info->heap_internal_largest_block, SELFTEST_MIN_LARGEST_BLOCK);
        return false;
    }
    return true;
}

// Wi-Fi 驱动是否起来。只查驱动状态，不要求连上任何热点。
static bool self_test_wifi_driver(void)
{
    wifi_mode_t mode;

    if (esp_wifi_get_mode(&mode) != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 自检失败：Wi-Fi 驱动未就绪");
        return false;
    }
    return true;
}

esp_err_t self_test_run(void)
{
    board_info_t info;
    int64_t      start_us;
    int64_t      elapsed_ms;
    bool         ok;

    start_us = esp_timer_get_time();
    board_info_collect(&info);

    ok = self_test_nvs();
    ok = self_test_partitions(&info) && ok;
    ok = self_test_memory(&info) && ok;
    ok = self_test_wifi_driver() && ok;

    if (ok && log_ring_pending() == 0 && log_ring_dropped() == 0)
    {
        // 日志环形缓冲一条都没有，说明钩子没挂上，远程诊断会整个失效。
        ESP_LOGE(TAG, "!!! 自检失败：日志缓冲无任何记录，远程诊断不可用");
        ok = false;
    }

    elapsed_ms = (esp_timer_get_time() - start_us) / 1000;
    if (elapsed_ms > (int64_t)CONFIG_PIANO_SELFTEST_TIMEOUT_S * 1000)
    {
        ESP_LOGE(TAG, "!!! 自检超时：耗时 %" PRId64 " ms", elapsed_ms);
        ok = false;
    }

    ESP_LOGW(TAG, "[state] 自检结果=%s 耗时=%" PRId64 " ms", ok ? "通过" : "失败", elapsed_ms);
    return ok ? ESP_OK : ESP_FAIL;
}
