"""交叉引用测试：把「推前核对工具」的 live-update 判定与服务端 `_commanded_release` 钉在一起。

为什么需要这个文件（项目状态文件「已知问题 7」）：
`server/tools/check_release_precondition.py:live_update_commands()` 的判据是**抄**服务端
`server/app/routes_device.py:_commanded_release()` 的 —— `expires_at > now`
且 `(state = 'pending' OR ack_status = 'done')`、每台设备取最新一条
（`ORDER BY created_at DESC, rowid DESC`）。两边原先没有任何交叉引用测试：
服务端哪天改了 WHERE，工具不会报错，只会**静默变旧**，在推 OTA 前给出错误的「可以推」。
这个文件在**同一份临时库、同一个用例里**把两边摆在一起对照 ——
工具跑子进程拿真实退出码，服务端直接调 `routes_device._commanded_release()`。

钉住的等价关系（每个用例结尾都调 `assert_contract()` 一次对照完）：

    A) 工具列出的 live 命令 ⟺ 服务端那条命令查询挑中的行（同 command_id、同 param）
    B) 命令目标已批准 ⟺ 服务端 `_commanded_release` 挑出来的版本就是命令目标
    C) 命令目标未批准 ⇒ 服务端 `_commanded_release` 返 None，兜底的 `_approved_release()`
       是**另一个**版本（或压根没有），而工具必须报出那条「不是已批准版本」的告警
    D) 最危险的方向单独硬判：工具说「可以推」（rc=0）⇒ 服务端挑中的确实是命令目标

覆盖到的情形：唯一一条 pending 且目标已批准；ack(done) 仍算数（成功的与目标未批准的两种）；
ack(failed) 不算；已过期不算；`expires_at` 边界是严格大于（不是 >=）；同设备多条取最新
（同一 created_at 秒靠 rowid 决胜，created_at 不同时 created_at 先决）；别的 type 不算
（以及它比更新时不遮蔽 apply_update）；别的设备不算；命令目标已批准 vs 未批准；
两个已批准版本时工具拦下但两边对命令目标没有分歧；一个已批准都没有；一条命令都没有。

库用 `app.db` 建，保证表结构与线上一致（跟 `test_release_precondition_tool.py` 一样的写法）。
"""
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app import config, db
from app import routes_device

SERVER_DIR = Path(__file__).resolve().parents[1]
TOOL = SERVER_DIR / 'tools' / 'check_release_precondition.py'
BOARD = config.SUPPORTED_BOARD
DEVICE_A = 'ptest0000000a'
DEVICE_B = 'ptest0000000b'


# ---------------------------------------------------------------- 造数据

def _release(version, state='approved', epoch=1, sequence=33, approved_at=1000):
    return dict(version=version, state=state, epoch=epoch, sequence=sequence,
                approved_at=approved_at if state == 'approved' else None)


def _command(device, version, ttl=1800, state='pending', ack_status=None,
             created_at=None, expires_at=None, command_type='apply_update'):
    return dict(command_id='cmd-{}-{}-{}'.format(device[-1], command_type, version),
                device_id=device, version=version, ttl_s=ttl, state=state,
                ack_status=ack_status, created_at=created_at, expires_at=expires_at,
                command_type=command_type)


@pytest.fixture
def build_db(tmp_path, monkeypatch):
    """按 app.db 的真实表结构建一份临时库，返回建库函数。"""
    def build(releases=(), commands=()):
        path = tmp_path / 'contract.sqlite3'
        monkeypatch.setattr(config, 'DB_PATH', path)
        monkeypatch.setattr(db, '_local', threading.local())
        db.init()
        for row in releases:
            db.execute(
                "INSERT INTO releases(version,board,size,sha256,security_epoch,signed,state,"
                "created_at,approved_at,approved_by,release_sequence) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (row['version'], BOARD, 1024, '0' * 64, row['epoch'], 1, row['state'],
                 900, row['approved_at'], 'test' if row['state'] == 'approved' else None,
                 row['sequence']))
        base_now = db.now()
        for row in commands:
            expires = row['expires_at'] if row['expires_at'] is not None else base_now + row['ttl_s']
            created = row['created_at'] if row['created_at'] is not None else base_now
            db.execute(
                "INSERT INTO commands(command_id,device_id,type,param,expires_at,created_at,"
                "state,ack_status) VALUES(?,?,?,?,?,?,?,?)",
                (row['command_id'], row['device_id'], row['command_type'], row['version'],
                 expires, created, row['state'], row['ack_status']))
        conn = db.connect()
        conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        conn.execute('PRAGMA journal_mode=DELETE')   # 工具子进程要按单个普通文件读
        conn.commit()
        conn.close()
        db._local.conn = None
        return path
    return build


