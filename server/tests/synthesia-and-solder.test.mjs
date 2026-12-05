import test from 'node:test';
import assert from 'node:assert/strict';
import {
  PLAY_MODES,
  HAND_FILTERS,
  AUDIO_MODES,
  buildKeyboardLayout,
  projectNotesForPlayMode,
  createPracticeScorer,
  renderSynthesiaFrame,
  renderScoreMinimap,
  buildStarterDemoMidis,
  barPalette,
  midiFromKeyboardEvent,
  createPianoSynthesizer,
} from '../synthesia-engine.mjs';
import {
  createSession,
  record,
  summarise,
  buildSegmentedCalibration,
  buildSolderJointCalibration,
} from '../calibration.mjs';
import {calibratedCentres, allocateLightPixels} from '../light-calibration.mjs';
import {createCalibrationPanel} from '../calibration-panel.mjs';

test('88键布局包含52白键与36黑键，且C4/A0几何与唱名标签准确', () => {
  const layout = buildKeyboardLayout(1040);
  assert.equal(layout.keys.length, 88);
  assert.equal(layout.keys.filter(k => !k.black).length, 52);
  assert.equal(layout.keys.filter(k => k.black).length, 36);
  const a0 = layout.byMidi.get(21);
  const c4 = layout.byMidi.get(60);
  const c8 = layout.byMidi.get(108);
  assert.equal(a0.label, 'A0');
  assert.equal(c4.label, 'C4');
  assert.equal(c4.solfege, 'Do4');
  assert.equal(c8.label, 'C8');
  assert.ok(a0.x < c4.x && c4.x < c8.x);
  assert.equal(midiFromKeyboardEvent('KeyQ'), 60);
});

test('单人模式、双人四手联弹、双人同曲PK三种编制投影与色彩分区正确', () => {
  const rawNotes = [
    {pitch: 48, start: 0.5, end: 1.0, hand: 'unknown'},
    {pitch: 64, start: 0.5, end: 1.0, hand: 'unknown'},
    {pitch: 72, start: 1.2, end: 1.8, hand: 'right'},
  ];

  // 1. 单人模式：按 C4 (60) 自动归属左右手
  const single = projectNotesForPlayMode(rawNotes, {playMode: PLAY_MODES.SINGLE, splitNote: 60});
  assert.equal(single.length, 3);
  assert.equal(single[0].hand, 'left');
  assert.equal(single[1].hand, 'right');
  assert.notEqual(barPalette(single[0]).fill, barPalette(single[1]).fill);

  // 2. 双人四手联弹：splitNote 左侧归 1P，右侧归 2P
  const coop = projectNotesForPlayMode(rawNotes, {playMode: PLAY_MODES.DUET_COOP, splitNote: 60});
  assert.equal(coop.length, 3);
  assert.equal(coop[0].player, 1);
  assert.equal(coop[1].player, 2);
  assert.equal(barPalette(coop[0]).badge, '1P');
  assert.equal(barPalette(coop[1]).badge, '2P');

  // 3. 双人同曲PK：同一旋律克隆至 1P 左半区 (<60) 与 2P 右半区 (>=60)
  const pk = projectNotesForPlayMode(rawNotes, {playMode: PLAY_MODES.DUET_PK, splitNote: 60});
  const p1Notes = pk.filter(n => n.player === 1);
  const p2Notes = pk.filter(n => n.player === 2);
  assert.ok(p1Notes.length >= 2 && p2Notes.length >= 2);
  assert.ok(p1Notes.every(n => n.pitch < 60), '1P 音符全部落在左半场');
  assert.ok(p2Notes.every(n => n.pitch >= 60), '2P 音符全部落在右半场');
});

