#include "piano_input.h"
#include "midi_host_input.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#ifdef CONFIG_PIANO_WUYA_BENCH
#include "practice_controller.h"
#include "wuya_bench_targets.h"
#include "freertos/queue.h"
// 放 PSRAM 的练习曲目容量。一组 32 字节，3000 组约 96KB，够一首完整曲子。
#define PRACTICE_SONG_GROUPS 3000
static practice_controller_t s_practice;
static QueueHandle_t s_requests;
static uint64_t s_load;
#endif
#ifdef CONFIG_PIANO_INPUT_LIGHT_ECHO
#include "piano_lights.h"
#include "piano_calibration.h"
#include "esp_heap_caps.h"
#include "ota_update.h"
static bool s_light_ready;
static bool s_light_dirty;
static bool s_light_fault;
#ifdef CONFIG_PIANO_LIGHT_HIGH_FIRST
#define PIANO_HIGH_FIRST true
#else
#define PIANO_HIGH_FIRST false
#endif
#endif
#ifdef CONFIG_PIANO_QUALITY_CHECK
#include "quality_check.h"
#include "quality_link.h"
#include "piano_live_events.h"
#include "quality_follow.h"
#include "practice_score.h"
// 跟弹视图能报几个键，就必须正好等于固定定位一次能点几个键：
// 少了会漏报点不出来的音，多了会声称点亮了实际点不了的键。
_Static_assert(QUALITY_FOLLOW_MAX_LIT == QUALITY_LOCATE_MAX_TARGETS,
               "follow view width must match what locate can light");
static piano_live_events_t s_quality_live;
// 灯动画刷新间隔；扫描最快 250ms 一步，20fps 足够且不霸占 RMT。
#define QUALITY_REFRESH_US 50000ULL
static quality_check_t s_quality;
static uint8_t s_quality_frame[QUALITY_FRAME_BYTES];
static uint64_t s_quality_shown;
static uint64_t s_quality_input_at; // 本轮首个实际按键变化，成功输出后清除。
static uint64_t s_quality_metrics_at;
static uint64_t s_quality_command;   // 已执行过的服务器命令编号，重复下发只执行一次
static bool s_quality_command_accepted;
static char s_quality_command_session[QUALITY_LINK_SESSION_MAX];
static char s_quality_active_session[QUALITY_LINK_SESSION_MAX];
static uint64_t s_quality_request;   // 本机自增的请求序号，不采用服务器编号
static quality_follow_t s_follow;
static practice_target_group_t *s_follow_groups;  // PSRAM：判定引擎自己那一份曲子
static uint8_t s_follow_lit[QUALITY_FOLLOW_MAX_LIT];
static uint8_t s_follow_lit_count;
static uint16_t s_follow_index;      // 上一次报上去的组号，用来判断要不要重报
static bool s_follow_active;
#endif

static const char *TAG = "piano_input";
static midi_host_input_t s_host;
static bool s_started;
static bool s_held[128];
static uint32_t s_on;
static uint32_t s_off;
static uint32_t s_pedal;
static uint32_t s_other;
static int s_last_note = -1;
static int s_last_velocity;
static bool s_down;
static int16_t s_live_pedals[3] = {-1, -1, -1};

#ifdef CONFIG_PIANO_QUALITY_CHECK
// 只撤销跟弹自己的目标；切到定位、常亮等模式后不动新模式的灯。
static void follow_stop(void)
{
    s_follow_active = false;
    if (s_follow_groups != NULL)
        practice_session_pause(&s_follow.session, PRACTICE_PAUSE_USER);
    if (s_quality.mode == QUALITY_FOLLOW)
    {
        quality_check_follow_targets(&s_quality, NULL, 0, s_quality.follow_index,
                                     s_quality.follow_total, 0);
        s_light_dirty = true;
    }
    s_follow_lit_count = 0;
}

