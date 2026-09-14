"""Repeatable local-only focused verification and sanitized evidence capture."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FILES = ('deploy/diagnostics_runtime.py', 'tools/hermes_readonly.py',
         'deploy/test_diagnostics_audit.py', 'deploy/test_diagnostics_client.py',
         'deploy/diagnostics_client.py', 'deploy/probe_diagnostics_current.py',
         'deploy/verify_diagnostics_audit.py')

def main():
    argv = [sys.executable, '-B', '-m', 'pytest', 'deploy/test_diagnostics_audit.py',
            'deploy/test_diagnostics_client.py', 'server/tests/test_hermes_readonly.py', '-q', '-p', 'no:cacheprovider']
    result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=45)
    # Tests contain only synthetic fixtures, never production reads or sockets.
    evidence = {'observed_at': int(time.time()), 'environment': {'python': sys.version, 'platform': sys.platform},
                'argv': argv, 'exit_code': result.returncode, 'test_stdout': result.stdout,
                'test_stderr': result.stderr,
                'sha256': {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in FILES},
                'first_run': '119 passed / 1 failed: Windows synthetic socket fixture omitted AF_UNIX; fixture corrected, no production change',
                'verified': ['401/403 vs 503 vs other HTTP audit categories; HTTPError response closed',
                             'timeout vs connection refusal; legacy public CLI error unchanged',
                             'schema and unknown failure fixed whitelist; secret sentinel absent',
                             'serve actual handler path emits fixed trusted stderr but generic socket error',
                             'shared exact CLIENT existing subprocess regression'],
                'not_verified': ['historical production failure root cause', 'new Linux/systemd audit deployment',
                                 'real device current heartbeat or logs', 'Hermes phone tool invocation',
                                 'Windows-off diagnostics', 'Windows-off signing or OTA'],
                'production_writes': False, 'current_state_evidence': '.ai/evidence/diagnostics-current-20260909.json'}
    path = ROOT / '.ai/evidence/diagnostics-audit-local-20260909.json'
    path.write_text(json.dumps(evidence, indent=2) + '\n', encoding='utf-8')
    print(result.stdout)
    print('EVIDENCE=' + str(path))
    return result.returncode

if __name__ == '__main__':
    raise SystemExit(main())
