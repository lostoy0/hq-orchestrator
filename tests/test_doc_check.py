import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "doc-check.py")
PRD_TPL = os.path.join(ROOT, "skills", "hq-prd", "template.md")
RES_TPL = os.path.join(ROOT, "skills", "hq-research", "template.md")

sys.path.insert(0, os.path.dirname(SCRIPT))
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location("doc_check", SCRIPT)
dc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(dc)

LAUNCH_ROWS = "\n".join(
    "| %s | %s | %s |" % (it, "包含" if it in ("注册", "登录") else "不做：首版不需要", "F-001" if it in ("注册", "登录") else "")
    for it in dc.LAUNCH_ITEMS)

PRD = """---
hq_stage: prd
version: 2
based_on: [competitors@1]
status: draft
updated: 2026-11-26
---

# 记账 需求文档

## 1. 概述
### 目标用户
独立开发者。
## 2. 范围
首版只做记账。
## 3. 用户旅程与信息架构
略。
## 4. 功能需求

### F-001 邮箱注册登录

- 模块：账号
- 优先级：P0
- 用户故事：作为新用户，我想用邮箱注册，以便同步数据
- 验收标准：
  1. 注册后收到验证邮件
  2. 密码错误 5 次锁定 10 分钟
- 界面状态：空：无 / 加载：按钮转圈 / 错误：字段下方提示 / 无权限：不适用（公开页面） / 首次使用：引导卡片
- 权限：所有人
- 埋点：signup_submit
- 依赖：邮件服务

### F-002 记一笔

- 优先级：P1
- 用户故事：作为用户，我想快速记一笔，以便知道钱花在哪
- 验收标准：
  1. 3 步内完成
- 界面状态：不适用（只有接口）
- 埋点：entry_create

## 5. 非功能需求

### NFR-001 首屏速度

- 类别：性能
- 优先级：P0
- 要求：首屏 2 秒内
- 验收标准：
  1. Lighthouse 测 3 次取中位数

### NFR-002 数据安全

- 类别：安全
- 优先级：P0
- 要求：密码加盐哈希
- 验收标准：
  1. 代码审查

### NFR-003 个人信息

- 类别：隐私
- 优先级：P0
- 要求：可导出、可删除
- 验收标准：
  1. 注销后 30 天内删除

## 6. 商业化
订阅。
## 7. 数据与埋点
见上。
## 8. 上线必需项核对

| 项目 | 结论 | 对应需求 |
|---|---|---|
""" + LAUNCH_ROWS + """

## 9. 风险与依赖
无。
## 10. 假设与待确认
- A-01 用户愿意用邮箱注册
## 11. 需求索引

| 编号 | 标题 | 优先级 | 建议版本 | 出处 |
|---|---|---|---|---|
| F-001 | 邮箱注册登录 | P0 | MVP | 第 4 节 |
| F-002 | 记一笔 | P1 | MVP | 第 4 节 |
| NFR-001 | 首屏速度 | P0 | MVP | 第 5 节 |
| NFR-002 | 数据安全 | P0 | MVP | 第 5 节 |
| NFR-003 | 个人信息 | P0 | MVP | 第 5 节 |
"""


def comp(cid, depth, cites):
    return """### %s 产品%s

- 类型：直接
- 深度：%s
- 官网：https://example.com
- 定位与目标用户：个人记账 %s
""" % (cid, cid, depth, " ".join("[S%d]" % i for i in cites))


RESEARCH = """---
hq_stage: research
version: 1
based_on: []
status: draft
updated: 2026-11-26
competitors_target: 3
deep_target: 1
market: cn
mode: online
---

# 记账 竞品调研

## 结论摘要
格局分散 [S1]。
## 调研范围
- 产品类别：记账
## 竞品概览

| 编号 | 名称 | 类型 | 深度 | 一句话定位 | 目标用户 | 商业模式 | 来源 |
|---|---|---|---|---|---|---|---|
| C-01 | A | 直接 | 深挖 | x | y | 订阅 | [S1] |
| C-02 | B | 直接 | 简析 | x | y | 免费 | [S6] |
| C-03 | C | 替代 | 简析 | x | y | 免费 | [S7] |

## 竞品详情

""" + comp("C-01", "深挖", [1, 2, 3, 4, 5]) + comp("C-02", "简析", [6, 2]) + comp("C-03", "简析", [7, 1]) + """
## 对比矩阵
略。
## 定价对比
略。
## 用户痛点与评价
略。
## 机会点
略。
## 对需求的建议
- 首版做自动分类 | C-01 [S3] | P1
## 假设与待确认
## 来源

| 编号 | 标题 | 链接 | 访问日期 |
|---|---|---|---|
""" + "\n".join("| S%d | 页面%d | https://example.com/%d | 2026-11-26 |" % (i, i, i) for i in range(1, 8)) + "\n"


def run(kind, text):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "doc.md")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        r = subprocess.run([sys.executable, SCRIPT, kind, p, "--format", "json"], capture_output=True, text=True)
        return r.returncode, json.loads(r.stdout) if r.stdout.strip().startswith("{") else None


