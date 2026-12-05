// Signed OTA authorization; only verified fields reach the download owner.
#pragma once
#include "app_common.h"
#include "esp_partition.h"

typedef struct
{
    char version[32];
    char image_path[96];
    uint32_t size;
    uint32_t security_epoch;
    uint32_t slot_min_size;
    uint32_t sequence;
    uint8_t sha256[32];
} ota_manifest_t;

// 只读当前防重放下限，包含编译值与NVS历史尝试值；失败不返回猜测值。
esp_err_t manifest_read_floor(uint32_t *sequence, uint32_t *epoch);

bool manifest_verify(const char *json, size_t json_len, ota_manifest_t *out, const char **reason);
// Persist attempted sequence before activation; never consulted by bootloader rollback.
esp_err_t manifest_record_attempt(const ota_manifest_t *mf);
esp_err_t manifest_check_image(const esp_partition_t *partition, const ota_manifest_t *mf);
