"""原型检查与走查：P0 流程要有操作和终态断言、状态区块要有内容、“不适用”和 na 要写原因、
带账号走查不能把已退出的会话补回去、CI 上要真的跑走查测试（E6，以及 E4 里原型部分的 D-11）。

反例来自 2026-12-15 交叉评审：CX-11、CX-D5、D-06、D-11、D-20、D-22。
走查用例需要 node 和 playwright；CI 上设了 HQ_REQUIRE_PLAYWRIGHT=1，缺了就算失败而不是跳过。
"""
import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_prototype import PRD, WALK, Proto, have_playwright, read, write  # noqa: E402


def add_blank_page(p):
    """Copy the starter's page template as P-03 (every state block empty), declare all states, link it from home."""
    shutil.copy(os.path.join(p.dir, "pages", "_page-template.html"), os.path.join(p.dir, "pages", "report.html"))
    p.edit("pages/report.html", 'data-hq-page="P-xx"', 'data-hq-page="P-03"')
    p.edit("pages/home.html", '<h2 style="margin: 0;">我的事项</h2>', '<h2 style="margin: 0;">我的事项</h2><a href="report.html">报表</a>')
    m = p.manifest()
    m["pages"].append({"id": "P-03", "title": "报表", "file": "pages/report.html", "requirements": [], "auth": True,
                       "states": ["default", "empty", "loading", "error", "forbidden", "first"], "na": {}})
    p.set_manifest(m)


class StateBlockContentTest(unittest.TestCase):
    """D-06：照模板拷出来、六个状态区块都是空的页面不能算做了这些状态。"""

    def test_blank_template_page_fails(self):
        with Proto() as p:
            add_blank_page(p)
            rc, out = p.check()
            self.assertEqual(rc, 1, out)
            e = "\n".join(out["errors"])
            for s in ("default", "empty", "loading", "error", "forbidden", "first"):
                self.assertIn("P-03: 声明了 %s 状态，但 data-hq-state=\"%s\" 的区块是空的" % (s, s), e)

    def test_starter_blocks_have_content(self):
        with Proto() as p:
            rc, out = p.check()
            self.assertEqual(rc, 0, out)


class NaReasonTest(unittest.TestCase):
    """D-11：na 里一个字的原因（“无”）不算写了原因。"""

    def test_vague_na_reason(self):
        with Proto() as p:
            m = p.manifest()
            m["pages"][0]["na"] = {"empty": "无", "forbidden": "-", "first": "首次使用引导在首页"}
            p.set_manifest(m)
            rc, out = p.check()
            self.assertEqual(rc, 1, out)
            e = "\n".join(out["errors"])
            self.assertIn("P-01: na 里 empty 的原因“无”", e)
            self.assertIn("P-01: na 里 forbidden 的原因“-”", e)
            self.assertNotIn("first", e)

    def test_prd_not_applicable_without_reason_still_needs_a_page(self):
        with Proto() as p:
            prd = os.path.join(p.tmp, "prd.md")
            write(prd, PRD.replace("- 界面状态：不适用（后台任务）", "- 界面状态：不适用"))
            rc, out = p.check("--prd", prd)
            self.assertIn("F-004（P0）没有对应的页面", "\n".join(out["errors"]))
            write(prd, PRD)  # 带原因的“不适用”照旧豁免
            rc, out = p.check("--prd", prd)
            self.assertNotIn("F-004", "\n".join(out["errors"] + out["warnings"]))


