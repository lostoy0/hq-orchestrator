"""v0.12.0: run-level capability_gaps — statistics, 6f section, unapproved-degrade signal, export, check-changelog."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "metrics.py")
sys.path.insert(0, os.path.join(ROOT, "skills", "hq", "scripts"))
import metrics  # noqa: E402


def task(i, run_id="r1", **kw):
    t = {"type": "task", "run_id": run_id, "task_id": "t%d" % i, "tier": "T2", "kind": "code"}
    t.update(kw)
    return t


def run(run_id="r1", gaps=None, **kw):
    r = {"type": "run", "run_id": run_id, "project": "SECRET-PROJECT", "goal": "SECRET-GOAL"}
    if gaps is not None:
        r["capability_gaps"] = gaps
    r.update(kw)
    return r


def gap(kind="network", task_id="t1", remedy="env_change", resolved_by="user", degraded=False, user_accepted=None):
    return {"kind": kind, "task_id": task_id, "remedy": remedy, "resolved_by": resolved_by,
            "degraded": degraded, "user_accepted": user_accepted}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, rows, name="r.jsonl"):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n")
        return p

    def out(self, rows, *args):
        p = subprocess.run([sys.executable, SCRIPT, self.path(rows), *args], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def rep(self, rows):
        return json.loads(self.out(rows, "--format", "json"))

    def cap(self, gaps, **runkw):
        return self.rep([task(1), task(2), task(3), run(gaps=gaps, **runkw)])["capability_gaps"]


class StatsTest(Base):
    def test_counts(self):
        gaps = [
            gap("network", "t1", "env_change", "user"),
            gap("network", "t2", "degrade", "degraded", True, True),       # degraded with consent
            gap("credential", "t2", "credential", "unresolved"),
            gap("local", None, "handoff_local", "local_session"),
            gap("purchase", "t3", "degrade", "degraded", True, False),     # degraded without consent
            gap("tool", "t3", "install", "self"),
            gap("weird-kind", "t1", "magic", "whatever", True),            # unapproved (user_accepted missing)
        ]
        c = self.cap(gaps)
        self.assertEqual((c["n"], c["total"], c["runs_with_gaps"]), (1, 7, 1))
        self.assertEqual(c["by_kind"], {"network": 2, "credential": 1, "local": 1, "purchase": 1, "tool": 1,
                                        "permission": 0, "host": 0, "other": 1})
        self.assertEqual(c["by_remedy"]["degrade"], 2)
        self.assertEqual(c["by_remedy"]["other"], 1)
        self.assertEqual(c["by_remedy"]["handoff_local"], 1)
        self.assertEqual(c["by_resolved_by"], {"self": 1, "user": 1, "local_session": 1, "degraded": 2,
                                               "unresolved": 1, "other": 1})
        self.assertEqual(c["degraded"], 3)
        self.assertEqual(c["degraded_unapproved"], 2)
        self.assertEqual(c["unresolved"], 1)
        self.assertEqual(c["unapproved_items"], [{"run_id": "r1", "task_id": "t3", "kind": "purchase"},
                                                 {"run_id": "r1", "task_id": "t1", "kind": "other"}])

    def test_missing_resolved_by_is_unresolved(self):
        c = self.cap([{"kind": "host"}, {"kind": "host", "resolved_by": None}, {"kind": "host", "resolved_by": "user"}])
        self.assertEqual((c["unresolved"], c["by_resolved_by"]["unresolved"]), (2, 2))
        self.assertEqual(c["by_remedy"]["other"], 3)  # remedy missing -> other

    def test_runs_with_gaps_across_runs(self):
        rows = [task(1), task(1, "r2"), task(1, "r3"),
                run("r1", [gap()]), run("r2", []), run("r3", [gap(), gap("host", None, "none", "unresolved")])]
        c = self.rep(rows)["capability_gaps"]
        self.assertEqual((c["n"], c["runs_with_gaps"], c["total"]), (3, 2, 3))

    def test_task_id_null_or_non_string_in_unapproved_items(self):
        c = self.cap([gap(task_id=None, degraded=True), gap(task_id=7, degraded=True)])
        self.assertEqual([x["task_id"] for x in c["unapproved_items"]], [None, None])


class MdTest(Base):
    def rows(self, gaps):
        return [task(1), task(2), run(gaps=gaps)]

    def test_section_and_table(self):
        md = self.out(self.rows([gap("network", "t1", "env_change", "user"),
                                 gap("network", "t2", "degrade", "degraded", True, False),
                                 gap("local", None, "handoff_local", "local_session")]))
        self.assertIn("## 6f. 能力缺口", md)
        self.assertIn("| kind | 缺口数 | 补救方式分布 | 解决方式分布 | 降级交付 | 其中未经同意 |", md)
        self.assertIn("| network | 2 | env_change×1、degrade×1 | user×1、degraded×1 | 1 | 1 |", md)
        self.assertIn("| local | 1 | handoff_local×1 | local_session×1 | 0 | 0 |", md)
        self.assertIn("未经用户同意的降级交付（1 项）", md)
        self.assertIn("- [r1/t2] network", md)
        # section order: 6e/6d < 6f < 7
        self.assertLess(md.index("## 6f."), md.index("## 7. 信号"))
        self.assertLess(md.index("## 6. 自主性"), md.index("## 6f."))

    def test_no_field_no_section_and_empty_json(self):
        rows = [task(1), task(2), task(3), run()]
        self.assertNotIn("6f", self.out(rows))
        self.assertEqual(self.rep(rows)["capability_gaps"], {})

    def test_old_fixtures_unchanged(self):
        md = subprocess.run([sys.executable, SCRIPT, os.path.join(ROOT, "tests", "fixtures")],
                            capture_output=True, text=True).stdout
        self.assertNotIn("能力缺口", md)

    def test_empty_list_reports_zero_gaps(self):
        md = self.out(self.rows([]))
        self.assertIn("## 6f. 能力缺口", md)
        self.assertIn("没有记录到能力缺口", md)
        c = self.rep(self.rows([]))["capability_gaps"]
        self.assertEqual((c["n"], c["total"], c["degraded_unapproved"]), (1, 0, 0))


class SignalTest(Base):
    def sigs(self, gaps):
        return [s for s in self.rep([task(1), task(2), run(gaps=gaps)])["signals"] if s["scope"] == "capability_gaps"]

    def test_unapproved_degrade_signals_with_one_occurrence(self):
        s = self.sigs([gap("network", "t2", "degrade", "degraded", True, False)])
        self.assertEqual(len(s), 1)
        self.assertIn("出现未经用户同意的降级交付 1 次", s[0]["message"])
        self.assertIn("r1/t2 network", s[0]["message"])
        self.assertIn("能力缺口协议", s[0]["message"])
        self.assertEqual(s[0]["n"], 1)
        self.assertEqual(s[0]["confidence"], "strong")  # rule violation: never weak, no sample-size gate
        self.assertNotIn("data", s[0])

    def test_not_weak_in_md(self):
        md = self.out([task(1), run(gaps=[gap(degraded=True)])])
        line = [x for x in md.splitlines() if "出现未经用户同意的降级交付" in x][0]
        self.assertNotIn("弱", line)
        self.assertLess(md.index("## 7. 信号"), md.index(line))

    def test_user_accepted_degrade_no_signal(self):
        self.assertEqual(self.sigs([gap("network", "t2", "degrade", "degraded", True, True)]), [])

    def test_undegraded_gap_no_signal(self):
        self.assertEqual(self.sigs([gap(degraded=False, user_accepted=False), gap("host", resolved_by="unresolved")]), [])

    def test_many_items_truncated(self):
        s = self.sigs([gap(task_id="t%d" % i, degraded=True) for i in range(12)])
        self.assertIn("12 次", s[0]["message"])
        self.assertIn("等共 12 项", s[0]["message"])

    def test_no_signal_for_old_data(self):
        sigs = self.rep([task(1), task(2), run()])["signals"]
        self.assertFalse([s for s in sigs if s["scope"] == "capability_gaps"])


class DirtyDataTest(Base):
    def test_field_not_a_list(self):
        for bad in ("oops", {"kind": "network"}, 5, True):
            rows = [task(1), run(capability_gaps=bad)]
            rep = self.rep(rows)
            self.assertEqual(rep["capability_gaps"], {}, bad)
            self.assertNotIn("6f", self.out(rows))
        self.assertEqual(self.rep([task(1), run(capability_gaps=None)])["capability_gaps"], {})

    def test_items_not_objects(self):
        c = self.cap(["network", 3, None, [], gap("tool", "t1", "install", "self")])
        self.assertEqual((c["n"], c["total"], c["by_kind"]["tool"]), (1, 1, 1))

    def test_string_and_numeric_booleans_do_not_count(self):
        c = self.cap([gap(degraded="true"), gap(degraded=1), gap(degraded=True, user_accepted="yes"),
                      gap(degraded=True, user_accepted=1)])
        self.assertEqual(c["degraded"], 2)  # only the real booleans; "true" / 1 are not degraded
        self.assertEqual(c["degraded_unapproved"], 2)  # "yes" / 1 are not an acceptance

    def test_non_string_enums(self):
        c = self.cap([{"kind": ["network"], "remedy": {"a": 1}, "resolved_by": 3, "task_id": ["t1"], "degraded": True},
                      {"kind": 5, "remedy": None, "resolved_by": [], "degraded": None}])
        self.assertEqual((c["total"], c["by_kind"]["other"], c["by_remedy"]["other"]), (2, 2, 2))
        self.assertEqual(c["by_resolved_by"]["other"], 2)
        self.assertEqual(c["degraded_unapproved"], 1)
        md = self.out([task(1), run(gaps=[{"kind": ["x"], "degraded": True}])])
        self.assertIn("6f", md)

    def test_export_with_dirty_data_does_not_crash(self):
        rows = [task(1), run(gaps=["x", {"kind": {"a": 1}, "remedy": [1], "task_id": {"x": 1}, "degraded": "yes"}, 7])]
        out = json.loads(self.out(rows, "--export-anon", "--raw"))
        recs = [r for r in out["records"] if r["type"] == "run"]
        self.assertEqual(recs[0]["capability_gaps"], [{"kind": "other", "task_id": None, "remedy": "other",
                                                      "resolved_by": None, "degraded": None, "user_accepted": None}])
        for bad in ("oops", {"a": 1}):
            out = json.loads(self.out([task(1), run(capability_gaps=bad)], "--export-anon", "--raw"))
            self.assertNotIn("capability_gaps", [r for r in out["records"] if r["type"] == "run"][0])


class ExportTest(Base):
    def test_export_keeps_only_enums_and_booleans(self):
        gaps = [
            {"kind": "network", "task_id": "t2", "remedy": "env_change", "resolved_by": "user", "degraded": False,
             "user_accepted": None, "note": "FREE-TEXT-SECRET", "detail": "sk-live-abc"},
            {"kind": "my-secret-kind", "task_id": "not-in-run", "remedy": "ssh me@host", "resolved_by": "token=abc",
             "degraded": True, "user_accepted": "SECRET-STRING"},
            {"kind": "local", "task_id": "t1", "remedy": "degrade", "resolved_by": "degraded", "degraded": True,
             "user_accepted": True},
        ]
        rows = [task(1), task(2, title="SECRET-TITLE"), run(gaps=gaps)]
        text = self.out(rows, "--export-anon", "--raw")
        for secret in ("FREE-TEXT-SECRET", "sk-live-abc", "my-secret-kind", "ssh me@host", "token=abc",
                       "SECRET-STRING", "not-in-run", "SECRET-PROJECT", "SECRET-GOAL", "SECRET-TITLE"):
            self.assertNotIn(secret, text)
        out = json.loads(text)
        rec = [r for r in out["records"] if r["type"] == "run"][0]
        self.assertEqual(rec["capability_gaps"], [
            {"kind": "network", "task_id": "t2", "remedy": "env_change", "resolved_by": "user", "degraded": False,
             "user_accepted": None},
            {"kind": "other", "task_id": None, "remedy": "other", "resolved_by": "other", "degraded": True,
             "user_accepted": None},
            {"kind": "local", "task_id": "t1", "remedy": "degrade", "resolved_by": "degraded", "degraded": True,
             "user_accepted": True},
        ])
        for g in rec["capability_gaps"]:
            self.assertEqual(set(g), {"kind", "task_id", "remedy", "resolved_by", "degraded", "user_accepted"})
        # the summary built from the anonymized records gives the same counts as the raw data would
        c = out["summary"]["capability_gaps"]
        self.assertEqual((c["total"], c["degraded"], c["degraded_unapproved"]), (3, 2, 1))
        self.assertEqual(c["unapproved_items"][0]["kind"], "other")
        self.assertTrue(c["unapproved_items"][0]["run_id"].startswith("r-"))

    def test_task_id_follows_task_sequence_numbers(self):
        # tasks listed as c, a, b: sequence ids are t1, t2, t3; the same mapping as the task records use
        rows = [{"type": "task", "run_id": "r1", "task_id": "c"}, {"type": "task", "run_id": "r1", "task_id": "a"},
                {"type": "task", "run_id": "r1", "task_id": "b"}, run(gaps=[gap(task_id="a"), gap(task_id="b"),
                                                                              gap(task_id="zzz"), gap(task_id=None)])]
        out = json.loads(self.out(rows, "--export-anon", "--raw"))
        r = [x for x in out["records"] if x["type"] == "run"][0]
        self.assertEqual([g["task_id"] for g in r["capability_gaps"]], ["t2", "t3", None, None])
        self.assertEqual([t["task_id"] for t in out["records"] if t["type"] == "task"], ["t1", "t2", "t3"])

    def test_no_field_not_exported(self):
        out = json.loads(self.out([task(1), run()], "--export-anon", "--raw"))
        self.assertNotIn("capability_gaps", [r for r in out["records"] if r["type"] == "run"][0])
        self.assertEqual(out["summary"]["capability_gaps"], {})

    def test_empty_list_stays_a_report_of_zero_gaps(self):
        out = json.loads(self.out([task(1), run(gaps=[])], "--export-anon", "--raw"))
        self.assertEqual([r for r in out["records"] if r["type"] == "run"][0]["capability_gaps"], [])
        self.assertEqual(out["summary"]["capability_gaps"]["total"], 0)


class ChangelogTest(Base):
    def changelog(self, expr, version="0.12.0"):
        p = os.path.join(self.tmp.name, "CHANGELOG.md")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("# CHANGELOG\n\n## v%s\n\n### 能力缺口\n- **状态**：待验证\n- **验收判定**：`%s`\n" % (version, expr))
        return p

    def verdict(self, rows, expr, version="0.12.0"):
        cl = self.changelog(expr, version)
        res = json.loads(self.out(rows, "--check-changelog", cl, "--format", "json"))
        return res[0]["criteria"][0], res[0]["verdict"]

    def runs(self, n_runs, bad_in=()):
        rows = []
        for i in range(n_runs):
            rid = "r%d" % i
            rows += [task(1, rid), task(2, rid)]
            gaps = [gap("network", "t1", "degrade", "degraded", True, i not in bad_in)] if i % 2 == 0 else []
            rows.append(run(rid, gaps, plugin_version_at_start="0.12.0"))
        return rows

    def test_zero_unapproved_reached(self):
        c, v = self.verdict(self.runs(4), "capability_gaps.degraded_unapproved <= 0")
        self.assertEqual((c["value"], c["n"], v), (0, 4, "达到"))  # n = runs that carry the field

    def test_unapproved_not_reached(self):
        c, v = self.verdict(self.runs(4, bad_in=(0,)), "capability_gaps.degraded_unapproved <= 0")
        self.assertEqual((c["value"], v), (1, "未达到"))

    def test_too_few_runs_is_insufficient(self):
        c, v = self.verdict(self.runs(2), "capability_gaps.degraded_unapproved <= 0")
        self.assertEqual((c["n"], v), (2, "样本不足"))

    def test_n_option_and_other_fields(self):
        c, v = self.verdict(self.runs(2), "capability_gaps.degraded_unapproved <= 0 n>=2")
        self.assertEqual(v, "达到")
        c, v = self.verdict(self.runs(4), "capability_gaps.total >= 2")
        self.assertEqual((c["value"], v), (2, "达到"))
        c, v = self.verdict(self.runs(4), "capability_gaps.unresolved <= 0")
        self.assertEqual((c["value"], v), (0, "达到"))

    def test_old_data_is_insufficient_not_reached(self):
        rows = [task(i, "r%d" % i) for i in range(4)] + [run("r%d" % i, plugin_version_at_start="0.12.0") for i in range(4)]
        c, v = self.verdict(rows, "capability_gaps.degraded_unapproved <= 0")
        self.assertEqual((c["value"], v), (None, "样本不足"))

    def test_by_kind_path(self):
        c, v = self.verdict(self.runs(4), "capability_gaps.by_kind.network >= 2")
        self.assertEqual((c["value"], v), (2, "达到"))


class UnitTest(unittest.TestCase):
    def test_capability_gaps_function_on_empty(self):
        self.assertEqual(metrics.capability_gaps({}), {})
        self.assertEqual(metrics.capability_gaps({"r": {"run": None, "tasks": [], "merges": []}}), {})


if __name__ == "__main__":
    unittest.main()
