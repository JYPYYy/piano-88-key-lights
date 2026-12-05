"""Practice score delivery, end to end over a real loopback socket.

The owner assigns a song on the music service. The device asks its own backend,
which is the only party holding the bridge key and the only one that decides
which device id the request is filed under, exactly as the quality bridge does.
"""
import hashlib
import socket
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config, practice_api, practice_targets, routes_device
from app.music_authenticated import create_authenticated_app

ORIGIN = 'http://localhost'
PASSWORD = 'synthetic-password-only'
BRIDGE = 'bridge-key-for-tests-only'
DEVICE = 'pf0f5bd7685dc'
OTHER = 'pa1b2c3d4e5f6'
RECORD = 25


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


def varlen(value):
    out = bytearray([value & 0x7f])
    value >>= 7
    while value:
        out.insert(0, 0x80 | (value & 0x7f))
        value >>= 7
    return bytes(out)


def midi_with(notes, spacing=240, length=120, ppq=480):
    """One track, `notes` single-note groups, one starting every `spacing` ticks."""
    track = bytearray()
    for index in range(notes):
        pitch = 21 + (index % 88)
        track += varlen(0 if index == 0 else spacing - length) + bytes([0x90, pitch, 0x5a])
        track += varlen(length) + bytes([0x80, pitch, 0x00])
    track += varlen(0) + b'\xff\x2f\x00'
    head = (b'MThd' + (6).to_bytes(4, 'big') + (0).to_bytes(2, 'big') +
            (1).to_bytes(2, 'big') + ppq.to_bytes(2, 'big'))
    return head + b'MTrk' + len(track).to_bytes(4, 'big') + bytes(track)


def approved(app, subject, raw, request_id='confirm-1'):
    draft = app.state.library.import_draft(subject, raw, 'song.mid')
    return app.state.library.confirm(subject, draft['draft_id'], draft['draft_hash'], request_id)


def unpack_page(blob):
    header = practice_api.PAGE_HEADER
    magic, offset, count, total, page_count, score_id, digest = header.unpack_from(blob)
    records = blob[header.size:]
    assert magic == practice_api.PAGE_MAGIC, 'page did not start with the agreed magic'
    assert len(records) == count * RECORD, 'body must be exactly count fixed-width records'
    assert hashlib.sha256(records).digest() == digest, 'digest does not cover its own records'
    groups = []
    for index in range(count):
        start, size, pitches = struct.unpack_from('<QB16s', records, index * RECORD)
        groups.append((start, list(pitches[:size])))
    return SimpleNamespace(offset=offset, count=count, total=total, page_count=page_count,
                           score_id=score_id.hex(), groups=groups)


@pytest.fixture
def music(tmp_path):
    app = create_authenticated_app(tmp_path / 'library.db', tmp_path / 'accounts.db',
                                   origin=ORIGIN, quality_bridge_key=BRIDGE)
    app.state.accounts.add_user('alice', PASSWORD)
    app.state.accounts.add_user('bob', PASSWORD)
    app.state.quality.bind('alice', DEVICE)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, 'music service did not start'
    yield SimpleNamespace(app=app, url='http://127.0.0.1:{}'.format(port))
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def bridged(music, monkeypatch):
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_URL', music.url)
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_KEY', BRIDGE)
    return music


def assign(app, device, revision, a_us=0, b_us=None, subject='alice'):
    duration = revision['preview']['timeline']['duration_us']
    record = practice_api.build(revision, a_us, duration if b_us is None else b_us)
    record['revision_id'] = revision['revision_id']
    record['title'] = revision.get('title', '')
    return practice_api.summary(app.state.practice.put(device, record, subject=subject))


# ---- the bytes the device actually receives -------------------------------

