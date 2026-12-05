#include "quality_check.h"
#include "piano_key_mapping.h"
#include <assert.h>
#include <string.h>

static practice_input_event_t make_event(midi_event_type_t type, uint8_t note, uint8_t value,
                                         uint64_t epoch, uint64_t sequence, uint64_t time_us)
{
    practice_input_event_t event = {{type, 0, 0, note, value}, epoch, sequence, time_us};
    return event;
}

// 88 键逐个完整按放，外加三个踏板的完整踩放。
static void test_full_keyboard_and_pedals(void)
{
    quality_check_t check;
    practice_input_event_t event;
    uint64_t sequence = 1;
    uint64_t now = 100;
    unsigned key;
    unsigned pedal;
    static const midi_event_type_t PEDAL_TYPES[3] = {
        MIDI_EVENT_SUSTAIN, MIDI_EVENT_SOSTENUTO, MIDI_EVENT_SOFT};

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, now, 0, 0, true));
    for (key = 0; key < QUALITY_KEYS; key++)
    {
        event = make_event(MIDI_EVENT_NOTE_ON, (uint8_t)(21 + key), 90, 1, sequence++, ++now);
        assert(quality_check_input(&check, &event, now));
        event = make_event(MIDI_EVENT_NOTE_OFF, (uint8_t)(21 + key), 0, 1, sequence++, ++now);
        assert(quality_check_input(&check, &event, now));
        assert(check.keys[key].complete);
        assert(check.keys[key].presses == 1 && check.keys[key].releases == 1);
        assert(check.keys[key].messages == 2);
    }
    for (pedal = 0; pedal < 3; pedal++)
    {
        event = make_event(PEDAL_TYPES[pedal], 0, 127, 1, sequence++, ++now);
        assert(quality_check_input(&check, &event, now));
        event = make_event(PEDAL_TYPES[pedal], 0, 0, 1, sequence++, ++now);
        assert(quality_check_input(&check, &event, now));
        assert(check.pedals[pedal].complete);
        assert(check.pedals[pedal].presses == 1 && check.pedals[pedal].releases == 1);
    }
    assert(check.max_held == 1);
}

// 连续同向消息只加消息条数，不算又一次踩放。
static void test_repeated_messages_are_not_extra_presses(void)
{
    quality_check_t check;
    practice_input_event_t event;
    uint64_t sequence = 1;
    uint64_t now = 100;
    unsigned i;

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, now, 0, 0, true));
    for (i = 0; i < 5; i++)
    {
        event = make_event(MIDI_EVENT_SUSTAIN, 0, (uint8_t)(64 + i), 1, sequence++, ++now);
        assert(quality_check_input(&check, &event, now));
    }
    assert(check.pedals[0].presses == 1 && check.pedals[0].messages == 5);
    assert(check.pedals[0].held && !check.pedals[0].complete);
    for (i = 0; i < 3; i++)
    {
        event = make_event(MIDI_EVENT_SUSTAIN, 0, (uint8_t)(10 - i), 1, sequence++, ++now);
        assert(quality_check_input(&check, &event, now));
    }
    assert(check.pedals[0].releases == 1 && check.pedals[0].messages == 8);
    assert(check.pedals[0].complete && !check.pedals[0].held);
    // 未按先放不是一次松开，只是一条消息。
    event = make_event(MIDI_EVENT_NOTE_OFF, 60, 0, 1, sequence++, ++now);
    assert(quality_check_input(&check, &event, now));
    assert(check.keys[39].messages == 1 && check.keys[39].releases == 0);
    assert(!check.keys[39].complete);
}

