#!/usr/bin/env python3
"""管理页状态语义与异步边界行为测试（离线，不需要服务器）。

对应独立验收 2026-09-08 提出的 F1–F7。做法与 reviewer 一致：
把 ADMIN_PAGE_HTML 灌进离线页面，替换 window.fetch 注入合成响应与可控延迟，
直接调用产品函数（renderCmdEvidence / render / sync / loadLogs / sessionLost / api），
断言的是**返回的 DOM 与运行时状态**，不是源码字符串，也不是 inner_text 那种会漏掉
hidden 元素的可见文本。

不连数据库、不起服务、不发真实网络请求、不用真实凭据。

用法：python server/tests/ui_state_check.py
"""
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ui import ADMIN_PAGE_HTML  # noqa: E402

results = []

# 公共前奏：把页面推到"已登录且有一台设备"的状态，且不碰网络。
PRELUDE = """
const sleep = ms => new Promise(r => setTimeout(r, ms));
function dev(over) {
  return Object.assign({
    device_id: 'dev-a', enabled: 1, app_version: '1.0',
    last_seen: Math.floor(Date.now() / 1000) - 5, seconds_since_seen: 5,
    slot: 'ota_0', ota_state: 2, flash_bytes: 4194304, psram_bytes: 0,
    heap_internal_free: 200000, heap_largest_block: 100000,
    wifi_rssi: -60, wifi_disconnects: 0, log_dropped: 0
  }, over || {});
}
function cmd(over) {
  return Object.assign({
    command_id: 'cmd-1', device_id: 'dev-a', type: 'apply_update', param: '1.0',
    expires_at: Math.floor(Date.now() / 1000) + 600, state: 'pending', ack_status: null
  }, over || {});
}
function login(devices, commands) {
  S.gen += 1;
  S.loggedIn = true;
  csrf = 'test-csrf';
  S.overview = {devices: devices || [dev()], releases: [], commands: commands || [],
                server_time: Math.floor(Date.now() / 1000)};
  S.syncedAt = Date.now();
  S.syncedMono = nowMono();
  S.view = 'devices';
  render();
}
function pills(box) {
  return Array.from(box.querySelectorAll('.evi li')).map(li => {
    const p = li.querySelector('.pill');
    return p ? p.textContent.trim() : '';
  });
}
// 三行取证各自的完整文字。断言要落在具体那一行上：
// 整块文字里的 "VALID · 已确认可用" 是 OTA 槽状态的如实描述，不是执行结论。
function rows(box) {
  return Array.from(box.querySelectorAll('.evi li')).map(li => li.textContent);
}
"""


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print("{}  {}  {}".format("PASS" if ok else "FAIL", name, detail))


