"""Package explicit sources locally or run NON_RELEASE unsigned IDF link remotely."""
import hashlib
import json
import pathlib
import subprocess
import sys
import tarfile

if sys.argv[1] == 'pack':
    root = pathlib.Path(__file__).resolve().parents[1]
    out = root / '.tmp/research/p0-full-link-20260908'
    out.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out / 'validation-source.tar', 'w') as archive:
        for p in sorted((root / 'firmware').rglob('*')):
            rel = p.relative_to(root / 'firmware')
            if p.is_file() and (p.suffix in ('.c','.h','.txt','.csv') or p.name.startswith(('sdkconfig.defaults','Kconfig.'))) and not any(x.startswith('build') for x in rel.parts):
                archive.add(p, arcname=str(pathlib.Path('firmware') / rel))
    raise SystemExit(0)

home = pathlib.Path.home() / 'piano-build'
out = home / 'NON_RELEASE_validation_only_20260908'
out.mkdir(exist_ok=False)
with tarfile.open(home / 'validation-source.tar') as archive:
    for entry in archive.getmembers():
        if not entry.isfile() or '..' in pathlib.PurePosixPath(entry.name).parts or entry.name.startswith('/'):
            raise SystemExit('unsafe source member')
    archive.extractall(out)
fw = out / 'firmware'
(out / 'DO_NOT_FLASH_OR_OTA.txt').write_text('NON_RELEASE validation only. UNSIGNED. Do not flash, OTA, approve, distribute or sign. No production trust key.\n')
(fw / 'validation.defaults').write_text('CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y\nCONFIG_SECURE_SIGNED_APPS_RSA_SCHEME=y\nCONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT=y\nCONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES=n\nCONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64=""\n')
command = ['idf.py','-B',str(out/'build'),'-D','SDKCONFIG='+str(out/'sdkconfig.validation'),'-D','SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.defaults.release;validation.defaults','build']
with (out/'build.log').open('w') as log:
    result = subprocess.run(command,cwd=fw,stdout=log,stderr=subprocess.STDOUT)
print('BUILD_EXIT='+str(result.returncode), flush=True)
(out/'exit.txt').write_text(str(result.returncode))
if result.returncode == 0:
    with (out/'size.log').open('w') as log:
        subprocess.run(['idf.py','-B',str(out/'build'),'size'],cwd=fw,stdout=log,stderr=subprocess.STDOUT)
    rows=[]
    for p in sorted((out/'build').rglob('*')):
        if p.is_file() and p.suffix in ('.bin','.elf','.map'):
            rows.append(f'{hashlib.sha256(p.read_bytes()).hexdigest()} {p.stat().st_size} {p.relative_to(out)}')
    (out/'artifact-sha256.txt').write_text('\n'.join(rows)+'\n')
    print('\n'.join(rows),flush=True)
raise SystemExit(result.returncode)
