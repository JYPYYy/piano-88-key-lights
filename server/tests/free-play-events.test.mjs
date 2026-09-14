import test from 'node:test';
import assert from 'node:assert/strict';
import {createFreePlayModel} from '../free-play.mjs';
const event = (sequence,time_us,velocity) => ({sequence,time_us,note:60,velocity});
const state = (events, sequence=events.at(-1)?.sequence??0, held=[], sampled_us=500000, epoch=1) => ({online:true,age_s:0,boot_id:'b',session_id:'s',snapshot:{active:true,input_connected:true,live_events:{epoch,sequence,sampled_us,connected:true,overflow:false,events,held}}});
test('120ms short note survives one report and retransmission does not duplicate',()=>{
 const m=createFreePlayModel(), s=state([event(1,100000,90),event(2,220000,0)]);
 m.update(s,500); const bars=m.frame(500).bars;
 assert.equal(bars.length,1); assert.equal(bars[0].end-bars[0].start,120);
 m.update(state(s.snapshot.live_events.events,2,[],1000000),1000);
 assert.equal(m.frame(1000).bars.length,1);
});
test('cross-report network jitter cannot stretch device note duration',()=>{
 const m=createFreePlayModel();
 m.update(state([event(1,100000,90)],1,[60],500000),500);
 m.update(state([event(1,100000,90),event(2,1100000,0)],2,[],1200000),1500);
 const bar=m.frame(1500).bars[0];assert.equal(bar.end-bar.start,1000);
});
test('gap reconciles held without fabricating attack; next epoch and disconnect clear',()=>{
 const m=createFreePlayModel();
 m.update(state([event(8,100000,90)],8,[60]),500);
 assert.equal(m.frame(500).held.size,1);assert.equal(m.frame(500).bars.length,0);assert.equal(m.frame(500).missed,true);
 m.update(state([],0,[],600000,2),600);assert.equal(m.frame(600).held.size,0);
 m.update({...state([],0),online:false},700);assert.equal(m.frame(700).bars.length,0);
});
test('legacy snapshot is unsupported and stale identical report never refreshes input',()=>{
 const m=createFreePlayModel();m.update({online:true,age_s:0,snapshot:{active:true,keys:[{held:true}]}},0);
 assert.equal(m.frame(0).supported,false);assert.equal(m.frame(0).bars.length,0);
 const s=state([event(1,100000,80)],1,[60]);m.update(s,500);m.update(s,2400);
 assert.equal(m.frame(2501).held.size,0);
});
