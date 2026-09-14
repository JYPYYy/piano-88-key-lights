import test from 'node:test';
import assert from 'node:assert/strict';
import {practiceTimeline, pedalStateAt} from '../music-timeline.mjs';

const revision = {status:'approved', revision_id:'pedal-test', preview:{
  timeline:{ppq:480,total_ticks:1920,tempo_map:[
    {tick:0,microseconds_per_quarter:500000},
    {tick:960,microseconds_per_quarter:1000000}]},notes:[],
  pedal_events:[{tick:240,track_id:1,sequence:1,channel:0,value:64},
    {tick:1200,track_id:1,sequence:2,channel:0,value:63}]}};

test('pedal uses note tempo map and exact threshold at event boundaries',()=>{
  const score=practiceTimeline(revision);
  assert.equal(score.pedals[0].time,.25);
  assert.equal(score.pedals[1].time,1.5);
  assert.equal(pedalStateAt(score,.249).state,'unknown');
  assert.equal(pedalStateAt(score,.25).state,'down');
  assert.equal(pedalStateAt(score,1.5).state,'up');
});
test('seeking and loop restart reconstruct state from full score',()=>{
  const score=practiceTimeline(revision);
  assert.equal(pedalStateAt(score,2).state,'up');
  assert.equal(pedalStateAt(score,1).state,'down');
  assert.equal(pedalStateAt(score,0).state,'unknown');
});
test('different channels are not falsely combined into one pedal',()=>{
  const score=practiceTimeline(revision);
  score.pedals.push({time:2,channel:1,value:127});
  assert.equal(pedalStateAt(score,2).state,'mixed');
});
test('legacy previews without pedal data remain readable',()=>{
  const old=structuredClone(revision);delete old.preview.pedal_events;
  assert.equal(pedalStateAt(practiceTimeline(old),1).state,'unknown');
});
