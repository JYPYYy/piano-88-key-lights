import test from 'node:test';
import assert from 'node:assert/strict';
import {createPracticePicker} from '../practice-picker.mjs';

// children 在真实 DOM 里是 HTMLCollection：length 只有 getter，模块又是严格模式，
// 所以 `node.children.length = 0` 会当场抛 TypeError。替身用普通数组的话，这种
// 在浏览器里必炸的写法在测试里一路绿灯——曾经就是这么放过去一个的。替身照着真实
// DOM 的脾气来。
function element(tag = 'div') {
  // 真实 DOM 里 children 是 HTMLCollection：只读。模块又是严格模式，
  // 所以 `node.children.length = 0` 在浏览器里当场抛 TypeError。替身要是用普通
  // 数组，这种必炸的写法在测试里一路绿灯——之前就这么放过去一个，页面上的
  // "读取曲目列表"因此从来没成功过。增删只走 append / replaceChildren。
  const kids = [];
  const readOnly = new Proxy(kids, {
    set(target, property) {
      throw new TypeError('Cannot set property ' + String(property) + ' of #<HTMLCollection>');
    },
  });
  const node = {
    tag, textContent: '', className: '', value: '', type: '', disabled: false,
    get children() { return readOnly; },
    setAttribute() {},
    append(...nodes) { kids.push(...nodes); },
    replaceChildren(...nodes) { kids.length = 0; kids.push(...nodes); },
    addEventListener(name, handler) { if (name === 'click') node.onclick = handler; else node[name] = handler; },
  };
  return node;
}

const doc = {createElement: tag => element(tag)};

const REVISION = {
  preview: {timeline: {duration_us: 330000000}},
};

function setup(overrides = {}) {
  const calls = [];
  const routes = {
    'GET /scores': {status: 200, body: {items: [
      {title: '第一首', revision_id: 'rev-1'},
      {title: '草稿', revision_id: null},
      {title: '第二首', revision_id: 'rev-2'},
    ]}},
    'GET /revisions/rev-1': {status: 200, body: REVISION},
    'GET /revisions/rev-2': {status: 200, body: REVISION},
    'GET /practice/piano-1/assignment': {status: 404, body: {code: 'practice_assignment_not_found'}},
    'PUT /practice/piano-1/assignment': {status: 200, body: {group_count: 1659, page_count: 7}},
    'DELETE /practice/piano-1/assignment': {status: 200, body: {cleared: true}},
    ...overrides,
  };
  const request = async (method, path, body) => {
    calls.push({method, path, body});
    return routes[method + ' ' + path] || {status: 500, body: {}};
  };
  const picker = createPracticePicker({device: 'piano-1', request, document: doc});
  const [, pick, rangeLabel, row, status, current] = picker.element.children;
  const [assignBtn, followBtn, clearBtn] = row.children;
  return {picker, pick, range: rangeLabel.children[0], status, current,
          assignBtn, followBtn, clearBtn, calls, routes};
}

test('only confirmed scores are offered, drafts are not', async () => {
  const s = setup();
  await s.picker.refresh();
  assert.deepEqual(s.pick.children.map(o => o.textContent), ['第一首', '第二首']);
  assert.equal(s.pick.value, 'rev-1');
});

test('the whole song is the default choice and shorter cuts come after it', async () => {
  const s = setup();
  await s.picker.refresh();
  const labels = s.range.children.map(o => o.textContent);
  assert.equal(labels[0], '整首（5 分 30 秒）');
  assert.deepEqual(labels.slice(1), ['前 30 秒', '前 60 秒', '前 120 秒', '前 180 秒']);
  assert.equal(s.range.value, '330000000');
});

test('a short song offers no cut longer than itself', async () => {
  const s = setup({'GET /revisions/rev-1': {
    status: 200, body: {preview: {timeline: {duration_us: 45000000}}}}});
  await s.picker.refresh();
  assert.deepEqual(s.range.children.map(o => o.textContent), ['整首（0 分 45 秒）', '前 30 秒']);
});

test('assigning sends the chosen revision and range, then reports what the device will fetch', async () => {
  const s = setup();
  await s.picker.refresh();
  s.routes['GET /practice/piano-1/assignment'] = {status: 200, body: {
    title: '第一首', group_count: 1659, page_count: 7, max_groups: 3000}};
  await s.assignBtn.onclick();
  const sent = s.calls.find(c => c.method === 'PUT');
  assert.deepEqual(sent.body, {revision_id: 'rev-1', a_us: 0, b_us: 330000000});
  assert.match(s.status.textContent, /已指派 1659 组 \/ 7 页/);
  assert.match(s.status.textContent, /下一次心跳/);
  assert.match(s.current.textContent, /当前指派：第一首（1659 组 \/ 7 页，上限 3000 组）/);
});

