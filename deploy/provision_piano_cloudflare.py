"""Restricted credential transfer and read-only Cloudflare gate. Never sources env."""
import base64
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REMOTE_DIR = '/root/.config/piano-cloudflare'
REMOTE_FILE = REMOTE_DIR + '/maintenance.env'

REMOTE = r'''
import json, os, pathlib, stat, sys, urllib.request, urllib.error, urllib.parse
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError('REDIRECT_REJECTED')
def main():
    supplied = json.loads(sys.stdin.read(16384))
    assert os.geteuid() == 0
    directory = pathlib.Path('/root/.config/piano-cloudflare')
    for parent in (pathlib.Path('/root'), pathlib.Path('/root/.config')):
        if not parent.exists(): parent.mkdir(mode=0o700)
        st = parent.lstat()
        assert stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022
    if not directory.exists(): directory.mkdir(mode=0o700)
    st = directory.lstat()
    assert stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o700
    target = directory / 'maintenance.env'
    data = ('CLOUDFLARE_API_TOKEN=' + supplied['token'] + '\n').encode()
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except FileExistsError:
        st = target.lstat()
        assert stat.S_ISREG(st.st_mode) and st.st_uid == 0 and stat.S_IMODE(st.st_mode) == 0o600
        old = target.read_bytes()
        if old != data:
            import time
            backup = directory / ('maintenance.env.backup-' + str(time.time_ns()))
            fd = os.open(backup, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as out:
                out.write(old); out.flush(); os.fsync(out.fileno())
            temporary = directory / ('maintenance.env.new-' + str(time.time_ns()))
            fd = os.open(temporary, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as out:
                out.write(data); out.flush(); os.fsync(out.fileno())
            assert target.read_bytes() == old, 'CONCURRENT_CREDENTIAL_CHANGE'
            os.replace(temporary, target)
    else:
        with os.fdopen(fd, 'wb') as out: out.write(data)
    token = supplied.pop('token')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    evidence = {'host': 'piano.ddou427.me', 'credential_path': str(target), 'credential_root0600_parent0700': True, 'checks': {}}
    def get(label, endpoint, project):
        request = urllib.request.Request('https://api.cloudflare.com/client/v4/' + endpoint,
            headers={'Authorization': 'Bearer ' + token})
        try: response = opener.open(request, timeout=20)
        except urllib.error.HTTPError as error: response = error
        with response:
            payload = json.loads(response.read(1048576))
            row = {'http_status': response.status, 'success': payload.get('success') is True,
                   'error_codes': [x.get('code') for x in payload.get('errors', [])]}
            if row['success']: row['metadata'] = project(payload.get('result'))
            evidence['checks'][label] = row
            return payload.get('result') if row['success'] else None
    verified = get('token_verify', 'user/tokens/verify', lambda r: {k:r.get(k) for k in ('status', 'expires_on', 'not_before')})
    if not verified or verified.get('status') != 'active':
        print(json.dumps(evidence)); return
    zones = get('target_zone', 'zones?name=ddou427.me', lambda r: [{'name':z.get('name'), 'status':z.get('status'), 'plan':(z.get('plan') or {}).get('name')} for z in r])
    if not zones or len(zones) != 1 or zones[0].get('name') != 'ddou427.me' or zones[0].get('status') != 'active':
        print(json.dumps(evidence)); return
    zone = zones[0]['id']
    prefix = 'zones/' + zone
    get('exact_dns', prefix + '/dns_records?name=piano.ddou427.me', lambda r: [{'name':x.get('name'), 'type':x.get('type'), 'proxied':x.get('proxied')} for x in r])
    get('zone_ssl', prefix + '/settings/ssl', lambda r: {'value':r.get('value')})
    get('configuration_rules', prefix + '/rulesets/phases/http_config_settings/entrypoint', lambda r: {'ssl_rule_count':sum('ssl' in (x.get('action_parameters') or {}) for x in r.get('rules',[])), 'piano_explicit_rules':[{'enabled':x.get('enabled',True), 'expression':x.get('expression'), 'ssl':(x.get('action_parameters') or {}).get('ssl')} for x in r.get('rules',[]) if 'piano.ddou427.me' in x.get('expression','')]})
    get('ssl_page_rules', prefix + '/pagerules?status=active', lambda r: {'active_ssl_rule_count':sum(any(a.get('id') == 'ssl' for a in x.get('actions',[])) for x in r), 'piano_explicit_rules':[{'targets':x.get('targets'), 'priority':x.get('priority'), 'ssl_actions':[a for a in x.get('actions',[]) if a.get('id') == 'ssl']} for x in r if 'piano.ddou427.me' in json.dumps(x.get('targets',[]))]})
    get('hostname_aop', prefix + '/origin_tls_client_auth/hostnames', lambda r: [ {k:x.get(k) for k in ('hostname','enabled','status')} for x in (r if isinstance(r,list) else r.get('hostnames',[])) if x.get('hostname') == 'piano.ddou427.me'])
    get('exact_hostname_aop', prefix + '/origin_tls_client_auth/hostnames/piano.ddou427.me', lambda r: {k:r.get(k) for k in ('hostname','enabled','status','cert_status')})
    get('hostname_aop_certificates', prefix + '/origin_tls_client_auth/hostnames/certificates', lambda r: {'count':len(r if isinstance(r,list) else r.get('certs',[]))})
    # Save private raw target-zone ID for subsequent tightly-scoped operations, not in project evidence.
    state = directory / 'target-state.json'
    if not state.exists():
        fd = os.open(state, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd,'w') as out: json.dump({'zone_id':zone, 'hostname':'piano.ddou427.me'},out)
    print(json.dumps(evidence))
try: main()
except Exception as error:
    print(json.dumps({'error_type':type(error).__name__, 'details':'suppressed'})); sys.exit(1)
'''


