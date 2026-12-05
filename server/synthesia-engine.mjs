// Synthesia 级 60fps HTML5 Canvas 瀑布流、互动跟弹评分与双人同台（四手联弹 / PK）引擎。
// 纯前端 ES Module，零外部依赖；同时兼容浏览器 Canvas 渲染与 Node 单元测试。

const NOTE_NAMES = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
const SOLFEGE = ['Do', '♯Do', 'Re', '♯Re', 'Mi', 'Fa', '♯Fa', 'Sol', '♯Sol', 'La', '♯La', 'Si'];
const BLACK_SEMITONES = new Set([1, 3, 6, 8, 10]);

export const PLAY_MODES = Object.freeze({
  SINGLE: 'single',
  DUET_COOP: 'duet_coop',
  DUET_PK: 'duet_pk',
});

export const PRACTICE_MODES = Object.freeze({
  PREVIEW: 'preview',
  WAIT: 'wait',
  RHYTHM: 'rhythm',
});

export const HAND_FILTERS = Object.freeze({
  BOTH: 'both',
  RIGHT: 'right',
  LEFT: 'left',
});

export const DEFAULT_SPLIT_NOTE = 60; // C4 中央C
export const PERFECT_WINDOW_S = 0.060;
export const GOOD_WINDOW_S = 0.140;
export const MISS_AFTER_S = 0.165;
export const STEP_CHORD_TOLERANCE_S = 0.045;

export function isBlackKey(midi) {
  return BLACK_SEMITONES.has(((midi % 12) + 12) % 12);
}

export function midiNoteLabel(midi, mode = 'pitch') {
  if (!Number.isInteger(midi) || midi < 21 || midi > 108) return '';
  const semi = ((midi % 12) + 12) % 12;
  const octave = Math.floor(midi / 12) - 1;
  if (mode === 'solfege') return `${SOLFEGE[semi]}${octave}`;
  return `${NOTE_NAMES[semi]}${octave}`;
}

// 计算 88 键标准几何（与 music-timeline.mjs 的 keyboardLayout 像素级 1:1 对齐，0 偏移）。
export function buildKeyboardLayout(width = 1040) {
  const whiteCount = 52;
  const whiteWidth = width / whiteCount;
  const blackWidth = whiteWidth * 0.62;
  const keys = [];
  const byMidi = new Map();
  let whiteIndex = 0;

  for (let midi = 21; midi <= 108; midi++) {
    const semi = midi % 12;
    const black = BLACK_SEMITONES.has(semi);
    let x, w, centre;
    if (!black) {
      x = whiteIndex * whiteWidth;
      w = whiteWidth;
      centre = x + w / 2;
      whiteIndex++;
    } else {
      x = (whiteIndex - 0.31) * whiteWidth;
      w = blackWidth;
      centre = x + w / 2;
    }
    const item = {
      midi,
      black,
      semi,
      octave: Math.floor(midi / 12) - 1,
      isC: semi === 0,
      isF: semi === 5,
      x,
      width: w,
      centre,
      label: midiNoteLabel(midi, 'pitch'),
      solfege: midiNoteLabel(midi, 'solfege'),
    };
    keys.push(item);
    byMidi.set(midi, item);
  }
  return {width, whiteCount, whiteWidth, blackWidth, keys, byMidi};
}

// 色彩主题：区分单人左/右手、双人 1P(琥珀金) / 2P(电光青)，以及白键/黑键的立体层次。
export function barPalette(note) {
  const black = isBlackKey(note.pitch);
  if (note.playMode === PLAY_MODES.DUET_COOP || note.playMode === PLAY_MODES.DUET_PK) {
    if (note.player === 1) {
      return black
        ? {fill: '#d97706', top: '#fde68a', border: '#92400e', glow: 'rgba(245,158,11,0.55)', text: '#fffbeb', badge: '1P'}
        : {fill: '#f59e0b', top: '#fef3c7', border: '#b45309', glow: 'rgba(251,191,36,0.55)', text: '#1c1917', badge: '1P'};
    }
    return black
      ? {fill: '#8b5cf6', top: '#ddd6fe', border: '#5b21b6', glow: 'rgba(139,92,246,0.55)', text: '#f5f3ff', badge: '2P'}
      : {fill: '#06b6d4', top: '#cffafe', border: '#0e7490', glow: 'rgba(34,211,238,0.55)', text: '#083344', badge: '2P'};
  }
  // 单人模式：左手宝石蓝，右手翡翠绿
  if (note.hand === 'left') {
    return black
      ? {fill: '#2563eb', top: '#bfdbfe', border: '#1e40af', glow: 'rgba(59,130,246,0.55)', text: '#eff6ff', badge: 'L'}
      : {fill: '#3b82f6', top: '#dbeafe', border: '#1d4ed8', glow: 'rgba(96,165,250,0.55)', text: '#0f172a', badge: 'L'};
  }
  return black
    ? {fill: '#059669', top: '#a7f3d0', border: '#065f46', glow: 'rgba(16,185,129,0.55)', text: '#ecfdf5', badge: 'R'}
    : {fill: '#10b981', top: '#d1fae5', border: '#047857', glow: 'rgba(52,211,153,0.55)', text: '#064e3b', badge: 'R'};
}

function foldPitchToZone(pitch, minMidi, maxMidi) {
  let p = pitch;
  while (p < minMidi) p += 12;
  while (p > maxMidi) p -= 12;
  return Math.max(21, Math.min(108, p));
}

// 智能识别多轨/多通道 MIDI 的左右手音轨（如 Track 1 右手高音谱表、Track 2 左手低音谱表）。
export function inferTrackHands(rawNotes = [], splitNote = DEFAULT_SPLIT_NOTE) {
  const byTrack = new Map();
  for (const n of rawNotes) {
    if (!n || !Number.isInteger(n.pitch)) continue;
    const key = `${n.track_id ?? 0}:${n.channel ?? 0}`;
    if (!byTrack.has(key)) byTrack.set(key, []);
    byTrack.get(key).push(n.pitch);
  }
  if (byTrack.size < 2) return new Map();
  const entries = [...byTrack.entries()].map(([key, pitches]) => {
    const sorted = [...pitches].sort((a, b) => a - b);
    const median = sorted[Math.floor(sorted.length / 2)];
    return {key, median, count: pitches.length};
  }).sort((a, b) => a.median - b.median);
  // 若高低音轨中位音高相差 >= 5 个半音，则低音轨判为左手(left)，高音轨判为右手(right)
  if (entries.at(-1).median - entries[0].median < 5) return new Map();
  const map = new Map();
  const midPoint = (entries[0].median + entries.at(-1).median) / 2;
  for (const item of entries) {
    map.set(item.key, item.median < midPoint ? 'left' : 'right');
  }
  return map;
}

// 按单人 / 双人四手联弹 / 双人同曲PK 投影曲谱音符。
export function projectNotesForPlayMode(rawNotes = [], {
  playMode = PLAY_MODES.SINGLE,
  splitNote = DEFAULT_SPLIT_NOTE,
} = {}) {
  const split = Number.isInteger(splitNote) ? Math.max(36, Math.min(84, splitNote)) : DEFAULT_SPLIT_NOTE;
  const valid = (rawNotes || []).filter(n =>
    n && Number.isInteger(n.pitch) && n.pitch >= 21 && n.pitch <= 108 &&
    Number.isFinite(n.start) && Number.isFinite(n.end) && n.end >= n.start
  );
  const trackHandMap = inferTrackHands(valid, split);

  if (playMode === PLAY_MODES.DUET_PK) {
    // 双人同曲PK：提取主干音符，分别映射到左区 1P (C2..B4, 36..71) 与右区 2P (C4..B6, 60..95)
    // 让两位玩家在同一台 88 键琴的左、右半场同时弹奏同曲并实时比拼得分。
    const p1Low = 33;
    const p1High = Math.max(48, split - 1);
    const p2Low = split;
    const p2High = Math.min(96, split + 27);
    const projected = [];
    const seen = new Set();
    valid.forEach((n, idx) => {
      const p1Pitch = foldPitchToZone(n.pitch, p1Low, p1High);
      const p2Pitch = foldPitchToZone(n.pitch, p2Low, p2High);
      const k1 = `1:${p1Pitch}:${Math.round(n.start * 100)}`;
      const k2 = `2:${p2Pitch}:${Math.round(n.start * 100)}`;
      if (!seen.has(k1)) {
        seen.add(k1);
        projected.push({
          ...n,
          id: `pk1-${idx}`,
          pitch: p1Pitch,
          originalPitch: n.pitch,
          player: 1,
          hand: 'left',
          playMode,
        });
      }
      if (!seen.has(k2)) {
        seen.add(k2);
        projected.push({
          ...n,
          id: `pk2-${idx}`,
          pitch: p2Pitch,
          originalPitch: n.pitch,
          player: 2,
          hand: 'right',
          playMode,
        });
      }
    });
    return projected.sort((a, b) => a.start - b.start || a.pitch - b.pitch);
  }

  return valid.map((n, idx) => {
    const trackKey = `${n.track_id ?? 0}:${n.channel ?? 0}`;
    const trackHand = trackHandMap.get(trackKey);
    const inferredHand = n.hand === 'left' || n.hand === 'right'
      ? n.hand
      : trackHand || (n.pitch < split ? 'left' : 'right');
    const player = playMode === PLAY_MODES.DUET_COOP
      ? (n.pitch < split ? 1 : 2)
      : 1;
    return {
      ...n,
      id: n.id ?? `n-${idx}`,
      hand: inferredHand,
      player,
      playMode,
    };
  }).sort((a, b) => a.start - b.start || a.pitch - b.pitch);
}

