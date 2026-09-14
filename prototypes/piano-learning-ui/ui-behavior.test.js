/* 夜练 Piano Companion · F1 行为测试
 *
 * 跑法：  node --test prototypes/piano-learning-ui/ui-behavior.test.js
 * 依赖：  只用 Node 内置的 node:test / node:assert，不需要装任何东西。
 *
 * 断言的是**引擎与数据的实际状态变化**：目标组有没有前进、错音有没有被放行、
 * 时间轴有没有因为弹错而停、revision 有没有真的多出来、撤销之后当前引用指向哪一版。
 * app.js 里 1–7 节全部不碰 DOM，所以这些就是页面上跑的同一套逻辑，不是另写一份。
 *
 * DOM 层（点击、布局、窄屏溢出）不在这个文件里：没有 jsdom，硬造一个假 DOM 反而
 * 证明不了真实渲染。DOM 证据由浏览器实跑提供，见交付报告。
 */
'use strict';

const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');

const DIR = __dirname;
const app = require(path.join(DIR, 'app.js'));
const { Music, Timing, buildGroups, analyzeHand, createWaitEngine, createRhythmEngine, createScoreStore, Adapter,
  MODE_CATALOG, modeCatalog, practiceEvent, scorePracticeEvents, scoreDuet } = app;

const fixtureRaw = fs.readFileSync(path.join(DIR, 'product-contract.fixture.json'), 'utf8');
const fixture = JSON.parse(fixtureRaw);
const htmlRaw = fs.readFileSync(path.join(DIR, 'index.html'), 'utf8');
const cssRaw = fs.readFileSync(path.join(DIR, 'styles.css'), 'utf8');
const appRaw = fs.readFileSync(path.join(DIR, 'app.js'), 'utf8');

const etude = fixture.scores.find((s) => s.id === 'etude-c5');
const etudeRev = etude.revisions[0];

// ════════════════════════ 1. fixture 与内置副本 ════════════════════════

test('fixture 与 app.js 内置副本完全一致', () => {
  // 内置副本只为 file:// 打开时兜底；一旦漂移，页面看到的数据就和 fixture 不是一回事
  assert.deepStrictEqual(app.EMBEDDED_CONTRACT, fixture);
});

test('fixture 显著声明自己是模拟数据', () => {
  assert.strictEqual(fixture.simulation, true);
  assert.strictEqual(fixture.notice, app.SIM_NOTICE);
  assert.match(fixture.provenance, /不含任何第三方曲谱数据/);
  assert.strictEqual(fixture.device.connected, false);
});

test('后端接口只是提案，没有被当成真实路由', () => {
  const c = fixture.backend_contract_proposal;
  assert.strictEqual(c.status, 'PROPOSAL_NOT_FROZEN');
  assert.ok(c.endpoints.length > 0);
  // 提案路径全部带"(待定)"，防止有人照着当真路由去调
  for (const e of c.endpoints) {
    assert.match(e.path, /^\(待定\)/, `提案路径必须标待定：${e.path}`);
  }
});

// ════════════════════════ 2. 产品模式与评分核心 ════════════════════════

test('模式注册表声明能力边界，不再由页面猜模式', () => {
  assert.ok(MODE_CATALOG.length >= 7);
  assert.equal(modeCatalog('duet').duet, true);
  assert.equal(modeCatalog('demo').scoring.length, 0);
  assert.equal(modeCatalog('sight_reading').device, true);
  assert.equal(modeCatalog('unknown'), null);
});

test('统一评分区分命中、漏音、多弹和时间偏差', () => {
  const r = scorePracticeEvents({
    targets: [
      {id: 'c', pitch: 60, atMs: 1000, durationMs: 500},
      {id: 'e', pitch: 64, atMs: 1000}
    ],
    events: [
      practiceEvent('note_on', {id: 'c', pitch: 60, timeMs: 1080, player: 'solo'}),
      practiceEvent('note_off', {id: 'c', pitch: 60, timeMs: 1600, player: 'solo'}),
      practiceEvent('note_on', {pitch: 67, timeMs: 1000, player: 'solo'})
    ], evidence: 'simulated'
  });
  assert.equal(r.version, 'scoring-v1');
  assert.equal(r.totals.targets, 2);
  assert.equal(r.totals.matched, 1);
  assert.equal(r.totals.missed, 1);
  assert.equal(r.totals.extra, 1);
  assert.equal(r.matched[0].timingMs, 80);
  assert.equal(r.dimensions.duration, 98);
  assert.equal(r.evidence, 'simulated');
});

