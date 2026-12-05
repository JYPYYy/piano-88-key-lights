import test from 'node:test';
import assert from 'node:assert/strict';
import {createSaveState, persistedEvidence, STAGES} from '../calibration-save-state.mjs';

// 一份设备状态视图：服务端记录 + 设备快照。identity 与质检场次同口径。
function view({boot = 'boot-a', identity = 'dev/boot-a/sess-1', online = true,
               command = null, snapshot = null} = {}) {
  return {boot_id: boot, identity, online, command, snapshot};
}

// 设备快照只要用到的那几项（ack_id/ack_status/calibration_preview）。
function snap({id = 7, status = 'executed', preview = null, saved = null, fingerprint = undefined} = {}) {
  const out = {ack_id: id, ack_status: status};
  if (preview !== null) out.calibration_preview = preview;
  if (saved !== null) out.calibration_saved = saved;
  if (fingerprint !== undefined) out.calibration_fingerprint = fingerprint;
  return out;
}

function executed(id, preview = null) {
  return {command: {id, status: 'executed'}, snapshot: snap({id, preview})};
}

test('没有命令号就不算发出去过：结果是未知，不是已执行', () => {
  const state = createSaveState();
  state.request('calibration_preview', {id: null, bootId: 'boot-a'});
  assert.equal(state.stage(), 'unknown');
  assert.equal(state.verified(), false);
  assert.match(state.info().reason, /没有拿到命令号/);
});

