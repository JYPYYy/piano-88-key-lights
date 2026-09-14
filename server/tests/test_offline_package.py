import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
import offline_package as pkg

@pytest.mark.parametrize('approval', [{},{'purpose':'NON_RELEASE'},{'purpose':'USER_APPROVED_FIRST_FLASH','approval_id':'x','key_origin':'FIXTURE'}])
def test_untrusted_approval(tmp_path,approval):
    with pytest.raises(ValueError): pkg.prepare(tmp_path,approval,b'', '{}')


@pytest.fixture
def inputs(tmp_path):
    import base64, json, struct
    from cryptography.hazmat.primitives import serialization, hashes
    from cryptography.hazmat.primitives.asymmetric import rsa, padding
    key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
    der=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
    app=bytearray(4096); app[0]=0xe9; struct.pack_into('<I',app,32,0xabcd5432); app[48:53]=b'0.1.1'
    import hashlib
    partition=b''.join(struct.pack('<HBBII16sI',0x50aa,typ,sub,at,size,label,0) for typ,sub,at,size,label in pkg.EXPECTED_PARTITIONS)
    partition += b'\xeb\xeb'+b'\xff'*14+hashlib.md5(partition).digest()
    partition = partition.ljust(0xc00,b'\xff')
    mapping={'0x0':'bootloader/bootloader.bin','0x8000':'partition_table/partition-table.bin','0xf000':'ota_data_initial.bin','0x20000':'piano-net-min.bin'}
    blobs={'bootloader/bootloader.bin':b'\xe9'+b'b'*99,'partition_table/partition-table.bin':partition,'ota_data_initial.bin':b'\xff'*0x2000,'piano-net-min.bin':bytes(app),'flasher_args.json':json.dumps({'flash_files':mapping}).encode(),'sdkconfig':('CONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64="'+base64.b64encode(der).decode()+'"\nCONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT=y\nCONFIG_ESPTOOLPY_FLASHSIZE_4MB=y').encode()}
    for name,data in blobs.items():
        path=tmp_path/name; path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(data)
    values=dict(board='esp32s3-zero-4mb',device_id='ptest00000001',version='0.1.1',security_epoch=1,release_sequence=2,revision_min=0,revision_max=999,size=len(app),sha256=pkg.sha(app),slot_min_size=1638400,partition=pkg.manifest.PARTITION,approved=1)
    payload=pkg.manifest.canonical(values)
    envelope=pkg.manifest.encode_envelope(dict(payload=payload,signature=base64.b64encode(key.sign(payload.encode(),padding.PKCS1v15(),hashes.SHA256())).decode()))
    approval={**values,'purpose':'USER_APPROVED_FIRST_FLASH','approval_id':'ISOLATED_UNIT_TEST_ONLY','key_origin':'USER_OWNED_NEW_PRODUCTION_KEY','public_key_sha256':pkg.sha(der),'build_id':'unit-test','files':{name:pkg.sha(data) for name,data in blobs.items()}}
    return tmp_path,approval,der,envelope


def test_preparation_valid_metadata(inputs):
    # Synthetic unsigned image passes metadata only, never the IDF signature verifier.
    assert pkg.prepare(*inputs)


@pytest.mark.parametrize('kind',['wrong-key','hash','missing','target','overlap','test-origin'])
def test_packager_binding_negative(inputs,kind):
    root,approval,der,envelope=inputs
    if kind=='wrong-key': approval['public_key_sha256']='0'*64
    if kind=='hash': (root/'piano-net-min.bin').write_bytes(b'changed')
    if kind=='missing': (root/'ota_data_initial.bin').unlink()
    if kind=='target': approval['device_id']='other'
    if kind=='test-origin': approval['key_origin']='FIXTURE'
    if kind=='overlap':
        (root/'bootloader/bootloader.bin').write_bytes(b'b'*0x9000)
        approval['files']['bootloader/bootloader.bin']=pkg.sha((root/'bootloader/bootloader.bin').read_bytes())
    with pytest.raises(Exception): pkg.prepare(root,approval,der,envelope)


def test_independent_image_verifier_failure(inputs,tmp_path,monkeypatch):
    class Result: returncode=1
    # Unit isolation only; production has no bypass for the missing binary binding.
    monkeypatch.setattr(pkg,'require_binary_trust_binding',lambda *args:b'{}')
    monkeypatch.setattr(pkg.subprocess,'run',lambda *a,**k:Result())
    with pytest.raises(ValueError,match='fixed esptool|IDF image signature'):
        pkg.package(*inputs,tmp_path/'must-not-exist.zip')
    assert not (tmp_path/'must-not-exist.zip').exists()


