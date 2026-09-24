import test from 'node:test';
import assert from 'node:assert/strict';
import {createCalibrationPanel} from '../calibration-panel.mjs';

// 替身按真实 DOM 的分发方式来：addEventListener 和 onclick 是两条独立的路，
// 一次 click 会把两条都走一遍。以前替身把它们当成同一个东西，于是"同时绑两次"
// 这种在浏览器里点一下算两下的写法，在测试里完全看不出来。
function element(tag = 'div') {
  const listeners = [];
  const node = {
    tag, textContent: '', className: '', disabled: false, children: [],
    setAttribute() {},
    append(...nodes) { node.children.push(...nodes); },
    addEventListener(name, handler) { if (name === 'click') listeners.push(handler); },
    click(event = {}) {
      for (const handler of listeners) handler(event);
      if (typeof node.onclick === 'function') node.onclick(event);
    },
  };
  return node;
}

const doc = {createElement: tag => element(tag)};

// counts: {pitch: 累计按下次数}；held 单独给，模拟"按住"与"点一下就松"两种情形。
function snapshot(pitches, counts = {}) {
  return {keys: Array.from({length: 88}, (_, i) => ({
    held: pitches.includes(i + 21),
    presses: counts[i + 21] ?? 0,
  }))};
}

function setup() {
  const container = element();
  const lit = [];
  const panel = createCalibrationPanel({
    container, document: doc, noteName: n => String(n),
    locate: notes => lit.push(notes[0]),
  });
  const [title, intro, prompt, row, stats, verdict] = panel.card.children;
  const [startBtn, skipBtn, stopBtn] = row.children;
  return {panel, lit, prompt, stats, verdict, startBtn, skipBtn, stopBtn, title, intro};
}

test('the panel starts idle and only offers start', () => {
  const ui = setup();
  assert.equal(ui.startBtn.disabled, false);
  assert.equal(ui.skipBtn.disabled, true);
  assert.equal(ui.stopBtn.disabled, true);
  assert.match(ui.prompt.textContent, /尚未开始/);
});

test('starting lights a key and asks for it', () => {
  const ui = setup();
  ui.startBtn.click();
  assert.equal(ui.lit.length, 1);
  assert.ok(ui.lit[0] >= 21 && ui.lit[0] <= 108);
  assert.match(ui.prompt.textContent, /请按现在亮着的那个键/);
  assert.equal(ui.startBtn.disabled, true);
});

test('a key already held when the prompt appears is not mistaken for an answer', () => {
  const ui = setup();
  ui.startBtn.click();
  const asked = ui.lit[0];
  // 基线键必须和被问的键不同：被问的键是随机抽的，碰巧抽到 50 时旧写法会偶发失败。
  const held = asked === 50 ? 51 : 50;
  // 第一份快照只作基线：这时按着的键不算这一轮的回答。
  ui.panel.onSnapshot(snapshot([held], {[held]: 1}));
  assert.equal(ui.lit.length, 1, '基线不应推进到下一轮');
  // 之后新按下的键才算回答。
  ui.panel.onSnapshot(snapshot([held, asked], {[held]: 1, [asked]: 1}));
  assert.equal(ui.lit.length, 2, '回答之后应点亮下一个键');
  assert.match(ui.stats.textContent, /按对 1/);
});

test('pressing the wrong key still counts as an answer', () => {
  const ui = setup();
  ui.startBtn.click();
  const asked = ui.lit[0];
  const wrong = asked === 21 ? 22 : asked - 1;
  ui.panel.onSnapshot(snapshot([]));
  ui.panel.onSnapshot(snapshot([wrong], {[wrong]: 1}));
  assert.match(ui.stats.textContent, /有效 1 · 按对 0/);
});

test('skipping records a round without an answer', () => {
  const ui = setup();
  ui.startBtn.click();
  ui.skipBtn.click();
  assert.match(ui.stats.textContent, /已测 1 轮 · 有效 0/);
  assert.equal(ui.lit.length, 2, '跳过之后仍然进入下一轮');
});

