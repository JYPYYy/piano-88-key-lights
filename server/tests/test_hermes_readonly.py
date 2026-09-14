"""No sockets: mock urllib transport, synthetic tool-host environment only."""
import ast
import io
import json
import sys
import urllib.error
from email.message import Message
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
import hermes_readonly as tool

TOKEN = 'synthetic_tool_credential_not_real_123456789012345'
ENV = {tool.TOKEN_ENV: TOKEN}


def overview():
    return {'device_id': 'test-device', 'server_time': 1000, 'enabled': True, 'last_seen': None,
            'last_seen_semantics': tool.SEMANTICS, 'status': {key: None for key in tool.NUMBERS}}


def logs():
    return {'device_id': 'test-device', 'logs': [{'id': 3, 'ts': 1000, 'line': 'heartbeat_http_success count=42'},
            {'id': 2, 'ts': None, 'line': '[filtered]'}], 'next_before_id': 2,
            'filtered_count': 1, 'order': 'id_desc', 'cursor_semantics': 'exclusive_before_id'}


class Remote(io.BytesIO):
    def __init__(self, body, status=200, headers=None):
        super().__init__(body)
        self.status = status
        self.headers = Message()
        for key, value in (headers if headers is not None else [('Content-Type', 'application/json')]):
            self.headers[key] = value
        self.requested = []

    def read(self, size=-1):
        self.requested.append(size)
        return super().read(size)


def transport(monkeypatch, value=None, body=None, status=200, headers=None, error=None):
    remote = Remote(json.dumps(overview() if value is None else value).encode() if body is None else body, status, headers)
    calls = []

    class MockOpener:
        def open(self, req, timeout):
            calls.append((req, timeout))
            if error is not None:
                raise error
            return remote
    monkeypatch.setattr(tool, 'opener', lambda: MockOpener())
    return remote, calls


def test_fixed_request_and_output(monkeypatch):
    remote, calls = transport(monkeypatch)
    assert tool.fetch('overview', environ=ENV) == overview()
    req, timeout = calls[0]
    assert req.full_url == 'http://127.0.0.1:9311/readonly/v1/overview'
    assert req.method == 'GET' and req.data is None and timeout == 3
    assert req.get_header('Authorization') == 'Bearer ' + TOKEN
    assert set(req.headers) == {'Authorization', 'Accept'}
    assert remote.closed and remote.requested == [32769]
    remote, calls = transport(monkeypatch, logs())
    assert tool.fetch('logs', 2, 4, ENV) == logs()
    assert calls[0][0].full_url.endswith('/logs?limit=2&before_id=4')


def test_proxy_disabled_and_redirect_handler(monkeypatch):
    captured = []
    monkeypatch.setenv('HTTP_PROXY', 'http://invalid.example:9999')
    monkeypatch.setenv('HTTPS_PROXY', 'http://invalid.example:9999')
    monkeypatch.setattr(tool.urllib.request, 'build_opener', lambda *handlers: captured.extend(handlers))
    tool.opener()
    assert captured[0].proxies == {}
    assert isinstance(captured[1], tool.NoRedirect)
    for code in (301, 302, 303, 307, 308):
        with pytest.raises(tool.Failure, match='^READONLY_TOOL_REDIRECT$'):
            captured[1].redirect_request(None, None, code, 'secret', {}, 'http://evil.invalid/' + TOKEN)


@pytest.mark.parametrize('code', [301, 302, 303, 307, 308])
@pytest.mark.parametrize('location', [None, 'http://evil.invalid/path', '/relative', 'file:///private', 'http://[invalid'])
def test_stdlib_redirect_dispatch_closes_response(monkeypatch, code, location):
    director = tool.opener()
    # Real OpenerDirector error dispatch; no HTTP request or socket is created.
    monkeypatch.setattr(director, 'open', lambda *args, **kwargs: pytest.fail('redirect must not follow'))
    req = tool.urllib.request.Request(tool.BASE + 'logs', headers={'Authorization': 'Bearer ' + TOKEN})
    headers = Message()
    if location is not None:
        headers['Location'] = location
    fp = Remote(TOKEN.encode())
    with pytest.raises(tool.Failure, match='^READONLY_TOOL_REDIRECT$'):
        director.error('http', req, fp, code, TOKEN, headers)
    assert fp.closed and fp.requested == []


@pytest.mark.parametrize('code', [301, 302, 303, 307, 308])
def test_base_stdlib_redirect_hook_closes_response(code):
    handler = tool.NoRedirect()
    req = tool.urllib.request.Request(tool.BASE + 'logs', headers={'Authorization': 'Bearer ' + TOKEN})
    fp = Remote(TOKEN.encode())
    headers = Message()
    headers['Location'] = 'http://evil.invalid/path'
    # Exercise base http_error_302 reaching our redirect_request hook as well.
    with pytest.raises(tool.Failure, match='^READONLY_TOOL_REDIRECT$'):
        tool.urllib.request.HTTPRedirectHandler.http_error_302(handler, req, fp, code, TOKEN, headers)
    assert fp.closed and fp.requested == []


