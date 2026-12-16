"""merge-gate.py：归并前统一门禁（第 1 波 S1；CX-02、AG-11、AG-16、CX-D7）。

SKILL.md 第 8 步原来写的是 git fetch 加无参数的 git diff --stat，看不见已提交的改动。门禁供 A、B、W、F 四个通道共用：
- 按派发基线和实际候选提交比较（候选变基到新目标上时按共同基点，不把别人的提交算进来）；
- 另列未提交和未跟踪项；枚举新增、删除和改名的两端；查写界和归属；
- 测试文件被删、新增跳过标记只提示复核，不判失败；
- 归并前确认还是同一个提交（same）；
- 没有改动的合法任务（--allow-empty）仍可通过。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "hq", "scripts")
GATE = os.path.join(SCRIPTS, "merge-gate.py")
LOCKS = os.path.join(SCRIPTS, "federated-locks.py")
GIT_ID = ["-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


class GateBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        self.git("config", "core.quotePath", "true")
        self.write("src/app/a.py", "def a():\n    return 1\n")
        self.write("src/lib/util.py", "".join("def h%d():\n    return %d\n\n" % (i, i) for i in range(30)))
        self.write("tests/test_a.py", "def test_a():\n    assert True\n")
        self.write("README.md", "# r\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def git(self, *args, repo=None):
        r = subprocess.run(["git", "-C", repo or self.repo] + GIT_ID + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, "git %s\n%s%s" % (" ".join(args), r.stdout, r.stderr))
        return r.stdout.strip()

    def write(self, rel, text, repo=None):
        p = os.path.join(repo or self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)

    def gate(self, *args, rc=0):
        r = subprocess.run([sys.executable, GATE] + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, "args=%s\nstdout=%s\nstderr=%s" % (args, r.stdout, r.stderr))
        return json.loads(r.stdout) if r.stdout.strip().startswith("{") else r

    def check(self, *args, rc=0):
        return self.gate("check", "--repo", self.repo, "--base", self.base, *args, rc=rc)

    def task_branch(self, name="hq/t1"):
        self.git("switch", "-q", "-c", name)

    def commit(self, msg="work"):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")


class CommittedChangesTest(GateBase):
    def test_committed_out_of_scope_change_is_caught(self):
        """原来的 git diff --stat（工作区对比）在提交之后什么都看不到；门禁按基线..候选审已提交的改动。"""
        self.task_branch()
        self.write("src/app/a.py", "def a():\n    return 2\n")
        self.write("README.md", "# changed outside scope\n")
        self.commit()
        self.git("switch", "-q", "main")
        plain = self.git("diff", "--stat")
        self.assertEqual(plain, "", "前提：主检出里无参数 diff 看不到已提交的改动")
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**", rc=1)
        self.assertFalse(d["ok"])
        self.assertIn({"file": "README.md", "reason": "outside_scope", "state": "committed"}, d["violations"])

    def test_in_scope_change_passes_and_pins_the_candidate(self):
        self.task_branch()
        self.write("src/app/a.py", "def a():\n    return 2\n")
        sha = self.commit()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**", "--channel", "A")
        self.assertTrue(d["ok"])
        self.assertEqual(d["candidate"], sha)
        self.assertEqual(d["start"], self.base)
        self.assertEqual(d["changes"]["modified"], ["src/app/a.py"])
        self.assertEqual(d["channel"], "A")

    def test_added_and_deleted_files_are_enumerated(self):
        self.task_branch()
        self.write("src/app/new.py", "x = 1\n")
        os.remove(os.path.join(self.repo, "src/app/a.py"))
        self.commit()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**")
        self.assertEqual(d["changes"]["added"], ["src/app/new.py"])
        self.assertEqual(d["changes"]["deleted"], ["src/app/a.py"])

    def test_rename_reports_both_ends_and_checks_the_old_path(self):
        self.task_branch()
        self.git("mv", "src/lib/util.py", "src/app/util.py")
        self.commit()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**", rc=1)
        self.assertIn({"from": "src/lib/util.py", "to": "src/app/util.py"}, d["changes"]["renamed"])
        self.assertIn("src/lib/util.py", d["files"])
        self.assertIn("src/app/util.py", d["files"])
        self.assertEqual([v["file"] for v in d["violations"]], ["src/lib/util.py"])

    def test_protected_files_are_refused_even_inside_owns(self):
        self.task_branch()
        self.write("src/app/LEDGER.md", "x\n")
        self.commit()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**", "--protected", "**/LEDGER.md", rc=1)
        self.assertEqual(d["violations"], [{"file": "src/app/LEDGER.md", "reason": "protected", "state": "committed"}])


class BaselineTest(GateBase):
    def advance_main_and_rebase(self):
        self.task_branch()
        self.write("src/app/a.py", "def a():\n    return 2\n")
        self.commit()
        self.git("switch", "-q", "main")
        self.write("README.md", "# someone else\n")
        self.commit("other")
        self.git("switch", "-q", "hq/t1")
        self.git("rebase", "-q", "main")

    def test_rebased_candidate_does_not_count_others_commits(self):
        self.advance_main_and_rebase()
        d = self.check("--candidate", "hq/t1", "--target", "main", "--owns", "src/app/**")
        self.assertTrue(d["ok"], d)
        self.assertTrue(d["rebased"])
        self.assertEqual(d["files"], ["src/app/a.py"])
        self.assertEqual(d["start"], self.git("rev-parse", "main"))

    def test_rebased_candidate_without_target_points_to_target(self):
        """只给派发基线时，变基带进来的别人的提交分不出来：报越界并提示加 --target。"""
        self.advance_main_and_rebase()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**", rc=1)
        self.assertIn("--target", d["hint"])

    def test_candidate_off_the_baseline_without_target_is_an_input_error(self):
        self.task_branch()
        self.write("src/app/a.py", "def a():\n    return 2\n")
        self.commit()
        self.git("switch", "-q", "main")
        self.write("README.md", "# newer baseline\n")
        newer = self.commit("newer")
        r = self.gate("check", "--repo", self.repo, "--base", newer, "--candidate", "hq/t1", "--owns", "src/app/**", rc=2)
        self.assertIn("--target", r.stderr)


class UncommittedTest(GateBase):
    def test_uncommitted_and_untracked_items_are_listed_separately(self):
        self.task_branch()
        self.write("src/app/a.py", "def a():\n    return 2\n")
        self.commit()
        self.write("src/app/wip.py", "pending = 1\n")      # 归属内未跟踪：提示
        self.write("src/lib/util.py", "changed = 1\n")     # 归属外未暂存：越界
        self.write("notes.txt", "scratch\n")               # 归属外未跟踪：越界
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**", rc=1)
        u = d["uncommitted"]
        self.assertTrue(u["checked"])
        self.assertEqual(u["untracked"], ["notes.txt", "src/app/wip.py"])
        self.assertEqual(u["unstaged"], ["src/lib/util.py"])
        states = {(v["file"], v["state"]) for v in d["violations"]}
        self.assertEqual(states, {("src/lib/util.py", "unstaged"), ("notes.txt", "untracked")})
        self.assertTrue(any("未提交" in w for w in d.get("warnings", [])))

    def test_worktree_of_an_a_channel_task(self):
        wt = os.path.join(self.tmp, "wt-t1")
        self.git("worktree", "add", "-q", "-b", "hq/t1", wt)
        self.write("src/app/a.py", "def a():\n    return 3\n", repo=wt)
        self.git("add", "-A", repo=wt)
        self.git("commit", "-qm", "w", repo=wt)
        self.write("src/lib/stray.py", "x = 1\n", repo=wt)
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**", "--worktree", wt, rc=1)
        self.assertEqual(d["uncommitted"]["untracked"], ["src/lib/stray.py"])
        self.assertEqual(d["violations"], [{"file": "src/lib/stray.py", "reason": "outside_scope", "state": "untracked"}])

    def test_worktree_whose_head_moved_past_the_candidate_fails(self):
        wt = os.path.join(self.tmp, "wt-t1")
        self.git("worktree", "add", "-q", "-b", "hq/t1", wt)
        self.write("src/app/a.py", "def a():\n    return 3\n", repo=wt)
        self.git("add", "-A", repo=wt)
        self.git("commit", "-qm", "w", repo=wt)
        cand = self.git("rev-parse", "HEAD", repo=wt)
        self.write("src/app/a.py", "def a():\n    return 4\n", repo=wt)
        self.git("commit", "-qam", "w2", repo=wt)
        d = self.check("--candidate", cand, "--owns", "src/app/**", "--worktree", wt, rc=1)
        self.assertEqual(d["error"], "worktree_head_mismatch")


class IgnoreWorktreeTest(GateBase):
    def test_hq_checkout_on_the_candidate_can_be_left_out(self):
        """直推模式：候选已在目标上，HQ 自己的检出 HEAD 就是候选，它没提交的看板改动不属于候选。"""
        self.write("src/app/a.py", "def a():\n    return 2\n")
        cand = self.commit()
        self.write("BOARD.md", "hq's own pending edit\n")
        d = self.check("--candidate", cand, "--owns", "src/app/**", rc=1)
        self.assertIn({"file": "BOARD.md", "reason": "outside_scope", "state": "untracked"}, d["violations"])
        d = self.check("--candidate", cand, "--owns", "src/app/**", "--ignore-worktree")
        self.assertTrue(d["ok"], d)
        self.assertEqual(d["uncommitted"], {"checked": False, "reason": "ignored"})


class ReviewFlagsTest(GateBase):
    def test_deleted_test_file_only_asks_for_review(self):
        self.task_branch()
        os.remove(os.path.join(self.repo, "tests/test_a.py"))
        self.write("src/app/a.py", "def a():\n    return 2\n")
        self.commit()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**,tests/**")
        self.assertTrue(d["ok"])
        self.assertIn({"kind": "test_deleted", "file": "tests/test_a.py"}, d["review_flags"])

    def test_added_skip_marker_only_asks_for_review(self):
        self.task_branch()
        self.write("tests/test_a.py", "import pytest\n\n@pytest.mark.skip(reason='flaky')\ndef test_a():\n    assert True\n")
        self.write("src/app/a.spec.ts", "it.skip('works', () => {})\n")
        self.commit()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**,tests/**")
        self.assertTrue(d["ok"])
        flagged = sorted(f["file"] for f in d["review_flags"] if f["kind"] == "skip_added")
        self.assertEqual(flagged, ["src/app/a.spec.ts", "tests/test_a.py"])

    def test_plain_word_skip_in_code_is_not_flagged(self):
        self.task_branch()
        self.write("src/app/a.py", "def a(skip=False):\n    return 2\n")
        self.commit()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**")
        self.assertEqual(d["review_flags"], [])


class EmptyTest(GateBase):
    def test_no_changes_fail_by_default(self):
        self.task_branch()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**", rc=1)
        self.assertEqual(d["error"], "empty_change_set")

    def test_no_changes_pass_for_a_legitimate_no_change_task(self):
        self.task_branch()
        d = self.check("--candidate", "hq/t1", "--owns", "src/app/**", "--allow-empty")
        self.assertTrue(d["ok"])
        self.assertEqual(d["files"], [])


class WorkerTest(GateBase):
    def worker_dir(self, commit=None, exit_code="0"):
        d = os.path.join(self.tmp, "workers", "t1")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "base_sha"), "w") as fh:
            fh.write(self.base + "\n")
        with open(os.path.join(d, "exit_code"), "w") as fh:
            fh.write(exit_code + "\n")
        if commit is not None:
            with open(os.path.join(d, "commit.json"), "w") as fh:
                json.dump(commit, fh)
        return d

    def gate_w(self, wd, *args, rc=0):
        return self.gate("check", "--repo", self.repo, "--worker-dir", wd, *args, rc=rc)

    def test_commit_failed_is_not_mergeable(self):
        self.task_branch()
        wd = self.worker_dir({"result": "failed", "sha": None, "detail": "no identity"})
        d = self.gate_w(wd, "--candidate", "hq/t1", "--owns", "src/app/**", rc=1)
        self.assertEqual(d["error"], "commit_failed")
        self.assertEqual(d["channel"], "W")

    def test_reviewed_candidate_must_be_the_workers_commit(self):
        self.task_branch()
        self.write("src/app/a.py", "def a():\n    return 2\n")
        sha = self.commit()
        wd = self.worker_dir({"result": "committed", "sha": self.base, "unowned_tracked": []})
        d = self.gate_w(wd, "--candidate", "hq/t1", "--owns", "src/app/**", rc=1)
        self.assertEqual(d["error"], "candidate_mismatch")
        wd = self.worker_dir({"result": "committed", "sha": sha, "unowned_tracked": [], "worker_commits": []})
        d = self.gate_w(wd, "--candidate", "hq/t1", "--owns", "src/app/**")
        self.assertTrue(d["ok"], d)
        self.assertEqual(d["base"], self.base, "W 不传 --base 时取 worker 目录里的 base_sha")
        self.assertEqual(d["worker"]["commit_result"], "committed")

    def test_unowned_tracked_files_left_in_the_worktree_are_violations(self):
        self.task_branch()
        self.write("src/app/a.py", "def a():\n    return 2\n")
        sha = self.commit()
        wd = self.worker_dir({"result": "committed", "sha": sha, "unowned_tracked": ["README.md"], "unowned": ["README.md", "x.log"]})
        d = self.gate_w(wd, "--candidate", "hq/t1", "--owns", "src/app/**", rc=1)
        self.assertIn({"file": "README.md", "reason": "outside_scope", "state": "worker_unowned"}, d["violations"])

    def test_no_changes_commit_result_passes_with_allow_empty(self):
        self.task_branch()
        wd = self.worker_dir({"result": "no_changes", "sha": None})
        d = self.gate_w(wd, "--candidate", "hq/t1", "--owns", "src/app/**", "--allow-empty")
        self.assertTrue(d["ok"], d)


class FederatedTest(GateBase):
    def test_lock_table_supplies_scope_and_hq_exclusive(self):
        lockfile = os.path.join(self.tmp, "locks.json")
        subprocess.run([sys.executable, LOCKS, "init", "--file", lockfile, "--hq-exclusive", "BOARD.md"], check=True,
                       capture_output=True)
        subprocess.run([sys.executable, LOCKS, "lock", "--file", lockfile, "--id", "S1", "--writes", "src/app/**"],
                       check=True, capture_output=True)
        self.task_branch("hq/S1")
        self.write("src/app/a.py", "def a():\n    return 2\n")
        self.write("BOARD.md", "x\n")
        self.commit()
        d = self.check("--candidate", "hq/S1", "--target", "main", "--lock-file", lockfile, "--id", "S1", rc=1)
        self.assertEqual(d["channel"], "F")
        self.assertEqual(d["violations"], [{"file": "BOARD.md", "reason": "protected", "state": "committed"}])

    def test_scope_is_required(self):
        self.task_branch()
        r = self.check("--candidate", "hq/t1", rc=2)
        self.assertIn("--owns", r.stderr)


class SameCommitTest(GateBase):
    def test_same_confirms_the_reviewed_commit_before_merging(self):
        self.task_branch()
        self.write("src/app/a.py", "def a():\n    return 2\n")
        sha = self.commit()
        d = self.gate("same", "--repo", self.repo, "--ref", "hq/t1", "--sha", sha)
        self.assertTrue(d["ok"])
        self.write("src/app/a.py", "def a():\n    return 3\n")
        self.commit()
        d = self.gate("same", "--repo", self.repo, "--ref", "hq/t1", "--sha", sha, rc=1)
        self.assertFalse(d["ok"])
        self.assertIn("重新", d["hint"])


class CloudBranchTest(GateBase):
    """E4（第 3 波）补的反例：B 通道（云端会话推到远程的分支）走同一个门禁。本地只 fetch、不检出，
    门禁按“派发基线..远程分支”审已提交的越界改动；本地工作区不属于这个任务，不报未提交、未跟踪；
    远程分支审过之后又被推了一次，same 判为不是同一个提交。"""

    def setUp(self):
        super().setUp()
        self.remote = os.path.join(self.tmp, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", self.remote], check=True)
        self.git("remote", "add", "origin", self.remote)
        self.git("push", "-q", "origin", "main")
        self.cloud = os.path.join(self.tmp, "cloud")
        subprocess.run(["git", "clone", "-q", self.remote, self.cloud], check=True, capture_output=True)
        self.git("switch", "-q", "-c", "feat", repo=self.cloud)

    def cloud_push(self, rel, text):
        self.write(rel, text, repo=self.cloud)
        self.git("add", "-A", repo=self.cloud)
        self.git("commit", "-qm", "cloud work", repo=self.cloud)
        self.git("push", "-q", "origin", "feat", repo=self.cloud)
        self.git("fetch", "-q", "origin")
        return self.git("rev-parse", "origin/feat")

    def test_remote_branch_out_of_scope_change_is_caught(self):
        self.write("src/app/a.py", "def a():\n    return 2\n", repo=self.cloud)
        sha = self.cloud_push("src/lib/util.py", "x = 1\n")
        d = self.check("--candidate", "origin/feat", "--owns", "src/app/**", "--channel", "B", rc=1)
        self.assertFalse(d["ok"])
        self.assertEqual((d["channel"], d["candidate"]), ("B", sha))
        self.assertEqual(d["violations"], [{"file": "src/lib/util.py", "reason": "outside_scope", "state": "committed"}])
        self.assertEqual(sorted(d["changes"]["modified"]), ["src/app/a.py", "src/lib/util.py"])
        self.assertFalse([v for v in d["violations"] if v["state"] != "committed"])   # 本地工作区不算这个任务的

    def test_remote_branch_pushed_again_is_not_the_reviewed_commit(self):
        sha = self.cloud_push("src/app/a.py", "def a():\n    return 2\n")
        d = self.check("--candidate", "origin/feat", "--owns", "src/app/**", "--channel", "B")
        self.assertTrue(d["ok"])
        self.assertTrue(self.gate("same", "--repo", self.repo, "--ref", "origin/feat", "--sha", sha)["ok"])
        self.cloud_push("src/app/a.py", "def a():\n    return 3\n")
        d = self.gate("same", "--repo", self.repo, "--ref", "origin/feat", "--sha", sha, rc=1)
        self.assertFalse(d["ok"])


if __name__ == "__main__":
    unittest.main()
