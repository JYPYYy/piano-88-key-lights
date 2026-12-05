import {mountFreePlay} from './free-play.mjs';
import {readLightLevel, saveLightLevel, scaleLightColor} from './light-preferences.mjs';
import {createCalibrationPanel} from './calibration-panel.mjs';
import {createSaveState} from './calibration-save-state.mjs';
import {createPracticePicker} from './practice-picker.mjs';
import {createStripProbe} from './strip-probe.mjs';

const names = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
const noteName = n => `${names[n % 12]}${Math.floor(n / 12) - 1}`;
const MODES = [['全灭', 'off'], ['全亮', 'solid'], ['按键回显 / 键位验位', 'echo'], ['逐灯定位', 'scan'],
  ['逐键扫描', 'key_scan'], ['随机亮灭', 'random'], ['随机亮灭与颜色', 'random_color']];
const COLORS = [['红', [12, 0, 0]], ['绿', [0, 12, 0]], ['蓝', [0, 0, 12]], ['白', [12, 12, 12]]];
const VISUAL = {direction: '高低音方向', all_on: '全部点亮', all_off: '全部熄灭', red: '红色',
  green: '绿色', blue: '蓝色', white: '白色', scan: '逐灯 / 逐键扫描', random: '随机亮灭与颜色',
  echo: '按键对应灯位'};
const ACK = {queued: '等待设备取走', executed: '设备已执行；实体效果待人工确认',
  rejected: '设备拒绝执行', expired: '命令已过期，设备未执行'};
const RENEW_MS = 500;
// 续租必须落在租约宽限内。单次请求卡住就放弃，让下一个 500ms 周期重发；
// 否则一次慢请求就会把整段租约耗光，质检被判中断。
const RENEW_TIMEOUT_MS = 1200;
const COMMAND_TIMEOUT_MS = 5000;
// 浏览器控制租约的宽限秒数，只用于这一页的提示文案；真正生效的宽限由服务端
// server/app/quality_service.py 的 CONTROL_LEASE_S 决定（续租回执里的 lease_ms）。
// 手机和琴常在同一条差 Wi-Fi 上：这个数、服务端 CONTROL_LEASE_S、固件
// QUALITY_NETWORK_GRACE_US（firmware/experimental/quality_network_lease.h）三处必须
// 相等，浏览器这条线的续租超时串才不会比设备先掉线。导出仅供测试核对本页文案
// 与服务端数值一致，不是页面据此自行判断掉线——掉线判定始终来自服务端回执。
export const CONTROL_LEASE_S = 10;
// 与 QualityService.LOCAL_MODES 一致；本地start由设备直接开始低亮echo及60秒计时。
const LOCAL_MODES = new Set(['off', 'echo', 'scan', 'key_scan', 'locate', 'breath']);
const BRIGHTNESS_INTERVAL_MS = 150;
const LOCAL_DURATION_S = 60;

// The stylesheet is only fetched for signed-in operators, so it stays out of
// the anonymous login page's asset whitelist.
function stylesheet() {
  const href = '/music-ui/quality.css';
  if (document.querySelector(`link[href="${href}"]`)) return;
  const link = document.createElement('link');
  link.rel = 'stylesheet';
  link.href = href;
  document.head.append(link);
}

