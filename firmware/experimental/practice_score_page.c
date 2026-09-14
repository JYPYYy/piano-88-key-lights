#include "practice_score_page.h"

#include <string.h>

#define KEY_LOWEST 21
#define KEY_HIGHEST 108
#define DIGEST_OFFSET 44

static uint16_t read_u16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint64_t read_u64(const uint8_t *p)
{
    uint64_t value = 0;
    int i;
    for (i = 7; i >= 0; i--)
    {
        value = (value << 8) | p[i];
    }
    return value;
}

const char *practice_page_reason(practice_page_result_t result)
{
    switch (result)
    {
    case PRACTICE_PAGE_OK: return "ok";
    case PRACTICE_PAGE_TOO_SHORT: return "too_short";
    case PRACTICE_PAGE_BAD_MAGIC: return "bad_magic";
    case PRACTICE_PAGE_BAD_LENGTH: return "bad_length";
    case PRACTICE_PAGE_BAD_DIGEST: return "bad_digest";
    case PRACTICE_PAGE_BAD_SHAPE: return "bad_shape";
    case PRACTICE_PAGE_BAD_RECORD: return "bad_record";
    case PRACTICE_PAGE_OUT_OF_ORDER: return "out_of_order";
    case PRACTICE_PAGE_SCORE_CHANGED: return "score_changed";
    case PRACTICE_PAGE_NO_ROOM: return "no_room";
    default: return "bad_argument";
    }
}

practice_page_result_t practice_page_header(const uint8_t *body, size_t length,
                                            practice_page_info_t *info)
{
    practice_page_info_t parsed;

    if (body == NULL || info == NULL)
    {
        return PRACTICE_PAGE_BAD_ARGUMENT;
    }
    if (length < PRACTICE_PAGE_HEADER_BYTES)
    {
        return PRACTICE_PAGE_TOO_SHORT;
    }
    if (memcmp(body, "PTG1", 4) != 0)
    {
        return PRACTICE_PAGE_BAD_MAGIC;
    }
    parsed.offset = read_u16(body + 4);
    parsed.count = read_u16(body + 6);
    parsed.total = read_u16(body + 8);
    parsed.page_count = read_u16(body + 10);
    memcpy(parsed.score_id, body + 12, PRACTICE_PAGE_SCORE_ID_BYTES);

    // 空页、超长页、越过全曲末尾的页都不该出现；出现就是坏页，不是"这一页恰好没内容"。
    if (parsed.count == 0 || parsed.count > PRACTICE_PAGE_MAX_RECORDS ||
        parsed.total == 0 || parsed.page_count == 0 || parsed.count > parsed.total ||
        parsed.offset > (uint16_t)(parsed.total - parsed.count))
    {
        return PRACTICE_PAGE_BAD_SHAPE;
    }
    // 页号与页数必须自洽：只有最后一页允许装不满。
    if (parsed.offset % PRACTICE_PAGE_MAX_RECORDS != 0 ||
        parsed.offset / PRACTICE_PAGE_MAX_RECORDS >= parsed.page_count ||
        (parsed.count != PRACTICE_PAGE_MAX_RECORDS &&
         parsed.offset + parsed.count != parsed.total))
    {
        return PRACTICE_PAGE_BAD_SHAPE;
    }
    if (length != (size_t)PRACTICE_PAGE_HEADER_BYTES + (size_t)parsed.count * PRACTICE_PAGE_RECORD_BYTES)
    {
        return PRACTICE_PAGE_BAD_LENGTH;
    }
    *info = parsed;
    return PRACTICE_PAGE_OK;
}

size_t practice_page_expected_length(const uint8_t *body, size_t available)
{
    practice_page_info_t info;
    size_t needed;

    if (body == NULL || available < PRACTICE_PAGE_HEADER_BYTES)
    {
        return 0;
    }
    // 先用"刚好一页头"的长度解结构，再据 count 算真实长度，避免先有鸡还是先有蛋。
    if (practice_page_header(body, PRACTICE_PAGE_HEADER_BYTES, &info) != PRACTICE_PAGE_BAD_LENGTH)
    {
        return 0;   // 连结构都不对，或者 count 为 0——正常页在这一步必定报长度不符
    }
    needed = (size_t)PRACTICE_PAGE_HEADER_BYTES +
             (size_t)read_u16(body + 6) * PRACTICE_PAGE_RECORD_BYTES;
    return (needed <= available) ? needed : 0;
}

