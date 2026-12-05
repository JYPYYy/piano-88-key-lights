"""Isolated ASGI factory. Authentication defaults to deny; no production mount."""
import asyncio
import sqlite3
from urllib.parse import unquote

from fastapi import FastAPI, Request, Query
from fastapi.responses import JSONResponse, FileResponse, Response
from pathlib import Path
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .music_library import LibraryError, MusicLibrary
from .music_schema import Limits, MidiImportError


class Confirmation(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    expected_draft_hash: str = Field(pattern=r'^[0-9a-f]{64}$')
    request_id: str = Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')


class Rename(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    title: str = Field(min_length=1, max_length=200)


class AnnotationNote(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    start_tick: int = Field(ge=0)
    duration_tick: int = Field(gt=0, le=2_147_483_647)
    pitch: int = Field(ge=21, le=108)
    velocity: int = Field(ge=1, le=127)
    hand: str = Field(pattern=r'^(unknown|R|L)$')


class ScreenshotAnnotations(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    ppq: int = Field(gt=0, le=32767)
    bpm: int = Field(gt=0, le=400)
    notes: list[AnnotationNote] = Field(min_length=1, max_length=2000)


def create_app(path, *, subject_resolver=None, limits=Limits()):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    library = MusicLibrary(path, limits)
    app.state.library = library

    @app.middleware('http')
    async def authenticate(request: Request, call_next):
        # Only a trusted server-side adapter may resolve identity, never a body field.
        # The same adapter may mark a request as an already-authenticated internal
        # bridge; on a bare library app no one can, so this stays default-deny.
        subject = subject_resolver(request) if subject_resolver else None
        if getattr(request.state, 'music_bridge', False):
            response = await call_next(request)
        elif not isinstance(subject, str) or not 0 < len(subject) <= 256:
            response = JSONResponse({'code': 'music_auth_required'}, status_code=401)
        else:
            request.state.subject = subject
            response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.exception_handler(LibraryError)
    async def library_error(request, exc):
        return JSONResponse({'code': exc.code}, status_code=exc.status)

    @app.exception_handler(sqlite3.Error)
    async def storage_error(request, exc):
        return JSONResponse({'code': 'music_storage_unavailable'}, status_code=503)

    @app.post('/music/v1/imports/midi')
    async def import_midi(request: Request):
        if request.headers.get('content-type', '').split(';')[0].strip() != 'application/octet-stream':
            raise LibraryError('unsupported_media_type', 415)
        if request.headers.get('content-encoding'):
            raise LibraryError('content_encoding_not_supported', 415)
        raw = bytearray()
        try:
            async with asyncio.timeout(10):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > limits.max_bytes:
                        raise LibraryError('input_too_large', 413)
                    raw.extend(chunk)
        except TimeoutError:
            raise LibraryError('upload_timeout', 408)
        try:
            return library.import_draft(request.state.subject, bytes(raw),
                                        unquote(request.headers.get('x-midi-filename', ''))[:1024])
        except MidiImportError as exc:
            raise LibraryError(exc.code, 422)

    @app.post('/music/v1/imports/screenshot')
    async def import_screenshot(request: Request):
        media_type = request.headers.get('content-type', '').split(';')[0].strip()
        filename = request.headers.get('x-filename', 'score-image')
        if media_type not in ('image/png', 'image/jpeg', 'image/webp'):
            raise LibraryError('unsupported_screenshot_type', 415)
        raw = bytearray()
        try:
            async with asyncio.timeout(10):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > 8 * 1024 * 1024:
                        raise LibraryError('screenshot_too_large', 413)
                    raw.extend(chunk)
        except TimeoutError:
            raise LibraryError('upload_timeout', 408)
        return library.import_screenshot_draft(request.state.subject, bytes(raw), filename, media_type)

    @app.get('/music/v1/screenshot-drafts')
    def screenshot_drafts(request: Request, before: int | None = Query(default=None, ge=1),
                          limit: int = Query(default=30, ge=1, le=100)):
        return library.list_screenshot_drafts(request.state.subject, before, limit)

    @app.post('/music/v1/screenshot-drafts/{draft_id}/annotations')
    async def annotate_screenshot(draft_id: str, request: Request):
        if request.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
            raise LibraryError('unsupported_media_type', 415)
        raw = bytearray()
        try:
            async with asyncio.timeout(10):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > 256 * 1024:
                        raise LibraryError('annotation_too_large', 413)
                    raw.extend(chunk)
        except TimeoutError:
            raise LibraryError('upload_timeout', 408)
        try:
            body = ScreenshotAnnotations.model_validate_json(bytes(raw))
        except ValidationError:
            raise LibraryError('invalid_screenshot_annotation', 422)
        return library.annotate_screenshot_draft(request.state.subject, draft_id,
                                                 body.model_dump(mode='json'))

    @app.get('/music/v1/screenshot-drafts/{draft_id}/preview')
    def screenshot_preview(draft_id: str, request: Request):
        return library.screenshot_annotation_preview(request.state.subject, draft_id)

    @app.get('/music/v1/screenshot-drafts/{draft_id}/asset')
    def screenshot_asset(draft_id: str, request: Request):
        raw, media_type, asset_hash = library.read_screenshot_asset(request.state.subject, draft_id)
        return Response(raw, media_type=media_type,
                        headers={'Content-Disposition': 'inline', 'ETag': asset_hash})

    @app.get('/music/v1/screenshot-drafts/{draft_id}')
    def screenshot_draft(draft_id: str, request: Request):
        return library.read_screenshot_draft(request.state.subject, draft_id)

    @app.post('/music/v1/drafts/{draft_id}/confirm')
    async def confirm(draft_id: str, request: Request):
        if request.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
            raise LibraryError('unsupported_media_type', 415)
        raw = bytearray()
        try:
            async with asyncio.timeout(10):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > 4096:
                        raise LibraryError('confirmation_too_large', 413)
                    raw.extend(chunk)
        except TimeoutError:
            raise LibraryError('upload_timeout', 408)
        try:
            body = Confirmation.model_validate_json(bytes(raw))
        except ValidationError:
            raise LibraryError('invalid_confirmation', 422)
        return library.confirm(request.state.subject, draft_id,
                               body.expected_draft_hash, body.request_id)

    @app.get('/music/v1/scores')
    def scores(request: Request, before: int | None = Query(default=None, ge=1),
               limit: int = Query(default=30, ge=1, le=100)):
        return library.list_scores(request.state.subject, before, limit)

    @app.get('/music/v1/drafts/{draft_id}')
    def draft(draft_id: str, request: Request):
        return library.read_draft(request.state.subject, draft_id)

    @app.delete('/music/v1/drafts/{draft_id}')
    def delete_draft(draft_id: str, request: Request):
        return library.delete_score(request.state.subject, draft_id)

    @app.get('/music/v1/revisions/{revision_id}')
    def revision(revision_id: str, request: Request):
        return library.read_revision(request.state.subject, revision_id)

    @app.post('/music/v1/drafts/{draft_id}/title')
    async def rename(draft_id: str, request: Request):
        if request.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
            raise LibraryError('unsupported_media_type', 415)
        raw = bytearray()
        try:
            async with asyncio.timeout(10):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > 4096:
                        raise LibraryError('title_too_large', 413)
                    raw.extend(chunk)
        except TimeoutError:
            raise LibraryError('upload_timeout', 408)
        try:
            body = Rename.model_validate_json(bytes(raw))
        except ValidationError:
            raise LibraryError('invalid_title', 422)
        return library.rename(request.state.subject, draft_id, body.title)

    ui_root = Path(__file__).resolve().parents[1]

    @app.get('/music-ui/')
    def music_page():
        return FileResponse(ui_root / 'music-ui.html')

    @app.get('/music-ui/{asset}')
    def music_asset(asset: str):
        files = {'music-page.mjs': 'text/javascript', 'music-client.mjs': 'text/javascript',
                 'music-stage.mjs': 'text/javascript', 'music-timeline.mjs': 'text/javascript',
                 'practice-range.mjs': 'text/javascript', 'practice-picker.mjs': 'text/javascript',
                 'quality.mjs': 'text/javascript',
                 'free-play.mjs': 'text/javascript',
                 'light-preferences.mjs': 'text/javascript',
                 'light-calibration.mjs': 'text/javascript',
                 'calibration.mjs': 'text/javascript',
                 'calibration-panel.mjs': 'text/javascript',
                 'calibration-retest.mjs': 'text/javascript',
                 'calibration-save-state.mjs': 'text/javascript',
                 'strip-probe.mjs': 'text/javascript',
                 'synthesia-engine.mjs': 'text/javascript',
                 'style.css': 'text/css', 'quality.css': 'text/css'}
        if asset not in files:
            raise LibraryError('asset_not_found', 404)
        return FileResponse(ui_root / asset, media_type=files[asset])

    return app
