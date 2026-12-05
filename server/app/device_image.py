"""设备镜像下载的响应对象：一次读入 + 自算摘要 + 按同一份字节发送。

要解决的问题（`docs/审查-OTA升级链路-20260924.md` 第二节存疑 9，项目状态「已知问题 5」）：
`device_image` 原来的时序是「`manifest.load_authorization()` 读一遍 app.bin 算 sha256、核对
签名清单 → 通过之后 `FileResponse(str(path))` **按路径重新打开文件**发送」。两次读之间（以及
发送时按块读的整个过程里）产物目录被替换或被原地改写的话，发出去的字节就不再是签过的那份。
设备侧另有三道兜底（长度、SHA-256、ESP-IDF 验签），所以这不是漏洞结论；但服务端「只有发送前
那一次校验」这个窗口本轮按用户拍板关掉。

做法：构造响应时把 app.bin **整份读进内存一次**，对这份字节算 sha256 并核对期望值；之后整包
与 Range 切片**都从这份内存字节里切**。「核对通过的字节」与「真正发出去的字节」因此是同一个
对象：构造之后把文件换掉（换路径）或原地改写（同一个 inode）都不再影响这次响应；对不上就明确
报错（`ImageIntegrityError`），绝不静默发新字节。

两条必须保持的形状 —— `server/tests/test_device_image_range.py` 最后那条降级判据钉着，改之前
先读它：
  1. `routes_device` 里必须有**模块级名字 `FileResponse`**：那条测试用
     `monkeypatch.setattr(routes_device, 'FileResponse', plain)` 把它换成自己写的 `plain`。
     名字一改那边就是 AttributeError，所以本模块的类在 `routes_device` 里就叫 `FileResponse`。
  2. 调用时**第一个位置参数还是能交给 `open()` 的路径**（那条 `plain` 里正是
     `open(path, 'rb').read()`）。额外信息一律走关键字（`expected_sha256=` / `expected_size=`），
     `plain` 用 `**kwargs` 吃掉它们。

Range 语义没有自己重写：继承 starlette 0.41.3 的 `FileResponse`（本机实测版本），直接复用它的
区间解析与 multipart 生成，既有的 6 条判据（整包 / 开区间 206 / 两段拼接 / 越界 416 / 倒序 400 /
降级 200）逐条不变；改的只有「字节从哪儿来」。

内存：真实产物 1048576 字节（1 MiB）；每条下载请求驻留一份，占用与并发下载数成正比。旧实现按
64 KiB 块流式读盘、占用与并发数无关 —— 这是本轮唯一的资源代价，换来的是「发出去的字节 == 核对
过的字节」这条关系。

与旧行为有意不同的一点：本响应不再提供 `last-modified` / `etag`（内存里的字节没有稳定的文件
标识，权威标识是签名清单里的 sha256），因此 `If-Range` 一律按「不要用 Range」处理、回 200 整包
（比回一个验证器对不上的 206 安全）。设备只用 `Range: bytes=N-`，不发 `If-Range`。
"""
import hashlib
import logging
from pathlib import Path

from starlette.datastructures import Headers
from starlette.responses import FileResponse as _StarletteFileResponse
from starlette.responses import MalformedRangeHeader, PlainTextResponse, RangeNotSatisfiable

log = logging.getLogger("piano.device")


class ImageIntegrityError(Exception):
    """产物读不出来，或字节与签名清单里的长度/摘要对不上。

    路由把它翻成与另外三条产物错误同一族的 404（不泄漏路径与字节，也不给设备任何「重试就会好」
    的暗示）。错误文案只报「对不上」这个事实与长度，不带任何镜像字节、密钥或令牌。
    """


def read_verified_image(path, expected_sha256=None, expected_size=None):
    """整份读入一次 → 自算 sha256 与长度 → 与期望值比对 → 返回这份字节。

    期望值来自签名清单（路由传的是 `releases` 行上的 `sha256`/`size`，而
    `manifest.load_authorization()` 已经核对过它与签名清单逐字段一致）。比对不通过就抛
    `ImageIntegrityError`：**不返回半份字节、也不回退到按路径重读**。
    """
    try:
        payload = Path(path).read_bytes()
    except OSError as exc:
        raise ImageIntegrityError("产物读不出来：%s" % type(exc).__name__) from None
    if expected_size is not None and len(payload) != expected_size:
        raise ImageIntegrityError("长度与签名清单不符：期望 %d 字节，实际 %d 字节"
                                  % (expected_size, len(payload)))
    if expected_sha256 is not None and hashlib.sha256(payload).hexdigest() != expected_sha256:
        raise ImageIntegrityError("摘要与签名清单不符（%d 字节）" % len(payload))
    return payload


