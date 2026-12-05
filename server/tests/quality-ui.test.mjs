import test, {afterEach} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {mountQuality, CONTROL_LEASE_S} from '../quality.mjs';
import {MusicClient} from '../music-client.mjs';
import {spawnSync} from 'node:child_process';

function validatePythonCommands(calls) {
  const commands = calls.filter(call => call.body?.action).map(call => call.body);
  const result = spawnSync(process.env.PYTHON || 'python', ['-c',
    'import json,sys; from app.quality_api import Command; bodies=json.load(sys.stdin); [Command.model_validate(body) for body in bodies]; print(len(bodies))'],
  {cwd: fileURLToPath(new URL('..', import.meta.url)), input: JSON.stringify(commands), encoding: 'utf8'});
  assert.equal(result.status, 0, result.stderr || String(result.error));
  assert.equal(Number(result.stdout.trim()), commands.length);
}

test('mapping help distinguishes old firmware and never invents per-key LED numbers', () => {
  const source = readFileSync(fileURLToPath(new URL('../quality.mjs', import.meta.url)), 'utf8');
  assert.match(source, /单个目标不借邻键/);
  assert.match(source, /实际校准动态处理/);
  assert.doesNotMatch(source, /新版未校准默认3灯|C8→0–2|C4→95–97/);
  assert.doesNotMatch(source, /const led = \(108 - midi\) \* 2/);
  assert.doesNotMatch(source, /两灯对应且松键熄灭/);
});

const realTimers = {setInterval: globalThis.setInterval, clearInterval: globalThis.clearInterval};
afterEach(() => Object.assign(globalThis, realTimers));

// A DOM stub small enough to read: element identity by id, children by append.
// It exists to pin the request contract and the lease behaviour, not to render.
function element(tag = 'div', id = '') {
  const node = {
    tag, id, textContent: '', className: '', title: '', value: '', type: '',
    disabled: false, hidden: false, children: [], rel: '', href: '', download: '', style: {},
    classList: {toggle() {}},
    setAttribute() {},
    append(...nodes) { node.children.push(...nodes); },
    replaceChildren(...nodes) { node.children.length = 0; node.children.push(...nodes); },
    addEventListener(name, handler) { if (name === 'click') node.onclick = handler; },
    click() {},
    get lastChild() { return node.children[node.children.length - 1]; },
  };
  return node;
}

function descendants(node, tag, found = []) {
  for (const child of node.children) {
    if (child.tag === tag) found.push(child);
    descendants(child, tag, found);
  }
  return found;
}

function root() {
  const registry = new Map();
  const node = element('section', 'quality');
  node.querySelector = selector => registry.get(selector.slice(1)) || null;
  node.querySelectorAll = selector => selector.split(',').flatMap(part => {
    const [id, tag] = part.trim().split(/\s+/);
    const container = registry.get(id.slice(1));
    if (!container) return [];
    return tag ? descendants(container, tag) : [container];
  });
  Object.defineProperty(node, 'innerHTML', {
    set(html) {
      registry.clear();
      for (const [, id] of html.matchAll(/id="([^"]+)"/g)) registry.set(id, element('div', id));
    },
  });
  return node;
}

function setup({items = [{device_id: 'pf0f5bd7685dc'}], unbound = [], options} = {}) {
  const calls = [];
  const sources = [];
  const timers = [];
  let reply = path => path.endsWith('/commands')
    ? {id: 1, action: 'start', status: 'queued', session_id: 'session-one', lease_ms: 3000}
    : {items, unbound, protocol: 1};
  const client = {
    request: async (path, options = {}) => {
      calls.push({path, options, body: options.body ? JSON.parse(options.body) : null});
      return reply(path, options);
    },
  };
  globalThis.document = {
    head: element('head'),
    visibilityState: 'visible',
    createElement: tag => element(tag),
    querySelector: () => null,
  };
  globalThis.EventSource = class {
    constructor(url) { this.url = url; sources.push(this); }
    close() { this.closed = true; }
    addEventListener(name, handler) { this[name] = handler; }
  };
  globalThis.setInterval = (fn, ms) => { timers.push({fn, ms}); return timers.length; };
  globalThis.clearInterval = id => { if (timers[id - 1]) timers[id - 1].cleared = true; };
  const container = root();
  const dispose = mountQuality(container, client, options);
  const $ = id => container.querySelector('#' + id);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  return {
    calls, sources, timers, container, dispose, $, settle, client,
    set reply(fn) { reply = fn; },
    feed: state => sources[sources.length - 1].onmessage({data: JSON.stringify(state)}),
  };
}

const online = (extra = {}) => ({
  device_id: 'pf0f5bd7685dc', online: true, age_s: 0.2, boot_id: 'boot1', protocol: 1,
  session_id: null, controls_this_session: false, device_confirmed: false, lease_ms: 0,
  command: null, interrupted: false, server_time: 1,
  snapshot: {protocol: 1, firmware: '0.1.5', keys: [], pedals: [], max_held: 0,
    input_epoch: 1, input_sequence: 4, active: false, interrupted: false},
  ...extra,
});

test('repeated 30-second SSE rotations keep renewing the same session without restarting', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  await ui.$('qc-start').onclick();
  await ui.settle();
  ui.reply = () => ({status: 'renewed', session_id: 'session-one', lease_ms: 3000});
  for (let second = 1; second <= 180; second++) {
    if (second % 30 === 0) {
      ui.sources[0].readyState = 0;
      ui.sources[0].onerror();
    }
    ui.timers[0].fn();
    await ui.settle();
    ui.feed(online({session_id: 'session-one', controls_this_session: true,
      device_confirmed: true, lease_ms: 2500}));
  }
  assert.equal(ui.calls.filter(c => c.body?.action === 'start').length, 1);
  const renewals = ui.calls.filter(c => c.body?.action === 'renew');
  assert.ok(renewals.length >= 180);
  assert.ok(renewals.every(c => c.body.session_id === 'session-one'));
  assert.equal(ui.sources.length, 1);
  ui.dispose();
});

test('renewal failure preserves a rejected start instead of requesting another start', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  await ui.$('qc-start').onclick();
  await ui.settle();
  ui.feed(online({command: {id: 1, action: 'start', status: 'rejected', session_id: 'session-one'}}));
  ui.reply = () => { const error = new Error('尚未开始或已结束'); error.code = 'no_session'; throw error; };
  ui.timers[0].fn();
  await ui.settle();
  assert.match(ui.$('qc-message').textContent, /设备拒绝开始质检/);
  assert.doesNotMatch(ui.$('qc-message').textContent, /请重新开始/);
  ui.dispose();
});

test('feedback retains transitions without claiming physical light success', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  const cmd = {id: 42, action: 'start', mode: 'off', status: 'queued'};
  ui.feed(online({command: cmd}));
  assert.match(ui.$('qc-phase').textContent, /已排队/);
  ui.feed(online({command: {...cmd, status: 'rejected'}}));
  assert.match(ui.$('qc-phase').textContent, /未上报具体拒绝原因/);
  ui.feed(online({interrupted: true}));
  assert.match(ui.$('qc-phase').textContent, /测试中断/);
  ui.feed(online({interrupted: true, command: {...cmd, action: 'stop', status: 'executed'}}));
  assert.match(ui.$('qc-phase').textContent, /已停止/);
  assert.match(ui.$('qc-events').textContent, /测试中断/);
  assert.match(ui.$('qc-events').textContent, /实体熄灭待确认/);
  assert.match(ui.$('qc-ack').textContent, /设备已执行|未知/);
  const before = ui.$('qc-events').textContent;
  ui.feed(online({interrupted: true, command: {...cmd, action: 'stop', status: 'executed'}}));
  assert.equal(ui.$('qc-events').textContent, before);
});

test('light controls require confirmed active input and disable after interruption', async () => {
  const ui = setup();
  await ui.settle();
  const owned = {session_id: 'session-one', controls_this_session: true};
  const controls = () => ui.container.querySelectorAll('#qc-modes button,#qc-colors button,#qc-colors input,#qc-color,#qc-locate-buttons button,#qc-target');
  ui.feed(online(owned));
  assert.ok(controls().every(control => control.disabled));
  const active = online({...owned, device_confirmed: true,
    snapshot: {...online().snapshot, active: true, input_connected: true, supports_locate: true}});
  ui.feed(active);
  assert.ok(controls().filter(control => !control.textContent.includes('呼吸灯')).every(control => !control.disabled));
  for (const state of [
    {...active, interrupted: true},
    {...active, snapshot: {...active.snapshot, interrupted: true}},
    {...active, snapshot: {...active.snapshot, input_connected: false}},
    {...active, snapshot: {...active.snapshot, active: false}},
  ]) {
    ui.feed(state);
    assert.ok(controls().every(control => control.disabled));
  }
  ui.dispose();
});

