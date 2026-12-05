"""前端 import 图必须全部落在 /music-ui/{asset} 的白名单里（登录后 200、未登录 401）。

线上真出过这事：`/opt/piano-music/server/app/music_library_api.py` 比仓库多两条资产
（practice-picker.mjs、light-calibration.mjs），也就是说仓库那份部署上去，质检面板静态
import 的依赖会 404、整块面板挂不上，而人看到的只是"点了没反应"。当时的测试只点名了 3 个
资产，没有任何东西盯着"前端 import 图 ⊆ 路由白名单"。

所以这里不点名：从 music-ui.html 出发把 import 图走一遍，逐个资产真发 HTTP。
以后新增模块忘了加白名单，这条测试就红。
"""
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.music_authenticated import create_authenticated_app

SERVER = Path(__file__).resolve().parents[1]
ORIGIN = 'https://music.test'
PASSWORD = 'synthetic-password-only'

# 未登录也能取到的只有这几项（app/music_authenticated.py 的公开集）。
# 这张表等于给"公开面"钉了个数：想放宽就得来改这里，改的时候会被看见。
PUBLIC = {'/music-ui/', '/music-ui/music-page.mjs', '/music-ui/music-client.mjs',
          '/music-ui/style.css'}


@pytest.fixture
def app(tmp_path):
    application = create_authenticated_app(tmp_path / 'library.db', tmp_path / 'accounts.db',
                                           origin=ORIGIN)
    application.state.accounts.add_user('alice', PASSWORD)
    return application


def login(c):
    response = c.post('/music/v1/login', json={'username': 'alice', 'password': PASSWORD},
                      headers={'origin': ORIGIN})
    assert response.status_code == 200
    return {'origin': ORIGIN, 'x-music-csrf': response.json()['csrf_token']}


def reachable_assets():
    """从 music-ui.html 出发解析前端的 import 图（含动态 import 与 JS 里拼的 /music-ui/ 链接）。"""
    html = (SERVER / 'music-ui.html').read_text(encoding='utf-8')
    queue = [match.group(1) for match in re.finditer(r'(?:src|href)="/music-ui/([^"?]+)"', html)]
    found = set()
    while queue:
        name = queue.pop()
        if name in found:
            continue
        found.add(name)
        path = SERVER / name
        assert path.is_file(), f'{name} 被前端引用，仓库里却没有这个文件'
        if not name.endswith('.mjs'):
            continue
        source = path.read_text(encoding='utf-8')
        # './x.mjs'（静态 import、动态 import）与 '/music-ui/x.css'（JS 里拼的 <link>）
        for match in re.finditer(r"""['"](?:\./|/music-ui/)([A-Za-z0-9_.\-]+\.(?:mjs|css))['"]""",
                                 source):
            queue.append(match.group(1))
    return found


def test_the_import_graph_actually_reaches_the_quality_panel():
    names = reachable_assets()
    # 入口、质检面板、校准依赖、曲库模块都要在图里，否则这条测试自己就退化了。
    for name in ('music-page.mjs', 'quality.mjs', 'calibration-panel.mjs', 'calibration.mjs',
                 'calibration-retest.mjs', 'calibration-save-state.mjs', 'light-calibration.mjs',
                 'practice-picker.mjs', 'quality.css'):
        assert name in names, f'{name} 应当在 import 图里'


def test_every_reachable_asset_is_served_after_login(app):
    names = sorted(reachable_assets())
    assert len(names) >= 15, f'import 图只有 {len(names)} 个资产，像是解析退化了'
    with TestClient(app, base_url=ORIGIN) as c:
        login(c)
        for name in names:
            response = c.get('/music-ui/' + name)
            assert response.status_code == 200, \
                f'{name} 登录后应当 200，实际 {response.status_code}（路由白名单漏了？）'
            assert response.headers['cache-control'] == 'no-store'


def test_an_asset_missing_from_the_whitelist_is_404_not_a_silent_pass(app):
    """反证：白名单确实在拦人——随便一个名字必须是 404，而不是也能 200。"""
    with TestClient(app, base_url=ORIGIN) as c:
        login(c)
        for name in ('not-a-real-module.mjs', 'requirements.txt', 'ui.py'):
            assert c.get('/music-ui/' + name).status_code == 404


def test_public_asset_set_did_not_widen(app):
    names = sorted(reachable_assets())
    with TestClient(app, base_url=ORIGIN) as c:
        for name in names:
            path = '/music-ui/' + name
            response = c.get(path)
            if path in PUBLIC:
                assert response.status_code == 200, f'{path} 是公开入口，应当免登录可取'
            else:
                assert response.status_code == 401, \
                    f'{path} 未登录不该能取到（实际 {response.status_code}）——公开面被放宽了？'
        assert c.get('/music-ui/').status_code == 200
