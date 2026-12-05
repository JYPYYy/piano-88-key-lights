#include "quality_check.h"
#include "piano_light_frame.h"
#include "piano_key_mapping.h"
#include <assert.h>
#include <string.h>
#include <stdio.h>

static unsigned lit(const uint8_t *frame)
{
    unsigned i, count = 0;
    for (i = 0; i < 176; i++) count += (frame[i*3] || frame[i*3+1] || frame[i*3+2]);
    for (i = 0; i < 528; i++) assert(frame[i] <= 12);
    return count;
}

static void run(unsigned width)
{
    piano_key_calibration_t config = {.anchors = {0,80,175}, .width = 4};
    quality_check_t check;
    bool keys[128] = {false};
    uint8_t a[528], b[528], q[528], solo[528], qsolo[528];
    uint8_t color[3] = {12,12,12}, notes[2] = {60,61};
    float centres[88];
    unsigned i, endpoint;
    config.width = width;
    assert(piano_key_centres(&config, centres));
    config.offsets[40] = 82 - centres[40];
    assert(piano_key_mapping_set(&config));
    quality_check_init(&check);
    assert(quality_check_start(&check,1,1,0,0,0,0,false));
    assert(check.disambiguate_colors);
    check.disambiguate_colors = false;
    assert(quality_check_command(&check,2,QUALITY_ECHO,color,1));
    keys[60] = true;check.keys[39].held = true;
    assert(piano_light_frame(keys,PIANO_LIGHT_LOW_FIRST,false,solo));
    quality_check_frame(&check,2,qsolo);
    assert(lit(solo)==width && lit(qsolo)==width);
    keys[61] = true;check.keys[40].held = true;
    assert(piano_light_frame(keys,PIANO_LIGHT_LOW_FIRST,false,a));
    quality_check_frame(&check,2,q);
    assert(lit(a)==width+2 && lit(q)==width+2);
    for(i=0;i<176;i++) assert((a[i*3]!=0)==(q[i*3]!=0));
    keys[60]=keys[61]=false;
    keys[61]=true;keys[60]=true;
    check.keys[39].held=check.keys[40].held=false;
    check.keys[40].held=true;check.keys[39].held=true;
    assert(piano_light_frame(keys,PIANO_LIGHT_LOW_FIRST,false,b));
    assert(memcmp(a,b,sizeof(a))==0);
    quality_check_frame(&check,2,b);assert(memcmp(q,b,sizeof(q))==0);
    keys[61]=false;check.keys[40].held=false;
    assert(piano_light_frame(keys,PIANO_LIGHT_LOW_FIRST,false,b));
    assert(memcmp(solo,b,sizeof(b))==0);
    quality_check_frame(&check,2,b);assert(memcmp(qsolo,b,sizeof(b))==0);
    // Locate colours expose ownership: LED81 is equidistant and belongs to white C4.
    assert(quality_check_locate(&check,3,notes,2,12,3));
    quality_check_frame(&check,4,a);
    assert(a[81*3]==12 && a[81*3+1]==0 && a[81*3+2]==12);
    assert(a[82*3]==0 && a[82*3+1]==12 && a[82*3+2]==12);
    notes[0]=61;notes[1]=60;
    assert(quality_check_locate(&check,4,notes,2,12,5));
    quality_check_frame(&check,6,b);assert(memcmp(a,b,sizeof(a))==0);
    assert(quality_check_command(&check,5,QUALITY_ECHO,color,7));
    for(endpoint=0;endpoint<2;endpoint++)
    {
        memset(keys,0,sizeof(keys));memset(check.keys,0,sizeof(check.keys));
        keys[endpoint?108:21]=true;check.keys[endpoint?87:0].held=true;
        assert(piano_light_frame(keys,PIANO_LIGHT_LOW_FIRST,false,a));
        quality_check_frame(&check,8,b);
        assert(lit(a)==(endpoint?2:width-1));assert(lit(b)==lit(a));
    }
    piano_key_mapping_clear();
}
int main(void)
{
    run(3);run(4);
    puts("both actual frames: width3/4 adjacency, tie, order, release, clipping, cap PASS");
    return 0;
}
