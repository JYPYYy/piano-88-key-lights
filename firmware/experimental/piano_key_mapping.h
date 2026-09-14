#ifndef PIANO_KEY_MAPPING_H
#define PIANO_KEY_MAPPING_H
#include "piano_key_geometry.h"
// Input owner only: set/clear and rendering must execute on the same task.
bool piano_key_mapping_set(const piano_key_calibration_t *candidate);
void piano_key_mapping_clear(void);
void piano_key_mapping_owners(const bool held[88], bool high_first, int16_t owners[176]);
// 是否已应用校准。只读，供上层决定要不要再做位置容错。
bool piano_key_mapping_calibrated(void);
#endif
