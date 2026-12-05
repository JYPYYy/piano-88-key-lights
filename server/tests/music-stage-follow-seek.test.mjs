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

function createStageEnv() {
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
        if (simple.startsWith('.')) return el.className.split(/\s+/).includes(simple.slice(1));
        const attrMatch = simple.match(/^\[([^=]+)="([^"]*)"\]$/);
        if (attrMatch) return el.attributes[attrMatch[1]] === attrMatch[2];
        const dm = simple.match(/^\[data-([a-z-]+)(?:="([^"]*)")?\]$/);
        if (dm) return dm[2] === undefined ? dm[1] in el.dataset : el.dataset[dm[1]] === dm[2];
        return el.tagName.toLowerCase() === simple.toLowerCase();
      },
      querySelector(selector) { return el.querySelectorAll(selector)[0] || null; },
      querySelectorAll(selector) {
        const parts = selector.trim().split(/\s+/);
        const matches = [];
        function walk(node, depthOk) {
          for (const child of node.children) {
            if (child.matches(parts[parts.length - 1]) && (parts.length === 1 || depthOk)) {
              matches.push(child);
            }
            const nextOk = parts.length > 1 ? (depthOk || child.matches(parts[0])) : false;
            walk(child, nextOk);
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
          if (match[1]) { if (stack.length > 1) stack.pop(); continue; }
          const tagName = match[2].toLowerCase();
          const attrs = match[3] || '';
          const selfClosing = match[4] === '/' || voidTags.has(tagName);
          const child = makeElement(tagName);
          child.className = attr(attrs, 'class');
          const al = attr(attrs, 'aria-label');
          if (al) child.attributes['aria-label'] = al;
          const dm = attr(attrs, 'data-mode');
          if (dm) { child.dataset.mode = dm; child.attributes['data-mode'] = dm; }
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

function makeRevision() {
  return {
    revision_id: 'rev-seek-1',
    status: 'approved',
    title: 'Seek Test',
    preview: {
      timeline: {ppq: 480, total_ticks: 2880, duration_us: 3_000_000, tempo_map: [{tick: 0, microseconds_per_quarter: 500_000}]},
      notes: [
        {note_id: 'n1', start_tick: 0, duration_tick: 480, pitch: 60},
        {note_id: 'n2', start_tick: 960, duration_tick: 480, pitch: 64},
        {note_id: 'n3', start_tick: 1920, duration_tick: 480, pitch: 67},
      ],
    },
  };
}

async function flushMicrotasks() {
  for (let i = 0; i < 8; i++) await new Promise(r => setImmediate(r));
}

test('mid-song slider seek dispatches follow_start_us on supports_follow_seek firmware and falls back to locate on legacy firmware', async () => {
  for (const supportsSeek of [true, false]) {
    let nowMs = 5000;
    const {document, body} = createStageEnv();
    globalThis.document = document;
    globalThis.requestAnimationFrame = () => 1;
    globalThis.cancelAnimationFrame = () => {};
    globalThis.performance = {now: () => nowMs};

    const commands = [];
    let currentAck = 1;
    let snapMode = 'off';
    const client = {
      request: async (path, options = {}) => {
        const bodyJson = options.body ? JSON.parse(options.body) : null;
        if (path === '/quality/devices') {
          return {
            items: [{
              device_id: 'piano-1',
              online: true,
              boot_id: 'boot-1',
              session_id: 'sess-1',
              controls_this_session: true,
              device_confirmed: true,
              command: null,
              snapshot: {
                active: true,
                input_connected: true,
                supports_locate: true,
                supports_follow: true,
                supports_follow_seek: supportsSeek,
                mode: snapMode,
                ack_id: currentAck,
                follow: {index: 0, total: 3, notes: snapMode === 'follow' ? 1 : 0},
              },
            }],
          };
        }
        if (path.endsWith('/commands')) {
          commands.push(bodyJson);
          if (bodyJson.action !== 'renew') currentAck++;
          if (bodyJson.action === 'mode') snapMode = bodyJson.mode;
          return {id: currentAck, status: 'queued', session_id: 'sess-1'};
        }
        return {group_count: 3, page_count: 1};
      },
    };

    const close = openStage(makeRevision(), null, client);
    try {
      await flushMicrotasks();
      const stageMain = body.querySelector('main');
      const practiceBtn = stageMain.querySelector('[data-mode="practice_wait"]');
      const slider = stageMain.querySelector('[aria-label="原谱进度"]');

      practiceBtn.onclick();
      await flushMicrotasks();
      nowMs += 2000;
      await flushMicrotasks();
      commands.length = 0;

      // Scrub past first chord (t = 0.8s -> step at 1.0s = 1_000_000us)
      slider.value = '0.8';
      slider.oninput();
      await flushMicrotasks();

      const modeCmd = commands.find(c => c.action === 'mode');
      assert.ok(modeCmd, `expected mode command for supportsSeek=${supportsSeek}`);
      if (supportsSeek) {
        assert.equal(modeCmd.mode, 'follow');
        assert.equal(modeCmd.follow_start_us, 1_000_000);
      } else {
        assert.equal(modeCmd.mode, 'locate');
        assert.equal(modeCmd.follow_start_us, undefined);
        assert.deepEqual(modeCmd.targets, [64]);
      }
    } finally {
      close();
    }
  }
});

test('continuous multi-event slider drag (T1 -> T2 -> T3) coalesces in-flight seeks and delivers final T3 without settling on T1, and range submit updates assignment', async () => {
  let nowMs = 10_000;
  const {document, body} = createStageEnv();
  globalThis.document = document;
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.performance = {now: () => nowMs};

  const commands = [];
  const assignments = [];
  let currentAck = 10;
  let snapMode = 'off';
  let releaseFirstSeek = null;

  const revision = {
    revision_id: 'rev-seek-drag',
    status: 'approved',
    title: 'Continuous Drag Test',
    preview: {
      timeline: {ppq: 480, total_ticks: 3840, duration_us: 4_000_000, tempo_map: [{tick: 0, microseconds_per_quarter: 500_000}]},
      notes: [
        {note_id: 'n0', start_tick: 0, duration_tick: 360, pitch: 60},
        {note_id: 'n1', start_tick: 960, duration_tick: 360, pitch: 62},
        {note_id: 'n2', start_tick: 1920, duration_tick: 360, pitch: 64},
        {note_id: 'n3', start_tick: 2880, duration_tick: 360, pitch: 67},
      ],
    },
  };

  const client = {
    request: async (path, options = {}) => {
      const bodyJson = options.body ? JSON.parse(options.body) : null;
      if (path === '/quality/devices') {
        return {
          items: [{
            device_id: 'piano-1',
            online: true,
            boot_id: 'boot-1',
            session_id: 'sess-1',
            controls_this_session: true,
            device_confirmed: true,
            command: null,
            snapshot: {
              active: true,
              input_connected: true,
              supports_locate: true,
              supports_follow: true,
              supports_follow_seek: true,
              mode: snapMode,
              ack_id: currentAck,
              follow: {index: 0, total: 4, notes: snapMode === 'follow' ? 1 : 0},
            },
          }],
        };
      }
      if (path.endsWith('/assignment') && options.method === 'PUT') {
        assignments.push(bodyJson);
        return {group_count: 4, page_count: 1};
      }
      if (path.endsWith('/commands')) {
        commands.push(bodyJson);
        if (bodyJson.action === 'mode' && bodyJson.follow_start_us === 1_000_000) {
          await new Promise(resolve => { releaseFirstSeek = resolve; });
        }
        if (bodyJson.action !== 'renew') currentAck++;
        if (bodyJson.action === 'mode') snapMode = bodyJson.mode;
        return {id: currentAck, status: 'queued', session_id: 'sess-1'};
      }
      return {};
    },
  };

  const close = openStage(revision, null, client);
  try {
    await flushMicrotasks();
    const stageMain = body.querySelector('main');
    const practiceBtn = stageMain.querySelector('[data-mode="practice_wait"]');
    const slider = stageMain.querySelector('[aria-label="原谱进度"]');

    practiceBtn.onclick();
    await flushMicrotasks();
    nowMs += 2000;
    await flushMicrotasks();
    commands.length = 0;

    // Rapid continuous drag: T1 (1.0s) starts in-flight POST; T2 (2.0s) & T3 (3.0s) fire before T1 finishes
    slider.value = '0.9';
    slider.oninput(); // -> T1 = 1_000_000us (in-flight)
    slider.value = '1.9';
    slider.oninput(); // -> T2 = 2_000_000us (coalesced)
    slider.value = '2.9';
    slider.oninput(); // -> T3 = 3_000_000us (latest target)

    assert.equal(commands.length, 1, 'only T1 should be sent while in-flight');
    assert.equal(commands[0].follow_start_us, 1_000_000);
    assert.ok(typeof releaseFirstSeek === 'function');

    releaseFirstSeek();
    await flushMicrotasks();

    const followSeeks = commands.filter(c => c.action === 'mode' && c.mode === 'follow');
    assert.equal(followSeeks.length, 2, 'coalesced drag must send T1 then flush final T3 without intermediate T2 spam');
    assert.equal(followSeeks[1].follow_start_us, 3_000_000, 'final T3 follow_start_us must reach backend');

    // Verify A-B range submit triggers PUT /assignment via syncStageHardware
    assignments.length = 0;
    const rangeForm = stageMain.querySelector('.range-controls');
    const aInput = rangeForm.querySelector('[aria-label="A点原谱秒数"]');
    const bInput = rangeForm.querySelector('[aria-label="B点原谱秒数"]');
    aInput.value = '1.0';
    bInput.value = '3.8';
    rangeForm.onsubmit({preventDefault() {}});
    await flushMicrotasks();
    assert.equal(assignments.length, 1, 'A-B range submit must immediately PUT sliced assignment');
    assert.equal(assignments[0].a_us, 1_000_000);
    assert.equal(assignments[0].b_us, 3_800_000);
  } finally {
    close();
  }
});
