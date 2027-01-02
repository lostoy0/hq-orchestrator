"""2027-01-02 复盘（v0.37.1，项目 MatrixFutureLabs/x-miniapp）的回归用例。

- 非 inherit/unknown 模型缺 effort 时 register/retry/finish/close 警告并提示填 none，--lint 报 missing_effort；
- finish 检测到审核记录 JSON 含 triage=defer 且 followups 为空时提醒；
- close 未传 critical_path_min 时按依赖图（含子项、跳过异步 F 通道耗时）自动回填最长链实际活跃耗时；
- metrics.py 在 speedup > speedup_ceiling * 1.1 时报“关键路径口径异常”（不进 inconsistent，不剔除 actual/est）；
- review-protocol.md、skills/hq-retro/SKILL.md、CHANGELOG.md 新规则接线与待验证（历史冻结）解析。
"""
import importlib.util
import json
import os
import subprocess
import sys
import unittest

from test_retro_20261230 import RID, ROOT, SCRIPTS
from test_retro_20261231 import Case

spec = importlib.util.spec_from_file_location("hq_metrics_20270102", os.path.join(SCRIPTS, "metrics.py"))
metrics = importlib.util.module_from_spec(spec)
spec.loader.exec_module(metrics)

RUN_NO_CP = {
    "goal": "g", "integration_pass": True, "decisions": 0, "autonomy_stops": 0,
    "throttle_events": 0, "max_concurrency": 2, "plugin_version": "0.37.1", "capability_gaps": [],
}


