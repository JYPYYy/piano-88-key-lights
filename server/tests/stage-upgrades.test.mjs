import test, {afterEach} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {openStage} from '../music-stage.mjs';
import {
  PLAY_MODES,
  HAND_FILTERS,
  AUDIO_MODES,
  midiFromKeyboardEvent,
  createPianoSynthesizer,
  readStagePreferences,
  saveStagePreferences,
  readPracticeBest,
  savePracticeBest,
  buildBeatGrid,
  estimateInitialBpm,
  buildKeyboardLayout,
  renderGrandStaff,
  midiToDiatonicStep,
  computeKeyRangeViewport,
  buildMeasureSpans,
} from '../synthesia-engine.mjs';

const savedGlobals = {
  document: globalThis.document,
  requestAnimationFrame: globalThis.requestAnimationFrame,
  cancelAnimationFrame: globalThis.cancelAnimationFrame,
  performance: globalThis.performance,
  AudioContext: globalThis.AudioContext,
  EventSource: globalThis.EventSource,
  localStorage: globalThis.localStorage,
  navigatorDescriptor: Object.getOwnPropertyDescriptor(globalThis, 'navigator'),
};

afterEach(() => {
  globalThis.document = savedGlobals.document;
  globalThis.requestAnimationFrame = savedGlobals.requestAnimationFrame;
  globalThis.cancelAnimationFrame = savedGlobals.cancelAnimationFrame;
  globalThis.performance = savedGlobals.performance;
  globalThis.AudioContext = savedGlobals.AudioContext;
  globalThis.EventSource = savedGlobals.EventSource;
  globalThis.localStorage = savedGlobals.localStorage;
  if (savedGlobals.navigatorDescriptor) {
    Object.defineProperty(globalThis, 'navigator', savedGlobals.navigatorDescriptor);
  }
});

function createMemoryStorage() {
  const data = new Map();
  return {
    getItem(k) { return data.has(k) ? data.get(k) : null; },
    setItem(k, v) { data.set(String(k), String(v)); },
    removeItem(k) { data.delete(String(k)); },
    clear() { data.clear(); },
  };
}

function createFakeAudioEnv() {
  const notesStarted = [];
  const stopTimes = [];
  class FakeAudioContext {
    constructor() {
      this.currentTime = 1.0;
      this.state = 'running';
      this.destination = {};
    }
    resume() { return Promise.resolve(); }
    close() { return Promise.resolve(); }
    createGain() {
      return {
        gain: {setValueAtTime() {}, exponentialRampToValueAtTime() {}},
        connect() {},
      };
    }
    createOscillator() {
      const osc = {
        type: 'triangle',
        frequency: {setValueAtTime(v) { osc.freq = v; }},
        connect() {},
        start() { notesStarted.push({type: osc.type, freq: osc.freq}); },
        stop(t) { stopTimes.push(t); },
      };
      return osc;
    }
  }
  return {FakeAudioContext, notesStarted, stopTimes};
}

