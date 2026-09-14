import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pydantic import ValidationError
from app.quality_api import LiveInput


def test_live_input_accepts_unknown_and_independent_pedals():
    data = LiveInput.model_validate(dict(epoch=1, sequence=4, sample_age_ms=23, pedals=[127, 0, -1]))
    assert data.model_dump()['pedals'] == [127, 0, -1]


@pytest.mark.parametrize('changes', [dict(pedals=[128, 0, -1]), dict(pedals=[True, 0, -1]),
    dict(pedals=[0, 0]), dict(epoch=-1), dict(sample_age_ms=-1), dict(sequence=1.5)])
def test_live_input_rejects_invalid_device_values(changes):
    data = dict(epoch=1, sequence=4, sample_age_ms=23, pedals=[127, 0, -1])
    data.update(changes)
    with pytest.raises(ValidationError):
        LiveInput.model_validate(data)
