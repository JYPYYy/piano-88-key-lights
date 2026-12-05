"""Real ASGI requests, isolated SQLite, deterministic worker/cancellation probes."""
import asyncio
import hashlib
import json
import sys
import threading
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config, db, security, routes_music as music
from app.main import app

RAW = bytes.fromhex('4d546864000000060000000101e04d54726b0000000d'
                    '00903c5a8360803c0000ff2f00')
ORIGIN = 'https://piano.test'


@pytest.fixture
def identity(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'test.sqlite3')
    monkeypatch.setattr(config, 'ALLOWED_ORIGINS', (ORIGIN,))
    monkeypatch.setattr(config, 'ADMIN_PASS_HASH', security.admin_password_hash('synthetic-password'))
    monkeypatch.setattr(db, '_local', threading.local())
    monkeypatch.setattr(music, '_slot', threading.Lock())
    db.init()
    sid, csrf = security.create_admin_session()
    return [('origin', ORIGIN), ('cookie', 'piano_admin=' + sid), ('x-csrf-token', csrf),
            ('content-type', 'application/octet-stream')]


async def request(headers=(), chunks=(RAW,), *, path=music.UPLOAD_PATH, method='POST', reads=None):
    sent = []
    iterator = iter(chunks)
    async def receive():
        if reads is not None:
            reads.append(True)
        try:
            chunk = next(iterator)
        except StopIteration:
            # Do not inject a premature disconnect while middleware sends response.
            await asyncio.Event().wait()
        if isinstance(chunk, dict):
            return chunk
        return {'type': 'http.request', 'body': chunk, 'more_body': True} if chunk is not None else {
            'type': 'http.request', 'body': b'', 'more_body': False}
    async def send(message):
        sent.append(message)
    scope = {'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.4'},
             'http_version': '1.1', 'method': method, 'scheme': 'https', 'path': path,
             'raw_path': path.encode(), 'query_string': b'', 'root_path': '',
             'headers': [(k.encode(), v.encode()) for k, v in headers],
             'client': ('127.0.0.1', 1234), 'server': ('piano.test', 443)}
    await app(scope, receive, send)
    start = next(m for m in sent if m['type'] == 'http.response.start')
    body = b''.join(m.get('body', b'') for m in sent if m['type'] == 'http.response.body')
    return start['status'], dict(start['headers']), json.loads(body)


def call(headers, chunks=(RAW, None), **kwargs):
    return asyncio.run(request(headers, chunks, **kwargs))


def assert_error(result, status, code):
    actual, headers, body = result
    assert actual == status
    assert headers[b'cache-control'] == b'no-store'
    assert headers[b'x-content-type-options'] == b'nosniff'
    if status == 503:
        assert headers[b'retry-after'] == b'1'
    assert body == {'code': code, 'track': None, 'event': None}


@pytest.mark.parametrize('change,status,code', [
    ('anonymous', 401, 'admin_auth_required'), ('device', 401, 'admin_auth_required'),
    ('csrf', 401, 'admin_auth_required'), ('origin', 403, 'origin_forbidden'),
    ('missing_origin', 403, 'origin_forbidden'), ('expired', 401, 'admin_auth_required'),
])
def test_auth_before_actual_receive(identity, change, status, code):
    h = dict(identity)
    if change in ('anonymous', 'device'):
        h.pop('cookie')
        h['authorization'] = 'Bearer synthetic-device-token'
    elif change == 'csrf':
        h['x-csrf-token'] = 'wrong'
    elif change == 'origin':
        h['origin'] = 'https://attacker.invalid'
    elif change == 'missing_origin':
        h.pop('origin')
    elif change == 'expired':
        db.execute('UPDATE admin_sessions SET expires_at = 0')
    # Even oversized content length cannot move body consumption before auth.
    h['content-length'] = '99999999'
    reads = []
    assert_error(call(list(h.items()), reads=reads), status, code)
    assert reads == []


