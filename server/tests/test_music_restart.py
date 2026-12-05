from fastapi.testclient import TestClient

from music_service import build_parser, configured_app

ORIGIN = 'http://127.0.0.1:19317'
PASSWORD = 'synthetic-restart-test-only'
RAW = bytes.fromhex('4d546864000000060000000101e04d54726b0000000d00903c5a8360803c0000ff2f00')


def fresh_app(root):
    args = build_parser().parse_args(['--data-dir', str(root), '--origin', ORIGIN])
    return configured_app(args)


def test_library_session_and_logout_survive_app_recreation(tmp_path):
    first = fresh_app(tmp_path)
    first.state.accounts.add_user('restart-test', PASSWORD)
    with TestClient(first, base_url=ORIGIN) as client:
        response = client.post('/music/v1/login', json={
            'username': 'restart-test', 'password': PASSWORD}, headers={'origin': ORIGIN})
        assert response.status_code == 200
        headers = {'origin': ORIGIN, 'x-music-csrf': response.json()['csrf_token']}
        token = client.cookies.get('piano_music')
        response = client.post('/music/v1/imports/midi', content=RAW,
                               headers={**headers, 'content-type': 'application/octet-stream'})
        assert response.status_code == 200
        draft = response.json()
        response = client.post(f"/music/v1/drafts/{draft['draft_id']}/confirm", json={
            'expected_draft_hash': draft['draft_hash'], 'request_id': 'restart-test'}, headers=headers)
        assert response.status_code == 200
        before = client.get('/music/v1/scores').json()
        assert len(before['items']) == 1

    second = fresh_app(tmp_path)
    with TestClient(second, base_url=ORIGIN) as client:
        client.cookies.set('piano_music', token, domain='127.0.0.1', path='/')
        assert client.get('/music/v1/session').json()['username'] == 'restart-test'
        response = client.get('/music/v1/scores')
        assert response.status_code == 200
        assert response.json() == before
        assert client.post('/music/v1/logout', headers=headers).status_code == 200

    third = fresh_app(tmp_path)
    with TestClient(third, base_url=ORIGIN) as client:
        client.cookies.set('piano_music', token, domain='127.0.0.1', path='/')
        assert client.get('/music/v1/session').status_code == 401
        assert client.get('/music/v1/scores').status_code == 401
        response = client.post('/music/v1/login', json={
            'username': 'restart-test', 'password': PASSWORD}, headers={'origin': ORIGIN})
        assert response.status_code == 200
        assert client.cookies.get('piano_music') != token
        assert client.get('/music/v1/scores').json() == before