class FileResponse(_StarletteFileResponse):
    """名字就叫 `FileResponse`（见模块 docstring 第 1 条硬约束，别改名）。

    构造参数与 starlette 的一致，另加两个关键字：`expected_sha256` / `expected_size`。
    第一个位置参数仍是路径（第 2 条硬约束）。
    """

    def __init__(self, path, status_code=200, headers=None, media_type=None, background=None,
                 expected_sha256=None, expected_size=None):
        self.payload = read_verified_image(path, expected_sha256=expected_sha256,
                                          expected_size=expected_size)
        super().__init__(path, status_code=status_code, headers=headers, media_type=media_type,
                         background=background)
        # 旧 FileResponse 的 content-length/last-modified/etag 都来自 stat；这里字节已经在内存里，
        # 直接按这份字节写整包的 content-length（Range 分支会自己覆盖它）。
        self.headers["content-length"] = str(len(self.payload))

    async def __call__(self, scope, receive, send) -> None:
        send_header_only = scope["method"].upper() == "HEAD"
        headers = Headers(scope=scope)
        http_range = headers.get("range")
        # 本响应不提供 If-Range 的验证器（见模块 docstring）：真收到就按「不要用 Range」回整包。
        if http_range is None or headers.get("if-range") is not None:
            await self._handle_simple(send, send_header_only)
        else:
            size = len(self.payload)
            try:
                ranges = self._parse_range_header(http_range, size)
            except MalformedRangeHeader as exc:
                return await PlainTextResponse(exc.content, status_code=400)(scope, receive, send)
            except RangeNotSatisfiable as exc:
                response = PlainTextResponse(status_code=416,
                                             headers={"Content-Range": "*/%d" % exc.max_size})
                return await response(scope, receive, send)

            if len(ranges) == 1:
                start, end = ranges[0]
                await self._handle_single_range(send, start, end, size, send_header_only)
            else:
                await self._handle_multiple_ranges(send, ranges, size, send_header_only)

        if self.background is not None:
            await self.background()

    async def _send_bytes(self, send, data: bytes) -> None:
        """按 chunk_size 切片发；字节已在内存里，分片只为别把一整兆塞进一条 ASGI 消息。"""
        if not data:
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            return
        offset = 0
        while offset < len(data):
            chunk = data[offset:offset + self.chunk_size]
            offset += len(chunk)
            await send({"type": "http.response.body", "body": chunk,
                        "more_body": offset < len(data)})

    async def _handle_simple(self, send, send_header_only: bool) -> None:
        await send({"type": "http.response.start", "status": self.status_code,
                    "headers": self.raw_headers})
        if send_header_only:
            await send({"type": "http.response.body", "body": b"", "more_body": False})
        else:
            await self._send_bytes(send, self.payload)

    async def _handle_single_range(self, send, start: int, end: int, file_size: int,
                                   send_header_only: bool) -> None:
        self.headers["content-range"] = "bytes %d-%d/%d" % (start, end - 1, file_size)
        self.headers["content-length"] = str(end - start)
        await send({"type": "http.response.start", "status": 206, "headers": self.raw_headers})
        if send_header_only:
            await send({"type": "http.response.body", "body": b"", "more_body": False})
        else:
            await self._send_bytes(send, self.payload[start:end])

    async def _handle_multiple_ranges(self, send, ranges, file_size: int,
                                      send_header_only: bool) -> None:
        from secrets import token_hex

        boundary = token_hex(13)
        content_length, header_generator = self.generate_multipart(
            ranges, boundary, file_size, self.headers["content-type"])
        self.headers["content-range"] = "multipart/byteranges; boundary=%s" % boundary
        self.headers["content-length"] = str(content_length)
        await send({"type": "http.response.start", "status": 206, "headers": self.raw_headers})
        if send_header_only:
            await send({"type": "http.response.body", "body": b"", "more_body": False})
        else:
            for start, end in ranges:
                await send({"type": "http.response.body", "body": header_generator(start, end),
                            "more_body": True})
                await send({"type": "http.response.body", "body": self.payload[start:end],
                            "more_body": True})
                await send({"type": "http.response.body", "body": b"\n", "more_body": True})
            await send({"type": "http.response.body",
                        "body": ("\n--%s--\n" % boundary).encode("latin-1"),
                        "more_body": False})
