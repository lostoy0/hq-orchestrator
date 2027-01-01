"""2026-12-30、2027-01-01 复盘（v0.35.0，项目 x-argus）的回归用例。

- 给旧记录补字段会把完成时间改成当前时间；
- 该填的没填（B 通道花费、外派失败是收回还是放弃、合入后问题的严重度）没人拦，主会话任务用时记成 0；
- 合入后的问题、没收口的旧 run 靠记忆补，会漏；升 high 没写原因；
- 新检查不能挡住旧 run 的补记。
"""
import json
import os
import subprocess
import sys
import unittest

from test_retro_20261230 import RID, SCRIPTS
from test_retro_20261231 import NEXT, RUN, Case

ZERO = {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}


class X(Case):
    def reg(self, run=RID):
        with open(os.path.join(self.runs, run + ".tasks.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def edit_reg(self, fn, run=RID):
        reg = self.reg(run)
        fn(reg)
        with open(os.path.join(self.runs, run + ".tasks.json"), "w", encoding="utf-8") as fh:
            json.dump(reg, fh)

    def old_run(self):
        self.edit_reg(lambda r: r.pop("checks"))

    def batch(self, *ts, rc=0, run=RID, host="claude-code", **top):
        base = {"kind": "code", "risk": "low", "tier": "T2", "channel": "A", "model": "sonnet", "effort": "low", "verify_level": "code",
                "owns": ["src/**"], "acceptance": "x"}
        return self.rec("register", dict({"project": "p", "host": host, "base": "main", "tasks": [dict(base, title=t["task_id"], **t) for t in ts]}, **top), rc, run=run)


class FinishedAt(X):
    OLD = "2026-12-30T01:02:03Z"

    def backdate(self):
        p = os.path.join(self.runs, RID + ".jsonl")
        ls = [json.loads(x) for x in open(p, encoding="utf-8")]
        for d in ls:
            if d["type"] == "task":
                d["finished_at"] = self.OLD
        with open(p, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(d) + "\n" for d in ls)
        self.edit_reg(lambda r: r["tasks"]["t1"].update(finished_at=self.OLD))

    def test_revision_keeps_it_and_says_when_it_was_revised(self):
        self.register("t1")
        self.finish(self.j("t1"))
        self.assertNotIn("revised_at", self.lines("task")[-1])
        self.backdate()
        self.finish({"task_id": "t1", "handoffs": 1})
        row = self.lines("task")[-1]
        self.assertEqual((row["finished_at"], row["handoffs"]), (self.OLD, 1))
        self.assertGreater(row["revised_at"], self.OLD)

    def test_finish_after_a_retry_is_a_new_time(self):
        self.register("t1")
        self.finish(self.j("t1"))
        self.backdate()
        self.rec("register", None, 0, "--retry", "t1")
        self.finish(self.j("t1"))
        self.assertGreater(self.lines("task")[-1]["finished_at"], self.OLD)
        self.assertNotIn("revised_at", self.lines("task")[-1])


class LeftOut(X):
    def test_cloud_task_needs_its_cost_or_a_reason(self):
        self.batch({"task_id": "b1", "channel": "B"}, {"task_id": "a1"})
        d = self.rec("finish", [self.j("b1")], 1)
        self.assertIn("cost_missing_reason", d["problems"][0])
        self.finish(self.j("a1"), self.j("b1", cost_missing_reason="云端会话读不到花费"))
        self.finish({"task_id": "b1", "cost_usd": 0.4})
        row = self.lines("task")[-1]
        self.assertEqual(row["cost_usd"], 0.4)
        self.assertNotIn("cost_missing_reason", row)

    def test_failed_dispatched_task_says_taken_back_or_given_up(self):
        self.batch({"task_id": "f1", "channel": "F"})
        bad = dict(verify_pass=False, review_outcome="failed")
        self.assertIn("handoffs", self.rec("finish", [self.j("f1", **bad)], 1)["problems"][0])
        self.finish(self.j("f1", handoffs=0, **bad))

    def test_task_taken_back_and_then_passed_needs_handoffs_too(self):
        self.batch({"task_id": "f1", "channel": "F"})
        os.makedirs(os.path.join(self.tmp, ".hq", "dispatch-facts"))
        with open(os.path.join(self.tmp, ".hq", "dispatch-facts", "f1.json"), "w", encoding="utf-8") as fh:
            json.dump([{"attempt": 1, "status": "DONE", "minutes": 9, "decision": "cancel"}], fh)
        self.assertIn("handoffs", self.rec("finish", [self.j("f1")], 1)["problems"][0])
        self.finish(self.j("f1", handoffs=1))

    def test_problem_after_merge_needs_its_severity(self):
        self.batch({"task_id": "a1"})
        iss = dict(ZERO, integration=1, severity_max="major")
        self.assertIn("severity_by_stage", self.rec("finish", [self.j("a1", issues=iss)], 1)["problems"][0])
        self.finish(self.j("a1", issues=dict(iss, severity_by_stage={"integration": "major"})))

    def test_zero_minutes_are_recorded_as_unknown(self):
        self.batch({"task_id": "m1", "channel": "main"}, {"task_id": "a1"})
        d = self.finish(self.j("m1"), self.j("a1"))
        self.assertEqual([x.get("actual_min") for x in self.lines("task")], [None, None])
        self.assertIn("开工前先 register", [w for w in d["warnings"] if w.startswith("m1")][0])

    def test_close_lists_what_is_missing(self):
        self.batch({"task_id": "m1", "channel": "main"}, {"task_id": "b1", "channel": "B"})
        self.finish(self.j("m1"), self.j("b1", cost_missing_reason="读不到"))
        self.assertEqual(self.rec("close", RUN)["gaps"], {"actual_min": ["m1", "b1"]})


class OldRunsStillWork(X):
    def test_backfill_and_close_only_remind(self):
        self.batch({"task_id": "b1", "channel": "B"}, {"task_id": "f1", "channel": "F"})
        self.old_run()
        ir = {"ran": True, "trigger": "high", "findings": 1, "major": 0}
        b1 = self.j("b1", independent_review=ir, review_rounds=1, issues=dict(ZERO, integration=1, severity_max="minor"))
        del b1["drift"]
        d = self.finish(b1, self.j("f1", verify_pass=False, review_outcome="failed"))
        text = json.dumps(d["warnings"], ensure_ascii=False)
        for k in ("cost_missing_reason", "handoffs", "severity_by_stage", "drift", "reviewer"):
            self.assertIn(k, text)
        d = self.rec("close", RUN)
        self.assertEqual(d["gaps"]["handoffs"], ["f1"])
        self.assertEqual(d["gaps"]["cost_usd"], ["b1"])

    def test_old_records_are_read_without_new_problems(self):
        self.batch({"task_id": "b1", "channel": "B"})
        self.old_run()
        self.finish(self.j("b1"))
        self.rec("close", RUN)
        self.metrics("--check-run", RID)
        self.assertEqual(self.metrics("--lint")["warnings"], [])


class Reminders(X):
    def test_starting_a_run_lists_the_ones_left_open(self):
        self.batch({"task_id": "a1"})
        self.finish(self.j("a1"))
        d = self.batch({"task_id": "a2"}, run=NEXT)
        hit = [w for w in d["warnings"] if "没有收口" in w]
        self.assertEqual(len(hit), 1)
        self.assertIn("record.py close", hit[0])
        self.assertIn("--run " + RID, hit[0])
        self.rec("close", RUN)
        d = self.batch({"task_id": "a3"}, run="20270101-1000-third")
        self.assertFalse([w for w in d.get("warnings", []) if "没有收口" in w])

    def test_start_run_never_blocks_and_says_when_close_cannot_run(self):
        os.makedirs(self.runs)
        with open(os.path.join(self.runs, "old.jsonl"), "w") as fh:
            fh.write(json.dumps({"type": "task", "run_id": "old", "task_id": "t"}) + "\n")
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "metrics.py"), self.runs, "--start-run", NEXT], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("old", r.stdout)
        self.assertIn("没有登记表", r.stdout)

    def test_fix_of_a_merged_task_gives_the_late_command(self):
        self.batch({"task_id": "a1"})
        self.finish(self.j("a1"))
        d = self.batch({"task_id": "fix1", "fixes_task": RID + "/a1"}, run=NEXT)
        hit = [w for w in d["warnings"] if "record.py late" in w][0]
        self.assertIn("--run %s --task a1" % RID, hit)
        self.finish2 = self.rec("finish", [self.j("fix1")], run=NEXT)
        self.assertEqual(self.lines("task", NEXT)[-1]["fixes_task"], RID + "/a1")
        out = json.dumps(self.metrics("--export-anon", "--raw"))
        self.assertNotIn("fix1", out)
        self.assertNotIn(RID, out)

    def test_unknown_origin_is_only_pointed_out(self):
        d = self.batch({"task_id": "fix1", "fixes_task": "20200101-0000-x/a1"})
        self.assertTrue([w for w in d["warnings"] if "台账" in w])

    def test_malformed_or_doubled_reference_is_refused(self):
        self.batch({"task_id": "a1"})
        for kw in ({"fixes_task": 3}, {"fixes_task": "f"}, {"fixes_task": "a1", "chain": "a1"}):
            self.assertIn("fixes_task", self.batch(dict(task_id="f", **kw), rc=2))