// 开始跟弹：先把下载好的曲子整份交给判定引擎，再进跟弹模式。
// 曲子没取全、手还按在琴上、缓冲没分配，都如实拒绝，不假装开了——
// 开局时若有键按着，第一组会被上一次的按住状态直接判成按齐。
static bool follow_start(uint64_t now, uint8_t level, uint64_t start_score_us)
{
    unsigned key;
    uint16_t count;

    if (s_follow_groups == NULL)
    {
        ESP_LOGW(TAG, "!!! 跟弹开不了：没有判定缓冲");
        return false;
    }
    // 下载副本直接落到引擎独占缓冲；写入前必须先停掉旧曲目。
    follow_stop();
    if (!practice_score_copy(s_follow_groups, PRACTICE_SCORE_MAX_GROUPS, &count))
    {
        ESP_LOGW(TAG, "!!! 跟弹开不了：曲目未就绪或正在更新");
        return false;
    }
    // practice_session_load 使用 memmove，允许校验并载入同一块缓冲。
    if (!quality_follow_load(&s_follow, s_follow_groups, count))
    {
        ESP_LOGW(TAG, "!!! 跟弹载入作废：曲目目标不合法");
        return false;
    }
    for (key = 21; key <= 108; key++)
    {
        // 质检开场会清统计，真实持键不能从刚清零的质检结果推断。
        if (s_held[key])
        {
            ESP_LOGW(TAG, "!!! 跟弹开不了：还有键按着，松开后再开");
            return false;
        }
    }
    if (!quality_follow_begin_from(&s_follow, start_score_us, now, s_quality.lease_until,
                                   s_host.epoch, s_host.sequence, true))
    {
        ESP_LOGW(TAG, "!!! 跟弹开局被判定引擎拒绝");
        return false;
    }
    if (!quality_check_follow(&s_quality, s_quality_request, level, now))
    {
        return false;
    }
    s_follow_active = true;
    s_follow_lit_count = 0;
    s_follow_index = UINT16_MAX;   // 逼第一组一定下发一次
    ESP_LOGI(TAG, "+++ 跟弹开始 组数=%u 亮度=%u",
             (unsigned)s_follow.session.group_count, (unsigned)level);
    return true;
}

// 每轮把跟弹的进度翻译成该点亮的键。只有目标真的变了才下发，
// 否则每 50 毫秒重写一次同样的内容，白占出灯路径。
static void follow_advance(uint64_t now)
{
    quality_follow_view_t view;
    bool changed;
    uint8_t i;

    quality_follow_tick(&s_follow, now, s_quality.lease_until);
    if (!quality_follow_view(&s_follow, &view))
    {
        follow_stop();
        return;
    }
    quality_check_follow_counts(&s_quality, view.wrong_in_group, view.wrong_total);
    changed = view.lit_count != s_follow_lit_count || view.group_index != s_follow_index;
    for (i = 0; !changed && i < view.lit_count; i++)
    {
        changed = view.lit[i] != s_follow_lit[i];
    }
    if (!changed)
    {
        return;
    }
    if (!quality_check_follow_targets(&s_quality, view.lit, view.lit_count,
                                      view.group_index, view.group_count, view.total))
    {
        follow_stop();
        return;
    }
    memcpy(s_follow_lit, view.lit, view.lit_count);
    s_follow_lit_count = view.lit_count;
    s_follow_index = view.group_index;
    s_light_dirty = true;
    if (view.finished)
    {
        ESP_LOGI(TAG, "+++ 跟弹整首弹完 组=%u", (unsigned)view.group_count);
        s_follow_active = false;
    }
    else if (!view.waiting)
    {
        follow_stop();
    }
    else if (view.group_index % 50 == 0)
    {
        // 一首一千多组，不能每组一行；每 50 组报一次，够看出在推进。
        ESP_LOGI(TAG, "+++ 跟弹进度 %u/%u 亮=%u",
                 (unsigned)view.group_index, (unsigned)view.group_count,
                 (unsigned)view.lit_count);
    }
    if (view.truncated)
    {
        ESP_LOGW(TAG, "跟弹第 %u 组有 %u 个音，只点得出 %u 个",
                 (unsigned)view.group_index, (unsigned)view.total, (unsigned)view.lit_count);
    }
}
#endif

static bool input_connected(void *context, uint64_t epoch)
{
    (void)context;
    s_live_pedals[0] = s_live_pedals[1] = s_live_pedals[2] = -1;
#ifdef CONFIG_PIANO_WUYA_BENCH
    if (s_load == UINT64_MAX) return false;
    if (!practice_session_load(&s_practice.session, ++s_load, wuya_bench_targets, WUYA_BENCH_GROUP_COUNT) ||
        !practice_session_begin_input_epoch(&s_practice.session, epoch)) return false;
    ESP_LOGI(TAG, "practice loaded=%" PRIu64 " groups=%u; manual release confirmation required",
             s_load, (unsigned)WUYA_BENCH_GROUP_COUNT);
#endif
    ESP_LOGI(TAG, "MIDI connected epoch=%" PRIu64 " interface=%u endpoint=0x%02x packet=%u",
             epoch, s_host.endpoint.interface_number, s_host.endpoint.endpoint_address,
             s_host.endpoint.max_packet_size);
    return true;
}

