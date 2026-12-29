"""发送前确认云端项目：确认不了就一个字都不发；发送后再核对一次；环境名额已满；修好后自己恢复。
假 agy 的日志和界面照 2026-12-29 事故里的真实输出写，见 fixtures/fake-cloud/agy。"""
import json
import os
import subprocess
import time
import unittest

from dispatch_helper import BRANCH, load
from test_dispatch_run import RunBase

be = load("hq_agy_backend_under_test", os.path.join("cloud-backends", "antigravity.py"))
SLUG = "acme/app"


def line(text, level="I"):
    return "%s1229 02:04:47.449068    1080 %s\n" % (level, text)


def using(name, n=725):
    return line('server_cloud.go:%d] Using cloud project "%s" (id=01234567-0000-4000-8000-000000000000)' % (n, name))


class Base(RunBase):
    def setUp(self):
        super().setUp()
        self.publish(self.batch(1), pack="p1")
        self.slug = "/".join(self.origin[:-4].split("/")[-2:])

    def lines(self, name):
        try:
            with open(os.path.join(self.fake, name), "rb") as fh:
                return fh.read()
        except OSError:
            return b""

    def opens(self):
        return self.lines("opens.jsonl").count(b"\n")

    def assertNothingSent(self):
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.lines("typed.bin"), b"")
        self.assertNotIn("会话ID".encode(), self.lines("opens.jsonl"))
        self.assertNotIn(b"git fetch", self.lines("opens.jsonl"))

    def branch_text(self):
        return self.git("log", "-p", "--format=%B", BRANCH, cwd=self.origin)

    def watch(self, *args, env=None):
        self.log = os.path.join(self.tmp, "watch.log")
        fh = open(self.log, "w")
        w = subprocess.Popen(self.cmd("--watch", *args), stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=dict(os.environ, **(env or {})))
        self.addCleanup(lambda: (w.poll() is None and w.kill(), w.wait(), fh.close()))
        return w

    def said(self):
        with open(self.log, encoding="utf-8") as fh:
            return fh.read()


class BeforeSending(Base):
    def refused(self, mode, code, *words, env=None):
        self.mode(mode)
        out = self.run_d("--once", rc=1, env=env)
        self.assertGreater(self.opens(), 0)
        self.assertNothingSent()
        self.assertIn(code, out)
        for w in words:
            self.assertIn(w, out)
        v = self.state("p1-s1")                                                # 没认领，不消耗尝试次数
        self.assertEqual((v["state"], v["attempt"], v["claim"]), ("published", 1, 0))
        for x in self.lines("opens.jsonl").splitlines():
            self.assertRaises(ProcessLookupError, os.kill, json.loads(x)["pid"], 0)
        return out

    def test_right_project_gets_the_prompt_once_and_only_by_keyboard(self):
        self.run_d("--once")
        c, = self.calls()
        self.assertEqual((self.states()["p1-s1"], self.opens()), (("started", ""), 1))
        self.assertNotIn("-i", c["argv"])
        self.assertNotIn("会话ID", " ".join(c["argv"]))
        self.assertIn("会话ID p1-s1，", c["prompt"])
        self.assertTrue(self.lines("typed.bin").startswith(b"\x1b[200~"))
        self.assertEqual(c["argv"][c["argv"].index("--project") + 1], self.slug)

    def test_missing_project(self):
        self.refused("noproject", "project_not_found", "CLI Project (fake-host.local)")

    def test_default_project_without_any_notice(self):
        self.refused("silent", "project_mismatch", "CLI Project (fake-host.local)")

    def test_similar_name(self):
        self.refused("similar", "project_mismatch", self.slug + "-old")

    def test_status_bar_shows_another_project(self):
        self.refused("barwrong", "project_mismatch")

    def test_no_answer_in_time(self):
        self.refused("mute", "project_unconfirmed", env={"HQ_AGY_OPEN_S": "1"})

    def test_unreadable_answer(self):
        self.refused("garbled", "project_unconfirmed", env={"HQ_AGY_OPEN_S": "1"})

    def test_cli_that_quits_early(self):
        self.refused("early", "cli_failed")

    def test_slots_known_to_be_full(self):
        self.refused("warmfull", "env_full", "15")

    def test_one_refusal_covers_the_whole_round(self):
        self.publish(self.batch(2), self.batch(3), pack="p2")
        self.refused("silent", "project_mismatch")
        self.assertEqual(self.opens(), 1)

    def test_no_cli_is_opened_when_there_is_no_room(self):
        self.publish(self.batch(2), pack="p2")
        self.run_d("--once", "--max", "1")
        self.assertEqual(self.opens(), 1)
        self.run_d("--once", "--max", "1")
        self.assertEqual(self.opens(), 1)

    def test_claimed_before_a_crash_is_checked_too(self):
        real = "d.Dispatcher.launch=lambda *_:os._exit(9)"
        code = ("import sys,os;sys.path.insert(0,%r);import dispatch as d;%s;d.main(['--repo',%r,'--interval','0.1'])" % (
            os.path.dirname(self.cmd()[1]), real, self.hq))
        subprocess.run([self.cmd()[0], "-c", code], stdin=subprocess.DEVNULL, capture_output=True)
        self.assertEqual((self.states()["p1-s1"][0], self.calls()), ("claimed", []))
        self.mode("silent")
        self.run_d("--once", rc=1)
        self.assertNothingSent()
        self.assertEqual(self.states()["p1-s1"], ("failed", "project_mismatch"))
        self.assertNotIn("fake-host", self.branch_text())

    def test_stop_while_checking(self):
        self.mode("mute")
        w = self.watch(env={"HQ_AGY_OPEN_S": "60"})
        self.until(self.opens, "agy 启动")
        self.run_d("--stop")
        w.wait(15)
        self.assertNothingSent()
        self.assertEqual(self.states()["p1-s1"][0], "published")


