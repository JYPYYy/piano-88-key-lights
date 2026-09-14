"""Offline exact policy, not systemd verification or deployment authorization.

Reads tracked candidate/source only, never an environment file, credentials or DB.
Default and --deployment-ready exit BLOCKED (2); --static-only checks policy (0).
"""
import argparse
import ast
import re
from pathlib import Path

CANDIDATE = Path(__file__).with_name('piano-readonly.service.candidate')
ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / 'server' / 'app' / 'readonly_config.py'
API = ROOT / 'server' / 'app' / 'readonly_api.py'
BACKEND = Path(__file__).with_name('piano-backend.service.candidate')
DB_PATH = '/var/lib/piano-backend/data/piano.sqlite3'
ENV_NAMES = frozenset(('PIANO_READONLY_ENABLED', 'PIANO_READONLY_DB_PATH',
                       'PIANO_READONLY_DEVICE_ID', 'PIANO_READONLY_TOKEN_SHA256'))
EXEC_START = (
    '/usr/bin/env -i PIANO_READONLY_ENABLED=1 '
    'PIANO_READONLY_DB_PATH=' + DB_PATH + ' '
    'PIANO_READONLY_DEVICE_ID=${PIANO_READONLY_DEVICE_ID} '
    'PIANO_READONLY_TOKEN_SHA256=${PIANO_READONLY_TOKEN_SHA256} '
    '/opt/piano-backend/server/.venv/bin/python -B -s -m uvicorn app.readonly_api:app '
    '--host 127.0.0.1 --port 9311 --workers 1 --no-proxy-headers --no-access-log'
)
EXPECTED = {
    'Unit': {'Description': 'Piano readonly bridge (UNDEPLOYED CANDIDATE)',
             'After': 'network.target piano-backend.service',
             'StartLimitIntervalSec': '300', 'StartLimitBurst': '5'},
    'Service': {
        'Type': 'simple', 'User': 'piano-readonly', 'Group': 'piano-readonly',
        'WorkingDirectory': '/opt/piano-backend/server',
        'EnvironmentFile': '/etc/piano-readonly/readonly.env', 'ExecStart': EXEC_START,
        'UMask': '0077', 'Restart': 'on-failure', 'RestartSec': '5s', 'TimeoutStopSec': '15s',
        'NoNewPrivileges': 'yes', 'ProtectSystem': 'strict', 'ProtectHome': 'yes',
        'PrivateTmp': 'yes', 'PrivateDevices': 'yes',
        'ReadOnlyPaths': '/opt/piano-backend /var/lib/piano-backend/data',
        'InaccessiblePaths': '-/etc/piano-backend -/srv/piano-backend/artifacts',
        'CapabilityBoundingSet': '', 'AmbientCapabilities': '', 'RestrictSUIDSGID': 'yes',
        'RestrictRealtime': 'yes', 'ProtectKernelTunables': 'yes', 'ProtectKernelModules': 'yes',
        'ProtectControlGroups': 'yes', 'RestrictAddressFamilies': 'AF_UNIX AF_INET',
        'IPAddressDeny': 'any', 'IPAddressAllow': 'localhost',
        'MemoryMax': '256M', 'MemorySwapMax': '0', 'CPUQuota': '25%', 'TasksMax': '32',
        'LimitNOFILE': '128', 'LimitCORE': '0', 'StandardOutput': 'journal',
        'StandardError': 'journal', 'SyslogIdentifier': 'piano-readonly'},
    'Install': {'WantedBy': 'multi-user.target'},
}
BLOCKED = (
    'BLOCKED: deployment not authorized or verified. Dedicated bridge UID, root-owned '
    'code/ARM venv, separate restricted env, targeted DB/WAL/SHM ACLs and stable live '
    'read-only WAL behavior are unverified. systemd syntax/expansion/sandbox support '
    'and loopback runtime unverified. Independent credential-holding tool-host UID/IPC '
    'and wrapper token injection are NOT implemented. No credentials or ACLs installed.'
)


def check(text):
    """Exact active directives; not a general unit parser or universal secret scanner."""
    errors = []
    sections = {}
    section = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(('#', ';')):
            continue
        if line.startswith('[') and line.endswith(']'):
            section = line[1:-1]
            if section not in EXPECTED or section in sections:
                errors.append('READONLY_UNIT_SECTION')
            sections.setdefault(section, {})
            continue
        if section not in EXPECTED or '=' not in line or line.endswith('\\'):
            errors.append('READONLY_UNIT_SYNTAX')
            continue
        key, value = line.split('=', 1)
        if key in sections[section]:
            errors.append('READONLY_UNIT_DUPLICATE')
        sections[section][key] = value
    if sections != EXPECTED:
        errors.append('READONLY_UNIT_POLICY')
    return sorted(set(errors))


def check_sources(config_source, api_source, backend_source):
    """Static name/path/entry consistency only; never execute or import app config."""
    try:
        tree = ast.parse(config_source)
        names = {node.args[0].value for node in ast.walk(tree)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                 and node.func.attr == 'get' and isinstance(node.func.value, ast.Name)
                 and node.func.value.id == 'env' and node.args
                 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)}
        api = ast.parse(api_source)
        entry = any(isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == 'app' for target in node.targets)
                    and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
                    and node.value.func.id == 'create_app' for node in api.body)
        paths = re.findall(r'\bPIANO_DB_PATH=([^\s]+)', '\n'.join(
            line for line in backend_source.splitlines() if line.startswith(('ExecStart=', 'ExecStartPre='))))
        if names != ENV_NAMES or not entry or not paths or any(path != DB_PATH for path in paths):
            return ['READONLY_SOURCE_CONTRACT']
        return []
    except (SyntaxError, ValueError, TypeError):
        return ['READONLY_SOURCE_CONTRACT']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--static-only', action='store_true')
    mode.add_argument('--deployment-ready', action='store_true')
    args = parser.parse_args(argv)
    try:
        errors = check(CANDIDATE.read_text(encoding='utf-8'))
        errors += check_sources(CONFIG.read_text(encoding='utf-8'), API.read_text(encoding='utf-8'),
                                BACKEND.read_text(encoding='utf-8'))
    except (OSError, UnicodeError):
        errors = ['READONLY_CANDIDATE_UNAVAILABLE']
    if errors:
        print('\n'.join(sorted(set(errors))))
    elif args.static_only:
        print('PASS: static policy/source consistency only; deployment/runtime/ACL/WAL NOT verified')
    if not args.static_only:
        print(BLOCKED)
    return 2 if errors or not args.static_only else 0


if __name__ == '__main__':
    raise SystemExit(main())
