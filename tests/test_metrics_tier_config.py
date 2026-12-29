"""3k：按难度 × 首次派发的模型/思考深度比较，并给出默认搭配的结论。"""
import importlib.util
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("hq_metrics_tc", os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def tasks(model, good, bad, tier="T2", **kw):
    return [dict({"task_id": "%s%d" % (model, i), "kind": "code", "tier": tier, "model": model, "effort": "high", "est_min": 10, "actual_min": 9,
                  "attempts": 1 if i < good else 2, "review_rounds": 1, "run_id": "r%d" % (i % 2), "review_outcome": "pass" if i < good else "rework"}, **kw) for i in range(good + bad)]


def advice(ts):
    return m.by_tier_config(ts)[0]


class TierConfigTest(unittest.TestCase):
    def test_advice(self):
        self.assertEqual(advice(tasks("a", 4, 0))["advice"], "wait")                                # 不到 5 个
        self.assertEqual(advice(tasks("a", 9, 1))["advice"], "wait")                                # 没有可比的
        self.assertEqual(advice(tasks("a", 0, 12) + tasks("b", 1, 11))["advice"], "not_model")      # 都低：不是模型的问题
        self.assertEqual(advice(tasks("a", 6, 6) + tasks("b", 4, 2))["advice"], "wait")             # 差距可能是波动
        self.assertEqual(advice(tasks("a", 11, 1) + tasks("b", 2, 8))["advice"], "keep")
        got = advice(tasks("a", 2, 18) + tasks("b", 15, 0))
        self.assertEqual((got["advice"], got["from"], got["to"]), ("switch", "a/high", "b/high"))
        self.assertIn("用户确认", got["advice_text"])

    def test_old_records_and_a_single_run_do_not_justify_a_switch(self):
        """x-argus 真实数据：14/14 全来自一次没记审核轮数的旧运行，不能据此建议换默认。"""
        old = [dict(t, review_rounds=None) for t in tasks("b", 15, 0)]
        self.assertEqual(advice(tasks("a", 2, 18) + old)["advice"], "not_model")
        one = [dict(t, run_id="r9") for t in tasks("b", 15, 0)]
        got = advice(tasks("a", 2, 18) + one)
        self.assertEqual(got["advice"], "wait")
        self.assertIn("只来自 1 次运行", got["advice_text"])

    def test_failure_belongs_to_the_first_configuration(self):
        t = tasks("opus", 0, 1)[0]
        t["model_changes"] = [{"from": "sonnet/low", "to": "opus/high", "reason": "x"}]
        t["tier_changes"] = [{"from": "T1", "to": "T2", "reason": "x"}]
        self.assertEqual(m.first_config(t), ("T1", "sonnet/low"))
        t["dispatch_attempts"] = [{"attempt": 1, "model": "antigravity:gemini-helium", "effort": "xhigh", "est_min": 50, "minutes": 106,
                                   "status": "DONE", "decision": "cancel", "self_review_rounds": 9}]
        row = advice([t])["configs"][0]
        self.assertEqual((row["config"], row["late_k"], row["many_reviews_k"], row["taken_back"]), ("antigravity:gemini-helium/xhigh", 1, 1, 1))
        self.assertEqual(m.check_task(t), [])
        self.assertIsNone(m.first_config({"tier": "T2", "model": "inherit", "effort": "high"}))
        self.assertIsNone(m.first_config({"tier": "T2"}))

    def test_total_time_of_several_attempts_is_not_the_first_ones(self):
        row = advice(tasks("a", 1, 1, actual_min=30))["configs"][0]
        self.assertEqual((row["late_k"], row["late_n"]), (1, 1))

    def test_export_keeps_numbers_and_drops_text(self):
        t = dict(tasks("opus", 0, 1)[0], model_changes=[{"from": "sonnet/low", "to": "秘密/high", "reason": "私有说明"}],
                 dispatch_attempts=[{"attempt": 1, "model": "codex:gpt-6", "effort": "high", "minutes": 5, "decision": "私有说明"}])
        out = m.anon_task(t, "r", 1)
        self.assertEqual(out["model_changes"], [{"from": "sonnet/low", "to": "other/high"}])
        self.assertEqual((out["dispatch_attempts"][0]["minutes"], out["dispatch_attempts"][0]["decision"]), (5, "other"))
        self.assertNotIn("私有", json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