def test_pages_reach_the_device_backend_intact(bridged):
    revision = approved(bridged.app, 'alice', midi_with(300))
    posted = assign(bridged.app, DEVICE, revision)
    assert posted['group_count'] == 300 and posted['page_count'] == 2

    expected = practice_targets.target_pages(revision, posted['a_us'], posted['b_us'])
    seen = []
    for index in range(posted['page_count']):
        status, media, body = routes_device._forward_practice(DEVICE, index)
        assert status == 200 and media == 'application/octet-stream'
        page = unpack_page(body)
        assert page.total == 300 and page.page_count == 2
        assert page.score_id == posted['score_id']
        assert page.offset == expected['pages'][index]['offset']
        assert page.count == len(expected['pages'][index]['groups'])
        assert page.groups == [(start, pitches)
                               for start, pitches in expected['pages'][index]['groups']]
        seen.extend(page.groups)
    assert len(seen) == 300
    assert [start for start, _ in seen] == sorted(start for start, _ in seen)
    # 250 ms apart at 120 bpm: the device gets real times, not tick numbers.
    assert seen[1][0] - seen[0][0] == 250000


def test_one_page_holds_at_most_the_agreed_group_count(bridged):
    revision = approved(bridged.app, 'alice', midi_with(300))
    assign(bridged.app, DEVICE, revision)
    first = unpack_page(routes_device._forward_practice(DEVICE, 0)[2])
    last = unpack_page(routes_device._forward_practice(DEVICE, 1)[2])
    assert first.count == practice_targets.PAGE_GROUPS
    assert last.count == 300 - practice_targets.PAGE_GROUPS
    assert first.offset == 0 and last.offset == practice_targets.PAGE_GROUPS
    # Bounded on the device side: header plus a whole number of records.
    body = routes_device._forward_practice(DEVICE, 0)[2]
    assert len(body) == practice_api.PAGE_HEADER.size + practice_targets.PAGE_GROUPS * RECORD
    assert len(body) < routes_device.PRACTICE_PAGE_MAX_BYTES


def test_the_header_fields_cannot_overflow_at_the_allowed_size():
    # offset, count, total and page_count are u16 in the page header.
    assert practice_api.DEVICE_MAX_GROUPS <= 0xFFFF
    assert practice_api.DEVICE_MAX_GROUPS // practice_targets.PAGE_GROUPS + 1 <= 0xFFFF
    assert practice_api.PAGE_HEADER.size == 76


# ---- who may read what ----------------------------------------------------

def test_a_piano_only_ever_gets_its_own_assignment(bridged):
    revision = approved(bridged.app, 'alice', midi_with(4))
    assign(bridged.app, DEVICE, revision)
    status, media, body = routes_device._forward_practice(OTHER, 0)
    assert status == 404 and media == 'application/json'
    assert b'practice_assignment_not_found' in body
    assert routes_device._forward_practice(DEVICE, 0)[0] == 200


def test_the_internal_route_refuses_without_the_shared_key(bridged):
    revision = approved(bridged.app, 'alice', midi_with(4))
    assign(bridged.app, DEVICE, revision)
    url = '{}/internal/practice/{}/targets?page=0'.format(bridged.url, DEVICE)
    for headers in ({}, {'X-Quality-Bridge': 'wrong-key'}):
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=5)
        assert caught.value.code == 403
        assert b'bridge_forbidden' in caught.value.read()


def test_out_of_range_and_invalid_page_are_refused(bridged):
    revision = approved(bridged.app, 'alice', midi_with(4))
    assign(bridged.app, DEVICE, revision)
    assert routes_device._forward_practice(DEVICE, 1)[0] == 404
    assert routes_device._forward_practice(DEVICE, 99)[0] == 404
    url = '{}/internal/practice/{}/targets?page=nope'.format(bridged.url, DEVICE)
    with pytest.raises(urllib.error.HTTPError) as caught:
        urllib.request.urlopen(urllib.request.Request(
            url, headers={'X-Quality-Bridge': BRIDGE}), timeout=5)
    assert caught.value.code == 422


def test_an_unreachable_bridge_is_reported_rather_than_swallowed(monkeypatch):
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_URL', 'http://127.0.0.1:{}'.format(free_port()))
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_KEY', BRIDGE)
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_TIMEOUT_S', 1.0)
    status, media, body = routes_device._forward_practice(DEVICE, 0)
    assert status == 503 and media == 'application/json'
    assert b'practice_bridge_unavailable' in body