test('a malformed snapshot never advances a round', () => {
  const ui = setup();
  ui.startBtn.click();
  ui.panel.onSnapshot({keys: []});
  ui.panel.onSnapshot(undefined);
  ui.panel.onSnapshot({});
  assert.equal(ui.lit.length, 1);
});

test('stopping early reports too few samples instead of inventing an offset', () => {
  const ui = setup();
  ui.startBtn.click();
  ui.skipBtn.click();
  ui.stopBtn.click();
  assert.match(ui.verdict.textContent, /样本不够/);
  assert.match(ui.verdict.textContent, /暂不建议采纳/);
  assert.equal(ui.startBtn.disabled, false);
});

test('a consistent shift is reported but requires independent visual retesting', () => {
  const ui = setup();
  ui.startBtn.click();
  for (let round = 0; round < 20; round++) {
    const asked = ui.lit[ui.lit.length - 1];
    const pressed = asked >= 108 ? asked : asked + 1;   // 一律按到右边一个键
    ui.panel.onSnapshot(snapshot([]));
    ui.panel.onSnapshot(snapshot([pressed], {[pressed]: round + 1}));
  }
  ui.stopBtn.click();
  assert.match(ui.verdict.textContent, /测到偏移/);
  assert.match(ui.verdict.textContent, /偏 右 1 键/);
  assert.match(ui.verdict.textContent, /建议采纳/);
  assert.match(ui.verdict.textContent, /暂不建议采纳/);
  assert.match(ui.verdict.textContent, /不是校准后实测改善/);
});

test('pressing exactly the lit key throughout reads as already aligned', () => {
  const ui = setup();
  ui.startBtn.click();
  for (let round = 0; round < 20; round++) {
    const asked = ui.lit[ui.lit.length - 1];
    ui.panel.onSnapshot(snapshot([]));
    ui.panel.onSnapshot(snapshot([asked], {[asked]: round + 1}));
  }
  ui.stopBtn.click();
  assert.match(ui.verdict.textContent, /已经对齐/);
  assert.match(ui.verdict.textContent, /暂不建议采纳/);
});

test('snapshots arriving before start are ignored', () => {
  const ui = setup();
  ui.panel.onSnapshot(snapshot([60]));
  assert.equal(ui.lit.length, 0);
  assert.match(ui.prompt.textContent, /尚未开始/);
});

test('a quick tap released between samples is still counted', () => {
  const ui = setup();
  ui.startBtn.click();
  const asked = ui.lit[0];
  ui.panel.onSnapshot(snapshot([], {}));            // 基线：没按、计数 0
  // 下一份快照里键已经松开（held=false），但按下次数涨了一次。
  ui.panel.onSnapshot(snapshot([], {[asked]: 1}));
  assert.equal(ui.lit.length, 2, '按下次数增加就该算一次回答，哪怕已经松手');
  assert.match(ui.stats.textContent, /有效 1 · 按对 1/);
});

// 一次点击就是一次。以前按钮同时绑了 addEventListener 和 onclick，在真实浏览器里
// 两条路都会走：点一下"跳过"实际跳两轮。替身当时把两者当成同一个东西，看不出来。
test('一次点击只算一次，不是两次', () => {
  const ui = setup();
  ui.startBtn.click();
  const first = ui.lit.length;
  ui.skipBtn.click();
  assert.equal(ui.lit.length, first + 1, '点一次跳过只该换一次键');
  assert.match(ui.stats.textContent, /已测 1 轮/);
});

// 真实页面里 locate 会返回命令回执（里面有命令号）。命令从下发到设备执行有延迟，
// 这段时间里人眼看到的还是上一轮亮着的键——他按下去，以前会被记成这一轮的回答，
// 数据是错的，看上去还像"没按就切换了"。现在要等设备报出这一条命令 executed。
function setupConfirmed() {
  const container = element();
  const lit = [];
  let nextId = 100;
  const ids = [];
  const panel = createCalibrationPanel({
    container, document: doc, noteName: n => String(n),
    locate: notes => { lit.push(notes[0]); const id = ++nextId; ids.push(id); return Promise.resolve({id}); },
  });
  const [title, intro, prompt, row, stats, verdict] = panel.card.children;
  const [startBtn, skipBtn, stopBtn] = row.children;
  const settle = () => new Promise(resolve => setImmediate(resolve));
  return {panel, lit, ids, prompt, stats, verdict, startBtn, skipBtn, stopBtn, settle};
}

