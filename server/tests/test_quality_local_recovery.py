"""Recovery contracts for local runs; no transport outcome proves physical darkness."""
import pytest

from test_quality_api import Clock, DEVICE, snapshot
from app.quality_api import Command, Snapshot
from app.quality_service import (DELIVERY_WINDOW_S, LOCAL_END_MARGIN_S, LOCAL_RUN_S, QualityError,
                                 QualityService)


@pytest.fixture
def local_device(tmp_path):
    clock = Clock()
    service = QualityService(tmp_path / 'local-recovery.db', clock)
    service.bind('alice', DEVICE)
    report = snapshot(supports_local_test=True, supports_brightness=True,
                      supports_breath=True, input_connected=True)

    def sync(**changes):
        report.update(changes)
        report['snapshot_sequence'] += 1
        return service.sync(DEVICE, Snapshot.model_validate(report).model_dump())

    def command(action, *, owner='alice', controller='original-login', **changes):
        state = service.state(DEVICE)
        body = dict(action=action, request_id=f'request-{state["sequence"] + 1}',
                    boot_id=state['boot_id'], session_id=state['session_id'])
        body.update(changes)
        return service.command(owner, DEVICE, controller,
                               Command.model_validate(body).model_dump())

    sync()
    return service, clock, command, sync


@pytest.mark.parametrize('response_received', [False, True], ids=['lost-response', 'late-response'])
def test_unexecuted_local_start_releases_session_after_fresh_idle_evidence(local_device,
                                                                        response_received):
    service, clock, command, sync = local_device
    start = command('start', local_test=True)
    delivery = sync()
    assert delivery['command']['id'] == start['id']

    # No device ACK: the response was lost, or arrived past its command deadline.
    # quality_link_apply still adopts the response session in the latter case.
    clock.advance(DELIVERY_WINDOW_S + 1)
    reply = sync(session_id=start['session_id'] if response_received else '',
                 active=False, local_test=False, local_remaining_ms=0,
                 ack_id=0, ack_status='none')
    assert reply['command'] is None, 'An expired start must not be delivered again'

    # Be deliberately conservative: beyond both the delivery window and the
    # entire permitted run, require fresh device evidence, not a timer-only stop.
    clock.advance(65)
    sync(session_id=reply['session_id'], active=False, local_test=False,
         local_remaining_ms=0, ack_id=0, ack_status='none')
    state = service.status('alice', DEVICE, 'original-login')
    assert state['session_id'] is None, 'Undelivered start permanently retained the controller'
    assert state['command']['status'] != 'executed'
    assert command('start', local_test=True)['status'] == 'queued'


def test_missing_start_ack_does_not_claim_stopped_while_device_may_run(local_device):
    service, clock, command, sync = local_device
    start = command('start', local_test=True)
    assert sync()['command']['id'] == start['id']

    # This response MAY have executed; its ACK and all later reports are missing.
    # Browser lease expiry must not turn that uncertainty into a stopped session.
    clock.advance(4)
    state = service.status('alice', DEVICE, 'original-login')
    assert not state['online']
    assert state['session_id'] == start['session_id']
    assert state['session_ended'] is None
    assert state['execution_unknown'], 'Missing ACK is not evidence that local start failed'
    assert state['command']['status'] != 'executed'

    # Reconnection confirms the run; it must remain the same run, not a new start.
    reply = sync(session_id=start['session_id'], active=True, local_test=True,
                 mode='echo', local_remaining_ms=56000,
                 ack_id=start['id'], ack_status='executed')
    assert reply['command'] is None
    state = service.status('alice', DEVICE, 'original-login')
    assert state['session_id'] == start['session_id']
    assert state['device_confirmed']


def begin_confirmed_local(command, sync):
    start = command('start', local_test=True)
    assert sync()['command']['id'] == start['id']
    sync(session_id=start['session_id'], active=True, local_test=True, mode='echo',
         local_remaining_ms=59000, ack_id=start['id'], ack_status='executed')
    return start


