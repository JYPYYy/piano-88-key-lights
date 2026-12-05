import test from 'node:test';
import assert from 'node:assert/strict';
import {createSession, nextKey, record, summarise, projectedAccuracy, recommendation,
        MIN_SAMPLES, MAX_SPREAD_KEYS, EYE_SIDES, EYE_TEXT, EYE_STEP_LED, MAX_EYE_STEPS,
        MIN_EYE_SAMPLES, LED_INDEX_DIRECTION, nominalDirection, calibrationDirection,
        ledIndexStep, eyeTally, stepDraft} from '../calibration.mjs';
import {calibratedCentres} from '../light-calibration.mjs';

// 造一批样本：灯点在 lit，人按在 lit+offset(lit)。
function play(offsetFor, count = 20, keys = null) {
  const session = createSession();
  for (let i = 0; i < count; i++) {
    const lit = keys ? keys[i % keys.length] : 21 + Math.floor((87 * i) / count);
    const shift = offsetFor(lit, i);
    record(session, lit, shift === null ? null : lit + shift);
  }
  return session;
}

test('a lit key is never asked for twice in a row', () => {
  const session = createSession();
  let previous = null;
  for (let i = 0; i < 50; i++) {
    const key = nextKey(session, () => (i * 0.137) % 1);
    assert.notEqual(key, previous, '连着点同一个键测不到别的位置');
    assert.ok(key >= 21 && key <= 108);
    previous = key;
  }
});

test('too few samples produces no estimate at all', () => {
  const session = play(() => 1, MIN_SAMPLES - 1);
  const summary = summarise(session);
  assert.equal(summary.verdict, 'insufficient');
  assert.equal(summary.offsetKeys, null);
});

test('pressing the lit key every time reads as already aligned', () => {
  const summary = summarise(play(() => 0, 30));
  assert.equal(summary.verdict, 'aligned');
  assert.equal(summary.offsetKeys, 0);
  assert.equal(summary.accuracy, 1);
});

test('a consistent one key shift is measured as exactly one key', () => {
  const summary = summarise(play(() => 1, 30));
  assert.equal(summary.verdict, 'offset');
  assert.equal(summary.offsetKeys, 1);
  assert.equal(summary.stretched, false);
});

test('an occasional wrong press does not drag the estimate', () => {
  // 每 10 次里有一次按得离谱；中位数必须顶住。
  const summary = summarise(play((lit, i) => (i % 10 === 0 ? 25 : 2), 40));
  assert.equal(summary.verdict, 'offset');
  assert.equal(summary.offsetKeys, 2, '一两个离谱值不能带跑整体');
});

test('inconsistent pressing is reported as unmeasurable rather than guessed', () => {
  const summary = summarise(play((lit, i) => [-4, -1, 2, 5][i % 4], 40));
  assert.equal(summary.verdict, 'inconsistent');
  assert.equal(summary.offsetKeys, null);
  assert.ok(summary.spread > MAX_SPREAD_KEYS);
  assert.match(summary.reason, /先重测/);
});

test('an offset that grows along the keyboard is flagged as stretch, not plain shift', () => {
  // 低音端偏 0，高音端偏 3：单一平移不够。
  const summary = summarise(play(lit => Math.round((lit - 21) * 3 / 87), 40));
  assert.equal(summary.verdict, 'offset');
  assert.equal(summary.stretched, true);
  assert.ok(Math.abs(summary.fit.driftAcrossKeyboard - 3) < 0.7);
  assert.match(summary.reason, /分段校准/);
});

test('skipped rounds count in the total but never in the estimate', () => {
  const session = play((lit, i) => (i % 3 === 0 ? null : 1), 30);
  const summary = summarise(session);
  assert.ok(summary.skipped > 0);
  assert.equal(summary.answered, summary.total - summary.skipped);
  assert.equal(summary.offsetKeys, 1);
});

