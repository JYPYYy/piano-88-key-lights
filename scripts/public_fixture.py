"""Create disposable in-memory test signer; persist PUBLIC key/signature only."""
import base64
import json
from pathlib import Path
import sys
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'server'))
from app import manifest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding
out = Path(__file__).resolve().parents[1] / '.tmp/research/p0-signing-validation-20260908'
out.mkdir(parents=True, exist_ok=True)
if (out/'PUBLIC_TEST_ONLY.der').exists():
    raise SystemExit('Refusing to replace fixture')
key = rsa.generate_private_key(public_exponent=65537,key_size=3072)
der = key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
(out/'PUBLIC_TEST_ONLY.der').write_bytes(der)
(out/'PUBLIC_TEST_ONLY.b64').write_text(base64.b64encode(der).decode())
values = dict(board='esp32s3-zero-4mb',device_id='ptest00000001',version='0.1.1',security_epoch=1,release_sequence=2,revision_min=0,revision_max=999,size=64,sha256='0'*64,slot_min_size=1638400,partition=manifest.PARTITION,approved=1)
payload=manifest.canonical(values)
sig=key.sign(payload.encode(),padding.PKCS1v15(),hashes.SHA256())
envelope=dict(payload=payload,signature=base64.b64encode(sig).decode())
(out/'PUBLIC_TEST_ONLY.manifest.json').write_text(manifest.encode_envelope(envelope))
assert manifest.verify(envelope,der)==values
print('PUBLIC fixture verified; private key never serialized; NON_RELEASE only')
