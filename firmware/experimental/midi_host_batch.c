#include "midi_host_batch.h"
#include <string.h>

bool midi_host_decode_batch(const uint8_t *data, size_t length,
                            midi_packet_event_t *events, size_t capacity, size_t *count)
{
    midi_packet_event_t pending[16];
    midi_packet_event_t event;
    midi_packet_result_t result;
    size_t offset;
    size_t used = 0;
    if (count == NULL)
    {
        return false;
    }
    *count = 0;
    if (data == NULL || events == NULL || length > 64 || length % 4 != 0)
    {
        return false;
    }
    for (offset = 0; offset < length; offset += 4)
    {
        result = midi_packet_decode(data + offset, 4, &event);
        if (result == MIDI_PACKET_INVALID)
        {
            return false;
        }
        if (result == MIDI_PACKET_EVENT)
        {
            if (used >= capacity)
            {
                return false;
            }
            pending[used++] = event;
        }
    }
    memcpy(events, pending, used * sizeof(*events));
    *count = used;
    return true;
}
