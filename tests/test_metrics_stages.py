"""E3 (wave 3): stage runs into the retro. metrics.py groups the stage skills' run records by blueprint id
(`<blueprint run_id>-<stage>`, hq-blueprint) and sums the fields they already write -- stage, stage_mode,
review_rounds, review_findings, open_assumptions -- with each field's missing rate. With fewer than 3 stage runs
it only lists observations: no per-stage summary, no signal."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py")


def srun(rid, stage, **kw):
    r = {"type": "run", "run_id": rid, "project": "p", "plugin_version": "0.24.6", "tasks": 0,
         "started_at": "2026-12-1%sT10:00:00Z" % (len(rid) % 10), "stage": stage}
    r.update(kw)
    return r


def full(rid, stage, rounds=2, **kw):
    kw.setdefault("stage_mode", "create")
    kw.setdefault("review_findings", {"blocker": 0, "major": 1, "minor": 3, "accepted": 3, "rejected": 1,
                                      "deferred": 0, "unresolved": 0})
    kw.setdefault("open_assumptions", 2)
    return srun(rid, stage, review_rounds=rounds, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def rep(self, recs, fmt="json"):
        with open(os.path.join(self.d, "r.jsonl"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(x, ensure_ascii=False) for x in recs) + "\n")
        p = subprocess.run([sys.executable, SCRIPT, self.d, "--format", fmt], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout) if fmt == "json" else p.stdout


class NoStages(Base):
    def test_no_stage_runs(self):
        recs = [{"type": "run", "run_id": "r1", "project": "p", "tasks": 1},
                {"type": "task", "run_id": "r1", "task_id": "t1"}]
        self.assertIsNone(self.rep(recs)["stages"])
        self.assertNotIn("阶段运行", self.rep(recs, fmt="md"))


class FewSamples(Base):
    RECS = [srun("bp1", "blueprint", stages_run=["prd", "design", "plan"]),
            full("bp1-prd", "prd"), full("bp1-plan", "plan", rounds=3)]

    def test_grouped_by_blueprint(self):
        st = self.rep(self.RECS)["stages"]
        self.assertEqual(st["runs"], 2)
        bp = {b["blueprint"]: b for b in st["blueprints"]}["bp1"]
        self.assertEqual([x["stage"] for x in bp["stages"]], ["prd", "plan"])
        self.assertEqual(bp["stages_run"], ["prd", "design", "plan"])
        self.assertEqual(bp["missing_stages"], ["design"])      # listed in stages_run, no run record
        self.assertEqual(bp["review_rounds"], 5)
        self.assertEqual(bp["review_findings"]["major"], 2)
        self.assertEqual(bp["open_assumptions"], 4)

    def test_insufficient_sample_only_observes(self):
        rep = self.rep(self.RECS)
        st = rep["stages"]
        self.assertEqual(st["sample"], "insufficient")
        self.assertIsNone(st["by_stage"])
        self.assertTrue(any("样本不足" in x for x in st["observations"]))
        self.assertFalse([s for s in rep["signals"] if s["scope"] == "stages"])


class Enough(Base):
    RECS = [srun("bp1", "blueprint", stages_run=["prd", "plan"]),
            full("bp1-prd", "prd", rounds=1), full("bp1-plan", "plan", rounds=2),
            srun("bp2", "blueprint", stages_run=["plan"]),
            full("bp2-plan", "plan", rounds=4, open_assumptions=None),
            srun("solo", "plan", stage_mode="complete", review_rounds="two")]   # a stage run outside any blueprint

    def test_summary_by_stage(self):
        st = self.rep(self.RECS)["stages"]
        self.assertEqual((st["runs"], st["sample"]), (4, "enough"))
        plan = {x["stage"]: x for x in st["by_stage"]}["plan"]
        self.assertEqual(plan["n"], 3)
        self.assertEqual(plan["review_rounds_median"], 3)       # 2 and 4; "two" is not a number
        self.assertEqual(plan["review_findings"]["minor"], 6)
        self.assertEqual(plan["open_assumptions"], 2)

    def test_missing_rates(self):
        st = self.rep(self.RECS)["stages"]
        m = st["missing"]
        self.assertEqual(m["stage_mode"], 0)
        self.assertEqual(m["review_rounds"], 0.25)      # the invalid "two" counts as missing
        self.assertEqual(m["review_findings"], 0.25)
        self.assertEqual(m["open_assumptions"], 0.5)    # null and absent
        self.assertEqual(m["stage_records"], 0)         # every stage in stages_run has its record

    def test_standalone_stage_run(self):
        st = self.rep(self.RECS)["stages"]
        loose = {b["blueprint"]: b for b in st["blueprints"]}[None]
        self.assertEqual([x["run_id"] for x in loose["stages"]], ["solo"])

    def test_longest_blueprint_prefix_wins(self):
        recs = [srun("bp", "blueprint", stages_run=["prd"]), srun("bp-x", "blueprint", stages_run=["prd"]),
                full("bp-x-prd", "prd"), full("bp-prd", "prd"), full("bp-x-plan", "plan")]
        st = self.rep(recs)["stages"]
        groups = {b["blueprint"]: [x["run_id"] for x in b["stages"]] for b in st["blueprints"]}
        self.assertEqual(groups["bp-x"], ["bp-x-prd", "bp-x-plan"])
        self.assertEqual(groups["bp"], ["bp-prd"])

    def test_sparse_field_signal(self):
        recs = [full("a-%d" % i, "plan", open_assumptions=None) for i in range(3)] + [full("a-9", "prd")]
        sig = [s for s in self.rep(recs)["signals"] if s["scope"] == "stages"]
        self.assertEqual(len(sig), 1)
        self.assertIn("open_assumptions", sig[0]["message"])
        self.assertEqual(sig[0].get("data"), "sparse")

    def test_markdown(self):
        md = self.rep(self.RECS, fmt="md")
        self.assertIn("## 6g. 阶段运行（按蓝图编号）", md)
        self.assertIn("缺失率", md)
        self.assertIn("| bp1 |", md)


if __name__ == "__main__":
    unittest.main()
