import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import * as follow from '../song-follow.mjs';
import {buildSteps, targetsForStep, heldPitches, LOCATE_MAX_TARGETS} from '../song-follow.mjs';

const note = (start, pitch, end = start + 0.4) => ({start, end, pitch});

function snapshot(pitches) {
  return {keys: Array.from({length: 88}, (_, i) => ({held: pitches.includes(i + 21)}))};
}

test('notes starting together become one chord step', () => {
  const {steps} = buildSteps([note(0, 60), note(0.01, 64), note(0.02, 67), note(1, 62)]);
  assert.equal(steps.length, 2);
  assert.deepEqual(steps[0].pitches, [60, 64, 67]);
  assert.deepEqual(steps[1].pitches, [62]);
});

test('a repeated pitch inside one chord is not counted twice', () => {
  const {steps} = buildSteps([note(0, 60), note(0.005, 60)]);
  assert.deepEqual(steps[0].pitches, [60]);
});

test('notes outside the 88 keys are reported rather than silently dropped', () => {
  const {steps, skippedOutside} = buildSteps([note(0, 20), note(0, 60), note(0, 109)]);
  assert.equal(skippedOutside, 2);
  assert.deepEqual(steps[0].pitches, [60]);
});

test('a chord wider than the device limit lights the lowest few and says so', () => {
  const pitches = Array.from({length: 17}, (_, i) => 36 + i * 2);
  const step = {pitches};
  const targets = targetsForStep(step);
  assert.equal(targets.lit.length, LOCATE_MAX_TARGETS);
  assert.deepEqual(targets.lit, pitches.slice(0, 16));
  assert.deepEqual(targets.unlit, [pitches[16]]);
  assert.equal(targets.truncated, true);
});

test('five-to-ten note two-hand chords and four note chords fit entirely without truncation', () => {
  const targets = targetsForStep({pitches: [60, 64, 67, 72]});
  assert.deepEqual(targets.lit, [60, 64, 67, 72]);
  assert.deepEqual(targets.unlit, []);
  assert.equal(targets.truncated, false);
  const tenNote = targetsForStep({pitches: [36, 43, 48, 52, 55, 60, 64, 67, 72, 76]});
  assert.equal(tenNote.lit.length, 10);
  assert.equal(tenNote.truncated, false);
});

test('held pitches come from the 88 key snapshot, and unknown stays unknown', () => {
  assert.deepEqual(heldPitches(snapshot([21, 108])), [21, 108]);
  assert.equal(heldPitches({keys: []}), null);
  assert.equal(heldPitches({}), null);
  assert.equal(heldPitches(undefined), null);
});

test('an empty score produces no steps and never throws', () => {
  assert.deepEqual(buildSteps([]).steps, []);
  assert.deepEqual(buildSteps(undefined).steps, []);
  assert.deepEqual(targetsForStep(undefined), {lit: [], unlit: [], truncated: false});
});

// The browser must not run a second judge. Whether a step is complete, whether a
// repeated key has to be released first, when to advance -- all of that lives on
// the device (practice_session / quality_follow) and is pinned by host tests
// there. A browser copy could disagree with the hardware, and the player would
// believe the screen. This is the guard against it creeping back.
test('judging does not live in the browser', () => {
  for (const name of ['createFollow', 'advance', 'state', '__test']) {
    assert.equal(follow[name], undefined, name + ' belongs on the device, not here');
  }
  const source = readFileSync(fileURLToPath(new URL('../song-follow.mjs', import.meta.url)), 'utf8');
  assert.doesNotMatch(source, /awaitingRelease/);
  assert.doesNotMatch(source, /\bmissing\b/);
  assert.deepEqual(Object.keys(follow).sort(),
                   ['CHORD_TOLERANCE_S', 'LOCATE_MAX_TARGETS', 'buildSteps',
                    'heldPitches', 'targetsForStep']);
});