static bool input_event(void *context, const practice_input_event_t *event)
{
    const midi_packet_event_t *message = &event->message;
    (void)context;
#ifdef CONFIG_PIANO_INPUT_LIGHT_ECHO
    s_light_dirty = true;
#endif
#ifdef CONFIG_PIANO_WUYA_BENCH
    if (!practice_controller_input(&s_practice, event)) return false;
#endif
#ifdef CONFIG_PIANO_QUALITY_CHECK
    // 质检自己做时间与租约门控；一场结束不影响这里的基本输入统计。
    quality_check_input(&s_quality, event, (uint64_t)esp_timer_get_time());
    // USB poll 会在本轮命令处理前回调，异常门控必须也在输入入口生效。
    if (s_follow_active)
    {
        if (!s_quality.active || s_quality.mode != QUALITY_FOLLOW ||
            !s_host.announced || s_light_fault || ota_update_busy() ||
            quality_link_lease_ms() == 0)
            follow_stop();
        else if (quality_follow_input(&s_follow, event) == PRACTICE_INPUT_INTERRUPTED)
            follow_stop();
    }
#endif
    if (message->cable != CONFIG_PIANO_INPUT_CABLE || message->channel != CONFIG_PIANO_INPUT_CHANNEL)
    {
        s_other++;
        return true;
    }
    if (message->type == MIDI_EVENT_SUSTAIN || message->type == MIDI_EVENT_SOSTENUTO ||
        message->type == MIDI_EVENT_SOFT)
    {
        s_live_pedals[message->type == MIDI_EVENT_SUSTAIN ? 0 :
                      message->type == MIDI_EVENT_SOSTENUTO ? 1 : 2] = message->value;
    }
    if (message->type == MIDI_EVENT_SUSTAIN)
    {
        s_down = message->value >= 64;
        s_pedal++;
    }
    else if (message->type == MIDI_EVENT_NOTE_ON || message->type == MIDI_EVENT_NOTE_OFF)
    {
#ifdef CONFIG_PIANO_QUALITY_CHECK
        if (s_quality.active && s_held[message->note] !=
            (message->type == MIDI_EVENT_NOTE_ON && message->value != 0) && !s_quality_input_at)
            s_quality_input_at = (uint64_t)esp_timer_get_time();
#endif
        s_held[message->note] = message->type == MIDI_EVENT_NOTE_ON && message->value != 0;
        if (s_held[message->note]) s_on++;
        else s_off++;
        s_last_note = message->note;
        s_last_velocity = message->value;
#ifdef CONFIG_PIANO_QUALITY_CHECK
        if (s_quality.active)
            piano_live_note(&s_quality_live, message->note,
                            s_held[message->note] ? message->value : 0,
                            (uint64_t)esp_timer_get_time());
#endif
    }
    return true;
}

static void input_interrupted(void *context)
{
    unsigned i;
    (void)context;
    for (i = 0; i < 128; i++) s_held[i] = false;
    s_down = false;
    s_live_pedals[0] = s_live_pedals[1] = s_live_pedals[2] = -1;
#ifdef CONFIG_PIANO_WUYA_BENCH
    practice_session_pause(&s_practice.session, PRACTICE_PAUSE_DISCONNECTED);
#endif
#ifdef CONFIG_PIANO_QUALITY_CHECK
    // 断开时历史质检证据保留，实时持键与事件必须作废。
    piano_live_reset(&s_quality_live, false);
    follow_stop();
    quality_check_stop(&s_quality, true);
#endif
#ifdef CONFIG_PIANO_INPUT_LIGHT_ECHO
    s_light_dirty = true;
#endif
    ESP_LOGW(TAG, "MIDI input interrupted; release baseline invalid");
}