class AfterSending(Base):
    def test_project_that_changes_while_sending(self):
        self.mode("drift")
        out = self.run_d("--once", rc=1)
        self.assertEqual(self.states()["p1-s1"], ("failed", "project_mismatch"))
        self.assertRaises(ProcessLookupError, os.kill, self.calls()[0]["pid"], 0)
        for w in ("CLI Project (fake-host.local)", "0123abcd-0000-1111", "不会停掉"):
            self.assertIn(w, out)
        self.assertNotIn("fake-host", self.branch_text())                      # 协同分支可能公开：不写电脑名
        logs = subprocess.run("cat %s/dispatch/*/logs/p1-s1-a1-1.log" % self.home, shell=True, capture_output=True, text=True).stdout
        self.assertIn('Using cloud project "CLI Project', logs)                # 证据留在本机，不随 cli.log 删掉
        self.assertNotIn("HandleUserInput", logs)

    def test_full_slots_are_reported_at_once_and_pause_dispatching(self):
        self.publish(self.batch(2), pack="p2")
        self.mode("full")
        t = time.time()
        out = self.run_d("--once", rc=1)                                       # 开工超时是 15 分钟
        self.assertLess(time.time() - t, 30)
        self.assertEqual(self.states(), {"p1-s1": ("failed", "env_full"), "p2-s2": ("published", "")})
        self.assertIn("15", out)
        self.assertNotIn("额度不足", out)

    def test_other_exhaustion_is_not_called_full_slots(self):
        self.mode("exhausted")
        self.run_d("--once", rc=1)
        self.assertEqual(self.states()["p1-s1"], ("failed", "resource_exhausted"))


