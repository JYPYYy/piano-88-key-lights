"""Run local offline checks and persist non-secret evidence, no remote operations."""
import importlib.metadata
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '.tmp/research/p0-offline-package-20260908'
commands = [
    ([sys.executable, '-m', 'pytest', 'server/tests/test_manifest_security.py', 'server/tests/test_offline_package.py', '-q', '-p', 'no:cacheprovider'], 0),
    ([sys.executable, 'deploy/check_device_candidate.py'], 0),
    ([sys.executable, 'deploy/check_device_candidate.py', '--deployment-ready'], 2),
]
rows = ['Local offline tests only; no C build, hardware, network or real release signing.', sys.version]
for package in ('cryptography','fastapi','httpx','pydantic','pytest'):
    rows.append(package + '=' + importlib.metadata.version(package))
failed = False
for command, expected in commands:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    rows.extend(['COMMAND: ' + ' '.join(command), f'EXIT: {result.returncode}; EXPECTED: {expected}', result.stdout, result.stderr])
    failed |= result.returncode != expected
OUT.mkdir(parents=True, exist_ok=True)
(OUT / 'tests.txt').write_text('\n'.join(rows), encoding='utf-8')
print('\n'.join(rows))
raise SystemExit(1 if failed else 0)
