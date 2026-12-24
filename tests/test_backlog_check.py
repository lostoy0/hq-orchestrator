import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "backlog-check.py")

import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location("backlog_check", SCRIPT)
bc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bc)


def task(tid, release="R1", reqs=("F-001",), deps=(), owns=None, score=(1, 0, 1, 2, 0), tier="T2", **kw):
    t = {"id": tid, "release": release, "title": "task " + tid, "kind": "code",
         "requirements": list(reqs), "depends_on": list(deps), "owns": owns or ["src/%s/**" % tid],
         "acceptance": ["登录后跳到首页"], "verify_level": "high", "verify_cmd": "make test",
         "score": dict(zip(("scope", "ambiguity", "context", "risk", "verify"), score)),
         "tier_score": sum(score), "tier": tier, "est_min": 30, "status": "todo"}
    t.update(kw)
    return t


BASE = {
    "schema": "hq-backlog/1", "project": "demo", "updated": "2026-11-26",
    "based_on": {"prd": "docs/product/prd.md@1"},
    "requirements": [
        {"id": "F-001", "title": "login", "priority": "P0", "release": "R1"},
        {"id": "F-002", "title": "export", "priority": "P1", "release": "R2"},
        {"id": "F-003", "title": "themes", "priority": "P2", "release": None},
    ],
    "releases": [
        {"id": "R1", "name": "MVP", "goal": "sign in", "exit_criteria": ["F-001 passes"]},
        {"id": "R2", "name": "v1.1", "goal": "export", "exit_criteria": ["F-002 passes"]},
    ],
    "tasks": [task("B-001"), task("B-002", deps=["B-001"]), task("B-003", release="R2", reqs=["F-002"], deps=["B-001"])],
}


# 需求文档：F-001、NFR-001..003 是 P0，F-002、F-007 是 P1（hq 格式：三级标题加“优先级”字段）
PRD_HQ = """---
hq_stage: prd
version: 2
---
# demo 需求文档
## 4. 功能需求
### F-001 登录
- 优先级：P0
### F-002 导出
- 优先级：P1
### F-007 搜索
- 优先级：P1
## 5. 非功能需求
### NFR-001 首屏速度
- 类别：性能
- 优先级：P0
### NFR-002 数据安全
- 类别：安全
- 优先级：P0
### NFR-003 个人信息
- 类别：隐私
- 优先级：P0
"""
PRD_SMALL = "## 4. 功能需求\n### F-001 登录\n- 优先级：P0\n### F-002 导出\n- 优先级：P1\n### F-003 主题\n- 优先级：P2\n"
NFRS = [{"id": "NFR-00%d" % i, "title": "nfr %d" % i, "priority": "P0", "release": "R1"} for i in (1, 2, 3)]


def run(doc, *args):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "backlog.json")
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(doc, fh)
        extra = []
        for a in args:
            if isinstance(a, tuple):  # (flag, file content)
                q = os.path.join(d, "x.md")
                with open(q, "w", encoding="utf-8") as fh:
                    fh.write(a[1])
                extra += [a[0], q]
            else:
                extra.append(a)
        r = subprocess.run([sys.executable, SCRIPT, p, "--format", "json", *extra], capture_output=True, text=True)
        out = json.loads(r.stdout) if r.stdout.strip().startswith("{") else None
        return r.returncode, out


def mutate(fn):
    d = copy.deepcopy(BASE)
    fn(d)
    return d


