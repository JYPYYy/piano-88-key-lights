#!/usr/bin/env python3
"""管理页静态约束测试。

纯离线：只导入 app.ui 这一个模块，不连数据库、不起服务、不发网络请求，
因此可以和现有测试一起跑而不会互相污染环境变量或 DB。

守的是几条不能靠"看一眼页面"发现的红线：
只读边界、不落盘凭据、不引外部资源、只用真实接口、不在无证据时说升级成功。

用法：python -m pytest server/tests/test_admin_ui.py -q
"""
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.ui import ADMIN_PAGE_HTML as PAGE  # noqa: E402


def script_body() -> str:
    """取出 <script> 里的 JS，避免把说明文字当代码来断言。"""
    m = re.search(r"<script>(.*)</script>", PAGE, re.S)
    assert m, "页面必须有内联脚本"
    return m.group(1)


def code_lines() -> str:
    """去掉 // 行注释后的 JS。注释里出现的字样不算实现。"""
    out = []
    for line in script_body().splitlines():
        out.append(re.sub(r"//.*$", "", line))
    return "\n".join(out)


# ---------- 凭据不落盘 ----------

@pytest.mark.parametrize("api", ["localStorage", "sessionStorage", "indexedDB", "document.cookie ="])
def test_no_client_side_credential_storage(api):
    assert api not in code_lines(), "凭据与会话状态不得写入浏览器持久化存储：" + api


def test_csrf_lives_in_a_plain_variable():
    js = code_lines()
    assert "var csrf = null;" in js
    # 登录成功后只赋给内存变量，别处不得再落地
    assert js.count("csrf =") == 3, "csrf 只应在初始化、登录成功、会话失效三处赋值"


def test_password_field_is_cleared_after_use():
    js = code_lines()
    assert '$("p").value = "";' in js


# ---------- 只读边界 ----------

FORBIDDEN_ENDPOINTS = [
    "/approve",
    "/revoke",
    "/rotate-secret",
    "/disable",
    "/releases\"",
    "/commands",
]


@pytest.mark.parametrize("path", FORBIDDEN_ENDPOINTS)
def test_no_mutating_device_or_release_endpoints(path):
    assert path not in PAGE, "页面不得提供发布/撤销/轮换/下发/停用入口：" + path


def test_only_verified_endpoints_are_called():
    used = set(re.findall(r'api\(\s*"(/[^"]*)"', script_body()))
    used |= set(re.findall(r'api\(\s*"(/[^"]+)"\s*\+', script_body()))
    assert used == {"/admin/overview", "/admin/devices", "/admin/login", "/admin/logout",
                    "/admin/devices/"}, used


def test_only_login_and_logout_use_non_get():
    """唯一的两个写请求必须是登录和主动注销，别的都只能是 GET。"""
    posts = re.findall(r'api\("([^"]+)"[^;]*?method:\s*"POST"', script_body(), re.S)
    assert sorted(posts) == ["/admin/login", "/admin/logout"], posts


# ---------- 不引外部资源（服务端 CSP 是 default-src 'none'） ----------

@pytest.mark.parametrize("token", ["http://", "https://", "//cdn", "<img", "<iframe",
                                   "<link ", "url(", "@import", "<form"])
def test_no_external_or_blocked_resources(token):
    assert token not in PAGE, "CSP 只允许内联样式与脚本，不得引用外部资源：" + token


def test_no_inline_event_handler_attributes():
    assert not re.search(r"\son[a-z]+\s*=\s*[\"']", PAGE), "事件一律用 addEventListener 绑定"


def test_no_innerhtml_assignment():
    assert "innerHTML" not in PAGE, "所有数据必须走 textContent，杜绝把设备上报内容当 HTML 解析"


# ---------- 手机端基本要求 ----------

def test_mobile_viewport_and_language():
    assert 'name="viewport"' in PAGE and "width=device-width" in PAGE
    assert 'lang="zh-CN"' in PAGE


def test_touch_targets_are_at_least_44px():
    style = re.search(r"<style>(.*)</style>", PAGE, re.S).group(1)
    m = re.search(r"\nbutton\{[^}]*min-height:(\d+)px", style)
    assert m and int(m.group(1)) >= 44, "主按钮触区不得小于 44px"
    m2 = re.search(r"input,select\{[^}]*min-height:(\d+)px", style)
    assert m2 and int(m2.group(1)) >= 44


def test_state_is_not_conveyed_by_colour_alone():
    js = code_lines()
    for word in ["在线", "离线", "已停用"]:
        assert word in js, "状态必须有文字，不能只靠颜色区分：" + word


# ---------- 不编造状态 ----------

def test_no_fabricated_progress():
    """接口不回传升级进度，页面就不能有任何进度条或百分比。"""
    js = code_lines()
    assert "progress" not in js.lower()
    assert "<progress" not in PAGE and "role=\"progressbar\"" not in PAGE
    assert not re.search(r"\+\s*\"\s*%\"", js), "不得把任何数字拼成百分比展示"
    assert "不显示任何百分比进度条" in PAGE, "必须明确说明为什么没有进度条"


def test_update_evidence_has_three_independent_levels():
    """请求成功 / 设备已收到 / 设备实际执行必须分开取证。"""
    for label in ["请求成功", "设备已收到", "设备实际执行"]:
        assert label in PAGE, label
    js = code_lines()
    # 第③行只认设备回执：rejected 才判"未执行"，其余一律"未确认"。
    # 心跳的版本/槽/OTA 状态只作为"参考"一行摆出来，不参与执行结论。
    assert "d.app_version" in js and "ota_state" in js
    assert "参考 · 最后心跳" in PAGE


