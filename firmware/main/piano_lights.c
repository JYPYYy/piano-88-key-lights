#include "piano_lights.h"
#include "driver/rmt_tx.h"
#include "driver/rmt_encoder.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include <string.h>

static rmt_channel_handle_t s_channel;
static rmt_encoder_handle_t s_encoder;
static piano_light_direction_t s_direction;
// 未裁剪的 2 米灯带共 288 颗；琴键之外的尾段只发送黑色。
#define PIANO_PHYSICAL_LIGHT_COUNT 288
_Static_assert(PIANO_PHYSICAL_LIGHT_COUNT >= PIANO_LIGHT_COUNT, "Physical strip is shorter than key mapping");
static uint8_t s_frame[PIANO_PHYSICAL_LIGHT_COUNT * 3];
static bool s_ready;
static bool s_pending;
// 仅保存当次调用已确认发送成功的琴键段；失败后必须重新发送。
static uint8_t s_last_frame[PIANO_LIGHT_FRAME_BYTES];
static bool s_last_frame_valid;
static int64_t s_submit_started_us;
static piano_lights_metrics_t s_metrics;

void piano_lights_get_metrics(piano_lights_metrics_t *metrics)
{
    if (metrics != NULL) *metrics = s_metrics;
}

// 覆盖 s_frame 前必须等上一帧发完，否则会改到还在发送的数据。
static esp_err_t piano_lights_wait_idle(void)
{
    esp_err_t err;
    if (!s_pending) return ESP_OK;
    err = rmt_tx_wait_all_done(s_channel, 30);
    if (err != ESP_OK)
    {
        s_metrics.failure_count++;
#ifdef ESP_PLATFORM
        static unsigned s_consecutive_timeouts = 0;
        if (++s_consecutive_timeouts >= 5)
        {
            (void)rmt_disable(s_channel);
            (void)rmt_enable(s_channel);
            s_pending = false;
            s_consecutive_timeouts = 0;
        }
#endif
        return err;
    }
#ifdef ESP_PLATFORM
    (void)0;
#endif
    s_metrics.last_submit_to_complete_us = (uint64_t)(esp_timer_get_time() - s_submit_started_us);
    if (s_metrics.last_submit_to_complete_us > s_metrics.max_submit_to_complete_us)
        s_metrics.max_submit_to_complete_us = s_metrics.last_submit_to_complete_us;
    s_metrics.frame_count++;
    s_pending = false;
    vTaskDelay(pdMS_TO_TICKS(1) + 1);
    return ESP_OK;
}

// 单 owner 的唯一发送路径，所有图案最终都从这里出灯。
static esp_err_t piano_lights_transmit(bool force)
{
    rmt_transmit_config_t tx = {0};
    esp_err_t err;
    if (!force && s_last_frame_valid &&
        memcmp(s_frame, s_last_frame, PIANO_LIGHT_FRAME_BYTES) == 0)
    {
        s_metrics.skipped_frame_count++;
        return ESP_OK;
    }
    s_last_frame_valid = false;
    memset(s_frame + PIANO_LIGHT_FRAME_BYTES, 0, sizeof(s_frame) - PIANO_LIGHT_FRAME_BYTES);
    s_submit_started_us = esp_timer_get_time();
    s_metrics.submit_count++;
    err = rmt_transmit(s_channel, s_encoder, s_frame, sizeof(s_frame), &tx);
    if (err != ESP_OK)
    {
        s_metrics.failure_count++;
        return err;
    }
    s_pending = true;
    err = piano_lights_wait_idle();
    if (err == ESP_OK)
    {
        memcpy(s_last_frame, s_frame, PIANO_LIGHT_FRAME_BYTES);
        s_last_frame_valid = true;
    }
    return err;
}

esp_err_t piano_lights_show(const bool keys[128], bool sustain)
{
    esp_err_t err;
    if (!s_ready) return ESP_ERR_INVALID_STATE;
    err = piano_lights_wait_idle();
    if (err != ESP_OK) return err;
    if (!piano_light_frame(keys, s_direction, sustain, s_frame)) return ESP_ERR_INVALID_ARG;
    return piano_lights_transmit(false);
}

esp_err_t piano_lights_show_frame(const uint8_t frame[PIANO_LIGHT_FRAME_BYTES])
{
    esp_err_t err;
    size_t i;
    if (!s_ready) return ESP_ERR_INVALID_STATE;
    if (frame == NULL) return ESP_ERR_INVALID_ARG;
    err = piano_lights_wait_idle();
    if (err != ESP_OK) return err;
    // 限幅在出灯这一层强制，上层算错颜色也不会满功率点亮。
    for (i = 0; i < PIANO_LIGHT_FRAME_BYTES; i++)
    {
        s_frame[i] = frame[i] > PIANO_LIGHT_MAX_LEVEL ? PIANO_LIGHT_MAX_LEVEL : frame[i];
    }
    return piano_lights_transmit(false);
}

esp_err_t piano_lights_clear(void)
{
    esp_err_t err;
    if (!s_ready) return ESP_ERR_INVALID_STATE;
    err = piano_lights_wait_idle();
    if (err != ESP_OK) return err;
    memset(s_frame, 0, sizeof(s_frame));
    // 清灯是安全动作，即使上一帧已是黑色也必须实发。
    return piano_lights_transmit(true);
}

esp_err_t piano_lights_start(piano_light_direction_t direction)
{
    rmt_tx_channel_config_t cfg = {0};
    rmt_bytes_encoder_config_t encoder = {0};
    esp_err_t err;
    if (s_ready || s_channel != NULL) return ESP_ERR_INVALID_STATE;
    if (direction != PIANO_LIGHT_LOW_FIRST && direction != PIANO_LIGHT_HIGH_FIRST)
        return ESP_ERR_INVALID_ARG;
    cfg.gpio_num = CONFIG_PIANO_EXT_LED_GPIO;
    cfg.clk_src = RMT_CLK_SRC_DEFAULT;
    cfg.resolution_hz = 10000000;
    cfg.mem_block_symbols = 64;
    cfg.trans_queue_depth = 1;
    err = rmt_new_tx_channel(&cfg, &s_channel);
    if (err != ESP_OK) return err;
    encoder.bit0.level0 = 1;
    encoder.bit0.duration0 = 3;
    encoder.bit0.duration1 = 9;
    encoder.bit1.level0 = 1;
    encoder.bit1.duration0 = 9;
    encoder.bit1.duration1 = 3;
    encoder.flags.msb_first = 1;
    err = rmt_new_bytes_encoder(&encoder, &s_encoder);
    if (err != ESP_OK)
    {
        rmt_del_channel(s_channel);
        s_channel = NULL;
        return err;
    }
    err = rmt_enable(s_channel);
    if (err != ESP_OK)
    {
        rmt_del_encoder(s_encoder);
        rmt_del_channel(s_channel);
        s_encoder = NULL;
        s_channel = NULL;
        return err;
    }
    s_direction = direction;
    s_ready = true;
    return piano_lights_clear();
}
