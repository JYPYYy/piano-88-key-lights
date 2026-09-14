#ifndef PIANO_PRACTICE_SCORE_PAGE_H
#define PIANO_PRACTICE_SCORE_PAGE_H

// 曲目分页的解码与拼接。
//
// 服务端把一首已批准的谱子切成定长记录分页下发（server/app/practice_api.py）。
// 这里是设备侧唯一知道线格式的地方：解结构、验摘要、逐字段解记录、按页拼成
// practice_target_group_t 数组。
//
// 为什么单独成模块：这是设备上唯一一处按外来字节循环写内存的地方，必须能在
// 主机上单独跑回归。网络收发留在 cloud_client，本模块不碰网络、不分配内存。
//
// 线格式（小端，无填充）：
//   0   4   magic "PTG1"
//   4   2   offset      本页第一组在全曲中的序号
//   6   2   count       本页组数
//   8   2   total       全曲组数
//   10  2   page_count  全曲页数
//   12  32  score_id    曲子 + 区间的标识，换曲或换区间即改变
//   44  32  digest      其后所有记录的 sha256
//   76  ..  记录，每条 25 字节：u64 起始微秒 + u8 音数 + 16 字节音高（尾部补零）
//
// C 结构是 32 字节（对齐），线记录是 25 字节紧凑，必须逐字段解，不能整块 memcpy。

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "practice_session.h"

#define PRACTICE_PAGE_HEADER_BYTES 76
#define PRACTICE_PAGE_RECORD_BYTES 25
#define PRACTICE_PAGE_MAX_RECORDS 256
#define PRACTICE_PAGE_SCORE_ID_BYTES 32
#define PRACTICE_PAGE_MAX_BYTES \
    (PRACTICE_PAGE_HEADER_BYTES + PRACTICE_PAGE_MAX_RECORDS * PRACTICE_PAGE_RECORD_BYTES)

typedef enum
{
    PRACTICE_PAGE_OK = 0,
    PRACTICE_PAGE_TOO_SHORT,      // 连页头都不够
    PRACTICE_PAGE_BAD_MAGIC,      // 不是曲目页（多半是被网关换成了错误页）
    PRACTICE_PAGE_BAD_LENGTH,     // 字节数与 count 对不上
    PRACTICE_PAGE_BAD_DIGEST,     // 记录摘要不符，内容在路上被改过或截断
    PRACTICE_PAGE_BAD_SHAPE,      // offset/count/total/page_count 互相矛盾
    PRACTICE_PAGE_BAD_RECORD,     // 音数、音高或补零不合法
    PRACTICE_PAGE_OUT_OF_ORDER,   // 不是接着上一页的那一页
    PRACTICE_PAGE_SCORE_CHANGED,  // 中途换了曲子，先前收到的半首必须作废
    PRACTICE_PAGE_NO_ROOM,        // 全曲装不进调用方给的缓冲
    PRACTICE_PAGE_BAD_ARGUMENT,
} practice_page_result_t;

typedef struct
{
    uint16_t offset;
    uint16_t count;
    uint16_t total;
    uint16_t page_count;
    uint8_t score_id[PRACTICE_PAGE_SCORE_ID_BYTES];
} practice_page_info_t;

// 摘要由调用方注入：设备上用 mbedtls，主机回归用替身，解码逻辑两边是同一份。
typedef void (*practice_page_sha256_fn)(const uint8_t *data, size_t length, uint8_t out[32]);

// 只解页头，不碰记录。用来在收第一页后知道全曲有多大、要取几页。
practice_page_result_t practice_page_header(const uint8_t *body, size_t length,
                                            practice_page_info_t *info);

// 这一页按页头自述应该有多少字节。页头不合法或算出来超过 available 时返回 0。
// 传输层只给缓冲和"响应体已完整"，长度要从页头自己算；算出来多于实际收到的字节
// 会读到取前清零的那片零，摘要随即对不上，所以这一步不需要额外的长度来源。
size_t practice_page_expected_length(const uint8_t *body, size_t available);

// 逐页拼一首曲子。页必须按序到达；任何一步失败都不改变已收内容之外的状态，
// 调用方据此重取或放弃，不要当作收到了半首继续弹。
typedef struct
{
    practice_target_group_t *groups;
    uint16_t capacity;
    uint16_t received;    // 已收下的组数，同时就是下一页应有的 offset
    uint16_t total;       // 全曲组数，来自第一页
    uint16_t page_count;
    uint64_t last_start_us;
    uint8_t score_id[PRACTICE_PAGE_SCORE_ID_BYTES];
    bool started;
} practice_score_loader_t;

// 换缓冲或重新开始下载。groups 的生命周期由调用方负责。
bool practice_score_loader_reset(practice_score_loader_t *loader,
                                 practice_target_group_t *groups, uint16_t capacity);

// 收下一页。返回 PRACTICE_PAGE_OK 才算收下；其余情况本页一组都不写入。
practice_page_result_t practice_score_loader_accept(practice_score_loader_t *loader,
                                                    const uint8_t *body, size_t length,
                                                    practice_page_sha256_fn sha256);

// 整首是否收齐。收齐之前不许交给跟弹引擎。
bool practice_score_loader_complete(const practice_score_loader_t *loader);

// 供日志用的短原因，不含任何外来字节。
const char *practice_page_reason(practice_page_result_t result);

#endif
