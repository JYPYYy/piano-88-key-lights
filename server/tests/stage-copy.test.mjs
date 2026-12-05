import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

// 练习舞台这一页确实不接收真实按键——那句要保留。但"真琴跟弹尚未接入"作为
// 功能陈述已经是假的：0.1.28–0.1.32 把它做通并在真机上验过，只是由硬件质检页驱动。
// 一个页面说某功能不存在、而它其实能用，比没有提示更糟：人会以为还得等。
const STAGE = readFileSync(fileURLToPath(new URL('../music-stage.mjs', import.meta.url)), 'utf8');

test('the stage does not claim follow-play is missing', () => {
  for (const stale of ['尚未接入', '尚未接通']) {
    assert.doesNotMatch(STAGE, new RegExp(stale), stale + '：跟弹已经能用了');
  }
});

test('it still says plainly that this page takes no real keys', () => {
  assert.match(STAGE, /不接收真实按键/);
});

// 指路要指到最短的那条。"跟弹在硬件质检页"曾经是对的，现在不是最短的了：
// 曲库里点开这一首就有「用真琴开始跟弹」。把人从舞台指回质检页、再在那边把
// 同一首选一遍，是把人往远路上带。
test('and it points at the shortest way to actually start', () => {
  assert.match(STAGE, /曲库页/);
  assert.match(STAGE, /用真琴开始跟弹/);
  assert.doesNotMatch(STAGE, /质检页/, '质检页不再是开始跟弹的入口');
});

test('the wait mode stays disabled here, because this page does not drive it', () => {
  assert.match(STAGE, /data-mode="wait" disabled/);
  assert.match(STAGE, /<button class="play" disabled>/);
});
