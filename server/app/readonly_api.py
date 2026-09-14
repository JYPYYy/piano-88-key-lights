"""Standalone diagnostics ASGI app. Deployment MUST bind only to loopback.

The trusted service, not Hermes, owns DB access. OS credential/file separation is
still required; a local address check is not an OS sandbox. No admin imports.
"""
import hashlib
import hmac
import ipaddress
import re
import threading
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .readonly_config import load
from .readonly_store import Store, Unavailable, MAX_ID, MAX_ROWS
from . import readonly_projection as projection

# JSON body budget only, not the total HTTP response (headers/framing included).
MAX_RESPONSE_BYTES = 32768


class Window:
    """One process-wide fixed-size bucket, never an attacker-keyed dictionary."""
    def __init__(self, maximum, clock=time.monotonic):
        self.maximum = maximum
        self.clock = clock
        self.start = clock()
        self.count = 0
        self.lock = threading.Lock()

    def allow(self):
        with self.lock:
            now = self.clock()
            if now - self.start >= 60:
                self.start, self.count = now, 0
            if self.count >= self.maximum:
                return False
            self.count += 1
            return True


def response(code, error):
    return JSONResponse({"error": error}, status_code=code)


def create_app(settings=None):
    settings = load() if settings is None else settings.validate()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    app.state.pre_auth = Window(120)
    app.state.authed = Window(60)
    app.state.slots = threading.BoundedSemaphore(4)
    store = Store(settings.db_path, settings.device_id) if settings.enabled else None

    @app.middleware("http")
    async def guard(request, call_next):
        result = None
        if not settings.enabled:
            result = response(404, "READONLY_DISABLED")
        else:
            try:
                local = request.client is not None and ipaddress.ip_address(request.client.host).is_loopback
            except ValueError:
                local = False
            if not local:
                result = response(403, "READONLY_LOOPBACK_REQUIRED")
            elif not app.state.pre_auth.allow():
                result = response(429, "READONLY_RATE_LIMIT")
            else:
                headers = request.headers.getlist("authorization")
                supplied = headers[0] if len(headers) == 1 else ""
                token = supplied[7:] if supplied.startswith("Bearer ") else ""
                # A 32-byte urlsafe random token has 43 characters. Limit before hashing.
                valid_shape = re.fullmatch(r"[A-Za-z0-9_-]{43,128}", token) is not None
                digest = hashlib.sha256(token.encode("utf-8")).hexdigest() if valid_shape else "0" * 64
                matched = hmac.compare_digest(digest, settings.token_sha256)
                if not valid_shape or not matched:
                    result = response(401, "READONLY_UNAUTHORIZED")
                elif not app.state.authed.allow():
                    result = response(429, "READONLY_RATE_LIMIT")
                elif len(request.scope.get("query_string", b"")) > 256:
                    result = response(400, "READONLY_QUERY_INVALID")
        if result is None:
            try:
                result = await call_next(request)
            except Exception:
                # Never render driver exceptions, configuration values or raw data.
                result = response(503, "READONLY_UNAVAILABLE")
        result.headers["Cache-Control"] = "no-store"
        result.headers["X-Content-Type-Options"] = "nosniff"
        return result

    def bounded_result(work):
        if not app.state.slots.acquire(blocking=False):
            return response(503, "READONLY_BUSY")
        try:
            result = work()
            if isinstance(result, JSONResponse):
                return result
            result = JSONResponse(result)
            if len(result.body) > MAX_RESPONSE_BYTES:
                return response(503, "READONLY_RESPONSE_BUDGET")
            return result
        except Unavailable:
            return response(503, "READONLY_STORE_UNAVAILABLE")
        finally:
            app.state.slots.release()

    if settings.enabled:
        @app.get("/readonly/v1/overview")
        def overview(request: Request):
            if request.query_params:
                return response(400, "READONLY_QUERY_INVALID")

            def work():
                row = store.overview()
                if row is None:
                    return response(404, "READONLY_DEVICE_NOT_FOUND")
                return projection.overview(row, settings.device_id, int(time.time()))
            return bounded_result(work)

        @app.get("/readonly/v1/logs")
        def logs(request: Request):
            values = request.query_params
            if any(key not in ("limit", "before_id") or len(values.getlist(key)) != 1 for key in values):
                return response(400, "READONLY_QUERY_INVALID")
            limit_text, before_text = values.get("limit", "25"), values.get("before_id")
            if (re.fullmatch(r"[1-9][0-9]{0,2}", limit_text) is None
                    or (before_text is not None
                        and re.fullmatch(r"[1-9][0-9]{0,18}", before_text) is None)):
                return response(400, "READONLY_QUERY_INVALID")
            limit = int(limit_text)
            # Absent cursor includes MAX_ID; an explicit cursor remains exclusive.
            before = int(before_text) if before_text is not None else None
            if limit > MAX_ROWS or (before is not None and before > MAX_ID):
                return response(400, "READONLY_QUERY_INVALID")

            def work():
                rows = [projection.log_row(row) for row in store.logs(limit, before)]
                # Exclusive descending cursor. A full final page may lead to an empty page.
                return {"device_id": settings.device_id, "logs": rows,
                        "next_before_id": rows[-1]["id"] if len(rows) == limit else None,
                        "filtered_count": sum(row["line"] == "[filtered]" for row in rows),
                        "order": "id_desc", "cursor_semantics": "exclusive_before_id"}
            return bounded_result(work)

    return app


# Invalid environment fails application import with a fixed, value-free error code.
app = create_app()
