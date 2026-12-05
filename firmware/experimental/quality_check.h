#ifndef PIANO_QUALITY_CHECK_H
#define PIANO_QUALITY_CHECK_H

#include <stdbool.h>
#include <stdint.h>
#include "practice_input_sequence.h"

#define QUALITY_KEYS 88
#define QUALITY_LEDS 176
#define QUALITY_FRAME_BYTES (QUALITY_LEDS * 3)
#define QUALITY_MAX_LEVEL 12
// 固定定位一次最多点几个键。四个够覆盖常见和弦；再多灯带会连成一片，
// 看不出是哪几个键。最少一个。
#define QUALITY_LOCATE_MAX_TARGETS 16
// 一组和弦最多几个音。灯只点得出 QUALITY_LOCATE_MAX_TARGETS 个，其余如实报出来，
// 页面才能说"这一组 6 个音，灯上只看得到 4 个"。与服务端 notes 上限一致。
#define QUALITY_FOLLOW_MAX_GROUP_NOTES 16
#define QUALITY_LEASE_US 3000000ULL
#define QUALITY_LOCAL_TEST_US 60000000ULL
#define QUALITY_BREATH_PERIOD_US 4000000ULL
#define QUALITY_SCAN_STEP_US 250000ULL
#define QUALITY_RANDOM_STEP_US 500000ULL

typedef enum
{
    QUALITY_OFF,
    QUALITY_ECHO,
    QUALITY_SOLID,
    QUALITY_SCAN,
    QUALITY_RANDOM,
    QUALITY_KEY_SCAN,
    QUALITY_RANDOM_COLOR,
    QUALITY_LOCATE,
    QUALITY_FOLLOW,     // 目标由设备按曲子推进，渲染与固定定位一致
    QUALITY_BREATH
} quality_mode_t;

// 一个键或一个踏板的观测结果。messages 是收到的消息条数，
// presses/releases 只记真实的按下与松开跳变，连续同向消息不重复计。
typedef struct
{
    bool held;
    bool pressed;
    bool complete;
    uint8_t value;
    uint32_t presses;
    uint32_t releases;
    uint32_t messages;
} quality_control_t;

typedef struct
{
    bool active;
    bool interrupted;
    quality_mode_t mode;
    uint8_t color[3];
    uint8_t cable;
    uint8_t channel;
    uint64_t last_request;
    uint64_t lease_until;
    uint64_t stop_at;       // 本地测试 start 执行后的绝对期限；参数更新不续时。
    uint64_t last_tick;
    uint32_t random_seed;
    uint32_t max_held;
    practice_input_sequence_t input;
    quality_control_t keys[QUALITY_KEYS];
    quality_control_t pedals[3];
    uint64_t light_until;  // 保留结构兼容，恒为0；期限统一由 lease_until/stop_at 管。
    bool high_first;       // 灯带 DIN 从高音端 C8 起，与 piano_light_frame 的方向一致
    uint8_t target_count;
    uint8_t target_notes[QUALITY_LOCATE_MAX_TARGETS];
    uint16_t follow_index;   // 跟弹弹到第几组；等于 follow_total 表示整首弹完
    uint16_t follow_total;   // 全曲组数；0 表示没在跟弹或还没载入曲子
    uint8_t follow_notes;    // 这一组实际有几个音，可能多于灯点得出的数量
    uint16_t follow_wrong;       // 当前这一组按错几次，换组归零
    uint16_t follow_wrong_total; // 本次跟弹累计按错几次
    bool local_test;       // 仅本次启动显式选择；不保存到持久配置。
    uint8_t brightness;    // 独立输出亮度，修改不重启模式或跟弹。
    uint8_t actual_brightness; // 输入 owner 最近成功提交帧的最大通道值，非光学测量。
    bool calibration_preview;
    bool disambiguate_colors; // 开启后定位/跟弹/回显按 4cm 亚像素聚焦 + 相邻白键 5 色区分 + 八度微光刻度渲染
    uint64_t rmt_last_us;
    uint64_t rmt_max_us;
    uint32_t rmt_failures;
    uint32_t rmt_skipped;
    uint64_t input_to_submit_last_us;
    uint64_t input_to_submit_max_us;
} quality_check_t;

bool quality_check_start_local(quality_check_t *check, uint64_t request, uint64_t epoch,
                               uint64_t sequence, uint64_t now, uint8_t cable,
                               uint8_t channel, bool high_first, bool local_test);
bool quality_check_brightness(quality_check_t *check, uint64_t request, uint8_t level,
                              uint64_t now);

void quality_check_init(quality_check_t *check);
// epoch/sequence 必须取自本机输入 owner 的同一份快照，不能用服务器回传的旧值。
bool quality_check_start(quality_check_t *check, uint64_t request, uint64_t epoch,
                         uint64_t sequence, uint64_t now, uint8_t cable, uint8_t channel,
                         bool high_first);
bool quality_check_command(quality_check_t *check, uint64_t request, quality_mode_t mode,
                           const uint8_t color[3], uint64_t now);
bool quality_check_locate(quality_check_t *check, uint64_t request, const uint8_t *notes,
                          unsigned count, uint8_t level, uint64_t now);
bool quality_check_renew(quality_check_t *check, uint64_t now);
void quality_check_stop(quality_check_t *check, bool interrupted);
// 先按 owner 的当前时间做时间与租约门控，再消费输入事件。
bool quality_check_input(quality_check_t *check, const practice_input_event_t *event, uint64_t now);
void quality_check_tick(quality_check_t *check, uint64_t now);
void quality_check_frame(const quality_check_t *check, uint64_t now,
                         uint8_t frame[QUALITY_FRAME_BYTES]);
// 灯命令是否还在运行窗口内；整场质检未结束也可能已经到点灭灯。
bool quality_check_lights_running(const quality_check_t *check, uint64_t now);
const char *quality_mode_name(quality_mode_t mode);
// 服务器下发的模式名转枚举；不认识的名字按全灭处理，绝不猜成点亮。
quality_mode_t quality_mode_from_name(const char *name);

// 进入跟弹。和固定定位一样需要一个非零亮度；开局不点任何键，
// 第一组由调用方随后用 quality_check_follow_targets 给出。
bool quality_check_follow(quality_check_t *check, uint64_t request, uint8_t level,
                         uint64_t now);

// 跟弹推进到下一组时更新该点亮的键。只在跟弹模式下有效，不改变模式，
// 也不占用请求序号——推进一组不是一条浏览器命令。count 允许为 0（该灭）。
bool quality_check_follow_targets(quality_check_t *check, const uint8_t *notes,
                                  unsigned count, uint16_t index, uint16_t total,
                                  uint8_t group_notes);

// 更新按错的次数。单独一个入口是因为按错不会改变该点亮的键，
// 目标那条路径不会被调用，而人要立刻看到数字。只存数，不做任何判定。
bool quality_check_follow_counts(quality_check_t *check, uint16_t wrong,
                                 uint16_t wrong_total);

#endif
