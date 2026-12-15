"""federated-locks.py audit：审的必须是最终提交（2026-12-15 交叉评审 A4 的反例）。

每个用例对应一条已复现的漏审或误报：
- 改名只看新名（CX-02、B-04）
- 中文文件名被 git 转义后报越界（B-06）
- 区间取错：分支模式审到 0 个文件也通过（CX-02、B-05）；按提示词变基后把别人的提交算进来（AG-D01、B-05）；
  合并之后再按共同基点取已经迟了（Codex 终审）
- 已暂存但没提交的越界文件看不见（Codex 终审 precheck）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "federated-locks.py")
GIT_ID = ["-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


class AuditFinalCommitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.lockfile = os.path.join(self.tmp, "locks.json")  # 锁表放在仓库外，不进工作区状态
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        # 不依赖全局配置：重命名识别和路径转义都按 git 的默认行为显式固定
        self.git("config", "diff.renames", "true")
        self.git("config", "core.quotePath", "true")
        self.write("apps/api/a.py", "def a():\n    return 1\n")
        self.write("apps/web/page.tsx", "export default function Page() { return 1 }\n")
        self.write("shared/util.py", "".join("def helper_%d():\n    return %d\n\n" % (i, i) for i in range(30)))
        self.write("BOARD.md", "".join("- task %d: todo\n" % i for i in range(30)))
        self.write("文档/设计.md", "# 设计\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.cli("init", "--file", self.lockfile, "--hq-exclusive", "BOARD.md,.hq/LEDGER.md")
        self.cli("lock", "--file", self.lockfile, "--id", "S1", "--writes", "apps/api/**,文档/**")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    # ---- helpers ----
    def git(self, *args, repo=None):
        r = subprocess.run(["git", "-C", repo or self.repo] + GIT_ID + list(args),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, "git %s\n%s%s" % (" ".join(args), r.stdout, r.stderr))
        return r.stdout.strip()

    def write(self, rel, text, repo=None):
        p = os.path.join(repo or self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)

    def cli(self, *args, rc=0):
        r = subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, "args=%s\nstdout=%s\nstderr=%s" % (args, r.stdout, r.stderr))
        return r

    def audit(self, *args, rc=0, repo=None, sid="S1"):
        r = self.cli("audit", "--file", self.lockfile, "--id", sid, "--repo", repo or self.repo, *args, rc=rc)
        return json.loads(r.stdout)

    def commit_on_task_branch(self, rel="apps/api/a.py", text="def a():\n    return 2\n", branch="hq/S1"):
        self.git("switch", "-q", "-c", branch)
        self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-qm", "work")

    # ---- 改名的两端都要审（CX-02、B-04）----
    def test_rename_into_scope_also_reports_the_old_path(self):
        self.git("switch", "-q", "-c", "hq/S1")
        self.git("mv", "shared/util.py", "apps/api/util.py")
        self.git("commit", "-qm", "move util")
        d = self.audit("--range", "%s..hq/S1" % self.base, rc=1)
        self.assertEqual(sorted(d["files"]), ["apps/api/util.py", "shared/util.py"])
        self.assertEqual(d["violations"], [{"file": "shared/util.py", "reason": "outside_scope"}])

    def test_renaming_hq_exclusive_file_into_scope_is_a_violation(self):
        self.git("switch", "-q", "-c", "hq/S1")
        self.git("mv", "BOARD.md", "apps/api/BOARD.md")
        self.git("commit", "-qm", "move board")
        d = self.audit("--range", "%s..hq/S1" % self.base, rc=1)
        self.assertIn({"file": "BOARD.md", "reason": "hq_exclusive"}, d["violations"])
        self.assertIn("apps/api/BOARD.md", d["files"])

    # ---- 中文文件名不转义、按 NUL 切分（B-06）----
    def test_non_ascii_file_name_inside_scope_passes(self):
        self.commit_on_task_branch("文档/设计.md", "# 设计\n更新\n")
        d = self.audit("--range", "%s..hq/S1" % self.base)
        self.assertTrue(d["ok"])
        self.assertEqual(d["files"], ["文档/设计.md"])
        self.assertEqual(d["violations"], [])

    def test_non_ascii_file_name_outside_scope_is_reported_by_its_real_name(self):
        self.commit_on_task_branch("共享/工具.py", "x = 1\n")
        d = self.audit("--range", "%s..hq/S1" % self.base, rc=1)
        self.assertEqual(d["violations"], [{"file": "共享/工具.py", "reason": "outside_scope"}])

    # ---- 空集默认失败（CX-02、B-05）----
    def test_branch_mode_base_to_head_with_zero_files_fails(self):
        # 分支模式：候选在 hq/S1，HQ 的 HEAD 还停在基线上。文档旧写法 --range <base>..HEAD 审到 0 个文件。
        self.commit_on_task_branch("other/out-of-scope", "changed\n")
        self.git("switch", "-q", "main")
        d = self.audit("--range", "%s..HEAD" % self.base, rc=1)
        self.assertFalse(d["ok"])
        self.assertEqual(d["error"], "empty_change_set")
        self.assertEqual(d["checked_count"], 0)
        # 审合并前目标与候选的共同基点：越界提交被拦住
        d = self.audit("--target", "main", "--candidate", "hq/S1", rc=1)
        self.assertEqual(d["violations"], [{"file": "other/out-of-scope", "reason": "outside_scope"}])

    def test_empty_file_list_fails_unless_allow_empty(self):
        d = self.audit("--files", "none", rc=1)
        self.assertEqual(d["error"], "empty_change_set")
        d = self.audit("--files", "none", "--allow-empty")
        self.assertTrue(d["ok"])
        self.assertEqual(d["checked_count"], 0)
        # 已核实的只读或无需改动任务：提交区间为空时同样要显式放行
        d = self.audit("--range", "%s..HEAD" % self.base, "--allow-empty")
        self.assertTrue(d["ok"])

    # ---- 区间按合并前目标与候选的共同基点取（AG-D01、B-05）----
    def _others_land_on_main_then_s1_rebases(self):
        self.commit_on_task_branch()                       # S1 只改 apps/api/a.py
        self.git("switch", "-q", "main")
        self.write("apps/web/page.tsx", "export default function Page() { return 2 }\n")
        self.git("commit", "-qam", "S2: web")              # 别的会话的提交
        self.write("BOARD.md", "- S2 done\n")
        self.git("commit", "-qam", "hq: board")            # HQ 自己更新看板
        self.git("switch", "-q", "hq/S1")
        self.git("rebase", "-q", "main")                   # 提示词要求推送前变基
        self.git("switch", "-q", "main")

    def test_rebased_candidate_is_audited_from_merge_base_with_target(self):
        self._others_land_on_main_then_s1_rebases()
        d = self.audit("--target", "main", "--candidate", "hq/S1")
        self.assertTrue(d["ok"])
        self.assertEqual(d["files"], ["apps/api/a.py"])
        self.assertEqual(d["candidate"], self.git("rev-parse", "hq/S1"))
        self.assertEqual(d["target"], self.git("rev-parse", "main"))
        self.assertEqual(d["base"], self.git("merge-base", "main", "hq/S1"))
        # 三点区间是同一件事的另一种写法
        d3 = self.audit("--range", "main...hq/S1")
        self.assertEqual((d3["ok"], d3["files"], d3["base"]), (True, ["apps/api/a.py"], d["base"]))

    def test_dispatch_base_range_after_rebase_points_to_target_candidate(self):
        # 旧写法 <派发基线>..<候选> 在变基后会把别人的提交算进来：仍报越界（不放行），并提示改用共同基点
        self._others_land_on_main_then_s1_rebases()
        d = self.audit("--range", "%s..hq/S1" % self.base, rc=1)
        self.assertIn({"file": "BOARD.md", "reason": "hq_exclusive"}, d["violations"])
        self.assertIn("--target", d["hint"])
        self.assertIn("--candidate", d["hint"])

    def test_range_whose_start_is_not_an_ancestor_is_rejected(self):
        # 目标前进了而候选没变基：两点区间 main..hq/S1 会把 main 上别人的提交倒着算成改动
        self.commit_on_task_branch()
        self.git("switch", "-q", "main")
        self.write("apps/web/page.tsx", "export default function Page() { return 2 }\n")
        self.git("commit", "-qam", "S2: web")
        r = self.cli("audit", "--file", self.lockfile, "--id", "S1", "--repo", self.repo,
                     "--range", "main..hq/S1", rc=2)
        self.assertIn("--target", r.stderr)
        d = self.audit("--target", "main", "--candidate", "hq/S1")
        self.assertEqual(d["files"], ["apps/api/a.py"])

    def test_candidate_already_merged_into_target_fails(self):
        # 合并之后再取共同基点已经迟了：基点就是候选自己，区间是空的
        self.commit_on_task_branch("other/out-of-scope", "changed\n")
        self.git("switch", "-q", "main")
        self.git("merge", "-q", "--ff-only", "hq/S1")
        d = self.audit("--target", "main", "--candidate", "hq/S1", rc=1)
        self.assertEqual(d["error"], "empty_change_set")
        self.assertEqual(d["empty_reason"], "candidate_in_target")

    def test_two_external_sessions_full_flow_with_remote(self):
        # r06：两个外部会话各自 clone，同一基线；S2 先合入，HQ 更新看板；S1 按提示词变基后推 hq/S1
        origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "clone", "-q", "--bare", self.repo, origin], check=True)
        self.git("remote", "add", "origin", origin)
        self.git("fetch", "-q", "origin")
        s1 = os.path.join(self.tmp, "s1")
        subprocess.run(["git", "clone", "-q", origin, s1], check=True)
        self.git("switch", "-q", "-c", "hq/S1", self.base, repo=s1)
        # S2 的改动和 HQ 的看板提交先进 main
        self.write("apps/web/page.tsx", "export default function Page() { return 2 }\n")
        self.git("commit", "-qam", "S2: web")
        self.write("BOARD.md", "- S2 done\n")
        self.git("commit", "-qam", "hq: board")
        self.git("push", "-q", "origin", "main")
        # S1 完工：变基到最新 main，推 hq/S1
        self.write("apps/api/a.py", "def a():\n    return 2\n", repo=s1)
        self.git("commit", "-qam", "api change", repo=s1)
        self.git("fetch", "-q", "origin", repo=s1)
        self.git("rebase", "-q", "origin/main", repo=s1)
        self.git("push", "-q", "origin", "HEAD:hq/S1", repo=s1)
        # HQ 收口：取回候选，合并前审
        self.git("fetch", "-q", "origin")
        d = self.audit("--target", "origin/main", "--candidate", "origin/hq/S1")
        self.assertTrue(d["ok"])
        self.assertEqual(d["files"], ["apps/api/a.py"])

    # ---- 另列暂存、未暂存、未跟踪项（Codex 终审 precheck）----
    def test_staged_out_of_scope_file_is_listed_and_fails(self):
        self.commit_on_task_branch()                        # 已有 1 个合法提交
        self.write("ui/precheck", "x\n")
        self.git("add", "ui/precheck")                      # 另暂存一个越界文件
        d = self.audit("--range", "%s..HEAD" % self.base, rc=1)
        self.assertFalse(d["ok"])
        self.assertEqual(d["files"], ["apps/api/a.py"])     # 提交区间本身没越界
        self.assertEqual(d["violations"], [])
        wt = d["worktree"]
        self.assertTrue(wt["checked"])
        self.assertEqual(wt["staged"], ["ui/precheck"])
        self.assertEqual(wt["violations"], [{"file": "ui/precheck", "reason": "outside_scope", "state": "staged"}])

    def test_unstaged_and_untracked_items_are_listed_separately(self):
        self.commit_on_task_branch()
        self.write("apps/web/page.tsx", "// edited, not staged\n")   # 未暂存，越界
        self.write("BOARD.md", "- sneaky\n")                         # 未暂存，HQ 独占
        self.write("scratch/notes.txt", "tmp\n")                     # 未跟踪，越界
        self.write("apps/api/new.py", "y = 1\n")                     # 未跟踪，写界内
        d = self.audit("--target", "main", "--candidate", "HEAD", rc=1)
        wt = d["worktree"]
        self.assertEqual(wt["staged"], [])
        self.assertEqual(sorted(wt["unstaged"]), ["BOARD.md", "apps/web/page.tsx"])
        self.assertEqual(sorted(wt["untracked"]), ["apps/api/new.py", "scratch/notes.txt"])
        got = sorted((v["file"], v["reason"], v["state"]) for v in wt["violations"])
        self.assertEqual(got, [("BOARD.md", "hq_exclusive", "unstaged"),
                               ("apps/web/page.tsx", "outside_scope", "unstaged"),
                               ("scratch/notes.txt", "outside_scope", "untracked")])

    def test_in_scope_uncommitted_change_only_warns(self):
        self.commit_on_task_branch()
        self.write("apps/api/new.py", "y = 1\n")
        d = self.audit("--target", "main", "--candidate", "HEAD")
        self.assertTrue(d["ok"])
        self.assertEqual(d["worktree"]["untracked"], ["apps/api/new.py"])
        self.assertEqual(d["worktree"]["violations"], [])
        self.assertTrue(any("未提交" in w for w in d["warnings"]))

    def test_worktree_of_another_checkout_is_not_attributed_to_candidate(self):
        # HQ 在自己的检出里审取回的候选：HQ 自己没提交的看板改动不算到外部会话头上
        self.commit_on_task_branch()
        self.git("switch", "-q", "main")
        self.write("BOARD.md", "- hq is editing\n")
        d = self.audit("--target", "main", "--candidate", "hq/S1")
        self.assertTrue(d["ok"])
        self.assertFalse(d["worktree"]["checked"])
        # HEAD 就是候选、但这是 HQ 自己的检出时，显式跳过工作区
        self.git("checkout", "-q", "--", "BOARD.md")
        self.git("switch", "-q", "hq/S1")
        self.write("BOARD.md", "- hq is editing\n")
        self.audit("--range", "%s..HEAD" % self.base, rc=1)
        d = self.audit("--range", "%s..HEAD" % self.base, "--ignore-worktree")
        self.assertTrue(d["ok"])
        self.assertFalse(d["worktree"]["checked"])

    def test_staged_rename_counts_both_ends(self):
        # 暂存区里的改名（还没提交）：旧路径在别人的写界里，同样要列出来
        self.commit_on_task_branch()
        self.git("mv", "shared/util.py", "apps/api/util.py")
        d = self.audit("--target", "main", "--candidate", "HEAD", rc=1)
        self.assertEqual(sorted(d["worktree"]["staged"]), ["apps/api/util.py", "shared/util.py"])
        self.assertEqual(d["worktree"]["violations"],
                         [{"file": "shared/util.py", "reason": "outside_scope", "state": "staged"}])

    def test_status_parser_handles_rename_entries_of_older_git(self):
        # 不认 status.renames 的旧 git 会给出 "R  新名\0旧名\0" 这种两段的条目
        import importlib.util
        spec = importlib.util.spec_from_file_location("fl_audit", SCRIPT)
        fl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fl)
        raw = ("R  apps/api/util.py\0shared/util.py\0 M apps/web/page.tsx\0MM apps/api/a.py\0"
               "D  gone.py\0?? 文档/新.md\0!! build/out.bin\0").encode("utf-8")
        staged, unstaged, untracked = fl._parse_status_z(raw)
        self.assertEqual(staged, ["apps/api/util.py", "shared/util.py", "apps/api/a.py", "gone.py"])
        self.assertEqual(unstaged, ["apps/web/page.tsx", "apps/api/a.py"])
        self.assertEqual(untracked, ["文档/新.md"])

    # ---- 参数 ----
    def test_target_and_candidate_must_come_together(self):
        self.commit_on_task_branch()
        base = ["audit", "--file", self.lockfile, "--id", "S1", "--repo", self.repo]
        r = self.cli(*base, "--target", "main", rc=2)
        self.assertIn("--candidate", r.stderr)
        self.cli(*base, "--candidate", "hq/S1", rc=2)
        self.cli(*base, "--target", "main", "--candidate", "hq/S1", "--range", "main...hq/S1", rc=2)
        self.cli(*base, "--target", "main", "--candidate", "no-such-ref", rc=2)

    def test_range_needs_two_resolvable_commits(self):
        self.commit_on_task_branch()
        base = ["audit", "--file", self.lockfile, "--id", "S1", "--repo", self.repo]
        self.cli(*base, "--range", "deadbeef..HEAD", rc=2)
        self.cli(*base, "--range", self.base, rc=2)         # 单个引用是“和工作区比”，不是提交区间
        out = os.path.join(self.tmp, "injected.txt")
        self.cli(*base, "--range=--output=%s" % out, rc=2)  # 区间两端先解析成提交，不原样交给 git
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
