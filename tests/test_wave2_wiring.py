"""第 2 波接线（C1–C3）的静态一致性检查。

C1：/hq-plan、/hq-blueprint、/hq-launch 和按计划执行的版本收口用上追溯表和冒烟复用；不自动部署。
C2：references/recipes/ 四份按变更类型追加验收的参考（视觉改动、重构、修 bug、需求升级），每份不超过一页；
    入口和第 2 步只在目标属于这几类时读对应的一份，可以组合；小修（第 0 步直接做）不读。
C3：子会话冷启动不新建速览文件；任务说明的“背景与入口”按需内联入口、命令和基线，/hq --pack 和 W 通道同样处理；
    复盘有“同类任务首个有效动作耗时和总 token”的对比口径，采不到的不造数据。
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills")
HQ = os.path.join(SKILLS, "hq")
SKILL_MD = os.path.join(HQ, "SKILL.md")
RECIPES = os.path.join(HQ, "references", "recipes")
RECIPE_FILES = ["visual.md", "refactor.md", "bugfix.md", "upgrade.md"]
# “一页”：不超过 60 行、2400 个字符（中文 A4 一页的量）
PAGE_LINES, PAGE_CHARS = 60, 2400


def read(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def section(text, title_re):
    """The '## …' section whose title matches, up to the next '## '."""
    m = re.search(r"^## [^\n]*%s[^\n]*\n" % title_re, text, re.M)
    if not m:
        return ""
    nxt = re.search(r"^## ", text[m.end():], re.M)
    return text[m.end():m.end() + nxt.start()] if nxt else text[m.end():]


def step0_item(n):
    s0 = section(read(SKILL_MD), "第 0 步")
    m = re.search(r"^%d\. .*?(?=^\d\. |\Z)" % n, s0, re.M | re.S)
    return m.group(0) if m else ""


class C1WiringTest(unittest.TestCase):
    def test_plan_checks_the_trace(self):
        t = read(os.path.join(SKILLS, "hq-plan", "SKILL.md"))
        self.assertIn("stage-status.py --docs <docs_root> --trace", t)
        self.assertIn("--trace", section(t, "完成标准"))

    def test_blueprint_gates_on_the_trace(self):
        t = read(os.path.join(SKILLS, "hq-blueprint", "SKILL.md"))
        self.assertIn("--trace", section(t, "关卡"))
        self.assertIn("--trace", section(t, "完成标准"))
        self.assertIn("未完全核对", t)

    def test_launch_uses_trace_and_reuses_smoke(self):
        t = read(os.path.join(SKILLS, "hq-launch", "SKILL.md"))
        c2 = [l for l in t.splitlines() if l.startswith("| c2 ")][0]
        self.assertIn("--trace", c2)
        self.assertIn("--smoke-check", c2)
        self.assertIn("--record-smoke", t)
        self.assertIn("项目已有的冒烟入口", t)
        self.assertIn("本技能不部署", t)

    def test_release_closing_in_backlog_mode_reuses_smoke(self):
        t = read(os.path.join(HQ, "references", "modes", "backlog.md"))
        self.assertIn("--smoke-check", t)
        self.assertIn("--record-smoke", t)
        self.assertIn("不部署", t)


class C2RecipesTest(unittest.TestCase):
    def test_four_recipes_exist(self):
        self.assertEqual(sorted(f for f in os.listdir(RECIPES) if f.endswith(".md")), sorted(RECIPE_FILES))

    def test_each_recipe_fits_one_page(self):
        for f in RECIPE_FILES:
            t = read(os.path.join(RECIPES, f))
            self.assertLessEqual(len(t.splitlines()), PAGE_LINES, f)
            self.assertLessEqual(len(t), PAGE_CHARS, "%s: %d 字符" % (f, len(t)))

    def test_entry_routes_each_recipe_and_allows_combining(self):
        item4 = step0_item(4)
        for f in RECIPE_FILES:
            self.assertIn("references/recipes/%s" % f, item4, f)
        self.assertIn("可以组合", item4)

    def test_step2_applies_recipes(self):
        s2 = section(read(SKILL_MD), "第 2 步")
        self.assertIn("references/recipes/", s2)

    def test_small_fix_path_reads_no_recipe(self):
        item2 = step0_item(2)
        self.assertTrue(item2)
        self.assertNotIn("recipes", item2)
        self.assertIn("小修不读", step0_item(4))

    def test_recipes_are_read_on_demand_only(self):
        for f in RECIPE_FILES:
            self.assertIn("按需读取", read(os.path.join(RECIPES, f)).split("\n", 3)[2], f)

    def test_visual_recipe(self):
        t = read(os.path.join(RECIPES, "visual.md"))
        for must in ("改前", "批准目标", "改后", "路由", "状态", "角色", "主题", "项目已有的截图工具",
                     "visual-diff.mjs capture", "visual-diff.mjs compare", "退出码 3"):
            self.assertIn(must, t, must)
        self.assertIn("不做全量", t)

    def test_refactor_recipe(self):
        t = read(os.path.join(RECIPES, "refactor.md"))
        for must in ("先锁定行为", "同一组输入", "输出", "副作用", "兼容", "codemod", "允许的差异", "## 写进任务说明"):
            self.assertIn(must, t, must)
        self.assertIn("```", t)

    def test_bugfix_recipe(self):
        t = read(os.path.join(RECIPES, "bugfix.md"))
        for must in ("先失败、后通过", "故障日志", "定向断言", "未复现说明", "VERIFY"):
            self.assertIn(must, t, must)

    def test_upgrade_recipe_analyses_impact_before_aligning_docs(self):
        t = read(os.path.join(RECIPES, "upgrade.md"))
        self.assertIn("影响分析", t)
        self.assertIn("--trace", t)
        self.assertLess(t.index("影响分析"), t.index("对齐文档"))


class C3ColdStartTest(unittest.TestCase):
    def brief_section(self):
        t = read(os.path.join(HQ, "references", "brief-template.md"))
        m = re.search(r"## 背景与入口\n(.*?)\n## ", t, re.S)
        return t, m.group(1) if m else ""

    def test_brief_inlines_entry_commands_and_baseline(self):
        t, sec = self.brief_section()
        for must in ("入口", "命令", "基线"):
            self.assertIn(must, sec, must)
        self.assertIn("按需内联", t)

    def test_no_overview_file(self):
        for p in (os.path.join(HQ, "references", "brief-template.md"), SKILL_MD,
                  os.path.join(HQ, "references", "modes", "federated.md"), os.path.join(HQ, "references", "runtimes.md")):
            self.assertNotIn("速览文件", read(p).replace("不新建速览文件", ""), p)

    def test_pack_and_w_channel_inline_the_same(self):
        self.assertIn("入口、命令和基线", read(os.path.join(HQ, "references", "modes", "federated.md")))
        rt = read(os.path.join(HQ, "references", "runtimes.md"))
        w = rt[rt.index("### W："):rt.index("### F：")]
        self.assertIn("入口、命令和基线", w)

    def test_comparison_caliber_documented_without_inventing_data(self):
        t = read(os.path.join(HQ, "references", "metrics-schema.md"))
        sec = section(t, "冷启动")
        self.assertIn("首个有效动作耗时", sec)
        self.assertIn("总 token", sec)
        self.assertIn("同宿主", sec)
        self.assertIn("没有采集", sec)
        self.assertIn("不估算", sec)


class C3PackHintTest(unittest.TestCase):
    """render-prompt：任务说明没写“背景与入口”的入口、命令和基线时给冷启动提示（不算模型中立的 warnings）。"""
    SCRIPT = os.path.join(HQ, "scripts", "federated-locks.py")

    def render(self, brief):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "S1.brief.md"), "w", encoding="utf-8") as fh:
                fh.write(brief)
            plan = {"repo": "git@github.com:acme/shop.git", "base_sha": "0123456789abcdef0123456789abcdef01234567",
                    "batches": [{"id": "S1", "title": "导出", "tasks": ["T-1"], "writes": ["apps/api/**"], "tier": "T2",
                                 "model": "m", "effort": "medium", "brief": "S1.brief.md"}]}
            with open(os.path.join(d, "plan.json"), "w", encoding="utf-8") as fh:
                json.dump(plan, fh)
            r = subprocess.run([sys.executable, self.SCRIPT, "render-prompt", "--plan", os.path.join(d, "plan.json")],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            md = subprocess.run([sys.executable, self.SCRIPT, "render-prompt", "--plan", os.path.join(d, "plan.json"),
                                 "--markdown"], capture_output=True, text=True).stdout
            return json.loads(r.stdout)["prompts"][0], md

    def test_missing_entry_gets_a_cold_start_hint(self):
        p, md = self.render("## 目标\n给 api 加导出接口。\n\n## 验收标准\n1. 返回 CSV\n")
        self.assertEqual(p["warnings"], [])
        self.assertTrue(p["cold_start"])
        self.assertIn("背景与入口", p["cold_start"][0])
        self.assertIn("冷启动", md)

    def test_inlined_entry_has_no_hint(self):
        p, _ = self.render("## 目标\n导出。\n\n## 背景与入口\n- 入口：apps/api/src/export.ts\n"
                           "- 命令：npm test -- export\n- 基线：0123456，相关测试在基线上通过\n")
        self.assertEqual(p["cold_start"], [])


if __name__ == "__main__":
    unittest.main()