// 聚合和弦步（用于跟弹等待模式 & 双人同步率判定）。
export function buildPracticeSteps(projectedNotes = [], toleranceS = STEP_CHORD_TOLERANCE_S) {
  const steps = [];
  for (const note of projectedNotes) {
    const last = steps[steps.length - 1];
    if (last && Math.abs(note.start - last.time) <= toleranceS) {
      last.notes.push(note);
      if (!last.pitches.includes(note.pitch)) last.pitches.push(note.pitch);
      if (note.player === 2) {
        if (!last.p2Pitches.includes(note.pitch)) last.p2Pitches.push(note.pitch);
      } else if (!last.p1Pitches.includes(note.pitch)) {
        last.p1Pitches.push(note.pitch);
      }
      last.end = Math.max(last.end, note.end);
    } else {
      steps.push({
        index: steps.length,
        time: note.start,
        end: note.end,
        notes: [note],
        pitches: [note.pitch],
        p1Pitches: note.player === 2 ? [] : [note.pitch],
        p2Pitches: note.player === 2 ? [note.pitch] : [],
        completed: false,
        p1HitAt: null,
        p2HitAt: null,
      });
    }
  }
  return steps;
}

function emptyPlayerStats() {
  return {perfect: 0, good: 0, miss: 0, combo: 0, maxCombo: 0, score: 0};
}

function formatStats(raw) {
  const judged = raw.perfect + raw.good + raw.miss;
  const weighted = raw.perfect + raw.good * 0.65;
  const accuracy = judged > 0 ? Math.round((weighted / judged) * 100) : 100;
  const grade = judged === 0 ? '—' : accuracy >= 95 ? 'S' : accuracy >= 85 ? 'A' : accuracy >= 70 ? 'B' : 'C';
  return {...raw, judged, accuracy, grade};
}

// 互动跟弹与双人计分状态机（支持单人模式左右手分练：未选中的那只手自动作为伴奏放行，不阻塞跟弹等待）。
export function createPracticeScorer(projectedNotes = [], {
  playMode = PLAY_MODES.SINGLE,
  splitNote = DEFAULT_SPLIT_NOTE,
  handFilter = HAND_FILTERS.BOTH,
} = {}) {
  const activeNotes = (playMode === PLAY_MODES.SINGLE && (handFilter === HAND_FILTERS.RIGHT || handFilter === HAND_FILTERS.LEFT))
    ? projectedNotes.filter(n => n.hand === handFilter)
    : projectedNotes;
  const activeSource = activeNotes.length > 0 ? activeNotes : projectedNotes;
  const steps = buildPracticeSteps(activeSource);
  const activeNoteIds = new Set(activeSource.map(n => n.id));
  const noteIdToStepIdx = new Map();
  steps.forEach((s, idx) => {
    for (const n of s.notes) noteIdToStepIdx.set(n.id, idx);
  });
  let cachedPtgRangeKey = '';
  let cachedRangePtg = [];
  let cachedFullPtg = null;

  function buildPtgGroups(aUs, bUs) {
    const byStartUs = new Map();
    for (const n of activeSource) {
      const startUs = Math.round(n.start * 1_000_000);
      if (startUs < aUs || startUs >= bUs) continue;
      let grp = byStartUs.get(startUs);
      if (!grp) {
        grp = {startUs, pitches: [], stepIdx: noteIdToStepIdx.get(n.id) ?? 0};
        byStartUs.set(startUs, grp);
      } else {
        const sIdx = noteIdToStepIdx.get(n.id);
        if (sIdx !== undefined && sIdx < grp.stepIdx) grp.stepIdx = sIdx;
      }
      if (!grp.pitches.includes(n.pitch)) grp.pitches.push(n.pitch);
    }
    const groups = [...byStartUs.values()].sort((a, b) => a.startUs - b.startUs);
    for (const g of groups) g.pitches.sort((a, b) => a - b);
    return groups;
  }
  const noteStates = new Map(); // id -> 'pending' | 'perfect' | 'good' | 'miss'
  let p1 = emptyPlayerStats();
  let p2 = emptyPlayerStats();
  let currentStepIdx = 0;
  let syncedSteps = 0;
  let dualStepTotal = 0;
  let lastEffects = [];

  function reset() {
    noteStates.clear();
    for (const n of projectedNotes) noteStates.set(n.id, 'pending');
    for (const s of steps) {
      s.completed = false;
      s.p1HitAt = null;
      s.p2HitAt = null;
    }
    p1 = emptyPlayerStats();
    p2 = emptyPlayerStats();
    currentStepIdx = 0;
    syncedSteps = 0;
    dualStepTotal = 0;
    lastEffects = [];
  }

  reset();

  function recordHit(player, kind, pitch, nowSec) {
    const target = player === 2 ? p2 : p1;
    if (kind === 'perfect') {
      target.perfect++;
      target.combo++;
      target.maxCombo = Math.max(target.maxCombo, target.combo);
      target.score += 100 + Math.min(50, target.combo * 2);
    } else if (kind === 'good') {
      target.good++;
      target.combo++;
      target.maxCombo = Math.max(target.maxCombo, target.combo);
      target.score += 65 + Math.min(30, target.combo);
    } else {
      target.miss++;
      target.combo = 0;
    }
    if (kind !== 'miss' && Number.isInteger(pitch)) {
      lastEffects.push({pitch, player, kind, at: nowSec});
      if (lastEffects.length > 48) lastEffects.shift();
    }
  }

  // 跟弹等待模式（按对当前和弦才放行瀑布流）。
  function checkWaitStep(nowSec, heldSet = new Set()) {
    while (currentStepIdx < steps.length && steps[currentStepIdx].completed) {
      currentStepIdx++;
    }
    if (currentStepIdx >= steps.length) {
      return {
        paused: false,
        finished: true,
        stepIndex: steps.length,
        totalSteps: steps.length,
        targetNotes: [],
        missingNotes: [],
        p1Targets: [],
        p2Targets: [],
      };
    }
    const step = steps[currentStepIdx];
    if (nowSec + 0.008 < step.time) {
      return {
        paused: false,
        finished: false,
        stepIndex: currentStepIdx,
        totalSteps: steps.length,
        targetNotes: step.pitches,
        missingNotes: step.pitches.filter(p => !heldSet.has(p)),
        p1Targets: step.p1Pitches,
        p2Targets: step.p2Pitches,
      };
    }

    const p1Done = step.p1Pitches.every(p => heldSet.has(p));
    const p2Done = step.p2Pitches.every(p => heldSet.has(p));
    if (p1Done && step.p1Pitches.length && step.p1HitAt === null) step.p1HitAt = nowSec;
    if (p2Done && step.p2Pitches.length && step.p2HitAt === null) step.p2HitAt = nowSec;

    if (p1Done && p2Done) {
      step.completed = true;
      for (const n of step.notes) {
        if (noteStates.get(n.id) === 'pending') {
          noteStates.set(n.id, 'perfect');
          recordHit(n.player, 'perfect', n.pitch, nowSec);
        }
      }
      if (step.p1Pitches.length && step.p2Pitches.length) {
        dualStepTotal++;
        if (Math.abs((step.p1HitAt ?? nowSec) - (step.p2HitAt ?? nowSec)) <= 0.18) {
          syncedSteps++;
        }
      }
      currentStepIdx++;
      return {
        paused: false,
        stepCompleted: true,
        finished: currentStepIdx >= steps.length,
        stepIndex: currentStepIdx,
        totalSteps: steps.length,
        targetNotes: steps[currentStepIdx]?.pitches ?? [],
        missingNotes: [],
        p1Targets: steps[currentStepIdx]?.p1Pitches ?? [],
        p2Targets: steps[currentStepIdx]?.p2Pitches ?? [],
      };
    }

    return {
      paused: true,
      pauseTime: step.time,
      finished: false,
      stepIndex: currentStepIdx,
      totalSteps: steps.length,
      targetNotes: step.pitches,
      missingNotes: step.pitches.filter(p => !heldSet.has(p)),
      p1Targets: step.p1Pitches,
      p2Targets: step.p2Pitches,
    };
  }

  // 节奏挑战模式（连续滚动，按 Perfect / Good / Miss 实时计分；伴奏手音符自动通过不计 Miss）。
  function evaluateRhythm(nowSec, heldSet = new Set(), newlyPressed = []) {
    const activePitches = new Set([...heldSet, ...newlyPressed]);
    for (const note of projectedNotes) {
      const state = noteStates.get(note.id);
      if (state !== 'pending') continue;
      if (!activeNoteIds.has(note.id)) {
        if (nowSec >= note.start) noteStates.set(note.id, 'perfect');
        continue;
      }
      const delta = nowSec - note.start;
      if (delta < -GOOD_WINDOW_S) break;
      if (activePitches.has(note.pitch) && Math.abs(delta) <= GOOD_WINDOW_S) {
        const kind = Math.abs(delta) <= PERFECT_WINDOW_S ? 'perfect' : 'good';
        noteStates.set(note.id, kind);
        recordHit(note.player, kind, note.pitch, nowSec);
      } else if (delta > MISS_AFTER_S) {
        noteStates.set(note.id, 'miss');
        recordHit(note.player, 'miss', note.pitch, nowSec);
      }
    }
    // 同步推进当前步索引供 HUD 显示
    while (currentStepIdx < steps.length && steps[currentStepIdx].time <= nowSec) {
      const step = steps[currentStepIdx];
      if (!step.completed) {
        step.completed = true;
        if (step.p1Pitches.length && step.p2Pitches.length) {
          dualStepTotal++;
          const p1Hit = step.notes.filter(n => n.player === 1).every(n => noteStates.get(n.id) !== 'miss' && noteStates.get(n.id) !== 'pending');
          const p2Hit = step.notes.filter(n => n.player === 2).every(n => noteStates.get(n.id) !== 'miss' && noteStates.get(n.id) !== 'pending');
          if (p1Hit && p2Hit) syncedSteps++;
        }
      }
      currentStepIdx++;
    }
  }

  function seekTo(timeSec) {
    reset();
    for (const note of projectedNotes) {
      if (note.end < timeSec - 0.02) noteStates.set(note.id, 'perfect');
    }
    steps.forEach((s, idx) => {
      if (s.time < timeSec - 0.02) {
        s.completed = true;
        currentStepIdx = idx + 1;
      }
    });
  }

  function summary() {
    const s1 = formatStats(p1);
    const s2 = formatStats(p2);
    const totalRaw = {
      perfect: p1.perfect + p2.perfect,
      good: p1.good + p2.good,
      miss: p1.miss + p2.miss,
      combo: p1.combo + p2.combo,
      maxCombo: Math.max(p1.maxCombo, p2.maxCombo, p1.combo + p2.combo),
      score: p1.score + p2.score,
    };
    const total = formatStats(totalRaw);
    const duetSyncRate = dualStepTotal > 0 ? Math.round((syncedSteps / dualStepTotal) * 100) : 100;
    return {
      playMode,
      splitNote,
      p1: s1,
      p2: s2,
      total,
      duetSyncRate,
      stepIndex: Math.min(currentStepIdx, steps.length),
      totalSteps: steps.length,
      effects: lastEffects.slice(-24),
      noteState: id => noteStates.get(id) || 'pending',
    };
  }

  function syncHardwareFollow(follow, nowSec, {rangeA = 0, rangeB = Infinity} = {}) {
    if (!follow || !Number.isFinite(follow.total) || follow.total <= 0) return null;
    const rangeStepIndices = [];
    for (let i = 0; i < steps.length; i++) {
      if (steps[i].time >= rangeA - 1e-6 && steps[i].time < rangeB + 1e-6) {
        rangeStepIndices.push(i);
      }
    }
    if (rangeStepIndices.length === 0) return null;
    const endExclusive = rangeStepIndices[rangeStepIndices.length - 1] + 1;

    if (follow.index >= follow.total) {
      let stepCompleted = false;
      while (currentStepIdx < endExclusive) {
        const s = steps[currentStepIdx];
        if (!s.completed) {
          s.completed = true;
          stepCompleted = true;
          for (const n of s.notes) {
            if (noteStates.get(n.id) === 'pending') {
              noteStates.set(n.id, 'perfect');
              recordHit(n.player, 'perfect', n.pitch, nowSec);
            }
          }
        }
        currentStepIdx++;
      }
      return {
        paused: false,
        stepCompleted,
        finished: true,
        stepIndex: currentStepIdx,
        totalSteps: steps.length,
        targetNotes: [],
        pauseTime: steps[endExclusive - 1]?.end ?? nowSec,
      };
    }

    const aUs = Math.max(0, Math.round(rangeA * 1_000_000));
    const bUs = Number.isFinite(rangeB) ? Math.round(rangeB * 1_000_000) : Infinity;
    const ptgKey = `${aUs}:${bUs}`;
    if (ptgKey !== cachedPtgRangeKey) {
      cachedPtgRangeKey = ptgKey;
      cachedRangePtg = buildPtgGroups(aUs, bUs);
    }
    let matchedGroup = null;
    if (cachedRangePtg.length === follow.total) {
      matchedGroup = cachedRangePtg[follow.index] || null;
    } else {
      if (!cachedFullPtg) cachedFullPtg = buildPtgGroups(0, Infinity);
      if (cachedFullPtg.length === follow.total) {
        matchedGroup = cachedFullPtg[follow.index] || null;
      }
    }

    let targetIdx;
    if (matchedGroup) {
      targetIdx = matchedGroup.stepIdx;
    } else if (rangeStepIndices.length === follow.total) {
      targetIdx = rangeStepIndices[follow.index];
    } else {
      const approxPos = Math.min(
        rangeStepIndices.length - 1,
        Math.floor((follow.index / follow.total) * rangeStepIndices.length)
      );
      targetIdx = rangeStepIndices[approxPos];
    }
    targetIdx = Math.max(currentStepIdx, Math.min(endExclusive - 1, targetIdx));

    let stepCompleted = false;
    while (currentStepIdx < targetIdx) {
      const s = steps[currentStepIdx];
      if (!s.completed) {
        s.completed = true;
        stepCompleted = true;
        for (const n of s.notes) {
          if (noteStates.get(n.id) === 'pending') {
            noteStates.set(n.id, 'perfect');
            recordHit(n.player, 'perfect', n.pitch, nowSec);
          }
        }
      }
      currentStepIdx++;
    }
    const step = steps[currentStepIdx];
    const wireNoteCount = Number.isInteger(follow.notes) && follow.notes >= 0 ? follow.notes : null;
    const resolvedTargets = (matchedGroup && matchedGroup.stepIdx === currentStepIdx &&
      (wireNoteCount === null || wireNoteCount === 0 || matchedGroup.pitches.length === wireNoteCount))
      ? matchedGroup.pitches
      : (step?.pitches ?? []);
    return {
      paused: true,
      stepCompleted,
      finished: false,
      stepIndex: currentStepIdx,
      totalSteps: steps.length,
      targetNotes: resolvedTargets,
      pauseTime: step ? step.time : nowSec,
    };
  }

  return {
    steps,
    reset,
    seekTo,
    checkWaitStep,
    syncHardwareFollow,
    evaluateRhythm,
    summary,
  };
}

