#include "practice_safe_output.h"

practice_safe_output_result_t practice_safe_output_dispatch(
    const practice_session_t *session, const practice_safe_output_ops_t *ops)
{
    practice_status_snapshot_t snapshot;
    bool available;

    if (ops == NULL || ops->clear_local == NULL)
    {
        return PRACTICE_OUTPUT_INVALID_OPS;
    }
    available = practice_session_get_status(session, &snapshot);
    if (!ops->clear_local(ops->context))
    {
        return PRACTICE_OUTPUT_CLEAR_FAILED;
    }
    if (!available)
    {
        return PRACTICE_OUTPUT_SNAPSHOT_UNAVAILABLE;
    }
    if (ops->publish_copy == NULL)
    {
        return PRACTICE_OUTPUT_INVALID_OPS;
    }
    if (!ops->publish_copy(ops->context, &snapshot))
    {
        return PRACTICE_OUTPUT_PUBLISH_FAILED;
    }
    return PRACTICE_OUTPUT_PUBLISHED;
}