// 全亮、随机与随机颜色都不得超过命令里的亮度上限。
static void test_light_modes_stay_within_limit(void)
{
    quality_check_t check;
    uint8_t frame[QUALITY_FRAME_BYTES];
    uint8_t color[3] = {12, 6, 3};
    unsigned i;

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, 100, 0, 0, true));
    assert(quality_check_command(&check, 2, QUALITY_SOLID, color, 1000));
    quality_check_frame(&check, 1000, frame);
    for (i = 0; i < QUALITY_LEDS; i++)
    {
        assert(frame[i * 3] == 6 && frame[i * 3 + 1] == 12 && frame[i * 3 + 2] == 3);
    }
    assert(!quality_check_command(&check, 2, QUALITY_OFF, color, 1000));
    assert(quality_check_command(&check, 3, QUALITY_RANDOM_COLOR, color, 1000));
    quality_check_frame(&check, 1000, frame);
    for (i = 0; i < sizeof(frame); i++)
    {
        assert(frame[i] <= QUALITY_MAX_LEVEL);
    }
    color[0] = QUALITY_MAX_LEVEL + 1;
    assert(!quality_check_command(&check, 4, QUALITY_SOLID, color, 1000));
}

// 随机亮灭保持命令颜色，随机颜色才允许各分量变化。
static void test_random_modes_differ(void)
{
    quality_check_t check;
    uint8_t frame[QUALITY_FRAME_BYTES];
    uint8_t color[3] = {12, 12, 12};
    unsigned i;
    unsigned lit = 0;
    unsigned varied = 0;

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, 100, 0, 0, true));
    assert(quality_check_command(&check, 2, QUALITY_RANDOM, color, 1000));
    quality_check_frame(&check, 1000, frame);
    for (i = 0; i < QUALITY_LEDS; i++)
    {
        if (frame[i * 3] == 0 && frame[i * 3 + 1] == 0 && frame[i * 3 + 2] == 0)
        {
            continue;
        }
        lit++;
        assert(frame[i * 3] == 12 && frame[i * 3 + 1] == 12 && frame[i * 3 + 2] == 12);
    }
    assert(lit > 0 && lit < QUALITY_LEDS);
    assert(quality_check_command(&check, 3, QUALITY_RANDOM_COLOR, color, 1000));
    quality_check_frame(&check, 1000, frame);
    for (i = 0; i < QUALITY_LEDS; i++)
    {
        if (frame[i * 3] != frame[i * 3 + 1] || frame[i * 3 + 1] != frame[i * 3 + 2])
        {
            varied++;
        }
    }
    assert(varied > 0);
}

// 比较整帧，目标以外的灯和颜色通道必须全灭。
static void assert_frame_range(const uint8_t frame[QUALITY_FRAME_BYTES],
                                unsigned first, unsigned count, const uint8_t color[3])
{
    unsigned led;
    for (led = 0; led < QUALITY_LEDS; led++)
    {
        bool lit = led >= first && led < first + count;
        assert(frame[led * 3] == (lit ? color[1] : 0));
        assert(frame[led * 3 + 1] == (lit ? color[0] : 0));
        assert(frame[led * 3 + 2] == (lit ? color[2] : 0));
    }
}

// 逐灯扫描只亮一颗；逐键扫描使用标称几何三灯。
static void test_scan_modes_locate_one_position(void)
{
    quality_check_t check;
    uint8_t frame[QUALITY_FRAME_BYTES];
    uint8_t color[3] = {12, 12, 12};
    piano_key_mapping_clear();
    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, 100, 0, 0, true));
    assert(quality_check_command(&check, 2, QUALITY_SCAN, color, 1000));
    quality_check_frame(&check, 1000, frame);
    assert_frame_range(frame, 0, 1, color);
    assert(quality_check_command(&check, 3, QUALITY_KEY_SCAN, color, 1000));
    quality_check_frame(&check, 1000, frame);
    assert_frame_range(frame, 0, 3, color);
}

