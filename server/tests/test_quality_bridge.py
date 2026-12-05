"""Device backend -> music service quality bridge, over a real loopback socket.

The device authenticates to the device backend as it always has; the backend is
the only party that holds the bridge key and the only one that decides which
device id the snapshot is filed under.
"""
import json
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config, routes_device
from app.music_authenticated import create_authenticated_app

ORIGIN = 'https://music.test'
PASSWORD = 'synthetic-password-only'
BRIDGE = 'bridge-key-for-tests-only'
DEVICE = 'pf0f5bd7685dc'
FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'quality-snapshot.json'


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


@pytest.fixture
def music(tmp_path):
    """The real music app on a real loopback port, torn down with the test."""
    app = create_authenticated_app(tmp_path / 'library.db', tmp_path / 'accounts.db',
                                   origin=ORIGIN, quality_bridge_key=BRIDGE)
    app.state.accounts.add_user('alice', PASSWORD)
    app.state.quality.bind('alice', DEVICE)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, 'music service did not start'
    yield SimpleNamespace(app=app, url=f'http://127.0.0.1:{port}')
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def bridged(music, monkeypatch):
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_URL', music.url)
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_KEY', BRIDGE)
    return music


def snapshot(**overrides):
    body = json.loads(FIXTURE.read_text(encoding='utf-8'))
    body.update(overrides)
    return json.dumps(body).encode()


def test_forwarded_snapshot_reaches_the_music_service(bridged):
    status, body = routes_device._forward_quality(DEVICE, snapshot())
    assert status == 200 and body['protocol'] == 1 and body['lease_ms'] == 0
    shown = bridged.app.state.quality.status('alice', DEVICE)
    assert shown['online'] is True and shown['snapshot']['keys'][87]['held'] is True


def test_bridge_passes_the_refusal_reason_back_to_the_device(bridged):
    assert routes_device._forward_quality('punbound1234', snapshot())[1]['code'] == 'device_unbound'
    assert routes_device._forward_quality(DEVICE, b'{"protocol":1}')[1]['code'] == 'invalid_quality_snapshot'
    assert routes_device._forward_quality(DEVICE, snapshot())[0] == 200
    # A replayed snapshot sequence is refused rather than overwriting live state.
    replayed = routes_device._forward_quality(DEVICE, snapshot())
    assert replayed[0] == 409 and replayed[1]['code'] == 'stale_snapshot'


def test_a_device_cannot_file_under_another_device_id(bridged):
    other = 'pdeadbeef9999'
    assert routes_device._forward_quality(other, snapshot())[1]['code'] == 'device_unbound'
    # The path segment is built from the authenticated id, so a body field cannot move it.
    assert routes_device._forward_quality(DEVICE, snapshot(boot_id='boot-other'))[0] == 200
    assert bridged.app.state.quality.status('alice', DEVICE)['boot_id'] == 'boot-other'


def test_bridge_key_is_required_by_the_music_service(music, monkeypatch):
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_URL', music.url)
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_KEY', 'wrong-key')
    status, body = routes_device._forward_quality(DEVICE, snapshot())
    assert status == 403 and body['code'] == 'bridge_forbidden'


def test_unreachable_bridge_is_reported_not_faked(monkeypatch):
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_URL', f'http://127.0.0.1:{free_port()}')
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_KEY', BRIDGE)
    status, body = routes_device._forward_quality(DEVICE, snapshot())
    assert status == 503 and body['code'] == 'quality_bridge_unavailable'


@pytest.mark.parametrize('url', ['', 'https://music.example.com', 'http://192.0.2.10:9317'])
def test_only_a_loopback_bridge_target_is_accepted(monkeypatch, url):
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_URL', url)
    monkeypatch.setattr(config, 'QUALITY_BRIDGE_KEY', BRIDGE)
    assert config.quality_bridge_ready() is False


def test_quality_sync_has_its_own_rate_budget(monkeypatch):
    from app import security
    monkeypatch.setattr(config, 'DEVICE_RATE_LIMIT_PER_MIN', 2)
    monkeypatch.setattr(config, 'DEVICE_QUALITY_RATE_LIMIT_PER_MIN', 5)
    security._rate.clear()
    assert [security.rate_limit_ok('dev:x') for _ in range(3)] == [True, True, False]
    quality = [security.rate_limit_ok('qual:x', config.DEVICE_QUALITY_RATE_LIMIT_PER_MIN)
               for _ in range(6)]
    assert quality == [True] * 5 + [False]
    security._rate.clear()