# ---------------------------------------------------------------- 两边的观测

def load_tool_module():
    spec = importlib.util.spec_from_file_location('check_release_precondition_contract', TOOL)
    assert spec is not None and spec.loader is not None, TOOL
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_tool(db_path, *extra):
    return subprocess.run([sys.executable, str(TOOL), '--db', str(db_path), '--json', *extra],
                          capture_output=True, text=True, cwd=str(SERVER_DIR))


class _ServerProbe:
    """记下服务端在同一个库上实际发过的查询与返回行。

    用来证明「工具列的那条命令」和「服务端挑的那条命令」是同一条 —— 只看
    `_commanded_release()` 的返回值是分不清它挑了哪条命令的（目标未批准时它返 None）。
    """

    def __init__(self, monkeypatch):
        self.calls = []
        real_query_one = db.query_one
        probe = self

        def spy(sql, args=()):
            row = real_query_one(sql, args)
            probe.calls.append((sql, tuple(args), row))
            return row

        monkeypatch.setattr(db, 'query_one', spy)


def _resolve_command_id(device, param):
    """服务端那条查询只 `SELECT param`，所以这里按 (device, param) 反查 command_id，
    好在同一个用例里对照「两边挑的是不是同一条命令」。

    本文件每个场景里同一台设备的参数互不相同，所以反查唯一；不唯一就直接判失败（不能假装对照过）。
    """
    rows = db.query("SELECT command_id FROM commands WHERE device_id = ? AND param = ?",
                    (device, param))
    assert len(rows) == 1, '反查命令身份不唯一：device={} param={} -> {}'.format(
        device, param, [row['command_id'] for row in rows])
    return rows[0]['command_id']


class Observation:
    """一次「同一个库、同一个用例」上两边的观测结果。"""

    def __init__(self, tool_rc, tool_body, server_commands, server_versions,
                 fallback_version, approved_versions, probe, path):
        self.tool_rc = tool_rc
        self.tool = tool_body
        self._server_commands = server_commands
        self._server_versions = server_versions
        self.fallback_version = fallback_version
        self.approved_versions = approved_versions
        self.probe = probe
        self.path = path

    @property
    def findings(self):
        return self.tool['findings']

    @property
    def tool_live(self):
        return self.tool['live_commands']

    def server_command(self, device):
        return self._server_commands[device]

    def server_version(self, device):
        return self._server_versions[device]


def observe(build_db, monkeypatch, releases=(), commands=(), devices=(DEVICE_A,)):
    """同一个库上：先跑工具（子进程，真实退出码），再问服务端挑了什么。"""
    path = build_db(releases=releases, commands=commands)
    proc = run_tool(path)
    assert proc.returncode in (0, 1), \
        '工具只该用 0/1 表示判定：rc={}\n{}\n{}'.format(proc.returncode, proc.stdout, proc.stderr)
    body = json.loads(proc.stdout)

    probe = _ServerProbe(monkeypatch)
    server_commands, server_versions = {}, {}
    for device in devices:
        before = len(probe.calls)
        release = routes_device._commanded_release(device)
        assert len(probe.calls) > before, '服务端一条查询都没发？'
        sql, _args, row = probe.calls[before]
        assert 'FROM commands' in sql, '服务端第一条查询应该是那条命令查询：{}'.format(sql)
        server_commands[device] = (None if row is None else
                                   dict(command_id=_resolve_command_id(device, row['param']),
                                        param=row['param']))
        server_versions[device] = None if release is None else release['version']
    fallback = routes_device._approved_release()
    return Observation(proc.returncode, body, server_commands, server_versions,
                       None if fallback is None else fallback['version'],
                       {row['version'] for row in body['approved']}, probe, path)