test('projected accuracy reports what the candidate offset would actually achieve', () => {
  const session = play(() => 2, 30);
  assert.equal(projectedAccuracy(session, 2), 1);
  assert.equal(projectedAccuracy(session, 0), 0);
});

test('same-batch fit provides a candidate but never claims measured improvement', () => {
  const helps = recommendation(play(() => 2, 30));
  assert.equal(helps.apply, false);
  assert.equal(helps.candidate, true);
  assert.equal(helps.after, 1);
  assert.match(helps.reason, /不是校准后实测改善/);
});

test('a shift that would not improve accuracy is refused', () => {
  // 一半偏 +3、一半偏 -3：中位数是 0，但正确率本来就是 0，校准帮不上忙。
  const session = play((lit, i) => (i % 2 ? 3 : -3), 40);
  const result = recommendation(session);
  assert.equal(result.apply, false);
  assert.notEqual(result.verdict, 'offset');
});

test('an empty session never throws and never claims a result', () => {
  const summary = summarise(createSession());
  assert.equal(summary.verdict, 'insufficient');
  assert.equal(summary.accuracy, 0);
  assert.equal(projectedAccuracy(createSession(), 1), 0);
});

// 这条灯带中途接过一段：焊点之后的间距变了，于是偏移在某个键上"跳"一下。
// 单一中位数会把两段拉平，给出一个哪边都不对的数；原来的模型则判"离散度太大，
// 测不出来"。人真正要知道的是：断在哪儿、两边各偏多少。
test('接过一段的灯带被认出接点，而不是笼统说测不出来', () => {
  const session = play(lit => (lit < 72 ? 0 : 2), 40);
  const summary = summarise(session);
  assert.equal(summary.verdict, 'segmented');
  assert.equal(summary.offsetKeys, null, '分段就不该再给一个单一偏移');
  assert.ok(Math.abs(summary.breakAtKey - 72) <= 3, '接点位置：' + summary.breakAtKey);
  assert.equal(summary.beforeOffsetKeys, 0);
  assert.equal(summary.afterOffsetKeys, 2);
  assert.match(summary.reason, /断开/);
  assert.match(summary.reason, /单一偏移填不平/);
});

test('分段的结论不会被当成可以直接采纳的单一偏移', () => {
  const result = recommendation(play(lit => (lit < 72 ? 0 : 2), 40));
  assert.equal(result.verdict, 'segmented');
  assert.equal(result.apply, false);
});

test('一路缓慢变偏不算接点——那是间距整体不对，两回事', () => {
  const summary = summarise(play(lit => Math.round((lit - 21) * 3 / 87), 40));
  assert.equal(summary.verdict, 'offset');
  assert.equal(summary.stretched, true);
});

test('跳不到一个键就不分段，免得把按键噪声说成焊点', () => {
  const summary = summarise(play((lit, i) => (lit < 72 ? 0 : (i % 2 ? 1 : 0)), 40));
  assert.notEqual(summary.verdict, 'segmented');
});

test('三段各报一个偏移，好看出是平移、渐偏还是断开', () => {
  const summary = summarise(play(lit => (lit < 72 ? 0 : 2), 40));
  assert.equal(summary.bands.length, 3);
  assert.deepEqual(summary.bands.map(b => [b.low, b.high]), [[21, 50], [51, 79], [80, 108]]);
  assert.equal(summary.bands[0].offset, 0, '低音段在接点之前');
  assert.equal(summary.bands[2].offset, 2, '高音段在接点之后');
  assert.ok(summary.bands.every(b => b.count > 0));
});

test('整体平移时三段读数一致，不会看起来像断开', () => {
  const summary = summarise(play(() => 1, 40));
  assert.equal(summary.verdict, 'offset');
  assert.deepEqual(summary.bands.map(b => b.offset), [1, 1, 1]);
});

