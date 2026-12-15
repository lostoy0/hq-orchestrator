"""C5 of the 2026-12-15 cross review (.hq/retro/2026-12-15-cross-review.md, CX-D8, A-10).

`issues.severity_max` is the worst problem of the whole task. A major caught in review plus a minor the user
reported on the same task used to count as a major that escaped to the user (Codex pk-stats/mixed.py: the same two
problems on two tasks gave 0). Severity is now recorded per stage (`issues.severity_by_stage`); a record without it
that cannot be placed is counted as unknown, not as an escape. A found major that cannot be attributed to the task
that introduced it used to vanish into an "unattributed" count without severity; it is now listed with a signal.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py")
sys.path.insert(0, os.path.join(ROOT, "skills", "hq", "scripts"))
import metrics  # noqa: E402


def task(tid, run_id="r", **kw):
    t = {"type": "task", "run_id": run_id, "task_id": tid, "kind": "code", "tier": "T2", "risk": "low",
         "model": "sonnet", "effort": "medium", "channel": "A", "attempts": 1, "verify_level": "code",
         "verify_evidence": "unit tests passed", "verify_pass": True, "review_outcome": "pass",
         "issues": {"review": 0, "integration": 0, "user": 0, "severity_max": "none"}}
    t.update(kw)
    return t


def issues(review=0, integration=0, user=0, sev="none", stage=None):
    i = {"review": review, "integration": integration, "user": user, "severity_max": sev}
    if stage is not None:
        i["severity_by_stage"] = stage
    return i


def run(run_id, version):
    return {"type": "run", "run_id": run_id, "tasks": 5, "plugin_version": version, "plugin_version_at_start": version}


def mixed(case):
    """Codex pk-stats/mixed.py: every run has one task whose review caught a major; after the change the user
    reports one minor typo on the same task (same_task) or on another one (other_task)."""
    rows = []
    for rid, ver in (("before", "0.24.4"), ("after", "0.24.5")):
        for k in range(5):
            audit = k == 0
            new = rid == "after" and ((case == "same_task" and k == 0) or (case == "other_task" and k == 1))
            rows.append(task("t%d" % k, rid, review_outcome="pass_with_fixes" if audit else "pass",
                             issues=issues(review=int(audit), user=int(new),
                                           sev="major" if audit else "minor" if new else "none")))
        rows.append(run(rid, ver))
    return rows


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, rows, name="r.jsonl"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        return p

    def cli(self, *args, rc=0):
        r = subprocess.run([sys.executable, SCRIPT] + [str(a) for a in args], capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def rep(self, rows, *args):
        return json.loads(self.cli(self.write(rows), *args, "--format", "json").stdout)

    def code(self, rows, *args):
        return next(g for g in self.rep(rows, *args)["by_verify_level"] if g["key"] == "code")


class MixedStages(Base):
    def test_old_record_same_task_is_unknown_not_escaped(self):
        g = self.code(mixed("same_task"), "--since-version", "0.24.5")
        self.assertEqual((g["escaped_major"], g["escaped_major_unknown"]), (0, 1))

    def test_other_task_unchanged(self):
        g = self.code(mixed("other_task"), "--since-version", "0.24.5")
        self.assertEqual((g["escaped_major"], g["escaped_major_unknown"]), (0, 0))

    def test_stage_severity_tells_them_apart(self):
        rows = mixed("same_task")  # rows[6] is t0 of the "after" run
        rows[6]["issues"] = issues(review=1, user=1, sev="major", stage={"review": "major", "user": "minor"})
        g = self.code(rows, "--since-version", "0.24.5")
        self.assertEqual((g["escaped_major"], g["escaped_major_unknown"]), (0, 0))
        rows[6]["issues"] = issues(review=1, user=1, sev="major", stage={"review": "minor", "user": "major"})
        g = self.code(rows, "--since-version", "0.24.5")
        self.assertEqual((g["escaped_major"], g["escaped_major_unknown"]), (1, 0))

    def test_old_record_whose_major_can_only_be_later(self):
        rows = [task("t0", issues=issues(user=1, sev="major")), task("t1", issues=issues(review=2, sev="major")),
                task("t2", issues=issues(integration=1, sev="major")), run("r", "0.24.6")]
        g = self.code(rows)
        self.assertEqual((g["escaped_major"], g["escaped_major_unknown"]), (2, 0))

    def test_major_without_any_count_is_unknown(self):
        rows = [task("t0", issues={"severity_max": "major"}), task("t1", issues=issues(sev="major")), run("r", "0.24.6")]
        g = self.code(rows)
        self.assertEqual((g["escaped_major"], g["escaped_major_unknown"]), (0, 2))

    def test_criterion_is_not_met_while_unknown(self):
        cl = os.path.join(self.tmp, "CHANGELOG.md")
        with open(cl, "w", encoding="utf-8") as fh:
            fh.write("## v0.24.5\n\n### x\n- **验收判定**：`by_verify_level[key=code].escaped_major <= 0 n>=5`\n"
                     "- **状态**：待验证\n")
        res = json.loads(self.cli(self.write(mixed("same_task")), "--check-changelog", cl, "--format", "json").stdout)
        c = res[0]["criteria"][0]
        self.assertEqual((c["value"], c["verdict"]), (0, "样本不足"))
        self.assertIn("severity_by_stage", c["note"])
        self.assertNotEqual(res[0]["verdict"], "未达到")  # it used to be 未达到 (escaped_major 1)

    def test_md_column_only_when_unknown(self):
        md = self.cli(self.write(mixed("same_task"))).stdout
        self.assertIn("漏网 major 未知", md)
        md = self.cli(self.write(mixed("other_task"))).stdout
        self.assertNotIn("漏网 major 未知", md)

    def test_check_run_validates_stage_severity(self):
        rows = [task("t0", issues=issues(review=1, user=1, sev="minor", stage={"review": "major", "user": "bad", "merge": "none"})),
                dict(run("r", "0.24.6"), tasks=1)]
        p = self.write(rows)
        res = json.loads(self.cli(p, "--check-run", "r", "--format", "json", rc=1).stdout)
        txt = "\n".join(res["problems"])
        self.assertIn("severity_by_stage.user", txt)
        self.assertIn("severity_by_stage.merge", txt)
        self.assertIn("severity_max", txt)  # a major in review but severity_max minor
        ok = [task("t0", issues=issues(review=1, user=1, sev="major", stage={"review": "major", "user": "minor"})),
              dict(run("r", "0.24.6"), tasks=1)]
        self.assertTrue(json.loads(self.cli(self.write(ok), "--check-run", "r", "--format", "json").stdout)["ok"])


class UnattributedMajor(Base):
    def rows(self):
        # the real 20261127-1520-trim run: p4's review found a major in p3, whose line was never written
        return [task("p1"), task("p2"),
                task("p4", kind="review", found_issues=[{"severity": "major", "origin_task_id": "p3"},
                                                        {"severity": "minor", "origin_task_id": "p1"},
                                                        {"severity": "minor", "origin_task_id": "p2"}]),
                dict(run("r", "0.24.6"), tasks=3)]

    def test_counted_with_severity(self):
        q = self.rep(self.rows())["quality"]["overall"]
        self.assertEqual((q["unattributed_found_issues"], q["unattributed_major"]), (1, 1))

    def test_signal(self):
        rep = self.rep(self.rows())
        s = [x for x in rep["signals"] if "归不到来源任务" in x["message"]]
        self.assertEqual(len(s), 1)
        self.assertEqual((s[0]["n"], s[0]["confidence"]), (1, "strong"))
        self.assertIn("p3", s[0]["message"])

    def test_md_shows_the_major(self):
        md = self.cli(self.write(self.rows())).stdout
        self.assertIn("major 1", md)

    def test_blocks_escaped_major_criterion(self):
        rows = self.rows() + [task("p5"), task("p6")]
        rows[3]["tasks"] = 5
        rep = metrics.build(metrics.load([self.write(rows)])[0], 0)
        res = metrics.eval_expr("by_verify_level[key=code].escaped_major <= 0 n>=5", rep)
        self.assertEqual(res["verdict"], "样本不足")
        self.assertIn("归不到来源任务", res["note"])

    def test_attribute_signature_unchanged(self):
        a = {"task_id": "a"}
        rv = {"task_id": "r", "found_issues": [{"severity": "major", "origin_task_id": "zz"}]}
        self.assertEqual(metrics.attribute([a, rv]), ({}, 1))


if __name__ == "__main__":
    unittest.main()
