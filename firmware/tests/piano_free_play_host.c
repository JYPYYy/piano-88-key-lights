#include <assert.h>
#include <stdio.h>
#include "piano_key_geometry.h"
#include "piano_live_events.h"
int main(void)
{
    piano_key_calibration_t config = {.anchors = {175, 95, 0}, .width = 4};
    float centres[88];
    bool held[88] = {false};
    int16_t owners[176];
    piano_live_events_t live = {0};
    unsigned i, count = 0;
    assert(piano_key_centres(&config, centres));
    assert(centres[0] == 175 && centres[39] == 95 && centres[87] == 0);
    assert(piano_key_position(39) == 23.5f && piano_key_position(40) == 24.0f);
    config.anchors[1] = 175;
    assert(!piano_key_centres(&config, centres));
    config.anchors[1] = NAN;
    assert(!piano_key_centres(&config, centres));
    config.anchors[1] = 95;
    config.offsets[39] = 100;
    assert(!piano_key_centres(&config, centres));
    config.offsets[39] = 0;
    assert(piano_key_centres(&config, centres));
    centres[39] = 80; centres[40] = 82;
    held[39] = true;
    piano_key_owners(centres, 4, held, owners);
    for (i = 0; i < 176; i++) count += owners[i] == 39;
    assert(count == 4);
    held[40] = true;
    piano_key_owners(centres, 4, held, owners);
    assert(owners[80] == 39 && owners[81] == 39 && owners[82] == 40);
    piano_live_reset(&live, true);
    live.held[39] = true;
    piano_live_note(&live, 60, 0, 50000);
    assert(live.count == 1 && !live.held[39]);
    piano_live_reset(&live, true);
    piano_live_note(&live, 60, 80, 100000);
    piano_live_note(&live, 60, 80, 110000);
    piano_live_note(&live, 60, 0, 220000);
    assert(live.count == 2 && !live.held[39]);
    assert(live.events[1].time_us - live.events[0].time_us == 120000);
    for (i = 0; i < 130; i++) piano_live_note(&live, 60, i % 2 ? 0 : 80, 300000 + i);
    assert(live.overflow && live.count == 128);
    piano_live_reset(&live, false);
    assert(live.epoch == 3 && live.count == 0 && !live.held[39]);
    piano_live_note(&live, 60, 80, 999999);
    assert(live.count == 0);
    puts("geometry and bounded short-note event ring: PASS");
    return 0;
}
