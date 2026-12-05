r"""仓库内自检：仓库里的文档引用到的「仓库内路径」必须真的存在。

背景（规划卡第 4 轮 P2 包 t_36b7ccc6；上一批同类问题记在项目状态文件「已知问题」6/12）：
这份仓库到现在**一个入口文档都没有**（实测 `git ls-files | grep -i readme` 命中 0），
新人/新代理 clone 完只能靠仓库外的状态文件猜怎么跑。本轮补了顶层 `README.md`（上手指南），
顺手把老毛病钉住：**文档里写出来的仓库内路径，指过去必须真的有东西**。
（同类：`docs/审查-OTA存疑结案-20260928.md` 第六节让人跑的 `.ai/...` 脚本被 `.gitignore`
忽略、克隆里根本不存在 —— 那条已经在文档里写明，本守卫管的是**仓库内**路径。）

扫描清单（卡面定死，四份，一份都不能少）：

    README.md
    docs/审查-OTA升级链路-20260924.md
    docs/审查-OTA存疑结案-20260928.md
    docs/交接-方案1重构-20260923.md

判据（全部 `assert`，读不到就报错；**不许 pytest.skip、不许「找不到就 return」**）：

A. 每份文件里扫出的每个仓库内路径引用，相对仓库根都必须真的存在
   （`EXEMPTIONS` 里**刻意写死举例子**的路径除外；豁免条自己有诚实性自检）。
B. 不许假绿：清单文件缺一个就报错；命中条数有下限；每份清单文件都得有命中；
   扫描器另有**正/负对照** —— 合成一段含不存在路径的样本必须被判红、含存在路径的
   样本必须被认出来（正则或前缀表一旦悄悄失效，这几条先红）。
C. `README.md` 必须点明两件「clone 出来看不到」的事（`.ai/` 不在仓库里、状态文件在
   仓库外），并在「怎么跑」那一节给出能照着敲的命令原文。

引用长什么样（`REFERENCE_RE`）：`<顶层目录>/<路径>.<扩展名>`，顶层目录白名单是仓库里
真实存在的那几个（`server` / `scripts` / `firmware` / `docs` / `tools` / `deploy` /
`prototypes`），扩展名白名单见 `EXTENSIONS`。绝对路径（`/home/opc/...`）**故意不扫**：
正则前面的 `(?<![\w./-])` 会把紧跟在 `/` 或词字符后面的片段排除掉，所以写全文路径
不会被误判成仓库内相对路径。

**边界（要连结论一起引用）**：这是**仓库内自检** —— 它只证明「文档里指的那个文件在这棵树里
存在」，**不证明**那些命令今天还能跑通（命令能不能跑由 `怎么跑` 那几条真实命令自己的退出码
证明），更**不代替**发布闸门（签名、OTA 下发另有各自的闸门）。本测试只读文件：
不构建固件、不签名、不联网、不碰任何服务。
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# 卡面定死的清单：这四份文档里的仓库内路径引用都要真实存在。
MANIFEST = (
    'README.md',
    'docs/审查-OTA升级链路-20260924.md',
    'docs/审查-OTA存疑结案-20260928.md',
    'docs/交接-方案1重构-20260923.md',
)

# 引用只认这些顶层目录（仓库里真实存在的那些）。
PREFIXES = ('server', 'scripts', 'firmware', 'docs', 'tools', 'deploy', 'prototypes')

# 引用只认这些扩展名（与规划卡探针一致）。
EXTENSIONS = ('py', 'sh', 'mjs', 'js', 'md', 'c', 'h', 'json', 'txt', 'html',
              'png', 'xlsx', 'csv', 'yaml', 'yml', 'service', 'conf', 'mks')

# 引用两头都不许贴着别的路径字符：前面不许是 `/`（挡住绝对路径的后半截），
# 后面由 `\.扩展名` 收口。
REFERENCE_RE = re.compile(
    r'(?<![\w./-])((?:' + '|'.join(PREFIXES) + r')/'
    r'[\w./\u4e00-\u9fff-]+\.(?:' + '|'.join(EXTENSIONS) + r'))')

# 出现在引用尾巴上、属于句子标点而不是路径的字符（与规划卡探针一致）。
TRAILING = ".,;:)`'"

# 刻意写死举例子、允许不存在的路径。**目前为空**：四份清单文件里所有命中的
# 仓库内引用都真实存在，一条都不需要豁免。要加条目必须同时满足诚实性自检
# （它真的不存在、它真的被引用到、理由写清楚），见 test_exemptions_are_honest。
EXEMPTIONS = {}

# 假绿下限（口径 = 「每份清单文件内**去重后**的条数」再相加，即
# test_the_guard_is_not_vacuously_green 里 `len({token for _, token in refs})` 逐份求和；
# **不是**去重前的命中数）。2026-09-28 实测（只读探针 `.ai/staging-t_05018971/count-refs.py`，
# 只 import 本模块 + 读这四份文档，不写任何文件）：README.md 12 + 三份既有文档 28（9 + 3 + 16）
# = **40**；同一组文件的 raw（未去重）口径合计 **50**。
# 旧注释那句「三份文档实测 35 条（12 + 3 + 20）」说的是 **raw 口径**，与判据实际比的对象不同源
# （项目状态文件「已知问题 16」）。下限取 35 = 改动前的有效下限（只增不减）：比实测 40 低 5 条，
# 留给文档正常增删的余量；真被压到 35 以下时应当红 —— 断言正文会一起打印每份文件的条数，
# 人能分清「文档结构变了」和「扫描器坏了」。raw 口径另有一道独立下限，见 RAW_MIN_REFERENCES。
MIN_REFERENCES = 35

# 同一件事按 raw 口径（不去重）的第二道下限 —— 本卡之前不存在，只增不减。
# 口径 = 四份清单文件未去重的命中条数之和，2026-09-28 实测 **50**；下限取 45，
# 与上面那条留同样的 5 条余量（README 内部本就有 3 条对同一路径的重复提及，正常改文可能少一两条）。
RAW_MIN_REFERENCES = 45

# 这几份清单文件必须真的被扫到（正则或前缀表失效时这里先红）。
MUST_BE_SCANNED = MANIFEST

# README 的「clone 出来看不到什么」那一节必须点明的事。
README_CLONE_SECTION = '## clone 之后看不到什么'
README_RUN_SECTION = '## 怎么跑'


def find_references(text):
    """按出现顺序返回 `[(行号, 路径), ...]`（未去重）。"""
    refs = []
    for match in REFERENCE_RE.finditer(text):
        token = match.group(1).rstrip(TRAILING).rstrip('/')
        refs.append((text[:match.start()].count('\n') + 1, token))
    return refs


def missing_refs(refs):
    """`[(行号, 路径)]` → 其中「相对仓库根不存在、且没被豁免」的那些。"""
    return [(line, token) for line, token in refs
            if token not in EXEMPTIONS and not (REPO / token).exists()]


def manifest_references():
    """逐份扫清单文件，返回 `{相对路径: [(行号, 路径), ...]}`；缺文件直接报错。"""
    scanned = {}
    for rel in MANIFEST:
        path = REPO / rel
        assert path.is_file(), (
            f'清单里的文档不存在（本守卫要检查的文件必须先存在，不许 skip）：{rel} —— '
            f'这份守卫就是为它建的，把它删了/改名了就要一起改 MANIFEST')
        scanned[rel] = find_references(path.read_text(encoding='utf-8'))
    return scanned


def readme_text():
    path = REPO / 'README.md'
    assert path.is_file(), f'顶层 README.md 不存在（本轮就是要建它）：{path}'
    return path.read_text(encoding='utf-8')


def section(text, heading_needle):
    """取某个 `## ` 小节（标题 → 下一个同级标题之前）的正文；找不到就报错。"""
    lines = text.split('\n')
    start = None
    for i, line in enumerate(lines):
        if line.startswith('## ') and heading_needle in line:
            start = i
            break
    assert start is not None, f'README 里找不到小节标题（含 {heading_needle!r}）'
    for i in range(start + 1, len(lines)):
        if lines[i].startswith('## '):
            return '\n'.join(lines[start:i])
    return '\n'.join(lines[start:])


# ─────────────────────── 规则 A：引用的仓库内路径必须存在 ───────────────────────

def test_every_referenced_repo_path_exists():
    """清单文件里点名的仓库内路径，相对仓库根必须真的存在（照着去核不该白跑）。"""
    missing = []
    for rel, refs in manifest_references().items():
        for line, token in missing_refs(refs):
            missing.append((rel, line, token))
    assert missing == [], (
        '这些文档里引用的仓库内路径在仓库里不存在（文件, 行号, 引用路径）：'
        f'{missing} —— 改路径时一起改文档，或者把确实只是举例子的路径写进 EXEMPTIONS '
        '并写清理由')


# ─────────────────────── 规则 B：不许假绿 + 正/负对照 ───────────────────────

def test_the_guard_is_not_vacuously_green():
    """命中下限 + 必扫清单 + 每份文件都得有命中（扫到 0 条不许静默通过）。"""
    scanned = manifest_references()
    per_file = {rel: len({token for _, token in refs}) for rel, refs in scanned.items()}
    total = sum(per_file.values())
    assert total >= MIN_REFERENCES, (
        f'四份清单文件里一共只扫到 {total} 条仓库内路径引用（下限 {MIN_REFERENCES}）—— '
        f'正则或前缀表失效了？每份的条数：{per_file}')
    empty = [rel for rel, refs in scanned.items() if not refs]
    assert empty == [], (
        f'这些清单文件里一条仓库内路径引用都没扫到：{empty} —— '
        f'「扫不到」不等于「没问题」，文档结构或正则变了要在这里看见')
    absent = [rel for rel in MUST_BE_SCANNED if not scanned.get(rel)]
    assert absent == [], f'这些必须被扫到的清单文件没有命中：{absent}'


def test_the_raw_reference_count_is_not_vacuously_green():
    """raw 口径（不去重）的第二道假绿下限，基数与依据见 `RAW_MIN_REFERENCES` 的注释。

    与 `test_the_guard_is_not_vacuously_green` 的差别只有去重：那条比「每份文件内去重后之和」
    （实测 40），这条比「未去重的命中数之和」（实测 50）。两道都拦不住的输入，要么是扫描器
    坏了，要么是文档被大段删掉 —— 任意一道红都说明该来看一眼。
    """
    scanned = manifest_references()
    per_file = {rel: len(refs) for rel, refs in scanned.items()}
    total = sum(per_file.values())
    assert total >= RAW_MIN_REFERENCES, (
        f'四份清单文件里未去重一共只扫到 {total} 条仓库内路径引用（raw 口径下限 '
        f'{RAW_MIN_REFERENCES}）—— 每份的条数：{per_file}')


def test_scanner_negative_control_rejects_a_missing_path():
    """负对照：合成一段含不存在路径的样本，必须被扫出来并判为「不存在」。

    前缀表或正则一旦悄悄失效（例如把 `docs` 从 PREFIXES 里删掉），这条先红 ——
    它证明上面那条规则不是靠「扫到 0 条」通过的。
    """
    refs = find_references('见 `docs/审查-no-such-doc-20260928.md` 这一份（合成样本，不该存在）。')
    assert [token for _, token in refs] == ['docs/审查-no-such-doc-20260928.md'], (
        f'合成样本没被扫出来（扫到 {refs}）—— 正则/前缀表失效了，规则 A 等于没跑')
    assert missing_refs(refs) == refs, '合成样本里的那条路径不存在，必须被判为缺失'


def test_scanner_positive_control_accepts_an_existing_path():
    """正对照：合成一段含真实存在路径的样本，必须被认出来且判为「存在」。"""
    refs = find_references('入口是 `scripts/run_integration_host_local.py`（合成样本，真实存在）。')
    assert [token for _, token in refs] == ['scripts/run_integration_host_local.py'], (
        f'合成样本没被扫出来（扫到 {refs}）—— 正则/前缀表失效了')
    assert (REPO / refs[0][1]).exists(), '合成样本里的路径真的存在，不该被判为缺失'
    assert missing_refs(refs) == []


def test_absolute_paths_are_not_mistaken_for_repo_relative_paths():
    """全文路径不该被误判：`/home/opc/.../docs/x.md` 那种不算「仓库内引用」。"""
    refs = find_references('文档在 /home/opc/ai-workspace/knowledge/projects/ 下，'
                           '证据在 /home/opc/ai-workspace/projects/piano-88-key-lights/.ai/ 里。')
    assert refs == [], f'绝对路径被误判成仓库内引用了：{refs}'


def test_exemptions_are_honest():
    """豁免条不许是真的文件、不许是死条、必须写明理由；而且这条自检本身不许恒真。"""
    scanned = manifest_references()
    referenced = {token for refs in scanned.values() for _, token in refs}
    for target, reason in EXEMPTIONS.items():
        assert not (REPO / target).exists(), (
            f'{target} 真的存在 —— 它不是「刻意不存在的示例路径」，删掉这条豁免')
        assert target in referenced, f'{target} 没有任何引用命中，是条死豁免，删掉'
        assert len(reason.strip()) >= 20, f'{target} 的豁免理由太短，写清为什么可以不存在'

    # 反假绿：用两条合成豁免证明上面的自检真的会红（EXEMPTIONS 为空时它也不是恒真）。
    def honest(target, reason, referenced):
        return (not (REPO / target).exists()
                and target in referenced
                and len(reason.strip()) >= 20)

    assert honest('scripts/no-such-tool.py',
                  '合成样本：刻意不存在的示例路径，用来证明这条自检真的会判红',
                  {'scripts/no-such-tool.py'}), '诚实性自检把合法豁免判成了不合法'
    assert not honest('scripts/run_integration_host_local.py',
                      '合成样本：这是个真文件，不该出现在豁免清单里',
                      {'scripts/run_integration_host_local.py'}), (
        '豁免清单里放了真实存在的文件时，这条自检必须判红（否则豁免就成了后门）')
    assert not honest('scripts/no-such-tool.py',
                      '合成样本：没有任何引用命中它，属于死豁免，应当删掉',
                      set()), '死豁免没被判红'


# ─────────────────────── 规则 C：README 必须点明的事 ───────────────────────

def test_readme_says_the_ai_directory_is_not_in_the_repo():
    """README 必须点明：`.ai/` 被 .gitignore 忽略、不在仓库里；状态文件在仓库外。"""
    body = section(readme_text(), README_CLONE_SECTION)
    assert '.ai/' in body, '这一节没点名 `.ai/` 目录 —— 克隆出来的人会以为路径写错了'
    assert '.gitignore' in body, '这一节没说清是 `.gitignore` 把它忽略掉的'
    assert ('不在仓库' in body) or ('不进仓库' in body), (
        '这一节没写「不在仓库里/不进仓库」这句话')
    assert 'ai-workspace/knowledge' in body, (
        '这一节没给出状态文件/任务卡在仓库外的位置（`~/ai-workspace/knowledge/`）')
    assert '仓库外' in body, '这一节没点明那些东西在仓库外（只写「看不到」不够）'


def test_readme_gives_runnable_commands():
    """README 的「怎么跑」一节必须给出能照着敲的命令原文（不是只说「跑测试」）。"""
    body = section(readme_text(), README_RUN_SECTION)
    for needle, why in (
            ('cd server && python -m pytest -q tests', '服务端全量测试命令'),
            ('node --test tests/*.test.mjs', '前端 node 测试命令'),
            ('scripts/run_integration_host_local.py --suite', '固件主机回归入口'),
    ):
        assert needle in body, f'「怎么跑」一节里没有{why}（原文 `{needle}`）'
    assert '.venv/bin' in body, (
        '「怎么跑」一节没说要先把项目内 `.venv/bin` 放到 PATH 最前 —— '
        '前端测试会去调 `python`，不前置会用到系统 3.9')
