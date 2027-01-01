"""2026-12-27 监控审核：用 78 个真实 run 核对“日志能不能反映实际”后补的回归用例。

- 返工率上升时，护栏把同一窗口里的每条改动都判“未达到”，记录变全、换宿主也算“变差”；
- 没填的漂移、用户纠正按“没有”计，model=inherit 按“有模型”计，报告因此偏乐观；
- 收口之后才发现的问题、用户事后的纠正没有登记入口，漏网 major 永远是 0；
- 审核记录文件在盘上，手填的数却更小；直接合入默认分支的任务一直算“未集成”；
- 同一台机器上几份 hq 版本不同，记录里的版本来回跳；复盘报告留在云端容器里，容器回收就没了。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "hq", "scripts")
sys.path.insert(0, SCRIPTS)
import metrics  # noqa: E402

RID = "20261227-1000-demo"


def runs_of(spec):
    """{version: [task fields, …]} -> the runs dict of metrics.load()."""
    return {v: {"run": {"plugin_version": v, "plugin_version_at_start": v}, "merges": [],
                "tasks": [dict({"task_id": "t%d" % i, "kind": "code"}, **t) for i, t in enumerate(ts)]}
            for v, ts in spec.items()}


def t(outcome="pass", host="claude-code", **kw):
    return dict({"review_outcome": outcome, "host": host}, **kw)


class GuardComparesLikeWithLike(unittest.TestCase):
    def test_compares_only_the_shared_host(self):
        # the new host reworks more; on the host both sides share nothing changed
        g = metrics.quality_guard(runs_of({
            "0.1.0": [t()] * 10 + [t("rework")] * 2,
            "0.2.0": [t()] * 10 + [t("rework")] * 2 + [t("rework", "antigravity")] * 20}), "0.2.0", None)
        self.assertIsNone(g)

    def test_a_rise_on_the_shared_host_still_counts(self):
        g = metrics.quality_guard(runs_of({
            "0.1.0": [t()] * 10 + [t(host="codex")] * 5,
            "0.2.0": [t("rework")] * 10}), "0.2.0", None)
        self.assertTrue(g["strong"], g)
        self.assertEqual(g["before"][:2], [0, 10])
        self.assertIn("只比共同宿主 claude-code", g["text"])

    def test_too_few_tasks_on_the_shared_host_needs_a_person(self):
        g = metrics.quality_guard(runs_of({
            "0.1.0": [t()] * 2 + [t(host="codex")] * 10,
            "0.2.0": [t("rework")] * 12}), "0.2.0", None)
        self.assertFalse(g["strong"], g)
        self.assertIn("人工核对", g["text"])

    def test_better_round_recording_is_not_more_rework(self):
        # every task needed two rounds on both sides, but only 1 in 10 recorded it before
        g = metrics.quality_guard(runs_of({
            "0.1.0": [t()] * 9 + [t(review_rounds=2)],
            "0.2.0": [t(review_rounds=2)] * 10}), "0.2.0", None)
        self.assertIsNone(g)


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.runs = os.path.join(self.tmp, ".hq", "runs")
        os.makedirs(self.runs)

    def path(self, *p):
        return os.path.join(self.tmp, *p)

    def write(self, rel, text):
        p = self.path(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def write_runs(self, runs):
        for v, r in runs.items():
            rows = [dict(x, type="task", run_id=v) for x in r["tasks"]]
            rows.append(dict(r["run"], type="run", run_id=v, tasks=len(rows)))
            self.write(".hq/runs/%s.jsonl" % v, "".join(json.dumps(x) + "\n" for x in rows))

    def metrics(self, *args, rc=0):
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "metrics.py"), self.runs, *args],
                           capture_output=True, text=True, cwd=self.tmp)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r.stdout

    def rec(self, cmd, *extra, doc=None, rc=0, cwd=None):
        args = [sys.executable, os.path.join(SCRIPTS, "record.py"), cmd, "--runs", self.runs, "--run", RID, *extra]
        if doc is not None:
            args += ["--file", "-"]
        r = subprocess.run(args, capture_output=True, text=True, cwd=cwd or self.tmp,
                           input=json.dumps(doc) if doc is not None else None)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return json.loads(r.stdout) if r.stdout.strip().startswith("{") else r.stdout + r.stderr

    def register(self, *tids, rc=0, repo=None, **kw):
        tasks = [dict({"task_id": x, "title": x, "kind": "code", "risk": "low", "tier": "T2", "channel": "A",
                       "model": "opus", "effort": "medium", "verify_level": "code", "owns": ["src/**"],
                       "acceptance": "x"}, **kw) for x in tids]
        return self.rec("register", *(["--repo", repo] if repo else []), rc=rc,
                        doc={"project": "demo", "host": "claude-code", "base": "main", "tasks": tasks})

    def judgement(self, tid, **kw):
        j = {"task_id": tid, "verify_pass": True, "verify_evidence": "unittest ok", "review_outcome": "pass",
             "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
             "user_corrections": 0, "drift": False}
        j.update(kw)
        return j

    def row(self, tid, run=RID):
        runs, _ = metrics.load([os.path.join(self.runs, run + ".jsonl")])
        return next(x for x in runs[run]["tasks"] if x["task_id"] == tid)


ENTRY = ("### %s\n- **验收判定**：`quality.overall.n >= 1 n>=5`\n- **验证方式**：指标\n- **状态**：%s\n\n")


class SharedWindowIsNotAttributed(Files):
    def check(self, *entries):
        self.write_runs(runs_of({"0.1.0": [t()] * 10, "0.2.0": [t("rework")] * 10}))
        p = self.write("CHANGELOG.md", "## v0.2.0\n\n" + "".join(ENTRY % e for e in entries))
        res = json.loads(self.metrics("--check-changelog", p, "--format", "json"))
        return {r["title"]: r for r in res}, self.metrics("--check-changelog", p)

    def test_the_only_change_of_a_window_fails(self):
        r, _ = self.check(("甲", "待验证"))
        self.assertEqual(r["甲"]["verdict"], "未达到")

    def test_several_changes_need_a_person(self):
        r, md = self.check(("甲", "待验证"), ("乙", "已验证"))
        self.assertEqual(r["甲"]["verdict"], "待人工核对")
        self.assertFalse(r["甲"]["status_changed"])
        self.assertIsNone(r["甲"]["quality_guard"])
        self.assertIn("同一段有 2 条改动", r["甲"]["quality_watch"])
        self.assertIn("整体返工率上升", md)

    def test_withdrawn_changes_do_not_share_the_blame(self):
        r, _ = self.check(("甲", "待验证"), ("乙", "已撤回"))
        self.assertEqual(r["甲"]["verdict"], "未达到")


class UnfilledIsUnknown(Files):
    def report(self, tasks):
        self.write_runs(runs_of({"0.2.0": tasks}))
        return json.loads(self.metrics("--format", "json")), self.metrics()

    def test_unfilled_drift_is_not_zero_drift(self):
        rep, md = self.report([t(drift=False)] + [t()] * 9)
        self.assertAlmostEqual(rep["coverage"]["fields"]["drift"]["rate"], 0.1)
        line = next(x for x in md.splitlines() if x.startswith("| 总体 |"))
        self.assertIn("| 10 | 数据不足 |", line)
        e = metrics.eval_expr("quality.overall.drift_rate <= 0.1 n>=5", rep)
        self.assertEqual(e["verdict"], "样本不足")

    def test_filled_drift_is_judged(self):
        rep, _ = self.report([t(drift=False)] * 10)
        self.assertEqual(metrics.eval_expr("quality.overall.drift_rate <= 0.1 n>=5", rep)["verdict"], "达到")

    def test_unfilled_user_corrections_are_shown(self):
        _, md = self.report([t(user_corrections=0)] * 2 + [t()] * 8)
        self.assertIn("用户纠正次数只有 2/10 条任务填了", md)

    def test_inherit_is_not_a_model(self):
        rep, _ = self.report([t(model="inherit")] * 9 + [t(model="opus")])
        self.assertAlmostEqual(rep["coverage"]["fields"]["model"]["rate"], 0.1)
        self.assertIn("model", rep["coverage"]["key_sparse"])

    def test_first_round_severity_by_version(self):
        # what the worker delivered, before any fix: the outcome the later rounds cannot improve
        rep, md = self.report([t("rework", severity_by_round="H1>0", review_rounds=2)] * 3
                              + [t(severity_by_round="L1", review_rounds=1)] * 3 + [t()])
        v = rep["by_version"][0]
        self.assertEqual((v["first_round_major_rate"], v["first_round_n"]), (0.5, 6))
        self.assertIn("首轮 C/H 率", md)


class LateFindings(Files):
    def setUp(self):
        super().setUp()
        self.register("t1")
        self.rec("finish", doc=[self.judgement("t1")])

    def test_late_major_reaches_the_origin_task(self):
        self.rec("late", "--task", "t1", "--stage", "integration", "--severity", "major", "--note", "main 上迁移检查失败")
        r = self.row("t1")
        self.assertEqual((r["issues"]["integration"], r["issues"]["severity_max"]), (1, "major"))
        self.assertIn("main 上迁移检查失败", r["notes"])
        rep = json.loads(self.metrics("--format", "json"))
        self.assertEqual(rep["quality"]["overall"]["escaped_major"], 1)
        self.assertEqual(rep["overview"]["quarantined_records"], 0)

    def test_a_minor_after_a_major_keeps_the_major(self):
        for sev in ("major", "minor"):
            self.rec("late", "--task", "t1", "--stage", "user", "--severity", sev, "--note", sev)
        r = self.row("t1")
        self.assertEqual((r["issues"]["user"], r["issues"]["severity_max"]), (2, "major"))
        self.assertEqual(r["issues"]["severity_by_stage"]["user"], "major")

    def test_user_correction(self):
        self.rec("late", "--task", "t1", "--correction", "--note", "用户要求停止单点打补丁")
        self.assertEqual(self.row("t1")["user_corrections"], 1)

    def test_archived_run_is_brought_back_first(self):
        # a rebuilt container only has what runs-persist.sh fetch put into runs-archive
        arch = self.path(".hq", "runs-archive")
        os.makedirs(arch)
        name = RID + ".jsonl"
        shutil.move(os.path.join(self.runs, name), os.path.join(arch, name))
        with open(os.path.join(arch, name), encoding="utf-8") as fh:
            before = fh.read()
        self.rec("late", "--task", "t1", "--stage", "user", "--severity", "major", "--note", "x")
        with open(os.path.join(self.runs, name), encoding="utf-8") as fh:
            self.assertTrue(fh.read().startswith(before))  # append-only: runs-persist.sh save accepts it

    def test_unknown_task_and_missing_arguments_write_nothing(self):
        with open(os.path.join(self.runs, RID + ".jsonl"), encoding="utf-8") as fh:
            before = fh.read()
        self.rec("late", "--task", "nope", "--stage", "user", "--severity", "major", "--note", "x", rc=2)
        self.rec("late", "--task", "t1", "--stage", "user", "--note", "x", rc=2)
        self.rec("late", "--task", "t1", "--note", "x", rc=2)
        with open(os.path.join(self.runs, RID + ".jsonl"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)


class FactsBeatHandCopies(Files):
    ROUNDS = {"independent": True, "trigger": "tier", "reviewer": "s-review",
              "rounds": [{"findings": [{"severity": "High"}, {"severity": "Medium"}]}, {"findings": []}]}

    def setUp(self):
        super().setUp()
        self.register("t1")
        self.write(".hq/reviews/t1.json", json.dumps(self.ROUNDS))

    def test_review_record_is_read_without_being_passed(self):
        issues = {"review": 2, "integration": 0, "user": 0, "severity_max": "major"}
        self.rec("finish", doc=[self.judgement("t1", review_outcome="rework", issues=issues)])
        r = self.row("t1")
        self.assertEqual((r["review_rounds"], r["severity_by_round"]), (2, "H1M1>0"))
        self.assertEqual(r["independent_review"]["major"], 1)

    def test_hand_copy_smaller_than_the_record_is_refused(self):
        out = self.rec("finish", rc=1, doc=[self.judgement(
            "t1", review_rounds=1, severity_by_round="M1",
            independent_review={"ran": True, "trigger": "tier", "reviewer": "s-review", "findings": 1, "major": 0})])
        self.assertIn("审核记录", "".join(out["problems"]))


class ModelIsRecorded(Files):
    def test_inherit_and_missing_effort_are_warned(self):
        self.assertIn("host_model", self.register("t1", model="inherit", effort=None, rc=2))      # 2026-12-31 起不只提醒
        self.assertIn("实际模型", "".join(self.register("t1", model="opus", effort=None)["warnings"]))

    def test_real_model_is_quiet(self):
        self.assertNotIn("实际模型", "".join(self.register("t1").get("warnings", [])))


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


class MergedIntoTheDefaultBranch(Files):
    def setUp(self):
        super().setUp()
        self.repo = self.path("repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "base")
        self.register("t1", repo=self.repo)
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "work")
        self.rec("mark", "--task", "t1", "--claimed", "DONE", "--commit", git(self.repo, "rev-parse", "HEAD"))
        self.rec("mark", "--task", "t1", "--accepted")

    def integrated(self):
        self.rec("finish", "--repo", self.repo, doc=[self.judgement("t1")])
        return self.row("t1")["delivery"]["integrated"]

    def test_no_integration_branch_means_the_default_branch(self):
        self.assertTrue(self.integrated())

    def test_an_existing_integration_branch_decides(self):
        git(self.repo, "branch", "hq/integration", "HEAD~1")
        self.assertFalse(self.integrated())


class SeveralInstalledVersions(Files):
    def setUp(self):
        super().setUp()
        # an empty home: the copies really installed on this machine may be a different version (always so right after a bump)
        p = mock.patch.dict(os.environ, HOME=self.path("home"))
        p.start()
        self.addCleanup(p.stop)

    def test_start_run_names_the_other_copy(self):
        self.write(".claude/skills/hq/SKILL.md", "---\nname: hq\n---\n")
        self.write(".claude/skills/hq/VERSION", "0.1.2\n")
        out = json.loads(self.metrics("--start-run", RID, "--format", "json"))
        self.assertTrue(out["ok"])
        self.assertIn("0.1.2", "".join(out["warnings"]))

    def test_same_version_is_quiet(self):
        self.write(".claude/skills/hq/SKILL.md", "---\nname: hq\n---\n")
        self.write(".claude/skills/hq/VERSION", metrics.installed_version()[0])
        out = json.loads(self.metrics("--start-run", RID, "--format", "json"))
        self.assertFalse([w for w in out["warnings"] if self.tmp in w or ".claude/skills/hq" in w and "~" not in w])


class UnsavedRuns(Files):
    def test_close_names_runs_missing_from_the_records_branch(self):
        repo = self.tmp
        git(repo, "init", "-q", "-b", "main")
        git(repo, "commit", "-q", "--allow-empty", "-m", "base")
        for n in ("a", "b"):
            self.write(".hq/runs/%s.jsonl" % n, '{"type":"run","run_id":"%s"}\n' % n)
        save = ["bash", os.path.join(SCRIPTS, "runs-persist.sh"), "save", "branch", "--no-push"]
        subprocess.run(save, cwd=repo, check=True, capture_output=True)
        self.write(".hq/runs/c.jsonl", '{"type":"run","run_id":"c"}\n')
        self.register("t1")
        self.rec("finish", doc=[self.judgement("t1")])
        out = self.rec("close", doc={"goal": "x", "integration_pass": True, "capability_gaps": [],
                                     "plugin_version": metrics.installed_version()[0]})
        w = [x for x in out["warnings"] if "runs-persist.sh" in x]
        self.assertEqual(len(w), 1, out)
        self.assertIn("2 个", w[0])  # c and this run

    def test_projects_that_do_not_save_are_not_nagged(self):
        self.register("t1")
        self.rec("finish", doc=[self.judgement("t1")])
        out = self.rec("close", doc={"goal": "x", "integration_pass": True, "capability_gaps": [],
                                     "plugin_version": metrics.installed_version()[0]})
        self.assertFalse([x for x in out["warnings"] if "runs-persist.sh" in x])


if __name__ == "__main__":
    unittest.main()
