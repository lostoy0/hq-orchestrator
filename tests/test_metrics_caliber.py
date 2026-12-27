"""C7 of the 2026-12-15 cross review (.hq/retro/2026-12-15-cross-review.md): counting rules.

A-06  a reviewed task without `attempts` is "尝试次数未知", not a failed first pass (the schema's own example).
A-07  `--last N` and the version filters no longer drop the newest batch that has no run line without saying so.
A-08  the escalation rate only counts tier changes upwards; downgrades are counted on their own.
A-03  the rework rate and the quality guard are over reviewed tasks, with the review coverage reported; one rework
      in five against none in five no longer turns an entry into 未达到.
A-19  a misspelled path in a 验收判定 is 无法解析, not 样本不足.
A-21  a run of over-cautious estimates gets a signal too.
CX-D9 an entry's manual conditions stay open next to the machine result: machine verdict, conditions still to be
      checked by hand, and the overall verdict are three separate things.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py")
SCHEMA = os.path.join(ROOT, "skills", "hq", "references", "metrics-schema.md")
sys.path.insert(0, os.path.join(ROOT, "skills", "hq", "scripts"))
import metrics  # noqa: E402


def task(tid="t1", run_id="r1", **kw):
    t = {"type": "task", "run_id": run_id, "task_id": tid, "kind": "code", "risk": "low", "tier": "T2",
         "model": "sonnet", "effort": "medium", "channel": "A", "verify_level": "code", "verify_evidence": "ok",
         "verify_pass": True, "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
         "review_outcome": "pass", "attempts": 1, "drift": False}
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

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def write(self, name, rows):
        p = self.path(name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n" for r in rows))
        return p

    def cli(self, *args, rc=0):
        r = subprocess.run([sys.executable, SCRIPT] + [str(a) for a in args], capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def rep(self, *args):
        return json.loads(self.cli(*args, "--format", "json").stdout)

    def changelog(self, text):
        p = self.path("CHANGELOG.md")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def check(self, data, text):
        return {e["title"]: e for e in self.rep(data, "--check-changelog", self.changelog(text))}


class AttemptsUnknown(Base):  # A-06
    def schema_examples(self):
        with open(SCHEMA, encoding="utf-8") as fh:
            text = fh.read()
        block = re.search(r"## task 记录.*?```json\n(.*?)```", text, re.S).group(1)
        return [json.loads(l) for l in block.splitlines() if l.strip()]

    def test_schema_example_is_not_a_failed_first_pass(self):
        rows = self.schema_examples()
        self.assertTrue(any(r.get("review_outcome") and "attempts" not in r for r in rows))  # the example in question
        p = self.write("ex.jsonl", rows)
        t2 = next(g for g in self.rep(p)["by_tier"] if g["key"] == "T2")
        self.assertEqual((t2["reviewed_n"], t2["attempts_unknown_n"], t2["first_pass_n"]), (2, 1, 1))
        self.assertEqual(t2["first_pass_rate"], 1.0)

    def test_boolean_attempts_is_not_one(self):
        st = metrics.fp_stats([task("a", attempts=True), task("b", attempts=1), task("c", attempts="1")])
        self.assertEqual((st["first_pass_k"], st["first_pass_n"], st["attempts_unknown_n"]), (1, 1, 2))

    def test_attempts_unknown_does_not_trigger_low_pass_signal(self):
        rows = [task("t%d" % i, attempts="__DEL__") for i in range(4)] + [task("x", attempts=2, review_outcome="rework")]
        r = self.rep(self.write("r1.jsonl", rows + [run(tasks=5)]))
        self.assertFalse([s for s in r["signals"] + r["suppressed_signals"] if "一次通过率" in s["message"]])
        md = self.cli(self.path("r1.jsonl")).stdout
        self.assertIn("尝试次数未知 4 条", md)


class LastAndVersionFilters(Base):  # A-07
    def data(self):
        self.write("20261201-ok1.jsonl", [task("t1", "20261201-ok1"), task("t2", "20261201-ok1"),
                                          run("20261201-ok1", tasks=2, started_at="2026-12-01T10:00:00Z")])
        self.write("20261202-ok2.jsonl", [task("t1", "20261202-ok2"), task("t2", "20261202-ok2"),
                                          run("20261202-ok2", tasks=2, started_at="2026-12-02T10:00:00Z")])
        # the newest batch: every task reworked, the session died before the run line was written
        self.write("20261203-crashed.jsonl", [task("t%d" % i, "20261203-crashed", review_outcome="rework", attempts=3)
                                              for i in range(1, 4)])
        return self.tmp

    def test_last_keeps_the_newest_batch_without_run_line(self):
        r = self.rep(self.data(), "--last", "2")
        self.assertEqual([q["run_id"] for q in r["quality"]["per_run"]], ["20261202-ok2", "20261203-crashed"])
        self.assertAlmostEqual(r["quality"]["overall"]["rework_rate"], 3 / 5)

    def test_run_without_any_time_is_kept_and_listed(self):
        self.data()
        self.write("crashed.jsonl", [task("t1", "crashed", review_outcome="rework")])
        r = self.rep(self.tmp, "--last", "1")
        ids = [q["run_id"] for q in r["quality"]["per_run"]]
        self.assertIn("crashed", ids)
        self.assertIn("20261203-crashed", ids)
        self.assertEqual(r["overview"]["runs_untimed"], ["crashed"])
        self.assertIn("没有时间信息", self.cli(self.tmp, "--last", "1").stdout)

    def test_version_filter_says_what_it_left_out(self):
        r = self.rep(self.data(), "--since-version", "0.24.6")
        self.assertEqual(r["overview"]["runs"], 2)
        self.assertEqual(r["overview"]["runs_excluded_unversioned"], ["20261203-crashed"])
        md = self.cli(self.tmp, "--since-version", "0.24.6").stdout
        self.assertIn("20261203-crashed", md)

    def test_changelog_does_not_judge_with_an_unplaced_newer_batch(self):
        text = ("## v0.24.6\n\n### x\n- **验收判定**：`quality.overall.rework_rate <= 0.2 n>=3`\n- **状态**：待验证\n")
        e = self.check(self.data(), text)["x"]
        c = e["criteria"][0]
        self.assertEqual((c["value"], c["verdict"]), (0.0, "样本不足"))
        self.assertIn("20261203-crashed", c["note"])
        self.assertEqual(c["unplaced_runs"], ["20261203-crashed"])

    def test_older_unversioned_batch_does_not_block(self):
        self.write("20261101-old.jsonl", [task("t1", "20261101-old")])
        self.write("20261201-ok1.jsonl", [task("t%d" % i, "20261201-ok1") for i in range(3)]
                   + [run("20261201-ok1", tasks=3, started_at="2026-12-01T10:00:00Z")])
        text = ("## v0.24.6\n\n### x\n- **验收判定**：`quality.overall.rework_rate <= 0.2 n>=3`\n- **状态**：待验证\n")
        self.assertEqual(self.check(self.tmp, text)["x"]["verdict"], "达到")


class EscalationDirection(Base):  # A-08
    def test_downgrades_are_not_escalations(self):
        score2 = {"scope": 2, "ambiguity": 1, "context": 1, "risk": 1, "verify": 1}
        score1 = {"scope": 1, "ambiguity": 1, "context": 1, "risk": 1, "verify": 1}
        rows = [task("t%d" % i, tier_changes=[{"from": "T3", "to": "T2", "reason": "比预估简单"}], score=score2)
                for i in range(6)]
        rows += [task("u%d" % i, tier_changes=[], score=score1) for i in range(6)]
        r = self.rep(self.write("r1.jsonl", rows + [run(tasks=12)]))
        t2 = next(g for g in r["by_tier"] if g["key"] == "T2")
        self.assertEqual((t2["escalation_rate"], t2["downgrade_rate"]), (0.0, 0.5))
        self.assertEqual((r["adjust"]["escalated"], r["adjust"]["downgraded"]), (0, 6))
        self.assertFalse([s for s in r["signals"] if "升档率偏高" in s["message"]])
        self.assertIn("降档任务数", self.cli(self.path("r1.jsonl")).stdout)

    def test_same_tier_and_unknown_changes(self):
        rows = [task("a", tier_changes=[{"from": "T2", "to": "T2", "reason": "辅助执行者失败，主宿主接手"}]),
                task("b", tier_changes=[{"reason": "升档"}]),
                task("c", tier_changes=[{"from": "T1", "to": "T2"}, {"from": "T2", "to": "T1"}])]
        r = self.rep(self.write("r1.jsonl", rows + [run(tasks=3)]))
        a = r["adjust"]
        self.assertEqual((a["escalated"], a["downgraded"], a["tier_change_unknown"]), (1, 1, 1))


def guard_runs(spec):
    """spec: {version: [review_outcome or None, ...]} -> runs dict in memory."""
    out = {}
    for v, outcomes in spec.items():
        out[v] = {"run": {"plugin_version": v}, "merges": [],
                  "tasks": [dict({"task_id": "t%d" % i}, **({"review_outcome": o} if o else {}))
                            for i, o in enumerate(outcomes)]}
    return out


class QualityGuardOverReviewed(Base):  # A-03, AG-08 #2
    def test_one_in_five_is_not_a_proven_drop(self):
        g = metrics.quality_guard(guard_runs({"0.1.0": ["pass"] * 5, "0.2.0": ["rework"] + ["pass"] * 4}), "0.2.0", None)
        self.assertIsNotNone(g)
        self.assertFalse(g["strong"])

    def test_one_in_five_blocks_but_does_not_fail_the_entry(self):
        rows = [task("t%d" % i, "before") for i in range(5)] + [run("before", tasks=5, plugin_version="0.1.0",
                                                                    plugin_version_at_start="0.1.0")]
        rows += [task("t0", "after", review_outcome="rework", attempts=2)] + [task("t%d" % i, "after") for i in range(1, 5)]
        rows += [run("after", tasks=5, plugin_version="0.2.0", plugin_version_at_start="0.2.0")]
        p = self.write("d/r.jsonl", rows)
        text = "## v0.2.0\n\n### 文档措辞\n- **验收判定**：`quality.overall.drift_rate <= 0.1 n>=5`\n- **状态**：待验证\n"
        e = self.check(os.path.dirname(p), text)["文档措辞"]
        self.assertEqual(e["criteria"][0]["verdict"], "达到")
        self.assertEqual(e["verdict"], "样本不足")
        self.assertIsNone(e["quality_guard"])
        self.assertIn("返工率", e["quality_watch"])

    def test_unreviewed_tasks_do_not_dilute(self):
        # AG-08 EXP 15: before 2/10 reworked; after five reviewed tasks all reworked plus 15 unreviewed ones
        runs = guard_runs({"0.1.0": ["rework"] * 2 + ["pass"] * 8, "0.2.0": ["rework"] * 5 + [None] * 15})
        g = metrics.quality_guard(runs, "0.2.0", None)
        self.assertTrue(g["strong"], g)
        self.assertIn("100%", g["text"])
        self.assertIn("5/20", g["text"])  # review coverage after the change

    def test_more_reviews_is_not_a_quality_drop(self):
        # A-03(b): 2 of 10 reviewed before (one reworked), 10 of 10 after (two reworked): 50% -> 20%
        runs = guard_runs({"0.1.0": ["rework", "pass"] + [None] * 8, "0.2.0": ["rework"] * 2 + ["pass"] * 8})
        self.assertIsNone(metrics.quality_guard(runs, "0.2.0", None))

    def test_rework_rate_is_over_reviewed_tasks(self):
        rows = [task("t0", review_outcome="rework"), task("t1")] + [task("t%d" % i, review_outcome="__DEL__")
                                                                    for i in range(2, 10)]
        q = self.rep(self.write("r1.jsonl", rows + [run(tasks=10)]))["quality"]["overall"]
        self.assertEqual((q["rework_rate"], q["rework_n"], q["review_coverage"]), (0.5, 2, 0.2))
        md = self.cli(self.path("r1.jsonl")).stdout
        self.assertIn("审核覆盖率 20.0%", md)

    def test_criterion_sample_is_reviewed_tasks(self):
        rows = [task("t%d" % i) for i in range(3)] + [task("u%d" % i, review_outcome="__DEL__") for i in range(7)]
        rep = metrics.build(metrics.load([self.write("r1.jsonl", rows + [run(tasks=10)])])[0], 0)
        res = metrics.eval_expr("quality.overall.rework_rate <= 0.2 n>=5", rep)
        self.assertEqual((res["n"], res["verdict"]), (3, "样本不足"))


class PathTypos(Base):  # A-19
    def data(self):
        return self.write("r1.jsonl", [task("t%d" % i) for i in range(5)] + [run(tasks=5)])

    def test_misspelled_field_is_unparseable(self):
        rep = metrics.build(metrics.load([self.data()])[0], 0)
        r = metrics.eval_expr("quality.overall.rework_ratee <= 0.2 n>=5", rep)
        self.assertEqual(r["verdict"], "无法解析")
        self.assertIn("rework_ratee", r["error"])
        r = metrics.eval_expr("quality.overall.insufficient == 0", rep)
        self.assertEqual(r["verdict"], "无法解析")  # not a number
        r = metrics.eval_expr("by_tier[key=T2].first_pass_ratee >= 0.8", rep)
        self.assertEqual(r["verdict"], "无法解析")
        r = metrics.eval_expr("median(scale_out[*].straggler_ratioo) <= 2", rep)
        self.assertEqual(r["verdict"], "无法解析")

    def test_no_matching_row_is_still_sample_too_small_but_said(self):
        rep = metrics.build(metrics.load([self.data()])[0], 0)
        r = metrics.eval_expr("by_tier[key=T9].first_pass_rate >= 0.8", rep)
        self.assertEqual(r["verdict"], "样本不足")
        self.assertIn("key=T9", r["note"])

    def test_valid_paths_without_data_stay_sample_too_small(self):
        rep = metrics.build(metrics.load([self.data()])[0], 0)
        for expr in ("capability_gaps.degraded_unapproved <= 0", "median(scale_out[*].straggler_ratio) <= 2",
                     "independent_review.ran >= 1", "by_score.scope[value=1].escalation_rate <= 0.3",
                     "quality.overall.rework_rate <= 0.2 n>=9"):
            self.assertEqual(metrics.eval_expr(expr, rep)["verdict"], "样本不足", expr)
        self.assertEqual(metrics.eval_expr("quality.overall.rework_rate <= 0.2 n>=5", rep)["verdict"], "达到")

    def test_entry_with_a_typo_is_unparseable(self):
        text = ("## v0.24.6\n\n### x\n- **验收判定**：`quality.overall.rework_ratee <= 0.2 n>=5`\n- **状态**：待验证\n")
        self.assertEqual(self.check(self.data(), text)["x"]["verdict"], "无法解析")


class PessimisticEstimates(Base):  # A-21
    def test_over_cautious_estimates_signal(self):
        rows = [task("t%d" % i, est_min=60, actual_min=a) for i, a in enumerate((10, 15, 17, 20, 25))]
        r = self.rep(self.write("r1.jsonl", rows + [run(tasks=5)]))
        s = [x for x in r["signals"] if "估时偏保守" in x["message"]]
        self.assertEqual({x["scope"] for x in s}, {"overall", "tier T2", "model/effort sonnet/medium"})
        self.assertIn("0.28", s[0]["message"])

    def test_no_signal_near_one(self):
        rows = [task("t%d" % i, est_min=60, actual_min=a) for i, a in enumerate((40, 50, 60, 70, 80))]
        r = self.rep(self.write("r1.jsonl", rows + [run(tasks=5)]))
        self.assertFalse([x for x in r["signals"] if "估时偏" in x["message"]])


MANUAL_ENTRY = """## v0.24.5

