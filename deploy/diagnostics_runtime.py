"""Trusted Linux toolhost and bounded sampler; never connected to root Hermes.

Root is outside this isolation claim. Only a dedicated non-root sampler UID may
call the socket. No shell, URL, SQL, device selector or credential input exists.
"""
import argparse
import json
import os
from pathlib import Path
import pwd
import signal
import socket
import struct
import sys
import time

SOCKET = '/run/piano-toolhost/diagnostics.sock'
DEVICE = 'pf0f5bd7685dc'
MAX_REQUEST = 256
MAX_RESPONSE = 32768


def receive(conn, maximum):
    data = bytearray()
    while len(data) <= maximum:
        chunk = conn.recv(min(4096, maximum + 1 - len(data)))
        if not chunk:
            raise ValueError('FRAME')
        data.extend(chunk)
        if b'\n' in data:
            if not data.endswith(b'\n') or data.count(b'\n') != 1 or len(data) > maximum:
                raise ValueError('FRAME')
            return bytes(data[:-1])
    raise ValueError('FRAME')


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('DUPLICATE')
        result[key] = value
    return result


def parse_request(raw):
    obj = json.loads(raw, object_pairs_hook=unique)
    if type(obj) is not dict or obj not in ({'operation': 'overview'}, {'operation': 'logs'}):
        raise ValueError('INPUT')
    return obj['operation']


def alarm(signum, frame):
    raise TimeoutError('DEADLINE')


def audit_failure(operation, stage, exc):
    """Fixed metadata to trusted service journal, never socket/model output."""
    import hermes_readonly
    category = 'INTERNAL'
    if stage == 'peer':
        category = 'PEER_DENIED'
    elif stage == 'request':
        category = 'REQUEST_INVALID'
    elif stage == 'scope':
        category = 'SCOPE_MISMATCH'
    elif isinstance(exc, TimeoutError):
        category = 'TIMEOUT'
    elif isinstance(exc, hermes_readonly.Failure):
        allowed = {'HTTP_AUTH', 'HTTP_UNAVAILABLE', 'HTTP_OTHER', 'HTTP_REDIRECT', 'TIMEOUT', 'CONNECT_FAILED'}
        if exc.audit_category in allowed:
            category = exc.audit_category
        elif exc.args and type(exc.args[0]) is str:
            category = {'READONLY_TOOL_SCHEMA': 'RESPONSE_SCHEMA', 'READONLY_TOOL_JSON': 'RESPONSE_JSON',
                        'READONLY_TOOL_SIZE': 'RESPONSE_SIZE', 'READONLY_TOOL_CONTENT_TYPE': 'RESPONSE_FORMAT',
                        'READONLY_TOOL_REDIRECT': 'HTTP_REDIRECT', 'READONLY_TOOL_CREDENTIAL': 'CREDENTIAL_INVALID'}.get(exc.args[0], 'INTERNAL')
    record = {'event': 'diagnostics_failure', 'operation': operation if operation in ('overview', 'logs') else 'unknown',
              'stage': stage if stage in ('peer', 'request', 'fetch', 'scope', 'output') else 'unknown', 'category': category}
    try:
        print(json.dumps(record), file=sys.stderr, flush=True)
    except Exception:
        pass


def serve():
    import hermes_readonly
    uid = pwd.getpwnam('piano-sampler').pw_uid
    # Fixed file, never env or argv. Containing directory belongs only to toolhost.
    token_path = Path('/etc/piano-toolhost/token')
    s = token_path.lstat()
    if s.st_uid != os.getuid() or s.st_mode & 0o777 != 0o600 or not token_path.is_file() or token_path.is_symlink():
        raise ValueError('CREDENTIAL_MODE')
    token = token_path.read_text(encoding='ascii').strip()
    if hermes_readonly.re.fullmatch(r'[A-Za-z0-9_-]{43,128}', token) is None:
        raise ValueError('CREDENTIAL_SHAPE')
    signal.signal(signal.SIGALRM, alarm)
    # RuntimeDirectory is fresh and owned by this dedicated service.
    path = Path(SOCKET)
    if path.exists():
        path.unlink()
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(SOCKET)
        os.chmod(SOCKET, 0o660)
        listener.listen(4)
        while True:
            conn, _ = listener.accept()
            with conn:
                conn.settimeout(2)
                signal.setitimer(signal.ITIMER_REAL, 6)
                operation, stage = None, 'peer'
                try:
                    _, peer_uid, _ = struct.unpack('3i', conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    if peer_uid != uid:
                        raise ValueError('PEER')
                    stage = 'request'
                    operation = parse_request(receive(conn, MAX_REQUEST))
                    stage = 'fetch'
                    result = hermes_readonly.fetch(operation, environ={hermes_readonly.TOKEN_ENV: token})
                    stage = 'scope'
                    if result['device_id'] != DEVICE:
                        raise ValueError('SCOPE')
                    stage = 'output'
                    if operation == 'logs':
                        # Never release even filtered log text: counters only.
                        result = {'device_id': DEVICE, 'max_log_id': result['logs'][0]['id'] if result['logs'] else 0,
                                  'page_count': len(result['logs']), 'filtered_count': result['filtered_count']}
                    payload = json.dumps(result, ensure_ascii=True).encode() + b'\n'
                    if len(payload) > MAX_RESPONSE:
                        raise ValueError('SIZE')
                    conn.sendall(payload)
                except Exception as exc:
                    audit_failure(operation, stage, exc)
                    try:
                        conn.sendall(b'{"error":"DIAGNOSTICS_UNAVAILABLE"}\n')
                    except Exception:
                        pass
                finally:
                    signal.setitimer(signal.ITIMER_REAL, 0)


def call(operation):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(7)
        conn.connect(SOCKET)
        conn.sendall(json.dumps({'operation': operation}).encode() + b'\n')
        value = json.loads(receive(conn, MAX_RESPONSE), object_pairs_hook=unique)
        if type(value) is not dict or value.get('device_id') != DEVICE or 'error' in value:
            raise ValueError('RESPONSE')
        return value


def sample():
    # 12 samples x 60 seconds; bounded total storage, no unattended infinite loop.
    output = Path('/var/lib/piano-sampler/samples.jsonl')
    # Refuse accidental reruns rather than erase prior samples or grow storage.
    with output.open('x', encoding='ascii') as stream:
        for index in range(12):
            record = {'sample': index, 'observed_at': int(time.time()), 'device_id': DEVICE}
            try:
                overview, logs = call('overview'), call('logs')
                record.update(last_seen=overview['last_seen'], max_log_id=logs['max_log_id'],
                              page_count=logs['page_count'], success=True)
            except Exception:
                record['success'] = False
            stream.write(json.dumps(record, ensure_ascii=True) + '\n')
            stream.flush()
            if index != 11:
                time.sleep(60)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['serve']:
            serve()
        elif sys.argv[1:] == ['sample']:
            sample()
        else:
            raise ValueError('MODE')
    except Exception:
        print('DIAGNOSTICS_FAILED', flush=True)
        sys.exit(1)
