"""2026-12-31 复盘（v0.35.0，项目 x-texas-holdem）的回归用例。

- 取消的、交给下一批的任务算进应有数，close 过不了；没交付就中止的高风险任务没法诚实收尾；--lint 不报缺行；
- 漏填 issues / drift / user_corrections、capability_gaps 写成字符串没人拦；审核任务带进被审任务的统计；model=inherit 只提醒；
- 跨 run 的审核归不到来源任务；门禁给出提交号的任务已合入却看不出来；插件副本落后没有提示；
- 连续 2 轮的预警没有区分“同类发散”和“新的单点回归”。
"""
import json
import os
import subprocess
import sys
import unittest

from test_retro_20261230 import RID, SCRIPTS, RecordCase, rows

sys.path.insert(0, SCRIPTS)
import metrics  # noqa: E402

NEXT = "20261231-1000-next"
RUN = {"goal": "g", "integration_pass": True, "capability_gaps": []}
IR = {"ran": True, "trigger": "high", "reviewer": "s-review", "findings": 1, "major": 1}


class Case(RecordCase):
    def rec(self, cmd, doc=None, rc=0, *extra, run=RID):
        args = [sys.executable, os.path.join(SCRIPTS, "record.py"), cmd, "--runs", self.runs, "--run", run, *extra]
        if doc is not None:
            args += ["--file", "-"]
        r = subprocess.run(args, capture_output=True, text=True, input=json.dumps(doc) if doc is not None else None, cwd=self.tmp)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else r.stderr

    def mark(self, tid, *flags, rc=0):
        return self.rec("mark", None, rc, "--task", tid, *flags)

    def metrics(self, *args, rc=0):
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "metrics.py"), self.runs, *args, "--format", "json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return json.loads(r.stdout)

    def lines(self, kind="run", run=RID):
        with open(os.path.join(self.runs, run + ".jsonl"), encoding="utf-8") as fh:
            return [d for d in map(json.loads, fh) if d["type"] == kind]

    def one(self, tid, run=NEXT, **kw):
        """Register one task in another run."""
        t = dict({"task_id": tid, "title": tid, "kind": "code", "risk": "high", "tier": "T2", "channel": "A", "model": "opus", "effort": "low",
                  "verify_level": "code", "owns": ["src/**"], "acceptance": "x"}, **kw)
        self.rec("register", {"project": "p", "host": "antigravity", "base": "main", "tasks": [t]}, run=run)

    def problems(self, doc=None, rc=1, run=RID):
        return "\n".join(self.rec("close", dict(RUN, **(doc or {})), rc, run=run)["problems"])