test('a cut that lands inside a held note says exactly that, not just "failed"', async () => {
  const s = setup({'PUT /practice/piano-1/assignment': {
    status: 422, body: {code: 'range_crosses_sustained_note'}}});
  await s.picker.refresh();
  await s.assignBtn.onclick();
  assert.match(s.status.textContent, /还没放开的音/);
  assert.match(s.status.textContent, /换一个结束时间/);
});

test('a span the device cannot hold tells the owner to pick a shorter one', async () => {
  const s = setup({'PUT /practice/piano-1/assignment': {
    status: 422, body: {code: 'practice_span_too_long'}}});
  await s.picker.refresh();
  await s.assignBtn.onclick();
  assert.match(s.status.textContent, /超出设备一次装得下的长度/);
});

test('an unknown refusal code is still reported rather than swallowed', async () => {
  const s = setup({'PUT /practice/piano-1/assignment': {
    status: 409, body: {code: 'something_new'}}});
  await s.picker.refresh();
  await s.assignBtn.onclick();
  assert.match(s.status.textContent, /something_new/);
});

test('an empty library says what to do instead of offering nothing', async () => {
  const s = setup({'GET /scores': {status: 200, body: {items: []}}});
  await s.picker.refresh();
  assert.match(s.status.textContent, /还没有已确认的谱子/);
  assert.equal(s.pick.children.length, 0);
});

test('clearing reports honestly that the device keeps what it already holds', async () => {
  const s = setup();
  await s.picker.refresh();
  await s.clearBtn.onclick();
  assert.match(s.status.textContent, /已清除指派/);
  assert.match(s.status.textContent, /设备手里那首/);
});

test('clearing when nothing was assigned does not claim it cleared something', async () => {
  const s = setup({'DELETE /practice/piano-1/assignment': {
    status: 200, body: {cleared: false}}});
  await s.picker.refresh();
  await s.clearBtn.onclick();
  assert.match(s.status.textContent, /本来就没有指派/);
});

test('switching the selected score reloads its length', async () => {
  const s = setup({'GET /revisions/rev-2': {
    status: 200, body: {preview: {timeline: {duration_us: 60000000}}}}});
  await s.picker.refresh();
  s.pick.value = 'rev-2';
  await s.pick.change();
  assert.equal(s.range.children[0].textContent, '整首（1 分 00 秒）');
  assert.match(s.status.textContent, /全长 1 分 00 秒/);
});

test('a piano that is not yours is named as the reason', () => {
  const s = setup();
  assert.match(s.picker.refusalText('device_forbidden'), /不在你名下/);
});

test('switching pianos clears the old assignment without another round trip', async () => {
  const s = setup();
  await s.picker.refresh();
  const before = s.calls.length;
  s.picker.reset();
  assert.equal(s.calls.length, before, '换设备不该多发请求');
  assert.equal(s.current.textContent, '');
  assert.match(s.status.textContent, /读取曲目列表/);
});

test('follow goes through the injected quality command path, not the music api', async () => {
  const asked = [];
  const s = setup();
  const picker = createPracticePicker({
    device: 'piano-1',
    request: async (method, path) => { asked.push(method + ' ' + path); return {status: 404, body: {}}; },
    startFollow: async () => { asked.push('FOLLOW'); return {ok: true}; },
    document: doc,
  });
  const [, , , row, status] = picker.element.children;
  const followBtn = row.children[1];
  await followBtn.onclick();
  assert.deepEqual(asked.filter(a => a === 'FOLLOW'), ['FOLLOW']);
  assert.match(status.textContent, /已请求开始跟弹/);
  assert.match(status.textContent, /整首取回去/, '要说清楚为什么可能还不亮');
  assert.equal(s.calls.length, 0, '跟弹不该碰音乐 API');
});

test('a refused follow reports the reason instead of claiming it started', async () => {
  const picker = createPracticePicker({
    device: 'piano-1',
    request: async () => ({status: 404, body: {}}),
    startFollow: async () => ({ok: false, message: '需要先拿到控制权。'}),
    document: doc,
  });
  const [, , , row, status] = picker.element.children;
  await row.children[1].onclick();
  assert.equal(status.textContent, '需要先拿到控制权。');
});

test('a page with no quality channel says so rather than doing nothing', async () => {
  const picker = createPracticePicker({
    device: 'piano-1', request: async () => ({status: 404, body: {}}), document: doc,
  });
  const [, , , row, status] = picker.element.children;
  await row.children[1].onclick();
  assert.match(status.textContent, /没有接质检命令通路/);
});

test('progress is only shown when the device is really following', () => {
  const s = setup();
  const line = s.picker.element.children[6];
  s.picker.showProgress(null);
  assert.equal(line.textContent, '');
  s.picker.showProgress({index: 0, total: 0, notes: 0});
  assert.equal(line.textContent, '', '0/0 不是“第 0 组”，是“没在跟弹”');
});

test('progress counts from one because people do', () => {
  const s = setup();
  const line = s.picker.element.children[6];
  s.picker.showProgress({index: 0, total: 1659, notes: 1});
  assert.match(line.textContent, /第 1 \/ 1659 组/);
  s.picker.showProgress({index: 41, total: 1659, notes: 2});
  assert.match(line.textContent, /第 42 \/ 1659 组/);
});

