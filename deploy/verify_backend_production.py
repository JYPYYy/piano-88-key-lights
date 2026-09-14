"""Read-only production metadata and bounded unauthenticated HTTP checks; no env reads."""
import json
import os
from pathlib import Path
import pwd
import subprocess
import urllib.error
import urllib.request


def main():
    checks = {}
    def command(*args):
        return subprocess.run(args, capture_output=True, text=True, check=False).stdout.strip()
    checks['unit'] = command('systemctl', 'show', 'piano-backend.service', '--property=ActiveState,SubState,User,Group,MainPID,UnitFileState,MemoryCurrent,ExecMainStatus')
    checks['existing_services'] = command('systemctl', 'is-active', 'nginx', 'cloudflared', 'hermes-gateway').splitlines()
    checks['listeners'] = command('ss', '-ltnp', 'sport', '=', ':9310')
    paths = ['/opt/piano-backend/server', '/opt/piano-backend/server/.venv', '/srv/piano-backend/artifacts',
             '/var/lib/piano-backend/data', '/etc/piano-backend', '/etc/piano-backend/backend.env',
             '/etc/systemd/system/piano-backend.service']
    checks['permissions'] = {p: {'uid': Path(p).stat().st_uid, 'gid': Path(p).stat().st_gid,
                                 'mode': oct(Path(p).stat().st_mode & 0o777)} for p in paths}
    identity = pwd.getpwnam('piano-backend')
    checks['identity'] = {'uid': identity.pw_uid, 'gid': identity.pw_gid, 'shell': identity.pw_shell, 'home': identity.pw_dir}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    checks['http'] = {}
    for path, expected in [('/healthz', 200), ('/admin/overview', 401), ('/api/v1/device/update/manifest', 401)]:
        request = urllib.request.Request('http://127.0.0.1:9310' + path)
        try:
            response = opener.open(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            checks['http'][path] = {'status': response.status, 'expected': expected,
                                    'pass': response.status == expected, 'cache_control': response.headers.get('Cache-Control')}
    checks['service_uid_permissions'] = {}
    for label, args in [('source_not_writable', ['test', '!', '-w', '/opt/piano-backend/server/app/main.py']),
                        ('artifact_not_writable', ['test', '!', '-w', '/srv/piano-backend/artifacts']),
                        ('env_not_readable', ['test', '!', '-r', '/etc/piano-backend/backend.env']),
                        ('state_writable', ['test', '-w', '/var/lib/piano-backend/data'])]:
        checks['service_uid_permissions'][label] = subprocess.run(['runuser', '-u', 'piano-backend', '--'] + args).returncode == 0
    checks['passed'] = (all(x['pass'] for x in checks['http'].values())
                        and all(checks['service_uid_permissions'].values())
                        and checks['existing_services'] == ['active'] * 3
                        and 'ActiveState=active' in checks['unit'])
    print(json.dumps(checks))
    return 0 if checks['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
