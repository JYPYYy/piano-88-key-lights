#include <stdio.h>
#include <string.h>

#include "console_cmd.h"

#include "board_info.h"
#include "cloud_client.h"
#include "device_id.h"
#include "log_ring.h"
#include "ota_update.h"
#include "manifest_verify.h"
#include "self_test.h"
#include "wifi_sta.h"

#include "esp_console.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "esp_system.h"

static const char *TAG = "console";

static int cmd_board_info(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    board_info_log();
    return 0;
}

// 登记 Wi-Fi。口令是可选参数，开放网络留空即可。
// 口令只写 NVS 与驱动配置，不打印、不进日志缓冲。
static int cmd_wifi_set(int argc, char **argv)
{
    esp_err_t err;

    if (argc < 2 || argc > 3)
    {
        printf("用法: wifi-set <SSID> [口令]\n");
        return 1;
    }
    err = wifi_sta_creds_save(argv[1], (argc == 3) ? argv[2] : "");
    if (err != ESP_OK)
    {
        printf("登记失败 err=0x%x\n", err);
        return 1;
    }
    printf("已登记 SSID=%s，正在连接（口令不回显）\n", argv[1]);
    return 0;
}

static int cmd_wifi_clear(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    printf(wifi_sta_creds_clear() == ESP_OK ? "已清除配网信息\n" : "清除失败\n");
    return 0;
}

// 登记服务器地址与本设备 bootstrap 密钥。只接受 https 地址。
static int cmd_dev_set(int argc, char **argv)
{
    esp_err_t err;

    if (argc != 3)
    {
        printf("用法: dev-set <https://主机名> <本设备密钥>\n");
        return 1;
    }
    err = device_cred_save(argv[1], argv[2]);
    if (err != ESP_OK)
    {
        printf("登记失败 err=0x%x（地址必须以 https:// 开头）\n", err);
        return 1;
    }
    printf("已登记服务器（密钥不回显）\n");
    return 0;
}

static int cmd_dev_clear(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    printf(device_cred_clear() == ESP_OK ? "已清除服务器登记\n" : "清除失败\n");
    return 0;
}

static int cmd_ota_status(int argc, char **argv)
{
    const esp_partition_t *running;
    const esp_partition_t *next;
    uint32_t sequence;
    uint32_t epoch;
    esp_err_t floor_err;

    (void)argc;
    (void)argv;

    running = esp_ota_get_running_partition();
    next = esp_ota_get_next_update_partition(NULL);

    floor_err = manifest_read_floor(&sequence, &epoch);
    if (floor_err == ESP_OK)
    {
        printf("OTA序列下限: %lu\n安全等级下限: %lu\n",
               (unsigned long)sequence, (unsigned long)epoch);
    }
    else
    {
        printf("OTA下限读取失败: 0x%x\n", (unsigned)floor_err);
    }
    printf("当前版本: %s\n", piano_fw_version());
    printf("运行槽:   %s\n", (running != NULL) ? running->label : "未知");
    printf("待写槽:   %s\n", (next != NULL) ? next->label : "无");
    printf("试运行待确认: %s\n", ota_update_pending_verify() ? "是" : "否");
    printf("正在更新: %s\n", ota_update_busy() ? "是" : "否");
    printf("设备ID:   %s\n", device_id_get());
    printf("已登记服务器: %s\n", device_cred_present() ? "是" : "否");
    printf("Wi-Fi:    %s  断线次数=%lu\n",
           wifi_sta_is_connected() ? "已连接" : "未连接",
           (unsigned long)wifi_sta_disconnect_count());
    printf("在线:     %s  成功心跳=%lu\n",
           cloud_client_is_online() ? "是" : "否",
           (unsigned long)cloud_client_heartbeat_ok());
    printf("时钟同步: %s\n", cloud_client_time_synced() ? "是" : "否");
    printf("日志缓冲: 待传=%u 累计丢弃=%lu\n",
           (unsigned)cloud_client_log_pending(), (unsigned long)cloud_client_log_dropped());
    printf("日志环丢弃: 缓冲覆盖=%lu 取锁失败=%lu\n",
           (unsigned long)log_ring_dropped_overflow(), (unsigned long)log_ring_dropped_lock());
    return 0;
}

// 手动切回另一个槽。新版本自检通过但网络功能坏掉时的串口自救入口。
static int cmd_ota_rollback(int argc, char **argv)
{
    esp_err_t err;

    (void)argc;
    (void)argv;

    err = ota_update_rollback();
    if (err != ESP_OK)
    {
        printf("切换失败 err=0x%x（另一槽无有效应用时会拒绝）\n", err);
        return 1;
    }
    printf("已切换启动槽，请复位生效\n");
    return 0;
}

