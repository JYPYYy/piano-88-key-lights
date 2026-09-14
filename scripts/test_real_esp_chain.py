"""Authorized isolated real ESP chain. Private RSA key stays in this process only.
Exercises shared signing and packaging cores, NOT production approval entry point.
"""
import json
from pathlib import Path
import zipfile
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from trusted_build import run
from build_binding import digest, check_signed_relation
from user_offline_sign import sign_frozen_image
import offline_package as pkg


def main():
    home=Path.home()/'piano-build'
    out=home/'NON_RELEASE_TEST_ONLY_REAL_ESP_20260908'
    key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
    der=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
    public=home/'REAL_ESP_TEST_ONLY_PUBLIC.der'
    with public.open('xb') as stream: stream.write(der)
    run(home/'NON_RELEASE_validation_only_20260908/firmware',out,public,digest(der),'NON_RELEASE')
    root=out/'build'
    raw=(root/'build-record.json').read_bytes(); record=json.loads(raw)
    unsigned=(root/'unsigned-app.bin').read_bytes()
    version=unsigned[48:80].split(b'\0',1)[0].decode()
    values=dict(board='esp32s3-zero-4mb',device_id='ptest00000001',version=version,security_epoch=1,release_sequence=2,revision_min=0,revision_max=999,slot_min_size=1638400,partition=pkg.manifest.PARTITION,approved=1)
    signed,envelope,der=sign_frozen_image(unsigned,record,key,values)
    mf=pkg.manifest.verify(pkg.manifest.decode_envelope(envelope),der)
    assert mf['sha256']==digest(signed) and mf['size']==len(signed)
    assert len(signed)<=1474560
    check_signed_relation(unsigned,signed,key.public_key())
    blobs={name:(root/name).read_bytes() for name in record['files']}
    for name,data in blobs.items(): assert record['files'][name]==digest(data)
    blobs['piano-net-min.bin']=signed
    mapping={int(at,0):name for at,name in json.loads(blobs['flasher_args.json'])['flash_files'].items()}
    assert mapping=={0:'bootloader/bootloader.bin',0x8000:'partition_table/partition-table.bin',0xf000:'ota_data_initial.bin',0x20000:'piano-net-min.bin'}
    pkg.validate_partition_table(blobs['partition_table/partition-table.bin'])
    assert blobs['ota_data_initial.bin']==b'\xff'*0x2000
    approval=dict(purpose='TEST_ONLY_NOT_AUTHORIZATION',build_record_sha256=digest(raw),key_purposes=record['key_purposes'],files={name:digest(data) for name,data in blobs.items()})
    try: pkg.package(root,approval,der,envelope,out/'MUST_NOT_EXIST.zip')
    except ValueError: pass
    else: raise AssertionError('production entry accepted test context')
    output=out/'TEST_ONLY_DO_NOT_FLASH.zip'
    ziphash=pkg.package_verified_snapshot(blobs,mapping,key.public_key(),approval,der,envelope,raw,output)
    with zipfile.ZipFile(output) as archive:
        members={name:digest(archive.read(name)) for name in archive.namelist()}
        assert archive.read('ota/app.bin')==signed
        merged=archive.read('first-flash/merged.bin')
        for at,name in mapping.items(): assert merged[at:at+len(blobs[name])]==blobs[name]
        assert archive.read('build-record.json')==raw
    modules={name:digest((Path(__file__).parent/name).read_bytes()) for name in ('test_real_esp_chain.py','build_binding.py','trusted_build.py','user_offline_sign.py','offline_package.py')}
    evidence=dict(scope='TEST_ONLY real ESP unsigned -> shared signing core -> manifest -> real espsecure CLI -> shared ZIP core; production entry rejected',unsigned_size=len(unsigned),signed_size=len(signed),slot_size=0x190000,slot_remaining=0x190000-len(signed),unsigned_sha256=digest(unsigned),signed_sha256=digest(signed),record_sha256=digest(raw),zip_sha256=ziphash,member_sha256=members,executed_module_sha256=modules)
    (out/'chain-evidence.json').write_text(json.dumps(evidence,indent=2))
    print(json.dumps(evidence,indent=2),flush=True)


if __name__=='__main__': main()
