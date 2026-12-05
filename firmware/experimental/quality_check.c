#include "quality_check.h"
#include "piano_key_mapping.h"
#include <string.h>

static const char *const MODE_NAMES[] = {
    "off", "echo", "solid", "scan", "random", "key_scan", "random_color", "locate",
    "follow", "breath"
};

const char *quality_mode_name(quality_mode_t mode)
{
    if (mode < QUALITY_OFF || mode > QUALITY_BREATH)
    {
        return MODE_NAMES[QUALITY_OFF];
    }
    return MODE_NAMES[mode];
}

quality_mode_t quality_mode_from_name(const char *name)
{
    unsigned index;

    if (name == NULL)
    {
        return QUALITY_OFF;
    }
    for (index = 0; index < sizeof(MODE_NAMES) / sizeof(MODE_NAMES[0]); index++)
    {
        if (strcmp(name, MODE_NAMES[index]) == 0)
        {
            return (quality_mode_t)index;
        }
    }
    return QUALITY_OFF;
}

void quality_check_init(quality_check_t *check)
{
    memset(check, 0, sizeof(*check));
    check->disambiguate_colors = true;
}

void quality_check_stop(quality_check_t *check, bool interrupted)
{
    check->active = false;
    check->interrupted = check->interrupted || interrupted;
    check->mode = QUALITY_OFF;
    check->lease_until = 0;
    check->light_until = 0;
    practice_input_sequence_close(&check->input);
    // 已观测到的按住状态保留为证据，断连时不伪造一次松开。
}

void quality_check_tick(quality_check_t *check, uint64_t now)
{
    uint64_t deadline = check->local_test && check->stop_at ? check->stop_at : check->lease_until;
    if (check->active && (now < check->last_tick || now >= deadline))
    {
        quality_check_stop(check, true);
    }
    check->last_tick = now;
}

bool quality_check_start(quality_check_t *check, uint64_t request, uint64_t epoch,
                         uint64_t sequence, uint64_t now, uint8_t cable, uint8_t channel,
                         bool high_first)
{
    return quality_check_start_local(check, request, epoch, sequence, now, cable, channel,
                                     high_first, false);
}

bool quality_check_start_local(quality_check_t *check, uint64_t request, uint64_t epoch,
                               uint64_t sequence, uint64_t now, uint8_t cable,
                               uint8_t channel, bool high_first, bool local_test)
{
    if (request <= check->last_request)
    {
        return false;
    }
    check->last_request = request;
    if (check->active || cable > 15 || channel > 15 || now > UINT64_MAX - QUALITY_LOCAL_TEST_US)
    {
        return false;
    }
    // 新测试可以加入同一次 USB 连接，但不能倒退到旧连接或旧输入位置。
    if (check->input.epoch_initialized &&
        (epoch < check->input.epoch ||
         (epoch == check->input.epoch &&
          (sequence < check->input.sequence || now < check->input.device_time_us))))
    {
        return false;
    }
    practice_input_sequence_close(&check->input);
    if (check->input.epoch_initialized && epoch == check->input.epoch)
    {
        check->input.accepting = true;
        check->input.sequence = sequence;
        check->input.device_time_us = now;
        check->input.fault = PRACTICE_SEQUENCE_OK;
    }
    else if (!practice_input_sequence_begin(&check->input, epoch) ||
             !practice_input_sequence_adopt(&check->input, sequence, now))
    {
        practice_input_sequence_close(&check->input);
        return false;
    }
    memset(check->keys, 0, sizeof(check->keys));
    memset(check->pedals, 0, sizeof(check->pedals));
    check->active = true;
    check->interrupted = false;
    check->mode = QUALITY_OFF;
    check->cable = cable;
    check->channel = channel;
    check->high_first = high_first;
    check->max_held = 0;
    check->last_tick = now;
    check->lease_until = now + QUALITY_LEASE_US;
    check->stop_at = local_test ? now + QUALITY_LOCAL_TEST_US : 0;
    check->local_test = local_test;
    check->disambiguate_colors = true;
    check->brightness = local_test ? 4 : QUALITY_MAX_LEVEL;
    if (local_test)
    {
        check->mode = QUALITY_ECHO;
        memset(check->color, 4, sizeof(check->color));
    }
    check->light_until = 0;
    check->random_seed = (uint32_t)request;
    return true;
}

