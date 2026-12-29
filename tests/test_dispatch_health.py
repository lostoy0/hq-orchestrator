"""派出去的任务还活着没有：心跳、步数、疑似中断和卡住、派发器在线状态、两个会话不重复验收。状态都只从 git 上读，不靠派发器。"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import time

from dispatch_helper import BRANCH, coord, cx
from test_dispatch_run import RunBase, dispatch

UTC = datetime.timezone.utc


class Health(RunBase):
    def later(self, minutes, sid="p1-s1"):
        """任务在这么多分钟之后看起来怎样。"""
        ctx = coord.Ctx(coord.parser().parse_args(["status", "--repo", self.hq]))
        views = ctx.snap().views(datetime.datetime.now(UTC) + datetime.timedelta(minutes=minutes))
        return next(v for v in views if v["id"] == sid)

    def beats(self, repo, n, *args):
        for _ in range(n):
            self.call(cx, ["beat", "--timer", "--for", "0.0001", "--every", "0.0002", "--repo", repo, "--task", "p1/p1-s1/a1", "--claim", "0"] + list(args))

    def started(self, **kw):
        self.publish(self.batch(1, **kw), pack="p1")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        return repo

    # ---------- 心跳和步数 ----------
    def test_step_shows_and_holds_numbers_only(self):
        repo = self.started()
        self.tool(repo, "p1-s1", "beat", "--step", "2/4")
        rec = json.loads(self.show("packs/p1/p1-s1/a1/progress.json"))
        self.assertEqual((rec["step"], rec["steps"], rec["auto"]), (2, 4, 0))
        self.assertEqual({type(v) for k, v in rec.items() if k not in ("kind", "id", "at", "step_at")}, {int})
        self.assertIn("第 2/4 步", self.coord("status", text=True))
        self.assertTrue(self.coord("validate")["ok"])
        self.tool(repo, "p1-s1", "beat", "--step", "写好了", rc=2)

    def test_timer_keeps_the_step_and_ends_with_the_task(self):
        repo = self.started()
        self.tool(repo, "p1-s1", "beat", "--step", "3/4")
        at = json.loads(self.show("packs/p1/p1-s1/a1/progress.json"))["step_at"]
        self.beats(repo, 2)
        rec = json.loads(self.show("packs/p1/p1-s1/a1/progress.json"))
        self.assertEqual((rec["step"], rec["auto"], rec["step_at"]), (3, 2, at))
        self.tool(repo, "p1-s1", "fail", "--reason", "blocked", "--note", "x")
        before = self.tip()
        t0 = time.time()
        self.call(cx, ["beat", "--timer", "--every", "10", "--repo", repo, "--task", "p1/p1-s1/a1", "--claim", "0"])
        self.assertLess(time.time() - t0, 5)
        self.assertEqual(self.tip(), before)

    def test_background_beat_returns_at_once(self):
        repo = self.started()
        self.tool(repo, "p1-s1", "beat", "--step", "1/4", "--background", "--every", "0.002", "--for", "0.2")
        self.until(lambda: self.state("p1-s1")["beat_at"], "后台心跳")
        self.until(lambda: json.loads(self.show("packs/p1/p1-s1/a1/progress.json"))["auto"] >= 2, "第二次心跳")
        self.tool(repo, "p1-s1", "fail", "--reason", "blocked", "--note", "x")

    def test_only_the_session_that_started_may_report(self):
        self.publish(self.batch(1), self.batch(2), pack="p1")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        self.assertIn("other_session", self.tool(repo, "p1-s1", "beat", claim=3, rc=1))
        self.coord("cancel", "--id", "p1-s1", "--reason", "不要了")
        self.assertIn("closed", self.tool(repo, "p1-s1", "beat", rc=1))

    def test_prompt_tells_how_to_report(self):
        self.publish(self.batch(1), pack="p1")
        text = self.show("packs/p1/p1-s1/a1/prompt.md")
        self.assertIn("beat --branch %s --task p1/p1-s1/a1 --claim <认领号> --step 1/4 --background" % BRANCH, text)
        self.assertIn("--step 2/4", text)

    # ---------- 判断 ----------
    def test_silence_after_a_working_timer_is_suspicious(self):
        repo = self.started(est_min=100)
        self.beats(repo, 2)
        self.assertEqual(self.later(20)["suspect"], "")
        v = self.later(35)
        self.assertEqual((v["state"], v["suspect"], v["attention"]), ("started", "lost", "human"))       # 只是疑似，状态不变
        self.assertIn("平台上看", v["next"])

    def test_without_a_timer_the_limit_is_wider(self):
        self.started(est_min=100)
        self.assertEqual(self.later(90)["suspect"], "")
        self.assertEqual(self.later(110)["suspect"], "lost")

    def test_new_commits_count_as_life(self):
        repo = self.started(est_min=30)
        self.git("switch", "-q", "-c", "hq/p1-s1", cwd=repo)
        self.git("commit", "-q", "--allow-empty", "-m", "wip", cwd=repo)
        self.git("push", "-q", "origin", "HEAD:hq/p1-s1", cwd=repo)
        ctx = coord.Ctx(coord.parser().parse_args(["status", "--repo", self.hq]))
        a = ctx.snap().find("p1-s1")[1]["attempts"][1]
        self.assertTrue(cx.parse_ts(a["code_at"]))
        a["code_at"] = self.ts(50)
        look = lambda m: coord.health(a, a["start"], {"est_min": 30}, m, False, self.now(m))[0]
        self.assertEqual((look(62), look(105), look(115)), ("slow", "slow", "overdue"))          # 刚推过代码的不算拖太久

    def test_a_commit_from_the_future_breaks_nothing_and_proves_nothing(self):
        repo = self.started(est_min=30)
        self.git("switch", "-q", "-c", "hq/p1-s1", cwd=repo)
        os.environ["GIT_COMMITTER_DATE"] = "@999999999999 +0000"
        self.git("commit", "-q", "--allow-empty", "-m", "wip", cwd=repo)
        del os.environ["GIT_COMMITTER_DATE"]
        self.git("push", "-q", "origin", "HEAD:hq/p1-s1", cwd=repo)
        self.assertEqual(self.later(55)["suspect"], "")
        self.assertEqual(self.later(70)["suspect"], "overdue")               # 那个时间不算推过代码

    def test_alive_but_not_moving_is_stuck(self):
        repo = self.started(est_min=10)
        self.tool(repo, "p1-s1", "beat", "--step", "2/4")
        rec = json.loads(self.show("packs/p1/p1-s1/a1/progress.json"))
        a = {"progress": dict(rec, auto=5, at=self.ts(39))}
        start = {"started_at": rec["step_at"], "claim": 0}
        self.assertEqual(coord.health(a, start, {"est_min": 10}, 40, False, self.now(40))[0], "stuck")
        a["progress"]["step_at"] = self.ts(30)
        self.assertEqual(coord.health(a, start, {"est_min": 10}, 40, False, self.now(40))[0], "slow")
        a["progress"]["at"] = self.ts(3)
        self.assertEqual(coord.health(a, start, {"est_min": 10}, 40, True, self.now(40))[0], "offline")

    def test_self_review_over_the_cap_goes_back_to_the_main_session(self):
        """x-argus 2026-12-29：执行端自己审了 9 轮，每轮都有同类新问题，主会话到交付才知道。"""
        repo = self.started(est_min=60)
        self.tool(repo, "p1-s1", "beat", "--step", "3/4")
        path = "packs/p1/p1-s1/a1/progress.json"
        self.assertNotIn("review_round", json.loads(self.show(path)))                   # 没报就不写，旧版本也认得
        self.tool(repo, "p1-s1", "beat", "--review-round", "0", rc=2)
        self.tool(repo, "p1-s1", "beat", "--review-round", "2")
        self.tool(repo, "p1-s1", "beat")                                                # 之后的心跳不丢轮数和步数
        rec = json.loads(self.show(path))
        self.assertEqual((rec["review_round"], rec["step"]), (2, 3))
        v = self.later(1)
        self.assertEqual((v["suspect"], v["review_round"]), ("", 2))
        self.assertIn("自审第 2 轮", self.coord("status", text=True))
        self.tool(repo, "p1-s1", "beat", "--review-round", "3")
        v = self.later(1)
        self.assertEqual((v["suspect"], v["attention"]), ("looping", "hq"))
        self.assertIn("reclaim --id p1-s1", v["next"])
        a = {"progress": json.loads(self.show(path))}
        start = json.loads(self.show("packs/p1/p1-s1/a1/start.json"))
        self.assertEqual(coord.health(a, start, {"est_min": 60, "risk": 2}, 1, False, self.now(1))[0], "")     # 高风险多一轮
        self.assertIn("looping", coord.ALARMS)

    def test_twice_the_estimate_without_a_push_goes_back_to_the_main_session(self):
        """x-argus 2026-12-28：返工预计 70 分钟，跑了 201 分钟没推过代码，一直在报“还活着”。"""
        repo = self.started(est_min=70)
        rec = {"claim": 0, "at": self.ts(139), "step_at": self.ts(134), "auto": 14}
        start = json.loads(self.show("packs/p1/p1-s1/a1/start.json"))
        look = lambda m, local=False, **a: coord.health(dict({"progress": rec}, **a), start, {"est_min": 70}, m, local, self.now(m))[0]
        self.assertEqual((look(139), look(141)), ("", "overdue"))
        self.assertEqual(look(141, code_at=self.ts(100)), "slow")                       # 1 小时内推过代码：再等等
        self.assertEqual((look(300), look(300, True)), ("overdue", "offline"))          # 本机没声音是电脑关了，不收回
        self.assertEqual(look(75, attempt={"est_min": 20}), "overdue")                  # 返工按自己的预计算
        v = self.later(141)
        self.assertEqual((v["suspect"], v["attention"]), ("overdue", "hq"))
        self.assertIn("reclaim --id p1-s1", v["next"])
        self.assertIn("overdue", coord.ALARMS)
        self.tool(repo, "p1-s1", "beat", "--step", "2/4")

    @staticmethod
    def now(minutes):
        return datetime.datetime.now(UTC) + datetime.timedelta(minutes=minutes)

    def ts(self, minutes):
        return self.now(minutes).strftime(cx.TS_FMT)

    def test_wait_reports_a_suspect_once(self):
        self.started(est_min=100)
        self.coord("sync")
        real = coord.health
        coord.health = lambda *a: ("lost", "疑似中断：40 分钟没有消息")
        self.addCleanup(setattr, coord, "health", real)
        got = json.loads(self.coord("wait", "--timeout", "0.01", "--interval", "0.1", text=True))
        self.assertEqual([(e["id"], e["suspect"]) for e in got["events"]], [("p1-s1", "lost")])
        self.assertEqual(json.loads(self.call(coord, ["wait", "--repo", self.hq, "--timeout", "0.001"], 124))["event"], "timeout")

    # ---------- 派发器在不在 ----------
    def test_waiting_for_a_dispatcher_says_so(self):
        self.publish(self.batch(1), pack="p1")
        text = self.coord("status", text=True)
        self.assertIn("等待派发", text)
        self.assertIn("还没有派发器露过面", text)
        self.assertEqual((self.later(5)["attention"], self.later(40)["suspect"]), (None, "undispatched"))

    def test_resident_dispatcher_reports_that_it_is_there(self):
        self.mode("quota")                                                   # 派不出去，任务一直没结束
        self.publish(self.batch(1), pack="p1")
        w = subprocess.Popen(self.cmd("--watch"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                             env=dict(os.environ, HQ_BEAT_S="1"))
        self.addCleanup(lambda: (w.poll() is None and w.kill(), w.wait()))
        seen = lambda: self.coord("status")["dispatcher"]
        self.until(lambda: (seen() or {}).get("alive"), "派发器在线")
        self.assertTrue(self.coord("validate")["ok"])
        rec = json.loads(self.show(self.git("ls-tree", "-r", "--name-only", BRANCH, "dispatchers/", cwd=self.origin)))
        self.assertEqual(sorted(rec), ["at", "dispatcher", "kind", "local", "schema", "state"])       # 没有电脑名、路径、账号
        w.terminate()
        w.wait(30)
        self.assertFalse(seen()["alive"])

    def test_a_killed_dispatcher_goes_quiet_not_offline(self):
        self.publish(self.batch(1), pack="p1")
        snap = coord.Ctx(coord.parser().parse_args(["status", "--repo", self.hq])).snap()
        snap.dispatchers["d1"] = {"dispatcher": "d1", "state": "online", "local": False, "at": cx.now_utc()}
        why = lambda m: snap.views(self.now(m))[0]
        self.assertIn("分钟前还在", why(10)["why"])
        self.assertIn("没露面", why(45)["why"])
        self.assertEqual(why(45)["attention"], "human")
        a = snap.find("p1-s1")[1]["attempts"][1]
        a["claims"][1] = {"claimed_at": self.ts(1), "channel": "cloud"}          # 刚认领过别的任务，不等于它不在了
        self.assertEqual(snap.dispatcher_seen()["any"]["state"], "online")

    def test_local_task_beats_through_the_dispatcher(self):
        self.mode("slow")
        os.environ["HQ_CODEX_BIN"] = os.path.join(os.path.dirname(os.environ["HQ_AGY_BIN"]), "codex")
        os.environ["PATH"] = os.path.dirname(os.environ["HQ_AGY_BIN"]) + os.pathsep + os.environ["PATH"]
        self.publish(self.batch(1, model="gpt-6.2-sol", platform="codex"), pack="p1", where="local")
        w = subprocess.Popen(self.cmd("--watch", "--allow-local"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                             env=dict(os.environ, HQ_BEAT_S="1", HQ_FAKE_LOAD1="0", HQ_FAKE_MEM_AVAIL_MB="12000", HQ_FAKE_MEM_TOTAL_MB="16000",
                                      HQ_FAKE_MEM_PRESSURE="1", HQ_FAKE_DISK_FREE_MB="90000"))
        self.addCleanup(lambda: (w.poll() is None and w.kill(), w.wait()))
        self.until(lambda: self.state("p1-s1")["beat_at"], "本机任务的心跳", 40)
        self.assertEqual(self.later(35)["suspect"], "offline")
        self.coord("cancel", "--id", "p1-s1", "--reason", "测完了")
        self.until(lambda: not os.path.exists(os.path.join(self.hq, ".hq/workers/p1-s1/pid")) or
                   json.loads(subprocess.run(["bash", os.path.join(coord.HERE, "cli-worker.sh"), "status", "--id", "p1-s1"], cwd=self.hq,
                                             capture_output=True, text=True).stdout)["state"] != "running", "停掉")

    # ---------- 一条命令：发布、派发、等到有结果 ----------
    def run_plan(self, *batches, rc=0, args=(), env=None, **top):
        r = subprocess.run(self.cmd("--plan", self.plan(*batches, **top), *args), capture_output=True, text=True, timeout=90,
                           env=dict(os.environ, **(env or {})), stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_one_command_publishes_runs_and_waits(self):
        got = self.run_plan(self.batch(1), self.batch(2), env={"FAKE_CLOUD_WORK": "1"})
        self.assertEqual((got["ok"], [t["state"] for t in got["tasks"]]), (True, ["delivered"] * 2))
        self.assertEqual(len(self.coord("sync")["review"]), 2)

    def test_one_command_ends_when_waiting_is_pointless(self):
        self.mode("quota")
        got = self.run_plan(self.batch(1), rc=1)
        self.assertEqual((got["ok"], got["tasks"][0]["state"]), (False, "failed"))
        self.mode("ok")
        got = self.run_plan(self.batch(2), rc=1, where="local")               # 这台电脑没有允许本机执行
        self.assertEqual(got["tasks"][0]["state"], "published")

    def test_one_command_never_waits_for_what_cannot_start(self):
        got = self.run_plan(self.batch(1), self.batch(2), rc=1, args=["--limit", "1"], env={"FAKE_CLOUD_WORK": "1"})
        self.assertEqual(sorted(t["state"] for t in got["tasks"]), ["delivered", "published"])
        r = subprocess.run(self.cmd("--plan", "x.json", "--only", "claude"), capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 2)

    def test_one_command_on_a_stopped_machine_publishes_nothing(self):
        home = dispatch.Home(dispatch.hq.repo_identity(self.origin), BRANCH)
        with open(home.stop_file(home.repo), "w") as fh:
            fh.write("{}")
        r = subprocess.run(self.cmd("--plan", self.plan(self.batch(1))), capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual((r.returncode, self.tip()), (2, ""))

    def test_one_command_does_not_leave_a_local_task_behind(self):
        """电脑睡了很久再醒来：自己盯着的本机任务看着像没消息，也要接着等。"""
        d = argparse.Namespace(active={"k": {"id": "p1-s1"}}, deadline=float("inf"), a=argparse.Namespace(pack="p1"), settled=None)
        views = {1: {"id": "p1-s1", "pack_id": "p1", "state": "started", "suspect": "offline", "in_flight": True}}
        dispatch.Dispatcher.settle(d, None, views)
        self.assertFalse(d.settled)
        d.active = {}
        dispatch.Dispatcher.settle(d, None, views)
        self.assertTrue(d.settled)
        d.active, views[1]["suspect"] = {"k": {"id": "p1-s1"}}, "overdue"     # 拖太久的不再等，交给主会话收回
        dispatch.Dispatcher.settle(d, None, views)
        self.assertTrue(d.settled)

    def test_one_command_needs_permission_before_it_publishes(self):
        os.unlink(dispatch.Home(dispatch.hq.repo_identity(self.origin), BRANCH).path("auth.json"))
        r = subprocess.run(self.cmd("--plan", self.plan(self.batch(1))), capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual((r.returncode, self.tip()), (2, ""))

    def test_one_command_leaves_the_work_to_a_running_dispatcher(self):
        w = subprocess.Popen(self.cmd("--watch"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                             env=dict(os.environ, FAKE_CLOUD_WORK="1"))
        self.addCleanup(lambda: (w.poll() is None and w.kill(), w.wait()))
        home = dispatch.Home(dispatch.hq.repo_identity(self.origin), BRANCH)
        self.until(home.running, "派发器")
        self.assertTrue(self.run_plan(self.batch(1))["ok"])
        self.assertEqual(len([c for c in self.calls() if c["sid"] != "wake"]), 1)

    # ---------- 不重复验收 ----------
    def test_two_sessions_of_one_owner_do_not_review_twice(self):
        self.publish(self.batch(1), pack="p1")
        cand = self.execute("p1-s1", "src/m1/b.py")
        os.environ["HQ_OWNER_ID"] = self.coord("whoami")["owner"]            # 云端环境重建后，用原来的身份接着收
        other = self.clone("hq2")
        self.assertEqual(len(self.coord("sync")["review"]), 1)
        got = self.coord("sync", repo=other)
        self.assertEqual((got["review"], [x["id"] for x in got["busy"]]), ([], ["p1-s1"]))
        self.assertIn("另一个会话", self.coord("sync", repo=other, text=True))
        self.assertEqual(self.coord("accept", "--id", "p1-s1", "--review", "PASS", repo=other, rc=1)["error"], "busy")
        note = self.write(other, ".hq/in/n.md", "再改")
        self.assertEqual(self.coord("rework", "--id", "p1-s1", "--note-file", note, repo=other, rc=1)["error"], "busy")
        self.coord("accept", "--id", "p1-s1", "--review", "PASS")
        self.assertEqual(self.coord("premerge", "--id", "p1-s1", repo=other, rc=1)["error"], "busy")
        self.assertEqual(self.coord("premerge", "--id", "p1-s1")["merge"], cand)
        done = self.merge(cand)                                              # 合入之后、登记之前会话没了
        self.assertEqual(self.coord("sync", "--take", repo=other)["merge"][0]["id"], "p1-s1")
        out = self.coord("premerge", "--id", "p1-s1", repo=other)
        self.assertEqual((out["merge"], out["already_merged"]), (None, True))
        self.coord("integrated", "--id", "p1-s1", "--commit", done, repo=other)
        self.assertTrue(self.coord("validate")["ok"])

    def test_publish_gives_a_check_that_works_in_a_rebuilt_container(self):
        out = self.publish(self.batch(1), pack="p1")
        me = self.coord("whoami")["owner"]
        self.assertIn("--owner " + me, out["patrol"])
        self.execute("p1-s1", "src/m1/b.py")
        self.assertEqual(len(self.coord("sync", "--owner", me, repo=self.clone("hq2"))["review"]), 1)

    def test_a_forgotten_reservation_expires(self):
        self.publish(self.batch(1), pack="p1")
        self.execute("p1-s1", "src/m1/b.py")
        self.coord("sync")
        before = self.tip()
        self.coord("sync")
        self.assertEqual(self.tip(), before)                                  # 自己占着，不用每次都写
        os.environ["HQ_OWNER_ID"] = self.coord("whoami")["owner"]
        old = coord.LEASE_MIN
        coord.LEASE_MIN = 0
        self.addCleanup(setattr, coord, "LEASE_MIN", old)
        self.assertEqual(len(self.coord("sync", repo=self.clone("hq2"))["review"]), 1)

    def test_two_sessions_in_one_directory(self):
        self.publish(self.batch(1), pack="p1")
        self.execute("p1-s1", "src/m1/b.py")
        self.coord("sync")
        os.environ["HQ_SESSION"] = "timer"
        self.assertEqual(len(self.coord("sync")["busy"]), 1)

    def test_reverted_merge_is_not_taken_for_done(self):
        self.publish(self.batch(1), pack="p1")
        cand = self.execute("p1-s1", "src/m1/b.py")
        self.coord("accept", "--id", "p1-s1", "--review", "PASS")
        self.merge(cand)
        self.git("revert", "--no-edit", "-m", "1", "HEAD", cwd=self.seed)
        self.git("push", "-q", "origin", "HEAD:main", cwd=self.seed)
        self.assertEqual(self.coord("premerge", "--id", "p1-s1", rc=1)["error"], "merged_then_changed")

    def test_time_used_survives_a_late_start_mark(self):
        self.publish(self.batch(1), pack="p1")
        self.execute("p1-s1", "src/m1/b.py", status=("--status", "DONE", "--done", "T-1", "--minutes", "8.1"))
        self.assertEqual(self.coord("status")["tasks"][0]["elapsed_min"], 8.1)

    def test_squashed_merge_is_recognised(self):
        self.publish(self.batch(1), pack="p1")
        cand = self.execute("p1-s1", "src/m1/b.py")
        self.coord("accept", "--id", "p1-s1", "--review", "PASS")
        self.git("fetch", "-q", "origin", cwd=self.seed)
        self.git("merge", "-q", "--squash", cand, cwd=self.seed)
        self.git("commit", "-qm", "squash", cwd=self.seed)
        self.git("push", "-q", "origin", "HEAD:main", cwd=self.seed)
        self.assertIn("--squash", self.coord("premerge", "--id", "p1-s1")["next"])


if __name__ == "__main__":
    import unittest
    unittest.main()
