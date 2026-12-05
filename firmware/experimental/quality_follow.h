#ifndef PIANO_QUALITY_FOLLOW_H
#define PIANO_QUALITY_FOLLOW_H

// 质检路径驱动跟弹的适配层。
//
// 判定引擎仍然是 practice_session：和弦分组、按齐推进、租约过期暂停都在它里面，
// 已有主机回归。本模块只做两件事：
//   1) 把 practice_session 那套开局顺序收成一个 begin()，质检路径不必记七步调用；
//   2) 把"当前该点亮哪几个键"翻译成固定定位能表达的形式。
//
// 为什么不解除 Kconfig 里质检与台架的互斥：那会让两套子系统抢灯和输入的所有权。
// 让质检路径持有一切、把判定引擎当库用，所有权始终只有一个。
//
// 本模块不碰灯、不发网络、不分配内存；曲目缓冲由调用方注入（设备侧来自 PSRAM）。

#include "practice_session.h"
#include "practice_session_storage.h"

// 固定定位一次最多点几个键。必须与 quality_check.h 的 QUALITY_LOCATE_MAX_TARGETS 一致；
// 这里不 include 它，是为了让本模块的主机回归不必牵入灯带与映射。接线处负责校验一致。
#define QUALITY_FOLLOW_MAX_LIT 16

typedef struct
{
    practice_session_t session;
    uint64_t load_id;        // 每次载入严格递增，引擎据此拒绝陈旧载入
    uint64_t control_epoch;  // 每次开局严格递增
    // 按错的次数。只是计数，对推进零影响——按错本来就不阻塞。
    uint16_t wrong_in_group; // 当前这一组按错几次，换组归零
    uint16_t wrong_total;    // 本次跟弹累计按错几次
    uint16_t counted_group;  // 上一次数到的组号，用来发现换组
} quality_follow_t;

// 这一刻该点亮什么、进度到哪。和弦音数可能超过灯能点的数量，如实分开报。
typedef struct
{
    uint8_t lit[QUALITY_FOLLOW_MAX_LIT];
    uint8_t lit_count;
    uint8_t total;           // 这一组实际有几个音
    bool truncated;          // total > lit_count，有音点不出来
    uint16_t group_index;
    uint16_t group_count;
    uint16_t wrong_in_group; // 当前这一组按错几次
    uint16_t wrong_total;    // 本次跟弹累计按错几次
    bool waiting;            // 正在等这一组被按齐
    bool finished;           // 整首弹完
} quality_follow_view_t;

// 注入曲目缓冲并初始化。buffer 生命周期由调用方负责，必须长于本结构。
bool quality_follow_init(quality_follow_t *follow, practice_target_group_t *buffer,
                         uint16_t capacity, uint8_t cable, uint8_t channel);

// 载入一首曲子的目标组。可反复载入新曲；载入会先停掉当前跟弹。
bool quality_follow_load(quality_follow_t *follow, const practice_target_group_t *groups,
                         uint16_t count);

// 开始跟弹。all_released 必须来自真实的 88 键物理状态，不能拿"没收到消息"当已松开。
// 任何一步不满足都返回 false 且不改变状态，调用方据此如实提示，不要重试硬闯。
bool quality_follow_begin(quality_follow_t *follow, uint64_t now_us, uint64_t lease_expires_us,
                          uint64_t input_epoch, uint64_t released_sequence, bool all_released);
bool quality_follow_begin_from(quality_follow_t *follow, uint64_t start_score_us,
                               uint64_t now_us, uint64_t lease_expires_us,
                               uint64_t input_epoch, uint64_t released_sequence,
                               bool all_released);

// 每轮推进时钟并续租。租约过期会自动暂停，这是 3 秒失联保护，跟弹期间同样生效。
void quality_follow_tick(quality_follow_t *follow, uint64_t now_us, uint64_t lease_expires_us);

// 本地 MIDI 事件直接转给引擎。弹完之后的松手事件返回码不保证，但不会再推进组。
practice_input_result_t quality_follow_input(quality_follow_t *follow,
                                             const practice_input_event_t *event);

// 取当前视图。未开始或已暂停时 waiting 为 false，此时不应点任何跟弹灯。
bool quality_follow_view(const quality_follow_t *follow, quality_follow_view_t *out);

#endif
