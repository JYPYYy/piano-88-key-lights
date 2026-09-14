import test from 'node:test';
import assert from 'node:assert/strict';
import {livePedalStates} from '../music-timeline.mjs';
const device = () => ({online: true, age_s: 0.1, boot_id: 'boot1', snapshot: {
  boot_id: 'boot1', input_connected: true,
  live_input: {epoch: 1, sequence: 4, sample_age_ms: 50, pedals: [127, 0, -1]},
  pedals: [{held: true}, {held: true}, {held: true}],
}});
const unknown = ['unknown', 'unknown', 'unknown'];
test('live pedals distinguish pressed, released and never observed', () => {
  assert.deepEqual(livePedalStates(device()), ['down', 'up', 'unknown']);
});
test('old firmware never falls back to historical quality controls', () => {
  const d = device(); delete d.snapshot.live_input;
  assert.deepEqual(livePedalStates(d), unknown);
});
test('disconnect, stale sample, old boot and missing epoch are unknown', () => {
  for (const change of [d => d.online = false, d => d.snapshot.input_connected = false,
    d => d.snapshot.boot_id = 'old', d => d.snapshot.live_input.epoch = 0,
    d => d.snapshot.live_input.sample_age_ms = 3000, d => d.age_s = null]) {
    const d = device(); change(d); assert.deepEqual(livePedalStates(d), unknown);
  }
  assert.deepEqual(livePedalStates(device(), 2850), unknown);
  assert.deepEqual(livePedalStates(device(), 2849), ['down', 'up', 'unknown']);
});
test('threshold and invalid values stay bounded', () => {
  const d = device(); d.snapshot.live_input.pedals = [63, 64, 128];
  assert.deepEqual(livePedalStates(d), ['up', 'down', 'unknown']);
});
