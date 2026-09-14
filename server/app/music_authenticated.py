"""Authenticated music app factory; no production deployment side effects."""
import asyncio
import hmac
import json
from urllib.parse import urlsplit

from fastapi import Request
from pathlib import Path
from fastapi.responses import JSONResponse, FileResponse

from .music_library_api import create_app
from .music_security import MusicAccounts

COOKIE = 'piano_music'


def create_authenticated_app(library_path, accounts_path, *, origin, simulation=False, quality_bridge_key=None):
    parsed = urlsplit(origin)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.path or parsed.query or parsed.fragment:
        raise ValueError('invalid_music_origin')
    if parsed.scheme == 'http' and parsed.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('https_required')
    accounts = MusicAccounts(accounts_path)
    factory = create_app
    if simulation:
        from .practice_simulation import create_simulation_app
        factory = create_simulation_app
    app = factory(library_path, subject_resolver=lambda request: getattr(request.state, 'music_subject', None))
    app.state.accounts = accounts
    from .quality_api import install_quality
    install_quality(app, Path(library_path).with_name('quality.sqlite'), quality_bridge_key)
    from .practice_api import install_practice
    install_practice(app, quality_bridge_key, Path(library_path).with_name('practice.sqlite'))

    @app.middleware('http')
    async def music_session(request: Request, call_next):
        path = request.url.path
        if path.startswith('/internal/quality/') or path.startswith('/internal/practice/'):
            # The device bridge carries its own loopback + shared-key check and
            # must never be resolved to a music account.
            request.state.music_bridge = True
            return await call_next(request)
        token = request.cookies.get(COOKIE)
        session = await asyncio.to_thread(accounts.session, token)
        response = None
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get('origin') != origin:
            response = JSONResponse({'code': 'music_origin_forbidden'}, status_code=403)
        elif path == '/music/v1/login' and request.method == 'POST':
            raw = bytearray()
            try:
                async with asyncio.timeout(10):
                    async for chunk in request.stream():
                        if len(raw) + len(chunk) > 4096:
                            raise OverflowError('login_too_large')
                        raw.extend(chunk)
                body = json.loads(raw)
                if not isinstance(body, dict) or set(body) != {'username', 'password'}:
                    raise ValueError()
            except OverflowError:
                response = JSONResponse({'code': 'login_too_large'}, status_code=413)
            except (ValueError, TimeoutError):
                response = JSONResponse({'code': 'invalid_login'}, status_code=422)
            else:
                result = await asyncio.to_thread(accounts.login, body['username'], body['password'])
                if result:
                    await asyncio.to_thread(accounts.logout, token)
                    response = JSONResponse({'csrf_token': result[1]})
                    response.set_cookie(COOKIE, result[0], httponly=True, secure=parsed.scheme == 'https',
                                        samesite='strict', max_age=43200, path='/')
                else:
                    response = JSONResponse({'code': 'music_login_failed'}, status_code=401)
        elif request.method in ('GET', 'HEAD') and path in {
                '/music-ui/', '/music-ui/music-page.mjs', '/music-ui/music-client.mjs', '/music-ui/style.css'}:
            name = 'music-ui.html' if path == '/music-ui/' else path.rsplit('/', 1)[1]
            response = FileResponse(Path(__file__).resolve().parents[1] / name)
        elif session is None:
            response = JSONResponse({'code': 'music_auth_required'}, status_code=401)
        elif request.method not in ('GET', 'HEAD', 'OPTIONS') and not hmac.compare_digest(
                request.headers.get('x-music-csrf', ''), session['csrf']):
            response = JSONResponse({'code': 'music_csrf_required'}, status_code=403)
        elif path == '/music/v1/session' and request.method == 'GET':
            response = JSONResponse({'username': session['username'], 'csrf_token': session['csrf'], 'simulation_enabled': simulation})
        elif path == '/music/v1/logout' and request.method == 'POST':
            await asyncio.to_thread(accounts.logout, token)
            response = JSONResponse({'status': 'signed_out'})
            response.delete_cookie(COOKIE, path='/')
        else:
            request.state.music_subject = session['username']
            request.state.music_controller = session['csrf']
            response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    return app
