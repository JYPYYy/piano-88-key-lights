import test from 'node:test';
import assert from 'node:assert/strict';
import {selectPracticeRange} from '../practice-range.mjs';
import {syntheticWait} from './synthetic-release.mjs';
const score = {duration: 4, notes: [
  {pitch: 60, start: 0, end: 1}, {pitch: 64, start: 0, end: 1},
  {pitch: 67, start: 2, end: 3}, {pitch: 72, start: 3, end: 4},
]};
test('A inclusive, B exclusive in original seconds', () => {
  const range = selectPracticeRange(score, 0, 3);
  assert.deepEqual(range.groups, [{time: 0, pitches: [60, 64]}, {time: 2, pitches: [67]}]);
  assert.equal(range.b, 3);
  assert.equal(score.notes.length, 4);
});
test('invalid, reversed, outside, empty and nonfinite ranges reject', () => {
  for (const [a, b] of [[-1, 2], [2, 2], [3, 2], [0, 5], [NaN, 3], [0, Infinity], [1, 2]]) {
    assert.throws(() => selectPracticeRange(score, a, b));
  }
});
test('notes crossing either boundary require explicit sustain policy', () => {
  assert.throws(() => selectPracticeRange(score, 0.5, 3), /sustained/);
  assert.throws(() => selectPracticeRange(score, 0, 0.5), /sustained/);
});
test('loop reset clears held and pedal; requires new epoch and explicit baseline', () => {
  const wait = syntheticWait([[60]]);
  wait.reconnect(1);
  wait.start({epoch: wait.epoch, releasedSequence: wait.sequence});
  wait.input({epoch: 1, seq: 1, deviceTimeUs: 1000, type: 'cc64', value: 127});
  wait.input({epoch: 1, seq: 2, deviceTimeUs: 2000, type: 'note_on', pitch: 60, velocity: 90});
  assert.equal(wait.state, 'finished');
  assert.throws(() => wait.resetLoop(1), /fresh_epoch/);
  assert.equal(wait.state, 'finished');
  wait.resetLoop(2);
  assert.equal(wait.index, 0);
  assert.equal(wait.state, 'paused');
  assert.deepEqual(wait.snapshot().held, []);
  assert.equal(wait.pedal, false);
  wait.input({epoch: 1, seq: 3, type: 'note_on', pitch: 60, velocity: 90});
  assert.equal(wait.index, 0);
  assert.throws(() => wait.start(), /baseline/);
  wait.start({epoch: wait.epoch, releasedSequence: wait.sequence});
  wait.input({epoch: 2, seq: 1, deviceTimeUs: 1000, type: 'note_on', pitch: 60, velocity: 90});
  assert.equal(wait.state, 'finished');
});
test('unfinished groups cannot silently loop past missing notes', () => {
  const wait = syntheticWait([[60, 64]]);
  assert.throws(() => wait.resetLoop(1), /not_finished/);
});
