#ifndef PIANO_LIGHTS_H
#define PIANO_LIGHTS_H
#include "esp_err.h"
#include "piano_light_frame.h"
// Single input-owner task only (including metrics reads). Direction must be explicitly confirmed.
// Lifetime counters; timing ends when the owner observes RMT completion, before reset delay.
// A recovered timeout includes the time until the later wait observes completion; not optical latency.
typedef struct
{
    uint64_t last_submit_to_complete_us;
    uint64_t max_submit_to_complete_us;
    uint32_t submit_count; // Actual rmt_transmit attempts, including rejected submissions.
    uint32_t frame_count; // Confirmed completions, including completion after an earlier timeout.
    uint32_t failure_count; // Failed submit/wait operations; repeated failed waits count separately.
    uint32_t skipped_frame_count; // Identical successful frames skipped; clear is never skipped.
} piano_lights_metrics_t;
void piano_lights_get_metrics(piano_lights_metrics_t *metrics);
esp_err_t piano_lights_start(piano_light_direction_t direction);
esp_err_t piano_lights_show(const bool keys[128], bool sustain);
// 质检等任意图案的唯一原始帧出口：每个分量强制限幅到 PIANO_LIGHT_MAX_LEVEL，
// 传输失败由调用方当作故障处理并改走清灯。
esp_err_t piano_lights_show_frame(const uint8_t frame[PIANO_LIGHT_FRAME_BYTES]);
// Always submits black, even after a successful black frame; retry after an error.
esp_err_t piano_lights_clear(void);
#endif