// 把接点换算成"第几颗灯"，人就能拿着灯带去核对焊点在不在那儿——
// 这是这条结论唯一能被物理事实证伪的地方，比只说"第几个键"有用得多。
test('接点同时用灯号报出来，锚点对得上页面写的那三个', async () => {
  const {ledIndexForKey} = await import('../calibration.mjs');
  assert.ok(Math.abs(ledIndexForKey(108) - 1.1923076923) < 1e-8);
  assert.ok(Math.abs(ledIndexForKey(60) - 95.9615384615) < 1e-8);
  assert.ok(Math.abs(ledIndexForKey(21) - 173.8076923077) < 1e-8);
  assert.equal(ledIndexForKey(60, {anchors:[174.5,96.5,0.5],width:4}), 96.5);
  assert.ok(Math.abs(ledIndexForKey(60, null, false) + ledIndexForKey(60) - 175) < 1e-8);
  assert.equal(ledIndexForKey(20), null);
  assert.equal(ledIndexForKey(109), null);
  assert.equal(ledIndexForKey(60.5), null);
});

test('分段结论里带上接点的灯号', () => {
  const summary = summarise(play(lit => (lit < 72 ? 0 : 2), 40));
  assert.equal(summary.verdict, 'segmented');
  assert.ok(summary.breakAtLed >= 0 && summary.breakAtLed <= 175);
  assert.match(summary.reason, /仅按未校准高音端优先几何/);
  assert.match(summary.reason, /颗灯附近/);
  // 用户说焊点大概在 0.5 m 处，144 灯/米 ≈ 第 72 颗灯。
  assert.ok(Math.abs(summary.breakAtLed - 72) <= 8, '灯号：' + summary.breakAtLed);
});

// 出场顺序不是随便挑的。要判断"有没有接点、接点在哪"，样本必须覆盖全键盘；
// 纯随机在十来轮里很容易整段漏掉，于是低音区一个点没有，接点也就找不出来。
test('头一轮先把整条键盘均匀铺一遍', async () => {
  const {createSession, nextKey, MIN_SAMPLES} = await import('../calibration.mjs');
  const session = createSession();
  const first = [];
  for (let i = 0; i < MIN_SAMPLES; i++) first.push(nextKey(session));
  assert.equal(new Set(first).size, MIN_SAMPLES, '不该在头一轮里重复');
  // 每一段都得有人。分段按"等数量"切（和实现一致）：边界在 floor(b*88/12)。
  const edges = Array.from({length: MIN_SAMPLES + 1}, (_, b) => Math.floor((b * 88) / MIN_SAMPLES));
  const bandOf = key => edges.findIndex((edge, b) => b < MIN_SAMPLES &&
    key - 21 >= edge && key - 21 < edges[b + 1]);
  const bands = new Set(first.map(bandOf));
  assert.ok(!bands.has(-1), '有键落在分段之外：' + first.join(','));
  assert.equal(bands.size, MIN_SAMPLES, '有段没被测到：' + first.slice().sort((a, b) => a - b).join(','));
});

test('铺开之后仍然不会连着点同一个键', async () => {
  const {createSession, nextKey} = await import('../calibration.mjs');
  const session = createSession();
  let previous = null;
  for (let i = 0; i < 120; i++) {
    const key = nextKey(session);
    assert.notEqual(key, previous);
    previous = key;
    record(session, key, key);
  }
});

