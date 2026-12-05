// 校准"预览 → 保存 → 重启后"的状态机：只有真实回执/读取证据才能往前推一格。
//
// 四个用户看得懂的台阶（加上几个"还没/推不动"的如实状态）：
//
//   仅预览            草稿只活在页面/设备内存里，没写 NVS
//   预览请求已发      服务端排队了，不代表设备执行了
//   设备已确认临时预览 设备回报执行了这一条命令、且正在用临时校准
//   保存请求已发      只证明排队成功
//   设备已确认保存     设备回报 calibrate 命令 executed（固件是 NVS 写成功才回 executed）
//   重启后已验证       设备重启后自己上报了已保存的校准（并（如可核对）与保存时那份一致）
//
// 不许往前推的东西：
//   · HTTP 200 / 前端 localStorage 缓存 / "刚才好像是对的" —— 一律不算证据；
//   · 命令号对不上的回执（别人的灯、上一次会话的灯）；
//   · 设备重启前的回执（boot_id 变了就作废，不能拿它证明重启后还在）；
//   · 看不清、状态未知、连接中断 —— 记"未验证"，不记"通过"。
//
// 现协议（0.1.x 快照）没有"已保存的校准"这一项，所以 rebootVerified 今天到不了：
// 状态机会如实停在"未验证"，并说明缺哪条证据。persistedEvidence() 就是那块接口，
// 设备哪天开始上报 calibration_saved / calibration_fingerprint，这里不用再改。
// 注：服务端快照 schema 是 extra='forbid'，所以那两个字段要在服务端 schema 里先声明；
// 本文件只负责读，不负责造。

export const STAGES = {
  draft: {label: '仅预览（未保存）', verified: false},
  previewSent: {label: '预览请求已发（未确认）', verified: false},
  previewApplied: {label: '设备已确认临时预览（未保存）', verified: true},
  previewRestored: {label: '设备已确认恢复原校准（未保存）', verified: true},
  saveSent: {label: '保存请求已发（未确认）', verified: false},
  saveConfirmed: {label: '设备已确认保存', verified: true},
  rebootVerified: {label: '重启后已验证', verified: true},
  rebootUnverified: {label: '重启后未验证', verified: false},
  rebootMismatch: {label: '重启后生效的不是这一份', verified: false},
  rejected: {label: '设备已拒绝', verified: false},
  unknown: {label: '结果未知', verified: false},
};

const PREVIEW_ACTIONS = ['calibration_preview', 'calibration_restore'];
const SENT_STAGE = {calibration_preview: 'previewSent', calibration_restore: 'previewSent',
                    calibrate: 'saveSent'};

// 设备上报的"已保存校准"证据。今天协议里没有 ⇒ 返回 null（谁都不能因此说"已验证"）。
export function persistedEvidence(snapshot, expectedFingerprint = null) {
  if (!snapshot || snapshot.calibration_saved !== true) return null;
  const reported = typeof snapshot.calibration_fingerprint === 'string'
    ? snapshot.calibration_fingerprint : '';
  if (!expectedFingerprint) return {exact: false, reported};
  return {exact: reported === expectedFingerprint, reported, expected: expectedFingerprint};
}

