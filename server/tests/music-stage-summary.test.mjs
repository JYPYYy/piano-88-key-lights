import test, {afterEach} from 'node:test';
import assert from 'node:assert/strict';
import {openStage} from '../music-stage.mjs';

const savedGlobals = {
  document: globalThis.document,
  requestAnimationFrame: globalThis.requestAnimationFrame,
  cancelAnimationFrame: globalThis.cancelAnimationFrame,
  performance: globalThis.performance,
};

afterEach(() => {
  globalThis.document = savedGlobals.document;
  globalThis.requestAnimationFrame = savedGlobals.requestAnimationFrame;
  globalThis.cancelAnimationFrame = savedGlobals.cancelAnimationFrame;
  globalThis.performance = savedGlobals.performance;
});

function createFakeDom() {
  function attr(attrs, name) {
    const match = attrs.match(new RegExp(`${name}="([^"]*)"`));
    return match ? match[1] : '';
  }

  function makeElement(tag) {
    let htmlValue = '';
    const el = {
      tagName: tag.toUpperCase(),
      className: '',
      attributes: {},
      dataset: {},
      style: {cssText: ''},
      children: [],
      parentNode: null,
      hidden: false,
      disabled: false,
      value: '',
      min: '',
      max: '',
      scrollWidth: 800,
      clientWidth: 800,
      scrollLeft: 0,
      textContent: '',
      title: '',
      classList: {
        toggle(name, force) {
          const set = new Set(el.className.split(/\s+/).filter(Boolean));
          if (force === undefined ? !set.has(name) : force) set.add(name);
          else set.delete(name);
          el.className = [...set].join(' ');
        },
        add(name) { this.toggle(name, true); },
        remove(name) { this.toggle(name, false); },
      },
      setAttribute(name, val) {
        el.attributes[name] = String(val);
        if (name === 'class') el.className = String(val);
      },
      addEventListener() {},
      removeEventListener() {},
      append(...nodes) {
        for (const node of nodes) {
          const items = node.isFragment ? node.children : [node];
          for (const item of items) {
            item.parentNode = el;
            el.children.push(item);
          }
        }
      },
      replaceChildren(...nodes) {
        el.children = [];
        el.append(...nodes);
      },
      insertBefore(node, ref) {
        const idx = ref ? el.children.indexOf(ref) : -1;
        node.parentNode = el;
        if (idx >= 0) el.children.splice(idx, 0, node);
        else el.children.push(node);
      },
      remove() {
        if (!el.parentNode) return;
        const idx = el.parentNode.children.indexOf(el);
        if (idx >= 0) el.parentNode.children.splice(idx, 1);
        el.parentNode = null;
      },
      getContext() { return null; },
      matches(simple) {
        if (simple.startsWith('.')) {
          return el.className.split(/\s+/).includes(simple.slice(1));
        }
        const attrMatch = simple.match(/^\[([^=]+)="([^"]*)"\]$/);
        if (attrMatch) return el.attributes[attrMatch[1]] === attrMatch[2];
        return el.tagName.toLowerCase() === simple.toLowerCase();
      },
      querySelector(selector) {
        return el.querySelectorAll(selector)[0] || null;
      },
      querySelectorAll(selector) {
        const parts = selector.trim().split(/\s+/);
        const matches = [];
        function walk(node, depthMatches) {
          for (const child of node.children) {
            const matched = child.matches(parts[parts.length - 1]);
            if (matched && (parts.length === 1 || depthMatches)) {
              matches.push(child);
            }
            const nextParentOk = parts.length > 1
              ? (depthMatches || child.matches(parts[0]))
              : false;
            walk(child, nextParentOk);
          }
        }
        walk(el, false);
        return matches;
      },
      get innerHTML() { return htmlValue; },
      set innerHTML(html) {
        htmlValue = String(html);
        el.children = [];
        const stack = [el];
        const voidTags = new Set(['input', 'img', 'circle', 'path', 'rect', 'br', 'hr']);
        const tokenRe = /<\/([a-zA-Z0-9]+)>|<([a-zA-Z0-9]+)([^>]*?)(\/?)>/g;
        let match;
        while ((match = tokenRe.exec(htmlValue))) {
          if (match[1]) {
            if (stack.length > 1) stack.pop();
            continue;
          }
          const tagName = match[2].toLowerCase();
          const attrs = match[3] || '';
          const selfClosing = match[4] === '/' || voidTags.has(tagName);
          const child = makeElement(tagName);
          child.className = attr(attrs, 'class');
          const ariaLabel = attr(attrs, 'aria-label');
          if (ariaLabel) child.attributes['aria-label'] = ariaLabel;
          const val = attr(attrs, 'value');
          if (val) child.value = val;
          stack[stack.length - 1].append(child);
          if (!selfClosing) stack.push(child);
        }
      },
    };
    return el;
  }

  const body = makeElement('body');
  const document = {
    body,
    hidden: false,
    fullscreenElement: null,
    createElement: tag => makeElement(tag),
    createElementNS: (_ns, tag) => makeElement(tag),
    createDocumentFragment: () => ({isFragment: true, children: [], append(...n) { this.children.push(...n); }}),
    querySelector: () => null,
    addEventListener() {},
    removeEventListener() {},
  };
  return {document, body};
}

function makeRevision(title) {
  return {
    revision_id: 'rev-test-1',
    status: 'approved',
    title,
    preview: {
      timeline: {ppq: 480, duration_us: 1_000_000, tempo_map: [{tick: 0, microseconds_per_quarter: 500_000}]},
      notes: [{note_id: 'n1', start_tick: 0, duration_tick: 480, pitch: 60}],
    },
  };
}

test('summary modal renders malicious revision.title as plain text without HTML injection', () => {
  const {document, body} = createFakeDom();
  globalThis.document = document;
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.performance = {now: () => 0};

  const xssTitle = '<img src=x onerror="window.__xss=1">曲谱<script>alert(1)</script>';
  const close = openStage(makeRevision(xssTitle));

  try {
    const stageMain = body.querySelector('main');
    assert.ok(stageMain, 'stage main element should be mounted');
    const summaryBtn = stageMain.querySelector('.summary-btn');
    const modal = stageMain.querySelector('.stage-summary-modal');
    assert.ok(summaryBtn && modal);

    summaryBtn.onclick();
    assert.equal(modal.hidden, false);
    assert.equal(modal.querySelectorAll('img').length, 0, 'title must not inject <img> elements');
    assert.equal(modal.querySelectorAll('script').length, 0, 'title must not inject <script> elements');
    assert.ok(!modal.innerHTML.includes('<img'), 'modal.innerHTML must not interpolate raw title HTML');
    const heading = modal.querySelector('.summary-title') || modal.querySelector('h3');
    assert.ok(heading, 'summary heading should exist');
    assert.equal(heading.textContent, xssTitle);
  } finally {
    close();
  }
});

test('summary modal falls back to 未命名曲谱 when revision.title is empty', () => {
  const {document, body} = createFakeDom();
  globalThis.document = document;
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.performance = {now: () => 0};

  const close = openStage(makeRevision(''));

  try {
    const stageMain = body.querySelector('main');
    const summaryBtn = stageMain.querySelector('.summary-btn');
    const modal = stageMain.querySelector('.stage-summary-modal');
    summaryBtn.onclick();
    const heading = modal.querySelector('.summary-title') || modal.querySelector('h3');
    assert.ok(heading);
    assert.equal(heading.textContent, '未命名曲谱');
  } finally {
    close();
  }
});
