// 质检短周期出站通道：把本机质检快照交给设备后端，取回浏览器下发的灯命令。
// 与心跳/OTA 分开跑，不借分钟级日志做实时状态；质检核心仍由输入任务独占。
#pragma once

#include "app_common.h"
#include "quality_check.h"
#include "piano_live_events.h"
#include "piano_key_geometry.h"

#ifdef __cplusplus
extern "C" {
#endif

#define QUALITY_LINK_SESSION_MAX 65

typedef enum
{
    QUALITY_LINK_START,
    QUALITY_LINK_STOP,
    QUALITY_LINK_MODE,
    QUALITY_LINK_CALIBRATE,
    QUALITY_LINK_BRIGHTNESS,
    QUALITY_LINK_CALIBRATION_PREVIEW,
    QUALITY_LINK_CALIBRATION_RESTORE
} quality_link_action_t;

typedef struct
{
    uint64_t id;                              // 服务器命令编号，仅用于回执
    quality_link_action_t action;
    quality_mode_t mode;
    uint8_t color[3];
    char session_id[QUALITY_LINK_SESSION_MAX];
    uint64_t deadline_us;                     // 本次请求发出时起算，不被迟到响应延长
    uint8_t target_count;
    uint8_t target_notes[QUALITY_LOCATE_MAX_TARGETS];
    piano_key_calibration_t calibration;
    bool local_test;
    uint8_t brightness;
    uint64_t follow_start_us;
} quality_link_command_t;

// 启动通道任务。未登记服务器或未配网时空转，不影响本地输入与灯。
esp_err_t quality_link_start(void);

// 输入 owner 每轮交出一份快照；只做一次结构体拷贝，网络请求在通道任务里发。
void quality_link_publish(const quality_check_t *check, bool light_fault, bool input_connected,
                          uint64_t epoch, uint64_t sequence, const int16_t pedals[3],
                          const piano_live_events_t *live);

// 输入 owner 交出事件环副本；不清空事件，允许服务器按 epoch/sequence 去重。
void quality_link_publish_events(const piano_live_events_t *live);

// 取一条待执行命令；没有返回 false。执行后必须回执，排队不等于已执行。
bool quality_link_take(quality_link_command_t *command, uint32_t *lease_ms);
void quality_link_ack(uint64_t id, bool executed);

// 服务器侧控制租约剩余毫秒。普通模式到零停机；已执行的本地测试用自身期限。
uint32_t quality_link_lease_ms(void);

// 质检通道连着失败了几次、上一次是什么状态码（0 表示当前没在失败），
// 以及从上电起累计失败几次。随心跳上报：通道死掉时设备日志可能还没传上来。
// 累计数不清零——通道自己抖一下就恢复的情况，只有它留得下痕迹。
void quality_link_sync_health(uint32_t *failures, int *last_status, uint32_t *total);

// 本次上电的标识，随快照上报，用于服务器识别设备重启。
const char *quality_link_boot_id(void);

#ifdef __cplusplus
}
#endif
