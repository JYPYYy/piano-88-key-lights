#!/usr/bin/env python3
"""管理页浏览器验收：真实 Chrome，360x760 手机视口，只打本地回环测试实例。

这是前端专用测试，不改后端、不动生产配置，也不碰真实设备。
需要先起一个隔离的测试实例（独立 DB 与产物目录），并把测试口令放进环境变量。

用法：
  PIANO_TEST_BASE=http://127.0.0.1:9310 \
  PIANO_TEST_ADMIN_PASS=... \
  PIANO_UI_SHOT_DIR=.tmp/ui-verify-20260908 \
  python server/tests/ui_browser_check.py

覆盖：约 360px 无页面级横向溢出、长设备名/长日志/空列表/大量日志、
请求失败与重试上限、登录失效、数据过期提示、前后台切换、请求不堆积、
只读边界（除登录与注销外没有任何写请求）、凭据不落盘。
"""
import os
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("PIANO_TEST_BASE", "http://127.0.0.1:9310")
PW = os.environ.get("PIANO_TEST_ADMIN_PASS", "")
SHOTS = Path(os.environ.get("PIANO_UI_SHOT_DIR", ".tmp/ui-verify-20260908")).resolve()

results = []
requests_seen = []      # (method, url, monotonic)
console_bad = []        # 控制台 error（含被本测试故意 abort 的资源加载失败）
page_errors = []        # 未捕获的脚本异常，这个必须为空
shot_no = [0]


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print("{}  {}  {}".format("PASS" if ok else "FAIL", name, detail))


def shot(page, name):
    shot_no[0] += 1
    path = SHOTS / "{:02d}-{}.png".format(shot_no[0], name)
    page.screenshot(path=str(path))
    print("      截图 {}".format(path.name))
    return path


def no_overflow(page):
    """页面级横向溢出检查：返回 (溢出像素, 越界元素列表)。"""
    return page.evaluate("""() => {
      const d = document.documentElement;
      const bad = Array.from(document.querySelectorAll('*')).filter(e => {
        const r = e.getBoundingClientRect();
        return r.width > 0 && r.right > window.innerWidth + 0.5;
      }).map(e => e.tagName + '#' + e.id + '.' + (e.className || ''));
      return {over: d.scrollWidth - d.clientWidth, bad: bad.slice(0, 8), w: window.innerWidth};
    }""")


def assert_no_overflow(page, label):
    r = no_overflow(page)
    check("无横向溢出 · " + label,
          r["over"] <= 0 and not r["bad"],
          "视口 {}px 溢出 {}px {}".format(r["w"], r["over"], r["bad"]))


def count_requests(pred, since):
    return len([r for r in requests_seen if r[2] >= since and pred(r)])