test('双人模式明确是一台钢琴的本地 A/B 输入，不要求远程同步', () => {
  assert.match(appRaw, /一台钢琴本地双人/);
  assert.match(appRaw, /当前输入归属/);
  assert.match(appRaw, /p\.duetEvents\.push\(practiceEvent/);
  assert.match(htmlRaw, /data-mode="duet"/);
});

test('双人结果展示保留 A/B、合作分和模拟证据边界', () => {
  assert.match(appRaw, /stat\('玩家 A'/);
  assert.match(appRaw, /stat\('玩家 B'/);
  assert.match(appRaw, /stat\('合作完成度'/);
  assert.match(appRaw, /屏幕模拟 · 非真琴输入/);
});

test('双人评分保留个人与合作结果，不覆盖责任归因', () => {
  const r = scoreDuet({
    targets: [
      {id: 'left', pitch: 48, atMs: 1000, player: 'A'},
      {id: 'right', pitch: 60, atMs: 1000, player: 'B'},
      {id: 'chord', pitch: 64, atMs: 1000, player: 'shared'}
    ],
    events: [
      {type: 'note_on', pitch: 48, timeMs: 1000, player: 'A'},
      {type: 'note_on', pitch: 60, timeMs: 1120, player: 'B'},
      {type: 'note_on', pitch: 64, timeMs: 1010, player: 'A'}
    ]
  });
  assert.equal(r.players.A.totals.matched, 1);
  assert.equal(r.players.B.totals.matched, 1);
  assert.equal(r.shared.totals.matched, 1);
  assert.ok(r.cooperation !== null);
  assert.match(r.note, /个人表现与合作表现/);
});

// ════════════════════════ 3. 88 键与音高 ════════════════════════

test('88 键范围是 MIDI 21–108，52 白 36 黑', () => {
  const keys = Music.keys();
  assert.strictEqual(keys.length, 88);
  assert.strictEqual(keys[0].midi, 21);
  assert.strictEqual(keys[87].midi, 108);
  assert.strictEqual(keys.filter((k) => !k.black).length, 52);
  assert.strictEqual(keys.filter((k) => k.black).length, 36);
});

test('C4 = MIDI 60，八度按科学音高记法', () => {
  assert.strictEqual(Music.name(60), 'C4');
  assert.strictEqual(Music.name(21), 'A0');
  assert.strictEqual(Music.name(108), 'C8');
  assert.strictEqual(Music.octave(60), 4);
  assert.strictEqual(Music.octave(59), 3);   // B3
  assert.strictEqual(Music.octave(72), 5);   // C5
});

test('黑白键判定正确，黑键给同音异名两个写法', () => {
  for (const m of [61, 63, 66, 68, 70]) { assert.ok(Music.isBlack(m), `${m} 应是黑键`); }
  for (const m of [60, 62, 64, 65, 67, 69, 71]) { assert.ok(!Music.isBlack(m), `${m} 应是白键`); }
  assert.strictEqual(Music.nameBoth(61), 'C#4 / Db4');
  assert.strictEqual(Music.nameBoth(60), 'C4');
});

test('黑键挂在左边白键的边界上，不是横向等距第 n 格', () => {
  const keys = Music.keys();
  const byMidi = Object.fromEntries(keys.map((k) => [k.midi, k]));
  // C4 白键序号 n，则 C#4 也记 n（挂在 C4 右边界），D4 是 n+1
  assert.strictEqual(byMidi[61].whiteIndex, byMidi[60].whiteIndex);
  assert.strictEqual(byMidi[62].whiteIndex, byMidi[60].whiteIndex + 1);
  // E4→F4 之间没有黑键，两个白键序号连续
  assert.strictEqual(byMidi[65].whiteIndex, byMidi[64].whiteIndex + 1);
});

test('LED 映射不给公式，只说必须实测', () => {
  const m = Music.ledMappingFor(60);
  assert.strictEqual(m.mapped, false);
  assert.match(m.reason, /实测/);
  // 源码里不得出现 midi*2 之类的固定灯位公式
  assert.ok(!/\*\s*2\s*\+|2\s*\*\s*\(?\s*midi/.test(appRaw), 'app.js 不得出现 2*n 灯位公式');
});

// ════════════════════════ 3. 时间换算 ════════════════════════

test('tick → 秒按 tempo map 分段积分', () => {
  // 480 PPQ，500000us/四分音符 = 120BPM，一个四分音符 0.5s
  assert.strictEqual(Timing.tickToSeconds(etude.tempo_map, etude.ppq, 480), 0.5);
  assert.strictEqual(Timing.tickToSeconds(etude.tempo_map, etude.ppq, 1920), 2);
  assert.strictEqual(Timing.tickToSeconds(etude.tempo_map, etude.ppq, 9600), 10);
});

test('多段 tempo map 不被单一 BPM 抹平', () => {
  const map = [{ tick: 0, us_per_quarter: 500000 }, { tick: 960, us_per_quarter: 1000000 }];
  // 前 960 tick 走 2 拍 = 1s；再 480 tick 用一半速度 = 1s
  assert.strictEqual(Timing.tickToSeconds(map, 480, 960), 1);
  assert.strictEqual(Timing.tickToSeconds(map, 480, 1440), 2);
});

test('速度倍率只拉长时长，tick 不变', () => {
  const sec = Timing.tickToSeconds(etude.tempo_map, etude.ppq, 9600);
  assert.strictEqual(Timing.scaledSeconds(sec, 0.5), 20);
  assert.strictEqual(Timing.scaledSeconds(sec, 1), 10);
});

test('秒 → tick 与 tick → 秒可互相还原', () => {
  const t = Timing.secondsToTick(etude.tempo_map, etude.ppq, 2);
  assert.strictEqual(t, 1920);
  assert.strictEqual(Timing.tickToSeconds(etude.tempo_map, etude.ppq, t), 2);
});

test('超出全曲长度的时间定位返回超范围，不硬凑一个 tick', () => {
  const t = Timing.secondsToTick(etude.tempo_map, etude.ppq, 240); // 4 分钟
  assert.ok(t === null || t > etude.total_ticks,
    '4:00 必须落在这首 10 秒短段之外');
});

test('拍号分母为 8 时一拍不是四分音符', () => {
  const meter = [{ tick: 0, numerator: 6, denominator: 8 }];
  const r = Timing.tickToBarBeat(meter, 480, 0);
  assert.strictEqual(r.meter, '6/8');
  assert.strictEqual(r.ticksPerBar, 480 * 4 / 8 * 6);  // 一拍 240 tick，一小节 6 拍
  assert.strictEqual(Timing.tickToBarBeat(meter, 480, 240).beat, 2);
  assert.strictEqual(Timing.tickToBarBeat(meter, 480, 1440).bar, 2);
});

// ════════════════════════ 4. 目标组（和弦） ════════════════════════

test('同一起点的音符合成一组，三个音是和弦', () => {
  const groups = buildGroups(etudeRev.notes, 'both');
  const chord = groups.find((g) => g.tick === 3840);
  assert.deepStrictEqual(chord.pitches, [60, 64, 67]);
  assert.strictEqual(chord.isChord, true);
  assert.strictEqual(chord.pitches.length, 3);
});

test('分手过滤按人工标注的 hand 字段，不按轨道号', () => {
  const hands = fixture.scores.find((s) => s.id === 'etude-hands');
  const rev = hands.revisions[0];
  const rightOnly = buildGroups(rev.notes, 'R');
  const leftOnly = buildGroups(rev.notes, 'L');
  const all = buildGroups(rev.notes, 'both');
  const rPitches = rightOnly.flatMap((g) => g.pitches);
  const lPitches = leftOnly.flatMap((g) => g.pitches);
  assert.ok(rPitches.length > 0 && lPitches.length > 0);
  assert.ok(rPitches.every((p) => rev.notes.some((n) => n.pitch === p && n.hand === 'R')));
  assert.ok(lPitches.every((p) => rev.notes.some((n) => n.pitch === p && n.hand === 'L')));
  assert.ok(all.length <= rightOnly.length + leftOnly.length);
});

// ════════════════════════ 5. 等待模式 ════════════════════════

function chordEngine(extra) {
  return createWaitEngine(Object.assign({
    groups: [
      { index: 0, tick: 0, pitches: [60, 64, 67], isChord: true },
      { index: 1, tick: 960, pitches: [60, 64, 67], isChord: true },   // 同一个和弦重复
      { index: 2, tick: 1920, pitches: [67], isChord: false },
      { index: 3, tick: 2400, pitches: [67], isChord: false }          // 同一个单音重复
    ]
  }, extra || {}));
}

test('等待模式：和弦要按齐才前进', () => {
  const e = chordEngine();
  assert.strictEqual(e.state.cursor, 0);
  e.noteOn(60);
  assert.strictEqual(e.state.cursor, 0, '只按一个音不能前进');
  e.noteOn(64);
  assert.strictEqual(e.state.cursor, 0, '按两个音仍不能前进');
  e.noteOn(67);
  assert.strictEqual(e.state.cursor, 1, '三个音按齐才前进');
  assert.strictEqual(e.state.completed, 1);
});

test('等待模式：错音不放行，也不清掉已经按对的音', () => {
  const e = chordEngine();
  e.noteOn(60);
  e.noteOn(64);
  const before = Object.keys(e.state.satisfied).length;
  e.noteOn(62);                       // D4 不在这一组里
  assert.strictEqual(e.state.lastEvent, 'wrong');
  assert.strictEqual(e.state.cursor, 0, '错音不能前进');
  assert.strictEqual(e.state.wrongCount, 1);
  assert.strictEqual(Object.keys(e.state.satisfied).length, before, '已按对的目标必须保留');
  e.noteOff(62);
  e.noteOn(67);
  assert.strictEqual(e.state.cursor, 1, '松开错音后补齐仍应前进');
});

test('等待模式：目标音在整组完成时必须还按着', () => {
  const e = chordEngine();
  e.noteOn(60);
  e.noteOn(64);
  e.noteOff(60);                      // 提前松开一个
  assert.strictEqual(e.state.satisfied[60], undefined);
  e.noteOn(67);
  assert.strictEqual(e.state.cursor, 0, '有目标音已松开，不能算按齐');
  e.noteOn(60);
  assert.strictEqual(e.state.cursor, 1, '重新按住后才通过');
});

test('等待模式：重复和弦必须先释放再重按，按着不放不会自动过关', () => {
  const e = chordEngine();
  e.noteOn(60); e.noteOn(64); e.noteOn(67);
  assert.strictEqual(e.state.cursor, 1, '第一组已过');
  // 手指一直按着不动：第二组三个音全被标成"要先松开"
  assert.deepStrictEqual(Object.keys(e.state.blocked).map(Number).sort((a, b) => a - b), [60, 64, 67]);
  assert.strictEqual(e.state.cursor, 1, '按着不放不能自动过第二组');
  e.noteOff(60); e.noteOff(64); e.noteOff(67);
  assert.strictEqual(Object.keys(e.state.blocked).length, 0);
  assert.strictEqual(e.state.cursor, 1, '只松开还不算完成');
  e.noteOn(60); e.noteOn(64); e.noteOn(67);
  assert.strictEqual(e.state.cursor, 2, '重新按齐才前进');
});

test('等待模式：重复单音同样要先释放再重按', () => {
  const e = chordEngine();
  e.noteOn(60); e.noteOn(64); e.noteOn(67);
  e.noteOff(60); e.noteOff(64); e.noteOff(67);
  e.noteOn(60); e.noteOn(64); e.noteOn(67);
  assert.strictEqual(e.state.cursor, 2);
  e.noteOff(60); e.noteOff(64);
  // 第 2 组目标是 G4(67)，此刻 67 还按着 → 被标 blocked
  assert.strictEqual(e.state.blocked[67], true);
  assert.strictEqual(e.state.cursor, 2, '按着 G4 不放不能过');
  e.noteOff(67);
  e.noteOn(67);
  assert.strictEqual(e.state.cursor, 3, '松开重按才过第 3 组');
  assert.strictEqual(e.state.blocked[67], true, '第 4 组同样是 G4，又被标成要先松开');
  e.noteOff(67);
  e.noteOn(67);
  assert.strictEqual(e.state.finished, true);
});

test('等待模式：踏板不能代替手指按目标音', () => {
  const e = chordEngine();
  e.noteOn(60);
  e.noteOn(64);
  e.pedal(127);                       // 踩到底
  assert.strictEqual(e.state.pedalDown, true);
  assert.strictEqual(e.state.cursor, 0, '踩踏板不能让这一组通过');
  assert.strictEqual(Object.keys(e.state.satisfied).length, 2, '踏板不能算作第三个目标音');
  assert.strictEqual(e.state.satisfied[67], undefined);
  e.pedal(0);
  assert.strictEqual(e.state.pedalDown, false);
  assert.strictEqual(e.state.cursor, 0);
});

test('等待模式：踏板踩着也不能让松开的目标音继续算数', () => {
  const e = chordEngine();
  e.pedal(127);
  e.noteOn(60); e.noteOn(64); e.noteOn(67);
  assert.strictEqual(e.state.cursor, 1);
  e.noteOff(60); e.noteOff(64); e.noteOff(67);   // 踏板还踩着，声音会延续
  e.noteOn(60); e.noteOn(64);
  assert.strictEqual(e.state.cursor, 1, '踏板延音不能替补第三个音');
  e.noteOn(67);
  assert.strictEqual(e.state.cursor, 2);
});

test('等待模式小结不给节奏总分', () => {
  const e = chordEngine();
  const s = e.summary();
  assert.strictEqual(s.mode, 'wait');
  assert.ok(!('score' in s), '等待模式不应该有总分字段');
  assert.match(s.note, /不评价节奏/);
});

test('等待模式用真实曲目的目标组也能跑通', () => {
  const groups = buildGroups(etudeRev.notes, 'R');
  const e = createWaitEngine({ groups });
  assert.strictEqual(groups.length, 12);
  for (const g of groups) {
    for (const p of g.pitches) { if (e.state.held[p]) { e.noteOff(p); } }
    for (const p of g.pitches) { e.noteOn(p); }
  }
  assert.strictEqual(e.state.finished, true);
  assert.strictEqual(e.state.completed, groups.length);
  assert.strictEqual(e.state.wrongCount, 0);
});

// ════════════════════════ 6. 节奏模式 ════════════════════════

function rhythmEngine() {
  return createRhythmEngine({
    targets: [
      { id: 't1', pitch: 60, atMs: 0 },
      { id: 't2', pitch: 62, atMs: 500 },
      { id: 't3', pitch: 64, atMs: 1000 }
    ],
    totalMs: 2000,
    windowMs: 180
  });
}

test('节奏模式：弹错不停时间轴', () => {
  const e = rhythmEngine();
  e.start();
  e.advance(500);
  const t0 = e.state.timeMs;
  e.noteOn(71);                        // 完全不相干的音
  assert.strictEqual(e.state.lastEvent, 'extra');
  assert.strictEqual(e.state.extra, 1);
  assert.strictEqual(e.state.timeMs, t0, '错音本身不推进时间');
  e.advance(300);
  assert.strictEqual(e.state.timeMs, t0 + 300, '错音之后时间轴照常前进');
  assert.strictEqual(e.state.running, true, '错音不会把 running 关掉');
  assert.strictEqual(e.state.pausedByUser, false, '错音不会触发暂停');
});

test('节奏模式：只有用户暂停会停住时间轴', () => {
  const e = rhythmEngine();
  e.start();
  e.advance(200);
  e.pauseByUser();
  const t = e.state.timeMs;
  e.advance(500);
  assert.strictEqual(e.state.timeMs, t, '暂停期间时间不走');
  e.resume();
  e.advance(500);
  assert.strictEqual(e.state.timeMs, t + 500, '恢复后继续走');
});

test('节奏模式：窗口内命中、窗口外算多弹、过窗口算漏音', () => {
  const e = rhythmEngine();
  e.start();
  e.advance(500);
  e.noteOn(62);                        // 正好在 t2 的时间点
  assert.strictEqual(e.state.matched, 1);
  assert.strictEqual(e.targets.find((t) => t.id === 't2').errMs, 0);
  e.advance(400);                      // 900ms：t3 在 1000ms，还没到窗口外
  e.noteOn(64);
  assert.strictEqual(e.state.matched, 2, '900ms 打 1000ms 的目标在 ±180ms 内');
  e.advance(600);                      // 1500ms，t1 早就过窗口
  assert.strictEqual(e.state.missed, 1, 't1 从没弹过，应记漏音');
});

test('节奏模式对外只给参考反馈，写明算法与时钟来源', () => {
  const e = rhythmEngine();
  const s = e.summary();
  assert.strictEqual(s.label, '参考反馈');
  assert.strictEqual(s.clock, 'prototype-simulated');
  assert.ok(s.algorithm.length > 0);
  assert.match(s.note, /不是客观音乐水平/);
  assert.ok(!('score' in s), '不给伪装成客观水平的总分');
});

test('等待模式与节奏模式对同一串错音的反应确实不同', () => {
  const w = chordEngine();
  w.noteOn(62);
  const waitAdvanced = w.state.cursor !== 0;

  const r = rhythmEngine();
  r.start();
  const before = r.state.timeMs;
  r.noteOn(71);
  r.advance(300);
  const rhythmMoved = r.state.timeMs > before;

  assert.strictEqual(waitAdvanced, false, '等待模式遇错音停在原地');
  assert.strictEqual(rhythmMoved, true, '节奏模式遇错音时间照走');
});

// ════════════════════════ 7. revision / 改谱 ════════════════════════

test('改谱：提案只给 diff，不改当前版本', () => {
  const store = createScoreStore(etude);
  const before = store.notes().find((n) => n.id === 'n3').pitch;
  const res = store.propose({ noteId: 'n3', field: 'pitch', to: 65 });
  assert.strictEqual(res.ok, true);
  assert.strictEqual(res.patch.before, 64);
  assert.strictEqual(res.patch.after, 65);
  assert.strictEqual(res.patch.before_name, 'E4');
  assert.strictEqual(res.patch.after_name, 'F4');
  assert.strictEqual(store.notes().find((n) => n.id === 'n3').pitch, before,
    '还没确认，音符不能被改');
  assert.strictEqual(store.revisions.length, 1, '还没确认，不能多出版本');
});

test('改谱：确认后生成新版本，只改那一个音，时值不动', () => {
  const store = createScoreStore(etude);
  const durBefore = store.notes().find((n) => n.id === 'n3').duration_tick;
  const othersBefore = store.notes().filter((n) => n.id !== 'n3').map((n) => n.pitch);
  store.propose({ noteId: 'n3', field: 'pitch', to: 65 });
  const r = store.confirm();
  assert.strictEqual(r.ok, true);
  assert.strictEqual(store.revisions.length, 2);
  assert.strictEqual(store.currentId(), r.revision.id);
  assert.strictEqual(store.notes().find((n) => n.id === 'n3').pitch, 65);
  assert.strictEqual(store.notes().find((n) => n.id === 'n3').duration_tick, durBefore, '时值不变');
  assert.deepStrictEqual(store.notes().filter((n) => n.id !== 'n3').map((n) => n.pitch), othersBefore,
    '其它音符不受影响');
});

test('改谱：撤销回到父版本，但新版本不被删除', () => {
  const store = createScoreStore(etude);
  store.propose({ noteId: 'n3', field: 'pitch', to: 65 });
  const created = store.confirm().revision.id;
  const u = store.undo();
  assert.strictEqual(u.ok, true);
  assert.strictEqual(store.currentId(), 'r1');
  assert.strictEqual(store.notes().find((n) => n.id === 'n3').pitch, 64, '回到原来的 E4');
  assert.strictEqual(store.revisions.length, 2, '撤销不删除任何版本');
  assert.ok(store.revisions.some((r) => r.id === created));
  const again = store.undo();
  assert.strictEqual(again.ok, false, 'r1 没有父版本，不能再撤销');
});

test('改谱：r1 是不可变的，改 r2 不会污染 r1', () => {
  const store = createScoreStore(etude);
  store.propose({ noteId: 'n3', field: 'pitch', to: 65 });
  store.confirm();
  const r1 = store.revisions.find((r) => r.id === 'r1');
  const r2 = store.revisions.find((r) => r.id === 'r2');
  assert.strictEqual(r1.notes.find((n) => n.id === 'n3').pitch, 64);
  assert.strictEqual(r2.notes.find((n) => n.id === 'n3').pitch, 65);
  // 原始 fixture 对象也不能被就地改
  assert.strictEqual(etudeRev.notes.find((n) => n.id === 'n3').pitch, 64);
});

test('改谱：越界、未知 note ID、非音高字段一律拒绝', () => {
  const store = createScoreStore(etude);
  assert.strictEqual(store.propose({ noteId: 'n3', field: 'pitch', to: 200 }).ok, false);
  assert.strictEqual(store.propose({ noteId: 'n3', field: 'pitch', to: 20 }).ok, false);
  assert.strictEqual(store.propose({ noteId: '不存在', field: 'pitch', to: 65 }).ok, false);
  assert.strictEqual(store.propose({ noteId: 'n3', field: 'start_tick', to: 0 }).ok, false);
  assert.strictEqual(store.revisions.length, 1, '被拒的提案不能产生版本');
});

test('改谱：base revision 变了之后旧提案不能确认（乐观锁）', () => {
  const store = createScoreStore(etude);
  store.propose({ noteId: 'n3', field: 'pitch', to: 65 });
  const stale = store.pending();
  store.confirm();
  // 手工塞回一条基于 r1 的旧提案，模拟并发
  store.propose({ noteId: 'n4', field: 'pitch', to: 66 });
  store.pending().base_revision = stale.base_revision;
  const r = store.confirm();
  assert.strictEqual(r.ok, false);
  assert.match(r.reason, /乐观锁|版本/);
});

// ════════════════════════ 8. adapter ════════════════════════

test('节奏目标由 tempo map 换算，不是画面位置', () => {
  const targets = Adapter.rhythmTargets(etude, etudeRev, 'R', 1);
  assert.strictEqual(targets[0].atMs, 0);
  assert.strictEqual(targets.find((t) => t.id === 'n5').atMs, 2000);   // tick 1920 = 2s
  const half = Adapter.rhythmTargets(etude, etudeRev, 'R', 0.5);
  assert.strictEqual(half.find((t) => t.id === 'n5').atMs, 4000, '50% 速度时长翻倍');
});

test('adapter 按 hand 过滤', () => {
  const hands = fixture.scores.find((s) => s.id === 'etude-hands');
  const rev = hands.revisions[0];
  const r = Adapter.rhythmTargets(hands, rev, 'R', 1);
  assert.ok(r.length > 0);
  assert.ok(r.every((t) => rev.notes.find((n) => n.id === t.id).hand === 'R'));
});

// ════════════════════════ 9. 页面与文案约束 ════════════════════════

test('模拟标识写在 sticky 的 appbar 里，不会被滚走', () => {
  assert.ok(htmlRaw.includes(app.SIM_NOTICE), 'index.html 必须内置模拟标识文案');
  const barIdx = htmlRaw.indexOf('class="simbar"');
  const headerEnd = htmlRaw.indexOf('</header>');
  assert.ok(barIdx > 0 && barIdx < headerEnd, '模拟标识必须在 header 内');
  assert.match(cssRaw, /\.appbar\s*\{[^}]*position:\s*sticky/, 'appbar 必须 sticky');
});

test('设置页给出质检优先的分层调试顺序与证据边界', () => {
  assert.ok(htmlRaw.includes('id="maintPipeline"'));
  assert.match(appRaw, /质检.*基础 Demo.*单人练习.*曲谱与截图.*同琴双人.*复杂功能/s);
  assert.match(appRaw, /ACK 不能替代实体灯目测/);
  assert.match(appRaw, /不做联网房间/);
});

test('单人练习自测挂到设置页，并驱动第03层状态', () => {
  assert.ok(htmlRaw.includes('id="maintPracticeTest"'));
  assert.match(appRaw, /function runOfflinePracticeChecks\(\)/);
  assert.match(appRaw, /function renderOfflinePracticeTest\(\)/);
  assert.match(appRaw, /var practiceChecks = runOfflinePracticeChecks\(\)/);
  assert.match(appRaw, /可离线验收 · 单人自测 PASS/);
  assert.match(appRaw, /practiceReady \? 'ready' : 'blocked'/);
});

test('同琴双人自测挂到设置页，并驱动第05层状态', () => {
  assert.ok(htmlRaw.includes('id="maintDuetTest"'));
  assert.match(appRaw, /function runOfflineDuetChecks\(\)/);
  assert.match(appRaw, /function renderOfflineDuetTest\(\)/);
  assert.match(appRaw, /var duetChecks = runOfflineDuetChecks\(\)/);
  assert.match(appRaw, /可离线验收 · 双人自测 PASS/);
  assert.match(appRaw, /duetReady \? 'ready' : 'blocked'/);
});

test('截图契约自测挂到设置页，并驱动第04层状态', () => {
  assert.ok(htmlRaw.includes('id="maintScreenshotTest"'));
  assert.match(appRaw, /function runOfflineScreenshotChecks\(\)/);
  assert.match(appRaw, /function renderOfflineScreenshotTest\(\)/);
  assert.match(appRaw, /var screenshotChecks = runOfflineScreenshotChecks\(\)/);
  assert.match(appRaw, /可离线验收 · 截图契约 PASS/);
  assert.match(appRaw, /screenshotReady \? 'ready' : 'blocked'/);
});

test('复杂功能边界自测挂到设置页，并驱动第06层状态', () => {
  assert.ok(htmlRaw.includes('id="maintComplexTest"'));
  assert.match(appRaw, /function runOfflineComplexChecks\(\)/);
  assert.match(appRaw, /function renderOfflineComplexTest\(\)/);
  assert.match(appRaw, /var complexChecks = runOfflineComplexChecks\(\)/);
  assert.match(appRaw, /边界自测 PASS · 仍有能力未接入/);
  assert.match(appRaw, /complexReady \? 'simulated' : 'blocked'/);
});

test('设置页测试卡在手机和平板窄屏不会横向撑破', () => {
  assert.match(cssRaw, /\.debug-test \{[^}]*min-width:\s*0/);
  assert.match(cssRaw, /\.debug-test__head[^}]*flex-wrap:\s*wrap/);
  assert.match(cssRaw, /@media \(max-width: 380px\)/);
  assert.match(cssRaw, /\.debug-test__row \{ display: grid;/);
});

test('底部导航是四项产品入口，设备维护不在其中', () => {
  const navs = [...htmlRaw.matchAll(/data-screen="([a-z]+)"/g)].map((m) => m[1]);
  assert.deepStrictEqual(navs, ['home', 'library', 'practice', 'lessons']);
  assert.ok(!navs.includes('maint'), '设备维护必须是二级入口');
  assert.ok(htmlRaw.includes('id="btnMaint"'), '维护入口放在顶栏');
});

test('页面不引外部资源、不发外部请求、不读文件内容', () => {
  for (const bad of ['http://', 'https://', '<iframe', 'cdn.', 'XMLHttpRequest', 'FileReader', 'navigator.sendBeacon']) {
    assert.ok(!htmlRaw.includes(bad), `index.html 不应出现 ${bad}`);
    assert.ok(!appRaw.includes(bad), `app.js 不应出现 ${bad}`);
  }
  // 唯一的 fetch 是同目录下的 fixture
  const fetches = [...appRaw.matchAll(/fetch\(\s*(['"])(.*?)\1/g)].map((m) => m[2]);
  assert.deepStrictEqual(fetches, ['./product-contract.fixture.json']);
});

test('文件入口不把"选择文件"说成导入成功', () => {
  assert.ok(appRaw.includes('这不是导入成功'), '必须明确否认导入成功');
  assert.ok(!/导入成功|上传成功|解析完成/.test(htmlRaw), 'HTML 不得出现成功文案');
  const audio = fixture.import_channels.find((c) => c.id === 'audio');
  assert.strictEqual(audio.status, '暂不支持');
});

test('触区不小于 44px，正文 16px', () => {
  assert.match(cssRaw, /--tap:\s*44px/);
  assert.match(cssRaw, /font:\s*16px/);
  assert.match(cssRaw, /min-height:\s*var\(--tap\)/);
});

test('设计 token 与背景的对比度达到 WCAG AA', () => {
  function hex(v) {
    const m = new RegExp('--' + v + ':\\s*(#[0-9a-fA-F]{6})').exec(cssRaw);
    assert.ok(m, `styles.css 里应有 --${v}`);
    return m[1];
  }
  function lum(h) {
    const c = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255)
      .map((v) => (v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4)));
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
  }
  function ratio(a, b) {
    const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
    return (x + 0.05) / (y + 0.05);
  }
  const bg = hex('bg');
  for (const token of ['ink', 'amber', 'cyan', 'muted']) {
    const r = ratio(hex(token), bg);
    assert.ok(r >= 4.5, `--${token} 与 --bg 的对比度 ${r.toFixed(2)} 应 ≥ 4.5`);
  }
  // 琥珀按钮上的深色字
  const btn = ratio(hex('amber'), '#1a1208');
  assert.ok(btn >= 4.5, `琥珀按钮文字对比度 ${btn.toFixed(2)} 应 ≥ 4.5`);
});

test('和弦叫和弦，不叫"一个调"', () => {
  const chord = fixture.lessons.find((l) => l.id === 'l-chord-c');
  assert.deepStrictEqual(chord.task.targets, [60, 64, 67]);
  assert.match(chord.task.hint, /和弦/);
  assert.match(chord.task.hint, /不是「一个调」|不是"一个调"/);

  // "一个调"只允许出现在否定句里。逐处检查前文，避免把正确的解释句也当违规。
  const corpus = appRaw + '\n' + htmlRaw + '\n' + fixtureRaw;
  for (const m of corpus.matchAll(/一个调/g)) {
    const before = corpus.slice(Math.max(0, m.index - 12), m.index);
    assert.match(before, /不是|非/, `"一个调" 必须出现在否定句里，实际上文："${before}"`);
  }
});

test('按键映射与曲谱移调严格分开', () => {
  const mi = fixture.maintenance.mapping_issue;
  assert.strictEqual(mi.branches.length, 2);
  const ids = mi.branches.map((b) => b.id).sort();
  assert.deepStrictEqual(ids, ['led', 'transpose']);

  const transpose = mi.branches.find((b) => b.id === 'transpose');
  const led = mi.branches.find((b) => b.id === 'led');

  // 输入侧诊断：绝不移调曲库、绝不产出 score revision
  assert.match(transpose.never, /绝不/);
  assert.match(transpose.never, /移调/);
  assert.ok(!transpose.produces.includes('revision'), '输入诊断不得产出 score revision');

  // LED 校准：只写设备校准，且明确拒绝固定公式
  assert.match(led.never, /绝不/);
  assert.match(led.never, /2\*n/, 'LED 分支必须明确拒绝 MIDI→2*n 公式');
  assert.ok(led.produces.includes('calibration_revision'));
  assert.match(led.produces, /不动曲谱/);

  // 两条分支的产出必须不同，不能混成一件事
  assert.notStrictEqual(transpose.produces, led.produces);
  assert.notStrictEqual(transpose.kind, led.kind);
});

test('没有实现的能力不写成可用', () => {
  // 试听在没解锁前必须禁用并给理由
  assert.ok(appRaw.includes('需要你点一下才能出声'), '未解锁时要说明原因');
  assert.ok(appRaw.includes('这是浏览器合成音，不是钢琴发声'), '出声时必须声明不是琴');
  assert.ok(appRaw.includes('Audio.unlocked'), '试听必须走解锁开关');
  // 设备恒为未连接
  assert.strictEqual(fixture.device.connected, false);
});

test('检索演示不编造真实来源或下载成功', () => {
  const d = fixture.search_demo;
  assert.match(d.disclaimer, /没有发起任何网络请求/);
  for (const c of d.candidates) {
    assert.ok(['待核查', '需购买', '无授权证据'].includes(c.license_status), c.license_status);
    assert.match(c.license_note, /模拟条目/);
  }
  assert.ok(d.alternatives.length >= 2, '没结果时必须给替代方案');
  assert.ok(!/下载成功|已下载|已入库/.test(JSON.stringify(d)));
});

// ═══════════════════════ 10. 独立验收 F1 复验的 8 项修复 ═══════════════════════
// 每条都先在旧代码上复现过（见交付回复里的 repro-before 记录），这里锁住修复后的行为。

const unlabeled = fixture.scores.find((s) => s.id === 'import-unlabeled');
const unlabeledRev = unlabeled.revisions[0];

// ── 修复 1：音频可取消 ──────────────────────────────────────
test('修复1 Audio 暴露 stopAll，排程的节点都登记，停止入口统一', () => {
  assert.ok(appRaw.includes('stopAll: function'), 'Audio 必须提供 stopAll');
  assert.ok(appRaw.includes('Audio._track(osc, gain)'), '排程的节点必须登记');
  assert.strictEqual((appRaw.match(/Audio\._track\(osc, gain\)/g) || []).length, 2,
    'tone 与 sequence 都要登记');
  assert.ok(appRaw.includes('function resetPracticeRuntime'), '必须有统一的停止入口');
  assert.ok(/if \(S\.screen === 'practice' && name !== 'practice'\) \{[\s\S]{0,80}resetPracticeRuntime\(\)/.test(appRaw),
    '离开练习页必须停');
  assert.ok(/visibilitychange[\s\S]{0,200}resetPracticeRuntime\(\)/.test(appRaw),
    '切后台必须停');
  assert.ok(appRaw.includes("window.addEventListener('pagehide', resetPracticeRuntime)"),
    'pagehide 也要停');
});

test('修复1 sequence 的时长已是秒，不再二次除以 speed', () => {
  assert.ok(!/Audio\.sequence\(seq, 1\)/.test(appRaw), '不应再传多余的 speed 参数');
  assert.ok(/sequence: function \(notes\) \{/.test(appRaw));
});

// ── 修复 2：切曲重建上下文 ──────────────────────────────────
test('修复2 练习上下文指纹包含曲目/版本/模式/手别/速度/循环', () => {
  const fn = appRaw.slice(appRaw.indexOf('function practiceCtxKey'));
  const body = fn.slice(0, fn.indexOf('\n  }'));
  for (const k of ['p.scoreId', 'rev ? rev.id', 'p.mode', 'p.hand', 'p.speed', 'p.loopOn']) {
    assert.ok(body.includes(k), '上下文指纹缺少 ' + k);
  }
  assert.ok(appRaw.includes('function ensureEngine'), '必须有重建兜底');
  const op = appRaw.slice(appRaw.indexOf('function openPractice'));
  assert.ok(op.slice(0, op.indexOf('\n  }')).includes('buildEngine()'),
    'openPractice 必须重建 engine');
  const rp = appRaw.slice(appRaw.indexOf('function renderPractice'));
  assert.ok(rp.slice(0, 200).includes('ensureEngine()'), 'renderPractice 要兜底');
});

// ── 修复 3：A–B 循环真回绕，且绑定曲目 ──────────────────────
test('修复3 等待模式循环真的回绕，不是跑完就 finished', () => {
  const groups = [
    { index: 0, tick: 0, pitches: [60] },
    { index: 1, tick: 480, pitches: [62] }
  ];
  const e = createWaitEngine({ groups, loop: true });
  e.noteOn(60); e.noteOff(60);
  e.noteOn(62);
  // 回绕就发生在这一次 noteOn 上，要在后续 noteOff 覆盖 lastEvent 之前断言
  assert.strictEqual(e.state.lastEvent, 'loop');
  assert.match(e.state.message, /循环回到选区开头/);
  e.noteOff(62);
  assert.strictEqual(e.state.finished, false, '循环模式不应结束');
  assert.strictEqual(e.state.laps, 1, '应记一遍');
  assert.strictEqual(e.state.cursor, 0, '应回到选区第一组');
});

test('修复3 回绕后按住不放的目标仍要先松开', () => {
  const groups = [
    { index: 0, tick: 0, pitches: [60] },
    { index: 1, tick: 480, pitches: [62] }
  ];
  const e = createWaitEngine({ groups, loop: true });
  e.noteOn(60); e.noteOff(60);
  e.noteOn(62);                       // 不松手就完成第 2 组，触发回绕
  assert.strictEqual(e.state.cursor, 0);
  e.noteOn(60);
  assert.strictEqual(e.state.cursor, 1, '第二圈的 C4 是新按下，应通过');
  assert.strictEqual(e.state.blocked[62], true, '还按着的 D4 必须先松开');
  e.noteOff(62);
  e.noteOn(62);
  assert.strictEqual(e.state.laps, 2, '第二圈也跑完了');
});

test('修复3 不开循环时行为不变，跑完就 finished', () => {
  const e = createWaitEngine({ groups: [{ index: 0, tick: 0, pitches: [60] }] });
  e.noteOn(60);
  assert.strictEqual(e.state.finished, true);
  assert.strictEqual(e.state.laps, 0);
});

test('修复3 节奏模式循环把时钟拨回 A 并重置区间内目标', () => {
  const e = createRhythmEngine({
    targets: [
      { id: 'a', pitch: 60, atMs: 100 },
      { id: 'b', pitch: 62, atMs: 600 },
      { id: 'out', pitch: 64, atMs: 2000 }
    ],
    totalMs: 3000,
    loopMs: { start: 0, end: 1000 },
    windowMs: 180
  });
  // 【期望已更正 · 2026-09-09】原来这里断言越过 B 之后 timeMs 回到 0，
  // 等于把跨过 B 的那 50ms 余量丢掉，是错误期望（二次复验指出）。
  // 反例保留原样，只把期望改成可独立算出来的值：
  //   走过的总时间 = 100 + 950 = 1050ms，区间长度 1000ms
  //   → 圈数 = floor(1050 / 1000) = 1，余量 = 1050 % 1000 = 50ms
  // 期望写成字面量：用和实现同一条公式去算期望，等于拿实现验证实现。
  // 手算过程：走过 100+950=1050ms，区间长 1000ms → 跨 1 圈，余 50ms。
  const EXPECT_LAPS = 1;
  const EXPECT_TIME = 50;

  assert.strictEqual(e.state.timeMs, 0, '起点应是 A');
  // 区间外的目标根本不该进入这台引擎（选区冻结）
  assert.strictEqual(e.targets.length, 2, '只有 [0,1000) 内的两个目标');
  assert.strictEqual(e.targets.find((t) => t.id === 'out'), undefined,
    '2000ms 的目标在选区外，不参与计分');
  assert.strictEqual(e.summary().targets, 2);

  e.start();
  e.advance(100);
  e.noteOn(60);
  assert.strictEqual(e.state.matched, 1);
  e.advance(950);                     // 越过 B 点
  assert.strictEqual(e.state.laps, EXPECT_LAPS, '跨过 B 一次');
  assert.strictEqual(e.state.timeMs, EXPECT_TIME, '余量必须保留，不能粗暴归零');
  assert.strictEqual(e.state.finished, false, '循环里不会结束');
  assert.strictEqual(e.targets.find((t) => t.id === 'a').matched, false, '区间内目标应重置');
  // 这一圈没弹的 b（600ms）必须在过 B 时结算成漏音，不能凭空消失
  assert.strictEqual(e.state.missed, 1, '未弹的 b 记一次漏音');

  e.advance(100);                     // 50 → 150ms
  e.noteOn(60);
  assert.strictEqual(e.state.matched, 2, '第二圈可以再次命中');
});

test('修复3 循环区间绑定曲目与版本', () => {
  assert.ok(appRaw.includes('function activeLoop'), '必须有绑定校验');
  const fn = appRaw.slice(appRaw.indexOf('function activeLoop'));
  const body = fn.slice(0, fn.indexOf('\n  }'));
  assert.ok(body.includes('lp.scoreId !== sc.id'), '换曲要失效');
  assert.ok(body.includes('lp.revisionId'), '换版本要失效');
  assert.ok(/S\.loop = \{[\s\S]{0,60}scoreId:/.test(appRaw), '设置循环时要记下 scoreId');
});

// ── 修复 4：踏板课不宣称听得到延音 ──────────────────────────
test('修复4 踏板模式不发声，也不声称声音还在', () => {
  assert.ok(/Audio\.unlocked && p\.mode !== 'pedal'/.test(appRaw),
    '踏板模式不应播那个 0.35 秒的短音');
  assert.ok(!appRaw.includes('踏板还踩着，所以声音还在'), '删掉不实的听觉描述');
  assert.ok(appRaw.includes('本原型没有合成踏板延音'), '必须说明没有合成延音');
  const lesson = fixture.lessons.find((l) => l.id === 'l-pedal');
  assert.strictEqual(lesson.task.audio, 'not_implemented');
  assert.match(lesson.task.hint, /没有合成踏板延音/);
});

// ── 修复 5：空目标不是练完 ──────────────────────────────────
test('修复5 零目标组时 empty=true 且 finished 永远为 false', () => {
  const e = createWaitEngine({ groups: [] });
  assert.strictEqual(e.state.empty, true);
  assert.strictEqual(e.state.finished, false, '没有目标不等于练完');
  const s = e.summary();
  assert.strictEqual(s.empty, true);
  assert.strictEqual(s.groupsDone, 0);
  assert.match(s.note, /不构成完成/);
});

test('修复5 节奏模式零目标不开始、不给成绩', () => {
  const e = createRhythmEngine({ targets: [], totalMs: 1000 });
  assert.strictEqual(e.state.empty, true);
  e.start();
  assert.strictEqual(e.state.running, false, '空目标不应启动时钟');
  assert.strictEqual(e.state.lastEvent, 'empty');
  assert.match(e.summary().note, /不构成完成/);
});

test('修复5 hand=unknown 的音符被如实报出来，不是静默丢弃', () => {
  const info = analyzeHand(unlabeledRev.notes, 'R');
  assert.strictEqual(info.empty, true);
  assert.strictEqual(info.unknown, unlabeledRev.notes.length);
  assert.strictEqual(info.total, unlabeledRev.notes.length);
  assert.strictEqual(info.picked, 0);
  assert.match(info.reason, /还没有标注左右手/);
  assert.strictEqual(analyzeHand(unlabeledRev.notes, 'L').empty, true);
});

test('修复5 混合标注时未标注数量单独报出', () => {
  const notes = [
    { id: 'a', start_tick: 0, duration_tick: 480, pitch: 60, hand: 'R' },
    { id: 'b', start_tick: 480, duration_tick: 480, pitch: 62, hand: 'unknown' }
  ];
  const info = analyzeHand(notes, 'R');
  assert.strictEqual(info.empty, false);
  assert.strictEqual(info.unknown, 1);
  assert.strictEqual(info.picked, 1);
  assert.strictEqual(info.total, 2);
});

test('修复5 界面对空目标不显示完成与成绩', () => {
  assert.ok(appRaw.includes('function renderEmptyTargets'));
  assert.ok(appRaw.includes('不显示进度、不给成绩'));
  const start = appRaw.slice(appRaw.indexOf('function startPractice'));
  assert.ok(start.slice(0, 700).includes('这一手没有目标音，无法开始'), '空目标不许开始');
});

// ── 修复 6：音高校验 ────────────────────────────────────────
test('修复6 propose 拒绝小数、字符串、NaN 与越界，且不产生 revision', () => {
  const store = createScoreStore(etude);
  const bad = [65.5, '65', NaN, null, undefined, 200, 20, -1, Infinity];
  for (const v of bad) {
    const r = store.propose({ noteId: 'n3', field: 'pitch', to: v });
    assert.strictEqual(r.ok, false, JSON.stringify(v) + ' 应被拒绝');
  }
  assert.strictEqual(store.revisions.length, 1, '被拒的提案不能产生版本');
  assert.strictEqual(store.notes().find((n) => n.id === 'n3').pitch, 64, '原音符不能被改');
});

test('修复6 区分 MIDI 协议 0–127 与本琴可弹 21–108', () => {
  assert.strictEqual(Music.isMidiPitch(10), true, '10 在 MIDI 协议范围内');
  assert.strictEqual(Music.isPlayablePitch(10), false, '但这台 88 键弹不出来');
  assert.strictEqual(Music.isMidiPitch(65.5), false, '小数不是合法 MIDI 音高');
  assert.strictEqual(Music.isMidiPitch('65'), false, '字符串不是数字');
  assert.strictEqual(Music.isPlayablePitch(21), true);
  assert.strictEqual(Music.isPlayablePitch(108), true);
  const store = createScoreStore(etude);
  const r = store.propose({ noteId: 'n3', field: 'pitch', to: 10 });
  assert.match(r.reason, /MIDI 协议范围内/, '错误信息要说清是哪一种越界');
  assert.match(r.reason, /88 键/);
});

test('修复6 confirm 也要再校验一次，pending 被篡改后不产生 revision', () => {
  const store = createScoreStore(etude);
  store.propose({ noteId: 'n3', field: 'pitch', to: 65 });
  store.pending().after = 65.5;             // 模拟提案被外部改坏
  const r = store.confirm();
  assert.strictEqual(r.ok, false);
  assert.match(r.reason, /整数/);
  assert.strictEqual(store.revisions.length, 1, '不能产生 revision');
});

// ── 修复 7：多 tempo 段的音长 ───────────────────────────────
test('修复7 音长必须是 T(start+dur)-T(start)，不是 T(dur)', () => {
  const tempoMap = [
    { tick: 0, us_per_quarter: 500000 },
    { tick: 960, us_per_quarter: 1000000 }
  ];
  // 480 PPQ；tick 960 之后每四分音符 1 秒，所以从 960 起持续 480 tick = 1 秒
  assert.strictEqual(Timing.spanSeconds(tempoMap, 480, 960, 480, 1), 1);
  // 旧算法把 duration_tick 当绝对位置，会算成 0.5 秒
  assert.strictEqual(Timing.tickToSeconds(tempoMap, 480, 480), 0.5);
  // 同样长度的音在前半段只有 0.5 秒，说明确实按段落算
  assert.strictEqual(Timing.spanSeconds(tempoMap, 480, 0, 480, 1), 0.5);
  // 跨越变速点：480 → 1440
  assert.strictEqual(Timing.spanSeconds(tempoMap, 480, 480, 960, 1), 1.5);
  // 倍率
  assert.strictEqual(Timing.spanSeconds(tempoMap, 480, 960, 480, 0.5), 2);
});

test('修复7 fixture 里有真正跨变速点的样例', () => {
  assert.strictEqual(unlabeled.tempo_map.length, 2);
  const x3 = unlabeledRev.notes.find((n) => n.id === 'x3');
  assert.strictEqual(x3.start_tick, 960);
  assert.strictEqual(x3.duration_tick, 480);
  assert.strictEqual(
    Timing.spanSeconds(unlabeled.tempo_map, unlabeled.ppq, x3.start_tick, x3.duration_tick, 1), 1);
});

test('修复7 演示播放已改用 spanSeconds', () => {
  assert.ok(appRaw.includes('Timing.spanSeconds(sc.tempo_map, sc.ppq, n.start_tick, n.duration_tick'),
    'runDemo 必须用 spanSeconds');
  assert.ok(!/dur:\s*Timing\.scaledSeconds\(Timing\.tickToSeconds\([^,]+,[^,]+,\s*n\.duration_tick\)/.test(appRaw),
    '不得再把 duration_tick 当绝对位置');
});

// ── 修复 8：触区 ────────────────────────────────────────────
test('修复8 CSS 里没有小于 44px 的可点控件', () => {
  const rules = [...cssRaw.matchAll(/([^{}]+)\{([^}]*)\}/g)];
  const interactive = /button|summary|input|select/;
  const offenders = [];
  for (const [, sel, body] of rules) {
    if (!interactive.test(sel) || /\.key/.test(sel)) { continue; }
    const m = /min-height:\s*(\d+)px/.exec(body);
    if (m && Number(m[1]) < 44) { offenders.push(sel.trim() + ' -> ' + m[1] + 'px'); }
  }
  assert.deepStrictEqual(offenders, [], '普通控件触区必须 >= 44px');
  assert.match(cssRaw, /--tap:\s*44px/);
});

test('修复8 琴键尺寸已按触区调大，且几何关系明确', () => {
  const W = Number(/var W = (\d+);/.exec(appRaw)[1]);
  const BW = Number(/var BW = (\d+);/.exec(appRaw)[1]);
  assert.ok(W >= 44, '白键宽应 >= 44px，实际 ' + W);
  assert.ok(BW >= 28, '黑键宽至少 28px，实际 ' + BW);
  assert.ok(BW < W, '黑键必须比白键窄，且不能宽到与相邻黑键叠在一起');
  const wh = Number(/\.key--w \{\s*\n\s*height: (\d+)px/.exec(cssRaw)[1]);
  const bh = Number(/\.key--b \{\s*\n\s*height: (\d+)px/.exec(cssRaw)[1]);
  assert.ok(wh - bh >= 44,
    '白键在黑键下方要留出 >= 44px 完全不被遮挡的高度，实际 ' + (wh - bh));
});

// ── 未实现能力必须如实标注 ──────────────────────────────────
test('strict 参数已删除，不留声明却不生效的选项', () => {
  const we = appRaw.slice(appRaw.indexOf('function createWaitEngine'));
  const body = we.slice(0, we.indexOf('createRhythmEngine'));
  assert.ok(!/strict/.test(body), 'createWaitEngine 里不应再有 strict');
  assert.match(fixture.not_implemented.strict_wait_mode, /已从引擎里删除/);
});

test('250ms 和弦窗口明确标为未实现，且没有测试宣称覆盖它', () => {
  const pd = fixture.practice_defaults;
  assert.strictEqual(pd.chord_window_implemented, false);
  assert.match(pd.chord_window_note, /F1 未实现/);
  assert.match(pd.chord_window_note, /不代表现有测试覆盖了同时性窗口/);
  const e = createWaitEngine({ groups: [{ index: 0, tick: 0, pitches: [60, 64] }] });
  assert.strictEqual(e.state.chordWindowMs, null, '引擎不假装有窗口');
  assert.strictEqual(e.summary().chordWindowMs, null);
  assert.match(e.summary().chordWindowNote, /本轮未实现/);
  // 证明确实没有计时：两次按下之间隔多久都算按齐
  e.noteOn(60);
  e.noteOn(64);
  assert.strictEqual(e.state.cursor, 1, '当前实现不看时间，这正是未实现窗口的表现');
});

test('未实现清单齐全', () => {
  const ni = fixture.not_implemented;
  for (const k of ['chord_simultaneity_window', 'strict_wait_mode', 'pedal_sustain_audio',
    'real_midi_parsing', 'device_io']) {
    assert.ok(ni[k] && ni[k].length > 0, '缺少未实现说明：' + k);
  }
});

test('新增的导入样例如实反映后端 midi-preview-v1 的状态', () => {
  assert.strictEqual(unlabeled.hands, 'unknown');
  assert.strictEqual(unlabeledRev.state, 'review_required');
  assert.ok(unlabeledRev.notes.every((n) => n.hand === 'unknown'));
  assert.match(unlabeled.summary, /midi-preview-v1/);
});

// ═════════════ 11. 二次复验六项（2026-09-09 夜间） ═════════════
// 每条都先在旧代码上复现过：.tmp/f1-night-20260909/01-repro-before.txt

// ── N1 循环只用 [A,B) 内的目标 ──────────────────────────────
test('N1 循环冻结选区：区间外目标不进引擎、不计漏音、不可命中', () => {
  const e = createRhythmEngine({
    targets: [
      { id: 'before', pitch: 60, atMs: 0 },
      { id: 'inside', pitch: 62, atMs: 1100 },
      { id: 'after', pitch: 64, atMs: 2050 }
    ],
    totalMs: 3000,
    loopMs: { start: 1000, end: 2000 },
    windowMs: 180
  });
  assert.strictEqual(e.targets.length, 1, '只保留区间内的 inside');
  assert.strictEqual(e.targets[0].id, 'inside');
  assert.strictEqual(e.summary().targets, 1, '目标数用冻结后的集合');
  e.start();
  e.advance(0);
  assert.strictEqual(e.state.missed, 0, 'A 之前的音不该在起步时被记漏音');
  // 站在 A 点按 B 之后那个音的音高：区间外目标不存在，只能算多弹
  const extraBefore = e.state.extra;
  e.noteOn(64);
  assert.strictEqual(e.state.matched, 0, '区间外目标不可被提前命中');
  assert.strictEqual(e.state.extra, extraBefore + 1, '按了不在选区里的音只能记多弹');
});

test('N1b 选区内没有目标时 empty=true（即使全曲有音）', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'far', pitch: 60, atMs: 5000 }],
    totalMs: 6000,
    loopMs: { start: 1000, end: 2000 },
    windowMs: 180
  });
  assert.strictEqual(e.state.empty, true);
  assert.strictEqual(e.summary().empty, true);
  e.start();
  assert.strictEqual(e.state.running, false, '空选区不该启动时钟');
  assert.strictEqual(e.state.lastEvent, 'empty');
});

test('N1c 不开循环时全曲目标都在', () => {
  const e = createRhythmEngine({
    targets: [
      { id: 'a', pitch: 60, atMs: 0 },
      { id: 'b', pitch: 62, atMs: 5000 }
    ],
    totalMs: 6000, windowMs: 180
  });
  assert.strictEqual(e.targets.length, 2, '没有选区就不该过滤');
});

// ── N2 跨 B 保留余量、多圈、有界 ────────────────────────────
test('N2 advance(2500) 在 [0,1000) 循环里应是 2 圈 + 500ms 余量', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 100 }],
    totalMs: 10000,
    loopMs: { start: 0, end: 1000 },
    windowMs: 180
  });
  e.start();
  e.advance(2500);
  // 期望可独立算出：floor(2500/1000)=2 圈，2500%1000=500ms
  // 同样写字面量：2500ms 在 [0,1000) 里手算是 2 圈 + 500ms
  assert.strictEqual(e.state.laps, 2);
  assert.strictEqual(e.state.timeMs, 500);
  assert.strictEqual(e.state.clamped, false);
});

test('N2b 余量落在窗口内时不误判漏音', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 100 }],
    totalMs: 10000,
    loopMs: { start: 0, end: 1000 },
    windowMs: 180
  });
  e.start();
  e.advance(1200);              // 1 圈 + 200ms；目标在 100ms，窗口到 280ms
  assert.strictEqual(e.state.timeMs, 200);
  assert.strictEqual(e.state.laps, 1);
  const missedAfterWrap = e.state.missed;
  e.noteOn(60);                 // 200ms 打 100ms 的目标，误差 100ms ≤ 180
  assert.strictEqual(e.state.matched, 1, '余量落在窗口内时仍可命中');
  assert.strictEqual(e.state.missed, missedAfterWrap, '命中不该改变漏音数');
});

