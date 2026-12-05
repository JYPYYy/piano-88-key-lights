import copy
import json
from pathlib import Path
import pytest
from pydantic import ValidationError
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.quality_api import Snapshot

FIELDS = ('held', 'complete', 'value', 'presses', 'releases', 'messages')

def fixture():
    return json.loads((Path(__file__).parent / 'fixtures/quality-snapshot.json').read_text())

def compact(body):
    body = copy.deepcopy(body)
    for name in ('keys', 'pedals'):
        body[name] = [[item[field] for field in FIELDS] for item in body[name]]
    return body

def test_compact_preserves_every_field_and_reduces_payload():
    original = fixture()
    packed = compact(original)
    assert Snapshot.model_validate(packed).model_dump() == {
        **original, 'input_connected': None, 'supports_locate': False, 'live_input': None, 'live_events': None, 'supports_calibration': False, 'supports_follow': False, 'supports_follow_seek': False, 'follow': None,
        'supports_local_test': False, 'supports_brightness': False, 'supports_breath': False,
        'local_test': False, 'local_remaining_ms': 0, 'brightness': 12, 'actual_brightness': 0, 'supports_calibration_preview': False,
        'calibration_preview': False, 'software_timing': None}
    assert len(json.dumps(packed)) < len(json.dumps(original)) / 2

@pytest.mark.parametrize('connected', [True, False])
def test_usb_connection_is_preserved(connected):
    body = fixture()
    body['input_connected'] = connected
    assert Snapshot.model_validate(compact(body)).input_connected is connected

@pytest.mark.parametrize('row', [[], [False]*5, [False]*7,
    [0, False, 0, 0, 0, 0], [False, False, 128, 0, 0, 0],
    [False, False, 0, -1, 0, 0], [False, False, 0, '1', 0, 0]])
def test_compact_does_not_bypass_strict_validation(row):
    packed = compact(fixture())
    packed['keys'][0] = row
    with pytest.raises(ValidationError):
        Snapshot.model_validate(packed)