def test_device_owner_new_controller_can_stop_local_run(local_device):
    service, clock, command, sync = local_device
    start = begin_confirmed_local(command, sync)
    clock.advance(4)
    stop = command('stop', controller='new-login')
    assert stop['status'] == 'queued'
    assert stop['online'] is False
    state = service.status('alice', DEVICE, 'new-login')
    assert state['execution_unknown'], 'Accepted offline stop is not an execution receipt'
    reply = sync(local_remaining_ms=55000)
    assert reply['command']['action'] == 'stop'
    assert reply['command']['id'] == stop['id']
    sync(session_id=reply['session_id'], active=False, mode='off', local_remaining_ms=0,
         ack_id=stop['id'], ack_status='executed')
    assert service.status('alice', DEVICE)['command']['status'] == 'executed'
    assert stop['id'] > start['id']


def test_other_account_cannot_stop_or_replace_owned_local_run(local_device):
    service, _, command, sync = local_device
    start = begin_confirmed_local(command, sync)
    for action in ('stop', 'start'):
        with pytest.raises(QualityError, match='^device_forbidden$'):
            command(action, owner='bob', controller='other-account')
    # Controller recovery must be stop-only, not an implicit takeover of modes.
    with pytest.raises(QualityError, match='^controller_busy$'):
        command('mode', controller='new-login', mode='echo')
    state = service.status('alice', DEVICE, 'original-login')
    assert state['session_id'] == start['session_id']
    assert state['command']['id'] == start['id']


def test_lost_start_window_is_fixed_and_requires_fresh_idle_evidence(local_device):
    service, clock, command, sync = local_device
    start = command('start', local_test=True)
    clock.advance(1)
    assert sync()['command']['id'] == start['id']
    clock.advance(1)
    assert sync()['command']['id'] == start['id']
    # queued_at + window + run - 1: still inside the latest possible finish.
    clock.advance(DELIVERY_WINDOW_S + LOCAL_RUN_S - 3)
    sync(active=False, mode='off', local_remaining_ms=0, ack_id=0)
    assert service.status('alice', DEVICE)['session_id'] == start['session_id']
    clock.advance(2)  # queued_at + window + run + 1; retransmission must not shift the window.
    assert service.status('alice', DEVICE)['session_id'] == start['session_id']
    # Replaying the old snapshot is not fresh device evidence.
    old = dict(service.status('alice', DEVICE)['snapshot'])
    with pytest.raises(QualityError, match='^stale_snapshot$'):
        service.sync(DEVICE, old)
    assert service.status('alice', DEVICE)['session_id'] == start['session_id']
    sync(active=False, mode='off', local_remaining_ms=0, ack_id=0)
    assert service.status('alice', DEVICE)['session_id'] is None


def test_active_report_beyond_possible_finish_is_not_treated_as_stopped(local_device):
    service, clock, command, sync = local_device
    start = begin_confirmed_local(command, sync)
    clock.advance(65)
    sync(active=True, local_remaining_ms=0)
    state = service.status('alice', DEVICE)
    assert state['session_id'] == start['session_id']
    assert state['session_ended'] is None


def test_offline_stop_preserves_uncertainty_when_start_ack_was_lost(local_device):
    service, clock, command, sync = local_device
    start = command('start', local_test=True)
    assert sync()['command']['id'] == start['id']
    # The device may have started but no active snapshot has reached the server.
    clock.advance(4)
    assert service.status('alice', DEVICE)['execution_unknown']
    stop = command('stop', controller='new-login')
    assert stop['status'] == 'queued' and not stop['online']
    state = service.status('alice', DEVICE)
    assert state['execution_unknown'], 'Queued stop erased uncertainty about an unacknowledged start'
    assert state['command']['status'] == 'queued'


