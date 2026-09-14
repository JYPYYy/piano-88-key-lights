#include "practice_input_sequence.h"

void practice_input_sequence_init(practice_input_sequence_t *input)
{
    if (input != NULL)
    {
        *input = (practice_input_sequence_t){0};
    }
}

bool practice_input_sequence_begin(practice_input_sequence_t *input, uint64_t epoch)
{
    if (input == NULL || input->accepting ||
        (input->epoch_initialized && epoch <= input->epoch))
    {
        return false;
    }
    input->epoch_initialized = true;
    input->accepting = true;
    input->epoch = epoch;
    input->sequence = 0;
    input->device_time_us = 0;
    input->fault = PRACTICE_SEQUENCE_OK;
    return true;
}

void practice_input_sequence_close(practice_input_sequence_t *input)
{
    if (input != NULL)
    {
        input->accepting = false;
    }
}

bool practice_input_sequence_adopt(practice_input_sequence_t *input, uint64_t sequence,
                                   uint64_t device_time_us)
{
    if (input == NULL || !input->accepting || input->sequence != 0)
    {
        return false;
    }
    input->sequence = sequence;
    input->device_time_us = device_time_us;
    return true;
}

static practice_sequence_result_t interrupt_input(practice_input_sequence_t *input,
                                                  practice_sequence_fault_t fault)
{
    input->accepting = false;
    input->fault = fault;
    return PRACTICE_SEQUENCE_INTERRUPTED;
}

practice_sequence_result_t practice_input_sequence_check(
    practice_input_sequence_t *input, const practice_input_event_t *event)
{
    const midi_packet_event_t *message;

    if (input == NULL || !input->accepting)
    {
        return PRACTICE_SEQUENCE_CLOSED;
    }
    if (event == NULL)
    {
        return interrupt_input(input, PRACTICE_SEQUENCE_INVALID_EVENT);
    }
    if (event->input_epoch < input->epoch)
    {
        return PRACTICE_SEQUENCE_STALE;
    }
    if (event->input_epoch > input->epoch)
    {
        return interrupt_input(input, PRACTICE_SEQUENCE_FUTURE_EPOCH);
    }
    // Zero is never a valid sequence, including after UINT64_MAX.
    if (event->sequence == 0)
    {
        return interrupt_input(input, PRACTICE_SEQUENCE_GAP);
    }
    if (event->sequence <= input->sequence)
    {
        return PRACTICE_SEQUENCE_STALE;
    }
    // The preceding comparison ensures input->sequence is below UINT64_MAX.
    if (event->sequence != input->sequence + 1)
    {
        return interrupt_input(input, PRACTICE_SEQUENCE_GAP);
    }
    if (input->sequence != 0 && event->device_time_us < input->device_time_us)
    {
        return interrupt_input(input, PRACTICE_SEQUENCE_TIME_REGRESSION);
    }
    message = &event->message;
    if (message->cable > 15 || message->channel > 15 ||
        message->note > 127 || message->value > 127 ||
        (message->type != MIDI_EVENT_NOTE_ON &&
         message->type != MIDI_EVENT_NOTE_OFF &&
         message->type != MIDI_EVENT_SUSTAIN &&
         message->type != MIDI_EVENT_SOSTENUTO &&
         message->type != MIDI_EVENT_SOFT))
    {
        return interrupt_input(input, PRACTICE_SEQUENCE_INVALID_EVENT);
    }
    input->sequence = event->sequence;
    input->device_time_us = event->device_time_us;
    return PRACTICE_SEQUENCE_ACCEPTED;
}