def assert_contract(obs, devices=(DEVICE_A,)):
    """一次把两边摆在一起对照：A / B / C / D 四条等价关系（见模块 docstring）。"""
    live_by_device = {}
    for cmd in obs.tool_live:
        live_by_device.setdefault(cmd['device_id'], []).append(cmd)
    assert set(live_by_device) <= set(devices), \
        '工具报了没被对照的设备：{}'.format(sorted(set(live_by_device) - set(devices)))

    for device in devices:
        live = live_by_device.get(device, [])
        assert len(live) <= 1, '每台设备最多一条 live 命令'
        server_cmd = obs.server_command(device)
        server_version = obs.server_version(device)
        target = live[0]['param'] if live else None

        # A) 两边挑中的必须是同一条命令
        if live:
            assert server_cmd is not None, \
                '工具列了 {} 的 live 命令，服务端却一条没挑到'.format(device)
            assert (server_cmd['command_id'], server_cmd['param']) == (live[0]['command_id'], target), \
                '两边挑的不是同一条命令：工具 {} / 服务端 {}'.format(
                    (live[0]['command_id'], target), (server_cmd['command_id'], server_cmd['param']))
        else:
            assert server_cmd is None, \
                '工具说 {} 没有 live 命令，服务端却挑了 {}'.format(device, server_cmd['command_id'])

        if target is None:
            assert server_version is None, '没有命令时服务端不该走命令分支'
            assert not [f for f in obs.findings if '不是已批准版本' in f]
            continue

        # B) 目标已批准 ⟺ 服务端挑出的版本就是命令目标
        approved = target in obs.approved_versions
        assert (server_version == target) == approved, \
            '目标已批准={} 与服务端挑出的版本={!r}（目标 {!r}）不一致'.format(
                approved, server_version, target)

        mismatch = [f for f in obs.findings if '不是已批准版本' in f and device in f]
        if approved:
            assert not mismatch, '目标是已批准版本，工具不该报对不上：{}'.format(mismatch)
        else:
            # C) 目标未批准：服务端返 None，兜底是另一个版本（或压根没有），工具必须报出来
            assert server_version is None
            assert (obs.fallback_version is None) == (obs.approved_versions == set()), \
                '兜底版本 {!r} 与已批准集合 {} 对不上'.format(
                    obs.fallback_version, obs.approved_versions)
            if obs.fallback_version is not None:
                assert obs.fallback_version != target, '兜底版本不能等于未批准的目标'
            assert len(mismatch) == 1, '目标未批准时必须报一条对不上的告警：{}'.format(obs.findings)
            if len(obs.approved_versions) == 1:
                only = next(iter(obs.approved_versions))
                assert obs.fallback_version == only
                assert only in mismatch[0], \
                    '告警里写的「会下发的清单版本」必须是真的那个：{}'.format(mismatch[0])

    # 工具自己的退出码契约：rc=0 ⟺ 没有 findings
    assert (obs.tool_rc == 0) == (obs.findings == []), (obs.tool_rc, obs.findings)

    # D) 最危险的方向：工具说「可以推」，服务端就必须挑命令目标，不能挑别的版本
    if obs.tool_rc == 0:
        assert len(obs.approved_versions) == 1, '可以推的前提是恰好一个已批准版本'
        for device in devices:
            live = live_by_device.get(device, [])
            if live:
                assert obs.server_version(device) == live[0]['param'], \
                    '工具说可以推，服务端却挑别的版本：{}'.format(obs.server_version(device))
    else:
        reasons_ok = (len(obs.approved_versions) != 1) or any(
            live_by_device.get(device)
            and live_by_device[device][0]['param'] not in obs.approved_versions
            for device in devices)
        assert reasons_ok, '工具报不许推，但两边都找不出真实理由：{}'.format(obs.findings)


# ---------------------------------------------------------------- 用例

def test_a_pending_command_pointing_at_the_only_approved_release_is_clean_on_both_sides(
        build_db, monkeypatch):
    """最常见的好情形：唯一一条 pending 命令，目标就是唯一那个已批准版本。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.34')])
    assert obs.tool_rc == 0, obs.tool
    assert obs.server_version(DEVICE_A) == '0.1.34'
    assert_contract(obs)


def test_a_done_ack_pointing_at_the_approved_release_is_clean_on_both_sides(
        build_db, monkeypatch):
    """设备先回 ack(done) 再去取清单：目标已批准时两边都照样放行。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.34', state='acked', ack_status='done')])
    assert obs.tool_rc == 0, obs.tool
    assert obs.server_version(DEVICE_A) == '0.1.34'
    assert_contract(obs)


