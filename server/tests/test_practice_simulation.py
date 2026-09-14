from fastapi.testclient import TestClient
from app.practice_simulation import create_simulation_app, digest
from test_music_library import RAW, upload, confirm


def test_simulated_load_ack_start_and_owner(tmp_path):
    subject = ['alice']
    app = create_simulation_app(tmp_path / 'music.sqlite', subject_resolver=lambda request: subject[0])
    with TestClient(app) as client:
        draft = upload(client, RAW).json()
        revision = confirm(client, draft).json()
        body = {'revision_id': revision['revision_id'], 'a_us': 0, 'b_us': 500000}
        assert client.post('/music/v1/simulation/sessions', json={**body, 'revision_id': draft['draft_id']}).status_code == 404
        assert client.post('/music/v1/simulation/sessions', json={**body, 'a_us': 250000}).status_code == 422
        result = client.post('/music/v1/simulation/sessions', json=body)
        assert result.status_code == 200, result.text
        session = result.json()
        assert session['simulated'] and session['device_id'].startswith('sim-')
        assert session['state'] == 'received'
        assert session['segment']['notes'] == [{'pitch': 60, 'start_us': 0, 'end_us': 500000}]
        assert digest(session['segment']) == session['segment_hash']
        url = '/music/v1/simulation/sessions/' + session['session_id']
        good = {'segment_hash': digest(session['segment'])}
        bad = {'segment_hash': '0' * 64}
        assert client.post(url + '/start', json=good).status_code == 409
        assert client.post(url + '/ack-loaded', json=bad).status_code == 409
        assert client.get(url).json()['state'] == 'received'
        subject[0] = 'bob'
        assert client.get(url).status_code == 404
        assert client.post(url + '/ack-loaded', json=good).status_code == 404
        subject[0] = 'alice'
        assert client.post(url + '/ack-loaded', json=good).json()['state'] == 'loaded'
        assert client.post(url + '/start', json=bad).status_code == 409
        assert client.get(url).json()['state'] == 'loaded'
        assert client.post(url + '/start', json=good).json()['state'] == 'simulating'
        assert client.post(url + '/ack-loaded', json=good).status_code == 409


def test_authenticated_simulation_cookie_csrf_and_capability(tmp_path):
    from app.music_authenticated import create_authenticated_app
    app = create_authenticated_app(tmp_path / 'lib.sqlite', tmp_path / 'accounts.sqlite',
                                   origin='http://localhost', simulation=True)
    app.state.accounts.add_user('alice', 'synthetic-password-only')
    with TestClient(app, base_url='http://localhost') as client:
        assert client.post('/music/v1/simulation/sessions', json={}).status_code == 403
        login = client.post('/music/v1/login', headers={'Origin': 'http://localhost'},
                            json={'username': 'alice', 'password': 'synthetic-password-only'})
        assert login.status_code == 200
        assert client.get('/music/v1/session').json()['simulation_enabled'] is True
        assert client.post('/music/v1/simulation/sessions', headers={'Origin': 'http://localhost'}, json={}).status_code == 403
        client.headers.update({'Origin': 'http://localhost', 'X-Music-CSRF': login.json()['csrf_token']})
        revision = confirm(client, upload(client).json()).json()
        loaded = client.post('/music/v1/simulation/sessions', json={
            'revision_id': revision['revision_id'], 'a_us': 0, 'b_us': 500000})
        assert loaded.status_code == 200
        record = loaded.json()
        url = '/music/v1/simulation/sessions/' + record['session_id']
        proof = {'segment_hash': record['segment_hash']}
        assert client.post(url + '/start', json=proof).status_code == 409
        assert client.post(url + '/ack-loaded', json=proof).json()['state'] == 'loaded'
        assert client.post(url + '/start', json=proof).json()['state'] == 'simulating'
        assert client.get(url).json()['simulated'] is True
        assert client.post('/music/v1/logout').status_code == 200
        assert client.get(url).status_code == 401


def test_expired_sessions_reclaim_capacity_without_poll_renewal(tmp_path):
    now = [100.0]
    app = create_simulation_app(tmp_path / 'music.sqlite',
                                subject_resolver=lambda request: 'alice', clock=lambda: now[0])
    with TestClient(app) as client:
        revision = confirm(client, upload(client).json()).json()
        body = {'revision_id': revision['revision_id'], 'a_us': 0, 'b_us': 500000}
        records = []
        for _ in range(128):
            response = client.post('/music/v1/simulation/sessions', json=body)
            assert response.status_code == 200
            records.append(response.json())
        assert client.post('/music/v1/simulation/sessions', json=body).status_code == 503
        record = records[0]
        assert record['lifetime_seconds'] == 1800
        assert 'expires_at' not in record and 'subject' not in record
        url = '/music/v1/simulation/sessions/' + record['session_id']
        now[0] = 1899.0
        assert client.get(url).status_code == 200
        now[0] = 1900.0
        assert client.get(url).status_code == 404
        proof = {'segment_hash': record['segment_hash']}
        assert client.post(url + '/ack-loaded', json=proof).status_code == 404
        assert client.post(url + '/start', json=proof).status_code == 404
        assert client.post('/music/v1/simulation/sessions', json=body).status_code == 200


def test_segment_preserves_pedal_baseline_and_half_open_events(tmp_path):
    from unittest.mock import patch
    app = create_simulation_app(tmp_path / 'music.sqlite', subject_resolver=lambda request: 'alice')
    revision = {'status': 'approved', 'preview': {
        'canonical_hash': 'a' * 64,
        'timeline': {'ppq': 100, 'duration_us': 3000000,
                     'tempo_map': [{'tick': 0, 'microseconds_per_quarter': 1000000, 'source': 'file'}]},
        'notes': [{'start_tick': 100, 'duration_tick': 50, 'pitch': 60}],
        'pedal_events': [
            {'tick': tick, 'track_id': 1, 'sequence': i, 'channel': 0, 'value': value}
            for i, (tick, value) in enumerate([(50, 127), (100, 0), (150, 127), (200, 0)])]}}
    with patch.object(app.state.library, 'read_revision', return_value=revision), TestClient(app) as client:
        response = client.post('/music/v1/simulation/sessions', json={
            'revision_id': 'fixture', 'a_us': 1000000, 'b_us': 2000000})
        assert response.status_code == 200
        record = response.json()
        segment = record['segment']
        assert segment['pedal_initial'] == [{'channel': 0, 'value': 127}]
        assert [event['time_us'] for event in segment['pedal_events']] == [1000000, 1500000]
        assert [event['value'] for event in segment['pedal_events']] == [0, 127]
        assert digest(segment) == record['segment_hash']
        segment['pedal_initial'][0]['value'] = 0
        assert digest(segment) != record['segment_hash']


def test_simulation_default_denies(tmp_path):
    with TestClient(create_simulation_app(tmp_path / 'music.sqlite')) as client:
        assert client.post('/music/v1/simulation/sessions', json={}).status_code == 401
