#include "piano_calibration.h"
#include "nvs.h"
#include <string.h>
#define PIANO_CALIBRATION_VERSION 1U
typedef struct {
    uint32_t version;
    piano_key_calibration_t config;
} piano_saved_calibration_t;

// Input task owns persisted configuration and temporary preview together.
static piano_key_calibration_t s_saved_config;
static bool s_saved_valid;
static bool s_preview_active;

bool piano_calibration_preview(const piano_key_calibration_t *candidate)
{
    if (!piano_key_mapping_set(candidate)) return false;
    s_preview_active = true;
    return true;
}

void piano_calibration_preview_end(void)
{
    if (!s_preview_active) return;
    if (s_saved_valid) piano_key_mapping_set(&s_saved_config);
    else piano_key_mapping_clear();
    s_preview_active = false;
}

bool piano_calibration_preview_active(void)
{
    return s_preview_active;
}

bool piano_calibration_apply(const piano_key_calibration_t *candidate)
{
    float centres[88];
    nvs_handle_t handle;
    esp_err_t result;
    piano_saved_calibration_t saved;
    if (!piano_key_centres(candidate, centres)) return false;
    memset(&saved, 0, sizeof(saved));
    saved.version = PIANO_CALIBRATION_VERSION;
    saved.config = *candidate;
    if (nvs_open("piano_geometry", NVS_READWRITE, &handle) != ESP_OK) return false;
    result = nvs_set_blob(handle, "calibration", &saved, sizeof(saved));
    if (result == ESP_OK) result = nvs_commit(handle);
    nvs_close(handle);
    if (result != ESP_OK) return false;
    if (!piano_key_mapping_set(candidate)) return false;
    s_saved_config = *candidate;
    s_saved_valid = true;
    s_preview_active = false;
    return true;
}

void piano_calibration_load(void)
{
    nvs_handle_t handle;
    piano_saved_calibration_t saved;
    size_t size = sizeof(saved);
    esp_err_t result;
    if (nvs_open("piano_geometry", NVS_READONLY, &handle) != ESP_OK) return;
    result = nvs_get_blob(handle, "calibration", &saved, &size);
    nvs_close(handle);
    if (result == ESP_OK && size == sizeof(saved) && saved.version == PIANO_CALIBRATION_VERSION &&
        piano_key_mapping_set(&saved.config))
    {
        s_saved_config = saved.config;
        s_saved_valid = true;
        s_preview_active = false;
    }
}
