#ifndef PIANO_KEY_GEOMETRY_H
#define PIANO_KEY_GEOMETRY_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>
#include <math.h>
#define PIANO_GEOMETRY_KEYS 88
#define PIANO_GEOMETRY_LEDS 176
// LED-centre indices, in physical strip order. Offsets are measured in LEDs.
typedef struct {
    float anchors[3];
    float offsets[PIANO_GEOMETRY_KEYS];
    uint8_t width;
} piano_key_calibration_t;

// White centres are equidistant; black centres lie between adjacent whites.
static inline float piano_key_position(unsigned key)
{
    unsigned i, whites = 0, pitch;
    bool black = false;
    for (i = 0; i <= key; i++)
    {
        pitch = (i + 21) % 12;
        black = pitch == 1 || pitch == 3 || pitch == 6 || pitch == 8 || pitch == 10;
        if (!black) whites++;
    }
    return black ? (float)whites : (float)whites - 0.5f;
}

// Validate the complete candidate before publishing it; rejected edits preserve old data.
static inline bool piano_key_centres(const piano_key_calibration_t *config, float centres[88])
{
    unsigned i, segment;
    float x, left, right, direction;
    if (config == NULL || centres == NULL || (config->width != 3 && config->width != 4)) return false;
    for (i = 0; i < 3; i++)
        if (!isfinite(config->anchors[i]) || config->anchors[i] < 0 || config->anchors[i] > 175) return false;
    direction = config->anchors[2] > config->anchors[0] ? 1.0f : -1.0f;
    if (direction * (config->anchors[1] - config->anchors[0]) <= 0 ||
        direction * (config->anchors[2] - config->anchors[1]) <= 0) return false;
    for (i = 0; i < 88; i++)
    {
        x = piano_key_position(i);
        segment = x <= 23.5f ? 0 : 1;
        left = segment == 0 ? 0.5f : 23.5f;
        right = segment == 0 ? 23.5f : 51.5f;
        centres[i] = config->anchors[segment] + (x - left) / (right - left) *
                     (config->anchors[segment + 1] - config->anchors[segment]) + config->offsets[i];
        if (!isfinite(centres[i]) || centres[i] < 0 || centres[i] > 175 ||
            (i && direction * (centres[i] - centres[i - 1]) <= 0)) return false;
    }
    return true;
}

// Nominal geometry uses white-key units, not assumed millimetres or viewing angles.
static inline void piano_nominal_centres(bool high_first, float out[PIANO_GEOMETRY_KEYS])
{
    unsigned key;
    float x;
    for (key = 0; key < PIANO_GEOMETRY_KEYS; key++)
    {
        x = piano_key_position(key);
        out[key] = (high_first ? 52.0f - x : x) * (176.0f / 52.0f) - 0.5f;
    }
}

// Prefer the 3/4-LED candidate whose visible centre is closest; ties stay narrow.
static inline unsigned piano_nominal_width(float centre)
{
    unsigned candidate, chosen = 3;
    int start;
    float error, best = 1000.0f;
    for (candidate = 3; candidate <= 4; candidate++)
    {
        start = (int)floorf(centre - ((float)candidate - 1.0f) / 2.0f + 0.5f);
        if (start < 0) start = 0;
        if (start > PIANO_GEOMETRY_LEDS - (int)candidate)
            start = PIANO_GEOMETRY_LEDS - (int)candidate;
        error = fabsf((float)start + ((float)candidate - 1.0f) / 2.0f - centre);
        if (error < best - 0.00001f)
        {
            best = error;
            chosen = candidate;
        }
    }
    return chosen;
}

