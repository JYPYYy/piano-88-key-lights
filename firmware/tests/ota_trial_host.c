// 主机侧回归：编译真实 ota_update.c 的"新版本试运行确认"路径，只桩掉 IDF。
// 锁住一件事：新固件本地自检通过还不够，必须在期限内和服务器成功心跳一次才 mark valid；
// 到期连不上服务器就回滚。旧代码自检一过立刻 mark valid，连不上网的新版本从此回不去。
// 时钟是假的：vTaskDelay 推进 g_now_us，g_heartbeat_at_us 决定第一次成功心跳发生在什么时候。
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "ota_update.c"
#include "ota_host_steer.h"

// 与 ota_update.c 的期限一致：15 分钟。
#define TRIAL_DEADLINE_US (15LL * 60 * 1000 * 1000)
#define POLL_US           (1000LL * 1000)

// 下载路径由 ota_download_host.c 覆盖；这里只要能链接，被调用就是测试写错了。
esp_http_client_handle_t esp_http_client_init(const esp_http_client_config_t *c) { (void)c; assert(0); return NULL; }
esp_err_t esp_http_client_set_header(esp_http_client_handle_t c, const char *k, const char *v) { (void)c; (void)k; (void)v; assert(0); return ESP_FAIL; }
int esp_http_client_get_status_code(esp_http_client_handle_t c) { (void)c; assert(0); return 0; }
int64_t esp_http_client_get_content_length(esp_http_client_handle_t c) { (void)c; assert(0); return 0; }
int esp_http_client_read(esp_http_client_handle_t c, char *b, int l) { (void)c; (void)b; (void)l; assert(0); return -1; }
bool esp_http_client_is_complete_data_received(esp_http_client_handle_t c) { (void)c; assert(0); return false; }
esp_err_t esp_ota_write_with_offset(esp_ota_handle_t h, const void *d, size_t n, uint32_t o) { (void)h; (void)d; (void)n; (void)o; assert(0); return ESP_FAIL; }
esp_err_t esp_ota_end(esp_ota_handle_t h) { (void)h; assert(0); return ESP_FAIL; }
esp_err_t esp_ota_abort(esp_ota_handle_t h) { (void)h; assert(0); return ESP_FAIL; }
esp_err_t esp_ota_set_boot_partition(const esp_partition_t *p) { (void)p; assert(0); return ESP_FAIL; }
esp_err_t esp_ota_get_partition_description(const esp_partition_t *p, esp_app_desc_t *d) { (void)p; (void)d; assert(0); return ESP_FAIL; }
esp_err_t manifest_record_attempt(const ota_manifest_t *m) { (void)m; assert(0); return ESP_FAIL; }
esp_err_t manifest_check_image(const esp_partition_t *p, const ota_manifest_t *m) { (void)p; (void)m; assert(0); return ESP_FAIL; }

static void reset(esp_ota_img_states_t state, esp_err_t self_test, int64_t heartbeat_at_us)
{
    g_running_state = state;
    g_self_test_result = self_test;
    g_mark_valid_result = ESP_OK;
    g_heartbeat_ok = 0;
    g_now_us = 0;
    g_heartbeat_at_us = heartbeat_at_us;
    g_mark_valid_calls = 0;
    g_mark_invalid_calls = 0;
    g_mark_valid_at_us = -1;
    g_mark_invalid_at_us = -1;
    s_pending_verify = false;
    s_busy = false;
    s_request_pending = false;
    s_target_version[0] = '\0';
}

int main(void)
{
    // 1) 不是试运行启动（已生效的版本）：什么都不做。
    reset(ESP_OTA_IMG_VALID, ESP_OK, -1);
    ota_handle_pending_verify();
    assert(g_mark_valid_calls == 0 && g_mark_invalid_calls == 0);
    assert(!ota_update_pending_verify());

    // 2) 试运行 + 本地自检失败：立即回滚，不 mark valid。
    reset(ESP_OTA_IMG_PENDING_VERIFY, ESP_FAIL, 0);
    ota_handle_pending_verify();
    assert(g_mark_valid_calls == 0 && g_mark_invalid_calls == 1);
    assert(g_mark_invalid_at_us == 0);

    // 3) 发布阻断回归：自检通过，但始终连不上服务器。
    //    绝不能 mark valid；到期必须回滚，而且不能拖过期限太久。
    reset(ESP_OTA_IMG_PENDING_VERIFY, ESP_OK, -1);
    ota_handle_pending_verify();
    assert(g_mark_valid_calls == 0);
    assert(g_mark_invalid_calls == 1);
    assert(g_mark_invalid_at_us >= TRIAL_DEADLINE_US);
    assert(g_mark_invalid_at_us <= TRIAL_DEADLINE_US + POLL_US);
    // 回滚没真正发生（桩返回失败）时仍保持待确认：不接受新的更新，不会冲掉旧槽。
    assert(ota_update_pending_verify());
    assert(ota_update_request("0.1.99") == ESP_ERR_INVALID_STATE);

    // 4) 自检通过，3 分钟后第一次心跳成功：此时才 mark valid，之前不能。
    reset(ESP_OTA_IMG_PENDING_VERIFY, ESP_OK, 3LL * 60 * 1000 * 1000);
    ota_handle_pending_verify();
    assert(g_mark_valid_calls == 1 && g_mark_invalid_calls == 0);
    assert(g_mark_valid_at_us >= 3LL * 60 * 1000 * 1000);
    assert(g_mark_valid_at_us <= 3LL * 60 * 1000 * 1000 + POLL_US);
    assert(!ota_update_pending_verify());

    // 5) 心跳刚好赶在期限前一秒：算通过。
    reset(ESP_OTA_IMG_PENDING_VERIFY, ESP_OK, TRIAL_DEADLINE_US - POLL_US);
    ota_handle_pending_verify();
    assert(g_mark_valid_calls == 1 && g_mark_invalid_calls == 0);

    // 6) 自检跑完时心跳已经成功过：立即 mark valid，不多等。
    reset(ESP_OTA_IMG_PENDING_VERIFY, ESP_OK, 0);
    g_heartbeat_ok = 1;
    ota_handle_pending_verify();
    assert(g_mark_valid_calls == 1 && g_mark_valid_at_us == 0);
    assert(g_mark_invalid_calls == 0);

    // 7) 心跳成功但 mark valid 本身失败：保持待确认，下次复位由 bootloader 回滚。
    reset(ESP_OTA_IMG_PENDING_VERIFY, ESP_OK, 0);
    g_heartbeat_ok = 1;
    g_mark_valid_result = ESP_FAIL;
    ota_handle_pending_verify();
    assert(g_mark_valid_calls == 1 && g_mark_invalid_calls == 0);
    assert(ota_update_pending_verify());

    printf("ota trial verify host regression: 7/7 passed\n");
    return 0;
}
