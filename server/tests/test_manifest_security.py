"""Offline fixtures only: ephemeral in-memory RSA key, temporary artifacts, no socket."""
import base64
import hashlib
import json
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import config, manifest


@pytest.fixture(scope='module')
def signing():
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    public = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return key, public


@pytest.fixture
def values():
    return dict(board=config.SUPPORTED_BOARD, device_id='ptest00000001', version='0.1.1',
                security_epoch=1, release_sequence=2, revision_min=0, revision_max=999,
                size=64, sha256=hashlib.sha256(b'x' * 64).hexdigest(),
                slot_min_size=config.OTA_SLOT_BYTES, partition=manifest.PARTITION, approved=1)


def sign(values, signing):
    payload = manifest.canonical(values)
    signature = signing[0].sign(payload.encode('ascii'), padding.PKCS1v15(), hashes.SHA256())
    return dict(payload=payload, signature=base64.b64encode(signature).decode())


@pytest.mark.parametrize('kind', ['nul','tail','duplicate','space','crlf','empty','leading-zero','base64-space','base64-padding'])
def test_strict_wire(values, signing, kind):
    envelope = sign(values, signing)
    if kind == 'nul': envelope['payload'] += '\x00unsigned-tail'
    if kind == 'crlf': envelope['payload'] = envelope['payload'].replace('\n','\r\n')
    if kind == 'empty': envelope['payload'] += '\n'
    if kind == 'leading-zero': envelope['payload'] = envelope['payload'].replace('\n64\n','\n064\n')
    if kind == 'base64-space': envelope['signature'] += ' '
    if kind == 'base64-padding': envelope['signature'] += '='
    wire = manifest.encode_envelope(envelope)
    if kind == 'tail': wire += 'garbage'
    if kind == 'duplicate': wire = wire[:-1] + ',"payload":"duplicate"}'
    if kind == 'space': wire += ' '
    with pytest.raises(Exception):
        manifest.verify(manifest.decode_envelope(wire), signing[1])


@pytest.mark.parametrize('suffix', ['\x00', '\r', '\t'])
def test_decoder_alone_rejects_escapes(suffix):
    wire = manifest.encode_envelope({'payload': 'prefix' + suffix, 'signature': 'A' * 512})
    with pytest.raises(ValueError, match='invalid escape'):
        manifest.decode_envelope(wire)


def test_manual_download_source_contract():
    # Static owner check only, not a C execution or proof of network hop counts.
    # 断点续传后下载分成两段：ota_fetch_from 取一段，ota_download_and_write 串起整轮。
    # 每段仍然只手工发一次请求、不跟重定向；契约按这两段合起来检查，一条不少。
    source = (Path(__file__).resolve().parents[2] / 'firmware/main/ota_update.c').read_text(encoding='utf-8')
    fetch = source.split('static esp_err_t ota_fetch_from', 1)[1].split('static esp_err_t ota_download_and_write', 1)[0]
    whole = source.split('static esp_err_t ota_fetch_from', 1)[1].split('static void ota_run_once', 1)[0]

    # 一段一次请求，且整条下载路径只有这一个发起点。
    assert fetch.count('esp_http_client_open(client, 0)') == 1
    assert whole.count('esp_http_client_open(') == 1
    for forbidden in ('esp_http_client_set_redirection(', 'esp_http_client_perform(',
                      'esp_https_ota_begin('):
        assert forbidden not in whole
    assert 'cfg.disable_auto_redirect = true' in fetch

    # 擦目标槽必须在响应确认之后：那个槽装着回滚用的上一版固件，
    # 请求失败时不能白擦。整轮续传只擦一次。
    assert whole.count('esp_ota_begin(') == 1
    assert fetch.index('esp_http_client_get_status_code(client)') < fetch.index('esp_ota_begin(')
    assert fetch.index('content_length != expected') < fetch.index('esp_ota_begin(')

    # 防重放顺序不变：消耗序列 → 结束写入 → 切启动槽。
    assert whole.index('manifest_record_attempt(mf)') < whole.index('esp_ota_end(handle)') < whole.index('esp_ota_set_boot_partition(target)')


def test_valid_and_wrong_signer(values, signing):
    envelope = sign(values, signing)
    assert manifest.verify(envelope, signing[1]) == values
    other = rsa.generate_private_key(public_exponent=65537, key_size=3072).public_key()
    public = other.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    with pytest.raises(Exception):
        manifest.verify(envelope, public)


@pytest.mark.parametrize('field,value', [('board','wrong'), ('device_id','pother000001'),
    ('version','0.1.2'), ('security_epoch',2), ('release_sequence',3), ('revision_max',998),
    ('size',63), ('sha256','0'*64), ('slot_min_size',1000000)])
def test_tamper_every_binding(values, signing, field, value):
    envelope = sign(values, signing)
    values[field] = value
    envelope['payload'] = manifest.canonical(values)
    with pytest.raises(Exception):
        manifest.verify(envelope, signing[1])


@pytest.mark.parametrize('field,value', [('size',0), ('size',1474561), ('size',1.5),
    ('size',True), ('release_sequence',0), ('security_epoch',-1), ('revision_min',1000),
    ('version','../bad'), ('approved',0), ('partition','wrong'), ('sha256','A'*64)])
def test_invalid_schema(values, field, value):
    values[field] = value
    with pytest.raises(ValueError): manifest.canonical(values)


