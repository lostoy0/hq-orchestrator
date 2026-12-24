"""2026-12-24 复盘（v0.27.1）的回归用例。

- 登记时缺 score（5 维打分）给一条告警，照常登记：字段清单没提 score 时，覆盖率只有 1/51，选档打分无法复盘。
- 3a–3d 另列“非审核任务一次通过率”，选档和降档信号按它判断：审核任务几乎必然一次通过（35/35），
  和非审核任务（15/50）混在一起会高估选档效果。原来的一次通过率列不变。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "hq", "scripts")
sys.path.insert(0, SCRIPTS)
import metrics  # noqa: E402

SCORE = {"scope": 1, "ambiguity": 0, "context": 1, "risk": 0, "verify": 1}
COLUMN = "非审核任务一次通过率"


def row(tid, **kw):
    """A finished task that passed at the first attempt; None drops a field."""
    t = {"type": "task", "run_id": "r", "task_id": tid, "kind": "code", "risk": "low", "tier": "T2", "host": "claude-code",
         "model": "sonnet", "effort": "medium", "channel": "B", "est_min": 60, "actual_min": 20, "attempts": 1,
         "verify_level": "code", "verify_evidence": "ok", "verify_pass": True, "review_outcome": "pass",
         "review_rounds": 1, "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}}
    t.update(kw)
    return {k: v for k, v in t.items() if v is not None}


def rows(prefix, n, **kw):
    return [row("%s%d" % (prefix, i), **kw) for i in range(n)]


def reworked(prefix, n, **kw):
    return rows(prefix, n, attempts=2, review_outcome="rework", **kw)


def reviews(n, **kw):
    return rows("rev", n, kind="review", verify_level="doc", **kw)


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)


class RegisterScoreWarning(TmpCase):
    def register(self, *tasks):
        doc = {"project": "demo", "host": "claude-code", "base": "main", "tasks": [
            dict({"task_id": tid, "title": tid, "kind": "code", "risk": "low", "tier": "T2", "channel": "A",
                  "verify_level": "code", "owns": ["src/%s/**" % tid], "acceptance": "x"}, **extra)
            for tid, extra in tasks]}
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "record.py"), "register", "--file", "-",
                            "--runs", self.tmp, "--run", "20261224-1000-demo", "--repo", self.tmp],
                           capture_output=True, text=True, input=json.dumps(doc))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        with open(out["file"], encoding="utf-8") as fh:
            saved = json.load(fh)["tasks"]
        return out, saved, [w for w in out.get("warnings", []) if "score" in w]

    def test_missing_score_warns_once_and_still_registers(self):
        out, saved, warned = self.register(("a", {}), ("b", {"score": SCORE}), ("c", {}))
        self.assertEqual(len(warned), 1, out)
        self.assertTrue(warned[0].startswith("a、c 缺 score"), warned[0])
        self.assertEqual(out["registered"], ["a", "b", "c"])
        self.assertEqual(sorted(saved), ["a", "b", "c"])

    def test_score_without_a_valid_dimension_counts_as_missing(self):
        _, _, warned = self.register(("a", {"score": {"scope": 9}}), ("b", {"score": {"scope": None}}))
        self.assertTrue(warned and warned[0].startswith("a、b 缺 score"), warned)

    def test_full_or_partial_score_is_quiet_and_kept(self):
        _, saved, warned = self.register(("a", {"score": SCORE}), ("b", {"score": {"scope": 2, "verify": None}}))
        self.assertEqual(warned, [])
        self.assertEqual(saved["a"]["score"], SCORE)


class NonReviewFirstPass(TmpCase):
    # T2: 2 of 6 reviewed non-review tasks passed first time, 1 more is unreviewed; 20 review tasks all passed
    MIXED = rows("ok", 2) + reworked("bad", 4) + rows("open", 1, review_outcome=None) + reviews(20)

    def report(self, data, fmt="json"):
        p = os.path.join(self.tmp, "r.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in data)
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "metrics.py"), p, "--format", fmt],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if fmt == "json" else r.stdout

    @staticmethod
    def found(sigs, text, scope=""):
        return [s for s in sigs if text in s["message"] and s["scope"].startswith(scope)]

    def table(self, md, section):
        lines = [x for x in md.split("\n## %s" % section, 1)[1].split("\n## ", 1)[0].splitlines() if x.startswith("|")]
        cells = [[c.strip() for c in x.strip("|").split("|")] for x in (lines[0], *lines[2:])]
        return {r[0]: dict(zip(cells[0], r)) for r in cells[1:]}

    def test_denominator_is_the_reviewed_non_review_tasks_of_each_tier(self):
        data = self.MIXED + rows("t4ok", 3, tier="T4") + reworked("t4bad", 5, tier="T4")
        rep = self.report(data)
        for g in rep["by_tier"]:
            want = [t for t in data if t["tier"] == g["key"] and t["kind"] != "review" and t.get("review_outcome")]
            self.assertEqual(g["nonreview_first_pass_n"], len(want), g["key"])
            self.assertEqual(g["nonreview_first_pass_k"], sum(t["attempts"] == 1 for t in want), g["key"])

    def test_all_four_groupings_carry_it_and_the_old_rate_is_unchanged(self):
        rep = self.report(self.MIXED)
        for key in ("by_tier", "by_model", "by_host_channel", "by_assist"):
            g = rep[key][0]
            self.assertEqual((g["nonreview_first_pass_k"], g["nonreview_first_pass_n"]), (2, 6), key)
            self.assertEqual((g["first_pass_k"], g["first_pass_n"]), (22, 26), key)

    def test_tables_show_the_column_with_counts(self):
        md = self.report(self.MIXED + rows("as", 1, tier="T1", assist="codex"), "md")
        for section in ("3a.", "3b.", "3c.", "3d."):
            self.assertIn(COLUMN, next(iter(self.table(md, section).values())), section)
        t2 = self.table(md, "3a.")["T2"]
        self.assertEqual((t2[COLUMN], t2["一次通过率"]), ("33.3%（2/6）", "84.6%"))

    def test_group_of_reviews_only_shows_a_dash(self):
        self.assertEqual(self.table(self.report(reviews(3), "md"), "3a.")["T2"][COLUMN], "-")

    def test_low_first_pass_signal_is_not_hidden_by_reviews(self):
        s = self.found(self.report(self.MIXED)["signals"], "一次通过率 33%", "tier T2")
        self.assertEqual([x["n"] for x in s], [6])
        self.assertIn(COLUMN, s[0]["message"])

    def test_failed_reviews_alone_do_not_raise_it(self):
        rep = self.report(reviews(5, attempts=2, review_outcome="rework"))
        self.assertEqual(self.found(rep["signals"] + rep["suppressed_signals"], "一次通过率"), [])

    def test_signal_coverage_is_measured_on_non_review_tasks(self):
        # 3 of 10 non-review tasks are reviewed (< 50%); 20 reviewed review tasks must not lift that to 77%
        rep = self.report(reworked("bad", 3) + rows("open", 7, review_outcome=None) + reviews(20))
        self.assertEqual(self.found(rep["signals"], "一次通过率", "tier T2"), [])
        self.assertTrue(self.found(rep["suppressed_signals"], "一次通过率", "tier T2"))

    def test_downgrade_hint_ignores_review_tasks(self):
        slow = rows("slow", 30, tier="T3", model="opus", risk="med", est_min=20)  # puts the run median at 1.0
        self.assertEqual(self.found(self.report(reviews(20) + slow)["signals"], "降档空间"), [])
        self.assertTrue(self.found(self.report(rows("ok", 20) + slow)["signals"], "降档空间", "tier T2"))

    def test_rule_9_and_11_signals_use_non_review_tasks(self):
        up, down = ["bias:+1(tier)"], ["downgrade:user_allowed(-1)"]
        self.assertEqual(self.found(self.report(reviews(6, flags=up))["signals"], "规则 9"), [])
        self.assertTrue(self.found(self.report(rows("ok", 6, flags=up))["signals"], "规则 9"))
        rep = self.report(reworked("bad", 3, flags=down) + reviews(9, flags=down))
        self.assertEqual([s["n"] for s in self.found(rep["signals"], "规则 11")], [3])

    def test_acceptance_expression_reads_it_with_its_own_sample_size(self):
        rep = self.report(self.MIXED)
        d = metrics.eval_expr("by_tier[key=T2].nonreview_first_pass_rate >= 0.6 n>=3", rep)
        self.assertEqual((d["verdict"], d["n"]), ("未达到", 6), d)


if __name__ == "__main__":
    unittest.main()
