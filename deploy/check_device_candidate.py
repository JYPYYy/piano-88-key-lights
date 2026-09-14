"""Offline structural preflight. This never authorizes or executes deployment."""
from pathlib import Path
import argparse


def check(text):
    errors = []
    active = '\n'.join(line for line in text.splitlines() if not line.lstrip().startswith('#'))
    for required in ('ssl_verify_client on;', 'ssl_verify_depth 1;', 'PROJECT-AOP-CA',
                     '$ssl_server_name', '$host', '$ssl_client_verify',
                     'location /api/v1/device/', 'proxy_cache off;', 'return 404;'):
        if required not in active:
            errors.append('missing: ' + required)
    if active.count('server {') != 1 or 'location /admin' in active:
        errors.append('public management or extra server')
    if active.count('proxy_pass ') != 1 or 'proxy_pass http://127.0.0.1:9310;' not in active:
        errors.append('unexpected upstream')
    return errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--deployment-ready', action='store_true')
    args = parser.parse_args()
    text = Path(__file__).with_name('piano-origin.conf.candidate').read_text(encoding='utf-8')
    errors = check(text)
    if args.deployment_ready:
        errors.append('BLOCKED: requires approved CF hostname/plan, project-exclusive AOP issuance/trust evidence, certificate provisioning, nginx -t and direct-IP Host/SNI negative tests; none supplied')
    print('\n'.join(errors) if errors else 'PASS: candidate structure only; deployment NOT validated')
    raise SystemExit(2 if errors else 0)
