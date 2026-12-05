// 板卡与运行状态自报。首次烧录后用它确认真实硬件是否与分区表假设一致。
#pragma once

#include "app_common.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    char     chip_model[16];        // 芯片型号字符串，例如 ESP32-S3
    int      chip_cores;
    int      chip_revision;         // 主版本*100+次版本，Espressif 5.x 口径
    uint32_t flash_bytes;           // 实际检测到的 Flash 容量，不是 Kconfig 假设值
    bool     flash_matches_build;   // 与构建假设的 4MB 是否一致
    bool     psram_present;         // 目标板标称 2MB，未实测前只信这里的运行时结果
    size_t   psram_bytes;
    size_t   heap_internal_free;
    size_t   heap_internal_min_ever;
    size_t   heap_internal_largest_block;  // 最大连续块，决定最大单次分配能不能成
    size_t   heap_psram_free;
    int      reset_reason;
    char     running_slot[17];      // ota_0 / ota_1 / factory；分区 label 上限 16 字节加结尾
    int      ota_state;             // esp_ota_img_states_t
    char     app_version[32];
    char     idf_version[32];
    char     compile_time[40];      // date + 空格 + time，留足不触发截断告警
    uint32_t partition_end_addr;    // 分区表最高终址，用于核对不越界
} board_info_t;

// 采集一次运行时快照。不缓存，每次调用重新读取。
void board_info_collect(board_info_t *info);

// 按固定格式打印到控制台。首烧现场就靠这段输出判断硬件是否符合假设。
void board_info_log(void);

// 序列化成心跳用的 JSON 片段。只含诊断字段，绝不含 SSID、口令或令牌。
// 返回写入长度，缓冲不足返回 0。
size_t board_info_to_json(char *buf, size_t buf_len);

#ifdef __cplusplus
}
#endif
