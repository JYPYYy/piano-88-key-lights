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

// ---- 人眼反馈：偏左 / 居中 / 偏右 / 看不清 ----
//
// 键级对得上，不等于灯心落在键中心：人可能按对了键，灯心却明显偏在键的一侧。
// 所以除了"按了哪个键"，还收一条人眼观察。方向一律**以人面对琴键为准**：
//   偏左 = 灯心落在琴键的左侧 = 低音方向；偏右 = 灯心落在右侧 = 高音方向。
// 灯带从哪一端进线决定 LED 索引朝哪边数（见 ledIndexStep），这个方向搞反，
// 小步调整会越调越偏。
// 只记方向，不产出幅度：没量到幅度就不写毫米、也不换算成整键。
export const EYE_SIDES = ['left', 'centre', 'right', 'unclear'];
export const EYE_TEXT = {left: '偏左', centre: '居中', right: '偏右', unclear: '看不清'};
// 一次小步临时预览挪多少：单位是灯珠中心索引，不是毫米也不是琴键。
// 0.5 颗灯 ≈ 四分之一个白键宽：看得见差别，又不算"大幅修正"。
export const EYE_STEP_LED = 0.5;
// 小步最多挪几步：4 步 = 2 颗灯 ≈ 1 个白键。再大就不该靠小步凑，回去重测或分段。
export const MAX_EYE_STEPS = 4;
// 方向要几个有效回答才敢下结论；不够就报"没确认"，不报居中。
export const MIN_EYE_SAMPLES = 3;

// 灯珠索引随音高变化的方向：-1 = 索引从低音到高音递减，即高音端进线（装机默认，
// 与 firmware 的 PIANO_LIGHT_HIGH_FIRST / nominalCentres(true) 同口径）；
// +1 = 灯带掉头装，索引从低音到高音递增。猜错方向，小步会调反。
export const LED_INDEX_DIRECTION = {highFirst: -1, lowFirst: 1};

// 未校准（标称几何）用哪个方向：与 nominalCentres(highFirst) 同一口径。
export function nominalDirection(highFirst = true) {
  return highFirst ? LED_INDEX_DIRECTION.highFirst : LED_INDEX_DIRECTION.lowFirst;
}

// 已校准配置的方向由锚点决定：anchors[0] 在 A0 端、anchors[2] 在 C8 端，
// 所以 (anchors[2]-anchors[0]) 的符号就是"索引随音高怎么变"。
export function calibrationDirection(anchors) {
  if (!Array.isArray(anchors) || anchors.length !== 3 || anchors.some(n => !Number.isFinite(n)))
    throw new Error('invalid_calibration');
  const direction = Math.sign(anchors[2] - anchors[0]);
  if (!direction) throw new Error('anchors_must_be_monotonic');
  return direction;
}

// 人眼说"灯心偏在键的这一侧"时，这个键的 offset 要加多少（单位：灯珠中心索引，
// 加正数 = 灯心往索引大的方向走）。
//
// 方向要分两步才不搞错，所以写清楚：
//   1) 人眼说的是**灯心偏在哪边**，纠正要往**反方向**挪；
//   2) 索引大小与音高的关系由 direction 决定（-1 = 高音端进线，索引随音高递减）。
// 于是：偏左（灯心在键的左边）要往右挪 = 往高音挪 ⇒ Δ = +direction × step；
//       偏右要往左挪 = 往低音挪 ⇒ Δ = -direction × step。
// 居中、看不清都不挪（返回 0）。方向猜错，小步会越调越偏。
export function ledIndexStep(side, direction = nominalDirection(), step = EYE_STEP_LED) {
  if (direction !== 1 && direction !== -1) throw new Error('invalid_direction');
  if (!Number.isFinite(step) || step <= 0) throw new Error('invalid_step');
  if (side === 'left') return direction * step;
  if (side === 'right') return -direction * step;
  if (side === 'centre' || side === 'unclear') return 0;
  throw new Error('invalid_eye_side');
}

