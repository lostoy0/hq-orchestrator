"""v0.24.6: review_rounds / severity_by_round, rework incl. multi-round reviews, "严重度不降" signal, --check-run."""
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

with open(os.path.join(ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8") as _fh:
    PLUGIN_VERSION = json.load(_fh)["version"]


def task(i, run_id="r", **kw):
    t = {"type": "task", "run_id": run_id, "task_id": "t%d" % i, "tier": "T2", "model": "sonnet", "effort": "medium",
         "kind": "code", "verify_level": "code", "verify_evidence": "ok", "verify_pass": True, "attempts": 1,
         "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}, "review_outcome": "pass"}
    t.update(kw)
    return t


def run(run_id="r", **kw):
    r = {"type": "run", "run_id": run_id, "tasks": 0, "integration_pass": True,
         "plugin_version_at_start": "0.24.6", "plugin_version": "0.24.6"}
    r.update(kw)
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, rows, name="r.jsonl"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("\n".join(r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
        return p

    def cli(self, *args, script=SCRIPT, rc=0):
        r = subprocess.run([sys.executable, script] + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def report(self, rows):
        return json.loads(self.cli(self.write(rows), "--format", "json").stdout)


class ReviewRoundsTest(Base):
    def test_parse_and_rounds(self):
        self.assertEqual(metrics.parse_sbr("M2L5>M1L4>0"),
                         [{"C": 0, "H": 0, "M": 2, "L": 5}, {"C": 0, "H": 0, "M": 1, "L": 4}, dict.fromkeys("CHML", 0)])
        for bad in ("", "M2 L5", "X1", "M>", 3, None, "m2"):
            self.assertIsNone(metrics.parse_sbr(bad), bad)
        self.assertEqual(metrics.rounds_of({"review_rounds": 4}), 4)
        self.assertEqual(metrics.rounds_of({"severity_by_round": "M1>L1"}), 2)  # falls back to the rounds listed
        self.assertIsNone(metrics.rounds_of({"review_rounds": 1.5}))
        self.assertIsNone(metrics.rounds_of({"review_rounds": True}))

    def test_rework_counts_multi_round_and_section2_column(self):
        rows = [task(1, review_rounds=1), task(2, review_rounds=2, review_outcome="pass_with_fixes"),
                task(3, review_rounds=15), task(4, review_outcome="rework"), task(5), run(tasks=5)]
        q = self.report(rows)["quality"]["overall"]
        self.assertAlmostEqual(q["rework_rate"], 3 / 5)  # t2, t3 by rounds; t4 by outcome
        self.assertEqual(q["multi_round_n"], 1)
        self.assertAlmostEqual(q["review_rounds_coverage"], 3 / 5)
        self.assertEqual(q["reviewed_n"], 5)
        md = self.cli(self.write(rows)).stdout
        self.assertIn("| 返工率 | ≥3 轮任务数 | 合并通过率 |", md)
        # old data without review_rounds: same columns and rework rate as before
        old = [task(1), task(2, review_outcome="rework"), run(tasks=2)]
        self.assertNotIn("≥3 轮任务数", self.cli(self.write(old)).stdout)
        self.assertAlmostEqual(self.report(old)["quality"]["overall"]["rework_rate"], 0.5)

    def test_rework_in_flag_and_verify_level_groups(self):
        rep = self.report([task(1, review_rounds=3, flags=["rate_limited"]), task(2), run(tasks=2)])
        self.assertAlmostEqual(next(g for g in rep["by_flag"] if g["key"] == "rate_limited")["rework_rate"], 1.0)
        self.assertAlmostEqual(next(g for g in rep["by_verify_level"] if g["key"] == "code")["rework_rate"], 0.5)

    def test_severity_not_decreasing_signal(self):
        rows = [task(1, review_rounds=15, severity_by_round="M2L5>M1L4>H1M1>M1>L2"),
                task(2, review_rounds=3, severity_by_round="M2>M1>L3"),        # only 2 rounds with Medium
                task(3, review_rounds=4, severity_by_round="M1>L1>M1>M1"), run(tasks=3)]
        rep = self.report(rows)
        div = rep["review_divergence"]
        self.assertEqual([(d["task_id"], d["streak"]) for d in div], [("t1", 4)])
        sig = [s for s in rep["signals"] if "严重度不降" in s["message"]]
        self.assertEqual(len(sig), 1)
        self.assertEqual(sig[0]["scope"], "task r/t1")
        self.assertEqual(sig[0]["confidence"], "strong")
        self.assertIn("严重度不降", self.cli(self.write(rows)).stdout)

    def test_quality_guard_counts_rounds_only_when_both_sides_have_them(self):
        before = [task(i, run_id="a", review_outcome="pass") for i in range(5)] + [run("a", tasks=5, plugin_version_at_start="0.24.5")]
        after = [task(i, run_id="b", review_rounds=2) for i in range(5)] + [run("b", tasks=5)]
        runs, _ = metrics.load([self.write(before + after)])
        self.assertIsNone(metrics.quality_guard(runs, "0.24.6", None))  # the old side never recorded rounds
        before[0]["review_rounds"] = 1  # one of five is still not "recorded": the others' rounds stay unknown
        runs, _ = metrics.load([self.write(before + after)])
        self.assertIsNone(metrics.quality_guard(runs, "0.24.6", None))
        for t in before[:3]:
            t["review_rounds"] = 1
        runs, _ = metrics.load([self.write(before + after)])
        self.assertIsNotNone(metrics.quality_guard(runs, "0.24.6", None))

    def test_changelog_expression_on_review_rounds_coverage(self):
        rows = [task(i, review_rounds=1) for i in range(9)] + [task(9), run(tasks=10)]
        cl = os.path.join(self.tmp, "CHANGELOG.md")
        with open(cl, "w", encoding="utf-8") as fh:
            fh.write("## v0.24.6\n\n### x\n- **验收判定**：`quality.overall.review_rounds_coverage >= 0.9 n>=10`\n- **状态**：待验证\n")
        res = json.loads(self.cli(self.write(rows), "--check-changelog", cl, "--format", "json").stdout)
        self.assertEqual(res[0]["verdict"], "达到")
        self.assertEqual(res[0]["criteria"][0]["n"], 10)

    def test_anon_export_keeps_round_structure_only(self):
        rows = [task(1, review_rounds=3, severity_by_round="L5M2>M1>0"), task(2, severity_by_round="secret text"), run(tasks=2)]
        out = json.loads(self.cli(self.write(rows), "--export-anon", "--raw").stdout)
        ts = {t["task_id"]: t for t in out["records"] if t["type"] == "task"}
        self.assertEqual(ts["t1"]["severity_by_round"], "M2L5>M1>0")
        self.assertEqual(ts["t1"]["review_rounds"], 3)
        self.assertIsNone(ts["t2"]["severity_by_round"])


class CheckRunTest(Base):
    def test_clean_run_passes_and_version_is_written_only_on_request(self):
        # was test_clean_run_passes_and_fills_plugin_version: --check-run used to write the installed version by
        # itself, which re-labelled old runs as the current version (cross review 2026-12-15, C1)
        r = run(tasks=2)
        del r["plugin_version_at_start"]
        r["plugin_version"] = "unknown"
        p = self.write([task(1, review_rounds=1, severity_by_round="L1"), task(2), r], "r.jsonl")
        with open(p, "rb") as fh:
            before = fh.read()
        out = self.cli(self.tmp, "--check-run", "r", rc=1).stdout  # read-only: reported, not filled
        self.assertIn("版本未知", out)
        with open(p, "rb") as fh:
            self.assertEqual(fh.read(), before)
        out = self.cli(self.tmp, "--check-run", "r", "--fill-version", PLUGIN_VERSION).stdout
        self.assertIn("结论：通过", out)
        self.assertIn("plugin_version=%s" % PLUGIN_VERSION, out)
        with open(p, encoding="utf-8") as fh:
            rec = json.loads(fh.read().splitlines()[-1])
        self.assertEqual(rec["plugin_version"], PLUGIN_VERSION)
        self.assertEqual(rec["plugin_version_at_start"], PLUGIN_VERSION)
        # second run: nothing left to fill, still passes
        res = json.loads(self.cli(self.tmp, "--check-run", "r", "--format", "json").stdout)
        self.assertTrue(res["ok"])
        self.assertEqual(res["filled"], {})

    def test_each_defect_from_the_retro_is_listed(self):
        rows = [task(1, review_outcome="approved"),
                task(2, issues={"review": 3, "severity_max": "medium"},
                     independent_review={"ran": True, "trigger": "tier", "findings": 3, "major": 3}),
                task(3, review_rounds="many"), task(4, review_rounds=3, severity_by_round="M1>L1"),
                task(5, score={"scope": 3}, issues={"review": 0, "blocker": 1}),
                run(tasks=10, capability_gaps=[{"kind": "network", "status": "resolved"}])]
        r = self.cli(self.write(rows), "--check-run", "r", "--format", "json", rc=1)
        probs = "\n".join(json.loads(r.stdout)["problems"])
        for must in ('review_outcome="approved"', "未知键 capability_gaps[].status", "tasks=10，实际 task 行 5 条",
                     "independent_review.major=3", 'issues.severity_max="medium"', 'review_rounds="many"',
                     "severity_by_round 有 2 轮，review_rounds=3", "score.scope=3", "未知键 issues.blocker"):
            self.assertIn(must, probs)

    def test_missing_run_line_corrupt_lines_and_unknown_run(self):
        self.write([task(1), "{broken"], "r.jsonl")
        probs = "\n".join(json.loads(self.cli(self.tmp, "--check-run", "r", "--format", "json", rc=1).stdout)["problems"])
        self.assertIn("缺 run 行", probs)
        self.assertIn("损坏行 1 条", probs)
        self.assertIn("没有找到 run zz", self.cli(self.tmp, "--check-run", "zz", rc=1).stdout)

    def test_no_installed_version_is_reported(self):
        bare = os.path.join(self.tmp, "bare", "skills", "hq", "scripts")
        os.makedirs(bare)
        shutil.copy(SCRIPT, bare)
        r = run(tasks=1)
        del r["plugin_version"], r["plugin_version_at_start"]
        self.write([task(1), r], "r.jsonl")
        out = self.cli(os.path.join(self.tmp, "r.jsonl"), "--check-run", "r", script=os.path.join(bare, "metrics.py"), rc=1).stdout
        self.assertIn("找不到已安装版本", out)
        # an install.sh copy carries .hq-install.json next to SKILL.md: the check names that version but, being
        # read-only, still does not write it (it used to); writing takes the explicit --fill-version
        with open(os.path.join(self.tmp, "bare", "skills", "hq", ".hq-install.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "hq", "version": "0.30.1"}, fh)
        out = self.cli(os.path.join(self.tmp, "r.jsonl"), "--check-run", "r", script=os.path.join(bare, "metrics.py"), rc=1).stdout
        self.assertIn("当前已安装版本是 0.30.1", out)
        self.assertNotIn("已写入", out)
        out = self.cli(os.path.join(self.tmp, "r.jsonl"), "--check-run", "r", "--fill-version", "0.30.1",
                       script=os.path.join(bare, "metrics.py")).stdout
        self.assertIn("plugin_version=0.30.1", out)


if __name__ == "__main__":
    unittest.main()
