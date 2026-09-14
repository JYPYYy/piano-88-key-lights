"""Synthetic-only deployment preflight tests; never load the host environment."""
import ast
import hashlib
import importlib.util
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

SERVER = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('isolated_startup_preflight', SERVER / 'app/startup_preflight.py')
preflight = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(preflight)
SALT = '0123456789abcdef' * 2
# Public synthetic password/salt, not a real credential or login attempt.
HASH = 'pbkdf2$' + SALT + '$' + hashlib.pbkdf2_hmac(
    'sha256', b'PUBLIC_TEST_ONLY_password', SALT.encode(), 120000).hex()


def fixture_config(**changes):
    values = dict(preflight.FIXED, ADMIN_USER='admin', ADMIN_PASS_HASH=HASH,
                  BIND_PORT=9310, ALLOWED_ORIGINS=preflight.ORIGINS,
                  CF_ACCESS_TEAM_DOMAIN='', CF_ACCESS_AUD='', CF_ACCESS_ENABLED=False,
                  TOKEN_TTL_S=900, ADMIN_SESSION_ABSOLUTE_S=28800,
                  ADMIN_SESSION_IDLE_S=1800, ADMIN_REAUTH_WINDOW_S=300,
                  DEVICE_RATE_LIMIT_PER_MIN=60, MANIFEST_PUBLIC_KEY_DER_B64='')
    values.update(changes)
    return SimpleNamespace(**values)


def test_canonical_synthetic_hash_and_optional_ota_key():
    assert preflight.validate(fixture_config()) is None
    assert preflight.validate(fixture_config(MANIFEST_PUBLIC_KEY_DER_B64='NOT_CHECKED')) is None


@pytest.mark.parametrize('value', ['', None, 'pbkdf2', HASH + '$extra', HASH.upper(),
    HASH.replace('pbkdf2', 'argon2'), HASH.replace(SALT, 'short'),
    HASH[:-1], HASH + '0', HASH[:-1] + 'g', ' ' + HASH, HASH + '\n'])
def test_bad_hash(value):
    assert preflight.validate(fixture_config(ADMIN_PASS_HASH=value)) == 'E_ADMIN_HASH'


@pytest.mark.parametrize('user', ['', None, ' ', ' admin', 'admin ', 'x'*65, 'a\nb', 'a\x00b'])
def test_bad_admin_name(user):
    assert preflight.validate(fixture_config(ADMIN_USER=user)) == 'E_ADMIN_USER'


@pytest.mark.parametrize('change', [
    {'BASE_DIR': '/tmp/server'}, {'DB_PATH': '/tmp/db'}, {'ARTIFACT_DIR': '/tmp/artifacts'},
    {'BIND_HOST': '0.0.0.0'}, {'BIND_PORT': 8000}, {'ALLOWED_ORIGINS': ('https://public.invalid',)},
    {'CF_ACCESS_TEAM_DOMAIN': 'unapproved'}, {'CF_ACCESS_AUD': 'unapproved'},
    {'TOKEN_TTL_S': 0}, {'DEVICE_RATE_LIMIT_PER_MIN': -1},
    {'ADMIN_SESSION_IDLE_S': 30000}, {'ADMIN_REAUTH_WINDOW_S': 30000},
])
def test_runtime_mismatch(change):
    assert preflight.validate(fixture_config(**change)) == 'E_RUNTIME_CONFIG'


@pytest.mark.parametrize('name,maximum', list(preflight.NUMERIC_MAX.items()))
def test_numeric_upper_bound(name, maximum):
    assert preflight.validate(fixture_config(**{name: maximum})) is None
    assert preflight.validate(fixture_config(**{name: maximum + 1})) == 'E_RUNTIME_CONFIG'


@pytest.mark.parametrize('name', list(preflight.NUMERIC_MAX))
@pytest.mark.parametrize('value', [True, False, 1.0, '1', None, 0, -1, 2**63])
def test_numeric_strict_types_and_out_of_range(name, value):
    assert preflight.validate(fixture_config(**{name: value})) == 'E_RUNTIME_CONFIG'


@pytest.mark.parametrize('change', [
    {'ADMIN_SESSION_ABSOLUTE_S': 1000, 'ADMIN_SESSION_IDLE_S': 1001},
    {'ADMIN_SESSION_ABSOLUTE_S': 100, 'ADMIN_SESSION_IDLE_S': 100,
     'ADMIN_REAUTH_WINDOW_S': 101},
])
def test_relations_still_rejected_within_individual_bounds(change):
    assert preflight.validate(fixture_config(**change)) == 'E_RUNTIME_CONFIG'


