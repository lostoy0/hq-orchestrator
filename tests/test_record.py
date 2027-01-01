"""record.py：记录命令（第 1 波 S4；CL-03、AG-16、CX-22、CX-29、CX-32、A-09、A-11、A-16、A-23）。

每条任务记录 32–35 个字段原来都由主会话手写；时间戳不是实测值（记录文件最后写入早于自称的结束时间 20–54 分钟）。
- 派发时整批登记一次（任务号含主会话自己做的、派生的审核、重试；归属、授权、基线、验收引用），中断后按任务号读回；
- 收尾从 worker 状态、git、门禁和审核记录补事实，主会话只填判断类字段；时间戳由脚本打；写入即校验；
- 顺带返回运行中告警（审核轮数、尝试次数、预算 80%；费用未知显式说）；
- 台账任务表由记录渲染，自由文本区不动；
- 兼容没有 worker 目录的 A 通道和主会话任务；一次调用处理一批，不按任务逐次往返。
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
RECORD = os.path.join(SCRIPTS, "record.py")
METRICS = os.path.join(SCRIPTS, "metrics.py")
GIT_ID = ["-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


def task(tid, **kw):
    t = {"task_id": tid, "title": "任务 " + tid, "kind": "code", "risk": "low", "tier": "T2", "model": "sonnet",
         "effort": "medium", "channel": "A", "verify_level": "code", "est_min": 20, "owns": ["src/%s/**" % tid],
         "auth": "merge:hq/integration", "acceptance": "plan/backlog.json#%s" % tid, "deps": []}
    t.update(kw)
    return t


class RecordBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.runs = os.path.join(self.tmp, ".hq", "runs")
        self.rid = "20261215-1000-demo"
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        with open(os.path.join(self.repo, "a.txt"), "w") as fh:
            fh.write("a\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def git(self, *args):
        r = subprocess.run(["git", "-C", self.repo] + GIT_ID + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def rec(self, *args, rc=0, stdin=None):
        r = subprocess.run([sys.executable, RECORD] + list(args) + ["--runs", self.runs, "--run", self.rid],
                           capture_output=True, text=True, input=stdin)
        self.assertEqual(r.returncode, rc, "args=%s\nstdout=%s\nstderr=%s" % (args, r.stdout, r.stderr))
        return json.loads(r.stdout) if r.stdout.strip().startswith("{") else r

    def register(self, tasks, rc=0, **head):
        doc = {"project": "demo", "host": "claude-code", "base": self.base}
        doc.update(head)
        doc["tasks"] = tasks
        return self.rec("register", "--file", "-", "--repo", self.repo, stdin=json.dumps(doc), rc=rc)

    def finish(self, entries, rc=0, *extra):
        return self.rec("finish", "--file", "-", "--repo", self.repo, *extra, stdin=json.dumps(entries), rc=rc)

    def rows(self, typ="task"):
        out = []
        path = os.path.join(self.runs, self.rid + ".jsonl")
        if not os.path.exists(path):
            return out
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    d = json.loads(line)
                    if d.get("type") == typ:
                        out.append(d)
        return out

    def judgement(self, tid, **kw):
        j = {"task_id": tid, "verify_pass": True, "verify_evidence": "unittest 3 passed",
             "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
             "review_outcome": "pass", "user_corrections": 0, "drift": False, "tokens": 1000, "cost_usd": 0.1}
        j.update(kw)
        return j


class RegisterTest(RecordBase):
    def test_batch_registration_stamps_time_and_starts_the_run(self):
        d = self.register([task("t1"), task("t2", deps=["t1"], channel="main")])
        self.assertTrue(d["ok"])
        self.assertEqual(sorted(d["registered"]), ["t1", "t2"])
        reg = self.rec("show")
        t1 = reg["tasks"]["t1"]
        self.assertRegex(t1["dispatched_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(t1["attempts"], 1)
        self.assertEqual(t1["base"], self.base)
        self.assertEqual(t1["owns"], ["src/t1/**"])
        self.assertEqual(t1["auth"], "merge:hq/integration")
        self.assertEqual(t1["acceptance"], "plan/backlog.json#t1")
        runs = self.rows("run")
        self.assertEqual(len(runs), 1, "登记时还没有记录就顺带 --start-run")
        self.assertIn("plugin_version_at_start", runs[0])

    def test_show_one_task_reads_back_after_an_interruption(self):
        self.register([task("t1")])
        d = self.rec("show", "--task", "t1")
        self.assertEqual(d["task"]["task_id"], "t1")
        self.assertEqual(d["task"]["delivery"]["exited"], None)

    def test_same_id_twice_is_refused_without_retry(self):
        self.register([task("t1")])
        r = self.register([task("t1")], rc=2)
        self.assertIn("--retry", r.stderr)

    def test_retry_counts_attempts(self):
        self.register([task("t1")])
        self.rec("register", "--retry", "t1", "--repo", self.repo)
        self.assertEqual(self.rec("show", "--task", "t1")["task"]["attempts"], 2)

    def test_bad_enum_is_refused_and_nothing_is_written(self):
        r = self.register([task("t1", channel="Z")], rc=2)
        self.assertIn("channel", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.runs, self.rid + ".tasks.json")))

    def test_unknown_dependency_is_refused(self):
        r = self.register([task("t1", deps=["t9"])], rc=2)
        self.assertIn("t9", r.stderr)

    def test_derived_review_task_can_be_added_later(self):
        self.register([task("t1")])
        d = self.register([task("r1", kind="review", parent="t1", owns=[])])
        self.assertEqual(d["registered"], ["r1"])
        self.assertEqual(sorted(self.rec("show")["tasks"]), ["r1", "t1"])


class FinishTest(RecordBase):
    def test_main_session_cannot_write_fact_fields(self):
        self.register([task("t1")])
        r = self.finish([self.judgement("t1", actual_min=5)], rc=2)
        self.assertIn("actual_min", r.stderr)

    def test_a_channel_without_worker_dir_gets_times_from_the_script(self):
        self.register([task("t1")])
        p = os.path.join(self.tmp, ".hq", "runs", self.rid + ".tasks.json")
        with open(p, encoding="utf-8") as fh:
            reg = json.load(fh)
        reg["tasks"]["t1"]["active_min"] = 7        # 刚登记就收尾是 0 分钟，会记成缺失
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(reg, fh)
        d = self.finish([self.judgement("t1")])
        self.assertTrue(d["ok"], d)
        row = self.rows()[-1]
        self.assertEqual(row["task_id"], "t1")
        self.assertEqual(row["attempts"], 1)
        self.assertRegex(row["finished_at"], r"Z$")
        self.assertIsInstance(row["actual_min"], (int, float))
        self.assertEqual(row["channel"], "A")
        self.assertEqual(row["est_min"], 20)

    def test_w_channel_takes_minutes_and_commit_from_the_worker_dir(self):
        wd = os.path.join(self.tmp, ".hq", "workers", "t1")
        os.makedirs(wd)
        for name, val in (("started_at", "2026-12-15T10:00:00Z"), ("ended_at", "2026-12-15T10:42:00Z"), ("exit_code", "0")):
            with open(os.path.join(wd, name), "w") as fh:
                fh.write(val + "\n")
        with open(os.path.join(wd, "commit.json"), "w") as fh:
            json.dump({"result": "committed", "sha": self.base}, fh)
        self.register([task("t1", channel="W", worker_dir=wd)])
        self.finish([self.judgement("t1")])
        row = self.rows()[-1]
        self.assertEqual(row["actual_min"], 42)
        self.assertEqual(row["delivery"]["exited"], True)
        self.assertEqual(row["delivery"]["committed"], self.base)

    def test_gate_and_review_records_fill_the_facts(self):
        self.register([task("t1", verify_level="high", risk="high")])
        gate = os.path.join(self.tmp, "gate-t1.json")
        with open(gate, "w") as fh:
            json.dump({"ok": False, "violations": [{"file": "x", "reason": "outside_scope", "state": "committed"}],
                       "candidate": self.base}, fh)
        review = os.path.join(self.tmp, "review-t1.json")
        with open(review, "w") as fh:
            json.dump({"independent": True, "trigger": "high", "reviewer": "s-review", "rounds": [
                {"findings": [{"severity": "Medium"}, {"severity": "Low"}, {"severity": "Low"}]},
                {"findings": []}]}, fh)
        self.finish([self.judgement("t1", gate=gate, review=review, review_outcome="rework",
                                    issues={"review": 3, "integration": 0, "user": 0, "severity_max": "minor"})])
        row = self.rows()[-1]
        self.assertTrue(row["scope_violation"])
        self.assertEqual(row["review_rounds"], 2)
        self.assertEqual(row["severity_by_round"], "M1L2>0")
        self.assertEqual(row["independent_review"], {"ran": True, "trigger": "high", "reviewer": "s-review", "findings": 3, "major": 0})

    def test_invalid_judgement_is_refused_before_writing(self):
        self.register([task("t1")])
        d = self.finish([self.judgement("t1", verify_evidence="")], 1)
        self.assertFalse(d["ok"])
        self.assertTrue(any("verify_evidence" in p for p in d["problems"]))
        self.assertEqual(self.rows(), [])

    def test_one_call_finishes_a_whole_batch(self):
        self.register([task("t1"), task("t2"), task("t3", channel="main")])
        d = self.finish([self.judgement("t1"), self.judgement("t2"), self.judgement("t3")])
        self.assertEqual(sorted(d["written"]), ["t1", "t2", "t3"])
        self.assertEqual(len(self.rows()), 3)

    def test_refinish_appends_a_complete_revision(self):
        self.register([task("t1")])
        self.finish([self.judgement("t1", followups=[{"desc": "补用例", "fixed_in": None}])])
        self.finish([self.judgement("t1", followups=[{"desc": "补用例", "fixed_in": "r2/t4"}])])
        self.close()
        r = subprocess.run([sys.executable, METRICS, self.runs, "--check-run", self.rid, "--format", "json"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def close(self, rc=0, **kw):
        doc = {"goal": "demo", "integration_pass": True, "decisions": 1, "autonomy_stops": 0, "throttle_events": 0,
               "max_concurrency": 1, "critical_path_min": 20, "plugin_version": "0.24.6",
               "capability_gaps": []}
        doc.update(kw)
        return self.rec("close", "--file", "-", stdin=json.dumps(doc), rc=rc)


class WarningsTest(RecordBase):
    def test_running_warnings_ride_along(self):
        self.register([task("t1", risk="high", verify_level="high"), task("t2")], budget_usd=1.0)
        self.rec("register", "--retry", "t2", "--repo", self.repo)
        review = os.path.join(self.tmp, "review-t1.json")
        with open(review, "w") as fh:
            json.dump({"independent": True, "trigger": "high", "reviewer": "s-review", "rounds": [{"findings": [{"severity": "High"}]},
                                                                          {"findings": [{"severity": "Medium"}]},
                                                                          {"findings": [{"severity": "Medium"}]}]}, fh)
        d = self.finish([self.judgement("t1", review=review, cost_usd=0.85, review_outcome="rework",
                                        issues={"review": 3, "integration": 0, "user": 0, "severity_max": "major"}),
                         self.judgement("t2", cost_usd=None, tokens=None)])
        kinds = {w["kind"] for w in d["alerts"]}
        self.assertIn("review_rounds", kinds)
        self.assertIn("attempts", kinds)
        self.assertIn("budget", kinds)
        self.assertIn("cost_unknown", kinds)

    def test_status_reports_alerts_without_writing(self):
        self.register([task("t1")], budget_usd=0)
        d = self.rec("status")
        self.assertIn("alerts", d)


class CloseTest(RecordBase):
    def close(self, rc=0, **kw):
        doc = {"goal": "demo", "integration_pass": True, "decisions": 1, "autonomy_stops": 0, "throttle_events": 0,
               "max_concurrency": 2, "critical_path_min": 20, "plugin_version": "0.24.6",
               "capability_gaps": []}
        doc.update(kw)
        return self.rec("close", "--file", "-", stdin=json.dumps(doc), rc=rc)

    def test_close_fills_the_run_line_and_checks_against_the_registry(self):
        self.register([task("t1"), task("t2")])
        self.finish([self.judgement("t1"), self.judgement("t2")])
        d = self.close()
        self.assertTrue(d["ok"], d)
        run = self.rows("run")[-1]
        self.assertEqual(run["tasks"], 2)
        self.assertEqual(run["project"], "demo")
        self.assertIn("started_at", run)
        self.assertIn("ended_at", run)
        self.assertIn("plugin_version_at_start", run)
        self.assertIsInstance(run["wall_min"], (int, float))

    def test_close_reports_a_registered_task_without_a_record(self):
        self.register([task("t1"), task("t2")])
        self.finish([self.judgement("t1")])
        d = self.close(rc=1)
        self.assertTrue(any("t2" in p for p in d["problems"]))

    def test_close_refuses_fact_fields(self):
        self.register([task("t1")])
        r = self.close(rc=2, tasks=7)
        self.assertIn("tasks", r.stderr)


class LedgerTest(RecordBase):
    def test_task_table_is_rendered_between_markers_and_free_text_is_kept(self):
        self.register([task("t1"), task("t2", deps=["t1"])])
        ledger = os.path.join(self.tmp, "LEDGER.md")
        with open(ledger, "w", encoding="utf-8") as fh:
            fh.write("# HQ 台账 — demo\n\n<!-- hq:tasks -->\nold table\n<!-- /hq:tasks -->\n\n## 决策\n- 选了 A，因为 B 太慢\n")
        self.rec("ledger", "--write", ledger)
        text = open(ledger, encoding="utf-8").read()
        self.assertNotIn("old table", text)
        self.assertIn("| t1 |", text)
        self.assertIn("| t2 | 任务 t2 | t1 |", text)
        self.assertIn("- 选了 A，因为 B 太慢", text)

    def test_ledger_without_markers_is_refused(self):
        self.register([task("t1")])
        ledger = os.path.join(self.tmp, "LEDGER.md")
        with open(ledger, "w", encoding="utf-8") as fh:
            fh.write("# HQ 台账\n")
        r = self.rec("ledger", "--write", ledger, rc=2)
        self.assertIn("hq:tasks", r.stderr)


if __name__ == "__main__":
    unittest.main()
