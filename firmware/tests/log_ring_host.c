// Host regression includes the real implementation; RTOS/log sinks alone are stubbed.
#include <assert.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "esp_log.h"
static char serial_output[4096];
static int sink(const char *fmt, va_list args) { return vsnprintf(serial_output, sizeof(serial_output), fmt, args); }
vprintf_like_t esp_log_set_vprintf(vprintf_like_t hook) { (void)hook; return sink; }
#include "log_ring.c"
static int emit(const char *fmt, ...) { va_list args; va_start(args, fmt); int n = log_ring_vprintf(fmt, args); va_end(args); return n; }
static void reset_ring(void) { s_head = 0; s_count = 0; s_dropped_overflow = 0; s_dropped_lock = 0; }
int main(void)
{
    char input[2048], output[4096]; size_t taken;
    assert(log_ring_init() == ESP_OK);
    const size_t lengths[] = {159,160,161,1024};
    for (size_t i = 0; i < sizeof(lengths)/sizeof(lengths[0]); ++i) {
        size_t len = lengths[i]; reset_ring(); memset(input, 'x', len); input[len] = '\0';
        assert(emit("%s", input) == (int)len); assert(strcmp(serial_output, input) == 0);
        assert(log_ring_take_json(output, sizeof(output), 1, &taken) == 163);
        assert(taken == 1 && strlen(output) == 163); assert(output[161] == '"');
    }
    reset_ring(); emit("%s", "abc\r\n"); log_ring_take_json(output,sizeof(output),1,&taken); assert(strcmp(output,"[\"abc\"]") == 0);
    reset_ring(); emit("%s", "\r\n"); assert(log_ring_pending() == 0);
    reset_ring(); emit("%s", ""); assert(log_ring_pending() == 0);
    reset_ring(); memset(input,'x',158); input[158]='\r'; input[159]='\n'; input[160]=0;
    emit("%s",input); log_ring_take_json(output,sizeof(output),1,&taken); assert(strlen(output)==162);
    reset_ring(); emit("%s", "\"\\\t\001"); log_ring_take_json(output,sizeof(output),1,&taken); assert(strcmp(output,"[\"\\\"\\\\  \"]")==0);
    // Every small output capacity: canaries, valid empty/full array, no premature consumption.
    for (size_t cap=0;cap<=12;cap++) {
        unsigned char guarded[32]; memset(guarded,0xA5,sizeof(guarded)); reset_ring(); emit("%s","x"); taken=99;
        size_t n=log_ring_take_json((char*)guarded+1,cap,1,&taken);
        assert(guarded[0]==0xA5 && guarded[cap+1]==0xA5);
        if(cap<3) { assert(n==0 && taken==0); }
        else if(cap<6) { assert(n==2 && taken==0 && strcmp((char*)guarded+1,"[]")==0); }
        else { assert(n==5 && taken==1 && strcmp((char*)guarded+1,"[\"x\"]")==0); }
        assert(s_count == (taken ? 0 : 1));
    }
    for(size_t cap=0;cap<=8;cap++) {
        unsigned char guarded[16]; memset(guarded,0xA5,sizeof(guarded));
        size_t n=log_ring_escape("\"\\\t\001",(char*)guarded+1,cap);
        assert(guarded[0]==0xA5 && guarded[cap+1]==0xA5);
        if(cap) assert(n<cap && guarded[n+1]==0); else assert(n==0);
    }
    reset_ring(); emit("a"); emit("b"); log_ring_take_json(output,10,2,&taken); assert(taken==2 && strcmp(output,"[\"a\",\"b\"]")==0);
    reset_ring(); for(size_t i=0;i<LOG_RING_LINES+2;i++) emit("%u",(unsigned)i);
    assert(log_ring_pending()==LOG_RING_LINES && log_ring_dropped()==2);
    puts("PASS real log_ring.c: truncation 159/160/161/1024, serial, CRLF, empty, escape, capacities 0..12, wrap");
    return 0;
}
