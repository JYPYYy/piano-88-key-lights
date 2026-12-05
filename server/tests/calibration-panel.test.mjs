import test from 'node:test';
import assert from 'node:assert/strict';
import {createCalibrationPanel} from '../calibration-panel.mjs';
import {createSaveState} from '../calibration-save-state.mjs';
import {createRetest, requiredPoints} from '../calibration-retest.mjs';

// 替身按真实 DOM 的分发方式来：addEventListener 和 onclick 是两条独立的路，
// 一次 click 会把两条都走一遍。以前替身把它们当成同一个东西，于是"同时绑两次"
// 这种在浏览器里点一下算两下的写法，在测试里完全看不出来。
function element(tag = 'div') {
  const listeners = [];
  const node = {
    tag, textContent: '', className: '', disabled: false, children: [],
    setAttribute() {},
    append(...nodes) { node.children.push(...nodes); },
    addEventListener(name, handler) { if (name === 'click') listeners.push(handler); },
    click(event = {}) {
      for (const handler of listeners) handler(event);
      if (typeof node.onclick === 'function') node.onclick(event);
    },
  };
  return node;
}

const doc = {createElement: tag => element(tag)};

// counts: {pitch: 累计按下次数}；held 单独给，模拟"按住"与"点一下就松"两种情形。
function snapshot(pitches, counts = {}) {
  return {keys: Array.from({length: 88}, (_, i) => ({
    held: pitches.includes(i + 21),
    presses: counts[i + 21] ?? 0,
  }))};
}

function setupFull({withSave = false} = {}) {
  const container = element();
  const lit = [];
  const previewCalls = [];
  const candidates = [];
  let nextId = 100;
  const saveState = withSave ? createSaveState() : null;
  const panel = createCalibrationPanel({
    container, document: doc, noteName: n => String(n), saveState,
    onCandidate: (config, info) => candidates.push({config, info}),
    locate: notes => { lit.push(notes[0]); return undefined; },
    sendCalibration: async (action, extra) => { previewCalls.push({action, extra}); return {id: ++nextId}; },
  });
  const kids = panel.card.children;
  const [title, visualCard, retestCard, saveLine] = kids;
  const [, , stage, cpBar, vControlRow, vStatus] = visualCard.children;
  const [, , retestPrompt, retestRow, retestStatus, retestResult] = retestCard.children;
  const [retestStart, retestCentre, retestLeft, retestRight, retestClear, retestNext, retestFinishBtn] =
    retestRow.children;
  const preview = kids.at(-1);
  const draft = preview.children[2];
  const previewBtn = preview.children.find(n => n.tag === 'button' && String(n.textContent).includes('在设备临时预览草稿'));
  const requestStatus = preview.children[preview.children.indexOf(previewBtn) + 2];
  return {panel, lit, previewCalls, candidates, saveState, title, visualCard, stage, cpBar,
    vControlRow, vStatus, retestPrompt, retestStatus, retestResult,
    retestStart, retestCentre, retestLeft, retestRight, retestClear, retestNext, retestFinishBtn,
    saveLine, preview, draft, previewBtn, requestStatus};
}

const previewReady = panel => panel.updateDevicePreview(
  {supports_calibration_preview: true, active: true, local_test: true, mode: 'locate'},
  {live: true, ready: true, identity: 'dev/boot/sess', bootId: 'boot', device: 'dev'});

test('单代校准面板只保留联动工作台、复测、保存台阶与本地预览，无传统抽测/小步DOM', () => {
  const ui = setupFull();
  const walk = node => [node, ...(node.children || []).flatMap(walk)];
  const nodes = walk(ui.panel.card);
  assert.ok(!nodes.some(n => String(n.className || '').includes('qc-calibrate-step')));
  assert.ok(!nodes.some(n => String(n.className || '').includes('show-legacy')));
  assert.ok(!nodes.some(n => String(n.textContent || '').includes('传统抽测')));
});

