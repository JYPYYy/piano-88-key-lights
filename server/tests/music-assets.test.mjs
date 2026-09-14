import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync, statSync} from 'node:fs';

const root = new URL('../', import.meta.url);
test('music deployment contains every allowlisted static asset', () => {
  const route = readFileSync(new URL('app/music_library_api.py', root), 'utf8');
  const assets = [...route.matchAll(/'([^']+\.(?:mjs|css))': '(?:text\/javascript|text\/css)'/g)].map(match => match[1]);
  assert.ok(assets.includes('style.css'));
  const page = readFileSync(new URL('music-page.mjs', root), 'utf8');
  assert.ok(page.includes("screenshot-drafts/"));
  assert.ok(page.includes("请登录音乐服务。"));
  assert.ok(readFileSync(new URL('music-ui.html', root), 'utf8').includes('screenshot-preview'));
  for (const asset of ['music-ui.html', ...assets]) {
    assert.ok(statSync(new URL(asset, root)).size > 0, `${asset} must be present and nonempty`);
  }
});

test('library detail and stage use persisted titles as text, not internal identifiers', () => {
  const page = readFileSync(new URL('music-page.mjs', root), 'utf8');
  const stage = readFileSync(new URL('music-stage.mjs', root), 'utf8');
  assert.ok(page.includes("item.title || '未命名曲谱'"));
  assert.ok(page.includes("element('h3', data.title || '未命名曲谱')"));
  assert.ok(stage.includes("$('.stage-title h2').textContent = revision.title || '未命名曲谱'"));
  assert.doesNotMatch(page, /item\.draft_id\.slice/);
});

test('stage opens usable paused preview without pretending real wait is implemented', () => {
  const stage = readFileSync(new URL('music-stage.mjs', root), 'utf8');
  assert.ok(stage.includes("mode = 'preview', previous"));
  assert.ok(stage.includes('data-mode="wait" disabled'));
  assert.ok(stage.includes("$('.play').disabled = score.duration === 0"));
  assert.ok(stage.includes("$('.play').textContent = '▶ 预览谱面'"));
  assert.ok(stage.includes('playing = false'));
});

test('deployed stylesheet preserves the approved visual baseline', () => {
  const deployed = readFileSync(new URL('style.css', root));
  const approved = readFileSync(new URL('../prototypes/concept-review/visual-v1/style.css', root));
  assert.deepEqual(deployed, approved);
});
