#include "quality_follow.h"

#include <string.h>

bool quality_follow_init(quality_follow_t *follow, practice_target_group_t *buffer,
                         uint16_t capacity, uint8_t cable, uint8_t channel)
{
    if (follow == NULL || buffer == NULL || capacity == 0)
    {
        return false;
    }
    memset(follow, 0, sizeof(*follow));
    if (!practice_session_init(&follow->session, cable, channel))
    {
        return false;
    }
    return practice_session_set_storage(&follow->session, buffer, capacity);
}

bool quality_follow_load(quality_follow_t *follow, const practice_target_group_t *groups,
                         uint16_t count)
{
    if (follow == NULL)
    {
        return false;
    }
    // 载入前先停：引擎不允许在等待按键时换曲目，硬换会把脚下的谱子抽掉。
    practice_session_pause(&follow->session, PRACTICE_PAUSE_USER);
    return practice_session_load(&follow->session, ++follow->load_id, groups, count);
}

bool quality_follow_begin_from(quality_follow_t *follow, uint64_t start_score_us,
                               uint64_t now_us, uint64_t lease_expires_us,
                               uint64_t input_epoch, uint64_t released_sequence,
                               bool all_released)
{
    practice_status_snapshot_t snapshot;
    practice_input_sequence_t *input;

    if (follow == NULL || !all_released)
    {
        // 手还按在琴上就开跟弹，第一组会被上一次的按住状态直接"按齐"。
        return false;
    }
    input = &follow->session.input;
    // 本机流位置只能向前；重来不伪造 USB 纪元，也不能倒退到旧松键证据。
    if ((follow->session.clock_valid && now_us < follow->session.status.device_time_us) ||
        (input->epoch_initialized &&
         (input_epoch < input->epoch ||
          (input_epoch == input->epoch &&
           (released_sequence < input->sequence || now_us < input->device_time_us)))))
    {
        return false;
    }
    if (start_score_us > 0ULL && !practice_session_seek_us(&follow->session, start_score_us))
    {
        return false;
    }
    practice_session_tick(&follow->session, now_us);
    if (!practice_session_grant_control(&follow->session, follow->load_id,
                                        ++follow->control_epoch, now_us, lease_expires_us))
    {
        return false;
    }
    if (input->epoch_initialized && input_epoch == input->epoch)
    {
        // 同一 USB 连接重新加入：grant 已暂停旧判定，按本机快照重新接流。
        input->accepting = true;
        input->sequence = 0;
        input->fault = PRACTICE_SEQUENCE_OK;
        follow->session.status.input_connected = true;
    }
    else if (!practice_session_begin_input_epoch(&follow->session, input_epoch))
    {
        return false;
    }
    if (!practice_input_sequence_adopt(input, released_sequence, now_us) ||
        !practice_session_get_status(&follow->session, &snapshot))
    {
        return false;
    }
    // 松手证据来自真实的 88 键状态，不是"没收到消息"，也不是人工声明。
    if (!practice_session_release_evidence(&follow->session, follow->load_id,
                                           snapshot.state_sequence, input_epoch,
                                           released_sequence, true, true))
    {
        return false;
    }
    follow->wrong_in_group = 0;
    follow->wrong_total = 0;
    follow->counted_group = follow->session.group_index;
    return practice_session_resume(&follow->session, input_epoch, released_sequence);
}

bool quality_follow_begin(quality_follow_t *follow, uint64_t now_us, uint64_t lease_expires_us,
                          uint64_t input_epoch, uint64_t released_sequence, bool all_released)
{
    return quality_follow_begin_from(follow, 0ULL, now_us, lease_expires_us,
                                     input_epoch, released_sequence, all_released);
}

void quality_follow_tick(quality_follow_t *follow, uint64_t now_us, uint64_t lease_expires_us)
{
    if (follow == NULL)
    {
        return;
    }
    practice_session_tick(&follow->session, now_us);
    // 续租失败不额外处理：租约到点 tick 自己会暂停，那正是失联保护该做的事。
    (void)practice_session_renew_control(&follow->session, follow->load_id,
                                         follow->control_epoch, now_us, lease_expires_us);
}

// 这一下按的键在不在当前这一组里。用的是引擎自己的目标集合，
// 而且只用来计数——推进与否完全由引擎决定，这里不做任何判定。
static void count_wrong(quality_follow_t *follow, const practice_input_event_t *event,
                        const practice_status_snapshot_t *before)
{
    uint8_t i;
    bool wrong = true;

    if (event->message.type != MIDI_EVENT_NOTE_ON || event->message.value == 0)
    {
        return;                       // 松手不算按错
    }
    if (before->state != PRACTICE_WAITING ||
        event->message.cable != follow->session.cable ||
        event->message.channel != follow->session.channel)
    {
        return;                       // 别的输入源不属于这一轮跟弹
    }
    if (before->group_index != follow->counted_group)
    {
        // 使用事件发生前的目标组，按齐换组的那个音不能记到下一组。
        follow->counted_group = before->group_index;
        follow->wrong_in_group = 0;
    }
    for (i = 0; i < before->target_count; i++)
    {
        if (before->target_pitches[i] == event->message.note) wrong = false;
    }
    if (!wrong)
    {
        return;
    }
    if (follow->wrong_in_group < UINT16_MAX) follow->wrong_in_group++;
    if (follow->wrong_total < UINT16_MAX) follow->wrong_total++;
}

practice_input_result_t quality_follow_input(quality_follow_t *follow,
                                             const practice_input_event_t *event)
{
    practice_status_snapshot_t before;
    practice_input_result_t result;
    bool have_before;

    if (follow == NULL || event == NULL)
    {
        return PRACTICE_INPUT_STALE;
    }
    have_before = practice_session_get_status(&follow->session, &before);
    result = practice_session_input(&follow->session, event);
    // 旧序号、乱序、超时等被引擎拒绝的消息不能先记一笔错音。
    if (result == PRACTICE_INPUT_APPLIED && have_before)
        count_wrong(follow, event, &before);
    return result;
}

bool quality_follow_view(const quality_follow_t *follow, quality_follow_view_t *out)
{
    practice_status_snapshot_t snapshot;
    uint8_t i;

    if (follow == NULL || out == NULL)
    {
        return false;
    }
    memset(out, 0, sizeof(*out));
    if (!practice_session_get_status(&follow->session, &snapshot))
    {
        return false;
    }
    out->group_index = snapshot.group_index;
    out->group_count = snapshot.group_count;
    // 换组之后本组计数就该是 0，哪怕还没有新的按键事件来触发重置。
    out->wrong_in_group = (snapshot.group_index == follow->counted_group)
                          ? follow->wrong_in_group : 0;
    out->wrong_total = follow->wrong_total;
    out->waiting = snapshot.state == PRACTICE_WAITING;
    out->finished = snapshot.state == PRACTICE_FINISHED;
    if (!out->waiting)
    {
        // 没在等待就不该点任何跟弹灯，返回空目标而不是上一组的残留。
        return true;
    }
    out->total = snapshot.target_count;
    // 和弦音数可能超过灯能点的数量：点最低的几个，其余如实报成点不出来，
    // 不假装整组都亮了。
    for (i = 0; i < snapshot.target_count && i < QUALITY_FOLLOW_MAX_LIT; i++)
    {
        out->lit[i] = snapshot.target_pitches[i];
    }
    out->lit_count = i;
    out->truncated = snapshot.target_count > out->lit_count;
    return true;
}