// 标称几何：高音端输入 C8 对应灯 0..2；低音端输入 A0 同样对应 0..2。
static void test_echo_follows_strip_direction(void)
{
    quality_check_t check;
    practice_input_event_t event;
    uint8_t frame[QUALITY_FRAME_BYTES];
    uint8_t color[3] = {12, 6, 3};

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, 100, 0, 0, true));
    assert(check.disambiguate_colors);
    check.disambiguate_colors = false;
    assert(quality_check_command(&check, 2, QUALITY_ECHO, color, 200));
    event = make_event(MIDI_EVENT_NOTE_ON, 108, 127, 1, 1, 300);
    assert(quality_check_input(&check, &event, 300));
    quality_check_frame(&check, 300, frame);
    assert_frame_range(frame, 0, 3, color);

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, 100, 0, 0, false));
    assert(check.disambiguate_colors);
    check.disambiguate_colors = false;
    assert(quality_check_command(&check, 2, QUALITY_ECHO, color, 200));
    event = make_event(MIDI_EVENT_NOTE_ON, 21, 127, 1, 1, 300);
    assert(quality_check_input(&check, &event, 300));
    quality_check_frame(&check, 300, frame);
    assert_frame_range(frame, 0, 3, color);
}

// 持续续租跨过旧的60秒和30分钟边界，直到用户停止或租约失效。
static void test_light_window_is_separate_from_the_session(void)
{
    quality_check_t check;
    practice_input_event_t event;
    uint8_t frame[QUALITY_FRAME_BYTES];
    uint8_t color[3] = {12, 12, 12};
    uint64_t start = 1000;
    uint64_t now = start + 3600000000ULL;
    uint64_t tick;
    unsigned i;

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, start, 0, 0, true));
    assert(quality_check_command(&check, 2, QUALITY_SOLID, color, start));
    // 模拟设备时间，不让用户等待一小时验收。
    for (tick = start + QUALITY_LEASE_US / 2; tick < now; tick += QUALITY_LEASE_US / 2)
    {
        assert(quality_check_renew(&check, tick));
        assert(quality_check_lights_running(&check, tick));
    }
    assert(quality_check_renew(&check, now));
    assert(check.active && quality_check_lights_running(&check, now));
    quality_check_frame(&check, now, frame);
    for (i = 0; i < sizeof(frame); i++)
    {
        assert(frame[i] == 12);
    }
    event = make_event(MIDI_EVENT_NOTE_ON, 60, 100, 1, 1, now + 1);
    assert(quality_check_input(&check, &event, now + 1));
    assert(check.keys[39].held);
    quality_check_tick(&check, now + QUALITY_LEASE_US);
    assert(!check.active && check.interrupted);
    assert(!quality_check_lights_running(&check, now + QUALITY_LEASE_US));
}

// 输入处理前先做时间门控：租约过期的输入不再计入这一场。
static void test_expired_lease_gates_input_before_counting(void)
{
    quality_check_t check;
    practice_input_event_t event;
    uint64_t expired;

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, 1000, 0, 0, true));
    expired = 1000 + QUALITY_LEASE_US;
    event = make_event(MIDI_EVENT_NOTE_ON, 60, 100, 1, 1, expired);
    assert(!quality_check_input(&check, &event, expired));
    assert(!check.active && check.interrupted);
    assert(check.keys[39].messages == 0 && !check.keys[39].held);
    assert(!quality_check_renew(&check, expired + 1));
}

// 重放的命令编号、更旧的输入纪元和乱序都必须被拒绝。
static void test_replay_and_stale_epoch_rejected(void)
{
    quality_check_t check;
    practice_input_event_t event;

    quality_check_init(&check);
    assert(quality_check_start(&check, 4, 2, 10, 4000000, 0, 0, true));
    event = make_event(MIDI_EVENT_NOTE_ON, 60, 100, 2, 12, 4000001);
    assert(!quality_check_input(&check, &event, 4000001));
    assert(check.interrupted && !check.active);

    assert(quality_check_start(&check, 5, 3, 0, 5000000, 0, 0, true));
    quality_check_stop(&check, false);
    // 比上一场更旧的输入纪元不能重新开始，服务器回传旧值也没用。
    assert(!quality_check_start(&check, 6, 2, 0, 5000001, 0, 0, true));
    assert(!check.active);
    assert(quality_check_start(&check, 7, 4, 0, 5000002, 0, 0, true));
    assert(!quality_check_start(&check, 7, 5, 0, 5000003, 0, 0, true));
}

