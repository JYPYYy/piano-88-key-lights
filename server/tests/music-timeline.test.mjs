import test from 'node:test';
import assert from 'node:assert/strict';
import {keyboardLayout, practiceTimeline} from '../music-timeline.mjs';

const revision = {status: 'approved', revision_id: 'version1', preview: {
  timeline: {ppq: 480, total_ticks: 960, tempo_map: [
    {tick: 0, microseconds_per_quarter: 500000},
    {tick: 480, microseconds_per_quarter: 1000000},
  ]}, notes: [
    {note_id: 'one', pitch: 60, start_tick: 240, duration_tick: 480, hand: 'unknown'},
    {note_id: 'outside', pitch: 109, start_tick: 0, duration_tick: 480, hand: 'unknown'},
  ],
}};
test('full A0-C8 layout has 52 white keys and 36 black keys without cropping', () => {
  const keys = keyboardLayout();
  assert.equal(keys.length, 88);
  assert.equal(keys[0].pitch, 21);
  assert.equal(keys[87].pitch, 108);
  assert.equal(keys.filter(k => !k.black).length, 52);
  assert.ok(keys.every(k => k.left >= 0 && k.left + k.width <= 1 + 1e-12));
});
test('tempo crossing uses original score seconds and does not guess hands', () => {
  const result = practiceTimeline(revision);
  const note = result.notes.find(n => n.note_id === 'one');
  assert.equal(note.start, 0.25);
  assert.equal(note.end, 1);
  assert.equal(note.hand, 'unknown');
  assert.equal(result.duration, 1.5);
  assert.equal(result.outsideKeyboard, 1);
  assert.equal(revision.preview.notes[0].start, undefined);
});
test('unconfirmed drafts cannot enter practice', () => {
  assert.throws(() => practiceTimeline({...revision, status: 'review_required'}), /已确认/);
});