// 接点一旦看得出来，就该往它附近补样本——那里每多一个点，位置就准一分。
//
// 这一条第一版用的是默认 Math.random，而且断言"散布不超过 NEAR*2+2"。
// 两个毛病：**不确定**（跑 5000 次约 6% 会挂），**断言比事实强**——
// 接点的估计会随样本在 72/73/75 之间微调，±5 的窗口跟着动，并集自然可能宽到 13。
// 改成固定种子，并且只断言真正成立的那件事：样本始终贴着接点，没有跑回整条键盘。
test('看出接点之后，样本往接点附近集中', async () => {
  const {createSession, nextKey, NEAR_BREAK_KEYS} = await import('../calibration.mjs');
  let seed = 20260914;
  const random = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  const session = createSession();
  // 先喂一批能看出接点的样本：72 之前对齐，之后偏 2 键。
  for (let i = 0; i < 24; i++) {
    const lit = 21 + Math.floor((87 * i) / 24);
    record(session, lit, lit + (lit < 72 ? 0 : 2));
  }
  session.plan = [];                       // 铺开阶段已经过去
  const next = [];
  for (let i = 0; i < 12; i++) {
    const key = nextKey(session, random);
    next.push(key);
    record(session, key, key + (key < 72 ? 0 : 2));
  }
  // 真正成立的是这两条：每一个都贴着真接点，整体远比键盘窄。
  assert.ok(next.every(key => Math.abs(key - 72) <= NEAR_BREAK_KEYS * 2),
            '离真正的接点太远：' + next.join(','));
  const spread = Math.max(...next) - Math.min(...next);
  assert.ok(spread <= NEAR_BREAK_KEYS * 4, '散得太开：' + next.join(','));
});

test('看不出接点时照旧随机，不会缩在一小段里', async () => {
  const {createSession, nextKey} = await import('../calibration.mjs');
  const session = createSession();
  for (let i = 0; i < 24; i++) {
    const lit = 21 + Math.floor((87 * i) / 24);
    record(session, lit, lit + 1);         // 整条平移，没有接点
  }
  session.plan = [];
  const next = [];
  for (let i = 0; i < 20; i++) { const key = nextKey(session); next.push(key); record(session, key, key + 1); }
  assert.ok(Math.max(...next) - Math.min(...next) > 40, '散布：' + next.join(','));
});

// 改完要量。同一条"接过一段"的灯带，同样的轮数，比较随机顺序和"先铺开再聚焦"：
// 能不能找出接点、找得准不准。种子固定，结论可重复。
test('先铺开再聚焦，比随机顺序更快找准接点', async () => {
  const m = await import('../calibration.mjs');
  const truth = lit => (lit < 72 ? 0 : 2);
  function run(rounds, useSweep, seed) {
    let x = seed;
    const rnd = () => (x = (x * 1103515245 + 12345) % 2147483648) / 2147483648;
    const session = m.createSession();
    if (!useSweep) session.plan = [];        // 跳过铺开，退回纯随机
    for (let i = 0; i < rounds; i++) {
      const key = m.nextKey(session, rnd);
      m.record(session, key, key + truth(key));
    }
    const result = m.summarise(session);
    return result.verdict === 'segmented' ? Math.abs(result.breakAtKey - 72) : null;
  }
  function score(rounds, useSweep) {
    let found = 0, error = 0;
    for (let seed = 1; seed <= 60; seed++) {
      const miss = run(rounds, useSweep, seed * 7919);
      if (miss !== null) { found++; error += miss; }
    }
    return {found, error: found ? error / found : Infinity};
  }
  const random = score(16, false);
  const sweep = score(16, true);
  assert.equal(sweep.found, 60, '铺开之后每一次都该找得出接点');
  assert.ok(sweep.found > random.found, `找到率：铺开 ${sweep.found} vs 随机 ${random.found}`);
  assert.ok(sweep.error < random.error, `平均偏差：铺开 ${sweep.error} vs 随机 ${random.error}`);
  assert.ok(sweep.error <= 2, '十六轮之后应当能框到两个键以内，实际 ' + sweep.error.toFixed(1));
});

// ---- 人眼反馈：偏左 / 居中 / 偏右 / 看不清 ----
//
// 键级按对不等于灯心准。方向以"人面对琴键"为准，而 LED 索引朝哪边数由灯带进线端
// 决定，所以下面这几条用几何复算，不靠写死的符号。