@pytest.mark.parametrize('ack_status', ['executed', 'rejected'])
def test_stop_ack_controls_release_without_allowing_pending_stop_overwrite(local_device, ack_status):
    service, clock, command, sync = local_device
    start = command('start', local_test=True)
    assert sync()['command']['id'] == start['id']
    clock.advance(4)
    stop = command('stop', controller='new-login')
    ended = service.status('alice', DEVICE)['session_ended']
    reply = sync(active=False, mode='off', local_remaining_ms=0)
    assert reply['command']['id'] == stop['id']
    with pytest.raises(QualityError, match='^controller_busy$'):
        command('start', controller='new-login', local_test=True)
    assert service.status('alice', DEVICE)['command']['id'] == stop['id']
    sync(session_id=reply['session_id'], ack_id=stop['id'], ack_status=ack_status)
    state = service.status('alice', DEVICE)
    assert state['session_ended'] == ended
    assert state['session_id'] is None
    assert state['command']['status'] == ack_status
    if ack_status == 'executed':
        assert not state['execution_unknown']
        assert command('start', controller='new-login', local_test=True)['status'] == 'queued'
    else:
        assert state['execution_unknown']
        with pytest.raises(QualityError, match='^controller_busy$'):
            command('start', controller='new-login', local_test=True)
        assert service.status('alice', DEVICE)['command']['id'] == stop['id']


def test_pending_stop_requires_fresh_idle_after_window_without_reending_session(local_device):
    service, clock, command, sync = local_device
    command('start', local_test=True)
    sync()
    clock.advance(4)
    stop = command('stop', controller='new-login')
    ended = service.status('alice', DEVICE)['session_ended']
    clock.advance(DELIVERY_WINDOW_S + LOCAL_RUN_S)  # beyond the latest possible finish
    state = service.status('alice', DEVICE)
    assert state['execution_unknown'], 'Offline time alone must not clear possible execution'
    assert state['session_ended'] == ended
    reply = sync(active=False, local_remaining_ms=0, mode='off')
    assert reply['command']['id'] == stop['id']
    state = service.status('alice', DEVICE)
    assert not state['execution_unknown']
    assert state['session_ended'] == ended
    sync()
    assert service.status('alice', DEVICE)['session_ended'] == ended
    assert command('start', controller='new-login', local_test=True)['status'] == 'queued'


def test_new_device_boot_clears_possible_execution_and_redelivers_stop(local_device):
    service, clock, command, sync = local_device
    command('start', local_test=True)
    sync()
    clock.advance(4)
    stop = command('stop', controller='new-login')
    assert service.status('alice', DEVICE)['execution_unknown']
    reply = sync(boot_id='boot2', active=False, mode='off', local_remaining_ms=0)
    assert reply['command']['id'] == stop['id']
    assert not service.status('alice', DEVICE)['execution_unknown']
    assert command('start', controller='new-login', local_test=True)['status'] == 'queued'


def test_stop_queued_after_backend_restart_survives_first_sync(local_device):
    service, clock, command, sync = local_device
    start = begin_confirmed_local(command, sync)
    restarted = QualityService(service.path, clock)
    assert restarted.status('alice', DEVICE)['boot_id'] is None
    stop = restarted.command('alice', DEVICE, 'new-login',
                             Command(action='stop', request_id='restart-stop').model_dump())
    assert stop['status'] == 'queued'
    assert stop['online'] is False
    assert stop['id'] > start['id'], 'Durable command sequence must survive restart'

    clock.advance(4)
    report = snapshot(snapshot_sequence=100, session_id=start['session_id'],
                      active=True, local_test=True, supports_local_test=True,
                      mode='echo', local_remaining_ms=55000,
                      ack_id=start['id'], ack_status='executed')
    reply = restarted.sync(DEVICE, Snapshot.model_validate(report).model_dump())
    assert reply['command'] is not None, 'First post-restart boot observation discarded stop'
    assert reply['command']['action'] == 'stop'
    assert reply['command']['id'] == stop['id']
    assert restarted.status('alice', DEVICE)['command']['status'] == 'queued'

    report.update(snapshot_sequence=101, session_id=reply['session_id'], active=False,
                  mode='off', local_remaining_ms=0, ack_id=stop['id'], ack_status='executed')
    restarted.sync(DEVICE, Snapshot.model_validate(report).model_dump())
    state = restarted.status('alice', DEVICE)
    assert state['command']['status'] == 'executed'
    assert state['snapshot']['active'] is False


