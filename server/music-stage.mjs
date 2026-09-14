import {keyboardLayout, practiceTimeline, pedalStateAt, livePedalStates} from './music-timeline.mjs';
import {selectPracticeRange} from './practice-range.mjs';

export function openStage(revision, onClose, client) {
  const score = practiceTimeline(revision);
  const main = document.createElement('main');
  main.className = 'stage';
  main.style.cssText = 'position:fixed;inset:0;z-index:50';
  main.innerHTML = `<header class="stage-top"><div class="row"><button class="back" aria-label="返回曲库">‹</button><div class="stage-title"><h2>已确认曲谱</h2><small class="version"></small></div></div><span class="badge">谱面预览 · 跟弹在曲库页</span></header><div class="stage-tools"><div class="seg"><button data-mode="wait" disabled title="这一页不接收真实按键；回曲库页点“用真琴开始跟弹”">等待按齐 · 在曲库页</button><button class="selected" data-mode="preview">谱面预览</button></div><small>手别未知 · 不生成个人评分</small></div><div class="waterfall"><div class="wait-callout"><b>跟弹在曲库页</b><small>这一页只做谱面预览，不接收真实按键。跟弹已经可以用了：退回曲库页，在这一首上点“用真琴开始跟弹”，设备会逐组点亮该按的键。</small></div><div class="notes"></div></div><div class="hitline"></div><div class="keyboard" aria-label="完整88键钢琴 A0至C8"></div><section class="transport"><div class="timeline-labels"><span class="time"></span><span>原谱秒数</span></div><input class="wide" type="range" min="0" step="0.01" value="0" aria-label="原谱进度"><div class="controls"><div><button class="play" disabled>跟弹在曲库页</button><button class="secondary restart">↺ 重来</button></div><div><label>速度 <select aria-label="练习速度"><option value="0.5">0.50×</option><option value="0.75">0.75×</option><option value="1" selected>1.00×</option></select></label></div></div><div class="stage-bottom"><span>保持页面前台 · 隐藏页面自动暂停</span><span class="warning"></span></div></section>`;
  const $ = selector => main.querySelector(selector);
  $('.stage-title h2').textContent = revision.title || '未命名曲谱';
  $('.stage-title h2').style.cssText = 'max-width:65vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
  $('.stage-title h2').title = revision.title || '未命名曲谱';
  $('.version').textContent = `${score.revisionId} · 全88键 A0–C8`;
  $('.warning').textContent = score.outsideKeyboard ? `${score.outsideKeyboard} 个音超出88键范围，未改音高` : '谱面预览不发声、不驱动设备';
  const pedalPanel = document.createElement('div');
  pedalPanel.className = 'score-pedal';
  pedalPanel.style.cssText = 'flex-shrink:0;display:flex;align-items:center;justify-content:center;gap:6px;padding:8px;background:#142431';
  pedalPanel.innerHTML = `<svg viewBox="0 0 112 210" role="img" aria-label="谱面踏板提示；实踩未检测" style="width:100%;max-height:100%"><g fill="none" stroke="#78929f" stroke-width="3" stroke-dasharray="4 4"><rect x="5" y="116" width="20" height="65" rx="10"/><rect x="32" y="116" width="20" height="65" rx="10"/></g><path class="pedal-arrow" d="M83 25V72M66 55L83 72L100 55" fill="none" stroke="#70e2d5" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/><rect class="pedal-body" x="61" y="99" width="43" height="87" rx="20" fill="none" stroke="#78929f" stroke-width="4"/><circle class="pedal-unknown" cx="83" cy="141" r="8" fill="#78929f"/><circle class="pedal-next" cx="83" cy="12" r="5" fill="#ffffff" visibility="hidden"/></svg>`;
  pedalPanel.setAttribute('aria-label', '谱面延音踏板提示');
  main.insertBefore(pedalPanel, $('.transport'));
  const notice = $('.wait-callout');
  main.insertBefore(notice, $('.waterfall'));
  notice.style.cssText = 'position:static;transform:none;margin:0 16px 8px;padding:8px 12px;flex-shrink:0;text-align:left';
  $('.notes').style.cssText = 'position:absolute;inset:0;overflow:hidden';
  const stageStyle = document.createElement('style');
  stageStyle.textContent = `.stage .stage-top{height:auto;min-height:64px;padding:12px 16px;flex-wrap:wrap}.stage .stage-title{min-width:0}.stage .version{display:block;max-width:65vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.stage .stage-tools{height:auto;min-height:54px;padding:6px 16px;flex-wrap:wrap}.stage .waterfall{min-height:160px}.stage .controls,.stage .controls>div,.stage .stage-bottom,.stage .timeline-labels{flex-wrap:wrap;gap:8px}.stage .transport{padding:10px 16px}.stage .fallnote{border-radius:2px;min-width:0}.stage .keyboard{height:100px}.stage{overflow-y:auto}.stage [hidden]{display:none!important}@media(max-height:550px){.stage .keyboard{height:64px}.stage .waterfall{min-height:120px}.stage .wait-callout small{display:block}.stage .stage-bottom{display:none}}`;
  stageStyle.textContent += `.stage .piano-scroll{flex:1;min-height:220px;overflow-x:auto;overflow-y:hidden}.stage .piano-roll{height:100%;min-width:100%;display:flex;flex-direction:column}.stage .piano-roll .waterfall{min-height:120px}.stage .fallnote{border-bottom:2px solid #163846}.stage .piano-scroll{scrollbar-color:#527889 #142431;scrollbar-width:thin}`;
  stageStyle.textContent += `@media(orientation:landscape) and (max-height:550px){.stage{overflow:hidden}.stage .stage-top{min-height:44px;height:44px;padding:2px 12px;flex-wrap:nowrap}.stage .stage-title h2{font-size:13px}.stage .version{display:none}.stage .stage-tools{min-height:44px;height:44px;padding:0 12px;flex-wrap:nowrap}.stage .wait-callout{margin:0!important;padding:2px 12px!important;border:0;border-radius:0;min-height:22px}.stage .wait-callout b{display:inline;font-size:11px;margin:0}.stage .wait-callout small{display:none}.stage .piano-scroll{min-height:0}.stage .piano-roll .waterfall{min-height:30px}.stage .keyboard{height:58px}.stage .score-pedal{padding:3px 12px!important;font-size:10px!important}.stage .transport{padding:2px 12px 4px}.stage .timeline-labels{margin:0;font-size:9px}.stage .transport>input{height:12px;margin:0;display:block}.stage .controls{margin:0;flex-wrap:nowrap}.stage .controls button,.stage .controls select{min-height:36px;padding:4px 10px}.stage .controls>div{flex-wrap:nowrap}.stage .stage-bottom{display:none}}`;
  main.append(stageStyle);
  const pianoScroll = document.createElement('div');
  pianoScroll.className = 'piano-scroll';
  pianoScroll.setAttribute('aria-label', '左右滑动查看88键和对应音符');
  const pianoRoll = document.createElement('div');
  pianoRoll.className = 'piano-roll';
  main.insertBefore(pianoScroll, $('.waterfall'));
  pianoRoll.append($('.waterfall'), $('.hitline'), $('.keyboard'));
  pianoScroll.append(pianoRoll);
  const performanceArea = document.createElement('div');
  performanceArea.className = 'performance-area';
  main.insertBefore(performanceArea, pianoScroll);
  performanceArea.append(pianoScroll, pedalPanel);
  stageStyle.textContent += `.stage .score-pedal{width:116px}.stage .performance-area{display:flex;flex:1;min-height:220px;overflow:hidden}.stage .performance-area .piano-scroll{min-width:0}.stage .score-pedal[data-state="down"] .pedal-body{fill:#70e2d5;stroke:#70e2d5;transform:translateY(7px) scaleY(.94);transform-origin:center}.stage .score-pedal[data-state="up"] .pedal-arrow{transform:rotate(180deg);transform-origin:83px 49px}.stage .score-pedal[data-state="unknown"] .pedal-arrow,.stage .score-pedal[data-state="mixed"] .pedal-arrow{visibility:hidden}.stage .score-pedal[data-state="down"] .pedal-unknown,.stage .score-pedal[data-state="up"] .pedal-unknown{visibility:hidden}@media(orientation:landscape) and (max-height:550px){.stage .performance-area{min-height:0}.stage .score-pedal{width:78px;padding:4px!important}}@media(min-width:1000px) and (min-height:600px){.stage .score-pedal{width:144px}}`;

  let disposed = false, checking = false;
  let liveDevice = null, liveRequestedAt = 0, selectedDeviceId = null;
  const liveIndicators = [83, 42, 15].map((x, index) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
    node.setAttribute('cx', x);
    node.setAttribute('cy', '197');
    node.setAttribute('r', index === 0 ? '9' : '6');
    node.setAttribute('stroke-width', '3');
    pedalPanel.querySelector('svg').append(node);
    return node;
  });
  function drawLivePedals() {
    const states = livePedalStates(liveDevice, performance.now() - liveRequestedAt);
    states.forEach((state, index) => {
      const node = liveIndicators[index];
      node.setAttribute('fill', state === 'down' ? '#ffffff' : '#142431');
      node.setAttribute('stroke', state === 'unknown' ? '#78929f' : '#ffffff');
      node.setAttribute('stroke-dasharray', state === 'unknown' ? '2 3' : 'none');
      node.setAttribute('cy', state === 'down' ? '200' : '193');
    });
    const labels = {down: '踩下', up: '松开', unknown: '未知'};
    pedalPanel.querySelector('svg').setAttribute('aria-label',
      `${pedalStateAt(score, time).label}；实际延音${labels[states[0]]}，保持音${labels[states[1]]}，柔音${labels[states[2]]}`);
  }
  async function connectionStatus() {
    if (!client || disposed || checking) return;
    checking = true;
    const requestedAt = performance.now();
    try {
      const result = await client.request('/quality/devices');
      if (disposed) return;
      const devices = result.items || [];
      const device = selectedDeviceId ? devices.find(item => item.device_id === selectedDeviceId)
        : devices.find(item => item.online && item.snapshot?.input_connected === true) || devices[0];
      if (device) selectedDeviceId = device.device_id;
      liveDevice = device;
      liveRequestedAt = requestedAt;
      $('.badge').textContent = !device ? '尚未绑定设备' : !device.online ? '设备离线 · 钢琴状态未知'
        : device.snapshot?.input_connected === true ? '钢琴 USB 已连接'
          : device.snapshot?.input_connected === false ? '钢琴 USB 未连接' : '钢琴连接状态未上报';
      notice.querySelector('small').textContent = '连接状态来自真实设备。这一页只做谱面预览；跟弹在曲库页，这一首上点“用真琴开始跟弹”。';
    } catch {
      liveDevice = null;
      if (!disposed) $('.badge').textContent = '状态获取失败 · 钢琴连接未知';
    } finally { checking = false; }
  }
  const connectionTimer = setInterval(connectionStatus, 500);
  connectionStatus();
  const positions = new Map();
  for (const key of keyboardLayout()) {
    positions.set(key.pitch, key);
    const node = document.createElement('div');
    node.className = 'key ' + (key.black ? 'black' : 'white');
    node.dataset.midi = key.pitch;
    node.style.cssText = `left:${key.left * 100}%;width:${key.width * 100}%`;
    if (key.pitch === 21 || key.pitch % 12 === 0) {
      const label = document.createElement('span');
      label.textContent = key.pitch === 21 ? 'A0' : 'C' + (key.pitch / 12 - 1);
      node.append(label);
    }
    $('.keyboard').append(node);
  }
  const rangeControls = document.createElement('form');
  rangeControls.style.cssText = 'display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px';
  rangeControls.innerHTML = `<label>A <input aria-label="A点原谱秒数" type="number" min="0" step="0.01" value="0" style="width:80px;min-height:44px"></label><label>B <input aria-label="B点原谱秒数" type="number" min="0" step="0.01" style="width:80px;min-height:44px"></label><button class="secondary" type="submit">应用A–B</button><label><input type="checkbox" aria-label="循环谱面预览">循环预览</label><span role="status" class="range-status"></span>`;
  rangeControls.hidden = true;
  rangeControls.style.cssText += ';flex-shrink:0;background:#233847;padding:12px;border-radius:12px;margin:8px 16px';
  main.insertBefore(rangeControls, $('.transport'));
  const rangeButton = document.createElement('button');
  rangeButton.className = 'secondary';
  rangeButton.textContent = 'A–B选段';
  rangeButton.onclick = () => { pause(); rangeControls.hidden = !rangeControls.hidden; };
  $('.controls').append(rangeButton);
  const aInput = rangeControls.querySelector('[aria-label="A点原谱秒数"]');
  const bInput = rangeControls.querySelector('[aria-label="B点原谱秒数"]');
  const loopInput = rangeControls.querySelector('[type="checkbox"]');
  bInput.value = score.duration;
  let rangeA = 0, rangeB = score.duration, loops = 0;
  let time = 0, playing = false, mode = 'preview', previous = null, frame;
  const slider = $('[aria-label="原谱进度"]');
  slider.max = score.duration;
  function pause() {
    playing = false;
    previous = null;
    $('.play').textContent = mode === 'wait' ? '跟弹在曲库页' : '▶ 预览谱面';
  }
  function draw() {
    $('.time').textContent = `${time.toFixed(2)} / ${score.duration.toFixed(2)} 秒 · A ${rangeA.toFixed(2)}–B ${rangeB.toFixed(2)} · 循环 ${loops} 次`;
    slider.value = time;
    const pedal = pedalStateAt(score, time);
    drawLivePedals();
    pedalPanel.dataset.state = pedal.state;
    const nextPedal = score.pedals.find(event => event.time > time && event.time <= rangeB &&
      pedalStateAt(score, event.time).state !== pedal.state);
    const cue = pedalPanel.querySelector('.pedal-next');
    const remaining = nextPedal ? nextPedal.time - time : Infinity;
    cue.setAttribute('visibility', remaining <= 2 ? 'visible' : 'hidden');
    cue.setAttribute('cy', String(12 + 65 * Math.max(0, 1 - remaining / 2)));
    pedalPanel.style.borderColor = pedal.state === 'down' ? '#ffca7a' : '#78929f';
    const fragment = document.createDocumentFragment();
    for (const note of score.notes) {
      if (note.start > time + 4) break;
      if (note.end < time || note.start < rangeA || note.start >= rangeB) continue;
      const key = positions.get(note.pitch);
      if (!key) continue;
      const node = document.createElement('div');
      node.className = 'fallnote';
      node.dataset.noteId = note.note_id;
      const laneWidth = 0.58 / 52 * 100;
      node.style.cssText = `left:${(key.left + key.width / 2) * 100 - laneWidth / 2}%;width:${laneWidth}%;bottom:${(note.start - time) / 4 * 100}%;height:max(5px,${(note.end - note.start) / 4 * 100}%)`;
      node.title = `MIDI ${note.pitch} · ${(note.end - note.start).toFixed(3)} 秒`;
      node.dataset.short = note.end - note.start < 0.08 ? 'true' : 'false';
      fragment.append(node);
    }
    $('.notes').replaceChildren(fragment);
  }
  function animate(now) {
    drawLivePedals();
    if (playing) {
      if (previous !== null) time = Math.min(rangeB, time + (now - previous) / 1000 * Number($('select').value));
      previous = now;
      draw();
      if (time >= rangeB) {
        if (loopInput.checked) { time = rangeA; loops++; previous = null; draw(); }
        else pause();
      }
    }
    frame = requestAnimationFrame(animate);
  }
  for (const button of main.querySelectorAll('[data-mode]')) button.onclick = () => {
    mode = button.dataset.mode;
    pause();
    main.querySelectorAll('[data-mode]').forEach(node => node.classList.toggle('selected', node === button));
    $('.play').disabled = mode === 'wait' || score.duration === 0;
    $('.wait-callout').hidden = mode !== 'wait';
  };
  $('.play').onclick = () => {
    if (playing) pause();
    else if (mode === 'preview') {
      if (time >= rangeB) time = rangeA;
      playing = true;
      previous = null;
      $('.play').textContent = 'Ⅱ 暂停预览';
    }
  };
  slider.oninput = () => { pause(); time = Number(slider.value); draw(); };
  $('.restart').onclick = () => { pause(); time = rangeA; loops = 0; draw(); };
  rangeControls.onsubmit = event => {
    event.preventDefault();
    pause();
    try {
      if (!aInput.value.trim() || !bInput.value.trim()) throw new Error('invalid_practice_range');
      const range = selectPracticeRange(score, Number(aInput.value), Number(bInput.value));
      rangeA = range.a; rangeB = range.b; time = rangeA; loops = 0;
      slider.min = rangeA; slider.max = rangeB;
      rangeControls.querySelector('.range-status').textContent = '已应用，预览保持暂停。';
      draw();
    } catch (error) {
      rangeControls.querySelector('.range-status').textContent = error.message === 'range_crosses_sustained_note'
        ? '边界切过长音，请移动到音符边界；旧范围未变。' : '范围无效或没有可练音符；旧范围未变。';
    }
  };
  const visibility = () => { if (document.hidden) pause(); };
  document.addEventListener('visibilitychange', visibility);
  function close() {
    disposed = true;
    clearInterval(connectionTimer);
    cancelAnimationFrame(frame);
    document.removeEventListener('visibilitychange', visibility);
    main.remove();
    if (libraryPage) libraryPage.hidden = false;
    document.body.style.overflow = previousOverflow;
    onClose?.();
  }
  $('.back').onclick = close;
  const libraryPage = document.querySelector('main.phone');
  const previousOverflow = document.body.style.overflow;
  if (libraryPage) libraryPage.hidden = true;
  document.body.style.overflow = 'hidden';
  document.body.append(main);
  pianoScroll.scrollLeft = Math.max(0, (pianoRoll.scrollWidth - pianoScroll.clientWidth) / 2);
  $('.play').disabled = score.duration === 0;
  $('.play').textContent = '▶ 预览谱面';
  $('.wait-callout').hidden = true;
  draw();
  frame = requestAnimationFrame(animate);
  return close;
}
