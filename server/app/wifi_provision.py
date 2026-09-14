"""待下发 Wi-Fi 配置的暂存。

口令只存在本进程内存里：不写数据库、不进命令 param、不进日志、不进心跳。
设备用自己的鉴权 TLS 通道取一次；心跳报出该槽 SSID 已经落盘后自动清除。
进程重启会丢失暂存内容，这是有意的——重新提交一次即可，不留长期明文。
"""
from __future__ import annotations

import threading
import time
from typing import Any, Dict, Optional

# 暂存寿命。够设备下一次心跳取走，又不至于长期留着明文。
DEFAULT_TTL_S = 900
MAX_SSID_LEN = 32
MAX_PASSWORD_LEN = 63
SLOTS = (1, 2)

_lock = threading.Lock()
_pending: Dict[str, Dict[str, Any]] = {}


class WifiProvisionError(ValueError):
    """提交内容不合法。消息里不包含口令。"""


def _prune(now: float) -> None:
    for device_id in [k for k, v in _pending.items() if v["expires_at"] <= now]:
        _pending.pop(device_id, None)


def stage(device_id: str, slot: int, ssid: str, password: str,
          ttl_s: int = DEFAULT_TTL_S) -> Dict[str, Any]:
    """暂存一组配置等设备来取。同一设备只保留最后一次提交。"""
    if slot not in SLOTS:
        raise WifiProvisionError("槽位只能是 1 或 2")
    if not ssid or len(ssid) > MAX_SSID_LEN:
        raise WifiProvisionError("SSID 为空或超过 32 字节")
    # WPA2 个人网口令 8–63 字节；空口令表示开放网络，这里按现场要求不允许。
    if not (8 <= len(password) <= MAX_PASSWORD_LEN):
        raise WifiProvisionError("口令长度需在 8–63 字节之间")
    if len(ssid.encode("utf-8")) > MAX_SSID_LEN or len(password.encode("utf-8")) > MAX_PASSWORD_LEN:
        raise WifiProvisionError("SSID 或口令的字节长度超出驱动上限")

    now = time.time()
    with _lock:
        _prune(now)
        _pending[device_id] = {
            "slot": slot, "ssid": ssid, "password": password,
            "expires_at": now + ttl_s, "staged_at": now, "delivered": 0,
        }
    return status(device_id)


def status(device_id: str) -> Dict[str, Any]:
    """给管理界面看的状态：只有槽位、SSID 和剩余时间，永远没有口令。"""
    now = time.time()
    with _lock:
        _prune(now)
        item = _pending.get(device_id)
        if item is None:
            return {"staged": False}
        return {
            "staged": True, "slot": item["slot"], "ssid": item["ssid"],
            "delivered": item["delivered"], "expires_in_s": int(item["expires_at"] - now),
        }


def take(device_id: str) -> Optional[Dict[str, Any]]:
    """设备取一次。保留到 TTL 或确认落盘为止，保存失败时还能再取一次重试。"""
    now = time.time()
    with _lock:
        _prune(now)
        item = _pending.get(device_id)
        if item is None:
            return None
        item["delivered"] += 1
        return {"slot": item["slot"], "ssid": item["ssid"], "password": item["password"]}


def clear(device_id: str) -> bool:
    with _lock:
        return _pending.pop(device_id, None) is not None


def note_slot_report(device_id: str, slot_ssids: Dict[int, str]) -> None:
    """心跳报出该槽 SSID 已与暂存一致，说明配置已落盘，立即清掉内存里的口令。"""
    with _lock:
        item = _pending.get(device_id)
        if item is None:
            return
        if slot_ssids.get(item["slot"]) == item["ssid"]:
            _pending.pop(device_id, None)
