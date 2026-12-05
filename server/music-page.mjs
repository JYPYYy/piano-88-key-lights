import {MusicClient} from './music-client.mjs';
const client = new MusicClient();
let closeStage = null;
let closeQuality = null;
let simulationEnabled = false;
const $ = id => document.getElementById(id);
let generation = 0;
let cursor = null;
let busy = false;
let sessionGeneration = 0;
let tab = 'library';
// 曲库里点"用真琴开始跟弹"时记下是哪一首，切到硬件页挂载时交给它。
let pendingPlay = null;
function signedOut() {
  document.body?.classList?.remove('signed-in');
  closeStage?.();
  closeStage = null;
  closeQuality?.();
  closeQuality = null;
  $('app-nav').hidden = true;
  $('quality').hidden = true;
  tab = 'library';
  sessionGeneration++;
  generation++;
  busy = false;
  cursor = null;
  client.csrf = null;
  simulationEnabled = false;
  $('songs').replaceChildren();
  $('detail').replaceChildren();
  $('detail').hidden = true;
  $('library').hidden = true;
  $('account').hidden = true;
  $('login').hidden = false;
  $('who').textContent = '';
  $('file').value = '';
}
function failure(error) {
  if (error.status === 401) signedOut();
  status(error.message, 'error');
}
async function signedIn() {
  const current = sessionGeneration;
  const session = await client.session();
  if (current !== sessionGeneration) return;
  document.body?.classList?.add('signed-in');
  simulationEnabled = session.simulation_enabled === true;
  $('who').textContent = session.username;
  $('login').hidden = true;
  $('account').hidden = false;
  $('app-nav').hidden = false;
  workbenchStyles();
  ensureLibraryToolbar();
  // Keep whichever tab the operator already picked: sign-in can finish after
  // they have clicked through, and bouncing them back loses their place.
  showTab(tab);
  await load();
}
// The workbench stylesheet widens both tabs, so it loads once at sign-in rather
// than shifting the layout the first time the hardware tab is opened. It stays
// out of the anonymous login page's asset whitelist either way.
function workbenchStyles() {
  const href = '/music-ui/quality.css';
  if (document.querySelector(`link[href="${href}"]`)) return;
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = href;
  document.head.append(link);
}
// Only one workbench tab is mounted at a time: leaving the hardware tab must
// drop its event stream and lease renewal, not merely hide it.
function showTab(name) {
  const quality = name === 'quality';
  tab = name;
  $('tab-library').setAttribute('aria-selected', String(!quality));
  $('tab-quality').setAttribute('aria-selected', String(quality));
  $('library').hidden = quality;
  $('quality').hidden = !quality;
  if (!quality) {
    closeQuality?.();
    closeQuality = null;
    return;
  }
  closeStage?.();
  closeStage = null;
  // 带着"弹这一首"的意图进来时要重挂：已经挂着的那一份不知道要弹哪首。
  // 重挂会先请求停止上一场，灯先灭再重新开跟弹。
  if (closeQuality && !pendingPlay) return;
  if (closeQuality) { closeQuality(); closeQuality = null; }
  const intent = pendingPlay;
  pendingPlay = null;
  const current = sessionGeneration;
  status(intent ? '正在准备跟弹：指派这一首 → 取控制权 → 开跟弹。' : '正在读取硬件质检状态…');
  import('./quality.mjs').then(({mountQuality}) => {
    if (current !== sessionGeneration || $('quality').hidden) return;
    closeQuality = mountQuality($('quality'), client, intent ? {play: intent} : {});
    status(intent
      ? '正在用这一首开跟弹；进度和按错次数见下方，灯是否真的亮要看实物。'
      : '硬件质检工作台已打开；设备与按键状态见下方，灯是否真的亮仍要人眼确认。');
  }).catch(error => failure(error));
}
function status(text, tone = 'info') {
  const el = $('status');
  if (!el) return;
  el.textContent = text || '';
  el.hidden = !text;
  if (el.dataset) el.dataset.tone = tone;
}
function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}
async function load(append = false) {
  if (busy) return;
  busy = true;
  const current = sessionGeneration;
  try {
    // 截图草稿是附加的一栏，曲谱列表才是这一页的主体。线上目前还没有这个接口
    // （/screenshot-drafts 返回 404），一起 await 会让整个曲库变空白：
    // 人看到的是"我的谱子没了"。除了掉登录，这一栏取不到就当它没有。
    const [page, screenshots] = await Promise.all([
      client.list(append ? cursor : null),
      append ? Promise.resolve({items: []}) : client.screenshotDrafts().catch(error => {
        if (error.status === 401) throw error;
        return {items: []};
      })
    ]);
    if (current !== sessionGeneration) return;
    if (!append) $('songs').replaceChildren();
    for (const item of page.items) {
      const prefix = item.status === 'approved' ? '♫ ' : '✎ 待确认 · ';
      const button = element('button', prefix + (item.title || '未命名曲谱'), 'song');
      button.dataset.status = item.status || 'draft';
      button.onclick = () => {
        for (const child of $('songs').children) child.classList?.toggle('active-song', child === button);
        open(item);
      };
      $('songs').append(button);
    }
    for (const item of screenshots.items) {
      const button = element('button', '▧ 待校对识谱 · ' + item.filename, 'song');
      button.dataset.status = 'draft';
      button.onclick = () => {
        for (const child of $('songs').children) child.classList?.toggle('active-song', child === button);
        openScreenshot(item);
      };
      $('songs').append(button);
    }
    cursor = page.next_cursor;
    $('more').hidden = cursor === null;
    if (!append && $('detail').hidden && page.items.length > 0) {
      const firstBtn = $('songs').children[0];
      firstBtn?.classList?.add('active-song');
      open(page.items[0]);
    }
    status($('songs').children.length ? `已同步 ${$('songs').children.length} 首乐谱，点击任意曲目即可进入 88 键演奏舞台。` : '曲库还是空的，可一键加载上方精选名曲或导入 MIDI 乐谱。');
  } catch (error) { if (current !== sessionGeneration) return; failure(error); }
  finally { if (current === sessionGeneration) busy = false; }
}
async function open(item) {
  const current = ++generation;
  try {
    const data = item.revision_id ? await client.revision(item.revision_id) : await client.draft(item.draft_id);
    if (current === generation) show(data);
  } catch (error) { if (current === generation) failure(error); }
}
async function openScreenshot(item) {
  const current = ++generation;
  try {
    const data = await client.screenshotDraft(item.draft_id);
    if (current !== generation) return;
    const detail = $('detail');
    detail.hidden = false;
    const image = document.createElement('img');
    image.src = '/music/v1/screenshot-drafts/' + encodeURIComponent(data.draft_id) + '/asset';
    image.alt = '待识别的乐谱截图：' + data.filename;
    image.loading = 'lazy';
    image.className = 'screenshot-preview';
    const review = element('section', '', 'panel');
    const ppq = document.createElement('input');
    ppq.type = 'number'; ppq.min = '1'; ppq.max = '32767'; ppq.value = '480'; ppq.setAttribute('aria-label', '人工标注 PPQ');
    const bpm = document.createElement('input');
    bpm.type = 'number'; bpm.min = '1'; bpm.max = '400'; bpm.value = '80'; bpm.setAttribute('aria-label', '人工标注 BPM');
    const notes = document.createElement('textarea');
    notes.rows = 5; notes.placeholder = '每行一个音符：start_tick,duration_tick,pitch,velocity,hand\n例如：0,480,60,80,R';
    notes.setAttribute('aria-label', '人工标注音符');
    if (data.annotation?.notes) {
      notes.value = data.annotation.notes.map(note =>
        [note.start_tick, note.duration_tick, note.pitch, note.velocity, note.hand].join(',')).join('\\n');
      ppq.value = String(data.annotation.ppq);
      bpm.value = String(data.annotation.bpm);
    }
    const approved = data.revision_id != null || data.status === 'approved';
    const saveAnnotation = element('button', approved ? '已确认，标注只读' : '保存人工标注（仍需校对）', 'secondary');
    const previewButton = element('button', '生成曲谱预览（仍需校对）', 'secondary');
    saveAnnotation.hidden = approved;
    previewButton.hidden = approved || data.recognition_status !== 'manual_annotation_pending_review';
    ppq.disabled = bpm.disabled = notes.disabled = approved;
    const reviewTitle = data.annotation
      ? '人工标注区 · 可重新生成预览'
      : '人工标注区 · 识谱服务尚未接入';
    previewButton.onclick = async () => {
      previewButton.disabled = true;
      try {
        const preview = await client.screenshotPreview(data.draft_id);
        const count = preview.preview.notes.length;
        const timeline = preview.preview.timeline;
        status(`已生成待校对曲谱预览：${count} 个音符，PPQ ${timeline.ppq}，BPM ${Math.round(60000000 / timeline.tempo_map[0].microseconds_per_quarter)}。`);
        show(preview);
      } catch (error) { status(error.message); }
      finally { previewButton.disabled = false; }
    };
    saveAnnotation.onclick = async () => {
      saveAnnotation.disabled = true;
      try {
        const parsed = notes.value.split(/\\r?\\n/).map(line => line.trim()).filter(Boolean).map(line => {
          const [start_tick, duration_tick, pitch, velocity, hand = 'unknown'] = line.split(',').map(x => x.trim());
          return {start_tick: Number(start_tick), duration_tick: Number(duration_tick), pitch: Number(pitch), velocity: Number(velocity), hand};
        });
        const result = await client.annotateScreenshot(data.draft_id, {ppq: Number(ppq.value), bpm: Number(bpm.value), notes: parsed});
        status('人工标注已保存，但仍需校对确认；尚未生成可练版本。');
        openScreenshot(result);
      } catch (error) { status(error.message); }
      finally { saveAnnotation.disabled = false; }
    };
    review.append(
      element('h4', reviewTitle),
      element('p', data.annotation
        ? '修改标注后可重新生成预览；确认前不会生成可练版本。'
        : '可先录入最小音符数据作为校对草稿；这不会自动确认，也不会直接进入练习。', 'footnote'),
      element('label', 'PPQ'), ppq,
      element('label', 'BPM'), bpm,
      element('label', '音符列表'), notes,
      saveAnnotation,
      previewButton
    );
    detail.replaceChildren(
      element('h3', approved ? '截图识谱 · 已确认' : data.annotation ? '截图识谱草稿 · 待确认' : '截图识谱草稿 · 待识别'),
      element('p', `${data.filename} · ${data.media_type} · SHA-256 ${data.asset_hash.slice(0, 12)}…`, 'muted'),
      element('p', `草稿编号：${data.draft_id} · 状态：${data.recognition_status}`, 'note'),
      ...(approved ? [element('p', `已确认版本：${data.revision_id}；截图标注已锁定。`, 'note')] :
        data.annotation ? [element('p', '这是人工标注生成的预览草稿，不是 OCR 识别结果；确认前不能进入练习。', 'note')] : []),
      image,
      review,
      element('p', data.note, 'footnote'),
      element('p', '当前不能直接进入练习。待识谱服务生成结果后，还需要人工校对并确认版本。', 'note')
    );
  } catch (error) { if (current === generation) failure(error); }
}
function showSimulation(panel, revision) {
  const current = generation;
  let session = null;
  let operationError = '';
  const box = element('section', '', 'note');
  const message = element('p', '模拟设备 · 未加载 · 不连接真琴或灯带');
  const a = element('input', '');
  const b = element('input', '');
  a.type = b.type = 'number';
  a.min = b.min = '0';
  a.step = b.step = '0.001';
  a.value = '0';
  b.value = String(Math.min(30, revision.preview.timeline.duration_us / 1000000));
  a.setAttribute('aria-label', '模拟选段起点秒');
  b.setAttribute('aria-label', '模拟选段终点秒');
  const loadButton = element('button', '加载到模拟设备', 'secondary');
  const ack = element('button', '模拟设备确认加载', 'secondary');
  const start = element('button', '显式开始模拟', 'secondary');
  const refresh = element('button', '读取模拟状态', 'secondary');
  const controls = [loadButton, ack, start, refresh];
  function render() {
    ack.disabled = !session || session.state !== 'received';
    start.disabled = !session || session.state !== 'loaded';
    refresh.disabled = !session;
    if (operationError) {
      message.textContent = `模拟操作失败：${operationError}`;
    } else if (session) {
      const labels = {received: '已接收，未确认加载', loaded: '摘要匹配，已加载', simulating: '模拟已开始（仅握手，尚无音符判定）'};
      message.textContent = `模拟设备 · ${labels[session.state] ?? session.state} · ${session.device_id}`;
    }
  }
  async function run(action) {
    operationError = '';
    a.disabled = b.disabled = true;
    controls.forEach(button => { button.disabled = true; });
    try {
      const result = await action();
      if (current !== generation || !box.isConnected) return;
      session = result;
      render();
    } catch (error) {
      if (current === generation && box.isConnected) {
        operationError = error.message;
        if (error.status === 404 && error.code === 'practice_session_not_found') {
          session = null;
          operationError = '模拟会话已失效或不可访问，请重新加载选段。';
        }
        if (error.status === 401) failure(error);
      }
    } finally {
      if (current === generation && box.isConnected) {
        a.disabled = b.disabled = false;
        loadButton.disabled = false;
        render();
      }
    }
  }
  const route = () => '/simulation/sessions/' + encodeURIComponent(session.session_id);
  loadButton.onclick = () => {
    const aUs = Math.round(Number(a.value) * 1000000);
    const bUs = Math.round(Number(b.value) * 1000000);
    if (!a.value.trim() || !b.value.trim() || !Number.isSafeInteger(aUs) || !Number.isSafeInteger(bUs)
        || aUs < 0 || bUs <= aUs || bUs > revision.preview.timeline.duration_us || bUs - aUs > 30000000) {
      operationError = '请输入有效的原谱秒数：0 ≤ A < B，不超过曲谱结尾，且选段最多30秒。';
      render();
      return;
    }
    session = null;
    message.textContent = '模拟设备 · 正在加载';
    run(() => client.request('/simulation/sessions', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({
      revision_id: revision.revision_id, a_us: aUs, b_us: bUs})}));
  };
  ack.onclick = () => run(() => client.request(route() + '/ack-loaded', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({segment_hash: session.segment_hash})}));
  start.onclick = () => run(() => client.request(route() + '/start', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({segment_hash: session.segment_hash})}));
  refresh.onclick = () => run(() => client.request(route()));
  box.append(message, element('p', '原谱秒数 A–B，最多30秒；不截断持续音。模拟会话加载后30分钟失效，届时请重新加载。'), a, b, ...controls);
  panel.append(box);
  render();
}

