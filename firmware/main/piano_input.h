#ifndef PIANO_INPUT_H
#define PIANO_INPUT_H
#include "esp_err.h"
#include <stdint.h>
#include <stdbool.h>
typedef struct
{
    uint64_t request_id;
    uint64_t load_id;
    uint64_t input_epoch;
    uint64_t sequence;
    bool confirm_released;
    uint64_t deadline_us; // Stamped locally when queued, never supplied by transport.
} piano_practice_request_t;
// Queued acknowledgement is not execution success. The owner reports the result in logs.
esp_err_t piano_input_practice_request(const piano_practice_request_t *request);
esp_err_t piano_input_start(void);
#endif