function executed(id, keys) {
  return {mode: 'locate', ack_id: id, ack_status: 'executed', keys};
}

test('设备确认这一轮的灯之前，按下去的不算回答', async () => {
  const ui = setupConfirmed();
  ui.startBtn.click();
  await ui.settle();
  assert.match(ui.prompt.textContent, /正在点亮，先别按/);
  const keys = snapshot([], {});
  // 命令还没执行：这时候的按键是冲着上一轮的灯去的，不能算这一轮。
  ui.panel.onSnapshot({mode: 'locate', ack_id: ui.ids[0], ack_status: 'queued', keys: keys.keys});
  ui.panel.onSnapshot({mode: 'locate', ack_id: ui.ids[0], ack_status: 'queued',
                       keys: snapshot([60], {60: 1}).keys});
  assert.equal(ui.lit.length, 1, '不该因此换到下一轮');
  assert.match(ui.stats.textContent, /已测 0 轮|^$/);
});

test('设备确认之后才开始收，并且从确认那一刻重新取基线', async () => {
  const ui = setupConfirmed();
  ui.startBtn.click();
  await ui.settle();
  const id = ui.ids[0];
  // 确认这一刻手上已经按着 60（上一轮留下的），不能当成这一轮的回答。
  ui.panel.onSnapshot(executed(id, snapshot([60], {60: 3}).keys));
  ui.panel.onSnapshot(executed(id, snapshot([60], {60: 3}).keys));
  assert.equal(ui.lit.length, 1, '按住不放不是新按下');
  assert.match(ui.prompt.textContent, /请按现在亮着的那个键/);
  // 真按一个新键才算。
  ui.panel.onSnapshot(executed(id, snapshot([60, 64], {60: 3, 64: 1}).keys));
  assert.equal(ui.lit.length, 2, '答完要换下一轮');
  assert.match(ui.stats.textContent, /已测 1 轮/);
});

test('别的命令的回执不算这一轮的灯', async () => {
  const ui = setupConfirmed();
  ui.startBtn.click();
  await ui.settle();
  ui.panel.onSnapshot(executed(ui.ids[0] + 7, snapshot([], {}).keys));
  ui.panel.onSnapshot(executed(ui.ids[0] + 7, snapshot([60], {60: 1}).keys));
  assert.equal(ui.lit.length, 1, '认错命令就会把别人的灯当成自己的');
  assert.match(ui.prompt.textContent, /正在点亮，先别按/);
});

// 结论只活在浏览器里：服务端质检记录的 schema 是 extra='forbid'，加字段要动
// quality_api.py（分叉清单里的文件，今天被另一条线改过）。所以退一步——
// 结论连同原始样本整理成可复制的一段，并在本机留一份。
function withStorage(run) {
  const store = new Map();
  const previous = globalThis.localStorage;
  globalThis.localStorage = {
    getItem: key => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
  };
  try { return run(store); } finally { globalThis.localStorage = previous; }
}

test('出结论之后，结论和原始样本都能复制走', () => {
  withStorage(() => {
    const ui = setup();
    ui.startBtn.click();
    for (let i = 0; i < 14; i++) {
      ui.panel.onSnapshot(snapshot([], {}));
      ui.panel.onSnapshot(snapshot([60 + i], {[60 + i]: 1}));
    }
    ui.stopBtn.click();
    const copy = ui.panel.card.children[3].children[3];
    assert.equal(copy.textContent, '复制结论与样本');
    assert.equal(copy.hidden, false, '有结论了才露出来');
  });
});

test('结论存在本机，下次打开还看得到', () => {
  withStorage(store => {
    const first = setup();
    first.startBtn.click();
    for (let i = 0; i < 14; i++) {
      first.panel.onSnapshot(snapshot([], {}));
      first.panel.onSnapshot(snapshot([60 + i], {[60 + i]: 1}));
    }
    first.stopBtn.click();
    assert.ok(store.get('piano.calibration.lastReport'), '应当存下来');
    assert.match(store.get('piano.calibration.lastReport'), /样本（点亮键 → 实按键/);

    const again = setup();          // 重新挂载，相当于刷新页面
    assert.match(again.verdict.textContent, /上一次测量（存在本机）/);
  });
});

