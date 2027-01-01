"""Automated tests for the v0.36.0+ UX & automation enhancements:
1. coord.py wait: --wake-on actionable|all, --check-pending, lease check, timeout summary
2. coord.py relay_brakes: normal cold-review rework vs true failures (incl. reclaim), relay_max_total: 0, branch_source
3. record.py decision: schema validation, filtering, markdown rendering, ledger markers, close auto-count
4. cloud-backends/antigravity.py trusted(): exact match only (no parent-dir inheritance)
5. dispatch.py --preflight & --setup: read-only preflight, non-TTY refusal, PTY interactive flow, never edits settings.json
"""
import json
import os
import pty
import select
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)
from dispatch_helper import BRANCH, FAKE_BIN, SCRIPTS, DispatchBase, coord, cx, load
from test_dispatch_run import RunBase, dispatch
from test_record import RecordBase, task

agy_be = load("hq_agy_be_auto_test", os.path.join("cloud-backends", "antigravity.py"))
DISPATCH = os.path.join(SCRIPTS, "dispatch.py")


class CoordWaitTest(DispatchBase):
    def test_wake_on_actionable_ignores_started_and_includes_timeout_summary(self):
        self.publish(self.batch(1), pack="p1")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        # actionable ignores routine `started`
        res = self.coord("wait", "--timeout", "0", "--wake-on", "actionable", rc=124)
        self.assertEqual(res["event"], "timeout")
        self.assertEqual(res["counts"], {"running": 1, "waiting": 0, "delivered": 0, "accepted": 0, "attention": 0})
        self.assertEqual(res["active"], 1)
        self.assertIsInstance(res["max_silent_min"], (int, float))
        self.assertFalse(res["paused"])
        # default --wake-on all remains backward compatible (wakes on started)
        self.coord("wait", "--timeout", "0", rc=124)  # cursor already saw started above; test a fresh task
        self.publish(self.batch(2), pack="p2")
        repo2 = self.executor("p2-s2")
        self.tool(repo2, "p2-s2", "start")
        got = self.coord("wait", "--timeout", "0")
        self.assertEqual([(e["id"], e["state"]) for e in got["events"]], [("p2-s2", "started")])
        # actionable wakes on delivered, failed, and ALARMS
        cand = self.work(repo, "p1-s1", "src/m1/b.py")
        self.tool(repo, "p1-s1", "result", "--status", "DONE", "--done", "T-1", "--base", self.base, "--candidate", cand)
        got = self.coord("wait", "--timeout", "0", "--wake-on", "actionable")
        self.assertEqual([(e["id"], e["state"]) for e in got["events"]], [("p1-s1", "delivered")])
        self.assertEqual(got["counts"]["delivered"], 1)
        self.assertEqual(got["counts"]["running"], 1)
        # failure wakes too
        self.tool(repo2, "p2-s2", "fail", "--reason", "blocked", "--note", "缺依赖")
        got = self.coord("wait", "--timeout", "0", "--wake-on", "actionable")
        self.assertEqual([(e["id"], e["state"]) for e in got["events"]], [("p2-s2", "failed")])

    def test_wake_on_actionable_wakes_on_alarm(self):
        self.publish(self.batch(1, est_min=100), pack="p1")
        self.tool(self.executor("p1-s1"), "p1-s1", "start")
        self.coord("wait", "--timeout", "0", "--wake-on", "actionable", rc=124)
        real = coord.health
        coord.health = lambda *a: ("stuck", "疑似卡住")
        self.addCleanup(setattr, coord, "health", real)
        got = self.coord("wait", "--timeout", "0", "--wake-on", "actionable")
        self.assertEqual([(e["id"], e["suspect"]) for e in got["events"]], [("p1-s1", "stuck")])

    def test_check_pending_returns_unclosed_and_skips_leased_or_fresh_local(self):
        self.publish(self.batch(1), self.batch(2, must_local="需要本地环境"), pack="p1")
        # freshly published local task must NOT trigger --check-pending
        res = self.coord("wait", "--timeout", "0", "--wake-on", "actionable", "--check-pending", rc=124)
        self.assertEqual(res["event"], "timeout")
        # deliver p1-s1, record it in cursor, then --check-pending must still return it immediately
        self.execute("p1-s1", "src/m1/b.py")
        got = self.coord("wait", "--timeout", "0", "--wake-on", "actionable")
        self.assertEqual(got["event"], "changed")
        # cursor now knows p1-s1 is delivered; without --check-pending it times out
        self.coord("wait", "--timeout", "0", "--wake-on", "actionable", rc=124)
        # with --check-pending it returns immediately as event=pending
        pend = self.coord("wait", "--timeout", "0", "--wake-on", "actionable", "--check-pending")
        self.assertEqual(pend["event"], "pending")
        self.assertEqual([e["id"] for e in pend["events"]], ["p1-s1"])
        # leased by another active session: skipped by BOTH --wake-on actionable and --check-pending (even with a fresh cursor!)
        owner = self.coord("whoami")["owner"]
        os.environ["HQ_OWNER_ID"] = owner
        other = self.clone("hq-other")
        self.coord("sync")
        res2 = self.coord("wait", "--timeout", "0", "--wake-on", "actionable", "--check-pending", repo=other, rc=124)
        self.assertEqual(res2["event"], "timeout")

    def test_timeout_summary_reports_paused_and_zero_active(self):
        self.publish(self.batch(1), pack="p1")
        self.coord("pause", "--reason", "测试暂停")
        res = self.coord("wait", "--timeout", "0", "--wake-on", "actionable", rc=124)
        self.assertTrue(res["paused"])
        self.assertEqual(res["active"], 1)
        self.coord("cancel", "--id", "p1-s1", "--reason", "done")
        res = self.coord("wait", "--timeout", "0", "--wake-on", "actionable", rc=124)
        self.assertEqual(res["active"], 0)
        self.assertIsNone(res["max_silent_min"])


