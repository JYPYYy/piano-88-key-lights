// 独立新一轮复测：按低/中/高音区 × 黑/白键分层报"覆盖"和"结果"。
//
// 这是与上一轮拟合**分开**的一轮：calibration.mjs 那批样本只能给出拟合候选，
// 校准效果必须由新一轮、相同坐姿与照明的实测来证明。所以这里是一份全新的记录，
// 只认这一轮的回答，不继承、不重算上一轮的样本。
//
// 五条规矩：
//   1. 必测点是有界的（默认 6~11 个）：不让用户为了看一眼预览先机械测完 88 键。
//      必测点没测完 = 报"没测完"，并逐格点名缺哪个区、哪个颜色。
//   2. 分层报数：总体百分比只作参考，不许掩盖"低音区一个点没测"或"黑键整片错位"。
//   3. 看不清不是通过：算"未确认"，既不算通过也不算失败，也绝不当成居中。
//   4. 抽测通过 ≠ 逐键验收：两种结论分开说，逐键验收要 88 键全部通过。
//   5. 异常输入(越界键、没见过的结果)一律按"未确认"处理，不猜、不崩。

import {EYE_SIDES} from './calibration.mjs';

// 与 calibration.mjs 的 bands() 同一套边界（低音 21–50 / 中音 51–79 / 高音 80–108）；
// 有测试盯着两边不许漂。
export const REGISTERS = [
  {id: 'low', label: '低音区', from: 21, to: 50},
  {id: 'mid', label: '中音区', from: 51, to: 79},
  {id: 'high', label: '高音区', from: 80, to: 108},
];

export const KEY_COLOURS = ['white', 'black'];
const RESULTS = ['pass', 'fail', 'unclear'];

export function isBlackKey(note) {
  return [1, 3, 6, 8, 10].includes(note % 12);
}

export function colourOf(note) {
  return isBlackKey(note) ? 'black' : 'white';
}

function inRegister(note, register) {
  return note >= register.from && note <= register.to;
}

// 每个区里，离区中点最近的键——两种颜色各取一个。取中间而不是端点，是因为
// 端点误差里混着"灯带尽头"的效应，中间点更能代表这个区。
function middleKey(register, colour) {
  let best = null;
  for (let note = register.from; note <= register.to; note++) {
    if (colourOf(note) !== colour) continue;
    const distance = Math.abs(note - (register.from + register.to) / 2);
    if (best === null || distance < best.distance) best = {note, distance};
  }
  return best ? best.note : null;
}

// 必测点：每区黑白各一个（6 个）、整条琴两端的 A0 与 C8、以及已知接点两侧各一个。
// 一共 6~11 个，都是有理由的点，不是随便抽样。
export function requiredPoints(retest = null) {
  const points = new Set();
  for (const register of REGISTERS) {
    for (const colour of KEY_COLOURS) {
      const note = middleKey(register, colour);
      if (note !== null) points.add(note);
    }
  }
  points.add(21);                     // A0 端
  points.add(108);                    // C8 端
  const breakAt = retest?.breakAtKey;
  if (Number.isInteger(breakAt) && breakAt >= 21 && breakAt <= 108) {
    for (const note of [breakAt - 1, breakAt, breakAt + 1]) {
      if (note >= 21 && note <= 108) points.add(note);
    }
  }
  return [...points].sort((a, b) => a - b);
}

export function createRetest({breakAtKey = null} = {}) {
  if (breakAtKey !== null && (!Number.isInteger(breakAtKey) || breakAtKey < 21 || breakAtKey > 108)) {
    throw new Error('invalid_break_key');
  }
  return {breakAtKey, answers: {}, generation: 0};
}

// 记一次复测回答。result 只认 pass/fail/unclear；越界的键直接忽略（不猜键号）。
export function record(retest, note, result) {
  if (!Number.isInteger(note) || note < 21 || note > 108) return retest;
  retest.answers[note] = RESULTS.includes(result) ? result : 'unclear';
  return retest;
}

