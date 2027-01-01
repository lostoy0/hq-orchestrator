"""2026-12-31 复盘（v0.35.0，项目 Vaultia）的回归用例。

- 独立审核没写是谁审的也收；6d 把审核任务自己也算进去；
- 跨批返修换了任务号（或换了 run），每条只有 1 轮，连续多轮 Medium 及以上没人报；
- 外派任务有各次用时却记成没有用时；手填的并发峰值比实际小，整个 run 的时间数据作废。
"""
import json
import os
import unittest

from test_retro_20261230 import RID
from test_retro_20261231 import NEXT, RUN, Case, metrics

THIRD = "20261231-1200-third"


class Reviewer(Case):
    def review(self, tid="t1", rc=0, **kw):
        d = os.path.join(self.tmp, ".hq", "reviews")
        os.makedirs(d, exist_ok=True)
        rv = dict({"task_id": tid, "independent": True, "trigger": "high", "rounds": [{"findings": []}]}, **kw)
        p = os.path.join(d, tid + "-x.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(rv, fh)
        return self.rec("finish", [self.j(tid, review=p)], rc)

    def test_review_file_must_name_its_reviewer(self):
        self.register("t1")
        for bad in ({}, {"reviewer": " "}, {"reviewer": "t1"}, {"reviewer": "main"}):
            self.assertIn("reviewer", json.dumps(self.review(rc=1, **bad)["problems"]), bad)
        self.review(reviewer="session-abc")
        self.assertEqual(self.lines("task")[-1]["independent_review"]["reviewer"], "session-abc")

    def test_same_context_review_needs_no_reviewer(self):
        self.register("t1")
        self.review(independent=False, context="same")

    def test_hand_filled_review_must_name_its_reviewer_too(self):
        self.register("t1", "t2")
        ir = {"ran": True, "trigger": "high", "findings": 0, "major": 0}
        d = self.rec("finish", [self.j("t1", independent_review=ir, review_rounds=1)], 1)
        self.assertIn("reviewer", d["problems"][0])
        d = self.rec("finish", [self.j("t1", independent_review=dict(ir, reviewer="t2"), review_rounds=1)], 1)
        self.assertIn("t2", d["problems"][0])
        self.rec("finish", [self.j("t1", independent_review=dict(ir, reviewer="s-1"), review_rounds=1)])
        self.assertEqual(metrics.check_task(self.lines("task")[-1]), [])

    def test_6d_leaves_out_review_tasks(self):
        ir = {"ran": True, "trigger": "high", "findings": 0, "major": 0}
        got = metrics.independent_review([{"kind": "review", "independent_review": ir}, {"kind": "code", "independent_review": dict(ir, findings=2)},
                                          {"kind": "review", "independent_review": dict(ir, ran=False)}])
        self.assertEqual((got["ran"], got["not_run"], got["by_trigger"][0]["found"]), (1, 0, 1))
        self.assertEqual(metrics.independent_review([{"kind": "review", "independent_review": ir}]), {})

    def test_reviewer_is_not_exported(self):
        row = {"type": "task", "run_id": "r", "task_id": "t", "independent_review": {"ran": True, "reviewer": "secret-session"}}
        self.assertNotIn("secret-session", json.dumps(metrics.anon_task(row, "h", 1, {})))


class Chain(Case):
    def fin(self, tid, sbr, run, **kw):
        n = len(sbr.split(">"))
        major = "H" in sbr
        return self.rec("finish", [self.j(tid, "major" if major else "minor", 9, review_outcome="rework", review_rounds=n, severity_by_round=sbr, **kw)], run=run)

    def kinds(self, d, tid):
        return {a["kind"]: a["value"] for a in d["alerts"] if a.get("task_id") == tid and a["kind"].startswith("review_")}

    def three(self, last="M1"):
        self.one("fix-a", RID)
        self.fin("fix-a", "M1", RID)
        self.one("fix-b", NEXT, chain=RID + "/fix-a")
        b = self.fin("fix-b", "H1", NEXT)
        self.one("fix-c", THIRD, chain=NEXT + "/fix-b")
        return b, self.fin("fix-c", last, THIRD)

    def test_third_round_across_runs_raises_the_hard_alert(self):
        b, c = self.three()
        self.assertEqual(self.kinds(b, "fix-b").get("review_divergence_early"), 2)
        self.assertEqual(self.kinds(c, "fix-c").get("review_divergence"), 3)
        self.assertIn("M1>H1>M1", json.dumps(c["alerts"]))
        self.assertEqual(self.lines("task", THIRD)[-1]["review_rounds"], 1)
        self.assertEqual(self.lines("task", THIRD)[-1]["chain"], NEXT + "/fix-b")
        div = self.metrics()["review_divergence"]
        self.assertEqual([(x["task_id"], x["streak"], x["severity_by_round"]) for x in div], [("fix-c", 3, "M1>H1>M1")])

    def test_rounds_of_the_whole_chain_count_towards_the_limit(self):
        _, c = self.three()
        self.assertEqual(self.kinds(c, "fix-c").get("review_rounds"), 3)

    def test_clean_last_round_ends_the_streak(self):
        _, c = self.three("L1")
        self.assertNotIn("review_divergence", self.kinds(c, "fix-c"))
        self.assertEqual(self.metrics()["review_divergence"], [])

    def test_later_clean_link_does_not_repeat_an_old_streak(self):
        self.three()
        self.one("fix-d", "20261231-1300-d", chain=THIRD + "/fix-c")
        d = self.fin("fix-d", "0", "20261231-1300-d")
        self.assertNotIn("review_divergence", self.kinds(d, "fix-d"))
        self.assertEqual([x["task_id"] for x in self.metrics()["review_divergence"]], ["fix-c"])

    def test_longer_chain_is_reported_once(self):
        self.three()
        self.one("fix-d", "20261231-1300-d", chain=THIRD + "/fix-c")
        self.fin("fix-d", "M2", "20261231-1300-d")
        self.assertEqual([(x["task_id"], x["streak"]) for x in self.metrics()["review_divergence"]], [("fix-d", 4)])

    def test_chain_within_one_run_and_same_id_in_the_next(self):
        self.one("fix-a", RID)
        self.fin("fix-a", "M1", RID)
        self.one("fix-b", RID, chain="fix-a")
        self.fin("fix-b", "M1", RID)
        self.one("fix-b", NEXT, chain=RID + "/fix-b")
        self.assertEqual(self.kinds(self.fin("fix-b", "M1", NEXT), "fix-b").get("review_divergence"), 3)

    def test_register_refuses_a_chain_it_cannot_follow(self):
        self.one("t1", RID)
        self.one("rv", RID, kind="review", owns=None)
        base = {"title": "x", "kind": "code", "risk": "high", "tier": "T2", "channel": "A", "model": "opus", "effort": "low",
                "verify_level": "code", "owns": ["src/**"], "acceptance": "x"}
        for tid, kw in (("t2", {"chain": "nope"}), ("t2", {"chain": "20200101-0000-x/t1"}), ("t2", {"chain": "t2"}), ("t2", {"chain": 3}),
                        ("t2", {"chain": "rv"}), ("rv2", {"kind": "review", "chain": "t1"})):
            out = self.rec("register", {"project": "p", "host": "antigravity", "base": "main", "tasks": [dict(base, task_id=tid, **kw)]}, 2)
            self.assertIn("chain", out, kw)

    def test_cumulative_rounds_in_a_chained_task_are_pointed_out(self):
        self.one("fix-a", RID)
        self.fin("fix-a", "M1", RID)
        self.one("fix-b", NEXT, chain=RID + "/fix-a")
        self.assertIn("只写本轮", json.dumps(self.fin("fix-b", "M1>M2", NEXT)["warnings"], ensure_ascii=False))

    def test_anonymous_export_keeps_the_chain(self):
        self.three()
        out = self.metrics("--export-anon")
        self.assertNotIn("fix-", json.dumps(out))
        self.assertEqual([x["streak"] for x in out["summary"]["review_divergence"]], [3])


class Minutes(Case):
    def facts(self, tid, *atts):
        d = os.path.join(self.tmp, ".hq", "dispatch-facts")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, tid + ".json"), "w", encoding="utf-8") as fh:
            json.dump([dict({"attempt": n + 1, "status": "DONE"}, **x) for n, x in enumerate(atts)], fh)

    def test_dispatched_task_taken_back_keeps_the_minutes_it_has(self):
        self.one("f1", RID, channel="F")
        self.facts("f1", {"minutes": 12, "decision": "rework"}, {"minutes": 8, "decision": "cancel"})
        d = self.rec("finish", [self.j("f1", handoffs=1)])
        self.assertEqual(self.lines("task")[-1]["actual_min"], 20)
        self.assertIn("external_min", json.dumps(d["warnings"]))

    def test_zero_or_missing_minutes_are_pointed_out(self):
        self.one("f1", RID, channel="F")
        self.one("w1", RID, channel="W")
        self.one("m1", RID, channel="main")
        d = self.rec("finish", [self.j("f1"), self.j("w1"), self.j("m1")])
        hits = [w for w in d["warnings"] if "actual_min" in w]
        self.assertEqual([h.split()[0] for h in hits], ["f1", "w1", "m1"])

    def close_with(self, spans, **doc):
        """spans: {task: (channel, start minute, minutes)}"""
        for tid, (ch, _, _) in spans.items():
            self.one(tid, RID, channel=ch)
        self.rec("finish", [self.j(tid, cost_missing_reason="x") for tid in spans])
        p = os.path.join(self.runs, RID + ".jsonl")
        out = []
        for d in map(json.loads, open(p, encoding="utf-8")):
            if d["type"] == "task":
                _, s, m = spans[d["task_id"]]
                d.update(dispatched_at="2026-12-31T10:%02d:00Z" % s, finished_at="2026-12-31T10:59:00Z", actual_min=m)
            out.append(d)
        with open(p, "w", encoding="utf-8") as fh:
            fh.writelines(json.dumps(d) + "\n" for d in out)
        d = self.rec("close", dict(RUN, **doc))
        return self.lines()[-1].get("max_concurrency"), [w for w in d["warnings"] if "max_concurrency" in w]

    def test_close_uses_the_measured_peak_when_the_hand_filled_one_is_lower(self):
        n, warn = self.close_with({"a": ("A", 0, 20), "b": ("B", 10, 20), "c": ("W", 15, 3), "d": ("A", 30, 5), "f": ("F", 0, 50)}, max_concurrency=1)
        self.assertEqual((n, len(warn)), (3, 1))

    def test_close_keeps_a_higher_hand_filled_number(self):
        self.assertEqual(self.close_with({"a": ("A", 0, 10), "b": ("A", 10, 10)}, max_concurrency=2), (2, []))


if __name__ == "__main__":
    unittest.main()
