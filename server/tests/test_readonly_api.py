"""Offline ASGI tests: synthetic credentials and isolated SQLite, no sockets."""
import asyncio
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.readonly_config import Settings, load
from app.readonly_api import create_app, Window
from app import readonly_store

TOKEN = "synthetic_test_token_not_a_real_credential_12345678"
HASH = hashlib.sha256(TOKEN.encode()).hexdigest()
AUTH = {"Authorization": "Bearer " + TOKEN}
BASE = "/readonly/v1/"


def request(app, path="overview", method="GET", headers=None, host="127.0.0.1"):
    async def run():
        transport = httpx.ASGITransport(app=app, client=(host, 1234))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            return await client.request(method, path if path.startswith("/") else BASE + path,
                                        headers=AUTH if headers is None else headers)
    return asyncio.run(run())


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "data # % 中文.sqlite3"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE devices(device_id TEXT PRIMARY KEY,enabled INTEGER,last_seen INTEGER,last_status TEXT);
        CREATE TABLE logs(id INTEGER PRIMARY KEY, device_id TEXT,ts INTEGER,line TEXT);
        CREATE INDEX idx_logs_device ON logs(device_id,id);
        CREATE TABLE admin_sessions(sid TEXT);
        INSERT INTO admin_sessions VALUES('synthetic-admin-secret');
        CREATE TABLE commands(type TEXT,state TEXT);
        INSERT INTO commands VALUES('status','pending');
    """)
    conn.execute("INSERT INTO devices VALUES(?,?,?,?)", ("test-device", 1, 1234,
                 json.dumps({"uptime_s": 12, "wifi_rssi": -55, "app_version": "synthetic-secret"})))
    conn.execute("INSERT INTO devices VALUES(?,?,?,?)", ("other-device", 1, 1234, '{}'))
    lines = ["I (123) cloud: [state] 心跳HTTP成功，累计成功 42",
             "W (124) cloud: !!! 心跳失败 status=503", "Bearer synthetic-secret"]
    conn.executemany("INSERT INTO logs(device_id,ts,line) VALUES('test-device',1234,?)", [(s,) for s in lines])
    conn.execute("INSERT INTO logs(device_id,ts,line) VALUES('other-device',1234,'other-secret')")
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def enabled(database):
    return create_app(Settings(True, "test-device", HASH, database))


def mutate(path, sql, args=()):
    with sqlite3.connect(path) as conn:
        conn.execute(sql, args)


def test_config_disabled_and_invalid(tmp_path):
    assert load({}).enabled is False
    assert request(create_app(Settings())).status_code == 404
    env = {"PIANO_READONLY_ENABLED": "1", "PIANO_READONLY_DEVICE_ID": "test-device",
           "PIANO_READONLY_TOKEN_SHA256": HASH, "PIANO_READONLY_DB_PATH": str(tmp_path / "db")}
    assert load(env).enabled
    for name, bad in [("PIANO_READONLY_ENABLED", "secret"), ("PIANO_READONLY_DEVICE_ID", "*"),
                      ("PIANO_READONLY_DEVICE_ID", "../secret"), ("PIANO_READONLY_TOKEN_SHA256", HASH.upper()),
                      ("PIANO_READONLY_TOKEN_SHA256", ""), ("PIANO_READONLY_DB_PATH", "relative"),
                      ("PIANO_READONLY_DB_PATH", "\x00secret")]:
        with pytest.raises(RuntimeError, match="^READONLY_CONFIG_INVALID$") as exc:
            load(dict(env, **{name: bad}))
        assert exc.value.__suppress_context__
    for missing in ("PIANO_READONLY_DEVICE_ID", "PIANO_READONLY_TOKEN_SHA256", "PIANO_READONLY_DB_PATH"):
        with pytest.raises(RuntimeError, match="^READONLY_CONFIG_INVALID$"):
            load({k: v for k, v in env.items() if k != missing})
    with pytest.raises(RuntimeError, match="^READONLY_CONFIG_INVALID$"):
        create_app(Settings(True))


@pytest.mark.parametrize("headers", [{}, {"Cookie": "piano_admin=synthetic-admin-secret"},
    {"Cf-Access-Jwt-Assertion": TOKEN}, {"Authorization": "Bearer synthetic-device-token"},
    {"Authorization": "Bearer " + "x" * 43}, {"Authorization": "Basic " + TOKEN},
    {"Authorization": "Bearer " + TOKEN + " "}, {"Authorization": "Bearer " + "x" * 1000},
    [("Authorization", "Bearer " + TOKEN), ("Authorization", "Bearer " + TOKEN)]])
def test_authentication_negative(enabled, headers):
    result = request(enabled, headers=headers)
    assert result.status_code == 401
    assert result.headers['cache-control'] == 'no-store'
    assert TOKEN not in result.text and 'synthetic-admin-secret' not in result.text


def test_loopback_ignores_forwarded(enabled):
    assert request(enabled, host="192.0.2.1", headers={**AUTH, "X-Forwarded-For": "127.0.0.1"}).status_code == 403
    assert request(enabled, headers={**AUTH, "X-Forwarded-For": "192.0.2.1"}).status_code == 200
    assert request(enabled, host="::1").status_code == 200


@pytest.mark.parametrize("path", ["/admin/overview", "/admin/devices/test-device/commands", "/api/v1/device/heartbeat",
                                  "/docs", "/openapi.json", "/redoc", "/readonly/v1/status",
                                  "/readonly/v1/reboot", "/readonly/v1/apply_update"])
def test_routes_not_mounted(enabled, path):
    assert request(enabled, path).status_code == 404


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
def test_no_write_route(enabled, method):
    assert request(enabled, method=method).status_code == 405
    assert request(enabled, 'logs', method=method).status_code == 405


@pytest.mark.parametrize("path", ["overview?device_id=other-device", "overview?unused=1", "logs?device_id=other-device",
    "logs?limit=0", "logs?limit=101", "logs?limit=-1", "logs?limit=1.0", "logs?limit=01",
    "logs?limit=1&limit=2", "logs?before_id=0", "logs?before_id=9223372036854775808",
    "logs?before_id=1&before_id=2", "logs?sql=SELECT", "logs?x=" + "a" * 300])
def test_query_rejected(enabled, path):
    assert request(enabled, path).status_code == 400


def test_projection_scope_pagination_and_no_writes(enabled, database):
    with sqlite3.connect(database) as conn:
        before = list(conn.iterdump())
    result = request(enabled).json()
    assert result['device_id'] == 'test-device'
    assert result['status']['uptime_s'] == 12
    assert result['last_seen'] == 1234
    assert 'not_heartbeat_or_online_proof' in result['last_seen_semantics']
    assert 'app_version' not in json.dumps(result)
    first = request(enabled, 'logs?limit=2').json()
    assert first['logs'][0]['line'] == '[filtered]'
    assert first['logs'][1]['line'] == 'heartbeat_http_failure status=503'
    assert first['next_before_id'] == 2
    second = request(enabled, 'logs?limit=2&before_id=2').json()
    assert second['logs'][0]['line'] == 'heartbeat_http_success count=42'
    assert second['next_before_id'] is None
    assert 'other-secret' not in json.dumps(first)
    with sqlite3.connect(database) as conn:
        assert list(conn.iterdump()) == before


@pytest.mark.parametrize("raw", ['[]', 'null', '"synthetic-secret"', '{bad', '{' * 8000,
    json.dumps({'uptime_s': True, 'wifi_rssi': 'synthetic-secret', 'chip': 'secret', 'log_pending': -1}),
    json.dumps({'uptime_s': 12, 'padding': 'x' * 10000}), sqlite3.Binary(b'\xff')])
def test_historical_status_filtered(enabled, database, raw):
    mutate(database, 'UPDATE devices SET last_status=? WHERE device_id=?', (raw, 'test-device'))
    result = request(enabled)
    assert result.status_code == 200
    assert all(v is None for v in result.json()['status'].values())
    assert 'synthetic-secret' not in result.text


@pytest.mark.parametrize("raw", ['password=synthetic-secret', 'I (123) cloud: [state] 心跳HTTP成功，累计成功 42 token=secret',
    'I (123) cloud: [state] 心跳HTTP成功，累计成功 4294967296',
    'I (123) cloud: [state] 心跳HTTP成功，累计成功 42\n', '\x1b[32msecret',
    'W (124) cloud: !!! 心跳失败 status=999', 'x' * 100000, sqlite3.Binary(b'\xff')], ids=lambda value: 'raw-{}-bytes'.format(len(value)))
def test_historical_logs_filtered(enabled, database, raw):
    mutate(database, "INSERT INTO logs(device_id,ts,line) VALUES('test-device',1234,?)", (raw,))
    assert request(enabled, 'logs?limit=1').json()['logs'][0]['line'] == '[filtered]'


def test_sql_raw_read_caps(database):
    mutate(database, "UPDATE devices SET last_status=?", ('x' * 100000,))
    mutate(database, "UPDATE logs SET line=?", ('x' * 100000,))
    store = readonly_store.Store(database, 'test-device')
    row = store.overview()
    assert len(row['status_raw']) == readonly_store.STATUS_BYTES and row['status_size'] == 100000
    rows = store.logs(100, readonly_store.MAX_ID)
    assert all(len(row['line_raw']) == readonly_store.LINE_BYTES and row['line_size'] == 100000 for row in rows)
    with store.connection() as conn:
        assert conn.execute('PRAGMA query_only').fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            conn.execute('DELETE FROM logs')
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute('SELECT 1')


@pytest.mark.parametrize('kind', ['missing', 'no_tables', 'locked', 'budget'])
def test_store_unavailable_sanitized(database, tmp_path, monkeypatch, kind):
    path = database
    lock = None
    if kind == 'missing':
        path = tmp_path / 'private-secret-do-not-echo.sqlite'
    elif kind == 'no_tables':
        path = tmp_path / 'empty.sqlite'
        sqlite3.connect(path).close()
    elif kind == 'locked':
        lock = sqlite3.connect(path)
        lock.execute('BEGIN EXCLUSIVE')
    else:
        monkeypatch.setattr(readonly_store, 'QUERY_SECONDS', -1)
        monkeypatch.setattr(readonly_store, 'MAX_VM_STEPS', 0)
        with sqlite3.connect(path) as conn:
            conn.executemany("INSERT INTO logs(device_id,ts,line) VALUES('other',1,'x')", [()] * 3000)
            conn.execute('DROP INDEX idx_logs_device')
    try:
        app = create_app(Settings(True, 'test-device', HASH, path))
        result = request(app, 'logs' if kind == 'budget' else 'overview')
        assert result.status_code == 503
        assert result.json() == {'error': 'READONLY_STORE_UNAVAILABLE'}
        if kind == 'missing':
            assert not path.exists()
    finally:
        if lock is not None:
            lock.rollback()
            lock.close()


def test_bounded_rate_limit_and_reset(enabled):
    enabled.state.pre_auth = Window(2)
    assert request(enabled, headers={}).status_code == 401
    assert request(enabled, headers={}).status_code == 401
    assert request(enabled).status_code == 429
    enabled.state.pre_auth = Window(120)
    enabled.state.authed = Window(1)
    assert request(enabled).status_code == 200
    assert request(enabled).status_code == 429
    clock = [0]
    bucket = Window(1, lambda: clock[0])
    assert bucket.allow() and not bucket.allow()
    clock[0] = 60
    assert bucket.allow()
    assert not any(isinstance(v, dict) for v in vars(bucket).values())


def test_response_row_and_concurrency_budgets(enabled, database, monkeypatch):
    with sqlite3.connect(database) as conn:
        conn.executemany("INSERT INTO logs(device_id,ts,line) VALUES('test-device',1,'unknown')", [()] * 200)
    result = request(enabled, 'logs?limit=100')
    assert len(result.json()['logs']) == 100 and len(result.content) <= 32768
    for _ in range(4):
        assert enabled.state.slots.acquire(blocking=False)
    assert request(enabled).status_code == 503
    for _ in range(4):
        enabled.state.slots.release()
    from app import readonly_api
    monkeypatch.setattr(readonly_api, 'MAX_RESPONSE_BYTES', 1)
    assert request(enabled).json() == {'error': 'READONLY_RESPONSE_BUDGET'}


def test_environment_startup_error_is_fixed(monkeypatch):
    monkeypatch.setenv('PIANO_READONLY_ENABLED', '1')
    monkeypatch.setenv('PIANO_READONLY_DEVICE_ID', 'synthetic-secret/invalid')
    monkeypatch.setenv('PIANO_READONLY_TOKEN_SHA256', HASH)
    monkeypatch.setenv('PIANO_READONLY_DB_PATH', 'relative-synthetic-secret')
    with pytest.raises(RuntimeError, match='^READONLY_CONFIG_INVALID$') as exc:
        create_app()
    assert exc.value.__suppress_context__


def test_python39_syntax():
    import ast
    root = Path(__file__).resolve().parents[1] / 'app'
    for name in ('readonly_config.py', 'readonly_api.py', 'readonly_store.py', 'readonly_projection.py'):
        ast.parse((root / name).read_text(encoding='utf-8'), feature_version=(3, 9))


@pytest.fixture
def wal_database(database):
    conn = sqlite3.connect(database)
    try:
        assert conn.execute('PRAGMA journal_mode=WAL').fetchone()[0] == 'wal'
    finally:
        conn.close()
    return database


def test_wal_readonly_allows_coordination_sidecars(wal_database):
    # Cleanly closed WAL database: mode=ro can recreate coordination files.
    wal = Path(str(wal_database) + '-wal')
    shm = Path(str(wal_database) + '-shm')
    assert not wal.exists() and not shm.exists()
    store = readonly_store.Store(wal_database, 'test-device')
    with store.connection() as conn:
        before = list(conn.iterdump())
        assert wal.exists() and shm.exists()
        with pytest.raises(sqlite3.OperationalError):
            conn.execute('UPDATE devices SET enabled=0')
        assert list(conn.iterdump()) == before
    # This tests SQLite behavior, not deployment OS ACLs or Hermes permissions.


def test_wal_writer_uncommitted_and_committed_visibility(wal_database):
    app = create_app(Settings(True, 'test-device', HASH, wal_database))
    writer = sqlite3.connect(wal_database)
    try:
        writer.execute('PRAGMA wal_autocheckpoint=0')
        writer.execute("UPDATE devices SET last_seen=5678 WHERE device_id='test-device'")
        writer.execute("INSERT INTO logs(id,device_id,ts,line) VALUES(10,'test-device',5678,'unknown')")
        assert request(app).json()['last_seen'] == 1234
        assert [row['id'] for row in request(app, 'logs').json()['logs']] == [3, 2, 1]
        writer.commit()
        # Keep writer open: new committed data is in WAL, without a checkpoint.
        assert Path(str(wal_database) + '-wal').stat().st_size > 0
        assert request(app).json()['last_seen'] == 5678
        assert [row['id'] for row in request(app, 'logs').json()['logs']] == [10, 3, 2, 1]
    finally:
        writer.close()


@pytest.mark.parametrize('column', ['enabled', 'last_seen', 'ts', 'last_status', 'line'])
def test_one_mib_blobs_bounded_before_python(database, column):
    blob = sqlite3.Binary(b'x' * (1024 * 1024))
    # SQL identifiers below come solely from this fixed test parameter list.
    table = 'devices' if column in ('enabled', 'last_seen', 'last_status') else 'logs'
    mutate(database, 'UPDATE {} SET {}=?'.format(table, column), (blob,))
    store = readonly_store.Store(database, 'test-device')
    overview = store.overview()
    logs = store.logs(100)
    for row in [overview] + logs:
        for value in row.values():
            assert not isinstance(value, (str, bytes)) or len(value) <= readonly_store.STATUS_BYTES
    if column in ('enabled', 'last_seen'):
        assert overview[column] is None
    elif column == 'ts':
        assert all(row['ts'] is None for row in logs)
    elif column == 'last_status':
        assert overview['status_size'] == len(blob)
        assert len(overview['status_raw']) == readonly_store.STATUS_BYTES
    else:
        assert all(row['line_size'] == len(blob) and len(row['line_raw']) == readonly_store.LINE_BYTES
                   for row in logs)


@pytest.mark.parametrize('path', ['overview/', 'logs/'])
def test_large_host_slash_path_never_redirects(enabled, path):
    result = request(enabled, path, headers={**AUTH, 'Host': 'x' * 40000})
    assert result.status_code == 404
    assert 'location' not in result.headers
    assert len(result.content) <= 32768  # JSON body, not all HTTP bytes.


def test_max_id_first_page_and_exclusive_pagination(enabled, database):
    maximum = readonly_store.MAX_ID
    mutate(database, "INSERT INTO logs(id,device_id,ts,line) VALUES(?,'test-device',1234,'unknown')", (maximum,))
    store = readonly_store.Store(database, 'test-device')
    assert [row['id'] for row in store.logs(2)] == [maximum, 3]
    assert [row['id'] for row in store.logs(2, maximum)] == [3, 2]
    default = request(enabled, 'logs').json()
    assert [row['id'] for row in default['logs']] == [maximum, 3, 2, 1]
    first = request(enabled, 'logs?limit=1').json()
    assert first['logs'][0]['id'] == first['next_before_id'] == maximum
    assert first['cursor_semantics'] == 'exclusive_before_id'
    second = request(enabled, 'logs?limit=2&before_id=' + str(first['next_before_id'])).json()
    assert [row['id'] for row in second['logs']] == [3, 2]
    third = request(enabled, 'logs?limit=2&before_id=' + str(second['next_before_id'])).json()
    assert [row['id'] for row in third['logs']] == [1]
    assert third['next_before_id'] is None


def test_unexpected_exception_not_echoed(enabled, monkeypatch):
    def fail(self):
        raise RuntimeError('private path and synthetic-secret')
    monkeypatch.setattr(readonly_store.Store, 'overview', fail)
    result = request(enabled)
    assert result.status_code == 503 and result.json() == {'error': 'READONLY_UNAVAILABLE'}