// 人眼回答转结果：居中=通过；偏左/偏右=没对准；看不清/没答=未确认（不是通过）。
export function resultFromEye(eye) {
  if (eye === 'centre') return 'pass';
  if (eye === 'left' || eye === 'right') return 'fail';
  if (!EYE_SIDES.includes(eye)) return 'unclear';
  return 'unclear';
}

function cell(retest, register, colour) {
  const notes = [];
  for (let note = register.from; note <= register.to; note++) if (colourOf(note) === colour) notes.push(note);
  const out = {tested: 0, pass: 0, fail: 0, unclear: 0, fails: [], unconfirmed: [],
               required: requiredPoints(retest).filter(note => inRegister(note, register) && colourOf(note) === colour)};
  for (const note of notes) {
    const result = retest.answers[note];
    if (result === 'pass') { out.pass++; out.tested++; }
    else if (result === 'fail') { out.fail++; out.tested++; out.fails.push(note); }
    else if (result === 'unclear') { out.unclear++; out.unconfirmed.push(note); }
  }
  out.missing = out.required.filter(note => retest.answers[note] !== 'pass' && retest.answers[note] !== 'fail');
  return out;
}

// 分层矩阵：每一行是一个音区，白键/黑键各一列。
export function matrix(retest) {
  return REGISTERS.map(register => {
    const white = cell(retest, register, 'white');
    const black = cell(retest, register, 'black');
    return {register: register.id, label: register.label, from: register.from, to: register.to, white, black};
  });
}

export function coverage(retest) {
  const required = requiredPoints(retest);
  const counts = {tested: 0, pass: 0, fail: 0, unclear: 0};
  let untested = [];
  for (let note = 21; note <= 108; note++) {
    const result = retest.answers[note];
    if (result === 'pass' || result === 'fail') { counts.tested++; counts[result]++; }
    else if (result === 'unclear') counts.unclear++;
    else untested.push(note);
  }
  return {...counts, keys: 88, required,
          requiredMissing: required.filter(note => untested.includes(note) ||
            retest.answers[note] === 'unclear'),
          untested,
          ratio: counts.tested ? counts.pass / counts.tested : 0};
}

