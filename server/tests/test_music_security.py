import sys
from pathlib import Path
from fastapi.testclient import TestClient
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.music_authenticated import create_authenticated_app

ORIGIN = 'https://music.test'
PASSWORD = 'synthetic-password-only'
RAW = bytes.fromhex('4d546864000000060000000101e04d54726b0000000d00903c5a8360803c0000ff2f00')

@pytest.fixture
def app(tmp_path):
    app = create_authenticated_app(tmp_path / 'library.db', tmp_path / 'accounts.db', origin=ORIGIN)
    app.state.accounts.add_user('alice', PASSWORD)
    app.state.accounts.add_user('bob', PASSWORD)
    return app


def login(c, username='alice'):
    r = c.post('/music/v1/login', json={'username': username, 'password': PASSWORD}, headers={'origin': ORIGIN})
    assert r.status_code == 200
    assert 'HttpOnly' in r.headers['set-cookie'] and 'Secure' in r.headers['set-cookie']
    return {'origin': ORIGIN, 'x-music-csrf': r.json()['csrf_token']}


def test_auth_real_cookie_confirm_logout(app):
    with TestClient(app, base_url=ORIGIN) as c:
        assert c.get('/music/v1/scores').status_code == 401
        headers = login(c)
        assert c.get('/music/v1/session').json()['username'] == 'alice'
        response = c.post('/music/v1/imports/midi', content=RAW, headers={**headers, 'content-type': 'application/octet-stream'})
        assert response.status_code == 200
        draft = response.json()
        r = c.post('/music/v1/drafts/' + draft['draft_id'] + '/confirm', json={
            'expected_draft_hash': draft['draft_hash'], 'request_id': 'one'}, headers=headers)
        assert r.status_code == 200
        token = c.cookies.get('piano_music')
        assert c.post('/music/v1/logout', headers=headers).status_code == 200
        c.cookies.set('piano_music', token)
        assert c.get('/music/v1/scores').status_code == 401


def test_origin_csrf_cross_subject(app):
    with TestClient(app, base_url=ORIGIN) as alice, TestClient(app, base_url=ORIGIN) as bob:
        h = login(alice)
        assert alice.post('/music/v1/logout', headers={'origin': ORIGIN}).status_code == 403
        assert alice.post('/music/v1/logout', headers={**h, 'origin': 'https://other.test'}).status_code == 403
        draft = alice.post('/music/v1/imports/midi', content=RAW, headers={**h, 'content-type': 'application/octet-stream'}).json()
        login(bob, 'bob')
        assert bob.get('/music/v1/drafts/' + draft['draft_id']).status_code == 404
        assert bob.get('/music/v1/scores').json()['items'] == []


def test_login_failure_limit_and_expiry(app):
    with TestClient(app, base_url=ORIGIN) as c:
        for _ in range(5):
            assert c.post('/music/v1/login', json={'username': 'alice', 'password': 'wrong'}, headers={'origin': ORIGIN}).status_code == 401
        assert c.post('/music/v1/login', json={'username': 'alice', 'password': PASSWORD}, headers={'origin': ORIGIN}).status_code == 401
        login(c, 'bob')
        app.state.accounts.clock = lambda: 9999999999
        assert c.get('/music/v1/session').status_code == 401


def test_public_login_assets_and_private_api(app):
    with TestClient(app, base_url=ORIGIN) as c:
        for path in ('/music-ui/', '/music-ui/music-page.mjs', '/music-ui/music-client.mjs', '/music-ui/style.css'):
            r = c.get(path)
            assert r.status_code == 200
            assert r.headers['cache-control'] == 'no-store'
        html = c.get('/music-ui/').text
        assert 'id="login" method="post"' in html
        assert 'type="submit" disabled' in html
        assert 'name="password"' not in html and 'name="username"' not in html
        assert '[hidden]{display:none!important}' in html
        for path in ('/music/v1/scores', '/music/v1/session', '/music-ui/secret.db'):
            assert c.get(path).status_code == 401
        r = c.post('/music/v1/login', content=b'x' * 4097, headers={'origin': ORIGIN})
        assert r.status_code == 413
        assert r.headers['cache-control'] == 'no-store'
        assert r.headers['x-content-type-options'] == 'nosniff'


def test_login_rotates_old_session(app):
    with TestClient(app, base_url=ORIGIN) as c:
        login(c)
        old = c.cookies.get('piano_music')
        login(c)
        assert c.cookies.get('piano_music') != old
        assert app.state.accounts.session(old) is None


def test_forbidden_plain_public_origin(tmp_path):
    with pytest.raises(ValueError, match='https_required'):
        create_authenticated_app(tmp_path / 'x', tmp_path / 'y', origin='http://public.test')
