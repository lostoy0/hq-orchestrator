"""stage-status.py：没有正文不算完成、格式只看主产物、过期按内容指纹、评审报告要存在、
输出带错误内容并能按阶段卡退出码（E5）。

反例来自 2026-12-15 交叉评审：D-01、D-09、D-24（子代理 D），AG-13，CX-08（= D-13），CX-D4。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_doc_check as td  # noqa: E402
from test_stage_status import SCRIPT, Project, write, ss, foreign_repo  # noqa: E402

DESIGN_TPL = os.path.join(td.ROOT, "skills", "hq-design", "template-design-system.md")


def artifact(st, stage, key):
    return next(a for a in st[stage]["artifacts"] if a["key"] == key)


def record(p, *stages):
    for s in stages:
        rc, _, e = ss("--docs", p.docs, "--record-inputs", s)
        assert rc == 0, e


class NoBodyIsNotDoneTest(unittest.TestCase):
    """D-01：设计规范、页面说明、版本计划是 0 字节或原样模板，不能判“已完成”。"""

    def test_zero_byte_docs(self):
        with Project() as p:
            for rel in ("design/design-system.md", "design/screens.md", "plan/roadmap.md"):
                write(p.path(rel), "")
            st, todo = p.status()
            self.assertEqual(st["design"]["state"], "needs_work")
            self.assertEqual(st["plan"]["state"], "needs_work")
            for stage, key in (("design", "design-system"), ("design", "screens"), ("plan", "roadmap")):
                a = artifact(st, stage, key)
                self.assertGreaterEqual(a["errors"], 1, a)
                self.assertTrue(any("没有正文" in x for x in a["error_list"]), a["error_list"])

    def test_template_copy(self):
        with Project() as p:
            shutil.copy(DESIGN_TPL, p.path("design/design-system.md"))
            st, _ = p.status()
            self.assertEqual(st["design"]["state"], "needs_work")
            msgs = "\n".join(artifact(st, "design", "design-system")["error_list"])
            self.assertIn("<产品名>", msgs)

    def test_empty_section(self):
        with Project() as p:
            p.edit("design/design-system.md", "## 2. 细节\n", "## 2. 组件\n<!-- 每个组件：用途、变体 -->\n\n## 3. 细节\n")
            st, _ = p.status()
            self.assertEqual(st["design"]["state"], "needs_work")
            self.assertIn("组件", "\n".join(artifact(st, "design", "design-system")["error_list"]))


class MainArtifactFormatTest(unittest.TestCase):
    """AG-13：带 ADR 的 hq 格式架构不能因为 ADR 没有元数据就被判成外来格式。"""

    def test_adr_does_not_make_arch_foreign(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".git"))
            write(os.path.join(tmp, "docs", "tech", "architecture.md"), td.ARCH)
            write(os.path.join(tmp, "docs", "tech", "detailed-design.md"), td.DETAILED)
            write(os.path.join(tmp, "docs", "tech", "adr", "0001-db.md"), td.ADR)
            rc, out, e = ss("--discover", "--root", tmp)
            self.assertEqual(rc, 0, e)
            self.assertEqual(json.loads(out)["stages"]["arch"]["format"], "hq")
            # 主文档本身没有元数据：照旧是外来格式
            write(os.path.join(tmp, "docs", "tech", "architecture.md"), "# 架构\n")
            rc, out, e = ss("--discover", "--root", tmp)
            self.assertEqual(json.loads(out)["stages"]["arch"]["format"], "foreign")


class FingerprintStalenessTest(unittest.TestCase):
    """D-09、CX-08：过期按上游内容指纹判断，不只看自报版本号。"""

    def test_content_change_without_version_bump(self):
        with Project() as p:
            record(p, "prd", "design", "arch", "plan")
            st, todo = p.status()
            self.assertEqual(todo, [], {k: v for k, v in st.items() if v["state"] != "ok"})
            p.edit("product/prd.md", "首版只做记账。", "首版只做语音记账。")  # version 还是 2
            st, todo = p.status()
            self.assertEqual(todo, ["design", "arch", "plan"])
            self.assertEqual({st[s]["state"] for s in todo}, {"stale"})
            self.assertTrue(any("prd" in x and "改过" in x for x in artifact(st, "plan", "backlog")["stale"]), st["plan"])
            record(p, "design", "arch", "plan")  # 对齐后重新记下
            self.assertEqual(p.status()[1], [])

    def test_uncomparable_based_on(self):
        # based_on 写提交号、[]、没写、自由文本、{}：没记录过指纹时无法判断，不能当成最新
        with Project() as p:
            p.edit("tech/architecture.md", "based_on: [prd@2]", "based_on: [prd@a1b2c3d]")
            p.edit("design/design-system.md", "based_on: [prd@2]", "based_on: []")
            p.edit("design/screens.md", "based_on: [prd@2]\n", "")
            p.edit("plan/roadmap.md", "based_on: [prd@2]", "based_on: [需求文档 v2]")
            bl = json.loads(td.read(p.path("plan/backlog.json")))
            bl["based_on"] = {}
            write(p.path("plan/backlog.json"), json.dumps(bl, ensure_ascii=False))
            st, todo = p.status()
            self.assertEqual(todo, ["design", "arch", "plan"])
            self.assertEqual({st[s]["state"] for s in todo}, {"stale"})
            self.assertTrue(any("无法判断" in x for a in st["arch"]["artifacts"] for x in a["stale"]), st["arch"])
            record(p, "design", "arch", "plan")
            self.assertEqual(p.status()[1], [])

    def test_version_rollback(self):
        with Project() as p:
            p.edit("product/prd.md", "version: 2", "version: 1")
            st, todo = p.status()
            self.assertEqual(todo, ["design", "arch", "plan"])

    def test_prd_hq_alias(self):
        with Project() as p:
            os.rename(p.path("product/prd.md"), p.path("product/prd-hq.md"))
            p.edit("plan/roadmap.md", "based_on: [prd@2]", "based_on: [prd-hq@2]")
            bl = json.loads(td.read(p.path("plan/backlog.json")))
            bl["based_on"] = {"prd": "docs/product/prd-hq.md@2"}
            write(p.path("plan/backlog.json"), json.dumps(bl, ensure_ascii=False))
            self.assertEqual(p.status()[1], [])
            p.edit("product/prd-hq.md", "version: 2", "version: 3")
            st, todo = p.status()
            self.assertEqual(st["plan"]["state"], "stale")
            self.assertIn("prd-hq@2", " ".join(artifact(st, "plan", "backlog")["stale"]))

    def test_foreign_upstream_change(self):
        with Project() as p:
            write(os.path.join(p.tmp, ".git", "HEAD"), "x")
            write(os.path.join(p.tmp, "audit.md"), "# 接管评审\n")
            write(p.path("hq-artifacts.json"), json.dumps({"schema": "hq-artifacts/1", "stages": {
                "prd": {"format": "foreign", "paths": ["docs/product/prd.md"], "frozen": True}}}))
            rc, _, e = ss("--docs", p.docs, "--record-audit", "prd", "--report", os.path.join(p.tmp, "audit.md"), "--blockers", "0")
            self.assertEqual(rc, 0, e)
            record(p, "design", "arch", "plan")
            st, todo = p.status()
            self.assertEqual(todo, [], {k: v["state"] for k, v in st.items()})
            with open(p.path("product/prd.md"), "a", encoding="utf-8") as fh:
                fh.write("\n### F-009 导出账单\n\n- 优先级：P0\n")
            st, todo = p.status()
            self.assertEqual(st["prd"]["state"], "unaudited")
            self.assertEqual({st[s]["state"] for s in ("design", "arch", "plan")}, {"stale"})

    def test_record_inputs_errors(self):
        with Project() as p:
            rc, _, e = ss("--docs", p.docs, "--record-inputs", "nope")
            self.assertEqual(rc, 2)


class SourceFingerprintTest(unittest.TestCase):
    """CX-D4：导入的计划回写状态后，来源指纹不能因为生成的 backlog.json 变了而报过期。"""

    def test_writeback_to_generated_backlog_is_not_a_source_change(self):
        with Project() as p:
            write(os.path.join(p.tmp, ".git", "HEAD"), "x")
            os.remove(p.path("plan/roadmap.md"))
            write(p.path("plan/v1-plan.md"), "# 原计划\n- 任务 A：登录\n")
            write(p.path("hq-artifacts.json"), json.dumps({"schema": "hq-artifacts/1", "stages": {
                "plan": {"format": "hq", "skip": ["roadmap"], "source": "docs/plan"}}}))
            rc, _, e = ss("--docs", p.docs, "--record-source", "plan")
            self.assertEqual(rc, 0, e)
            self.assertEqual(p.status()[0]["plan"]["state"], "ok")
            bl = json.loads(td.read(p.path("plan/backlog.json")))
            bl["tasks"][0]["status"] = "done"
            write(p.path("plan/backlog.json"), json.dumps(bl, ensure_ascii=False))
            self.assertEqual(p.status()[0]["plan"]["state"], "ok")
            write(p.path("plan/v1-plan.md"), "# 原计划\n- 任务 A：登录\n- 任务 B：导出\n")
            st, _ = p.status()
            self.assertEqual(st["plan"]["state"], "stale")


class AuditReportTest(unittest.TestCase):
    """CX-08（= D-13）：不存在的评审报告、负数的问题数不能记成评审结果。"""

    def test_report_must_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = foreign_repo(tmp)
            docs = os.path.join(r, ".opc")
            _, out, _ = ss("--discover", "--root", r)
            write(os.path.join(docs, "hq-artifacts.json"), out)
            rc, _, e = ss("--docs", docs, "--record-audit", "prd", "--report", ".opc/reviews/no-such-review.md", "--blockers", "0")
            self.assertEqual(rc, 2)
            self.assertIn("评审报告", e)
            write(os.path.join(docs, "reviews", "prd-audit.md"), "")
            rc, _, e = ss("--docs", docs, "--record-audit", "prd", "--report", ".opc/reviews/prd-audit.md", "--blockers", "0")
            self.assertEqual(rc, 2, "空的评审报告也不算")
            write(os.path.join(docs, "reviews", "prd-audit.md"), "# 接管评审\n无 blocker\n")
            for bad in (("--blockers", "-3"), ("--blockers", "0", "--majors", "-1")):
                rc, _, e = ss("--docs", docs, "--record-audit", "prd", "--report", ".opc/reviews/prd-audit.md", *bad)
                self.assertEqual(rc, 2, bad)
            rc, _, e = ss("--docs", docs, "--record-audit", "prd", "--report", ".opc/reviews/prd-audit.md", "--blockers", "0")
            self.assertEqual(rc, 0, e)

            def prd_state():
                rc, o, e = ss("--docs", docs, "--format", "json")
                return next(s for s in json.loads(o)["stages"] if s["stage"] == "prd")
            self.assertEqual(prd_state()["state"], "ok")
            os.remove(os.path.join(docs, "reviews", "prd-audit.md"))  # 报告后来被删了：评审不再算数
            st = prd_state()
            self.assertEqual(st["state"], "unaudited")
            self.assertFalse(st["audit_current"])


class OutputAndGateTest(unittest.TestCase):
    """D-24：输出要带错误内容；--require-ok 指定的阶段不合格时退出码 1，默认行为不变。"""

    def test_errors_listed_and_gate(self):
        with Project() as p:
            p.edit("product/prd.md", "- 优先级：P1", "- 优先级：高")
            r = subprocess.run([sys.executable, SCRIPT, "--docs", p.docs, "--format", "json"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            out = json.loads(r.stdout)
            prd = next(s for s in out["stages"] if s["stage"] == "prd")["artifacts"][0]
            self.assertIn("F-002: 优先级必须是 P0/P1/P2", prd["error_list"])
            self.assertIsInstance(prd["warning_list"], list)
            r = subprocess.run([sys.executable, SCRIPT, "--docs", p.docs], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0)
            self.assertIn("F-002: 优先级必须是 P0/P1/P2", r.stdout)

            def gate(*a):
                return subprocess.run([sys.executable, SCRIPT, "--docs", p.docs, *a], capture_output=True, text=True).returncode
            self.assertEqual(gate("--require-ok", "prd"), 1)
            self.assertEqual(gate("--require-ok", "research"), 0)
            self.assertEqual(gate("--require-ok", "research,prd", "--format", "json"), 1)
            self.assertEqual(gate("--require-ok", "all"), 1)
            self.assertEqual(gate("--require-ok", "nope"), 2)


if __name__ == "__main__":
    unittest.main()
