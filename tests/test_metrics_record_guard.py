"""Record guards from the 2026-12-15 cross review (items C1 / C2 / C6 of .hq/retro/2026-12-15-cross-review.md).

C1  --check-run only validates: it never rewrites a run file, never fills a version from the installed
    plugin on its own; the start version is written by --start-run when a batch starts, and an existing
    run line is only changed by the explicit, atomic --fill-version.
C2  recorded task lines are compared with what the run declared in both directions (missing / extra /
    unknown), runs with broken records are shown degraded and cannot support a 达到 verdict, and a value
    computed from a field nobody recorded cannot support one either.
C6  a partial line, a second run line or a stale copy read later no longer replaces a record: it is
    quarantined and reported; runs of different projects that share a run_id stay apart.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py")
sys.path.insert(0, os.path.join(ROOT, "skills", "hq", "scripts"))
import metrics  # noqa: E402

with open(os.path.join(ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8") as _fh:
    PLUGIN_VERSION = json.load(_fh)["version"]
OLD = "0.10.6"  # the version the repository's own old runs were recorded under


def task(tid="t1", run_id="r1", **kw):
    """A task line with every key field filled (the shape the main session is asked to write)."""
    t = {"type": "task", "run_id": run_id, "task_id": tid, "kind": "code", "risk": "low", "tier": "T2",
         "model": "sonnet", "effort": "medium", "channel": "A", "verify_level": "code", "verify_evidence": "ok",
         "verify_pass": True, "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
         "review_outcome": "pass", "attempts": 1, "drift": False}
    t.update(kw)
    return t


def run(run_id="r1", **kw):
    r = {"type": "run", "run_id": run_id, "tasks": 1, "integration_pass": True,
         "plugin_version_at_start": PLUGIN_VERSION, "plugin_version": PLUGIN_VERSION}
    r.update(kw)
    return {k: v for k, v in r.items() if v != "__DEL__"}


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def write(self, name, rows):
        p = self.path(name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n" for r in rows))
        return p

    def cli(self, *args, script=SCRIPT, rc=0):
        r = subprocess.run([sys.executable, script] + [str(a) for a in args], capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def rep(self, *args):
        return json.loads(self.cli(*args, "--format", "json").stdout)

    def changelog(self, expr, version=None):
        p = self.path("CHANGELOG.md")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("## v%s\n\n### x\n- **验收判定**：`%s`\n- **状态**：待验证\n" % (version or PLUGIN_VERSION, expr))
        return p

    def verdict(self, expr, *paths, version=None):
        res = json.loads(self.cli(*paths, "--check-changelog", self.changelog(expr, version), "--format", "json").stdout)
        return res[0]


# ---------------------------------------------------------------- C1
class CheckRunReadOnlyTest(Base):
    def old_runs(self):
        """Two runs in the shape of this repository's 2026-11-27 records: only plugin_version, no start version."""
        d = self.path("runs")
        a = self.write("runs/a.jsonl", [task("t%d" % i, "a") for i in range(5)]
                       + [run("a", tasks=5, plugin_version_at_start=OLD, plugin_version=OLD)])
        b = self.write("runs/b.jsonl", [task("t0", "b", review_outcome="rework"), task("t1", "b", review_outcome="rework")]
                       + [task("t%d" % i, "b") for i in range(2, 5)]
                       + [run("b", tasks=5, plugin_version_at_start=None, plugin_version=OLD)])
        return d, a, b

    def test_check_run_leaves_old_runs_byte_identical(self):  # A-01 / AG-04 / CX-20
        d, a, b = self.old_runs()
        before = {p: sha(p) for p in (a, b)}
        for rid in ("a", "b"):
            res = json.loads(self.cli(d, "--check-run", rid, "--format", "json").stdout)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["filled"], {})
        self.assertEqual({p: sha(p) for p in (a, b)}, before)
        self.assertNotIn("已写入", self.cli(d, "--check-run", "b").stdout)
        r = self.rep(d)
        self.assertEqual([(g["key"], g["runs"]) for g in r["by_version"]], [(OLD, 2)])
        self.assertEqual(self.rep(d, "--since-version", PLUGIN_VERSION)["overview"]["runs"], 0)

    def test_changelog_verdict_does_not_flip_after_check_run(self):  # 6 条判定从“样本不足”翻成“未达到”
        d, a, b = self.old_runs()
        expr = "quality.overall.drift_rate <= 0.5 n>=3"
        self.assertEqual(self.verdict(expr, d)["verdict"], "样本不足")
        self.cli(d, "--check-run", "b")
        v = self.verdict(expr, d)
        self.assertEqual((v["verdict"], v["quality_guard"]), ("样本不足", None))

    def test_check_run_never_opens_a_file_for_writing(self):  # A-15: 读全文 → 截断重写
        r = run("r", tasks=1)
        del r["plugin_version_at_start"], r["plugin_version"]
        p = self.write("r.jsonl", [task("t1", "r"), r])
        real_open = open

        def guarded(path, mode="r", *a, **k):
            if any(c in mode for c in "wax+"):
                raise AssertionError("check_run opened %s with mode %r" % (path, mode))
            return real_open(path, mode, *a, **k)

        with mock.patch.object(metrics, "open", guarded, create=True):
            try:
                res = metrics.check_run([p], "r")
            except AssertionError as e:
                self.fail(str(e))
        self.assertEqual(res["filled"], {})

    def test_non_utf8_line_survives_check_run(self):  # A-15(c): 不需要改的行也被 errors=replace 重编码
        p = self.path("gbk.jsonl")
        line = '{"type":"task","run_id":"gbk","task_id":"t1","title":"'.encode() + "修复登录".encode("gbk") + b'","tier":"T1"}\n'
        with open(p, "wb") as fh:
            fh.write(line + b'{"type":"run","run_id":"gbk","tasks":1}\n')
        before = sha(p)
        self.cli(p, "--check-run", "gbk", rc=1)
        self.assertEqual(sha(p), before)

    def test_run_without_any_version_is_reported_not_stamped(self):  # 无版本的旧 run 也被盖成当前版本
        r = run("old", tasks=1, started_at="2026-12-01T10:00:00Z")
        del r["plugin_version_at_start"], r["plugin_version"]
        p = self.write("old.jsonl", [task("t1", "old"), r])
        before = sha(p)
        res = json.loads(self.cli(p, "--check-run", "old", "--format", "json", rc=1).stdout)
        self.assertEqual(sha(p), before)
        self.assertEqual(res["filled"], {})
        probs = "\n".join(res["problems"])
        self.assertIn("版本未知", probs)
        self.assertIn("--fill-version", probs)
        self.assertNotIn(PLUGIN_VERSION, self.rep(p)["by_version"][0]["key"])

    def test_one_known_version_is_enough_and_only_reminds(self):
        p = self.write("r.jsonl", [task("t1", "r"), run("r", plugin_version_at_start="__DEL__", plugin_version=OLD)])
        res = json.loads(self.cli(p, "--check-run", "r", "--format", "json").stdout)
        self.assertTrue(res["ok"])
        self.assertTrue(any("plugin_version_at_start" in w for w in res["warnings"]), res["warnings"])

    def test_runs_without_version_are_listed_apart(self):  # 标未知并单列
        self.write("runs/k.jsonl", [task("t1", "k"), run("k")])
        self.write("runs/u.jsonl", [task("t1", "u"), run("u", plugin_version_at_start="__DEL__", plugin_version="unknown")])
        r = self.rep(self.path("runs"))
        self.assertEqual(r["overview"]["runs_without_version"], ["u"])
        self.assertIn("版本未知的 run（1 个）：u", self.cli(self.path("runs")).stdout)


