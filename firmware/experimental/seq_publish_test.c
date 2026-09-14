// 主机回归：一个写者若干读者的交接。
//
// 单线程按真实调用顺序驱动，外加一轮真正的多线程压测：读者要么读到一份完整的
// 内容，要么自己发现读废了——绝不能读到半新半旧还以为是好的。
#include <assert.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "seq_publish.h"

#define WORDS 4096

static seq_publish_t state;
static unsigned shared[WORDS];       // 冒充那块 96KB 曲目缓冲
static volatile int stop_writer;
static unsigned torn_accepted;       // 读者接受了一份自相矛盾的内容，必须始终为 0
static unsigned good_reads;
static unsigned retried_reads;

// 写者：整块填成同一个值，所以"自相矛盾"一眼可辨。
static void *writer(void *unused)
{
    unsigned round = 100;
    size_t i;
    (void)unused;
    while (!stop_writer)
    {
        seq_publish_begin(&state);
        for (i = 0; i < WORDS; i++)
        {
            shared[i] = round;
        }
        seq_publish_commit(&state);
        round++;
        // 真实节奏是"偶尔下载一次"，不是连续不断地改写。写者不留空隙的话，
        // 读者每次都读废——那量的是用例的节奏，不是交接本身。
        usleep(300);
    }
    return NULL;
}

static void *reader(void *unused)
{
    unsigned copy[WORDS];
    unsigned token;
    size_t i;
    int spins;
    (void)unused;
    for (spins = 0; spins < 4000; spins++)
    {
        usleep(50);
        if (!seq_publish_snapshot(&state, &token))
        {
            continue;                       // 正在改写，这一轮不读
        }
        memcpy(copy, shared, sizeof(copy));
        if (!seq_publish_valid(&state, token))
        {
            __atomic_add_fetch(&retried_reads, 1, __ATOMIC_RELAXED);
            continue;                       // 读到一半被改了，作废
        }
        for (i = 1; i < WORDS; i++)
        {
            if (copy[i] != copy[0])
            {
                __atomic_add_fetch(&torn_accepted, 1, __ATOMIC_RELAXED);
                break;
            }
        }
        __atomic_add_fetch(&good_reads, 1, __ATOMIC_RELAXED);
    }
    return NULL;
}

int main(void)
{
    unsigned token, second;
    pthread_t w, r1, r2;
    int i;

    // 1) 初始状态可读，版本号是偶数。
    memset(&state, 0, sizeof(state));
    assert(!seq_publish_writing(&state));
    assert(seq_publish_snapshot(&state, &token));
    assert(seq_publish_valid(&state, token));

    // 2) 改写期间不给读版本，读者据此根本不去碰缓冲。
    seq_publish_begin(&state);
    assert(seq_publish_writing(&state));
    assert(!seq_publish_snapshot(&state, &second));
    seq_publish_commit(&state);
    assert(!seq_publish_writing(&state));

    // 3) 读之前取的版本，在中间发生过一轮改写后必须失效。
    assert(seq_publish_snapshot(&state, &token));
    seq_publish_begin(&state);
    seq_publish_commit(&state);
    assert(!seq_publish_valid(&state, token));
    assert(seq_publish_snapshot(&state, &second) && second != token);
    assert(seq_publish_valid(&state, second));

    // 4) 失败的改写同样要 commit，版本照样前进：读者只需要知道内容变过。
    assert(seq_publish_snapshot(&state, &token));
    seq_publish_begin(&state);
    seq_publish_commit(&state);          // 这一轮当作下载失败
    assert(!seq_publish_valid(&state, token));

    // 5) 连着开两次改写只算一次，commit 之后仍回到偶数。
    seq_publish_begin(&state);
    seq_publish_begin(&state);
    assert(seq_publish_writing(&state));
    seq_publish_commit(&state);
    assert(!seq_publish_writing(&state) && seq_publish_snapshot(&state, &token));

    // 6) 空指针不崩，也不假装成功。
    assert(!seq_publish_snapshot(NULL, &token));
    assert(!seq_publish_snapshot(&state, NULL));
    assert(!seq_publish_valid(NULL, 0));
    assert(!seq_publish_writing(NULL));
    seq_publish_begin(NULL);
    seq_publish_commit(NULL);

    // 7) 真并发：两个读者一个写者，读者接受的每一份都必须自洽。
    memset(&state, 0, sizeof(state));
    for (i = 0; i < WORDS; i++) shared[i] = 1;
    stop_writer = 0;
    assert(pthread_create(&w, NULL, writer, NULL) == 0);
    assert(pthread_create(&r1, NULL, reader, NULL) == 0);
    assert(pthread_create(&r2, NULL, reader, NULL) == 0);
    pthread_join(r1, NULL);
    pthread_join(r2, NULL);
    stop_writer = 1;
    pthread_join(w, NULL);
    assert(torn_accepted == 0);
    // 读者必须真的读成过，否则这一条只是证明了"什么都没读"。
    assert(good_reads > 100);
    printf("seq publish: 7/7 passed (good=%u retried=%u torn=%u)\n",
           good_reads, retried_reads, torn_accepted);
    return 0;
}
