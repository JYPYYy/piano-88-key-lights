"""Quality workbench: strict device schema, replayed commands, real leases.

Nothing here proves a lamp lit. These tests only pin down what the server is
allowed to believe and what it must refuse.
"""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import quality_api
from app.music_authenticated import create_authenticated_app
from app.quality_service import CONTROL_LEASE_S

ORIGIN = 'https://music.test'
PASSWORD = 'synthetic-password-only'
BRIDGE = 'bridge-key-for-tests-only'
DEVICE = 'pf0f5bd7685dc'


class Clock:
    def __init__(self, value=1000.0):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


@pytest.fixture(autouse=True)
def test_client_conventions(monkeypatch):
    """One short stream rotation per read; production rotates every few minutes.

    The test client always reports the host name 'testclient', so the loopback
    allow-list is pointed at it here. The real 127.0.0.1 check is exercised over
    an actual socket in test_quality_bridge.py, and the rejection path below.
    """
    monkeypatch.setattr(quality_api, 'STREAM_MAX_S', 1.2)
    monkeypatch.setattr(quality_api, 'LOOPBACK_HOSTS', ('testclient',))


@pytest.fixture
def app(tmp_path):
    app = create_authenticated_app(tmp_path / 'library.db', tmp_path / 'accounts.db',
                                   origin=ORIGIN, quality_bridge_key=BRIDGE)
    app.state.accounts.add_user('alice', PASSWORD)
    app.state.accounts.add_user('bob', PASSWORD)
    app.state.quality.clock = Clock()
    return app


@pytest.fixture
def clock(app):
    return app.state.quality.clock


def login(client, username='alice'):
    response = client.post('/music/v1/login', json={'username': username, 'password': PASSWORD},
                           headers={'origin': ORIGIN})
    assert response.status_code == 200
    return {'origin': ORIGIN, 'x-music-csrf': response.json()['csrf_token']}


def control(**overrides):
    base = {'held': False, 'complete': False, 'value': 0, 'presses': 0, 'releases': 0, 'messages': 0}
    base.update(overrides)
    return base


def snapshot(**overrides):
    base = {
        'protocol': 1, 'boot_id': 'boot1', 'firmware': '0.1.5', 'snapshot_sequence': 1,
        'active': False, 'interrupted': False, 'light_fault': False, 'mode': 'off',
        'session_id': '', 'input_epoch': 3, 'input_sequence': 0, 'max_held': 0,
        'lease_ms': 0, 'run_ms': 0, 'ack_id': 0, 'ack_status': 'none',
        'keys': [control() for _ in range(88)], 'pedals': [control() for _ in range(3)],
    }
    base.update(overrides)
    return base


def sync(client, body=None, device=DEVICE, key=BRIDGE):
    return client.post(f'/internal/quality/{device}/sync', json=body or snapshot(),
                       headers={'x-quality-bridge': key})


def bind(client, headers, device=DEVICE):
    return client.post('/music/v1/quality/bindings', json={'device_id': device}, headers=headers)


def ready(client, headers, **overrides):
    """Bind, then let the device report itself once so commands are allowed."""
    assert bind(client, headers).status_code == 200
    assert sync(client, snapshot(**overrides)).status_code == 200


def command(client, headers, **body):
    body.setdefault('request_id', body.get('action', 'x') + '-1')
    return client.post(f'/music/v1/quality/{DEVICE}/commands', json=body, headers=headers)


def events(client, device=DEVICE):
    """Read a whole rotation of the stream. The test client buffers streaming
    responses, so the stream has to be bounded for this to return at all --
    which is also what keeps a real deployment from holding them open forever."""
    response = client.get(f'/music/v1/quality/{device}/events')
    if response.status_code != 200:
        return response.status_code, []
    parsed_events = []
    for line in response.text.splitlines():
        if line.startswith('event: signed_out'):
            parsed_events.append('signed_out')
        elif line.startswith('data: ') and line != 'data: {}':
            parsed_events.append(json.loads(line[6:]))
    return 200, parsed_events


# ---- bridge authentication and device binding ---------------------------