def test_load_binding_hash_and_missing_key(values, signing, tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'ARTIFACT_DIR', tmp_path)
    monkeypatch.setattr(config, 'MANIFEST_PUBLIC_KEY_DER_B64', base64.b64encode(signing[1]).decode())
    folder = tmp_path / values['version']
    (folder / 'manifests').mkdir(parents=True)
    image = folder / 'app.bin'
    image.write_bytes(b'x' * 64)
    authorization = folder / 'manifests' / (values['device_id'] + '.json')
    authorization.write_text(manifest.encode_envelope(sign(values, signing)), encoding='ascii')
    rel = {**values, 'signed': 1}
    assert manifest.load_authorization(rel, values['device_id'])
    image.write_bytes(b'y' * 64)
    with pytest.raises(ValueError): manifest.load_authorization(rel, values['device_id'])
    image.write_bytes(b'x' * 63)
    with pytest.raises(ValueError): manifest.load_authorization(rel, values['device_id'])
    image.write_bytes(b'x' * 64)
    with pytest.raises(Exception): manifest.load_authorization(rel, 'pother000001')
    monkeypatch.setattr(config, 'MANIFEST_PUBLIC_KEY_DER_B64', '')
    with pytest.raises(ValueError): manifest.load_authorization(rel, values['device_id'])


def test_http_permissions_and_unsigned_approval(tmp_path, monkeypatch, signing, values):
    from fastapi.testclient import TestClient
    from app import db, security
    from app.main import app
    from app.routes_admin import admin_guard
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'test.sqlite3')
    monkeypatch.setattr(config, 'ARTIFACT_DIR', tmp_path / 'artifacts')
    monkeypatch.setattr(config, 'MANIFEST_PUBLIC_KEY_DER_B64', '')
    with TestClient(app) as client:
        assert client.get('/api/v1/device/update/manifest').status_code == 401
        assert client.get('/api/v1/device/update/image/0.1.1').status_code == 401
        assert client.get('/admin/overview', headers={'Cf-Access-Authenticated-User-Email':'fake'}).status_code == 401
        for device in ('ptest00000001','pother000001'):
            digest, salt = security.hash_secret('ephemeral-test-only')
            db.execute('INSERT INTO devices(device_id,board,secret_hash,secret_salt,created_at) VALUES(?,?,?,?,?)',
                       (device,config.SUPPORTED_BOARD,digest,salt,db.now()))
        token, _ = security.issue_device_token('ptest00000001')
        headers = {'Authorization':'Bearer ' + token}
        assert client.post('/api/v1/device/logs', headers=headers, json={'device_id':'pother000001','lines':[]}).status_code == 403
        assert client.get('/admin/overview', headers=headers).status_code == 401
        db.execute('INSERT INTO releases(version,board,size,sha256,security_epoch,signed,state,created_at) VALUES(?,?,?,?,?,?,?,?)',
                   ('0.1.1',config.SUPPORTED_BOARD,64,'0'*64,1,1,'approved',db.now()))
        assert client.get('/api/v1/device/update/manifest',headers=headers).status_code == 503
        assert client.get('/api/v1/device/update/image/0.1.1',headers=headers).status_code == 404
        security.revoke_device_tokens('ptest00000001')
        assert client.get('/api/v1/device/update/manifest',headers=headers).status_code == 401
        sid, csrf = security.create_admin_session()
        admin_headers = {'Cookie':'piano_admin='+sid, 'X-CSRF-Token':csrf,'Origin':'http://127.0.0.1:9310'}
        assert client.post('/admin/releases/0.1.1/approve',headers=admin_headers,json={'confirm_version':'0.1.1'}).status_code == 400
        # Approval and download positives use only ephemeral offline fixture signatures.
        monkeypatch.setattr(config, 'MANIFEST_PUBLIC_KEY_DER_B64', base64.b64encode(signing[1]).decode())
        folder = config.ARTIFACT_DIR / values['version']
        (folder / 'manifests').mkdir(parents=True)
        (folder / 'app.bin').write_bytes(b'x' * 64)
        db.execute('UPDATE releases SET sha256=?,state=? WHERE version=?', (values['sha256'],'candidate',values['version']))
        for device in ('ptest00000001','pother000001'):
            target_values = {**values,'device_id':device}
            (folder / 'manifests' / (device+'.json')).write_text(manifest.encode_envelope(sign(target_values,signing)),encoding='ascii')
        assert client.post('/admin/releases/0.1.1/approve',headers=admin_headers,json={'confirm_version':'0.1.1'}).status_code == 200
        token, _ = security.issue_device_token('ptest00000001')
        headers = {'Authorization':'Bearer '+token}
        response = client.get('/api/v1/device/update/manifest',headers=headers)
        assert response.status_code == 200
        assert manifest.verify(response.json(),signing[1])['device_id'] == 'ptest00000001'
        response = client.get('/api/v1/device/update/image/0.1.1',headers=headers)
        assert response.status_code == 200 and response.content == b'x'*64
        (folder / 'app.bin').write_bytes(b'y'*64)
        assert client.get('/api/v1/device/update/image/0.1.1',headers=headers).status_code == 404
        assert client.post('/admin/releases/0.1.1/revoke',headers=admin_headers).status_code == 200
        assert client.get('/api/v1/device/update/manifest',headers=headers).status_code == 404
        assert client.post('/admin/releases',headers=admin_headers,json={'version':'0.1.1','signed':True}).status_code == 409
        wrong = {**admin_headers, 'Origin':'https://wrong.invalid'}
        assert client.post('/admin/releases/0.1.1/approve',headers=wrong,json={'confirm_version':'0.1.1'}).status_code == 403