### 定向断言
- **改动**：x
- **验收指标**：
  - 接下来至少 5 项适用任务全部在 VERIFY 里给出定向断言。**无法机器判定**：需复盘时人工核对这些任务的 VERIFY。
  - code 级同类 major 漏网为零。机器判定的是所有漏网 major，“同类”需人工对照 `found_issues` 确认。
  - 用户环节问题不增加：code 级 `escaped_user` 不高于改动前，需复盘时人工对比。
- **验收判定**：`by_verify_level[key=code].escaped_major <= 0 n>=5 since=0.24.5`
- **状态**：待验证

### 只有机器条件
- **验收指标**：code 级漏网 major 为零。
- **验收判定**：`by_verify_level[key=code].escaped_major <= 0 n>=5 since=0.24.5`
- **状态**：待验证

### 机器没达到
- **验收指标**：返工率不超过 0；另需人工核对 VERIFY。
- **验收判定**：`quality.overall.rework_rate <= 0 n>=5 since=0.24.5`
- **状态**：待验证
"""


class ManualConditions(Base):  # CX-D9
    def data(self):
        rows = [task("t%d" % i, "a", review_outcome="rework" if i == 0 else "pass") for i in range(5)]
        rows += [run("a", tasks=5, plugin_version="0.24.5", plugin_version_at_start="0.24.5")]
        return self.write("d/a.jsonl", rows)

    def test_machine_pass_does_not_close_manual_conditions(self):
        res = self.check(os.path.dirname(self.data()), MANUAL_ENTRY)
        e = res["定向断言"]
        self.assertEqual(e["machine_verdict"], "达到")
        self.assertEqual(len(e["manual_conditions"]), 3)
        self.assertEqual(e["verdict"], "待人工核对")
        self.assertIn("VERIFY", e["manual_conditions"][0])

    def test_entry_without_manual_conditions(self):
        e = self.check(os.path.dirname(self.data()), MANUAL_ENTRY)["只有机器条件"]
        self.assertEqual((e["machine_verdict"], e["manual_conditions"], e["verdict"]), ("达到", [], "达到"))

    def test_machine_failure_is_not_softened(self):
        e = self.check(os.path.dirname(self.data()), MANUAL_ENTRY)["机器没达到"]
        self.assertEqual((e["machine_verdict"], e["verdict"]), ("未达到", "未达到"))
        self.assertEqual(len(e["manual_conditions"]), 1)

    def test_md_has_three_columns(self):
        p = self.changelog(MANUAL_ENTRY)
        md = self.cli(os.path.dirname(self.data()), "--check-changelog", p).stdout
        self.assertIn("| 条目 | 版本 | 机器判定 | 待人工核对 | 整项结论 | 依据 |", md)
        row = next(l for l in md.splitlines() if l.startswith("| 定向断言 |"))
        cells = [c.strip() for c in row.strip("|").split("|")]
        self.assertEqual((cells[2], cells[4]), ("达到", "待人工核对"))
        self.assertIn("人工", cells[3])

    def test_parser_collects_the_conditions(self):
        es = {e["title"]: e for e in metrics.parse_changelog(MANUAL_ENTRY)}
        self.assertEqual(len(es["定向断言"]["manual"]), 3)
        self.assertEqual(es["只有机器条件"]["manual"], [])


if __name__ == "__main__":
    unittest.main()