test('互动跟弹等待模式与双人同步率判定：未按齐时暂停瀑布流，按齐后放行计分', () => {
  const coopNotes = projectNotesForPlayMode([
    {pitch: 48, start: 1.0, end: 1.5},
    {pitch: 64, start: 1.0, end: 1.5},
  ], {playMode: PLAY_MODES.DUET_COOP, splitNote: 60});

  const scorer = createPracticeScorer(coopNotes, {playMode: PLAY_MODES.DUET_COOP, splitNote: 60});
  // 到达 1.0s 时未按键 -> 暂停等待
  const wait1 = scorer.checkWaitStep(1.0, new Set([48]));
  assert.equal(wait1.paused, true);
  assert.deepEqual(wait1.missingNotes, [64]);

  // 2P 也按下 64 -> 放行并记双人同步命中
  const wait2 = scorer.checkWaitStep(1.05, new Set([48, 64]));
  assert.equal(wait2.paused, false);
  assert.equal(wait2.stepCompleted, true);
  const summary = scorer.summary();
  assert.equal(summary.p1.perfect, 1);
  assert.equal(summary.p2.perfect, 1);
  assert.equal(summary.duetSyncRate, 100);
});

test('节奏挑战模式：Perfect / Good / Miss 实时分流统计 1P 与 2P 成绩', () => {
  const coopNotes = projectNotesForPlayMode([
    {pitch: 48, start: 1.0, end: 1.4},
    {pitch: 64, start: 1.0, end: 1.4},
    {pitch: 67, start: 2.0, end: 2.4},
  ], {playMode: PLAY_MODES.DUET_COOP, splitNote: 60});

  const scorer = createPracticeScorer(coopNotes, {playMode: PLAY_MODES.DUET_COOP, splitNote: 60});
  // 1.02s 时 1P 按下 48 (Perfect)，2P 稍晚在 1.10s 按下 64 (Good)
  scorer.evaluateRhythm(1.02, new Set([48]), [48]);
  scorer.evaluateRhythm(1.10, new Set([48, 64]), [64]);
  // 2.25s 时 67 超过 Miss 窗口未按
  scorer.evaluateRhythm(2.25, new Set(), []);

  const s = scorer.summary();
  assert.equal(s.p1.perfect, 1);
  assert.equal(s.p2.good, 1);
  assert.equal(s.p2.miss, 1);
});

test('Canvas 60fps 渲染器在单人与双人模式下均正常绘制瀑布流、判定线与88键', () => {
  const calls = [];
  const ctx = {
    fillStyle: '',
    strokeStyle: '',
    lineWidth: 1,
    font: '',
    fillRect(x, y, w, h) { calls.push(['rect', x, y, w, h]); },
    beginPath() {},
    roundRect() {},
    fill() { calls.push(['fill']); },
    stroke() { calls.push(['stroke']); },
    fillText(t, x, y) { calls.push(['text', t, x, y, ctx.fillStyle]); },
  };
  const notes = projectNotesForPlayMode([
    {pitch: 48, start: 0.2, end: 0.8},
    {pitch: 61, start: 0.3, end: 0.9},
  ], {playMode: PLAY_MODES.DUET_COOP, splitNote: 60});

  renderSynthesiaFrame(ctx, {
    notes,
    nowSec: 0.25,
    playMode: PLAY_MODES.DUET_COOP,
    splitNote: 60,
    heldNotes: new Set([48]),
    targetNotes: [61],
    loopA: 0.4,
    loopB: 1.5,
  });
  assert.ok(calls.length > 100, '应当绘制背景、网格、双人分界线、音符与88键');
  assert.ok(calls.some(c => c[0] === 'text' && String(c[1]).includes('1P')), '包含双人半区标识');
  const loopAText = calls.find(c => c[0] === 'text' && String(c[1]).includes('A 起点'));
  assert.ok(loopAText && loopAText[4] === '#0369a1', `浅色主题 A/B 标记应使用高对比度深青色，实际: ${loopAText?.[4]}`);
});

