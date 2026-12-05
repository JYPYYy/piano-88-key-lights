#!/usr/bin/env python3
"""给隔离的测试实例灌 UI 验收夹具。ui_browser_check.py 依赖这批固定数据。

数据基本都走真实接口路径产生：登记设备 → 换令牌 → 心跳 → 上传日志 → 命令 ACK，
因此覆盖的是服务端真实会写出来的状态，不是编出来的 JSON。
唯一直接写库的是 releases 三行（approved / candidate / revoked）——
走 /admin/releases/{v}/approve 需要真实的逐设备离线签名授权，那属于签名流程，测试不碰。

这是测试夹具，不是真实发布，也不是真实设备。

安全前提：必须显式给 PIANO_DB_PATH，脚本拒绝落到默认库上，避免误灌到 server/data。

用法：
  PIANO_DB_PATH=<隔离测试库> PIANO_TEST_BASE=http://127.0.0.1:9310 \
  PIANO_TEST_ADMIN_PASS=<测试口令> python server/tests/seed_ui_fixture.py
"""
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request

BASE = os.environ.get("PIANO_TEST_BASE", "http://127.0.0.1:9310")
ORIGIN = BASE
BOARD = "esp32s3-zero-4mb"

LONG_ID = "plong-device-name-for-overflow-check-" + "0" * 22   # 59 字符，逼近 64 上限
DEVICES = [
    ("p3c84ab120001", True),
    ("p3c84ab120002", True),
    (LONG_ID, True),
    ("pneverseen0004", False),     # 登记后从不上线：seconds_since_seen 为 null
    ("pdisabled00005", True),
]


def call(method, path, body=None, headers=None):
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(BASE + path, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "replace"), \
                   {k.lower(): v for k, v in r.headers.items()}
    except urllib.error.HTTPError as e:
        try:
            payload = e.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001  Windows 上服务端可能先关连接
            payload = ""
        return e.code, payload, {k.lower(): v for k, v in e.headers.items()}
    except Exception as e:  # noqa: BLE001
        return 0, str(e), {}


