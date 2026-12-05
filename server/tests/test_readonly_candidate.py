"""Offline static candidate tests; never read deployment env, DB or credentials."""
import ast
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('readonly_candidate_check', ROOT / 'deploy' / 'check_readonly_candidate.py')
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)


def candidate():
    return check.CANDIDATE.read_text(encoding='utf-8')


def sources():
    return [path.read_text(encoding='utf-8') for path in (check.CONFIG, check.API, check.BACKEND)]


def test_candidate_and_source_contract():
    assert check.check(candidate()) == []
    assert check.check_sources(*sources()) == []
    ast.parse(Path(check.__file__).read_text(encoding='utf-8'), feature_version=(3, 9))


@pytest.mark.parametrize('old,new', [
    ('User=piano-readonly', 'User=hermes'), ('Group=piano-readonly', 'Group=piano-backend'),
    ('--host 127.0.0.1', '--host 0.0.0.0'), ('--port 9311', '--port 9310'),
    ('--workers 1', '--workers 2'), ('--no-proxy-headers', '--proxy-headers'),
    ('--no-access-log', '--access-log'), ('app.readonly_api:app', 'app.main:app'),
    ('/usr/bin/env -i ', '/usr/bin/env '),
    ('PIANO_READONLY_ENABLED=1', 'PIANO_READONLY_ENABLED=0'),
    ('PIANO_READONLY_DB_PATH=/var/lib/piano-backend/data/piano.sqlite3', 'PIANO_READONLY_DB_PATH=/tmp/other.sqlite'),
    ('PIANO_READONLY_TOKEN_SHA256=${PIANO_READONLY_TOKEN_SHA256}', 'PIANO_READONLY_TOKEN_SHA256=synthetic-secret'),
    ('EnvironmentFile=/etc/piano-readonly/readonly.env', 'EnvironmentFile=/etc/piano-backend/backend.env'),
    ('EnvironmentFile=/etc/piano-readonly/readonly.env', 'EnvironmentFile=-/etc/piano-readonly/readonly.env'),
    ('NoNewPrivileges=yes', 'NoNewPrivileges=no'), ('ProtectSystem=strict', 'ProtectSystem=full'),
    ('ReadOnlyPaths=', 'ReadWritePaths='), ('IPAddressDeny=any', 'IPAddressDeny='),
    ('IPAddressAllow=localhost', 'IPAddressAllow=any'), ('MemoryMax=256M', 'MemoryMax=infinity'),
    ('CapabilityBoundingSet=', 'CapabilityBoundingSet=CAP_DAC_OVERRIDE'),
])
def test_policy_mutations_rejected(old, new):
    assert old in candidate()
    errors = check.check(candidate().replace(old, new))
    assert errors and 'synthetic-secret' not in str(errors)


@pytest.mark.parametrize('extra', [
    'SupplementaryGroups=piano-backend', 'ExecStartPost=/bin/true',
    'Environment=PIANO_READONLY_TOOL_TOKEN=synthetic-secret', 'ReadWritePaths=/var/lib/piano-backend/data',
    'StateDirectory=piano-backend/data', 'BindPaths=/tmp:/var/lib/piano-backend/data',
    'Environment=SQLITE_URI=immutable=1', 'PassEnvironment=PIANO_ADMIN_PASS_HASH',
    'User=piano-readonly', 'ExecStart=', '[Service]', '[Unknown]\nSetting=yes',
])
def test_unknown_duplicate_overrides_rejected(extra):
    text = candidate().replace('[Install]', extra + '\n\n[Install]')
    errors = check.check(text)
    assert errors and 'synthetic-secret' not in str(errors)


@pytest.mark.parametrize('text', ['', '[Unit]\nBad', '[Unit]\nDescription=x\\', 'Unknown=secret'])
def test_malformed_or_missing_unit(text):
    assert check.check(text)


@pytest.mark.parametrize('index,old,new', [
    (0, 'PIANO_READONLY_DEVICE_ID', 'PIANO_DIFFERENT_DEVICE_ID'),
    (0, 'PIANO_READONLY_TOKEN_SHA256', 'PIANO_ADMIN_PASS_HASH'),
    (1, 'app = create_app()', 'other = create_app()'),
    (2, 'PIANO_DB_PATH=/var/lib/piano-backend/data/piano.sqlite3', 'PIANO_DB_PATH=/tmp/changed.sqlite'),
])
def test_source_drift_rejected(index, old, new):
    text = sources()
    assert old in text[index]
    text[index] = text[index].replace(old, new)
    assert check.check_sources(*text) == ['READONLY_SOURCE_CONTRACT']


def test_invalid_source_fixed_error():
    text = sources()
    text[0] = 'invalid syntax synthetic-secret!'
    assert check.check_sources(*text) == ['READONLY_SOURCE_CONTRACT']


@pytest.mark.parametrize('args', [[], ['--deployment-ready']])
def test_deployment_always_blocked(args, capsys):
    assert check.main(args) == 2
    output = capsys.readouterr().out
    assert 'BLOCKED:' in output and 'NOT implemented' in output
    assert 'PASS:' not in output


def test_static_only_does_not_read_env_or_db(monkeypatch, capsys):
    allowed = {check.CANDIDATE, check.CONFIG, check.API, check.BACKEND}
    original = Path.read_text
    touched = []

    def restricted(path, *args, **kwargs):
        assert path in allowed
        touched.append(path)
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_text', restricted)
    assert check.main(['--static-only']) == 0
    assert set(touched) == allowed
    assert 'deployment/runtime/ACL/WAL NOT verified' in capsys.readouterr().out


def test_missing_candidate_sanitized(monkeypatch, capsys):
    def missing(*args, **kwargs):
        raise OSError('synthetic-secret-path')
    monkeypatch.setattr(Path, 'read_text', missing)
    assert check.main(['--static-only']) == 2
    assert capsys.readouterr().out.strip() == 'READONLY_CANDIDATE_UNAVAILABLE'


def test_wal_and_isolation_prerequisites_documented_in_candidate():
    text = candidate()
    for required in ('0700', '0077', 'targeted ACLs', '-wal', '-shm', '503', 'immutable=1',
                     'Independent', 'NOT DEPLOYED'):
        if required == 'Independent':
            assert 'Separate trusted tool-host UID' in text
        else:
            assert required in text
    active = '\n'.join(line for line in text.splitlines() if not line.startswith('#'))
    assert 'immutable=1' not in active
    assert 'ReadWritePaths=' not in active and 'SupplementaryGroups=' not in active
    assert 'PIANO_READONLY_TOOL_TOKEN' not in active and 'backend.env' not in active
