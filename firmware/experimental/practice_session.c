#include "practice_session_storage.h"
#include <string.h>

// Exhaustion must not wrap the snapshot version or prevent local safety clearing.
static void advance_status(practice_session_t *session)
{
    if (session->status.state_sequence < UINT64_MAX)
    {
        session->status.state_sequence++;
    }
    if (session->status.state_sequence == UINT64_MAX)
    {
        session->exhausted = true;
        practice_input_sequence_close(&session->input);
        session->status.state = PRACTICE_PAUSED;
        session->status.pause_reason = PRACTICE_PAUSE_INVALID_INPUT;
        session->status.release_baseline_valid = false;
    session->status.release_manually_confirmed = false;
        session->status.clear_practice_outputs = true;
        memset(session->held, 0, sizeof(session->held));
        memset(session->fresh, 0, sizeof(session->fresh));
        session->pedal = false;
    }
}

bool practice_session_init(practice_session_t *session, uint8_t cable, uint8_t channel)
{
    if (session == NULL || cable > 15 || channel > 15)
    {
        return false;
    }
    *session = (practice_session_t){0};
    // 整体清零之后才设，否则指针会被清掉。
    session->groups = session->builtin_groups;
    session->capacity = PRACTICE_MAX_GROUPS;
    practice_input_sequence_init(&session->input);
    session->cable = cable;
    session->channel = channel;
    session->status.state = PRACTICE_PAUSED;
    session->status.pause_reason = PRACTICE_PAUSE_RESET;
    session->status.clear_practice_outputs = true;
    return true;
}

bool practice_session_set_storage(practice_session_t *session,
                                  practice_target_group_t *buffer, uint16_t capacity)
{
    if (session == NULL || session->exhausted ||
        session->status.state == PRACTICE_WAITING)
    {
        return false;
    }
    if (buffer == NULL)
    {
        session->groups = session->builtin_groups;
        session->capacity = PRACTICE_MAX_GROUPS;
    }
    else
    {
        if (capacity == 0) return false;
        session->groups = buffer;
        session->capacity = capacity;
    }
    // 换了存储就不能再声称手里那份曲目还在：容量可能变小，内容也没搬过去。
    practice_session_pause(session, PRACTICE_PAUSE_RESET);
    session->group_count = 0;
    session->group_index = 0;
    session->status.group_count = 0;
    session->status.group_index = 0;
    return true;
}

void practice_session_pause(practice_session_t *session, practice_pause_reason_t reason)
{
    bool changed;
    bool disconnected = reason == PRACTICE_PAUSE_DISCONNECTED;
    size_t note;

    if (session == NULL)
    {
        return;
    }
    // A user pause must not hide an unresolved input or lease interruption.
    if (reason == PRACTICE_PAUSE_USER && session->status.state == PRACTICE_PAUSED &&
        session->status.pause_reason != PRACTICE_PAUSE_USER &&
        session->status.pause_reason != PRACTICE_PAUSE_RESET)
    {
        reason = session->status.pause_reason;
    }
    changed = session->input.accepting || session->status.state != PRACTICE_PAUSED ||
        session->status.pause_reason != reason || session->status.release_baseline_valid ||
        !session->status.clear_practice_outputs || session->pedal;
    for (note = 0; note < 128; note++)
    {
        changed = changed || session->held[note] || session->fresh[note];
    }
    if (disconnected && session->status.input_connected)
    {
        session->status.input_connected = false;
        changed = true;
    }
    practice_input_sequence_close(&session->input);
    session->lease_expires_us = 0;
    memset(session->held, 0, sizeof(session->held));
    memset(session->fresh, 0, sizeof(session->fresh));
    session->pedal = false;
    session->status.state = PRACTICE_PAUSED;
    session->status.pause_reason = reason;
    session->status.release_baseline_valid = false;
    session->status.release_manually_confirmed = false;
    session->status.clear_practice_outputs = true;
    if (changed)
    {
        advance_status(session);
    }
}