def test_no_output_on_bad_signature(tmp_path):
    output=tmp_path/'out.zip'
    with pytest.raises(ValueError): pkg.package(tmp_path,{},b'','{}',output)
    assert not output.exists()


@pytest.mark.parametrize('kind', ['swap', 'missing-nvs', 'checksum', 'trailing', 'otadata'])
def test_layout_rejected_even_with_reapproved_hashes(inputs, kind):
    import json
    root, approval, der, envelope = inputs
    name = 'partition_table/partition-table.bin'
    data = bytearray((root/name).read_bytes())
    if kind == 'swap':
        name = 'flasher_args.json'
        flash = json.loads((root/name).read_bytes())
        flash['flash_files']['0x0'], flash['flash_files']['0xf000'] = flash['flash_files']['0xf000'], flash['flash_files']['0x0']
        data = json.dumps(flash).encode()
    elif kind == 'missing-nvs': data[:32] = b'\xff'*32
    elif kind == 'checksum': data[208] ^= 1
    elif kind == 'trailing': data[-1] = 0
    else:
        name = 'ota_data_initial.bin'
        data = b'\xff'*32
    (root/name).write_bytes(data)
    approval['files'][name] = pkg.sha(data)
    with pytest.raises(ValueError): pkg.prepare(root, approval, der, envelope)


def test_release_blocked_without_actual_binary_binding(inputs, tmp_path):
    with pytest.raises(ValueError, match='embedded manifest trust/build binding'):
        pkg.package(*inputs, tmp_path/'blocked.zip')
    assert not (tmp_path/'blocked.zip').exists()


def test_zip_success_and_no_overwrite(tmp_path):
    import zipfile
    output = tmp_path/'out.zip'
    entries = {'first.bin': b'one', 'second.bin': b'two'}
    assert pkg.publish_zip(output, entries) == pkg.sha(output.read_bytes())
    original = output.read_bytes()
    with zipfile.ZipFile(output) as archive:
        assert {n: archive.read(n) for n in archive.namelist()} == entries
    with pytest.raises(FileExistsError): pkg.publish_zip(output, entries)
    assert output.read_bytes() == original
    assert not list(tmp_path.glob('.piano-package-*'))


def test_zip_interrupted_write(tmp_path, monkeypatch):
    original = pkg.zipfile.ZipFile.writestr
    count = 0
    def fail(self, *args, **kwargs):
        nonlocal count
        count += 1
        if count == 2: raise OSError('simulated disk full')
        return original(self, *args, **kwargs)
    monkeypatch.setattr(pkg.zipfile.ZipFile, 'writestr', fail)
    output = tmp_path/'out.zip'
    with pytest.raises(OSError): pkg.publish_zip(output, {'a': b'a', 'b': b'b'})
    assert not output.exists()
    assert not list(tmp_path.glob('.piano-package-*'))


def test_zip_target_race(tmp_path, monkeypatch):
    link = pkg.os.link
    output = tmp_path/'out.zip'
    def race(src, dst):
        output.write_bytes(b'competitor')
        return link(src, dst)
    monkeypatch.setattr(pkg.os, 'link', race)
    with pytest.raises(FileExistsError): pkg.publish_zip(output, {'a': b'a'})
    assert output.read_bytes() == b'competitor'
    assert not list(tmp_path.glob('.piano-package-*'))


def test_usb_only_metadata_and_mode_separation(inputs):
    root,approval,der,envelope=inputs
    approval['bundle_purpose']='USB_FIRST_FLASH_ONLY'
    del approval['device_id']
    assert pkg.prepare(root,approval,der,None,first_flash_only=True)
    with pytest.raises(ValueError): pkg.prepare(root,approval,der,envelope)
    with pytest.raises(ValueError): pkg.prepare(root,approval,der,envelope,first_flash_only=True)
    del approval['bundle_purpose']
    with pytest.raises(ValueError): pkg.prepare(root,approval,der,None,first_flash_only=True)


def test_nonrelease_source(tmp_path):
    approval=dict(purpose='USER_APPROVED_FIRST_FLASH',approval_id='x',key_origin='USER_OWNED_NEW_PRODUCTION_KEY')
    with pytest.raises(ValueError,match='non-release'):
        pkg.prepare(tmp_path/'NON_RELEASE',approval,b'','{}')
