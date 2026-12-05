// Historical quality holds are never used as real-time MIDI events.
export function createFreePlayModel() {
  let identity = '', sequence = 0, sampled = -1, seenAt = -Infinity, clockOffset = null;
  let held = new Set(), bars = [], missed = false, supported = false;
  return {
    update(state, now) {
      const s = state?.snapshot, live = s?.live_events;
      supported = Boolean(live);
      if (!state?.online || !(state.age_s < 2) || !s?.active || s.interrupted || state.interrupted ||
          !state.session_id || !live?.connected || s.input_connected === false) {
        this.clear(); return false;
      }
      const id = `${state.boot_id}/${state.session_id}/${live.epoch}`;
      if (id !== identity) { this.clear(); identity = id; }
      if (live.sampled_us < sampled || live.sequence < sequence) { this.clear(); return false; }
      if (live.sampled_us === sampled) return this.fresh(now);
      if (!Array.isArray(live.events) || !Array.isArray(live.held)) {
        this.clear(); return false;
      }
      if (clockOffset === null) clockOffset = now - state.age_s * 1000 - live.sampled_us / 1000;
      const events = live.events.filter(e => e.sequence > sequence);
      let expected = sequence + 1;
      const gap = events.some(e => e.sequence !== expected++) ||
        (events.length ? events.at(-1).sequence !== live.sequence : live.sequence !== sequence);
      if (gap) {
        bars = []; held = new Set(live.held); missed = true;
      } else {
        for (const e of events) {
          const at = clockOffset + e.time_us / 1000;
          if (e.velocity) {
            if (!held.has(e.note)) bars.push({note: e.note, start: at, end: null});
            held.add(e.note);
          } else {
            const bar = bars.findLast(b => b.note === e.note && b.end === null);
            if (bar) bar.end = at;
            held.delete(e.note);
          }
        }
        const actual = new Set(live.held);
        if (actual.size !== held.size || [...actual].some(n => !held.has(n))) {
          bars = []; held = actual; missed = true;
        }
      }
      sequence = live.sequence; sampled = live.sampled_us; seenAt = now - state.age_s * 1000;
      bars = bars.filter(b => b.end === null || now - b.end < 6000).slice(-512);
      return true;
    },
    fresh(now) { return now - seenAt < 2000; },
    frame(now) {
      if (!this.fresh(now)) this.clear();
      return {held: new Set(held), bars: bars.map(b => ({...b})), fresh: this.fresh(now), missed, supported};
    },
    clear() { identity = ''; sequence = 0; sampled = -1; seenAt = -Infinity; clockOffset = null; held = new Set(); bars = []; missed = false; },
  };
}

export function createSnapshotObservationModel() {
  let identity = '', sequence = -1, seenAt = -Infinity;
  let held = new Set(), bars = [], missed = false;
  return {
    update(state, now) {
      const s = state?.snapshot;
      if (!state?.online || !(state.age_s < 2) || !s?.active || s.interrupted || state.interrupted ||
          s.input_connected === false || !state.session_id || !Array.isArray(s.keys)) {
        this.clear(); return false;
      }
      const nextIdentity = `${state.boot_id}/${state.session_id}/${s.input_epoch}`;
      if (nextIdentity !== identity) { this.clear(); identity = nextIdentity; }
      if (s.snapshot_sequence < sequence) { this.clear(); return false; }
      if (s.snapshot_sequence === sequence) return this.fresh(now);
      const next = new Set(s.keys.flatMap((key, i) => key.held ? [i + 21] : []));
      for (const note of held) if (!next.has(note)) {
        const bar = bars.findLast(b => b.note === note && b.end === null);
        if (bar) bar.end = now;
      }
      for (const note of next) if (!held.has(note)) bars.push({note, start: now, end: null});
      missed = sequence >= 0 && s.snapshot_sequence > sequence + 1;
      held = next; sequence = s.snapshot_sequence; seenAt = now;
      bars = bars.filter(b => b.end === null || now - b.end < 6000).slice(-512);
      return true;
    },
    fresh(now) { return now - seenAt < 2000; },
    frame(now) {
      if (!this.fresh(now)) this.clear();
      return {held: new Set(held), bars: bars.map(b => ({...b})), fresh: this.fresh(now), missed};
    },
    clear() { identity = ''; sequence = -1; seenAt = -Infinity; held = new Set(); bars = []; missed = false; },
  };
}

// White-key centres are equally spaced; black keys sit between adjacent whites.
export function keyPositions() {
  const black = n => [1, 3, 6, 8, 10].includes(n % 12);
  let whites = 0;
  return Array.from({length: 88}, (_, i) => {
    const note = i + 21, isBlack = black(note);
    return {note, black: isBlack, centre: isBlack ? whites : whites++ + 0.5};
  });
}

