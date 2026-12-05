#include "practice_safe_output.h"
#include "practice_session_storage.h"
#include <assert.h>

typedef struct
{
    unsigned int clears;
    unsigned int publishes;
    unsigned int order;
    unsigned int clear_order;
    bool clear_ok;
    bool publish_ok;
    practice_status_snapshot_t last;
} output_probe_t;

static bool clear_local(void *context)
{
    output_probe_t *probe = context;
    probe->clears++;
    probe->clear_order = ++probe->order;
    return probe->clear_ok;
}

static bool publish_copy(void *context, const practice_status_snapshot_t *snapshot)
{
    output_probe_t *probe = context;
    assert(probe->clear_ok);
    assert(probe->clear_order == probe->order);
    probe->order++;
    probe->publishes++;
    probe->last = *snapshot;
    return probe->publish_ok;
}

// Source-only assertions: no device callbacks, not compiled or executed.
int main(void)
{
    practice_session_t session;
    output_probe_t probe = {0};
    practice_safe_output_ops_t ops = {&probe, clear_local, publish_copy};
    uint64_t last_sequence;

    assert(practice_session_init(&session, 0, 0));
    probe.clear_ok = true;
    probe.publish_ok = true;
    assert(practice_safe_output_dispatch(&session, &ops) == PRACTICE_OUTPUT_PUBLISHED);
    assert(probe.clears == 1 && probe.publishes == 1);
    assert(probe.last.clear_practice_outputs);
    last_sequence = probe.last.state_sequence;

    session.exhausted = true;
    session.status.state_sequence = UINT64_MAX;
    assert(practice_safe_output_dispatch(&session, &ops) == PRACTICE_OUTPUT_SNAPSHOT_UNAVAILABLE);
    assert(probe.clears == 2 && probe.publishes == 1);
    assert(probe.last.state_sequence == last_sequence);
    assert(practice_safe_output_dispatch(NULL, &ops) == PRACTICE_OUTPUT_SNAPSHOT_UNAVAILABLE);
    assert(probe.clears == 3 && probe.publishes == 1);

    assert(practice_session_init(&session, 0, 0));
    probe.clear_ok = false;
    assert(practice_safe_output_dispatch(&session, &ops) == PRACTICE_OUTPUT_CLEAR_FAILED);
    assert(probe.clears == 4 && probe.publishes == 1);
    assert(session.status.clear_practice_outputs);
    assert(practice_safe_output_dispatch(&session, &ops) == PRACTICE_OUTPUT_CLEAR_FAILED);
    assert(probe.clears == 5 && probe.publishes == 1);

    probe.clear_ok = true;
    probe.publish_ok = false;
    assert(practice_safe_output_dispatch(&session, &ops) == PRACTICE_OUTPUT_PUBLISH_FAILED);
    assert(probe.clears == 6 && probe.publishes == 2);
    ops.publish_copy = NULL;
    assert(practice_safe_output_dispatch(&session, &ops) == PRACTICE_OUTPUT_INVALID_OPS);
    assert(probe.clears == 7 && probe.publishes == 2);
    ops.clear_local = NULL;
    assert(practice_safe_output_dispatch(&session, &ops) == PRACTICE_OUTPUT_INVALID_OPS);
    assert(probe.clears == 7 && probe.publishes == 2);
    assert(practice_safe_output_dispatch(&session, NULL) == PRACTICE_OUTPUT_INVALID_OPS);
    return 0;
}
