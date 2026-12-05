"""管理员接口与最小可见管理页。

发布批准与激活是人工动作：构建可以自动产出候选，但拿不到管理会话，
因此无法自我批准，更不可能无人值守激活。
本阶段管理入口只对回环开放；公网暴露需要另行授权并接入 Access 断言校验。
"""
import json
import logging
import secrets
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from . import config, db, security, manifest as signed_manifest, wifi_provision
from .ui import ADMIN_PAGE_HTML
from .diagnostics import public_ack_detail

log = logging.getLogger("piano.admin")
router = APIRouter(prefix="/admin", tags=["admin"])

SESSION_COOKIE = "piano_admin"


class LoginReq(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class DeviceCreateReq(BaseModel):
    device_id: str = Field(min_length=4, max_length=64)
    board: str = Field(default=config.SUPPORTED_BOARD, max_length=64)


class ReleaseReq(BaseModel):
    # 版本号上限 31：签名清单只认 1..31 个字符（app/manifest.py 的 canonical 里
    # ('version', 31)），依据是固件的 `char version[32]`（firmware/main/manifest_verify.h:8，
    # 31 个字符 + 结尾 NUL）；固件侧同一个上限也写在 firmware/main/ota_update.c:31 的
    # `#define OTA_VERSION_MAX 32`（同文件 :503 对 strlen >= 32 直接拒）。这里原来允许
    # 32，于是能登记一个登记成功、批准时必然被清单校验挡下的版本——发布流程白跑一趟。
    # 上限必须与清单一致。
    version: str = Field(min_length=1, max_length=31)
    security_epoch: int = Field(default=1, ge=1)
    signed: bool = False
    notes: str = Field(default="", max_length=512)


class ApproveReq(BaseModel):
    # 明确确认动作本身，避免误点或重放把候选版本直接推成已批准。
    confirm_version: str = Field(max_length=32)


class CommandReq(BaseModel):
    type: str = Field(max_length=32)
    param: str = Field(default="", max_length=128)
    ttl_s: int = Field(default=600, ge=30, le=86400)


def _client_ident(request: Request, username: str) -> str:
    host = request.client.host if request.client else "unknown"
    return "{}@{}".format(username[:64], host)


def _origin_allowed(request: Request) -> bool:
    """写请求必须带可信 Origin 或 Referer。缺失即拒绝，不给"没带就放行"的口子。"""
    origin = request.headers.get("origin")
    if origin:
        return origin in config.ALLOWED_ORIGINS
    referer = request.headers.get("referer")
    if referer:
        parsed = urlparse(referer)
        return "{}://{}".format(parsed.scheme, parsed.netloc) in config.ALLOWED_ORIGINS
    return False


def admin_guard(
    request: Request,
    piano_admin: Optional[str] = Cookie(default=None),
    x_csrf_token: Optional[str] = Header(default=None),
) -> str:
    """会话校验。写操作额外要求 CSRF token 与可信 Origin/Referer。"""
    need_csrf = request.method not in ("GET", "HEAD")
    if need_csrf and not _origin_allowed(request):
        raise HTTPException(status_code=403, detail="Origin/Referer 校验失败")
    if not security.admin_session_valid(piano_admin, x_csrf_token, need_csrf):
        raise HTTPException(status_code=401, detail="未登录、会话已过期或 CSRF 校验失败")
    return piano_admin or ""


def _require_recent_auth(sid: str) -> None:
    if not security.admin_recently_authed(sid):
        raise HTTPException(status_code=401, detail="敏感操作需要近期重新登录")


@router.get("/ui", response_class=HTMLResponse)
def admin_ui() -> HTMLResponse:
    """最小可见管理页。页面本身不含数据，所有内容都要登录后由接口取。"""
    return HTMLResponse(ADMIN_PAGE_HTML)


@router.post("/login")
def admin_login(req: LoginReq, request: Request, response: Response) -> Dict[str, Any]:
    ident = _client_ident(request, req.username)

    if not config.ADMIN_PASS_HASH:
        raise HTTPException(status_code=503, detail="管理员口令未配置，服务拒绝登录")
    if security.login_backoff_active(ident):
        raise HTTPException(status_code=429, detail="失败次数过多，请稍后再试")

    ok = req.username == config.ADMIN_USER and security.admin_password_verify(
        req.password, config.ADMIN_PASS_HASH
    )
    if not ok:
        security.login_record_failure(ident)
        log.warning("管理员登录失败 ident=%s", ident)
        raise HTTPException(status_code=401, detail="用户名或口令错误")

    security.login_clear_failures(ident)
    sid, csrf = security.create_admin_session()
    response.set_cookie(
        SESSION_COOKIE,
        sid,
        max_age=config.ADMIN_SESSION_ABSOLUTE_S,
        httponly=True,
        samesite="strict",
        secure=True,
        path="/admin",
    )
    return {
        "csrf_token": csrf,
        "absolute_ttl_s": config.ADMIN_SESSION_ABSOLUTE_S,
        "idle_ttl_s": config.ADMIN_SESSION_IDLE_S,
    }


@router.post("/logout")
def admin_logout(response: Response, sid: str = Depends(admin_guard)) -> Dict[str, Any]:
    security.drop_admin_session(sid)
    response.delete_cookie(SESSION_COOKIE, path="/admin")
    return {"ok": True}


@router.get("/overview")
def overview(_: str = Depends(admin_guard)) -> Dict[str, Any]:
    """只读总览：设备在线与最后心跳、固件版本、启动槽、OTA 状态。"""
    db.prune_expired()
    devices = []
    for row in db.query("SELECT * FROM devices ORDER BY created_at"):
        status = {}
        if row["last_status"]:
            try:
                status = json.loads(row["last_status"])
            except ValueError:
                status = {}
        last_seen = row["last_seen"] or 0
        devices.append(
            {
                "device_id": row["device_id"],
                "enabled": bool(row["enabled"]),
                "app_version": row["app_version"] or "",
                "last_seen": last_seen,
                # 在线与否由最后心跳时间推出，不保留一个会说谎的绿灯状态位。
                "seconds_since_seen": (db.now() - last_seen) if last_seen else None,
                "slot": status.get("slot", ""),
                "ota_state": status.get("ota_state"),
                "flash_bytes": status.get("flash_bytes"),
                "psram_bytes": status.get("psram_bytes"),
                "heap_internal_free": status.get("heap_internal_free"),
                "heap_largest_block": status.get("heap_largest_block"),
                "wifi_rssi": status.get("wifi_rssi"),
                "wifi_disconnects": status.get("wifi_disconnects"),
                "log_dropped": status.get("log_dropped"),
                "reset_reason": status.get("reset_reason"),
                "uptime_s": status.get("uptime_s"),
                "idf_version": status.get("idf_version"),
                "chip": status.get("chip"),
                "chip_revision": status.get("chip_revision"),
                "heap_internal_min_ever": status.get("heap_internal_min_ever"),
                "heap_psram_free": status.get("heap_psram_free"),
                "log_pending": status.get("log_pending"),
                # 质检通道连着失败了几次、上一次什么状态码。设备卡住时日志可能
                # 还没传上来，这是另一条能看见它的路——所以别把它挡在白名单外面。
                "quality_sync_fail": status.get("quality_sync_fail"),
                "quality_sync_status": status.get("quality_sync_status"),
                "quality_sync_fail_total": status.get("quality_sync_fail_total"),
                # 两槽状态由设备心跳上报；只有槽位、SSID 和状态，没有口令。
                "wifi_slots": status.get("wifi_slots"),
            }
        )
    releases = [dict(r) for r in db.query("SELECT * FROM releases ORDER BY created_at DESC LIMIT 20")]
    pending = [
        dict(r)
        for r in db.query(
            "SELECT command_id, device_id, type, param, expires_at, state, ack_status, "
            "created_at, acked_at, ack_detail "
            "FROM commands ORDER BY created_at DESC LIMIT 20"
        )
    ]
    for command in pending:
        command["ack_detail"] = public_ack_detail(command["ack_detail"])
    return {"devices": devices, "releases": releases, "commands": pending, "server_time": db.now()}


@router.get("/devices")
def list_devices(_: str = Depends(admin_guard)) -> List[Dict[str, Any]]:
    rows = db.query(
        "SELECT device_id, board, enabled, created_at, last_seen, app_version FROM devices "
        "ORDER BY created_at"
    )
    return [dict(r) for r in rows]


@router.post("/devices")
def create_device(
    req: DeviceCreateReq,
    sid: str = Depends(admin_guard),
    idempotency_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    body = req.model_dump_json()
    cached, conflict = security.idempotency_check(sid, "create_device", idempotency_key, body)
    if conflict:
        raise HTTPException(status_code=409, detail="幂等键已用于不同内容的请求")
    if cached:
        return json.loads(cached)

    if db.query_one("SELECT device_id FROM devices WHERE device_id = ?", (req.device_id,)):
        raise HTTPException(status_code=409, detail="该设备已登记")

    secret = security.gen_secret()
    secret_hash, salt = security.hash_secret(secret)
    db.execute(
        "INSERT INTO devices(device_id, board, secret_hash, secret_salt, enabled, created_at) "
        "VALUES (?,?,?,?,1,?)",
        (req.device_id, req.board, secret_hash, salt, db.now()),
    )
    # 明文密钥只在这一次返回，服务器只留不可逆校验材料；丢了只能轮换。
    result = {
        "device_id": req.device_id,
        "secret": secret,
        "note": "密钥仅此一次返回，请立即用串口 dev-set 登记到设备",
    }
    security.idempotency_store(sid, "create_device", idempotency_key, body, json.dumps(result))
    return result


@router.post("/devices/{device_id}/disable")
def disable_device(device_id: str, _: str = Depends(admin_guard)) -> Dict[str, Any]:
    db.execute("UPDATE devices SET enabled = 0 WHERE device_id = ?", (device_id,))
    security.revoke_device_tokens(device_id)
    return {"ok": True, "note": "已停用并撤销全部令牌，后续请求立即被拒，不等自然过期"}


@router.post("/devices/{device_id}/rotate-secret")
def rotate_secret(device_id: str, sid: str = Depends(admin_guard)) -> Dict[str, Any]:
    _require_recent_auth(sid)
    if not db.query_one("SELECT device_id FROM devices WHERE device_id = ?", (device_id,)):
        raise HTTPException(status_code=404, detail="设备不存在")
    secret = security.gen_secret()
    secret_hash, salt = security.hash_secret(secret)
    db.execute(
        "UPDATE devices SET secret_hash = ?, secret_salt = ? WHERE device_id = ?",
        (secret_hash, salt, device_id),
    )
    # 轮换后旧令牌立刻失效，旧密钥也不能再换到新令牌。
    security.revoke_device_tokens(device_id)
    return {"device_id": device_id, "secret": secret}


@router.get("/devices/{device_id}/logs")
def device_logs(
    device_id: str, limit: int = 100, _: str = Depends(admin_guard)
) -> List[Dict[str, Any]]:
    limit = max(1, min(limit, 500))
    rows = db.query(
        "SELECT id, ts, line FROM logs WHERE device_id = ? ORDER BY id DESC LIMIT ?",
        (device_id, limit),
    )
    return [dict(r) for r in rows]


class WifiStageReq(BaseModel):
    slot: int
    ssid: str = Field(max_length=32)
    password: str = Field(max_length=63)


@router.get("/devices/{device_id}/wifi")
def wifi_staged(device_id: str, _: str = Depends(admin_guard)) -> Dict[str, Any]:
    # 只回槽位、SSID 和剩余时间；口令不回显。
    return wifi_provision.status(device_id)


@router.post("/devices/{device_id}/wifi")
def wifi_stage(device_id: str, req: WifiStageReq, sid: str = Depends(admin_guard)) -> Dict[str, Any]:
    # 换网会影响唯一的远程通道，按敏感动作要求近期认证。
    _require_recent_auth(sid)
    if not db.query_one("SELECT device_id FROM devices WHERE device_id = ?", (device_id,)):
        raise HTTPException(status_code=404, detail="设备不存在")
    try:
        # 口令只交给内存暂存；这里之后不再出现在任何返回值或日志里。
        return wifi_provision.stage(device_id, req.slot, req.ssid, req.password)
    except wifi_provision.WifiProvisionError as error:
        raise HTTPException(status_code=400, detail=str(error))


@router.delete("/devices/{device_id}/wifi")
def wifi_unstage(device_id: str, _: str = Depends(admin_guard)) -> Dict[str, Any]:
    return {"cleared": wifi_provision.clear(device_id)}


@router.post("/devices/{device_id}/commands")
def enqueue_command(
    device_id: str,
    req: CommandReq,
    sid: str = Depends(admin_guard),
    idempotency_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    if req.type not in config.ALLOWED_COMMANDS:
        raise HTTPException(status_code=400, detail="命令类型不在白名单内")
    if req.type == "set_log_level" and req.param not in config.ALLOWED_LOG_LEVELS:
        raise HTTPException(status_code=400, detail="日志级别不在白名单内")
    if req.type == "wifi_slot":
        if req.param not in config.ALLOWED_WIFI_SLOT_ACTIONS:
            raise HTTPException(status_code=400, detail="槽位动作不在白名单内")
        if req.param.startswith("save") and not wifi_provision.status(device_id).get("staged"):
            raise HTTPException(status_code=400, detail="没有待下发的配置，请先提交 SSID 与口令")
    if req.type in ("apply_update", "reboot") or (
            req.type == "wifi_slot" and req.param.startswith("try")):
        # 会打断用户练琴或改变运行版本的动作，要求近期认证。
        _require_recent_auth(sid)
    if req.type == "apply_update":
        rel = db.query_one("SELECT state FROM releases WHERE version = ?", (req.param,))
        # 从源头挡住"先下发再补批准"：未批准的版本不允许被指派。
        if rel is None or rel["state"] != "approved":
            raise HTTPException(status_code=400, detail="目标版本不存在或未获批准")
    if not db.query_one("SELECT device_id FROM devices WHERE device_id = ?", (device_id,)):
        raise HTTPException(status_code=404, detail="设备不存在")

    body = "{}|{}".format(device_id, req.model_dump_json())
    cached, conflict = security.idempotency_check(sid, "enqueue_command", idempotency_key, body)
    if conflict:
        raise HTTPException(status_code=409, detail="幂等键已用于不同内容的请求")
    if cached:
        return json.loads(cached)

    command_id = secrets.token_urlsafe(16)
    expires_at = db.now() + req.ttl_s
    db.execute(
        "INSERT INTO commands(command_id, device_id, type, param, expires_at, created_at, state) "
        "VALUES (?,?,?,?,?,?, 'pending')",
        (command_id, device_id, req.type, req.param, expires_at, db.now()),
    )
    result = {"command_id": command_id, "expires_at": expires_at}
    security.idempotency_store(sid, "enqueue_command", idempotency_key, body, json.dumps(result))
    return result


@router.get("/releases")
def list_releases(_: str = Depends(admin_guard)) -> List[Dict[str, Any]]:
    return [dict(r) for r in db.query("SELECT * FROM releases ORDER BY created_at DESC")]


@router.post("/releases")
def register_release(req: ReleaseReq, _: str = Depends(admin_guard)) -> Dict[str, Any]:
    """登记一个已放进产物目录的候选版本。登记不等于批准，设备取不到候选。"""
    path = (config.ARTIFACT_DIR / req.version / "app.bin").resolve()
    if config.ARTIFACT_DIR.resolve() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="产物目录里找不到 app.bin")

    if db.query_one("SELECT version FROM releases WHERE version = ?", (req.version,)):
        raise HTTPException(status_code=409, detail="版本不可覆盖，请登记新版本")
    sha, size = security.sha256_file(path)
    limit = int(config.OTA_SLOT_BYTES * (1 - config.OTA_MARGIN_RATIO))
    if size > limit:
        raise HTTPException(
            status_code=400,
            detail="镜像 {} 字节超过单槽 10% 余量门槛 {} 字节，先裁剪再发布".format(size, limit),
        )

    db.execute(
        "INSERT OR REPLACE INTO releases(version, board, size, sha256, security_epoch, signed, "
        "state, created_at, notes) VALUES (?,?,?,?,?,?, 'candidate', ?, ?)",
        (req.version, config.SUPPORTED_BOARD, size, sha, req.security_epoch,
         1 if req.signed else 0, db.now(), req.notes),
    )
    return {"version": req.version, "size": size, "sha256": sha, "state": "candidate"}


def _signed_sequence(envelope: Dict[str, Any]) -> int:
    """从已验签的清单里读 release_sequence。发布脚本不用多传字段。"""
    lines = envelope["payload"].split("\n")
    values = dict(zip(signed_manifest.FIELDS, lines[1:-1]))
    return int(values["release_sequence"])


@router.post("/releases/{version}/approve")
def approve_release(
    version: str,
    req: ApproveReq,
    sid: str = Depends(admin_guard),
    idempotency_key: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    """人工批准。构建流程没有管理会话，因此永远走不到这里。"""
    _require_recent_auth(sid)
    if req.confirm_version != version:
        raise HTTPException(status_code=400, detail="确认的版本号与目标不一致")

    body = "{}|{}".format(version, req.model_dump_json())
    cached, conflict = security.idempotency_check(sid, "approve_release", idempotency_key, body)
    if conflict:
        raise HTTPException(status_code=409, detail="幂等键已用于不同内容的请求")
    if cached:
        return json.loads(cached)

    rel = db.query_one("SELECT * FROM releases WHERE version = ?", (version,))
    if rel is None:
        raise HTTPException(status_code=404, detail="版本不存在")
    if rel["state"] == "revoked":
        raise HTTPException(status_code=400, detail="已撤销的版本不能再批准")

    targets = db.query("SELECT device_id FROM devices WHERE enabled = 1 AND board = ?", (rel["board"],))
    sequences = set()
    try:
        if not targets or not rel["signed"]:
            raise ValueError("no signed targets")
        for target in targets:
            envelope = signed_manifest.load_authorization(rel, target["device_id"])
            sequences.add(_signed_sequence(envelope))
    except Exception:
        raise HTTPException(status_code=400, detail="缺少有效逐设备签名授权或镜像不匹配")
    if len(sequences) != 1:
        raise HTTPException(status_code=400, detail="各设备签名清单里的发布序号不一致")
    sequence = sequences.pop()

    # 发布序号必须比以前批准过的都大（含后来撤销的，设备可能已经装过）；
    # 安全纪元只许持平或变大。老库里没记序号的旧版本不参与比较。
    prior = db.query_one(
        "SELECT MAX(release_sequence) AS seq, MAX(security_epoch) AS epoch FROM releases "
        "WHERE approved_at IS NOT NULL AND board = ? AND version != ?",
        (rel["board"], version),
    )
    if prior["seq"] is not None and sequence <= prior["seq"]:
        raise HTTPException(
            status_code=400,
            detail="发布序号 {} 不大于已批准过的最高序号 {}，拒绝批准".format(sequence, prior["seq"]),
        )
    if prior["epoch"] is not None and rel["security_epoch"] < prior["epoch"]:
        raise HTTPException(
            status_code=400,
            detail="安全纪元 {} 低于已批准过的 {}，只许持平或变大".format(rel["security_epoch"], prior["epoch"]),
        )

    db.execute(
        "UPDATE releases SET state = 'approved', approved_at = ?, approved_by = ?, release_sequence = ? "
        "WHERE version = ?",
        (db.now(), config.ADMIN_USER, sequence, version),
    )
    result = {"version": version, "state": "approved", "signed": bool(rel["signed"])}
    security.idempotency_store(sid, "approve_release", idempotency_key, body, json.dumps(result))
    return result


@router.post("/releases/{version}/revoke")
def revoke_release(version: str, sid: str = Depends(admin_guard)) -> Dict[str, Any]:
    _require_recent_auth(sid)
    db.execute("UPDATE releases SET state = 'revoked' WHERE version = ?", (version,))
    return {"version": version, "state": "revoked"}