static int cmd_log_level(int argc, char **argv)
{
    if (argc != 2)
    {
        printf("用法: log-level <error|warn|info>\n");
        return 1;
    }
    if (strcmp(argv[1], "error") == 0)
    {
        esp_log_level_set("*", ESP_LOG_ERROR);
    }
    else if (strcmp(argv[1], "warn") == 0)
    {
        esp_log_level_set("*", ESP_LOG_WARN);
    }
    else if (strcmp(argv[1], "info") == 0)
    {
        esp_log_level_set("*", ESP_LOG_INFO);
    }
    else
    {
        printf("只支持 error / warn / info\n");
        return 1;
    }
    printf("已设置日志级别 %s\n", argv[1]);
    return 0;
}

static int cmd_reboot(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    printf("重启中\n");
    esp_restart();
    return 0;
}

#if CONFIG_PIANO_CONSOLE_DEBUG_CMDS
static int cmd_selftest(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    printf(self_test_run() == ESP_OK ? "自检通过\n" : "自检失败\n");
    return 0;
}
#endif

#ifdef CONFIG_PIANO_WUYA_BENCH
#include "piano_input.h"
#include <inttypes.h>
static int cmd_practice(int argc, char **argv)
{
    piano_practice_request_t request = {0};
    char extra;
    if (argc == 2 && strcmp(argv[1], "pause") == 0)
        return piano_input_practice_request(&request) == ESP_OK ? 0 : 1;
    if (argc != 3 || strcmp(argv[1], "confirm-released") != 0 ||
        sscanf(argv[2], "%" SCNu64 ":%" SCNu64 ":%" SCNu64 ":%" SCNu64 "%c",
               &request.request_id, &request.load_id, &request.input_epoch,
               &request.sequence, &extra) != 4)
    {
        printf("practice pause | practice confirm-released request:load:epoch:sequence\n");
        return 1;
    }
    request.confirm_released = true;
    printf("Queued request only; inspect practice accepted log for execution result.\n");
    return piano_input_practice_request(&request) == ESP_OK ? 0 : 1;
}
#endif

static void console_register_all(void)
{
    const esp_console_cmd_t cmds[] = {
#ifdef CONFIG_PIANO_WUYA_BENCH
        { .command = "practice", .help = "Bench manual release confirmation or pause", .func = cmd_practice },
#endif
        { .command = "board-info",   .help = "打印芯片/Flash/PSRAM/堆/分区/复位原因", .func = cmd_board_info },
        { .command = "wifi-set",     .help = "登记 Wi-Fi: wifi-set <SSID> [口令]",     .func = cmd_wifi_set },
        { .command = "wifi-clear",   .help = "清除配网信息",                          .func = cmd_wifi_clear },
        { .command = "dev-set",      .help = "登记服务器: dev-set <https地址> <密钥>", .func = cmd_dev_set },
        { .command = "dev-clear",    .help = "清除服务器登记",                        .func = cmd_dev_clear },
        { .command = "ota-status",   .help = "查看版本/槽/在线/日志缓冲状态",         .func = cmd_ota_status },
        { .command = "ota-rollback", .help = "切回另一个 OTA 槽，复位后生效",         .func = cmd_ota_rollback },
        { .command = "log-level",    .help = "设置日志级别 error|warn|info",          .func = cmd_log_level },
        { .command = "reboot",       .help = "立即重启",                              .func = cmd_reboot },
#if CONFIG_PIANO_CONSOLE_DEBUG_CMDS
        { .command = "selftest",     .help = "手动跑一次本地自检",                    .func = cmd_selftest },
#endif
    };
    size_t i;

    for (i = 0; i < sizeof(cmds) / sizeof(cmds[0]); i++)
    {
        ESP_ERROR_CHECK(esp_console_cmd_register(&cmds[i]));
    }
}

esp_err_t console_cmd_start(void)
{
    esp_console_repl_t         *repl = NULL;
    esp_console_repl_config_t   repl_cfg = ESP_CONSOLE_REPL_CONFIG_DEFAULT();
    esp_err_t                   err;

    repl_cfg.prompt = "piano>";
    repl_cfg.max_cmdline_length = 160;

#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
    {
        esp_console_dev_usb_serial_jtag_config_t dev_cfg =
            ESP_CONSOLE_DEV_USB_SERIAL_JTAG_CONFIG_DEFAULT();
        err = esp_console_new_repl_usb_serial_jtag(&dev_cfg, &repl_cfg, &repl);
    }
#else
    {
        esp_console_dev_uart_config_t dev_cfg = ESP_CONSOLE_DEV_UART_CONFIG_DEFAULT();
        err = esp_console_new_repl_uart(&dev_cfg, &repl_cfg, &repl);
    }
#endif
    if (err != ESP_OK)
    {
        ESP_LOGE(TAG, "!!! 控制台启动失败 err=0x%x", err);
        return err;
    }

    esp_console_register_help_command();
    console_register_all();

    return esp_console_start_repl(repl);
}
