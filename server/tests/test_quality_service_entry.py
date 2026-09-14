import asyncio
from argparse import Namespace
import httpx
from music_service import configured_app


def exercise(app, configured):
    async def run():
        transport = httpx.ASGITransport(app=app, client=('127.0.0.1', 1234))
        async with httpx.AsyncClient(transport=transport, base_url='http://127.0.0.1:19317') as client:
            assert (await client.post('/internal/quality/testdevice/sync', json={})).status_code == 403
            response = await client.post('/internal/quality/testdevice/sync', json={},
                                         headers={'X-Quality-Bridge': 'isolated-entry-test-key'})
            assert response.status_code == (422 if configured else 403)
    asyncio.run(run())


def test_real_entry_injects_bridge_key(tmp_path, monkeypatch):
    monkeypatch.setenv('PIANO_QUALITY_BRIDGE_KEY', 'isolated-entry-test-key')
    app = configured_app(Namespace(data_dir=tmp_path, origin='http://127.0.0.1:19317', port=19317, simulation=False))
    assert app.state.quality_bridge_key == 'isolated-entry-test-key'
    exercise(app, True)


def test_unconfigured_entry_keeps_bridge_closed(tmp_path, monkeypatch):
    monkeypatch.delenv('PIANO_QUALITY_BRIDGE_KEY', raising=False)
    app = configured_app(Namespace(data_dir=tmp_path, origin='http://127.0.0.1:19317', port=19317, simulation=False))
    assert app.state.quality_bridge_key is None
    exercise(app, False)