test('N2c 超大 delta 有界：不逐圈迭代，且圈数与漏音同源', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 100 }, { id: 'b', pitch: 62, atMs: 500 }],
    totalMs: 1e7,
    loopMs: { start: 0, end: 1000 },
    windowMs: 180
  });
  e.start();
  const t0 = Date.now();
  e.advance(1e9);
  const cost = Date.now() - t0;
  assert.ok(cost < 500, '不能逐圈迭代一百万次，实际耗时 ' + cost + 'ms');
  assert.strictEqual(e.state.clamped, true, '被夹断要如实标记');
  assert.ok(e.state.clampNote.length > 0);
  // 夹断后圈数与漏音必须来自同一个 laps，不能圈数一百万、漏音只算一千
  // 注意：这条等式**只在夹断路径**成立（rest 被置 0，没有余量再触发 sweepMissed）。
  // 非夹断路径下余量可能让本圈的目标也过窗口，missed 会比 目标数×圈数 多，
  // 那是正确行为，不要把这条当普遍定律。
  assert.strictEqual(e.state.missed, e.targets.length * e.state.laps,
    '夹断路径下：漏音 = 目标数 × 圈数（圈数与漏音同源）');
});

test('N2d 非法 delta 被忽略，不推进时间', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 100 }],
    totalMs: 5000, loopMs: { start: 0, end: 1000 }, windowMs: 180
  });
  e.start();
  for (const bad of [-100, NaN, Infinity, '100', undefined, null]) {
    e.advance(bad);
  }
  assert.strictEqual(e.state.timeMs, 0, '非法 delta 不该改变时钟');
  assert.strictEqual(e.state.laps, 0);
});

