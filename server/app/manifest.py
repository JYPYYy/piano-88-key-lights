"""Offline signed, per-device OTA authorization. No private-key access in service.

Wire schema 2: {payload: ASCII string, signature: standard base64 RSA signature}.
Payload is exactly the ordered LF-terminated lines below; no JSON canonicalization.
Algorithm: RSA-3072 PKCS#1 v1.5 SHA-256 (mbedTLS RSA default padding).
Signing is external and separately authorized; approval remains a database action.
"""
import base64
import hashlib
import json
import re
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from . import config

FIELDS = ('board', 'device_id', 'version', 'security_epoch', 'release_sequence',
          'revision_min', 'revision_max', 'size', 'sha256', 'slot_min_size',
          'partition', 'approved')
NUMBERS = ('security_epoch', 'release_sequence', 'revision_min', 'revision_max', 'size', 'slot_min_size')
DOMAIN = 'PIANO-OTA-MANIFEST-2'
PARTITION = 'p0-4mb-190000-v1'


def canonical(values):
    if set(values) != set(FIELDS):
        raise ValueError('manifest fields mismatch')
    for field in NUMBERS:
        value = values[field]
        if type(value) is not int or not 0 <= value <= 2147483647:
            raise ValueError('invalid integer')
    for field, limit in (('board', 31), ('device_id', 64), ('version', 31)):
        if not isinstance(values[field], str) or not re.fullmatch(r'[A-Za-z0-9._-]{1,%d}' % limit, values[field]):
            raise ValueError('invalid identifier')
    if not re.fullmatch('[0-9a-f]{64}', values['sha256']):
        raise ValueError('invalid digest')
    if values['partition'] != PARTITION or values['approved'] != 1:
        raise ValueError('invalid authorization')
    if not (0 < values['size'] <= int(config.OTA_SLOT_BYTES * .9)
            and values['size'] <= values['slot_min_size'] <= config.OTA_SLOT_BYTES
            and values['release_sequence'] > 0 and values['security_epoch'] > 0
            and values['revision_min'] <= values['revision_max']):
        raise ValueError('invalid bounds')
    return DOMAIN + '\n' + ''.join(str(values[field]) + '\n' for field in FIELDS)


def encode_envelope(envelope):
    return json.dumps(envelope, ensure_ascii=True, separators=(',', ':'))


def decode_envelope(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate key')
            result[key] = value
        return result
    if not isinstance(text, str) or not 0 < len(text) < 1536 or any(ord(c) < 32 or ord(c) > 126 for c in text):
        raise ValueError('invalid wire size/ASCII')
    envelope = json.loads(text, object_pairs_hook=unique)
    if list(envelope) != ['payload', 'signature'] or encode_envelope(envelope) != text:
        raise ValueError('non-canonical envelope')
    # Only escaped LF is allowed; excludes NUL, CR, unicode and escaped keys.
    if re.search(r'\\(?!n)', text):
        raise ValueError('invalid escape')
    return envelope


def verify(envelope, public_key_der):
    if set(envelope) != {'payload', 'signature'}:
        raise ValueError('invalid envelope')
    payload = envelope['payload']
    lines = payload.split('\n')
    if len(lines) != len(FIELDS) + 2 or lines[0] != DOMAIN or lines[-1] != '':
        raise ValueError('invalid payload')
    values = dict(zip(FIELDS, lines[1:-1]))
    for field in NUMBERS + ('approved',):
        values[field] = int(values[field])
    if canonical(values) != payload:
        raise ValueError('non-canonical payload')
    key = serialization.load_der_public_key(public_key_der)
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size != 3072:
        raise ValueError('requires RSA-3072 public key')
    if not re.fullmatch(r'[A-Za-z0-9+/]{512}', envelope['signature']):
        raise ValueError('non-canonical signature base64')
    signature = base64.b64decode(envelope['signature'], validate=True)
    key.verify(signature, payload.encode('ascii'), padding.PKCS1v15(), hashes.SHA256())
    return values


def load_authorization(rel, device_id):
    # No signer and no private-key path. Missing trust material fails closed.
    if not config.MANIFEST_PUBLIC_KEY_DER_B64:
        raise ValueError('controlled manifest public key not configured')
    if not re.fullmatch(r'[A-Za-z0-9._-]{1,64}', device_id) or not re.fullmatch(r'[A-Za-z0-9._-]{1,31}', rel['version']):
        raise ValueError('invalid target')
    root = config.ARTIFACT_DIR.resolve()
    path = (root / rel['version'] / 'manifests' / (device_id + '.json')).resolve()
    if root not in path.parents or path.stat().st_size > 2048:
        raise ValueError('authorization path/size invalid')
    envelope = decode_envelope(path.read_text(encoding='ascii'))
    values = verify(envelope, base64.b64decode(config.MANIFEST_PUBLIC_KEY_DER_B64, validate=True))
    for field in ('board', 'version', 'security_epoch', 'size', 'sha256'):
        if values[field] != rel[field]:
            raise ValueError('release binding mismatch')
    if values['device_id'] != device_id or not rel['signed']:
        raise ValueError('target/image signing mismatch')
    image = (root / rel['version'] / 'app.bin').resolve()
    if root not in image.parents or image.stat().st_size != values['size']:
        raise ValueError('image size mismatch')
    digest = hashlib.sha256()
    with image.open('rb') as stream:
        for block in iter(lambda: stream.read(65536), b''):
            digest.update(block)
    if digest.hexdigest() != values['sha256']:
        raise ValueError('image digest mismatch')
    return envelope