// 断连时保留已观测到的按住状态，不伪造一次松开。
static void test_stop_keeps_observed_evidence(void)
{
    quality_check_t check;
    practice_input_event_t event;

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 0, 100, 0, 0, true));
    event = make_event(MIDI_EVENT_NOTE_ON, 108, 127, 1, 1, 200);
    assert(quality_check_input(&check, &event, 200));
    quality_check_stop(&check, true);
    assert(check.keys[87].held && !check.keys[87].complete);
    assert(check.mode == QUALITY_OFF && check.interrupted);
}

static void test_restart_on_same_usb_connection(void)
{
    quality_check_t check;
    practice_input_event_t event;

    quality_check_init(&check);
    assert(quality_check_start(&check, 1, 1, 4, 100, 0, 0, true));
    event = make_event(MIDI_EVENT_NOTE_ON, 60, 100, 1, 5, 101);
    assert(quality_check_input(&check, &event, 101));
    quality_check_stop(&check, true);
    assert(!quality_check_start(&check, 2, 1, 4, 102, 0, 0, true));
    assert(!quality_check_start(&check, 3, 1, 5, 100, 0, 0, true));
    assert(quality_check_start(&check, 4, 1, 5, 103, 0, 0, true));
    assert(check.active && !check.interrupted && !check.keys[39].held);
    assert(quality_check_input(&check, &event, 104));
    assert(check.keys[39].messages == 0 && !check.keys[39].held);
    event = make_event(MIDI_EVENT_NOTE_ON, 60, 100, 1, 6, 105);
    assert(quality_check_input(&check, &event, 105));
    quality_check_stop(&check, false);
    assert(quality_check_start(&check, 5, 1, 6, 106, 0, 0, true));
}

static void test_mode_names_round_trip(void)
{
    quality_mode_t mode;

    for (mode = QUALITY_OFF; mode <= QUALITY_BREATH; mode++)
    {
        assert(quality_mode_from_name(quality_mode_name(mode)) == mode);
    }
    assert(quality_mode_from_name("strobe") == QUALITY_OFF);
    assert(quality_mode_from_name(NULL) == QUALITY_OFF);
    assert(strcmp(quality_mode_name(QUALITY_KEY_SCAN), "key_scan") == 0);
    assert(strcmp(quality_mode_name(QUALITY_RANDOM_COLOR), "random_color") == 0);
    assert(strcmp(quality_mode_name(QUALITY_LOCATE), "locate") == 0);
}

static void test_fixed_targets_and_brightness(void)
{
    quality_check_t check;
    uint8_t frame[QUALITY_FRAME_BYTES], previous[QUALITY_FRAME_BYTES];
    uint8_t notes[] = {21, 61, 108};
    unsigned direction, key, component;

    piano_key_mapping_clear();

    for (direction = 0; direction < 2; direction++)
    {
        quality_check_init(&check);
        assert(quality_check_start(&check, 1, 1, 0, 100, 0, 0, direction != 0));
        assert(check.disambiguate_colors);
        check.disambiguate_colors = false;
        assert(quality_check_locate(&check, 2, notes, 3, 4, 101));
        quality_check_frame(&check, 102, frame);
        // 固定黄金灯位：A0/C8 在两端各三灯；C#4 动态四灯，高音入口 93..96，反向 79..82。
        for (key = 0; key < QUALITY_LEDS; key++)
        {
            unsigned black_first = direction ? 93 : 79;
            bool black = key >= black_first && key < black_first + 4;
            bool selected = key < 3 || key >= 173 || black;
            for (component = 0; component < 3; component++)
            {
                uint8_t expected = !selected ? 0 : component == 2 ? 4 :
                    component == 0 ? (black ? 0 : 4) : (black ? 4 : 0);
                assert(frame[key * 3 + component] == expected);
            }
        }
        memcpy(previous, frame, sizeof(frame));
        quality_check_frame(&check, 1000102, frame);
        assert(memcmp(previous, frame, sizeof(frame)) == 0);
        assert(quality_check_locate(&check, 3, notes, 3, 8, 1000103));
        quality_check_frame(&check, 1000104, frame);
        for (key = 0; key < sizeof(frame); key++) assert(frame[key] == previous[key] * 2);
        assert(!quality_check_locate(&check, 4, (uint8_t[]){60, 60}, 2, 4, 1000105));
        assert(!quality_check_locate(&check, 4, (uint8_t[]){109}, 1, 4, 1000105));
        assert(!quality_check_locate(&check, 4, notes, 3, 13, 1000105));
        assert(!quality_check_locate(&check, 4, notes, 0, 4, 1000105));
        quality_check_frame(&check, 3000100, frame);
        for (key = 0; key < sizeof(frame); key++) assert(frame[key] == 0);
    }
}

