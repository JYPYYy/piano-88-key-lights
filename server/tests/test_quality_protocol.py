"""The device and the server must agree on one snapshot shape.

The fixture is not hand written: it is the output of the firmware host test
`firmware/experimental/quality_report_test.c`, regenerated with
`./report-test server/tests/fixtures/quality-snapshot.json`. If the firmware
serialiser drifts from the server schema, this test fails instead of the
mismatch showing up as a silent 422 on real hardware.
"""
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import quality_api
from app.quality_api import Snapshot
from app.quality_service import MODES
from app.music_authenticated import create_authenticated_app

FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'quality-snapshot.json'
ORIGIN = 'https://music.test'
PASSWORD = 'synthetic-password-only'
BRIDGE = 'bridge-key-for-tests-only'
DEVICE = 'pf0f5bd7685dc'


@pytest.fixture(autouse=True)
def loopback_is_the_test_client(monkeypatch):
    """The test client reports the host name 'testclient'; the real loopback
    check runs over an actual socket in test_quality_bridge.py."""
    monkeypatch.setattr(quality_api, 'LOOPBACK_HOSTS', ('testclient',))


@pytest.fixture
def app(tmp_path):
    app = create_authenticated_app(tmp_path / 'library.db', tmp_path / 'accounts.db',
                                   origin=ORIGIN, quality_bridge_key=BRIDGE)
    app.state.accounts.add_user('alice', PASSWORD)
    return app


def test_firmware_snapshot_matches_the_server_schema():
    body = json.loads(FIXTURE.read_text(encoding='utf-8'))
    snapshot = Snapshot.model_validate(body)
    assert snapshot.protocol == 1
    assert len(snapshot.keys) == 88 and len(snapshot.pedals) == 3
    assert snapshot.mode in MODES
    # A0 pressed and released, C8 still held, sustain reported twice but pressed once.
    assert snapshot.keys[0].complete and snapshot.keys[0].presses == 1
    assert snapshot.keys[87].held and not snapshot.keys[87].complete
    assert snapshot.pedals[0].messages == 2 and snapshot.pedals[0].presses == 1
    # Legacy fixture omits optional capabilities; verify conservative defaults
    # separately while keeping exact comparison of every transmitted field.
    assert snapshot.supports_locate is False
    assert snapshot.live_input is None
    assert snapshot.model_dump(exclude_unset=True) == body


def test_firmware_snapshot_is_accepted_by_the_live_bridge(app):
    body = json.loads(FIXTURE.read_text(encoding='utf-8'))
    with TestClient(app, base_url=ORIGIN) as client:
        login = client.post('/music/v1/login', json={'username': 'alice', 'password': PASSWORD},
                            headers={'origin': ORIGIN})
        headers = {'origin': ORIGIN, 'x-music-csrf': login.json()['csrf_token']}
        assert client.post('/music/v1/quality/bindings', json={'device_id': DEVICE},
                           headers=headers).status_code == 200
        accepted = client.post(f'/internal/quality/{DEVICE}/sync', json=body,
                               headers={'x-quality-bridge': BRIDGE})
        assert accepted.status_code == 200 and accepted.json()['protocol'] == 1
        shown = client.get('/music/v1/quality/devices').json()['items'][0]
        assert shown['online'] is True
        assert shown['snapshot']['keys'][87]['held'] is True
        assert app.state.quality.coverage(shown['snapshot'])['keys_complete'] == 1