class CancelledAndHandedOff(Case):
    def test_close_counts_only_what_this_run_should_settle(self):
        self.register("t1", "t2", "t3")
        self.finish(self.j("t1"))
        self.assertEqual(self.mark("t2", "--cancelled")["tasks"]["t2"]["state"], "CANCELLED")
        self.assertEqual(self.mark("t3", "--handed-off")["tasks"]["t3"]["state"], "HANDED_OFF")
        self.assertEqual(self.rec("status")["unfinished"], [])
        self.assertEqual(self.problems(rc=0), "")
        run = self.lines()[-1]
        self.assertEqual((run["tasks"], run["cancelled_tasks"], run["handed_off_tasks"]), (1, ["t2"], ["t3"]))
        self.metrics("--check-run", RID)
        self.assertEqual(self.metrics("--lint")["warnings"], [])
        ov = self.metrics()["overview"]
        self.assertEqual((ov["missing_task_records"], ov["runs_with_record_issues"]), (0, []))

    def test_handed_off_after_a_first_record_still_counts_that_record(self):
        self.register("t1")
        self.finish(self.j("t1", "minor", 1, review_outcome="rework", review_rounds=1))
        self.mark("t1", "--handed-off")
        self.assertEqual(self.problems(rc=0), "")
        self.assertEqual(self.lines()[-1]["tasks"], 1)

    def test_work_that_started_cannot_be_called_cancelled(self):
        self.register("t1", "t2", "t3")
        self.mark("t1", "--claimed", "DONE")
        self.finish(self.j("t2"))
        self.rec("register", None, 0, "--retry", "t3")
        for tid in ("t1", "t2", "t3"):
            with self.subTest(tid):
                self.assertIn("finish", self.mark(tid, "--cancelled", rc=2))
        self.assertIn("只能给一个", self.mark("t1", "--cancelled", "--handed-off", rc=2))

    def test_accepted_work_is_finished_not_handed_off(self):
        self.register("t1")
        self.mark("t1", "--accepted")
        self.assertIn("finish", self.mark("t1", "--handed-off", rc=2))

    def test_picked_up_again(self):
        self.register("t1", "t2")
        self.finish(self.j("t2"))
        self.mark("t1", "--handed-off")
        self.problems(rc=0)
        self.assertIn("--dispatched", self.mark("t1", "--claimed", "DONE", rc=2))
        self.mark("t1", "--dispatched")
        self.finish(self.j("t1"))
        self.assertEqual(self.problems(rc=0), "")                    # 名单清空后再收口，不会被当成残缺行隔离
        self.assertEqual((self.lines()[-1]["tasks"], self.lines()[-1]["handed_off_tasks"]), (2, []))
        self.metrics("--check-run", RID)

    def test_cancelled_task_is_not_finished_or_unlocked(self):
        self.register("t1")
        self.mark("t1", "--cancelled")
        self.assertIn("已取消", self.finish(self.j("t1"), rc=2))
        self.assertEqual(self.rec("ready")["unlocked"], [])

    def test_failed_close_writes_nothing(self):
        self.register("t1", "t2")
        self.finish(self.j("t1"))
        before = self.lines()
        self.assertIn("t2", self.problems())
        self.assertEqual(self.lines(), before)
        self.finish(self.j("t2"))
        self.problems(rc=0)
        self.assertEqual(len(self.lines()), len(before) + 1)

    def test_lint_reports_missing_and_extra_lines(self):
        t = {"type": "task", "run_id": "r1", "task_id": "a", "host": "codex"}
        for n, kind in ((3, "missing_records"), (0, "extra_records")):
            run = {"rid": "r1", "run": {"project": "p", "tasks": n}, "tasks": [t], "merges": []}
            self.assertEqual(metrics.lint_runs({"r1": run}, 0)["counts"][kind], 1)


class AbortedHighRiskTask(Case):
    ABORTED = dict(verify_pass=False, verify_evidence="", review_outcome="failed", notes="aborted: no_changes")

    def test_nothing_delivered_needs_no_independent_review(self):
        self.register("t1", "t2", verify_level="high")
        self.mark("t1", "--no-changes")
        self.finish(self.j("t1", **self.ABORTED), self.j("t2", independent_review={"ran": False}, **self.ABORTED))
        self.assertEqual(self.problems(rc=0), "")

    def test_anything_delivered_still_does(self):
        self.register("t1", "t2", "t3", verify_level="high")
        self.mark("t2", "--claimed", "DONE")
        self.assertIn("独立审核", "".join(self.finish(self.j("t1"), rc=1)["problems"]))
        self.assertIn("独立审核", "".join(self.finish(self.j("t2", **self.ABORTED), rc=1)["problems"]))
        for kw in ({"delivery": {"committed": "a" * 40}}, {"dispatch_attempts": [{"status": "PARTIAL"}]}):
            t = dict({"task_id": "x", "verify_level": "high", "review_outcome": "failed", "verify_pass": False}, **kw)
            self.assertIn("独立审核", "".join(metrics.check_task(t)))