class Recovery(Base):
    def test_project_created_later_is_picked_up_without_a_restart(self):
        self.mode("later")
        w = self.watch(env={"HQ_RECHECK_S": "0.5"})
        self.until(lambda: self.opens() >= 2, "定期重新检查")
        self.assertNothingSent()
        self.assertEqual(self.states()["p1-s1"][0], "published")
        open(os.path.join(self.fake, "created"), "w").close()
        self.until(lambda: self.states()["p1-s1"] == ("started", ""), "建好项目后自己恢复")
        self.assertIsNone(w.poll())
        self.assertEqual((len(self.calls()), self.state("p1-s1")["claim"]), (1, 1))
        self.assertEqual(self.said().count("project_mismatch"), 1)             # 同一件事只报一次

    def test_freed_slots_resume_new_work_but_not_the_failed_task(self):
        self.mode("full")
        w = self.watch(env={"HQ_RECHECK_S": "3"})
        self.until(lambda: self.states()["p1-s1"] == ("failed", "env_full"), "名额已满")
        self.mode("ok")
        self.publish(self.batch(2), pack="p2")
        self.until(lambda: self.states()["p2-s2"] == ("started", ""), "名额腾出后接新任务", 30)
        self.assertIsNone(w.poll())
        self.assertEqual((self.states()["p1-s1"], [c["sid"] for c in self.calls()]), (("failed", "env_full"), ["p1-s1", "p2-s2"]))

    def test_one_command_does_not_wait_for_a_project_nobody_made(self):
        self.mode("silent")
        r = subprocess.run(self.cmd("--plan", self.plan(self.batch(3))), capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((r.returncode, got["tasks"][0]["state"]), (1, "published"))
        self.assertNothingSent()


class Backend(unittest.TestCase):
    """只喂文字，不启动任何东西。文字摘自事故日志，去掉了电脑名、会话 ID 和任务正文。"""
    BAR = "? for shortcuts remote · %s · accept-edits · Gemini Neon · xhigh"

    def code(self, log="", text=""):
        got = be.check(log, text, SLUG)
        return got[0] if isinstance(got, tuple) else got

    def test_only_the_log_line_confirms(self):
        self.assertEqual(self.code(using(SLUG), self.BAR % SLUG), "ok")
        self.assertIsNone(self.code("", self.BAR % SLUG))                      # 查到项目之前，状态栏先照抄命令行里的名字
        self.assertIsNone(self.code(using(SLUG)[:-1]))                         # 还没写完的一行
        self.assertIsNone(self.code(line('input_loop.go:229] HandleUserInput called with text: "Using cloud project \\"%s\\" (id=0)"' % SLUG)))

    def test_exact_name(self):
        for name in ("acme/app2", "acme/ap", "Acme/App", "acme/app ", "app", "acme-app", "other/app"):
            self.assertEqual(self.code(using(name)), "project_mismatch", name)
        self.assertEqual(self.code(using(SLUG) + using("acme/other")), "project_mismatch")

    def test_incident_screens(self):
        shown = self.BAR % SLUG + "\n> …\n⣷ Generating...\nesc to cancel remote · CLI Project (host.local) · accept-edits · Gemini Neon · xhigh"
        self.assertEqual(self.code("", shown), "project_mismatch")             # 没有 not found 提示的那次
        self.assertEqual(self.code("", "⚠ Project Not Found\n  ⎿  Remote project acme/app not found, using this machine's default remote project"),
                         "project_not_found")
        self.assertEqual(self.code(using("CLI Project (host.local)", 733), ""), "project_mismatch")

    def test_partly_repainted_bar_is_not_another_project(self):
        self.assertEqual(self.code(using(SLUG), "remote · acm /ap · accept-edits"), "ok")

    def test_exhaustion(self):
        full = "resource_exhausted: Reached the limit of 15 running environments; wait for one to stop or delete a conversation."
        self.assertEqual(self.code(using(SLUG) + line("input_loop.go:2166] SendUserMessage failed: " + full, "E")), "env_full")
        self.assertEqual(self.code(using(SLUG), "⚠ Send Message Error\n  ⎿  Failed to send message: " + full), "env_full")
        self.assertEqual(self.code(using(SLUG) + line("input_loop.go:2166] SendUserMessage failed: resource_exhausted: x", "E")), "resource_exhausted")

    def test_what_the_model_says_is_not_a_failure(self):
        said = "● Running (cat log) Failed to send message: resource_exhausted: Reached the limit of 15 running environments remote · x/y · accept-edits"
        self.assertEqual(self.code(using(SLUG), said), "ok")

    def test_a_dispatcher_that_cannot_check_is_turned_away(self):
        os.environ["HQ_AGY_BIN"] = "true"
        self.addCleanup(os.environ.pop, "HQ_AGY_BIN")
        self.assertEqual(be.probe(["/"])["ok"], False)                         # 更新文件时还在运行的旧派发器
        self.assertIn("重启", be.probe(["/"])["message"])


if __name__ == "__main__":
    unittest.main()
