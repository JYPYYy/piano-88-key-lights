#!/usr/bin/env python3
"""推 OTA 之前的只读前置核对（审查-OTA升级链路-20260924 第四节第 4 条 / 第二节 S1）。

推之前要确认「只有一个已批准的新版本」；还要确认设备那条未过期的 `apply_update` 命令
指向的就是会下发的清单版本。以前只能人肉看库，这里做成一条只读命令。

只做三件事，全是读：
  1. 列出 board 下所有 `state='approved'` 的版本 —— 一个都没有、或不止一个就告警；
  2. 列出未过期、且（还在 pending 或已回 done）的 `apply_update` 命令目标；
  3. 逐条核对命令目标：目标不是已批准版本时，服务端会把「最近批准的那个」当清单发下去
     （`server/app/routes_device.py` 的 `_commanded_release`），设备会因为清单与命令不一致
     而拒绝升级 —— 告警。

退出码：0 = 前置条件成立，可以推；1 = 有告警，不许推；2 = 用法或读取错误。

只读保证：库以 sqlite3 的 `file:...?mode=ro` 打开，只跑 SELECT，不执行任何写语句，
不调用任何 HTTP 接口（也就不会碰 admin API），不连生产（`/var/lib/piano-backend` 下的
库直接拒绝，不做任何读取）。输出只含版本号、板型、设备号、时间戳和计数；不打印令牌、
密钥、签名正文或任何清单内容。

用法：
    python3 tools/check_release_precondition.py --db /path/to/piano.sqlite3
    python3 tools/check_release_precondition.py --db ... --device ptest00000001 --json
"""
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from urllib.parse import quote

# 必须与 app/config.py 的 SUPPORTED_BOARD 相同（tests/test_release_precondition_tool.py 钉住一致性）。
DEFAULT_BOARD = 'esp32s3-zero-4mb'

# 生产库位置（见项目状态文件）：一律不连、连 stat 都不做就直接拒。
PRODUCTION_DB_DIRS = tuple(dict.fromkeys(('/var/lib/piano-backend', str(Path('/var/lib/piano-backend')))))

EXIT_OK = 0
EXIT_VIOLATION = 1
EXIT_USAGE = 2


class UsageError(Exception):
    """参数、路径或库结构不可用 —— 对应退出码 2。"""


def open_readonly(db_path):
    """只读打开指定库。返回 sqlite3.Connection。"""
    requested = Path(db_path).expanduser()
    resolved = requested.resolve()
    for forbidden in PRODUCTION_DB_DIRS:
        root = Path(forbidden)
        resolved_root = root.resolve()
        if (requested == root or root in requested.parents or
                resolved == resolved_root or resolved_root in resolved.parents):
            raise UsageError('{} 在生产库目录 {} 下，本工具不连生产（请对副本或本地库跑）'.format(
                requested, forbidden))
    if not requested.is_file():
        raise UsageError('库文件不存在或不是普通文件：{}'.format(requested))
    try:
        conn = sqlite3.connect('file:{}?mode=ro'.format(quote(str(resolved))), uri=True)
    except sqlite3.Error as error:
        raise UsageError('以只读方式打开失败：{}（{}）'.format(requested, error))
    conn.row_factory = sqlite3.Row
    return conn


def approved_releases(conn, board):
    try:
        rows = conn.execute(
            "SELECT version, security_epoch, release_sequence, approved_at, signed FROM releases "
            "WHERE state = 'approved' AND board = ? "
            "ORDER BY approved_at DESC, version DESC",
            (board,),
        ).fetchall()
    except sqlite3.DatabaseError as error:
        raise UsageError('读 releases 表失败：{}'.format(error))
    return [dict(row) for row in rows]


def live_update_commands(conn, now, device=None):
    """未过期、且还没结束的 apply_update 命令；每台设备只留最新一条。

    判定与 server/app/routes_device.py:_commanded_release 完全一致：
    expires_at > now 且 (state = 'pending' 或 ack_status = 'done')。
    """
    sql = ("SELECT command_id, device_id, param, state, ack_status, expires_at, created_at "
           "FROM commands WHERE type = 'apply_update' AND expires_at > ? "
           "AND (state = 'pending' OR ack_status = 'done')")
    params = [now]
    if device:
        sql += " AND device_id = ?"
        params.append(device)
    sql += " ORDER BY created_at DESC, rowid DESC"
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.DatabaseError as error:
        raise UsageError('读 commands 表失败：{}'.format(error))

    latest = {}
    for row in rows:
        latest.setdefault(row['device_id'], dict(row))
    return [latest[key] for key in sorted(latest)]


