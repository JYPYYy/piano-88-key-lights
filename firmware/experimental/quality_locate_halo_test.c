// 定位与跟弹的精确灯位回归；保留旧文件名以兼容现有测试入口。
// 默认使用标称几何动态三/四灯，不借邻键；校准后保持实际锚点与全局宽度。
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "quality_check.h"
#include "piano_key_mapping.h"

typedef struct
{
    unsigned first;
    unsigned count;
    bool black;
} expected_span_t;

// 黄金灯号不调用映射函数推导；逐灯比较三个通道，也检查目标之外没有残光。
static void assert_frame(const uint8_t frame[QUALITY_FRAME_BYTES],
                         const expected_span_t *spans, unsigned count, uint8_t level,
                         bool reverse)
{
    unsigned led, span;
    for (led = 0; led < QUALITY_LEDS; led++)
    {
        unsigned position = reverse ? QUALITY_LEDS - 1 - led : led;
        uint8_t expected[3] = {0, 0, 0};
        for (span = 0; span < count; span++)
        {
            if (position >= spans[span].first &&
                position < spans[span].first + spans[span].count)
            {
                expected[0] = spans[span].black ? 0 : level;
                expected[1] = spans[span].black ? level : 0;
                expected[2] = level;
            }
        }
        assert(frame[led * 3] == expected[0]);
        assert(frame[led * 3 + 1] == expected[1]);
        assert(frame[led * 3 + 2] == expected[2]);
    }
}

// 高音端中心 = (52 - 白键位置) * 176/52 - 0.5；以下为独立固定黄金灯号。
// C4: 95.961538，三灯中心96比四灯中心95.5更近；E4:89.192308，同理选三灯。
// C#4:94.269231，四灯中心94.5误差0.230769，小于三灯中心94误差0.269231。
// G4:82.423077、C5:72.269231，分别选四灯中心82.5、72.5；这些目标互不竞争。
static const expected_span_t C4[] = {{95, 3, false}};
static const expected_span_t CS4[] = {{93, 4, true}};
static const expected_span_t TWO[] = {{95, 3, false}, {88, 3, false}};
static const expected_span_t CHORD[] = {{95, 3, false}, {88, 3, false}, {81, 4, false}};
static const expected_span_t FOUR[] = {
    {95, 3, false}, {88, 3, false}, {81, 4, false}, {71, 4, false}};

static void start_session(quality_check_t *check, uint64_t now)
{
    quality_check_init(check);
    assert(check->disambiguate_colors);
    assert(quality_check_start(check, 1, 1, 0, now, 0, 0, true));
    assert(check->disambiguate_colors);
    check->disambiguate_colors = false;
    assert(quality_check_renew(check, now));
}

