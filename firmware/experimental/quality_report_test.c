#include "quality_report.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

// 生成一份有代表性的快照：一个键完整按放、一个键按住、延音踏板连续消息。
static void fill(quality_check_t *check)
{
    practice_input_event_t event = {{MIDI_EVENT_NOTE_ON, 0, 0, 21, 90}, 7, 1, 1001};
    uint64_t now = 1000;

    quality_check_init(check);
    assert(quality_check_start(check, 1, 7, 0, now, 0, 0, true));
    assert(quality_check_input(check, &event, 1001));
    event = (practice_input_event_t){{MIDI_EVENT_NOTE_OFF, 0, 0, 21, 0}, 7, 2, 1002};
    assert(quality_check_input(check, &event, 1002));
    event = (practice_input_event_t){{MIDI_EVENT_NOTE_ON, 0, 0, 108, 127}, 7, 3, 1003};
    assert(quality_check_input(check, &event, 1003));
    event = (practice_input_event_t){{MIDI_EVENT_SUSTAIN, 0, 0, 0, 100}, 7, 4, 1004};
    assert(quality_check_input(check, &event, 1004));
    event = (practice_input_event_t){{MIDI_EVENT_SUSTAIN, 0, 0, 0, 120}, 7, 5, 1005};
    assert(quality_check_input(check, &event, 1005));
}

int main(int argc, char **argv)
{
    quality_check_t check;
    quality_report_meta_t meta = {"boot-2f8a", "0.1.5", "", 1, 0, QUALITY_ACK_NONE,
                                  false, true, 7, 5, 1000, {120, 0, -1}};
    char json[QUALITY_REPORT_MAX];
    char small[64];
    size_t length;
    FILE *out;

    fill(&check);
    length = quality_report_json(&check, &meta, 1006, json, sizeof(json));
    assert(length > 0 && length == strlen(json));
    assert(strstr(json, "\"protocol\":1") != NULL);
    assert(strstr(json, "\"supports_local_test\":true") != NULL);
    assert(strstr(json, "\"local_test\":false,\"local_remaining_ms\":0") != NULL);
    assert(strstr(json, "\"brightness\":12,\"actual_brightness\":0") != NULL);
    assert(strstr(json, "\"boot_id\":\"boot-2f8a\"") != NULL);
    assert(strstr(json, "\"input_epoch\":7,\"input_sequence\":5") != NULL);
    assert(strstr(json, "\"active\":true") != NULL);
    assert(strstr(json, "\"mode\":\"off\"") != NULL);
    assert(strstr(json, "[false,true,0,1,1,2]") != NULL);
    assert(strstr(json, "[true,false,120,1,0,2]") != NULL);
    assert(length < QUALITY_REPORT_MAX);
    assert(strstr(json, "\"software_timing\":{\"rmt_last_us\":0") != NULL);
    assert(strstr(json, "\"supports_calibration_preview\":true,\"calibration_preview\":false") != NULL);
    assert(strstr(json, "\"live_input\":{\"epoch\":7,\"sequence\":5,\"sample_age_ms\":0,\"pedals\":[120,0,-1]}") != NULL);
    assert(strstr(json, "\"input_connected\":true") != NULL);
    meta.input_connected = false;
    assert(quality_report_json(&check, &meta, 1006, json, sizeof(json)) > 0);
    assert(strstr(json, "\"input_connected\":false") != NULL);
    assert(strstr(json, "\"lease_ms\":2") != NULL);

    // 缓冲不够时返回 0，不上报截断的半截 JSON。
    assert(quality_report_json(&check, &meta, 1006, small, sizeof(small)) == 0);

    // 字段字符集非法时宁可不上报。
    meta.boot_id = "boot 2f8a";
    assert(quality_report_json(&check, &meta, 1006, json, sizeof(json)) == 0);
    meta.boot_id = "boot-2f8a";
    meta.firmware = "0.1.5\"};evil";
    assert(quality_report_json(&check, &meta, 1006, json, sizeof(json)) == 0);
    meta.firmware = "0.1.5";
    assert(quality_report_json(&check, &meta, 1006, json, sizeof(json)) > 0);

    // 灯命令运行中时报当前模式，方便和人眼观察对上。
    assert(quality_check_command(&check, 2, QUALITY_KEY_SCAN, (uint8_t[]){12, 12, 12}, 1006));
    length = quality_report_json(&check, &meta, 1007, json, sizeof(json));
    assert(length > 0 && strstr(json, "\"mode\":\"key_scan\"") != NULL);

    if (argc > 1)
    {
        out = fopen(argv[1], "wb");
        assert(out != NULL);
        assert(fwrite(json, 1, length, out) == length);
        assert(fclose(out) == 0);
    }
    return 0;
}
