#ifndef PIANO_SEQ_PUBLISH_H
#define PIANO_SEQ_PUBLISH_H

// 一个写者、若干读者共享一大块缓冲时的交接。
//
// 曲目缓冲有 96KB，写者是 cloud 任务（下载），读者是输入任务（交给跟弹引擎）。
// 用互斥量的话，读者要么被下载整轮挡住几秒，要么写者得把锁按页放掉、读者读到
// 半新半旧的曲子。两个都不能接受。
//
// 这里用版本号前后对照：读之前取一次版本，读完再核对一次。对不上就说明读到一半
// 被改写了，这一份作废、下一轮重来。写者从不等待，读者也从不阻塞；代价是读者
// 偶尔白读一次——对"整首曲子载入一次"这种场合完全划得来。
//
// 版本号为奇数表示正在改写。只允许一个写者。

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct
{
    unsigned generation;   // 偶数=稳定，奇数=正在改写
} seq_publish_t;

// 开始改写。此后写入的内容对读者一律不算数，直到 commit。
void seq_publish_begin(seq_publish_t *state);

// 改写结束（成功失败都要调）。版本号回到偶数并前进一格。
void seq_publish_commit(seq_publish_t *state);

// 取一个读版本。正在改写时返回 false，此时不该去读缓冲。
bool seq_publish_snapshot(seq_publish_t *state, unsigned *token);

// 读完核对。返回 false 表示读的过程中内容被改过，这一份必须丢掉。
bool seq_publish_valid(seq_publish_t *state, unsigned token);

// 是否正在改写。只用于日志与诊断，不要拿它替代 snapshot/valid 这对调用。
bool seq_publish_writing(const seq_publish_t *state);

#ifdef __cplusplus
}
#endif

#endif