static void input_task(void *arg)
{
    midi_host_input_ops_t ops = {NULL, input_connected, input_event, input_interrupted};
    esp_err_t err;
    esp_err_t previous = ESP_OK;
    int64_t report_at = 0;
    unsigned held;
    unsigned i;
#ifdef CONFIG_PIANO_WUYA_BENCH
    piano_practice_request_t request;
    practice_status_snapshot_t snapshot;
    static bool targets[128];
    bool accepted;
    uint64_t now;
    practice_session_init(&s_practice.session, CONFIG_PIANO_INPUT_CABLE, CONFIG_PIANO_INPUT_CHANNEL);
    // 曲目缓冲放 PSRAM：内置只有 256 组，装不下一整首。3000 组约 96KB，
    // PSRAM 有 2MB 富余；分配不到就沿用内置存储，行为和原来一样。
    {
        practice_target_group_t *store = heap_caps_malloc(
            PRACTICE_SONG_GROUPS * sizeof(*store), MALLOC_CAP_SPIRAM);
        if (store != NULL &&
            practice_session_set_storage(&s_practice.session, store, PRACTICE_SONG_GROUPS))
        {
            ESP_LOGI(TAG, "+++ 练习曲目缓冲 %u 组（PSRAM %u 字节）",
                     (unsigned)PRACTICE_SONG_GROUPS,
                     (unsigned)(PRACTICE_SONG_GROUPS * sizeof(*store)));
        }
        else
        {
            if (store != NULL) heap_caps_free(store);
            ESP_LOGW(TAG, "!!! PSRAM 取不到曲目缓冲，沿用内置 %u 组",
                     (unsigned)PRACTICE_MAX_GROUPS);
        }
    }
#endif
#ifdef CONFIG_PIANO_QUALITY_CHECK
    quality_link_command_t quality_command;
    bool quality_accepted;
    bool quality_blocked;
    bool quality_lights;
    bool quality_has_command;
    uint32_t quality_lease_ms;
    uint64_t quality_now;
    uint64_t quality_submit_at;
    piano_lights_metrics_t quality_metrics;
    quality_check_init(&s_quality);
    // 两份缓冲各归各的：一份归下载（practice_score），一份归判定引擎。
    // 载入是整份拷贝，正好把"下载随时可能改写"和"判定要的一份不能变"隔开。
    s_follow_groups = heap_caps_malloc(PRACTICE_SCORE_MAX_GROUPS * sizeof(*s_follow_groups),
                                       MALLOC_CAP_SPIRAM);
    if (s_follow_groups != NULL &&
        quality_follow_init(&s_follow, s_follow_groups, PRACTICE_SCORE_MAX_GROUPS,
                            CONFIG_PIANO_INPUT_CABLE, CONFIG_PIANO_INPUT_CHANNEL))
    {
        ESP_LOGI(TAG, "+++ 跟弹就绪，判定缓冲 %u 组（PSRAM %u 字节）",
                 (unsigned)PRACTICE_SCORE_MAX_GROUPS,
                 (unsigned)(PRACTICE_SCORE_MAX_GROUPS * sizeof(*s_follow_groups)));
    }
    else
    {
        if (s_follow_groups != NULL) heap_caps_free(s_follow_groups);
        s_follow_groups = NULL;
        ESP_LOGW(TAG, "!!! 跟弹缓冲分配失败，本次启动不提供跟弹");
    }
#endif
    (void)arg;
#ifdef CONFIG_PIANO_INPUT_LIGHT_ECHO
    piano_calibration_load();
    s_light_ready = piano_lights_start(PIANO_HIGH_FIRST ?
        PIANO_LIGHT_HIGH_FIRST : PIANO_LIGHT_LOW_FIRST) == ESP_OK;
    ESP_LOGI(TAG, "MIDI light echo ready=%d LEDs=176 high_first=%d", s_light_ready,
             (int)PIANO_HIGH_FIRST);
#endif
    err = midi_host_input_start(&s_host, &ops);
    if (err != ESP_OK)
    {
        ESP_LOGE(TAG, "MIDI host start failed err=%d", err);
        while (s_host.installed)
        {
            midi_host_input_poll(&s_host);
            midi_host_input_stop(&s_host);
            vTaskDelay(pdMS_TO_TICKS(10));
        }
        vTaskDelete(NULL);
        return;
    }
    ESP_LOGI(TAG, "MIDI host ready; awaiting piano; cable=%d channel=%d; no practice auto-start",
             CONFIG_PIANO_INPUT_CABLE, CONFIG_PIANO_INPUT_CHANNEL);
    for (;;)
    {
        err = midi_host_input_poll(&s_host);
        if (err != ESP_OK && err != ESP_ERR_NOT_FINISHED && err != previous)
            ESP_LOGW(TAG, "MIDI host error=%d", err);
        previous = err;
#ifdef CONFIG_PIANO_QUALITY_CHECK
        if (err != ESP_OK && err != ESP_ERR_NOT_FINISHED)
        {
            follow_stop();
            quality_check_stop(&s_quality, true);
            s_light_dirty = true;
        }
#endif
#ifdef CONFIG_PIANO_WUYA_BENCH
        now = (uint64_t)esp_timer_get_time();
        practice_session_tick(&s_practice.session, now);
        if (ota_update_busy() || s_light_fault)
            practice_controller_pause(&s_practice);
        if (xQueueReceive(s_requests, &request, 0) == pdTRUE)
        {
            accepted = false;
            if (!request.confirm_released)
            {
                practice_controller_pause(&s_practice);
                accepted = true;
            }
            else if (now < request.deadline_us && !ota_update_busy() && s_light_ready && !s_light_fault)
            {
                accepted = practice_controller_start(&s_practice, request.request_id,
                    request.load_id, request.input_epoch, request.sequence, now, now + 120000000ULL);
            }
            ESP_LOGI(TAG, "practice request=%" PRIu64 " accepted=%d", request.request_id, accepted);
            s_light_dirty = true;
        }
        memset(targets, 0, sizeof(targets));
        if (practice_session_get_status(&s_practice.session, &snapshot))
        {
            for (i = 0; i < snapshot.target_count; i++) targets[snapshot.target_pitches[i]] = true;
            if (snapshot.clear_practice_outputs) s_light_dirty = true;
        }
#endif
#ifdef CONFIG_PIANO_QUALITY_CHECK
        quality_now = (uint64_t)esp_timer_get_time();
        if (s_quality.active && (s_light_fault || ota_update_busy() || !s_host.announced))
        {
            follow_stop();
            quality_check_stop(&s_quality, true);
            s_light_dirty = true;
        }
        quality_check_tick(&s_quality, quality_now);
        quality_has_command = quality_link_take(&quality_command, &quality_lease_ms);
        if (quality_lease_ms > 0)
        {
            quality_check_renew(&s_quality, quality_now);
        }
        else if (s_quality.active && !(s_quality.local_test && s_quality.stop_at) &&
                 !(quality_has_command && quality_command.action == QUALITY_LINK_STOP))
        {
            // 服务器侧租约没了就整场结束，不靠浏览器再发一条停止。
            ESP_LOGW(TAG, "!!! 质检中断 reason=network_lease_expired command=%" PRIu64,
                     s_quality_command);
            follow_stop();
            quality_check_stop(&s_quality, true);
            s_light_dirty = true;
        }
        if (s_follow_active && (!s_quality.active || s_quality.mode != QUALITY_FOLLOW ||
            !s_host.announced || s_light_fault || ota_update_busy() || quality_lease_ms == 0))
            follow_stop();
        if (quality_has_command)
        {
            quality_accepted = quality_command.id == s_quality_command &&
                strcmp(quality_command.session_id, s_quality_command_session) == 0 &&
                s_quality_command_accepted;
            if (quality_command.id > s_quality_command || quality_command.action == QUALITY_LINK_STOP)
            {
                if (quality_command.id > s_quality_command) s_quality_command = quality_command.id;
                snprintf(s_quality_command_session, sizeof(s_quality_command_session), "%s", quality_command.session_id);
                quality_accepted = false;
                if (s_quality_request != UINT64_MAX) s_quality_request++;
                if (quality_command.action == QUALITY_LINK_START)
                {
                    // 输入纪元和序号取本机 USB 主机的当前值，不用服务器回传的旧值。
                    if (s_light_fault && s_light_ready && piano_lights_clear() == ESP_OK)
                        s_light_fault = false;
                    quality_accepted = s_light_ready && !s_light_fault && !ota_update_busy() &&
                        quality_lease_ms > 0 && quality_now < quality_command.deadline_us &&
                        s_host.announced &&
                        quality_check_start_local(&s_quality, s_quality_request, s_host.epoch,
                                            s_host.sequence, quality_now, CONFIG_PIANO_INPUT_CABLE,
                                            CONFIG_PIANO_INPUT_CHANNEL, PIANO_HIGH_FIRST,
                                            quality_command.local_test);
                    if (quality_accepted)
                    {
                        piano_live_reset(&s_quality_live, true);
                        // Held before start has no known attack time: seed state without inventing an On.
                        for (i = 0; i < 88; i++) s_quality_live.held[i] = s_held[i + 21];
                        snprintf(s_quality_active_session, sizeof(s_quality_active_session), "%s", quality_command.session_id);
                    }
                }
                else if (quality_command.action == QUALITY_LINK_BRIGHTNESS)
                {
                    quality_accepted = strcmp(s_quality_active_session, quality_command.session_id) == 0 &&
                        quality_lease_ms > 0 && quality_now < quality_command.deadline_us &&
                        s_host.announced && s_light_ready && !s_light_fault && !ota_update_busy() &&
                        quality_check_brightness(&s_quality, s_quality_request,
                                                 quality_command.brightness, quality_now);
                }
                else if (quality_command.action == QUALITY_LINK_CALIBRATION_PREVIEW ||
                         quality_command.action == QUALITY_LINK_CALIBRATION_RESTORE)
                {
                    quality_accepted = s_quality.active && s_quality.local_test &&
                        strcmp(s_quality_active_session, quality_command.session_id) == 0 &&
                        quality_lease_ms > 0 && quality_now < quality_command.deadline_us &&
                        s_host.announced && !s_light_fault && !ota_update_busy();
                    if (quality_accepted && quality_command.action == QUALITY_LINK_CALIBRATION_PREVIEW)
                        quality_accepted = s_quality.mode == QUALITY_LOCATE &&
                            piano_calibration_preview(&quality_command.calibration);
                    else if (quality_accepted)
                        piano_calibration_preview_end();
                }
                else if (quality_command.action == QUALITY_LINK_CALIBRATE)
                {
                    quality_accepted = s_quality.active &&
                        strcmp(s_quality_active_session, quality_command.session_id) == 0 &&
                        quality_lease_ms > 0 && quality_now < quality_command.deadline_us &&
                        !s_light_fault && !ota_update_busy() &&
                        piano_calibration_apply(&quality_command.calibration);
                }
                else if (quality_command.action == QUALITY_LINK_MODE)
                {
                    uint8_t cmd_level = quality_command.color[0];
                    if (quality_command.color[1] > cmd_level) cmd_level = quality_command.color[1];
                    if (quality_command.color[2] > cmd_level) cmd_level = quality_command.color[2];
                    quality_accepted = strcmp(s_quality_active_session, quality_command.session_id) == 0 &&
                        quality_lease_ms > 0 && quality_now < quality_command.deadline_us &&
                        s_host.announced && s_light_ready && !s_light_fault && !ota_update_busy() &&
                        (quality_command.mode == QUALITY_LOCATE ?
                         quality_check_locate(&s_quality, s_quality_request, quality_command.target_notes,
                                              quality_command.target_count, cmd_level, quality_now) :
                         quality_command.mode == QUALITY_FOLLOW ?
                         follow_start(quality_now, cmd_level, quality_command.follow_start_us) :
                         quality_check_command(&s_quality, s_quality_request,
                                               quality_command.mode, quality_command.color, quality_now));
                }
                else
                {
                    follow_stop();
                    quality_check_stop(&s_quality, false);
                    quality_accepted = true;
                }
                // 校准不切模式；拒绝跟弹只清它自己的旧目标，不误灭定位等模式。
                if ((quality_command.action == QUALITY_LINK_MODE &&
                     quality_command.mode == QUALITY_FOLLOW && !quality_accepted) ||
                    (quality_accepted && quality_command.action != QUALITY_LINK_CALIBRATE &&
                     quality_command.action != QUALITY_LINK_BRIGHTNESS &&
                     !(quality_command.action == QUALITY_LINK_MODE &&
                       quality_command.mode == QUALITY_FOLLOW)))
                    follow_stop();
                s_quality_command_accepted = quality_accepted;
                ESP_LOGI(TAG, "+++ 质检命令 id=%" PRIu64 " action=%d accepted=%d",
                         quality_command.id, (int)quality_command.action, quality_accepted);
                s_light_dirty = true;
            }
            quality_link_ack(quality_command.id, quality_accepted);
        }
        if (!s_quality.active || !s_quality.local_test || s_quality.mode != QUALITY_LOCATE)
            piano_calibration_preview_end();
        s_quality.calibration_preview = piano_calibration_preview_active();
        // 先完成本轮停止/租约/切模式，再允许跟弹刷新目标。
        if (s_follow_active) follow_advance(quality_now);
        if (s_light_ready)
        {
            quality_blocked = s_light_fault || ota_update_busy() || !s_host.announced;
            quality_lights = !quality_blocked && quality_check_lights_running(&s_quality, quality_now);
            err = ESP_OK;
            if (quality_lights && (s_light_dirty || quality_now - s_quality_shown >= QUALITY_REFRESH_US))
            {
                quality_check_frame(&s_quality, quality_now, s_quality_frame);
                quality_submit_at = (uint64_t)esp_timer_get_time();
                err = piano_lights_show_frame(s_quality_frame);
                if (err == ESP_OK)
                {
                    // 同机事件到出灯调用的耗时，不含 RMT 完成或光学响应。
                    if (s_quality_input_at && quality_submit_at >= s_quality_input_at)
                    {
                        s_quality.input_to_submit_last_us = quality_submit_at - s_quality_input_at;
                        if (s_quality.input_to_submit_last_us > s_quality.input_to_submit_max_us)
                            s_quality.input_to_submit_max_us = s_quality.input_to_submit_last_us;
                        s_quality_input_at = 0;
                    }
                    s_quality.actual_brightness = 0;
                    for (i = 0; i < QUALITY_FRAME_BYTES; i++)
                        if (s_quality_frame[i] > s_quality.actual_brightness)
                            s_quality.actual_brightness = s_quality_frame[i];
                }
                s_quality_shown = quality_now;
                s_light_dirty = false;
            }
            else if (!quality_lights && (s_light_dirty || s_quality_shown != 0))
            {
                err = piano_lights_clear();
                if (err == ESP_OK) s_quality.actual_brightness = 0;
                s_quality_shown = 0;
                s_light_dirty = false;
            }
            if (err != ESP_OK && !s_light_fault)
                ESP_LOGE(TAG, "!!! 质检灯输出失败=%d；停止出灯并改走清灯", err);
            if (err != ESP_OK) s_light_fault = true;
            if (s_light_fault)
            {
                follow_stop();
                quality_check_stop(&s_quality, true);
                piano_calibration_preview_end();
                s_quality.calibration_preview = false;
                // 输出失败不能留下上一组；清灯成功后自动恢复可用，不永久锁死到断电。
                if (piano_lights_clear() == ESP_OK)
                {
                    s_quality.actual_brightness = 0;
                    s_light_fault = false;
                    s_quality_shown = 0;
                    s_light_dirty = false;
                }
                else
                {
                    s_light_dirty = true;
                }
            }
        }
        if (!s_quality.active) s_quality_input_at = 0;
        if (quality_now >= s_quality_metrics_at)
        {
            piano_lights_get_metrics(&quality_metrics);
            s_quality.rmt_last_us = quality_metrics.last_submit_to_complete_us;
            s_quality.rmt_max_us = quality_metrics.max_submit_to_complete_us;
            s_quality.rmt_failures = quality_metrics.failure_count;
            s_quality.rmt_skipped = quality_metrics.skipped_frame_count;
            s_quality_metrics_at = quality_now + 500000ULL;
        }
        if (!s_quality.active && s_quality_live.connected)
            piano_live_reset(&s_quality_live, false);
        quality_link_publish(&s_quality, s_light_fault, s_host.announced,
                             s_host.epoch, s_host.sequence, s_live_pedals, &s_quality_live);
#elif defined(CONFIG_PIANO_INPUT_LIGHT_ECHO)
        if (s_light_ready && (s_light_dirty || s_light_fault || ota_update_busy()))
        {
            err = (s_light_fault || ota_update_busy() || !s_host.announced) ?
                piano_lights_clear() :
#ifdef CONFIG_PIANO_WUYA_BENCH
                piano_lights_show(targets, false);
#else
                piano_lights_show(s_held, s_down);
#endif
            if (err != ESP_OK && !s_light_fault)
                ESP_LOGE(TAG, "MIDI light output failed=%d; disabling echo and retrying clear", err);
            s_light_fault = (err != ESP_OK);
            s_light_dirty = false;
        }
#endif
        if (esp_timer_get_time() >= report_at)
        {
            static uint32_t s_prev_on = UINT32_MAX, s_prev_off = UINT32_MAX, s_prev_pedal = UINT32_MAX;
            static bool s_prev_conn = false, s_prev_active = false;
            static int64_t s_force_report_at = 0;
            int64_t now_report = esp_timer_get_time();
            bool changed_state = (s_on != s_prev_on || s_off != s_prev_off || s_pedal != s_prev_pedal ||
                                  s_host.announced != s_prev_conn
#ifdef CONFIG_PIANO_QUALITY_CHECK
                                  || s_quality.active != s_prev_active
#endif
                                  || now_report >= s_force_report_at);
            if (changed_state)
            {
                s_prev_on = s_on;
                s_prev_off = s_off;
                s_prev_pedal = s_pedal;
                s_prev_conn = s_host.announced;
#ifdef CONFIG_PIANO_QUALITY_CHECK
                s_prev_active = s_quality.active;
#endif
                s_force_report_at = now_report + 60000000LL;
                held = 0;
                for (i = 0; i < 128; i++) held += s_held[i];
                ESP_LOGI(TAG, "MIDI input connected=%d on=%" PRIu32 " off=%" PRIu32
                         " pedal_events=%" PRIu32 " pedal=%d held=%u last=%d velocity=%d other=%" PRIu32,
                         s_host.announced, s_on, s_off, s_pedal, s_down, held,
                         s_last_note, s_last_velocity, s_other);
#ifdef CONFIG_PIANO_QUALITY_CHECK
                for (i = 0, held = 0; i < QUALITY_KEYS; i++) held += s_quality.keys[i].complete;
                ESP_LOGI(TAG, "[state] 质检 active=%d 中断=%d 完整按放=%u/88 最多同时=%" PRIu32
                         " 模式=%s 租约=%" PRIu32 "ms",
                         s_quality.active, s_quality.interrupted, held, s_quality.max_held,
                         quality_mode_name(s_quality.mode), quality_link_lease_ms());
#endif
#ifdef CONFIG_PIANO_WUYA_BENCH
                if (practice_session_get_status(&s_practice.session, &snapshot))
                    ESP_LOGI(TAG, "practice state=%d group=%u/%u load=%" PRIu64 " epoch=%" PRIu64
                             " seq=%" PRIu64 " request_floor=%" PRIu64,
                             snapshot.state, snapshot.group_index, snapshot.group_count, s_load,
                             snapshot.input_epoch, snapshot.consumed_input_sequence, s_practice.last_request);
#endif
            }
            report_at = now_report + 5000000;
        }
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}

esp_err_t piano_input_practice_request(const piano_practice_request_t *request)
{
#ifdef CONFIG_PIANO_WUYA_BENCH
    piano_practice_request_t queued;
    if (request == NULL || s_requests == NULL) return ESP_ERR_INVALID_STATE;
    queued = *request;
    queued.deadline_us = (uint64_t)esp_timer_get_time() + 2000000ULL;
    return xQueueSend(s_requests, &queued, 0) == pdTRUE ? ESP_OK : ESP_ERR_NO_MEM;
#else
    (void)request;
    return ESP_ERR_NOT_SUPPORTED;
#endif
}

esp_err_t piano_input_start(void)
{
    if (s_started) return ESP_ERR_INVALID_STATE;
#ifdef CONFIG_PIANO_WUYA_BENCH
    s_requests = xQueueCreate(4, sizeof(piano_practice_request_t));
    if (s_requests == NULL) return ESP_ERR_NO_MEM;
#endif
    if (xTaskCreate(input_task, "piano_input", 10240, NULL, 5, NULL) != pdPASS)
    {
#ifdef CONFIG_PIANO_WUYA_BENCH
        vQueueDelete(s_requests);
        s_requests = NULL;
#endif
        return ESP_ERR_NO_MEM;
    }
#ifdef CONFIG_PIANO_QUALITY_CHECK
    // 通道起不来只是没法远程质检，本地输入与灭灯逻辑照常。
    if (quality_link_start() != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 质检通道未启动，网页无法开始质检；本地输入不受影响");
    }
#endif
    s_started = true;
    return ESP_OK;
}
