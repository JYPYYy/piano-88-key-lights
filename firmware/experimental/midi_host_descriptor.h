#ifndef PIANO_MIDI_HOST_DESCRIPTOR_H
#define PIANO_MIDI_HOST_DESCRIPTOR_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct
{
    uint8_t interface_number;
    uint8_t alternate_setting;
    uint8_t endpoint_address;
    uint16_t max_packet_size;
} midi_host_endpoint_t;

// Full-speed MIDI 1.0, alternate zero, exactly one Bulk IN candidate.
// Does not enumerate, claim an interface, change VBUS, or prove piano compatibility.
bool midi_host_find_input(const uint8_t *config, size_t length, midi_host_endpoint_t *out);

#endif
