"""2026-12-30 复盘（v0.34.0–v0.35.0，项目 x-texas-holdem）的回归用例。

- 同一个模型因通道前缀、误拼的 /effort 拆成几行，3k 误报“建议换”；按轮拆出的修复行重复计数；
- 审核任务抄了被审任务的累计轮数和 rework；来源任务没登记；缺审核轮数、集成状态过期也能收口；
- 连续 2 轮有 Medium 及以上时没有预警。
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

RID = "20261230-1000-demo"


def rows(model, good, bad, effort="xhigh", pre="t", **kw):
    return [dict({"type": "task", "task_id": "%s%d" % (pre, i), "kind": "code", "tier": "T3", "model": model, "effort": effort,
                  "review_rounds": 1, "run_id": "r%d" % (i % 2), "attempts": 1 if i < good else 2,
                  "review_outcome": "pass" if i < good else "rework"}, **kw) for i in range(good + bad)]


def report(tasks):
    runs = {}
    for t in tasks:
        runs.setdefault(t["run_id"], {"rid": t["run_id"], "run": None, "tasks": [], "merges": []})["tasks"].append(t)
    return metrics.build(runs, 0)


class SameModelIsOneRow(unittest.TestCase):
    def test_prefix_and_misspelled_effort_do_not_cause_a_switch(self):
        ts = rows("gemini-4-neon", 2, 18, pre="a") + rows("antigravity:gemini-4-neon/xhigh", 15, 0, effort=None, pre="b")
        got = metrics.by_tier_config(ts)[0]
        self.assertEqual([(c["config"], c["n"]) for c in got["configs"]], [("gemini-4-neon/xhigh", 35)])
        self.assertNotEqual(got["advice"], "switch")
        rep = report(ts)
        self.assertEqual([g["key"] for g in rep["by_model"]], ["gemini-4-neon/xhigh"])
        self.assertEqual([g["key"] for g in rep["by_kind_model"]], ["code · gemini-4-neon/xhigh"])

    def test_only_spelling_keeps_its_prefix(self):
        self.assertEqual([g["key"] for g in report(rows("codex:gpt-6", 3, 0))["by_model"]], ["codex:gpt-6/xhigh"])

    def test_provider_names_and_other_prefixes_are_left_alone(self):
        ts = rows("kimi-code/k3.1-pro", 1, 0) + rows("qwen:7b", 1, 0, pre="b") + rows("7b", 1, 0, pre="c")
        self.assertEqual([g["key"] for g in report(ts)["by_model"]],
                         ["7b/xhigh", "kimi-code/k3.1-pro/xhigh", "qwen:7b/xhigh"])

    def test_effort_in_the_name_never_overrides_the_recorded_one(self):
        t = rows("m/high", 1, 0)[0]
        self.assertEqual(report([t])["by_model"][0]["key"], "m/high/xhigh")
        self.assertIsNone(metrics.first_config(t))      # 两处深度矛盾：说不清是哪个搭配

    def test_first_configuration_in_changes_and_attempts_is_read_the_same_way(self):
        t = dict(rows("opus", 0, 1)[0], model_changes=[{"from": "gemini-4-neon/xhigh/unknown", "to": "opus/xhigh"}])
        self.assertEqual(metrics.first_config(t), ("T3", "gemini-4-neon/xhigh"))
        t["dispatch_attempts"] = [{"attempt": 1, "model": "gemini-4-neon/high", "effort": None}]
        self.assertEqual(metrics.first_config(t), ("T3", "gemini-4-neon/high"))


class BaseTasksAreCounted(unittest.TestCase):
    def cfgs(self, ts):
        return {c["config"]: c for g in metrics.by_tier_config(ts) for c in g["configs"]}

    def test_round_rows_belong_to_their_base_task(self):
        base = rows("opus", 1, 0, pre="B-", run_id="r", cost_usd=1.0)[0]
        fix = [dict(base, task_id="B-0-R%dfix" % i, model="sonnet", cost_usd=2.0) for i in (2, 3)]
        got = self.cfgs([base] + fix)
        self.assertEqual(list(got), ["opus/xhigh"])
        c = got["opus/xhigh"]
        self.assertEqual((c["n"], c["first_pass_k"], c["first_pass_n"], c["avg_cost_usd"]), (1, 0, 1, 5.0))

    def test_round_row_without_its_base_has_no_first_configuration(self):
        self.assertEqual(self.cfgs(rows("opus", 1, 0, task_id="B-9-R4fix")), {})

    def test_same_id_in_another_run_is_another_task(self):
        a, b = rows("opus", 2, 0, task_id="t1")
        self.assertEqual(self.cfgs([a, dict(b, task_id="t1-R2fix"), dict(b)])["opus/xhigh"]["n"], 2)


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

    def register(self, *tids, rc=0, **kw):
        ts = [dict({"task_id": t, "title": t, "kind": "code", "risk": "high", "tier": "T2", "channel": "A", "model": "opus",
                    "effort": "low", "verify_level": "code", "owns": ["src/**"], "acceptance": "x"}, **kw) for t in tids]
        return self.rec("register", {"project": "p", "host": "antigravity", "base": "main", "tasks": ts}, rc)

    def j(self, tid, sev="none", n=0, **kw):
        return dict({"task_id": tid, "verify_pass": True, "verify_evidence": "ok", "review_outcome": "pass", "user_corrections": 0,
                     "drift": False, "issues": {"review": n, "integration": 0, "user": 0, "severity_max": sev}}, **kw)

    def finish(self, *es, rc=0):
        return self.rec("finish", list(es), rc)

    def rows(self):
        with open(os.path.join(self.runs, RID + ".jsonl"), encoding="utf-8") as fh:
            return [d for d in map(json.loads, fh) if d["type"] == "task"]

    def review_file(self, tid, *rounds):
        p = os.path.join(self.tmp, ".hq", "reviews", tid + ".json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump({"independent": True, "trigger": "high", "reviewer": "s-review", "rounds": [{"findings": [{"severity": s} for s in r]} for r in rounds]}, fh)

    def reg_task(self, tid):
        with open(os.path.join(self.runs, RID + ".tasks.json"), encoding="utf-8") as fh:
            return json.load(fh)["tasks"][tid]


class ModelSpelling(RecordCase):
    def test_register_takes_the_effort_out_and_says_so(self):
        out = self.register("t1", model="gemini-4-neon/xhigh", effort=None)
        self.assertIn("gemini-4-neon/xhigh", "".join(out["warnings"]))
        t = self.reg_task("t1")
        self.assertEqual((t["model"], t["effort"]), ("gemini-4-neon", "xhigh"))

    def test_register_refuses_a_slash_name_without_effort(self):
        self.assertIn("effort", self.register("t1", rc=2, model="kimi-code/k3.1-pro", effort=None))
        self.register("t1", model="kimi-code/k3.1-pro", effort="none")

    def test_retry_reads_the_effort_too(self):
        self.register("t1")
        out = self.rec("register", None, 0, "--retry", "t1", "--model", "gemini-4-neon/xhigh")
        self.assertTrue(out["warnings"])
        t = self.reg_task("t1")
        self.assertEqual((t["model"], t["effort"], t["model_changes"][0]["to"]), ("gemini-4-neon", "xhigh", "gemini-4-neon/xhigh"))

    def test_finish_repairs_a_task_registered_before(self):
        self.register("t1")
        p = os.path.join(self.runs, RID + ".tasks.json")
        with open(p, encoding="utf-8") as fh:
            reg = json.load(fh)
        reg["tasks"]["t1"].update(model="gemini-4-neon/xhigh", effort=None)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(reg, fh)
        out = self.finish(self.j("t1"))
        self.assertIn("gemini-4-neon/xhigh", "".join(out["warnings"]))
        self.assertEqual((self.rows()[-1]["model"], self.rows()[-1]["effort"]), ("gemini-4-neon", "xhigh"))


class ReviewTasksKeepTheirOwnFacts(RecordCase):
    def setUp(self):
        super().setUp()
        self.register("B-1")
        self.register("B-1-sec-r3", kind="review", owns=[])

    def test_totals_of_the_reviewed_task_are_refused(self):
        for kw in ({"review_outcome": "rework"}, {"review_rounds": 3}, {"severity_by_round": "M1>M1>0"},
                   {"review_rounds": 1, "severity_by_round": "H1"}):
            with self.subTest(kw):
                self.assertIn("被审任务", self.finish(self.j("B-1-sec-r3", **kw), rc=2))
        self.assertFalse(os.path.exists(os.path.join(self.runs, RID + ".jsonl")) and self.rows())

    def test_own_result_is_written(self):
        self.finish(self.j("B-1-sec-r3", review_rounds=1,
                           found_issues=[{"severity": "major", "origin_task_id": "B-1", "stage": "review"}]))
        self.assertEqual(self.rows()[-1]["review_outcome"], "pass")

    def test_review_record_under_the_review_tasks_name_is_not_read(self):
        self.review_file("B-1-sec-r3", ["High"], [])
        out = self.finish(self.j("B-1-sec-r3"))
        self.assertIn("被审任务", "".join(out["warnings"]))
        self.assertNotIn("review_rounds", self.rows()[-1])

    def test_origin_must_be_a_registered_non_review_task(self):
        for oid in ("B-9", "B-1-sec-r3", None):
            with self.subTest(oid):
                fi = [{"severity": "major", "origin_task_id": oid, "stage": "review"}]
                self.assertIn("origin_task_id", self.finish(self.j("B-1-sec-r3", found_issues=fi), rc=2))


class RoundsAndClose(RecordCase):
    IR = {"ran": True, "trigger": "high", "reviewer": "s-review", "findings": 2, "major": 0}
    RUN = {"goal": "g", "integration_pass": True, "capability_gaps": []}

    def test_rounds_come_from_the_record_of_the_base_task(self):
        self.register("B-1", "B-1-R2fix")
        self.review_file("B-1", ["Medium"], ["Medium"])
        kw = dict(sev="minor", n=2, review_outcome="rework", independent_review=self.IR)
        out = self.finish(self.j("B-1", **kw), self.j("B-1-R2fix", **kw))
        self.assertEqual([r["review_rounds"] for r in self.rows()], [2, 2])
        self.assertFalse([a for a in out["alerts"] if a["kind"] == "missing_review_rounds"])

    def test_close_refuses_missing_rounds(self):
        self.register("t1")
        self.finish(self.j("t1", sev="minor", n=2, independent_review=self.IR, review_outcome="pass_with_fixes"))
        self.assertIn("review_rounds", "".join(self.rec("close", self.RUN, 1)["problems"]))
        self.finish({"task_id": "t1", "review_rounds": 1})
        self.assertEqual(self.rec("close", self.RUN)["problems"], [])

    def test_close_refuses_a_merged_task_still_recorded_as_not_integrated(self):
        repo = os.path.join(self.tmp, "repo")
        git = lambda *a: subprocess.run(["git", "-C", repo, "-c", "user.name=x", "-c", "user.email=x@example.invalid", *a],
                                        check=True, capture_output=True, text=True).stdout.strip()
        os.makedirs(repo)
        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "a")
        git("checkout", "-q", "-b", "hq/t1")
        git("commit", "-q", "--allow-empty", "-m", "b")
        self.rec("register", {"project": "p", "host": "codex", "base": "main", "tasks": [
            {"task_id": "t1", "title": "t", "kind": "code", "risk": "low", "tier": "T2", "channel": "A", "model": "m", "effort": "low",
             "verify_level": "code", "owns": ["x"], "acceptance": "x"}]}, 0, "--repo", repo)
        self.rec("mark", None, 0, "--task", "t1", "--commit", git("rev-parse", "HEAD"), "--accepted")
        self.finish(self.j("t1"))
        self.assertEqual(self.rec("close", self.RUN)["problems"], [])        # 真没合入：不算问题
        git("checkout", "-q", "main")
        git("merge", "-q", "--ff-only", "hq/t1")
        self.assertIn("integrated", "".join(self.rec("close", self.RUN, 1)["problems"]))
        self.finish({"task_id": "t1"})
        self.assertEqual(self.rec("close", self.RUN)["problems"], [])


class EarlyDivergence(RecordCase):
    def kinds(self, sbr):
        sev = "major" if set(sbr) & set("CH") else "minor"
        d = self.finish(self.j("t1", sev=sev, n=1, review_outcome="rework", review_rounds=len(sbr.split(">")), severity_by_round=sbr))
        self.assertEqual(self.rec("status")["alerts"], d["alerts"])
        return [(a["kind"], a["value"]) for a in d["alerts"] if a["kind"].startswith("review_divergence")], d

    def test_two_rounds_in_a_row_warn_early(self):
        self.register("t1")
        got, d = self.kinds("H1>M1")
        self.assertEqual(got, [("review_divergence_early", 2)])
        self.assertIn("为何非补丁式修复", "".join(a["text"] for a in d["alerts"]))

    def test_quiet_after_the_streak_ended_and_replaced_by_the_stop_rule(self):
        self.register("t1")
        for sbr, want in (("M1>L1", []), ("M1>M1>L1", []), ("M1>0>M1", []), ("L1>M1>H1", [("review_divergence_early", 2)]),
                          ("M1>M1>M1", [("review_divergence", 3)])):
            with self.subTest(sbr):
                self.assertEqual(self.kinds(sbr)[0], want)


if __name__ == "__main__":
    unittest.main()
