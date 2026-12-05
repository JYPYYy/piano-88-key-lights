#include "midi_packet.h"
#include <assert.h>

int main(void)
{
    midi_packet_event_t event = {0};
    const uint8_t on[] = {0x29, 0x93, 60, 90};
    const uint8_t zero[] = {0x09, 0x90, 60, 0};
    const uint8_t off[] = {0x08, 0x80, 60, 45};
    const uint8_t pedal[] = {0x0b, 0xb0, 64, 127};
    const uint8_t other_cc[] = {0x0b, 0xb0, 7, 100};
    const uint8_t mismatch[] = {0x09, 0x80, 60, 90};
    const uint8_t bad_data[] = {0x09, 0x90, 128, 90};
    const uint8_t realtime[] = {0x0f, 0xf8, 0, 0};

    assert(midi_packet_decode(on, 4, &event) == MIDI_PACKET_EVENT);
    assert(event.type == MIDI_EVENT_NOTE_ON && event.note == 60 && event.value == 90);
    assert(event.cable == 2 && event.channel == 3);
    assert(midi_packet_decode(zero, 4, &event) == MIDI_PACKET_EVENT);
    assert(event.type == MIDI_EVENT_NOTE_OFF && event.value == 0);
    assert(midi_packet_decode(off, 4, &event) == MIDI_PACKET_EVENT);
    assert(event.type == MIDI_EVENT_NOTE_OFF && event.value == 45);
    assert(midi_packet_decode(pedal, 4, &event) == MIDI_PACKET_EVENT);
    assert(event.type == MIDI_EVENT_SUSTAIN && event.value == 127);
    assert(midi_packet_decode(other_cc, 4, &event) == MIDI_PACKET_IGNORED);
    assert(midi_packet_decode(realtime, 4, &event) == MIDI_PACKET_IGNORED);
    assert(midi_packet_decode(mismatch, 4, &event) == MIDI_PACKET_INVALID);
    assert(midi_packet_decode(bad_data, 4, &event) == MIDI_PACKET_INVALID);
    assert(midi_packet_decode(on, 3, &event) == MIDI_PACKET_INVALID);
    assert(midi_packet_decode(NULL, 4, &event) == MIDI_PACKET_INVALID);
    assert(midi_packet_decode(on, 4, NULL) == MIDI_PACKET_INVALID);
    assert(event.type == MIDI_EVENT_SUSTAIN && event.value == 127);
    {
        const uint8_t low[] = {0x09, 0x90, 0, 1};
        const uint8_t high[] = {0xf9, 0x9f, 127, 127};
        const uint8_t release[] = {0xfb, 0xbf, 64, 0};
        const uint8_t invalid_velocity[] = {0x09, 0x90, 60, 128};
        const uint8_t oversized[] = {0x09, 0x90, 60, 90, 0};

        assert(midi_packet_decode(low, sizeof(low), &event) == MIDI_PACKET_EVENT);
        assert(event.type == MIDI_EVENT_NOTE_ON && event.note == 0 && event.value == 1);
        assert(event.cable == 0 && event.channel == 0);
        assert(midi_packet_decode(high, sizeof(high), &event) == MIDI_PACKET_EVENT);
        assert(event.type == MIDI_EVENT_NOTE_ON && event.note == 127 && event.value == 127);
        assert(event.cable == 15 && event.channel == 15);
        assert(midi_packet_decode(release, sizeof(release), &event) == MIDI_PACKET_EVENT);
        assert(event.type == MIDI_EVENT_SUSTAIN && event.value == 0);
        assert(event.cable == 15 && event.channel == 15);
        assert(midi_packet_decode(on, 0, &event) == MIDI_PACKET_INVALID);
        assert(midi_packet_decode(on, 1, &event) == MIDI_PACKET_INVALID);
        assert(midi_packet_decode(on, 2, &event) == MIDI_PACKET_INVALID);
        assert(midi_packet_decode(oversized, sizeof(oversized), &event) == MIDI_PACKET_INVALID);
        assert(midi_packet_decode(invalid_velocity, sizeof(invalid_velocity), &event) == MIDI_PACKET_INVALID);
        assert(event.type == MIDI_EVENT_SUSTAIN && event.value == 0);
        assert(event.cable == 15 && event.channel == 15 && event.note == 0);
    }
    {
        const uint8_t middle[] = {0x0b, 0xb0, 66, 127};
        const uint8_t left[] = {0x0b, 0xb0, 67, 0};
        assert(midi_packet_decode(middle, 4, &event) == MIDI_PACKET_EVENT);
        assert(event.type == MIDI_EVENT_SOSTENUTO && event.value == 127);
        assert(midi_packet_decode(left, 4, &event) == MIDI_PACKET_EVENT);
        assert(event.type == MIDI_EVENT_SOFT && event.value == 0);
    }
    return 0;
}
