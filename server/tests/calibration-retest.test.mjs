import test from 'node:test';
import assert from 'node:assert/strict';
import {createRetest, record, requiredPoints, coverage, matrix, verdict, nextPoint,
        resultFromEye, isBlackKey, REGISTERS, noteDescribe} from '../calibration-retest.mjs';
import {bands} from '../calibration.mjs';

// 把必测点全部按给定结果答完。
function answerRequired(retest, result) {
  for (const note of requiredPoints(retest)) record(retest, note, typeof result === 'function' ? result(note) : result);
  return retest;
}

test('音区边界与第 05 步的三段口径完全一致', () => {
  // calibration.mjs 的 bands() 用的就是这三段；两边漂了就等于分层报数换了口径。
  const edges = bands([]).map(band => [band.low, band.high]);
  assert.deepEqual(REGISTERS.map(register => [register.from, register.to]), edges);
});

test('必测点有界，且每个音区黑白键都覆盖到', () => {
  const points = requiredPoints(createRetest());
  assert.ok(points.length >= 6 && points.length <= 11, `必测点 ${points.length} 个，应当是有界的 6~11`);
  assert.ok(points.includes(21) && points.includes(108), '整条琴两端要各有一个点');
  for (const register of REGISTERS) {
    for (const colour of ['white', 'black']) {
      assert.ok(points.some(note => note >= register.from && note <= register.to &&
        (isBlackKey(note) ? 'black' : 'white') === colour),
        `${register.label} 缺 ${colour} 必测点`);
    }
  }
});

test('一个点没测就是"还没开始"，不冒充通过', () => {
  const outcome = verdict(createRetest());
  assert.equal(outcome.kind, 'not-started');
  assert.equal(outcome.acceptance, 'none');
});

test('必测点没测完时如实点名缺哪个区哪个颜色，且不给通过', () => {
  const retest = createRetest();
  const points = requiredPoints(retest);
  for (const note of points.slice(1)) record(retest, note, 'pass');
  const outcome = verdict(retest);
  assert.equal(outcome.kind, 'required-incomplete');
  assert.equal(outcome.acceptance, 'none');
  assert.match(outcome.detail, /还差 1 个必测点/);
  assert.match(outcome.detail, /第 \d+ 键/);
  assert.equal(outcome.next, points[0]);
});

test('低音区一个点都没测时，总体再好也不算通过', () => {
  const retest = createRetest();
  const points = requiredPoints(retest).filter(note => note > 50);
  for (const note of points) record(retest, note, 'pass');
  // 顺手把中/高音区多测几个并全通过，凑出一个好看的总体比例。
  for (let note = 51; note <= 108; note++) record(retest, note, 'pass');
  const outcome = verdict(retest);
  assert.notEqual(outcome.kind, 'sampling-pass');
  assert.equal(outcome.acceptance, 'none');
  assert.match(outcome.detail, /还差 \d+ 个必测点/);
  const low = outcome.cells.find(row => row.register === 'low');
  assert.equal(low.white.tested + low.black.tested, 0, '低音区确实一个点没测');
  assert.ok(outcome.overall.ratio > 0.5, '总体看着还行，但不许拿它盖过没测的区');
  assert.match(outcome.overall.note, /只作参考/);
});

test('黑键全错但总分很高，也必须判抽测不通过', () => {
  const retest = createRetest();
  answerRequired(retest, note => (isBlackKey(note) ? 'fail' : 'pass'));
  // 再把能凑分的白键都答通过，把总体比例抬上去。
  for (let note = 21; note <= 108; note++) if (!isBlackKey(note)) record(retest, note, 'pass');
  const outcome = verdict(retest);
  assert.equal(outcome.kind, 'sampling-fail');
  assert.equal(outcome.acceptance, 'sampled');
  assert.ok(outcome.overall.ratio > 0.6, '总体比例高');
  assert.match(outcome.detail, /黑键/);
  assert.ok(outcome.suspect.length >= 1);
});

test('看不清不算通过，必测点里的看不清就是没测完', () => {
  const retest = createRetest();
  const points = requiredPoints(retest);
  for (const note of points) record(retest, note, note === points[0] ? 'unclear' : 'pass');
  const outcome = verdict(retest);
  assert.equal(outcome.kind, 'required-incomplete');
  assert.ok(outcome.requiredMissing.includes(points[0]));
  assert.equal(resultFromEye('unclear'), 'unclear');
  assert.equal(resultFromEye('centre'), 'pass');
  assert.equal(resultFromEye('left'), 'fail');
  assert.equal(resultFromEye('right'), 'fail');
  assert.equal(resultFromEye(undefined), 'unclear');
});

