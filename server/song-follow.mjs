// 跟弹的**显示**辅助：把谱面切成一步一个和弦，算出这一步设备会点亮哪几个键。
//
// 判定不在这里。按没按齐、能不能推进、要不要先松手，全部由设备端的
// practice_session / quality_follow 决定，并有主机回归钉住。这个模块曾经也有一套
// 完整的判定状态机，和设备那套并行跑——两个判定者可以给出不同答案，
// 页面显示第 5 组而设备亮第 7 组，人会信屏幕。所以判定那一半删掉了，
// 只留瀑布流动画和键盘显示真正需要的东西。
//
// 这里只做纯计算，不碰 DOM、不发请求。
// 设备侧固定定位一次最多点 4 个键（quality_check 的 QUALITY_LOCATE_MAX_TARGETS），
// 和弦超过 4 个音时按音高从低到高点前 4 个，其余如实报出来，不假装全亮。

export const LOCATE_MAX_TARGETS = 16;
// 同一个和弦里各音的起始时间允许的抖动。MIDI 量化后同时音往往差几毫秒。
export const CHORD_TOLERANCE_S = 0.03;

// 把按起始时间排好的音符切成一步一个和弦。超出 88 键范围的音不参与，
// 但要计数报出来，不能悄悄丢掉。
export function buildSteps(notes, tolerance = CHORD_TOLERANCE_S) {
  const steps = [];
  let skippedOutside = 0;
  for (const note of notes ?? []) {
    if (!Number.isFinite(note.start) || !Number.isInteger(note.pitch)) continue;
    if (note.pitch < 21 || note.pitch > 108) { skippedOutside++; continue; }
    const last = steps[steps.length - 1];
    if (last && note.start - last.start <= tolerance) {
      if (!last.pitches.includes(note.pitch)) last.pitches.push(note.pitch);
      last.end = Math.max(last.end, note.end ?? note.start);
    } else {
      steps.push({start: note.start, end: note.end ?? note.start, pitches: [note.pitch]});
    }
  }
  for (const step of steps) step.pitches.sort((a, b) => a - b);
  return {steps, skippedOutside};
}

// 这一步设备会点亮哪几个键。超过上限时只点前几个，其余照实列出，
// 让界面能告诉人"这两个音灯上看不到"。
export function targetsForStep(step) {
  const pitches = step?.pitches ?? [];
  return {
    lit: pitches.slice(0, LOCATE_MAX_TARGETS),
    unlit: pitches.slice(LOCATE_MAX_TARGETS),
    truncated: pitches.length > LOCATE_MAX_TARGETS,
  };
}

// 从质检快照的 88 键状态里取出正被按住的音高。keys[0] 对应 MIDI 21。
// 快照缺失或长度不对时返回 null，表示"不知道"，绝不当成"没按"——
// 画键盘时"不知道"和"没按"必须画成两回事。
export function heldPitches(snapshot) {
  const keys = snapshot?.keys;
  if (!Array.isArray(keys) || keys.length !== 88) return null;
  const held = [];
  for (let index = 0; index < 88; index++) {
    if (keys[index]?.held) held.push(index + 21);
  }
  return held;
}
