"""Run with sudo python3.11; JSON stdin only, no secrets printed. Fresh install only."""
import base64
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def main():
    os.umask(0o077)
    payload = json.load(sys.stdin)
    roots = [Path(p) for p in ('/opt/piano-backend', '/var/lib/piano-backend', '/srv/piano-backend', '/etc/piano-backend')]
    unit = Path('/etc/systemd/system/piano-backend.service')
    if any(p.exists() or p.is_symlink() for p in roots + [unit]):
        raise RuntimeError('EXISTING_OBJECT_STOP_NO_OVERWRITE')
    for lookup in (pwd.getpwnam, grp.getgrnam):
        try:
            lookup('piano-backend')
        except KeyError:
            continue
        raise RuntimeError('EXISTING_IDENTITY_STOP')
    admin_hash = payload['admin_hash']
    parts = admin_hash.split('$')
    assert len(parts) == 3 and parts[0] == 'pbkdf2' and len(parts[1]) == 32 and len(parts[2]) == 64
    assert all(c in '0123456789abcdef' for c in parts[1] + parts[2])
    run(['useradd', '--system', '--user-group', '--no-create-home', '--home-dir', '/nonexistent', '--shell', '/sbin/nologin', 'piano-backend'])
    identity = pwd.getpwnam('piano-backend')
    for root in roots:
        root.mkdir(mode=0o755 if str(root).startswith(('/opt/', '/srv/')) else 0o700)
    server = roots[0] / 'server'
    server.mkdir(mode=0o755)
    hashes = {}
    for relative, encoded in payload['files'].items():
        path = Path(relative)
        assert not path.is_absolute() and '..' not in path.parts
        assert relative.startswith(('app/', 'tools/')) or relative == 'requirements.txt'
        data = base64.b64decode(encoded, validate=True)
        target = server / path
        target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        with target.open('xb') as output:
            output.write(data)
        target.chmod(0o644)
        hashes[relative] = hashlib.sha256(data).hexdigest()
    for path in (roots[0], roots[2], server, server / 'app', server / 'tools'):
        path.chmod(0o755)
    artifacts = roots[2] / 'artifacts'
    artifacts.mkdir(mode=0o755)
    artifacts.chmod(0o755)
    data_dir = roots[1] / 'data'
    data_dir.mkdir(mode=0o700)
    for path in (roots[1], data_dir):
        os.chown(path, identity.pw_uid, identity.pw_gid)
    env = roots[3] / 'backend.env'
    with env.open('x') as output:
        output.write('PIANO_ADMIN_USER=piano-admin\nPIANO_ADMIN_PASS_HASH=' + admin_hash + '\n')
    env.chmod(0o600)
    run(['/usr/bin/python3.11', '-m', 'venv', str(server / '.venv')])
    python = str(server / '.venv/bin/python')
    run([python, '-m', 'pip', 'install', '--disable-pip-version-check', '--no-cache-dir', '-r', str(server / 'requirements.txt')])
    run([python, '-m', 'pip', 'check'])
    # Root-owned venv needs traversal/read access for the non-login service UID.
    for directory, directories, files in os.walk(server / '.venv'):
        Path(directory).chmod(0o755)
        for name in files:
            path = Path(directory) / name
            if not path.is_symlink():
                path.chmod(0o755 if path.stat().st_mode & 0o111 else 0o644)
    content = payload['unit'].replace('Description=Piano device backend (UNDEPLOYED CANDIDATE)', 'Description=Piano device backend (loopback only)')
    with unit.open('x') as output:
        output.write(content)
    unit.chmod(0o644)
    run(['systemd-analyze', 'verify', str(unit)])
    run(['systemctl', 'daemon-reload'])
    run(['systemctl', 'start', 'piano-backend.service'])
    run(['systemctl', 'is-active', 'piano-backend.service'])
    run(['systemctl', 'enable', 'piano-backend.service'])
    evidence = {'service': 'piano-backend', 'admin_user': 'piano-admin', 'source_sha256': hashes,
                'unit_sha256': hashlib.sha256(content.encode()).hexdigest(), 'public_entry': False,
                'existing_objects': 'absent; no overwrite or backup needed',
                'credential': 'root0600 hash only; plaintext remains local user ACL file'}
    with (roots[3] / 'install-evidence.json').open('x') as output:
        json.dump(evidence, output, indent=2)
    print('PRODUCTION_INSTALL_STARTED_ENABLED; NO_PUBLIC_ENTRY')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('INSTALL_FAILED_' + type(error).__name__, file=sys.stderr)
        sys.exit(1)
