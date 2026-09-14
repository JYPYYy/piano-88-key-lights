#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "sdkconfig.h"
#include "manifest_verify.h"
#include "device_id.h"
#include "cJSON.h"
#include "esp_chip_info.h"
#include "mbedtls/base64.h"
#include "mbedtls/pk.h"
#include "mbedtls/sha256.h"
#include "nvs.h"

#define MANIFEST_DOMAIN "PIANO-OTA-MANIFEST-2"
#define MANIFEST_PARTITION "p0-4mb-190000-v1"

// Decimal and identifier spelling is shared with server/app/manifest.py.
static bool parse_uint(const char *text, uint32_t *value)
{
    unsigned long n;
    const char *p;
    if (!text[0] || (text[0] == '0' && text[1])) return false;
    for (p = text; *p; ++p) if (*p < '0' || *p > '9') return false;
    if (strlen(text) > 10) return false;
    n = strtoul(text, NULL, 10);
    if (n > 2147483647UL) return false;
    *value = (uint32_t)n;
    return true;
}

static bool identifier(const char *text, size_t max)
{
    size_t n = strlen(text);
    if (n == 0 || n > max) return false;
    for (size_t i = 0; i < n; ++i)
    {
        char c = text[i];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
              (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-')) return false;
    }
    return true;
}

// One NVS owner: attempted release high-water blocks replay after failed trial too.
static esp_err_t read_floor(uint32_t *sequence, uint32_t *epoch)
{
    nvs_handle_t nvs;
    uint32_t value;
    esp_err_t err = nvs_open("piano_ota", NVS_READONLY, &nvs);
    *sequence = CONFIG_PIANO_RELEASE_SEQUENCE;
    *epoch = CONFIG_PIANO_SECURITY_EPOCH;
    if (err == ESP_ERR_NVS_NOT_FOUND) return ESP_OK;
    if (err != ESP_OK) return err;
    err = nvs_get_u32(nvs, "sequence", &value);
    if (err == ESP_OK && value > *sequence) *sequence = value;
    if (err != ESP_OK && err != ESP_ERR_NVS_NOT_FOUND) { nvs_close(nvs); return err; }
    err = nvs_get_u32(nvs, "epoch", &value);
    if (err == ESP_OK && value > *epoch) *epoch = value;
    nvs_close(nvs);
    return err == ESP_ERR_NVS_NOT_FOUND ? ESP_OK : err;
}

esp_err_t manifest_read_floor(uint32_t *sequence, uint32_t *epoch)
{
    uint32_t current_sequence;
    uint32_t current_epoch;
    esp_err_t err;

    if (sequence == NULL || epoch == NULL)
    {
        return ESP_ERR_INVALID_ARG;
    }
    err = read_floor(&current_sequence, &current_epoch);
    if (err == ESP_OK)
    {
        *sequence = current_sequence;
        *epoch = current_epoch;
    }
    return err;
}

bool manifest_verify(const char *json, size_t json_len, ota_manifest_t *out, const char **reason)
{
    cJSON *root = NULL;
    cJSON *payload;
    cJSON *signature;
    char *encoded = NULL;
    const char *end = NULL;
    mbedtls_pk_context key;
    unsigned char der[512], sig[384], digest[32];
    size_t der_len = 0, sig_len = 0, length;
    char body[768], *fields[13], *p;
    uint32_t epoch, sequence, rev_min, rev_max, size, slot, floor, epoch_floor;
    esp_chip_info_t chip;
    bool ok = false;
    *reason = "签名授权无效或受控公钥未配置";
    memset(out, 0, sizeof(*out));
    mbedtls_pk_init(&key);
    if (!CONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64[0]) goto done;
    // Restrict wire spelling: ASCII compact JSON, only LF escapes. This rejects
    // decoded NUL before cJSON loses its length; exact reprint rejects duplicates,
    // escaped keys, whitespace and trailing garbage consistently with the server.
    if (!json_len || json_len >= 1536) goto done;
    for (size_t i = 0; i < json_len; ++i)
    {
        if ((unsigned char)json[i] < 32 || (unsigned char)json[i] > 126) goto done;
        if (json[i] == '\\')
        {
            if (++i >= json_len || json[i] != 'n') goto done;
        }
    }
    root = cJSON_ParseWithLengthOpts(json, json_len, &end, false);
    if (end != json + json_len) goto done;
    encoded = cJSON_PrintUnformatted(root);
    if (!encoded || strlen(encoded) != json_len || memcmp(encoded, json, json_len)) goto done;
    if (!cJSON_IsObject(root) || cJSON_GetArraySize(root) != 2) goto done;
    payload = cJSON_GetObjectItemCaseSensitive(root, "payload");
    signature = cJSON_GetObjectItemCaseSensitive(root, "signature");
    if (!cJSON_IsString(payload) || !cJSON_IsString(signature) ||
        strcmp(root->child->string, "payload") || strcmp(root->child->next->string, "signature")) goto done;
    // RSA-3072 signature is exactly 384 bytes => 512 base64 chars, no padding.
    if (strlen(signature->valuestring) != 512) goto done;
    for (size_t i = 0; i < 512; ++i)
    {
        char c = signature->valuestring[i];
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
              (c >= '0' && c <= '9') || c == '+' || c == '/')) goto done;
    }
    length = strlen(payload->valuestring);
    if (!length || length >= sizeof(body)) goto done;
    if (mbedtls_base64_decode(der, sizeof(der), &der_len,
        (const unsigned char *)CONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64,
        strlen(CONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64)) != 0) goto done;
    if (mbedtls_pk_parse_public_key(&key, der, der_len) != 0 ||
        mbedtls_pk_get_type(&key) != MBEDTLS_PK_RSA || mbedtls_pk_get_bitlen(&key) != 3072) goto done;
    if (mbedtls_base64_decode(sig, sizeof(sig), &sig_len,
        (unsigned char *)signature->valuestring, strlen(signature->valuestring)) != 0 || sig_len != sizeof(sig)) goto done;
    if (mbedtls_sha256((unsigned char *)payload->valuestring, length, digest, 0) != 0 ||
        mbedtls_pk_verify(&key, MBEDTLS_MD_SHA256, digest, sizeof(digest), sig, sig_len) != 0) goto done;
    memcpy(body, payload->valuestring, length + 1);
    p = body;
    for (int i = 0; i < 13; ++i)
    {
        fields[i] = p;
        p = strchr(p, '\n');
        if (!p) goto done;
        *p++ = '\0';
    }
    if (*p || strcmp(fields[0], MANIFEST_DOMAIN) || strcmp(fields[1], PIANO_BOARD_ID) ||
        strcmp(fields[2], device_id_get()) || !identifier(fields[3], 31) ||
        strcmp(fields[11], MANIFEST_PARTITION) || strcmp(fields[12], "1")) goto done;
    if (!parse_uint(fields[4], &epoch) || !parse_uint(fields[5], &sequence) ||
        !parse_uint(fields[6], &rev_min) || !parse_uint(fields[7], &rev_max) ||
        !parse_uint(fields[8], &size) || !parse_uint(fields[10], &slot)) goto done;
    if (!epoch || !sequence) goto done;
    if (read_floor(&floor, &epoch_floor) != ESP_OK || sequence <= floor || epoch < epoch_floor)
    {
        *reason = "OTA_ATTEMPT_CONSUMED: 需要更高序列且不降低epoch的签名授权";
        goto done;
    }
    esp_chip_info(&chip);
    if (rev_min > rev_max || chip.revision < rev_min || chip.revision > rev_max ||
        size == 0 || size > 1474560 || size > slot || slot > 0x190000) goto done;
    if (strlen(fields[9]) != 64) goto done;
    for (int i = 0; i < 32; ++i)
    {
        char hex[3] = {fields[9][i * 2], fields[9][i * 2 + 1], 0};
        for (int j = 0; j < 2; ++j)
            if (!((hex[j] >= '0' && hex[j] <= '9') || (hex[j] >= 'a' && hex[j] <= 'f'))) goto done;
        out->sha256[i] = (uint8_t)strtoul(hex, NULL, 16);
    }
    snprintf(out->version, sizeof(out->version), "%s", fields[3]);
    snprintf(out->image_path, sizeof(out->image_path), "/api/v1/device/update/image/%s", out->version);
    out->size = size; out->slot_min_size = slot; out->security_epoch = epoch; out->sequence = sequence;
    ok = true;
