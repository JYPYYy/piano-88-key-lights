"""身份与限流。人类管理员与设备凭据彻底分开，互不通用。

密钥与令牌一律只存哈希：库被读走也不能直接冒充设备。
"""
import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from . import config, db

# PBKDF2 迭代次数。2 核 ARM 上单次约几十毫秒，够慢也不至于拖垮心跳。
_PBKDF2_ROUNDS = 120_000


def gen_secret() -> str:
    """生成设备 bootstrap 密钥。只在登记那一刻返回明文，之后服务器只留哈希。"""
    return secrets.token_urlsafe(32)


def hash_secret(secret: str, salt: Optional[str] = None) -> Tuple[str, str]:
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", secret.encode(), salt.encode(), _PBKDF2_ROUNDS)
    return digest.hex(), salt


def verify_secret(secret: str, stored_hash: str, salt: str) -> bool:
    calc, _ = hash_secret(secret, salt)
    return hmac.compare_digest(calc, stored_hash)


def hash_token(token: str) -> str:
    """令牌是高熵随机串，直接 sha256 即可，不需要慢哈希。"""
    return hashlib.sha256(token.encode()).hexdigest()


def issue_device_token(device_id: str) -> Tuple[str, int]:
    token = secrets.token_urlsafe(32)
    expires_at = db.now() + config.TOKEN_TTL_S
    db.execute(
        "INSERT OR REPLACE INTO tokens(token_hash, device_id, expires_at) VALUES (?,?,?)",
        (hash_token(token), device_id, expires_at),
    )
    return token, config.TOKEN_TTL_S


def device_from_token(token: Optional[str]) -> Optional[str]:
    """令牌 → device_id。过期或不存在都返回 None，由调用方回 401。"""
    if not token:
        return None
    row = db.query_one(
        "SELECT device_id, expires_at FROM tokens WHERE token_hash = ?", (hash_token(token),)
    )
    if row is None or row["expires_at"] < db.now():
        return None
    return row["device_id"]


def revoke_device_tokens(device_id: str) -> None:
    """撤销该设备全部令牌。禁用设备或怀疑泄漏时用。"""
    db.execute("DELETE FROM tokens WHERE device_id = ?", (device_id,))


# 每设备滑动窗口限流。进程内计数，重启即清零，够挡住失控设备刷接口。
_rate: Dict[str, List[float]] = defaultdict(list)


def rate_limit_ok(key: str, limit: Optional[int] = None) -> bool:
    now = time.monotonic()
    window = _rate[key]
    cutoff = now - 60.0
    while window and window[0] < cutoff:
        window.pop(0)
    if len(window) >= (config.DEVICE_RATE_LIMIT_PER_MIN if limit is None else limit):
        return False
    window.append(now)
    return True


def admin_password_hash(password: str, salt: Optional[str] = None) -> str:
    """管理员口令哈希，格式 pbkdf2$<salt>$<hex>。由离线工具生成后进环境变量。"""
    digest, used_salt = hash_secret(password, salt)
    return "pbkdf2${}${}".format(used_salt, digest)


def admin_password_verify(password: str, stored: str) -> bool:
    parts = stored.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2":
        return False
    return verify_secret(password, parts[2], parts[1])


def login_backoff_active(ident: str) -> bool:
    """同一(用户名, 客户端IP)组合在窗口内失败次数达上限就拒绝再试。"""
    cutoff = db.now() - config.LOGIN_FAIL_WINDOW_S
    row = db.query_one(
        "SELECT COUNT(*) AS n FROM login_attempts WHERE ident = ? AND ts >= ?", (ident, cutoff)
    )
    return bool(row) and row["n"] >= config.LOGIN_FAIL_MAX


def login_record_failure(ident: str) -> None:
    db.execute("INSERT INTO login_attempts(ident, ts) VALUES (?,?)", (ident, db.now()))


def login_clear_failures(ident: str) -> None:
    db.execute("DELETE FROM login_attempts WHERE ident = ?", (ident,))


def create_admin_session() -> Tuple[str, str]:
    sid = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    ts = db.now()
    db.execute(
        "INSERT INTO admin_sessions(sid, csrf, expires_at, last_seen, last_auth_at) "
        "VALUES (?,?,?,?,?)",
        (sid, csrf, ts + config.ADMIN_SESSION_ABSOLUTE_S, ts, ts),
    )
    return sid, csrf


def admin_session_valid(sid: Optional[str], csrf: Optional[str], need_csrf: bool) -> bool:
    """会话校验。绝对寿命与空闲两条线取先到者，写操作额外核对 CSRF。"""
    if not sid:
        return False
    row = db.query_one(
        "SELECT csrf, expires_at, last_seen FROM admin_sessions WHERE sid = ?", (sid,)
    )
    if row is None:
        return False
    ts = db.now()
    if row["expires_at"] < ts or (ts - row["last_seen"]) > config.ADMIN_SESSION_IDLE_S:
        db.execute("DELETE FROM admin_sessions WHERE sid = ?", (sid,))
        return False
    if need_csrf and not (csrf and hmac.compare_digest(csrf, row["csrf"])):
        return False

    db.execute("UPDATE admin_sessions SET last_seen = ? WHERE sid = ?", (ts, sid))
    return True


def admin_recently_authed(sid: str) -> bool:
    """敏感动作要求近期认证。超窗必须重新登录，不给长期会话直接发布的权力。"""
    row = db.query_one("SELECT last_auth_at FROM admin_sessions WHERE sid = ?", (sid,))
    if row is None:
        return False
    return (db.now() - row["last_auth_at"]) <= config.ADMIN_REAUTH_WINDOW_S


def drop_admin_session(sid: str) -> None:
    db.execute("DELETE FROM admin_sessions WHERE sid = ?", (sid,))


def idempotency_check(subject: str, action: str, key: Optional[str], body: str):
    """幂等键绑定身份、动作和请求摘要。

    返回 (命中的旧响应 或 None, 是否冲突)。
    同键同内容直接回放旧响应；同键不同内容判冲突，绝不产生第二次副作用。
    """
    if not key:
        return None, False
    key_hash = hashlib.sha256("{}|{}|{}".format(subject, action, key).encode()).hexdigest()
    body_sha = hashlib.sha256(body.encode()).hexdigest()
    row = db.query_one("SELECT body_sha, response FROM idempotency WHERE key_hash = ?", (key_hash,))
    if row is None:
        return None, False
    if row["body_sha"] != body_sha:
        return None, True
    return row["response"], False


def idempotency_store(subject: str, action: str, key: Optional[str], body: str, response: str) -> None:
    if not key:
        return
    key_hash = hashlib.sha256("{}|{}|{}".format(subject, action, key).encode()).hexdigest()
    body_sha = hashlib.sha256(body.encode()).hexdigest()
    db.execute(
        "INSERT OR REPLACE INTO idempotency(key_hash, subject, action, body_sha, response, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (key_hash, subject, action, body_sha, response, db.now()),
    )


def sha256_file(path) -> Tuple[str, int]:
    """算产物摘要与字节数。摘要只保证完整性，不能代替签名。"""
    h = hashlib.sha256()
    size = 0
    with open(path, "rb") as fp:
        while True:
            chunk = fp.read(65536)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size
