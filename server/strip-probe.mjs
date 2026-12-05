// 灯位自检：六个键观察方向趋势，不用少量测点直接判定安装或算法根因。
//
// 由来见 server/tests/led-geometry.test.mjs：装机固件按"每键两灯"平分灯带，
// 等于假设 88 个键一样宽，可黑键横向不占位置，于是**越往高音端偏得越多**。
// 这和"灯带整体贴偏"看起来都是"灯没对准"，但成因不同、改法也不同：
//
//   算法自带 → 低音端几乎不偏，高音端偏约 0.7 个白键 → 要改的是映射
//   整体贴偏 → 每个键偏一样多               → 一个起点参数就补平了
//   焊点接过 → 某处突然跳一下、别处正常      → 去第 05 步测接点
//
// 所以挑两组键：一组两种模型算出来几乎一样（对照），一组分歧最大（判别）。
// 这两组用于对比高低音趋势；新版映射对齐属于预期，根因需另结合实体证据。

// name 只为读起来方便；判定只用 role。
export const PROBE_KEYS = [
  {note: 33, name: 'A1', role: 'control', expected: '看着正'},
  {note: 38, name: 'D2', role: 'control', expected: '看着正'},
  {note: 55, name: 'G3', role: 'control', expected: '看着正'},
  {note: 95, name: 'B6', role: 'probe', expected: '偏右约 0.67 个白键'},
  {note: 100, name: 'E7', role: 'probe', expected: '偏右约 0.63 个白键'},
  {note: 107, name: 'B7', role: 'probe', expected: '偏右约 0.76 个白键'},
];

export const SIDES = {left: '偏左', centre: '正好', right: '偏右'};

function tally(answers, role, side) {
  return answers.filter(a => a.role === role && a.side === side).length;
}

// 六个都答了才给结论。"看不清"记成 null，和没答一样——宁可说测不出来，
// 也不从四个点里硬推一个结论。
export function verdict(answers) {
  const answered = answers.filter(a => a.side);
  if (answered.length < PROBE_KEYS.length) {
    return {
      kind: 'incomplete',
      title: '还没测完',
      detail: `已答 ${answered.length} / ${PROBE_KEYS.length}，六个都答了才给结论。` +
              '看不清的可以跳过，但跳过的不算数。',
    };
  }
  const controlsCentre = tally(answers, 'control', 'centre');
  const probesRight = tally(answers, 'probe', 'right');
  const probesCentre = tally(answers, 'probe', 'centre');
  const sameSide = ['left', 'right'].find(side =>
    answers.filter(a => a.side === side).length >= 5);

  if (controlsCentre >= 2 && probesRight >= 2) {
    return {
      kind: 'drift',
      title: '高音端存在偏右趋势',
      detail: '低音端基本对得上、高音端偏右，可能与旧固件的键→灯映射有关。' +
              '新版已按白键几何映射；若仍偏，继续检查灯带跨度、锚点与安装位置。' +
              '六个方向观察不能单独确定原因，也不能证明灯带安装正确。',
    };
  }
  if (sameSide) {
    return {
      kind: 'offset',
      title: '灯位存在同向偏移趋势',
      detail: `至少五个测点${SIDES[sameSide]}，可先检查灯带整体位置与校准锚点。` +
              '本测试只记录方向，没有测偏移量，不能判断是否只需调整起点。',
    };
  }
  if (controlsCentre >= 2 && probesCentre >= 2) {
    return {
      kind: 'aligned',
      title: '抽查位置基本对齐',
      detail: '低音与高音测点大部分落在目标中央，新版几何映射或已应用校准均可能得到这个结果。' +
              '这不是全部88键通过；继续检查黑键、相邻和弦与尚未对齐的测点。',
    };
  }
  return {
    kind: 'unclear',
    title: '看不出规律',
    detail: '既不是"低音正、高音偏"，也不是"六个偏得一样多"。' +
            '可能是灯带中途接过一段（焊点两边间距不同），去第 05 步测接点；' +
            '也可能这几次判断本身拿不准，重测一遍更稳。',
  };
}

