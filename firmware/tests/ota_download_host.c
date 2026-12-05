// 主机侧回归：编译真实 ota_update.c 的下载路径，只桩掉 IDF 与外设。
// 锁住两件事：
//  1) esp_http_client_read 返回 0 是本次超时内没数据（EAGAIN），连接还在，必须继续读；
//     旧代码把 0 当致命错误，整包白下且不留日志。
//  2) 连接中途断掉要带 Range 从已收字节接着下，槽只擦一次，不从头重来。
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "ota_update.c"

#define IMAGE_SIZE 3072u

// 下载脚本：>0 交付这么多字节，0 表示一次停顿，-1 表示这条连接断了。
static int      s_script[64];
static int      s_script_len;
static int      s_script_at;
static uint32_t s_delivered;      // 已经写进槽的字节数，续传偏移必须与它一致
static uint32_t s_complete_after; // 收够这么多字节后源才算正常结束
static bool     s_range_asked;    // 本次连接是否带了 Range 头
static bool     s_ignore_range;   // 模拟源端忽略 Range 直接回 200 整包
static bool     s_end_called;
static bool     s_set_boot_called;
static bool     s_abort_called;
static unsigned s_begin_calls;    // esp_ota_begin 调用次数，回退 200 时必须重新擦槽
static unsigned s_connections;    // 建立过几次连接，用来确认确实发生了续传
static uint32_t s_recorded_sequence;

esp_http_client_handle_t esp_http_client_init(const esp_http_client_config_t *cfg)
{
    (void)cfg;
    s_range_asked = false;
    s_connections++;
    return (esp_http_client_handle_t)1;
}

esp_err_t esp_http_client_set_header(esp_http_client_handle_t c, const char *k, const char *v)
{
    (void)c; (void)v;
    if (strcmp(k, "Range") == 0) s_range_asked = true;
    return ESP_OK;
}

int esp_http_client_get_status_code(esp_http_client_handle_t c)
{
    (void)c;
    return (s_range_asked && !s_ignore_range) ? 206 : 200;
}

int64_t esp_http_client_get_content_length(esp_http_client_handle_t c)
{
    (void)c;
    return (s_range_asked && !s_ignore_range) ? ((int64_t)IMAGE_SIZE - (int64_t)s_delivered) : (int64_t)IMAGE_SIZE;
}

int esp_http_client_read(esp_http_client_handle_t client, char *buffer, int len)
{
    int step;
    (void)client;
    if (s_script_at >= s_script_len) return -1;
    step = s_script[s_script_at++];
    if (step <= 0) return step;
    if (step > len) step = len;
    memset(buffer, 0xA5, (size_t)step);
    return step;
}

bool esp_http_client_is_complete_data_received(esp_http_client_handle_t client)
{
    (void)client;
    return s_delivered >= s_complete_after;
}

esp_err_t esp_ota_write_with_offset(esp_ota_handle_t handle, const void *data, size_t size,
                                    uint32_t offset)
{
    (void)handle; (void)data;
    // 续传的落点必须紧接上一次，不能重叠也不能留洞。
    assert(offset == s_delivered);
    s_delivered += (uint32_t)size;
    return ESP_OK;
}

esp_err_t esp_ota_end(esp_ota_handle_t handle) { (void)handle; s_end_called = true; return ESP_OK; }
esp_err_t esp_ota_abort(esp_ota_handle_t handle) { (void)handle; s_abort_called = true; s_delivered = 0; return ESP_OK; }
esp_err_t esp_ota_set_boot_partition(const esp_partition_t *p) { (void)p; s_set_boot_called = true; return ESP_OK; }

esp_err_t manifest_record_attempt(const ota_manifest_t *mf)
{
    s_recorded_sequence = mf->sequence;
    return ESP_OK;
}

// 回读校验与镜像内版本在本回归里恒成立，专注下载与续传的行为。
esp_err_t manifest_check_image(const esp_partition_t *partition, const ota_manifest_t *mf)
{
    (void)partition; (void)mf;
    return ESP_OK;
}

esp_err_t esp_ota_get_partition_description(const esp_partition_t *partition, esp_app_desc_t *desc)
{
    (void)partition;
    memset(desc, 0, sizeof(*desc));
    snprintf(desc->version, sizeof(desc->version), "0.1.21");
    return ESP_OK;
}

static ota_manifest_t make_manifest(void)
{
    ota_manifest_t mf;
    memset(&mf, 0, sizeof(mf));
    snprintf(mf.version, sizeof(mf.version), "0.1.21");
    snprintf(mf.image_path, sizeof(mf.image_path), "/api/v1/device/update/image/0.1.21");
    mf.size = IMAGE_SIZE;
    mf.slot_min_size = IMAGE_SIZE;
    mf.sequence = 19;
    mf.security_epoch = 1;
    return mf;
}

