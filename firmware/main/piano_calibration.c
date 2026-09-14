#include "piano_calibration.h"
#include "nvs.h"
#include <string.h>
#define PIANO_CALIBRATION_VERSION 1U
typedef struct {
    uint32_t version;
    piano_key_calibration_t config;
} piano_saved_calibration_t;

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
    return piano_key_mapping_set(candidate);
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
    if (result == ESP_OK && size == sizeof(saved) && saved.version == PIANO_CALIBRATION_VERSION)
        piano_key_mapping_set(&saved.config);
}
