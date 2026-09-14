"""Public-only fresh candidate, not approval/signing. Run in bounded IDF unit."""
from pathlib import Path
import json
import tarfile
from trusted_build import run
from build_binding import config_values
home=Path.home()/'piano-build'
stage=home/'USER_PUBLIC_SOURCE_20260908'
stage.mkdir(exist_ok=False)
with tarfile.open(home/'user-public-source.tar') as archive:
    for member in archive.getmembers():
        if not member.isfile() or '..' in Path(member.name).parts or member.name.startswith('/'):
            raise ValueError('invalid source archive')
    archive.extractall(stage)
out=home/'USER_PUBLIC_CANDIDATE_20260908'
public=home/'USER_PUBLIC_KEY_20260908.der'
run(stage/'firmware',out,public,'58f79fdaec72c9bede9da4406af1d1f5350903edfbe6da0b097a9010dee84b26','RELEASE_INPUT')
build=out/'build'
# Fresh config must have no populated credentials; never export an existing user config.
cfg=config_values((build/'sdkconfig').read_text())
for name,value in cfg.items():
    if any(word in name for word in ('PASSWORD','TOKEN','WIFI_SSID','WIFI_PASS')) and value not in ('n','""','0'):
        raise ValueError('potential credential config; export blocked')
record=json.loads((build/'build-record.json').read_bytes())
names=list(record['files'])+['build-record.json','unsigned-app.bin','piano-net-min.bin','piano-net-min.elf']
with tarfile.open(out/'USER_UNSIGNED_INPUTS.tar','x') as archive:
    for name in names: archive.add(build/name,arcname=name)
    archive.add(public,arcname='PUBLIC_KEY.der')
print('PUBLIC_UNSIGNED_EXPORT_READY',flush=True)
