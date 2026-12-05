"""仓库内自检：`firmware/sdkconfig.defaults` 必须还是「发布用的那份配置」。

背景（项目状态文件「已知问题 3」+ `docs/交接-方案1重构-20260923.md:219-229` 6.3 节）：
仓库 HEAD 里这份 `sdkconfig.defaults` 曾是 09-07 的旧底稿（LF、2337 字节），它写着
`CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y`（发布闸门里的 FORBIDDEN 项）、缺
`CONFIG_ESP_CONSOLE_SECONDARY_NONE=y` 与 `CONFIG_PIANO_QUALITY_CHECK=y`（两项都在
REQUIRED 里）以及其余 `PIANO_*` 开关；而三次真发布（tree 043/044/045）用的是另一份
（CRLF、2679 字节、sha256 `aac9daaa…`）。因为 `firmware/main/Kconfig.projbuild:69-72`
写着 `config PIANO_USB_MIDI_INPUT` 的 `depends on !ESP_CONSOLE_USB_SERIAL_JTAG &&
!ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG`，用旧底稿从仓库重建时**琴键输入（USB MIDI
Host）根本开不出来**——那是设备的核心功能。偏差一次就静默存在了很久，所以在这里钉住。

**边界（必须连同结论一起引用）**：`REQUIRED_CONFIG` / `FORBIDDEN_CONFIG` 这两个集合的
**真正权威不在本仓库里**，而在发布驱动 `.tmp/release.py`（签名前跑的闸门；`.gitignore:7`
忽略 `.tmp/`）。仓库里唯一能看到它们成员的地方是 `server/tests/test_release_driver.py:106-112`，
而那条测试在本机**永远 skip**（实测原因 `release driver not present`）。因此本文件是
**仓库内自检**：它钉的是「上面这些开关在仓库这份文件里就是发布用的取值」，
**不是**「与签名闸门逐字一致」的证明——那需要 `.tmp/release.py` 进仓库才做得了。

本测试不构建固件、不签名、不部署：读的是仓库里那份配置文件；另有一条**行为**判据会在临时
目录里真跑一次 `scripts/assemble_release_input.py` 的组装（只写临时目录，仓库工作树与
043/045 冻结树都不动）。

2026-09-28 追加（用户拍板「开」）：`CONFIG_ESP_TASK_WDT_PANIC` 的取值钉成 `y`（进 REQUIRED），
并加一条行为判据证明「**发布输入树里的顶层配置文件就是仓库这份**」—— 以前那份是从 043 冻结树
整份搬过去的，仓库里改配置对发布输入树无效（组装工具因此也改成了取工作树那份，见
`scripts/assemble_release_input.py` docstring 第 2 条）。
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[2] / 'firmware' / 'sdkconfig.defaults'
REPO = Path(__file__).resolve().parents[2]
ASSEMBLE_TOOL = REPO / 'scripts' / 'assemble_release_input.py'
FROZEN_BASE = Path('/home/opc/piano-build/zcode-dev-20260909/.tmp/quality-043-release/firmware')

# 发布构建读的就是发布输入树里的这几个顶层文件（idf.py 在树目录里跑）。
TOP_LEVEL_FILES = ('sdkconfig.defaults', 'sdkconfig.defaults.release',
                   'sdkconfig.defaults.debug', 'partitions.csv', 'CMakeLists.txt')

# 发布用的取值（来源：043/045 冻结树那份 sdkconfig.defaults，sha256 aac9daaa…）。
REQUIRED = {
    'CONFIG_PIANO_USB_MIDI_INPUT': 'y',
    'CONFIG_PIANO_INPUT_LIGHT_ECHO': 'y',
    'CONFIG_PIANO_QUALITY_CHECK': 'y',
    'CONFIG_PIANO_LIGHT_HIGH_FIRST': 'y',
    'CONFIG_ESP_CONSOLE_SECONDARY_NONE': 'y',
    'CONFIG_ESP_CONSOLE_UART_DEFAULT': 'y',
    'CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG': 'n',
    'CONFIG_ESP_CONSOLE_SECONDARY_USB_SERIAL_JTAG': 'n',
    'CONFIG_PIANO_WUYA_BENCH': 'n',
    'CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE': 'y',
    'CONFIG_APP_ANTI_ROLLBACK': 'n',
    'CONFIG_OTA_ALLOW_HTTP': 'n',
    'CONFIG_ESP_HTTPS_OTA_ALLOW_HTTP': 'n',
    # 2026-09-28 用户拍板「开」：任务看门狗超时不再只打印、直接 panic 复位。
    # 这份文件是 release/debug 两个 overlay 的共同底稿，写在这里才不会「某次构建悄悄没这个开关」。
    'CONFIG_ESP_TASK_WDT_PANIC': 'y',
}

# 这些开关一旦被打开，镜像的安全性/输入通路就不对了（成员同 test_release_driver.py 引用的
# FORBIDDEN_CONFIG）。
FORBIDDEN = (
    'CONFIG_ESP_TLS_INSECURE',
    'CONFIG_ESP_TLS_SKIP_SERVER_CERT_VERIFY',
    'CONFIG_PIANO_WUYA_BENCH',
    'CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG',
)


def settings():
    """把 sdkconfig 片段解析成 {名字: 值}；注释与空行忽略，值原样（含引号、整数）。"""
    text = PATH.read_text(encoding='utf-8')
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        name, sep, value = line.partition('=')
        if not sep:
            continue
        values[name.strip()] = value.strip()
    return values


def test_the_repo_defaults_carry_the_release_switches():
    assert PATH.is_file(), f'仓库里缺这份构建配置：{PATH}'
    values = settings()
    wrong = {name: (want, values.get(name))
             for name, want in REQUIRED.items() if values.get(name) != want}
    assert wrong == {}, (
        '从仓库重建必须得到发布用的同一份配置，这些开关对不上'
        f'（应为, 实际）：{wrong}')


def test_no_forbidden_switch_is_turned_on():
    values = settings()
    on = [name for name in FORBIDDEN if values.get(name) == 'y']
    assert on == [], f'这些开关不许打开（发布闸门会拒）：{on}'


def test_the_file_keeps_the_shape_it_is_released_with():
    """形态也是发布物的一部分：这份文件必须与 043/045 冻结树里那份逐字节相同
    （CRLF、无 BOM、2679 字节），所以既不能统一成 LF，也不能被加上 BOM。

    之所以钉形态而不是钉 sha256：sha256 是别人抄一次就会过期的常量，而形态是
    「下一次有人用编辑器顺手另存」时第一个变的东西；真正的逐字节判据在发布流程里
    用 `cmp` 对着冻结树做，不在本文件里（冻结树不在仓库里）。
    """
    data = PATH.read_bytes()
    assert not data.startswith(b'\xef\xbb\xbf'), '这份文件不该有 BOM（043/045 都没有）'
    assert b'\r\n' in data, '这份文件是 CRLF 的；换成 LF 就不再与发布树逐字节相同'
    lone = re.findall(rb'(?<!\r)\n', data)
    assert lone == [], f'有 {len(lone)} 处裸 LF（行尾混了），发布树那份全是 CRLF'
    assert data.endswith(b'\r\n'), '最后一行也必须是 CRLF 结尾'
    assert len(data) > 2000, f'文件明显被截短了：{len(data)} 字节'


def test_the_release_input_tree_takes_its_top_level_config_from_the_repo(tmp_path):
    """**行为**判据：真跑一次组装，证明「发布输入树里的顶层配置文件 = 仓库这份」。

    为什么不用「读源码里那几行字符串」：那种写法在有人把来源改回基底树时照样绿（
    改的是实参、不是那几行字面），是典型的假绿。这里真跑工具、真读产物 —— 来源改回去，
    这条立刻红。

    前提：本机有基底冻结树 `quality-043-release/firmware`（换机器就没了）以及组装工具。
    缺了按仓库既有风格 `pytest.skip`（与本仓库其它依赖冻结树/发布驱动的测试一致），
    不静默通过。

    只写 pytest 的 tmp_path：不构建固件、不签名、不部署、不碰仓库工作树与冻结树。
    """
    if not FROZEN_BASE.is_dir() or not ASSEMBLE_TOOL.is_file():
        pytest.skip(f'本机没有基底冻结树或组装工具（发布链路条件不具备）：{FROZEN_BASE}')
    out = tmp_path / 'firmware'
    report = tmp_path / 'drift-report.txt'      # 报告写在输出树外面（写在里面工具会拒）
    proc = subprocess.run(
        [sys.executable, str(ASSEMBLE_TOOL), '--out', str(out), '--version', '0.1.34',
         '--base', str(FROZEN_BASE), '--report', str(report)],
        capture_output=True, text=True)
    assert proc.returncode == 0, (
        f'组装失败 rc={proc.returncode}\n--- stdout ---\n{proc.stdout[-2000:]}'
        f'\n--- stderr ---\n{proc.stderr[-2000:]}')
    assert report.is_file(), '漂移报告没落盘'

    # ① 树里那五个顶层文件必须与**仓库工作树**那份逐字节相同 —— 这就是「来源=仓库」。
    wrong = []
    for name in TOP_LEVEL_FILES:
        tree_f = out / name
        if not tree_f.is_file():
            wrong.append(f'{name}: 输出树里没有这个文件')
        elif tree_f.read_bytes() != (REPO / 'firmware' / name).read_bytes():
            wrong.append(f'{name}: 树里那份 != 仓库那份')
    assert wrong == [], f'发布输入树的顶层配置不是从仓库来的：{wrong}'

    # ② 开关真的在里面、真的是 y（★与上面这条合起来才是完整判据：文件一样 + 取值对）
    tree_values = {}
    for raw in (out / 'sdkconfig.defaults').read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        name, sep, value = line.partition('=')
        if sep:
            tree_values[name.strip()] = value.strip()
    assert tree_values.get('CONFIG_ESP_TASK_WDT_PANIC') == 'y', (
        '发布输入树里的 CONFIG_ESP_TASK_WDT_PANIC 应为 y，实际 '
        f"{tree_values.get('CONFIG_ESP_TASK_WDT_PANIC')!r}")

    # ③ 白名单之外的顶层片段不许被引进来（组装工具 docstring 第 4 条）
    top = sorted(p.name for p in out.iterdir() if p.is_file())
    assert top == sorted(list(TOP_LEVEL_FILES) + ['version.txt']), \
        f'发布输入树顶层文件不对（多了/少了）：{top}'
