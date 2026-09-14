"""Compare working firmware to the frozen 0.1.32 source ledger; read-only."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
ledger = json.loads((root / '.tmp/quality-043-signing/build-record.json').read_text())
source = root / '.tmp/quality-043-release/firmware'
working = root / 'firmware'
changed = []
invalid = []
for name, expected in ledger['source_files'].items():
    frozen = source / name
    if not frozen.is_file() or hashlib.sha256(frozen.read_bytes()).hexdigest() != expected:
        invalid.append(name)
    current = working / name
    if not current.is_file():
        changed.append({'file': name, 'status': 'missing'})
    elif hashlib.sha256(current.read_bytes()).hexdigest() != expected:
        changed.append({'file': name, 'status': 'different'})
print(json.dumps({'frozen_ledger_mismatches': invalid, 'working_differences': changed}, indent=2))
raise SystemExit(bool(invalid))