bool quality_check_renew(quality_check_t *check, uint64_t now)
{
    quality_check_tick(check, now);
    if (!check->active || now > UINT64_MAX - QUALITY_LEASE_US)
    {
        return false;
    }
    if (!check->local_test || !check->stop_at)
        check->lease_until = now + QUALITY_LEASE_US;
    return true;
}

// 改亮度只更新输出幅度，保留目标、统计、动画相位和截止时间。
bool quality_check_brightness(quality_check_t *check, uint64_t request, uint8_t level,
                              uint64_t now)
{
    quality_check_tick(check, now);
    if (!check->active || request <= check->last_request || level > QUALITY_MAX_LEVEL)
        return false;
    check->last_request = request;
    check->brightness = level;
    // 保留原色彩比例；输出时按亮度缩放。
    return true;
}

bool quality_check_command(quality_check_t *check, uint64_t request, quality_mode_t mode,
                           const uint8_t color[3], uint64_t now)
{
    unsigned i;

    quality_check_tick(check, now);
    if (request <= check->last_request)
    {
        return false;
    }
    check->last_request = request;
    if (!check->active || mode < QUALITY_OFF || mode > QUALITY_BREATH ||
        mode == QUALITY_LOCATE || mode == QUALITY_FOLLOW || color == NULL)
    {
        return false;
    }
    for (i = 0; i < 3; i++)
    {
        if (color[i] > QUALITY_MAX_LEVEL)
        {
            return false;
        }
    }
    if ((mode == QUALITY_BREATH && !check->local_test) ||
        (check->local_test && mode != QUALITY_OFF && mode != QUALITY_ECHO &&
         mode != QUALITY_SCAN && mode != QUALITY_KEY_SCAN && mode != QUALITY_BREATH) ||
        (check->local_test && !check->stop_at))
        return false;
    memcpy(check->color, color, 3);
    check->brightness = color[0];
    for (i = 1; i < 3; i++) if (color[i] > check->brightness) check->brightness = color[i];
    check->mode = mode;
    // 普通模式走租约，本地测试走 stop_at；模式更新不改已有期限。
    check->light_until = 0;
    return true;
}

bool quality_check_locate(quality_check_t *check, uint64_t request, const uint8_t *notes,
                          unsigned count, uint8_t level, uint64_t now)
{
    unsigned i, j;
    uint8_t color[3] = {level, level, level};

    if (notes == NULL || count == 0 || count > QUALITY_LOCATE_MAX_TARGETS ||
        level == 0 || level > QUALITY_MAX_LEVEL)
        return false;
    quality_check_tick(check, now);
    if (!check->active || request <= check->last_request ||
        now > UINT64_MAX - QUALITY_LOCAL_TEST_US)
        return false;
    for (i = 0; i < count; i++)
    {
        if (notes[i] < 21 || notes[i] > 108) return false;
        for (j = 0; j < i; j++) if (notes[i] == notes[j]) return false;
    }
    if (!quality_check_command(check, request, QUALITY_OFF, color, now)) return false;
    memcpy(check->target_notes, notes, count);
    check->target_count = (uint8_t)count;
    check->mode = QUALITY_LOCATE;
    return true;
}

bool quality_check_follow(quality_check_t *check, uint64_t request, uint8_t level,
                         uint64_t now)
{
    uint8_t color[3] = {level, level, level};

    if (check->local_test || level == 0 || level > QUALITY_MAX_LEVEL)
    {
        return false;
    }
    // 借用通用命令做租约、会话与请求序号校验，再把模式落到跟弹上。
    if (!quality_check_command(check, request, QUALITY_OFF, color, now))
    {
        return false;
    }
    check->target_count = 0;
    check->follow_index = 0;
    check->follow_total = 0;
    check->follow_notes = 0;
    check->follow_wrong = 0;
    check->follow_wrong_total = 0;
    check->mode = QUALITY_FOLLOW;
    return true;
}