function createStageTestEnv({withCanvas = true} = {}) {
  const docListeners = new Map();
  const canvasCalls = [];
  function attr(attrs, name) {
    const match = attrs.match(new RegExp(`${name}="([^"]*)"`));
    return match ? match[1] : '';
  }

  function makeElement(tag) {
    let htmlValue = '';
    const el = {
      tagName: tag.toUpperCase(),
      className: '',
      attributes: {},
      dataset: {},
      style: {cssText: ''},
      children: [],
      parentNode: null,
      hidden: false,
      disabled: false,
      checked: false,
      value: '',
      min: '',
      max: '',
      clientWidth: 1040,
      clientHeight: 440,
      scrollWidth: 1040,
      scrollLeft: 0,
      textContent: '',
      title: '',
      classList: {
        toggle(name, force) {
          const set = new Set(el.className.split(/\s+/).filter(Boolean));
          if (force === undefined ? !set.has(name) : force) set.add(name);
          else set.delete(name);
          el.className = [...set].join(' ');
        },
        contains(name) {
          return el.className.split(/\s+/).includes(name);
        },
        add(name) { this.toggle(name, true); },
        remove(name) { this.toggle(name, false); },
      },
      setAttribute(name, val) {
        el.attributes[name] = String(val);
        if (name === 'class') el.className = String(val);
      },
      addEventListener() {},
      removeEventListener() {},
      append(...nodes) {
        for (const node of nodes) {
          const items = node.isFragment ? node.children : [node];
          for (const item of items) {
            item.parentNode = el;
            el.children.push(item);
          }
        }
      },
      replaceChildren(...nodes) {
        el.children = [];
        el.append(...nodes);
      },
      insertBefore(node, ref) {
        const idx = ref ? el.children.indexOf(ref) : -1;
        node.parentNode = el;
        if (idx >= 0) el.children.splice(idx, 0, node);
        else el.children.push(node);
      },
      remove() {
        if (!el.parentNode) return;
        const idx = el.parentNode.children.indexOf(el);
        if (idx >= 0) el.parentNode.children.splice(idx, 1);
        el.parentNode = null;
      },
      getContext() {
        if (!withCanvas || el.tagName !== 'CANVAS') return null;
        return {
          fillStyle: '',
          strokeStyle: '',
          lineWidth: 1,
          font: '',
          setTransform() {},
          fillRect(x, y, w, h) { canvasCalls.push([x, y, w, h]); },
          beginPath() {},
          roundRect() {},
          moveTo() {},
          lineTo() {},
          quadraticCurveTo() {},
          closePath() {},
          fill() {},
          stroke() {},
          fillText() {},
        };
      },
      matches(simple) {
        if (simple.startsWith('.')) return el.className.split(/\s+/).includes(simple.slice(1));
        const attrMatch = simple.match(/^\[([^=]+)="([^"]*)"\]$/);
        if (attrMatch) return el.attributes[attrMatch[1]] === attrMatch[2];
        const dm = simple.match(/^\[data-([a-z-]+)(?:="([^"]*)")?\]$/);
        if (dm) return dm[2] === undefined ? dm[1] in el.dataset : el.dataset[dm[1]] === dm[2];
        return el.tagName.toLowerCase() === simple.toLowerCase();
      },
      querySelector(selector) { return el.querySelectorAll(selector)[0] || null; },
      querySelectorAll(selector) {
        const parts = selector.trim().split(/\s+/);
        const matches = [];
        function walk(node, depthOk) {
          for (const child of node.children) {
            if (child.matches(parts[parts.length - 1]) && (parts.length === 1 || depthOk)) {
              matches.push(child);
            }
            const nextOk = parts.length > 1 ? (depthOk || child.matches(parts[0])) : false;
            walk(child, nextOk);
          }
        }
        walk(el, false);
        return matches;
      },
      get innerHTML() { return htmlValue; },
      set innerHTML(html) {
        htmlValue = String(html);
        el.children = [];
        const stack = [el];
        const voidTags = new Set(['input', 'img', 'circle', 'path', 'rect', 'br', 'hr']);
        const tokenRe = /<\/([a-zA-Z0-9]+)>|<([a-zA-Z0-9]+)([^>]*?)(\/?)>/g;
        let match;
        while ((match = tokenRe.exec(htmlValue))) {
          if (match[1]) { if (stack.length > 1) stack.pop(); continue; }
          const tagName = match[2].toLowerCase();
          const attrs = match[3] || '';
          const selfClosing = match[4] === '/' || voidTags.has(tagName);
          const child = makeElement(tagName);
          child.className = attr(attrs, 'class');
          const al = attr(attrs, 'aria-label');
          if (al) child.attributes['aria-label'] = al;
          const tp = attr(attrs, 'type');
          if (tp) child.attributes.type = tp;
          const dm = attr(attrs, 'data-mode');
          if (dm) { child.dataset.mode = dm; child.attributes['data-mode'] = dm; }
          const val = attr(attrs, 'value');
          if (val) child.value = val;
          stack[stack.length - 1].append(child);
          if (!selfClosing) stack.push(child);
        }
      },
    };
    return el;
  }

  const body = makeElement('body');
  const document = {
    body,
    hidden: false,
    fullscreenElement: null,
    createElement: tag => makeElement(tag),
    createElementNS: (_ns, tag) => makeElement(tag),
    createDocumentFragment: () => ({isFragment: true, children: [], append(...n) { this.children.push(...n); }}),
    querySelector: () => null,
    addEventListener(type, fn) {
      if (!docListeners.has(type)) docListeners.set(type, new Set());
      docListeners.get(type).add(fn);
    },
    removeEventListener(type, fn) {
      docListeners.get(type)?.delete(fn);
    },
  };
  return {document, body, docListeners, canvasCalls};
}

function makeDuetRevision() {
  return {
    revision_id: 'rev-upgrade-1',
    status: 'approved',
    title: 'Upgrade Suite',
    preview: {
      timeline: {
        ppq: 480,
        total_ticks: 1920,
        duration_us: 2_000_000,
        tempo_map: [{tick: 0, microseconds_per_quarter: 500_000}],
      },
      notes: [
        {note_id: 'l1', start_tick: 0, duration_tick: 480, pitch: 48, hand: 'left'},
        {note_id: 'r1', start_tick: 0, duration_tick: 480, pitch: 72, hand: 'right'},
        {note_id: 'l2', start_tick: 960, duration_tick: 480, pitch: 52, hand: 'left'},
        {note_id: 'r2', start_tick: 960, duration_tick: 480, pitch: 76, hand: 'right'},
      ],
    },
  };
}

test('#status 在 music-ui.html 不再被 display:none 隐藏且登录 401 报错可见', () => {
  const html = readFileSync(new URL('../music-ui.html', import.meta.url), 'utf8');
  const page = readFileSync(new URL('../music-page.mjs', import.meta.url), 'utf8');
  assert.doesNotMatch(html, /#status\{display:none\}/, '#status 不应再被静态 CSS 彻底隐藏');
  assert.match(html, /#status\[data-tone="error"\]/);
  assert.match(html, /图片存稿/);
  assert.doesNotMatch(html, /<b>乐谱图片识谱<\/b>/, '未接入 OCR 前不应标为自动识谱');
  assert.match(page, /账号或密码不正确，请检查后重试。/);
  assert.match(page, /el\.dataset\.tone = tone/);
});

test('键盘八度升降映射、Web Audio 自动伴奏策略与节拍网格解析准确', () => {
  assert.equal(midiFromKeyboardEvent('KeyQ'), 60);
  assert.equal(midiFromKeyboardEvent('KeyQ', 1), 72);
  assert.equal(midiFromKeyboardEvent('KeyQ', -2), 36);
  assert.equal(midiFromKeyboardEvent('KeyQ', 5), 84, '超出 +2 应钳制在 2 个八度内');
  assert.equal(midiFromKeyboardEvent('KeyZ', -3), 24, '48 - 24 = 24 仍在 A0..C8 内');

  const synth = createPianoSynthesizer();
  assert.equal(synth.shouldPlay('accompaniment'), false, '默认真琴静音策略下网页静音');
  synth.setMode(AUDIO_MODES.PREVIEW_ONLY);
  assert.equal(synth.shouldPlay('accompaniment'), true, 'PREVIEW_ONLY 支持试听与单手伴奏');
  assert.equal(synth.shouldPlay('key'), false, 'PREVIEW_ONLY 仍不对本地按键抢声');

  const {FakeAudioContext, notesStarted, stopTimes} = createFakeAudioEnv();
  globalThis.AudioContext = FakeAudioContext;
  const sustainSynth = createPianoSynthesizer({initialMode: AUDIO_MODES.ALWAYS_ON});
  sustainSynth.setSustain(false);
  sustainSynth.playNote(60, 0.2, {source: 'key'});
  const shortStop = stopTimes.at(-1);
  sustainSynth.setSustain(true);
  sustainSynth.playNote(62, 0.2, {source: 'key'});
  const longStop = stopTimes.at(-1);
  assert.ok(longStop > shortStop, '踩下延音踏板应延长 Web Audio 音符释音时间');
  assert.equal(sustainSynth.playTick(true), true);
  assert.ok(notesStarted.some(n => Math.round(n.freq) === 1320));
  sustainSynth.close();

  const beats = buildBeatGrid({
    ppq: 480,
    tempo_map: [
      {tick: 0, microseconds_per_quarter: 500_000}, // 120 BPM -> 0.5s/beat
      {tick: 960, microseconds_per_quarter: 250_000}, // 240 BPM -> 0.25s/beat
    ],
  }, 1.5);
  assert.equal(estimateInitialBpm({tempo_map: [{microseconds_per_quarter: 500_000}]}), 120);
  assert.equal(beats[0].time, 0);
  assert.equal(beats[0].accent, true);
  assert.equal(beats[1].time, 0.5);
  assert.equal(beats[1].accent, false);
  assert.equal(beats[2].time, 1.0);
  assert.equal(beats[2].bpm, 240);
  assert.equal(beats[3].time, 1.25);
});

test('舞台偏好持久化与单曲历史最佳成绩统计正确且防损坏回退', () => {
  const storage = createMemoryStorage();
  assert.equal(readStagePreferences(storage), null);
  saveStagePreferences({
    playMode: PLAY_MODES.SINGLE,
    handFilter: HAND_FILTERS.RIGHT,
    audioMode: AUDIO_MODES.PREVIEW_ONLY,
    speed: 0.75,
    metronome: true,
    octaveShift: 1,
  }, storage);
  const loaded = readStagePreferences(storage);
  assert.deepEqual(loaded, {
    playMode: PLAY_MODES.SINGLE,
    handFilter: HAND_FILTERS.RIGHT,
    audioMode: AUDIO_MODES.PREVIEW_ONLY,
    speed: 0.75,
    metronome: true,
    octaveShift: 1,
  });

  storage.setItem('piano-stage-prefs-v1', '{broken-json');
  assert.equal(readStagePreferences(storage), null);

  assert.equal(savePracticeBest('rev-1', {total: {judged: 0, score: 0}}, storage), null);
  const first = savePracticeBest('rev-1', {total: {judged: 10, score: 850, accuracy: 88, grade: 'A', maxCombo: 6}}, storage);
  assert.equal(first.bestScore, 850);
  assert.equal(first.playCount, 1);

  const lowerReplay = savePracticeBest('rev-1', {total: {judged: 10, score: 600, accuracy: 70, grade: 'B', maxCombo: 8}}, storage);
  assert.equal(lowerReplay.bestScore, 850, '低分重练不应覆盖历史最高分');
  assert.equal(lowerReplay.bestGrade, 'A');
  assert.equal(lowerReplay.maxCombo, 8);
  assert.equal(lowerReplay.playCount, 2);
  assert.equal(readPracticeBest('rev-1', storage).bestScore, 850);
});

test('单手分练自动伴奏发声、偏好回填、SSE实时流推送、Canvas缓存渲染与MIDI退出清理协同工作', async () => {
  const storage = createMemoryStorage();
  saveStagePreferences({
    handFilter: HAND_FILTERS.RIGHT,
    audioMode: AUDIO_MODES.PREVIEW_ONLY,
    octaveShift: 1,
  }, storage);
  globalThis.localStorage = storage;

  const {FakeAudioContext, notesStarted} = createFakeAudioEnv();
  globalThis.AudioContext = FakeAudioContext;

  const sources = [];
  class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.closed = false;
      this.listeners = new Map();
      sources.push(this);
    }
    addEventListener(name, fn) { this.listeners.set(name, fn); }
    close() { this.closed = true; }
  }
  globalThis.EventSource = FakeEventSource;

  const midiInput = {onmidimessage: null};
  let midiAccessRef = null;
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value: {
      requestMIDIAccess: async () => {
        midiAccessRef = {inputs: new Map([['in-1', midiInput]]), onstatechange: null};
        return midiAccessRef;
      },
    },
  });

  let rafCb = null;
  let nowMs = 1000;
  const {document, body, docListeners, canvasCalls} = createStageTestEnv({withCanvas: true});
  globalThis.document = document;
  globalThis.requestAnimationFrame = cb => { rafCb = cb; return 1; };
  globalThis.cancelAnimationFrame = () => {};
  globalThis.performance = {now: () => nowMs};

  const client = {
    request: async path => {
      if (path === '/quality/devices') {
        return {
          items: [{
            device_id: 'piano-sse-1',
            online: true,
            boot_id: 'boot-sse',
            session_id: null,
            snapshot: {active: false, input_connected: true, keys: []},
          }],
        };
      }
      return {};
    },
  };

  const close = openStage(makeDuetRevision(), null, client);
  try {
    await new Promise(r => setImmediate(r));
    const stageMain = body.querySelector('main');
    const handSelect = stageMain.querySelector('.hand-select');
    const audioSelect = stageMain.querySelector('.audio-select');
    const octVal = stageMain.querySelector('.oct-val');
    assert.equal(handSelect.value, 'right', '打开舞台应恢复保存的单手分练偏好');
    assert.equal(audioSelect.value, 'preview_only', '打开舞台应恢复保存的伴奏音源偏好');
    assert.equal(octVal.textContent, '+1', '打开舞台应恢复八度偏移偏好');

    // 验证有 Canvas 时不会在隐藏的 .notes 容器制造 .fallnote DOM 垃圾，且 HUD 节点实例复用
    const notesLayer = stageMain.querySelector('.notes');
    const hudOverlay = stageMain.querySelector('.synth-hud-overlay');
    const firstHudChild = hudOverlay.children[0];
    assert.equal(notesLayer.children.length, 0);
    assert.ok(canvasCalls.length > 0);

    // 验证 WebMIDI 绑定与快捷键八度升降
    const midiBtn = stageMain.querySelector('.midi-btn');
    await midiBtn.onclick();
    assert.equal(typeof midiInput.onmidimessage, 'function');
    for (const fn of docListeners.get('keydown') || []) fn({code: 'BracketRight'});
    assert.equal(octVal.textContent, '+2');

    // 验证 EventSource 已建链，且收到实琴按键推送后直接更新琴键高亮
    assert.equal(sources.length, 1);
    assert.equal(sources[0].url, '/music/v1/quality/piano-sse-1/events');
    sources[0].onmessage({
      data: JSON.stringify({
        device_id: 'piano-sse-1',
        online: true,
        boot_id: 'boot-sse',
        snapshot: {
          active: true,
          input_connected: true,
          live_events: {epoch: 1, sequence: 1, held: [72], events: [{sequence: 1, note: 72, velocity: 90}]},
          keys: [],
        },
      }),
    });
    const r1Key = stageMain.querySelectorAll('.key').find(k => String(k.dataset.midi) === '72');
    assert.equal(r1Key.classList.contains('held-live'), true);
    assert.equal(hudOverlay.children[0], firstHudChild, 'HUD 复用已有节点而不是每帧 innerHTML 重建');

    // 切到仅练右手跟弹：第 0 秒按下右手 72 音符后推进到 1.0 秒，左手伴奏音 (48/52) 必须发声
    const practiceBtn = stageMain.querySelector('[data-mode="practice_wait"]');
    practiceBtn.onclick();
    if (typeof rafCb === 'function') {
      nowMs += 50;
      rafCb(nowMs);
    }
    const leftC3Freq = Math.round(440 * Math.pow(2, (48 - 69) / 12));
    assert.ok(notesStarted.some(n => Math.round(n.freq) === leftC3Freq), '单手练习时左手伴奏音符 C3 (MIDI 48) 应当真实发声');
  } finally {
    close();
  }

  assert.equal(sources[0].closed, true, '关闭舞台必须关闭 EventSource');
  assert.equal(midiInput.onmidimessage, null, '关闭舞台必须解绑 WebMIDI 输入回调');
  assert.equal(midiAccessRef.onstatechange, null, '关闭舞台必须清理 WebMIDI 状态监听');
});

