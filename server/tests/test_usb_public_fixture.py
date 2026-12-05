"""Bounded public-fixture USB branch check. No key generation or signing."""
import json
from pathlib import Path
import sys
import zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
import offline_package as pkg
from cryptography.hazmat.primitives import serialization


def main():
    root=Path(__file__).resolve().parents[2]
    evidence=root/'.tmp/research/p0-real-esp-chain-20260908'
    original=json.loads((evidence/'chain-evidence.json').read_text())
    fixture=evidence/'TEST_ONLY_DOWNLOADED_FIXTURE.zip'
    assert pkg.sha(fixture.read_bytes())==original['zip_sha256']
    with zipfile.ZipFile(fixture) as archive:
        for name,digest in original['member_sha256'].items(): assert pkg.sha(archive.read(name))==digest
        blobs={name.removeprefix('first-flash/'):archive.read(name) for name in archive.namelist() if name.startswith('first-flash/') and name not in ('first-flash/merged.bin','first-flash/source-hashes.json')}
        der=archive.read('PUBLIC_KEY.der')
        record=archive.read('build-record.json')
        approval=json.loads(archive.read('approval.json'))
    assert json.loads(record)['mode']=='NON_RELEASE'
    approval['bundle_purpose']='USB_FIRST_FLASH_ONLY'
    assert approval['purpose']=='TEST_ONLY_NOT_AUTHORIZATION'
    mapping={int(at,0):name for at,name in json.loads(blobs['flasher_args.json'])['flash_files'].items()}
    output=evidence/'TEST_ONLY_USB_BRANCH_DO_NOT_FLASH.zip'
    key=serialization.load_der_public_key(der)
    digest=pkg.package_verified_snapshot(blobs,mapping,key,approval,der,None,record,output,first_flash_only=True)
    with zipfile.ZipFile(output) as archive:
        assert not any(name.startswith('ota/') for name in archive.namelist())
        assert 'USB_FIRST_FLASH_ONLY_NOT_OTA_RELEASE.txt' in archive.namelist()
        merged=archive.read('first-flash/merged.bin')
        for at,name in mapping.items(): assert merged[at:at+len(blobs[name])]==blobs[name]
        assert archive.read('build-record.json')==record
        members={name:pkg.sha(archive.read(name)) for name in archive.namelist()}
    # Real public entry rejects this TEST_ONLY approval; no forged production context.
    try: pkg.package(evidence,approval,der,None,evidence/'MUST_NOT_EXIST.zip')
    except ValueError: pass
    else: raise AssertionError('test approval accepted by default entry')
    result=dict(scope='public real ESP fixture -> actual espsecure CLI -> USB shared core',zip_sha256=digest,member_sha256=members,signed_size=len(blobs['piano-net-min.bin']),no_ota_members=True,merged_matches=True,record_remains_nonrelease=True,
        test_module_sha256=pkg.sha(Path(__file__).read_bytes()),packager_sha256=pkg.sha(Path(pkg.__file__).read_bytes()))
    (evidence/'usb-branch-evidence.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
