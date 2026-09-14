#ifndef PIANO_LIVE_EVENTS_H
#define PIANO_LIVE_EVENTS_H
#include <stdbool.h>
#include <stdint.h>
#include <string.h>
#define PIANO_LIVE_CAPACITY 128
// Owner-task ring; network takes a copied snapshot, never reads while it mutates.
typedef struct {
    uint64_t sequence;
    uint64_t time_us;
    uint8_t note;
    uint8_t velocity;
} piano_live_event_t;
typedef struct {
    uint64_t epoch;
    uint64_t sequence;
    unsigned count;
    unsigned next;
    bool connected;
    bool overflow;
    bool held[88];
    piano_live_event_t events[PIANO_LIVE_CAPACITY];
} piano_live_events_t;

// USB/network loss invalidates all held keys and all timing from the old epoch.
static inline void piano_live_reset(piano_live_events_t *live, bool connected)
{
    uint64_t epoch = live->epoch + 1;
    memset(live, 0, sizeof(*live));
    live->epoch = epoch;
    live->connected = connected;
}

// Call only for the selected cable/channel. Velocity zero is physical release.
static inline void piano_live_note(piano_live_events_t *live, uint8_t note,
                                   uint8_t velocity, uint64_t time_us)
{
    piano_live_event_t *event;
    if (!live->connected || note < 21 || note > 108) return;
    if (live->held[note - 21] == (velocity != 0)) return;
    live->held[note - 21] = velocity != 0;
    event = &live->events[live->next];
    event->sequence = ++live->sequence;
    event->time_us = time_us;
    event->note = note;
    event->velocity = velocity;
    live->next = (live->next + 1) % PIANO_LIVE_CAPACITY;
    if (live->count < PIANO_LIVE_CAPACITY) live->count++;
    else live->overflow = true;
}
#endif
