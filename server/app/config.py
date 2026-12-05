"""阶段1 最小服务配置。

所有可变项都从环境变量读，没有任何凭据写死在源码里。
默认只监听 127.0.0.1，公网入口由已授权的反向代理另行承接。
"""
import os
from pathlib import Path

# 服务根目录。默认取本文件上两级，便于开发期直接跑。
BASE_DIR = Path(os.environ.get("PIANO_BASE_DIR", Path(__file__).resolve().parents[1]))

DB_PATH = Path(os.environ.get("PIANO_DB_PATH", BASE_DIR / "data" / "piano.sqlite3"))
ARTIFACT_DIR = Path(os.environ.get("PIANO_ARTIFACT_DIR", BASE_DIR / "artifacts"))

# 只监听回环。改成 0.0.0.0 需要单独评估，不在阶段1 范围内。
BIND_HOST = os.environ.get("PIANO_BIND_HOST", "127.0.0.1")
BIND_PORT = int(os.environ.get("PIANO_BIND_PORT", "9310"))

# 管理员口令哈希由 tools/make_admin.py 生成后放进环境变量；明文口令不进代码库、不进日志。
ADMIN_USER = os.environ.get("PIANO_ADMIN_USER", "admin")
ADMIN_PASS_HASH = os.environ.get("PIANO_ADMIN_PASS_HASH", "")

# 设备访问令牌有效期。默认 15 分钟：短寿是为了让撤销与轮换真正生效，
# 撤销另有即时检查，不靠自然过期兜底。
TOKEN_TTL_S = int(os.environ.get("PIANO_TOKEN_TTL_S", "900"))

# 管理会话双上限：绝对寿命 8 小时，空闲 30 分钟。两者取先到者。
ADMIN_SESSION_ABSOLUTE_S = int(os.environ.get("PIANO_ADMIN_SESSION_ABSOLUTE_S", "28800"))
ADMIN_SESSION_IDLE_S = int(os.environ.get("PIANO_ADMIN_SESSION_IDLE_S", "1800"))

# 发布批准、撤销、下发更新这类敏感动作要求近期认证，超过该窗口需重新登录。
ADMIN_REAUTH_WINDOW_S = int(os.environ.get("PIANO_ADMIN_REAUTH_WINDOW_S", "300"))

# 登录失败退避：同一(身份, 客户端IP)组合 15 分钟内最多 5 次。
# 只锁该组合，不按 IP 永久封禁，避免共享出口 IP 把自己关在门外。
LOGIN_FAIL_MAX = 5
LOGIN_FAIL_WINDOW_S = 900

# 允许的管理页来源。写请求的 Origin/Referer 必须命中，防跨站提交。
# 回环阶段就是这两个；将来上公网由部署方按实际 FQDN 追加。
ALLOWED_ORIGINS = tuple(
    o.strip()
    for o in os.environ.get(
        "PIANO_ALLOWED_ORIGINS",
        "http://127.0.0.1:9310,http://localhost:9310",
    ).split(",")
    if o.strip()
)

# 有界输入。设备侧已限批量，服务端再挡一道，避免被单个设备灌满磁盘。
MAX_LOG_LINES_PER_POST = 64
MAX_LOG_LINE_CHARS = 512
MAX_LOGS_PER_DEVICE = 2000          # 超出后淘汰最旧的，日志不会无限增长
MAX_BODY_BYTES = 64 * 1024

# 设备侧限流：每设备每分钟允许的请求数。
DEVICE_RATE_LIMIT_PER_MIN = int(os.environ.get("PIANO_DEVICE_RATE_LIMIT", "60"))

# 质检同步是短周期通道（约每秒两次），单独一个桶，不挤占心跳/日志的额度。
DEVICE_QUALITY_RATE_LIMIT_PER_MIN = int(os.environ.get("PIANO_DEVICE_QUALITY_RATE_LIMIT", "240"))

# 质检桥接：设备后端把已认证设备的质检快照转发给本机音乐服务。
# 只允许回环地址；留空表示本服务不提供质检转发，设备会收到 503。
QUALITY_BRIDGE_URL = os.environ.get("PIANO_QUALITY_BRIDGE_URL", "").rstrip("/")
QUALITY_BRIDGE_KEY = os.environ.get("PIANO_QUALITY_BRIDGE_KEY", "")
QUALITY_BRIDGE_TIMEOUT_S = float(os.environ.get("PIANO_QUALITY_BRIDGE_TIMEOUT_S", "3"))


def quality_bridge_ready() -> bool:
    """桥接目标必须是本机回环，跨主机转发设备快照不在授权范围内。"""
    from urllib.parse import urlsplit

    if not QUALITY_BRIDGE_URL or not QUALITY_BRIDGE_KEY:
        return False
    parsed = urlsplit(QUALITY_BRIDGE_URL)
    return parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1")

# 命令白名单。服务端也挡一道，不能只靠设备端自觉。
ALLOWED_COMMANDS = ("status", "set_log_level", "apply_update", "reboot", "wifi_slot")
# wifi_slot 的参数只带动作和槽位；口令另走设备鉴权通道，不进命令表。
ALLOWED_WIFI_SLOT_ACTIONS = ("save1", "save2", "try1", "try2")
ALLOWED_LOG_LEVELS = ("error", "warn", "info")
# 设备回执更新命令后，把链路让给固件下载的时长。必须盖住整轮下载：
# 实测取 240 秒时窗口在下载中途到期，质检同步满血回来抢带宽，
# 一次建连接就要 12.7 秒，镜像反而下不完。窗口还受命令有效期约束，
# 并且设备版本一换就立即失效，装成功不会白挡。
QUALITY_OTA_QUIET_S = 900

# 本阶段唯一支持的板型。manifest 的 board 必须与设备固件里的常量完全相等。
SUPPORTED_BOARD = "esp32s3-zero-4mb"

# 单个 OTA 槽字节数，与固件 partitions.csv 的 0x190000 一致。
# 发布时用它核算镜像是否留足余量；两边改动必须同步。
OTA_SLOT_BYTES = 0x190000
OTA_MARGIN_RATIO = 0.10

# Cloudflare Access 断言校验。未配置时一律不信任任何身份头，
# 管理入口只认本地会话 Cookie，宁可保持回环也不临时匿名放出。
CF_ACCESS_TEAM_DOMAIN = os.environ.get("PIANO_CF_ACCESS_TEAM_DOMAIN", "")
CF_ACCESS_AUD = os.environ.get("PIANO_CF_ACCESS_AUD", "")
CF_ACCESS_ENABLED = bool(CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD)

# 幂等键保留时长。同键同内容重放只产生一次副作用，同键不同内容返回冲突。
IDEMPOTENCY_TTL_S = 3600

# Public DER only; private signing is offline and never performed by this service.
MANIFEST_PUBLIC_KEY_DER_B64 = os.environ.get("PIANO_MANIFEST_PUBLIC_KEY_DER_B64", "")