# ---- the device route on the backend --------------------------------------

def device_backend():
    app = FastAPI()
    app.include_router(routes_device.router)
    app.dependency_overrides[routes_device.bearer_device] = lambda: DEVICE
    return app


def test_device_route_returns_the_page_and_yields_during_an_update(bridged, monkeypatch):
    revision = approved(bridged.app, 'alice', midi_with(4))
    assign(bridged.app, DEVICE, revision)
    monkeypatch.setattr(routes_device, '_updating_now', lambda device_id: False)
    with TestClient(device_backend()) as client:
        page = client.get('/api/v1/device/practice/targets?page=0')
        assert page.status_code == 200
        assert page.headers['content-type'] == 'application/octet-stream'
        assert unpack_page(page.content).total == 4
        assert client.get('/api/v1/device/practice/targets?page=9').status_code == 404
        assert client.get('/api/v1/device/practice/targets?page=-1').status_code == 422
        assert client.get('/api/v1/device/practice/targets?page=99999').status_code == 422
        # Downloading firmware takes the whole link; the score can wait.
        monkeypatch.setattr(routes_device, '_updating_now', lambda device_id: True)
        blocked = client.get('/api/v1/device/practice/targets?page=0')
        assert blocked.status_code == 503 and blocked.json()['code'] == 'device_updating'


def test_device_route_refuses_when_the_bridge_is_not_configured(monkeypatch):
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_URL', '')
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_KEY', '')
    monkeypatch.setattr(routes_device, '_updating_now', lambda device_id: False)
    with TestClient(device_backend()) as client:
        assert client.get('/api/v1/device/practice/targets').status_code == 503


# ---- the owner-facing side ------------------------------------------------

@pytest.fixture
def owner(tmp_path):
    app = create_authenticated_app(tmp_path / 'library.db', tmp_path / 'accounts.db',
                                   origin=ORIGIN, quality_bridge_key=BRIDGE)
    app.state.accounts.add_user('alice', PASSWORD)
    app.state.accounts.add_user('bob', PASSWORD)
    app.state.quality.bind('alice', DEVICE)
    client = TestClient(app, base_url=ORIGIN)
    login = client.post('/music/v1/login', headers={'Origin': ORIGIN},
                        json={'username': 'alice', 'password': PASSWORD})
    assert login.status_code == 200
    client.headers.update({'Origin': ORIGIN, 'X-Music-CSRF': login.json()['csrf_token']})
    return SimpleNamespace(app=app, client=client)


def test_owner_assigns_reads_and_clears(owner):
    revision = approved(owner.app, 'alice', midi_with(300))
    url = '/music/v1/practice/{}/assignment'.format(DEVICE)
    assert owner.client.get(url).status_code == 404
    assert owner.client.delete(url).json() == {'cleared': False}
    posted = owner.client.put(url, json={'revision_id': revision['revision_id'],
                                         'a_us': 0, 'b_us': 5000000})
    assert posted.status_code == 200, posted.text
    body = posted.json()
    assert body['group_count'] == 20 and body['page_count'] == 1
    assert body['max_groups'] == practice_api.DEVICE_MAX_GROUPS
    assert body['canonical_hash'] == revision['canonical_hash']
    assert owner.client.get(url).json() == body
    assert owner.client.delete(url).json() == {'cleared': True}
    assert owner.client.get(url).status_code == 404


def test_the_score_id_covers_the_range_not_only_the_song(owner):
    revision = approved(owner.app, 'alice', midi_with(300))
    url = '/music/v1/practice/{}/assignment'.format(DEVICE)
    first = owner.client.put(url, json={'revision_id': revision['revision_id'],
                                        'a_us': 0, 'b_us': 5000000}).json()
    second = owner.client.put(url, json={'revision_id': revision['revision_id'],
                                         'a_us': 0, 'b_us': 10000000}).json()
    assert first['canonical_hash'] == second['canonical_hash']
    assert first['score_id'] != second['score_id'], 'a different cut is a different score'


