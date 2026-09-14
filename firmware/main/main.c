// 钢琴 88 键提示灯 — 阶段1 最小固件入口。
// 本阶段只做：板卡自报、串口配网与诊断、Wi-Fi、HTTPS 心跳与有界日志、白名单命令、双槽 OTA 与回滚。
// 默认不启用接琴/外部灯带；联调配置可开启 USB Host 与低亮按键回显，尚不执行曲谱练习。

#include "app_common.h"

#include "board_info.h"
#include "cloud_client.h"
#include "console_cmd.h"
#include "device_id.h"
#include "log_ring.h"
#include "ota_update.h"
#include "self_test.h"
#include "status_led.h"
#include "wifi_sta.h"
#ifdef CONFIG_PIANO_USB_MIDI_INPUT
#include "piano_input.h"
#endif

#include "esp_app_desc.h"
#include "esp_log.h"
#include "nvs_flash.h"

static const char *TAG = "main";

const char *piano_fw_version(void)
{
    const esp_app_desc_t *desc;

    desc = esp_app_get_description();
    return (desc != NULL) ? desc->version : "unknown";
}

// NVS 初始化。分区版本不兼容或空间耗尽时擦除重来，配网与身份需要重新登记。
static void app_nvs_init(void)
{
    esp_err_t err;

    err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND)
    {
        ESP_LOGW(TAG, "!!! NVS 需要重建，已登记的 Wi-Fi 与设备密钥会丢失，需要重新登记");
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
}

void app_main(void)
{
    // 日志缓冲要最早挂上，否则启动阶段的关键信息远程看不到。
    ESP_ERROR_CHECK(log_ring_init());

    ESP_LOGI(TAG, "+++ 钢琴提示灯 阶段1 最小固件启动 版本=%s", piano_fw_version());

    app_nvs_init();
    ESP_ERROR_CHECK(device_id_init());

    // 外部灯带脚先置安全默认，再点板载状态灯，避免上电瞬间误驱动外部灯珠。
    status_led_ext_pin_safe();
    status_led_init();
    status_led_set(STATUS_LED_BOOT);

    board_info_log();

    ESP_ERROR_CHECK(wifi_sta_init());

    // OTA 任务要先起来：本次若是新版本试运行启动，自检与 mark valid 都在它里面。
    ESP_ERROR_CHECK(ota_update_start());
    ESP_ERROR_CHECK(cloud_client_start());
    ESP_ERROR_CHECK(console_cmd_start());
#ifdef CONFIG_PIANO_USB_MIDI_INPUT
    if (piano_input_start() != ESP_OK)
    {
        ESP_LOGE(TAG, "MIDI input task unavailable; network maintenance remains active");
    }
#endif

    if (!wifi_sta_creds_present())
    {
        ESP_LOGW(TAG, "+++ 尚未配网。串口敲 wifi-set <SSID> [口令] 登记；本地功能不受影响");
    }
    if (!device_cred_present())
    {
        ESP_LOGW(TAG, "+++ 尚未登记服务器。串口敲 dev-set <https地址> <设备密钥> 登记");
    }
}