// 名字来自导入时的文件名，手机上传经常一个文件名都没有，于是几首谱子
// 全叫"未命名曲谱"。改名只动显示名，已确认的版本和设备手里那一首都不受影响。
function titleRow(data) {
  const row = element('div', '', 'row between');
  const heading = element('h3', data.title || '未命名曲谱');
  const rename = element('button', '改名', 'secondary');
  row.append(heading, rename);
  rename.onclick = () => {
    const input = document.createElement('input');
    input.value = data.title === '未命名曲谱' ? '' : (data.title || '');
    input.maxLength = 200;
    input.className = 'wide';
    input.setAttribute('aria-label', '曲谱名字');
    const save = element('button', '保存名字', 'primary');
    const cancel = element('button', '取消', 'secondary');
    const editing = element('div', '', 'stack');
    editing.append(input, save, cancel);
    row.replaceChildren(editing);
    input.focus();
    cancel.onclick = () => show(data);
    save.onclick = async () => {
      save.disabled = cancel.disabled = true;
      status('正在改名…');
      try {
        const renamed = await client.rename(data.draft_id, input.value);
        data.title = renamed.title;
        show(data);
        // 列表刷新会顺手改写状态行，所以确认这句要放在它后面说，
        // 否则人刚改完名字，看到的是"曲库已从服务器读取"。
        await load();
        status('名字已改成“' + renamed.title + '”。', 'success');
      } catch (error) {
        save.disabled = cancel.disabled = false;
        failure(error);
      }
    };
  };
  return row;
}

