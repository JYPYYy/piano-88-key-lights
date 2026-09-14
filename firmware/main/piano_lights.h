#ifndef PIANO_LIGHTS_H
#define PIANO_LIGHTS_H
#include "esp_err.h"
#include "piano_light_frame.h"
// Single input-owner task only. Direction must be explicitly confirmed.
esp_err_t piano_lights_start(piano_light_direction_t direction);
esp_err_t piano_lights_show(const bool keys[128], bool sustain);
// 质检等任意图案的唯一原始帧出口：每个分量强制限幅到 PIANO_LIGHT_MAX_LEVEL，
// 传输失败由调用方当作故障处理并改走清灯。
esp_err_t piano_lights_show_frame(const uint8_t frame[PIANO_LIGHT_FRAME_BYTES]);
esp_err_t piano_lights_clear(void);
#endif