// 一批样本里人眼说了什么。没答的不算居中，看不清也不算居中——
// 它们只是"没确认"，绝不能被当成"确认过正好"。
export function eyeTally(samples) {
  const tally = {left: 0, centre: 0, right: 0, unclear: 0, missing: 0};
  for (const sample of samples || []) {
    if (sample?.eye === 'unclear') tally.unclear++;
    else if (sample?.eye && EYE_SIDES.includes(sample.eye)) tally[sample.eye]++;
    else tally.missing++;
  }
  const answered = tally.left + tally.centre + tally.right;
  const lean = tally.right - tally.left;
  const visual = answered < MIN_EYE_SAMPLES ? 'unknown'
    : tally.left === 0 && tally.right === 0 ? 'centred'
      : lean > 0 ? 'right' : lean < 0 ? 'left' : 'mixed';
  return {...tally, answered, visual};
}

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
// eye 是人眼对"灯心落在键的哪儿"的回答（偏左/居中/偏右/看不清），可以不答；
// 只认 EYE_SIDES 里的值，别的一律记成"没答"，免得把随手传进来的字符串当结论。
export function record(session, lit, pressed, eye = null) {
  session.samples.push({lit, pressed: Number.isInteger(pressed) ? pressed : null,
                        eye: EYE_SIDES.includes(eye) ? eye : null});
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
  // 人眼观察只统计回答过的那几轮；没答与"看不清"都不算居中。
  const eye = eyeTally(samples);
  const base = {
    total: samples.length, answered: answered.length, skipped: samples.length - answered.length,
    accuracy, eye,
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
    // 键级全对，但人眼说灯心偏在一边：这是"键级准、灯心不准"，两件事必须分开说。
    if (eye.visual === 'left' || eye.visual === 'right' || eye.visual === 'mixed') {
      return {...base, verdict: 'eye_offset', offsetKeys: null, spread, bands: bands(points),
              eyeDirection: eye.visual,
              reason: `键级对得上（正确率 ${(accuracy * 100).toFixed(0)}%），但人眼看到灯心偏：` +
                      `偏左 ${eye.left} · 居中 ${eye.centre} · 偏右 ${eye.right}。` +
                      '只记了方向、没量到幅度，不做毫米或整键换算；' +
                      `先按每步 ${EYE_STEP_LED} 颗灯做小步临时预览，让人再看一次，确认之后才谈保存。`};
    }
    return {...base, verdict: 'aligned', offsetKeys: 0, spread,
            eyeDirection: eye.visual === 'centred' ? 'centre' : null,
            reason: `正确率 ${(accuracy * 100).toFixed(0)}%，没有系统性偏移，不需要校准` +
                    (eye.visual === 'centred'
                      ? `；人眼在 ${eye.centre} 个样本上确认灯心居中`
                      : `；但人眼未确认居中（有效回答 ${eye.answered} 个、看不清 ${eye.unclear} 个、` +
                        `未答 ${eye.missing} 个）——看不清不算居中，这里只证明键级没有系统性偏移`)};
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

// 按人眼判读在草稿上挪一小步：返回新草稿，不改原对象。
// anchors 决定方向（灯带从哪端进线），offsets 支持 {MIDI: 值} 或 88 项数组（设备协议那种）。
// 居中/看不清不挪（会抛 no_step_for_side），越界或交叉由调用方用 allocateLightPixels 复验。
export function stepDraft(config, note, side, step = EYE_STEP_LED) {
  if (!config || typeof config !== 'object') throw new Error('invalid_calibration');
  if (!Number.isInteger(note) || note < 21 || note > 108) throw new Error('invalid_note_offset');
  const direction = calibrationDirection(config.anchors);
  const delta = ledIndexStep(side, direction, step);
  if (!delta) throw new Error('no_step_for_side');
  const offsets = config.offsets;
  if (Array.isArray(offsets)) {
    if (offsets.length !== 88) throw new Error('invalid_offsets');
    return {...config, offsets: offsets.map((value, index) =>
      (index === note - 21 ? value + delta : value))};
  }
  if (!offsets || typeof offsets !== 'object') throw new Error('invalid_offsets');
  return {...config, offsets: {...offsets, [note]: (offsets[note] ?? 0) + delta}};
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
  // 键级准、灯心偏：结论是"方向已知、幅度未知"，只能小步预览+人眼确认，
  // 不能拿它去改锚点或写 offset。
  if (summary.verdict === 'eye_offset') {
    return {...summary, apply: false, candidate: false, evidence: 'eye_direction_only',
            reason: summary.reason + '；没有键级偏移，不据此改锚点或写 offset'};
  }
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

const MIN_CALIBRATED_GAP_LED = 0.45;

function interpolateCentre(centres, targetIndex) {
  const clamped = Math.max(0, Math.min(87, targetIndex));
  const low = Math.floor(clamped);
  const high = Math.min(87, low + 1);
  const fraction = clamped - low;
  return centres[low] * (1 - fraction) + centres[high] * fraction;
}

function stabiliseCentres(desired, direction) {
  const centres = desired.map(v => Number(v));
  const lowBound = 0.25;
  const highBound = 174.75;
  // 先双向软平抑接点处的瞬时反向跳变，再严格保证单调与边界，避免焊点两侧邻键交叉报错。
  for (let pass = 0; pass < 4; pass++) {
    for (let i = 1; i < 88; i++) {
      const gap = (centres[i] - centres[i - 1]) * direction;
      if (gap < MIN_CALIBRATED_GAP_LED) {
        const mid = (centres[i - 1] + centres[i]) / 2;
        centres[i - 1] = mid - (direction * MIN_CALIBRATED_GAP_LED) / 2;
        centres[i] = mid + (direction * MIN_CALIBRATED_GAP_LED) / 2;
      }
    }
  }
  for (let i = 0; i < 88; i++) {
    const reserveBefore = i * MIN_CALIBRATED_GAP_LED;
    const reserveAfter = (87 - i) * MIN_CALIBRATED_GAP_LED;
    const minAllowed = direction > 0 ? lowBound + reserveBefore : lowBound + reserveAfter;
    const maxAllowed = direction > 0 ? highBound - reserveAfter : highBound - reserveBefore;
    centres[i] = Math.max(minAllowed, Math.min(maxAllowed, centres[i]));
    if (i > 0) {
      const prev = centres[i - 1];
      if ((centres[i] - prev) * direction < MIN_CALIBRATED_GAP_LED) {
        centres[i] = prev + direction * MIN_CALIBRATED_GAP_LED;
      }
    }
  }
  return centres;
}

function resolveBaseConfig(baseConfig = null, highFirst = true) {
  if (baseConfig && typeof baseConfig === 'object' && Array.isArray(baseConfig.anchors)) {
    const direction = calibrationDirection(baseConfig.anchors);
    const width = baseConfig.width === 4 ? 4 : 3;
    const anchorCentres = calibratedCentres({anchors: baseConfig.anchors, width, offsets: {}});
    return {
      anchors: [...baseConfig.anchors],
      width,
      direction,
      anchorCentres,
      offsets: baseConfig.offsets ?? {},
    };
  }
  const nominal = nominalCentres(highFirst);
  const anchors = [
    Math.round(nominal[0] * 10000) / 10000,
    Math.round(nominal[39] * 10000) / 10000,
    Math.round(nominal[87] * 10000) / 10000,
  ];
  const direction = calibrationDirection(anchors);
  const anchorCentres = calibratedCentres({anchors, width: 3, offsets: {}});
  return {anchors, width: 3, direction, anchorCentres, offsets: {}};
}

// 将分段测量（1米焊点跳变 / 渐偏 / 整条偏移）换算为合法的 88 键逐键 offset 草稿。
export function buildSegmentedCalibration(summary, baseConfig = null, highFirst = true) {
  if (!summary || typeof summary !== 'object') throw new Error('invalid_summary');
  const base = resolveBaseConfig(baseConfig, highFirst);
  const desired = [];
  for (let i = 0; i < 88; i++) {
    const note = i + 21;
    const existing = Array.isArray(base.offsets) ? (base.offsets[i] ?? 0) : (base.offsets?.[note] ?? 0);
    let shiftKeys = 0;
    if (summary.verdict === 'segmented' || Number.isInteger(summary.breakAtKey)) {
      const breakAt = Number.isInteger(summary.breakAtKey) ? summary.breakAtKey : 60;
      shiftKeys = note < breakAt ? (summary.beforeOffsetKeys ?? 0) : (summary.afterOffsetKeys ?? 0);
    } else if (summary.verdict === 'offset') {
      if (summary.stretched && summary.fit && Number.isFinite(summary.fit.slope)) {
        shiftKeys = (summary.fit.intercept ?? 0) + summary.fit.slope * i;
      } else {
        shiftKeys = summary.offsetKeys ?? 0;
      }
    } else {
      throw new Error('unsupported_verdict_for_draft');
    }
    const targetCentre = interpolateCentre(base.anchorCentres, i - shiftKeys) + existing;
    desired.push(targetCentre);
  }
  const stabilised = stabiliseCentres(desired, base.direction);
  const offsets = {};
  for (let i = 0; i < 88; i++) {
    const delta = Math.round((stabilised[i] - base.anchorCentres[i]) * 10000) / 10000;
    if (Math.abs(delta) > 0) offsets[i + 21] = delta;
  }
  const draft = {anchors: base.anchors, width: base.width, offsets};
  calibratedCentres(draft);
  return draft;
}

// 按焊点位置（MIDI 键号）与焊点前后灯珠补偿量直接生成分段校准草稿（兼容1米灯带拼接跳变）。
export function buildSolderJointCalibration({
  breakAtKey = 65,
  beforeLeds = 0,
  afterLeds = 0,
  slopeLedsPerKey = 0,
  baseConfig = null,
  highFirst = true,
} = {}) {
  if (!Number.isInteger(breakAtKey) || breakAtKey < 22 || breakAtKey > 108) {
    throw new Error('invalid_break_key');
  }
  if (!Number.isFinite(beforeLeds) || !Number.isFinite(afterLeds) || !Number.isFinite(slopeLedsPerKey)) {
    throw new Error('invalid_solder_offset');
  }
  const base = resolveBaseConfig(baseConfig, highFirst);
  const desired = [];
  for (let i = 0; i < 88; i++) {
    const note = i + 21;
    const existing = Array.isArray(base.offsets) ? (base.offsets[i] ?? 0) : (base.offsets?.[note] ?? 0);
    const segmentLed = note < breakAtKey ? beforeLeds : afterLeds;
    const driftLed = slopeLedsPerKey * (note - breakAtKey);
    desired.push(base.anchorCentres[i] + existing + segmentLed + driftLed);
  }
  const stabilised = stabiliseCentres(desired, base.direction);
  const offsets = {};
  for (let i = 0; i < 88; i++) {
    const delta = Math.round((stabilised[i] - base.anchorCentres[i]) * 10000) / 10000;
    if (Math.abs(delta) > 0) offsets[i + 21] = delta;
  }
  const draft = {anchors: base.anchors, width: base.width, offsets};
  calibratedCentres(draft);
  return draft;
}

// ---- 4cm 垂直盖板：八度微光刻度 + 相邻白键分色图例 ----
export const WHITE_KEY_COLOR_LEGEND = [
  {group: 'C / F (Do·Fa)', role: '八度/四度组首基准键（含1级微光常驻刻度）', hex: '#00e5ff', rgb: [0, 12, 12]},
  {group: 'D (Re)', role: '三白键组中间键（暖琥珀，与两侧青/绿强对比）', hex: '#ffb300', rgb: [12, 9, 0]},
  {group: 'G (Sol)', role: '四白键组第2键（天蓝色，紧邻F青色之后）', hex: '#2979ff', rgb: [0, 6, 12]},
  {group: 'A (La)', role: '四白键组第3键（薄荷绿，紧邻B翠绿之前）', hex: '#00e676', rgb: [0, 12, 4]},
  {group: 'E / B (Mi·Si)', role: '每组右边界收尾白键（翠绿色，紧邻半音间隙）', hex: '#76ff03', rgb: [0, 12, 0]},
  {group: '黑键 (♯/♭)', role: '五声黑键（亮品红，叠加前后4.5cm纵深视差补偿）', hex: '#e040fb', rgb: [12, 0, 12]},
];

const CP_NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const cpNoteTag = midi => `${CP_NOTE_NAMES[midi % 12]}${Math.floor(midi / 12) - 1}`;

// 144 灯/米 WS2812B 灯带首卷 1.0m (LED 0..143) 与补接段 (LED 144..175) 的物理焊点边界。
export const DEFAULT_SOLDER_LED = 144;

export function defaultSolderSplitMidi(highFirst = true, solderLed = DEFAULT_SOLDER_LED) {
  const centres = nominalCentres(highFirst);
  const boundary = solderLed - 0.5;
  for (let i = 1; i < centres.length; i++) {
    const prev = centres[i - 1];
    const cur = centres[i];
    if (highFirst ? (prev >= boundary && cur < boundary) : (prev < boundary && cur >= boundary)) {
      return i + 21;
    }
  }
  return highFirst ? 36 : 94;
}

export function buildLookJogCheckpoints(solderSplitMidi = defaultSolderSplitMidi(true)) {
  const afterMidi = Number.isInteger(solderSplitMidi) && solderSplitMidi >= 22 && solderSplitMidi <= 108
    ? solderSplitMidi
    : defaultSolderSplitMidi(true);
  const beforeMidi = afterMidi - 1;
  const used = new Set([60, beforeMidi, afterMidi, 21, 108]);
  const leftAnchor = !used.has(36) ? 36 : 48;
  used.add(leftAnchor);
  const rightAnchor = !used.has(84) ? 84 : 72;
  used.add(rightAnchor);
  const blackDepthMidi = !used.has(90) ? 90 : 78;
  return [
    {id: 'c4', midi: 60, name: 'C4 中央Do', badge: '① 视线原点', kind: 'anchor', defaultStep: 0.5,
     hint: '人正坐琴前，调节直到亮斑正对中央 C4 键面中心'},
    {id: 'solder_before', midi: beforeMidi, name: `${cpNoteTag(beforeMidi)} 焊点左邻`, badge: '② 1m焊点前', kind: 'solder_before', defaultStep: 0.25,
     hint: `校准 1 米灯带 (LED#${DEFAULT_SOLDER_LED}) 拼接缝左侧紧邻琴键 ${cpNoteTag(beforeMidi)}`},
    {id: 'solder_after', midi: afterMidi, name: `${cpNoteTag(afterMidi)} 焊点右邻`, badge: '③ 1m焊点阶跃', kind: 'solder_after', defaultStep: 0.25,
     hint: '自动测算 1 米焊点拼接跳变 J_solder 并向高音端传递'},
    {id: 'left_anchor', midi: leftAnchor, name: `${cpNoteTag(leftAnchor)} 低音Do`, badge: '④ 左斜视差', kind: 'anchor', defaultStep: 0.5,
     hint: '保持居中坐姿向左侧看，补偿左侧斜视投影偏移'},
    {id: 'a0', midi: 21, name: 'A0 最左极点', badge: '⑤ 左端锁边', kind: 'anchor', defaultStep: 0.5,
     hint: '锁定最左端 A0，防止边缘灯珠溢出'},
    {id: 'right_anchor', midi: rightAnchor, name: `${cpNoteTag(rightAnchor)} 高音Do`, badge: '⑥ 右斜视差', kind: 'anchor', defaultStep: 0.5,
     hint: '保持居中坐姿向右侧看，补偿右侧斜视投影偏移'},
    {id: 'black_depth', midi: blackDepthMidi, name: `${cpNoteTag(blackDepthMidi)} 高音黑键`, badge: '⑦ 黑键纵深β', kind: 'black_depth', defaultStep: 0.25,
     hint: '黑键比白键前端靠后约 4.5cm，单独校准黑白键纵深视差系数 β'},
    {id: 'c8', midi: 108, name: 'C8 最右极点', badge: '⑧ 右端锁边', kind: 'anchor', defaultStep: 0.5,
     hint: '锁定最右端 C8，生成完整 88 键四项视差校准配置'},
  ];
}

// ---- 软硬人三方联动「看灯 → 琴键微移 → 踏板锁定」默认校准检查点 ----
export const LOOK_JOG_CHECKPOINTS = buildLookJogCheckpoints(defaultSolderSplitMidi(true));

function isBlackMidi(midi) {
  const pitch = midi % 12;
  return pitch === 1 || pitch === 3 || pitch === 6 || pitch === 8 || pitch === 10;
}

function whiteKeyPosition(midi) {
  let whites = 0;
  let black = false;
  for (let m = 21; m <= midi; m++) {
    const pitch = m % 12;
    black = pitch === 1 || pitch === 3 || pitch === 6 || pitch === 8 || pitch === 10;
    if (!black) whites++;
  }
  return black ? whites : whites - 0.5;
}

// 四项坐姿视觉校准数学模型：
// c(k) = L_piecewise(x_k) + J_solder(k) + beta_bw * b_k * (x_k - x_C4)/26 + delta_k
export function buildFourTermCalibration({
  checkpointShifts = {},
  solderSplitMidi = null,
  solderJumpLeds = null,
  blackDepthBeta = null,
  residuals = {},
  baseConfig = null,
  highFirst = true,
} = {}) {
  const base = resolveBaseConfig(baseConfig, highFirst);
  const resolvedSplitMidi = (solderSplitMidi !== null && solderSplitMidi !== undefined &&
    Number.isInteger(Number(solderSplitMidi)) && Number(solderSplitMidi) >= 22 && Number(solderSplitMidi) <= 108)
    ? Number(solderSplitMidi)
    : defaultSolderSplitMidi(highFirst);
  const beforeMidi = resolvedSplitMidi - 1;
  const shiftC4 = Number(checkpointShifts[60] ?? 0);
  const shiftBefore = Number(checkpointShifts[beforeMidi] ?? shiftC4);
  const shiftAfter = Number(checkpointShifts[resolvedSplitMidi] ?? shiftBefore);
  const effectiveSolderJump = solderJumpLeds !== null && Number.isFinite(Number(solderJumpLeds))
    ? Number(solderJumpLeds)
    : (shiftAfter - shiftBefore);

  const extraMidis = [48, 72].filter(m => Object.prototype.hasOwnProperty.call(checkpointShifts, m) &&
    Number.isFinite(Number(checkpointShifts[m])));
  const anchorMidis = [...new Set([21, 36, 60, 84, 108, ...extraMidis])].sort((a, b) => a - b);
  const anchorXs = anchorMidis.map(whiteKeyPosition);
  const xC4 = whiteKeyPosition(60);

  const anchorTargets = anchorMidis.map(midi => {
    const rawShift = Number(checkpointShifts[midi] ?? (midi === 60 ? shiftBefore : 0));
    const solderPart = midi >= resolvedSplitMidi ? effectiveSolderJump : 0;
    return base.anchorCentres[midi - 21] + (rawShift - solderPart);
  });

  function interpolatePiecewise(x) {
    let seg = 0;
    while (seg + 2 < anchorXs.length && x > anchorXs[seg + 1]) {
      seg++;
    }
    const x0 = anchorXs[seg];
    const x1 = anchorXs[seg + 1];
    const t = x1 === x0 ? 0 : (x - x0) / (x1 - x0);
    return anchorTargets[seg] + t * (anchorTargets[seg + 1] - anchorTargets[seg]);
  }

  let effectiveBeta = 0;
  const betaProbeMidi = Object.prototype.hasOwnProperty.call(checkpointShifts, 90) && Number.isFinite(Number(checkpointShifts[90]))
    ? 90
    : (Object.prototype.hasOwnProperty.call(checkpointShifts, 78) && Number.isFinite(Number(checkpointShifts[78])) ? 78 : null);
  if (blackDepthBeta !== null && Number.isFinite(Number(blackDepthBeta))) {
    effectiveBeta = Number(blackDepthBeta);
  } else if (betaProbeMidi !== null) {
    const xProbe = whiteKeyPosition(betaProbeMidi);
    const whitePred = interpolatePiecewise(xProbe) + (betaProbeMidi >= resolvedSplitMidi ? effectiveSolderJump : 0);
    const actualTarget = base.anchorCentres[betaProbeMidi - 21] + Number(checkpointShifts[betaProbeMidi]);
    const scale = (xProbe - xC4) / 26;
    if (Math.abs(scale) > 1e-6) {
      effectiveBeta = (actualTarget - whitePred) / scale;
    }
  }

  const desired = [];
  for (let i = 0; i < 88; i++) {
    const midi = i + 21;
    const x = whiteKeyPosition(midi);
    const existing = Array.isArray(base.offsets) ? (base.offsets[i] ?? 0) : (base.offsets?.[midi] ?? 0);
    const piecewise = interpolatePiecewise(x);
    const solderTerm = midi >= resolvedSplitMidi ? effectiveSolderJump : 0;
    const bwTerm = isBlackMidi(midi) ? effectiveBeta * ((x - xC4) / 26) : 0;
    const residualTerm = Number(residuals[midi] ?? 0);
    desired.push(piecewise + solderTerm + bwTerm + residualTerm + existing);
  }

  const stabilised = stabiliseCentres(desired, base.direction);
  const offsets = {};
  for (let i = 0; i < 88; i++) {
    const delta = Math.round((stabilised[i] - base.anchorCentres[i]) * 10000) / 10000;
    if (Math.abs(delta) > 0) offsets[i + 21] = delta;
  }
  const draft = {
    anchors: base.anchors,
    width: base.width,
    offsets,
    fourTermMeta: {
      solderSplitMidi: resolvedSplitMidi,
      solderJumpLeds: Math.round(effectiveSolderJump * 1000) / 1000,
      blackDepthBeta: Math.round(effectiveBeta * 1000) / 1000,
      centres: stabilised.map(v => Math.round(v * 100) / 100),
    },
  };
  calibratedCentres({anchors: draft.anchors, width: draft.width, offsets: draft.offsets});
  return draft;
}

export function recomputeWizardDraft(wizard) {
  if (!wizard) return null;
  wizard.draft = buildFourTermCalibration({
    checkpointShifts: wizard.shifts || {},
    solderSplitMidi: wizard.solderSplitMidi ?? null,
    residuals: wizard.residuals || {},
    baseConfig: wizard.baseConfig,
    highFirst: wizard.highFirst,
  });
  return wizard.draft;
}

export function createLookJogWizard({highFirst = true, baseConfig = null, width = null, solderSplitMidi = null} = {}) {
  const base = resolveBaseConfig(baseConfig, highFirst);
  const resolvedWidth = (width === 4 || (width !== 3 && base.width === 4)) ? 4 : 3;
  const customSolderSplit = solderSplitMidi !== null && solderSplitMidi !== undefined &&
    Number.isInteger(Number(solderSplitMidi)) && Number(solderSplitMidi) >= 22 && Number(solderSplitMidi) <= 108;
  const splitMidi = customSolderSplit ? Number(solderSplitMidi) : defaultSolderSplitMidi(highFirst);
  const checkpoints = buildLookJogCheckpoints(splitMidi);
  const shifts = {};
  const locked = {};
  for (const cp of checkpoints) {
    shifts[cp.midi] = 0;
    locked[cp.midi] = false;
  }
  const wizard = {
    active: true,
    stepIndex: 0,
    selectedKey: 60,
    highFirst,
    width: resolvedWidth,
    direction: base.direction,
    solderSplitMidi: splitMidi,
    customSolderSplit,
    checkpoints,
    baseConfig: {anchors: base.anchors, width: resolvedWidth, offsets: {}},
    shifts,
    locked,
    residuals: {},
    draft: null,
  };
  recomputeWizardDraft(wizard);
  return wizard;
}

export function selectWizardCheckpoint(wizard, index) {
  const cps = wizard?.checkpoints || LOOK_JOG_CHECKPOINTS;
  if (!wizard || index < 0 || index >= cps.length) return wizard;
  wizard.stepIndex = index;
  wizard.selectedKey = cps[index].midi;
  return wizard;
}

export function selectWizardKey(wizard, midi) {
  if (!wizard) return wizard;
  const note = Number(midi);
  if (Number.isInteger(note) && note >= 21 && note <= 108) {
    wizard.selectedKey = note;
  }
  return wizard;
}

export function jogWizard(wizard, userMoveSide, customStep = null) {
  if (!wizard || !wizard.active) return wizard;
  const cps = wizard.checkpoints || LOOK_JOG_CHECKPOINTS;
  const cp = cps[wizard.stepIndex];
  if (!cp) return wizard;
  const step = customStep !== null && Number.isFinite(customStep) && customStep > 0
    ? customStep : cp.defaultStep;
  const delta = userMoveSide === 'right'
    ? ledIndexStep('left', wizard.direction, step)
    : userMoveSide === 'left'
      ? ledIndexStep('right', wizard.direction, step)
      : 0;
  wizard.shifts[cp.midi] = Math.round(((wizard.shifts[cp.midi] ?? 0) + delta) * 10000) / 10000;
  const beforeMidi = (wizard.solderSplitMidi ?? defaultSolderSplitMidi(wizard.highFirst)) - 1;
  const afterMidi = beforeMidi + 1;
  if (cp.midi === 60) {
    for (const other of cps) {
      if (other.midi !== 60 && !wizard.locked[other.midi]) {
        wizard.shifts[other.midi] = wizard.shifts[60];
      }
    }
  } else if (cp.midi === beforeMidi && !wizard.locked[afterMidi]) {
    wizard.shifts[afterMidi] = wizard.shifts[beforeMidi];
  }
  recomputeWizardDraft(wizard);
  return wizard;
}

export function jogWizardKeyResidual(wizard, midi, userMoveSide, customStep = 0.25) {
  if (!wizard) return wizard;
  const note = Number(midi);
  if (!Number.isInteger(note) || note < 21 || note > 108) throw new Error('invalid_note_offset');
  const step = Number(customStep);
  if (!Number.isFinite(step) || step <= 0) throw new Error('invalid_step');
  const delta = userMoveSide === 'right'
    ? ledIndexStep('left', wizard.direction, step)
    : userMoveSide === 'left'
      ? ledIndexStep('right', wizard.direction, step)
      : 0;
  if (!wizard.residuals || typeof wizard.residuals !== 'object') wizard.residuals = {};
  const prevResiduals = {...wizard.residuals};
  const prevSelected = wizard.selectedKey;
  const prev = Number(wizard.residuals[note] ?? 0);
  const clamped = Math.max(-8, Math.min(8, Math.round((prev + delta) * 10000) / 10000));
  if (Math.abs(clamped) < 1e-6) delete wizard.residuals[note];
  else wizard.residuals[note] = clamped;
  wizard.selectedKey = note;
  try {
    recomputeWizardDraft(wizard);
  } catch (err) {
    wizard.residuals = prevResiduals;
    wizard.selectedKey = prevSelected;
    throw err;
  }
  return wizard;
}

export function resetWizardKeyResidual(wizard, midi = null) {
  if (!wizard) return wizard;
  if (!wizard.residuals || typeof wizard.residuals !== 'object') wizard.residuals = {};
  const prevResiduals = {...wizard.residuals};
  const prevSelected = wizard.selectedKey;
  if (midi === null || midi === undefined) {
    wizard.residuals = {};
  } else {
    const note = Number(midi);
    if (Number.isInteger(note) && note >= 21 && note <= 108) {
      delete wizard.residuals[note];
      wizard.selectedKey = note;
    }
  }
  try {
    recomputeWizardDraft(wizard);
  } catch (err) {
    wizard.residuals = prevResiduals;
    wizard.selectedKey = prevSelected;
    throw err;
  }
  return wizard;
}

export function setWizardGeometry(wizard, {highFirst, width, solderSplitMidi} = {}) {
  if (!wizard) return wizard;
  const prev = {
    highFirst: wizard.highFirst,
    width: wizard.width,
    direction: wizard.direction,
    baseConfig: wizard.baseConfig,
    solderSplitMidi: wizard.solderSplitMidi,
    customSolderSplit: wizard.customSolderSplit,
    checkpoints: wizard.checkpoints,
    shifts: {...(wizard.shifts || {})},
    locked: {...(wizard.locked || {})},
    residuals: {...(wizard.residuals || {})},
  };
  const nextHighFirst = typeof highFirst === 'boolean' ? highFirst : wizard.highFirst;
  const nextWidth = width === 4 ? 4 : width === 3 ? 3 : wizard.width;
  const flipped = nextHighFirst !== wizard.highFirst;
  const base = resolveBaseConfig(flipped ? null : wizard.baseConfig, nextHighFirst);
  const explicitSplit = solderSplitMidi !== undefined && solderSplitMidi !== null &&
    Number.isInteger(Number(solderSplitMidi)) && Number(solderSplitMidi) >= 22 && Number(solderSplitMidi) <= 108;
  const nextCustomSplit = explicitSplit ? true : (solderSplitMidi === null ? false : Boolean(wizard.customSolderSplit));
  const nextSplitMidi = explicitSplit
    ? Number(solderSplitMidi)
    : nextCustomSplit
      ? wizard.solderSplitMidi
      : defaultSolderSplitMidi(nextHighFirst);

  if (flipped) {
    const negatedShifts = {};
    for (const [k, v] of Object.entries(wizard.shifts || {})) {
      const n = Number(v);
      negatedShifts[k] = (!Number.isFinite(n) || Math.abs(n) < 1e-9) ? 0 : -n;
    }
    const negatedResiduals = {};
    for (const [k, v] of Object.entries(wizard.residuals || {})) {
      const n = Number(v);
      if (Number.isFinite(n) && Math.abs(n) >= 1e-6) negatedResiduals[k] = -n;
    }
    wizard.shifts = negatedShifts;
    wizard.residuals = negatedResiduals;
  }

  const nextCheckpoints = buildLookJogCheckpoints(nextSplitMidi);
  const baseShift = Number(wizard.shifts?.[60] ?? 0);
  for (const cp of nextCheckpoints) {
    if (!Object.prototype.hasOwnProperty.call(wizard.shifts, cp.midi)) {
      wizard.shifts[cp.midi] = baseShift;
    }
    if (!Object.prototype.hasOwnProperty.call(wizard.locked, cp.midi)) {
      wizard.locked[cp.midi] = false;
    }
  }

  wizard.highFirst = nextHighFirst;
  wizard.width = nextWidth;
  wizard.direction = base.direction;
  wizard.solderSplitMidi = nextSplitMidi;
  wizard.customSolderSplit = nextCustomSplit;
  wizard.checkpoints = nextCheckpoints;
  wizard.baseConfig = {anchors: base.anchors, width: nextWidth, offsets: {}};
  try {
    recomputeWizardDraft(wizard);
  } catch (err) {
    wizard.highFirst = prev.highFirst;
    wizard.width = prev.width;
    wizard.direction = prev.direction;
    wizard.baseConfig = prev.baseConfig;
    wizard.solderSplitMidi = prev.solderSplitMidi;
    wizard.customSolderSplit = prev.customSolderSplit;
    wizard.checkpoints = prev.checkpoints;
    wizard.shifts = prev.shifts;
    wizard.locked = prev.locked;
    wizard.residuals = prev.residuals;
    throw err;
  }
  return wizard;
}

export function lockWizardCheckpoint(wizard) {
  if (!wizard || !wizard.active) return {done: true, checkpoint: null};
  const cps = wizard.checkpoints || LOOK_JOG_CHECKPOINTS;
  const cp = cps[wizard.stepIndex];
  if (cp) wizard.locked[cp.midi] = true;
  if (wizard.stepIndex + 1 < cps.length) {
    wizard.stepIndex += 1;
    wizard.selectedKey = cps[wizard.stepIndex].midi;
    return {done: false, checkpoint: cps[wizard.stepIndex]};
  }
  return {done: true, checkpoint: cp};
}