function drawRoundedRect(ctx, x, y, w, h, r) {
  const radius = Math.max(0, Math.min(r, w / 2, h / 2));
  if (typeof ctx.roundRect === 'function') {
    ctx.beginPath();
    ctx.roundRect(x, y, w, h, radius);
    return;
  }
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + w - radius, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
  ctx.lineTo(x + w, y + h - radius);
  ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
  ctx.lineTo(x + radius, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
  ctx.lineTo(x, y + radius);
  ctx.quadraticCurveTo(x, y, x + radius, y);
  ctx.closePath();
}

// 60fps Synthesia 级 Canvas 瀑布流 + 88键全比例底部键盘绘制器（支持浅色谱纸/深色琴房双主题）。
export function renderSynthesiaFrame(ctx, {
  width = 1040,
  height = 460,
  keyboardHeight = 96,
  layout = buildKeyboardLayout(width),
  notes = [],
  beats = [],
  nowSec = 0,
  zoom = 1,
  labelMode = 'pitch',
  playMode = PLAY_MODES.SINGLE,
  splitNote = DEFAULT_SPLIT_NOTE,
  handFilter = HAND_FILTERS.BOTH,
  heldNotes = new Set(),
  targetNotes = [],
  effects = [],
  loopA = null,
  loopB = null,
  theme = 'light',
} = {}) {
  if (!ctx) return;
  const dark = theme === 'dark';
  const hitLineY = height - keyboardHeight;
  const pxPerSec = 155 * Math.max(0.5, Math.min(3, zoom || 1));
  const visibleSpanS = hitLineY / pxPerSec;
  const targetSet = new Set(targetNotes || []);

  // 1. 琴房背景 + 八度明暗分道
  if (typeof ctx.createLinearGradient === 'function') {
    const bgGrad = ctx.createLinearGradient(0, 0, 0, hitLineY);
    if (dark) {
      bgGrad.addColorStop(0, '#050a14');
      bgGrad.addColorStop(0.65, '#091221');
      bgGrad.addColorStop(1, '#0c192c');
    } else {
      bgGrad.addColorStop(0, '#faf9f5');
      bgGrad.addColorStop(0.65, '#f2f0e8');
      bgGrad.addColorStop(1, '#eae7dc');
    }
    ctx.fillStyle = bgGrad;
  } else {
    ctx.fillStyle = dark ? '#080f1a' : '#f6f4ed';
  }
  ctx.fillRect(0, 0, width, height);
  for (const key of layout.keys) {
    if (key.isC) {
      const octaveIndex = Math.floor(key.midi / 12);
      if (octaveIndex % 2 === 0) {
        ctx.fillStyle = dark ? 'rgba(30, 41, 59, 0.24)' : 'rgba(25, 43, 55, 0.035)';
        ctx.fillRect(Math.round(key.x), 0, Math.round(layout.whiteWidth * 7), hitLineY);
      }
    }
  }

  // 2. 正在按下或引导的目标键垂直氛围光柱（Synthesia 招牌纵向引导光柱）
  if (typeof ctx.createLinearGradient === 'function') {
    for (const midi of heldNotes) {
      const key = layout.byMidi.get(midi);
      if (!key) continue;
      const colGrad = ctx.createLinearGradient(0, Math.max(0, hitLineY - 220), 0, hitLineY);
      colGrad.addColorStop(0, 'rgba(16, 185, 129, 0)');
      colGrad.addColorStop(1, dark ? 'rgba(52, 211, 153, 0.22)' : 'rgba(16, 185, 129, 0.18)');
      ctx.fillStyle = colGrad;
      ctx.fillRect(key.x, Math.max(0, hitLineY - 220), key.width, Math.min(220, hitLineY));
    }
    for (const midi of targetSet) {
      if (heldNotes.has(midi)) continue;
      const key = layout.byMidi.get(midi);
      if (!key) continue;
      const tgtGrad = ctx.createLinearGradient(0, Math.max(0, hitLineY - 140), 0, hitLineY);
      tgtGrad.addColorStop(0, 'rgba(245, 158, 11, 0)');
      tgtGrad.addColorStop(1, dark ? 'rgba(250, 204, 21, 0.14)' : 'rgba(245, 158, 11, 0.18)');
      ctx.fillStyle = tgtGrad;
      ctx.fillRect(key.x, Math.max(0, hitLineY - 140), key.width, Math.min(140, hitLineY));
    }
  }

  // 3. 八度参考竖线（C 亮线，F 暗线）与顶部音区标尺
  for (const key of layout.keys) {
    if (key.isC || key.isF) {
      ctx.fillStyle = dark
        ? (key.isC ? 'rgba(148, 163, 184, 0.24)' : 'rgba(148, 163, 184, 0.08)')
        : (key.isC ? 'rgba(100, 116, 139, 0.24)' : 'rgba(100, 116, 139, 0.09)');
      ctx.fillRect(Math.round(key.x), 0, 1, hitLineY);
      if (key.isC && ctx.fillText) {
        ctx.fillStyle = dark ? 'rgba(203, 213, 225, 0.52)' : 'rgba(71, 85, 105, 0.72)';
        ctx.font = '600 10px system-ui, sans-serif';
        ctx.fillText(key.label, key.x + 4, Math.min(44, Math.max(14, hitLineY - 10)));
      }
    }
  }

  // 4. 真实 BPM 节拍/小节横线（优先使用 beats，无节拍列表时回退固定 0.5s 网格）
  const maxTime = nowSec + visibleSpanS + 0.5;
  if (Array.isArray(beats) && beats.length > 0) {
    for (let i = 0; i < beats.length; i++) {
      const b = beats[i];
      if (b.time < nowSec - 0.1) continue;
      if (b.time > maxTime) break;
      const y = hitLineY - (b.time - nowSec) * pxPerSec;
      if (y < 0 || y > hitLineY) continue;
      ctx.fillStyle = dark
        ? (b.accent ? 'rgba(148, 163, 184, 0.28)' : 'rgba(148, 163, 184, 0.08)')
        : (b.accent ? 'rgba(100, 116, 139, 0.28)' : 'rgba(100, 116, 139, 0.09)');
      ctx.fillRect(0, Math.round(y), width, 1);
      if (b.accent && ctx.fillText && y > 14 && y < hitLineY - 8) {
        const measureNo = Math.floor(i / 4) + 1;
        ctx.fillStyle = dark ? 'rgba(148, 163, 184, 0.58)' : 'rgba(71, 85, 105, 0.75)';
        ctx.font = '700 10px system-ui, sans-serif';
        ctx.fillText(`M${measureNo}`, 6, Math.round(y) - 3);
      }
    }
  } else {
    const firstHalfBeat = Math.max(0, Math.floor(nowSec * 2) / 2);
    for (let t = firstHalfBeat; t <= maxTime; t += 0.5) {
      const y = hitLineY - (t - nowSec) * pxPerSec;
      if (y < 0 || y > hitLineY) continue;
      const isMeasure = Math.abs(t % 2) < 1e-4;
      ctx.fillStyle = dark
        ? (isMeasure ? 'rgba(148, 163, 184, 0.20)' : 'rgba(148, 163, 184, 0.07)')
        : (isMeasure ? 'rgba(100, 116, 139, 0.22)' : 'rgba(100, 116, 139, 0.08)');
      ctx.fillRect(0, Math.round(y), width, 1);
    }
  }

  // 5. AB 循环区间视觉标记线
  for (const [markerTime, color, tag] of [
    [loopA, dark ? '#38bdf8' : '#0369a1', 'A 起点'],
    [loopB, dark ? '#f43f5e' : '#be123c', 'B 终点'],
  ]) {
    if (Number.isFinite(markerTime)) {
      const y = hitLineY - (markerTime - nowSec) * pxPerSec;
      if (y >= 0 && y <= hitLineY) {
        ctx.fillStyle = color;
        ctx.fillRect(0, Math.round(y) - 1, width, 2);
        if (ctx.fillText) {
          ctx.font = '700 11px system-ui, sans-serif';
          ctx.fillText(tag, 8, Math.max(14, y - 4));
        }
      }
    }
  }

  // 6. 双人模式分界线（默认 C4）底层竖线
  const splitKey = layout.byMidi.get(splitNote);
  if ((playMode === PLAY_MODES.DUET_COOP || playMode === PLAY_MODES.DUET_PK) && splitKey) {
    const splitX = Math.round(splitKey.x);
    ctx.fillStyle = dark ? 'rgba(250, 204, 21, 0.78)' : 'rgba(180, 83, 9, 0.85)';
    ctx.fillRect(splitX - 1, 0, 2, height);
  }

  // 7. 立体感渐变音符瀑布条（白键与黑键音符分道绘制，连打留 2px 呼吸缝）
  const activeHitMidis = new Set();
  const minTime = nowSec - 0.15;

  for (const drawBlackPass of [false, true]) {
    for (const note of notes) {
      if (note.end < minTime) continue;
      if (note.start > maxTime) break;
      const key = layout.byMidi.get(note.pitch);
      if (!key || key.black !== drawBlackPass) continue;

      const bottomY = Math.min(hitLineY, hitLineY - (note.start - nowSec) * pxPerSec);
      const rawTopY = hitLineY - (note.end - nowSec) * pxPerSec + 2;
      const barH = Math.max(9, bottomY - rawTopY);
      const topY = Math.max(0, bottomY - barH);
      const stemBias = key.black
        ? 0
        : (key.semi === 0 || key.semi === 5)
          ? -0.08 * layout.whiteWidth
          : (key.semi === 4 || key.semi === 11)
            ? 0.08 * layout.whiteWidth
            : 0;
      const barW = key.black
        ? Math.max(8, layout.whiteWidth * 0.56)
        : Math.max(10, layout.whiteWidth * 0.70);
      const barX = key.centre + stemBias - barW / 2;
      const palette = barPalette(note);
      const isDimmedHand = playMode === PLAY_MODES.SINGLE &&
        (handFilter === HAND_FILTERS.RIGHT || handFilter === HAND_FILTERS.LEFT) &&
        note.hand !== handFilter;
      const isHitting = !isDimmedHand && note.start <= nowSec + 0.03 && note.end >= nowSec - 0.03;
      if (isHitting) activeHitMidis.add(note.pitch);

      const prevAlpha = ctx.globalAlpha;
      if (isDimmedHand) ctx.globalAlpha = 0.26;

      drawRoundedRect(ctx, barX, topY, barW, barH, key.black ? 4 : 6);
      if (typeof ctx.createLinearGradient === 'function') {
        const barGrad = ctx.createLinearGradient(barX, topY, barX, topY + barH);
        barGrad.addColorStop(0, palette.top);
        barGrad.addColorStop(0.18, palette.fill);
        barGrad.addColorStop(1, palette.border);
        ctx.fillStyle = barGrad;
      } else {
        ctx.fillStyle = palette.fill;
      }
      ctx.fill();
      ctx.strokeStyle = isHitting || targetSet.has(note.pitch) ? (dark ? '#ffffff' : '#0f172a') : palette.border;
      ctx.lineWidth = isHitting || targetSet.has(note.pitch) ? 1.8 : 1;
      if (ctx.stroke) ctx.stroke();

      // 顶部高光棱线
      const capH = Math.min(3, barH * 0.25);
      ctx.fillStyle = 'rgba(255, 255, 255, 0.35)';
      ctx.fillRect(barX + 2, topY + 1, Math.max(2, barW - 4), capH);

      if (labelMode !== 'off' && barH >= 19 && ctx.fillText) {
        const text = labelMode === 'solfege'
          ? (key.black ? SOLFEGE[key.semi] : key.solfege)
          : key.label;
        ctx.fillStyle = palette.text;
        ctx.font = key.black ? '700 8.5px system-ui, sans-serif' : '700 10px system-ui, sans-serif';
        const prevAlign = ctx.textAlign;
        ctx.textAlign = 'center';
        ctx.fillText(text, barX + barW / 2, Math.min(bottomY - 5, topY + barH - 5));
        if (prevAlign !== undefined) ctx.textAlign = prevAlign;
      }
      if (isDimmedHand && prevAlpha !== undefined) ctx.globalAlpha = prevAlpha;
    }
  }

  // 7.5 顶部双人分区胶囊徽标
  if ((playMode === PLAY_MODES.DUET_COOP || playMode === PLAY_MODES.DUET_PK) && splitKey && ctx.fillText) {
    const splitX = Math.round(splitKey.x);
    const leftPillX = Math.max(6, splitX - 92);
    const rightPillX = Math.min(width - 90, splitX + 8);
    ctx.fillStyle = 'rgba(15, 23, 42, 0.90)';
    drawRoundedRect(ctx, leftPillX, 8, 84, 22, 6);
    ctx.fill();
    drawRoundedRect(ctx, rightPillX, 8, 84, 22, 6);
    ctx.fill();
    const prevAlign = ctx.textAlign;
    ctx.textAlign = 'center';
    ctx.font = '700 11px system-ui, sans-serif';
    ctx.fillStyle = '#fbbf24';
    ctx.fillText('◀ 1P 左半区', leftPillX + 42, 23);
    ctx.fillStyle = '#22d3ee';
    ctx.fillText('2P 右半区 ▶', rightPillX + 42, 23);
    ctx.textAlign = prevAlign || 'start';
  }

  // 8. 判定线（Hit-Line）霓虹光带、击键光晕与上升粒子
  if (typeof ctx.createLinearGradient === 'function') {
    const bloom = ctx.createLinearGradient(0, hitLineY - 18, 0, hitLineY);
    bloom.addColorStop(0, 'rgba(56, 189, 248, 0)');
    bloom.addColorStop(1, 'rgba(56, 189, 248, 0.16)');
    ctx.fillStyle = bloom;
    ctx.fillRect(0, Math.max(0, hitLineY - 18), width, Math.min(18, hitLineY));
  }
  ctx.fillStyle = 'rgba(56, 189, 248, 0.88)';
  ctx.fillRect(0, hitLineY - 2, width, 2);

  for (const midi of new Set([...activeHitMidis, ...heldNotes, ...targetSet])) {
    const key = layout.byMidi.get(midi);
    if (!key) continue;
    const isPressed = heldNotes.has(midi);
    ctx.fillStyle = isPressed ? 'rgba(52, 211, 153, 0.68)' : 'rgba(250, 204, 21, 0.55)';
    ctx.fillRect(key.x - 1, hitLineY - 9, key.width + 2, 9);
  }

  for (const fx of effects) {
    const age = nowSec - fx.at;
    if (age < 0 || age > 0.5) continue;
    const key = layout.byMidi.get(fx.pitch);
    if (!key) continue;
    const alpha = Math.max(0, 1 - age / 0.5);
    const spread = 8 + age * 36;
    const rgb = fx.player === 2 ? '34, 211, 238' : fx.kind === 'perfect' ? '52, 211, 153' : '251, 191, 36';
    ctx.fillStyle = `rgba(${rgb}, ${(alpha * 0.65).toFixed(2)})`;
    const sparkOffsets = [[-0.4, 1], [0, 1.35], [0.4, 1]];
    for (const [dx, rise] of sparkOffsets) {
      const sx = key.centre + dx * spread;
      const sy = hitLineY - 8 - age * 44 * rise;
      if (typeof ctx.arc === 'function') {
        ctx.beginPath();
        ctx.arc(sx, sy, Math.max(1.5, 3.8 * alpha), 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.fillRect(sx - 2, sy - 2, 4, 4);
      }
    }
  }

  // 9. 底部 88 键全比例钢琴键盘（仅当 keyboardHeight > 0 时在 Canvas 内部绘制）
  if (keyboardHeight > 0) {
    const blackHeight = Math.round(keyboardHeight * 0.62);
    for (const key of layout.keys) {
      if (key.black) continue;
      const held = heldNotes.has(key.midi);
      const targeted = targetSet.has(key.midi);
      const hitting = activeHitMidis.has(key.midi);
      ctx.fillStyle = held
        ? '#34d399'
        : targeted
          ? '#fde047'
          : hitting
            ? '#93c5fd'
            : '#f8fafc';
      ctx.fillRect(key.x + 0.5, hitLineY, key.width - 1, keyboardHeight);
      ctx.fillStyle = '#cbd5e1';
      ctx.fillRect(key.x + 0.5, hitLineY + keyboardHeight - 5, key.width - 1, 5);
      if ((key.isC || targeted || held) && ctx.fillText) {
        ctx.fillStyle = held || targeted ? '#0f172a' : '#475569';
        ctx.font = '700 9px system-ui, sans-serif';
        ctx.fillText(key.label, key.x + 2, hitLineY + keyboardHeight - 9);
      }
    }

    for (const key of layout.keys) {
      if (!key.black) continue;
      const held = heldNotes.has(key.midi);
      const targeted = targetSet.has(key.midi);
      const hitting = activeHitMidis.has(key.midi);
      ctx.fillStyle = held
        ? '#10b981'
        : targeted
          ? '#f59e0b'
          : hitting
            ? '#60a5fa'
            : '#1e293b';
      ctx.fillRect(key.x, hitLineY, key.width, blackHeight);
      ctx.fillStyle = held || targeted ? '#fef3c7' : '#334155';
      ctx.fillRect(key.x + 1, hitLineY + 1, Math.max(2, key.width - 2), 4);
    }
  }
}

const DIATONIC_BY_SEMI = [0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6];

/** 将 MIDI 音高映射为大谱表自然音阶步位与升降号（供五线谱实时滚动渲染）。 */
export function midiToDiatonicStep(midi) {
  const m = Math.max(21, Math.min(108, Math.round(Number(midi) || 60)));
  const octave = Math.floor(m / 12) - 1;
  const semi = m % 12;
  return {
    step: (octave + 1) * 7 + DIATONIC_BY_SEMI[semi],
    sharp: BLACK_SEMITONES.has(semi),
  };
}

/** Synthesia 风格实时大谱表（高音+低音双行五线谱）Canvas 渲染器。 */
export function renderGrandStaff(ctx, {
  width = 960,
  height = 104,
  notes = [],
  beats = [],
  nowSec = 0,
  pxPerSec = 98,
  handFilter = HAND_FILTERS.BOTH,
  targetNotes = [],
  heldNotes = new Set(),
  theme = 'light',
} = {}) {
  if (!ctx || width <= 0 || height <= 0) return;
  const dark = theme === 'dark';
  ctx.fillStyle = dark ? '#09111f' : '#fffefb';
  ctx.fillRect(0, 0, width, height);

  const spacing = Math.max(4.5, Math.min(6.5, height / 18));
  const trebleTop = Math.round(height * 0.16);
  const bassTop = Math.round(height * 0.61);
  const trebleBottomStep = 37; // E4 (octave 4 -> (4+1)*7 + 2 = 37)
  const bassBottomStep = 25;   // G2 (octave 2 -> (2+1)*7 + 4 = 25)
  const playheadX = Math.max(66, Math.min(130, Math.round(width * 0.15)));
  const visibleLeftS = (playheadX - 36) / pxPerSec;
  const visibleRightS = (width - playheadX + 18) / pxPerSec;

  // 五线横线（高音 5 条 + 低音 5 条）
  ctx.fillStyle = dark ? 'rgba(148, 163, 184, 0.26)' : 'rgba(25, 43, 55, 0.22)';
  for (let line = 0; line < 5; line++) {
    ctx.fillRect(14, Math.round(trebleTop + line * spacing), width - 22, 1);
    ctx.fillRect(14, Math.round(bassTop + line * spacing), width - 22, 1);
  }
  ctx.fillStyle = dark ? 'rgba(148, 163, 184, 0.45)' : 'rgba(25, 43, 55, 0.45)';
  ctx.fillRect(14, trebleTop, 2, Math.round(bassTop + 4 * spacing - trebleTop + 1));

  if (ctx.fillText) {
    ctx.fillStyle = dark ? '#7dd3fc' : '#0e7490';
    ctx.font = `700 ${Math.round(spacing * 3.8)}px Georgia, serif`;
    ctx.fillText('𝄞', 18, Math.round(trebleTop + spacing * 3.9));
    ctx.fillStyle = dark ? '#93c5fd' : '#1d4ed8';
    ctx.font = `700 ${Math.round(spacing * 3.1)}px Georgia, serif`;
    ctx.fillText('𝄢', 19, Math.round(bassTop + spacing * 2.9));
  }

  // 小节线与小节号
  const minT = nowSec - visibleLeftS;
  const maxT = nowSec + visibleRightS;
  if (Array.isArray(beats) && beats.length > 0) {
    for (let i = 0; i < beats.length; i++) {
      const b = beats[i];
      if (!b.accent || b.time < minT) continue;
      if (b.time > maxT) break;
      const x = Math.round(playheadX + (b.time - nowSec) * pxPerSec);
      if (x <= 42 || x >= width - 6) continue;
      ctx.fillStyle = dark ? 'rgba(148, 163, 184, 0.26)' : 'rgba(25, 43, 55, 0.18)';
      ctx.fillRect(x, trebleTop, 1, Math.round(bassTop + 4 * spacing - trebleTop + 1));
      if (ctx.fillText) {
        ctx.fillStyle = dark ? 'rgba(148, 163, 184, 0.55)' : '#64748b';
        ctx.font = '600 9px system-ui, sans-serif';
        ctx.fillText(String(Math.floor(i / 4) + 1), x + 3, Math.max(10, trebleTop - 3));
      }
    }
  }

  // 播放头竖线
  ctx.fillStyle = dark ? 'rgba(56, 189, 248, 0.85)' : 'rgba(14, 116, 144, 0.85)';
  ctx.fillRect(playheadX, 6, 2, height - 12);

  // 音符渲染（音符位置 = playheadX + (start - nowSec) * pxPerSec）
  const targetSet = new Set(targetNotes || []);
  for (const note of notes) {
    if (note.end < minT) continue;
    if (note.start > maxT) break;
    const x = playheadX + (note.start - nowSec) * pxPerSec;
    if (x < 40 || x > width - 8) continue;

    const isBass = note.hand === 'left' || (note.hand !== 'right' && note.pitch < 60);
    const {step, sharp} = midiToDiatonicStep(note.pitch);
    const refStep = isBass ? bassBottomStep : trebleBottomStep;
    const staffBottomY = (isBass ? bassTop : trebleTop) + 4 * spacing;
    const y = Math.max(7, Math.min(height - 7, staffBottomY - (step - refStep) * (spacing * 0.5)));

    const isActive = (note.start <= nowSec + 0.04 && note.end >= nowSec - 0.04) || targetSet.has(note.pitch);
    const isPressed = heldNotes.has(note.pitch);
    const isDimmed = (handFilter === HAND_FILTERS.RIGHT && isBass) || (handFilter === HAND_FILTERS.LEFT && !isBass);
    const prevAlpha = ctx.globalAlpha;
    if (isDimmed) ctx.globalAlpha = 0.25;

    // 加线（中央 C 等上下加线）
    const stepRel = step - refStep;
    ctx.fillStyle = dark ? 'rgba(148, 163, 184, 0.55)' : 'rgba(25, 43, 55, 0.45)';
    if (stepRel < 0) {
      for (let s = -2; s >= stepRel; s -= 2) {
        const ly = staffBottomY - s * (spacing * 0.5);
        if (ly >= 4 && ly <= height - 4) ctx.fillRect(Math.round(x - 6), Math.round(ly), 12, 1);
      }
    } else if (stepRel > 8) {
      for (let s = 10; s <= stepRel; s += 2) {
        const ly = staffBottomY - s * (spacing * 0.5);
        if (ly >= 4 && ly <= height - 4) ctx.fillRect(Math.round(x - 6), Math.round(ly), 12, 1);
      }
    }

    const headColor = isPressed
      ? (dark ? '#34d399' : '#059669')
      : isActive
        ? (dark ? '#fde047' : '#d97706')
        : isBass
          ? (dark ? '#60a5fa' : '#2563eb')
          : (dark ? '#34d399' : '#0f766e');
    ctx.fillStyle = headColor;
    if (typeof ctx.arc === 'function') {
      ctx.beginPath();
      ctx.arc(x, y, Math.max(2.6, spacing * 0.54), 0, Math.PI * 2);
      ctx.fill();
    } else {
      ctx.fillRect(x - 3, y - 2, 6, 5);
    }

    // 符干
    const stemUp = stepRel <= 4;
    ctx.fillRect(Math.round(stemUp ? x + 2.5 : x - 3.5), Math.round(stemUp ? y - spacing * 2.5 : y), 1.3, Math.round(spacing * 2.5));

    if (sharp && ctx.fillText) {
      ctx.font = '700 9px system-ui, sans-serif';
      ctx.fillText('♯', x - 10, y + 3);
    }
    if (isDimmed && prevAlpha !== undefined) ctx.globalAlpha = prevAlpha;
  }
}

/** 计算琴键视口缩放宽度与横向滚动位置（auto 模式自动聚焦曲目实际音域，让琴键宽度翻倍不拥挤）。 */
export function computeKeyRangeViewport(notes = [], layout = buildKeyboardLayout(1040), containerWidth = 960, mode = 'auto') {
  const safeW = Math.max(320, Math.round(containerWidth || 960));
  if (mode === 'full88' || !Array.isArray(notes) || notes.length === 0 || !layout?.keys?.length) {
    const fullW = Math.max(safeW, 760);
    return {rollWidth: fullW, scrollLeft: Math.max(0, Math.round((fullW - safeW) / 2)), minMidi: 21, maxMidi: 108};
  }
  let minP = 108;
  let maxP = 21;
  for (const n of notes) {
    if (!n || !Number.isInteger(n.pitch)) continue;
    if (n.pitch >= 21 && n.pitch <= 108) {
      if (n.pitch < minP) minP = n.pitch;
      if (n.pitch > maxP) maxP = n.pitch;
    }
  }
  if (minP > maxP) {
    const fullW = Math.max(safeW, 760);
    return {rollWidth: fullW, scrollLeft: Math.max(0, Math.round((fullW - safeW) / 2)), minMidi: 21, maxMidi: 108};
  }
  let leftMidi = Math.max(21, minP - 4);
  let rightMidi = Math.min(108, maxP + 4);
  if (rightMidi - leftMidi < 28) {
    const need = 28 - (rightMidi - leftMidi);
    leftMidi = Math.max(21, leftMidi - Math.floor(need / 2));
    rightMidi = Math.min(108, Math.max(rightMidi + Math.ceil(need / 2), leftMidi + 28));
  }
  const leftKey = layout.byMidi.get(leftMidi) || layout.keys[0];
  const rightKey = layout.byMidi.get(rightMidi) || layout.keys[layout.keys.length - 1];
  const leftFrac = Math.max(0, leftKey.x / layout.width);
  const rightFrac = Math.min(1, (rightKey.x + rightKey.width) / layout.width);
  const spanFrac = Math.max(0.32, rightFrac - leftFrac);
  const rollWidth = Math.max(safeW, Math.min(Math.round(safeW * 2.5), Math.round(safeW / spanFrac)));
  const scrollLeft = Math.max(0, Math.min(rollWidth - safeW, Math.round(leftFrac * rollWidth)));
  return {rollWidth, scrollLeft, minMidi: leftMidi, maxMidi: rightMidi};
}

/** 按每 4 拍生成小节边界列表，供按小节选段与快速定位使用。 */
export function buildMeasureSpans(beats = [], durationSec = 0) {
  const dur = Math.max(0, Number(durationSec) || 0);
  if (!Array.isArray(beats) || beats.length === 0) {
    return dur > 0 ? [{measure: 1, start: 0, end: dur}] : [];
  }
  const spans = [];
  for (let i = 0; i < beats.length; i += 4) {
    const start = beats[i].time;
    const nextStart = beats[i + 4]?.time ?? dur;
    const end = Math.max(start, Math.min(dur || nextStart, nextStart));
    if (spans.length === 0 || end > start + 0.001) {
      spans.push({measure: spans.length + 1, start, end});
    }
  }
  return spans;
}

// 电脑键盘两八度快捷映射（方便无真琴连接时在浏览器直接测试单人/双人跟弹）。
const KEYBOARD_MIDI_OFFSET = {
  KeyZ: 48, KeyS: 49, KeyX: 50, KeyD: 51, KeyC: 52, KeyV: 53,
  KeyG: 54, KeyB: 55, KeyH: 56, KeyN: 57, KeyJ: 58, KeyM: 59,
  KeyQ: 60, Digit2: 61, KeyW: 62, Digit3: 63, KeyE: 64, KeyR: 65,
  Digit5: 66, KeyT: 67, Digit6: 68, KeyY: 69, Digit7: 70, KeyU: 71,
  KeyI: 72, Digit9: 73, KeyO: 74, Digit0: 75, KeyP: 76,
};

export function clampOctaveShift(shift = 0) {
  const n = Number(shift);
  if (!Number.isFinite(n)) return 0;
  return Math.max(-2, Math.min(2, Math.round(n)));
}

export function midiFromKeyboardEvent(code, octaveShift = 0) {
  const base = KEYBOARD_MIDI_OFFSET[code];
  if (base === undefined) return null;
  const shifted = base + clampOctaveShift(octaveShift) * 12;
  return shifted >= 21 && shifted <= 108 ? shifted : null;
}

// 音源策略枚举：默认遵循“真琴发声优先（网页静音）”，避免与实体钢琴/电钢琴重音延迟。
export const AUDIO_MODES = Object.freeze({
  REAL_PIANO_MUTE: 'real_piano_mute', // 默认：接真琴/练琴时网页静音，由真琴自己发声
  PREVIEW_ONLY: 'preview_only',       // 谱面试听及单手伴奏声部由网页合成发声，本人按键静音不抢声
  ALWAYS_ON: 'always_on',             // 无琴纯网页/平板触屏试玩时全程发声
});

// 轻量级零外部依赖 Web Audio 钢琴合成器（力度响应低通击弦滤波 + 双泛音共鸣 + 轻房间混响 + 延音踏板 + 节拍音）。
export function createPianoSynthesizer({initialMode = AUDIO_MODES.REAL_PIANO_MUTE} = {}) {
  let audioMode = initialMode;
  let audioCtx = null;
  let masterOut = null;
  let sustain = false;
  const lastTriggeredAt = new Map();

  function ensureContext() {
    if (audioCtx) return audioCtx;
    const Ctor = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (!Ctor) return null;
    try {
      audioCtx = new Ctor();
      masterOut = audioCtx.destination;
      if (typeof audioCtx.createDynamicsCompressor === 'function') {
        const comp = audioCtx.createDynamicsCompressor();
        comp.threshold.setValueAtTime(-16, audioCtx.currentTime);
        comp.ratio.setValueAtTime(3, audioCtx.currentTime);
        comp.connect(audioCtx.destination);
        masterOut = comp;
        if (typeof audioCtx.createDelay === 'function') {
          const delay = audioCtx.createDelay(0.5);
          const wetGain = audioCtx.createGain();
          const feedback = audioCtx.createGain();
          delay.delayTime.setValueAtTime(0.068, audioCtx.currentTime);
          wetGain.gain.setValueAtTime(0.14, audioCtx.currentTime);
          feedback.gain.setValueAtTime(0.18, audioCtx.currentTime);
          delay.connect(feedback);
          feedback.connect(delay);
          delay.connect(wetGain);
          wetGain.connect(comp);
          comp._reverbSend = delay;
        }
      }
      return audioCtx;
    } catch {
      return null;
    }
  }

  function shouldPlay(source = 'preview') {
    if (audioMode === AUDIO_MODES.REAL_PIANO_MUTE) return false;
    if (audioMode === AUDIO_MODES.PREVIEW_ONLY) {
      return source === 'preview' || source === 'accompaniment';
    }
    return true;
  }

  function playNote(midi, durationSec = 0.35, {source = 'preview', velocity = 0.75} = {}) {
    if (!shouldPlay(source)) return false;
    const nowMs = Date.now();
    const lastMs = lastTriggeredAt.get(midi) || 0;
    if (nowMs - lastMs < 35) return false;
    lastTriggeredAt.set(midi, nowMs);

    const ctx = ensureContext();
    if (!ctx) return false;
    if (ctx.state === 'suspended' && typeof ctx.resume === 'function') {
      ctx.resume().catch(() => {});
    }
    try {
      const now = ctx.currentTime;
      const freq = 440 * Math.pow(2, (midi - 69) / 12);
      const vel = Math.max(0.15, Math.min(1, Number(velocity) || 0.75));
      const effectiveDur = sustain && source === 'key' ? Math.max(durationSec, 1.35) : durationSec;
      const dur = Math.max(0.22, Math.min(2.8, effectiveDur));

      const gain = ctx.createGain();
      const oscMain = ctx.createOscillator();
      const oscHarm = ctx.createOscillator();
      oscMain.type = 'triangle';
      oscMain.frequency.setValueAtTime(freq, now);
      oscHarm.type = 'sine';
      oscHarm.frequency.setValueAtTime(freq * 2, now);

      const harmGain = ctx.createGain();
      harmGain.gain.setValueAtTime(0.22, now);
      harmGain.gain.exponentialRampToValueAtTime(0.04, now + Math.min(0.4, dur));

      // 高音衰减更快、低音更浑厚饱满
      const registerScale = Math.max(0.7, Math.min(1.2, 1.12 - (midi - 48) * 0.006));
      const peak = Math.max(0.04, Math.min(0.26, vel * 0.19 * registerScale));
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.exponentialRampToValueAtTime(peak, now + 0.008);
      gain.gain.exponentialRampToValueAtTime(peak * 0.42, now + 0.16);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + dur + 0.28);

      let targetNode = gain;
      if (typeof ctx.createBiquadFilter === 'function') {
        const filter = ctx.createBiquadFilter();
        filter.type = 'lowpass';
        const openHz = Math.min(8800, freq * (4.5 + vel * 6.5));
        const settleHz = Math.max(420, freq * 2.2);
        filter.frequency.setValueAtTime(openHz, now);
        filter.frequency.exponentialRampToValueAtTime(settleHz, now + 0.22);
        filter.Q.setValueAtTime(0.9, now);
        gain.connect(filter);
        targetNode = filter;

        // 微妙失谐副琴弦，消除单调蜂鸣感
        const oscWarm = ctx.createOscillator();
        const warmGain = ctx.createGain();
        oscWarm.type = 'sine';
        oscWarm.frequency.setValueAtTime(freq * 0.9985, now);
        warmGain.gain.setValueAtTime(0.45, now);
        oscWarm.connect(warmGain);
        warmGain.connect(gain);
        oscWarm.start(now);
        oscWarm.stop(now + dur + 0.3);
      }

      oscMain.connect(gain);
      oscHarm.connect(harmGain);
      harmGain.connect(gain);
      const out = masterOut || ctx.destination;
      targetNode.connect(out);
      if (out._reverbSend) targetNode.connect(out._reverbSend);

      oscMain.start(now);
      oscHarm.start(now);
      oscMain.stop(now + dur + 0.3);
      oscHarm.stop(now + dur + 0.3);
      return true;
    } catch {
      return false;
    }
  }

  function playTick(accent = false) {
    const ctx = ensureContext();
    if (!ctx) return false;
    if (ctx.state === 'suspended' && typeof ctx.resume === 'function') {
      ctx.resume().catch(() => {});
    }
    try {
      const now = ctx.currentTime;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'triangle';
      osc.frequency.setValueAtTime(accent ? 1320 : 880, now);
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.exponentialRampToValueAtTime(accent ? 0.16 : 0.09, now + 0.004);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.048);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + 0.055);
      return true;
    } catch {
      return false;
    }
  }

  return {
    getMode: () => audioMode,
    setMode(nextMode) {
      if (Object.values(AUDIO_MODES).includes(nextMode)) {
        audioMode = nextMode;
      }
      return audioMode;
    },
    setSustain(active) {
      sustain = Boolean(active);
      return sustain;
    },
    shouldPlay,
    playNote,
    playTick,
    close() {
      sustain = false;
      if (audioCtx && typeof audioCtx.close === 'function') {
        audioCtx.close().catch(() => {});
      }
      audioCtx = null;
      masterOut = null;
    },
  };
}

