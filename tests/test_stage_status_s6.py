"""stage-status.py：蓝图跳过条件和发布回执（第 1 波 S6；CX-08、CX-28、CX-D3）。

- 蓝图判断“可跳过”要有本阶段的证据：对应当前内容和输入指纹的评审或走查记录，或明确批准的例外；
  只重查受影响的阶段（证据过期的那一个），其余照常跳过。
- 下一步命令用清单里实际的首版编号（原来写死 R1）。
- 发布回执：检查过的候选提交或构件、实际部署的版本、环境、冒烟和观察结果；没有回执显示“待发布”，不显示已上线。
"""
import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_stage_status import SCRIPT, Project, write, ss  # noqa: E402


def status(p):
    r = subprocess.run([sys.executable, SCRIPT, "--docs", p.docs, "--format", "json"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def by_stage(out):
    return {s["stage"]: s for s in out["stages"]}


def review(p, stage, blockers=0):
    rep = p.path("reviews/%s.md" % stage)
    write(rep, "# %s 评审\n\n- 无 blocker\n" % stage)
    return ss("--docs", p.docs, "--record-review", stage, "--report", rep, "--blockers", str(blockers))


class SkipEvidenceTest(unittest.TestCase):
    def test_ok_without_evidence_is_not_skippable(self):
        with Project() as p:
            st = by_stage(status(p))
            self.assertEqual(st["prd"]["state"], "ok")
            self.assertFalse(st["prd"]["skippable"])
            self.assertIsNone(st["prd"]["skip_evidence"])
            self.assertIn("prd", status(p)["recheck"])

    def test_current_review_makes_a_stage_skippable(self):
        with Project() as p:
            rc, out, err = review(p, "prd")
            self.assertEqual(rc, 0, err)
            st = by_stage(status(p))
            self.assertTrue(st["prd"]["skippable"])
            self.assertEqual(st["prd"]["skip_evidence"], "review")
            self.assertNotIn("prd", status(p)["recheck"])

    def test_review_goes_stale_when_the_stage_changes_and_only_that_stage_is_rechecked(self):
        with Project() as p:
            for s in ("research", "prd", "design", "arch", "plan"):
                self.assertEqual(review(p, s)[0], 0)
            self.assertEqual(status(p)["recheck"], [])
            p.edit("tech/architecture.md", "\n## ", "\n补一句说明。\n\n## ")
            out = status(p)
            st = by_stage(out)
            self.assertFalse(st["arch"]["skippable"])
            self.assertEqual(out["recheck"], ["arch"])
            self.assertTrue(st["design"]["skippable"])

    def test_review_goes_stale_when_the_upstream_changes(self):
        with Project() as p:
            self.assertEqual(review(p, "plan")[0], 0)
            p.edit("product/prd.md", "\n## ", "\n补一句需求说明。\n\n## ")
            st = by_stage(status(p))
            self.assertFalse(st["plan"]["skippable"])

    def test_review_with_blockers_is_no_evidence(self):
        with Project() as p:
            self.assertEqual(review(p, "prd", blockers=1)[0], 0)
            self.assertFalse(by_stage(status(p))["prd"]["skippable"])

    def test_review_report_must_exist(self):
        with Project() as p:
            rc, _, err = ss("--docs", p.docs, "--record-review", "prd", "--report", p.path("nope.md"), "--blockers", "0")
            self.assertEqual(rc, 2)
            self.assertIn("不存在", err)

    def test_approved_exception_is_evidence(self):
        with Project() as p:
            rc, _, err = ss("--docs", p.docs, "--approve-skip", "research", "--reason", "已有市场认识", "--by", "用户 2026-12-15")
            self.assertEqual(rc, 0, err)
            st = by_stage(status(p))
            self.assertTrue(st["research"]["skippable"])
            self.assertEqual(st["research"]["skip_evidence"], "exception")

    def test_exception_needs_reason_and_approver(self):
        with Project() as p:
            rc, _, err = ss("--docs", p.docs, "--approve-skip", "research", "--reason", "")
            self.assertEqual(rc, 2)

    def test_stage_that_is_not_ok_is_never_skippable(self):
        with Project() as p:
            self.assertEqual(review(p, "design")[0], 0)
            write(p.path("design/screens.md"), "")
            st = by_stage(status(p))
            self.assertNotEqual(st["design"]["state"], "ok")
            self.assertFalse(st["design"]["skippable"])


class NextCommandTest(unittest.TestCase):
    def test_uses_the_first_release_that_still_has_work(self):
        with Project() as p:
            bl = json.load(open(p.path("plan/backlog.json"), encoding="utf-8"))
            for r in bl["releases"]:
                r["id"] = {"R1": "MVP-1", "R2": "MVP-2"}[r["id"]]
            for x in bl["requirements"] + bl["tasks"]:
                if x.get("release"):
                    x["release"] = {"R1": "MVP-1", "R2": "MVP-2"}[x["release"]]
            write(p.path("plan/backlog.json"), json.dumps(bl, ensure_ascii=False))
            out = status(p)
            self.assertEqual(out["first_release"], "MVP-1")
            self.assertIn("MVP-1", out["next_command"])
            self.assertNotIn("R1", out["next_command"])

    def test_no_plan_no_command(self):
        with Project() as p:
            os.remove(p.path("plan/backlog.json"))
            self.assertIsNone(status(p)["next_command"])


class ReleaseReceiptTest(unittest.TestCase):
    def finish_r1(self, p):
        bl = json.load(open(p.path("plan/backlog.json"), encoding="utf-8"))
        for t in bl["tasks"]:
            if t.get("release") == "R1":
                t["status"] = "done"
        write(p.path("plan/backlog.json"), json.dumps(bl, ensure_ascii=False))

    def test_done_release_without_receipt_is_pending(self):
        with Project() as p:
            self.finish_r1(p)
            rel = {r["id"]: r for r in status(p)["releases"]}
            self.assertEqual(rel["R1"]["status"], "pending_release")
            self.assertEqual(rel["R2"]["status"], "in_progress")
            r = subprocess.run([sys.executable, SCRIPT, "--docs", p.docs], capture_output=True, text=True)
            self.assertIn("待发布", r.stdout)
            self.assertNotIn("已上线", r.stdout)

    def test_receipt_marks_it_released(self):
        with Project() as p:
            self.finish_r1(p)
            rc, _, err = ss("--docs", p.docs, "--record-release", "R1", "--candidate", "abc1234", "--deployed", "1.0.0",
                            "--env", "production", "--smoke", "登录、下单冒烟通过", "--observation", "上线 30 分钟错误率 0.1%")
            self.assertEqual(rc, 0, err)
            rel = {r["id"]: r for r in status(p)["releases"]}
            self.assertEqual(rel["R1"]["status"], "released")
            self.assertEqual(rel["R1"]["receipt"]["deployed"], "1.0.0")
            self.assertEqual(rel["R1"]["receipt"]["env"], "production")
            self.assertTrue(os.path.isfile(p.path("launch/releases.json")))

    def test_receipt_needs_every_fact(self):
        with Project() as p:
            rc, _, err = ss("--docs", p.docs, "--record-release", "R1", "--candidate", "abc1234", "--env", "production")
            self.assertEqual(rc, 2)
            self.assertIn("--deployed", err)

    def test_receipt_for_unknown_release_is_refused(self):
        with Project() as p:
            rc, _, err = ss("--docs", p.docs, "--record-release", "R9", "--candidate", "a", "--deployed", "1",
                            "--env", "prod", "--smoke", "ok", "--observation", "ok")
            self.assertEqual(rc, 2)
            self.assertIn("R9", err)


if __name__ == "__main__":
    unittest.main()
