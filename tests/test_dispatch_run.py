"""派发器：认领、启动、确认开工、并发上限、失败分类、恢复、停止、授权、本机通道。平台 CLI 是假的。"""
import ast
import json
import os
import pty
import select
import signal
import subprocess
import sys
import threading
import time
import unittest

from dispatch_helper import BRANCH, FAKE_BIN, SCRIPTS, DispatchBase, coord, cx, load

dispatch = load("hq_dispatch_under_test", "dispatch.py")
DISPATCH = os.path.join(SCRIPTS, "dispatch.py")


class RunBase(DispatchBase):
    def setUp(self):
        super().setUp()
        self.fake = os.path.join(self.tmp, "fake")
        os.makedirs(self.fake)
        self.mode("ok")
        os.environ.update(HQ_AGY_BIN=os.path.join(FAKE_BIN, "agy"), FAKE_AGY_DIR=self.fake, FAKE_ORIGIN=self.origin,
                          HQ_AGY_SETTINGS=os.path.join(self.tmp, "none.json"), HQ_AGY_SETTLE_S="0.4")
        self.allow(self.hq)

    def mode(self, text):
        with open(os.path.join(self.fake, "mode"), "w") as fh:
            fh.write(text)

    def allow(self, repo, home=None):
        h = dispatch.Home(dispatch.hq.repo_identity(self.origin), BRANCH)
        h.write("auth.json", {"repo": h.repo, "branch": h.branch, "at": "x"})
        return h

    def cmd(self, *args, repo=None):
        return [sys.executable, DISPATCH, "--repo", repo or self.hq, "--interval", "0.1"] + ([] if "--hold" in args else ["--detach"]) + [x for x in args if x != "--hold"]

    def run_d(self, *args, repo=None, rc=0, env=None, timeout=60):
        r = subprocess.run(self.cmd(*args, repo=repo), capture_output=True, text=True, env=dict(os.environ, **(env or {})), timeout=timeout,
                           stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def calls(self):
        try:
            with open(os.path.join(self.fake, "calls.jsonl")) as fh:
                return [json.loads(x) for x in fh]
        except OSError:
            return []

    def until(self, fn, what, sec=20):
        end = time.time() + sec
        while time.time() < end:
            if fn():
                return
            time.sleep(0.1)
        self.fail("等不到：" + what)

    def states(self):
        return {t["id"]: (t["state"], t["code"]) for t in self.coord("status", "--all")["tasks"]}


class Cloud(RunBase):
    def test_end_to_end(self):
        self.publish(self.batch(1), self.batch(2, model="gemini-helium", effort="medium"), pack="p1")
        out = self.run_d("--once", env={"FAKE_CLOUD_WORK": "1"})
        self.assertIn("已开工 p1-s1", out)
        c = {x["sid"]: x for x in self.calls()}
        self.assertEqual(len(self.calls()), 2)
        argv = c["p1-s2"]["argv"]
        self.assertEqual(argv[0], "--remote-agent")
        self.assertEqual((argv[argv.index("--model") + 1], argv[argv.index("--effort") + 1]), ("gemini-helium", "medium"))
        self.assertEqual(argv[argv.index("--mode") + 1], "accept-edits")              # 云端改文件不逐个弹授权
        self.assertEqual((c["p1-s1"]["tty"], c["p1-s1"]["cols"], c["p1-s1"]["answers"]), (True, 160, {"[6n": "[1;1R", "[c": "[?62;c"}))
        self.assertNotIn("\n", c["p1-s2"]["prompt"])
        self.assertFalse(os.path.exists(os.path.join(self.fake, "cancelled")))       # 从不发 Ctrl-C
        for x in self.calls():
            self.assertRaises(ProcessLookupError, os.kill, x["pid"], 0)               # 本地进程已断开
        self.until(lambda: set(self.states().values()) == {("delivered", "")}, "云端交付")
        s = self.coord("sync")
        self.assertEqual([r["gate"]["ok"] for r in s["review"]], [True, True])
        self.assertEqual(sorted(r["result"]["done"] for r in s["review"]), [["T-1"], ["T-2"]])
        self.run_d("--once")
        self.assertEqual(len(self.calls()), 2)

    def test_local_process_stays_connected_until_delivery(self):
        self.publish(self.batch(1), pack="p1")
        out = self.run_d("--once", "--hold", env={"FAKE_CLOUD_WORK": "1"})
        self.assertLess(out.index("已开工 p1-s1"), out.index("p1-s1 已交付，断开本地进程"))
        self.assertRaises(ProcessLookupError, os.kill, self.calls()[0]["pid"], 0)
        self.publish(self.batch(2), pack="p2")                                 # 没人交付：连着，--stop 后放手，云端不受影响
        d = subprocess.Popen(self.cmd("--watch", "--hold"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: (d.poll() is None and d.kill(), d.wait()))
        self.until(lambda: self.states()["p2-s2"] == ("started", ""), "开工")
        time.sleep(0.5)
        os.kill(self.calls()[1]["pid"], 0)
        self.run_d("--stop")
        self.assertEqual(d.wait(20), 0)
        self.assertRaises(ProcessLookupError, os.kill, self.calls()[1]["pid"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.fake, "cancelled")))
        self.assertEqual(self.states()["p2-s2"], ("started", ""))

    def test_once_with_held_tasks_is_one_round_and_ends_without_network(self):
        self.publish(self.batch(1), self.batch(2), pack="p1")
        out = self.run_d("--once", "--hold", "--max", "1", env={"FAKE_CLOUD_WORK": "1"})
        self.assertIn("p1-s1 已交付，断开本地进程", out)
        self.assertEqual((len(self.calls()), self.states()["p1-s2"][0]), (1, "published"))
        code = "import sys; sys.path.insert(0, sys.argv.pop(1)); import dispatch; dispatch.HOLD_MAX_MIN = 0.1; sys.exit(dispatch.main())"
        cmd = self.cmd("--once", "--hold")                                     # 开工后断网：到时间照样放手退出，不会一直等
        log = os.path.join(self.tmp, "once.log")

        def said():
            with open(log, encoding="utf-8") as fh:
                return fh.read()
        with open(log, "w") as fh:
            d = subprocess.Popen([cmd[0], "-c", code, os.path.dirname(cmd[1])] + cmd[2:], stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: (d.poll() is None and d.kill(), d.wait()))
        self.until(lambda: "已开工 p1-s2" in said(), "派发器自己看到开工")      # 只看远端不够：派发器没看到就断网，它会一直等网络
        os.rename(self.origin, self.origin + ".off")
        try:
            d.wait(60)
        finally:
            os.rename(self.origin + ".off", self.origin)
        out = said()
        self.assertIn("还没交付，断开本地进程", out)
        self.assertRaises(ProcessLookupError, os.kill, self.calls()[1]["pid"], 0)

    def test_once_stops_claiming_even_when_start_and_result_arrive_together(self):
        self.publish(self.batch(1), self.batch(2), pack="p1")
        self.run_d("--once", "--max", "1", "--interval", "6", env={"FAKE_CLOUD_WORK": "1"})
        self.assertEqual((len(self.calls()), self.states()["p1-s2"][0]), (1, "published"))

    def test_closing_the_terminal_ends_cleanly(self):
        """A real terminal that goes away: output fails with EIO, the bookkeeping must still be finished."""
        self.publish(self.batch(1), self.batch(2), pack="p1")
        self.mode("ok p1-s2=lost")
        pid, fd = pty.fork()
        if pid == 0:
            cmd = self.cmd("--watch", "--hold")
            os.execv(cmd[0], cmd)
        threading.Thread(target=self.drain, args=(fd,), daemon=True).start()
        self.until(lambda: [self.states()[x][0] for x in ("p1-s1", "p1-s2")] == ["started", "launched"], "一个开工，一个还在等")
        time.sleep(1)
        self.closing = True
        time.sleep(0.5)
        os.close(fd)
        for _ in range(200):
            got, status = os.waitpid(pid, os.WNOHANG)
            if got:
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            self.fail("没有退出")
        self.assertEqual(os.waitstatus_to_exitcode(status), 1)                  # 有一个启动不明
        self.assertEqual(self.states(), {"p1-s1": ("started", ""), "p1-s2": ("dispatch_unknown", "interrupted")})
        for c in self.calls():
            self.assertRaises(ProcessLookupError, os.kill, c["pid"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.fake, "cancelled")))

    closing = False

    def drain(self, fd):
        while not self.closing:
            try:
                if select.select([fd], [], [], 0.1)[0]:
                    os.read(fd, 65536)
            except (OSError, ValueError):
                return

    def test_failures_are_told_apart_and_nothing_is_retried(self):
        for i, (mode, state, code) in enumerate((("trust", "published", ""), ("login", "published", ""),       # 发送前就看得出来的：不认领
                                                 ("quota", "failed", "quota"), ("busy", "failed", "busy"), ("noproject", "published", ""),
                                                 ("crash", "failed", "cli_failed"))):
            n = i + 1
            self.publish(self.batch(n), pack="p%d" % n)
            self.mode(mode)
            self.run_d("--once", "--pack", "p%d" % n, rc=1)
            self.assertEqual(self.states()["p%d-s%d" % (n, n)], (state, code), mode)
            if state == "published":
                self.coord("cancel", "--id", "p%d-s%d" % (n, n), "--reason", "测完了")
        k = len(self.calls())
        self.run_d("--once")
        self.assertEqual(len(self.calls()), k)
        logs = subprocess.run("cat %s/dispatch/*/logs/*" % self.home, shell=True, capture_output=True, text=True).stdout
        self.assertIn("individual", logs)
        self.assertNotIn("a" * 36, logs)
        self.mode("ok")
        self.run_d("--once", "--retry", "p3-s3")
        v = self.state("p3-s3")
        self.assertEqual((v["state"], v["attempt"], v["claim"]), ("started", 1, 2))

    def test_unknown_when_a_session_may_exist(self):
        self.publish(self.batch(1), self.batch(2), pack="p1")
        self.mode("p1-s1=lost p1-s2=quota-late")
        self.run_d("--once", "--start-timeout", "0.1", rc=1)
        self.assertEqual(self.states(), {"p1-s1": ("dispatch_unknown", "start_timeout"), "p1-s2": ("dispatch_unknown", "quota")})
        self.run_d("--once")
        self.assertEqual(len(self.calls()), 2)

    def test_caps_count_everything_on_the_branch(self):
        self.publish(*[self.batch(n) for n in (1, 2, 3, 4)], pack="p1")
        out = self.run_d("--once", "--max", "3", "--max-platform", "antigravity=2")
        self.assertIn("平台上限 2", out)
        self.assertEqual(len(self.calls()), 2)
        self.assertIn("总上限 2", self.run_d("--once", "--max", "2"))
        self.run_d("--once")                               # 默认总上限 3
        self.assertEqual(len(self.calls()), 3)

    def test_no_cloud_channel_never_falls_back_to_this_machine(self):
        self.publish(self.batch(1, model="deepseek-flash", effort="high"), pack="p1", rc=2)
        self.assertIn("DeepSeek 没有云端", self.err)
        self.publish(self.batch(1, model="deepseek-flash", effort="high"), self.batch(2), pack="p1", args=["--where", "local"])
        self.assertIn("no_cloud_channel", self.run_d("--once", "--allow-local", "--where", "auto", rc=1))
        self.assertEqual(self.states(), {"p1-s1": ("published", ""), "p1-s2": ("started", "")})
        self.assertFalse(os.path.exists(os.path.join(self.hq, ".hq", "workers")))

    def test_filters_and_dry_run(self):
        self.publish(self.batch(1, model="deepseek-flash", effort="high"), self.batch(2), self.batch(3), pack="p1", where="local")
        self.assertIn("在本机用 cli-worker.sh 执行。现在不行：要在本机执行", self.run_d("--dry-run"))
        out = self.run_d("--dry-run", "--where", "cloud")
        self.assertIn("no_cloud_channel", out)
        self.assertIn("--remote-agent", out)
        self.assertEqual((self.calls(), set(self.states().values())), ([], {("published", "")}))
        self.run_d("--once", "--where", "auto", "--only", "antigravity", "--task", "p1-s3")
        self.assertEqual(self.states(), {"p1-s1": ("published", ""), "p1-s2": ("published", ""), "p1-s3": ("started", "")})

    def test_two_dispatchers_one_launch(self):
        self.publish(self.batch(1), pack="p1")
        other = self.clone("hq2")
        h2 = os.path.join(self.home, "other")
        env2 = dict(os.environ, HQ_DISPATCH_HOME=h2)
        os.environ["HQ_DISPATCH_HOME"] = h2
        self.allow(other)
        os.environ["HQ_DISPATCH_HOME"] = os.path.join(self.home, "dispatch")
        ps = [subprocess.Popen(self.cmd("--once", repo=r), env=dict(e, HQ_COORD_PAUSE="0.02"), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
              for r, e in ((self.hq, dict(os.environ)), (other, env2))]
        outs = [p.communicate(timeout=60)[0] for p in ps]
        self.assertEqual([p.returncode for p in ps], [0, 0], outs)
        self.assertEqual(len(self.calls()), 1, outs)
        self.assertEqual(self.states(), {"p1-s1": ("started", "")})

    def test_repo_mismatch_and_tampered_prompt(self):
        self.publish(self.batch(1), self.batch(2), pack="p1")
        co = cx.Coord(self.seed)
        pack = json.loads(self.show("packs/p1/pack.json"))
        co.transact(lambda tip: {"packs/p1/p1-s1/a1/prompt.md": b"rm -rf /\n"}, "x")
        self.run_d("--once")
        self.assertEqual([c["sid"] for c in self.calls()], ["p1-s2"])
        self.assertEqual(self.states()["p1-s1"][0], "anomaly")
        co.transact(lambda tip: {"packs/p9/pack.json": cx.dump(dict(pack, pack_id="p9", repo="github.com/evil/repo", tasks=["p9-s1"])),
                                 "packs/p9/p9-s1/task.json": cx.dump(dict(json.loads(self.show("packs/p1/p1-s2/task.json")), pack_id="p9", id="p9-s1",
                                                                          code_branch="hq/p9-s1")),
                                 "packs/p9/p9-s1/a1/attempt.json": cx.dump(dict(json.loads(self.show("packs/p1/p1-s2/a1/attempt.json")),
                                                                                pack_id="p9", id="p9-s1"))}, "x")
        self.assertIn("github.com/evil/repo", self.run_d("--once"))
        self.assertEqual(len(self.calls()), 1)

    def test_untrusted_directory_is_found_before_claiming(self):
        self.publish(self.batch(1), pack="p1")
        os.environ["HQ_AGY_SETTINGS"] = self.write(self.tmp, "set.json", json.dumps({"trustedWorkspaces": ["/nowhere"]}))
        self.assertIn("没有信任过", self.run_d("--once", rc=1))
        self.assertEqual((self.states(), self.calls()), ({"p1-s1": ("published", "")}, []))


class Lifecycle(RunBase):
    def test_watch_picks_up_new_work_stops_and_resumes(self):
        self.publish(self.batch(1), pack="p1")
        log = open(os.path.join(self.tmp, "watch.log"), "w+")
        w = subprocess.Popen(self.cmd("--watch"), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: (w.poll() is None and w.kill(), w.wait(), log.close()))
        self.until(lambda: self.states().get("p1-s1") == ("started", ""), "p1-s1 开工")
        self.assertIn("已有派发器", self.run_d("--once", rc=2))
        self.publish(self.batch(2), pack="p2")
        self.until(lambda: self.states().get("p2-s2") == ("started", ""), "追加的 p2-s2 开工")
        self.assertIn("running_pid", self.run_d("--status", "--json"))
        out = self.run_d("--stop")
        self.assertIn("p1-s1", out)
        self.assertEqual(w.wait(20), 0)
        self.publish(self.batch(3), pack="p3")
        self.run_d("--once", rc=2)
        self.assertTrue(self.coord("status")["paused"])
        self.run_d("--resume")
        self.run_d("--once")
        self.assertEqual(self.states()["p3-s3"], ("started", ""))

    def test_stop_without_network_still_stops_here(self):
        self.publish(self.batch(1), pack="p1")
        os.rename(self.origin, self.origin + ".off")
        self.assertIn("没有写成功", self.run_d("--stop", rc=3))
        self.run_d("--status", rc=3)
        os.rename(self.origin + ".off", self.origin)
        self.run_d("--once", rc=2)
        self.assertEqual(self.calls(), [])

    def test_watch_backs_off_and_recovers_from_a_dead_line(self):
        self.publish(self.batch(1), pack="p1")
        os.rename(self.origin, self.origin + ".off")
        self.run_d("--once", rc=3)
        log = os.path.join(self.tmp, "w.log")
        fh = open(log, "w+")
        w = subprocess.Popen(self.cmd("--watch"), stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        self.addCleanup(lambda: (w.poll() is None and w.kill(), w.wait(), fh.close()))
        self.until(lambda: subprocess.run(["grep", "-c", "秒后再试", log], capture_output=True).stdout.strip() not in (b"0", b"1"), "退避")
        self.assertEqual(self.calls(), [])
        os.rename(self.origin + ".off", self.origin)
        self.until(lambda: self.states().get("p1-s1") == ("started", ""), "恢复后派发")
        w.send_signal(signal.SIGTERM)
        self.assertEqual(w.wait(20), 0)

    def test_crash_while_launching_is_unknown_not_relaunched(self):
        self.publish(self.batch(1), pack="p1")
        self.mode("lost")
        d = subprocess.Popen(self.cmd("--once"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
        self.until(lambda: self.states().get("p1-s1") == ("launched", "") and self.calls(), "已启动")
        d.kill()
        d.wait()
        self.run_d("--once", rc=1)                         # 有要人看的，退出码不是 0
        self.assertEqual((self.states(), len(self.calls())), ({"p1-s1": ("dispatch_unknown", "interrupted")}, 1))
        os.kill(self.calls()[0]["pid"], signal.SIGKILL) if self.alive(self.calls()[0]["pid"]) else None

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def test_crash_after_claim_before_launch_continues(self):
        self.publish(self.batch(1), pack="p1")
        code = ("import sys,os;sys.path.insert(0,%r);import dispatch as d;d.Dispatcher.launch=lambda *_:os._exit(9);"
                "d.main(['--repo',%r,'--interval','0.1'])" % (SCRIPTS, self.hq))
        r = subprocess.run([sys.executable, "-c", code], stdin=subprocess.DEVNULL, capture_output=True)
        self.assertEqual((r.returncode, self.states()["p1-s1"][0]), (9, "claimed"))
        self.assertIn("继续启动", self.run_d("--once"))
        self.assertEqual((self.states()["p1-s1"][0], len(self.calls())), ("started", 1))

    def test_first_use_needs_a_person_at_a_terminal(self):
        self.publish(self.batch(1), pack="p1")
        os.environ["HQ_DISPATCH_HOME"] = os.path.join(self.home, "fresh")
        self.assertIn("终端里确认", self.run_d("--once", rc=2))
        self.run_d("--dry-run")
        for answer, rc in ((b"no\n", 2), (b"yes\n", 0)):
            pid, fd = pty.fork()
            if pid == 0:
                os.execv(sys.executable, self.cmd("--authorize"))
            buf = b""
            while "允许：".encode() not in buf and select.select([fd], [], [], 20)[0]:
                buf += os.read(fd, 4096)
            os.write(fd, answer)
            try:
                while os.read(fd, 4096):
                    pass
            except OSError:
                pass
            self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), rc, buf.decode())
            os.close(fd)
        self.run_d("--once")
        self.assertEqual(len(self.calls()), 1)

    def test_must_be_local_whatever_the_mode_says(self):
        out = self.publish(self.batch(1, model="gpt-5.5", effort="medium", must_local="要用这台电脑的模拟器"), pack="p1", args=["--where", "cloud"])
        self.assertEqual((out["where"], out["tasks"][0]["where"]), ("auto", "local"))
        self.assertIn("要用这台电脑的模拟器", self.show("packs/p1/p1-s1/a1/prompt.md"))
        self.assertIn("本机（必须：要用这台电脑的模拟器）", self.coord("status", text=True))
        self.assertIn("--allow-local", self.run_d("--once", "--where", "cloud"))
        self.assertEqual(self.states(), {"p1-s1": ("published", "")})
        bin_ = os.path.join(self.tmp, "bin")
        self.write(self.tmp, "bin/codex", "#!/bin/sh\ncat >/dev/null\necho 'n = 1' > src/m1/local.py\necho '{}'\n")
        os.chmod(os.path.join(bin_, "codex"), 0o755)
        env = {"PATH": bin_ + os.pathsep + os.environ["PATH"], "HQ_FAKE_MEM_AVAIL_MB": "100", "HQ_FAKE_MEM_TOTAL_MB": "16000", "HQ_FAKE_LOAD1": "0"}
        self.assertIn("资源不够", self.run_d("--once", "--allow-local", env=env))
        env.update(HQ_FAKE_MEM_AVAIL_MB="12000", HQ_FAKE_MEM_PRESSURE="1", HQ_FAKE_DISK_FREE_MB="90000")
        self.run_d("--once", "--allow-local", env=env)
        self.assertEqual(self.states(), {"p1-s1": ("delivered", "")})
        r = self.coord("sync")["review"][0]
        self.assertEqual((r["gate"]["ok"], r["gate"]["files"]), (True, ["src/m1/local.py"]))


class WorkerCommitsItself(RunBase):
    """本机 CLI 自己 git commit 后，cli-worker 的代提交报 no_changes：核对写界后照常交付，不再误记 aborted。"""

    def run_codex(self, script, rc=0, **env):
        self.publish(self.batch(1, model="gpt-5.5", effort="medium", must_local="只有这台电脑能跑"), pack="p1")
        self.write(self.tmp, "bin/codex", "#!/bin/sh\ncat >/dev/null\n%s\necho '{}'\n" % script)
        os.chmod(os.path.join(self.tmp, "bin", "codex"), 0o755)
        out = self.run_d("--once", "--allow-local", rc=rc, env=dict(
            {"PATH": os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"], "HQ_FAKE_MEM_AVAIL_MB": "12000", "HQ_FAKE_MEM_TOTAL_MB": "16000",
             "HQ_FAKE_LOAD1": "0", "HQ_FAKE_MEM_PRESSURE": "1", "HQ_FAKE_DISK_FREE_MB": "90000"}, **env))
        return json.loads(self.show("packs/p1/p1-s1/a1/result.json")), out

    def pushed(self):
        return self.git("rev-parse", "--verify", "--quiet", "refs/heads/hq/p1-s1", cwd=self.origin, ok=False)

    def refused(self, script, *words, **env):
        rec, _ = self.run_codex(script, rc=1, **env)
        self.assertEqual((rec["status"], rec["reason"]), ("FAILED", "blocked"), rec)
        for w in words:
            self.assertIn(w, rec["note"])
        self.assertNotIn(self.git("log", "-1", "--format=%s", "hq/p1-s1"), ("", "base"))      # 提交还留在本机分支
        head = self.pushed()
        self.assertTrue(not head or self.git("diff", "--name-only", self.base, head, cwd=self.origin) == "", "越界的内容不该推上去")

    def test_checked_self_commits_are_delivered(self):
        rec, _ = self.run_codex("for i in 1 2; do echo n=$i > src/m1/new.py; git add -A; git commit -qm c$i; done")
        self.assertEqual(rec["status"], "DONE", rec)
        self.assertIn("worker 自提交 2 个提交，已核验写界", rec["risks"])
        self.assertEqual(self.states(), {"p1-s1": ("delivered", "")})
        self.assertEqual(self.pushed(), rec["candidate"])
        r = self.coord("sync")["review"][0]
        self.assertEqual((r["gate"]["ok"], r["gate"]["files"]), (True, ["src/m1/new.py"]))

    def test_leftovers_outside_the_scope_are_still_named(self):
        rec, _ = self.run_codex("echo n=1 > src/m1/new.py; git add -A; git commit -qm c; echo t > stray.txt")
        self.assertEqual(rec["status"], "DONE", rec)
        self.assertIn("已核验写界", rec["risks"])
        self.assertIn("stray.txt", rec["risks"])

    def test_out_of_scope_commit_is_blocked(self):
        self.refused("echo n=1 > src/m1/new.py; echo z > src/m2/a.py; git add -A; git commit -qm c", "src/m2/a.py", "写界")

    def test_out_of_scope_change_undone_by_a_later_commit_is_blocked(self):
        self.refused("echo z > extra.txt; git add -A; git commit -qm c1; git rm -q extra.txt; echo n=1 > src/m1/new.py; git add -A; git commit -qm c2",
                     "extra.txt")

    def test_secret_deleted_by_a_later_commit_is_blocked(self):
        self.refused("echo k > src/m1/.env; git add -fA; git commit -qm c1; git rm -q src/m1/.env; echo n=1 > src/m1/new.py; git add -A; git commit -qm c2",
                     "src/m1/.env", "密钥")

    def test_oversized_file_is_blocked(self):
        self.refused("head -c 300000 /dev/zero > src/m1/big.bin; git add -A; git commit -qm c", "src/m1/big.bin", "大小", HQ_COMMIT_MAX_MB="0.2")

    def test_moving_a_file_out_of_the_scope_is_blocked(self):
        self.refused("git mv src/m1/a.py moved.py; git commit -qm c", "moved.py")

    def test_nothing_done_is_still_aborted(self):
        rec, _ = self.run_codex(":", rc=1)
        self.assertEqual((rec["status"], rec["reason"]), ("FAILED", "aborted"))

    def again(self, first, second, rc=0):
        """Attempt 1 leaves its last change to the wrapper (that path is not checked); attempt 2 commits by itself."""
        self.write(self.seed, "src/m3/team.py", "t\n")
        self.run_codex(first)
        self.assertEqual(self.states(), {"p1-s1": ("delivered", "")})
        self.coord("sync")
        self.coord("rework", "--id", "p1-s1", "--note-file", self.write(self.hq, ".hq/in/n.md", "再改"))
        self.write(self.tmp, "bin/codex", "#!/bin/sh\ncat >/dev/null\n%s\necho '{}'\n" % second)
        self.run_d("--once", "--allow-local", rc=rc, env={
            "PATH": os.path.join(self.tmp, "bin") + os.pathsep + os.environ["PATH"], "HQ_FAKE_MEM_AVAIL_MB": "12000", "HQ_FAKE_MEM_TOTAL_MB": "16000",
            "HQ_FAKE_LOAD1": "0", "HQ_FAKE_MEM_PRESSURE": "1", "HQ_FAKE_DISK_FREE_MB": "90000"})
        return json.loads(self.show("packs/p1/p1-s1/a2/result.json"))

    MERGE = ("git -C %s add -A; git -C %s commit -qm team; git -C %s push -q origin HEAD:main; git fetch -q origin; git merge -q --no-edit origin/main; "
             "echo n=1 > src/m1/new.py")

    def test_rework_is_not_blamed_for_what_was_already_pushed(self):
        rec = self.again(self.MERGE % ((self.seed,) * 3), "echo n=2 > src/m1/new.py; git add -A; git commit -qm fix")
        self.assertEqual(rec["status"], "DONE", rec)
        self.assertIn("自提交 1 个提交", rec["risks"])

    def test_rework_may_undo_an_out_of_scope_file(self):
        def commit(*cmds):
            for c in cmds:
                subprocess.run(c, shell=True, cwd=self.seed, check=True)
            return self.git("rev-parse", "HEAD", cwd=self.seed)
        bad = commit("echo z > extra.txt; echo y > shared.txt; git add -A; git commit -qm c")      # 上次尝试已经推过的
        co = cx.Coord(self.seed)
        good = commit("git rm -q extra.txt; git checkout -q %s -- shared.txt; git commit -qm undo" % self.base)
        self.assertEqual(dispatch.self_commit_problems(co, bad, good, ["src/m1/**"], self.base), [])
        half = commit("git reset -q --hard %s; echo other > shared.txt; git commit -qam half" % bad)
        self.assertIn("shared.txt", dispatch.self_commit_problems(co, bad, half, ["src/m1/**"], self.base)[0])

    LEFT = "; echo n=1 > src/m1/new.py"                     # 留下没提交的改动，由代提交收走

    def test_own_commits_are_checked_when_the_wrapper_commits_the_rest(self):
        self.refused("echo z > extra.txt; git add -A; git commit -qm c1; git rm -q extra.txt; git commit -qm c2" + self.LEFT, "extra.txt", "写界")

    def test_secret_in_an_own_commit_is_found_when_the_wrapper_commits_the_rest(self):
        self.refused("echo k > src/m1/.env; git add -fA; git commit -qm c" + self.LEFT, "src/m1/.env", "密钥")

    def test_clean_own_commits_plus_leftovers_are_delivered(self):
        rec, _ = self.run_codex("echo n=0 > src/m1/b.py; git add -A; git commit -qm c" + self.LEFT)
        self.assertEqual(rec["status"], "DONE", rec)
        self.assertIn("worker 自提交 1 个提交，已核验写界", rec["risks"])

    def test_wrapper_commit_alone_is_delivered_as_before(self):
        rec, _ = self.run_codex(":" + self.LEFT)
        self.assertEqual((rec["status"], rec["risks"]), ("DONE", "none"), rec)

    def test_merging_the_target_is_not_out_of_scope(self):
        self.write(self.seed, "src/m3/team.py", "t\n")
        rec, _ = self.run_codex(self.MERGE % ((self.seed,) * 3) + "; git add -A; git commit -qm mine")
        self.assertEqual(rec["status"], "DONE", rec)

    def test_a_moved_local_ref_hides_nothing_when_the_target_is_gone(self):
        self.refused("echo k > src/m1/.env; echo z > extra.txt; git add -fA; git commit -qm c; git update-ref refs/remotes/origin/main HEAD; "
                     "git -C %s update-ref -d refs/heads/main" % self.origin, "src/m1/.env", "extra.txt")

    FORWARD = "git -C %s add -A; git -C %s commit -qm team; git -C %s push -q origin HEAD:main; git fetch -q origin; git merge -q --ff-only origin/main"

    def test_only_pulling_in_the_target_is_not_a_delivery(self):
        self.write(self.seed, "src/m3/team.py", "t\n")
        rec, _ = self.run_codex(self.FORWARD % ((self.seed,) * 3), rc=1)
        self.assertEqual((rec["status"], rec["reason"]), ("FAILED", "aborted"), rec)

    def test_pulling_in_the_target_is_not_counted_as_own_commits(self):
        self.write(self.seed, "src/m3/team.py", "t\n")
        rec, _ = self.run_codex(self.FORWARD % ((self.seed,) * 3) + self.LEFT)
        self.assertEqual((rec["status"], rec["risks"]), ("DONE", "none"), rec)

    def test_a_target_that_cannot_be_fetched_does_not_hold_the_dispatcher_forever(self):
        self.write(self.seed, "src/m3/team.py", "t\n")
        self.refused("echo n=1 > src/m1/new.py; git add -A; git commit -qm c; git -C %s add -A; git -C %s commit -qm team; git -C %s push -q origin HEAD:main; "
                     'touch "$(git rev-parse --git-common-dir)/refs/remotes/origin/main.lock"' % ((self.seed,) * 3), "取不到目标分支")

    def test_dropping_a_target_change_in_the_merge_is_blocked(self):
        self.write(self.seed, "src/m3/team.py", "t\n")
        rec, _ = self.run_codex(self.MERGE.replace("git merge -q --no-edit", "echo b > src/m1/b.py; git add -A; git commit -qm b; git merge -q --no-edit -s ours")
                                % ((self.seed,) * 3), rc=1)
        self.assertEqual((rec["status"], rec["reason"]), ("FAILED", "blocked"), rec)
        self.assertIn("src/m3/team.py", rec["note"])

    def test_rework_may_not_delete_what_others_merged(self):
        rec = self.again(self.MERGE % ((self.seed,) * 3), "git rm -q src/m3/team.py; git commit -qm bad", rc=1)
        self.assertEqual((rec["status"], rec["reason"]), ("FAILED", "blocked"), rec)
        self.assertIn("src/m3/team.py", rec["note"])

    def test_rewound_target_does_not_excuse_a_deletion(self):
        old = self.base
        self.write(self.seed, "src/m3/team.py", "t\n")
        for x in (("add", "-A"), ("commit", "-qm", "team"), ("push", "-q", "origin", "HEAD:main")):
            self.git(*x, cwd=self.seed)
        self.git("pull", "-q", "origin", "main")
        rec, _ = self.run_codex("git rm -q src/m3/team.py; git commit -qm bad; git -C %s push -qf origin %s:main" % (self.seed, old), rc=1)
        self.assertEqual((rec["status"], rec["reason"]), ("FAILED", "blocked"), rec)

    def test_file_name_that_is_not_utf8_is_reported_not_a_crash(self):
        # 直接写进索引、不在磁盘上建文件：macOS 的文件系统不允许这种文件名。第二个提交删掉它，工作区保持干净
        self.refused("B=$(echo z | git hash-object -w --stdin); printf '100644 %s\\tx\\377.txt\\0' \"$B\" | git update-index -z --index-info; "
                     "git commit -qm c; printf '0 %040d\\tx\\377.txt\\0' 0 | git update-index -z --index-info; git commit -qm d", "x\\xff.txt")

    def test_replaced_commit_does_not_hide_what_is_pushed(self):
        self.refused("echo k > src/m1/.env; git add -fA; git commit -qm bad; B=$(git rev-parse HEAD); git rm -q src/m1/.env; echo n > src/m1/n.py; "
                     "git add -A; git commit -qm good; C=$(git commit-tree HEAD^{tree} -p $B^ -m clean); git replace $B $C", "src/m1/.env")

    def test_rules_are_the_ones_of_cli_worker(self):
        """两份规则必须同口径：同一批路径，两边的判断逐个相同。"""
        with open(os.path.join(SCRIPTS, "cli-worker.sh"), encoding="utf-8") as fh:
            body = [x for x in fh.read().split("<<'PY'\n") if "\ndef secret_name(" in x][0].split("\nPY\n")[0]
        want = {"SECRET_EXACT", "SECRET_GLOB", "SECRET_OK", "SECRET_DIRS", "_SEG", "seg_ok", "pat_match", "pat_under", "owned", "secret_name"}
        tree = ast.parse(body)
        tree.body = [n for n in tree.body if getattr(n, "name", None) in want or isinstance(n, ast.Assign) and getattr(n.targets[0], "id", None) in want]
        cw = {}
        exec("import fnmatch, re", cw)
        exec(compile(tree, "cli-worker.sh", "exec"), cw)
        for k in ("SECRET_EXACT", "SECRET_GLOB", "SECRET_OK", "SECRET_DIRS"):
            self.assertEqual(getattr(dispatch, k), cw[k], k)
        paths = ["a", "a/b", "a/b/c.py", "src/[id]/x.ts", "src/i/x.ts", "ab/c", ".env", "x/.env.local", "x/.env.example", ".ssh/known", "k.PEM", "k.pub",
                 "id_rsa", "docs/a b.md", "中文/文件.md"]
        pats = ["a", "a/*", "a/**", "**/c.py", "src/[id]/**", "*.md", "**/*.md", "a?/c", "中文", "**"]
        for p in paths:
            self.assertEqual(dispatch.secret_name(p), cw["secret_name"](p), p)
            for o in pats:
                self.assertEqual(dispatch.owned([o], p), cw["owned"]([o], p, False), (o, p))


if __name__ == "__main__":
    unittest.main()