test('every request goes through the client prefix exactly once', async () => {
  const ui = setup();
  await ui.settle();
  assert.deepEqual(ui.calls.map(call => call.path), ['/quality/devices']);
  ui.feed(online());
  ui.$('qc-start').onclick();
  await ui.settle();
  ui.$('qc-reports').onclick();
  await ui.settle();
  const paths = ui.calls.map(call => call.path);
  assert.deepEqual(paths, ['/quality/devices', '/quality/pf0f5bd7685dc/commands', '/quality/pf0f5bd7685dc/commands', '/quality/reports']);
  assert.equal(ui.calls[2].body.action, 'renew');
  assert.equal(ui.timers[0].ms, 500);
  assert.ok(paths.every(path => !path.startsWith('/music/v1')), paths.join(' '));
  assert.equal(ui.sources[0].url, '/music/v1/quality/pf0f5bd7685dc/events');
});

test('start carries a fresh request id and no borrowed session', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.$('qc-start').onclick();
  await ui.settle();
  const started = ui.calls[1];
  assert.equal(started.options.method, 'POST');
  assert.equal(started.body.action, 'start');
  assert.equal(started.body.boot_id, 'boot1');
  assert.equal(started.body.session_id, undefined);
  assert.match(started.body.request_id, /\S/);
  const before = ui.calls.length;
  ui.$('qc-start').onclick();
  await ui.settle();
  assert.equal(ui.calls.length, before);
  assert.equal(ui.$('qc-start').disabled, true);
  ui.dispose();
});

test('renewal follows the session this browser started, not the device reply', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.$('qc-start').onclick();
  await ui.settle();
  // The device has not reported active yet; renewal must still go out.
  ui.feed(online({session_id: 'session-one', controls_this_session: true,
    snapshot: {...online().snapshot, active: false}}));
  ui.timers[0].fn();
  await ui.settle();
  const renew = ui.calls[ui.calls.length - 1];
  assert.equal(renew.body.action, 'renew');
  assert.equal(renew.body.session_id, 'session-one');
  assert.equal(renew.body.request_id, undefined);
  assert.ok(ui.timers[0].ms <= 1500, 'renewal must be well inside the three second lease');
});

test('a pending mode request does not block renewal', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.$('qc-start').onclick();
  await ui.settle();
  ui.feed(online({session_id: 'session-one', controls_this_session: true}));
  let finish;
  ui.reply = (path, options) => JSON.parse(options.body).action === 'mode'
    ? new Promise(resolve => { finish = resolve; }) : {status: 'renewed'};
  ui.container.querySelectorAll('#qc-modes button')[0].onclick();
  ui.timers[0].fn();
  await ui.settle();
  assert.equal(ui.calls.at(-1).body.action, 'renew');
  finish({status: 'queued'});
  await ui.settle();
});

test('renewal in flight does not disable controls or swallow clicks', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.$('qc-start').onclick();
  await ui.settle();
  ui.feed(online({session_id: 'session-one', controls_this_session: true}));
  let finish;
  ui.reply = (path, options) => JSON.parse(options.body).action === 'renew'
    ? new Promise(resolve => { finish = resolve; }) : {status: 'queued'};
  ui.timers[0].fn();
  ui.feed(online({session_id: 'session-one', controls_this_session: true, device_confirmed: true,
    snapshot: {...online().snapshot, active: true, input_connected: true}}));
  assert.ok(ui.container.querySelectorAll('#qc-modes button').filter(button => !button.textContent.includes('呼吸灯')).every(button => !button.disabled));
  ui.container.querySelectorAll('#qc-modes button')[0].onclick();
  await ui.settle();
  assert.equal(ui.calls.at(-1).body.action, 'mode');
  finish({status: 'renewed'});
  await ui.settle();
});

test('renewal stops when another controller owns the device', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.$('qc-start').onclick();
  await ui.settle();
  const before = ui.calls.length;
  ui.feed(online({session_id: 'someone-else', controls_this_session: false}));
  ui.timers[0].fn();
  await ui.settle();
  assert.equal(ui.calls.length, before);
  assert.match(ui.$('qc-lease').textContent, /另一处正在控制/);
});

test('a transient renewal error retries only the original session until explicitly expired', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  await ui.$('qc-start').onclick();
  await ui.settle();
  ui.feed(online({session_id: 'session-one', controls_this_session: true}));
  ui.reply = () => { throw new TypeError('Failed to fetch'); };
  ui.timers[0].fn();
  await ui.settle();
  assert.match(ui.$('qc-message').textContent, /重试原会话/);
  const before = ui.calls.length;
  ui.reply = () => ({status: 'renewed'});
  ui.timers[0].fn();
  await ui.settle();
  assert.equal(ui.calls.length, before + 1);
  assert.equal(ui.calls.at(-1).body.action, 'renew');
  assert.equal(ui.calls.at(-1).body.session_id, 'session-one');
  ui.reply = () => { throw Object.assign(new Error('expired'), {status: 409, code: 'lease_expired'}); };
  ui.timers[0].fn();
  await ui.settle();
  const ended = ui.calls.length;
  ui.timers[0].fn();
  await ui.settle();
  assert.equal(ui.calls.length, ended);
  assert.equal(ui.calls.filter(call => call.body?.action === 'start').length, 1);
  ui.dispose();
});

for (const response of [
  {ok: false, status: 503, json: async () => ({code: 'service_unavailable'})},
  {ok: false, status: 502, json: async () => { throw new SyntaxError('HTML gateway page'); }},
]) {
  test(`real MusicClient ${response.status} renewal preserves the original session`, async () => {
    const ui = setup();
    await ui.settle();
    ui.feed(online());
    await ui.$('qc-start').onclick();
    await ui.settle();
    const transport = new MusicClient(async () => response);
    ui.reply = (path, options) => transport.request(path, options);
    ui.timers[0].fn();
    await ui.settle();
    assert.match(ui.$('qc-message').textContent, /重试原会话/);
    const before = ui.calls.length;
    ui.reply = () => ({status: 'renewed'});
    ui.timers[0].fn();
    await ui.settle();
    assert.equal(ui.calls.length, before + 1);
    assert.equal(ui.calls.at(-1).body.session_id, 'session-one');
    assert.equal(ui.calls.filter(call => call.body?.action === 'start').length, 1);
    ui.dispose();
  });
}

for (const status of [401, 403]) {
  test(`non-JSON HTTP ${status} ends renewal instead of retrying authorization forever`, async () => {
    const ui = setup();
    await ui.settle();
    ui.feed(online());
    await ui.$('qc-start').onclick();
    await ui.settle();
    const transport = new MusicClient(async () => ({ok: false, status,
      json: async () => { throw new SyntaxError('HTML denial'); }}));
    ui.reply = (path, options) => transport.request(path, options);
    ui.timers[0].fn();
    await ui.settle();
    const before = ui.calls.length;
    ui.timers[0].fn();
    await ui.settle();
    assert.equal(ui.calls.length, before);
    ui.dispose();
  });
}

test('a rejected renewal drops the session instead of looping', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.$('qc-start').onclick();
  await ui.settle();
  ui.feed(online({session_id: 'session-one', controls_this_session: true}));
  ui.reply = () => { throw Object.assign(new Error('租约已过期'), {status: 409, code: 'lease_expired'}); };
  ui.timers[0].fn();
  await ui.settle();
  const after = ui.calls.length;
  ui.timers[0].fn();
  await ui.settle();
  assert.equal(ui.calls.length, after);
  assert.match(ui.$('qc-message').textContent, /租约已过期/);
});

test('light controls stay disabled until this browser holds the session', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  const modes = ui.container.querySelectorAll('#qc-modes button');
  assert.equal(modes.length, 8);
  assert.ok(modes.every(button => button.disabled));
  ui.feed(online({session_id: 'session-one', controls_this_session: true, lease_ms: 3000,
    device_confirmed: true, snapshot: {...online().snapshot, active: true, input_connected: true}}));
  assert.ok(modes.slice(0, 7).every(button => !button.disabled));
  assert.equal(modes[7].disabled, true, '呼吸灯仅在支持的本地会话开放');
  ui.feed(online({online: false, session_id: 'session-one', controls_this_session: true}));
  assert.ok(modes.every(button => button.disabled));
});

