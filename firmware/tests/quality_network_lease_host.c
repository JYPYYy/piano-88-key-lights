// 质检网络租约：一串同步超时（status=-4）不能把会话吃掉；链路真断或被拒时照样熄灯。
// 后半段把租约接到真实 quality_check 上，按输入任务的做法逐 10ms 续租/中断。
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "quality_network_lease.h"
#include "quality_check.h"

#define MS 1000ULL
#define S 1000000ULL

static void test_rules(void)
{
    quality_network_lease_t lease;
    int transient[] = {-4, -1, 0, 408, 429, 500, 502, 503, 504};
    int rejected[] = {401, 403, 404, 409, 422};
    unsigned i;

    // 成功回复：服务器截止时间 + 从请求发出算起的宽限。
    quality_network_grant(&lease, 10 * S, 3000);
    assert(lease.until_us == 13 * S && lease.contact_us == 10 * S);
    assert(quality_network_deadline(&lease) == 10 * S + QUALITY_NETWORK_GRACE_US);
    assert(quality_network_remaining_ms(&lease, 10 * S) == QUALITY_NETWORK_GRACE_US / MS);

    // 宽限只延长不缩短：服务器给得更长时以服务器为准。
    quality_network_grant(&lease, 10 * S, 3000);
    lease.until_us = 30 * S;
    assert(quality_network_deadline(&lease) == 30 * S);

    // 零租约、明确拒绝一律立即撤销，不给宽限。
    quality_network_grant(&lease, 10 * S, 0);
    assert(quality_network_deadline(&lease) == 0 && quality_network_remaining_ms(&lease, 10 * S) == 0);
    for (i = 0; i < sizeof(rejected) / sizeof(rejected[0]); i++)
    {
        quality_network_grant(&lease, 10 * S, 3000);
        quality_network_failure(&lease, 10 * S + 500 * MS, rejected[i]);
        assert(lease.until_us == 0 && quality_network_remaining_ms(&lease, 10 * S + 500 * MS) == 0);
    }

    // 瞬态失败在宽限内保持原样；宽限末尾（含边界）撤销。
    for (i = 0; i < sizeof(transient) / sizeof(transient[0]); i++)
    {
        quality_network_grant(&lease, 10 * S, 3000);
        quality_network_failure(&lease, 12 * S, transient[i]);
        assert(lease.until_us == 13 * S && quality_network_remaining_ms(&lease, 12 * S) == 8000);
        quality_network_failure(&lease, 19 * S + 999 * MS, transient[i]);
        assert(quality_network_remaining_ms(&lease, 19 * S + 999 * MS) == 1);
        quality_network_failure(&lease, 20 * S, transient[i]);
        assert(lease.until_us == 0);
    }

    // 没有租约时失败不会凭空生出租约。
    quality_network_revoke(&lease);
    quality_network_failure(&lease, 1 * S, -4);
    assert(quality_network_deadline(&lease) == 0);

    // 溢出边界不回绕。
    quality_network_grant(&lease, UINT64_MAX - 1000, 3000);
    assert(lease.until_us == 0);
    lease.until_us = UINT64_MAX - 1;
    lease.contact_us = UINT64_MAX - 10;
    assert(quality_network_deadline(&lease) == UINT64_MAX);
}

typedef struct
{
    int status;          // 200 表示成功并授予 3000ms
    uint64_t elapsed_us; // 这次请求花了多久
} sync_step_t;

