"""S1/S2 (审查-OTA升级链路-20260924 第二节第 9 条).

S1: the manifest a device fetches must be the version its apply_update names, not
    merely the most recently approved one.
S2: approval records release_sequence from the signed manifest; it must strictly
    increase, and the security epoch may never go down.
Only ephemeral in-test keys and a temporary database are used.
"""
import base64
import hashlib
import sqlite3
import threading

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app import config, manifest

DEVICE = 'ptest00000001'


@pytest.fixture(scope='module')
def signing():
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    public = key.public_key().public_bytes(serialization.Encoding.DER,
                                           serialization.PublicFormat.SubjectPublicKeyInfo)
    return key, public


@pytest.fixture
def server(tmp_path, monkeypatch, signing):
    from fastapi.testclient import TestClient
    from app import db, security
    from app.main import app
    monkeypatch.setattr(db, '_local', threading.local())  # fresh per-thread connections
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'test.sqlite3')
    monkeypatch.setattr(config, 'ARTIFACT_DIR', tmp_path / 'artifacts')
    monkeypatch.setattr(config, 'MANIFEST_PUBLIC_KEY_DER_B64', base64.b64encode(signing[1]).decode())
    image = b'x' * 64
    digest = hashlib.sha256(image).hexdigest()
    with TestClient(app) as client:
        secret, salt = security.hash_secret('ephemeral-test-only')
        db.execute('INSERT INTO devices(device_id,board,secret_hash,secret_salt,created_at) VALUES(?,?,?,?,?)',
                   (DEVICE, config.SUPPORTED_BOARD, secret, salt, db.now()))
        sid, csrf = security.create_admin_session()
        admin = {'Cookie': 'piano_admin=' + sid, 'X-CSRF-Token': csrf, 'Origin': 'http://127.0.0.1:9310'}

        def candidate(version, sequence, epoch=1):
            folder = config.ARTIFACT_DIR / version
            (folder / 'manifests').mkdir(parents=True)
            (folder / 'app.bin').write_bytes(image)
            values = dict(board=config.SUPPORTED_BOARD, device_id=DEVICE, version=version,
                          security_epoch=epoch, release_sequence=sequence, revision_min=0,
                          revision_max=999, size=64, sha256=digest,
                          slot_min_size=config.OTA_SLOT_BYTES, partition=manifest.PARTITION, approved=1)
            payload = manifest.canonical(values)
            signature = signing[0].sign(payload.encode('ascii'), padding.PKCS1v15(), hashes.SHA256())
            envelope = dict(payload=payload, signature=base64.b64encode(signature).decode())
            (folder / 'manifests' / (DEVICE + '.json')).write_text(manifest.encode_envelope(envelope),
                                                                  encoding='ascii')
            db.execute('INSERT INTO releases(version,board,size,sha256,security_epoch,signed,state,created_at) '
                       'VALUES(?,?,?,?,?,?,?,?)',
                       (version, config.SUPPORTED_BOARD, 64, digest, epoch, 1, 'candidate', db.now()))

        def approve(version):
            return client.post('/admin/releases/%s/approve' % version, headers=admin,
                               json={'confirm_version': version})

        def device_headers():
            token, _ = security.issue_device_token(DEVICE)
            return {'Authorization': 'Bearer ' + token}

        yield client, db, admin, candidate, approve, device_headers


def manifest_version(client, headers):
    response = client.get('/api/v1/device/update/manifest', headers=headers)
    assert response.status_code == 200
    return response.json()['payload'].split('\n')[3]