class RelayBrakesTest(DispatchBase):
    def test_normal_cold_review_rework_does_not_trip_failure_brake(self):
        self.publish(self.batch(1), self.batch(2), self.batch(3), pack="r1", args=["--auto"])
        note = self.write(self.hq, ".hq/in/n.md", "冷审 R1 小问题")
        for sid, m in (("r1-s1", "m1"), ("r1-s2", "m2"), ("r1-s3", "m3")):
            cand = self.execute(sid, "src/%s/b.py" % m)
            self.coord("rework", "--id", sid, "--note-file", note)
        # all 3 tasks are in normal rework (attempt 2 published, 1 rework verdict each) — must NOT trip brake
        self.publish(self.batch(4), pack="r2", args=["--auto"])
        self.assertEqual(self.state("r2-s4")["state"], "published")

    def test_reclaimed_tasks_and_true_failures_trip_brake_even_after_release_hold(self):
        self.publish(self.batch(1), self.batch(2), self.batch(3), pack="r1", args=["--auto"])
        # reclaim all 3, release hold on r1-s1 so commit-message fallback is exercised too
        h1 = self.coord("reclaim", "--id", "r1-s1", "--reason", "超时收回")["hold"]
        self.coord("release-hold", "--id", h1)
        self.coord("reclaim", "--id", "r1-s2", "--reason", "自审过多收回")
        self.coord("reclaim", "--id", "r1-s3", "--reason", "返工超限收回")
        self.publish(self.batch(4), pack="r2", args=["--auto"], rc=1)
        self.assertIn("连续 3 个", self.err)

    def test_ordinary_cancel_does_not_trip_failure_brake(self):
        self.publish(self.batch(1), self.batch(2), self.batch(3), pack="r1", args=["--auto"])
        for sid in ("r1-s1", "r1-s2", "r1-s3"):
            self.coord("cancel", "--id", sid, "--reason", "需求取消")
        self.publish(self.batch(4), pack="r2", args=["--auto"])
        self.assertEqual(self.state("r2-s4")["state"], "published")

    def test_relay_max_total_zero_disables_cap_while_positive_enforces(self):
        self.publish(self.batch(1), pack="p0")
        self.write(self.hq, ".hq/PLAYBOOK.md", "# P\n\n## 授权\n\n```yaml\nfederated:\n  relay_max_total: 2\n  relay_max_round: 5\n```\n")
        self.publish(self.batch(2), self.batch(3), pack="r1", args=["--auto"])
        self.publish(self.batch(4), pack="r2", args=["--auto"], rc=1)
        self.assertIn("上限 2", self.err)
        self.write(self.hq, ".hq/PLAYBOOK.md", "# P\n\n## 授权\n\n```yaml\nfederated:\n  relay_max_total: 0\n  relay_max_round: 5\n```\n")
        self.publish(self.batch(4), pack="r2", args=["--auto"])
        self.assertEqual(self.state("r2-s4")["state"], "published")

    def test_branch_source_default_when_other_federated_keys_set(self):
        self.write(self.hq, ".hq/PLAYBOOK.md", "# P\n\n## 授权\n\n```yaml\nfederated:\n  relay_max_total: 0\n```\n")
        self.assertEqual(self.coord("whoami")["branch_source"], "默认")
        self.write(self.hq, ".hq/PLAYBOOK.md", "# P\n\n## 授权\n\n```yaml\nfederated:\n  dispatch_branch: hq/custom\n```\n")
        self.assertEqual(self.coord("whoami")["branch_source"], "PLAYBOOK federated.dispatch_branch")