test('a dropped event stream stops the page claiming the device is live', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online({session_id: 'session-one', controls_this_session: true}));
  assert.equal(ui.$('qc-online').textContent, '设备在线 · 钢琴 USB 状态未上报');
  assert.equal(ui.$('qc-start').disabled, true);
  ui.sources[0].readyState = 0;
  ui.sources[0].onerror();
  assert.match(ui.$('qc-online').textContent, /状态未知/);
  assert.equal(ui.$('qc-age').textContent, '状态已过期');
  assert.equal(ui.$('qc-start').disabled, true);
  assert.ok(ui.container.querySelectorAll('#qc-modes button').every(button => button.disabled));
  assert.match(ui.$('qc-message').textContent, /重连/);
  ui.feed(online({session_id: 'session-one', controls_this_session: true}));
  assert.equal(ui.$('qc-online').textContent, '设备在线 · 钢琴 USB 状态未上报');
  assert.equal(ui.$('qc-start').disabled, true);
});

test('mode commands send the bounded colour and the live session', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.$('qc-start').onclick();
  await ui.settle();
  ui.feed(online({session_id: 'session-one', controls_this_session: true}));
  ui.container.querySelectorAll('#qc-modes button')[5].onclick();
  await ui.settle();
  const sent = ui.calls[ui.calls.length - 1];
  assert.equal(sent.body.action, 'mode');
  assert.equal(sent.body.mode, 'random');
  assert.deepEqual(sent.body.color, [0, 4, 4]);
  assert.equal(sent.body.session_id, 'session-one');
  ui.container.querySelectorAll('#qc-colors button').find(button => button.textContent === '红').onclick();
  await ui.settle();
  assert.deepEqual(ui.calls[ui.calls.length - 1].body.color, [4, 0, 0]);
});

test('key mapping button sends physical echo mode for the owned device at low brightness', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  await ui.$('qc-start').onclick();
  await ui.settle();
  ui.feed(online({session_id: 'session-one', controls_this_session: true, device_confirmed: true,
    snapshot: {...online().snapshot, active: true, input_connected: true}}));
  const echo = ui.container.querySelectorAll('#qc-modes button').find(button => button.textContent === '按键回显 / 键位验位');
  assert.ok(echo && !echo.disabled);
  await echo.onclick();
  await ui.settle();
  const sent = ui.calls.at(-1);
  assert.equal(sent.path, '/quality/pf0f5bd7685dc/commands');
  assert.equal(sent.body.action, 'mode');
  assert.equal(sent.body.mode, 'echo');
  assert.equal(sent.body.session_id, 'session-one');
  assert.deepEqual(sent.body.color, [0, 4, 4]);
  ui.feed(online({online: false}));
  assert.equal(echo.disabled, true);
  ui.dispose();
});

test('leaving the tab closes the stream, stops renewal and asks for darkness', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.$('qc-start').onclick();
  await ui.settle();
  const before = ui.calls.length;
  ui.dispose();
  await ui.settle();
  assert.equal(ui.sources[0].closed, true);
  assert.equal(ui.timers[0].cleared, true);
  const stop = ui.calls[before];
  assert.equal(stop.body.action, 'stop');
  assert.match(stop.body.request_id, /\S/);
  ui.timers[0].fn();
  await ui.settle();
  assert.equal(ui.calls.length, before + 1);
});

test('switching devices releases the previous session before connecting', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  await ui.$('qc-start').onclick();
  await ui.settle();
  ui.feed(online({session_id: 'session-one', controls_this_session: true}));
  await ui.$('qc-device').onchange({target: {value: 'second-device'}});
  const stop = ui.calls.find(call => call.body?.action === 'stop');
  assert.equal(stop.path, '/quality/pf0f5bd7685dc/commands');
  assert.equal(stop.body.session_id, 'session-one');
  assert.equal(ui.sources[0].closed, true);
  assert.equal(ui.sources[1].url, '/music/v1/quality/second-device/events');
  ui.dispose();
});

test('USB connection is separate from device online and gates start', async () => {
  const ui = setup();
  await ui.settle();
  const state = online();
  state.snapshot.input_connected = false;
  ui.feed(state);
  assert.match(ui.$('qc-online').textContent, /设备在线.*USB 未连接/);
  assert.equal(ui.$('qc-start').disabled, true);
  assert.match(ui.$('qc-phase').textContent, /等待输入连接恢复/);
  state.snapshot.input_connected = true;
  ui.feed(state);
  assert.match(ui.$('qc-online').textContent, /USB 已连接/);
  assert.equal(ui.$('qc-start').disabled, false);
  delete state.snapshot.input_connected;
  ui.feed(state);
  assert.match(ui.$('qc-online').textContent, /状态未上报/);
  ui.dispose();
});

test('no bound device offers binding instead of pretending to test', async () => {
  const ui = setup({items: [], unbound: [{device_id: 'pdeadbeef1234', age_s: 1}]});
  await ui.settle();
  assert.equal(ui.sources.length, 0);
  assert.match(ui.$('qc-message').textContent, /没有可用的已绑定设备/);
  assert.equal(ui.$('qc-bind').hidden, false);
  ui.$('qc-bind-list').children[0].onclick();
  await ui.settle();
  const bind = ui.calls[1];
  assert.equal(bind.path, '/quality/bindings');
  assert.deepEqual(bind.body, {device_id: 'pdeadbeef1234'});
});


// 一次卡住的续租不能把 3 秒租约耗光：到预算就放弃，让下一个周期重新续租。
test('a stalled renewal is abandoned so the next tick can still renew in the lease window', async () => {
  const realSetTimeout = globalThis.setTimeout;
  const realClearTimeout = globalThis.clearTimeout;
  const pending = [];
  globalThis.setTimeout = (fn, ms) => { pending.push({fn, ms}); return pending.length; };
  globalThis.clearTimeout = () => {};
  try {
    const ui = setup();
    await ui.settle();
    ui.feed(online());
    await ui.$('qc-start').onclick();
    await ui.settle();
    ui.feed(online({session_id: 'session-one', controls_this_session: true, lease_ms: 3000}));

    ui.reply = (path, options) => new Promise((resolve, reject) => {
      options.signal?.addEventListener('abort', () => {
        // Native fetch rejects with DOMException.code=20, not a plain Error.
        reject(new DOMException('aborted', 'AbortError'));
      });
    });

    const before = ui.calls.length;
    ui.timers[0].fn();
    await ui.settle();
    assert.equal(ui.calls.length, before + 1, '第一次续租已发出');
    const stall = pending.at(-1);
    assert.equal(stall.ms, 1200, '续租预算必须小于 3 秒租约');

    // 请求还卡着时不叠加第二个续租。
    ui.timers[0].fn();
    await ui.settle();
    assert.equal(ui.calls.length, before + 1, '在途续租期间不重复发送');

    // 到预算放弃，下一个周期必须能重新续租，而且仍用同一个会话。
    stall.fn();
    await ui.settle();
    assert.match(ui.$('qc-message').textContent, /正在重试原会话/);
    ui.reply = () => ({status: 'renewed', session_id: 'session-one', lease_ms: 3000});
    ui.timers[0].fn();
    await ui.settle();
    assert.equal(ui.calls.length, before + 2, '放弃后下一个周期重新续租');
    assert.equal(ui.calls.at(-1).body.session_id, 'session-one');
    assert.equal(ui.calls.at(-1).body.action, 'renew');
    ui.dispose();
  } finally {
    globalThis.setTimeout = realSetTimeout;
    globalThis.clearTimeout = realClearTimeout;
  }
});

// 普通命令使用更宽预算，但HTTP超时不是设备执行结果。
test('ordinary commands have bounded waits and renewals retain a shorter budget', async () => {
  const realSetTimeout = globalThis.setTimeout;
  const realClearTimeout = globalThis.clearTimeout;
  const pending = [];
  globalThis.setTimeout = (fn, ms) => { pending.push({fn, ms}); return pending.length; };
  globalThis.clearTimeout = () => {};
  try {
    const ui = setup();
    await ui.settle();
    ui.feed(online());
    await ui.$('qc-start').onclick();
    await ui.settle();
    const start = ui.calls.find(call => call.body?.action === 'start');
    assert.ok(start.options.signal, '普通命令也有有界等待');
    const renew = ui.calls.find(call => call.body?.action === 'renew');
    assert.notEqual(renew.options.signal, undefined, '续租带中止预算');
    assert.deepEqual(pending.map(item => item.ms), [5000, 1200], '普通命令与续租分别使用预算');
    ui.feed(online({session_id: 'session-one', controls_this_session: true, lease_ms: 3000}));
    await ui.$('qc-stop').onclick();
    await ui.settle();
    const stop = ui.calls.find(call => call.body?.action === 'stop');
    assert.ok(stop.options.signal, '停止也有超时，但超时不能宣告已经停止');
    ui.dispose();
  } finally {
    globalThis.setTimeout = realSetTimeout;
    globalThis.clearTimeout = realClearTimeout;
  }
});