bool practice_session_begin_input_epoch(practice_session_t *session, uint64_t epoch)
{
    if (session == NULL || session->exhausted || session->status.state != PRACTICE_PAUSED ||
        !practice_input_sequence_begin(&session->input, epoch))
    {
        return false;
    }
    memset(session->held, 0, sizeof(session->held));
    memset(session->fresh, 0, sizeof(session->fresh));
    session->pedal = false;
    session->status.release_baseline_valid = false;
    session->status.release_manually_confirmed = false;
    session->status.input_connected = true;
    session->status.clear_practice_outputs = true;
    advance_status(session);
    return !session->exhausted;
}

practice_input_result_t practice_session_input(practice_session_t *session,
                                               const practice_input_event_t *event)
{
    practice_sequence_result_t result;
    practice_pause_reason_t reason;
    const midi_packet_event_t *message;

    if (session == NULL || session->exhausted)
    {
        return PRACTICE_INPUT_INTERRUPTED;
    }
    if (session->status.state == PRACTICE_WAITING && event != NULL &&
        event->input_epoch == session->input.epoch && event->sequence > session->input.sequence)
    {
        practice_session_tick(session, event->device_time_us);
        if (session->status.state != PRACTICE_WAITING)
        {
            return PRACTICE_INPUT_INTERRUPTED;
        }
    }
    result = practice_input_sequence_check(&session->input, event);
    if (result == PRACTICE_SEQUENCE_CLOSED || result == PRACTICE_SEQUENCE_STALE)
    {
        return PRACTICE_INPUT_STALE;
    }
    if (result == PRACTICE_SEQUENCE_INTERRUPTED)
    {
        reason = session->input.fault == PRACTICE_SEQUENCE_GAP ?
            PRACTICE_PAUSE_INPUT_GAP : PRACTICE_PAUSE_INVALID_INPUT;
        practice_session_pause(session, reason);
        return PRACTICE_INPUT_INTERRUPTED;
    }
    message = &event->message;
    if (message->cable == session->cable && message->channel == session->channel)
    {
        if (message->type == MIDI_EVENT_SUSTAIN)
        {
            session->pedal = message->value >= 64;
        }
        else if (message->type == MIDI_EVENT_NOTE_ON || message->type == MIDI_EVENT_NOTE_OFF)
        {
            if (!session->held[message->note] && message->type == MIDI_EVENT_NOTE_ON &&
                message->value != 0 && session->status.state == PRACTICE_WAITING)
            {
                session->fresh[message->note] = true;
            }
            session->held[message->note] = message->type == MIDI_EVENT_NOTE_ON && message->value != 0;
            if (!session->held[message->note])
            {
                session->fresh[message->note] = false;
            }
        }
    }
    session->status.release_baseline_valid = false;
    session->status.release_manually_confirmed = false;
    if (session->status.state == PRACTICE_WAITING)
    {
        const practice_target_group_t *group = &session->groups[session->group_index];
        bool satisfied = true;
        uint8_t key;
        for (key = 0; key < group->count; key++)
        {
            satisfied = satisfied && session->held[group->pitches[key]] &&
                session->fresh[group->pitches[key]];
        }
        if (satisfied)
        {
            session->group_index++;
            memset(session->fresh, 0, sizeof(session->fresh));
            if (session->group_index == session->group_count)
            {
                session->status.state = PRACTICE_FINISHED;
                session->status.clear_practice_outputs = true;
                session->lease_expires_us = 0;
                practice_input_sequence_close(&session->input);
                memset(session->held, 0, sizeof(session->held));
                session->pedal = false;
            }
            else
            {
                session->status.original_score_us = session->groups[session->group_index].original_score_us;
            }
        }
    }
    advance_status(session);
    return session->exhausted ? PRACTICE_INPUT_INTERRUPTED : PRACTICE_INPUT_APPLIED;
}

