import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {createCalibrationPanel} from '../calibration-panel.mjs';

// 手机窄屏可用性，用仓库里现有的手段查（不装浏览器、不装新软件）：
// 这一轮新加的三块（人眼反馈 / 小步闭环 / 独立复测）本身没有新布局语言，全靠既有
// `.qc-modes` 行与卡片内文本；最危险的是那块 <pre> 复测报告 —— pre 默认 white-space:pre，
// 一行长文在手机上会把卡片撑破、只能左右拖。这里把"必须可换行"钉住，
// 做法与 dom-reality.test.mjs 一致：只读样式表 + 断言，再对 DOM 结构核一遍。
//
// 边界（别把这条当手机验收）：这里查的是"样式表里确实写了换行规则、新块用的都是这类类"，
// 不是真机渲染。真手机上的实际观感仍要人看（live-verified）。
const DIR = fileURLToPath(new URL('..', import.meta.url));
const CSS = readFileSync(DIR + 'quality.css', 'utf8');

function element(tag = 'div') {
  const node = {tag, textContent: '', className: '', disabled: false, children: [],
    setAttribute() {}, append(...nodes) { node.children.push(...nodes); },
    addEventListener() {}};
  return node;
}

test('复测报告那块 pre 能换行：窄屏不许横向撑破卡片', () => {
  const rule = CSS.match(/\.qc-calibrate-retest-result\{([^}]*)\}/);
  assert.ok(rule, 'quality.css 应当给 .qc-calibrate-retest-result 写规则（pre 默认不换行）');
  assert.match(rule[1], /white-space:pre-wrap/, '长行必须折行');
  assert.match(rule[1], /overflow-wrap:(anywhere|break-word)/, '一个超长词也要能断开');
  assert.doesNotMatch(rule[1], /white-space:pre(;|\})/, '不许把 pre 的默认不换行留着');
});

test('保存台阶那行也换行，且没有被写成固定宽度', () => {
  const rule = CSS.match(/\.qc-calibrate-save\{([^}]*)\}/);
  assert.ok(rule, 'quality.css 应当给 .qc-calibrate-save 写规则');
  assert.match(rule[1], /white-space:pre-wrap/);
  assert.doesNotMatch(rule[1], /width:\s*\d+px/, '固定像素宽度在窄屏上会溢出');
});

test('新块的按钮行用的都是既有会换行、且够大的行类', () => {
  // .qc-modes 是既有 flex-wrap 行；按钮 min-height:44px 是既有的可点按标准。
  assert.match(CSS, /\.qc-modes,\.qc-colors\{[^}]*flex-wrap:wrap/);
  assert.match(CSS, /\.qc-toolbar button,\.qc-modes button,\.qc-colors button,#qc-history button\{[^}]*min-height:44px/);

  const panel = createCalibrationPanel({container: element(), document: {createElement: element},
    noteName: note => String(note)});
  const tree = [];
  (function walk(node) { for (const child of node.children || []) { tree.push(child); walk(child); } })(panel.card);
  const rows = tree.filter(child => child.className === 'qc-modes');
  assert.ok(rows.length >= 2, `联动控制行 + 复测行都用 .qc-modes，实际 ${rows.length} 条`);
  const pres = tree.filter(child => child.tag === 'pre');
  assert.equal(pres.length, 1, '复测报告应当只有一块 pre');
  assert.equal(pres[0].className, 'qc-calibrate-retest-result');
  assert.ok(tree.some(child => child.className === 'qc-calibrate-visual'));
  assert.ok(tree.some(child => child.className === 'qc-calibrate-save'));
  assert.ok(tree.some(child => child.className === 'qc-calibrate-retest'));
  assert.ok(!tree.some(child => child.className === 'qc-calibrate-step'));
});

test('窄屏下顶部导航栏允许换行与收缩，不撑破 390px 视口', () => {
  const html = readFileSync(DIR + 'music-ui.html', 'utf8');
  assert.match(html, /header\.row\.between\.top\{[^}]*flex-wrap:wrap/);
  assert.match(html, /\.app-nav\{[^}]*flex-wrap:wrap/);
  const mediaStart = CSS.indexOf('@media(max-width:760px){');
  assert.notEqual(mediaStart, -1);
  const mobileCss = CSS.slice(mediaStart, CSS.indexOf('\n', mediaStart));
  assert.match(mobileCss, /\.app-nav\{[^}]*max-width:100%;flex-wrap:wrap/);
  assert.match(mobileCss, /header\.row\.between\.top\{[^}]*flex-wrap:wrap/);
});
