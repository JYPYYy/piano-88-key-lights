"""Offline text-policy tests only: no app import, env, keys, network or systemd."""
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'deploy' / 'check_backend_candidate.py'
SPEC = importlib.util.spec_from_file_location('backend_candidate_policy', SCRIPT)
policy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(policy)
TEXT = policy.CANDIDATE.read_text(encoding='utf-8')


def test_checked_in_candidate():
    assert policy.check(TEXT) == []


def test_comments_and_blank_lines_are_not_directives():
    assert policy.check('# note\n\n' + TEXT + '\n; another note\n') == []


@pytest.mark.parametrize('old,new', [
    ('--host 127.0.0.1', '--host 0.0.0.0'),
    ('--port 9310', '--port 8000'),
    ('PIANO_BIND_HOST=127.0.0.1', 'PIANO_BIND_HOST=0.0.0.0'),
    ('User=piano-backend', 'User=root'),
    ('Group=piano-backend', 'Group=opc'),
    ('NoNewPrivileges=yes', 'NoNewPrivileges=no'),
    ('ProtectSystem=strict', 'ProtectSystem=full'),
    ('ProtectHome=yes', 'ProtectHome=no'),
    ('PrivateDevices=yes', 'PrivateDevices=no'),
    ('CapabilityBoundingSet=', 'CapabilityBoundingSet=CAP_SYS_ADMIN'),
    ('IPAddressDeny=any', 'IPAddressDeny='),
    ('IPAddressAllow=localhost', 'IPAddressAllow=any'),
    ('MemoryMax=512M', 'MemoryMax=infinity'),
    ('MemorySwapMax=0', 'MemorySwapMax=infinity'),
    ('CPUQuota=50%', 'CPUQuota=1000%'),
    ('UMask=0077', 'UMask=0000'),
    ('LimitCORE=0', 'LimitCORE=infinity'),
    ('Restart=on-failure', 'Restart=no'),
    ('StateDirectoryMode=0700', 'StateDirectoryMode=0777'),
    ('StateDirectory=piano-backend/data', 'StateDirectory=other/data'),
    ('PIANO_DB_PATH=/var/lib/piano-backend/data/piano.sqlite3',
     'PIANO_DB_PATH=/tmp/piano.sqlite3'),
    ('PIANO_ARTIFACT_DIR=/srv/piano-backend/artifacts',
     'PIANO_ARTIFACT_DIR=/home/opc/artifacts'),
    ('ReadWritePaths=/var/lib/piano-backend/data', 'ReadWritePaths=/'),
    ('ReadOnlyPaths=/opt/piano-backend /srv/piano-backend/artifacts', 'ReadOnlyPaths=/opt'),
    ('EnvironmentFile=/etc/piano-backend/backend.env',
     'EnvironmentFile=-/etc/piano-backend/backend.env'),
    ('EnvironmentFile=/etc/piano-backend/backend.env',
     'EnvironmentFile=/home/opc/.env'),
    ('--no-proxy-headers', '--proxy-headers'),
    ('--no-access-log', ''),
    ('(UNDEPLOYED CANDIDATE)', '(DEPLOYMENT APPROVED)'),
])
def test_unsafe_changes_rejected(old, new):
    assert old in TEXT
    assert policy.check(TEXT.replace(old, new))


@pytest.mark.parametrize('section,key', [
    (section, key) for section, fields in policy.EXPECTED.items() for key in fields
])
def test_every_required_directive_cannot_be_removed(section, key):
    value = policy.EXPECTED[section][key]
    line = key + '=' + value + '\n'
    assert line in TEXT
    assert policy.check(TEXT.replace(line, '', 1))


@pytest.mark.parametrize('extra', [
    'ExecStartPre=/bin/sh -c true',
    'ExecStart=/bin/true',
    'User=root',
    'Environment=PIANO_ADMIN_PASS_HASH=TEST_NOT_A_CREDENTIAL',
    'EnvironmentFile=-/tmp/override',
    'PassEnvironment=PIANO_DB_PATH',
    'ReadWritePaths=/',
    'DynamicUser=yes',
    'UnknownDirective=yes',
    'ExecStartPost=/usr/bin/curl https://example.invalid',
])
def test_injected_directives_rejected(extra):
    assert policy.check(TEXT.replace('[Install]', extra + '\n\n[Install]'))


@pytest.mark.parametrize('suffix', [
    '\n[Service]\nUser=piano-backend\n',
    '\n[Unknown]\nEnabled=yes\n',
    '\nDEPLOYMENT_READY=true\n',
    '\n# DEPLOYMENT APPROVED\n',
    '\n# -----BEGIN PRIVATE KEY-----\n',
    '\n# token=TEST_NOT_A_CREDENTIAL\n',
])
def test_fake_ready_sections_and_secret_markers_rejected(suffix):
    assert policy.check(TEXT + suffix)


def test_no_supplied_sensitive_value_in_errors():
    sentinel = 'DO_NOT_ECHO_TEST_VALUE'
    errors = policy.check(TEXT.replace('[Install]', 'Environment=TOKEN=' + sentinel + '\n[Install]'))
    assert errors and sentinel not in '\n'.join(errors)


@pytest.mark.parametrize('args,code,expected', [
    ([], 0, 'static candidate policy only'),
    (['--deployment-ready'], 2, 'BLOCKED:'),
])
def test_real_cli(args, code, expected):
    result = subprocess.run([sys.executable, '-B', str(SCRIPT)] + args,
                            capture_output=True, text=True, timeout=15, cwd=ROOT)
    assert result.returncode == code
    assert expected in result.stdout
    assert result.stderr == ''
    if args:
        assert 'project-exclusive AOP' in result.stdout
        assert 'No Hermes/model/signing authorization' in result.stdout
        assert 'PASS:' not in result.stdout


def test_preflight_matches_runtime_environment_and_cannot_ignore_failure():
    lines = TEXT.splitlines()
    pre = next(line.split('=', 1)[1] for line in lines if line.startswith('ExecStartPre='))
    start = next(line.split('=', 1)[1] for line in lines if line.startswith('ExecStart='))
    assert pre.split(' -m ', 1)[0] == start.split(' -m ', 1)[0]
    assert pre.endswith(' -m app.startup_preflight')
    # No systemd '-' ignore-failure prefix; nonzero preflight blocks ExecStart.
    assert pre.startswith('/usr/bin/env ')
    assert policy.check(TEXT.replace('ExecStartPre=/', 'ExecStartPre=-/'))
    assert policy.check(TEXT.replace(' -m app.startup_preflight', ' -m app.main'))
    assert policy.check(TEXT.replace('ExecStartPre=' + pre, 'ExecStartPre=' + pre.replace(
        'PIANO_DB_PATH=/var/lib/piano-backend/data/piano.sqlite3', 'PIANO_DB_PATH=/tmp/wrong')))


def test_missing_candidate_blocks(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(policy, 'CANDIDATE', tmp_path / 'absent.service.candidate')
    assert policy.main([]) == 2
    assert 'candidate unavailable' in capsys.readouterr().out


def test_ready_always_blocks_even_valid_structure(capsys):
    assert policy.check(TEXT) == []
    assert policy.main(['--deployment-ready']) == 2
    assert 'BLOCKED:' in capsys.readouterr().out