bool quality_check_follow_targets(quality_check_t *check, const uint8_t *notes,
                                  unsigned count, uint16_t index, uint16_t total,
                                  uint8_t group_notes)
{
    unsigned i, j;

    if (check == NULL || check->mode != QUALITY_FOLLOW ||
        count > QUALITY_LOCATE_MAX_TARGETS || (count > 0 && notes == NULL))
    {
        return false;
    }
    // 自相矛盾的进度一律拒绝：宁可不报，也不让页面显示一个假数字。
    if (index > total || group_notes > QUALITY_FOLLOW_MAX_GROUP_NOTES ||
        (total == 0 && (index > 0 || group_notes > 0)) || group_notes < count)
    {
        return false;
    }
    for (i = 0; i < count; i++)
    {
        if (notes[i] < 21 || notes[i] > 108) return false;
        for (j = 0; j < i; j++) if (notes[i] == notes[j]) return false;
    }
    // 一组都不该亮时如实清零，而不是留着上一组的残影。
    memset(check->target_notes, 0, sizeof(check->target_notes));
    if (count > 0) memcpy(check->target_notes, notes, count);
    check->target_count = (uint8_t)count;
    check->follow_index = index;
    check->follow_total = total;
    check->follow_notes = group_notes;
    return true;
}

bool quality_check_follow_counts(quality_check_t *check, uint16_t wrong,
                                 uint16_t wrong_total)
{
    if (check == NULL || check->mode != QUALITY_FOLLOW || wrong > wrong_total ||
        (check->follow_total == 0 && wrong_total > 0))
    {
        return false;
    }
    check->follow_wrong = wrong;
    check->follow_wrong_total = wrong_total;
    return true;
}

static void control_event(quality_control_t *control, bool down, uint8_t value)
{
    control->value = value;
    if (control->messages != UINT32_MAX)
    {
        control->messages++;
    }
    if (down == control->held)
    {
        // 连续同向消息（例如踏板的连续 CC）只是消息，不是又一次踩放。
        return;
    }
    if (down)
    {
        if (control->presses != UINT32_MAX)
        {
            control->presses++;
        }
        control->pressed = true;
    }
    else
    {
        if (control->releases != UINT32_MAX)
        {
            control->releases++;
        }
        if (control->pressed)
        {
            control->complete = true;
        }
    }
    control->held = down;
}

bool quality_check_input(quality_check_t *check, const practice_input_event_t *event, uint64_t now)
{
    practice_sequence_result_t result;
    const midi_packet_event_t *message;
    unsigned index;
    unsigned held = 0;

    // 时间与租约先判：租约已过期时不再把输入算进这一场。
    quality_check_tick(check, now);
    if (!check->active)
    {
        return false;
    }
    result = practice_input_sequence_check(&check->input, event);
    if (result == PRACTICE_SEQUENCE_STALE)
    {
        return true;
    }
    if (result != PRACTICE_SEQUENCE_ACCEPTED)
    {
        quality_check_stop(check, true);
        return false;
    }
    message = &event->message;
    if (message->cable != check->cable || message->channel != check->channel)
    {
        return true;
    }
    if (message->type == MIDI_EVENT_SUSTAIN || message->type == MIDI_EVENT_SOSTENUTO ||
        message->type == MIDI_EVENT_SOFT)
    {
        index = message->type == MIDI_EVENT_SUSTAIN ? 0 :
                message->type == MIDI_EVENT_SOSTENUTO ? 1 : 2;
        control_event(&check->pedals[index], message->value >= 64, message->value);
    }
    else if (message->note >= 21 && message->note <= 108)
    {
        control_event(&check->keys[message->note - 21],
                      message->type == MIDI_EVENT_NOTE_ON && message->value != 0, message->value);
    }
    for (index = 0; index < QUALITY_KEYS; index++)
    {
        held += check->keys[index].held;
    }
    if (held > check->max_held)
    {
        check->max_held = held;
    }
    return true;
}

bool quality_check_lights_running(const quality_check_t *check, uint64_t now)
{
    return check->active && check->mode != QUALITY_OFF && now >= check->last_tick &&
           now < (check->local_test && check->stop_at ? check->stop_at : check->lease_until);
}