int main(void)
{
    quality_check_t check;
    uint8_t frame[QUALITY_FRAME_BYTES];
    unsigned direction, width;
    const uint64_t now = 1000;

    piano_key_mapping_clear();
    // 1..5) 白键、黑键、最低亮度、两/四目标，在两种入口方向下均检查完整灯位。
    for (direction = 0; direction < 2; direction++)
    {
        const uint8_t one[] = {60}, black[] = {61};
        const uint8_t two[] = {60, 64}, four[] = {60, 64, 67, 72};
        start_session(&check, now);
        check.high_first = direction != 0;
        assert(quality_check_locate(&check, 2, one, 1, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, C4, 1, 12, direction == 0);
        assert(quality_check_locate(&check, 3, black, 1, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, CS4, 1, 12, direction == 0);
        assert(quality_check_locate(&check, 4, one, 1, 1, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, C4, 1, 1, direction == 0);
        assert(quality_check_locate(&check, 5, two, 2, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, TWO, 2, 12, direction == 0);
        assert(quality_check_locate(&check, 6, four, 4, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, FOUR, 4, 12, direction == 0);
    }

    // 中点95.115385划分归属；对称缩窄为C#4的94..95、C4的96，保持独奏中心。
    // 相邻黑白键共享灯时仍按最近目标归属，不额外亮邻键，也不混色。
    {
        const uint8_t adjacent[] = {60, 61};
        const expected_span_t spans[] = {{94, 2, true}, {96, 1, false}};
        start_session(&check, now);
        assert(quality_check_locate(&check, 2, adjacent, 2, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, spans, 2, 12, false);
    }

    // 6) 五至十音双手和弦完整支持，超过 16 音上限仍然拒收，不能悄悄截断。
    {
        const uint8_t five[] = {48, 55, 60, 64, 67};
        const uint8_t ten[] = {36, 43, 48, 52, 55, 60, 64, 67, 72, 76};
        const uint8_t seventeen[] = {21, 24, 28, 33, 36, 40, 45, 48, 52, 57, 60, 64, 69, 72, 76, 81, 84};
        start_session(&check, now);
        assert(quality_check_locate(&check, 2, five, 5, 12, now));
        assert(check.target_count == 5);
        assert(quality_check_locate(&check, 3, ten, 10, 12, now));
        assert(check.target_count == 10);
        assert(!quality_check_locate(&check, 4, seventeen, 17, 12, now));
    }

    // 7) 两端仍只点自己的三灯，两种入口方向都不能额外借灯。
    for (direction = 0; direction < 2; direction++)
    {
        const uint8_t lowest[] = {21}, highest[] = {108};
        const expected_span_t low[] = {{173, 3, false}}, high[] = {{0, 3, false}};
        start_session(&check, now);
        check.high_first = direction != 0;
        assert(quality_check_locate(&check, 2, lowest, 1, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, low, 1, 12, direction == 0);
        assert(quality_check_locate(&check, 3, highest, 1, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, high, 1, 12, direction == 0);
    }

    // 8) 合法校准必须成功，不能跳过；三/四灯都使用校准灯号而非标称方向。
    for (width = 3; width <= 4; width++)
    {
        const uint8_t one[] = {60}, black[] = {61};
        const uint8_t edges[] = {21, 108};
        piano_key_calibration_t cal = {.anchors = {1, 79, 174}, .width = (uint8_t)width};
        const expected_span_t white_span[] = {{78, width, false}};
        const expected_span_t black_span[] = {{width == 3 ? 80 : 79, width, true}};
        const expected_span_t edge_spans[] = {{0, width, false}, {173, 3, false}};
        assert(piano_key_mapping_set(&cal));
        assert(piano_key_mapping_calibrated());
        start_session(&check, now);
        assert(quality_check_locate(&check, 2, one, 1, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, white_span, 1, 12, false);
        assert(quality_check_locate(&check, 3, black, 1, 1, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, black_span, 1, 1, false);
        assert(quality_check_locate(&check, 4, edges, 2, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, edge_spans, 2, 12, false);
        assert(quality_check_follow(&check, 5, 12, now));
        assert(quality_check_follow_targets(&check, one, 1, 0, 2, 1));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, white_span, 1, 12, false);
        assert(quality_check_follow_targets(&check, black, 1, 1, 2, 1));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, black_span, 1, 12, false);
        assert(quality_check_follow_targets(&check, NULL, 0, 2, 2, 0));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, NULL, 0, 0, false);
        piano_key_mapping_clear();
        assert(!piano_key_mapping_calibrated());
    }

    // 9) 跟弹：同一段渲染，但孤键不借邻键——借来的键会诱导按错。
    {
        const uint8_t one[] = {60};
        start_session(&check, now);
        assert(quality_check_follow(&check, 2, 12, now));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, NULL, 0, 0, false);   // 还没给第一组，什么都不该亮
        assert(quality_check_follow_targets(&check, one, 1, 0, 40, 1));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, C4, 1, 12, false);
    }

    // 10) 跟弹推进：换一组即换灯，弹完给 0 组就全灭，不留上一组的残影。
    {
        const uint8_t chord[] = {60, 64, 67};
        start_session(&check, now);
        assert(quality_check_follow(&check, 2, 12, now));
        assert(quality_check_follow_targets(&check, chord, 3, 5, 40, 3));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, CHORD, 3, 12, false);
        assert(quality_check_follow_targets(&check, (uint8_t[]){61}, 1, 6, 40, 1));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, CS4, 1, 12, false);
        assert(quality_check_follow_targets(&check, NULL, 0, 40, 40, 0));
        quality_check_frame(&check, now, frame);
        assert_frame(frame, NULL, 0, 0, false);
    }

    // 11) 跟弹的目标只能由设备给，浏览器那条通用命令进不来；坏目标一律拒绝。
    {
        const uint8_t bad_low[] = {20};
        const uint8_t bad_high[] = {109};
        const uint8_t duplicated[] = {60, 60};
        const uint8_t seventeen[] = {21, 24, 28, 33, 36, 40, 45, 48, 52, 57, 60, 64, 69, 72, 76, 81, 84};
        const uint8_t color[3] = {12, 12, 12};
        start_session(&check, now);
        assert(!quality_check_command(&check, 2, QUALITY_FOLLOW, color, now));
        assert(check.mode != QUALITY_FOLLOW);
        assert(!quality_check_follow_targets(&check, bad_low, 1, 0, 1, 1));   // 还没进跟弹
        assert(quality_check_follow(&check, 3, 12, now));
        assert(!quality_check_follow_targets(&check, bad_low, 1, 0, 1, 1));
        assert(!quality_check_follow_targets(&check, bad_high, 1, 0, 1, 1));
        assert(!quality_check_follow_targets(&check, duplicated, 2, 0, 1, 2));
        assert(!quality_check_follow_targets(&check, seventeen, 17, 0, 1, 17)); // 超过一次能点的数量
        assert(check.target_count == 0);
        assert(!quality_check_follow(&check, 4, 0, now));            // 亮度必须非零
        assert(!quality_check_follow(&check, 5, QUALITY_MAX_LEVEL + 1, now));
    }

    // 12) 模式名双向可逆，跟弹也在内。
    {
        quality_mode_t mode;
        for (mode = QUALITY_OFF; mode <= QUALITY_FOLLOW; mode++)
        {
            assert(quality_mode_from_name(quality_mode_name(mode)) == mode);
        }
        assert(strcmp(quality_mode_name(QUALITY_FOLLOW), "follow") == 0);
        assert(quality_mode_from_name("nope") == QUALITY_OFF);
    }

    // 13) 进度随目标一起报，自相矛盾的进度一律拒绝——页面会照着显示假数字。
    {
        const uint8_t one[] = {60};
        const uint8_t six[] = {60, 64, 67, 72};
        start_session(&check, now);
        assert(quality_check_follow(&check, 2, 12, now));
        assert(check.follow_total == 0 && check.follow_index == 0 && check.follow_notes == 0);
        assert(quality_check_follow_targets(&check, one, 1, 7, 1659, 1));
        assert(check.follow_index == 7 && check.follow_total == 1659 && check.follow_notes == 1);
        // 一组六个音只点得出四个：notes 如实报六，点亮的仍是四。
        assert(quality_check_follow_targets(&check, six, 4, 8, 1659, 6));
        assert(check.follow_notes == 6 && check.target_count == 4);
        // 弹完：index 等于 total，什么都不该亮。
        assert(quality_check_follow_targets(&check, NULL, 0, 1659, 1659, 0));
        assert(check.follow_index == check.follow_total && check.target_count == 0);

        assert(!quality_check_follow_targets(&check, one, 1, 1660, 1659, 1));  // 越过末尾
        assert(!quality_check_follow_targets(&check, one, 1, 3, 0, 1));        // 没曲子却有进度
        assert(!quality_check_follow_targets(&check, NULL, 0, 0, 0, 3));       // 同上
        assert(!quality_check_follow_targets(&check, one, 1, 0, 10, 17));      // 一组不可能 17 个音
        assert(!quality_check_follow_targets(&check, six, 4, 0, 10, 3));       // 点亮数多于总音数
        // 被拒之后进度必须还是上一次那份，不能被改坏。
        assert(check.follow_index == 1659 && check.follow_total == 1659);
    }

    // 14) 重开一次跟弹，上一首的进度必须清零。
    {
        const uint8_t one[] = {60};
        start_session(&check, now);
        assert(quality_check_follow(&check, 2, 12, now));
        assert(quality_check_follow_targets(&check, one, 1, 30, 40, 1));
        assert(quality_check_follow(&check, 3, 12, now));
        assert(check.follow_index == 0 && check.follow_total == 0 && check.follow_notes == 0);
    }

    // 15) 错音计数走自己的入口，且自相矛盾的一律拒绝。
    {
        const uint8_t one[] = {60};
        start_session(&check, now);
        assert(quality_check_follow(&check, 2, 12, now));
        assert(check.follow_wrong == 0 && check.follow_wrong_total == 0);
        assert(!quality_check_follow_counts(&check, 0, 1));   // 还没载入曲子
        assert(quality_check_follow_targets(&check, one, 1, 0, 100, 1));
        assert(quality_check_follow_counts(&check, 2, 5));
        assert(check.follow_wrong == 2 && check.follow_wrong_total == 5);
        assert(!quality_check_follow_counts(&check, 6, 5));   // 本组比整轮还多
        assert(check.follow_wrong == 2 && check.follow_wrong_total == 5);
        // 换一个模式之后这个入口就不该再接受了。
        {
            const uint8_t color[3] = {12, 12, 12};
            assert(quality_check_command(&check, 3, QUALITY_SOLID, color, now));
            assert(!quality_check_follow_counts(&check, 0, 0));
        }
    }

    // 定位和跟弹都必须遵守停止、租约与时间回退门控，复用帧缓冲也不能残留。
    {
        unsigned follow;
        const uint8_t one[] = {60};
        for (follow = 0; follow < 2; follow++)
        {
            start_session(&check, now);
            if (follow)
            {
                assert(quality_check_follow(&check, 2, 12, now));
                assert(quality_check_follow_targets(&check, one, 1, 0, 1, 1));
            }
            else
            {
                assert(quality_check_locate(&check, 2, one, 1, 12, now));
            }
            quality_check_frame(&check, now, frame);
            assert_frame(frame, C4, 1, 12, false);
            quality_check_frame(&check, now + QUALITY_LEASE_US, frame);
            assert_frame(frame, NULL, 0, 0, false);
            quality_check_frame(&check, now - 1, frame);
            assert_frame(frame, NULL, 0, 0, false);
            quality_check_frame(&check, now, frame);
            assert_frame(frame, C4, 1, 12, false);
            quality_check_stop(&check, false);
            quality_check_frame(&check, now, frame);
            assert_frame(frame, NULL, 0, 0, false);
        }
    }

    // 16) 四项视差模型、八度微光刻度与相邻白键分色聚焦验证。
    {
        const float anchors5[5] = {1.5f, 32.0f, 80.0f, 127.0f, 174.0f};
        float centres[88];
        bool held[88] = {false};
        uint8_t sub_frame[QUALITY_FRAME_BYTES];
        uint8_t rgb_c[3], rgb_d[3], rgb_e[3], rgb_cs[3];
        assert(piano_key_four_term_centres(anchors5, 0.75f, 45, -0.6f, NULL, centres));
        assert(centres[0] > 1.0f && centres[87] < 175.0f);
        assert(piano_key_is_octave_tick(39) && piano_key_is_octave_tick(44) && !piano_key_is_octave_tick(40));
        piano_key_disambiguated_rgb(39, 12, rgb_c);
        piano_key_disambiguated_rgb(41, 12, rgb_d);
        piano_key_disambiguated_rgb(43, 12, rgb_e);
        piano_key_disambiguated_rgb(40, 12, rgb_cs);
        assert(memcmp(rgb_c, rgb_d, 3) != 0 && memcmp(rgb_d, rgb_e, 3) != 0 && memcmp(rgb_c, rgb_cs, 3) != 0);
        held[39] = true;
        held[40] = true;
        piano_key_subpixel_frame(centres, held, 12, true, sub_frame);
        // 未按下的八度参考键 F4 (key=44) 应当有微光刻度 (level=1)
        assert(sub_frame[(unsigned)floorf(centres[44] + 0.5f) * 3 + 2] == 1);
        quality_check_init(&check);
        assert(check.disambiguate_colors);
        assert(quality_check_start_local(&check, 1, 1, 0, now, 0, 0, true, true));
        assert(check.disambiguate_colors);
        assert(quality_check_locate(&check, 2, (uint8_t[]){60, 62}, 2, 12, now));
        quality_check_frame(&check, now, sub_frame);
        assert(sub_frame[96 * 3] > 0 || sub_frame[96 * 3 + 2] > 0);
    }

    // 17) 反向灯带 (high_first) 必须使用内侧相邻边界触发 dark gap 折叠，并与正向严格镜像对称。
    {
        const float anchors5_desc[5] = {174.0f, 127.0f, 80.0f, 32.0f, 1.5f};
        float desc_centres[88], low_nom[88], high_nom[88];
        bool held[88] = {false};
        uint8_t sub_desc[QUALITY_FRAME_BYTES];
        uint8_t sub_low[QUALITY_FRAME_BYTES], sub_high[QUALITY_FRAME_BYTES];
        unsigned k, led;
        assert(piano_key_four_term_centres(anchors5_desc, -0.75f, 45, 0.6f, NULL, desc_centres));
        held[39] = true;
        held[40] = true;
        piano_key_subpixel_frame(desc_centres, held, 12, false, sub_desc);
        assert(sub_desc[80 * 3] != 0 || sub_desc[80 * 3 + 1] != 0 || sub_desc[80 * 3 + 2] != 0);
        assert(sub_desc[78 * 3] != 0 || sub_desc[78 * 3 + 1] != 0 || sub_desc[78 * 3 + 2] != 0);
        assert(sub_desc[79 * 3] == 0 && sub_desc[79 * 3 + 1] == 0 && sub_desc[79 * 3 + 2] == 0);
        held[39] = false;
        held[40] = false;

        piano_nominal_centres(false, low_nom);
        piano_nominal_centres(true, high_nom);
        for (k = 0; k + 1 < 88; k++)
        {
            held[k] = true;
            held[k + 1] = true;
            piano_key_subpixel_frame(low_nom, held, 12, false, sub_low);
            piano_key_subpixel_frame(high_nom, held, 12, false, sub_high);
            for (led = 0; led < 176; led++)
            {
                unsigned rev = 175 - led;
                assert(sub_low[led * 3] == sub_high[rev * 3] &&
                       sub_low[led * 3 + 1] == sub_high[rev * 3 + 1] &&
                       sub_low[led * 3 + 2] == sub_high[rev * 3 + 2]);
            }
            held[k] = false;
            held[k + 1] = false;
        }
    }

    // 18) 生产默认 disambiguate_colors=true 下，中间键区每 ±0.25 颗灯微调都必须产生可见帧变化。
    {
        piano_key_calibration_t cal = {.anchors = {173.0f, 95.0f, 2.0f}, .width = 3};
        uint8_t prev_frame[QUALITY_FRAME_BYTES], next_frame[QUALITY_FRAME_BYTES];
        unsigned k;
        int step;
        uint64_t req = 2;
        quality_check_init(&check);
        assert(quality_check_start_local(&check, 1, 1, 0, now, 0, 0, true, true));
        assert(check.disambiguate_colors);
        for (k = 1; k + 1 < 88; k++)
        {
            uint8_t pitch = (uint8_t)(k + 21);
            memset(cal.offsets, 0, sizeof(cal.offsets));
            assert(quality_check_locate(&check, req++, &pitch, 1, 12, now));
            for (step = -2; step <= 2; step++)
            {
                cal.offsets[k] = 0.25f * (float)step;
                assert(piano_key_mapping_set(&cal));
                quality_check_frame(&check, now, next_frame);
                if (step > -2)
                {
                    assert(memcmp(prev_frame, next_frame, sizeof(next_frame)) != 0);
                }
                memcpy(prev_frame, next_frame, sizeof(next_frame));
            }
        }
        piano_key_mapping_clear();
    }

    printf("quality locate/follow exact mapping: passed\n");
    return 0;
}
