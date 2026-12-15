"""第 1 波文档接线的静态检查：脚本行为改了，技能文档要按新脚本写（S1–S4、S6）。

S5 的结构与一致性检查在 test_doc_consistency.py。这里查的都是“该调用新入口的地方调用了，旧的矛盾写法不在了”。
主流程文档 = SKILL.md 加按需读取的 references/modes/*.md（S5 把可选模式移过去之后，接线可能落在其中任一处）。
"""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HQ = os.path.join(ROOT, "skills", "hq")
REF = os.path.join(HQ, "references")


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as fh:
        return fh.read()


def skill():
    return read(HQ, "SKILL.md")


def corpus():
    return skill() + "\n".join(read(p) for p in sorted(glob.glob(os.path.join(REF, "modes", "*.md"))))


def section(text, title_re):
    m = re.search(r"^(#+) .*%s.*$" % title_re, text, re.M)
    if not m:
        return ""
    level = len(m.group(1))
    rest = text[m.end():]
    n = re.search(r"^#{1,%d} " % level, rest, re.M)
    return rest[:n.start()] if n else rest


class S1MergeGateWiring(unittest.TestCase):
    def test_step8_drift_check_calls_the_gate(self):
        s8 = section(skill(), "第 8 步")
        self.assertIn("merge-gate.py check", s8)
        self.assertIn("merge-gate.py same", s8)
        self.assertNotRegex(s8, r"git diff --stat <基线>\.\.hq/<id>", "旧的查漂移写法要换成门禁")

    def test_sync_uses_the_same_gate(self):
        c = corpus()
        sync = [ln for ln in c.splitlines() if ln.startswith("| `/hq --sync`")]
        self.assertTrue(sync, "找不到 /hq --sync 的命令行")
        self.assertIn("merge-gate.py check", sync[0])


class S2DeliveryWiring(unittest.TestCase):
    def test_sync_partial_no_longer_marks_done_directly(self):
        sync = [ln for ln in corpus().splitlines() if ln.startswith("| `/hq --sync`")][0]
        self.assertNotIn("已完成任务标 `DONE`", sync)
        self.assertIn("record.py ready", sync)

    def test_federated_doc_partial_is_counted_per_item(self):
        fed = read(REF, "federated-sessions.md")
        self.assertIn("record.py ready", fed)
        self.assertNotRegex(fed, r"已完成(的)?任务标 ?`?DONE`?(、|，)未完成")

    def test_step8_names_the_four_states(self):
        s8 = section(skill(), "第 8 步")
        for word in ("进程退出", "已提交", "声明交付", "已验收", "已集成"):
            self.assertIn(word, s8)


class S3ReviewProtocol(unittest.TestCase):
    def setUp(self):
        self.p = os.path.join(REF, "review-protocol.md")

    def test_protocol_exists_with_the_eight_rules(self):
        self.assertTrue(os.path.isfile(self.p))
        t = read(self.p)
        for must in ("触发门槛", "不给小修", "首轮全量", "不看实现者的结论", "空历史", "同上下文复核", "结构化意见",
                     "采纳", "驳回", "延后", "次轮只看", "默认 2 轮", "高风险 3 轮", "不自动通过", "根因复核",
                     "迟到发现", "连续两轮同类", "连续三轮", "合入前审候选", "合入后复测组合"):
            self.assertIn(must, t, must)

    def test_f_channel_closing_follows_ruling_1(self):
        t = read(self.p)
        for must in ("Critical 和 High 清零", "逐条分诊", "验收、数据、权限、回滚", "修复引入", "理由和负责人"):
            self.assertIn(must, t, must)

    def test_review_record_format_matches_record_py(self):
        t = read(self.p)
        self.assertIn('"rounds"', t)
        self.assertIn('"severity"', t)
        self.assertIn("record.py finish", t)

    def test_stage_review_and_federated_loop_point_to_it(self):
        common = read(REF, "stages", "common.md")
        self.assertIn("review-protocol.md", section(common, "5\\. 评审协议"))
        fed = read(REF, "federated-sessions.md")
        self.assertIn("review-protocol.md", fed)
        self.assertNotIn("直至 **`0 Critical / 0 High / 0 Medium`", fed, "F 通道收口按裁决 1，不再要求 0 Medium")
        self.assertIn("review-protocol.md", section(skill(), "第 8 步"))

    def test_every_host_doc_says_whether_reviews_get_an_empty_history(self):
        for p in sorted(glob.glob(os.path.join(REF, "hosts", "*.md"))):
            self.assertIn("空历史派发", read(p), p)

    def test_high_risk_wording_is_one_rule(self):
        s8 = section(skill(), "第 8 步")
        self.assertNotIn("合并后另派独立审核", s8, "第 8 步原来一处写合并后审、一处写合入前审")
        self.assertIn("合入前审候选", s8)
        self.assertIn("合入后复测组合", s8)


class S4RecordWiring(unittest.TestCase):
    def test_step9_uses_the_record_command(self):
        s9 = section(skill(), "第 9 步")
        for cmd in ("record.py finish", "record.py close"):
            self.assertIn(cmd, s9)
        self.assertNotIn("主会话直接追加", s9)

    def test_dispatch_registers_the_whole_batch(self):
        s6 = section(skill(), "第 6 步")
        self.assertIn("record.py register", s6)

    def test_main_session_need_not_read_the_schema(self):
        s9 = section(skill(), "第 9 步")
        self.assertNotRegex(s9, r"字段定义以 `references/metrics-schema\.md` 为准")
        self.assertLess(len(s9.encode("utf-8")), 4000, "第 9 步应随记录命令缩短")

    def test_ledger_template_has_render_markers(self):
        s = skill()
        self.assertIn("<!-- hq:tasks -->", s)
        self.assertIn("<!-- /hq:tasks -->", s)
        self.assertIn("record.py ledger", s)


class S6BlueprintWiring(unittest.TestCase):
    def setUp(self):
        self.bp = read(ROOT, "skills", "hq-blueprint", "SKILL.md")

    def test_next_step_uses_the_first_release_in_the_plan(self):
        self.assertNotIn("/hq --backlog R1", self.bp)
        self.assertIn("next_command", self.bp)

    def test_skip_needs_evidence(self):
        self.assertIn("skippable", self.bp)
        self.assertIn("--record-review", self.bp)
        self.assertIn("recheck", self.bp)

    def test_plan_stage_next_step_is_not_hard_coded(self):
        plan = read(ROOT, "skills", "hq-plan", "SKILL.md")
        self.assertNotRegex(plan, r"下一步：`/hq --backlog <backlog\.json 路径> R1`")

    def test_launch_records_a_release_receipt(self):
        launch = read(ROOT, "skills", "hq-launch", "SKILL.md")
        self.assertIn("--record-release", launch)
        self.assertIn("待发布", launch)


if __name__ == "__main__":
    unittest.main()
