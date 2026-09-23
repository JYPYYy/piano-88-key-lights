#include "piano_key_mapping.h"
#include <string.h>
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

void piano_key_mapping_owners(const bool held[88], bool high_first, int16_t owners[176])
{
    float nominal[PIANO_GEOMETRY_KEYS];
    if (calibrated)
    {
        piano_key_owners(centres, width, held, owners);
        return;
    }
    piano_nominal_centres(high_first, nominal);
    piano_key_owners(nominal, 0, held, owners);
}
