"""2026-12-27 复盘（v0.27.1–v0.30.0，项目 x-argus）的回归用例。

- 手填审核字段绕过 finish 的强拦截：11 个多轮任务（2–21 轮）误记 pass，12 个任务漏记 49 项 Critical/High；
- 发散型返工没有实时告警，单任务连续补丁 21 轮；
- 质量护栏把必然 0 返工的审核任务算进分母、也不看宿主，纯记录类改动被误判“未达到”；
- 登记缺 project/host、收口缺 capability_gaps 只提醒，缺漏照样发生。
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

RID = "20261227-1000-demo"
HEAD = {"project": "demo", "host": "antigravity", "base": "main"}


def judgement(tid, **kw):
    j = {"task_id": tid, "verify_pass": True, "verify_evidence": "unittest ok", "review_outcome": "pass",
         "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
         "user_corrections": 0, "drift": False}
    j.update(kw)
    return j


def issues(sev, n=1):
    return {"review": n, "integration": 0, "user": 0, "severity_max": sev}


def ir(findings, major):
    return {"ran": True, "trigger": "tier", "reviewer": "s-review", "findings": findings, "major": major}


def row(tid="t1", **kw):
    """A clean metrics task row; None drops a field."""
    t = dict(judgement(tid), type="task", run_id="r", kind="code", risk="low", tier="T2", host="antigravity",
             model="opus", effort="low", channel="A", verify_level="code", attempts=1)
    t.update(kw)
    return {k: v for k, v in t.items() if v is not None}


class RecordCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.runs = os.path.join(self.tmp, ".hq", "runs")

    def rec(self, cmd, doc=None, rc=0, *extra):
        args = [sys.executable, os.path.join(SCRIPTS, "record.py"), cmd, "--runs", self.runs, "--run", RID, *extra]
        if doc is not None:
            args += ["--file", "-"]
        r = subprocess.run(args, capture_output=True, text=True, input=json.dumps(doc) if doc is not None else None)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else r.stderr

    def register(self, *tids, rc=0, head=HEAD, **kw):
        tasks = [dict({"task_id": t, "title": t, "kind": "code", "risk": "low", "tier": "T2", "channel": "A",
                       "verify_level": "code", "owns": ["src/%s/**" % t], "acceptance": "x"}, **kw) for t in tids]
        return self.rec("register", dict(head, tasks=tasks), rc)

    def finish(self, *entries, rc=0):
        return self.rec("finish", list(entries), rc)

    def review_file(self, tid, *rounds):
        d = os.path.join(self.tmp, ".hq", "reviews")
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, tid + ".json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump({"independent": True, "trigger": "tier", "reviewer": "s-review",
                       "rounds": [{"findings": [{"severity": s} for s in r]} for r in rounds]}, fh)
        return p

    def written(self):
        p = os.path.join(self.runs, RID + ".jsonl")
        with open(p, encoding="utf-8") as fh:
            return [d for d in map(json.loads, fh) if d["type"] == "task"]


class HandFilledReviewIsHeldToTheSameRule(RecordCase):
    def refused(self, **kw):
        for out in ("pass", "pass_with_fixes"):
            d = self.finish(judgement("t1", review_outcome=out, **kw), rc=1)
            hits = [p for p in d["problems"] if "禁止记 review_outcome" in p]
            self.assertEqual(len(hits), 1, d["problems"])
        self.assertEqual(self.written(), [])

    def test_two_rounds_cannot_pass(self):
        self.register("t1")
        self.refused(review_rounds=2)

    def test_rounds_known_only_from_severity_by_round_cannot_pass(self):
        self.register("t1")
        self.refused(severity_by_round="L1>0")

    def test_critical_or_high_cannot_pass(self):
        self.register("t1")
        self.refused(review_rounds=1, severity_by_round="H1", issues=issues("major"))

    def test_independent_major_cannot_pass(self):
        self.register("t1")
        self.refused(review_rounds=1, independent_review=ir(1, 1), issues=issues("major"))

    def test_one_round_without_major_still_passes(self):
        self.register("t1")
        self.finish(judgement("t1", review_outcome="pass_with_fixes", review_rounds=1, severity_by_round="M1L2",
                              independent_review=ir(3, 0), issues=issues("minor", 3)))
        self.assertEqual(len(self.written()), 1)

    def test_rework_is_written_and_reminds_of_attempts(self):
        self.register("t1")
        d = self.finish(judgement("t1", review_outcome="rework", review_rounds=2))
        self.assertTrue(any("attempts=1" in w for w in d["warnings"]), d)
        self.rec("register", None, 0, "--retry", "t1")
        d = self.finish(judgement("t1", review_outcome="rework", review_rounds=2))
        self.assertFalse(any("attempts=1" in w for w in d.get("warnings", [])), d)

    def test_review_file_left_out_is_pointed_at(self):
        self.register("t1", "t2")
        p = self.review_file("t1", ["Low"])
        d = self.finish(judgement("t1", issues=issues("minor")), judgement("t2"))
        hits = [w for w in d["warnings"] if ".hq/reviews/" in w]
        self.assertEqual(len(hits), 1, d["warnings"])
        self.assertIn("t1", hits[0])
        d = self.finish(judgement("t1", review=p, issues=issues("minor")))
        self.assertFalse(any(".hq/reviews/" in w for w in d.get("warnings", [])), d)

    def test_single_letter_severities_are_read(self):
        self.register("t1")
        p = self.review_file("t1", ["C", "h", "M", "l"])
        self.finish(judgement("t1", review=p, review_outcome="rework", issues=issues("major", 4)))
        got = self.written()[-1]
        self.assertEqual(got["severity_by_round"], "C1H1M1L1")
        self.assertEqual(got["independent_review"]["major"], 2)


CONFLICTS = {
    "severity_max": row(review_outcome="rework", severity_by_round="H1", issues=issues("minor")),
    "major": row(review_outcome="rework", severity_by_round="C1H2>0", independent_review=ir(3, 1), issues=issues("major")),
    "findings": row(review_outcome="rework", severity_by_round="M2L3>M1", independent_review=ir(5, 0), issues=issues("minor")),
    "multi_round_pass": row(review_outcome="pass", severity_by_round="M1>0", issues=issues("minor")),
    "major_pass": row(review_outcome="pass_with_fixes", severity_by_round="H1", issues=issues("major")),
}
CLEAN = {
    "rework": row(review_outcome="rework", severity_by_round="H1M1>L1", review_rounds=2, attempts=2,
                  independent_review=ir(3, 1), issues=issues("major")),
    "one_round": row(review_outcome="pass_with_fixes", severity_by_round="M1L1", independent_review=ir(2, 0),
                     issues=issues("minor")),
    "not_independent": row(review_outcome="rework", severity_by_round="H1", issues=issues("major")),
    "only_low_rounds": row(review_outcome="pass", severity_by_round="L1>0", issues=issues("minor")),
    "no_review_fields": row(),
}


class CrossFieldContradictions(unittest.TestCase):
    def lint(self, t):
        res = metrics.lint_runs({"r": {"run": {"type": "run", "project": "p"}, "tasks": [t], "merges": []}}, 0)
        return [w for w in res["warnings"] if w["kind"] == "review_conflict"]

    def test_check_task_reports_each(self):
        for name, t in CONFLICTS.items():
            with self.subTest(name):
                self.assertEqual(len(metrics.check_task(t)), 1, metrics.check_task(t))

    def test_lint_reports_each(self):
        for name, t in CONFLICTS.items():
            with self.subTest(name):
                got = self.lint(t)
                self.assertEqual([w["task_id"] for w in got], ["t1"], got)

    def test_consistent_records_are_quiet(self):
        for name, t in CLEAN.items():
            with self.subTest(name):
                self.assertEqual(metrics.check_task(t), [])
                self.assertEqual(self.lint(t), [])


class DivergenceAlert(RecordCase):
    def alerts(self, sbr):
        n = len(sbr.split(">"))
        sev = "major" if set(sbr) & set("CH") else "minor"
        d = self.finish(judgement("t1", review_outcome="rework", review_rounds=n, severity_by_round=sbr, issues=issues(sev)))
        self.assertEqual([a for a in self.rec("status")["alerts"]], d["alerts"])
        return [a for a in d["alerts"] if a["kind"] == "review_divergence"]

    def test_three_rounds_in_a_row_with_medium_or_above(self):
        self.register("t1")
        got = self.alerts("H1>M2>C1L1")
        self.assertEqual([(a["task_id"], a["value"]) for a in got], [("t1", 3)])
        self.assertIn("根因", got[0]["text"])

    def test_quiet_when_not_three_in_a_row(self):
        self.register("t1")
        for sbr in ("M1>M1", "M1>L2>M1>M1", "L1>L1>L1"):
            with self.subTest(sbr):
                self.assertEqual(self.alerts(sbr), [])


def runs_of(pre, post):
    """{rid: run} with `pre` tasks under 0.1.0 and `post` under 0.2.0."""
    return {v: {"run": {"plugin_version": v}, "tasks": ts, "merges": []} for v, ts in (("0.1.0", pre), ("0.2.0", post))}


def batch(n_ok, n_rework, **kw):
    return [row("a%d" % i, **kw) for i in range(n_ok)] + \
           [row("b%d" % i, review_outcome="rework", **kw) for i in range(n_rework)]


class QualityGuardPopulation(unittest.TestCase):
    def guard(self, pre, post):
        return metrics.quality_guard(runs_of(pre, post), "0.2.0", None)

    def test_dropping_review_tasks_is_not_a_quality_loss(self):
        self.assertIsNone(self.guard(batch(4, 6) + batch(30, 0, kind="review"), batch(4, 6)))

    def test_same_host_rise_stays_strong(self):
        g = self.guard(batch(10, 0), batch(1, 9))
        self.assertTrue(g["strong"])
        self.assertEqual((g["before"], g["after"]), ([0, 10, 10], [9, 10, 10]))

    def test_no_host_in_common_is_only_watched(self):
        g = self.guard(batch(10, 0, host="claude-code"), batch(1, 9))
        self.assertFalse(g["strong"])
        self.assertIn("跨宿主基线不可直接对比，请人工核对", g["text"])

    def test_one_shared_host_or_an_unknown_host_stays_strong(self):
        for pre in (batch(5, 0, host="claude-code") + batch(5, 0), batch(10, 0, host=None)):
            g = self.guard(pre, batch(1, 9))
            self.assertTrue(g["strong"])
            self.assertNotIn("跨宿主", g["text"])

    def test_rounds_recorded_only_on_review_tasks_do_not_count_as_recorded(self):
        pre = batch(10, 0) + batch(5, 0, kind="review", review_rounds=1)
        self.assertIsNone(self.guard(pre, batch(10, 0, review_rounds=2)))

    def test_changelog_entry_is_not_failed_across_hosts(self):
        text = ("# 更新记录\n\n## v0.2.0（2026-12-27）\n\n### 甲\n- **验收判定**：`overview.tasks >= 1 n>=1 since=0.2.0`\n"
                "- **验证方式**：指标\n- **状态**：待验证\n")
        with tempfile.NamedTemporaryFile("w", suffix=".md", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            e = metrics.check_changelog(fh.name, runs_of(batch(10, 0, host="claude-code"), batch(1, 9)), 0)[0]
        self.assertIsNone(e["quality_guard"])
        self.assertIn("跨宿主", e["quality_watch"])
        self.assertEqual((e["verdict"], e["status_changed"]), ("样本不足", False))


class RunMetadataIsRequired(RecordCase):
    CLOSE = {"goal": "demo", "integration_pass": True, "plugin_version": "0.30.0"}

    def test_register_without_project_or_host_writes_nothing(self):
        for key in ("project", "host"):
            for bad in (None, " "):
                with self.subTest(key=key, bad=bad):
                    err = self.register("t1", rc=2, head=dict(HEAD, **{key: bad}))
                    self.assertIn(key, err)
                    self.assertFalse(os.path.exists(self.runs))

    def test_later_batches_reuse_the_registered_ones(self):
        self.register("t1")
        self.register("t2", head={})
        self.assertEqual(self.rec("show")["project"], "demo")

    def test_close_without_capability_gaps_fails_until_written(self):
        self.register("t1")
        self.finish(judgement("t1"))
        for doc in (self.CLOSE, dict(self.CLOSE, capability_gaps=None)):
            d = self.rec("close", doc, 1)
            self.assertFalse(d["ok"])
            self.assertTrue(any("capability_gaps" in p for p in d["problems"]), d)
        d = self.rec("close", dict(self.CLOSE, capability_gaps=[]))
        self.assertEqual((d["ok"], d["problems"]), (True, []))


if __name__ == "__main__":
    unittest.main()