test('1米焊点跳变与分段测量结果可一键转换为通过几何与单调性校验的88键校准草稿', () => {
  const session = createSession();
  for (let i = 0; i < 32; i++) {
    const lit = 21 + Math.floor((87 * i) / 32);
    // 模拟 1 米焊点（第 68 键附近）之后偏移 2 个键
    record(session, lit, lit + (lit < 68 ? 0 : 2));
  }
  const summary = summarise(session);
  assert.equal(summary.verdict, 'segmented');

  const draft = buildSegmentedCalibration(summary);
  const centres = calibratedCentres(draft);
  assert.equal(centres.length, 88);
  for (let i = 0; i < centres.length; i++) {
    assert.ok(centres[i] >= 0 && centres[i] <= 175, 'LED centre 必须在 0..175 (176颗灯珠) 边界内');
    if (i > 0) assert.ok(centres[i] < centres[i - 1], '高音在0端时中心位置严格单调递减');
  }
  // 逐键验证点亮分配不越界、不交叉
  for (let midi = 21; midi <= 108; midi++) {
    const alloc = allocateLightPixels(draft, [midi]);
    assert.equal(alloc.pixels.length, 176);
    assert.ok(alloc.counts[midi] >= 1);
  }

  // 直接按焊点灯珠差生成草稿同样合法
  const solderDraft = buildSolderJointCalibration({
    breakAtKey: 65,
    beforeLeds: 0,
    afterLeds: -1.6,
    slopeLedsPerKey: -0.01,
  });
  const solderCentres = calibratedCentres(solderDraft);
  assert.equal(solderCentres.length, 88);
  for (let i = 0; i < solderCentres.length; i++) {
    assert.ok(solderCentres[i] >= 0 && solderCentres[i] <= 175);
    if (i > 0) assert.ok(solderCentres[i] < solderCentres[i - 1]);
  }
});

test('校准面板提供1米焊点分段补偿输入框与一键生成分段草稿（填入本地预览与候选回调）', () => {
  const element = (tag = 'div') => {
    const listeners = [];
    const node = {
      tag, textContent: '', className: '', value: '', disabled: false, hidden: false, children: [],
      setAttribute() {},
      append(...nodes) { node.children.push(...nodes); },
      addEventListener(name, fn) { if (name === 'click') listeners.push(fn); },
      click() { for (const fn of listeners) fn(); if (typeof node.onclick === 'function') node.onclick(); },
    };
    return node;
  };
  const container = element();
  const candidates = [];
  const panel = createCalibrationPanel({
    container,
    document: {createElement: tag => element(tag)},
    noteName: n => String(n),
    locate: () => {},
    onCandidate: (config, info) => candidates.push({config, info}),
  });
  const preview = panel.card.children.at(-1);
  const draftTextarea = preview.children[2];
  const solderBox = preview.children.find(node => node.className === 'qc-solder-box');
  assert.ok(solderBox, '本地预览折叠区内应包含 .qc-solder-box');
  const walk = node => [node, ...(node.children || []).flatMap(walk)];
  const nodes = walk(solderBox);
  const inputs = nodes.filter(node => node.tag === 'input');
  assert.equal(inputs.length, 3);
  inputs[0].value = '68';
  inputs[1].value = '0';
  inputs[2].value = '2.5';
  const solderBtn = nodes.find(node => node.tag === 'button' && node.textContent === '按1米焊点生成分段草稿');
  assert.ok(solderBtn);
  solderBtn.click();
  assert.equal(candidates.length, 1);
  assert.equal(candidates[0].info.segmented, true);
  assert.equal(candidates[0].info.breakAtKey, 68);
  const parsed = JSON.parse(draftTextarea.value);
  assert.equal(calibratedCentres(parsed).length, 88);
});

