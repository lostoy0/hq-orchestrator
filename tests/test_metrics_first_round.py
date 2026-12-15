"""C3 of the 2026-12-15 cross review (.hq/retro/2026-12-15-cross-review.md, AG-08, ruling 4).

The old "一次通过率" (attempts = 1 and the review passed) stays as it is. A task that took four cold review
rounds still counts as a first pass under it, so the new "首轮无返工率" (a first pass that was not reworked:
fewer than 2 cold review rounds) sits next to it, and the downgrade hint looks at both. The hint only uses
risk=low tasks that carry the time, the attempts, the review outcome and the verification result together;
its sample size is that intersection.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py")
sys.path.insert(0, os.path.join(ROOT, "skills", "hq", "scripts"))
import metrics  # noqa: E402


def task(tid, run_id="r", **kw):
    t = {"type": "task", "run_id": run_id, "task_id": tid, "kind": "code", "risk": "low", "tier": "T2",
         "model": "sonnet", "effort": "medium", "channel": "B", "est_min": 60, "actual_min": 20, "attempts": 1,
         "verify_level": "code", "verify_evidence": "ok", "verify_pass": True,
         "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
         "review_outcome": "pass", "review_rounds": 1}
    t.update(kw)
    return {k: v for k, v in t.items() if v != "__DEL__"}


def control(n, run_id="r"):
    """Slower T3 tasks of the same run: they put the run median of actual/est at 1.0."""
    return [task("c%d" % i, run_id, tier="T3", model="opus", risk="med", est_min=20, actual_min=20)
            for i in range(n)]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def rep(self, rows, *args):
        p = os.path.join(self.tmp, "r.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        r = subprocess.run([sys.executable, SCRIPT, p, *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout if "--format" not in args else json.loads(r.stdout)

    def json(self, rows):
        return self.rep(rows, "--format", "json")

    @staticmethod
    def downgrade(rep):
        return [s for s in rep["signals"] + rep["suppressed_signals"] if "降档" in s["message"]]


class FourRoundTasks(Base):
    """AG-08: five T2 tasks, attempts 1, pass_with_fixes, four cold review rounds whose severity does not drop."""

    def rows(self):
        return [task("t%d" % i, review_outcome="pass_with_fixes", review_rounds=4, severity_by_round="M2>M2>M1>0",
                     issues={"review": 2, "integration": 0, "user": 0, "severity_max": "minor"})
                for i in range(5)] + control(6)

    def test_old_first_pass_rate_is_kept(self):
        t2 = next(g for g in self.json(self.rows())["by_tier"] if g["key"] == "T2")
        self.assertEqual((t2["first_pass_k"], t2["first_pass_rate"]), (5, 1.0))  # ruling 4: unchanged

    def test_first_round_clean_rate_is_zero(self):
        t2 = next(g for g in self.json(self.rows())["by_tier"] if g["key"] == "T2")
        self.assertEqual((t2["first_round_clean_k"], t2["first_round_clean_rate"]), (0, 0.0))

    def test_no_downgrade_hint(self):
        rep = self.json(self.rows())
        self.assertEqual(self.downgrade(rep), [])
        # the stop rule for the rounds still fires
        self.assertTrue(any("严重度不降" in s["message"] for s in rep["signals"]))

    def test_md_shows_both_rates(self):
        md = self.rep(self.rows())
        head = next(l for l in md.splitlines() if l.startswith("| 分组 |") and "95%" in l)
        cols = [c.strip() for c in head.strip("|").split("|")]
        self.assertIn("首轮无返工率", cols)
        self.assertEqual(cols[cols.index("一次通过率") + 1], "一次通过率 95% 区间")
        row = next(l for l in md.splitlines() if l.startswith("| T2 |"))
        cells = dict(zip(cols, [c.strip() for c in row.strip("|").split("|")]))
        self.assertEqual((cells["一次通过率"], cells["首轮无返工率"]), ("100.0%", "0.0%"))


class Intersection(Base):
    """Codex final-metrics/c3.py: 20 T2 tasks with time only and 20 others reviewed and verified without time
    gave a strong downgrade hint on an intersection of zero tasks."""

    def test_disjoint_time_and_review_give_no_hint(self):
        timed = [task("a%d" % i, est_min=40, actual_min=10, attempts="__DEL__", review_outcome="__DEL__",
                      verify_pass="__DEL__", verify_evidence="__DEL__", review_rounds="__DEL__") for i in range(20)]
        reviewed = [task("b%d" % i, est_min="__DEL__", actual_min="__DEL__") for i in range(20)]
        slow = [task("c%d" % i, tier="T1", model="haiku", est_min=40, actual_min=40, attempts="__DEL__",
                     review_outcome="__DEL__", review_rounds="__DEL__") for i in range(21)]
        rep = self.json(timed + reviewed + slow)
        self.assertEqual(self.downgrade(rep), [])
        t2 = next(g for g in rep["by_tier"] if g["key"] == "T2")
        self.assertEqual(t2["low_eligible_n"], 0)

    def test_complete_low_risk_tasks_fire_with_intersection_n(self):
        rows = [task("t%d" % i) for i in range(5)]
        # risk=low T2 tasks missing one of the four: left out of the sample, they do not block it either
        rows += [task("m1", verify_pass="__DEL__"), task("m2", attempts="__DEL__"),
                 task("m3", review_outcome="__DEL__"), task("m4", actual_min="__DEL__")]
        rep = self.json(rows + control(10))
        t2 = next(g for g in rep["by_tier"] if g["key"] == "T2")
        self.assertEqual(t2["low_eligible_n"], 5)
        s = [x for x in self.downgrade(rep) if x["scope"] == "tier T2"]
        self.assertEqual(len(s), 1, rep["signals"])
        self.assertEqual(s[0]["n"], 5)
        self.assertIn("首轮无返工", s[0]["message"])
        lo, hi = metrics.wilson(5, 5)
        self.assertAlmostEqual(s[0]["ci"][0], lo)

    def test_one_reworked_task_in_the_sample_blocks(self):
        rows = [task("t%d" % i) for i in range(5)] + [task("t9", review_rounds=2)]
        self.assertEqual([x for x in self.downgrade(self.json(rows + control(10))) if x["scope"] == "tier T2"], [])

    def test_failed_or_partial_verification_blocks(self):
        for vp in (False, "partial"):
            rows = [task("t%d" % i) for i in range(5)] + [task("t9", verify_pass=vp)]
            got = [x for x in self.downgrade(self.json(rows + control(10))) if x["scope"] == "tier T2"]
            self.assertEqual(got, [], vp)

    def test_fewer_than_five_in_the_intersection(self):
        rows = [task("t%d" % i) for i in range(4)] + [task("x%d" % i, verify_pass="__DEL__") for i in range(6)]
        self.assertEqual([x for x in self.downgrade(self.json(rows + control(10))) if x["scope"] == "tier T2"], [])

    def test_ratio_median_over_the_intersection(self):
        # the four slow tasks lack a verify result: the median of the eligible five is 1/3, not the group's
        rows = [task("t%d" % i) for i in range(5)]
        rows += [task("s%d" % i, est_min=10, actual_min=30, verify_pass="__DEL__") for i in range(6)]
        rep = self.json(rows + control(10))
        t2 = next(g for g in rep["by_tier"] if g["key"] == "T2")
        self.assertLess(t2["low_eligible_norm_ratio_median"], 0.7)
        self.assertGreater(t2["low_norm_ratio_median"], 0.7)  # the old all-low-task median
        self.assertEqual(len([x for x in self.downgrade(rep) if x["scope"] == "tier T2"]), 1)

    def test_rounds_missing_marks_the_hint_sparse(self):
        rows = [task("t%d" % i, review_rounds="__DEL__") for i in range(5)]
        s = [x for x in self.downgrade(self.json(rows + control(10))) if x["scope"] == "tier T2"]
        self.assertEqual(len(s), 1)
        self.assertEqual((s[0].get("data"), s[0].get("data_field")), ("sparse", "review_rounds"))
        self.assertNotIn("suppressed", s[0])


class FirstRoundCleanFields(Base):
    def test_fields_in_every_first_pass_table(self):
        rows = [task("t1", flags=["rate_limited"], score={"scope": 1, "ambiguity": 0, "context": 0, "risk": 0, "verify": 0}),
                task("t2", review_rounds=3, flags=["rate_limited"],
                     score={"scope": 1, "ambiguity": 0, "context": 0, "risk": 0, "verify": 0}),
                {"type": "run", "run_id": "r", "tasks": 2, "plugin_version": "0.24.6"}]
        rep = self.json(rows)
        for row in (rep["by_tier"][0], rep["by_model"][0], rep["by_host_channel"][0], rep["by_version"][0],
                    next(g for g in rep["by_flag"] if g["key"] == "rate_limited"), rep["by_score"]["scope"][0]):
            self.assertEqual((row["first_pass_rate"], row["first_round_clean_rate"]), (1.0, 0.5), row["key"] if "key" in row else row)

    def test_changelog_criterion_can_read_it(self):
        rows = [task("t%d" % i) for i in range(4)] + [task("t9", review_rounds=2)]
        rows.append({"type": "run", "run_id": "r", "tasks": 5, "plugin_version": "0.24.6",
                     "plugin_version_at_start": "0.24.6"})
        rep = metrics.build(metrics.load([self._write(rows)])[0], 0)
        res = metrics.eval_expr("by_tier[key=T2].first_round_clean_rate >= 0.9 n>=5", rep)
        self.assertEqual((res["value"], res["n"], res["verdict"]), (0.8, 5, "未达到"))

    def _write(self, rows):
        p = os.path.join(self.tmp, "w.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        return p


if __name__ == "__main__":
    unittest.main()
