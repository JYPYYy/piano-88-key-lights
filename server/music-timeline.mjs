// Channels are independent; conflicting pedal states must not be silently merged.
export function pedalStateAt(score, time) {
  const states = new Map();
  for (const event of score.pedals ?? []) {
    if (event.time > time) break;
    states.set(event.channel, event.value >= 64);
  }
  if (!states.size) return {state: 'unknown', label: '无踏板状态指令'};
  const values = [...states.values()];
  if (values.some(Boolean) && values.some(value => !value)) {
    return {state: 'mixed', label: '多通道踏板不同步'};
  }
  return values[0] ? {state: 'down', label: '踩住延音踏板'}
    : {state: 'up', label: '松开延音踏板'};
}

export function livePedalStates(device, elapsedMs = 0) {
  const input = device?.snapshot?.live_input;
  const unknown = ['unknown', 'unknown', 'unknown'];
  if (device?.online !== true || device.snapshot?.input_connected !== true ||
      !device.boot_id || device.boot_id !== device.snapshot.boot_id ||
      !input || !Number.isSafeInteger(input.epoch) || input.epoch <= 0 ||
      !Number.isFinite(device.age_s) || device.age_s < 0 ||
      !Number.isFinite(input.sample_age_ms) || input.sample_age_ms < 0 ||
      !Number.isFinite(elapsedMs) || elapsedMs < 0 ||
      device.age_s * 1000 + input.sample_age_ms + elapsedMs >= 3000 ||
      !Array.isArray(input.pedals) || input.pedals.length !== 3) return unknown;
  return input.pedals.map(value => !Number.isInteger(value) || value < 0 || value > 127
    ? 'unknown' : value >= 64 ? 'down' : 'up');
}

export function keyboardLayout() {
  let whites = 0;
  return Array.from({length: 88}, (_, index) => {
    const pitch = index + 21;
    const black = [1, 3, 6, 8, 10].includes(pitch % 12);
    const left = (black ? whites - 0.31 : whites++) / 52;
    return {pitch, black, left, width: (black ? 0.62 : 1) / 52};
  });
}

export function practiceTimeline(revision) {
  if (revision.status !== 'approved' || !revision.revision_id) {
    throw new Error('只有已确认版本可以进入练习。');
  }
  const {timeline, notes} = revision.preview;
  const tempos = timeline.tempo_map;
  if (!tempos.length || tempos[0].tick !== 0 || timeline.ppq <= 0) {
    throw new Error('曲谱时间信息不完整。');
  }
  let accumulated = 0;
  const segments = tempos.map((point, index) => {
    if (index) {
      const previous = tempos[index - 1];
      if (point.tick <= previous.tick) throw new Error('曲谱速度顺序无效。');
      accumulated += (point.tick - previous.tick) * previous.microseconds_per_quarter;
    }
    return {...point, accumulated};
  });
  function seconds(tick) {
    let lo = 0, hi = segments.length;
    while (lo + 1 < hi) {
      const mid = Math.floor((lo + hi) / 2);
      if (segments[mid].tick <= tick) lo = mid;
      else hi = mid;
    }
    const point = segments[lo];
    return Math.floor((point.accumulated + (tick - point.tick) * point.microseconds_per_quarter) / timeline.ppq) / 1000000;
  }
  const mapped = notes.map(note => ({...note,
    start: seconds(note.start_tick),
    end: seconds(note.start_tick + note.duration_tick),
  })).sort((a, b) => a.start - b.start || a.pitch - b.pitch);
  return {revisionId: revision.revision_id, duration: seconds(timeline.total_ticks),
    notes: mapped, pedals: (revision.preview.pedal_events ?? []).map(event => ({...event,
      time: seconds(event.tick)})).sort((a, b) => a.time - b.time || a.track_id - b.track_id || a.sequence - b.sequence),
    outsideKeyboard: mapped.filter(note => note.pitch < 21 || note.pitch > 108).length};
}
