import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync, readdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';

// 两个真实浏览器里会出事、而测试替身放得过去的写法。两个都真的发生过：
//   - `pick.children.length = 0` —— HTMLCollection 的 length 只有 getter，
//     严格模式下当场抛 TypeError，"读取曲目列表"从来没成功过。
//   - 同一个按钮既 addEventListener('click') 又赋 onclick —— 两条路都会触发，
//     点一下算两下，校准轮数凭空翻倍。
// 替身已经分别改成照真实 DOM 的脾气来，这里再钉一道，省得换个文件重来一遍。
const DIR = fileURLToPath(new URL('..', import.meta.url));
const MODULES = readdirSync(DIR).filter(name => name.endsWith('.mjs'));

test('quality white keys follow the landscape container and hidden panels stay hidden', () => {
  const css = readFileSync(DIR + 'quality.css', 'utf8');
  assert.match(css, /\.qc-key\{position:absolute;[^}]*height:100%/);
  assert.match(css, /\[hidden\]\{display:none!important\}/);
});

test('没有人再往只读的 children.length 上写', () => {
  for (const name of MODULES) {
    const source = readFileSync(DIR + name, 'utf8');
    assert.doesNotMatch(source, /children\.length\s*=[^=]/, name + ' 在给 HTMLCollection.length 赋值');
  }
});

test('按钮不会既 addEventListener 又赋 onclick', () => {
  for (const name of MODULES) {
    const source = readFileSync(DIR + name, 'utf8');
    // 只看 button 工厂那种紧挨着的两行；别处各绑各的元素是正常的。
    assert.doesNotMatch(source, /addEventListener\('click',\s*(\w+)\);\s*\n\s*\w+\.onclick\s*=\s*\1;/,
      name + ' 把同一个处理函数绑了两次');
  }
});
