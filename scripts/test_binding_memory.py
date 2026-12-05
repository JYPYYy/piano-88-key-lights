"""NON_RELEASE real espsecure 4.12 RSA V2 API test; private key stays in BytesIO.
No signing CLI, private files, network, or release output. Existing IDF Python only.
"""
import io
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import esptool
import espsecure
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from build_binding import check_signed_relation, verify_record, digest


def main():
    assert esptool.__version__ == '4.12.0'
    key = rsa.generate_private_key(public_exponent=65537,key_size=3072)
    private = io.BytesIO(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    public = key.public_key()
    pem = public.public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo)
    unsigned = b'NON_RELEASE_MEMORY_SIGNATURE_FORMAT_TEST'*33
    aligned = unsigned + b'\xff'*((-len(unsigned)) % 4096)
    block = espsecure.generate_signature_block_using_private_key([private],aligned)
    private.close()
    signed = aligned + block + b'\xff'*(4096-len(block))
    check_signed_relation(unsigned,signed,public)
    with tempfile.TemporaryDirectory(prefix='NON_RELEASE-v2-') as temp:
        path = Path(temp)/'NON_RELEASE.bin'
        path.write_bytes(signed)
        with path.open('rb') as stream:
            espsecure.verify_signature_v2(SimpleNamespace(datafile=stream,keyfile=io.BytesIO(pem),hsm=False))
    count=1
    for position in (0,len(unsigned),4096,4096+1216):
        changed=bytearray(signed);changed[position]^=1
        try: check_signed_relation(unsigned,changed,public)
        except ValueError: count+=1
        else: raise AssertionError('corruption accepted')
    for changed in (signed[:-4096],signed+b'\xff'):
        try: check_signed_relation(unsigned,changed,public)
        except ValueError: count+=1
        else: raise AssertionError('missing/excess block accepted')
    other=rsa.generate_private_key(public_exponent=65537,key_size=3072).public_key()
    try: check_signed_relation(unsigned,signed,other)
    except ValueError: count+=1
    else: raise AssertionError('wrong image key accepted')
    der=public.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
    purposes={'manifest_pkcs1v15':digest(der),'running_app_v2_pss':digest(der)}
    blobs={'sdkconfig':b'key A config'}
    record=dict(schema='PIANO_TRUSTED_BUILD_V1',mode='RELEASE_INPUT',key_purposes=purposes,
        unsigned={'length':len(unsigned),'sha256':digest(unsigned)},files={'sdkconfig':digest(blobs['sdkconfig'])},
        source_sha256='synthetic-unit-only',elf_sha256='synthetic-unit-only',idf='v5.5.4',esptool='4.12.0')
    raw=json.dumps(record).encode()
    approval={'build_record_sha256':digest(raw),'key_purposes':purposes}
    verify_record(raw,unsigned,approval,blobs,der)
    for badraw,badunsigned,badblobs in ((raw+b' ',unsigned,blobs),(raw,unsigned+b'old',blobs),(raw,unsigned,{'sdkconfig':b'key B config'})):
        try: verify_record(badraw,badunsigned,approval,badblobs,der)
        except ValueError: count+=1
        else: raise AssertionError('mixed frozen inputs accepted')
    print(f'NON_RELEASE_MEMORY_TESTS_PASS={count+1}; real espsecure API verification; record tests synthetic; no release package')


if __name__=='__main__': main()
