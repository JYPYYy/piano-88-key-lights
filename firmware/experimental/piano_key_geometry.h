#ifndef PIANO_KEY_GEOMETRY_H
#define PIANO_KEY_GEOMETRY_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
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
#endif
