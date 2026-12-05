#!/usr/bin/env python3
"""离线生成管理员口令哈希。

用法：python3 tools/make_admin.py
口令从标准输入读，不走命令行参数——命令行会进 shell 历史和进程列表。
输出的哈希放进环境变量 PIANO_ADMIN_PASS_HASH；明文口令不进代码库、不进日志、不进交接文件。
"""
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.security import admin_password_hash  # noqa: E402


def main() -> int:
    pw = getpass.getpass("管理员口令（输入不回显）: ")
    if len(pw) < 12:
        print("口令至少 12 位。", file=sys.stderr)
        return 1
    if pw != getpass.getpass("再输一次: "):
        print("两次输入不一致。", file=sys.stderr)
        return 1

    print("\n把下面这行放进服务的环境变量（不要提交到任何文件）：")
    print('PIANO_ADMIN_PASS_HASH="{}"'.format(admin_password_hash(pw)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