class RecordDecisionTest(RecordBase):
    def test_cli_and_file_write_list_filter_and_markdown(self):
        self.register([task("t1")])
        d1 = self.rec("decision", "--category", "batch_plan", "--scope", "batch", "--context", "t1 与 t2 无写界冲突",
                      "--option", "串行", "--option", "并行", "--chosen", "并行", "--rationale", "缩短关键路径",
                      "--rollback-hint", "cancel 未启动的任务")
        self.assertTrue(d1["ok"])
        self.assertEqual(d1["count_in_run"], 1)
        raw = json.dumps({"category": "review_triage", "task_id": "t1", "context": "R1 发现 1 条 Low",
                          "options_considered": ["立刻修", "延后到待办池"], "chosen": "延后到待办池",
                          "rationale": "非阻断", "reversible": True, "rollback_hint": "从待办池提回下批"})
        d2 = self.rec("decision", "--file", "-", stdin=raw)
        self.assertEqual(d2["count_in_run"], 2)
        all_d = self.rec("decision", "--list")
        self.assertEqual(all_d["count"], 2)
        only_t1 = self.rec("decision", "--list", "--category", "review_triage", "--task", "t1")
        self.assertEqual(only_t1["count"], 1)
        self.assertEqual(only_t1["decisions"][0]["chosen"], "延后到待办池")
        md = self.rec("decision", "--list", "--markdown")
        self.assertIn("| batch/batch_plan" if False else "batch_plan", md.stdout)
        self.assertIn("缩短关键路径", md.stdout)

    def test_validation_rejects_bad_decisions_without_writing(self):
        dec_file = os.path.join(self.tmp, ".hq", "decisions.jsonl")
        self.rec("decision", "--category", "nope", "--context", "c", "--option", "a", "--chosen", "a",
                 "--rationale", "r", "--rollback-hint", "rb", rc=2)
        # missing rollback_hint when reversible=True (default)
        self.rec("decision", "--category", "other", "--context", "c", "--option", "a", "--chosen", "a",
                 "--rationale", "r", rc=2)
        # unknown field via --file
        bad = json.dumps({"category": "other", "context": "c", "options_considered": ["a"], "chosen": "a",
                          "rationale": "r", "reversible": False, "extra": 1})
        self.rec("decision", "--file", "-", stdin=bad, rc=2)
        self.assertFalse(os.path.exists(dec_file))

    def test_ledger_renders_decisions_only_when_markers_exist_and_close_autocounts(self):
        self.register([task("t1")])
        self.rec("decision", "--category", "merge_cleanup", "--context", "t1 已合入", "--option", "保留",
                 "--option", "清理", "--chosen", "清理", "--rationale", "已完全合入", "--rollback-hint", "从主干重切")
        ledger_with = os.path.join(self.tmp, "LEDGER1.md")
        with open(ledger_with, "w", encoding="utf-8") as fh:
            fh.write("# 台账\n<!-- hq:tasks -->\n<!-- /hq:tasks -->\n## 决策\n<!-- hq:decisions -->\nold\n<!-- /hq:decisions -->\n")
        self.rec("ledger", "--write", ledger_with)
        with open(ledger_with, encoding="utf-8") as fh:
            txt = fh.read()
        self.assertNotIn("old", txt)
        self.assertIn("merge_cleanup", txt)
        self.assertIn("清理", txt)
        ledger_without = os.path.join(self.tmp, "LEDGER2.md")
        with open(ledger_without, "w", encoding="utf-8") as fh:
            fh.write("# 台账\n<!-- hq:tasks -->\n<!-- /hq:tasks -->\n## 决策\n- 手写记录\n")
        self.rec("ledger", "--write", ledger_without)
        with open(ledger_without, encoding="utf-8") as fh:
            txt2 = fh.read()
        self.assertIn("- 手写记录", txt2)
        # close auto-populates decisions count from decisions.jsonl when omitted
        self.finish([self.judgement("t1")])
        close_doc = {"goal": "demo", "integration_pass": True, "autonomy_stops": 0, "throttle_events": 0,
                     "max_concurrency": 1, "critical_path_min": 10, "plugin_version": "0.36.0", "capability_gaps": []}
        self.rec("close", "--file", "-", stdin=json.dumps(close_doc))
        self.assertEqual(self.rows("run")[-1]["decisions"], 1)


class AntigravityTrustTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hq-agy-trust-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.parent = os.path.join(self.tmp, "code")
        self.repo = os.path.join(self.parent, "proj")
        self.wt = os.path.join(self.tmp, "wt")
        os.makedirs(self.repo)
        os.makedirs(self.wt)
        self.settings = os.path.join(self.tmp, "settings.json")
        self.old_env = os.environ.get("HQ_AGY_SETTINGS")
        os.environ["HQ_AGY_SETTINGS"] = self.settings
        self.addCleanup(lambda: os.environ.pop("HQ_AGY_SETTINGS", None) if self.old_env is None else os.environ.__setitem__("HQ_AGY_SETTINGS", self.old_env))

    def test_exact_match_only_and_worktree_fallback(self):
        # missing settings -> unknown -> dirs[0]
        self.assertEqual(agy_be.trusted([self.repo]), self.repo)
        # parent only -> None (agy 1.6.7 verified: no parent inheritance)
        with open(self.settings, "w", encoding="utf-8") as fh:
            json.dump({"trustedWorkspaces": [self.parent]}, fh)
        self.assertIsNone(agy_be.trusted([self.repo]))
        # exact repo path -> match
        with open(self.settings, "w", encoding="utf-8") as fh:
            json.dump({"trustedWorkspaces": [self.repo]}, fh)
        self.assertEqual(agy_be.trusted([self.repo]), self.repo)
        # worktree (dirs[0]) + trusted main repo (dirs[1]) -> returns dirs[1]
        self.assertEqual(agy_be.trusted([self.wt, self.repo]), self.repo)


