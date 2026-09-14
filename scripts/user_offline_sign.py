"""USER RUNS OFFLINE ONLY. Never run by agent with a production/private key.
Signs frozen unsigned image and manifest with one user-owned RSA3072 key.
Private bytes never printed/copied. Outputs must be absent. No activation.
"""
import argparse
import base64
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from build_binding import digest, check_signed_relation
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'server'))
from app import manifest


def main():
    p=argparse.ArgumentParser()
    p.add_argument('build');p.add_argument('approved_record_sha256');p.add_argument('private_key');p.add_argument('manifest_values',nargs='?');p.add_argument('output');p.add_argument('--app-only',action='store_true')
    a=p.parse_args()
    if a.app_only == (a.manifest_values is not None):
        p.error('--app-only forbids manifest_values; default OTA requires it')
    if Path(a.output).exists(): p.error('output already exists')
    import esptool, espsecure
    if esptool.__version__ != '4.12.0': raise ValueError('esptool 4.12.0 required')
    root=Path(a.build)
    raw=(root/'build-record.json').read_bytes()
    if digest(raw)!=a.approved_record_sha256: raise ValueError('record approval mismatch')
    record=json.loads(raw)
    if record['mode']!='RELEASE_INPUT': raise ValueError('NON_RELEASE never sign')
    unsigned=(root/'unsigned-app.bin').read_bytes()
    if record['unsigned']!={'length':len(unsigned),'sha256':digest(unsigned)}: raise ValueError('unsigned changed')
    key=serialization.load_pem_private_key(Path(a.private_key).read_bytes(),password=None)
    if not isinstance(key,rsa.RSAPrivateKey) or key.key_size!=3072: raise ValueError('RSA3072 required')
    der=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
    if record['key_purposes']!={'manifest_pkcs1v15':digest(der),'running_app_v2_pss':digest(der)}: raise ValueError('wrong signing key')
    values=None if a.app_only else json.loads(Path(a.manifest_values).read_text())
    signed,envelope,der=sign_frozen_image(unsigned,record,key,values,app_only=a.app_only)
    out=Path(a.output);out.mkdir(exist_ok=False)
    created=[]
    try:
        outputs={'piano-net-min.bin':signed,'PUBLIC_KEY.der':der}
        if envelope is not None: outputs['manifest.json']=envelope.encode()
        else: outputs['APP_ONLY_NOT_OTA_AUTHORIZATION.txt']=b'Image signature only. Not a device OTA authorization or flash approval.\n'
        for name,data in outputs.items():
            with (out/name).open('xb') as stream:
                created.append(out/name)
                stream.write(data)
    except BaseException:
        for path in reversed(created): path.unlink()
        out.rmdir()
        raise
    print('Offline signatures created; approval and package verification still required. No device action.')


def sign_frozen_image(unsigned, record, key, values, *, app_only=False):
    """Shared cryptographic core, not a release authorization entry point."""
    import esptool, espsecure
    if app_only == (values is not None): raise ValueError('signing mode/manifest mismatch')
    if not isinstance(key,rsa.RSAPrivateKey) or key.key_size!=3072: raise ValueError('RSA3072 required')
    if esptool.__version__ != '4.12.0': raise ValueError('esptool 4.12.0 required')
    if record['unsigned']!={'length':len(unsigned),'sha256':digest(unsigned)}: raise ValueError('unsigned changed')
    der=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
    if record['key_purposes']!={'manifest_pkcs1v15':digest(der),'running_app_v2_pss':digest(der)}: raise ValueError('wrong signing key')
    aligned=unsigned+b'\xff'*((-len(unsigned))%4096)
    with io.BytesIO(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())) as private:
        block=espsecure.generate_signature_block_using_private_key([private],aligned)
    signed=aligned+block+b'\xff'*(4096-len(block))
    check_signed_relation(unsigned,signed,key.public_key())
    public=key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
    with io.BytesIO(signed) as stream:
        espsecure.verify_signature_v2(SimpleNamespace(datafile=stream,keyfile=io.BytesIO(public),hsm=False))
    if app_only: return signed,None,der
    values=dict(values)
    values.update(size=len(signed),sha256=digest(signed))
    payload=manifest.canonical(values)
    envelope=manifest.encode_envelope({'payload':payload,'signature':base64.b64encode(key.sign(payload.encode('ascii'),padding.PKCS1v15(),hashes.SHA256())).decode()})
    manifest.verify(manifest.decode_envelope(envelope),der)
    return signed,envelope,der


if __name__=='__main__': main()