// 踏板行程条：按原始值画深度，没收到消息时保持空槽，不假装归零。
test('pedal travel meter reflects the raw value without inventing a reading', async () => {
  const ui = setup();
  await ui.settle();
  const pedals = ui.$('qc-pedals').children;
  assert.equal(pedals.length, 3);
  // 结构：标签、行程条、文字行；文字行必须仍在最后，render 靠 lastChild 更新它。
  const [label, meter, text] = pedals[0].children;
  assert.equal(label.tag, 'b');
  assert.equal(meter.className, 'qc-pedal-meter');
  assert.equal(text.tag, 'span');
  assert.equal(pedals[0].lastChild, text);
  const fill = meter.children[0];
  assert.equal(fill.className, 'qc-pedal-fill');

  // 没有快照时保持空槽。
  ui.feed(online());
  assert.equal(fill.style.height, '0%');
  assert.match(pedals[0].lastChild.textContent, /未检测到/);

  // 踩到底。
  ui.feed(online({snapshot: {...online().snapshot,
    pedals: [{held: true, complete: false, value: 127, presses: 1, releases: 0, messages: 1},
             {held: false, complete: false, value: 0, presses: 0, releases: 0, messages: 0},
             {held: false, complete: false, value: 0, presses: 0, releases: 0, messages: 0}]}}));
  assert.equal(fill.style.height, '100%');
  assert.match(pedals[0].lastChild.textContent, /踩下/);

  // 半程。
  ui.feed(online({snapshot: {...online().snapshot,
    pedals: [{held: true, complete: false, value: 64, presses: 1, releases: 0, messages: 2},
             {held: false, complete: false, value: 0, presses: 0, releases: 0, messages: 0},
             {held: false, complete: false, value: 0, presses: 0, releases: 0, messages: 0}]}}));
  assert.equal(fill.style.height, '50%');
  ui.dispose();
});

// 从曲库点"用真琴开始跟弹"带进来的意图。人是来弹琴的，不该再被要求
// 到这一页把"取控制权、选同一首、开跟弹"重做一遍。
const PLAY = {play: {revision_id: 'rev-1', title: '小星星', duration_us: 60000000}};

function playReplies(ui, {mode = 'off', assigned = true} = {}) {
  ui.reply = (path, options = {}) => {
    if (path.endsWith('/commands')) {
      return {id: 1, action: JSON.parse(options.body).action, status: 'queued',
              session_id: 'session-one', lease_ms: 3000};
    }
    if (path === '/scores') return {items: [{revision_id: 'rev-1', title: '小星星'}]};
    if (path.startsWith('/revisions/')) return {preview: {timeline: {duration_us: 60000000}}};
    if (path.includes('/assignment')) {
      if (!assigned) { const error = new Error('拒绝'); error.status = 409; error.code = 'practice_span_too_long'; throw error; }
      return {group_count: 120, page_count: 1, title: '小星星', max_groups: 3000};
    }
    return {items: [{device_id: 'pf0f5bd7685dc'}], unbound: [], protocol: 1, snapshot: {mode}};
  };
}

const following = (extra = {}, snapshot = {}) => online({
  session_id: 'session-one', controls_this_session: true, device_confirmed: true, lease_ms: 2500,
  snapshot: {...online().snapshot, supports_follow: true, input_connected: true, ...snapshot},
  ...extra,
});

async function settle(ui, times = 8) {
  for (let i = 0; i < times; i++) await ui.settle();
}

test('曲库带来的一首：先指派，再取控制权，再开跟弹', async () => {
  const ui = setup({options: PLAY});
  await ui.settle();
  playReplies(ui);
  // 第一条状态：设备在线、支持跟弹 —— 该指派了。
  ui.feed(following({session_id: null, controls_this_session: false, device_confirmed: false}));
  await settle(ui);
  const put = ui.calls.find(c => c.options.method === 'PUT' && c.path.includes('/assignment'));
  assert.ok(put, '没有指派曲子');
  assert.deepEqual(put.body, {revision_id: 'rev-1', a_us: 0, b_us: 60000000});
  // 指派完才该去要控制权，不是同时。
  ui.feed(following({session_id: null, controls_this_session: false, device_confirmed: false}));
  await settle(ui);
  assert.equal(ui.calls.filter(c => c.body?.action === 'start').length, 1);
  // 设备确认了控制权才发跟弹。
  ui.feed(following());
  await settle(ui);
  const mode = ui.calls.find(c => c.body?.action === 'mode');
  assert.equal(mode.body.mode, 'follow');
  ui.dispose();
});

test('设备没报出跟弹模式就不宣布已经开始', async () => {
  const ui = setup({options: PLAY});
  await ui.settle();
  playReplies(ui);
  const pending = following({session_id: null, controls_this_session: false, device_confirmed: false});
  ui.feed(pending);          // 指派
  await settle(ui);
  ui.feed(pending);          // 取控制权
  await settle(ui);
  ui.feed(following());      // 发跟弹
  await settle(ui);
  ui.feed(following({}, {mode: 'off'}));
  await settle(ui);
  assert.doesNotMatch(ui.$('qc-focus-note').textContent, /跟弹已开始/);
  ui.feed(following({}, {mode: 'follow'}));
  await settle(ui);
  assert.match(ui.$('qc-focus-note').textContent, /跟弹已开始/);
  ui.dispose();
});

test('指派被拒就停下说原因，不继续去要控制权', async () => {
  const ui = setup({options: PLAY});
  await ui.settle();
  playReplies(ui, {assigned: false});
  ui.feed(following({session_id: null, controls_this_session: false, device_confirmed: false}));
  await settle(ui);
  ui.feed(following({session_id: null, controls_this_session: false, device_confirmed: false}));
  await settle(ui);
  assert.equal(ui.calls.filter(c => c.body?.action === 'start').length, 0);
  assert.match(ui.$('qc-focus-note').textContent, /超出设备一次装得下的长度/);
  ui.dispose();
});

test('专注跟弹只留选曲那一张卡，工具点一下全部展开', async () => {
  const ui = setup({options: PLAY});
  await ui.settle();
  for (const id of ['qc-step-01', 'qc-step-02', 'qc-step-03', 'qc-step-04', 'qc-step-05', 'qc-step-07']) {
    assert.equal(ui.$(id).hidden, true, id + ' 应当先收起来');
  }
  assert.equal(ui.$('qc-step-06').hidden, false, '选曲和跟弹进度必须留着');
  assert.equal(ui.$('qc-focus').hidden, false);
  // 留下的那一张卡只讲进度，不再是"选曲"。
  assert.equal(ui.$('qc-step-06-title').textContent, '跟弹进度');
  assert.equal(ui.$('qc-step-06-note').hidden, true);
  const named = label => ui.$('qc-focus-buttons').children.find(b => b.textContent.includes(label));
  named('显示全部质检工具').onclick();
  for (const id of ['qc-step-01', 'qc-step-05', 'qc-step-07']) {
    assert.equal(ui.$(id).hidden, false, id + ' 展开后应当看得见');
  }
  assert.equal(ui.$('qc-step-06-title').textContent, '选曲：这台琴练哪一首');
  ui.dispose();
});

// 弹琴的人要的是"停"。"停止并请求全灭"是质检的说法，摆在琴边不好认。
test('专注跟弹里有一个说人话的停止，走的是同一条停止命令', async () => {
  const ui = setup({options: PLAY});
  await ui.settle();
  playReplies(ui);
  const pending = following({session_id: null, controls_this_session: false, device_confirmed: false});
  ui.feed(pending);
  await settle(ui);
  ui.feed(pending);
  await settle(ui);
  ui.feed(following());
  await settle(ui);
  const stop = ui.$('qc-focus-buttons').children.find(b => b.textContent.includes('停止跟弹'));
  assert.ok(stop, '专注跟弹里必须有一个停止');
  // 两个"停止"摆在一起只会让人犹豫按哪个。
  assert.equal(ui.$('qc-stop').hidden, true, '质检那句停止要随工具一起收起来');
  stop.onclick();
  await settle(ui);
  assert.ok(ui.calls.some(c => c.body?.action === 'stop'), '停止要真的发出去');
  assert.match(ui.$('qc-focus-note').textContent, /灯会全灭/);
  // 停了之后不该又自己把跟弹开回来。
  const before = ui.calls.filter(c => c.body?.action === 'mode').length;
  ui.feed(following({}, {mode: 'off'}));
  await settle(ui);
  assert.equal(ui.calls.filter(c => c.body?.action === 'mode').length, before);
  ui.dispose();
});

