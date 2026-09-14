#ifndef WUYA_BENCH_TARGETS_H
#define WUYA_BENCH_TARGETS_H
#include "practice_session.h"
// User-supplied MIDI, 151.483072..157.500000 seconds. Bench excerpt, not full song.
static const practice_target_group_t wuya_bench_targets[] = {
    {151483072ULL, 2, {48, 76}},
    {151484375ULL, 1, {36}},
    {151615885ULL, 1, {67}},
    {151748697ULL, 1, {64}},
    {151884114ULL, 5, {48, 60, 72, 76, 84}},
    {152022135ULL, 1, {64}},
    {152148437ULL, 1, {64}},
    {152283854ULL, 2, {76, 82}},
    {152289062ULL, 1, {58}},
    {152415364ULL, 1, {67}},
    {152544270ULL, 1, {64}},
    {152683593ULL, 1, {57}},
    {152684895ULL, 2, {76, 81}},
    {152820312ULL, 1, {67}},
    {152946614ULL, 1, {64}},
    {153083333ULL, 1, {79}},
    {153084635ULL, 1, {55}},
    {153216145ULL, 1, {67}},
    {153350260ULL, 1, {64}},
    {153483072ULL, 2, {53, 77}},
    {153614583ULL, 1, {67}},
    {153747395ULL, 1, {64}},
    {153882812ULL, 1, {76}},
    {153884114ULL, 1, {52}},
    {154014322ULL, 1, {67}},
    {154144531ULL, 1, {64}},
    {154279947ULL, 1, {50}},
    {154282552ULL, 1, {74}},
    {154416666ULL, 1, {67}},
    {154545572ULL, 1, {64}},
    {154677083ULL, 1, {48}},
    {154682291ULL, 2, {36, 60}},
    {154683593ULL, 1, {72}},
    {154684895ULL, 1, {67}},
    {154686197ULL, 1, {64}}
};
#define WUYA_BENCH_GROUP_COUNT (sizeof(wuya_bench_targets)/sizeof(wuya_bench_targets[0]))
#endif