// Width zero selects nominal 3/4 candidates; calibrated widths retain legacy clipping.
// Nominal competition narrows symmetrically, preserving the solo quantized midpoint.
// This guarantee uses the nominal geometry; old calibrated competition is unchanged.
// Each pixel has one nearest eligible pressed-key owner; ties prefer lower MIDI.
static inline void piano_key_owners(const float centres[88], unsigned width,
                                    const bool held[88], int16_t owners[176])
{
    unsigned led, key, span, other;
    bool conflict;
    int starts[PIANO_GEOMETRY_KEYS];
    unsigned widths[PIANO_GEOMETRY_KEYS];
    int start;
    float distance, best;
    for (key = 0; key < PIANO_GEOMETRY_KEYS; key++)
    {
        if (!held[key]) continue;
        span = width ? width : piano_nominal_width(centres[key]);
        start = (int)floorf(centres[key] - ((float)span - 1.0f) / 2.0f + 0.5f);
        if (!width)
        {
            if (start < 0) start = 0;
            if (start > PIANO_GEOMETRY_LEDS - (int)span)
                start = PIANO_GEOMETRY_LEDS - (int)span;
        }
        // Keep the solo window midpoint: remove both edges when a nearer target
        // owns either edge. Actual centre distances define the midpoint boundary.
        if (!width)
        {
            do
            {
                conflict = false;
                for (other = 0; other < PIANO_GEOMETRY_KEYS; other++)
                {
                    if (!held[other] || other == key) continue;
                    for (led = (unsigned)start; led < (unsigned)start + span; led++)
                    {
                        distance = fabsf((float)led - centres[other]);
                        best = fabsf((float)led - centres[key]);
                        if (distance < best || (distance == best && other < key))
                            conflict = true;
                    }
                }
                if (conflict && span > 2)
                {
                    start++;
                    span -= 2;
                }
                else break;
            } while (conflict);
        }
        starts[key] = start;
        widths[key] = span;
    }
    for (led = 0; led < 176; led++)
    {
        owners[led] = -1;
        best = 1000.0f;
        for (key = 0; key < 88; key++)
        {
            if (!held[key]) continue;
            start = starts[key];
            if ((int)led < start || (int)led >= start + (int)widths[key]) continue;
            distance = fabsf((float)led - centres[key]);
            if (distance < best) { best = distance; owners[led] = (int16_t)key; }
        }
    }
}

static inline bool piano_key_is_black(unsigned key)
{
    unsigned pitch = (key + 21) % 12;
    return pitch == 1 || pitch == 3 || pitch == 6 || pitch == 8 || pitch == 10;
}

// Octave / group landmarks: Do (C) and Fa (F) split each octave into 3-white and 4-white groups.
static inline bool piano_key_is_octave_tick(unsigned key)
{
    unsigned pitch = (key + 21) % 12;
    return pitch == 0 || pitch == 5;
}

// Adjacent white-key color disambiguation (RGB order) for 4cm vertical fallboard viewing.
static inline void piano_key_disambiguated_rgb(unsigned key, uint8_t level, uint8_t rgb[3])
{
    unsigned pitch = (key + 21) % 12;
    if (piano_key_is_black(key)) { rgb[0] = level; rgb[1] = 0; rgb[2] = level; return; }
    if (pitch == 0 || pitch == 5) { rgb[0] = 0; rgb[1] = level; rgb[2] = level; return; }
    if (pitch == 2) { rgb[0] = level; rgb[1] = (uint8_t)((level * 3U) / 4U); rgb[2] = 0; return; }
    if (pitch == 7) { rgb[0] = 0; rgb[1] = (uint8_t)(level / 2U); rgb[2] = level; return; }
    if (pitch == 9) { rgb[0] = 0; rgb[1] = level; rgb[2] = (uint8_t)(level / 3U); return; }
    rgb[0] = 0; rgb[1] = level; rgb[2] = 0;
}

// 4-term seated visual calibration model:
// c(k) = L_piecewise(x_k) + J_solder(k) + beta_bw * b_k * (x_k - x_C4) / 26 + delta_k
static inline bool piano_key_four_term_centres(const float five_anchors[5], float solder_jump,
                                               unsigned solder_split_key, float beta_bw,
                                               const float residuals[88], float centres[88])
{
    static const float xs[5] = {0.5f, 9.5f, 23.5f, 37.5f, 51.5f};
    unsigned i, seg;
    float x, t, base, bw_shift, dir;
    if (five_anchors == NULL || centres == NULL || solder_split_key >= 88) return false;
    for (i = 0; i < 5; i++)
        if (!isfinite(five_anchors[i]) || five_anchors[i] < 0.0f || five_anchors[i] > 175.0f) return false;
    dir = five_anchors[4] > five_anchors[0] ? 1.0f : -1.0f;
    for (i = 0; i < 4; i++)
        if (dir * (five_anchors[i + 1] - five_anchors[i]) <= 0.0f) return false;
    for (i = 0; i < 88; i++)
    {
        x = piano_key_position(i);
        seg = x <= xs[1] ? 0 : (x <= xs[2] ? 1 : (x <= xs[3] ? 2 : 3));
        t = (x - xs[seg]) / (xs[seg + 1] - xs[seg]);
        base = five_anchors[seg] + t * (five_anchors[seg + 1] - five_anchors[seg]);
        bw_shift = piano_key_is_black(i) ? (beta_bw * (x - 23.5f) / 26.0f) : 0.0f;
        centres[i] = base + (i >= solder_split_key ? solder_jump : 0.0f) + bw_shift +
                     (residuals != NULL ? residuals[i] : 0.0f);
        if (!isfinite(centres[i]) || centres[i] < 0.0f || centres[i] > 175.0f ||
            (i > 0 && dir * (centres[i] - centres[i - 1]) <= 0.0f)) return false;
    }
    return true;
}

