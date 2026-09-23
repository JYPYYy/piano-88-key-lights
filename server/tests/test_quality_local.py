"""Local execution is device-owned; transport expiry must never imply stopped."""
import pytest
from pydantic import ValidationError
from test_quality_api import Clock, snapshot, DEVICE
from app.quality_service import QualityService, QualityError, DELIVERY_WINDOW_S, CONTROL_LEASE_S
from app.quality_api import Command, Snapshot


def setup(tmp_path):
    clock = Clock()
    service = QualityService(tmp_path / 'local.db', clock)
    service.bind('alice', DEVICE)
    body = snapshot(supports_local_test=True, supports_brightness=True,
                    supports_breath=True, supports_locate=True, supports_calibration_preview=True)
    service.sync(DEVICE, dict(body))
    def command(action, **kw):
        state = service.state(DEVICE)
        payload = dict(action=action, request_id=str(state['sequence'] + 1),
                       boot_id='boot1', session_id=state['session_id'], **kw)
        return service.command('alice', DEVICE, 'browser', Command.model_validate(payload).model_dump())
    def sync(**kw):
        body.update(snapshot_sequence=body['snapshot_sequence'] + 1)
        body.update(kw)
        return service.sync(DEVICE, dict(body))
    return service, clock, command, sync


def test_local_offline_is_unknown_not_stopped_and_update_does_not_restart(tmp_path):
    service, clock, command, sync = setup(tmp_path)
    start = command('start', local_test=True)
    assert sync()['command']['local_test'] is True
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed', local_test=True)
    mode = command('mode', mode='breath')
    assert sync()['command']['mode'] == 'breath'
    sync(mode='breath', ack_id=mode['id'], local_remaining_ms=60000)
    clock.advance(4)
    state = service.status('alice', DEVICE, 'browser')
    assert state['session_id'] == start['session_id']
    assert state['execution_unknown'] and not state['online']
    sync(local_remaining_ms=56000)
    level = command('brightness', brightness=0)
    assert level['action'] == 'brightness' and 'brightness' in level
    delivered = sync()['command']
    assert delivered['action'] == 'brightness' and delivered['brightness'] == 0
    clock.advance(61)
    assert service.status('alice', DEVICE)['session_id'] == start['session_id']
    stopped = command('stop')
    assert stopped['action'] == 'stop'
    assert service.status('alice', DEVICE)['execution_unknown']
    sync(active=False, mode='off', local_remaining_ms=0, ack_id=stopped['id'], interrupted=True)
    assert service.status('alice', DEVICE)['session_id'] is None


def test_local_delivery_expiry_and_stop_survive_offline(tmp_path):
    service, clock, command, sync = setup(tmp_path)
    command('start', local_test=True)
    clock.advance(CONTROL_LEASE_S)
    assert sync()['command'] is None
    assert service.state(DEVICE)['session_id'] is None
    stop = command('stop')
    clock.advance(90)
    assert sync()['command']['id'] == stop['id']


def test_local_mode_restrictions_and_legacy_defaults(tmp_path):
    service, clock, command, sync = setup(tmp_path)
    command('start', local_test=True)
    for mode in ('follow', 'solid', 'random', 'random_color'):
        with pytest.raises(QualityError):
            command('mode', mode=mode)
    with pytest.raises(QualityError):
        command('start', local_test=True)
    old = Snapshot.model_validate(snapshot())
    assert not old.local_test and not old.supports_brightness and old.local_remaining_ms == 0
    assert old.brightness == 12 and old.actual_brightness == 0
    assert not Command(action='start').local_test
    for body in ({'action':'brightness'}, {'action':'brightness','brightness':13},
                 {'action':'brightness','brightness':True}, {'action':'mode','local_test':True},
                 {'action':'brightness','brightness':3,'mode':'echo'}):
        with pytest.raises(ValidationError):
            Command.model_validate(body)
    for field, value in (('local_remaining_ms',60001), ('actual_brightness',13), ('local_test',1)):
        with pytest.raises(ValidationError):
            Snapshot.model_validate(snapshot(**{field:value}))


def test_retransmit_has_diminishing_deadline_and_does_not_revive(tmp_path):
    service, clock, command, sync = setup(tmp_path)
    start = command('start', local_test=True)
    sync()
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed', local_test=True)
    mode = command('mode', mode='echo')
    assert sync()['command']['deadline_ms'] == 3000
    # Inside a sync-timeout burst the per-delivery deadline stays at the firmware cap.
    clock.advance(2)
    assert sync()['command']['deadline_ms'] == 3000
    # It only diminishes over the last seconds of the delivery window.
    clock.advance(DELIVERY_WINDOW_S - 3)
    assert sync()['command']['deadline_ms'] == 1000
    clock.advance(1)
    assert sync()['command'] is None
    assert service.state(DEVICE)['command']['status'] == 'expired'
    clock.advance(1)
    assert sync()['command'] is None


def test_preview_requires_local_locate_and_restore_has_no_payload(tmp_path):
    service, clock, command, sync = setup(tmp_path)
    start = command('start', local_test=True)
    sync()
    assert not service.state(DEVICE)['local_execution']
    sync(active=True, local_test=True, mode='echo', session_id=start['session_id'],
         ack_id=start['id'], ack_status='executed', local_remaining_ms=59999)
    assert service.state(DEVICE)['local_execution']
    calibration = {'anchors':[175.0,95.0,0.0], 'offsets':[0.0]*88, 'width':4}
    with pytest.raises(QualityError):
        command('calibration_preview', calibration=calibration)
    command('mode', mode='locate', targets=[60])
    sync(mode='locate')
    preview = command('calibration_preview', calibration=calibration)
    assert sync()['command']['calibration'] == calibration
    sync(ack_id=preview['id'], calibration_preview=True)
    restore = command('calibration_restore')
    assert sync()['command']['action'] == 'calibration_restore'
    assert restore['action'] == 'calibration_restore'
    with pytest.raises(ValidationError):
        Command(action='calibration_restore', calibration=calibration)
    command('mode', mode='key_scan')
    with pytest.raises(ValidationError):
        Snapshot.model_validate(snapshot(software_timing={'rmt_last_us':-1}))


def test_normal_lease_and_local_boot_restart(tmp_path):
    service, clock, command, sync = setup(tmp_path)
    command('start')
    with pytest.raises(QualityError):
        command('mode', mode='breath')
    clock.advance(CONTROL_LEASE_S)
    assert service.status('alice', DEVICE)['session_id'] is None
    sync()
    command('start', local_test=True)
    sync(boot_id='boot2')
    assert service.state(DEVICE)['session_id'] is None
    restarted = QualityService(service.path, clock)
    assert restarted.state(DEVICE)['session_id'] is None