def test_sqlite_expiry_values_fit_real_integer_binding():
    # Actual sqlite parameter binding, in-memory only; no production DB/security call.
    # Representative Unix times through year 9999, not a runtime clock framework.
    cfg = fixture_config(**preflight.NUMERIC_MAX)
    assert preflight.validate(cfg) is None
    conn = sqlite3.connect(':memory:')
    try:
        conn.execute('CREATE TABLE expiry (value INTEGER NOT NULL)')
        for now in (0, 1788883200, 2147483647, 253402300799):
            for name in ('TOKEN_TTL_S', 'ADMIN_SESSION_ABSOLUTE_S',
                         'ADMIN_SESSION_IDLE_S', 'ADMIN_REAUTH_WINDOW_S'):
                expires_at = now + getattr(cfg, name)
                assert 0 <= expires_at < 2**63
                conn.execute('INSERT INTO expiry VALUES (?)', (expires_at,))
                assert conn.execute('SELECT value, typeof(value) FROM expiry '
                                    'ORDER BY rowid DESC LIMIT 1').fetchone() == (expires_at, 'integer')
        # Reproduce the review's exact class of overflow and show the gate rejects it.
        with pytest.raises(OverflowError):
            conn.execute('INSERT INTO expiry VALUES (?)', (1788883200 + 2**63,))
        for name in ('TOKEN_TTL_S', 'ADMIN_SESSION_ABSOLUTE_S'):
            assert preflight.validate(fixture_config(**{name: 2**63})) == 'E_RUNTIME_CONFIG'
    finally:
        conn.close()


def test_hash_profile_matches_actual_security_source():
    # Read source only: no importing security/config/db, no authentication calls.
    tree = ast.parse((SERVER / 'app/security.py').read_text(encoding='utf-8'))
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    rounds = next(n.value.value for n in tree.body if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == '_PBKDF2_ROUNDS' for t in n.targets))
    assert rounds == 120000
    source = ast.unparse(functions['hash_secret'])
    assert 'secrets.token_hex(16)' in source
    assert "hashlib.pbkdf2_hmac('sha256', secret.encode(), salt.encode(), _PBKDF2_ROUNDS)" in source
    assert 'digest.hex()' in source
    assert "'pbkdf2${}${}'.format(used_salt, digest)" in ast.unparse(functions['admin_password_hash'])


def synthetic_env():
    return dict(PIANO_BASE_DIR=preflight.FIXED['BASE_DIR'],
                PIANO_DB_PATH=preflight.FIXED['DB_PATH'],
                PIANO_ARTIFACT_DIR=preflight.FIXED['ARTIFACT_DIR'],
                PIANO_BIND_HOST='127.0.0.1', PIANO_BIND_PORT='9310',
                PIANO_ALLOWED_ORIGINS=','.join(preflight.ORIGINS),
                PIANO_ADMIN_USER='admin', PIANO_ADMIN_PASS_HASH=HASH)


@pytest.mark.parametrize('change,remove,code,output', [
    ({}, None, 0, 'STARTUP_PREFLIGHT OK_CONFIG_FORMAT; OTA_READINESS_NOT_CHECKED'),
    ({}, 'PIANO_ADMIN_PASS_HASH', 2, 'STARTUP_PREFLIGHT E_ADMIN_HASH'),
    ({'PIANO_ADMIN_PASS_HASH': ''}, None, 2, 'STARTUP_PREFLIGHT E_ADMIN_HASH'),
    ({'PIANO_ADMIN_PASS_HASH': 'SENSITIVE_SENTINEL'}, None, 2, 'STARTUP_PREFLIGHT E_ADMIN_HASH'),
    ({'PIANO_ADMIN_USER': ''}, None, 2, 'STARTUP_PREFLIGHT E_ADMIN_USER'),
    ({'PIANO_BIND_PORT': 'SENSITIVE_SENTINEL'}, None, 2, 'STARTUP_PREFLIGHT E_CONFIG_LOAD'),
    ({'PIANO_DB_PATH': '/tmp/SENSITIVE_SENTINEL'}, None, 2, 'STARTUP_PREFLIGHT E_RUNTIME_CONFIG'),
    ({'PIANO_TOKEN_TTL_S': str(2**63)}, None, 2, 'STARTUP_PREFLIGHT E_RUNTIME_CONFIG'),
    ({'PIANO_ADMIN_SESSION_ABSOLUTE_S': str(2**63)}, None, 2, 'STARTUP_PREFLIGHT E_RUNTIME_CONFIG'),
])
def test_cli_with_only_synthetic_environment(change, remove, code, output):
    env = synthetic_env()
    env.update(change)
    if remove:
        del env[remove]
    result = subprocess.run([sys.executable, '-B', '-s', '-m', 'app.startup_preflight'],
                            cwd=SERVER, env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == code
    assert (result.stderr if code else result.stdout).strip() == output
    assert (result.stdout if code else result.stderr) == ''
    assert HASH not in result.stdout + result.stderr
    assert 'SENSITIVE_SENTINEL' not in result.stdout + result.stderr


def test_preflight_has_no_database_or_provisioning_imports():
    tree = ast.parse((SERVER / 'app/startup_preflight.py').read_text(encoding='utf-8'))
    imports = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert sorted(imports) == ['from . import config', 'import sys']
    calls = [ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)]
    assert not any(name in calls for name in ('open', 'mkdir', 'db.init', 'connect'))
    assert 'startup_preflight' not in (SERVER / 'app/main.py').read_text(encoding='utf-8')