// 新版不借邻键；本地几何预览与微调永远不发设备命令。
test('local preview and offset edits never send device commands', () => {
  const ui = setupFull();
  const preview = ui.panel.card.children.at(-1);
  const [heading, help, draft, fieldGrid, render, adjust, compatibility, output] = preview.children;
  const [notes, direction, selected, delta] = fieldGrid.children.map(lbl => lbl.children[0]);
  assert.match(heading.textContent, /浏览器几何预览.*设备临时预览（不保存）/);
  assert.match(output.textContent, /非设备回执/);
  assert.equal(ui.lit.length, 0);
  draft.value = JSON.stringify({anchors:[174.5,96.5,0.5],width:4,offsets:{60:0.1}});
  selected.value = '60'; delta.value = '0.2';
  adjust.click();
  const config = JSON.parse(draft.value);
  assert.deepEqual(config.anchors, [174.5,96.5,0.5]);
  assert.equal(config.width, 4);
  assert.ok(Math.abs(config.offsets[60] - 0.3) < 1e-10);
  assert.equal(ui.lit.length, 0);
  delta.value = '100';
  const before = draft.value;
  adjust.click();
  assert.match(output.textContent, /草稿无效/);
  assert.equal(draft.value, before);
  assert.equal(ui.lit.length, 0);
  draft.value = ''; direction.checked = false; notes.value = '21,108'; render.click();
  assert.match(output.textContent, /21: 3 灯/);
  assert.match(output.textContent, /108: 3 灯/);
});

test('独立复测：先点亮必测点，判读后逐区逐色报覆盖；没测完不给通过', () => {
  const ui = setupFull();
  ui.retestStart.click();
  const first = requiredPoints(createRetest())[0];
  assert.equal(ui.lit.at(-1), first, '复测从必测点开始，不是随便挑');
  assert.match(ui.retestPrompt.textContent, /灯心落在这键的中心吗/);
  ui.retestCentre.click();
  assert.match(ui.retestStatus.textContent, /低音区：白键 通过 1/);
  assert.match(ui.retestStatus.textContent, /必测点还差/);
  ui.retestFinishBtn.click();
  assert.match(ui.retestStatus.textContent, /必测点没测完/);
  assert.match(ui.retestResult.textContent, /抽测通过不等于逐键验收/);
});

test('必测点全部通过：报"抽测通过（不是逐键验收）"并写清未测数量', () => {
  const ui = setupFull();
  ui.retestStart.click();
  const points = requiredPoints(createRetest());
  points.forEach((note, index) => {
    if (index) ui.retestNext.click();
    assert.equal(ui.lit.at(-1), note);
    ui.retestCentre.click();
  });
  ui.retestFinishBtn.click();
  assert.match(ui.retestStatus.textContent, /抽测通过（不是逐键验收）/);
  assert.match(ui.retestStatus.textContent, new RegExp(`已测 ${points.length} \\/ 88 键`));
  assert.match(ui.retestStatus.textContent, /必测点 8 个全部通过/);
  assert.match(ui.retestResult.textContent, /不能当成 88 键全通过/);
});

test('复测里黑键全错：结论点名黑键，不许拿白键的高分盖过去', () => {
  const ui = setupFull();
  ui.retestStart.click();
  const points = requiredPoints(createRetest());
  const black = note => [1, 3, 6, 8, 10].includes(note % 12);
  points.forEach((note, index) => {
    if (index) ui.retestNext.click();
    (black(note) ? ui.retestRight : ui.retestCentre).click();
  });
  ui.retestFinishBtn.click();
  assert.match(ui.retestStatus.textContent, /抽测未通过/);
  assert.match(ui.retestStatus.textContent, /黑键/);
});

test('复测要逐键验收：必测点走完继续补未测键，直到 88 键', () => {
  const ui = setupFull();
  ui.retestStart.click();
  const points = requiredPoints(createRetest());
  points.forEach((note, index) => {
    if (index) ui.retestNext.click();
    ui.retestCentre.click();
  });
  ui.retestNext.click();
  const extra = ui.lit.at(-1);
  assert.ok(extra >= 21 && extra <= 108);
  assert.ok(!points.includes(extra), '必测点走完就该补别的未测键');
  ui.retestCentre.click();
  assert.match(ui.retestStatus.textContent, new RegExp(`已测 ${points.length + 1} \\/ 88 键`));
  ui.retestFinishBtn.click();
  assert.match(ui.retestStatus.textContent, /抽测通过（不是逐键验收）/);
});

test('复测进行中不许再开联动（一轮一个，灯不能打架）', () => {
  const ui = setupFull();
  ui.retestStart.click();
  const rounds = ui.lit.length;
  ui.vControlRow.children[0].click();
  assert.equal(ui.lit.length, rounds, '复测开着的时候点开始联动不该再点灯');
  assert.match(ui.vStatus.textContent, /复测正在进行/);
});

