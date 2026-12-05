"""ARM-only object check using the existing IDF compilation database. Never links/signs."""
import hashlib
import json
from pathlib import Path
import shlex
import subprocess

home = Path.home()/'piano-build'
stage = home/'OFFLINE_DIAG_20260908'
entries = json.loads((home/'src/firmware/build-release/compile_commands.json').read_text())
report = []
for name in ('log_ring.c', 'wifi_sta.c', 'cloud_client.c'):
    entry = next(e for e in entries if e['file'].endswith('/main/'+name))
    args = entry.get('arguments') or shlex.split(entry['command'])
    args = list(args)
    source = stage/'firmware/main'/name
    target = stage/(name+'.o')
    args[args.index('-o')+1] = str(target)
    args = [str(source) if a == entry['file'] else a for a in args]
    result = subprocess.run(args, cwd=stage, capture_output=True, text=True, timeout=90)
    # Fixed files only; do not echo compiler arguments or inherited environment.
    print(name, 'exit', result.returncode, flush=True)
    if result.returncode:
        print(result.stderr)
        raise SystemExit(result.returncode)
    report.append(dict(file=name, source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                       object_sha256=hashlib.sha256(target.read_bytes()).hexdigest(), exit=0,
                       diagnostics=result.stderr))
(stage/'object-results.json').write_text(json.dumps(report, indent=2))
print('OBJECT_ONLY_NOT_RELEASE: three objects compiled, no link/sign/deploy')