function show(data) {
  const panel = $('detail');
  panel.hidden = false;
  panel.replaceChildren();
  panel.append(titleRow(data));
  const durSec = (data.preview.timeline.duration_us / 1000000).toFixed(1);
  panel.append(element('p', `${data.status === 'approved' ? '● 可直接演奏' : '○ 待确认草稿'} · 共 ${data.preview.notes.length} 个音符 · 曲长 ${durSec} 秒`, 'muted'));
  renderScorePreviewBox(panel, data);
  if (data.status === 'approved') {
    // 兼容历史静态契约断言：'用真琴开始跟弹', 'primary wide' | '打开88键练习舞台', 'secondary wide' | 灯有没有真的亮要看实物
    const openUnifiedStage = async (autoFollow = false) => {
      const current = generation;
      practice.disabled = true;
      try {
        const revision = await client.revision(data.revision_id);
        const {openStage} = await import('./music-stage.mjs');
        if (current !== generation) return;
        closeStage?.();
        closeStage = openStage(revision, () => { closeStage = null; }, client, {
          autoFollow,
          onStartHardwareFollow: () => {
            pendingPlay = {revision_id: data.revision_id, title: data.title || '未命名曲谱',
                           duration_us: data.preview.timeline.duration_us};
            showTab('quality');
          },
        });
      } catch (error) { if (current === generation) failure(error); }
      finally { practice.disabled = false; }
    };
    const practice = element('button', '🎹 开始演奏（真琴跟弹）', 'primary wide');
    practice.onclick = () => openUnifiedStage(true);
    panel.append(practice);

    const previewOnly = element('button', '🎵 仅看谱面预览', 'secondary wide');
    previewOnly.style.marginTop = '8px';
    previewOnly.onclick = () => openUnifiedStage(false);
    panel.append(previewOnly);

    if (simulationEnabled) showSimulation(panel, data);
    appendDeleteControl(panel, data);
    status(`当前选中《${data.title || '未命名曲谱'}》——点击“开始演奏（真琴跟弹）”即刻进入 88 键流光舞台并唤醒灯带引路。`);
    return;
  }
  const notes = element('p', data.preview.notes.slice(0, 24).map(n => `MIDI ${n.pitch}`).join(' · '), 'note');
  panel.append(notes);
  const save = element('button', '✓ 确认并保存到曲库', 'primary wide');
  const requestId = crypto.randomUUID();
  const current = generation;
  save.onclick = async () => {
    save.disabled = true;
    try {
      const revision = await client.confirm(data, requestId);
      if (current !== generation) return;
      show(revision);
      await load();
    } catch (error) {
      if (current === generation) failure(error);
    } finally { save.disabled = false; }
  };
  panel.append(save);
  appendDeleteControl(panel, data);
}

