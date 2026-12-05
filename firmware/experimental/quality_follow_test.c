// 主机回归：质检路径驱动跟弹的适配层。
// 判定本身由 practice_session 负责（另有回归）；这里只钉适配层自己的行为。
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "quality_follow.h"

#define CAPACITY 512
#define LEASE_US 3000000ULL

static quality_follow_t follow;
static practice_target_group_t store[CAPACITY];
static practice_target_group_t song[CAPACITY];
static uint64_t clock_us = 1000000ULL;
static uint64_t sequence;

static void compose(uint16_t count, uint8_t chord_keys)
{
    uint16_t i;
    uint8_t k;
    for (i = 0; i < count; i++)
    {
        song[i].original_score_us = (uint64_t)(i + 1) * 300000ULL;
        song[i].count = chord_keys;
        for (k = 0; k < chord_keys; k++) song[i].pitches[k] = (uint8_t)(40 + (i % 20) + k * 3);
    }
}

static practice_input_result_t feed(uint8_t note, bool down)
{
    practice_input_event_t event;
    memset(&event, 0, sizeof(event));
    event.message.type = down ? MIDI_EVENT_NOTE_ON : MIDI_EVENT_NOTE_OFF;
    event.message.note = note;
    event.message.value = down ? 80 : 0;
    event.input_epoch = 1;
    event.sequence = ++sequence;
    clock_us += 5000;
    event.device_time_us = clock_us;
    return quality_follow_input(&follow, &event);
}

static bool open_song(uint16_t groups, uint8_t chord_keys)
{
    compose(groups, chord_keys);
    assert(quality_follow_init(&follow, store, CAPACITY, 0, 0));
    assert(quality_follow_load(&follow, song, groups));
    sequence = 0;
    return quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 1, sequence, true);
}

