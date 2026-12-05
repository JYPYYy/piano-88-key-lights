"""镜像下载「先校验摘要、再按路径重新打开文件发送」的窗口（S3，项目状态「已知问题 5」）已关上：
本文件钉的是**新行为**。

原来本文件钉的是**旧**行为：`device_image` 先用 `manifest.load_authorization()` 读一遍 app.bin
算 sha256 核对签名清单，通过之后才由 `FileResponse` 按路径重新打开文件发送；在「校验刚过、
文件还没被打开」的那一刻把 app.bin 换成同长度的另一份，发出去的就是换过之后的字节。用户
2026-09-28 拍板消除这个窗口（原话见项目状态文件「已知问题 5」），实现见
`server/app/device_image.py`：构造响应时整份读入一次、自算 sha256 与长度并核对，之后整包与
Range 切片**都从同一份内存字节里切** —— 「核对通过的字节」与「真正发出去的字节」是同一个对象。

改写范围（用户 2026-09-28 明确授权）：只允许改写本文件里原先钉旧行为的那一条判据，其余既有
测试一条都不许改/删/弱化（尤其 `server/tests/test_device_image_range.py` 全 6 条 10 条断言）。
本文件现在四条判据：

  1. `test_a_swap_between_the_digest_check_and_the_send_is_refused_not_served`
     —— 原先那条 `..._goes_out_unnoticed`，**交换时点一模一样**：同样的交换不再被静默发出去，
     而是明确的 404，错误体里一个镜像字节都没有。
  2. `test_an_in_place_rewrite_after_verification_never_reaches_the_wire` —— 在「摘要已经核对完、
     字节还没发出去」这一刻**对同一个 inode 原地覆写**（不是换路径；hardlink 与 `st_ino` 双重
     佐证），发出去的仍然是核对过的那份字节。
  3. `test_the_mismatch_error_path_carries_no_image_bytes` —— 错误路径本身：码/文案与另外三条
     产物错误同族（404），日志里没有产物路径、没有令牌，错误体里没有镜像字节。
  4. 并发两条：同一个镜像被四个请求同时下载，各自拿自己的那份（整包 / 区间都不串味）；一个请求
     的字节已核对完、还没发出去时另一个请求让产物被原地改写 —— 前者照旧发自己那份，后者明确
     拒绝，两者不互相污染。

只使用测试内临时密钥、临时库和临时产物目录，不碰生产产物、不调生产接口。
"""
import base64
import concurrent.futures
import hashlib
import os
import threading

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app import config, manifest

DEVICE = 'ptest00000digst'
VERSION = '0.1.34'
SIZE = 4096
URL = '/api/v1/device/update/image/' + VERSION

IMAGE = bytes((i * 7 + 11) % 256 for i in range(SIZE))
DIGEST = hashlib.sha256(IMAGE).hexdigest()
# 同样长度、不同内容的替换品：长度这一关过得去，只有摘要能发现。
SWAPPED = bytes((i * 13 + 5) % 256 for i in range(SIZE))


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
    image_path = folder / 'app.bin'
    image_path.write_bytes(IMAGE)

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
        yield client, {'Authorization': 'Bearer ' + token}, image_path


def test_a_swap_between_the_digest_check_and_the_send_is_refused_not_served(server, monkeypatch):
    """同样的交换时点：现在必须**拒绝**，不许把换过之后的字节发出去（旧行为是静默发出去）。

    判据里点名 `detail`，是为了证明拦下来的是「摘要对不上」这道新检查，而不是碰巧另一条 404。
    """
    client, headers, image_path = server
    original = manifest.load_authorization

    def swap_after_verification(rel, device_id):
        envelope = original(rel, device_id)
        # 校验刚好通过、响应还没被构造的这一刻：换成同长度的另一份。
        image_path.write_bytes(SWAPPED)
        return envelope

    monkeypatch.setattr(manifest, 'load_authorization', swap_after_verification)
    response = client.get(URL, headers=headers)

    assert response.status_code == 404, '换过之后的字节不许被发出去，必须明确拒绝'
    assert response.json()['detail'] == '产物文件与签名清单不一致', \
        '要能看出是哪一道检查拦下来的（不是「该设备无有效签名下载授权」那条）'
    assert len(response.content) < 200, '错误体必须是短文案，不许吐镜像字节'
    assert SWAPPED not in response.content and IMAGE not in response.content, \
        '错误体里不许出现镜像字节（换过的、签过的都不行）'


def test_an_in_place_rewrite_after_verification_never_reaches_the_wire(server, monkeypatch):
    """同一个 inode 被原地覆写（不是在路径上换文件）：已经核对过的字节在手里，改文件改不了它。"""
    client, headers, image_path = server
    from app import routes_device

    real = routes_device.FileResponse
    witness = image_path.with_name('app.bin.witness')
    os.link(image_path, witness)          # 同一个 inode 的第二个名字
    inode = image_path.stat().st_ino

    def rewrite_in_place_after_verification(path, media_type=None, **kwargs):
        response = real(path, media_type=media_type, **kwargs)   # 字节已读入并核对完
        with open(image_path, 'r+b') as stream:                  # 原地覆写 = 写同一个 inode
            stream.write(SWAPPED)
            stream.flush()
            os.fsync(stream.fileno())
        assert image_path.stat().st_ino == inode, '反证前提：还是同一个 inode'
        assert witness.read_bytes() == SWAPPED, \
            '反证前提：另一个名字也读出新字节 ⇒ 确实写的 inode 本身，不是换路径'
        return response

    monkeypatch.setattr(routes_device, 'FileResponse', rewrite_in_place_after_verification)
    response = client.get(URL, headers=headers)

    assert response.status_code == 200
    assert response.content == IMAGE, '发出去的必须是核对过的那份，不是文件里现在那份'
    assert hashlib.sha256(response.content).hexdigest() == DIGEST
    assert image_path.read_bytes() == SWAPPED, '（反证前提：文件真的被改过了，响应不是碰巧对）'