test('保存台阶：预览请求已发 ≠ 已应用；设备回执才推一格', async () => {
  const ui = setupFull({withSave: true});
  previewReady(ui.panel);
  ui.draft.value = JSON.stringify({anchors: [174.5, 96.5, 0.5], width: 4, offsets: {}});
  ui.panel.onSnapshot({keys: []});
  assert.match(ui.saveLine.textContent, /仅预览/);
  ui.previewBtn.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ui.saveState.stage(), 'previewSent');
  assert.match(ui.saveLine.textContent, /预览请求已发/);
  assert.match(ui.saveLine.textContent, /无证据/);
  ui.saveState.onStatus({boot_id: 'boot', online: true, identity: 'dev/boot',
    command: {id: 101, status: 'executed'},
    snapshot: {ack_id: 101, ack_status: 'executed', calibration_preview: true}});
  ui.panel.onSnapshot({keys: []});
  assert.match(ui.saveLine.textContent, /设备已确认临时预览/);
  assert.match(ui.saveLine.textContent, /有回执/);
});

test('没有命令号就没有台阶可推：记结果未知，不记已应用', async () => {
  const ui = setupFull({withSave: true});
  previewReady(ui.panel);
  ui.draft.value = JSON.stringify({anchors: [174.5, 96.5, 0.5], width: 4, offsets: {}});
  ui.panel.sendCalibration = null;
  const quiet = createCalibrationPanel({
    container: element(), document: doc, noteName: n => String(n), saveState: ui.saveState,
    sendCalibration: async () => ({}), locate: () => undefined,
  });
  previewReady(quiet);
  const kids = quiet.card.children;
  const quietPreview = kids.at(-1);
  const quietPreviewBtn = quietPreview.children.find(n => n.tag === 'button' && String(n.textContent).includes('在设备临时预览草稿'));
  const quietReqStatus = quietPreview.children[quietPreview.children.indexOf(quietPreviewBtn) + 2];
  quietPreview.children[2].value = JSON.stringify({anchors: [174.5, 96.5, 0.5], width: 4, offsets: {}});
  quietPreviewBtn.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(ui.saveState.stage(), 'unknown');
  assert.match(quietReqStatus.textContent, /结果未知/);
});


test('4cm垂直盖板视差SVG图解与「看灯-琴键微移-踏板锁定」软硬人三方联动', () => {
  const ui = setupFull();
  const visualCard = ui.panel.card.children[1];
  assert.equal(visualCard.className, 'qc-calibrate-visual');
  const [, , stage, cpBar, vControlRow, vStatus] = visualCard.children;
  const svg = stage.children[0];
  assert.equal(svg.tag, 'svg');
  assert.ok(svg.children.length > 10, 'SVG 图解应当渲染盖板灯带、斜视光线与88键视差曲线');
  assert.equal(cpBar.children.length, 8);

  const [startWizBtn] = vControlRow.children;
  startWizBtn.click();
  const litBefore = ui.lit.length;
  // 模拟设备快照基线（中央 C4 = 60）
  ui.panel.onSnapshot({
    keys: Array.from({length: 88}, () => ({held: false, presses: 0})),
    pedals: [{held: false, presses: 0}, {held: false, presses: 0}, {held: false, presses: 0}],
  });
  // 按下左邻键 B3 (59) 微移光斑
  ui.panel.onSnapshot({
    keys: Array.from({length: 88}, (_, i) => ({held: i + 21 === 59, presses: i + 21 === 59 ? 1 : 0})),
    pedals: [{held: false, presses: 0}, {held: false, presses: 0}, {held: false, presses: 0}],
  });
  assert.ok(ui.lit.length > litBefore, '按左邻键应当实时重发当前检查点定位');
  assert.match(vStatus.textContent, /C4 中央Do/);
  // 踩下延音踏板锁定 C4 并自动推进到下一检查点 B1 (35, LED#144 1m焊点左邻)
  ui.panel.onSnapshot({
    keys: Array.from({length: 88}, (_, i) => ({held: false, presses: i + 21 === 59 ? 1 : 0})),
    pedals: [{held: true, presses: 1}, {held: false, presses: 0}, {held: false, presses: 0}],
  });
  assert.equal(ui.lit[ui.lit.length - 1], 35, '踩踏板锁定后应自动点亮下一检查点 B1 (35)');
  assert.match(vStatus.textContent, /B1 焊点左邻/);
});