class FillVersionTest(Base):
    def unversioned(self, name="r.jsonl", rid="r", **kw):
        r = run(rid, **kw)
        for k in ("plugin_version_at_start", "plugin_version"):
            if k not in kw:
                del r[k]
        return self.write(name, [task("t1", rid), r])

    def last(self, p):
        with open(p, encoding="utf-8") as fh:
            return json.loads(fh.read().splitlines()[-1])

    def test_explicit_fill_writes_only_the_run_line(self):
        p = self.unversioned()
        with open(p, "rb") as fh:
            first = fh.readline()
        out = self.cli(p, "--check-run", "r", "--fill-version", "0.30.1").stdout
        self.assertIn("plugin_version=0.30.1", out)
        self.assertIn("结论：通过", out)
        rec = self.last(p)
        self.assertEqual((rec["plugin_version_at_start"], rec["plugin_version"]), ("0.30.1", "0.30.1"))
        with open(p, "rb") as fh:
            self.assertEqual(fh.readline(), first)  # the task line is untouched, byte for byte
        self.assertEqual(os.listdir(self.tmp), ["r.jsonl"])  # no temp file left behind

    def test_fill_never_overwrites_or_contradicts_a_recorded_version(self):  # 版本不互相回填、来源确定才补
        p = self.unversioned(plugin_version=OLD)  # an old run: ended under 0.10.6, start version not recorded
        before = sha(p)
        res = json.loads(self.cli(p, "--check-run", "r", "--fill-version", PLUGIN_VERSION, "--format", "json").stdout)
        self.assertEqual(res["filled"], {})
        self.assertEqual(sha(p), before)
        self.assertTrue(any("不补" in w for w in res["warnings"]), res["warnings"])
        # both recorded: nothing to do, nothing written
        q = self.write("q.jsonl", [task("t1", "q"), run("q", plugin_version_at_start=OLD, plugin_version=OLD)])
        before = sha(q)
        self.assertEqual(json.loads(self.cli(q, "--check-run", "q", "--fill-version", PLUGIN_VERSION,
                                             "--format", "json").stdout)["filled"], {})
        self.assertEqual(sha(q), before)

    def test_fill_version_must_parse_and_needs_check_run(self):
        p = self.unversioned()
        self.assertIn("X.Y.Z", self.cli(p, "--check-run", "r", "--fill-version", "latest", rc=2).stderr)
        self.assertIn("requires --check-run", self.cli(p, "--fill-version", "0.30.1", rc=2).stderr)
        self.assertIn("requires --check-run", self.cli(p, "--task-ids", "t1", rc=2).stderr)

    def test_failed_write_leaves_the_original_intact(self):  # A-15: 截断之后进程中断 → 0 字节
        p = self.unversioned()
        before = sha(p)
        with mock.patch.object(metrics.os, "replace", side_effect=OSError("disk full")):
            res = metrics.check_run([p], "r", fill_version="0.30.1")
        self.assertEqual(sha(p), before)
        self.assertFalse(res["ok"])
        self.assertEqual(res["filled"], {})
        self.assertEqual(os.listdir(self.tmp), ["r.jsonl"])

    def test_line_appended_during_the_rewrite_is_not_lost(self):  # A-15: 读完之后、重写之前有人追加一行
        p = self.unversioned(tasks=2)
        late = json.dumps(task("t2", "r")) + "\n"
        real = metrics.tempfile.mkstemp

        def racing(*a, **k):  # another session appends between our read and our replace
            with open(p, "a", encoding="utf-8") as fh:
                fh.write(late)
            return real(*a, **k)

        with mock.patch.object(metrics.tempfile, "mkstemp", racing):
            res = metrics.check_run([p], "r", fill_version="0.30.1")
        with open(p, encoding="utf-8") as fh:
            self.assertIn(late, fh.read())
        self.assertEqual(res["filled"], {})
        self.assertFalse(res["ok"])
        self.assertEqual(os.listdir(self.tmp), ["r.jsonl"])