test('多轨MIDI手别自动推断与真琴静音优先音源策略准确生效', () => {
  // 1. 多轨 MIDI 当 hand="unknown" 时按各轨道音高中位数自动分左右手
  const multiTrack = projectNotesForPlayMode([
    {note_id: 't1-a', pitch: 58, start: 0, end: 0.5, hand: 'unknown', track_id: 1, channel: 0},
    {note_id: 't1-b', pitch: 72, start: 0.5, end: 1.0, hand: 'unknown', track_id: 1, channel: 0},
    {note_id: 't1-c', pitch: 76, start: 1.0, end: 1.5, hand: 'unknown', track_id: 1, channel: 0},
    {note_id: 't2-a', pitch: 48, start: 0, end: 0.5, hand: 'unknown', track_id: 2, channel: 1},
    {note_id: 't2-b', pitch: 52, start: 0.5, end: 1.0, hand: 'unknown', track_id: 2, channel: 1},
    {note_id: 't2-c', pitch: 62, start: 1.0, end: 1.5, hand: 'unknown', track_id: 2, channel: 1},
  ], {playMode: PLAY_MODES.SINGLE, splitNote: 60});
  const t1Cross = multiTrack.find(n => n.note_id === 't1-a');
  const t2Cross = multiTrack.find(n => n.note_id === 't2-c');
  assert.equal(t1Cross.hand, 'right', '高音轨即使偶然跨过C4到58也保持右手');
  assert.equal(barPalette(t1Cross).badge, 'R');
  assert.equal(t2Cross.hand, 'left', '低音轨即使偶然跨过C4到62也保持左手');
  assert.equal(barPalette(t2Cross).badge, 'L');

  // 2. 音源策略默认 REAL_PIANO_MUTE（真琴发声优先，网页静音不抢声）
  const synth = createPianoSynthesizer();
  assert.equal(synth.getMode(), AUDIO_MODES.REAL_PIANO_MUTE);
  assert.equal(synth.shouldPlay('preview'), false);
  assert.equal(synth.shouldPlay('key'), false);

  synth.setMode(AUDIO_MODES.PREVIEW_ONLY);
  assert.equal(synth.shouldPlay('preview'), true);
  assert.equal(synth.shouldPlay('key'), false);

  synth.setMode(AUDIO_MODES.ALWAYS_ON);
  assert.equal(synth.shouldPlay('preview'), true);
  assert.equal(synth.shouldPlay('key'), true);
  synth.close();
});

test('music-stage 悬浮毛玻璃 HUD (.synth-hud-overlay)、结算弹窗 (.stage-summary-modal) 与默认静音策略完整就位', async () => {
  const {readFileSync} = await import('node:fs');
  const stageCode = readFileSync(new URL('../music-stage.mjs', import.meta.url), 'utf8');
  assert.match(stageCode, /createPianoSynthesizer\(\{initialMode:\s*AUDIO_MODES\.REAL_PIANO_MUTE\}\)/);
  assert.match(stageCode, /<option value="real_piano_mute" selected>/);
  assert.match(stageCode, /class="synth-hud-overlay"/);
  assert.match(stageCode, /class="stage-summary-modal" hidden/);
  assert.match(stageCode, /playMode === PLAY_MODES\.SINGLE/);
  assert.match(stageCode, /playMode === PLAY_MODES\.DUET_PK \? '⚔️ 双人同曲PK' : '🤝 四手联弹'/);
  assert.match(stageCode, /PERFORMANCE SUMMARY/);
  assert.match(stageCode, /class="hand-select"/);
  assert.match(stageCode, /hw-follow-btn/);
  assert.match(stageCode, /mode:\s*'locate'/);
  assert.match(stageCode, /color:\s*\[12,\s*12,\s*12\]/);
  assert.match(stageCode, /boot_id:\s*liveDevice\.boot_id/);
  assert.match(stageCode, /if\s*\(!liveDevice\.device_confirmed\)/);
  assert.match(stageCode, /enableStageHardwareFollow\(\)/);
});