test('偏左/偏右的纠正方向与灯带进线端一致（两种装法都验）', () => {
  for (const anchors of [[174.5, 96.5, 0.5], [0.5, 78.5, 174.5]]) {
    const config = {anchors, width: 3, offsets: {}};
    const direction = calibrationDirection(anchors);
    const before = calibratedCentres(config)[60 - 21];
    for (const side of ['left', 'right']) {
      const delta = ledIndexStep(side, direction);
      const after = calibratedCentres(stepDraft(config, 60, side))[60 - 21];
      assert.ok(Math.abs((after - before) - delta) < 1e-9,
        `${side}: 加在 offset 上的就是索引位移`);
      // 索引变大 = 往低音端 = 用户左边（仅当索引随音高递减时成立）。
      const movedToUserLeft = (after > before) === (direction === LED_INDEX_DIRECTION.highFirst);
      assert.equal(movedToUserLeft, side === 'right',
        `${side} 的纠正应该往反方向挪：灯心偏哪边，就往另一边修`);
    }
  }
});

test('装机的标称方向就是高音端进线，与固件 high_first 同口径', () => {
  assert.equal(LED_INDEX_DIRECTION.highFirst, -1);
  assert.equal(nominalDirection(true), -1);
  assert.equal(nominalDirection(false), 1);
  // 未校准几何：A0 在索引大的一端、C8 在 0 附近。
  const centres = calibratedCentres({anchors: [174.5, 96.5, 0.5], width: 3, offsets: {}});
  assert.ok(centres[0] > centres[87], '索引随音高递减');
  // 方向只能取 ±1：两端一样高（或没高低之分）时定不出方向，必须报错而不是猜一个。
  assert.throws(() => calibrationDirection([96, 96, 96]), /anchors_must_be_monotonic/);
  assert.equal(calibrationDirection([0.5, 78.5, 174.5]), 1);
  assert.throws(() => calibrationDirection([1, 2]), /invalid_calibration/);
  assert.throws(() => calibrationDirection([1, 2, NaN]), /invalid_calibration/);
  assert.equal(ledIndexStep('centre'), 0);
  assert.equal(ledIndexStep('unclear'), 0);
  assert.throws(() => ledIndexStep('sideways'), /invalid_eye_side/);
  assert.throws(() => ledIndexStep('left', 0), /invalid_direction/);
  assert.throws(() => ledIndexStep('left', -1, 0), /invalid_step/);
});

test('小步草稿：不改原对象、支持两种 offsets 形状、居中不挪', () => {
  const config = {anchors: [174.5, 96.5, 0.5], width: 3, offsets: {60: 0.1}};
  const stepped = stepDraft(config, 60, 'left');
  assert.deepEqual(config.offsets, {60: 0.1}, '原草稿不能被改');
  assert.ok(Math.abs(stepped.offsets[60] - (0.1 - EYE_STEP_LED)) < 1e-9);
  const array = stepDraft({...config, offsets: Array(88).fill(0)}, 60, 'right');
  assert.equal(array.offsets.length, 88);
  assert.ok(Math.abs(array.offsets[39] - EYE_STEP_LED) < 1e-9, '第 60 键就是索引 39');
  assert.equal(array.offsets[0], 0, '别的键不许动');
  assert.throws(() => stepDraft(config, 60, 'centre'), /no_step_for_side/);
  assert.throws(() => stepDraft(config, 60, 'unclear'), /no_step_for_side/);
  assert.throws(() => stepDraft(config, 3, 'left'), /invalid_note_offset/);
  assert.throws(() => stepDraft({...config, offsets: [0, 0]}, 60, 'left'), /invalid_offsets/);
  assert.throws(() => stepDraft({...config, offsets: null}, 60, 'left'), /invalid_offsets/);
  assert.ok(MAX_EYE_STEPS >= 3 && MAX_EYE_STEPS <= 8, '小步上限要有界，不许无限凑');
});