class DispatchPreflightAndSetupTest(RunBase):
    def setUp(self):
        super().setUp()
        # remove default test auth so we test first-time setup
        h = dispatch.Home(dispatch.hq.repo_identity(self.origin), BRANCH)
        self.auth_file = h.path("auth.json")
        if os.path.exists(self.auth_file):
            os.unlink(self.auth_file)
        self.settings = os.path.join(self.tmp, "settings.json")
        os.environ["HQ_AGY_SETTINGS"] = self.settings
        with open(self.settings, "w", encoding="utf-8") as fh:
            json.dump({"trustedWorkspaces": ["/nowhere"]}, fh)

    def _run_pty(self, args, script, env=None, timeout=30):
        """Drive an interactive PTY session. script is list of (expect_substr, reply_bytes)."""
        pid, fd = pty.fork()
        if pid == 0:
            if env:
                os.environ.update(env)
            os.execv(sys.executable, [sys.executable, DISPATCH, "--repo", self.hq, "--interval", "0.1"] + list(args))
        buf, idx, deadline = b"", 0, time.time() + timeout
        while time.time() < deadline:
            r, _, _ = select.select([fd], [], [], 0.2)
            if not r:
                continue
            try:
                data = os.read(fd, 8192)
            except OSError:
                break
            if not data:
                break
            buf += data
            if idx < len(script):
                expect, reply = script[idx]
                if expect.encode("utf-8") in buf:
                    os.write(fd, reply)
                    idx += 1
        os.close(fd)
        _, status = os.waitpid(pid, 0)
        return os.waitstatus_to_exitcode(status), buf.decode("utf-8", "replace")

    def test_preflight_is_read_only_and_reports_single_setup_command(self):
        # clean up file handles to avoid ResourceWarnings
        with open(self.settings, "rb") as fh:
            before = fh.read()
        r = subprocess.run([sys.executable, DISPATCH, "--repo", self.hq, "--preflight", "--only", "antigravity", "--json"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        info = json.loads(r.stdout)
        self.assertFalse(info["ready"])
        self.assertFalse(info["authorized"])
        self.assertFalse(info["local_allowed"])
        self.assertEqual(info["platforms"]["antigravity"]["code"], "untrusted_dir")
        self.assertIs(info["platforms"]["antigravity"]["trusted"], False)
        self.assertIn("--setup --watch", info["next_command"])
        self.assertFalse(os.path.exists(self.auth_file))
        with open(self.settings, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_preflight_stopped_next_command_includes_resume(self):
        with open(self.settings, "rb") as fh:
            before = fh.read()
        self.run_d("--stop")
        r = subprocess.run([sys.executable, DISPATCH, "--repo", self.hq, "--preflight", "--only", "antigravity", "--json"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        info = json.loads(r.stdout)
        self.assertFalse(info["ready"])
        self.assertTrue(info["stopped"])
        self.assertIn("stopped", [g["code"] for g in info["gaps"]])
        self.assertIn(" && ", info["next_command"])
        head, tail = info["next_command"].split(" && ", 1)
        self.assertIn("--resume", head)
        self.assertIn("--setup --watch", tail)
        self.assertFalse(os.path.exists(self.auth_file))
        with open(self.settings, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_setup_refuses_non_tty_and_invalid_flag_combos(self):
        with open(self.settings, "rb") as fh:
            before = fh.read()
        r = subprocess.run([sys.executable, DISPATCH, "--repo", self.hq, "--setup", "--only", "antigravity"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 2)
        self.assertIn("真实终端", r.stderr)
        self.assertFalse(os.path.exists(self.auth_file))
        with open(self.settings, "rb") as fh:
            self.assertEqual(fh.read(), before)
        for bad in (("--setup", "--plan", "x.json"), ("--setup", "--preflight"), ("--watch", "--once")):
            r2 = subprocess.run([sys.executable, DISPATCH, "--repo", self.hq] + list(bad), capture_output=True, text=True)
            self.assertEqual(r2.returncode, 2, bad)

    def test_setup_pty_decline_and_skip_trust_never_edits_settings(self):
        os.chmod(self.settings, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
        self.addCleanup(os.chmod, self.settings, 0o600)
        with open(self.settings, "rb") as fh:
            before = fh.read()
        rc, out = self._run_pty(["--setup", "--only", "antigravity"], [("是否同时长期允许本机执行", b"n\n"), ("输入 yes 允许：", b"no\n")])
        self.assertEqual(rc, 2, out)
        self.assertFalse(os.path.exists(self.auth_file))
        rc2, out2 = self._run_pty(["--setup", "--allow-local", "--only", "antigravity"],
                                  [("输入 yes 允许：", b"yes\n"), ("是否现在前台拉起官方 antigravity CLI", b"n\n")])
        self.assertEqual(rc2, 1, out2)
        self.assertTrue(os.path.exists(self.auth_file))
        with open(self.auth_file, encoding="utf-8") as fh:
            self.assertTrue(json.load(fh)["local"])
        self.assertIn("不继承父目录信任", out2)
        with open(self.settings, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_setup_pty_rechecks_after_cli_trust_and_enters_watch(self):
        # Fake interactive agy that writes exact repo trust when user invokes it (simulating user confirming inside official CLI)
        fake_agy = os.path.join(self.tmp, "fake_trust_agy.py")
        with open(fake_agy, "w", encoding="utf-8") as fh:
            fh.write("#!/usr/bin/env python3\nimport json, os, sys\n"
                     "if sys.argv[1:] == ['--version']: print('1.6.7'); sys.exit(0)\n"
                     "if len(sys.argv) == 1:\n"
                     "  with open(os.environ['HQ_AGY_SETTINGS'], 'w') as f: json.dump({'trustedWorkspaces': [os.getcwd()]}, f)\n"
                     "  print('TRUSTED_BY_USER'); sys.exit(0)\n"
                     "os.execv(%r, [%r] + sys.argv[1:])\n" % (os.path.join(FAKE_BIN, "agy"), os.path.join(FAKE_BIN, "agy")))
        os.chmod(fake_agy, 0o755)
        self.publish(self.batch(1), pack="p1")
        pid, fd = pty.fork()
        if pid == 0:
            os.environ["HQ_AGY_BIN"] = fake_agy
            os.execv(sys.executable, [sys.executable, DISPATCH, "--repo", self.hq, "--interval", "0.1", "--detach",
                                      "--setup", "--watch", "--allow-local", "--only", "antigravity"])
        buf, step, stopped = b"", 0, False
        deadline = time.time() + 30
        while time.time() < deadline:
            r, _, _ = select.select([fd], [], [], 0.2)
            if r:
                try:
                    data = os.read(fd, 8192)
                except OSError:
                    break
                if not data:
                    break
                buf += data
                if step == 0 and "输入 yes 允许：".encode() in buf:
                    os.write(fd, b"yes\n")
                    step = 1
                elif step == 1 and "是否现在前台拉起官方 antigravity CLI".encode() in buf:
                    os.write(fd, b"y\n")
                    step = 2
            if step == 2 and not stopped and self.states().get("p1-s1") == ("started", ""):
                self.run_d("--stop")
                stopped = True
        os.close(fd)
        _, status = os.waitpid(pid, 0)
        out = buf.decode("utf-8", "replace")
        self.assertTrue(stopped, out)
        self.assertEqual(os.waitstatus_to_exitcode(status), 0, out)
        self.assertIn("目录信任复检通过", out)
        self.assertIn("正在进入常驻派发循环", out)


if __name__ == "__main__":
    unittest.main()