void quality_check_frame(const quality_check_t *check, uint64_t now,
                         uint8_t frame[QUALITY_FRAME_BYTES])
{
    uint32_t random = check->random_seed ^ (uint32_t)(now / QUALITY_RANDOM_STEP_US);
    unsigned led;
    unsigned key;
    unsigned component;
    bool on;
    uint8_t color[3];
    bool held[88] = {false};
    int16_t owners[176];
    unsigned target;
    unsigned peak = check->color[0];

    for (component = 1; component < 3; component++)
        if (check->color[component] > peak) peak = check->color[component];

    memset(frame, 0, QUALITY_FRAME_BYTES);
    if (!quality_check_lights_running(check, now))
    {
        return;
    }
    for (key = 0; key < 88; key++)
    {
        held[key] = check->mode == QUALITY_ECHO && check->keys[key].held;
        if (check->mode == QUALITY_KEY_SCAN)
            held[key] = key == (check->high_first ? 87 - (now / QUALITY_SCAN_STEP_US) % 88 :
                                                (now / QUALITY_SCAN_STEP_US) % 88);
        if (check->mode == QUALITY_LOCATE || check->mode == QUALITY_FOLLOW)
            for (target = 0; target < check->target_count; target++)
                if (check->target_notes[target] == key + 21) held[key] = true;
    }
    // 定位与跟弹都只映射真实目标，不借邻键；宽度由标称几何或校准数据决定。
    if (check->disambiguate_colors &&
        (check->mode == QUALITY_ECHO || check->mode == QUALITY_LOCATE || check->mode == QUALITY_FOLLOW))
    {
        uint8_t scaled_level = peak ? check->brightness : 0;
        if ((check->mode == QUALITY_LOCATE || check->mode == QUALITY_FOLLOW) &&
            check->target_count == 0)
        {
            return;
        }
        piano_key_mapping_subpixel_frame(held, check->high_first, scaled_level, true, frame);
        return;
    }
    piano_key_mapping_owners(held, check->high_first, owners);
    for (led = 0; led < QUALITY_LEDS; led++)
    {
        key = owners[led] >= 0 ? (unsigned)owners[led] : 0;
        on = check->mode == QUALITY_SOLID;
        memcpy(color, check->color, 3);
        if (check->mode == QUALITY_ECHO)
        {
            on = owners[led] >= 0;
        }
        if (check->mode == QUALITY_SCAN)
        {
            on = led == (now / QUALITY_SCAN_STEP_US) % QUALITY_LEDS;
        }
        if (check->mode == QUALITY_KEY_SCAN)
        {
            on = owners[led] >= 0;
        }
        if (check->mode == QUALITY_RANDOM || check->mode == QUALITY_RANDOM_COLOR)
        {
            random = random * 1664525U + 1013904223U;
            on = (random >> 31) != 0;
            if (check->mode == QUALITY_RANDOM_COLOR)
            {
                for (component = 0; component < 3; component++)
                {
                    color[component] = (uint8_t)((random >> (component * 8)) %
                                                 (check->color[component] + 1U));
                }
            }
        }
        if (check->mode == QUALITY_LOCATE || check->mode == QUALITY_FOLLOW)
        {
            unsigned pitch_class = (key + 21) % 12;
            bool black = pitch_class == 1 || pitch_class == 3 || pitch_class == 6 ||
                         pitch_class == 8 || pitch_class == 10;
            uint8_t level = check->color[0] ? check->color[0] : (uint8_t)peak;
            on = owners[led] >= 0;
            color[0] = black ? level : 0;
            color[1] = black ? 0 : level;
            color[2] = level;
        }
        if (check->mode == QUALITY_BREATH)
        {
            uint64_t phase = (now - (check->stop_at - QUALITY_LOCAL_TEST_US)) % QUALITY_BREATH_PERIOD_US;
            uint64_t ramp = phase <= QUALITY_BREATH_PERIOD_US / 2 ? phase : QUALITY_BREATH_PERIOD_US - phase;
            on = true;
            for (component = 0; component < 3; component++)
                color[component] = (uint8_t)(check->brightness * ramp / (QUALITY_BREATH_PERIOD_US / 2));
        }
        if (check->mode != QUALITY_BREATH)
            for (component = 0; component < 3; component++)
                color[component] = peak ? (uint8_t)(color[component] * check->brightness / peak) : 0;
        if (on)
        {
            frame[led * 3] = color[1];
            frame[led * 3 + 1] = color[0];
            frame[led * 3 + 2] = color[2];
        }
    }
}