// 曲库详情页缩略谱面预览（Mini Piano-Roll）：直观展示音域、左右手分轨与节奏密度，彻底告别干瘪纯文本。
export function renderScoreMinimap(canvas, preview) {
  const ctx = canvas?.getContext ? canvas.getContext('2d') : null;
  if (!ctx || !preview) return null;
  const rawNotes = preview.notes || [];
  const ppq = Math.max(1, preview.timeline?.ppq || 480);
  const usPerQuarter = preview.timeline?.tempo_map?.[0]?.microseconds_per_quarter || 500000;
  const totalSec = Math.max(0.5, (preview.timeline?.duration_us || 0) / 1_000_000);
  const timedNotes = rawNotes.map((n, i) => {
    const start = Number.isFinite(n.start)
      ? n.start
      : ((n.start_tick || 0) * usPerQuarter) / (ppq * 1_000_000);
    const dur = Number.isFinite(n.duration)
      ? n.duration
      : Math.max(0.08, ((n.duration_tick || 120) * usPerQuarter) / (ppq * 1_000_000));
    return {
      ...n,
      id: n.note_id || `m-${i}`,
      start,
      end: start + dur,
    };
  });
  const projected = projectNotesForPlayMode(timedNotes, {playMode: PLAY_MODES.SINGLE});
  const w = canvas.width || 640;
  const h = canvas.height || 116;

  ctx.fillStyle = '#fbfaf5';
  ctx.fillRect(0, 0, w, h);

  // 时间网格竖线
  const stepSec = totalSec <= 8 ? 1 : totalSec <= 25 ? 2 : 5;
  ctx.fillStyle = 'rgba(25, 43, 55, 0.08)';
  for (let t = stepSec; t < totalSec; t += stepSec) {
    const x = Math.round((t / totalSec) * (w - 24)) + 12;
    ctx.fillRect(x, 8, 1, h - 16);
  }
  // 中央 C (MIDI 60) 基准虚线
  const pitches = projected.map(n => n.pitch);
  const minPitch = pitches.length ? Math.max(21, Math.min(...pitches) - 3) : 48;
  const maxPitch = pitches.length ? Math.min(108, Math.max(...pitches) + 3) : 76;
  const pitchSpan = Math.max(12, maxPitch - minPitch);
  const c4Y = h - 12 - ((60 - minPitch) / pitchSpan) * (h - 24);
  if (c4Y >= 10 && c4Y <= h - 10) {
    ctx.fillStyle = 'rgba(217, 119, 6, 0.35)';
    ctx.fillRect(10, Math.round(c4Y), w - 20, 1);
  }

  let leftCount = 0;
  let rightCount = 0;
  for (const n of projected) {
    if (n.hand === 'left') leftCount++;
    else rightCount++;
    const x = 12 + (n.start / totalSec) * (w - 24);
    const barW = Math.max(3, ((n.end - n.start) / totalSec) * (w - 24));
    const y = h - 14 - ((n.pitch - minPitch) / pitchSpan) * (h - 28);
    ctx.fillStyle = n.hand === 'left' ? '#0284c7' : '#059669';
    drawRoundedRect(ctx, x, y - 2.5, barW, 5, 2);
    ctx.fill();
  }

  return {
    noteCount: projected.length,
    leftCount,
    rightCount,
    durationSec: totalSec,
    rangeText: pitches.length
      ? `${midiNoteLabel(Math.min(...pitches))}–${midiNoteLabel(Math.max(...pitches))}`
      : 'C4',
  };
}

