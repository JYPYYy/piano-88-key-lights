// 设备侧的质检网络租约：服务器授予的截止时间，加上一段"链路抖动宽限"。
//
// 为什么要宽限：同步超时（status=-4，单次约两秒，重建连接时更久）是成串出现的。
// 只按服务器给的 3 秒截止时间走，两次超时就把租约耗光，会话掉成"中断"，
// 排着的命令没被取走就过期——从人的角度看就是"点了没反应、一堆 bug"。
//
// 规则：
// - 成功同步（200）以服务器回的 lease_ms 为准，并记下这次联系的发出时间；
//   lease_ms=0 立即撤销（浏览器走了、会话结束，链路通畅时照旧在一个同步周期内熄灯）。
// - 只要没被撤销，有效截止时间 = max(服务器截止时间, 上一次成功联系 + 宽限)。
//   宽限从"上一次成功联系"算，不从"失败返回"算：请求还挂在路上时租约也不会先掉。
// - 瞬态失败（传输错误、408、429、5xx）不续租、也不撤销；明确拒绝（其他状态码）立即撤销。
// - 链路彻底断掉时，最迟在上一次成功联系后 QUALITY_NETWORK_GRACE_US 熄灯。
#ifndef PIANO_QUALITY_NETWORK_LEASE_H
#define PIANO_QUALITY_NETWORK_LEASE_H
#include <stdbool.h>
#include <stdint.h>

// 与服务器 LINK_GRACE_S 一致。一次超时约 2.2s + 0.5s 间隔：10s 撑得住连续三次超时
// （成功联系后 0.5 + 3 x 2.7 = 8.6s），链路真断时最多多亮 10s。
// 允许编译时覆盖，仅供主机回归做"去掉宽限就该红"的反证。
#ifndef QUALITY_NETWORK_GRACE_US
#define QUALITY_NETWORK_GRACE_US 10000000ULL
#endif

typedef struct
{
    uint64_t until_us;    // 服务器给的截止时间；0 表示没有租约
    uint64_t contact_us;  // 授予这份租约的那次成功同步的发出时间
} quality_network_lease_t;

static inline bool quality_network_transient(int status)
{
    return status <= 0 || status == 408 || status == 429 || (status >= 500 && status <= 599);
}

static inline void quality_network_revoke(quality_network_lease_t *lease)
{
    lease->until_us = 0;
    lease->contact_us = 0;
}

// 有效截止时间；没有租约时为 0。
static inline uint64_t quality_network_deadline(const quality_network_lease_t *lease)
{
    uint64_t grace;

    if (lease->until_us == 0) return 0;
    grace = lease->contact_us <= UINT64_MAX - QUALITY_NETWORK_GRACE_US ?
            lease->contact_us + QUALITY_NETWORK_GRACE_US : UINT64_MAX;
    return grace > lease->until_us ? grace : lease->until_us;
}

// 服务器成功回复：租约完全以这次回复为准，从请求发出时刻计时（保守）。
static inline void quality_network_grant(quality_network_lease_t *lease, uint64_t request_at,
                                         uint32_t lease_ms)
{
    if (lease_ms == 0 || request_at > UINT64_MAX - (uint64_t)lease_ms * 1000ULL)
    {
        quality_network_revoke(lease);
        return;
    }
    lease->until_us = request_at + (uint64_t)lease_ms * 1000ULL;
    lease->contact_us = request_at;
}

// 同步失败：瞬态失败保持原样（宽限自然到期），其余一律撤销。
static inline void quality_network_failure(quality_network_lease_t *lease, uint64_t now, int status)
{
    if (!quality_network_transient(status) || now >= quality_network_deadline(lease))
        quality_network_revoke(lease);
}

static inline uint32_t quality_network_remaining_ms(const quality_network_lease_t *lease, uint64_t now)
{
    uint64_t deadline = quality_network_deadline(lease);
    uint64_t remaining;

    if (deadline <= now) return 0;
    remaining = (deadline - now) / 1000ULL;
    return remaining > UINT32_MAX ? UINT32_MAX : (uint32_t)remaining;
}
#endif
