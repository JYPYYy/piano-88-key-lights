import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

// 曲库页是人真正的入口：登录进来，看到自己的谱子，然后开始弹。
// 在此之前它只给得出"打开88键练习舞台"（只看谱面），还写着"真琴练习尚未接通"——
// 那句话从 0.1.28 起就不成立了。一个页面说某功能不存在、而它其实已经能用，
// 比没有提示更糟：人会以为还得等，于是根本不去找它。
const SOURCE = readFileSync(fileURLToPath(new URL('../music-page.mjs', import.meta.url)), 'utf8');

test('曲库页不再说真琴练习没接通', () => {
  assert.doesNotMatch(SOURCE, /真琴练习尚未接通/);
  assert.doesNotMatch(SOURCE, /真琴跟弹尚未接入/);
});

test('已确认的谱子上有一个直接开跟弹的入口', () => {
  assert.match(SOURCE, /用真琴开始跟弹/);
  // 带的是哪一版、练多长，都从这一首本身来，不要人再选一次。
  assert.match(SOURCE, /pendingPlay = \{revision_id: data\.revision_id/);
  assert.match(SOURCE, /duration_us: data\.preview\.timeline\.duration_us/);
  assert.match(SOURCE, /mountQuality\(\$\('quality'\), client, intent \? \{play: intent\} : \{\}\)/);
});

test('谱面预览退居次要按钮，弹琴才是主按钮', () => {
  assert.match(SOURCE, /'用真琴开始跟弹', 'primary wide'/);
  assert.match(SOURCE, /'打开88键练习舞台', 'secondary wide'/);
});

test('灯亮不亮仍然要人看实物，页面不替设备宣布', () => {
  assert.match(SOURCE, /灯有没有真的亮要看实物|灯是否真的亮/);
});

// 截图草稿那一栏还没有后端（线上 /screenshot-drafts 返回 404）。
// 和曲谱列表一起 await，一个 404 就会让整个曲库变空白——人看到的是"我的谱子没了"。
test('附加的截图草稿栏取不到时，曲谱列表照常显示', () => {
  const load = SOURCE.split('async function load(')[1].split('\nasync function')[0];
  assert.match(load, /client\.screenshotDrafts\(\)\.catch\(/);
  // 掉登录是另一回事，那必须照旧抛出去让页面回到登录态。
  assert.match(load, /if \(error\.status === 401\) throw error;/);
});

// 名字来自导入时的文件名；手机上传常常一个文件名都没有，几首谱子就全叫
// "未命名曲谱"。列表里认不出哪首是哪首，等于看不见自己的谱子。
test('曲谱详情上有改名入口', () => {
  assert.match(SOURCE, /function titleRow\(data\)/);
  assert.match(SOURCE, /'改名'/);
  assert.match(SOURCE, /client\.rename\(data\.draft_id, input\.value\)/);
  // 改完要同时刷新详情和列表，否则列表里还挂着旧名字。
  const row = SOURCE.split('function titleRow(')[1].split('\nfunction ')[0];
  assert.match(row, /show\(data\);/);
  assert.match(row, /await load\(\);/);
});

test('改名框预填时不会把占位名当成真名字', () => {
  const row = SOURCE.split('function titleRow(')[1].split('\nfunction ')[0];
  assert.match(row, /data\.title === '未命名曲谱' \? '' :/);
  assert.match(row, /input\.maxLength = 200;/);
});

// 导入之后就提醒起名，别等人自己发现标题旁边那个"改名"。
test('导入的 MIDI 没带文件名时，当场提醒起名', () => {
  assert.match(SOURCE, /draft\.title === '未命名曲谱'/);
  assert.match(SOURCE, /先点“改名”给它起一个/);
  // 有名字的照旧，不要每次导入都唠叨。
  assert.match(SOURCE, /真实文件已解析，尚未确认；请核对草稿。/);
});