def test_bridge_requires_loopback_key_and_binding(app):
    with TestClient(app, base_url=ORIGIN) as client:
        assert sync(client, key='wrong').status_code == 403
        assert sync(client).json()['code'] == 'device_unbound'
        headers = login(client)
        assert client.get('/music/v1/quality/devices').json()['unbound'][0]['device_id'] == DEVICE
        assert bind(client, headers).status_code == 200
        assert sync(client).status_code == 200
        assert client.get('/music/v1/quality/devices').json()['unbound'] == []


def test_bridge_refuses_a_caller_off_the_loopback(app, monkeypatch):
    monkeypatch.setattr(quality_api, 'LOOPBACK_HOSTS', ('127.0.0.1', '::1'))
    with TestClient(app, base_url=ORIGIN) as client:
        bind(client, login(client))
        refused = sync(client)
        assert refused.status_code == 403 and refused.json()['code'] == 'bridge_forbidden'


def test_binding_is_per_owner_and_not_transferable(app):
    with TestClient(app, base_url=ORIGIN) as alice, \
            TestClient(app, base_url=ORIGIN) as bob:
        alice_headers = login(alice)
        bob_headers = login(bob, 'bob')
        assert bind(alice, alice_headers).status_code == 200
        assert bind(alice, alice_headers).status_code == 200          # idempotent for the owner
        assert bind(bob, bob_headers).json()['code'] == 'device_bound_elsewhere'
        assert bob.get('/music/v1/quality/devices').json()['items'] == []
        assert bob.post(f'/music/v1/quality/{DEVICE}/commands',
                        json={'action': 'start', 'request_id': 'b1'},
                        headers=bob_headers).status_code == 403
        assert alice.delete(f'/music/v1/quality/bindings/{DEVICE}',
                            headers=alice_headers).status_code == 200
        assert alice.get('/music/v1/quality/devices').json()['items'] == []


@pytest.mark.parametrize('broken', [
    {'keys': [control() for _ in range(87)]},
    {'pedals': [control() for _ in range(2)]},
    {'keys': [control(value=128)] + [control() for _ in range(87)]},
    {'keys': [control(held='yes')] + [control() for _ in range(87)]},
    {'keys': [control(presses=-1)] + [control() for _ in range(87)]},
    {'keys': [{'held': False, 'complete': False, 'value': 0}] + [control() for _ in range(87)]},
    {'keys': [dict(control(), extra=1)] + [control() for _ in range(87)]},
    {'pedals': [control(messages=True)] + [control() for _ in range(2)]},
    {'protocol': 2},
    {'boot_id': ''},
    {'boot_id': 'boot 1'},
    {'firmware': '<script>'},
    {'snapshot_sequence': 'one'},
    {'snapshot_sequence': 1.5},
    {'max_held': 89},
    {'ack_status': 'maybe'},
    {'mode': 'strobe'},
    {'active': 'true'},
    {'unknown_field': 1},
])
def test_snapshot_schema_rejects_bad_device_reports(app, broken):
    with TestClient(app, base_url=ORIGIN) as client:
        bind(client, login(client))
        response = sync(client, snapshot(**broken))
        assert response.status_code == 422, broken
        assert response.json()['code'] == 'invalid_quality_snapshot'


def test_snapshot_body_shape_and_size_rejected(app):
    with TestClient(app, base_url=ORIGIN) as client:
        bind(client, login(client))
        for body in ([], 'text', 7, None):
            assert client.post(f'/internal/quality/{DEVICE}/sync', json=body,
                               headers={'x-quality-bridge': BRIDGE}).status_code == 422
        assert client.post(f'/internal/quality/{DEVICE}/sync', content=b'{' + b'a' * 70000,
                           headers={'x-quality-bridge': BRIDGE}).status_code == 422
        assert client.post('/internal/quality/BAD ID/sync', json=snapshot(),
                           headers={'x-quality-bridge': BRIDGE}).status_code == 422
        assert sync(client, snapshot()).status_code == 200
        assert sync(client, snapshot()).json()['code'] == 'stale_snapshot'


# ---- commands ------------------------------------------------------------

