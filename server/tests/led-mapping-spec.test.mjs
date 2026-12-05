import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {nominalCentres} from '../free-play.mjs';
import {allocateLightPixels} from '../light-calibration.mjs';

test('fixed conflict vectors keep solo midpoint without stealing neighbour pixels', () => {
  const cases = [
    [[60,61], [[60,[96]],[61,[94,95]]]],
    [[21,22], [[21,[173,174,175]],[22,[172]]]],
    [[60,64,67], [[60,[95,96,97]],[64,[88,89,90]],[67,[81,82,83,84]]]],
  ];
  for (const [notes, expected] of cases) for (const high of [true,false]) {
    const pixels = allocateLightPixels(null,notes,high).pixels;
    const fixed = Array(176).fill(null);
    for (const [note, leds] of expected) for(const led of leds) fixed[high?led:175-led]=note;
    assert.deepEqual(pixels,fixed);
  }
});

test('all two-note combinations keep visible solo centres in both directions', () => {
  for (const high of [true,false]) {
    const solo = Array.from({length:88},(_,i)=>allocateLightPixels(null,[i+21],high).pixels.flatMap((v,j)=>v===null?[]:[j]));
    for(let a=21;a<=108;a++) for(let b=a+1;b<=108;b++) {
      const view=allocateLightPixels(null,[a,b],high);
      for(const note of [a,b]) {
        const occupied=view.pixels.flatMap((v,i)=>v===note?[i]:[]), original=solo[note-21];
        assert.ok(occupied.length>0);
        assert.equal(occupied[0]+occupied.at(-1),original[0]+original.at(-1));
        assert.ok(occupied.every(led=>original.includes(led)));
      }
    }
  }
});

// One shared set of literal vectors: C executes them, Node reads them here.
const source = readFileSync(new URL('../../firmware/experimental/piano_light_frame_test.c', import.meta.url), 'utf8');
const vectors = [...source.matchAll(/GEOMETRY_VECTOR\((\d+), (\d+), (\d+)\)/g)].map(m => m.slice(1).map(Number));
const pixelsFor = (note, high = true) => allocateLightPixels(null, [note], high).pixels.flatMap((v, i) => v === null ? [] : [i]);

test('C and JavaScript share normalized 3/4 LED golden vectors', () => {
  assert.equal(vectors.length, 8);
  for (const [note, start, count] of vectors) {
    assert.deepEqual(pixelsFor(note), Array.from({length: count}, (_, i) => start + i));
  }
});

test('all 88 keys choose minimum centre error and mirror in both directions', () => {
  const widths = new Set();
  for (const high of [true, false]) {
    const centres = nominalCentres(high);
    for (let note = 21; note <= 108; note++) {
      const actual = pixelsFor(note, high), centre = centres[note - 21];
      widths.add(actual.length);
      assert.ok(actual.every(i => i >= 0 && i < 176));
      assert.deepEqual(actual, pixelsFor(note, !high).map(i => 175 - i).reverse());
      const error = Math.abs((actual[0] + actual.at(-1)) / 2 - centre);
      for (const width of [3, 4]) {
        const start = Math.max(0, Math.min(176 - width, Math.round(centre - (width - 1) / 2)));
        assert.ok(error <= Math.abs(start + (width - 1) / 2 - centre) + 1e-5);
      }
    }
  }
  assert.deepEqual([...widths].sort(), [3, 4]);
});

test('dense targets have deterministic nearest ownership, narrow and restore on release', () => {
  const notes = Array.from({length:88}, (_,i) => i + 21);
  for (const high of [true, false]) {
    const all = allocateLightPixels(null, notes, high), centres = nominalCentres(high);
    assert.deepEqual(all, allocateLightPixels(null, [...notes].reverse(), high));
    assert.deepEqual(all.unrepresented, []);
    for (const [led, owner] of all.pixels.entries()) {
      if (owner === null) continue; // Symmetric narrowing may leave a deliberate dark edge.
      const nearest = [...notes].sort((a,b) => Math.abs(led-centres[a-21])-Math.abs(led-centres[b-21]) || a-b)[0];
      assert.equal(owner, nearest);
    }
    for (const note of notes) {
      const solo = allocateLightPixels(null, [note], high);
      assert.ok(all.counts[note] <= solo.counts[note]);
      const occupied = all.pixels.flatMap((v,i)=>v===note?[i]:[]);
      const original = solo.pixels.flatMap((v,i)=>v===note?[i]:[]);
      assert.equal(occupied[0]+occupied.at(-1),original[0]+original.at(-1));
      assert.deepEqual(allocateLightPixels(null, [note, note], high), solo);
    }
  }
});
