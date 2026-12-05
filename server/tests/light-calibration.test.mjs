import test from 'node:test';
import assert from 'node:assert/strict';
import {calibratedCentres,allocateLightPixels} from '../light-calibration.mjs';
const config={anchors:[174.5,96.5,0.5],width:4};
test('three exact anchors, white layout and per-key correction',()=>{
 const c=calibratedCentres(config);assert.equal(c[0],174.5);assert.equal(c[39],96.5);assert.equal(c[87],0.5);
 assert.notEqual(c[40]-c[39],c[39]-c[38]);
 const d=calibratedCentres({...config,offsets:{60:0.1}});assert.equal(d[39],96.6);
});
test('solo expands, neighbours split without overlap, release restores and endpoints clip',()=>{
 const solo=allocateLightPixels(config,[60]);assert.equal(solo.counts[60],4);
 const chord=allocateLightPixels(config,[60,61]);assert.ok(chord.counts[60]>0&&chord.counts[61]>0);
 assert.ok(chord.pixels.filter(n=>n!==null).length<=8);
 assert.deepEqual(allocateLightPixels(config,[60]),solo);
 assert.equal(allocateLightPixels(config,[108]).counts[108],3);
 assert.equal(allocateLightPixels({...config,width:3},[60]).counts[60],3);
});
test('all old calibrated widths preserve anchors, offset units, direction and ownership',()=>{
 for(const width of [3,4]) for(const anchors of [[174.5,96.5,0.5],[0.5,78.5,174.5]]) {
  const calibration={anchors,width,offsets:{60:0.1}};
  const centres=calibratedCentres(calibration);
  assert.equal(centres[0],anchors[0]);assert.equal(centres[87],anchors[2]);
  assert.equal(centres[39],anchors[1]+0.1);
  const notes=Array.from({length:88},(_,i)=>21+i);
  const expected=Array(176).fill(null);
  for(let led=0;led<176;led++) {
   let best=Infinity;
   for(const note of notes) {
    const c=centres[note-21],start=Math.round(c-(width-1)/2),d=Math.abs(led-c);
    if(led>=start&&led<start+width&&d<best){expected[led]=note;best=d;}
   }
  }
  assert.deepEqual(allocateLightPixels(calibration,notes).pixels,expected);
  assert.deepEqual(allocateLightPixels(calibration,notes,false).pixels,expected);
 }
});

test('invalid direction, crossing and impossible density are exposed',()=>{
 assert.throws(()=>calibratedCentres({anchors:[0,100,50]}));
 assert.throws(()=>calibratedCentres({...config,offsets:{60:100}}));
 const crowded=allocateLightPixels({anchors:[1,1.1,1.2],width:3},[60,61,62,63,64]);
 assert.ok(crowded.unrepresented.length>0);
});