// 这一页九张卡三十几个按钮，绝大多数是一次性的硬件检查。平常进来只要两件事：
// 看琴连着没有、挑一首开始弹。所以默认就收起来——但**不能**因此自作主张去取控制权。
test('默认显示硬件质检，隐藏高级工具且不自动取控制权', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(following({session_id: null, controls_this_session: false, device_confirmed: false}));
  await settle(ui);
  assert.equal(ui.calls.filter(c => c.body?.action === 'start').length, 0, '没带曲子就别自己开始');
  assert.equal(ui.$('qc-step-01').hidden, false, '输入检查要留着');
  for (const id of ['qc-step-02', 'qc-step-03', 'qc-step-04']) {
    assert.equal(ui.$(id).hidden, false, id + ' 是默认质检工具');
  }
  for (const id of ['qc-step-05', 'qc-step-06', 'qc-step-07']) {
    assert.equal(ui.$(id).hidden, true, id + ' 是高级工具');
  }
  // 选曲那张卡平常仍然是"选曲"，不是"跟弹进度"——那是带着曲子进来才有的样子。
  assert.equal(ui.$('qc-step-06-title').textContent, '选曲：这台琴练哪一首');
  assert.equal(ui.$('qc-stop').hidden, false, '平常这一页还是要有停止');
  const expand = ui.$('qc-focus-buttons').children.find(b => b.textContent.includes('显示全部质检工具'));
  assert.ok(expand, '要有一个把工具全展开的出口');
  expand.onclick();
  for (const id of ['qc-step-02', 'qc-step-05', 'qc-step-07']) {
    assert.equal(ui.$(id).hidden, false, id + ' 展开后应当看得见');
  }
  ui.$('qc-focus-buttons').children.find(b => b.textContent === '收起高级工具').onclick();
  assert.equal(ui.$('qc-step-05').hidden, true);
  assert.equal(ui.$('qc-step-03').hidden, false);
  ui.dispose();
});

test('专注跟弹那一条在模板里默认是收起的', () => {
  // DOM 替身只认 id、不认 HTML 属性，所以这一条读模板本身。
  const source = readFileSync(fileURLToPath(new URL('../quality.mjs', import.meta.url)), 'utf8');
  assert.match(source, /id="qc-focus" hidden/);
});

// 练琴就是反复弹同一段。装机固件每次进跟弹都会把整首重新载入
// （piano_input.c 的 follow_start 先 quality_follow_load 再 begin，
// quality_follow_test.c 第 12 条钉住载入会回到第 1 组），所以再发一次
// 跟弹模式就是"从头再来"——不重新指派，也不重下曲子。
test('从头再来只是再发一次跟弹模式，不重新指派也不重下曲子', async () => {
  const ui = setup({options: PLAY});
  await ui.settle();
  playReplies(ui);
  const pending = following({session_id: null, controls_this_session: false, device_confirmed: false});
  ui.feed(pending); await settle(ui);
  ui.feed(pending); await settle(ui);
  ui.feed(following()); await settle(ui);
  ui.feed(following({}, {mode: 'follow'})); await settle(ui);
  const puts = ui.calls.filter(c => c.options.method === 'PUT').length;
  const modes = ui.calls.filter(c => c.body?.action === 'mode').length;
  ui.$('qc-focus-buttons').children.find(b => b.textContent.includes('从头再来')).onclick();
  await settle(ui);
  assert.equal(ui.calls.filter(c => c.options.method === 'PUT').length, puts, '不该再指派一次');
  assert.equal(ui.calls.filter(c => c.body?.action === 'mode').length, modes + 1);
  assert.equal(ui.calls.at(-1).body.mode, 'follow');
  ui.dispose();
});

test('设备拒绝从头再来时说出来，因为它连跟弹一起停了', async () => {
  const ui = setup({options: PLAY});
  await ui.settle();
  playReplies(ui);
  const pending = following({session_id: null, controls_this_session: false, device_confirmed: false});
  ui.feed(pending); await settle(ui);
  ui.feed(pending); await settle(ui);
  ui.feed(following()); await settle(ui);
  ui.feed(following({}, {mode: 'follow', follow: {index: 12, total: 40, notes: 1, wrong: 0, wrong_total: 0}}));
  await settle(ui);
  ui.$('qc-focus-buttons').children.find(b => b.textContent.includes('从头再来')).onclick();
  await settle(ui);
  ui.feed(following({command: {id: 9, action: 'mode', mode: 'follow', status: 'rejected'}},
    {mode: 'follow', follow: {index: 12, total: 40, notes: 1, wrong: 0, wrong_total: 0}}));
  await settle(ui);
  assert.match(ui.$('qc-focus-note').textContent, /拒绝了从头再来/);
  assert.match(ui.$('qc-focus-note').textContent, /手还按在键上/);
  ui.dispose();
});

test('回到第 1 组才说回到了第 1 组', async () => {
  const ui = setup({options: PLAY});
  await ui.settle();
  playReplies(ui);
  const pending = following({session_id: null, controls_this_session: false, device_confirmed: false});
  ui.feed(pending); await settle(ui);
  ui.feed(pending); await settle(ui);
  ui.feed(following()); await settle(ui);
  const midway = {mode: 'follow', follow: {index: 12, total: 40, notes: 1, wrong: 0, wrong_total: 3}};
  ui.feed(following({}, midway)); await settle(ui);
  ui.$('qc-focus-buttons').children.find(b => b.textContent.includes('从头再来')).onclick();
  await settle(ui);
  ui.feed(following({}, midway));          // 设备还没回到第一组
  await settle(ui);
  assert.doesNotMatch(ui.$('qc-focus-note').textContent, /已经回到第 1 组/);
  ui.feed(following({}, {mode: 'follow', follow: {index: 0, total: 40, notes: 1, wrong: 0, wrong_total: 0}}));
  await settle(ui);
  assert.match(ui.$('qc-focus-note').textContent, /已经回到第 1 组/);
  ui.dispose();
});

// 用户那次"一堆 bug"，设备日志里其实是：同步成串超时 → 3 秒租约撑不住 →
// 会话卡在中断 → 开始质检那条命令没被取走就过期。页面当时什么都没说，
// 于是看起来就是软件坏了。页面看得见这两件事，就该数出来讲清楚。
test('续租超时只报告证据，不武断归因页面或网络', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  await ui.$('qc-start').onclick();
  await ui.settle();
  assert.match(ui.$('qc-link').textContent, /链路正常/);
  ui.reply = () => { const error = new Error('timeout'); error.name = 'AbortError'; throw error; };
  for (let i = 0; i < 3; i++) { ui.timers[0].fn(); await ui.settle(); }
  ui.feed(online({session_id: 'session-one', controls_this_session: true, device_confirmed: true}));
  assert.match(ui.$('qc-link').textContent, /通信待核查/);
  assert.match(ui.$('qc-link').textContent, /3 次续租超时/);
  assert.match(ui.$('qc-link').textContent, /原因未确定/);
  assert.doesNotMatch(ui.$('qc-link').textContent, /不是页面的问题/);
  ui.dispose();
});

// 0923：手机和琴常在同一条差 Wi-Fi 上，浏览器↔服务端这条线也会被成串超时吃掉，
// 不能只有设备侧有宽限。下面三条用一个迷你的"服务端"模拟 CONTROL_LEASE_S 的判定：
// 宽限只在续租真正到达服务端时才续期（"上一次成功联系"），期间丢的请求不算数。
// 会话是否存活完全由服务端回执决定——页面自己不计时判断掉线，这里只是核对
// 页面在两种回执下的反应都对，并用宽限=0反证这两条测试真的在测宽限本身。
function burstServer(graceS) {
  const state = {now: 0, controlExpires: null, session: 'session-burst', failing: null};
  const reply = (path, options) => {
    if (!path.endsWith('/commands')) return {items: [{device_id: 'pf0f5bd7685dc'}], unbound: [], protocol: 1};
    const body = JSON.parse(options.body);
    if (body.action === 'start') {
      state.controlExpires = state.now + graceS;
      return {id: 1, action: 'start', status: 'queued', session_id: state.session,
        lease_ms: Math.max(0, Math.round((state.controlExpires - state.now) * 1000))};
    }
    if (body.action === 'renew') {
      if (state.failing && state.failing()) {
        const error = new Error('timeout');
        error.name = 'AbortError';
        throw error;
      }
      if (state.now >= state.controlExpires) {
        const error = new Error('租约已过期');
        error.status = 409;
        error.code = 'lease_expired';
        throw error;
      }
      state.controlExpires = state.now + graceS;
      return {status: 'renewed', session_id: state.session, device_confirmed: true,
        lease_ms: Math.round((state.controlExpires - state.now) * 1000)};
    }
    throw Object.assign(new Error('burstServer 未实现该动作'), {status: 500});
  };
  return {state, reply};
}

async function startIntoBurst(ui, mock) {
  ui.reply = mock.reply;
  await ui.$('qc-start').onclick();
  await ui.settle();
  ui.feed(online({session_id: mock.state.session, controls_this_session: true, device_confirmed: true}));
}

