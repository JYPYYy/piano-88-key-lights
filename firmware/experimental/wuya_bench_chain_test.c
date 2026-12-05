#include "practice_controller.h"
#include "wuya_bench_targets.h"
#include "piano_light_frame.h"
#include "piano_key_mapping.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(void)
{
    practice_controller_t controller = {0};
    practice_status_snapshot_t snapshot;
    practice_input_event_t event;
    bool keys[128];
    bool held[88];
    int16_t owners[PIANO_GEOMETRY_LEDS];
    uint8_t frame[PIANO_LIGHT_FRAME_BYTES];
    uint64_t sequence = 0;
    unsigned group, key, led;
    piano_key_mapping_clear();
    assert(practice_session_init(&controller.session, 0, 0));
    assert(practice_session_load(&controller.session, 1, wuya_bench_targets, WUYA_BENCH_GROUP_COUNT));
    assert(practice_session_begin_input_epoch(&controller.session, 1));
    assert(practice_controller_start(&controller, 1, 1, 1, 0, 0, 120000000));
    for (group = 0; group < WUYA_BENCH_GROUP_COUNT; group++)
    {
        assert(practice_session_get_status(&controller.session, &snapshot));
        assert(snapshot.group_index == group && snapshot.state == PRACTICE_WAITING);
        memset(keys, 0, sizeof(keys));
        for (key = 0; key < snapshot.target_count; key++) keys[snapshot.target_pitches[key]] = true;
        for (key = 0; key < 88; key++) held[key] = keys[key + 21];
        assert(piano_light_frame(keys, PIANO_LIGHT_HIGH_FIRST, false, frame));
        piano_key_mapping_owners(held, true, owners);
        for (led = 0; led < PIANO_GEOMETRY_LEDS; led++)
        {
            bool lit = frame[led * 3] != 0 || frame[led * 3 + 1] != 0 || frame[led * 3 + 2] != 0;
            assert(lit == (owners[led] >= 0));
        }
        for (key = 0; key < wuya_bench_targets[group].count; key++)
        {
            event = (practice_input_event_t){{MIDI_EVENT_NOTE_ON,0,0,wuya_bench_targets[group].pitches[key],90},1,sequence + 1,(sequence + 1) * 1000};
            sequence++;
            assert(practice_controller_input(&controller, &event));
        }
        assert(controller.session.group_index == group + 1);
        if (group + 1 < WUYA_BENCH_GROUP_COUNT)
        {
            for (key = 0; key < wuya_bench_targets[group].count; key++)
            {
                event = (practice_input_event_t){{MIDI_EVENT_NOTE_OFF,0,0,wuya_bench_targets[group].pitches[key],0},1,sequence + 1,(sequence + 1) * 1000};
                sequence++;
            assert(practice_controller_input(&controller, &event));
            }
        }
    }
    assert(practice_session_get_status(&controller.session, &snapshot));
    assert(snapshot.state == PRACTICE_FINISHED && snapshot.target_count == 0 && snapshot.clear_practice_outputs);
    puts("Wuya 35 groups -> manual-start controller -> 176 high-first target LEDs passed; synthetic input");
    return 0;
}