test('分左右手单练过滤、内置多轨示范曲生成与曲谱缩略图渲染正常工作', () => {
  const projected = projectNotesForPlayMode([
    {id: 'l1', pitch: 48, start: 0.0, end: 0.5, hand: 'left'},
    {id: 'r1', pitch: 72, start: 0.5, end: 1.0, hand: 'right'},
  ], {playMode: PLAY_MODES.SINGLE});

  // 仅练右手时，0.0s 的左手音符不会阻塞跟弹等待，只包含 0.5s 的右手和弦步
  const rightOnlyScorer = createPracticeScorer(projected, {
    playMode: PLAY_MODES.SINGLE,
    handFilter: HAND_FILTERS.RIGHT,
  });
  assert.equal(rightOnlyScorer.steps.length, 1);
  assert.deepEqual(rightOnlyScorer.steps[0].pitches, [72]);

  // 内置 3 首多轨 SMF Type-1 示范名曲文件头为合法 MThd
  const demos = buildStarterDemoMidis();
  assert.equal(demos.length, 3);
  for (const demo of demos) {
    assert.ok(demo.bytes instanceof Uint8Array);
    assert.equal(String.fromCharCode(...demo.bytes.slice(0, 4)), 'MThd');
    assert.ok(demo.bytes.length > 64);
  }

  // 曲库详情页缩略图渲染器返回准确统计信息
  const fakeCanvas = {
    width: 640,
    height: 110,
    getContext: () => ({
      fillStyle: '',
      fillRect() {},
      beginPath() {},
      roundRect() {},
      fill() {},
    }),
  };
  const info = renderScoreMinimap(fakeCanvas, {
    timeline: {ppq: 480, duration_us: 4_000_000, tempo_map: [{microseconds_per_quarter: 500_000}]},
    notes: [
      {note_id: 'n1', start_tick: 0, duration_tick: 480, pitch: 48, track_id: 2, channel: 1},
      {note_id: 'n2', start_tick: 480, duration_tick: 480, pitch: 72, track_id: 1, channel: 0},
    ],
  });
  assert.equal(info.noteCount, 2);
  assert.equal(info.leftCount, 1);
  assert.equal(info.rightCount, 1);
  assert.equal(info.rangeText, 'C3–C5');
});