class JudgementFieldsAreRequired(Case):
    def test_finish_names_every_field_left_out(self):
        self.register("t1")
        for k in ("issues", "drift", "user_corrections"):
            with self.subTest(k):
                e = self.j("t1")
                del e[k]
                self.assertIn(k, "".join(self.finish(e, rc=1)["problems"]))
        self.assertFalse(self.lines("task"))
        self.finish(self.j("t1"))
        self.finish({"task_id": "t1", "notes": "再收尾只传要改的"})

    def test_issues_needs_all_counts(self):
        self.register("t1")
        self.assertIn("issues", "".join(self.finish(self.j("t1", issues={"review": 0}), rc=1)["problems"]))

    def test_close_catches_lines_written_by_an_older_version(self):
        self.register("t1")
        self.finish(self.j("t1"))
        p = os.path.join(self.runs, RID + ".jsonl")
        keep = self.lines() + [{k: v for k, v in self.lines("task")[0].items() if k != "drift"}]
        with open(p, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(x) + "\n" for x in keep)
        self.assertIn("drift", self.problems())

    def test_issue_count_covers_the_review_findings(self):
        self.register("t1")
        ir = dict(IR, findings=16, major=0)
        kw = dict(independent_review=ir, review_rounds=1, review_outcome="pass_with_fixes")
        self.assertIn("issues.review=3", "".join(self.finish(self.j("t1", "minor", 3, **kw), rc=1)["problems"]))
        self.finish(self.j("t1", "minor", 16, **kw))

    def test_capability_gap_that_is_not_an_object(self):
        self.register("t1")
        self.finish(self.j("t1"))
        self.assertIn("capability_gaps[0] 应是对象", self.problems({"capability_gaps": ["缺联网"]}))
        self.assertNotIn("goal", self.lines()[-1])
        run = {"rid": "r1", "run": {"project": "p", "capability_gaps": ["x"]}, "tasks": [], "merges": []}
        self.assertEqual(metrics.lint_runs({"r1": run}, 0)["counts"]["not_an_object"], 1)