test('排队成功只是"请求已发"，不能算已应用', () => {
  const state = createSaveState();
  state.request('calibration_preview', {id: 7, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  assert.equal(state.stage(), 'previewSent');
  assert.equal(state.verified(), false);
  // 服务端说排上了队（HTTP 200 + 命令号），设备那边还没有回执。
  const info = state.onStatus(view({command: {id: 7, status: 'queued'}, snapshot: snap({id: 7, status: 'none'})}));
  assert.equal(info.stage, 'previewSent');
  assert.equal(info.verified, false);
  assert.match(info.reason, /排队/);
});

test('设备确认执行且上报正在临时预览，才算"设备已确认临时预览"', () => {
  const state = createSaveState();
  state.request('calibration_preview', {id: 7, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  const info = state.onStatus(view(executed(7, true)));
  assert.equal(info.stage, 'previewApplied');
  assert.equal(info.verified, true);
  assert.match(info.reason, /未写 NVS/);
});

test('设备执行了命令但没上报"正在预览"，只能记结果未知', () => {
  const state = createSaveState();
  state.request('calibration_preview', {id: 7, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  const info = state.onStatus(view(executed(7, false)));
  assert.equal(info.stage, 'unknown');
  assert.equal(info.verified, false);
});

test('命令号对不上的回执不算自己的（别人的灯/上一条命令）', () => {
  const state = createSaveState();
  state.request('calibration_preview', {id: 7, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  const info = state.onStatus(view(executed(9, true)));
  assert.equal(info.stage, 'unknown');
  assert.equal(info.verified, false);
});

test('设备拒绝这条命令：记拒绝，不记已执行', () => {
  const state = createSaveState();
  state.request('calibration_preview', {id: 7, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  const info = state.onStatus(view({command: {id: 7, status: 'rejected'}, snapshot: snap({id: 7, status: 'rejected'})}));
  assert.equal(info.stage, 'rejected');
  assert.equal(info.verified, false);
});

test('命令过期（设备没来取）记结果未知', () => {
  const state = createSaveState();
  state.request('calibrate', {id: 7, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  const info = state.onStatus(view({command: {id: 7, status: 'expired'}}));
  assert.equal(info.stage, 'unknown');
  assert.equal(info.verified, false);
  assert.equal(state.savedConfirmed(), false);
});

test('连接中断/设备离线时，确认过的那一格退回未验证', () => {
  const state = createSaveState();
  state.request('calibration_preview', {id: 7, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  state.onStatus(view(executed(7, true)));
  assert.equal(state.stage(), 'previewApplied');
  const broken = state.onStatus(view(executed(7, true)), {stale: true});
  assert.equal(broken.stage, 'unknown');
  assert.equal(broken.verified, false);
  assert.match(broken.reason, /连接中断/);
  const offline = state.onStatus(view({online: false}));
  assert.equal(offline.verified, false);
});

test('保存：只有设备回报 calibrate executed 才算"设备已确认保存"', () => {
  const state = createSaveState();
  state.request('calibrate', {id: 11, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  assert.equal(state.stage(), 'saveSent');
  assert.equal(state.verified(), false);
  // 只拿到 HTTP 200 / 排队，一直不算保存
  assert.equal(state.onStatus(view({command: {id: 11, status: 'queued'}})).verified, false);
  const info = state.onStatus(view(executed(11)));
  assert.equal(info.stage, 'saveConfirmed');
  assert.equal(info.verified, true);
  assert.equal(state.savedConfirmed(), true);
  assert.match(info.reason, /写 NVS 成功/);
});

test('保存被拒/没回执都不算保存', () => {
  const rejected = createSaveState();
  rejected.request('calibrate', {id: 11, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  assert.equal(rejected.onStatus(view({command: {id: 11, status: 'rejected'}})).stage, 'rejected');
  assert.equal(rejected.savedConfirmed(), false);

  const lost = createSaveState();
  lost.request('calibrate', {id: 11, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  assert.equal(lost.onStatus(view({command: null, snapshot: null})).stage, 'unknown');
  assert.equal(lost.savedConfirmed(), false);
});

test('保存后设备重启：没有设备上报的读取证据，就停在"重启后未验证"', () => {
  const state = createSaveState();
  state.request('calibrate', {id: 11, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  state.onStatus(view(executed(11)));
  assert.equal(state.stage(), 'saveConfirmed');
  // 设备重启：boot_id 变了，服务端记录里的命令也被清掉。
  const info = state.onStatus(view({boot: 'boot-b', identity: 'dev/boot-b/sess-1', command: null, snapshot: snap({id: 0, status: 'none'})}));
  assert.equal(info.stage, 'rebootUnverified');
  assert.equal(info.verified, false);
  assert.match(info.reason, /未验证/);
  assert.match(info.reason, /网页缓存、HTTP 200、重启前的回执都不算证据/);
});

test('设备重启后自己上报已保存且指纹一致，才记"重启后已验证"', () => {
  const state = createSaveState();
  state.request('calibrate', {id: 11, bootId: 'boot-a', identity: 'dev/boot-a/sess-1', fingerprint: 'cfg-abc'});
  state.onStatus(view(executed(11)));
  const info = state.onStatus(view({boot: 'boot-b', identity: 'dev/boot-b/sess-1',
    snapshot: snap({id: 0, status: 'none', saved: true, fingerprint: 'cfg-abc'})}));
  assert.equal(info.stage, 'rebootVerified');
  assert.equal(info.verified, true);
});

test('重启后上报的指纹对不上：不能说"这一份还在"', () => {
  const state = createSaveState();
  state.request('calibrate', {id: 11, bootId: 'boot-a', identity: 'dev/boot-a/sess-1', fingerprint: 'cfg-abc'});
  state.onStatus(view(executed(11)));
  const info = state.onStatus(view({boot: 'boot-b', identity: 'dev/boot-b/sess-1',
    snapshot: snap({id: 0, status: 'none', saved: true, fingerprint: 'cfg-other'})}));
  assert.equal(info.stage, 'rebootMismatch');
  assert.equal(info.verified, false);
});

test('设备只说"有已保存的校准"、给不出指纹时，仍不算已验证', () => {
  const state = createSaveState();
  state.request('calibrate', {id: 11, bootId: 'boot-a', identity: 'dev/boot-a/sess-1', fingerprint: 'cfg-abc'});
  state.onStatus(view(executed(11)));
  const info = state.onStatus(view({boot: 'boot-b', identity: 'dev/boot-b/sess-1',
    snapshot: snap({id: 0, status: 'none', saved: true})}));
  assert.equal(info.stage, 'rebootMismatch');
  assert.equal(info.verified, false);
});

test('当前协议没有"已保存的校准"字段：只有设备上报 true 才算证据', () => {
  assert.equal(persistedEvidence(null), null);
  assert.equal(persistedEvidence({}), null);
  assert.equal(persistedEvidence({calibration_saved: false}), null);
  assert.deepEqual(persistedEvidence({calibration_saved: true}), {exact: false, reported: ''});
  assert.equal(persistedEvidence({calibration_saved: true, calibration_fingerprint: 'x'}, 'x').exact, true);
});

test('保存还没确认时设备就重启了：不能拿它当保存成功', () => {
  const state = createSaveState();
  state.request('calibrate', {id: 11, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  const info = state.onStatus(view({boot: 'boot-b', identity: 'dev/boot-b/sess-1'}));
  assert.equal(info.stage, 'unknown');
  assert.equal(state.savedConfirmed(), false);
  assert.match(info.reason, /\u53ef\u80fd\u6267\u884c\u8fc7/);
});

test('设备或质检场次换了，旧请求不再是当前回执', () => {
  const state = createSaveState();
  state.request('calibration_preview', {id: 7, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  const info = state.onStatus(view({identity: 'other/boot-a/sess-2', command: {id: 7, status: 'executed'},
    snapshot: snap({id: 7, preview: true})}));
  assert.equal(info.stage, 'unknown');
  assert.equal(info.verified, false);
});

test('请求本身失败/超时：记结果未知，不记成没保存', () => {
  const state = createSaveState();
  state.failed('calibrate', '请求超时');
  assert.equal(state.stage(), 'unknown');
  assert.equal(state.verified(), false);
  assert.match(state.info().reason, /不据此判定设备已恢复或未保存/);
});

test('状态没变就不重复记流水：轮询不会把 log 撑爆', () => {
  const state = createSaveState();
  state.request('calibrate', {id: 11, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  state.onStatus(view(executed(11)));
  const before = state.info().stageHistory.length;
  for (let i = 0; i < 50; i++) {
    state.onStatus(view({boot: 'boot-b', identity: 'dev/boot-b/sess-1', snapshot: null}));
  }
  assert.equal(state.info().stageHistory.length, before + 1, '同一格同一句理由只记一次');
});

test('每一格都有人看得懂的标签，未验证的不许标成已验证', () => {
  for (const [name, stage] of Object.entries(STAGES)) {
    assert.equal(typeof stage.label, 'string');
    assert.ok(stage.label.length > 0, name);
    if (['rebootUnverified', 'rebootMismatch', 'rejected', 'unknown', 'draft',
         'previewSent', 'saveSent'].includes(name)) {
      assert.equal(stage.verified, false, `${name} 不该被标成已验证`);
    }
  }
});

test('状态行：既有中文台阶，也直说有没有证据', () => {
  const state = createSaveState();
  assert.match(state.line(), /仅预览/);
  state.request('calibrate', {id: 3, bootId: 'boot-a', identity: 'dev/boot-a/sess-1'});
  assert.match(state.line(), /保存请求已发/);
  assert.match(state.line(), /无证据/);
  state.onStatus(view(executed(3)));
  assert.match(state.line(), /设备已确认保存/);
  assert.match(state.line(), /有回执/);
});