int main(void)
{
    quality_follow_view_t view;
    uint16_t g;
    uint8_t k;

    // 1) 开局一步到位，立刻给出第一组该点的键。
    assert(open_song(40, 1));
    assert(quality_follow_view(&follow, &view));
    assert(view.waiting && !view.finished);
    assert(view.group_index == 0 && view.group_count == 40);
    assert(view.lit_count == 1 && view.total == 1 && !view.truncated);
    assert(view.lit[0] == song[0].pitches[0]);

    // 2) 手还按在琴上不许开：否则第一组会被上一次的按住状态直接判成按齐。
    compose(8, 1);
    assert(quality_follow_init(&follow, store, CAPACITY, 0, 0));
    assert(quality_follow_load(&follow, song, 8));
    assert(!quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 1, 0, false));
    assert(quality_follow_view(&follow, &view));
    assert(!view.waiting);

    // 3) 六音与十音双手和弦完整点亮不截断（上限提升至 16 键与 PRACTICE_MAX_GROUP_KEYS 对齐）。
    assert(open_song(4, 6));
    assert(quality_follow_view(&follow, &view));
    assert(view.total == 6);
    assert(view.lit_count == 6);
    assert(!view.truncated);
    for (k = 0; k < view.lit_count; k++) assert(view.lit[k] == song[0].pitches[k]);
    assert(open_song(4, 10));
    assert(quality_follow_view(&follow, &view));
    assert(view.total == 10 && view.lit_count == 10 && !view.truncated);

    // 4) 弹完整首：逐组按齐推进，最后 finished 且不再 waiting。
    assert(open_song(30, 1));
    for (g = 0; g < 30; g++)
    {
        assert(quality_follow_view(&follow, &view));
        if (!view.waiting) break;
        assert(view.group_index == g);
        feed(song[g].pitches[0], true);
        feed(song[g].pitches[0], false);
        quality_follow_tick(&follow, clock_us, clock_us + LEASE_US);
    }
    assert(quality_follow_view(&follow, &view));
    assert(view.finished && !view.waiting);
    assert(view.group_index == 30);
    // 弹完之后不该再点任何跟弹灯。
    assert(view.lit_count == 0 && view.total == 0);

    // 5) 租约过期即暂停，且暂停后视图不再给目标——灯必须灭。
    assert(open_song(8, 1));
    quality_follow_tick(&follow, clock_us + LEASE_US + 1, clock_us + LEASE_US + 1);
    assert(quality_follow_view(&follow, &view));
    assert(!view.waiting && !view.finished);
    assert(view.lit_count == 0);

    // 6) 暂停后继续按键不能自行复活。
    {
        uint8_t target = song[0].pitches[0];
        feed(target, true);
        assert(quality_follow_view(&follow, &view));
        assert(!view.waiting);
        assert(view.group_index == 0);
    }

    // 7) 换曲：正在等待时也能换，换完从第 0 组重新开始。
    assert(open_song(12, 1));
    assert(quality_follow_view(&follow, &view));
    assert(view.waiting && view.group_count == 12);
    compose(5, 2);
    assert(quality_follow_load(&follow, song, 5));
    assert(quality_follow_view(&follow, &view));
    assert(!view.waiting);                 // 换曲会先停，必须重新 begin
    sequence = 0;
    assert(quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 2, sequence, true));
    assert(quality_follow_view(&follow, &view));
    assert(view.waiting && view.group_count == 5 && view.group_index == 0);
    assert(view.lit_count == 2);

    // 8) 按错只是被数一笔，推进完全不受影响。
    {
        uint8_t target;
        assert(open_song(6, 1));
        assert(quality_follow_view(&follow, &view));
        target = view.lit[0];
        assert(view.wrong_in_group == 0 && view.wrong_total == 0);

        feed((uint8_t)(target + 1 <= 108 ? target + 1 : target - 1), true);   // 按错一个
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_in_group == 1 && view.wrong_total == 1);
        assert(view.group_index == 0 && view.waiting);      // 按错不推进，也不判死

        feed((uint8_t)(target + 1 <= 108 ? target + 1 : target - 1), false);  // 松手不算错
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_in_group == 1 && view.wrong_total == 1);

        feed(target, true);                                  // 再按对，照样要过
        feed(target, false);
        quality_follow_tick(&follow, clock_us, clock_us + LEASE_US);
        assert(quality_follow_view(&follow, &view));
        assert(view.group_index == 1 && view.waiting);
    }

    // 9) 换组之后本组计数归零，累计的不归零。
    {
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_in_group == 0 && view.wrong_total == 1);
        feed(21, true);                                      // 这一组肯定不要 A0
        feed(21, false);
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_in_group == 1 && view.wrong_total == 2);
    }

    // 10) 暂停之后不再数：那时候按什么都不该算进这一轮。
    {
        quality_follow_tick(&follow, clock_us + LEASE_US + 1, clock_us + LEASE_US + 1);
        assert(quality_follow_view(&follow, &view));
        assert(!view.waiting);
        feed(21, true);
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_total == 2);
    }

    // 11) 重新开局：上一轮的错音不算到这一轮头上。
    {
        assert(open_song(4, 1));
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_in_group == 0 && view.wrong_total == 0);
    }

    // 12) 弹到一半再开一次跟弹，要从第一组重来——"从头再来"就靠这条。
    //     0.1.32 装机固件的 follow_start() 每次都先 quality_follow_load()，
    //     所以再发一次 follow 模式就等于重来；这里钉住适配层这一半。
    {
        assert(open_song(6, 1));
        for (g = 0; g < 3; g++)
        {
            assert(quality_follow_view(&follow, &view));
            assert(view.group_index == g && view.waiting);
            for (k = 0; k < view.lit_count; k++) feed(view.lit[k], true);
            for (k = 0; k < view.lit_count; k++) feed(view.lit[k], false);
            quality_follow_tick(&follow, clock_us, clock_us + LEASE_US);
        }
        assert(quality_follow_view(&follow, &view));
        assert(view.group_index == 3);
        feed(21, true);                                      // 蹭一个错音，看重来后归零
        feed(21, false);
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_total >= 1);

        // 再来一次：同一 USB 连接、真实非零序号，不重造输入纪元。
        assert(quality_follow_load(&follow, song, 6));
        assert(sequence > 0);
        assert(quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 1, sequence, true));
        assert(quality_follow_view(&follow, &view));
        assert(view.group_index == 0 && view.waiting);
        assert(view.wrong_in_group == 0 && view.wrong_total == 0);
    }

    // 13) 手还按在琴上时开不了局——"从头再来"也一样，要先松手。
    {
        assert(open_song(4, 1));
        assert(quality_follow_view(&follow, &view));
        feed(view.lit[0], true);                             // 按住不放
        assert(quality_follow_load(&follow, song, 4));
        assert(!quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 3, sequence, false));
    }

    // 14) 首次加入已运行的 USB 流，必须 adopt 当前非零序号。
    {
        compose(4, 1);
        assert(quality_follow_init(&follow, store, CAPACITY, 0, 0));
        assert(quality_follow_load(&follow, song, 4));
        sequence = 57;
        assert(quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 1, sequence, true));
        assert(follow.session.input.sequence == sequence);
        assert(feed(song[0].pitches[0], true) == PRACTICE_INPUT_APPLIED);
        assert(quality_follow_view(&follow, &view) && view.group_index == 1);
        assert(quality_follow_load(&follow, song, 4));
        assert(!quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 1, sequence - 1, true));
        assert(!quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 0, sequence, true));
        assert(quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 1, sequence, true));
    }

    // 15) 其他通道/线缆以及重复旧序号不增加错音，下一条正常事件仍能推进。
    {
        practice_input_event_t event = {0};
        assert(open_song(4, 1));
        event.input_epoch = 1;
        event.message.type = MIDI_EVENT_NOTE_ON;
        event.message.note = 21;
        event.message.value = 80;
        event.message.channel = 1;
        event.sequence = ++sequence;
        event.device_time_us = ++clock_us;
        assert(quality_follow_input(&follow, &event) == PRACTICE_INPUT_APPLIED);
        event.message.channel = 0;
        event.message.cable = 1;
        event.sequence = ++sequence;
        event.device_time_us = ++clock_us;
        assert(quality_follow_input(&follow, &event) == PRACTICE_INPUT_APPLIED);
        event.message.cable = 0;
        assert(quality_follow_input(&follow, &event) == PRACTICE_INPUT_STALE);
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_total == 0 && view.wrong_in_group == 0);
        assert(feed(21, true) == PRACTICE_INPUT_APPLIED);
        assert(feed(song[0].pitches[0], true) == PRACTICE_INPUT_APPLIED);
        assert(quality_follow_view(&follow, &view));
        assert(view.group_index == 1 && view.wrong_in_group == 0 && view.wrong_total == 1);
        // 上一组旧的错音重传不能污染新组。
        assert(quality_follow_input(&follow, &event) == PRACTICE_INPUT_STALE);
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_in_group == 0 && view.wrong_total == 1);
        assert(feed(22, true) == PRACTICE_INPUT_APPLIED);
        assert(quality_follow_view(&follow, &view));
        assert(view.wrong_in_group == 1 && view.wrong_total == 2);
    }

    // 16) 输入异常和租约超时的那一下也不计错；不是等下次 tick 才排除。
    {
        practice_input_event_t event = {0};
        unsigned fault;
        for (fault = 0; fault < 5; fault++)
        {
            assert(open_song(4, 1));
            event.input_epoch = 1;
            event.sequence = 1;
            event.device_time_us = clock_us + 1;
            event.message.type = MIDI_EVENT_NOTE_ON;
            event.message.note = 21;
            event.message.value = 80;
            if (fault == 0) event.sequence = 2;             // gap
            if (fault == 1) event.input_epoch = 2;          // future epoch
            if (fault == 2) event.message.value = 128;      // invalid payload
            if (fault == 3) event.device_time_us = clock_us + LEASE_US;
            if (fault == 4) event.device_time_us = clock_us - 1;
            assert(quality_follow_input(&follow, &event) == PRACTICE_INPUT_INTERRUPTED);
            assert(quality_follow_view(&follow, &view));
            assert(!view.waiting && view.lit_count == 0 && view.wrong_total == 0);
        }
    }

    // 17) 从暂停的旧曲目复制到同址缓冲，再加载仍保留完整目标。
    {
        assert(open_song(4, 1));
        practice_session_pause(&follow.session, PRACTICE_PAUSE_USER);
        compose(3, 2);
        memcpy(store, song, 3 * sizeof(*store));
        assert(quality_follow_load(&follow, store, 3));
        assert(quality_follow_begin(&follow, clock_us, clock_us + LEASE_US, 1, sequence, true));
        assert(quality_follow_view(&follow, &view));
        assert(view.group_count == 3 && view.total == 2);
        assert(view.lit[0] == song[0].pitches[0] && view.lit[1] == song[0].pitches[1]);
    }

    // 18) 中段跳转 (follow_begin_from)：按 original_score_us 定位到目标组，超尾拒绝不破坏原态。
    {
        compose(10, 1);
        assert(quality_follow_init(&follow, store, CAPACITY, 0, 0));
        assert(quality_follow_load(&follow, song, 10));
        sequence = 0;
        // 越过最后一组的微秒偏移必须被拒绝，且不会启动跟弹。
        assert(!quality_follow_begin_from(&follow, song[9].original_score_us + 1ULL,
                                          clock_us, clock_us + LEASE_US, 1, sequence, true));
        assert(quality_follow_view(&follow, &view));
        assert(!view.waiting && view.group_index == 0);
        // 精准对齐或落在组间偏移 -> 跳过第 0..4 组，直接从第 5 组开始并可弹到结束。
        assert(quality_follow_begin_from(&follow, song[5].original_score_us - 10ULL,
                                          clock_us, clock_us + LEASE_US, 1, sequence, true));
        assert(quality_follow_view(&follow, &view));
        assert(view.waiting && view.group_index == 5 && view.group_count == 10);
        assert(view.lit[0] == song[5].pitches[0]);
        for (g = 5; g < 10; g++)
        {
            assert(quality_follow_view(&follow, &view));
            assert(view.waiting && view.group_index == g);
            assert(feed(song[g].pitches[0], true) == PRACTICE_INPUT_APPLIED);
            if (g + 1 < 10) assert(feed(song[g].pitches[0], false) == PRACTICE_INPUT_APPLIED);
            else (void)feed(song[g].pitches[0], false);
        }
        assert(quality_follow_view(&follow, &view));
        assert(!view.waiting && view.finished && view.group_index == 10);
    }

    printf("quality follow adapter: 18/18 passed\n");
    return 0;
}
