#ifndef PIANO_PRACTICE_CONTROLLER_H
#define PIANO_PRACTICE_CONTROLLER_H
#include "practice_session_storage.h"

typedef struct
{
    practice_session_t session;
    uint64_t last_request;
} practice_controller_t;

// Single owner only. Request IDs strictly increase; transport authenticates the owner.
// Start confirms the user released all keys/pedal; it does not claim hardware evidence.
bool practice_controller_start(practice_controller_t *controller, uint64_t request,
                               uint64_t load_id, uint64_t input_epoch,
                               uint64_t sequence, uint64_t now_us, uint64_t expires_us);
void practice_controller_pause(practice_controller_t *controller);
// All normalized USB events, including ignored channels, must reach this function.
bool practice_controller_input(practice_controller_t *controller, const practice_input_event_t *event);
#endif
