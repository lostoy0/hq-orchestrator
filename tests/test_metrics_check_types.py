"""C4 of the 2026-12-15 cross review (.hq/retro/2026-12-15-cross-review.md, CX-22, AG-08, A-05).

--check-run used to check enum values and the keys of nested objects only. Booleans written as strings, negative
counts, a pass without evidence, a high-level task nobody reviewed and a found issue pointing at a task that is not
in the run all passed. It now checks every field against a type and range table and checks that references point
at tasks of the same run.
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


def task(tid="t1", run_id="r1", **kw):
    t = {"type": "task", "run_id": run_id, "task_id": tid, "kind": "code", "risk": "low", "tier": "T2",
         "model": "sonnet", "effort": "medium", "channel": "A", "verify_level": "code", "verify_evidence": "ok",
         "verify_pass": True, "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
         "review_outcome": "pass", "attempts": 1}
    t.update(kw)
    return {k: v for k, v in t.items() if v != "__DEL__"}


def run(run_id="r1", **kw):
    r = {"type": "run", "run_id": run_id, "tasks": 1, "integration_pass": True,
         "plugin_version_at_start": "0.24.6", "plugin_version": "0.24.6"}
    r.update(kw)
    return {k: v for k, v in r.items() if v != "__DEL__"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, rows, name="r1.jsonl"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n" for r in rows))
        return p

    def check(self, rows, rid="r1"):
        self.write(rows)
        r = subprocess.run([sys.executable, SCRIPT, self.tmp, "--check-run", rid, "--format", "json"],
                           capture_output=True, text=True)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual(r.returncode, 0 if res["ok"] else 1)
        return res

    def problems(self, rows, rid="r1"):
        return self.check(rows, rid)["problems"]

    def assertFlags(self, rows, *frags, rid="r1"):
        ps = self.problems(rows, rid)
        for frag in frags:
            self.assertTrue(any(frag in p for p in ps), "%r not in %s" % (frag, ps))
        return ps


class CleanRecordsStillPass(Base):
    def test_complete_run_passes(self):
        rows = [task("t1", est_min=10, actual_min=8, tokens=1200, cost_usd=0.4, tier_score=4, handoffs=0,
                     checkpoints=0, derived_tasks=0, user_corrections=0, drift=False, scope_violation=False,
                     user_manual_adjust=False, review_wait_min=3, review_rounds=1, notes="", drift_note="",
                     tier_changes=[{"from": "T1", "to": "T2", "reason": "卡住"}], flags=["rate_limited"],
                     score={"scope": 1, "ambiguity": 1, "context": 1, "risk": 0, "verify": 1}),
                task("t2", kind="review", found_issues=[{"severity": "minor", "origin_task_id": "t1"}]),
                run(tasks=2, wall_min=30, critical_path_min=20, max_concurrency=2, throttle_events=0,
                    started_at="2026-12-01T10:00:00Z", ended_at="2026-12-01T10:30:00Z", project="p",
                    capability_gaps=[{"kind": "network", "task_id": "t2", "remedy": "env_change",
                                      "resolved_by": "user", "degraded": False, "user_accepted": None}])]
        res = self.check(rows)
        self.assertTrue(res["ok"], res["problems"])

    def test_nulls_are_allowed(self):
        rows = [task("t1", tokens=None, cost_usd=None, est_min=None, actual_min=None, drift=None, notes=None),
                run(wall_min=None, integration_pass=None)]
        self.assertTrue(self.check(rows)["ok"])


class Types(Base):
    def test_booleans_written_as_strings_or_numbers(self):  # CX-22, A-05(a)
        rows = [task(drift="true", scope_violation="yes", user_manual_adjust=1),
                run(integration_pass="true", capability_gaps=[{"kind": "network", "degraded": "true",
                                                               "user_accepted": False}])]
        self.assertFlags(rows, "drift=\"true\"", "scope_violation=\"yes\"", "user_manual_adjust=1",
                         "integration_pass=\"true\"", "capability_gaps[0].degraded=\"true\"")

    def test_numbers_written_as_strings(self):  # A-05(a)
        rows = [task(est_min="15", actual_min="22", tokens="180k", cost_usd="0.85", attempts="1",
                     issues={"review": "3", "integration": "abc", "user": 0, "severity_max": "minor"},
                     independent_review={"ran": "true", "trigger": "lines", "findings": "5", "major": "1"}),
                run(wall_min="60", max_concurrency="3")]
        self.assertFlags(rows, "est_min=\"15\"", "actual_min=\"22\"", "tokens=\"180k\"", "cost_usd=\"0.85\"",
                         "attempts=\"1\"", "issues.review=\"3\"", "issues.integration=\"abc\"",
                         "independent_review.ran=\"true\"", "independent_review.findings=\"5\"",
                         "wall_min=\"60\"", "max_concurrency=\"3\"")

    def test_negative_and_out_of_range(self):  # AG-08 #4, A-05(a)
        rows = [task(est_min=-10, actual_min=-5, tokens=-1, cost_usd=-3.5, attempts=0, tier_score=99,
                     issues={"review": -5, "integration": 0, "user": 0, "severity_max": "none"})]
        self.assertFlags(rows + [run()], "est_min=-10", "actual_min=-5", "tokens=-1", "cost_usd=-3.5", "attempts=0",
                         "tier_score=99", "issues.review=-5")

    def test_boolean_attempts(self):  # AG-08: True == 1 in Python
        self.assertFlags([task(attempts=True), run()], "attempts=true")

    def test_fractional_counts(self):
        self.assertFlags([task(attempts=1.5, handoffs=0.5), run(tasks=1.5)], "attempts=1.5", "handoffs=0.5", "tasks=1.5")

    def test_text_fields_must_be_text(self):
        self.assertFlags([task(model=3, verify_evidence=["ok"], notes={"x": 1}), run(project=1)],
                         "model=3", "verify_evidence=[\"ok\"]", "notes=", "project=1")

    def test_timestamps(self):  # A-05(a): "昨天下午", a date in 2099, ended before it started
        self.assertFlags([task(), run(started_at="昨天下午", ended_at="2099-01-01T00:00:00Z")],
                         "started_at=\"昨天下午\"", "ended_at=\"2099-01-01T00:00:00Z\"")
        self.assertFlags([task(), run(started_at="2026-12-01T11:00:00Z", ended_at="2026-12-01T10:00:00Z")],
                         "ended_at 早于 started_at")

    def test_merge_records(self):
        rows = [task(), run(), {"type": "merge", "run_id": "r1", "group_seq": 1, "shards": ["t1"], "verify_runs": -1,
                                "full_test": "yes", "pass": 1}]
        self.assertFlags(rows, "verify_runs=-1", "full_test=\"yes\"", "pass=1")

    def test_task_without_task_id(self):  # A-05(b)
        self.assertFlags([task(task_id="__DEL__"), run()], "没有 task_id")

    def test_misspelled_type(self):  # A-05(c)
        rows = [{"type": "Task", "run_id": "r1", "task_id": "t1", "review_outcome": "rework"},
                {"run_id": "r1", "task_id": "t2", "review_outcome": "rework"}, task("t3"), run()]
        ps = self.assertFlags(rows, "type=\"Task\"", "没有 type")
        # an old monitor record is not a problem
        self.assertTrue(self.check([task(), run(), {"type": "monitor", "run_id": "r1"}])["ok"])
        self.assertEqual(len([p for p in ps if "type" in p]), 2)


class CrossField(Base):
    def test_pass_without_evidence(self):  # CX-22, AG-08 #4
        self.assertFlags([task(verify_evidence=""), run()], "没有 verify_evidence")
        self.assertFlags([task(verify_evidence="__DEL__"), run()], "没有 verify_evidence")
        self.assertTrue(self.check([task(verify_pass=False, verify_evidence="", review_outcome="rework",
                                         attempts=2), run()])["ok"])

    def test_review_pass_with_failed_verification(self):  # CX-22
        self.assertFlags([task(verify_pass=False, verify_evidence="2 failed"), run()], "verify_pass=false")

    def test_high_level_task_without_independent_review(self):  # CX-22
        self.assertFlags([task(verify_level="high"), run()], "独立审核")
        self.assertFlags([task(risk="high", verify_level="high", independent_review={"ran": False, "trigger": "high"}),
                          run()], "独立审核")
        ok = task(risk="high", verify_level="high", independent_review={"ran": True, "trigger": "high", "findings": 0,
                                                                          "major": 0})
        self.assertTrue(self.check([ok, run()])["ok"])

    def test_skipped_review_is_a_problem(self):
        self.assertFlags([task(independent_review={"ran": False, "trigger": "lines"}), run()], "ran=false")

    def test_codex_bad_run(self):  # CX-22: repro/codex/metrics/bad.jsonl
        rows = [{"type": "task", "run_id": "bad", "task_id": "t1", "project": "shop", "kind": "code", "model": "model",
                 "tier": "T3", "effort": "high", "risk": "high", "verify_level": "high", "verify_evidence": "failed",
                 "verify_pass": False, "attempts": 1, "review_outcome": "pass",
                 "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
                 "independent_review": {"ran": False, "trigger": "high"}, "review_rounds": 3,
                 "severity_by_round": "M3>M2>M1"},
                {"type": "run", "run_id": "bad", "tasks": 1, "plugin_version_at_start": "0.24.6",
                 "plugin_version": "0.24.6", "project": "shop",
                 "capability_gaps": [{"kind": "network", "degraded": "true", "user_accepted": False}]}]
        res = self.check(rows, "bad")
        self.assertFalse(res["ok"])
        self.assertGreaterEqual(len(res["problems"]), 3, res["problems"])

    def test_antigravity_bad_run(self):  # AG-08 #4: repro/antigravity/run_bad.jsonl
        rows = [{"type": "task", "run_id": "r-bad", "task_id": "t1", "kind": "code", "risk": "low", "tier": "T1",
                 "tier_score": 999, "score": {"scope": 0, "ambiguity": 0, "context": 0, "risk": 0, "verify": 0},
                 "model": "sonnet", "effort": "BOGUS_EFFORT", "channel": "A", "est_min": 10, "actual_min": 500,
                 "attempts": True, "verify_level": "code", "verify_evidence": "", "verify_pass": True,
                 "issues": {"review": -5, "integration": "abc", "user": 0, "severity_max": "none"},
                 "review_outcome": "pass"},
                {"type": "run", "run_id": "r-bad", "tasks": 1, "wall_min": 5, "max_concurrency": 1,
                 "integration_pass": True, "plugin_version_at_start": "0.24.6", "plugin_version": "0.24.6"}]
        res = self.check(rows, "r-bad")
        self.assertFalse(res["ok"])
        txt = "\n".join(res["problems"])
        for frag in ("tier_score=999", "attempts=true", "没有 verify_evidence", "issues.review=-5",
                     "issues.integration=\"abc\""):
            self.assertIn(frag, txt)
        # actual_min 500 against wall_min 5 is a reminder (the report already marks the run contradictory)
        self.assertTrue(any("actual_min" in w and "wall_min" in w for w in res["warnings"]), res["warnings"])
        # effort is an open string (hosts name their own levels): not checked against a list
        self.assertNotIn("BOGUS_EFFORT", txt)


class References(Base):
    def test_found_issue_pointing_outside_the_run(self):  # A-05(d): the real trim run, origin p3 never recorded
        rows = [task("p1"), task("p2"), task("p4", kind="review",
                                             found_issues=[{"severity": "major", "origin_task_id": "p3"},
                                                           {"severity": "minor", "origin_task_id": "p1"}]),
                run(tasks=3)]
        self.assertFlags(rows, "origin_task_id=\"p3\"")

    def test_found_issue_pointing_at_itself(self):
        rows = [task("t1", kind="review", found_issues=[{"severity": "minor", "origin_task_id": "t1"}]), run()]
        self.assertFlags(rows, "origin_task_id=\"t1\"")

    def test_found_issue_without_origin_is_a_reminder(self):
        rows = [task("t1", kind="review", found_issues=[{"severity": "major"}]), run()]
        res = self.check(rows)
        self.assertTrue(res["ok"], res["problems"])
        self.assertTrue(any("origin_task_id" in w for w in res["warnings"]), res["warnings"])

    def test_capability_gap_and_resplit_references(self):
        rows = [task("t1", resplit_from="t9"), run(capability_gaps=[{"kind": "network", "task_id": "t7"}])]
        self.assertFlags(rows, "resplit_from=\"t9\"", "capability_gaps[0].task_id=\"t7\"")
        rows = [task("t1"), task("t2", resplit_from="t1"), run(tasks=2, capability_gaps=[{"kind": "network",
                                                                                         "task_id": None}])]
        self.assertTrue(self.check(rows)["ok"])


class SchemaDocListsTheTable(unittest.TestCase):
    def test_every_checked_field_is_documented(self):
        with open(os.path.join(ROOT, "skills", "hq", "references", "metrics-schema.md"), encoding="utf-8") as fh:
            doc = fh.read()
        for k in list(metrics.TASK_FIELD_TYPES) + list(metrics.RUN_FIELD_TYPES):
            self.assertIn(k, doc, k)


if __name__ == "__main__":
    unittest.main()