// Same normalized geometry as piano_nominal_centres; no assumed instrument dimensions.
export function nominalCentres(highFirst = true) {
  return keyPositions().map(key => (highFirst ? 52 - key.centre : key.centre) * 176 / 52 - 0.5);
}

export function mountFreePlay(parent) {
  const panel = document.createElement('section');
  panel.className = 'qc-card qc-wide';
  const heading = document.createElement('h2'); heading.textContent = '自由演奏 · 真实按键瀑布';
  const status = document.createElement('p'); status.setAttribute('role', 'status');
  const hint = document.createElement('p');
  hint.textContent = '无需曲谱。开始后按真实琴键；手机可横屏。需要支持实时事件缓冲的固件；短音按设备事件时间显示，不用于节奏评分。断线或输入过期立即清屏。';
  const canvas = document.createElement('canvas');
  canvas.width = 1040; canvas.height = 400;
  canvas.style.cssText = 'display:block;width:100%;height:260px;background:#0b1320;border-radius:8px';
  canvas.setAttribute('aria-label', '真实按键观测瀑布与88键键盘');
  panel.append(heading, status, hint, canvas); parent.prepend(panel);
  const ctx = typeof canvas.getContext === 'function' ? canvas.getContext('2d') : null;
  const model = createFreePlayModel(), keys = keyPositions();
  let frame = null, disposed = false;
  const draw = now => {
    if (disposed) return;
    const view = model.frame(now);
    status.textContent = !view.supported ? '当前固件未提供实时事件，需升级；不使用历史质检持键生成瀑布' :
      !view.fresh ? '输入未知 / 等待新鲜设备事件' :
      `真实按住 ${view.held.size} 键${view.missed ? ' · 快照有间隔，未补造中间音符' : ''}`;
    if (ctx) {
      ctx.fillStyle = '#0b1320';
      ctx.fillRect(0, 0, 1040, 400);
      for (const key of keys) {
        if (key.note % 12 === 0 || key.note % 12 === 5) {
          ctx.fillStyle = key.note % 12 === 0 ? 'rgba(148,163,184,0.20)' : 'rgba(148,163,184,0.07)';
          ctx.fillRect(Math.round((key.centre - 0.5) * 20), 0, 1, 312);
        }
      }
      for (const bar of view.bars) {
        const key = keys[bar.note - 21], end = bar.end ?? now;
        const pitch = bar.note % 12;
        const bottom = 310 - (now - end) * 0.065;
        const top = Math.max(0, 310 - (now - bar.start) * 0.065);
        const h = Math.max(5, bottom - top);
        const w = key.black ? 11 : 16;
        const x = key.centre * 20 - w / 2;
        const barFill = key.black ? '#8b5cf6'
          : (pitch === 0 || pitch === 5) ? '#06b6d4'
          : pitch === 2 ? '#f59e0b'
          : pitch === 7 ? '#3b82f6'
          : pitch === 9 ? '#34d399' : '#10b981';
        const capFill = key.black ? '#ddd6fe'
          : (pitch === 0 || pitch === 5) ? '#a5f3fc'
          : pitch === 2 ? '#fde68a'
          : pitch === 7 ? '#bfdbfe'
          : pitch === 9 ? '#a7f3d0' : '#a7f3d0';
        ctx.fillStyle = barFill;
        ctx.fillRect(x, top, w, h);
        ctx.fillStyle = capFill;
        ctx.fillRect(x + 1, top + 1, w - 2, Math.min(3, h));
      }
      ctx.fillStyle = 'rgba(56,189,248,0.85)';
      ctx.fillRect(0, 311, 1040, 3);
      for (const black of [false, true]) for (const key of keys.filter(k => k.black === black)) {
        const pitch = key.note % 12;
        const heldFill = black ? '#a855f7'
          : (pitch === 0 || pitch === 5) ? '#06b6d4'
          : pitch === 2 ? '#f59e0b'
          : pitch === 7 ? '#3b82f6'
          : pitch === 9 ? '#34d399' : '#10b981';
        ctx.fillStyle = view.held.has(key.note) ? heldFill : (black ? '#1e293b' : '#f8fafc');
        const width = black ? 12 : 19;
        ctx.fillRect(key.centre * 20 - width / 2, 315, width, black ? 52 : 85);
      }
    }
    frame = requestAnimationFrame(draw);
  };
  frame = requestAnimationFrame(draw);
  return {
    // panel 交出去，是为了让"专注跟弹"能把这一张也收起来：
    // 从曲库进来的人是来弹曲子的，不是来看自由演奏瀑布的。
    panel,
    update(state) { model.update(state, performance.now()); },
    stale() { model.clear(); },
    dispose() { disposed = true; cancelAnimationFrame(frame); panel.remove(); },
  };
}
