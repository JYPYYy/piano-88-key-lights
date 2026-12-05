#include "quality_link.h"

#include "quality_network_lease.h"
#include "cloud_client.h"
#include "device_id.h"
#include "quality_report.h"
#include "practice_score.h"
#include "cJSON.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

#include <inttypes.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#define QUALITY_LINK_PATH        "/api/v1/device/quality/sync"
// 卡住期间隔多久重说一次"还在失败"。太密会刷屏，太疏又等于没有。
#define QUALITY_LINK_COMPLAIN_US 60000000ULL
// 每条事件按两个 uint64 + MIDI 字段预留 112 字节，另留 held/元数据余量。
#define QUALITY_LINK_REPORT_MAX (QUALITY_REPORT_MAX + PIANO_LIVE_CAPACITY * 112 + 1024)
#define QUALITY_LINK_RESP_MAX    4096
#define QUALITY_LINK_STACK       8192
#define QUALITY_LINK_PRIO        4
#define QUALITY_LINK_BUSY_MS     600    // 会话活跃或租约未到期时 600ms 保活，按键与状态变化走信号量秒醒
#define QUALITY_LINK_IDLE_MS     1500   // 电钢琴 USB 已连但无活跃会话时 1.5s 轻轮询
#define QUALITY_LINK_STANDBY_MS  5000   // 电钢琴断电（USB 未连）时 5s 低频待机，插电秒醒
#define QUALITY_LINK_OFFLINE_MS  5000
#define QUALITY_LINK_MIN_GAP_MS  40     // 40ms 和弦合并窗口，避免双手齐奏连发多次请求

static const char *TAG = "quality_link";

static SemaphoreHandle_t s_lock;
static SemaphoreHandle_t s_wake_sem;
static quality_check_t s_published;       // 输入 owner 的最近一份快照副本
static bool s_light_fault;
static quality_report_meta_t s_live_input;
static piano_live_events_t s_live_events; // 与采样时间一起在 s_lock 下发布。
static uint64_t s_events_sampled_us;
static bool s_has_events;
static bool s_has_snapshot;
static uint64_t s_snapshot_sequence;
static uint64_t s_ack_id;
static quality_ack_t s_ack_status;
static quality_link_command_t s_pending;  // 只保留最新一条；旧命令过期比迟到执行安全
static bool s_pending_valid;
static uint64_t s_sync_complained_at;     // 上一次抱怨的时间，避免刷屏
static uint32_t s_sync_failures;          // 连续同步失败次数，成功即清零
static uint32_t s_sync_fail_total;        // 从上电起累计失败次数，只增不减
static int      s_sync_last_status;       // 上一次失败的状态码，没在失败时为 0
static quality_network_lease_t s_lease;   // 本机时间基准；通道卡死时最迟在宽限末尾自然到期
static char s_boot_id[17];
static char s_session_id[QUALITY_LINK_SESSION_MAX];
static bool s_started;

static void quality_link_boot_id_init(void)
{
    snprintf(s_boot_id, sizeof(s_boot_id), "%08" PRIx32 "%08" PRIx32,
             esp_random(), esp_random());
}

const char *quality_link_boot_id(void)
{
    return s_boot_id;
}

static void quality_link_wake(void)
{
    if (s_wake_sem != NULL)
    {
        xSemaphoreGive(s_wake_sem);
    }
}

