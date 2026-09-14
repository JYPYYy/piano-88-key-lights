#include "piano_light_frame.h"
#include "piano_key_mapping.h"
#include <assert.h>
#include <stdio.h>
int main(void)
{
    bool keys[128] = {0};
    uint8_t frame[PIANO_LIGHT_FRAME_BYTES];
    unsigned i;
    keys[21] = true;
    assert(!piano_light_frame(keys, PIANO_LIGHT_UNCONFIRMED, false, frame));
    for(i=0;i<sizeof(frame);i++) assert(frame[i]==0);
    // 未校准的默认已从"每键两灯"改成标称几何：一个白键宽 3.385 颗灯，点 3 颗。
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
        static const struct { unsigned pitch; unsigned first; } golden[] = {
            {108, 0}, {96, 24}, {60, 95}, {33, 149}, {21, 173},
        };
        unsigned g, lit;
        for (g = 0; g < sizeof(golden) / sizeof(golden[0]); g++)
        {
            for (i = 0; i < 128; i++) keys[i] = i == golden[g].pitch;
            assert(piano_light_frame(keys, PIANO_LIGHT_HIGH_FIRST, false, frame));
            lit = 0;
            for (i = 0; i < 176; i++) lit += frame[i * 3] != 0;
            assert(lit == 3);
            assert(frame[golden[g].first * 3] != 0);
            assert(frame[(golden[g].first + 2) * 3] != 0);
            assert(golden[g].first == 0 || frame[(golden[g].first - 1) * 3] == 0);
        }
    }
    puts("176 LED legacy and calibrated mapping, rejection preservation and brightness cap passed");
    return 0;
}
