import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

// The quality page is a checklist someone works through in order. It drifted into
// one card carrying four unrelated jobs, which is what made it hard to use. These
// assertions read the template itself, because the DOM stub used by the other
// quality tests keeps only element ids, not the structure this is about.
const SOURCE = readFileSync(fileURLToPath(new URL('../quality.mjs', import.meta.url)), 'utf8');

function cards() {
  return SOURCE.split('<section class="qc-card').slice(1).map(part => {
    // h2 上可能挂着 id（专注跟弹会改写第 06 张的标题），解析要容得下。
    const step = part.match(/qc-step">(\d+)<\/span><h2(?:\s[^>]*)?>([^<]+)<\/h2>/);
    return {step: step && step[1], title: step && step[2], body: part.split('</section>')[0]};
  });
}

test('the steps are numbered in order with no gaps or repeats', () => {
  const numbered = cards().map(card => card.step);
  assert.deepEqual(numbered, ['01', '02', '03', '04', '05', '06', '07']);
});

test('every card carries exactly one job', () => {
  const byStep = Object.fromEntries(cards().map(card => [card.step, card]));
  // Pointing at one key and driving the whole strip are different tasks and
  // used at different times; they must not share a card again.
  assert.match(byStep['03'].body, /id="qc-locate"/);
  assert.doesNotMatch(byStep['03'].body, /id="qc-colors"/);
  assert.doesNotMatch(byStep['03'].body, /id="qc-modes"/);
  assert.match(byStep['04'].body, /id="qc-modes"/);
  assert.match(byStep['04'].body, /id="qc-colors"/);
  assert.doesNotMatch(byStep['04'].body, /id="qc-locate"/);
});

test('each control still exists exactly once on the page', () => {
  for (const id of ['qc-target', 'qc-locate-buttons', 'qc-target-status', 'qc-modes',
                    'qc-colors', 'qc-color', 'qc-ack', 'qc-calibrate-host',
                    'qc-practice-host', 'qc-visual']) {
    const count = SOURCE.split('id="' + id + '"').length - 1;
    assert.equal(count, 1, id + ' should appear exactly once');
  }
});

test('the checklist reads in the order someone actually works', () => {
  const titles = cards().map(card => card.title);
  // Input first, then the strip, then alignment, then a song, then the record.
  assert.match(titles[0], /输入/);
  assert.match(titles[2], /指到某一个键/);
  assert.match(titles[3], /灯效/);
  assert.match(titles[4], /校准/);
  assert.match(titles[5], /选曲/);
  assert.match(titles[6], /记录/);
});

test('no card is left alone on half a row', () => {
  // 两列网格：qc-wide 整行，其余各占一半。窄卡必须成对出现，
  // 否则最后一张旁边会空一个洞——上一轮拆 03 卡就拆出过一个。
  const widths = cards().map(card => card.body.startsWith(' qc-wide') ? 'wide' : 'half');
  let run = 0;
  for (const [index, width] of widths.entries()) {
    if (width === 'half') { run += 1; continue; }
    assert.equal(run % 2, 0, `第 ${index} 张之前有 ${run} 张半宽卡，落单了`);
    run = 0;
  }
  assert.equal(run % 2, 0, '结尾有一张半宽卡落单');
});

// 装机的 0.1.32 根本没有校准模块（发布树里没有 piano_calibration.c，快照 supports_calibration=false）。
// 以前要点了"提交校准"才告诉人"旧固件不会应用"——88 个数字白填一遍。
// 能不能用，要在人动手之前就说，并且把控件关掉。
test('灯带物理校准这一张卡，按固件能力提前开关', () => {
  assert.match(SOURCE, /id="qc-calibrate-support"/);
  assert.match(SOURCE, /function showCalibrationSupport/);
  assert.match(SOURCE, /snapshot\?\.supports_calibration === true/);
  // 控件要真的禁用，不是只写一句话。
  const gate = SOURCE.split('function showCalibrationSupport')[1].split('\n  async function')[0];
  assert.match(gate, /querySelectorAll\('input,select,button'\)/);
  assert.match(gate, /control\.disabled = !supported/);
  // 不能顺手把第 05 步的测量也说成不能用——那一步在这台琴上照常能做。
  assert.match(gate, /第 05 步的测量照常可以做/);
});

test('每一条设备状态都要重算一次能不能校准，不是只在挂载时看一眼', () => {
  const render = SOURCE.split('function render(state)')[1].split('\n  // 固件支不支持')[0];
  assert.match(render, /showCalibrationSupport\(snapshot\)/);
});