@pytest.mark.parametrize('status', [301, 302, 303, 307, 308, 400, 401, 403, 500, 503])
def test_http_error_body_never_read(monkeypatch, status):
    remote, _ = transport(monkeypatch, body=TOKEN.encode(), status=status)
    with pytest.raises(tool.Failure, match='^READONLY_TOOL_(REDIRECT|HTTP)$'):
        tool.fetch('overview', environ=ENV)
    assert remote.requested == [] and remote.closed


@pytest.mark.parametrize('code', [302, 401, 503])
def test_urllib_http_error_closed(monkeypatch, code):
    body = io.BytesIO(TOKEN.encode())
    error = urllib.error.HTTPError('http://secret.invalid', code, TOKEN, {}, body)
    transport(monkeypatch, error=error)
    with pytest.raises(tool.Failure, match='^READONLY_TOOL_(REDIRECT|HTTP)$'):
        tool.fetch('overview', environ=ENV)
    assert body.closed


@pytest.mark.parametrize('error', [TimeoutError(TOKEN), urllib.error.URLError(TOKEN), OSError(TOKEN)])
def test_transport_failure_sanitized(monkeypatch, capsys, error):
    transport(monkeypatch, error=error)
    assert tool.main(['overview'], ENV) == 1
    output = capsys.readouterr()
    assert json.loads(output.out) == {'error': 'READONLY_TOOL_TRANSPORT'} and not output.err
    assert TOKEN not in output.out


@pytest.mark.parametrize('headers', [[], [('Content-Type', 'text/html')],
    [('Content-Type', 'application/json'), ('Content-Type', 'application/json')],
    [('Content-Type', 'application/json; secret=abc')],
    [('Content-Type', 'application/json'), ('Content-Encoding', 'gzip')],
    [('Content-Type', 'application/json'), ('Content-Length', '32769')],
    [('Content-Type', 'application/json'), ('Content-Length', '-1')],
    [('Content-Type', 'application/json'), ('Content-Length', '1')],
    [('Content-Type', 'application/json'), ('Content-Length', '1'), ('Content-Length', '1')]])
def test_headers_rejected(monkeypatch, headers):
    remote, _ = transport(monkeypatch, headers=headers)
    with pytest.raises(tool.Failure):
        tool.fetch('overview', environ=ENV)
    assert remote.closed


@pytest.mark.parametrize('body', [b'x' * 32769, b'bad JSON', b'\xff', b'{"x":1,"x":2}', b'NaN', b'Infinity', b'[' * 4000], ids=lambda body: 'body-{}'.format(len(body)))
def test_bad_or_oversize_json(monkeypatch, body):
    remote, _ = transport(monkeypatch, body=body)
    with pytest.raises(tool.Failure, match='^READONLY_TOOL_(SIZE|JSON)$'):
        tool.fetch('overview', environ=ENV)
    assert remote.closed


@pytest.mark.parametrize('change', [lambda v: v.update(secret=TOKEN), lambda v: v.update(device_id=TOKEN),
    lambda v: v.update(enabled=1), lambda v: v.update(server_time=True),
    lambda v: v.update(last_seen_semantics=TOKEN), lambda v: v.update(device_id='../bad'),
    lambda v: v['status'].update(app_version=TOKEN), lambda v: v['status'].update(uptime_s=TOKEN),
    lambda v: v['status'].update(wifi_rssi=1), lambda v: v['status'].pop('uptime_s')])
def test_overview_schema_rejects_untrusted_fields(monkeypatch, capsys, change):
    value = overview()
    change(value)
    transport(monkeypatch, value)
    assert tool.main(['overview'], ENV) == 1
    output = capsys.readouterr()
    assert json.loads(output.out) == {'error': 'READONLY_TOOL_SCHEMA'}
    assert TOKEN not in output.out and not output.err


@pytest.mark.parametrize('change', [lambda v: v.update(secret='unknown'), lambda v: v.update(next_before_id=1),
    lambda v: v.update(filtered_count=0), lambda v: v.update(order='other'),
    lambda v: v['logs'][0].update(line='password=unknown'),
    lambda v: v['logs'][0].update(line='heartbeat_http_success count=4294967296'),
    lambda v: v['logs'][0].update(line='heartbeat_http_failure status=999'),
    lambda v: v['logs'][0].update(line='heartbeat_http_failure status=200\nsecret'),
    lambda v: v['logs'][0].update(line={'secret': 1}), lambda v: v['logs'][0].update(id=True),
    lambda v: v['logs'][1].update(id=3), lambda v: v['logs'][0].update(id=4),
    lambda v: v['logs'][0].update(ts=-1), lambda v: v['logs'][0].update(extra='bad')])
