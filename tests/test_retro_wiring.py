"""Wave 3 wiring of the retro loop (static checks on the documents).

E1: the CHANGELOG format and the schema doc define 验证方式 (回归 / 指标 / 观察, due point, 未观测、暂缓), and
    /hq-retro step 3 concludes by it.
E2: /hq-retro step 1 reads the previous retro report (its rejected suggestions and open evidence); the prompt
    carries back only entries whose status changed plus open evidence, whether or not there is a new suggestion;
    the prompt's test entry matches CI and ordinary changes do not bump the version.
E3: the retro checklist reads the stage section; the docs no longer say metrics.py ignores the stage fields."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RETRO = os.path.join(ROOT, "skills", "hq-retro", "SKILL.md")


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


def between(text, start, end):
    i = text.index(start)
    j = text.find(end, i + len(start))
    return text[i:j if j >= 0 else None]


class E1Format(unittest.TestCase):
    def test_changelog_format_defines_method(self):
        fmt = between(read("CHANGELOG.md"), "## 格式说明", "\n---")
        self.assertIn("**验证方式**", fmt)
        for w in ("回归", "指标", "观察", "到期", "未观测、暂缓", "合入即结案"):
            self.assertIn(w, fmt, w)
        self.assertIn("不强制", fmt)          # an expression is not required (裁决 5)
        self.assertIn("**复盘记录**", fmt)    # where a retro writes open evidence back

    def test_schema_doc_describes_method_columns(self):
        sec = between(read("skills", "hq", "references", "metrics-schema.md"), "CHANGELOG 验收判定", "\n## ")
        for w in ("验证方式", "可结案", "未观测、暂缓", "proposed_status", "status_changed"):
            self.assertIn(w, sec, w)

    def test_retro_step3_concludes_by_method(self):
        s3 = between(read("skills", "hq-retro", "SKILL.md"), "### 3.", "### 4.")
        for w in ("验证方式", "可结案", "人工判定", "观察中", "未观测、暂缓", "建议状态", "没写验证方式"):
            self.assertIn(w, s3, w)
        self.assertIn("无事故", s3)           # no incident is no proof
        self.assertIn("不批量改", s3)


class E2Writeback(unittest.TestCase):
    def setUp(self):
        self.s = read("skills", "hq-retro", "SKILL.md")

    def test_step1_reads_previous_report(self):
        s1 = between(self.s, "### 1.", "### 2.")
        self.assertIn(".hq/retro/", s1)
        self.assertIn("上一次复盘报告", s1)
        self.assertIn("被否决的建议", s1)
        self.assertIn("未决证据", s1)
        self.assertRegex(s1, r"\\d\{4\}-\\d\{2\}-\\d\{2\}|YYYY-MM-DD")   # only the tool's own dated reports

    def test_too_little_data_still_writes_back_status(self):
        # wave 3 sampling: "数据太少" must not swallow the write-back of 回归 / due 观察 entries
        s1 = between(self.s, "### 1.", "### 2.")
        line = [x for x in s1.splitlines() if "数据太少" in x][0]
        self.assertIn("状态回写", line)
        self.assertIn("不含阶段技能的 run", line)

    def test_status_only_prompt_adds_no_changelog_entry(self):
        tpl = between(self.s, "## 提示词模板", "## 注意")
        self.assertIn("只有状态回写和未决证据时不新增条目", tpl)

    def test_subagent_gets_previous_rejections(self):
        s2 = between(self.s, "### 2.", "### 3.")
        self.assertIn("被否决的建议", s2)

    def test_report_records_rejections(self):
        out = between(self.s, "## 输出", "## 导出脱敏数据")
        self.assertIn("被否决的建议", out)
        self.assertIn("状态回写", out)
        self.assertIn("未决证据", out)

    def test_prompt_does_not_depend_on_new_suggestions(self):
        out = between(self.s, "## 输出", "## 导出脱敏数据")
        self.assertNotIn("没有达到证据门槛的建议、也没有要撤回的改动", out)
        self.assertIn("状态有变化", out)
        self.assertIn("不输出提示词", out)    # still nothing when there is nothing to carry back

    def test_prompt_template_carries_status_and_evidence_only(self):
        tpl = between(self.s, "## 提示词模板", "## 注意")
        self.assertIn("## 状态回写", tpl)
        self.assertIn("## 未决证据", tpl)
        self.assertIn("状态没变", tpl)
        self.assertIn("**复盘记录**", tpl)
        self.assertIn("验证方式", tpl)         # new entries name how they are verified
        # test entry the same as CI, no version bump on ordinary changes, release through the script
        self.assertIn("for t in tests/test_*.sh", tpl)
        self.assertIn("python3 -m unittest discover tests", tpl)
        self.assertIn("scripts/bump-version.sh", tpl)
        self.assertIn("不要改版本号", tpl)


class E3Wiring(unittest.TestCase):
    def test_retro_checklist_reads_stage_section(self):
        s4 = between(read("skills", "hq-retro", "SKILL.md"), "### 4.", "### 5.")
        self.assertIn("6g", s4)
        self.assertIn("阶段", s4)
        self.assertIn("缺失率", s4)

    def test_docs_no_longer_say_ignored(self):
        self.assertNotIn("metrics.py` 目前忽略这些字段", read("skills", "hq", "references", "stages", "common.md"))
        self.assertNotIn("`metrics.py` 目前不汇总", read("skills", "hq", "references", "metrics-schema.md"))


if __name__ == "__main__":
    unittest.main()