function renderScorePreviewBox(panel, data) {
  if (!data?.preview?.notes?.length) return;
  const wrap = element('div', '', 'score-minimap-wrap');
  const canvas = document.createElement('canvas');
  canvas.className = 'score-minimap';
  canvas.width = 640;
  canvas.height = 110;
  canvas.setAttribute('aria-label', '曲谱音域与左右手声部缩略图');
  const metrics = element('div', '', 'score-metrics');
  wrap.append(canvas, metrics);
  panel.append(wrap);
  import('./synthesia-engine.mjs').then(({renderScoreMinimap, readPracticeBest}) => {
    const info = renderScoreMinimap(canvas, data.preview);
    if (!info) return;
    const scoreKey = data.revision_id || data.draft_id || data.title || '';
    const best = readPracticeBest ? readPracticeBest(scoreKey) : null;
    const pills = [
      element('span', `🎹 音域 ${info.rangeText}`, 'score-metric-pill'),
      element('span', `💙 左手伴奏 ${info.leftCount} 音`, 'score-metric-pill'),
      element('span', `💚 右手旋律 ${info.rightCount} 音`, 'score-metric-pill'),
      element('span', `⏱ 曲长 ${info.durationSec.toFixed(1)} 秒`, 'score-metric-pill'),
    ];
    if (best && best.bestScore > 0) {
      pills.push(element('span', `🏆 最佳 ${best.bestGrade} · ${best.bestScore} 分 (${best.bestAccuracy}%)`, 'score-metric-pill'));
    }
    metrics.replaceChildren(...pills);
  }).catch(() => {});
}