def test_the_mismatch_error_path_carries_no_image_bytes(server, monkeypatch, caplog):
    """错误路径本身：404 + 固定文案，日志里不出现产物路径与令牌，错误体里没有镜像字节。"""
    client, headers, image_path = server
    # 短路上一道校验（等价于「那一次读恰好通过之后产物被改了」），逼出新那道检查来判红。
    monkeypatch.setattr(manifest, 'load_authorization', lambda rel, device_id: None)
    image_path.write_bytes(SWAPPED)

    with caplog.at_level('WARNING', logger='piano.device'):
        response = client.get(URL, headers=headers)

    assert response.status_code == 404
    assert response.json()['detail'] == '产物文件与签名清单不一致'
    assert len(response.content) < 200
    assert SWAPPED not in response.content and IMAGE not in response.content
    assert '设备' in caplog.text and VERSION in caplog.text, '这次拒收要留下可定位的日志'
    assert str(image_path) not in caplog.text, '日志里不许出现产物路径'
    token = headers['Authorization'].split()[1]
    assert token not in caplog.text and headers['Authorization'] not in caplog.text, \
        '日志里不许出现令牌'


def test_two_downloads_at_once_each_get_their_own_bytes(server):
    """同一个镜像被两个（这里是四个）请求同时下载：各自拿自己的那份，互不串味。"""
    client, headers, _ = server
    jobs = [(None, 0, SIZE), ('bytes=0-1999', 0, 2000), ('bytes=2000-', 2000, SIZE), (None, 0, SIZE)]

    with concurrent.futures.ThreadPoolExecutor(max_workers=len(jobs)) as pool:
        futures = [pool.submit(client.get, URL, headers=dict(headers) if rng is None
                              else dict(headers, Range=rng)) for rng, _, _ in jobs]
        responses = [future.result() for future in futures]

    for (rng, start, end), response in zip(jobs, responses):
        assert response.status_code == (200 if rng is None else 206), rng
        assert response.content == IMAGE[start:end], rng


def test_a_rewrite_mid_flight_does_not_disturb_the_download_that_is_already_in_hand(server, monkeypatch):
    """两个请求一前一后：第一个的字节已经核对完、还没发出去时，第二个请求让产物被原地改写。

    第一个必须照旧发它核对过的那份（在旧实现下这条会红：它在发送时按路径重新打开文件，会拿到
    被改写后的字节）；第二个必须明确拒绝，不许发新字节。两者不互相污染。
    """
    client, headers, image_path = server
    from app import routes_device

    real = routes_device.FileResponse
    state = {'rewritten': False}

    def rewrite_after_the_first_response_is_built(path, media_type=None, **kwargs):
        response = real(path, media_type=media_type, **kwargs)
        if not state['rewritten']:
            state['rewritten'] = True
            with open(image_path, 'r+b') as stream:      # 原地覆写（同一个 inode）
                stream.write(SWAPPED)
                stream.flush()
                os.fsync(stream.fileno())
        return response

    monkeypatch.setattr(routes_device, 'FileResponse', rewrite_after_the_first_response_is_built)
    first = client.get(URL, headers=headers)             # 构造时文件还是签过的那份
    second = client.get(URL, headers=headers)            # 构造时文件已被原地改写

    assert first.status_code == 200
    assert first.content == IMAGE, '已经在手里的那份字节不受后来那次改写影响'
    assert hashlib.sha256(first.content).hexdigest() == DIGEST
    assert second.status_code == 404, '第二个请求必须拒绝，不许发改写后的字节'
    assert len(second.content) < 200
    assert SWAPPED not in second.content and IMAGE not in second.content


@pytest.mark.parametrize('payload, expected_sha256, expected_size, refused', [
    (IMAGE, DIGEST, SIZE, False),
    (IMAGE, DIGEST, SIZE - 1, True),
    (IMAGE, hashlib.sha256(SWAPPED).hexdigest(), SIZE, True),
    (SWAPPED, DIGEST, SIZE, True),
], ids=['exact-bytes', 'size-mismatch', 'digest-mismatch', 'swapped-content'])
def test_the_reader_returns_exactly_the_bytes_it_checked(tmp_path, payload, expected_sha256,
                                                         expected_size, refused):
    """读入器本身的契约：只返回「自己算过、且与期望值一致」的那一份字节，否则抛错。"""
    from app import device_image

    path = tmp_path / 'app.bin'
    path.write_bytes(payload)

    if refused:
        with pytest.raises(device_image.ImageIntegrityError):
            device_image.read_verified_image(path, expected_sha256=expected_sha256,
                                             expected_size=expected_size)
    else:
        assert device_image.read_verified_image(path, expected_sha256=expected_sha256,
                                                expected_size=expected_size) == payload


def test_the_reader_refuses_a_missing_artifact(tmp_path):
    """产物读不出来时也抛 `ImageIntegrityError`（路由翻成同一个 404），不是裸 OSError。"""
    from app import device_image

    with pytest.raises(device_image.ImageIntegrityError):
        device_image.read_verified_image(tmp_path / 'no-such-app.bin',
                                         expected_sha256=DIGEST, expected_size=SIZE)