def test_assignment_is_refused_for_a_piano_that_is_not_yours(owner):
    revision = approved(owner.app, 'alice', midi_with(4))
    body = {'revision_id': revision['revision_id'], 'a_us': 0, 'b_us': 1000000}
    assert owner.client.put('/music/v1/practice/{}/assignment'.format(OTHER),
                            json=body).status_code == 403
    owner.app.state.quality.bind('bob', OTHER)
    assert owner.client.put('/music/v1/practice/{}/assignment'.format(OTHER),
                            json=body).status_code == 403
    assert owner.client.put('/music/v1/practice/not-a-device!/assignment',
                            json=body).status_code == 422


def test_a_span_the_device_cannot_hold_is_refused_where_it_can_be_shortened(owner, monkeypatch):
    revision = approved(owner.app, 'alice', midi_with(300))
    monkeypatch.setattr(practice_api, 'DEVICE_MAX_GROUPS', 8)
    url = '/music/v1/practice/{}/assignment'.format(DEVICE)
    refused = owner.client.put(url, json={'revision_id': revision['revision_id'],
                                          'a_us': 0, 'b_us': 5000000})
    assert refused.status_code == 422 and refused.json()['code'] == 'practice_span_too_long'
    assert owner.client.get(url).status_code == 404, 'a refused assignment must not be stored'
    fits = owner.client.put(url, json={'revision_id': revision['revision_id'],
                                       'a_us': 0, 'b_us': 2000000})
    assert fits.status_code == 200 and fits.json()['group_count'] == 8


def test_unknown_revision_and_invalid_range_carry_their_own_reason(owner):
    revision = approved(owner.app, 'alice', midi_with(4))
    url = '/music/v1/practice/{}/assignment'.format(DEVICE)
    missing = owner.client.put(url, json={'revision_id': 'no-such-revision',
                                          'a_us': 0, 'b_us': 1000000})
    assert missing.status_code == 404 and missing.json()['code'] == 'revision_not_found'
    duration = revision['preview']['timeline']['duration_us']
    bad = owner.client.put(url, json={'revision_id': revision['revision_id'],
                                      'a_us': 0, 'b_us': duration + 1})
    assert bad.status_code == 422 and bad.json()['code'] == 'invalid_practice_range'


def test_the_owner_routes_still_need_a_session_and_a_csrf_token(owner):
    url = '/music/v1/practice/{}/assignment'.format(DEVICE)
    anonymous = TestClient(owner.app, base_url=ORIGIN)
    assert anonymous.get(url).status_code == 401
    assert anonymous.put(url, json={}).status_code == 403        # origin check runs first
    assert anonymous.put(url, headers={'Origin': ORIGIN}, json={}).status_code == 401
    no_csrf = TestClient(owner.app, base_url=ORIGIN)
    login = no_csrf.post('/music/v1/login', headers={'Origin': ORIGIN},
                         json={'username': 'alice', 'password': PASSWORD})
    assert login.status_code == 200
    assert no_csrf.put(url, headers={'Origin': ORIGIN}, json={}).status_code == 403


# ---- the heartbeat hint ---------------------------------------------------

def test_the_heartbeat_hint_names_the_assigned_score(bridged):
    assert routes_device._practice_hint(DEVICE) is None
    revision = approved(bridged.app, 'alice', midi_with(300))
    posted = assign(bridged.app, DEVICE, revision)
    hint = routes_device._practice_hint(DEVICE)
    assert hint == {'score_id': posted['score_id'], 'group_count': 300, 'page_count': 2}
    # Only what the device needs to decide whether to re-fetch; no title, no range.
    assert set(hint) == {'score_id', 'group_count', 'page_count'}
    assert routes_device._practice_hint(OTHER) is None


