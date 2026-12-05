"""Public-only candidate transport preparation/export verification. Never signs."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile


def sha(data): return hashlib.sha256(data).hexdigest()


def pack(root, output):
    root=Path(root); output=Path(output)
    with tarfile.open(output,'x') as archive:
        for path in sorted((root/'firmware').rglob('*')):
            rel=path.relative_to(root/'firmware')
            if any(x.startswith(('build','.')) or x=='keys' for x in rel.parts[:-1]): continue
            if path.is_file() and (path.suffix in ('.c','.h','.txt','.csv') or path.name.startswith(('Kconfig.','sdkconfig.defaults'))):
                archive.add(path,arcname='firmware/'+rel.as_posix())


def unpack(archive_path, root):
    root=Path(root)
    root.mkdir(exist_ok=False)
    allowed={'sdkconfig','flasher_args.json','bootloader/bootloader.bin','partition_table/partition-table.bin','ota_data_initial.bin','build-record.json','unsigned-app.bin','piano-net-min.bin','piano-net-min.elf','PUBLIC_KEY.der'}
    with tarfile.open(archive_path) as archive:
        members=archive.getmembers()
        if len(members)!=len(allowed) or {m.name for m in members}!=allowed or any(not m.isfile() for m in members):
            raise ValueError('unexpected public input archive')
        archive.extractall(root,filter='data')
    verify(root)


def verify(root):
    root=Path(root)
    record=json.loads((root/'build-record.json').read_bytes())
    for name,value in record['files'].items():
        if sha((root/name).read_bytes())!=value: raise ValueError('download mismatch '+name)
    unsigned=(root/'unsigned-app.bin').read_bytes()
    assert record['unsigned']==dict(length=len(unsigned),sha256=sha(unsigned))
    assert sha((root/'piano-net-min.elf').read_bytes())==record['elf_sha256']
    assert (root/'piano-net-min.bin').read_bytes()==unsigned
    assert sha((root/'PUBLIC_KEY.der').read_bytes())==record['key_purposes']['manifest_pkcs1v15']
    summary=dict(record_sha256=sha((root/'build-record.json').read_bytes()),unsigned=record['unsigned'],elf_sha256=record['elf_sha256'],mode=record['mode'],files_verified=True)
    (root/'download-verification.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['pack','verify','unpack']);p.add_argument('root');p.add_argument('output',nargs='?');a=p.parse_args()
    if a.mode=='pack': pack(a.root,a.output)
    elif a.mode=='unpack': unpack(a.root,a.output)
    else: verify(a.root)
