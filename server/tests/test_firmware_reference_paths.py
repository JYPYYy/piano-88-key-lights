"""仓库内自检：注释/docstring 里点名的固件文件必须真的在仓库里。

背景（项目状态文件「已知问题 6」）：`server/app/routes_admin.py:39` 与
`server/tests/test_release_version_length.py:4` 都曾写「依据固件 `manifest.h:8` 的
`char version[32]`」——那个路径（`firmware/main/` 下的 `manifest.h`）在仓库里**从来没有过**
（B 包收口卡 t_6e892dc5 线 2 实测 `ls` 它 → rc=2）；真文件是
`firmware/main/manifest_verify.h`，它的第 8 行确实就是 `char version[32];`。
指路错不会让任何断言变红，只会让下一个照着注释去核的人白跑一趟（B 包就是这么发现的），
所以在这里钉住：**注释里点名的固件路径必须真的存在**。

（本文件自觉遵守这条规矩：那个错路径**故意不整条写出来**——写全了它自己就会被本守卫判红。
要复现 B 包那一步，把下面这段的 `firmware/main/` 与 `manifest.h` 接起来再 `ls` 即可。）

注意这条守卫**不证明**「版本号上限 31 是对的」——31 的依据在别处（`app/manifest.py` 的
`canonical()` 里 `('version', 31)` 实测 31 收 / 32 拒；固件 `firmware/main/ota_update.c:31`
的 `#define OTA_VERSION_MAX 32` 与同一文件 `:503` 的 `strlen(target_version) >= OTA_VERSION_MAX`
直接拒）。本守卫只管「注释指的路走不走得通」。

扫描范围（卡面定死）：`server/app/*.py` 与 `server/tests/*.py`（**含本文件自身**）。
`server/*.mjs`、`server/tests/*.mjs` 里同形的引用（3 条：`piano_light_frame.c`、
`piano_light_frame_test.c`、`quality_network_lease.h`）**不在**本守卫范围内——这是范围声明，
不是漏扫的借口；要扩范围就改 `SCAN_DIRS` 并在证据里说明。

引用长什么样（`REFERENCE_RE`）：`firmware/<路径>[:开始行[-结束行]]`，
其中 `<路径>` 必须带一个点分扩展名（`.c` / `.h` / `.defaults` / `.projbuild` 都算）。
不写扩展名白名单：只要 `firmware/` 后面跟的是个像文件名的东西就算引用，
将来新增的引用类型不会被静默漏掉。

四条判据：
1. 每个被引用的路径相对仓库根必须存在（`EXEMPTIONS` 里那条明写的示例路径除外）；
2. 带行号的引用，行号必须落在该文件的行数以内（区间两端都要）；
3. `firmware/main/manifest_verify.h:8` 这一行的内容必须含 `char version[32]`
   —— 把「31 的依据」钉在真文件那一行上，而不是钉在一句转述上；
4. 守卫自己不许假绿：命中的引用条数有下限，且 `MUST_BE_SCANNED` 里那两条必须真的被扫到。

`EXEMPTIONS` 是**审计对象，不是后门**：只放「刻意不存在的示例路径」，每条写明为什么可以
不存在；而且反过来钉住——豁免的路径不许真的存在（存在了就该删掉豁免条），
也不许是没人引用的死条。**若为了让它绿而想再往清单里加条目，说明这份守卫范围选错了**：
改范围（`SCAN_DIRS` / `REFERENCE_RE`）并在证据里说明，不要加条目。

本测试只读文件：不构建固件、不签名、不联网、不碰任何服务。
"""
import re
from collections import namedtuple
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# 卡面定死的范围：这两目录下的 Python 文件（含本文件）。
SCAN_DIRS = ('server/app', 'server/tests')

# firmware/<路径>[:行号[-行号]]，路径必须带一个点分扩展名。
REFERENCE_RE = re.compile(
    r'firmware/[A-Za-z0-9_][A-Za-z0-9_./+-]*\.[A-Za-z0-9_]+'
    r'(?::(?P<start>\d+)(?:-(?P<end>\d+))?)?'
)

# 刻意不存在的示例路径（唯一允许的豁免理由：它是个名字，不对应仓库里的文件）。
EXEMPTIONS = {
    'firmware/build/ignored.c': (
        'test_candidate_evidence.py:8 里喂给 candidate_evidence.sources() 的临时样例名：'
        '这些名字被写进一个 tmp_path 假树，用来证明 build/ 目录会被跳过；'
        '它就是个字符串，仓库里本来就不该有这个文件'),
    'firmware/build-debug/ignored.c': (
        '同上第二个样例：证明 build-debug/ 目录也会被跳过；同样只是个名字，'
        '不对应仓库里任何文件'),
}