export function createStripProbe({container, locate, document: doc = document}) {
  let index = -1;                 // 当前测到第几个键；-1 表示没开始
  let pendingCommandId = null;    // 这一轮点灯命令的编号，用来认回执
  let lit = false;                // 设备确认这一轮的灯真的亮了没有
  const answers = PROBE_KEYS.map(key => ({...key, side: null}));

  const card = doc.createElement('div');
  card.className = 'qc-probe';
  const title = doc.createElement('h3');
  title.textContent = '灯位自检（六个键，约一分钟）';
  const intro = doc.createElement('p');
  intro.textContent = '依次点亮六个键，每次只回答"灯落在这个键的哪一边"。' +
    '新版单个目标不借邻键；旧固件可能看着像亮三个键，请看亮区中心，并先核对固件版本。' +
    '六个答完会汇总偏移趋势；原因还需结合固件版本、校准和实体安装确认。';
  const prompt = doc.createElement('p');
  prompt.className = 'qc-probe-prompt';
  prompt.textContent = '尚未开始';
  const tallyLine = doc.createElement('p');
  tallyLine.setAttribute('role', 'status');
  tallyLine.textContent = '';
  const result = doc.createElement('p');
  result.className = 'qc-probe-verdict';
  result.textContent = '';

  const row = doc.createElement('div');
  row.className = 'qc-modes';
  const startBtn = button('开始灯位自检', () => start());
  const leftBtn = button('偏左', () => answer('left'));
  const centreBtn = button('正好', () => answer('centre'));
  const rightBtn = button('偏右', () => answer('right'));
  const skipBtn = button('看不清 · 跳过', () => answer(null));
  row.append(startBtn, leftBtn, centreBtn, rightBtn, skipBtn);
  card.append(title, intro, prompt, row, tallyLine, result);
  container.append(card);
  setRunning(false);

  function button(text, onClick) {
    const node = doc.createElement('button');
    node.textContent = text;
    node.addEventListener('click', onClick);
    return node;
  }

  function setRunning(running) {
    startBtn.disabled = running;
    for (const node of [leftBtn, centreBtn, rightBtn, skipBtn]) node.disabled = !running;
  }

  function start() {
    index = -1;
    for (const item of answers) item.side = null;
    result.textContent = '';
    setRunning(true);
    next();
  }

  function next() {
    index++;
    lit = false;
    pendingCommandId = null;
    if (index >= PROBE_KEYS.length) { finish(); return; }
    const key = PROBE_KEYS[index];
    const asked = index;
    // 和校准测量同一条规矩：设备确认这一轮的灯亮了，才开始收答案。
    // 不等的话，人眼里还是上一轮那个键，答的是上一轮。
    const sent = locate([key.note]);
    if (!sent || typeof sent.then !== 'function') { ready(); return; }
    prompt.textContent = `第 ${index + 1} / ${PROBE_KEYS.length} 个：${key.name}，正在点亮，先别答`;
    sent.then(command => {
      if (index !== asked || lit) return;
      pendingCommandId = command && command.id != null ? command.id : null;
      if (pendingCommandId === null) ready();
    }, () => { if (index === asked) ready(); });
  }

  function ready() {
    lit = true;
    const key = PROBE_KEYS[index];
    prompt.textContent = `第 ${index + 1} / ${PROBE_KEYS.length} 个：${key.name}` +
      `（MIDI ${key.note}）——灯落在这个键的哪一边？`;
  }

  function answer(side) {
    if (index < 0 || index >= PROBE_KEYS.length) return;
    answers[index].side = side;
    const done = answers.filter(a => a.side).length;
    tallyLine.textContent = `已答 ${done} / ${PROBE_KEYS.length}`;
    next();
  }

  function finish() {
    setRunning(false);
    prompt.textContent = '已结束';
    const outcome = verdict(answers);
    const detail = answers.map(a => `${a.name} ${a.side ? SIDES[a.side] : '跳过'}`).join(' · ');
    result.textContent = `${outcome.title}：${outcome.detail}　实测：${detail}`;
  }

  // 每份质检快照调一次：只用来确认这一轮的灯真的亮了。
  function onSnapshot(snapshot) {
    if (index < 0 || lit || pendingCommandId === null) return;
    if (snapshot?.mode !== 'locate' || snapshot?.ack_id !== pendingCommandId ||
        snapshot?.ack_status !== 'executed') {
      return;
    }
    ready();
  }

  function setEnabled(enabled) {
    if (!enabled) {
      startBtn.disabled = true;
      if (index >= 0) for (const node of [leftBtn, centreBtn, rightBtn, skipBtn]) node.disabled = true;
      return;
    }
    setRunning(index >= 0 && index < PROBE_KEYS.length);
  }

  return {card, onSnapshot, setEnabled};
}
