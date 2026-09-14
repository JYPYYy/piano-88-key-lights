#include "midi_host_batch.h"
#include <assert.h>
#include <stdio.h>
int main(void)
{
    uint8_t data[] = {0x09,0x90,60,90, 0x0b,0xb0,64,127, 0x08,0x80,60,0};
    midi_packet_event_t events[3] = {{MIDI_EVENT_NOTE_ON,0,0,99,1}};
    size_t count = 99;
    assert(midi_host_decode_batch(data,sizeof(data),events,3,&count));
    assert(count == 3 && events[0].note == 60 && events[1].type == MIDI_EVENT_SUSTAIN && events[2].type == MIDI_EVENT_NOTE_OFF);
    events[0].note = 99;
    assert(!midi_host_decode_batch(data,sizeof(data),events,2,&count));
    assert(count == 0 && events[0].note == 99);
    assert(!midi_host_decode_batch(data,sizeof(data)-1,events,3,&count));
    data[9] = 0x90;
    assert(!midi_host_decode_batch(data,sizeof(data),events,3,&count));
    assert(count == 0 && events[0].note == 99);
    puts("MIDI Host batch atomic rejection passed");
    return 0;
}
