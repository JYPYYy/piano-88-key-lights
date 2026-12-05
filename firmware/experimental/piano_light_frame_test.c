#include "piano_light_frame.h"
#include "piano_key_mapping.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
int main(void)
{
    bool keys[128] = {0};
    uint8_t frame[PIANO_LIGHT_FRAME_BYTES];
    unsigned i;
    keys[21] = true;
    assert(!piano_light_frame(keys, PIANO_LIGHT_UNCONFIRMED, false, frame));
    for(i=0;i<sizeof(frame);i++) assert(frame[i]==0);
    // 未校准使用归一化黑白键中心，独奏按中心误差选 3 或 4 颗灯。
    // 两灯是按键序号平分灯带（假设 88 键等宽），高音端自带 0.76 个白键的偏差。
    assert(piano_light_frame(keys, PIANO_LIGHT_LOW_FIRST, false, frame));
    assert(frame[0]==12 && frame[3]==12 && frame[6]==12 && frame[9]==0);
    assert(piano_light_frame(keys, PIANO_LIGHT_HIGH_FIRST, true, frame));
    assert(frame[519]==8 && frame[522]==8 && frame[523]==12 && frame[525]==8 && frame[0]==0);
    for(i=0;i<128;i++)keys[i]=true;
    assert(piano_light_frame(keys, PIANO_LIGHT_LOW_FIRST, false, frame));
    for(i=0;i<sizeof(frame);i++)assert(frame[i]<=12);
    {
        piano_key_calibration_t config = {.anchors = {175, 95, 0}, .width = 4};
        unsigned count = 0;
        assert(piano_key_mapping_set(&config));
        for (i = 0; i < 128; i++) keys[i] = i == 60;
        assert(piano_light_frame(keys, PIANO_LIGHT_HIGH_FIRST, false, frame));
        for (i = 0; i < 176; i++) count += frame[i * 3] != 0;
        assert(count == 4 && frame[95 * 3] == 12);
        config.anchors[1] = 175;
        assert(!piano_key_mapping_set(&config));
        assert(piano_light_frame(keys, PIANO_LIGHT_HIGH_FIRST, false, frame));
        assert(frame[95 * 3] == 12);
        piano_key_mapping_clear();
    }
    {
        // 未校准时的标称几何，逐键对黄金表（server/tests/led-mapping-spec.test.mjs
        // 是另一份独立实现，两边对得上才算数）。灯号从高音端 0 起。
        // Shared vectors are also read by the Node mapping specification.
        #define GEOMETRY_VECTOR(note, first, count) {note, first, count},
        static const struct { unsigned pitch; unsigned first; unsigned count; } golden[] = {
            GEOMETRY_VECTOR(108, 0, 3)
            GEOMETRY_VECTOR(107, 3, 4)
            GEOMETRY_VECTOR(96, 24, 3)
            GEOMETRY_VECTOR(61, 93, 4)
            GEOMETRY_VECTOR(60, 95, 3)
            GEOMETRY_VECTOR(33, 149, 3)
            GEOMETRY_VECTOR(22, 171, 3)
            GEOMETRY_VECTOR(21, 173, 3)
        };
        #undef GEOMETRY_VECTOR
        unsigned g, lit;
        for (g = 0; g < sizeof(golden) / sizeof(golden[0]); g++)
        {
            for (i = 0; i < 128; i++) keys[i] = i == golden[g].pitch;
            assert(piano_light_frame(keys, PIANO_LIGHT_HIGH_FIRST, false, frame));
            lit = 0;
            for (i = 0; i < 176; i++) lit += frame[i * 3] != 0;
            assert(lit == golden[g].count);
            assert(frame[golden[g].first * 3] != 0);
            assert(frame[(golden[g].first + golden[g].count - 1) * 3] != 0);
            assert(golden[g].first == 0 || frame[(golden[g].first - 1) * 3] == 0);
        }
    }
    {
        float low[88], high[88];
        bool held[88] = {false};
        int16_t forward[176], reverse[176], dense[176];
        unsigned key, led, count;
        piano_nominal_centres(false, low);
        piano_nominal_centres(true, high);
        for (key = 0; key < 88; key++)
        {
            held[key] = true;
            piano_key_mapping_owners(held, false, forward);
            piano_key_mapping_owners(held, true, reverse);
            count = 0;
            for (led = 0; led < 176; led++)
            {
                assert(forward[led] == reverse[175-led]);
                count += forward[led] >= 0;
            }
            assert(count == piano_nominal_width(low[key]));
            assert(count == 3 || count == 4);
            held[key] = false;
        }
        for (key = 0; key < 88; key++) held[key] = true;
        piano_key_mapping_owners(held, false, dense);
        for (key = 0; key < 88; key++)
        {
            count = 0;
            for (led = 0; led < 176; led++) count += dense[led] == (int16_t)key;
            assert(count > 0 && count <= piano_nominal_width(low[key]));
        }
        // Fixed conflict golden vectors; compare all 176 owners, including dark edges.
        for (key = 0; key < 88; key++) held[key] = key == 39 || key == 40;
        piano_key_mapping_owners(held, true, forward);
        piano_key_mapping_owners(held, false, reverse);
        for (led = 0; led < 176; led++)
        {
            int16_t expected = led == 96 ? 39 : (led == 94 || led == 95 ? 40 : -1);
            assert(forward[led] == expected);
            assert(reverse[175-led] == expected);
        }
        // Exhaust all pairs: occupied window midpoint equals the solo midpoint.
        for (key = 0; key < 88; key++)
        {
            unsigned other, direction, target, first, last, solo_first, solo_last;
            for (other = key + 1; other < 88; other++)
            {
                for (direction = 0; direction < 2; direction++)
                {
                    memset(held, 0, sizeof(held));
                    held[key] = held[other] = true;
                    piano_key_mapping_owners(held, direction != 0, dense);
                    for (target = 0; target < 2; target++)
                    {
                        unsigned current = target ? other : key;
                        memset(held, 0, sizeof(held));
                        held[current] = true;
                        piano_key_mapping_owners(held, direction != 0, forward);
                        first = solo_first = 176; last = solo_last = 0;
                        for (led = 0; led < 176; led++)
                        {
                            if (dense[led] == (int16_t)current)
                            {
                                if (first == 176) first = led;
                                last = led;
                                assert(forward[led] == (int16_t)current);
                            }
                            if (forward[led] == (int16_t)current)
                            {
                                if (solo_first == 176) solo_first = led;
                                solo_last = led;
                            }
                        }
                        assert(first < 176 && first + last == solo_first + solo_last);
                    }
                }
            }
        }
        // Exact half-distance ties choose lower MIDI; legacy widths stay untouched.
        low[0] = 80; low[1] = 82;
        for (key = 0; key < 88; key++) held[key] = key < 2;
        piano_key_owners(low, 4, held, forward);
        assert(forward[81] == 0);
        held[1] = false;
        piano_key_owners(low, 4, held, reverse);
        count = 0;
        for (led = 0; led < 176; led++) count += reverse[led] == 0;
        assert(count == 4);
    }
    puts("88-key dynamic geometry, shared vectors, direction, competition and legacy calibration passed");
    return 0;
}