test('notes the lights cannot show are named, not hidden', () => {
  const s = setup();
  const line = s.picker.element.children[6];
  s.picker.showProgress({index: 3, total: 100, notes: 6});
  assert.match(line.textContent, /6 个音/);
  assert.match(line.textContent, /只看得到 4 个/);
  s.picker.showProgress({index: 3, total: 100, notes: 4});
  assert.doesNotMatch(line.textContent, /只看得到/, '装得下就别啰嗦');
});

test('finishing says so instead of showing one past the end', () => {
  const s = setup();
  const line = s.picker.element.children[6];
  s.picker.showProgress({index: 1659, total: 1659, notes: 0});
  assert.match(line.textContent, /整首弹完/);
  assert.doesNotMatch(line.textContent, /1660/);
});

test('switching pianos clears the progress too', () => {
  const s = setup();
  const line = s.picker.element.children[6];
  s.picker.showProgress({index: 3, total: 100, notes: 1});
  s.picker.reset();
  assert.equal(line.textContent, '');
});

test('wrong notes are reported as counts, in neutral words', () => {
  const s = setup();
  const line = s.picker.element.children[6];
  s.picker.showProgress({index: 3, total: 100, notes: 1, wrong: 0, wrong_total: 0});
  assert.doesNotMatch(line.textContent, /按错/, '一次没错就别提这件事');
  s.picker.showProgress({index: 3, total: 100, notes: 1, wrong: 2, wrong_total: 7});
  assert.match(line.textContent, /这一组按错 2 次/);
  assert.match(line.textContent, /本轮累计 7 次/);
  // 这是反馈不是训话：不该出现评判性的字眼。
  for (const scold of ['错误率', '不合格', '失败', '太差']) {
    assert.doesNotMatch(line.textContent, new RegExp(scold));
  }
});

test('a clean current group still shows the running total', () => {
  const s = setup();
  const line = s.picker.element.children[6];
  s.picker.showProgress({index: 9, total: 100, notes: 1, wrong: 0, wrong_total: 3});
  assert.doesNotMatch(line.textContent, /这一组按错/);
  assert.match(line.textContent, /本轮累计 3 次/);
});

test('finishing reports how many were missed along the way', () => {
  const s = setup();
  const line = s.picker.element.children[6];
  s.picker.showProgress({index: 100, total: 100, notes: 0, wrong: 0, wrong_total: 12});
  assert.match(line.textContent, /整首弹完/);
  assert.match(line.textContent, /本轮累计 12 次/);
});

test('an older firmware that sends no counts is not made to look perfect or broken', () => {
  const s = setup();
  const line = s.picker.element.children[6];
  s.picker.showProgress({index: 3, total: 100, notes: 1});
  assert.match(line.textContent, /第 4 \/ 100 组/);
  assert.doesNotMatch(line.textContent, /累计/);
});

// 从曲库直接开练：人在曲库里已经选了哪一首，不该到质检页再选一次同一首。
test('从曲库指定的那一版被整首指派，下拉框也停在同一首', async () => {
  const s = setup();
  const result = await s.picker.assignRevision('rev-2', 330000000);
  assert.equal(result.ok, true);
  const put = s.calls.find(call => call.method === 'PUT');
  assert.deepEqual(put.body, {revision_id: 'rev-2', a_us: 0, b_us: 330000000});
  assert.equal(s.pick.value, 'rev-2', '指派完这一页要对上，不是停在列表第一首');
  assert.match(s.status.textContent, /1659 组/);
});

test('被拒的指派照实说原因，不说成"指派成功"', async () => {
  const s = setup({'PUT /practice/piano-1/assignment':
    {status: 409, body: {code: 'range_crosses_sustained_note'}}});
  const result = await s.picker.assignRevision('rev-1', 330000000);
  assert.equal(result.ok, false);
  assert.match(result.message, /还没放开的音/);
  assert.match(s.status.textContent, /还没放开的音/);
  assert.equal(s.calls.filter(call => call.path === '/scores').length, 0, '拒了就不用再读一遍曲目列表');
});

// 固件不支持跟弹时，按钮以前照样可点：命令发出去被设备拒掉，
// 页面却已经说了"已请求开始跟弹"——那是假话。能力门要在人点之前开。
test('固件不支持跟弹时，按钮禁用并说明原因', async () => {
  const s = setup();
  s.picker.setFollowSupported(false);
  assert.equal(s.followBtn.disabled, true);
  await s.picker.refresh();
  s.followBtn.onclick();
  await new Promise(resolve => setImmediate(resolve));
  assert.match(s.status.textContent, /还不支持跟弹/);
});

test('支持跟弹时按钮照常可用', async () => {
  let asked = 0;
  const s = setup();
  s.picker.setFollowSupported(false);
  s.picker.setFollowSupported(true);
  assert.equal(s.followBtn.disabled, false);
});
