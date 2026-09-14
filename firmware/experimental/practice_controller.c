#include "practice_controller.h"
#include <string.h>

bool practice_controller_start(practice_controller_t *controller, uint64_t request,
                               uint64_t load_id, uint64_t input_epoch,
                               uint64_t sequence, uint64_t now_us, uint64_t expires_us)
{
    practice_session_t *session;
    if (controller == NULL || request <= controller->last_request) return false;
    controller->last_request = request;
    session = &controller->session;
    practice_session_tick(session, now_us);
    if (session->status.state != PRACTICE_PAUSED || load_id != session->load_id ||
        input_epoch != session->input.epoch || sequence != session->input.sequence ||
        !session->input.accepting || session->pedal)
        return false;
    if (!practice_session_grant_control(session, load_id, request, now_us, expires_us))
        return false;
    if (!practice_session_confirm_manual_release(session, load_id, request,
            session->status.state_sequence, input_epoch, sequence))
        return false;
    return practice_session_resume(session, input_epoch, sequence);
}

void practice_controller_pause(practice_controller_t *controller)
{
    practice_session_t *session;
    practice_input_sequence_t input;
    bool held[128];
    bool pedal;
    if (controller == NULL) return;
    session = &controller->session;
    if (!session->input.accepting || !session->status.input_connected || session->exhausted)
    {
        practice_session_pause(session, PRACTICE_PAUSE_USER);
        return;
    }
    // User pause stops targets, not the still-contiguous physical input stream.
    input = session->input;
    memcpy(held, session->held, sizeof(held));
    pedal = session->pedal;
    practice_session_pause(session, PRACTICE_PAUSE_USER);
    if (!session->exhausted)
    {
        session->input = input;
        memcpy(session->held, held, sizeof(held));
        session->pedal = pedal;
    }
}

bool practice_controller_input(practice_controller_t *controller, const practice_input_event_t *event)
{
    if (controller == NULL) return false;
    return practice_session_input(&controller->session, event) != PRACTICE_INPUT_INTERRUPTED;
}
