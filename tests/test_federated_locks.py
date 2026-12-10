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

        # 1) DONE sync card auto-extracted from real git repo
        d_done = self.run_json(
            "render-report", "--kind", "sync", "--id", "S1",
            "--tasks", "T1,T2", "--repo", repo, "--base", "HEAD~1",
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
        self.assertIn("清理状态: worktree 与临时分支已清理", card)

        # 2) PARTIAL sync card with --remaining and --markdown
        md_partial = self.run_cli(
            "render-report", "--kind", "sync", "--id", "S1",
            "--status", "PARTIAL", "--tasks", "T1", "--remaining", "T2",
            "--repo", repo, "--base", "HEAD~1", "--markdown",
        ).stdout
        self.assertTrue(md_partial.startswith("```text\n"))
        self.assertIn("收口状态: PARTIAL", md_partial)
        self.assertIn("未完成任务: T2", md_partial)
        self.assertIn("未运行独立审查（PARTIAL 收口）", md_partial)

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


if __name__ == "__main__":
    unittest.main()
