#include <inttypes.h>
#include <stdio.h>
#include <string.h>

#include "board_info.h"

#include "esp_app_desc.h"
#include "esp_chip_info.h"
#include "esp_flash.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_system.h"

#if CONFIG_SPIRAM
#include "esp_psram.h"
#endif

static const char *TAG = "board";

// 复位原因转人话。首烧和 OTA 现场最常问的就是它为什么重启。
static const char *board_reset_reason_text(int reason)
{
    switch (reason)
    {
    case ESP_RST_POWERON:   return "上电";
    case ESP_RST_EXT:       return "外部复位脚";
    case ESP_RST_SW:        return "软件复位";
    case ESP_RST_PANIC:     return "异常崩溃";
    case ESP_RST_INT_WDT:   return "中断看门狗";
    case ESP_RST_TASK_WDT:  return "任务看门狗";
    case ESP_RST_WDT:       return "其它看门狗";
    case ESP_RST_DEEPSLEEP: return "深睡唤醒";
    case ESP_RST_BROWNOUT:  return "欠压";
    case ESP_RST_SDIO:      return "SDIO";
    default:                return "未知";
    }
}

// OTA 槽状态转人话。PENDING_VERIFY 表示这次是新版本的试运行启动。
static const char *board_ota_state_text(int state)
{
    switch (state)
    {
    case ESP_OTA_IMG_NEW:            return "NEW";
    case ESP_OTA_IMG_PENDING_VERIFY: return "PENDING_VERIFY";
    case ESP_OTA_IMG_VALID:          return "VALID";
    case ESP_OTA_IMG_INVALID:        return "INVALID";
    case ESP_OTA_IMG_ABORTED:        return "ABORTED";
    default:                         return "UNDEFINED";
    }
}

// 遍历分区表求最高终址，用来核对是否越过实际 Flash 容量。
static uint32_t board_partition_end_addr(void)
{
    esp_partition_iterator_t it;
    const esp_partition_t   *part;
    uint32_t                 end;
    uint32_t                 part_end;

    end = 0;
    it = esp_partition_find(ESP_PARTITION_TYPE_ANY, ESP_PARTITION_SUBTYPE_ANY, NULL);
    while (it != NULL)
    {
        part = esp_partition_get(it);
        part_end = part->address + part->size;
        if (part_end > end)
        {
            end = part_end;
        }
        it = esp_partition_next(it);
    }
    esp_partition_iterator_release(it);
    return end;
}

void board_info_collect(board_info_t *info)
{
    esp_chip_info_t        chip;
    const esp_partition_t *running;
    const esp_app_desc_t  *desc;
    esp_ota_img_states_t   state;
    uint32_t               flash_size;

    if (info == NULL)
    {
        return;
    }
    memset(info, 0, sizeof(*info));

    esp_chip_info(&chip);
    snprintf(info->chip_model, sizeof(info->chip_model), "%s",
             (chip.model == CHIP_ESP32S3) ? "ESP32-S3" : "非S3");
    info->chip_cores = chip.cores;
    info->chip_revision = chip.revision;

    flash_size = 0;
    if (esp_flash_get_physical_size(NULL, &flash_size) != ESP_OK)
    {
        flash_size = 0;
    }
    info->flash_bytes = flash_size;
    info->flash_matches_build = (flash_size == PIANO_EXPECTED_FLASH_BYTES);

#if CONFIG_SPIRAM
    info->psram_present = esp_psram_is_initialized();
    info->psram_bytes = info->psram_present ? esp_psram_get_size() : 0;
#else
    info->psram_present = false;
    info->psram_bytes = 0;
#endif

    info->heap_internal_free = heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    info->heap_internal_min_ever = heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    info->heap_internal_largest_block = heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    info->heap_psram_free = heap_caps_get_free_size(MALLOC_CAP_SPIRAM);

    info->reset_reason = (int)esp_reset_reason();

    running = esp_ota_get_running_partition();
    if (running != NULL)
    {
        snprintf(info->running_slot, sizeof(info->running_slot), "%s", running->label);
        if (esp_ota_get_state_partition(running, &state) == ESP_OK)
        {
            info->ota_state = (int)state;
        }
        else
        {
            info->ota_state = -1;
        }
    }

    desc = esp_app_get_description();
    if (desc != NULL)
    {
        snprintf(info->app_version, sizeof(info->app_version), "%s", desc->version);
        snprintf(info->idf_version, sizeof(info->idf_version), "%s", desc->idf_ver);
        snprintf(info->compile_time, sizeof(info->compile_time), "%s %s", desc->date, desc->time);
    }

    info->partition_end_addr = board_partition_end_addr();
}