def main():
    if not PW:
        print("需要 PIANO_TEST_ADMIN_PASS（隔离测试实例的管理员口令）", file=sys.stderr)
        return 2
    SHOTS.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        ctx = browser.new_context(viewport={"width": 360, "height": 760},
                                  device_scale_factor=2, is_mobile=True, has_touch=True,
                                  locale="zh-CN")
        page = ctx.new_page()
        page.on("request", lambda r: requests_seen.append((r.method, r.url, time.monotonic())))
        page.on("console", lambda m: console_bad.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: page_errors.append(str(e)))

        # ── 1. 登录页 ──────────────────────────────────────
        page.goto(BASE + "/admin/ui", wait_until="load")
        check("管理页可加载", page.title().startswith("钢琴提示灯"), page.title())
        assert_no_overflow(page, "登录页")
        shot(page, "login")

        # 未登录时不应该泄露任何设备数据
        body = page.inner_text("body")
        check("未登录页面不含任何设备数据", "p3c84ab" not in body and "ota_" not in body)

        # ── 2. 登录 ────────────────────────────────────────
        page.fill("#u", "admin")
        page.fill("#p", PW)
        page.click("#loginBtn")
        page.wait_for_selector(".item", timeout=10000)
        check("登录后进入设备列表", page.is_visible("#view-devices"))
        check("口令输入框登录后被清空", page.input_value("#p") == "")
        assert_no_overflow(page, "设备列表")
        shot(page, "devices")

        txt = page.inner_text("#view-devices")
        check("列表显示当前设备与最后心跳", "最后心跳" in txt and "固件" in txt)
        check("长设备名不撑破布局", "plong-device-name-for-overflow-check" in txt)
        check("从未上报的设备不伪造在线", "从未上报" in txt and "○ 离线" in txt)
        check("已停用设备单独标注", "⊘ 已停用" in txt)
        check("试运行中的槽不被说成已完成", "PENDING_VERIFY · 试运行中，尚未确认" in txt)
        check("读不出槽状态时如实显示", "UNDEFINED · 设备未能读出本槽状态" in txt)

        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        assert_no_overflow(page, "设备列表底部")
        shot(page, "devices-bottom")

        # ── 3. 设备详情：三级取证 ──────────────────────────
        def open_detail(device_id):
            page.evaluate("id => go('detail', id)", device_id)
            page.wait_for_timeout(150)
            return page.inner_text("#detailBody")

        def evidence_pills():
            """详情页第一条更新命令的三级取证徽标，直接读 DOM。"""
            return page.evaluate("""() => {
              const box = document.querySelector('#detailBody .cmdbox');
              if (!box) { return null; }
              return Array.from(box.querySelectorAll('.evi li .pill')).map(p => p.textContent.trim());
            }""")

        d2 = open_detail("p3c84ab120002")
        check("详情显示启动槽与 OTA 状态", "启动槽" in d2 and "OTA 状态" in d2)
        check("设备回执 done 只承认到「已接受」", "设备回执：已接受（done）" in d2)
        # 独立验收 F1/F7：设备回执 done + PENDING_VERIFY，执行结论仍必须是未确认
        p2 = evidence_pills()
        check("设备回执后执行结论仍是未确认（F1）", p2 == ["是", "是", "未确认"], str(p2))
        check("PENDING_VERIFY 只作为心跳现状列出（F7）",
              "PENDING_VERIFY · 试运行中，尚未确认" in d2 and "参考 · 最后心跳" in d2)
        check("三级取证齐全", all(k in d2 for k in ("请求成功", "设备已收到", "设备实际执行")))
        assert_no_overflow(page, "设备详情（已回执）")
        shot(page, "detail-acked")

        # 待领取的更新命令是有时效的固定数据；过期了就该重灌，而不是把断言改松
        pending_dev = page.evaluate("""() => {
          const c = (S.overview.commands || []).find(
            x => x.type === 'apply_update' && x.state === 'pending');
          return c ? c.device_id : null;
        }""")
        check("测试数据里有待领取的更新命令（没有就重跑 seed.py）",
              pending_dev is not None, str(pending_dev))
        if pending_dev:
            d1 = open_detail(pending_dev)
            check("未回执时不谎称设备已收到", "等待设备下次轮询领取" in d1)
            p1 = evidence_pills()
            check("未回执时执行结论为未确认", p1 == ["是", "未收到", "未确认"], str(p1))
            check("不出现任何百分比进度", "不显示任何百分比进度条" in d1 and "%" not in d1)
            assert_no_overflow(page, "设备详情（待领取）")
            shot(page, "detail-pending")

        long_id = "plong-device-name-for-overflow-check-" + "0" * 22
        d3 = open_detail(long_id)
        p3 = evidence_pills()
        check("设备拒绝时明确标为未执行", p3 == ["是", "拒绝", "未执行"], str(p3))
        check("拒绝的判定写明来自设备回执", "设备已回执拒绝" in d3)
        check("接口未返回拒绝原因时如实说明", "拒绝原因接口未返回" in d3)
        assert_no_overflow(page, "设备详情（长名 + 被拒）")
        shot(page, "detail-rejected-longname")

        # 独立验收 F2：到期没等到回执的更新命令，不能被写成未送达 / 未执行
        de = open_detail("pneverseen0004")
        pe = evidence_pills()
        check("过期无回执的执行判定是未确认（F2）", pe == ["是", "无回执", "未确认"], str(pe))
        check("过期无回执不写未送达（F2）",
              "未送达" not in de and "设备不会再执行" not in de)
        check("过期无回执明说是否领取无法确认（F2）",
              "设备是否领取过这条命令，接口没有记录，无法确认" in de)
        page.evaluate("""() => { const b = document.querySelector('#detailBody .cmdbox');
                                 if (b) { b.scrollIntoView({block: 'center'}); } }""")
        page.wait_for_timeout(150)
        assert_no_overflow(page, "设备详情（过期无回执）")
        shot(page, "detail-expired-evidence")

        open_detail("p3c84ab120002")
        page.evaluate("""() => { const b = document.querySelector('#detailBody .cmdbox');
                                 if (b) { b.scrollIntoView({block: 'center'}); } }""")
        page.wait_for_timeout(150)
        shot(page, "detail-evidence-three-levels")

        open_detail(long_id)
        page.evaluate("document.querySelector('#detailBody details').open = true")
        page.wait_for_timeout(100)
        adv = page.inner_text("#detailBody")
        check("高级信息默认折叠且展开后可见", "内部可用堆" in adv and "最大连续块" in adv)
        check("overview 未返回的诊断字段如实说明缺口", "没有把这些字段返回" in adv)
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        assert_no_overflow(page, "设备详情（高级信息展开）")
        shot(page, "detail-advanced")

        # ── 4. 日志 ────────────────────────────────────────
        page.evaluate("go('logs')")
        page.select_option("#logDev", "p3c84ab120001")
        page.click("#logBtn")
        page.wait_for_selector(".logline", timeout=10000)
        logs = page.inner_text("#view-logs")
        check("日志按级别分类", "错误" in logs and "警告" in logs and "信息" in logs)
        check("无 IDF 前缀的行归到其它而不是猜级别", "其它" in logs)
        check("设备上报内容按纯文本渲染", "<b>标签</b>" in logs)
        clamped = page.evaluate("document.querySelectorAll('.logline pre.clamp').length")
        check("超长日志默认折叠", clamped >= 1, "折叠 {} 行".format(clamped))
        assert_no_overflow(page, "日志列表")
        shot(page, "logs")

        page.click(".logline .chip")
        page.wait_for_timeout(120)
        check("长日志可展开全文",
              page.evaluate("document.querySelectorAll('.logline pre.clamp').length") == clamped - 1)
        assert_no_overflow(page, "日志展开全文")
        shot(page, "logs-expanded")

        before = len(requests_seen)
        page.fill("#logKey", "验签")
        page.wait_for_timeout(400)
        check("关键词筛选只在本地做，不回打接口", len(requests_seen) == before)
        check("筛选结果计数如实", "显示 1 / 已拉取 8 条" in page.inner_text("#logCount"),
              page.inner_text("#logCount"))
        shot(page, "logs-filtered")

        page.fill("#logKey", "绝不会命中的关键词")
        page.wait_for_timeout(400)
        check("空筛选结果有明确空态", "没有匹配的日志" in page.inner_text("#logList"))
        assert_no_overflow(page, "日志无匹配")
        shot(page, "logs-nomatch")

        page.fill("#logKey", "")
        page.wait_for_timeout(300)
        page.select_option("#logLimit", "500")
        page.select_option("#logDev", "p3c84ab120002")
        page.click("#logBtn")
        page.wait_for_selector(".logline", timeout=15000)
        many = page.evaluate("document.querySelectorAll('.logline').length")
        check("大量日志可渲染", many >= 200, "{} 行".format(many))
        assert_no_overflow(page, "大量日志")
        shot(page, "logs-many")

        page.select_option("#logDev", "pneverseen0004")
        page.click("#logBtn")
        page.wait_for_timeout(700)
        check("无日志设备显示空态", "该设备暂无日志" in page.inner_text("#logList"))
        assert_no_overflow(page, "日志空态")
        shot(page, "logs-empty")

        # ── 5. 版本与命令 ──────────────────────────────────
        page.evaluate("go('releases')")
        page.wait_for_timeout(200)
        rel = page.inner_text("#view-releases")
        check("版本状态用中文并区分候选/已批准/已撤销",
              "已批准" in rel and "候选" in rel and "已撤销" in rel)
        check("命令状态区分入队/已接受/已拒绝/过期无回执",
              all(k in rel for k in ("已入队", "设备已接受", "设备已拒绝", "已过期未回执")))
        check("命令列表不出现「未送达」这种推断", "未送达" not in rel)
        assert_no_overflow(page, "版本页")
        shot(page, "releases")

        page.evaluate("document.querySelectorAll('#view-releases details').forEach(d => d.open = true)")
        page.wait_for_timeout(150)
        check("OTA 恢复须知保留在页面上", "OTA_ATTEMPT_CONSUMED" in page.inner_text("#view-releases"))
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        assert_no_overflow(page, "版本页展开")
        shot(page, "releases-expanded")

        # ── 6. 空数据 ──────────────────────────────────────
        page.route("**/admin/overview", lambda route: route.fulfill(
            status=200, content_type="application/json",
            body='{"devices":[],"releases":[],"commands":[],"server_time":%d}' % int(time.time())))
        page.evaluate("go('devices')")
        page.evaluate("sync(true)")
        page.wait_for_timeout(800)
        check("无设备时给出解释而不是空白页", "还没有登记任何设备" in page.inner_text("#devList"))
        assert_no_overflow(page, "无设备空态")
        shot(page, "empty-devices")
        page.unroute("**/admin/overview")
        page.evaluate("sync(true)")          # 先把真实数据取回来，失败提示才盖在真数据上
        page.wait_for_selector(".item", timeout=8000)

        # ── 7. 请求失败与重试上限 ──────────────────────────
        # 先只制造一次失败，把中间态看清楚：第一次退避留 5 秒，够观察
        page.evaluate("window.BACKOFF_MS = [5000, 120, 120, 120]")
        page.route("**/admin/overview", lambda route: route.abort())
        page.evaluate("sync(false)")
        page.wait_for_timeout(400)
        banner = page.inner_text("#banner")
        check("失败时明示显示的是旧数据", "可能已经过期" in banner, banner[:70])
        check("失败时说明重试次数与上限", "第 1 次，最多 4 次" in banner, banner[:70])
        check("失败中途仍保留上次成功的数据", page.evaluate("S.overview !== null"))
        assert_no_overflow(page, "同步失败中")
        shot(page, "sync-failing")

        # 再把退避缩短，跑到重试上限
        page.evaluate("window.BACKOFF_MS = [120, 120, 120, 120]; sync(false);")
        page.wait_for_function("() => S.autoStopped === true", timeout=8000)
        fails_at_stop = page.evaluate("S.failCount")
        check("连续失败达上限后停止自动重试", fails_at_stop == 4, "failCount={}".format(fails_at_stop))
        check("停止后不再有定时器", page.evaluate("refreshTimer === null"))
        stop_mark = time.monotonic()
        page.wait_for_timeout(1500)
        extra = count_requests(lambda r: "/admin/overview" in r[1], stop_mark)
        check("停止自动重试后确实不再打接口", extra == 0, "{} 次".format(extra))
        check("停止时给出手动重试入口", "已停止自动重试" in page.inner_text("#banner"))
        assert_no_overflow(page, "同步失败停止重试")
        shot(page, "sync-stopped")

        page.unroute("**/admin/overview")
        page.click("#banner button")
        page.wait_for_timeout(900)
        check("手动重试可恢复", page.evaluate("S.failCount === 0 && S.overview !== null"))

        # ── 8. 数据过期提示 ────────────────────────────────
        page.evaluate("window.STALE_MS = 1000; stopTimers();")
        page.wait_for_timeout(1400)
        page.evaluate("tickClocks()")
        check("数据陈旧时给出过期提示", "可能已经过期" in page.inner_text("#banner"),
              page.inner_text("#banner")[:60])
        shot(page, "stale-data")
        page.evaluate("window.STALE_MS = 45000; startTimers();")

        # ── 9. 请求不堆积 ──────────────────────────────────
        def slow(route):
            time.sleep(1.0)
            route.continue_()

        page.route("**/admin/overview", slow)
        mark = time.monotonic()
        page.evaluate("for (let i = 0; i < 6; i++) { sync(false); }")
        page.wait_for_timeout(2200)
        n = count_requests(lambda r: "/admin/overview" in r[1], mark)
        check("连点/并发只发一个总览请求", n == 1, "{} 次".format(n))
        page.unroute("**/admin/overview")

        # ── 10. 前后台切换 ─────────────────────────────────
        page.evaluate("""() => {
          Object.defineProperty(document, 'hidden', {configurable: true, get: () => true});
          document.dispatchEvent(new Event('visibilitychange'));
        }""")
        hidden_mark = time.monotonic()
        check("切后台后定时器全部清掉",
              page.evaluate("refreshTimer === null && clockTimer === null"))
        page.wait_for_timeout(2000)
        bg = count_requests(lambda r: "/admin/" in r[1], hidden_mark)
        check("后台期间不再打接口", bg == 0, "{} 次".format(bg))

        fg_mark = time.monotonic()   # 请求在 dispatchEvent 里同步发出，计时点必须先取
        page.evaluate("""() => {
          Object.defineProperty(document, 'hidden', {configurable: true, get: () => false});
          document.dispatchEvent(new Event('visibilitychange'));
        }""")
        page.wait_for_timeout(1200)
        fg = count_requests(lambda r: "/admin/overview" in r[1], fg_mark)
        check("回前台立刻重新同步一次", fg == 1, "{} 次".format(fg))
        check("回前台后定时器恢复", page.evaluate("refreshTimer !== null && clockTimer !== null"))
        assert_no_overflow(page, "回前台后")
        shot(page, "resumed")

        # ── 11. 主动退出：本页唯一的另一个写请求，必须带 CSRF 与 Origin 才会通过 ──
        page.click("#logoutBtn")
        page.wait_for_selector("#view-login:not([hidden])", timeout=6000)
        check("退出后回到登录页", page.is_visible("#view-login"))
        check("退出有明确反馈", "已退出登录" in page.inner_text("#loginMsg"),
              page.inner_text("#loginMsg"))
        check("退出后定时器清干净",
              page.evaluate("refreshTimer === null && clockTimer === null"))
        check("退出后页面上不再留设备数据", "p3c84ab" not in page.inner_text("body"))
        logout_calls = [r for r in requests_seen if r[1].endswith("/admin/logout")]
        check("退出确实调用了服务端注销", len(logout_calls) == 1, str(len(logout_calls)))
        shot(page, "logged-out")

        page.fill("#u", "admin")
        page.fill("#p", PW)
        page.click("#loginBtn")
        page.wait_for_selector(".item", timeout=10000)
        check("退出后可以重新登录", page.is_visible("#view-devices"))

        # ── 12. 登录失效 ───────────────────────────────────
        page.route("**/admin/overview", lambda route: route.fulfill(
            status=401, content_type="application/json", body='{"detail":"unauthorized"}'))
        page.evaluate("sync(true)")
        page.wait_for_selector("#view-login:not([hidden])", timeout=6000)
        check("会话失效直接回登录页", page.is_visible("#view-login"))
        check("会话失效有明确提示", "登录已失效" in page.inner_text("#loginMsg"),
              page.inner_text("#loginMsg"))
        check("会话失效后不再自动重试",
              page.evaluate("refreshTimer === null && clockTimer === null"))
        check("会话失效后旧数据不再留在页面",
              "p3c84ab" not in page.inner_text("body"))
        assert_no_overflow(page, "登录失效")
        shot(page, "session-lost")
        page.unroute("**/admin/overview")

        # ── 13. 全局边界 ───────────────────────────────────
        writes = sorted({r[1].replace(BASE, "") for r in requests_seen if r[0] not in ("GET", "HEAD")})
        check("写请求只有登录与主动注销两种", writes == ["/admin/login", "/admin/logout"], str(writes))

        gets = sorted({r[1].replace(BASE, "").split("?")[0] for r in requests_seen if r[0] == "GET"})
        check("只访问了已核实的读接口", all(
            g.startswith("/admin/ui") or g == "/admin/overview" or g == "/admin/devices"
            or g.startswith("/admin/devices/") or g.endswith("favicon.ico") for g in gets), str(gets))

        store = page.evaluate("() => ({l: localStorage.length, s: sessionStorage.length})")
        check("凭据与会话不落 localStorage/sessionStorage", store["l"] == 0 and store["s"] == 0, str(store))

        csp = [m for m in console_bad if "Content Security Policy" in m or "CSP" in m]
        check("无 CSP 违规", not csp, str(csp[:2]))
        check("无未捕获脚本异常", not page_errors, str(page_errors[:2]))
        # 本测试故意 abort 过 /admin/overview，浏览器必然记一条资源加载失败，其余不允许
        other = [m for m in console_bad if "Failed to load resource" not in m]
        check("控制台无其它错误", not other, str(other[:2]))
        print("      （本测试故意制造的资源加载失败 {} 条，属预期）".format(len(console_bad) - len(other)))

        # ── 14. 多宽度扫一遍：竖屏 320–430、横屏、平板、桌面都不能横向溢出 ──
        page.fill("#u", "admin")
        page.fill("#p", PW)
        page.click("#loginBtn")
        page.wait_for_selector(".item", timeout=10000)
        for w, h, label in [(320, 720, "320 窄屏"), (360, 760, "360 基准"), (390, 844, "390"),
                            (414, 896, "414"), (430, 932, "430"), (760, 360, "横屏"),
                            (768, 1024, "平板"), (1280, 800, "桌面")]:
            page.set_viewport_size({"width": w, "height": h})
            for view in ("devices", "logs", "releases"):
                page.evaluate("v => go(v)", view)
                page.wait_for_timeout(80)
                r = no_overflow(page)
                check("无横向溢出 · {} · {}".format(label, view),
                      r["over"] <= 0 and not r["bad"],
                      "{}x{} 溢出 {}px {}".format(w, h, r["over"], r["bad"]))
            if w in (360, 430, 768):
                page.evaluate("go('devices')")
                page.wait_for_timeout(80)
                shot(page, "width-{}".format(w))
        page.set_viewport_size({"width": 360, "height": 760})

        ctx.close()
        browser.close()

    failed = [r for r in results if not r[1]]
    print("\n合计 {} 项，通过 {} 项，失败 {} 项".format(
        len(results), len(results) - len(failed), len(failed)))
    for name, _, detail in failed:
        print("  FAIL: {} {}".format(name, detail))
    print("截图目录：{}".format(SHOTS))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
