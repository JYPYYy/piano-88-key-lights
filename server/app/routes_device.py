"""设备侧接口。设备只能读自己被批准的产物、写自己的日志，没有任何发布权。"""
import asyncio
import json
import logging
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from . import config, db, security, manifest as signed_manifest, wifi_provision
from .diagnostics import public_ack_detail

log = logging.getLogger("piano.device")
router = APIRouter(prefix="/api/v1/device", tags=["device"])

# 一页 76 字节页头 + 256 条 25 字节记录 = 6476；留一点余量，超出即截断。
PRACTICE_PAGE_MAX_BYTES = 8192
PRACTICE_MAX_PAGE = 255
# 心跳里捎的曲目摘要：取不到就不带，绝不让它拖慢心跳。
PRACTICE_HINT_TIMEOUT_S = 0.8
PRACTICE_HINT_MAX_BYTES = 4096


class TokenReq(BaseModel):
    device_id: str = Field(min_length=4, max_length=64)
    secret: str = Field(min_length=8, max_length=128)
    board: str = Field(max_length=64)
    app_version: str = Field(default="", max_length=32)


class WifiSlotsReport(BaseModel):
    """设备上报的两槽状态。只有槽位、SSID 和状态，没有口令。"""
    preferred: int = 0
    confirmed: int = 0
    pending: int = 0
    active: int = 0
    last_result: int = 0
    ssid1: str = Field(default="", max_length=32)
    ssid2: str = Field(default="", max_length=32)


class HeartbeatReq(BaseModel):
    device_id: str = Field(max_length=64)
    board: str = Field(default="", max_length=64)
    app_version: str = Field(default="", max_length=32)
    idf_version: str = Field(default="", max_length=32)
    chip: str = Field(default="", max_length=32)
    chip_revision: int = 0
    flash_bytes: int = 0
    psram_bytes: int = 0
    heap_internal_free: int = 0
    heap_internal_min_ever: int = 0
    heap_largest_block: int = 0
    heap_psram_free: int = 0
    reset_reason: int = 0
    slot: str = Field(default="", max_length=16)
    ota_state: int = 0
    uptime_s: int = 0
    wifi_rssi: int = 0
    wifi_disconnects: int = 0
    log_pending: int = 0
    log_dropped: int = 0
    # 质检通道连着失败了几次、上一次是什么状态码。设备那侧持续失败时日志只打一行
    # 就安静了（0.1.28 的 422 就是这么被漏掉的），放进心跳才能在服务端一眼看见。
    quality_sync_fail: int = 0
    quality_sync_status: int = 0
    # 上面那个是"当前连着失败几次"，恢复即清零——心跳 60 秒一次，抖一下就恢复的
    # 情况它永远看不到。这个从上电起只增不减，通道偶发抖动才留得下痕迹。
    quality_sync_fail_total: int = 0
    wifi_slots: Optional[WifiSlotsReport] = None


class LogsReq(BaseModel):
    device_id: str = Field(max_length=64)
    dropped: int = 0
    lines: List[str] = Field(default_factory=list)


class AckReq(BaseModel):
    device_id: str = Field(max_length=64)
    command_id: str = Field(max_length=64)
    status: str = Field(max_length=16)
    detail: str = Field(default="", max_length=256)


def _device_from_bearer(authorization: Optional[str], bucket: str, limit: Optional[int]) -> str:
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization[7:].strip()
    device_id = security.device_from_token(token)
    if device_id is None:
        raise HTTPException(status_code=401, detail="令牌无效或已过期")
    if not security.rate_limit_ok(bucket + device_id, limit):
        raise HTTPException(status_code=429, detail="请求过于频繁")
    row = db.query_one("SELECT enabled FROM devices WHERE device_id = ?", (device_id,))
    if row is None or row["enabled"] != 1:
        raise HTTPException(status_code=403, detail="设备已停用")
    return device_id


def bearer_device(authorization: Optional[str] = Header(default=None)) -> str:
    """Bearer 令牌 → device_id。未认证、过期、被撤销一律 401。"""
    return _device_from_bearer(authorization, "dev:", None)


def bearer_device_quality(authorization: Optional[str] = Header(default=None)) -> str:
    """质检短周期通道走独立限流桶，不占用心跳与日志的每分钟额度。"""
    return _device_from_bearer(authorization, "qual:", config.DEVICE_QUALITY_RATE_LIMIT_PER_MIN)


