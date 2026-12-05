// 选曲入口：把一首已批准的谱子指派给这台琴，设备自己去取。
//
// 这里不下发谱子，也不判定弹得对不对。它只做一件事：告诉服务器"这台琴该弹哪一首
// 的哪一段"。设备在下一次心跳看到 score_id 变了，自己把整首取回去。
//
// 服务器会拒掉一些看起来合理的选择，每一种都有具体原因，不能笼统报"失败"：
// 区间正好切断一个还没放开的音、整段超出设备一次装得下的组数、谱子还没批准。
// 人得知道该改什么才能成功。

const REFUSALS = {
  practice_span_too_long: '这一段超出设备一次装得下的长度，选短一点的结束时间。',
  range_crosses_sustained_note: '结束时间正好切在一个还没放开的音上，设备会等一个它没听见开头的音。换一个结束时间。',
  invalid_practice_range: '开始和结束时间不合法，结束必须晚于开始且不超过全曲长度。',
  practice_group_capacity: '这首谱子的音符组太多，超出一次能下发的上限。',
  practice_chord_capacity: '谱子里有一组同时按下的音超过 16 个，设备装不下。',
  outside_keyboard: '谱子里有音超出 88 键范围（A0–C8）。',
  approved_revision_required: '这一版谱子还没通过确认，先在曲库里确认后再指派。',
  revision_not_found: '找不到这一版谱子，刷新曲目列表后再试。',
  device_forbidden: '这台琴不在你名下，不能给它指派曲子。',
  practice_assignment_not_found: '当前没有指派任何曲子。',
};

function refusalText(code, fallback) {
  return REFUSALS[code] || fallback || ('服务器拒绝了这次指派：' + (code || '原因未知'));
}

function formatDuration(us) {
  const total = Math.round(us / 1000000);
  return Math.floor(total / 60) + ' 分 ' + String(total % 60).padStart(2, '0') + ' 秒';
}

// 固定定位一次点得出几个键。与设备端 QUALITY_LOCATE_MAX_TARGETS 一致，
// 也与 song-follow.mjs 的 LOCATE_MAX_TARGETS 是同一个数。
const LIT_AT_ONCE = 4;

import {practiceTimeline} from './music-timeline.mjs';
import {
  PLAY_MODES,
  DEFAULT_SPLIT_NOTE,
  buildKeyboardLayout,
  projectNotesForPlayMode,
  buildPracticeSteps,
  renderSynthesiaFrame,
} from './synthesia-engine.mjs';

