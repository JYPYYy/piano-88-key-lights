"""A burst of device sync timeouts must not eat a live remote session or its commands.

0913 night: status=-4 sync timeouts (~2.2 s each) came in runs; with a 3 s delivery
window the "start" command expired before the device could fetch it. The firmware
now keeps its lease for LINK_GRACE_S after the last successful sync; the server keeps
a queued command deliverable for the same window while the browser still holds the
session. Beyond it the command expires and is never delivered late.

0923: the phone running the browser is often on the same bad Wi-Fi as the piano, so
the browser<->server leg (CONTROL_LEASE_S) needs the same burst tolerance as the
device<->server leg above. Grace is measured from the browser's last successful
renewal reaching the server, mirroring the firmware/LINK_GRACE_S shape.
"""
from test_quality_api import Clock, DEVICE, snapshot
from app.quality_api import Command, Snapshot
import pytest

from app.quality_service import (CONTROL_LEASE_S, DELIVERY_WINDOW_S, LINK_GRACE_S, OFFLINE_AFTER_S,
                                 QualityError, QualityService)

BURST_S = 3 * 2.7  # three consecutive 2.2 s timeouts with the 0.5 s sync period


def setup(tmp_path):
    clock = Clock()
    service = QualityService(tmp_path / 'burst.db', clock)
    service.bind('alice', DEVICE)
    body = snapshot(supports_locate=True, input_connected=True)

    def sync(**changes):
        body.update(changes)
        body['snapshot_sequence'] += 1
        return service.sync(DEVICE, Snapshot.model_validate(body).model_dump())

    def command(action, **changes):
        state = service.state(DEVICE)
        payload = dict(action=action, request_id=f'r{state["sequence"] + 1}',
                       boot_id='boot1', session_id=state['session_id'], **changes)
        return service.command('alice', DEVICE, 'browser', Command.model_validate(payload).model_dump())

    def browser_holds_session(seconds):
        # The page renews every 0.5 s over its own (healthy) connection.
        steps = int(seconds / 0.5)
        for _ in range(steps):
            clock.advance(0.5)
            assert command('renew')['status'] == 'renewed'
        clock.advance(seconds - steps * 0.5)

    sync()
    return service, clock, command, sync, browser_holds_session


def test_windows_match_the_firmware_grace():
    assert DELIVERY_WINDOW_S == LINK_GRACE_S == CONTROL_LEASE_S == 10.0
    assert BURST_S < LINK_GRACE_S


def test_start_survives_a_burst_and_is_delivered_once_the_link_recovers(tmp_path):
    service, clock, command, sync, hold = setup(tmp_path)
    start = command('start')
    hold(BURST_S)  # device cannot reach the server at all
    reply = sync()
    assert reply['command'] is not None, 'start expired during a sync-timeout burst'
    assert reply['command']['id'] == start['id'] and reply['command']['action'] == 'start'
    assert reply['lease_ms'] > 0 and reply['session_id'] == start['session_id']
    assert 0 < reply['command']['deadline_ms'] <= 3000
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed')
    state = service.status('alice', DEVICE, 'browser')
    assert state['device_confirmed'] and state['command']['status'] == 'executed'


def test_command_queued_mid_session_survives_a_burst(tmp_path):
    service, clock, command, sync, hold = setup(tmp_path)
    start = command('start')
    sync()
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed')
    locate = command('mode', mode='locate', color=[12, 12, 12], targets=[60])
    hold(BURST_S)
    reply = sync(active=True)
    assert reply['command']['id'] == locate['id'] and reply['command']['targets'] == [60]
    # The device's own lease rode out the burst, so the session is untouched.
    state = service.status('alice', DEVICE, 'browser')
    assert state['session_id'] == start['session_id'] and not state['interrupted']


def test_command_beyond_the_grace_expires_and_is_never_delivered_late(tmp_path):
    service, clock, command, sync, hold = setup(tmp_path)
    start = command('start')
    hold(DELIVERY_WINDOW_S)
    reply = sync()
    assert reply['command'] is None
    assert service.state(DEVICE)['command']['status'] == 'expired'
    assert service.state(DEVICE)['command']['id'] == start['id']
    clock.advance(1)
    assert sync()['command'] is None