def test_commands_need_online_compatible_device(app, clock):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        assert bind(client, headers).status_code == 200
        assert command(client, headers, action='start').json()['code'] == 'device_offline'
        assert sync(client).status_code == 200
        assert command(client, headers, action='start', boot_id='other').json()['code'] == 'stale_boot'
        assert command(client, headers, action='start', boot_id='boot1',
                       request_id='ok1').json()['action'] == 'start'
        clock.advance(4)
        assert command(client, headers, action='start', boot_id='boot1',
                       request_id='late').json()['code'] == 'device_offline'


def test_repeated_request_id_replays_one_command(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers)
        first = command(client, headers, action='start', boot_id='boot1', request_id='start-a').json()
        again = command(client, headers, action='start', boot_id='boot1', request_id='start-a').json()
        assert first == again
        session = first['session_id']
        mode = {'action': 'mode', 'boot_id': 'boot1', 'session_id': session,
                'mode': 'solid', 'color': [12, 12, 12], 'request_id': 'mode-a'}
        one = client.post(f'/music/v1/quality/{DEVICE}/commands', json=mode, headers=headers).json()
        two = client.post(f'/music/v1/quality/{DEVICE}/commands', json=mode, headers=headers).json()
        assert one == two and one['id'] == first['id'] + 1
        mode['request_id'] = 'mode-b'
        assert client.post(f'/music/v1/quality/{DEVICE}/commands', json=mode,
                           headers=headers).json()['id'] == one['id'] + 1
        assert command(client, headers, action='start', boot_id='boot1',
                       request_id='').status_code == 422


@pytest.mark.parametrize('body,code', [
    ({'action': 'blink'}, 'invalid_quality_command'),
    ({'action': 'mode', 'mode': 'strobe'}, 'invalid_quality_command'),
    ({'action': 'mode', 'color': [13, 0, 0]}, 'invalid_quality_command'),
    ({'action': 'mode', 'color': [1, 2]}, 'invalid_quality_command'),
    ({'action': 'mode', 'color': ['1', '2', '3']}, 'invalid_quality_command'),
    ({'action': 'start', 'extra': 1}, 'invalid_quality_command'),
    ({'action': 'start', 'request_id': 'a' * 65}, 'invalid_quality_command'),
    ({'action': 'start', 'session_id': 'not a token'}, 'invalid_quality_command'),
])
def test_command_schema_rejected_with_422(app, body, code):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers)
        body.setdefault('request_id', 'r1')
        response = client.post(f'/music/v1/quality/{DEVICE}/commands', json=body, headers=headers)
        assert response.status_code == 422 and response.json()['code'] == code


def test_fixed_locate_requires_capability_and_delivers_targets(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers)
        started = command(client, headers, action='start', boot_id='boot1', request_id='s1').json()
        session = started['session_id']
        blocked = client.post(f'/music/v1/quality/{DEVICE}/commands', json={
            'action': 'mode', 'boot_id': 'boot1', 'session_id': session,
            'mode': 'locate', 'color': [12, 12, 12], 'targets': [60], 'request_id': 'l0'},
            headers=headers).json()
        assert blocked['code'] == 'firmware_incompatible'
        sync(client, snapshot(snapshot_sequence=2, active=True, session_id=session,
                              supports_locate=True))
        sent = client.post(f'/music/v1/quality/{DEVICE}/commands', json={
            'action': 'mode', 'boot_id': 'boot1', 'session_id': session,
            'mode': 'locate', 'color': [12, 12, 12], 'targets': [21, 61, 108],
            'request_id': 'l1'}, headers=headers).json()
        assert sent['targets'] == [21, 61, 108]
        delivered = sync(client, snapshot(snapshot_sequence=3, active=True, session_id=session,
                                          supports_locate=True)).json()['command']
        assert delivered['mode'] == 'locate' and delivered['targets'] == [21, 61, 108]


