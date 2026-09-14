#ifndef PIANO_PRACTICE_SAFE_OUTPUT_H
#define PIANO_PRACTICE_SAFE_OUTPUT_H

#include "practice_session.h"

typedef struct
{
    void *context;
    // Synchronous, bounded local clear; true means the driver completed the clear.
    bool (*clear_local)(void *context);
    // Nonblocking copy/enqueue only. Must copy before return, never retain this pointer.
    // Context must bind the immutable session/revision identity; this is not a wire API.
    bool (*publish_copy)(void *context, const practice_status_snapshot_t *snapshot);
} practice_safe_output_ops_t;

typedef enum
{
    PRACTICE_OUTPUT_INVALID_OPS,
    PRACTICE_OUTPUT_CLEAR_FAILED,
    PRACTICE_OUTPUT_SNAPSHOT_UNAVAILABLE,
    PRACTICE_OUTPUT_PUBLISH_FAILED,
    PRACTICE_OUTPUT_PUBLISHED
} practice_safe_output_result_t;

// Safety-only path: always clears locally and never enables or writes nonzero lights.
// Serialize with session input/control. One clear attempt per call, no retry loop.
// Every result, including PUBLISHED, leaves normal lighting unauthorized.
practice_safe_output_result_t practice_safe_output_dispatch(
    const practice_session_t *session, const practice_safe_output_ops_t *ops);

#endif