test('人眼计数：没答和看不清都不算居中', () => {
  const samples = [{eye: 'left'}, {eye: 'centre'}, {eye: 'centre'}, {eye: 'unclear'}, {}, {eye: null}];
  const tally = eyeTally(samples);
  assert.deepEqual({...tally},
    {left: 1, centre: 2, right: 0, unclear: 1, missing: 2, answered: 3, visual: 'left'});
  assert.equal(eyeTally([{eye: 'unclear'}, {eye: 'unclear'}, {eye: 'unclear'}]).visual, 'unknown',
    '都看不清就报未知，绝不报居中');
  assert.equal(eyeTally([{eye: 'centre'}, {eye: 'centre'}]).visual, 'unknown',
    `有效回答不足 ${MIN_EYE_SAMPLES} 个时不给人眼结论`);
  assert.equal(eyeTally([{eye: 'centre'}, {eye: 'centre'}, {eye: 'centre'}]).visual, 'centred');
  assert.equal(eyeTally([{eye: 'left'}, {eye: 'right'}, {eye: 'centre'}]).visual, 'mixed');
  assert.equal(eyeTally([]).visual, 'unknown');
});

test('人眼判读不参与键级估计：两条线各自算各自的', () => {
  const session = createSession();
  for (let i = 0; i < 20; i++) record(session, 60, 61, 'left');
  const withEye = summarise(session);
  const plain = createSession();
  for (let i = 0; i < 20; i++) record(plain, 60, 61);
  const withoutEye = summarise(plain);
  assert.equal(withEye.verdict, withoutEye.verdict);
  assert.equal(withEye.offsetKeys, withoutEye.offsetKeys);
  assert.deepEqual(withEye.eye.missing, 0);
  assert.deepEqual(withoutEye.eye.missing, 20);
});

test('键级全对但人眼判偏：结论是"灯心偏"，幅度未知、不许换算', () => {
  const session = createSession();
  for (let i = 0; i < 20; i++) record(session, 60 + i, 60 + i, i % 2 ? 'left' : 'centre');
  const result = recommendation(session);
  assert.equal(result.verdict, 'eye_offset');
  assert.equal(result.offsetKeys, null, '没有幅度就不给键数');
  assert.equal(result.apply, false);
  assert.equal(result.candidate, false);
  assert.equal(result.evidence, 'eye_direction_only');
  assert.match(result.reason, /偏左 10/);
  assert.match(result.reason, /没量到幅度/);
  assert.match(result.reason, /小步临时预览/);
  assert.equal(EYE_TEXT.left, '偏左');
});

test('键级全对且人眼确认居中：才说"人眼也确认灯心居中"', () => {
  const session = createSession();
  for (let i = 0; i < 20; i++) record(session, 60 + i, 60 + i, 'centre');
  const summary = summarise(session);
  assert.equal(summary.verdict, 'aligned');
  assert.equal(summary.eye.centre, 20);
  assert.equal(summary.eyeDirection, 'centre');
  assert.match(summary.reason, /人眼在 20 个样本上确认灯心居中/);
});

test('键级全对但看不清/没答：不许把"已经对齐"说成人眼确认', () => {
  for (const eye of ['unclear', null]) {
    const session = createSession();
    for (let i = 0; i < 20; i++) record(session, 60 + i, 60 + i, eye);
    const summary = summarise(session);
    assert.equal(summary.verdict, 'aligned');
    assert.equal(summary.eyeDirection, null);
    assert.match(summary.reason, /人眼未确认居中/);
    assert.match(summary.reason, /看不清不算居中/);
    if (eye === 'unclear') assert.equal(summary.eye.unclear, 20);
    else assert.equal(summary.eye.missing, 20);
  }
});

test('人眼回答里的非法值只当"没答"，不会被当成结论', () => {
  const session = createSession();
  for (let i = 0; i < 20; i++) record(session, 60, 61, '偏左');
  const summary = summarise(session);
  assert.equal(summary.eye.missing, 20);
  assert.equal(summary.eye.left, 0);
  assert.equal(summary.verdict, 'offset');
});