def _assert_self(claimed: str, authed: str) -> None:
    """请求体里的 device_id 必须与令牌身份一致，杜绝拿自己的令牌操作别的设备。"""
    if claimed != authed:
        raise HTTPException(status_code=403, detail="device_id 与令牌身份不一致")


@router.post("/token")
def device_token(req: TokenReq) -> Dict[str, Any]:
    if not security.rate_limit_ok("tok:" + req.device_id):
        raise HTTPException(status_code=429, detail="请求过于频繁")

    row = db.query_one(
        "SELECT secret_hash, secret_salt, enabled, board FROM devices WHERE device_id = ?",
        (req.device_id,),
    )
    # 设备不存在与密钥错误返回同样的 401，不泄漏哪个设备已登记。
    if row is None or row["enabled"] != 1:
        raise HTTPException(status_code=401, detail="认证失败")
    if not security.verify_secret(req.secret, row["secret_hash"], row["secret_salt"]):
        log.warning("设备 %s 密钥校验失败", req.device_id)
        raise HTTPException(status_code=401, detail="认证失败")
    if req.board != row["board"]:
        raise HTTPException(status_code=403, detail="板型与登记不符")

    token, ttl = security.issue_device_token(req.device_id)
    db.execute(
        "UPDATE devices SET last_seen = ?, app_version = ? WHERE device_id = ?",
        (db.now(), req.app_version, req.device_id),
    )
    return {"access_token": token, "expires_in": ttl}


@router.post("/quality/sync")
async def device_quality_sync(request: Request,
                              device_id: str = Depends(bearer_device_quality)) -> JSONResponse:
    """把已认证设备的质检快照原样转给本机音乐服务，不解析也不留存。

    设备身份来自令牌，路径里的设备编号由本服务填，设备无法冒充别的琴。
    桥接未配置时明确回 503，设备据此保持全灭而不是假装在测。
    """
    if not config.quality_bridge_ready():
        raise HTTPException(status_code=503, detail="质检桥接未配置")
    # 下载固件期间把链路整个让给镜像；租约为 0，灯本来就该灭。
    if _updating_now(device_id):
        return JSONResponse({"code": "device_updating"}, status_code=503)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > config.MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="质检快照过大")
        raw.extend(chunk)
    status, body = await asyncio.to_thread(_forward_quality, device_id, bytes(raw))
    return JSONResponse(body, status_code=status)


def _forward_quality(device_id: str, raw: bytes) -> tuple:
    url = "{}/internal/quality/{}/sync".format(config.QUALITY_BRIDGE_URL, quote(device_id, safe=""))
    request = urllib.request.Request(url, data=raw, method="POST", headers={
        "Content-Type": "application/json",
        "X-Quality-Bridge": config.QUALITY_BRIDGE_KEY,
    })
    try:
        with urllib.request.urlopen(request, timeout=config.QUALITY_BRIDGE_TIMEOUT_S) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        # 音乐服务的拒绝原因原样带回，设备才知道是未绑定还是快照不合法。
        try:
            return error.code, json.loads(error.read())
        except ValueError:
            return error.code, {"code": "quality_bridge_error"}
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        log.warning("!!! 质检桥接不可用，设备 %s 本次同步未送达", device_id)
        return 503, {"code": "quality_bridge_unavailable"}


def _updating_now(device_id: str) -> bool:
    """这台琴是否正在下固件。

    设备回执 apply_update 之后、版本还没换过去的那段时间算下载中。
    回执是 rejected（重复投递被幂等忽略）也算：那说明先前那次已经收下了，
    只是回执没送达被服务器重投，设备其实正在下。
    下载期间要把链路让给镜像：设备那侧半秒一次的质检同步和日志上传会不断
    重建 TLS 连接，实测一次建连接要 12.7 秒，镜像反而下不完。
    版本一换或命令过期，判断立刻失效，不会白挡。
    """
    return db.query_one(
        "SELECT 1 FROM commands c JOIN devices d ON d.device_id = c.device_id "
        "WHERE c.device_id = ? AND c.type = 'apply_update' AND c.acked_at IS NOT NULL "
        "AND c.acked_at > ? AND c.expires_at > ? AND c.ack_status IN ('done', 'rejected') "
        "AND IFNULL(d.app_version, '') <> c.param",
        (device_id, db.now() - config.QUALITY_OTA_QUIET_S, db.now()),
    ) is not None


