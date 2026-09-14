"""Synthetic failure injection; no ARM writes, credentials or live sockets."""
import contextlib
import io
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch
import urllib.error

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
# pwd is only needed by serve(); audit projection itself is platform independent.
if sys.platform == 'win32':
    sys.modules.setdefault('pwd', types.SimpleNamespace())
import diagnostics_runtime as runtime
import hermes_readonly as tool

TOKEN = 'synthetic_tool_credential_not_real_123456789012345'
SECRET = 'SECRET_SENTINEL'

class AuditTests(unittest.TestCase):
    def project(self, exc, operation='overview', stage='fetch'):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            runtime.audit_failure(operation, stage, exc)
        self.assertEqual(stdout.getvalue(), '')
        self.assertNotIn(SECRET, stderr.getvalue())
        return json.loads(stderr.getvalue())

    def test_http_failure_keeps_public_error_but_distinguishes_trusted_audit(self):
        for status, expected in ((401, 'HTTP_AUTH'), (403, 'HTTP_AUTH'), (503, 'HTTP_UNAVAILABLE'), (500, 'HTTP_OTHER'), (302, 'HTTP_REDIRECT')):
            body = io.BytesIO(SECRET.encode())
            error = urllib.error.HTTPError('http://invalid/' + SECRET, status, SECRET, {}, body)
            opener = types.SimpleNamespace(open=lambda *a, **kw: (_ for _ in ()).throw(error))
            with patch.object(tool, 'opener', return_value=opener):
                with self.assertRaises(tool.Failure) as caught:
                    tool.fetch('overview', environ={tool.TOKEN_ENV: TOKEN})
            self.assertTrue(body.closed)
            self.assertEqual(str(caught.exception), 'READONLY_TOOL_REDIRECT' if status == 302 else 'READONLY_TOOL_HTTP')
            self.assertEqual(self.project(caught.exception)['category'], expected)

    def test_transport_failures(self):
        for reason, expected in ((TimeoutError(SECRET), 'TIMEOUT'), (ConnectionRefusedError(111, SECRET), 'CONNECT_FAILED')):
            error = urllib.error.URLError(reason)
            opener = types.SimpleNamespace(open=lambda *a, **kw: (_ for _ in ()).throw(error))
            with patch.object(tool, 'opener', return_value=opener):
                with self.assertRaises(tool.Failure) as caught:
                    tool.fetch('logs', environ={tool.TOKEN_ENV: TOKEN})
            self.assertEqual(str(caught.exception), 'READONLY_TOOL_TRANSPORT')
            self.assertEqual(self.project(caught.exception, 'logs')['category'], expected)

    def test_schema_unknown_and_stage_whitelists(self):
        self.assertEqual(self.project(tool.Failure('READONLY_TOOL_SCHEMA'))['category'], 'RESPONSE_SCHEMA')
        self.assertEqual(self.project(tool.Failure(SECRET, SECRET))['category'], 'INTERNAL')
        self.assertEqual(self.project(ValueError(SECRET), SECRET, SECRET),
                         {'event': 'diagnostics_failure', 'operation': 'unknown', 'stage': 'unknown', 'category': 'INTERNAL'})
        for stage, category in (('peer', 'PEER_DENIED'), ('request', 'REQUEST_INVALID'), ('scope', 'SCOPE_MISMATCH')):
            self.assertEqual(self.project(ValueError(SECRET), stage=stage)['category'], category)

    def test_serve_failure_remains_generic_on_socket(self):
        class Done(BaseException):
            pass
        class Connection:
            sent = []
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def settimeout(self, timeout): pass
            def getsockopt(self, *args): return runtime.struct.pack('3i', 1, 981, 981)
            def sendall(self, data): self.sent.append(data)
        conn = Connection()
        class Listener:
            count = 0
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def bind(self, path): pass
            def listen(self, count): pass
            def accept(self):
                self.count += 1
                if self.count > 1: raise Done()
                return conn, None
        path = types.SimpleNamespace(lstat=lambda: types.SimpleNamespace(st_uid=123, st_mode=0o600),
                                     is_file=lambda: True, is_symlink=lambda: False, exists=lambda: False,
                                     read_text=lambda **kw: TOKEN)
        stderr = io.StringIO()
        with patch.object(runtime, 'pwd', types.SimpleNamespace(getpwnam=lambda name: types.SimpleNamespace(pw_uid=981))), \
             patch.object(runtime, 'Path', return_value=path), patch.object(runtime.os, 'getuid', return_value=123, create=True), \
             patch.object(runtime.os, 'chmod'), patch.object(runtime.socket, 'socket', return_value=Listener()), \
             patch.object(runtime.signal, 'SIGALRM', 14, create=True), patch.object(runtime.signal, 'signal'), \
             patch.object(runtime.signal, 'ITIMER_REAL', 0, create=True), patch.object(runtime.signal, 'setitimer', create=True), \
             patch.object(runtime.socket, 'SO_PEERCRED', 17, create=True), \
             patch.object(runtime.socket, 'AF_UNIX', 1, create=True), \
             patch.object(runtime, 'receive', return_value=b'{"operation":"overview"}'), \
             patch.object(tool, 'fetch', side_effect=tool.Failure(SECRET, 'HTTP_UNAVAILABLE')), \
             contextlib.redirect_stderr(stderr):
            with self.assertRaises(Done): runtime.serve()
        self.assertEqual(conn.sent, [b'{"error":"DIAGNOSTICS_UNAVAILABLE"}\n'])
        self.assertEqual(json.loads(stderr.getvalue())['category'], 'HTTP_UNAVAILABLE')
        self.assertNotIn(SECRET, stderr.getvalue())

if __name__ == '__main__':
    unittest.main()