test('四项坐姿视差校准模型：5点折线 + LED#144方向感知1m焊点阶跃 + 黑白键4.5cm纵深 + 联动向导状态机', async () => {
  const {buildFourTermCalibration, createLookJogWizard, jogWizard, lockWizardCheckpoint,
         defaultSolderSplitMidi, LOOK_JOG_CHECKPOINTS, WHITE_KEY_COLOR_LEGEND} = await import('../calibration.mjs');
  assert.equal(WHITE_KEY_COLOR_LEGEND.length, 6);
  assert.equal(LOOK_JOG_CHECKPOINTS.length, 8);

  // 默认 1.0m (LED#144) 焊点随进线方向自动落在低音区 (highFirst=true -> MIDI 36) 或高音区 (highFirst=false -> MIDI 94)
  assert.equal(defaultSolderSplitMidi(true), 36);
  assert.equal(defaultSolderSplitMidi(false), 94);
  const defaultHigh = buildFourTermCalibration({
    checkpointShifts: {21: 0.5, 35: 0.25, 36: -0.75, 60: 0, 84: -1.5, 90: -2.0, 108: -2.0},
    highFirst: true,
  });
  assert.equal(defaultHigh.fourTermMeta.solderSplitMidi, 36);
  assert.equal(defaultHigh.fourTermMeta.solderJumpLeds, -1);

  const defaultLow = buildFourTermCalibration({
    checkpointShifts: {21: -0.5, 36: -0.25, 60: 0, 84: 0.5, 90: 0.8, 93: 0.5, 94: 1.25, 108: 1.5},
    highFirst: false,
  });
  assert.equal(defaultLow.fourTermMeta.solderSplitMidi, 94);
  assert.equal(defaultLow.fourTermMeta.solderJumpLeds, 0.75);

  // 显式指定 solderSplitMidi 覆盖值（如自定义中段焊点 66）依然完整生效
  const fourTerm = buildFourTermCalibration({
    checkpointShifts: {21: 0.5, 36: 0.25, 60: 0, 65: 0, 66: -1.0, 84: -1.5, 90: -2.0, 108: -2.0},
    solderSplitMidi: 66,
    highFirst: true,
  });
  assert.equal(fourTerm.anchors.length, 3);
  assert.equal(fourTerm.fourTermMeta.solderSplitMidi, 66);
  assert.equal(fourTerm.fourTermMeta.solderJumpLeds, -1);
  assert.ok(Number.isFinite(fourTerm.fourTermMeta.blackDepthBeta));
  const centres = calibratedCentres({anchors: fourTerm.anchors, width: fourTerm.width, offsets: fourTerm.offsets});
  assert.equal(centres.length, 88);

  const wiz = createLookJogWizard({highFirst: true});
  assert.equal(wiz.stepIndex, 0);
  assert.equal(wiz.solderSplitMidi, 36);
  jogWizard(wiz, 'right', 0.5);
  assert.equal(wiz.shifts[60], -0.5);
  const step1 = lockWizardCheckpoint(wiz);
  assert.equal(step1.done, false);
  assert.equal(step1.checkpoint.midi, 35);
});

