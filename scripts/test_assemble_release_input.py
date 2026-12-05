#!/usr/bin/env python3
"""自测：`scripts/assemble_release_input.py` 组装出来的发布输入树是否与上次真发布逐字节相同。

真判据 = 上次真发布的输入树（0.1.34 / tree 045）：
    /home/opc/piano-build/zcode-dev-20260909/.tmp/quality-045-release/firmware
基底 = 设备在跑的 0.1.32（tree 043）：
    /home/opc/piano-build/zcode-dev-20260909/.tmp/quality-043-release/firmware

比对范围：`main/`、`experimental/`、`tests/` 三个目录（递归）+ 五个顶层文件
（sdkconfig.defaults / .release / .debug、partitions.csv、CMakeLists.txt）+ version.txt，
**逐字节**（不做行尾忽略；行尾也是发布输入的一部分）。

===============================================================================
2026-09-28：真判据从「与 045 逐字节相同」改成「与 045 + 一条已声明的差异逐字节相同」
===============================================================================
用户拍板开启 `CONFIG_ESP_TASK_WDT_PANIC`，那一行进了仓库那份 `firmware/sdkconfig.defaults`；
而组装工具同时改成**顶层五个文件一律取工作树（仓库）那份**（见工具 docstring 第 2 条）。
两个改动叠加的结果是：组装出来的树比 045 树**多且只多这一行**。

所以本测试的比对基准不再直接是 045 树（它现在必然差一个文件），而是
「045 树 + 下面 `EXPECTED_DIFF_FROM_REF` 声明的那一行」这棵**期望参考树**。
这不是放宽：期望参考树本身就是被钉住的 —— 先有一条判据要求「045 树与本测试造出来的
期望参考树，差异恰好是那 1 个文件、恰好是新增那 1 行、没有删改别的行」，然后
第 2/3 条判据仍然是**逐字节**比对（任何别的差异照旧判红）。

判据里第 5 条换了对象：原来断言「五个顶层文件来自基底树（不是工作树那份）」——
那是**旧机制**的断言，机制改掉之后它必然为假，继续留着就是留一句假话。
现在改成三件事，一件比一件紧：① 五个顶层文件都来自**仓库工作树**；
② 其中之一（sdkconfig.defaults）是相对基底树唯一不同的那个；
③ 白名单之外的顶层片段（`sdkconfig.input-bench` / `sdkconfig.uart0`）确实存在于仓库、
   但**没有**被引进树（否则第 ② 条是空转）。其余检查项一字未改。

退出码：
    0   全部通过
    1   有检查失败（打印每一条失败项）
    77  跳过：本机没有那两棵冻结树（约定码，和 autotools 的 skip 一致）。
        跳过时打印一行 `SKIP:` 说明，调用方看到 77 就知道「不是失败、是没条件跑」。

这个脚本**只读**：只把组装结果写到临时目录（tempfile.mkdtemp），不构建、不签名、
不部署，也不写冻结树；跑之前/之后都会给两棵冻结树算指纹，指纹变了就直接判失败。

独立执行：
    <repo>/.venv/bin/python scripts/test_assemble_release_input.py
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(REPO, "scripts", "assemble_release_input.py")

BUILD = "/home/opc/piano-build/zcode-dev-20260909/.tmp"
FROZEN_BASE = os.path.join(BUILD, "quality-043-release", "firmware")
FROZEN_REF = os.path.join(BUILD, "quality-045-release", "firmware")

REF_VERSION = "0.1.34"
DIRS = ("main", "experimental", "tests")
TOP_FILES = ("sdkconfig.defaults", "sdkconfig.defaults.release",
             "sdkconfig.defaults.debug", "partitions.csv", "CMakeLists.txt",
             "version.txt")

# 相对 045 树的**唯一一条已声明预期差异**（2026-09-28 用户拍板开启 CONFIG_ESP_TASK_WDT_PANIC，
# 见本文件头上的说明）。声明与实际不符时本测试会直接判失败，不会静默放宽。
EXPECTED_DIFF_FROM_REF = ("sdkconfig.defaults", b"CONFIG_ESP_TASK_WDT_PANIC=y\r\n")
# 那一行在仓库那份里插在这个锚点行后面。
EXPECTED_DIFF_ANCHOR = b"CONFIG_ESP_INT_WDT=y\r\n"
# 白名单之外的顶层片段：仓库工作树里确实有，但**不许**被引到发布输入树里。
NON_WHITELIST_TOP_FILES = ("sdkconfig.input-bench", "sdkconfig.uart0")

SKIP_RC = 77

FAILURES = []
CHECKS = 0


def check(ok: bool, label: str, detail: str = "") -> bool:
    global CHECKS
    CHECKS += 1
    if ok:
        print(f"[OK]   {label}")
    else:
        print(f"[FAIL] {label}" + (f"  -- {detail}" if detail else ""))
        FAILURES.append(label + (f"  -- {detail}" if detail else ""))
    return ok


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def same_bytes(a: str, b: str) -> bool:
    """两个文件是否逐字节相同（sha256 比较；不做行尾归一化）。"""
    if not (os.path.isfile(a) and os.path.isfile(b)):
        return False
    return hashlib.sha256(read_bytes(a)).hexdigest() == hashlib.sha256(read_bytes(b)).hexdigest()


def make_expected_ref(dst: str) -> None:
    """把 045 冻结树复制到 dst，再把**声明的那一条**预期差异施加上去。

    任何一步对不上（锚点不唯一 / 那一行已经在树里 / 插入不是净增 1 行）都直接抛
    AssertionError：声明过期或写错时宁可当场炸，也不要静默放宽成「随便差什么都算过」。
    """
    shutil.copytree(FROZEN_REF, dst)
    rel, line = EXPECTED_DIFF_FROM_REF
    p = os.path.join(dst, rel)
    data = read_bytes(p)
    assert data.count(EXPECTED_DIFF_ANCHOR) == 1, (
        f"{rel}: 锚点行 {EXPECTED_DIFF_ANCHOR!r} 在 045 树里出现 "
        f"{data.count(EXPECTED_DIFF_ANCHOR)} 次（应为 1 次）")
    assert line not in data, f"{rel}: 声明的那一行已经在 045 树里了，EXPECTED_DIFF_FROM_REF 过期"
    before = len(data.split(b"\r\n"))
    after = data.replace(EXPECTED_DIFF_ANCHOR, EXPECTED_DIFF_ANCHOR + line)
    assert len(after.split(b"\r\n")) == before + 1, "插入的不是正好 1 行"
    with open(p, "wb") as fh:
        fh.write(after)


def tree_files(root: str):
    out = []
    for d in DIRS:
        base = os.path.join(root, d)
        for dirpath, _sub, files in os.walk(base):
            for name in sorted(files):
                out.append(os.path.relpath(os.path.join(dirpath, name), root))
    return sorted(out)


def tree_digest(root: str) -> str:
    """整棵树的指纹：逐文件 sha256 的清单再取一次 sha256。"""
    lines = []
    for rel in tree_files(root):
        lines.append(f"{hashlib.sha256(read_bytes(os.path.join(root, rel))).hexdigest()}  {rel}")
    for name in TOP_FILES:
        p = os.path.join(root, name)
        if os.path.isfile(p):
            lines.append(f"{hashlib.sha256(read_bytes(p)).hexdigest()}  {name}")
    return hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()


def run_tool(args):
    proc = subprocess.run([sys.executable, TOOL] + args,
                          capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


def main() -> int:
    print("=== test_assemble_release_input (真判据 = tree 045 冻结树 + 一条已声明差异，逐字节比对) ===")
    missing = [p for p in (FROZEN_BASE, FROZEN_REF) if not os.path.isdir(p)]
    if missing:
        print(f"SKIP: 本机缺少冻结树，跳过比对（不是失败）: {missing}")
        print(f"SKIP_RC={SKIP_RC}")
        return SKIP_RC
    print(f"基底 = {FROZEN_BASE}")
    print(f"真判据 = {FROZEN_REF}（下面再加一条已声明差异，见文件头）")

    base_digest_before = tree_digest(FROZEN_BASE)
    ref_digest_before = tree_digest(FROZEN_REF)

    work = tempfile.mkdtemp(prefix="assemble-release-input-test-")
    try:
        out = os.path.join(work, "firmware")
        report = os.path.join(work, "assemble-report.txt")
        rc, log = run_tool(["--out", out, "--version", REF_VERSION,
                            "--base", FROZEN_BASE, "--report", report])
        check(rc == 0, "工具退出码 0", f"rc={rc}\n{log[-2000:]}")
        if rc != 0:
            return 1
        check(os.path.isfile(report), "漂移报告落盘", report)

        # ---- 0) 期望参考树 = 045 树 + 唯一一条已声明预期差异 ----
        exp_ref = os.path.join(work, "expected-ref")
        make_expected_ref(exp_ref)
        print(f"期望参考树 = {exp_ref}")
        ref_all = sorted(tree_files(exp_ref) + [f for f in TOP_FILES
                                                if os.path.isfile(os.path.join(exp_ref, f))])

        # ---- 0b) 先钉住「声明」本身：045 树 vs 期望参考树，差异必须**恰好**是声明的那个
        #      文件、那 1 行，而且没有删行/改行。没有这条，第 2/3 条就变成无限放宽。
        declared_file, declared_line = EXPECTED_DIFF_FROM_REF
        exp_diff_files = sorted(rel for rel in ref_all
                                if not same_bytes(os.path.join(FROZEN_REF, rel),
                                                  os.path.join(exp_ref, rel)))
        check(exp_diff_files == [declared_file],
              f"声明成立：045 树与期望参考树只差 {declared_file} 这 1 个文件",
              f"实际有差异的文件={exp_diff_files}")
        ref_cfg = read_bytes(os.path.join(FROZEN_REF, declared_file))
        exp_cfg = read_bytes(os.path.join(exp_ref, declared_file))
        added = [l for l in exp_cfg.split(b"\r\n") if l and l not in ref_cfg.split(b"\r\n")]
        removed = [l for l in ref_cfg.split(b"\r\n") if l and l not in exp_cfg.split(b"\r\n")]
        check(added == [declared_line.rstrip(b"\r\n")] and removed == [],
              "声明成立：差异恰好是「新增声明的那一行」，没有删行/改行",
              f"added={added} removed={removed}")
        proc = subprocess.run(["diff", "-r", FROZEN_REF, exp_ref],
                              capture_output=True, text=True)
        check(proc.returncode != 0, "045 树与期望参考树确实不同（预期差异非空，不是空声明）",
              f"rc={proc.returncode}")
        print("  diff -r 045 树 vs 期望参考树：")
        for ln in proc.stdout.splitlines():
            print(f"    {ln}")

        # ---- 1) 文件集合（多一个、少一个都算失败）----
        # ref_all 上面已按期望参考树算好（期望参考树与 045 树文件集合相同）。
        out_all = sorted(tree_files(out) + [f for f in TOP_FILES
                                            if os.path.isfile(os.path.join(out, f))])
        check(set(ref_all) == set(out_all), "文件集合与 045 完全一致",
              f"多={sorted(set(out_all) - set(ref_all))} 少={sorted(set(ref_all) - set(out_all))}")

        # ---- 2) 逐字节（sha256 是严格字节比较，不做行尾归一化）----
        # 基准是期望参考树，不是 045 树本身：任何**除已声明那一条之外**的差异照旧判红。
        mismatch = []
        for rel in ref_all:
            a, b = os.path.join(exp_ref, rel), os.path.join(out, rel)
            if not os.path.isfile(b):
                mismatch.append(f"{rel}: 输出树里没有这个文件")
                continue
            ha = hashlib.sha256(read_bytes(a)).hexdigest()
            hb = hashlib.sha256(read_bytes(b)).hexdigest()
            if ha != hb:
                mismatch.append(f"{rel}: {ha[:16]}… != {hb[:16]}…")
        check(not mismatch, f"逐字节相同（{len(ref_all)} 个文件，基准=045树+已声明差异）",
              "; ".join(mismatch[:10]))

        # ---- 3) diff -r（不忽略行尾）也要 rc=0 ----（对期望参考树）
        proc = subprocess.run(["diff", "-r", exp_ref, out], capture_output=True, text=True)
        check(proc.returncode == 0, "diff -r 不忽略行尾 rc=0（对期望参考树）",
              f"rc={proc.returncode} {proc.stdout[:800]}{proc.stderr[:400]}")

        # ---- 4) version.txt 内容（LF，末尾一个换行）----
        vpath = os.path.join(out, "version.txt")
        vbytes = read_bytes(vpath) if os.path.isfile(vpath) else b""
        check(vbytes == (REF_VERSION + "\n").encode(), "version.txt == '0.1.34\\n'",
              repr(vbytes[:40]))

        # ---- 5) 五个顶层文件的来源：**仓库工作树那份**（2026-09-28 起；旧机制是从基底树取，
        #          那条断言现在必然为假，已替换 —— 理由见本文件头）。这条就是
        #          「发布输入树里的顶层配置 = 仓库 HEAD 那份」的直接判据。
        for name in TOP_FILES[:-1]:
            a = os.path.join(REPO, "firmware", name)
            b = os.path.join(out, name)
            check(os.path.isfile(b) and read_bytes(a) == read_bytes(b),
                  f"顶层文件来自仓库工作树: {name}")
        # 5b) 相对基底 043 树：只有**声明的那个**文件不同，其余四个逐字节相同
        #     （这四个在三处一直相同；哪天它们也不一样了，这里会立刻说出来）。
        base_diff = [name for name in TOP_FILES[:-1]
                     if not same_bytes(os.path.join(FROZEN_BASE, name), os.path.join(out, name))]
        check(base_diff == [EXPECTED_DIFF_FROM_REF[0]],
              f"相对基底 043 树只有 {EXPECTED_DIFF_FROM_REF[0]} 不同（就是声明的那一个）",
              f"实际不同的顶层文件={base_diff}")

        # ---- 5c) 白名单之外的顶层片段：仓库里真的有，但不许被引到树里 ----
        #     （工具 docstring 第 4 条点名了 sdkconfig.input-bench / sdkconfig.uart0。
        #      先确认它们在仓库里存在，否则下面那条判据是空转、会假绿。）
        present_in_repo = [f for f in NON_WHITELIST_TOP_FILES
                           if os.path.isfile(os.path.join(REPO, "firmware", f))]
        check(present_in_repo == list(NON_WHITELIST_TOP_FILES),
              "仓库工作树里确实有白名单之外的顶层片段（否则下一条是空转）",
              f"实际存在={present_in_repo}")
        top_in_out = sorted(f for f in os.listdir(out)
                            if os.path.isfile(os.path.join(out, f)))
        check(top_in_out == sorted(TOP_FILES),
              "输出树顶层文件 = 5 个白名单 + version.txt，别的顶层片段一个都没进来",
              f"实际={top_in_out}")

        # ---- 6) 行尾抽查：CRLF 表里的文件真的是 CRLF，表外的真是 LF ----
        import importlib.util
        spec = importlib.util.spec_from_file_location("assemble_release_input", TOOL)
        assert spec is not None and spec.loader is not None, f"无法加载工具模块：{TOOL}"
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        crlf_paths = set(mod.CRLF_PATHS)
        wrong_eol = []
        for rel in tree_files(out):
            data = read_bytes(os.path.join(out, rel))
            crlf = data.count(b"\r\n") > 0
            if crlf != (rel in crlf_paths):
                wrong_eol.append(f"{rel}: crlf={crlf} 表内={rel in crlf_paths}")
        check(not wrong_eol, f"行尾与记录表一致（表内 {len(crlf_paths)} 项）",
              "; ".join(wrong_eol[:10]))

        # ---- 7) 边界：缺基底 / 版本号格式 / 输出落在基底树里，必须拒绝 ----
        rc, _ = run_tool(["--out", os.path.join(work, "x1"), "--version", REF_VERSION,
                          "--base", os.path.join(work, "no-such-base")])
        check(rc == 3, "缺基底树 -> rc=3（不静默新建）", f"rc={rc}")
        rc, _ = run_tool(["--out", os.path.join(work, "x2"), "--version", "1.2",
                          "--base", FROZEN_BASE])
        check(rc == 2, "版本号格式非法 -> rc=2（不自动推断）", f"rc={rc}")
        rc, _ = run_tool(["--out", os.path.join(FROZEN_BASE, "must-not-write"),
                          "--version", REF_VERSION, "--base", FROZEN_BASE])
        check(rc == 4, "输出落在基底冻结树里 -> rc=4（拒绝写资产树）", f"rc={rc}")
        check(not os.path.exists(os.path.join(FROZEN_BASE, "must-not-write")),
              "拒绝之后基底树里确实没有多出目录")
        rc, _ = run_tool(["--out", os.path.join(REPO, "firmware", "must-not-write"),
                          "--version", REF_VERSION, "--base", FROZEN_BASE])
        check(rc == 4, "输出落在仓库 firmware/ 里 -> rc=4", f"rc={rc}")

        # ---- 7b) 版本号的前导零不许放行（项目状态文件「已知问题 11①」）----
        # 0.1.34（合法）的 rc=0 已由第 1 项主路径覆盖，这里只加「前导零必须拒」和
        # 「合法版本原样落盘、不做归一化」。
        for bad in ("00.1.34", "01.2.3", "1.02.3", "1.2.03"):
            out_bad = os.path.join(work, "bad-" + bad.replace(".", "_"))
            rc, log = run_tool(["--out", out_bad, "--version", bad, "--base", FROZEN_BASE])
            check(rc == 2, f"前导零版本号 {bad} -> rc=2（不许按字面写进 version.txt）",
                  f"rc={rc}\n{log[-400:]}")
            check(not os.path.exists(out_bad), f"被拒的版本号 {bad} 不许落下任何输出树")
        out_nine = os.path.join(work, "nine")
        rc, log = run_tool(["--out", out_nine, "--version", "9.9.9", "--base", FROZEN_BASE])
        check(rc == 0, "9.9.9 是合法版本号 -> rc=0", f"rc={rc}\n{log[-400:]}")
        nine_v = read_bytes(os.path.join(out_nine, "version.txt")) \
            if os.path.isfile(os.path.join(out_nine, "version.txt")) else b""
        check(nine_v == b"9.9.9\n", "version.txt 按字面写（LF，不归一化）", repr(nine_v))

        # ---- 8) 冻结树只读：跑完指纹没变 ----
        check(tree_digest(FROZEN_BASE) == base_digest_before, "基底冻结树跑完未被改动")
        check(tree_digest(FROZEN_REF) == ref_digest_before, "真判据冻结树跑完未被改动")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print()
    print(f"检查项 {CHECKS}，失败 {len(FAILURES)}")
    if FAILURES:
        for f in FAILURES:
            print(f"  - {f}")
        print("RESULT=FAIL")
        return 1
    print("RESULT=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
