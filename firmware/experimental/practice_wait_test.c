#include "practice_session_storage.h"
#include <assert.h>
#include <stdio.h>

static void prepare(practice_session_t *s, uint64_t epoch, uint64_t control)
{
    assert(practice_session_begin_input_epoch(s, epoch));
    assert(practice_session_grant_control(s, s->load_id, control,
                                          s->clock_valid ? s->status.device_time_us : 100, 1000));
    assert(!practice_session_resume(s, epoch, 0));
    assert(!practice_session_release_evidence(s, s->load_id, s->status.state_sequence,
                                             epoch, 0, false, true));
    assert(practice_session_release_evidence(s, s->load_id, s->status.state_sequence,
                                            epoch, 0, true, true));
    assert(practice_session_resume(s, epoch, 0));
}

static void note(practice_session_t *s, uint8_t pitch, uint8_t velocity)
{
    practice_input_event_t e = {{MIDI_EVENT_NOTE_ON, 0, 0, pitch, velocity},
        s->input.epoch, s->input.sequence + 1, 101 + s->input.sequence};
    assert(practice_session_input(s, &e) == PRACTICE_INPUT_APPLIED);
}

int main(void)
{
    practice_session_t s;
    practice_target_group_t groups[] = {{1000000, 2, {60, 64}}, {2000000, 1, {60}}};
    practice_target_group_t bad = {1, 1, {20}};
    uint64_t version;
    practice_status_snapshot_t snapshot;
    practice_input_event_t pedal;
    assert(practice_session_init(&s, 0, 0));
    assert(!practice_session_load(&s, 1, &bad, 1));
    assert(practice_session_load(&s, 1, groups, 2));
    assert(!practice_session_load(&s, 1, groups, 2));
    prepare(&s, 1, 1);
    assert(practice_session_get_status(&s, &snapshot));
    assert(snapshot.target_count == 2 && snapshot.target_pitches[0] == 60);
    pedal = (practice_input_event_t){{MIDI_EVENT_SUSTAIN, 0, 0, 0, 127}, 1, 1, 100};
    assert(practice_session_input(&s, &pedal) == PRACTICE_INPUT_APPLIED);
    assert(s.group_index == 0 && s.pedal);
    note(&s, 61, 90);
    note(&s, 60, 90);
    assert(s.group_index == 0);
    note(&s, 64, 90);
    assert(s.group_index == 1 && s.status.original_score_us == 2000000);
    note(&s, 60, 90);
    assert(s.status.state == PRACTICE_WAITING);
    note(&s, 60, 0);
    note(&s, 60, 90);
    assert(s.status.state == PRACTICE_FINISHED && s.status.clear_practice_outputs);
    assert(!practice_session_resume(&s, 1, s.input.sequence));

    assert(practice_session_load(&s, 2, groups, 2));
    prepare(&s, 2, 2);
    practice_session_tick(&s, 1000);
    assert(s.status.state == PRACTICE_PAUSED && s.status.clear_practice_outputs);
    assert(s.status.pause_reason == PRACTICE_PAUSE_LEASE_EXPIRED);
    assert(!practice_session_resume(&s, 2, 0));
    assert(!practice_session_grant_control(&s, 1, 3, 1000, 2000));
    assert(!practice_session_grant_control(&s, 2, 2, 1000, 2000));
    assert(practice_session_begin_input_epoch(&s, 3));
    assert(practice_session_grant_control(&s, 2, 3, 1000, 2000));
    version = s.status.state_sequence;
    practice_session_pause(&s, PRACTICE_PAUSE_USER);
    assert(!practice_session_release_evidence(&s, 2, version, 3, 0, true, true));
    assert(practice_session_begin_input_epoch(&s, 4));
    assert(practice_session_grant_control(&s, 2, 4, 1000, 2000));
    assert(practice_session_release_evidence(&s, 2, s.status.state_sequence, 4, 0, true, true));
    assert(practice_session_resume(&s, 4, 0));
    practice_session_tick(&s, 999);
    assert(s.status.state == PRACTICE_PAUSED && s.status.clear_practice_outputs);
    assert(practice_session_init(&s, 0, 0));
    assert(practice_session_load(&s, 1, groups, 2));
    prepare(&s, 1, 1);
    assert(!practice_session_renew_control(&s, 2, 1, 200, 2000));
    assert(!practice_session_renew_control(&s, 1, 2, 200, 2000));
    assert(practice_session_renew_control(&s, 1, 1, 200, 2000));
    assert(s.status.state == PRACTICE_WAITING);
    pedal = (practice_input_event_t){{MIDI_EVENT_SUSTAIN, 0, 0, 0, 0}, 1, 2, 201};
    assert(practice_session_input(&s, &pedal) == PRACTICE_INPUT_INTERRUPTED);
    assert(s.status.pause_reason == PRACTICE_PAUSE_INPUT_GAP);
    assert(!practice_session_renew_control(&s, 1, 1, 202, 3000));
    assert(practice_session_begin_input_epoch(&s, 2));
    assert(practice_session_grant_control(&s, 1, 2, 202, 3000));
    assert(practice_session_release_evidence(&s, 1, s.status.state_sequence, 2, 0, true, true));
    assert(practice_session_resume(&s, 2, 0));
    assert(practice_session_grant_control(&s, 1, 3, 203, 3001));
    assert(s.status.state == PRACTICE_PAUSED && s.status.clear_practice_outputs);
    assert(!practice_session_resume(&s, 2, 0));
    assert(!practice_session_renew_control(&s, 1, 3, 3001, 4000));
    assert(s.lease_expires_us == 0);
    assert(practice_session_init(&s, 0, 0));
    assert(practice_session_load(&s, 1, groups, 2));
    assert(practice_session_begin_input_epoch(&s, 1));
    assert(practice_session_grant_control(&s, 1, 1, 0, 1000));
    assert(!practice_session_confirm_manual_release(&s, 1, 2, s.status.state_sequence, 1, 0));
    s.pedal = true;
    assert(!practice_session_confirm_manual_release(&s, 1, 1, s.status.state_sequence, 1, 0));
    s.pedal = false;
    assert(practice_session_confirm_manual_release(&s, 1, 1, s.status.state_sequence, 1, 0));
    assert(s.status.release_manually_confirmed && !s.status.release_baseline_valid);
    assert(practice_session_resume(&s, 1, 0));
    assert(!s.status.release_manually_confirmed);
    practice_session_pause(&s, PRACTICE_PAUSE_USER);
    assert(!practice_session_resume(&s, 1, 0));
    puts("practice waiting core tests passed");
    return 0;
}
