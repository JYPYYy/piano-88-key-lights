"""仓库内自检：仓库里的发布文档不许再把「已作废的 0.1.33 一键命令」当成能照做的步骤。

背景（规划卡第 3 轮 P1 包 t_5e220f8a；项目状态文件「已知问题」1/2）：

`docs/交接-方案1重构-20260923.md` 第六节（6.3/6.4/6.5）讲的是 **0.1.33 / tree 044** 那次
RELEASE_INPUT 构建。那份构建**不含 OTA 试运行修复** —— 照 6.4 那条一键命令推上去的固件会
「连不上服务器也被标成有效、之后回不去」（原文见 `docs/审查-OTA升级链路-20260924.md` 存疑 1）。
本机后来重编的 **0.1.34 / tree 045** 才含修复（证据见 `docs/审查-OTA存疑结案-20260928.md`）。

那份交接文档的正文是历史记录、**一个字都不能删**，所以光看正文还是会照 6.4 做 —— 于是这里钉住
两处**作废标注**（文件顶部横幅 + 第六节标题下的小节级说明），并确保发布命令段落确实被扫到：

1. 发布命令段落必须真的被扫到（命中条数下限 + 必检锚点）；扫到 0 条**报错**，
   不许以「没找到就跳过」的方式通过；文件不存在也报错；
2. 每一段发布命令（`release.py` + `release_0NN.json` + `all`/`apply`）**所属的一级小节**里
   必须同时有：作废标记、被作废的构建号（0.1.33 / tree 044）、原因出处（指向两份审查文档之一）；
3. 文件顶部横幅同样要带齐这三样；
4. 同一文档必须点明**当前要发布的是 0.1.34 / tree 045**（见下面 `CURRENT_RELEASE` 表，
   换版本时要一起改 —— 和 `scripts/assemble_release_input.py` 里那张 22 项 CRLF 表一个道理：
   事实表就是事实表，代码不在这里推导版本号）；
5. `docs/审查-OTA存疑结案-20260928.md` 里不许再出现「两版逐字节相同」的旧口径（已知问题 1）、
   第二节必须点明「设备跑 0.1.32」是**继承前提**（已知问题 2）、第六节必须说清
   `.ai/` 下的脚本不在仓库里。

**边界（要连结论一起引用）**：本守卫只管「文档里那两处标注在不在、齐不齐」。
它**不**证明那条一键命令能不能跑、也**不**证明 0.1.34 的产物还在机器上
（`CURRENT_RELEASE['artifacts']` 只是记录，冻结树/构建目录本来就可能被清掉），
更**不**代替签名与发布前的真闸门。本测试只读文件：不构建固件、不签名、不联网、不碰任何服务。
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HANDOVER = REPO / 'docs' / '交接-方案1重构-20260923.md'
FINDINGS = REPO / 'docs' / '审查-OTA存疑结案-20260928.md'
LINK_AUDIT = REPO / 'docs' / '审查-OTA升级链路-20260924.md'

# 当前可发布的构建（**记录**，不是推断）。换版本号 / 换发布树时必须一起改这张表。
# 出处：`docs/审查-OTA存疑结案-20260928.md` 第一节（tree 045 含 OTA 试运行修复的结案）。
# `artifacts` 只作记录：那在本机 `.tmp` 构建目录里，不在仓库、不进判据、不判存在。
CURRENT_RELEASE = {
    'version': '0.1.34',
    'tree': '045',
    'doc': 'docs/审查-OTA存疑结案-20260928.md',
    'artifacts': '/home/opc/piano-build/zcode-dev-20260909/.tmp/quality-045-build/',
}

# 被作废的那次构建（交接文档第六节讲的就是它）。理由出处至少要点到其中一份。
OBSOLETE_RELEASE = {
    'version': '0.1.33',
    'tree': '044',
    'reason_docs': ('docs/审查-OTA升级链路-20260924.md',
                    'docs/审查-OTA存疑结案-20260928.md'),
}

# 「作废」的写法允许几种；只要上下文里出现其中一个就算标了。
OBSOLETE_MARKERS = ('作废', '已废弃', '不要照做', 'obsolete')

# 一键发布命令长什么样：release.py + release_0NN.json + all/apply 三样同段出现。
COMMAND_RE = re.compile(r'release\.py')
PLAN_RE = re.compile(r'release_0\d\d\.json')
STEP_RE = re.compile(r'(?<![A-Za-z0-9_])(?:all|apply)(?![A-Za-z0-9_])')

# 假绿下限：发布命令段落至少这么多条，且必须扫到这次被作废的那份发布配置。
MIN_COMMAND_HITS = 1
MUST_BE_FOUND = 'release_044.json'

# 一级标题（`# ` 开头，不是 `## `）：第六节用的是 h1、6.x 是 h2，
# 判据挂在 h1 那层，这样 6.1–6.5 每一条命令都受第六节标题下的说明管。
H1_RE = re.compile(r'^#[^#]')
H2_PREFIX = '## '


def _read(path):
    assert path.is_file(), f'文档不存在（守卫要检查的文件必须先存在）：{path}'
    return path.read_text(encoding='utf-8')


def _paragraphs(lines):
    """按空行切段，返回 (起始行号, 结束行号, 正文) 列表（只读，不改文件）。"""
    paras, start, buf = [], None, []
    for i, line in enumerate(lines):
        if line.strip():
            if start is None:
                start = i
            buf.append(line)
        elif start is not None:
            paras.append((start, i, '\n'.join(buf)))
            start, buf = None, []
    if start is not None:
        paras.append((start, len(lines), '\n'.join(buf)))
    return paras


def command_paragraphs(text):
    """找出所有「一键发布命令」段落：release.py + release_0NN.json + all/apply 同段出现。"""
    hits = []
    for start, end, body in _paragraphs(text.split('\n')):
        if COMMAND_RE.search(body) and PLAN_RE.search(body) and STEP_RE.search(body):
            hits.append((start, end, body))
    return hits


def _top_body(lines):
    """文件顶部横幅区：第一个 `## ` 标题之前的全部内容（标题行 + 横幅 + 原引言）。"""
    for i, line in enumerate(lines):
        if line.startswith(H2_PREFIX):
            return '\n'.join(lines[:i])
    return '\n'.join(lines)


def _enclosing_h1_body(lines, para_start):
    """从某段往上找最近的**一级**标题，返回「该标题 → 文件末尾」。"""
    for i in range(para_start, -1, -1):
        if H1_RE.match(lines[i]):
            return '\n'.join(lines[i:])
    return ''


def _h2_body(lines, heading_needle):
    """某个 `## ` 小节（标题 → 下一个小节标题之前）的正文。"""
    start = None
    for i, line in enumerate(lines):
        if line.startswith(H2_PREFIX) and heading_needle in line:
            start = i
            break
    assert start is not None, f'找不到小节标题（含 {heading_needle!r}）'
    for i in range(start + 1, len(lines)):
        if lines[i].startswith(H2_PREFIX):
            return '\n'.join(lines[start:i])
    return '\n'.join(lines[start:])


def test_the_documents_exist():
    """三份文档都得在仓库里 —— 缺一个就直接error，别让后面的判据静默跳过。"""
    for path in (HANDOVER, FINDINGS, LINK_AUDIT):
        assert path.is_file(), f'文档不存在：{path}'
    for name in (CURRENT_RELEASE['doc'],) + OBSOLETE_RELEASE['reason_docs']:
        assert (REPO / name).is_file(), (
            f'文档里点名的这份出处不存在：{name} —— 换版本/换文档名时记得改表')


def test_release_command_paragraphs_are_found():
    """不许假绿：发布命令段落必须真的被扫到，而且识别本身要能认出/排除命令行。"""
    lines = _read(HANDOVER).split('\n')
    hits = command_paragraphs('\n'.join(lines))
    assert len(hits) >= MIN_COMMAND_HITS, (
        f'一条「release.py + release_0NN.json + all/apply」的发布命令都没扫到'
        f'（扫到 {len(hits)} 条）—— 正则或文档结构变了？不许以「扫到 0 条」通过')
    joined = '\n'.join(body for _, _, body in hits)
    assert MUST_BE_FOUND in joined, (
        f'扫到的发布命令里没有 {MUST_BE_FOUND}：这条守卫就是为那次构建建的，'
        f'扫到的其实是 {joined[:200]!r}')

    # 正/负对照：合成样本必须一个被认出、一个被排除（正则悄悄失效时这两条先红）。
    assert len(command_paragraphs(
        '```\npython .tmp/release.py .tmp/release_099.json all\n```')) == 1
    assert command_paragraphs(
        '发布配置 `.tmp/release_099.json`（tree=099）已用 Release() 干跑校验通过。') == []


def test_release_command_is_marked_obsolete_with_reason():
    """核心判据：那条一键命令所属小节必须带作废标记 + 作废的构建号 + 理由出处。"""
    lines = _read(HANDOVER).split('\n')
    hits = command_paragraphs('\n'.join(lines))
    assert hits, '没扫到发布命令段落（假绿保护见 test_release_command_paragraphs_are_found）'
    for start, _, body in hits:
        context = _enclosing_h1_body(lines, start)
        where = f'第 {start + 1} 行那段命令'
        assert any(m in context for m in OBSOLETE_MARKERS), (
            f'{where}所属小节里既没有「作废」也没有「不要照做」之类的标记 —— '
            f'照它做会把「连不上服务器也会被标成有效」的 0.1.33 固件推上线')
        assert OBSOLETE_RELEASE['version'] in context, (
            f'{where}所属小节没点名作废的是哪个构建（缺 {OBSOLETE_RELEASE["version"]}）')
        assert 'tree ' + OBSOLETE_RELEASE['tree'] in context, (
            f'{where}所属小节没点名作废的是哪个构建（缺 tree {OBSOLETE_RELEASE["tree"]}）')
        assert any(name in context for name in OBSOLETE_RELEASE['reason_docs']), (
            f'{where}所属小节没给出为什么作废的出处'
            f'（应指向 {OBSOLETE_RELEASE["reason_docs"]} 之一）')
        assert body.strip(), f'{where}命令正文是空的（不可能，说明切段逻辑坏了）'


def test_top_of_file_carries_the_obsolete_banner():
    """文件顶部（第一个小节标题之前）也得有横幅，写清同样三样。"""
    lines = _read(HANDOVER).split('\n')
    top = _top_body(lines)
    assert any(m in top for m in OBSOLETE_MARKERS), (
        '交接文档顶部没有作废横幅 —— 只标注第六节的话，直接从头读的人还是会照 6.4 做')
    assert OBSOLETE_RELEASE['version'] in top, '顶部横幅没点名作废的构建号 0.1.33'
    assert 'tree ' + OBSOLETE_RELEASE['tree'] in top, '顶部横幅没点名作废的是 tree 044'
    assert any(name in top for name in OBSOLETE_RELEASE['reason_docs']), (
        '顶部横幅没给出为什么作废的出处（应指向两份审查文档之一）')


def test_handover_points_at_the_current_release():
    """同一份文档必须点明「当前要发布的是 0.1.34 / tree 045」（表在上面的 CURRENT_RELEASE）。"""
    text = _read(HANDOVER)
    pattern = re.compile(
        rf'要发布的是[^\n]*{re.escape(CURRENT_RELEASE["version"])}'
        rf'[^\n]*tree {re.escape(CURRENT_RELEASE["tree"])}')
    assert pattern.search(text), (
        f'交接文档没有「要发布的是 {CURRENT_RELEASE["version"]} / tree {CURRENT_RELEASE["tree"]}」'
        f'这句话 —— 只说旧的作废了还不够，得把当前该用哪份写出来')
    assert CURRENT_RELEASE['version'] != OBSOLETE_RELEASE['version'], '表里新旧版本号不该相同'
    assert CURRENT_RELEASE['tree'] != OBSOLETE_RELEASE['tree'], '表里新旧发布树不该相同'


def test_pending_issues_doc_drops_the_old_wording():
    """已知问题 1：不许再写「两版逐字节相同」——那是行尾归一化后才成立。"""
    text = _read(FINDINGS)
    assert '两版逐字节相同' not in text, (
        '结论文档里还留着「两版逐字节相同」的旧口径 —— 冻结树是 CRLF、工作树是 LF，'
        'raw sha256 根本不同，得写成「行尾归一化之后」并给出两个 raw 值')
    assert '归一化' in text, '改准后的口径必须点明是「行尾归一化之后」才逐字节相同'


def test_pending_issues_doc_marks_the_inherited_premise():
    """已知问题 2：第二节的「设备跑 0.1.32」必须写明是继承前提、不是本卡核实过的。"""
    lines = _read(FINDINGS).split('\n')
    body = _h2_body(lines, '## 二、存疑 2 结案')
    assert '继承前提' in body, (
        '第二节没有点明「设备现在跑的是 0.1.32（tree 043）」是**继承前提** '
        '（来自历史交接），读者会把它当成本次核实过的结论')
    assert '不是本文核实过的结论' in body, '点明继承前提时要把「没核实过」说清楚'


def test_reproduction_section_says_the_ai_scripts_are_not_in_the_repo():
    """第六节要写明：`.ai/` 下的复现脚本不在仓库里，并给出克隆里也能跑的等价入口。"""
    lines = _read(FINDINGS).split('\n')
    body = _h2_body(lines, '## 六、复现方法')
    assert '.ai/staging-t_a91ef456/' in body, '第六节应当仍然引用那份只读预检脚本（历史记录）'
    assert '.gitignore' in body and '不进仓库' in body, (
        '第六节没说清 `.ai/` 下的脚本被 `.gitignore` 忽略、不进仓库 —— '
        '从真源克隆出来的人会以为路径写错了')
    assert 'scripts/assemble_release_input.py' in body, (
        '第六节没给出「克隆出来也能跑的等价入口」（仓库里的 scripts/assemble_release_input.py）')


# ─────────── 第 4 轮（P1 实现卡 t_a5ac1483，2026-09-28）追加：过期指路收口 ───────────
# 背景：`docs/审查-OTA升级链路-20260924.md` 写于 0.1.33 时代，正文里 7 处 `0.1.33`，第四节还让人去用
# `release_044.json`（这台机器上全盘不存在），而整篇没有任何 09-28 指回标注。
# `docs/审查-OTA存疑结案-20260928.md` 里另有 3 处不带限定语地重述「设备在跑 0.1.32」。
# 下面三条把这几处口径钉在仓库里（上面既有 8 条断言一条没改，只追加）。

LINK_AUDIT_SECTION_4 = '## 四、升级时要注意'
# 「那一节写的是当时口径」允许的写法。
LINK_AUDIT_STALE_MARKERS = ('作废', '已废弃', '不要照做', '按当时口径', '时代标注', 'obsolete')
# 「设备版本号是继承前提」允许的写法（口径与第二节那份前提声明一致）。
INHERITED_PREMISE_MARKERS = ('前提', '未核实', '按当时口径')


def _h2_range(lines, heading_needle):
    """某个 `## ` 小节的 [起, 止) 行号区间（标题行算在这个小节内）。找不到就报错。"""
    start = None
    for i, line in enumerate(lines):
        if line.startswith(H2_PREFIX) and heading_needle in line:
            start = i
            break
    assert start is not None, f'找不到小节标题（含 {heading_needle!r}）'
    for i in range(start + 1, len(lines)):
        if lines[i].startswith(H2_PREFIX):
            return start, i
    return start, len(lines)


def test_link_audit_doc_points_back_at_the_current_release():
    """链路审查文档必须在顶部横幅与第四节两处指回当前版本（它是 0.1.33 时代写的）。"""
    lines = _read(LINK_AUDIT).split('\n')
    pattern = re.compile(
        rf'要发布的是[^\n]*{re.escape(CURRENT_RELEASE["version"])}'
        rf'[^\n]*tree {re.escape(CURRENT_RELEASE["tree"])}')
    places = (('文件顶部横幅（第一个 `## ` 之前）', _top_body(lines)),
              (f'第四节 `{LINK_AUDIT_SECTION_4}`', _h2_body(lines, LINK_AUDIT_SECTION_4)))
    for where, body in places:
        assert pattern.search(body), (
            f'{where}没有「要发布的是 {CURRENT_RELEASE["version"]} / tree '
            f'{CURRENT_RELEASE["tree"]}」的指回 —— 只留正文的话，照第四节第 1 条做会去重建早就作废的 0.1.33')
        assert CURRENT_RELEASE['doc'] in body, (
            f'{where}的指回没给出出处（应指向 {CURRENT_RELEASE["doc"]}）')
        assert any(m in body for m in LINK_AUDIT_STALE_MARKERS), (
            f'{where}没点明那一节的 0.1.33 / release_044.json 是当时口径、已作废')


def test_findings_doc_qualifies_every_device_version_claim():
    """结案文档里凡「设备在跑 0.1.32」的段落，除非落在第二节内，都必须带限定语。"""
    lines = _read(FINDINGS).split('\n')
    sec_start, sec_end = _h2_range(lines, '## 二、存疑 2 结案')
    checked, offenders = 0, []
    for start, _, body in _paragraphs(lines):
        if '0.1.32' not in body:
            continue
        if sec_start <= start < sec_end:
            continue  # 第二节自带前提声明，由 test_pending_issues_doc_marks_the_inherited_premise 判
        checked += 1
        if not any(m in body for m in INHERITED_PREMISE_MARKERS):
            offenders.append((start + 1, body[:100]))
    assert checked >= 3, (
        f'只扫到 {checked} 段含 0.1.32 的段落（第二节之外的已知 3 处）—— '
        f'文档结构变了？不许以「扫到 0 段」静默通过')
    assert not offenders, (
        f'这些段落把「设备在跑 0.1.32」当成本文核实过的结论，没写明是继承前提 / 未核实：{offenders}')


def test_handover_stale_offline_claim_is_corrected():
    """交接第四节第 3 条的「超时串超过 3s 页面命令被拒」在现码上已不成立，必须就地更正。"""
    lines = _read(HANDOVER).split('\n')
    body = _h2_body(lines, '## 四、还剩的')
    assert 'LINK_GRACE_S' in body, (
        '第四节没点出会话中判的是 LINK_GRACE_S —— 读者会以为设备离线判定还是 3s 的那一套')
    assert ('已不成立' in body) or ('实测更正' in body), (
        '第四节没把第 3 条那句老账标成「已不成立」/「实测更正」—— '
        '读者会以为会话中超过 3s 页面新点的命令就被拒成 device_offline')
    assert 'server/app/quality_service.py' in body, (
        '第四节没点到现码位置（server/app/quality_service.py:232 的 reachable()）')
