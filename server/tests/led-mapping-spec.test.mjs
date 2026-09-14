import test from 'node:test';
import assert from 'node:assert/strict';
import {keyPositions} from '../free-play.mjs';

// 正确映射的可执行规格。
//
// led-geometry.test.mjs 量出了"按键序号平分两灯"错在哪（高音端偏 0.76 个白键）。
// 这一份接着把**对的算法**写出来，并给出逐键的黄金表，好让固件那边改完能逐条比对。
//
// 这里只是规格与参照实现，**不参与页面运行**；真正的映射在
// firmware/experimental/piano_light_frame.c（分叉清单，不由这条线动手）。
//
// 模型只有三个量：
//   leds        有效灯数（176）
//   whiteWidth  白键宽（23.5mm，标准琴）
//   blackWidth  黑键宽（约 9.5mm）
// 灯距由 leds 与键盘总宽推出，不另外给——推出来是 6.94mm，正好对上 144 灯/米。
const LEDS = 176;
const WHITES = 52;
const WHITE_MM = 23.5;
const BLACK_MM = 9.5;
const KEYBOARD_MM = WHITES * WHITE_MM;
const MM_PER_LED = KEYBOARD_MM / LEDS;

// 一个键覆盖哪些灯：灯心落在这个键的物理跨度之内就点亮。
// 位置一律从高音端（C8 那头，灯 0）往低音端算，和装机固件的灯序一致。
function spanOf(key) {
  const widthMm = key.black ? BLACK_MM : WHITE_MM;
  const centreMm = (WHITES - key.centre) * WHITE_MM;
  const from = (centreMm - widthMm / 2) / MM_PER_LED;
  const to = (centreMm + widthMm / 2) / MM_PER_LED;
  const leds = [];
  // 灯 i 的灯心在 (i + 0.5) 个灯距处。
  for (let led = Math.max(0, Math.floor(from)); led < Math.min(LEDS, Math.ceil(to)); led++) {
    if (led + 0.5 >= from && led + 0.5 < to) leds.push(led);
  }
  return leds;
}

const keys = keyPositions();
const white = keys.filter(key => !key.black);
const black = keys.filter(key => key.black);

test('灯距由键盘宽度推出来，正好是 144 灯/米那一条', () => {
  assert.ok(Math.abs(MM_PER_LED - 1000 / 144) < 0.02,
            '灯距算出来 ' + MM_PER_LED.toFixed(3) + 'mm');
});

test('白键各点 3 或 4 颗灯——这就是"三灯四灯"的由来', () => {
  const counts = new Set(white.map(key => spanOf(key).length));
  assert.deepEqual([...counts].sort(), [3, 4],
                   '白键灯数出现了 ' + [...counts].sort().join('/'));
  // 3.385 颗/白键，所以四颗的比三颗少一些，但两者都得有。
  const four = white.filter(key => spanOf(key).length === 4).length;
  assert.ok(four > 10 && four < 42, '四灯白键 ' + four + ' 个');
});

test('黑键窄，按真实宽度只点 1 或 2 颗', () => {
  const counts = new Set(black.map(key => spanOf(key).length));
  assert.ok([...counts].every(n => n === 1 || n === 2),
            '黑键灯数出现了 ' + [...counts].sort().join('/'));
});

test('白键把整条灯带铺满，不重不漏', () => {
  const seen = new Map();
  for (const key of white) {
    for (const led of spanOf(key)) {
      assert.ok(!seen.has(led), `灯 ${led} 同时属于 ${seen.get(led)} 和 ${key.note}`);
      seen.set(led, key.note);
    }
  }
  assert.equal(seen.size, LEDS, '白键只盖住了 ' + seen.size + ' / ' + LEDS + ' 颗灯');
});

// 黑键在物理上压在相邻白键的上方，跨度必然与白键相交。
// 装机页面写的"相邻键同时按会缩窄避让"，避让的就是这一块。
test('黑键与相邻白键必然相交——避让规则要解决的正是这个', () => {
  const overlapping = black.filter(key => {
    const mine = new Set(spanOf(key));
    return white.some(other => spanOf(other).some(led => mine.has(led)));
  });
  assert.equal(overlapping.length, black.length, '有黑键没和任何白键相交？几何变了');
});

// 黄金表：固件改完拿这几行逐条比对。灯号从高音端 0 起。
test('逐键黄金表：几个有代表性的键该点哪几颗灯', () => {
  // 这张表是参照实现算出来的，不是手写的——手写就等于又猜一遍业务规则。
  const golden = {
    108: [0, 1, 2],            // C8 最高音，贴着灯带起点
    107: [3, 4, 5, 6],         // B7 —— 装机固件在这里偏得最狠
    96:  [24, 25, 26],         // C7
    61:  [94],                 // C#4 黑键，只占一颗
    60:  [95, 96, 97],         // C4 中央 C
    33:  [149, 150, 151],      // A1
    21:  [173, 174, 175],      // A0 最低音，贴着灯带末端
  };
  for (const [note, expected] of Object.entries(golden)) {
    const key = keys.find(k => k.note === Number(note));
    assert.deepEqual(spanOf(key), expected,
                     `MIDI ${note} 算出来是 ${JSON.stringify(spanOf(key))}`);
  }
});

// 逐键比"有没有交集"没意义——两灯窄，多数键还是会压在正确跨度里，
// 错的是**中心**。B7 那里中心差两颗灯，正好是高音端漂移最狠的地方。
test('装机固件点亮的中心，在高音端明显偏掉了', () => {
  const centreOf = leds => leds.reduce((sum, led) => sum + led, 0) / leds.length;
  const naiveCentre = note => (108 - note) * 2 + 0.5;
  const drift = note => naiveCentre(note) - centreOf(spanOf(keys.find(k => k.note === note)));
  // 低音端与中央 C 只差半颗灯——量化误差，人眼看不出来。
  for (const note of [21, 33, 60]) {
    assert.ok(Math.abs(drift(note)) <= 0.5, `MIDI ${note} 差了 ${drift(note).toFixed(2)} 颗灯`);
  }
  // B7 差两颗灯，约 0.6 个白键宽——看得见，而且指错键。
  assert.ok(Math.abs(drift(107)) >= 2, 'B7 只差 ' + drift(107).toFixed(2) + ' 颗灯？几何变了就要重算');
  assert.ok(Math.abs(drift(107)) / (LEDS / WHITES) > 0.5,
            '换算成键宽 ' + (Math.abs(drift(107)) / (LEDS / WHITES)).toFixed(2));
});
