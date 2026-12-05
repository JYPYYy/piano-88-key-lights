#!/usr/bin/env python3
"""Assemble a firmware release-input tree from the working tree + a frozen base tree.

这个工具把「上一次真发布（tree 045）实际用的组装规则」固化成可复现的命令，
并顺带打一份「相对基底冻结树的漂移报告」。目的是避免下一次发布再靠人肉挑文件：

  * 6.3 那次是因为 allowlist 漏了一个头文件，编译直接失败；
  * 更坏的情况是悄悄带着旧文件发布 —— 编译能过，但设备跑的不是你以为的那份代码。

本工具只组装「发布输入树」，**不构建、不签名、不发布、不改版本号、不改发布序号**。
签名与 OTA 仍然由原来的手工流程负责（私钥不在这里，也不会被本工具读取）。

===============================================================================
组装规则（045 那次用的规则 ＋ 2026-09-28 改的那一条，第 2 条）
===============================================================================
1. `main/`、`experimental/`、`tests/` 三个目录**整份**用当前工作树覆盖 —— 不做
   allowlist。理由是这两个方向都出过事：手写白名单会漏文件（044 漏头文件），
   手写黑名单会漏「新增文件」（新文件根本不在名单里）。整目录复制是唯一一个
   「新增文件自动进树」的规则。
2. 顶层这五个**构建/分区文件整份用当前工作树（仓库）那份**覆盖：
       sdkconfig.defaults, sdkconfig.defaults.release, sdkconfig.defaults.debug,
       partitions.csv, CMakeLists.txt
   为什么现在从仓库取（2026-09-28 改的，这一句是给三个月后的人看的）：发布构建
   （`scripts/trusted_build.py`）是在**组装出来的这棵树的目录里**跑的，`idf.py` 读的
   就是这棵树里的 `sdkconfig.defaults`。以前这五个文件是从 `--base`（043 冻结树）
   整份搬过来的，后果是：**在仓库里改配置对发布输入树完全无效** —— 树里那份永远等于
   043 那份。这正是 `CONFIG_ESP_TASK_WDT_PANIC` 那次改动踩到的坑（只改仓库配置，
   组出来的树里根本没有这个开关）。改成从工作树取之后，树里那份 = 仓库 HEAD 那份。
   基底树（`--base`）仍然必填，但只用于两件事：① 校验基底树本身完整
   ② 打漂移报告做对比（报告 F 节会直接列出「与基底那份内容不同」的文件）。
   历史注：最早从基底取是因为 043 那次发布的真实输入就是基底那份（build-record 声明
   sha256 aac9daaa…），而当时仓库 HEAD 里是一份另写的旧底稿。那份旧底稿后来已经被
   换成发布用的同一份，所以「从基底取」这个规则只剩坏处。
3. `version.txt` 写成 `--version` 指定的值 + 一个 LF。**不许自动推断、不许自增**：
   版本号与发布序号是用户的决定，工具只负责把它落到文件里。
4. 顶层**不引入** `sdkconfig.input-bench` / `sdkconfig.uart0` 这类工作树里的
   旁支片段 —— 它们不在发布输入里。

===============================================================================
行尾（CRLF/LF）坑 —— 别删这段
===============================================================================
基底/交付冻结树的 C 源文件来自 Windows 侧工作副本，**行尾是 CRLF**；而仓库
工作树里同样的文件是 **LF**（本机 checkout）。所以「从工作树整份复制」得到的是
LF，直接和 045 交付树逐字节比会 22 个文件对不上 —— 不是内容错，是行尾。

实测（2026-09-28，`quality-045-release/firmware` 的 main/experimental/tests 三个
目录共 95 个文件 vs 仓库工作树）：
  * 文件集合完全相同（95/95，无多无少）；
  * 73 个文件逐字节相同（两边都是 LF）；
  * 22 个文件「去掉行尾后相同」—— 045 树是 CRLF，工作树是 LF。

行尾是**逐文件**的、不是全局规则：22 个 CRLF 文件里 6 个在 043 基底里本来就是
CRLF（原样继承下来），16 个是 Windows 侧新写/改写的（编辑器落 CRLF）。剩下 73 个
是 Linux 侧生成的（工具产出、测试文件、md）。仓库里没有 `.gitattributes` 之类的
规则能推出这个集合，所以它必须被**记录**下来 —— 就是下面这张表。
新增文件默认 LF；哪个文件真的需要 CRLF，就往表里加一行（工具会检查表里的路径
在输出树里确实存在，拼错了会直接报错，不会静默忽略）。

===============================================================================
用法
===============================================================================
    <repo>/.venv/bin/python scripts/assemble_release_input.py \
        --out /tmp/rel/firmware --version 0.1.34
    # --base 默认就是 043 冻结树；--report 不给就打到 stdout

报告为什么不写在 `--out` 里面：发布输入树要被逐字节拿去构建、还要能跟历史发布树
做逐字节比对，多一个报告文件就不是同一棵树了。所以报告只去 stdout 或 `--report`
指定的别的路径；`--report` 指到 `--out` 里面会被直接拒绝。

退出码：0 成功 / 2 参数错 / 3 基底树不可用 / 4 输出目录不安全或非空 / 5 行尾表里的
路径在输出树里不存在。
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import os
import re
import shutil
import sys

# 与基底冻结树对比时用到的目录（整份覆盖）。
COPIED_DIRS = ("main", "experimental", "tests")

# 顶层的构建/分区文件：**一律取工作树（仓库）那份**，不从基底树拿。
# 2026-09-28 之前这里叫 PRESERVED_FROM_BASE、从 --base 复制 —— 那会让「仓库改了配置」
# 对发布输入树无效（发布构建读的就是树里这份）。改名就是为了让名字不再说谎。
# 白名单仍然只有这五个：`sdkconfig.input-bench` / `sdkconfig.uart0` 这类旁支片段不进树。
TOP_LEVEL_FROM_WORKTREE = (
    "sdkconfig.defaults",
    "sdkconfig.defaults.release",
    "sdkconfig.defaults.debug",
    "partitions.csv",
    "CMakeLists.txt",
)

# 默认基底冻结树：设备在跑的 0.1.32 / 也是 0.1.34 那次发布的基底。
DEFAULT_BASE = ("/home/opc/piano-build/zcode-dev-20260909/"
                ".tmp/quality-043-release/firmware")

# 记录：这些路径在发布输入树里是 CRLF（相对 firmware/ 的路径）。
# 来源：`quality-045-release/firmware` 实测的 22 个 CRLF 文件（见文件头「行尾坑」）。
CRLF_PATHS = (
    "main/app_common.h",
    "main/manifest_verify.c",
    "main/manifest_verify.h",
    "main/ota_update.c",
    "main/ota_update.h",
    "main/piano_calibration.c",
    "main/piano_calibration.h",
    "main/quality_link.c",
    "main/self_test.h",
    "main/wifi_sta.c",
    "main/wifi_sta.h",
    "experimental/piano_key_geometry.h",
    "experimental/piano_key_mapping.c",
    "experimental/piano_live_events.h",
    "experimental/quality_check.c",
    "experimental/quality_check.h",
    "tests/log_ring_host.c",
    "tests/ota_trial_host.c",
    "tests/piano_frame_competition_host.c",
    "tests/piano_free_play_host.c",
    "tests/quality_network_lease_host.c",
    "tests/wifi_slots_host.c",
)

VERSION_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
# 前导零不许放行：旧写法 ^\d+\.\d+\.\d+$ 会放 00.1.34 过去，然后按字面写进 version.txt
# （实测见项目状态文件「已知问题 11①」，C 包收口卡 t_041c7fda 线 2）。只收这一种，别的行为不动。

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_BASE = 3
EXIT_OUT_UNSAFE = 4
EXIT_EOL_POLICY = 5


def log(msg: str) -> None:
    print(msg)


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def to_crlf(data: bytes) -> bytes:
    """LF -> CRLF，幂等（已经 CRLF 的不会被变成 CRCRLF）。"""
    return data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")


def eol_name(data: bytes) -> str:
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    if crlf and lf:
        return "mixed"
    return "crlf" if crlf else "lf"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def norm(data: bytes) -> bytes:
    """归一化行尾，用于「内容是否真的变了」的判定。"""
    return data.replace(b"\r\n", b"\n")


def rel_files(root: str, dirs=COPIED_DIRS):
    out = []
    for d in dirs:
        base = os.path.join(root, d)
        for dirpath, _sub, files in os.walk(base):
            for name in sorted(files):
                out.append(os.path.relpath(os.path.join(dirpath, name), root))
    return sorted(out)


def check_out_path(out: str, base: str, repo_fw: str) -> None:
    """绝不写回冻结树/生产树：输出目录不能落在基底树里，也不能落在仓库 firmware 里。"""
    real_out = os.path.realpath(out)
    real_base = os.path.realpath(base)
    real_fw = os.path.realpath(repo_fw)

    def inside(child: str, parent: str) -> bool:
        return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)

    if inside(real_out, real_base):
        raise SystemExit(f"--out 落在基底冻结树里，拒绝执行：{real_out}")
    if inside(real_out, real_fw):
        raise SystemExit(f"--out 落在仓库 firmware/ 里，拒绝执行：{real_out}")
    if real_out == os.path.realpath("/"):
        raise SystemExit("--out 是 /，拒绝执行")
    if os.path.isdir(out) and os.listdir(out) and "--force" not in sys.argv:
        raise SystemExit(f"--out 已存在且非空，拒绝覆盖（确认要覆盖请加 --force）：{out}")
    if os.path.exists(out) and not os.path.isdir(out):
        raise SystemExit(f"--out 已存在且不是目录：{out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="组装固件发布输入树（不构建/不签名/不发布）",
    )
    ap.add_argument("--out", required=True,
                    help="输出目录（发布输入树的 firmware/ 目录），必填")
    ap.add_argument("--version", required=True,
                    help="写进 version.txt 的版本号，形如 0.1.34；不许自动推断或自增")
    ap.add_argument("--base", default=DEFAULT_BASE,
                    help="基底冻结树（默认 043 交付树的 firmware/）；不存在直接报错退出")
    ap.add_argument("--repo", default=None,
                    help="仓库根目录（默认按脚本位置推断：<repo>/scripts/本脚本）")
    ap.add_argument("--report", default=None,
                    help="漂移报告写到这个文件；不给则写到 stdout（不能写在 --out 里面）")
    ap.add_argument("--force", action="store_true",
                    help="允许写进已存在且非空的 --out")
    args = ap.parse_args(argv)

    if not VERSION_RE.match(args.version):
        log(f"版本号格式不对：{args.version!r}（要形如 0.1.34）")
        return EXIT_USAGE

    repo = args.repo or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    repo_fw = os.path.join(repo, "firmware")
    if not os.path.isdir(repo_fw):
        log(f"仓库 firmware/ 不存在：{repo_fw}")
        return EXIT_USAGE

    base = os.path.abspath(args.base)
    if not os.path.isdir(base):
        log(f"基底冻结树不存在：{base}\n（本工具不会新建基底树；请检查 --base 或换机器）")
        return EXIT_BASE
    # 基底树已经不提供任何「保留文件」了（顶层五个文件从工作树取），但基底树必须仍然
    # 完整：① 它是漂移报告的对比基准 ② 缺件的基底树是「机器没准备好」的信号，不能静默过。
    missing_base = [f for f in TOP_LEVEL_FROM_WORKTREE
                    if not os.path.isfile(os.path.join(base, f))]
    if missing_base:
        log(f"基底树里缺这些文件：{missing_base}（基底树不完整，拒绝执行）")
        return EXIT_BASE
    for d in COPIED_DIRS:
        if not os.path.isdir(os.path.join(base, d)):
            log(f"基底树里缺目录：{d}/（基底树不完整，拒绝执行）")
            return EXIT_BASE

    # 顶层五个文件从工作树取 ⇒ 工作树里必须真的有（缺了就在这里报错，不要抛 traceback）。
    missing_repo = [f for f in TOP_LEVEL_FROM_WORKTREE
                    if not os.path.isfile(os.path.join(repo_fw, f))]
    if missing_repo:
        log(f"仓库 firmware/ 里缺这些顶层构建/分区文件：{missing_repo}（拒绝执行）")
        return EXIT_USAGE

    out = os.path.abspath(args.out)
    try:
        check_out_path(out, base, repo_fw)
    except SystemExit as exc:
        log(str(exc))
        return EXIT_OUT_UNSAFE

    report_to = None
    if args.report:
        report_to = os.path.abspath(args.report)
        if report_to == out or report_to.startswith(out.rstrip(os.sep) + os.sep):
            log("--report 不能写在 --out 目录里面（会污染发布输入树）")
            return EXIT_OUT_UNSAFE

    log(f"repo     = {repo}")
    log(f"base     = {base}")
    log(f"out      = {out}")
    log(f"version  = {args.version}")

    # ---- 1) 三个目录整份覆盖（新增文件自动进树，不做 allowlist）----
    written = []
    for rel in rel_files(repo_fw):
        src = os.path.join(repo_fw, rel)
        dst = os.path.join(out, rel)
        data = read_bytes(src)
        if rel in CRLF_PATHS:
            data = to_crlf(data)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as fh:
            fh.write(data)
        shutil.copystat(src, dst)
        written.append(rel)

    # ---- 行尾表自检：表里的路径必须真的在输出树里 ----
    stale = [p for p in CRLF_PATHS if p not in set(written)]
    if stale:
        log("行尾表里有输出树里不存在的路径（文件改名/删除后忘了更新表）：")
        for p in stale:
            log(f"  {p}")
        return EXIT_EOL_POLICY

    # ---- 2) 顶层构建/分区文件：一律取工作树（仓库）那份 ----
    for name in TOP_LEVEL_FROM_WORKTREE:
        src = os.path.join(repo_fw, name)
        dst = os.path.join(out, name)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)
        shutil.copystat(src, dst)

    # ---- 3) version.txt（LF，末尾一个换行）----
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "version.txt"), "wb") as fh:
        fh.write((args.version + "\n").encode("ascii"))

    # ---- 4) 漂移报告 ----
    report = build_report(repo_fw, base, out, args.version)
    if report_to:
        with open(report_to, "w", encoding="utf-8") as fh:
            fh.write(report)
        log(f"漂移报告 -> {report_to}")
    else:
        log("")
        log(report)

    log(f"组装完成：{out}（{len(written)} 个源文件 + "
        f"{len(TOP_LEVEL_FROM_WORKTREE)} 个顶层文件（取工作树） + version.txt）")
    log("本工具不构建、不签名、不发布；签名与 OTA 仍走原流程。")
    return EXIT_OK


def build_report(repo_fw: str, base: str, out: str, version: str) -> str:
    """相对基底冻结树的漂移报告（以组装出来的发布输入树为准）。"""
    out_files = set(rel_files(out))
    base_files = set(rel_files(base))
    new_files = sorted(out_files - base_files)
    dropped = sorted(base_files - out_files)

    lines = []
    lines.append("# 发布输入树漂移报告（vs 基底冻结树）")
    lines.append("")
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines.append(f"生成时间(UTC) = {now}")
    lines.append(f"基底树        = {base}")
    lines.append(f"输出树        = {out}")
    lines.append(f"version.txt   = {version}")
    lines.append("")

    lines.append(f"## A. 本树有 / 基底无（新增，{len(new_files)} 项）")
    if new_files:
        for rel in new_files:
            data = read_bytes(os.path.join(out, rel))
            lines.append(f"  + {rel}  eol={eol_name(data)}  sha256={sha256_bytes(data)[:16]}…")
    else:
        lines.append("  （无）")
    lines.append("")

    lines.append(f"## B. 基底有 / 本树无（丢了，{len(dropped)} 项）")
    if dropped:
        for rel in dropped:
            lines.append(f"  - {rel}")
    else:
        lines.append("  （无）")
    lines.append("")

    same_raw, eol_only, changed = [], [], []
    for rel in sorted(out_files & base_files):
        o = read_bytes(os.path.join(out, rel))
        b = read_bytes(os.path.join(base, rel))
        if o == b:
            same_raw.append(rel)
        elif norm(o) == norm(b):
            eol_only.append(rel)
        else:
            changed.append(rel)

    lines.append(f"## C. 内容不同（真变化，{len(changed)} 项）")
    if changed:
        for rel in changed:
            o = read_bytes(os.path.join(out, rel))
            b = read_bytes(os.path.join(base, rel))
            ol = len(norm(o).splitlines())
            bl = len(norm(b).splitlines())
            lines.append(f"  = {rel}  行数 {bl} -> {ol}（差 {ol - bl:+d}）"
                         f"  eol: 输出={eol_name(o)} 基底={eol_name(b)}")
    else:
        lines.append("  （无）")
    lines.append("")

    lines.append(f"## D. 只有行尾不同、内容相同（{len(eol_only)} 项）")
    if eol_only:
        for rel in eol_only:
            o = read_bytes(os.path.join(out, rel))
            b = read_bytes(os.path.join(base, rel))
            lines.append(f"  ~ {rel}  eol: 输出={eol_name(o)} 基底={eol_name(b)}")
    else:
        lines.append("  （无）")
    lines.append("")

    lines.append(f"## E. 逐字节相同（{len(same_raw)} 项）")
    lines.append(f"  （{len(same_raw)} 个文件两边逐字节一致，不展开）")
    lines.append("")

    lines.append("## F. 顶层构建/分区文件的来源（一律取工作树那份；基底那份只用于对比）")
    for name in TOP_LEVEL_FROM_WORKTREE:
        p = os.path.join(out, name)
        data = read_bytes(p)
        base_p = os.path.join(base, name)
        note = ""
        if os.path.isfile(base_p):
            base_data = read_bytes(base_p)
            if base_data != data:
                ol = len(norm(data).splitlines())
                bl = len(norm(base_data).splitlines())
                note = (f"  <- 与基底那份**内容不同**（基底 sha256={sha256_bytes(base_data)[:16]}…，"
                        f"行数 {bl} -> {ol}，差 {ol - bl:+d}）；"
                        f"这是本树相对基底的可见差异，不是丢件")
            else:
                note = "  （与基底那份逐字节相同）"
        lines.append(f"  * {name}  sha256={sha256_bytes(data)[:16]}…  来源=工作树{note}")
    lines.append("")

    lines.append("## 汇总")
    lines.append(f"  新增 {len(new_files)} / 丢失 {len(dropped)} / 内容不同 {len(changed)} / "
                 f"仅行尾不同 {len(eol_only)} / 逐字节相同 {len(same_raw)}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
