import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../music-page.mjs', import.meta.url), 'utf8');
function setup() {
  const requests = [];
  const client = {request: async (path, options) => {
    requests.push({path, options});
    return {session_id: 'test', device_id: 'sim-test', segment_hash: 'abc', state: 'received'};
  }};
  function element(tag, text) {
    return {tag, textContent: text, value: '', disabled: false, isConnected: true,
      children: [], setAttribute() {}, append(...nodes) {this.children.push(...nodes);}};
  }
  const panel = element('div', '');
  const context = vm.createContext({client, element, generation: 0, failure() {}});
  vm.runInContext(source.slice(source.indexOf('function showSimulation('), source.indexOf('\nfunction show(data)')), context);
  context.showSimulation(panel, {revision_id: 'revision', preview: {timeline: {duration_us: 500000}}});
  const [message, , a, b, load, ack, start, refresh] = panel.children[0].children;
  const settle = () => new Promise(resolve => setImmediate(resolve));
  return {client, requests, message, a, b, load, ack, start, refresh, settle};
}

test('load, acknowledge, explicit start and state reread follow server state', async () => {
  const ui = setup();
  assert.equal(ui.start.disabled, true);
  ui.load.onclick(); await ui.settle();
  assert.equal(ui.ack.disabled, false);
  assert.equal(ui.start.disabled, true);
  assert.deepEqual(JSON.parse(ui.requests[0].options.body), {revision_id: 'revision', a_us: 0, b_us: 500000});
  ui.client.request = async () => ({session_id: 'test', device_id: 'sim-test', state: 'loaded'});
  await ui.ack.onclick();
  assert.equal(ui.start.disabled, false);
  ui.client.request = async () => ({session_id: 'test', device_id: 'sim-test', state: 'simulating'});
  await ui.start.onclick();
  assert.equal(ui.start.disabled, true);
  await ui.refresh.onclick();
  assert.match(ui.message.textContent, /模拟已开始/);
});

test('failed refresh retains error after controls recover, then successful reread clears it', async () => {
  const ui = setup();
  ui.load.onclick(); await ui.settle();
  ui.client.request = async () => {throw new Error('连接中断');};
  await ui.refresh.onclick();
  assert.match(ui.message.textContent, /模拟操作失败：连接中断/);
  assert.equal(ui.refresh.disabled, false);
  assert.equal(ui.a.disabled, false);
  ui.client.request = async () => ({session_id: 'test', device_id: 'sim-test', state: 'loaded'});
  await ui.refresh.onclick();
  assert.match(ui.message.textContent, /已加载/);
});

test('missing simulation session clears stale controls and permits a fresh load', async () => {
  const ui = setup();
  ui.load.onclick(); await ui.settle();
  ui.client.request = async () => {
    throw Object.assign(new Error('not found'), {status: 404, code: 'practice_session_not_found'});
  };
  await ui.refresh.onclick();
  assert.match(ui.message.textContent, /请重新加载选段/);
  for (const control of [ui.ack, ui.start, ui.refresh]) assert.equal(control.disabled, true);
  assert.equal(ui.load.disabled, false);
  assert.equal(ui.a.disabled, false);
  ui.client.request = async () => ({session_id: 'new', device_id: 'sim-new', state: 'received'});
  ui.load.onclick(); await ui.settle();
  assert.match(ui.message.textContent, /sim-new/);
  assert.equal(ui.ack.disabled, false);
  assert.equal(ui.start.disabled, true);
});

test('blank, reversed and out-of-score ranges do not send requests', async () => {
  for (const [a, b] of [['', '0.5'], ['0', ''], ['0.5', '0'], ['0', '0.6'], ['-1', '0.5']]) {
    const ui = setup();
    ui.a.value = a; ui.b.value = b;
    ui.load.onclick(); await ui.settle();
    assert.equal(ui.requests.length, 0);
    assert.match(ui.message.textContent, /请输入有效/);
    assert.equal(ui.start.disabled, true);
  }
});
