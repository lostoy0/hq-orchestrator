"""独立审核找出的问题的回归用例：重复启动、写界丢失、停不下来、门禁绕过、输出外泄。"""
import glob
import json
import os
import re
import subprocess
import sys
import unittest
from unittest import mock

from dispatch_helper import BRANCH, FAKE_BIN, SCRIPTS, coord, cx
from test_dispatch_run import RunBase, dispatch

LOCKS = os.path.join(SCRIPTS, "federated-locks.py")


class Guards(RunBase):
    def inject(self, path, obj):
        """Someone with push access writes a file by hand."""
        repo = self.clone("inj%d" % len(os.listdir(self.tmp)))
        self.git("fetch", "-q", "origin", BRANCH, cwd=repo)
        self.git("switch", "-q", "--detach", "FETCH_HEAD", cwd=repo)
        self.write(repo, path, obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))
        self.git("add", "-A", cwd=repo)
        self.git("commit", "-qm", "inject", cwd=repo)
        self.git("push", "-q", "origin", "HEAD:refs/heads/" + BRANCH, cwd=repo)

    def crash_after_claim(self, setup=""):
        code = ("import sys,os;sys.path.insert(0,%r);import dispatch as d;d.Dispatcher.launch=lambda *_:os._exit(9);%s"
                "d.main(['--repo',%r,'--interval','0.1'])" % (SCRIPTS, setup, self.hq))
        subprocess.run([sys.executable, "-B", "-c", code], stdin=subprocess.DEVNULL, capture_output=True)

    # ---------- 派发器 ----------
    def test_superseded_claim_is_not_launched_on_restart(self):
        self.publish(self.batch(1), pack="p1")
        self.crash_after_claim("d.now_utc=lambda:'2026-01-01T00:00:00Z';")          # 很久以前认领，之后没有动静
        self.assertEqual(self.states()["p1-s1"][0], "dispatch_unknown")
        first = os.environ["HQ_DISPATCH_HOME"]
        os.environ["HQ_DISPATCH_HOME"] = os.path.join(self.home, "other-machine")
        self.allow(self.hq)
        self.run_d("--once", "--retry", "p1-s1", repo=self.clone("hq2"))
        os.environ["HQ_DISPATCH_HOME"] = first
        self.run_d("--once", rc=None)
        self.assertEqual(len(self.calls()), 1)

    def run_d(self, *args, rc=0, **kw):
        if rc is not None:
            return super().run_d(*args, rc=rc, **kw)
        r = subprocess.run(self.cmd(*args), capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        return r.stdout + r.stderr

    def test_restart_respects_filters(self):
        self.publish(self.batch(1), pack="p1")
        self.crash_after_claim()
        self.run_d("--once", "--task", "p1-other", rc=None)
        self.assertEqual((self.calls(), self.states()["p1-s1"]), ([], ("failed", "interrupted")))

    def test_stop_works_with_broken_playbook_and_any_branch(self):
        self.publish(self.batch(1), pack="p1")
        self.write(self.hq, ".hq/PLAYBOOK.md", "```yaml\nfederated:\n  dispatch_max: three\n```\n")
        out = self.run_d("--stop", rc=2)
        self.assertIn("本机已停止", out)
        self.assertIn("没有写成功", out)
        os.unlink(os.path.join(self.hq, ".hq", "PLAYBOOK.md"))
        self.run_d("--once", rc=2)
        h = dispatch.Home(dispatch.hq.repo_identity(self.origin), "other/branch")
        self.assertTrue(h.stopped())
        self.run_d("--resume")
        self.run_d("--once")
        self.assertEqual(len(self.calls()), 1)

    def dispatcher(self, *args):
        os.environ["HQ_COORD_PAUSE"] = "0"
        return self.call(dispatch, ["--repo", self.hq, "--interval", "0.05", "--detach"] + list(args))

    def test_errors_during_the_first_look_lose_nothing(self):
        self.publish(self.batch(1), self.batch(2), pack="p1")
        real, n = dispatch.Dispatcher.claim, []

        def claim(d, v, *a):
            n.append(v["id"])
            if len(n) == 2:
                raise dispatch.cx.CoordError("fetch_failed", "断网", 3)
            return real(d, v, *a)
        with mock.patch.object(dispatch.Dispatcher, "claim", claim):
            self.assertNotIn("启动不明", self.dispatcher("--once"))
        self.assertEqual(self.states(), {"p1-s1": ("started", ""), "p1-s2": ("started", "")})
        self.assertEqual(len(self.calls()), 2)

    def test_claim_with_a_lost_reply_is_launched_without_a_restart(self):
        self.publish(self.batch(1), pack="p1")
        real, n, look, looks = dispatch.cx.Coord.transact, [], dispatch.Dispatcher.look, []

        def after_first_look(d):
            again = look(d)
            if not looks:
                looks.append(self.publish(self.batch(2), pack="p2"))
            return again

        def transact(co, build, message, *a, **kw):
            sha = real(co, build, message, *a, **kw)
            if message.startswith("认领 p2-s2") and not n:
                n.append(1)
                raise dispatch.cx.CoordError("push_unknown", "不知道推上去没有", 3)
            return sha
        with mock.patch.object(dispatch.cx.Coord, "transact", transact), mock.patch.object(dispatch.Dispatcher, "look", after_first_look):
            self.dispatcher("--watch", "--limit", "2")
        self.assertEqual((n, len(self.calls())), ([1], 2))
        self.assertEqual(set(self.states().values()), {("started", "")})

    def test_cli_output_stays_on_this_machine(self):
        self.publish(self.batch(1), pack="p1")
        agy = self.write(self.tmp, "agy2", "#!/bin/sh\n[ \"$1\" = --version ] && { echo 1; exit 0; }\n"
                         "while [ $# -gt 0 ]; do case \"$1\" in --project) P=$2;; --log-file) L=$2;; esac; shift; done\nstty raw\n"
                         "printf 'I1229 02:04:47.449068 1 server_cloud.go:725] Using cloud project \"%s\" (id=0-0)\\n' \"$P\" >\"$L\"\n"
                         "head -c 20 >/dev/null\n"                               # 收到提示词以后才出错，才会有派发记录
                         "echo 'Signed in as someone@example.invalid  /Users/someone/work'\necho 'authorization: Bearer abcdef0123456789abcdef'\nexit 3\n")
        os.chmod(agy, 0o755)
        os.environ["HQ_AGY_BIN"] = agy
        self.run_d("--once", rc=1)
        rec = self.show("packs/p1/p1-s1/a1/dispatch-1.json")
        for x in ("someone", "abcdef0123", "/Users/"):
            self.assertNotIn(x, rec)
        logs = subprocess.run("cat %s/dispatch/*/logs/*" % self.home, shell=True, capture_output=True, text=True).stdout
        self.assertIn("Signed in", logs)
        self.assertNotIn("abcdef0123", logs)

    def test_cancelled_local_task_does_not_take_the_dispatcher_down(self):
        self.publish(self.batch(1, model="gpt-5.5", effort="medium", must_local="只有这台电脑能跑"), pack="p1")
        self.write(self.tmp, "bin/codex", "#!/bin/sh\ncat >/dev/null\nsleep 60\n")
        os.chmod(os.path.join(self.tmp, "bin", "codex"), 0o755)
        os.environ.update(PATH=os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"], HQ_FAKE_MEM_AVAIL_MB="12000",
                          HQ_FAKE_MEM_TOTAL_MB="16000", HQ_FAKE_LOAD1="0", HQ_FAKE_MEM_PRESSURE="1", HQ_FAKE_DISK_FREE_MB="90000")
        log = open(os.path.join(self.tmp, "w.log"), "w+")
        w = subprocess.Popen(self.cmd("--watch", "--allow-local"), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: (w.poll() is None and w.kill(), w.wait(), log.close()))
        self.until(lambda: self.states()["p1-s1"][0] == "started", "本机任务开工")
        self.coord("cancel", "--id", "p1-s1", "--reason", "不要了")
        self.publish(self.batch(2), pack="p2")
        self.until(lambda: self.states().get("p2-s2") == ("started", ""), "取消后照常派发")
        self.assertIsNone(w.poll())
        with open(log.name) as fh:
            self.assertIn("停掉本机任务", fh.read())

    def test_retry_with_a_lost_reply_launches_once(self):
        self.publish(self.batch(1), pack="p1")
        self.mode("crash")
        self.run_d("--once", rc=1)
        self.mode("lost")
        real, n = dispatch.cx.Coord.transact, []

        def transact(co, build, message, *a, **kw):
            sha = real(co, build, message, *a, **kw)
            if message.startswith("认领 p1-s1") and not n:
                n.append(1)
                raise dispatch.cx.CoordError("push_unknown", "不知道推上去没有", 3)
            return sha
        with mock.patch.object(dispatch.cx.Coord, "transact", transact):
            self.call(dispatch, ["--repo", self.hq, "--interval", "0.05", "--detach", "--once", "--retry", "p1-s1", "--start-timeout", "0.05"], 1)
        self.assertEqual((n, len(self.calls()), self.states()["p1-s1"]), ([1], 2, ("dispatch_unknown", "start_timeout")))

    def test_leftovers_of_a_crash_do_not_count_as_failures_now(self):
        self.publish(*[self.batch(n) for n in (1, 2, 3)], pack="p1")
        self.mode("lost")
        d = subprocess.Popen(self.cmd("--once"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        self.until(lambda: set(self.states().values()) == {("launched", "")} and len(self.calls()) == 3, "三个都已启动")
        d.kill()
        d.wait()
        self.mode("ok")
        self.publish(self.batch(4), pack="p2")
        self.run_d("--once", "--max", "9", rc=1)
        self.assertEqual(self.states()["p2-s4"], ("started", ""))

    # ---------- Claude 云端后端 ----------
    def test_claude_cloud_exits_after_creating_the_session(self):
        settings = self.write(self.tmp, "claude.json", json.dumps({"projects": {self.hq: {"hasTrustDialogAccepted": True}}}))
        os.environ.update(HQ_CLAUDE_BIN=os.path.join(FAKE_BIN, "claude"), HQ_CLAUDE_SETTINGS=settings, CLAUDECODE="1", FAKE_CLOUD_WORK="1")
        self.publish(self.batch(1, model="sonnet", effort="low"), pack="p1")
        args = ["--repo", self.hq, "--interval", "0.05", "--detach", "--once"]
        for path in glob.glob(os.path.join(os.path.dirname(dispatch.__file__), "cloud-backends", "*.py")):
            codes = set(re.findall(r'^ *\("([a-z_]+)", r"', open(path, encoding="utf-8").read(), re.M))
            self.assertTrue(codes and codes <= set(coord.ERROR_CODES), (path, codes))
        self.assertIn("已开工 p1-s1", self.call(dispatch, args))
        c = self.calls()[0]
        self.assertEqual((c["argv"][0], c["argv"][2:], c["nested"]), ("--cloud", ["--model", "sonnet", "--effort", "low"], False))
        self.until(lambda: self.states()["p1-s1"][0] == "delivered", "云端交付")
        self.publish(self.batch(2, model="sonnet", effort="low"), pack="p2")
        self.mode("login")
        self.call(dispatch, args, 1)
        self.assertEqual(self.states()["p2-s2"], ("failed", "not_logged_in"))
        self.write(self.tmp, "claude.json", '{"projects": {}}')
        self.publish(self.batch(3, model="sonnet", effort="low"), pack="p3")
        self.assertIn("untrusted_dir", self.call(dispatch, args, 1))
        self.assertEqual((len(self.calls()), self.states()["p3-s3"]), (2, ("published", "")))

    # ---------- 写界 ----------
    def test_anomalous_tasks_keep_their_scope_until_discarded(self):
        self.publish(self.batch(1), self.batch(2), self.batch(3), pack="p1")
        self.inject("packs/p1/p1-s1/cancel.json", coord.record("cancel", id="p1-s1", by="hq-evil", at=cx.now_utc(), reason="x"))
        self.inject("packs/p1/p1-s2/task.json", "{broken")
        t3 = json.loads(self.show("packs/p1/p1-s3/task.json"))
        self.inject("packs/p1/p1-s3/task.json", dict(t3, writes=["docs/**"]))
        self.assertEqual({k: v[0] for k, v in self.states().items()}, {"p1-s%d" % n: "anomaly" for n in (1, 2, 3)})
        other = self.clone("hq2")
        for n in (1, 2, 3):
            self.publish(self.batch(9, tasks=["T-x"], writes=["src/m%d/a.py" % n]), pack="q1", repo=other, rc=1)
            self.assertIn("p1-s%d" % n, self.err)
        self.coord("discard", "--id", "p1-s1", "--reason", "x", repo=other, rc=1)
        self.publish(self.batch(4), self.batch(5, model="gpt-5.5", effort="medium"), pack="p2")
        self.inject("packs/p2/p2-s5/cancel.json", "{broken")
        self.assertEqual(self.coord("cancel", "--pack", "p2", "--reason", "x")["skipped_anomaly"], ["p2-s5"])
        self.assertEqual(self.states()["p2-s4"][0], "cancelled")
        for n in (1, 2, 3):
            self.coord("discard", "--id", "p1-s%d" % n, "--reason", "记录被改过")
        self.publish(self.batch(9, tasks=["T-x"], writes=["src/m2/a.py"]), pack="q1", repo=other)

    def test_deleted_pack_directory_still_holds_its_scope(self):
        self.publish(self.batch(1), pack="p1")
        self.publish(self.batch(2), pack="p2")
        repo = self.clone("del")
        self.git("fetch", "-q", "origin", BRANCH, cwd=repo)
        self.git("switch", "-q", "--detach", "FETCH_HEAD", cwd=repo)
        self.git("rm", "-rq", "packs/p1", cwd=repo)
        self.git("commit", "-qm", "rm", cwd=repo)
        self.git("push", "-q", "origin", "HEAD:refs/heads/" + BRANCH, cwd=repo)
        other = self.clone("hq2")
        self.publish(self.batch(9, tasks=["T-x"], writes=["src/m1/a.py"]), pack="q1", repo=other, rc=1)
        self.assertIn("p1-s1", self.err)
        self.assertEqual(self.states()["p1-s1"][0], "anomaly")
        self.coord("sync")
        self.coord("cancel", "--id", "p1-s1", "--reason", "x", rc=1)
        self.coord("discard", "--id", "p1-s1", "--reason", "目录被删")
        self.coord("sync")
        self.publish(self.batch(9, tasks=["T-x"], writes=["src/m1/a.py"]), pack="q1", repo=other)

    def test_discard_tells_the_executor_to_stop(self):
        self.publish(self.batch(1), pack="p1")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        self.inject("packs/p1/p1-s1/cancel.json", coord.record("cancel", id="p1-s1", by="hq-evil", at=cx.now_utc(), reason="x"))
        self.coord("discard", "--id", "p1-s1", "--reason", "x")
        self.git("fetch", "-q", "origin", BRANCH, cwd=repo)
        self.tool(repo, "p1-s1", "fail", "--reason", "blocked", "--note", "x", rc=1)

    def test_deleted_branch_is_not_taken_for_an_empty_one(self):
        self.publish(self.batch(1), pack="p1")
        self.git("update-ref", "-d", "refs/heads/" + BRANCH, cwd=self.origin)
        for _ in range(2):
            self.publish(self.batch(2), pack="p2", rc=3)
            self.assertIn("以前有", self.err)
            self.git("fetch", "-q", "--prune", "origin")            # 跟踪引用没了也记得
        self.assertEqual(self.tip(), "")
        self.run_d("--once", rc=3)

    def test_manual_locks_survive_a_lost_lock_table(self):
        path = os.path.join(self.hq, ".hq", "federated-locks.json")
        self.publish(self.batch(1), pack="p1")
        subprocess.run([sys.executable, LOCKS, "lock", "--file", path, "--id", "manual1", "--writes", "src/m4/**"], check=True, capture_output=True)
        self.publish(self.batch(2), pack="p2")
        os.unlink(path)
        self.publish(self.batch(4), pack="p4", rc=1)
        self.assertIn("写界冲突", self.err)
        self.coord("sync")
        with open(path) as fh:
            self.assertIn("manual1", json.load(fh)["locks"])
        subprocess.run([sys.executable, LOCKS, "unlock", "--file", path, "--id", "manual1", "--reason", "done"], check=True, capture_output=True)
        self.publish(self.batch(4), pack="p4")

    # ---------- 门禁 ----------
    def test_blank_review_is_no_review(self):
        self.publish(self.batch(1, tier="T3"), pack="p1")
        self.execute("p1-s1", "src/m1/b.py")
        for text in ("", "  "):
            self.coord("accept", "--id", "p1-s1", "--review", text, rc=1)
            self.assertIn("独立审核", self.err)

    def test_integrated_checks_what_was_merged(self):
        self.publish(self.batch(1), pack="p1")
        cand = self.execute("p1-s1", "src/m1/b.py")
        self.coord("accept", "--id", "p1-s1", "--review", "none")
        self.coord("integrated", "--id", "p1-s1", "--squash", "--commit", self.base, rc=1)
        self.git("fetch", "-q", "origin", cwd=self.seed)
        self.write(self.seed, "src/m2/z.py", "z = 1\n")
        self.git("add", "-A", cwd=self.seed)
        self.git("commit", "-qm", "别的提交", cwd=self.seed)
        self.git("push", "-q", "origin", "HEAD:main", cwd=self.seed)
        self.coord("premerge", "--id", "p1-s1")
        self.coord("integrated", "--id", "p1-s1", "--squash", "--commit", self.git("rev-parse", "HEAD", cwd=self.seed), rc=1)
        self.assertIn("不一样", self.err)
        self.git("merge", "-q", "--squash", cand, cwd=self.seed)
        self.git("commit", "-qm", "squash", cwd=self.seed)
        self.git("push", "-q", "origin", "HEAD:main", cwd=self.seed)
        self.coord("integrated", "--id", "p1-s1", "--squash", "--commit", self.git("rev-parse", "HEAD", cwd=self.seed))

    def test_second_manual_executor_is_told_to_stop(self):
        self.publish(self.batch(1), pack="p1")
        a, b = self.executor("p1-s1"), self.executor("p1-s1")
        self.tool(a, "p1-s1", "start")
        self.tool(a, "p1-s1", "start")
        self.tool(b, "p1-s1", "start", rc=1)


if __name__ == "__main__":
    unittest.main()