// ── N3 每圈尾部目标必须结算，且每目标每圈恰好一次 ────────────
test('N3 靠近 B 的尾音在过 B 时结算，不因回绕消失', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'tail', pitch: 60, atMs: 950 }],
    totalMs: 5000,
    loopMs: { start: 0, end: 1000 },
    windowMs: 180                 // 950+180=1130 已经越过 B=1000
  });
  e.start();
  e.advance(1000);
  assert.strictEqual(e.state.laps, 1);
  assert.strictEqual(e.state.missed, 1, '这一圈没弹尾音，必须记 1 次漏音');
  assert.match(e.summary().loopWindowPolicy, /边界截断窗口/,
    '必须写明采用的边界策略');
});

test('N3b 每目标每圈恰好结算一次', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'tail', pitch: 60, atMs: 950 }],
    totalMs: 5000,
    loopMs: { start: 0, end: 1000 },
    windowMs: 180
  });
  e.start();
  for (let i = 0; i < 3; i++) { e.advance(1000); }
  assert.strictEqual(e.state.laps, 3);
  assert.strictEqual(e.state.missed, 3, '3 圈 × 1 个目标 = 3 次，不多不少');
});

test('N3c 尾音在 B 之前弹到就算命中，那一圈不再记漏音', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'tail', pitch: 60, atMs: 950 }],
    totalMs: 5000,
    loopMs: { start: 0, end: 1000 },
    windowMs: 180
  });
  e.start();
  e.advance(950);
  e.noteOn(60);
  assert.strictEqual(e.state.matched, 1);
  e.advance(50);                  // 走到 B，触发回绕
  assert.strictEqual(e.state.laps, 1);
  assert.strictEqual(e.state.missed, 0, '已经命中的目标不能再记漏音');
});

test('N3d 过了截断窗口就不能再补命中', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 100 }],
    totalMs: 5000,
    loopMs: { start: 0, end: 1000 },
    windowMs: 180
  });
  e.start();
  e.advance(400);                 // 已过 100+180=280
  const before = e.state.matched;
  e.noteOn(60);
  assert.strictEqual(e.state.matched, before, '窗口外不能补命中');
  assert.strictEqual(e.state.extra, 1, '只能记多弹');
});

// ── N5 引擎 reset 清干净按住状态 ────────────────────────────
test('N5 reset 之后没有残留的按住状态', () => {
  const groups = [
    { index: 0, tick: 0, pitches: [60] },
    { index: 1, tick: 480, pitches: [62] }
  ];
  const e = createWaitEngine({ groups });
  e.noteOn(60);
  e.pedal(127);
  assert.strictEqual(e.state.held[60], true);
  e.reset();
  assert.deepStrictEqual(e.state.held, {}, 'held 必须清空');
  assert.deepStrictEqual(e.state.blocked, {}, 'blocked 必须清空');
  assert.strictEqual(e.state.pedalDown, false, '踏板状态也要归位');
  e.noteOn(60);
  assert.strictEqual(e.state.cursor, 1, '重启后新按下的 C4 应该直接算数');
  assert.notStrictEqual(e.state.lastEvent, 'need-release', '不该出现鬼按住');
});

test('N5b 同一会话内的释放重按约束不受影响', () => {
  const groups = [
    { index: 0, tick: 0, pitches: [60] },
    { index: 1, tick: 480, pitches: [60] }
  ];
  const e = createWaitEngine({ groups });
  e.noteOn(60);
  assert.strictEqual(e.state.cursor, 1);
  assert.strictEqual(e.state.blocked[60], true, '手没松，第 2 组仍要求先松开');
  e.noteOn(60);
  assert.strictEqual(e.state.cursor, 1, '按住不放不能过');
  e.noteOff(60);
  e.noteOn(60);
  assert.strictEqual(e.state.finished, true);
});

test('N5c 循环回绕仍然要求释放重按（不被 reset 的清理破坏）', () => {
  const groups = [
    { index: 0, tick: 0, pitches: [60] },
    { index: 1, tick: 480, pitches: [62] }
  ];
  const e = createWaitEngine({ groups, loop: true });
  e.noteOn(60); e.noteOff(60);
  e.noteOn(62);                   // 回绕，手不松
  assert.strictEqual(e.state.laps, 1);
  assert.strictEqual(e.state.cursor, 0);
  e.noteOn(60);
  assert.strictEqual(e.state.cursor, 1, '第二圈的 C4 是新按下');
  assert.strictEqual(e.state.blocked[62], true, '还按着的 D4 仍要先松开');
});

test('N5 UI 层清理真的把引擎清干净（控制流，不是源码字符串）', () => {
  // 原来这条读 releaseAllHeld 的源码找 'eng.noteOff'。清理编排搬进 createRuntime
  // 之后那种写法就失效了，而且它本来也证明不了"清理真的执行了"。
  // 改成：拿真引擎跑一遍系统清理，断言引擎状态真的回到干净。
  const groups = buildGroups([
    { id: '1', start_tick: 0, duration_tick: 240, pitch: 60, hand: 'R' },
    { id: '2', start_tick: 480, duration_tick: 240, pitch: 62, hand: 'R' }
  ], 'R');
  const eng = createWaitEngine({ groups });
  eng.noteOn(60);                      // 按住并过组
  eng.noteOn(99);                      // 再来个错音
  assert.ok(Object.keys(eng.state.held).length > 0);
  assert.notStrictEqual(eng.state.wrongPitch, null);

  const log = [];
  const rt = createRuntime({
    clearTimer: () => log.push('clearTimer'),
    cancelFrames: () => log.push('cancelFrames'),
    stopAudio: () => { log.push('stopAudio'); return 0; },
    releaseHeldSilently: () => { log.push('release'); eng.releaseAllSilently(); },
    pauseIfRunning: () => {},
    currentIdentity: () => eng
  });
  const retriesBefore = eng.state.retries;
  rt.stopAll();

  assert.deepStrictEqual(log,
    ['clearTimer', 'cancelFrames', 'stopAudio', 'release'], '清理顺序');
  assert.deepStrictEqual(eng.state.held, {}, '按住状态清干净');
  assert.deepStrictEqual(eng.state.satisfied, {}, '已按对的目标也清掉');
  assert.deepStrictEqual(eng.state.blocked, {});
  assert.strictEqual(eng.state.wrongPitch, null);
  assert.strictEqual(eng.state.pedalDown, false);
  assert.strictEqual(eng.state.retries, retriesBefore, '系统清理不记重按');
  // 界面确实把这套编排接上了
  const rp = appRaw.slice(appRaw.indexOf('function resetPracticeRuntime()'));
  assert.match(rp.slice(0, 400), /RT\.stopAll\(\)/);
});

// ── N4 节奏时钟只有一处创建，恢复时重建 ──────────────────────
test('N4 节奏 timer 只在 startRhythmTimer 里创建，且先停后建', () => {
  const fn = appRaw.slice(appRaw.indexOf('function startRhythmTimer'));
  const body = fn.slice(0, fn.indexOf('\n  }'));
  assert.ok(body.indexOf('stopTimer()') < body.indexOf('setInterval'),
    '必须先 stopTimer 再 setInterval，避免出现两个 timer');
  // 整个 app.js 里给 p.timer 赋 setInterval 的地方只能有这两处：节奏与演示
  const assigns = appRaw.match(/p\.timer = setInterval/g) || [];
  assert.strictEqual(assigns.length, 2, '只允许节奏与演示各一处 timer 创建点');
  // 恢复播放必须重建 timer，而不是只把 running 改回 true
  const resume = appRaw.slice(appRaw.indexOf('if (p.engine.state.pausedByUser)'));
  const head = resume.slice(0, 400);
  assert.ok(head.includes('p.engine.resume()') && head.includes('startRhythmTimer()'),
    '恢复时必须同时 resume 引擎并重建 timer');
});

// ── N6 模式按能力声明循环 ─────────────────────────────────
test('N6 等待/节奏/视奏/双人支持循环，其余模式明确禁用并解释', () => {
  const m = /var LOOP_MODES = (\[[^\]]*\])/.exec(appRaw);
  assert.ok(m, '必须有显式的 LOOP_MODES 清单');
  const modes = JSON.parse(m[1].replace(/'/g, '"'));
  assert.deepStrictEqual(modes.sort(), ['duet', 'rhythm', 'sight_reading', 'wait']);
  assert.ok(/loopSupported\(p\.mode\)/.test(appRaw), 'buildEngine 必须按模式门控');
  for (const mode of ['demo', 'keys', 'pedal']) {
    assert.ok(new RegExp(mode + ':').test(appRaw.slice(appRaw.indexOf('LOOP_UNSUPPORTED_NOTE'))),
      mode + ' 必须给出不支持的原因');
  }
  // 不支持的模式不能显示"真回绕"
  const info = appRaw.slice(appRaw.indexOf('var supported = loopSupported'));
  assert.ok(info.slice(0, 600).includes('当前模式不支持循环'), '要显示禁用说明');
});

test('N6b buildEngine 在演示/认键/踏板下不会拿到循环', () => {
  const be = appRaw.slice(appRaw.indexOf('function buildEngine'));
  const body = be.slice(0, be.indexOf('\n  }'));
  assert.ok(/p\.loopOn && loopSupported\(p\.mode\)/.test(body),
    '取 activeLoop 之前必须先判模式');
});

test('N3e 循环边界策略写进了 fixture，可被独立核对', () => {
  const pd = fixture.practice_defaults;
  assert.strictEqual(pd.loop_window_policy, '边界截断窗口');
  assert.match(pd.loop_window_note, /每个目标每圈恰好结算一次/);
  assert.deepStrictEqual(pd.loop_supported_modes.slice().sort(), ['rhythm', 'wait']);
  assert.match(pd.loop_unsupported_note, /演示播放\/认键\/踏板不支持/);
  assert.ok(fixture.not_implemented.loop_for_demo_keys_pedal.length > 0);
});

// ═══════ 12. 独立只读复核（2026-09-09）提出的返修 ═══════

test('R1 rhythm reset 必须清掉夹断标记，不能污染后续每一轮', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 100 }],
    totalMs: 1e7, loopMs: { start: 0, end: 1000 }, windowMs: 180
  });
  e.start();
  e.advance(1e9);
  assert.strictEqual(e.state.clamped, true, '前置：确实触发了夹断');
  e.reset();
  assert.strictEqual(e.state.clamped, false, 'reset 后不能还说结果不完整');
  assert.strictEqual(e.state.clampNote, '');
  assert.strictEqual(e.summary().clamped, false);
  assert.strictEqual(e.summary().clampNote, '');
});

test('R1b wait 引擎不该有夹断字段（那是节奏引擎的概念）', () => {
  const w = createWaitEngine({ groups: [{ index: 0, tick: 0, pitches: [60] }] });
  assert.strictEqual(w.state.clamped, undefined);
});

test('R4 系统性清理不给用户记重按次数', () => {
  const w = createWaitEngine({ groups: [{ index: 0, tick: 0, pitches: [60, 64, 67] }] });
  w.noteOn(60);
  w.noteOn(64);
  assert.strictEqual(w.state.retries, 0);
  w.releaseAllSilently();                 // 切后台 / 重来 / 切模式走这条
  assert.strictEqual(w.state.retries, 0, '系统清理不是用户重按');
  assert.deepStrictEqual(w.state.held, {});
  assert.deepStrictEqual(w.state.satisfied, {});
  assert.strictEqual(w.state.pedalDown, false);
});

