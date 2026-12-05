#!/usr/bin/env python3
"""Host regression of the real piano_input task and follow/session/check engines.

Only ESP/FreeRTOS, USB delivery, score publication and hardware/network I/O are
stubbed. Generated C lives in TemporaryDirectory; no device/network access.
Usage: python scripts/test_piano_follow_integration.py --cc gcc
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PRELUDE = r'''
#include <assert.h>
#include <setjmp.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <inttypes.h>
#include "quality_check.h"
#include "quality_follow.h"
#include "practice_score.h"
#include "piano_live_events.h"
#include "piano_key_mapping.h"
#define CONFIG_PIANO_INPUT_LIGHT_ECHO 1
#define CONFIG_PIANO_QUALITY_CHECK 1
#define CONFIG_PIANO_INPUT_CABLE 0
#define CONFIG_PIANO_INPUT_CHANNEL 0
#define ESP_OK 0
#define ESP_ERR_NOT_FINISHED 1
#define ESP_ERR_INVALID_STATE 2
#define ESP_ERR_NO_MEM 3
#define ESP_ERR_NOT_SUPPORTED 4
#define MALLOC_CAP_SPIRAM 1
#define PIANO_LIGHT_HIGH_FIRST 1
#define PIANO_LIGHT_LOW_FIRST 0
#define QUALITY_LINK_SESSION_MAX 65
#define pdPASS 1
#define pdMS_TO_TICKS(x) (x)
#define ESP_LOGI(...) ((void)0)
#define ESP_LOGW(...) ((void)0)
#define ESP_LOGE(...) ((void)0)
typedef int esp_err_t;
typedef struct { uint64_t request_id, load_id, input_epoch, sequence; bool confirm_released; uint64_t deadline_us; } piano_practice_request_t;
typedef struct { void *context; bool (*connected)(void *, uint64_t); bool (*input)(void *, const practice_input_event_t *); void (*interrupted)(void *); } midi_host_input_ops_t;
typedef struct { bool installed, announced; uint64_t epoch, sequence; struct { unsigned interface_number, endpoint_address, max_packet_size; } endpoint; midi_host_input_ops_t ops; } midi_host_input_t;
typedef enum { QUALITY_LINK_START, QUALITY_LINK_STOP, QUALITY_LINK_MODE, QUALITY_LINK_CALIBRATE, QUALITY_LINK_BRIGHTNESS, QUALITY_LINK_CALIBRATION_PREVIEW, QUALITY_LINK_CALIBRATION_RESTORE } quality_link_action_t;
typedef struct { uint64_t id; quality_link_action_t action; quality_mode_t mode; uint8_t color[3]; char session_id[65]; uint64_t deadline_us; uint8_t target_count, target_notes[QUALITY_LOCATE_MAX_TARGETS]; piano_key_calibration_t calibration; bool local_test; uint8_t brightness; uint64_t follow_start_us; } quality_link_command_t;
static uint64_t clock_us = 100000;
static unsigned step, clears, clears_at_recover, frames, calibration_calls;
static bool busy, pending, ack, score_ready = true, fail_frame, fail_clear, last_fault;
static uint32_t lease = 3000;
static const char *scenario;
static quality_link_command_t command;
static jmp_buf done;
static uint8_t displayed[QUALITY_FRAME_BYTES];
static practice_target_group_t song[] = {
    {.original_score_us=1, .count=2, .pitches={60,64}},
    {.original_score_us=2, .count=1, .pitches={60}},
    {.original_score_us=3, .count=1, .pitches={67}}
};
static int64_t esp_timer_get_time(void) { return (int64_t)clock_us; }
static bool ota_update_busy(void) { return busy; }
static void *heap_caps_malloc(size_t n, int caps) { (void)caps; return calloc(1,n); }
static void heap_caps_free(void *p) { free(p); }
static bool preview;
static void piano_calibration_preview_end(void) {preview=false;}
static bool piano_calibration_preview_active(void) {return preview;}
static bool piano_calibration_preview(const piano_key_calibration_t *c) {(void)c;preview=true;return true;}
typedef struct {uint64_t last_submit_to_complete_us,max_submit_to_complete_us;uint32_t submit_count,frame_count,failure_count,skipped_frame_count;} piano_lights_metrics_t;
static void piano_lights_get_metrics(piano_lights_metrics_t *m) {memset(m,0,sizeof(*m));}
static void piano_calibration_load(void) {}
static bool piano_calibration_apply(const piano_key_calibration_t *c) { calibration_calls++; bool ok=piano_key_mapping_set(c);if(ok)preview=false;return ok; }
static int piano_lights_start(int order) { (void)order; return ESP_OK; }
static int piano_lights_clear(void) { clears++; if(fail_clear) return 99; memset(displayed,0,sizeof(displayed)); return ESP_OK; }
static int piano_lights_show_frame(const uint8_t *f) { frames++; if(fail_frame) return 99; memcpy(displayed,f,sizeof(displayed)); return ESP_OK; }
static int quality_link_start(void) { return ESP_OK; }
static uint32_t quality_link_lease_ms(void) { return lease; }
static bool quality_link_take(quality_link_command_t *out, uint32_t *ms) { *ms=lease; if(!pending) return false; *out=command; pending=false; return true; }
static void quality_link_ack(uint64_t id, bool accepted) { (void)id; ack=accepted; }
static void quality_link_publish(const quality_check_t *q, bool fault, bool connected, uint64_t epoch, uint64_t sequence, const int16_t *pedals, const piano_live_events_t *live) { (void)q;last_fault=fault;(void)connected;(void)epoch;(void)sequence;(void)pedals; assert(live != NULL); }
bool practice_score_copy(practice_target_group_t *destination, uint16_t capacity, uint16_t *count) {
    *count=0;
    if(!score_ready || capacity<3) return false;
    memcpy(destination,song,sizeof(song));*count=3;return true;
}
static int midi_host_input_start(midi_host_input_t *h,const midi_host_input_ops_t *ops) { h->ops=*ops;h->installed=true;h->announced=true;h->epoch=1;return ops->connected(NULL,1)?ESP_OK:99; }
static int midi_host_input_stop(midi_host_input_t *h) { h->installed=false;return ESP_OK; }
static int midi_host_input_poll(midi_host_input_t *h);
static void vTaskDelay(unsigned ms);
static void vTaskDelete(void *p) { (void)p; abort(); }
static int xTaskCreate(void (*fn)(void *),const char *name,unsigned stack,void *arg,unsigned priority,void *handle) { (void)fn;(void)name;(void)stack;(void)arg;(void)priority;(void)handle;return pdPASS; }
'''
HARNESS = r'''
static bool is(const char *name) { return strcmp(scenario,name)==0; }
static void send_command(quality_link_action_t action,quality_mode_t mode) {
    memset(&command,0,sizeof(command)); command.id=step+1; command.action=action;
    command.mode=mode; command.color[0]=command.color[1]=command.color[2]=8;
    strcpy(command.session_id,"test");command.deadline_us=clock_us+2000000;pending=true;
}
static void note(midi_host_input_t *h,unsigned pitch,bool down) {
    practice_input_event_t e={0};e.input_epoch=h->epoch;e.sequence=++h->sequence;
    e.device_time_us=clock_us;e.message.type=down?MIDI_EVENT_NOTE_ON:MIDI_EVENT_NOTE_OFF;
    e.message.note=pitch;e.message.value=down?80:0;assert(h->ops.input(NULL,&e));
}
static int midi_host_input_poll(midi_host_input_t *h) {
    if(strncmp(scenario,"preview_",8)==0) {
        if(step==0) {send_command(QUALITY_LINK_START,QUALITY_OFF);command.local_test=true;}
        if(step==1) {send_command(QUALITY_LINK_MODE,QUALITY_LOCATE);command.target_count=1;command.target_notes[0]=60;}
        if(step==2) {send_command(QUALITY_LINK_CALIBRATION_PREVIEW,QUALITY_OFF);}
        if(step==3) {
            if(is("preview_stop")) send_command(QUALITY_LINK_STOP,QUALITY_OFF);
            if(is("preview_expiry")) clock_us=s_quality.stop_at;
            if(is("preview_ota")) busy=true;
            if(is("preview_usb")) {h->announced=false;h->ops.interrupted(NULL);}
            if(is("preview_fault")) fail_frame=true;
            if(is("preview_mode")) send_command(QUALITY_LINK_MODE,QUALITY_ECHO);
            if(is("preview_restore")) send_command(QUALITY_LINK_CALIBRATION_RESTORE,QUALITY_OFF);
        }
        return ESP_OK;
    }
    if(strncmp(scenario,"local_",6)==0) {
        if(step==0) {send_command(QUALITY_LINK_START,QUALITY_OFF);command.local_test=true;}
        if(step==1) send_command(QUALITY_LINK_MODE,QUALITY_BREATH);
        if(step==2) {
            lease=0;
            if(is("local_ota")) busy=true;
            if(is("local_fault")) fail_frame=true;
            if(is("local_disconnect")) {h->announced=false;h->ops.interrupted(NULL);}
            if(is("local_gap")) {h->sequence++;note(h,60,true);}
            if(is("local_poll")) return 99;
            if(is("local_stop")) send_command(QUALITY_LINK_STOP,QUALITY_OFF);
        }
        if(step==3 && is("local_network")) {clock_us=s_quality.stop_at-1;}
        if(step==4 && is("local_network")) {clock_us=s_quality.stop_at;}
        return ESP_OK;
    }
    if(step==0) {
        if(is("held")) note(h,60,true);
        if(is("nonzero")) { note(h,72,true);note(h,72,false); }
        send_command(QUALITY_LINK_START,QUALITY_OFF);
    } else if(step==1) {
        send_command(QUALITY_LINK_MODE,QUALITY_FOLLOW);
        if(is("follow_seek")) command.follow_start_us=2;
        if(is("follow_seek_oob")) command.follow_start_us=99;
    }
    else if(step==2) {
        if(is("normal") || is("restart")) { note(h,60,true);note(h,64,true); }
        else if(is("follow_seek")) { note(h,60,true); }
        else if(is("stop")) send_command(QUALITY_LINK_STOP,QUALITY_OFF);
        else if(is("disconnect")) { h->announced=false;h->ops.interrupted(NULL); }
        else if(is("ota")) {busy=true;note(h,60,true);note(h,64,true);}
        else if(is("lease")) {lease=0;note(h,60,true);note(h,64,true);}
        else if(is("brightness")) {send_command(QUALITY_LINK_BRIGHTNESS,QUALITY_OFF);command.brightness=3;}
        else if(is("fault")) fail_frame=true;
        else if(is("fault_recover")) { fail_frame=true; fail_clear=true; }
        else if(is("gap")) {h->sequence++;note(h,60,true);}
        else if(is("poll_error")) return 99;
        else if(is("reject")) { score_ready=false;send_command(QUALITY_LINK_MODE,QUALITY_FOLLOW); }
        else if(is("other_mode")) { send_command(QUALITY_LINK_MODE,QUALITY_SOLID); }
        else if(is("calibrate") || is("calibrate_reject") ||
                is("calibrate_ota") || is("calibrate_fault")) {
            send_command(QUALITY_LINK_CALIBRATE,QUALITY_OFF);
            command.calibration.width=3;command.calibration.anchors[0]=1;
            command.calibration.anchors[1]=80;command.calibration.anchors[2]=174;
            if(is("calibrate_reject")) command.deadline_us=clock_us;
            if(is("calibrate_ota")) busy=true;
            if(is("calibrate_fault")) s_light_fault=true;
        }
    } else if(step==3) {
        if(is("normal")) note(h,60,true); // repeated On is not a fresh attack
        else if(is("restart")) {note(h,60,false);note(h,64,false);send_command(QUALITY_LINK_MODE,QUALITY_FOLLOW);}
        else if(is("other_mode")) {score_ready=false;send_command(QUALITY_LINK_MODE,QUALITY_FOLLOW);}
        else if(is("follow_seek")) {note(h,67,true);}
        else if(is("fault_recover")) {fail_frame=false;fail_clear=false;}
        else {busy=false;fail_frame=false;lease=3000;note(h,60,true);note(h,64,true);}
    } else if(step==4 && is("normal")) {note(h,60,false);note(h,60,true);}
    else if(step==5 && is("normal")) note(h,67,true);
    return ESP_OK;
}
static void vTaskDelay(unsigned ms) {
    (void)ms;
    if(strncmp(scenario,"preview_",8)==0) {
        if(step==2) assert(ack && preview && s_quality.calibration_preview);
        if(step==3) {assert(!preview && !s_quality.calibration_preview);longjmp(done,1);}
        step++;clock_us+=60000;return;
    }
    if(strncmp(scenario,"local_",6)==0) {
        if(step==0) assert(s_quality.active && s_quality.mode==QUALITY_ECHO && s_quality.brightness==4 && s_quality.stop_at==clock_us+QUALITY_LOCAL_TEST_US);
        if(step==1) assert(ack && s_quality.mode==QUALITY_BREATH && s_quality.stop_at==100000+QUALITY_LOCAL_TEST_US);
        if(step==2 && !is("local_network")) {assert(!s_quality.active);longjmp(done,1);}
        if(step==2 || step==3) assert(s_quality.active);
        if(step==4) {assert(!s_quality.active);for(unsigned i=0;i<sizeof(displayed);i++) assert(!displayed[i]);longjmp(done,1);}
        step++;clock_us+=60000;return;
    }
    if(step==0) {assert(s_quality.active && s_quality.disambiguate_colors);assert(s_quality_live.connected);}
    if(step==1) {
        if(is("held") || is("follow_seek_oob")) {
            assert(!ack && !s_follow_active);
            if(is("held")) {assert(s_held[60]);assert(s_quality_live.held[39]);}
            assert(s_quality.target_count==0);longjmp(done,1);
        }
        assert(ack && s_follow_active);
        if(is("follow_seek")) {assert(s_quality.follow_index==1 && s_quality.target_count==1 && s_quality.target_notes[0]==60);}
        else {assert(s_quality.target_count==2);}
        assert(frames>0);
        if(is("nonzero")) longjmp(done,1);
    }
    if(step==2) {
        if(is("normal") || is("restart")) {assert(s_quality.follow_index==1);assert(s_quality.target_count==1);assert(s_quality_live.sequence==2);}
        else if(is("follow_seek")) {assert(s_quality.follow_index==2 && s_quality.target_count==1 && s_quality.target_notes[0]==67);}
        else if(is("brightness")) {assert(ack && s_follow_active && s_quality.follow_index==0 && s_quality.target_count==2);assert(s_quality.brightness==3);longjmp(done,1);}
        else if(is("calibrate")) {assert(ack && s_follow_active && calibration_calls==1);assert(piano_key_mapping_calibrated());longjmp(done,1);}
        else if(is("calibrate_reject")) {assert(!ack && s_follow_active && calibration_calls==0);assert(s_quality.target_count==2);longjmp(done,1);}
        else if(is("fault_recover")) {
            assert(!s_follow_active && s_light_fault && last_fault);
        }
        else if(!is("other_mode")) {
            if(is("calibrate_ota") || is("calibrate_fault")) assert(!ack && calibration_calls==0);
            assert(!s_follow_active);assert(s_follow.session.group_index==0);
            assert(s_quality.mode!=QUALITY_FOLLOW || s_quality.target_count==0);
            for(unsigned i=0;i<sizeof(displayed);i++) assert(displayed[i]==0);
            if(is("disconnect") || is("lease") || is("gap") || is("poll_error")) assert(!s_quality_live.connected);
        }
    }
    if(step==3) {
        if(is("normal")) assert(s_quality.follow_index==1);
        else if(is("restart")) {assert(ack && s_follow_active);assert(s_quality.follow_index==0);longjmp(done,1);}
        else if(is("other_mode")) {assert(!ack);assert(s_quality.mode==QUALITY_SOLID);assert(!s_follow_active);assert(displayed[0]>0);longjmp(done,1);}
        else if(is("follow_seek")) {assert(!s_follow_active && s_quality.follow_index==3 && s_quality.target_count==0);longjmp(done,1);}
        else if(is("fault_recover")) {
            assert(!s_follow_active && !s_light_fault && !last_fault);
            for(unsigned i=0;i<sizeof(displayed);i++) assert(displayed[i]==0);
            clears_at_recover=clears;
        }
        else {assert(!s_follow_active);assert(s_follow.session.group_index==0);longjmp(done,1);}
    }
    if(step==4 && is("fault_recover")) {assert(!s_light_fault && !last_fault && clears==clears_at_recover);longjmp(done,1);}
    if(step==4 && is("normal")) assert(s_quality.follow_index==2);
    if(step==5 && is("normal")) {assert(!s_follow_active);assert(s_quality.follow_index==3);assert(s_quality.target_count==0);assert(s_quality_live.sequence==5);longjmp(done,1);}
    step++;assert(step<10);clock_us+=60000;
}
int main(int argc,char **argv) {
    assert(argc==2);scenario=argv[1];
    if(setjmp(done)==0) input_task(NULL);
    free(s_follow_groups);printf("PASS %s\n",scenario);return 0;
}
'''

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', default=os.environ.get('CC', 'cc'))
    args = parser.parse_args()
    # Keep all production control flow, conditional compilation, static state and
    # functions; replace includes only so ESP dependencies are explicitly stubbed.
    source = (ROOT / 'firmware/main/piano_input.c').read_text(encoding='utf-8')
    source = re.sub(r'^\s*#include[^\n]*$', '', source, flags=re.MULTILINE)
    experimental = ROOT / 'firmware/experimental'
    modules = ['quality_follow.c', 'practice_session.c', 'practice_input_sequence.c',
               'quality_check.c', 'piano_key_mapping.c']
    with tempfile.TemporaryDirectory(prefix='piano-follow-integration-') as folder:
        work = Path(folder)
        harness = work / 'integration.c'
        harness.write_text(PRELUDE + '\n' + source + '\n' + HARNESS, encoding='utf-8')
        executable = work / ('integration.exe' if os.name == 'nt' else 'integration')
        subprocess.run([args.cc, '-std=c11', '-Wall', '-Wextra',
                        '-Werror=implicit-function-declaration',
                        '-I', str(experimental), '-I', str(ROOT / 'firmware/main'),
                        str(harness), *[str(experimental / item) for item in modules],
                        '-lm', '-o', str(executable)], check=True)
        failures = []
        scenarios = ['normal', 'restart', 'follow_seek', 'follow_seek_oob', 'held', 'nonzero', 'stop', 'disconnect',
                     'ota', 'lease', 'fault', 'fault_recover', 'gap', 'poll_error', 'reject',
                     'other_mode', 'calibrate', 'calibrate_reject',
                     'calibrate_ota', 'calibrate_fault', 'local_network', 'local_ota',
                     'local_fault', 'local_disconnect', 'local_gap', 'local_poll', 'local_stop', 'brightness',
                     'preview_stop', 'preview_expiry', 'preview_ota', 'preview_usb',
                     'preview_fault', 'preview_mode', 'preview_restore']
        for scenario in scenarios:
            result = subprocess.run([str(executable), scenario], timeout=10)
            if result.returncode:
                failures.append(scenario)
        if failures:
            raise SystemExit('FAIL: ' + ', '.join(failures))
    print(f'PASS: real piano_input task integration ({len(scenarios)} scenarios)')

if __name__ == '__main__':
    main()
