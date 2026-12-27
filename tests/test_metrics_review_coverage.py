"""v0.11.2: first-pass rate over reviewed tasks only; key-field coverage gating; runs without a run record."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py")
sys.path.insert(0, os.path.join(ROOT, "skills", "hq", "scripts"))
import metrics  # noqa: E402


def task(i, run_id="r", **kw):
    t = {"type": "task", "run_id": run_id, "task_id": "t%d" % i}
    t.update(kw)
    return t


def full(i, **kw):
    """A task with every key field filled."""
    base = dict(tier="T2", model="sonnet", effort="medium", kind="code", verify_level="code",
                verify_evidence="unittest ok", verify_pass=True, issues={"review": 0, "integration": 0, "user": 0},
                attempts=1, review_outcome="pass", drift=False)
    base.update(kw)
    return task(i, **base)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, rows):
        p = os.path.join(self.tmp.name, "r.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n")
        return p

    def out(self, rows, *args):
        p = subprocess.run([sys.executable, SCRIPT, self.path(rows), *args], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def rep(self, rows):
        return json.loads(self.out(rows, "--format", "json"))


class ReviewedDenominatorTest(Base):
    def test_unreviewed_not_counted_as_failures(self):
        # 3 reviewed passes + 7 verified but unreviewed: old rule gave 30%, new rule 100% over 3
        rows = [task(i, tier="T2", attempts=1, review_outcome="pass") for i in range(3)]
        rows += [task(10 + i, tier="T2", attempts=1, verify_pass=True) for i in range(7)]
        g = self.rep(rows)["by_tier"][0]
        self.assertEqual((g["n"], g["reviewed_n"], g["unreviewed_n"], g["verified_unreviewed_n"]), (10, 3, 7, 7))
        self.assertAlmostEqual(g["first_pass_rate"], 1.0)
        self.assertEqual(g["first_pass_k"], 3)
        self.assertGreater(g["first_pass_ci"][0], 0.3)  # interval over 3 reviewed tasks, not 10

    def test_verified_unreviewed_boundaries(self):
        ts = [task(1, verify_pass=True, attempts=1),      # counts
              task(2, verify_pass=True, attempts=0),      # counts (≤ 1)
              task(3, verify_pass=True, attempts=2),      # retried
              task(4, verify_pass="partial", attempts=1),  # partial is not a pass
              task(5, verify_pass=True),                   # attempts unknown
              task(6, verify_pass=True, attempts=1, review_outcome="pass")]  # reviewed
        st = metrics.fp_stats(ts)
        self.assertEqual((st["reviewed_n"], st["unreviewed_n"], st["verified_unreviewed_n"]), (1, 5, 2))
        self.assertEqual(st["first_pass_rate"], 1.0)

    def test_no_reviewed_tasks_gives_none(self):
        st = metrics.fp_stats([task(1, attempts=1), task(2)])
        self.assertIsNone(st["first_pass_rate"])
        self.assertEqual(st["reviewed_n"], 0)

    def test_retro_scenario_has_no_low_pass_column(self):
        # ~22% review coverage across tiers: the old report flagged every tier "< 60%"
        rows = []
        for tier in ("T1", "T2", "T3"):
            for j in range(9):
                kw = dict(review_outcome="pass") if j < 2 else dict(verify_pass=True)
                rows.append(task(len(rows), tier=tier, attempts=1, **kw))
        r = self.rep(rows)
        self.assertFalse([s for s in r["signals"] if "一次通过率" in s["message"]])
        self.assertFalse([s for s in r["suppressed_signals"] if "一次通过率" in s["message"]])  # 100% over reviewed
        for g in r["by_tier"]:
            self.assertEqual((g["first_pass_rate"], g["unreviewed_n"]), (1.0, 7))
        md = self.out(rows)
        self.assertNotIn("(<60%", md)
        self.assertIn("未审核 7 条", md)

    def test_low_pass_signal_uses_reviewed_n(self):
        rows = [full(i, attempts=2, review_outcome="rework") for i in range(4)] + [full(10)]
        rows += [full(20 + i, attempts=1, review_outcome=None) for i in range(2)]  # 5/7 reviewed ≥ 50%
        s = [x for x in self.rep(rows)["signals"] if x["scope"] == "tier T2" and "一次通过率" in x["message"]][0]
        self.assertEqual(s["n"], 5)
        self.assertIn("已审核 5 条", s["message"])
        self.assertNotIn("suppressed", s)

    def test_fewer_than_three_reviewed_no_signal(self):
        rows = [full(i, attempts=2, review_outcome="rework") for i in range(2)]
        self.assertFalse([s for s in self.rep(rows)["signals"] if "一次通过率" in s["message"]])

    def test_tables_show_unreviewed_column_and_note(self):
        rows = [task(1, tier="T1")] + [full(2 + i) for i in range(3)]
        md = self.out(rows)
        self.assertIn("| 一次通过率 | 一次通过率 95% 区间 | 未审核 | 已验证未审核 |", md)
        self.assertIn("| T1 | 1 | 0/0/0 | 未审核 | - | 1 | 0 |", md)

    def test_changelog_n_is_reviewed_count(self):
        rows = [task(i, tier="T2", attempts=1, review_outcome="pass") for i in range(2)]
        rows += [task(10 + i, tier="T2") for i in range(8)]
        r = metrics.build(metrics.load([self.path(rows)])[0], 0)
        res = metrics.eval_expr("by_tier[key=T2].first_pass_rate >= 0.9", r)
        self.assertEqual((res["n"], res["verdict"]), (2, "样本不足"))

    def test_by_version_flag_score_plan_use_reviewed(self):
        rows = [task(1, attempts=1, review_outcome="pass", flags=["rate_limited"], score={"scope": 1},
                     plan_tier="T2", tier="T2"),
                task(2, flags=["rate_limited"], score={"scope": 1}, plan_tier="T2", tier="T2"),
                {"type": "run", "run_id": "r", "plugin_version_at_start": "0.11.2"}]
        r = self.rep(rows)
        self.assertEqual(r["by_version"][0]["first_pass_rate"], 1.0)
        self.assertEqual(r["by_version"][0]["unreviewed_n"], 1)
        self.assertEqual([g for g in r["by_flag"] if g["key"] == "rate_limited"][0]["first_pass_rate"], 1.0)
        self.assertEqual(r["by_score"]["scope"][0]["first_pass_rate"], 1.0)
        self.assertEqual(r["plan"]["first_pass_rate"], 1.0)

    def test_low_risk_downgrade_over_reviewed(self):
        # 5 reviewed low-risk passes + 2 unreviewed low-risk tasks still allow the downgrade hint
        # C3 (2026-12-15): the hint's sample also needs the verification result (verify_pass)
        rows = [task(i, tier="T3", risk="low", attempts=1, review_outcome="pass", est_min=10, actual_min=10,
                     verify_pass=True) for i in range(5)]
        rows += [task(10 + i, tier="T3", risk="low", est_min=10, actual_min=10) for i in range(2)]
        rows += [task(20 + i, tier="T1", est_min=10, actual_min=40, attempts=1, review_outcome="pass") for i in range(7)]
        r = self.rep(rows)
        g = [x for x in r["by_tier"] if x["key"] == "T3"][0]
        self.assertEqual((g["low_n"], g["low_reviewed_n"], g["low_first_pass_rate"]), (7, 5, 1.0))
        s = [x for x in r["signals"] + r["suppressed_signals"] if x["scope"] == "tier T3" and "降档" in x["message"]]
        self.assertEqual(s[0]["n"], 5)


class FieldCoverageTest(Base):
    def test_key_fields_listed_with_new_fields(self):
        rows = [full(1), task(2, model=" ", effort="", kind=None, verify_evidence="  "), task(3)]
        c = self.rep(rows)["coverage"]
        self.assertEqual(c["key_fields"], ["tier", "model", "effort", "kind", "verify_level", "verify_evidence",
                                           "issues", "review_outcome"])
        for k in c["key_fields"]:
            self.assertEqual(c["fields"][k]["n"], 1, k)
        self.assertEqual(c["key_sparse"], c["key_fields"])  # 1/3 each

    def test_md_section_lists_key_fields_first(self):
        md = self.out([full(1)])
        sec = md.split("## 1b.")[1].split("## 2.")[0]
        rows = [l.split("|")[1].strip() for l in sec.splitlines() if l.startswith("| ") and "---" not in l][1:]
        self.assertEqual(rows[:8], ["tier", "model", "effort", "kind", "verify_level", "verify_evidence", "issues",
                                    "review_outcome"])
        self.assertIn("| verify_evidence | 是 | 1 | 100.0% |  |", md)

    def test_quality_table_says_insufficient_not_zero(self):
        # first retro: issues and verify_evidence at 0% → the quality table must not print 0%
        rows = [task(i, attempts=1, review_outcome="pass", verify_pass=True) for i in range(5)]
        md = self.out(rows)
        line = [l for l in md.splitlines() if l.startswith("| 总体 ")][0]
        cells = [c.strip() for c in line.strip("|").split("|")]
        head = [c.strip() for c in [l for l in md.splitlines() if l.startswith("| 范围 ")][0].strip("|").split("|")]
        d = dict(zip(head, cells))
        self.assertEqual(d["验证到位率"], "数据不足")
        self.assertEqual(d["问题/任务 review"], "数据不足")
        self.assertEqual(d["user"], "数据不足")
        self.assertEqual(d["返工率"], "0.0%")  # review_outcome is fully present
        self.assertIn("数据不足：verify_evidence 0%、issues 0%", d["备注"])
        q = self.rep(rows)["quality"]["overall"]
        self.assertEqual(q["key_coverage"]["issues"], 0)
        self.assertEqual(q["verify_rate"], 0)  # JSON keeps the number; only the md hides it

    def test_quality_table_full_coverage_shows_rates(self):
        md = self.out([full(i) for i in range(4)])
        line = [l for l in md.splitlines() if l.startswith("| 总体 ")][0]
        self.assertNotIn("数据不足", line)
        self.assertIn("100.0%", line)

    def test_exactly_half_is_not_insufficient(self):
        rows = [full(1), task(2, tier="T2", attempts=1, review_outcome="pass")]  # issues / evidence 50%
        line = [l for l in self.out(rows).splitlines() if l.startswith("| 总体 ")][0]
        self.assertNotIn("数据不足", line)

    def test_key_field_signal_suppressed_non_key_marked(self):
        out = []
        add = metrics.make_add(out)
        add("x", "key", 5, deps=[("issues", 0.4)])
        add("y", "non-key", 5, deps=[("est_min+actual_min", 0.1)])
        add("z", "both ok", 5, deps=[("issues", 0.5)])
        self.assertTrue(out[0]["suppressed"])
        self.assertNotIn("suppressed", out[1])
        self.assertEqual(out[1]["data"], "sparse")
        self.assertNotIn("data", out[2])

    def test_section7_mentions_suppressed(self):
        rows = [task(i, verify_level="code", issues={"integration": 1}) for i in range(2)]
        rows += [task(10 + i, verify_level="code") for i in range(3)]
        md = self.out(rows)
        sec7 = md.split("## 7. 信号")[1]
        self.assertNotIn("漏到合并", sec7)
        self.assertIn("因关键字段覆盖率 < 50% 未输出（issues）", sec7)


class RunRecordTest(Base):
    def test_coverage_criterion_sized_by_all_tasks(self):
        # 10 of 25 tasks reviewed: the criterion must say 未达到, not 样本不足 (n is all 25 tasks)
        rows = [task(i, review_outcome="pass" if i < 10 else None) for i in range(25)]
        r = metrics.build(metrics.load([self.path(rows)])[0], 0)
        res = metrics.eval_expr("coverage.fields.review_outcome.rate >= 0.9 n>=20", r)
        self.assertEqual((res["n"], res["verdict"]), (25, "未达到"))
        self.assertEqual(metrics.eval_expr("coverage.fields.review_outcome.rate >= 0.4 n>=20", r)["verdict"], "达到")

    def test_runs_without_run_record(self):
        rows = [task(1, run_id="a"), task(2, run_id="b"), {"type": "run", "run_id": "b"},
                {"type": "run", "run_id": "c"}]  # c: run line only, no tasks → not listed
        p = os.path.join(self.tmp.name, "x.jsonl")
        with open(p, "w") as fh:
            fh.write("\n".join(json.dumps(x) for x in rows) + "\n")
        r = json.loads(subprocess.run([sys.executable, SCRIPT, p, "--format", "json"],
                                      capture_output=True, text=True).stdout)
        self.assertEqual(r["overview"]["runs_without_run_record"], ["a"])
        md = subprocess.run([sys.executable, SCRIPT, p], capture_output=True, text=True).stdout
        self.assertIn("有 task 行但没有 run 行的 run（1 个）：a。", md)

    def test_all_runs_recorded_no_hint(self):
        md = self.out([full(1), {"type": "run", "run_id": "r"}])
        self.assertNotIn("没有 run 行", md)

    def test_export_anon_still_works(self):
        rows = [full(1), task(2)]
        o = json.loads(self.out(rows, "--export-anon"))
        s = o["summary"]
        self.assertEqual(s["coverage"]["fields"]["verify_evidence"]["n"], 1)  # "[redacted]" still counts
        self.assertEqual(len(s["overview"]["runs_without_run_record"]), 1)


if __name__ == "__main__":
    unittest.main()
