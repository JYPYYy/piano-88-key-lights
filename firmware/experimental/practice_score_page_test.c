// 主机回归：曲目分页的解码与拼接。
// 这是设备上唯一一处按外来字节循环写内存的地方，坏页必须全部被挡在缓冲之外。
// 摘要函数用替身：这里要验的是"摘要算在哪段字节上、不符时是否拒绝"，
// sha256 本身由 mbedtls 负责。
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "practice_score_page.h"

#define CAPACITY 600

static practice_score_loader_t loader;
static practice_target_group_t groups[CAPACITY];

// 替身摘要：把被摘要的字节范围记下来，并按内容给出可预测的 32 字节。
static const uint8_t *digest_data;
static size_t digest_length;
static unsigned digest_calls;
static bool digest_lies;

static void fake_sha256(const uint8_t *data, size_t length, uint8_t out[32])
{
    size_t i;
    uint8_t rolling = 0x5a;
    digest_data = data;
    digest_length = length;
    digest_calls++;
    for (i = 0; i < length; i++)
    {
        rolling = (uint8_t)(rolling * 31u + data[i]);
    }
    for (i = 0; i < 32; i++)
    {
        out[i] = (uint8_t)(rolling + i);
    }
    if (digest_lies)
    {
        out[0] ^= 0xff;
    }
}

static void put_u16(uint8_t *p, uint16_t value)
{
    p[0] = (uint8_t)(value & 0xff);
    p[1] = (uint8_t)(value >> 8);
}

static void put_u64(uint8_t *p, uint64_t value)
{
    int i;
    for (i = 0; i < 8; i++)
    {
        p[i] = (uint8_t)(value >> (8 * i));
    }
}

// 造一页：offset/count/total/page_count 由调用方给，记录内容按序生成。
static size_t build_page(uint8_t *out, uint16_t offset, uint16_t count, uint16_t total,
                         uint16_t page_count, uint8_t score_seed, uint8_t chord)
{
    size_t length = (size_t)PRACTICE_PAGE_HEADER_BYTES + (size_t)count * PRACTICE_PAGE_RECORD_BYTES;
    uint8_t *record;
    uint16_t i;
    uint8_t k;

    memset(out, 0, length);
    memcpy(out, "PTG1", 4);
    put_u16(out + 4, offset);
    put_u16(out + 6, count);
    put_u16(out + 8, total);
    put_u16(out + 10, page_count);
    memset(out + 12, score_seed, PRACTICE_PAGE_SCORE_ID_BYTES);
    for (i = 0; i < count; i++)
    {
        record = out + PRACTICE_PAGE_HEADER_BYTES + (size_t)i * PRACTICE_PAGE_RECORD_BYTES;
        put_u64(record, ((uint64_t)(offset + i) + 1) * 250000ULL);
        record[8] = chord;
        for (k = 0; k < chord; k++)
        {
            record[9 + k] = (uint8_t)(21 + ((offset + i) % 40) + k * 2);
        }
    }
    // 页头里的摘要按替身算法填进去，除非调用方要故意造一页坏的。
    fake_sha256(out + PRACTICE_PAGE_HEADER_BYTES,
                (size_t)count * PRACTICE_PAGE_RECORD_BYTES, out + 44);
    return length;
}

static void fresh(void)
{
    assert(practice_score_loader_reset(&loader, groups, CAPACITY));
    digest_calls = 0;
    digest_lies = false;
}

