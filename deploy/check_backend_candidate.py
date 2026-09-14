"""Strict offline candidate policy, NOT a systemd parser or deployment approval.

Reads only the sibling candidate (or supplied text in tests), never env/credentials.
Unknown/duplicate directives, overrides and shell hooks are rejected, not interpreted.
A different safe design requires explicit policy review; this is not a general linter.
"""
import argparse
from pathlib import Path

CANDIDATE = Path(__file__).with_name('piano-backend.service.candidate')
BLOCKED = (
    'BLOCKED: production installation not approved; dedicated user, root-owned code/venv, '
    'required environment file contents/permissions, persistent paths, locked ARM dependencies, '
    'systemd syntax/sandbox support and runtime tests unverified. Deployment preflight checks '
    'admin/config format only, not password provenance; missing public key denies OTA. '
    'Device-public gate remains: approved CF hostname/plan, project-exclusive AOP identity, '
    'certificates, nginx -t and direct-IP Host/SNI negatives. No Hermes/model/signing authorization.'
)

EXEC_START = (
    '/usr/bin/env --unset=PYTHONHOME --unset=PYTHONPATH '
    'PIANO_BASE_DIR=/opt/piano-backend/server '
    'PIANO_DB_PATH=/var/lib/piano-backend/data/piano.sqlite3 '
    'PIANO_ARTIFACT_DIR=/srv/piano-backend/artifacts '
    'PIANO_BIND_HOST=127.0.0.1 PIANO_BIND_PORT=9310 '
    'PIANO_ALLOWED_ORIGINS=http://127.0.0.1:9310,http://localhost:9310 '
    'PIANO_CF_ACCESS_TEAM_DOMAIN= PIANO_CF_ACCESS_AUD= '
    '/opt/piano-backend/server/.venv/bin/python -B -s -m uvicorn app.main:app '
    '--host 127.0.0.1 --port 9310 --workers 1 --no-proxy-headers --no-access-log'
)
EXEC_PREFLIGHT = EXEC_START.split(' -m uvicorn ', 1)[0] + ' -m app.startup_preflight'
EXPECTED = {
    'Unit': {
        'Description': 'Piano device backend (UNDEPLOYED CANDIDATE)',
        'After': 'network.target', 'StartLimitIntervalSec': '300', 'StartLimitBurst': '5',
    },
    'Service': {
        'Type': 'simple', 'User': 'piano-backend', 'Group': 'piano-backend',
        'WorkingDirectory': '/opt/piano-backend/server',
        'EnvironmentFile': '/etc/piano-backend/backend.env', 'ExecStart': EXEC_START,
        'ExecStartPre': EXEC_PREFLIGHT,
        'StateDirectory': 'piano-backend/data', 'StateDirectoryMode': '0700',
        'UMask': '0077', 'Restart': 'on-failure', 'RestartSec': '5s', 'TimeoutStopSec': '30s',
        'NoNewPrivileges': 'yes', 'ProtectSystem': 'strict', 'ProtectHome': 'yes',
        'PrivateTmp': 'yes', 'PrivateDevices': 'yes',
        'ReadOnlyPaths': '/opt/piano-backend /srv/piano-backend/artifacts',
        'ReadWritePaths': '/var/lib/piano-backend/data',
        'CapabilityBoundingSet': '', 'AmbientCapabilities': '',
        'RestrictSUIDSGID': 'yes', 'RestrictRealtime': 'yes',
        'ProtectKernelTunables': 'yes', 'ProtectKernelModules': 'yes',
        'ProtectControlGroups': 'yes', 'RestrictAddressFamilies': 'AF_UNIX AF_INET',
        'IPAddressDeny': 'any', 'IPAddressAllow': 'localhost',
        'MemoryMax': '512M', 'MemorySwapMax': '0', 'CPUQuota': '50%',
        'TasksMax': '64', 'LimitNOFILE': '1024', 'LimitCORE': '0',
        'StandardOutput': 'journal', 'StandardError': 'journal',
        'SyslogIdentifier': 'piano-backend',
    },
    'Install': {'WantedBy': 'multi-user.target'},
}


def check(text):
    """Return fixed diagnostics without echoing possibly sensitive supplied values.

    Exact active allowlist prevents inline credentials. Comments are not audited for
    arbitrary secrets; explicit private-key/credential-assignment markers are refused.
    This is not a universal secret detector or validation of the external env file.
    """
    errors = []
    upper = text.upper()
    markers = ('PRIVATE KEY-----', 'PIANO_ADMIN_PASS_HASH=', 'PASSWORD=',
               'SECRET=', 'TOKEN=', 'API_KEY=', 'DEPLOYMENT_READY=TRUE', 'DEPLOYMENT APPROVED')
    if any(marker in upper for marker in markers):
        errors.append('forbidden credential or readiness marker')
    sections = {}
    current = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(('#', ';')):
            continue
        if line.startswith('[') and line.endswith(']'):
            current = line[1:-1]
            if current not in EXPECTED or current in sections:
                errors.append('unknown or repeated section')
            sections.setdefault(current, {})
            continue
        if current not in EXPECTED or '=' not in line or line.endswith('\\'):
            errors.append('unsupported unit syntax')
            continue
        key, value = line.split('=', 1)
        if key in sections[current]:
            errors.append('duplicate directive')
        sections[current][key] = value
    for section, required in EXPECTED.items():
        actual = sections.get(section, {})
        if set(actual) - set(required):
            errors.append('unapproved directive in ' + section)
        for key, value in required.items():
            if actual.get(key) != value:
                errors.append('missing or unsafe ' + section + '.' + key)
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--deployment-ready', action='store_true')
    args = parser.parse_args(argv)
    try:
        errors = check(CANDIDATE.read_text(encoding='utf-8'))
    except (OSError, UnicodeError):
        errors = ['candidate unavailable or invalid encoding']
    if args.deployment_ready:
        errors.append(BLOCKED)
    print('\n'.join(errors) if errors else
          'PASS: static candidate policy only; no secret/env file read; '
          'systemd syntax/runtime/installation and deployment NOT validated')
    return 2 if errors else 0


if __name__ == '__main__':
    raise SystemExit(main())