bool practice_session_load(practice_session_t *session, uint64_t load_id,
                           const practice_target_group_t *groups, uint16_t count)
{
    uint16_t i;
    uint8_t j;
    uint8_t k;
    if (session == NULL || session->exhausted || session->status.state == PRACTICE_WAITING ||
        groups == NULL || count == 0 || count > session->capacity || load_id <= session->load_id)
    {
        return false;
    }
    for (i = 0; i < count; i++)
    {
        if (groups[i].count == 0 || groups[i].count > PRACTICE_MAX_GROUP_KEYS ||
            (i > 0 && groups[i].original_score_us <= groups[i - 1].original_score_us))
        {
            return false;
        }
        for (j = 0; j < groups[i].count; j++)
        {
            if (groups[i].pitches[j] < 21 || groups[i].pitches[j] > 108)
            {
                return false;
            }
            for (k = 0; k < j; k++)
            {
                if (groups[i].pitches[k] == groups[i].pitches[j])
                {
                    return false;
                }
            }
        }
    }
    practice_session_pause(session, PRACTICE_PAUSE_USER);
    memmove(session->groups, groups, count * sizeof(*groups));
    session->group_count = count;
    session->group_index = 0;
    session->load_id = load_id;
    session->status.original_score_us = groups[0].original_score_us;
    advance_status(session);
    return !session->exhausted;
}

bool practice_session_seek_us(practice_session_t *session, uint64_t target_score_us)
{
    uint16_t i = 0;
    if (session == NULL || session->exhausted || session->group_count == 0 ||
        session->status.state == PRACTICE_WAITING)
    {
        return false;
    }
    if (target_score_us > 0ULL)
    {
        for (i = 0; i < session->group_count; i++)
        {
            if (session->groups[i].original_score_us >= target_score_us)
            {
                break;
            }
        }
        if (i >= session->group_count)
        {
            return false;
        }
    }
    session->group_index = i;
    session->status.original_score_us = session->groups[i].original_score_us;
    memset(session->fresh, 0, sizeof(session->fresh));
    if (session->status.state == PRACTICE_FINISHED)
    {
        session->status.state = PRACTICE_PAUSED;
    }
    advance_status(session);
    return !session->exhausted;
}

void practice_session_tick(practice_session_t *session, uint64_t device_time_us)
{
    if (session == NULL || session->exhausted)
    {
        return;
    }
    if (session->clock_valid && device_time_us < session->status.device_time_us)
    {
        practice_session_pause(session, PRACTICE_PAUSE_INVALID_INPUT);
        return;
    }
    session->clock_valid = true;
    if (device_time_us != session->status.device_time_us)
    {
        session->status.device_time_us = device_time_us;
        advance_status(session);
    }
    if (session->lease_expires_us != 0 && device_time_us >= session->lease_expires_us)
    {
        practice_session_pause(session, PRACTICE_PAUSE_LEASE_EXPIRED);
    }
}

bool practice_session_grant_control(practice_session_t *session, uint64_t load_id,
                                    uint64_t control_epoch, uint64_t now_us,
                                    uint64_t expires_us)
{
    if (session == NULL || session->exhausted || session->group_count == 0 ||
        session->status.state == PRACTICE_FINISHED || load_id != session->load_id ||
        control_epoch <= session->control_epoch || expires_us <= now_us ||
        (session->clock_valid && now_us < session->status.device_time_us))
    {
        return false;
    }
    // A new controller cannot inherit the previous controller's running session.
    if (session->status.state == PRACTICE_WAITING)
    {
        practice_session_pause(session, PRACTICE_PAUSE_USER);
    }
    practice_session_tick(session, now_us);
    session->control_epoch = control_epoch;
    session->lease_expires_us = expires_us;
    session->status.release_baseline_valid = false;
    session->status.release_manually_confirmed = false;
    advance_status(session);
    return !session->exhausted;
}

