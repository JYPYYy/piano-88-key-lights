"""Real SMF and HTTP persistence tests, without production services."""
import hashlib
import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.music_library_api import create_app
from app.music_schema import Limits

RAW = bytes.fromhex('4d546864000000060000000101e04d54726b0000000d'
                    '00903c5a8360803c0000ff2f00')


def client(path, subject='alice', **kwargs):
    return TestClient(create_app(path, subject_resolver=lambda request: subject, **kwargs))


def upload(c, raw=RAW):
    return c.post('/music/v1/imports/midi', content=raw,
                  headers={'content-type': 'application/octet-stream'})


def confirm(c, draft, request_id='confirm-1', **changes):
    body = {'expected_draft_hash': draft['draft_hash'], 'request_id': request_id}
    body.update(changes)
    return c.post('/music/v1/drafts/' + draft['draft_id'] + '/confirm', json=body)


def counts(path):
    with sqlite3.connect(path) as conn:
        return tuple(conn.execute('SELECT count(*) FROM ' + t).fetchone()[0]
                     for t in ('music_drafts', 'music_revisions', 'music_confirmations'))


def test_screenshot_draft_is_pending_and_owner_scoped(tmp_path):
    path = tmp_path / 'music.sqlite'
    image = b'PNG synthetic score image'
    with client(path) as alice, client(path, 'bob') as bob:
        response = alice.post('/music/v1/imports/screenshot', content=image,
                              headers={'content-type': 'image/png', 'x-filename': 'page-1.png'})
        assert response.status_code == 200
        draft = response.json()
        assert draft['status'] == 'review_required'
        assert draft['recognition_status'] == 'pending_recognition'
        assert draft['filename'] == 'page-1.png'
        assert draft['preview'] is None
        assert alice.get('/music/v1/screenshot-drafts/' + draft['draft_id']).json() == draft
        asset = alice.get('/music/v1/screenshot-drafts/' + draft['draft_id'] + '/asset')
        assert asset.status_code == 200
        assert asset.content == image
        assert asset.headers['content-type'] == 'image/png'
        assert asset.headers['etag'] == draft['asset_hash']
        assert bob.get('/music/v1/screenshot-drafts/' + draft['draft_id'] + '/asset').status_code == 404
        listed = alice.get('/music/v1/screenshot-drafts').json()
        assert listed['items'][0]['draft_id'] == draft['draft_id']
        assert listed['items'][0]['source'] == 'screenshot'
        assert bob.get('/music/v1/screenshot-drafts').json()['items'] == []
        assert bob.get('/music/v1/screenshot-drafts/' + draft['draft_id']).status_code == 404
        assert alice.get('/music/v1/revisions/' + draft['draft_id']).status_code == 404
        annotation = {'ppq': 480, 'bpm': 80, 'notes': [
            {'start_tick': 0, 'duration_tick': 480, 'pitch': 60, 'velocity': 80, 'hand': 'R'}]}
        saved = alice.post('/music/v1/screenshot-drafts/' + draft['draft_id'] + '/annotations',
                           json=annotation)
        assert saved.status_code == 200
        assert saved.json()['recognition_status'] == 'manual_annotation_pending_review'
        assert saved.json()['annotation']['notes'][0]['pitch'] == 60
        reopened = alice.get('/music/v1/screenshot-drafts/' + draft['draft_id']).json()
        assert reopened['annotation']['schema'] == 'screenshot-annotation-v1'
        assert reopened['annotation']['ppq'] == annotation['ppq']
        assert reopened['annotation']['notes'] == annotation['notes']
        assert alice.get('/music/v1/revisions/' + draft['draft_id']).status_code == 404
        assert bob.post('/music/v1/screenshot-drafts/' + draft['draft_id'] + '/annotations',
                        json=annotation).status_code == 404


