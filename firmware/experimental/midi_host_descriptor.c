#include "midi_host_descriptor.h"

bool midi_host_find_input(const uint8_t *config, size_t length, midi_host_endpoint_t *out)
{
    size_t offset;
    size_t total;
    uint8_t size;
    uint8_t type;
    uint8_t interface_number = 0;
    bool midi = false;
    bool midi_header = false;
    unsigned candidates = 0;
    midi_host_endpoint_t found = {0};
    uint16_t packet;

    if (config == NULL || out == NULL || length < 9 || config[0] != 9 || config[1] != 2)
    {
        return false;
    }
    total = config[2] | ((size_t)config[3] << 8);
    if (total != length || total < 9)
    {
        return false;
    }
    for (offset = 9; offset < total; offset += size)
    {
        if (total - offset < 2)
        {
            return false;
        }
        size = config[offset];
        type = config[offset + 1];
        if (size < 2 || size > total - offset)
        {
            return false;
        }
        if (type == 4)
        {
            if (size < 9)
            {
                return false;
            }
            interface_number = config[offset + 2];
            midi = config[offset + 3] == 0 && config[offset + 5] == 1 &&
                config[offset + 6] == 3 && config[offset + 7] == 0;
            midi_header = false;
        }
        else if (midi && type == 0x24 && size >= 3 && config[offset + 2] == 1)
        {
            if (size < 7 || config[offset + 3] != 0 || config[offset + 4] != 1)
            {
                return false;
            }
            midi_header = true;
        }
        else if (midi && type == 5)
        {
            if (size < 7 || !midi_header)
            {
                return false;
            }
            if ((config[offset + 2] & 0x80) == 0)
            {
                continue;
            }
            packet = config[offset + 4] | ((uint16_t)config[offset + 5] << 8);
            if ((config[offset + 2] & 0x70) != 0 || (config[offset + 2] & 15) == 0 ||
                config[offset + 3] != 2 || packet == 0 || packet > 64 || packet % 4 != 0)
            {
                return false;
            }
            found = (midi_host_endpoint_t){interface_number, 0, config[offset + 2], packet};
            candidates++;
        }
    }
    if (candidates != 1)
    {
        return false;
    }
    *out = found;
    return true;
}
