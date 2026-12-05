import test from 'node:test';
import assert from 'node:assert/strict';
import {MusicClient} from '../music-client.mjs';

test('real route contract and unchanged confirmation request id', async () => {
  const calls = [];
  const client = new MusicClient(async (url, options) => {
    calls.push({url, options});
    return {ok: true, json: async () => ({ok: true})};
  });
  await client.list(12);
  await client.importMidi(new Blob(['midi']));
  await client.draft('a/b');
  await client.revision('revision1');
  await client.confirm({draft_id: 'd1', draft_hash: 'a'.repeat(64)}, 'same-id');
  assert.equal(calls[0].url, '/music/v1/scores?before=12');
  assert.equal(calls[1].options.method, 'POST');
  assert.equal(calls[2].url, '/music/v1/drafts/a%2Fb');
  assert.equal(calls[3].url, '/music/v1/revisions/revision1');
  assert.deepEqual(JSON.parse(calls[4].options.body), {
    expected_draft_hash: 'a'.repeat(64), request_id: 'same-id',
  });
  assert.ok(calls.every(x => x.options.credentials === 'same-origin'));
});

test('failure never falls back to simulated success or retries', async () => {
  let calls = 0;
  const client = new MusicClient(async () => {
    calls++;
    return {ok: false, status: 503, json: async () => ({code: 'music_storage_unavailable'})};
  });
  await assert.rejects(client.list(), error => error.status === 503);
  assert.equal(calls, 1);
});

test('session and login supply CSRF to writes and logout clears it', async () => {
  const calls = [];
  const client = new MusicClient(async (url, options) => {
    calls.push({url, options});
    return {ok: true, json: async () => ({username: 'alice', csrf_token: 'test-csrf'})};
  });
  await client.login('alice', 'synthetic-password-only');
  assert.equal(client.csrf, 'test-csrf');
  await client.session();
  await client.importMidi(new Blob(['midi']));
  assert.equal(calls[2].options.headers['X-Music-CSRF'], 'test-csrf');
  assert.equal(calls[2].options.headers['Content-Type'], 'application/octet-stream');
  await client.logout();
  assert.equal(calls[3].options.headers['X-Music-CSRF'], 'test-csrf');
  assert.equal(client.csrf, null);
});

test('MIDI filename is UTF-8 URI encoded for safe HTTP transport', async () => {
  let headers;
  const client = new MusicClient(async (url, options) => {
    headers = options.headers;
    return {ok: true, json: async () => ({})};
  });
  await client.importMidi({size: 10, name: '月光 100%.MID'});
  assert.equal(headers['X-Midi-Filename'], encodeURIComponent('月光 100%.MID'));
});

test('JSON parse failures retain HTTP status and native abort identity', async () => {
  for (const status of [401, 403, 502]) {
    const client = new MusicClient(async () => ({ok: false, status,
      json: async () => { throw new SyntaxError('not JSON'); }}));
    await assert.rejects(client.request('/quality/device/commands'), error => error.status === status);
  }
  const aborted = new DOMException('aborted', 'AbortError');
  const client = new MusicClient(async () => ({ok: true, status: 200,
    json: async () => { throw aborted; }}));
  await assert.rejects(client.request('/quality/device/commands'), error => error === aborted && error.code === 20);
});

test('empty MIDI rejected before sending a request', () => {
  const client = new MusicClient(() => {throw new Error('must not upload');});
  assert.throws(() => client.importMidi(new Blob([])), /空的/);
});

test('MIDI parse failures explain cause without retry or server text reflection', async () => {
  for (const [code, pattern] of [['invalid_smf_header', /不是有效的 MIDI/],
    ['truncated_track', /不完整/], ['no_notes', /没有可导入/],
    ['unsupported_smpte', /SMPTE/], ['upload_timeout', /上传超时/],
    ['<script>untrusted</script>', /内容无法解析/]]) {
    let calls = 0;
    const client = new MusicClient(async () => {
      calls++;
      return {ok:false, status:422, json:async () => ({code})};
    });
    await assert.rejects(client.importMidi(new Blob(['midi'])), pattern);
    assert.equal(calls, 1);
  }
});

test('quality failures explain the real cause instead of the library wording', async () => {
  for (const [status, code, pattern] of [[409, 'device_offline', /设备当前不在线/],
    [409, 'firmware_incompatible', /固件还不支持质检/], [409, 'controller_busy', /另一处正在控制/],
    [409, 'lease_expired', /控制租约已过期/], [403, 'device_forbidden', /未绑定到当前账号/],
    [429, 'too_many_quality_streams', /页面太多/],
    [418, '<script>untrusted</script>', /请求失败/]]) {
    const client = new MusicClient(async () => ({ok: false, status, json: async () => ({code})}));
    await assert.rejects(client.request('/quality/pf0f5bd7685dc/commands', {method: 'POST'}),
      error => pattern.test(error.message) && !error.message.includes('script'));
  }
  const library = new MusicClient(async () => ({ok: false, status: 409, json: async () => ({code: 'device_offline'})}));
  await assert.rejects(library.draft('d1'), /草稿或请求状态已变化/);
});

test('oversized input rejected before upload', () => {
  const client = new MusicClient(() => {throw new Error('must not upload');});
  assert.throws(() => client.importMidi({size: 2097153}), /2 MiB/);
});

test('screenshot input validates locally and sends filename without claiming recognition', async () => {
  const calls = [];
  const client = new MusicClient(async (url, options) => {
    calls.push({url, options});
    return {ok: true, json: async () => ({draft_id: 'shot-1', recognition_status: 'pending_recognition'})};
  });
  await client.importScreenshot({type: 'image/png', size: 12, name: 'page.png'});
  await client.screenshotDrafts(12);
  await client.screenshotPreview('shot-1');
  assert.equal(calls[0].url, '/music/v1/imports/screenshot');
  assert.equal(calls[1].url, '/music/v1/screenshot-drafts?before=12');
  assert.equal(calls[2].url, '/music/v1/screenshot-drafts/shot-1/preview');
  assert.equal(calls[0].options.headers['Content-Type'], 'image/png');
  assert.equal(calls[0].options.headers['X-Filename'], 'page.png');
  assert.throws(() => client.importScreenshot({type: 'image/gif', size: 12}), /PNG/);
  assert.throws(() => client.importScreenshot({type: 'image/png', size: 8 * 1024 * 1024 + 1}), /8 MiB/);
  await client.annotateScreenshot('shot-1', {ppq: 480, bpm: 80, notes: []});
  assert.equal(calls[3].url, '/music/v1/screenshot-drafts/shot-1/annotations');
});

test('改名走的是这一版草稿的 title 路由，名字原样送出去', async () => {
  const calls = [];
  const client = new MusicClient(async (url, options) => {
    calls.push({url, options});
    return {ok: true, json: async () => ({draft_id: 'd1', title: '小星星'})};
  });
  const result = await client.rename('a/b', '  小星星  ');
  assert.equal(calls[0].url, '/music/v1/drafts/a%2Fb/title');
  assert.equal(calls[0].options.method, 'POST');
  // 去空格是服务端的事：客户端不先改一遍，免得两边规则各走各的。
  assert.deepEqual(JSON.parse(calls[0].options.body), {title: '  小星星  '});
  assert.equal(result.title, '小星星');
});

test('改名被拒时说清楚是名字哪里不行', async () => {
  for (const [code, expected] of [['title_required', /名字不能为空/], ['invalid_title', /200 个字符/]]) {
    const client = new MusicClient(async () => ({ok: false, status: 422, json: async () => ({code})}));
    await assert.rejects(() => client.rename('d1', ''), expected);
  }
});
