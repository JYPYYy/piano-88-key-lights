#ifndef PIANO_KEY_MAPPING_H
#define PIANO_KEY_MAPPING_H
#include "piano_key_geometry.h"
// Input owner only: set/clear and rendering must execute on the same task.
bool piano_key_mapping_set(const piano_key_calibration_t *candidate);
void piano_key_mapping_clear(void);
void piano_key_mapping_owners(const bool held[88], bool high_first, int16_t owners[176]);
void piano_key_mapping_subpixel_frame(const bool held[88], bool high_first, uint8_t level,
                                      bool show_octave_ticks, uint8_t frame[528]);
// 是否已应用校准。只读，目前只有主机回归在查；未校准走标称几何（方案 1），不借邻键。
bool piano_key_mapping_calibrated(void);
#endif
