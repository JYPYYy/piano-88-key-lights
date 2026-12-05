"""`tools/check_release_precondition.py` 的测试（审查-OTA升级链路-20260924 第四节第 4 条）。

四种情形都用临时库构造：只有一个已批准版本（rc=0）、两个已批准（rc≠0）、
命令目标不是已批准版本（rc≠0）、一个已批准都没有（rc≠0）。另外钉住：过期命令不算、
--device 只看一台、库不会被改动、输出不含任何凭据、以及工具默认板型必须等于
`app/config.py` 的 SUPPORTED_BOARD（常量不许悄悄漂走）。

库用 `app.db` 建，保证表结构和线上一致；工具本身用子进程跑，拿的是真实退出码。
"""
import hashlib
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app import config, db

SERVER_DIR = Path(__file__).resolve().parents[1]
TOOL = SERVER_DIR / 'tools' / 'check_release_precondition.py'
BOARD = config.SUPPORTED_BOARD
DEVICE_A = 'ptest0000000a'
DEVICE_B = 'ptest0000000b'


def _release(version, state='approved', epoch=1, sequence=33, approved_at=1000):
    return dict(version=version, board=BOARD, size=1024, sha256='0' * 64, security_epoch=epoch,
                signed=1, state=state, created_at=900, approved_at=approved_at if state == 'approved' else None,
                approved_by='test' if state == 'approved' else None, release_sequence=sequence)


def _command(device, version, ttl=1800, state='pending', ack_status=None):
    return dict(command_id='cmd-' + device + '-' + version, device_id=device, param=version,
                ttl_s=ttl, state=state, ack_status=ack_status)


@pytest.fixture
def build_db(tmp_path, monkeypatch):
    """按 app.db 的真实表结构建一个临时库，返回建库函数。"""
    def build(releases=(), commands=()):
        path = tmp_path / 'precondition.sqlite3'
        monkeypatch.setattr(config, 'DB_PATH', path)
        monkeypatch.setattr(db, '_local', threading.local())
        db.init()
        for row in releases:
            db.execute("INSERT INTO releases(version,board,size,sha256,security_epoch,signed,state,"
                       "created_at,approved_at,approved_by,release_sequence) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (row['version'], row['board'], row['size'], row['sha256'], row['security_epoch'],
                        row['signed'], row['state'], row['created_at'], row['approved_at'],
                        row['approved_by'], row['release_sequence']))
        now = db.now()
        for row in commands:
            db.execute("INSERT INTO commands(command_id,device_id,type,param,expires_at,created_at,state,"
                       "ack_status) VALUES(?,?,?,?,?,?,?,?)",
                       (row['command_id'], row['device_id'], 'apply_update', row['param'],
                        now + row['ttl_s'], now, row['state'], row['ack_status']))
        conn = db.connect()
        conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        conn.execute('PRAGMA journal_mode=DELETE')   # 交给子进程读时是单个普通文件
        conn.commit()
        conn.close()
        db._local.conn = None
        return path
    return build


def run_tool(db_path, *extra, json_output=True):
    argv = [sys.executable, str(TOOL), '--db', str(db_path)]
    if json_output:
        argv.append('--json')
    argv.extend(extra)
    return subprocess.run(argv, capture_output=True, text=True, cwd=str(SERVER_DIR))


def payload(proc):
    assert proc.returncode in (0, 1), proc.stderr
    return json.loads(proc.stdout)


