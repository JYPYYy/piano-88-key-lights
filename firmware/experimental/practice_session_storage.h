#ifndef PIANO_PRACTICE_SESSION_STORAGE_H
#define PIANO_PRACTICE_SESSION_STORAGE_H

#include "practice_input_sequence.h"

// Experimental caller-owned storage. One selected cable/channel per session.
// Every normalized event in the epoch must still reach input(), including other sources.
struct practice_session
{
    practice_input_sequence_t input;
    practice_status_snapshot_t status;
    uint8_t cable;
    uint8_t channel;
    bool held[128];
    bool fresh[128];
    bool pedal;
    bool exhausted;
    // 默认存储。调用方没注入更大缓冲时就用它，行为与注入前完全一致。
    practice_target_group_t builtin_groups[PRACTICE_MAX_GROUPS];
    // 实际使用的存储与容量。init 后指向 builtin_groups，可由调用方换成更大的缓冲。
    practice_target_group_t *groups;
    uint16_t capacity;
    uint16_t group_count;
    uint16_t group_index;
    uint64_t load_id;
    uint64_t control_epoch;
    uint64_t lease_expires_us;
    bool clock_valid;
};

// Initialize once per owner lifetime, not on reconnect. No segment or lease is granted.
bool practice_session_init(practice_session_t *session, uint8_t cable, uint8_t channel);

// 换用调用方自己的曲目缓冲，容量随之改变。缓冲的生命周期由调用方负责，
// 必须长于 session。只能在暂停且未耗尽时调用；换存储会丢弃已载入的曲目，
// 因为旧内容未必装得进新容量。buffer 为 NULL 时退回内置数组。
bool practice_session_set_storage(practice_session_t *session,
                                  practice_target_group_t *buffer, uint16_t capacity);

#endif
