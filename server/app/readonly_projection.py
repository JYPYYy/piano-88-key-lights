"""Fail-closed projections, not a universal historical-log secret detector."""
import json
import re

from .readonly_store import LINE_BYTES, STATUS_BYTES, MAX_ID

# No app_version, idf_version, chip, slot or other arbitrary stored text is exposed.
NUMBERS = {
    "uptime_s": (0, 4294967295), "reset_reason": (0, 64),
    "ota_state": (-1, 10), "flash_bytes": (0, 1073741824),
    "psram_bytes": (0, 1073741824), "heap_internal_free": (0, 1073741824),
    "heap_internal_min_ever": (0, 1073741824), "heap_largest_block": (0, 1073741824),
    "heap_psram_free": (0, 1073741824), "wifi_rssi": (-127, 0),
    "wifi_disconnects": (0, 4294967295), "log_pending": (0, 4294967295),
    "log_dropped": (0, 4294967295), "chip_revision": (0, 65535),
}
# Full-line match only. Firmware cloud_client.c:535,397; TAG="cloud" at line 26.
# ANSI/decorated, truncated, concatenated or unknown historical lines stay filtered.
HEARTBEAT_OK = re.compile(r"I \([0-9]{1,10}\) cloud: \[state\] 心跳HTTP成功，累计成功 ([0-9]{1,10})")
HEARTBEAT_FAIL = re.compile(r"W \([0-9]{1,10}\) cloud: !!! 心跳失败 status=(-?[0-9]{1,3})")


def integer(value, low, high):
    return value if type(value) is int and low <= value <= high else None


def text(raw, size, maximum):
    if type(size) is not int or not 0 <= size <= maximum or not isinstance(raw, bytes):
        return None
    if len(raw) != size:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeError:
        return None


def overview(row, device_id, now):
    status = {}
    raw = text(row["status_raw"], row["status_size"], STATUS_BYTES)
    if raw is not None:
        try:
            # Input bytes are capped by the store; no strict JSON depth limit is claimed.
            value = json.loads(raw)
            if isinstance(value, dict):
                status = value
        except (ValueError, RecursionError):
            pass
    last_seen = integer(row["last_seen"], 0, 253402300799)
    return {
        "device_id": device_id, "server_time": now,
        "enabled": bool(row["enabled"]) if type(row["enabled"]) is int and row["enabled"] in (0, 1) else None,
        "last_seen": last_seen,
        "last_seen_semantics": "last_recorded_device_contact_not_heartbeat_or_online_proof",
        "status": {key: integer(status.get(key), *bounds) for key, bounds in NUMBERS.items()},
    }


def log_row(row):
    line = "[filtered]"
    raw = text(row["line_raw"], row["line_size"], LINE_BYTES)
    if raw is not None:
        match = HEARTBEAT_OK.fullmatch(raw)
        if match and 0 <= int(match[1]) <= 4294967295:
            line = "heartbeat_http_success count={}".format(int(match[1]))
        match = HEARTBEAT_FAIL.fullmatch(raw)
        if match and (int(match[1]) == -1 or 100 <= int(match[1]) <= 599):
            line = "heartbeat_http_failure status={}".format(int(match[1]))
    return {"id": integer(row["id"], 1, MAX_ID),
            "ts": integer(row["ts"], 0, 253402300799), "line": line}