// 模拟同步任务与输入任务：同步按 500ms 周期发出，每 10ms 输入任务取一次租约，
// 有租约就续 quality_check，没有就整场中断——与 piano_input.c 的逻辑一致。
// 返回会话是否一直活着；*lit_until 记下最后一个仍在出灯的时刻。
static bool run_link(const sync_step_t *steps, unsigned count, uint64_t *lit_until)
{
    quality_check_t check;
    quality_network_lease_t lease;
    uint64_t now = 1 * S, next_request, done_at, t;
    unsigned step;
    bool alive = true;
    const uint8_t color[3] = {4, 4, 4};

    quality_network_grant(&lease, now, 3000);
    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, now, 0, 0, true));
    assert(quality_check_command(&check, 2, QUALITY_SOLID, color, now));
    *lit_until = now;
    next_request = now + 500 * MS;
    for (step = 0; step < count; step++)
    {
        done_at = next_request + steps[step].elapsed_us;
        for (t = now; t < done_at; t += 10 * MS)
        {
            quality_check_tick(&check, t);
            if (quality_network_remaining_ms(&lease, t) > 0)
                quality_check_renew(&check, t);
            else if (check.active)
                quality_check_stop(&check, true);
            if (quality_check_lights_running(&check, t)) *lit_until = t;
            if (!check.active) alive = false;
        }
        now = done_at;
        if (steps[step].status == 200)
        {
            quality_network_grant(&lease, next_request, 3000);
            next_request = done_at + (steps[step].elapsed_us < 500 * MS ?
                                      500 * MS - steps[step].elapsed_us : 1 * MS);
        }
        else
        {
            quality_network_failure(&lease, done_at, steps[step].status);
            next_request = done_at + 500 * MS;
        }
    }
    return alive && check.active;
}

static void test_burst_through_real_session(void)
{
    uint64_t lit;
    // 0913 夜实测的形状：成串两秒级超时（2.2s 是质检同步的复用连接超时），中间恢复一下又来。
    // 旧规则（只认服务器的 3s）第二次超时就中断。
    const sync_step_t burst[] = {
        {200, 80 * MS}, {-4, 2200 * MS}, {-4, 2200 * MS}, {-4, 2200 * MS},
        {200, 90 * MS}, {200, 70 * MS}, {-4, 2200 * MS}, {-4, 2200 * MS}, {-4, 2200 * MS},
        {200, 60 * MS}, {200, 60 * MS}};
    // 超时后重建连接走长超时（约 5 秒），挂在路上的请求也不能先把租约耗光。
    const sync_step_t slow[] = {{200, 80 * MS}, {-4, 5000 * MS}, {200, 100 * MS}, {200, 80 * MS}};
    // 弱信号（-77 dBm）复用连接 3.4s 超时与 3.4s 慢成功抖动：均落在 10s 宽限内不中断会话。
    const sync_step_t burst_3400[] = {
        {200, 80 * MS}, {-4, 3400 * MS}, {-4, 3400 * MS},
        {200, 90 * MS}, {-4, 3400 * MS}, {200, 70 * MS}};
    const sync_step_t slow_reused_ok[] = {{200, 80 * MS}, {200, 3400 * MS}, {200, 80 * MS}};
    // 链路真断：最迟在最后一次成功联系后宽限末尾熄灯并中断。
    const sync_step_t outage[] = {
        {200, 80 * MS}, {-4, 2200 * MS}, {-4, 2200 * MS}, {-4, 2200 * MS},
        {-4, 2200 * MS}, {-4, 2200 * MS}, {-4, 2200 * MS}, {200, 80 * MS}};
    // 服务器明确拒绝（比如 422）：立即中断，不等宽限。
    const sync_step_t reject[] = {{200, 80 * MS}, {422, 50 * MS}, {200, 80 * MS}};

    assert(run_link(burst, sizeof(burst) / sizeof(burst[0]), &lit));
    assert(run_link(slow, sizeof(slow) / sizeof(slow[0]), &lit));
    assert(run_link(burst_3400, sizeof(burst_3400) / sizeof(burst_3400[0]), &lit));
    assert(run_link(slow_reused_ok, sizeof(slow_reused_ok) / sizeof(slow_reused_ok[0]), &lit));

    assert(!run_link(outage, sizeof(outage) / sizeof(outage[0]), &lit));
    // 最后一次成功同步在 1.5s 发出，灯在 1.5s + 宽限之前熄灭，不会一直亮下去。
    assert(lit < 1 * S + 500 * MS + QUALITY_NETWORK_GRACE_US);
    assert(lit >= 1 * S + 500 * MS + QUALITY_NETWORK_GRACE_US - 20 * MS);

    assert(!run_link(reject, sizeof(reject) / sizeof(reject[0]), &lit));
    assert(lit < 2 * S + 200 * MS);
}

int main(void)
{
    test_rules();
    test_burst_through_real_session();
    puts("network lease: burst of sync timeouts keeps the session, slow in-flight request keeps it, "
         "sustained outage ends it within grace, rejection ends it at once: PASS");
    return 0;
}
