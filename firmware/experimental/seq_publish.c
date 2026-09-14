#include "seq_publish.h"

#include <stdatomic.h>
#include <stddef.h>

// 版本号本身按原子量读写，并在两侧加屏障：缓冲的写入不能被重排到"开始改写"之前，
// 读出的内容也不能被重排到"取版本"之前。双核上这一点不能靠 volatile 兜住。
static atomic_uint *cell(seq_publish_t *state)
{
    return (atomic_uint *)&state->generation;
}

void seq_publish_begin(seq_publish_t *state)
{
    unsigned current;

    if (state == NULL)
    {
        return;
    }
    current = atomic_load_explicit(cell(state), memory_order_relaxed);
    atomic_store_explicit(cell(state), current | 1u, memory_order_relaxed);
    atomic_thread_fence(memory_order_release);
}

void seq_publish_commit(seq_publish_t *state)
{
    unsigned current;

    if (state == NULL)
    {
        return;
    }
    current = atomic_load_explicit(cell(state), memory_order_relaxed);
    // 无论这一轮改写成功与否都前进一格：读者只需要知道"内容变过"。
    atomic_store_explicit(cell(state), (current | 1u) + 1u, memory_order_release);
}

bool seq_publish_snapshot(seq_publish_t *state, unsigned *token)
{
    unsigned current;

    if (state == NULL || token == NULL)
    {
        return false;
    }
    current = atomic_load_explicit(cell(state), memory_order_acquire);
    if (current & 1u)
    {
        return false;
    }
    *token = current;
    return true;
}

bool seq_publish_valid(seq_publish_t *state, unsigned token)
{
    if (state == NULL)
    {
        return false;
    }
    atomic_thread_fence(memory_order_acquire);
    return atomic_load_explicit(cell(state), memory_order_relaxed) == token;
}

bool seq_publish_writing(const seq_publish_t *state)
{
    return state != NULL && (state->generation & 1u) != 0;
}
