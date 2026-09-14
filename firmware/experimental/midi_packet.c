#include "midi_packet.h"

midi_packet_result_t midi_packet_decode(const uint8_t *packet, size_t size,
                                       midi_packet_event_t *event)
{
    uint8_t cin;
    uint8_t status;
    midi_packet_event_t decoded = {0};

    if (packet == NULL || event == NULL || size != 4)
    {
        return MIDI_PACKET_INVALID;
    }
    cin = packet[0] & 0x0f;
    status = packet[1] >> 4;
    if (cin != 0x08 && cin != 0x09 && cin != 0x0b)
    {
        return MIDI_PACKET_IGNORED;
    }
    if (status != cin || packet[2] > 127 || packet[3] > 127)
    {
        return MIDI_PACKET_INVALID;
    }
    if (cin == 0x0b && packet[2] != 64 && packet[2] != 66 && packet[2] != 67)
    {
        return MIDI_PACKET_IGNORED;
    }
    decoded.cable = packet[0] >> 4;
    decoded.channel = packet[1] & 0x0f;
    decoded.value = packet[3];
    if (cin == 0x0b)
    {
        decoded.type = packet[2] == 64 ? MIDI_EVENT_SUSTAIN :
                       packet[2] == 66 ? MIDI_EVENT_SOSTENUTO : MIDI_EVENT_SOFT;
    }
    else
    {
        decoded.note = packet[2];
        decoded.type = (cin == 0x08 || packet[3] == 0)
                       ? MIDI_EVENT_NOTE_OFF : MIDI_EVENT_NOTE_ON;
    }
    *event = decoded;
    return MIDI_PACKET_EVENT;
}