test('逐键点选与弹真琴单键精调：点击任意键/弹奏实键单独点亮微调 ±0.25 颗灯且正确发往临时预览', async () => {
  const ui = setupFull();
  previewReady(ui.panel);
  const visualCard = ui.panel.card.children[1];
  const walk = node => [node, ...(node.children || []).flatMap(walk)];
  const nodes = walk(visualCard);
  const perKeyPanel = nodes.find(n => String(n.className || '').includes('qc-perkey-panel'));
  assert.ok(perKeyPanel, '工作台内部应提供 .qc-perkey-panel 逐键微调区');

  const keyButtons = walk(perKeyPanel).filter(n => n.tag === 'button' && String(n.className || '').includes('qc-perkey-btn'));
  assert.equal(keyButtons.length, 88, '逐键钢琴条应包含全部 88 个琴键');

  // 点击第 41 键 C#4 (index = 61 - 21 = 40)
  keyButtons[40].click();
  assert.equal(ui.lit.at(-1), 61, '点击 C#4 应联动点亮 MIDI 61');
  const perKeyInfo = walk(perKeyPanel).find(n => String(n.className || '').includes('qc-perkey-info'));
  assert.match(perKeyInfo.textContent, /C♯4/);

  // 单键左移 -0.25 颗灯并同步发送 calibration_preview
  const leftQuarter = walk(perKeyPanel).find(n => n.tag === 'button' && n.textContent === '◀ -0.25 颗灯');
  assert.ok(leftQuarter);
  const previewBefore = ui.previewCalls.length;
  leftQuarter.click();
  await Promise.resolve();
  assert.ok(ui.previewCalls.length > previewBefore, '开启设备预览就绪后，单键微调应触发 calibration_preview');
  assert.equal(ui.previewCalls.at(-1).action, 'calibration_preview');
  const draft1 = JSON.parse(ui.draft.value);
  assert.ok(Math.abs((draft1.offsets[61] || 0) - 0.25) < 1e-6, 'highFirst=true 下左移应使 MIDI 61 的 LED 偏移 +0.25');
  assert.match(perKeyInfo.textContent, /已精调 1 键/);

  // 切换为 4 灯/键与低音进线方向
  const selects = walk(perKeyPanel).filter(n => n.tag === 'select');
  assert.equal(selects.length, 2);
  selects[0].value = '4';
  selects[0].onchange();
  assert.equal(JSON.parse(ui.draft.value).width, 4);
  selects[1].value = 'low';
  selects[1].onchange();
  assert.equal(JSON.parse(ui.draft.value).anchors[0] < JSON.parse(ui.draft.value).anchors[2], true);

  // 单键精调模式下先建基线，再在真琴上按下 G4 (MIDI 67) 应自动选中并点亮 G4
  ui.panel.onSnapshot({
    keys: Array.from({length: 88}, () => ({held: false, presses: 0})),
    pedals: [{held: false, presses: 0}, {held: false, presses: 0}, {held: false, presses: 0}],
  });
  ui.panel.onSnapshot({
    keys: Array.from({length: 88}, (_, i) => ({held: false, presses: i + 21 === 67 ? 1 : 0})),
    pedals: [{held: false, presses: 0}, {held: false, presses: 0}, {held: false, presses: 0}],
  });
  assert.equal(ui.lit.at(-1), 67);
  assert.match(perKeyInfo.textContent, /G4/);

  // 归零单键微调后清零该键残差
  keyButtons[40].click();
  const resetKeyBtn = walk(perKeyPanel).find(n => n.tag === 'button' && n.textContent === '↺ 归零此键微调');
  resetKeyBtn.click();
  assert.match(perKeyInfo.textContent, /已精调 0 键/);

  // 设备禁用网关门控后，浏览器仍可本地算草稿但不再误发硬件 locate/preview
  ui.panel.setEnabled(false, false);
  const litLocked = ui.lit.length;
  keyButtons[40].click();
  assert.equal(ui.lit.length, litLocked, 'setEnabled(false) 后不应越权触发硬件 locate');
});