static void test_calibrated_echo_and_locate(void)
{
    quality_check_t check;
    piano_key_calibration_t config = {.anchors = {175, 95, 0}, .width = 4};
    uint8_t frame[QUALITY_FRAME_BYTES], color[3] = {12, 12, 12}, note = 60;
    uint8_t locate_color[3] = {0, 12, 12};
    quality_check_init(&check);
    assert(piano_key_mapping_set(&config));
    assert(quality_check_start(&check, 1, 1, 0, 0, 0, 0, true));
    assert(check.disambiguate_colors);
    check.disambiguate_colors = false;
    assert(quality_check_command(&check, 2, QUALITY_ECHO, color, 1));
    check.keys[39].held = true;
    quality_check_frame(&check, 2, frame);
    assert_frame_range(frame, 94, 4, color);
    assert(quality_check_locate(&check, 3, &note, 1, 12, 3));
    quality_check_frame(&check, 4, frame);
    assert_frame_range(frame, 94, 4, locate_color);
    piano_key_mapping_clear();
}

static void test_local_deadline_and_brightness(void)
{
    quality_check_t check;
    uint8_t frame[QUALITY_FRAME_BYTES];
    uint8_t color[3] = {12, 12, 12};
    uint64_t deadline;
    unsigned i;
    quality_check_init(&check);
    assert(quality_check_start_local(&check, 1, 1, 0, 100, 0, 0, true, true));
    assert(check.stop_at == 100 + QUALITY_LOCAL_TEST_US && check.mode == QUALITY_ECHO && check.brightness == 4);
    assert(!quality_check_follow(&check, 2, 12, 101));
    assert(quality_check_command(&check, 3, QUALITY_BREATH, color, 1000));
    deadline = 100 + QUALITY_LOCAL_TEST_US;
    assert(check.stop_at == deadline);
    quality_check_frame(&check, 4000100, frame);
    for (i = 0; i < sizeof(frame); i++) assert(frame[i] == 0);
    quality_check_frame(&check, 2000100, frame);
    for (i = 0; i < sizeof(frame); i++) assert(frame[i] == 12);
    assert(quality_check_brightness(&check, 4, 5, 4001000));
    assert(check.mode == QUALITY_BREATH && check.stop_at == deadline);
    assert(!quality_check_brightness(&check, 4, 12, 4001001));
    assert(quality_check_renew(&check, 5000000));
    assert(check.stop_at == deadline);
    assert(quality_check_command(&check, 5, QUALITY_KEY_SCAN, color, 6000000));
    assert(check.stop_at == deadline);
    assert(quality_check_locate(&check, 6, (uint8_t[]){60}, 1, 12, 7000000));
    assert(check.stop_at == deadline);
    assert(quality_check_brightness(&check, 7, 0, 8000000));
    assert(check.mode == QUALITY_LOCATE && check.target_count == 1);
    quality_check_frame(&check, 8000000, frame);
    for (i = 0; i < sizeof(frame); i++) assert(frame[i] == 0);
    assert(quality_check_brightness(&check, 8, 12, 9000000));
    quality_check_frame(&check, 9000000, frame);
    { bool lit = false; for (i = 0; i < sizeof(frame); i++) lit |= frame[i] > 0; assert(lit); }
    quality_check_tick(&check, deadline - 1);
    assert(check.active);
    quality_check_tick(&check, deadline);
    assert(!check.active);
    assert(!quality_check_command(&check, 9, QUALITY_ECHO, color, deadline + 1));
    quality_check_init(&check);
    assert(!check.active && !check.local_test && !check.stop_at);
    assert(quality_check_start(&check, 1, 1, 0, 100, 0, 0, true));
    assert(!quality_check_command(&check, 2, QUALITY_BREATH, color, 101));
    quality_check_tick(&check, 100 + QUALITY_LEASE_US);
    assert(!check.active);
}

