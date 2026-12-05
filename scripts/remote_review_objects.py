"""Compile only reviewed C objects with installed IDF compile database; never link/sign."""
import json
import pathlib
import shlex
import subprocess
import hashlib

home = pathlib.Path.home() / 'piano-build'
source = home / 'review-objects-20260908'
source.mkdir(exist_ok=True)
# Only source files explicitly transferred beside this script are inputs.
for name in ('ota_update.c','manifest_verify.c','manifest_verify.h'):
    src = home / name
    (source / name).write_bytes(src.read_bytes())
build = home / 'src/firmware/build-release'
entries = json.loads((build / 'compile_commands.json').read_text())
entry = next(e for e in entries if e['file'].endswith('/main/ota_update.c'))
args = entry.get('arguments') or shlex.split(entry['command'])
report = ['OBJECT-ONLY; no linker, signer, private-key access, flashable artifact or installation.']
failed = False
for name in ('ota_update.c','manifest_verify.c'):
    cmd = list(args)
    cmd[cmd.index('-o') + 1] = str(source / (name + '.o'))
    cmd = [str(source / name) if a == entry['file'] else a for a in cmd]
    cmd[1:1] = ['-I' + str(source), '-DCONFIG_PIANO_RELEASE_SEQUENCE=1', '-DCONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64="OBJECT_COMPILE_ONLY_NOT_A_KEY"']
    result = subprocess.run(cmd, cwd=entry['directory'], capture_output=True, text=True)
    # Don't print generated compile arguments (existing signing path may be a macro).
    report += [name + ': exit=' + str(result.returncode), result.stdout, result.stderr]
    failed |= result.returncode != 0
    obj = source / (name + '.o')
    if result.returncode == 0:
        report.append(name + '.o sha256=' + hashlib.sha256(obj.read_bytes()).hexdigest())
(source / 'object-results.txt').write_text('\n'.join(report))
print('\n'.join(report))
raise SystemExit(1 if failed else 0)
