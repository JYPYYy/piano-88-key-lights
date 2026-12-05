"""S4 (审查-OTA升级链路-20260924 第二节第 9 条)：镜像下载的 Range 断点续传语义。

设备只用 `Range: bytes=N-` 这一种形式续传（`ota_update.c` 的下载段）。这条链以前
「完全没有测试发过 Range 请求」，下面把 GET /api/v1/device/update/image/{version}
在整包、开放区间、闭合区间、越界、倒序五种请求上的返回值钉死，另外把「服务器干脆
忽略 Range、回 200 整包」这条兜底路径也显式钉住（设备两种都能处理）。

只使用测试内临时密钥、临时库和临时产物目录，不碰生产产物、不调生产接口。
"""
import base64
import hashlib
import threading

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app import config, manifest

DEVICE = 'ptest00000range'      # 独立设备号：不与别的测试文件共用限流桶
VERSION = '0.1.34'
SIZE = 5000
URL = '/api/v1/device/update/image/' + VERSION


def _image_bytes():
    """固定内容、跨调用一致：不是 b'x'*N，切片错位一定会被抓到。"""
    out = bytearray()
    seed = hashlib.sha256(b'piano-88-key-lights/range-test').digest()
    while len(out) < SIZE:
        seed = hashlib.sha256(seed).digest()
        out.extend(seed)
    return bytes(out[:SIZE])


IMAGE = _image_bytes()
DIGEST = hashlib.sha256(IMAGE).hexdigest()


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

    folder = config.ARTIFACT_DIR / VERSION
    (folder / 'manifests').mkdir(parents=True)
    (folder / 'app.bin').write_bytes(IMAGE)

    with TestClient(app) as client:
        secret, salt = security.hash_secret('ephemeral-test-only')
        db.execute('INSERT INTO devices(device_id,board,secret_hash,secret_salt,created_at) VALUES(?,?,?,?,?)',
                   (DEVICE, config.SUPPORTED_BOARD, secret, salt, db.now()))
        values = dict(board=config.SUPPORTED_BOARD, device_id=DEVICE, version=VERSION,
                      security_epoch=1, release_sequence=34, revision_min=0, revision_max=999,
                      size=SIZE, sha256=DIGEST, slot_min_size=config.OTA_SLOT_BYTES,
                      partition=manifest.PARTITION, approved=1)
        payload = manifest.canonical(values)
        signature = signing[0].sign(payload.encode('ascii'), padding.PKCS1v15(), hashes.SHA256())
        envelope = dict(payload=payload, signature=base64.b64encode(signature).decode())
        (folder / 'manifests' / (DEVICE + '.json')).write_text(manifest.encode_envelope(envelope),
                                                              encoding='ascii')
        db.execute('INSERT INTO releases(version,board,size,sha256,security_epoch,signed,state,'
                   "created_at,approved_at,approved_by) VALUES(?,?,?,?,?,1,'approved',?,?,'test')",
                   (VERSION, config.SUPPORTED_BOARD, SIZE, DIGEST, 1, db.now(), db.now()))
        token, _ = security.issue_device_token(DEVICE)
        yield client, {'Authorization': 'Bearer ' + token}, folder


def test_without_range_the_whole_image_is_served_as_200(server):
    client, headers, _ = server
    response = client.get(URL, headers=headers)
    assert response.status_code == 200
    assert response.headers['accept-ranges'] == 'bytes', '必须声明支持按字节区间取'
    assert response.headers['content-length'] == str(SIZE)
    assert 'content-range' not in response.headers, '整包不该带 Content-Range'
    assert hashlib.sha256(response.content).hexdigest() == DIGEST
    assert response.content == IMAGE


@pytest.mark.parametrize('offset', [1, 1000, SIZE - 1])
def test_open_ended_range_returns_206_with_the_requested_tail(server, offset):
    client, headers, _ = server
    response = client.get(URL, headers=dict(headers, Range='bytes=%d-' % offset))
    assert response.status_code == 206, '整数开区间必须走 206 分支，不能悄悄回整包'
    assert response.headers['content-range'] == 'bytes %d-%d/%d' % (offset, SIZE - 1, SIZE)
    assert response.headers['content-length'] == str(SIZE - offset)
    assert response.content == IMAGE[offset:]
    assert hashlib.sha256(response.content).hexdigest() == hashlib.sha256(IMAGE[offset:]).hexdigest()


def test_two_pieces_reassemble_into_the_bytes_the_signed_digest_covers(server):
    """设备就是「先收一段、断了再从收到的字节数接着取」：拼起来必须与整包 sha256 相同。"""
    client, headers, _ = server
    first = client.get(URL, headers=dict(headers, Range='bytes=0-2499'))
    second = client.get(URL, headers=dict(headers, Range='bytes=2500-'))
    assert (first.status_code, second.status_code) == (206, 206)
    assert first.headers['content-range'] == 'bytes 0-2499/%d' % SIZE
    assert first.headers['content-length'] == '2500'
    assert second.headers['content-range'] == 'bytes 2500-%d/%d' % (SIZE - 1, SIZE)
    assert second.headers['content-length'] == str(SIZE - 2500)
    joined = first.content + second.content
    assert len(joined) == SIZE
    assert joined == IMAGE
    assert hashlib.sha256(joined).hexdigest() == DIGEST, '拼起来的字节要和签名清单里的 sha256 对得上'


@pytest.mark.parametrize('offset', [SIZE, SIZE + 1, 999999])
def test_offset_at_or_past_the_end_is_416(server, offset):
    client, headers, _ = server
    response = client.get(URL, headers=dict(headers, Range='bytes=%d-' % offset))
    assert response.status_code == 416, '起点越界必须是 416，不能回 200 让设备以为下完了'
    assert response.headers['content-range'] == '*/%d' % SIZE
    assert response.content == b''


def test_reversed_range_is_400_not_a_broken_partial_response(server):
    client, headers, _ = server
    response = client.get(URL, headers=dict(headers, Range='bytes=3000-1000'))
    assert response.status_code == 400, '倒序区间必须明确报错，不能装作 206'
    assert 'content-range' not in response.headers
    assert len(response.content) < 200, '不许把镜像字节当错误体发出去'


def test_if_the_server_ever_ignores_range_the_whole_image_is_still_served(server, monkeypatch):
    """另一条兜底路径：服务器不回 206 而是忽略 Range 回 200 整包时，设备也要能用。

    固件按「有 Content-Range 才认为是从偏移接着写」判断，两种都处理（ota_update.c 下载段）。
    这里把路由的响应换成不支持 Range 的普通 Response，钉住这种降级形态：状态 200、整包、
    不带 Content-Range——而不是一个语义含糊的半个响应。
    """
    from starlette.responses import Response
    from app import routes_device

    def plain(path, media_type=None, **kwargs):
        return Response(content=open(path, 'rb').read(),
                        media_type=media_type or 'application/octet-stream')

    monkeypatch.setattr(routes_device, 'FileResponse', plain)
    client, headers, _ = server
    response = client.get(URL, headers=dict(headers, Range='bytes=2500-'))
    assert response.status_code == 200
    assert 'content-range' not in response.headers
    assert response.content == IMAGE
    assert hashlib.sha256(response.content).hexdigest() == DIGEST
