"""Capture an explicit source-only baseline/candidate; never traverse keys or artifacts."""
import argparse
import difflib
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / '.tmp/research/p0-user-public-candidate-20260908'
HISTORICAL_BASELINE = ROOT / '.tmp/research/p0-takeover-20260908/baseline.json'


def sources():
    for folder in ('firmware', 'server', 'deploy', 'scripts'):
        for p in sorted((ROOT / folder).rglob('*')):
            rel = p.relative_to(ROOT).as_posix()
            if any(part.startswith(('build', '.venv', '__pycache__')) or part in ('keys', 'artifacts', 'data') for part in p.relative_to(ROOT).parts[:-1]):
                continue
            if p.is_file() and (p.suffix in ('.c', '.h', '.py', '.sh', '.txt', '.csv', '.md', '.candidate') or p.name.startswith(('sdkconfig.', 'Kconfig.'))):
                yield rel, p.read_bytes()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=('baseline', 'candidate'))
    args = parser.parse_args()
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    snapshot = {name: data.decode('utf-8') for name, data in sources()}
    baseline = EVIDENCE / 'baseline.json'
    if args.mode == 'baseline':
        if baseline.exists():
            raise SystemExit('Refusing to replace baseline')
        baseline.write_text(json.dumps(snapshot, ensure_ascii=False), encoding='utf-8')
    else:
        before = json.loads(HISTORICAL_BASELINE.read_text(encoding='utf-8'))
        patch = []
        for name in sorted(before.keys() | snapshot.keys()):
            patch.extend(difflib.unified_diff(before.get(name, '').splitlines(True), snapshot.get(name, '').splitlines(True), fromfile='before/' + name, tofile='after/' + name))
        (EVIDENCE / 'candidate.patch').write_text(''.join(patch), encoding='utf-8')
    rows = [f'{hashlib.sha256(data).hexdigest()}  {name}' for name, data in sources()]
    text = '\n'.join(rows) + '\n'
    (EVIDENCE / (args.mode + '-sha256.txt')).write_text(text, encoding='utf-8')
    print(f'{args.mode}: files={len(rows)} tree_sha256={hashlib.sha256(text.encode()).hexdigest()}')


if __name__ == '__main__':
    main()