def test_the_hint_never_breaks_a_heartbeat(monkeypatch):
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_URL', 'http://127.0.0.1:{}'.format(free_port()))
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_KEY', BRIDGE)
    monkeypatch.setattr(routes_device, 'PRACTICE_HINT_TIMEOUT_S', 0.5)
    assert routes_device._practice_hint(DEVICE) is None
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_URL', '')
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_KEY', '')
    assert routes_device._practice_hint(DEVICE) is None


def test_the_summary_route_refuses_without_the_shared_key(bridged):
    revision = approved(bridged.app, 'alice', midi_with(4))
    assign(bridged.app, DEVICE, revision)
    url = '{}/internal/practice/{}/summary'.format(bridged.url, DEVICE)
    with pytest.raises(urllib.error.HTTPError) as caught:
        urllib.request.urlopen(urllib.request.Request(url), timeout=5)
    assert caught.value.code == 403 and b'bridge_forbidden' in caught.value.read()
    good = urllib.request.urlopen(urllib.request.Request(
        url, headers={'X-Quality-Bridge': BRIDGE}), timeout=5)
    assert good.status == 200


# ---- an assignment outlives a restart -------------------------------------

def restarted(app, tmp_path):
    """A second app on the same files: what a service restart looks like.

    The account and the binding are already on disk, so a restart does not
    re-create them -- only the in-memory caches start empty.
    """
    return create_authenticated_app(tmp_path / 'library.db', tmp_path / 'accounts.db',
                                    origin=ORIGIN, quality_bridge_key=BRIDGE)


def test_an_assignment_survives_a_service_restart(owner, tmp_path):
    revision = approved(owner.app, 'alice', midi_with(300))
    url = '/music/v1/practice/{}/assignment'.format(DEVICE)
    posted = owner.client.put(url, json={'revision_id': revision['revision_id'],
                                         'a_us': 0, 'b_us': 5000000}).json()
    after = restarted(owner.app, tmp_path)
    record = after.state.practice.get(DEVICE)
    assert record is not None, '重启后指派不该消失'
    # Rebuilt from the remembered inputs, byte for byte the same pages.
    assert practice_api.summary(record)['score_id'] == posted['score_id']
    assert record['pages'] == practice_api.build(revision, 0, 5000000)['pages']


def test_only_the_inputs_are_stored_not_the_cut_pages(owner, tmp_path):
    import sqlite3
    revision = approved(owner.app, 'alice', midi_with(300))
    owner.client.put('/music/v1/practice/{}/assignment'.format(DEVICE),
                     json={'revision_id': revision['revision_id'], 'a_us': 0, 'b_us': 5000000})
    with sqlite3.connect(tmp_path / 'practice.sqlite') as db:
        rows = db.execute('SELECT device, subject, revision_id, a_us, b_us '
                          'FROM practice_assignments').fetchall()
    assert rows == [(DEVICE, 'alice', revision['revision_id'], 0, 5000000)]
    # Seventy-odd kilobytes of pages per piano have no business in the table.
    assert (tmp_path / 'practice.sqlite').stat().st_size < 32768


def test_clearing_an_assignment_also_forgets_it(owner, tmp_path):
    revision = approved(owner.app, 'alice', midi_with(4))
    url = '/music/v1/practice/{}/assignment'.format(DEVICE)
    whole = revision['preview']['timeline']['duration_us']
    assert owner.client.put(url, json={'revision_id': revision['revision_id'],
                                       'a_us': 0, 'b_us': whole}).status_code == 200
    assert owner.client.delete(url).json() == {'cleared': True}
    assert restarted(owner.app, tmp_path).state.practice.get(DEVICE) is None


def test_clearing_after_a_cache_eviction_still_says_it_cleared_something(owner):
    revision = approved(owner.app, 'alice', midi_with(300))
    url = '/music/v1/practice/{}/assignment'.format(DEVICE)
    assert owner.client.put(url, json={'revision_id': revision['revision_id'],
                                       'a_us': 0, 'b_us': 5000000}).status_code == 200
    owner.app.state.practice.items.clear()
    assert owner.client.delete(url).json() == {'cleared': True},         '缓存空了不等于本来没指派'
    assert owner.client.delete(url).json() == {'cleared': False}


