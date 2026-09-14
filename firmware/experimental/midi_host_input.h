#ifndef PIANO_MIDI_HOST_INPUT_H
#define PIANO_MIDI_HOST_INPUT_H

#include "usb/usb_host.h"
#include "practice_session.h"
#include "midi_host_descriptor.h"

typedef struct
{
    void *context;
    // All callbacks run synchronously in poll(); never block or retain event pointers.
    bool (*connected)(void *context, uint64_t epoch);
    bool (*input)(void *context, const practice_input_event_t *event);
    void (*interrupted)(void *context);
} midi_host_input_ops_t;

typedef struct
{
    usb_host_client_handle_t client;
    usb_device_handle_t device;
    usb_transfer_t *transfer;
    midi_host_endpoint_t endpoint;
    midi_host_input_ops_t ops;
    uint64_t epoch;
    uint64_t sequence;
    uint8_t pending_address;
    bool installed;
    bool claimed;
    bool in_flight;
    bool completed;
    bool closing;
    bool announced;
    bool halt_done;
    bool flush_done;
    bool stopping;
    bool free_requested;
    bool all_free;
    int64_t discover_after_us; // 错误关闭后限频重新发现仍插着的琴，不恢复旧会话。
} midi_host_input_t;

// Zero-initialized caller storage, retained until stop() returns ESP_OK.
// Exclusive ownership of the internal PHY: USB Serial/JTAG must be disabled.
// Requires independently verified physical VBUS wiring; this API cannot prove isolation.
esp_err_t midi_host_input_start(midi_host_input_t *host, const midi_host_input_ops_t *ops);
// Call from one owner task repeatedly, including while stop() is pending. No blocking waits.
esp_err_t midi_host_input_poll(midi_host_input_t *host);
// ESP_ERR_NOT_FINISHED means keep polling; never free an in-flight transfer on timeout.
esp_err_t midi_host_input_stop(midi_host_input_t *host);

#endif