function encodeVlq(value) {
  let v = Math.max(0, value >>> 0);
  const bytes = [v & 0x7f];
  v >>= 7;
  while (v > 0) {
    bytes.unshift((v & 0x7f) | 0x80);
    v >>= 7;
  }
  return bytes;
}

function buildMidiTrack(events) {
  const sorted = [...events].sort((a, b) => a.tick - b.tick || a.order - b.order);
  const body = [];
  let lastTick = 0;
  for (const ev of sorted) {
    const delta = Math.max(0, ev.tick - lastTick);
    lastTick = ev.tick;
    body.push(...encodeVlq(delta), ...ev.bytes);
  }
  body.push(0x00, 0xff, 0x2f, 0x00); // End of Track
  const len = body.length;
  return [
    0x4d, 0x54, 0x72, 0x6b,
    (len >>> 24) & 0xff, (len >>> 16) & 0xff, (len >>> 8) & 0xff, len & 0xff,
    ...body,
  ];
}

function encodeSmfType1({bpm = 96, ppq = 480, rightNotes = [], leftNotes = []}) {
  const usPerQuarter = Math.round(60_000_000 / bpm);
  const tempoTrack = buildMidiTrack([
    {
      tick: 0,
      order: 0,
      bytes: [
        0xff, 0x51, 0x03,
        (usPerQuarter >>> 16) & 0xff,
        (usPerQuarter >>> 8) & 0xff,
        usPerQuarter & 0xff,
      ],
    },
    {
      tick: 0,
      order: 1,
      bytes: [0xff, 0x58, 0x04, 0x04, 0x02, 0x18, 0x08],
    },
  ]);

  const toTrackEvents = (notes, channel) => {
    const evs = [];
    notes.forEach(([startBeat, durBeat, pitch, vel = 86], idx) => {
      const startTick = Math.round(startBeat * ppq);
      const endTick = Math.max(startTick + 60, Math.round((startBeat + durBeat) * ppq));
      evs.push({tick: startTick, order: idx * 2 + 1, bytes: [0x90 | channel, pitch, vel]});
      evs.push({tick: endTick, order: idx * 2, bytes: [0x80 | channel, pitch, 0]});
    });
    return buildMidiTrack(evs);
  };

  const track1 = toTrackEvents(rightNotes, 0);
  const track2 = toTrackEvents(leftNotes, 1);
  const header = [
    0x4d, 0x54, 0x68, 0x64,
    0x00, 0x00, 0x00, 0x06,
    0x00, 0x01, // SMF Type 1 (Multi-Track)
    0x00, 0x03, // 3 tracks (Tempo + Right Hand + Left Hand)
    (ppq >>> 8) & 0xff, ppq & 0xff,
  ];
  return new Uint8Array([...header, ...tempoTrack, ...track1, ...track2]);
}

