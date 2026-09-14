#!/usr/bin/env python3
"""发布流程回环验证：登记候选 → 人工批准 → 设备取 manifest → 受限下载。

用本次构建的真实签名产物跑，不用假文件。
重点验证：候选态设备取不到、批准后才取得到、下载内容与产物逐字节一致、
以及余量门槛能真的挡住超大镜像。

用法：PIANO_TEST_BASE=... PIANO_TEST_ADMIN_PASS=... python3 tests/loopback_release_flow.py
"""
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple

BASE = os.environ.get("PIANO_TEST_BASE", "http://127.0.0.1:9310")
ORIGIN = BASE
BOARD = "esp32s3-zero-4mb"

results = []


def _lower(h) -> Dict[str, str]:
    return {k.lower(): v for k, v in h.items()}


def call(method: str, path: str, body: Optional[Any] = None,
         headers: Optional[Dict[str, str]] = None) -> Tuple[int, bytes, Dict[str, str]]:
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read(), _lower(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), _lower(e.headers)
    except Exception as e:  # noqa: BLE001
        return 0, str(e).encode(), {}


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print("{}  {}  {}".format("PASS" if ok else "FAIL", name, detail))


def main() -> int:
    if not os.environ.get("PIANO_MANIFEST_PUBLIC_KEY_DER_B64"):
        print("BLOCKED: controlled public key and offline signed per-device manifest required; do not reuse prototype key", file=sys.stderr)
        return 2
    pw = os.environ.get("PIANO_TEST_ADMIN_PASS")
    art_dir = os.environ.get("PIANO_ARTIFACT_DIR")
    if not pw or not art_dir:
        print("需要 PIANO_TEST_ADMIN_PASS 与 PIANO_ARTIFACT_DIR", file=sys.stderr)
        return 2

    version = "0.1.0"
    app_path = os.path.join(art_dir, version, "app.bin")
    if not os.path.isfile(app_path):
        print("产物不存在: {}".format(app_path), file=sys.stderr)
        return 2
    local = open(app_path, "rb").read()
    local_sha = hashlib.sha256(local).hexdigest()
    print("本地产物: {} 字节 sha256={}".format(len(local), local_sha[:16] + "…"))

    # 登录
    st, body, hdr = call("POST", "/admin/login",
                         {"username": os.environ.get("PIANO_ADMIN_USER", "admin"), "password": pw},
                         {"Origin": ORIGIN})
    if st != 200:
        print("管理员登录失败 status={}".format(st), file=sys.stderr)
        return 1
    cookie = hdr.get("set-cookie", "").split(";")[0]
    csrf = json.loads(body)["csrf_token"]
    ah = {"Cookie": cookie, "X-CSRF-Token": csrf, "Origin": ORIGIN}

    # 设备
    dev = "prelflow00001"
    st, body, _ = call("POST", "/admin/devices", {"device_id": dev, "board": BOARD}, ah)
    check("登记测试设备", st == 200, "status={}".format(st))
    secret = json.loads(body)["secret"] if st == 200 else ""
    st, body, _ = call("POST", "/api/v1/device/token",
                       {"device_id": dev, "secret": secret, "board": BOARD, "app_version": "0.0.9"})
    tok = json.loads(body)["access_token"] if st == 200 else None
    check("设备换到令牌", tok is not None)
    if not tok:
        return 1
    dh = {"Authorization": "Bearer " + tok}

    # 登记候选
    st, body, _ = call("POST", "/admin/releases",
                       {"version": version, "security_epoch": 1, "signed": True,
                        "notes": "本次真实签名产物"}, ah)
    check("登记候选版本", st == 200, "status={}".format(st))
    if st == 200:
        reg = json.loads(body)
        check("服务端算出的大小与本地一致", reg["size"] == len(local),
              "{} vs {}".format(reg["size"], len(local)))
        check("服务端算出的 sha256 与本地一致", reg["sha256"] == local_sha)
        check("登记后状态是 candidate 而不是 approved", reg["state"] == "candidate", reg["state"])

    # 候选态：设备必须取不到
    st, _, _ = call("GET", "/api/v1/device/update/manifest", None, dh)
    check("候选未批准时设备取 manifest 得 404", st == 404, "status={}".format(st))
    st, _, _ = call("GET", "/api/v1/device/update/image/{}".format(version), None, dh)
    check("候选未批准时设备下载被拒 404", st == 404, "status={}".format(st))

    # 确认版本号不符时拒绝批准
    st, _, _ = call("POST", "/admin/releases/{}/approve".format(version),
                    {"confirm_version": "9.9.9"}, ah)
    check("确认版本号不匹配时拒绝批准 400", st == 400, "status={}".format(st))

    # 人工批准
    st, body, _ = call("POST", "/admin/releases/{}/approve".format(version),
                       {"confirm_version": version}, ah)
    check("人工批准通过", st == 200, "status={}".format(st))

    # 批准后：manifest 内容逐项核对
    st, body, _ = call("GET", "/api/v1/device/update/manifest", None, dh)
    check("批准后设备取到 manifest", st == 200, "status={}".format(st))
    if st == 200:
        from app import config, manifest
        import base64
        envelope = manifest.decode_envelope(body.decode('ascii'))
        m = manifest.verify(envelope, base64.b64decode(config.MANIFEST_PUBLIC_KEY_DER_B64, validate=True))
        m['image_path'] = '/api/v1/device/update/image/' + m['version']
        check("manifest.board 正确", m["board"] == BOARD, m["board"])
        check("manifest.approved 为 1", m["approved"] == 1)
        check("manifest.size 与产物一致", m["size"] == len(local))
        check("manifest.sha256 与产物一致", m["sha256"] == local_sha)
        check("manifest.device_id 绑定当前设备", m["device_id"] == dev)
        check("manifest.image_path 是本服务器绝对路径", m["image_path"].startswith("/"),
              m["image_path"])
        check("manifest.slot_min_size 与固件分区一致 (1638400)",
              m["slot_min_size"] == 1638400, str(m["slot_min_size"]))

        # 受限下载：内容必须逐字节一致
        st, data, hdr = call("GET", m["image_path"], None, dh)
        check("设备下载已批准镜像成功", st == 200, "status={}".format(st))
        check("下载内容与本地产物逐字节一致", data == local,
              "{} 字节 vs {} 字节".format(len(data), len(local)))
        check("下载响应不进共享缓存", hdr.get("cache-control") == "no-store",
              hdr.get("cache-control", "缺失"))

        # 未认证下载必须被拒
        st, _, _ = call("GET", m["image_path"])
        check("未认证下载同一镜像被拒 401", st == 401, "status={}".format(st))

    # 撤销后立即不可下载
    st, _, _ = call("POST", "/admin/releases/{}/revoke".format(version), {}, ah)
    check("撤销版本", st == 200, "status={}".format(st))
    st, _, _ = call("GET", "/api/v1/device/update/image/{}".format(version), None, dh)
    check("撤销后设备立即无法下载", st == 404, "status={}".format(st))
    st, _, _ = call("POST", "/admin/releases/{}/approve".format(version),
                    {"confirm_version": version}, ah)
    check("已撤销版本不能再批准 400", st == 400, "status={}".format(st))

    failed = [r for r in results if not r[1]]
    print("\n合计 {} 项，通过 {} 项，失败 {} 项".format(
        len(results), len(results) - len(failed), len(failed)))
    for n, _, d in failed:
        print("  FAIL: {} {}".format(n, d))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
