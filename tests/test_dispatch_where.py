"""在哪跑：auto 走云端、local 在本机、必须本地的任务总在本机；模型和思考深度不能准确指定时拒绝；本机执行的权限。"""
import json
import os
import pty
import select
import subprocess
import sys
import unittest

from dispatch_helper import FAKE_BIN, SCRIPTS, coord
from test_dispatch_run import RunBase, dispatch

LOCKS = os.path.join(SCRIPTS, "federated-locks.py")
GPT = {"model": "gpt-6.2-sol", "effort": "high"}


class Where(RunBase):
    def setUp(self):
        super().setUp()
        bin_ = os.path.join(self.tmp, "bin")
        os.makedirs(bin_)
        os.symlink(os.path.join(FAKE_BIN, "codex"), os.path.join(bin_, "codex"))
        os.environ.update(PATH=bin_ + os.pathsep + os.environ["PATH"], HQ_FAKE_MEM_AVAIL_MB="12000", HQ_FAKE_MEM_TOTAL_MB="16000",
                          HQ_FAKE_LOAD1="0", HQ_FAKE_MEM_PRESSURE="1", HQ_FAKE_DISK_FREE_MB="90000")

    def codex(self, n, **kw):
        return self.batch(n, **dict(GPT, **kw))

    def claims(self, sid):
        a = self.coord("show", "--id", sid)["attempts"]["1"]
        return [c["channel"] for _k, c in sorted(a["claims"].items())]

    # ---------- Codex 云端 ----------
    def test_codex_cloud_gets_exact_model_and_depth(self):
        os.environ["FAKE_CLOUD_WORK"] = "1"
        self.publish(self.codex(1, tier="T0"), pack="p1")
        self.assertIn("已开工 p1-s1", self.run_d("--once"))
        c = self.calls()[0]
        self.assertEqual(c["argv"][:-1], ["exec", "--cloud", "--json", "-m", "gpt-6.2-sol", "--effort", "high"])
        self.assertIn("mktemp -d", c["argv"][-1])
        self.assertEqual((c["tty"], c["cwd"]), (True, self.hq))
        self.until(lambda: self.states()["p1-s1"][0] == "delivered", "云端交付")
        self.assertIn("| 云端 |", self.coord("status", text=True))

    def test_codex_too_old_for_depth_is_refused_not_run_at_a_default(self):
        self.publish(self.codex(1), pack="p1")
        self.mode("old")
        out = self.run_d("--once", "--allow-local", rc=1)
        self.assertIn("codex update", out)
        self.assertIn("--where local --allow-local --task p1-s1 --repo", out)
        self.assertEqual((self.calls(), self.states()["p1-s1"]), ([], ("published", "")))

    def test_codex_start_with_unknown_outcome(self):
        self.publish(self.codex(1), pack="p1")
        self.mode("maybe")
        self.run_d("--once", "--allow-local", rc=1)
        self.assertEqual((self.states()["p1-s1"], len(self.calls())), (("dispatch_unknown", "cli_failed"), 1))

    def test_possibly_started_is_never_a_definite_failure(self):
        """服务忙的字样和“可能已经建了”一起出现，或模型的话把输出冲掉了开头：都不能当成确定没启动。"""
        for n, mode in ((1, "maybe429"), (2, "flood")):
            self.publish(self.codex(n), pack="p%d" % n)
            self.mode(mode)
            out = self.run_d("--once", "--allow-local", "--task", "p%d-s%d" % (n, n), rc=1)
            self.assertEqual(self.states()["p%d-s%d" % (n, n)][0], "dispatch_unknown", out)
            self.assertNotIn("不会自动改到本机", out)

    # ---------- auto ----------
    def test_auto_is_the_cloud_except_for_must_local_tasks(self):
        out = self.publish(self.codex(1, tier="T0"), self.batch(2), self.codex(3, must_local="要用这台电脑的模拟器"), pack="p1")
        self.assertEqual((out["where"], [t["where"] for t in out["tasks"]]), ("auto", ["auto", "auto", "local"]))
        self.run_d("--once", "--allow-local")
        self.assertEqual([self.claims("p1-s%d" % n) for n in (1, 2, 3)], [["cloud"], ["cloud"], ["local"]])

    def test_cloud_failure_never_moves_a_task_here_by_itself(self):
        self.publish(self.codex(1), pack="p1")
        self.mode("noeffort")
        out = self.run_d("--once", "--allow-local", rc=1)
        self.assertIn("--where local --allow-local --task p1-s1 --retry p1-s1", out)
        self.run_d("--once", "--allow-local")
        self.run_d("--once", "--allow-local", "--where", "local")
        self.assertEqual((self.claims("p1-s1"), self.states()["p1-s1"]), (["cloud"], ("failed", "model_unavailable")))
        self.run_d("--once", "--where", "local", "--allow-local", "--task", "p1-s1", "--retry", "p1-s1")
        self.assertEqual((self.claims("p1-s1"), self.states()["p1-s1"]), (["cloud", "local"], ("delivered", "")))
        self.assertIn("| 本机 |", self.coord("status", text=True))
        self.assertTrue(self.coord("sync")["review"][0]["gate"]["ok"])

    # ---------- local ----------
    def test_local_mode_and_its_limit(self):
        self.publish(*[self.codex(n, tier="T4") for n in (1, 2, 3)], pack="p1", args=["--where", "local"])
        out = self.run_d("--once", "--allow-local", "--max-local", "1")
        self.assertIn("本机已在跑 1 个", out)
        self.assertEqual(set(self.states().values()), {("delivered", "")})
        self.assertFalse(any("--cloud" in c["argv"] for c in self.calls()))
        self.assertTrue(all("model_reasoning_effort=high" in c["argv"] for c in self.calls()))

    def test_mode_can_change_on_rework_and_defaults_to_the_playbook(self):
        self.write(self.hq, ".hq/PLAYBOOK.md", "```yaml\nfederated:\n  dispatch_where: local\n```\n")
        self.assertEqual(self.publish(self.codex(1), pack="p1")["where"], "local")
        self.assertEqual(self.publish(self.codex(2), pack="p2", args=["--where", "cloud"])["where"], "auto")
        self.mode("noeffort")
        self.run_d("--once", "--task", "p2-s2", rc=1)
        note = self.write(self.tmp, "n.md", "改到本机做")
        self.assertEqual(self.coord("rework", "--id", "p2-s2", "--note-file", note)["where"], "auto")
        self.run_d("--once", "--task", "p2-s2", rc=1)
        self.assertEqual(self.coord("rework", "--id", "p2-s2", "--note-file", note, "--where", "local")["where"], "local")
        self.assertEqual(self.state("p2-s2")["where"], "local")

    def rework(self, sid, *args):
        return self.coord("rework", "--id", sid, "--note-file", self.write(self.tmp, "n.md", "再改一下"), *args)

    def test_local_rework_keeps_earlier_work_and_directories(self):
        self.publish(self.codex(1), pack="p1", where="local")
        self.run_d("--once", "--allow-local")
        first = self.git("ls-remote", self.origin, "refs/heads/hq/p1-s1").split()[0]
        self.rework("p1-s1")
        self.run_d("--once", "--allow-local")
        self.assertEqual(self.states()["p1-s1"], ("delivered", ""))
        self.assertEqual(self.git("ls-remote", self.origin, "refs/heads/hq/p1-s1").split()[0], first)
        second = self.git("ls-remote", self.origin, "refs/heads/hq/p1-s1.a2").split()[0]
        self.git("merge-base", "--is-ancestor", first, second)
        self.assertNotEqual(first, second)
        for d in ("p1-s1", "p1-s1-a2c1"):
            self.assertTrue(os.path.isdir(os.path.join(self.hq, ".hq/worktrees", d)))

    def record_only(self, sid, base):
        """云端执行端写不了协同分支时，把记录放进 hq/<会话ID> 上的空提交。"""
        msg = "chore: 任务记录\n\nHQ-Dispatch-Record: {}"
        c = self.git("commit-tree", base + "^{tree}", "-p", base, "-m", msg)
        self.git("push", "-q", "origin", "%s:refs/heads/hq/%s" % (c, sid))
        return c

    def test_local_after_cloud_left_only_records(self):
        self.publish(self.codex(1), pack="p1")
        self.mode("noeffort")
        self.run_d("--once", rc=1)
        rec = self.record_only("p1-s1", self.base)
        self.rework("p1-s1", "--where", "local")
        self.run_d("--once", "--allow-local")
        self.assertEqual(self.states()["p1-s1"], ("delivered", ""))
        self.git("fetch", "-q", "origin", "hq/p1-s1")
        self.git("merge-base", "--is-ancestor", rec, "FETCH_HEAD")

    def test_work_that_cannot_be_pushed_is_reported_and_stops_nothing(self):
        self.publish(self.codex(1), self.codex(2), pack="p1", where="local")
        self.write(self.hq, "other.txt", "x")
        self.git("add", "other.txt")
        self.git("commit", "-qm", "别人的提交")
        self.git("push", "-q", "origin", "HEAD:refs/heads/hq/p1-s1")
        self.git("reset", "-q", "--hard", self.base)
        out = self.run_d("--once", "--allow-local", "--max-local", "1", rc=1)
        self.assertIn("推不上", out)
        self.assertEqual(self.states(), {"p1-s1": ("failed", "local_refused"), "p1-s2": ("delivered", "")})
        self.assertEqual(len(self.calls()), 1)               # 开工前就知道推不上去，不白跑

    def test_push_refused_by_the_remote(self):
        self.publish(self.codex(1), self.codex(2), pack="p1", where="local")
        hook = self.write(self.origin, "hooks/update", "#!/bin/sh\n[ \"$1\" != refs/heads/hq/p1-s1 ]\n")
        os.chmod(hook, 0o755)
        out = self.run_d("--once", "--allow-local", rc=1)
        self.assertEqual(out.count("推不上 hq/p1-s1"), 5)
        self.assertEqual({k: v[0] for k, v in self.states().items()}, {"p1-s1": "failed", "p1-s2": "delivered"})

    def test_records_on_the_task_branch_while_the_code_is_elsewhere(self):
        """第 1 次只在 hq/<id> 留下登记记录，第 2 次把代码交在平台自己的分支，第 3 次改到本机：起点要两边都有。"""
        self.publish(self.codex(1), pack="p1", where="local")
        self.run_d("--once", "--allow-local")
        self.git("fetch", "-q", "origin", "hq/p1-s1")
        work, rec = self.git("rev-parse", "FETCH_HEAD"), self.record_only("p1-s1x", self.base)
        d = dispatch.Dispatcher.__new__(dispatch.Dispatcher)
        d.ctx = coord.Ctx(coord.parser().parse_args(["status", "--repo", self.hq]))
        d.co = d.ctx.co
        got = d.local_start({"id": "p1-s1x", "start_from": work, "start_branch": "hq/p1-s1", "target": "main"})
        self.git("merge-base", "--is-ancestor", rec, got)
        self.git("merge-base", "--is-ancestor", work, got)
        self.assertEqual(self.git("diff", work, got), "")

    def test_restart_stops_the_worker_of_a_closed_attempt(self):
        """派发器退出时任务还在本机跑；返工或取消后再启动，先停掉旧的，再派新的。"""
        self.publish(self.codex(1), self.codex(2), pack="p1", where="local")
        self.mode("slow")
        p = subprocess.Popen(self.cmd("--watch", "--allow-local"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.until(lambda: len(self.calls()) == 2, "两个本机任务开跑", 40)
        self.until(lambda: {v[0] for v in self.states().values()} == {"started"}, "开工标记")
        p.terminate()
        p.wait(20)
        old = [c["pid"] for c in self.calls()]
        self.assertTrue(all(map(self.alive, old)))
        self.mode("ok")
        self.rework("p1-s1")
        self.coord("cancel", "--id", "p1-s2", "--reason", "不做了")
        out = self.run_d("--once", "--allow-local")
        self.assertEqual(out.count("停掉上次留下的本机任务"), 2)
        self.assertFalse(any(map(self.alive, old)))
        self.assertEqual({k: v[0] for k, v in self.states().items()}, {"p1-s1": "delivered", "p1-s2": "cancelled"})

    def test_watch_starts_a_waiting_task_when_the_machine_has_room_again(self):
        """远端没有变化时，等资源的任务也要重新看。"""
        self.publish(self.codex(1), pack="p1", where="local")
        code = ("import sys;sys.path.insert(0,%r);import dispatch as d;n=[]\n"
                "def slots(self):\n n.append(1)\n return (1 if len(n)>3 else 0,'内存紧张')\n"
                "d.Dispatcher.local_slots=slots\n"
                "sys.exit(d.main(['--repo',%r,'--interval','0.1','--watch','--limit','1','--allow-local']))" % (SCRIPTS, self.hq))
        r = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=40)
        self.assertEqual((r.returncode, self.states()["p1-s1"][0]), (0, "delivered"), r.stdout + r.stderr)

    def test_worker_that_cannot_be_stopped_holds_its_task_back(self):
        d = dispatch.Dispatcher.__new__(dispatch.Dispatcher)
        for st, over in (({"state": "running"}, False), ({"state": "failed", "stop": {"survivors_n": 1}}, False),
                         ({"state": "failed", "stop": {"survivors_n": 0}}, True), ({"state": "done", "stop": None}, True)):
            d.worker = lambda *a, st=st: (0, json.dumps(st), "")
            self.assertEqual(d.stop_worker({"id": "x", "phase": "launched"}), over, st)

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def test_effort_variable_does_not_override_the_task(self):
        self.publish(self.codex(1), self.codex(2, must_local="x"), pack="p1")
        self.run_d("--once", "--allow-local", env={"CLAUDE_CODE_EFFORT_LEVEL": "max"})
        self.assertEqual([c["level"] for c in self.calls()], [None, None])

    def test_interrupted_claim_is_not_continued_in_another_mode(self):
        self.publish(self.codex(1), pack="p1")
        code = ("import sys,os;sys.path.insert(0,%r);import dispatch as d;d.Dispatcher.launch=lambda *_:os._exit(9);"
                "d.main(['--repo',%r,'--interval','0.1'])" % (SCRIPTS, self.hq))
        subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL, capture_output=True)
        self.assertEqual(self.states()["p1-s1"][0], "claimed")
        self.run_d("--once", "--where", "local", "--allow-local", rc=1)
        self.assertEqual((self.states()["p1-s1"], self.calls()), (("failed", "interrupted"), []))

    # ---------- 拒绝 ----------
    def test_refused_unless_model_and_depth_are_exact(self):
        cases = [({"model": "k3.1-pro", "platform": "kimi", "effort": "high"}, "Kimi"), ({"model": "x-1", "platform": "cursor", "effort": "high"}, "Cursor"),
                 ({"model": "a/b", "platform": "opencode", "effort": "high"}, "OpenCode"), ({"model": "gemini-pro-orchestrator", "effort": ""}, "不能指定思考深度"),
                 ({"model": "deepseek-flash", "effort": "medium"}, "没有思考深度"), ({"model": "gpt-6.2-sol", "effort": "", "tier": ""}, "没有写思考深度"),
                 ({"model": "", "platform": "codex"}, "没有 model")]
        for where in ("auto", "local"):
            for kw, why in cases:
                self.publish(self.batch(1, **kw), pack="p1", rc=2, args=["--where", where])
                self.assertIn(why, self.err)
        self.publish(self.batch(1, model="deepseek-flash", effort="high"), pack="p1", rc=2, args=["--where", "cloud"])
        self.assertIn("没有云端", self.err)
        self.assertEqual(self.tip(), "")
        self.assertEqual(set(coord.MODELS) - set(coord.NO_DEPTH), set(dispatch.LOCAL_CLI))
        for p in coord.CLOUD:
            self.assertTrue(dispatch.backend(p).NAME == p)

    def test_claude_depths_follow_each_version(self):
        ok = [("opus", "xhigh"), ("claude-opus-5-6", "max"), ("opus-4-7", "xhigh"), ("sonnet-5", "xhigh"), ("haiku-5-5", "high"), ("claude-fable-5-2", "max"),
              ("claude-opus-4-6", "max"), ("sonnet-4-6", "high")]
        bad = [("claude-opus-4-6", "xhigh"), ("sonnet-4-6", "xhigh"), ("claude-haiku-4-5", "high"), ("claude-sonnet-4-5", "max"), ("claude-opus-4-1", "low")]
        self.assertEqual([x for x in ok if coord.model_error("claude", *x)], [])
        self.assertEqual([x for x in bad if not coord.model_error("claude", *x)], [])

    def test_plan_fields_are_checked(self):
        for kw, why in (({"must_locl": "x"}, "must_locl"), ({"local": True}, "must_local"), ):
            self.publish(self.batch(1, **kw), pack="p1", rc=2)
            self.assertIn(why, self.err)
        self.publish(self.batch(1, must_local=True), pack="p1", rc=2)
        self.publish(self.batch(1), pack="p1", rc=2, where="mars")
        self.publish(self.batch(1), pack="p1", rc=2, wher="auto")
        self.publish(self.batch(1, must_local="密钥 ghp_" + "a" * 36), pack="p1", rc=2)
        self.assertEqual(self.tip(), "")
        table = os.path.join(self.tmp, "locks.json")
        subprocess.run([sys.executable, LOCKS, "init", "--file", table], check=True, capture_output=True)
        plan = self.plan(self.batch(1, must_locl="x"), self.batch(2, must_local="要用  模拟器"), repo=self.hq, repo_=1)
        r = subprocess.run([sys.executable, LOCKS, "check-plan", "--file", table, "--plan", plan], capture_output=True, text=True)
        out = json.loads(r.stdout)
        self.assertEqual((r.returncode, len(out["warnings"]), out["batches"][1]["must_local"]), (0, 2, "要用 模拟器"))
        r = subprocess.run([sys.executable, LOCKS, "render-prompt", "--file", table, "--plan", self.plan(self.batch(2, must_local="要用模拟器")),
                            "--repo", "a/b", "--base-sha", self.base, "--markdown"], capture_output=True, text=True)
        self.assertIn("必须在本机执行：要用模拟器", r.stdout)
        self.assertIn("只能在派发方指定的那台电脑上做（要用模拟器）", r.stdout)

    # ---------- 本机执行的权限 ----------
    def authorize(self, *args):
        pid, fd = pty.fork()
        if pid == 0:
            os.execv(sys.executable, self.cmd("--authorize", *args))
        buf = b""
        while "允许：".encode() not in buf.split("输入 yes".encode())[-1] and select.select([fd], [], [], 20)[0]:
            buf += os.read(fd, 4096)
        os.write(fd, b"yes\n")
        try:
            while True:
                x = os.read(fd, 4096)
                if not x:
                    break
                buf += x
        except OSError:
            pass
        os.close(fd)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 0, buf.decode())
        return buf.decode()

    def test_standing_permission_is_given_and_taken_back_at_a_terminal(self):
        self.publish(self.codex(1), self.codex(2), pack="p1", where="local")
        self.assertIn("终端里确认", self.run_d("--authorize", "--allow-local", rc=2))
        self.assertIn("还没有允许", self.run_d("--once"))
        self.assertIn("在这台电脑上", self.authorize("--allow-local"))
        self.run_d("--once", "--task", "p1-s1")
        self.assertEqual(self.states()["p1-s1"][0], "delivered")
        self.assertIn("不允许", self.authorize())
        self.assertIn("还没有允许", self.run_d("--once"))
        self.assertEqual(self.states()["p1-s2"][0], "published")


if __name__ == "__main__":
    unittest.main()
