import {keyboardLayout, practiceTimeline, pedalStateAt, livePedalStates} from './music-timeline.mjs';
import {selectPracticeRange} from './practice-range.mjs';
import {
  PLAY_MODES,
  HAND_FILTERS,
  AUDIO_MODES,
  DEFAULT_SPLIT_NOTE,
  buildKeyboardLayout,
  projectNotesForPlayMode,
  createPracticeScorer,
  renderSynthesiaFrame,
  renderGrandStaff,
  computeKeyRangeViewport,
  buildMeasureSpans,
  midiFromKeyboardEvent,
  clampOctaveShift,
  createPianoSynthesizer,
  readStagePreferences,
  saveStagePreferences,
  readPracticeBest,
  savePracticeBest,
  buildBeatGrid,
  estimateInitialBpm,
} from './synthesia-engine.mjs';

export function openStage(revision, onClose, client, options = {}) {
  const score = practiceTimeline(revision);
  const main = document.createElement('main');
  main.className = 'stage light-theme';
  main.style.cssText = 'position:fixed;inset:0;z-index:50';
  main.innerHTML = `<header class="stage-top"><div class="row" style="min-width:0;gap:10px"><button class="back" aria-label="返回曲库">‹</button><div class="stage-title"><h2>已确认曲谱</h2><small class="version"></small></div></div><div class="seg"><button data-mode="wait" disabled hidden title="这一页默认预览不接收真实按键；回曲库页点“用真琴开始跟弹”驱动灯带，或切右侧互动模式">等待按齐 · 在曲库页</button><button class="selected" data-mode="preview">🎵 预览</button><button data-mode="practice_wait">🎯 跟弹</button><button data-mode="rhythm">⚡ 节奏</button></div><div class="row" style="gap:6px;flex-wrap:wrap"><button type="button" class="secondary notation-btn active-toggle" aria-label="切换五线谱对照" title="快捷键 F2" style="min-height:30px;padding:4px 10px;font-size:12px;border-radius:999px">🎼 五线谱</button><button type="button" class="secondary theme-btn" aria-label="切换浅色或深色舞台" style="min-height:30px;padding:4px 10px;font-size:12px;border-radius:999px">🌙 深色</button><button type="button" class="secondary hw-follow-btn" style="min-height:30px;padding:4px 10px;font-size:12px;border-radius:999px">💡 用真琴开始跟弹</button><button type="button" class="secondary settings-btn" aria-label="展开或收起舞台设置" style="min-height:30px;padding:4px 10px;font-size:12px;border-radius:999px">⚙️ 设置</button><select class="device-select" aria-label="选择真琴设备" hidden style="min-height:28px;padding:2px 8px;border-radius:999px;font-size:11px"></select><span class="badge">真琴状态检测中</span><button type="button" class="secondary fullscreen-btn" aria-label="全屏显示" style="min-height:30px;padding:4px 9px;font-size:12px;border-radius:999px">⛶</button></div></header><div class="stage-tools" hidden><div class="settings-head"><b>舞台设置</b><button type="button" class="secondary settings-close" style="min-height:26px;padding:2px 10px;font-size:11px">完成</button></div><div class="synthesia-bar"><label>编制 <select class="play-mode-select" aria-label="演奏编制"><option value="single" selected>单人模式（左蓝/右绿）</option><option value="duet_coop">双人四手联弹（1P左/2P右）</option><option value="duet_pk">双人同曲PK（1P vs 2P）</option></select></label><label class="hand-label">分练 <select class="hand-select" aria-label="左右手分练"><option value="both" selected>👐 双手合练</option><option value="right">🤚 仅练右手（左手伴奏）</option><option value="left">✋ 仅练左手（右手伴奏）</option></select></label><label class="split-label" hidden>分界键 <select class="split-select" aria-label="双人分界键"><option value="48">C3 (48)</option><option value="53">F3 (53)</option><option value="60" selected>C4 中央C (60)</option><option value="65">F4 (65)</option><option value="72">C5 (72)</option></select></label><label>音源 <select class="audio-select" aria-label="音源策略"><option value="real_piano_mute" selected>🔇 真琴发声（网页静音）</option><option value="preview_only">🔊 试听与自动伴奏发声</option><option value="always_on">🎹 全程网页琴声（无琴试玩）</option></select></label><label>音标 <select class="label-select" aria-label="音符标签"><option value="pitch" selected>音名 (C4)</option><option value="solfege">唱名 (Do4)</option><option value="off">无标签</option></select></label><label>琴键范围 <select class="keyview-select" aria-label="琴键显示范围"><option value="auto" selected>🔭 聚焦曲目音域（宽键）</option><option value="full88">🎹 完整 88 键全景</option></select></label><label>落音速度 <select class="zoom-select" aria-label="瀑布流缩放"><option value="0.75">0.75× 广角预判</option><option value="1" selected>1.00× 标准节奏</option><option value="1.5">1.50× 精细间距</option></select></label><div class="settings-toggles"><button type="button" class="secondary metronome-btn" style="min-height:32px;padding:4px 10px;font-size:12px">⏱ 节拍器</button><button type="button" class="secondary countin-btn" style="min-height:32px;padding:4px 10px;font-size:12px">🎬 预备拍</button><span class="octave-wrap" style="font-size:12px;display:inline-flex;align-items:center;gap:6px;white-space:nowrap">键盘八度<button type="button" class="secondary oct-down" aria-label="降一个八度" style="min-width:28px;min-height:26px;padding:2px 8px;border-radius:8px;font-size:12px">－</button><b class="oct-val" style="display:inline-block;min-width:22px;text-align:center;font-variant-numeric:tabular-nums">0</b><button type="button" class="secondary oct-up" aria-label="升一个八度" style="min-width:28px;min-height:26px;padding:2px 8px;border-radius:8px;font-size:12px">＋</button></span><button type="button" class="secondary midi-btn" style="min-height:32px;padding:4px 10px;font-size:12px">🎹 连接MIDI</button></div></div><small class="score-hud" hidden>手别自动分色 · 支持单人 / 双人四手联弹 / 双人同曲PK</small></div><div class="notation-wrap"><canvas class="notation-canvas" width="960" height="92" aria-label="双行五线谱实时对照"></canvas></div><div class="waterfall"><div class="wait-callout" hidden><b>跟弹在曲库页</b><small>这一页默认做谱面预览，不接收真实按键。若要真琴灯带引路：退回曲库页，在这一首上点“用真琴开始跟弹”，设备会逐组点亮该按的键。</small></div><div class="synth-hud-overlay" aria-live="polite"></div><div class="hud-countdown" hidden></div><div class="stage-summary-modal" hidden></div><canvas class="synthesia-canvas" width="1040" height="440" aria-label="Synthesia 60fps 瀑布流与88键互动舞台" style="position:absolute;inset:0;width:100%;height:100%;display:block;pointer-events:none;z-index:2"></canvas><div class="notes"></div></div><div class="hitline"></div><div class="keyboard" aria-label="完整88键钢琴 A0至C8"></div><section class="transport"><div class="timeline-labels"><span class="time"></span><span class="warning" style="color:#94a3b8"></span></div><input class="wide" type="range" min="0" step="0.01" value="0" aria-label="原谱进度"><div class="controls"><div><button class="play" disabled>跟弹在曲库页</button><button class="secondary restart">↺ 重来</button></div><div><label style="font-size:12px">速度 <select class="speed-select" aria-label="练习速度"><option value="0.5">0.50×</option><option value="0.75">0.75×</option><option value="1" selected>1.00×</option><option value="1.25">1.25×</option></select></label><button type="button" class="secondary summary-btn" style="min-height:34px;padding:4px 12px;font-size:12px">🏆 结算卡</button></div></div></section>`;
  const $ = selector => main.querySelector(selector);
  $('.stage-title h2').textContent = revision.title || '未命名曲谱';
  $('.stage-title h2').style.cssText = 'max-width:28vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap';
  $('.stage-title h2').title = revision.title || '未命名曲谱';
  $('.version').textContent = `${score.notes.length} 音 · ${(score.duration || 0).toFixed(1)}s`;
  $('.warning').textContent = score.outsideKeyboard ? `${score.outsideKeyboard} 音超出88键，已保留` : '空格播放 · F2五线谱 · Z-M/Q-P 试弹 · [ ] 八度';
  const pedalPanel = document.createElement('div');
  pedalPanel.className = 'score-pedal';
  pedalPanel.style.cssText = 'flex-shrink:0;display:flex;align-items:center;justify-content:center;gap:6px;padding:6px;background:#09111f;border-left:1px solid rgba(148,163,184,0.12)';
  pedalPanel.innerHTML = `<svg viewBox="0 0 112 210" role="img" aria-label="谱面踏板提示；实踩未检测" style="width:100%;max-height:100%"><g fill="none" stroke="#64748b" stroke-width="3" stroke-dasharray="4 4"><rect x="5" y="116" width="20" height="65" rx="10"/><rect x="32" y="116" width="20" height="65" rx="10"/></g><path class="pedal-arrow" d="M83 25V72M66 55L83 72L100 55" fill="none" stroke="#38bdf8" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/><rect class="pedal-body" x="61" y="99" width="43" height="87" rx="20" fill="none" stroke="#64748b" stroke-width="4"/><circle class="pedal-unknown" cx="83" cy="141" r="8" fill="#64748b"/><circle class="pedal-next" cx="83" cy="12" r="5" fill="#ffffff" visibility="hidden"/></svg>`;
  pedalPanel.setAttribute('aria-label', '谱面延音踏板提示');
  main.insertBefore(pedalPanel, $('.transport'));
  const notice = $('.wait-callout');
  main.insertBefore(notice, $('.notation-wrap'));
  notice.style.cssText = 'position:static;transform:none;margin:0 16px 6px;padding:7px 12px;flex-shrink:0;text-align:left';
  $('.notes').style.cssText = 'position:absolute;inset:0;overflow:hidden;opacity:0;pointer-events:none';
  const stageStyle = document.createElement('style');
  stageStyle.textContent = `.stage{background:#050a14;color:#f1f5f9;font-family:'Segoe UI',system-ui,-apple-system,sans-serif}.stage .stage-top{height:auto;min-height:48px;padding:6px 14px;gap:8px;flex-wrap:wrap;background:rgba(9,16,29,0.96);backdrop-filter:blur(14px);border-bottom:1px solid rgba(148,163,184,0.14)}.stage .stage-title{min-width:0}.stage .stage-title h2{font-size:15px;font-weight:700;color:#f8fafc;margin-bottom:1px}.stage .version{display:block;font-size:10px;color:#94a3b8;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.stage .badge{background:rgba(30,41,59,0.85);border:1px solid rgba(56,189,248,0.35);color:#bae6fd;border-radius:999px;padding:3px 9px;font-size:11px;font-weight:600}.stage .stage-tools{position:absolute;top:52px;right:14px;z-index:20;height:auto;width:min(480px,calc(100vw - 24px));max-height:calc(100dvh - 68px);overflow-y:auto;background:rgba(11,20,34,0.96);backdrop-filter:blur(16px);border:1px solid rgba(56,189,248,0.3);border-radius:16px;padding:14px 16px;box-shadow:0 20px 55px rgba(0,0,0,0.75);display:block}.stage .settings-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;font-size:13px;color:#e2e8f0}.stage .synthesia-bar{display:grid;grid-template-columns:1fr 1fr;gap:10px}.stage .synthesia-bar label{display:flex;flex-direction:column;gap:4px;font-size:11px;color:#94a3b8}.stage .synthesia-bar select{background:#0f1c2e;color:#e2e8f0;border:1px solid rgba(148,163,184,0.24);border-radius:8px;padding:5px 8px;font-size:12px;min-height:32px;width:100%}.stage .settings-toggles{grid-column:1 / -1;display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding-top:6px;border-top:1px solid rgba(148,163,184,0.14)}.stage .seg{background:#0b1322;padding:3px;border-radius:999px;border:1px solid rgba(148,163,184,0.18);display:inline-flex;gap:2px}.stage .seg button{min-height:28px;padding:3px 11px;border-radius:999px;font-size:12px;font-weight:600;color:#94a3b8;transition:all .15s ease}.stage .seg .selected{background:linear-gradient(135deg,#0ea5e9,#10b981);color:#04131d;box-shadow:0 2px 10px rgba(16,185,129,0.28)}.stage .notation-wrap{height:92px;flex-shrink:0;width:100%;background:#09111f;border-bottom:1px solid rgba(56,189,248,0.18)}.stage .notation-canvas{display:block;width:100%;height:100%}.stage .waterfall{min-height:200px;position:relative;background:#080f1a}.stage .hitline{height:3px;background:linear-gradient(90deg,#38bdf8,#34d399,#a855f7);box-shadow:0 -4px 18px rgba(56,189,248,0.55)}.stage .keyboard{height:112px;cursor:pointer;user-select:none;background:#050a12;box-shadow:inset 0 4px 10px rgba(0,0,0,0.65)}.stage .key.white{background:linear-gradient(180deg,#eef2f6 0%,#ffffff 20%,#e2e8f0 90%,#cbd5e1 100%);border:1px solid #475569;border-top:0;border-radius:0 0 5px 5px;box-shadow:inset 0 -5px 0 #94a3b8}.stage .key.black{background:linear-gradient(180deg,#243146 0%,#0f172a 76%,#020617 100%);border:1px solid #020617;border-radius:0 0 4px 4px;box-shadow:1px 4px 6px rgba(0,0,0,0.68),inset 0 -4px 0 #334155}.stage .key.held-live{background:linear-gradient(180deg,#6ee7b7 0%,#10b981 100%)!important;color:#022c22!important;transform:translateY(2px);box-shadow:0 0 18px rgba(16,185,129,0.9),inset 0 -2px 0 #047857!important}.stage .key.target-live{background:linear-gradient(180deg,#fef08a 0%,#facc15 100%)!important;outline:2px solid #f59e0b;outline-offset:-2px;box-shadow:0 0 16px rgba(250,204,21,0.82)!important}.stage .controls,.stage .controls>div,.stage .timeline-labels{flex-wrap:wrap;gap:8px}.stage .transport{padding:6px 14px 8px;background:#09111f;border-top:1px solid rgba(148,163,184,0.14)}.stage .transport input[type=range]{accent-color:#38bdf8;cursor:pointer;margin:2px 0}.stage .controls{margin-top:4px}.stage .play{background:linear-gradient(135deg,#38bdf8,#10b981);color:#04131d;font-weight:700;min-height:34px;padding:5px 16px;border-radius:999px;box-shadow:0 4px 14px rgba(16,185,129,0.28)}.stage .restart,.stage .controls .secondary{min-height:34px;padding:5px 13px;border-radius:999px;background:#162638;color:#e2e8f0;border:1px solid rgba(148,163,184,0.2)}.stage .controls select{min-height:32px;padding:3px 8px}.stage .fallnote{border-radius:2px;min-width:0}.stage{overflow-y:auto}.stage [hidden]{display:none!important}`;
  stageStyle.textContent += `.stage .synth-hud-overlay{position:absolute;top:8px;left:10px;right:10px;z-index:4;display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;pointer-events:none;gap:6px}.stage .hud-glass{background:rgba(10,18,32,0.74);backdrop-filter:blur(8px);border:1px solid rgba(148,163,184,0.18);border-radius:999px;padding:4px 11px;color:#f8fafc;box-shadow:0 4px 16px rgba(0,0,0,0.32);display:inline-flex;flex-wrap:wrap;align-items:center;gap:8px;max-width:100%;font-variant-numeric:tabular-nums}.stage .hud-score{font-size:15px;font-weight:800;color:#38bdf8;letter-spacing:.4px}.stage .hud-combo{font-size:11px;font-weight:700;color:#facc15;background:rgba(250,204,21,0.14);border:1px solid rgba(250,204,21,0.35);border-radius:999px;padding:1px 7px}.stage .hud-grade{font-size:12px;font-weight:800;width:22px;height:22px;border-radius:6px;display:inline-grid;place-items:center;background:linear-gradient(135deg,#34d399,#0ea5e9);color:#04131d}.stage .hud-meta{font-size:11px;color:#cbd5e1}.stage .stage-summary-modal{position:absolute;inset:0;z-index:8;background:rgba(5,10,18,0.76);backdrop-filter:blur(8px);display:grid;place-items:center;padding:16px}.stage .summary-card{background:linear-gradient(180deg,#111f33 0%,#0b1524 100%);border:1px solid rgba(56,189,248,0.35);border-radius:18px;padding:20px 24px;max-width:440px;width:100%;box-shadow:0 20px 50px rgba(0,0,0,0.65);text-align:center;color:#f8fafc}.stage .summary-grade{font-size:42px;font-weight:900;background:linear-gradient(135deg,#fde047,#34d399,#38bdf8);-webkit-background-clip:text;color:transparent;margin:4px 0}.stage .summary-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:14px 0}.stage .summary-stat{background:rgba(15,23,42,0.75);border:1px solid rgba(148,163,184,0.16);border-radius:10px;padding:8px}.stage .summary-stat b{display:block;font-size:16px;color:#38bdf8}.stage .summary-stat small{font-size:11px;color:#94a3b8}`;
  stageStyle.textContent += `.stage .piano-scroll{flex:1;min-height:220px;overflow-x:auto;overflow-y:hidden;-webkit-overflow-scrolling:touch}.stage .piano-roll{height:100%;min-width:760px;width:100%;display:flex;flex-direction:column}.stage .piano-roll .waterfall{min-height:120px}.stage .fallnote{border-bottom:2px solid #163846}.stage .piano-scroll{scrollbar-color:#527889 #142431;scrollbar-width:thin}`;
  stageStyle.textContent += `@media(max-width:640px){.stage .stage-top{min-height:42px;padding:5px 10px}.stage .stage-title h2{font-size:13px;max-width:46vw}.stage .stage-tools{height:auto;top:92px;left:10px;right:10px;width:auto;max-height:calc(100dvh - 104px)}.stage .synthesia-bar{grid-template-columns:1fr}.stage .seg button{font-size:11px;padding:3px 8px;white-space:nowrap}.stage .notation-wrap{height:76px}.stage .hud-glass{padding:3px 8px;gap:6px}.stage .hud-score{font-size:13px}.stage .score-pedal{width:44px!important;padding:3px!important}}`;
  stageStyle.textContent += `@media(orientation:landscape) and (max-height:550px){.stage{overflow:hidden}.stage .stage-top{min-height:36px;padding:2px 10px}.stage .stage-title h2{font-size:13px}.stage .version{display:none}.stage .stage-tools{height:auto;top:42px;max-height:calc(100dvh - 50px)}.stage .notation-wrap{height:64px}.stage .seg button{min-height:24px;padding:2px 8px;font-size:11px;white-space:nowrap}.stage .score-hud{display:none}.stage .synth-hud-overlay{top:5px;left:8px;right:8px}.stage .hud-glass{padding:3px 8px;gap:6px}.stage .hud-score{font-size:13px}.stage .wait-callout{margin:0!important;padding:2px 12px!important;border:0;border-radius:0;min-height:22px}.stage .wait-callout small{display:none}.stage .piano-scroll{min-height:0}.stage .piano-roll .waterfall{min-height:30px}.stage .keyboard{height:58px}.stage .score-pedal{width:50px!important;padding:3px 4px!important}.stage .transport{padding:3px 10px 4px}.stage .timeline-labels{margin:0;font-size:10px}.stage .transport>input{height:12px;margin:0;display:block}.stage .controls{margin:2px 0 0;flex-wrap:nowrap}.stage .controls button,.stage .controls select{min-height:28px;padding:2px 8px;font-size:11px}.stage .controls>div{flex-wrap:nowrap}}`;
  main.append(stageStyle);
  const pianoScroll = document.createElement('div');
  pianoScroll.className = 'piano-scroll';
  pianoScroll.setAttribute('aria-label', '左右滑动查看88键和对应音符');
  const pianoRoll = document.createElement('div');
  pianoRoll.className = 'piano-roll';
  main.insertBefore(pianoScroll, $('.waterfall'));
  pianoRoll.append($('.waterfall'), $('.hitline'), $('.keyboard'));
  pianoScroll.append(pianoRoll);
  const waterfallViewport = document.createElement('div');
  waterfallViewport.className = 'waterfall-viewport';
  waterfallViewport.style.cssText = 'position:relative;flex:1;min-width:0;display:flex;flex-direction:column;overflow:hidden';
  const hudOverlayNode = $('.synth-hud-overlay');
  const countdownNode = $('.hud-countdown');
  const summaryModalNode = $('.stage-summary-modal');
  const performanceArea = document.createElement('div');
  performanceArea.className = 'performance-area';
  main.insertBefore(performanceArea, pianoScroll);
  waterfallViewport.append(pianoScroll);
  if (hudOverlayNode) waterfallViewport.append(hudOverlayNode);
  if (countdownNode) waterfallViewport.append(countdownNode);
  if (summaryModalNode) waterfallViewport.append(summaryModalNode);
  performanceArea.append(waterfallViewport, pedalPanel);
  stageStyle.textContent += `.stage .score-pedal{width:60px}.stage .performance-area{display:flex;flex:1;min-height:220px;overflow:hidden}.stage .performance-area .piano-scroll{min-width:0}.stage .score-pedal[data-state="down"] .pedal-body{fill:#38bdf8;stroke:#38bdf8;transform:translateY(7px) scaleY(.94);transform-origin:center}.stage .score-pedal[data-state="up"] .pedal-arrow{transform:rotate(180deg);transform-origin:83px 49px}.stage .score-pedal[data-state="unknown"] .pedal-arrow,.stage .score-pedal[data-state="mixed"] .pedal-arrow{visibility:hidden}.stage .score-pedal[data-state="down"] .pedal-unknown,.stage .score-pedal[data-state="up"] .pedal-unknown{visibility:hidden}@media(orientation:landscape) and (max-height:550px){.stage .performance-area{min-height:0}.stage .score-pedal{width:48px;padding:3px!important}}@media(min-width:1000px) and (min-height:600px){.stage .score-pedal{width:68px}}.stage .active-toggle{background:rgba(14,165,233,0.28)!important;border-color:#38bdf8!important;color:#e0f2fe!important}.stage .hud-countdown{position:absolute;inset:0;z-index:7;display:grid;place-items:center;pointer-events:none;font-size:64px;font-weight:900;color:#38bdf8;text-shadow:0 8px 30px rgba(14,165,233,0.65);background:rgba(5,10,18,0.35)}.stage .summary-best{margin:4px 0 0;font-size:12px;color:#fcd34d}`;
  stageStyle.textContent += `.stage .secondary,.stage .hw-follow-btn{transition:transform .12s ease}.stage .device-select{background:#0f1c2e;color:#e2e8f0;border:1px solid rgba(56,189,248,0.35)}.stage:not(.light-theme) .secondary:not(.hw-follow-btn):not(.active-toggle){background:#162638!important;color:#e2e8f0!important;border:1px solid rgba(148,163,184,0.28)!important}.stage:not(.light-theme) .hw-follow-btn{background:rgba(16,185,129,0.16);border:1px solid rgba(52,211,153,0.45);color:#a7f3d0}.stage:not(.light-theme) .hw-follow-btn[data-tone="warn"]{background:rgba(245,158,11,0.22)!important;border-color:rgba(251,191,36,0.5)!important;color:#fde68a!important}.stage:not(.light-theme) .hw-follow-btn[data-tone="active"]{background:rgba(16,185,129,0.3)!important;border-color:rgba(52,211,153,0.6)!important;color:#ecfdf5!important}.stage:not(.light-theme) .pedal-next{fill:#ffffff}.stage .summary-kicker{font-size:12px;color:#38bdf8;font-weight:700;letter-spacing:1.5px}.stage .summary-winner{font-size:13px;color:#cbd5e1;margin-bottom:10px}.stage .range-controls{background:#111f33;border:1px solid rgba(56,189,248,0.25)}.stage .hud-p1-grade{background:linear-gradient(135deg,#fbbf24,#38bdf8)}.stage .hud-p1-score{color:#fbbf24}.stage .hud-sync-combo{color:#38bdf8;border-color:rgba(56,189,248,0.4)}.stage .hud-p2-combo{color:#c084fc;border-color:rgba(192,132,252,0.4)}.stage .hud-p2-score{color:#c084fc}.stage .hud-p2-grade{background:linear-gradient(135deg,#c084fc,#fb923c)}.stage.light-theme{background:#f4f3ee;color:#192b37}.stage.light-theme .stage-top{background:rgba(255,254,251,0.96);border-bottom:1px solid #dde2db}.stage.light-theme .stage-title h2{color:#192b37}.stage.light-theme .version{color:#64748b}.stage.light-theme .back{color:#192b37}.stage.light-theme .badge{background:#eef8f8;border-color:#b7d9dc;color:#0e7490}.stage.light-theme .device-select{background:#ffffff;color:#192b37;border:1px solid #cbd5cf}.stage.light-theme .seg{background:#eceee8;border-color:#d5dbd4}.stage.light-theme .seg button{color:#475569}.stage.light-theme .seg .selected{background:linear-gradient(135deg,#0e7490,#059669);color:#ffffff}.stage.light-theme .secondary:not(.hw-follow-btn):not(.active-toggle){background:#f8f7f2!important;color:#192b37!important;border:1px solid #d5dbd4!important}.stage.light-theme .hw-follow-btn{background:rgba(16,185,129,0.14);border:1px solid rgba(5,150,105,0.42);color:#047857}.stage.light-theme .hw-follow-btn[data-tone="warn"]{background:#fef3c7!important;border-color:#f59e0b!important;color:#92400e!important}.stage.light-theme .hw-follow-btn[data-tone="active"]{background:rgba(16,185,129,0.22)!important;border-color:#059669!important;color:#065f46!important}.stage.light-theme .active-toggle{background:#e0f2fe!important;border-color:#0e7490!important;color:#0369a1!important}.stage.light-theme .notation-wrap{background:#fffefb;border-bottom:1px solid #dde2db}.stage.light-theme .waterfall{background:#f6f4ed}.stage.light-theme .hitline{background:linear-gradient(90deg,#0284c7,#059669,#0e7490);box-shadow:0 -2px 10px rgba(14,116,144,0.22)}.stage.light-theme .keyboard{background:#e5e8e1;box-shadow:inset 0 2px 6px rgba(25,43,55,0.08)}.stage.light-theme .transport{background:#fffefb;border-top:1px solid #dde2db}.stage.light-theme .timeline-labels,.stage.light-theme .warning{color:#526571!important}.stage.light-theme .restart,.stage.light-theme .controls .secondary{background:#f8f7f2!important;color:#192b37!important;border-color:#d5dbd4!important}.stage.light-theme .score-pedal{background:#f8f7f2!important;border-left:1px solid #dde2db!important}.stage.light-theme .pedal-next{fill:#0e7490!important}.stage.light-theme .score-pedal[data-state="down"] .pedal-body{fill:#0e7490;stroke:#0e7490}.stage.light-theme .score-pedal[data-state="down"] .pedal-arrow{stroke:#0e7490}.stage.light-theme .stage-tools{background:rgba(255,254,251,0.98);border-color:#cbd5cf;color:#192b37;box-shadow:0 18px 44px rgba(25,43,55,0.16)}.stage.light-theme .settings-head{color:#192b37}.stage.light-theme .synthesia-bar label{color:#526571}.stage.light-theme .synthesia-bar select,.stage.light-theme .controls select,.stage.light-theme .range-controls input{background:#ffffff;color:#192b37;border-color:#cbd5cf}.stage.light-theme .range-controls{background:#fffefb;border-color:#cbd5cf;color:#192b37}.stage.light-theme .hud-glass{background:rgba(255,254,251,0.92);border-color:#d5dbd4;color:#192b37;box-shadow:0 4px 14px rgba(25,43,55,0.08)}.stage.light-theme .hud-score{color:#0e7490}.stage.light-theme .hud-meta{color:#475569}.stage.light-theme .hud-combo{color:#b45309;background:#fef3c7;border-color:#fde68a}.stage.light-theme .hud-p1-score{color:#b45309}.stage.light-theme .hud-sync-combo{color:#0e7490;background:#e0f2fe;border-color:#bae6fd}.stage.light-theme .hud-p2-score{color:#7e22ce}.stage.light-theme .hud-p2-combo{color:#7e22ce;background:#f3e8ff;border-color:#e9d5ff}.stage.light-theme .stage-summary-modal{background:rgba(244,243,238,0.82)}.stage.light-theme .summary-card{background:#fffefb;border-color:#cbd5cf;color:#192b37;box-shadow:0 18px 44px rgba(25,43,55,0.14)}.stage.light-theme .summary-kicker{color:#0e7490}.stage.light-theme .summary-winner{color:#475569}.stage.light-theme .summary-stat{background:#f8f7f2;border-color:#dde2db}.stage.light-theme .summary-stat b{color:#0e7490}.stage.light-theme .summary-stat small{color:#64748b}.stage.light-theme .summary-best{color:#b45309}.stage.light-theme .piano-scroll{scrollbar-color:#94a3b8 #e5e8e1}.stage.light-theme .wait-callout{background:#fffbeb;border:1px solid #fde68a;color:#92400e}`;

  let disposed = false, checking = false;
  let liveDevice = null, liveRequestedAt = 0, selectedDeviceId = null;
  let lastDeviceListAt = 0, stageDeviceIdsKey = '';
  let stageEventSource = null, stageEventDeviceId = '', stageSseOpen = false;
  const localHeld = new Set();
  const keyboardHeldPitches = new Map();
  const remoteHeld = new Set();
  const newlyPressed = [];
  let lastLiveIdentity = '';
  let lastLiveEventSeq = 0;
  let lastSnapIdentity = '';
  let lastKeyPresses = null;
  let playMode = PLAY_MODES.SINGLE;
  let handFilter = HAND_FILTERS.BOTH;
  let splitNote = DEFAULT_SPLIT_NOTE;
  let labelMode = 'pitch';
  let zoom = 1;
  let keyViewMode = 'auto';
  let showNotation = true;
  let stageTheme = 'light';
  let octaveShift = 0;
  let metronomeEnabled = false;
  let countInEnabled = false;
  let countInRemaining = 0;
  let countInNextTickMs = 0;
  const beatGrid = buildBeatGrid(revision?.preview?.timeline, score.duration);
  const measureSpans = buildMeasureSpans(beatGrid, score.duration);
  const initialBpm = estimateInitialBpm(revision?.preview?.timeline);
  const notationWrap = $('.notation-wrap');
  const notationCanvas = $('.notation-canvas');
  const notationCtx = notationCanvas?.getContext ? notationCanvas.getContext('2d') : null;
  let lastBeatIdx = -1;
  let runRecordedForPass = false;
  const scoreBestKey = revision.revision_id || revision.draft_id || revision.title || '';
  const canvas = $('.synthesia-canvas');
  const ctx = canvas?.getContext ? canvas.getContext('2d') : null;
  const synthLayout = buildKeyboardLayout(1040);
  let cachedCssW = 1040, cachedLayout = synthLayout;
  let cachedRangeNotes = null, cachedRangeKey = '';
  let lastTimeText = '', lastSliderStr = '';
  const renderedHeldKeys = new Set();
  const renderedTargetKeys = new Set();
  let hudRenderedMode = null, hudNodes = null, lastHudLine = '';
  const synthAudio = createPianoSynthesizer({initialMode: AUDIO_MODES.REAL_PIANO_MUTE});
  const triggeredPreviewNoteIds = new Set();
  let projectedNotes = projectNotesForPlayMode(score.notes, {playMode, splitNote});
  let scorer = createPracticeScorer(projectedNotes, {playMode, splitNote, handFilter});
  let waitPaused = false;
  let currentTargets = [];
  let hwFollowRestartPending = false;
  let hwFollowDetached = false;
  let hwFollowExpectedAckId = 0;
  let hwPendingSeekStartUs = null;
  let hwSentSeekStartUs = null;
  let hwPendingForcePush = false;

  function setFollowBtnState(text, tone = '') {
    if (!hwFollowBtn) return;
    hwFollowBtn.textContent = text;
    if (hwFollowBtn.style) hwFollowBtn.style.background = '';
    if (hwFollowBtn.dataset) hwFollowBtn.dataset.tone = tone;
    if (typeof hwFollowBtn.setAttribute === 'function') {
      hwFollowBtn.setAttribute('data-tone', tone);
    }
  }

  function clearFollowRestartTracking() {
    hwFollowRestartPending = false;
    hwFollowExpectedAckId = 0;
    hwPendingSeekStartUs = null;
    hwSentSeekStartUs = null;
  }

  function isHardwareFollowCompatible() {
    return Boolean(
      mode === 'practice_wait' &&
      playMode === PLAY_MODES.SINGLE &&
      handFilter === HAND_FILTERS.BOTH &&
      localHeld.size === 0
    );
  }

  function firstRangeStepIndex() {
    const idx = scorer.steps.findIndex(s => s.time >= rangeA - 1e-6 && s.time < rangeB + 1e-6);
    return idx >= 0 ? idx : 0;
  }

  function currentSeekFollowStartUs() {
    const idx = scorer.summary().stepIndex;
    if (idx <= firstRangeStepIndex()) return 0;
    const step = scorer.steps[idx];
    if (!step || step.time < rangeA - 1e-6 || step.time >= rangeB + 1e-6) return 0;
    return Math.max(0, Math.round(step.time * 1000000));
  }

  function isFollowRestartSettled() {
    if (hwPendingSeekStartUs !== null && hwSentSeekStartUs !== hwPendingSeekStartUs) {
      return false;
    }
    return Boolean(
      liveDevice?.snapshot?.mode === 'follow' &&
      liveDevice?.command?.status !== 'queued' &&
      (hwFollowExpectedAckId > 0
        ? (liveDevice?.snapshot?.ack_id || 0) >= hwFollowExpectedAckId
        : liveDevice?.snapshot?.follow?.index === 0)
    );
  }

  function shouldUseHardwareFollow() {
    const supportsSeek = liveDevice?.snapshot?.supports_follow_seek === true;
    const step = scorer.steps[scorer.summary().stepIndex];
    const hasStep = Boolean(step && step.time < rangeB + 1e-6);
    return Boolean(
      hwFollowActive &&
      isHardwareFollowCompatible() &&
      !hwFollowDetached &&
      liveDevice?.online &&
      liveDevice?.device_confirmed &&
      liveDevice?.snapshot?.input_connected !== false &&
      liveDevice?.snapshot?.supports_follow === true &&
      revision?.revision_id &&
      (isHardwareFollowDriving() ||
        (hasStep && (supportsSeek || scorer.summary().stepIndex <= firstRangeStepIndex()) && hwFollowAttempts < 8))
    );
  }

  function isHardwareFollowDriving() {
    if (hwFollowDetached) return false;
    if (hwFollowRestartPending) {
      if (isFollowRestartSettled()) {
        clearFollowRestartTracking();
      } else {
        return false;
      }
    }
    return Boolean(
      isHardwareFollowCompatible() &&
      liveDevice?.online &&
      liveDevice?.snapshot?.active &&
      liveDevice?.snapshot?.mode === 'follow' &&
      liveDevice?.snapshot?.follow?.total > 0
    );
  }

  function refreshWaitTargets() {
    if (mode === 'practice_wait') {
      if (isHardwareFollowDriving()) {
        const hw = scorer.syncHardwareFollow(liveDevice.snapshot.follow, time, {rangeA, rangeB});
        if (hw) {
          currentTargets = hw.targetNotes || [];
          return;
        }
      }
      if (shouldUseHardwareFollow()) {
        const step = scorer.steps[scorer.summary().stepIndex];
        currentTargets = step ? step.pitches : [];
        return;
      }
      const check = scorer.checkWaitStep(time, combinedHeldNotes());
      currentTargets = check.targetNotes || [];
    } else {
      currentTargets = [];
    }
  }

  function rebuildProjection() {
    projectedNotes = projectNotesForPlayMode(score.notes, {playMode, splitNote});
    scorer = createPracticeScorer(projectedNotes, {playMode, splitNote, handFilter});
    scorer.seekTo(time);
    triggeredPreviewNoteIds.clear();
    refreshWaitTargets();
    pushStageTargetsToHardware();
  }

  function ingestLiveDeviceEvents(device) {
    remoteHeld.clear();
    if (!device?.online || !device?.snapshot) return;
    const snap = device.snapshot;
    const seenLiveNotes = new Set();
    const live = snap.live_events;
    if (live && Array.isArray(live.events)) {
      const id = `${device.boot_id || ''}/${device.session_id || ''}/${live.epoch ?? 0}`;
      if (id !== lastLiveIdentity) {
        lastLiveIdentity = id;
        lastLiveEventSeq = (live.sequence || 0) <= 16 ? 0 : (live.sequence || 0);
      }
      for (const ev of live.events) {
        if (ev && Number.isInteger(ev.sequence) && ev.sequence > lastLiveEventSeq) {
          lastLiveEventSeq = ev.sequence;
          if (ev.velocity > 0 && ev.note >= 21 && ev.note <= 108) {
            seenLiveNotes.add(ev.note);
            newlyPressed.push(ev.note);
            synthAudio.playNote(ev.note, 0.35, {source: 'key', velocity: ev.velocity / 127});
          }
        }
      }
    }
    if (Array.isArray(live?.held)) {
      for (const pitch of live.held) {
        if (Number.isInteger(pitch) && pitch >= 21 && pitch <= 108) {
          remoteHeld.add(pitch);
        }
      }
    }
    if (Array.isArray(snap.keys) && snap.keys.length === 88) {
      for (let idx = 0; idx < 88; idx++) {
        if (snap.keys[idx]?.held) remoteHeld.add(idx + 21);
      }
      const snapId = `${device.boot_id || ''}/${device.session_id || ''}/${snap.input_epoch ?? 0}`;
      if (snapId !== lastSnapIdentity || !Array.isArray(lastKeyPresses)) {
        lastSnapIdentity = snapId;
        lastKeyPresses = snap.keys.map(k => k?.presses || 0);
      } else {
        for (let idx = 0; idx < 88; idx++) {
          const cur = snap.keys[idx]?.presses || 0;
          if (cur > lastKeyPresses[idx]) {
            const pitch = idx + 21;
            if (!seenLiveNotes.has(pitch)) {
              newlyPressed.push(pitch);
              synthAudio.playNote(pitch, 0.35, {source: 'key'});
            }
          }
          lastKeyPresses[idx] = cur;
        }
      }
    }
  }

  function combinedHeldNotes() {
    const merged = new Set(localHeld);
    if (!liveDevice?.online) return merged;
    for (const pitch of remoteHeld) merged.add(pitch);
    const snapKeys = liveDevice?.snapshot?.keys;
    if (Array.isArray(snapKeys)) {
      snapKeys.forEach((k, idx) => {
        if (k?.held) merged.add(idx + 21);
      });
    }
    const liveHeld = liveDevice?.snapshot?.live_events?.held;
    if (Array.isArray(liveHeld)) {
      for (const pitch of liveHeld) merged.add(pitch);
    }
    return merged;
  }

  function makeHudEl(tag, className, style = '') {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (style && el.style) el.style.cssText = style;
    return el;
  }

  function ensureHudNodes(overlay, nextMode) {
    if (hudNodes && hudRenderedMode === nextMode) return hudNodes;
    hudRenderedMode = nextMode;
    if (nextMode === PLAY_MODES.SINGLE) {
      const leftBox = makeHudEl('div', 'hud-glass');
      const leftMeta = makeHudEl('span', 'hud-meta');
      leftBox.append(leftMeta);

      const rightBox = makeHudEl('div', 'hud-glass');
      const grade = makeHudEl('span', 'hud-grade');
      const scoreEl = makeHudEl('span', 'hud-score');
      const combo = makeHudEl('span', 'hud-combo');
      const rightMeta = makeHudEl('span', 'hud-meta');
      rightBox.append(grade, scoreEl, combo, rightMeta);
      overlay.replaceChildren(leftBox, rightBox);
      hudNodes = {leftMeta, grade, scoreEl, combo, rightMeta};
    } else {
      const p1Box = makeHudEl('div', 'hud-glass');
      const p1Grade = makeHudEl('span', 'hud-grade hud-p1-grade');
      const p1Wrap = makeHudEl('div');
      const p1Score = makeHudEl('div', 'hud-score hud-p1-score');
      const p1Meta = makeHudEl('div', 'hud-meta');
      p1Wrap.append(p1Score, p1Meta);
      const syncCombo = makeHudEl('span', 'hud-combo hud-sync-combo');
      p1Box.append(p1Grade, p1Wrap, syncCombo);

      const p2Box = makeHudEl('div', 'hud-glass');
      const audioCombo = makeHudEl('span', 'hud-combo hud-p2-combo');
      const p2Wrap = makeHudEl('div');
      const p2Score = makeHudEl('div', 'hud-score hud-p2-score');
      const p2Meta = makeHudEl('div', 'hud-meta');
      p2Wrap.append(p2Score, p2Meta);
      const p2Grade = makeHudEl('span', 'hud-grade hud-p2-grade');
      p2Box.append(audioCombo, p2Wrap, p2Grade);
      overlay.replaceChildren(p1Box, p2Box);
      hudNodes = {p1Grade, p1Score, p1Meta, syncCombo, audioCombo, p2Score, p2Meta, p2Grade};
    }
    return hudNodes;
  }

  function updateScoreHud() {
    const hud = $('.score-hud');
    const overlay = $('.synth-hud-overlay');
    const s = scorer.summary();
    if (hud) {
      const nextHudLine = playMode === PLAY_MODES.SINGLE
        ? (mode === 'preview'
          ? `单人模式（左手蓝 / 右手绿）· 共 ${s.totalSteps} 组和弦 · 切换“互动跟弹”或“节奏挑战”可实时评分`
          : `单人得分 ${s.total.score} · 连击 ${s.total.combo} (最高 ${s.total.maxCombo}) · 准确率 ${s.total.accuracy}% [${s.total.grade}] · Perfect ${s.total.perfect} / Good ${s.total.good} / Miss ${s.total.miss}`)
        : `${playMode === PLAY_MODES.DUET_PK ? '双人同曲PK' : '双人四手联弹'}（分界键 MIDI ${splitNote}）｜ 1P左区：${s.p1.score}分 · 连击${s.p1.combo} · ${s.p1.accuracy}% [${s.p1.grade}] ｜ 2P右区：${s.p2.score}分 · 连击${s.p2.combo} · ${s.p2.accuracy}% [${s.p2.grade}] ｜ 双人同步率 ${s.duetSyncRate}%`;
      if (lastHudLine !== nextHudLine) {
        lastHudLine = nextHudLine;
        hud.textContent = nextHudLine;
      }
    }
    if (!overlay) return;
    const audioTag = synthAudio.getMode() === AUDIO_MODES.REAL_PIANO_MUTE
      ? '🔇 真琴发声'
      : synthAudio.getMode() === AUDIO_MODES.PREVIEW_ONLY
        ? '🔊 试听/伴奏音源'
        : '🎹 网页琴声';
    const nodes = ensureHudNodes(overlay, playMode);
    if (playMode === PLAY_MODES.SINGLE) {
      const handTag = handFilter === HAND_FILTERS.RIGHT
        ? '🤚 仅练右手（左手自动伴奏）'
        : handFilter === HAND_FILTERS.LEFT
          ? '✋ 仅练左手（右手自动伴奏）'
          : '💙 左手伴奏 · 💚 右手主旋律';
      const leftText = `${handTag} · ${audioTag}`;
      const scoreText = String(s.total.score).padStart(5, '0');
      const comboText = `COMBO ×${s.total.combo}`;
      const rightText = `准确率 ${s.total.accuracy}% · 进度 ${s.stepIndex}/${s.totalSteps}`;
      if (nodes.leftMeta.textContent !== leftText) nodes.leftMeta.textContent = leftText;
      if (nodes.grade.textContent !== s.total.grade) nodes.grade.textContent = s.total.grade;
      if (nodes.scoreEl.textContent !== scoreText) nodes.scoreEl.textContent = scoreText;
      if (nodes.combo.textContent !== comboText) nodes.combo.textContent = comboText;
      if (nodes.rightMeta.textContent !== rightText) nodes.rightMeta.textContent = rightText;
    } else {
      const modeBadge = playMode === PLAY_MODES.DUET_PK ? '⚔️ 双人同曲PK' : '🤝 四手联弹';
      const p1ScoreText = `1P ${String(s.p1.score).padStart(4, '0')}`;
      const p1MetaText = `连击 ×${s.p1.combo} · 准确率 ${s.p1.accuracy}%`;
      const syncText = `${modeBadge} · 同步率 ${s.duetSyncRate}%`;
      const p2ScoreText = `2P ${String(s.p2.score).padStart(4, '0')}`;
      const p2MetaText = `连击 ×${s.p2.combo} · 准确率 ${s.p2.accuracy}%`;
      if (nodes.p1Grade.textContent !== s.p1.grade) nodes.p1Grade.textContent = s.p1.grade;
      if (nodes.p1Score.textContent !== p1ScoreText) nodes.p1Score.textContent = p1ScoreText;
      if (nodes.p1Meta.textContent !== p1MetaText) nodes.p1Meta.textContent = p1MetaText;
      if (nodes.syncCombo.textContent !== syncText) nodes.syncCombo.textContent = syncText;
      if (nodes.audioCombo.textContent !== audioTag) nodes.audioCombo.textContent = audioTag;
      if (nodes.p2Score.textContent !== p2ScoreText) nodes.p2Score.textContent = p2ScoreText;
      if (nodes.p2Meta.textContent !== p2MetaText) nodes.p2Meta.textContent = p2MetaText;
      if (nodes.p2Grade.textContent !== s.p2.grade) nodes.p2Grade.textContent = s.p2.grade;
    }
  }

  function showSummaryModal() {
    const modal = $('.stage-summary-modal');
    if (!modal) return;
    const s = scorer.summary();
    let best = readPracticeBest(scoreBestKey);
    if ((mode === 'practice_wait' || mode === 'rhythm') && s.total.judged > 0 && !runRecordedForPass) {
      runRecordedForPass = true;
      best = savePracticeBest(scoreBestKey, s);
    }
    const isDuet = playMode !== PLAY_MODES.SINGLE;
    const winnerText = !isDuet
      ? `单人总评 · 准确率 ${s.total.accuracy}%`
      : s.p1.score > s.p2.score
        ? `👑 1P 左半区获胜（${s.p1.score} vs ${s.p2.score}）· 双人同步率 ${s.duetSyncRate}%`
        : s.p2.score > s.p1.score
          ? `👑 2P 右半区获胜（${s.p2.score} vs ${s.p1.score}）· 双人同步率 ${s.duetSyncRate}%`
          : `🤝 双方平局（${s.p1.score} : ${s.p2.score}）· 双人同步率 ${s.duetSyncRate}%`;
    const displayGrade = s.total.grade === '—' ? 'READY' : s.total.grade;
    modal.innerHTML = `<div class="summary-card"><div class="summary-kicker">PERFORMANCE SUMMARY</div><h3 class="summary-title" style="margin:6px 0 2px;font-size:18px"></h3><div class="summary-grade">${displayGrade}</div><div class="summary-winner">${winnerText}</div><p class="summary-best" hidden></p><div class="summary-grid"><div class="summary-stat"><b>${s.total.score}</b><small>总得分</small></div><div class="summary-stat"><b>×${s.total.maxCombo}</b><small>最高连击</small></div><div class="summary-stat"><b>${s.total.perfect}/${s.total.good}/${s.total.miss}</b><small>Perfect/Good/Miss</small></div></div><div style="display:flex;gap:10px;justify-content:center;margin-top:14px"><button type="button" class="play modal-replay" style="min-height:36px;padding:6px 18px">↺ 再练一次</button><button type="button" class="secondary modal-close" style="min-height:36px;padding:6px 18px;border-radius:999px">继续看谱</button></div></div>`;
    const summaryTitle = modal.querySelector('.summary-title');
    if (summaryTitle) summaryTitle.textContent = revision.title || '未命名曲谱';
    const summaryBest = modal.querySelector('.summary-best');
    if (summaryBest && best && best.bestScore > 0) {
      summaryBest.hidden = false;
      summaryBest.textContent = `🏆 本曲最佳：${best.bestGrade} · ${best.bestScore} 分 (${best.bestAccuracy}%) · 最高连击 ×${best.maxCombo} · 已练 ${best.playCount} 次`;
    }
    modal.hidden = false;
    const replayBtn = modal.querySelector('.modal-replay');
    const closeBtn = modal.querySelector('.modal-close');
    if (replayBtn) {
      replayBtn.onclick = () => {
        modal.hidden = true;
        pause();
        time = rangeA;
        loops = 0;
        runRecordedForPass = false;
        syncBeatCursor(rangeA);
        scorer.seekTo(rangeA);
        triggeredPreviewNoteIds.clear();
        newlyPressed.length = 0;
        hwFollowRestartPending = Boolean(liveDevice?.snapshot?.mode === 'follow' && (liveDevice?.snapshot?.follow?.index || 0) > 0);
        hwPendingSeekStartUs = hwFollowRestartPending ? 0 : null;
        hwSentSeekStartUs = null;
        hwFollowExpectedAckId = 0;
        hwFollowDetached = false;
        hwFollowAttempts = 0;
        lastFollowAttemptAt = 0;
        lastSentTargetsKey = '';
        refreshWaitTargets();
        syncStageHardware();
        draw();
      };
    }
    if (closeBtn) {
      closeBtn.onclick = () => {
        modal.hidden = true;
      };
    }
  }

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
    const isLight = stageTheme !== 'dark';
    states.forEach((state, index) => {
      const node = liveIndicators[index];
      node.setAttribute('fill', state === 'down' ? (isLight ? '#0e7490' : '#ffffff') : (isLight ? '#e2e8f0' : '#142431'));
      node.setAttribute('stroke', state === 'unknown' ? (isLight ? '#94a3b8' : '#78929f') : (isLight ? '#0e7490' : '#ffffff'));
      node.setAttribute('stroke-dasharray', state === 'unknown' ? '2 3' : 'none');
      node.setAttribute('cy', state === 'down' ? '200' : '193');
    });
    const labels = {down: '踩下', up: '松开', unknown: '未知'};
    pedalPanel.querySelector('svg').setAttribute('aria-label',
      `${pedalStateAt(score, time).label}；实际延音${labels[states[0]]}，保持音${labels[states[1]]}，柔音${labels[states[2]]}`);
  }
  let liveDeviceEpoch = 0;
  let lastLocalSessionSetAt = -Infinity;
  function applyLocalSessionState(sessionId = null) {
    liveDeviceEpoch++;
    if (sessionId) lastLocalSessionSetAt = performance.now();
    if (liveDevice) {
      liveDevice = {
        ...liveDevice,
        session_id: sessionId,
        controls_this_session: Boolean(sessionId),
        device_confirmed: false,
      };
    }
  }
  const deviceSelect = $('.device-select');

  function syncDeviceSelector(devices = []) {
    if (!deviceSelect) return;
    const idsKey = devices.map(item => `${item.device_id}:${item.online ? 1 : 0}`).join('|');
    if (idsKey !== stageDeviceIdsKey) {
      stageDeviceIdsKey = idsKey;
      const options = devices.map(item => {
        const opt = document.createElement('option');
        opt.value = item.device_id;
        opt.textContent = item.online ? `🎹 ${item.device_id}` : `⚪ ${item.device_id} (离线)`;
        return opt;
      });
      deviceSelect.replaceChildren(...options);
    }
    deviceSelect.hidden = devices.length <= 1;
    if (selectedDeviceId && deviceSelect.value !== selectedDeviceId) {
      deviceSelect.value = selectedDeviceId;
    }
  }

  function updateLiveDeviceState(device, requestedAt = performance.now()) {
    liveDevice = device;
    liveRequestedAt = requestedAt;
    ingestLiveDeviceEvents(device);
    $('.badge').textContent = !device ? '尚未绑定设备' : !device.online ? '设备离线 · 钢琴状态未知'
      : device.snapshot?.input_connected === true ? '钢琴 USB 已连接'
        : device.snapshot?.input_connected === false ? '钢琴 USB 未连接' : '钢琴连接状态未上报';
    notice.querySelector('small').textContent = '连接状态来自真实设备。这一页默认做谱面预览；跟弹在曲库页，这一首上点“用真琴开始跟弹”。';
    if (hwFollowActive) {
      syncStageHardware();
    }
  }

  function closeStageStream() {
    if (stageEventSource) {
      try { stageEventSource.close(); } catch {}
      stageEventSource = null;
    }
    stageEventDeviceId = '';
    stageSseOpen = false;
  }

  function connectStageStream(devId) {
    if (disposed || !client || !devId || typeof globalThis.EventSource !== 'function') {
      closeStageStream();
      return;
    }
    if (stageEventSource && stageEventDeviceId === devId) return;
    closeStageStream();
    try {
      const es = new globalThis.EventSource(`/music/v1/quality/${encodeURIComponent(devId)}/events`);
      stageEventSource = es;
      stageEventDeviceId = devId;
      es.onopen = () => {
        if (!disposed && stageEventSource === es) stageSseOpen = true;
      };
      es.onmessage = event => {
        if (disposed || stageEventSource !== es) return;
        stageSseOpen = true;
        try {
          const payload = JSON.parse(event.data);
          if (!payload.session_id && liveDevice?.controls_this_session &&
              (performance.now() - lastLocalSessionSetAt) < 250) {
            return;
          }
          updateLiveDeviceState({...payload, device_id: payload.device_id || devId}, performance.now());
          if (!playing) draw();
        } catch {}
      };
      es.onerror = () => {
        if (stageEventSource === es) stageSseOpen = false;
      };
      if (typeof es.addEventListener === 'function') {
        es.addEventListener('signed_out', () => {
          if (stageEventSource === es) closeStageStream();
        });
      }
    } catch {
      closeStageStream();
    }
  }

  if (deviceSelect) {
    deviceSelect.onchange = () => {
      if (!deviceSelect.value || deviceSelect.value === selectedDeviceId) return;
      selectedDeviceId = deviceSelect.value;
      lastSentTargetsKey = '';
      hwAssignmentSentFor = '';
      hwFollowRestartPending = false;
      hwFollowAttempts = 0;
      closeStageStream();
      connectionStatus();
    };
  }

  async function connectionStatus() {
    if (!client || disposed || checking) return;
    checking = true;
    lastDeviceListAt = performance.now();
    const reqEpoch = liveDeviceEpoch;
    const requestedAt = performance.now();
    try {
      const result = await client.request('/quality/devices');
      if (disposed || reqEpoch !== liveDeviceEpoch) return;
      const devices = result.items || [];
      let device = selectedDeviceId ? devices.find(item => item.device_id === selectedDeviceId) : null;
      if (!device) {
        device = devices.find(item => item.online && item.snapshot?.input_connected === true) || devices[0];
        if (device) selectedDeviceId = device.device_id;
      }
      syncDeviceSelector(devices);
      updateLiveDeviceState(device, requestedAt);
      if (selectedDeviceId) connectStageStream(selectedDeviceId);
    } catch {
      liveDevice = null;
      stageSseOpen = false;
      if (!disposed) $('.badge').textContent = '状态获取失败 · 钢琴连接未知';
    } finally { checking = false; }
  }
  const connectionTimer = setInterval(() => {
    if (!stageSseOpen || (performance.now() - lastDeviceListAt >= 8000)) {
      connectionStatus();
    }
  }, 500);
  connectionStatus();
  const positions = new Map();
  const keyNodes = new Map();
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
    node.onpointerdown = () => {
      localHeld.add(key.pitch);
      newlyPressed.push(key.pitch);
      synthAudio.playNote(key.pitch, 0.4, {source: 'key'});
      draw();
    };
    node.onpointerup = () => {
      localHeld.delete(key.pitch);
      draw();
    };
    node.onpointerleave = () => {
      if (localHeld.has(key.pitch)) {
        localHeld.delete(key.pitch);
        draw();
      }
    };
    keyNodes.set(key.pitch, node);
    $('.keyboard').append(node);
  }
  const rangeControls = document.createElement('form');
  rangeControls.className = 'range-controls';
  rangeControls.style.cssText = 'display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px';
  rangeControls.noValidate = true;
  rangeControls.innerHTML = `<label>A <input aria-label="A点原谱秒数" type="number" min="0" step="any" value="0" style="width:86px;min-height:44px"></label><label>B <input aria-label="B点原谱秒数" type="number" min="0" step="any" style="width:86px;min-height:44px"></label><button class="secondary" type="submit">应用A–B</button><label><input type="checkbox" aria-label="循环谱面预览">循环预览</label><span role="status" class="range-status"></span>`;
  rangeControls.hidden = true;
  rangeControls.style.cssText += ';flex-shrink:0;padding:10px 14px;border-radius:12px;margin:6px 14px';
  main.insertBefore(rangeControls, $('.transport'));
  const rangeButton = document.createElement('button');
  rangeButton.type = 'button';
  rangeButton.className = 'secondary';
  rangeButton.textContent = 'A–B选段';
  rangeButton.onclick = () => { pause(); rangeControls.hidden = !rangeControls.hidden; };
  $('.controls').append(rangeButton);
  const aInput = rangeControls.querySelector('[aria-label="A点原谱秒数"]');
  const bInput = rangeControls.querySelector('[aria-label="B点原谱秒数"]');
  const loopInput = rangeControls.querySelector('[type="checkbox"]');
  bInput.value = score.duration;
  const measureRow = document.createElement('span');
  measureRow.style.cssText = 'display:inline-flex;align-items:center;gap:6px;flex-wrap:wrap';
  const measureASel = document.createElement('select');
  measureASel.className = 'measure-a-select';
  measureASel.setAttribute('aria-label', '起始小节');
  const measureBSel = document.createElement('select');
  measureBSel.className = 'measure-b-select';
  measureBSel.setAttribute('aria-label', '结束小节');
  const setABtn = document.createElement('button');
  setABtn.type = 'button';
  setABtn.className = 'secondary set-a-btn';
  setABtn.style.cssText = 'min-height:32px;padding:4px 10px';
  setABtn.textContent = '📍此刻为A';
  const setBBtn = document.createElement('button');
  setBBtn.type = 'button';
  setBBtn.className = 'secondary set-b-btn';
  setBBtn.style.cssText = 'min-height:32px;padding:4px 10px';
  setBBtn.textContent = '📍此刻为B';
  measureRow.append(measureASel, measureBSel, setABtn, setBBtn);
  rangeControls.insertBefore(measureRow, rangeControls.firstChild || null);
  if (measureSpans.length > 0) {
    const mOptsA = measureSpans.map(m => {
      const opt = document.createElement('option');
      opt.value = String(m.start);
      opt.textContent = `第 ${m.measure} 小节`;
      return opt;
    });
    const mOptsB = measureSpans.map(m => {
      const opt = document.createElement('option');
      opt.value = String(m.end);
      opt.textContent = `至第 ${m.measure} 小节末`;
      return opt;
    });
    measureASel.replaceChildren(...mOptsA);
    measureBSel.replaceChildren(...mOptsB);
    measureASel.value = String(measureSpans[0].start);
    measureBSel.value = String(measureSpans[measureSpans.length - 1].end);
    const syncMeasuresToInputs = () => {
      aInput.value = String(Number(measureASel.value));
      bInput.value = String(Number(measureBSel.value));
      rangeControls.onsubmit?.({preventDefault() {}});
    };
    measureASel.onchange = syncMeasuresToInputs;
    measureBSel.onchange = syncMeasuresToInputs;
  } else {
    measureRow.hidden = true;
  }
  setABtn.onclick = () => {
    aInput.value = time.toFixed(2);
    rangeControls.onsubmit?.({preventDefault() {}});
  };
  setBBtn.onclick = () => {
    bInput.value = Math.max(Number(aInput.value) + 0.1, time).toFixed(2);
    rangeControls.onsubmit?.({preventDefault() {}});
  };
  let rangeA = 0, rangeB = score.duration, loops = 0;
  let time = 0, playing = false, mode = 'preview', previous = null, frame;
  const slider = $('[aria-label="原谱进度"]');
  slider.max = score.duration;
  function syncBeatCursor(timeSec) {
    let idx = -1;
    for (let i = 0; i < beatGrid.length; i++) {
      if (beatGrid[i].time <= timeSec + 0.002) idx = i;
      else break;
    }
    lastBeatIdx = idx;
  }

  function triggerMetronomeBeats(nextSec) {
    if (!metronomeEnabled || !playing || waitPaused || countInRemaining > 0) return;
    while (lastBeatIdx + 1 < beatGrid.length && beatGrid[lastBeatIdx + 1].time <= nextSec + 0.002) {
      lastBeatIdx++;
      const beat = beatGrid[lastBeatIdx];
      if (beat.time >= rangeA - 0.002 && beat.time < rangeB + 0.002) {
        synthAudio.playTick(beat.accent);
      }
    }
  }

  function triggerScoreAudio(fromSec, toSec, {accompanimentOnly = false} = {}) {
    const source = accompanimentOnly ? 'accompaniment' : 'preview';
    if (!synthAudio.shouldPlay(source)) return;
    if (accompanimentOnly && handFilter === HAND_FILTERS.BOTH) return;
    const minSec = Math.min(fromSec, toSec) - 0.002;
    const maxSec = Math.max(fromSec, toSec);
    for (const note of projectedNotes) {
      if (note.start > maxSec) break;
      if (note.start < minSec || triggeredPreviewNoteIds.has(note.id)) continue;
      if (accompanimentOnly && note.hand === handFilter) continue;
      triggeredPreviewNoteIds.add(note.id);
      synthAudio.playNote(note.pitch, note.duration, {source, velocity: 0.72});
    }
  }

  function getRangeNotes() {
    const key = `${rangeA}:${rangeB}:${playMode}:${splitNote}:${projectedNotes.length}`;
    if (cachedRangeKey !== key || !cachedRangeNotes) {
      cachedRangeKey = key;
      cachedRangeNotes = projectedNotes.filter(n => n.start >= rangeA && n.start < rangeB);
    }
    return cachedRangeNotes;
  }

  function updateCountdownOverlay() {
    const cd = $('.hud-countdown');
    if (!cd) return;
    if (countInRemaining > 0) {
      cd.hidden = false;
      cd.textContent = String(countInRemaining);
    } else if (!cd.hidden) {
      cd.hidden = true;
      cd.textContent = '';
    }
  }

  function pause() {
    playing = false;
    previous = null;
    waitPaused = false;
    countInRemaining = 0;
    updateCountdownOverlay();
    $('.play').textContent = mode === 'wait'
      ? '跟弹在曲库页'
      : mode === 'practice_wait'
        ? '▶ 开始互动跟弹'
        : mode === 'rhythm'
          ? '▶ 开始节奏挑战'
          : '▶ 预览谱面';
  }
  function draw() {
    const heldSet = combinedHeldNotes();
    const waitBadge = waitPaused ? ' · 等待按齐当前和弦' : '';
    const nextTimeText = `${time.toFixed(2)} / ${score.duration.toFixed(2)} 秒 · A ${rangeA.toFixed(2)}–B ${rangeB.toFixed(2)} · 循环 ${loops} 次${waitBadge}`;
    if (nextTimeText !== lastTimeText) {
      lastTimeText = nextTimeText;
      $('.time').textContent = nextTimeText;
    }
    const nextSliderStr = String(time);
    if (nextSliderStr !== lastSliderStr) {
      lastSliderStr = nextSliderStr;
      slider.value = time;
    }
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

    // 增量同步底部 DOM 琴键的高亮状态与目标提示框，避免 60fps 全量操作 classList
    const targetSet = new Set(currentTargets);
    for (const [midi, node] of keyNodes.entries()) {
      const held = heldSet.has(midi);
      if (held !== renderedHeldKeys.has(midi)) {
        if (held) renderedHeldKeys.add(midi);
        else renderedHeldKeys.delete(midi);
        node.classList.toggle('held-live', held);
      }
      const targeted = targetSet.has(midi);
      if (targeted !== renderedTargetKeys.has(midi)) {
        if (targeted) renderedTargetKeys.add(midi);
        else renderedTargetKeys.delete(midi);
        node.classList.toggle('target-live', targeted);
      }
    }

    // 60fps Canvas Synthesia 级瀑布流渲染（自适应 Retina 分辨率，缓存布局与范围切片）
    if (ctx) {
      const waterfallEl = $('.waterfall');
      const cssW = waterfallEl?.clientWidth > 0 ? waterfallEl.clientWidth : 1040;
      const cssH = waterfallEl?.clientHeight > 0 ? waterfallEl.clientHeight : 440;
      const dpr = Math.min(2, globalThis.devicePixelRatio || 1);
      const targetW = Math.round(cssW * dpr);
      const targetH = Math.round(cssH * dpr);
      if (canvas.width !== targetW || canvas.height !== targetH) {
        canvas.width = targetW;
        canvas.height = targetH;
      }
      if (typeof ctx.setTransform === 'function') {
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      }
      if (cssW !== cachedCssW) {
        cachedCssW = cssW;
        cachedLayout = cssW === 1040 ? synthLayout : buildKeyboardLayout(cssW);
      }
      renderSynthesiaFrame(ctx, {
        width: cssW,
        height: cssH,
        keyboardHeight: 0,
        layout: cachedLayout,
        notes: getRangeNotes(),
        beats: beatGrid,
        nowSec: time,
        zoom,
        labelMode,
        playMode,
        splitNote,
        handFilter,
        heldNotes: heldSet,
        targetNotes: currentTargets,
        effects: scorer.summary().effects,
        loopA: rangeA > 0 ? rangeA : null,
        loopB: rangeB < score.duration ? rangeB : null,
        theme: stageTheme,
      });
      if (showNotation && notationCtx && notationWrap && !notationWrap.hidden) {
        const nW = notationWrap.clientWidth > 0 ? notationWrap.clientWidth : cssW;
        const nH = notationWrap.clientHeight > 0 ? notationWrap.clientHeight : 92;
        const nDpr = Math.min(2, globalThis.devicePixelRatio || 1);
        const nTargetW = Math.round(nW * nDpr);
        const nTargetH = Math.round(nH * nDpr);
        if (notationCanvas.width !== nTargetW || notationCanvas.height !== nTargetH) {
          notationCanvas.width = nTargetW;
          notationCanvas.height = nTargetH;
        }
        if (typeof notationCtx.setTransform === 'function') {
          notationCtx.setTransform(nDpr, 0, 0, nDpr, 0, 0);
        }
        renderGrandStaff(notationCtx, {
          width: nW,
          height: nH,
          notes: getRangeNotes(),
          beats: beatGrid,
          nowSec: time,
          handFilter,
          targetNotes: currentTargets,
          heldNotes: heldSet,
          theme: stageTheme,
        });
      }
      const notesLayer = $('.notes');
      if (notesLayer && notesLayer.children.length > 0) {
        notesLayer.replaceChildren();
      }
    } else {
      // 无 Canvas 环境降级保留轻量 DOM 节点镜像供契约读取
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
    updateScoreHud();
  }
  function animate(now) {
    drawLivePedals();
    const speedSelect = $('.speed-select') || $('select');
    const speed = Number(speedSelect?.value || 1);
    const heldSet = combinedHeldNotes();
    const tapped = newlyPressed.splice(0);
    const waitInputSet = tapped.length > 0 ? new Set([...heldSet, ...tapped]) : heldSet;
    if (playing && countInRemaining > 0) {
      if (now >= countInNextTickMs) {
        synthAudio.playTick(countInRemaining === 4);
        countInRemaining--;
        if (countInRemaining <= 0) {
          previous = now;
          syncBeatCursor(time);
          updateCountdownOverlay();
        } else {
          const curBeatBpm = beatGrid[Math.max(0, lastBeatIdx)]?.bpm || initialBpm;
          const beatMs = Math.max(180, (60000 / Math.max(20, curBeatBpm)) / Math.max(0.25, speed));
          countInNextTickMs = now + beatMs;
          updateCountdownOverlay();
        }
      }
      draw();
    } else if (playing) {
      const prevTime = time;
      if (mode === 'practice_wait') {
        let check = null;
        if (isHardwareFollowDriving()) {
          check = scorer.syncHardwareFollow(liveDevice.snapshot.follow, time, {rangeA, rangeB});
        } else if (shouldUseHardwareFollow()) {
          const step = scorer.steps[scorer.summary().stepIndex];
          if (step && step.time <= time + 0.008) {
            check = {
              paused: true,
              pauseTime: step.time,
              finished: false,
              targetNotes: step.pitches,
            };
          } else {
            check = {
              paused: false,
              finished: !step,
              targetNotes: step ? step.pitches : [],
            };
          }
        } else {
          check = scorer.checkWaitStep(time, waitInputSet);
        }
        currentTargets = check?.targetNotes || [];
        if (check?.finished) {
          waitPaused = false;
          time = rangeB;
          previous = now;
          triggerScoreAudio(prevTime, time, {accompanimentOnly: true});
        } else if (check?.paused) {
          waitPaused = true;
          time = check.pauseTime;
          previous = now;
          triggerScoreAudio(prevTime, time, {accompanimentOnly: true});
        } else {
          waitPaused = false;
          if (previous !== null) time = Math.min(rangeB, time + (now - previous) / 1000 * speed);
          previous = now;
          triggerScoreAudio(prevTime, time, {accompanimentOnly: true});
          triggerMetronomeBeats(time);
        }
      } else {
        waitPaused = false;
        if (previous !== null) time = Math.min(rangeB, time + (now - previous) / 1000 * speed);
        previous = now;
        if (mode === 'rhythm') {
          scorer.evaluateRhythm(time, heldSet, tapped);
          currentTargets = [];
          triggerScoreAudio(prevTime, time, {accompanimentOnly: true});
          triggerMetronomeBeats(time);
        } else {
          currentTargets = [];
          // 谱面预览模式下，仅当用户开启“试听/伴奏音源”或“全程琴声”时合成发声；默认真琴静音不抢声
          triggerScoreAudio(prevTime, time, {accompanimentOnly: false});
          triggerMetronomeBeats(time);
        }
      }
      draw();
      if (time >= rangeB) {
        if (loopInput?.checked) {
          time = rangeA;
          loops++;
          previous = null;
          runRecordedForPass = false;
          syncBeatCursor(rangeA);
          scorer.seekTo(rangeA);
          triggeredPreviewNoteIds.clear();
          newlyPressed.length = 0;
          lastSentTargetsKey = '';
          hwFollowDetached = false;
          hwFollowRestartPending = Boolean(liveDevice?.snapshot?.mode === 'follow' && (liveDevice?.snapshot?.follow?.index || 0) > 0);
          hwPendingSeekStartUs = hwFollowRestartPending ? 0 : null;
          hwSentSeekStartUs = null;
          hwFollowExpectedAckId = 0;
          hwFollowAttempts = 0;
          refreshWaitTargets();
          draw();
        } else {
          pause();
          if (mode === 'practice_wait' || mode === 'rhythm') {
            showSummaryModal();
          }
        }
      }
    } else if (mode === 'practice_wait') {
      if (isHardwareFollowDriving()) {
        const hw = scorer.syncHardwareFollow(liveDevice.snapshot.follow, time, {rangeA, rangeB});
        if (hw) {
          currentTargets = hw.targetNotes || [];
          if (hw.stepCompleted) {
            const prevPausedTime = time;
            time = hw.pauseTime;
            triggerScoreAudio(prevPausedTime, time, {accompanimentOnly: true});
            draw();
          }
        }
      } else if (!shouldUseHardwareFollow()) {
        // 暂停时若直接按下当前和弦也可即时响应（仅当不由硬件 follow 主导时）
        const nextStep = scorer.steps[scorer.summary().stepIndex];
        const checkTime = nextStep && nextStep.pitches.length > 0 && nextStep.pitches.every(p => waitInputSet.has(p))
          ? Math.max(time, nextStep.time)
          : time;
        const check = scorer.checkWaitStep(checkTime, waitInputSet);
        currentTargets = check.targetNotes || [];
        if (check.stepCompleted) {
          const prevPausedTime = time;
          time = checkTime;
          triggerScoreAudio(prevPausedTime, time, {accompanimentOnly: true});
          draw();
        }
      } else {
        const step = scorer.steps[scorer.summary().stepIndex];
        currentTargets = step ? step.pitches : [];
      }
    }
    if (hwFollowActive) {
      pushStageTargetsToHardware();
    }
    frame = requestAnimationFrame(animate);
  }
  for (const button of main.querySelectorAll('[data-mode]')) button.onclick = () => {
    mode = button.dataset.mode;
    pause();
    hwFollowDetached = false;
    runRecordedForPass = false;
    if (mode === 'practice_wait' && score.duration > 0) {
      const firstStep = scorer.steps.find(s => s.time >= rangeA && s.time < rangeB);
      if (firstStep && time < firstStep.time) {
        time = firstStep.time;
      }
    }
    syncBeatCursor(time);
    scorer.seekTo(time);
    refreshWaitTargets();
    main.querySelectorAll('[data-mode]').forEach(node => node.classList.toggle('selected', node === button));
    $('.play').disabled = mode === 'wait' || score.duration === 0;
    $('.wait-callout').hidden = mode !== 'wait';
    if ((mode === 'practice_wait' || mode === 'rhythm') && score.duration > 0) {
      startPlaybackLoop();
      enableStageHardwareFollow();
    } else if (hwFollowActive) {
      pushStageTargetsToHardware();
    }
    draw();
  };
  const playModeSelect = $('.play-mode-select');
  const handLabel = $('.hand-label');
  const handSelect = $('.hand-select');
  const splitLabel = $('.split-label');
  const splitSelect = $('.split-select');
  const audioSelect = $('.audio-select');
  const labelSelect = $('.label-select');
  const keyViewSelect = $('.keyview-select');
  const zoomSelect = $('.zoom-select');
  const speedSelectEl = $('.speed-select');
  const metronomeBtn = $('.metronome-btn');
  const countInBtn = $('.countin-btn');
  const notationBtn = $('.notation-btn');
  const themeBtn = $('.theme-btn');
  const settingsBtn = $('.settings-btn');
  const settingsCloseBtn = $('.settings-close');
  const settingsDrawer = $('.stage-tools');
  if (settingsDrawer) settingsDrawer.hidden = true;
  const octDownBtn = $('.oct-down');
  const octUpBtn = $('.oct-up');
  const octValEl = $('.oct-val');
  const midiBtn = $('.midi-btn');
  const summaryBtn = $('.summary-btn');
  const hwFollowBtn = $('.hw-follow-btn');
  const fullscreenBtn = $('.fullscreen-btn');

  function applyKeyRangeViewport() {
    const containerW = pianoScroll.clientWidth > 0 ? pianoScroll.clientWidth : 960;
    const vp = computeKeyRangeViewport(projectedNotes, synthLayout, containerW, keyViewMode);
    if (pianoRoll.style) {
      pianoRoll.style.minWidth = `${vp.rollWidth}px`;
      pianoRoll.style.width = `${vp.rollWidth}px`;
    }
    pianoScroll.scrollLeft = vp.scrollLeft;
  }

  function syncToolbarToggles() {
    if (metronomeBtn) {
      metronomeBtn.textContent = metronomeEnabled ? `⏱ 节拍器 开 · ${initialBpm}` : '⏱ 节拍器';
      metronomeBtn.classList?.toggle('active-toggle', metronomeEnabled);
    }
    if (countInBtn) {
      countInBtn.textContent = countInEnabled ? '🎬 预备拍 4拍' : '🎬 预备拍';
      countInBtn.classList?.toggle('active-toggle', countInEnabled);
    }
    if (notationBtn) {
      notationBtn.classList?.toggle('active-toggle', showNotation);
    }
    if (themeBtn) {
      themeBtn.textContent = stageTheme === 'dark' ? '☀️ 浅色' : '🌙 深色';
    }
    main.classList?.toggle('light-theme', stageTheme !== 'dark');
    if (notationWrap) {
      notationWrap.hidden = !showNotation || score.notes.length === 0;
    }
    if (octValEl) {
      octValEl.textContent = octaveShift > 0 ? `+${octaveShift}` : String(octaveShift);
    }
    if (settingsBtn && settingsDrawer) {
      settingsBtn.classList?.toggle('active-toggle', !settingsDrawer.hidden);
    }
  }

  function positionSettingsDrawer() {
    if (!settingsDrawer || settingsDrawer.hidden) return;
    const topBar = $('.stage-top');
    const topH = topBar?.offsetHeight || 0;
    if (topH > 0 && settingsDrawer.style) {
      settingsDrawer.style.top = `${topH + 6}px`;
      settingsDrawer.style.maxHeight = `calc(100dvh - ${topH + 16}px)`;
    }
  }

  function applyOctaveShift(nextShift) {
    const clamped = clampOctaveShift(nextShift);
    if (clamped === octaveShift) return;
    for (const pitch of keyboardHeldPitches.values()) localHeld.delete(pitch);
    keyboardHeldPitches.clear();
    octaveShift = clamped;
    syncToolbarToggles();
    saveStagePreferences({octaveShift});
    draw();
  }

  function startPlaybackLoop() {
    playing = true;
    previous = null;
    syncBeatCursor(time);
    if (countInEnabled && mode !== 'wait') {
      const speedVal = Number(speedSelectEl?.value || 1);
      countInRemaining = 4;
      countInNextTickMs = performance.now();
      updateCountdownOverlay();
      if (speedVal <= 0) countInRemaining = 0;
    } else {
      countInRemaining = 0;
      updateCountdownOverlay();
    }
    $('.play').textContent = mode === 'preview' ? 'Ⅱ 暂停预览' : 'Ⅱ 暂停练习';
  }

  if (playModeSelect) {
    playModeSelect.onchange = () => {
      playMode = playModeSelect.value;
      if (splitLabel) splitLabel.hidden = playMode === PLAY_MODES.SINGLE;
      if (handLabel) handLabel.hidden = playMode !== PLAY_MODES.SINGLE;
      saveStagePreferences({playMode});
      rebuildProjection();
      draw();
    };
  }
  if (handSelect) {
    handSelect.onchange = () => {
      handFilter = handSelect.value || HAND_FILTERS.BOTH;
      saveStagePreferences({handFilter});
      rebuildProjection();
      draw();
    };
  }
  let hwFollowActive = false;
  let hwSessionId = null;
  let hwSyncInFlight = false;
  let hwCommandInFlight = false;
  let lastCommandSentAt = 0;
  let hwAssignmentSentFor = '';
  let hwAssignmentReadyAt = 0;
  let hwFollowAttempts = 0;
  let lastFollowAttemptAt = 0;
  let lastSentTargetsKey = '';
  let lastRenewAt = 0;

  function hasPhysicalHeldKeys(device) {
    const snap = device?.snapshot;
    if (!snap) return false;
    if (Array.isArray(snap.live_events?.held) && snap.live_events.held.length > 0) return true;
    if (Array.isArray(snap.keys) && snap.keys.some(k => k?.held)) return true;
    return false;
  }

  function normalizeStageTargets(notes) {
    const seen = new Set();
    const out = [];
    for (const raw of notes || []) {
      const pitch = Number(raw);
      if (Number.isInteger(pitch) && pitch >= 21 && pitch <= 108 && !seen.has(pitch)) {
        seen.add(pitch);
        out.push(pitch);
      }
    }
    out.sort((a, b) => a - b);
    return out.slice(0, 16);
  }

  function desiredHardwareModeSpec() {
    if (mode === 'practice_wait') {
      if (shouldUseHardwareFollow()) {
        const startUs = (!isHardwareFollowDriving() && liveDevice?.snapshot?.supports_follow_seek === true)
          ? (hwPendingSeekStartUs !== null ? hwPendingSeekStartUs : currentSeekFollowStartUs())
          : 0;
        return {
          key: startUs > 0 ? `follow:${startUs}` : 'follow',
          startUs,
          payload: startUs > 0
            ? {action: 'mode', mode: 'follow', color: [12, 12, 12], follow_start_us: startUs}
            : {action: 'mode', mode: 'follow', color: [12, 12, 12]},
        };
      }
      const targets = normalizeStageTargets(currentTargets);
      if (targets.length > 0) {
        return {
          key: `locate:${targets.join(',')}`,
          startUs: 0,
          payload: {
            action: 'mode',
            mode: 'locate',
            color: [12, 12, 12],
            targets,
          },
        };
      }
    }
    return {
      key: 'echo',
      startUs: 0,
      payload: {
        action: 'mode',
        mode: 'echo',
        color: [0, 12, 12],
      },
    };
  }

  async function pushStageTargetsToHardware(force = false) {
    if (disposed || !client || !hwFollowActive || !selectedDeviceId) return;
    if (hwCommandInFlight) {
      if (force) hwPendingForcePush = true;
      return;
    }
    if (!liveDevice?.online || !liveDevice?.boot_id || !liveDevice?.device_confirmed || !hwSessionId) return;
    const queuedAction = liveDevice.command?.status === 'queued' ? liveDevice.command?.action : null;
    if (queuedAction && (!force || queuedAction === 'start' || queuedAction === 'stop')) return;
    const nowMs = performance.now();
    if (!force && nowMs - lastCommandSentAt < 260) return;
    const spec = desiredHardwareModeSpec();
    const needPendingSeekFlush = spec.key.startsWith('follow') &&
      hwPendingSeekStartUs !== null && hwSentSeekStartUs !== hwPendingSeekStartUs;
    if (spec.key.startsWith('follow')) {
      if (liveDevice.snapshot?.mode === 'follow' && !hwFollowRestartPending && !needPendingSeekFlush) {
        lastSentTargetsKey = spec.key;
        return;
      }
      if (hwAssignmentReadyAt === 0 || hasPhysicalHeldKeys(liveDevice)) {
        return;
      }
      if (!force && !needPendingSeekFlush && (hwFollowAttempts >= 8 || nowMs - lastFollowAttemptAt < 1000)) {
        return;
      }
    }
    if (!force && !needPendingSeekFlush && spec.key === lastSentTargetsKey) return;
    if (force && !needPendingSeekFlush && spec.key.startsWith('follow') &&
        spec.key === lastSentTargetsKey && hwFollowExpectedAckId > 0 &&
        liveDevice.command?.status !== 'rejected' && liveDevice.command?.status !== 'expired') {
      return;
    }
    const prevKey = lastSentTargetsKey;
    const prevSentSeekUs = hwSentSeekStartUs;
    const sentStartUs = spec.startUs ?? 0;
    lastSentTargetsKey = spec.key;
    if (spec.key.startsWith('follow')) {
      hwSentSeekStartUs = sentStartUs;
      hwFollowAttempts++;
      lastFollowAttemptAt = nowMs;
    }
    hwCommandInFlight = true;
    lastCommandSentAt = nowMs;
    try {
      const response = await client.request(`/quality/${encodeURIComponent(selectedDeviceId)}/commands`, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          ...spec.payload,
          boot_id: liveDevice.boot_id,
          session_id: hwSessionId,
          request_id: crypto.randomUUID(),
        }),
      });
      if (spec.key.startsWith('follow') && Number.isInteger(response?.id)) {
        hwFollowExpectedAckId = response.id;
      }
    } catch {
      if (lastSentTargetsKey === spec.key) lastSentTargetsKey = prevKey;
      if (spec.key.startsWith('follow') && hwSentSeekStartUs === sentStartUs) {
        hwSentSeekStartUs = prevSentSeekUs;
      }
    } finally {
      hwCommandInFlight = false;
      if (!disposed && (hwPendingForcePush ||
          (hwPendingSeekStartUs !== null && hwSentSeekStartUs !== hwPendingSeekStartUs &&
           hwAssignmentReadyAt > 0 && !hasPhysicalHeldKeys(liveDevice)))) {
        hwPendingForcePush = false;
        queueMicrotask(() => { pushStageTargetsToHardware(true); });
      }
    }
  }

  async function syncStageHardware() {
    if (disposed || !client || !hwFollowActive || hwSyncInFlight) return;
    const devId = selectedDeviceId;
    if (!devId || !liveDevice?.online || !liveDevice?.boot_id) {
      setFollowBtnState('💡 等待真琴灯带上线…', 'warn');
      return;
    }
    hwSyncInFlight = true;
    try {
      const assignKey = `${devId}:${revision.revision_id || ''}:${rangeA}:${rangeB}`;
      if (revision.revision_id && hwAssignmentSentFor !== assignKey) {
        hwAssignmentSentFor = assignKey;
        hwAssignmentReadyAt = 0;
        hwFollowAttempts = 0;
        if (liveDevice.snapshot?.mode === 'follow') {
          hwFollowRestartPending = true;
          if (hwPendingSeekStartUs === null) hwPendingSeekStartUs = 0;
          hwSentSeekStartUs = null;
          lastSentTargetsKey = '';
        }
        client.request(`/practice/${encodeURIComponent(devId)}/assignment`, {
          method: 'PUT',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            revision_id: revision.revision_id,
            a_us: Math.round(rangeA * 1000000),
            b_us: Math.round(rangeB * 1000000),
          }),
        }).then(() => {
          if (hwAssignmentSentFor === assignKey) {
            hwAssignmentReadyAt = performance.now();
            syncStageHardware();
          }
        }).catch(() => {
          if (hwAssignmentSentFor === assignKey) {
            hwAssignmentSentFor = '';
          }
        });
      }

      // 真琴电源关闭（USB MIDI 未连接）时，固件会直接拒绝 start 并中断质检会话；
      // 此处静默回收残留会话并明确提示打开电钢琴电源，一旦开机下轮轮询即自动唤醒灯带。
      if (liveDevice.snapshot?.input_connected === false) {
        setFollowBtnState('💡 请打开电钢琴电源（USB未连）', 'warn');
        if (liveDevice.session_id) {
          await client.request(`/quality/${encodeURIComponent(devId)}/commands`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              action: 'stop',
              session_id: liveDevice.session_id,
              request_id: crypto.randomUUID(),
            }),
          }).catch(() => {});
          hwSessionId = null;
          lastSentTargetsKey = '';
          applyLocalSessionState(null);
        }
        return;
      }

      const unconfirmedStartFailed = Boolean(
        liveDevice.session_id &&
        !liveDevice.device_confirmed &&
        (liveDevice.command?.status === 'rejected' || liveDevice.command?.status === 'expired')
      );

      if ((liveDevice.session_id && !liveDevice.controls_this_session) ||
          (liveDevice.session_id && (liveDevice.interrupted || liveDevice.snapshot?.interrupted)) ||
          unconfirmedStartFailed) {
        await client.request(`/quality/${encodeURIComponent(devId)}/commands`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            action: 'stop',
            session_id: liveDevice.session_id,
            request_id: crypto.randomUUID(),
          }),
        });
        hwSessionId = null;
        lastSentTargetsKey = '';
        applyLocalSessionState(null);
        return;
      }

      if (!liveDevice.session_id) {
        const started = await client.request(`/quality/${encodeURIComponent(devId)}/commands`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            action: 'start',
            boot_id: liveDevice.boot_id,
            request_id: crypto.randomUUID(),
          }),
        });
        hwSessionId = started?.session_id || null;
        lastSentTargetsKey = '';
        hwFollowAttempts = 0;
        lastRenewAt = performance.now();
        if (hwSessionId) applyLocalSessionState(hwSessionId);
        setFollowBtnState('💡 正在唤醒真琴灯带…', 'active');
        return;
      }

      hwSessionId = liveDevice.session_id;
      const nowMs = performance.now();
      if (nowMs - lastRenewAt >= 1500) {
        lastRenewAt = nowMs;
        client.request(`/quality/${encodeURIComponent(devId)}/commands`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({action: 'renew', session_id: hwSessionId}),
        }).catch(() => {});
      }

      if (!liveDevice.device_confirmed) {
        setFollowBtnState('💡 正在连接真琴灯带…', 'active');
        return;
      }

      if (liveDevice.command?.action === 'mode' && liveDevice.command?.mode === 'follow' &&
          (liveDevice.command.status === 'rejected' || liveDevice.command.status === 'expired')) {
        if (lastSentTargetsKey.startsWith('follow')) lastSentTargetsKey = '';
        hwSentSeekStartUs = null;
      }

      if (hwFollowRestartPending && isFollowRestartSettled()) {
        clearFollowRestartTracking();
      }

      const isFollow = liveDevice.snapshot?.mode === 'follow';
      setFollowBtnState(isFollow ? '💡 极速硬件跟弹已开启（点击停止）' : '💡 灯带引路已开启（点击停止）', 'active');

      const spec = desiredHardwareModeSpec();
      const cmdStatus = liveDevice.command?.status;
      const snapMode = liveDevice.snapshot?.mode;
      const serverTargetsKey = liveDevice.command?.mode === 'locate' && Array.isArray(liveDevice.command?.targets)
        ? `locate:${liveDevice.command.targets.join(',')}`
        : liveDevice.command?.mode === 'echo'
          ? 'echo'
          : liveDevice.command?.mode === 'follow'
            ? (liveDevice.command?.follow_start_us ? `follow:${liveDevice.command.follow_start_us}` : 'follow')
            : '';
      const needPendingSeekFlush = spec.key.startsWith('follow') &&
        hwPendingSeekStartUs !== null && hwSentSeekStartUs !== hwPendingSeekStartUs &&
        hwAssignmentReadyAt > 0 && !hasPhysicalHeldKeys(liveDevice);
      const needFollowRetry = spec.key.startsWith('follow') &&
        (snapMode !== 'follow' || hwFollowRestartPending) &&
        hwFollowAttempts < 8 && nowMs - lastFollowAttemptAt >= 1000 &&
        hwAssignmentReadyAt > 0 && !hasPhysicalHeldKeys(liveDevice);
      const serverCmdCurrent = !hwFollowExpectedAckId || (liveDevice.command?.id || 0) >= hwFollowExpectedAckId;
      const needForce = needPendingSeekFlush || needFollowRetry || cmdStatus === 'rejected' || cmdStatus === 'expired' ||
        (cmdStatus !== 'queued' && !hwCommandInFlight &&
          (snapMode === 'off' || (serverTargetsKey && serverCmdCurrent && serverTargetsKey !== spec.key)));
      await pushStageTargetsToHardware(needForce);
    } catch {
      setFollowBtnState('💡 灯带重连中…', 'warn');
    } finally {
      hwSyncInFlight = false;
    }
  }

  async function stopStageHardwareFollow() {
    const devId = selectedDeviceId;
    const sid = hwSessionId || liveDevice?.session_id;
    hwFollowActive = false;
    hwSessionId = null;
    lastSentTargetsKey = '';
    hwFollowAttempts = 0;
    hwPendingForcePush = false;
    clearFollowRestartTracking();
    hwFollowDetached = false;
    applyLocalSessionState(null);
    setFollowBtnState('💡 智能灯带引路', '');
    if (client && devId && sid) {
      try {
        await client.request(`/quality/${encodeURIComponent(devId)}/commands`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({action: 'stop', session_id: sid, request_id: crypto.randomUUID()}),
        });
      } catch {}
    }
  }

  async function enableStageHardwareFollow() {
    hwFollowActive = true;
    lastSentTargetsKey = '';
    hwFollowAttempts = 0;
    if (!client) return;
    await connectionStatus();
    await syncStageHardware();
  }

  async function startStageHardwareFollow() {
    if (mode !== 'practice_wait') {
      const waitTab = main.querySelector('[data-mode="practice_wait"]');
      if (waitTab) {
        waitTab.onclick();
        return;
      }
    }
    if (!$('.play').disabled && !playing) $('.play').onclick();
    await enableStageHardwareFollow();
  }

  if (hwFollowBtn) {
    hwFollowBtn.textContent = '💡 智能灯带引路';
    hwFollowBtn.onclick = () => {
      if (hwFollowActive) {
        stopStageHardwareFollow();
      } else {
        startStageHardwareFollow();
      }
    };
  }
  if (options?.autoFollow) {
    setTimeout(() => { if (!disposed) startStageHardwareFollow(); }, 60);
  }
  if (fullscreenBtn) {
    fullscreenBtn.onclick = () => {
      if (!document.fullscreenElement && typeof main.requestFullscreen === 'function') {
        main.requestFullscreen().catch(() => {});
        fullscreenBtn.textContent = '⛶ 退出全屏';
      } else if (document.fullscreenElement && typeof document.exitFullscreen === 'function') {
        document.exitFullscreen().catch(() => {});
        fullscreenBtn.textContent = '⛶ 全屏';
      }
    };
  }
  if (splitSelect) {
    splitSelect.onchange = () => {
      splitNote = Number(splitSelect.value) || DEFAULT_SPLIT_NOTE;
      saveStagePreferences({splitNote});
      rebuildProjection();
      draw();
    };
  }
  if (audioSelect) {
    audioSelect.onchange = () => {
      synthAudio.setMode(audioSelect.value);
      saveStagePreferences({audioMode: synthAudio.getMode()});
      updateScoreHud();
    };
  }
  if (labelSelect) {
    labelSelect.onchange = () => {
      labelMode = labelSelect.value;
      saveStagePreferences({labelMode});
      draw();
    };
  }
  if (keyViewSelect) {
    keyViewSelect.onchange = () => {
      keyViewMode = keyViewSelect.value === 'full88' ? 'full88' : 'auto';
      saveStagePreferences({keyViewMode});
      applyKeyRangeViewport();
      draw();
    };
  }
  if (zoomSelect) {
    zoomSelect.onchange = () => {
      zoom = Number(zoomSelect.value) || 1;
      saveStagePreferences({zoom});
      draw();
    };
  }
  if (notationBtn) {
    notationBtn.onclick = () => {
      showNotation = !showNotation;
      syncToolbarToggles();
      saveStagePreferences({showNotation});
      draw();
    };
  }
  if (themeBtn) {
    themeBtn.onclick = () => {
      stageTheme = stageTheme === 'dark' ? 'light' : 'dark';
      syncToolbarToggles();
      saveStagePreferences({stageTheme});
      drawLivePedals();
      draw();
    };
  }
  if (settingsBtn && settingsDrawer) {
    settingsBtn.onclick = () => {
      settingsDrawer.hidden = !settingsDrawer.hidden;
      positionSettingsDrawer();
      syncToolbarToggles();
    };
  }
  if (settingsCloseBtn && settingsDrawer) {
    settingsCloseBtn.onclick = () => {
      settingsDrawer.hidden = true;
      syncToolbarToggles();
    };
  }
  if (speedSelectEl) {
    speedSelectEl.onchange = () => {
      saveStagePreferences({speed: Number(speedSelectEl.value) || 1});
    };
  }
  if (metronomeBtn) {
    metronomeBtn.onclick = () => {
      metronomeEnabled = !metronomeEnabled;
      syncBeatCursor(time);
      syncToolbarToggles();
      saveStagePreferences({metronome: metronomeEnabled});
    };
  }
  if (countInBtn) {
    countInBtn.onclick = () => {
      countInEnabled = !countInEnabled;
      syncToolbarToggles();
      saveStagePreferences({countIn: countInEnabled});
    };
  }
  if (octDownBtn) octDownBtn.onclick = () => applyOctaveShift(octaveShift - 1);
  if (octUpBtn) octUpBtn.onclick = () => applyOctaveShift(octaveShift + 1);
  if (summaryBtn) {
    summaryBtn.onclick = () => showSummaryModal();
  }
  let activeMidiAccess = null;
  const activeMidiInputs = [];
  function detachMidiInputs() {
    while (activeMidiInputs.length) {
      const input = activeMidiInputs.pop();
      if (input) input.onmidimessage = null;
    }
  }
  function attachMidiInputs(access) {
    detachMidiInputs();
    let count = 0;
    for (const input of access.inputs.values()) {
      count++;
      input.onmidimessage = event => {
        const [status, data1, data2] = event.data || [];
        const cmd = status & 0xf0;
        if (cmd === 0x90 && data2 > 0) {
          localHeld.add(data1);
          newlyPressed.push(data1);
          synthAudio.playNote(data1, 0.4, {source: 'key', velocity: data2 / 127});
          draw();
        } else if (cmd === 0x80 || (cmd === 0x90 && data2 === 0)) {
          localHeld.delete(data1);
          draw();
        } else if (cmd === 0xb0 && data1 === 64) {
          synthAudio.setSustain(data2 >= 64);
        }
      };
      activeMidiInputs.push(input);
    }
    if (midiBtn) {
      midiBtn.textContent = count > 0 ? `🎹 已连 ${count} 台 MIDI` : '🎹 已开启 MIDI（未见设备）';
    }
  }
  if (midiBtn) {
    midiBtn.onclick = async () => {
      if (!globalThis.navigator?.requestMIDIAccess) {
        midiBtn.textContent = '当前浏览器不支持WebMIDI（可用键鼠/真琴）';
        return;
      }
      try {
        const access = await globalThis.navigator.requestMIDIAccess();
        if (activeMidiAccess && activeMidiAccess !== access) {
          activeMidiAccess.onstatechange = null;
        }
        activeMidiAccess = access;
        attachMidiInputs(access);
        access.onstatechange = () => {
          if (!disposed) attachMidiInputs(access);
        };
      } catch {
        midiBtn.textContent = '🎹 MIDI 授权被拒绝';
      }
    };
  }
  const onKeyDown = event => {
    if (event.repeat || event.target?.tagName === 'INPUT' || event.target?.tagName === 'SELECT' || event.target?.tagName === 'TEXTAREA') return;
    if (event.code === 'Space') {
      event.preventDefault?.();
      if (!$('.play').disabled) $('.play').onclick();
      return;
    }
    if (event.code === 'F2' && notationBtn) {
      event.preventDefault?.();
      notationBtn.onclick();
      return;
    }
    if (event.code === 'Escape') {
      const modal = $('.stage-summary-modal');
      if (modal && !modal.hidden) {
        modal.hidden = true;
        return;
      }
      if (settingsDrawer && !settingsDrawer.hidden) {
        settingsDrawer.hidden = true;
        syncToolbarToggles();
        return;
      }
    }
    if (event.code === 'BracketLeft' || event.code === 'Minus') {
      applyOctaveShift(octaveShift - 1);
      return;
    }
    if (event.code === 'BracketRight' || event.code === 'Equal') {
      applyOctaveShift(octaveShift + 1);
      return;
    }
    const midi = midiFromKeyboardEvent(event.code, octaveShift);
    if (midi !== null) {
      keyboardHeldPitches.set(event.code, midi);
      localHeld.add(midi);
      newlyPressed.push(midi);
      synthAudio.playNote(midi, 0.4, {source: 'key'});
      draw();
    }
  };
  const onKeyUp = event => {
    const midi = keyboardHeldPitches.get(event.code) ?? midiFromKeyboardEvent(event.code, octaveShift);
    keyboardHeldPitches.delete(event.code);
    if (midi !== null && localHeld.has(midi)) {
      localHeld.delete(midi);
      draw();
    }
  };
  document.addEventListener('keydown', onKeyDown);
  document.addEventListener('keyup', onKeyUp);
  $('.play').onclick = () => {
    if (playing) pause();
    else if (mode === 'preview' || mode === 'practice_wait' || mode === 'rhythm') {
      if (time >= rangeB) {
        time = rangeA;
        runRecordedForPass = false;
        scorer.seekTo(rangeA);
        triggeredPreviewNoteIds.clear();
      }
      refreshWaitTargets();
      startPlaybackLoop();
      if ((mode === 'practice_wait' || mode === 'rhythm') && !hwFollowActive) {
        enableStageHardwareFollow();
      } else if (hwFollowActive) {
        pushStageTargetsToHardware();
      }
    }
  };
  slider.oninput = () => {
    pause();
    time = Number(slider.value);
    runRecordedForPass = false;
    syncBeatCursor(time);
    scorer.seekTo(time);
    triggeredPreviewNoteIds.clear();
    newlyPressed.length = 0;
    const atRangeStart = scorer.summary().stepIndex <= firstRangeStepIndex();
    const supportsSeek = liveDevice?.snapshot?.supports_follow_seek === true;
    hwFollowDetached = !atRangeStart && !supportsSeek;
    if (atRangeStart || supportsSeek) {
      hwFollowAttempts = 0;
      lastFollowAttemptAt = 0;
      hwPendingSeekStartUs = supportsSeek ? currentSeekFollowStartUs() : 0;
      hwFollowRestartPending = true;
      lastSentTargetsKey = '';
    } else {
      clearFollowRestartTracking();
      lastSentTargetsKey = '';
    }
    refreshWaitTargets();
    pushStageTargetsToHardware(true);
    draw();
  };
  $('.restart').onclick = () => {
    pause();
    time = rangeA;
    loops = 0;
    runRecordedForPass = false;
    syncBeatCursor(rangeA);
    scorer.seekTo(rangeA);
    triggeredPreviewNoteIds.clear();
    newlyPressed.length = 0;
    hwFollowDetached = false;
    hwFollowRestartPending = Boolean(liveDevice?.snapshot?.mode === 'follow' && (liveDevice?.snapshot?.follow?.index || 0) > 0);
    hwPendingSeekStartUs = hwFollowRestartPending ? 0 : null;
    hwSentSeekStartUs = null;
    hwFollowExpectedAckId = 0;
    hwFollowAttempts = 0;
    lastFollowAttemptAt = 0;
    lastSentTargetsKey = '';
    refreshWaitTargets();
    syncStageHardware();
    draw();
  };
  rangeControls.onsubmit = event => {
    event.preventDefault();
    pause();
    try {
      if (!aInput.value.trim() || !bInput.value.trim()) throw new Error('invalid_practice_range');
      const range = selectPracticeRange(score, Number(aInput.value), Number(bInput.value));
      rangeA = range.a; rangeB = range.b; time = rangeA; loops = 0;
      runRecordedForPass = false;
      syncBeatCursor(rangeA);
      slider.min = rangeA; slider.max = rangeB;
      scorer.seekTo(rangeA);
      triggeredPreviewNoteIds.clear();
      hwFollowDetached = false;
      hwFollowRestartPending = Boolean(liveDevice?.snapshot?.mode === 'follow');
      hwPendingSeekStartUs = hwFollowRestartPending ? 0 : null;
      hwSentSeekStartUs = null;
      hwFollowExpectedAckId = 0;
      hwFollowAttempts = 0;
      lastFollowAttemptAt = 0;
      lastSentTargetsKey = '';
      refreshWaitTargets();
      if (hwFollowActive) {
        syncStageHardware();
      }
      rangeControls.querySelector('.range-status').textContent = '已应用，预览保持暂停。';
      draw();
    } catch (error) {
      rangeControls.querySelector('.range-status').textContent = error.message === 'range_crosses_sustained_note'
        ? '边界切过长音，请移动到音符边界；旧范围未变。' : '范围无效或没有可练音符；旧范围未变。';
    }
  };
  const visibility = () => { if (document.hidden) pause(); };
  document.addEventListener('visibilitychange', visibility);
  const onResize = () => {
    if (disposed) return;
    positionSettingsDrawer();
    applyKeyRangeViewport();
    draw();
  };
  globalThis.addEventListener?.('resize', onResize);
  function close() {
    disposed = true;
    closeStageStream();
    detachMidiInputs();
    if (activeMidiAccess) {
      activeMidiAccess.onstatechange = null;
      activeMidiAccess = null;
    }
    stopStageHardwareFollow();
    synthAudio.close();
    clearInterval(connectionTimer);
    cancelAnimationFrame(frame);
    document.removeEventListener('visibilitychange', visibility);
    document.removeEventListener('keydown', onKeyDown);
    document.removeEventListener('keyup', onKeyUp);
    globalThis.removeEventListener?.('resize', onResize);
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
  const savedPrefs = readStagePreferences();
  if (savedPrefs) {
    let needsProjection = false;
    if (savedPrefs.playMode && playModeSelect) {
      playMode = savedPrefs.playMode;
      playModeSelect.value = playMode;
      if (splitLabel) splitLabel.hidden = playMode === PLAY_MODES.SINGLE;
      if (handLabel) handLabel.hidden = playMode !== PLAY_MODES.SINGLE;
      needsProjection = true;
    }
    if (savedPrefs.handFilter && handSelect) {
      handFilter = savedPrefs.handFilter;
      handSelect.value = handFilter;
      needsProjection = true;
    }
    if (savedPrefs.splitNote && splitSelect) {
      splitNote = savedPrefs.splitNote;
      splitSelect.value = String(splitNote);
      needsProjection = true;
    }
    if (savedPrefs.audioMode && audioSelect) {
      audioSelect.value = synthAudio.setMode(savedPrefs.audioMode);
    }
    if (savedPrefs.labelMode && labelSelect) {
      labelMode = savedPrefs.labelMode;
      labelSelect.value = labelMode;
    }
    if (savedPrefs.keyViewMode && keyViewSelect) {
      keyViewMode = savedPrefs.keyViewMode;
      keyViewSelect.value = keyViewMode;
    }
    if (savedPrefs.zoom && zoomSelect) {
      zoom = savedPrefs.zoom;
      zoomSelect.value = String(zoom);
    }
    if (savedPrefs.speed && speedSelectEl) {
      speedSelectEl.value = String(savedPrefs.speed);
    }
    if (typeof savedPrefs.showNotation === 'boolean') showNotation = savedPrefs.showNotation;
    if (typeof savedPrefs.metronome === 'boolean') metronomeEnabled = savedPrefs.metronome;
    if (typeof savedPrefs.countIn === 'boolean') countInEnabled = savedPrefs.countIn;
    if (savedPrefs.stageTheme === 'light' || savedPrefs.stageTheme === 'dark') stageTheme = savedPrefs.stageTheme;
    if (Number.isFinite(savedPrefs.octaveShift)) octaveShift = savedPrefs.octaveShift;
    if (needsProjection) rebuildProjection();
  }
  applyKeyRangeViewport();
  syncToolbarToggles();
  $('.play').disabled = score.duration === 0;
  $('.play').textContent = '▶ 预览谱面';
  $('.wait-callout').hidden = true;
  draw();
  frame = requestAnimationFrame(animate);
  return close;
}
