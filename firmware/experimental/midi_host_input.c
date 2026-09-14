#include "midi_host_input.h"
#include "midi_host_batch.h"
#include "esp_timer.h"

#define MIDI_DISCOVER_INTERVAL_US 1000000LL

static void interrupt_input(midi_host_input_t *host)
{
    host->closing = true;
    if (host->announced)
    {
        host->announced = false;
        host->ops.interrupted(host->ops.context);
    }
}

static void client_event(const usb_host_client_event_msg_t *event, void *arg)
{
    midi_host_input_t *host = arg;
    if (event->event == USB_HOST_CLIENT_EVENT_NEW_DEV && !host->stopping &&
        host->device == NULL && host->pending_address == 0 && !host->closing)
    {
        host->pending_address = event->new_dev.address;
    }
    else if (event->event == USB_HOST_CLIENT_EVENT_DEV_GONE &&
             event->dev_gone.dev_hdl == host->device)
    {
        host->closing = true;
    }
}

static void transfer_done(usb_transfer_t *transfer)
{
    midi_host_input_t *host = transfer->context;
    host->in_flight = false;
    host->completed = true;
}

static esp_err_t close_device(midi_host_input_t *host)
{
    esp_err_t err;
    interrupt_input(host);
    if (host->in_flight)
    {
        if (!host->halt_done)
        {
            err = usb_host_endpoint_halt(host->device, host->endpoint.endpoint_address);
            if (err != ESP_OK) return err;
            host->halt_done = true;
        }
        if (!host->flush_done)
        {
            err = usb_host_endpoint_flush(host->device, host->endpoint.endpoint_address);
            if (err != ESP_OK) return err;
            host->flush_done = true;
        }
        return ESP_ERR_NOT_FINISHED;
    }
    if (host->claimed)
    {
        err = usb_host_interface_release(host->client, host->device, host->endpoint.interface_number);
        if (err != ESP_OK) return err;
        host->claimed = false;
    }
    if (host->transfer != NULL)
    {
        err = usb_host_transfer_free(host->transfer);
        if (err != ESP_OK) return err;
        host->transfer = NULL;
    }
    if (host->device != NULL)
    {
        err = usb_host_device_close(host->client, host->device);
        if (err != ESP_OK) return err;
        host->device = NULL;
    }
    host->completed = false;
    host->closing = false;
    host->halt_done = false;
    host->flush_done = false;
    host->discover_after_us = esp_timer_get_time() + MIDI_DISCOVER_INTERVAL_US;
    return ESP_OK;
}

static esp_err_t open_device(midi_host_input_t *host)
{
    const usb_config_desc_t *config;
    usb_device_info_t info;
    esp_err_t err;
    uint8_t address = host->pending_address;
    host->pending_address = 0;
    err = usb_host_device_open(host->client, address, &host->device);
    if (err != ESP_OK) return err;
    err = usb_host_device_info(host->device, &info);
    if (err != ESP_OK) return err;
    if (info.speed != USB_SPEED_FULL) return ESP_ERR_NOT_SUPPORTED;
    err = usb_host_get_active_config_descriptor(host->device, &config);
    if (err != ESP_OK) return err;
    if (!midi_host_find_input((const uint8_t *)config, config->wTotalLength, &host->endpoint))
        return ESP_ERR_NOT_SUPPORTED;
    err = usb_host_interface_claim(host->client, host->device,
                                   host->endpoint.interface_number, host->endpoint.alternate_setting);
    if (err != ESP_OK) return err;
    host->claimed = true;
    err = usb_host_transfer_alloc(host->endpoint.max_packet_size, 0, &host->transfer);
    if (err != ESP_OK) return err;
    if (host->epoch == UINT64_MAX) return ESP_ERR_INVALID_STATE;
    host->epoch++;
    host->sequence = 0;
    host->transfer->device_handle = host->device;
    host->transfer->bEndpointAddress = host->endpoint.endpoint_address;
    host->transfer->num_bytes = host->endpoint.max_packet_size;
    host->transfer->callback = transfer_done;
    host->transfer->context = host;
    host->announced = true;
    if (!host->ops.connected(host->ops.context, host->epoch)) return ESP_FAIL;
    return ESP_OK;
}

