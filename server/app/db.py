"""SQLite 存储。单用户轻量场景，不引入额外数据库服务。"""
import sqlite3
import threading
import time
from typing import Any, Iterable, List, Optional, Tuple

from . import config

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    device_id     TEXT PRIMARY KEY,
    board         TEXT NOT NULL,
    secret_hash   TEXT NOT NULL,
    secret_salt   TEXT NOT NULL,
    enabled       INTEGER NOT NULL DEFAULT 1,
    created_at    INTEGER NOT NULL,
    last_seen     INTEGER,
    app_version   TEXT,
    last_status   TEXT
);

CREATE TABLE IF NOT EXISTS tokens (
    token_hash  TEXT PRIMARY KEY,
    device_id   TEXT NOT NULL,
    expires_at  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS releases (
    version         TEXT PRIMARY KEY,
    board           TEXT NOT NULL,
    size            INTEGER NOT NULL,
    sha256          TEXT NOT NULL,
    security_epoch  INTEGER NOT NULL,
    signed          INTEGER NOT NULL DEFAULT 0,
    state           TEXT NOT NULL,        -- candidate / approved / revoked
    created_at      INTEGER NOT NULL,
    approved_at     INTEGER,
    approved_by     TEXT,
    notes           TEXT
);

CREATE TABLE IF NOT EXISTS commands (
    command_id  TEXT PRIMARY KEY,
    device_id   TEXT NOT NULL,
    type        TEXT NOT NULL,
    param       TEXT,
    expires_at  INTEGER NOT NULL,
    created_at  INTEGER NOT NULL,
    state       TEXT NOT NULL,            -- pending / acked
    ack_status  TEXT,
    ack_detail  TEXT,
    acked_at    INTEGER
);

CREATE TABLE IF NOT EXISTS logs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id  TEXT NOT NULL,
    ts         INTEGER NOT NULL,
    line       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS admin_sessions (
    sid           TEXT PRIMARY KEY,
    csrf          TEXT NOT NULL,
    expires_at    INTEGER NOT NULL,   -- 绝对寿命上限
    last_seen     INTEGER NOT NULL,   -- 空闲判定用
    last_auth_at  INTEGER NOT NULL    -- 近期认证判定用，敏感动作要求它足够新
);

-- 登录失败计数。落库而不是只放内存，重启后退避仍然有效。
CREATE TABLE IF NOT EXISTS login_attempts (
    ident       TEXT NOT NULL,        -- 用户名 + 客户端IP 组合
    ts          INTEGER NOT NULL
);

-- 幂等键。绑定身份、动作和请求摘要：同键同内容只生效一次，同键不同内容判冲突。
CREATE TABLE IF NOT EXISTS idempotency (
    key_hash    TEXT PRIMARY KEY,
    subject     TEXT NOT NULL,
    action      TEXT NOT NULL,
    body_sha    TEXT NOT NULL,
    response    TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_logs_device ON logs(device_id, id);
CREATE INDEX IF NOT EXISTS idx_cmd_device ON commands(device_id, state);
CREATE INDEX IF NOT EXISTS idx_login_ident ON login_attempts(ident, ts);
"""


def connect() -> sqlite3.Connection:
    """每线程一个连接。FastAPI 的线程池会跨线程调用，共用连接不安全。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(config.DB_PATH), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn
    return conn


def init() -> None:
    conn = connect()
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()


def _migrate(conn: sqlite3.Connection) -> None:
    """老库平滑升级：只加列，不动已有数据。老记录的新列留空，比较时跳过。"""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(releases)")}
    if "release_sequence" not in columns:
        # 批准时从签名清单里读出来记下，用来保证后批准的序号只增不减。
        conn.execute("ALTER TABLE releases ADD COLUMN release_sequence INTEGER")


def query(sql: str, args: Iterable[Any] = ()) -> List[sqlite3.Row]:
    cur = connect().execute(sql, tuple(args))
    rows = cur.fetchall()
    cur.close()
    return rows


def query_one(sql: str, args: Iterable[Any] = ()) -> Optional[sqlite3.Row]:
    rows = query(sql, args)
    return rows[0] if rows else None


def execute(sql: str, args: Iterable[Any] = ()) -> int:
    conn = connect()
    cur = conn.execute(sql, tuple(args))
    conn.commit()
    rowcount = cur.rowcount
    cur.close()
    return rowcount


def executemany(sql: str, seq_of_args: Iterable[Iterable[Any]]) -> int:
    conn = connect()
    cur = conn.executemany(sql, [tuple(a) for a in seq_of_args])
    conn.commit()
    rowcount = cur.rowcount
    cur.close()
    return rowcount


def now() -> int:
    return int(time.time())


def prune_logs(device_id: str) -> None:
    """每设备日志条数封顶，超出淘汰最旧的。磁盘占用必须有上界。"""
    execute(
        "DELETE FROM logs WHERE device_id = ? AND id NOT IN "
        "(SELECT id FROM logs WHERE device_id = ? ORDER BY id DESC LIMIT ?)",
        (device_id, device_id, config.MAX_LOGS_PER_DEVICE),
    )


def prune_expired() -> None:
    """清掉过期令牌、过期会话、旧登录计数、旧幂等键和已过期未 ack 的命令。"""
    ts = now()
    conn = connect()
    conn.execute("DELETE FROM tokens WHERE expires_at < ?", (ts,))
    conn.execute(
        "DELETE FROM admin_sessions WHERE expires_at < ? OR last_seen < ?",
        (ts, ts - config.ADMIN_SESSION_IDLE_S),
    )
    conn.execute("DELETE FROM login_attempts WHERE ts < ?", (ts - config.LOGIN_FAIL_WINDOW_S,))
    conn.execute("DELETE FROM idempotency WHERE created_at < ?", (ts - config.IDEMPOTENCY_TTL_S,))
    conn.execute(
        "UPDATE commands SET state = 'acked', ack_status = 'expired' "
        "WHERE state = 'pending' AND expires_at <= ?",
        (ts,),
    )
    conn.commit()
