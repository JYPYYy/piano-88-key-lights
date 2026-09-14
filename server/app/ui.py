"""P0 最小可见管理页：手机优先、中文、浅色、只读。

数据只来自三个已核实的真实接口，没有任何模拟数据：
  GET /admin/overview                  设备/版本/命令总览，含 server_time
  GET /admin/devices                   板型与登记时间（overview 未提供这两项）
  GET /admin/devices/{device_id}/logs  脱敏日志

接口没给的字段一律显示"接口未提供"，不猜、不补零、不编造 OTA 进度百分比。
"请求成功 / 设备已回执 / 设备实际执行"分三行独立取证，任何一级都必须有对应证据才敢显示。

默认只读：不提供升级、重启、批准、撤销、轮换凭据按钮。
唯一的非 GET 调用是 /admin/logout，用于主动结束自己的管理会话。

CSRF token 只留在内存变量里，刷新即失效需重新登录；不进 localStorage / sessionStorage。
页面受服务端 CSP 约束（default-src 'none'），因此不引外部脚本、样式、字体和图片。
"""

ADMIN_PAGE_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="referrer" content="no-referrer">
<title>钢琴提示灯 · 设备管理</title>
<style>
:root{
  color-scheme: light;
  --bg:#f4f6f8; --card:#fff; --line:#dde2e8; --line2:#eef1f4;
  --ink:#12161b; --muted:#5b636d;
  --blue:#1558d6; --blue-bg:#eaf0fd;
  --ok:#0b6b3a; --ok-bg:#e6f4ec;
  --warn:#8a5300; --warn-bg:#fbf0dc;
  --bad:#a31616; --bad-bg:#fdeaea;
}
*,*::before,*::after{box-sizing:border-box}
[hidden]{display:none !important}
html,body{max-width:100%;overflow-x:hidden}
body{
  margin:0;background:var(--bg);color:var(--ink);
  font:16px/1.55 system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  -webkit-text-size-adjust:100%;
}
/* 长设备名、长版本号、sha256 一律强制断行，绝不把页面撑出横向滚动条 */
h1,h2,h3,p,span,div,dt,dd,li,td,th,summary,button{overflow-wrap:anywhere;word-break:break-word;min-width:0}

header{
  position:sticky;top:0;z-index:5;background:var(--card);
  border-bottom:1px solid var(--line);
  padding:10px 14px;display:flex;align-items:center;gap:10px;
}
header h1{font-size:16px;margin:0;flex:1 1 auto;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
main{padding:12px;max-width:760px;margin:0 auto;padding-bottom:calc(76px + env(safe-area-inset-bottom))}

.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin:0 0 12px}
.card>h2{font-size:15px;margin:0 0 10px;color:#39414a;display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
.card>h2 .sub{font-size:12px;font-weight:400;color:var(--muted)}

.kv{display:grid;grid-template-columns:6.5em 1fr;gap:7px 10px;font-size:14px;margin:0}
.kv dt{color:var(--muted)}
.kv dd{margin:0}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:13px}

.pill{display:inline-flex;align-items:center;gap:5px;border-radius:999px;
      padding:2px 10px;font-size:13px;font-weight:600;white-space:nowrap;border:1px solid transparent}
