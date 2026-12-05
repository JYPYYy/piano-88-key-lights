"""Follow is a mode, not a new action.

Saying "start following" reuses the existing mode command: same lease, same
session check, same acknowledgement, same replay guard. The only new rules are
that follow carries no targets (the device advances them from the score) and
that a firmware which does not understand the mode is refused here rather than
silently going dark, because an unknown mode name decodes to "off" on the device.
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.quality_api import Command
from app.quality_service import MODES
from test_quality_api import (ORIGIN, DEVICE, app, clock, test_client_conventions,  # noqa: F401
                              login, ready, command, sync, snapshot)


def test_follow_is_part_of_the_shared_mode_vocabulary():
    assert 'follow' in MODES
    # Appended, never inserted: the device enum is positional and already shipped.
    assert MODES.index('follow') == 8
    assert MODES[-1] == 'breath'
    assert MODES.index('locate') == 7


def test_follow_carries_no_targets_because_the_device_advances_them():
    assert Command(action='mode', mode='follow', color=[12, 12, 12]).targets == []
    with pytest.raises(ValidationError):
        Command(action='mode', mode='follow', color=[12, 12, 12], targets=[60])
    with pytest.raises(ValidationError):
        Command(action='start', mode='follow', color=[12, 12, 12])


def test_follow_needs_one_nonzero_brightness_like_locate():
    with pytest.raises(ValidationError):
        Command(action='mode', mode='follow', color=[0, 0, 0])
    with pytest.raises(ValidationError):
        Command(action='mode', mode='follow', color=[12, 6, 12])
    assert Command(action='mode', mode='follow', color=[6, 6, 6]).mode == 'follow'


def follow(client, headers, session, request_id='follow-1'):
    return command(client, headers, action='mode', boot_id='boot1', session_id=session,
                   mode='follow', color=[12, 12, 12], request_id=request_id)


def test_a_firmware_that_cannot_follow_is_refused_rather_than_going_dark(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        # Reports locate support but not follow: an image from before this release.
        ready(client, headers, supports_locate=True)
        session = command(client, headers, action='start', boot_id='boot1',
                          request_id='s1').json()['session_id']
        refused = follow(client, headers, session)
        assert refused.status_code == 409
        assert refused.json()['code'] == 'firmware_incompatible'


def test_a_firmware_that_can_follow_gets_the_command_with_no_targets(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers, supports_locate=True, supports_follow=True)
        session = command(client, headers, action='start', boot_id='boot1',
                          request_id='s1').json()['session_id']
        accepted = follow(client, headers, session)
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()['mode'] == 'follow'
        assert 'targets' not in accepted.json()

        # The device picks it up on its next sync, through the same command
        # channel every other mode already uses.
        delivered = sync(client, snapshot(supports_locate=True, supports_follow=True,
                                          snapshot_sequence=9, active=True,
                                          session_id=session, lease_ms=3000)).json()
        assert delivered['command']['mode'] == 'follow'
        assert delivered['command']['action'] == 'mode'
        assert 'targets' not in delivered['command']
        assert delivered['lease_ms'] > 0


def test_follow_is_still_bound_to_the_session_and_the_replay_guard(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers, supports_locate=True, supports_follow=True)
        session = command(client, headers, action='start', boot_id='boot1',
                          request_id='s1').json()['session_id']
        first = follow(client, headers, session).json()
        # Same request id replays the one command rather than queueing another.
        assert follow(client, headers, session).json() == first
        # A session this browser does not own is refused like any other mode.
        stolen = follow(client, headers, 'not-the-session', request_id='follow-2')
        assert stolen.status_code == 409
        assert stolen.json()['code'] in ('stale_session', 'no_session')


def test_locate_still_requires_its_targets():
    with pytest.raises(ValidationError):
        Command(action='mode', mode='locate', color=[12, 12, 12])
    assert Command(action='mode', mode='locate', color=[12, 12, 12],
                   targets=[60, 64]).targets == [60, 64]


# ---- the progress the device reports back ---------------------------------

def progress(**overrides):
    from app.quality_api import Snapshot
    body = snapshot(supports_locate=True, supports_follow=True,
                    follow={'index': 0, 'total': 1659, 'notes': 1})
    body['follow'].update(overrides)
    return Snapshot.model_validate(body)


def test_follow_progress_rides_along_with_the_snapshot():
    shown = progress(index=42, notes=3)
    assert shown.follow.index == 42 and shown.follow.total == 1659 and shown.follow.notes == 3
    # Finishing is index == total, and it is allowed.
    assert progress(index=1659).follow.index == 1659


def test_a_snapshot_without_progress_is_still_valid():
    from app.quality_api import Snapshot
    assert Snapshot.model_validate(snapshot()).follow is None


def test_an_impossible_progress_is_refused_rather_than_shown():
    from pydantic import ValidationError as VE
    with pytest.raises(VE):
        progress(index=1660)               # past the end
    with pytest.raises(VE):
        progress(index=3, total=0)         # progress without a score
    with pytest.raises(VE):
        progress(notes=17)                 # wider than a group can be
    with pytest.raises(VE):
        progress(index=-1)


def test_progress_reaches_the_browser_untouched(app):
    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        ready(client, headers, supports_locate=True, supports_follow=True,
              follow={'index': 7, 'total': 1659, 'notes': 4})
        shown = client.get('/music/v1/quality/devices', headers=headers).json()['items'][0]
        assert shown['snapshot']['follow'] == {'index': 7, 'total': 1659, 'notes': 4,
                                               'wrong': 0, 'wrong_total': 0}


# ---- wrong notes are counted, never judged --------------------------------

def test_wrong_notes_ride_along_and_default_to_zero():
    shown = progress(index=5, wrong=2, wrong_total=9)
    assert shown.follow.wrong == 2 and shown.follow.wrong_total == 9
    # An older firmware that does not send them is still accepted.
    assert progress().follow.wrong == 0 and progress().follow.wrong_total == 0


def test_a_count_that_contradicts_itself_is_refused():
    from pydantic import ValidationError as VE
    with pytest.raises(VE):
        progress(wrong=5, wrong_total=2)      # 这一组比整轮还多
    with pytest.raises(VE):
        progress(index=0, total=0, wrong=1)   # 没在跟弹却有错音
    with pytest.raises(VE):
        progress(wrong=-1)


def test_the_counts_are_only_counts(app):
    """They must not appear anywhere a decision is made.

    Judging lives in the device engine. If these numbers ever start gating a
    command or a mode, this is the test that should stop it.
    """
    from pathlib import Path as P
    source = (P(__file__).resolve().parents[1] / 'app' / 'quality_service.py').read_text(encoding='utf-8')
    assert 'wrong' not in source, '判定侧不该认识错音计数'


def test_follow_start_us_validation_capability_and_delivery(app):
    assert Command(action='mode', mode='follow', color=[12, 12, 12],
                   follow_start_us=1500000).follow_start_us == 1500000
    with pytest.raises(ValidationError):
        Command(action='mode', mode='follow', color=[12, 12, 12], follow_start_us=-1)
    with pytest.raises(ValidationError):
        Command(action='mode', mode='locate', color=[12, 12, 12], targets=[60], follow_start_us=100)

    with TestClient(app, base_url=ORIGIN) as client:
        headers = login(client)
        # Old follow firmware without supports_follow_seek rejects nonzero follow_start_us.
        ready(client, headers, supports_locate=True, supports_follow=True)
        session = command(client, headers, action='start', boot_id='boot1',
                          request_id='s-legacy').json()['session_id']
        refused = command(client, headers, action='mode', boot_id='boot1', session_id=session,
                          mode='follow', color=[12, 12, 12], follow_start_us=2000000,
                          request_id='f-legacy')
        assert refused.status_code == 409
        assert refused.json()['code'] == 'firmware_incompatible'

        assert sync(client, snapshot(boot_id='boot2', supports_locate=True, supports_follow=True,
                                     supports_follow_seek=True, snapshot_sequence=1)).status_code == 200
        session = command(client, headers, action='start', boot_id='boot2',
                          request_id='s-seek').json()['session_id']
        accepted = command(client, headers, action='mode', boot_id='boot2', session_id=session,
                           mode='follow', color=[12, 12, 12], follow_start_us=2000000,
                           request_id='f-seek')
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()['follow_start_us'] == 2000000
        delivered = sync(client, snapshot(boot_id='boot2', supports_locate=True, supports_follow=True,
                                          supports_follow_seek=True, snapshot_sequence=10,
                                          active=True, session_id=session, lease_ms=3000)).json()
        assert delivered['command']['follow_start_us'] == 2000000