class BacklogCheckTest(unittest.TestCase):
    def test_valid(self):
        rc, out = run(BASE)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["errors"], [])
        self.assertEqual(out["summary"]["tasks"], 3)
        self.assertEqual(out["summary"]["by_release"]["R1"]["tasks"], 2)

    def test_md_output(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "b.json")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(BASE, fh)
            r = subprocess.run([sys.executable, SCRIPT, p], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("## 错误（0）", r.stdout)

    def test_unreadable(self):
        r = subprocess.run([sys.executable, SCRIPT, "/nonexistent/backlog.json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)

    def errs(self, doc):
        rc, out = run(doc)
        self.assertEqual(rc, 1, out)
        return "\n".join(out["errors"])

    def test_duplicate_and_missing_dep(self):
        e = self.errs(mutate(lambda d: d["tasks"].append(task("B-001"))))
        self.assertIn("id 重复", e)
        e = self.errs(mutate(lambda d: d["tasks"][1].update(depends_on=["B-099"])))
        self.assertIn("B-099 不存在", e)

    def test_cycle(self):
        e = self.errs(mutate(lambda d: d["tasks"][0].update(depends_on=["B-002"])))
        self.assertIn("依赖有环", e)

    def test_depends_on_later_release(self):
        e = self.errs(mutate(lambda d: d["tasks"][1].update(depends_on=["B-003"])))
        self.assertIn("更晚版本", e)

    def test_tier_score_sum(self):
        e = self.errs(mutate(lambda d: d["tasks"][0].update(tier_score=9, tier="T4")))
        self.assertIn("不等于 5 维之和", e)

    def test_tier_below_band_needs_note(self):
        e = self.errs(mutate(lambda d: d["tasks"][0].update(tier="T1")))
        self.assertIn("必须在 tier_note 写依据", e)
        rc, out = run(mutate(lambda d: d["tasks"][0].update(tier="T1", tier_note="PLAYBOOK 已验证")))
        self.assertEqual(rc, 0)
        self.assertTrue(any("低于分数线" in w for w in out["warnings"]))
        rc, out = run(mutate(lambda d: d["tasks"][0].update(tier="T3")))  # upward is fine
        self.assertEqual((rc, out["warnings"]), (0, []))

    def test_p0_coverage(self):
        e = self.errs(mutate(lambda d: [t.update(requirements=["F-002"]) for t in d["tasks"]]))
        self.assertIn("P0 需求在 R1 及以前没有任务覆盖", e)
        e = self.errs(mutate(lambda d: d["requirements"][0].update(release=None)))
        self.assertIn("P0 需求必须安排版本", e)
        # dropped tasks do not count
        e = self.errs(mutate(lambda d: [t.update(status="dropped") for t in d["tasks"][:2]]))
        self.assertIn("没有任务覆盖", e)

    def test_p1_coverage_is_warning(self):
        rc, out = run(mutate(lambda d: d["tasks"].pop()))
        self.assertEqual(rc, 0)
        self.assertTrue(any("F-002" in w for w in out["warnings"]))

    def test_unknown_requirement_and_bad_enums(self):
        e = self.errs(mutate(lambda d: d["tasks"][0].update(requirements=["F-404"], kind="x", verify_level="y")))
        self.assertIn("F-404", e)
        self.assertIn("kind", e)
        self.assertIn("verify_level", e)

    def test_required_lists(self):
        e = self.errs(mutate(lambda d: d["tasks"][0].update(acceptance=[], owns=[])))
        self.assertIn("acceptance", e)
        self.assertIn("owns", e)

    def test_owns_overlap_warning(self):
        rc, out = run(mutate(lambda d: d["tasks"].append(task("B-004", owns=["src/B-001/**"]))))
        self.assertEqual(rc, 0)
        self.assertTrue(any("B-001/B-004" in w for w in out["warnings"]))
        # overlap along a dependency chain is fine
        rc, out = run(mutate(lambda d: d["tasks"][1].update(owns=["src/B-001/**"])))
        self.assertEqual(out["warnings"], [])

    def test_long_task_warning(self):
        rc, out = run(mutate(lambda d: d["tasks"][0].update(est_min=240)))
        self.assertEqual(rc, 0)
        self.assertTrue(any("建议拆分" in w for w in out["warnings"]))

    def test_prd_ids_missing_from_backlog(self):
        rc, out = run(BASE, ("--prd", "# PRD\nF-001 login\nF-007 search\nNFR-001 fast\n"))
        self.assertEqual(rc, 0)
        self.assertTrue(any("F-007" in w and "NFR-001" in w for w in out["warnings"]))

    def test_foreign_ids_are_accepted(self):
        def conv(d):
            d["requirements"] = [{"id": "REQ-001", "title": "login", "priority": "P0", "release": "M1"},
                                 {"id": "NFR-01", "title": "fast", "priority": "P0", "release": "M1"}]
            d["releases"] = [{"id": "M1", "name": "首发", "goal": "上线", "exit_criteria": ["REQ-001 通过"]}]
            d["tasks"] = [task("DF-V1-BASE01", release="M1", reqs=["REQ-001", "NFR-01"]),
                          task("DF-V1-AUTH01", release="M1", reqs=["REQ-001"], deps=["DF-V1-BASE01"])]
        rc, out = run(mutate(conv), ("--prd", "### REQ-001 登录\n### REQ-002 搜索\nNFR-01 快\n"))
        self.assertEqual(rc, 0, out)
        self.assertTrue(any("REQ-002" in w for w in out["warnings"]), out["warnings"])

    def test_bad_id_shapes(self):
        e = self.errs(mutate(lambda d: d["tasks"].append(task("b-1"))))
        self.assertIn("大写前缀加编号", e)

    def test_imported_long_tasks_collapse(self):
        def conv(d):
            d["imported_from"] = ".opc/plan/x.dag.yaml"
            for t in d["tasks"]:
                t["est_min"] = 230
        rc, out = run(mutate(conv))
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(out["warnings"]), 1, out["warnings"])
        self.assertIn("3 个任务 est_min 超过 120", out["warnings"][0])

    def test_hold(self):
        e = self.errs(mutate(lambda d: d["tasks"][2].update(status="hold")))
        self.assertIn("必须写 hold_reason", e)
        rc, out = run(mutate(lambda d: d["tasks"][2].update(status="hold", hold_reason="等客户确认导出范围")))
        self.assertEqual(rc, 0, out)
        s = out["summary"]
        self.assertEqual(s["hold"], [{"id": "B-003", "release": "R2", "reason": "等客户确认导出范围"}])
        self.assertEqual((s["by_release"]["R2"]["tasks"], s["by_release"]["R2"]["hold"]), (0, 1))
        self.assertNotIn("B-003", s["critical_path"])
        # P1 covered only by a hold task: not covered
        self.assertTrue(any("F-002" in w and "hold 的任务不算：B-003" in w for w in out["warnings"]), out["warnings"])

    def test_hold_excluded_from_p0_coverage(self):
        e = self.errs(mutate(lambda d: [t.update(status="hold", hold_reason="范围待定") for t in d["tasks"][:2]]))
        self.assertIn("P0 需求在 R1 及以前没有任务覆盖（hold 的任务不算：B-001、B-002）", e)

    def test_depends_on_hold_task(self):
        e = self.errs(mutate(lambda d: d["tasks"][0].update(status="hold", hold_reason="等客户确认")))
        self.assertIn("task B-002: 依赖了 hold 的任务 B-001", e)
        self.assertIn("task B-003: 依赖了 hold 的任务 B-001", e)
        # hold depending on hold is fine, and so is a dropped task
        def ok(d):
            for t in d["tasks"]:
                t.update(status="hold", hold_reason="等客户确认")
            d["tasks"][1]["status"] = "dropped"
            d["tasks"].append(task("B-004"))
        rc, out = run(mutate(ok))
        self.assertEqual(rc, 0, out)

    def test_needs_human(self):
        e = self.errs(mutate(lambda d: d["tasks"][0].update(needs_human=["device"])))
        self.assertIn("必须写 human_step", e)
        e = self.errs(mutate(lambda d: d["tasks"][0].update(needs_human=["robot"], human_step="x")))
        self.assertIn("needs_human 必须是非空数组", e)
        e = self.errs(mutate(lambda d: d["tasks"][0].update(needs_human=[], human_step="x")))
        self.assertIn("needs_human 必须是非空数组", e)
        self.assertIn("must_local 要写原因", self.errs(mutate(lambda d: d["tasks"][0].update(must_local=True))))
        self.assertEqual(run(mutate(lambda d: d["tasks"][0].update(must_local="要用本机模拟器")))[0], 0)
        rc, out = run(mutate(lambda d: d["tasks"][0].update(human_step="x")))
        self.assertTrue(any("没有 needs_human" in w for w in out["warnings"]))
        rc, out = run(mutate(lambda d: d["tasks"][1].update(needs_human=["device", "test_account"], human_step="真机上用测试账号付一笔")))
        self.assertEqual(rc, 0, out)
        nh = out["summary"]["needs_human"]
        self.assertEqual((nh["tasks"], nh["ids"], nh["on_critical_path"]), (1, ["B-002"], ["B-002"]))
        rc, out = run(mutate(lambda d: d["tasks"][2].update(est_min=10, needs_human=["manual_check"], human_step="看一眼")))
        self.assertEqual(out["summary"]["needs_human"]["on_critical_path"], [])

    def test_milestone_shifts_critical_path(self):
        rc, out = run(BASE)
        self.assertEqual((out["summary"]["critical_path_min"], out["summary"]["critical_path"]), (60, ["B-001", "B-002"]))
        ms = [{"id": "M-ACCOUNTS", "name": "商店账号和支付测试账号就绪", "at_min": 200, "owner": "客户"}]
        rc, out = run(mutate(lambda d: (d.update(milestones=ms), d["tasks"][2].update(ready_after="M-ACCOUNTS"))))
        self.assertEqual(rc, 0, out)
        s = out["summary"]
        self.assertEqual((s["critical_path_min"], s["critical_path"]), (230, ["M-ACCOUNTS", "B-003"]))
        self.assertEqual((s["by_release"]["R1"]["finish_min"], s["by_release"]["R2"]["finish_min"]), (60, 230))
        self.assertEqual(s["milestones"], 1)
        # a milestone earlier than the dependencies does not move anything
        ms[0]["at_min"] = 10
        rc, out = run(mutate(lambda d: (d.update(milestones=ms), d["tasks"][2].update(ready_after="M-ACCOUNTS"))))
        self.assertEqual((out["summary"]["critical_path_min"], out["summary"]["critical_path"]), (60, ["B-001", "B-002"]))

    def test_milestone_validation(self):
        e = self.errs(mutate(lambda d: d["tasks"][0].update(ready_after="M-NOPE")))
        self.assertIn("不是顶层 milestones 里的里程碑", e)
        e = self.errs(mutate(lambda d: d.update(milestones=[{"id": "M-X", "name": "x", "at_min": -1}])))
        self.assertIn("at_min", e)
        self.assertIn("owner", e)
        e = self.errs(mutate(lambda d: d.update(milestones="M-X")))
        self.assertIn("milestones: 必须是数组", e)

    def test_md_shows_hold_and_critical_path(self):
        doc = mutate(lambda d: (d.update(milestones=[{"id": "M-DOC", "name": "客户资料", "at_min": 100, "owner": "客户"}]),
                                d["tasks"][1].update(ready_after="M-DOC", needs_human=["customer_doc"], human_step="客户给出价目表"),
                                d["tasks"].append(task("B-009", release="R2", reqs=["F-002"], status="hold", hold_reason="等客户确认"))))
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "b.json")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            r = subprocess.run([sys.executable, SCRIPT, p], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("130 分钟：M-DOC -> B-002", r.stdout)
        self.assertIn("在关键路径上的：B-002", r.stdout)
        self.assertIn("- B-009（R2）：等客户确认", r.stdout)

    def test_garbage(self):
        for doc in ([], {"schema": "nope"}, mutate(lambda d: d.update(tasks=[1, "x", None]))):
            rc, out = run(doc)
            self.assertEqual(rc, 1)

    def test_schema_example_passes(self):
        # backlog-schema.md 里的示例要过得了检查（文档和脚本的规则保持一致）
        with open(os.path.join(ROOT, "skills", "hq", "references", "backlog-schema.md"), encoding="utf-8") as fh:
            example = json.loads(fh.read().split("```json")[1].split("```")[0])
        rc, out = run(example)
        self.assertEqual((rc, out["errors"], out["warnings"]), (0, [], []), out)

    # ---- E1：需求文档的 P0 必须进清单（CX-07、D-02） ----

    def test_prd_p0_missing_from_backlog_is_error(self):
        # 需求文档里 3 条 P0 非功能需求没进清单：原来只有一条警告、退出码 0
        rc, out = run(BASE, ("--prd", PRD_HQ))
        self.assertEqual(rc, 1, out)
        e = "\n".join(out["errors"])
        for rid in ("NFR-001", "NFR-002", "NFR-003"):
            self.assertIn("requirement %s: 需求文档里是 P0，清单的需求索引里没有" % rid, e)
        # P1 缺失仍然只是警告
        self.assertNotIn("F-007", e)
        self.assertTrue(any("F-007" in w for w in out["warnings"]), out["warnings"])
        # 补进索引并有任务覆盖后通过
        def fixed(d):
            d["requirements"] += copy.deepcopy(NFRS)
            d["tasks"][0]["requirements"] = ["F-001", "NFR-001", "NFR-002", "NFR-003"]
        rc, out = run(mutate(fixed), ("--prd", PRD_HQ))
        self.assertEqual((rc, out["errors"]), (0, []), out)
        self.assertTrue(out["summary"]["prd_check"]["checked"])

    def test_prd_p0_downgraded_in_backlog_is_error(self):
        # 清单把需求文档的 P0 写成 P2、不排期、没有任务：原来完全不报
        def downgrade(d):
            d["requirements"][0].update(priority="P2", release=None)
            for t in d["tasks"]:
                t["requirements"] = ["F-002"]
        doc = mutate(downgrade)
        rc, out = run(doc)  # 不给需求文档时，清单自己看不出问题
        self.assertEqual(rc, 0, out)
        rc, out = run(doc, ("--prd", PRD_SMALL))
        self.assertEqual(rc, 1, out)
        e = "\n".join(out["errors"])
        self.assertIn("requirement F-001: P0 需求必须安排版本（需求文档里是 P0，清单写成 P2）", e)
        # 排了版本但没有任务，同样拦
        rc, out = run(mutate(lambda d: (downgrade(d), d["requirements"][0].update(release="R1"))), ("--prd", PRD_SMALL))
        self.assertEqual(rc, 1, out)
        self.assertIn("requirement F-001: P0 需求在 R1 及以前没有任务覆盖（需求文档里是 P0，清单写成 P2）", "\n".join(out["errors"]))
        # 降级了但任务都在：不拦，提醒对齐
        rc, out = run(mutate(lambda d: d["requirements"][0].update(priority="P1")), ("--prd", PRD_SMALL))
        self.assertEqual(rc, 0, out)
        self.assertTrue(any("requirement F-001" in w and "需求文档 P0，清单 P1" in w for w in out["warnings"]), out["warnings"])

    def test_prd_priority_from_index_table_and_foreign_heading(self):
        # 优先级的两种其他写法：需求索引表的一行；外来格式标题里的 〔P0〕
        table = "## 11. 需求索引\n\n| 编号 | 标题 | 优先级 | 建议版本 |\n|---|---|---|---|\n| F-001 | 登录 | P0 | MVP |\n| F-008 | 备份 | P0 | MVP |\n| F-009 | 主题 | P2 | 以后 |\n"
        rc, out = run(BASE, ("--prd", table))
        self.assertEqual(rc, 1, out)
        self.assertIn("requirement F-008: 需求文档里是 P0", "\n".join(out["errors"]))
        self.assertTrue(any("F-009" in w for w in out["warnings"]), out["warnings"])

        def conv(d):
            d["requirements"] = [{"id": "REQ-001", "title": "login", "priority": "P0", "release": "M1"}]
            d["releases"] = [{"id": "M1", "name": "首发", "goal": "上线", "exit_criteria": ["REQ-001 通过"]}]
            d["tasks"] = [task("DF-V1-BASE01", release="M1", reqs=["REQ-001"])]
        rc, out = run(mutate(conv), ("--prd", "### REQ-001 〔P0〕登录\n### REQ-002 〔P0〕搜索\n### REQ-003 〔P1〕导出\n"))
        self.assertEqual(rc, 1, out)
        e = "\n".join(out["errors"])
        self.assertIn("requirement REQ-002: 需求文档里是 P0", e)
        self.assertNotIn("REQ-003", e)

    def test_deprecated_prd_requirement_is_not_required(self):
        # “确实不做的先改需求文档”：需求文档里把标题或索引行标成“已废弃”（编号不复用的约定写法），清单就不用再收
        prd = PRD_SMALL + "### F-004 支付（已废弃）\n- 优先级：P0\n\n| 编号 | 标题 | 优先级 |\n|---|---|---|\n| F-005 | 已废弃：发票 | P0 |\n| F-006 | 退款 | P0 |\n"
        rc, out = run(BASE, ("--prd", prd))
        self.assertEqual(rc, 1, out)
        e = "\n".join(out["errors"])
        self.assertIn("requirement F-006: 需求文档里是 P0", e)
        self.assertNotIn("F-004", e + "\n".join(out["warnings"]))
        self.assertNotIn("F-005", e + "\n".join(out["warnings"]))

    def test_implemented_evidence_exempts_from_task_coverage(self):
        # CX-07 historical.json：已有实现的 P0 不再排任务，原来报“没有任务覆盖”，存量项目会被卡住
        evidence = "v1.0 已上线：src/auth/**，tests/auth/test_login.py"

        def hist(d):
            d["requirements"][0]["implemented"] = evidence
            for t in d["tasks"][:2]:
                t.update(requirements=[], notes="R1 共享基础设施")
        rc, out = run(mutate(hist))
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["summary"]["implemented"], [{"id": "F-001", "priority": "P0", "evidence": evidence}])
        # 已有实现的需求可以不排版本
        rc, out = run(mutate(lambda d: (hist(d), d["requirements"][0].update(release=None))))
        self.assertEqual(rc, 0, out)
        # 只写状态、不给证据的豁免不算，P0 照样要任务
        for bad in (True, "", "   ", "已实现", "done"):
            e = self.errs(mutate(lambda d: (hist(d), d["requirements"][0].update(implemented=bad))))
            self.assertIn("requirement F-001: implemented 要写证据", e, bad)
            self.assertIn("requirement F-001: P0 需求在 R1 及以前没有任务覆盖", e, bad)
        # 需求文档的 P0 已有实现时：进索引并写证据即可，不用排任务
        rc, out = run(mutate(lambda d: d["requirements"].extend(dict(q, release=None, implemented=evidence) for q in NFRS)), ("--prd", PRD_HQ))
        self.assertEqual(rc, 0, out)
        self.assertEqual([x["id"] for x in out["summary"]["implemented"]], ["NFR-001", "NFR-002", "NFR-003"])

    def test_requirement_source_is_stated(self):
        # 没有给需求文档，或需求文档里认不出编号：明示“未核对”，不能显示成已经对过
        rc, out = run(BASE)
        self.assertEqual(rc, 0, out)
        self.assertFalse(out["summary"]["prd_check"]["checked"])
        self.assertIn("docs/product/prd.md@1", out["summary"]["prd_check"]["note"])  # 清单 based_on 里写的需求文档
        rc, out = run(BASE, ("--prd", "# 需求\n先做登录，再做导出。\n"))
        self.assertEqual(rc, 0, out)
        self.assertFalse(out["summary"]["prd_check"]["checked"])
        self.assertTrue(any("没有识别出任何需求编号" in w for w in out["warnings"]), out["warnings"])
        with tempfile.TemporaryDirectory() as d:
            p, q = os.path.join(d, "b.json"), os.path.join(d, "prd.md")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(BASE, fh)
            with open(q, "w", encoding="utf-8") as fh:
                fh.write(PRD_SMALL)
            r = subprocess.run([sys.executable, SCRIPT, p], capture_output=True, text=True)
            self.assertIn("需求来源：未核对", r.stdout)
            r = subprocess.run([sys.executable, SCRIPT, p, "--prd", q], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("需求来源：已对照需求文档", r.stdout)
            self.assertNotIn("未核对", r.stdout)

    def test_md_lists_implemented_requirements(self):
        doc = mutate(lambda d: d["requirements"][1].update(implemented="src/export/**，tests/export.test.ts"))
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "b.json")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            r = subprocess.run([sys.executable, SCRIPT, p], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("## 已有实现（不要求任务覆盖，1）", r.stdout)
        self.assertIn("- F-002（P1）：src/export/**，tests/export.test.ts", r.stdout)

    # ---- E1：依赖已取消的任务（CX-10、AG-05、D-17） ----

    def test_depends_on_dropped_task(self):
        # 活跃任务依赖 dropped 任务：原来 0 错 0 警告，执行时“依赖还不是 done 的一并纳入”会把它复活
        e = self.errs(mutate(lambda d: (d["tasks"][0].update(status="dropped"), d["tasks"].append(task("B-009")))))
        self.assertIn("task B-002: 依赖了已取消（dropped）的任务 B-001", e)
        self.assertIn("task B-003: 依赖了已取消（dropped）的任务 B-001", e)
        # hold 的任务恢复后同样走不下去
        e = self.errs(mutate(lambda d: (d["tasks"][0].update(status="dropped"), d["tasks"][1].update(depends_on=[]),
                                        d["tasks"][2].update(status="hold", hold_reason="等客户确认"))))
        self.assertIn("task B-003: 依赖了已取消（dropped）的任务 B-001", e)
        # 已完成的任务不追溯；取消的任务自己依赖谁也不管
        rc, out = run(mutate(lambda d: (d["tasks"][0].update(status="dropped"), d["tasks"][1].update(status="done"),
                                        d["tasks"][2].update(depends_on=[]))))
        self.assertEqual(rc, 0, out)
        rc, out = run(mutate(lambda d: d["tasks"][2].update(status="dropped")))
        self.assertEqual(rc, 0, out)

    # ---- E1：目录与通配重叠（CX-10、AG-05、D-16） ----

    def test_owns_directory_and_glob_overlap_warning(self):
        # src/auth/** 和 src/auth/login.ts 并行：原来只认完全相同的字符串，0 警告
        def owns(d):
            d["tasks"] = [task("B-001", owns=["src/auth/**"]), task("B-002", owns=["docs/x.md", "src/auth/login.ts"]),
                          task("B-003", owns=["src/pay/**"]), task("B-004", release="R2", reqs=["F-002"], owns=["src/auth/**"])]
        rc, out = run(mutate(owns))
        self.assertEqual(rc, 0, out)
        hits = [w for w in out["warnings"] if "重叠" in w or "相同" in w]
        self.assertEqual(len(hits), 1, out["warnings"])  # 不同版本的 B-004、不相交的 B-003 都不报
        self.assertIn("task B-001/B-002", hits[0])
        self.assertIn("src/auth/** ↔ src/auth/login.ts", hits[0])
        # 有依赖关系的不算并行
        rc, out = run(mutate(lambda d: (owns(d), d["tasks"][1].update(depends_on=["B-001"]))))
        self.assertEqual([w for w in out["warnings"] if "重叠" in w], [])
        # 已经做完的任务不会再和别人并行：执行到一半再跑检查时不为它报重叠
        rc, out = run(mutate(lambda d: (owns(d), d["tasks"][0].update(status="done"))))
        self.assertEqual([w for w in out["warnings"] if "重叠" in w or "相同" in w], [])

    def test_owns_overlap_rules(self):
        yes = [("src/**", "src/auth/login.ts"), ("src/auth/**", "src/auth/login.ts"), ("./src/auth/**", "src/auth/**"),
               ("src/auth", "src/auth/login.ts"), ("src/auth/", "src/auth/**"), ("src/models/user.*", "src/models/user.ts"),
               ("**/package.json", "web/package.json"), ("src/*/index.ts", "src/auth/index.ts"), ("src/**/*.test.ts", "src/a/b/c.test.ts"),
               ("M-03", "M-03"), ("README.md", "README.md")]
        no = [("src/a/**", "src/b/**"), ("src/auth.ts", "src/auth/login.ts"), ("src/models/user.*", "src/models/order.ts"),
              ("src/*.ts", "src/auth/login.ts"), ("docs/a.md", "docs/b.md"), ("M-03", "M-04"), ("M-03", "**/LEDGER.md"),
              ("src/B-001/**", "src/B-002/**")]
        for a, b in yes:
            self.assertTrue(bc.owns_overlap(a, b), (a, b))
            self.assertTrue(bc.owns_overlap(b, a), (b, a))
        for a, b in no:
            self.assertFalse(bc.owns_overlap(a, b), (a, b))
            self.assertFalse(bc.owns_overlap(b, a), (b, a))

    def test_owns_overlap_all_pairs(self):
        # D-16 的 6 个任务两两重叠，R2 的 B-007 不算
        def owns(d):
            d["tasks"] = [task("B-001", owns=["src/**"]), task("B-002", owns=["src/auth/login.ts"]),
                          task("B-003", owns=["src/auth/**"]), task("B-004", owns=["./src/auth/**"]),
                          task("B-005", owns=["src/auth"]), task("B-006", owns=["src/auth/"]),
                          task("B-007", release="R2", reqs=["F-002"], owns=["src/**"])]
        rc, out = run(mutate(owns))
        self.assertEqual(rc, 0, out)
        pairs = sorted(w.split(":")[0] for w in out["warnings"])
        want = sorted("task B-00%d/B-00%d" % (i, j) for i in range(1, 7) for j in range(i + 1, 7))
        self.assertEqual(pairs, want)

    # ---- E1：验证级别下限和验证命令（CX-09、D-03） ----

    def test_risk2_needs_high_verification(self):
        # CX-09 high.json：风险 2 的不可逆迁移配文档级验证、没有命令，原来 0 错 0 警告
        e = self.errs(mutate(lambda d: d["tasks"][0].update(title="登录审计表不可逆迁移", owns=["migrations/001.sql"],
                                                            verify_level="doc", verify_cmd=None)))
        self.assertIn("task B-001: 风险 2 的任务 verify_level 至少是 high，现在是 doc", e)
        e = self.errs(mutate(lambda d: d["tasks"][0].update(verify_level="code")))
        self.assertIn("task B-001: 风险 2 的任务 verify_level 至少是 high，现在是 code", e)
        # e2e 不在 doc < code < high 这条线上，不算低于下限
        rc, out = run(mutate(lambda d: d["tasks"][1].update(verify_level="e2e", verify_cmd=None)))
        self.assertEqual(rc, 0, out)
        # 风险 ≤1 的任务照旧可以用 doc、code
        rc, out = run(mutate(lambda d: d["tasks"].append(task("B-010", score=(1, 0, 1, 1, 0), tier="T1", verify_level="doc", verify_cmd=None))))
        self.assertEqual(rc, 0, out)
        # 已完成、已取消的任务不追溯
        rc, out = run(mutate(lambda d: (d["tasks"][1].update(status="done", verify_level="doc", verify_cmd=None),
                                        d["tasks"][2].update(status="dropped", verify_level="code", verify_cmd=None))))
        self.assertEqual(rc, 0, out)

    def test_code_and_high_need_verify_cmd(self):
        # CX-09 highnull.json、D-03：code / high 级没有验证命令（null、空白、类型不对、没有这个字段），原来 0 错 0 警告
        for bad in (None, "   ", ["make", "test"]):
            e = self.errs(mutate(lambda d: d["tasks"][0].update(verify_cmd=bad)))
            self.assertIn("task B-001: verify_level 为 high 时必须写 verify_cmd", e, bad)
        e = self.errs(mutate(lambda d: d["tasks"][0].pop("verify_cmd")))
        self.assertIn("task B-001: verify_level 为 high 时必须写 verify_cmd", e)
        low = dict(score=(1, 0, 1, 1, 0), tier="T1", verify_level="code")
        e = self.errs(mutate(lambda d: d["tasks"].append(task("B-010", verify_cmd=None, **low))))
        self.assertIn("task B-010: verify_level 为 code 时必须写 verify_cmd", e)
        rc, out = run(mutate(lambda d: d["tasks"].append(task("B-010", **low))))
        self.assertEqual(rc, 0, out)
        # doc、e2e 可以没有命令，但写了就得是字符串
        rc, out = run(mutate(lambda d: d["tasks"].append(task("B-010", **dict(low, verify_level="doc", verify_cmd=None)))))
        self.assertEqual(rc, 0, out)
        e = self.errs(mutate(lambda d: d["tasks"].append(task("B-010", **dict(low, verify_level="doc", verify_cmd=["x"])))))
        self.assertIn("task B-010: verify_cmd 必须是字符串或 null", e)

    # ---- E1：并列的最长前驱（CX-D2） ----

    def test_tied_predecessors_are_all_critical(self):
        # 两条 60 分钟的并行任务汇入一个 30 分钟任务：人工任务算不算在关键路径上，原来取决于 depends_on 的顺序
        def tie(order, human_est=60):
            def f(d):
                d["requirements"] = d["requirements"][:1]
                d["tasks"] = [task("B-001", est_min=60),
                              task("B-002", est_min=human_est, needs_human=["device"], human_step="真机验证"),
                              task("B-003", deps=order, est_min=30)]
            return mutate(f)
        for order in (["B-001", "B-002"], ["B-002", "B-001"]):
            rc, out = run(tie(order))
            self.assertEqual(rc, 0, out)
            s = out["summary"]
            self.assertEqual(s["critical_path_min"], 90)
            self.assertEqual(s["needs_human"]["on_critical_path"], ["B-002"], order)
            self.assertEqual(s["critical_tasks"], ["B-001", "B-002", "B-003"], order)
        # 人工任务有余量时不算关键
        for order in (["B-001", "B-002"], ["B-002", "B-001"]):
            rc, out = run(tie(order, human_est=59))
            self.assertEqual(out["summary"]["needs_human"]["on_critical_path"], [], order)
            self.assertEqual(out["summary"]["critical_tasks"], ["B-001", "B-003"], order)

    def test_md_mentions_tied_critical_tasks(self):
        doc = mutate(lambda d: (d.update(requirements=d["requirements"][:1]),
                                d.update(tasks=[task("B-001", est_min=60),
                                                task("B-002", est_min=60, needs_human=["device"], human_step="真机验证"),
                                                task("B-003", deps=["B-001", "B-002"], est_min=30)])))
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "b.json")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(doc, fh)
            r = subprocess.run([sys.executable, SCRIPT, p], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("并列在关键路径上的还有：B-002", r.stdout)
        self.assertIn("在关键路径上的：B-002", r.stdout)


    # ---- E1：验收写“功能正常”（D-03） ----

    def test_vague_acceptance_is_error(self):
        # D-03 vague.json：验收只写“功能正常”，原来 0 错 0 警告
        for bad in ("功能正常", "没问题。", "  正常工作 ", "符合预期", "测试通过", "works", "OK"):
            e = self.errs(mutate(lambda d: d["tasks"][0].update(acceptance=[bad])))
            self.assertIn("task B-001: acceptance 第 1 条", e, bad)
            self.assertIn("无法检验", e, bad)
        # 混着写也要改掉笼统的那条
        e = self.errs(mutate(lambda d: d["tasks"][1].update(acceptance=["密码错 5 次锁定 10 分钟", "功能正常"])))
        self.assertIn("task B-002: acceptance 第 2 条“功能正常”无法检验", e)
        # 具体的条件照常通过；只是包含这些字眼也不算笼统
        rc, out = run(mutate(lambda d: d["tasks"][0].update(acceptance=["断网时显示重试按钮，恢复后列表正常加载", "接口返回 200 且字段齐全"])))
        self.assertEqual(rc, 0, out)
        # 已完成、已取消的任务是历史，不追溯
        rc, out = run(mutate(lambda d: (d["tasks"][1].update(status="done", acceptance=["功能正常"]),
                                        d["tasks"][2].update(status="dropped", acceptance=["没问题"]))))
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