test('R4b 用户中途真的松手仍要记一次重按', () => {
  const w = createWaitEngine({ groups: [{ index: 0, tick: 0, pitches: [60, 64] }] });
  w.noteOn(60);
  w.noteOff(60);                          // 和弦没按齐就松手 = 真重试
  assert.strictEqual(w.state.retries, 1, '这一种必须仍然计数');
});

test('R4c UI 清理走静默释放', () => {
  const fn = appRaw.slice(appRaw.indexOf('function releaseAllHeld'));
  const body = fn.slice(0, fn.indexOf('\n  }'));
  assert.ok(body.includes('releaseAllSilently'), '优先用静默释放');
});

test('R5 主动暂停必须真的停住时钟（控制流 + 调用点覆盖）', () => {
  // 独立复核：±260 字符的正则邻域"既证明不了调用顺序，也证明不了清理执行了"。
  // 所以先用真编排证明"停"这件事确实发生且有序，再用词法覆盖保证每个调用点都接了。
  const log = [];
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }], totalMs: 3000, windowMs: 100
  });
  eng.start();
  const rt = createRuntime({
    clearTimer: () => log.push('clearTimer'),
    cancelFrames: () => log.push('cancelFrames'),
    stopAudio: () => { log.push('stopAudio'); return 1; },
    releaseHeldSilently: () => log.push('release'),
    pauseIfRunning: () => {
      if (eng.state.running && !eng.state.pausedByUser) { eng.pauseByUser(); }
    },
    currentIdentity: () => eng
  });
  const gen0 = rt.generation();
  rt.stopAll();
  assert.deepStrictEqual(log, ['clearTimer', 'cancelFrames', 'stopAudio', 'release'],
    '停的时候时钟先停，声音和按键随后');
  assert.notStrictEqual(rt.generation(), gen0, '停完代际要变，让在飞的旧回调作废');
  assert.strictEqual(rt.accepts(gen0, eng), false, '旧回调必须被拒');

  // 三个主动暂停的调用点都必须接上停时钟的通路
  const hits = [...appRaw.matchAll(/\.pauseByUser\(\);/g)].map((m) => m.index);
  const calls = hits.filter((i) => !appRaw.slice(i - 60, i).includes('pauseByUser: function'));
  assert.ok(calls.length >= 3,
    `至少应有用户暂停、AI 区暂停、切后台三个调用点，实际 ${calls.length}`);
  for (const i of calls) {
    const around = appRaw.slice(Math.max(0, i - 300), i + 300);
    assert.ok(/stopTimer\(\)|resetPracticeRuntime\(\)|RT\.stop/.test(around),
      `每处主动暂停都必须停时钟，出问题的片段：${appRaw.slice(i - 80, i + 40)}`);
  }
});

test('R6 引擎没真的拿到循环时界面不许说真回绕', () => {
  // 退化选区（换算后 start==end）会被引擎静默降级
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 100 }],
    totalMs: 5000, loopMs: { start: 500, end: 500 }, windowMs: 180
  });
  assert.strictEqual(e.loopMs, null, '退化区间应被降级为不循环');
  assert.strictEqual(e.targets.length, 1, '降级后不做选区过滤');
  const info = appRaw.slice(appRaw.indexOf('var engineLooping'));
  assert.ok(info.slice(0, 400).includes('已降级为不循环'), '界面要说出降级');
  assert.ok(/loopLive && engineLooping \? '（真回绕/.test(appRaw),
    '真回绕文案必须同时要求引擎确实在循环');
});

test('R7 不支持循环的模式不可能显示真回绕（负向断言）', () => {
  // 只看**可执行代码**：去掉内置 fixture 副本（那里是描述文案）和 // 注释，
  // 剩下的每一处"真回绕"都必须在 loopLive && engineLooping 为真的那一支里。
  const embedStart = appRaw.indexOf('var EMBEDDED_CONTRACT =');
  const embedEnd = appRaw.indexOf('// <<< EMBEDDED_CONTRACT_END');
  const withoutFixture = appRaw.slice(0, embedStart) + appRaw.slice(embedEnd);
  const code = withoutFixture
    .split(String.fromCharCode(10))
    .map((l) => l.replace(/\/\/.*$/, ''))
    .join(String.fromCharCode(10));
  const hits = [...code.matchAll(/真回绕/g)].map((m) => m.index);
  assert.strictEqual(hits.length, 1, '可执行代码里只应有一处“真回绕”文案');
  const before = code.slice(Math.max(0, hits[0] - 260), hits[0]);
  assert.ok(before.includes('loopLive && engineLooping'),
    '“真回绕”必须在 loopLive && engineLooping 的分支里，实际上文：' + before.slice(-90));
  // 且这段代码在 supported 为假时根本到不了
  assert.ok(/if \(!supported\) \{/.test(appRaw), '必须有 !supported 的早分支');
});

// ════════════════ 12. F1.5 练习舞台与引擎同源瀑布流 ════════════════
//
// 这一节验的是"画面和引擎是不是同一个真相"。
// 所有预期都是手算出来的字面量，算式写在注释里——
// 用和实现同一条公式去算预期，等于拿实现验证实现，那种测试永远不会红。

const { Stage } = app;

// 提示词里点名的换算样例：PPQ 480，tick 0 起 120 BPM，tick 480 起 60 BPM。
const SPEC_TEMPO = [
  { tick: 0, us_per_quarter: 500000 },      // 120 BPM
  { tick: 480, us_per_quarter: 1000000 }    // 60 BPM
];
const SPEC_PPQ = 480;

// fixture 里那首专门用来验跨变速的短段
const shift = fixture.scores.find((s) => s.id === 'etude-tempo-shift');
const shiftRev = shift.revisions[0];

test('S1 跨变速：tick 960 落在 1.5 秒', () => {
  // 手算：0→480 段是 120 BPM（500000us/四分音符），480 tick × 500000 ÷ (480 × 1e6) = 0.5s
  //      480→960 段是 60 BPM（1000000us），480 tick × 1000000 ÷ (480 × 1e6) = 1.0s
  //      合计 1.5s
  assert.strictEqual(Timing.tickToSeconds(SPEC_TEMPO, SPEC_PPQ, 960), 1.5);
  // 变速点本身是 0.5s，不是 1.0s
  assert.strictEqual(Timing.tickToSeconds(SPEC_TEMPO, SPEC_PPQ, 480), 0.5);
});

test('S2 跨变速的音符 [240,720) 是 0.75 秒，50% 速是 1.5 秒', () => {
  // 手算：T(240)=240×500000÷(480×1e6)=0.25s；T(720)=0.5+240×1000000÷(480×1e6)=1.0s
  //      时长 = 1.0 − 0.25 = 0.75s
  assert.strictEqual(Timing.spanSeconds(SPEC_TEMPO, SPEC_PPQ, 240, 480, 1), 0.75);
  assert.strictEqual(Timing.spanSeconds(SPEC_TEMPO, SPEC_PPQ, 240, 480, 0.5), 1.5);
  // 反例：把时长当成"从 0 起算的绝对位置"会算成 T(480)=0.5s，差了三分之一
  assert.notStrictEqual(Timing.spanSeconds(SPEC_TEMPO, SPEC_PPQ, 240, 480, 1),
    Timing.tickToSeconds(SPEC_TEMPO, SPEC_PPQ, 480));
});

test('S3 fixture 里真有这么一首跨变速短段，参数对得上', () => {
  assert.strictEqual(shift.ppq, SPEC_PPQ);
  assert.deepStrictEqual(shift.tempo_map, SPEC_TEMPO);
  const n2 = shiftRev.notes.find((n) => n.id === 't2');
  assert.strictEqual(n2.start_tick, 240);
  assert.strictEqual(n2.duration_tick, 480);
});

// ── 键盘几何：音条和琴键必须共用同一套 ──────────────────────

test('G1 几何自洽：白键连续、黑键中心压在白键边界上', () => {
  const geo = Stage.geometry({ lowMidi: 48, highMidi: 77 });
  assert.strictEqual(geo.whiteWidth, 46);
  assert.strictEqual(geo.blackWidth, 30);
  // C3–F5 之间有 18 个白键（手数：C3 D3 E3 F3 G3 A3 B3 / C4…B4 / C5 D5 E5 F5）
  assert.strictEqual(geo.whiteCount, 18);
  assert.strictEqual(geo.width, 18 * 46);

  const whites = [];
  for (let m = 48; m <= 77; m += 1) {
    const lane = geo.lane(m);
    assert.ok(lane, `MIDI ${m} 必须有位置`);
    if (!lane.black) { whites.push(lane); }
  }
  // 白键左边界严格等距 46px，中间不留缝也不重叠
  whites.forEach((l, i) => assert.strictEqual(l.x, i * 46, `第 ${i} 个白键位置不对`));
  // 黑键中心正好落在它左边那个白键的右边界上
  const cs4 = geo.lane(61);          // C#4
  const c4 = geo.lane(60);
  assert.strictEqual(cs4.center, c4.x + 46);
  assert.strictEqual(cs4.w, 30);
});

test('G2 音条横坐标直接取自键盘几何，不是另算一套', () => {
  const geo = Stage.geometry({ lowMidi: 48, highMidi: 77 });
  const bars = Stage.bars({ score: shift, revision: shiftRev, hand: 'both', speed: 1 });
  const v = Stage.view({ bars, geometry: geo, cursorMs: 0, leadMs: 3000, trailMs: 400, height: 300 });
  assert.ok(v.visible.length > 0);
  for (const b of v.visible) {
    const lane = geo.lane(b.pitch);
    assert.strictEqual(b.x, lane.x, `${b.pitch} 的音条横坐标必须等于琴键横坐标`);
    assert.strictEqual(b.w, lane.w, `${b.pitch} 的音条宽度必须等于琴键宽度`);
  }
});

test('G3 renderKeyboard 用的是 Stage.geometry，没有第二套坐标算法', () => {
  const i = appRaw.indexOf('function renderKeyboard()');
  const body = appRaw.slice(i, appRaw.indexOf('function keyDown(', i));
  assert.ok(body.includes('stageGeo()'), 'renderKeyboard 必须取共用几何');
  assert.ok(body.includes('geo.lane('), '琴键位置必须来自 lane');
  // 旧的"自己乘白键宽"算法必须彻底消失，否则两套坐标迟早对不上
  assert.ok(!/whiteIndex\s*-\s*firstWhiteIndex/.test(body),
    'renderKeyboard 不应再自己算 whiteIndex 偏移');
  assert.ok(!/\*\s*W\b/.test(body), 'renderKeyboard 不应再自己乘白键宽');
});

// ── 音条：起止时间与引擎目标同源 ────────────────────────────

test('B1 音条起点与节奏引擎目标毫秒逐个相等（倍率只应用一次）', () => {
  for (const speed of [1, 0.75, 0.5]) {
    const bars = Stage.bars({ score: shift, revision: shiftRev, hand: 'R', speed });
    const targets = Adapter.rhythmTargets(shift, shiftRev, 'R', speed);
    assert.strictEqual(bars.length, targets.length, `speed=${speed} 数量应一致`);
    const byId = new Map(bars.map((b) => [b.id, b.startMs]));
    for (const t of targets) {
      assert.strictEqual(byId.get(t.id), t.atMs,
        `speed=${speed} 时音符 ${t.id} 的音条起点(${byId.get(t.id)}) 与判定时刻(${t.atMs}) 必须相同`);
    }
  }
});

test('B2 跨变速的音条长度按起止时间差算', () => {
  const bars1 = Stage.bars({ score: shift, revision: shiftRev, hand: 'R', speed: 1 });
  const t2 = bars1.find((b) => b.id === 't2');
  // 手算：起点 T(240)=0.25s → 250ms；长度 T(720)−T(240)=0.75s → 750ms；终点 1000ms
  assert.strictEqual(t2.startMs, 250);
  assert.strictEqual(t2.durMs, 750);
  assert.strictEqual(t2.endMs, 1000);
  // 反例：按 T(480)=0.5s 画就是 500ms，正好错三分之一
  assert.notStrictEqual(t2.durMs, 500);

  const barsHalf = Stage.bars({ score: shift, revision: shiftRev, hand: 'R', speed: 0.5 });
  const t2h = barsHalf.find((b) => b.id === 't2');
  // 手算：0.25÷0.5=0.5s → 500ms；0.75÷0.5=1.5s → 1500ms
  assert.strictEqual(t2h.startMs, 500);
  assert.strictEqual(t2h.durMs, 1500);
});

test('B3 单手过滤不改时间，也不把 unknown 猜成某只手', () => {
  const right = Stage.bars({ score: shift, revision: shiftRev, hand: 'R', speed: 1 });
  const both = Stage.bars({ score: shift, revision: shiftRev, hand: 'both', speed: 1 });
  assert.ok(right.length < both.length, '单手应当更少');
  assert.ok(right.every((b) => b.hand === 'R'));

  // 未标注左右手的曲子：音条保留 unknown，不被改写成 R/L
  const unl = fixture.scores.find((s) => s.id === 'import-unlabeled');
  const ub = Stage.bars({ score: unl, revision: unl.revisions[0], hand: 'both', speed: 1 });
  assert.ok(ub.length > 0);
  assert.ok(ub.every((b) => b.hand === 'unknown'), 'unknown 必须原样保留');
  assert.strictEqual(
    Stage.bars({ score: unl, revision: unl.revisions[0], hand: 'R', speed: 1 }).length, 0,
    '选右手时 unknown 不能被算进来');
});

// ── 固定游标下的画面 ────────────────────────────────────────

test('V1 固定游标下音条的位置和长度是确定值', () => {
  const geo = Stage.geometry({ lowMidi: 48, highMidi: 77 });
  const bars = Stage.bars({ score: shift, revision: shiftRev, hand: 'R', speed: 1 });
  // 舞台高 300px、前瞻 3000ms → 每毫秒 0.1px
  const v = Stage.view({ bars, geometry: geo, cursorMs: 0, leadMs: 3000, trailMs: 400, height: 300 });
  assert.strictEqual(v.pxPerMs, 0.1);

  const t2 = v.visible.find((b) => b.id === 't2');
  // 手算：音头 250ms → 距触键线 25px → bottom = 300 − 25 = 275
  //      音尾 1000ms → top = 300 − 100 = 200，高度 75px
  assert.strictEqual(t2.bottom, 275);
  assert.strictEqual(t2.top, 200);
  assert.strictEqual(t2.height, 75);
  // E4 是白键，x 落在 C3 起算的第 9 个白键：9 × 46 = 414
  assert.strictEqual(t2.pitch, 64);
  assert.strictEqual(t2.x, 414);
});

test('V2 游标推到音头时，音条正好压在触键线上', () => {
  const geo = Stage.geometry({ lowMidi: 48, highMidi: 77 });
  const bars = Stage.bars({ score: shift, revision: shiftRev, hand: 'R', speed: 1 });
  const v = Stage.view({ bars, geometry: geo, cursorMs: 250, leadMs: 3000, trailMs: 400, height: 300 });
  const t2 = v.visible.find((b) => b.id === 't2');
  assert.strictEqual(t2.bottom, 300, '音头触线时 bottom 必须等于舞台高度');
  assert.strictEqual(t2.height, 75, '长度不随游标变');
  assert.strictEqual(t2.hit, true, '这一刻它正在被弹');
});

test('V3 可视窗口之外的音被裁掉并计数，不是偷偷不画', () => {
  const bars = Stage.bars({ score: shift, revision: shiftRev, hand: 'both', speed: 1 });
  // 故意用一个**装不下整首曲子**的窗口：音域窄到左手够不着，前瞻短到远处的音进不来。
  // 上一版这里用的是 C3–F5，把所有音高都盖住了，"音域外"那一项恒为 0——
  // 于是"悄悄丢掉音域外的音"这种改法根本不会让它变红（变异测试抓到的）。
  const geo = Stage.geometry({ lowMidi: 60, highMidi: 72 });
  const v = Stage.view({ bars, geometry: geo, cursorMs: 0, leadMs: 200, trailMs: 0, height: 300 });
  assert.ok(v.culled > 0, '应当有音因为太远被裁掉');
  assert.ok(v.outOfRange > 0, '应当有音因为音域外被排除');
  assert.strictEqual(v.visible.length + v.culled + v.outOfRange, v.total,
    '可见 + 裁掉 + 音域外 必须等于总数，一个都不能凭空消失');
});

test('V4 落在可见音域外的音单独计数，不当成不存在', () => {
  // 只给一个八度的窗口，左手的 C3(48)/G3(55) 就在窗口外
  const geo = Stage.geometry({ lowMidi: 60, highMidi: 72 });
  const bars = Stage.bars({ score: shift, revision: shiftRev, hand: 'both', speed: 1 });
  const v = Stage.view({ bars, geometry: geo, cursorMs: 0, leadMs: 5000, trailMs: 0, height: 300 });
  assert.ok(v.outOfRange > 0, '应当报出音域外的音数');
  assert.ok(v.visible.every((b) => b.pitch >= 60 && b.pitch <= 72));
  // 界面必须把这个数说出来
  assert.ok(appRaw.includes('个音在当前可见音域外'), '界面必须如实报出音域外的数量');
});

// ── 游标只有一个来源：引擎 ─────────────────────────────────

function waitCtx(hand) {
  const groups = buildGroups(shiftRev.notes, hand || 'R');
  const eng = createWaitEngine({ groups });
  return { eng, ctx: { engine: eng, mode: 'wait', score: shift, speed: 1 } };
}

test('C1 等待模式：连画很多帧，游标一动不动', () => {
  const { ctx } = waitCtx();
  // 第一组在 tick 0 → 0ms
  const first = Stage.cursorMs(ctx);
  assert.strictEqual(first.ms, 0);
  assert.strictEqual(first.source, 'wait-engine-group-tick');
  assert.strictEqual(first.moving, false, '等待模式永远不许自己走');
  for (let i = 0; i < 60; i += 1) {
    assert.strictEqual(Stage.cursorMs(ctx).ms, 0, `第 ${i} 帧游标就动了`);
  }
});

test('C2 等待模式：弹错不推进画面，按对才推进', () => {
  const { eng, ctx } = waitCtx();
  // 目标组：tick 0 的 C4(60)
  assert.deepStrictEqual(eng.group().pitches, [60]);
  eng.noteOn(61);                       // 错音
  assert.strictEqual(eng.state.lastEvent, 'wrong');
  assert.strictEqual(Stage.cursorMs(ctx).ms, 0, '弹错时画面不许往前');
  eng.noteOff(61);
  assert.strictEqual(Stage.cursorMs(ctx).ms, 0);

  eng.noteOn(60);                       // 按对
  assert.strictEqual(eng.state.cursor, 1);
  // 第二组在 tick 240 → 手算 240×500000÷(480×1e6)=0.25s → 250ms
  assert.strictEqual(Stage.cursorMs(ctx).ms, 250);
});

test('C2b 踏板不能替手指推进画面', () => {
  const { eng, ctx } = waitCtx();
  eng.pedal(127);
  assert.strictEqual(eng.state.pedalDown, true);
  assert.strictEqual(eng.state.cursor, 0);
  assert.strictEqual(Stage.cursorMs(ctx).ms, 0, '踩踏板不许让瀑布流往前');
});

test('C2c 重复同音仍要求先松开再按下，画面同步停住', () => {
  // t7/t8/t9 是 tick 1440 的和弦 60/64/67；前面 tick 960 是 72。
  // 构造一个"上一组按住的音出现在下一组"的情形：用 C4 连续两组。
  const groups = buildGroups([
    { id: 'a', start_tick: 0, duration_tick: 240, pitch: 60, hand: 'R' },
    { id: 'b', start_tick: 480, duration_tick: 240, pitch: 60, hand: 'R' }
  ], 'R');
  const eng = createWaitEngine({ groups });
  const ctx = { engine: eng, mode: 'wait', score: shift, speed: 1 };
  eng.noteOn(60);
  assert.strictEqual(eng.state.cursor, 1);
  assert.strictEqual(Stage.cursorMs(ctx).ms, 500);   // T(480)=0.5s
  eng.noteOn(60);                                    // 没松手就再按：不放行
  assert.strictEqual(eng.state.lastEvent, 'need-release');
  assert.strictEqual(Stage.cursorMs(ctx).ms, 500, '没松开重按，画面不许往前');
  eng.noteOff(60);
  eng.noteOn(60);
  assert.strictEqual(eng.state.finished, true);
});

test('C3 节奏模式：游标就是引擎的 timeMs，暂停后 moving 为假', () => {
  const eng = createRhythmEngine({
    targets: Adapter.rhythmTargets(shift, shiftRev, 'R', 1),
    totalMs: 4000, windowMs: 180
  });
  const ctx = { engine: eng, mode: 'rhythm', score: shift, speed: 1 };
  assert.strictEqual(Stage.cursorMs(ctx).moving, false, '没 start 就不算在走');
  eng.start();
  assert.strictEqual(Stage.cursorMs(ctx).moving, true);
  eng.advance(300);
  assert.strictEqual(Stage.cursorMs(ctx).ms, 300);
  assert.strictEqual(Stage.cursorMs(ctx).source, 'rhythm-engine-timeMs');
  eng.pauseByUser();
  assert.strictEqual(Stage.cursorMs(ctx).moving, false, '暂停后画面不许继续插值');
  assert.strictEqual(Stage.cursorMs(ctx).ms, 300, '暂停时游标停在原处');
});

test('C4 演示播放的墙钟被标成另一个来源，不冒充练习引擎', () => {
  const c = Stage.cursorMs({ mode: 'demo', demoElapsedMs: 1234, demoRunning: true, score: shift, speed: 1 });
  assert.strictEqual(c.ms, 1234);
  assert.strictEqual(c.source, 'demo-wall-clock');
  assert.match(c.note, /不是练习引擎/);
});

// ── 受控插值：只补空档，不当第二个时钟 ─────────────────────

test('I1 引擎没在走时，插值一毫秒都不补', () => {
  const v = Stage.interpolate({ engineMs: 500, moving: false, nowMs: 9999, stampMs: 0, maxLeadMs: 100 });
  assert.strictEqual(v, 500);
});

test('I2 插值最多补一个引擎 tick，补到头就停下等引擎', () => {
  // 刚过 40ms：补 40
  assert.strictEqual(
    Stage.interpolate({ engineMs: 500, moving: true, nowMs: 1040, stampMs: 1000, maxLeadMs: 100 }), 540);
  // 过了 5 秒（引擎卡住）：只补 100，不替引擎往前跑
  assert.strictEqual(
    Stage.interpolate({ engineMs: 500, moving: true, nowMs: 6000, stampMs: 1000, maxLeadMs: 100 }), 600);
});

test('I3 插值绝不越过循环 B 点或总时长', () => {
  // 引擎在 1950，循环到 2000：最多补到 2000，回绕是引擎的事
  assert.strictEqual(
    Stage.interpolate({ engineMs: 1950, moving: true, nowMs: 1100, stampMs: 1000,
      maxLeadMs: 100, loopEnd: 2000 }), 2000);
  assert.strictEqual(
    Stage.interpolate({ engineMs: 3960, moving: true, nowMs: 1100, stampMs: 1000,
      maxLeadMs: 100, totalMs: 4000 }), 4000);
});

test('I4 时间倒流或非法时间戳一律按引擎值算', () => {
  assert.strictEqual(
    Stage.interpolate({ engineMs: 500, moving: true, nowMs: 900, stampMs: 1000, maxLeadMs: 100 }), 500);
  assert.strictEqual(
    Stage.interpolate({ engineMs: 500, moving: true, nowMs: NaN, stampMs: 1000, maxLeadMs: 100 }), 500);
});

test('I5 画面投影不会改引擎状态（画了一百帧，引擎一动不动）', () => {
  const eng = createRhythmEngine({
    targets: Adapter.rhythmTargets(shift, shiftRev, 'R', 1), totalMs: 4000, windowMs: 180
  });
  eng.start();
  eng.advance(300);
  const before = JSON.stringify(eng.state);
  const geo = Stage.geometry({ lowMidi: 48, highMidi: 77 });
  const bars = Stage.bars({ score: shift, revision: shiftRev, hand: 'R', speed: 1 });
  for (let i = 0; i < 100; i += 1) {
    const ms = Stage.interpolate({
      engineMs: eng.state.timeMs, moving: true, nowMs: 1000 + i, stampMs: 1000, maxLeadMs: 100
    });
    Stage.view({ bars, geometry: geo, cursorMs: ms, leadMs: 3000, trailMs: 400, height: 300 });
  }
  assert.strictEqual(JSON.stringify(eng.state), before, '画帧不许碰引擎状态');
});

// ── 当前段 BPM ──────────────────────────────────────────────

test('BPM1 顶栏的当前段 BPM 跟着 tempo 段走', () => {
  assert.strictEqual(Stage.bpmAt(shift, 0).bpm, 120);
  assert.strictEqual(Stage.bpmAt(shift, 479).bpm, 120);
  assert.strictEqual(Stage.bpmAt(shift, 480).bpm, 60, '变速点当刻就该换段');
  assert.strictEqual(Stage.bpmAt(shift, 1920).bpm, 60);
  assert.strictEqual(Stage.bpmAt(shift, 0).segments, 2);
});

test('BPM2 毫秒反算 tick 时倍率只反算一次', () => {
  // 手算：1x 时 750ms → 0.75s。0.5s 用完前 480 tick，剩 0.25s 在 60BPM 段，
  //      0.25s ÷ (1000000 ÷ (480×1e6)) = 0.25 ÷ (1/480) ... 每 tick 1/480 秒 → 120 tick
  assert.strictEqual(Stage.tickAtMs(shift, 750, 1), 600);
  // 50% 速时同一个 tick 出现在两倍的毫秒上：1500ms
  assert.strictEqual(Stage.tickAtMs(shift, 1500, 0.5), 600);
});

// ── 循环：提示词点名的那组数字 ─────────────────────────────

test('L1 循环 [1000,2000)：从 1900 推进 350 应落回 1250 并多一圈', () => {
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 1100 }, { id: 'b', pitch: 62, atMs: 1600 }],
    totalMs: 5000, windowMs: 180, loopMs: { start: 1000, end: 2000 }
  });
  eng.start();
  eng.seekMs(1900);           // 用真定位摆到 1900，不直接改内部状态
  assert.strictEqual(eng.state.timeMs, 1900);
  const lapsBefore = eng.state.laps;
  eng.advance(350);
  // 手算：1900+350 = 2250 ≥ 2000。over = 2250−1000 = 1250，区间长 1000
  //      → 跨 1 圈，余 250 → 落回 1000+250 = 1250
  assert.strictEqual(eng.state.timeMs, 1250);
  assert.strictEqual(eng.state.laps, lapsBefore + 1);
  assert.strictEqual(eng.state.lastEvent, 'loop');
});