test('节拍器与4拍预备拍倒计时、多设备切换及结算最佳成绩去重持久化准确运行', async () => {
  const storage = createMemoryStorage();
  globalThis.localStorage = storage;
  const {FakeAudioContext, notesStarted} = createFakeAudioEnv();
  globalThis.AudioContext = FakeAudioContext;

  const sources = [];
  class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.closed = false;
      sources.push(this);
    }
    addEventListener() {}
    close() { this.closed = true; }
  }
  globalThis.EventSource = FakeEventSource;

  let rafCb = null;
  let nowMs = 1000;
  const {document, body} = createStageTestEnv({withCanvas: true});
  globalThis.document = document;
  globalThis.requestAnimationFrame = cb => { rafCb = cb; return 1; };
  globalThis.cancelAnimationFrame = () => {};
  globalThis.performance = {now: () => nowMs};

  const client = {
    request: async path => {
      if (path === '/quality/devices') {
        return {
          items: [
            {device_id: 'piano-a', online: true, boot_id: 'b-a', snapshot: {active: false, input_connected: true}},
            {device_id: 'piano-b', online: true, boot_id: 'b-b', snapshot: {active: true, input_connected: true}},
          ],
        };
      }
      return {};
    },
  };

  const close = openStage(makeDuetRevision(), null, client);
  try {
    await new Promise(r => setImmediate(r));
    const stageMain = body.querySelector('main');
    const deviceSelect = stageMain.querySelector('.device-select');
    assert.equal(deviceSelect.hidden, false, '存在多台设备时应显示设备切换下拉框');
    assert.equal(deviceSelect.children.length, 2);
    deviceSelect.value = 'piano-b';
    deviceSelect.onchange();
    await new Promise(r => setImmediate(r));
    assert.ok(sources.at(-1).url.includes('piano-b/events'));

    // 打开节拍器 + 预备拍后开始节奏挑战：验证 4..1 倒计时覆盖与节拍触发
    const metroBtn = stageMain.querySelector('.metronome-btn');
    const countBtn = stageMain.querySelector('.countin-btn');
    const countdownEl = stageMain.querySelector('.hud-countdown');
    const rhythmBtn = stageMain.querySelector('[data-mode="rhythm"]');
    metroBtn.onclick();
    countBtn.onclick();
    rhythmBtn.onclick();

    rafCb(nowMs);
    assert.equal(countdownEl.hidden, false);
    assert.equal(countdownEl.textContent, '3');
    for (let step = 0; step < 3; step++) {
      nowMs += 600;
      rafCb(nowMs);
    }
    assert.equal(countdownEl.hidden, true, '4拍预备拍结束后应隐藏倒计时并放行谱面时间');
    assert.ok(notesStarted.length >= 4, '预备拍4拍均应触发节拍器音效');

    // 推过曲长使节奏挑战自然结算一次，验证成绩保存且重复点结算卡不重复累计数
    nowMs += 3000;
    rafCb(nowMs);
    const modal = stageMain.querySelector('.stage-summary-modal');
    const summaryBtn = stageMain.querySelector('.summary-btn');
    assert.equal(modal.hidden, false);
    assert.equal(readPracticeBest('rev-upgrade-1', storage).playCount, 1);
    summaryBtn.onclick();
    assert.equal(readPracticeBest('rev-upgrade-1', storage).playCount, 1, '同轮次重复查看结算卡不应重复加次');
  } finally {
    close();
  }
});