int main(void)
{
    uint8_t page[PRACTICE_PAGE_MAX_BYTES];
    uint8_t second[PRACTICE_PAGE_MAX_BYTES];
    practice_page_info_t info;
    size_t length, other;
    uint16_t i;

    // 1) 一首两页的曲子按序收齐，内容与页头一致。
    fresh();
    length = build_page(page, 0, 256, 300, 2, 0x11, 1);
    other = build_page(second, 256, 44, 300, 2, 0x11, 3);
    assert(practice_page_header(page, length, &info) == PRACTICE_PAGE_OK);
    assert(info.offset == 0 && info.count == 256 && info.total == 300 && info.page_count == 2);
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_OK);
    assert(!practice_score_loader_complete(&loader));
    assert(practice_score_loader_accept(&loader, second, other, fake_sha256) == PRACTICE_PAGE_OK);
    assert(practice_score_loader_complete(&loader));
    assert(loader.received == 300 && loader.total == 300);
    assert(groups[0].count == 1 && groups[0].original_score_us == 250000ULL);
    assert(groups[299].count == 3 && groups[299].original_score_us == 300ULL * 250000ULL);
    for (i = 1; i < 300; i++)
    {
        assert(groups[i].original_score_us > groups[i - 1].original_score_us);
    }

    // 2) 摘要算在记录区上，一个字节不多不少；不符即拒绝且不收下这一页。
    fresh();
    length = build_page(page, 0, 4, 4, 1, 0x22, 2);
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_OK);
    assert(digest_data == page + PRACTICE_PAGE_HEADER_BYTES);
    assert(digest_length == 4 * PRACTICE_PAGE_RECORD_BYTES);
    fresh();
    page[PRACTICE_PAGE_HEADER_BYTES + 9] = 60;   // 改一个音，摘要就对不上了
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_BAD_DIGEST);
    assert(loader.received == 0 && !loader.started);

    // 3) 结构性坏页：短、错 magic、长度与 count 不符、空页、越过末尾。
    fresh();
    length = build_page(page, 0, 4, 4, 1, 0x33, 1);
    assert(practice_page_header(page, PRACTICE_PAGE_HEADER_BYTES - 1, &info) == PRACTICE_PAGE_TOO_SHORT);
    assert(practice_score_loader_accept(&loader, page, length - 1, fake_sha256) == PRACTICE_PAGE_BAD_LENGTH);
    assert(practice_score_loader_accept(&loader, page, length + 1, fake_sha256) == PRACTICE_PAGE_BAD_LENGTH);
    page[0] = 'X';
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_BAD_MAGIC);
    page[0] = 'P';
    put_u16(page + 6, 0);
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_BAD_SHAPE);
    put_u16(page + 6, 4);
    put_u16(page + 8, 3);     // total 比本页还少
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_BAD_SHAPE);
    put_u16(page + 8, 4);
    put_u16(page + 4, 1);     // offset 不在页边界上
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_BAD_SHAPE);
    assert(loader.received == 0);

    // 4) 坏记录：音数越界、音高不在 88 键内、组内不严格递增、补零不干净。
    {
        const struct { int index; uint8_t value; } breaks[] = {
            {8, 0}, {8, PRACTICE_MAX_GROUP_KEYS + 1}, {9, 20}, {9, 109}, {10, 21}, {9 + 3, 0x7f},
        };
        size_t b;
        for (b = 0; b < sizeof(breaks) / sizeof(breaks[0]); b++)
        {
            fresh();
            length = build_page(page, 0, 2, 2, 1, 0x44, 3);
            page[PRACTICE_PAGE_HEADER_BYTES + breaks[b].index] = breaks[b].value;
            fake_sha256(page + PRACTICE_PAGE_HEADER_BYTES,
                        2 * PRACTICE_PAGE_RECORD_BYTES, page + 44);   // 摘要重算，只坏内容
            assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_BAD_RECORD);
            assert(loader.received == 0 && !practice_score_loader_complete(&loader));
        }
    }

    // 5) 只有最后一页允许装不满；时间必须全曲严格递增，跨页也不例外。
    fresh();
    length = build_page(page, 0, 2, 4, 1, 0x55, 1);   // 半满却不是最后一页
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_BAD_SHAPE);
    fresh();
    length = build_page(page, 0, 256, 300, 2, 0x55, 1);
    other = build_page(second, 256, 44, 300, 2, 0x55, 1);
    put_u64(second + PRACTICE_PAGE_HEADER_BYTES, 250000ULL);   // 倒回第一组的时间
    fake_sha256(second + PRACTICE_PAGE_HEADER_BYTES, 44 * PRACTICE_PAGE_RECORD_BYTES, second + 44);
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_OK);
    assert(practice_score_loader_accept(&loader, second, other, fake_sha256) == PRACTICE_PAGE_BAD_RECORD);
    assert(loader.received == 256 && !practice_score_loader_complete(&loader));

    // 6) 乱序、重复、跳页都不收。
    fresh();
    length = build_page(page, 0, 256, 300, 2, 0x66, 1);
    other = build_page(second, 256, 44, 300, 2, 0x66, 1);
    assert(practice_score_loader_accept(&loader, second, other, fake_sha256) == PRACTICE_PAGE_OUT_OF_ORDER);
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_OK);
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_OUT_OF_ORDER);
    assert(loader.received == 256);

    // 7) 下载途中换曲：半首拼不成任何一首，必须拒绝。
    fresh();
    length = build_page(page, 0, 256, 300, 2, 0x77, 1);
    other = build_page(second, 256, 44, 300, 2, 0x78, 1);
    assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_OK);
    assert(practice_score_loader_accept(&loader, second, other, fake_sha256) == PRACTICE_PAGE_SCORE_CHANGED);
    assert(loader.received == 256 && !practice_score_loader_complete(&loader));

    // 8) 装不下就当场拒绝，而不是收半首去弹。
    {
        practice_target_group_t small[8];
        assert(practice_score_loader_reset(&loader, small, 8));
        length = build_page(page, 0, 9, 9, 1, 0x88, 1);
        assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_NO_ROOM);
        assert(!loader.started);
        length = build_page(page, 0, 8, 8, 1, 0x88, 1);
        assert(practice_score_loader_accept(&loader, page, length, fake_sha256) == PRACTICE_PAGE_OK);
        assert(practice_score_loader_complete(&loader));
    }

    // 9) 参数不合法不崩，也不假装成功。
    fresh();
    assert(practice_page_header(NULL, 100, &info) == PRACTICE_PAGE_BAD_ARGUMENT);
    assert(practice_page_header(page, 100, NULL) == PRACTICE_PAGE_BAD_ARGUMENT);
    assert(practice_score_loader_accept(&loader, page, length, NULL) == PRACTICE_PAGE_BAD_ARGUMENT);
    assert(practice_score_loader_accept(NULL, page, length, fake_sha256) == PRACTICE_PAGE_BAD_ARGUMENT);
    assert(!practice_score_loader_reset(&loader, NULL, CAPACITY));
    assert(!practice_score_loader_reset(&loader, groups, 0));
    assert(!practice_score_loader_complete(NULL));
    assert(strcmp(practice_page_reason(PRACTICE_PAGE_BAD_DIGEST), "bad_digest") == 0);

    // 10) 页长从页头自述里算：传输层只给一块缓冲和"响应体已完整"。
    fresh();
    length = build_page(page, 0, 7, 7, 1, 0x99, 2);
    assert(practice_page_expected_length(page, PRACTICE_PAGE_MAX_BYTES) == length);
    assert(practice_page_expected_length(page, length) == length);
    assert(practice_page_expected_length(page, length - 1) == 0);   // 缓冲装不下就别声称
    assert(practice_page_expected_length(page, PRACTICE_PAGE_HEADER_BYTES - 1) == 0);
    assert(practice_page_expected_length(NULL, PRACTICE_PAGE_MAX_BYTES) == 0);
    page[0] = 'X';
    assert(practice_page_expected_length(page, PRACTICE_PAGE_MAX_BYTES) == 0);
    page[0] = 'P';
    put_u16(page + 6, 0);
    assert(practice_page_expected_length(page, PRACTICE_PAGE_MAX_BYTES) == 0);
    // 算出来的长度直接喂给 accept，走完整条设备侧路径。
    length = build_page(page, 0, 7, 7, 1, 0x99, 2);
    assert(practice_score_loader_accept(&loader, page,
                                        practice_page_expected_length(page, PRACTICE_PAGE_MAX_BYTES),
                                        fake_sha256) == PRACTICE_PAGE_OK);
    assert(practice_score_loader_complete(&loader));

    printf("practice score page: 10/10 passed\n");
    return 0;
}
