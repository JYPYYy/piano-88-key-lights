#include "piano_key_mapping.h"
#include <string.h>
// 标称宽度：一个白键宽 3.385 颗灯，取 3 颗，宁窄勿糊到隔壁键。
// 校准之后改用校准数据里的 width（3 或 4）。
#define PIANO_NOMINAL_WIDTH 3
static bool calibrated;
static float centres[88];
static unsigned width;

bool piano_key_mapping_set(const piano_key_calibration_t *candidate)
{
    float proposed[88];
    if (!piano_key_centres(candidate, proposed)) return false;
    memcpy(centres, proposed, sizeof(centres));
    width = candidate->width;
    calibrated = true;
    return true;
}

bool piano_key_mapping_calibrated(void)
{
    return calibrated;
}

void piano_key_mapping_clear(void)
{
    calibrated = false;
}

// 没有校准数据时的标称中心：按 52 个白键均分 176 颗灯推出来，
// 减半颗灯让中心落在灯心上。
//
// 以前这一支沿用"每键两灯"。两灯是按**键序号**平分灯带，等于假设 88 个键一样宽；
// 可黑键横向不占位置，于是**就算灯带装得完美无缺**，高音端也要偏 0.76 个白键
// （server/tests/led-geometry.test.mjs 逐键量过，最大 2.58 颗灯）。
// 那是算法自带的偏差，不该留给校准去补——校准要补的是装配差异，不是算错的几何。
static void nominal_centres(bool high_first, float out[PIANO_GEOMETRY_KEYS])
{
    const float per = (float)PIANO_GEOMETRY_LEDS / 52.0f;   // 一个白键宽占几颗灯
    unsigned key;
    float x;
    for (key = 0; key < PIANO_GEOMETRY_KEYS; key++)
    {
        x = piano_key_position(key);                        // 白键位置，0.5 … 51.5
        out[key] = (high_first ? 52.0f - x : x) * per - 0.5f;
    }
}

void piano_key_mapping_owners(const bool held[88], bool high_first, int16_t owners[176])
{
    float nominal[PIANO_GEOMETRY_KEYS];
    if (calibrated)
    {
        piano_key_owners(centres, width, held, owners);
        return;
    }
    nominal_centres(high_first, nominal);
    piano_key_owners(nominal, PIANO_NOMINAL_WIDTH, held, owners);
}
