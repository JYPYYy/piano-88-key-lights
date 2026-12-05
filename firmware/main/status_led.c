#include <string.h>

#include "status_led.h"

#include "driver/gpio.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#if CONFIG_PIANO_STATUS_LED_ENABLE
#include "driver/rmt_encoder.h"
#include "driver/rmt_tx.h"
#endif

static const char *TAG = "led";

// WS2812B-V5/W 官方手册要求 reset 大于 280us，不能沿用老资料的 50us。
// 这里发完波形固定等 1ms，比门槛宽裕，也避免额外做 reset 编码器。
#define STATUS_LED_RESET_DELAY_MS   1
#define STATUS_LED_RMT_RESOLUTION   10000000  // 10MHz，1 tick = 0.1us

#if CONFIG_PIANO_STATUS_LED_ENABLE

static rmt_channel_handle_t s_chan;
static rmt_encoder_handle_t s_encoder;
static status_led_state_t   s_state = STATUS_LED_FAULT;  // 与首个 set 必不相同，保证首次一定刷新
static bool                 s_ready;
static portMUX_TYPE         s_led_lock = portMUX_INITIALIZER_UNLOCKED;

// 状态到 RGB 的映射。亮度在发送时统一按上限缩放，这里只表达颜色含义。
static void status_led_color_of(status_led_state_t state, uint8_t *r, uint8_t *g, uint8_t *b)
{
    switch (state)
    {
    case STATUS_LED_BOOT:            *r = 255; *g = 255; *b = 255; break;  // 白：刚上电
    case STATUS_LED_NO_WIFI_CONFIG:  *r = 255; *g = 140; *b = 0;   break;  // 橙：等串口配网
    case STATUS_LED_WIFI_CONNECTING: *r = 0;   *g = 0;   *b = 255; break;  // 蓝：连接中
    case STATUS_LED_ONLINE:          *r = 0;   *g = 255; *b = 0;   break;  // 绿：已连上服务器
    case STATUS_LED_OFFLINE:         *r = 255; *g = 255; *b = 0;   break;  // 黄：离线但本地正常
    case STATUS_LED_OTA_BUSY:        *r = 128; *g = 0;   *b = 255; break;  // 紫：正在更新
    case STATUS_LED_FAULT:
    default:                         *r = 255; *g = 0;   *b = 0;   break;  // 红：故障
    }
}

// 按亮度上限缩放。上限很低，板载灯不刺眼，也不给电源添负担。
static uint8_t status_led_scale(uint8_t v)
{
    return (uint8_t)(((uint32_t)v * CONFIG_PIANO_STATUS_LED_MAX_LEVEL) / 255U);
}

esp_err_t status_led_init(void)
{
    rmt_tx_channel_config_t  chan_cfg;
    rmt_bytes_encoder_config_t enc_cfg;
    esp_err_t                err;

    if (s_ready)
    {
        return ESP_OK;
    }

    memset(&chan_cfg, 0, sizeof(chan_cfg));
    chan_cfg.gpio_num = CONFIG_PIANO_STATUS_LED_GPIO;
    chan_cfg.clk_src = RMT_CLK_SRC_DEFAULT;
    chan_cfg.resolution_hz = STATUS_LED_RMT_RESOLUTION;
    chan_cfg.mem_block_symbols = 64;
    chan_cfg.trans_queue_depth = 2;

    err = rmt_new_tx_channel(&chan_cfg, &s_chan);
    if (err != ESP_OK)
    {
        ESP_LOGW(TAG, "!!! RMT 通道创建失败 err=0x%x，状态灯停用，不影响主流程", err);
        return err;
    }

    // WS2812 位编码：0 码 0.3us 高 + 0.9us 低；1 码 0.9us 高 + 0.3us 低。
    memset(&enc_cfg, 0, sizeof(enc_cfg));
    enc_cfg.bit0.level0 = 1;
    enc_cfg.bit0.duration0 = 3;
    enc_cfg.bit0.level1 = 0;
    enc_cfg.bit0.duration1 = 9;
    enc_cfg.bit1.level0 = 1;
    enc_cfg.bit1.duration0 = 9;
    enc_cfg.bit1.level1 = 0;
    enc_cfg.bit1.duration1 = 3;
    enc_cfg.flags.msb_first = 1;

    err = rmt_new_bytes_encoder(&enc_cfg, &s_encoder);
    if (err != ESP_OK)
    {
        rmt_del_channel(s_chan);
        s_chan = NULL;
        ESP_LOGW(TAG, "!!! RMT 编码器创建失败 err=0x%x，状态灯停用", err);
        return err;
    }

    err = rmt_enable(s_chan);
    if (err != ESP_OK)
    {
        ESP_LOGW(TAG, "!!! RMT 使能失败 err=0x%x，状态灯停用", err);
        return err;
    }

    s_ready = true;
    return ESP_OK;
}

void status_led_set(status_led_state_t state)
{
    rmt_transmit_config_t tx_cfg;
    uint8_t               grb[3];
    uint8_t               r;
    uint8_t               g;
    uint8_t               b;

    bool changed = false;

    if (!s_ready)
    {
        return;
    }
    portENTER_CRITICAL(&s_led_lock);
    if (state != s_state)
    {
        s_state = state;
        changed = true;
    }
    portEXIT_CRITICAL(&s_led_lock);
    if (!changed)
    {
        return;
    }

    status_led_color_of(state, &r, &g, &b);
    grb[0] = status_led_scale(g);
    grb[1] = status_led_scale(r);
    grb[2] = status_led_scale(b);

    memset(&tx_cfg, 0, sizeof(tx_cfg));
    tx_cfg.loop_count = 0;

    if (rmt_transmit(s_chan, s_encoder, grb, sizeof(grb), &tx_cfg) == ESP_OK)
    {
        rmt_tx_wait_all_done(s_chan, pdMS_TO_TICKS(100));
        vTaskDelay(pdMS_TO_TICKS(STATUS_LED_RESET_DELAY_MS));
    }
}

#else  /* CONFIG_PIANO_STATUS_LED_ENABLE */

esp_err_t status_led_init(void)
{
    return ESP_OK;
}

void status_led_set(status_led_state_t state)
{
    (void)state;
}

#endif /* CONFIG_PIANO_STATUS_LED_ENABLE */

void status_led_ext_pin_safe(void)
{
    gpio_config_t cfg;

    // 外部灯带数据脚：阶段1 不驱动。设成输入带下拉，避免上电抖动误触发第一颗灯珠。
    memset(&cfg, 0, sizeof(cfg));
    cfg.pin_bit_mask = 1ULL << CONFIG_PIANO_EXT_LED_GPIO;
    cfg.mode = GPIO_MODE_INPUT;
    cfg.pull_down_en = GPIO_PULLDOWN_ENABLE;
    cfg.pull_up_en = GPIO_PULLUP_DISABLE;
    cfg.intr_type = GPIO_INTR_DISABLE;
    gpio_config(&cfg);

    ESP_LOGI(TAG, "+++ 外部灯带脚 GPIO%d 已置安全默认（输入下拉，不驱动）",
             CONFIG_PIANO_EXT_LED_GPIO);
}