bool practice_session_renew_control(practice_session_t *session, uint64_t load_id,
                                    uint64_t control_epoch, uint64_t now_us,
                                    uint64_t expires_us)
{
    if (session == NULL || session->exhausted || load_id != session->load_id ||
        control_epoch != session->control_epoch || session->lease_expires_us == 0)
    {
        return false;
    }
    practice_session_tick(session, now_us);
    if (session->exhausted || session->lease_expires_us == 0 ||
        expires_us <= now_us || expires_us <= session->lease_expires_us)
    {
        return false;
    }
    session->lease_expires_us = expires_us;
    advance_status(session);
    return !session->exhausted;
}

bool practice_session_release_evidence(practice_session_t *session, uint64_t load_id,
                                       uint64_t state_sequence, uint64_t input_epoch,
                                       uint64_t sequence, bool complete, bool all_released)
{
    size_t i;
    if (session == NULL || session->exhausted || session->status.state != PRACTICE_PAUSED ||
        !session->input.accepting || !complete || !all_released || session->group_count == 0 ||
        load_id != session->load_id || state_sequence != session->status.state_sequence ||
        input_epoch != session->input.epoch || sequence != session->input.sequence ||
        session->lease_expires_us == 0 || session->status.device_time_us >= session->lease_expires_us)
    {
        return false;
    }
    for (i = 0; i < 128; i++)
    {
        if (session->held[i])
        {
            return false;
        }
    }
    session->status.release_baseline_valid = true;
    advance_status(session);
    return !session->exhausted;
}

bool practice_session_confirm_manual_release(practice_session_t *session, uint64_t load_id,
                                             uint64_t control_epoch, uint64_t state_sequence,
                                             uint64_t input_epoch, uint64_t sequence)
{
    size_t i;
    if (session == NULL || session->exhausted || session->status.state != PRACTICE_PAUSED ||
        !session->input.accepting || session->pedal || session->group_count == 0 ||
        load_id != session->load_id || control_epoch != session->control_epoch ||
        state_sequence != session->status.state_sequence || input_epoch != session->input.epoch ||
        sequence != session->input.sequence || session->lease_expires_us == 0 ||
        session->status.device_time_us >= session->lease_expires_us)
    {
        return false;
    }
    for (i = 0; i < 128; i++)
    {
        if (session->held[i]) return false;
    }
    session->status.release_baseline_valid = false;
    session->status.release_manually_confirmed = true;
    advance_status(session);
    return !session->exhausted;
}

bool practice_session_resume(practice_session_t *session, uint64_t input_epoch,
                              uint64_t released_sequence)
{
    if (session == NULL || session->exhausted || session->status.state != PRACTICE_PAUSED ||
        !session->input.accepting || !session->status.input_connected ||
        (!session->status.release_baseline_valid && !session->status.release_manually_confirmed) ||
        input_epoch != session->input.epoch ||
        released_sequence != session->input.sequence || session->group_index >= session->group_count ||
        session->lease_expires_us == 0 || session->status.device_time_us >= session->lease_expires_us)
    {
        return false;
    }
    memset(session->fresh, 0, sizeof(session->fresh));
    session->status.release_baseline_valid = false;
    session->status.release_manually_confirmed = false;
    session->status.state = PRACTICE_WAITING;
    session->status.clear_practice_outputs = false;
    advance_status(session);
    return !session->exhausted;
}

bool practice_session_get_status(const practice_session_t *session,
                                 practice_status_snapshot_t *snapshot)
{
    if (session == NULL || snapshot == NULL || session->exhausted)
    {
        return false;
    }
    *snapshot = session->status;
    snapshot->input_epoch = session->input.epoch;
    snapshot->consumed_input_sequence = session->input.sequence;
    snapshot->group_index = session->group_index;
    snapshot->group_count = session->group_count;
    snapshot->target_count = 0;
    memset(snapshot->target_pitches, 0, sizeof(snapshot->target_pitches));
    if (session->status.state == PRACTICE_WAITING && session->group_index < session->group_count)
    {
        snapshot->target_count = session->groups[session->group_index].count;
        memcpy(snapshot->target_pitches, session->groups[session->group_index].pitches,
               snapshot->target_count);
    }
    return true;
}