// options.play = {revision_id, title, duration_us}：从曲库点"用真琴开始跟弹"带进来的意图。
// 跟弹要的东西这一页全都有（设备、租约、命令通路），缺的只是"不用人一步步点"。
export function mountQuality(root, client, options = {}) {
  stylesheet();
  let source = null, timer = null, device = '', current = null, busy = false, disposed = false;
  let session = null, renewing = false;
  let pendingAckId = 0;
  let localRequested = false;
  let brightnessTimer = null, pendingBrightness = null;
  function clearBrightness() {
    clearTimeout(brightnessTimer);
    brightnessTimer = null;
    pendingBrightness = null;
  }
  let commandEpoch = 0;
  const isLocal = () => localRequested || (current?.snapshot?.local_test === true && current?.snapshot?.active === true);
  // 起算依据是设备确认的本地active状态，不是网页发过mode或剩余时间大于零。
  const localStarted = () => current?.device_confirmed === true &&
    current?.snapshot?.local_test === true && current?.snapshot?.active === true;
  const play = options.play || null;
  // 指派 → 取控制权 → 开跟弹，每一步都等设备状态真的到位再走下一步，不靠延时猜。
  let playStage = play ? 'assign' : 'done';
  let playBusy = false, playWaited = 0, playAttempts = 1, playStarts = 0;
  let restarting = false;
  // 页面自己数链路有多不稳。设备那边的 quality_sync_fail 只走心跳，不在质检快照里
  // （要加得动 quality_api.py / quality_link.h，分叉清单）。但这两件事页面看得见：
  // 续租超时、命令没被取走就过期。数出来告诉人，总比让他以为软件坏了强。
  const LINK_WINDOW_MS = 60000;
  const linkTrouble = [];
  function noteLinkTrouble(kind) {
    linkTrouble.push({kind, at: Date.now()});
  }
  function showLink() {
    const since = Date.now() - LINK_WINDOW_MS;
    while (linkTrouble.length && linkTrouble[0].at < since) linkTrouble.shift();
    const renews = linkTrouble.filter(item => item.kind === 'renew').length;
    const expired = linkTrouble.filter(item => item.kind === 'expired').length;
    if (!renews && !expired) {
      $('qc-link').textContent = '链路正常';
      $('qc-link').className = 'qc-muted';
      return;
    }
    const parts = [];
    if (renews) parts.push(`${renews} 次续租超时`);
    if (expired) parts.push(`${expired} 条命令没送到就过期`);
    $('qc-link').textContent = `通信待核查 · 近一分钟 ${parts.join('、')}` +
      '；原因未确定，请结合设备回执、连接状态和设备日志检查';
    $('qc-link').className = 'qc-bad';
  }
  // While the event stream is down the last state is only history: the device
  // may have gone offline since, so nothing on screen may claim it is live.
  let stale = false;
  const visual = {};
  const ledObservations = new Map();
  let observationBoot = null, observationStarted = null;
  const events = [];
  let lastCommand = '', lastCondition = '';
  const actionName = action => ({start: '开始质检', stop: '停止并全灭', mode: '切换灯模式', calibrate: '校准并保存到设备', calibration_preview: '临时预览校准（不保存）', calibration_restore: '恢复原校准', renew: '续租'}[action] || action);
  function record(text) {
    events.unshift(`${new Date().toLocaleTimeString()} · ${text}`);
    events.length = Math.min(events.length, 30);
    $('qc-events').textContent = events.join('\n');
  }
  root.innerHTML = `<div class="qc-heading"><div><span class="eyebrow">SMART PIANO STUDIO</span><h1>智能钢琴与灯带设置</h1><p>调试 88 键输入、调整灯效亮度、完成 4cm 盖板视差与逐键精细对位。</p></div><button id="qc-stop" class="qc-stop" type="button">停止并请求全灭</button></div>
    <div class="qc-connection"><label>当前钢琴 <select id="qc-device"><option value="">正在读取…</option></select></label><strong id="qc-online">等待设备状态</strong><span id="qc-version">固件 —</span><span id="qc-age">更新 —</span><span id="qc-lease">未持有控制权</span><span id="qc-link">链路正常</span></div>
    <nav id="qc-subtabs" class="qc-subtabs" aria-label="设置分区"></nav>
    <div class="qc-bind qc-focus-bar" id="qc-focus" hidden><div class="qc-focus-meta"><b id="qc-focus-title">专注跟弹</b><div id="qc-focus-note">正在准备…</div></div><div id="qc-focus-buttons"></div></div>
    <div class="qc-bind" id="qc-bind" hidden><b>发现未绑定设备</b><div id="qc-bind-list"></div><small>只有绑定到当前账号的设备才能使用；绑定前请确认设备编号就是你手上的这台。</small></div>
    <div class="qc-status-strip"><p id="qc-message" role="status" aria-live="polite"></p><p id="qc-phase" role="status" aria-live="polite">尚未开始 · 设备在线后可开始质检</p></div>
    <details class="qc-events-details"><summary>最近操作与设备反馈日志（最多 30 条）</summary><pre id="qc-events" style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:220px;overflow:auto;font:inherit;font-size:13px;line-height:1.7"></pre></details>
    <div class="qc-grid"><section class="qc-card qc-wide" id="qc-step-01"><div class="qc-title"><div><span class="qc-step">01</span><h2>88 键输入与按键测试</h2></div><strong id="qc-progress">0 / 88</strong></div><p>依次按下并松开真琴琴键（绿色表示通过，青色为当前按住）；点击屏幕上任意琴键可直接联动单键点亮。</p><div class="qc-key-scroll"><div id="qc-keys" class="qc-keys"></div></div><div class="qc-toolbar"><button id="qc-start" class="primary" type="button">开始远程质检</button><button id="qc-local-start" type="button" disabled>开始本地质检 · 60 秒</button><span id="qc-local-status">本地质检需固件明确支持；设备开始后固定运行60秒，切到后台或关闭页面不终止。时间仅供参考，停止以设备回执为准。</span><span id="qc-held">同时按住 —</span><span id="qc-integrity">输入连续性待检测</span><span id="qc-missing"></span></div></section>
    <section class="qc-card" id="qc-step-02"><div class="qc-title"><span class="qc-step">02</span><h2>三个踏板</h2></div><p>分别将延音 / 保持音 / 柔音踏板踩到底再松开，观察行程条与踩放统计。</p><div id="qc-pedals" class="qc-pedals"></div></section>
    <section class="qc-card" id="qc-step-03"><div class="qc-title"><span class="qc-step">03</span><h2>指到某一个键</h2></div><p>点亮指定琴键保持不动，核对灯位是否居中（白键青色 · 黑键紫色）。单个目标不借邻键，实际校准动态处理；旧固件若出现邻键光晕，请先核对固件版本。</p><div id="qc-locate"><label>目标琴键 <select id="qc-target"></select></label><div id="qc-locate-buttons" class="qc-modes"></div><p id="qc-target-status" role="status">尚未发送定位；旧固件需要更新后才能使用。</p><details class="qc-nested-details"><summary>六键斜偏自检（快速判断算法/贴偏倾向）</summary><div id="qc-probe-host"></div></details></div></section><section class="qc-card qc-wide" id="qc-step-04"><div class="qc-title"><span class="qc-step">04</span><h2>灯效与亮度</h2></div><p>176 有效灯珠 · 灯位按设备映射与实际校准动态处理，亮度安全上限 12/255。</p><p id="qc-echo-help" class="qc-compact-hint">键位验位：先取得控制权，点“按键回显 / 键位验位”，按真琴亮对应灯；普通远程需保持前台，本地测试由设备自行倒计时 60 秒。</p><div class="qc-modes" id="qc-modes"></div><div class="qc-colors" id="qc-brightness"></div><p id="qc-actual-brightness" role="status">设备亮度尚未上报</p><p id="qc-local-remaining" role="status">本地剩余时间尚未上报</p><p id="qc-brightness-help">亮度单独调整，不重启灯效；需固件支持独立亮度命令。</p><details id="qc-color-details"><summary>高级颜色设置</summary><div class="qc-colors" id="qc-colors"></div><label>自选颜色 <input id="qc-color" type="color" value="#ffffff"></label></details><p id="qc-ack">尚未下发灯命令</p><small>发送成功不等于实体已亮；断线或故障可能保留上一色，必要时断开灯带电源。</small></section><section class="qc-card qc-wide" id="qc-step-05"><div class="qc-title"><span class="qc-step">05</span><h2>灯键对位与逐键校准</h2></div><p>保留完整的 4cm 垂直盖板斜视视差、1m 焊点阶跃与黑白键纵深算法；先用 8 个基准点锁定全局斜率，再点击任意琴键单独微调 ±0.25 颗灯。</p><div id="qc-calibrate-host"></div><div id="qc-calibrate-save-host"></div></section>
    <section class="qc-card qc-wide" id="qc-step-06"><div class="qc-title"><span class="qc-step">06</span><h2 id="qc-step-06-title">选曲：这台琴练哪一首</h2></div><p id="qc-step-06-note">指派后设备会自己把整首取回去，页面不传谱也不判定对错。</p><div id="qc-practice-host"></div></section><section class="qc-card qc-wide" id="qc-step-07"><div class="qc-title"><span class="qc-step">07</span><h2>肉眼确认与质检记录</h2></div><p>确认看到实际灯效后再选择“符合”。输入检测与人工观察分开保存。</p><div id="qc-visual" class="qc-visual"></div><details class="qc-nested-details"><summary>逐键灯位观察记录（按键回显时人工确认）</summary><p>仅在确认实体效果后勾选符合；176 颗有效灯珠以实际校准映射为准。</p><div id="qc-led-observations" class="qc-visual"></div></details><div class="qc-toolbar"><button id="qc-save" type="button">保存本次结果</button><button id="qc-reports" type="button">读取历史记录</button></div><div id="qc-history"></div></section></div>`;
  const freePlay = play && typeof root.prepend === 'function' ? mountFreePlay(root) : null;
  const $ = id => root.querySelector(`#${id}`);
  const message = text => { $('qc-message').textContent = text; };
  function button(text, action, parent) {
    const element = document.createElement('button');
    element.textContent = text;
    element.type = 'button';
    element.addEventListener('click', action);
    parent.append(element);
    return element;
  }
  let whiteIndex = 0;
  for (let note = 21; note <= 108; note++) {
    const element = document.createElement('div');
    const black = [1, 3, 6, 8, 10].includes(note % 12);
    element.className = `qc-key ${black ? 'black' : ''}`;
    element.setAttribute('style', `left:${(black ? whiteIndex - 0.31 : whiteIndex++) / 52 * 100}%;width:${(black ? 0.62 : 1) / 52 * 100}%`);
    element.setAttribute('aria-label', `${noteName(note)} · ${black ? '黑键' : '白键'} · 第${note - 20}键`);
    element.textContent = noteName(note);
    element.title = `${noteName(note)} · MIDI ${note} · 点击联动点亮`;
    element.addEventListener('click', () => {
      $('qc-target').value = String(note);
      if (!$('qc-target').disabled && current?.snapshot?.supports_locate) locate([note]);
    });
    $('qc-keys').append(element);
  }
  // 行程条放在文字行之前：render 里靠 lastChild 更新文字，顺序不能变。
  const pedalFills = [];
  for (const text of ['延音 · 右 · CC64', '保持音 · 中 · CC66', '柔音 · 左 · CC67']) {
    const element = document.createElement('div');
    element.className = 'qc-pedal';
    const label = document.createElement('b');
    label.textContent = text;
    const meter = document.createElement('div');
    meter.className = 'qc-pedal-meter';
    const fill = document.createElement('i');
    fill.className = 'qc-pedal-fill';
    meter.append(fill);
    pedalFills.push(fill);
    const value = document.createElement('span');
    value.textContent = '未检测到';
    element.append(label, meter, value);
    $('qc-pedals').append(element);
  }
  let brightness = readLightLevel();
  let color = [0, 12, 12];
  for (let midi = 21; midi <= 108; midi++) {
    const option = document.createElement('option');
    option.value = String(midi);
    option.textContent = `${noteName(midi)} · 第${midi - 20}键`;
    $('qc-target').append(option);
  }
  $('qc-target').value = '60';
  $('qc-target').disabled = true;
  let wizardPending = null;
  let lastLocatedKey = '';
  const toWireCalibration = cal => {
    if (!cal || typeof cal !== 'object') return null;
    const offsets = cal.offsets;
    if (!offsets || typeof offsets !== 'object') return null;
    return {
      ...cal,
      offsets: Array.isArray(offsets)
        ? [...offsets]
        : Array.from({length: 88}, (_, i) => offsets[i + 21] ?? 0),
    };
  };
  const locate = (notes, meta = null) => {
    const targetKey = Array.isArray(notes) ? notes.join(',') : '';
    if (!meta?.wizard && !meta?.stepPreview) {
      wizardPending = null;
      return send('mode', {mode: 'locate', color: [12, 12, 12], targets: notes});
    }
    const wireCal = toWireCalibration(meta.calibration);
    const snap = current?.snapshot;
    const inActiveLocal = Boolean(
      session && !stale && current?.online && current?.device_confirmed &&
      snap?.active === true && snap?.local_test === true
    );
    if (inActiveLocal && snap?.mode === 'locate') {
      if (targetKey && targetKey !== lastLocatedKey) {
        wizardPending = {targets: notes, calibration: null};
        if (!busy && pendingAckId === 0 && current?.command?.status !== 'queued') {
          const t = wizardPending.targets;
          wizardPending = null;
          return send('mode', {mode: 'locate', color: [12, 12, 12], targets: t});
        }
      }
      return;
    }
    if (inActiveLocal && snap?.mode !== 'locate') {
      wizardPending = {targets: notes, calibration: wireCal};
      if (!busy && pendingAckId === 0 && current?.command?.status !== 'queued') {
        const t = wizardPending.targets;
        wizardPending.targets = null;
        return send('mode', {mode: 'locate', color: [12, 12, 12], targets: t});
      }
      return;
    }
    if (meta?.wizard) {
      wizardPending = {targets: notes, calibration: wireCal};
      if (!busy && !stale && current?.online && snap?.supports_local_test === true) {
        if (session && snap?.active === false) {
          session = null;
          localRequested = false;
        }
        if (!session && !current?.session_id && !snap?.active) {
          return send('start', {local_test: true});
        }
        if (session && snap?.active && snap?.local_test !== true) {
          return send('stop');
        }
      }
    }
  };
  button('点亮所选键', () => locate([Number($('qc-target').value)]), $('qc-locate-buttons'));
  // 校准测量：用现有固定定位逐个点键，记录人实际按到哪个键，量出灯带偏移。
  // 校准"预览 → 保存 → 重启后"四个台阶。预览（第 05 步）和保存（灯带物理校准卡）
  // 共用同一个状态机，所以两边显示的是同一个台阶。
  const calibrationSave = createSaveState();
  const deviceIdentity = boot => (device && boot ? `${device}/${boot}` : null);
  // 小步确认之后，把草稿填进保存那张卡：填进去 ≠ 保存，写设备还要人自己点提交。
  const applyCandidate = (config, info) => {
    if (!stripPanel) return;
    const anchors = config?.anchors;
    if (Array.isArray(anchors) && anchors.length === 3) {
      ['qc-anchor-a', 'qc-anchor-c4', 'qc-anchor-c8'].forEach((id, index) => {
        const input = stripPanel.querySelector('#' + id);
        if (input) input.value = String(anchors[index]);
      });
    }
    const width = stripPanel.querySelector('#qc-width');
    if (width && config?.width) width.value = String(config.width);
    const offsets = stripPanel.querySelector('#qc-offsets');
    if (offsets) {
      offsets.value = Array.from({length: 88}, (_, index) =>
        (Array.isArray(config?.offsets) ? config.offsets[index] : config?.offsets?.[index + 21]) ?? 0).join(',');
    }
    message(`小步确认的结果已填进"灯带物理校准"那张卡` +
            (info?.note ? `（第 ${info.note - 20} 键）` : '') +
            '；要写进设备请在那张卡点"提交校准并等待设备确认"——保存必须你自己点。');
  };
  const calibration = createCalibrationPanel({container: $('qc-calibrate-host'), locate, noteName,
    sendCalibration: (action, extra) => send(action, extra),
    saveState: calibrationSave, onCandidate: applyCandidate});
  // 灯位自检：六个键分辨"算法偏了"还是"灯带贴偏了"，走的是同一条固定定位。
  const probe = createStripProbe({container: $('qc-probe-host'), locate});
  // 选曲：MusicClient 成功返回 body、失败抛带 status/code 的异常，面板要的是
  // {status, body}，在这里翻译，面板本身不依赖任何一种客户端。
  const practice = createPracticePicker({
    device: () => device,
    // 跟弹是一个质检模式，和其他灯效走同一条命令通路：同一份租约、
    // 同一套会话校验、同一条回执。目标不由页面给，由设备按曲子推进。
    startFollow: async () => {
      // 固件不支持就别发：命令会被设备拒掉，而页面已经说了"已请求开始跟弹"。
      if (isLocal()) return {ok: false, message: '本地质检不支持跟弹，请先停止并开始普通远程会话。'};
      if (current?.snapshot?.supports_follow !== true) {
        return {ok: false, message: '这台琴的固件还不支持跟弹，升级固件之后才能用。'};
      }
      const before = session;
      await send('mode', {mode: 'follow', color: [12, 12, 12]});
      return before && session
        ? {ok: true}
        : {ok: false, message: '需要先“开始远程质检”拿到控制权，再开跟弹。'};
    },
    request: async (method, path, body) => {
      const options = {};
      if (method !== 'GET') options.method = method;
      if (body !== undefined) {
        options.headers = {'Content-Type': 'application/json'};
        options.body = JSON.stringify(body);
      }
      try {
        return {status: 200, body: await client.request(path, options)};
      } catch (error) {
        return {status: error.status || 0, body: {code: error.code}};
      }
    },
  });
  $('qc-practice-host').append(practice.element);
  // 专注跟弹：从曲库进来的人是来弹琴的，不是来做质检的。除了选曲那一张，
  // 其余七步先收起来；工具还在，点一下就全部展开。
  const ALL_STEPS = ['qc-step-01', 'qc-step-02', 'qc-step-03', 'qc-step-04', 'qc-step-05',
                     'qc-step-06', 'qc-step-07'];
  const extraPanels = [];
  let currentFocus = play ? 'play' : 'daily';
  let stripPanel = null;      // 灯带物理校准写入区，随 #qc-step-05 一起展示并按固件能力开关
  const subtabButtons = [];
  const SUBTABS = [
    ['daily', '🎹 琴键检测与灯效'],
    ['calibrate', '🎯 逐键对位校准'],
    ['records', '🎼 跟弹与质检记录'],
    ['all', '全部面板'],
  ];
  const subtabsEl = $('qc-subtabs');
  if (subtabsEl) {
    for (const [key, label] of SUBTABS) {
      const btn = button(label, () => focus(key), subtabsEl);
      btn.setAttribute('role', 'tab');
      btn.setAttribute('aria-selected', 'false');
      subtabButtons.push([key, btn]);
    }
  }
  function focus(mode) {
    const on = mode !== 'all';
    currentFocus = mode;
    const keep = mode === 'play' ? ['qc-step-06']
      : mode === 'calibrate' ? ['qc-step-05']
      : mode === 'records' ? ['qc-step-06', 'qc-step-07']
      : ['qc-step-01', 'qc-step-02', 'qc-step-03', 'qc-step-04'];
    for (const id of ALL_STEPS) {
      const card = $(id);
      if (card) card.hidden = on && !keep.includes(id);
    }
    for (const panel of extraPanels) panel.hidden = mode === 'play' ? true : on;
    for (const [key, btn] of subtabButtons) {
      const active = key === mode;
      btn.className = active ? 'qc-subtab-btn active' : 'qc-subtab-btn';
      btn.setAttribute('aria-selected', String(active));
    }
    if (subtabsEl) subtabsEl.hidden = mode === 'play';
    $('qc-step-06-title').textContent = mode === 'play' ? '跟弹进度' : '选曲：这台琴练哪一首';
    $('qc-step-06-note').hidden = mode === 'play';
    $('qc-stop').hidden = mode === 'play';
    practice.focus(mode === 'play');
    $('qc-focus').hidden = false;
    if (mode === 'calibrate' || mode === 'all') calibration.onShow?.();
  }
  function focusNote(text) {
    $('qc-focus-note').textContent = text;
  }
  if (freePlay?.panel) extraPanels.push(freePlay.panel);
  if (!play) {
    $('qc-focus-title').textContent = '工作台快捷切换';
    focusNote('顶部可按“琴键检测 / 逐键校准 / 跟弹记录”分区查看，不自动占用设备控制权。');
    focus('daily');
    button('🎯 4cm视差与焊点校准', () => focus('calibrate'), $('qc-focus-buttons'));
    button('显示全部质检工具', () => focus('all'), $('qc-focus-buttons'));
    button('收起高级工具', () => focus('daily'), $('qc-focus-buttons'));
  }
  if (play) {
    $('qc-focus-title').textContent = '专注跟弹 · ' + (play.title || '未命名曲谱');
    focusNote('正在连接这台琴…');
    focus('play');
    // 练琴就是反复弹同一段。装机固件每次进跟弹都会把整首重新载入
    // （piano_input.c 的 follow_start 先 quality_follow_load 再 begin），
    // 所以再发一次跟弹模式就等于回到第 1 组——不需要重新指派，也不用重下曲子。
    button('从头再来 · 回到第 1 组', () => {
      restarting = true;
      focusNote('已请求从头再来。手还按在键上时设备会拒绝并退出跟弹，松开手再点一次。');
      send('mode', {mode: 'follow', color: [12, 12, 12]});
    }, $('qc-focus-buttons'));
    // 弹琴的人要的是"停"，不是"停止并请求全灭"。走的是同一条命令。
    button('停止跟弹 · 让灯全灭', () => {
      playStage = 'done';
      restarting = false;
      focusNote('已请求停止。设备执行后灯会全灭；要再弹一次，回曲库点“用真琴开始跟弹”。');
      send('stop');
    }, $('qc-focus-buttons'));
    button('显示全部质检工具', () => focus('all'), $('qc-focus-buttons'));
    button('返回专注跟弹', () => focus('play'), $('qc-focus-buttons'));
  }
  // 从头再来发出去之后，以设备怎么回为准，不替它宣布。它拒绝时会连跟弹一起退出，
  // 那必须说出来——否则人以为重来了，其实灯已经灭了。
  function watchRestart(state) {
    if (!restarting) return;
    const command = state.command;
    if (command && command.action === 'mode' && command.status === 'rejected') {
      restarting = false;
      focusNote('设备拒绝了从头再来，跟弹也一起停了。最常见的原因是手还按在键上；' +
                '松开手，回曲库点“用真琴开始跟弹”重新开始。');
      return;
    }
    const follow = state.snapshot?.follow;
    if (follow && follow.total && follow.index === 0) {
      restarting = false;
      focusNote('已经回到第 1 组，可以重新开始弹了。');
    }
  }

  // 曲库带过来的意图，一步一步推进。render 每收到一条设备状态就调一次，
  // 所以每一步都要自己判断"该不该走"，并且不能重入。
  async function advancePlay(state) {
    if (playStage === 'done' || playBusy || !device || stale || !state.online) return;
    const snapshot = state.snapshot;
    playBusy = true;
    try {
      if (playStage === 'assign') {
        if (snapshot?.supports_follow !== true) {
          focusNote('这台琴的固件还不支持跟弹，先升级固件再来。');
          playStage = 'done';
          return;
        }
        if (snapshot?.input_connected === false) {
          focusNote('这台琴的 USB 还没连上：设备联网不代表琴连着。接好再回曲库点一次。');
          playStage = 'done';
          return;
        }
        focusNote('正在把这一首指派给这台琴…');
        const result = await practice.assignRevision(play.revision_id, play.duration_us);
        if (!result.ok) {
          focusNote(result.message);
          playStage = 'done';
          return;
        }
        playStage = 'start';
        return;
      }
      if (playStage === 'start') {
        if (state.session_id && state.controls_this_session !== true) {
          focusNote('另一处正在控制这台琴，跟弹没有开始。');
          playStage = 'done';
          return;
        }
        if (!session && snapshot?.active === true) {
          focusNote('这台琴上已经有一场质检在进行：先点右上角"停止并请求全灭"，再回曲库点一次开始跟弹。');
          playStage = 'done';
          return;
        }
        if (!session) {
          // 连着要不到控制权就停下说清楚，不在这里空转。
          if (playStarts >= 5) {
            focusNote('反复要不到这台琴的控制权。点"显示全部质检工具"，用第 01 步"开始远程质检"看设备怎么回。');
            playStage = 'done';
            return;
          }
          playStarts++;
          focusNote('正在取得这台琴的控制权…');
          await send('start');
          return;
        }
        playStage = 'follow';
        return;
      }
      // 等设备真的确认拿到控制权再开跟弹：排队成功不等于设备已经在听。
      if (!session) {
        playStage = 'start';
        return;
      }
      if (state.device_confirmed !== true) {
        focusNote('已取得控制权，等设备确认…');
        return;
      }
      if (playStage === 'follow') {
        focusNote('正在开跟弹…');
        await send('mode', {mode: 'follow', color: [12, 12, 12]});
        playStage = 'confirm';
        return;
      }
      // 发出去不等于开起来了：以设备自己报的 mode 为准。等太久就再发一次，
      // 但不无限重发——说不清楚的时候要说不清楚，不能装作已经在跟弹。
      if (snapshot?.mode === 'follow') {
        focusNote('跟弹已开始。设备要先把整首取回去才点得亮第一组，刚指派完通常要等一次心跳；' +
                  '之后按亮着的键，按齐了才跳下一组。');
        playStage = 'done';
        return;
      }
      playWaited++;
      if (playWaited % 20 === 0 && playAttempts < 3) {
        playAttempts++;
        await send('mode', {mode: 'follow', color: [12, 12, 12]});
        return;
      }
      if (playAttempts >= 3 && playWaited > 80) {
        focusNote('设备一直没有报出跟弹模式，这里不能替它宣布已经开始。' +
                  '点"显示全部质检工具"，用第 06 步手动开一次看看设备怎么回。');
        playStage = 'done';
      }
    } finally {
      playBusy = false;
    }
  }
  for (const [label, step] of [['上一个键', -1], ['下一个键', 1]]) {
    button(label, () => {
      const midi = Math.max(21, Math.min(108, Number($('qc-target').value) + step));
      $('qc-target').value = String(midi);
      locate([midi]);
    }, $('qc-locate-buttons'));
  }
  button('随机三组并保持', () => {
    const notes = [21, 51, 81].map(base => base + Math.floor(Math.random() * 24));
    locate(notes);
  }, $('qc-locate-buttons'));
  const brightnessLabel = document.createElement('label');
  brightnessLabel.textContent = '灯亮度（最高12/255）';
  const brightnessInput = document.createElement('input');
  brightnessInput.type = 'range';
  brightnessInput.min = '1';
  brightnessInput.max = '12';
  brightnessInput.step = '1';
  brightnessInput.value = String(brightness);
  brightnessInput.setAttribute('aria-label', '灯亮度');
  const brightnessValue = document.createElement('output');
  brightnessValue.textContent = `${brightness}/12`;
  function flushBrightness() {
    brightnessTimer = null;
    if (pendingBrightness === null || disposed) return;
    if (!session || stale || !(current?.accepts_commands ?? current?.online) || !current?.device_confirmed ||
        !current?.snapshot?.active || current.snapshot.supports_brightness !== true) {
      pendingBrightness = null;
      return;
    }
    if (busy) return; // 普通命令结束后再调度，保留用户最后一个值。
    const value = pendingBrightness;
    pendingBrightness = null;
    send('brightness', {brightness: value});
  }
  function scheduleBrightness() {
    if (pendingBrightness !== null && brightnessTimer === null && !disposed) {
      brightnessTimer = setTimeout(flushBrightness, BRIGHTNESS_INTERVAL_MS);
    }
  }
  const setBrightness = value => {
    brightness = saveLightLevel(value);
    brightnessInput.value = String(brightness);
    brightnessValue.textContent = `${brightness}/12`;
    if (session && current?.device_confirmed && current?.snapshot?.active &&
        current.snapshot.supports_brightness === true) {
      pendingBrightness = brightness;
      scheduleBrightness();
    }
  };
  brightnessInput.oninput = () => setBrightness(brightnessInput.value);
  brightnessInput.onchange = () => setBrightness(brightnessInput.value);
  brightnessLabel.append(brightnessInput, brightnessValue);
  $('qc-brightness').append(brightnessLabel);
  for (const [label, level] of [['暗', 2], ['适中', 4], ['亮', 8]]) {
    button(label, () => setBrightness(level), $('qc-brightness'));
  }
  const modeButtons = MODES.map(([label, mode]) => ({mode,
    element: button(label, () => send('mode', {mode, color}), $('qc-modes'))}));
  const breathButton = button('呼吸灯 · 仅本地质检', () => send('mode', {mode: 'breath', color}), $('qc-modes'));
  breathButton.disabled = true;
  for (const [label, rgb] of COLORS) {
    button(label, () => { color = rgb; send('mode', {mode: 'solid', color}); }, $('qc-colors'));
  }
  $('qc-color').onchange = event => {
    color = [1, 3, 5].map(i => Math.round(parseInt(event.target.value.slice(i, i + 2), 16) * 12 / 255));
    send('mode', {mode: 'solid', color});
  };
  for (const [key, text] of Object.entries(VISUAL)) {
    const label = document.createElement('label');
    label.textContent = text;
    const select = document.createElement('select');
    for (const [value, title] of [['unverified', '未验证'], ['pass', '符合'], ['fail', '不符合']]) {
      const option = document.createElement('option');
      option.value = value;
      option.textContent = title;
      select.append(option);
    }
    select.onchange = () => { visual[key] = select.value; };
    label.append(select);
    $('qc-visual').append(label);
  }

  for (let midi = 21; midi <= 108; midi++) {
    const label = document.createElement('label');
    label.textContent = `${noteName(midi)} · 实体灯位确认`;
    const select = document.createElement('select');
    select.setAttribute('aria-label', `${noteName(midi)} 灯位观察`);
    for (const [value, text] of [['unverified', '未观察'], ['pass', '灯位对应且松键熄灭'], ['fail', '有异常']]) {
      const option = document.createElement('option');
      option.value = value;
      option.textContent = text;
      select.append(option);
    }
    const note = document.createElement('input');
    note.type = 'text';
    note.maxLength = 160;
    note.setAttribute('aria-label', `${noteName(midi)} 灯异常备注`);
    const change = () => {
      if (!current?.session_started || !current?.boot_id || stale) {
        message('请先开始质检，收到设备状态后再记录观察。');
        select.value = 'unverified';
        return;
      }
      observationBoot = current.boot_id;
      observationStarted = current.session_started;
      ledObservations.set(midi, {midi, status: select.value, note: note.value});
    };
    select.onchange = change;
    note.onchange = change;
    label.append(select, note);
    $('qc-led-observations').append(label);
  }

  function render(state) {
    current = state;
    if (stale) freePlay?.stale(); else freePlay?.update(state);
    if (ledObservations.size && (observationBoot !== state.boot_id || observationStarted !== state.session_started)) {
      ledObservations.clear();
      for (const select of root.querySelectorAll('#qc-led-observations select')) select.value = 'unverified';
      for (const input of root.querySelectorAll('#qc-led-observations input')) input.value = '';
      message('设备或质检场次已变化，旧逐键观察已清除，请在当前场次重新确认。');
    }
    const snapshot = state.snapshot;
    if (!stale && state.online && snapshot?.active === false &&
        (state.command?.status === 'rejected' && state.command?.action === 'start' ||
         snapshot?.local_test === true || state.command?.action === 'stop' && state.command?.status === 'executed')) {
      localRequested = false;
    }
    const compatible = snapshot?.protocol === state.protocol;
    const mine = Boolean(state.session_id) && state.controls_this_session === true;
    const live = !stale && state.online;
    // 按钮能不能点，跟服务端“现在能不能接命令”走（和它拒收命令用的是同一条规则）；
    // 在线/离线的显示仍按 3 秒。旧服务端没有这个字段时退回 online。
    const commandable = !stale && (state.accepts_commands ?? state.online);
    const capEnded = state.local_ended_by_cap === true;
    // 本地开始响应超时后，只从设备已确认且本页拥有的快照恢复会话。
    if (localRequested && !session && live && mine && state.device_confirmed &&
        snapshot?.local_test === true && snapshot?.active === true) session = state.session_id;
    // A snapshot that predates our own start reports no session at all; only a
    // different live session, or losing control of ours, ends it locally.
    if (session && state.session_id && (state.session_id !== session || !mine)) session = null;
    $('qc-online').textContent = stale ? '状态连接中断，设备状态未知'
      : !state.online ? '设备离线 / 未连接'
        : snapshot?.input_connected === true ? '设备在线 · 钢琴 USB 已连接'
          : snapshot?.input_connected === false ? '设备在线 · 钢琴 USB 未连接'
            : '设备在线 · 钢琴 USB 状态未上报';
    $('qc-online').className = live ? 'qc-good' : 'qc-muted';
    $('qc-version').textContent = `固件 ${snapshot?.firmware || '未知'}${compatible ? '' : ' · 需要支持质检的固件'}`;
    $('qc-age').textContent = stale ? '状态已过期' : state.age_s == null ? '尚未收到状态'
      : `${state.age_s.toFixed(1)} 秒前更新`;
    $('qc-lease').textContent = !mine ? (state.session_id ? '另一处正在控制这台设备' : '未持有控制权')
      : state.device_confirmed ? (isLocal() ? '控制中 · 本地测试由设备计时，不依赖页面续租' : `控制中 · 设备已确认 · 租约 ${(state.lease_ms / 1000).toFixed(1)} 秒`)
        : '控制中 · 等待设备确认开始';
    const command = state.command;
    const commandKey = command ? `${state.boot_id}/${command.id}/${command.status}` : '';
    const feedback = command ? `${actionName(command.action)} #${command.id} · ${
      command.status === 'executed' && command.action === 'stop' ? '设备已执行清灯，实体熄灭待确认' :
      command.status === 'executed' && command.action === 'start' ? '设备已开始质检' :
      command.status === 'rejected' ? '设备拒绝执行；当前固件未上报具体拒绝原因' :
      ACK[command.status] || '未知状态'}` : '';
    if (commandKey && commandKey !== lastCommand) {
      record(feedback);
      // 命令过期＝设备根本没取走。那是链路，不是人点错了。
      if (command.status === 'expired') noteLinkTrouble('expired');
    }
    lastCommand = commandKey;
    const condition = stale ? '状态连接中断 · 正在重连，暂不能确认设备状态' :
      !state.online ? (capEnded ? '设备失联 · 自检已按时结束，灯已熄' : '设备离线 · 等待设备恢复通信') :
      snapshot?.input_connected === false ? '钢琴 USB 未连接 · 等待输入连接恢复后再开始，设备联网不代表琴已连接' :
      state.session_id && !mine ? '另一页面正在控制 · 本页未取得控制权' :
      command?.status === 'rejected' ? feedback :
      command?.status === 'expired' ? '命令已过期 · 未及时执行，可重新开始质检' :
      command?.status === 'queued' ? `${actionName(command.action)}已排队 · 等待设备回执` :
      snapshot?.active ? '测试中 · 输入检测运行中，灯是否发光需现场确认' :
      command?.action === 'stop' && command.status === 'executed' ? '已停止 · 设备已执行清灯，可开始新的质检' :
      state.interrupted || snapshot?.interrupted ? '测试中断 · 具体原因未上报，可重新开始；再次中断需检查通信和设备日志' :
      mine ? '开始处理中 · 等待设备确认' : '尚未开始 · 点击“开始新的质检”取得控制权';
    $('qc-phase').textContent = condition;
    if (condition !== lastCondition) record(condition);
    lastCondition = condition;
    $('qc-start').disabled = busy || Boolean(session) || Boolean(state.session_id) || Boolean(snapshot?.active) || !live || !compatible || snapshot?.input_connected === false;
    const lightsReady = commandable && mine && state.device_confirmed && snapshot?.active &&
      snapshot?.input_connected !== false && !state.interrupted && !snapshot?.interrupted;
    for (const element of root.querySelectorAll('#qc-modes button,#qc-colors button,#qc-colors input,#qc-color')) {
      element.disabled = busy || !lightsReady;
    }
    for (const {mode, element} of modeButtons) {
      element.disabled = busy || !lightsReady || (isLocal() && !LOCAL_MODES.has(mode));
    }
    for (const element of root.querySelectorAll('#qc-colors button,#qc-color')) {
      element.disabled = busy || !lightsReady || isLocal();
    }
    $('qc-color-details').hidden = isLocal();
    $('qc-actual-brightness').textContent = `${live ? '设备回报' : '历史回报（状态未知）'} · 设定亮度 ${snapshot?.brightness ?? '—'}/12 · 实际亮度 ${snapshot?.actual_brightness ?? '—'}/12；实体发光仍待确认`;
    const remaining = snapshot?.local_remaining_ms;
    $('qc-local-remaining').textContent = Number.isFinite(remaining)
      ? `${live ? '设备回报' : '历史回报（状态未知）'} · 本地剩余 ${(remaining / 1000).toFixed(1)} 秒；${live && snapshot?.active === false ? '设备回报未运行，实体熄灭待确认' : '时间不代表停止回执'}`
      : '本地剩余时间尚未上报，不由页面推算停止。';
    $('qc-local-start').disabled = $('qc-start').disabled || snapshot?.supports_local_test !== true;
    breathButton.disabled = busy || !lightsReady || !isLocal() || snapshot?.supports_breath !== true;
    for (const element of root.querySelectorAll('#qc-brightness button,#qc-brightness input')) {
      element.disabled = !lightsReady || snapshot?.supports_brightness !== true;
    }
    $('qc-brightness-help').textContent = snapshot?.supports_brightness === true
      ? '亮度单独调整，不重启灯效；实际应用等待设备回执。'
      : '当前固件未声明支持独立亮度，控件暂不可用；不会重发模式代替。';
    $('qc-local-status').textContent = capEnded ? '设备失联，自检已按时结束，灯已熄。'
      : isLocal()
      ? (!live ? '本地质检状态未知：设备可能仍在运行，不把断网当作停止。'
        : localStarted() ? '设备已确认本地测试运行；开始即低亮回显并计时60秒，后续模式不重置计时，实体效果待确认。'
        : '本地质检请求已发出，等待设备状态确认。') + ' 切后台或关闭页面不终止；预计时间不能代替停止回执。'
      : '本地质检固定60秒，设备自行计时；切后台或关闭页面不终止。需固件明确支持；停止以设备回执为准。';
    for (const element of root.querySelectorAll('#qc-locate-buttons button,#qc-target')) {
      element.disabled = busy || !lightsReady || !snapshot?.supports_locate;
    }
    if (pendingAckId > 0) {
      if (!state.online || !state.session_id || (snapshot?.ack_id || 0) >= pendingAckId ||
          (state.command && state.command.id >= pendingAckId && state.command.status !== 'queued')) {
        pendingAckId = 0;
      }
    }
    const commandSlotBusy = Boolean(busy || state.command?.status === 'queued' || pendingAckId > 0);
    const locateEnabled = Boolean(lightsReady) && Boolean(snapshot?.supports_locate) && !busy;
    const canAutoWizard = Boolean(
      commandable && !stale && state.online && !session && !state.session_id &&
      !snapshot?.active && snapshot?.supports_locate && snapshot?.supports_local_test === true &&
      snapshot?.input_connected !== false && !state.interrupted && !snapshot?.interrupted && !busy
    );
    calibration.setEnabled(locateEnabled, locateEnabled || canAutoWizard);
    calibration.onSnapshot(snapshot);
    // 台阶推进只吃"服务端记录 + 设备快照"：HTTP 200、前端缓存、旧回执都不算证据。
    calibrationSave.onStatus({boot_id: state.boot_id, online: state.online, command: state.command,
      snapshot: state.snapshot, identity: deviceIdentity(state.boot_id)}, {stale});
    calibration.updateDevicePreview(snapshot, {live: Boolean(live), ready: Boolean(lightsReady) && !busy,
      slotBusy: commandSlotBusy,
      identity: `${device}/${state.boot_id}/${state.session_id}`,
      bootId: state.boot_id, device});
    if (stripPanel) {
      const saveNote = stripPanel.querySelector('#qc-calibrate-save');
      if (saveNote) saveNote.textContent = calibrationSave.line();
    }
    probe.setEnabled(Boolean(lightsReady) && Boolean(snapshot?.supports_locate) && !busy);
    probe.onSnapshot(snapshot);
    showCalibrationSupport(snapshot);
    showLink();
    practice.setFollowSupported(snapshot?.supports_follow === true && !isLocal());
    const locating = command?.mode === 'locate';
    const targets = locating ? command.targets || [] : [];
    const confirmedTargets = live && snapshot?.active && snapshot.mode === 'locate' &&
      snapshot.ack_id === command?.id && snapshot.ack_status === 'executed';
    $('qc-target-status').textContent = !snapshot?.supports_locate ? '当前固件不支持固定定位，入口暂不可用。'
      : locating ? `${targets.map(noteName).join('、')} · ${confirmedTargets ? '设备已确认固定定位；实体位置待你核对' : ACK[command.status] || '等待确认'}`
        : '选择琴键后点击点亮；不会自动扫描或换组。';
    $('qc-stop').disabled = !device;
    // 跟弹进度：只有设备真的在跟弹时才有数，没数就什么都不显示。
    practice.showProgress(
      live && snapshot?.active ? snapshot.follow : null,
      live && snapshot?.active ? snapshot.keys : null
    );
    const keys = snapshot?.keys || [];
    for (const [index, element] of [...$('qc-keys').children].entries()) {
      const key = keys[index];
      element.classList.toggle('done', Boolean(key?.complete));
      element.classList.toggle('held', Boolean(live && snapshot?.active && key?.held));
      element.classList.toggle('target', Boolean(confirmedTargets && targets.includes(index + 21)));
      element.title = `${noteName(index + 21)} · ${key?.complete ? '完整按放' : '待检测'} · 力度 ${key?.value ?? '—'} · 按 ${key?.presses ?? 0} 放 ${key?.releases ?? 0} · 消息 ${key?.messages ?? 0}`;
    }
    const complete = keys.filter(key => key.complete).length;
    $('qc-progress').textContent = `${complete} / 88`;
    $('qc-held').textContent = `当前按住 ${keys.filter(key => key.held).length} · 最多同时 ${snapshot?.max_held ?? '—'}`;
    $('qc-integrity').textContent = state.interrupted || snapshot?.interrupted
      ? '测试已中断，需要重新开始'
      : `输入代次 ${snapshot?.input_epoch ?? '—'} · 序号 ${snapshot?.input_sequence ?? '—'}`;
    const missing = keys.map((key, index) => key.complete ? null : index + 21).filter(note => note !== null);
    $('qc-missing').textContent = !keys.length ? ''
      : missing.length ? `未完成 ${missing.length} 键，从 ${noteName(missing[0])} 开始` : '88 键都已完整按放';
    for (const [index, element] of [...$('qc-pedals').children].entries()) {
      const pedal = snapshot?.pedals?.[index];
      element.classList.toggle('done', Boolean(pedal?.complete));
      const fill = pedalFills[index];
      if (fill) {
        // 行程按原始值画，踩到底就是满格；没收到消息时保持空槽，不假装归零。
        const ratio = pedal ? Math.min(1, Math.max(0, pedal.value / 127)) : 0;
        fill.style.height = `${Math.round(ratio * 100)}%`;
        fill.classList.toggle('held', Boolean(pedal?.held));
        fill.classList.toggle('done', Boolean(pedal?.complete));
      }
      element.lastChild.textContent = pedal
        ? `${pedal.complete ? '完整踩放' : '待完成'} · ${pedal.held ? '踩下' : '释放'} · 原始值 ${pedal.value} · 踩 ${pedal.presses} 放 ${pedal.releases} · 消息 ${pedal.messages}`
        : '未检测到';
    }
    $('qc-ack').textContent = state.command
      ? `${live ? '' : '历史回执（当前设备状态未知） · '}命令 ${state.command.id} · ${state.command.action}${state.command.mode ? '/' + state.command.mode : ''}：${ACK[state.command.status] || '未知'}`
      : '尚未下发灯命令';
    if (play) { advancePlay(state); watchRestart(state); }
    const slotFreeNow = !busy && state.command?.status !== 'queued' && pendingAckId === 0;
    if (wizardPending && !slotFreeNow && wizardPending.calibration && busy) {
      wizardPending.calibration = null;
      if (!wizardPending.targets) wizardPending = null;
    }
    if (wizardPending && slotFreeNow && !stale && state.online) {
      if (!session && !state.session_id && !snapshot?.active && snapshot?.supports_local_test === true) {
        send('start', {local_test: true});
      } else if (session && state.device_confirmed && snapshot?.active && snapshot?.local_test) {
        const wantKey = Array.isArray(wizardPending.targets) ? wizardPending.targets.join(',') : '';
        if (wantKey && (snapshot.mode !== 'locate' || lastLocatedKey !== wantKey)) {
          const targets = wizardPending.targets;
          wizardPending.targets = null;
          if (!wizardPending.calibration) wizardPending = null;
          send('mode', {mode: 'locate', color: [12, 12, 12], targets});
        } else if (snapshot.mode === 'locate' && wizardPending.calibration && snapshot.supports_calibration_preview === true) {
          const calibration = wizardPending.calibration;
          wizardPending = null;
          send('calibration_preview', {calibration});
        } else if (!wantKey && !wizardPending.calibration) {
          wizardPending = null;
        }
      }
    }
  }

  // 固件支不支持保存校准，在人填 88 个数字之前就说清楚。
  // 装机的 0.1.32 就是不支持的：发布树里根本没有 piano_calibration.c，
  // 快照里 supports_calibration 报 false。测量仍然有用——它告诉你问题在哪；
  // 但写进设备要等支持校准的固件。
  function showCalibrationSupport(snapshot) {
    if (!stripPanel) return;
    const note = stripPanel.querySelector('#qc-calibrate-support');
    const supported = snapshot?.supports_calibration === true;
    for (const control of stripPanel.querySelectorAll('input,select,button')) {
      control.disabled = !supported;
    }
    if (!note) return;
    note.textContent = snapshot == null ? '等设备上报后才知道这台琴支不支持保存校准。'
      : supported ? '这台琴的固件支持保存校准；提交后仍要设备执行确认才算应用。'
      : `这台琴的固件（${snapshot.firmware || '未知'}）还不支持保存校准，这一张卡先用不了。` +
        '第 05 步的测量照常可以做——它告诉你灯带差在哪儿；把结论写进设备要等支持校准的固件。';
  }

  async function post(path, body, timeoutMs) {
    const options = {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    };
    let timeout = null;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    if (timeoutMs && controller) options.signal = controller.signal;
    try {
      const request = client.request(path, options);
      if (!timeoutMs) return await request;
      return await Promise.race([request, new Promise((resolve, reject) => {
        timeout = setTimeout(() => {
          reject(Object.assign(new Error('请求超时，结果未知'), {name: 'AbortError'}));
          controller?.abort();
        }, timeoutMs);
      })]);
    } finally {
      if (timeout !== null) clearTimeout(timeout);
    }
  }

  async function send(action, extra = {}) {
    const renewal = action === 'renew';
    const requestedSession = session;
    if (!device || (renewal ? renewing : (busy && action !== 'stop'))) return;
    if (action === 'start' && (session || current?.session_id || current?.snapshot?.active)) return;
    if (extra.local_test === true && current?.snapshot?.supports_local_test !== true) return;
    if (['calibration_preview', 'calibration_restore'].includes(action) &&
        (!session || stale || !current?.online || !current?.device_confirmed ||
         current?.snapshot?.supports_calibration_preview !== true ||
         current.snapshot.active !== true || current.snapshot.local_test !== true ||
         (action === 'calibration_preview' && current.snapshot.mode !== 'locate'))) return;
    if (action === 'brightness' && current?.snapshot?.supports_brightness !== true) return;
    if (extra.mode === 'breath' && (!isLocal() || current?.snapshot?.supports_breath !== true)) return;
    if (action === 'mode' && isLocal() && !LOCAL_MODES.has(extra.mode)) return;
    if (renewal && localStarted()) return;
    if (action === 'stop') clearBrightness();
    const epoch = renewal ? commandEpoch : ++commandEpoch;
    const requestedDevice = device;
    if (action === 'start') localRequested = extra.local_test === true;
    if (renewal) renewing = true;
    else {
      busy = true;
      message(`正在发送：${actionName(action)}…`);
      record(`正在发送：${actionName(action)}`);
      if (current) render(current);
    }
    try {
      const body = {action, ...extra};
      if (action === 'mode' && extra.mode === 'locate' && Array.isArray(extra.targets)) {
        lastLocatedKey = extra.targets.join(',');
      } else if (action === 'start' || action === 'stop' || (action === 'mode' && extra.mode !== 'locate')) {
        lastLocatedKey = '';
      }
      if (action === 'mode' && extra.color) body.color = scaleLightColor(extra.color, brightness);
      if (action !== 'renew') body.request_id = crypto.randomUUID();
      if (action !== 'stop') body.boot_id = current?.boot_id ?? null;
      if (action !== 'start') body.session_id = session;
      const result = await post(`/quality/${encodeURIComponent(device)}/commands`, body,
                                renewal ? RENEW_TIMEOUT_MS : COMMAND_TIMEOUT_MS);
      if (disposed || requestedDevice !== device || (!renewal && epoch !== commandEpoch)) return;
      if (action === 'start') {
        session = result.session_id;
        ledObservations.clear();
        observationBoot = null;
        observationStarted = null;
        for (const select of root.querySelectorAll('#qc-led-observations select')) select.value = 'unverified';
        for (const input of root.querySelectorAll('#qc-led-observations input')) input.value = '';
        send('renew');
        for (const key of Object.keys(visual)) delete visual[key];
        for (const select of root.querySelectorAll('#qc-visual select')) select.value = 'unverified';
      }
      if (action === 'stop') { session = null; localRequested = false; pendingAckId = 0; }
      else if (!renewal && result && result.id != null) { pendingAckId = result.id; }
      // A successful renewal is routine and must not overwrite the last real
      // message; the lease line already shows that control is still held.
      if (action !== 'renew') {
        message(action === 'stop'
          ? (result.online ? '停止请求已发送，等待设备确认全灭。' : '设备当前不在线，停止结果未知；本地测试可能仍在运行，请等待设备恢复回报或现场确认。')
          : '请求已排队，等待设备回执。排队不等于灯已经亮。');
      }
      // 回执里的命令号交出去：校准要靠它认出"这一轮的灯"设备确认点亮了没有，
      // 排队成功不等于灯已经亮。
      return result;
    } catch (error) {
      if (disposed || requestedDevice !== device || (!renewal && epoch !== commandEpoch)) return;
      if (renewal && requestedSession !== session) return;
      if (!renewal && (error.name === 'AbortError' || !error.status || error.status >= 500)) {
        const uncertainty = error.name === 'AbortError' ? '请求超时' : '未收到有效响应';
        message(`${actionName(action)}${uncertainty}，结果未知；不要把通信异常当作未执行，请等待设备回执。`);
        record(`${actionName(action)}${uncertainty}：结果未知`);
        return;
      }
      if (action === 'start') localRequested = false;
      // HTTP status wins over an optional JSON/DOM error code: AbortError has
      // code=20, and gateways may return a code with their 5xx response.
      const transientRenewal = renewal && (error.name === 'AbortError' ||
        error.status >= 500 || (!error.status && !error.code));
      if (transientRenewal) noteLinkTrouble('renew');
      if (renewal && !transientRenewal) session = null;
      const rejectedStart = renewal && current?.command?.action === 'start' &&
        current.command.status === 'rejected' && current.command.session_id === requestedSession;
      const reason = transientRenewal
        ? `续租暂时未收到确认，正在重试原会话；超过${CONTROL_LEASE_S}秒设备仍会安全停止。`
        : rejectedStart
        ? '设备拒绝开始质检；请检查钢琴 USB 连接。具体拒绝原因尚未上报，不是重复点开始就能恢复。'
        : {no_session: '控制会话已结束，请重新开始质检',
        lease_expired: '控制租约已过期，请重新开始质检',
        controller_busy: '另一页面正在控制这台设备',
        device_offline: '设备当前离线，等待通信恢复'}[error.code] || error.message;
      message(reason);
      record(`${actionName(action)}失败：${reason}`);
    } finally {
      if (renewal) renewing = false;
      else if (epoch === commandEpoch) busy = false;
      if (!disposed && current) render(current);
      if (!renewal && epoch === commandEpoch) scheduleBrightness();
    }
  }

  function renew() {
    if (disposed || !session || (localStarted()) || document.visibilityState !== 'visible') return;
    if (current && current.session_id && current.session_id !== session) return;
    send('renew');
  }

  function connect(id) {
    clearBrightness();
    source?.close();
    clearInterval(timer);
    timer = null;
    source = null;
    device = id;
    commandEpoch++;
    busy = false;
    pendingAckId = 0;
    localRequested = false;
    current = null;
    calibration.updateDevicePreview(null);
    freePlay?.stale();
    session = null;
    stale = false;
    if (!id) {
      message('没有可用的已绑定设备。绑定设备并烧录支持质检的固件后才能开始。');
      return;
    }
    // 换设备之后上一台琴的指派就不作数了；清掉显示，读曲库由人点，
    // 不在连接路径上多压一次网络往返。
    practice.reset();
    source = new EventSource(`/music/v1/quality/${encodeURIComponent(id)}/events`);
    source.onmessage = event => {
      if (disposed) return;
      stale = false;
      render(JSON.parse(event.data));
    };
    source.onerror = () => {
      if (disposed) return;
      // The server rotates long streams, so a reconnect is routine; either way
      // the state on screen is now history and must stop claiming to be live.
      stale = true;
      if (current) render(current);
      message(isLocal() ? '状态连接中断，正在重连；本地测试可能仍在运行，停止状态未知。'
        : source?.readyState === 0 ? '状态连接正在重连，设备状态暂时未知。'
        : '状态连接中断；普通远程测试未续租时由设备租约停止，实际状态待设备回报。');
    };
    source.addEventListener('signed_out', () => {
      source?.close();
      clearInterval(timer);
      timer = null;
      session = null;
      message('登录已失效，请重新登录。');
    });
    timer = setInterval(renew, RENEW_MS);
  }

  async function devices() {
    const result = await client.request('/quality/devices');
    if (disposed) return;
    $('qc-device').replaceChildren();
    for (const state of result.items) {
      const option = document.createElement('option');
      option.value = state.device_id;
      option.textContent = state.device_id;
      $('qc-device').append(option);
    }
    if (!result.items.length) {
      const option = document.createElement('option');
      option.value = '';
      option.textContent = '没有已绑定设备';
      $('qc-device').append(option);
    }
    $('qc-bind').hidden = !result.unbound.length;
    $('qc-bind-list').replaceChildren();
    for (const seen of result.unbound) {
      button(`绑定 ${seen.device_id}`, async () => {
        try {
          await post('/quality/bindings', {device_id: seen.device_id});
          message(`已绑定 ${seen.device_id}。`);
          await devices();
        } catch (error) { message(error.message); }
      }, $('qc-bind-list'));
    }
    connect(result.items[0]?.device_id || '');
  }

  function download(result) {
    const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], {type: 'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = `piano-quality-${result.id}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  $('qc-device').onchange = async event => {
    const nextDevice = event.target.value;
    if (nextDevice === device) return;
    if (session) {
      await send('stop');
      if (session) {
        event.target.value = device;
        return;
      }
    }
    connect(nextDevice);
  };
  if (typeof document.createElement === 'function' && typeof root.prepend === 'function') {
    const saveHost = $('qc-calibrate-save-host');
    const panel = document.createElement('div');
    panel.className = 'qc-calibrate-write-box';
    panel.innerHTML = `<div class="qc-write-head"><div><h3>保存到设备固件（NVS 持久化）</h3><p>上方 4cm 视差基准与逐键微调会自动同步到这里的参数；只有提交且设备回报执行成功，才算持久化保存。</p></div><button id="qc-calibrate" class="primary" type="button">提交校准并等待设备确认</button></div>
      <p id="qc-calibrate-support" role="status"></p>
      <p id="qc-calibrate-save" role="status">预览 / 保存 / 重启：还没有在设备上预览过这一份草稿。</p>
      <details class="qc-raw-cal-details"><summary>查看 / 手动编辑底层固件参数（anchors[3] / width / 88键 offsets）</summary>
      <div class="qc-raw-cal-grid">
        <label>A0 中心 <input id="qc-anchor-a" type="number" min="0" max="175" step="0.1" value="175" aria-label="A0 LED中心"></label>
        <label>C4 中心 <input id="qc-anchor-c4" type="number" min="0" max="175" step="0.1" value="95" aria-label="C4 LED中心"></label>
        <label>C8 中心 <input id="qc-anchor-c8" type="number" min="0" max="175" step="0.1" value="0" aria-label="C8 LED中心"></label>
        <label>灯宽 <select id="qc-width" aria-label="单键灯数"><option value="4">4灯</option><option value="3">3灯</option></select></label>
        <label class="qc-raw-cal-wide">88 键 offsets 明细（LED 单位，逗号分隔）<input id="qc-offsets" aria-label="88键LED微调偏移" placeholder="88个偏移；空白为全0"></label>
      </div></details>`;
    if (saveHost) saveHost.append(panel);
    else root.append(panel);
    // 这台琴支不支持保存校准，要在人动手之前就说。以前只有点了提交才告诉他
    // "旧固件不会应用"——88 个数字白填一遍。
    stripPanel = panel;
    panel.querySelector('#qc-calibrate').onclick = async () => {
      const read = id => panel.querySelector('#'+id).value;
      if (!session || !current?.snapshot?.supports_calibration) {
        message('需要先开始会话，且固件支持校准持久化；旧固件不会应用。'); return;
      }
      const offsets = read('qc-offsets').trim() ? read('qc-offsets').split(',').map(Number) : Array(88).fill(0);
      if (offsets.length !== 88 || offsets.some(n => !Number.isFinite(n))) { message('请输入88个有效偏移。'); return; }
      // 保存这一步也走同一个台阶状态机：排队 ≠ 已保存，只有设备回报 executed 才算。
      const result = await send('calibrate', {calibration: {anchors: ['qc-anchor-a','qc-anchor-c4','qc-anchor-c8'].map(id => Number(read(id))), offsets, width: Number(read('qc-width'))}});
      const boot = current?.boot_id ?? null;
      if (result && result.id != null) {
        calibrationSave.request('calibrate', {id: result.id, bootId: boot, identity: deviceIdentity(boot)});
        message(`保存请求 #${result.id} 已排队：等设备回执才算已保存（排队不等于写进 NVS）。`);
      } else {
        calibrationSave.failed('calibrate', '没拿到命令号（被拒、超时或没发出去）');
      }
    };
  }
  $('qc-start').onclick = () => send('start');
  $('qc-local-start').onclick = () => send('start', {local_test: true});
  $('qc-stop').onclick = () => send('stop');
  $('qc-save').onclick = async () => {
    if (!device) return;
    try {
      const result = await post(`/quality/${encodeURIComponent(device)}/reports`, {visual_checks: visual,
        led_observations: [...ledObservations.values()],
        observed_boot_id: observationBoot, observed_session_started: observationStarted});
      download(result);
      message('结果已保存。未验证项保留，不判定整机通过。');
    } catch (error) { message(error.message); }
  };
  $('qc-reports').onclick = async () => {
    try {
      const result = await client.request('/quality/reports');
      $('qc-history').replaceChildren();
      for (const item of result.items) {
        button(`${new Date(item.created * 1000).toLocaleString()} · ${item.device_id} · 下载记录`,
          () => download(item), $('qc-history'));
      }
      if (!result.items.length) $('qc-history').textContent = '还没有保存的质检记录。';
    } catch (error) { message(error.message); }
  };
  devices().catch(error => message(error.message));

  return () => {
    disposed = true;
    clearBrightness();
    calibration.dispose();
    freePlay?.dispose();
    const leaving = device && session && !isLocal();
    source?.close();
    clearInterval(timer);
    timer = null;
    session = null;
    // Best effort only: the device's own lease is what actually guarantees darkness.
    if (leaving) {
      post(`/quality/${encodeURIComponent(device)}/commands`,
        {action: 'stop', request_id: crypto.randomUUID()}).catch(() => {});
    }
    root.replaceChildren();
  };
}
