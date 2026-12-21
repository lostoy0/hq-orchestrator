"""Regression tests for 2026-12-21 x-miniapp retrospective improvements (items 1-4):
1. record.py mark --minutes (F-channel) & segmented active_min timing; metrics.py efficiency() excludes F-channel
   from synchronous speedup / contradiction checks while keeping group()/overall ratios.
2. found_issues[].stage ("review"/"integration") validation, anonymization, and stage-based attribution;
   escaped_major() respects issues.severity_by_stage first.
3. installed_version() non-dotfile fallbacks (SKILL_DIR/VERSION, SKILL_DIR/SKILL.md frontmatter);
   skills/hq/VERSION maintained by scripts/bump-version.sh and install.sh.
4. model:assumed flag & EXPORT_FLAGS; record.py missing review_rounds alert/backfill & auto review_wait_min
   (mark --review-start / associated review dispatch); quality() review_rounds_coverage excludes kind=="review".
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "hq", "scripts")
RECORD = os.path.join(SCRIPTS, "record.py")
METRICS = os.path.join(SCRIPTS, "metrics.py")
BUMP = os.path.join(ROOT, "scripts", "bump-version.sh")
INSTALL = os.path.join(ROOT, "install.sh")
GIT_ID = ["-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]

sys.path.insert(0, SCRIPTS)
import metrics  # noqa: E402


def base_task(tid, rid="r1", **kw):
    t = {
        "type": "task", "run_id": rid, "task_id": tid, "kind": "code", "risk": "low", "tier": "T2",
        "model": "sonnet", "effort": "medium", "channel": "A", "host": "antigravity",
        "est_min": 20, "actual_min": 15, "attempts": 1, "verify_level": "code",
        "verify_evidence": "pytest ok", "verify_pass": True,
        "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
        "review_outcome": "pass",
    }
    t.update(kw)
    return t


def reg_task(tid, **kw):
    t = {
        "task_id": tid, "title": "任务 " + tid, "kind": "code", "risk": "low", "tier": "T2",
        "model": "sonnet", "effort": "medium", "channel": "A", "verify_level": "code",
        "est_min": 20, "owns": ["src/%s/**" % tid], "auth": "merge:hq/integration",
        "acceptance": "plan#%s" % tid, "deps": [],
    }
    t.update(kw)
    return t


def judgement(tid, **kw):
    j = {
        "task_id": tid, "verify_pass": True, "verify_evidence": "unittest ok",
        "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"},
        "review_outcome": "pass", "user_corrections": 0, "drift": False, "tokens": None, "cost_usd": None,
    }
    j.update(kw)
    return j


class RecordTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.runs = os.path.join(self.tmp, ".hq", "runs")
        self.rid = "20261221-1000-demo"
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        with open(os.path.join(self.repo, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("a\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        r = subprocess.run(["git", "-C", self.repo] + GIT_ID + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def rec(self, *args, rc=0, stdin=None):
        r = subprocess.run([sys.executable, RECORD] + list(args) + ["--runs", self.runs, "--run", self.rid],
                           capture_output=True, text=True, input=stdin)
        self.assertEqual(r.returncode, rc, "args=%s\nstdout=%s\nstderr=%s" % (args, r.stdout, r.stderr))
        return json.loads(r.stdout) if r.stdout.strip().startswith("{") else r

    def register(self, tasks, rc=0, **head):
        doc = {"project": "demo", "host": "antigravity", "base": self.base}
        doc.update(head)
        doc["tasks"] = tasks
        return self.rec("register", "--file", "-", "--repo", self.repo, stdin=json.dumps(doc), rc=rc)

    def finish(self, entries, rc=0):
        return self.rec("finish", "--file", "-", "--repo", self.repo, stdin=json.dumps(entries), rc=rc)

    def reg_file(self):
        return os.path.join(self.runs, self.rid + ".tasks.json")

    def load_reg(self):
        with open(self.reg_file(), encoding="utf-8") as fh:
            return json.load(fh)

    def save_reg(self, data):
        with open(self.reg_file(), "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)

    def rows(self, typ="task"):
        out = []
        p = os.path.join(self.runs, self.rid + ".jsonl")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                for line in fh:
                    if line.strip():
                        d = json.loads(line)
                        if d.get("type") == typ:
                            out.append(d)
        return out


class Item1TimingAndEfficiencyTest(RecordTestBase):
    def test_f_channel_mark_minutes_sets_actual_min_and_rejects_non_f(self):
        self.register([reg_task("S1", channel="F", est_min=60), reg_task("t1", channel="A")])
        self.rec("mark", "--task", "S1", "--claimed", "DONE", "--minutes", "38")
        # non-F rejected
        r = self.rec("mark", "--task", "t1", "--minutes", "10", rc=2)
        self.assertIn("channel=F", r.stderr)
        # invalid numbers rejected
        for bad in ("-1", "abc", "nan", "inf"):
            self.rec("mark", "--task", "S1", "--minutes", bad, rc=2)
        d = self.finish([judgement("S1")])
        self.assertTrue(d["ok"], d)
        row = self.rows()[-1]
        self.assertEqual(row["actual_min"], 38)
        # retry accumulates prior reported_min
        self.rec("register", "--retry", "S1", "--repo", self.repo)
        self.rec("mark", "--task", "S1", "--claimed", "DONE", "--minutes", "12.5")
        self.finish([judgement("S1")])
        self.assertEqual(self.rows()[-1]["actual_min"], 50.5)

    def test_segmented_active_timing_excludes_idle_wait_for_reused_subagent(self):
        self.register([reg_task("t1", channel="A")])
        # Simulate round 1: active 10:00 -> 10:12 (12m), closed at 10:12
        reg = self.load_reg()
        reg["tasks"]["t1"]["dispatched_at"] = "2026-12-21T10:00:00Z"
        reg["tasks"]["t1"]["active_started_at"] = "2026-12-21T10:00:00Z"
        reg["tasks"]["t1"]["active_min"] = 0
        self.save_reg(reg)
        # Close segment 1 via a controlled timestamp check: rewind active_started_at by 12 min before now
        # Instead of wall-clock drift, test round-1 closing + idle gap + round-2 closing via helper stamps:
        reg = self.load_reg()
        reg["tasks"]["t1"]["active_min"] = 12
        reg["tasks"]["t1"]["active_started_at"] = None
        reg["tasks"]["t1"]["delivery"]["claimed"] = "DONE"
        reg["tasks"]["t1"]["delivery"]["claimed_at"] = "2026-12-21T10:12:00Z"
        self.save_reg(reg)
        # 45 min idle passes; resume via mark --dispatched
        self.rec("mark", "--task", "t1", "--dispatched")
        t1 = self.load_reg()["tasks"]["t1"]
        self.assertEqual(t1["active_min"], 12)
        self.assertIsNotNone(t1["active_started_at"])
        self.assertIsNone(t1["delivery"]["claimed"])
        # Simulate 8 min elapsed in round 2 by shifting active_started_at back 8 min
        from datetime import datetime, timedelta, timezone
        ts2 = datetime.now(timezone.utc) - timedelta(minutes=8)
        reg = self.load_reg()
        reg["tasks"]["t1"]["active_started_at"] = ts2.strftime("%Y-%m-%dT%H:%M:%SZ")
        self.save_reg(reg)
        self.rec("mark", "--task", "t1", "--claimed", "DONE")
        t1 = self.load_reg()["tasks"]["t1"]
        self.assertIsNone(t1["active_started_at"])
        self.assertAlmostEqual(t1["active_min"], 20, delta=0.2)
        # Finish later without opening a new segment -> idle after claim is NOT added
        self.finish([judgement("t1")])
        self.assertAlmostEqual(self.rows()[-1]["actual_min"], 20, delta=0.2)

    def test_retry_after_claimed_does_not_swallow_review_idle_wait(self):
        self.register([reg_task("t1", channel="A")])
        reg = self.load_reg()
        reg["tasks"]["t1"]["dispatched_at"] = "2026-12-21T10:00:00Z"
        reg["tasks"]["t1"]["active_started_at"] = None
        reg["tasks"]["t1"]["active_min"] = 10
        reg["tasks"]["t1"]["delivery"]["claimed"] = "DONE"
        reg["tasks"]["t1"]["delivery"]["claimed_at"] = "2026-12-21T10:10:00Z"
        self.save_reg(reg)
        # Retry much later (hours later) -> idle wait MUST NOT be added to active_min/attempt_min
        self.rec("register", "--retry", "t1", "--repo", self.repo)
        t1 = self.load_reg()["tasks"]["t1"]
        self.assertEqual(t1["attempts"], 2)
        self.assertEqual(t1["active_min"], 10)
        self.assertIsNone(t1.get("attempt_min"))
        # Finish right away (0m in round 2) -> total stays 10
        self.finish([judgement("t1")])
        self.assertAlmostEqual(self.rows()[-1]["actual_min"], 10, delta=0.2)
        # Re-finishing later does not inflate actual_min (segment closed on first finish)
        reg = self.load_reg()
        reg["tasks"]["t1"]["dispatched_at"] = "2026-12-21T08:00:00Z"
        self.save_reg(reg)
        self.finish([judgement("t1", followups=[{"desc": "fix later", "fixed_in": "v0.25.4"}])])
        self.assertAlmostEqual(self.rows()[-1]["actual_min"], 10, delta=0.2)

    def test_efficiency_excludes_f_channel_and_keeps_ratios_in_groups(self):
        rows = [
            base_task("a1", "r1", channel="A", tier="T4", est_min=20, actual_min=20),
            base_task("a2", "r1", channel="A", tier="T4", est_min=20, actual_min=20),
            # Async F tasks longer than sync wall_min=30 that used to trigger speedup>max_concurrency & task>wall
            base_task("S1", "r1", channel="F", tier="T4", est_min=60, actual_min=45),
            base_task("S2", "r1", channel="F", tier="T4", est_min=60, actual_min=50),
            {"type": "run", "run_id": "r1", "project": "p", "tasks": 4, "wall_min": 30,
             "critical_path_min": 20, "max_concurrency": 2, "integration_pass": True,
             "plugin_version_at_start": "0.25.4", "plugin_version": "0.25.4"},
        ]
        p = os.path.join(self.tmp, "r1.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x) + "\n" for x in rows))
        rep = json.loads(subprocess.run([sys.executable, METRICS, p, "--format", "json"],
                                        capture_output=True, text=True, check=True).stdout)
        eff = rep["efficiency"][0]
        self.assertEqual(eff["inconsistent"], [])
        self.assertAlmostEqual(eff["speedup"], 40 / 30)
        self.assertAlmostEqual(eff["speedup_ceiling"], 40 / 20)
        self.assertAlmostEqual(eff["actual_cov"], 1.0)
        # Group stats still include F channel actual/est ratios and 0 excluded
        hc = {g["key"]: g for g in rep["by_host_channel"]}
        self.assertEqual(hc["antigravity/F"]["ratio_n"], 2)
        self.assertEqual(hc["antigravity/F"]["ratio_excluded"], 0)
        self.assertAlmostEqual(hc["antigravity/F"]["ratio_median"], (45 / 60 + 50 / 60) / 2)
        t4 = next(g for g in rep["by_tier"] if g["key"] == "T4")
        self.assertEqual(t4["ratio_n"], 4)
        self.assertEqual(t4["ratio_excluded"], 0)
        # --check-run does not warn task>wall for channel==F
        chk = json.loads(subprocess.run([sys.executable, METRICS, p, "--check-run", "r1", "--format", "json"],
                                        capture_output=True, text=True, check=True).stdout)
        self.assertTrue(chk["ok"], chk)
        self.assertFalse(any("大于 run 的 wall_min" in w for w in chk["warnings"]))


class Item2FoundIssuesStageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, rows, name="r.jsonl"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows))
        return p

    def run_m(self, p, *args, rc=0):
        r = subprocess.run([sys.executable, METRICS, p, *args], capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def test_pre_merge_review_stage_excluded_from_integration_and_escaped_major(self):
        rows = [
            base_task("t1", verify_level="high", risk="high",
                      independent_review={"ran": True, "trigger": "high", "findings": 2, "major": 1},
                      issues={"review": 2, "integration": 0, "user": 0, "severity_max": "major"},
                      review_outcome="rework", attempts=2),
            base_task("t2", verify_level="high", risk="high",
                      independent_review={"ran": True, "trigger": "high", "findings": 1, "major": 1},
                      issues={"review": 0, "integration": 0, "user": 0, "severity_max": "none"}),
            base_task("rv1", kind="review", verify_level="doc",
                      found_issues=[
                          {"severity": "major", "origin_task_id": "t1", "stage": "review"},
                          {"severity": "minor", "origin_task_id": "t1", "stage": "review"},
                          {"severity": "major", "origin_task_id": "t2", "stage": "review"},
                      ]),
            {"type": "run", "run_id": "r1", "tasks": 3, "integration_pass": True,
             "plugin_version_at_start": "0.25.4", "plugin_version": "0.25.4"},
        ]
        p = self.write(rows)
        rep = json.loads(self.run_m(p, "--format", "json").stdout)
        qo = rep["quality"]["overall"]
        self.assertEqual(qo["attributed_issues"], 0)
        self.assertAlmostEqual(qo["avg_issues_integration"], 0.0)
        self.assertEqual(qo["escaped_major"], 0)
        self.assertEqual(qo["major_issues"], 2)  # both t1 and t2 still count in major_issues
        high = next(g for g in rep["by_verify_level"] if g["key"] == "high")
        self.assertEqual(high["escaped_major"], 0)
        self.assertAlmostEqual(high["escaped_integration"], 0.0)

    def test_post_merge_integration_stage_and_legacy_compat(self):
        rows = [
            # Explicit integration stage -> counts even when issues.review > 0
            base_task("t1", verify_level="code",
                      issues={"review": 1, "integration": 0, "user": 0, "severity_max": "major"}),
            # Legacy without stage, issues.review > 0 -> treated as pre-merge review (no double count / no escape)
            base_task("t2", verify_level="code",
                      issues={"review": 2, "integration": 0, "user": 0, "severity_max": "major"}),
            # Legacy without stage, issues.review == 0 -> treated as integration (backward compat)
            base_task("t3", verify_level="code",
                      issues={"review": 0, "integration": 0, "user": 0, "severity_max": "none"}),
            base_task("rv", kind="review", verify_level="doc",
                      found_issues=[
                          {"severity": "major", "origin_task_id": "t1", "stage": "integration"},
                          {"severity": "major", "origin_task_id": "t2"},
                          {"severity": "major", "origin_task_id": "t3"},
                      ]),
            {"type": "run", "run_id": "r1", "tasks": 4, "integration_pass": True,
             "plugin_version_at_start": "0.25.4", "plugin_version": "0.25.4"},
        ]
        p = self.write(rows)
        rep = json.loads(self.run_m(p, "--format", "json").stdout)
        qo = rep["quality"]["overall"]
        self.assertEqual(qo["attributed_issues"], 2)  # t1 and t3 only
        self.assertEqual(qo["escaped_major"], 2)
        code = next(g for g in rep["by_verify_level"] if g["key"] == "code")
        self.assertEqual(code["escaped_major"], 2)
        self.assertAlmostEqual(code["escaped_integration"], 2 / 3)

    def test_escaped_major_prioritizes_severity_by_stage(self):
        t = base_task("t1", issues={
            "review": 1, "integration": 0, "user": 0, "severity_max": "major",
            "severity_by_stage": {"review": "major", "integration": "none", "user": "none"},
        })
        # Even if extra carries major=True, explicit severity_by_stage.integration="none" wins
        self.assertFalse(metrics.escaped_major(t, {id(t): {"n": 1, "major": True}}))
        t_esc = base_task("t2", issues={
            "review": 1, "integration": 1, "user": 0, "severity_max": "major",
            "severity_by_stage": {"review": "minor", "integration": "major"},
        })
        self.assertTrue(metrics.escaped_major(t_esc, {}))

    def test_stage_validation_and_export_anon(self):
        rows = [
            base_task("t1", issues={"review": 1, "integration": 0, "user": 0, "severity_max": "major"}),
            base_task("rv", kind="review", verify_level="doc",
                      found_issues=[{"severity": "major", "origin_task_id": "t1", "stage": "review"},
                                    {"severity": "minor", "origin_task_id": "t1", "stage": "bad_stage"}]),
            {"type": "run", "run_id": "r1", "tasks": 2, "integration_pass": True,
             "plugin_version_at_start": "0.25.4", "plugin_version": "0.25.4"},
        ]
        p = self.write(rows)
        chk = json.loads(self.run_m(p, "--check-run", "r1", "--format", "json", rc=1).stdout)
        self.assertTrue(any("found_issues[].stage" in x for x in chk["problems"]), chk["problems"])
        anon = json.loads(self.run_m(p, "--export-anon", "--raw").stdout)
        rv = next(x for x in anon["records"] if x.get("kind") == "review")
        self.assertEqual([x["stage"] for x in rv["found_issues"]], ["review", "other"])
        self.assertEqual(anon["summary"]["quality"]["overall"]["escaped_major"], 0)


class Item3VersionFallbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def _setup_isolated_metrics(self):
        sdir = os.path.join(self.tmp, "iso", "hq", "scripts")
        os.makedirs(sdir)
        dst = os.path.join(sdir, "metrics.py")
        shutil.copy(METRICS, dst)
        return os.path.join(self.tmp, "iso", "hq"), dst

    def test_fallback_to_version_file_and_frontmatter(self):
        hq_dir, script = self._setup_isolated_metrics()
        runs = os.path.join(self.tmp, "runs")
        # 1. SKILL.md frontmatter fallback when VERSION is absent
        with open(os.path.join(hq_dir, "SKILL.md"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: hq\nversion: 0.25.9\n---\n# HQ\n")
        r = subprocess.run([sys.executable, script, runs, "--start-run", "r-fm", "--format", "json"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual(res["written"]["plugin_version_at_start"], "0.25.9")
        self.assertTrue(res["version_source"].endswith("SKILL.md"))

        # 2. VERSION file takes precedence over SKILL.md frontmatter
        with open(os.path.join(hq_dir, "VERSION"), "w", encoding="utf-8") as fh:
            fh.write("0.25.4\n")
        r = subprocess.run([sys.executable, script, runs, "--start-run", "r-ver", "--format", "json"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual(res["written"]["plugin_version_at_start"], "0.25.4")
        self.assertTrue(res["version_source"].endswith("VERSION"))

        # 3. .hq-install.json still takes precedence over VERSION
        with open(os.path.join(hq_dir, ".hq-install.json"), "w", encoding="utf-8") as fh:
            json.dump({"name": "hq", "version": "0.25.5"}, fh)
        r = subprocess.run([sys.executable, script, runs, "--start-run", "r-json", "--format", "json"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        res = json.loads(r.stdout)
        self.assertEqual(res["written"]["plugin_version_at_start"], "0.25.5")
        self.assertTrue(res["version_source"].endswith(".hq-install.json"))

    def test_bump_version_and_install_sync_skills_hq_version(self):
        # Current repo has skills/hq/VERSION matching install.sh
        ver_path = os.path.join(ROOT, "skills", "hq", "VERSION")
        self.assertTrue(os.path.isfile(ver_path))
        with open(ver_path, encoding="utf-8") as fh:
            cur_v = fh.read().strip()
        # Check install.sh installs VERSION and hashes it in .hq-install.sum
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        env = dict(os.environ, HOME=home, HQ_NO_CMD_DETECT="1")
        r = subprocess.run(["bash", INSTALL, "--host", "antigravity"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        inst_ver = os.path.join(home, ".agents", "skills", "hq", "VERSION")
        self.assertTrue(os.path.isfile(inst_ver))
        with open(inst_ver, encoding="utf-8") as fh:
            self.assertEqual(fh.read().strip(), cur_v)
        with open(os.path.join(home, ".agents", "skills", "hq", ".hq-install.sum"), encoding="utf-8") as fh:
            self.assertIn("./VERSION", fh.read())

        # bump-version.sh --check catches stale skills/hq/VERSION and bump updates it
        cp_root = os.path.join(self.tmp, "repo_copy")
        os.makedirs(cp_root)
        for name in ("install.sh", "CHANGELOG.md", "README.md", "README.zh-CN.md"):
            shutil.copy2(os.path.join(ROOT, name), os.path.join(cp_root, name))
        for name in (".claude-plugin", "skills", "adapters", "scripts", ".claude"):
            src_d = os.path.join(ROOT, name)
            if os.path.isdir(src_d):
                shutil.copytree(src_d, os.path.join(cp_root, name), ignore=shutil.ignore_patterns("__pycache__"))
        with open(os.path.join(cp_root, "skills", "hq", "VERSION"), "w", encoding="utf-8") as fh:
            fh.write("0.0.1\n")
        r = subprocess.run(["bash", BUMP, "--check"], env=dict(os.environ, HQ_RELEASE_ROOT=cp_root),
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("skills/hq/VERSION", r.stdout)
        # Running bump-version.sh updates skills/hq/VERSION and refreshes .claude/skills/hq/VERSION
        r = subprocess.run(["bash", BUMP, "9.8.7", "--date", "2027-01-02"],
                           env=dict(os.environ, HOME=home, HQ_RELEASE_ROOT=cp_root), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(cp_root, "skills", "hq", "VERSION"), encoding="utf-8") as fh:
            self.assertEqual(fh.read().strip(), "9.8.7")
        with open(os.path.join(cp_root, ".claude", "skills", "hq", "VERSION"), encoding="utf-8") as fh:
            self.assertEqual(fh.read().strip(), "9.8.7")


class Item4ModelAssumedAndReviewCoverageTest(RecordTestBase):
    def test_model_assumed_flag_and_export_anon(self):
        rows = [
            base_task("S1", channel="F", model="codex:gpt-5", flags=["model:assumed"]),
            base_task("S2", channel="F", model="codex:gpt-5", notes="未回报 model:assumed"),
            base_task("a1", channel="A", flags=["billing:gemini", "model:inherit"]),
            {"type": "run", "run_id": "r1", "tasks": 3, "integration_pass": True,
             "plugin_version_at_start": "0.25.4", "plugin_version": "0.25.4"},
        ]
        p = os.path.join(self.tmp, "r1.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows))
        rep = json.loads(subprocess.run([sys.executable, METRICS, p, "--format", "json"],
                                        capture_output=True, text=True, check=True).stdout)
        by_f = {g["key"]: g for g in rep["by_flag"]}
        self.assertEqual(by_f["model:assumed"]["n"], 2)
        self.assertEqual(by_f["(无标记)"]["n"], 3)
        anon = json.loads(subprocess.run([sys.executable, METRICS, p, "--export-anon", "--raw"],
                                         capture_output=True, text=True, check=True).stdout)
        by_tid = {x["task_id"]: x for x in anon["records"] if x["type"] == "task"}
        self.assertIn("model:assumed", by_tid["t1"].get("flags", []))
        self.assertIn("model:assumed", by_tid["t2"].get("flags", []))

    def test_record_missing_review_rounds_alert_and_backfill(self):
        self.register([reg_task("t1", tier="T3")])
        d = self.finish([judgement("t1", independent_review={"ran": True, "trigger": "tier", "findings": 1, "major": 0})])
        self.assertTrue(d["ok"], d)
        self.assertTrue(any(a["kind"] == "missing_review_rounds" for a in d["alerts"]), d["alerts"])
        self.assertTrue(any("review_rounds" in w for w in d.get("warnings", [])), d)
        # Backfilling review_rounds clears the alert
        d2 = self.finish([judgement("t1", independent_review={"ran": True, "trigger": "tier", "findings": 1, "major": 0},
                                    review_rounds=2)])
        self.assertTrue(d2["ok"], d2)
        self.assertFalse(any(a["kind"] == "missing_review_rounds" for a in d2["alerts"]))
        self.assertEqual(self.rows()[-1]["review_rounds"], 2)
        # Passing both review file and review_rounds is rejected
        rv_path = os.path.join(self.tmp, "rv.json")
        with open(rv_path, "w", encoding="utf-8") as fh:
            json.dump({"independent": True, "trigger": "tier", "rounds": [{"findings": []}]}, fh)
        self.finish([judgement("t1", review=rv_path, review_rounds=1)], rc=2)

    def test_record_auto_computes_review_wait_min(self):
        self.register([
            reg_task("t1"),
            reg_task("t2"),
            reg_task("t3"),
            reg_task("rv2", kind="review", parent="t2", owns=[]),
            reg_task("rv3", kind="review", owns=[]),
        ])
        reg = self.load_reg()
        # t1: claimed at 10:10, mark --review-start at 10:16 -> 6 min
        reg["tasks"]["t1"]["delivery"]["claimed"] = "DONE"
        reg["tasks"]["t1"]["delivery"]["claimed_at"] = "2026-12-21T10:10:00Z"
        reg["tasks"]["t1"]["delivery"]["review_started_at"] = "2026-12-21T10:16:00Z"
        # t2: claimed at 10:10, associated review task rv2 (parent="t2") dispatched at 10:22 -> 12 min
        reg["tasks"]["t2"]["delivery"]["claimed"] = "DONE"
        reg["tasks"]["t2"]["delivery"]["claimed_at"] = "2026-12-21T10:10:00Z"
        reg["tasks"]["rv2"]["dispatched_at"] = "2026-12-21T10:22:00Z"
        # t3: claimed at 10:10, batch review task rv3 dispatched at 10:19 references t3 in found_issues -> 9 min
        reg["tasks"]["t3"]["delivery"]["claimed"] = "DONE"
        reg["tasks"]["t3"]["delivery"]["claimed_at"] = "2026-12-21T10:10:00Z"
        reg["tasks"]["rv3"]["dispatched_at"] = "2026-12-21T10:19:00Z"
        self.save_reg(reg)
        # Also test CLI mark --review-start actually sets review_started_at
        self.rec("mark", "--task", "t3", "--review-start")
        self.assertIsNotNone(self.load_reg()["tasks"]["t3"]["delivery"]["review_started_at"])
        # Reset t3's review_started_at so we test found_issues association on t3
        reg = self.load_reg()
        reg["tasks"]["t3"]["delivery"]["review_started_at"] = None
        self.save_reg(reg)

        d = self.finish([
            judgement("t1"),
            judgement("t2"),
            judgement("t3"),
            judgement("rv2"),
            judgement("rv3", found_issues=[{"severity": "minor", "origin_task_id": "t3", "stage": "review"}]),
        ])
        self.assertTrue(d["ok"], d)
        by_tid = {r["task_id"]: r for r in self.rows()}
        self.assertEqual(by_tid["t1"]["review_wait_min"], 6)
        self.assertEqual(by_tid["t2"]["review_wait_min"], 12)
        self.assertEqual(by_tid["t3"]["review_wait_min"], 9)
        self.assertNotIn("review_wait_min", by_tid["rv2"])
        # Explicit review_wait_min overrides auto-computed value
        self.finish([judgement("t1", review_wait_min=2)])
        self.assertEqual(self.rows()[-1]["review_wait_min"], 2)

    def test_review_rounds_coverage_excludes_review_kind_tasks(self):
        rows = [
            base_task("c1", kind="code", review_rounds=1),
            base_task("c2", kind="code", review_rounds=2),
            base_task("c3", kind="code", review_rounds=1),
            base_task("c4", kind="code"),
            base_task("rv1", kind="review", verify_level="doc"),
            base_task("rv2", kind="review", verify_level="doc"),
            base_task("rv3", kind="review", verify_level="doc"),
            {"type": "run", "run_id": "r1", "tasks": 7, "integration_pass": True,
             "plugin_version_at_start": "0.25.4", "plugin_version": "0.25.4"},
        ]
        p = os.path.join(self.tmp, "r1.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x) + "\n" for x in rows))
        rep = json.loads(subprocess.run([sys.executable, METRICS, p, "--format", "json"],
                                        capture_output=True, text=True, check=True).stdout)
        qo = rep["quality"]["overall"]
        self.assertEqual(qo["review_rounds_n"], 3)
        self.assertEqual(qo["review_rounds_base_n"], 4)
        self.assertEqual(qo["reviewed_n"], 7)
        self.assertAlmostEqual(qo["review_rounds_coverage"], 0.75)
        # --check-changelog uses review_rounds_base_n as n
        cl = os.path.join(self.tmp, "CHANGELOG.md")
        with open(cl, "w", encoding="utf-8") as fh:
            fh.write("## v0.25.4\n\n### x\n- **验收判定**：`quality.overall.review_rounds_coverage >= 0.75 n>=4`\n- **状态**：待验证\n")
        res = json.loads(subprocess.run([sys.executable, METRICS, p, "--check-changelog", cl, "--format", "json"],
                                        capture_output=True, text=True, check=True).stdout)
        self.assertEqual(res[0]["verdict"], "达到")
        self.assertEqual(res[0]["criteria"][0]["n"], 4)


if __name__ == "__main__":
    unittest.main()
