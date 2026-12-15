"""federated-locks.py 锁表的事务和报错（2026-12-15 交叉评审 A5、A7 的反例）。

A5（CX-14、AG-19、B-03、B-12、B-08、B-15、Codex 终审）：
- 锁表“读-校验-写”没有文件锁，并发丢锁；先读锁表再读计划，计划慢到时用的是旧表
- 预留转活跃只给 --writes 时丢掉收敛文件；卡片少抄了写界就缩小了预留
- 锁表路径写错时静默新建空表；锁表内容类型不对时被当成空表覆盖
- 计划里的独占清单在生成提示词时顶掉锁表里的；预留转活跃时计划的独占清单丢失
- 交接文件不在默认保护范围
A7（AG-19、B-13、B-24）：
- NaN、无穷大、类型不对的输入抛堆栈，退出码 1 和“有冲突”一样；输入错误统一退出码 2
- 找不到锁时不说是“仅预留、已过期还是已释放”
"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "federated-locks.py")


def load_module(name="fl_table"):
    spec = importlib.util.spec_from_file_location(name, SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class LockTableTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.lockfile = os.path.join(self.tmp, ".hq", "federated-locks.json")
        self.env = dict(os.environ, HQ_FED_CASE="sensitive")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cli(self, *args, rc=0, stdin_text=None):
        r = subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True, text=True,
                           input=stdin_text, env=self.env)
        self.assertEqual(r.returncode, rc, "args=%s\nstdout=%s\nstderr=%s" % (args, r.stdout, r.stderr))
        self.assertNotIn("Traceback", r.stderr)
        return r

    def js(self, *args, rc=0):
        return json.loads(self.cli(*args, rc=rc).stdout)

    def write_plan(self, obj, name="plan.json", raw=None):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(raw if raw is not None else json.dumps(obj, ensure_ascii=False))
        return p

    def table(self):
        with open(self.lockfile, encoding="utf-8") as fh:
            return json.load(fh)

    def write_table(self, obj):
        os.makedirs(os.path.dirname(self.lockfile), exist_ok=True)
        with open(self.lockfile, "w", encoding="utf-8") as fh:
            json.dump(obj, fh)

    def popen(self, *args):
        return subprocess.Popen([sys.executable, SCRIPT] + list(args), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=self.env)

    # ---------- A5：文件锁包住整个事务 ----------
    def test_parallel_disjoint_locks_all_land(self):
        for _ in range(3):
            if os.path.exists(self.lockfile):
                os.unlink(self.lockfile)
            self.cli("init", "--file", self.lockfile)
            ps = [self.popen("lock", "--file", self.lockfile, "--id", "S%d" % i, "--writes", "mod%d/**" % i)
                  for i in range(6)]
            rcs = [p.wait() for p in ps]
            for p in ps:
                p.stdout.close(); p.stderr.close()
            self.assertEqual(rcs, [0] * 6)
            self.assertEqual(sorted(self.table()["locks"]), ["S%d" % i for i in range(6)])

    def test_parallel_overlapping_locks_only_one_wins(self):
        for _ in range(4):
            if os.path.exists(self.lockfile):
                os.unlink(self.lockfile)
            self.cli("init", "--file", self.lockfile)
            ps = [self.popen("lock", "--file", self.lockfile, "--id", "S1", "--writes", "apps/api/**"),
                  self.popen("lock", "--file", self.lockfile, "--id", "S2", "--writes", "apps/api/users.py")]
            rcs = [p.wait() for p in ps]
            for p in ps:
                p.stdout.close(); p.stderr.close()
            self.assertEqual(sorted(rcs), [0, 1])
            self.assertEqual(sorted(self.table()["locks"]), ["S1" if rcs[0] == 0 else "S2"])

    def test_parallel_unlock_and_lock_both_land(self):
        for _ in range(4):
            if os.path.exists(self.lockfile):
                os.unlink(self.lockfile)
            self.cli("init", "--file", self.lockfile)
            self.cli("lock", "--file", self.lockfile, "--id", "S1", "--writes", "a/**")
            ps = [self.popen("unlock", "--file", self.lockfile, "--id", "S1"),
                  self.popen("lock", "--file", self.lockfile, "--id", "S2", "--writes", "b/**")]
            rcs = [p.wait() for p in ps]
            for p in ps:
                p.stdout.close(); p.stderr.close()
            self.assertEqual(rcs, [0, 0])
            self.assertEqual(sorted(self.table()["locks"]), ["S2"])
            self.assertEqual(self.table()["history"][-1]["id"], "S1")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs a FIFO")
    def test_reserve_checks_the_table_as_it_is_after_the_plan_arrives(self):
        # CX-14：render-cards --reserve 等计划输入的时候，另一个 lock 先落了锁；预留不能拿旧表去校验、覆盖掉它
        self.cli("init", "--file", self.lockfile)
        fifo = os.path.join(self.tmp, "plan.fifo")
        os.mkfifo(fifo)
        res = self.popen("render-cards", "--reserve", "--file", self.lockfile, "--plan", fifo)
        deadline = time.time() + 20
        while True:   # 等预留进程打开 FIFO 读端
            try:
                fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
                break
            except OSError:
                if res.poll() is not None or time.time() > deadline:
                    res.kill()
                    self.fail("render-cards 没有去读计划：%s" % res.stderr.read())
                time.sleep(0.02)
        self.cli("lock", "--file", self.lockfile, "--id", "S1", "--writes", "api/")
        os.write(fd, b'[{"id": "S2", "writes": ["api/"]}]')
        os.close(fd)
        out, err = res.communicate(timeout=30)
        self.assertEqual(res.returncode, 1, out + err)
        self.assertIn("write_overlap", out)
        st = self.table()
        self.assertEqual(sorted(st["locks"]), ["S1"])
        self.assertEqual(st["pending"], {})

    def test_without_fcntl_the_transaction_still_runs_and_says_so(self):
        fl = load_module("fl_nofcntl")
        self.cli("init", "--file", self.lockfile)
        fl.fcntl = None
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = fl.main(["lock", "--file", self.lockfile, "--id", "S1", "--writes", "a/**"])
        self.assertEqual(rc, 0)
        self.assertIn("fcntl", err.getvalue())
        self.assertEqual(sorted(self.table()["locks"]), ["S1"])

    # ---------- A5：只允许 init 建表 ----------
    def test_only_init_creates_the_table(self):
        missing = os.path.join(self.tmp, ".hq", "federated-lock.json")   # 少了一个 s
        plan = self.write_plan([{"id": "S1", "writes": ["a/**"]}])
        for args in (["lock", "--file", missing, "--id", "S1", "--writes", "a/**"],
                     ["render-cards", "--reserve", "--file", missing, "--plan", plan],
                     ["render-cards", "--file", missing, "--plan", plan],
                     ["check-plan", "--file", missing, "--plan", plan],
                     ["status", "--file", missing],
                     ["unlock", "--file", missing, "--id", "S1"],
                     ["audit", "--file", missing, "--id", "S1", "--files", "a/x"]):
            r = self.cli(*args, rc=2)
            self.assertIn("init", r.stderr, args)
            self.assertIn(os.path.abspath(missing), r.stderr, args)
            self.assertFalse(os.path.exists(missing), args)
            self.assertFalse(os.path.exists(os.path.dirname(missing)), args)
        self.cli("init", "--file", missing)
        self.assertTrue(os.path.exists(missing))

    # ---------- A5：类型异常时保留原表 ----------
    def test_malformed_table_is_left_untouched(self):
        cases = [
            {"version": 1, "locks": [{"id": "S1", "writes": ["apps/api/**"]}], "pending": {}, "history": []},
            {"version": 1, "locks": {"S1": "apps/api/**"}, "pending": {}, "history": []},
            {"version": 1, "locks": {}, "pending": [], "history": []},
            {"version": 1, "locks": {}, "pending": {}, "history": {}},
            {"version": 1, "hq_exclusive_files": "BOARD.md", "locks": {}},
            {"version": 1, "locks": {"S1": {"id": "S1", "writes": "apps/api/**"}}},
            {"version": 1, "locks": None},
            ["not", "an", "object"],
        ]
        for case in cases:
            self.write_table(case)
            before = open(self.lockfile, encoding="utf-8").read()
            for args in (["lock", "--file", self.lockfile, "--id", "S2", "--writes", "apps/api/users.py"],
                         ["init", "--file", self.lockfile],
                         ["status", "--file", self.lockfile]):
                r = self.cli(*args, rc=2)
                self.assertIn("锁表", r.stderr)
            self.assertEqual(open(self.lockfile, encoding="utf-8").read(), before, case)
        # init --force 是明确的重建出口
        self.cli("init", "--file", self.lockfile, "--force")
        self.assertEqual(self.table()["locks"], {})

    def test_record_with_bad_path_blocks_checks_but_can_be_released(self):
        self.write_table({"version": 1, "locks": {"S1": {"id": "S1", "writes": ["/abs/path"], "convergent": []}},
                          "pending": {}, "history": []})
        r = self.cli("lock", "--file", self.lockfile, "--id", "S2", "--writes", "x/**", rc=2)
        self.assertIn("S1", r.stderr)
        self.assertIn("unlock", r.stderr)
        self.js("unlock", "--file", self.lockfile, "--id", "S1", "--reason", "manual")
        self.js("lock", "--file", self.lockfile, "--id", "S2", "--writes", "x/**")

    # ---------- A5：预留转活跃按编号继承并集 ----------
    def test_conversion_keeps_reserved_convergent_files_and_scope(self):
        self.cli("init", "--file", self.lockfile, "--convergent", "migrations/")
        plan = self.write_plan([{"id": "S1", "tasks": ["T-1"], "writes": ["api/", "src/**/*.ts"],
                                 "convergent": ["migrations/"]}])
        self.cli("render-cards", "--reserve", "--file", self.lockfile, "--plan", plan)
        # 卡片只抄了一部分写界（Markdown 往返把 src/**/*.ts 吃成了 src/*.ts，收敛文件那栏没抄）
        lk = self.js("lock", "--file", self.lockfile, "--id", "S1", "--writes", "api/,src/*.ts")
        self.assertTrue(lk["from_pending"])
        self.assertEqual(lk["lock"]["writes"], ["api/", "src/**/*.ts", "src/*.ts"])
        self.assertEqual(lk["lock"]["convergent"], ["migrations/"])
        self.assertEqual(lk["scope_diff"], {"kept_from_reservation": ["src/**/*.ts", "migrations/"],
                                            "added_by_card": ["src/*.ts"]})
        d = self.js("lock", "--file", self.lockfile, "--id", "S2", "--writes", "tools/**",
                    "--convergent", "migrations/", rc=1)
        self.assertIn("convergent_conflict", [c["type"] for c in d["conflicts"]])
        self.js("lock", "--file", self.lockfile, "--id", "S3", "--writes", "src/app/x.ts", rc=1)
        self.assertTrue(self.js("audit", "--file", self.lockfile, "--id", "S1",
                                "--files", "migrations/v2.sql,src/app/x.ts")["ok"])

    def test_plan_exclusive_list_is_merged_not_replaced(self):
        # B-15、AG-19 第 3 点、Codex 终审：计划带的独占清单只是追加
        self.cli("init", "--file", self.lockfile, "--hq-exclusive", "SECRET")
        with open(os.path.join(self.tmp, "brief.md"), "w", encoding="utf-8") as fh:
            fh.write("## 目标\n改登录页。\n")
        plan = self.write_plan({"repo": "demo", "base_sha": "0123abc", "hq_exclusive_files": ["ADDED"],
                                "batches": [{"id": "P", "writes": ["clean/"], "brief": "brief.md"}]})
        p = self.js("render-prompt", "--file", self.lockfile, "--plan", plan)["prompts"][0]["prompt"]
        forb = [l for l in p.splitlines() if l.startswith("- 禁止修改")][0]
        for name in ("SECRET", "ADDED", ".hq/handoff-hq.md"):
            self.assertIn(name, forb)
        # 预留时计划的独占清单跟着预留走，转成活跃锁、审计时照样生效
        self.cli("render-cards", "--reserve", "--file", self.lockfile, "--plan", plan)
        d = self.js("lock", "--file", self.lockfile, "--id", "P", "--writes", "ADDED", rc=1)
        self.assertEqual([c["type"] for c in d["conflicts"]], ["hq_exclusive_violation"])
        self.js("lock", "--file", self.lockfile, "--id", "P")
        d = self.js("audit", "--file", self.lockfile, "--id", "P", "--files", "clean/a.py,ADDED", rc=1)
        self.assertEqual(d["violations"], [{"file": "ADDED", "reason": "hq_exclusive"}])
        # 别的会话在这个包活着的时候也碰不了它
        d = self.js("lock", "--file", self.lockfile, "--id", "Q", "--writes", "ADDED", rc=1)
        self.assertEqual([c["type"] for c in d["conflicts"]], ["hq_exclusive_violation"])

    # ---------- A5：交接文件默认受保护 ----------
    def test_handoff_file_is_hq_exclusive(self):
        self.cli("init", "--file", self.lockfile)
        d = self.js("lock", "--file", self.lockfile, "--id", "H", "--writes", ".hq/handoff-hq.md", rc=1)
        self.assertEqual([c["type"] for c in d["conflicts"]], ["hq_exclusive_violation"])
        self.cli("init", "--file", self.lockfile, "--handoff-file", "01-orchestrator-handoff.md")
        st = self.js("status", "--file", self.lockfile)
        self.assertIn("01-orchestrator-handoff.md", st["hq_exclusive_files"])
        self.js("lock", "--file", self.lockfile, "--id", "H", "--writes", "01-orchestrator-handoff.md", rc=1)
        # 自定义独占清单不会把交接文件挤掉
        self.cli("init", "--file", self.lockfile, "--hq-exclusive", "BOARD.md")
        self.js("lock", "--file", self.lockfile, "--id", "H", "--writes", "01-orchestrator-handoff.md", rc=1)
        # 旧版本建的锁表（没有 handoff_file 字段）照样保护默认交接文件
        self.write_table({"version": 1, "hq_exclusive_files": [".hq/LEDGER.md", ".hq/federated-locks.json",
                                                                "BOARD.md"],
                          "convergent_files": [], "locks": {}, "history": []})
        self.js("lock", "--file", self.lockfile, "--id", "H", "--writes", ".hq/handoff-hq.md", rc=1)

    # ---------- A7：输入错误统一退出码 2 ----------
    def test_non_finite_numbers_exit_2(self):
        self.cli("init", "--file", self.lockfile)
        for est in ('"inf"', "Infinity", "NaN", '"nan"', "1e999"):
            p = self.write_plan(None, "est.json", raw='[{"id": "S1", "writes": ["a/**"], "est_min": %s}]' % est)
            r = self.cli("check-plan", "--file", self.lockfile, "--plan", p, rc=2)
            self.assertIn("est_min", r.stderr)
        plan = self.write_plan([{"id": "S1", "writes": ["a/**"]}])
        for ttl in ("nan", "inf", "1e9", "-inf"):
            r = self.cli("render-cards", "--reserve", "--file", self.lockfile, "--plan", plan, "--ttl-h", ttl, rc=2)
            self.assertIn("--ttl-h", r.stderr)
        self.assertEqual(self.table()["pending"], {})
        for m in ("nan", "inf"):
            r = self.cli("render-report", "--kind", "sync", "--id", "S1", "--minutes", m, rc=2)
            self.assertIn("--minutes", r.stderr)

    def test_wrong_json_types_in_plan_exit_2(self):
        self.cli("init", "--file", self.lockfile)
        for batch, word in (({"id": "S1", "writes": "Makefile"}, "writes"),
                            ({"id": "S1", "writes": ["a/**"], "tasks": "T-101"}, "tasks"),
                            ({"id": "S1", "writes": ["a/**"], "convergent": {"x": 1}}, "convergent"),
                            ({"id": "S1", "writes": [1, 2]}, "writes")):
            r = self.cli("check-plan", "--file", self.lockfile, "--plan", self.write_plan([batch]), rc=2)
            self.assertIn(word, r.stderr)
        r = self.cli("check-plan", "--file", self.lockfile, "--plan",
                     self.write_plan({"hq_exclusive_files": "BOARD.md", "batches": [{"id": "S1", "writes": ["a/**"]}]}),
                     rc=2)
        self.assertIn("hq_exclusive_files", r.stderr)

    def test_unknown_batch_id_for_render_prompt_exits_2(self):
        with open(os.path.join(self.tmp, "b.md"), "w", encoding="utf-8") as fh:
            fh.write("## 目标\n改。\n")
        plan = self.write_plan({"repo": "r", "base_sha": "abcdef1", "batches": [{"id": "S1", "writes": ["a/**"],
                                                                               "brief": "b.md"}]})
        r = self.cli("render-prompt", "--plan", plan, "--id", "S7", rc=2)
        self.assertIn("S1", r.stderr)

    def test_unexpected_internal_error_is_not_exit_1(self):
        fl = load_module("fl_boom")
        self.cli("init", "--file", self.lockfile)

        def boom(_args):
            raise KeyError("boom")
        fl.cmd_status = boom
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = fl.run(["status", "--file", self.lockfile])
        self.assertEqual(rc, 2)
        self.assertIn("boom", err.getvalue())

    # ---------- A7：找不到锁时说明是哪种情况 ----------
    def test_lock_not_found_says_reserved_expired_released_or_unknown(self):
        self.cli("init", "--file", self.lockfile)
        plan = self.write_plan([{"id": "S1", "writes": ["apps/api/**"]}, {"id": "S2", "writes": ["apps/web/**"]}])
        self.cli("render-cards", "--reserve", "--file", self.lockfile, "--plan", plan, "--pack-id", "p1")
        # 只是预留：审计前要先转成活跃锁
        d = self.js("audit", "--file", self.lockfile, "--id", "S1", "--files", "apps/api/a.py", rc=1)
        self.assertEqual((d["error"], d["state"]), ("lock_not_found", "pending"))
        self.assertIn("lock --file", d["hint"])
        self.assertIn("p1", d["hint"])
        # 已释放：说明什么时候、因为什么释放的
        self.js("lock", "--file", self.lockfile, "--id", "S2")
        self.js("unlock", "--file", self.lockfile, "--id", "S2", "--reason", "done")
        d = self.js("unlock", "--file", self.lockfile, "--id", "S2", rc=1)
        self.assertEqual(d["state"], "released")
        self.assertIn("done", d["hint"])
        d = self.js("audit", "--file", self.lockfile, "--id", "S2", "--files", "apps/web/a.ts", rc=1)
        self.assertEqual(d["state"], "released")
        # 已过期：转不成活跃锁，提示按卡片写界重新 lock
        st = self.table()
        st["pending"]["S1"]["expires_at"] = "2020-01-01T00:00:00Z"
        self.write_table(st)
        d = self.js("audit", "--file", self.lockfile, "--id", "S1", "--files", "apps/api/a.py", rc=1)
        self.assertEqual(d["state"], "expired")
        r = self.cli("lock", "--file", self.lockfile, "--id", "S1", rc=2)
        self.assertIn("过期", r.stderr)
        self.assertIn("--writes", r.stderr)
        d = self.js("audit", "--file", self.lockfile, "--id", "S1", "--files", "apps/api/a.py", rc=1)
        self.assertEqual(d["state"], "expired")
        # 完全没见过：提示核对 ID 和锁表路径
        d = self.js("unlock", "--file", self.lockfile, "--id", "NOPE", rc=1)
        self.assertEqual(d["state"], "unknown")
        self.assertIn(os.path.abspath(self.lockfile), d["hint"])
        # 同一张开工报备贴了两次
        self.js("lock", "--file", self.lockfile, "--id", "S3", "--writes", "lib/**")
        d = self.js("lock", "--file", self.lockfile, "--id", "S3", rc=1)
        self.assertEqual([c["type"] for c in d["conflicts"]], ["duplicate_id"])


if __name__ == "__main__":
    unittest.main()