def test_logs_contract(monkeypatch, change):
    value = logs()
    change(value)
    transport(monkeypatch, value)
    with pytest.raises(tool.Failure, match='^READONLY_TOOL_SCHEMA$'):
        tool.fetch('logs', 2, 4, ENV)


def test_first_page_max_id_and_following_pages(monkeypatch):
    first = logs()
    first['logs'] = [dict(first['logs'][0], id=tool.MAX_ID)]
    first.update(next_before_id=tool.MAX_ID, filtered_count=0)
    _, calls = transport(monkeypatch, first)
    assert tool.fetch('logs', 1, environ=ENV) == first
    assert calls[0][0].full_url == tool.BASE + 'logs?limit=1'
    second = logs()
    _, calls = transport(monkeypatch, second)
    assert tool.fetch('logs', 2, tool.MAX_ID, ENV) == second
    assert calls[0][0].full_url == tool.BASE + 'logs?limit=2&before_id=' + str(tool.MAX_ID)
    empty = dict(second, logs=[], next_before_id=None, filtered_count=0)
    _, calls = transport(monkeypatch, empty)
    assert tool.fetch('logs', 2, 2, ENV) == empty
    assert calls[0][0].full_url == tool.BASE + 'logs?limit=2&before_id=2'
    _, calls = transport(monkeypatch, empty)
    assert tool.fetch('logs', environ=ENV) == empty
    assert calls[0][0].full_url == tool.BASE + 'logs?limit=25'


@pytest.mark.parametrize('ids,before', [([tool.MAX_ID], tool.MAX_ID),
    ([tool.MAX_ID, tool.MAX_ID], None), ([2, 3], None), ([tool.MAX_ID + 1], None)])
def test_first_page_and_explicit_cursor_order_rejections(monkeypatch, ids, before):
    value = logs()
    value['logs'] = [{'id': ident, 'ts': None, 'line': '[filtered]'} for ident in ids]
    value.update(next_before_id=ids[-1], filtered_count=len(ids))
    transport(monkeypatch, value)
    with pytest.raises(tool.Failure, match='^READONLY_TOOL_SCHEMA$'):
        tool.fetch('logs', len(ids), before, ENV)


def test_empty_logs_and_failure_template(monkeypatch):
    value = logs()
    value['logs'][0]['line'] = 'heartbeat_http_failure status=-1'
    transport(monkeypatch, value)
    assert tool.fetch('logs', 2, 4, ENV) == value
    value.update(logs=[], next_before_id=None, filtered_count=0)
    transport(monkeypatch, value)
    assert tool.fetch('logs', environ=ENV) == value


@pytest.mark.parametrize('argv', [[], ['status'], ['reboot'], ['logs', '--url', TOKEN], ['overview', '--token', TOKEN],
    ['overview', '--limit', '1'], ['logs', '--limit', '101'], ['logs', '--limit', '0'],
    ['logs', '--before-id', '0'], ['logs', '--before-id', str(tool.MAX_ID + 1)], ['logs', '--limit', TOKEN],
    ['logs', '--headers', TOKEN], ['logs', '--device-id', 'other-device'], ['logs', '--sql', 'SELECT'],
    ['logs', '--limit', '2', '--limit=3']])
def test_cli_rejected_without_transport(monkeypatch, capsys, argv):
    monkeypatch.setattr(tool, 'opener', lambda: pytest.fail('must not access transport'))
    assert tool.main(argv, ENV) == 1
    output = capsys.readouterr()
    assert json.loads(output.out) == {'error': 'READONLY_TOOL_INPUT'} and not output.err
    assert TOKEN not in output.out


@pytest.mark.parametrize('env', [{}, {tool.TOKEN_ENV: ''}, {tool.TOKEN_ENV: 'short'}, {tool.TOKEN_ENV: TOKEN + '\r\nInjected: true'}])
def test_missing_or_invalid_credential(monkeypatch, capsys, env):
    monkeypatch.setattr(tool, 'opener', lambda: pytest.fail('must not access transport'))
    assert tool.main(['overview'], env) == 1
    assert json.loads(capsys.readouterr().out) == {'error': 'READONLY_TOOL_CREDENTIAL'}


def test_escaped_credential_never_output(monkeypatch, capsys):
    value = overview()
    value['device_id'] = TOKEN
    body = json.dumps(value).replace(TOKEN, ''.join('\\u{:04x}'.format(ord(c)) for c in TOKEN)).encode()
    transport(monkeypatch, body=body)
    assert tool.main(['overview'], ENV) == 1
    assert json.loads(capsys.readouterr().out) == {'error': 'READONLY_TOOL_SCHEMA'}


def test_cli_success_and_python39_syntax(monkeypatch, capsys):
    transport(monkeypatch)
    assert tool.main(['overview'], ENV) == 0
    assert json.loads(capsys.readouterr().out) == overview()
    ast.parse(Path(tool.__file__).read_text(encoding='utf-8'), feature_version=(3, 9))