def evaluate(conn, board, device=None, now=None):
    """返回 (报告 dict, 告警 list[str])。不写库、不联网。"""
    now = int(time.time()) if now is None else int(now)
    approved = approved_releases(conn, board)
    commands = live_update_commands(conn, now, device)
    approved_versions = {row['version'] for row in approved}
    newest = approved[0]['version'] if approved else None

    findings = []
    if not approved:
        findings.append('没有已批准的版本：设备取清单会 404，推之前先把目标版本批下来')
    elif len(approved) > 1:
        findings.append('有 {} 个已批准版本（{}）：清单取最近批准的那个，可能不是命令指定的版本；'
                        '推之前只留目标版本一个'.format(
                            len(approved), '、'.join(row['version'] for row in approved)))
    for cmd in commands:
        if cmd['param'] not in approved_versions:
            findings.append('设备 {} 的命令目标 {} 不是已批准版本：会下发的清单是 {}，'
                            '固件会拒绝执行（升级失败）'.format(
                                cmd['device_id'], cmd['param'], newest or '（无）'))

    report = {
        'db': None,                 # 由 main 填
        'board': board,
        'device': device,
        'server_time': now,
        'approved': approved,
        'live_commands': commands,
        'findings': findings,
    }
    return report, findings


def render_text(report, db_display):
    lines = ['== 推 OTA 前置核对（只读）==',
             '库：{}（只读打开）'.format(db_display),
             '板型：{}'.format(report['board']),
             '服务器时间：{}'.format(report['server_time'])]
    if report['device']:
        lines.append('只看设备：{}'.format(report['device']))
    lines.append('已批准版本（{}）：'.format(len(report['approved'])))
    for row in report['approved']:
        lines.append('  - {}  epoch={} sequence={} approved_at={}'.format(
            row['version'], row['security_epoch'], row['release_sequence'], row['approved_at']))
    lines.append('未过期的 apply_update 命令（{}）：'.format(len(report['live_commands'])))
    for cmd in report['live_commands']:
        lines.append('  - 设备 {} → {}（过期于 {}）'.format(
            cmd['device_id'], cmd['param'], cmd['expires_at']))
    if report['findings']:
        lines.append('结论：不许推，{} 条告警：'.format(len(report['findings'])))
        for finding in report['findings']:
            lines.append('  ! {}'.format(finding))
    else:
        lines.append('结论：OK，前置条件成立（恰好一个已批准版本，且没有对不上的命令目标）')
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='推 OTA 之前的只读前置核对：数一数有几个已批准版本，'
                    '再核对未过期的 apply_update 命令目标与清单版本是否一致。',
        epilog='退出码：0=前置条件成立；1=有告警，不许推；2=用法或读取错误。'
               '本工具只读、不联网、不连生产库、不打印令牌/密钥/签名正文。',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--db', required=True,
                        help='要核对的 sqlite 库路径（只读打开；/var/lib/piano-backend 下的生产库会被拒）')
    parser.add_argument('--board', default=DEFAULT_BOARD,
                        help='板型，默认 {}（与 app/config.py 的 SUPPORTED_BOARD 一致）'.format(DEFAULT_BOARD))
    parser.add_argument('--device', default=None,
                        help='只看这台设备的命令目标；不给就看所有设备')
    parser.add_argument('--json', action='store_true', help='输出机器可读的 JSON（字段与文本版一致）')
    args = parser.parse_args(argv)

    try:
        conn = open_readonly(args.db)
    except UsageError as error:
        print('错误：{}'.format(error), file=sys.stderr)
        return EXIT_USAGE
    try:
        report, findings = evaluate(conn, args.board, args.device)
    except UsageError as error:
        print('错误：{}'.format(error), file=sys.stderr)
        return EXIT_USAGE
    finally:
        conn.close()

    if args.json:
        report['db'] = str(Path(args.db).expanduser())
        print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(render_text(report, Path(args.db).expanduser()))
    return EXIT_VIOLATION if findings else EXIT_OK


if __name__ == '__main__':
    raise SystemExit(main())
