#!/usr/bin/env python3
"""Read-only target-host control-plane metadata. Run only on authorized RN host.
No token, account/zone IDs, certificate PEM, origin IPs or other-host records output.
"""
import json
import sys
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

HOST = 'piano.ddou427.me'


def main():
    source = Path('/root/.config/service-secrets/cloudflare.env')
    stat = source.stat()
    if stat.st_uid != 0 or stat.st_mode & 0o077:
        raise RuntimeError('CREDENTIAL_PERMISSIONS_REJECTED')
    values = {}
    for line in source.read_text().splitlines():
        line = line.strip()
        if line.startswith('export '):
            line = line[7:]
        key, sep, value = line.partition('=')
        if sep and key.strip() in ('CF_API_TOKEN', 'CF_ZONE_ID'):
            values[key.strip()] = value.strip().strip('\"\'')
    if '--compare-backup' in sys.argv:
        backup = Path('/root/CascadeProjects/CloudflareManager/.env')
        info = backup.stat()
        if info.st_uid != 0 or info.st_mode & 0o077:
            raise RuntimeError('BACKUP_PERMISSIONS_REJECTED')
        alternate = {}
        for line in backup.read_text().splitlines():
            key, sep, value = line.strip().removeprefix('export ').partition('=')
            if sep and key.strip() in ('CF_API_TOKEN', 'CF_ZONE_ID'):
                alternate[key.strip()] = value.strip().strip('\"\'')
        same = alternate.get('CF_API_TOKEN') == values.get('CF_API_TOKEN')
        print(json.dumps({'backup_root0600': True, 'same_token': same,
                          'same_zone': alternate.get('CF_ZONE_ID') == values.get('CF_ZONE_ID')}))
        if same:
            return
        if alternate.get('CF_ZONE_ID') != values.get('CF_ZONE_ID'):
            raise RuntimeError('BACKUP_ZONE_MISMATCH')
        values = alternate
    token, zone = values['CF_API_TOKEN'], values['CF_ZONE_ID']
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    result = {'host': HOST, 'method': 'GET_ONLY', 'checks': {}}

    def get(label, suffix, project):
        req = urllib.request.Request('https://api.cloudflare.com/client/v4/zones/' + zone + suffix,
                                     headers={'Authorization': 'Bearer ' + token})
        try:
            response = opener.open(req, timeout=20)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            payload = json.loads(response.read(1048576))
            row = {'http_status': response.status, 'success': payload.get('success') is True,
                   'error_codes': [e.get('code') for e in payload.get('errors', [])]}
            if row['success']:
                row['metadata'] = project(payload.get('result'))
            result['checks'][label] = row

    get('zone', '', lambda r: {'name': r.get('name'), 'status': r.get('status'),
                               'plan': (r.get('plan') or {}).get('name')})
    get('exact_dns', '/dns_records?name=' + urllib.parse.quote(HOST),
        lambda r: [{'name': x.get('name'), 'type': x.get('type'), 'proxied': x.get('proxied')} for x in r])
    get('zone_ssl_readonly', '/settings/ssl', lambda r: {'value': r.get('value')})
    get('hostname_aop', '/origin_tls_client_auth/hostnames',
        lambda r: [{'hostname': x.get('hostname'), 'enabled': x.get('enabled'),
                    'status': x.get('status')} for x in (r if isinstance(r, list) else r.get('hostnames', []))
                   if x.get('hostname') == HOST])
    get('exact_hostname_aop', '/origin_tls_client_auth/hostnames/' + HOST,
        lambda r: {'hostname': r.get('hostname'), 'enabled': r.get('enabled'),
                   'status': r.get('status'), 'cert_status': r.get('cert_status')})
    get('hostname_aop_certificates', '/origin_tls_client_auth/hostnames/certificates',
        lambda r: {'certificate_count': len(r if isinstance(r, list) else r.get('certs', [])),
                   'note': 'Count does not establish project ownership or hostname entitlement'})
    print(json.dumps(result))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError('REDIRECT_REJECTED')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'error': type(error).__name__, 'details': 'not emitted'}))
        raise SystemExit(1)