test('本机存不下也不能把这一次的结论弄丢', () => {
  const previous = globalThis.localStorage;
  globalThis.localStorage = {
    getItem() { throw new Error('site data blocked'); },
    setItem() { throw new Error('site data blocked'); },
  };
  try {
    const ui = setup();
    ui.startBtn.click();
    for (let i = 0; i < 14; i++) {
      ui.panel.onSnapshot(snapshot([], {}));
      ui.panel.onSnapshot(snapshot([60 + i], {[60 + i]: 1}));
    }
    ui.stopBtn.click();
    assert.match(ui.verdict.textContent, /：/, '存不下也要把结论显示出来');
  } finally {
    globalThis.localStorage = previous;
  }
});

// 上一轮用户测了十几轮就收工，有效样本却不够，结论只能是"样本不够"——等于白测。
// 差多少是确定的数，没有理由让人自己猜。
test('还差几轮才够，页面直接说出来', () => {
  const ui = setup();
  ui.startBtn.click();
  ui.panel.onSnapshot(snapshot([], {}));
  ui.panel.onSnapshot(snapshot([60], {60: 1}));
  assert.match(ui.stats.textContent, /还差 11 轮有效才能出结论/);
  for (let i = 1; i < 11; i++) {
    ui.panel.onSnapshot(snapshot([], {}));
    ui.panel.onSnapshot(snapshot([60 + i], {[60 + i]: 1}));
  }
  assert.match(ui.stats.textContent, /还差 1 轮有效才能出结论/);
  ui.panel.onSnapshot(snapshot([], {}));
  ui.panel.onSnapshot(snapshot([80], {80: 1}));
  assert.match(ui.stats.textContent, /样本够了，可以结束/);
});

test('跳过不算有效样本，页面不能让人误以为够了', () => {
  const ui = setup();
  ui.startBtn.click();
  for (let i = 0; i < 20; i++) ui.skipBtn.click();
  assert.match(ui.stats.textContent, /有效 0 /);
  assert.match(ui.stats.textContent, /还差 12 轮有效/);
});

// 新版不借邻键，旧版仍可能有光晕；不能把旧版观察口径说成所有固件的行为。
test('local preview and offset edits never send device commands', () => {
  const ui = setup();
  const preview = ui.panel.card.children.at(-1);
  const [heading, help, draft, notes, direction, selected, delta, render, adjust, compatibility, output] = preview.children;
  assert.match(heading.textContent, /浏览器几何预览.*设备临时预览（不保存）/);
  assert.match(output.textContent, /非设备回执/);
  assert.equal(ui.lit.length, 0);
  draft.value = JSON.stringify({anchors:[174.5,96.5,0.5],width:4,offsets:{60:0.1}});
  selected.value = '60'; delta.value = '0.2';
  adjust.click();
  const config = JSON.parse(draft.value);
  assert.deepEqual(config.anchors, [174.5,96.5,0.5]);
  assert.equal(config.width, 4);
  assert.ok(Math.abs(config.offsets[60] - 0.3) < 1e-10);
  assert.equal(ui.lit.length, 0);
  delta.value = '100';
  const before = draft.value;
  adjust.click();
  assert.match(output.textContent, /草稿无效/);
  assert.equal(draft.value, before);
  assert.equal(ui.lit.length, 0);
  draft.value = ''; direction.checked = false; notes.value = '21,108'; render.click();
  assert.match(output.textContent, /21: 3 灯/);
  assert.match(output.textContent, /108: 3 灯/);
});

test('区分新版不借邻键和旧版观察亮区中心', () => {
  const ui = setup();
  assert.match(ui.intro.textContent, /新版单个目标不借邻键/);
  assert.match(ui.intro.textContent, /旧固件若看上去像亮了三个——按中间那个/);
  assert.match(ui.intro.textContent, /至少 12 轮有效才出结论/);
});
