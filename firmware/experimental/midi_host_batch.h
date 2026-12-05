#ifndef PIANO_MIDI_HOST_BATCH_H
#define PIANO_MIDI_HOST_BATCH_H
#include <stdbool.h>
#include "midi_packet.h"

// Decode a full-speed transfer atomically. Invalid/truncated input or insufficient
// output capacity emits no events; the input owner must pause on false.
bool midi_host_decode_batch(const uint8_t *data, size_t length,
                            midi_packet_event_t *events, size_t capacity, size_t *count);
#endif