def test_lease_survives_a_slow_device_and_expires_without_renewal(app, clock):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers)
        started = command(client, headers, action='start', boot_id='boot1', request_id='s1').json()
        session = started['session_id']
        # The device has not acknowledged yet: renewal must still work, because
        # the browser holds the control session, not the device's reply.
        clock.advance(2)
        renewed = client.post(f'/music/v1/quality/{DEVICE}/commands',
                              json={'action': 'renew', 'session_id': session}, headers=headers).json()
        assert renewed['status'] == 'renewed' and renewed['device_confirmed'] is False
        assert sync(client, snapshot(snapshot_sequence=2, active=True, session_id=session)).json()['lease_ms'] > 0
        assert client.post(f'/music/v1/quality/{DEVICE}/commands',
                           json={'action': 'renew', 'session_id': session},
                           headers=headers).json()['device_confirmed'] is True
        clock.advance(CONTROL_LEASE_S + 1)
        assert client.post(f'/music/v1/quality/{DEVICE}/commands',
                           json={'action': 'renew', 'session_id': session},
                           headers=headers).json()['code'] == 'no_session'
        assert sync(client, snapshot(snapshot_sequence=3, active=True, session_id=session))\
            .json()['lease_ms'] == 0
        devices = client.get('/music/v1/quality/devices').json()['items']
        assert devices[0]['interrupted'] is True and devices[0]['session_id'] is None


def test_second_browser_cannot_steal_a_live_session(app, clock):
    with TestClient(app, base_url=ORIGIN) as first, \
            TestClient(app, base_url=ORIGIN) as second:
        headers = login(first)
        ready(first, headers)
        session = command(first, headers, action='start', boot_id='boot1', request_id='s1').json()['session_id']
        other = login(second)
        assert command(second, other, action='start', boot_id='boot1',
                       request_id='s2').json()['code'] == 'controller_busy'
        assert second.post(f'/music/v1/quality/{DEVICE}/commands',
                           json={'action': 'mode', 'boot_id': 'boot1', 'session_id': session,
                                 'mode': 'solid', 'request_id': 'm2'},
                           headers=other).json()['code'] == 'controller_busy'
        assert second.post(f'/music/v1/quality/{DEVICE}/commands',
                           json={'action': 'renew', 'session_id': session},
                           headers=other).json()['code'] == 'controller_busy'
        with TestClient(app, base_url=ORIGIN) as outsider:
            forbidden_headers = login(outsider, 'bob')
            for action in ('start', 'mode', 'renew', 'stop'):
                denied = command(outsider, forbidden_headers, action=action,
                                 boot_id='boot1', session_id=session,
                                 request_id=f'bob-{action}')
                assert denied.status_code == 403
                assert denied.json()['code'] == 'device_forbidden'
        # The bound owner may request a safety stop from a new login, without
        # obtaining permission to start, change modes or renew the existing run.
        stopped = second.post(f'/music/v1/quality/{DEVICE}/commands',
                              json={'action': 'stop', 'request_id': 'x2'},
                              headers=other)
        assert stopped.status_code == 200
        assert stopped.json()['status'] == 'queued'
        clock.advance(4)
        reply = sync(first, snapshot(snapshot_sequence=2)).json()
        assert reply['lease_ms'] == 0
        assert reply['command']['action'] == 'stop'
        assert reply['command']['id'] == stopped.json()['id']
        assert command(second, other, action='start', boot_id='boot1',
                       request_id='s3').json()['action'] == 'start'


def test_stop_is_accepted_offline_and_always_delivered(app, clock):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers)
        command(client, headers, action='start', boot_id='boot1', request_id='s1')
        clock.advance(10)
        stopped = command(client, headers, action='stop', request_id='stop-1').json()
        assert stopped['action'] == 'stop' and stopped['online'] is False
        assert client.get('/music/v1/quality/devices').json()['items'][0]['interrupted'] is False
        delivered = sync(client, snapshot(snapshot_sequence=2)).json()['command']
        assert delivered['action'] == 'stop' and delivered['mode'] == 'off'


def test_command_is_delivered_once_then_acknowledged(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers)
        started = command(client, headers, action='start', boot_id='boot1', request_id='s1').json()
        session = started['session_id']
        first = sync(client, snapshot(snapshot_sequence=2, active=True, session_id=session)).json()
        assert first['command']['id'] == started['id'] and first['session_id'] == session
        assert first['command']['action'] == 'start'
        acked = sync(client, snapshot(snapshot_sequence=3, active=True, session_id=session,
                                      ack_id=started['id'], ack_status='executed')).json()
        assert acked['command'] is None
        status = client.get('/music/v1/quality/devices').json()['items'][0]
        assert status['command']['status'] == 'executed'
        assert 'controller' not in status['command']
        assert status['snapshot']['keys'][0]['messages'] == 0


