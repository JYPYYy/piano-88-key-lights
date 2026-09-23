import {nominalCentres} from './free-play.mjs';
import {calibratedCentres} from './light-calibration.mjs';

// 灯键对位校准的测量与估计。
//
// 思路：随机点亮一个键，请人按他看到亮的那个键，记下（点亮键，实际按下键）。
// 多轮之后，按错的方向和幅度就把灯带相对琴键的偏移暴露出来了。
//
// 这里只做测量和估计，不碰 DOM、不发命令、不写 NVS。估计结果以"键"为单位给出，
// 由设备侧的几何模型（piano_key_calibration_t 的 anchors/offsets）换算成灯位置。
//
// 三条不能让步的规矩：
//   1. 样本不够、或人按得本身就不一致时，只报"测不出来"，绝不硬给一个偏移。
//   2. 偏移估计用中位数而不是平均数：人总会偶尔按错，一两个离谱值不能带跑整体。
//   3. 同批样本只给拟合候选；校准效果必须由独立新一轮实测证明。

// 低于这个样本数不给结论。每个区段至少要有几个点才谈得上拟合。
export const MIN_SAMPLES = 12;
// 各样本偏移的离散程度上限（中位数绝对偏差，单位：键）。超过说明人按得不一致，
// 或者灯带根本不是整体平移，这时给单一偏移是骗人的。
export const MAX_SPREAD_KEYS = 1.5;
// 认为"已经对齐"的正确率门槛。
export const ALIGNED_ACCURACY = 0.9;

export function createSession(keys = defaultKeyPool()) {
  return {pool: keys, samples: [], lastKey: null, plan: null};
}

// 默认覆盖整个 88 键，黑白都要有：偏移在黑键上往往更明显。
function defaultKeyPool() {
  return Array.from({length: 88}, (_, index) => index + 21);
}

// 找到接点之后，往它附近补样本时取多宽。太窄会把接点框死在初次估计上，
// 太宽就退化成随便测。
export const NEAR_BREAK_KEYS = 5;

// 下一个要点亮的键。避开上一次，免得连按同一个键既无聊又测不到别的位置。
//
// 顺序不是随便挑的，分两段：
//   1. 先把整条键盘均匀铺一遍（每段各取一个键）。要判断"有没有接点、接点在哪"，
//      样本必须覆盖全键盘；纯随机在十来轮里很容易整段漏掉，于是低音区一个点没有，
//      接点自然也就找不出来。
//   2. 铺完之后，如果已经看得出一个接点，就往接点附近补——那里每多一个点，
//      接点的位置就准一分。看不出接点就继续随机。
export function nextKey(session, random = Math.random) {
  if (session.plan === null) session.plan = sweepPlan(session.pool, random);
  while (session.plan.length) {
    const key = session.plan.shift();
    if (key !== session.lastKey) {
      session.lastKey = key;
      return key;
    }
    session.plan.push(key);            // 撞上刚点过的，挪到后面再说
    if (session.plan.every(k => k === session.lastKey)) break;
  }
  const answered = session.samples.filter(s => s.pressed !== null);
  const split = answered.length >= MIN_SAMPLES
    ? findBreak(answered.map(s => ({lit: s.lit, offset: s.pressed - s.lit})))
    : null;
  const near = split
    ? session.pool.filter(key => key !== session.lastKey &&
                                 Math.abs(key - split.at) <= NEAR_BREAK_KEYS)
    : [];
  const pool = near.length ? near : session.pool.filter(key => key !== session.lastKey);
  if (!pool.length) return null;
  const key = pool[Math.min(pool.length - 1, Math.floor(random() * pool.length))];
  session.lastKey = key;
  return key;
}

// 把键盘切成 MIN_SAMPLES 段，每段随机取一个键，再把段序打乱。
// 这样头一轮下来，每一段都至少有一个样本。
function sweepPlan(pool, random) {
  const keys = [...pool].sort((a, b) => a - b);
  const bands = Math.min(MIN_SAMPLES, keys.length);
  const picked = [];
  for (let band = 0; band < bands; band++) {
    const from = Math.floor((band * keys.length) / bands);
    const to = Math.floor(((band + 1) * keys.length) / bands);
    if (to <= from) continue;
    picked.push(keys[from + Math.min(to - from - 1, Math.floor(random() * (to - from)))]);
  }
  for (let i = picked.length - 1; i > 0; i--) {
    const j = Math.min(i, Math.floor(random() * (i + 1)));
    [picked[i], picked[j]] = [picked[j], picked[i]];
  }
  return picked;
}

// 记一次结果。pressed 为 null 表示这一轮没按（跳过），计入总数但不参与偏移估计。
export function record(session, lit, pressed) {
  session.samples.push({lit, pressed: Number.isInteger(pressed) ? pressed : null});
  return session;
}

