// 灯键对位校准面板：4cm 垂直盖板视差三步联动 + 独立分层复测 + 88 键几何本地/设备预览。
//
// 面板自己不写 NVS 配置：只生成草稿、发送临时预览与校准候选回调，写入由设备侧校准模块负责。

import {EYE_TEXT, buildSolderJointCalibration,
        WHITE_KEY_COLOR_LEGEND, LOOK_JOG_CHECKPOINTS, defaultSolderSplitMidi,
        createLookJogWizard, selectWizardCheckpoint, selectWizardKey,
        jogWizard, jogWizardKeyResidual, resetWizardKeyResidual,
        setWizardGeometry, lockWizardCheckpoint} from './calibration.mjs';
import {createRetest, record as recordRetest, requiredPoints, coverage as retestCoverage,
        matrix, verdict as retestVerdict, nextPoint, reportLines, resultFromEye,
        noteDescribe} from './calibration-retest.mjs';
import {allocateLightPixels} from './light-calibration.mjs';
import {nominalCentres} from './free-play.mjs';

const BLACK_SEMIS = new Set([1, 3, 6, 8, 10]);
const NOTE_LABELS = ['C', 'C♯', 'D', 'D♯', 'E', 'F', 'F♯', 'G', 'G♯', 'A', 'A♯', 'B'];
const shortNote = midi => `${NOTE_LABELS[midi % 12]}${Math.floor(midi / 12) - 1}`;