def read(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


class PrdCheckTest(unittest.TestCase):
    def test_valid(self):
        rc, out = run("prd", PRD)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["summary"]["features"], 2)
        self.assertEqual(out["summary"]["nfrs"], 3)

    def errs(self, text, kind="prd"):
        rc, out = run(kind, text)
        self.assertEqual(rc, 1, out)
        return "\n".join(out["errors"])

    def test_missing_frontmatter_and_section(self):
        e = self.errs(PRD.split("---\n", 2)[2].replace("## 6. 商业化", "## 6. 其他"))
        self.assertIn("元数据", e)
        self.assertIn("商业化", e)

    def test_feature_fields(self):
        t = PRD.replace("- 优先级：P1", "- 优先级：高").replace("- 用户故事：作为用户，我想快速记一笔，以便知道钱花在哪\n", "")
        e = self.errs(t)
        self.assertIn("F-002: 优先级", e)
        self.assertIn("F-002: 缺用户故事", e)

    def test_ui_states(self):
        e = self.errs(PRD.replace(" / 首次使用：引导卡片", ""))
        self.assertIn("界面状态缺少：首次使用", e)

    def test_acceptance_required(self):
        e = self.errs(PRD.replace("  1. 3 步内完成\n", ""))
        self.assertIn("F-002: 验收标准至少 1 条", e)

    def test_index_consistency(self):
        e = self.errs(PRD.replace("| F-002 | 记一笔 | P1 |", "| F-002 | 记一笔 | P0 |").replace("| NFR-003 | 个人信息 | P0 | MVP | 第 5 节 |\n", ""))
        self.assertIn("F-002 的优先级 P0 和正文 P1 不一致", e)
        self.assertIn("缺少 NFR-003", e)

    def test_launch_items(self):
        e = self.errs(PRD.replace("| 注销账号 | 不做：首版不需要 |", "| 注销账号 | |").replace("| 登录 | 包含 | F-001 |", "| 登录 | 包含 | |").replace("| 搜索 |", "| 检索 |"))
        self.assertIn("“注销账号”的结论", e)
        self.assertIn("“登录”写了包含，但没写对应需求编号", e)
        self.assertIn("缺少“搜索”这一行", e)

    def test_open_decision_blocks_approved(self):
        t = PRD.replace("status: draft", "status: approved").replace("- A-01 用户愿意用邮箱注册", "- D-01 订阅还是买断")
        self.assertIn("status 不能是 approved", self.errs(t))
        rc, out = run("prd", t.replace("status: approved", "status: draft"))
        self.assertEqual((rc, out["summary"]["open_decisions"]), (0, ["D-01"]))

    def test_placeholders(self):
        e = self.errs(PRD.replace("2. 密码错误 5 次锁定 10 分钟", "2. <可检验的条件>").replace("### F-002 记一笔", "### F-002 <功能名>"))
        self.assertIn("F-001: 还有占位符：<可检验的条件>", e)
        self.assertIn("F-002: 标题缺少名称", e)

    def test_duplicate_id(self):
        self.assertIn("编号重复", self.errs(PRD.replace("### F-002 记一笔", "### F-001 记一笔")))

    def test_warnings(self):
        rc, out = run("prd", PRD.replace("以便同步数据", "同步数据").replace("- 类别：隐私", "- 类别：合规"))
        self.assertEqual(rc, 0)
        w = "\n".join(out["warnings"])
        self.assertIn("作为…，我想…，以便…", w)
        self.assertIn("“隐私”类", w)

    def test_template_matches_checker(self):
        tpl = read(PRD_TPL)
        rows = re.findall(r"^\| ([^|]+?) \| \| \|$", tpl.split("## 8.")[1].split("## 9.")[0], re.M)
        self.assertEqual(rows, dc.LAUNCH_ITEMS)
        rc, out = run("prd", tpl)
        self.assertFalse([x for x in out["errors"] if "缺少二级标题" in x], out["errors"])


