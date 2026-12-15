"""doc-check.py：合格文档不被误报（E2），空心、自报豁免的文档不被放过（E4）。

反例来自 2026-12-15 交叉评审：AG-12、AG-D02（误报），CX-12、D-10、D-11、D-12（漏放）。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_doc_check as td  # noqa: E402

PRD, ARCH, RESEARCH = td.PRD, td.ARCH, td.RESEARCH
PRD_TPL = os.path.join(td.ROOT, "skills", "hq-prd", "template.md")


def errs_of(out):
    return "\n".join(out["errors"])


class CodeFenceTest(unittest.TestCase):
    """E2 / AG-12：代码块里的 `# 注释` 不是标题，不能截断章节。"""

    def test_arch_code_comment_does_not_cut_section(self):
        arch = ARCH.replace("## 2. 系统上下文\n", "## 2. 系统上下文\n本地起网关：\n\n```bash\n# Start local gateway\nmake up\n```\n\n", 1)
        rc, out = td.run_arch(arch=arch)
        self.assertEqual(rc, 0, out)
        self.assertFalse([x for x in out["errors"] if "Mermaid" in x], out["errors"])

    def test_prd_code_comment_does_not_cut_requirement(self):
        prd = PRD.replace("- 验收标准：\n  1. 注册后收到验证邮件",
                          "- 接口示例：\n\n~~~yaml\n# 注册请求\nemail: a@b.c\n## 不是标题\n~~~\n\n- 验收标准：\n  1. 注册后收到验证邮件", 1)
        rc, out = td.run("prd", prd)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["summary"]["features"], 2)

    def test_heading_after_closed_fence_still_counts(self):
        body = "## A\n```\n# x\n```\n## B\n````md\n```\n## C\n```\n````\n### D\n"
        titles = [t for _, t, _, _ in td.dc.headings(body)]
        self.assertEqual(titles, ["A", "B", "D"])


class DependencyNoneTest(unittest.TestCase):
    """E2 / AG-12：基础模块写“依赖：无”是合法的。"""

    def test_dependency_none_is_allowed(self):
        rc, out = td.run_arch(arch=ARCH.replace("- 依赖：邮件服务", "- 依赖：无", 1))
        self.assertEqual(rc, 0, out)

    def test_other_fields_still_required(self):
        rc, out = td.run_arch(arch=ARCH.replace("- 职责：注册登录", "- 职责：无", 1))
        self.assertEqual(rc, 1)
        self.assertIn("M-01: 缺“职责”", errs_of(out))


class PlaceholderNarrowTest(unittest.TestCase):
    """E2 / AG-D02：标签、泛型、不等式不是模板占位符；真正的占位符照样报。"""

    def test_tags_generics_and_inequalities(self):
        prd = PRD.replace("  2. 密码错误 5 次锁定 10 分钟",
                          "  2. 密码错误 5 次锁定 10 分钟\n  3. 页面含 <input> 邮箱输入框并支持 List<Item>\n"
                          "  4. 输入框写成 <input placeholder=\"邮箱\">\n  5. 返回值见 `<功能名>` 这类写法", 1)
        prd = prd.replace("- 要求：首屏 2 秒内", "- 要求：首屏耗时 < 1.5s，成功率 > 99.9%，接口返回 Promise<Order>", 1)
        prd = prd.replace("以便同步数据", "以便在 <input> 里填过的邮箱下次直接用", 1)
        rc, out = td.run("prd", prd)
        self.assertEqual(rc, 0, out)
        self.assertFalse([w for w in out["warnings"] if "用户故事" in w], out["warnings"])

    def test_real_placeholders_still_caught(self):
        rc, out = td.run("prd", PRD.replace("2. 密码错误 5 次锁定 10 分钟", "2. <可检验的条件>").replace("- 要求：首屏 2 秒内", "- 要求：<可量化，如“首屏 2 秒内（4G，中端机）”>"))
        e = errs_of(out)
        self.assertIn("F-001: 还有占位符：<可检验的条件>", e)
        self.assertIn("NFR-001: 还有占位符", e)


class OfflineAndSourcesTest(unittest.TestCase):
    """E4 / D-12：离线模式固定给“未核实”警告；搜索结果页、重复链接不算来源。"""

    OFFLINE = RESEARCH.replace("mode: online", "mode: offline").replace(
        "# 记账 竞品调研\n", "# 记账 竞品调研\n\n> 本报告未联网，仅依据模型训练知识（截至 2026-06），所有结论未经核实。\n")

    def test_offline_is_flagged_unverified(self):
        rc, out = td.run("research", self.OFFLINE)
        self.assertEqual(rc, 0, out)
        self.assertTrue(any("未核实" in w for w in out["warnings"]), out["warnings"])
        self.assertTrue(out["summary"]["unverified"])
        rc, out = td.run("research", RESEARCH)
        self.assertFalse(out["summary"]["unverified"])

    def test_search_result_pages_are_not_sources(self):
        t = RESEARCH
        for i in range(1, 8):
            t = t.replace("https://example.com/%d " % i, "https://www.google.com/search?q=记账+app ")
        rc, out = td.run("research", t)
        self.assertEqual(rc, 1, out)
        e = errs_of(out)
        self.assertIn("S1 是搜索结果页", e)
        self.assertIn("C-01: 深挖的竞品至少引用 5 个不同来源，现在 0 个", e)
        for url in ("https://www.baidu.com/s?wd=记账", "https://cn.bing.com/search?q=x", "https://duckduckgo.com/?q=x"):
            rc, out = td.run("research", RESEARCH.replace("https://example.com/7 ", url + " "))
            self.assertIn("S7 是搜索结果页", errs_of(out), url)

    def test_same_page_cited_under_several_ids_counts_once(self):
        t = RESEARCH
        for i in range(1, 6):
            t = t.replace("https://example.com/%d " % i, "https://example.com/pricing ")
        rc, out = td.run("research", t)
        self.assertEqual(rc, 1, out)
        self.assertIn("C-01: 深挖的竞品至少引用 5 个不同来源，现在 1 个", errs_of(out))


class NotApplicableReasonTest(unittest.TestCase):
    """E4 / D-11：“不适用”“不做”要带原因，写“无”不算。"""

    def test_feature_ui_not_applicable_needs_reason(self):
        for bad in ("- 界面状态：不适用\n", "- 界面状态：不适用（无）\n", "- 界面状态：不适用：-\n"):
            rc, out = td.run("prd", PRD.replace("- 界面状态：不适用（只有接口）\n", bad, 1))
            self.assertEqual(rc, 1, bad)
            self.assertIn("F-002: 界面状态写了“不适用”", errs_of(out), bad)

    def test_single_state_not_applicable_needs_reason(self):
        rc, out = td.run("prd", PRD.replace("无权限：不适用（公开页面）", "无权限：不适用", 1))
        self.assertEqual(rc, 1)
        self.assertIn("F-001: 界面状态里的“不适用”要写原因", errs_of(out))

    def test_launch_item_reason_cannot_be_none(self):
        rc, out = td.run("prd", PRD.replace("| 注销账号 | 不做：首版不需要 |", "| 注销账号 | 不做：无 |", 1))
        self.assertEqual(rc, 1)
        self.assertIn("“注销账号”", errs_of(out))


class PlaceholderFullTextTest(unittest.TestCase):
    """E4 / D-10：占位符全文检查，不只看需求块。"""

    def test_placeholders_outside_requirement_blocks(self):
        prd = PRD.replace("# 记账 需求文档", "# <产品名> 需求文档", 1).replace("独立开发者。", "<目标用户是谁>", 1).replace("首版只做记账。", "…", 1)
        rc, out = td.run("prd", prd)
        self.assertEqual(rc, 1, out)
        e = errs_of(out)
        self.assertIn("<产品名>", e)
        self.assertIn("<目标用户是谁>", e)
        self.assertIn("范围: 还有占位符：…", e)

    def test_template_with_a_few_edits_is_not_clean(self):
        t = td.read(PRD_TPL)
        for old, new in (("updated: YYYY-MM-DD", "updated: 2026-12-15"), ("### F-001 <功能名>", "### F-001 功能"),
                         ("- 用户故事：作为<角色>，我想<做什么>，以便<得到什么>", "- 用户故事：待定"),
                         ("  1. <可检验的条件>", "  1. 功能正常"),
                         ("- 界面状态：空：… / 加载：… / 错误：… / 无权限：… / 首次使用：…", "- 界面状态：不适用"),
                         ("### NFR-001 <名称>", "### NFR-001 性能"), ("- 要求：<可量化，如“首屏 2 秒内（4G，中端机）”>", "- 要求：要快"),
                         ("  1. <怎么测>", "  1. 没问题")):
            self.assertIn(old, t)
            t = t.replace(old, new, 1)
        for it in td.dc.LAUNCH_ITEMS:
            t = t.replace("| %s | | |" % it, "| %s | 不做：无 | |" % it, 1)
        t = t.replace("| 编号 | 标题 | 优先级 | 建议版本 | 出处 |\n|---|---|---|---|---|\n",
                      "| 编号 | 标题 | 优先级 | 建议版本 | 出处 |\n|---|---|---|---|---|\n| NFR-001 | | P0 | MVP | 第 5 节 |\n", 1)
        rc, out = td.run("prd", t)
        self.assertEqual(rc, 1, out)
        e = errs_of(out)
        self.assertIn("<产品名>", e)
        self.assertIn("界面状态写了“不适用”", e)

    def test_research_and_arch_full_text(self):
        rc, out = td.run("research", RESEARCH.replace("格局分散 [S1]。", "<一句话结论> [S1]。", 1))
        self.assertIn("<一句话结论>", errs_of(out))
        rc, out = td.run_arch(arch=ARCH.replace("- 目标：支撑首版。", "- 目标：<一两句，架构要支撑什么>", 1))
        self.assertIn("<一两句，架构要支撑什么>", errs_of(out))


class ModuleCycleTest(unittest.TestCase):
    """E4 / CX-12：模块依赖成环要报；标了“存量”的老环只提醒，新加的边闭合成环照样拦。"""

    CYCLE = ARCH.replace("- 依赖：邮件服务", "- 依赖：邮件服务、M-02", 1)

    def test_cycle_is_error(self):
        rc, out = td.run_arch(arch=self.CYCLE)
        self.assertEqual(rc, 1, out)
        self.assertIn("依赖有环：M-01 → M-02 → M-01", errs_of(out))
        self.assertEqual(out["summary"]["cycles"], 1)

    def test_self_dependency_is_error(self):
        rc, out = td.run_arch(arch=ARCH.replace("- 依赖：M-01", "- 依赖：M-02", 1))
        self.assertIn("依赖有环：M-02 → M-02", errs_of(out))

    def test_legacy_cycle_is_a_warning_new_edge_is_not(self):
        legacy = ARCH.replace("- 依赖：邮件服务", "- 依赖：邮件服务、M-02（存量：老代码互相调用，R3 拆）", 1) \
                     .replace("- 依赖：M-01", "- 依赖：M-01（存量循环）", 1)
        rc, out = td.run_arch(arch=legacy)
        self.assertEqual(rc, 0, out)
        self.assertTrue(any("存量循环依赖" in w for w in out["warnings"]), out["warnings"])
        # 只有一条边标了存量：另一条是新加的，成环就拦
        rc, out = td.run_arch(arch=ARCH.replace("- 依赖：邮件服务", "- 依赖：邮件服务、M-02（存量）", 1))
        self.assertEqual(rc, 1, out)
        self.assertIn("依赖有环", errs_of(out))


if __name__ == "__main__":
    unittest.main()