def test_success_independent_hash_and_no_music_store(identity):
    before = {r['name'] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    db.execute('UPDATE admin_sessions SET last_seen = ?', (db.now() - 10,))
    status, headers, p = call(identity + [('content-length', str(len(RAW)))])
    assert status == 200 and headers[b'cache-control'] == b'no-store'
    assert p['original_asset_hash'] == hashlib.sha256(RAW).hexdigest()
    payload = {k: v for k, v in p.items() if k not in ('original_asset_hash', 'canonical_hash')}
    assert payload['timeline'].pop('duration_us') == 500000
    assert p['canonical_hash'] == hashlib.sha256(json.dumps(payload, sort_keys=True,
                                                           separators=(',', ':')).encode()).hexdigest()
    assert p['schema_version'] == 'midi-preview-v1' and p['status'] == 'review_required'
    assert p['notes'][0]['hand'] == 'unknown' and p['notes'][0]['duration_tick'] == 480
    assert before == {r['name'] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in ('devices', 'releases', 'commands', 'logs', 'idempotency'):
        assert db.query_one('SELECT count(*) AS n FROM ' + table)['n'] == 0
    assert db.query_one('SELECT last_seen FROM admin_sessions')['last_seen'] >= db.now() - 2


@pytest.mark.parametrize('extra,status,code', [
    ([('content-type', 'multipart/form-data; boundary=x')], 415, 'unsupported_media_type'),
    ([('content-type', 'application/json')], 415, 'unsupported_media_type'),
    ([('content-type', '')], 415, 'unsupported_media_type'),
    ([('content-encoding', 'gzip')], 415, 'content_encoding_not_supported'),
    ([('content-encoding', 'identity')], 415, 'content_encoding_not_supported'),
    ([('content-length', '-1')], 422, 'invalid_content_length'),
    ([('content-length', '1,1')], 422, 'invalid_content_length'),
    ([('content-length', '9' * 5000)], 422, 'invalid_content_length'),
    ([('content-length', ' 1')], 422, 'invalid_content_length'),
    ([('content-length', '1'), ('content-length', '1')], 422, 'invalid_content_length'),
    ([('content-length', str(2*1024*1024+1))], 413, 'input_too_large'),
    ([('transfer-encoding', 'gzip')], 422, 'invalid_framing'),
    ([('transfer-encoding', 'chunked'), ('content-length', '1')], 422, 'invalid_framing'),
])
def test_header_rejection_before_body(identity, extra, status, code):
    base = [(k, v) for k, v in identity if k not in {k for k, v in extra}]
    reads = []
    assert_error(call(base + extra, reads=reads), status, code)
    assert not reads


def test_stream_limit_chunked_and_lying_length(identity, monkeypatch):
    monkeypatch.setattr(music, 'LIMITS', replace(music.LIMITS, max_bytes=len(RAW)))
    for extra in ([], [('transfer-encoding', 'chunked')], [('content-length', '1')]):
        reads = []
        assert_error(call(identity + extra, (RAW, b'x', b'not-read', None), reads=reads), 413, 'input_too_large')
        assert len(reads) == 2
    assert call(identity, (RAW[:12], RAW[12:], None))[0] == 200
    assert_error(call(identity + [('content-length', '1')]), 422, 'content_length_mismatch')


def test_empty_bad_and_import_diagnostics(identity, monkeypatch):
    assert_error(call(identity, (None,)), 422, 'invalid_smf_header')
    assert_error(call(identity, (b'secret-user-file', None)), 422, 'invalid_smf_header')
    malformed = RAW[:-1] + b'x'
    status, headers, body = call(identity, (malformed, None))
    assert status == 422 and body == {'code': 'invalid_meta_length', 'track': 0, 'event': 2}
    monkeypatch.setattr(music, 'LIMITS', replace(music.LIMITS, max_notes=1, max_events=1))
    assert call(identity)[0] == 413


def test_unexpected_exceptions_redacted(identity, monkeypatch):
    def explode(*args):
        raise RuntimeError('SECRET file contents and traceback')
    monkeypatch.setattr(music, 'import_midi', explode)
    assert_error(call(identity), 500, 'preview_failed')
    assert not music._slot.locked()


def test_existing_login_logout_origin_csrf_and_device_separation(identity):
    status, headers, data = call([('content-type', 'application/json')],
        (json.dumps({'username': config.ADMIN_USER, 'password': 'synthetic-password'}).encode(), None),
        path='/admin/login')
    assert status == 200
    cookie = headers[b'set-cookie'].decode()
    assert 'HttpOnly' in cookie and 'Secure' in cookie and 'Path=/admin' in cookie
    auth = [('cookie', cookie.split(';')[0]), ('x-csrf-token', data['csrf_token']),
            ('origin', ORIGIN), ('content-type', 'application/octet-stream')]
    assert call(auth)[0] == 200
    assert call(auth, (None,), path='/admin/overview', method='GET')[0] == 200
    assert call([p for p in auth if p[0] != 'x-csrf-token'], (None,), path='/admin/logout')[0] == 401
    assert call(auth, (None,), path='/admin/logout')[0] == 200
    assert_error(call(auth), 401, 'admin_auth_required')
    # General middleware's original device/admin body policy remains 64 KiB.
    assert call([('content-length', '65537')], (None,), path='/admin/login')[0] == 413


def test_referer_fallback_and_idle_expiry(identity):
    h = [(k, v) for k, v in identity if k != 'origin'] + [('referer', ORIGIN + '/admin/ui')]
    assert call(h)[0] == 200
    db.execute('UPDATE admin_sessions SET last_seen = ?', (db.now() - config.ADMIN_SESSION_IDLE_S - 1,))
    assert_error(call(h), 401, 'admin_auth_required')


def test_full_midi_budget_not_old_64k_limit(identity):
    # Legal large opaque text event, then the independently authored short note.
    payload = bytes.fromhex('00 ff 01 84 80 00') + b'x' * 65536 + RAW[22:]
    raw = RAW[:18] + len(payload).to_bytes(4, 'big') + payload
    assert call(identity + [('content-length', str(len(raw)))], (raw, None))[0] == 200


def test_worker_concurrency_cancellation_and_event_loop(identity, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    original = music.import_midi
    def blocked(*args):
        entered.set()
        assert release.wait(5), 'test failed to release worker'
        return original(*args)
    monkeypatch.setattr(music, 'import_midi', blocked)
    async def probe():
        first = asyncio.create_task(request(identity, (RAW, None)))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            # Event loop remains usable; overloaded request never reads body.
            reads = []
            assert_error(await request(identity, (RAW, None), reads=reads), 503, 'preview_busy')
            assert not reads
            first.cancel()
            try:
                await first
            except asyncio.CancelledError:
                pass
            assert music._slot.locked()
            assert_error(await request(identity, (RAW, None)), 503, 'preview_busy')
        finally:
            release.set()
        for _ in range(200):
            if not music._slot.locked():
                break
            await asyncio.sleep(.005)
        assert not music._slot.locked()
        assert (await request(identity, (RAW, None)))[0] == 200
    asyncio.run(probe())


@pytest.mark.parametrize('changes', [
    {'origin': None, 'referer': 'https://['}, {'x-csrf-token': '\u00e9'},
])
def test_malformed_auth_headers_before_receive(identity, changes):
    h = dict(identity)
    for key, value in changes.items():
        if value is None:
            h.pop(key, None)
        else:
            h[key] = value
    reads = []
    assert_error(call(list(h.items()), reads=reads), 403, 'invalid_auth_headers')
    assert not reads


def test_upload_timeout_disconnect_and_recovery(identity, monkeypatch):
    monkeypatch.setattr(music, 'UPLOAD_TIMEOUT_S', .02)
    assert_error(call(identity, (b'x',)), 408, 'upload_timeout')
    assert not music._slot.locked()
    assert_error(call(identity, ({'type': 'http.disconnect'},)), 422, 'upload_disconnected')
    assert not music._slot.locked()
    assert call(identity)[0] == 200


@pytest.mark.parametrize('code,track,event,status,expected', [
    ('SECRET', 0, 0, 500, 'preview_failed'),
    ('invalid_event', True, -1, 422, 'invalid_event'),
    ('invalid_event', 'SECRET', 100001, 422, 'invalid_event'),
])
def test_diagnostics_allowlist(identity, monkeypatch, code, track, event, status, expected):
    def fail(*args):
        raise music.MidiImportError(code, track=track, event=event)
    monkeypatch.setattr(music, 'import_midi', fail)
    assert_error(call(identity), status, expected)


@pytest.mark.parametrize('types', [[], ['application/octet-stream', 'application/octet-stream'],
                                   ['application/octet-stream; charset=utf-8']])
def test_content_type_cardinality(identity, types):
    headers = [(k, v) for k, v in identity if k != 'content-type']
    reads = []
    assert_error(call(headers + [('content-type', t) for t in types], reads=reads), 415, 'unsupported_media_type')
    assert not reads


@pytest.mark.parametrize('stage', ['queued', 'serialization'])
def test_cancel_queued_or_serializing_worker(identity, monkeypatch, stage):
    from concurrent.futures import ThreadPoolExecutor
    entered, release = threading.Event(), threading.Event()
    def block():
        entered.set()
        assert release.wait(5)
    if stage == 'serialization':
        original = music.import_midi
        class DelayedPreview:
            def __init__(self, preview):
                self.preview = preview
            def model_dump_json(self):
                block()
                return self.preview.model_dump_json()
        monkeypatch.setattr(music, 'import_midi', lambda *args: DelayedPreview(original(*args)))
    async def probe():
        loop = asyncio.get_running_loop()
        blocker = None
        if stage == 'queued':
            loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
            blocker = loop.run_in_executor(None, block)
        submitted = asyncio.Event()
        original_submit = loop.run_in_executor
        def observed_submit(executor, fn, *args):
            future = original_submit(executor, fn, *args)
            if fn is music._preview_response:
                submitted.set()
            return future
        monkeypatch.setattr(loop, 'run_in_executor', observed_submit)
        first = asyncio.create_task(request(identity, (RAW, None)))
        try:
            for _ in range(500):
                if submitted.is_set() and entered.is_set():
                    break
                await asyncio.sleep(.002)
            assert music._slot.locked() and entered.is_set()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            assert music._slot.locked()
            assert_error(await request(identity, (RAW, None)), 503, 'preview_busy')
        finally:
            release.set()
            if not first.done():
                first.cancel()
        if blocker is not None:
            await blocker
        for _ in range(500):
            if not music._slot.locked():
                break
            await asyncio.sleep(.002)
        assert not music._slot.locked()
    asyncio.run(probe())


def test_cancel_during_upload_releases_admission(identity):
    async def probe():
        # First chunk consumed, but body never terminates: cancellation must free
        # pre-worker ownership rather than permanently wedging admission.
        reads = []
        task = asyncio.create_task(request(identity, (b'x',), reads=reads))
        try:
            for _ in range(200):
                if len(reads) >= 2:
                    break
                await asyncio.sleep(.005)
            assert music._slot.locked()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert not music._slot.locked()
        finally:
            if not task.done():
                task.cancel()
    asyncio.run(probe())
