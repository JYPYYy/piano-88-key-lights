"""S6 (审查-OTA升级链路-20260924 第二节第 9 条)：登记接口的版本号长度必须与签名清单一致。

签名清单的权威上限是 31 字符（`app/manifest.py` canonical() 里的 `('version', 31)`），
依据是固件 `firmware/main/manifest_verify.h:8` 的 `char version[32]`（31 个字符 + 结尾 NUL）；
登记接口原来允许 32 字符：登记会成功，但批准时清单校验必然失败，等于让发布流程白跑一趟。

这里不抄常量：清单上限是从 `manifest.canonical` 实际试出来的，再要求登记接口的上限
与之相等（32 字符登记被拒 422，31 字符登记 + 批准走得通）。
只使用测试内临时密钥、临时库和临时产物目录，不碰生产。
"""
import base64
import hashlib
import threading

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app import config, manifest

DEVICE = 'ptest00000versn'
IMAGE = b'piano-88-key-lights/version-length-test'
DIGEST = hashlib.sha256(IMAGE).hexdigest()


def _manifest_accepts(version):
    values = dict(board=config.SUPPORTED_BOARD, device_id=DEVICE, version=version, security_epoch=1,
                  release_sequence=1, revision_min=0, revision_max=999, size=len(IMAGE),
                  sha256=DIGEST, slot_min_size=config.OTA_SLOT_BYTES, partition=manifest.PARTITION,
                  approved=1)
    try:
        manifest.canonical(values)
    except ValueError:
        return False
    return True


def _manifest_version_limit():
    """签名清单实际接受的最长版本号。"""
    limit = 1
    while _manifest_accepts('v' * (limit + 1)):
        limit += 1
    assert _manifest_accepts('v' * limit), '边界必须落在清单接受与拒绝之间'
    return limit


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

    monkeypatch.setattr(db, '_local', threading.local())
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'test.sqlite3')
    monkeypatch.setattr(config, 'ARTIFACT_DIR', tmp_path / 'artifacts')
    monkeypatch.setattr(config, 'MANIFEST_PUBLIC_KEY_DER_B64', base64.b64encode(signing[1]).decode())

    with TestClient(app) as client:
        secret, salt = security.hash_secret('ephemeral-test-only')
        db.execute('INSERT INTO devices(device_id,board,secret_hash,secret_salt,created_at) VALUES(?,?,?,?,?)',
                   (DEVICE, config.SUPPORTED_BOARD, secret, salt, db.now()))
        sid, csrf = security.create_admin_session()
        admin = {'Cookie': 'piano_admin=' + sid, 'X-CSRF-Token': csrf, 'Origin': 'http://127.0.0.1:9310'}

        def place_artifact(version):
            """产物放好：登记接口只看产物在不在，长度不合规的版本也得先把产物放上，
            否则被 404 挡住就看不出是长度在拦。"""
            folder = config.ARTIFACT_DIR / version
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'app.bin').write_bytes(IMAGE)

        def sign_manifest(version):
            """逐设备签名清单。32 字符版本签不出来——清单自己就不收，所以单独一步。"""
            folder = config.ARTIFACT_DIR / version
            (folder / 'manifests').mkdir(parents=True, exist_ok=True)
            values = dict(board=config.SUPPORTED_BOARD, device_id=DEVICE, version=version,
                          security_epoch=1, release_sequence=40, revision_min=0, revision_max=999,
                          size=len(IMAGE), sha256=DIGEST, slot_min_size=config.OTA_SLOT_BYTES,
                          partition=manifest.PARTITION, approved=1)
            payload = manifest.canonical(values)
            signature = signing[0].sign(payload.encode('ascii'), padding.PKCS1v15(), hashes.SHA256())
            envelope = dict(payload=payload, signature=base64.b64encode(signature).decode())
            (folder / 'manifests' / (DEVICE + '.json')).write_text(manifest.encode_envelope(envelope),
                                                                  encoding='ascii')

        def prepare(version):
            place_artifact(version)
            sign_manifest(version)

        def register(version):
            return client.post('/admin/releases', headers=admin,
                               json={'version': version, 'signed': True, 'security_epoch': 1})

        def approve(version):
            return client.post('/admin/releases/%s/approve' % version, headers=admin,
                               json={'confirm_version': version})

        yield client, db, prepare, place_artifact, register, approve


def test_registered_version_limit_equals_the_signed_manifest_limit(server):
    client, db, prepare, place_artifact, register, approve = server
    limit = _manifest_version_limit()
    assert limit == 31, '清单上限应等于固件 char version[32] 的 31（31 字符 + NUL）'

    longest = 'v' * limit
    prepare(longest)
    accepted = register(longest)
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()['state'] == 'candidate'

    too_long = 'v' * (limit + 1)
    place_artifact(too_long)   # 产物已在，唯一能挡住它的就是长度
    rejected = register(too_long)
    assert rejected.status_code == 422, '比清单上限长一个字符的版本不许登记：批准时必然失败'
    assert db.query_one('SELECT version FROM releases WHERE version = ?', (too_long,)) is None


def test_a_32_character_version_is_refused_at_registration(server):
    client, db, prepare, place_artifact, register, approve = server
    version = 'a' * 32
    place_artifact(version)
    response = register(version)
    assert response.status_code == 422, '32 字符版本登记必须被拒（固件 char version[32] 只装得下 31）'
    assert db.query_one('SELECT version FROM releases WHERE version = ?', (version,)) is None


def test_a_31_character_version_runs_through_registration_and_approval(server):
    client, db, prepare, place_artifact, register, approve = server
    version = 'b' * 31
    prepare(version)
    assert register(version).status_code == 200
    assert db.query_one('SELECT state FROM releases WHERE version = ?', (version,))['state'] == 'candidate'
    approved = approve(version)
    assert approved.status_code == 200, approved.text
    assert approved.json()['state'] == 'approved'
    row = db.query_one('SELECT state, release_sequence FROM releases WHERE version = ?', (version,))
    assert row['state'] == 'approved' and row['release_sequence'] == 40
