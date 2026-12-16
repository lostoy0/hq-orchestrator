"""stage-status.py：从零到上线的追溯表和冒烟复用（第 2 波 C1；AG-17、CX-28、D-15）。

- 追溯表：每条需求一行，列出页面与流程、模块、任务及状态。P0 行任一列为空报错；下游引用了需求文档里没有的
  编号报错；没有任务提到的模块和页面给警告；外来格式的需求按编号核对并明示“未完全核对”。
- 冒烟复用：版本收口的冒烟沿用项目已有的入口和回滚记录；同一构件、环境和范围的通过结果直接复用，变了才补跑。
  不自动部署。
"""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_stage_status import SCRIPT, Project, write, ss  # noqa: E402
import test_doc_check as td  # noqa: E402


def trace(p, *extra):
    r = subprocess.run([sys.executable, SCRIPT, "--docs", p.docs, "--trace", "--format", "json"] + list(extra),
                       capture_output=True, text=True)
    out = json.loads(r.stdout) if r.stdout.strip().startswith("{") else None
    return r.returncode, out, r.stderr


def rows(out):
    return {r["id"]: r for r in out["trace"]["rows"]}


def manifest(p):
    t = td.read(p.path("design/prototype/manifest.js"))
    return json.loads(t[t.index("{"):t.rindex("}") + 1])


def set_manifest(p, m):
    write(p.path("design/prototype/manifest.js"), "window.PROTOTYPE = " + json.dumps(m, ensure_ascii=False) + ";\n")


def backlog(p):
    return json.loads(td.read(p.path("plan/backlog.json")))


def set_backlog(p, bl):
    write(p.path("plan/backlog.json"), json.dumps(bl, ensure_ascii=False))