export function createPracticePicker({device, request, startFollow, document: doc = document}) {
  // 质检页可以换设备，所以 device 允许传一个取值函数，不是一次性定死的字符串。
  const deviceId = () => (typeof device === 'function' ? device() : device);
  let scores = [];
  let duration = 0;          // 当前选中那一版的总长，微秒
  let busy = false;

  const card = doc.createElement('div');
  card.className = 'qc-picker';

  const intro = doc.createElement('p');
  intro.textContent = '选一首已确认的谱子指派给这台琴。指派之后设备会在下一次心跳自己把整首取回去，' +
    '页面不参与传谱，也不参与判定。';

  const pick = doc.createElement('select');
  pick.setAttribute('aria-label', '选择曲目');

  const rangeLabel = doc.createElement('label');
  rangeLabel.textContent = '练习到 ';
  const range = doc.createElement('select');
  range.setAttribute('aria-label', '练习区间');
  rangeLabel.append(range);

  const status = doc.createElement('p');
  status.setAttribute('role', 'status');
  status.textContent = '尚未读取曲目列表。';

  const current = doc.createElement('p');
  current.className = 'qc-picker-current';
  current.textContent = '';

  const progress = doc.createElement('p');
  progress.className = 'qc-picker-progress';
  progress.setAttribute('role', 'status');
  progress.textContent = '';

  const row = doc.createElement('div');
  row.className = 'qc-modes';

  function button(text, handler, primary) {
    const node = doc.createElement('button');
    node.type = 'button';
    node.textContent = text;
    if (primary) node.className = 'primary';
    node.addEventListener('click', handler);
    return node;
  }

  const assignBtn = button('指派给这台琴', () => assign(), true);
  const followBtn = button('开始跟弹', () => follow());
  const clearBtn = button('清除指派', () => clear());
  const refreshBtn = button('读取曲目列表', () => refresh());
  row.append(assignBtn, followBtn, clearBtn, refreshBtn);

  // 真琴跟弹同步 Synthesia 60fps 视觉瀑布流舞台（挂在第 8 个子节点，不改变前 7 个节点索引）
  const followStage = doc.createElement('div');
  followStage.className = 'qc-follow-stage';
  const followCanvas = doc.createElement('canvas');
  followCanvas.width = 1040;
  followCanvas.height = 320;
  if (followCanvas.style) {
    followCanvas.style.cssText = 'display:block;width:100%;height:260px;background:#fbfaf5;border:1px solid #dde2db;border-radius:10px;margin-top:8px';
  }
  followCanvas.setAttribute('aria-label', '真琴跟弹实时瀑布流与88键提示');
  followStage.append(followCanvas);
  card.append(intro, pick, rangeLabel, row, status, current, progress, followStage);

  const followCtx = typeof followCanvas.getContext === 'function' ? followCanvas.getContext('2d') : null;
  const followLayout = buildKeyboardLayout(1040);
  let loadedNotes = [];
  let loadedSteps = [];
  let lastFollowState = null;
  let lastHeldSet = new Set();

  function renderFollowCanvas() {
    if (!followCtx) return;
    const idx = lastFollowState?.index ?? 0;
    const activeStep = loadedSteps[idx] || null;
    const nowSec = activeStep ? activeStep.time : (loadedSteps.at(-1)?.end ?? 0);
    const targets = activeStep ? activeStep.pitches : [];
    renderSynthesiaFrame(followCtx, {
      width: 1040,
      height: 320,
      keyboardHeight: 76,
      layout: followLayout,
      notes: loadedNotes,
      nowSec,
      zoom: 1,
      labelMode: 'pitch',
      playMode: PLAY_MODES.SINGLE,
      splitNote: DEFAULT_SPLIT_NOTE,
      heldNotes: lastHeldSet,
      targetNotes: targets,
    });
  }

  function rangeChoices(total) {
    // 整首优先：切一段常常正好切断一个还没放开的音，被服务器拒掉。
    const options = [{label: '整首（' + formatDuration(total) + '）', value: total}];
    for (const seconds of [30, 60, 120, 180]) {
      const us = seconds * 1000000;
      if (us < total) options.push({label: '前 ' + seconds + ' 秒', value: us});
    }
    return options;
  }

  function fillRange() {
    range.replaceChildren();
    for (const choice of rangeChoices(duration)) {
      const option = doc.createElement('option');
      option.value = String(choice.value);
      option.textContent = choice.label;
      range.append(option);
    }
    range.value = String(duration);
  }

  async function refresh() {
    if (busy) return;
    busy = true;
    status.textContent = '正在读取曲目列表…';
    try {
      const listed = await request('GET', '/scores');
      if (listed.status !== 200) {
        status.textContent = refusalText(listed.body && listed.body.code, '读取曲目列表失败。');
        return;
      }
      scores = (listed.body.items || []).filter(item => item.revision_id);
      pick.replaceChildren();
      for (const score of scores) {
        const option = doc.createElement('option');
        option.value = score.revision_id;
        option.textContent = score.title;
        pick.append(option);
      }
      if (!scores.length) {
        status.textContent = '曲库里还没有已确认的谱子。先在曲库导入并确认一首。';
        duration = 0;
        fillRange();
        return;
      }
      pick.value = scores[0].revision_id;
      await loadDuration();
      await showCurrent();
    } finally {
      busy = false;
    }
  }

  async function loadDuration() {
    const revision = await request('GET', '/revisions/' + pick.value);
    if (revision.status !== 200) {
      duration = 0;
      status.textContent = refusalText(revision.body && revision.body.code, '读取这一版谱子失败。');
      fillRange();
      return;
    }
    duration = revision.body.preview.timeline.duration_us;
    if (Array.isArray(revision.body?.preview?.notes)) {
      const timeline = practiceTimeline({
        status: 'approved',
        revision_id: pick.value,
        preview: revision.body.preview,
      });
      loadedNotes = projectNotesForPlayMode(timeline.notes, {playMode: PLAY_MODES.SINGLE});
      loadedSteps = buildPracticeSteps(loadedNotes);
      renderFollowCanvas();
    }
    fillRange();
    status.textContent = '这一版全长 ' + formatDuration(duration) + '。';
  }

  async function showCurrent() {
    const shown = await request('GET', '/practice/' + deviceId() + '/assignment');
    if (shown.status !== 200) {
      current.textContent = '当前没有指派任何曲子。';
      return;
    }
    const body = shown.body;
    current.textContent = '当前指派：' + body.title + '（' + body.group_count + ' 组 / ' +
      body.page_count + ' 页，上限 ' + body.max_groups + ' 组）。' +
      '设备取完整首才开始跟弹，取到一半不算。';
  }

  async function assign() {
    if (busy || !pick.value) return;
    busy = true;
    assignBtn.disabled = true;
    status.textContent = '正在指派…';
    try {
      const result = await request('PUT', '/practice/' + deviceId() + '/assignment',
                                   {revision_id: pick.value, a_us: 0, b_us: Number(range.value)});
      if (result.status !== 200) {
        status.textContent = refusalText(result.body && result.body.code);
        return;
      }
      status.textContent = '已指派 ' + result.body.group_count + ' 组 / ' +
        result.body.page_count + ' 页。设备会在下一次心跳发现并自己取回，通常一分钟内。';
      await showCurrent();
    } finally {
      busy = false;
      assignBtn.disabled = false;
    }
  }

  async function clear() {
    if (busy) return;
    busy = true;
    try {
      const result = await request('DELETE', '/practice/' + deviceId() + '/assignment');
      status.textContent = (result.status === 200 && result.body && result.body.cleared)
        ? '已清除指派。设备手里那首要到下次重启或换曲才会放掉。'
        : '当前本来就没有指派。';
      await showCurrent();
    } finally {
      busy = false;
    }
  }

  // 设备报上来的进度。total 为 0 表示没在跟弹——不能把 0/0 显示成"第 0 组"。
  // 灯一次只点得出 4 个键，一组却可能有 16 个音；点不出来的那些必须说出来，
  // 否则人会照着灯弹，然后奇怪为什么不推进。
  function showProgress(follow, keys = null) {
    lastFollowState = follow || null;
    lastHeldSet = new Set();
    if (Array.isArray(keys)) {
      keys.forEach((k, i) => {
        if (k?.held) lastHeldSet.add(i + 21);
      });
    }
    renderFollowCanvas();
    if (!follow || !follow.total) {
      progress.textContent = '';
      return;
    }
    if (follow.index >= follow.total) {
      progress.textContent = '整首弹完了（共 ' + follow.total + ' 组）。' + wrongText(follow);
      return;
    }
    const lit = Math.min(follow.notes, LIT_AT_ONCE);
    const hidden = follow.notes > LIT_AT_ONCE
      ? '；这一组 ' + follow.notes + ' 个音，灯上只看得到 ' + lit + ' 个，其余要靠谱面'
      : '';
    progress.textContent = '跟弹中：第 ' + (follow.index + 1) + ' / ' + follow.total + ' 组' +
      hidden + '。' + wrongText(follow);
  }

  // 按错的次数只是计数：按错不阻塞推进，判定始终只在设备引擎里。
  // 说法保持中性——这是反馈，不是训话。
  function wrongText(follow) {
    const here = follow.wrong || 0;
    const run = follow.wrong_total || 0;
    if (!run) return '';
    const thisGroup = here ? '这一组按错 ' + here + ' 次；' : '';
    return '（' + thisGroup + '本轮累计 ' + run + ' 次）';
  }

  // 这台琴的固件支不支持跟弹，要在人点之前就说。以前按钮一直是可点的，
  // 点下去命令发出去、被设备拒掉，页面却已经说了"已请求开始跟弹"——那是假话。
  let followSupported = true;
  function setFollowSupported(supported) {
    followSupported = supported !== false;
    followBtn.disabled = !followSupported;
    followBtn.title = followSupported ? '' : '这台琴的固件还不支持跟弹';
  }

  // 开始跟弹走的是质检命令通路，不是音乐 API；由外面注入。
  // 设备要先把整首取回去才开得了，所以这里如实说明可能要等一下。
  async function follow() {
    if (!followSupported) {
      status.textContent = '这台琴的固件还不支持跟弹，升级固件之后才能用。';
      return;
    }
    if (typeof startFollow !== 'function') {
      status.textContent = '这个页面没有接质检命令通路，开不了跟弹。';
      return;
    }
    followBtn.disabled = true;
    status.textContent = '正在请求开始跟弹…';
    try {
      const result = await startFollow();
      status.textContent = result && result.ok
        ? '已请求开始跟弹。设备要先把整首取回去才点得亮第一组；' +
          '刚指派完的话通常要等一次心跳。'
        : (result && result.message) || '设备没有接受跟弹请求。';
    } finally {
      followBtn.disabled = false;
    }
  }

  // 从曲库直接开练：不经过这里的下拉框，指定哪一版、练到哪。
  // 曲库页知道人选了哪一首，没必要让人到这一页再选一次同一首。
  async function assignRevision(revisionId, bUs) {
    if (busy) return {ok: false, message: '上一个操作还没做完，稍后再试。'};
    busy = true;
    let outcome;
    try {
      const result = await request('PUT', '/practice/' + deviceId() + '/assignment',
                                   {revision_id: revisionId, a_us: 0, b_us: bUs});
      outcome = result.status === 200
        ? {ok: true, message: '已指派 ' + result.body.group_count + ' 组 / ' + result.body.page_count + ' 页。'}
        : {ok: false, message: refusalText(result.body && result.body.code)};
      status.textContent = outcome.message;
    } finally {
      busy = false;
    }
    if (!outcome.ok) return outcome;
    // 指派成功后把这一页也对上：下拉框停在刚指派的那一首，不是列表第一首。
    await refresh();
    if (scores.some(score => score.revision_id === revisionId)) {
      pick.value = revisionId;
      await loadDuration();
    }
    status.textContent = outcome.message + ' 设备会在下一次心跳自己取回整首，通常一分钟内。';
    return outcome;
  }

  // 专注跟弹时这一张卡只剩"弹到哪儿了"。从曲库一键进来的人，指派和开跟弹都已经
  // 替他做完了；剩下这些按钮对他没有意义，"清除指派"还会把他的曲子清掉。
  // 要换曲子就回曲库换，那才是他挑曲子的地方。
  function focus(on) {
    for (const node of [intro, pick, rangeLabel, row, status, current]) {
      node.hidden = on;
    }
  }

  // 换设备时不发请求：把上一台琴的指派清掉并说清楚，读曲库由人点。
  function reset() {
    current.textContent = '';
    progress.textContent = '';
    loadedNotes = [];
    loadedSteps = [];
    lastFollowState = null;
    lastHeldSet = new Set();
    renderFollowCanvas();
    status.textContent = deviceId()
      ? '换了设备，点“读取曲目列表”查看这台琴指派了什么。'
      : '尚未选择设备。';
  }

  pick.addEventListener('change', () => { loadDuration(); });

  return {element: card, refresh, reset, showProgress, refusalText, assignRevision, focus,
          setFollowSupported};
}