static void test_default_subpixel_and_quarter_led_jog(void)
{
    quality_check_t check;
    piano_key_calibration_t config = {.anchors = {175.0f, 95.0f, 0.0f}, .width = 4};
    uint8_t prev[QUALITY_FRAME_BYTES], curr[QUALITY_FRAME_BYTES];
    static const float bases[2] = {0.0f, 0.13f};
    static const uint8_t levels[2] = {4, 12};
    unsigned b, lv, i, core_leds;
    int step;
    uint64_t req = 1;

    piano_key_mapping_clear();
    quality_check_init(&check);
    assert(check.disambiguate_colors);
    assert(quality_check_start_local(&check, req++, 1, 0, 100, 0, 0, true, true));
    assert(check.disambiguate_colors);
    quality_check_stop(&check, false);

    assert(quality_check_start(&check, req++, 1, 0, 200, 0, 0, true));
    assert(check.disambiguate_colors);
    assert(quality_check_follow(&check, req++, 12, 201));
    quality_check_frame(&check, 202, curr);
    for (i = 0; i < sizeof(curr); i++) assert(curr[i] == 0);
    assert(quality_check_follow_targets(&check, (uint8_t[]){60}, 1, 0, 4, 1));
    quality_check_frame(&check, 203, curr);
    core_leds = 0;
    for (i = 0; i < QUALITY_LEDS; i++)
        if (curr[i * 3] > 1 || curr[i * 3 + 1] > 1 || curr[i * 3 + 2] > 1) core_leds++;
    assert(core_leds >= 1 && core_leds <= 2);
    assert(quality_check_follow_targets(&check, NULL, 0, 4, 4, 0));
    quality_check_frame(&check, 204, curr);
    for (i = 0; i < sizeof(curr); i++) assert(curr[i] == 0);

    for (lv = 0; lv < 2; lv++)
    {
        assert(quality_check_locate(&check, req++, (uint8_t[]){60}, 1, levels[lv], 300 + lv));
        for (b = 0; b < 2; b++)
        {
            for (step = -4; step <= 4; step++)
            {
                config.offsets[39] = bases[b] + 0.25f * (float)step;
                assert(piano_key_mapping_set(&config));
                quality_check_frame(&check, 400, curr);
                if (step > -4)
                {
                    assert(memcmp(prev, curr, sizeof(curr)) != 0);
                }
                memcpy(prev, curr, sizeof(curr));
            }
        }
    }
    piano_key_mapping_clear();
}

int main(void)
{
    test_default_subpixel_and_quarter_led_jog();
    test_local_deadline_and_brightness();
    test_calibrated_echo_and_locate();
    test_fixed_targets_and_brightness();
    test_full_keyboard_and_pedals();
    test_repeated_messages_are_not_extra_presses();
    test_light_modes_stay_within_limit();
    test_random_modes_differ();
    test_scan_modes_locate_one_position();
    test_echo_follows_strip_direction();
    test_light_window_is_separate_from_the_session();
    test_expired_lease_gates_input_before_counting();
    test_replay_and_stale_epoch_rejected();
    test_restart_on_same_usb_connection();
    test_stop_keeps_observed_evidence();
    test_mode_names_round_trip();
    return 0;
}
