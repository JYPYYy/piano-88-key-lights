#!/usr/bin/env python3
"""Bounded real HTTP validation in the approved ARM handoff directory only.

No production provisioning, systemd changes, real devices, keys or OTA. Synthetic
credentials stay in process memory/child environment; response bodies are never
printed. Same-UID processes are NOT a production credential isolation boundary.
"""
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path('/home/opc/piano-build/HERMES_DIAG_HANDOFF_20260909')
BOARD = 'esp32s3-zero-4mb'
DEVICE = 'isolated-arm-fixture'


def main():
    if platform.machine() != 'aarch64' or Path.cwd().resolve() != ROOT:
        raise RuntimeError('ISOLATION_ROOT_REQUIRED')
    os.umask(0o077)
    for port in (9310, 9311):
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', port))
    sys.path.insert(0, str(ROOT / 'server'))
    from app.security import admin_password_hash
    password = secrets.token_urlsafe(32)
    readonly_token = secrets.token_urlsafe(32)
    base_env = {k: v for k, v in os.environ.items()
                if not k.startswith(('PIANO_', 'PYTHON'))}
    base_env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1')
    processes = []
    checks = []
    evidence = {'scope': 'ARM_SYNTHETIC_REAL_LOOPBACK_HTTP_NOT_PRODUCTION',
                'architecture': platform.machine(), 'python': platform.python_version(),
                'checks': checks}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def check(name, ok):
        checks.append({'name': name, 'pass': bool(ok)})
        if not ok:
            raise RuntimeError('CHECK_FAILED_' + name)

    def call(port, method, path, body=None, headers=None):
        hdr = dict(headers or {})
        data = None if body is None else json.dumps(body).encode()
        if data is not None:
            hdr['Content-Type'] = 'application/json'
        request = urllib.request.Request('http://127.0.0.1:%d%s' % (port, path),
                                         data=data, headers=hdr, method=method)
        try:
            response = opener.open(request, timeout=3)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            raw = response.read(65537)
            return response.status, json.loads(raw), response.headers

    def start(module, port, env):
        child = subprocess.Popen([sys.executable, '-B', '-s', '-m', 'uvicorn', module,
                                  '--host', '127.0.0.1', '--port', str(port), '--workers', '1',
                                  '--no-proxy-headers', '--no-access-log', '--log-level', 'error'],
                                 cwd=ROOT / 'server', env=env,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        processes.append(child)
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if child.poll() is not None:
                raise RuntimeError('CHILD_START_FAILED')
            try:
                with socket.create_connection(('127.0.0.1', port), timeout=0.2):
                    return child
            except OSError:
                time.sleep(0.1)
        raise RuntimeError('CHILD_START_TIMEOUT')

    def stop(child):
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)

    try:
        with tempfile.TemporaryDirectory(prefix='runtime-http-', dir=ROOT) as work:
            work = Path(work)
            env = dict(base_env, PIANO_BASE_DIR=str(work),
                       PIANO_DB_PATH=str(work / 'data/piano.sqlite3'),
                       PIANO_ARTIFACT_DIR=str(work / 'artifacts'),
                       PIANO_ADMIN_USER='isolated-admin',
                       PIANO_ADMIN_PASS_HASH=admin_password_hash(password),
                       PIANO_BIND_HOST='127.0.0.1', PIANO_BIND_PORT='9310',
                       PIANO_ALLOWED_ORIGINS='http://127.0.0.1:9310,http://localhost:9310')
            backend = start('app.main:app', 9310, env)
            check('backend_health_http_200', call(9310, 'GET', '/healthz')[0] == 200)
            check('admin_unauthenticated_401', call(9310, 'GET', '/admin/overview')[0] == 401)
            code, login, headers = call(9310, 'POST', '/admin/login',
                                       {'username': 'isolated-admin', 'password': password})
            check('synthetic_admin_login_200_secure_cookie', code == 200 and 'Secure' in headers['Set-Cookie'])
            # Explicit API fixture cookie transport; not browser Secure-cookie validation.
            auth = {'Cookie': headers['Set-Cookie'].split(';')[0],
                    'X-CSRF-Token': login['csrf_token'], 'Origin': 'http://127.0.0.1:9310'}
            code, device, _ = call(9310, 'POST', '/admin/devices',
                                    {'device_id': DEVICE, 'board': BOARD}, auth)
            check('synthetic_device_created_http_200', code == 200)
            token_body = {'device_id': DEVICE, 'board': BOARD,
                          'secret': device['secret'], 'app_version': 'fixture-only'}
            code, token, _ = call(9310, 'POST', '/api/v1/device/token', token_body)
            check('device_token_http_200_ttl_900', code == 200 and token['expires_in'] == 900)
            bearer = {'Authorization': 'Bearer ' + token['access_token']}
            code, heartbeat, _ = call(9310, 'POST', '/api/v1/device/heartbeat',
                                      {'device_id': DEVICE, 'uptime_s': 42, 'wifi_rssi': -51,
                                       'log_pending': 2, 'log_dropped': 0}, bearer)
            check('heartbeat_http_200_no_commands', code == 200 and heartbeat['commands'] == [])
            check('cross_device_heartbeat_403', call(9310, 'POST', '/api/v1/device/heartbeat',
                                                     {'device_id': 'other-fixture'}, bearer)[0] == 403)
            code, logs, _ = call(9310, 'POST', '/api/v1/device/logs',
                                 {'device_id': DEVICE, 'lines': [
                                     'I (42) cloud: [state] \u5fc3\u8df3HTTP\u6210\u529f\uff0c\u7d2f\u8ba1\u6210\u529f 1',
                                     'unknown synthetic text must be filtered']}, bearer)
            check('logs_http_200_accepted_2', code == 200 and logs['accepted'] == 2)
            check('ota_without_release_404', call(9310, 'GET', '/api/v1/device/update/manifest', headers=bearer)[0] == 404)
            ro_env = dict(base_env, PIANO_READONLY_ENABLED='1', PIANO_READONLY_DEVICE_ID=DEVICE,
                          PIANO_READONLY_DB_PATH=env['PIANO_DB_PATH'],
                          PIANO_READONLY_TOKEN_SHA256=hashlib.sha256(readonly_token.encode()).hexdigest())
            start('app.readonly_api:app', 9311, ro_env)
            check('readonly_unauthenticated_401', call(9311, 'GET', '/readonly/v1/overview')[0] == 401)
            ro_auth = {'Authorization': 'Bearer ' + readonly_token}
            code, overview, _ = call(9311, 'GET', '/readonly/v1/overview', headers=ro_auth)
            check('readonly_live_db_heartbeat_visible', code == 200 and overview['status']['uptime_s'] == 42)
            tool_env = dict(base_env, PIANO_READONLY_TOOL_TOKEN=readonly_token)
            for operation in ('overview', 'logs'):
                result = subprocess.run([sys.executable, '-B', str(ROOT / 'tools/hermes_readonly.py'), operation],
                                        env=tool_env, capture_output=True, timeout=10)
                value = json.loads(result.stdout)
                check('wrapper_' + operation + '_real_http', result.returncode == 0 and value['device_id'] == DEVICE)
                if operation == 'logs':
                    lines = [row['line'] for row in value['logs']]
                    check('wrapper_logs_safe_projection', '[filtered]' in lines and 'heartbeat_http_success count=1' in lines)
            stop(backend)
            backend = start('app.main:app', 9310, env)
            code, overview, _ = call(9310, 'GET', '/admin/overview', headers=auth)
            check('restart_persists_device_status_logs_session', code == 200 and len(overview['devices']) == 1
                  and overview['devices'][0]['uptime_s'] == 42)
            with sqlite3.connect('file:' + env['PIANO_DB_PATH'] + '?mode=ro', uri=True) as database:
                check('sqlite_wal_and_persisted_two_logs', database.execute('PRAGMA journal_mode').fetchone()[0] == 'wal'
                      and database.execute('SELECT count(*) FROM logs').fetchone()[0] == 2)
            check('disable_device_http_200', call(9310, 'POST', '/admin/devices/' + DEVICE + '/disable', {}, auth)[0] == 200)
            check('old_token_immediately_401', call(9310, 'POST', '/api/v1/device/heartbeat', {'device_id': DEVICE}, bearer)[0] == 401)
            check('disabled_bootstrap_401', call(9310, 'POST', '/api/v1/device/token', token_body)[0] == 401)
            for child in processes:
                stop(child)
    except Exception as error:
        # Never emit request bodies, credentials, child stderr or a traceback.
        evidence['error'] = str(error) if isinstance(error, RuntimeError) else type(error).__name__
    finally:
        for child in processes:
            stop(child)
        released = True
        for port in (9310, 9311):
            with socket.socket() as probe:
                probe.settimeout(0.5)
                released = released and probe.connect_ex(('127.0.0.1', port)) != 0
        evidence['children_stopped'] = all(child.poll() is not None for child in processes)
        evidence['ports_released'] = released
        evidence['passed'] = ('error' not in evidence and released and evidence['children_stopped'])
        evidence['limitations'] = ['synthetic devices only', 'no TLS or public route',
                                  'no production systemd or separate UID validation',
                                  'no Hermes model or browser cookie flow', 'no real serial or OTA']
        destination = ROOT / ('runtime-http-evidence-' + time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()) + '.json')
        with destination.open('x') as output:
            json.dump(evidence, output, indent=2)
        print(json.dumps(evidence))
        print('evidence_file=' + destination.name)
    return 0 if evidence['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