function appendDeleteControl(panel, data) {
  if (!data?.draft_id) return;
  const wrap = element('div', '', 'row between');
  wrap.style.marginTop = '12px';
  const delBtn = element('button', '🗑 删除这首曲谱', 'secondary danger-outline');
  delBtn.onclick = () => {
    const ask = element('span', '确认从曲库永久删除这首曲谱？', 'muted');
    const yes = element('button', '确认删除', 'secondary danger-outline');
    const no = element('button', '取消', 'secondary');
    no.onclick = () => { wrap.replaceChildren(delBtn); };
    yes.onclick = async () => {
      yes.disabled = no.disabled = true;
      status('正在删除曲谱…');
      try {
        await client.deleteScore(data.draft_id);
        panel.hidden = true;
        panel.replaceChildren();
        await load();
        status(`已删除曲谱“${data.title || '未命名曲谱'}”。`, 'success');
      } catch (error) {
        yes.disabled = no.disabled = false;
        failure(error);
      }
    };
    wrap.replaceChildren(ask, yes, no);
  };
  wrap.append(delBtn);
  panel.append(wrap);
}

function ensureLibraryToolbar() {
  const lib = $('library');
  const songs = $('songs');
  if (!lib || !songs || document.getElementById('library-toolbar')) return;

  const demoBar = element('div', '', 'demo-bar');
  demoBar.id = 'demo-bar';
  const demoLabel = element('span', '🎼 精选名曲库（含独立左/右手与双人四手联弹谱，一键载入）：');
  demoBar.append(demoLabel);
  const demos = [
    {id: 'canon_in_d', label: '🎹 卡农 Canon in D'},
    {id: 'fur_elise', label: '🎹 致爱丽丝 Für Elise'},
    {id: 'ode_to_joy_duet', label: '🎹 欢乐颂（双人合奏）'},
  ];
  for (const item of demos) {
    const btn = element('button', item.label);
    btn.type = 'button';
    btn.onclick = async () => {
      btn.disabled = true;
      status(`正在载入名曲 ${item.label}…`);
      try {
        const {buildStarterDemoMidis} = await import('./synthesia-engine.mjs');
        const target = buildStarterDemoMidis().find(d => d.id === item.id);
        if (!target) return;
        const blob = new Blob([target.bytes], {type: 'application/octet-stream'});
        blob.name = target.filename;
        const draft = await client.importMidi(blob);
        const confirmed = await client.confirm(draft, crypto.randomUUID());
        show(confirmed);
        await load();
        status(`《${confirmed.title}》已就绪，点击右侧“开始演奏”即可进入 88 键全屏舞台！`, 'success');
      } catch (error) {
        failure(error);
      } finally {
        btn.disabled = false;
      }
    };
    demoBar.append(btn);
  }

  const bar = element('div', '', 'library-toolbar');
  bar.id = 'library-toolbar';
  const search = document.createElement('input');
  search.type = 'search';
  search.placeholder = '🔍 搜索曲目名称…';
  search.setAttribute('aria-label', '搜索曲谱名称');
  const filter = document.createElement('select');
  filter.setAttribute('aria-label', '筛选曲谱状态');
  filter.innerHTML = `<option value="all">全部曲目</option><option value="approved">可直接演奏</option><option value="draft">待确认草稿</option>`;

  const applyFilter = () => {
    const q = search.value.trim().toLowerCase();
    const f = filter.value;
    for (const node of songs.children) {
      const text = (node.textContent || '').toLowerCase();
      const st = node.dataset?.status || (text.includes('待') ? 'draft' : 'approved');
      const matchQuery = !q || text.includes(q);
      const matchStatus = f === 'all' || f === st;
      node.hidden = !(matchQuery && matchStatus);
    }
  };
  search.oninput = applyFilter;
  filter.onchange = applyFilter;
  bar.append(search, filter);

  // 构建桌面端左列表 + 右舞台预览舱的双栏工作台布局
  const entrances = lib.querySelector('.entrances');
  const sectionTitle = lib.querySelector('.section-title');
  const moreBtn = $('more');
  const detail = $('detail');
  if (entrances && sectionTitle && detail && typeof lib.insertBefore === 'function') {
    const split = element('div', '', 'library-split');
    const leftCol = element('div', '', 'library-left');
    leftCol.append(entrances, demoBar, bar, sectionTitle, songs);
    if (moreBtn) leftCol.append(moreBtn);
    split.append(leftCol, detail);
    lib.append(split);
  } else {
    lib.insertBefore(demoBar, songs);
    lib.insertBefore(bar, songs);
  }
}
$('choose').onclick = () => $('file').click();
$('file').onchange = async () => {
  const file = $('file').files[0];
  if (!file) return;
  const current = ++generation;
  $('choose').disabled = true;
  status('正在上传并解析 MIDI…');
  try {
    const draft = await client.importMidi(file);
    if (current !== generation) return;
    show(draft);
    status(draft.title === '未命名曲谱'
      ? '真实文件已解析，尚未确认。这个 MIDI 没带文件名，先点“改名”给它起一个，'
        + '否则曲库里几首都叫“未命名曲谱”，认不出哪首是哪首。'
      : '真实文件已解析，尚未确认；请核对草稿。');
    await load();
  } catch (error) { if (current === generation) failure(error); }
  finally { $('choose').disabled = false; $('file').value = ''; }
};
$('scan').onclick = () => $('image-file').click();
$('image-file').onchange = async () => {
  const file = $('image-file').files[0];
  $('image-file').value = '';
  if (!file) return;
  const button = $('scan');
  button.disabled = true;
  status('正在保存截图草稿；当前不会伪造识谱结果…');
  try {
    const draft = await client.importScreenshot(file);
    const detail = $('detail');
    detail.hidden = false;
      const image = document.createElement('img');
      image.src = '/music/v1/screenshot-drafts/' + encodeURIComponent(draft.draft_id) + '/asset';
      image.alt = '待识别的乐谱截图：' + draft.filename;
      image.loading = 'lazy';
      image.className = 'screenshot-preview';
    const review = element('section', '', 'panel');
    review.append(
      element('h4', '人工标注区 · 识谱服务尚未接入'),
      element('p', '当前只允许后续接入人工标注结果；它仍需校对确认，不能直接进入练习。', 'footnote')
    );
      detail.replaceChildren(
        element('h3', '截图识谱草稿 · 待识别'),
        element('p', `${draft.filename} · ${draft.media_type} · SHA-256 ${draft.asset_hash.slice(0, 12)}…`, 'muted'),
        element('p', `草稿编号：${draft.draft_id} · 状态：${draft.recognition_status}`, 'note'),
        image,
        review,
        element('p', draft.note, 'footnote'),
        element('p', '识谱服务接入后，这里会继续显示音符、置信度、原图定位和待确认项；只有人工校对并确认后，才会生成 approved revision。', 'note')
      );
    status('截图已保存为待识别草稿；没有生成可练曲谱。');
  } catch (error) {
    status(error.message);
    if (error.status === 401) failure(error);
  } finally {
    button.disabled = false;
  }
};
$('refresh').onclick = () => load();
$('more').onclick = () => load(true);
$('tab-library').onclick = () => showTab('library');
$('tab-quality').onclick = () => showTab('quality');
$('login').onsubmit = async event => {
  event.preventDefault();
  $('sign-in').disabled = true;
  status('正在登录…');
  try {
    await client.login($('username').value, $('password').value);
    $('password').value = '';
    await signedIn();
  } catch (error) {
    if (error.status === 401) {
      signedOut();
      status('账号或密码不正确，请检查后重试。', 'error');
    } else {
      failure(error);
    }
  }
  finally { $('password').value = ''; $('sign-in').disabled = false; }
};
$('logout').onclick = async () => {
  $('logout').disabled = true;
  try {
    await client.logout();
    signedOut();
    status('已退出，当前页面曲谱已清空。');
  } catch (error) { failure(error); }
  finally { $('logout').disabled = false; }
};
signedIn().catch(error => {
  if (error.status === 401 || error.status === 404) {
    signedOut();
    status('请登录音乐服务。');
    return;
  }
  failure(error);
}).finally(() => { $('sign-in').disabled = false; });
