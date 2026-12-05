"""Compile the real light driver against deterministic RMT/time stubs; no device I/O."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]

STUB = r'''
#ifndef LIGHT_STUB_H
#define LIGHT_STUB_H
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
typedef int esp_err_t;
#define ESP_OK 0
#define ESP_ERR_INVALID_STATE 1
#define ESP_ERR_INVALID_ARG 2
#define CONFIG_PIANO_EXT_LED_GPIO 4
#define RMT_CLK_SRC_DEFAULT 0
#define pdMS_TO_TICKS(x) (x)
typedef void *rmt_channel_handle_t;
typedef void *rmt_encoder_handle_t;
typedef struct {int gpio_num,clk_src,resolution_hz,mem_block_symbols,trans_queue_depth;} rmt_tx_channel_config_t;
typedef struct {int level0,duration0,level1,duration1;} symbol_t;
typedef struct {symbol_t bit0,bit1;struct {int msb_first;} flags;} rmt_bytes_encoder_config_t;
typedef struct {int loop_count;} rmt_transmit_config_t;
int rmt_new_tx_channel(const rmt_tx_channel_config_t*,void**);
int rmt_new_bytes_encoder(const rmt_bytes_encoder_config_t*,void**);
int rmt_enable(void*);
int rmt_del_channel(void*);
int rmt_del_encoder(void*);
int rmt_transmit(void*,void*,const void*,size_t,const rmt_transmit_config_t*);
int rmt_tx_wait_all_done(void*,int);
void vTaskDelay(int);
int64_t esp_timer_get_time(void);
#endif
'''

HARNESS = r'''
#include "piano_lights.h"
#include "driver/rmt_tx.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
static int wait_error, submit_error, submitted, waits, delays;
static int64_t now;
static const uint8_t *buffer;
static uint8_t snapshot[288 * 3];
static bool busy;
int64_t esp_timer_get_time(void) { return now; }
int rmt_new_tx_channel(const rmt_tx_channel_config_t *c, void **h)
{
    assert(c->gpio_num == 4 && c->resolution_hz == 10000000);
    assert(c->mem_block_symbols == 64 && c->trans_queue_depth == 1);
    *h = (void*)1; return ESP_OK;
}
int rmt_new_bytes_encoder(const rmt_bytes_encoder_config_t *c, void **h)
{
    assert(c->flags.msb_first && c->bit0.level0 == 1 && c->bit1.level0 == 1);
    assert(c->bit0.duration0 == 3 && c->bit0.duration1 == 9);
    assert(c->bit1.duration0 == 9 && c->bit1.duration1 == 3);
    assert(!c->bit0.level1 && !c->bit1.level1);
    *h = (void*)2; return ESP_OK;
}
int rmt_enable(void *h) { (void)h; return ESP_OK; }
int rmt_del_channel(void *h) { (void)h; return ESP_OK; }
int rmt_del_encoder(void *h) { (void)h; return ESP_OK; }
int rmt_transmit(void *h, void *e, const void *d, size_t n, const rmt_transmit_config_t *c)
{
    (void)h; (void)e;
    assert(!busy && c->loop_count == 0 && n == sizeof(snapshot));
    buffer = d;
    for (size_t i = 0; i < PIANO_LIGHT_FRAME_BYTES; ++i) assert(buffer[i] <= 12);
    for (size_t i = PIANO_LIGHT_FRAME_BYTES; i < n; ++i) assert(buffer[i] == 0);
    submitted++; now += 100;
    if (submit_error) return submit_error;
    memcpy(snapshot, d, n); busy = true;
    return ESP_OK;
}
int rmt_tx_wait_all_done(void *h, int ms)
{
    (void)h;
    assert(ms == 30 && busy);
    assert(memcmp(buffer, snapshot, sizeof(snapshot)) == 0);
    waits++; now += 900;
    if (wait_error) return wait_error;
    busy = false; return ESP_OK;
}
void vTaskDelay(int ticks)
{
    assert(!busy && ticks == pdMS_TO_TICKS(1) + 1);
    delays++; now += 2000;
}
static piano_lights_metrics_t metrics(void)
{
    piano_lights_metrics_t m;
    piano_lights_get_metrics(&m); return m;
}
// Each case runs in a fresh process so neither failure can mask the other.
static int test_previous_frame_after_failure(bool timeout)
{
    uint8_t a[PIANO_LIGHT_FRAME_BYTES] = {1};
    uint8_t b[PIANO_LIGHT_FRAME_BYTES] = {2};
    int old, old_waits;
    piano_lights_metrics_t before;
    assert(piano_lights_start(PIANO_LIGHT_HIGH_FIRST) == ESP_OK);
    assert(piano_lights_show_frame(a) == ESP_OK);
    old = submitted;
    assert(piano_lights_show_frame(a) == ESP_OK && submitted == old);
    before = metrics();
    if (timeout) wait_error = 7;
    else submit_error = 6;
    assert(piano_lights_show_frame(b) == (timeout ? 7 : 6));
    assert(submitted == old + 1 && busy == timeout);
    old_waits = waits;
    wait_error = 0;
    submit_error = 0;
    // The timeout case first observes B complete, then must transmit A again.
    assert(piano_lights_show_frame(a) == ESP_OK);
    assert(submitted == old + 2 && "previous A must be retransmitted after failed B");
    assert(waits == old_waits + (timeout ? 2 : 1));
    assert(!busy && memcmp(snapshot, a, sizeof(a)) == 0);
    assert(metrics().skipped_frame_count == before.skipped_frame_count);
    assert(metrics().failure_count == before.failure_count + 1);
    assert(metrics().frame_count == before.frame_count + (timeout ? 2 : 1));
    old = submitted;
    assert(piano_lights_show_frame(a) == ESP_OK && submitted == old);
    puts(timeout ? "A -> B wait timeout -> A resend passed" :
                   "A -> B submit failure -> A resend passed");
    return 0;
}
int main(int argc, char **argv)
{
    if (argc == 2) return test_previous_frame_after_failure(strcmp(argv[1], "timeout") == 0);
    bool keys[128] = {0};
    uint8_t frame[PIANO_LIGHT_FRAME_BYTES] = {0};
    int old, old_waits, old_delays;
    piano_lights_metrics_t m;
    assert(piano_lights_show(keys, false) == ESP_ERR_INVALID_STATE);
    assert(piano_lights_clear() == ESP_ERR_INVALID_STATE);
    assert(piano_lights_start(PIANO_LIGHT_UNCONFIRMED) == ESP_ERR_INVALID_ARG);
    assert(piano_lights_start(PIANO_LIGHT_HIGH_FIRST) == ESP_OK);
    assert(submitted == 1 && delays == 1);
    m = metrics();
    assert(m.submit_count == 1 && m.frame_count == 1 && m.failure_count == 0);
    assert(m.last_submit_to_complete_us == 1000 && m.max_submit_to_complete_us == 1000);
    assert(piano_lights_show(keys, false) == ESP_OK && submitted == 1);
    assert(metrics().skipped_frame_count == 1);
    assert(piano_lights_clear() == ESP_OK && submitted == 2);
    assert(piano_lights_clear() == ESP_OK && submitted == 3);
    keys[108] = true;
    assert(piano_lights_show(keys, false) == ESP_OK);
    assert(snapshot[0] == 12 && snapshot[3] == 12);
    old = submitted; old_waits = waits; old_delays = delays;
    assert(piano_lights_show(keys, false) == ESP_OK && submitted == old);
    assert(waits == old_waits && delays == old_delays);
    assert(piano_lights_show(NULL, false) == ESP_ERR_INVALID_ARG);
    assert(piano_lights_show(keys, false) == ESP_OK && submitted == old);
    assert(piano_lights_show(keys, true) == ESP_OK && submitted == old + 1);
    memset(frame, 255, sizeof(frame));
    assert(piano_lights_show_frame(frame) == ESP_OK);
    for (size_t i = 0; i < sizeof(frame); ++i) assert(snapshot[i] == 12 && frame[i] == 255);
    old = submitted;
    memset(frame, 13, sizeof(frame));
    assert(piano_lights_show_frame(frame) == ESP_OK && submitted == old);
    assert(piano_lights_show_frame(NULL) == ESP_ERR_INVALID_ARG);
    submit_error = 6;
    assert(piano_lights_clear() == 6 && submitted == old + 1);
    assert(metrics().failure_count == 1);
    submit_error = 0;
    assert(piano_lights_clear() == ESP_OK && submitted == old + 2);
    // A wait timeout must retain the bytes and must not cache the failed frame.
    wait_error = 7;
    old = submitted;
    assert(piano_lights_show(keys, false) == 7 && submitted == old + 1);
    assert(piano_lights_clear() == 7 && submitted == old + 1);
    assert(piano_lights_show_frame(frame) == 7 && submitted == old + 1);
    assert(memcmp(buffer, snapshot, sizeof(snapshot)) == 0);
    now += 5000;
    wait_error = 0;
    assert(piano_lights_show(keys, false) == ESP_OK && submitted == old + 2);
    m = metrics();
    assert(m.failure_count == 4 && m.last_submit_to_complete_us == 1000);
    assert(m.max_submit_to_complete_us == 8700);
    assert(m.frame_count == m.submit_count - 1);
    old = submitted;
    assert(piano_lights_show(keys, false) == ESP_OK && submitted == old);
    // Failed clear is retried even when the completed output was already black.
    assert(piano_lights_clear() == ESP_OK);
    wait_error = 7;
    assert(piano_lights_clear() == 7);
    old = submitted;
    wait_error = 0;
    assert(piano_lights_clear() == ESP_OK && submitted == old + 1);
    for (size_t i = 0; i < sizeof(snapshot); ++i) assert(snapshot[i] == 0);
    assert(piano_lights_start(PIANO_LIGHT_HIGH_FIRST) == ESP_ERR_INVALID_STATE);
    piano_lights_get_metrics(NULL);
    puts("light driver: dedup, force clear, retry, buffer lifetime, 288/112 tail, cap, timing and metrics passed");
    return 0;
}
'''


def main():
    with tempfile.TemporaryDirectory(prefix='piano-lights-host-') as temp:
        work = Path(temp)
        (work / 'stub.h').write_text(STUB, encoding='utf-8')
        for name in ('esp_err.h', 'esp_timer.h', 'driver/rmt_tx.h', 'driver/rmt_encoder.h',
                     'freertos/FreeRTOS.h', 'freertos/task.h'):
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('#include "stub.h"\n', encoding='utf-8')
        (work / 'test.c').write_text(HARNESS, encoding='utf-8')
        experimental = ROOT / 'firmware/experimental'
        exe = work / 'test'
        driver = ROOT / 'firmware/main/piano_lights.c'
        compile_command = ['gcc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                           '-fsanitize=address,undefined', '-I' + str(work),
                           '-I' + str(ROOT / 'firmware/main'), '-I' + str(experimental),
                           str(driver), str(experimental / 'piano_light_frame.c'),
                           str(experimental / 'piano_key_mapping.c'), str(work / 'test.c'),
                           '-lm', '-o', str(exe)]
        subprocess.run(compile_command, check=True, timeout=60)
        subprocess.run([str(exe)], check=True, timeout=30)
        for case in ('submit', 'timeout'):
            subprocess.run([str(exe), case], check=True, timeout=30)
        # Mutate only a disposable copy; both new cases must catch stale success caching.
        source = driver.read_text(encoding='utf-8')
        invalidation = '    s_last_frame_valid = false;'
        assert source.count(invalidation) == 1, 'Update the cache-invalidation mutation anchor'
        mutant = work / 'piano_lights_mutant.c'
        mutant.write_text(source.replace(invalidation, '    /* cache invalidation removed */'),
                          encoding='utf-8')
        mutant_exe = work / 'mutant-test'
        mutant_command = [str(mutant) if arg == str(driver) else
                          str(mutant_exe) if arg == str(exe) else arg
                          for arg in compile_command]
        subprocess.run(mutant_command, check=True, timeout=60)
        for case in ('submit', 'timeout'):
            result = subprocess.run([str(mutant_exe), case], capture_output=True,
                                    text=True, timeout=30)
            assert result.returncode != 0, f'{case}: stale-cache mutant unexpectedly passed'
            assert 'previous A must be retransmitted after failed B' in result.stderr, (
                f'{case}: mutant failed for an unexpected reason: {result.stderr}')
            print(f'{case}: removed cache invalidation rejected by A retransmission assertion')
        # Keep the existing frame/mapping regression runnable even if another core suite fails.
        frame_exe = work / 'frame-test'
        subprocess.run(['gcc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                        '-fsanitize=address,undefined', '-I' + str(experimental),
                        str(experimental / 'piano_light_frame.c'),
                        str(experimental / 'piano_key_mapping.c'),
                        str(experimental / 'piano_light_frame_test.c'),
                        '-lm', '-o', str(frame_exe)], check=True, timeout=60)
        subprocess.run([str(frame_exe)], check=True, timeout=30)


if __name__ == '__main__':
    main()