def test_reboot_drops_session_and_marks_interruption(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers)
        session = command(client, headers, action='start', boot_id='boot1', request_id='s1').json()['session_id']
        assert sync(client, snapshot(snapshot_sequence=2, active=True, session_id=session)).status_code == 200
        rebooted = sync(client, snapshot(boot_id='boot2', snapshot_sequence=1)).json()
        assert rebooted['session_id'] == '' and rebooted['command'] is None
        status = client.get('/music/v1/quality/devices').json()['items'][0]
        assert status['interrupted'] is True and status['boot_id'] == 'boot2'
        assert client.post(f'/music/v1/quality/{DEVICE}/commands',
                           json={'action': 'mode', 'boot_id': 'boot1', 'session_id': session,
                                 'mode': 'solid', 'request_id': 'm1'},
                           headers=headers).json()['code'] == 'stale_boot'


def test_firmware_without_quality_support_is_refused(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        assert bind(client, headers).status_code == 200
        state = app.state.quality.state(DEVICE)
        state['last_seen'] = app.state.quality.clock()
        state['boot_id'] = None
        state['snapshot'] = None
        assert command(client, headers, action='start').json()['code'] == 'firmware_incompatible'


# ---- reports -------------------------------------------------------------

def test_report_records_coverage_and_keeps_visual_unverified(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        keys = [control(complete=True, presses=1, releases=1, messages=2) for _ in range(88)]
        keys[0] = control(messages=3)
        ready(client, headers, keys=keys, max_held=6,
              pedals=[control(complete=True, presses=1, releases=1, messages=2) for _ in range(3)])
        saved = client.post(f'/music/v1/quality/{DEVICE}/reports',
                            json={'visual_checks': {'all_on': 'pass', 'red': 'unverified'}},
                            headers=headers).json()
        coverage = saved['report']['coverage']
        assert coverage['keys_complete'] == 87 and coverage['keys_missing'] == [21]
        assert coverage['pedals_complete'] == 3 and coverage['max_held'] == 6
        assert saved['report']['physical_verified'] is False
        assert saved['report']['visual_checks'] == {'all_on': 'pass', 'red': 'unverified'}
        report = saved['report']
        assert report['device_id'] == DEVICE
        assert report['boot_id'] == 'boot1'
        assert report['session_started'] is None
        assert report['session_ended'] is None
        assert report['input_record']['status'] == 'device_reported_unverified'
        assert len(report['input_record']['noteon_noteoff']) == 88
        assert report['input_record']['noteon_noteoff'][0]['midi'] == 21
        assert report['led_record']['status'] == 'unverified'
        assert report['led_record']['expected_endpoints']['c8']['leds'] == [0, 1]
        assert report['led_record']['expected_endpoints']['a0']['leds'] == [174, 175]
        assert report['led_record']['keys'][0] == {'midi': 21, 'leds': [None, None], 'status': 'unverified'}
        assert report['evidence_boundary']['human_observation'] == 'required_separately'
        listed = client.get('/music/v1/quality/reports').json()['items']
        assert len(listed) == 1 and listed[0]['id'] == saved['id']
        for bad in ({'visual_checks': {'all_on': 'maybe'}}, {'visual_checks': {'unknown': 'pass'}},
                    {'visual_checks': 'pass'}, {'visual': {}}, {'visual_checks': {}, 'extra': 1}):
            assert client.post(f'/music/v1/quality/{DEVICE}/reports', json=bad,
                               headers=headers).status_code == 422


def test_led_observations_are_bound_to_the_test_session(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers)
        assert command(client, headers, action='start', boot_id='boot1').status_code == 200
        state = client.get('/music/v1/quality/devices').json()['items'][0]
        payload = {'visual_checks': {}, 'observed_boot_id': 'boot1',
                   'observed_session_started': state['session_started'],
                   'led_observations': [{'midi': 108, 'status': 'pass', 'note': 'two lights'}]}
        response = client.post(f'/music/v1/quality/{DEVICE}/reports', json=payload, headers=headers)
        assert response.status_code == 200
        report = response.json()['report']
        entry = report['led_record']['keys'][87]
        assert entry['expected_leds'] == [0, 1]
        assert entry['status'] == 'pass' and entry['evidence'] == 'human_observation'
        assert report['physical_verified'] is False
        assert report['led_record']['keys'][0]['status'] == 'unverified'
        payload['observed_boot_id'] = 'old-boot'
        assert client.post(f'/music/v1/quality/{DEVICE}/reports', json=payload,
                           headers=headers).status_code == 409
        payload['observed_boot_id'] = 'boot1'
        payload['led_observations'] *= 2
        assert client.post(f'/music/v1/quality/{DEVICE}/reports', json=payload,
                           headers=headers).status_code == 422
        payload['led_observations'] = [{'midi': 109, 'status': 'pass'}]
        assert client.post(f'/music/v1/quality/{DEVICE}/reports', json=payload,
                           headers=headers).status_code == 422


def test_reports_are_not_visible_across_accounts(app):
    with TestClient(app, base_url=ORIGIN) as alice, \
            TestClient(app, base_url=ORIGIN) as bob:
        headers = login(alice)
        ready(alice, headers)
        assert alice.post(f'/music/v1/quality/{DEVICE}/reports', json={'visual_checks': {}},
                          headers=headers).status_code == 200
        bob_headers = login(bob, 'bob')
        assert bob.get('/music/v1/quality/reports').json()['items'] == []
        assert bob.post(f'/music/v1/quality/{DEVICE}/reports', json={'visual_checks': {}},
                        headers=bob_headers).status_code == 403


# ---- authentication of the whole surface ---------------------------------

def test_quality_surface_needs_a_music_session(app):
    with TestClient(app, base_url=ORIGIN) as client:
        for path in ('/music/v1/quality/devices', '/music/v1/quality/reports',
                     f'/music/v1/quality/{DEVICE}/events', '/music-ui/quality.mjs',
                     '/music-ui/quality.css'):
            assert client.get(path).status_code == 401, path
        headers = login(client)
        assert client.get('/music-ui/quality.mjs').status_code == 200
        assert client.get('/music-ui/quality.css').status_code == 200
        assert client.post(f'/music/v1/quality/{DEVICE}/commands',
                           json={'action': 'start', 'request_id': 'r'},
                           headers={'origin': ORIGIN}).status_code == 403   # missing CSRF
        assert bind(client, headers).status_code == 200
        assert client.get('/music/v1/quality/NOT_A_DEVICE/events').status_code == 422
        assert events(client)[1][0]['device_id'] == DEVICE


def test_event_stream_reports_state_and_ends_on_sign_out(app, monkeypatch):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers, keys=[control(complete=True)] + [control() for _ in range(87)])
        status, stream = events(client)
        assert status == 200 and stream
        assert stream[0]['snapshot']['keys'][0]['complete'] is True
        assert stream[0]['controls_this_session'] is False and stream[0]['online'] is True
        assert 'signed_out' not in stream

        # A session revoked while the stream is open must end it, not keep
        # feeding device state to a browser that is no longer signed in.
        real = app.state.accounts.session
        calls = []

        def revoked(token):
            calls.append(token)
            return real(token) if len(calls) == 1 else None

        monkeypatch.setattr(app.state.accounts, 'session', revoked)
        status, stream = events(client)
        assert status == 200 and stream[-1] == 'signed_out'
        monkeypatch.undo()
        assert client.post('/music/v1/logout', headers=headers).status_code == 200
        assert events(client) == (401, [])


def test_event_streams_are_capped_per_account(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers)
        app.state.quality_streams['alice'] = 4
        capped = client.get(f'/music/v1/quality/{DEVICE}/events')
        assert capped.status_code == 429 and capped.json()['code'] == 'too_many_quality_streams'
        assert app.state.quality_streams['alice'] == 4
        app.state.quality_streams.pop('alice')
