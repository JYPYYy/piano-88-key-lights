// 灯键对位校准面板：点一个键、等人按、记一次，够样本了给结论。
//
// 判定与统计全部在 calibration.mjs，这里只负责界面和"人按了哪个键"的边沿检测。
// 面板自己不写设备配置：它只给出测量结论，采纳与否由人决定，写入由设备侧校准模块负责。

import {createSession, nextKey, record, recommendation, MIN_SAMPLES} from './calibration.mjs';

// 存在本机，不上服务器：服务端的质检记录 schema 加不了字段（见 stop 里的说明）。
const STORE_KEY = 'piano.calibration.lastReport';

const VERDICT_TEXT = {
  insufficient: '样本不够',
  aligned: '已经对齐',
  inconsistent: '按得不一致',
  offset: '测到偏移',
  segmented: '灯带中途断开',
};

export function createCalibrationPanel({container, locate, noteName, document: doc = document}) {
  let session = null;
  let prompted = null;      // 当前点亮的键
  let baseline = null;      // 点亮那一刻的按下次数与按住状态，用来做增量检测
  let lit = false;          // 设备确认这一轮的灯真的亮了没有
  let pendingCommandId = null;   // 这一轮点灯命令的编号，用来认回执
  let lastReport = '';           // 最近一次结论与样本，整理成可复制的一段

  const card = doc.createElement('div');
  card.className = 'qc-calibrate';
  const title = doc.createElement('h3');
  title.textContent = '灯键对位校准（测量）';
  const intro = doc.createElement('p');
  // 新旧固件的定位宽度不同，先说明观察亮区中心，避免把邻键光晕当成目标。
  intro.textContent = '随机点亮一个键，请按你看到亮的那个键。' +
    '新版单个目标不借邻键；旧固件若看上去像亮了三个——按中间那个，并先核对固件版本。' +
    `至少 ${MIN_SAMPLES} 轮有效才出结论；看不清就跳过，跳过不算数但也不会算错。` +
    '结论只是测量结果，是否采纳由你决定，本面板不会自己改设备配置。';
  const prompt = doc.createElement('p');
  prompt.className = 'qc-calibrate-prompt';
  prompt.textContent = '尚未开始';
  const stats = doc.createElement('p');
  stats.setAttribute('role', 'status');
  stats.textContent = '';
  const verdict = doc.createElement('p');
  verdict.className = 'qc-calibrate-verdict';
  verdict.textContent = '';

  const row = doc.createElement('div');
  row.className = 'qc-modes';
  const startBtn = button('开始校准测量', () => start());
  const skipBtn = button('这轮看不清 · 跳过', () => answer(null));
  const stopBtn = button('结束并出结论', () => stop());
  const copyBtn = button('复制结论与样本', () => copy());
  copyBtn.hidden = true;
  const copyNote = doc.createElement('p');
  copyNote.setAttribute('role', 'status');
  copyNote.textContent = '';
  row.append(startBtn, skipBtn, stopBtn, copyBtn);
  card.append(title, intro, prompt, row, stats, verdict, copyNote);
  container.append(card);
  setRunning(false);

  // 上一次的结论：页面刷新、隔一阵回来都还在，省得重测一遍才知道上次量出了什么。
  lastReport = recall();
  if (lastReport) {
    verdict.textContent = '上一次测量（存在本机）：' + lastReport.split('\n')[1];
    copyBtn.hidden = false;
  }

  // 只绑一次。以前这里同时写了 addEventListener 和 onclick，在真实浏览器里两个
  // 都会触发：点一下"跳过"实际跳两轮，测量轮数凭空翻倍。测试替身把两者当成同一个
  // 东西，所以一直没露出来。
  function button(text, onClick) {
    const node = doc.createElement('button');
    node.textContent = text;
    node.addEventListener('click', onClick);
    return node;
  }

  function setRunning(running) {
    startBtn.disabled = running;
    skipBtn.disabled = !running;
    stopBtn.disabled = !running;
  }

  function start() {
    session = createSession();
    setRunning(true);
    verdict.textContent = '';
    ask();
  }

  // 一轮的灯，要等设备自己确认点亮了才开始收答案。
  //
  // 命令从下发到设备执行有延迟（要等设备来取，还要落在租约里）。以前一改提示就
  // 开始收：人眼里还是上一轮那个亮着的键，他按下去，就被记成这一轮的回答——
  // 数据是错的，看上去还像"没按就切换了"。现在拿命令号对回执：
  // 设备报出这一条命令 executed 且处于 locate 模式，才算这一轮真的开始。
  function ask() {
    prompted = nextKey(session);
    baseline = null;                 // 下一份快照来了才知道此刻按住了哪些键
    lit = false;
    pendingCommandId = null;
    if (prompted === null) { stop(); return; }
    const round = session.samples.length + 1;
    const asked = prompted;
    const ready = () => {
      // 没有回执可对就退回旧行为：宁可早一点收答案，也不要卡住不动。
      lit = true;
      prompt.textContent = `第 ${round} 轮：请按现在亮着的那个键`;
    };
    // 命令立刻发出去，不等；回执晚一点回来，用它认这一轮的灯。
    const sent = locate([prompted]);
    if (!sent || typeof sent.then !== 'function') { ready(); return; }
    prompt.textContent = `第 ${round} 轮：正在点亮，先别按`;
    sent.then(result => {
      if (prompted !== asked || lit) return;     // 这一轮已经换掉或已确认
      pendingCommandId = result && result.id != null ? result.id : null;
      if (pendingCommandId === null) ready();
    }, () => {
      if (prompted === asked) ready();
    });
  }

  function answer(pressed) {
    if (!session || prompted === null) return;
    record(session, prompted, pressed);
    refresh();
    ask();
  }

  function refresh() {
    const answered = session.samples.filter(s => s.pressed !== null).length;
    const hits = session.samples.filter(s => s.pressed === s.lit).length;
    // 差几轮要说出来。上一轮用户测了十几轮就收工，有效样本却不够，结论只能是
    // "样本不够"——那等于白测。差多少是确定的数，没有理由让人自己猜。
    const missing = MIN_SAMPLES - answered;
    stats.textContent = `已测 ${session.samples.length} 轮 · 有效 ${answered} · 按对 ${hits}` +
      (answered ? ` · 正确率 ${Math.round((hits / answered) * 100)}%` : '') +
      (missing > 0 ? ` · 还差 ${missing} 轮有效才能出结论` : ' · 样本够了，可以结束');
  }

  function stop() {
    setRunning(false);
    prompt.textContent = '已结束';
    prompted = null;
    if (!session) return;
    const result = recommendation(session);
    const name = VERDICT_TEXT[result.verdict] || result.verdict;
    const shift = result.offsetKeys === null || result.offsetKeys === 0 ? ''
      : ` · 灯带相对琴键偏 ${result.offsetKeys > 0 ? '右' : '左'} ${Math.abs(result.offsetKeys)} 键`;
    // 三段读数摊开写：整体平移、越往一端越偏、某处断开，三种长得不一样，
    // 一行数字比一句结论更容易看出是哪一种。
    const shape = Array.isArray(result.bands) && result.bands.some(b => b.offset !== null)
      ? ' · 低音段 ' + bandText(result.bands[0]) + ' / 中段 ' + bandText(result.bands[1]) +
        ' / 高音段 ' + bandText(result.bands[2])
      : '';
    verdict.textContent = `${name}${shift}：${result.reason}${shape}` +
      (result.apply ? ' · 建议采纳' : ' · 暂不建议采纳');
    lastReport = reportText(result);
    remember(lastReport);
    copyBtn.hidden = false;
    copyNote.textContent = '';
  }

  // 结论目前只活在这一个页面里：服务端的质检记录 schema 是 extra='forbid'，
  // 加字段要动 quality_api.py——那是分叉清单里的文件。所以退一步：
  // 把结论连同原始样本整理成一段可复制的文本，并在本机留一份，
  // 页面刷新、换个时间回来都还在，也能直接贴给别人看。
  function reportText(result) {
    const lines = [
      '灯键对位校准 · ' + new Date().toLocaleString(),
      '结论：' + (VERDICT_TEXT[result.verdict] || result.verdict) + '：' + result.reason,
      `样本 ${result.total} 轮 · 有效 ${result.answered} · 正确率 ` +
        `${Math.round((result.accuracy || 0) * 100)}%`,
    ];
    if (result.breakAtKey) {
      lines.push(`接点：第 ${result.breakAtKey - 20} 键（MIDI ${result.breakAtKey}）` +
                 ` · 约第 ${result.breakAtLed} 颗灯 · 之前偏 ${result.beforeOffsetKeys} 键、` +
                 `之后偏 ${result.afterOffsetKeys} 键`);
    }
    if (Array.isArray(result.bands)) {
      lines.push('三段：低 ' + bandText(result.bands[0]) + ' / 中 ' + bandText(result.bands[1]) +
                 ' / 高 ' + bandText(result.bands[2]));
    }
    // 原始样本一并带上：结论可以重算，样本没了就真没了。
    lines.push('样本（点亮键 → 实按键，- 表示跳过）：');
    lines.push(session.samples.map(s => `${s.lit}→${s.pressed === null ? '-' : s.pressed}`).join(' '));
    return lines.join('\n');
  }

  function remember(text) {
    try {
      globalThis.localStorage?.setItem(STORE_KEY, text);
    } catch {
      // 隐私模式、禁用站点数据都会抛。存不下不影响这一次看结论。
    }
  }

  function recall() {
    try {
      return globalThis.localStorage?.getItem(STORE_KEY) || '';
    } catch {
      return '';
    }
  }

  // 复制不成功就说不成功，并把文字留在页面上让人自己选——不假装复制好了。
  async function copy() {
    if (!lastReport) return;
    try {
      await globalThis.navigator?.clipboard?.writeText(lastReport);
      copyNote.textContent = '结论与样本已复制，可以直接粘贴。';
    } catch {
      copyNote.textContent = '这个浏览器不让页面写剪贴板。下面这段自己选中复制：\n' + lastReport;
    }
  }

  function bandText(band) {
    if (!band || band.offset === null) return '没测到';
    const value = Math.round(band.offset);
    return value === 0 ? '对齐' : `偏 ${value > 0 ? '右' : '左'} ${Math.abs(value)} 键`;
  }

  // 每份质检快照调一次。第一份记基线，之后取"这一轮里新按下过"的第一个键作为回答。
  //
  // 快照是 500 毫秒采样一次的状态，不是事件流：只看 held 的话，快速点一下再松手
  // 若落在两次采样之间就会被漏掉。设备对每个键上报累计按下次数，用计数增量才可靠；
  // 计数缺失时退回 held 边沿，至少不比原来差。
  function reading(keys) {
    const presses = [];
    const held = [];
    for (let index = 0; index < 88; index++) {
      const key = keys[index];
      presses.push(Number.isInteger(key?.presses) ? key.presses : null);
      held.push(Boolean(key?.held));
    }
    return {presses, held};
  }

  function onSnapshot(snapshot) {
    if (!session || prompted === null) return;
    // 设备确认这一轮的灯亮了没有。没确认之前按下去的都不算这一轮的回答——
    // 那多半是人还在看上一轮亮着的键。
    if (!lit) {
      if (pendingCommandId === null) return;
      if (snapshot?.mode !== 'locate' || snapshot?.ack_id !== pendingCommandId ||
          snapshot?.ack_status !== 'executed') {
        return;
      }
      lit = true;
      baseline = null;               // 从确认的这一刻重新取基线
      prompt.textContent = `第 ${session.samples.length + 1} 轮：请按现在亮着的那个键`;
    }
    const keys = snapshot?.keys;
    if (!Array.isArray(keys) || keys.length !== 88) return;
    const now = reading(keys);
    if (baseline === null) { baseline = now; return; }
    for (let index = 0; index < 88; index++) {
      const before = baseline.presses[index];
      const after = now.presses[index];
      const pressed = (before !== null && after !== null)
        ? after > before                       // 计数增加：这一轮按下过，松没松开都算
        : now.held[index] && !baseline.held[index];   // 没有计数时退回边沿检测
      if (pressed) { answer(index + 21); return; }
    }
  }

  // 没有确认中的会话就不能点灯，校准也就没法做；跟其它灯控件同样门控。
  function setEnabled(enabled) {
    if (!enabled) {
      startBtn.disabled = true;
      if (session) { skipBtn.disabled = true; stopBtn.disabled = true; }
      return;
    }
    setRunning(Boolean(session) && prompted !== null);
  }

  return {onSnapshot, setEnabled, card, dispose() { session = null; prompted = null; }};
}
