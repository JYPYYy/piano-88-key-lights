#include "piano_light_frame.h"
#include "piano_key_mapping.h"
#include <stddef.h>
#include <string.h>

bool piano_light_frame(const bool keys[128], piano_light_direction_t direction,
                       bool sustain, uint8_t frame[PIANO_LIGHT_FRAME_BYTES])
{
    unsigned key, led;
    bool held[88];
    int16_t owners[176];
    if (frame == NULL) return false;
    memset(frame, 0, PIANO_LIGHT_FRAME_BYTES);
    if (keys == NULL || (direction != PIANO_LIGHT_LOW_FIRST && direction != PIANO_LIGHT_HIGH_FIRST))
        return false;
    for (key = 0; key < 88; key++) held[key] = keys[key + 21];
    piano_key_mapping_owners(held, direction == PIANO_LIGHT_HIGH_FIRST, owners);
    for (led = 0; led < 176; led++)
    {
        if (owners[led] < 0) continue;
        frame[led * 3] = sustain ? 8 : PIANO_LIGHT_MAX_LEVEL;
        frame[led * 3 + 1] = sustain ? PIANO_LIGHT_MAX_LEVEL : 2;
        frame[led * 3 + 2] = sustain ? 2 : PIANO_LIGHT_MAX_LEVEL;
    }
    return true;
}