test('大谱表五线谱渲染、智能音域缩放、小节拆分与 Synthesia 设置抽屉开关正常工作', async () => {
  // 1. 大谱表自然音阶步位与黑键升降记号正确
  assert.deepEqual(midiToDiatonicStep(60), {step: 35, sharp: false}); // C4
  assert.deepEqual(midiToDiatonicStep(61), {step: 35, sharp: true});  // C#4
  assert.deepEqual(midiToDiatonicStep(64), {step: 37, sharp: false}); // E4

  const staffDraws = [];
  const staffCtx = {
    fillStyle: '',
    font: '',
    globalAlpha: 1,
    fillRect(x, y, w, h) { staffDraws.push(['rect', x, y, w, h]); },
    beginPath() {},
    arc(x, y, r) { staffDraws.push(['arc', x, y, r]); },
    fill() {},
    fillText(t, x, y) { staffDraws.push(['text', t, x, y]); },
  };
  const beats = buildBeatGrid({ppq: 480, tempo_map: [{tick: 0, microseconds_per_quarter: 500_000}]}, 4.0);
  renderGrandStaff(staffCtx, {
    width: 900,
    height: 92,
    notes: [
      {pitch: 48, start: 0.2, end: 0.8, hand: 'left'},
      {pitch: 60, start: 0.4, end: 1.0, hand: 'right'}, // 中央C 带下加线
      {pitch: 66, start: 0.8, end: 1.4, hand: 'right'}, // F#4 带升号
    ],
    beats,
    nowSec: 0.4,
    targetNotes: [60],
    heldNotes: new Set([48]),
  });
  assert.ok(staffDraws.some(d => d[0] === 'text' && d[1] === '𝄞'), '应绘制高音谱号');
  assert.ok(staffDraws.some(d => d[0] === 'text' && d[1] === '𝄢'), '应绘制低音谱号');
  assert.ok(staffDraws.some(d => d[0] === 'text' && d[1] === '♯'), '黑键音符应标升号');
  assert.ok(staffDraws.filter(d => d[0] === 'arc').length >= 3, '应绘出高/低音音符符头');

  // 2. 音域自动聚焦计算：局部音域曲目应放大单键宽度并滚动居中到使用区段
  const layout = buildKeyboardLayout(1040);
  const autoVp = computeKeyRangeViewport([
    {pitch: 60, start: 0, end: 0.5},
    {pitch: 72, start: 0.5, end: 1.0},
  ], layout, 960, 'auto');
  assert.ok(autoVp.rollWidth > 960, '窄音域曲目在 auto 模式下应横向放大键宽');
  assert.ok(autoVp.scrollLeft > 0);
  const fullVp = computeKeyRangeViewport([{pitch: 60, start: 0, end: 0.5}], layout, 960, 'full88');
  assert.equal(fullVp.minMidi, 21);
  assert.equal(fullVp.maxMidi, 108);

  const measures = buildMeasureSpans(beats, 4.0);
  assert.equal(measures.length, 2, '4.0 秒 120BPM 应划分出 2 个 4 拍小节');
  assert.equal(measures[0].start, 0);
  assert.equal(measures[1].start, 2.0);

  // 3. 完整 Synthesizer 滤波器/混响路径验证
  const filterCalls = [];
  class RichAudioContext {
    constructor() { this.currentTime = 0.5; this.state = 'running'; this.destination = {}; }
    resume() { return Promise.resolve(); }
    close() { return Promise.resolve(); }
    createDynamicsCompressor() {
      return {threshold: {setValueAtTime() {}}, ratio: {setValueAtTime() {}}, connect() {}};
    }
    createDelay() {
      return {delayTime: {setValueAtTime() {}}, connect() {}};
    }
    createBiquadFilter() {
      const f = {type: '', frequency: {setValueAtTime(v) { filterCalls.push(v); }, exponentialRampToValueAtTime() {}}, Q: {setValueAtTime() {}}, connect() {}};
      return f;
    }
    createGain() {
      return {gain: {setValueAtTime() {}, exponentialRampToValueAtTime() {}}, connect() {}};
    }
    createOscillator() {
      return {type: '', frequency: {setValueAtTime() {}}, connect() {}, start() {}, stop() {}};
    }
  }
  globalThis.AudioContext = RichAudioContext;
  const richSynth = createPianoSynthesizer({initialMode: AUDIO_MODES.ALWAYS_ON});
  assert.equal(richSynth.playNote(60, 0.5, {source: 'key', velocity: 0.9}), true);
  assert.ok(filterCalls.length > 0, '高级合成路径应经过动态低通滤波器');
  richSynth.close();

  // 4. 舞台默认收起设置抽屉、展示五线谱且 F2/按钮能切换并保存偏好
  const storage = createMemoryStorage();
  globalThis.localStorage = storage;
  const {document, body, docListeners} = createStageTestEnv({withCanvas: true});
  globalThis.document = document;
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.performance = {now: () => 0};

  const close = openStage(makeDuetRevision());
  try {
    const stageMain = body.querySelector('main');
    const drawer = stageMain.querySelector('.stage-tools');
    const settingsBtn = stageMain.querySelector('.settings-btn');
    const notationWrap = stageMain.querySelector('.notation-wrap');
    const keyViewSelect = stageMain.querySelector('.keyview-select');
    assert.equal(drawer.hidden, true, '初始打开舞台时设置抽屉应默认收起，给瀑布流留足空间');
    assert.equal(notationWrap.hidden, false, '五线谱对照默认开启');
    settingsBtn.onclick();
    assert.equal(drawer.hidden, false, '点击⚙️设置应展开设置面板');

    for (const fn of docListeners.get('keydown') || []) fn({code: 'F2'});
    assert.equal(notationWrap.hidden, true, 'F2 快捷键应可收起五线谱');
    assert.equal(readStagePreferences(storage).showNotation, false);

    keyViewSelect.value = 'full88';
    keyViewSelect.onchange();
    assert.equal(readStagePreferences(storage).keyViewMode, 'full88');

    // 验证浅色谱纸 / 深色舞台一键切换、样式对比度守卫及持久化
    const themeBtn = stageMain.querySelector('.theme-btn');
    const styleTag = stageMain.children.find(n => n.tagName === 'STYLE');
    assert.ok(themeBtn, '顶栏应提供浅/深色舞台切换按钮');
    assert.ok(styleTag?.textContent.includes('.secondary:not(.hw-follow-btn):not(.active-toggle)'), '主题样式不应覆盖真琴跟弹按钮或激活切换键状态色');
    assert.ok(styleTag?.textContent.includes('.stage:not(.light-theme) .hw-follow-btn'), '深色主题下真琴跟弹按钮应具备高对比前景色');
    assert.ok(styleTag?.textContent.includes('.stage.light-theme .pedal-next'), '浅色主题下踏板指示圆点应具备明暗对比色');
    assert.ok(styleTag?.textContent.includes('.stage.light-theme .range-controls'), '浅色主题下 A-B 选段面板应有浅色样式');
    assert.equal(stageMain.classList.contains('light-theme'), true, '舞台默认启用暖白浅色谱纸主题');
    themeBtn.onclick();
    assert.equal(readStagePreferences(storage).stageTheme, 'dark');
    assert.equal(stageMain.classList.contains('light-theme'), false);
    themeBtn.onclick();
    assert.equal(readStagePreferences(storage).stageTheme, 'light');
    assert.equal(stageMain.classList.contains('light-theme'), true);
  } finally {
    close();
  }
  assert.equal(docListeners.get('keydown')?.size ?? 0, 0, 'close() 必须清理全局 keydown 监听');
});
