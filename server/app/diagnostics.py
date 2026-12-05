"""Public diagnostic projection: only fixed firmware ACK reasons may leave storage."""
# No free-text fallback: an unknown reason may contain credentials or console input.
ACK_DETAILS = frozenset({
    "", "device_id 不匹配", "缺少 expires_at", "设备时钟未同步，无法判断有效期",
    "命令已过期", "已执行过，幂等忽略", "日志级别不在白名单内",
    "缺少日志级别参数", "缺少目标版本", "设备当前不接受更新", "命令类型不在白名单内",
})


def public_ack_detail(value):
    """Keep known reason text exactly; conceal everything else, including legacy rows."""
    if value is None:
        return None
    if isinstance(value, str) and len(value) <= 256 and value in ACK_DETAILS:
        return value
    return "[filtered]"