test('抽测通过必须写明"不是逐键验收"和未测数量', () => {
  const retest = answerRequired(createRetest(), 'pass');
  const outcome = verdict(retest);
  assert.equal(outcome.kind, 'sampling-pass');
  assert.equal(outcome.acceptance, 'sampled');
  assert.match(outcome.title, /不是逐键验收/);
  assert.match(outcome.detail, /已测 [\d]+ \/ 88 键/);
  assert.match(outcome.detail, /不能当成 88 键全通过/);
  assert.ok(coverage(retest).untested.length > 0);
});

test('88 键逐个通过才叫逐键验收通过', () => {
  const retest = createRetest();
  for (let note = 21; note <= 108; note++) record(retest, note, 'pass');
  const outcome = verdict(retest);
  assert.equal(outcome.kind, 'per-key-accepted');
  assert.equal(outcome.acceptance, 'per-key');
  assert.match(outcome.detail, /88 键逐个看过/);
});

test('88 键里有一个看不清就不是逐键验收', () => {
  const retest = createRetest();
  for (let note = 21; note <= 108; note++) record(retest, note, note === 64 ? 'unclear' : 'pass');
  const outcome = verdict(retest);
  assert.notEqual(outcome.acceptance, 'per-key');
  assert.equal(coverage(retest).untested.length, 0, '未确认不算未测，但仍不算通过');
  assert.equal(coverage(retest).unclear, 1);
});

test('接点两侧会加进必测点', () => {
  const plain = requiredPoints(createRetest());
  const withBreak = requiredPoints(createRetest({breakAtKey: 60}));
  for (const note of [59, 60, 61]) assert.ok(withBreak.includes(note));
  assert.ok(withBreak.length > plain.length);
  assert.throws(() => createRetest({breakAtKey: 200}), /invalid_break_key/);
});

test('异常样本容错：越界键忽略，没见过的结果记未确认，绝不记通过', () => {
  const retest = createRetest();
  record(retest, 3, 'pass');            // 越界：忽略
  record(retest, 60, 'yes');            // 没见过的结果：未确认
  record(retest, 61, undefined);
  assert.equal(matrix(retest).find(row => row.register === 'mid').white.tested, 0);
  assert.equal(matrix(retest).find(row => row.register === 'mid').white.unclear, 1);
  assert.equal(coverage(retest).untested.length, 86, '两个"未确认"不算未测，越界的键则完全被忽略');
  assert.ok(!coverage(retest).untested.includes(3), '越界的键不进琴键列表');
  assert.equal(coverage(retest).unclear, 2);
  assert.deepEqual(matrix(retest).map(row => row.register), ['low', 'mid', 'high']);
});

test('nextPoint 先把必测点走完，再补未测的键；都测完就没有下一个', () => {
  const retest = createRetest();
  const points = requiredPoints(retest);
  assert.equal(nextPoint(retest), points[0]);
  for (const note of points) record(retest, note, 'pass');
  const next = nextPoint(retest);
  assert.ok(Number.isInteger(next) && !points.includes(next), '必测点走完就轮到别的未测键');
  for (let note = 21; note <= 108; note++) record(retest, note, 'pass');
  assert.equal(nextPoint(retest), null);
});

test('复测报告逐区逐色写清通过/不对/未确认', async () => {
  const {reportLines} = await import('../calibration-retest.mjs');
  const retest = createRetest();
  answerRequired(retest, note => (isBlackKey(note) ? 'fail' : 'pass'));
  const text = reportLines(retest);
  assert.match(text, /低音区：白键 通过/);
  assert.match(text, /黑键 不对/);
  assert.match(text, /抽测通过不等于逐键验收/);
  assert.match(text, /未测 \d+ 键/);
  assert.match(text, /MIDI \d+/);
  assert.match(noteDescribe(21), /MIDI 21/);
});

test('必测点没测完：先按音区报缺几个，再逐格点名带音区（低音区漏测必须写出来）', () => {
  const retest = createRetest();
  for (const note of requiredPoints(retest).filter(note => note > 50)) record(retest, note, 'pass');
  const outcome = verdict(retest);
  assert.equal(outcome.kind, 'required-incomplete');
  assert.match(outcome.detail, /低音区 \d+ 个/);
  assert.match(outcome.detail, /· 低音区 ·/);
  // 反证：把必测点补齐后，这句"低音区 N 个"不该再出现（不能是写死的文案）。
  for (const note of requiredPoints(retest)) record(retest, note, 'pass');
  assert.doesNotMatch(verdict(retest).detail, /低音区 \d+ 个/);
});