.pill.ok{color:var(--ok);background:var(--ok-bg);border-color:#bfe0cd}
.pill.warn{color:var(--warn);background:var(--warn-bg);border-color:#e7cfa4}
.pill.bad{color:var(--bad);background:var(--bad-bg);border-color:#eebfbf}
.pill.info{color:var(--blue);background:var(--blue-bg);border-color:#c3d4f5}
.pill.mute{color:var(--muted);background:#eef1f4;border-color:#dfe4ea}

.note{font-size:13px;color:var(--muted);margin:10px 0 0}
.note.first{margin-top:0}
.gap{color:var(--muted);font-style:normal}

button{
  min-height:44px;padding:0 16px;font-size:15px;border-radius:9px;cursor:pointer;
  border:1px solid var(--blue);background:var(--blue);color:#fff;font-family:inherit;
}
button.ghost{background:var(--card);color:var(--blue)}
button.small{min-height:36px;padding:0 12px;font-size:13px}
button:disabled{opacity:.55;cursor:default}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}

label{display:block;font-size:13px;margin:12px 0 5px;color:var(--muted)}
label.first{margin-top:0}
input,select{
  width:100%;padding:11px 12px;font-size:16px;font-family:inherit;color:var(--ink);
  border:1px solid #c6ccd4;border-radius:9px;background:var(--card);min-height:44px;
}
input:focus,select:focus,button:focus-visible{outline:2px solid var(--blue);outline-offset:1px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:10px}

/* 设备列表项：整块可点，触区远大于 44px */
.item{
  display:block;width:100%;text-align:left;background:var(--card);color:inherit;
  border:1px solid var(--line);border-radius:12px;padding:13px 14px;margin:0 0 10px;
  font:inherit;min-height:44px;
}
.item .top{display:flex;gap:10px;align-items:flex-start;justify-content:space-between}
.item .name{font-weight:600;font-size:15px;flex:1 1 auto}
.item .kv{margin-top:9px}
.item .more{font-size:13px;color:var(--blue);margin-top:9px}

.banner{border-radius:10px;padding:10px 12px;font-size:14px;margin:0 0 12px;border:1px solid}
.banner.info{background:var(--blue-bg);border-color:#c3d4f5;color:#123b8f}
.banner.warn{background:var(--warn-bg);border-color:#e7cfa4;color:var(--warn)}
.banner.bad{background:var(--bad-bg);border-color:#eebfbf;color:var(--bad)}
.banner .row{margin-top:8px}

.empty{text-align:center;color:var(--muted);font-size:14px;padding:22px 8px}
.empty strong{display:block;color:var(--ink);font-size:15px;margin-bottom:6px;font-weight:600}

details{border-top:1px solid var(--line2);margin-top:12px;padding-top:8px}
details.boxed{border:1px solid var(--line);border-radius:10px;padding:0;margin-top:12px}
details.boxed>summary{padding:11px 12px}
details.boxed>.body{padding:0 12px 12px}
summary{cursor:pointer;font-size:14px;color:var(--blue);min-height:36px;display:flex;align-items:center;gap:6px}
summary::marker{color:var(--muted)}

.logline{border-bottom:1px solid var(--line2);padding:9px 0}
.logline:last-child{border-bottom:0}
.logline .meta{display:flex;gap:8px;align-items:center;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-bottom:4px}
.logline pre{
  margin:0;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px;
  line-height:1.5;white-space:pre-wrap;overflow-wrap:anywhere;
}
.logline pre.clamp{display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden;max-height:5.6em}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin-top:6px}
.chip{
  min-height:36px;padding:0 12px;font-size:13px;border-radius:999px;
  border:1px solid var(--line);background:var(--card);color:var(--muted);cursor:pointer;font-family:inherit;
}
.chip[aria-pressed="true"]{border-color:var(--blue);background:var(--blue-bg);color:var(--blue);font-weight:600}

/* 更新状态的三级取证：请求成功 / 设备已回执 / 设备实际执行 */
.evi{list-style:none;margin:8px 0 0;padding:0}
.evi li{display:grid;grid-template-columns:1.6em 6.2em 1fr;gap:6px 8px;font-size:13.5px;padding:5px 0;align-items:start}
.evi .idx{color:var(--muted)}
.evi .lbl{color:var(--muted)}
.cmdbox{border:1px solid var(--line);border-radius:10px;padding:11px 12px;margin-top:10px}
.cmdbox h3{font-size:14px;margin:0 0 4px}

nav.tabs{
  position:fixed;left:0;right:0;bottom:0;z-index:6;display:flex;
  background:var(--card);border-top:1px solid var(--line);
  padding-bottom:env(safe-area-inset-bottom);
}
nav.tabs button{
  flex:1 1 0;min-height:56px;border:0;border-radius:0;background:transparent;
  color:var(--muted);font-size:13px;padding:0 4px;
}
nav.tabs button[aria-current="page"]{color:var(--blue);font-weight:600;box-shadow:inset 0 2px 0 var(--blue)}

.backbar{display:flex;align-items:center;gap:10px;margin:0 0 12px}
.skel{background:#e9edf1;border-radius:8px;height:14px;margin:8px 0}
@media (min-width:600px){
  .kv{grid-template-columns:7.5em 1fr}
  main{padding:16px;padding-bottom:calc(80px + env(safe-area-inset-bottom))}
}
</style>
</head>
<body>

<header>
  <h1>钢琴提示灯 · 设备管理</h1>
  <span id="who" class="pill mute" hidden>未登录</span>
  <button id="logoutBtn" class="ghost small" hidden>退出</button>
</header>

<main>
  <div id="banner" aria-live="polite"></div>

  <!-- ── 登录 ───────────────────────────────────────────── -->
  <section id="view-login" class="card">
    <h2>登录</h2>
    <label class="first" for="u">用户名</label>
    <input id="u" autocomplete="username" autocapitalize="off" autocorrect="off" spellcheck="false">
    <label for="p">口令</label>
    <input id="p" type="password" autocomplete="current-password">
    <p class="row" style="margin:14px 0 0"><button id="loginBtn">登录</button></p>
    <p id="loginMsg" class="note"></p>
    <p class="note">管理入口当前只对回环开放。口令连续错误会触发退避，稍等再试即可，不要反复重试。</p>
  </section>

  <!-- ── 设备总览 ───────────────────────────────────────── -->
  <section id="view-devices" hidden>
    <div id="devList"></div>
    <p class="note" id="devFoot"></p>
  </section>

  <!-- ── 设备详情 ───────────────────────────────────────── -->
  <section id="view-detail" hidden>
    <div class="backbar"><button id="backBtn" class="ghost small">← 返回设备列表</button></div>
    <div id="detailBody"></div>
  </section>

  <!-- ── 日志 ───────────────────────────────────────────── -->
  <section id="view-logs" hidden>
    <div class="card">
      <h2>设备日志<span class="sub">脱敏后由设备上报</span></h2>
      <label class="first" for="logDev">设备</label>
      <select id="logDev"></select>
      <div class="grid2">
        <div>
          <label for="logLimit">拉取条数</label>
          <select id="logLimit">
            <option value="50">最近 50 条</option>
            <option value="100" selected>最近 100 条</option>
            <option value="200">最近 200 条</option>
            <option value="500">最近 500 条（上限）</option>
          </select>
        </div>
        <div>
          <label for="logKey">关键词</label>
          <input id="logKey" placeholder="在已拉取的内容里筛选" autocapitalize="off" spellcheck="false">
        </div>
      </div>
      <label for="lvlAll">级别</label>
      <div class="chips" id="lvlChips">
        <button type="button" class="chip" id="lvlAll" data-lvl="all" aria-pressed="true">全部</button>
        <button type="button" class="chip" data-lvl="E" aria-pressed="false">错误</button>
        <button type="button" class="chip" data-lvl="W" aria-pressed="false">警告</button>
        <button type="button" class="chip" data-lvl="I" aria-pressed="false">信息</button>
        <button type="button" class="chip" data-lvl="other" aria-pressed="false">其它</button>
      </div>
      <p class="row" style="margin:14px 0 0"><button id="logBtn">拉取日志</button></p>
      <p class="note" id="logHint"></p>
    </div>
    <div class="card">
      <h2>日志内容<span class="sub" id="logCount"></span></h2>
      <div id="logList"></div>
    </div>
    <p class="note">级别按 ESP-IDF 前缀（如 <span class="mono">W (12345) TAG:</span>）识别；识别不出的归到"其它"，不猜测。
      日志内容由设备侧限定：只含版本、堆、任务状态、uptime、复位与 OTA 错误、粗略网络状态，
      不含 SSID、口令、令牌或签名私钥。</p>
  </section>

  <!-- ── 版本与命令 ─────────────────────────────────────── -->
  <section id="view-releases" hidden>
    <div class="card">
      <h2>固件版本<span class="sub">最近 20 条</span></h2>
      <div id="relList"></div>
      <p class="note">候选版本设备取不到。登记、批准、撤销都是人工接口动作，本页只读，不提供按钮。</p>
    </div>
    <div class="card">
      <h2>命令队列<span class="sub">最近 20 条</span></h2>
      <div id="cmdList"></div>
      <p class="note">"已入队"只代表服务器受理，"设备已接受"只代表设备回执过。
        接口没有命令下发与回执时刻，任何一次心跳都无法对应到具体某条命令，所以本页不给"执行成功"的结论。</p>
    </div>
    <details class="boxed">
      <summary>OTA 尝试序列与恢复须知（重要）</summary>
      <div class="body">
        <p class="note first">OTA_ATTEMPT_CONSUMED：完整下载后的验签、选槽失败或断电也可能消耗序列；即使尚未试运行，
          恢复仍须人工签发更高序列且不降低 epoch 的授权，不能重复推送同一授权。物理故障回滚不受此门禁影响。</p>
      </div>
    </details>
  </section>
</main>

<nav class="tabs" id="tabs" hidden>
  <button data-view="devices" aria-current="page">设备</button>
  <button data-view="logs">日志</button>
  <button data-view="releases">版本</button>
</nav>

<script>
"use strict";

// ── 全局状态 ────────────────────────────────────────────────
// csrf 只在内存里；刷新页面即失效，需要重新登录。绝不写 localStorage/sessionStorage。
var csrf = null;

var S = {
  loggedIn: false,
  // 会话代号。注销、401、重新登录都会 +1；每个请求带走当时的代号，
  // 回调先比对，对不上就整个丢弃。否则退出后落地的旧响应会把数据填回来。
  gen: 0,
  view: "devices",
  detailId: null,
  overview: null,        // 最近一次成功的 /admin/overview 原样返回
  syncedAt: null,        // 本机 Date.now()，只用来显示绝对时刻
  syncedMono: null,      // 单调时钟，用来算数据有多旧（不受本机校时回拨影响）
  serverTime: null,      // 服务器 unix 秒，绝对时间以它为准
  skewSec: 0,
  meta: {},              // device_id -> {board, created_at}（来自 /admin/devices）
  metaAt: null,
  loading: false,
  failCount: 0,
  autoStopped: false,
  lastError: "",
  logs: { device: "", limit: 100, keyword: "", level: "all",
          rows: null, at: null, loading: false, error: "", forDevice: "" }
};

var REFRESH_MS = 15000;             // 前台常规刷新间隔
var BACKOFF_MS = [3000, 8000, 20000, 45000];
var MAX_FAILS = BACKOFF_MS.length;  // 连续失败上限，超过就停自动重试，交给用户手动
var STALE_MS = 45000;               // 超过 3 个刷新周期没同步上就提示数据可能过期
var ONLINE_WINDOW_S = 300;          // 与服务端注释一致：5 分钟无心跳即按离线显示
var REQ_TIMEOUT_MS = 12000;
var CLAMP_CHARS = 180;              // 超过这个长度的日志行默认折叠

// 全页只有这两个计时器，都在一处创建与清理，杜绝重复定时器
var refreshTimer = null;
var clockTimer = null;
var inflight = false;               // 总览请求在途标志，防止并发堆积

// ── 小工具 ──────────────────────────────────────────────────
function $(id) { return document.getElementById(id); }

function el(tag, cls, text) {
  var n = document.createElement(tag);
  if (cls) { n.className = cls; }
  if (text !== undefined && text !== null) { n.textContent = String(text); }
  return n;
}

function clear(node) { while (node.firstChild) { node.removeChild(node.firstChild); } }

function kv(dl, label, value, cls) {
  dl.appendChild(el("dt", null, label));
  var dd = el("dd", cls || null);
  if (value === null || value === undefined || value === "") {
    dd.appendChild(el("span", "gap", "接口未提供"));
  } else if (typeof value === "object" && value.nodeType) {
    dd.appendChild(value);
  } else {
    dd.textContent = String(value);
  }
  dl.appendChild(dd);
  return dd;
}

function pill(cls, text) { return el("span", "pill " + cls, text); }

// 区分两种"没有值"：接口压根没返回这个字段，和设备还没上报过。混为一谈会让人误判。
function unreported(text) { return el("span", "gap", text || "设备未上报"); }

function pad(n) { return (n < 10 ? "0" : "") + n; }

function fmtClock(unixSec) {
  if (!unixSec) { return null; }
  var d = new Date(unixSec * 1000);
  return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()) +
         " " + pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds());
}

function fmtAge(sec) {
  if (sec === null || sec === undefined) { return "从未上报"; }
  if (sec < 0) { sec = 0; }
  if (sec < 60) { return Math.floor(sec) + " 秒前"; }
  if (sec < 3600) { return Math.floor(sec / 60) + " 分钟前"; }
  if (sec < 86400) { return Math.floor(sec / 3600) + " 小时前"; }
  return Math.floor(sec / 86400) + " 天前";
}

function fmtBytes(n) {
  if (n === null || n === undefined || n === "") { return null; }
  var v = Number(n);
  if (!isFinite(v)) { return null; }
  if (v < 1024) { return v + " 字节"; }
  var unit = v < 1048576 ? "KiB" : "MiB";
  var div = v < 1048576 ? 1024 : 1048576;
  return (v / div).toFixed(v < 1048576 ? 0 : 2) + " " + unit + "（" + v + " 字节）";
}

// 数据自采集以来又过了多久。展示的"多久之前"必须把这段算进去，
// 否则手机放兜里十分钟回来还会看到"5 秒前"这种谎话。
// 用单调时钟量：本机校时回拨会把 Date.now 的差算成 0，那正好会让离线设备变回在线，
// 是最不能出错的方向。
function nowMono() {
  return (typeof performance !== "undefined" && performance.now) ? performance.now() : Date.now();
}
function driftSec() {
  if (S.syncedMono === null || S.syncedMono === undefined) { return 0; }
  return Math.max(0, Math.round((nowMono() - S.syncedMono) / 1000));
}
function isStale() {
  return S.syncedMono !== null && S.syncedMono !== undefined
         && (nowMono() - S.syncedMono) > STALE_MS;
}

// 服务端算的"距上次心跳多少秒" + 数据本身放了多久。
// 首次渲染和每次重绘都必须走它，只在 5 秒 tick 里补漂移会让重绘瞬间闪回"在线"。
function agedAge(base) {
  return (base === null || base === undefined) ? null : base + driftSec();
}

// ── 接口访问 ────────────────────────────────────────────────
// status: HTTP 状态码；0 = 网络失败或超时；-1 = 被我们自己取消（注销时），不算失败。
function ApiError(status, message) { this.status = status; this.message = message; }
ApiError.prototype = Object.create(Error.prototype);
ApiError.prototype.constructor = ApiError;
var ERR_CANCELLED = -1;

// 在途请求的 AbortController。注销时要能把它们一次性掐掉，
// 不能只把 inflight 标志改回 false 就当没事。
var liveAborts = [];        // [{ctl, tag}]

function abortAllRequests() {
  var list = liveAborts.splice(0, liveAborts.length);
  list.forEach(function (e) { try { e.ctl.abort(); } catch (x) { /* 已结束的忽略 */ } });
}

// 只掐某一类在途请求（目前只有日志用到）。就地 splice，不换数组引用，
// 免得 api() 里的 cleanup 找不到自己那一条。
function abortByTag(tag) {
  for (var i = liveAborts.length - 1; i >= 0; i--) {
    if (liveAborts[i].tag === tag) {
      var e = liveAborts.splice(i, 1)[0];
      try { e.ctl.abort(); } catch (x) { /* 已结束的忽略 */ }
    }
  }
}

function httpErrorText(status) {
  return status === 401 ? "登录已失效"
       : status === 403 ? "没有权限或来源校验失败"
       : status === 429 ? "请求过于频繁，服务端已退避"
       : status === 503 ? "服务未就绪"
       : "服务器返回 HTTP " + status;
}

function api(path, opts) {
  opts = opts || {};
  var tag = opts.tag || "";     // 只给 abortByTag 用，不能进 fetch 的 init
  delete opts.tag;
  opts.credentials = "same-origin";
  opts.headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
  if (csrf && opts.method && opts.method !== "GET") { opts.headers["X-CSRF-Token"] = csrf; }

  var limit = REQ_TIMEOUT_MS;
  var timeoutMsg = "请求超时（" + (limit / 1000) + " 秒无响应）";
  var ctl = (typeof AbortController !== "undefined") ? new AbortController() : null;
  var timer = null;
  var timedOut = false;
  if (ctl) {
    opts.signal = ctl.signal;
    liveAborts.push({ ctl: ctl, tag: tag });
  }

  function cleanup() {
    if (timer !== null) { clearTimeout(timer); timer = null; }
    for (var i = 0; i < liveAborts.length; i++) {
      if (liveAborts[i].ctl === ctl) { liveAborts.splice(i, 1); break; }
    }
  }

  // 超时必须盖住整条链，包括读 body。只掐 headers 的话，
  // 服务器把头发回来、正文却卡住，这个请求会一直占着 inflight 把后续刷新全堵死。
  var chain = fetch(path, opts).then(function (res) {
    if (!res.ok) { throw new ApiError(res.status, httpErrorText(res.status)); }
    return res.json().then(null, function (e) {
      if (timedOut) { throw new ApiError(0, timeoutMsg); }
      if (e && e.name === "AbortError") { throw new ApiError(ERR_CANCELLED, "请求已取消"); }
      throw new ApiError(0, "响应内容无法解析");
    });
  });
  chain.catch(function () { /* 竞速输了以后原链可能再落地，吞掉避免 unhandledrejection */ });

  var deadline = new Promise(function (_, reject) {
    timer = setTimeout(function () {
      timedOut = true;
      if (ctl) { try { ctl.abort(); } catch (e) { /* 忽略 */ } }
      // 即使 body 的 promise 根本不理会 abort，这里也必须让调用方拿到失败。
      reject(new ApiError(0, timeoutMsg));
    }, limit);
  });

  return Promise.race([chain, deadline]).then(function (data) {
    cleanup();
    return data;
  }, function (err) {
    cleanup();
    if (err instanceof ApiError) { throw err; }
    if (timedOut) { throw new ApiError(0, timeoutMsg); }
    if (err && err.name === "AbortError") { throw new ApiError(ERR_CANCELLED, "请求已取消"); }
    throw new ApiError(0, "网络不可达");
  });
}

// ── 计时器：全页只此一处开关 ────────────────────────────────
function stopTimers() {
  if (refreshTimer !== null) { clearTimeout(refreshTimer); refreshTimer = null; }
  if (clockTimer !== null) { clearInterval(clockTimer); clockTimer = null; }
}

function scheduleRefresh(ms) {
  if (refreshTimer !== null) { clearTimeout(refreshTimer); refreshTimer = null; }
  if (!S.loggedIn || document.hidden) { return; }
  refreshTimer = setTimeout(function () { refreshTimer = null; sync(false); }, ms);
}

function startTimers() {
  stopTimers();
  if (!S.loggedIn || document.hidden) { return; }
  clockTimer = setInterval(tickClocks, 5000);
  scheduleRefresh(REFRESH_MS);
}

// ── 同步 ────────────────────────────────────────────────────
function sync(manual) {
  if (!S.loggedIn) { return Promise.resolve(); }
  if (inflight) { return Promise.resolve(); }   // 已有请求在途就不再叠一个
  var gen = S.gen;                              // 这次同步属于哪个会话
  inflight = true;
  S.loading = true;
  if (manual) { S.autoStopped = false; S.failCount = 0; }
  renderBanner();

  var needMeta = manual || S.metaAt === null || (Date.now() - S.metaAt) > 300000;

  return api("/admin/overview").then(function (data) {
    if (gen !== S.gen) { throw new ApiError(ERR_CANCELLED, "会话已变更"); }
    S.overview = data;
    S.syncedAt = Date.now();
    S.syncedMono = nowMono();
    S.serverTime = data.server_time || null;
    S.skewSec = S.serverTime ? Math.round(Date.now() / 1000 - S.serverTime) : 0;
    S.failCount = 0;
    S.autoStopped = false;
    S.lastError = "";
    // 板型与登记时间只有 /admin/devices 有。它普通失败不影响主视图，保留上一次结果；
    // 但 401 是会话问题，必须和主接口一样走失效路径，不能被兜底吞掉。
    if (!needMeta) { return null; }
    return api("/admin/devices").then(function (rows) {
      if (gen !== S.gen) { return null; }
      var m = {};
      (rows || []).forEach(function (r) { m[r.device_id] = { board: r.board, created_at: r.created_at }; });
      S.meta = m;
      S.metaAt = Date.now();
      return null;
    }, function (err) {
      if (err && (err.status === 401 || err.status === 403)) { throw err; }
      return null;
    });
  }).then(function () {
    // 先判代号再动状态：inflight / S.loading 是"当前这一代"的去重标志，
    // 上一代的迟到回调没有所有权。注销时 sessionLost 已经把旧状态清干净了，
    // 旧回调再去清一次，清掉的就是新会话那个还没结束的请求。
    if (gen !== S.gen) { return; }
    inflight = false; S.loading = false;
    render();
    scheduleRefresh(REFRESH_MS);
  }, function (err) {
    if (gen !== S.gen) { return; }
    inflight = false; S.loading = false;
    if (err && err.status === ERR_CANCELLED) { return; }
    if (err && (err.status === 401 || err.status === 403)) {
      sessionLost(err.status === 401 ? "登录已失效，请重新登录。" : "没有权限或来源校验失败，请重新登录。");
      return;
    }
    S.failCount += 1;
    S.lastError = (err && err.message) || "未知错误";
    if (S.failCount >= MAX_FAILS) {
      S.autoStopped = true;                      // 重试有上限，不无限刷接口
      if (refreshTimer !== null) { clearTimeout(refreshTimer); refreshTimer = null; }
    } else {
      scheduleRefresh(BACKOFF_MS[S.failCount - 1]);
    }
    render();
  });
}

// 会话结束（主动退出 / 401 / 403）。三件事缺一不可：
// 掐掉在途请求、换掉会话代号让迟到的响应回填不进来、把已经画出来的设备数据从 DOM 里清干净。
// 只隐藏视图是不够的：hidden 元素里的设备 ID 依然留在文档里。
function clearRenderedData() {
  ["devList", "detailBody", "logList", "relList", "cmdList",
   "devFoot", "logCount", "logHint", "banner"].forEach(function (id) {
    var node = $(id);
    if (node) { clear(node); }
  });
  var sel = $("logDev");
  if (sel) { clear(sel); sel.dataset.sig = ""; sel.disabled = true; }
  var key = $("logKey");
  if (key) { key.value = ""; }
  clocks = [];
  bannerSig = "";
}

function sessionLost(msg) {
  stopTimers();
  abortAllRequests();
  S.gen += 1;                                   // 之前发出去的请求从此都作废
  inflight = false;
  csrf = null;
  S.loggedIn = false;
  S.overview = null; S.syncedAt = null; S.syncedMono = null; S.serverTime = null; S.skewSec = 0;
  S.meta = {}; S.metaAt = null;
  S.view = "devices"; S.detailId = null;
  logsSeq += 1;                                 // 在途日志请求一并作废
  S.logs.rows = null; S.logs.at = null; S.logs.error = "";
  S.logs.loading = false; S.logs.device = ""; S.logs.forDevice = ""; S.logs.keyword = "";
  S.failCount = 0; S.autoStopped = false; S.lastError = ""; S.loading = false;
  clearRenderedData();
  $("p").value = "";
  $("loginMsg").textContent = msg || "";
  render();
}

// ── 顶部提示条 ──────────────────────────────────────────────
var bannerSig = "";

function renderBanner() {
  var box = $("banner");
  if (!S.loggedIn) { clear(box); bannerSig = ""; return; }

  var kind = "", sig = "";
  if (S.autoStopped) { kind = "stopped"; }
  else if (S.failCount > 0) { kind = "failing"; }
  else if (S.overview === null) { kind = "loading"; }
  else if (isStale()) { kind = "stale"; }
  else if (Math.abs(S.skewSec) > 120) { kind = "skew"; }

  sig = kind + "|" + S.failCount + "|" + S.lastError + "|" + (S.loading ? "1" : "0");
  if (kind === "stale") { sig = "stale"; }   // 陈旧提示里的时间单独刷新，不重建 DOM

  if (sig !== bannerSig) {
    bannerSig = sig;
    clear(box);
    if (kind === "") { return; }

    var b = el("div", "banner " + (kind === "stopped" || kind === "failing" ? "bad"
                                 : (kind === "stale" || kind === "skew" ? "warn" : "info")));
    if (kind === "loading") {
      b.appendChild(el("div", null, "正在读取服务器数据…"));
    } else if (kind === "failing") {
      b.appendChild(el("div", null, "同步失败：" + S.lastError));
      b.appendChild(el("div", null, "显示的是上一次成功取到的数据，可能已经过期。正在自动重试（第 "
        + S.failCount + " 次，最多 " + MAX_FAILS + " 次）。"));
    } else if (kind === "stopped") {
      b.appendChild(el("div", null, "连续 " + MAX_FAILS + " 次同步失败：" + S.lastError));
      b.appendChild(el("div", null, "已停止自动重试，避免无限刷接口。下面的数据是上一次成功取到的，不代表当前状态。"));
      var row = el("div", "row");
      var btn = el("button", "small", "立即重试");
      btn.addEventListener("click", function () { sync(true); });
      row.appendChild(btn);
      b.appendChild(row);
    } else if (kind === "stale") {
      var t = el("div", null, "");
      t.id = "staleText";
      b.appendChild(t);
    } else if (kind === "skew") {
      b.appendChild(el("div", null, "本机时钟与服务器相差约 " + Math.abs(S.skewSec)
        + " 秒，页面里的绝对时间按本机时区显示，以服务器时间为准。"));
    }
    box.appendChild(b);
  }
  if (kind === "stale") {
    var st = $("staleText");
    if (st) { st.textContent = "数据同步于 " + fmtAge(driftSec()) + "，可能已经过期，正在等待下一次同步。"; }
  }
}

// 只改文本，不重建 DOM：切后台回来、断网期间也不会让"多久之前"停在旧值上撒谎。
var clocks = [];
function bindClock(node, base, kind, extra) { clocks.push({ n: node, b: base, k: kind, x: extra }); }

function tickClocks() {
  var drift = driftSec();
  for (var i = 0; i < clocks.length; i++) {
    var c = clocks[i];
    var aged = (c.b === null || c.b === undefined) ? null : c.b + drift;
    if (c.k === "age") { c.n.textContent = fmtAge(aged); }
    else if (c.k === "pill") { applyStatePill(c.n, c.x, aged); }
    else if (c.k === "sync") { c.n.textContent = "数据同步于 " + fmtAge(drift); }
  }
  renderBanner();
}

// 在线判定沿用服务端语义：只由最后心跳时间推出，且把本地陈旧时间算进去。
// 宁可把在线判成离线，也不让一个绿灯说谎。
function applyStatePill(node, enabled, agedSec) {
  var online = agedSec !== null && agedSec !== undefined && agedSec < ONLINE_WINDOW_S;
  var cls, txt;
  if (!enabled) { cls = "bad"; txt = "⊘ 已停用"; }
  else if (online) { cls = "ok"; txt = "● 在线"; }
  else { cls = "warn"; txt = "○ 离线"; }
  node.className = "pill " + cls;
  node.textContent = txt;
}

// ── 视图切换 ────────────────────────────────────────────────
var VIEWS = ["login", "devices", "detail", "logs", "releases"];

function showView(name) {
  VIEWS.forEach(function (v) { $("view-" + v).hidden = (v !== name); });
  var tabName = (name === "detail") ? "devices" : name;
  Array.prototype.forEach.call($("tabs").querySelectorAll("button"), function (b) {
    if (b.dataset.view === tabName) { b.setAttribute("aria-current", "page"); }
    else { b.removeAttribute("aria-current"); }
  });
}

function go(view, deviceId) {
  S.view = view;
  if (view === "detail") { S.detailId = deviceId || null; }
  render();
  window.scrollTo(0, 0);
}

// ── 渲染 ────────────────────────────────────────────────────
function render() {
  clocks = [];
  $("who").hidden = !S.loggedIn;
  $("logoutBtn").hidden = !S.loggedIn;
  $("tabs").hidden = !S.loggedIn;

  if (!S.loggedIn) { showView("login"); renderBanner(); return; }

  renderBanner();
  showView(S.view);
  if (S.view === "devices") { renderDevices(); }
  else if (S.view === "detail") { renderDetail(); }
  else if (S.view === "logs") { renderLogs(); }
  else if (S.view === "releases") { renderReleases(); }
  // 结构性兜底：任何一次重绘结束时都把陈旧漂移重算一遍，
  // 避免以后新增视图时又漏掉某处、让在线徽标闪回绿灯。
  tickClocks();
}

function loadingBlock(text) {
  var box = el("div", "card");
  box.appendChild(el("div", "skel"));
  box.appendChild(el("div", "skel"));
  box.appendChild(el("p", "note", text));
  return box;
}

function emptyBlock(title, hint) {
  var box = el("div", "empty");
  box.appendChild(el("strong", null, title));
  if (hint) { box.appendChild(el("div", null, hint)); }
  return box;
}

function devicesOf() { return (S.overview && S.overview.devices) || []; }
function releasesOf() { return (S.overview && S.overview.releases) || []; }
function commandsOf() { return (S.overview && S.overview.commands) || []; }

function otaText(v) {
  if (v === null || v === undefined || v === "") { return null; }
  var n = Number(v);
  if (n === 0) { return "NEW · 新写入，尚未试运行"; }
  if (n === 1) { return "PENDING_VERIFY · 试运行中，尚未确认"; }
  if (n === 2) { return "VALID · 已确认可用"; }
  if (n === 3) { return "INVALID · 已标记不可用"; }
  if (n === 4) { return "ABORTED · 已中止"; }
  if (n === -1 || n === 4294967295) { return "UNDEFINED · 设备未能读出本槽状态"; }
  return "未知取值 " + v;
}

var CMD_TEXT = { status: "上报状态", set_log_level: "设置日志级别", apply_update: "应用更新", reboot: "重启" };
var REL_TEXT = { candidate: "候选", approved: "已批准", revoked: "已撤销" };

// ── 设备总览 ────────────────────────────────────────────────
function renderDevices() {
  var list = $("devList");
  clear(list);

  if (S.overview === null) {
    list.appendChild(loadingBlock(S.failCount > 0 ? "首次加载失败，正在按退避重试。" : "正在加载设备列表…"));
    $("devFoot").textContent = "";
    return;
  }

  var devs = devicesOf();
  if (!devs.length) {
    var box = el("div", "card");
    box.appendChild(emptyBlock("还没有登记任何设备",
      "设备需要先经管理接口登记并把密钥写进设备。本页只读，不提供登记入口，也不会凭空造一台设备出来。"));
    list.appendChild(box);
  } else {
    devs.forEach(function (d) {
      var item = el("div", "item");

      var top = el("div", "top");
      top.appendChild(el("span", "name", d.device_id));
      var p = pill("mute", "");
      applyStatePill(p, d.enabled, agedAge(d.seconds_since_seen));
      bindClock(p, d.seconds_since_seen, "pill", d.enabled);
      top.appendChild(p);
      item.appendChild(top);

      var dl = el("dl", "kv");
      var ageDd = kv(dl, "最后心跳", fmtAge(agedAge(d.seconds_since_seen)));
      bindClock(ageDd, d.seconds_since_seen, "age");
      kv(dl, "固件", d.app_version || unreported());
      kv(dl, "启动槽", d.slot || unreported());
      kv(dl, "OTA 状态", otaText(d.ota_state) || unreported());
      item.appendChild(dl);

      // 整块可点是为了触区，但真正的控件是这颗按钮：键盘和读屏都能用到它。
      var open = el("button", "ghost small", "查看详情 ›");
      open.style.marginTop = "10px";
      item.appendChild(open);
      item.addEventListener("click", function () { go("detail", d.device_id); });
      list.appendChild(item);
    });
  }

  var foot = $("devFoot");
  clear(foot);
  foot.appendChild(el("span", null, "共 " + devs.length + " 台设备。状态只由最后心跳时间推出："
    + "超过 " + (ONLINE_WINDOW_S / 60) + " 分钟无心跳即显示离线，不保留会说谎的在线标记。"));
  foot.appendChild(document.createElement("br"));
  var syncSpan = el("span", null, "数据同步于 " + fmtAge(driftSec()));
  bindClock(syncSpan, 0, "sync");
  foot.appendChild(syncSpan);
  if (S.serverTime) { foot.appendChild(el("span", null, "，服务器时间 " + fmtClock(S.serverTime))); }
}

// ── 设备详情 ────────────────────────────────────────────────
function renderDetail() {
  var body = $("detailBody");
  clear(body);

  var d = null;
  devicesOf().forEach(function (x) { if (x.device_id === S.detailId) { d = x; } });

  if (!d) {
    var miss = el("div", "card");
    miss.appendChild(emptyBlock("找不到这台设备",
      "它可能已从登记列表中移除，或者总览数据还没同步回来。"));
    body.appendChild(miss);
    return;
  }

  var meta = S.meta[d.device_id] || {};

  // 运行状态
  var c1 = el("div", "card");
  var h1 = el("h2", null, "");
  h1.appendChild(el("span", null, d.device_id));
  c1.appendChild(h1);
  var st = pill("mute", "");
  applyStatePill(st, d.enabled, agedAge(d.seconds_since_seen));
  bindClock(st, d.seconds_since_seen, "pill", d.enabled);
  c1.appendChild(st);

  var dl1 = el("dl", "kv");
  dl1.style.marginTop = "10px";
  var ageDd = kv(dl1, "最后心跳", fmtAge(agedAge(d.seconds_since_seen)));
  bindClock(ageDd, d.seconds_since_seen, "age");
  kv(dl1, "心跳时刻", d.last_seen ? fmtClock(d.last_seen) : unreported("从未上报"));
  kv(dl1, "固件版本", d.app_version || unreported(), "mono");
  kv(dl1, "启动槽", d.slot || unreported(), "mono");
  kv(dl1, "OTA 状态", otaText(d.ota_state) || unreported());
  kv(dl1, "板型", meta.board || unreported("暂未取到"), "mono");
  kv(dl1, "登记时间", meta.created_at ? fmtClock(meta.created_at) : unreported("暂未取到"));
  c1.appendChild(dl1);
  if (!d.enabled) {
    c1.appendChild(el("p", "note", "该设备已停用：全部令牌已撤销，它拿不到新令牌，也取不到固件。"));
  }
  body.appendChild(c1);

  body.appendChild(renderUpdateCard(d));
  body.appendChild(renderWifiCard(d));

  // 高级信息：低频工程参数，默认折叠
  var c3 = el("div", "card");
  c3.appendChild(el("h2", null, "诊断"));
  var det = el("details");
  det.appendChild(el("summary", null, "高级信息（内存、射频、日志缓冲）"));
  var dl3 = el("dl", "kv");
  dl3.style.marginTop = "8px";
  kv(dl3, "内部可用堆", d.heap_internal_free ? fmtBytes(d.heap_internal_free) : null);
  kv(dl3, "最大连续块", d.heap_largest_block ? fmtBytes(d.heap_largest_block) : null);
  kv(dl3, "Flash", d.flash_bytes ? fmtBytes(d.flash_bytes) : null);
  kv(dl3, "PSRAM", (d.psram_bytes === null || d.psram_bytes === undefined) ? null
      : (Number(d.psram_bytes) === 0 ? "0 字节（未启用或无 PSRAM）" : fmtBytes(d.psram_bytes)));
  kv(dl3, "Wi-Fi RSSI", (d.wifi_rssi === null || d.wifi_rssi === undefined || d.wifi_rssi === 0)
      ? null : d.wifi_rssi + " dBm");
  kv(dl3, "断连次数", (d.wifi_disconnects === null || d.wifi_disconnects === undefined)
      ? null : d.wifi_disconnects + " 次");
  kv(dl3, "日志丢弃", (d.log_dropped === null || d.log_dropped === undefined)
      ? null : d.log_dropped + " 行（设备缓冲满时覆盖最旧的）");
  // 质检通道的健康。和上面的 RSSI、断连次数一起看：链路没断而请求在超时，
  // 多半是信号弱而不是代码坏了。缺字段显示 —，不显示 0。
  kv(dl3, "质检同步失败", (d.quality_sync_fail_total === null || d.quality_sync_fail_total === undefined)
      ? null
      : d.quality_sync_fail_total + " 次（本次上电累计）"
        + (d.quality_sync_fail ? "；当前连着失败 " + d.quality_sync_fail + " 次，最后 status="
                                 + d.quality_sync_status : "；当前正常"));
  det.appendChild(dl3);
  det.appendChild(el("p", "note",
    "复位原因、uptime、IDF 版本、芯片型号与历史最低堆由设备心跳上报，但 /admin/overview 当前没有把这些字段返回，"
    + "所以这里不显示，也不从别处推算。"));
  c3.appendChild(det);

  var row = el("p", "row");
  row.style.marginTop = "12px";
  var logBtn = el("button", "ghost", "查看该设备日志");
  logBtn.addEventListener("click", function () {
    S.logs.device = d.device_id;
    go("logs");
    loadLogs();
  });
  row.appendChild(logBtn);
  c3.appendChild(row);
  body.appendChild(c3);
}

// 更新状态：三级取证。任何一级没有证据就写"未确认"，绝不因为下发成功就说升级完成。
var WIFI_RESULT_TEXT = ["没有试切记录", "试切中，等待设备确认", "已确认", "已回退"];

// 两组 Wi-Fi 配置的只读状态。本页一贯不提供任何下发入口，
// 保存备用和试切走受鉴权的管理接口（tools/piano_wifi.py），口令不进浏览器。
function renderWifiCard(d) {
  var card = el("div", "card");
  card.appendChild(el("h2", null, "Wi-Fi 两组配置"));

  var w = d.wifi_slots;
  if (!w) {
    card.appendChild(el("p", "note",
      "这台设备还没上报两槽状态。0.1.18 之前的固件没有这个能力，升级后才会出现。"));
    return card;
  }

  var dl = el("dl", "kv");
  kv(dl, "槽1 SSID", w.ssid1 || unreported("未登记"), "mono");
  kv(dl, "槽2 SSID", w.ssid2 || unreported("未登记"), "mono");
  kv(dl, "首选", w.preferred ? ("槽" + w.preferred) : unreported());
  kv(dl, "已确认可用", w.confirmed ? ("槽" + w.confirmed) : unreported("还没有确认过"));
  kv(dl, "正在试切", w.pending ? ("槽" + w.pending) : "无");
  kv(dl, "当前连接", w.active ? ("槽" + w.active) : unreported());
  kv(dl, "最近试切结果", WIFI_RESULT_TEXT[w.last_result] || "未知");
  card.appendChild(dl);
  card.appendChild(el("p", "note",
    "设备只上报槽位、SSID 和状态，从不上报口令。试切时设备拿到 IP 还不算成功，"
    + "必须重新联系上服务器才确认为首选，否则到期自动回到原来能用的那一组。"));
  return card;
}

function renderUpdateCard(d) {
  var card = el("div", "card");
  card.appendChild(el("h2", null, "更新状态"));

  var rels = releasesOf();
  var latest = null;
  rels.forEach(function (r) {
    if (r.state !== "approved") { return; }
    if (S.meta[d.device_id] && S.meta[d.device_id].board && r.board !== S.meta[d.device_id].board) { return; }
    if (latest === null || (r.approved_at || 0) > (latest.approved_at || 0)) { latest = r; }
  });

  var dl = el("dl", "kv");
  // "接口未提供"是接口缺字段；设备没上报过版本、服务器没有已批准版本，都是另外两回事。
  kv(dl, "当前运行", d.app_version || unreported(), "mono");
  kv(dl, "最新批准", latest ? latest.version : unreported("服务器上没有已批准版本"), "mono");
  var verdict;
  if (!latest) { verdict = "服务器上还没有已批准的版本，设备取不到任何固件。"; }
  else if (!d.app_version) { verdict = "设备还没上报过版本号，无法比对。"; }
  else if (d.app_version === latest.version) { verdict = "心跳上报的版本与最新批准版本一致。"; }
  else { verdict = "不一致：设备心跳仍报 " + d.app_version + "，最新批准的是 " + latest.version + "。"; }
  kv(dl, "比对结果", verdict);
  card.appendChild(dl);

  var cmds = commandsOf().filter(function (c) {
    return c.device_id === d.device_id && c.type === "apply_update";
  });

  if (!cmds.length) {
    card.appendChild(el("p", "note", "最近 20 条命令记录里没有这台设备的更新下发。"
      + "本页不提供下发按钮，更新命令由管理接口人工发起。"));
  } else {
    cmds.forEach(function (c) { card.appendChild(renderCmdEvidence(c, d)); });
  }

  card.appendChild(el("p", "note",
    "设备与服务器之间没有升级进度回传，所以这里不显示任何百分比进度条；"
    + "接口也没有命令下发与回执时刻，因此不把任何一次心跳判定为某条命令执行成功。"
    + "OTA 尝试序列的消耗与恢复门禁见「版本」页的说明。"));
  return card;
}

function evi(list, idx, label, node) {
  var li = document.createElement("li");
  li.appendChild(el("span", "idx", idx));
  li.appendChild(el("span", "lbl", label));
  var v = el("span");
  if (typeof node === "string") { v.textContent = node; } else { v.appendChild(node); }
  li.appendChild(v);
  list.appendChild(li);
}

function renderCmdEvidence(c, d) {
  var box = el("div", "cmdbox");
  box.appendChild(el("h3", null, "更新到 " + (c.param || "（未指定版本）")));
  box.appendChild(el("div", "note first mono", "命令 " + c.command_id));

  var acked = (c.state === "acked");
  var expired = acked && c.ack_status === "expired";
  var done = acked && c.ack_status === "done";
  var rejected = acked && c.ack_status === "rejected";

  var ul = el("ul", "evi");

  // ① 服务器受理：有 command_id 就是事实
  var s1 = el("span");
  s1.appendChild(pill("ok", "是"));
  s1.appendChild(el("span", null, expired
    ? " 命令已入队，但有效期已过（截止 " + fmtClock(c.expires_at) + "）"
    : " 命令已入队，有效期至 " + fmtClock(c.expires_at)));
  evi(ul, "①", "请求成功", s1);

  // ② 设备回执：只认设备自己 ACK 回来的状态。
  // expired 是服务端到期没收到 ACK 时补的标记（db.prune_expired），
  // 它不记录设备有没有领走过这条命令，所以只能说"没收到回执"，不能说"没送达"。
  var s2 = el("span");
  if (done) {
    s2.appendChild(pill("ok", "是"));
    s2.appendChild(el("span", null, " 设备回执：已接受（done）"));
  } else if (rejected) {
    s2.appendChild(pill("bad", "拒绝"));
    s2.appendChild(el("span", null, " 设备回执：拒绝执行（rejected）"));
  } else if (expired) {
    s2.appendChild(pill("warn", "无回执"));
    s2.appendChild(el("span", null,
      " 已过期，服务端未收到有效回执；设备是否领取过这条命令，接口没有记录，无法确认"));
  } else if (acked) {
    s2.appendChild(pill("warn", "未知"));
    s2.appendChild(el("span", null, " 服务器记录状态 " + (c.ack_status || "-")));
  } else {
    s2.appendChild(pill("warn", "未收到"));
    s2.appendChild(el("span", null, " 等待设备下次轮询领取，服务器不会主动连设备"));
  }
  evi(ul, "②", "设备已收到", s2);

  // ③ 实际执行。这里只有两种敢下的结论：
  //   设备自己回执 rejected  → 没执行；
  //   其余一律未确认。
  // 因为接口既没有命令下发时刻也没有回执时刻（见交付报告 G2/G3），
  // 拿"最后心跳恰好是目标版本且 VALID"当本条命令执行成功是错的：
  // 同版本重发、下发前就已经在跑该版本、多条同目标命令，都会得出假的成功。
  var s3 = el("span");
  var target = c.param || "";
  var running = d.app_version || "";
  if (rejected) {
    s3.appendChild(pill("bad", "未执行"));
    s3.appendChild(el("span", null, " 设备已回执拒绝；拒绝原因接口未返回，需查设备日志"));
  } else {
    s3.appendChild(pill("warn", "未确认"));
    s3.appendChild(el("span", null,
      " 接口没有返回命令下发与回执时刻，无法把任何一次心跳对应到这条命令上"));
  }
  evi(ul, "③", "设备实际执行", s3);

  // 心跳现状单独一行摆事实，不作为上面第③行的结论依据。
  var hb = el("div", "note");
  var seen = d.last_seen ? fmtClock(d.last_seen) : "从未上报";
  var shown = running
    ? (running + " · " + (d.slot || "槽未上报") + " · " + (otaText(d.ota_state) || "OTA 状态未上报"))
    : "设备未上报版本";
  var rel = !target ? "命令没有指定目标版本"
          : !running ? "设备还没上报过版本号"
          : (running === target ? "与目标版本一致，但这只是最后一次心跳的状态，不等于本条命令执行成功"
                                : "与目标版本 " + target + " 不一致");
  hb.appendChild(el("span", null, "参考 · 最后心跳（" + seen + "）：" + shown + "。" + rel + "。"));
  box.appendChild(ul);
  box.appendChild(hb);
  return box;
}

// ── 日志 ────────────────────────────────────────────────────
var LEVEL_RE = /(?:^|[^A-Za-z])([EWIDV])\s*\((\d+)\)/;

function lineLevel(line) {
  var m = LEVEL_RE.exec(String(line).slice(0, 48));
  return m ? m[1] : "other";
}
var LEVEL_LABEL = { E: "错误", W: "警告", I: "信息", D: "调试", V: "详细", other: "其它" };
var LEVEL_CLASS = { E: "bad", W: "warn", I: "info", D: "mute", V: "mute", other: "mute" };

function syncDeviceSelect() {
  var sel = $("logDev");
  var ids = devicesOf().map(function (d) { return d.device_id; });
  var want = ids.join("");
  if (sel.dataset.sig === want) {
    if (S.logs.device && sel.value !== S.logs.device) { sel.value = S.logs.device; }
    return;
  }
  sel.dataset.sig = want;
  var keep = S.logs.device || sel.value;
  clear(sel);
  if (!ids.length) {
    var o = el("option", null, "（还没有登记设备）");
    o.value = "";
    sel.appendChild(o);
    sel.disabled = true;
  } else {
    sel.disabled = false;
    ids.forEach(function (id) {
      var opt = el("option", null, id);
      opt.value = id;
      sel.appendChild(opt);
    });
    if (keep && ids.indexOf(keep) >= 0) { sel.value = keep; }
    S.logs.device = sel.value;
  }
}

function renderLogs() {
  syncDeviceSelect();
  $("logBtn").disabled = S.logs.loading || !S.logs.device;
  $("logBtn").textContent = S.logs.loading ? "拉取中…" : "拉取日志";

  var hint = $("logHint");
  clear(hint);
  if (S.logs.at) {
    // 这里写绝对时刻而不是"几秒前"：日志不自动刷新，相对时间会一直停在旧值上骗人。
    hint.appendChild(el("span", null, "已于 " + fmtClock(Math.round(S.logs.at / 1000))
      + " 拉取设备 " + S.logs.forDevice + " 的最近 " + S.logs.limit + " 条。"));
    hint.appendChild(el("span", null, "关键词与级别都在这批已拉取的内容里筛选，不会自动回服务器再查。"));
  } else {
    hint.appendChild(el("span", null, "日志不自动刷新，需要时手动拉取，避免后台反复打接口。"));
  }

  var list = $("logList");
  var count = $("logCount");
  clear(list);
  clear(count);

  if (S.logs.loading && S.logs.rows === null) {
    list.appendChild(el("div", "skel"));
    list.appendChild(el("div", "skel"));
    list.appendChild(el("div", "skel"));
    return;
  }
  if (S.logs.error) {
    var errBox = el("div", "banner bad");
    errBox.appendChild(el("div", null, "拉取失败：" + S.logs.error));
    var r = el("div", "row");
    var again = el("button", "small", "重试");
    again.addEventListener("click", function () { loadLogs(); });
    r.appendChild(again);
    errBox.appendChild(r);
    list.appendChild(errBox);
    return;
  }
  if (S.logs.rows === null) {
    list.appendChild(emptyBlock("还没有拉取日志", "选好设备后点「拉取日志」。"));
    return;
  }
  if (!S.logs.rows.length) {
    list.appendChild(emptyBlock("该设备暂无日志",
      "设备只在联网且拿到令牌后才会上传日志；缓冲满时会覆盖最旧的行。"));
    return;
  }

  var kw = S.logs.keyword.trim().toLowerCase();
  var shown = S.logs.rows.filter(function (r) {
    if (S.logs.level !== "all" && lineLevel(r.line) !== S.logs.level) { return false; }
    if (kw && String(r.line).toLowerCase().indexOf(kw) < 0) { return false; }
    return true;
  });

  count.textContent = "显示 " + shown.length + " / 已拉取 " + S.logs.rows.length + " 条";

  if (!shown.length) {
    list.appendChild(emptyBlock("没有匹配的日志",
      "已拉取 " + S.logs.rows.length + " 条，当前筛选条件下一条都不匹配。"));
    return;
  }

  var frag = document.createDocumentFragment();
  shown.forEach(function (r) {
    var lv = lineLevel(r.line);
    var row = el("div", "logline");
    var meta = el("div", "meta");
    meta.appendChild(pill(LEVEL_CLASS[lv], LEVEL_LABEL[lv]));
    meta.appendChild(el("span", null, fmtClock(r.ts) || "时间未知"));
    row.appendChild(meta);

    var text = String(r.line);
    var pre = el("pre", null, text);
    row.appendChild(pre);
    if (text.length > CLAMP_CHARS) {
      pre.className = "clamp";
      var tog = el("button", "chip", "展开全文（" + text.length + " 字）");
      tog.type = "button";
      tog.addEventListener("click", function () {
        var folded = pre.classList.toggle("clamp");
        tog.textContent = folded ? "展开全文（" + text.length + " 字）" : "收起";
      });
      row.appendChild(tog);
    }
    frag.appendChild(row);
  });
  list.appendChild(frag);
}

// 日志请求批次号。会话代号 + 设备 ID 挡不住 A→B→A：切回 A 之后，
// 第一次 A 的迟到响应在这两个条件下重新"合法"，会盖掉刚拉回来的新数据。
// 每发一次拉取就换一个批次号，只有当前批次的回调才允许落地。
var logsSeq = 0;

// 让所有在途的日志请求作废：换批次号（兜底）＋ 掐掉连接（省流量）。
// 合成响应或不理会 abort 的实现依然能落地，所以批次号才是真正的防线。
function invalidateLogRequests() {
  logsSeq += 1;
  abortByTag("logs");
}

function loadLogs() {
  var id = S.logs.device;
  if (!id) { return; }
  if (S.logs.loading) { return; }              // 连点两下也只发一个请求
  var gen = S.gen;                             // 这次拉取属于哪个会话
  invalidateLogRequests();
  var batch = logsSeq;                         // 属于哪一批拉取
  S.logs.loading = true;
  S.logs.error = "";
  renderLogs();

  function stale() { return gen !== S.gen || batch !== logsSeq || S.logs.device !== id; }

  api("/admin/devices/" + encodeURIComponent(id) + "/logs?limit=" + S.logs.limit,
      { tag: "logs" }).then(function (rows) {
    // 退出登录、换了设备、或者已经有更新的一批拉取：这批日志属于上一个上下文，直接丢弃。
    if (stale()) { return; }
    S.logs.loading = false;
    S.logs.rows = rows || [];
    S.logs.at = Date.now();
    S.logs.forDevice = id;
    renderLogs();
  }, function (err) {
    // 失败回调同样要过批次校验，否则一条迟到的失败会把新数据标成"拉取失败"。
    if (stale()) { return; }
    S.logs.loading = false;
    if (err && err.status === ERR_CANCELLED) { return; }
    if (err && (err.status === 401 || err.status === 403)) {
      sessionLost(err.status === 401 ? "登录已失效，请重新登录。" : "没有权限或来源校验失败，请重新登录。");
      return;
    }
    S.logs.error = (err && err.message) || "未知错误";
    renderLogs();
  });
}

// ── 版本与命令 ──────────────────────────────────────────────
function renderReleases() {
  var list = $("relList");
  clear(list);
  if (S.overview === null) { list.appendChild(el("div", "skel")); }
  else if (!releasesOf().length) {
    list.appendChild(emptyBlock("还没有登记任何版本", "构建产物需要先经管理接口登记为候选，再由人工批准。"));
  } else {
    releasesOf().forEach(function (r) {
      var box = el("div", "cmdbox");
      var head = el("div", "top");
      head.style.display = "flex";
      head.style.justifyContent = "space-between";
      head.style.gap = "10px";
      head.appendChild(el("strong", "mono", r.version));
      head.appendChild(pill(r.state === "approved" ? "ok" : (r.state === "revoked" ? "bad" : "warn"),
                            REL_TEXT[r.state] || r.state));
      box.appendChild(head);

      var dl = el("dl", "kv");
      dl.style.marginTop = "8px";
      kv(dl, "板型", r.board, "mono");
      kv(dl, "大小", fmtBytes(r.size));
      kv(dl, "签名", r.signed ? "已签名" : "未签名");
      kv(dl, "epoch", r.security_epoch);
      kv(dl, "登记时间", r.created_at ? fmtClock(r.created_at) : null);
      if (r.state === "approved") {
        kv(dl, "批准时间", r.approved_at ? fmtClock(r.approved_at) : null);
        kv(dl, "批准人", r.approved_by);
      }
      if (r.notes) { kv(dl, "备注", r.notes); }
      box.appendChild(dl);

      if (r.sha256) {
        var det = el("details");
        det.appendChild(el("summary", null, "SHA256"));
        det.appendChild(el("p", "note mono first", r.sha256));
        det.appendChild(el("p", "note", "摘要只证明内容一致，不能证明发布者；发布者由离线签名的 manifest 保证。"));
        box.appendChild(det);
      }
      list.appendChild(box);
    });
  }

  var cl = $("cmdList");
  clear(cl);
  if (S.overview === null) { cl.appendChild(el("div", "skel")); return; }
  if (!commandsOf().length) {
    cl.appendChild(emptyBlock("命令队列是空的", "本页不提供下发按钮，命令由管理接口人工发起。"));
    return;
  }
  commandsOf().forEach(function (c) {
    var box = el("div", "cmdbox");
    var head = el("div");
    head.style.display = "flex";
    head.style.justifyContent = "space-between";
    head.style.gap = "10px";
    head.appendChild(el("strong", null, (CMD_TEXT[c.type] || c.type) + (c.param ? "：" + c.param : "")));
    var acked = (c.state === "acked");
    var cls = !acked ? "info"
            : (c.ack_status === "done" ? "ok" : (c.ack_status === "expired" ? "mute" : "bad"));
    var txt = !acked ? "已入队"
            : (c.ack_status === "done" ? "设备已接受"
            : (c.ack_status === "expired" ? "已过期未回执"
            : (c.ack_status === "rejected" ? "设备已拒绝" : "回执 " + (c.ack_status || "-"))));
    head.appendChild(pill(cls, txt));
    box.appendChild(head);

    var dl = el("dl", "kv");
    dl.style.marginTop = "8px";
    kv(dl, "设备", c.device_id, "mono");
    kv(dl, "有效期", c.expires_at ? fmtClock(c.expires_at) : null);
    kv(dl, "命令号", c.command_id, "mono");
    box.appendChild(dl);
    cl.appendChild(box);
  });
}

// ── 事件绑定 ────────────────────────────────────────────────
$("loginBtn").addEventListener("click", function () {
  var btn = this;
  var msg = $("loginMsg");
  if (btn.disabled) { return; }
  btn.disabled = true;
  msg.textContent = "登录中…";
  api("/admin/login", {
    method: "POST",
    body: JSON.stringify({ username: $("u").value, password: $("p").value })
  }).then(function (r) {
    csrf = r.csrf_token;
    $("p").value = "";                       // 口令用完立刻从 DOM 里清掉
    msg.textContent = "";
    btn.disabled = false;
    S.gen += 1;                              // 上一轮遗留的在途响应不许落进新会话
    S.loggedIn = true;
    S.view = "devices";
    S.failCount = 0;
    S.autoStopped = false;
    $("who").textContent = "已登录";
    render();
    sync(true);
    startTimers();
  }, function (err) {
    btn.disabled = false;
    msg.textContent = "登录失败：" + ((err && err.message) || "未知错误")
      + (err && err.status === 429 ? "" : "（连续失败会触发退避）");
  });
});

$("p").addEventListener("keydown", function (e) { if (e.key === "Enter") { $("loginBtn").click(); } });

$("logoutBtn").addEventListener("click", function () {
  var btn = this;
  btn.disabled = true;
  api("/admin/logout", { method: "POST", body: "{}" }).then(function () {
    btn.disabled = false;
    sessionLost("已退出登录。");
  }, function () {
    // 服务端没确认注销就不谎称已退出，但本地会话状态仍然清掉。
    btn.disabled = false;
    sessionLost("已清除本地会话；服务端注销未确认，请确认网络后重新登录。");
  });
});

$("backBtn").addEventListener("click", function () { go("devices"); });

Array.prototype.forEach.call($("tabs").querySelectorAll("button"), function (b) {
  b.addEventListener("click", function () {
    var v = b.dataset.view;
    go(v);
    if (v === "logs" && S.logs.rows === null && S.logs.device && !S.logs.loading) { loadLogs(); }
  });
});

$("logDev").addEventListener("change", function () {
  S.logs.device = this.value;
  // 上一台设备的请求可能还在飞：换批次号让它作废（切回同一台设备也不会复活），
  // 同时把 loading 放掉，否则按钮会一直卡在禁用状态。
  invalidateLogRequests();
  S.logs.rows = null; S.logs.at = null; S.logs.error = ""; S.logs.loading = false;
  S.logs.forDevice = "";
  renderLogs();
});
$("logLimit").addEventListener("change", function () { S.logs.limit = Number(this.value); });
$("logBtn").addEventListener("click", function () { loadLogs(); });

var kwTimer = null;
$("logKey").addEventListener("input", function () {
  var v = this.value;
  if (kwTimer !== null) { clearTimeout(kwTimer); }
  kwTimer = setTimeout(function () {          // 只做本地筛选，不发请求
    kwTimer = null;
    S.logs.keyword = v;
    if (S.view === "logs") { renderLogs(); }
  }, 200);
});

Array.prototype.forEach.call($("lvlChips").querySelectorAll(".chip"), function (b) {
  b.addEventListener("click", function () {
    S.logs.level = b.dataset.lvl;
    Array.prototype.forEach.call($("lvlChips").querySelectorAll(".chip"), function (o) {
      o.setAttribute("aria-pressed", o === b ? "true" : "false");
    });
    renderLogs();
  });
});

// 切后台就停掉所有轮询，回前台立刻重新同步一次，不靠残留的旧数据装在线。
function onVisible() {
  if (!S.loggedIn) { return; }
  if (document.hidden) { stopTimers(); return; }
  S.failCount = 0;
  S.autoStopped = false;
  startTimers();
  sync(true);
  if (S.view === "logs" && S.logs.rows !== null && !S.logs.loading) { loadLogs(); }
}
document.addEventListener("visibilitychange", onVisible);
window.addEventListener("pageshow", function (e) { if (e.persisted) { onVisible(); } });
window.addEventListener("online", function () { if (S.loggedIn && !document.hidden) { sync(true); } });
window.addEventListener("pagehide", stopTimers);

render();
</script>
</body>
</html>
"""