def test_a_done_ack_with_an_unapproved_target_counts_on_both_sides(build_db, monkeypatch):
    """done 且未过期的命令必须还算数 —— 目标不是已批准版本时两边都要按这条命令判。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34'), _release('0.1.35', state='candidate')],
                  commands=[_command(DEVICE_A, '0.1.35', state='acked', ack_status='done')])
    assert obs.tool_rc == 1
    assert [c['param'] for c in obs.tool_live] == ['0.1.35']
    assert obs.server_command(DEVICE_A) is not None, '服务端也得把 done 那条挑出来'
    assert obs.server_version(DEVICE_A) is None and obs.fallback_version == '0.1.34'
    assert_contract(obs)


def test_a_failed_ack_does_not_count_on_either_side(build_db, monkeypatch):
    """ack(failed) 的命令两边都不算数（固件已经把升级判死了）。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.35', state='acked', ack_status='failed')])
    assert obs.tool_rc == 0, obs.tool
    assert obs.tool_live == []
    assert obs.server_command(DEVICE_A) is None, 'failed 那条不算数'
    assert obs.server_version(DEVICE_A) is None and obs.fallback_version == '0.1.34'
    assert_contract(obs)


def test_an_expired_command_is_ignored_on_both_sides(build_db, monkeypatch):
    """过期命令不参与清单选择，两边都不算数、也都不该报错。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.34', ttl=-100)])
    assert obs.tool_rc == 0 and obs.tool_live == []
    assert obs.server_command(DEVICE_A) is None
    assert_contract(obs)


def test_the_expiry_boundary_is_strictly_greater_than_on_both_sides(build_db, monkeypatch):
    """边界钉在 expires_at 那一秒：两边都必须判「不算数」（判据是 > 不是 >=）。

    工具子进程拿的是真实时间、钉不到边界上，所以这里把两边的判定函数用**同一个 now 值**
    在同一个库上对照：`module.evaluate(now=...)` 与服务端 `db.now()` 被钉成同一个数。
    """
    boundary = int(time.time()) + 600
    path = build_db(releases=[_release('0.1.34')],
                    commands=[_command(DEVICE_A, '0.1.34', expires_at=boundary)])
    module = load_tool_module()
    for at, expected in ((boundary - 1, True), (boundary, False)):
        monkeypatch.setattr(db, 'now', lambda at=at: at)
        server_release = routes_device._commanded_release(DEVICE_A)
        conn = module.open_readonly(path)
        try:
            report, _findings = module.evaluate(conn, BOARD, now=at)
        finally:
            conn.close()
        assert (server_release is not None) == expected, \
            'now={} 时服务端：{}'.format(at, server_release)
        assert (len(report['live_commands']) == 1) == expected, \
            'now={} 时工具：{}'.format(at, report['live_commands'])


def test_two_commands_in_the_same_second_are_broken_by_rowid_on_both_sides(
        build_db, monkeypatch):
    """同一秒里的两条命令靠 rowid 决胜：后插的那条在两边都要赢。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.33', state='candidate'), _release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.33'),
                            _command(DEVICE_A, '0.1.34')])
    assert obs.tool_rc == 0, obs.tool
    assert [c['param'] for c in obs.tool_live] == ['0.1.34']
    assert obs.server_command(DEVICE_A)['command_id'] == obs.tool_live[0]['command_id']
    assert obs.server_version(DEVICE_A) == '0.1.34'
    assert_contract(obs)


def test_created_at_decides_before_rowid_on_both_sides(build_db, monkeypatch):
    """created_at 不同时先按 created_at 决胜（rowid 只兜同一秒）：

    先插的那条 created_at 更新 —— 两边都得挑它，尽管它的 rowid 更小。
    """
    base = int(time.time())
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.34', created_at=base),
                            _command(DEVICE_A, '0.1.33', created_at=base - 5)])
    assert obs.tool_rc == 0, obs.tool
    assert [c['param'] for c in obs.tool_live] == ['0.1.34']
    assert obs.server_version(DEVICE_A) == '0.1.34'
    assert_contract(obs)


def test_the_newest_command_wins_even_when_its_target_is_not_approved(build_db, monkeypatch):
    """最新那条命令的目标不是已批准版本：服务端返 None 去下发兜底那个，
    工具必须明确报「命令目标不是已批准版本」并写出真实会下发的版本。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.34'),
                            _command(DEVICE_A, '0.1.35')])
    assert obs.tool_rc == 1
    assert [c['param'] for c in obs.tool_live] == ['0.1.35']
    assert obs.server_command(DEVICE_A)['param'] == '0.1.35'
    assert obs.server_version(DEVICE_A) is None and obs.fallback_version == '0.1.34'
    assert_contract(obs)


def test_another_command_type_is_not_an_update_command_on_either_side(build_db, monkeypatch):
    """别的 type（reboot）不是升级命令，两边都不算数。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.35', command_type='reboot')])
    assert obs.tool_rc == 0, obs.tool
    assert obs.tool_live == []
    assert obs.server_command(DEVICE_A) is None
    assert_contract(obs)