@router.get("/practice/targets")
async def device_practice_targets(page: int = 0,
                                  device_id: str = Depends(bearer_device)) -> Response:
    """取回这台琴当前被指派的曲目分页，原样转发，本服务不解析谱子。

    指派是绑定主人在质检页做的；这里只按令牌身份决定去取哪台琴的那一份。
    """
    if not config.quality_bridge_ready():
        raise HTTPException(status_code=503, detail="质检桥接未配置")
    # 下固件期间同样让路：谱子晚几分钟无所谓，镜像下不完要重来。
    if _updating_now(device_id):
        return JSONResponse({"code": "device_updating"}, status_code=503)
    if not 0 <= page <= PRACTICE_MAX_PAGE:
        raise HTTPException(status_code=422, detail="页号超出范围")
    status, media, body = await asyncio.to_thread(_forward_practice, device_id, page)
    if media == "application/octet-stream":
        return Response(content=body, media_type=media, status_code=status)
    return JSONResponse(json.loads(body), status_code=status)


def _forward_practice(device_id: str, page: int) -> tuple:
    url = "{}/internal/practice/{}/targets?page={}".format(
        config.QUALITY_BRIDGE_URL, quote(device_id, safe=""), int(page))
    request = urllib.request.Request(url, method="GET", headers={
        "X-Quality-Bridge": config.QUALITY_BRIDGE_KEY,
    })
    try:
        with urllib.request.urlopen(request, timeout=config.QUALITY_BRIDGE_TIMEOUT_S) as response:
            # 一页最多 76 字节页头加 256 条 25 字节记录；多出来的一律不转给设备。
            return response.status, response.headers.get_content_type(), response.read(PRACTICE_PAGE_MAX_BYTES)
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.headers.get_content_type(), error.read(PRACTICE_PAGE_MAX_BYTES)
        except OSError:
            return error.code, "application/json", b'{"code": "practice_bridge_error"}'
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        log.warning("!!! 曲目桥接不可用，设备 %s 本次取谱未送达", device_id)
        return 503, "application/json", b'{"code": "practice_bridge_unavailable"}'


@router.get("/wifi/pending")
def device_wifi_pending(device_id: str = Depends(bearer_device)) -> JSONResponse:
    # 口令只在本响应体里出现；不写日志、不落库、不进命令表。
    item = wifi_provision.take(device_id)
    if item is None:
        raise HTTPException(status_code=404, detail="没有待下发的配置")
    return JSONResponse(item)


@router.post("/heartbeat")
def device_heartbeat(req: HeartbeatReq, device_id: str = Depends(bearer_device)) -> Dict[str, Any]:
    _assert_self(req.device_id, device_id)
    db.prune_expired()

    status = req.model_dump()
    status.pop("device_id", None)
    db.execute(
        "UPDATE devices SET last_seen = ?, app_version = ?, last_status = ? WHERE device_id = ?",
        (db.now(), req.app_version, json.dumps(status, ensure_ascii=False), device_id),
    )

    if req.wifi_slots is not None:
        wifi_provision.note_slot_report(
            device_id, {1: req.wifi_slots.ssid1, 2: req.wifi_slots.ssid2})

    practice = _practice_hint(device_id)

    rows = db.query(
        "SELECT command_id, type, param, expires_at FROM commands "
        "WHERE device_id = ? AND state = 'pending' AND expires_at > ? ORDER BY created_at LIMIT 5",
        (device_id, db.now()),
    )
    commands = [
        {
            "command_id": r["command_id"],
            "device_id": device_id,
            "type": r["type"],
            "param": r["param"],
            "expires_at": r["expires_at"],
        }
        for r in rows
    ]
    result = {"server_time": db.now(), "commands": commands}
    if practice is not None:
        result["practice"] = practice
    return result


