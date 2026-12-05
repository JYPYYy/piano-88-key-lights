#ifndef PIANO_PRACTICE_SESSION_H
#define PIANO_PRACTICE_SESSION_H

#include <stdbool.h>
#include <stdint.h>
#include "midi_packet.h"

// Experimental waiting-mode core; no startup registration or physical I/O.
// Limits below are host-test bounds, not a combined-device resource acceptance.
#define PRACTICE_MAX_GROUPS 256
#define PRACTICE_MAX_GROUP_KEYS 16

typedef struct
{
    uint64_t original_score_us;
    uint8_t count;
    uint8_t pitches[PRACTICE_MAX_GROUP_KEYS];
} practice_target_group_t;
typedef struct practice_session practice_session_t;

typedef enum
{
    PRACTICE_PAUSED,
    PRACTICE_WAITING,
    PRACTICE_FINISHED
} practice_state_t;

typedef enum
{
    PRACTICE_PAUSE_USER,
    PRACTICE_PAUSE_DISCONNECTED,
    PRACTICE_PAUSE_INPUT_GAP,
    PRACTICE_PAUSE_INPUT_OVERFLOW,
    PRACTICE_PAUSE_INVALID_INPUT,
    PRACTICE_PAUSE_LEASE_EXPIRED,
    PRACTICE_PAUSE_RESET
} practice_pause_reason_t;

typedef struct
{
    midi_packet_event_t message;
    uint64_t input_epoch;
    uint64_t sequence;
    uint64_t device_time_us;
} practice_input_event_t;

typedef enum
{
    PRACTICE_INPUT_APPLIED,
    PRACTICE_INPUT_STALE,
    PRACTICE_INPUT_INTERRUPTED
} practice_input_result_t;

// Sole consumer of normalized input; calls must be serialized by the device owner.
// Discard old epochs and duplicate sequences. Gaps, future epochs and invalid
// events pause and clear held/pedal state. No sequence or epoch wrap is allowed.
// Device timestamps must not decrease within an epoch; network time is not used.
practice_input_result_t practice_session_input(practice_session_t *session,
                                              const practice_input_event_t *event);

// Pause invalidates the release baseline and clears held, fresh attacks and pedal.
// The last trusted score position remains; this function does not drive LEDs.
void practice_session_pause(practice_session_t *session,
                            practice_pause_reason_t reason);

// Establish a strictly newer input epoch while paused, with sequence starting at 1.
// This is not permission to start. Old input and a previous release baseline expire.
// Caller must obtain a fresh physical release baseline from midi_input, not UI state.
bool practice_session_begin_input_epoch(practice_session_t *session,
                                         uint64_t input_epoch);

// Owner calls tick with current device time immediately before resume/evidence.
// Explicit user resume only, after a validated segment and fresh input baseline.
// Baseline identifies the last consumed sequence with every physical key released.
// Reject mismatched epoch/sequence, held keys, absent input or invalid controller lease.
// No catch-up playback and no reuse of earlier-group attacks on resume.
bool practice_session_resume(practice_session_t *session,
                              uint64_t input_epoch,
                              uint64_t released_sequence);

typedef struct
{
    practice_state_t state;
    practice_pause_reason_t pause_reason; // Meaningful only while paused.
    uint64_t state_sequence;
    uint64_t device_time_us; // Last monotonic time supplied by the serialized owner.
    uint64_t original_score_us;
    uint64_t input_epoch;
    uint64_t consumed_input_sequence;
    bool input_connected;
    bool release_baseline_valid;
    bool clear_practice_outputs;
    uint16_t group_index;
    uint16_t group_count;
    uint8_t target_count;
    uint8_t target_pitches[PRACTICE_MAX_GROUP_KEYS];
    bool release_manually_confirmed; // Human assertion, never hardware release evidence.
} practice_status_snapshot_t;

// Called periodically by the same serialized owner as input/control handling,
// even without MIDI traffic. Use the device monotonic clock, never server UTC.
// Expired/revoked leases or a backward clock pause and clear local input state
// before returning. Preserve physical connection status and trusted score position.
// Scheduling interval and worst-case stop latency require device measurements.
void practice_session_tick(practice_session_t *session, uint64_t device_time_us);

// Copy a coherent status without allocation, network I/O or resuming playback.
// Sequence exhaustion returns false without writing snapshot. Caller must not publish
// the previous buffer as a new status; retire this session identity, never reset its counter.
// Local safety clearing remains mandatory even when no snapshot can be published.
// Caller serializes this with tick/input/control; state_sequence never wraps.
// On a safety pause, clear_practice_outputs stays asserted while paused. The
// device owner must clear LEDs locally before attempting any network notification;
// network failure must not defer that action. Reading does not acknowledge/clear it.
// Transport must bind the snapshot to its immutable session/revision/load identity;
// this structure alone is not a complete wire message.
bool practice_session_get_status(const practice_session_t *session,
                                 practice_status_snapshot_t *snapshot);

// The serialized owner validates revision/hash identity before assigning a new load_id.
// IDs are strictly increasing for the owner lifetime, never reset on reconnect.
bool practice_session_load(practice_session_t *session, uint64_t load_id,
                           const practice_target_group_t *groups, uint16_t count);
bool practice_session_seek_us(practice_session_t *session, uint64_t target_score_us);
bool practice_session_grant_control(practice_session_t *session, uint64_t load_id,
                                    uint64_t control_epoch, uint64_t now_us,
                                    uint64_t expires_us);
// Renew only the current controller before expiry; never revives a paused/expired lease.
bool practice_session_renew_control(practice_session_t *session, uint64_t load_id,
                                    uint64_t control_epoch, uint64_t now_us,
                                    uint64_t expires_us);
// Evidence comes from a complete physical input baseline, never silence or a cleared array.
// Capture state_sequence with the baseline; any intervening mutation makes it stale.
bool practice_session_release_evidence(practice_session_t *session, uint64_t load_id,
                                       uint64_t state_sequence, uint64_t input_epoch,
                                       uint64_t sequence, bool complete, bool all_released);
// Explicit human confirmation bound to the current paused snapshot and control owner.
// Reject any observed held key/pedal; never substitutes for release_evidence().
bool practice_session_confirm_manual_release(practice_session_t *session, uint64_t load_id,
                                             uint64_t control_epoch, uint64_t state_sequence,
                                             uint64_t input_epoch, uint64_t sequence);
// Experimental caller-owned storage/init are in practice_session_storage.h.
#endif
