"""metrics.py --lint: data-hygiene warnings across runs (2026-12-17 retro item 5).

Checks:
1. tasks with tier_score but missing/empty score;
2. invalid enum values on task.{risk,kind,verify_level,review_outcome} and run.capability_gaps.{kind,remedy,resolved_by};
3. origin_task_id referenced by found_issues lacking independent_review (ran=true) or mismatching findings/major counts;
4. corrupt JSONL lines and key fields with <50% coverage.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py")


def task(rid="r1", tid="t1", **kw):
    t = {
        "type": "task", "run_id": rid, "task_id": tid,
        "kind": "code", "risk": "low", "tier": "T2", "tier_score": 4,
        "score": {"scope": 1, "ambiguity": 1, "context": 1, "risk": 0, "verify": 1},
        "model": "sonnet", "effort": "medium", "channel": "A", "host": "antigravity",
        "verify_level": "code", "verify_evidence": "pytest 12 passed", "verify_pass": True,
        "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
        "review_outcome": "pass", "attempts": 1,
    }
    t.update(kw)
    return {k: v for k, v in t.items() if v != "__DEL__"}


def runrec(rid="r1", **kw):
    r = {
        "type": "run", "run_id": rid, "project": "p", "tasks": 1, "integration_pass": True,
        "plugin_version_at_start": "0.25.1", "plugin_version": "0.25.1",
        "started_at": "2026-12-17T01:00:00Z", "ended_at": "2026-12-17T01:30:00Z",
    }
    r.update(kw)
    return {k: v for k, v in r.items() if v != "__DEL__"}


class MetricsLintTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, rows, name="r1.jsonl"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n" for r in rows))
        return p

    def lint(self, *extra, fmt="json"):
        args = [sys.executable, SCRIPT, self.tmp, "--lint", *extra]
        if fmt:
            args += ["--format", fmt]
        p = subprocess.run(args, capture_output=True, text=True)
        return p, (json.loads(p.stdout) if fmt == "json" and p.stdout.strip() else p.stdout)

    def test_clean_records_pass(self):
        rows = [
            task("r1", "t1", verify_level="high", risk="high",
                 independent_review={"ran": True, "trigger": "high", "findings": 2, "major": 1},
                 issues={"review": 0, "integration": 0, "user": 0, "severity_max": "major"},
                 review_outcome="rework", review_rounds=2, attempts=2),
            task("r1", "rv1", kind="review", verify_level="doc", verify_pass=True,
                 found_issues=[{"severity": "minor", "origin_task_id": "t1"},
                               {"severity": "major", "origin_task_id": "t1"}]),
            runrec("r1", tasks=2, capability_gaps=[
                {"kind": "local", "task_id": "t1", "remedy": "handoff_local", "resolved_by": "local_session",
                 "degraded": False, "user_accepted": None},
            ]),
        ]
        self.write(rows)
        p, res = self.lint()
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        self.assertTrue(res["ok"])
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["corrupt_lines"], 0)
        self.assertEqual(res["key_sparse"], [])
        p_md, md = self.lint(fmt="md")
        self.assertEqual(p_md.returncode, 0, p_md.stderr)
        self.assertIn("通过", md)

    def test_missing_score_when_tier_score_present(self):
        rows = [
            task("r1", "t1", tier_score=5, score="__DEL__"),
            task("r1", "t2", tier_score=4, score=None),
            task("r1", "t3", tier_score=3, score={}),
            task("r1", "t4", tier_score=2),
            task("r1", "t5", tier_score="__DEL__", score="__DEL__"),
            runrec("r1", tasks=5),
        ]
        self.write(rows)
        p, res = self.lint()
        self.assertEqual(p.returncode, 1)
        self.assertFalse(res["ok"])
        ms = [w for w in res["warnings"] if w["kind"] == "missing_score"]
        self.assertEqual([w["task_id"] for w in ms], ["t1", "t2", "t3"])

    def test_invalid_enums_on_task_and_capability_gaps(self):
        rows = [
            task("r1", "t1", risk="medium", kind="coding", verify_level="unit", review_outcome="passed"),
            task("r1", "t2", risk="med", kind="code", verify_level="code", review_outcome="pass"),
            runrec("r1", tasks=2, capability_gaps=[
                {"kind": "vpn", "task_id": "t2", "remedy": "manual_fix", "resolved_by": "user_local_run",
                 "degraded": False, "user_accepted": None},
                {"kind": "other", "task_id": None, "remedy": "other", "resolved_by": "other",
                 "degraded": False, "user_accepted": None},
            ]),
        ]
        self.write(rows)
        p, res = self.lint()
        self.assertEqual(p.returncode, 1)
        enums = [w for w in res["warnings"] if w["kind"] == "invalid_enum"]
        fields = {w["field"] for w in enums}
        self.assertEqual(fields, {
            "risk", "kind", "verify_level", "review_outcome",
            "capability_gaps[0].kind", "capability_gaps[0].remedy", "capability_gaps[0].resolved_by",
        })
        p_md, md = self.lint(fmt="md")
        self.assertEqual(p_md.returncode, 1)
        self.assertIn("medium", md)
        self.assertIn("user_local_run", md)

    def test_found_issues_vs_independent_review(self):
        rows = [
            # m2-w0: missing independent_review completely
            task("r2", "m2-w0"),
            # m2-w1a: independent_review.ran is false
            task("r2", "m2-w1a", independent_review={"ran": False, "trigger": "high", "findings": 1, "major": 0}),
            # m2-w1c: findings mismatch (6 vs 5)
            task("r2", "m2-w1c", independent_review={"ran": True, "trigger": "high", "findings": 6, "major": 2}),
            # m2-w2a: major mismatch across two reviewers (1 vs 2)
            task("r2", "m2-w2a", independent_review={"ran": True, "trigger": "high", "findings": 3, "major": 1}),
            # m2-w2b: exact match across two reviewers (2 findings, 1 major) -> clean
            task("r2", "m2-w2b", independent_review={"ran": True, "trigger": "high", "findings": 2, "major": 1}),
            task("r2", "m2-r1", kind="review", verify_level="doc", found_issues=[
                {"severity": "minor", "origin_task_id": "m2-w0"},
                {"severity": "major", "origin_task_id": "m2-w0"},
                {"severity": "minor", "origin_task_id": "m2-w1a"},
                {"severity": "major", "origin_task_id": "m2-w1c"},
                {"severity": "major", "origin_task_id": "m2-w1c"},
                {"severity": "minor", "origin_task_id": "m2-w1c"},
                {"severity": "minor", "origin_task_id": "m2-w1c"},
                {"severity": "minor", "origin_task_id": "m2-w1c"},
                {"severity": "minor", "origin_task_id": "m2-w2a"},
                {"severity": "major", "origin_task_id": "m2-w2a"},
                {"severity": "minor", "origin_task_id": "m2-w2b"},
            ]),
            task("r2", "m2-r2", kind="review", verify_level="doc", found_issues=[
                {"severity": "major", "origin_task_id": "m2-w2a"},
                {"severity": "major", "origin_task_id": "m2-w2b"},
            ]),
            runrec("r2", tasks=7),
        ]
        self.write(rows, "r2.jsonl")
        p, res = self.lint()
        self.assertEqual(p.returncode, 1)
        rm = [w for w in res["warnings"] if w["kind"] == "review_mismatch"]
        tids = [w["task_id"] for w in rm]
        self.assertEqual(tids, ["m2-w0", "m2-w1a", "m2-w1c", "m2-w2a"])
        self.assertNotIn("m2-w2b", tids)
        by_tid = {w["task_id"]: w["message"] for w in rm}
        self.assertIn("independent_review", by_tid["m2-w0"])
        self.assertIn("independent_review", by_tid["m2-w1a"])
        self.assertIn("6", by_tid["m2-w1c"])
        self.assertIn("5", by_tid["m2-w1c"])
        self.assertIn("2", by_tid["m2-w2a"])

    def test_corrupt_lines_and_key_sparse(self):
        rows = [
            "{not valid json",
            task("r1", "t1", verify_evidence="__DEL__", issues="__DEL__", review_outcome="__DEL__"),
            runrec("r1", tasks=1),
        ]
        self.write(rows)
        p, res = self.lint()
        self.assertEqual(p.returncode, 1)
        self.assertEqual(res["corrupt_lines"], 1)
        self.assertEqual(sorted(res["key_sparse"]), ["issues", "review_outcome", "verify_evidence"])
        kinds = {w["kind"] for w in res["warnings"]}
        self.assertIn("corrupt_lines", kinds)
        self.assertIn("key_sparse", kinds)

    def test_lint_is_read_only_and_supports_filters(self):
        p1 = self.write([task("r1", "t1", tier_score=4, score="__DEL__"), runrec("r1", project="p1", tasks=1)], "r1.jsonl")
        p2 = self.write([task("r2", "t2"), runrec("r2", project="p2", tasks=1)], "r2.jsonl")

        def digest(path):
            with open(path, "rb") as fh:
                return hashlib.sha256(fh.read()).hexdigest()

        before = {p: digest(p) for p in (p1, p2)}
        p_ok, res_ok = self.lint("--project", "p2")
        self.assertEqual(p_ok.returncode, 0)
        self.assertTrue(res_ok["ok"])
        p_bad, res_bad = self.lint("--project", "p1")
        self.assertEqual(p_bad.returncode, 1)
        self.assertEqual(res_bad["counts"]["missing_score"], 1)
        after = {p: digest(p) for p in (p1, p2)}
        self.assertEqual(before, after)
        # Mutual exclusion with --start-run
        err = subprocess.run([sys.executable, SCRIPT, self.tmp, "--start-run", "r3", "--lint"],
                             capture_output=True, text=True)
        self.assertEqual(err.returncode, 2)


if __name__ == "__main__":
    unittest.main()
