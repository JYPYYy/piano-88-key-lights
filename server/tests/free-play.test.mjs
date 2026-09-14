import test from 'node:test';
import assert from 'node:assert/strict';
import {createSnapshotObservationModel as createFreePlayModel,keyPositions} from '../free-play.mjs';
function state(seq, notes=[]) {return {online:true,age_s:0.1,boot_id:'b',session_id:'s',snapshot:{active:true,input_connected:true,input_epoch:1,snapshot_sequence:seq,keys:Array.from({length:88},(_,i)=>({held:notes.includes(i+21)}))}};}
test('real snapshot holds, chord releases and freshness clear without invented events',()=>{
 const m=createFreePlayModel();m.update(state(1,[60,64]),0);
 assert.equal(m.frame(0).bars.length,2);
 m.update(state(2,[64]),500);assert.equal(m.frame(500).bars[0].end,500);
 m.update(state(4,[64]),1000);assert.equal(m.frame(1000).missed,true);
 assert.equal(m.frame(1000).bars.length,2);
 m.update(state(4,[64]),1800);assert.equal(m.frame(3100).held.size,0);
 assert.equal(m.frame(3100).bars.length,0);
});
test('offline, stopped, old input, boot and session changes never retain phantom holds',()=>{
 for(const change of [{online:false},{age_s:2},{session_id:null},{snapshot:{...state(2).snapshot,active:false}}]){
 const m=createFreePlayModel();m.update(state(1,[60]),0);m.update({...state(2,[60]),...change},500);
 assert.equal(m.frame(500).held.size,0);
 }
 const m=createFreePlayModel();m.update(state(1,[60]),0);m.update({...state(2,[]),boot_id:'new'},500);
 assert.equal(m.frame(500).bars.length,0);
});
test('white centres are equally spaced and black centres differ from MIDI-linear spacing',()=>{
 const keys=keyPositions(),whites=keys.filter(k=>!k.black);
 assert.equal(whites.length,52);
 for(let i=1;i<52;i++)assert.equal(whites[i].centre-whites[i-1].centre,1);
 assert.equal(keys[0].centre,0.5);assert.equal(keys[87].centre,51.5);
 assert.equal(keys[60-21].centre,23.5);
 assert.equal(keys[61-21].centre,24);
});