done:
    cJSON_free(encoded);
    cJSON_Delete(root);
    mbedtls_pk_free(&key);
    return ok;
}

esp_err_t manifest_record_attempt(const ota_manifest_t *mf)
{
    nvs_handle_t nvs;
    esp_err_t err = nvs_open("piano_ota", NVS_READWRITE, &nvs);
    if (err != ESP_OK) return err;
    err = nvs_set_u32(nvs, "sequence", mf->sequence);
    if (err == ESP_OK) err = nvs_set_u32(nvs, "epoch", mf->security_epoch);
    if (err == ESP_OK) err = nvs_commit(nvs);
    nvs_close(nvs);
    return err;
}

// Hash downloaded signed bytes before esp_ota_end / boot selection (plaintext P0).
esp_err_t manifest_check_image(const esp_partition_t *partition, const ota_manifest_t *mf)
{
    mbedtls_sha256_context ctx;
    uint8_t block[1024], digest[32];
    esp_err_t err = ESP_OK;
    mbedtls_sha256_init(&ctx);
    if (mbedtls_sha256_starts(&ctx, 0) != 0) err = ESP_FAIL;
    for (uint32_t offset = 0; err == ESP_OK && offset < mf->size; offset += sizeof(block))
    {
        size_t n = mf->size - offset;
        if (n > sizeof(block)) n = sizeof(block);
        err = esp_partition_read(partition, offset, block, n);
        if (err == ESP_OK && mbedtls_sha256_update(&ctx, block, n) != 0) err = ESP_FAIL;
    }
    if (err == ESP_OK && mbedtls_sha256_finish(&ctx, digest) != 0) err = ESP_FAIL;
    mbedtls_sha256_free(&ctx);
    if (err == ESP_OK && memcmp(digest, mf->sha256, 32)) err = ESP_ERR_INVALID_CRC;
    return err;
}
