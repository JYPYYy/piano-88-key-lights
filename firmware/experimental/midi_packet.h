#ifndef PIANO_MIDI_PACKET_H
#define PIANO_MIDI_PACKET_H

#include <stddef.h>
#include <stdint.h>

typedef enum
{
    MIDI_PACKET_INVALID = -1,
    MIDI_PACKET_IGNORED = 0,
    MIDI_PACKET_EVENT = 1
} midi_packet_result_t;

typedef enum
{
    MIDI_EVENT_NOTE_ON,
    MIDI_EVENT_NOTE_OFF,
    MIDI_EVENT_SUSTAIN,
    MIDI_EVENT_SOSTENUTO,
    MIDI_EVENT_SOFT
} midi_event_type_t;

typedef struct
{
    midi_event_type_t type;
    uint8_t cable;
    uint8_t channel;
    uint8_t note;
    uint8_t value;
} midi_packet_event_t;

// One complete USB-MIDI 1.0 event packet, not a raw MIDI byte stream.
// Caller owns timestamp, epoch, sequence and disconnect handling.
midi_packet_result_t midi_packet_decode(const uint8_t *packet, size_t size,
                                       midi_packet_event_t *event);

#endif
