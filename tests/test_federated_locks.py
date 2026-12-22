import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "federated-locks.py")


class FederatedLocksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.lockfile = os.path.join(self.tmp, ".hq", "federated-locks.json")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_cli(self, *args, rc=0, stdin_text=None):
        r = subprocess.run(
            [sys.executable, SCRIPT] + list(args),
            input=stdin_text,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, rc, f"stdout={r.stdout}\nstderr={r.stderr}")
        return r

    def run_json(self, *args, rc=0, stdin_text=None):
        r = self.run_cli(*args, rc=rc, stdin_text=stdin_text)
        return json.loads(r.stdout)

    def write_plan(self, obj, name="plan.json"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        return p

    def test_init_and_preserve_locks(self):
        d = self.run_json(
            "init",
            "--file", self.lockfile,
            "--hq-exclusive", ".hq/LEDGER.md,BOARD.md,01-orchestrator-handoff.md",
            "--convergent", "openapi/,package-lock.json,migrations/",
        )
        self.assertTrue(d["ok"])
        self.assertEqual(d["state"]["convergent_files"], ["openapi/", "package-lock.json", "migrations/"])
        self.run_json("lock", "--file", self.lockfile, "--id", "S1", "--writes", "apps/api/**")
        # Re-init without --force preserves active locks
        d2 = self.run_json("init", "--file", self.lockfile, "--convergent", "openapi/,go.work.sum")
        self.assertIn("S1", d2["state"]["locks"])
        self.assertEqual(d2["state"]["convergent_files"], ["openapi/", "go.work.sum"])
        # Re-init with --force resets locks
        d3 = self.run_json("init", "--file", self.lockfile, "--force")
        self.assertEqual(d3["state"]["locks"], {})

    def test_check_plan_disjoint_passes(self):
        self.run_json(
            "init", "--file", self.lockfile,
            "--convergent", "openapi/,package-lock.json",
        )
        plan = self.write_plan([
            {"id": "S1", "tasks": ["T1"], "writes": ["apps/api/**", "src/*.ts"], "convergent": ["openapi/"]},
            {"id": "S2", "tasks": ["T2"], "writes": ["apps/web/**", "src/*.md"], "convergent": ["package-lock.json"]},
        ])
        d = self.run_json("check-plan", "--file", self.lockfile, "--plan", plan, rc=0)
        self.assertTrue(d["ok"])
        self.assertEqual(d["conflicts"], [])

    def test_check_plan_detects_overlaps_and_hq_exclusive_and_convergent(self):
        self.run_json(
            "init", "--file", self.lockfile,
            "--hq-exclusive", ".hq/LEDGER.md,BOARD.md",
            "--convergent", "openapi/,package-lock.json",
        )
        # 1) Nested dir / glob overlap
        p1 = self.write_plan([
            {"id": "S1", "writes": ["apps/api/**"]},
            {"id": "S2", "writes": ["apps/api/auth/login.ts"]},
        ], "p1.json")
        d1 = self.run_json("check-plan", "--file", self.lockfile, "--plan", p1, rc=1)
        self.assertFalse(d1["ok"])
        self.assertTrue(any(c["type"] == "write_overlap" for c in d1["conflicts"]))

        # 2) HQ exclusive violation
        p2 = self.write_plan([{"id": "S1", "writes": ["BOARD.md", "apps/a/**"]}], "p2.json")
        d2 = self.run_json("check-plan", "--file", self.lockfile, "--plan", p2, rc=1)
        self.assertTrue(any(c["type"] == "hq_exclusive_violation" for c in d2["conflicts"]))

        # 3) Convergent conflict across two batches
        p3 = self.write_plan([
            {"id": "S1", "writes": ["apps/a/**"], "convergent": ["openapi/"]},
            {"id": "S2", "writes": ["apps/b/**"], "convergent": ["openapi/spec.yaml"]},
        ], "p3.json")
        d3 = self.run_json("check-plan", "--file", self.lockfile, "--plan", p3, rc=1)
        self.assertTrue(any(c["type"] == "convergent_conflict" for c in d3["conflicts"]))

        # 4) Undeclared convergent file touched by writes
        p4 = self.write_plan([{"id": "S1", "writes": ["apps/a/**", "package-lock.json"]}], "p4.json")
        d4 = self.run_json("check-plan", "--file", self.lockfile, "--plan", p4, rc=1)
        self.assertTrue(any(c["type"] == "undeclared_convergent" for c in d4["conflicts"]))

    def test_lock_conflict_does_not_mutate_and_unlock_frees(self):
        self.run_json("init", "--file", self.lockfile, "--convergent", "openapi/")
        self.run_json("lock", "--file", self.lockfile, "--id", "S1", "--writes", "apps/api/", "--convergent", "openapi/", "--tasks", "T1,T2")

        # Duplicate ID fails without mutation
        d_dup = self.run_json("lock", "--file", self.lockfile, "--id", "S1", "--writes", "apps/web/", rc=1)
        self.assertTrue(any(c["type"] == "duplicate_id" for c in d_dup["conflicts"]))

        # Overlapping convergent fails without mutation
        d_cov = self.run_json("lock", "--file", self.lockfile, "--id", "S2", "--writes", "apps/web/", "--convergent", "openapi/", rc=1)
        self.assertTrue(any(c["type"] == "convergent_conflict" for c in d_cov["conflicts"]))
        self.assertNotIn("S2", self.run_json("status", "--file", self.lockfile)["locks"])

        # Unlock S1 -> history recorded and openapi/ becomes free for S2
        rel = self.run_json("unlock", "--file", self.lockfile, "--id", "S1", "--reason", "done")
        self.assertTrue(rel["ok"])
        self.assertEqual(rel["released"]["reason"], "done")
        self.run_json("lock", "--file", self.lockfile, "--id", "S2", "--writes", "apps/web/", "--convergent", "openapi/")
        st = self.run_json("status", "--file", self.lockfile)
        self.assertEqual(st["convergent_holders"]["openapi/"], "S2")
        md = self.run_cli("status", "--file", self.lockfile, "--markdown").stdout
        self.assertIn("| S2 |", md)
        self.assertIn("`openapi/`", md)

    def test_audit_files_and_real_git_diff(self):
        self.run_json("init", "--file", self.lockfile, "--hq-exclusive", "BOARD.md,.hq/LEDGER.md", "--convergent", "openapi/")
        self.run_json("lock", "--file", self.lockfile, "--id", "S1", "--writes", "apps/api/**", "--convergent", "openapi/")

        # Clean explicit files
        ok = self.run_json("audit", "--file", self.lockfile, "--id", "S1", "--files", "apps/api/a.py,openapi/v1.yaml")
        self.assertTrue(ok["ok"])
        self.assertEqual(ok["checked_count"], 2)

        # Violations: outside_scope + hq_exclusive
        bad = self.run_json(
            "audit", "--file", self.lockfile, "--id", "S1",
            "--files-file", "-",
            stdin_text="apps/api/a.py\napps/web/index.ts\nBOARD.md\n",
            rc=1,
        )
        self.assertFalse(bad["ok"])
        reasons = {v["file"]: v["reason"] for v in bad["violations"]}
        self.assertEqual(reasons, {"apps/web/index.ts": "outside_scope", "BOARD.md": "hq_exclusive"})

        # Real temporary git repo audit via --range
        repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(repo, "apps", "api"), exist_ok=True)
        os.makedirs(os.path.join(repo, "apps", "web"), exist_ok=True)
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "config", "user.email", "t@t"], check=True)
        subprocess.run(["git", "-C", repo, "config", "user.name", "t"], check=True)
        with open(os.path.join(repo, "README.md"), "w") as fh:
            fh.write("init\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-qm", "init"], check=True)
        with open(os.path.join(repo, "apps", "api", "handler.py"), "w") as fh:
            fh.write("ok = True\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-qm", "api change"], check=True)
        g_ok = self.run_json("audit", "--file", self.lockfile, "--id", "S1", "--repo", repo, "--range", "HEAD~1..HEAD")
        self.assertTrue(g_ok["ok"])
        self.assertEqual(g_ok["files"], ["apps/api/handler.py"])

        with open(os.path.join(repo, "apps", "web", "page.tsx"), "w") as fh:
            fh.write("export default 1;\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-qm", "drift"], check=True)
        g_bad = self.run_json("audit", "--file", self.lockfile, "--id", "S1", "--repo", repo, "--range", "HEAD~1..HEAD", rc=1)
        self.assertEqual(g_bad["violations"], [{"file": "apps/web/page.tsx", "reason": "outside_scope"}])

    def test_render_cards_single_combined_and_rejects_conflict(self):
        self.run_json("init", "--file", self.lockfile, "--convergent", "openapi/")
        plan = self.write_plan([
            {"id": "S1", "tasks": ["T1"], "branch": "main", "writes": ["apps/api/**"], "convergent": ["openapi/"]},
            {"id": "S2", "tasks": ["T2"], "branch": "main", "writes": ["apps/web/**"]},
        ])
        d = self.run_json("render-cards", "--file", self.lockfile, "--plan", plan)
        self.assertTrue(d["ok"])
        self.assertEqual(len(d["cards"]), 2)
        self.assertIn("【HQ 开工报备】", d["cards"][0]["card"])
        self.assertIn("会话ID: S1", d["cards"][0]["card"])
        self.assertIn("多批组合", d["combined_card"])

        md = self.run_cli("render-cards", "--file", self.lockfile, "--plan", plan, "--markdown").stdout
        self.assertIn("S1 开工报备（单项版）", md)
        self.assertIn("多批组合开工报备", md)

        # Conflict plan must exit 1
        bad = self.write_plan([
            {"id": "S1", "writes": ["apps/api/**"]},
            {"id": "S2", "writes": ["apps/api/x.py"]},
        ], "bad.json")
        self.run_json("render-cards", "--file", self.lockfile, "--plan", bad, rc=1)

    def test_render_report_sync_and_release_cards(self):
        repo = os.path.join(self.tmp, "report_repo")
        os.makedirs(os.path.join(repo, "apps", "api"), exist_ok=True)
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        subprocess.run(["git", "-C", repo, "config", "user.email", "t@t"], check=True)
        subprocess.run(["git", "-C", repo, "config", "user.name", "t"], check=True)
        with open(os.path.join(repo, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("init\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-qm", "init"], check=True)
        base_short = subprocess.run(
            ["git", "-C", repo, "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()

        with open(os.path.join(repo, "apps", "api", "service.py"), "w", encoding="utf-8") as fh:
            fh.write("def ok():\n    return True\n")
        subprocess.run(["git", "-C", repo, "add", "."], check=True)
        subprocess.run(["git", "-C", repo, "commit", "-qm", "add service"], check=True)
        head_short = subprocess.run(
            ["git", "-C", repo, "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()

        # 1) DONE sync card auto-extracted from real git repo; verdicts are passed in, never defaulted
        d_done = self.run_json(
            "render-report", "--kind", "sync", "--id", "S1", "--status", "DONE",
            "--tasks", "T1,T2", "--repo", repo, "--base", "HEAD~1",
            "--review", "VERDICT: PASS (0 Critical / 0 High / 0 Medium)",
            "--ci", "pytest 12 passed",
        )
        self.assertTrue(d_done["ok"])
        self.assertEqual(d_done["kind"], "sync")
        self.assertEqual(d_done["status"], "DONE")
        card = d_done["card"]
        self.assertIn("【HQ 同步汇报卡片】", card)
        self.assertIn("会话ID: S1", card)
        self.assertIn("收口状态: DONE", card)
        self.assertIn("完成任务: T1, T2", card)
        self.assertIn("未完成任务: none", card)
        self.assertIn(f"目标分支与提交: main @ {base_short}..{head_short}", card)
        self.assertIn("1 file changed", card)
        self.assertIn("独立只读审查: VERDICT: PASS", card)
        self.assertIn("本地CI验证: pytest 12 passed", card)
        # 清理状态只写从 git 实际看到的：没有额外 worktree；临时分支没核对就不说“已清理”
        self.assertIn("清理状态: 未发现额外 worktree（临时分支未核对）", card)
        self.assertNotIn("已清理", card)
        self.assertIn("衍生/遗留风险: 未提供", card)
        self.assertEqual(d_done["missing"], ["衍生/遗留风险"])

        # 2) PARTIAL sync card with --remaining and --markdown
        md_partial = self.run_cli(
            "render-report", "--kind", "sync", "--id", "S1",
            "--status", "PARTIAL", "--tasks", "T1", "--remaining", "T2",
            "--repo", repo, "--base", "HEAD~1", "--markdown",
        ).stdout
        self.assertTrue(md_partial.startswith("```text\n"))
        self.assertIn("收口状态: PARTIAL", md_partial)
        self.assertIn("未完成任务: T2", md_partial)
        self.assertIn("独立只读审查: 未提供", md_partial)
        self.assertNotIn("未运行独立审查", md_partial)

        # 3) Release lock card (JSON + markdown)
        d_rel = self.run_json(
            "render-report", "--kind", "release", "--id", "S2",
            "--reason", "paused", "--remote-status", "已推 hq/wip-S2",
            "--note", "用户叫停",
        )
        self.assertTrue(d_rel["ok"])
        self.assertEqual(d_rel["kind"], "release")
        self.assertEqual(d_rel["reason"], "paused")
        self.assertIn("【HQ 释放锁报备】", d_rel["card"])
        self.assertIn("原因: paused", d_rel["card"])
        self.assertIn("远端分支状态: 已推 hq/wip-S2", d_rel["card"])
        self.assertIn("说明: 用户叫停", d_rel["card"])
        md_rel = self.run_cli(
            "render-report", "--kind", "release", "--id", "S2",
            "--reason", "paused", "--note", "用户叫停", "--markdown",
        ).stdout
        self.assertTrue(md_rel.startswith("```text\n"))
        self.assertIn("【HQ 释放锁报备】", md_rel)

        # 4) Invalid id and invalid base ref exit 2
        self.run_cli("render-report", "--kind", "sync", "--id", "bad id", rc=2)
        self.run_cli("render-report", "--kind", "sync", "--id", "S1", "--repo", repo, "--base", "nonexistent-ref-xyz", rc=2)

    def test_invalid_inputs_exit_2_and_missing_unlock_exit_1(self):
        self.run_cli("lock", "--file", self.lockfile, "--id", "S1", "--writes", "../outside", rc=2)
        self.run_cli("lock", "--file", self.lockfile, "--id", "bad id", "--writes", "a/**", rc=2)
        self.run_json("init", "--file", self.lockfile)
        self.run_json("unlock", "--file", self.lockfile, "--id", "NOPE", rc=1)
        self.run_json("audit", "--file", self.lockfile, "--id", "NOPE", "--files", "a.py", rc=1)

    # ---------- v0.22.0: pack metadata & pending reservations ----------

    def test_render_cards_pack_metadata(self):
        self.run_json("init", "--file", self.lockfile)
        plan = self.write_plan({"batches": [
            {"id": "S1", "title": "接口鉴权", "tasks": ["T1"], "writes": ["apps/api/**"],
             "tier": "t3", "model": "claude-opus-5-5", "effort": "Medium", "est_min": 45},
            {"id": "S2", "tasks": ["T2"], "writes": ["apps/web/**"], "tier": "T1", "model": "gpt-6"},
        ]})
        d = self.run_json("render-cards", "--file", self.lockfile, "--plan", plan)
        c1, c2 = d["cards"][0]["card"], d["cards"][1]["card"]
        self.assertIn("难度档位: T3", c1)
        self.assertIn("执行模型: claude-opus-5-5 / medium", c1)
        self.assertIn("执行模型: gpt-6", c2)
        self.assertIn("| 执行模型: claude-opus-5-5 / medium", d["combined_card"])
        md = self.run_cli("render-cards", "--file", self.lockfile, "--plan", plan, "--markdown").stdout
        self.assertIn("S1 · 接口鉴权 开工报备（单项版）", md)
        # without --reserve nothing is written
        st = self.run_json("status", "--file", self.lockfile)
        self.assertEqual(st["pending_count"], 0)

        # legacy plan without metadata renders the old card exactly (no new lines)
        legacy = self.write_plan([{"id": "S3", "writes": ["docs/**"]}], "legacy.json")
        card = self.run_json("render-cards", "--plan", legacy)["cards"][0]["card"]
        self.assertNotIn("执行模型", card)
        self.assertNotIn("难度档位", card)
        self.assertEqual(len(card.splitlines()), 7)

        # invalid metadata exits 2
        for bad in ({"tier": "T9"}, {"effort": "turbo"}, {"est_min": -3}, {"est_min": "abc"}):
            b = {"id": "S9", "writes": ["x/**"]}
            b.update(bad)
            self.run_cli("render-cards", "--plan", self.write_plan([b], "bad.json"), rc=2)

    def test_reserve_blocks_overlap_and_lock_converts(self):
        self.run_json("init", "--file", self.lockfile, "--convergent", "openapi/")
        plan = self.write_plan([
            {"id": "S1", "tasks": ["T1"], "branch": "dev", "writes": ["apps/api/**"], "convergent": ["openapi/"],
             "tier": "T2", "model": "m1", "effort": "medium"},
            {"id": "S2", "tasks": ["T2"], "writes": ["apps/web/**"]},
        ])
        self.run_cli("render-cards", "--plan", plan, "--reserve", rc=2)  # needs --file
        d = self.run_json("render-cards", "--file", self.lockfile, "--plan", plan,
                          "--reserve", "--pack-id", "pack-a", "--ttl-h", "2")
        self.assertEqual(d["reserved"], ["S1", "S2"])
        st = self.run_json("status", "--file", self.lockfile)
        self.assertEqual(st["pending_count"], 2)
        self.assertEqual(st["active_count"], 0)
        self.assertEqual(st["pending"]["S1"]["pack_id"], "pack-a")
        self.assertEqual(st["convergent_holders"]["openapi/"], "S1（预留）")
        md = self.run_cli("status", "--file", self.lockfile, "--markdown").stdout
        self.assertIn("预留未开工的包（共 2 个）", md)

        # A new plan overlapping a reservation (or reusing its id) is rejected
        overlap = self.write_plan([{"id": "S3", "writes": ["apps/api/x.py"]}], "o.json")
        r = self.run_json("check-plan", "--file", self.lockfile, "--plan", overlap, rc=1)
        self.assertEqual(r["conflicts"][0]["type"], "write_overlap")
        self.assertEqual(r["conflicts"][0]["left"]["source"], "pending")
        dup = self.write_plan([{"id": "S2", "writes": ["libs/**"]}], "dup.json")
        self.run_json("check-plan", "--file", self.lockfile, "--plan", dup, rc=1)
        # A different session cannot lock a reserved scope either
        self.run_json("lock", "--file", self.lockfile, "--id", "S9", "--writes", "apps/web/a.ts", rc=1)

        # Pasting S1's card converts its reservation, inheriting scope and metadata
        lk = self.run_json("lock", "--file", self.lockfile, "--id", "S1",
                           "--model", "gpt-6", "--executor", "codex")
        self.assertTrue(lk["from_pending"])
        self.assertEqual(lk["lock"]["writes"], ["apps/api/**"])
        self.assertEqual(lk["lock"]["convergent"], ["openapi/"])
        self.assertEqual(lk["lock"]["branch"], "dev")
        self.assertEqual(lk["lock"]["model"], "gpt-6")
        self.assertEqual(lk["lock"]["effort"], "medium")
        self.assertEqual(lk["lock"]["executor"], "codex")
        self.assertEqual(lk["lock"]["tier"], "T2")
        st = self.run_json("status", "--file", self.lockfile)
        self.assertEqual(st["active_count"], 1)
        self.assertEqual(st["pending_count"], 1)

        # Cancel the other reservation
        rel = self.run_json("unlock", "--file", self.lockfile, "--id", "S2", "--reason", "cancel")
        self.assertEqual(rel["released"]["state"], "pending")
        self.assertEqual(rel["released"]["reason"], "cancel")
        self.assertEqual(self.run_json("status", "--file", self.lockfile)["pending_count"], 0)
        # Its scope is now free
        self.run_json("lock", "--file", self.lockfile, "--id", "S9", "--writes", "apps/web/a.ts")

    def test_expired_reservation_is_ignored_and_purged(self):
        self.run_json("init", "--file", self.lockfile)
        with open(self.lockfile, encoding="utf-8") as fh:
            st = json.load(fh)
        st["pending"] = {"OLD": {"id": "OLD", "writes": ["apps/api/**"], "convergent": [], "tasks": ["T1"],
                                 "branch": "main", "reserved_at": "2020-01-01T00:00:00Z",
                                 "expires_at": "2020-01-02T00:00:00Z"}}
        with open(self.lockfile, "w", encoding="utf-8") as fh:
            json.dump(st, fh)
        plan = self.write_plan([{"id": "S1", "writes": ["apps/api/**"]}])
        r = self.run_json("check-plan", "--file", self.lockfile, "--plan", plan)
        self.assertEqual(r["expired_pending"], ["OLD"])
        s = self.run_json("status", "--file", self.lockfile)
        self.assertEqual(s["pending_count"], 0)
        self.assertEqual(s["expired_pending"], ["OLD"])
        lk = self.run_json("lock", "--file", self.lockfile, "--id", "S1", "--writes", "apps/api/**")
        self.assertEqual(lk["expired_pending"], ["OLD"])
        with open(self.lockfile, encoding="utf-8") as fh:
            st = json.load(fh)
        self.assertNotIn("OLD", st["pending"])
        self.assertEqual(st["history"][-1]["reason"], "expired")

    def test_old_lockfile_without_pending_key_still_works(self):
        os.makedirs(os.path.dirname(self.lockfile), exist_ok=True)
        with open(self.lockfile, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "hq_exclusive_files": [".hq/LEDGER.md"], "convergent_files": [],
                       "locks": {"S1": {"id": "S1", "writes": ["a/**"], "convergent": [], "tasks": [],
                                        "branch": "main", "locked_at": "2026-12-01T00:00:00Z"}},
                       "history": []}, fh)
        plan = self.write_plan([{"id": "S2", "writes": ["b/**"]}])
        self.run_json("render-cards", "--file", self.lockfile, "--plan", plan, "--reserve")
        st = self.run_json("status", "--file", self.lockfile)
        self.assertEqual(st["active_count"], 1)
        self.assertEqual(st["pending_count"], 1)

    # ---- render-prompt：模型中立的启动提示词 ----
    def _prompt_plan(self, brief_text="## 目标\n给 api 加导出接口。\n\n## 验收标准\n1. 返回 CSV\n", **top):
        with open(os.path.join(self.tmp, "S1.brief.md"), "w", encoding="utf-8") as fh:
            fh.write(brief_text)
        with open(os.path.join(self.tmp, "S2.brief.md"), "w", encoding="utf-8") as fh:
            fh.write("## 目标\n改前端。\n```sh\n# 注释不是标题\n```\n")
        plan = {"repo": "git@github.com:acme/shop.git", "base_sha": "0123456789abcdef0123456789abcdef01234567",
                "batches": [
                    {"id": "S1", "title": "导出", "tasks": ["T-1"], "writes": ["apps/api/**"], "tier": "T2",
                     "model": "gpt-6.2-sol", "effort": "medium", "est_min": 40, "brief": "S1.brief.md"},
                    {"id": "S2", "title": "前端", "tasks": ["T-2"], "writes": ["apps/web/**"], "convergent": ["openapi/"],
                     "tier": "T1", "model": "claude-sonnet-5-5", "effort": "low", "brief": "S2.brief.md"}]}
        plan.update(top)
        return self.write_plan(plan)

    def test_render_prompt_is_model_neutral_and_complete(self):
        out = self.run_json("render-prompt", "--plan", self._prompt_plan())
        by = {p["id"]: p for p in out["prompts"]}
        mod = __import__("importlib").util
        spec = mod.spec_from_file_location("fl", SCRIPT); fl = mod.module_from_spec(spec); spec.loader.exec_module(fl)
        for sid, p in by.items():
            text = p["prompt"]
            # 整段提示词（模板 + 中立的任务说明）不含模型/厂商名、宿主专有写法、思考深度设置
            self.assertEqual(fl.lint_pack_text(text), [], sid)
            self.assertEqual(p["warnings"], [])
            for must in ("【HQ 同步汇报卡片】", "【HQ 释放锁报备】", "git switch -c hq/%s" % sid,
                         "git worktree add ../shop-wt-%s -b hq/%s" % (sid, sid), "date -u", "blocked",
                         "git push origin HEAD:hq/%s" % sid, "HQ-Task: hq/%s" % sid,
                         "会话ID: %s" % sid, "执行模型: <你的模型名>"):
                self.assertIn(must, text, (sid, must))
            self.assertNotIn(p["recommend"]["model"], text)
        # 禁止修改：HQ 独占文件 + 其他批次的写界，不含自己的
        s1 = by["S1"]["prompt"]
        forb = [l for l in s1.splitlines() if l.startswith("- 禁止修改")][0]
        self.assertIn(".hq/LEDGER.md", forb); self.assertIn("apps/web/**", forb); self.assertIn("openapi/", forb)
        self.assertNotIn("apps/api/**", forb)
        # 任务说明的标题降级挂到“## 1. 任务说明”下面，代码块里的 # 不动
        self.assertIn("#### 目标", s1); self.assertNotIn("\n## 目标", s1)
        self.assertIn("\n# 注释不是标题", by["S2"]["prompt"])
        # 包头的思考深度设置方法按推荐模型给出，只在包头
        self.assertIn("model_reasoning_effort", by["S1"]["recommend"]["effort_hint"])
        self.assertIn("Claude", by["S2"]["recommend"]["effort_hint"])
        md = self.run_cli("render-prompt", "--plan", self._prompt_plan(), "--markdown").stdout
        self.assertIn("推荐 gpt-6.2-sol / medium（在 Codex 里设 model_reasoning_effort", md)
        self.assertIn("预计 40 分钟", md)

    def test_codex_client_mode_efforts_accepted_and_hinted(self):
        plan = self.write_plan([{"id": "S1", "writes": ["a/**"], "model": "gpt-6.3-astra", "effort": "persistent"},
                                {"id": "S2", "writes": ["b/**"], "model": "claude-opus-5-5", "effort": "ultra"}], "modes.json")
        self.run_cli("init", "--file", self.lockfile)
        self.run_cli("check-plan", "--file", self.lockfile, "--plan", plan)
        bad = self.write_plan([{"id": "S1", "writes": ["a/**"], "effort": "turbo"}], "bad-effort.json")
        self.run_cli("check-plan", "--file", self.lockfile, "--plan", bad, rc=2)
        mod = __import__("importlib").util
        spec = mod.spec_from_file_location("fl", SCRIPT); fl = mod.module_from_spec(spec); spec.loader.exec_module(fl)
        self.assertIn("model_reasoning_effort 为 persistent", fl.effort_hint("gpt-6.3-astra", "persistent"))
        h = fl.effort_hint("claude-opus-5-5", "ultra")
        self.assertIn("按 max 设置", h); self.assertIn("Claude", h)
        self.assertEqual(fl.effort_hint("gpt-6-luna", "high"), "在 Codex 里设 model_reasoning_effort 为同名档位")
        self.assertIn("carbon 最高 high", fl.effort_hint("gemini-4-carbon", "xhigh"))
        self.assertIn("不能设思考深度", fl.effort_hint("gemini-pro-orchestrator-argon", "high"))
        self.assertIn("选同名后缀的模型", fl.effort_hint("gemini-4-hydrogen", "xhigh"))
        self.assertIn("选同名后缀的模型", fl.effort_hint("gemini-helium", "xhigh"))

    def test_render_prompt_flags_model_specific_brief(self):
        plan = self._prompt_plan("## 目标\n用 Claude 的 Agent 工具审查，思考深度设为 high，再运行 /hq --report 和 spawn_agent。\n")
        out = self.run_json("render-prompt", "--plan", plan, "--id", "S1")
        kinds = {w["kind"]: w["matches"] for w in out["prompts"][0]["warnings"]}
        self.assertIn("Claude", kinds["model_or_vendor_name"])
        self.assertTrue({"/hq", "Agent 工具", "spawn_agent"} <= set(kinds["host_specific_tool"]))
        self.assertIn("effort_setting", kinds)
        self.assertEqual([p["id"] for p in out["prompts"]], ["S1"])
        self.run_cli("render-prompt", "--plan", plan, "--strict", rc=3)
        md = self.run_cli("render-prompt", "--plan", plan, "--markdown").stdout
        self.assertIn("⚠ 任务说明里有模型/厂商名", md)

    def test_render_prompt_lock_file_direct_push_out_dir_and_errors(self):
        self.run_cli("init", "--file", self.lockfile)
        self.run_cli("lock", "--file", self.lockfile, "--id", "S9", "--writes", "libs/core/**")
        outdir = os.path.join(self.tmp, "packs")
        out = self.run_json("render-prompt", "--plan", self._prompt_plan(push="direct"), "--file", self.lockfile,
                            "--out-dir", outdir, "--parallel", "4")
        s1 = out["prompts"][0]["prompt"]
        self.assertIn("libs/core/**", [l for l in s1.splitlines() if l.startswith("- 禁止修改")][0])
        self.assertIn("git push origin HEAD:main", s1)
        self.assertIn("并行度不超过 4", s1)
        with open(os.path.join(outdir, "S1.prompt.md"), encoding="utf-8") as fh:
            self.assertEqual(fh.read().strip(), s1.strip())
        # 缺 brief、缺 repo/base_sha、非法 sha、未知 id
        bad = self.write_plan({"repo": "r", "base_sha": "abcdef1", "batches": [{"id": "S1", "writes": ["a/**"]}]}, "bad.json")
        self.run_cli("render-prompt", "--plan", bad, rc=2)
        nob = self.write_plan({"batches": [{"id": "S1", "writes": ["a/**"], "brief": "S1.brief.md"}]}, "nob.json")
        self.run_cli("render-prompt", "--plan", nob, rc=2)
        self.run_cli("render-prompt", "--plan", nob, "--repo", "r", "--base-sha", "not-a-sha", rc=2)
        self.run_cli("render-prompt", "--plan", self._prompt_plan(), "--id", "S7", rc=2)  # 输入错误统一退出码 2（交叉评审 A7）

    def _load_module(self):
        mod = __import__("importlib").util
        spec = mod.spec_from_file_location("fl", SCRIPT); fl = mod.module_from_spec(spec); spec.loader.exec_module(fl)
        return fl

    def test_render_prompt_push_target_equals_task_branch(self):
        # branch == hq/<id>：只推这个分支，不能同时出现“不要推送到 hq/<id>”（pack-20261214-w24 7/10 漏推）
        out = self.run_json("render-prompt", "--plan", self._prompt_plan(), "--id", "S1")
        plan = self.write_plan({"repo": "git@github.com:acme/shop.git", "base_sha": "0123456789abcdef0123456789abcdef01234567",
                                "batches": [{"id": "S1", "writes": ["apps/api/**"], "branch": "hq/S1",
                                             "brief": "S1.brief.md"}]}, "same.json")
        s1 = self.run_json("render-prompt", "--plan", plan)["prompts"][0]["prompt"]
        push = [l for l in s1.splitlines() if l.startswith("- 推送：")][0]
        self.assertIn("`git push origin HEAD:hq/S1`", push)
        self.assertIn("git fetch origin hq/S1 && git rebase FETCH_HEAD", push)
        self.assertIn("只推 hq/S1，不要推送到 main 或任何默认分支", push)
        self.assertNotIn("不要推送到 hq/S1", s1)
        self.assertNotIn("不要推送到 **hq/S1", s1)
        self.assertIn("HQ-Task: hq/S1", s1)
        self.assertNotIn("提交信息以 `[", s1)
        self.assertEqual(self._load_module().push_contradictions(s1), [])
        # target != branch：推 HEAD:hq/<id>，禁止推目标分支
        s1 = out["prompts"][0]["prompt"]
        push = [l for l in s1.splitlines() if l.startswith("- 推送：")][0]
        self.assertIn("`git push origin HEAD:hq/S1`", push)
        self.assertIn("**不要推送到 main**", push)
        rebase = [l for l in s1.splitlines() if l.startswith("- 变基：")][0]
        self.assertIn("`git fetch origin && git rebase origin/main`", rebase)
        self.assertLess(s1.index(rebase), s1.index(push))
        self.assertEqual(self._load_module().push_contradictions(s1), [])

    def test_render_prompt_self_check_rejects_push_contradiction(self):
        fl = self._load_module()
        old = "- 推送：`git fetch origin && git rebase origin/hq/S1`，然后 `git push origin hq/S1`。**不要推送到 hq/S1**，禁止强推。"
        self.assertEqual(fl.push_contradictions(old), ["hq/S1"])
        self.assertEqual(fl.push_contradictions("`git push origin HEAD:hq/S1`。只推 hq/S1，不要推送到 main"), [])
        self.assertEqual(fl.push_contradictions("推送到 hq/x。禁止推送到 `hq/x`"), ["hq/x"])
        # 任务说明里写了与模板相反的推送指令：render-prompt 报错退出（4），不输出提示词
        plan = self._prompt_plan("## 目标\n改 api。\n\n## 注意\n不要推送到 hq/S1。\n")
        r = self.run_cli("render-prompt", "--plan", plan, rc=4)
        self.assertIn("hq/S1", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_render_report_executor_fields(self):
        base = ["render-report", "--kind", "sync", "--id", "S1", "--tasks", "T1"]
        old = self.run_json(*base)["card"]
        self.assertNotIn("执行端", old)
        self.assertEqual(len(old.splitlines()), 11)
        card = self.run_json(*base, "--executor", "codex", "--model", "gpt-6",
                             "--effort", "high", "--minutes", "38")["card"]
        self.assertIn("执行端: codex", card)
        self.assertIn("执行模型: gpt-6 / high", card)
        self.assertIn("用时: 38 分钟", card)
        self.run_cli(*base, "--minutes", "-1", rc=2)


    # ---- 2026-12-15 交叉评审 A6：同步卡片缺省一律“未提供”，互相冲突的字段拒绝（AG-02、CX-06、B-09）----
    SYNC_FIELDS = ("收口状态", "完成任务", "未完成任务", "目标分支与提交", "改动文件数与摘要",
                   "独立只读审查", "本地CI验证", "清理状态", "衍生/遗留风险")

    def test_render_report_sync_defaults_are_not_provided(self):
        # 最小调用：只给会话 ID，没做审查、没跑 CI、没给仓库。卡片不能替执行端签“DONE / PASS / 已清理”
        d = self.run_json("render-report", "--kind", "sync", "--id", "S1")
        card = d["card"]
        fields = dict(l.split(": ", 1) for l in card.splitlines()[1:])
        self.assertEqual(fields["会话ID"], "S1")
        for name in self.SYNC_FIELDS:
            self.assertEqual(fields[name], "未提供", name)
        for claim in ("DONE", "PASS", "已清理", "none", "main"):
            self.assertNotIn(claim, card)
        self.assertIsNone(d["status"])
        self.assertEqual(d["missing"], list(self.SYNC_FIELDS))
        r = self.run_cli("render-report", "--kind", "sync", "--id", "S1", "--markdown")
        self.assertIn("收口状态: 未提供", r.stdout)
        self.assertNotIn("VERDICT: PASS", r.stdout)
        # --markdown 没有 JSON 的 missing 字段：缺了哪几栏在 stderr 提醒，卡片本身（stdout）保持可直接复制
        self.assertTrue(r.stdout.startswith("```text\n") and r.stdout.rstrip().endswith("```"))
        for name in ("收口状态", "独立只读审查", "本地CI验证"):
            self.assertIn(name, r.stderr)
        full = self.run_cli("render-report", "--kind", "sync", "--id", "S1", "--status", "DONE", "--tasks", "T1",
                            "--branch", "main", "--range", "abc1234..def5678", "--stat", "1 file changed",
                            "--review", "未独立审查", "--ci", "pytest 3 passed", "--cleanup", "已清理",
                            "--risks", "none", "--markdown")
        self.assertEqual(full.stderr, "")

    def test_render_report_partial_without_review_is_not_provided(self):
        d = self.run_json("render-report", "--kind", "sync", "--id", "S1", "--status", "PARTIAL",
                          "--tasks", "T1", "--remaining", "T2：卡在迁移")
        self.assertEqual(d["status"], "PARTIAL")
        self.assertIn("收口状态: PARTIAL", d["card"])
        self.assertIn("未完成任务: T2：卡在迁移", d["card"])
        self.assertIn("独立只读审查: 未提供", d["card"])
        self.assertIn("独立只读审查", d["missing"])

    def test_render_report_repo_fields_come_from_git_or_are_not_provided(self):
        # --repo 指向的不是 git 仓库：拒绝，不拿“main”“已清理”顶上
        notrepo = os.path.join(self.tmp, "notrepo")
        os.makedirs(notrepo)
        ceiling = dict(os.environ, GIT_CEILING_DIRECTORIES=self.tmp)  # 临时目录碰巧在某个仓库里时也不往上找
        r = subprocess.run([sys.executable, SCRIPT, "render-report", "--kind", "sync", "--id", "S1", "--repo", notrepo],
                           capture_output=True, text=True, env=ceiling)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertIn("不是 git 仓库", r.stderr)
        # 给了 --repo 忘了 --base：分支和 worktree 数来自 git，提交区间和摘要是未提供
        repo = os.path.join(self.tmp, "r")
        subprocess.run(["git", "init", "-q", "-b", "feature/x", repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                        "--allow-empty", "-m", "base"], check=True)
        card = self.run_json("render-report", "--kind", "sync", "--id", "S1", "--repo", repo, "--tasks", "T-1")["card"]
        self.assertIn("目标分支与提交: feature/x @ 未提供", card)
        self.assertIn("改动文件数与摘要: 未提供", card)
        self.assertIn("清理状态: 未发现额外 worktree（临时分支未核对）", card)
        # 游离 HEAD 读不出分支名：写未提供，不猜 main
        subprocess.run(["git", "-C", repo, "checkout", "-q", "--detach"], check=True)
        card = self.run_json("render-report", "--kind", "sync", "--id", "S1", "--repo", repo)["card"]
        self.assertIn("目标分支与提交: 未提供", card)
        self.assertNotIn("main", card)

    def test_render_report_rejects_conflicting_fields(self):
        base = ["render-report", "--kind", "sync", "--id", "S1"]
        # DONE 却还有未完成任务
        r = self.run_cli(*base, "--status", "DONE", "--tasks", "T1", "--remaining", "T2：卡在迁移", rc=2)
        self.assertIn("DONE", r.stderr)
        self.assertEqual(r.stdout, "")
        # PARTIAL 却声明没有未完成任务
        self.run_cli(*base, "--status", "PARTIAL", "--tasks", "T1", "--remaining", "none", rc=2)
        # DONE 却带着不通过的审查结论
        self.run_cli(*base, "--status", "DONE", "--tasks", "T1", "--review", "VERDICT: FAIL (1 High)", rc=2)
        # 同一个任务既在“完成”又在“未完成”
        r = self.run_cli(*base, "--status", "PARTIAL", "--tasks", "T1,T2", "--remaining", "T2：卡在迁移", rc=2)
        self.assertIn("T2", r.stderr)
        # 不冲突的组合照常生成
        self.run_json(*base, "--status", "DONE", "--tasks", "T1", "--remaining", "none", "--review", "未独立审查")
        self.run_json(*base, "--status", "PARTIAL", "--tasks", "T1", "--remaining", "T2",
                      "--review", "VERDICT: FAIL (1 High)")

    def test_render_report_release_remote_status_default_is_not_provided(self):
        card = self.run_json("render-report", "--kind", "release", "--id", "S2", "--reason", "blocked")["card"]
        self.assertIn("远端分支状态: 未提供", card)
        self.assertNotIn("未推送", card)

    # ---- 2026-12-15 交叉评审 A4：提示词的写界终检放在最终变基和提交之后、推送之前（AG-D01、Codex 终审）----
    def _section(self, prompt, n):
        return prompt.split("\n## %d. " % n)[1].split("\n## %d. " % (n + 1))[0]

    def test_render_prompt_final_scope_check_follows_rebase_and_uses_actual_base(self):
        base = "0123456789abcdef0123456789abcdef01234567"
        s1 = self.run_json("render-prompt", "--plan", self._prompt_plan(), "--id", "S1")["prompts"][0]["prompt"]
        sec5, sec6 = self._section(s1, 5), s1.split("\n## 6. ")[1]
        order = [sec5.index(x) for x in ("git rebase origin/main", "git merge-base HEAD origin/main",
                                          "git diff --no-renames --name-only <OLD> <NEW>",
                                          "git push origin HEAD:hq/S1")]
        self.assertEqual(order, sorted(order), sec5)
        self.assertIn("git status --short", sec5)
        self.assertIn(base, sec5)   # 取不到共同基点（没有远程）时才回退到派发基线
        # 卡片模板不再把派发时的旧基线写死成区间起点（变基后它会把别人的提交算进来）
        self.assertNotIn("%s.." % base[:12], sec6)
        self.assertIn("目标分支与提交: main @ <OLD>..<NEW>", sec6)
        self.assertIn("git diff --stat <OLD> <NEW>", sec6)
        self.assertNotIn("git diff --name-only %s..HEAD" % base, s1)
        self.assertEqual(self._load_module().lint_pack_text(s1), [])

    def test_render_prompt_final_scope_check_when_target_is_the_task_branch(self):
        plan = self.write_plan({"repo": "git@github.com:acme/shop.git", "base_sha": "0123456789abcdef0123456789abcdef01234567",
                                "batches": [{"id": "S1", "writes": ["apps/api/**"], "branch": "hq/S1",
                                             "brief": "S1.brief.md"}]}, "same2.json")
        self._prompt_plan()   # writes S1.brief.md
        s1 = self.run_json("render-prompt", "--plan", plan)["prompts"][0]["prompt"]
        sec5 = self._section(s1, 5)
        self.assertLess(sec5.index("git merge-base HEAD origin/hq/S1"), sec5.index("`git push origin HEAD:hq/S1`"))
        self.assertIn("再重做终检", [l for l in sec5.splitlines() if l.startswith("- 推送：")][0])
        self.assertEqual(self._load_module().push_contradictions(s1), [])

    def test_render_prompt_direct_push_checks_before_push_and_partial_goes_to_task_branch(self):
        fl = self._load_module()
        s1 = self.run_json("render-prompt", "--plan", self._prompt_plan(push="direct"), "--id", "S1")["prompts"][0]["prompt"]
        sec5 = self._section(s1, 5)
        order = [sec5.index(x) for x in ("git rebase origin/main", "git diff --no-renames --name-only <OLD> <NEW>",
                                          "git push origin HEAD:main")]
        self.assertEqual(order, sorted(order), sec5)
        # 目标变了（推送被拒）要重新变基、验证、终检
        self.assertTrue([l for l in sec5.splitlines() if "被拒绝" in l and "终检" in l], sec5)
        # 部分交付不许直推：改推任务分支
        self.assertTrue([l for l in sec5.splitlines() if "PARTIAL" in l and "git push origin HEAD:hq/S1" in l], sec5)
        self.assertEqual(fl.push_contradictions(s1), [])
        self.assertEqual(fl.lint_pack_text(s1), [])


if __name__ == "__main__":
    unittest.main()
