import pytest

from music_service import require_runtime


@pytest.mark.parametrize('version', [(3, 9, 25), (3, 10, 19)])
def test_old_runtime_rejected(version):
    with pytest.raises(RuntimeError, match='requires Python 3.11'):
        require_runtime(version)


@pytest.mark.parametrize('version', [(3, 11, 0), (3, 13, 0)])
def test_supported_runtime_accepted(version):
    require_runtime(version)