def test_a_cache_eviction_is_not_a_deletion(owner):
    revision = approved(owner.app, 'alice', midi_with(300))
    owner.client.put('/music/v1/practice/{}/assignment'.format(DEVICE),
                     json={'revision_id': revision['revision_id'], 'a_us': 0, 'b_us': 5000000})
    store = owner.app.state.practice
    store.items.clear()          # what the ttl does when nobody is practising
    assert store.get(DEVICE) is not None, 'ttl 是缓存淘汰，不是把指派删掉'


def test_a_revision_that_no_longer_exists_drops_the_record(owner, tmp_path):
    import sqlite3
    revision = approved(owner.app, 'alice', midi_with(4))
    owner.client.put('/music/v1/practice/{}/assignment'.format(DEVICE),
                     json={'revision_id': revision['revision_id'], 'a_us': 0, 'b_us': 1000000})
    with sqlite3.connect(tmp_path / 'practice.sqlite') as db:
        db.execute('UPDATE practice_assignments SET revision_id = ?', ('vanished',))
    after = restarted(owner.app, tmp_path)
    assert after.state.practice.get(DEVICE) is None
    with sqlite3.connect(tmp_path / 'practice.sqlite') as db:
        assert db.execute('SELECT count(*) FROM practice_assignments').fetchone()[0] == 0, \
            '取不回来的指派要清掉，不能让一台琴永远指着一首下发不了的曲子'


# ---- a stuck quality channel is visible from the server -------------------

def test_the_heartbeat_can_report_a_stuck_quality_channel():
    from app.routes_device import HeartbeatReq
    report = HeartbeatReq(device_id=DEVICE, quality_sync_fail=37, quality_sync_status=422,
                          quality_sync_fail_total=911)
    assert report.quality_sync_fail == 37 and report.quality_sync_status == 422
    # 当前连续失败会在恢复时清零；累计的不会，短暂抖动只有它留得下痕迹。
    assert report.quality_sync_fail_total == 911
    # An older firmware sends neither and must still be accepted.
    quiet = HeartbeatReq(device_id=DEVICE)
    assert quiet.quality_sync_fail == 0 and quiet.quality_sync_status == 0


def test_the_stuck_channel_reaches_the_stored_status():
    """last_status is the whole model dump, so a field absent from the model is
    dropped on the floor -- which is why this has to be in the model at all."""
    from app.routes_device import HeartbeatReq
    stored = HeartbeatReq(device_id=DEVICE, quality_sync_fail=5,
                          quality_sync_status=422).model_dump()
    stored.pop('device_id')
    assert stored['quality_sync_fail'] == 5
    assert stored['quality_sync_status'] == 422


def test_the_admin_overview_does_not_drop_the_quality_health():
    """The overview flattens last_status through an allow-list. A field the
    device reports but the list forgets is dropped silently -- which is how a
    device-side signal ends up invisible for the second time."""
    from pathlib import Path as P
    source = (P(__file__).resolve().parents[1] / 'app' / 'routes_admin.py').read_text(encoding='utf-8')
    for field in ('quality_sync_fail', 'quality_sync_status', 'quality_sync_fail_total'):
        assert 'status.get("{}")'.format(field) in source, field


def test_the_admin_page_shows_the_channel_health_next_to_the_signal():
    """The numbers exist and pass the overview allow-list, but a value nobody
    renders is still invisible. They belong beside RSSI because they are read
    together: link up, requests timing out -> weak signal, not broken code."""
    from pathlib import Path as P
    page = (P(__file__).resolve().parents[1] / 'app' / 'ui.py').read_text(encoding='utf-8')
    assert 'quality_sync_fail_total' in page
    assert page.index('Wi-Fi RSSI') < page.index('质检同步失败'), '要和信号放在一起看'
    # 缺失必须显示成 —，不能显示成 0：老固件没报会被读成"通道很健康"。
    block = page[page.index('质检同步失败'):page.index('质检同步失败') + 400]
    assert 'undefined' in block and '? null' in block