def test_manifest_follows_the_apply_update_target_with_two_approved_releases(server):
    client, db, admin, candidate, approve, device_headers = server
    candidate('0.1.33', 33)
    candidate('0.1.34', 34)
    assert approve('0.1.33').status_code == 200
    assert approve('0.1.34').status_code == 200
    # Same-second approvals would tie on approved_at; make the order explicit.
    db.execute("UPDATE releases SET approved_at = approved_at - 100 WHERE version = '0.1.33'")
    headers = device_headers()
    # No update command: unchanged behaviour, the most recently approved release.
    assert manifest_version(client, headers) == '0.1.34'
    sent = client.post('/admin/devices/%s/commands' % DEVICE, headers=admin,
                       json={'type': 'apply_update', 'param': '0.1.33', 'ttl_s': 1800})
    assert sent.status_code == 200
    assert manifest_version(client, headers) == '0.1.33', 'manifest must match the command target'
    # The firmware ACKs "done" as soon as it queues the update and only then fetches
    # the manifest, so the binding must survive that ACK.
    ack = client.post('/api/v1/device/commands/ack', headers=headers,
                      json={'device_id': DEVICE, 'command_id': sent.json()['command_id'],
                            'status': 'done', 'detail': ''})
    assert ack.status_code == 200
    assert manifest_version(client, headers) == '0.1.33'
    # Once that command has expired, back to the default.
    db.execute("UPDATE commands SET expires_at = ?", (db.now() - 1,))
    assert manifest_version(client, headers) == '0.1.34'


def test_approval_requires_a_strictly_increasing_release_sequence(server):
    client, db, admin, candidate, approve, device_headers = server
    candidate('0.1.33', 33)
    candidate('0.1.40', 33)   # same sequence, different build
    candidate('0.1.41', 30)   # lower sequence
    candidate('0.1.42', 34)
    assert approve('0.1.33').status_code == 200
    row = db.query_one("SELECT release_sequence FROM releases WHERE version='0.1.33'")
    assert row['release_sequence'] == 33, 'sequence is read from the signed manifest'
    assert approve('0.1.40').status_code == 400
    assert approve('0.1.41').status_code == 400
    # Re-approving the same version is not a new release and stays allowed.
    assert approve('0.1.33').status_code == 200
    # A revoked release still counts: a device may already run it.
    assert client.post('/admin/releases/0.1.33/revoke', headers=admin).status_code == 200
    assert approve('0.1.41').status_code == 400
    assert approve('0.1.42').status_code == 200
    listed = {r['version']: r for r in client.get('/admin/releases', headers=admin).json()}
    assert listed['0.1.42']['release_sequence'] == 34
    assert listed['0.1.40']['state'] == 'candidate' and listed['0.1.41']['state'] == 'candidate'


def test_security_epoch_may_only_stay_or_grow(server):
    client, db, admin, candidate, approve, device_headers = server
    candidate('0.2.0', 50, epoch=2)
    candidate('0.2.1', 51, epoch=1)
    candidate('0.2.2', 52, epoch=2)
    candidate('0.3.0', 53, epoch=3)
    assert approve('0.2.0').status_code == 200
    assert approve('0.2.1').status_code == 400
    assert approve('0.2.2').status_code == 200
    assert approve('0.3.0').status_code == 200


def test_existing_database_gains_the_column_without_losing_rows(tmp_path, monkeypatch):
    from app import db
    path = tmp_path / 'old.sqlite3'
    old = sqlite3.connect(str(path))
    old.executescript(
        'CREATE TABLE releases (version TEXT PRIMARY KEY, board TEXT NOT NULL, size INTEGER NOT NULL, '
        'sha256 TEXT NOT NULL, security_epoch INTEGER NOT NULL, signed INTEGER NOT NULL DEFAULT 0, '
        'state TEXT NOT NULL, created_at INTEGER NOT NULL, approved_at INTEGER, approved_by TEXT, notes TEXT);'
        "INSERT INTO releases VALUES ('0.1.30','b',1,'0',1,1,'approved',1,2,'admin',NULL);")
    old.commit()
    old.close()
    monkeypatch.setattr(config, 'DB_PATH', path)
    monkeypatch.setattr(db, '_local', threading.local())
    db.init()
    db.init()  # running twice is harmless
    row = db.query_one("SELECT * FROM releases WHERE version = '0.1.30'")
    assert row['state'] == 'approved' and row['release_sequence'] is None
    db.connect().close()