# 假绿下限：这两条引用必须被扫到（正则或范围一旦悄悄失效，这里先红）。
MUST_BE_SCANNED = ('firmware/main/manifest_verify.h:8', 'firmware/main/ota_update.c:31')

# 命中条数下限（实测约 17 条；定 10 是防「扫到 0 条」的假绿，不是精确计数）。
MIN_REFERENCES = 10

# 「版本号上限 31」的固件侧依据：真文件的那一行。
VERSION_FIELD = ('firmware/main/manifest_verify.h', 8, 'char version[32]')

Hit = namedtuple('Hit', 'file line text target start end')


def references():
    """扫 `SCAN_DIRS` 下所有 .py，按出现顺序返回 `Hit` 列表。"""
    hits = []
    for folder in SCAN_DIRS:
        for path in sorted((REPO / folder).glob('*.py')):
            text = path.read_text(encoding='utf-8')
            for match in REFERENCE_RE.finditer(text):
                raw = match.group(0)
                start = int(match.group('start')) if match.group('start') else None
                end = int(match.group('end')) if match.group('end') else start
                hits.append(Hit(file=path.relative_to(REPO).as_posix(),
                                line=text[:match.start()].count('\n') + 1,
                                text=raw, target=raw.split(':')[0],
                                start=start, end=end))
    return hits


def test_every_referenced_firmware_path_exists():
    missing = [(h.file, h.line, h.target) for h in references()
               if h.target not in EXEMPTIONS and not (REPO / h.target).is_file()]
    assert missing == [], (
        '注释里点名的固件文件在仓库里不存在（照着注释去核会白跑一趟）'
        f'（文件:行, 引用路径）：{missing}')


def test_referenced_line_numbers_are_inside_the_file():
    outside = []
    for hit in references():
        if hit.start is None or hit.target in EXEMPTIONS:
            continue
        path = REPO / hit.target
        if not path.is_file():
            continue  # 路径本身的问题由上面那条测试报
        total = len(path.read_text(encoding='utf-8').splitlines())
        if not (1 <= hit.start <= hit.end <= total):
            outside.append((hit.file, hit.line, hit.text, total))
    assert outside == [], (
        '引用的行号超出被引用文件的行数（文件:行, 引用, 实际行数）：'
        f'{outside}')


def test_the_version_field_reference_points_at_the_real_line():
    """`char version[32]`（版本号上限 31 的依据）必须真的在那一行上。"""
    scanned = {h.text for h in references()}
    target, lineno, needle = VERSION_FIELD
    assert f'{target}:{lineno}' in scanned, (
        f'守卫没扫到 {target}:{lineno} —— 正则或扫描范围失效了，这条判据等于没跑')
    line = (REPO / target).read_text(encoding='utf-8').splitlines()[lineno - 1]
    assert needle in line, f'{target}:{lineno} 应当含 {needle!r}，实际是 {line!r}'


def test_the_guard_is_not_vacuously_green():
    hits = references()
    scanned = {h.text for h in hits}
    assert len(hits) >= MIN_REFERENCES, f'只扫到 {len(hits)} 条引用，守卫可能没在扫'
    absent = [name for name in MUST_BE_SCANNED if name not in scanned]
    assert absent == [], f'这些必须被扫到的引用没出现：{absent}'
    # 每条引用都要落到一个真实文件上（豁免的除外），不允许整份清单无人命中。
    files = {h.file for h in hits}
    assert {'server/app/routes_admin.py', 'server/tests/test_release_version_length.py'} <= files, (
        f'本守卫就是为这两个文件建的，却没在它们里扫到引用：{sorted(files)}')


def test_exemptions_are_honest():
    """豁免条不许是真的文件、不许是死条、必须写明理由。"""
    hits = references()
    targets = {h.target for h in hits}
    for target, reason in EXEMPTIONS.items():
        assert not (REPO / target).exists(), (
            f'{target} 真的存在了 —— 它不是「刻意不存在的示例路径」，删掉这条豁免')
        assert target in targets, f'{target} 没有任何引用命中，是条死豁免，删掉'
        assert len(reason.strip()) >= 20, f'{target} 的豁免理由太短，写清楚为什么可以不存在'