// 每 tick 代表一次 500ms 续租周期；failing() 为真时这次请求视为丢在路上，不到服务端，
// 宽限截止时间不因此推迟——这正是"从上一次成功联系算起"的宽限语义。
async function tick(ui, mock, seconds = 0.5) {
  mock.state.now += seconds;
  ui.timers[0].fn();
  await ui.settle();
}

test('浏览器续租扛住 10 秒内的一串超时，会话不掉（10 秒宽限与设备/服务端一致）', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  const mock = burstServer(CONTROL_LEASE_S);
  await startIntoBurst(ui, mock);

  // 连续 15 次续租都丢在路上：15 * 0.5s = 7.5s，仍在 10 秒宽限内。
  mock.state.failing = () => true;
  for (let i = 0; i < 15; i++) await tick(ui, mock);
  assert.match(ui.$('qc-link').textContent, /15 次续租超时/);
  assert.doesNotMatch(ui.$('qc-message').textContent, /控制租约已过期/);

  // 链路恢复：下一次续租终于到达服务端，此时仍在宽限内，会话延续。
  mock.state.failing = () => false;
  await tick(ui, mock);
  assert.doesNotMatch(ui.$('qc-message').textContent, /控制租约已过期|请重新开始质检/);
  assert.equal(ui.calls.at(-1).body.action, 'renew');
  assert.equal(ui.calls.at(-1).body.session_id, 'session-burst', '会话没有被换掉或清空');
  ui.dispose();
});

test('浏览器续租超过 10 秒宽限才恢复，服务端已判过期，页面如实报告并停止续租', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  const mock = burstServer(CONTROL_LEASE_S);
  await startIntoBurst(ui, mock);

  // 连续 25 次续租丢在路上：25 * 0.5s = 12.5s，超过 10 秒宽限。
  mock.state.failing = () => true;
  for (let i = 0; i < 25; i++) await tick(ui, mock);

  // 链路恢复，但服务端早已把租约算作过期。
  mock.state.failing = () => false;
  await tick(ui, mock);
  assert.match(ui.$('qc-message').textContent, /控制租约已过期，请重新开始质检/);

  // 会话已经清空：下一个续租周期不再发请求，不是"看起来正常其实没续上"。
  const before = ui.calls.length;
  await tick(ui, mock);
  assert.equal(ui.calls.length, before, '会话已判定结束后不应再自动续租');
  ui.dispose();
});

// 反证：把宽限直接设成 0（不是与设备/服务端一致的 10 秒），同一套"丢一次、再恢复"的
// 剧本必须立刻判定过期。证明上面两条测试确实在测宽限值本身，不是摆设——真的把
// CONTROL_LEASE_S 改小也会让第一条测试变红。
test('反证：宽限为 0 时，哪怕只丢一次续租也会立刻判定过期', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  const mock = burstServer(0);
  await startIntoBurst(ui, mock);

  mock.state.failing = () => true;
  await tick(ui, mock);
  mock.state.failing = () => false;
  await tick(ui, mock);
  assert.match(ui.$('qc-message').textContent, /控制租约已过期，请重新开始质检/);
  ui.dispose();
});

test('命令没被取走就过期，也算链路账上', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.feed(online({command: {id: 7, action: 'start', status: 'expired'}}));
  assert.match(ui.$('qc-link').textContent, /1 条命令没送到就过期/);
  // 同一条命令重复上报不能重复计数。
  ui.feed(online({command: {id: 7, action: 'start', status: 'expired'}}));
  assert.match(ui.$('qc-link').textContent, /1 条命令没送到就过期/);
  ui.dispose();
});

test('本地模式能力闸门、60秒请求、断网后台与退出不误停', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  assert.equal(ui.$('qc-local-start').disabled, true);
  await ui.$('qc-local-start').onclick();
  assert.equal(ui.calls.filter(c => c.body?.action === 'start').length, 0);
  const snapshot = {...online().snapshot, supports_local_test: true, supports_breath: true};
  ui.feed(online({snapshot}));
  assert.equal(ui.$('qc-local-start').disabled, false);
  await ui.$('qc-local-start').onclick();
  const start = ui.calls.find(c => c.body?.action === 'start');
  assert.equal(start.body.local_test, true);
  assert.equal(Object.hasOwn(start.body, 'duration_s'), false);
  assert.equal(ui.calls.filter(c => c.body?.action === 'renew').length, 1);
  ui.feed(online({session_id: 'session-one', controls_this_session: true, device_confirmed: true,
    snapshot: {...snapshot, local_test: true, active: true, local_remaining_ms: 60000}}));
  await ui.settle();
  assert.equal(ui.calls.filter(call => call.body?.action === 'mode').length, 0,
    '本地start由设备直接echo，确认后不可补发冗余mode');
  const keyScan = ui.$('qc-modes').children[4];
  assert.equal(keyScan.disabled, false);
  await keyScan.onclick();
  assert.equal(ui.calls.at(-1).body.mode, 'key_scan');
  const afterChoice = ui.calls.length;
  ui.feed(online({session_id: 'session-one', controls_this_session: true, device_confirmed: true,
    snapshot: {...snapshot, local_test: true, active: true, mode: 'echo', local_remaining_ms: 0}}));
  ui.timers[0].fn();
  await ui.settle();
  assert.equal(ui.calls.length, afterChoice, '迟到echo快照及零秒active不能覆盖首选模式或恢复续租');
  assert.match(ui.$('qc-local-status').textContent, /设备已确认本地测试运行/);
  const breath = ui.$('qc-modes').children.at(-1);
  assert.equal(breath.disabled, false);
  await breath.onclick();
  assert.equal(ui.calls.at(-1).body.mode, 'breath');
  const beforeIllegal = ui.calls.length;
  for (const index of [1, 5, 6]) {
    const illegal = ui.$('qc-modes').children[index];
    assert.equal(illegal.disabled, true);
    await illegal.onclick();
  }
  assert.equal(ui.calls.length, beforeIllegal);
  validatePythonCommands(ui.calls);
  globalThis.document.visibilityState = 'hidden';
  ui.timers[0].fn();
  ui.sources[0].onerror();
  assert.match(ui.$('qc-message').textContent, /可能仍在运行.*未知/);
  assert.match(ui.$('qc-local-status').textContent, /状态未知/);
  const before = ui.calls.length;
  ui.dispose();
  await ui.settle();
  assert.equal(ui.calls.length, before, '退出本地模式页面不能补发stop');
});

test('亮度仅发独立brightness，不重发locate或模式', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  await ui.$('qc-start').onclick();
  const state = online({session_id: 'session-one', controls_this_session: true, device_confirmed: true,
    snapshot: {...online().snapshot, active: true, mode: 'locate', supports_brightness: true}});
  ui.feed(state);
  const level = ui.$('qc-brightness').children.find(child => child.textContent === '亮');
  assert.equal(level.disabled, false);
  level.onclick();
  await new Promise(resolve => setTimeout(resolve, 180));
  await ui.settle();
  assert.equal(ui.calls.at(-1).body.action, 'brightness');
  validatePythonCommands(ui.calls);
  assert.equal(ui.calls.at(-1).body.brightness, 8);
  assert.equal(ui.calls.at(-1).body.mode, undefined);
  ui.feed({...state, snapshot: {...state.snapshot, supports_brightness: false}});
  assert.equal(level.disabled, true);
  const before = ui.calls.length;
  level.onclick();
  await ui.settle();
  assert.equal(ui.calls.length, before, '旧固件不可收到新命令');
  ui.dispose();
});

test('普通命令超时结果未知，stop越过busy，迟到start不能复活会话', async () => {
  const original = {setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout};
  const budgets = [];
  globalThis.setTimeout = (fn, ms) => { budgets.push({fn, ms}); return budgets.length; };
  globalThis.clearTimeout = () => {};
  try {
    const ui = setup();
    await ui.settle();
    ui.feed(online());
    let finishStart;
    ui.reply = (path, options) => JSON.parse(options.body).action === 'start'
      ? new Promise(resolve => { finishStart = resolve; }) : {online: true};
    const pendingStart = ui.$('qc-start').onclick();
    await ui.$('qc-stop').onclick();
    assert.equal(ui.calls.at(-1).body.action, 'stop');
    finishStart({session_id: 'late-session'});
    await pendingStart;
    assert.equal(ui.calls.filter(c => c.body?.action === 'renew').length, 0);
    ui.reply = () => new Promise(() => {});
    const pendingStop = ui.$('qc-stop').onclick();
    assert.equal(budgets.at(-1).ms, 5000);
    budgets.at(-1).fn();
    await pendingStop;
    assert.match(ui.$('qc-message').textContent, /请求超时，结果未知/);
    assert.doesNotMatch(ui.$('qc-message').textContent, /已停止/);
    ui.dispose();
  } finally { Object.assign(globalThis, original); }
});