// 内置 3 首正统多轨示范名曲（含独立右手旋律轨 + 左手分解和弦伴奏轨），方便手机/平板零本地文件一键导入体验。
export function buildStarterDemoMidis() {
  return [
    {
      id: 'canon_in_d',
      filename: '卡农 Canon in D（双手分解和弦示范）.mid',
      title: '卡农 Canon in D（双手分解和弦示范）',
      bytes: encodeSmfType1({
        bpm: 88,
        rightNotes: [
          [0, 1.8, 78, 92], [2, 1.8, 76, 88], [4, 1.8, 74, 88], [6, 1.8, 73, 86],
          [8, 1.8, 71, 86], [10, 1.8, 69, 84], [12, 1.8, 71, 88], [14, 1.8, 73, 90],
          [16, 0.9, 74, 92], [17, 0.9, 78, 90], [18, 0.9, 81, 94], [19, 0.9, 79, 88],
          [20, 0.9, 78, 90], [21, 0.9, 74, 86], [22, 0.9, 78, 90], [23, 0.9, 76, 88],
        ],
        leftNotes: [
          [0, 0.9, 50, 72], [1, 0.9, 57, 68], [2, 0.9, 45, 72], [3, 0.9, 52, 68],
          [4, 0.9, 47, 72], [5, 0.9, 54, 68], [6, 0.9, 42, 70], [7, 0.9, 49, 66],
          [8, 0.9, 43, 72], [9, 0.9, 50, 68], [10, 0.9, 38, 72], [11, 0.9, 45, 68],
          [12, 0.9, 43, 72], [13, 0.9, 50, 68], [14, 0.9, 45, 74], [15, 0.9, 52, 70],
          [16, 1.8, 50, 74], [18, 1.8, 45, 72], [20, 1.8, 47, 72], [22, 1.8, 45, 74],
        ],
      }),
    },
    {
      id: 'fur_elise',
      filename: '致爱丽丝 Für Elise（经典主题段）.mid',
      title: '致爱丽丝 Für Elise（经典主题段）',
      bytes: encodeSmfType1({
        bpm: 108,
        rightNotes: [
          [0, 0.45, 76, 86], [0.5, 0.45, 75, 84], [1.0, 0.45, 76, 88], [1.5, 0.45, 75, 84],
          [2.0, 0.45, 76, 90], [2.5, 0.45, 71, 86], [3.0, 0.45, 74, 88], [3.5, 0.45, 72, 86],
          [4.0, 1.4, 69, 90], [6.0, 0.45, 60, 80], [6.5, 0.45, 64, 82], [7.0, 0.45, 69, 86],
          [7.5, 1.4, 71, 88], [9.5, 0.45, 64, 80], [10.0, 0.45, 68, 84], [10.5, 0.45, 71, 86],
          [11.0, 1.5, 72, 90],
        ],
        leftNotes: [
          [4.0, 0.45, 45, 72], [4.5, 0.45, 52, 68], [5.0, 0.9, 57, 70],
          [7.5, 0.45, 40, 72], [8.0, 0.45, 52, 68], [8.5, 0.9, 56, 70],
          [11.0, 0.45, 45, 72], [11.5, 0.45, 52, 68], [12.0, 0.9, 57, 72],
        ],
      }),
    },
    {
      id: 'ode_to_joy_duet',
      filename: '欢乐颂 Ode to Joy（双人四手联弹与PK谱）.mid',
      title: '欢乐颂 Ode to Joy（双人四手联弹与PK谱）',
      bytes: encodeSmfType1({
        bpm: 112,
        rightNotes: [
          [0, 0.9, 64, 90], [1, 0.9, 64, 90], [2, 0.9, 65, 92], [3, 0.9, 67, 94],
          [4, 0.9, 67, 94], [5, 0.9, 65, 92], [6, 0.9, 64, 90], [7, 0.9, 62, 88],
          [8, 0.9, 60, 90], [9, 0.9, 60, 90], [10, 0.9, 62, 90], [11, 0.9, 64, 92],
          [12, 1.35, 64, 94], [13.5, 0.45, 62, 86], [14, 1.8, 62, 88],
        ],
        leftNotes: [
          [0, 1.8, 48, 78], [2, 1.8, 52, 76], [4, 1.8, 55, 78], [6, 1.8, 43, 76],
          [8, 1.8, 48, 78], [10, 1.8, 52, 76], [12, 1.8, 55, 78], [14, 1.8, 43, 80],
        ],
      }),
    },
  ];
}

