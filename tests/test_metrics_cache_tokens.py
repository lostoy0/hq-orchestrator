"""C8 of the 2026-12-15 cross review (.hq/retro/2026-12-15-cross-review.md, A-13, AG-08 #6).

The A channel only gets a total that includes cache reads, so `tokens` (input + output + cache_write) is written
null and the total went into notes (`subagent_tokens=...`): on the repository's real runs the token coverage was 0%
while about 2.85 million tokens sat in notes. A separate field `tokens_incl_cache_read` holds that total; it is
summarized on its own and never mixed into `tokens`. Notes written the old way are read as a fallback.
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


def task(tid, **kw):
    t = {"type": "task", "run_id": "r", "task_id": tid, "kind": "code", "tier": "T2", "model": "sonnet",
         "effort": "medium", "channel": "A", "tokens": None}
    t.update(kw)
    return t


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)

    def write(self, rows):
        p = os.path.join(self.tmp, "r.jsonl")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
        return p

    def cli(self, *args, rc=0):
        r = subprocess.run([sys.executable, SCRIPT] + [str(a) for a in args], capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r.stdout

    def rep(self, rows):
        return json.loads(self.cli(self.write(rows), "--format", "json"))


class CacheReadTotal(Base):
    def rows(self):
        return [task("a", tokens_incl_cache_read=73000),
                task("b", notes="subagent_tokens=208636+225464+237978"),  # old records: three attempts
                task("c", notes="主会话复核；subagent_tokens=154400+170351（首次+修复，分不出缓存读取）"),
                task("d", tokens=1200, cost_usd=0.4),                       # B channel: the usual tokens
                task("e", notes="no usage")]

    def test_separate_totals(self):
        u = self.rep(self.rows())["usage_incl_cache_read"]
        self.assertEqual((u["n"], u["tasks"], u["from_notes"]), (3, 5, 2))
        self.assertEqual(u["sum"], 73000 + 208636 + 225464 + 237978 + 154400 + 170351)

    def test_not_mixed_into_tokens(self):
        r = self.rep(self.rows())
        self.assertEqual(r["coverage"]["fields"]["tokens"]["n"], 1)
        self.assertEqual(r["coverage"]["fields"]["tokens_incl_cache_read"]["n"], 3)
        t2 = r["by_tier"][0]
        self.assertEqual((t2["tokens_n"], t2["avg_tokens"]), (1, 1200))
        self.assertEqual(t2["tokens_incl_cache_read_n"], 3)
        code = next(c for c in r["cost"] if c["key"] == "code")
        self.assertEqual((code["tokens_n"], code["tokens_incl_cache_read_n"]), (1, 3))
        self.assertAlmostEqual(code["avg_tokens_incl_cache_read"], (73000 + 672078 + 324751) / 3)

    def test_field_wins_over_notes_and_bad_values_are_ignored(self):
        rows = [task("a", tokens_incl_cache_read=5000, notes="subagent_tokens=9"),
                task("b", tokens_incl_cache_read=-3), task("c", tokens_incl_cache_read="73k"),
                task("d", tokens_incl_cache_read=True), task("e", notes="xsubagent_tokens=7")]
        u = self.rep(rows)["usage_incl_cache_read"]
        self.assertEqual((u["n"], u["sum"], u["from_notes"]), (1, 5000, 0))

    def test_md_section(self):
        md = self.cli(self.write(self.rows()))
        self.assertIn("含缓存读取", md)
        self.assertIn("1,069,829", md)
        # old data without the field and without notes: the cost table looks as before
        md = self.cli(self.write([task("x", tokens=10)]))
        self.assertNotIn("含缓存读取", md.split("## 5. 开销")[1].split("## 6")[0])

    def test_check_run_type(self):
        p = self.write([task("a", tokens_incl_cache_read="73k", review_outcome="pass", attempts=1, verify_pass=False),
                        {"type": "run", "run_id": "r", "tasks": 1, "plugin_version": "0.24.6"}])
        res = json.loads(self.cli(p, "--check-run", "r", "--format", "json", rc=1))
        self.assertTrue(any("tokens_incl_cache_read" in x for x in res["problems"]), res["problems"])

    def test_changelog_sample_size(self):
        rep = metrics.build(metrics.load([self.write(self.rows())])[0], 0)
        res = metrics.eval_expr("by_tier[key=T2].avg_tokens_incl_cache_read <= 1000000", rep)
        self.assertEqual(res["n"], 3)


if __name__ == "__main__":
    unittest.main()