class TraceTableTest(unittest.TestCase):
    def test_complete_project_has_a_clean_trace(self):
        with Project() as p:
            rc, out, err = trace(p)
            self.assertEqual(rc, 0, (err, out and out["trace"]["errors"]))
            t = out["trace"]
            self.assertEqual(t["errors"], [])
            r = rows(out)
            self.assertEqual(sorted(r), ["F-001", "F-002", "NFR-001", "NFR-002", "NFR-003"])
            self.assertEqual(r["F-001"]["priority"], "P0")
            self.assertIn("P-01", r["F-001"]["pages"])
            self.assertIn("FL-01", r["F-001"]["pages"])
            self.assertEqual(r["F-001"]["modules"], ["M-01"])
            self.assertEqual([x["id"] for x in r["F-001"]["tasks"]], ["B-001", "B-002"])
            self.assertEqual(r["F-001"]["tasks"][0]["status"], "todo")
            self.assertEqual(t["verified"], "full")

    def test_markdown_shows_the_table(self):
        with Project() as p:
            r = subprocess.run([sys.executable, SCRIPT, "--docs", p.docs, "--trace"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("## 追溯", r.stdout)
            self.assertIn("| 需求 | 优先级 | 页面与流程 | 模块 | 任务及状态 |", r.stdout)
            self.assertIn("B-001（todo）", r.stdout)

    def test_without_trace_flag_output_is_unchanged(self):
        with Project() as p:
            r = subprocess.run([sys.executable, SCRIPT, "--docs", p.docs, "--format", "json"], capture_output=True, text=True)
            self.assertNotIn("trace", json.loads(r.stdout))

    def test_p0_without_module_is_an_error(self):
        with Project() as p:
            p.edit("tech/architecture.md", "- 关联需求：F-001、NFR-002", "- 关联需求：NFR-002")
            p.edit("tech/architecture.md", "| F-001 | M-01 | |\n", "")
            rc, out, _ = trace(p)
            self.assertEqual(rc, 1)
            self.assertEqual(rows(out)["F-001"]["modules"], [])
            self.assertTrue(any("F-001" in e and "模块" in e for e in out["trace"]["errors"]), out["trace"]["errors"])

    def test_p0_without_page_is_an_error(self):
        with Project() as p:
            m = manifest(p)
            m["pages"][0]["requirements"] = []
            m["flows"][0]["requirements"] = []
            set_manifest(p, m)
            rc, out, _ = trace(p)
            self.assertEqual(rc, 1)
            self.assertTrue(any("F-001" in e and "页面" in e for e in out["trace"]["errors"]), out["trace"]["errors"])

    def test_p0_without_task_is_an_error(self):
        with Project() as p:
            bl = backlog(p)
            for t in bl["tasks"]:
                if "NFR-002" in t["requirements"]:
                    t["requirements"].remove("NFR-002")
            set_backlog(p, bl)
            rc, out, _ = trace(p)
            self.assertEqual(rc, 1)
            self.assertTrue(any("NFR-002" in e and "任务" in e for e in out["trace"]["errors"]), out["trace"]["errors"])

    def test_dropped_tasks_do_not_cover(self):
        with Project() as p:
            bl = backlog(p)
            for t in bl["tasks"]:
                if "F-001" in t["requirements"]:
                    t["status"] = "dropped"
            set_backlog(p, bl)
            rc, out, _ = trace(p)
            self.assertEqual(rc, 1)
            self.assertTrue(any("F-001" in e and "任务" in e for e in out["trace"]["errors"]))

    def test_non_functional_needs_no_page(self):
        with Project() as p:
            rc, out, _ = trace(p)
            self.assertEqual(rows(out)["NFR-001"]["pages"], [])
            self.assertFalse([e for e in out["trace"]["errors"] if "NFR-001" in e])

    def test_implemented_requirement_needs_no_task(self):
        with Project() as p:
            bl = backlog(p)
            for q in bl["requirements"]:
                if q["id"] == "NFR-002":
                    q["implemented"] = "src/security/**，tests/security_test.py，v0.9 已上线"
            for t in bl["tasks"]:
                if "NFR-002" in t["requirements"]:
                    t["requirements"].remove("NFR-002")
            set_backlog(p, bl)
            rc, out, _ = trace(p)
            self.assertEqual(rc, 0, out["trace"]["errors"])
            self.assertIn("src/security/**", rows(out)["NFR-002"]["implemented"])

    def test_p1_gaps_are_not_errors(self):
        with Project() as p:
            m = manifest(p)
            m["pages"][1]["requirements"] = []
            set_manifest(p, m)
            rc, out, _ = trace(p)
            self.assertEqual(rc, 0, out["trace"]["errors"])
            self.assertEqual(rows(out)["F-002"]["pages"], [])


class UnknownIdTest(unittest.TestCase):
    def test_page_naming_an_unknown_requirement_is_an_error(self):
        with Project() as p:
            m = manifest(p)
            m["pages"][1]["requirements"] = ["F-002", "F-009"]
            set_manifest(p, m)
            rc, out, _ = trace(p)
            self.assertEqual(rc, 1)
            self.assertTrue(any("F-009" in e and "需求文档里没有" in e and "manifest" in e for e in out["trace"]["errors"]),
                            out["trace"]["errors"])

    def test_module_naming_an_unknown_requirement_is_an_error(self):
        with Project() as p:
            p.edit("tech/architecture.md", "- 关联需求：F-001、NFR-002", "- 关联需求：F-001、NFR-002、F-010")
            rc, out, _ = trace(p)
            self.assertEqual(rc, 1)
            self.assertTrue(any("F-010" in e and "architecture" in e for e in out["trace"]["errors"]), out["trace"]["errors"])

    def test_task_naming_an_unknown_requirement_is_an_error(self):
        with Project() as p:
            bl = backlog(p)
            bl["requirements"].append({"id": "F-011", "title": "ghost", "priority": "P2", "release": None})
            bl["tasks"][0]["requirements"].append("F-011")
            set_backlog(p, bl)
            rc, out, _ = trace(p)
            self.assertEqual(rc, 1)
            self.assertTrue(any("F-011" in e and "backlog" in e for e in out["trace"]["errors"]), out["trace"]["errors"])

    def test_deprecated_requirement_referenced_downstream_is_a_warning(self):
        with Project() as p:
            p.edit("product/prd.md", "### F-002 记一笔", "### F-002 记一笔（已废弃）")
            rc, out, _ = trace(p)
            self.assertNotIn("F-002", rows(out))
            self.assertFalse([e for e in out["trace"]["errors"] if "F-002" in e], out["trace"]["errors"])
            self.assertTrue(any("F-002" in w and "已废弃" in w for w in out["trace"]["warnings"]), out["trace"]["warnings"])


class UnmentionedTest(unittest.TestCase):
    def test_page_and_module_no_task_mentions_are_warned(self):
        with Project() as p:
            bl = backlog(p)
            for t in bl["tasks"]:
                if "F-002" in t["requirements"]:
                    t["status"] = "dropped"
            set_backlog(p, bl)
            p.edit("tech/architecture.md", "- 关联需求：F-002、NFR-001、NFR-003", "- 关联需求：F-002")
            p.edit("tech/architecture.md", "| NFR-001 | M-02 | |", "| NFR-001 | M-01 | |")
            p.edit("tech/architecture.md", "| NFR-003 | M-01, M-02 | |", "| NFR-003 | M-01 | |")
            rc, out, _ = trace(p)
            w = out["trace"]["warnings"]
            self.assertTrue(any("P-02" in x and "没有任务" in x for x in w), w)
            self.assertTrue(any("M-02" in x and "没有任务" in x for x in w), w)
            self.assertFalse(any("P-01" in x and "没有任务" in x for x in w), w)

    def test_task_naming_a_module_directly_counts(self):
        with Project() as p:
            bl = backlog(p)
            for t in bl["tasks"]:
                if "F-002" in t["requirements"]:
                    t["status"] = "dropped"
            bl["tasks"][0]["owns"].append("M-02")
            set_backlog(p, bl)
            _, out, _ = trace(p)
            self.assertFalse(any("M-02" in x and "没有任务" in x for x in out["trace"]["warnings"]), out["trace"]["warnings"])


class PartialSourcesTest(unittest.TestCase):
    def test_missing_design_stage_is_not_checked_not_an_error(self):
        with Project() as p:
            import shutil
            shutil.rmtree(p.path("design"))
            rc, out, _ = trace(p)
            self.assertEqual(rc, 0, out["trace"]["errors"])
            self.assertEqual(out["trace"]["verified"], "partial")
            self.assertTrue(any("页面与流程" in n and "未核对" in n for n in out["trace"]["notes"]), out["trace"]["notes"])

    def test_foreign_requirements_are_matched_by_id_and_marked_partial(self):
        with Project() as p:
            body = td.PRD.split("---\n", 2)[2]
            write(os.path.join(p.tmp, "specs", "requirements.md"), body)
            os.remove(p.path("product/prd.md"))
            write(p.path("hq-artifacts.json"), json.dumps({"schema": "hq-artifacts/1", "stages": {
                "prd": {"format": "foreign", "paths": ["specs/requirements.md"]}}}))
            rc, out, _ = trace(p)
            t = out["trace"]
            self.assertEqual(t["verified"], "partial")
            self.assertTrue(any("未完全核对" in n for n in t["notes"]), t["notes"])
            self.assertEqual(rows(out)["F-001"]["priority"], "P0")
            self.assertEqual(t["source"], "specs/requirements.md")

    def test_without_requirements_doc_the_backlog_index_is_used_and_marked(self):
        with Project() as p:
            os.remove(p.path("product/prd.md"))
            rc, out, _ = trace(p)
            t = out["trace"]
            self.assertEqual(t["verified"], "partial")
            self.assertIn("F-001", rows(out))
            self.assertTrue(any("需求文档" in n and "未核对" in n for n in t["notes"]), t["notes"])


def smoke(p, *args):
    return ss("--docs", p.docs, *args)


def record_smoke(p, candidate="abc123", env="staging", scope="登录,记账", result="passed"):
    return smoke(p, "--record-smoke", "R1", "--candidate", candidate, "--env", env, "--scope", scope,
                 "--entry", "npm run smoke（项目已有）", "--result", result, "--rollback", "docs/launch/runbook.md#回滚")


def smoke_check(p, candidate="abc123", env="staging", scope="登录,记账"):
    rc, out, err = smoke(p, "--smoke-check", "R1", "--candidate", candidate, "--env", env, "--scope", scope)
    return rc, (json.loads(out) if out.strip().startswith("{") else None), err


class SmokeReuseTest(unittest.TestCase):
    def test_record_needs_entry_rollback_and_the_rest(self):
        with Project() as p:
            rc, _, err = smoke(p, "--record-smoke", "R1", "--candidate", "abc", "--env", "staging", "--scope", "登录",
                               "--result", "passed")
            self.assertEqual(rc, 2)
            self.assertIn("--entry", err)
            self.assertIn("--rollback", err)

    def test_result_must_be_passed_or_failed(self):
        with Project() as p:
            self.assertEqual(record_smoke(p, result="ok")[0], 2)

    def test_unknown_release_is_rejected(self):
        with Project() as p:
            rc, _, err = smoke(p, "--record-smoke", "R9", "--candidate", "a", "--env", "e", "--scope", "s",
                               "--entry", "x", "--result", "passed", "--rollback", "y")
            self.assertEqual(rc, 2)
            self.assertIn("R9", err)

    def test_same_artifact_env_and_scope_is_reused(self):
        with Project() as p:
            self.assertEqual(record_smoke(p)[0], 0)
            rc, out, err = smoke_check(p)
            self.assertEqual(rc, 0, err)
            self.assertEqual(out["decision"], "reuse")
            self.assertEqual(out["reused"]["entry"], "npm run smoke（项目已有）")
            self.assertEqual(out["reused"]["rollback"], "docs/launch/runbook.md#回滚")

    def test_narrower_scope_is_reused(self):
        with Project() as p:
            record_smoke(p)
            rc, out, _ = smoke_check(p, scope="登录")
            self.assertEqual((rc, out["decision"]), (0, "reuse"))

    def test_changed_artifact_needs_a_rerun(self):
        with Project() as p:
            record_smoke(p)
            rc, out, _ = smoke_check(p, candidate="def456")
            self.assertEqual(rc, 1)
            self.assertEqual(out["decision"], "rerun")
            self.assertIn("candidate", out["changed"])
            self.assertEqual(out["entry"], "npm run smoke（项目已有）")

    def test_changed_env_needs_a_rerun(self):
        with Project() as p:
            record_smoke(p)
            rc, out, _ = smoke_check(p, env="production")
            self.assertEqual((rc, out["decision"]), (1, "rerun"))
            self.assertIn("env", out["changed"])

    def test_wider_scope_reruns_only_the_new_part(self):
        with Project() as p:
            record_smoke(p)
            rc, out, _ = smoke_check(p, scope="登录,记账,导出")
            self.assertEqual((rc, out["decision"]), (1, "rerun"))
            self.assertEqual(out["rerun_scope"], ["导出"])

    def test_failed_result_is_never_reused(self):
        with Project() as p:
            record_smoke(p, result="failed")
            rc, out, _ = smoke_check(p)
            self.assertEqual((rc, out["decision"]), (1, "rerun"))

    def test_nothing_recorded_means_run_it(self):
        with Project() as p:
            rc, out, _ = smoke_check(p)
            self.assertEqual((rc, out["decision"]), (1, "rerun"))
            self.assertIsNone(out["entry"])

    def test_release_receipt_says_whether_smoke_covers_it(self):
        with Project() as p:
            bl = backlog(p)
            for t in bl["tasks"]:
                if t["release"] == "R1":
                    t["status"] = "done"
            set_backlog(p, bl)
            record_smoke(p)
            self.assertEqual(smoke(p, "--record-release", "R1", "--candidate", "abc123", "--deployed", "v1.0.0",
                                   "--env", "staging", "--smoke", "复用 abc123 的冒烟", "--observation", "正常")[0], 0)
            r = subprocess.run([sys.executable, SCRIPT, "--docs", p.docs, "--format", "json"], capture_output=True, text=True)
            rel = {x["id"]: x for x in json.loads(r.stdout)["releases"]}
            self.assertTrue(rel["R1"]["smoke_covered"])
            smoke(p, "--record-release", "R1", "--candidate", "zzz999", "--deployed", "v1.0.1",
                  "--env", "staging", "--smoke", "未跑", "--observation", "正常")
            r = subprocess.run([sys.executable, SCRIPT, "--docs", p.docs], capture_output=True, text=True)
            self.assertIn("没有对应的通过冒烟", r.stdout)

    def test_never_deploys(self):
        src = td.read(SCRIPT)
        for word in ("kubectl", "deploy(", "vercel", "fly deploy", "subprocess"):
            self.assertNotIn(word, src)


if __name__ == "__main__":
    unittest.main()