def test_screenshot_rejects_bad_type_and_empty_without_records(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        assert c.post('/music/v1/imports/screenshot', content=b'x',
                      headers={'content-type': 'image/gif'}).status_code == 415
        assert c.post('/music/v1/imports/screenshot', content=b'',
                      headers={'content-type': 'image/png'}).status_code == 422


def test_screenshot_annotation_rejects_invalid_notes_and_keeps_pending_state(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = c.post('/music/v1/imports/screenshot', content=b'img',
                       headers={'content-type': 'image/png'}).json()
        base = '/music/v1/screenshot-drafts/' + draft['draft_id'] + '/annotations'
        bad = {'ppq': 480, 'bpm': 80, 'notes': [
            {'start_tick': 0, 'duration_tick': 0, 'pitch': 60, 'velocity': 80, 'hand': 'R'}]}
        assert c.post(base, json=bad).status_code == 422
        bad_pitch = {'ppq': 480, 'bpm': 80, 'notes': [
            {'start_tick': 0, 'duration_tick': 480, 'pitch': 109, 'velocity': 80, 'hand': 'R'}]}
        assert c.post(base, json=bad_pitch).status_code == 422
        current = c.get('/music/v1/screenshot-drafts/' + draft['draft_id']).json()
        assert current['recognition_status'] == 'pending_recognition'
        assert current['annotation'] is None


def test_screenshot_annotation_preview_is_review_only_and_owner_scoped(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as alice, client(path, 'bob') as bob:
        draft = alice.post('/music/v1/imports/screenshot', content=b'img',
                           headers={'content-type': 'image/png'}).json()
        base = '/music/v1/screenshot-drafts/' + draft['draft_id']
        annotation = {'ppq': 480, 'bpm': 120, 'notes': [
            {'start_tick': 0, 'duration_tick': 480, 'pitch': 60, 'velocity': 80, 'hand': 'R'}]}
        assert alice.post(base + '/annotations', json=annotation).status_code == 200
        preview = alice.get(base + '/preview')
        assert preview.status_code == 200
        body = preview.json()
        assert body['status'] == 'review_required'
        assert body['source'] == 'screenshot_manual_annotation'
        assert body['preview']['schema_version'] == 'midi-preview-v1'
        assert body['preview']['original_asset_hash'] == draft['asset_hash']
        assert body['preview']['notes'][0]['hand'] == 'unknown'
        assert body['preview']['timeline']['duration_us'] == 500000
        assert bob.get(base + '/preview').status_code == 404
        assert alice.get('/music/v1/revisions/' + draft['draft_id']).status_code == 404
        approved = confirm(alice, body)
        assert approved.status_code == 200
        assert approved.json()['status'] == 'approved'
        detail = alice.get(base).json()
        assert detail['status'] == 'approved'
        assert detail['recognition_status'] == 'approved'
        assert detail['revision_id'] == approved.json()['revision_id']
        listed = alice.get('/music/v1/screenshot-drafts').json()['items'][0]
        assert listed['status'] == 'approved'
        assert listed['revision_id'] == approved.json()['revision_id']
        changed = {'ppq': 480, 'bpm': 90, 'notes': [
            {'start_tick': 0, 'duration_tick': 480, 'pitch': 62, 'velocity': 80, 'hand': 'R'}]}
        assert alice.post(base + '/annotations', json=changed).status_code == 409
        assert alice.get(base + '/preview').status_code == 409


def test_screenshot_preview_requires_annotation(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = c.post('/music/v1/imports/screenshot', content=b'img',
                       headers={'content-type': 'image/png'}).json()
        response = c.get('/music/v1/screenshot-drafts/' + draft['draft_id'] + '/preview')
        assert response.status_code == 409
        assert response.json() == {'code': 'screenshot_annotation_required'}


def test_real_midi_confirm_reopen(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        response = upload(c)
        assert response.status_code == 200
        draft = response.json()
        assert draft['status'] == 'review_required'
        preview = draft['preview']
        assert preview['original_asset_hash'] == hashlib.sha256(RAW).hexdigest()
        assert preview['notes'][0]['pitch'] == 60
        assert preview['notes'][0]['duration_tick'] == 480
        assert preview['timeline']['duration_us'] == 500000
        assert counts(path) == (1, 0, 0)
        assert c.get('/music/v1/revisions/' + draft['draft_id']).status_code == 404
        result = confirm(c, draft)
        assert result.status_code == 200
        revision = result.json()
        assert revision['status'] == 'approved'
        assert revision['preview'] == preview
        assert confirm(c, draft).json() == revision
        assert confirm(c, draft, 'another-request').json() == revision
        assert counts(path) == (1, 1, 2)
    with client(path) as reopened:
        response = reopened.get('/music/v1/revisions/' + revision['revision_id'])
        assert response.status_code == 200 and response.json() == revision
        assert response.headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('filename,title', [
    ('月光 100%.MID', '月光 100%'),
    ('C:\\music\\小星星.midi', '小星星'),
    ('../../曲目.mid', '曲目'),
    ('\u0000\n.mid', '未命名曲谱'),
    ('a' * 230 + '.mid', 'a' * 200),
])
def test_title_survives_import_confirmation_and_restart(tmp_path, filename, title):
    from urllib.parse import quote
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = c.post('/music/v1/imports/midi', content=RAW,
                       headers={'content-type': 'application/octet-stream',
                                'x-midi-filename': quote(filename, safe='')}).json()
        assert draft['title'] == title
        revision = confirm(c, draft).json()
        assert revision['title'] == title
        assert confirm(c, draft).json() == revision
    with client(path) as c, client(path, 'bob') as other:
        assert c.get('/music/v1/scores').json()['items'][0]['title'] == title
        assert c.get('/music/v1/drafts/' + draft['draft_id']).json()['title'] == title
        assert c.get('/music/v1/revisions/' + revision['revision_id']).json() == revision
        assert other.get('/music/v1/scores').json()['items'] == []


def test_legacy_library_has_honest_title_fallback_without_changing_hashes(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = upload(c).json()
        revision = confirm(c, draft).json()
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE music_titles')
    with client(path) as c:
        assert c.get('/music/v1/scores').json()['items'][0]['title'] == '未命名曲谱'
        assert c.get('/music/v1/revisions/' + revision['revision_id']).json() == revision
        assert confirm(c, draft).json() == revision
        queries = []
        library = c.app.state.library
        connect = library.connect
        def traced():
            db = connect()
            db.set_trace_callback(queries.append)
            return db
        library.connect = traced
        library.list_scores('alice')
        assert len([q for q in queries if q.lstrip().upper().startswith('SELECT')]) == 1


def test_identity_and_conflicts(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as alice, client(path, 'bob') as bob:
        draft = upload(alice).json()
        assert confirm(bob, draft).status_code == 404
        assert confirm(alice, draft, expected_draft_hash='0'*64).status_code == 409
        revision = confirm(alice, draft).json()
        assert bob.get('/music/v1/revisions/' + revision['revision_id']).status_code == 404
        second = upload(alice).json()
        assert confirm(alice, second).status_code == 409
        assert counts(path) == (2, 1, 1)
        assert confirm(alice, second, 'unique-request').status_code == 200


def test_default_deny(tmp_path):
    path = tmp_path / 'music.sqlite'
    with TestClient(create_app(path)) as c:
        assert upload(c).status_code == 401
        assert c.get('/music/v1/revisions/anything').status_code == 401
    assert counts(path) == (0, 0, 0)


@pytest.mark.parametrize('raw', [b'', b'not midi', RAW[:-1]])
def test_bad_input_no_records(tmp_path, raw):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        assert upload(c, raw).status_code == 422
    assert counts(path) == (0, 0, 0)


def test_limit_no_records(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path, limits=Limits(max_bytes=len(RAW)-1)) as c:
        assert upload(c).status_code == 413
    assert counts(path) == (0, 0, 0)


def test_confirmation_failure_rolls_back_revision(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = upload(c).json()
        with sqlite3.connect(path) as conn:
            conn.execute("CREATE TRIGGER fail_confirmation BEFORE INSERT ON music_confirmations "
                         "BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END")
        response = confirm(c, draft)
        assert response.status_code == 503
        assert response.json() == {'code': 'music_storage_unavailable'}
        assert counts(path) == (1, 0, 0)
        with sqlite3.connect(path) as conn:
            conn.execute('DROP TRIGGER fail_confirmation')
        assert confirm(c, draft).status_code == 200


def test_bad_confirmation_and_methods(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = upload(c).json()
        assert confirm(c, draft, expected_draft_hash='bad').status_code == 422
        assert confirm(c, draft, subject='bob').status_code == 422
        revision = confirm(c, draft).json()
        url = '/music/v1/revisions/' + revision['revision_id']
        assert c.put(url, json={}).status_code == 405
        assert c.delete(url).status_code == 405
        assert c.get(url).json() == revision


def test_large_confirmation_no_write(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = upload(c).json()
        response = c.post('/music/v1/drafts/' + draft['draft_id'] + '/confirm',
                          content=b' ' * 4097, headers={'content-type': 'application/json'})
        assert response.status_code == 413
        assert counts(path) == (1, 0, 0)


def test_concurrent_confirmation_single_revision(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = upload(c).json()
        library = c.app.state.library
        def run(_):
            return library.confirm('alice', draft['draft_id'], draft['draft_hash'], 'same-request')
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(run, range(8)))
        assert all(result == results[0] for result in results)
        assert counts(path) == (1, 1, 1)


def test_library_reopen_paging_and_owner(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        drafts = [upload(c).json() for _ in range(3)]
        revision = confirm(c, drafts[1]).json()
    with client(path) as c, client(path, 'bob') as other:
        page = c.get('/music/v1/scores?limit=2').json()
        assert [x['draft_id'] for x in page['items']] == [drafts[2]['draft_id'], drafts[1]['draft_id']]
        assert page['items'][1]['revision_id'] == revision['revision_id']
        assert page['items'][1]['status'] == 'approved'
        second = c.get('/music/v1/scores', params={'limit': 2, 'before': page['next_cursor']}).json()
        assert [x['draft_id'] for x in second['items']] == [drafts[0]['draft_id']]
        assert second['next_cursor'] is None
        assert other.get('/music/v1/scores').json()['items'] == []
        assert c.get('/music/v1/drafts/' + drafts[0]['draft_id']).json() == drafts[0]
        assert other.get('/music/v1/drafts/' + drafts[0]['draft_id']).status_code == 404
        assert c.get('/music/v1/scores?limit=101').status_code == 422
        assert c.get('/music/v1/scores?before=0').status_code == 422


def test_page_assets_are_authenticated(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        page = c.get('/music-ui/')
        assert page.status_code == 200
        assert 'music-page.mjs' in page.text
        for name in ('music-page.mjs', 'music-client.mjs', 'style.css'):
            response = c.get('/music-ui/' + name)
            assert response.status_code == 200
            assert response.headers['cache-control'] == 'no-store'
        assert c.get('/music-ui/requirements.txt').status_code == 404
    with TestClient(create_app(path)) as c:
        assert c.get('/music-ui/').status_code == 401


def rename(c, draft_id, title):
    return c.post('/music/v1/drafts/' + draft_id + '/title', json={'title': title})


def test_rename_changes_only_the_display_name(tmp_path):
    """改名不能动到内容：draft_hash、revision、既有确认都必须原样。"""
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = upload(c).json()
        revision = confirm(c, draft).json()
        assert revision['title'] == '未命名曲谱'
        assert rename(c, draft['draft_id'], ' 小星星 ').json() == {
            'draft_id': draft['draft_id'], 'title': '小星星'}
        renamed = c.get('/music/v1/revisions/' + revision['revision_id']).json()
        assert renamed['title'] == '小星星'
        assert {k: v for k, v in renamed.items() if k != 'title'} == \
               {k: v for k, v in revision.items() if k != 'title'}
        assert c.get('/music/v1/drafts/' + draft['draft_id']).json()['draft_hash'] == draft['draft_hash']
        assert c.get('/music/v1/scores').json()['items'][0]['title'] == '小星星'
    # 重开一次：名字要真的落盘，不是只在这一个进程里。
    with client(path) as c:
        assert c.get('/music/v1/scores').json()['items'][0]['title'] == '小星星'


def test_rename_can_be_repeated_and_survives_reconfirmation(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = upload(c).json()
        revision = confirm(c, draft).json()
        rename(c, draft['draft_id'], '第一个名字')
        rename(c, draft['draft_id'], '第二个名字')
        assert c.get('/music/v1/scores').json()['items'][0]['title'] == '第二个名字'
        # 重复确认是幂等的，不该把名字倒回文件名。
        assert confirm(c, draft).json()['title'] == '第二个名字'
        assert confirm(c, draft).json()['revision_id'] == revision['revision_id']


@pytest.mark.parametrize('title,code', [
    ('', 422), ('   ', 422), ('\t\n', 422), ('x' * 201, 422),
])
def test_a_name_that_is_not_a_name_is_refused(tmp_path, title, code):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = upload(c).json()
        before = c.get('/music/v1/drafts/' + draft['draft_id']).json()['title']
        assert rename(c, draft['draft_id'], title).status_code == code
        assert c.get('/music/v1/drafts/' + draft['draft_id']).json()['title'] == before


def test_renaming_someone_elses_score_reads_as_not_found(tmp_path):
    """不属于这个账号的草稿，回答与"不存在"一样，不泄露它存在。"""
    path = tmp_path / 'music.sqlite'
    with client(path) as alice, client(path, 'bob') as bob:
        draft = upload(alice).json()
        assert rename(bob, draft['draft_id'], '偷改的名字').status_code == 404
        assert rename(bob, 'ffffffffffffffffffffffffffffffff', '不存在的').status_code == 404
        assert alice.get('/music/v1/drafts/' + draft['draft_id']).json()['title'] == '未命名曲谱'


def test_rename_rejects_wrong_content_type_and_extra_fields(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as c:
        draft = upload(c).json()
        assert c.post('/music/v1/drafts/' + draft['draft_id'] + '/title',
                      content=b'{"title":"x"}',
                      headers={'content-type': 'text/plain'}).status_code == 415
        assert c.post('/music/v1/drafts/' + draft['draft_id'] + '/title',
                      json={'title': 'x', 'subject': 'bob'}).status_code == 422
        # 超长的名字在读完整个请求体之前就该被拦住，而不是收下再验。
        assert c.post('/music/v1/drafts/' + draft['draft_id'] + '/title',
                      json={'title': 'x' * 5000}).status_code == 413
        assert c.get('/music/v1/drafts/' + draft['draft_id']).json()['title'] == '未命名曲谱'


def test_delete_score_removes_draft_revision_and_enforces_ownership(tmp_path):
    path = tmp_path / 'music.sqlite'
    with client(path) as alice, client(path, 'bob') as bob:
        draft = upload(alice).json()
        revision = confirm(alice, draft).json()
        assert bob.delete('/music/v1/drafts/' + draft['draft_id']).status_code == 404
        res = alice.delete('/music/v1/drafts/' + draft['draft_id'])
        assert res.status_code == 200
        assert res.json() == {'deleted': True, 'draft_id': draft['draft_id']}
        assert alice.get('/music/v1/drafts/' + draft['draft_id']).status_code == 404
        assert alice.get('/music/v1/revisions/' + revision['revision_id']).status_code == 404
        assert alice.get('/music/v1/scores').json()['items'] == []
        assert alice.delete('/music/v1/drafts/' + draft['draft_id']).status_code == 404