test('L2 正好走到 B 点也算跨一圈，不卡在边界上', () => {
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 1100 }],
    totalMs: 5000, windowMs: 180, loopMs: { start: 1000, end: 2000 }
  });
  eng.start();
  eng.advance(1000);          // 从 1000 走到正好 2000
  // 手算：over = 1000，区间长 1000 → 1 圈整，余 0 → 落回 A 点
  assert.strictEqual(eng.state.timeMs, 1000);
  assert.strictEqual(eng.state.laps, 1);
});

// ── 定位：真跳转，且不冒充成绩 ─────────────────────────────

test('K1 节奏定位夹在循环区间内，越界不越出', () => {
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 1100 }],
    totalMs: 5000, windowMs: 180, loopMs: { start: 1000, end: 2000 }
  });
  eng.start();
  eng.seekMs(50);
  assert.strictEqual(eng.state.timeMs, 1000, '往前越界夹到 A 点');
  eng.seekMs(99999);
  assert.strictEqual(eng.state.timeMs, 2000, '往后越界夹到 B 点');
});

test('K2 被跳过的目标记为「跳过」，不算漏音也不算命中', () => {
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }, { id: 'b', pitch: 62, atMs: 500 },
      { id: 'c', pitch: 64, atMs: 1000 }],
    totalMs: 3000, windowMs: 180
  });
  eng.start();
  eng.seekMs(900);
  // 手算：a 的截止是 0+180=180，b 是 500+180=680，都在 900 之前 → 跳过 2 个；
  //      c 的截止是 1180，还没到 → 不算跳过
  assert.strictEqual(eng.state.skipped, 2);
  assert.strictEqual(eng.state.missed, 0, '跳过不是漏音，不能替用户扣分');
  assert.strictEqual(eng.state.matched, 0);
  // 跳过去的目标不能再被补命中
  eng.noteOn(60);
  assert.strictEqual(eng.state.matched, 0);
  assert.strictEqual(eng.state.extra, 1);
  // 没被跳过的还能正常命中
  eng.noteOn(64);
  assert.strictEqual(eng.state.matched, 1);
});

test('K2b 被跳过的目标在时间走过之后也不会悄悄变成漏音', () => {
  // 变异测试暴露的覆盖缺口：K2 只在定位当刻断言，没让时间继续走，
  // 于是"isLive 忘了排除 skipped"这种改法在 K2 里看不出来。
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }, { id: 'b', pitch: 62, atMs: 500 },
      { id: 'c', pitch: 64, atMs: 1000 }],
    totalMs: 3000, windowMs: 180
  });
  eng.start();
  eng.seekMs(900);
  assert.strictEqual(eng.state.skipped, 2);
  eng.advance(1500);            // 一路走过所有目标的截止时刻
  assert.strictEqual(eng.state.skipped, 2, '跳过数不许变');
  assert.strictEqual(eng.state.missed, 1,
    '只有真正错过的 C（没弹）算漏音；被跳过的两个不许被追认成漏音');
  assert.strictEqual(eng.targets[0].missed, false);
  assert.strictEqual(eng.targets[1].missed, false);
  assert.strictEqual(eng.targets[2].missed, true);
});

test('K3 定位后计数从头算，summary 明说这不是完整一遍', () => {
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }, { id: 'b', pitch: 62, atMs: 500 }],
    totalMs: 3000, windowMs: 180
  });
  eng.start();
  eng.noteOn(60);
  assert.strictEqual(eng.state.matched, 1);
  eng.seekMs(0);
  assert.strictEqual(eng.state.matched, 0, '定位后不能把旧命中留着重复计一次');
  const s = eng.summary();
  assert.strictEqual(s.seeked, true);
  assert.strictEqual(s.seeks, 1);
  assert.match(s.seekNote, /不是完整一遍/);
});

test('K4 定位收到非法值时明确拒绝，不假装跳成功', () => {
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }], totalMs: 3000, windowMs: 180
  });
  eng.start();
  eng.advance(200);
  eng.seekMs('900');
  assert.strictEqual(eng.state.lastEvent, 'seek-rejected');
  assert.strictEqual(eng.state.timeMs, 200, '非法定位不许改时间轴');
  eng.seekMs(NaN);
  assert.strictEqual(eng.state.lastEvent, 'seek-rejected');
});

test('K5 空目标时定位明确拒绝，不给一个假的时间轴', () => {
  const eng = createRhythmEngine({ targets: [], totalMs: 3000, windowMs: 180 });
  eng.seekMs(500);
  assert.strictEqual(eng.state.lastEvent, 'seek-rejected');
  assert.strictEqual(eng.state.timeMs, 0);
  const w = createWaitEngine({ groups: [] });
  w.seekToGroup(2);
  assert.strictEqual(w.state.lastEvent, 'seek-rejected');
});

test('K6 等待定位夹到组范围，不把跳过的组算成已完成', () => {
  const groups = buildGroups(shiftRev.notes, 'R');
  const eng = createWaitEngine({ groups });
  eng.seekToGroup(99);
  assert.strictEqual(eng.state.cursor, groups.length - 1, '越界夹到最后一组');
  assert.strictEqual(eng.state.completed, 0, '跳过去的组不算已完成');
  assert.strictEqual(eng.state.seeked, true);
  eng.seekToGroup(-5);
  assert.strictEqual(eng.state.cursor, 0);
});

test('K7 定位之后仍然要先松开再重按，不因为跳了一下就放行', () => {
  const groups = buildGroups(shiftRev.notes, 'R');
  const eng = createWaitEngine({ groups });
  // 第 5 组（index 4）是 tick 1440 的和弦 60/64/67
  const chord = groups[4];
  assert.deepStrictEqual(chord.pitches, [60, 64, 67]);
  eng.noteOn(60);                     // 先在第一组把 C4 按住（第一组就是 C4，会前进）
  eng.seekToGroup(4);                 // 手上还按着 C4
  assert.strictEqual(eng.state.blocked[60], true, '带过来的音必须要求先松开');
  eng.noteOn(60);
  assert.strictEqual(eng.state.lastEvent, 'need-release');
  eng.noteOff(60);
  eng.noteOn(60);
  eng.noteOn(64);
  eng.noteOn(67);
  assert.strictEqual(eng.state.completed, 1, '按齐三个音才算完成这一组');
});

test('K8 定位接口在 fixture 里如实登记为已实现', () => {
  assert.strictEqual(fixture.practice_defaults.seek_implemented, true);
  assert.match(fixture.practice_defaults.seek_note, /seekMs|seekToGroup/);
  assert.match(fixture.stage_defaults.seek_policy, /skipped|跳过/);
});

// ── 上下文切换后旧回调不能改新状态 ─────────────────────────

test('X1 练习上下文指纹覆盖曲目/版本/模式/手别/速度/循环', () => {
  const i = appRaw.indexOf('function practiceCtxKey()');
  const body = appRaw.slice(i, appRaw.indexOf('function ensureEngine()', i));
  for (const f of ['p.scoreId', 'rev.id', 'p.mode', 'p.hand', 'p.speed', 'p.loopOn',
    'lp.startTick', 'lp.endTick']) {
    assert.ok(body.includes(f), `上下文指纹必须包含 ${f}`);
  }
});

test('X2 绘制帧带代际号，旧帧回调直接返回，不碰新上下文', () => {
  const i = appRaw.indexOf('function startStageFrames()');
  const body = appRaw.slice(i, appRaw.indexOf('// ── 常驻顶条 ──', i));
  assert.ok(/gen\s*!==\s*S\.practice\.frameGen/.test(body),
    '帧回调必须先比对代际号');
  assert.ok(body.includes('stopStageFrames();'), '起新帧之前必须先把旧帧作废');
  const stop = appRaw.slice(appRaw.indexOf('function stopStageFrames()'));
  assert.ok(/frameGen\s*=\s*\(p\.frameGen\s*\|\|\s*0\)\s*\+\s*1/.test(stop.slice(0, 300)),
    'stopStageFrames 必须递增代际号，光 cancel 不够——已排队的那一帧还会跑');
  assert.ok(stop.slice(0, 300).includes('cancelAnimationFrame'), '还要真的取消掉');
});

