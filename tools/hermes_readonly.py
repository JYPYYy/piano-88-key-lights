"""Restricted diagnostics wrapper candidate, NOT an installed Hermes integration.

A trusted tool host injects PIANO_READONLY_TOOL_TOKEN into this process only.
Never place it in argv or model context. Same-UID arbitrary shell access can read
credentials: production requires a separate tool-host identity/OS boundary.
This wrapper grants no filesystem isolation, installs no credential and uses no suid.
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:9311/readonly/v1/"
# Limit the HTTP-framing-decoded body, not headers or total on-wire traffic.
MAX_BYTES = 32768
MAX_ID = 9223372036854775807
# Per socket operation timeout, not a total request deadline.
TIMEOUT_S = 3
TOKEN_ENV = "PIANO_READONLY_TOOL_TOKEN"
SEMANTICS = "last_recorded_device_contact_not_heartbeat_or_online_proof"
NUMBERS = {
    "uptime_s": (0, 4294967295), "reset_reason": (0, 64), "ota_state": (-1, 10),
    "flash_bytes": (0, 1073741824), "psram_bytes": (0, 1073741824),
    "heap_internal_free": (0, 1073741824), "heap_internal_min_ever": (0, 1073741824),
    "heap_largest_block": (0, 1073741824), "heap_psram_free": (0, 1073741824),
    "wifi_rssi": (-127, 0), "wifi_disconnects": (0, 4294967295),
    "log_pending": (0, 4294967295), "log_dropped": (0, 4294967295),
    "chip_revision": (0, 65535),
}


class Failure(Exception):
    # Trusted toolhost may inspect this enum; CLI/model errors stay unchanged.
    def __init__(self, message, audit_category=None):
        super().__init__(message)
        self.audit_category = audit_category


def http_audit_category(status):
    if status in (401, 403):
        return 'HTTP_AUTH'
    if status == 503:
        return 'HTTP_UNAVAILABLE'
    return 'HTTP_OTHER'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    @staticmethod
    def reject(fp):
        try:
            if fp is not None:
                fp.close()
        finally:
            raise Failure("READONLY_TOOL_REDIRECT") from None

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self.reject(fp)

    def http_error_302(self, req, fp, code, msg, headers):
        # Reject before stdlib parses Location (including absent/invalid targets).
        # open() has not returned: the caller's response context cannot close fp.
        self.reject(fp)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def opener():
    # Do not inherit HTTP(S)_PROXY, system proxies, cookies or caller headers.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def fields(value, expected):
    if type(value) is not dict or set(value) != set(expected):
        raise Failure("READONLY_TOOL_SCHEMA")


def number(value, low, high, nullable=False):
    if nullable and value is None:
        return None
    if type(value) is not int or not low <= value <= high:
        raise Failure("READONLY_TOOL_SCHEMA")
    return value


def scope(value):
    if type(value) is not str or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{3,63}", value) is None:
        raise Failure("READONLY_TOOL_SCHEMA")
    return value


def safe_line(value):
    if type(value) is not str or len(value) > 128:
        raise Failure("READONLY_TOOL_SCHEMA")
    if value == "[filtered]":
        return value
    match = re.fullmatch(r"heartbeat_http_success count=([0-9]{1,10})", value)
    if match and int(match[1]) <= 4294967295:
        return "heartbeat_http_success count={}".format(int(match[1]))
    match = re.fullmatch(r"heartbeat_http_failure status=(-?[0-9]{1,3})", value)
    if match and (int(match[1]) == -1 or 100 <= int(match[1]) <= 599):
        return "heartbeat_http_failure status={}".format(int(match[1]))
    raise Failure("READONLY_TOOL_SCHEMA")


def project(value, operation, limit, before_id):
    if operation == "overview":
        fields(value, ("device_id", "server_time", "enabled", "last_seen", "last_seen_semantics", "status"))
        fields(value['status'], NUMBERS)
        if value['last_seen_semantics'] != SEMANTICS or (value['enabled'] is not None and type(value['enabled']) is not bool):
            raise Failure("READONLY_TOOL_SCHEMA")
        return {"device_id": scope(value['device_id']),
                "server_time": number(value['server_time'], 0, 253402300799),
                "enabled": value['enabled'], "last_seen": number(value['last_seen'], 0, 253402300799, True),
                "last_seen_semantics": SEMANTICS,
                "status": {key: number(value['status'][key], *bounds, nullable=True) for key, bounds in NUMBERS.items()}}
    fields(value, ("device_id", "logs", "next_before_id", "filtered_count", "order", "cursor_semantics"))
    if (value['order'] != 'id_desc' or value['cursor_semantics'] != 'exclusive_before_id'
            or type(value['logs']) is not list or len(value['logs']) > limit):
        raise Failure("READONLY_TOOL_SCHEMA")
    rows = []
    previous = before_id
    for row in value['logs']:
        fields(row, ('id', 'ts', 'line'))
        ident = number(row['id'], 1, MAX_ID)
        if previous is not None and ident >= previous:
            raise Failure("READONLY_TOOL_SCHEMA")
        previous = ident
        rows.append({'id': ident, 'ts': number(row['ts'], 0, 253402300799, True), 'line': safe_line(row['line'])})
    expected_cursor = rows[-1]['id'] if len(rows) == limit else None
    cursor = number(value['next_before_id'], 1, MAX_ID, True)
    filtered = sum(row['line'] == '[filtered]' for row in rows)
    if cursor != expected_cursor or number(value['filtered_count'], 0, limit) != filtered:
        raise Failure("READONLY_TOOL_SCHEMA")
    return {'device_id': scope(value['device_id']), 'logs': rows, 'next_before_id': cursor,
            'filtered_count': filtered, 'order': 'id_desc', 'cursor_semantics': 'exclusive_before_id'}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Failure("READONLY_TOOL_JSON")
        result[key] = value
    return result


def reject_constant(value):
    raise Failure("READONLY_TOOL_JSON")


def fetch(operation, limit=None, before_id=None, environ=None):
    if operation not in ('overview', 'logs') or (operation == 'overview' and (limit is not None or before_id is not None)):
        raise Failure("READONLY_TOOL_INPUT")
    limit = 25 if limit is None else limit
    if (type(limit) is not int or not 1 <= limit <= 100
            or (before_id is not None and (type(before_id) is not int or not 1 <= before_id <= MAX_ID))):
        raise Failure("READONLY_TOOL_INPUT")
    env = os.environ if environ is None else environ
    token = env.get(TOKEN_ENV, '')
    if type(token) is not str or re.fullmatch(r'[A-Za-z0-9_-]{43,128}', token) is None:
        raise Failure('READONLY_TOOL_CREDENTIAL')
    url = BASE + operation
    if operation == 'logs':
        query = {'limit': limit}
        if before_id is not None:
            query['before_id'] = before_id
        url += '?' + urllib.parse.urlencode(query)
    req = urllib.request.Request(url, headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/json'}, method='GET')
    try:
        with opener().open(req, timeout=TIMEOUT_S) as remote:
            status = remote.status
            if 300 <= status < 400:
                raise Failure('READONLY_TOOL_REDIRECT')
            if status != 200:
                raise Failure('READONLY_TOOL_HTTP', http_audit_category(status))
            content_types = remote.headers.get_all('Content-Type', [])
            if len(content_types) != 1 or re.fullmatch(r'application/json(?:;\s*charset=utf-8)?', content_types[0], re.IGNORECASE) is None:
                raise Failure('READONLY_TOOL_CONTENT_TYPE')
            encodings = remote.headers.get_all('Content-Encoding', [])
            if encodings and encodings != ['identity']:
                raise Failure('READONLY_TOOL_CONTENT_TYPE')
            lengths = remote.headers.get_all('Content-Length', [])
            if lengths and (len(lengths) != 1 or re.fullmatch(r'[0-9]{1,8}', lengths[0]) is None or int(lengths[0]) > MAX_BYTES):
                raise Failure('READONLY_TOOL_SIZE')
            body = remote.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES or (lengths and int(lengths[0]) != len(body)):
                raise Failure('READONLY_TOOL_SIZE')
        # Even a syntactically valid device identifier must not echo this credential.
        if token.encode('ascii') in body:
            raise Failure('READONLY_TOOL_SCHEMA')
        try:
            value = json.loads(body.decode('utf-8'), object_pairs_hook=unique_object, parse_constant=reject_constant)
        except (ValueError, UnicodeError, RecursionError):
            raise Failure('READONLY_TOOL_JSON') from None
        projected = project(value, operation, limit, before_id)
        if token in json.dumps(projected, ensure_ascii=True):
            raise Failure('READONLY_TOOL_SCHEMA')
        return projected
    except Failure:
        raise
    except urllib.error.HTTPError as exc:
        exc.close()
        raise Failure('READONLY_TOOL_REDIRECT' if 300 <= exc.code < 400 else 'READONLY_TOOL_HTTP',
                      'HTTP_REDIRECT' if 300 <= exc.code < 400 else http_audit_category(exc.code)) from None
    except Exception as exc:
        reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
        category = 'TIMEOUT' if isinstance(reason, TimeoutError) else 'CONNECT_FAILED'
        raise Failure('READONLY_TOOL_TRANSPORT', category) from None


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes invalid argv, which may contain an accidental key.
        raise Failure('READONLY_TOOL_INPUT')


def main(argv=None, environ=None):
    try:
        parser = Parser(description='Restricted read-only diagnostics; credentials are tool-host injected.', allow_abbrev=False)
        parser.add_argument('operation', choices=('overview', 'logs'))
        parser.add_argument('--limit', type=int)
        parser.add_argument('--before-id', type=int)
        argv = list(sys.argv[1:] if argv is None else argv)
        for option in ('--limit', '--before-id'):
            if sum(arg == option or arg.startswith(option + '=') for arg in argv) > 1:
                raise Failure('READONLY_TOOL_INPUT')
        args = parser.parse_args(argv)
        result = fetch(args.operation, args.limit, args.before_id, environ)
        print(json.dumps(result, ensure_ascii=True, allow_nan=False))
        return 0
    except Failure as exc:
        print(json.dumps({'error': str(exc)}))
        return 1
    except Exception:
        print('{"error": "READONLY_TOOL_INTERNAL"}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