test('亮度input限频合并，busy保留末值，stop清除排队亮度', async () => {
  const original = {setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout};
  const budgets = [];
  globalThis.setTimeout = (fn, ms) => { budgets.push({fn, ms}); return budgets.length; };
  globalThis.clearTimeout = id => { if (budgets[id - 1]) budgets[id - 1].cleared = true; };
  try {
    const ui = setup(); await ui.settle(); ui.feed(online()); await ui.$('qc-start').onclick();
    ui.feed(online({session_id: 'session-one', controls_this_session: true, device_confirmed: true,
      snapshot: {...online().snapshot, active: true, supports_brightness: true}}));
    let finish;
    ui.reply = (path, options) => JSON.parse(options.body).action === 'mode'
      ? new Promise(resolve => { finish = resolve; }) : {status: 'queued'};
    ui.$('qc-modes').children[2].onclick();
    const slider = ui.container.querySelectorAll('#qc-brightness input')[0];
    assert.equal(slider.disabled, false);
    for (const value of ['3', '5', '9']) { slider.value = value; slider.oninput(); }
    const scheduled = budgets.filter(item => item.ms === 150);
    assert.equal(scheduled.length, 1);
    scheduled[0].fn();
    assert.equal(ui.calls.filter(call => call.body?.action === 'brightness').length, 0);
    finish({status: 'queued'}); await ui.settle();
    budgets.filter(item => item.ms === 150).at(-1).fn(); await ui.settle();
    assert.equal(ui.calls.at(-1).body.brightness, 9);
    slider.value = '11'; slider.oninput();
    const pending = budgets.filter(item => item.ms === 150).at(-1);
    await ui.$('qc-stop').onclick();
    assert.equal(pending.cleared, true);
    pending.fn(); await ui.settle();
    assert.equal(ui.calls.at(-1).body.action, 'stop');
    validatePythonCommands(ui.calls);
    ui.dispose();
  } finally { Object.assign(globalThis, original); }
});

test('设备实际亮度及剩余时间来自快照，陈旧零秒不算停止', async () => {
  const ui = setup(); await ui.settle();
  ui.feed(online({snapshot: {...online().snapshot, active: true, local_test: true,
    local_remaining_ms: 12500, brightness: 8, actual_brightness: 3}}));
  assert.match(ui.$('qc-actual-brightness').textContent, /设定亮度 8\/12.*实际亮度 3\/12/);
  assert.match(ui.$('qc-local-remaining').textContent, /12.5 秒/);
  ui.feed(online({online: false, snapshot: {...online().snapshot, active: false,
    local_test: true, local_remaining_ms: 0}}));
  assert.match(ui.$('qc-local-remaining').textContent, /历史回报（状态未知）.*0.0 秒/);
  assert.doesNotMatch(ui.$('qc-local-remaining').textContent, /设备回报未运行/);
  ui.dispose();
});

test('草稿显式临时预览与恢复经过真实协议校验，回执与未知状态分离', async () => {
  const ui = setup(); await ui.settle(); ui.feed(online());
  const host = ui.$('qc-calibrate-host');
  const buttons = descendants(host, 'button');
  const preview = buttons.find(b => b.textContent === '在设备临时预览草稿（不保存）');
  const restore = buttons.find(b => b.textContent === '恢复设备原校准（不写NVS）');
  const draft = descendants(host, 'textarea')[0];
  const text = () => descendants(host, 'p').map(p => p.textContent).join('\n');
  assert.equal(preview.disabled, true);
  const snapshot = {...online().snapshot, supports_local_test: true, supports_calibration_preview: true,
    local_test: true, active: true, mode: 'locate', calibration_preview: false};
  ui.feed(online({snapshot: {...snapshot, active: false}}));
  await ui.$('qc-local-start').onclick();
  const state = online({session_id: 'session-one', controls_this_session: true,
    device_confirmed: true, snapshot});
  ui.feed(state);
  await preview.onclick();
  assert.match(text(), /请填写明确的校准 JSON 草稿/);
  draft.value = JSON.stringify({anchors: [175, 95, 0], offsets: {}, width: 3});
  const beforeDraft = draft.value;
  await preview.onclick();
  const sent = ui.calls.at(-1).body;
  assert.equal(sent.action, 'calibration_preview');
  assert.equal(sent.calibration.offsets.length, 88);
  assert.equal(draft.value, beforeDraft);
  assert.match(text(), /已排队，等待设备执行/);
  assert.doesNotMatch(text(), /设备已确认临时预览/);
  ui.feed({...state, snapshot: {...snapshot, calibration_preview: true, ack_id: 1, ack_status: 'executed'}});
  assert.match(text(), /设备已确认临时预览/);
  ui.sources[0].onerror();
  assert.match(text(), /设备校准状态未知/);
  assert.equal(restore.disabled, true);
  ui.feed({...state, snapshot: {...snapshot, mode: 'echo', calibration_preview: false}});
  assert.equal(preview.disabled, true);
  assert.equal(restore.disabled, false);
  assert.match(text(), /未应用临时预览/);
  await restore.onclick();
  assert.equal(ui.calls.at(-1).body.action, 'calibration_restore');
  assert.equal(Object.hasOwn(ui.calls.at(-1).body, 'calibration'), false);
  validatePythonCommands(ui.calls);
  ui.feed({...state, snapshot: {...snapshot, ack_id: 1, ack_status: 'rejected'}});
  assert.match(text(), /设备拒绝请求/);
  ui.reply = () => { throw Object.assign(new Error('timeout'), {name: 'AbortError'}); };
  await restore.onclick();
  assert.match(text(), /请求失败或结果未知/);
  assert.doesNotMatch(text(), /设备已确认恢复原校准/);
  ui.feed({...state, snapshot: {...snapshot, active: false, calibration_preview: false}});
  assert.equal(preview.disabled, true);
  assert.equal(restore.disabled, true);
  assert.equal(ui.calls.some(c => c.body?.action === 'calibrate'), false, '不得自动写NVS');
  ui.dispose();
});

test('无mode的恢复命令回执不拼undefined，排队仍是等待设备', async () => {
  const ui = setup(); await ui.settle();
  const command = {id: 5, action: 'calibration_restore', status: 'queued'};
  ui.feed(online({command}));
  assert.match(ui.$('qc-ack').textContent, /命令 5 · calibration_restore：等待设备取走/);
  assert.doesNotMatch(ui.$('qc-ack').textContent, /undefined|设备已执行/);
  ui.feed(online({command: {...command, status: 'executed'}}));
  assert.match(ui.$('qc-ack').textContent, /calibration_restore：设备已执行/);
  assert.doesNotMatch(ui.$('qc-ack').textContent, /undefined|历史回执/);
  ui.dispose();
});

test('断线及离线回执保留历史执行事实但明确当前未知，恢复新快照才去掉历史标记', async () => {
  const ui = setup(); await ui.settle();
  const command = {id: 5, action: 'calibration_restore', status: 'executed'};
  ui.feed(online({command}));
  ui.sources[0].onerror();
  assert.match(ui.$('qc-ack').textContent, /历史回执（当前设备状态未知）.*命令 5.*设备已执行/);
  ui.feed(online({online: false, command}));
  assert.match(ui.$('qc-ack').textContent, /历史回执（当前设备状态未知）.*设备已执行/);
  ui.feed(online({command}));
  assert.doesNotMatch(ui.$('qc-ack').textContent, /历史回执|当前设备状态未知/);
  assert.match(ui.$('qc-ack').textContent, /命令 5.*设备已执行/);
  ui.dispose();
});

test('一切正常时不吓人', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online());
  ui.feed(online({command: {id: 3, action: 'start', status: 'executed'}}));
  assert.equal(ui.$('qc-link').textContent, '链路正常');
  ui.dispose();
});

test('light buttons follow accepts_commands while the online label stays on 3 s', async () => {
  const ui = setup();
  await ui.settle();
  const modes = ui.container.querySelectorAll('#qc-modes button');
  const held = {session_id: 'session-one', controls_this_session: true, lease_ms: 3000,
    device_confirmed: true, snapshot: {...online().snapshot, active: true, input_connected: true}};
  // 3~10 秒没联系：显示离线，但服务端仍接命令，按钮可点
  ui.feed(online({...held, online: false, age_s: 5, accepts_commands: true}));
  assert.match(ui.$('qc-online').textContent, /离线/);
  assert.ok(modes.slice(0, 7).every(button => !button.disabled));
  // 超过 10 秒：服务端不再接命令，按钮变灰
  ui.feed(online({...held, online: false, age_s: 11, accepts_commands: false}));
  assert.ok(modes.every(button => button.disabled));
  ui.dispose();
});

