import pytest
from fastapi.testclient import TestClient
from music_service import build_parser, configured_app


def arguments(root, *extra):
    return build_parser().parse_args(['--data-dir', str(root), '--origin', 'http://127.0.0.1:19317', *extra])


def test_default_service_has_no_seed_accounts_or_simulation(tmp_path):
    app = configured_app(arguments(tmp_path))
    with app.state.accounts.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM music_users').fetchone()[0] == 0
    assert not any('/simulation/' in route.path for route in app.routes)
    with TestClient(app) as client:
        assert client.get('/music-ui/').status_code == 200
        assert client.get('/music-ui/style.css').status_code == 200
        assert client.get('/music/v1/scores').status_code == 401


def test_simulation_is_explicit(tmp_path):
    app = configured_app(arguments(tmp_path, '--simulation'))
    assert any('/simulation/' in route.path for route in app.routes)


@pytest.mark.parametrize('port', ['0', '80', '65536'])
def test_invalid_port_rejected_before_database_creation(tmp_path, port):
    with pytest.raises(ValueError, match='music_port_out_of_range'):
        configured_app(arguments(tmp_path, '--port', port))
    assert not list(tmp_path.iterdir())


def test_data_directory_is_explicit_and_preexisting(tmp_path):
    with pytest.raises(ValueError, match='must_be_absolute'):
        configured_app(arguments('relative'))
    with pytest.raises(ValueError, match='must_exist'):
        configured_app(arguments(tmp_path / 'missing'))