test('X3 停时钟就是停一切：timer 和绘制帧一起停', () => {
  // 编排层用真调用证明"两样都停了、而且时钟先停"，
  // 不再靠"stopTimer 后 400 字符里有没有出现某个词"——加段注释那种断言就废了。
  const log = [];
  const rt = createRuntime({
    clearTimer: () => log.push('clearTimer'),
    cancelFrames: () => log.push('cancelFrames'),
    stopAudio: () => 0, releaseHeldSilently: () => {},
    pauseIfRunning: () => {}, currentIdentity: () => null
  });
  rt.stopClock();
  assert.deepStrictEqual(log, ['clearTimer', 'cancelFrames'],
    'stopClock 必须两样都停，且只停这两样');
  // 真实 IO 里，清 interval 和停演示墙钟确实接在 clearTimer 上
  const io = appRaw.slice(appRaw.indexOf('var RT = createRuntime({'));
  const ct = io.slice(io.indexOf('clearTimer:'), io.indexOf('cancelFrames:'));
  assert.ok(ct.includes('clearInterval'), '真实 clearTimer 要清 interval');
  assert.ok(ct.includes('demoRunning = false'), '演示墙钟也要停');
  assert.ok(io.slice(io.indexOf('cancelFrames:'), io.indexOf('stopAudio:'))
    .includes('stopStageFrames()'), '真实 cancelFrames 要停绘制帧');
  // 反过来：所有 requestAnimationFrame 只能出现在 startStageFrames 里
  const rafs = [...appRaw.matchAll(/requestAnimationFrame\(/g)].map((m) => m.index);
  const s0 = appRaw.indexOf('function startStageFrames()');
  const s1 = appRaw.indexOf('function stopStageFrames()');
  for (const at of rafs) {
    assert.ok(at > s0 && at < s1,
      'requestAnimationFrame 只允许出现在 startStageFrames 里，不能到处起帧');
  }
});

test('X4 换手别/换速度会重算音条，不沿用上一组', () => {
  const r = Stage.bars({ score: shift, revision: shiftRev, hand: 'R', speed: 1 });
  const l = Stage.bars({ score: shift, revision: shiftRev, hand: 'L', speed: 1 });
  const rHalf = Stage.bars({ score: shift, revision: shiftRev, hand: 'R', speed: 0.5 });
  assert.notDeepStrictEqual(r.map((b) => b.pitch), l.map((b) => b.pitch));
  assert.notDeepStrictEqual(r.map((b) => b.startMs), rHalf.map((b) => b.startMs));
  // 换速度后每个音条的起点正好是两倍
  r.forEach((b, i) => assert.strictEqual(rHalf[i].startMs, b.startMs * 2));
});

test('X5 buildEngine 会重算音条并清空节点池', () => {
  const i = appRaw.indexOf('function buildEngine()');
  const body = appRaw.slice(i, appRaw.indexOf('function newKeysQuiz()', i));
  assert.ok(body.includes('Stage.bars('), '换上下文必须重算音条');
  assert.ok(body.includes('resetBarPool()'), '必须清掉上一首的音条节点');
  assert.ok(body.includes('resetPracticeRuntime()'), '必须先把旧的 timer/声音/按住状态清干净');
});

// ── 画面绝不自己走谱 ───────────────────────────────────────

test('Y1 音条没有任何 CSS 动画或过渡在替它走', () => {
  const rules = [...cssRaw.matchAll(/([^{}]+)\{([^}]*)\}/g)];
  for (const [, sel, body] of rules) {
    if (!/\.bar\b|\.stage__/.test(sel)) { continue; }
    assert.ok(!/(^|[^-])animation\s*:/.test(body),
      `舞台元素不许用 CSS 动画计时：${sel.trim()}`);
    assert.ok(!/transition\s*:/.test(body),
      `舞台元素不许用 transition 假装同步：${sel.trim()}`);
  }
  assert.ok(!/@keyframes/.test(cssRaw), '整份样式里不应有 keyframes 走谱');
});

test('Y2 只有一个走谱时钟：setInterval 只在 startRhythmTimer 与演示播放里创建', () => {
  const ivs = [...appRaw.matchAll(/setInterval\(/g)].map((m) => m.index);
  assert.strictEqual(ivs.length, 2, `setInterval 只应有 2 处，实际 ${ivs.length}`);
  const inRhythm = appRaw.lastIndexOf('function startRhythmTimer()', ivs[0]);
  const inDemo = appRaw.lastIndexOf('function runDemo()', ivs[1]);
  assert.ok(inRhythm >= 0, '第一处必须在 startRhythmTimer 里');
  assert.ok(inDemo >= 0, '第二处必须在 runDemo（演示播放自己的墙钟）里');
});

test('Y3 舞台默认值写进 fixture，可被独立核对', () => {
  const sd = fixture.stage_defaults;
  assert.strictEqual(sd.white_key_px, 46);
  assert.strictEqual(sd.black_key_px, 30);
  assert.strictEqual(sd.white_key_px, Stage.WHITE_W);
  assert.strictEqual(sd.black_key_px, Stage.BLACK_W);
  assert.ok(sd.lead_ms > 0 && sd.trail_ms >= 0);
  // 三种游标来源都得写清楚
  assert.ok(sd.cursor_sources.rhythm.includes('timeMs'));
  assert.ok(sd.cursor_sources.wait.includes('tick'));
  assert.ok(sd.cursor_sources.demo.includes('墙钟'));
  assert.match(sd.interpolation_note, /不是第二个走谱时钟/);
  // 黑键 30px 必须如实标为琴键几何例外
  assert.match(sd.key_geometry_note, /例外/);
  assert.match(sd.key_geometry_note, /除琴键外的所有控件仍按 44×44/);
});

test('Y4 新的未实现能力也如实登记，不靠好看的界面糊过去', () => {
  const ni = fixture.not_implemented;
  for (const k of ['sheet_music_view', 'finger_hints', 'accompaniment', 'real_ai_proposal']) {
    assert.ok(ni[k] && ni[k].length > 6, `not_implemented 里缺 ${k}`);
  }
  // 界面里不能出现"已连接真琴/钢琴发声"这类话
  assert.ok(!/钢琴发声(?!)/.test(htmlRaw));
  assert.ok(/不是钢琴发声/.test(appRaw), '提到浏览器声音时必须否认是钢琴发声');
});

// ── 舞台的界面装配 ─────────────────────────────────────────

test('Z1 顶条常驻曲目/模式/倍率/BPM/输入/输出与暂停停止', () => {
  const bar = htmlRaw.slice(htmlRaw.indexOf('<div class="stagebar"'),
    htmlRaw.indexOf('<div class="stagewrap"'));
  for (const id of ['prScore', 'prModeNow', 'prSpeedNow', 'prBpmNow', 'prIn', 'prOut',
    'btnPrStart', 'btnPrPause', 'btnPrReset']) {
    assert.ok(bar.includes(`id="${id}"`), `顶条必须有 ${id}`);
  }
  // 这些都不能被塞进折叠面板里
  const ctl = htmlRaw.slice(htmlRaw.indexOf('<details class="ctl"'));
  for (const id of ['btnPrStart', 'btnPrPause', 'btnPrReset', 'prIn', 'prOut']) {
    assert.ok(!ctl.includes(`id="${id}"`), `${id} 不许藏进折叠面板`);
  }
  assert.match(cssRaw, /\.stagebar\s*\{[^}]*position:\s*sticky/, '顶条必须常驻');
});

test('Z2 瀑布流、触键线、琴键在同一个平移容器里', () => {
  const stage = htmlRaw.slice(htmlRaw.indexOf('<div class="stage" id="prStage">'),
    htmlRaw.indexOf('<div class="nowrow"'));
  const track = stage.indexOf('id="prTrack"');
  assert.ok(track > 0);
  // 三层都必须在 prTrack 之后（也就是在同一条轨道里）
  for (const id of ['prFlow', 'prHit', 'kbdInner']) {
    assert.ok(stage.indexOf(`id="${id}"`) > track, `${id} 必须在同一条平移轨道里`);
  }
  // 轨道宽度只由 JS 按几何写入一次
  assert.ok(appRaw.includes("$('prTrack').style.width = geo.width + 'px'"),
    '轨道宽度必须来自共用几何');
});

test('Z3 编辑 piano roll 与练习瀑布流是两个控件，没被合并', () => {
  assert.ok(htmlRaw.includes('id="rollCanvas"'), '工作台的 piano roll 必须还在');
  assert.ok(htmlRaw.indexOf('id="rollCanvas"') < htmlRaw.indexOf('id="screen-practice"'),
    'piano roll 属于工作台，不在练习页');
  const practice = htmlRaw.slice(htmlRaw.indexOf('id="screen-practice"'));
  assert.ok(!practice.includes('rollCanvas'), '练习页不得内嵌编辑用 piano roll');
  // 两者的渲染函数各管各的
  assert.ok(appRaw.includes('function renderRoll()') && appRaw.includes('function paintStage()'));
});

test('Z4 AI 调参在窄屏要先真暂停，返回要明确操作', () => {
  const i = appRaw.indexOf('function toggleAi()');
  const body = appRaw.slice(i, appRaw.indexOf('function renderAiPanel()', i));
  assert.ok(body.includes('pauseForAi()'), '窄屏进 AI 区前必须先暂停');
  assert.ok(body.includes('wideScreen()'), '宽屏是侧栏，不该强制暂停');
  const pause = appRaw.slice(appRaw.indexOf('function pauseForAi()'), i);
  assert.ok(pause.includes('stopTimer()') && pause.includes('Audio.stopAll()')
    && pause.includes('pauseByUser()'), '暂停必须是真停：timer、声音、引擎状态');
  const close = appRaw.slice(appRaw.indexOf('function closeAi()'));
  assert.match(close.slice(0, 600), /按「继续」才会接着走/,
    '返回不许偷偷自动继续，要用户再点一次');
});

test('Z5 未标注左右手时常驻提示，且给得出查看入口', () => {
  assert.ok(htmlRaw.includes('id="prHandNote"'), '手别说明要有常驻位置');
  assert.ok(appRaw.includes('没有标注左右手（hand=unknown）'), '必须说清是未标注');
  assert.ok(appRaw.includes('切回「双手」就能看到全部'), '必须给出查看入口');
  assert.ok(appRaw.includes('不猜手别'), '必须明说不猜');
});

// ════════════ 13. 独立验收返修（五项永久回归） ════════════
//
// 每一条都对应 .tmp/f15-independent-20260909/review.txt 里的一个反例。
// 预期仍然是手算的字面量，不是用实现的公式反推出来的。

const { createRuntime } = app;

// ── 反例 1：重启漏清 target.skipped ────────────────────────

test('F1 seek→reset→start 之后，被跳过的目标必须重新可命中', () => {
  // 独立复核的原始反例：C4@0ms、E4@500ms，窗口 100ms，总长 1000ms。
  const mk = () => createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }, { id: 'b', pitch: 64, atMs: 500 }],
    totalMs: 1000, windowMs: 100
  });
  const e = mk();
  e.seekMs(400);
  // 手算：C4 的截止是 0+100=100 < 400 → 被跳过；E4 的截止是 600 > 400 → 不跳过
  assert.strictEqual(e.state.skipped, 1);
  assert.strictEqual(e.targets[0].skipped, true);

  e.reset();
  // reset 是"重新开始一轮"，每一个目标状态都要回到没弹过
  assert.strictEqual(e.targets[0].skipped, false, 'reset 必须清掉 skipped');
  assert.strictEqual(e.targets[0].matched, false);
  assert.strictEqual(e.targets[0].missed, false);
  assert.strictEqual(e.targets[0].errMs, null);
  assert.strictEqual(e.state.skipped, 0);
  assert.strictEqual(e.state.seeked, false, 'reset 也要清掉局部标记');

  e.start();
  e.noteOn(60);
  assert.strictEqual(e.state.matched, 1, '重新开始后 C4 必须能命中');
  assert.strictEqual(e.state.extra, 0, '不能被记成多弹');
});

test('F1b 每一轮的目标状态都一致：连做三轮 seek→reset→start 结果相同', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }, { id: 'b', pitch: 64, atMs: 500 }],
    totalMs: 1000, windowMs: 100
  });
  const runs = [];
  for (let i = 0; i < 3; i += 1) {
    e.seekMs(400);
    e.reset();
    e.start();
    e.noteOn(60);
    // 光比"每轮都一样"不够：漏清 skipped 的写法每轮也都一样（只是每轮都错）。
    // 变异测试就是这样戳穿这条断言的，所以这里必须钉死正确值。
    const s = e.summary();
    assert.strictEqual(s.matched, 1, `第 ${i + 1} 轮应命中 1`);
    assert.strictEqual(s.extra, 0, `第 ${i + 1} 轮不应有多弹`);
    assert.strictEqual(s.skipped, 0, `第 ${i + 1} 轮不应残留跳过`);
    assert.strictEqual(s.partial, false, `第 ${i + 1} 轮是完整的新一轮`);
    runs.push(JSON.stringify(s));
  }
  assert.strictEqual(runs[0], runs[1], '第 2 轮结果必须和第 1 轮一样');
  assert.strictEqual(runs[1], runs[2], '第 3 轮结果必须和第 1 轮一样');
});

test('F1c 循环回绕仍然走 clearLap，不是整轮 reset（局部标记要留住）', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 1100 }, { id: 'b', pitch: 64, atMs: 1800 }],
    totalMs: 3000, windowMs: 100, loopMs: { start: 1000, end: 2000 }
  });
  e.start();
  e.seekMs(1500);
  assert.strictEqual(e.state.skipped, 1);
  assert.strictEqual(e.summary().partial, true);
  e.advance(600);                      // 1500+600=2100 ≥ 2000 → 回绕
  assert.strictEqual(e.state.laps, 1);
  assert.strictEqual(e.summary().partial, true, '回绕不许清掉局部标记');
  assert.strictEqual(e.targets[0].skipped, false, '新的一圈里被跳过的目标重新上场');
  assert.strictEqual(e.state.seeks, 1, '回绕不是一次新的定位');
});

// ── 反例 2：目标提示与引擎不同源 ──────────────────────────

test('F2 liveTargets 是唯一的有效目标定义，跳过的目标不出现在任何投影里', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }, { id: 'b', pitch: 64, atMs: 500 },
      { id: 'c', pitch: 67, atMs: 1000 }],
    totalMs: 3000, windowMs: 100
  });
  e.start();
  e.seekMs(900);
  // 手算：a 截止 100、b 截止 600，都在 900 之前 → 跳过 2 个；c 截止 1100 → 还在场上
  assert.strictEqual(e.state.skipped, 2);
  const live = e.liveTargets();
  assert.deepStrictEqual(live.map((t) => t.id), ['c'],
    '定位到 900ms 之后，唯一还该弹的是 C 那个目标');
  // 这就是界面上"下一个目标"该显示的那一个 —— 不是 targets[0]
  assert.notStrictEqual(live[0].id, e.targets[0].id);
  assert.strictEqual(live[0].atMs, 1000);
});

test('F2b 命中和漏音也会从 liveTargets 里消失', () => {
  const e = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }, { id: 'b', pitch: 64, atMs: 500 }],
    totalMs: 3000, windowMs: 100
  });
  e.start();
  assert.strictEqual(e.liveTargets().length, 2);
  e.noteOn(60);
  assert.deepStrictEqual(e.liveTargets().map((t) => t.id), ['b'], '命中后应移出');
  e.advance(700);                       // 越过 b 的截止 600
  assert.deepStrictEqual(e.liveTargets(), [], '漏掉后也应移出');
});

test('F2c 界面三处投影都必须调 liveTargets()，不许自己写 filter', () => {
  // 这条是"别再写第四遍"的形状防回归，真正的输出证据在浏览器脚本里。
  const ui = appRaw.slice(appRaw.indexOf('// ═══════════════════════════ 9. UI'));
  const hand = [...ui.matchAll(/\.filter\(function \([a-z0-9]+\) \{ return !\w+\.matched/g)];
  assert.deepStrictEqual(hand, [],
    '界面里不许再出现手写的 matched/missed 过滤，一律走 engine.liveTargets()');
  assert.ok(ui.split('liveTargets()').length - 1 >= 3,
    '至少三处投影（音条高亮、当前/下一组、下一个目标文字）都要走它');
});

// ── 反例 3：局部成绩要贯穿界面 ────────────────────────────

test('F3 两台引擎都给出统一的局部练习标记', () => {
  const r = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }], totalMs: 1000, windowMs: 100
  });
  assert.strictEqual(r.summary().partial, false);
  r.start();
  r.seekMs(500);
  assert.strictEqual(r.summary().partial, true);
  assert.strictEqual(r.summary().partialLabel, '局部练习');
  assert.match(r.summary().seekNote, /不是完整一遍/);

  const w = createWaitEngine({
    groups: buildGroups([
      { id: '1', start_tick: 0, duration_tick: 240, pitch: 60, hand: 'R' },
      { id: '2', start_tick: 480, duration_tick: 240, pitch: 62, hand: 'R' }
    ], 'R')
  });
  assert.strictEqual(w.summary().partial, false);
  w.seekToGroup(1);
  assert.strictEqual(w.summary().partial, true);
  assert.strictEqual(w.summary().partialLabel, '局部练习');
});

test('F3b 等待模式跳到尾组按完，说的是"局部"不是"全部完成"', () => {
  const groups = buildGroups([
    { id: '1', start_tick: 0, duration_tick: 240, pitch: 60, hand: 'R' },
    { id: '2', start_tick: 480, duration_tick: 240, pitch: 62, hand: 'R' },
    { id: '3', start_tick: 960, duration_tick: 240, pitch: 64, hand: 'R' }
  ], 'R');
  const e = createWaitEngine({ groups });
  e.seekToGroup(2);                     // 直接跳到最后一组
  e.noteOn(64);
  assert.strictEqual(e.state.finished, true);
  assert.match(e.state.message, /不是完整一遍/, '跳过去练完不能冒充整段完成');
  assert.ok(!/全部完成|全部目标组完成/.test(e.state.message));
  assert.strictEqual(e.summary().partial, true);
  assert.strictEqual(e.summary().groupsDone, 1, '只完成了 1 组，不是 3 组');

  // 对照：老老实实从头弹完，说的还是"全部完成"
  const clean = createWaitEngine({ groups: buildGroups([
    { id: '1', start_tick: 0, duration_tick: 240, pitch: 60, hand: 'R' }
  ], 'R') });
  clean.noteOn(60);
  assert.strictEqual(clean.summary().partial, false);
  assert.match(clean.state.message, /全部完成/);
});

test('F3c 局部标记只有真正重新开始才清，循环回绕留着', () => {
  const w = createWaitEngine({
    groups: buildGroups([
      { id: '1', start_tick: 0, duration_tick: 240, pitch: 60, hand: 'R' },
      { id: '2', start_tick: 480, duration_tick: 240, pitch: 62, hand: 'R' }
    ], 'R'),
    loop: true
  });
  w.seekToGroup(1);
  assert.strictEqual(w.summary().partial, true);
  w.noteOn(62);                          // 完成最后一组 → 回绕
  assert.strictEqual(w.state.laps, 1);
  assert.strictEqual(w.summary().partial, true, '回绕不清局部标记');
  w.reset();
  assert.strictEqual(w.summary().partial, false, '重新开始才清');
});

