import test from 'node:test';
import assert from 'node:assert/strict';
import {clampLightLevel, readLightLevel, saveLightLevel, scaleLightColor} from '../light-preferences.mjs';
test('brightness remains bounded and preserves channel proportions', () => {
  assert.equal(clampLightLevel(100), 12);
  assert.equal(clampLightLevel(-1), 1);
  assert.equal(clampLightLevel('bad'), 4);
  assert.deepEqual(scaleLightColor([0, 12, 6], 4), [0, 4, 2]);
  assert.deepEqual(scaleLightColor([255, -1, 12], 255), [12, 0, 12]);
});
test('brightness persists without requiring storage access', () => {
  const values = new Map();
  const storage = {getItem: key => values.get(key), setItem: (key, value) => values.set(key, value)};
  assert.equal(readLightLevel(storage), 4);
  saveLightLevel(8, storage);
  assert.equal(readLightLevel(storage), 8);
  const denied = {getItem() {throw new Error('denied');}, setItem() {throw new Error('denied');}};
  assert.equal(readLightLevel(denied), 4);
  assert.equal(saveLightLevel(6, denied), 6);
});