def _practice_hint(device_id: str) -> Optional[Dict[str, Any]]:
    """这台琴当前被指派了哪首曲子，只给设备判断"要不要重新取谱"所需的几个字段。

    没有指派、桥接没配、音乐服务不可用一律回 None：心跳不带这一行，
    设备沿用手里那首，不会因为取不到摘要就把曲子丢了。
    """
    if not config.quality_bridge_ready():
        return None
    url = "{}/internal/practice/{}/summary".format(
        config.QUALITY_BRIDGE_URL, quote(device_id, safe=""))
    request = urllib.request.Request(url, method="GET", headers={
        "X-Quality-Bridge": config.QUALITY_BRIDGE_KEY,
    })
    try:
        with urllib.request.urlopen(request, timeout=PRACTICE_HINT_TIMEOUT_S) as response:
            body = json.loads(response.read(PRACTICE_HINT_MAX_BYTES))
    except Exception:
        # 心跳是设备的生命线，取摘要失败不能影响它，也不值得记日志刷屏。
        return None
    if not isinstance(body, dict) or "score_id" not in body:
        return None
    return {key: body[key] for key in ("score_id", "group_count", "page_count") if key in body}


@router.post("/logs")
def device_logs(req: LogsReq, device_id: str = Depends(bearer_device)) -> Dict[str, Any]:
    _assert_self(req.device_id, device_id)
    # 更新期间照收日志：抢带宽的大头是半秒一次的质检同步，日志频率低得多，
    # 而挡掉它会让 OTA 失败原因当场看不见，得不偿失。

    accepted = 0
    ts = db.now()
    for line in req.lines[: config.MAX_LOG_LINES_PER_POST]:
        db.execute(
            "INSERT INTO logs(device_id, ts, line) VALUES (?,?,?)",
            (device_id, ts, line[: config.MAX_LOG_LINE_CHARS]),
        )
        accepted += 1
    db.prune_logs(device_id)
    return {"accepted": accepted, "device_reported_dropped": req.dropped}


@router.post("/commands/ack")
def device_ack(req: AckReq, device_id: str = Depends(bearer_device)) -> Dict[str, Any]:
    _assert_self(req.device_id, device_id)

    conn = db.connect()
    # 同一写事务内固定首次终态，避免并发 ACK 相互覆盖。
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT state, ack_status, ack_detail, acked_at, expires_at FROM commands "
            "WHERE command_id = ? AND device_id = ?",
            (req.command_id, device_id),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="命令不存在")
        if row["state"] == "pending":
            now = db.now()
            expired = row["expires_at"] <= now
            status = "expired" if expired else req.status
            detail = "" if expired else public_ack_detail(req.detail)
            conn.execute(
                "UPDATE commands SET state = 'acked', ack_status = ?, ack_detail = ?, acked_at = ? "
                "WHERE command_id = ? AND device_id = ?",
                (status, detail, now, req.command_id, device_id),
            )
        else:
            status = row["ack_status"]
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {"ok": True, "command_id": req.command_id, "status": status}


def _approved_release() -> Optional[Any]:
    return db.query_one(
        "SELECT * FROM releases WHERE state = 'approved' AND board = ? "
        "ORDER BY approved_at DESC LIMIT 1",
        (config.SUPPORTED_BOARD,),
    )


@router.get("/update/manifest")
def device_manifest(device_id: str = Depends(bearer_device)) -> JSONResponse:
    rel = _approved_release()
    if rel is None:
        raise HTTPException(status_code=404, detail="当前没有已批准的版本")

    try:
        envelope = signed_manifest.load_authorization(rel, device_id)
    except Exception:
        # Do not leak signing paths or cryptographic input into errors/logs.
        raise HTTPException(status_code=503, detail="签名授权缺失或校验失败")
    return JSONResponse(envelope)


@router.get("/update/image/{version}")
def device_image(version: str, device_id: str = Depends(bearer_device)) -> FileResponse:
    rel = db.query_one(
        "SELECT * FROM releases WHERE version = ? AND board = ?",
        (version, config.SUPPORTED_BOARD),
    )
    # 下载鉴权不等于激活权：设备能取到镜像，但批准与激活都在管理员那一侧。
    if rel is None or rel["state"] != "approved":
        raise HTTPException(status_code=404, detail="该版本不存在或未获批准")

    try:
        signed_manifest.load_authorization(rel, device_id)
    except Exception:
        raise HTTPException(status_code=404, detail="该设备无有效签名下载授权")
    path = (config.ARTIFACT_DIR / version / "app.bin").resolve()
    # 版本号来自 URL，必须确认解析后的路径仍在产物目录内，防目录穿越。
    if config.ARTIFACT_DIR.resolve() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="产物文件缺失")
    return FileResponse(str(path), media_type="application/octet-stream")
