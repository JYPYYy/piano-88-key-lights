import test from 'node:test';
import assert from 'node:assert/strict';
import {PROBE_KEYS, verdict, createStripProbe} from '../strip-probe.mjs';

// 六个键要分开三种成因：算法自带的漂移、灯带整体贴偏、焊点。
// 判定必须诚实——分不出来就说分不出来，不从残缺的样本里硬推。

function answersOf(map) {
  return PROBE_KEYS.map(key => ({...key, side: map[key.name] ?? null}));
}

const DRIFT = {A1: 'centre', D2: 'centre', G3: 'centre', B6: 'right', E7: 'right', B7: 'right'};
const OFFSET = {A1: 'right', D2: 'right', G3: 'right', B6: 'right', E7: 'right', B7: 'right'};
const ALIGNED = {A1: 'centre', D2: 'centre', G3: 'centre', B6: 'centre', E7: 'centre', B7: 'centre'};

test('探针分对照组和判别组，两组都得有', () => {
  const controls = PROBE_KEYS.filter(k => k.role === 'control');
  const probes = PROBE_KEYS.filter(k => k.role === 'probe');
  assert.equal(controls.length, 3);
  assert.equal(probes.length, 3);
  // 判别组必须落在高音端——漂移在那里才够大，看得见。
  assert.ok(probes.every(k => k.note >= 90), '判别组：' + probes.map(k => k.note).join(','));
  assert.ok(controls.every(k => k.note <= 60), '对照组：' + controls.map(k => k.note).join(','));
});

test('低音正、高音偏右只报告趋势，不武断归因旧算法', () => {
  const out = verdict(answersOf(DRIFT));
  assert.equal(out.kind, 'drift');
  assert.match(out.detail, /键→灯映射/);
  assert.match(out.detail, /不能单独确定原因/);
});

test('同向偏移不等于偏移量相同，也不保证只调起点', () => {
  const out = verdict(answersOf(OFFSET));
  assert.equal(out.kind, 'offset');
  assert.match(out.detail, /没有测偏移量/);
  assert.match(out.detail, /不能判断是否只需调整起点/);
});

test('新版抽查对齐不再被误判为几何推断错误或全88键通过', () => {
  const out = verdict(answersOf(ALIGNED));
  assert.equal(out.kind, 'aligned');
  assert.match(out.title, /基本对齐/);
  assert.match(out.detail, /不是全部88键通过/);
});

test('没有规律 → 说没规律，并指向焊点那条路', () => {
  const out = verdict(answersOf({A1: 'left', D2: 'centre', G3: 'right', B6: 'centre', E7: 'left', B7: 'right'}));
  assert.equal(out.kind, 'unclear');
  assert.match(out.detail, /焊点/);
});

test('没答完就不给结论，跳过的不算数', () => {
  const out = verdict(answersOf({A1: 'centre', D2: 'centre', G3: 'centre', B6: 'right'}));
  assert.equal(out.kind, 'incomplete');
  assert.match(out.detail, /已答 4 \/ 6/);
  assert.match(out.detail, /跳过的不算数/);
});

// —— 面板 ——
// 替身按真实 DOM 的分发方式来：addEventListener 和 onclick 是两条独立的路，
// 一次 click 两条都走。把它们当成同一个东西，"绑了两次"这种在浏览器里
// 点一下算两下的写法就看不出来（calibration-panel 就这么放过去一个）。
function element(tag = 'div') {
  const kids = [];
  const listeners = [];
  const node = {
    tag, textContent: '', className: '', disabled: false,
    get children() { return kids; },
    setAttribute() {},
    append(...nodes) { kids.push(...nodes); },
    addEventListener(name, handler) { if (name === 'click') listeners.push(handler); },
    click(event = {}) {
      for (const handler of listeners) handler(event);
      if (typeof node.onclick === 'function') node.onclick(event);
    },
  };
  return node;
}
const doc = {createElement: tag => element(tag)};

function setup() {
  const container = element();
  const lit = [];
  let id = 500;
  const probe = createStripProbe({
    container, document: doc,
    locate: notes => { lit.push(notes[0]); return Promise.resolve({id: ++id}); },
  });
  const [title, intro, prompt, row, tally, result] = probe.card.children;
  const [startBtn, leftBtn, centreBtn, rightBtn, skipBtn] = row.children;
  return {probe, lit, prompt, tally, result, startBtn, leftBtn, centreBtn, rightBtn, skipBtn,
          settle: () => new Promise(resolve => setImmediate(resolve)),
          confirm: () => probe.onSnapshot({mode: 'locate', ack_id: id, ack_status: 'executed'})};
}

test('设备确认这一轮的灯亮了，才让人回答', async () => {
  const ui = setup();
  ui.startBtn.click();
  await ui.settle();
  assert.equal(ui.lit.length, 1);
  assert.match(ui.prompt.textContent, /正在点亮，先别答/);
  ui.confirm();
  assert.match(ui.prompt.textContent, /灯落在这个键的哪一边/);
});

test('六个答完给出结论，并把每个键的实测一起写出来', async () => {
  const ui = setup();
  ui.startBtn.click();
  for (let i = 0; i < PROBE_KEYS.length; i++) {
    await ui.settle();
    ui.confirm();
    const key = PROBE_KEYS[i];
    (key.role === 'control' ? ui.centreBtn : ui.rightBtn).click();
  }
  await ui.settle();
  assert.match(ui.result.textContent, /高音端存在偏右趋势/);
  assert.match(ui.result.textContent, /不能单独确定原因/);
  assert.match(ui.result.textContent, /A1 正好/);
  assert.match(ui.result.textContent, /B7 偏右/);
  assert.equal(ui.startBtn.disabled, false, '结束后要能重测');
});