test('硬件 follow 同步支持 A–B 选段偏移、琶音容差对齐，且舞台守卫防止 locate 覆盖 follow', async () => {
  const {readFileSync} = await import('node:fs');
  const projected = projectNotesForPlayMode([
    {id: 'n0', pitch: 60, start: 0.0, end: 0.5, hand: 'right'},
    {id: 'n1', pitch: 64, start: 1.0, end: 1.5, hand: 'right'},
    {id: 'n2', pitch: 67, start: 1.015, end: 1.5, hand: 'right'}, // 15ms 琶音和弦（前端合并为1步，硬件拆为2组）
    {id: 'n3', pitch: 72, start: 2.0, end: 2.5, hand: 'right'},
  ], {playMode: PLAY_MODES.SINGLE});

  const scorer = createPracticeScorer(projected, {playMode: PLAY_MODES.SINGLE});
  assert.equal(scorer.steps.length, 3, '前端容差将 1.0s 与 1.015s 聚为同一和弦步');

  // A–B 选段从 1.0s 到 3.0s：seekTo(1.0) 后 stepIndex 从 1 起算，硬件 follow 共 3 组（64 -> 67 -> 72），notes 为真实协议整数计数
  scorer.seekTo(1.0);
  const s0 = scorer.syncHardwareFollow({index: 0, total: 3, notes: 1}, 1.0, {rangeA: 1.0, rangeB: 3.0});
  assert.equal(s0.stepIndex, 1);
  assert.deepEqual(s0.targetNotes, [64]);
  assert.equal(s0.pauseTime, 1.0);

  const s1 = scorer.syncHardwareFollow({index: 1, total: 3, notes: 1}, 1.0, {rangeA: 1.0, rangeB: 3.0});
  assert.equal(s1.stepIndex, 1);
  assert.deepEqual(s1.targetNotes, [67]);
  assert.equal(s1.pauseTime, 1.0);

  const s2 = scorer.syncHardwareFollow({index: 2, total: 3, notes: 1}, 1.0, {rangeA: 1.0, rangeB: 3.0});
  assert.equal(s2.stepIndex, 2);
  assert.deepEqual(s2.targetNotes, [72]);
  assert.equal(s2.pauseTime, 2.0);

  const done = scorer.syncHardwareFollow({index: 3, total: 3, notes: 0}, 2.0, {rangeA: 1.0, rangeB: 3.0});
  assert.equal(done.finished, true);
  assert.equal(done.stepIndex, 3);

  // 20 组和弦末尾含 15ms 琶音（PTG1 0us 拆为 21 组，瀑布流 45ms 聚为 20 步）：验证全程 0 滞后精确映射，不发生整除偏移
  const twentyChordNotes = [];
  for (let i = 0; i < 20; i++) {
    const t = i * 0.5;
    twentyChordNotes.push({id: `c-${i}`, pitch: 48 + (i % 24), start: t, end: t + 0.3, hand: 'right'});
    if (i === 19) {
      twentyChordNotes.push({id: 'c-19-roll', pitch: 76, start: t + 0.015, end: t + 0.3, hand: 'right'});
    }
  }
  const rollScorer = createPracticeScorer(projectNotesForPlayMode(twentyChordNotes, {playMode: PLAY_MODES.SINGLE}), {playMode: PLAY_MODES.SINGLE});
  assert.equal(rollScorer.steps.length, 20);
  for (let g = 0; g < 19; g++) {
    const synced = rollScorer.syncHardwareFollow({index: g, total: 21, notes: 1}, g * 0.5, {rangeA: 0, rangeB: 12});
    assert.equal(synced.stepIndex, g, `group ${g}/21 must map 1:1 to step ${g}, never lag by 1`);
  }
  assert.equal(rollScorer.syncHardwareFollow({index: 19, total: 21, notes: 1}, 9.5, {rangeA: 0, rangeB: 12}).stepIndex, 19);
  assert.equal(rollScorer.syncHardwareFollow({index: 20, total: 21, notes: 1}, 9.515, {rangeA: 0, rangeB: 12}).stepIndex, 19);

  // 模拟中段拖拽进度条到 2.0s（stepIndex = 2 > firstRangeStepIndex = 1）：脱离硬件 follow 后可由 PC checkWaitStep + locate 继续推进
  scorer.seekTo(2.0);
  assert.equal(scorer.summary().stepIndex, 2);
  const midStepWait = scorer.checkWaitStep(2.0, new Set([72]));
  assert.equal(midStepWait.stepCompleted, true);
  assert.equal(scorer.summary().stepIndex, 3);

  const stageCode = readFileSync(new URL('../music-stage.mjs', import.meta.url), 'utf8');
  assert.doesNotMatch(stageCode, /hwFollowPendingUntil|isHardwareFollowPendingOrActive|recentLiveLatch/);
  assert.match(stageCode, /function firstRangeStepIndex\(\)/);
  assert.match(stageCode, /shouldUseHardwareFollow/);
  assert.match(stageCode, /hwFollowDetached = !atRangeStart && !supportsSeek/);
  assert.match(stageCode, /\(supportsSeek \|\| scorer\.summary\(\)\.stepIndex <= firstRangeStepIndex\(\)\) && hwFollowAttempts < 8/);
  assert.match(stageCode, /follow_start_us/);
  assert.match(stageCode, /supports_follow_seek/);
  assert.match(stageCode, /remoteHeld/);
  assert.match(stageCode, /liveDevice\.snapshot\?\.input_connected === false/);
  assert.match(stageCode, /unconfirmedStartFailed/);
  assert.match(stageCode, /liveDeviceEpoch/);
  assert.match(stageCode, /applyLocalSessionState/);

  const pageCode = readFileSync(new URL('../music-page.mjs', import.meta.url), 'utf8');
  assert.match(pageCode, /openUnifiedStage\(true\)/);
});



