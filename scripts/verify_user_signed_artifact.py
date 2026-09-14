"""Read exact public artifacts; verify only. Never sign or build a ZIP."""
import io
import json
from pathlib import Path
import struct
from types import SimpleNamespace
import esptool,espsecure
from cryptography.hazmat.primitives import serialization
from build_binding import digest,verify_record,check_signed_relation,config_values
from offline_package import validate_partition_table

root=Path(__file__).resolve().parents[1]/'.tmp/research/p0-user-public-candidate-20260908'
build=root/'unsigned-inputs'
output=root/'signed-app-only'
raw=(build/'build-record.json').read_bytes()
record=json.loads(raw)
expected_record='74d8851bd34a2fb60fd4702bd0e061f2053d07c551fc9da12594fc18ff9d395d'
expected_key='58f79fdaec72c9bede9da4406af1d1f5350903edfbe6da0b097a9010dee84b26'
assert digest(raw)==expected_record
public=(output/'PUBLIC_KEY.der').read_bytes()
assert public==(build/'PUBLIC_KEY.der').read_bytes() and digest(public)==expected_key
key=serialization.load_der_public_key(public)
assert key.key_size==3072 and key.public_numbers().e==65537
signed=(output/'piano-net-min.bin').read_bytes()
unsigned=(build/'unsigned-app.bin').read_bytes()
blobs={name:(build/name).read_bytes() for name in record['files']}
blobs['piano-net-min.bin']=signed
approved=json.loads((root/'user-signing-approval.json').read_text())
verify_record(raw,unsigned,approved,blobs,public)
check_signed_relation(unsigned,signed,key)
assert esptool.__version__=='4.12.0'
pem=key.public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
espsecure.verify_signature_v2(SimpleNamespace(datafile=io.BytesIO(signed),keyfile=io.BytesIO(pem),hsm=False))
assert signed[0]==0xe9 and struct.unpack_from('<I',signed,32)[0]==0xabcd5432
version=signed[48:80].split(b'\0',1)[0].decode('ascii')
assert len(signed)<=1474560
cfg=config_values(blobs['sdkconfig'].decode())
assert cfg['CONFIG_IDF_TARGET']=='"esp32s3"' and cfg['CONFIG_ESPTOOLPY_FLASHSIZE_4MB']=='y'
validate_partition_table(blobs['partition_table/partition-table.bin'])
assert blobs['ota_data_initial.bin']==b'\xff'*0x2000
assert blobs['bootloader/bootloader.bin'][0]==0xe9
mapping={int(at,0):name for at,name in json.loads(blobs['flasher_args.json'])['flash_files'].items()}
assert mapping=={0:'bootloader/bootloader.bin',0x8000:'partition_table/partition-table.bin',0xf000:'ota_data_initial.bin',0x20000:'piano-net-min.bin'}
ranges=sorted((at,at+len(blobs[name])) for at,name in mapping.items())
assert all(0<=a<b<=0x400000 for a,b in ranges)
assert all(a[1]<=b[0] for a,b in zip(ranges,ranges[1:]))
fields=dict(bundle_purpose='USB_FIRST_FLASH_ONLY',key_origin='USER_OWNED_NEW_PRODUCTION_KEY',public_key_sha256=expected_key,build_record_sha256=expected_record,key_purposes=record['key_purposes'],build_id=expected_record,version=version,board='esp32s3-zero-4mb',size=len(signed),sha256=digest(signed),files={name:digest(data) for name,data in blobs.items()})
draft=dict(purpose='DRAFT_NOT_AUTHORIZED',approval_id=None,proposed_fields=fields,requested_action='Create local USB-only ZIP; no flash, OTA publication or service deployment')
(root/'usb-package-approval.draft.json').write_text(json.dumps(draft,indent=2))
evidence=dict(status='ACTUAL_PUBLIC_SIGNATURE_VERIFIED',version=version,target=fields['board'],signed_size=len(signed),signed_sha256=digest(signed),record_sha256=expected_record,public_key_sha256=expected_key,slot_remaining=0x190000-len(signed),flash_mapping=mapping,files_sha256=fields['files'],verification_script_sha256=digest(Path(__file__).read_bytes()),zip_created=False)
(root/'signed-artifact-verification.json').write_text(json.dumps(evidence,indent=2))
print(json.dumps(evidence,indent=2))