def test_a_newer_command_of_another_type_does_not_shadow_the_update_command(
        build_db, monkeypatch):
    """更新的 reboot 命令不许把 apply_update 那条遮掉（两边都只按 type='apply_update' 挑）。"""
    base = int(time.time())
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.34', created_at=base),
                            _command(DEVICE_A, '0.1.35', created_at=base + 5,
                                     command_type='reboot')])
    assert obs.tool_rc == 0, obs.tool
    assert [c['param'] for c in obs.tool_live] == ['0.1.34']
    assert obs.server_version(DEVICE_A) == '0.1.34'
    assert_contract(obs)


def test_another_device_is_not_this_device_on_either_side(build_db, monkeypatch):
    """每台设备各判各的：A 的目标已批准（两边都放行），B 的目标不是（两边都拦）。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34')],
                  commands=[_command(DEVICE_A, '0.1.34'),
                            _command(DEVICE_B, '0.1.35')],
                  devices=(DEVICE_A, DEVICE_B))
    assert obs.tool_rc == 1, 'B 的目标不是已批准版本，整体必须拦下'
    assert sorted(c['device_id'] for c in obs.tool_live) == [DEVICE_A, DEVICE_B]
    assert obs.server_version(DEVICE_A) == '0.1.34'
    assert obs.server_version(DEVICE_B) is None and obs.fallback_version == '0.1.34'
    assert_contract(obs, devices=(DEVICE_A, DEVICE_B))

    # 工具的 --device 过滤要和服务端「只看这台设备」的结果一致
    only_a = run_tool(obs.path, '--device', DEVICE_A)
    assert only_a.returncode == 0, only_a.stdout + only_a.stderr
    body_a = json.loads(only_a.stdout)
    assert [(c['device_id'], c['param']) for c in body_a['live_commands']] == [(DEVICE_A, '0.1.34')]
    assert body_a['findings'] == []
    assert obs.server_command(DEVICE_A)['param'] == body_a['live_commands'][0]['param']
    assert obs.server_version(DEVICE_A) == '0.1.34'

    only_b = run_tool(obs.path, '--device', DEVICE_B)
    assert only_b.returncode == 1, 'B 的目标不是已批准版本'
    body_b = json.loads(only_b.stdout)
    assert [(c['device_id'], c['param']) for c in body_b['live_commands']] == [(DEVICE_B, '0.1.35')]
    assert obs.server_command(DEVICE_B)['param'] == body_b['live_commands'][0]['param']
    assert obs.server_version(DEVICE_B) is None


def test_two_approved_releases_make_the_tool_refuse_without_claiming_a_mismatch(
        build_db, monkeypatch):
    """两个已批准版本时工具会因为「不只一个」拦下，但两边对命令目标没有分歧 ——
    服务端照样挑命令指定的那个，工具也不该说「对不上」。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34', sequence=34, approved_at=2000),
                            _release('0.1.35', sequence=35, approved_at=1000)],
                  commands=[_command(DEVICE_A, '0.1.34')])
    assert obs.tool_rc == 1
    assert len(obs.findings) == 1 and '2 个已批准版本' in obs.findings[0]
    assert obs.server_version(DEVICE_A) == '0.1.34'
    assert_contract(obs)


def test_no_approved_release_at_all_blocks_the_push_and_the_server_has_nothing_to_serve(
        build_db, monkeypatch):
    """一个已批准都没有：服务端会 404（_commanded_release 与 _approved_release 都 None），
    工具必须同时报「没有已批准的版本」和「命令目标不是已批准版本」。"""
    obs = observe(build_db, monkeypatch,
                  releases=[_release('0.1.34', state='candidate')],
                  commands=[_command(DEVICE_A, '0.1.34')])
    assert obs.tool_rc == 1
    assert len(obs.findings) == 2, obs.findings
    assert any('没有已批准的版本' in f for f in obs.findings)
    assert obs.fallback_version is None and obs.server_version(DEVICE_A) is None
    assert_contract(obs)


def test_no_command_at_all_means_the_server_falls_back_to_the_only_approved_release(
        build_db, monkeypatch):
    """一条命令都没有：服务端走兜底（最近批准的那个），工具这边没有命令要对，就应该放行。"""
    obs = observe(build_db, monkeypatch, releases=[_release('0.1.34')], commands=[])
    assert obs.tool_rc == 0 and obs.tool_live == []
    assert obs.server_command(DEVICE_A) is None
    assert obs.server_version(DEVICE_A) is None and obs.fallback_version == '0.1.34'
    assert_contract(obs)
