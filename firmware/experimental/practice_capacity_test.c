// 主机回归：练习曲目存储可注入，一整首曲子装得下。
//
// 一个和弦组 32 字节，原来固定 256 组（静态 8KB）。一首完整曲子通常 500–3000 组，
// 256 装不下。这里证明注入更大缓冲后能载入整首，且不注入时行为完全照旧。
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "practice_session.h"
#include "practice_session_storage.h"

#define WHOLE_SONG_GROUPS 3000

static practice_session_t session;
static practice_target_group_t big[WHOLE_SONG_GROUPS];
static practice_target_group_t score[WHOLE_SONG_GROUPS];

static void fill(uint16_t count)
{
    uint16_t i;
    for (i = 0; i < count; i++)
    {
        // 原谱时间必须严格递增，音高落在 21–108 内且组内不重复。
        score[i].original_score_us = (uint64_t)(i + 1) * 250000ULL;
        score[i].count = 1;
        score[i].pitches[0] = (uint8_t)(21 + (i % 88));
    }
}

int main(void)
{
    uint64_t load = 0;

    printf("一个和弦组 %zu 字节；%d 组 %zu 字节\n",
           sizeof(practice_target_group_t), WHOLE_SONG_GROUPS,
           sizeof(practice_target_group_t) * WHOLE_SONG_GROUPS);

    // 1) 不注入存储时，行为和原来一样：最多 256 组，多一组就拒收。
    assert(practice_session_init(&session, 0, 0));
    assert(session.capacity == PRACTICE_MAX_GROUPS);
    fill(PRACTICE_MAX_GROUPS);
    assert(practice_session_load(&session, ++load, score, PRACTICE_MAX_GROUPS));
    fill(PRACTICE_MAX_GROUPS + 1);
    assert(!practice_session_load(&session, ++load, score, PRACTICE_MAX_GROUPS + 1));

    // 2) 注入大缓冲后，一整首装得下。
    assert(practice_session_init(&session, 0, 0));
    assert(practice_session_set_storage(&session, big, WHOLE_SONG_GROUPS));
    assert(session.capacity == WHOLE_SONG_GROUPS);
    fill(WHOLE_SONG_GROUPS);
    load = 0;
    assert(practice_session_load(&session, ++load, score, WHOLE_SONG_GROUPS));
    assert(session.group_count == WHOLE_SONG_GROUPS);
    // 内容真的搬进了注入的缓冲，不是只记了个指针。
    assert(big[0].pitches[0] == score[0].pitches[0]);
    assert(big[WHOLE_SONG_GROUPS - 1].pitches[0] == score[WHOLE_SONG_GROUPS - 1].pitches[0]);

    // 3) 超过注入容量仍然拒收，不静默截断。
    assert(!practice_session_load(&session, ++load, score, WHOLE_SONG_GROUPS + 1));

    // 4) 换存储会丢弃已载入曲目：容量可能变小，不能假装旧内容还在。
    assert(practice_session_set_storage(&session, NULL, 0));
    assert(session.capacity == PRACTICE_MAX_GROUPS);
    assert(session.group_count == 0);
    assert(session.status.group_count == 0);

    // 5) 容量为 0 的注入必须拒绝，否则之后任何载入都会失败得莫名其妙。
    assert(!practice_session_set_storage(&session, big, 0));
    assert(session.capacity == PRACTICE_MAX_GROUPS);

    // 6) 正在等待按键时不许换存储：那会把脚下的曲目抽掉。
    assert(practice_session_init(&session, 0, 0));
    assert(practice_session_set_storage(&session, big, WHOLE_SONG_GROUPS));
    fill(8);
    load = 0;
    assert(practice_session_load(&session, ++load, score, 8));
    assert(practice_session_begin_input_epoch(&session, 1));
    if (practice_session_resume(&session, 1, 0))
    {
        assert(session.status.state == PRACTICE_WAITING);
        assert(!practice_session_set_storage(&session, NULL, 0));
        assert(session.capacity == WHOLE_SONG_GROUPS);   // 拒绝之后容量不能被改掉
    }

    printf("practice capacity: 6/6 passed\n");
    return 0;
}
