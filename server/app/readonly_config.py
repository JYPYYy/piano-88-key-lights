"""Independent, opt-in diagnostics configuration; no administrator configuration import."""
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional


@dataclass(frozen=True)
class Settings:
    enabled: bool = False
    device_id: str = ""
    token_sha256: str = ""
    db_path: Optional[Path] = None

    def validate(self) -> "Settings":
        valid = type(self.enabled) is bool
        if self.enabled:
            valid = (valid and isinstance(self.device_id, str)
                     and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{3,63}", self.device_id) is not None
                     and isinstance(self.token_sha256, str)
                     and re.fullmatch(r"[0-9a-f]{64}", self.token_sha256) is not None
                     and isinstance(self.db_path, Path) and self.db_path.is_absolute())
        if not valid:
            raise RuntimeError("READONLY_CONFIG_INVALID") from None
        return self


def load(environ: Optional[Mapping[str, str]] = None) -> Settings:
    env = os.environ if environ is None else environ
    try:
        flag = env.get("PIANO_READONLY_ENABLED", "0")
        if flag not in ("0", "1"):
            raise ValueError()
        if flag == "0":
            return Settings()
        raw_path = env.get("PIANO_READONLY_DB_PATH", "")
        if not raw_path or "\x00" in raw_path:
            raise ValueError()
        return Settings(True, env.get("PIANO_READONLY_DEVICE_ID", ""),
                        env.get("PIANO_READONLY_TOKEN_SHA256", ""), Path(raw_path)).validate()
    except Exception:
        # Never include supplied values, paths, or chained parser exceptions.
        raise RuntimeError("READONLY_CONFIG_INVALID") from None