def test_one_approved_release_with_a_matching_command_target_passes(build_db):
    path = build_db(releases=[_release('0.1.34')], commands=[_command(DEVICE_A, '0.1.34')])
    proc = run_tool(path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    body = payload(proc)
    assert body['findings'] == []
    assert [row['version'] for row in body['approved']] == ['0.1.34']
    assert [(cmd['device_id'], cmd['param']) for cmd in body['live_commands']] == [(DEVICE_A, '0.1.34')]
    assert body['board'] == BOARD

    text = run_tool(path, json_output=False)
    assert text.returncode == 0
    assert '结论：OK' in text.stdout
    assert '已批准版本（1）' in text.stdout


def test_two_approved_releases_block_the_push(build_db):
    path = build_db(releases=[_release('0.1.34', sequence=34, approved_at=2000),
                              _release('0.1.35', sequence=35, approved_at=1000)])
    proc = run_tool(path)
    assert proc.returncode == 1, '两个已批准版本时必须非 0 退出'
    findings = payload(proc)['findings']
    assert len(findings) == 1
    assert '0.1.34' in findings[0] and '0.1.35' in findings[0]
    assert '2 个已批准版本' in findings[0]


def test_a_command_target_that_is_not_approved_blocks_the_push(build_db):
    path = build_db(releases=[_release('0.1.34'), _release('0.1.35', state='candidate', approved_at=None)],
                    commands=[_command(DEVICE_A, '0.1.35')])
    proc = run_tool(path)
    assert proc.returncode == 1, '命令目标不是已批准版本时必须非 0 退出'
    findings = payload(proc)['findings']
    assert len(findings) == 1
    assert DEVICE_A in findings[0] and '0.1.35' in findings[0] and '0.1.34' in findings[0]
    assert '固件会拒绝执行' in findings[0]

    text = run_tool(path, json_output=False)
    assert text.returncode == 1
    assert '不许推' in text.stdout


def test_no_approved_release_blocks_the_push(build_db):
    path = build_db(releases=[_release('0.1.34', state='candidate', approved_at=None)])
    proc = run_tool(path)
    assert proc.returncode == 1
    findings = payload(proc)['findings']
    assert len(findings) == 1 and '没有已批准的版本' in findings[0]


def test_expired_commands_are_ignored_like_the_server_does(build_db):
    """与服务端 _commanded_release 同一个判据：过期命令不参与清单选择，也不该报错。"""
    path = build_db(releases=[_release('0.1.34')],
                    commands=[_command(DEVICE_A, '0.1.35', ttl=-100)])
    proc = run_tool(path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    body = payload(proc)
    assert body['live_commands'] == [] and body['findings'] == []


def test_a_done_ack_that_has_not_expired_still_counts(build_db):
    """设备收到 apply_update 先回 done 再去取清单，所以 done 且未过期的命令照样算数。"""
    path = build_db(releases=[_release('0.1.34'), _release('0.1.35', state='candidate', approved_at=None)],
                    commands=[_command(DEVICE_A, '0.1.35', state='acked', ack_status='done')])
    proc = run_tool(path)
    assert proc.returncode == 1
    assert len(payload(proc)['live_commands']) == 1


def test_device_filter_looks_at_one_device_only(build_db):
    path = build_db(releases=[_release('0.1.34')],
                    commands=[_command(DEVICE_A, '0.1.34'),
                              _command(DEVICE_B, '0.1.35')])
    everything = run_tool(path)
    assert everything.returncode == 1, '不看 --device 时任何一台设备的坏目标都要被报出来'
    only_a = run_tool(path, '--device', DEVICE_A)
    assert only_a.returncode == 0, only_a.stdout + only_a.stderr
    body = payload(only_a)
    assert [cmd['device_id'] for cmd in body['live_commands']] == [DEVICE_A]
    assert body['device'] == DEVICE_A


def test_the_tool_does_not_write_to_the_database(build_db):
    path = build_db(releases=[_release('0.1.34')], commands=[_command(DEVICE_A, '0.1.34')])
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    before_stat = (path.stat().st_size, int(path.stat().st_mtime))
    for _ in range(2):
        assert run_tool(path).returncode == 0
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before, '库文件必须一个字节都没变'
    assert (path.stat().st_size, int(path.stat().st_mtime)) == before_stat


def test_output_carries_no_credentials_or_signatures(build_db):
    path = build_db(releases=[_release('0.1.34')], commands=[_command(DEVICE_A, '0.1.34')])
    for extra in (['--json'], []):
        proc = run_tool(path, *extra, json_output=bool(extra))
        blob = (proc.stdout + proc.stderr).lower()
        for forbidden in ('signature', 'secret', 'pass', 'token', 'private'):
            assert forbidden not in blob, '输出里不该出现 {}'.format(forbidden)


def test_a_production_database_path_is_refused_without_any_read(tmp_path):
    prod = Path('/var/lib/piano-backend/piano.sqlite3')
    proc = run_tool(prod)
    assert proc.returncode == 2, '生产库路径必须直接拒绝'
    assert '生产' in proc.stderr
    assert proc.stdout == ''


def test_a_missing_database_is_a_usage_error(tmp_path):
    proc = run_tool(tmp_path / 'nope.sqlite3')
    assert proc.returncode == 2
    assert '不存在' in proc.stderr


def test_help_documents_the_read_only_contract():
    proc = subprocess.run([sys.executable, str(TOOL), '--help'], capture_output=True, text=True)
    assert proc.returncode == 0
    assert '退出码' in proc.stdout and '只读' in proc.stdout
    assert '--device' in proc.stdout and '--json' in proc.stdout


def test_default_board_equals_the_service_configuration():
    spec = importlib.util.spec_from_file_location('check_release_precondition_tool', TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.DEFAULT_BOARD == config.SUPPORTED_BOARD, '常量漂了就会核对错板型'
    assert module.EXIT_OK == 0 and module.EXIT_VIOLATION == 1 and module.EXIT_USAGE == 2
    assert str(Path('/var/lib/piano-backend')) in module.PRODUCTION_DB_DIRS


def test_evaluate_uses_the_same_window_as_the_server(build_db, monkeypatch):
    """直接调函数这一层：now 传进去，在 expires_at 前后各看一次（边界是不含等号）。"""
    path = build_db(releases=[_release('0.1.34'), _release('0.1.35', state='candidate', approved_at=None)],
                    commands=[_command(DEVICE_A, '0.1.35', ttl=600)])
    spec = importlib.util.spec_from_file_location('check_release_precondition_tool', TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    conn = module.open_readonly(path)
    try:
        now = db.now()
        early_report, early_findings = module.evaluate(conn, BOARD, now=now - 100)
        assert len(early_findings) == 1 and len(early_report['live_commands']) == 1, '命令还没过期就算数'
        late_report, late_findings = module.evaluate(conn, BOARD, now=now + 600)
        assert late_report['live_commands'] == [] and late_findings == [], '到点就不算数（expires_at > now）'
    finally:
        conn.close()