class Base(Case):
    def batch(self, *ts, rc=0, run=RID, host="antigravity", **top):
        base = {
            "kind": "code", "risk": "low", "tier": "T2", "channel": "A",
            "model": "sonnet", "effort": "medium", "verify_level": "code",
            "owns": ["src/**"], "acceptance": "x",
        }
        doc = {
            "project": "p", "host": host, "base": "main",
            "tasks": [dict(base, title=t["task_id"], **t) for t in ts],
        }
        doc.update(top)
        return self.rec("register", doc, rc, run=run)

    def set_actual_min(self, mapping, run=RID):
        p = os.path.join(self.runs, run + ".jsonl")
        with open(p, encoding="utf-8") as fh:
            rows = [json.loads(x) for x in fh if x.strip()]
        for d in rows:
            if d.get("type") == "task" and d.get("task_id") in mapping:
                d["actual_min"] = mapping[d["task_id"]]
        with open(p, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(d, ensure_ascii=False) + "\n" for d in rows)

    def edit_reg(self, fn, run=RID):
        p = os.path.join(self.runs, run + ".tasks.json")
        with open(p, encoding="utf-8") as fh:
            reg = json.load(fh)
        fn(reg)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(reg, fh, ensure_ascii=False)

    def write_review(self, tid, rounds, path=None):
        p = path or os.path.join(self.tmp, ".hq", "reviews", tid + ".json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump({"independent": True, "trigger": "high", "reviewer": "rev-1", "rounds": rounds}, fh)
        return p


class MissingEffort(Base):
    def eff_warns(self, d):
        return [w for w in d.get("warnings", []) if "effort" in w and "none" in w]

    def test_register_warns_only_when_concrete_model_lacks_effort(self):
        d = self.batch(
            {"task_id": "t1", "model": "sonnet", "effort": None},
            {"task_id": "t2", "model": "pro", "effort": "none"},
            {"task_id": "t3", "model": "opus", "effort": "medium"},
            {"task_id": "t4", "model": "inherit", "effort": None, "host_model": "gemini-4-neon"},
            {"task_id": "t5", "model": "inherit", "effort": None, "host_model": "gemini-4-neon/high"},
        )
        ws = self.eff_warns(d)
        self.assertEqual(len(ws), 1, d.get("warnings"))
        self.assertIn("t1", ws[0])
        self.assertIn("t4", ws[0])
        for ok_id in ("t2", "t3", "t5"):
            self.assertNotIn(ok_id, ws[0])

    def test_retry_finish_and_close_warn_and_record_gap(self):
        self.batch({"task_id": "t1", "model": "sonnet", "effort": None})
        retry_d = self.rec("register", None, 0, "--retry", "t1", "--model", "opus")
        self.assertTrue(self.eff_warns(retry_d), retry_d)

        fin_d = self.finish(self.j("t1"))
        self.assertTrue(fin_d["ok"])
        self.assertTrue(self.eff_warns(fin_d), fin_d)

        close_d = self.rec("close", RUN_NO_CP)
        self.assertTrue(close_d["ok"])
        self.assertEqual(close_d["gaps"].get("effort"), ["t1"])
        self.assertTrue(self.eff_warns(close_d), close_d)

    def test_lint_reports_missing_effort_without_flagging_inherit_or_none(self):
        os.makedirs(self.runs, exist_ok=True)
        rows = [
            {"type": "task", "run_id": RID, "task_id": "t1", "model": "pro", "effort": None, "host": "antigravity",
             "kind": "code", "tier": "T2", "verify_level": "code", "verify_evidence": "ok", "verify_pass": True,
             "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}, "review_outcome": "pass"},
            {"type": "task", "run_id": RID, "task_id": "t2", "model": "pro", "effort": "none", "host": "antigravity",
             "kind": "code", "tier": "T2", "verify_level": "code", "verify_evidence": "ok", "verify_pass": True,
             "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}, "review_outcome": "pass"},
            {"type": "task", "run_id": RID, "task_id": "t3", "model": "inherit", "effort": None, "host": "antigravity",
             "kind": "code", "tier": "T2", "verify_level": "code", "verify_evidence": "ok", "verify_pass": True,
             "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}, "review_outcome": "pass"},
            {"type": "task", "run_id": RID, "task_id": "t4", "model": None, "effort": None, "host": "antigravity",
             "kind": "code", "tier": "T2", "verify_level": "code", "verify_evidence": "ok", "verify_pass": True,
             "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}, "review_outcome": "pass"},
            {"type": "task", "run_id": RID, "task_id": "t5", "model": "unknown", "effort": None, "host": "antigravity",
             "kind": "code", "tier": "T2", "verify_level": "code", "verify_evidence": "ok", "verify_pass": True,
             "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}, "review_outcome": "pass"},
            {"type": "run", "run_id": RID, "project": "p", "tasks": 5, "integration_pass": True,
             "plugin_version_at_start": "0.37.1", "plugin_version": "0.37.1"},
        ]
        with open(os.path.join(self.runs, RID + ".jsonl"), "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        res = self.metrics("--lint", rc=1)
        self.assertEqual(res["counts"]["missing_effort"], 1)
        me = [w for w in res["warnings"] if w["kind"] == "missing_effort"]
        self.assertEqual([w["task_id"] for w in me], ["t1"])
        self.assertIn("none", me[0]["message"])


class DeferFollowups(Base):
    def defer_warns(self, d):
        return [w for w in d.get("warnings", []) if "defer" in w and "followups" in w]

    def test_explicit_review_with_defer_warns_when_followups_empty(self):
        self.batch({"task_id": "t1", "risk": "high", "verify_level": "high"})
        rv = self.write_review("t1", [{"findings": [{"severity": "Low", "triage": "defer", "to": "B-10"}]}],
                               path=os.path.join(self.tmp, "explicit-t1.json"))
        d = self.finish(self.j("t1", review=rv, followups=[], review_outcome="pass_with_fixes", n=1, sev="minor"))
        self.assertTrue(d["ok"])
        self.assertEqual(len(self.defer_warns(d)), 1, d.get("warnings"))

    def test_auto_loaded_review_with_defer_warns_when_followups_omitted(self):
        self.batch({"task_id": "t1", "risk": "high", "verify_level": "high"})
        self.write_review("t1", [{"findings": [
            {"severity": "Low", "triage": "defer"},
            {"severity": "Low", "triage": "defer"},
        ]}])
        d = self.finish(self.j("t1", review_outcome="pass_with_fixes", n=2, sev="minor"))
        self.assertTrue(d["ok"])
        ws = self.defer_warns(d)
        self.assertEqual(len(ws), 1, d.get("warnings"))
        self.assertIn("2 条", ws[0])

    def test_no_warning_when_followups_present_or_no_defer(self):
        self.batch(
            {"task_id": "t1", "risk": "high", "verify_level": "high"},
            {"task_id": "t2", "risk": "high", "verify_level": "high"},
        )
        self.write_review("t1", [{"findings": [{"severity": "Low", "triage": "defer", "to": "B-10"}]}])
        self.write_review("t2", [{"findings": [{"severity": "Low", "triage": "reject", "reason": "ok"}]}])
        d = self.finish(
            self.j("t1", review_outcome="pass_with_fixes", n=1, sev="minor",
                   followups=[{"desc": "后续处理", "fixed_in": "B-10"}]),
            self.j("t2", review_outcome="pass_with_fixes", n=1, sev="minor"),
        )
        self.assertTrue(d["ok"])
        self.assertEqual(self.defer_warns(d), [])


class CriticalPathClose(Base):
    def test_auto_fills_diamond_dag_and_skips_f_weight(self):
        self.batch(
            {"task_id": "a", "items": ["i1"]},
            {"task_id": "b", "deps": ["i1"]},
            {"task_id": "f1", "channel": "F", "deps": ["a"]},
            {"task_id": "c", "deps": ["f1"]},
            {"task_id": "d", "deps": ["b", "c"]},
        )
        self.finish(self.j("a"), self.j("b"), self.j("f1", external_min=90), self.j("c"), self.j("d"))
        # longest sync chain: a(10) -> b(30) -> d(5) = 45; a(10) -> f1(F, weight 0) -> c(15) -> d(5) = 30
        self.set_actual_min({"a": 10, "b": 30, "f1": 90, "c": 15, "d": 5})
        self.rec("close", RUN_NO_CP)
        self.assertEqual(self.lines("run")[-1]["critical_path_min"], 45)

    def test_chained_through_f_keeps_sync_path_connected(self):
        self.batch(
            {"task_id": "a"},
            {"task_id": "f1", "channel": "F", "deps": ["a"]},
            {"task_id": "c", "deps": ["f1"]},
        )
        self.finish(self.j("a"), self.j("f1", external_min=50), self.j("c"))
        self.set_actual_min({"a": 10, "f1": 50, "c": 15})
        self.rec("close", RUN_NO_CP)
        self.assertEqual(self.lines("run")[-1]["critical_path_min"], 25)

    def test_explicit_value_kept_and_no_sync_leaves_none(self):
        self.batch({"task_id": "f1", "channel": "F"})
        self.finish(self.j("f1", external_min=20))
        self.rec("close", RUN_NO_CP)
        self.assertNotIn("critical_path_min", self.lines("run")[-1])

        self.batch({"task_id": "a"}, run="20270102-1000-explicit")
        self.rec("finish", [self.j("a")], run="20270102-1000-explicit")
        self.set_actual_min({"a": 10}, run="20270102-1000-explicit")
        self.rec("close", dict(RUN_NO_CP, critical_path_min=77), run="20270102-1000-explicit")
        self.assertEqual(self.lines("run", "20270102-1000-explicit")[-1]["critical_path_min"], 77)

    def test_cycle_in_deps_does_not_hang(self):
        self.batch({"task_id": "a"}, {"task_id": "b", "deps": ["a"]})
        self.edit_reg(lambda r: r["tasks"]["a"].update(deps=["b"]))
        self.finish(self.j("a"), self.j("b"))
        self.set_actual_min({"a": 10, "b": 20})
        self.rec("close", RUN_NO_CP)
        self.assertIn(self.lines("run")[-1]["critical_path_min"], (20, 30))


class CriticalPathAnomaly(Base):
    def _write_run(self, rid, wall, crit, acts, conc=3, ver="0.37.2"):
        os.makedirs(self.runs, exist_ok=True)
        rows = [
            {"type": "task", "run_id": rid, "task_id": "t%d" % i, "kind": "code", "tier": "T2",
             "model": "sonnet", "effort": "medium", "channel": "A", "host": "antigravity",
             "est_min": 10, "actual_min": a, "verify_level": "code", "verify_evidence": "ok",
             "verify_pass": True, "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
             "review_outcome": "pass", "attempts": 1}
            for i, a in enumerate(acts)
        ] + [
            {"type": "run", "run_id": rid, "project": "p", "tasks": len(acts), "wall_min": wall,
             "critical_path_min": crit, "max_concurrency": conc, "integration_pass": True,
             "plugin_version_at_start": ver, "plugin_version": ver,
             "started_at": "2027-01-02T01:00:00Z", "ended_at": "2027-01-02T01:20:00Z"}
        ]
        with open(os.path.join(self.runs, rid + ".jsonl"), "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)

    def test_flags_anomaly_without_polluting_inconsistent(self):
        # speedup = 30/10 = 3.0; ceiling = 30/40 = 0.75; 3.0 > 0.75 * 1.1
        self._write_run("r-bad", wall=10, crit=40, acts=[10, 10, 10], conc=3)
        rep = self.metrics()
        eff = rep["efficiency"][0]
        self.assertTrue(eff["critical_path_anomaly"])
        self.assertEqual(eff["inconsistent"], [])
        self.assertEqual(rep["overview"]["critical_path_anomalies"], 1)
        # actual/est ratio stays included (not excluded as inconsistent)
        t2 = next(g for g in rep["by_tier"] if g["key"] == "T2")
        self.assertEqual(t2["ratio_n"], 3)
        self.assertTrue(any("关键路径口径异常" in s["message"] for s in rep["signals"] if s["scope"] == "run r-bad"))
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "metrics.py"), self.runs, "--format", "md"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("关键路径口径异常", r.stdout)

    def test_boundary_at_exact_1_1_does_not_flag(self):
        # speedup = 22/20 = 1.1; ceiling = 22/22 = 1.0; 1.1 == 1.0 * 1.1 -> no anomaly
        self._write_run("r-ok", wall=20, crit=22, acts=[11, 11], conc=2)
        rep = self.metrics()
        eff = rep["efficiency"][0]
        self.assertFalse(eff["critical_path_anomaly"])
        self.assertEqual(rep["overview"]["critical_path_anomalies"], 0)
        self.assertFalse(any("关键路径口径异常" in s["message"] for s in rep["signals"]))

    def test_check_changelog_evaluates_new_expressions(self):
        for i in range(3):
            self._write_run("r-%d" % i, wall=10, crit=10, acts=[10, 10, 10, 10], conc=4, ver="0.37.2")
        cl = os.path.join(self.tmp, "CL.md")
        with open(cl, "w", encoding="utf-8") as fh:
            fh.write(
                "## 未发布\n\n"
                "### A\n- **验收判定**：`overview.critical_path_anomalies <= 0 n>=3 since=0.37.2`\n- **状态**：待验证\n\n"
                "### B\n- **验收判定**：`coverage.fields.effort.rate == 1 n>=10 since=0.37.2`\n- **状态**：待验证\n"
            )
        res = {r["title"]: r for r in self.metrics("--check-changelog", cl)}
        self.assertEqual(res["A"]["verdict"], "达到")
        self.assertEqual(res["A"]["criteria"][0]["n"], 3)
        self.assertEqual(res["B"]["verdict"], "达到")
        self.assertEqual(res["B"]["criteria"][0]["n"], 12)


class DocsWiring(unittest.TestCase):
    def read(self, *parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
            return fh.read()

    def test_review_protocol_and_retro_rules(self):
        rp = self.read("skills", "hq", "references", "review-protocol.md")
        self.assertIn("适用高危任务仅同厂商审核时，收尾显式提醒补标不可用原因。", rp)
        self.assertIn("涉状态机/熔断/撤销标记时，R2 必须核验在线路径、晚订阅/重放路径、持久化重启路径三态一致性，任一未覆按发散走根因复审。", rp)
        retro = self.read("skills", "hq-retro", "SKILL.md")
        self.assertIn("跨项目冲突，待维护者裁决", retro)
        self.assertIn("待验证（历史冻结）", retro)
        cl = self.read("CHANGELOG.md")
        fmt = cl[cl.index("## 格式说明"):cl.index("\n---")]
        self.assertIn("跨项目冲突，待维护者裁决", fmt)
        self.assertIn("待验证（历史冻结）", fmt)

    def test_parse_changelog_recognizes_history_frozen(self):
        es = metrics.parse_changelog("## v0.1.0\n\n### old\n- **状态**：待验证（历史冻结）\n")
        self.assertEqual(es[0]["status"], "待验证")


if __name__ == "__main__":
    unittest.main()