export const STAGE_PREFS_STORAGE_KEY = 'piano-stage-prefs-v1';
export const PRACTICE_BEST_STORAGE_KEY = 'piano-practice-best-v1';

const VALID_PLAY_MODES = new Set(Object.values(PLAY_MODES));
const VALID_HAND_FILTERS = new Set(Object.values(HAND_FILTERS));
const VALID_AUDIO_MODES = new Set(Object.values(AUDIO_MODES));
const VALID_LABEL_MODES = new Set(['pitch', 'solfege', 'off']);
const VALID_SPLIT_NOTES = new Set([48, 53, 60, 65, 72]);

function resolveStorage(explicit) {
  if (explicit !== undefined) return explicit;
  try { return globalThis.localStorage ?? null; } catch { return null; }
}

/** 读取并校验练琴舞台偏好（无有效本地配置时返回 null，保持默认静音策略）。 */
export function readStagePreferences(storage) {
  const store = resolveStorage(storage);
  if (!store || typeof store.getItem !== 'function') return null;
  try {
    const raw = store.getItem(STAGE_PREFS_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    const out = {};
    if (VALID_PLAY_MODES.has(parsed.playMode)) out.playMode = parsed.playMode;
    if (VALID_HAND_FILTERS.has(parsed.handFilter)) out.handFilter = parsed.handFilter;
    if (VALID_SPLIT_NOTES.has(Number(parsed.splitNote))) out.splitNote = Number(parsed.splitNote);
    if (VALID_AUDIO_MODES.has(parsed.audioMode)) out.audioMode = parsed.audioMode;
    if (VALID_LABEL_MODES.has(parsed.labelMode)) out.labelMode = parsed.labelMode;
    const zoom = Number(parsed.zoom);
    if (Number.isFinite(zoom) && zoom >= 0.5 && zoom <= 2.5) out.zoom = zoom;
    const speed = Number(parsed.speed);
    if (Number.isFinite(speed) && speed >= 0.25 && speed <= 2) out.speed = speed;
    if (typeof parsed.metronome === 'boolean') out.metronome = parsed.metronome;
    if (typeof parsed.countIn === 'boolean') out.countIn = parsed.countIn;
    if (typeof parsed.showNotation === 'boolean') out.showNotation = parsed.showNotation;
    if (parsed.keyViewMode === 'auto' || parsed.keyViewMode === 'full88') out.keyViewMode = parsed.keyViewMode;
    if (parsed.stageTheme === 'light' || parsed.stageTheme === 'dark') out.stageTheme = parsed.stageTheme;
    if (Number.isFinite(Number(parsed.octaveShift))) out.octaveShift = clampOctaveShift(parsed.octaveShift);
    return Object.keys(out).length ? out : null;
  } catch {
    return null;
  }
}

/** 局部更新练琴舞台偏好并持久化到本地存储。 */
export function saveStagePreferences(patch = {}, storage) {
  const store = resolveStorage(storage);
  const base = readStagePreferences(store) || {};
  const merged = {...base, ...patch};
  if (!store || typeof store.setItem !== 'function') return merged;
  try {
    store.setItem(STAGE_PREFS_STORAGE_KEY, JSON.stringify(merged));
  } catch {}
  return merged;
}

function readBestMap(store) {
  if (!store || typeof store.getItem !== 'function') return {};
  try {
    const raw = store.getItem(PRACTICE_BEST_STORAGE_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

/** 读取指定曲目的本地历史最佳练琴成绩。 */
export function readPracticeBest(scoreKey, storage) {
  if (!scoreKey || typeof scoreKey !== 'string') return null;
  const map = readBestMap(resolveStorage(storage));
  const entry = map[scoreKey];
  return entry && typeof entry === 'object' ? entry : null;
}

/** 保存单曲练琴最佳成绩，按最高分与准确率更新并限制历史条目上限。 */
export function savePracticeBest(scoreKey, summary, storage) {
  if (!scoreKey || typeof scoreKey !== 'string') return null;
  const total = summary?.total;
  if (!total || !(total.judged > 0)) return readPracticeBest(scoreKey, storage);
  const store = resolveStorage(storage);
  const map = readBestMap(store);
  const prev = map[scoreKey] && typeof map[scoreKey] === 'object' ? map[scoreKey] : null;
  const improved = !prev || total.score > (prev.bestScore ?? -1)
    || (total.score === prev.bestScore && total.accuracy > (prev.bestAccuracy ?? -1));
  const next = {
    bestScore: improved ? total.score : (prev.bestScore ?? 0),
    bestAccuracy: improved ? total.accuracy : (prev.bestAccuracy ?? 0),
    bestGrade: improved ? total.grade : (prev.bestGrade || total.grade),
    maxCombo: Math.max(prev?.maxCombo ?? 0, total.maxCombo ?? 0),
    playCount: (prev?.playCount ?? 0) + 1,
    updatedAt: Date.now(),
  };
  map[scoreKey] = next;
  const keys = Object.keys(map);
  if (keys.length > 80) {
    keys.sort((a, b) => (map[b]?.updatedAt ?? 0) - (map[a]?.updatedAt ?? 0));
    for (const staleKey of keys.slice(80)) delete map[staleKey];
  }
  if (store && typeof store.setItem === 'function') {
    try { store.setItem(PRACTICE_BEST_STORAGE_KEY, JSON.stringify(map)); } catch {}
  }
  return next;
}

/** 估算曲谱初始 BPM（优先取 tempo_map 首段，缺省回退 120）。 */
export function estimateInitialBpm(timeline) {
  const usPerQuarter = Number(timeline?.tempo_map?.[0]?.microseconds_per_quarter);
  if (!Number.isFinite(usPerQuarter) || usPerQuarter <= 0) return 120;
  return Math.max(20, Math.min(360, Math.round(60_000_000 / usPerQuarter)));
}

/** 根据 tempo_map 与总时长生成按四分音符拍点排列的节拍序列（每 4 拍首拍标记 accent）。 */
export function buildBeatGrid(timeline, durationSec = 0) {
  const totalSec = Math.max(0, Number(durationSec) || 0);
  if (totalSec <= 0) return [];
  const ppq = Number(timeline?.ppq) > 0 ? Number(timeline.ppq) : 480;
  const rawTempos = Array.isArray(timeline?.tempo_map) && timeline.tempo_map.length > 0
    ? timeline.tempo_map
    : [{tick: 0, microseconds_per_quarter: 500_000}];
  const tempos = [...rawTempos]
    .filter(t => Number.isFinite(Number(t?.tick)) && Number(t?.microseconds_per_quarter) > 0)
    .sort((a, b) => Number(a.tick) - Number(b.tick));
  if (!tempos.length) tempos.push({tick: 0, microseconds_per_quarter: 500_000});

  const beats = [];
  let tempoIdx = 0;
  let tick = 0;
  let sec = 0;
  let beatNum = 0;
  const maxBeats = 12000;
  while (sec <= totalSec + 1e-6 && beats.length < maxBeats) {
    while (tempoIdx + 1 < tempos.length && Number(tempos[tempoIdx + 1].tick) <= tick) {
      tempoIdx++;
    }
    const usPerBeat = Number(tempos[tempoIdx].microseconds_per_quarter);
    const bpm = Math.max(20, Math.min(360, Math.round(60_000_000 / usPerBeat)));
    beats.push({time: sec, beatInBar: beatNum % 4, accent: (beatNum % 4) === 0, bpm});
    beatNum++;
    const nextTempo = tempos[tempoIdx + 1];
    const targetTick = tick + ppq;
    if (nextTempo && Number(nextTempo.tick) > tick && Number(nextTempo.tick) < targetTick) {
      const splitTick = Number(nextTempo.tick);
      sec += ((splitTick - tick) * usPerBeat) / (ppq * 1_000_000);
      sec += ((targetTick - splitTick) * Number(nextTempo.microseconds_per_quarter)) / (ppq * 1_000_000);
    } else {
      sec += usPerBeat / 1_000_000;
    }
    tick = targetTick;
  }
  return beats;
}