test('逐键独立残差微调保留四项全局模型、灯宽/方向切换及严格单调不越界', async () => {
  const {
    createLookJogWizard, jogWizard, selectWizardKey, jogWizardKeyResidual,
    resetWizardKeyResidual, setWizardGeometry,
  } = await import('../calibration.mjs');

  const customAnchors = [173.5, 96.2, 1.4];
  const wiz = createLookJogWizard({highFirst: true, width: 3, baseConfig: {anchors: customAnchors, width: 3, offsets: Array(88).fill(0)}});
  jogWizard(wiz, 'left', 0.5); // 先做一点全局微调
  const baseC4 = wiz.draft.offsets[60] ?? 0;
  const baseBeta = wiz.draft.fourTermMeta.blackDepthBeta;
  const baseJump = wiz.draft.fourTermMeta.solderJumpLeds;

  // 对 C#4 (MIDI 61) 单独向右微调 0.25 颗灯（highFirst=-1 下右移即减小 LED 索引）
  selectWizardKey(wiz, 61);
  assert.equal(wiz.selectedKey, 61);
  jogWizardKeyResidual(wiz, 61, 'right', 0.25);
  assert.equal(wiz.residuals[61], -0.25);
  assert.ok(Math.abs((wiz.draft.offsets[60] ?? 0) - baseC4) < 0.05, '微调 C#4 不应大幅拉歪 C4 四项基准拟合');
  assert.equal(wiz.draft.fourTermMeta.blackDepthBeta, baseBeta);
  assert.equal(wiz.draft.fourTermMeta.solderJumpLeds, baseJump);

  // 再调另一个基准点 F4，单键残差不能丢失，仍叠加在四项拟合上
  jogWizard(wiz, 'left', 0.25);
  assert.equal(wiz.residuals[61], -0.25);

  // 切换为 4 灯宽，保留自定义基准 anchors 与单键残差且仍严格单调
  setWizardGeometry(wiz, {width: 4});
  assert.equal(wiz.draft.width, 4);
  assert.deepEqual(wiz.baseConfig.anchors, customAnchors, '仅改灯宽不应丢弃设备原基准 anchors');
  assert.equal(wiz.residuals[61], -0.25);

  // 极限冲突微调测试：邻键反向打满 ±8 clamp 仍能被 stabiliseCentres 拉回严格单调不越界
  for (let k = 0; k < 40; k++) {
    jogWizardKeyResidual(wiz, 60, 'left', 0.5);
    jogWizardKeyResidual(wiz, 61, 'right', 0.5);
  }
  assert.equal(wiz.residuals[60], 8);
  assert.equal(wiz.residuals[61], -8);
  const centres = calibratedCentres({anchors: wiz.draft.anchors, width: wiz.draft.width, offsets: wiz.draft.offsets});
  for (let i = 0; i < centres.length; i++) {
    assert.ok(centres[i] >= 0 && centres[i] <= 175);
    if (i > 0) assert.ok(centres[i] < centres[i - 1], '极限冲突微调后依然严格保持高音到低音单调递减');
  }

  // 非法输入抛出明确错误且不污染已有 residuals
  assert.throws(() => jogWizardKeyResidual(wiz, 10, 'left', 0.25), /invalid_note_offset/);
  assert.throws(() => jogWizardKeyResidual(wiz, 60, 'left', -1), /invalid_step/);

  // 反向进线（lowFirst -> direction = +1）：翻转 highFirst 时自动对已有 shifts / residuals 取反以保持物理左右方向一致
  const c4ShiftBeforeFlip = wiz.shifts[60];
  setWizardGeometry(wiz, {highFirst: false, width: 3});
  assert.equal(wiz.solderSplitMidi, 94, '切换到低音进线后默认 1m 焊点自动移至高音区 LED#144 (MIDI 94)');
  assert.equal(wiz.shifts[60], -c4ShiftBeforeFlip, '翻转进线方向时已有 shifts 必须取反');
  assert.equal(wiz.residuals[60], -8, '翻转进线方向时已有单键 residuals 必须取反');
  assert.equal(wiz.residuals[61], 8);
  resetWizardKeyResidual(wiz, null);
  assert.deepEqual(wiz.residuals, {});
  jogWizardKeyResidual(wiz, 62, 'right', 0.5);
  assert.equal(wiz.residuals[62], 0.5);
  assert.equal(wiz.draft.anchors[0] < wiz.draft.anchors[2], true);

  resetWizardKeyResidual(wiz, null);
  assert.deepEqual(wiz.residuals, {});
});