class StartRunTest(Base):
    def test_start_run_records_the_installed_version_once(self):  # 起始版本在运行开始时由脚本写
        d = self.path("runs")
        out = self.cli(d, "--start-run", "20261215-0900-x").stdout
        self.assertIn("plugin_version_at_start=%s" % PLUGIN_VERSION, out)
        p = os.path.join(d, "20261215-0900-x.jsonl")
        with open(p, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1)
        rec = json.loads(lines[0])
        self.assertEqual((rec["type"], rec["run_id"], rec["plugin_version_at_start"]), ("run", "20261215-0900-x", PLUGIN_VERSION))
        self.assertIsNotNone(metrics.parse_ts(rec["started_at"]))
        self.assertNotIn("plugin_version", rec)  # the produced version is only known at the end
        before = sha(p)
        self.cli(d, "--start-run", "20261215-0900-x", rc=1)  # already started: not written twice
        self.assertEqual(sha(p), before)
        # the closing run line repeats the start fields (a complete revision): one run, start version kept
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(task("t1", "20261215-0900-x")) + "\n")
            fh.write(json.dumps(dict(rec, tasks=1, integration_pass=True, plugin_version=PLUGIN_VERSION)) + "\n")
        self.assertIn("结论：通过", self.cli(d, "--check-run", "20261215-0900-x").stdout)
        self.assertEqual([(g["key"], g["runs"]) for g in self.rep(d)["by_version"]], [(PLUGIN_VERSION, 1)])

    def test_start_run_refuses_a_run_that_already_has_records(self):  # 不是开始时刻，来源不确定
        p = self.write("runs/r.jsonl", [task("t1", "r")])
        before = sha(p)
        out = self.cli(self.path("runs"), "--start-run", "r", rc=1).stdout
        self.assertIn("已有记录", out)
        self.assertEqual(sha(p), before)

    def test_start_run_rejects_ids_that_are_not_a_file_name(self):
        d = self.path("runs")
        for bad in ("../x", "a/b", "", "."):
            self.assertIn("cannot be used as a file name", self.cli(d, "--start-run", bad, rc=2).stderr, bad)
        self.assertFalse(os.path.exists(self.path("x.jsonl")))

    def test_start_run_without_an_installed_version_writes_nothing(self):
        bare = self.path("bare", "skills", "hq", "scripts")
        os.makedirs(bare)
        shutil.copy(SCRIPT, bare)
        d = self.path("runs")
        out = self.cli(d, "--start-run", "r", script=os.path.join(bare, "metrics.py"), rc=1).stdout
        self.assertIn("找不到已安装版本", out)
        self.assertFalse(os.path.exists(os.path.join(d, "r.jsonl")))