class ResearchCheckTest(unittest.TestCase):
    def errs(self, text):
        rc, out = run("research", text)
        self.assertEqual(rc, 1, out)
        return "\n".join(out["errors"])

    def test_valid(self):
        rc, out = run("research", RESEARCH)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["warnings"], [])
        self.assertEqual((out["summary"]["competitors"], out["summary"]["deep"], out["summary"]["sources"]), (3, 1, 7))

    def test_citations(self):
        e = self.errs(RESEARCH.replace("[S5]", "[S9]"))
        self.assertIn("引用了 [S9]", e)
        rc, out = run("research", RESEARCH.replace("[S7]", "[S6]"))
        self.assertTrue(any("S7 没有被引用" in w for w in out["warnings"]))

    def test_min_citations_per_depth(self):
        e = self.errs(RESEARCH.replace("[S1] [S2] [S3] [S4] [S5]", "[S1] [S2] [S3] [S4]"))
        self.assertIn("C-01: 深挖的竞品至少引用 5 个不同来源", e)

    def test_source_table(self):
        e = self.errs(RESEARCH.replace("https://example.com/2 | 2026-11-26", "example.com/2 | 昨天"))
        self.assertIn("S2 的链接", e)
        self.assertIn("S2 的访问日期", e)

    def test_fields_and_overview(self):
        e = self.errs(RESEARCH.replace("- 类型：直接\n- 深度：简析", "- 类型：竞品\n- 深度：简析", 1)
                      .replace("| C-03 | C |", "| C-04 | C |"))
        self.assertIn("C-02: 类型", e)
        self.assertIn("竞品概览: 缺少 C-03", e)
        self.assertIn("C-04 在竞品详情里不存在", e)

    def test_target_counts_are_warnings(self):
        rc, out = run("research", RESEARCH.replace("competitors_target: 3", "competitors_target: 10").replace("deep_target: 1", "deep_target: 3"))
        self.assertEqual(rc, 0)
        w = "\n".join(out["warnings"])
        self.assertIn("少于目标 10 家", w)
        self.assertIn("深挖 1 家", w)

    def test_offline(self):
        t = RESEARCH.replace("mode: online", "mode: offline")
        self.assertIn("未联网", self.errs(t))
        t2 = t.replace("# 记账 竞品调研\n", "# 记账 竞品调研\n\n> 本报告未联网，仅依据模型训练知识（截至 2026-06），所有结论未经核实。\n")
        t2 = t2.replace("[S1] [S2] [S3] [S4] [S5]", "")  # offline: citation minimum does not apply
        rc, out = run("research", t2)
        self.assertEqual(rc, 0, out)
        rc, out = run("research", t2.replace("mode: offline", "mode: online").replace("[S7]", "[S7] [S3] [S4] [S5]"))
        self.assertTrue(any("却保留了“未联网”说明" in w for w in out["warnings"]), out)

    def test_template_sections(self):
        rc, out = run("research", read(RES_TPL))
        self.assertFalse([x for x in out["errors"] if "缺少二级标题" in x], out["errors"])

    def test_bad_args(self):
        r = subprocess.run([sys.executable, SCRIPT, "prd", "/nonexistent.md"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        r = subprocess.run([sys.executable, SCRIPT, "design", PRD_TPL], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


ARCH_TPL = os.path.join(ROOT, "skills", "hq-arch", "template-architecture.md")
DETAILED_TPL = os.path.join(ROOT, "skills", "hq-arch", "template-detailed.md")
STYLE = """  classDef person fill:#eef2ff,stroke:#4f46e5
  classDef ours fill:#e0f2fe,stroke:#0369a1
"""
FLOW = "```mermaid\nflowchart LR\n  user([\"用户\"]):::person\n  web[\"Web 前端\"]:::ours\n  api[\"API\"]:::ours\n  db[(\"库\")]\n  user -->|\"使用 HTTPS\"| web\n  web -->|\"调用\"| api\n  api -->|\"读写\"| db\n" + STYLE + "```\n"

ARCH = """---
hq_stage: arch
version: 1
based_on: [prd@2]
status: draft
updated: 2026-11-26
---

# 记账 架构设计

## 1. 概述与约束
- 目标：支撑首版。
## 2. 系统上下文
""" + FLOW + """
## 3. 容器视图
""" + FLOW + """
## 4. 模块

### M-01 账号

- 职责：注册登录
- 所在容器：API
- 依赖：邮件服务
- 关联需求：F-001、NFR-002

### M-02 记账

- 职责：账目增删改查
- 依赖：M-01
- 关联需求：F-002、NFR-001、NFR-003

## 5. 数据架构
```mermaid
erDiagram
  USER ||--o{ ENTRY : owns
```
## 6. 关键流程
```mermaid
sequenceDiagram
  用户->>API: 登录
```
## 7. 部署与环境
""" + FLOW + """
## 8. 非功能设计
略。
## 9. 需求映射

| 需求 | 模块 | 说明 |
|---|---|---|
| F-001 | M-01 | |
| F-002 | M-02 | |
| NFR-001 | M-02 | |
| NFR-002 | M-01 | |
| NFR-003 | M-01, M-02 | |

## 10. 技术选型

| 领域 | 选择 | 备选 | 理由 | ADR |
|---|---|---|---|---|
| 数据库 | PostgreSQL | MySQL | 熟悉 | ADR-0001 |

## 11. 风险与待验证
无。
## 12. 假设与待确认
"""

ADR = """# ADR-0001：数据库用 PostgreSQL

- 状态：已采纳
- 日期：2026-11-26

## 背景
需要关系型数据库。
## 选项
1. **PostgreSQL**：功能全
2. **MySQL**：常见
## 决定
PostgreSQL。
## 后果
要会运维 PG。
"""

DETAILED = """---
hq_stage: arch-detailed
version: 1
based_on: [architecture@1]
status: draft
updated: 2026-11-26
---
# 详细设计
## 1. 目录结构与代码约定
略
## 2. 模块详细设计
### M-01 账号
略
### M-02 记账
略
## 3. 接口

| 方法 | 路径或名称 | 请求 | 响应 | 错误 | 权限 | 关联需求 |
|---|---|---|---|---|---|---|
| POST | /api/v1/login | | | | | F-001 |

## 4. 数据模型
## 5. 安全
## 6. 可观测
## 7. 测试策略
## 8. 配置与环境变量
"""


def run_arch(arch=ARCH, adrs=None, detailed=None, prd=None):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "architecture.md")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(arch)
        os.mkdir(os.path.join(d, "adr"))
        for name, text in (adrs if adrs is not None else {"0001-db.md": ADR}).items():
            with open(os.path.join(d, "adr", name), "w", encoding="utf-8") as fh:
                fh.write(text)
        args = []
        for flag, text in (("--detailed", detailed), ("--prd", prd)):
            if text is not None:
                q = os.path.join(d, flag[2:] + ".md")
                with open(q, "w", encoding="utf-8") as fh:
                    fh.write(text)
                args += [flag, q]
        r = subprocess.run([sys.executable, SCRIPT, "arch", p, "--format", "json", *args], capture_output=True, text=True)
        return r.returncode, json.loads(r.stdout) if r.stdout.strip().startswith("{") else r.stderr


class ArchCheckTest(unittest.TestCase):
    def errs(self, **kw):
        rc, out = run_arch(**kw)
        self.assertEqual(rc, 1, out)
        return "\n".join(out["errors"])

    def test_valid_with_detailed_and_prd(self):
        rc, out = run_arch(detailed=DETAILED, prd=PRD)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["warnings"], [])
        self.assertEqual((out["summary"]["modules"], out["summary"]["adrs"], out["summary"]["diagrams"]), (2, 1, 5))

    def test_missing_diagram(self):
        e = self.errs(arch=ARCH.replace("```mermaid\nsequenceDiagram\n  用户->>API: 登录\n```", "略"))
        self.assertIn("关键流程: 缺少 Mermaid 图", e)
        e = self.errs(arch=ARCH.replace("  USER ||--o{ ENTRY : owns\n", ""))
        self.assertIn("erDiagram 图是空的", e)

    def test_module_fields_and_mapping(self):
        e = self.errs(arch=ARCH.replace("- 职责：注册登录\n", "").replace("| F-002 | M-02 |", "| F-002 | M-09 |"))
        self.assertIn("M-01: 缺“职责”", e)
        self.assertIn("F-002 对应的 M-09 不存在", e)

    def test_prd_coverage(self):
        e = self.errs(arch=ARCH.replace("| NFR-001 | M-02 | |\n", "").replace("| F-001 | M-01 | |\n", ""), prd=PRD)
        self.assertIn("NFR-001（P0）没有落到任何模块", e)
        self.assertIn("F-001（P0）没有落到任何模块", e)
        rc, out = run_arch(arch=ARCH.replace("| F-002 | M-02 | |\n", ""), prd=PRD)  # F-002 is P1
        self.assertEqual(rc, 0)
        self.assertTrue(any("F-002（P1）" in w for w in out["warnings"]))
        e = self.errs(arch=ARCH.replace("F-002、NFR-001", "F-009、NFR-001"), prd=PRD)
        self.assertIn("关联需求 F-009 在需求文档里不存在", e)

    def test_adr(self):
        e = self.errs(adrs={})
        self.assertIn("引用了 ADR-0001", e)
        bad = ADR.replace("- 状态：已采纳", "- 状态：考虑中").replace("2. **MySQL**：常见\n", "").replace("## 后果\n要会运维 PG。\n", "")
        e = self.errs(adrs={"0001-db.md": bad})
        self.assertIn("状态必须是", e)
        self.assertIn("选项至少写 2 个", e)
        self.assertIn("缺少二级标题“后果”", e)

    def test_detailed_modules(self):
        e = self.errs(detailed=DETAILED.replace("### M-02 记账", "### M-03 报表"))
        self.assertIn("缺少 M-02 的详细设计", e)
        self.assertIn("M-03 在架构设计里不存在", e)

    def test_diagram_warnings(self):
        many = "```mermaid\nflowchart LR\n" + "\n".join("  n%d[\"节点%d\"] --> n%d[\"节点%d\"]" % (i, i, i + 1, i + 1) for i in range(22)) + "\n```\n"
        rc, out = run_arch(arch=ARCH.replace("## 8. 非功能设计\n", "## 8. 非功能设计\n" + many))
        self.assertEqual(rc, 0)
        w = "\n".join(out["warnings"])
        self.assertIn("个节点（>20）", w)
        self.assertIn("没有用统一配色", w)
        self.assertIn("写了标签", w)

    def test_flow_stats_ignores_labels_and_subgraphs(self):
        nodes, edges, labeled = dc.flow_stats('flowchart LR\n  subgraph sys["系统(核心)"]\n  a["Web(前端)"] -->|"调用"| b[(库)]\n  end\n  b -.-> c("外部")\n')
        self.assertEqual(nodes, {"a", "b", "c"})
        self.assertEqual((edges, labeled), (2, 1))

    def test_templates_have_required_sections(self):
        rc, out = run_arch(arch=read(ARCH_TPL), detailed=read(DETAILED_TPL))
        self.assertFalse([x for x in out["errors"] if "缺少二级标题" in x], out["errors"])

    def test_style_guide_example_is_clean(self):
        style = read(os.path.join(ROOT, "skills", "hq-arch", "diagram-style.md"))
        block = dc.MERMAID_RE.findall(style)[0]
        nodes, edges, labeled = dc.flow_stats(block)
        self.assertLessEqual(len(nodes), dc.MAX_NODES)
        self.assertEqual(edges, labeled)
        self.assertIn("classDef", block)


LAUNCH_TPL = os.path.join(ROOT, "skills", "hq-launch", "template-checklist.md")


def launch_doc(results=None, verdict="可以上线", blockers="", confirm="", paid="yes", release="R1"):
    """Fill the template: every row 通过 with evidence unless results overrides (id -> (结果, 严重程度, 证据, 下一步)).
    paid / release set the scope in the front matter (paid=None drops the line)."""
    results = results or {}
    t = read(LAUNCH_TPL).replace("updated: YYYY-MM-DD", "updated: 2026-11-26")
    t = re.sub(r"(?m)^paid:[^\n]*\n", "paid: %s\n" % paid if paid is not None else "", t)
    t = re.sub(r"(?m)^release:[^\n]*\n", "release: %s\n" % release, t)
    t = t.replace("结论：暂不上线", "结论：" + verdict)
    t = t.replace("## 2. 阻塞问题\n", "## 2. 阻塞问题\n" + blockers + "\n").replace("## 3. 需要你确认\n", "## 3. 需要你确认\n" + confirm + "\n")
    out = []
    for line in t.splitlines():
        m = re.match(r"^\| (L-\d{2}) \| (.+?) \| \| \| \| \|$", line)
        if m:
            res, sev, ev, nxt = results.get(m.group(1), ("通过", "", "npm test 全部通过", ""))
            line = "| %s | %s | %s | %s | %s | %s |" % (m.group(1), m.group(2), res, sev, ev, nxt)
        out.append(line)
    return "\n".join(out) + "\n"


# 上线检查对照用的计划清单：R1 有两个任务实现 P0 需求 F-001，R2 一个任务实现 F-002
LAUNCH_BACKLOG = {
    "schema": "hq-backlog/1", "project": "demo", "updated": "2026-11-26", "based_on": {},
    "requirements": [{"id": "F-001", "title": "login", "priority": "P0", "release": "R1"},
                     {"id": "F-002", "title": "entry", "priority": "P1", "release": "R2"}],
    "releases": [{"id": "R1", "name": "MVP", "goal": "g", "exit_criteria": ["x"]},
                 {"id": "R2", "name": "v1.1", "goal": "g", "exit_criteria": ["x"]}],
    "tasks": [{"id": "B-001", "release": "R1", "requirements": ["F-001"], "status": "todo"},
              {"id": "B-002", "release": "R1", "requirements": ["F-001"], "status": "todo"},
              {"id": "B-003", "release": "R2", "requirements": ["F-002"], "status": "todo"}],
}


def veto_rows(res, sev):
    """CX-01 的两项事实：P0 支付功能没做完（L-02）、支付没接入（L-42），只换结果和严重程度的填法。"""
    return {"L-02": (res, sev, "P0 支付功能未实现", "补接支付"), "L-42": (res, sev, "本版支付未接入", "补接支付")}


class LaunchCheckTest(unittest.TestCase):
    def run_launch(self, text, backlog=None, prd=None):
        """backlog: dict (written as JSON) or str (written as is); prd: text."""
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "checklist.md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(text)
            args = [sys.executable, SCRIPT, "launch", p, "--format", "json"]
            for flag, name, content in (("--backlog", "backlog.json", backlog), ("--prd", "prd.md", prd)):
                if content is None:
                    continue
                q = os.path.join(d, name)
                with open(q, "w", encoding="utf-8") as fh:
                    fh.write(content if isinstance(content, str) else json.dumps(content, ensure_ascii=False))
                args += [flag, q]
            r = subprocess.run(args, capture_output=True, text=True)
            return r.returncode, json.loads(r.stdout) if r.stdout.strip().startswith("{") else None

    def test_template_has_46_standard_items(self):
        ids = re.findall(r"^\| (L-\d{2}) \|", read(LAUNCH_TPL), re.M)
        self.assertEqual(ids, ["L-%02d" % i for i in range(1, dc.LAUNCH_CHECK_COUNT + 1)])

    def test_all_pass(self):
        rc, out = self.run_launch(launch_doc())
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["summary"]["expected_verdict"], "可以上线")
        self.assertTrue(any("全部是“通过”" in w for w in out["warnings"]))

    def test_blocker_forces_no_go(self):
        r = {"L-12": ("不通过", "blocker", "git grep 发现 AWS 密钥（src/config.ts:3）", "删除并轮换密钥")}
        rc, out = self.run_launch(launch_doc(r, verdict="有条件上线", blockers="- L-12 仓库里有密钥"))
        self.assertEqual(rc, 1)
        self.assertIn("最多是“暂不上线”", "\n".join(out["errors"]))
        rc, out = self.run_launch(launch_doc(r, verdict="暂不上线", blockers="- L-12 仓库里有密钥"))
        self.assertEqual(rc, 0, out)
        rc, out = self.run_launch(launch_doc(r, verdict="暂不上线"))
        self.assertIn("阻塞问题: 没有列出 L-12", "\n".join(out["errors"]))

    def test_conditional(self):
        r = {"L-22": ("待人工确认", "blocker", "", "到备案系统确认 ICP 备案号"),
             "L-09": ("不通过", "major", "首屏 3.4 秒", "压缩图片")}
        rc, out = self.run_launch(launch_doc(r, verdict="可以上线", confirm="- L-22 ICP 备案"))
        self.assertIn("最多是“有条件上线”", "\n".join(out["errors"]))
        rc, out = self.run_launch(launch_doc(r, verdict="有条件上线", confirm="- L-22 ICP 备案"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["summary"]["to_confirm"], 1)
        rc, out = self.run_launch(launch_doc(r, verdict="有条件上线"))
        self.assertIn("需要你确认: 没有列出 L-22", "\n".join(out["errors"]))

    def test_row_rules(self):
        r = {"L-01": ("通过", "", "", ""), "L-26": ("不适用", "", "", ""), "L-30": ("不通过", "", "没有告警", ""),
             "L-31": ("好", "", "x", "")}
        e = "\n".join(self.run_launch(launch_doc(r, verdict="暂不上线"))[1]["errors"])
        self.assertIn("L-01: “通过”要在证据栏写怎么确认的", e)
        self.assertIn("L-26: “不适用”要在证据栏写原因", e)
        self.assertIn("L-30: “不通过”要写严重程度", e)
        self.assertIn("L-30: “不通过”要写下一步", e)
        self.assertIn("L-31: 结果必须是", e)

    def test_missing_rows_and_verdict(self):
        t = launch_doc().replace("结论：可以上线", "结论：差不多").replace("| L-46 |", "| L-99 |")
        e = "\n".join(self.run_launch(t)[1]["errors"])
        self.assertIn("缺少标准项 L-46", e)
        self.assertIn("要写“结论：", e)

    # ---- E3：否决项不跟着自报的严重程度和结果走（CX-01） ----

    def test_veto_failure_cannot_be_downgraded(self):
        # P0 没做完（L-02）、支付没接入（L-42）“不通过”却标 minor：原来 0 错误、结论“可以上线”
        rc, out = self.run_launch(launch_doc(veto_rows("不通过", "minor")))
        self.assertEqual(rc, 1, out)
        self.assertEqual((out["summary"]["expected_verdict"], out["summary"]["blockers"]), ("暂不上线", ["L-02", "L-42"]))
        e = "\n".join(out["errors"])
        self.assertIn("L-02: 否决项（P0 需求没做完）“不通过”的严重程度只能是 blocker，现在是 minor", e)
        self.assertIn("L-42: 否决项（收费流程不通）“不通过”的严重程度只能是 blocker，现在是 minor", e)
        self.assertIn("结论: 写的是“可以上线”，但按规则最多是“暂不上线”（L-02、L-42）", e)
        self.assertIn("阻塞问题: 没有列出 L-02、L-42", e)
        # 不写严重程度也按 blocker 算
        rc, out = self.run_launch(launch_doc(veto_rows("不通过", "")))
        self.assertEqual((rc, out["summary"]["expected_verdict"]), (1, "暂不上线"))
        # 如实写 blocker、列进阻塞问题、结论“暂不上线”才没有错误
        rc, out = self.run_launch(launch_doc(veto_rows("不通过", "blocker"), verdict="暂不上线", blockers="- L-02、L-42 支付缺失"))
        self.assertEqual(rc, 0, out)

    def test_veto_item_pending_is_at_most_conditional(self):
        # 同样的事实改填“待人工确认 + major”：原来 0 错误、“可以上线”
        rc, out = self.run_launch(launch_doc(veto_rows("待人工确认", "major"), confirm="- L-02 L-42"))
        self.assertEqual(rc, 1, out)
        self.assertEqual(out["summary"]["expected_verdict"], "有条件上线")
        e = "\n".join(out["errors"])
        self.assertIn("L-42: 否决项（收费流程不通）“待人工确认”的严重程度只能是 blocker，现在是 major", e)
        self.assertIn("结论: 写的是“可以上线”，但按规则最多是“有条件上线”", e)
        rc, out = self.run_launch(launch_doc(veto_rows("待人工确认", "blocker"), verdict="有条件上线", confirm="- L-02 L-42"))
        self.assertEqual(rc, 0, out)

    def test_applicable_veto_item_cannot_be_not_applicable(self):
        # 同样的事实改填“不适用”：原来 0 错误、“可以上线”
        rc, out = self.run_launch(launch_doc(veto_rows("不适用", "")))
        self.assertEqual(rc, 1, out)
        e = "\n".join(out["errors"])
        self.assertIn("L-02: 否决项（P0 需求没做完）在本版本适用，不能写“不适用”", e)
        self.assertIn("L-42: 否决项（收费流程不通）在本版本适用，不能写“不适用”", e)
        self.assertEqual(out["summary"]["expected_verdict"], "有条件上线")  # 没核实的否决项，最多有条件
        rc, out = self.run_launch(launch_doc(veto_rows("不适用", ""), verdict="有条件上线"))
        self.assertEqual(rc, 1, out)  # 行本身的错误还在，改结论绕不过去

    def test_free_release_may_skip_payment_veto(self):
        # 免费有据可免：元数据 paid: no，L-42 写“不适用”和依据
        r = {"L-42": ("不适用", "", "本版不收费：需求文档第 6 节写明首版免费", "")}
        rc, out = self.run_launch(launch_doc(r, paid="no"))
        self.assertEqual(rc, 0, out)
        self.assertEqual((out["summary"]["expected_verdict"], out["summary"]["paid"]), ("可以上线", "no"))
        # 不收费时 L-42 写了“不通过”，按它自己写的严重程度算，不强制 blocker
        r = {"L-42": ("不通过", "minor", "定价页有错别字", "改掉")}
        rc, out = self.run_launch(launch_doc(r, paid="no"))
        self.assertEqual((rc, out["summary"]["expected_verdict"]), (0, "可以上线"))
        # P0 没做完这一项不管收不收费都适用
        rc, out = self.run_launch(launch_doc({"L-02": ("不适用", "", "没有 P0", "")}, paid="no"))
        self.assertEqual(rc, 1, out)

    def test_paid_scope_must_be_declared(self):
        for bad in (None, "maybe"):
            rc, out = self.run_launch(launch_doc(paid=bad))
            self.assertEqual(rc, 1, out)
            self.assertIn("元数据: paid 必须是 yes 或 no", "\n".join(out["errors"]))
        # 旧版本生成的检查表没有 paid 这一行：报错里说清在哪补、补什么、取哪一步的结论
        rc, out = self.run_launch(launch_doc(paid=None))
        msg = [e for e in out["errors"] if e.startswith("元数据: paid")]
        self.assertEqual(len(msg), 1, out)
        for part in ("没有 paid", "两行 `---` 之间", "`paid: yes`", "`paid: no`", "c1"):
            self.assertIn(part, msg[0])
        # 写了但取值不对：只说取值不合法，不提“没有这一行”
        rc, out = self.run_launch(launch_doc(paid="maybe"))
        msg = [e for e in out["errors"] if e.startswith("元数据: paid")]
        self.assertNotIn("没有 paid", msg[0])
        # 没声明范围时按收费处理：L-42 不能靠“不适用”跳过
        rc, out = self.run_launch(launch_doc({"L-42": ("不适用", "", "不收费", "")}, paid=None))
        self.assertIn("L-42: 否决项（收费流程不通）在本版本适用，不能写“不适用”", "\n".join(out["errors"]))

    def test_template_declares_scope(self):
        meta, _, ok = dc.split_frontmatter(read(LAUNCH_TPL))
        self.assertTrue(ok)
        self.assertEqual((meta.get("paid"), meta.get("release")), ("yes", "R1"))  # 默认按收费（保守）

    def test_legal_text_pending_counts_as_blocker(self):
        # 第 3 节：法律文本只有草稿时记“待人工确认 + blocker”；原来标成 major 就能“可以上线”
        r = {"L-18": ("待人工确认", "major", "隐私政策只有草稿，未经律师审核", "找律师审核")}
        rc, out = self.run_launch(launch_doc(r, confirm="- L-18 隐私政策"))
        self.assertEqual(rc, 1, out)
        self.assertEqual(out["summary"]["expected_verdict"], "有条件上线")
        self.assertIn("L-18: 法律文本“待人工确认”的严重程度只能是 blocker，现在是 major", "\n".join(out["errors"]))
        r["L-18"] = ("待人工确认", "blocker") + r["L-18"][2:]
        rc, out = self.run_launch(launch_doc(r, verdict="有条件上线", confirm="- L-18 隐私政策"))
        self.assertEqual(rc, 0, out)
        # 付费条款（L-43）只在收费时算
        r = {"L-43": ("待人工确认", "minor", "退款政策只有草稿", "找律师审核"), "L-42": ("不适用", "", "本版不收费", "")}
        rc, out = self.run_launch(launch_doc(r, paid="no", confirm="- L-43 退款政策"))
        self.assertEqual((rc, out["summary"]["expected_verdict"]), (0, "可以上线"))
        rc, out = self.run_launch(launch_doc({"L-43": r["L-43"]}, paid="yes", confirm="- L-43 退款政策"))
        self.assertEqual((rc, out["summary"]["expected_verdict"]), (1, "有条件上线"))

    # ---- E3：对照计划清单和需求文档（D-14） ----

    def test_backlog_cross_check(self):
        # L-01、L-02 写“通过”，清单里本版本的任务全是 todo：原来查不出，也没有 --backlog 参数
        bl = copy.deepcopy(LAUNCH_BACKLOG)
        rc, out = self.run_launch(launch_doc(), backlog=bl)
        self.assertEqual(rc, 1, out)
        e = "\n".join(out["errors"])
        self.assertIn("L-01: 写的是“通过”，但清单里 R1 还有 2 个任务没完成（B-001 todo、B-002 todo）", e)
        self.assertIn("L-02: 写的是“通过”，但清单里 R1 及以前的 P0 需求没做完：F-001（B-001 todo、B-002 todo）", e)
        self.assertEqual((out["summary"]["expected_verdict"], out["summary"]["blockers"]), ("暂不上线", ["L-02"]))
        # 改填“待人工确认”也绕不过清单里的事实
        r = {"L-01": ("待人工确认", "major", "没核对", "核对清单"), "L-02": ("待人工确认", "blocker", "没核对", "核对清单")}
        rc, out = self.run_launch(launch_doc(r, verdict="有条件上线", confirm="- L-01 L-02"), backlog=bl)
        self.assertEqual(rc, 1, out)
        self.assertIn("L-02: 写的是“待人工确认”，但清单里 R1 及以前的 P0 需求没做完", "\n".join(out["errors"]))
        self.assertEqual(out["summary"]["expected_verdict"], "暂不上线")
        # 本版本的任务都 done 之后通过；后面版本（R2）的任务不算
        for t in bl["tasks"][:2]:
            t["status"] = "done"
        rc, out = self.run_launch(launch_doc(), backlog=bl)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["summary"]["backlog_checked"])
        # 检查 R2 时，R2 的任务没完成（只挡 L-01；F-002 是 P1，不挡 L-02）
        rc, out = self.run_launch(launch_doc(release="R2"), backlog=bl)
        e = "\n".join(out["errors"])
        self.assertIn("L-01: 写的是“通过”，但清单里 R2 还有 1 个任务没完成（B-003 todo）", e)
        self.assertNotIn("L-02", e)

    def test_backlog_cross_check_p0_cases(self):
        done = copy.deepcopy(LAUNCH_BACKLOG)
        for t in done["tasks"][:2]:
            t["status"] = "done"
        # P0 没有任何任务，也没有已实现的证据
        bl = copy.deepcopy(done)
        bl["requirements"].append({"id": "NFR-001", "title": "fast", "priority": "P0", "release": "R1"})
        rc, out = self.run_launch(launch_doc(), backlog=bl)
        self.assertIn("L-02: 写的是“通过”，但清单里 R1 及以前的 P0 需求没做完：NFR-001（没有任务）", "\n".join(out["errors"]))
        # 有已实现的证据就不要求任务
        bl["requirements"][-1]["implemented"] = "tests/perf/first_paint.spec.ts，v1.0 已上线"
        rc, out = self.run_launch(launch_doc(), backlog=bl)
        self.assertEqual(rc, 0, out)
        # 暂缓（hold）的任务：实现 P0 的算没做完；取消（dropped）的不算
        bl = copy.deepcopy(done)
        bl["tasks"].append({"id": "B-004", "release": "R1", "requirements": ["F-001"], "status": "hold", "hold_reason": "等客户"})
        bl["tasks"].append({"id": "B-005", "release": "R1", "requirements": ["F-001"], "status": "dropped"})
        rc, out = self.run_launch(launch_doc(), backlog=bl)
        e = "\n".join(out["errors"])
        self.assertIn("L-02: 写的是“通过”，但清单里 R1 及以前的 P0 需求没做完：F-001（B-004 hold）", e)
        self.assertNotIn("B-005", e)
        # 需求文档里是 P0、清单里却写成 P2 且不排版本（release: null）：同样算没做完
        bl = copy.deepcopy(done)
        bl["requirements"] += [{"id": "NFR-00%d" % i, "title": "nfr", "priority": "P2", "release": None} for i in (1, 2, 3)]
        rc, out = self.run_launch(launch_doc(), backlog=bl, prd=PRD)
        self.assertIn("L-02: 写的是“通过”，但清单里 R1 及以前的 P0 需求没做完：NFR-001（没有排版本）", "\n".join(out["errors"]))
        self.assertEqual(out["summary"]["blockers"], ["L-02"])
        # L-01 写“不适用”，可清单里本版本明明有任务
        rc, out = self.run_launch(launch_doc({"L-01": ("不适用", "", "没有计划清单", "")}), backlog=done)
        self.assertIn("L-01: 写的是“不适用”，但清单里 R1 有 2 个任务", "\n".join(out["errors"]))
        # 元数据里的版本不在清单里：对照不了，要说出来
        rc, out = self.run_launch(launch_doc(release="R9"), backlog=done)
        self.assertEqual(rc, 1, out)
        self.assertIn("对照: 元数据 release R9 不在清单的版本里（R1、R2）", "\n".join(out["errors"]))

    def test_cross_check_not_run_is_stated(self):
        # 没给清单和需求文档：不能显示成对过了
        rc, out = self.run_launch(launch_doc())
        self.assertEqual(rc, 0, out)
        self.assertFalse(out["summary"]["backlog_checked"])
        self.assertFalse(out["summary"]["prd_checked"])
        self.assertTrue(any("没有给 --backlog" in w for w in out["warnings"]), out["warnings"])
        self.assertTrue(any("没有给 --prd" in w for w in out["warnings"]), out["warnings"])
        # 清单读不了、不是 JSON：参数错误
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "c.md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(launch_doc())
            r = subprocess.run([sys.executable, SCRIPT, "launch", p, "--backlog", os.path.join(d, "nope.json")], capture_output=True, text=True)
            self.assertEqual(r.returncode, 2)
        rc, out = self.run_launch(launch_doc(), backlog="{not json")
        self.assertEqual(rc, 2)

    def test_prd_cross_check(self):
        done = copy.deepcopy(LAUNCH_BACKLOG)
        for t in done["tasks"][:2]:
            t["status"] = "done"
        # 需求文档里的 P0（NFR-001..003）不在清单里：L-02 的“通过”没有依据
        rc, out = self.run_launch(launch_doc(), backlog=done, prd=PRD)
        self.assertEqual(rc, 1, out)
        self.assertIn("L-02: 写的是“通过”，但需求文档里的 P0 需求不在清单里：NFR-001、NFR-002、NFR-003", "\n".join(out["errors"]))
        full = copy.deepcopy(done)
        full["requirements"] += [{"id": "NFR-00%d" % i, "title": "nfr", "priority": "P0", "release": "R1"} for i in (1, 2, 3)]
        full["tasks"][0]["requirements"] = ["F-001", "NFR-001", "NFR-002", "NFR-003"]
        rc, out = self.run_launch(launch_doc(), backlog=full, prd=PRD)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["summary"]["prd_checked"])
        # 需求文档里标了“已废弃”的 P0 不再要求进清单
        dead = PRD.replace("### NFR-001 首屏速度", "### NFR-001 首屏速度（已废弃）").replace("### NFR-002 数据安全", "### NFR-002 数据安全（已废弃）")
        rc, out = self.run_launch(launch_doc(), backlog=done, prd=dead)
        self.assertIn("但需求文档里的 P0 需求不在清单里：NFR-003；", "\n".join(out["errors"]))
        # paid: no 要和需求文档对得上：需求文档“支付与退款”写了包含、对应需求又在本版本范围内
        paid_prd = PRD.replace("| 支付与退款 | 不做：首版不需要 |  |", "| 支付与退款 | 包含 | F-001 |")
        self.assertNotEqual(paid_prd, PRD)
        free = {"L-42": ("不适用", "", "本版不收费", "")}
        rc, out = self.run_launch(launch_doc(free, paid="no"), backlog=full, prd=paid_prd)
        self.assertEqual(rc, 1, out)
        self.assertIn("元数据: paid: no，但需求文档“上线必需项核对”里“支付与退款”是“包含”（F-001）", "\n".join(out["errors"]))
        # 支付对应的需求排在后面的版本：这一版确实不收费
        later = paid_prd.replace("| 支付与退款 | 包含 | F-001 |", "| 支付与退款 | 包含 | F-002 |")
        rc, out = self.run_launch(launch_doc(free, paid="no"), backlog=full, prd=later)
        self.assertEqual(rc, 0, out)
        # 没有清单可查版本时，对不上就拦
        rc, out = self.run_launch(launch_doc(free, paid="no"), prd=later)
        self.assertEqual(rc, 1, out)

    def test_recheck_first_lists_contradictions(self):
        # c9 抽查先看这些：否决项写了“不适用”或“待人工确认”、“不通过”却标 minor、证据和结果对不上
        r = {"L-42": ("不适用", "", "本版不收费", ""), "L-09": ("不通过", "minor", "首屏 3.4 秒", "压缩图片"),
             "L-29": ("通过", "", "备份未开启，下个版本补", ""), "L-23": ("不适用", "", "网站，不上应用商店", ""),
             "L-02": ("待人工确认", "blocker", "没有需求文档", "请确认 P0 都已实现"),
             "L-30": ("待人工确认", "major", "告警未配置", "配置告警"), "L-31": ("待人工确认", "major", "证书在客户账号下", "请客户截图")}
        rc, out = self.run_launch(launch_doc(r, verdict="有条件上线", paid="no", confirm="- L-02、L-30、L-31"))
        self.assertEqual(rc, 0, out)
        # L-30 的证据说的是没做（不是没法核实），也先看；L-31 是正常的待确认，L-23 是正常的不适用，都不列
        self.assertEqual(out["summary"]["recheck_first"], ["L-02", "L-09", "L-29", "L-30", "L-42"])


if __name__ == "__main__":
    unittest.main()
