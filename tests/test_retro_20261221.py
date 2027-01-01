"""Regression tests for 2026-12-21 x-miniapp & x-argus retrospective improvements:
1. record.py mark --minutes & finish external_min (F-channel, null when unreported, never falling back to HQ sync time),
   segmented active_min timing; metrics.py efficiency() excludes F-channel from synchronous speedup / contradiction checks
   while keeping group()/overall ratios.
2. found_issues[].stage ("review"/"integration") validation, anonymization, and stage-based attribution;
   escaped_major() respects issues.severity_by_stage first; record.py finish hard guard rejecting pass/pass_with_fixes
   when review file shows rounds >= 2 or Critical/High major.
3. installed_version() non-dotfile fallbacks (SKILL_DIR/VERSION, SKILL_DIR/SKILL.md frontmatter);
   skills/hq/VERSION maintained by scripts/bump-version.sh and install.sh.
4. model:assumed flag, EXPORT_FLAGS, and 3b assumed_model_n remark; by_assist separates channel=="F" into fed/<tier>;
   record.py missing review_rounds alert/backfill & auto review_wait_min; quality() review_rounds_coverage excludes
   kind=="review".
5. metrics.py --lint extensions (missing_review_rounds, missing_run_meta, capability_gaps[] unknown_key with
   status->resolved_by hint, found_issues[].{severity,stage} invalid_enum); record.py close capability_gaps warning.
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
                      independent_review={"ran": True, "trigger": "high", "reviewer": "s-review", "findings": 2, "major": 1},
                      issues={"review": 2, "integration": 0, "user": 0, "severity_max": "major"},
                      review_outcome="rework", attempts=2),
            base_task("t2", verify_level="high", risk="high",
                      independent_review={"ran": True, "trigger": "high", "reviewer": "s-review", "findings": 1, "major": 1},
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
        # Ensure temp CHANGELOG has "## 未发布" regardless of whether repo HEAD is already released
        cl_cp = os.path.join(cp_root, "CHANGELOG.md")
        with open(cl_cp, encoding="utf-8") as fh:
            cl_txt = fh.read()
        if "\n## 未发布" not in "\n" + cl_txt:
            with open(cl_cp, "w", encoding="utf-8") as fh:
                fh.write("## 未发布\n\n### test\n\n" + cl_txt)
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
        d = self.finish([judgement("t1", independent_review={"ran": True, "trigger": "tier", "reviewer": "s-review", "findings": 1, "major": 0},
                                   issues={"review": 1, "integration": 0, "user": 0, "severity_max": "minor"})])
        self.assertTrue(d["ok"], d)
        self.assertTrue(any(a["kind"] == "missing_review_rounds" for a in d["alerts"]), d["alerts"])
        self.assertTrue(any("review_rounds" in w for w in d.get("warnings", [])), d)
        # Backfilling review_rounds clears the alert
        d2 = self.finish([judgement("t1", independent_review={"ran": True, "trigger": "tier", "reviewer": "s-review", "findings": 1, "major": 0},
                                    review_rounds=2, review_outcome="rework",
                                    issues={"review": 1, "integration": 0, "user": 0, "severity_max": "minor"})])
        self.assertTrue(d2["ok"], d2)
        self.assertFalse(any(a["kind"] == "missing_review_rounds" for a in d2["alerts"]))
        self.assertEqual(self.rows()[-1]["review_rounds"], 2)
        # Passing both review file and review_rounds is rejected
        rv_path = os.path.join(self.tmp, "rv.json")
        with open(rv_path, "w", encoding="utf-8") as fh:
            json.dump({"independent": True, "trigger": "tier", "reviewer": "s-review", "rounds": [{"findings": []}]}, fh)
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


class Item5XArgusDeltaTest(RecordTestBase):
    def test_f_channel_external_min_and_no_hq_sync_fallback(self):
        self.register([
            reg_task("S1", channel="F", est_min=100),
            reg_task("S2", channel="F", est_min=100),
            reg_task("a1", channel="A", est_min=20),
        ])
        # Shift dispatched_at / active_started_at way back so any fallback to HQ local time would produce ~53 min
        reg = self.load_reg()
        for tid in ("S1", "S2"):
            reg["tasks"][tid]["dispatched_at"] = "2026-12-21T09:00:00Z"
            reg["tasks"][tid]["active_started_at"] = "2026-12-21T09:00:00Z"
        self.save_reg(reg)
        # Non-F channel rejects external_min
        r = self.finish([judgement("a1", external_min=15)], rc=2)
        self.assertIn("channel=F", r.stderr)
        # Invalid external_min rejected
        for bad in (-5, True, "abc"):
            self.finish([judgement("S1", external_min=bad)], rc=2)
        # S1 uses external_min=129; S2 omits both --minutes and external_min -> actual_min MUST be None (not HQ time)
        d = self.finish([judgement("S1", external_min=129), judgement("S2")])
        self.assertTrue(d["ok"], d)
        by_tid = {x["task_id"]: x for x in self.rows()}
        self.assertEqual(by_tid["S1"]["actual_min"], 129)
        self.assertNotIn("external_min", by_tid["S1"])
        self.assertIsNone(by_tid["S2"]["actual_min"])
        # Re-finishing S1 without external_min preserves reported_min (does not double-count or zero out)
        self.finish([judgement("S1", notes="revised")])
        self.assertEqual(self.rows()[-1]["actual_min"], 129)
        # Retry accumulates prior external_min
        self.rec("register", "--retry", "S1", "--repo", self.repo)
        self.finish([judgement("S1", external_min=19)])
        self.assertEqual(self.rows()[-1]["actual_min"], 148)

    def test_finish_rejects_pass_or_pass_with_fixes_when_review_has_rework_or_major(self):
        self.register([reg_task("t1", risk="high", verify_level="high"),
                       reg_task("t2", risk="high", verify_level="high")])
        rv_multi = os.path.join(self.tmp, "rv-multi.json")
        with open(rv_multi, "w", encoding="utf-8") as fh:
            json.dump({"independent": True, "trigger": "high", "reviewer": "s-review", "rounds": [
                {"findings": [{"severity": "Medium"}]},
                {"findings": []},
            ]}, fh)
        rv_major = os.path.join(self.tmp, "rv-major.json")
        with open(rv_major, "w", encoding="utf-8") as fh:
            json.dump({"independent": True, "trigger": "high", "reviewer": "s-review", "rounds": [
                {"findings": [{"severity": "High"}]},
            ]}, fh)
        # Both pass and pass_with_fixes must be rejected (rc=1, nothing written)
        for bad_out in ("pass", "pass_with_fixes"):
            d = self.finish([judgement("t1", review=rv_multi, review_outcome=bad_out)], rc=1)
            self.assertFalse(d["ok"])
            self.assertTrue(any("禁止记 review_outcome" in p for p in d["problems"]), d["problems"])
            d2 = self.finish([judgement("t2", review=rv_major, review_outcome=bad_out,
                                        issues={"review": 1, "integration": 0, "user": 0, "severity_max": "major"})], rc=1)
            self.assertFalse(d2["ok"])
            self.assertTrue(any("Critical/High" in p for p in d2["problems"]), d2["problems"])
        self.assertEqual(self.rows(), [])
        # rework with attempts==1 succeeds but emits a warning reminding register --retry
        d_warn = self.finish([judgement("t1", review=rv_multi, review_outcome="rework",
                                        issues={"review": 1, "integration": 0, "user": 0, "severity_max": "minor"})])
        self.assertTrue(d_warn["ok"], d_warn)
        self.assertTrue(any("attempts=1" in w for w in d_warn.get("warnings", [])), d_warn)
        # After register --retry, attempts==2 -> rework succeeds cleanly without the attempts=1 warning
        self.rec("register", "--retry", "t2", "--repo", self.repo)
        d_ok = self.finish([judgement("t2", review=rv_major, review_outcome="rework",
                                      issues={"review": 1, "integration": 0, "user": 0, "severity_max": "major"})])
        self.assertTrue(d_ok["ok"], d_ok)
        self.assertFalse(any("attempts=1" in w for w in d_ok.get("warnings", [])), d_ok)

    def test_close_fails_when_capability_gaps_omitted(self):
        self.register([reg_task("t1")])
        self.finish([judgement("t1")])
        doc = {"goal": "demo", "integration_pass": True, "decisions": 1, "autonomy_stops": 0, "throttle_events": 0,
               "max_concurrency": 1, "critical_path_min": 20, "plugin_version": "0.25.4"}
        d1 = self.rec("close", "--file", "-", stdin=json.dumps(doc), rc=1)  # a warning until 2026-12-27
        self.assertFalse(d1["ok"], d1)
        self.assertTrue(any("capability_gaps" in p for p in d1["problems"]), d1["problems"])
        # Explicit capability_gaps: [] clears the problem
        doc["capability_gaps"] = []
        d2 = self.rec("close", "--file", "-", stdin=json.dumps(doc))
        self.assertTrue(d2["ok"], d2)
        self.assertEqual(d2["problems"], [])

    def test_by_assist_separates_f_channel_and_group_tracks_assumed_model(self):
        rows = [
            base_task("m1", channel="A", tier="T4", model="opus", effort="high"),
            base_task("f1", channel="F", tier="T4", model="codex:gpt-5", effort="xhigh", flags=["model:assumed"]),
            base_task("f2", channel="F", tier="T4", model="codex:gpt-5", effort="xhigh", flags=["model:assumed"]),
            base_task("a1", channel="W", tier="T3", assist="codex", model="codex:gpt-5", effort="high"),
            {"type": "run", "run_id": "r1", "project": "p", "tasks": 4, "integration_pass": True,
             "plugin_version_at_start": "0.25.4", "plugin_version": "0.25.4"},
        ]
        p = os.path.join(self.tmp, "r1.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows))
        rep = json.loads(subprocess.run([sys.executable, METRICS, p, "--format", "json"],
                                        capture_output=True, text=True, check=True).stdout)
        ba = {g["key"]: g for g in rep["by_assist"]}
        self.assertEqual(ba["main/T4"]["n"], 1)
        self.assertEqual(ba["fed/T4"]["n"], 2)
        self.assertEqual(ba["assist:codex/T3"]["n"], 1)
        bm = {g["key"]: g for g in rep["by_model"]}
        self.assertEqual(bm["codex:gpt-5/xhigh"]["assumed_model_n"], 2)
        self.assertEqual(bm["opus/high"]["assumed_model_n"], 0)
        md = subprocess.run([sys.executable, METRICS, p, "--format", "md"],
                            capture_output=True, text=True, check=True).stdout
        self.assertIn("含假设模型 2 条", md)
        self.assertIn("## 3d. 辅助执行者 / 联邦外部会话 vs 主宿主", md)
        self.assertIn("fed/T4", md)
        # Also verify 3d renders when ONLY channel=="F" exists (no assist field)
        p_fed = os.path.join(self.tmp, "r2.jsonl")
        with open(p_fed, "w", encoding="utf-8") as fh:
            for x in (rows[0], rows[1], {"type": "run", "run_id": "r1", "project": "p", "tasks": 2,
                                         "integration_pass": True, "plugin_version_at_start": "0.25.4"}):
                fh.write(json.dumps(x, ensure_ascii=False) + "\n")
        md_fed = subprocess.run([sys.executable, METRICS, p_fed, "--format", "md"],
                                capture_output=True, text=True, check=True).stdout
        self.assertIn("fed/T4", md_fed)
        # Export-anon preserves assumed_model_n and fed/T4
        anon = json.loads(subprocess.run([sys.executable, METRICS, p, "--export-anon"],
                                         capture_output=True, text=True, check=True).stdout)
        self.assertEqual(anon["summary"]["by_assist"], rep["by_assist"])
        self.assertEqual(anon["summary"]["by_model"], rep["by_model"])

    def test_lint_catches_missing_rounds_meta_gap_unknown_key_and_found_issue_enums(self):
        rows = [
            # w1: rework + independent_review.ran=true without review_rounds, and missing host
            base_task("w1", host=None, review_outcome="rework", attempts=2,
                      independent_review={"ran": True, "trigger": "high", "reviewer": "s-review", "findings": 1, "major": 0}),
            # w2: looks like pass, no independent_review, but REV-w2-R2 exists (even with empty found_issues)
            base_task("w2", review_outcome="pass", attempts=1),
            # rev1: bad found_issues severity ("medium") and stage ("premerge")
            base_task("REV-w1-R1", kind="review", verify_level="doc",
                      found_issues=[{"severity": "minor", "origin_task_id": "w1", "stage": "review"},
                                    {"severity": "medium", "origin_task_id": "w2", "stage": "premerge"}]),
            base_task("REV-w2-R2", kind="review", verify_level="doc", found_issues=[]),
            # run missing project and using legacy capability_gaps[].status key
            {"type": "run", "run_id": "r1", "tasks": 4, "integration_pass": True,
             "plugin_version_at_start": "0.25.4", "plugin_version": "0.25.4",
             "capability_gaps": [{"kind": "host", "task_id": "w1", "remedy": "degrade",
                                  "status": "resolved", "degraded": False, "user_accepted": None}]},
        ]
        # Remove host key completely on w1 so missing_run_meta triggers
        del rows[0]["host"]
        p = os.path.join(self.tmp, "r1.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in rows))
        r = subprocess.run([sys.executable, METRICS, p, "--lint", "--format", "json"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        res = json.loads(r.stdout)
        ws = res["warnings"]
        # missing_run_meta: project + w1 host
        meta = [w for w in ws if w["kind"] == "missing_run_meta"]
        self.assertEqual({(w["task_id"], w["field"]) for w in meta}, {(None, "project"), ("w1", "host")})
        # unknown_key: capability_gaps[0].status with resolved_by hint
        uk = [w for w in ws if w["kind"] == "unknown_key"]
        self.assertEqual(len(uk), 1)
        self.assertEqual(uk[0]["field"], "capability_gaps[0].status")
        self.assertIn("resolved_by", uk[0]["message"])
        # invalid_enum: found_issues[1].severity and found_issues[1].stage
        ie = [w for w in ws if w["kind"] == "invalid_enum"]
        self.assertEqual({w["field"] for w in ie}, {"found_issues[1].severity", "found_issues[1].stage"})
        # missing_review_rounds: both w1 and w2 (REV-w2-R2 caught even with empty found_issues!)
        mrr = [w for w in ws if w["kind"] == "missing_review_rounds"]
        self.assertEqual({w["task_id"] for w in mrr}, {"w1", "w2"})


if __name__ == "__main__":
    unittest.main()
