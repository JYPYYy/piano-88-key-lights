"""Relink isolated validation source with a valid PUBLIC TEST ONLY manifest key."""
import base64
import hashlib
import pathlib
import subprocess
home=pathlib.Path.home()/'piano-build'
old=home/'NON_RELEASE_validation_only_20260908'
out=home/'NON_RELEASE_PUBLIC_TEST_ONLY_20260908'
out.mkdir(exist_ok=False)
key=(home/'PUBLIC_TEST_ONLY.b64').read_text().strip()
assert len(base64.b64decode(key,validate=True)) > 300
cfg=(old/'sdkconfig.validation').read_text()
assert 'CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES=y' not in cfg
cfg=cfg.replace('CONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64=""','CONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64="'+key+'"')
(out/'sdkconfig').write_text(cfg)
(out/'DO_NOT_FLASH_OR_OTA.txt').write_text('NON_RELEASE PUBLIC TEST KEY. UNSIGNED. NEVER FLASH/OTA/APPROVE/SIGN.\n')
command=['idf.py','-B',str(out/'build'),'-D','SDKCONFIG='+str(out/'sdkconfig'),'build']
with (out/'build.log').open('w') as log:
    result=subprocess.run(command,cwd=old/'firmware',stdout=log,stderr=subprocess.STDOUT)
print('BUILD_EXIT='+str(result.returncode),flush=True)
if result.returncode==0:
    with (out/'size.log').open('w') as log:
        subprocess.run(['idf.py','-B',str(out/'build'),'size'],cwd=old/'firmware',stdout=log,stderr=subprocess.STDOUT)
    rows=[]
    for name in ('piano-net-min.bin','piano-net-min.elf','piano-net-min.map','partition_table/partition-table.bin'):
        p=out/'build'/name
        rows.append(f'{hashlib.sha256(p.read_bytes()).hexdigest()} {p.stat().st_size} {name}')
    (out/'artifact-sha256.txt').write_text('\n'.join(rows))
    print('\n'.join(rows))
raise SystemExit(result.returncode)
