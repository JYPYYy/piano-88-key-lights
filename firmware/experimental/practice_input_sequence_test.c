#include "practice_input_sequence.h"
#include <assert.h>

// Source-only assertions: not registered in a build and not executed yet.
int main(void)
{
    practice_input_sequence_t input;
    practice_input_event_t event = {{MIDI_EVENT_NOTE_ON, 2, 3, 60, 90}, 1, 1, 100};
    unsigned int i;

    practice_input_sequence_init(&input);
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_CLOSED);
    assert(practice_input_sequence_begin(&input, 1));
    assert(!practice_input_sequence_begin(&input, 2));
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_ACCEPTED);
    assert(event.message.cable == 2 && event.message.channel == 3);
    assert(input.sequence == 1 && input.device_time_us == 100);

    event.device_time_us = UINT64_MAX;
    event.message.value = 255;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_STALE);
    event.input_epoch = 0;
    event.sequence = UINT64_MAX;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_STALE);
    assert(input.sequence == 1 && input.device_time_us == 100 && input.accepting);

    event = (practice_input_event_t){{MIDI_EVENT_NOTE_OFF, 2, 3, 60, 0}, 1, 3, 200};
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_INTERRUPTED);
    assert(input.fault == PRACTICE_SEQUENCE_GAP && !input.accepting);
    event.sequence = 2;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_CLOSED);
    assert(input.sequence == 1 && input.device_time_us == 100);
    assert(!practice_input_sequence_begin(&input, 1));
    assert(practice_input_sequence_begin(&input, 2));
    assert(input.sequence == 0 && input.fault == PRACTICE_SEQUENCE_OK);
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_STALE);
    event.input_epoch = 2;
    event.sequence = 1;
    event.device_time_us = 0;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_ACCEPTED);
    event.sequence = 2;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_ACCEPTED);
    event.sequence = 3;
    event.device_time_us = 100;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_ACCEPTED);
    event.sequence = 4;
    event.device_time_us = 99;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_INTERRUPTED);
    assert(input.fault == PRACTICE_SEQUENCE_TIME_REGRESSION);
    assert(input.sequence == 3 && input.device_time_us == 100);
    assert(practice_input_sequence_begin(&input, 3));
    event.input_epoch = 4;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_INTERRUPTED);
    assert(input.fault == PRACTICE_SEQUENCE_FUTURE_EPOCH && input.epoch == 3);

    for (i = 0; i < 5; i++)
    {
        assert(practice_input_sequence_begin(&input, 4 + i));
        event = (practice_input_event_t){{MIDI_EVENT_NOTE_ON, 0, 0, 60, 90}, 4 + i, 1, 0};
        if (i == 0) event.message.cable = 16;
        if (i == 1) event.message.channel = 16;
        if (i == 2) event.message.note = 128;
        if (i == 3) event.message.value = 128;
        if (i == 4) event.message.type = (midi_event_type_t)99;
        assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_INTERRUPTED);
        assert(input.fault == PRACTICE_SEQUENCE_INVALID_EVENT && input.sequence == 0);
    }

    assert(practice_input_sequence_begin(&input, UINT64_MAX));
    event = (practice_input_event_t){{MIDI_EVENT_SUSTAIN, 15, 15, 0, 127}, UINT64_MAX, 1, 0};
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_ACCEPTED);
    // Seed the boundary explicitly instead of iterating through 2^64 events.
    input.sequence = UINT64_MAX - 1;
    event.sequence = UINT64_MAX;
    event.device_time_us = UINT64_MAX;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_ACCEPTED);
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_STALE);
    event.sequence = 0;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_INTERRUPTED);
    assert(input.fault == PRACTICE_SEQUENCE_GAP && input.sequence == UINT64_MAX);
    assert(!practice_input_sequence_begin(&input, 0));
    assert(!practice_input_sequence_begin(&input, UINT64_MAX));
    practice_input_sequence_close(&input);
    assert(input.fault == PRACTICE_SEQUENCE_GAP);

    practice_input_sequence_init(&input);
    assert(practice_input_sequence_begin(&input, 10));
    event = (practice_input_event_t){{MIDI_EVENT_NOTE_ON, 2, 3, 60, 90}, 10, 1, 100};
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_ACCEPTED);
    practice_input_sequence_close(&input);
    assert(!input.accepting && input.epoch_initialized && input.epoch == 10);
    assert(input.sequence == 1 && input.device_time_us == 100);
    assert(input.fault == PRACTICE_SEQUENCE_OK);
    event.sequence = 2;
    event.device_time_us = 200;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_CLOSED);
    assert(!practice_input_sequence_begin(&input, 10));
    assert(!input.accepting && input.epoch == 10);
    assert(input.sequence == 1 && input.device_time_us == 100);
    assert(input.fault == PRACTICE_SEQUENCE_OK);
    assert(practice_input_sequence_begin(&input, 11));
    assert(input.accepting && input.epoch == 11);
    assert(input.sequence == 0 && input.device_time_us == 0);
    assert(input.fault == PRACTICE_SEQUENCE_OK);
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_STALE);
    assert(input.sequence == 0 && input.device_time_us == 0);
    event.input_epoch = 11;
    event.sequence = 1;
    event.device_time_us = 50;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_ACCEPTED);
    assert(input.accepting && input.sequence == 1 && input.device_time_us == 50);
    assert(input.fault == PRACTICE_SEQUENCE_OK);

    // 中途加入的消费者接上 owner 当前位置，接上后只能按 owner 序号继续。
    practice_input_sequence_init(&input);
    assert(!practice_input_sequence_adopt(&input, 40, 900));
    assert(practice_input_sequence_begin(&input, 5));
    assert(practice_input_sequence_adopt(&input, 40, 900));
    assert(input.sequence == 40 && input.device_time_us == 900);
    assert(!practice_input_sequence_adopt(&input, 60, 950));
    assert(!practice_input_sequence_adopt(NULL, 1, 1));
    event.input_epoch = 5;
    event.sequence = 42;
    event.device_time_us = 901;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_INTERRUPTED);
    assert(input.fault == PRACTICE_SEQUENCE_GAP);
    practice_input_sequence_init(&input);
    assert(practice_input_sequence_begin(&input, 5));
    assert(practice_input_sequence_adopt(&input, 40, 900));
    event.sequence = 41;
    assert(practice_input_sequence_check(&input, &event) == PRACTICE_SEQUENCE_ACCEPTED);
    assert(input.sequence == 41 && input.device_time_us == 901);

    practice_input_sequence_init(&input);
    assert(practice_input_sequence_begin(&input, 0));
    assert(practice_input_sequence_check(&input, NULL) == PRACTICE_SEQUENCE_INTERRUPTED);
    assert(input.fault == PRACTICE_SEQUENCE_INVALID_EVENT);
    assert(practice_input_sequence_check(&input, NULL) == PRACTICE_SEQUENCE_CLOSED);
    assert(practice_input_sequence_check(NULL, &event) == PRACTICE_SEQUENCE_CLOSED);
    assert(!practice_input_sequence_begin(NULL, 0));
    practice_input_sequence_init(NULL);
    practice_input_sequence_close(NULL);
    return 0;
}
