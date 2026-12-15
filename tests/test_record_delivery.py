"""record.py 的交付状态（第 1 波 S2；CX-06、CX-17、AG-02、CX-D1）。

进程退出、已提交、声明交付、已验收是四件事，加上“提交已集成”，分开记。原来只查越界就把已完成项标 DONE 并自动接力。
- 只有自身验收通过且提交已集成的任务，才解锁它的后继；
- 部分交付（含 /hq --sync 的 PARTIAL 收口）逐项算：每一项单独验收，没做完的回流；
- 没有改动的合法任务验收通过即可解锁（没有要集成的提交）。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECORD = os.path.join(ROOT, "skills", "hq", "scripts", "record.py")
GIT_ID = ["-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


class DeliveryBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.runs = os.path.join(self.tmp, "runs")
        self.rid = "r1"
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        self.write("a.txt", "a\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.git("branch", "hq/integration")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def git(self, *args):
        r = subprocess.run(["git", "-C", self.repo] + GIT_ID + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def write(self, rel, text):
        with open(os.path.join(self.repo, rel), "w") as fh:
            fh.write(text)

    def rec(self, *args, rc=0, stdin=None):
        r = subprocess.run([sys.executable, RECORD] + list(args) + ["--runs", self.runs, "--run", self.rid],
                           capture_output=True, text=True, input=stdin)
        self.assertEqual(r.returncode, rc, "args=%s\nstdout=%s\nstderr=%s" % (args, r.stdout, r.stderr))
        return json.loads(r.stdout) if r.stdout.strip().startswith("{") else r

    def register(self, tasks):
        base = {"kind": "code", "risk": "low", "tier": "T2", "model": "m", "effort": "medium", "channel": "A",
                "verify_level": "code", "est_min": 10, "auth": "merge:hq/integration", "acceptance": "-"}
        doc = {"project": "demo", "host": "claude-code", "base": self.base,
               "tasks": [dict(base, title=t["task_id"], **t) for t in tasks]}
        return self.rec("register", "--file", "-", "--repo", self.repo, stdin=json.dumps(doc))

    def task_commit(self, branch):
        self.git("switch", "-q", "-c", branch, self.base)
        self.write(branch.replace("/", "_") + ".txt", "x\n")
        self.git("add", "-A")
        self.git("commit", "-qm", branch)
        sha = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "main")
        return sha

    def integrate(self, branch):
        self.git("switch", "-q", "hq/integration")
        self.git("merge", "-q", "--no-ff", "-m", "merge " + branch, branch)
        self.git("switch", "-q", "main")

    def ready(self):
        return self.rec("ready", "--repo", self.repo, "--integration", "hq/integration")


class FourStatesTest(DeliveryBase):
    def setUp(self):
        super().setUp()
        self.register([{"task_id": "t1", "owns": ["t1/**"], "branch": "hq/t1"},
                       {"task_id": "t2", "owns": ["t2/**"], "deps": ["t1"]}])

    def test_exit_alone_unlocks_nothing(self):
        self.rec("mark", "--task", "t1", "--exited")
        d = self.ready()
        self.assertEqual(d["unlocked"], [])
        t1 = self.rec("show", "--task", "t1")["facts"]
        self.assertEqual((t1["exited"], t1["claimed"], t1["accepted"], t1["integrated"]), (True, None, None, False))

    def test_claimed_done_is_not_accepted(self):
        self.task_commit("hq/t1")
        self.rec("mark", "--task", "t1", "--exited", "--claimed", "DONE")
        d = self.ready()
        self.assertEqual(d["unlocked"], [])
        self.assertEqual(d["tasks"]["t1"]["state"], "REVIEW")

    def test_accepted_but_not_integrated_still_blocks(self):
        sha = self.task_commit("hq/t1")
        self.rec("mark", "--task", "t1", "--claimed", "DONE", "--accepted", "--commit", sha)
        d = self.ready()
        self.assertEqual(d["unlocked"], [])
        self.assertFalse(d["tasks"]["t1"]["integrated"])

    def test_accepted_and_integrated_unlocks_the_successor(self):
        sha = self.task_commit("hq/t1")
        self.rec("mark", "--task", "t1", "--claimed", "DONE", "--accepted", "--commit", sha)
        self.integrate("hq/t1")
        d = self.ready()
        self.assertEqual(d["unlocked"], ["t2"])
        self.assertEqual(d["tasks"]["t1"]["state"], "DONE")

    def test_integration_checks_the_accepted_commit_not_the_branch_name(self):
        sha = self.task_commit("hq/t1")
        self.rec("mark", "--task", "t1", "--claimed", "DONE", "--accepted", "--commit", sha)
        # 分支后来又多了提交，集成的是新提交：审过的那个提交仍算已集成（它是祖先）
        self.git("switch", "-q", "hq/t1")
        self.write("later.txt", "later\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "later")
        self.git("switch", "-q", "main")
        self.integrate("hq/t1")
        self.assertEqual(self.ready()["unlocked"], ["t2"])

    def test_rejected_task_is_failed_and_blocks(self):
        sha = self.task_commit("hq/t1")
        self.rec("mark", "--task", "t1", "--claimed", "DONE", "--rejected", "--commit", sha)
        self.integrate("hq/t1")
        d = self.ready()
        self.assertEqual(d["unlocked"], [])
        self.assertEqual(d["tasks"]["t1"]["state"], "FAILED")

    def test_no_change_task_unlocks_once_accepted(self):
        self.rec("mark", "--task", "t1", "--claimed", "DONE", "--accepted", "--no-changes")
        self.assertEqual(self.ready()["unlocked"], ["t2"])

    def test_w_commit_failed_means_not_committed(self):
        wd = os.path.join(self.tmp, "workers", "t3")
        os.makedirs(wd)
        with open(os.path.join(wd, "exit_code"), "w") as fh:
            fh.write("0\n")
        with open(os.path.join(wd, "commit.json"), "w") as fh:
            json.dump({"result": "failed", "sha": None}, fh)
        self.register([{"task_id": "t3", "channel": "W", "worker_dir": wd, "owns": ["t3/**"]}])
        d = self.ready()
        self.assertTrue(d["tasks"]["t3"]["exited"])
        self.assertFalse(d["tasks"]["t3"]["committed"])
        self.assertNotEqual(d["tasks"]["t3"]["state"], "DONE")


class PartialTest(DeliveryBase):
    def setUp(self):
        super().setUp()
        self.register([{"task_id": "S1", "channel": "F", "owns": ["s1/**"], "branch": "hq/S1",
                        "items": ["B-1", "B-2", "B-3"]},
                       {"task_id": "t-after-1", "owns": ["x/**"], "deps": ["B-1"]},
                       {"task_id": "t-after-2", "owns": ["y/**"], "deps": ["B-2"]},
                       {"task_id": "t-after-3", "owns": ["z/**"], "deps": ["B-3"]},
                       {"task_id": "t-after-S1", "owns": ["w/**"], "deps": ["S1"]}])
        self.sha = self.task_commit("hq/S1")

    def test_partial_sync_unlocks_only_items_that_were_each_accepted_and_integrated(self):
        self.rec("mark", "--task", "S1", "--claimed", "PARTIAL", "--items", "B-1,B-2", "--remaining", "B-3",
                 "--commit", self.sha)
        self.rec("mark", "--task", "S1", "--accepted", "--items", "B-1")
        self.integrate("hq/S1")
        d = self.ready()
        self.assertEqual(d["unlocked"], ["t-after-1"])
        self.assertEqual(d["requeue"], ["B-3"])
        self.assertEqual(d["tasks"]["S1"]["state"], "PARTIAL")
        self.assertEqual(d["tasks"]["S1"]["items"]["B-2"]["accepted"], None)

    def test_whole_session_counts_as_done_only_when_every_item_is(self):
        self.rec("mark", "--task", "S1", "--claimed", "DONE", "--commit", self.sha)
        self.rec("mark", "--task", "S1", "--accepted", "--items", "B-1,B-2,B-3")
        self.integrate("hq/S1")
        d = self.ready()
        self.assertEqual(d["unlocked"], ["t-after-1", "t-after-2", "t-after-3", "t-after-S1"])

    def test_items_not_declared_are_refused(self):
        r = self.rec("mark", "--task", "S1", "--accepted", "--items", "B-9", rc=2)
        self.assertIn("B-9", r.stderr)


class MetricsKnowsDeliveryTest(unittest.TestCase):
    """--check-run 对 delivery 和时间戳做同样的类型检查（写入即校验靠它）。"""

    def check(self, **kw):
        import importlib.util
        spec = importlib.util.spec_from_file_location("m", os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        row = {"type": "task", "task_id": "t1", "run_id": "r"}
        row.update(kw)
        return m.check_task(row)

    def test_bad_claimed_value(self):
        self.assertTrue(any("delivery.claimed" in p for p in self.check(delivery={"claimed": "MAYBE"})))

    def test_unknown_delivery_key(self):
        self.assertTrue(any("delivery.foo" in p for p in self.check(delivery={"foo": 1})))

    def test_delivery_flags_are_booleans(self):
        self.assertTrue(any("delivery.accepted" in p for p in self.check(delivery={"accepted": "yes"})))

    def test_timestamps(self):
        self.assertTrue(any("finished_at" in p for p in self.check(finished_at="yesterday")))

    def test_good_delivery_passes(self):
        self.assertEqual(self.check(delivery={"exited": True, "committed": "none", "claimed": "DONE", "accepted": True,
                                              "integrated": True, "items_done": [], "items_remaining": []},
                                    dispatched_at="2026-12-15T10:00:00Z", finished_at="2026-12-15T10:30:00Z"), [])


if __name__ == "__main__":
    unittest.main()