// 结论。kind 与 acceptance 分开：本函数永远说清"这是抽测还是逐键"。
export function verdict(retest) {
  const cells = matrix(retest);
  const cov = coverage(retest);
  const answered = cov.tested + cov.unclear;
  const base = {overall: {tested: cov.tested, pass: cov.pass, fail: cov.fail, unclear: cov.unclear,
                          ratio: cov.ratio, note: '总体比例只作参考，不作通过判据'},
                required: cov.required, requiredMissing: cov.requiredMissing, cells};
  if (!answered) {
    return {...base, kind: 'not-started', acceptance: 'none', title: '还没开始复测',
            detail: `这一轮一个点都没测。必测点 ${cov.required.length} 个，测完才给结论（不必测完 88 键）。`};
  }
  if (cov.requiredMissing.length) {
    // 先按音区说清"哪个区缺几个"，再逐格点名：总体比例再高也不能盖过"低音区一个点都没测"。
    const byRegister = REGISTERS.map(register => ({
      label: register.label,
      missing: cov.requiredMissing.filter(note => inRegister(note, register)),
    })).filter(entry => entry.missing.length);
    return {...base, kind: 'required-incomplete', acceptance: 'none', title: '必测点没测完',
            detail: `还差 ${cov.requiredMissing.length} 个必测点（` +
                    byRegister.map(entry => `${entry.label} ${entry.missing.length} 个`).join('、') +
                    '）：' + cov.requiredMissing.map(noteDescribe).join('、') +
                    '。未测完之前，任何预览都只是预览，不能算通过。',
            next: cov.requiredMissing[0]};
  }
  const failing = [];
  for (const row of cells) {
    for (const colour of KEY_COLOURS) {
      const entry = row[colour];
      if (entry.fail) failing.push(`${row.label}${colour === 'white' ? '白键' : '黑键'} ${entry.fail} 处不对`);
    }
  }
  const perKey = retest.answers;
  const allKeys = Array.from({length: 88}, (_, i) => i + 21);
  const allPass = allKeys.every(note => perKey[note] === 'pass');
  if (allPass) {
    return {...base, kind: 'per-key-accepted', acceptance: 'per-key', title: '逐键验收通过',
            detail: '88 键逐个看过、全部居中：这才叫逐键验收通过。'};
  }
  if (failing.length) {
    return {...base, kind: 'sampling-fail', acceptance: 'sampled', title: '抽测未通过',
            detail: `必测点里已经有不中的：${failing.join('；')}。` +
                    '先修这一片，别拿"总体看着还行"盖过去；看不清的点记在未确认里，也不算通过。',
            suspect: cells.filter(row => row.white.fail || row.black.fail).map(row => row.register)};
  }
  const unconfirmed = cells.flatMap(row => KEY_COLOURS.flatMap(colour =>
    row[colour].unconfirmed.map(note => `${noteDescribe(note)}（未确认）`)));
  return {...base, kind: 'sampling-pass', acceptance: 'sampled', title: '抽测通过（不是逐键验收）',
          detail: `必测点 ${cov.required.length} 个全部通过；` +
                  (unconfirmed.length ? `未确认的点：${unconfirmed.join('、')}。` : '') +
                  `已测 ${cov.tested} / 88 键，其余 ${cov.untested.length} 键**未测**——` +
                  '这是抽测通过，不能当成 88 键全通过；要逐键验收就继续把剩下的键测完。'};
}

export function nextPoint(retest) {
  const cov = coverage(retest);
  if (cov.requiredMissing.length) return cov.requiredMissing[0];
  if (cov.untested.length) return cov.untested[0];
  return null;
}

// 这个键属于哪个音区（21–108 必然落在一段里；越界返回 null，不猜）。
export function registerLabel(note) {
  const register = REGISTERS.find(entry => inRegister(note, entry));
  return register ? register.label : null;
}

export function noteDescribe(note) {
  const register = registerLabel(note);
  return `MIDI ${note}（第 ${note - 20} 键 · ${register === null ? '音区未知' : register} · ` +
         `${colourOf(note) === 'black' ? '黑键' : '白键'}）`;
}

export function reportLines(retest) {
  const result = verdict(retest);
  const lines = [
    '独立新一轮复测 · ' + new Date().toLocaleString(),
    `结论：${result.title}：${result.detail}`,
  ];
  for (const row of result.cells) {
    const part = colour => {
      const entry = row[colour];
      const pieces = [];
      if (entry.pass) pieces.push(`通过 ${entry.pass}`);
      if (entry.fail) pieces.push(`不对 ${entry.fail}`);
      if (entry.unclear) pieces.push(`未确认 ${entry.unclear}`);
      if (!entry.tested && !entry.unclear) pieces.push('未测');
      return pieces.join(' · ');
    };
    lines.push(`${row.label}：白键 ${part('white')} ／ 黑键 ${part('black')}`);
  }
  lines.push(`已测 ${result.overall.tested} / 88 键 · 未测 ${coverage(retest).untested.length} 键 · ` +
             `结果：通过 ${result.overall.pass} · 不对 ${result.overall.fail} · 未确认 ${result.overall.unclear}`);
  // 不对的点逐个点名：谁按哪个键不对，比一句"有 3 处不对"有用。
  const failed = Object.entries(retest.answers).filter(([, value]) => value === 'fail')
    .map(([note]) => noteDescribe(Number(note)));
  if (failed.length) lines.push('不对的点：' + failed.join('、'));
  lines.push('口径：抽测通过不等于逐键验收；逐键验收要 88 键全部通过。');
  return lines.join('\n');
}
