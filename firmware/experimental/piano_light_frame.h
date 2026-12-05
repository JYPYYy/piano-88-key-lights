#ifndef PIANO_LIGHT_FRAME_H
#define PIANO_LIGHT_FRAME_H
#include <stdbool.h>
#include <stdint.h>
#define PIANO_LIGHT_COUNT 176
#define PIANO_LIGHT_FRAME_BYTES (PIANO_LIGHT_COUNT * 3)
// 统一的单分量亮度上限，任何出灯路径都不得超过它。
#define PIANO_LIGHT_MAX_LEVEL 12
typedef enum { PIANO_LIGHT_UNCONFIRMED, PIANO_LIGHT_LOW_FIRST, PIANO_LIGHT_HIGH_FIRST } piano_light_direction_t;
// One owner; output is GRB, two adjacent LEDs per key. Unknown direction stays dark.
// Level capped at 12/255 per component; electrical current still requires measurement.
bool piano_light_frame(const bool keys[128], piano_light_direction_t direction,
                       bool sustain, uint8_t frame[PIANO_LIGHT_FRAME_BYTES]);
#endif