# ---------------------------------------------------------------- C2
class RecordCountTest(Base):
    def test_extra_lines_are_counted_not_reported_as_zero_missing(self):  # AG-08 #3：声明 10 条实有 16 条
        p = self.write("ov.jsonl", [task("t%d" % i, "ov") for i in range(16)] + [run("ov", tasks=10)])
        r = self.rep(p)
        o = r["overview"]
        self.assertEqual((o["missing_task_records"], o["extra_task_records"], o["unknown_task_records"]), (0, 6, 0))
        self.assertEqual(o["runs_with_record_issues"], ["ov"])
        e = r["efficiency"][0]
        self.assertEqual((e["declared_tasks"], e["missing_records"], e["extra_records"], e["record_issues"]),
                         (10, 0, 6, ["extra_records"]))
        md = self.cli(p).stdout
        self.assertIn("| 缺记录任务数 | 多记录任务数 | 未核对任务数 |", md)
        self.assertIn("记录异常", md)

    def test_changelog_cannot_be_met_when_counts_disagree_either_way(self):  # A-16 / CX-21：声明 6/5/4，实有 5
        got = []
        for n in (6, 5, 4):
            p = self.write("c%d.jsonl" % n, [task("t%d" % i, "c") for i in range(5)] + [run("c", tasks=n)])
            v = self.verdict("overview.missing_task_records <= 0", p)
            got.append(v["verdict"])
            if n == 4:
                self.assertIn("记录异常", v["criteria"][0]["note"])
        self.assertEqual(got, ["未达到", "达到", "样本不足"])
        # the over-count itself can be asked for, and fails on its own value
        p = self.write("c4.jsonl", [task("t%d" % i, "c") for i in range(5)] + [run("c", tasks=4)])
        self.assertEqual(self.verdict("overview.extra_task_records <= 0", p)["verdict"], "未达到")
        # every declared line missing: still sized by what the run declared, so it is 未达到 and not 样本不足
        p = self.write("c0.jsonl", [run("c", tasks=3)])
        v = self.verdict("overview.missing_task_records <= 0", p)
        self.assertEqual((v["criteria"][0]["value"], v["criteria"][0]["n"], v["verdict"]), (3, 3, "未达到"))

    def test_unrelated_criterion_is_not_met_on_a_run_with_missing_lines(self):  # 异常批次暂停用于校准
        p = self.write("m.jsonl", [task("t%d" % i, "m") for i in range(4)] + [run("m", tasks=6)])
        v = self.verdict("quality.overall.drift_rate <= 0.1 n>=3", p)
        self.assertEqual(v["verdict"], "样本不足")
        self.assertIn("m 缺 2 条", v["criteria"][0]["note"])
        ok = self.write("ok.jsonl", [task("t%d" % i, "ok") for i in range(4)] + [run("ok", tasks=4)])
        self.assertEqual(self.verdict("quality.overall.drift_rate <= 0.1 n>=3", ok)["verdict"], "达到")

    def test_value_from_an_unrecorded_field_cannot_be_met(self):  # CX-21：issues 覆盖 0% 也判“达到”
        sparse = [{"type": "task", "run_id": "s", "task_id": str(i), "verify_level": "code"} for i in range(5)]
        p = self.write("s.jsonl", sparse + [run("s", tasks=5)])
        for expr in ("by_verify_level[key=code].escaped_major <= 0 n>=5", "quality.overall.rework_rate <= 0.2 n>=5",
                     "quality.overall.avg_issues_user <= 0 n>=5"):
            v = self.verdict(expr, p)
            self.assertEqual(v["verdict"], "样本不足", expr)
            self.assertIn("数据不足", v["criteria"][0]["note"])
        # the same criteria on fully recorded tasks are met
        full = self.write("f.jsonl", [task("t%d" % i, "f") for i in range(5)] + [run("f", tasks=5)])
        for expr in ("by_verify_level[key=code].escaped_major <= 0 n>=5", "quality.overall.rework_rate <= 0.2 n>=5"):
            self.assertEqual(self.verdict(expr, full)["verdict"], "达到", expr)

    def trim(self, declared=6):
        """The shape of 20261127-1520-trim: 6 tasks in the ledger, 4 lines recorded."""
        rows = [task(t, "trim", est_min=10, actual_min=10) for t in ("p1", "p2", "p4", "p5")]
        return self.write("trim.jsonl", rows + [run("trim", tasks=declared, wall_min=50, critical_path_min=20, max_concurrency=2)])

    def test_missing_lines_degrade_coverage_and_speedup(self):  # CX-32：缺 2/6，耗时覆盖仍是 100%，加速比照常显示
        p = self.trim()
        r = self.rep(p)
        e = r["efficiency"][0]
        self.assertEqual((e["tasks"], e["declared_tasks"], e["missing_records"]), (4, 6, 2))
        self.assertAlmostEqual(e["actual_cov"], 4 / 6)
        self.assertEqual(e["record_issues"], ["missing_records"])
        self.assertAlmostEqual(e["speedup"], 0.8)  # still computed from what was recorded, but marked
        sig = [s["message"] for s in r["signals"] if s["scope"] == "run trim"]
        self.assertFalse(any("并行加速比" in m for m in sig), sig)
        self.assertTrue(any("记录异常" in m and "不用于校准" in m for m in sig), sig)
        md = self.cli(p).stdout
        row = next(x for x in md[md.index("## 4. 效率"):].splitlines() if x.startswith("| trim |"))
        self.assertIn("4（应有 6）", row)
        self.assertIn("0.80（记录异常）", row)
        # the complete run still gets its ordinary signal
        full = self.write("full.jsonl", [task("p%d" % i, "full", est_min=10, actual_min=10) for i in range(4)]
                          + [run("full", tasks=4, wall_min=50, critical_path_min=20, max_concurrency=2)])
        self.assertTrue(any("并行加速比" in s["message"] for s in self.rep(full)["signals"]))

    def test_run_with_missing_lines_gives_no_shard_signal(self):  # 缺行时分片比率同样暂停用于校准
        def shards(declared):
            rows = [{"type": "task", "run_id": "sh", "task_id": "s%d" % i, "shard_group": "patrol", "units_planned": 150,
                     "units_actual": 150, "unit_min_est": 1.0, "overhead_min": 8, "actual_min": a}
                    for i, a in enumerate((150, 160, 240, 150))]
            return self.write("sh%d.jsonl" % declared, rows + [{"type": "run", "run_id": "sh", "wall_min": 245, "tasks": declared,
                                                               "max_concurrency": 4, "concurrency_limit": 20}])
        has = lambda p: any("并发利用率" in s["message"] for s in self.rep(p)["signals"])
        self.assertTrue(has(shards(4)))
        self.assertFalse(has(shards(6)))

    def test_runs_that_declare_nothing_are_unknown_not_complete(self):  # 缺、多、未知分列
        self.write("u/a.jsonl", [task("t%d" % i, "a") for i in range(3)])  # no run line
        self.write("u/b.jsonl", [task("t%d" % i, "b") for i in range(2)] + [run("b", tasks=None)])
        self.write("u/c.jsonl", [task("t%d" % i, "c") for i in range(4)] + [run("c", tasks=4)])
        o = self.rep(self.path("u"))["overview"]
        self.assertEqual((o["missing_task_records"], o["extra_task_records"], o["unknown_task_records"],
                          o["checked_task_records"]), (0, 0, 5, 4))
        self.assertEqual(o["runs_with_record_issues"], [])
        # the criterion is sized by the lines that could be compared, not by all tasks
        v = self.verdict("overview.missing_task_records <= 0 n>=5", self.path("u"))
        self.assertEqual((v["criteria"][0]["n"], v["verdict"]), (4, "样本不足"))

    def test_check_run_compares_ids_with_an_independent_list(self):  # A-16：把 run 行的数字改小就能过
        p = self.trim(declared=4)  # the count was lowered to match the 4 lines that exist
        res = json.loads(self.cli(p, "--check-run", "trim", "--format", "json").stdout)
        self.assertTrue(res["ok"])
        self.assertTrue(any("--task-ids" in w for w in res["warnings"]), res["warnings"])
        res = json.loads(self.cli(p, "--check-run", "trim", "--task-ids", "p1,p2,p3,p4,p5,p6", "--format", "json", rc=1).stdout)
        self.assertEqual((res["records"]["missing_ids"], res["records"]["extra_ids"], res["records"]["basis"]), (["p3", "p6"], [], "ids"))
        self.assertEqual((res["records"]["missing"], res["records"]["extra"], res["records"]["unknown"]), (2, 0, 0))
        self.assertIn("p3、p6", "\n".join(res["problems"]))
        ids = self.path("ids.txt")
        with open(ids, "w", encoding="utf-8") as fh:
            fh.write("p1\np2\n# the two that were never recorded\np4\n")
        res = json.loads(self.cli(p, "--check-run", "trim", "--task-ids", "@" + ids, "--format", "json", rc=1).stdout)
        self.assertEqual((res["records"]["missing_ids"], res["records"]["extra_ids"]), ([], ["p5"]))
        arr = self.path("ids.json")
        with open(arr, "w", encoding="utf-8") as fh:
            json.dump(["p1", "p2", "p4", "p5"], fh)
        self.assertTrue(json.loads(self.cli(p, "--check-run", "trim", "--task-ids", "@" + arr, "--format", "json").stdout)["ok"])
        self.assertIn("no task ids given", self.cli(p, "--check-run", "trim", "--task-ids", " , ", rc=2).stderr)
        # a line without task_id cannot be matched against the list: unknown, not silently fine
        q = self.write("q.jsonl", [task("a", "q"), {"type": "task", "run_id": "q", "tier": "T1"}, run("q", tasks=2)])
        res = json.loads(self.cli(q, "--check-run", "q", "--task-ids", "a", "--format", "json", rc=1).stdout)
        self.assertEqual(res["records"]["unknown"], 1)