class HighNeedsAReason(X):
    def high(self, d):
        return [w for w in d.get("warnings", []) if "escalation:high" in w]

    def test_register(self):
        d = self.batch({"task_id": "t1", "model": "opus", "effort": "high"}, {"task_id": "t2", "model": "claude-opus-5-6", "effort": "high", "flags": ["escalation:high"]},
                       {"task_id": "t3", "model": "opus", "effort": "high", "flags": ["bias:+1(effort)"]}, {"task_id": "t4", "model": "opus", "effort": "medium"},
                       {"task_id": "t5", "model": "sonnet", "effort": "high"})
        self.assertEqual([w.split()[0] for w in self.high(d)], ["t1"])
        self.assertEqual(self.high(self.batch({"task_id": "t1", "model": "opus", "effort": "high"}, host="antigravity", run=NEXT)), [])

    def test_retry_to_high_and_adding_the_flag_afterwards(self):
        self.batch({"task_id": "t1", "model": "opus", "effort": "medium"})
        d = self.rec("register", None, 0, "--retry", "t1", "--effort", "high")
        self.assertEqual(len(self.high(d)), 1)
        self.mark("t1", "--flags", "escalation:high")
        self.assertEqual(self.reg()["tasks"]["t1"]["flags"], ["escalation:high"])
        self.assertEqual(self.high(self.rec("register", None, 0, "--retry", "t1")), [])


if __name__ == "__main__":
    unittest.main()
