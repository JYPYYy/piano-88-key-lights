#include "midi_host_descriptor.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>

int main(void)
{
    const uint8_t valid[] = {
        9,2,32,0,1,1,0,0x80,50,
        9,4,2,0,1,1,3,0,0,
        7,0x24,1,0,1,7,0,
        7,5,0x81,2,64,0,0
    };
    uint8_t data[sizeof(valid)];
    midi_host_endpoint_t out = {99,99,99,99};
    size_t i;
    assert(midi_host_find_input(valid,sizeof(valid),&out));
    assert(out.interface_number == 2 && out.endpoint_address == 0x81 && out.max_packet_size == 64);
    for (i = 0; i < sizeof(valid); i++)
    {
        assert(!midi_host_find_input(valid,i,&out));
    }
    memcpy(data,valid,sizeof(data)); data[9] = 0;
    assert(!midi_host_find_input(data,sizeof(data),&out));
    memcpy(data,valid,sizeof(data)); data[16] = 2;
    assert(!midi_host_find_input(data,sizeof(data),&out));
    memcpy(data,valid,sizeof(data)); data[22] = 2;
    assert(!midi_host_find_input(data,sizeof(data),&out));
    memcpy(data,valid,sizeof(data)); data[27] = 0x01;
    assert(!midi_host_find_input(data,sizeof(data),&out));
    memcpy(data,valid,sizeof(data)); data[28] = 3;
    assert(!midi_host_find_input(data,sizeof(data),&out));
    memcpy(data,valid,sizeof(data)); data[29] = 65;
    assert(!midi_host_find_input(data,sizeof(data),&out));
    assert(!midi_host_find_input(NULL,0,&out));
    assert(!midi_host_find_input(valid,sizeof(valid),NULL));
    puts("MIDI Host descriptor bounds and selection passed");
    return 0;
}
