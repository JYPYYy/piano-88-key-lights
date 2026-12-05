#ifndef PIANO_PRACTICE_SCORE_H
#define PIANO_PRACTICE_SCORE_H

// 曲目下载：把服务器指派给这台琴的谱子取回来，放进 PSRAM。
//
// 曲子在音乐服务里，设备只经自己的鉴权通道取（cloud_client 那一条）。
// 心跳会捎回当前指派的 score_id；和手里那首不同才值得重取，否则既不空轮询
// 也不白下载。解码与拼接在 practice_score_page（有主机回归），本模块只管
// PSRAM 缓冲、何时重取、以及一页一页把它取完。
//
// 下载与输入复制互斥使用同一块 96KB。只尝试一次所有权，不等待、不自旋：
// 下载期间输入立即返回失败；输入复制期间下载留到 cloud 下一轮重试。

#include <stdbool.h>
#include <stdint.h>

#include "practice_score_page.h"

// 一次能装下的最大组数。一组 32 字节，3000 组约 96KB，够一首完整曲子；
// 服务端 practice_api.py 的 DEVICE_MAX_GROUPS 必须与此一致，超了在那边就拒。
#define PRACTICE_SCORE_MAX_GROUPS 3000

// 以下三个写入口仅由同一个 cloud 任务串行调用，不支持其他任务并行指派。
// 心跳带回了指派。score_id_hex 为 64 位十六进制；与手里那首不同即安排重取。
void practice_score_note_assignment(const char *score_id_hex, uint16_t group_count,
                                    uint16_t page_count);

// 心跳没带指派：主人还没选曲子，或音乐服务暂时取不到摘要。
// 手里那首照旧留着——取不到摘要不是"曲子没了"。
void practice_score_note_none(void);

// cloud 任务每轮调一次。需要重取且时机合适时才真的发请求。
void practice_score_round(const char *token);

// 是否存在待拉取且已到重试时间的新曲目指派（供 cloud 任务在心跳间隔内即时唤醒拉谱）。
bool practice_score_needs_round(void);

// 输入任务唯一读入口。destination 是调用方独占缓冲，capacity 以组为单位。
// 成功时复制整首且 *count 为组数；忙、无谱、容量不足、空指针均返回 false。
// count 非空时失败置零；失败后不得使用 destination（可能已复制但新指派使其失效）。
// 调用方不能将 count 与 destination 重叠；无需再取裸指针或核对版本。
// 已知新指派不匹配旧谱时拒绝复制；note_none 本身不使已就绪的旧谱失效。
bool practice_score_copy(practice_target_group_t *destination, uint16_t capacity,
                         uint16_t *count);

#endif