def test_unknown_and_unreported_are_distinguished():
    assert "接口未提供" in PAGE
    assert "设备未上报" in PAGE
    assert "从未上报" in PAGE


def test_online_window_matches_server_comment():
    m = re.search(r"var ONLINE_WINDOW_S = (\d+);", script_body())
    assert m and int(m.group(1)) == 300, "在线判定窗口必须与服务端注释的 5 分钟一致"


# ---------- 刷新与重试 ----------

def test_retry_is_bounded():
    js = code_lines()
    m = re.search(r"var BACKOFF_MS = \[([^\]]+)\]", js)
    assert m, "必须有显式退避表"
    delays = [int(x.strip()) for x in m.group(1).split(",")]
    assert 2 <= len(delays) <= 8, "重试次数必须有上限"
    assert delays == sorted(delays), "退避必须递增"
    assert "MAX_FAILS = BACKOFF_MS.length" in js
    assert "S.autoStopped = true" in js


def test_single_timer_pair_and_inflight_guard():
    js = code_lines()
    assert js.count("setInterval(") == 1, "只允许一个 DOM 刷新定时器"
    assert "if (inflight) { return Promise.resolve(); }" in js, "必须有在途请求去重"
    assert "clearTimeout(refreshTimer)" in js and "clearInterval(clockTimer)" in js


def test_background_and_foreground_are_handled():
    js = code_lines()
    assert 'addEventListener("visibilitychange"' in js
    assert 'addEventListener("pageshow"' in js
    assert 'addEventListener("pagehide"' in js
    assert "document.hidden" in js


def test_requests_have_a_timeout():
    js = code_lines()
    assert "AbortController" in js and "REQ_TIMEOUT_MS" in js


# ---------- 独立验收 F1–F7 的静态护栏 ----------
# 语义正确性由 server/tests/ui_state_check.py 的行为测试保证；
# 这里只钉住几条"改回去就会立刻红"的形状，防回归用，不替代行为测试。

def test_no_undelivered_claim():
    """expired 只说明服务端没收到回执，不能推出"未送达"或"设备不会再执行"。"""
    assert "未送达" not in PAGE
    assert "设备不会再执行" not in PAGE


def test_execution_verdict_does_not_read_ota_state():
    """第③行只能来自设备回执，不能拿 ota_state / 版本相等推执行成功。"""
    js = code_lines()
    body = js[js.index("function renderCmdEvidence"):]
    body = body[:body.index("\n}\n")]
    verdict = body[body.index("var s3 ="):body.index('evi(ul, "③"')]
    assert "ota_state" not in verdict and "otaN" not in verdict, verdict
    assert "running === target" not in verdict, verdict
    assert "未确认" in verdict


def test_session_generation_guard():
    """注销/401 换代号，迟到的响应必须被丢掉。"""
    js = code_lines()
    assert "S.gen" in js
    assert js.count("gen !== S.gen") >= 4, js.count("gen !== S.gen")
    assert "S.gen += 1;" in js


def test_inflight_requests_are_abortable():
    js = code_lines()
    assert "liveAborts" in js and "abortAllRequests()" in js
    assert "abortAllRequests();" in js[js.index("function sessionLost"):]


def test_timeout_covers_the_whole_chain():
    """超时不能只盖 headers；必须让整条链（含读 body）都能落地。"""
    js = code_lines()
    assert "Promise.race" in js
    assert "deadline" in js


def test_render_applies_staleness_at_paint_time():
    js = code_lines()
    assert js.count("agedAge(") >= 4, js.count("agedAge(")
    assert "performance.now" in js, "陈旧时长要用单调时钟，避免本机校时回拨"


def test_generation_is_checked_before_touching_inflight():
    """旧会话的迟到回调不能释放新会话的 inflight / loading：先判代号，再动状态。"""
    js = code_lines()
    ordered = 'if (gen !== S.gen) { return; }\n    inflight = false; S.loading = false;'
    assert js.count(ordered) == 2, "sync 的成功与失败回调都必须先判代号"
    reversed_ = 'inflight = false; S.loading = false;\n    if (gen !== S.gen)'
    assert reversed_ not in js, "不得先释放去重标志再判代号"


def test_log_requests_carry_a_batch_number():
    """会话代号 + 设备 ID 挡不住 A→B→A；日志必须有独立的请求批次号。"""
    js = code_lines()
    assert "logsSeq" in js and "invalidateLogRequests" in js
    body = js[js.index("function loadLogs()"):]
    body = body[:body.index("\n}\n")]
    assert "var batch = logsSeq;" in body
    assert "batch !== logsSeq" in body, "批次号必须参与新旧判定"
    # stale() 同时被成功与失败两个回调调用
    assert body.count("if (stale()) { return; }") == 2, \
        "成功和失败回调都要校验批次"
    # 换设备与新拉取都要让旧批次作废
    assert "invalidateLogRequests();" in body
    assert "invalidateLogRequests();" in js[js.index('$("logDev").addEventListener'):]


def test_abort_registry_supports_per_kind_cancel():
    js = code_lines()
    assert "abortByTag" in js
    assert 'tag: "logs"' in js
    assert "delete opts.tag;" in js, "tag 是内部字段，不能进 fetch 的 init"


def test_session_loss_is_handled_without_retry():
    js = code_lines()
    assert "err.status === 401" in js
    assert "sessionLost(" in js
    assert "登录已失效" in PAGE


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