def main():
    db = os.environ.get("PIANO_DB_PATH")
    pw = os.environ.get("PIANO_TEST_ADMIN_PASS")
    if not db:
        print("拒绝执行：必须显式给 PIANO_DB_PATH，不能灌到默认库上", file=sys.stderr)
        return 2
    if not pw:
        print("需要 PIANO_TEST_ADMIN_PASS（隔离测试实例的管理员口令）", file=sys.stderr)
        return 2
    print("目标测试库：{}".format(db))
    print("目标实例：  {}".format(BASE))

    st, tx, hd = call("POST", "/admin/login",
                      {"username": os.environ.get("PIANO_ADMIN_USER", "admin"), "password": pw},
                      {"Origin": ORIGIN})
    if st != 200:
        print("管理员登录失败 status={} {}".format(st, tx[:120]), file=sys.stderr)
        return 1
    cookie = hd["set-cookie"].split(";")[0]
    csrf = json.loads(tx)["csrf_token"]
    ah = {"Cookie": cookie, "X-CSRF-Token": csrf, "Origin": ORIGIN}
    print("管理员登录成功")

    secrets = {}
    for dev, _ in DEVICES:
        st, tx, _ = call("POST", "/admin/devices", {"device_id": dev, "board": BOARD}, ah)
        if st == 200:
            secrets[dev] = json.loads(tx)["secret"]
        elif st == 409:
            print("\n这个库已经灌过了。夹具不做增量修补：请停掉服务、删掉测试库文件"
                  "（含 -wal / -shm）、重启服务后再跑一次。", file=sys.stderr)
            return 2
        else:
            print("登记设备失败 {} status={} {}".format(dev, st, tx[:120]), file=sys.stderr)
            return 1
    print("已登记 {} 台设备".format(len(secrets)))

    def token(dev):
        st, tx, _ = call("POST", "/api/v1/device/token",
                         {"device_id": dev, "secret": secrets[dev], "board": BOARD,
                          "app_version": "0.1.0"})
        assert st == 200, (dev, st, tx)
        return json.loads(tx)["access_token"]

    def heartbeat(dev, tok, **over):
        body = dict(device_id=dev, board=BOARD, app_version="0.1.0", idf_version="v5.3.1",
                    chip="ESP32-S3", chip_revision=2, flash_bytes=4194304, psram_bytes=0,
                    heap_internal_free=214528, heap_internal_min_ever=181240,
                    heap_largest_block=110592, heap_psram_free=0, reset_reason=1,
                    slot="ota_0", ota_state=2, uptime_s=4231, wifi_rssi=-58,
                    wifi_disconnects=1, log_pending=0, log_dropped=0)
        body.update(over)
        st, tx, _ = call("POST", "/api/v1/device/heartbeat", body,
                         {"Authorization": "Bearer " + tok})
        assert st == 200, (dev, st, tx)

    toks = {dev: token(dev) for dev, seen in DEVICES if seen}

    # 四种 OTA 槽状态：VALID / PENDING_VERIFY / 读不出(-1) / INVALID
    heartbeat("p3c84ab120001", toks["p3c84ab120001"], app_version="0.1.0", slot="ota_0", ota_state=2)
    heartbeat("p3c84ab120002", toks["p3c84ab120002"], app_version="0.1.1", slot="ota_1", ota_state=1,
              heap_internal_free=198744, heap_largest_block=98304, wifi_rssi=-71,
              wifi_disconnects=4, log_dropped=17)
    heartbeat(LONG_ID, toks[LONG_ID], app_version="0.1.0", slot="ota_0", ota_state=-1, wifi_rssi=-83)
    heartbeat("pdisabled00005", toks["pdisabled00005"], app_version="0.0.9", slot="ota_1",
              ota_state=3)
    print("心跳已上报")

    # 日志：各级别、无 IDF 前缀的行、含引号与标签的行、贴着 512 上限的超长行
    long_line = ("W (884213) piano.ota: !!! 下载中断，保留 A 槽运行；" + "重试上下文 " * 40)[:500]
    lines = [
        "I (1024) piano.main: === 启动完成 version=0.1.0 slot=ota_0",
        "I (1090) piano.wifi: +++ 已连接 rssi=-58",
        "W (2201) piano.cloud: !!! 心跳失败 status=0",
        "E (3310) piano.ota: !!! manifest 验签失败，拒绝激活",
        "I (3400) piano.main: [state] 进入空闲",
        "没有 IDF 前缀的一行，用来验证未分级归到其它",
        'I (3500) piano.cfg: 引号 " 与反斜杠 \\ 与 <b>标签</b> 都必须原样显示',
        long_line,
    ]
    st, tx, _ = call("POST", "/api/v1/device/logs",
                     {"device_id": "p3c84ab120001", "dropped": 3, "lines": lines},
                     {"Authorization": "Bearer " + toks["p3c84ab120001"]})
    assert st == 200, (st, tx)

    for batch in range(4):      # 240 行，验证大量日志渲染
        bulk = ["I ({}) piano.bulk: 批量日志第 {} 行，用于验证大量日志渲染".format(
            10000 + batch * 60 + i, batch * 60 + i) for i in range(60)]
        st, tx, _ = call("POST", "/api/v1/device/logs",
                         {"device_id": "p3c84ab120002", "dropped": 0, "lines": bulk},
                         {"Authorization": "Bearer " + toks["p3c84ab120002"]})
        assert st == 200, (st, tx)
    print("日志已上传（8 条含超长行 + 240 条批量）")

    now = int(time.time())
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM releases")
    conn.executemany(
        "INSERT OR REPLACE INTO releases(version,board,size,sha256,security_epoch,signed,state,"
        "created_at,approved_at,approved_by,notes) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [("0.1.1", BOARD, 892336, "a" * 64, 1, 1, "approved", now - 7200, now - 3600, "admin",
          "夹具数据：不是真实发布"),
         ("0.1.2", BOARD, 901120, "b" * 64, 1, 1, "candidate", now - 1800, None, None, ""),
         ("0.1.0", BOARD, 880016, "c" * 64, 1, 0, "revoked", now - 86400, None, None, "未签名，已撤销")])
    conn.commit()
    conn.close()          # 立刻放掉写锁：SQLite WAL 只允许一个写者，
    print("版本夹具已写入（3 条，直接写库，见文件头说明）")   # 攥着它服务端的写请求会 500

    def enqueue(dev, typ, param, ttl=600):
        st, tx, _ = call("POST", "/admin/devices/{}/commands".format(dev),
                         {"type": typ, "param": param, "ttl_s": ttl}, ah)
        assert st == 200, (dev, typ, st, tx)
        return json.loads(tx)["command_id"]

    def ack(dev, cmd_id, status, detail):
        st, tx, _ = call("POST", "/api/v1/device/commands/ack",
                         {"device_id": dev, "command_id": cmd_id, "status": status,
                          "detail": detail},
                         {"Authorization": "Bearer " + toks[dev]})
        assert st == 200, (dev, st, tx)

    ack("p3c84ab120002", enqueue("p3c84ab120002", "apply_update", "0.1.1"), "done", "已接受")
    # 待领取的那条留一天，别让固定夹具自己过期
    enqueue("p3c84ab120001", "apply_update", "0.1.1", ttl=86400)
    ack(LONG_ID, enqueue(LONG_ID, "apply_update", "0.1.1"), "rejected", "设备当前不接受更新")
    expired = enqueue("p3c84ab120001", "status", "", ttl=60)
    # 一条到期都没等到回执的更新命令：设备从没上线过。
    # 服务端只知道"没收到 ACK"，不知道设备有没有领取过，页面必须如实说"无法确认"。
    stale_update = enqueue("pneverseen0004", "apply_update", "0.1.1", ttl=60)
    enqueue("p3c84ab120002", "set_log_level", "info")

    # 服务端该写的都写完了，才轮到我们自己改到期时间，避免抢 WAL 写锁
    conn = sqlite3.connect(db)
    conn.executemany("UPDATE commands SET expires_at = ? WHERE command_id = ?",
                     [(now - 10, expired), (now - 10, stale_update)])
    conn.commit()
    conn.close()

    call("GET", "/admin/overview", None, {"Cookie": cookie})     # 触发 prune_expired
    st, _, _ = call("POST", "/admin/devices/pdisabled00005/disable", {}, ah)
    assert st == 200, st

    st, tx, _ = call("GET", "/admin/overview", None, {"Cookie": cookie})
    data = json.loads(tx)
    print("\n夹具就绪：{} 台设备 / {} 个版本 / {} 条命令".format(
        len(data["devices"]), len(data["releases"]), len(data["commands"])))
    for c in data["commands"]:
        print("  命令 {:<14} {:<6} state={:<8} ack={}".format(
            c["type"], c["param"] or "-", c["state"], c["ack_status"] or "-"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