def test_lost_start_ack_and_vanished_device_release_after_the_local_cap(local_device):
    # 0924: the local start was delivered, its ACK was lost and the device never
    # synced again. Before, nothing but a fresh device report could release the
    # controller, so every new start returned controller_busy until a reboot.
    service, clock, command, sync = local_device
    start = command('start', local_test=True)
    assert sync()['command']['id'] == start['id']
    cap = DELIVERY_WINDOW_S + LOCAL_RUN_S + LOCAL_END_MARGIN_S  # from queued_at
    clock.advance(cap - 0.5)
    state = service.status('alice', DEVICE, 'original-login')
    assert state['session_id'] == start['session_id'], 'released while the run could still be lit'
    assert state['execution_unknown']
    clock.advance(1)
    state = service.status('alice', DEVICE, 'original-login')
    assert state['session_id'] is None and state['interrupted']
    assert not state['execution_unknown']
    assert state['command']['id'] == start['id'] and state['command']['status'] == 'expired'
    # The device comes back busy with nothing: the old start is never delivered late,
    # and a new start is accepted and delivered on its own.
    assert sync(active=False, mode='echo', local_remaining_ms=0)['command'] is None
    again = command('start', local_test=True)
    assert again['status'] == 'queued' and again['id'] > start['id']
    reply = sync()
    assert reply['command']['id'] == again['id'] and reply['session_id'] == again['session_id']


def test_confirmed_local_run_whose_device_vanished_releases_after_the_cap(local_device):
    service, clock, command, sync = local_device
    start = begin_confirmed_local(command, sync)
    clock.advance(DELIVERY_WINDOW_S + LOCAL_RUN_S + LOCAL_END_MARGIN_S - 0.5)
    assert service.status('alice', DEVICE)['session_id'] == start['session_id']
    clock.advance(1)
    state = service.status('alice', DEVICE)
    assert state['session_id'] is None and state['interrupted']
    sync(active=False, mode='off', local_remaining_ms=0)
    assert command('start', local_test=True)['status'] == 'queued'


def test_online_device_still_reporting_active_past_the_cap_keeps_the_session(local_device):
    # Timer-only release is for a silent device. One that is online and says it is
    # still running is taken at its word; the owner can still stop it.
    service, clock, command, sync = local_device
    start = begin_confirmed_local(command, sync)
    clock.advance(DELIVERY_WINDOW_S + LOCAL_RUN_S + LOCAL_END_MARGIN_S + 1)
    sync(active=True, local_remaining_ms=0)
    assert service.status('alice', DEVICE)['session_id'] == start['session_id']
    with pytest.raises(QualityError, match='^controller_busy$'):
        command('start', controller='new-login', local_test=True)


def test_vanished_device_past_the_cap_is_reported_as_ended_and_dark(local_device):
    # 0924 follow-up: after the timer release the page still said "may still be lit"
    # from the device's last report. Past the hard cap the lights are certainly off.
    service, clock, command, sync = local_device
    begin_confirmed_local(command, sync)
    clock.advance(DELIVERY_WINDOW_S + LOCAL_RUN_S + LOCAL_END_MARGIN_S - 0.5)
    state = service.status('alice', DEVICE)
    assert not state['local_ended_by_cap'] and state['execution_unknown']
    clock.advance(1)
    state = service.status('alice', DEVICE)
    assert state['local_ended_by_cap'] and not state['execution_unknown']
    sync(active=False, mode='off', local_remaining_ms=0)
    assert not service.status('alice', DEVICE)['local_ended_by_cap']