export function createCalibrationPanel({container, locate, noteName, sendCalibration,
                                       saveState = null, onCandidate = null,
                                       document: doc = document}) {
  let previewState = null, previewLive = false, previewReady = false, previewBusy = false;
  let previewSlotBusy = false;
  let previewRequest = null, previewGeneration = 0, previewIdentity = null;
  let previewBoot = null;              // 设备本次启动的编号，用来判"重启后"
  let previewDeviceIdentity = null;    // 保存台阶的身份：设备 + 本次启动（不含会话）
  let refreshDevicePreview = () => {};
  let resetPreviewStatus = () => {};
  let draftNode = null;          // 本地草稿输入框（在 mountLocalPreview 里建）
  let renderDraft = () => {};    // 重画本地几何预览
  let requestPreview = null;     // 把草稿发到设备做临时预览（在 mountLocalPreview 里建）
  let canSendPreview = () => false;
  let retest = null;             // 独立新一轮复测
  let retestQueued = null;       // 复测当前点着的键
  let retestPendingId = null;    // 复测这一轮点灯命令号
  let retestLit = false;         // 设备确认复测这一轮的灯亮了没有
  let retestAnswered = false;    // 复测这一轮是否已经答过（等下一轮）
  let wizard = null;             // 软硬人三方联动「看灯-微移-踏板锁定」向导状态
  let wizardBaseline = null;     // 向导模式下的琴键与踏板边沿基线
  let wizardInputMode = 'wizard';// 'wizard'（8点全局建模）| 'perkey'（单键点选精调）
  let wizardAutoLocateKey = true;// 点击/弹奏单键时联动点亮该键
  let renderVisualDiagram = () => {};
  let centerPerKeyOnShow = () => {};
  let syncPerKeyToDevice = () => {};
  let syncWizardToDevice = () => {};
  let ensureWizard = () => null;
  let directionCheckbox = null;  // 与折叠预览里的方向复选框同步
  let canLocateDevice = false;
  let canWizardAutoStart = false;
  let deviceGated = false;
  let previewQueuedAction = null;
  const locateControls = [];
  const wizardControls = [];

  function button(text, onClick) {
    const node = doc.createElement('button');
    node.textContent = text;
    node.addEventListener('click', onClick);
    return node;
  }

  function round4(value) {
    return Math.round(value * 10000) / 10000;
  }

  const card = doc.createElement('div');
  card.className = 'qc-calibrate';
  const title = doc.createElement('h3');
  title.textContent = '灯键对位校准（测量）';

  // ---- 独立新一轮复测 ----
  const retestCard = doc.createElement('div');
  retestCard.className = 'qc-calibrate-retest';
  const retestTitle = doc.createElement('h4');
  retestTitle.textContent = '独立新一轮复测（低/中/高音区 × 黑/白键）';
  const retestHelp = doc.createElement('p');
  retestHelp.textContent = '上一轮的样本只能给拟合候选，校准效果要靠独立新一轮实测。' +
    '这一轮只走有界的必测点（默认 6~11 个，不必机械测完 88 键）：每区黑白各一个、两端 A0/C8、' +
    '以及已知接点两侧。看不清记"未确认"，既不算通过也不算未测；要 88 键逐键验收得把剩下的都测完。';
  const retestPrompt = doc.createElement('p');
  retestPrompt.className = 'qc-calibrate-retest-prompt';
  retestPrompt.textContent = '尚未开始复测。';
  const retestRow = doc.createElement('div');
  retestRow.className = 'qc-modes';
  const retestStartBtn = button('开始新一轮复测', () => retestStart());
  const retestCentreBtn = button('居中', () => retestAnswer('centre'));
  const retestLeftBtn = button('偏左', () => retestAnswer('left'));
  const retestRightBtn = button('偏右', () => retestAnswer('right'));
  const retestClearBtn = button('看不清', () => retestAnswer('unclear'));
  const retestNextBtn = button('测下一个点', () => retestAsk());
  const retestVerdictBtn = button('出复测结论', () => retestFinish());
  retestRow.append(retestStartBtn, retestCentreBtn, retestLeftBtn, retestRightBtn,
                   retestClearBtn, retestNextBtn, retestVerdictBtn);
  const retestStatus = doc.createElement('p');
  retestStatus.setAttribute('role', 'status');
  retestStatus.textContent = '';
  const retestResult = doc.createElement('pre');
  retestResult.className = 'qc-calibrate-retest-result';
  retestResult.textContent = '';
  retestCard.append(retestTitle, retestHelp, retestPrompt, retestRow, retestStatus, retestResult);

  // ---- 预览/保存/重启 四个台阶：只有真实回执才往前推 ----
  const saveLine = doc.createElement('p');
  saveLine.className = 'qc-calibrate-save';
  saveLine.setAttribute('role', 'status');
  saveLine.textContent = '';

  const visualCard = mountVisualCalibrationWorkbench();
  card.append(title, visualCard, retestCard, saveLine);
  container.append(card);
  mountLocalPreview();
  renderSaveLine();

  // 草稿计算始终只在浏览器；设备临时预览必须另点按钮，不写NVS。
  function mountVisualCalibrationWorkbench() {
    const svgEl = (tag, attrs = {}, text = '') => {
      const node = typeof doc.createElementNS === 'function'
        ? doc.createElementNS('http://www.w3.org/2000/svg', tag)
        : doc.createElement(tag);
      for (const [k, v] of Object.entries(attrs)) {
        if (typeof node.setAttribute === 'function') node.setAttribute(k, String(v));
      }
      if (text) node.textContent = text;
      return node;
    };

    const visualCard = doc.createElement('div');
    visualCard.className = 'qc-calibrate-visual';
    const vTitle = doc.createElement('h4');
    vTitle.textContent = '🎹 4cm 盖板视差 · 四项全局拟合 + 88 键逐颗微调';
    const vIntro = doc.createElement('p');
    vIntro.className = 'qc-visual-steps-hint';
    vIntro.textContent = '第一步：坐正 C4 用 8 个基准点解出斜视视差、1m 焊点与黑键纵深（弹邻键移灯 + 踩延音锁点）  ｜  第二步：在下方点选或弹奏任意琴键，单独微调 ±0.25 颗灯';

    const stage = doc.createElement('div');
    stage.className = 'qc-visual-stage';
    const svg = svgEl('svg', {viewBox: '0 0 860 300', class: 'qc-visual-svg', role: 'img',
                              'aria-label': '4cm垂直盖板灯带与琴键视差及逐键微调实时图解'});
    stage.append(svg);

    const cpBar = doc.createElement('div');
    cpBar.className = 'qc-checkpoint-bar';
    const cpButtons = LOOK_JOG_CHECKPOINTS.map((cp, idx) => {
      const pill = button(`${cp.badge} ${cp.name.split(' ')[0]}`, () => {
        wizardInputMode = 'wizard';
        if (!wizard) wizard = createLookJogWizard({highFirst: true});
        selectWizardCheckpoint(wizard, idx);
        wizardBaseline = null;
        syncWizardToDevice();
        renderVisualDiagram();
      });
      pill.className = 'qc-checkpoint-pill';
      cpBar.append(pill);
      return pill;
    });

    const vControlRow = doc.createElement('div');
    vControlRow.className = 'qc-modes';
    const startWizBtn = button('🚀 开始联动', () => {
      if (retest && retestQueued !== null) {
        vStatus.textContent = '复测正在进行（或还没出复测结论）：先让它结束，再开联动。';
        return;
      }
      wizardInputMode = 'wizard';
      const prevWidth = wizard?.width || 3;
      const prevHighFirst = wizard?.highFirst ?? true;
      wizard = createLookJogWizard({highFirst: prevHighFirst, width: prevWidth});
      wizardBaseline = null;
      syncWizardToDevice();
      renderVisualDiagram();
    });
    const jogLeftHalfBtn = button('◀ -0.5', () => wizardJog('left', 0.5));
    const jogLeftQuarterBtn = button('◀ -0.25', () => wizardJog('left', 0.25));
    const jogRightQuarterBtn = button('+0.25 ▶', () => wizardJog('right', 0.25));
    const jogRightHalfBtn = button('+0.5 ▶', () => wizardJog('right', 0.5));
    const lockCpBtn = button('🦶 锁定下一点 ✓', () => wizardLock());
    const applyFourTermBtn = button('✨ 写入预览', () => {
      if (!wizard) wizard = createLookJogWizard({highFirst: true});
      syncWizardToDevice(true);
      renderVisualDiagram();
    });
    vControlRow.append(startWizBtn, jogLeftHalfBtn, jogLeftQuarterBtn,
                       jogRightQuarterBtn, jogRightHalfBtn, lockCpBtn, applyFourTermBtn);
    wizardControls.push(...cpButtons, startWizBtn, jogLeftHalfBtn, jogLeftQuarterBtn,
                        jogRightQuarterBtn, jogRightHalfBtn, lockCpBtn, applyFourTermBtn);
    locateControls.push(retestStartBtn, retestNextBtn);

    const vStatus = doc.createElement('p');
    vStatus.className = 'qc-calibrate-visual-status';
    vStatus.setAttribute('role', 'status');

    // ---- 第二步：点哪调哪 · 88 键逐键独立微调工作台 (residuals[midi]) ----
    const perKeyPanel = doc.createElement('div');
    perKeyPanel.className = 'qc-perkey-panel';

    const perKeyHead = doc.createElement('div');
    perKeyHead.className = 'qc-perkey-head';
    const perKeyTitle = doc.createElement('h5');
    perKeyTitle.textContent = '🎯 第二步：逐键独立微调（点下方任意琴键，或切“单键精调”后直接在真琴上按键）';
    const perKeyToolbar = doc.createElement('div');
    perKeyToolbar.className = 'qc-perkey-meta-controls';

    const modeWizardBtn = button('模式：8点联动', () => {
      wizardInputMode = 'wizard';
      wizardBaseline = null;
      const wiz = ensureWizard();
      const cps = wiz.checkpoints || LOOK_JOG_CHECKPOINTS;
      const cp = cps[wiz.stepIndex] || cps[0];
      syncWizardToDevice();
      renderVisualDiagram();
      vStatus.textContent = `已切换「8点基准联动」：当前 ${cp.badge} ${cp.name}，弹左右邻键微调，踩延音踏板锁点。`;
    });
    const modePerKeyBtn = button('模式：弹/点单键精调', () => {
      wizardInputMode = 'perkey';
      wizardBaseline = null;
      const wiz = ensureWizard();
      const midi = wiz.selectedKey || 60;
      syncPerKeyToDevice(midi, true, false);
      renderVisualDiagram();
    });

    const widthSelect = doc.createElement('select');
    widthSelect.setAttribute('aria-label', '单键灯宽');
    for (const [val, txt] of [['3', '3 灯/键（紧凑）'], ['4', '4 灯/键（宽亮）']]) {
      const opt = doc.createElement('option');
      opt.value = val;
      opt.textContent = txt;
      widthSelect.append(opt);
    }
    const dirSelect = doc.createElement('select');
    dirSelect.setAttribute('aria-label', '灯带进线方向');
    for (const [val, txt] of [['high', '高音端进线 (C8=0 → A0=175)'], ['low', '低音端进线 (A0=0 → C8=175)']]) {
      const opt = doc.createElement('option');
      opt.value = val;
      opt.textContent = txt;
      dirSelect.append(opt);
    }
    ensureWizard = () => {
      if (!wizard) {
        wizard = createLookJogWizard({
          highFirst: dirSelect.value !== 'low',
          width: Number(widthSelect.value) === 4 ? 4 : 3,
        });
      }
      return wizard;
    };
    widthSelect.onchange = () => {
      const wiz = ensureWizard();
      setWizardGeometry(wiz, {width: Number(widthSelect.value)});
      syncPerKeyToDevice(wiz.selectedKey || 60, false, true);
      renderVisualDiagram();
    };
    dirSelect.onchange = () => {
      const wiz = ensureWizard();
      const high = dirSelect.value !== 'low';
      if (directionCheckbox) directionCheckbox.checked = high;
      setWizardGeometry(wiz, {highFirst: high});
      syncPerKeyToDevice(wiz.selectedKey || 60, false, true);
      renderVisualDiagram();
    };

    perKeyToolbar.append(modeWizardBtn, modePerKeyBtn, widthSelect, dirSelect);
    perKeyHead.append(perKeyTitle, perKeyToolbar);

    const perKeyScroll = doc.createElement('div');
    perKeyScroll.className = 'qc-key-scroll qc-perkey-scroll';
    const perKeyStrip = doc.createElement('div');
    perKeyStrip.className = 'qc-keys qc-perkey-keys';
    const perKeyButtons = [];
    const perKeyFraction = new Map();
    let whiteCounter = 0;
    for (let midi = 21; midi <= 108; midi++) {
      const isBlack = BLACK_SEMIS.has(midi % 12);
      const leftPct = (isBlack ? whiteCounter - 0.31 : whiteCounter++) / 52 * 100;
      const widthPct = (isBlack ? 0.62 : 1) / 52 * 100;
      perKeyFraction.set(midi, (leftPct + widthPct / 2) / 100);
      const keyBtn = button(midi % 12 === 0 || midi === 21 || midi === 108 ? shortNote(midi) : '', () => {
        wizardInputMode = 'perkey';
        wizardBaseline = null;
        const hadWiz = Boolean(wizard);
        ensureWizard();
        selectWizardKey(wizard, midi);
        syncPerKeyToDevice(midi, true, !hadWiz);
        renderVisualDiagram();
      });
      keyBtn.type = 'button';
      keyBtn.className = `qc-key qc-perkey-btn${isBlack ? ' black' : ''}`;
      keyBtn.setAttribute('style', `left:${leftPct}%;width:${widthPct}%`);
      keyBtn.setAttribute('aria-label', `单键微调 ${noteName ? noteName(midi) : shortNote(midi)} MIDI ${midi}`);
      perKeyStrip.append(keyBtn);
      perKeyButtons.push({midi, isBlack, node: keyBtn});
    }
    perKeyScroll.append(perKeyStrip);
    let lastCenteredMidi = null;
    function centerPerKeyStrip(midi) {
      const frac = perKeyFraction.get(midi);
      const viewW = perKeyScroll.clientWidth || 0;
      const totalW = perKeyStrip.scrollWidth || perKeyScroll.scrollWidth || 0;
      if (!frac || viewW <= 0 || totalW <= viewW) return;
      lastCenteredMidi = midi;
      perKeyScroll.scrollLeft = Math.max(0, Math.min(totalW - viewW, Math.round(frac * totalW - viewW / 2)));
    }
    centerPerKeyOnShow = () => {
      lastCenteredMidi = null;
      renderVisualDiagram();
    };

    const perKeyInfo = doc.createElement('p');
    perKeyInfo.className = 'qc-perkey-info';
    perKeyInfo.setAttribute('role', 'status');

    const perKeyControls = doc.createElement('div');
    perKeyControls.className = 'qc-modes qc-perkey-controls';
    const nudgeSingle = (side, step) => {
      wizardInputMode = 'perkey';
      const wiz = ensureWizard();
      const midi = wiz.selectedKey || 60;
      jogWizardKeyResidual(wiz, midi, side, step);
      syncPerKeyToDevice(midi, true, true);
      renderVisualDiagram();
    };
    const pkLightBtn = button('💡 点亮此键对比', () => {
      wizardInputMode = 'perkey';
      const wiz = ensureWizard();
      const midi = wiz.selectedKey || 60;
      syncPerKeyToDevice(midi, true, false);
      renderVisualDiagram();
    });
    const pkLeftHalfBtn = button('◀ -0.5 颗灯', () => nudgeSingle('left', 0.5));
    const pkLeftQuarterBtn = button('◀ -0.25 颗灯', () => nudgeSingle('left', 0.25));
    const pkRightQuarterBtn = button('+0.25 颗灯 ▶', () => nudgeSingle('right', 0.25));
    const pkRightHalfBtn = button('+0.5 颗灯 ▶', () => nudgeSingle('right', 0.5));
    const pkResetKeyBtn = button('↺ 归零此键微调', () => {
      const wiz = ensureWizard();
      const midi = wiz.selectedKey || 60;
      resetWizardKeyResidual(wiz, midi);
      syncPerKeyToDevice(midi, true, true);
      renderVisualDiagram();
    });
    const pkResetAllBtn = button('清空全部单键微调', () => {
      const wiz = ensureWizard();
      resetWizardKeyResidual(wiz, null);
      syncPerKeyToDevice(wiz.selectedKey || 60, false, true);
      renderVisualDiagram();
    });
    perKeyControls.append(pkLightBtn, pkLeftHalfBtn, pkLeftQuarterBtn, pkRightQuarterBtn, pkRightHalfBtn, pkResetKeyBtn, pkResetAllBtn);
    wizardControls.push(pkLightBtn);
    perKeyPanel.append(perKeyHead, perKeyScroll, perKeyInfo, perKeyControls);

    // 八度微光刻度 + 相邻白键分色防串键图例（浅色清爽图例）
    const legendHeader = doc.createElement('p');
    legendHeader.className = 'qc-legend-title';
    legendHeader.textContent = '🎨 相邻键防看串色图例（4cm 垂直盖板 + C/F 微光八度刻度）';
    const legendGrid = doc.createElement('div');
    legendGrid.className = 'qc-color-legend';
    const shortLabels = ['C / F (带刻度)', 'D (白2)', 'G (白3)', 'A (白4)', 'E / B (组尾)', '黑键 (♯/♭)'];
    WHITE_KEY_COLOR_LEGEND.forEach((item, idx) => {
      const cell = doc.createElement('div');
      cell.className = 'qc-color-swatch';
      const dot = doc.createElement('span');
      dot.className = 'qc-color-dot';
      if (typeof dot.setAttribute === 'function') dot.setAttribute('style', `background:${item.hex};color:${item.hex}`);
      const labelNode = doc.createElement('span');
      labelNode.textContent = shortLabels[idx] || item.group;
      cell.append(dot, labelNode);
      legendGrid.append(cell);
    });

    function publishDraftToHost(targetMidi) {
      if (!wizard || !wizard.draft) return null;
      const cleanDraft = {
        anchors: wizard.draft.anchors,
        width: wizard.draft.width,
        offsets: wizard.draft.offsets,
      };
      if (draftNode) {
        draftNode.value = JSON.stringify(cleanDraft);
        renderDraft();
      }
      if (typeof onCandidate === 'function') {
        onCandidate(cleanDraft, {
          fourTerm: true,
          checkpoint: targetMidi,
          solderJumpLeds: wizard.draft.fourTermMeta?.solderJumpLeds ?? 0,
          blackDepthBeta: wizard.draft.fourTermMeta?.blackDepthBeta ?? 0,
          residualCount: Object.keys(wizard.residuals || {}).length,
        });
      }
      return cleanDraft;
    }

    syncPerKeyToDevice = (midi, shouldLocate = true, draftChanged = true) => {
      if (!wizard || !wizard.draft) return;
      const cleanDraft = publishDraftToHost(midi);
      if (!cleanDraft) return;
      if (retest && retestQueued !== null) {
        vStatus.textContent = '复测正在进行（或还没出复测结论）：草稿已更新，待复测结束后再点亮灯带。';
        return;
      }
      if (deviceGated && !canWizardAutoStart) return;
      if (shouldLocate && wizardAutoLocateKey && typeof locate === 'function') {
        locate([midi], {wizard: true, calibration: cleanDraft});
      }
      if (draftChanged && typeof requestPreview === 'function') {
        requestPreview('calibration_preview');
      }
    };

    syncWizardToDevice = (announce = false) => {
      if (!wizard || !wizard.draft) return;
      if (retest && retestQueued !== null) {
        vStatus.textContent = '复测正在进行（或还没出复测结论）：先让它结束，再开联动。';
        return;
      }
      const cps = wizard.checkpoints || LOOK_JOG_CHECKPOINTS;
      const cp = cps[wizard.stepIndex] || cps[0];
      const cleanDraft = publishDraftToHost(cp.midi);
      if (!cleanDraft) return;
      if (!deviceGated || canWizardAutoStart) {
        if (typeof locate === 'function') locate([cp.midi], {wizard: true, calibration: cleanDraft});
        if (typeof requestPreview === 'function') requestPreview('calibration_preview');
      }
      if (announce) {
        vStatus.textContent = `已生成四项坐姿视差校准草稿（焊点阶跃 ${wizard.draft.fourTermMeta?.solderJumpLeds ?? 0} 灯 · 黑键纵深 β=${wizard.draft.fourTermMeta?.blackDepthBeta ?? 0}）并同步至写入区域。`;
      }
    };

    function wizardJog(side, stepVal = null) {
      wizardInputMode = 'wizard';
      if (!wizard) wizard = createLookJogWizard({highFirst: true});
      jogWizard(wizard, side, stepVal);
      syncWizardToDevice();
      renderVisualDiagram();
    }

    function wizardLock() {
      wizardInputMode = 'wizard';
      if (!wizard) wizard = createLookJogWizard({highFirst: true});
      const cps = wizard.checkpoints || LOOK_JOG_CHECKPOINTS;
      const prevCp = cps[wizard.stepIndex];
      const outcome = lockWizardCheckpoint(wizard);
      wizardBaseline = null;
      syncWizardToDevice(outcome.done);
      renderVisualDiagram();
      if (outcome.done && prevCp) {
        vStatus.textContent = `🎉 全部 8 个关键视差检查点已锁定！焊点阶跃 J=${wizard.draft.fourTermMeta?.solderJumpLeds ?? 0} 灯，黑键纵深 β=${wizard.draft.fourTermMeta?.blackDepthBeta ?? 0}。可在下方点任意键精调，完成后点「写入设备」保存。`;
      }
    }

    renderVisualDiagram = () => {
      const activeWiz = wizard || createLookJogWizard({highFirst: true});
      const activeCps = activeWiz.checkpoints || LOOK_JOG_CHECKPOINTS;
      const cp = activeCps[activeWiz.stepIndex] || activeCps[0];
      const focusedMidi = wizardInputMode === 'perkey' ? (activeWiz.selectedKey || cp.midi) : cp.midi;
      const meta = activeWiz.draft?.fourTermMeta || {
        solderSplitMidi: defaultSolderSplitMidi(activeWiz.highFirst),
        solderJumpLeds: 0,
        blackDepthBeta: 0,
        centres: nominalCentres(activeWiz.highFirst),
      };
      const activeCentre = meta.centres?.[focusedMidi - 21] ?? nominalCentres(activeWiz.highFirst)[focusedMidi - 21];
      const activeShift = activeWiz.shifts?.[cp.midi] ?? 0;
      const activeResidual = Number(activeWiz.residuals?.[focusedMidi] ?? 0);
      const residualKeys = Object.keys(activeWiz.residuals || {});

      widthSelect.value = String(activeWiz.width || 3);
      dirSelect.value = activeWiz.highFirst ? 'high' : 'low';
      modeWizardBtn.className = wizardInputMode === 'wizard' ? 'active-pill' : '';
      modePerKeyBtn.className = wizardInputMode === 'perkey' ? 'active-pill' : '';

      cpButtons.forEach((btn, idx) => {
        const item = activeCps[idx] || LOOK_JOG_CHECKPOINTS[idx];
        const isLocked = Boolean(activeWiz.locked?.[item.midi]);
        const isCurrent = wizardInputMode === 'wizard' && idx === activeWiz.stepIndex;
        btn.className = 'qc-checkpoint-pill' + (isCurrent ? ' active' : '') + (isLocked ? ' locked' : '');
        const shiftVal = activeWiz.shifts?.[item.midi] ?? 0;
        const shiftTag = shiftVal ? ` (${shiftVal > 0 ? '+' : ''}${round4(shiftVal)})` : '';
        btn.textContent = `${isLocked ? '✓ ' : ''}${item.badge} ${item.name.split(' ')[0]}${shiftTag}`;
      });

      const lockMap = new Map(activeCps.map(c => [c.midi, Boolean(activeWiz.locked?.[c.midi])]));
      if (focusedMidi !== lastCenteredMidi) centerPerKeyStrip(focusedMidi);
      for (const item of perKeyButtons) {
        const isSelected = item.midi === focusedMidi;
        const hasResidual = Math.abs(Number(activeWiz.residuals?.[item.midi] ?? 0)) > 1e-6;
        const isCpLocked = lockMap.get(item.midi) === true;
        item.node.className = 'qc-key qc-perkey-btn'
          + (item.isBlack ? ' black' : '')
          + (isSelected ? ' target held' : hasResidual ? ' adjusted' : isCpLocked ? ' done' : '');
        const keyCentre = meta.centres?.[item.midi - 21];
        const res = Number(activeWiz.residuals?.[item.midi] ?? 0);
        item.node.title = `${shortNote(item.midi)} (MIDI ${item.midi}) · LED #${keyCentre != null ? keyCentre.toFixed(2) : '—'}${res ? ` · 单键微调 ${res > 0 ? '+' : ''}${res}` : ''}`;
      }

      const keyDesc = `${shortNote(focusedMidi)} · 第${focusedMidi - 20}键 (${BLACK_SEMIS.has(focusedMidi % 12) ? '黑键' : '白键'})`;
      const resLabel = activeResidual ? `${activeResidual > 0 ? '+' : ''}${round4(activeResidual)} 颗灯` : '0（跟随四项基准拟合）';
      perKeyInfo.textContent = `当前单键：${keyDesc} · 计算灯心 LED #${activeCentre.toFixed(2)}（${activeWiz.width || 3}灯）· 单键微调 ${resLabel} · 已精调 ${residualKeys.length} 键`;

      vStatus.textContent = wizardInputMode === 'perkey'
        ? `单键精调中：${keyDesc} · LED #${activeCentre.toFixed(2)}（残差 ${activeResidual > 0 ? '+' : ''}${round4(activeResidual)}） · 焊点 J=${meta.solderJumpLeds} · 黑键 β=${meta.blackDepthBeta}`
        : `当前：${cp.badge} ${cp.name} · LED #${activeCentre.toFixed(1)}（微调 ${activeShift > 0 ? '+' : ''}${round4(activeShift)}） · 焊点 ${meta.solderJumpLeds} · 黑键 β=${meta.blackDepthBeta}`;

      // 重绘浅色 SVG 可视化交互图解（上层：4cm 盖板 176 灯导轨 + 正坐斜视射线 + 亮起灯珠；下层：88 键视差+逐键微调曲线）
      if (typeof svg.replaceChildren === 'function') svg.replaceChildren();
      else svg.children = [];

      const keyX = midi => 50 + ((midi - 21) / 87) * 760;
      const c4X = keyX(60);
      const splitMidi = meta.solderSplitMidi || activeWiz.solderSplitMidi || defaultSolderSplitMidi(activeWiz.highFirst);
      const solderX = keyX(splitMidi - 0.5);
      const solderLabelX = solderX > 660 ? solderX - 138 : solderX + 6;
      const ledToX = ledIdx => activeWiz.highFirst
        ? (50 + ((175 - ledIdx) / 175) * 760)
        : (50 + (ledIdx / 175) * 760);

      svg.append(
        svgEl('rect', {x: 10, y: 8, width: 840, height: 176, rx: 10, fill: '#fbfaf5', stroke: '#dde2db'}),
        svgEl('rect', {x: 10, y: 192, width: 840, height: 100, rx: 10, fill: '#fbfaf5', stroke: '#dde2db'}),
        svgEl('text', {x: 24, y: 26, fill: '#0e7490', 'font-size': 12, 'font-weight': 'bold'},
              '① 4cm 盖板灯带 ↔ 正坐 C4 视差与实际亮灯示意'),
        svgEl('rect', {x: 45, y: 42, width: 770, height: 22, rx: 5, fill: '#eff2ed', stroke: '#cbd5e1'}),
        svgEl('text', {x: 46, y: 37, fill: '#64748b', 'font-size': 10, 'font-weight': 'bold'},
              activeWiz.highFirst ? 'A0 (LED 175)' : 'A0 (LED 0)'),
        svgEl('text', {x: 750, y: 37, fill: '#64748b', 'font-size': 10, 'font-weight': 'bold'},
              activeWiz.highFirst ? 'C8 (LED 0)' : 'C8 (LED 175)'),
        svgEl('line', {x1: solderX, y1: 36, x2: solderX, y2: 68, stroke: '#d97706', 'stroke-width': 2, 'stroke-dasharray': '3,2'}),
        svgEl('text', {x: solderLabelX, y: 37, fill: '#b45309', 'font-size': 10, 'font-weight': 'bold'},
              `⚡ 1m 焊点 (${shortNote(splitMidi - 1)}/${shortNote(splitMidi)} · LED#144)`)
      );

      for (let m = 21; m <= 108; m++) {
        const pc = m % 12;
        if (pc === 0 || pc === 5) {
          svg.append(svgEl('circle', {cx: keyX(m), cy: 53, r: 2, fill: '#0891b2', opacity: 0.4}));
        }
      }

      // 实时渲染当前选中键所点亮的 3/4 颗真实 LED 灯珠
      try {
        const alloc = allocateLightPixels(activeWiz.draft, [focusedMidi], activeWiz.highFirst);
        alloc.pixels.forEach((litNote, led) => {
          if (litNote === focusedMidi) {
            svg.append(svgEl('rect', {
              x: ledToX(led) - 2, y: 45, width: 4, height: 16, rx: 1.5,
              fill: '#06b6d4', stroke: '#0e7490', 'stroke-width': 0.8,
            }));
          }
        });
      } catch {}

      svg.append(
        svgEl('line', {x1: 32, y1: 62, x2: 32, y2: 112, stroke: '#94a3b8', 'stroke-width': 1.5, 'stroke-dasharray': '2,2'}),
        svgEl('text', {x: 14, y: 90, fill: '#64748b', 'font-size': 10}, '4cm')
      );

      const spotX = Math.max(50, Math.min(810, ledToX(activeCentre)));
      const badgeW = 246;
      const badgeX = Math.max(48, Math.min(812 - badgeW, spotX - badgeW / 2));
      svg.append(
        svgEl('line', {x1: c4X, y1: 144, x2: spotX, y2: 53, stroke: '#0284c7', 'stroke-width': 1.8, 'stroke-dasharray': '4,3'}),
        svgEl('circle', {cx: spotX, cy: 53, r: 7, fill: '#06b6d4', stroke: '#0e7490', 'stroke-width': 2}),
        svgEl('circle', {cx: c4X, cy: 173, r: 5, fill: '#0284c7'}),
        svgEl('text', {x: c4X + 10, y: 177, fill: '#192b37', 'font-size': 10, 'font-weight': 'bold'}, '👁️ 正坐 C4')
      );

      // 绘制检查点及已单键微调的键帽标记
      const cpMidis = new Set(activeCps.map(c => c.midi));
      const drawKeys = [...activeCps.map(c => ({midi: c.midi, label: c.name.split(' ')[0], black: c.kind === 'black_depth' || BLACK_SEMIS.has(c.midi % 12)}))];
      if (!cpMidis.has(focusedMidi)) {
        drawKeys.push({midi: focusedMidi, label: shortNote(focusedMidi), black: BLACK_SEMIS.has(focusedMidi % 12)});
      }
      for (const item of drawKeys) {
        const x = keyX(item.midi);
        const isCurrent = item.midi === focusedMidi;
        const isLocked = Boolean(activeWiz.locked?.[item.midi]);
        const hasResidual = Math.abs(Number(activeWiz.residuals?.[item.midi] ?? 0)) > 1e-6;
        const labelX = item.midi === splitMidi - 1 ? x - 18 : item.midi === splitMidi ? x + 2 : x - 8;
        svg.append(
          svgEl('rect', {
            x: x - 6, y: 110, width: 12, height: item.black ? 22 : 34, rx: 3,
            fill: isCurrent ? '#0ea5e9' : hasResidual ? '#f59e0b' : isLocked ? '#10b981' : (item.black ? '#334155' : '#ffffff'),
            stroke: isCurrent ? '#0369a1' : '#94a3b8',
          }),
          svgEl('text', {x: labelX, y: 158, fill: isCurrent ? '#0369a1' : '#64748b', 'font-size': 10, 'font-weight': isCurrent ? 'bold' : 'normal'},
                item.label)
        );
      }

      svg.append(
        svgEl('rect', {x: badgeX, y: 70, width: badgeW, height: 22, rx: 6, fill: '#ffffff', stroke: '#7dd3fc'}),
        svgEl('text', {x: badgeX + 10, y: 85, fill: '#0f172a', 'font-size': 10.5, 'font-weight': 'bold'},
              `${shortNote(focusedMidi)} · 中心 #${activeCentre.toFixed(2)}${activeResidual ? ` (${activeResidual > 0 ? '+' : ''}${round4(activeResidual)})` : ''} · 🦶锁定`)
      );

      svg.append(
        svgEl('text', {x: 24, y: 212, fill: '#0e7490', 'font-size': 12, 'font-weight': 'bold'},
              '② 88 键视差 + 单键微调补偿曲线'),
        svgEl('line', {x1: 50, y1: 248, x2: 810, y2: 248, stroke: '#cbd5e1', 'stroke-width': 1, 'stroke-dasharray': '3,3'}),
        svgEl('text', {x: 18, y: 252, fill: '#64748b', 'font-size': 10}, '0灯')
      );

      const nom = nominalCentres(activeWiz.highFirst);
      const pts = [];
      for (let i = 0; i < 88; i++) {
        const midi = i + 21;
        const deltaLed = (meta.centres?.[i] ?? nom[i]) - nom[i];
        const px = keyX(midi);
        const py = Math.max(218, Math.min(282, 248 - deltaLed * 12));
        pts.push(`${px.toFixed(1)},${py.toFixed(1)}`);
      }
      svg.append(svgEl('polyline', {
        fill: 'none', stroke: '#059669', 'stroke-width': 2.2, points: pts.join(' '),
      }));

      for (const item of activeCps) {
        const idx = item.midi - 21;
        const deltaLed = (meta.centres?.[idx] ?? nom[idx]) - nom[idx];
        const px = keyX(item.midi);
        const py = Math.max(218, Math.min(282, 248 - deltaLed * 12));
        svg.append(svgEl('circle', {
          cx: px, cy: py, r: item.midi === focusedMidi ? 5 : 3.5,
          fill: item.midi === focusedMidi ? '#d97706' : '#0284c7',
        }));
      }
      for (const mStr of residualKeys) {
        const m = Number(mStr);
        const idx = m - 21;
        if (idx < 0 || idx >= 88) continue;
        const deltaLed = (meta.centres?.[idx] ?? nom[idx]) - nom[idx];
        const px = keyX(m);
        const py = Math.max(218, Math.min(282, 248 - deltaLed * 12));
        svg.append(svgEl('circle', {
          cx: px, cy: py, r: m === focusedMidi ? 5.5 : 4,
          fill: '#f59e0b', stroke: '#ffffff', 'stroke-width': 1.2,
        }));
      }
    };

    visualCard.append(vTitle, vIntro, stage, cpBar, vControlRow, vStatus, perKeyPanel, legendHeader, legendGrid);
    renderVisualDiagram();
    return visualCard;
  }

  function mountLocalPreview() {
    const section = doc.createElement('details');
    const heading = doc.createElement('summary');
    heading.textContent = '校准草稿：浏览器几何预览 / 设备临时预览（不保存）';
    const help = doc.createElement('p');
    help.textContent = '默认预览未校准动态 3/4 灯。填写现有 anchors/offsets/width JSON 可预览旧校准；' +
      'offset 单位为灯珠中心间距。此处不是设备当前配置；不会模拟未知安装尺寸或视差。';
    const draft = doc.createElement('textarea');
    draft.className = 'wide';
    draft.value = '';
    draft.setAttribute('aria-label', '校准 JSON 草稿（留空使用未校准几何）');
    const notes = doc.createElement('input'); notes.value = '60,61,64';
    notes.setAttribute('aria-label', '预览 MIDI 键（逗号分隔）');
    const direction = doc.createElement('input'); direction.type = 'checkbox'; direction.checked = true;
    direction.setAttribute('aria-label', '高音端优先（仅未校准）');
    directionCheckbox = direction;
    const selected = doc.createElement('input'); selected.type = 'number'; selected.value = '60';
    selected.setAttribute('aria-label', '微调 MIDI 键');
    const delta = doc.createElement('input'); delta.type = 'number'; delta.step = '0.1'; delta.value = '0';
    delta.setAttribute('aria-label', '在原 offset 上增加灯珠偏移');
    const output = doc.createElement('p'); output.setAttribute('role', 'status');
    const strip = doc.createElement('div');
    strip.style && (strip.style.cssText = 'display:flex;gap:1px;overflow:auto;min-height:28px');
    const render = () => {
      try {
        const config = draft.value.trim() ? JSON.parse(draft.value) : null;
        const held = notes.value.split(',').map(n => Number(n.trim()));
        const result = allocateLightPixels(config, held, direction.checked);
        strip.textContent = '';
        result.pixels.forEach((note, led) => {
          const pixel = doc.createElement('span');
          pixel.textContent = note === null ? '·' : '|';
          pixel.title = `LED ${led}: ${note ?? '未点亮'}`;
          if (pixel.style) pixel.style.cssText = `flex:0 0 5px;background:${note === null ? '#e2e8f0' : '#0e7490'};color:${note === null ? '#64748b' : '#ffffff'}`;
          strip.append(pixel);
        });
        output.textContent = '本地预览（非设备回执）：' + Object.entries(result.counts).map(([n,c]) => `${n}: ${c} 灯`).join(' / ') +
          (result.unrepresented.length ? `；未能显示：${result.unrepresented.join(',')}` : '');
      } catch (error) { output.textContent = '草稿无效：' + error.message; strip.textContent = ''; }
    };
    const adjust = button('仅微调草稿并预览', () => {
      try {
        const note = Number(selected.value), change = Number(delta.value);
        if (!Number.isInteger(note) || note < 21 || note > 108 || !Number.isFinite(change)) throw new Error('invalid_note_offset');
        const centres = nominalCentres(direction.checked);
        const config = draft.value.trim() ? JSON.parse(draft.value) :
          {anchors: [centres[0], centres[39], centres[87]], width: 3, offsets: {}};
        config.offsets = {...config.offsets, [note]: (config.offsets?.[note] ?? 0) + change};
        allocateLightPixels(config, [note]);
        draft.value = JSON.stringify(config);
        render();
      } catch (error) { output.textContent = '草稿无效：' + error.message; }
    });
    const compatibility = doc.createElement('p');
    compatibility.textContent = '从空白开始微调会创建全局 3 灯的旧格式校准草稿；已校准仍只支持全局 3 或 4 灯，不会偷偷改为动态宽度。';
    const label = (text, input) => {
      const node = doc.createElement('label'); node.textContent = text; node.append(input); return node;
    };
    const fieldGrid = doc.createElement('div');
    fieldGrid.className = 'qc-raw-cal-grid';
    fieldGrid.append(
      label('MIDI 键（逗号分隔）', notes),
      label('高音端优先（仅未校准）', direction),
      label('微调 MIDI 键', selected),
      label('增加 offset（灯珠）', delta)
    );
    section.append(heading, help, draft, fieldGrid,
      button('仅刷新本地预览', render), adjust, compatibility, output, strip);
    const deviceStatus = doc.createElement('p');
    deviceStatus.setAttribute('role', 'status');
    const requestStatus = doc.createElement('p');
    requestStatus.setAttribute('role', 'status');
    resetPreviewStatus = () => { requestStatus.textContent = '设备或会话已变化，旧请求不作为当前回执。'; };
    const allowed = action => typeof sendCalibration === 'function' && previewLive && previewReady &&
      previewState?.supports_calibration_preview === true && previewState?.active === true &&
      previewState?.local_test === true && (action !== 'calibration_preview' || previewState?.mode === 'locate');
    const canDeferPreview = action => action === 'calibration_preview' && typeof sendCalibration === 'function' &&
      previewLive && previewState?.supports_calibration_preview === true &&
      previewState?.active === true && previewState?.local_test === true;
    const wireDraft = () => {
      if (!draft.value.trim()) throw new Error('请填写明确的校准 JSON 草稿；空白几何不是设备当前配置');
      const config = JSON.parse(draft.value);
      const offsets = config.offsets;
      if (!offsets || typeof offsets !== 'object') throw new Error('草稿需要 offsets');
      if (Array.isArray(offsets) && offsets.length !== 88) throw new Error('offsets 数组需要88项');
      if (!Array.isArray(offsets) && Object.keys(offsets).some(key => !/^\d+$/.test(key) || Number(key) < 21 || Number(key) > 108)) throw new Error('offsets 对象使用 MIDI 21–108');
      const wire = {...config, offsets: Array.isArray(offsets) ? [...offsets] :
        Array.from({length: 88}, (_, i) => offsets[i + 21] ?? 0)};
      if (wire.offsets.some(value => typeof value !== 'number' || !Number.isFinite(value))) throw new Error('offsets 必须是有限数字');
      // 保留草稿原格式；仅在命令边界将MIDI字典转换为协议88项数组。
      allocateLightPixels({...wire, offsets: Object.fromEntries(wire.offsets.map((v, i) => [i + 21, v]))}, [60]);
      return wire;
    };
    const request = async action => {
      if (!allowed(action)) {
        if (canDeferPreview(action) && (previewBusy || previewSlotBusy || previewState?.mode !== 'locate')) {
          previewQueuedAction = action;
        }
        return;
      }
      if (previewBusy || previewSlotBusy) {
        if (action === 'calibration_preview') previewQueuedAction = action;
        return;
      }
      previewQueuedAction = null;
      let extra;
      try { extra = action === 'calibration_preview' ? {calibration: wireDraft()} : {}; }
      catch (error) { requestStatus.textContent = `草稿无效：${error.message}`; return; }
      const generation = ++previewGeneration;
      previewRequest = null;
      previewBusy = true;
      requestStatus.textContent = '正在发送临时校准请求；尚无设备回执。';
      refreshDevicePreview();
      try {
        const result = await sendCalibration(action, extra);
        if (generation !== previewGeneration) return;
        if (result?.id == null) {
          // 没有命令号 = 不知道设备做没做；台阶只能停在"结果未知"。
          saveState?.request(action, {id: null});
          throw new Error('未收到命令编号，结果未知；请查看设备状态与操作反馈');
        }
        previewRequest = {id: result.id, action};
        // 台阶推进交给状态机：这里只是"请求已发"，执行与否等设备回执。
        saveState?.request(action, {id: result.id, bootId: previewBoot,
                                    identity: previewDeviceIdentity});
        requestStatus.textContent = `请求 #${result.id} 已排队，等待设备执行；未写入NVS。`;
      } catch (error) {
        if (generation === previewGeneration) {
          requestStatus.textContent = `请求失败或结果未知：${error.message}；不据此判定设备已恢复。`;
          saveState?.failed(action, error.message);
        }
      } finally {
        if (generation === previewGeneration) {
          previewBusy = false;
          refreshDevicePreview();
          renderSaveLine();     // 请求一发出去，台阶就该当场更新，不等下一次轮询
          if (!previewSlotBusy && previewQueuedAction && allowed(previewQueuedAction)) {
            const nextQueued = previewQueuedAction;
            previewQueuedAction = null;
            void request(nextQueued);
          }
        }
      }
    };
    const previewBtn = button('在设备临时预览草稿（不保存）', () => request('calibration_preview'));
    const restoreBtn = button('恢复设备原校准（不写NVS）', () => request('calibration_restore'));
    const deviceHelp = doc.createElement('p');
    deviceHelp.textContent = '先开始本地质检并定位一个键，再显式发送草稿。预览仅在内存应用，不自动保存；停止、到期或切换模式后的恢复以设备回报为准。空白不会补造设备配置。';
    refreshDevicePreview = () => {
      previewBtn.disabled = previewBusy || !allowed('calibration_preview');
      restoreBtn.disabled = previewBusy || !allowed('calibration_restore');
      const state = previewState;
      deviceStatus.textContent = !previewLive ? '设备校准状态未知（连接中断或尚无新快照），不能确认预览或恢复。'
        : state?.supports_calibration_preview !== true ? '当前固件不支持临时校准预览，设备按钮不可用。'
        : state.calibration_preview === true ? '设备回报：临时校准预览正在应用；实体灯位仍待人工确认，未写NVS。'
        : state.calibration_preview === false ? '设备回报：未应用临时预览，使用原校准/默认映射；并未读取或补造原配置。'
        : '设备未上报是否应用临时预览，状态未知。';
      if (!previewRequest && !previewBusy && previewIdentity === null) requestStatus.textContent = '尚无当前设备请求回执。';
      if (!previewLive && previewRequest) requestStatus.textContent = `请求 #${previewRequest.id} 的当前设备状态未知；此前回执不能证明现在仍在预览或已经恢复。`;
      if (previewLive && previewRequest && state?.ack_id > previewRequest.id) {
        requestStatus.textContent = `请求 #${previewRequest.id}：当前快照无匹配回执，以上方设备现状为准。`;
      }
      if (previewLive && previewRequest && state?.ack_id === previewRequest.id) {
        if (state.ack_status === 'rejected') requestStatus.textContent = `设备拒绝请求 #${previewRequest.id}；当前映射以上方设备状态为准。`;
        else if (state.ack_status === 'executed') {
          const expected = previewRequest.action === 'calibration_preview';
          requestStatus.textContent = state.calibration_preview === expected
            ? `设备已确认${expected ? '临时预览' : '恢复原校准'} #${previewRequest.id}；实体效果待确认，未写NVS。`
            : `设备已执行请求 #${previewRequest.id}，当前预览状态已变化；以上方最新回报为准。`;
        }
      }
    };
    section.append(deviceHelp, previewBtn, restoreBtn, requestStatus, deviceStatus);
    const solderBox = doc.createElement('div');
    solderBox.className = 'qc-solder-box';
    const solderTitle = doc.createElement('p');
    solderTitle.textContent = '1米灯带焊点跳变补偿（按接缝键号与前后段灯珠差直接生成88键分段草稿）：';
    const breakInput = doc.createElement('input');
    breakInput.type = 'number';
    breakInput.value = String(defaultSolderSplitMidi(true));
    breakInput.setAttribute('aria-label', '焊点接缝键号 MIDI（22-108）');
    const beforeInput = doc.createElement('input');
    beforeInput.type = 'number';
    beforeInput.step = '0.1';
    beforeInput.value = '0';
    beforeInput.setAttribute('aria-label', '焊点前段偏移（灯珠）');
    const afterInput = doc.createElement('input');
    afterInput.type = 'number';
    afterInput.step = '0.1';
    afterInput.value = '-1.2';
    afterInput.setAttribute('aria-label', '焊点后段补偿（灯珠）');
    const solderBtn = button('按1米焊点生成分段草稿', () => {
      try {
        const base = draft.value.trim() ? JSON.parse(draft.value) : null;
        const next = buildSolderJointCalibration({
          breakAtKey: Number(breakInput.value),
          beforeLeds: Number(beforeInput.value),
          afterLeds: Number(afterInput.value),
          baseConfig: base,
          highFirst: direction.checked,
        });
        draft.value = JSON.stringify(next);
        render();
        if (typeof onCandidate === 'function') {
          onCandidate(next, {segmented: true, breakAtKey: Number(breakInput.value)});
        }
      } catch (error) {
        output.textContent = '焊点草稿无效：' + error.message;
      }
    });
    solderBox.append(
      solderTitle,
      label('焊点接缝 MIDI 键', breakInput),
      label('前段灯珠补偿', beforeInput),
      label('后段灯珠补偿', afterInput),
      solderBtn
    );
    section.append(solderBox);
    card.append(section);
    render();
    refreshDevicePreview();
    // 小步闭环要用草稿框和这条预览请求，但它们建在这里面，于是把把手交出去。
    draftNode = draft;
    renderDraft = render;
    requestPreview = request;
    canSendPreview = allowed;
  }

  function renderSaveLine() {
    saveLine.textContent = saveState ? '预览 / 保存 / 重启：' + saveState.line() : '';
  }

  function cellText(entry) {
    const pieces = [];
    if (entry.pass) pieces.push(`通过 ${entry.pass}`);
    if (entry.fail) pieces.push(`不对 ${entry.fail}`);
    if (entry.unclear) pieces.push(`未确认 ${entry.unclear}`);
    if (!entry.tested && !entry.unclear) pieces.push('未测');
    return pieces.join(' · ');
  }

  function renderRetest() {
    if (!retest) return;
    const rows = matrix(retest).map(row =>
      `${row.label}：白键 ${cellText(row.white)} ／ 黑键 ${cellText(row.black)}`);
    const cov = retestCoverage(retest);
    retestStatus.textContent = rows.join('；') +
      `。已测 ${cov.tested} / 88 键，未测 ${cov.untested.length} 键，未确认 ${cov.unclear} 键；` +
      `必测点还差 ${cov.requiredMissing.length} 个。`;
  }

  function retestStart() {
    if (wizard) wizard.active = false;
    retest = createRetest({breakAtKey: null});
    retestQueued = null;
    retestPendingId = null;
    retestLit = false;
    retestAnswered = false;
    retestResult.textContent = '';
    retestPrompt.textContent = `新一轮复测开始：必测点 ${requiredPoints(retest).length} 个` +
      '（每区黑白各一个、两端 A0/C8、已知接点两侧）；这一轮只认这一轮的回答，不继承上一轮的样本。';
    renderRetest();
    retestAsk();
  }

  function retestAsk() {
    if (!retest) {
      retestStatus.textContent = '先点"开始新一轮复测"。';
      return;
    }
    const note = nextPoint(retest);
    if (note === null) {
      retestPrompt.textContent = '88 键都测过了，没有下一个点。';
      return;
    }
    retestQueued = note;
    retestPendingId = null;
    retestLit = false;
    retestAnswered = false;
    const asked = note;
    const sent = locate([note]);
    retestPrompt.textContent = `下一个点：${noteDescribe(note)}。正在点亮，先别答。`;
    if (!sent || typeof sent.then !== 'function') { retestReady(); return; }
    sent.then(result => {
      if (retestQueued !== asked || retestLit) return;
      retestPendingId = result && result.id != null ? result.id : null;
      if (retestPendingId === null) retestReady();
    }, () => { if (retestQueued === asked) retestReady(); });
  }

  function retestReady() {
    if (retestQueued === null) return;
    retestLit = true;
    retestPrompt.textContent = `${noteDescribe(retestQueued)}：灯心落在这键的中心吗？` +
      '（答"居中/偏左/偏右/看不清"；看不清记未确认，不算通过）';
  }

  function retestAnswer(side) {
    if (!retest || retestQueued === null) {
      retestStatus.textContent = '先开始复测并把一个点点亮。';
      return;
    }
    if (!retestLit) {
      retestStatus.textContent = '设备还没确认这一轮的灯点亮，现在答的是上一轮的灯，不算数。';
      return;
    }
    if (retestAnswered) return;
    recordRetest(retest, retestQueued, resultFromEye(side));
    retestAnswered = true;
    retestPrompt.textContent = `${noteDescribe(retestQueued)} 记下：${EYE_TEXT[side]}` +
      (side === 'centre' ? '（通过）' : side === 'unclear' ? '（未确认，不算通过）' : '（没对准）');
    renderRetest();
  }

  function retestFinish() {
    if (!retest) {
      retestStatus.textContent = '先开始复测。';
      return;
    }
    const outcome = retestVerdict(retest);
    retestStatus.textContent = `${outcome.title}：${outcome.detail}`;
    retestResult.textContent = reportLines(retest);
  }

  // 每份质检快照调一次，读取 88 键按下计数与按住状态。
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
    renderSaveLine();
    // 复测这一轮：设备确认这一条点灯命令 executed 了才收答案。
    if (retest && retestQueued !== null && !retestAnswered) {
      if (!retestLit && retestPendingId !== null && snapshot?.mode === 'locate' &&
          snapshot?.ack_id === retestPendingId && snapshot?.ack_status === 'executed') {
        retestReady();
      }
      return;                       // 复测进行中，不进入向导联动
    }
    // 软硬人三方联动 / 单键精调激活时：支持实体琴键交互
    if (wizard && wizard.active) {
      const keys = snapshot?.keys;
      if (Array.isArray(keys) && keys.length === 88) {
        const now = reading(keys);
        const pedal0 = snapshot?.pedals?.[0];
        const pedalPresses = Number.isInteger(pedal0?.presses) ? pedal0.presses : null;
        const pedalHeld = Boolean(pedal0?.held);
        if (wizardBaseline === null) {
          wizardBaseline = {presses: now.presses, held: now.held, pedalPresses, pedalHeld};
        } else if (wizardInputMode === 'perkey') {
          for (let index = 0; index < 88; index++) {
            const before = wizardBaseline.presses[index];
            const after = now.presses[index];
            const pressed = (before !== null && after !== null)
              ? after > before
              : now.held[index] && !wizardBaseline.held[index];
            if (pressed) {
              const midi = index + 21;
              wizardBaseline = {presses: now.presses, held: now.held, pedalPresses, pedalHeld};
              selectWizardKey(wizard, midi);
              syncPerKeyToDevice(midi, true, false);
              renderVisualDiagram();
              return;
            }
          }
          wizardBaseline = {presses: now.presses, held: now.held, pedalPresses, pedalHeld};
        } else {
          const activeCps = wizard.checkpoints || LOOK_JOG_CHECKPOINTS;
          const sustainTriggered = (pedalPresses !== null && wizardBaseline.pedalPresses !== null)
            ? pedalPresses > wizardBaseline.pedalPresses
            : (pedalHeld && !wizardBaseline.pedalHeld);
          if (sustainTriggered) {
            wizardBaseline = {presses: now.presses, held: now.held, pedalPresses, pedalHeld};
            const outcome = lockWizardCheckpoint(wizard);
            syncWizardToDevice(outcome.done);
            renderVisualDiagram();
            return;
          }
          const cp = activeCps[wizard.stepIndex];
          for (let index = 0; index < 88; index++) {
            const before = wizardBaseline.presses[index];
            const after = now.presses[index];
            const pressed = (before !== null && after !== null)
              ? after > before
              : now.held[index] && !wizardBaseline.held[index];
            if (pressed && cp) {
              wizardBaseline = {presses: now.presses, held: now.held, pedalPresses, pedalHeld};
              const midi = index + 21;
              if (midi < cp.midi && cp.midi - midi <= 4) {
                jogWizard(wizard, 'left', cp.midi - midi === 1 ? 0.25 : 0.5);
              } else if (midi > cp.midi && midi - cp.midi <= 4) {
                jogWizard(wizard, 'right', midi - cp.midi === 1 ? 0.25 : 0.5);
              } else {
                break;
              }
              syncWizardToDevice(false);
              renderVisualDiagram();
              return;
            }
          }
          wizardBaseline = {presses: now.presses, held: now.held, pedalPresses, pedalHeld};
        }
      }
    }
  }

  // 没有确认中的会话就不能普通定点，校准联动在支持本地测试的空闲设备上可直接自动启动。
  function setEnabled(enabled, wizardEnabled = enabled) {
    deviceGated = true;
    canLocateDevice = Boolean(enabled);
    canWizardAutoStart = Boolean(wizardEnabled);
    for (const control of locateControls) control.disabled = !enabled;
    for (const control of wizardControls) control.disabled = !wizardEnabled;
  }

  function updateDevicePreview(snapshot, {live = false, ready = false, slotBusy = false,
                                          identity = null, bootId = null, device = null} = {}) {
    // 保存台阶只认"哪台设备 + 哪次启动"：换设备、设备重启都要作废旧回执；
    // 仅仅停掉质检会话不该把"已保存"抹掉，所以这里不带 session。
    previewBoot = bootId;
    previewDeviceIdentity = device !== null && bootId !== null ? `${device}/${bootId}` : null;
    if (identity !== previewIdentity) {
      previewIdentity = identity;
      previewGeneration++;
      previewRequest = null;
      previewQueuedAction = null;
      previewBusy = false;
      previewSlotBusy = false;
      resetPreviewStatus();
    }
    previewState = snapshot;
    previewLive = live;
    previewReady = ready;
    previewSlotBusy = Boolean(slotBusy);
    refreshDevicePreview();
    if (!previewBusy && !previewSlotBusy && previewQueuedAction &&
        typeof requestPreview === 'function' && canSendPreview(previewQueuedAction)) {
      const nextQueued = previewQueuedAction;
      previewQueuedAction = null;
      void requestPreview(nextQueued);
    }
  }
  return {onSnapshot, setEnabled, updateDevicePreview, onShow: () => centerPerKeyOnShow(), card, dispose() {
    previewGeneration++; previewBusy = false;
    retest = null; retestQueued = null; retestLit = false; retestAnswered = false;
    wizard = null; wizardBaseline = null;
  }};
}