# ---------------------------------------------------------------- C6
class RecordMergeTest(Base):
    def quality(self, *paths):
        r = self.rep(*paths)
        q = r["quality"]["overall"]
        return r, (q["drift_rate"], q["rework_rate"], q["major_issues"])

    def test_partial_line_does_not_replace_the_full_record(self):  # A-04：漂移、返工、major 归零且校验通过
        full = task("t1", tier="T3", model="opus", risk="med", attempts=3, review_outcome="rework", drift=True,
                    issues={"review": 5, "integration": 1, "user": 0, "severity_max": "major"})
        p = self.write("r1.jsonl", [full, task("t2"), run(tasks=2)])
        r0, q0 = self.quality(p)
        self.assertEqual(q0, (0.5, 0.5, 1))
        with open(p, "a", encoding="utf-8") as fh:
            fh.write('{"type":"task","run_id":"r1","task_id":"t1","issues":{"user":1},"followups":[{"desc":"补并发用例","fixed_in":null}]}\n')
        r, q = self.quality(p)
        self.assertEqual(q, q0)
        self.assertEqual(r["overview"]["tasks"], 2)
        self.assertEqual(sorted(g["key"] for g in r["by_tier"]), ["T2", "T3"])
        self.assertEqual(r["overview"]["quarantined_records"], 1)
        x = r["quarantine"][0]
        self.assertEqual((x["run_id"], x["type"], x["task_id"], x["kind"], x["line"]), ("r1", "task", "t1", "partial", 4))
        self.assertIn("tier", x["fields"])
        self.assertIn("隔离", self.cli(p).stdout)
        res = json.loads(self.cli(p, "--check-run", "r1", "--format", "json", rc=1).stdout)
        self.assertIn("残缺行", "\n".join(res["problems"]))

    def test_note_only_line_does_not_wipe_the_record(self):  # Codex 终审 patch1：仅改备注的行
        o = {"type": "task", "run_id": "r", "task_id": "a", "drift": True, "review_outcome": "rework",
             "issues": {"review": 1, "severity_max": "major"}}
        p = self.write("patch.jsonl", [o, run("r"), {"type": "task", "run_id": "r", "task_id": "a", "notes": "x"}])
        r, q = self.quality(p)
        self.assertEqual(q, (1.0, 1.0, 1))
        self.assertEqual(r["overview"]["quarantined_records"], 1)

    def test_complete_revision_in_the_same_file_still_replaces(self):  # 完整修订仍按追加顺序生效
        first = task("t1", review_outcome="rework", attempts=2)
        p = self.write("r1.jsonl", [first, dict(first, review_outcome="pass", notes="复审通过"), run()])
        r, q = self.quality(p)
        self.assertEqual(q[1], 0.0)
        self.assertEqual((r["overview"]["tasks"], r["overview"]["quarantined_records"]), (1, 0))
        # a "revision" that blanks a value the record had is not complete
        p = self.write("r2.jsonl", [dict(first, run_id="r2"), dict(first, run_id="r2", review_outcome=None), run("r2")])
        r, q = self.quality(p)
        self.assertEqual((q[1], r["overview"]["quarantined_records"]), (1.0, 1))

    def test_what_counts_as_keeping_a_value(self):
        first = task("t1", notes="", tier_changes=[], followups=[{"desc": "补用例", "fixed_in": None}], drift=False)
        # empty fields may be left out of a revision: they carried nothing
        rev = {k: v for k, v in first.items() if k not in ("notes", "tier_changes")}
        p = self.write("r1.jsonl", [first, dict(rev, review_outcome="rework"), run()])
        r, q = self.quality(p)
        self.assertEqual((q[1], r["overview"]["quarantined_records"]), (1.0, 0))
        # but emptying a list or dropping a recorded false is losing a value: the open follow-up must not vanish
        for name, later in (("e.jsonl", dict(first, followups=[])), ("f.jsonl", {k: v for k, v in first.items() if k != "drift"})):
            p = self.write(name, [first, dict(later, review_outcome="rework"), run()])
            r, q = self.quality(p)
            self.assertEqual((q[1], r["followups"]["open"], r["overview"]["quarantined_records"]), (0.0, 1, 1), name)

    def test_partial_line_in_another_file_never_outranks_the_full_record(self):
        full = task("t1", review_outcome="rework")
        part = {"type": "task", "run_id": "r1", "task_id": "t1", "review_outcome": "pass"}
        a, b = self.write("a/r1.jsonl", [full, run()]), self.write("b/r1.jsonl", [part])
        for order in ((a, b), (b, a)):
            r, q = self.quality(*order)
            self.assertEqual((q[1], r["overview"]["quarantined_records"], r["quarantine"][0]["file"]), (1.0, 1, b), order)

    def test_mistyped_project_on_one_task_line_does_not_split_the_run(self):
        p = self.write("r1.jsonl", [task("t1", project="demo"), task("t2", project="dmeo"), run(tasks=2, project="demo")])
        o = self.rep(p)["overview"]
        self.assertEqual((o["runs"], o["tasks"], o["run_id_collisions"]), (1, 2, []))

    def test_second_run_line_does_not_replace_the_first(self):  # A-20：两条 run 行只认最后一条
        start = {"type": "run", "run_id": "r1", "project": "demo", "goal": "g", "started_at": "2026-12-01T10:00:00Z",
                 "plugin_version_at_start": "0.24.5"}
        end = {"type": "run", "run_id": "r1", "ended_at": "2026-12-01T11:00:00Z", "wall_min": 60, "tasks": 1,
               "integration_pass": True, "plugin_version": "0.24.6"}
        p = self.write("r1.jsonl", [start, task(), end])
        r = self.rep(p)
        self.assertEqual(r["overview"]["time_from"], "2026-12-01T10:00:00Z")
        self.assertEqual([(g["key"], g["runs"]) for g in r["by_version"]], [("0.24.5", 1)])
        self.assertEqual(self.rep(p, "--project", "demo")["overview"]["runs"], 1)
        self.assertEqual([(x["type"], x["kind"]) for x in r["quarantine"]], [("run", "partial")])
        before = sha(p)
        res = json.loads(self.cli(p, "--check-run", "r1", "--format", "json", rc=1).stdout)
        self.assertIn("run 行", "\n".join(res["problems"]))
        self.assertEqual(sha(p), before)

    def corrected_and_stale(self):
        """Step 9 writes the run to two places; later the project copy is corrected in place."""
        old = [task(followups=[{"desc": "补用例", "fixed_in": None}], project="demo"), run(project="demo")]
        new = [task(followups=[{"desc": "补用例", "fixed_in": "0.24.7"}], project="demo", review_outcome="rework",
                    issues={"review": 0, "integration": 0, "user": 2, "severity_max": "none"}), run(project="demo")]
        return (self.write("project/.hq/runs/r1.jsonl", new), self.write("home/.claude/hq/runs/r1.jsonl", old))

    def test_stale_copy_read_later_does_not_override_the_correction(self):  # A-02 / CX-23：后读覆盖先读
        proj, home = self.corrected_and_stale()
        r = self.rep(proj, home)  # the order /hq-retro step 1 uses: project records first
        q = r["quality"]["overall"]
        self.assertEqual((r["overview"]["runs"], r["overview"]["tasks"]), (1, 1))
        self.assertEqual((q["rework_rate"], q["avg_issues_user"]), (1.0, 2.0))
        self.assertEqual((r["followups"]["open"], r["followups"]["fixed"]), (0, 1))
        x = r["quarantine"]
        self.assertEqual([(i["type"], i["task_id"], i["kind"]) for i in x], [("task", "t1", "conflict")])
        self.assertEqual((x[0]["kept_file"], x[0]["file"]), (proj, home))
        self.assertIn("review_outcome", x[0]["fields"])
        # the other order cannot know which copy is right either: it must say so instead of silently picking
        self.assertEqual(self.rep(home, proj)["overview"]["quarantined_records"], 1)
        md = self.cli(proj, home).stdout
        self.assertIn("冲突", md)
        self.assertIn("不一致", "\n".join(json.loads(self.cli(proj, home, "--check-run", "r1", "--format", "json", rc=1).stdout)["problems"]))

    def test_copy_that_only_adds_fields_wins_in_any_order(self):  # 已补版本的 run 行不被旧副本盖掉
        base = run(project="demo", plugin_version_at_start="__DEL__", plugin_version="__DEL__")
        a = self.write("a/r1.jsonl", [task(project="demo"), dict(base, plugin_version_at_start="0.24.6", plugin_version="0.24.6")])
        b = self.write("b/r1.jsonl", [task(project="demo"), base])
        for order in ((a, b), (b, a)):
            r = self.rep(*order)
            self.assertEqual([(g["key"], g["runs"]) for g in r["by_version"]], [("0.24.6", 1)], order)
            self.assertEqual(r["overview"]["quarantined_records"], 0)

    def test_backfilled_followup_is_not_a_conflict_with_the_older_copy(self):  # schema: 修好后回填 fixed_in
        old = task(followups=[{"desc": "补用例", "fixed_in": None}], flags=["rate_limited"], tier_changes=[])
        new = dict(old, followups=[{"desc": "补用例", "fixed_in": "0.24.7"}, {"desc": "补文档", "fixed_in": None}],
                   flags=["rate_limited", "escalation:noop"], tier_changes=[{"from": "T2", "to": "T3", "reason": "卡住"}])
        a, b = self.write("project/r1.jsonl", [new, run()]), self.write("home/r1.jsonl", [old, run()])
        for order in ((a, b), (b, a)):
            r = self.rep(*order)
            self.assertEqual((r["followups"]["fixed"], r["followups"]["open"], r["adjust"]["escalated"],
                              r["overview"]["quarantined_records"]), (1, 1, 1, 0), order)
        # an item that changed, or a list that got shorter, is still a conflict
        c = self.write("other/r1.jsonl", [dict(old, followups=[{"desc": "改了描述", "fixed_in": None}]), run()])
        self.assertEqual(self.rep(b, c)["overview"]["quarantined_records"], 1)

    def test_appended_revision_wins_over_an_older_copy_in_any_order(self):
        v1 = task(review_outcome="pass")
        v2 = dict(v1, review_outcome="rework", notes="用户反馈后改判")
        live = self.write("live/r1.jsonl", [v1, run(), v2])
        archive = self.write("archive/r1.jsonl", [v1, run()])
        for order in ((live, archive), (archive, live)):
            r = self.rep(*order)
            self.assertEqual((r["quality"]["overall"]["rework_rate"], r["overview"]["quarantined_records"]), (1.0, 0), order)

    def test_same_run_id_in_two_projects_stays_apart(self):  # CX-23 / Codex 终审 c6：混入项目 B 后筛 A 为 0 批
        def gen(name, project, user):
            return self.write(name, [{"type": "run", "run_id": "same", "tasks": 1, "project": project},
                                     {"type": "task", "run_id": "same", "task_id": "t", "project": project,
                                      "issues": {"user": user, "severity_max": "major" if user else "none"}}])
        a, b = gen("feedback.jsonl", "A", 1), gen("other.jsonl", "B", 0)
        for order in ((a, b), (b, a)):
            r = self.rep(*order, "--project", "A")
            self.assertEqual((r["overview"]["runs"], r["quality"]["overall"]["major_issues"]), (1, 1), order)
        r = self.rep(a, b)
        self.assertEqual((r["overview"]["runs"], r["overview"]["tasks"], r["overview"]["quarantined_records"]), (2, 2, 0))
        self.assertEqual(sorted(x["run_id"] for x in r["quality"]["per_run"]), ["A/same", "B/same"])
        self.assertEqual(r["overview"]["run_id_collisions"], [{"run_id": "same", "projects": ["A", "B"]}])
        self.assertIn("重名", self.cli(a, b).stdout)

    def test_check_run_on_a_shared_run_id_needs_the_project(self):
        rows = lambda project: [task("t", "same", project=project), run("same", project=project)]
        a, b = self.write("a/same.jsonl", rows("A")), self.write("b/same.jsonl", rows("B"))
        out = self.cli(a, b, "--check-run", "same", rc=1).stdout
        self.assertIn("重名", out)
        self.assertIn("--project", out)
        self.assertIn("结论：通过", self.cli(a, b, "--check-run", "same", "--project", "A").stdout)

    def test_identical_copies_still_count_once(self):
        rows = [task("t1"), task("t2"), run(tasks=2)]
        a, b = self.write("a/r1.jsonl", rows), self.write("b/r1.jsonl", rows)
        r = self.rep(a, b)
        self.assertEqual((r["overview"]["runs"], r["overview"]["tasks"], r["overview"]["quarantined_records"],
                          r["overview"]["missing_task_records"]), (1, 2, 0, 0))

    def test_quarantined_record_blocks_a_met_verdict(self):
        proj, home = self.corrected_and_stale()
        v = self.verdict("quality.overall.drift_rate <= 0.5 n>=1", proj, home)
        self.assertEqual(v["verdict"], "样本不足")
        self.assertIn("隔离", v["criteria"][0]["note"])

    def test_anonymized_export_keeps_counts_only(self):
        proj, home = self.corrected_and_stale()
        out = self.cli(proj, home, "--export-anon", "--raw").stdout
        o = json.loads(out)
        self.assertEqual(o["summary"]["overview"]["quarantined_records"], 1)
        self.assertEqual([(x["type"], x["kind"]) for x in o["summary"]["quarantine"]], [("task", "conflict")])
        for secret in (self.tmp, "r1.jsonl", "补用例", "demo"):
            self.assertNotIn(secret, out)


if __name__ == "__main__":
    unittest.main()
