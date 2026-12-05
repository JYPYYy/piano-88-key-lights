"""Trusted-build record validation; trust comes from user-approved record digest.
Not an attestation against a malicious builder/compiler. No private keys accepted.
"""
import hashlib
import json
import struct
import zlib


def digest(data):
    return hashlib.sha256(data).hexdigest()


def config_values(text):
    values = {}
    for line in text.splitlines():
        if line.startswith('CONFIG_') and '=' in line:
            name, value = line.split('=', 1)
            if name in values:
                raise ValueError('duplicate effective config')
            values[name] = value
    return values


def check_signed_relation(unsigned, signed, public_key):
    """esptool 4.12 RSA V2: FF alignment, one 1216-byte block, FF sector tail."""
    aligned = (len(unsigned) + 4095) // 4096 * 4096
    if not unsigned or len(signed) != aligned + 4096:
        raise ValueError('missing/excess V2 signature sector')
    if signed[:len(unsigned)] != unsigned:
        raise ValueError('signed prefix differs from frozen unsigned image')
    if signed[len(unsigned):aligned] != b'\xff' * (aligned-len(unsigned)):
        raise ValueError('invalid signing alignment padding')
    block = signed[aligned:aligned+1216]
    if block[:4] != b'\xe7\x02\0\0' or block[4:36] != hashlib.sha256(signed[:aligned]).digest():
        raise ValueError('V2 header/image digest')
    numbers = public_key.public_numbers()
    if int.from_bytes(block[36:420], 'little') != numbers.n or int.from_bytes(block[420:424], 'little') != numbers.e:
        raise ValueError('V2 image trust key differs from approved key')
    if int.from_bytes(block[424:808], 'little') != pow(2, 6144, numbers.n) or int.from_bytes(block[808:812], 'little') != (-pow(numbers.n, -1, 1 << 32)) & 0xffffffff:
        raise ValueError('V2 RSA acceleration parameters')
    if struct.unpack_from('<I', block, 1196)[0] != zlib.crc32(block[:1196]) & 0xffffffff:
        raise ValueError('V2 block CRC')
    if block[1200:] != b'\0'*16 or signed[aligned+1216:] != b'\xff'*(4096-1216):
        raise ValueError('invalid V2 signature sector padding')


def verify_record(raw, unsigned, approval, blobs, public_der):
    if digest(raw) != approval.get('build_record_sha256'):
        raise ValueError('frozen record digest not approved')
    record = json.loads(raw)
    fingerprint = digest(public_der)
    purposes = {'manifest_pkcs1v15': fingerprint, 'running_app_v2_pss': fingerprint}
    if record.get('schema') != 'PIANO_TRUSTED_BUILD_V1' or record.get('mode') != 'RELEASE_INPUT':
        raise ValueError('nonrelease/unrecognized frozen build')
    if record.get('key_purposes') != purposes or approval.get('key_purposes') != purposes:
        raise ValueError('key purpose binding mismatch')
    if record.get('unsigned') != {'length': len(unsigned), 'sha256': digest(unsigned)}:
        raise ValueError('frozen unsigned mismatch')
    for name, data in blobs.items():
        if name != 'piano-net-min.bin' and record['files'].get(name) != digest(data):
            raise ValueError('build/config mixed with frozen record')
    if not record.get('source_sha256') or not record.get('elf_sha256') or record.get('esptool') != '4.12.0' or record.get('idf') != 'v5.5.4':
        raise ValueError('missing fixed build provenance')
    return record