void board_info_log(void)
{
    board_info_t info;

    board_info_collect(&info);

    ESP_LOGI(TAG, "+++ board=%s app=%s idf=%s built=%s",
             PIANO_BOARD_ID, info.app_version, info.idf_version, info.compile_time);
    ESP_LOGI(TAG, "+++ chip=%s rev=%d cores=%d 复位原因=%s",
             info.chip_model, info.chip_revision, info.chip_cores,
             board_reset_reason_text(info.reset_reason));
    ESP_LOGI(TAG, "+++ flash实测=%" PRIu32 " 字节 构建假设=%d 字节 分区终址=0x%" PRIx32,
             info.flash_bytes, PIANO_EXPECTED_FLASH_BYTES, info.partition_end_addr);
    ESP_LOGI(TAG, "+++ psram=%s 容量=%u 字节", info.psram_present ? "有" : "无",
             (unsigned)info.psram_bytes);
    ESP_LOGI(TAG, "+++ 内部堆 空闲=%u 历史最低=%u 最大连续块=%u",
             (unsigned)info.heap_internal_free, (unsigned)info.heap_internal_min_ever,
             (unsigned)info.heap_internal_largest_block);
    ESP_LOGI(TAG, "+++ 运行槽=%s 槽状态=%s", info.running_slot,
             board_ota_state_text(info.ota_state));

    // 硬件与构建假设不符时必须刺眼，不能让它悄悄跑下去。
    if (!info.flash_matches_build)
    {
        ESP_LOGE(TAG, "!!! Flash 实测容量与构建假设不一致，当前分区表作废，必须按实测容量重算后重新烧录");
    }
    if (info.flash_bytes > 0 && info.partition_end_addr > info.flash_bytes)
    {
        ESP_LOGE(TAG, "!!! 分区表终址 0x%" PRIx32 " 超出实际 Flash 0x%" PRIx32 "，禁止继续 OTA",
                 info.partition_end_addr, info.flash_bytes);
    }
#if CONFIG_SPIRAM
    if (!info.psram_present)
    {
        ESP_LOGW(TAG, "!!! 构建开启了 PSRAM 但运行时未初始化成功，2MB PSRAM 假设不成立");
    }
#endif
}

size_t board_info_to_json(char *buf, size_t buf_len)
{
    board_info_t info;
    int          written;

    if (buf == NULL || buf_len == 0)
    {
        return 0;
    }
    board_info_collect(&info);

    written = snprintf(buf, buf_len,
                       "\"board\":\"%s\",\"app_version\":\"%s\",\"idf_version\":\"%s\","
                       "\"chip\":\"%s\",\"chip_revision\":%d,"
                       "\"flash_bytes\":%" PRIu32 ",\"psram_bytes\":%u,"
                       "\"heap_internal_free\":%u,\"heap_internal_min_ever\":%u,"
                       "\"heap_largest_block\":%u,\"heap_psram_free\":%u,"
                       "\"reset_reason\":%d,\"slot\":\"%s\",\"ota_state\":%d",
                       PIANO_BOARD_ID, info.app_version, info.idf_version,
                       info.chip_model, info.chip_revision,
                       info.flash_bytes, (unsigned)info.psram_bytes,
                       (unsigned)info.heap_internal_free, (unsigned)info.heap_internal_min_ever,
                       (unsigned)info.heap_internal_largest_block, (unsigned)info.heap_psram_free,
                       info.reset_reason, info.running_slot, info.ota_state);

    if (written < 0 || (size_t)written >= buf_len)
    {
        return 0;
    }
    return (size_t)written;
}