export function createSaveState() {
  const state = {
    stage: 'draft',
    reason: '还没有在设备上预览过这一份草稿。',
    verified: false,
    rejected: false,
    pending: null,        // {id, action, identity, bootId, sessionId, sentAt}
    save: null,           // {id, bootId, identity, fingerprint, confirmed}
    lastStage: 'draft',
    log: [],
  };

  function move(stage, reason) {
    // 同一格、同一句理由就别再记一遍：页面每 0.5 秒刷一次状态，重复写会把 log 撑爆。
    if (state.stage === stage && state.reason === reason) return info();
    state.lastStage = state.stage;
    state.stage = stage;
    state.verified = STAGES[stage].verified;
    state.reason = reason;
    state.log.push({stage, reason});
    return info();
  }

  function info() {
    return {stage: state.stage, label: STAGES[state.stage].label, verified: state.verified,
            reason: state.reason, stageHistory: state.log.slice()};
  }

  // 页面发了一条命令、服务端给了命令号。排队成功 ≠ 设备执行过。
  function request(action, {id, bootId = null, sessionId = null, identity = null,
                            fingerprint = null} = {}) {
    if (!Number.isInteger(id)) {
      state.pending = null;
      return move('unknown', `这条 ${action} 请求没有拿到命令号，结果未知；不要当成已执行。`);
    }
    state.pending = {id, action, bootId, sessionId, identity, sentAt: Date.now()};
    if (action === 'calibrate') {
      state.save = {id, bootId, identity, fingerprint, confirmed: false};
    }
    const stage = SENT_STAGE[action] || 'unknown';
    const what = action === 'calibrate' ? '保存'
      : action === 'calibration_restore' ? '恢复' : '临时预览';
    return move(stage, `${what}请求 #${id} 已排队，等待设备回执；排队不等于设备已经执行。`);
  }

  // 请求本身失败（网络错误、超时、被拒）。结果未知，绝不能记成"没执行"。
  function failed(action, reason) {
    state.pending = null;
    return move('unknown', `${action} 请求失败或结果未知：${reason}；不据此判定设备已恢复或未保存。`);
  }

  // 设备或会话换了（页面切设备、设备重启、质检会话结束）：旧回执作废。
  function identityChanged(identity) {
    const pending = state.pending;
    const saved = state.save;
    state.pending = null;
    if (saved && saved.identity !== identity) {
      const stage = saved.confirmed ? 'rebootUnverified' : 'unknown';
      return move(stage, saved.confirmed
        ? '设备或质检场次已变化（可能是重启）：重启前的保存回执不能证明重启后仍然生效，' +
          '所以这一格退回未验证。'
        : '设备或质检场次已变化：还没确认过的保存请求不再作为当前回执。');
    }
    if (pending) return move('unknown', '设备或质检场次已变化，旧请求不作为当前回执。');
    return info();
  }

  // 每次拿到设备状态就调一次。view 是服务端视图；证据来自设备快照本身。
  function onStatus(view, {stale = false} = {}) {
    if (!view) return info();
    // 没有待推进的请求、也没有确认过的台阶时，什么都没得更新。
    // 注意：已经确认过的那一格不能因为"没事可做"就提前返回——连接断了要退回去。
    if (state.pending === null && state.save === null && !state.verified) return info();
    const identity = view.identity ?? null;
    if (stale) {
      return move(state.verified ? 'unknown' : state.stage,
        '状态连接中断，设备状态未知：当前这一格不能凭浏览器缓存或旧回执确认。');
    }
    const bootId = view.boot_id ?? null;
    if (view.online === false) {
      return move(state.verified ? 'unknown' : state.stage,
        '设备离线：没有新回执，不能确认现在的状态。');
    }

    const pending = state.pending;
    if (pending) {
      // 设备重启：命令号水位是持久的，可设备的 ack 只在内存里 —— 重启前的回执已经不在。
      // 先判重启再判场次：重启必然同时换掉质检场次，先说清是哪种变化更有用。
      if (pending.bootId !== null && bootId !== null && bootId !== pending.bootId) {
        state.pending = null;
        return move('unknown', '设备重启过，这条命令的回执已作废：可能执行过、也可能没执行，无法确认。');
      }
      if (pending.identity !== null && identity !== null && pending.identity !== identity) {
        return identityChanged(identity);
      }
      const command = view.command || null;
      const snapshot = view.snapshot || null;
      const sameCommand = command !== null && command.id === pending.id;
      const ackMatches = snapshot !== null && snapshot.ack_id === pending.id &&
        snapshot.ack_status === 'executed';
      if (sameCommand && command.status === 'rejected') {
        state.pending = null;
        return move('rejected', `设备拒绝执行命令 #${pending.id}；当前映射以设备现状为准。`);
      }
      if (sameCommand && command.status === 'expired') {
        state.pending = null;
        return move('unknown', `命令 #${pending.id} 已过期：设备没在窗口内取走，执行与否未知。`);
      }
      if (!sameCommand && !ackMatches) {
        state.pending = null;
        return move('unknown',
          `命令 #${pending.id} 的当前回执不可用（服务端记录已换或被清）：结果未知，不按已执行处理。`);
      }
      if (!sameCommand || command.status !== 'executed') return info();   // 还在排队/未送达

      if (pending.action === 'calibrate') {
        // 固件只有在 NVS 写成功、映射也应用成功之后才回 executed。
        if (state.save === null) state.save = {id: pending.id, bootId, identity, fingerprint: null,
                                               confirmed: false};
        state.save.confirmed = true;
        state.save.bootId = pending.bootId === null ? bootId : pending.bootId;
        state.pending = null;
        return move('saveConfirmed',
          `设备回报命令 #${pending.id} 已执行（固件写 NVS 成功才回 executed）：已保存。` +
          '重启后是否仍然生效，要等设备重启后自己上报——现在还没走到那一格。');
      }
      if (pending.action === 'calibration_preview') {
        if (!ackMatches || snapshot.calibration_preview !== true) {
          state.pending = null;
          return move('unknown',
            `设备执行了命令 #${pending.id}，但快照没有回报"正在应用临时预览"：预览状态未知，不记成已应用。`);
        }
        state.pending = null;
        return move('previewApplied', `设备回报临时预览 #${pending.id} 正在应用；只在内存里，未写 NVS。`);
      }
      if (pending.action === 'calibration_restore') {
        if (!ackMatches || snapshot.calibration_preview !== false) {
          state.pending = null;
          return move('unknown',
            `设备执行了命令 #${pending.id}，但快照没有回报"未应用临时预览"：恢复状态未知。`);
        }
        state.pending = null;
        return move('previewRestored', `设备回报已恢复原校准 #${pending.id}；未写 NVS。`);
      }
      state.pending = null;
      return info();
    }

    // 保存已确认：接下来只看"重启之后还在不在"，而且只认设备自己的上报。
    const saved = state.save;
    if (saved && saved.confirmed && bootId !== null && bootId !== saved.bootId) {
      const evidence = persistedEvidence(view.snapshot, saved.fingerprint);
      if (!evidence) {
        return move('rebootUnverified',
          '设备重启了，重启前的保存回执因此作废；而快照里没有"已保存的校准"这一项，' +
          '协议也没有别的读取证据：重启后是否还生效——未验证。' +
          '网页缓存、HTTP 200、重启前的回执都不算证据。');
      }
      if (!evidence.exact) {
        return move('rebootMismatch',
          '设备重启后上报了已保存的校准，但核对不上这一次保存的那一份' +
          (evidence.reported ? `（设备指纹 ${evidence.reported}）` : '（设备没给指纹）') +
          '：不能记成"这一次的校准重启后仍在"。');
      }
      return move('rebootVerified', '设备重启后自己上报了已保存的校准，且与这一次保存的一致。');
    }
    return info();
  }

  function line() {
    const stage = STAGES[state.stage];
    return `${stage.label}｜${state.verified ? '有回执/读取证据' : '无证据，不算通过'}：${state.reason}`;
  }

  return {request, failed, onStatus, identityChanged, line, info,
          stage: () => state.stage, verified: () => state.verified,
          pendingId: () => state.pending?.id ?? null,
          savedId: () => state.save?.id ?? null,
          savedConfirmed: () => Boolean(state.save?.confirmed),
          actions: PREVIEW_ACTIONS.concat('calibrate')};
}