test('a local run released by the cap is reported as over and dark, not uncertain', async () => {
  const ui = setup();
  await ui.settle();
  ui.feed(online({online: false, age_s: 80, accepts_commands: false, local_ended_by_cap: true,
    interrupted: true, snapshot: {...online().snapshot, active: true, local_test: true}}));
  const text = ui.$('qc-local-status').textContent + ui.$('qc-phase').textContent;
  assert.match(ui.$('qc-local-status').textContent, /设备失联，自检已按时结束，灯已熄/);
  assert.doesNotMatch(text, /可能仍在运行|不确定|状态未知/);
  ui.dispose();
});

test('支持本地校准向导的空闲在线设备可直接点击开始联动并自动启动本地测试', async () => {
  const ui = setup();
  await ui.settle();
  const baseSnap = {...online().snapshot, active: false, supports_locate: true, supports_local_test: true};
  ui.feed(online({snapshot: baseSnap}));
  const host = ui.$('qc-calibrate-host');
  const buttons = descendants(host, 'button');
  const startWiz = buttons.find(b => b.textContent === '🚀 开始联动');
  const retestStart = buttons.find(b => b.textContent === '开始新一轮复测');
  assert.equal(startWiz.disabled, false, '支持本地测试时开始联动应当可直接点击');
  assert.equal(retestStart.disabled, true, '独立复测仍需先有活跃会话');
  await startWiz.onclick();
  assert.equal(ui.calls.at(-1).body.action, 'start');
  assert.equal(ui.calls.at(-1).body.local_test, true);
  // 老固件不支持 local_test 时开始联动必须继续禁用，防止空会话下直接发 locate
  ui.feed(online({snapshot: {...baseSnap, supports_local_test: false}}));
  assert.equal(startWiz.disabled, true);
  ui.dispose();
});

test('4 分区子页签可直达各模块且未就绪时 #qc-keys 不得误发 locate', async () => {
  const ui = setup();
  await ui.settle();
  const subtabs = ui.$('qc-subtabs').children;
  assert.equal(subtabs.length, 4);
  const dailyTab = subtabs.find(b => b.textContent.includes('琴键检测'));
  const calTab = subtabs.find(b => b.textContent.includes('逐键对位校准'));
  const recTab = subtabs.find(b => b.textContent.includes('跟弹与质检记录'));
  const allTab = subtabs.find(b => b.textContent.includes('全部'));

  // 初始默认态：日常质检区展示 01-04
  assert.equal(ui.$('qc-step-01').hidden, false);
  assert.equal(ui.$('qc-step-02').hidden, false);
  assert.equal(ui.$('qc-step-03').hidden, false);
  assert.equal(ui.$('qc-step-04').hidden, false);
  assert.equal(ui.$('qc-step-05').hidden, true);

  // 未连设备或会话未就绪时，点击 Step 01 #qc-keys 仅更新目标选择器，不越权发 locate
  ui.calls.length = 0;
  ui.$('qc-keys').children[39].click();
  assert.equal(ui.$('qc-target').value, '60');
  assert.equal(ui.calls.length, 0, '未取得会话控制权时点击 #qc-keys 不得发 locate 命令');

  // 切到“逐键对位校准”
  calTab.onclick();
  assert.equal(ui.$('qc-step-05').hidden, false);
  assert.equal(ui.$('qc-step-01').hidden, true);
  assert.equal(ui.$('qc-step-06').hidden, true);
  // 切到“跟弹与质检记录”
  recTab.onclick();
  assert.equal(ui.$('qc-step-06').hidden, false);
  assert.equal(ui.$('qc-step-07').hidden, false);
  assert.equal(ui.$('qc-step-05').hidden, true);
  // 切回“全部”再回到“日常”
  allTab.onclick();
  assert.equal(ui.$('qc-step-01').hidden, false);
  assert.equal(ui.$('qc-step-05').hidden, false);
  assert.equal(ui.$('qc-step-07').hidden, false);
  dailyTab.onclick();
  assert.equal(ui.$('qc-step-05').hidden, true);
  ui.dispose();
});

test('单命令槽防覆盖：逐键微调与换键定位排队期间互不顶掉未取走命令', async () => {
  const ui = setup();
  await ui.settle();
  let nextCmdId = 10;
  ui.reply = (path, options = {}) => {
    if (path.endsWith('/commands')) {
      const body = JSON.parse(options.body);
      if (body.action === 'renew') return {status: 'renewed', session_id: 'session-one', lease_ms: 3000};
      const id = ++nextCmdId;
      return {id, action: body.action, mode: body.mode || null, status: 'queued', session_id: 'session-one', lease_ms: 3000};
    }
    return {items: [{device_id: 'pf0f5bd7685dc'}], unbound: [], protocol: 1};
  };
  const baseSnap = {
    ...online().snapshot,
    supports_locate: true,
    supports_local_test: true,
    supports_calibration_preview: true,
    input_connected: true,
    local_test: true,
    active: true,
    mode: 'locate',
    calibration_preview: false,
  };
  ui.feed(online({snapshot: {...baseSnap, active: false, local_test: false, mode: 'off'}}));
  await ui.$('qc-local-start').onclick();
  await ui.settle();
  // start (#11) executed, device enters local locate
  ui.feed(online({
    session_id: 'session-one',
    controls_this_session: true,
    device_confirmed: true,
    command: {id: 11, action: 'start', status: 'executed', session_id: 'session-one'},
    snapshot: {...baseSnap, ack_id: 11, ack_status: 'executed'},
  }));
  await ui.settle();

  const host = ui.$('qc-calibrate-host');
  const buttons = descendants(host, 'button');
  const keyButtons = buttons.filter(b => String(b.className || '').includes('qc-perkey-btn'));
  const leftQuarter = buttons.find(b => b.textContent === '◀ -0.25 颗灯');
  assert.equal(keyButtons.length, 88);
  assert.ok(leftQuarter);

  ui.calls.length = 0;
  // 1) 点击 C#4 (index 40, MIDI 61) 发 mode:locate (#12)，紧接着还没回执就点 -0.25 颗灯：
  //    calibration_preview 必须等 #12 被设备取走确认后再发，不能当场把 #12 覆盖掉。
  keyButtons[40].onclick();
  await ui.settle();
  assert.equal(ui.calls.length, 1);
  assert.equal(ui.calls[0].body.action, 'mode');
  assert.deepEqual(ui.calls[0].body.targets, [61]);

  leftQuarter.onclick();
  await ui.settle();
  assert.equal(ui.calls.filter(c => c.body?.action !== 'renew').length, 1,
    'locate #12 尚未回执时不得提前下发 calibration_preview 覆盖单命令槽');

  // 设备回报 #12 executed -> 自动补发排队的 calibration_preview (#13)
  ui.feed(online({
    session_id: 'session-one',
    controls_this_session: true,
    device_confirmed: true,
    command: {id: 12, action: 'mode', mode: 'locate', status: 'executed', session_id: 'session-one'},
    snapshot: {...baseSnap, ack_id: 12, ack_status: 'executed'},
  }));
  await ui.settle();
  const afterLocateAck = ui.calls.filter(c => c.body?.action !== 'renew');
  assert.equal(afterLocateAck.length, 2, 'locate 回执后应立即补发排队的 calibration_preview');
  assert.equal(afterLocateAck[1].body.action, 'calibration_preview');

  // 2) 反向：calibration_preview (#13) 还在 queued 尚未取走时，用户点另一个键 D4 (index 41, MIDI 62)：
  //    mode:locate 不得抢先覆盖 #13，等 #13 executed 后再自动补发 locate([62])。
  keyButtons[41].onclick();
  await ui.settle();
  assert.equal(ui.calls.filter(c => c.body?.action !== 'renew').length, 2,
    'calibration_preview #13 尚未回执时，换键 locate 不得覆盖 #13');

  ui.feed(online({
    session_id: 'session-one',
    controls_this_session: true,
    device_confirmed: true,
    command: {id: 13, action: 'calibration_preview', status: 'executed', session_id: 'session-one'},
    snapshot: {...baseSnap, calibration_preview: true, ack_id: 13, ack_status: 'executed'},
  }));
  await ui.settle();
  const afterPreviewAck = ui.calls.filter(c => c.body?.action !== 'renew');
  assert.equal(afterPreviewAck.length, 3, 'calibration_preview 回执后应自动补发挂起的 locate([62])');
  assert.equal(afterPreviewAck[2].body.action, 'mode');
  assert.deepEqual(afterPreviewAck[2].body.targets, [62]);
  validatePythonCommands(ui.calls);
  ui.dispose();
});
