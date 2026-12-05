#ifndef PIANO_PRACTICE_INPUT_SEQUENCE_H
#define PIANO_PRACTICE_INPUT_SEQUENCE_H

#include "practice_session.h"

typedef enum
{
    PRACTICE_SEQUENCE_OK,
    PRACTICE_SEQUENCE_FUTURE_EPOCH,
    PRACTICE_SEQUENCE_GAP,
    PRACTICE_SEQUENCE_INVALID_EVENT,
    PRACTICE_SEQUENCE_TIME_REGRESSION
} practice_sequence_fault_t;

typedef enum
{
    PRACTICE_SEQUENCE_ACCEPTED,
    PRACTICE_SEQUENCE_STALE,
    PRACTICE_SEQUENCE_CLOSED,
    PRACTICE_SEQUENCE_INTERRUPTED
} practice_sequence_result_t;

// Caller-owned storage, serialized by the same owner as practice_session.
// This tracks input integrity only, not held keys, release evidence or control rights.
typedef struct
{
    bool epoch_initialized;
    bool accepting;
    uint64_t epoch;
    uint64_t sequence;
    uint64_t device_time_us;
    practice_sequence_fault_t fault;
} practice_input_sequence_t;

// Initialize once per owner lifetime; reconnect must use begin, not erase epoch history.
void practice_input_sequence_init(practice_input_sequence_t *input);
// New epochs may only begin while closed. The first epoch may be zero.
bool practice_input_sequence_begin(practice_input_sequence_t *input, uint64_t epoch);
// External pause/disconnect closes input without erasing its last integrity fault.
void practice_input_sequence_close(practice_input_sequence_t *input);
// A consumer joining a stream that is already running adopts the owner's position.
// Only valid right after begin; sequence and time must come from one snapshot of
// the same owner, never from a remote party echoing an older value back.
bool practice_input_sequence_adopt(practice_input_sequence_t *input, uint64_t sequence,
                                   uint64_t device_time_us);
// Consume the original event only on ACCEPTED; cable/channel are never merged here.
// INTERRUPTED requires the session owner to clear practice state and outputs.
practice_sequence_result_t practice_input_sequence_check(
    practice_input_sequence_t *input, const practice_input_event_t *event);

#endif