// 一条记录解进一组。last_start_us 为全曲已收下的最后一组起始时间，
// 严格递增是引擎的前提：时间倒退会让跟弹在时间轴上原地打转。
static practice_page_result_t decode_record(const uint8_t *record,
                                            practice_target_group_t *group,
                                            uint64_t *last_start_us, bool have_last)
{
    uint64_t start_us = read_u64(record);
    uint8_t count = record[8];
    const uint8_t *pitches = record + 9;
    uint8_t i;

    if (count == 0 || count > PRACTICE_MAX_GROUP_KEYS)
    {
        return PRACTICE_PAGE_BAD_RECORD;
    }
    if (have_last && start_us <= *last_start_us)
    {
        return PRACTICE_PAGE_BAD_RECORD;
    }
    for (i = 0; i < count; i++)
    {
        if (pitches[i] < KEY_LOWEST || pitches[i] > KEY_HIGHEST)
        {
            return PRACTICE_PAGE_BAD_RECORD;
        }
        // 服务端已排序去重；这里照样检查，坏字节才不会变成"同一个键按两次"。
        if (i > 0 && pitches[i] <= pitches[i - 1])
        {
            return PRACTICE_PAGE_BAD_RECORD;
        }
    }
    for (i = count; i < PRACTICE_MAX_GROUP_KEYS; i++)
    {
        if (pitches[i] != 0)
        {
            return PRACTICE_PAGE_BAD_RECORD;
        }
    }
    memset(group, 0, sizeof(*group));
    group->original_score_us = start_us;
    group->count = count;
    memcpy(group->pitches, pitches, count);
    *last_start_us = start_us;
    return PRACTICE_PAGE_OK;
}

bool practice_score_loader_reset(practice_score_loader_t *loader,
                                 practice_target_group_t *groups, uint16_t capacity)
{
    if (loader == NULL || groups == NULL || capacity == 0)
    {
        return false;
    }
    memset(loader, 0, sizeof(*loader));
    loader->groups = groups;
    loader->capacity = capacity;
    return true;
}

practice_page_result_t practice_score_loader_accept(practice_score_loader_t *loader,
                                                    const uint8_t *body, size_t length,
                                                    practice_page_sha256_fn sha256)
{
    practice_page_info_t info;
    practice_page_result_t result;
    uint8_t digest[PRACTICE_PAGE_SCORE_ID_BYTES];
    uint64_t last_start_us;
    uint16_t i;

    if (loader == NULL || loader->groups == NULL || sha256 == NULL)
    {
        return PRACTICE_PAGE_BAD_ARGUMENT;
    }
    result = practice_page_header(body, length, &info);
    if (result != PRACTICE_PAGE_OK)
    {
        return result;
    }
    // 先验摘要再看内容：记录区一个字节都不能是没验过的。
    sha256(body + PRACTICE_PAGE_HEADER_BYTES, (size_t)info.count * PRACTICE_PAGE_RECORD_BYTES, digest);
    if (memcmp(digest, body + DIGEST_OFFSET, PRACTICE_PAGE_SCORE_ID_BYTES) != 0)
    {
        return PRACTICE_PAGE_BAD_DIGEST;
    }
    if (loader->started)
    {
        if (memcmp(loader->score_id, info.score_id, PRACTICE_PAGE_SCORE_ID_BYTES) != 0)
        {
            // 主人在下载途中换了曲子。收下的半首和新的一半拼不成任何一首。
            return PRACTICE_PAGE_SCORE_CHANGED;
        }
        if (info.total != loader->total || info.page_count != loader->page_count)
        {
            return PRACTICE_PAGE_BAD_SHAPE;
        }
    }
    else if (info.total > loader->capacity)
    {
        return PRACTICE_PAGE_NO_ROOM;
    }
    if (info.offset != loader->received)
    {
        return PRACTICE_PAGE_OUT_OF_ORDER;
    }

    // 写进的是 received 之后的空位，received 要整页解完才前进：
    // 坏在第三条时前两条留在缓冲里但不算收下，重取这一页会原地覆盖。
    last_start_us = loader->last_start_us;
    for (i = 0; i < info.count; i++)
    {
        practice_target_group_t group;
        result = decode_record(body + PRACTICE_PAGE_HEADER_BYTES + (size_t)i * PRACTICE_PAGE_RECORD_BYTES,
                               &group, &last_start_us, loader->received > 0 || i > 0);
        if (result != PRACTICE_PAGE_OK)
        {
            return result;
        }
        loader->groups[loader->received + i] = group;
    }
    loader->last_start_us = last_start_us;
    loader->received = (uint16_t)(loader->received + info.count);
    loader->total = info.total;
    loader->page_count = info.page_count;
    memcpy(loader->score_id, info.score_id, PRACTICE_PAGE_SCORE_ID_BYTES);
    loader->started = true;
    return PRACTICE_PAGE_OK;
}

bool practice_score_loader_complete(const practice_score_loader_t *loader)
{
    return loader != NULL && loader->started && loader->received == loader->total;
}
