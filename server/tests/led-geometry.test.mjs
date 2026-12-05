import test from 'node:test';
import assert from 'node:assert/strict';
import {keyPositions} from '../free-play.mjs';

// 灯带和琴键的对应关系，到底该按什么来算。
//
// 装机固件（.tmp/quality-043-release/firmware/experimental/piano_light_frame.c）里是：
//     led = (pitch - 21) * 2 + pair
// ——**每个键平分两颗灯**。可是琴键不是等宽排列的：黑键夹在两个白键之间，
// 横向不占自己的位置。按键序号平分，等于假设 88 个键一样宽。
//
// 这几条把误差量出来，免得以后再凭感觉争论"要不要重构映射"。
const LEDS = 176;          // 有效灯数（88 键 × 2）
const WHITES = 52;
const LEDS_PER_WHITE = LEDS / WHITES;   // ≈3.385

// 真实几何：白键中心等距，黑键落在相邻两白键之间（keyPositions 就是这么算的）。
// 从高音端往低音端数，位置 = (52 - centre) 个白键宽。
function trueLed(key) {
  return (WHITES - key.centre) * LEDS_PER_WHITE;
}

// 装机固件的算法，取那一对灯的中心。
function naiveLed(note) {
  return (108 - note) * 2 + 0.5;
}

test('一个白键宽装得下三到四颗灯，不是两颗', () => {
  assert.ok(LEDS_PER_WHITE > 3 && LEDS_PER_WHITE < 3.5,
            '每白键 ' + LEDS_PER_WHITE.toFixed(3) + ' 颗灯');
  // 两颗灯只有 13.9mm，白键约 23.5mm：就算正中，也只点亮六成键宽。
  const pitchMm = 1000 / 144;
  assert.ok(2 * pitchMm < 23.5 * 0.65, '两灯只覆盖白键的 ' +
            ((2 * pitchMm) / 23.5 * 100).toFixed(0) + '%');
});

test('按键序号平分两灯，几何上必然偏——最大差近一个键', () => {
  let worst = 0;
  for (const key of keyPositions()) {
    const diff = naiveLed(key.note) - trueLed(key);
    if (Math.abs(diff) > Math.abs(worst)) worst = diff;
  }
  // 实测 −2.58 颗灯 ≈ 0.76 个白键宽。留一点余量，但必须仍然"大得离谱"。
  assert.ok(Math.abs(worst) > 2, '最大偏差只有 ' + worst.toFixed(2) + ' 颗灯？几何变了就要重算这条');
  assert.ok(Math.abs(worst) / LEDS_PER_WHITE > 0.7,
            '换算成键宽 ' + (Math.abs(worst) / LEDS_PER_WHITE).toFixed(2));
});

test('三锚点按键序号插值也补不平——参数化本身就不对', () => {
  const keys = keyPositions();
  const truth = new Map(keys.map(key => [key.note, trueLed(key)]));
  const anchors = [[21, truth.get(21)], [60, truth.get(60)], [108, truth.get(108)]];
  const anchored = note => {
    const [low, high] = note <= 60 ? [anchors[0], anchors[1]] : [anchors[1], anchors[2]];
    const t = (note - low[0]) / (high[0] - low[0]);
    return low[1] + t * (high[1] - low[1]);
  };
  let worst = 0;
  for (const key of keys) {
    const diff = anchored(key.note) - truth.get(key.note);
    if (Math.abs(diff) > Math.abs(worst)) worst = diff;
  }
  // 实测 −1.41 颗灯 ≈ 0.42 个白键：比两灯好，但仍然点不准。
  assert.ok(Math.abs(worst) > 1, '锚点模型残差 ' + worst.toFixed(2) + ' 颗灯');
  assert.ok(Math.abs(worst) / LEDS_PER_WHITE > 0.3, '仍有 ' +
            (Math.abs(worst) / LEDS_PER_WHITE).toFixed(2) + ' 个键的残差');
});

test('改按白键位置插值，两个端点就够，残差归零', () => {
  const keys = keyPositions();
  // 端点：A0 与 C8 的真实灯位。中间全部按白键位置线性推。
  const low = keys.find(key => key.note === 21);        // A0
  const high = keys.find(key => key.note === 108);      // C8
  const modelled = key => trueLed(low) +
    ((key.centre - low.centre) / (high.centre - low.centre)) * (trueLed(high) - trueLed(low));
  let worst = 0;
  for (const key of keys) {
    const diff = modelled(key) - trueLed(key);
    if (Math.abs(diff) > Math.abs(worst)) worst = diff;
  }
  assert.ok(Math.abs(worst) < 1e-9, '按白键位置插值应当是精确的，实际差 ' + worst);
});
