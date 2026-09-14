#include "practice_controller.h"
#include <assert.h>
#include <stdio.h>

int main(void)
{
    practice_controller_t controller = {0};
    practice_target_group_t group = {1000000, 1, {60}};
    practice_input_event_t event = {{MIDI_EVENT_NOTE_ON,0,0,60,90},1,1,101};
    assert(practice_session_init(&controller.session,0,0));
    assert(practice_session_load(&controller.session,1,&group,1));
    assert(practice_session_begin_input_epoch(&controller.session,1));
    assert(!practice_controller_start(&controller,1,2,1,0,100,1000));
    assert(!practice_controller_start(&controller,1,1,1,0,100,1000));
    assert(practice_controller_start(&controller,2,1,1,0,100,1000));
    assert(!controller.session.status.release_baseline_valid);
    assert(practice_controller_input(&controller,&event));
    assert(controller.session.status.state==PRACTICE_FINISHED);
    assert(controller.session.status.clear_practice_outputs);
    assert(!practice_controller_start(&controller,3,1,1,1,102,1000));
    assert(practice_session_load(&controller.session,2,&group,1));
    assert(practice_session_begin_input_epoch(&controller.session,2));
    event.input_epoch=2;event.sequence=1;event.device_time_us=103;
    assert(practice_controller_input(&controller,&event));
    assert(!practice_controller_start(&controller,4,2,2,1,104,1000));
    event.message.value=0;event.sequence=2;event.device_time_us=105;
    assert(practice_controller_input(&controller,&event));
    assert(practice_controller_start(&controller,5,2,2,2,106,1000));
    practice_controller_pause(&controller);
    assert(controller.session.status.state==PRACTICE_PAUSED);
    assert(controller.session.input.accepting);
    assert(!controller.session.status.release_manually_confirmed);
    event.message.value=90;event.sequence=3;event.device_time_us=107;
    assert(practice_controller_input(&controller,&event));
    assert(!practice_controller_start(&controller,6,2,2,3,108,1000));
    event.message.value=0;event.sequence=4;event.device_time_us=109;
    assert(practice_controller_input(&controller,&event));
    assert(practice_controller_start(&controller,7,2,2,4,110,1000));
    event.sequence=6;event.device_time_us=111;
    assert(!practice_controller_input(&controller,&event));
    practice_controller_pause(&controller);
    assert(!controller.session.input.accepting);
    assert(!practice_controller_start(&controller,8,2,2,4,112,1000));
    puts("Controller manual-start binding, replay, held-key rejection and pause passed");
    return 0;
}
