#ifndef PIANO_CALIBRATION_H
#define PIANO_CALIBRATION_H
#include "piano_key_mapping.h"
// Input owner only. Success means both NVS commit and active mapping succeeded.
bool piano_calibration_apply(const piano_key_calibration_t *candidate);
void piano_calibration_load(void);
#endif
