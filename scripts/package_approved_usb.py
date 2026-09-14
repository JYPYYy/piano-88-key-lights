"""Execute user's 2026-09-08 USB-only packaging approval. No signing/flashing."""
import json
from pathlib import Path
import subprocess
import sys
import zipfile
from build_binding import digest
root=Path(__file__).resolve().parents[1]
evidence=root/'.tmp/research/p0-user-public-candidate-20260908'
subprocess.run([sys.executable,'-B',str(root/'scripts/verify_user_signed_artifact.py')],check=True)
draft=json.loads((evidence/'usb-package-approval.draft.json').read_text())
a=draft['proposed_fields']
assert a['build_record_sha256']=='74d8851bd34a2fb60fd4702bd0e061f2053d07c551fc9da12594fc18ff9d395d'
assert a['sha256']=='23e89c248d393438f41bce48a8cd559f3dbc7fb43b6ee1a08af7f1f0ee43e15f'
a.update(purpose='USER_APPROVED_FIRST_FLASH',approval_id='USER_EXPLICIT_USB_PACKAGE_20260908_1546',authorization_scope='Local USB ZIP only; no flashing, OTA publication or deployment')
release=root/'releases/piano-0.1.0-usb-20260908'
release.mkdir(parents=True,exist_ok=False)
stage=release/'verified-inputs'
stage.mkdir()
for name,expected in a['files'].items():
    source=(evidence/'signed-app-only' if name=='piano-net-min.bin' else evidence/'unsigned-inputs')/name
    data=source.read_bytes()
    assert digest(data)==expected
    dest=stage/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
for name in ('unsigned-app.bin','build-record.json','PUBLIC_KEY.der'):
    (stage/name).write_bytes((evidence/'unsigned-inputs'/name).read_bytes())
approval=release/'usb-package-approval.json'
approval.write_text(json.dumps(a,indent=2))
output=release/'piano-0.1.0-USB-FIRST-FLASH.zip'
subprocess.run([sys.executable,'-B',str(root/'scripts/offline_package.py'),'--first-flash-only',str(stage),str(approval),str(stage/'PUBLIC_KEY.der'),str(output)],check=True)
with zipfile.ZipFile(output) as z:
    assert z.testzip() is None
    assert not any(n.startswith('ota/') for n in z.namelist())
    assert 'USB_FIRST_FLASH_ONLY_NOT_OTA_RELEASE.txt' in z.namelist()
    assert 'USER_MUST_CONFIRM_BEFORE_FLASH.txt' in z.namelist()
    merged=z.read('first-flash/merged.bin')
    mapping=json.loads((stage/'flasher_args.json').read_bytes())['flash_files']
    for at,name in mapping.items():
        data=(stage/name).read_bytes()
        assert z.read('first-flash/'+name)==data
        assert merged[int(at,0):int(at,0)+len(data)]==data
    result=dict(zip_path=str(output),zip_sha256=digest(output.read_bytes()),member_sha256={n:digest(z.read(n)) for n in z.namelist()},flashed=False)
(release/'package-verification.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
