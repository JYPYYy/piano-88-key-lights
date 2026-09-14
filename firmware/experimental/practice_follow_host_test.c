// 主机回归：把"质检路径将来要怎么驱动 practice_session 跟弹"完整跑一遍。
//
// 目的有两个：
//   1) 证明现有 API 足够支撑跟弹，不必为此改 practice_session 的安全设计；
//   2) 这段调用顺序本身就是接线规格——质检路径照抄即可。
//
// 现状是 PIANO_QUALITY_CHECK 与 PIANO_WUYA_BENCH 在 Kconfig 层面互斥，出厂固件里
// 整个 practice 子系统不存在。已决定的方向是让质检路径持有一切、把本模块当库用，
// 而不是解除互斥（那会让两套子系统抢灯和输入的所有权）。
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "practice_session.h"
#include "practice_session_storage.h"

#define SONG_GROUPS 600            // 比内置 256 大，必须靠注入存储才装得下
#define LEASE_US    3000000ULL     // 与质检的 3 秒租约对齐

static practice_session_t session;
static practice_target_group_t store[SONG_GROUPS];
static practice_target_group_t song[SONG_GROUPS];
static uint64_t clock_us = 1000000ULL;
static uint64_t sequence;

// 一个音符组：单音或和弦，起始时间严格递增。
static void compose(uint16_t count)
{
    uint16_t i;
    for (i = 0; i < count; i++)
    {
        song[i].original_score_us = (uint64_t)(i + 1) * 300000ULL;
        song[i].count = (i % 3 == 0) ? 2 : 1;                 // 掺一些和弦
        song[i].pitches[0] = (uint8_t)(48 + (i % 24));
        song[i].pitches[1] = (uint8_t)(48 + (i % 24) + 4);    // 和弦的第二个音
    }
}

static practice_input_result_t feed(uint8_t note, bool down)
{
    practice_input_event_t event;
    memset(&event, 0, sizeof(event));
    event.message.type = down ? MIDI_EVENT_NOTE_ON : MIDI_EVENT_NOTE_OFF;
    event.message.cable = 0;
    event.message.channel = 0;
    event.message.note = note;
    event.message.value = down ? 80 : 0;
    event.input_epoch = 1;
    event.sequence = ++sequence;
    clock_us += 5000;                       // 本地输入，毫秒级推进
    event.device_time_us = clock_us;
    return practice_session_input(&session, event.input_epoch ? &event : &event);
}

// 质检路径要走的完整开局顺序。任何一步失败都说明接线规格在这里缺东西。
static void open_following(uint16_t groups)
{
    practice_status_snapshot_t snapshot;
    uint64_t load = 1;

    assert(practice_session_init(&session, 0, 0));
    assert(practice_session_set_storage(&session, store, SONG_GROUPS));
    compose(groups);
    assert(practice_session_load(&session, load, song, groups));

    // 租约：质检本来就有 3 秒租约，直接对齐它。
    practice_session_tick(&session, clock_us);
    assert(practice_session_grant_control(&session, load, 1, clock_us, clock_us + LEASE_US));

    // 输入代次：USB 重新枚举时质检路径已经在维护 epoch，这里沿用同一套。
    assert(practice_session_begin_input_epoch(&session, 1));
    sequence = 0;

    // 松手基线：质检路径有真实 88 键状态，可以给出"全部已松开"的物理证据，
    // 不需要台架那种人工确认。
    assert(practice_session_get_status(&session, &snapshot));
    assert(practice_session_release_evidence(&session, load, snapshot.state_sequence,
                                             1, sequence, true, true));
    assert(practice_session_resume(&session, 1, sequence));
    assert(practice_session_get_status(&session, &snapshot));
    assert(snapshot.state == PRACTICE_WAITING);
}

int main(void)
{
    practice_status_snapshot_t snapshot;
    uint16_t g;
    uint8_t k;

    // 1) 开局顺序能走通，并且立刻给出第一组目标供点灯。
    open_following(SONG_GROUPS);
    assert(practice_session_get_status(&session, &snapshot));
    assert(snapshot.group_index == 0);
    assert(snapshot.group_count == SONG_GROUPS);
    assert(snapshot.target_count == song[0].count);
    for (k = 0; k < snapshot.target_count; k++)
    {
        assert(snapshot.target_pitches[k] == song[0].pitches[k]);
    }

    // 2) 按对整首：每组按下再松开，逐组推进，最后到 FINISHED。
    for (g = 0; g < SONG_GROUPS; g++)
    {
        assert(practice_session_get_status(&session, &snapshot));
        if (snapshot.state != PRACTICE_WAITING) break;
        assert(snapshot.group_index == g);
        for (k = 0; k < song[g].count; k++) assert(feed(song[g].pitches[k], true) ==
                                                   PRACTICE_INPUT_APPLIED);
        // 最后一组按完状态就变 FINISHED，之后的松手会被拒收——这是引擎的正确行为，
        // 接线时不能把它当错误。除此之外松手必须被接受。
        assert(practice_session_get_status(&session, &snapshot));
        {
            bool finished = snapshot.state == PRACTICE_FINISHED;
            for (k = 0; k < song[g].count; k++)
            {
                practice_input_result_t released = feed(song[g].pitches[k], false);
                // 弹完之后松手怎么回都行，但绝不能是"又推进一组"。
                if (!finished) assert(released == PRACTICE_INPUT_APPLIED);
            }
            assert(practice_session_get_status(&session, &snapshot));
            if (finished)
            {
                assert(snapshot.state == PRACTICE_FINISHED);
                assert(snapshot.group_index == SONG_GROUPS);
                break;
            }
        }
        // 租约按质检的节奏续，不让它在整首中途过期。
        practice_session_tick(&session, clock_us);
        assert(practice_session_renew_control(&session, 1, 1, clock_us, clock_us + LEASE_US));
    }
    assert(practice_session_get_status(&session, &snapshot));
    assert(snapshot.state == PRACTICE_FINISHED);
    assert(snapshot.group_index == SONG_GROUPS);
    printf("整首 %u 组弹完，状态=FINISHED\n", (unsigned)SONG_GROUPS);

    // 3) 按错不推进：目标是 A 却按 B，组号必须原地不动。
    open_following(8);
    assert(practice_session_get_status(&session, &snapshot));
    {
        uint8_t target = song[0].pitches[0];
        uint8_t wrong = (uint8_t)(target == 21 ? 22 : target - 1);
        assert(feed(wrong, true) == PRACTICE_INPUT_APPLIED);
        assert(practice_session_get_status(&session, &snapshot));
        assert(snapshot.group_index == 0);
        assert(snapshot.state == PRACTICE_WAITING);
        assert(feed(wrong, false) == PRACTICE_INPUT_APPLIED);
    }

    // 4) 租约过期即暂停：这是 3 秒失联保护，跟弹期间同样必须生效。
    open_following(8);
    practice_session_tick(&session, clock_us + LEASE_US + 1);
    assert(practice_session_get_status(&session, &snapshot));
    assert(snapshot.state == PRACTICE_PAUSED);
    assert(snapshot.pause_reason == PRACTICE_PAUSE_LEASE_EXPIRED);

    // 5) 暂停后不能靠继续按键自行复活，必须重新走开局顺序。
    {
        uint8_t target = song[0].pitches[0];
        assert(feed(target, true) != PRACTICE_INPUT_APPLIED);
        assert(practice_session_get_status(&session, &snapshot));
        assert(snapshot.state == PRACTICE_PAUSED);
    }

    printf("practice follow wiring: 5/5 passed\n");
    return 0;
}