def test_browser_renewal_survives_a_burst_of_lost_requests(tmp_path):
    # Mirror image of the device-leg burst tests above: this time the DEVICE syncs
    # fine throughout, but the BROWSER's own renew calls are the ones timing out
    # (same bad Wi-Fi on the phone). A burst under CONTROL_LEASE_S must not drop
    # the session, exactly like a device-side sync burst under LINK_GRACE_S.
    service, clock, command, sync, hold = setup(tmp_path)
    start = command('start')
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed')
    clock.advance(BURST_S)  # no renew reaches the server during the burst
    state = service.status('alice', DEVICE, 'browser')
    assert state['session_id'] == start['session_id'], 'a browser-leg burst under the grace dropped the session'
    assert not state['interrupted']
    renewed = command('renew')
    assert renewed['status'] == 'renewed', 'the link recovered; renewal must still land on the same session'


def test_grace_does_not_outlive_the_browser(tmp_path):
    # The grace covers the device link only. If the page stops renewing, the
    # control lease still ends after CONTROL_LEASE_S and nothing is delivered.
    service, clock, command, sync, hold = setup(tmp_path)
    command('start')
    clock.advance(CONTROL_LEASE_S + 1)
    reply = sync()
    assert reply['command'] is None and reply['lease_ms'] == 0 and reply['session_id'] == ''


def test_new_command_clicked_during_a_burst_is_queued_not_rejected_offline(tmp_path):
    # 0924: require_ready judged the device offline after OFFLINE_AFTER_S (3 s), so a
    # command the page sent in the middle of a sync-timeout burst was refused with
    # device_offline although the session and the device lease were both still alive.
    service, clock, command, sync, hold = setup(tmp_path)
    start = command('start')
    sync()
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed')
    hold(BURST_S / 2 + 1)  # device silent longer than OFFLINE_AFTER_S
    assert BURST_S / 2 + 1 > OFFLINE_AFTER_S
    state = service.status('alice', DEVICE, 'browser')
    assert not state['online'], 'the page still shows the device as offline after 3 s'
    locate = command('mode', mode='locate', color=[12, 12, 12], targets=[60])
    assert locate['status'] == 'queued'
    hold(BURST_S / 2 - 1)
    reply = sync(active=True)
    assert reply['command']['id'] == locate['id'] and reply['command']['targets'] == [60]
    assert 0 < reply['command']['deadline_ms'] <= 3000
    sync(active=True, ack_id=locate['id'], ack_status='executed')
    assert service.status('alice', DEVICE, 'browser')['command']['status'] == 'executed'


def test_command_clicked_during_a_burst_still_expires_and_is_never_late(tmp_path):
    service, clock, command, sync, hold = setup(tmp_path)
    start = command('start')
    sync()
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed')
    hold(LINK_GRACE_S - 1)
    locate = command('mode', mode='locate', color=[12, 12, 12], targets=[60])
    assert locate['status'] == 'queued'
    hold(DELIVERY_WINDOW_S)  # the link never came back inside the window
    reply = sync(active=False, interrupted=True)
    assert reply['command'] is None
    assert service.state(DEVICE)['command']['status'] == 'expired'


def test_past_the_grace_new_commands_are_refused_offline(tmp_path):
    service, clock, command, sync, hold = setup(tmp_path)
    start = command('start')
    sync()
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed')
    hold(LINK_GRACE_S + 0.5)
    with pytest.raises(QualityError, match='^device_offline$'):
        command('mode', mode='locate', color=[12, 12, 12], targets=[60])


def test_without_a_session_start_still_needs_a_device_seen_within_3s(tmp_path):
    service, clock, command, sync, hold = setup(tmp_path)
    clock.advance(OFFLINE_AFTER_S + 0.5)
    with pytest.raises(QualityError, match='^device_offline$'):
        command('start')


def test_accepts_commands_follows_the_same_rule_as_require_ready(tmp_path):
    # 0924 follow-up: the page greyed its buttons on `online` (3 s) although the
    # server still took commands for LINK_GRACE_S. `accepts_commands` comes from the
    # same reachable() as require_ready, so button state and acceptance agree.
    service, clock, command, sync, hold = setup(tmp_path)
    start = command('start')
    sync()
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed')
    hold(OFFLINE_AFTER_S + 1)  # 3~10 s silent
    state = service.status('alice', DEVICE, 'browser')
    assert not state['online'] and state['accepts_commands']
    assert command('mode', mode='locate', color=[12, 12, 12], targets=[60])['status'] == 'queued'
    hold(LINK_GRACE_S - OFFLINE_AFTER_S)  # now past 10 s
    state = service.status('alice', DEVICE, 'browser')
    assert not state['accepts_commands']
    with pytest.raises(QualityError, match='^device_offline$'):
        command('mode', mode='locate', color=[12, 12, 12], targets=[61])