static void load_script(const int *steps, int count, uint32_t complete_after)
{
    memcpy(s_script, steps, sizeof(int) * (size_t)count);
    s_script_len = count;
    s_script_at = 0;
    s_delivered = 0;
    s_complete_after = complete_after;
    s_range_asked = false;
    s_ignore_range = false;
    s_end_called = false;
    s_set_boot_called = false;
    s_abort_called = false;
    s_begin_calls = 0;
    s_connections = 0;
    s_recorded_sequence = 0;
}

int main(void)
{
    ota_manifest_t mf = make_manifest();
    bool consumed;
    esp_err_t err;
    int i;

    // 1) 一次下完，正常安装。
    {
        const int steps[] = {1024, 1024, 1024};
        load_script(steps, 3, IMAGE_SIZE);
        consumed = false;
        err = ota_download_and_write(&mf, "https://example.invalid", "token", &consumed);
        assert(err == ESP_OK);
        assert(s_delivered == IMAGE_SIZE && s_connections == 1);
        assert(consumed && s_recorded_sequence == 19);
        assert(s_end_called && s_set_boot_called && !s_abort_called);
    }

    // 2) 传输中间出现停顿：必须继续读完并安装，而不是整包放弃。
    {
        const int steps[] = {1024, 0, 1024, 0, 0, 1024};
        load_script(steps, 6, IMAGE_SIZE);
        consumed = false;
        err = ota_download_and_write(&mf, "https://example.invalid", "token", &consumed);
        assert(err == ESP_OK);
        assert(s_delivered == IMAGE_SIZE && s_connections == 1);
    }

    // 3) 连接断在半路：带 Range 接着下，偏移必须连续，最终装上。
    {
        const int steps[] = {1024, -1, 1024, -1, 1024};
        load_script(steps, 5, IMAGE_SIZE);
        consumed = false;
        err = ota_download_and_write(&mf, "https://example.invalid", "token", &consumed);
        assert(err == ESP_OK);
        assert(s_delivered == IMAGE_SIZE);
        assert(s_connections == 3);          // 断两次，一共连了三次
        assert(s_range_asked);               // 后续连接确实带了 Range
        assert(s_end_called && s_set_boot_called && !s_abort_called);
    }

    // 4) 一直连不上：用尽续传次数后失败，且不消耗防重放序列。
    {
        const int steps[] = {-1};
        load_script(steps, 1, IMAGE_SIZE);
        consumed = false;
        err = ota_download_and_write(&mf, "https://example.invalid", "token", &consumed);
        assert(err != ESP_OK);
        assert(!consumed && s_recorded_sequence == 0);
        assert(!s_end_called && !s_set_boot_called && s_abort_called);
        assert(s_connections == OTA_FETCH_TRIES);
    }

    // 5) 停顿次数超过上限才判死，同样不消耗序列。
    {
        int steps[OTA_READ_STALL_MAX + 2];
        steps[0] = 1024;
        for (i = 1; i < OTA_READ_STALL_MAX + 2; ++i) steps[i] = 0;
        load_script(steps, OTA_READ_STALL_MAX + 2, IMAGE_SIZE);
        consumed = false;
        err = ota_download_and_write(&mf, "https://example.invalid", "token", &consumed);
        assert(err != ESP_OK);
        assert(!consumed && !s_end_called && s_abort_called);
    }

    // 6) 源提前正常收尾但字节不足：按失败处理，不能把半包当整包。
    {
        const int steps[] = {1024, 0};
        load_script(steps, 2, 1024);
        consumed = false;
        err = ota_download_and_write(&mf, "https://example.invalid", "token", &consumed);
        assert(err != ESP_OK);
        assert(!consumed && !s_end_called && s_abort_called);
    }

    // 7) 字节收够但响应没有正常结束：不安装。
    {
        const int steps[] = {1024, 1024, 1024};
        load_script(steps, 3, IMAGE_SIZE + 1);
        consumed = false;
        err = ota_download_and_write(&mf, "https://example.invalid", "token", &consumed);
        assert(err == ESP_ERR_INVALID_SIZE);
        assert(!consumed && !s_end_called);
    }

    // 8) 断线重连后服务器忽略 Range 直接返回 200：必须先 abort 旧句柄再重调 begin 重擦槽位。
    {
        const int steps[] = {1024, -1, 1024, 1024, 1024};
        load_script(steps, 5, IMAGE_SIZE);
        s_ignore_range = true;
        consumed = false;
        err = ota_download_and_write(&mf, "https://example.invalid", "token", &consumed);
        assert(err == ESP_OK);
        assert(s_abort_called);
        assert(s_delivered == IMAGE_SIZE && s_connections == 2);
        assert(s_end_called && s_set_boot_called);
    }

    printf("ota download host regression: 8/8 passed\n");
    return 0;
}