// Inner-edge distance between adjacent held keys so high_first strips mirror low_first.
static inline int piano_key_facing_gap(bool desc, const int core_a[88], const int core_b[88], unsigned k)
{
    int edge_k = desc ? core_a[k] : core_b[k];
    int edge_next = desc ? core_b[k + 1] : core_a[k + 1];
    return edge_k > edge_next ? edge_k - edge_next : edge_next - edge_k;
}

static inline void piano_key_collapse_core(bool keep_a, int *a, int *b, uint8_t *wa, uint8_t *wb)
{
    if (*a == *b) return;
    if (keep_a) { *b = *a; *wb = 0; return; }
    *a = *b;
    *wa = *wb;
    *wb = 0;
}

// Sub-pixel 1-2 LED core focus + centroid feathering + mandatory dark gap + dim Do/Fa octave ticks.
static inline void piano_key_subpixel_frame(const float centres[88], const bool held[88],
                                            uint8_t level, bool show_octave_ticks,
                                            uint8_t frame[176 * 3])
{
    unsigned k, led;
    int core_a[88], core_b[88];
    uint8_t weight_a[88], weight_b[88], rgb[3];
    memset(frame, 0, 176 * 3);
    if (centres == NULL || held == NULL || level == 0) return;
    if (show_octave_ticks)
    {
        for (k = 0; k < 88; k++)
        {
            if (held[k] || !piano_key_is_octave_tick(k)) continue;
            led = (unsigned)floorf(centres[k] + 0.5f);
            if (led < 176)
            {
                frame[led * 3] = 1;
                frame[led * 3 + 1] = 0;
                frame[led * 3 + 2] = 1;
            }
        }
    }
    for (k = 0; k < 88; k++)
    {
        float c = centres[k], frac;
        if (!held[k]) { core_a[k] = -1; core_b[k] = -1; continue; }
        core_a[k] = (int)floorf(c);
        core_b[k] = (int)ceilf(c);
        if (core_a[k] < 0) core_a[k] = 0;
        if (core_a[k] > 175) core_a[k] = 175;
        if (core_b[k] < 0) core_b[k] = 0;
        if (core_b[k] > 175) core_b[k] = 175;
        frac = c - (float)core_a[k];
        if (core_a[k] == core_b[k] || frac < 0.1f)
        {
            core_b[k] = core_a[k];
            weight_a[k] = level;
            weight_b[k] = 0;
        }
        else if (frac > 0.9f)
        {
            core_a[k] = core_b[k];
            weight_a[k] = level;
            weight_b[k] = 0;
        }
        else
        {
            weight_a[k] = (uint8_t)floorf((1.0f - frac) * (float)level + 0.5f);
            weight_b[k] = (uint8_t)floorf(frac * (float)level + 0.5f);
            if (weight_a[k] == 0) weight_a[k] = 1;
            if (weight_b[k] == 0) weight_b[k] = 1;
        }
    }
    // Enforce mandatory dark gap when adjacent held keys touch or share a boundary LED.
    for (k = 0; k + 1 < 88; k++)
    {
        bool desc;
        if (!held[k] || !held[k + 1]) continue;
        desc = centres[k] > centres[k + 1];
        if (core_b[k] != core_a[k] && piano_key_facing_gap(desc, core_a, core_b, k) <= 1)
        {
            piano_key_collapse_core(desc ? (weight_a[k] > weight_b[k]) : (weight_a[k] >= weight_b[k]),
                                    &core_a[k], &core_b[k], &weight_a[k], &weight_b[k]);
        }
        if (core_b[k + 1] != core_a[k + 1] && piano_key_facing_gap(desc, core_a, core_b, k) <= 1)
        {
            piano_key_collapse_core(desc ? (weight_b[k + 1] <= weight_a[k + 1]) : (weight_b[k + 1] < weight_a[k + 1]),
                                    &core_a[k + 1], &core_b[k + 1], &weight_a[k + 1], &weight_b[k + 1]);
        }
    }
    for (k = 0; k < 88; k++)
    {
        if (!held[k]) continue;
        piano_key_disambiguated_rgb(k, weight_a[k], rgb);
        led = (unsigned)core_a[k];
        frame[led * 3] = rgb[1];
        frame[led * 3 + 1] = rgb[0];
        frame[led * 3 + 2] = rgb[2];
        if (core_b[k] != core_a[k] && weight_b[k] > 0)
        {
            piano_key_disambiguated_rgb(k, weight_b[k], rgb);
            led = (unsigned)core_b[k];
            frame[led * 3] = rgb[1];
            frame[led * 3 + 1] = rgb[0];
            frame[led * 3 + 2] = rgb[2];
        }
    }
}
#endif