void quality_link_publish(const quality_check_t *check, bool light_fault, bool input_connected,
                          uint64_t epoch, uint64_t sequence, const int16_t pedals[3],
                          const piano_live_events_t *live)
{
    bool wake = false;

    if (s_lock == NULL || check == NULL || pedals == NULL)
    {
        return;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    wake = !s_has_snapshot ||
           check->active != s_published.active ||
           check->interrupted != s_published.interrupted ||
           check->mode != s_published.mode ||
           check->follow_index != s_published.follow_index ||
           check->follow_total != s_published.follow_total ||
           light_fault != s_light_fault ||
           input_connected != s_live_input.input_connected ||
           epoch != s_live_input.live_input_epoch ||
           sequence != s_live_input.live_input_sequence ||
           memcmp(pedals, s_live_input.live_pedals, sizeof(s_live_input.live_pedals)) != 0 ||
           (live != NULL && (!s_has_events || live->sequence != s_live_events.sequence ||
                             live->connected != s_live_events.connected));
    s_published = *check;
    s_light_fault = light_fault;
    s_live_input.input_connected = input_connected;
    s_live_input.live_input_epoch = epoch;
    s_live_input.live_input_sequence = sequence;
    s_live_input.live_sampled_us = (uint64_t)esp_timer_get_time();
    memcpy(s_live_input.live_pedals, pedals, sizeof(s_live_input.live_pedals));
    if (live != NULL)
    {
        s_live_events = *live;
        s_events_sampled_us = s_live_input.live_sampled_us;
        s_has_events = true;
    }
    s_has_snapshot = true;
    if (wake)
    {
        quality_link_wake();
    }
    xSemaphoreGive(s_lock);
}

void quality_link_publish_events(const piano_live_events_t *live)
{
    bool wake = false;

    if (s_lock == NULL || live == NULL) return;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    wake = !s_has_events || live->sequence != s_live_events.sequence ||
           live->connected != s_live_events.connected;
    s_live_events = *live;
    s_events_sampled_us = (uint64_t)esp_timer_get_time();
    s_has_events = true;
    if (wake)
    {
        quality_link_wake();
    }
    xSemaphoreGive(s_lock);
}

bool quality_link_take(quality_link_command_t *command, uint32_t *lease_ms)
{
    bool taken = false;
    uint64_t now;

    if (lease_ms == NULL) return false;
    *lease_ms = 0;
    if (s_lock == NULL || command == NULL)
    {
        return false;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    now = (uint64_t)esp_timer_get_time();
    // 停止命令与同一响应的零租约必须一起交给输入任务。
    *lease_ms = quality_network_remaining_ms(&s_lease, now);
    if (s_pending_valid)
    {
        *command = s_pending;
        s_pending_valid = false;
        taken = true;
    }
    xSemaphoreGive(s_lock);
    return taken;
}

void quality_link_ack(uint64_t id, bool executed)
{
    if (s_lock == NULL)
    {
        return;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_ack_id = id;
    s_ack_status = executed ? QUALITY_ACK_EXECUTED : QUALITY_ACK_REJECTED;
    quality_link_wake();
    xSemaphoreGive(s_lock);
}

void quality_link_sync_health(uint32_t *failures, int *last_status, uint32_t *total)
{
    if (s_lock != NULL) xSemaphoreTake(s_lock, portMAX_DELAY);
    if (failures != NULL) *failures = s_sync_failures;
    if (last_status != NULL) *last_status = s_sync_last_status;
    if (total != NULL) *total = s_sync_fail_total;
    if (s_lock != NULL) xSemaphoreGive(s_lock);
}

// 该不该再说一次"同步还在失败"。状态码变了就说；一直没变也每分钟说一次——
// 只在变化时说的话，通道死掉之后就再没有声音了：0.1.28 那次 422 把整条通道
// 打死了十分钟，日志里只有一条孤零零的记录，事后根本查不出发生过什么。
static bool sync_should_complain(int status, int previous)
{
    uint64_t now = (uint64_t)esp_timer_get_time();

    if (status != previous || now - s_sync_complained_at >= QUALITY_LINK_COMPLAIN_US)
    {
        s_sync_complained_at = now;
        return true;
    }
    return false;
}

uint32_t quality_link_lease_ms(void)
{
    uint32_t remaining;

    if (s_lock == NULL)
    {
        return 0;
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    remaining = quality_network_remaining_ms(&s_lease, (uint64_t)esp_timer_get_time());
    xSemaphoreGive(s_lock);
    return remaining;
}

// 只追加固定字段与整数，不为每条事件分配 cJSON 节点；不足时绝不发送半截报文。
static bool quality_link_append(char *json, size_t size, size_t *used, const char *format, ...)
{
    int written;
    va_list args;
    if (*used >= size) return false;
    va_start(args, format);
    written = vsnprintf(json + *used, size - *used, format, args);
    va_end(args);
    if (written < 0 || (size_t)written >= size - *used) return false;
    *used += (size_t)written;
    return true;
}

static size_t quality_link_events_json(char *json, size_t size, size_t length,
                                      const piano_live_events_t *live, uint64_t sampled_us)
{
    unsigned i;
    unsigned index;
    bool first = true;
    size_t used;
    const piano_live_event_t *event;

    if (!length || length >= size || json[length - 1] != '}' ||
        live->count > PIANO_LIVE_CAPACITY || live->next >= PIANO_LIVE_CAPACITY) return 0;
    used = length - 1;
    if (!quality_link_append(json, size, &used,
        ",\"live_events\":{\"epoch\":%" PRIu64 ",\"sequence\":%" PRIu64
        ",\"connected\":%s,\"overflow\":%s,\"sampled_us\":%" PRIu64 ",\"events\":[",
        live->epoch, live->sequence, live->connected ? "true" : "false",
        live->overflow ? "true" : "false", sampled_us)) return 0;
    index = (live->next + PIANO_LIVE_CAPACITY - live->count) % PIANO_LIVE_CAPACITY;
    for (i = 0; i < live->count; i++)
    {
        event = &live->events[(index + i) % PIANO_LIVE_CAPACITY];
        if (!quality_link_append(json, size, &used,
            "%s{\"sequence\":%" PRIu64 ",\"time_us\":%" PRIu64 ",\"note\":%u,\"velocity\":%u}",
            i ? "," : "", event->sequence, event->time_us,
            (unsigned)event->note, (unsigned)event->velocity)) return 0;
    }
    if (!quality_link_append(json, size, &used, "],\"held\":[")) return 0;
    for (i = 0; i < 88; i++)
    {
        if (!live->held[i]) continue;
        if (!quality_link_append(json, size, &used, "%s%u", first ? "" : ",", i + 21)) return 0;
        first = false;
    }
    if (!quality_link_append(json, size, &used, "]}}")) return 0;
    return used;
}

// 把当前快照拼成 JSON。返回 0 表示还没有可上报的快照或拼装失败。
static size_t quality_link_build(char *json, size_t size, bool *active, bool *input_connected)
{
    // 仅通道任务调用；事件环约 3KB，放静态存储，避免压满 8KB 任务栈。
    static piano_live_events_t events;
    quality_report_meta_t meta;
    quality_check_t copy;
    bool light_fault;
    bool ready;
    bool has_events;
    uint64_t sampled_us;
    size_t length;

    *active = false;
    *input_connected = false;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    ready = s_has_snapshot;
    copy = s_published;
    light_fault = s_light_fault;
    meta = s_live_input;
    events = s_live_events;
    sampled_us = s_events_sampled_us;
    has_events = s_has_events;
    meta.snapshot_sequence = ++s_snapshot_sequence;
    meta.ack_id = s_ack_id;
    meta.ack_status = s_ack_status;
    meta.session_id = s_session_id;
    if (s_wake_sem != NULL)
    {
        (void)xSemaphoreTake(s_wake_sem, 0);
    }
    xSemaphoreGive(s_lock);
    if (!ready)
    {
        return 0;
    }
    meta.boot_id = s_boot_id;
    meta.firmware = piano_fw_version();
    meta.light_fault = light_fault;
    *active = copy.active;
    *input_connected = meta.input_connected;
    length = quality_report_json(&copy, &meta, (uint64_t)esp_timer_get_time(), json, size);
    if (!length || !has_events) return length;
    return quality_link_events_json(json, size, length, &events, sampled_us);
}

// 解析服务器回执：租约、当前会话，以及最多一条待执行命令。
static void quality_link_apply(const char *response, uint64_t request_at)
{
    cJSON *root;
    cJSON *lease;
    cJSON *session;
    cJSON *command;
    cJSON *item;
    quality_link_command_t parsed;
    bool valid = false;
    uint32_t lease_ms = 0;
    uint64_t deadline;
    unsigned i;

    root = cJSON_Parse(response);
    if (root == NULL)
    {
        // 200 但报文不是 JSON（网关错误页、空报文）同样是"报文无效"：立即撤销，不给宽限。
        xSemaphoreTake(s_lock, portMAX_DELAY);
        quality_network_revoke(&s_lease);
        s_pending_valid = false;
        xSemaphoreGive(s_lock);
        return;
    }
    item = cJSON_GetObjectItem(root, "protocol");
    if (!cJSON_IsNumber(item) || item->valuedouble != 1) goto invalid;
    item = cJSON_GetObjectItem(root, "boot_id");
    if (!cJSON_IsString(item) || strcmp(item->valuestring, s_boot_id) != 0) goto invalid;
    session = cJSON_GetObjectItem(root, "session_id");
    if (!cJSON_IsString(session) || strlen(session->valuestring) >= QUALITY_LINK_SESSION_MAX) goto invalid;
    lease = cJSON_GetObjectItem(root, "lease_ms");
    if (!cJSON_IsNumber(lease) || !(lease->valuedouble >= 0 && lease->valuedouble <= 3000)) goto invalid;
    lease_ms = (uint32_t)lease->valuedouble;
    if (lease->valuedouble != (double)lease_ms || (lease_ms && !session->valuestring[0])) goto invalid;
    memset(&parsed, 0, sizeof(parsed));
    session = cJSON_GetObjectItem(root, "session_id");
    command = cJSON_GetObjectItem(root, "command");
    if (cJSON_IsObject(command))
    {
        item = cJSON_GetObjectItem(command, "id");
        if (cJSON_IsNumber(item) && item->valuedouble >= 1 && item->valuedouble <= 9007199254740991.0 &&
            item->valuedouble == (double)(uint64_t)item->valuedouble)
        {
            parsed.id = (uint64_t)item->valuedouble;
            item = cJSON_GetObjectItem(command, "action");
            if (cJSON_IsString(item))
            {
                valid = true;
                if (strcmp(item->valuestring, "start") == 0)
                {
                    parsed.action = QUALITY_LINK_START;
                }
                else if (strcmp(item->valuestring, "stop") == 0)
                {
                    parsed.action = QUALITY_LINK_STOP;
                }
                else if (strcmp(item->valuestring, "mode") == 0)
                {
                    parsed.action = QUALITY_LINK_MODE;
                }
                else if (strcmp(item->valuestring, "brightness") == 0)
                {
                    parsed.action = QUALITY_LINK_BRIGHTNESS;
                }
                else if (strcmp(item->valuestring, "calibration_preview") == 0)
                {
                    parsed.action = QUALITY_LINK_CALIBRATION_PREVIEW;
                }
                else if (strcmp(item->valuestring, "calibration_restore") == 0)
                {
                    parsed.action = QUALITY_LINK_CALIBRATION_RESTORE;
                }
                else if (strcmp(item->valuestring, "calibrate") == 0)
                {
                    parsed.action = QUALITY_LINK_CALIBRATE;
                }
                else
                {
                    valid = false;
                }
            }
        }
    }
    if (valid)
    {
        item = cJSON_GetObjectItem(command, "local_test");
        if (item != NULL && (!cJSON_IsBool(item) || parsed.action != QUALITY_LINK_START)) goto invalid;
        parsed.local_test = cJSON_IsTrue(item);
        if (parsed.action == QUALITY_LINK_BRIGHTNESS)
        {
            item = cJSON_GetObjectItem(command, "brightness");
            if (!cJSON_IsNumber(item) || !(item->valuedouble >= 0 && item->valuedouble <= QUALITY_MAX_LEVEL) ||
                item->valuedouble != (double)(uint8_t)item->valuedouble) goto invalid;
            parsed.brightness = (uint8_t)item->valuedouble;
        }
        item = cJSON_GetObjectItem(command, "mode");
        parsed.mode = quality_mode_from_name(cJSON_IsString(item) ? item->valuestring : NULL);
        item = cJSON_GetObjectItem(command, "color");
        if (!cJSON_IsArray(item) || cJSON_GetArraySize(item) != 3) goto invalid;
        for (i = 0; i < 3; i++)
        {
            cJSON *channel = cJSON_IsArray(item) ? cJSON_GetArrayItem(item, (int)i) : NULL;
            if (!cJSON_IsNumber(channel) || !(channel->valuedouble >= 0 &&
                channel->valuedouble <= QUALITY_MAX_LEVEL) ||
                channel->valuedouble != (double)(uint8_t)channel->valuedouble) goto invalid;
            // 上限在这里再挡一次；出灯层还会强制限幅。
            parsed.color[i] = (cJSON_IsNumber(channel) && channel->valuedouble >= 0 &&
                               channel->valuedouble <= QUALITY_MAX_LEVEL)
                              ? (uint8_t)channel->valuedouble : 0;
        }
        if (parsed.action == QUALITY_LINK_CALIBRATE || parsed.action == QUALITY_LINK_CALIBRATION_PREVIEW)
        {
            cJSON *calibration = cJSON_GetObjectItem(command, "calibration");
            cJSON *anchors = cJSON_GetObjectItem(calibration, "anchors");
            cJSON *offsets = cJSON_GetObjectItem(calibration, "offsets");
            cJSON *width = cJSON_GetObjectItem(calibration, "width");
            float centres[88];
            if (!cJSON_IsArray(anchors) || cJSON_GetArraySize(anchors) != 3 ||
                !cJSON_IsArray(offsets) || cJSON_GetArraySize(offsets) != 88 ||
                !cJSON_IsNumber(width) || (width->valuedouble != 3 && width->valuedouble != 4)) goto invalid;
            parsed.calibration.width = (uint8_t)width->valuedouble;
            for (i = 0; i < 91; i++)
            {
                cJSON *value = cJSON_GetArrayItem(i < 3 ? anchors : offsets, i < 3 ? (int)i : (int)i - 3);
                if (!cJSON_IsNumber(value) || !isfinite(value->valuedouble)) goto invalid;
                if (i < 3) parsed.calibration.anchors[i] = (float)value->valuedouble;
                else parsed.calibration.offsets[i - 3] = (float)value->valuedouble;
            }
            if (!piano_key_centres(&parsed.calibration, centres)) goto invalid;
        }
        if (parsed.mode == QUALITY_LOCATE)
        {
            item = cJSON_GetObjectItem(command, "targets");
            if (!cJSON_IsArray(item) || cJSON_GetArraySize(item) < 1 || cJSON_GetArraySize(item) > QUALITY_LOCATE_MAX_TARGETS) goto invalid;
            parsed.target_count = (uint8_t)cJSON_GetArraySize(item);
            for (i = 0; i < parsed.target_count; i++)
            {
                cJSON *note = cJSON_GetArrayItem(item, (int)i);
                unsigned j;
                if (!cJSON_IsNumber(note) || !(note->valuedouble >= 21 && note->valuedouble <= 108) ||
                    note->valuedouble != (double)(uint8_t)note->valuedouble) goto invalid;
                parsed.target_notes[i] = (uint8_t)note->valuedouble;
                for (j = 0; j < i; j++) if (parsed.target_notes[j] == parsed.target_notes[i]) goto invalid;
            }
        }
        item = cJSON_GetObjectItem(command, "follow_start_us");
        if (item != NULL)
        {
            if (parsed.mode != QUALITY_FOLLOW || !cJSON_IsNumber(item) ||
                !(item->valuedouble >= 0 && item->valuedouble <= 9007199254740991.0) ||
                item->valuedouble != (double)(uint64_t)item->valuedouble) goto invalid;
            parsed.follow_start_us = (uint64_t)item->valuedouble;
        }
        item = cJSON_GetObjectItem(command, "session_id");
        if (cJSON_IsString(item))
        {
            snprintf(parsed.session_id, sizeof(parsed.session_id), "%s", item->valuestring);
        }
    }
    if (cJSON_IsObject(command))
    {
        item = cJSON_GetObjectItem(command, "session_id");
        if (!valid || !cJSON_IsString(item) || strlen(item->valuestring) >= sizeof(parsed.session_id)) goto invalid;
        if (parsed.action != QUALITY_LINK_STOP &&
            (!lease_ms || strcmp(parsed.session_id, session->valuestring) != 0)) goto invalid;
    }
    parsed.deadline_us = request_at + (uint64_t)lease_ms * 1000ULL;
    if (valid && parsed.action != QUALITY_LINK_STOP)
    {
        item = cJSON_GetObjectItem(command, "deadline_ms");
        if (item != NULL)
        {
            if (!cJSON_IsNumber(item) || !(item->valuedouble >= 0 && item->valuedouble <= 3000) ||
                item->valuedouble != (double)(uint32_t)item->valuedouble) goto invalid;
            deadline = request_at + (uint64_t)item->valuedouble * 1000ULL;
            if (deadline < parsed.deadline_us) parsed.deadline_us = deadline;
        }
    }
    if (valid && parsed.action != QUALITY_LINK_STOP &&
        (uint64_t)esp_timer_get_time() >= parsed.deadline_us) valid = false;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_pending_valid = false;
    quality_network_grant(&s_lease, request_at, lease_ms);
    {
        cJSON *practice = cJSON_GetObjectItem(root, "practice");
        if (cJSON_IsObject(practice))
        {
            cJSON *score = cJSON_GetObjectItem(practice, "score_id");
            cJSON *groups = cJSON_GetObjectItem(practice, "group_count");
            cJSON *pages = cJSON_GetObjectItem(practice, "page_count");
            if (cJSON_IsString(score) && cJSON_IsNumber(groups) && cJSON_IsNumber(pages))
            {
                practice_score_note_assignment(score->valuestring, (uint16_t)groups->valuedouble,
                                               (uint16_t)pages->valuedouble);
            }
        }
    }
    if (cJSON_IsString(session))
    {
        snprintf(s_session_id, sizeof(s_session_id), "%s", session->valuestring);
    }
    else
    {
        s_session_id[0] = '\0';
    }
    if (valid)
    {
        s_pending = parsed;
        s_pending_valid = true;
    }
    xSemaphoreGive(s_lock);
    cJSON_Delete(root);
    return;
invalid:
    xSemaphoreTake(s_lock, portMAX_DELAY);
    quality_network_revoke(&s_lease);
    s_pending_valid = false;
    xSemaphoreGive(s_lock);
    cJSON_Delete(root);
}

static void quality_link_task(void *arg)
{
    static char json[QUALITY_LINK_REPORT_MAX];
    esp_http_client_handle_t connection = NULL;
    static char response[QUALITY_LINK_RESP_MAX];
    char token[PIANO_TOKEN_MAX];
    size_t length;
    bool active = false;
    bool input_connected = false;
    bool can_wake = false;
    int status;
    int previous = 0;
    uint32_t wait_ms;
    uint64_t request_at = 0;
    uint64_t elapsed_us;
    uint64_t since_req_us;
    uint64_t timing_logged_at = 0;
    uint32_t lease_before;
    uint32_t gap_ms;

    (void)arg;
    for (;;)
    {
        wait_ms = QUALITY_LINK_OFFLINE_MS;
        can_wake = false;
        if (device_token_copy(token, sizeof(token)))
        {
            length = quality_link_build(json, sizeof(json), &active, &input_connected);
            if (length > 0)
            {
                lease_before = quality_link_lease_ms();
                request_at = (uint64_t)esp_timer_get_time();
                status = cloud_client_request_reuse(&connection, HTTP_METHOD_POST, QUALITY_LINK_PATH, token,
                                              json, response, sizeof(response));
                if (status == 200)
                {
                    if (s_sync_failures > 0)
                    {
                        ESP_LOGW(TAG, "[state] 质检同步恢复，此前连续失败 %" PRIu32
                                 " 次（最后 status=%d，本次上电累计 %" PRIu32 " 次）",
                                 s_sync_failures, s_sync_last_status, s_sync_fail_total);
                    }
                    s_sync_failures = 0;
                    s_sync_last_status = 0;
                    quality_link_apply(response, request_at);
                }
                else
                {
                    xSemaphoreTake(s_lock, portMAX_DELAY);
                    // 瞬态失败不续租，租约靠上一次成功联系的宽限撑过一串超时；
                    // 拒绝或宽限到期立即撤销。
                    quality_network_failure(&s_lease, (uint64_t)esp_timer_get_time(), status);
                    s_pending_valid = false;
                    xSemaphoreGive(s_lock);
                    if (s_sync_failures < UINT32_MAX) s_sync_failures++;
                    if (s_sync_fail_total < UINT32_MAX) s_sync_fail_total++;
                    s_sync_last_status = status;
                    if (sync_should_complain(status, previous))
                    {
                        ESP_LOGW(TAG, "!!! 质检同步失败 status=%d 连续 %" PRIu32
                                 " 次，未续租，宽限剩 %lu ms，本次不下发灯命令",
                                 status, s_sync_failures, (unsigned long)quality_link_lease_ms());
                    }
                }
                elapsed_us = (uint64_t)esp_timer_get_time() - request_at;
                if (active && elapsed_us >= 1000000ULL &&
                    (timing_logged_at == 0 || request_at - timing_logged_at >= 5000000ULL))
                {
                    ESP_LOGW(TAG, "质检慢同步 seq=%" PRIu64 " status=%d elapsed_ms=%" PRIu64
                             " lease_before=%lu lease_after=%lu",
                             s_snapshot_sequence, status, elapsed_us / 1000ULL,
                             (unsigned long)lease_before, (unsigned long)quality_link_lease_ms());
                    timing_logged_at = request_at;
                }
                previous = status;
                if (active || quality_link_lease_ms() > 0)
                {
                    wait_ms = QUALITY_LINK_BUSY_MS;
                }
                else if (input_connected)
                {
                    wait_ms = QUALITY_LINK_IDLE_MS;
                }
                else
                {
                    wait_ms = QUALITY_LINK_STANDBY_MS;
                }
                // 周期从请求发出计时；慢请求或活跃租约内的超时不再额外空等整段周期，同时允许按键与状态变化秒醒。
                if (status == 200)
                {
                    uint32_t elapsed_ms = (uint32_t)(elapsed_us / 1000ULL);
                    wait_ms = elapsed_ms < wait_ms ? wait_ms - elapsed_ms : 1;
                    can_wake = true;
                }
                else if (active || quality_link_lease_ms() > 0)
                {
                    uint32_t elapsed_ms = (uint32_t)(elapsed_us / 1000ULL);
                    wait_ms = elapsed_ms < wait_ms ? wait_ms - elapsed_ms : 50;
                }
            }
            else
            {
                wait_ms = QUALITY_LINK_IDLE_MS;
                can_wake = true;
                request_at = 0;
            }
        }
        else if (connection != NULL)
        {
            esp_http_client_cleanup(connection);
            connection = NULL;
        }
        if (can_wake && s_wake_sem != NULL)
        {
            if (xSemaphoreTake(s_wake_sem, pdMS_TO_TICKS(wait_ms)) == pdTRUE && request_at > 0)
            {
                since_req_us = (uint64_t)esp_timer_get_time() - request_at;
                if (since_req_us < (uint64_t)QUALITY_LINK_MIN_GAP_MS * 1000ULL)
                {
                    gap_ms = QUALITY_LINK_MIN_GAP_MS - (uint32_t)(since_req_us / 1000ULL);
                    if (gap_ms > 0)
                    {
                        vTaskDelay(pdMS_TO_TICKS(gap_ms));
                    }
                }
            }
        }
        else
        {
            vTaskDelay(pdMS_TO_TICKS(wait_ms));
        }
    }
}

esp_err_t quality_link_start(void)
{
    if (s_started)
    {
        return ESP_ERR_INVALID_STATE;
    }
    s_lock = xSemaphoreCreateMutex();
    if (s_lock == NULL)
    {
        return ESP_ERR_NO_MEM;
    }
    s_wake_sem = xSemaphoreCreateBinary();
    if (s_wake_sem == NULL)
    {
        vSemaphoreDelete(s_lock);
        s_lock = NULL;
        return ESP_ERR_NO_MEM;
    }
    quality_link_boot_id_init();
    if (xTaskCreate(quality_link_task, "quality_link", QUALITY_LINK_STACK, NULL,
                    QUALITY_LINK_PRIO, NULL) != pdPASS)
    {
        vSemaphoreDelete(s_wake_sem);
        s_wake_sem = NULL;
        vSemaphoreDelete(s_lock);
        s_lock = NULL;
        return ESP_ERR_NO_MEM;
    }
    s_started = true;
    ESP_LOGI(TAG, "+++ 质检通道就绪 boot=%s；未开始质检前不驱动灯带", s_boot_id);
    return ESP_OK;
}
