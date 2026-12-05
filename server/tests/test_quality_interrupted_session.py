import json
from pathlib import Path
import pytest
from app.quality_service import QualityService, QualityError, CONTROL_LEASE_S


def test_device_interruption_ends_even_browser_renewed_session(tmp_path):
    clock = [100.0]
    service = QualityService(tmp_path / 'quality.db', clock=lambda: clock[0])
    service.bind('alice', 'pf0f5bd7685dc')
    snapshot = json.loads((Path(__file__).parent / 'fixtures/quality-snapshot.json').read_text())
    snapshot.update(session_id='', interrupted=False, active=False)
    service.sync('pf0f5bd7685dc', snapshot)
    command = service.command('alice', 'pf0f5bd7685dc', 'controller',
        {'action':'start', 'request_id':'start-network-test', 'boot_id':snapshot['boot_id']})
    session = command['session_id']
    service.command('alice', 'pf0f5bd7685dc', 'controller', {'action':'renew','session_id':session})
    snapshot = dict(snapshot)
    snapshot.update(snapshot_sequence=snapshot['snapshot_sequence']+1, session_id=session,
                    interrupted=True, active=False, ack_id=command['id'], ack_status='executed')
    reply = service.sync('pf0f5bd7685dc', snapshot)
    assert reply['lease_ms'] == 0 and reply['session_id'] == '' and reply['command'] is None
    with pytest.raises(QualityError):
        service.command('alice', 'pf0f5bd7685dc', 'controller', {'action':'renew','session_id':session})


def test_bounded_renewal_gap_keeps_acknowledged_session_then_expires(tmp_path):
    clock = [100.0]
    service = QualityService(tmp_path / 'quality.db', clock=lambda: clock[0])
    device = 'pf0f5bd7685dc'
    service.bind('alice', device)
    snapshot = json.loads((Path(__file__).parent / 'fixtures/quality-snapshot.json').read_text())
    snapshot.update(session_id='', interrupted=False, active=False, ack_id=0, ack_status='none')
    service.sync(device, snapshot)
    command = service.command('alice', device, 'controller',
        {'action': 'start', 'request_id': 'bounded-gap', 'boot_id': snapshot['boot_id']})
    session = command['session_id']
    # Device fetches start, then acknowledges. Renew never overwrites the queued command.
    for tick in range(1, 241):
        clock[0] = 100.0 + tick * 0.5
        # Simulate one lost browser request and a 1.2s abort budget: recovery
        # remains inside the control lease, with device sync still alive.
        if tick % 20 not in (1, 2, 3):
            service.command('alice', device, 'controller',
                {'action': 'renew', 'session_id': session})
        snapshot = dict(snapshot, snapshot_sequence=snapshot['snapshot_sequence'] + 1)
        if tick > 1:
            snapshot.update(session_id=session, active=True, ack_id=command['id'], ack_status='executed')
        reply = service.sync(device, snapshot)
        assert reply['session_id'] == session and 0 < reply['lease_ms'] <= CONTROL_LEASE_S * 1000
        if tick == 1:
            assert reply['command']['id'] == command['id']
        else:
            assert reply['command'] is None
            assert service.status('alice', device, 'controller')['device_confirmed']
    # An actual lost browser is not hidden by this recovery: no resurrection.
    clock[0] += CONTROL_LEASE_S
    snapshot = dict(snapshot, snapshot_sequence=snapshot['snapshot_sequence'] + 1)
    reply = service.sync(device, snapshot)
    assert reply['lease_ms'] == 0 and reply['session_id'] == ''
    with pytest.raises(QualityError, match='no_session'):
        service.command('alice', device, 'controller', {'action': 'renew', 'session_id': session})


def test_previous_interruption_does_not_cancel_pending_start(tmp_path):
    service = QualityService(tmp_path / 'quality.db', clock=lambda: 100.0)
    device = 'pf0f5bd7685dc'
    service.bind('alice', device)
    snapshot = json.loads((Path(__file__).parent / 'fixtures/quality-snapshot.json').read_text())
    snapshot.update(session_id='', interrupted=True, active=False, ack_id=0, ack_status='none')
    service.sync(device, snapshot)
    command = service.command('alice', device, 'controller',
        {'action': 'start', 'request_id': 'restart', 'boot_id': snapshot['boot_id']})
    snapshot = dict(snapshot)
    snapshot.update(snapshot_sequence=snapshot['snapshot_sequence'] + 1,
                    session_id=command['session_id'])
    reply = service.sync(device, snapshot)
    assert reply['lease_ms'] > 0
    assert reply['command']['id'] == command['id']
    service.command('alice', device, 'controller',
                    {'action': 'renew', 'session_id': command['session_id']})