esp_err_t midi_host_input_start(midi_host_input_t *host, const midi_host_input_ops_t *ops)
{
    usb_host_config_t config = {0};
    usb_host_client_config_t client = {0};
    esp_err_t err;
    if (host == NULL || ops == NULL || ops->connected == NULL || ops->input == NULL ||
        ops->interrupted == NULL || host->installed || host->client != NULL)
        return ESP_ERR_INVALID_ARG;
    host->ops = *ops;
    host->stopping = false;
    host->free_requested = false;
    host->all_free = false;
    err = usb_host_install(&config);
    if (err != ESP_OK) return err;
    host->installed = true;
    client.max_num_event_msg = 8;
    client.async.client_event_callback = client_event;
    client.async.callback_arg = host;
    err = usb_host_client_register(&client, &host->client);
    if (err != ESP_OK)
    {
        host->stopping = true;
        return err;
    }
    return ESP_OK;
}

esp_err_t midi_host_input_poll(midi_host_input_t *host)
{
    uint32_t flags = 0;
    midi_packet_event_t events[16];
    practice_input_event_t event;
    size_t count;
    size_t i;
    int64_t now;
    esp_err_t err;
    if (host == NULL || !host->installed) return ESP_ERR_INVALID_STATE;
    err = usb_host_lib_handle_events(0, &flags);
    if (err != ESP_OK && err != ESP_ERR_TIMEOUT)
    {
        interrupt_input(host);
        return err;
    }
    if (flags & USB_HOST_LIB_EVENT_FLAGS_ALL_FREE) host->all_free = true;
    if (host->client != NULL)
    {
        err = usb_host_client_handle_events(host->client, 0);
        if (err != ESP_OK && err != ESP_ERR_TIMEOUT)
        {
            interrupt_input(host);
            return err;
        }
    }
    if (host->closing) return close_device(host);
    if (host->stopping) return ESP_OK;
    if (host->device == NULL && host->pending_address == 0)
    {
        int found = 0;
        now = esp_timer_get_time();
        if (now < host->discover_after_us) return ESP_OK;
        host->discover_after_us = now + MIDI_DISCOVER_INTERVAL_US;
        // 传输出错不一定产生新的插入事件；查询 USB 库仍登记的设备。
        err = usb_host_device_addr_list_fill(1, &host->pending_address, &found);
        if (err != ESP_OK) return err;
        if (found == 0) return ESP_OK;
    }
    if (host->pending_address != 0)
    {
        err = open_device(host);
        if (err != ESP_OK)
        {
            interrupt_input(host);
            return err;
        }
    }
    if (host->completed)
    {
        host->completed = false;
        now = esp_timer_get_time();
        if (host->transfer->status != USB_TRANSFER_STATUS_COMPLETED || now < 0 ||
            host->transfer->actual_num_bytes < 0 ||
            host->transfer->actual_num_bytes > host->transfer->num_bytes ||
            !midi_host_decode_batch(host->transfer->data_buffer, host->transfer->actual_num_bytes,
                                    events, 16, &count) || UINT64_MAX - host->sequence < count)
        {
            interrupt_input(host);
            return ESP_FAIL;
        }
        for (i = 0; i < count; i++)
        {
            event = (practice_input_event_t){events[i], host->epoch, ++host->sequence, (uint64_t)now};
            if (!host->ops.input(host->ops.context, &event))
            {
                interrupt_input(host);
                return ESP_FAIL;
            }
        }
    }
    if (host->transfer != NULL && !host->in_flight)
    {
        err = usb_host_transfer_submit(host->transfer);
        if (err != ESP_OK)
        {
            interrupt_input(host);
            return err;
        }
        host->in_flight = true;
    }
    return ESP_OK;
}

esp_err_t midi_host_input_stop(midi_host_input_t *host)
{
    esp_err_t err;
    if (host == NULL || !host->installed) return ESP_ERR_INVALID_STATE;
    host->stopping = true;
    host->pending_address = 0;
    err = close_device(host);
    if (err != ESP_OK) return err;
    if (host->client != NULL)
    {
        err = usb_host_client_deregister(host->client);
        if (err != ESP_OK) return err;
        host->client = NULL;
    }
    if (!host->free_requested)
    {
        err = usb_host_device_free_all();
        if (err != ESP_OK && err != ESP_ERR_NOT_FINISHED) return err;
        host->free_requested = true;
        host->all_free = err == ESP_OK;
    }
    if (!host->all_free) return ESP_ERR_NOT_FINISHED;
    err = usb_host_uninstall();
    if (err == ESP_OK) host->installed = false;
    return err;
}
