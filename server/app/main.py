"""阶段1 最小服务入口。

范围只有：设备登记/鉴权、批准产物清单、受限下载、心跳与有界日志入库、白名单命令队列、
人工发布批准。刻意不做截图上传、曲库抓取、识谱和灯标定。
"""
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from . import config, db
from .routes_admin import router as admin_router
from .routes_device import router as device_router
from .routes_music import router as music_router, UPLOAD_PATH

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
log = logging.getLogger("piano")

app = FastAPI(title="piano-min-service", version="0.1.0", docs_url=None, redoc_url=None)


@app.on_event("startup")
def on_startup() -> None:
    db.init()
    config.ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    log.info("最小服务已就绪 bind=%s:%d 产物目录=%s",
             config.BIND_HOST, config.BIND_PORT, config.ARTIFACT_DIR)
    if not config.ADMIN_PASS_HASH:
        log.warning("未配置管理员口令哈希，/admin 全部登录请求将被拒绝")


@app.middleware("http")
async def guard_and_headers(request: Request, call_next):
    """请求体上界、身份头处置与响应头。

    Cloudflare Access 断言未配置时，任何传入的 Cf-Access-* 头一律不采信：
    只认本地会话 Cookie。宁可管理面保持回环，也不因为一个可伪造的头就放行。
    """
    length = request.headers.get("content-length")
    # The raw music endpoint authenticates before its own strict header/stream
    # limits (2 MiB). Keep the existing 64 KiB policy for every other route.
    if (request.url.path != UPLOAD_PATH and length is not None
            and length.isdigit() and int(length) > config.MAX_BODY_BYTES):
        return JSONResponse(status_code=413, content={"detail": "请求体过大"})

    if not config.CF_ACCESS_ENABLED:
        for name in request.headers.keys():
            if name.lower().startswith("cf-access-"):
                log.warning("收到 %s 头但 Access 校验未配置，已忽略，不作为身份依据", name)
                break

    response = await call_next(request)
    # 含设备状态、日志与身份的响应一律不进任何共享缓存。
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    return response


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.include_router(device_router)
app.include_router(admin_router)
app.include_router(music_router)
