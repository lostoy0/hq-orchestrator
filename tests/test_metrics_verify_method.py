"""E1 (wave 3): every CHANGELOG entry names how it is verified (验证方式), and `--check-changelog` concludes by it.

- 回归: fixed regression tests cover every condition and ran green -> closed on merge (建议状态 已验证);
  a 回归 entry that still has an expression, a manual condition or a wait-for-data condition is not closed.
- 指标: waits for run data: the machine verdict of the expressions as before; without one, 人工判定.
- 观察: can only be observed: before its due point 观察中, after it 未观测、暂缓 -- never 已验证 (no incident is no proof).
Machine result, open manual conditions and the entry's conclusion stay separate columns. Entries that name no
method and have no expression are left out as before (the 102 old entries are not reclassified by the tool)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py")


def task(rid, tid, **kw):
    t = {"type": "task", "run_id": rid, "task_id": tid, "attempts": 1, "review_outcome": "pass",
         "verify_level": "code", "verify_evidence": "ok", "verify_pass": True,
         "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}}
    t.update(kw)
    return t


RECS = ([{"type": "run", "run_id": "r1", "plugin_version": "0.24.6", "project": "p", "tasks": 6,
          "started_at": "2026-12-14T10:00:00Z"}] + [task("r1", "t%d" % i) for i in range(6)])

HEAD = "## 未发布\n\n"
TAIL = "\n## v0.24.6（2026-12-14）\n\n### 旧条目\n- **验收指标**：自由文本\n- **状态**：待验证\n"


def entry(title, method=None, crit="`tests/test_x.py` 12 个用例（改前失败）；全量测试通过。",
          judge="不适用：由固定回归测试把关", status="待验证"):
    lines = ["### " + title, "- **改动**：x", "- **验收指标**：" + crit]
    if method is not None:
        lines.append("- **验证方式**：" + method)
    if judge is not None:
        lines.append("- **验收判定**：" + judge)
    lines.append("- **状态**：" + status)
    return "\n".join(lines) + "\n\n"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        with open(os.path.join(self.d, "r.jsonl"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(x, ensure_ascii=False) for x in RECS) + "\n")

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, body, fmt="json"):
        f = os.path.join(self.d, "CHANGELOG.md")
        with open(f, "w", encoding="utf-8") as fh:
            fh.write(HEAD + body + TAIL)
        p = subprocess.run([sys.executable, SCRIPT, self.d, "--check-changelog", f, "--format", fmt],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return {r["title"]: r for r in json.loads(p.stdout)} if fmt == "json" else p.stdout


class Regression(Base):
    def test_regression_entry_closes_on_merge(self):
        r = self.check(entry("R", "回归：`tests/test_x.py`（改前 12 个失败，改后通过）"))["R"]
        self.assertEqual(r["method"], "回归")
        self.assertIsNone(r["machine_verdict"])          # no expression: no machine result
        self.assertEqual(r["manual_conditions"], [])
        self.assertEqual(r["verdict"], "可结案")
        self.assertEqual(r["proposed_status"], "已验证")
        self.assertTrue(r["status_changed"])

    def test_regression_without_test_reference_is_not_closed(self):
        r = self.check(entry("R", "回归"))["R"]   # the 验收指标 names a test, but 验证方式 must say which ran green
        self.assertEqual(r["verdict"], "待人工核对")
        r = self.check(entry("R", "回归：`tests/test_x.py`"))["R"]   # no run result
        self.assertEqual(r["verdict"], "待人工核对")
        r = self.check(entry("R", "回归：改后通过"))["R"]
        self.assertEqual(r["verdict"], "待人工核对")
        self.assertIn("测试", r["note"])
        self.assertEqual(r["proposed_status"], "待验证")
        self.assertFalse(r["status_changed"])

    def test_regression_with_manual_condition_is_not_closed(self):
        r = self.check(entry("R", "回归：`tests/test_x.py`", crit="`tests/test_x.py` 通过；复盘时人工核对日志"))["R"]
        self.assertEqual(r["verdict"], "待人工核对")
        self.assertEqual(len(r["manual_conditions"]), 1)
        self.assertNotEqual(r["proposed_status"], "已验证")

    def test_regression_with_wait_for_data_condition_is_not_closed(self):
        r = self.check(entry("R", "回归：`tests/test_x.py`",
                             crit="`tests/test_x.py` 通过；之后的复盘里不再出现越界合入"))["R"]
        self.assertNotEqual(r["verdict"], "可结案")
        self.assertIn("回归", r["note"])
        self.assertEqual(r["proposed_status"], "待验证")

    def test_regression_with_expression_is_judged_by_it(self):
        r = self.check(entry("R", "回归：`tests/test_x.py`",
                             judge="`quality.overall.rework_rate <= 0.2 n>=5 since=0.24.6`"))["R"]
        self.assertEqual(r["machine_verdict"], "达到")
        self.assertNotEqual(r["verdict"], "可结案")       # an expression means it waits for data, not merge


class Metric(Base):
    def test_metric_with_expression_keeps_machine_verdict(self):
        r = self.check(entry("M", "指标", judge="`quality.overall.rework_rate <= 0.2 n>=5 since=0.24.6`"))["M"]
        self.assertEqual((r["method"], r["machine_verdict"], r["verdict"]), ("指标", "达到", "达到"))
        self.assertEqual(r["proposed_status"], "已验证")

    def test_metric_short_sample_is_unchanged(self):
        r = self.check(entry("M", "指标", judge="`quality.overall.rework_rate <= 0.2 n>=50 since=0.24.6`"))["M"]
        self.assertEqual(r["verdict"], "样本不足")
        self.assertEqual(r["proposed_status"], "待验证")
        self.assertFalse(r["status_changed"])

    def test_metric_failing_proposes_withdrawal(self):
        r = self.check(entry("M", "指标", judge="`quality.overall.rework_rate <= -1 n>=1 since=0.24.6`"))["M"]
        self.assertEqual(r["verdict"], "未达到")
        self.assertEqual(r["proposed_status"], "已撤回")
        self.assertTrue(r["status_changed"])

    def test_metric_without_expression_is_manual(self):
        r = self.check(entry("M", "指标"))["M"]
        self.assertIsNone(r["machine_verdict"])
        self.assertEqual(r["verdict"], "人工判定")
        self.assertFalse(r["status_changed"])


class Observation(Base):
    def test_observation_before_due(self):
        r = self.check(entry("O", "观察，到期 2999-01-01"))["O"]
        self.assertEqual((r["method"], r["verdict"], r["due"]), ("观察", "观察中", "2999-01-01"))
        self.assertFalse(r["status_changed"])

    def test_observation_past_due_date_is_parked_not_verified(self):
        r = self.check(entry("O", "观察，到期 2000-01-01"))["O"]
        self.assertEqual(r["verdict"], "未观测、暂缓")
        self.assertEqual(r["proposed_status"], "待验证（未观测、暂缓）")
        self.assertTrue(r["status_changed"])

    def test_observation_due_by_released_version(self):
        res = self.check(entry("O1", "观察，到期 v0.24.6") + entry("O2", "观察，到期 0.25.0"))
        self.assertEqual(res["O1"]["verdict"], "未观测、暂缓")   # v0.24.6 is already released in this CHANGELOG
        self.assertEqual(res["O2"]["verdict"], "观察中")

    def test_observation_without_due(self):
        r = self.check(entry("O", "观察"))["O"]
        self.assertEqual(r["verdict"], "观察中")
        self.assertIn("到期", r["note"])

    def test_no_incident_never_verifies(self):
        # an observation entry whose expression is met is still not 已验证: absence of incidents is no proof
        r = self.check(entry("O", "观察，到期 2999-01-01",
                             judge="`quality.overall.rework_rate <= 0.2 n>=5 since=0.24.6`"))["O"]
        self.assertEqual(r["machine_verdict"], "达到")
        self.assertEqual(r["verdict"], "观察中")
        self.assertNotEqual(r["proposed_status"], "已验证")

    def test_observation_machine_failure_is_not_softened(self):
        r = self.check(entry("O", "观察，到期 2000-01-01",
                             judge="`quality.overall.rework_rate <= -1 n>=1 since=0.24.6`"))["O"]
        self.assertEqual(r["verdict"], "未达到")

    def test_already_parked_is_not_a_change(self):
        r = self.check(entry("O", "观察，到期 2000-01-01", status="待验证（未观测、暂缓）"))["O"]
        self.assertEqual(r["verdict"], "未观测、暂缓")
        self.assertFalse(r["status_changed"])


class Output(Base):
    def test_unmarked_entries_are_not_reclassified(self):
        res = self.check(entry("U", None))
        self.assertNotIn("U", res)
        self.assertNotIn("旧条目", res)

    def test_markdown_keeps_three_columns_and_adds_method(self):
        md = self.check(entry("R", "回归：`tests/test_x.py`（改前 3 个失败，改后通过）") + entry("O", "观察，到期 2000-01-01"), fmt="md")
        self.assertIn("| 条目 | 版本 | 机器判定 | 待人工核对 | 整项结论 | 依据 | 验证方式 | 建议状态 |", md)
        row = [x for x in md.splitlines() if x.startswith("| R |")][0]
        cells = [c.strip() for c in row.strip("|").split("|")]
        self.assertEqual((cells[2], cells[4], cells[6], cells[7]), ("-", "可结案", "回归", "已验证"))
        self.assertIn("没写验证方式", md)       # the unmarked old ones are counted, not listed one by one

    def test_unknown_method_word(self):
        r = self.check(entry("X", "看情况"))["X"]
        self.assertEqual(r["method"], "未知")
        self.assertEqual(r["verdict"], "待人工核对")


if __name__ == "__main__":
    unittest.main()
