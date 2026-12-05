#include "practice_session_storage.h"
#include <assert.h>

// Source-only assertions, not compiled or executed.
int main(void)
{
    practice_session_t session;
    practice_status_snapshot_t status;
    practice_input_event_t event = {{MIDI_EVENT_NOTE_ON, 2, 3, 60, 90}, 1, 1, 100};
    uint64_t version;
    size_t i;
    const practice_pause_reason_t interruptions[] = {
        PRACTICE_PAUSE_DISCONNECTED, PRACTICE_PAUSE_INPUT_GAP,
        PRACTICE_PAUSE_INPUT_OVERFLOW, PRACTICE_PAUSE_INVALID_INPUT,
        PRACTICE_PAUSE_LEASE_EXPIRED
    };

    assert(practice_session_init(&session, 2, 3));
    assert(practice_session_begin_input_epoch(&session, 1));
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_APPLIED);
    assert(session.held[60]);
    event.sequence = 2;
    event.message.channel = 4;
    event.message.type = MIDI_EVENT_NOTE_OFF;
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_APPLIED);
    assert(session.held[60]);
    event.sequence = 3;
    event.message.channel = 3;
    event.message.type = MIDI_EVENT_SUSTAIN;
    event.message.value = 127;
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_APPLIED);
    assert(session.pedal);
    version = session.status.state_sequence;
    event.sequence = 5;
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_INTERRUPTED);
    assert(!session.held[60] && !session.pedal && !session.input.accepting);
    assert(session.status.pause_reason == PRACTICE_PAUSE_INPUT_GAP);
    assert(session.status.state_sequence == version + 1);
    assert(practice_session_get_status(&session, &status));
    assert(status.input_connected && status.clear_practice_outputs);
    assert(!status.release_baseline_valid && status.consumed_input_sequence == 3);
    version = status.state_sequence;
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_STALE);
    assert(practice_session_get_status(&session, &status));
    assert(status.state_sequence == version && status.clear_practice_outputs);
    assert(practice_session_begin_input_epoch(&session, 2));
    assert(session.status.clear_practice_outputs && !session.status.release_baseline_valid);
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_STALE);
    event.input_epoch = 3;
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_INTERRUPTED);
    assert(session.status.pause_reason == PRACTICE_PAUSE_INVALID_INPUT);
    practice_session_pause(&session, PRACTICE_PAUSE_DISCONNECTED);
    assert(!session.status.input_connected);
    version = session.status.state_sequence;
    practice_session_pause(&session, PRACTICE_PAUSE_DISCONNECTED);
    assert(session.status.state_sequence == version);
    for (i = 0; i < sizeof(interruptions) / sizeof(interruptions[0]); i++)
    {
        assert(practice_session_init(&session, 2, 3));
        assert(practice_session_begin_input_epoch(&session, 1));
        practice_session_pause(&session, interruptions[i]);
        version = session.status.state_sequence;
        practice_session_pause(&session, PRACTICE_PAUSE_USER);
        assert(session.status.pause_reason == interruptions[i]);
        assert(session.status.state_sequence == version);
        assert(session.status.input_connected == (interruptions[i] != PRACTICE_PAUSE_DISCONNECTED));
        assert(session.status.clear_practice_outputs && !session.status.release_baseline_valid);
        assert(!session.input.accepting && !session.pedal);

        assert(practice_session_begin_input_epoch(&session, 2));
        event = (practice_input_event_t){{MIDI_EVENT_NOTE_ON, 2, 3, 60, 90}, 2, 1, 100};
        assert(practice_session_input(&session, &event) == PRACTICE_INPUT_APPLIED);
        assert(session.held[60]);
        version = session.status.state_sequence;
        practice_session_pause(&session, PRACTICE_PAUSE_USER);
        assert(session.status.pause_reason == interruptions[i]);
        assert(!session.held[60] && !session.input.accepting);
        assert(session.status.input_connected);
        assert(session.status.state_sequence == version + 1);
    }
    assert(practice_session_init(&session, 2, 3));
    practice_session_pause(&session, PRACTICE_PAUSE_USER);
    assert(session.status.pause_reason == PRACTICE_PAUSE_USER);
    assert(practice_session_begin_input_epoch(&session, 1));
    practice_session_pause(&session, PRACTICE_PAUSE_USER);
    assert(session.status.pause_reason == PRACTICE_PAUSE_USER);
    assert(!session.input.accepting);
    assert(practice_session_init(&session, 2, 3));
    assert(practice_session_begin_input_epoch(&session, 1));
    session.status.state_sequence = UINT64_MAX - 2;
    event = (practice_input_event_t){{MIDI_EVENT_NOTE_ON, 2, 3, 60, 90}, 1, 1, 100};
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_APPLIED);
    assert(practice_session_get_status(&session, &status));
    assert(status.state_sequence == UINT64_MAX - 1);
    assert(status.input_connected);
    event.sequence = 2;
    event.message.type = MIDI_EVENT_SUSTAIN;
    event.message.value = 127;
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_INTERRUPTED);
    assert(session.exhausted && session.status.state_sequence == UINT64_MAX);
    assert(!session.input.accepting && !session.held[60] && !session.pedal);
    assert(session.status.clear_practice_outputs && !session.status.release_baseline_valid);
    assert(!practice_session_get_status(&session, &status));
    assert(status.state_sequence == UINT64_MAX - 1 && status.input_connected);
    practice_session_pause(&session, PRACTICE_PAUSE_DISCONNECTED);
    assert(!session.status.input_connected && session.status.clear_practice_outputs);
    assert(session.status.state_sequence == UINT64_MAX);
    assert(!practice_session_get_status(&session, &status));
    assert(status.state_sequence == UINT64_MAX - 1 && status.input_connected);
    assert(!practice_session_begin_input_epoch(&session, 2));
    assert(practice_session_input(&session, &event) == PRACTICE_INPUT_INTERRUPTED);
    assert(session.status.state_sequence == UINT64_MAX);
    return 0;
}
