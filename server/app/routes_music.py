"""Authenticated, transient raw-SMF preview. No file or music-library storage."""
import asyncio
import threading

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from .midi_import import import_midi
from .music_schema import Limits, MidiImportError
from .routes_admin import admin_guard

UPLOAD_PATH = "/admin/music/midi-preview"
router = APIRouter(tags=["music"])
LIMITS = Limits()
UPLOAD_TIMEOUT_S = 30
# One admitted upload/parse/serialization per process, no pending upload queue.
# Thread ownership after submission survives request task cancellation.
_slot = threading.Lock()
_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_CODES = frozenset("""invalid_input_type input_too_large invalid_smf_header
unsupported_header_length unsupported_smf_type unsupported_smpte invalid_ppq
track_limit invalid_track_count invalid_track_chunk truncated_track trailing_data
truncated_event invalid_vlq truncated_payload invalid_data_byte event_limit tick_limit
invalid_running_status note_limit invalid_meta_type invalid_meta_length
invalid_tempo invalid_meter unsupported_meter invalid_key_signature
invalid_channel_prefix data_after_end_of_track invalid_status missing_end_of_track
invalid_event invalid_asset_hash invalid_source_order orphan_note_off
nonpositive_note_duration conflicting_tempo conflicting_meter conflicting_key_signature
unsupported_decoded_event dangling_note_on no_notes duration_limit canonical_size_limit""".split())


def _error(status, code, track=None, event=None):
    return JSONResponse(status_code=status, content={"code": code, "track": track, "event": event},
                        headers=_HEADERS)


def _preview_response(data):
    """Worker owns admission until parsing AND response serialization finish."""
    try:
        preview = import_midi(data, LIMITS)
        return Response(preview.model_dump_json(), media_type="application/json", headers=_HEADERS)
    except MidiImportError as exc:
        if exc.code not in _CODES:
            return _error(500, "preview_failed")
        status = 413 if exc.code in {"input_too_large", "event_limit", "note_limit", "track_limit",
                                     "tick_limit", "duration_limit", "canonical_size_limit"} else 422
        track = exc.track if type(exc.track) is int and 0 <= exc.track < LIMITS.max_tracks else None
        event = exc.event if type(exc.event) is int and 0 <= exc.event <= LIMITS.max_events else None
        return _error(status, exc.code, track, event)
    except Exception:
        return _error(500, "preview_failed")
    finally:
        _slot.release()


@router.post(UPLOAD_PATH)
async def midi_preview(request: Request):
    # No Body/File dependency: auth completes before the first receive() call.
    try:
        await run_in_threadpool(admin_guard, request, request.cookies.get("piano_admin"),
                                request.headers.get("x-csrf-token"))
    except HTTPException as exc:
        return _error(exc.status_code, "origin_forbidden" if exc.status_code == 403 else "admin_auth_required")
    except (ValueError, TypeError):
        # urlparse(malformed Referer) and compare_digest(non-ASCII CSRF) can
        # reject malformed header values outside HTTPException. Fail closed.
        return _error(403, "invalid_auth_headers")
    except Exception:
        return _error(500, "authentication_failed")

    def values(name):
        return request.headers.getlist(name)

    content_type = values("content-type")
    if len(content_type) != 1 or content_type[0].lower() != "application/octet-stream":
        return _error(415, "unsupported_media_type")
    if values("content-encoding"):
        return _error(415, "content_encoding_not_supported")
    lengths = values("content-length")
    transfer = values("transfer-encoding")
    if transfer and (transfer != ["chunked"] or lengths):
        return _error(422, "invalid_framing")
    declared = None
    if lengths:
        text = lengths[0]
        if len(lengths) != 1 or not text or len(text) > 20 or any(c not in "0123456789" for c in text):
            return _error(422, "invalid_content_length")
        declared = int(text)
        if declared > LIMITS.max_bytes:
            return _error(413, "input_too_large")
    if not _slot.acquire(blocking=False):
        response = _error(503, "preview_busy")
        response.headers["Retry-After"] = "1"
        return response
    submitted = False
    try:
        data = bytearray()
        # Bound stalled admitted uploads too. Socket/proxy buffering is separate.
        async with asyncio.timeout(UPLOAD_TIMEOUT_S):
            async for chunk in request.stream():
                if len(chunk) > LIMITS.max_bytes - len(data):
                    return _error(413, "input_too_large")
                data.extend(chunk)
        if declared is not None and declared != len(data):
            return _error(422, "content_length_mismatch")
        future = asyncio.get_running_loop().run_in_executor(None, _preview_response, bytes(data))
        submitted = True
        # Shield prevents cancelling a queued executor future (which would never
        # enter its finally). A disconnected caller cannot free a running slot.
        return await asyncio.shield(future)
    except TimeoutError:
        return _error(408, "upload_timeout")
    except ClientDisconnect:
        return _error(422, "upload_disconnected")
    finally:
        if not submitted:
            _slot.release()
