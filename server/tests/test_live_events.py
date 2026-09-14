import pytest
from pydantic import ValidationError
from app.quality_api import LiveEvents, LightCalibration


def test_calibration_geometry_validation():
    config = dict(anchors=[175.0, 95.0, 0.0], offsets=[0.0] * 88, width=4)
    assert LightCalibration.model_validate(config).width == 4
    for anchors in ([175.0, 175.0, 0.0], [175.0, float('nan'), 0.0], [176.0, 95.0, 0.0]):
        with pytest.raises(ValidationError):
            LightCalibration.model_validate(dict(config, anchors=anchors))


def test_calibration_requires_capability_and_is_delivered_in_owned_session(tmp_path):
    import json
    from pathlib import Path
    from app.quality_service import QualityService, QualityError
    service = QualityService(tmp_path / 'quality.db', clock=lambda: 100.0)
    device = 'pf0f5bd7685dc'
    service.bind('alice', device)
    snapshot = json.loads((Path(__file__).parent / 'fixtures/quality-snapshot.json').read_text())
    snapshot.update(session_id='', interrupted=False, active=False, ack_id=0, ack_status='none')
    service.sync(device, snapshot)
    start = service.command('alice', device, 'controller',
        dict(action='start', request_id='start-calibration', boot_id=snapshot['boot_id']))
    config = dict(anchors=[175.0, 95.0, 0.0], offsets=[0.0]*88, width=4)
    body = dict(action='calibrate', request_id='calibration-one', boot_id=snapshot['boot_id'],
                session_id=start['session_id'], calibration=config)
    with pytest.raises(QualityError, match='firmware_incompatible'):
        service.command('alice', device, 'controller', body)
    snapshot = dict(snapshot, supports_calibration=True, snapshot_sequence=snapshot['snapshot_sequence']+1)
    service.sync(device, snapshot)
    command = service.command('alice', device, 'controller', body)
    assert command['status'] == 'queued'
    snapshot = dict(snapshot, snapshot_sequence=snapshot['snapshot_sequence']+1)
    reply = service.sync(device, snapshot)
    assert reply['command']['calibration'] == config
    assert reply['command']['action'] == 'calibrate'


def payload():
    return dict(epoch=1, sequence=2, sampled_us=500000, connected=True, overflow=False,
                held=[], events=[dict(sequence=1, time_us=100000, note=60, velocity=80),
                                 dict(sequence=2, time_us=220000, note=60, velocity=0)])


def test_short_note_and_bounded_retransmission():
    value = payload()
    parsed = LiveEvents.model_validate(value)
    assert parsed.events[1].time_us - parsed.events[0].time_us == 120000
    assert LiveEvents.model_validate(value) == parsed


@pytest.mark.parametrize('change', ['order', 'future', 'disconnected', 'duplicate', 'oversized'])
def test_invalid_event_stream_rejected(change):
    value = payload()
    if change == 'order': value['events'].reverse()
    if change == 'future': value['events'][1]['time_us'] = 500001
    if change == 'disconnected': value['connected'] = False
    if change == 'duplicate': value['held'] = [60, 60]
    if change == 'oversized': value['events'] *= 65
    with pytest.raises(ValidationError):
        LiveEvents.model_validate(value)