function median(values) {
  const sorted = [...values].sort((a, b) => a - b);
  const middle = sorted.length >> 1;
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

// 灯带如果中途接过一段，焊点处的间距和别处不一样，偏移就不是一条直线，而是
// 在某个键上跳一下：接点之前一个值，之后另一个值。
//
// 单一中位数会把两段拉平，得出一个哪边都不对的数；原来的模型则直接判"离散度太大，
// 测不出来"。两种都帮不上忙——人要知道的是**断在哪儿、两边各偏多少**。
export const MIN_SEGMENT_SAMPLES = 5;
// 跳变小于一个键就不值得分段：那多半是按键噪声，不是接点。
export const MIN_BREAK_JUMP = 1;
// 阶跃要比一条斜线解释得明显更好才算接点。一路缓慢变偏也能被切点凑合拟合，
// 但那是"整体间距不对"，不是"某处接过一段"，两者该给不同的结论。
export const BREAK_BEATS_LINE = 0.6;

// 离散度用中位数绝对偏差（抗离群，用来判断"这一段够不够齐"）。
function spreadAround(values, centre) {
  return median(values.map(value => Math.abs(value - centre)));
}

// 比较两个模型谁解释得更好时用平均绝对偏差。中位数绝对偏差在这里不合用：
// 只要过半的点等于中位数它就是 0，一条缓慢变偏的阶梯也能得 0 分，
// 于是"整体间距不对"会被误判成"某处接过一段"。
function meanAbs(values, centre) {
  return values.reduce((sum, value) => sum + Math.abs(value - centre), 0) / values.length;
}

// 逐个切点试，取"两段各自离散度按样本数加权之和"最小的那个。
// 只有两段都比整体紧、而且确实跳了至少一个键，才算找到接点。
export function findBreak(points) {
  const sorted = [...points].sort((a, b) => a.lit - b.lit);
  if (sorted.length < MIN_SEGMENT_SAMPLES * 2) return null;
  let best = null;
  for (let cut = MIN_SEGMENT_SAMPLES; cut <= sorted.length - MIN_SEGMENT_SAMPLES; cut++) {
    // 切点落在两个样本之间；同一个 lit 的样本不能被拆开。
    if (sorted[cut - 1].lit === sorted[cut].lit) continue;
    const low = sorted.slice(0, cut).map(p => p.offset);
    const high = sorted.slice(cut).map(p => p.offset);
    const lowCentre = median(low);
    const highCentre = median(high);
    const cost = (meanAbs(low, lowCentre) * low.length +
                  meanAbs(high, highCentre) * high.length) / sorted.length;
    if (best === null || cost < best.cost) {
      best = {cost, at: sorted[cut].lit, before: lowCentre, after: highCentre,
              lowSpread: spreadAround(low, lowCentre), highSpread: spreadAround(high, highCentre),
              lowCount: low.length, highCount: high.length};
    }
  }
  if (best === null || Math.abs(best.after - best.before) < MIN_BREAK_JUMP) return null;
  if (best.lowSpread > MAX_SPREAD_KEYS || best.highSpread > MAX_SPREAD_KEYS) return null;
  return best;
}

// LED-centre index (zero based), not a two-LED MIDI slot or an offset conversion.
// Without an explicitly supplied calibration this is only nominal high-first geometry.
export function ledIndexForKey(midi, calibration = null, highFirst = true) {
  if (!Number.isInteger(midi) || midi < 21 || midi > 108) return null;
  return (calibration ? calibratedCentres(calibration) : nominalCentres(highFirst))[midi - 21];
}

// 分三段各报一个中位偏移。人坐在中间，左右两端看过去本来就容易偏，
// 把形状摊开比只给一个数更有用：整体平移、越往一端越偏、某处断开，三种长得不一样。
export function bands(points) {
  const edges = [[21, 50], [51, 79], [80, 108]];
  return edges.map(([low, high]) => {
    const inside = points.filter(p => p.lit >= low && p.lit <= high).map(p => p.offset);
    return {low, high, count: inside.length,
            offset: inside.length ? median(inside) : null};
  });
}

// 最小二乘拟合 offset = slope * key + intercept，用来区分"整条平移"和"越往一端偏得越多"。
function linearFit(points) {
  const n = points.length;
  if (n < 2) return {slope: 0, intercept: points[0]?.offset ?? 0};
  let sx = 0, sy = 0, sxx = 0, sxy = 0;
  for (const {lit, offset} of points) {
    sx += lit; sy += offset; sxx += lit * lit; sxy += lit * offset;
  }
  const denominator = n * sxx - sx * sx;
  if (!denominator) return {slope: 0, intercept: sy / n};
  const slope = (n * sxy - sx * sy) / denominator;
  return {slope, intercept: (sy - slope * sx) / n};
}

// 把一批样本变成结论。任何一步不成立都如实说明，不给猜出来的偏移。
export function summarise(session) {
  const samples = session.samples;
  const answered = samples.filter(s => s.pressed !== null);
  const hits = answered.filter(s => s.pressed === s.lit).length;
  const accuracy = answered.length ? hits / answered.length : 0;
  const base = {
    total: samples.length, answered: answered.length, skipped: samples.length - answered.length,
    accuracy,
  };

  if (answered.length < MIN_SAMPLES) {
    return {...base, verdict: 'insufficient', offsetKeys: null,
            reason: `有效样本 ${answered.length} 个，少于 ${MIN_SAMPLES} 个，不做估计`};
  }

  const points = answered.map(s => ({lit: s.lit, offset: s.pressed - s.lit}));
  const offsets = points.map(p => p.offset);
  const centre = median(offsets);
  const spread = median(offsets.map(value => Math.abs(value - centre)));

  if (accuracy >= ALIGNED_ACCURACY && Math.round(centre) === 0) {
    return {...base, verdict: 'aligned', offsetKeys: 0, spread,
            reason: `正确率 ${(accuracy * 100).toFixed(0)}%，没有系统性偏移，不需要校准`};
  }
  const fit = linearFit(points);
  // 跨越整个键盘（87 键）累积的额外偏移，用来判断是不是"越往一端偏得越多"。
  const drift = fit.slope * 87;
  const stretched = Math.abs(drift) >= 1;
  const linearResidual = points.reduce(
    (sum, p) => sum + Math.abs(p.offset - (fit.slope * p.lit + fit.intercept)), 0) / points.length;

  // 离散度大不一定是人按错了：灯带中途接过一段的话，本来就该是两个偏移。
  // 但"一路缓慢变偏"（间距整体不对）也能被一个切点凑合拟合——那是另一回事。
  // 只有阶跃**明显**比一条斜线解释得更好，才说是接点。
  const split = findBreak(points);
  if (split && split.cost <= linearResidual * BREAK_BEATS_LINE) {
    return {
      ...base, verdict: 'segmented', offsetKeys: null, spread,
      breakAtKey: split.at,
      beforeOffsetKeys: Math.round(split.before),
      afterOffsetKeys: Math.round(split.after),
      segments: [
        {from: 21, to: split.at - 1, offsetKeys: Math.round(split.before), samples: split.lowCount},
        {from: split.at, to: 108, offsetKeys: Math.round(split.after), samples: split.highCount},
      ],
      bands: bands(points),
      breakAtLed: ledIndexForKey(split.at),
      reason: `不是整条平移：大约在第 ${split.at - 20} 键处断开` +
              `（仅按未校准高音端优先几何估算，约在第 ${ledIndexForKey(split.at).toFixed(1)} 颗灯附近，` +
              `灯号从 0 起；方向或校准不同需另算，须实物核对）；之前偏 ` +
              `${Math.round(split.before)} 键、之后偏 ${Math.round(split.after)} 键` +
              `（跳了 ${Math.abs(Math.round(split.after - split.before))} 键）。` +
              '这是偏移跳变候选，不证明灯带接点或视差原因。单一偏移填不平，' +
              '要按键逐个补偏移',
    };
  }
  if (spread > MAX_SPREAD_KEYS) {
    return {...base, verdict: 'inconsistent', offsetKeys: null, spread, bands: bands(points),
            reason: `各次偏差离散度 ${spread.toFixed(1)} 键，超过 ${MAX_SPREAD_KEYS}；` +
                    '也找不到一个接点能解释它。可能是按错太多，先重测，不要据此校准'};
  }

  return {
    ...base, verdict: 'offset', spread,
    offsetKeys: Math.round(centre),
    stretched,
    bands: bands(points),
    fit: {slope: fit.slope, intercept: fit.intercept, driftAcrossKeyboard: drift},
    reason: stretched
      ? `整体偏 ${Math.round(centre)} 键，且从低音到高音再累积约 ${drift.toFixed(1)} 键；` +
        '单一平移不够，需要按锚点分段校准'
      : `整体偏 ${Math.round(centre)} 键，各处一致`,
  };
}

// Same-batch fit score only: it cannot establish post-calibration visual improvement.
export function projectedAccuracy(session, candidateOffsetKeys) {
  const answered = session.samples.filter(s => s.pressed !== null);
  if (!answered.length) return 0;
  const hits = answered.filter(s => s.pressed - candidateOffsetKeys === s.lit).length;
  return hits / answered.length;
}

export function recommendation(session) {
  const summary = summarise(session);
  // 分段的结论不能用单一偏移采纳：那正是它说"填不平"的原因。
  // 它给出的是接点在哪、两边各偏多少，写设备配置要走逐键偏移那条路。
  if (summary.verdict !== 'offset') return {...summary, apply: false};
  const before = summary.accuracy;
  const after = projectedAccuracy(session, summary.offsetKeys);
  return {
    ...summary, before, after,
    apply: false,
    candidate: after > before && !summary.stretched,
    evidence: 'same_batch_fit',
    reason: `${summary.reason}；同批样本拟合命中率 ${(before * 100).toFixed(0)}% → ` +
      `${(after * 100).toFixed(0)}%，不是校准后实测改善。` +
      '先预览候选，再用独立新一轮、相同坐姿和照明实测复验；不能把 MIDI 键差直接当灯珠 offset 写入。',
  };
}