test('F3d 界面确实消费了 seekNote 与局部标记（不是算出来没人用）', () => {
  const ui = appRaw.slice(appRaw.indexOf('// ═══════════════════════════ 9. UI'));
  assert.ok(ui.includes('function partialBanner('), '要有渲染局部标记的地方');
  assert.ok(ui.includes('sm.seekNote'), 'seekNote 必须被渲染出来');
  // 统计里也要看得见
  const stats = ui.slice(ui.indexOf('function renderStats()'),
    ui.indexOf('function setFeedback('));
  assert.ok(stats.includes("stat('本轮范围'"), '统计里要有本轮范围');
  assert.ok(stats.includes("stat('跳过'"), '统计里要有跳过数');
  assert.strictEqual(stats.split('partial').length - 1 >= 2, true,
    '等待和节奏两种模式都要显示局部标记');
});

// ── 反例 4：定位必须清理运行态（控制流，不是正则） ─────────

function fakeIo(log, identity) {
  return {
    clearTimer: () => log.push('clearTimer'),
    cancelFrames: () => log.push('cancelFrames'),
    stopAudio: () => { log.push('stopAudio'); return 2; },
    releaseHeldSilently: () => log.push('releaseHeldSilently'),
    pauseIfRunning: () => log.push('pauseIfRunning'),
    currentIdentity: () => identity()
  };
}

test('F4 stopClock 只停时钟，不碰声音和按住的键', () => {
  const log = [];
  const rt = createRuntime(fakeIo(log, () => 'e1'));
  rt.stopClock();
  assert.deepStrictEqual(log, ['clearTimer', 'cancelFrames']);
});

test('F4b stopAll 的实际调用顺序：时钟 → 声音 → 按住的键', () => {
  const log = [];
  const rt = createRuntime(fakeIo(log, () => 'e1'));
  const r = rt.stopAll();
  // 这是**真的跑了一遍**记下来的顺序，不是在源码里找字符串
  assert.deepStrictEqual(log,
    ['clearTimer', 'cancelFrames', 'stopAudio', 'releaseHeldSilently']);
  assert.strictEqual(r.audioCancelled, 2, '取消掉的声音数要如实往上传');
});

test('F4c seek 必须先整个停干净再跳，最后落在暂停位', () => {
  const log = [];
  const rt = createRuntime(fakeIo(log, () => 'e1'));
  rt.seek(() => log.push('applySeek'));
  assert.deepStrictEqual(log, [
    'clearTimer', 'cancelFrames', 'stopAudio', 'releaseHeldSilently',
    'applySeek', 'pauseIfRunning'
  ]);
  // 顺序不能换：先跳后停，旧 timer 会在新位置上多推进一格
  assert.ok(log.indexOf('clearTimer') < log.indexOf('applySeek'));
  assert.ok(log.indexOf('applySeek') < log.indexOf('pauseIfRunning'));
});

test('F4d 定位落地后引擎停在暂停位，不留"在跑但没时钟"的状态', () => {
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }, { id: 'b', pitch: 64, atMs: 2000 }],
    totalMs: 3000, windowMs: 100
  });
  eng.start();
  assert.strictEqual(eng.state.pausedByUser, false);
  const rt = createRuntime({
    clearTimer: () => {}, cancelFrames: () => {}, stopAudio: () => 0,
    releaseHeldSilently: () => {},
    pauseIfRunning: () => {
      if (eng.state.running && !eng.state.pausedByUser) { eng.pauseByUser(); }
    },
    currentIdentity: () => eng
  });
  rt.seek(() => eng.seekMs(1500));
  assert.strictEqual(eng.state.timeMs, 1500);
  assert.strictEqual(eng.state.pausedByUser, true, '定位之后必须停住');
  // 停住就是真停住：再 advance 也不动
  eng.advance(500);
  assert.strictEqual(eng.state.timeMs, 1500);
});

test('F4e 系统性清理不给用户记重按，等待模式旧按住状态不满足新目标', () => {
  const groups = buildGroups([
    { id: '1', start_tick: 0, duration_tick: 240, pitch: 60, hand: 'R' },
    { id: '2', start_tick: 480, duration_tick: 240, pitch: 60, hand: 'R' }
  ], 'R');
  const eng = createWaitEngine({ groups });
  eng.noteOn(60);                        // 按住 C4，第一组过了
  assert.strictEqual(eng.state.cursor, 1);
  const retriesBefore = eng.state.retries;

  const rt = createRuntime({
    clearTimer: () => {}, cancelFrames: () => {}, stopAudio: () => 0,
    releaseHeldSilently: () => { eng.releaseAllSilently(); },
    pauseIfRunning: () => {}, currentIdentity: () => eng
  });
  rt.seek(() => eng.seekToGroup(1));

  assert.strictEqual(eng.state.retries, retriesBefore,
    '系统清理不许给用户记一次重按');
  assert.deepStrictEqual(eng.state.held, {}, '按住状态要被清干净');
  assert.strictEqual(eng.state.satisfied[60], undefined,
    '旧的按住状态不许直接满足新目标');
  // 必须靠一次真正的新 NoteOn 才能过
  eng.noteOn(60);
  assert.strictEqual(eng.state.finished, true);
});

// ── 反例 5：迟到的 interval 回调不得操作新上下文 ───────────

test('F5 accepts：代际和身份两样都对得上才放行', () => {
  let identity = 'engineA';
  const log = [];
  const rt = createRuntime(fakeIo(log, () => identity));

  rt.stopClock();
  const genA = rt.generation();
  assert.strictEqual(rt.accepts(genA, 'engineA'), true, '当前这一轮应放行');

  // 换曲：新一轮 + 新引擎
  rt.stopClock();
  identity = 'engineB';
  const genB = rt.generation();

  assert.strictEqual(rt.accepts(genA, 'engineA'), false, '旧代际必须被拒');
  assert.strictEqual(rt.accepts(genA, 'engineB'), false, '旧代际带新身份也要拒');
  assert.strictEqual(rt.accepts(genB, 'engineA'), false,
    '同一代但身份换了也要拒——只看代际会漏掉这种');
  assert.strictEqual(rt.accepts(genB, 'engineB'), true);
});

test('F5b 强制调用迟到回调：新引擎的时间一格都不许动', () => {
  // 复刻独立复核的做法：把旧回调抓在手里，换曲之后主动调它。
  // 这里用和生产代码同一个 RT.accepts 做守卫，不是它的副本。
  let engine = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }], totalMs: 3000, windowMs: 100
  });
  const rt = createRuntime({
    clearTimer: () => {}, cancelFrames: () => {}, stopAudio: () => 0,
    releaseHeldSilently: () => {}, pauseIfRunning: () => {},
    currentIdentity: () => engine
  });

  // 第一轮：造一个"interval 回调"，形状和 startRhythmTimer 里的一模一样
  rt.stopClock();
  const genOld = rt.generation();
  const engOld = engine;
  const staleCallback = () => {
    if (!rt.accepts(genOld, engOld)) { return; }
    engine.advance(100);
  };
  staleCallback();
  assert.strictEqual(engine.state.timeMs, 0, '没 start 时 advance 本来就不动');
  engine.start();
  staleCallback();
  assert.strictEqual(engine.state.timeMs, 100, '当前这一轮的回调应该正常推进');

  // 换曲：新引擎、新一轮
  rt.stopClock();
  engine = createRhythmEngine({
    targets: [{ id: 'z', pitch: 72, atMs: 0 }], totalMs: 3000, windowMs: 100
  });
  engine.start();
  const before = engine.state.timeMs;

  staleCallback();                       // 强制调用迟到的旧回调
  staleCallback();
  staleCallback();
  assert.strictEqual(engine.state.timeMs, before,
    '迟到的旧回调把新引擎推进了——这正是独立复核抓到的那一条');
});

test('F5c 生产代码里的 interval 回调第一句就是守卫', () => {
  // 控制流本身由 F5/F5b 覆盖；这一条只保证守卫真的被装在调用点上。
  for (const fn of ['function startRhythmTimer()', 'function runDemo()']) {
    const i = appRaw.indexOf(fn);
    assert.ok(i > 0, `找不到 ${fn}`);
    const iv = appRaw.indexOf('setInterval(function () {', i);
    assert.ok(iv > 0, `${fn} 里应有 setInterval`);
    const head = appRaw.slice(iv, iv + 220);
    assert.match(head, /if \(!RT\.accepts\([a-zA-Z]+, [a-zA-Z]+\)\) \{ return; \}/,
      `${fn} 的回调第一句必须是 RT.accepts 守卫`);
  }
});

test('F5d stopTimer / resetPracticeRuntime 走的是同一套编排', () => {
  // 上一版这里检查"stopTimer 后 400 字符内有没有 stopStageFrames()"，
  // 加一段注释就能让它失效（确实发生了）。改成检查它委托给 Runtime，
  // 真正的顺序保证在 F4/F4b/F4c 那几条控制流测试里。
  const st = appRaw.slice(appRaw.indexOf('function stopTimer()'));
  assert.match(st.slice(0, 120), /RT\.stopClock\(\)/,
    'stopTimer 必须委托给 Runtime，不再自己写一套');
  const rp = appRaw.slice(appRaw.indexOf('function resetPracticeRuntime()'));
  assert.match(rp.slice(0, 400), /RT\.stopAll\(\)/,
    'resetPracticeRuntime 必须委托给 Runtime');
  const sr = appRaw.slice(appRaw.indexOf('function seekRuntime('));
  assert.match(sr.slice(0, 400), /RT\.seek\(/, '定位必须走统一编排');
  // 两个定位入口都必须经过 seekRuntime
  const ui = appRaw.slice(appRaw.indexOf('function renderSeekRow()'),
    appRaw.indexOf('function wideScreen()'));
  assert.strictEqual(ui.split('seekRuntime(').length - 1, 2,
    '节奏时间轴和等待上一组/下一组，两个入口都要走 seekRuntime');
  assert.ok(!/e2\.seekMs\(|e2\.seekToGroup\(/.test(ui),
    '不许绕过编排直接调引擎的 seek');
});

// ════════════ 14. 暂停 / AI 入口的清理（独立复验反例） ════════════
//
// 反例（.tmp/f15-independent-recheck-20260909/pause-held.json）：
//   节奏模式开始 → 合成 pointerdown（held=1）→ 真实点击暂停 → held 仍为 1；
//   继续 → 进窄屏 AI 区 → 返回 → held 仍为 1。
// 根因：这两个入口只调 stopTimer() + Audio.stopAll()，没走定位那套完整清理。
//
// 复核方同时提醒："不要把 RT.stopAll 的单元测试当成每个界面暂停入口都用了它的证明。"
// 说得对。所以这一节分两层：
//   P1–P3  清理**契约**：拿真引擎跑一遍，断言 held 清了、计数一个没动。
//   P4     调用点**覆盖**：列出所有界面暂停入口，逐个要求接上共用清理。
//          这一条是词法伴随证据，**不是**证明——真正的证明是浏览器回归
//          （.tmp/f15-pause-20260909/browser-pause.py，逐条撤回会变红）。

test('P1 系统清理把按住的键清空，且一个计数都不动', () => {
  const groups = buildGroups([
    { id: '1', start_tick: 0, duration_tick: 240, pitch: 60, hand: 'R' },
    { id: '2', start_tick: 480, duration_tick: 240, pitch: 62, hand: 'R' }
  ], 'R');
  const eng = createWaitEngine({ groups });
  eng.noteOn(60);            // 按对并过组
  eng.noteOn(99);            // 错音一次
  const before = {
    wrong: eng.state.wrongCount, retries: eng.state.retries,
    completed: eng.state.completed, cursor: eng.state.cursor
  };
  assert.strictEqual(before.wrong, 1);
  assert.ok(Object.keys(eng.state.held).length > 0);

  const log = [];
  const rt = createRuntime({
    clearTimer: () => log.push('clearTimer'),
    cancelFrames: () => log.push('cancelFrames'),
    stopAudio: () => { log.push('stopAudio'); return 2; },
    releaseHeldSilently: () => { log.push('release'); eng.releaseAllSilently(); },
    pauseIfRunning: () => {},
    currentIdentity: () => eng
  });
  rt.stopAll();

  assert.deepStrictEqual(log,
    ['clearTimer', 'cancelFrames', 'stopAudio', 'release'], '清理顺序');
  assert.deepStrictEqual(eng.state.held, {}, '按住的键必须清空');
  assert.strictEqual(eng.state.wrongCount, before.wrong, '不许多记错音');
  assert.strictEqual(eng.state.retries, before.retries, '不许多记重按');
  assert.strictEqual(eng.state.completed, before.completed, '不许改成绩');
  assert.strictEqual(eng.state.cursor, before.cursor, '不许推进目标');
});

test('P2 暂停清理不动时间轴位置，继续时从原处接着走', () => {
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }, { id: 'b', pitch: 64, atMs: 2000 }],
    totalMs: 5000, windowMs: 180
  });
  eng.start();
  eng.advance(700);
  eng.noteOn(60);                       // 先命中一个，确认成绩不会被清理抹掉
  const snap = {
    t: eng.state.timeMs, matched: eng.state.matched,
    missed: eng.state.missed, extra: eng.state.extra
  };

  const rt = createRuntime({
    clearTimer: () => {}, cancelFrames: () => {}, stopAudio: () => 1,
    releaseHeldSilently: () => {},
    pauseIfRunning: () => {
      if (eng.state.running && !eng.state.pausedByUser) { eng.pauseByUser(); }
    },
    currentIdentity: () => eng
  });
  eng.pauseByUser();                    // 用户按下暂停
  rt.stopAll();                         // 界面随后走统一清理

  assert.strictEqual(eng.state.timeMs, snap.t, '暂停必须保留当前位置');
  assert.strictEqual(eng.state.matched, snap.matched, '成绩不被清理抹掉');
  assert.strictEqual(eng.state.missed, snap.missed);
  assert.strictEqual(eng.state.extra, snap.extra);
  assert.strictEqual(eng.state.pausedByUser, true);

  // 清理之后时间轴真的停住：再 advance 也不动
  eng.advance(500);
  assert.strictEqual(eng.state.timeMs, snap.t, '暂停期间时钟不许走');

  // 只有明确恢复才继续
  eng.resume();
  eng.advance(300);
  assert.strictEqual(eng.state.timeMs, snap.t + 300, '继续后从原处接着走');
});

test('P3 清理后旧回调立刻失效，恢复时拿到的是新一轮的身份', () => {
  const eng = createRhythmEngine({
    targets: [{ id: 'a', pitch: 60, atMs: 0 }], totalMs: 3000, windowMs: 180
  });
  eng.start();
  const rt = createRuntime({
    clearTimer: () => {}, cancelFrames: () => {}, stopAudio: () => 0,
    releaseHeldSilently: () => {}, pauseIfRunning: () => {}, currentIdentity: () => eng
  });
  const genRunning = rt.generation();
  assert.strictEqual(rt.accepts(genRunning, eng), true);

  rt.stopAll();                          // 暂停 / 进 AI 区都走它
  assert.strictEqual(rt.accepts(genRunning, eng), false,
    '清理之后，暂停前那一轮的回调必须立刻失效');

  // 恢复：新一轮拿到新代际，旧的仍然被拒
  const genResumed = rt.stopClock();
  assert.strictEqual(rt.accepts(genRunning, eng), false);
  assert.strictEqual(rt.accepts(genResumed, eng), true);
});

test('P4 每个界面暂停入口都接上了共用清理（词法伴随证据，不是证明）', () => {
  // 复核方明确说过：RT.stopAll 的单元测试不能当成"每个入口都用了它"的证明。
  // 所以这一条只做"别再漏接"的形状防回归，真正的证明在浏览器回归里。
  const ui = appRaw.slice(appRaw.indexOf('// ═══════════════════════════ 9. UI'));

  // 1) 窄屏进 AI 区
  const ai = ui.slice(ui.indexOf('function pauseForAi()'), ui.indexOf('function toggleAi()'));
  assert.ok(ai.includes('resetPracticeRuntime()'),
    'pauseForAi 必须走共用清理');
  assert.ok(!/stopTimer\(\);\s*\n\s*Audio\.stopAll\(\);/.test(ai),
    'pauseForAi 不许再用 stopTimer + Audio.stopAll 这对半吊子组合');

  // 2) 普通暂停
  const btn = ui.slice(ui.indexOf("$('btnPrPause').addEventListener"),
    ui.indexOf("$('btnPrReset').addEventListener"));
  assert.ok(btn.includes('resetPracticeRuntime()'), '普通暂停必须走共用清理');
  assert.ok(!/stopTimer\(\);\s+\/\/[^\n]*\n\s*Audio\.stopAll\(\);/.test(btn),
    '普通暂停不许再用 stopTimer + Audio.stopAll 这对半吊子组合');
  // 恢复分支必须仍然只重建一个 timer，且不自动播放别的东西
  assert.ok(btn.includes('startRhythmTimer();'), '恢复要重建时钟');
  assert.ok(btn.indexOf('resume();') < btn.indexOf('startRhythmTimer();'),
    '先 resume 再建时钟');

  // 3) 返回练习不自动播放
  const close = ui.slice(ui.indexOf('function closeAi()'), ui.indexOf('function renderAiPanel()'));
  assert.ok(!/startRhythmTimer\(|\.resume\(/.test(close),
    '从 AI 区返回不许自动恢复播放，必须由用户再点一次');

  // 4) 全局：Audio.stopAll 只允许出现在共用清理的 IO 里，别处不许自己拼一套。
  //    只扫**可执行代码**——注释里提到这个名字（解释为什么不能那样写）不算违规。
  const code = ui
    .split(String.fromCharCode(10))
    .map((l) => l.replace(/\/\/.*$/, ''))
    .join(String.fromCharCode(10));
  const calls = [...code.matchAll(/Audio\.stopAll\(\)/g)].map((m) => m.index);
  const ioStart = code.indexOf('var RT = createRuntime({');
  const ioEnd = code.indexOf('function stopTimer()');
  assert.ok(ioStart > 0 && ioEnd > ioStart);
  assert.strictEqual(calls.length, 1,
    `Audio.stopAll 在可执行代码里只应有一处（共用清理的 IO），实际 ${calls.length}`);
  assert.ok(calls[0] > ioStart && calls[0] < ioEnd,
    'Audio.stopAll 只能由共用清理调用，界面各处不许自己拼清理');
});
