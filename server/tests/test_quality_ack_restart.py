import json
from pathlib import Path
from app.quality_service import QualityService


def test_restart_stale_ack_cannot_execute_undelivered_calibration(tmp_path):
    path = tmp_path/'quality.db'
    device = 'pf0f5bd7685dc'
    service = QualityService(path, clock=lambda: 100.0)
    service.bind('alice', device)
    s = json.loads((Path(__file__).parent/'fixtures/quality-snapshot.json').read_text())
    s.update(session_id='old-session', active=False, interrupted=False, ack_id=2, ack_status='executed', supports_calibration=True)
    service.sync(device, s)
    start = service.command('alice', device, 'c', dict(action='start', request_id='start-1', boot_id=s['boot_id']))
    assert start['id'] > 2
    s = dict(s, snapshot_sequence=s['snapshot_sequence']+1)
    assert service.sync(device, s)['command']['id'] == start['id']
    s = dict(s, snapshot_sequence=s['snapshot_sequence']+1, session_id=start['session_id'], ack_id=start['id'], active=True)
    service.sync(device, s)
    config = dict(anchors=[175,95,0], offsets=[0]*88, width=4)
    command = service.command('alice', device, 'c', dict(action='calibrate', request_id='cal-1', boot_id=s['boot_id'], session_id=start['session_id'], calibration=config))
    s = dict(s, snapshot_sequence=s['snapshot_sequence']+1, ack_id=command['id'], session_id='old-session')
    assert service.sync(device, s)['command']['id'] == command['id']
    assert service.state(device)['command']['status'] == 'queued'
    s = dict(s, snapshot_sequence=s['snapshot_sequence']+1, session_id=start['session_id'])
    assert service.sync(device, s)['command'] is None
    assert service.state(device)['command']['status'] == 'executed'
    s = dict(s, snapshot_sequence=s['snapshot_sequence']+1)
    service.sync(device, s)
    service = QualityService(path, clock=lambda: 100.0)
    service.sync(device, dict(s, active=False, ack_id=0))
    new = service.command('alice', device, 'c', dict(action='start', request_id='start-2', boot_id=s['boot_id']))
    assert new['id'] > command['id']
