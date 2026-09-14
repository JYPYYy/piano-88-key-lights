#!/usr/bin/env python3
"""回环权限与输入负例测试。

对照补充执行说明 7.2 逐项留证。只打本项目自己的回环实例，
不扫描任何其它站点。纯标准库实现，不额外引入测试依赖。

用法：PIANO_TEST_BASE=http://127.0.0.1:9310 python3 tests/loopback_negative.py
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

BASE = os.environ.get("PIANO_TEST_BASE", "http://127.0.0.1:9310")
ORIGIN = BASE

results = []


def _lower(headers) -> Dict[str, str]:
    """HTTP 头大小写不敏感；统一转小写，避免因大小写把正确响应误判成缺失。"""
    return {k.lower(): v for k, v in headers.items()}


def call(
    method: str,
    path: str,
    body: Optional[Any] = None,
    headers: Optional[Dict[str, str]] = None,
    raw_body: Optional[bytes] = None,
) -> Tuple[int, str, Dict[str, str]]:
    """返回 (状态码, 响应文本, 响应头)。网络层失败用 0 表示。"""
    data = raw_body
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8", "replace"), _lower(resp.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace"), _lower(e.headers)
    except Exception as e:  # noqa: BLE001
        return 0, str(e), {}


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print("{}  {}  {}".format("PASS" if ok else "FAIL", name, detail))


def admin_login(password: str) -> Tuple[Optional[str], Optional[str]]:
    status, text, headers = call(
        "POST",
        "/admin/login",
        {"username": os.environ.get("PIANO_ADMIN_USER", "admin"), "password": password},
        {"Origin": ORIGIN},
    )
    if status != 200:
        return None, None
    cookie = headers.get("set-cookie", "").split(";")[0]
    return cookie, json.loads(text)["csrf_token"]


def admin(method: str, path: str, cookie: str, csrf: str, body: Any = None,
          extra: Optional[Dict[str, str]] = None) -> Tuple[int, str, Dict[str, str]]:
    hdrs = {"Cookie": cookie, "X-CSRF-Token": csrf, "Origin": ORIGIN}
    hdrs.update(extra or {})
    return call(method, path, body, hdrs)


def device_token(device_id: str, secret: str, board: str) -> Optional[str]:
    status, text, _ = call(
        "POST",
        "/api/v1/device/token",
        {"device_id": device_id, "secret": secret, "board": board, "app_version": "0.1.0"},
    )
    if status != 200:
        return None
    return json.loads(text)["access_token"]


def main() -> int:
    admin_pw = os.environ.get("PIANO_TEST_ADMIN_PASS")
    if not admin_pw:
        print("需要 PIANO_TEST_ADMIN_PASS 环境变量（测试实例的管理员口令）", file=sys.stderr)
        return 2

    board = "esp32s3-zero-4mb"

    # ---- 健康检查 ----
    status, _, headers = call("GET", "/healthz")
    check("服务可达 /healthz=200", status == 200, "status={}".format(status))
    check("响应带 Cache-Control: no-store", headers.get("cache-control") == "no-store",
          headers.get("cache-control", "缺失"))

    # ---- 未认证设备接口 ----
    for path in ("/api/v1/device/update/manifest",):
        status, text, _ = call("GET", path)
        is_json = text.strip().startswith("{")
        check("未带设备凭据访问 {} 返回 401".format(path), status == 401, "status={}".format(status))
        check("被拒响应是 JSON 而不是人类登录 HTML/302", is_json and status != 302, text[:60])

    status, _, _ = call("POST", "/api/v1/device/heartbeat", {"device_id": "x"})
    check("未带凭据心跳被拒", status == 401, "status={}".format(status))

    # ---- 伪造/过期令牌 ----
    status, _, _ = call("GET", "/api/v1/device/update/manifest",
                        headers={"Authorization": "Bearer forged-token-aaaaaaaaaaaa"})
    check("伪造令牌被拒", status == 401, "status={}".format(status))

    # ---- 管理员登录与 CSRF/Origin ----
    status, _, _ = call("GET", "/admin/overview")
    check("未登录访问管理总览被拒", status == 401, "status={}".format(status))

    cookie, csrf = admin_login(admin_pw)
    check("管理员登录成功且拿到会话 Cookie", bool(cookie) and bool(csrf), cookie[:14] + "…" if cookie else "无 Cookie")
    if not cookie or not csrf:
        return 1

    status, _, _ = call("POST", "/admin/devices", {"device_id": "pnocsrf00001"},
                        {"Cookie": cookie, "Origin": ORIGIN})
    check("Cookie 写请求缺 CSRF 被拒 401", status == 401, "status={}".format(status))

    status, _, _ = call("POST", "/admin/devices", {"device_id": "pbadorigin01"},
                        {"Cookie": cookie, "X-CSRF-Token": csrf, "Origin": "https://evil.example"})
    check("错误 Origin 的写请求被拒 403", status == 403, "status={}".format(status))

    status, _, _ = call("POST", "/admin/devices", {"device_id": "pnoorigin001"},
                        {"Cookie": cookie, "X-CSRF-Token": csrf})
    check("缺 Origin/Referer 的写请求被拒 403", status == 403, "status={}".format(status))

    # ---- 登记两台设备，验证跨设备越权 ----
    dev_a = "ptestaaaa0001"
    dev_b = "ptestbbbb0002"
    status, text, _ = admin("POST", "/admin/devices", cookie, csrf, {"device_id": dev_a, "board": board})
    check("登记设备 A", status == 200, "status={}".format(status))
    secret_a = json.loads(text)["secret"] if status == 200 else ""
    status, text, _ = admin("POST", "/admin/devices", cookie, csrf, {"device_id": dev_b, "board": board})
    check("登记设备 B", status == 200, "status={}".format(status))
    secret_b = json.loads(text)["secret"] if status == 200 else ""

    status, _, _ = admin("POST", "/admin/devices", cookie, csrf, {"device_id": dev_a, "board": board})
    check("重复登记同一设备返回 409", status == 409, "status={}".format(status))

    tok_a = device_token(dev_a, secret_a, board)
    check("设备 A 用正确密钥换到令牌", tok_a is not None)

    check("错误密钥换令牌被拒", device_token(dev_a, "wrong-secret-value", board) is None)
    check("未登记设备换令牌被拒", device_token("pnotexist0001", secret_a, board) is None)
    check("板型不符换令牌被拒", device_token(dev_a, secret_a, "esp32c3-other") is None)

    if tok_a:
        auth_a = {"Authorization": "Bearer " + tok_a}
        status, _, _ = call("POST", "/api/v1/device/logs",
                            {"device_id": dev_b, "dropped": 0, "lines": ["越权尝试"]}, auth_a)
        check("设备 A 冒用 B 的 device_id 写日志被拒 403", status == 403, "status={}".format(status))

        status, _, _ = call("POST", "/api/v1/device/heartbeat", {"device_id": dev_b}, auth_a)
        check("设备 A 冒用 B 的 device_id 心跳被拒 403", status == 403, "status={}".format(status))

        status, _, _ = call("GET", "/admin/overview", headers=auth_a)
        check("设备令牌访问管理接口被拒", status == 401, "status={}".format(status))

        status, _, _ = call("POST", "/api/v1/device/heartbeat", {"device_id": dev_a}, auth_a)
        check("设备 A 正常心跳成功", status == 200, "status={}".format(status))

        status, _, _ = call("GET", "/api/v1/device/update/manifest", headers=auth_a)
        check("无已批准版本时 manifest 返回 404", status == 404, "status={}".format(status))

        status, _, _ = call("GET", "/api/v1/device/update/image/..%2F..%2Fetc%2Fpasswd",
                            headers=auth_a)
        check("镜像下载路径遍历被拒", status in (400, 404), "status={}".format(status))

        status, _, _ = call("GET", "/api/v1/device/update/image/0.0.0-nonexist", headers=auth_a)
        check("未批准/不存在版本不可下载", status == 404, "status={}".format(status))

        # 超大请求体
        big = b'{"device_id":"' + dev_a.encode() + b'","dropped":0,"lines":["' + b"A" * 70000 + b'"]}'
        status, _, _ = call("POST", "/api/v1/device/logs", None, dict(auth_a, **{"Content-Type": "application/json"}), raw_body=big)
        check("超大请求体被拒 413", status == 413, "status={}".format(status))

    # ---- 停用设备后令牌立即失效 ----
    if tok_a:
        status, _, _ = admin("POST", "/admin/devices/{}/disable".format(dev_a), cookie, csrf, {})
        check("停用设备 A", status == 200, "status={}".format(status))
        status, _, _ = call("POST", "/api/v1/device/heartbeat", {"device_id": dev_a},
                            {"Authorization": "Bearer " + tok_a})
        check("撤销后旧令牌立即失效（不等自然过期）", status in (401, 403), "status={}".format(status))
        check("被停用设备无法再换新令牌", device_token(dev_a, secret_a, board) is None)

    # ---- 命令白名单与幂等 ----
    status, _, _ = admin("POST", "/admin/devices/{}/commands".format(dev_b), cookie, csrf,
                         {"type": "exec_shell", "param": "rm -rf /"})
    check("白名单外命令被拒 400", status == 400, "status={}".format(status))

    status, _, _ = admin("POST", "/admin/devices/{}/commands".format(dev_b), cookie, csrf,
                         {"type": "set_log_level", "param": "verbose"})
    check("白名单外日志级别被拒 400", status == 400, "status={}".format(status))

    status, _, _ = admin("POST", "/admin/devices/{}/commands".format(dev_b), cookie, csrf,
                         {"type": "apply_update", "param": "9.9.9"})
    check("指向未批准版本的更新命令被拒 400", status == 400, "status={}".format(status))

    idem = {"Idempotency-Key": "test-key-001"}
    body_once = {"type": "status", "param": "", "ttl_s": 600}
    s1, t1, _ = admin("POST", "/admin/devices/{}/commands".format(dev_b), cookie, csrf, body_once, idem)
    s2, t2, _ = admin("POST", "/admin/devices/{}/commands".format(dev_b), cookie, csrf, body_once, idem)
    same = (s1 == 200 and s2 == 200 and json.loads(t1).get("command_id") == json.loads(t2).get("command_id"))
    check("同幂等键同内容只产生一次副作用", same, "s1={} s2={}".format(s1, s2))

    s3, _, _ = admin("POST", "/admin/devices/{}/commands".format(dev_b), cookie, csrf,
                     {"type": "status", "param": "different", "ttl_s": 600}, idem)
    check("同幂等键不同内容返回 409 冲突", s3 == 409, "status={}".format(s3))

    # ---- 登录失败退避 ----
    codes = []
    for _ in range(7):
        st, _, _ = call("POST", "/admin/login",
                        {"username": os.environ.get("PIANO_ADMIN_USER", "admin"),
                         "password": "definitely-wrong-password"},
                        {"Origin": ORIGIN})
        codes.append(st)
    check("连续错误口令触发 429 退避", 429 in codes, "codes={}".format(codes))

    # ---- 注销后会话失效 ----
    status, _, _ = admin("POST", "/admin/logout", cookie, csrf, {})
    check("注销成功", status == 200, "status={}".format(status))
    status, _, _ = call("GET", "/admin/overview", headers={"Cookie": cookie})
    check("注销后旧会话不可用", status == 401, "status={}".format(status))

    failed = [r for r in results if not r[1]]
    print("\n合计 {} 项，通过 {} 项，失败 {} 项".format(len(results), len(results) - len(failed), len(failed)))
    for name, _, detail in failed:
        print("  FAIL: {} {}".format(name, detail))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
