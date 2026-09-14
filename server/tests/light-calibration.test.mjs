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
test('invalid direction, crossing and impossible density are exposed',()=>{
 assert.throws(()=>calibratedCentres({anchors:[0,100,50]}));
 assert.throws(()=>calibratedCentres({...config,offsets:{60:100}}));
 const crowded=allocateLightPixels({anchors:[1,1.1,1.2],width:3},[60,61,62,63,64]);
 assert.ok(crowded.unrepresented.length>0);
});