class ReviewTaskFacts(Case):
    def setUp(self):
        super().setUp()
        self.register("B-1")
        self.register("B-1-sec", kind="review", owns=[], verify_level="high")

    def test_facts_of_the_reviewed_task_are_refused(self):
        for kw in ({"independent_review": dict(IR, major=0)}, {"issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "major"}}):
            with self.subTest(kw):
                self.assertIn("被审任务", self.finish(self.j("B-1-sec", **kw), rc=2))

    def test_its_own_result_passes_without_reviewing_the_review(self):
        fi = [{"severity": "major", "origin_task_id": "B-1", "stage": "review"}]
        self.finish(self.j("B-1-sec", found_issues=fi),
                    self.j("B-1", "major", 1, review_outcome="rework", review_rounds=1, independent_review=IR))
        self.assertEqual(self.problems(rc=0), "")
        self.assertEqual(self.metrics()["quality"]["overall"]["escaped_major_unknown"], 0)


class InheritedModel(Case):
    def test_inherit_needs_the_host_model(self):
        self.assertIn("host_model", self.register("t1", rc=2, model="inherit"))
        self.register("t1", model="inherit", host_model="opus")
        t = self.reg_task("t1")
        self.assertEqual((t["model"], t["flags"]), ("opus", ["model:inherit"]))
        self.assertNotIn("host_model", t)

    def test_batch_level_host_model_serves_later_batches_and_retries(self):
        t = {"title": "x", "kind": "docs", "risk": "low", "tier": "T1", "channel": "A", "model": "inherit", "verify_level": "doc", "owns": ["d/**"],
             "acceptance": "x"}
        self.rec("register", {"project": "p", "host": "antigravity", "base": "main", "host_model": "gemini-4-neon/xhigh", "tasks": [dict(t, task_id="a")]})
        self.rec("register", {"base": "main", "tasks": [dict(t, task_id="b")]})
        self.rec("register", None, 0, "--retry", "a", "--model", "inherit")
        for tid in ("a", "b"):
            self.assertEqual((self.reg_task(tid)["model"], self.reg_task(tid)["effort"]), ("gemini-4-neon", "xhigh"))

    def test_host_model_must_be_a_real_name(self):
        self.assertIn("host_model", self.register("t1", rc=2, model="inherit", host_model="inherit"))


class SameModelNeverSwitches(unittest.TestCase):
    def test_other_spellings_of_one_model(self):
        for a, b in (("Gemini-4-Neon", "gemini-4-neon"), ("antigravity:gemini-4-neon", "Gemini-4-Neon"), ("claude-opus-5-6", "opus")):
            with self.subTest(a):
                got = metrics.by_tier_config(rows(a, 2, 18, pre="a") + rows(b, 15, 0, pre="b"))[0]
                self.assertNotEqual(got["advice"], "switch")

    def test_another_effort_or_model_still_may(self):
        got = metrics.by_tier_config(rows("opus", 2, 18, pre="a", effort="low") + rows("opus", 15, 0, pre="b", effort="medium"))[0]
        self.assertEqual(got["advice"], "switch")


class AcrossRuns(Case):
    REF = [{"severity": "major", "origin_task_id": RID + "/B-1", "stage": "review"}]

    def origin(self, **kw):
        self.register("B-1")
        self.finish(self.j("B-1", "major", 1, **dict(dict(review_outcome="rework", review_rounds=1, independent_review=IR), **kw)))
        self.rec("close", RUN)
        self.one("B-1-rev", kind="review", owns=[])

    def finish_next(self, *es, rc=0):
        return self.rec("finish", list(es), rc, run=NEXT)

    def test_review_in_a_later_run_reaches_its_origin(self):
        self.origin()
        self.finish_next(self.j("B-1-rev", found_issues=self.REF))
        self.assertEqual(self.problems(rc=0, run=NEXT), "")
        q = self.metrics()["quality"]["overall"]
        self.assertEqual((q["unattributed_found_issues"], q["unattributed_major"], q["major_issues"]), (0, 0, 1))
        self.assertEqual(self.metrics("--lint")["counts"]["review_mismatch"], 0)
        self.metrics("--check-run", NEXT)
        # 来源 run 不在这次统计的范围里：不算归不到来源
        self.assertEqual(self.metrics("--last", "1")["quality"]["overall"]["unattributed_major"], 0)

    def test_counts_that_differ_are_still_reported(self):
        self.origin()
        self.finish_next(self.j("B-1-rev", found_issues=self.REF * 2))
        self.assertEqual(self.metrics("--lint", rc=1)["counts"]["review_mismatch"], 1)

    def test_reference_to_nothing_is_refused_and_never_attributed(self):
        self.origin()
        for oid in (RID + "/B-9", "20260101-none/B-1", NEXT + "/B-1-rev"):
            with self.subTest(oid):
                e = self.j("B-1-rev", found_issues=[dict(self.REF[0], origin_task_id=oid)])
                self.assertIn("origin_task_id", self.finish_next(e, rc=2))
        rv = {"type": "task", "run_id": "r1", "task_id": "rev", "kind": "review", "found_issues": self.REF}
        runs = {"r1": {"rid": "r1", "run": None, "tasks": [rv], "merges": []}}
        self.assertEqual(metrics.attribute_runs(runs)[1:], ({"r1": 1}, {"r1": [{"task_id": "rev", "origin_task_id": RID + "/B-1"}]}))

    def test_own_run_written_in_full(self):
        self.register("B-1")
        self.register("B-1-rev", kind="review", owns=[])
        self.finish(self.j("B-1", "major", 1, review_outcome="rework", review_rounds=1, independent_review=IR), self.j("B-1-rev", found_issues=self.REF))
        self.assertEqual(self.problems(rc=0), "")
        self.assertEqual(self.metrics("--lint")["warnings"], [])

    def test_task_handed_over_between_two_review_rounds(self):
        """R1 在第一批审，任务带着问题交给下一批，R2 在下一批审：两批的发现都归到下一批收尾的那条记录。"""
        self.register("B-1")
        self.register("B-1-R1", kind="review", owns=[])
        fi = [{"severity": "major", "origin_task_id": "B-1", "stage": "review"}]
        self.finish(self.j("B-1-R1", found_issues=fi))
        self.mark("B-1", "--handed-off")
        self.assertEqual(self.problems(rc=0), "")
        self.one("B-1")
        self.one("B-1-again", kind="review", owns=[])
        self.finish_next(self.j("B-1-again", found_issues=[dict(fi[0], severity="minor")]),
                         self.j("B-1", "major", 2, review_outcome="rework", review_rounds=2, severity_by_round="H1>M1", independent_review=dict(IR, findings=2)))
        self.assertEqual(self.problems(rc=0, run=NEXT), "")
        self.assertEqual(self.metrics()["quality"]["overall"]["unattributed_found_issues"], 0)
        self.assertEqual(self.metrics("--lint")["warnings"], [])

    def test_totals_over_both_runs_match_when_both_recorded_the_task(self):
        self.register("B-1")
        self.register("B-1-R1", kind="review", owns=[])
        fi = [{"severity": "major", "origin_task_id": "B-1", "stage": "review"}]
        self.finish(self.j("B-1-R1", found_issues=fi), self.j("B-1", "major", 1, review_outcome="rework", review_rounds=1, independent_review=IR))
        self.mark("B-1", "--handed-off")
        self.assertEqual(self.problems(rc=0), "")
        self.one("B-1")
        self.one("B-1-again", kind="review", owns=[])
        self.finish_next(self.j("B-1-again", found_issues=[dict(fi[0], severity="minor")]),
                         self.j("B-1", "major", 2, review_outcome="rework", review_rounds=2, severity_by_round="H1>M1", independent_review=dict(IR, findings=2)))
        self.rec("close", RUN, run=NEXT)
        self.assertEqual(self.metrics("--lint")["warnings"], [])

    def test_anonymous_export_keeps_the_reference_without_the_names(self):
        self.origin()
        self.finish_next(self.j("B-1-rev", found_issues=self.REF))
        out = self.metrics("--export-anon", "--raw")
        text = json.dumps(out)
        self.assertNotIn(RID, text)
        self.assertNotIn("B-1", text)
        self.assertRegex(text, r'"origin_task_id": "[^"/]+/t1"')


class CloseChecksTheFacts(Case):
    def repo(self):
        repo = os.path.join(self.tmp, "repo")
        self.git = lambda *a: subprocess.run(["git", "-C", repo, "-c", "user.name=x", "-c", "user.email=x@example.invalid", *a], check=True,
                                             capture_output=True, text=True).stdout.strip()
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        self.git("commit", "-q", "--allow-empty", "-m", "base")
        return repo

    def test_merged_commit_known_only_from_the_gate(self):
        repo = self.repo()
        self.git("switch", "-q", "-c", "work")
        self.git("commit", "-q", "--allow-empty", "-m", "w")
        gate = os.path.join(self.tmp, "gate.json")
        with open(gate, "w", encoding="utf-8") as fh:
            json.dump({"candidate": self.git("rev-parse", "HEAD"), "violations": []}, fh)
        self.register("t1")
        finish = lambda e: self.rec("finish", [e], 0, "--repo", repo)
        finish(self.j("t1", gate=gate))
        self.assertIs(self.lines("task")[-1]["delivery"]["integrated"], False)
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--ff-only", "work")
        out = self.rec("close", RUN, 1, "--repo", repo)
        self.assertIn("integrated=false", "".join(out["problems"]))
        finish({"task_id": "t1"})                                     # 不再传 gate：提交号要留着，集成状态要更新
        d = self.lines("task")[-1]["delivery"]
        self.assertEqual((d["integrated"], len(d["committed"])), (True, 40))
        self.rec("close", RUN, 0, "--repo", repo)

    def warn(self, repo, version):
        return "".join(self.rec("close", dict(RUN, plugin_version=version), 0, "--repo", repo)["warnings"])

    def test_version_changed_without_a_plugin_repo(self):
        repo = self.repo()
        self.register("t1")
        self.finish(self.j("t1"))
        start = self.lines()[0]["plugin_version_at_start"]
        self.assertNotIn("副本", self.warn(repo, start))
        old = os.path.join(self.tmp, ".claude", "skills", "hq")       # 当前目录里落后的副本
        os.makedirs(old)
        for fn, text in (("SKILL.md", "x"), ("VERSION", "0.1.0")):
            with open(os.path.join(old, fn), "w", encoding="utf-8") as fh:
                fh.write(text)
        out = self.warn(repo, "99.0.0")
        for w in ("版本错归", start, "99.0.0", old):
            self.assertIn(w, out)
        os.makedirs(os.path.join(repo, ".claude-plugin"))             # 插件自己的仓库里升版本是正常的
        with open(os.path.join(repo, ".claude-plugin", "plugin.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "hq-orchestrator"}, fh)
        self.assertNotIn("版本错归", self.warn(repo, "99.0.0"))


class EarlyDivergenceText(Case):
    def test_two_rounds_ask_to_tell_the_two_cases_apart(self):
        self.register("t1")
        d = self.finish(self.j("t1", "major", 2, review_outcome="rework", review_rounds=2, severity_by_round="H1>M1"))
        text = [a["text"] for a in d["alerts"] if a["kind"] == "review_divergence_early"][0]
        for w in ("同类或边界发散", "停补丁改架构", "新单点回归", "定点收口", "notes"):
            self.assertIn(w, text)


if __name__ == "__main__":
    unittest.main()