def parse_env(path):
    values = {}
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        match = re.fullmatch(r'(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=\s*(.*)', line)
        if not match:
            raise ValueError('ENV_SYNTAX_REJECTED')
        key, value = match.groups()
        if key in values:
            raise ValueError('ENV_DUPLICATE_REJECTED')
        if value[:1] in ('"', "'"):
            if len(value) < 2 or value[-1] != value[0]:
                raise ValueError('ENV_QUOTES_REJECTED')
            value = value[1:-1]
        if any(ch in value for ch in ('\x00', '\r', '\n', '$', '`', '\\')):
            raise ValueError('ENV_EXPANSION_REJECTED')
        values[key] = value
    return values


def main():
    path = ROOT / 'cloudflare-ai-maint.env'
    values = parse_env(path)
    print(json.dumps({'env_variables': {key: bool(value) for key, value in values.items()},
                      'source_mtime': path.stat().st_mtime, 'source_not_modified': True}), flush=True)
    if '--readme-metadata' in sys.argv:
        readme = ROOT / 'cloudflare-ai-maint.README.md'
        text = readme.read_text(encoding='utf-8-sig')
        for value in sorted(values.values(), key=len, reverse=True):
            if len(value) >= 8:
                text = text.replace(value, '[REDACTED_ENV_VALUE]')
        text = re.sub(r'[A-Za-z0-9_-]{32,}', '[REDACTED_LONG_LITERAL]', text)
        text = re.sub(r'(?im)^.*(?:Bearer\s+(?!\$)|API_TOKEN\s*=|password\s*[:=]).*$', '[REDACTED_CREDENTIAL_EXAMPLE]', text)
        print(json.dumps({'readme_mtime': readme.stat().st_mtime, 'sanitized_readme': text}, ensure_ascii=True))
        return 0
    token = values.get('CLOUDFLARE_API_TOKEN', '')
    assert re.fullmatch(r'[A-Za-z0-9_-]{20,512}', token), 'TOKEN_FORMAT_REJECTED'
    assert 'ddou427.me' in values.get('CLOUDFLARE_ZONES', '').split(','), 'TARGET_ZONE_NOT_DECLARED'
    ssh = 'C:/Windows/Sysnative/OpenSSH/ssh.exe'
    if not Path(ssh).exists(): ssh = 'C:/Windows/System32/OpenSSH/ssh.exe'
    # Command line carries program only; secret travels exclusively via encrypted stdin.
    encoded = base64.b64encode(REMOTE.encode()).decode()
    command = [ssh, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', 'arm-free',
               'sudo -n /usr/bin/python3.11 -c "import base64;exec(base64.b64decode(\'' + encoded + '\'))"']
    result = subprocess.run(command, input=json.dumps({'token': token}).encode(),
                            capture_output=True, timeout=180)
    del token, values
    if result.returncode:
        print(json.dumps({'ssh_returncode': result.returncode, 'remote_details': 'suppressed'}))
        return 1
    evidence = json.loads(result.stdout)
    # Remote program only emits deliberately projected metadata; stderr is never exposed.
    print(json.dumps(evidence, indent=2))
    (ROOT / '.ai/evidence/piano-cf-arm-20260909.json').write_text(json.dumps(evidence, indent=2)+'\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as error:
        print(json.dumps({'error_type': type(error).__name__, 'details': 'suppressed'}))
        sys.exit(1)