def run(page, js):
    """每个用例都从干净页面开始，互不污染。"""
    page.set_content(ADMIN_PAGE_HTML, wait_until="load")
    return page.evaluate("async () => {" + PRELUDE + js + "}")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        # ────────────────────────────────────────────────────────────
        # F1：同版本 VALID 心跳不能被归因为某条命令执行成功
        # ────────────────────────────────────────────────────────────
        r = run(page, """
          const out = {};
          // 待领取 + 设备恰好已经在跑目标版本且 VALID（可能是下发前就在跑）
          let box = renderCmdEvidence(cmd(), dev({app_version: '1.0', slot: '', ota_state: 2}));
          out.pending = {pills: pills(box), rows: rows(box), text: box.textContent};
          // 设备回执 done，但仍然无法把哪次心跳对应到这条命令
          box = renderCmdEvidence(cmd({state: 'acked', ack_status: 'done'}),
                                  dev({app_version: '1.0', ota_state: 2}));
          out.done = {pills: pills(box), rows: rows(box), text: box.textContent};
          return out;
        """)
        check("F1 待领取 + 同版本 VALID 不判执行成功",
              r["pending"]["pills"][2] == "未确认", str(r["pending"]["pills"]))
        exec_row = r["pending"]["rows"][2]
        check("F1 缺 slot 的同版本心跳不补成执行保证",
              "已确认" not in exec_row and "执行成功" not in exec_row, exec_row)
        check("F1 执行结论行不引用 OTA 槽状态当证据",
              "VALID" not in exec_row, exec_row)
        check("F1 done 的执行结论行同样不含成功字样",
              "已确认" not in r["done"]["rows"][2], r["done"]["rows"][2])
        check("F1 设备回执 done 也只到「已接受」，不升级成执行成功",
              r["done"]["pills"][1] == "是" and r["done"]["pills"][2] == "未确认",
              str(r["done"]["pills"]))
        check("F1 明说缺少命令与心跳的时序关联",
              "无法把任何一次心跳对应到这条命令上" in r["done"]["text"])
        check("F1 心跳现状仍如实列出（作为参考而非结论）",
              "参考 · 最后心跳" in r["done"]["text"]
              and "不等于本条命令执行成功" in r["done"]["text"])

        # ────────────────────────────────────────────────────────────
        # F2：过期无回执 ≠ 未送达 ≠ 未执行
        # ────────────────────────────────────────────────────────────
        r = run(page, """
          const box = renderCmdEvidence(cmd({state: 'acked', ack_status: 'expired'}),
                                        dev({app_version: '0.9'}));
          return {pills: pills(box), text: box.textContent};
        """)
        check("F2 过期不写「未送达」", "未送达" not in r["text"], r["text"][:80])
        check("F2 过期不写「设备不会再执行」", "设备不会再执行" not in r["text"])
        check("F2 过期的回执判定不是「否」而是无回执",
              r["pills"][1] == "无回执", str(r["pills"]))
        check("F2 过期的执行判定不是「未执行」", r["pills"][2] != "未执行", str(r["pills"]))
        check("F2 明说是否被领取无法确认",
              "设备是否领取过这条命令，接口没有记录，无法确认" in r["text"])

        # 设备自己回执 rejected 仍然可以判未执行：那是设备上报的事实
        r = run(page, """
          const box = renderCmdEvidence(cmd({state: 'acked', ack_status: 'rejected'}), dev());
          return {pills: pills(box), text: box.textContent};
        """)
        check("F2 设备明确 rejected 时仍判未执行（设备自报的事实）",
              r["pills"][2] == "未执行" and "设备已回执拒绝" in r["text"], str(r["pills"]))

        # ────────────────────────────────────────────────────────────
        # F7：只有 PENDING_VERIFY 能叫试运行中
        # ────────────────────────────────────────────────────────────
        r = run(page, """
          const out = {};
          [['invalid', 3], ['aborted', 4], ['new', 0], ['unknown', -1], ['pending_verify', 1]]
            .forEach(([k, st]) => {
              const box = renderCmdEvidence(cmd(), dev({app_version: '1.0', ota_state: st}));
              out[k] = {pills: pills(box), rows: rows(box), text: box.textContent};
            });
          return out;
        """)
        for key, word in [("invalid", "INVALID · 已标记不可用"), ("aborted", "ABORTED · 已中止"),
                          ("new", "NEW · 新写入，尚未试运行"),
                          ("unknown", "UNDEFINED · 设备未能读出本槽状态")]:
            check("F7 {} 不被说成试运行中".format(key),
                  "试运行中" not in r[key]["text"], r[key]["text"][-90:])
            check("F7 {} 的执行结论行不含任何槽状态推断".format(key),
                  "试运行" not in r[key]["rows"][2] and "已确认" not in r[key]["rows"][2],
                  r[key]["rows"][2])
            check("F7 {} 如实显示本槽状态".format(key), word in r[key]["text"])
        check("F7 PENDING_VERIFY 才出现试运行中字样",
              "试运行中" in r["pending_verify"]["text"])
        check("F7 五种槽状态的执行结论都是未确认",
              all(r[k]["pills"][2] == "未确认" for k in r), str({k: r[k]["pills"][2] for k in r}))

        # ────────────────────────────────────────────────────────────
        # F3：陈旧数据的每一次重绘都不能闪回在线
        # ────────────────────────────────────────────────────────────
        r = run(page, """
          login([dev({device_id: 'stale-dev', seconds_since_seen: 5})]);
          S.syncedMono = nowMono() - 600000;      // 数据是 10 分钟前取到的
          S.syncedAt = Date.now() - 600000;
          const cls = () => (document.querySelector('#devList .pill') || {}).className;
          const out = {};
          render();                out.firstRender = cls();
          tickClocks();            out.afterTick   = cls();
          go('detail', 'stale-dev');
          out.detail = (document.querySelector('#detailBody .pill') || {}).className;
          go('devices');           out.back = cls();
          out.ageText = document.querySelector('#devList dd').textContent;
          return out;
        """)
        for k in ("firstRender", "afterTick", "detail", "back"):
            check("F3 陈旧数据下 {} 显示离线".format(k), r[k] == "pill warn", r[k])
        check("F3 相对时间已算上数据陈旧时长", "分钟前" in r["ageText"], r["ageText"])

        r = run(page, """
          login([dev({device_id: 'stale-dev', seconds_since_seen: 5})]);
          S.syncedMono = nowMono() - 600000;
          S.syncedAt = Date.now() - 600000;
          const real = Date.now;
          Date.now = () => real() - 3600000;      // 本机时间回拨一小时
          render();
          const cls = (document.querySelector('#devList .pill') || {}).className;
          const drift = driftSec();
          Date.now = real;
          return {cls, drift};
        """)
        check("F3 本机时钟回拨不会把离线设备变回在线",
              r["cls"] == "pill warn" and r["drift"] >= 590,
              "class={} drift={}".format(r["cls"], r["drift"]))

        # ────────────────────────────────────────────────────────────
        # F4：注销/401 后旧响应不能回填，隐藏 DOM 不能残留设备数据
        # ────────────────────────────────────────────────────────────
        r = run(page, """
          login();
          let release;
          const gate = new Promise(r => { release = r; });
          window.fetch = () => gate.then(() => ({
            ok: true, status: 200,
            json: () => Promise.resolve({devices: [dev({device_id: 'late-leak-dev'})],
                                         releases: [], commands: [], server_time: 1})
          }));
          S.overview = null;
          sync(false);
          await sleep(20);
          sessionLost('测试注销');
          release();
          await sleep(120);
          return {
            loggedIn: S.loggedIn,
            overviewRepopulated: S.overview !== null,
            inflight: inflight,
            refreshTimer: refreshTimer,
            clockTimer: clockTimer,
            bodyHasLeak: document.body.textContent.indexOf('late-leak-dev') >= 0
          };
        """)
        check("F4a 注销后迟到的响应不回填数据", r["overviewRepopulated"] is False)
        check("F4a 注销后仍是未登录", r["loggedIn"] is False)
        check("F4a 迟到响应不会重新排下一次刷新",
              r["refreshTimer"] is None and r["clockTimer"] is None, str(r))
        check("F4a 迟到响应的内容没有进入 DOM", r["bodyHasLeak"] is False)
        check("F4a inflight 已释放", r["inflight"] is False)

        r = run(page, """
          const secret = 'secret-dev-9999';
          login([dev({device_id: secret})], [cmd({device_id: secret})]);
          go('detail', secret);
          const before = document.getElementById('detailBody').textContent.indexOf(secret) >= 0;
          go('releases');
          const relBefore = document.getElementById('cmdList').textContent.indexOf(secret) >= 0;
          sessionLost('已退出登录。');
          const containers = ['devList','detailBody','logList','relList','cmdList',
                              'devFoot','logCount','logHint','banner','logDev'];
          const leaks = containers.filter(
            id => (document.getElementById(id) || {textContent: ''}).textContent.indexOf(secret) >= 0);
          return {
            before, relBefore, leaks,
            bodyLeak: document.body.textContent.indexOf(secret) >= 0,
            htmlLeak: document.body.innerHTML.indexOf(secret) >= 0,
            loginVisible: !document.getElementById('view-login').hidden,
            msg: document.getElementById('loginMsg').textContent
          };
        """)
        check("F4b 前置条件：退出前详情页确实渲染过设备 ID",
              r["before"] is True and r["relBefore"] is True)
        check("F4b 退出后隐藏容器里也不残留设备 ID", r["leaks"] == [], str(r["leaks"]))
        check("F4b 退出后整个 document 文本无残留（含 hidden 元素）", r["bodyLeak"] is False)
        check("F4b 退出后 DOM 源码里也无残留", r["htmlLeak"] is False)
        check("F4b 退出后回到登录页并给出提示",
              r["loginVisible"] and "已退出登录" in r["msg"], r["msg"])

        r = run(page, """
          login([dev({device_id: 'devA'}), dev({device_id: 'devB'})]);
          go('logs');
          S.logs.device = 'devA';
          document.getElementById('logDev').value = 'devA';
          let release;
          const gate = new Promise(r => { release = r; });
          window.fetch = () => gate.then(() => ({
            ok: true, status: 200,
            json: () => Promise.resolve([{id: 1, ts: 1, line: 'devA-only-line'}])
          }));
          loadLogs();
          await sleep(20);
          const sel = document.getElementById('logDev');   // 用户在等待期间换了设备
          sel.value = 'devB';
          sel.dispatchEvent(new Event('change'));
          release();
          await sleep(120);
          return {
            device: S.logs.device,
            rowsFilled: S.logs.rows !== null,
            forDevice: S.logs.forDevice,
            loading: S.logs.loading,
            btnDisabled: document.getElementById('logBtn').disabled,
            listLeak: document.getElementById('logList').textContent.indexOf('devA-only-line') >= 0
          };
        """)
        check("F4c 切设备后旧设备的日志响应不回填",
              r["rowsFilled"] is False and r["listLeak"] is False, str(r))
        check("F4c 切设备后按钮不会卡在禁用状态",
              r["loading"] is False and r["btnDisabled"] is False, str(r))
        check("F4c 切设备后 forDevice 不会指向旧设备", r["forDevice"] == "", r["forDevice"])

        # ────────────────────────────────────────────────────────────
        # F4 剩余反例 A：旧会话回调不得释放新会话的 inflight / loading
        # 顺序：旧请求挂起 → 注销 → 重新登录并开始新同步 → 旧请求才回调
        # ────────────────────────────────────────────────────────────
        r = run(page, """
          login();
          let releaseOld, abortSeen = false;
          const oldGate = new Promise(r => { releaseOld = r; });
          window.fetch = (path, opts) => {
            if (opts && opts.signal) {
              opts.signal.addEventListener('abort', () => { abortSeen = true; });
            }
            return oldGate.then(() => ({ok: true, status: 200,
              json: () => Promise.resolve({devices: [dev({device_id: 'old-session-dev'})],
                                           releases: [], commands: [], server_time: 1})}));
          };
          S.overview = null;
          sync(false);                       // (1) 旧会话的 overview，挂起不返回
          await sleep(20);
          const oldInflight = inflight;

          sessionLost('测试注销');            // (2) 注销（会 abort，但合成响应不理会）

          let releaseNew, newCalls = 0;
          const newGate = new Promise(r => { releaseNew = r; });
          window.fetch = () => {
            newCalls += 1;
            return newGate.then(() => ({ok: true, status: 200,
              json: () => Promise.resolve({devices: [dev({device_id: 'new-session-dev'})],
                                           releases: [], commands: [], server_time: 2})}));
          };
          login();                           // (3) 重新登录
          S.overview = null;
          sync(false);                       // (4) 新会话的同步，同样挂起
          await sleep(20);
          const beforeInflight = inflight, beforeLoading = S.loading;

          releaseOld();                      // (5) 旧响应现在才落地
          await sleep(150);
          const afterInflight = inflight, afterLoading = S.loading;
          const leakedOld = S.overview !== null;

          const callsBeforeManual = newCalls;
          sync(true);                        // (6) 手动刷新：新请求还在途，不该再发一条
          await sleep(30);
          const callsAfterManual = newCalls;

          releaseNew();                      // (7) 新响应落地，一切照常
          await sleep(150);
          return {abortSeen, oldInflight, beforeInflight, beforeLoading,
                  afterInflight, afterLoading, leakedOld,
                  callsBeforeManual, callsAfterManual,
                  finalInflight: inflight, finalLoading: S.loading,
                  finalDev: ((S.overview || {devices: []}).devices[0] || {}).device_id,
                  refreshScheduled: refreshTimer !== null};
        """)
        check("F4A 前置条件：旧请求确实在途且被 abort",
              r["oldInflight"] is True and r["abortSeen"] is True, str(r)[:120])
        check("F4A 前置条件：新会话的同步已经开始并在途",
              r["beforeInflight"] is True and r["beforeLoading"] is True, str(r)[:120])
        check("F4A 旧会话回调不释放新会话的 inflight",
              r["afterInflight"] is True, "afterInflight={}".format(r["afterInflight"]))
        check("F4A 旧会话回调不清掉新会话的 loading",
              r["afterLoading"] is True, "afterLoading={}".format(r["afterLoading"]))
        check("F4A 旧响应的数据没有回填", r["leakedOld"] is False)
        check("F4A 去重仍然有效，手动刷新不会堆积请求",
              r["callsBeforeManual"] == 1 and r["callsAfterManual"] == 1,
              "{} -> {}".format(r["callsBeforeManual"], r["callsAfterManual"]))
        check("F4A 新会话的响应仍能正常落地",
              r["finalDev"] == "new-session-dev" and r["finalInflight"] is False
              and r["finalLoading"] is False and r["refreshScheduled"] is True, str(r)[:160])

        # ────────────────────────────────────────────────────────────
        # F4 剩余反例 B：日志 A→B→A，旧 A 的响应不得覆盖新 A
        # ────────────────────────────────────────────────────────────
        LOG_RACE_SETUP = """
          login([dev({device_id: 'devA'}), dev({device_id: 'devB'})]);
          go('logs');
          const sel = document.getElementById('logDev');
          sel.value = 'devA';
          S.logs.device = 'devA';
          const gates = {};
          let n = 0;
          window.fetch = () => {
            const i = ++n;
            return new Promise(res => {
              gates[i] = mode => {
                if (mode === 'fail') {
                  res({ok: false, status: 500, json: () => Promise.resolve({})});
                } else {
                  res({ok: true, status: 200, json: () => Promise.resolve(
                    [{id: i, ts: 1, line: (i === 1 ? 'old-response' : 'new-response')}])});
                }
              };
            });
          };
          loadLogs();                                                   // (1) 拉 A，挂起
          await sleep(20);
          sel.value = 'devB'; sel.dispatchEvent(new Event('change'));   // (2) 切到 B
          await sleep(10);
          sel.value = 'devA'; sel.dispatchEvent(new Event('change'));   // (3) 切回 A
          await sleep(10);
          loadLogs();                                                   // (4) 再拉 A，挂起
          await sleep(20);
          gates[2]();                                                   // (5) 新 A 先回
          await sleep(120);
          const afterNewLine = ((S.logs.rows || [{}])[0] || {}).line;
          const atAfterNew = S.logs.at;
        """
        r = run(page, LOG_RACE_SETUP + """
          gates[1]();                                                   // (6) 旧 A 后回
          await sleep(160);
          const list = document.getElementById('logList').textContent;
          return {calls: n, afterNewLine, atAfterNew,
                  finalLine: ((S.logs.rows || [{}])[0] || {}).line,
                  reStamped: S.logs.at !== atAfterNew,
                  listHasOld: list.indexOf('old-response') >= 0,
                  listHasNew: list.indexOf('new-response') >= 0,
                  loading: S.logs.loading, error: S.logs.error,
                  forDevice: S.logs.forDevice};
        """)
        check("F4B 前置条件：确实发了两次 A 的拉取，新的先回",
              r["calls"] == 2 and r["afterNewLine"] == "new-response", str(r)[:140])
        check("F4B 旧 A 的响应不覆盖新 A 的日志",
              r["finalLine"] == "new-response", "finalLine={}".format(r["finalLine"]))
        check("F4B 页面上看不到旧 A 的内容",
              r["listHasOld"] is False and r["listHasNew"] is True, str(r)[:140])
        check("F4B 旧响应不把这批数据重新标成刚拉取",
              r["reStamped"] is False, "reStamped={}".format(r["reStamped"]))
        check("F4B 状态收敛正常",
              r["loading"] is False and r["error"] == "" and r["forDevice"] == "devA", str(r)[:140])

        r = run(page, LOG_RACE_SETUP + """
          gates[1]('fail');                                             // (6) 旧 A 以失败落地
          await sleep(160);
          const list = document.getElementById('logList').textContent;
          return {finalLine: ((S.logs.rows || [{}])[0] || {}).line,
                  error: S.logs.error, loading: S.logs.loading,
                  listHasNew: list.indexOf('new-response') >= 0,
                  listHasError: list.indexOf('拉取失败') >= 0};
        """)
        check("F4B 旧 A 的失败回调也过批次校验，不污染新结果",
              r["finalLine"] == "new-response" and r["error"] == "", str(r)[:140])
        check("F4B 旧 A 失败不把新日志换成错误提示",
              r["listHasNew"] is True and r["listHasError"] is False, str(r)[:140])
        check("F4B 旧 A 失败不把 loading 卡住", r["loading"] is False)

        # ────────────────────────────────────────────────────────────
        # F5：元数据请求的 401 必须走会话失效，不能被兜底吞掉
        # ────────────────────────────────────────────────────────────
        r = run(page, """
          login();
          S.metaAt = null;
          window.fetch = (path) => {
            const u = String(path);
            if (u.indexOf('/admin/devices') >= 0 && u.indexOf('/logs') < 0) {
              return Promise.resolve({ok: false, status: 401, json: () => Promise.resolve({})});
            }
            return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve(
              {devices: [dev()], releases: [], commands: [], server_time: 1})});
          };
          await sync(true);
          await sleep(80);
          return {loggedIn: S.loggedIn, failCount: S.failCount,
                  msg: document.getElementById('loginMsg').textContent,
                  refreshTimer: refreshTimer,
                  overview: S.overview !== null};
        """)
        check("F5 元数据 401 触发会话失效", r["loggedIn"] is False, str(r))
        check("F5 元数据 401 不被算成普通失败重试", r["failCount"] == 0, str(r["failCount"]))
        check("F5 元数据 401 后不再排刷新", r["refreshTimer"] is None)
        check("F5 元数据 401 后清掉已取到的总览数据", r["overview"] is False)
        check("F5 元数据 401 给出重新登录提示", "登录已失效" in r["msg"], r["msg"])

        r = run(page, """
          login();
          S.meta = {'dev-a': {board: 'esp32s3-zero-4mb', created_at: 1}};
          S.metaAt = null;
          window.fetch = (path) => {
            const u = String(path);
            if (u.indexOf('/admin/devices') >= 0 && u.indexOf('/logs') < 0) {
              return Promise.resolve({ok: false, status: 500, json: () => Promise.resolve({})});
            }
            return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve(
              {devices: [dev()], releases: [], commands: [], server_time: 1})});
          };
          await sync(true);
          await sleep(80);
          return {loggedIn: S.loggedIn, failCount: S.failCount,
                  keptBoard: (S.meta['dev-a'] || {}).board || '',
                  refreshScheduled: refreshTimer !== null};
        """)
        check("F5 元数据普通失败不踢会话，保留旧板型",
              r["loggedIn"] is True and r["keptBoard"] == "esp32s3-zero-4mb", str(r))
        check("F5 元数据普通失败不计为同步失败", r["failCount"] == 0, str(r["failCount"]))
        check("F5 元数据普通失败后仍继续排刷新", r["refreshScheduled"] is True)

        # ────────────────────────────────────────────────────────────
        # F6：超时必须盖住整条链，包括读 body
        # ────────────────────────────────────────────────────────────
        r = run(page, """
          REQ_TIMEOUT_MS = 30;
          // 头已经回来，正文永远不 resolve，而且完全不理会 abort
          window.fetch = () => Promise.resolve({ok: true, status: 200,
                                                json: () => new Promise(() => {})});
          let settled = false, msg = null, status = null;
          api('/admin/overview').then(() => { settled = true; },
                                      e => { settled = true; msg = e && e.message; status = e && e.status; });
          await sleep(200);
          return {settled, msg, status, live: liveAborts.length};
        """)
        check("F6 正文挂住时请求仍会超时落地", r["settled"] is True, str(r))
        check("F6 落地在失败分支且提示是超时",
              r["status"] == 0 and "超时" in (r["msg"] or ""), str(r))
        check("F6 超时后在途登记表已清空", r["live"] == 0, str(r["live"]))

        r = run(page, """
          login();
          REQ_TIMEOUT_MS = 40;
          window.fetch = () => Promise.resolve({ok: true, status: 200,
                                                json: () => new Promise(() => {})});
          sync(false);
          await sleep(300);
          return {inflight: inflight, failCount: S.failCount, autoStopped: S.autoStopped,
                  banner: document.getElementById('banner').textContent};
        """)
        check("F6 正文挂住不会长期占住 inflight", r["inflight"] is False, str(r["inflight"]))
        check("F6 正文挂住会进入失败恢复分支", r["failCount"] >= 1, str(r["failCount"]))
        check("F6 失败横幅明示显示的是旧数据", "可能已经过期" in r["banner"], r["banner"][:70])

        r = run(page, """
          REQ_TIMEOUT_MS = 5000;
          window.fetch = () => Promise.resolve({ok: true, status: 200,
                                                json: () => Promise.reject(new Error('bad json'))});
          let msg = null, status = null;
          try { await api('/admin/overview'); } catch (e) { msg = e.message; status = e.status; }
          return {msg, status, live: liveAborts.length};
        """)
        check("F6 正文解析失败进入失败分支而不是静默成功",
              r["status"] == 0 and "无法解析" in (r["msg"] or ""), str(r))
        check("F6 解析失败后在途登记表已清空", r["live"] == 0)

        r = run(page, """
          window.fetch = () => Promise.resolve({ok: true, status: 200,
                                                json: () => Promise.resolve({ok: 1})});
          const data = await api('/admin/overview');
          return {data, live: liveAborts.length};
        """)
        check("F6 正常请求仍然可用且不泄漏在途登记",
              r["data"] == {"ok": 1} and r["live"] == 0, str(r))

        # ────────────────────────────────────────────────────────────
        # 回归：正常同步链路仍然完整
        # ────────────────────────────────────────────────────────────
        r = run(page, """
          login([], []);
          S.overview = null;
          S.metaAt = null;
          window.fetch = (path) => {
            const u = String(path);
            if (u.indexOf('/admin/devices') >= 0 && u.indexOf('/logs') < 0) {
              return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve(
                [{device_id: 'dev-a', board: 'esp32s3-zero-4mb', created_at: 1}])});
            }
            return Promise.resolve({ok: true, status: 200, json: () => Promise.resolve(
              {devices: [dev()], releases: [], commands: [cmd()], server_time:
               Math.floor(Date.now() / 1000)})});
          };
          await sync(true);
          await sleep(80);
          go('detail', 'dev-a');
          return {
            loggedIn: S.loggedIn,
            devices: (S.overview.devices || []).length,
            board: (S.meta['dev-a'] || {}).board,
            refreshScheduled: refreshTimer !== null,
            detailText: document.getElementById('detailBody').textContent,
            live: liveAborts.length
          };
        """)
        check("回归 正常同步取到设备与板型",
              r["loggedIn"] and r["devices"] == 1 and r["board"] == "esp32s3-zero-4mb", str(r)[:120])
        check("回归 正常同步后排下一次刷新", r["refreshScheduled"] is True)
        check("回归 详情页三级取证仍然完整",
              all(k in r["detailText"] for k in ("请求成功", "设备已收到", "设备实际执行")))
        check("回归 在途登记表不泄漏", r["live"] == 0)

        check("全程无未捕获脚本异常", not errors, str(errors[:2]))

        browser.close()

    failed = [x for x in results if not x[1]]
    print("\n合计 {} 项，通过 {} 项，失败 {} 项".format(
        len(results), len(results) - len(failed), len(failed)))
    for name, _, detail in failed:
        print("  FAIL: {} {}".format(name, detail))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
