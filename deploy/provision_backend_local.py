"""Called only after caller validates protected Windows credential directory ACL."""
import base64
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys


def main():
    root = Path(__file__).resolve().parents[1]
    directory = Path(sys.argv[1])
    expected = Path(os.environ['LOCALAPPDATA']) / 'PianoLights' / 'credentials'
    assert directory == expected and directory.is_dir()
    password = secrets.token_urlsafe(48)
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 120000).hex()
    credential = directory / ('piano-admin-' + secrets.token_hex(8) + '.txt')
    with credential.open('x', encoding='utf-8') as output:
        output.write('Service: ARM piano-backend (loopback only)\nUsername: piano-admin\nPassword: ' + password + '\n')
    print('CREDENTIAL_FILE=' + str(credential), flush=True)
    # No plaintext password is sent to the server or child environment.
    del password
    files = {}
    for path in sorted((root / 'server/app').glob('*.py')):
        if path.name.startswith(('readonly_', 'midi_', 'music_')):
            continue
        files['app/' + path.name] = base64.b64encode(path.read_bytes()).decode()
    for relative in ('requirements.txt', 'tools/make_admin.py'):
        files[relative] = base64.b64encode((root / 'server' / relative).read_bytes()).decode()
    payload = {'admin_hash': 'pbkdf2$' + salt + '$' + digest, 'files': files,
               'unit': (root / 'deploy/piano-backend.service.candidate').read_text(encoding='utf-8')}
    ssh = 'C:/Windows/System32/OpenSSH/ssh.exe'
    if not Path(ssh).exists():
        ssh = 'C:/Windows/Sysnative/OpenSSH/ssh.exe'
    command = [ssh, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', 'arm-free',
               'sudo -n /usr/bin/python3.11 /home/opc/piano-build/HERMES_DIAG_HANDOFF_20260909/install_backend_authorized.py']
    result = subprocess.run(command, input=json.dumps(payload).encode(), timeout=300)
    return result.returncode


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        print('PROVISION_FAILED_' + type(error).__name__, file=sys.stderr)
        sys.exit(1)