class P0FlowTest(unittest.TestCase):
    """CX-11、D-20：只有直达页面的流程只算页面冒烟，不能算覆盖了 P0。"""

    def setUp(self):
        self.p = Proto().__enter__()
        self.prd = os.path.join(self.p.tmp, "prd.md")
        write(self.prd, PRD)
        m = self.p.manifest()
        m["pages"][0]["requirements"] = ["F-001"]
        m["pages"][1]["requirements"] = ["F-002", "F-003"]
        m["flows"][0]["requirements"] = ["F-001"]
        self.m = m

    def tearDown(self):
        self.p.__exit__()

    def check(self, flows):
        self.m["flows"] = self.m["flows"][:1] + flows
        self.p.set_manifest(self.m)
        return self.p.check("--prd", self.prd)

    def test_goto_only_flow_does_not_cover_p0(self):
        rc, out = self.check([{"id": "FL-02", "title": "直达列表", "requirements": ["F-002"], "account": "demo",
                               "steps": [{"goto": "P-02"}]}])
        self.assertEqual(rc, 1, out)
        self.assertIn("FL-02: 覆盖 P0 需求 F-002", "\n".join(out["errors"]))
        self.assertEqual(out["summary"]["smoke_flows"], ["FL-02"])

    def test_action_without_end_assertion(self):
        rc, out = self.check([{"id": "FL-02", "title": "新建", "requirements": ["F-002"], "account": "demo",
                               "steps": [{"goto": "P-02"}, {"see": "[data-testid=item-list]"}, {"click": "[data-testid=add]"}]}])
        self.assertEqual(rc, 1, out)
        self.assertIn("FL-02: 覆盖 P0 需求 F-002", "\n".join(out["errors"]))

    def test_real_flow_covers_p0(self):
        rc, out = self.check([{"id": "FL-02", "title": "新建一条", "requirements": ["F-002"], "account": "demo",
                               "steps": [{"goto": "P-02"}, {"click": "[data-testid=add]"}, {"see": "[data-testid=item-list]"}]}])
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["summary"]["smoke_flows"], [])

    def test_smoke_flow_for_non_p0_is_allowed(self):
        rc, out = self.check([{"id": "FL-02", "title": "直达列表", "requirements": ["F-003"], "account": "demo",
                               "steps": [{"goto": "P-02"}]}])
        self.assertFalse([x for x in out["errors"] if "FL-02" in x], out["errors"])
        self.assertTrue(any("F-002（P0）没有流程覆盖" in w for w in out["warnings"]), out["warnings"])
        self.assertEqual(out["summary"]["smoke_flows"], ["FL-02"])


class CiRunsWalkTest(unittest.TestCase):
    """D-22：CI 设了 HQ_REQUIRE_PLAYWRIGHT=1，走查测试缺 Playwright 时失败，不再悄悄跳过。"""

    def test_playwright_present_when_required(self):
        if os.environ.get("HQ_REQUIRE_PLAYWRIGHT") == "1":
            self.assertTrue(have_playwright(), "CI 要求跑原型走查测试，但 node 找不到 playwright")

    def test_workflow_installs_playwright(self):
        wf = read(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".github", "workflows", "test.yml"))
        self.assertIn("playwright\" install --with-deps chromium", wf)
        self.assertIn("HQ_REQUIRE_PLAYWRIGHT", wf)


@unittest.skipUnless(have_playwright(), "需要 node 和 playwright")
class WalkGapsTest(unittest.TestCase):
    def walk(self, d):
        r = subprocess.run(["node", WALK, d, "--format", "json", "--scale", "1"], capture_output=True, text=True, timeout=300)
        return r.returncode, json.loads(r.stdout) if r.stdout.strip().startswith("{") else r.stderr

    def test_blank_state_blocks_fail_the_walk(self):
        with Proto() as p:
            add_blank_page(p)
            rc, res = self.walk(p.dir)
            self.assertEqual(rc, 1, res)
            bad = {(r["page"], r["state"]) for r in res["pages"] if not r["ok"]}
            self.assertIn(("P-03", "default"), bad)
            self.assertIn(("P-03", "empty"), bad)
            self.assertTrue(all(r["ok"] for r in res["pages"] if r["page"] != "P-03"), res["pages"])
            self.assertTrue(any("是空的" in e for r in res["pages"] if r["page"] == "P-03" for e in r["errors"]))

    def test_signed_out_session_is_not_restored(self):
        with Proto() as p:
            m = p.manifest()
            m["flows"].append({"id": "FL-02", "title": "退出后不能直接回到首页", "requirements": [], "account": "demo",
                               "steps": [{"goto": "P-02"}, {"see": "[data-testid=item-list]"}, {"click": "[data-testid=sign-out]"},
                                         {"expect": "P-01"}, {"goto": "P-02"}, {"expect": "P-01"}]})
            m["flows"].append({"id": "FL-03", "title": "直达首页", "requirements": [], "account": "demo",
                               "steps": [{"goto": "P-02"}, {"expect": "P-02"}]})
            p.set_manifest(m)
            rc, res = self.walk(p.dir)
            flows = {f["flow"]: f for f in res["flows"]}
            self.assertTrue(flows["FL-02"]["ok"], flows["FL-02"])
            self.assertTrue(flows["FL-01"]["ok"], flows["FL-01"])
            self.assertEqual((flows["FL-01"]["kind"], flows["FL-03"]["kind"]), ("interaction", "smoke"))
            self.assertEqual(rc, 0, res)


if __name__ == "__main__":
    unittest.main()
