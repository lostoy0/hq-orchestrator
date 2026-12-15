import importlib.util
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "scale.py")

spec = importlib.util.spec_from_file_location("scale", SCRIPT)
scale = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scale)

T0 = datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc)


def cli(*args, stdin=None):
    p = subprocess.run([sys.executable, SCRIPT, *args], input=stdin, capture_output=True, text=True)
    return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else None), p.stderr


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def at(minutes):
    return (T0 + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


class ShardCount(unittest.TestCase):
    def test_example_600_units(self):
        # 600 pages x 1.5 min, target 40, limit 20, reserve 0: ceil(900/40)=23 > 20 -> 20 shards, not 4 modules
        p = scale.shard_plan(600, 1.5, overhead_min=8, target_min=40, limit=20, reserve=0)
        self.assertEqual(p["shards"], 20)
        self.assertGreaterEqual(p["shards"], 16)
        self.assertLessEqual(p["shards"], 20)
        self.assertEqual((p["usable_slots"], p["reserve"]), (20, 0))
        self.assertAlmostEqual(p["shard_min"], 900 / 20 + 8, places=1)
        self.assertLess(p["batch_eta_min"], 70)  # about an hour instead of 2.5-4 h
        # 53 min > 1.25 x 40: still over target, and the limit needed is reserve + min(units, by_target)
        self.assertTrue(p["over_target"])
        self.assertEqual(p["needed_limit"], 23)

    def test_low_limit_is_over_target_and_says_needed_limit(self):
        p = scale.shard_plan(600, 1.5, overhead_min=8, target_min=40, limit=4)
        self.assertEqual(p["shards"], 4)
        self.assertTrue(p["over_target"])
        self.assertEqual(p["needed_limit"], 23)
        self.assertGreater(p["needed_limit"], 4)
        self.assertIn("并发上限 4 不够", p["why"])
        self.assertIn("23", p["why"])
        self.assertIn("remote_concurrency", p["why"])
        p = scale.shard_plan(600, 1.5, limit=4, reserve=2)
        self.assertEqual((p["usable_slots"], p["shards"], p["needed_limit"]), (2, 2, 25))

    def test_by_workload_when_slots_suffice(self):
        p = scale.shard_plan(100, 2, overhead_min=8, target_min=40, limit=20)
        self.assertEqual(p["shards"], 5)  # ceil(200/40)

    def test_small_task_is_one_shard(self):
        self.assertEqual(scale.shard_plan(4, 3, limit=20)["shards"], 1)
        self.assertEqual(scale.shard_plan(1, 100, limit=20)["shards"], 1)

    def test_never_more_shards_than_units(self):
        self.assertEqual(scale.shard_plan(3, 60, overhead_min=1, limit=20)["shards"], 3)

    def test_overhead_ratio_reduces_shards(self):
        # 40 units x 1 min, target 10 -> 4 shards of 10+8 min: overhead 44% > 30% -> fewer shards
        p = scale.shard_plan(40, 1, overhead_min=8, target_min=10, limit=20)
        self.assertLess(p["shards"], 4)
        self.assertLessEqual(p["overhead_ratio"], 0.3)

    def test_low_limit_keeps_all_slots(self):
        self.assertEqual(scale.shard_plan(600, 1.5, limit=4)["usable_slots"], 4)

    def test_units_file_split_is_even_and_contiguous(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "units.txt")
            write(f, "\n".join("page-%03d" % i for i in range(600)))
            rc, o, _ = cli("shards", "--units-file", f, "--unit-min", "1.5", "--limit", "20")
            self.assertEqual(rc, 0)
            sizes = [len(x) for x in o["assignment"]]
            self.assertEqual(len(sizes), 20)
            self.assertLessEqual(max(sizes) - min(sizes), 1)
            self.assertEqual(o["assignment"][0][0], "page-000")
            self.assertEqual([u for s in o["assignment"] for u in s], ["page-%03d" % i for i in range(600)])


class Straggler(unittest.TestCase):
    def test_resplit_when_far_behind(self):
        r = scale.straggler_check({"id": "s1", "elapsed_min": 90, "est_min": 40, "done": 20, "total": 150},
                                  target_min=40, overhead_min=8, free_slots=3)
        self.assertEqual(r["action"], "resplit")
        self.assertLessEqual(r["new_sessions"], 3)
        self.assertLess(r["eta_after_min"], r["remaining_min"])
        self.assertEqual(r["extra_overhead_min"], r["new_sessions"] * 8)

    def test_near_done_is_not_split(self):
        # projected 2.7x estimate, but only ~20 min left (< 2 x target)
        r = scale.straggler_check({"id": "s2", "elapsed_min": 90, "est_min": 40, "done": 120, "total": 150},
                                  free_slots=3)
        self.assertEqual((r["action"], r["reason"]), ("none", "near_done"))

    def test_on_track(self):
        r = scale.straggler_check({"id": "s3", "elapsed_min": 30, "est_min": 40, "done": 20, "total": 30},
                                  free_slots=3)
        self.assertEqual(r["reason"], "on_track")

    def test_boundary_exactly_two_targets_left_not_split(self):
        # rate 1 unit/min after overhead; remaining 80 units = 80 min = exactly 2 x target -> near_done
        r = scale.straggler_check({"id": "b", "elapsed_min": 108, "est_min": 40, "done": 100, "total": 180},
                                  target_min=40, overhead_min=8, free_slots=2)
        self.assertEqual(r["reason"], "near_done")
        r = scale.straggler_check({"id": "b", "elapsed_min": 108, "est_min": 40, "done": 100, "total": 181},
                                  target_min=40, overhead_min=8, free_slots=2)
        self.assertEqual(r["action"], "resplit")

    def test_no_free_slot_only_reports(self):
        r = scale.straggler_check({"id": "s1", "elapsed_min": 90, "est_min": 40, "done": 20, "total": 150}, free_slots=0)
        self.assertEqual(r["action"], "report")

    def test_cli_respects_slot_budget(self):
        shards = [{"id": "a", "elapsed_min": 90, "est_min": 40, "done": 20, "total": 150},
                  {"id": "b", "elapsed_min": 90, "est_min": 40, "done": 20, "total": 150}]
        rc, o, _ = cli("straggler", "--free-slots", "2", stdin=json.dumps(shards))
        self.assertEqual(sum(s.get("new_sessions", 0) for s in o["shards"]), 2)
        self.assertEqual(o["free_slots_left"], 0)

    def test_progress_line(self):
        text = "x\nHQ-PROGRESS done=3 total=40\n...\nHQ-PROGRESS done=12 total=40 rework=1\n"
        self.assertEqual(scale.parse_progress(text), {"done": 12, "total": 40, "rework": 1})
        self.assertIsNone(scale.parse_progress("no progress here"))


class Delivery(unittest.TestCase):
    def test_mention_in_intermediate_commit_is_not_delivery(self):
        body = "[hq/s3] 修复排序\n\n交付段待补记\nSTATUS: DONE\nVERIFY: 待补\n"
        self.assertFalse(scale.check_delivery(body)["delivered"])
        self.assertFalse(scale.check_delivery("本次交付了一半，交付说明稍后补")["delivered"])

    def test_heading_with_verify(self):
        body = "[hq/s3] done\n\n## 交付\nSTATUS: DONE\nBRANCH: hq/s3 @ abc\nVERIFY: vitest related 41 passed\n"
        r = scale.check_delivery(body)
        self.assertTrue(r["delivered"])

    def test_heading_without_verify_result(self):
        for v in ("VERIFY: none", "VERIFY: 待补", "VERIFY:", ""):
            body = "## 交付\nSTATUS: DONE\n%s\n" % v
            self.assertFalse(scale.check_delivery(body)["delivered"], v)

    def test_heading_but_partial(self):
        self.assertFalse(scale.check_delivery("## 交付\nSTATUS: PARTIAL\nVERIFY: 3 passed\n")["delivered"])

    def test_blockers_block_delivery(self):
        r = scale.check_delivery("## 交付\nSTATUS: DONE\nVERIFY: 3 passed\nBLOCKERS: 打不开网页原文，只有搜索摘要\n")
        self.assertFalse(r["delivered"])
        self.assertEqual(r["reason"], "section_with_blockers")
        for v in ("none", "无", "<没有就写 none>"):
            body = "## 交付\nSTATUS: DONE\nVERIFY: 3 passed\nBLOCKERS: %s\n" % v
            self.assertTrue(scale.check_delivery(body)["delivered"], v)
        # BLOCKERS ends a multi-line VERIFY block; the list below it belongs to BLOCKERS (2026-12-15, B1:
        # it used to be dropped, now it counts as a blocker even after "none")
        body = "## 交付\nSTATUS: DONE\nVERIFY:\n- pytest 3 passed\nBLOCKERS: none\n- 不应算进 VERIFY\n"
        r = scale.check_delivery(body)
        self.assertNotIn("不应算进", r["verify"])
        self.assertEqual((r["delivered"], r["reason"], r["blockers"]),
                         (False, "section_with_blockers", ["不应算进 VERIFY"]))
        r = scale.check_delivery("## 交付\nSTATUS: DONE\nVERIFY:\n- pytest 3 passed\nBLOCKERS: none\nRISKS: none\n")
        self.assertEqual((r["delivered"], r["verify"]), (True, "- pytest 3 passed"))

    def test_verify_outside_section_does_not_count(self):
        body = "## 交付\nSTATUS: DONE\n## 其他\nVERIFY: 3 passed\n"
        self.assertFalse(scale.check_delivery(body)["delivered"])

    def test_done_file_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "done.json")
            write(f, json.dumps({"status": "DONE", "verify": "12 passed"}))
            self.assertEqual(cli("delivered", "--done-file", f)[0], 0)
            write(f, json.dumps({"status": "DONE", "verify": ""}))
            self.assertEqual(cli("delivered", "--done-file", f)[0], 1)
        self.assertEqual(cli("delivered", stdin="交付段待补记")[0], 1)


class LayeredVerify(unittest.TestCase):
    def test_related_by_default(self):
        r = scale.test_scope(["apps/web/src/pages/orders/List.tsx", "apps/web/src/pages/orders/List.test.tsx"])
        self.assertEqual(r["scope"], "related")

    def test_shared_foundation_escalates(self):
        for f in ("apps/web/vite.config.ts", "packages/ui/test-utils/render.ts", "package.json", "tsconfig.base.json"):
            self.assertEqual(scale.test_scope([f])["scope"], "full", f)

    def test_project_foundation_globs_and_rule(self):
        self.assertEqual(scale.test_scope(["src/store/global.ts"], ["src/store/**"])["scope"], "full")
        self.assertEqual(scale.test_scope(["src/a.ts"], require_full=True)["reason"], "project_rule")


class GroupMerge(unittest.TestCase):
    def test_one_group_per_checkin(self):
        delivered = [{"id": "s1", "files": ["a/x.ts"]}, {"id": "s2", "files": ["b/y.ts"]},
                     {"id": "s3", "files": ["c/z.ts"]}]
        r = scale.merge_group(delivered)
        self.assertEqual(r["group"], ["s1", "s2", "s3"])
        self.assertEqual(r["verify_files"], ["a/x.ts", "b/y.ts", "c/z.ts"])

    def test_overlap_owned_file_and_deps_defer(self):
        delivered = [{"id": "s1", "files": ["a/x.ts", "shared/sort.ts"]},
                     {"id": "s2", "files": ["shared/sort.ts", "b/y.ts"]},
                     {"id": "s3", "files": ["a/x.ts"]},
                     {"id": "s4", "files": ["d/w.ts"], "depends_on": ["s9"]}]
        r = scale.merge_group(delivered, pending=[{"id": "s9", "eta_min": 30}], owners={"shared/sort.ts": "fix"})
        reasons = {d["id"]: d["reason"] for d in r["deferred"]}
        self.assertEqual(reasons["s1"], "touches_owned_file")
        self.assertEqual(reasons["s2"], "touches_owned_file")
        self.assertEqual(reasons["s4"], "depends_on:s9")
        self.assertEqual(r["group"], ["s3"])

    def test_dependency_order_inside_group(self):
        r = scale.merge_group([{"id": "b", "files": ["b"], "depends_on": ["a"]}, {"id": "a", "files": ["a"]}])
        self.assertEqual(r["group"], ["a", "b"])

    def test_short_wait_for_almost_done_shards(self):
        r = scale.merge_group([{"id": "s1", "files": ["a"]}],
                              pending=[{"id": "s2", "eta_min": 4}, {"id": "s3", "eta_min": 25}], wait_max_min=10)
        self.assertEqual((r["wait_min"], r["wait_for"]), (4, ["s2"]))

    def test_locate_path_hit_is_checked_first(self):
        group = [{"id": "s1", "files": ["web/orders/List.tsx"]}, {"id": "s2", "files": ["web/users/Form.tsx"]},
                 {"id": "s3", "files": ["web/billing/Pay.tsx"]}]
        r = scale.locate(group, ["web/users/Form.test.tsx"])
        self.assertEqual(r["check_first"], ["s2"])
        self.assertNotIn("clean", r)  # 2026-12-15, B3: nobody is cleared before the kept group re-runs the failures
        self.assertEqual((r["next"]["action"], r["next"]["revert_and_retest"], r["next"]["kept"]),
                         ("revert_and_retest", ["s2"], ["s1", "s3"]))

    def test_locate_unknown_bisects(self):
        group = [{"id": "s1", "files": ["a/x.ts"]}, {"id": "s2", "files": ["b/y.ts"]}]
        r = scale.locate(group, ["e2e/flow.spec.ts"])
        self.assertEqual(r["check_first"], [])
        self.assertEqual(r["next"]["action"], "bisect")


# ---- regression tests for the independent review (fix-scale.md) ----------------------------

class ShardFormulaEdges(unittest.TestCase):
    def test_major1_exact_multiple_of_target_is_not_one_more_shard(self):
        self.assertEqual(scale.shard_plan(400, 1.1, 0, 44, limit=100)["shards"], 10)
        self.assertEqual(scale.shard_plan(7, 0.1, 0, 0.7, limit=100)["shards"], 1)

    def test_formula_matches_spec(self):
        # n = max(1, min(usable, by_target, units)), then drop shards while overhead ratio > max (+tol)
        for units, um, ov, t, lim, res, ratio in [(600, 1.5, 8, 40, 20, 0, 0.3), (40, 1, 8, 10, 20, 0, 0.3),
                                                  (100, 2, 8, 40, 20, 3, 0.3), (3, 60, 1, 40, 20, 0, 0.3),
                                                  (10, 1, 3, 1, 50, 0, 0.3)]:
            work = units * um
            by_t = max(1, scale.math.ceil(round(work / t, 9)))
            n = max(1, min(max(1, lim - res), by_t, units))
            while n > 1 and ov / (work / n + ov) > ratio + 1e-9:
                n -= 1
            p = scale.shard_plan(units, um, ov, t, limit=lim, reserve=res, max_overhead_ratio=ratio)
            self.assertEqual(p["shards"], n, (units, um))
            # 2026-12-15, B5: needed_limit is the limit that gives the most shards after the overhead rule, and is
            # only above the limit when that is faster (it was res + min(units, by_target), overhead ignored)
            best = max(1, min(units, by_t))
            while best > 1 and ov / (work / best + ov) > ratio + 1e-9:
                best -= 1
            self.assertEqual(p["needed_limit"], res + best if best > n or res + best <= lim else lim)

    def test_overhead_ratio_exactly_at_limit_keeps_shard(self):
        # 70 units x 1 min, target 7 -> 10 shards of 7 + 3 min: overhead exactly 30%, kept
        p = scale.shard_plan(70, 1, 3, 7, limit=10, max_overhead_ratio=0.3)
        self.assertEqual(p["shards"], 10)
        self.assertAlmostEqual(p["overhead_ratio"], 0.3)

    def test_over_target_at_exactly_125_percent_is_false(self):
        # one unit of 42 min + 8 overhead = 50 == 1.25 x 40 -> not over target
        self.assertFalse(scale.shard_plan(1, 42, 8, 40, limit=5)["over_target"])
        p = scale.shard_plan(1, 100, 8, 40, limit=5)
        self.assertTrue(p["over_target"])
        self.assertNotIn("不够", p["why"])  # more slots would not help a single long unit

    def test_bad_input_raises(self):
        for kw in ({"units": 0}, {"unit_min": float("nan")}, {"target_min": 0}, {"limit": 0}, {"reserve": -1}):
            args = dict(units=10, unit_min=1.0, target_min=40.0, limit=4, reserve=0)
            args.update(kw)
            with self.assertRaises(ValueError, msg=str(kw)):
                scale.shard_plan(args["units"], args["unit_min"], 8, args["target_min"],
                                 limit=args["limit"], reserve=args["reserve"])

    def test_cli_limit_required_and_bad_numbers_exit_2(self):
        self.assertEqual(cli("shards", "--units", "10", "--unit-min", "1")[0], 2)
        for bad in (["--target-min", "0"], ["--unit-min", "nan"], ["--unit-min", "inf"], ["--limit", "0"],
                    ["--reserve", "-1"]):
            args = ["shards", "--units", "10", "--unit-min", "1", "--limit", "4"] + bad
            rc, _, err = cli(*args)
            self.assertEqual(rc, 2, bad)
            self.assertNotIn("Traceback", err)
        rc, o, _ = cli("shards", "--units", "600", "--unit-min", "1.5", "--limit", "4")
        self.assertEqual((rc, o["shards"], o["over_target"], o["needed_limit"]), (0, 4, True, 23))

    def test_units_file_weights_and_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "u.txt")
            write(f, "a\t0\nb\t0\nc\t0\nd\t0\n")
            parts = scale.split_units(scale.read_units_file(f), 2)
            self.assertEqual(parts, [["a", "b"], ["c", "d"]])
            write(f, "a\t-3\nb\tnan\nc\tinf\nd\n")
            parts = scale.split_units(scale.read_units_file(f), 4)
            self.assertEqual(parts, [["a"], ["b"], ["c"], ["d"]])
            write(f, "x\n" * 5)
            rc, _, err = cli("shards", "--units", "7", "--units-file", f, "--unit-min", "1", "--limit", "4")
            self.assertEqual(rc, 2)
            self.assertIn("does not match", err)
            rc, _, err = cli("shards", "--units-file", os.path.join(d, "missing.txt"), "--unit-min", "1", "--limit", "4")
            self.assertEqual(rc, 2)
            self.assertNotIn("Traceback", err)

    def test_split_never_leaves_empty_shards_and_fields_follow(self):
        items = [("big", 100.0)] + [("s%d" % i, 1.0) for i in range(3)]
        parts = scale.split_units(items, 4)
        self.assertEqual(len(parts), 4)
        self.assertTrue(all(parts))
        self.assertEqual([u for p in parts for u in p], [n for n, _ in items])
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "u.txt")
            write(f, "big\t100\ns0\ns1\ns2\n")
            rc, o, _ = cli("shards", "--units-file", f, "--unit-min", "30", "--limit", "10", "--overhead-min", "0")
            self.assertEqual(rc, 0)
            self.assertEqual(o["shards"], len(o["assignment"]))
            self.assertAlmostEqual(o["units_per_shard"], 4 / o["shards"], places=1)


class StragglerEdges(unittest.TestCase):
    def test_major2_projection_exactly_twice_estimate_is_on_track(self):
        r = scale.straggler_check({"id": "a", "est_min": 21, "elapsed_min": 11.4, "done": 1, "total": 10},
                                  target_min=1, overhead_min=8, free_slots=2)
        self.assertEqual((r["action"], r["reason"]), ("none", "on_track"))

    def test_major2_remaining_exactly_twice_target_is_near_done(self):
        # rate 1/3.4 units per min; 9 units left = 30.6 min; target 15.3 -> exactly 2 x target
        r = scale.straggler_check({"id": "a", "est_min": 5, "elapsed_min": 11.4, "done": 1, "total": 10},
                                  target_min=15.3, overhead_min=8, free_slots=2)
        self.assertEqual(r["reason"], "near_done")

    def test_major3_never_more_pieces_than_remaining_units(self):
        r = scale.straggler_check({"id": "a", "est_min": 30, "elapsed_min": 400, "done": 1, "total": 2},
                                  free_slots=3)
        self.assertNotEqual(r["action"], "resplit")
        self.assertEqual((r["action"], r["reason"]), ("report", "straggler_unsplittable"))
        r = scale.straggler_check({"id": "a", "est_min": 30, "elapsed_min": 400, "done": 1, "total": 4},
                                  free_slots=3)
        self.assertEqual(r["action"], "resplit")
        self.assertLessEqual(r["new_sessions"] + 1, r["remaining_units"])
        diffs = [b - a for a, b in zip(r["split"], r["split"][1:])]
        self.assertTrue(all(d >= 1 for d in diffs), r["split"])
        self.assertEqual(r["split"][-1], 3)
        self.assertEqual(r["ranges"][0][0], 2)
        self.assertEqual(r["ranges"][-1][1], 4)

    def test_split_is_strictly_increasing_for_many_shapes(self):
        for total in range(3, 40):
            for free in range(1, 8):
                r = scale.straggler_check({"id": "x", "est_min": 1, "elapsed_min": 1000, "done": 1, "total": total},
                                          target_min=1, overhead_min=0, free_slots=free)
                if r["action"] == "resplit":
                    sp = r["split"]
                    self.assertTrue(all(b > a for a, b in zip(sp, sp[1:])), (total, free, sp))

    def test_bad_shard_values(self):
        base = {"id": "a", "elapsed_min": 90, "est_min": 40}
        for bad in ({"done": "20", "total": 150}, {"done": 20, "total": "150"}, {"done": True, "total": 150},
                    {"done": 20, "total": True}, {"done": 20, "total": 0}, {"done": -1, "total": 150}):
            r = scale.straggler_check(dict(base, elapsed_min=60, **bad), free_slots=3)
            self.assertEqual((r["action"], r["reason"]), ("none", "no_progress_data"), bad)
            # 2026-12-15, B2 (B-10): past 2 x the estimate, no usable progress is reported, never re-split
            r = scale.straggler_check(dict(base, **bad), free_slots=3)
            self.assertEqual((r["action"], r["reason"]), ("report", "stalled_zero_progress"), bad)
        r = scale.straggler_check({"id": "a", "elapsed_min": -5, "est_min": 40, "done": 2, "total": 10})
        self.assertEqual(r["reason"], "no_progress_data")
        for est in (0, -10, "40"):
            r = scale.straggler_check({"id": "a", "elapsed_min": 90, "est_min": est, "done": 20, "total": 150},
                                      free_slots=1)
            self.assertEqual(r["est_min"], 40.0)
            self.assertTrue(r["est_min_defaulted"])

    def test_cli_bad_shapes_and_now(self):
        for bad in ("[1, 2]", '"str"', '{"shards": [1]}', '{"x": 1}'):
            rc, _, err = cli("straggler", stdin=bad)
            self.assertEqual(rc, 2, bad)
            self.assertNotIn("Traceback", err)
        rc, _, err = cli("straggler", "--now", "yesterday", stdin="[]")
        self.assertEqual(rc, 2)
        self.assertIn("--now", err)
        rc, o, _ = cli("straggler", "--now", at(90), stdin=json.dumps(
            [{"id": "a", "started_at": at(0), "est_min": 40, "done": 20, "total": 150}]))
        self.assertEqual((rc, o["shards"][0]["elapsed_min"]), (0, 90.0))


class Replan(unittest.TestCase):
    def shard(self, i, done, elapsed=58, total=100, unit_est=1.0, **kw):
        d = {"id": "s%d" % i, "elapsed_min": elapsed, "est_min": 108, "done": done, "total": total,
             "unit_min_est": unit_est}
        d.update(kw)
        return d

    def test_unit_time_underestimated_across_shards_replans(self):
        # measured (58-8)/20 = 2.5 min per unit vs 1.0 planned: +150% on all 4 shards
        shards = [self.shard(i, 20) for i in range(4)]
        rp = scale.replan(shards, target_min=40, overhead_min=8, free_slots=6)
        self.assertIsNotNone(rp)
        self.assertAlmostEqual(rp["measured_unit_min"], 2.5)
        self.assertEqual(rp["remaining_units"], 320)
        self.assertEqual(rp["running"], 4)
        p = scale.shard_plan(320, 2.5, 8, 40, limit=4 + 6)
        self.assertEqual(rp["shards_for_remaining"], p["shards"])
        self.assertEqual(rp["new_sessions"], min(6, p["shards"] - 4))
        self.assertLessEqual(rp["new_sessions"], 6)

    def test_new_sessions_limited_by_free_slots(self):
        shards = [self.shard(i, 20) for i in range(4)]
        self.assertEqual(scale.replan(shards, free_slots=1)["new_sessions"], 1)
        self.assertEqual(scale.replan(shards, free_slots=0)["new_sessions"], 0)

    def test_needs_three_shards_ten_percent_done_and_agreement(self):
        self.assertIsNone(scale.replan([self.shard(i, 20) for i in range(2)], free_slots=4))
        # under 10% done does not count
        self.assertIsNone(scale.replan([self.shard(i, 5, elapsed=20.5) for i in range(4)], free_slots=4))
        # exactly 10% counts: (33-8)/10 = 2.5
        self.assertIsNotNone(scale.replan([self.shard(i, 10, elapsed=33) for i in range(3)], free_slots=4))
        # two fast, two slow: no agreement
        mixed = [self.shard(0, 20), self.shard(1, 20), self.shard(2, 20, elapsed=13), self.shard(3, 20, elapsed=13)]
        self.assertIsNone(scale.replan(mixed, free_slots=4))
        # missing unit_min_est: not measured
        self.assertIsNone(scale.replan([self.shard(i, 20, unit_est=None) for i in range(4)], free_slots=4))

    def test_error_exactly_fifty_percent_is_not_a_replan(self):
        # (38-8)/20 = 1.5 vs 1.0: +50% exactly
        self.assertIsNone(scale.replan([self.shard(i, 20, elapsed=38) for i in range(3)], free_slots=4))
        self.assertIsNotNone(scale.replan([self.shard(i, 20, elapsed=38.2) for i in range(3)], free_slots=4))

    def test_overestimate_also_replans(self):
        # (18-8)/20 = 0.5 vs 2.0: -75%
        rp = scale.replan([self.shard(i, 20, elapsed=18, unit_est=2.0) for i in range(3)], free_slots=2)
        self.assertIsNotNone(rp)
        self.assertLess(rp["median_error"], 0)

    def test_delivered_shards_not_running(self):
        shards = [self.shard(i, 20) for i in range(3)] + [self.shard(9, 100, delivered=True)]
        rp = scale.replan(shards, free_slots=2)
        self.assertEqual((rp["running"], rp["remaining_units"]), (3, 240))

    def test_cli_has_top_level_replan(self):
        rc, o, _ = cli("straggler", "--free-slots", "2", stdin=json.dumps([self.shard(i, 20) for i in range(3)]))
        self.assertEqual(rc, 0)
        self.assertIsNotNone(o["replan"])
        rc, o, _ = cli("straggler", stdin=json.dumps(
            [{"id": "a", "elapsed_min": 30, "est_min": 40, "done": 20, "total": 30}]))
        self.assertIn("replan", o)
        self.assertIsNone(o["replan"])


class ProgressEdges(unittest.TestCase):
    def test_non_numeric_values_are_dropped(self):
        self.assertEqual(scale.parse_progress("HQ-PROGRESS done=37 total=150,"), {"done": 37, "total": 150})
        self.assertEqual(scale.parse_progress("HQ-PROGRESS done=37/150 total=150"), {"total": 150})
        self.assertEqual(scale.parse_progress("HQ-PROGRESS done=3 total=nan rework=true"), {"done": 3})
        self.assertEqual(scale.parse_progress('{"done": "37", "total": 150}'), {"total": 150})
        self.assertEqual(scale.parse_progress('{"done": true, "total": 150}'), {"total": 150})
        self.assertIsNone(scale.parse_progress('{"done": "x"}'))
        self.assertIsNone(scale.parse_progress('[1, 2]'))

    def test_quoted_or_echoed_lines_do_not_count(self):
        text = ("HQ-PROGRESS done=10 total=40\n"
                "> HQ-PROGRESS done=99 total=99\n"
                'echo "HQ-PROGRESS done=98 total=99"\n'
                "brief says: print `HQ-PROGRESS done=<n> total=<N>`\n"
                "```\nHQ-PROGRESS done=97 total=99\n```\n")
        self.assertEqual(scale.parse_progress(text), {"done": 10, "total": 40})

    def test_log_prefixes_are_allowed(self):
        self.assertEqual(scale.parse_progress("2026-11-27T10:00:00Z HQ-PROGRESS done=5 total=40\n"),
                         {"done": 5, "total": 40})
        self.assertEqual(scale.parse_progress("[worker s3] HQ-PROGRESS done=6 total=40\n"), {"done": 6, "total": 40})

    def test_cli_missing_file(self):
        rc, _, err = cli("progress", "--file", "/nonexistent/progress.json")
        self.assertEqual(rc, 2)
        self.assertNotIn("Traceback", err)
        self.assertEqual(cli("progress", stdin="nothing")[0], 1)


class DeliveryEdges(unittest.TestCase):
    def test_major4_empty_status_is_not_delivered_not_a_crash(self):
        r = scale.check_delivery("## 交付\nSTATUS:\nVERIFY: ok\n")
        self.assertEqual((r["delivered"], r["reason"]), (False, "section_status_not_done"))
        rc, _, err = cli("delivered", stdin="## 交付\nSTATUS:\nVERIFY: ok\n")
        self.assertEqual(rc, 1)
        self.assertNotIn("Traceback", err)

    def test_last_section_wins(self):
        body = ("## 交付\nSTATUS: PARTIAL\nVERIFY: 待补记\n\n后续修复\n\n"
                "## 交付\nSTATUS: DONE\nVERIFY: vitest related 41 passed\n")
        self.assertTrue(scale.check_delivery(body)["delivered"])
        body = "## 交付\nSTATUS: DONE\nVERIFY: 12 passed\n\n## 交付\nSTATUS: PARTIAL\nVERIFY: 3 passed\n"
        self.assertFalse(scale.check_delivery(body)["delivered"])

    def test_field_formats(self):
        for st in ("STATUS：DONE", "**STATUS:** DONE", "**STATUS**: DONE", "- STATUS: DONE", "status: done",
                   "STATUS: **DONE**"):
            body = "## 交付\n%s\nVERIFY: 12 passed\n" % st
            self.assertTrue(scale.check_delivery(body)["delivered"], st)
        self.assertTrue(scale.check_delivery("## 交付\nSTATUS: DONE\n- **VERIFY：** 12 passed\n")["delivered"])
        self.assertTrue(scale.check_delivery("### **交付**\nSTATUS: DONE\nVERIFY: 12 passed\n")["delivered"])
        # the template line copied verbatim is not a status
        self.assertFalse(scale.check_delivery(
            "## 交付\nSTATUS: DONE | PARTIAL | NEEDS_INPUT | FAILED\nVERIFY: 12 passed\n")["delivered"])

    def test_code_blocks_are_ignored(self):
        body = "说明\n```\n## 交付\nSTATUS: DONE\nVERIFY: 12 passed\n```\n"
        self.assertFalse(scale.check_delivery(body)["delivered"])
        body = "## 交付\nSTATUS: DONE\n```bash\n# run the tests\nnpm test\n```\nVERIFY: 12 passed\n"
        self.assertTrue(scale.check_delivery(body)["delivered"])
        body = "## 交付\nSTATUS: DONE\n```\nVERIFY: 12 passed\n```\n"
        self.assertFalse(scale.check_delivery(body)["delivered"])

    def test_placeholder_verify(self):
        for v in ("待补记（稍后）", "pending", "Pending.", "未验证", "not run", "暂无", "待定", "<命令及结果>",
                  "<!-- fill -->", "TBD", "n/a", "…", "N/A", "todo"):
            body = "## 交付\nSTATUS: DONE\nVERIFY: %s\n" % v
            self.assertFalse(scale.check_delivery(body)["delivered"], v)
        for v in ("pytest 12 passed", "未运行 e2e；单元测试 12 passed", "npm test: 0 failed"):
            self.assertTrue(scale.check_delivery("## 交付\nSTATUS: DONE\nVERIFY: %s\n" % v)["delivered"], v)

    def test_done_file_shapes(self):
        cases = [({"status": " DONE ", "verify": "12 passed"}, True),
                 ({"status": "done", "verify": ["pytest 12 passed", "tsc ok"]}, True),
                 ({"status": "DONE", "verify": True}, False),
                 ({"status": "DONE", "verify": ["待补记"]}, False),
                 ({"status": "DONE", "verify": []}, False),
                 ({"status": "DONE", "verify": "pending"}, False),
                 ({"status": True, "verify": "12 passed"}, False),
                 ([1, 2], False)]
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "done.json")
            for data, want in cases:
                write(f, json.dumps(data))
                self.assertEqual(scale.check_done_file(f)["delivered"], want, data)
            self.assertEqual(scale.check_done_file(os.path.join(d, "missing.json"))["reason"], "done_file_unreadable")


class TestScopeEdges(unittest.TestCase):
    def test_major5_dot_paths_match_foundation(self):
        r = scale.test_scope([".github/workflows/ci.yml", ".eslintrc.json"], [])
        self.assertEqual(r["scope"], "full")
        self.assertEqual(len(r["foundation_hits"]), 2)
        self.assertEqual(scale.test_scope([".storybook/main.ts"])["scope"], "full")
        self.assertEqual(scale.test_scope(["./.github/workflows/ci.yml"])["scope"], "full")
        self.assertEqual(scale.test_scope([".config/app.ts"], [".config/**"])["scope"], "full")

    def test_prefix_only_and_backslashes(self):
        self.assertEqual(scale.norm_path("./././a/b.ts"), "a/b.ts")
        self.assertEqual(scale.norm_path(".hidden/x"), ".hidden/x")
        self.assertEqual(scale.norm_path("src\\store\\a.ts"), "src/store/a.ts")
        self.assertEqual(scale.test_scope(["src\\store\\a.ts"], ["src/store/**"])["scope"], "full")
        self.assertEqual(scale.test_scope(["src/a.ts"], ["./src/a.ts"])["scope"], "full")

    def test_monorepo_manifests(self):
        for f in ("services/api/go.mod", "crates/core/Cargo.toml", "packages/py/pyproject.toml",
                  "apps/web/Makefile", "apps/web/pnpm-lock.yaml", "apps/web/yarn.lock", "go.mod", "Makefile"):
            self.assertEqual(scale.test_scope([f])["scope"], "full", f)
        self.assertEqual(scale.test_scope(["src/makefile_utils.ts"])["scope"], "related")


class MergeGroupEdges(unittest.TestCase):
    def test_duplicate_ids_are_deferred_not_dropped(self):
        r = scale.merge_group([{"id": "s1", "files": ["a"]}, {"id": "s1", "files": ["b"]}, {"id": "s2", "files": ["c"]}])
        self.assertEqual(r["group"], ["s2"])
        self.assertIn({"id": "s1", "reason": "duplicate_id"}, r["deferred"])

    def test_cycles_and_self_dependency(self):
        r = scale.merge_group([{"id": "a", "files": ["a"], "depends_on": ["b"]},
                               {"id": "b", "files": ["b"], "depends_on": ["a"]},
                               {"id": "c", "files": ["c"], "depends_on": ["c"]},
                               {"id": "d", "files": ["d"], "depends_on": ["a"]},
                               {"id": "e", "files": ["e"]}])
        reasons = {d["id"]: d["reason"] for d in r["deferred"]}
        self.assertEqual(reasons["a"], "dependency_cycle")
        self.assertEqual(reasons["b"], "dependency_cycle")
        self.assertEqual(reasons["c"], "dependency_cycle")
        self.assertEqual(reasons["d"], "depends_on:a")
        self.assertEqual(r["group"], ["e"])

    def test_missing_id_never_in_group(self):
        r = scale.merge_group([{"files": ["a"]}, {"id": "s2", "files": ["b"]}])
        self.assertEqual(r["group"], ["s2"])
        self.assertEqual(r["deferred"][0]["reason"], "missing_id")

    def test_wait_never_negative_and_string_eta(self):
        r = scale.merge_group([{"id": "s1", "files": ["a"]}], pending=[{"id": "s2", "eta_min": -5}])
        self.assertEqual(r["wait_min"], 0)
        r = scale.merge_group([{"id": "s1", "files": ["a"]}], pending=[{"id": "s2", "eta_min": "4"}])
        self.assertEqual((r["wait_min"], r["wait_for"]), (4, ["s2"]))
        r = scale.merge_group([{"id": "s1", "files": ["a"]}], pending=[{"id": "s2", "eta_min": 10}], wait_max_min=10)
        self.assertEqual(r["wait_for"], ["s2"])  # exactly at the limit still waits

    def test_delivered_and_pending_does_not_wait_for_itself(self):
        r = scale.merge_group([{"id": "s1", "files": ["a"]}, {"id": "s2", "files": ["b"], "depends_on": ["s1"]}],
                              pending=[{"id": "s1", "eta_min": 3}])
        self.assertEqual(r["group"], ["s1", "s2"])
        self.assertEqual(r["wait_for"], [])
        self.assertEqual(r["ignored_pending"], ["s1"])

    def test_directory_owners_lists_and_none(self):
        owners = {"shared/": "fix", "./lib/util.ts": ["s1", "s3"], "free.ts": None}
        r = scale.merge_group([{"id": "s1", "files": ["lib/util.ts"]},
                               {"id": "s2", "files": ["shared/sort/index.ts"]},
                               {"id": "s3", "files": ["free.ts"]},
                               {"id": "fix", "files": ["shared/x.ts"]}], owners=owners)
        reasons = {d["id"]: d["reason"] for d in r["deferred"]}
        self.assertEqual(reasons, {"s2": "touches_owned_file"})
        self.assertEqual(r["group"], ["s1", "s3", "fix"])

    def test_dir_file_and_dot_slash_overlap(self):
        r = scale.merge_group([{"id": "s1", "files": ["./src/a.ts"]}, {"id": "s2", "files": ["src/a.ts"]},
                               {"id": "s3", "files": ["pages/"]}, {"id": "s4", "files": ["pages/x.ts"]}])
        reasons = {d["id"]: d["reason"] for d in r["deferred"]}
        self.assertEqual(reasons, {"s2": "overlap", "s4": "overlap"})
        self.assertEqual(r["verify_files"], ["pages/", "src/a.ts"])

    def test_cli_bad_shapes_exit_2(self):
        for bad in ("[1, 2]", '"str"', '{"delivered": [1]}', '{"delivered": [], "owners": [1]}'):
            rc, _, err = cli("merge-group", stdin=bad)
            self.assertEqual(rc, 2, bad)
            self.assertNotIn("Traceback", err)
        rc, o, _ = cli("merge-group", stdin=json.dumps({"delivered": [{"id": "a", "files": ["a"]}]}))
        self.assertEqual((rc, o["group"]), (0, ["a"]))


class LocateEdges(unittest.TestCase):
    def test_major6_generic_name_in_unrelated_dir_does_not_win(self):
        r = scale.locate([{"id": "a", "files": ["src/deep/a/b/c/y.ts"]}, {"id": "b", "files": ["src/other/x.ts"]}],
                         ["src/deep/a/b/c/x.test.ts"])
        self.assertEqual(r["check_first"], ["a"])
        r = scale.locate([{"id": "a", "files": ["src/api/handler.ts"]}, {"id": "b", "files": ["src/ui/index.ts"]}],
                         ["src/api/index.test.ts"])
        self.assertEqual(r["check_first"], ["a"])

    def test_test_name_conventions_and_mirrors(self):
        cases = [("pkg/foo.py", "pkg/test_foo.py"), ("svc/foo.go", "svc/foo_test.go"),
                 ("src/pkg/mod.py", "tests/pkg/test_mod.py"), ("foo.ts", "foo.test.ts"),
                 ("src/ui/Button.tsx", "src/ui/__tests__/Button.test.tsx"),
                 ("src/main/java/a/Foo.java", "src/test/java/a/FooTest.java")]
        for src, test in cases:
            group = [{"id": "hit", "files": [src]}, {"id": "other", "files": ["zzz/unrelated.ts"]}]
            r = scale.locate(group, [test])
            self.assertEqual(r["check_first"], ["hit"], (src, test))

    def test_path_forms(self):
        group = [{"id": "a", "files": ["./web\\users\\Form.tsx"]}, {"id": "b", "files": ["web/orders/List.tsx"]}]
        self.assertEqual(scale.locate(group, ["web/users/Form.tsx"])["check_first"], ["a"])
        self.assertEqual(scale.locate(group, ["/ci/work/repo/web/users/Form.tsx"])["check_first"], ["a"])

    def test_bisect_starts_with_tied_candidates(self):
        group = [{"id": "s1", "files": ["web/a/x.ts"]}, {"id": "s2", "files": ["web/b/y.ts"]},
                 {"id": "s3", "files": ["api/c.ts"]}, {"id": "s4", "files": ["api/d.ts"]}]
        # p5 item 3: sharing only the top-level directory (web/) is no evidence, so s1/s2 are not
        # narrowed down any more; with no candidates at all every shard is a suspect
        r = scale.locate(group, ["web/flow.spec.ts"])
        self.assertEqual(r["next"]["action"], "bisect")
        self.assertEqual(r["next"]["suspects"], ["s1", "s2", "s3", "s4"])
        self.assertEqual(r["next"]["revert_and_retest"], ["s1", "s2"])

    def test_bisect_tied_deeper_candidates_still_narrow(self):
        group = [{"id": "s1", "files": ["web/ui/a/x.ts"]}, {"id": "s2", "files": ["web/ui/b/y.ts"]},
                 {"id": "s3", "files": ["api/c.ts"]}]
        r = scale.locate(group, ["web/ui/flow.spec.ts"])
        # 2026-12-15, B3: the bisect still starts inside the tied candidates, but s3 (no path match) is not
        # cleared - it stays a suspect behind them and belongs to the kept group that re-runs the failure
        self.assertEqual(r["next"]["suspects"], ["s1", "s2", "s3"])
        self.assertEqual((r["next"]["revert_and_retest"], r["next"]["kept"]), (["s1"], ["s2", "s3"]))

    def test_cli_bad_shapes_exit_2(self):
        for bad in ("[1]", '{"group": [{"files": ["a"]}], "failures": []}', '{"group": [], "failures": "a"}'):
            rc, _, err = cli("locate", stdin=bad)
            self.assertEqual(rc, 2, bad)
            self.assertNotIn("Traceback", err)


class RemovedCommands(unittest.TestCase):
    def test_deferred_subcommands_are_gone(self):
        for c in ("monitor", "calibrate", "thresholds", "label", "full-gate"):
            rc, _, err = cli(c)
            self.assertEqual(rc, 2, c)
            self.assertIn("invalid choice", err)

    def test_kept_subcommands_exist(self):
        for c in ("shards", "straggler", "progress", "delivered", "test-scope", "merge-group", "locate"):
            p = subprocess.run([sys.executable, SCRIPT, c, "--help"], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, c)


class DeliveryMultilineVerify(unittest.TestCase):
    """Real workers write VERIFY as a list on the following lines."""

    def test_verify_on_following_lines_counts(self):
        body = "## 交付\nSTATUS: DONE\nBRANCH: hq/p1 @ abc\nCHANGES: x\nVERIFY:\n- python3 -m unittest -> Ran 79 tests OK\n- wc -l 1458 -> 924\nCHECKPOINTS: none\n"
        self.assertTrue(scale.check_delivery(body)["delivered"])

    def test_empty_verify_followed_by_other_field_is_not_delivered(self):
        body = "## 交付\nSTATUS: DONE\nVERIFY:\nCHECKPOINTS: none\nDERIVED: none\n"
        self.assertFalse(scale.check_delivery(body)["delivered"])

    def test_placeholder_lines_after_verify_do_not_count(self):
        body = "## 交付\nSTATUS: DONE\nVERIFY:\n- 待补记\n- <命令及结果>\nRISKS: none\n"
        self.assertFalse(scale.check_delivery(body)["delivered"])


class DeliveryReview(unittest.TestCase):
    """p5 items 1 and 2: only an empty same-line VERIFY collects list/command lines."""

    def delivered(self, verify_block, extra=""):
        return scale.check_delivery("## 交付\nSTATUS: DONE\n" + verify_block + extra)["delivered"]

    def test_placeholder_then_prose_is_not_delivered(self):
        self.assertFalse(self.delivered("VERIFY: 待补记\n稍后补上测试结果\n"))

    def test_placeholder_then_prose_cli_exits_1(self):
        rc, out, _ = cli("delivered", stdin="## 交付\nSTATUS: DONE\nVERIFY: 待补记\n稍后补上测试结果\n")
        self.assertEqual(rc, 1)
        self.assertFalse(out["delivered"])

    def test_same_line_value_ignores_following_list(self):
        self.assertFalse(self.delivered("VERIFY: 待补记\n- pytest 12 passed\n"))

    def test_empty_verify_then_prose_is_not_delivered(self):
        self.assertFalse(self.delivered("VERIFY:\n测试已经通过了\n"))

    def test_blank_line_ends_collection(self):
        self.assertFalse(self.delivered("VERIFY:\n\n- pytest 12 passed\n"))

    def test_heading_ends_collection(self):
        self.assertFalse(self.delivered("VERIFY:\n### 细节\n- pytest 12 passed\n"))

    def test_continuation_forms_count(self):
        for line in ("- ok", "* ok", "+ ok", "• ok", "$ python3 -m unittest", "`pytest` 12 passed", "1. pytest 12 passed"):
            self.assertTrue(self.delivered("VERIFY:\n" + line + "\n"), line)

    def test_prose_after_list_stops_collecting(self):
        r = scale.check_delivery("## 交付\nSTATUS: DONE\nVERIFY:\n- 待补记\n说明文字\n- pytest 12 passed\n")
        self.assertFalse(r["delivered"])

    def test_whole_bracket_result_is_a_value(self):
        self.assertTrue(self.delivered("VERIFY: (pytest 12 passed)\n"))
        self.assertTrue(self.delivered("VERIFY: （pytest 12 passed）\n"))

    def test_bracketed_placeholder_still_placeholder(self):
        for v in ("（待补记）", "(TBD)", "待补记（稍后）", "(无)"):
            self.assertFalse(self.delivered("VERIFY: " + v + "\n"), v)

    def test_result_lines_are_not_fields(self):
        for line in ("- PASS: 12 tests", "- OK: all green", "- ERROR: 0", "PASS: 12 tests"):
            body = "VERIFY:\n- python3 -m unittest\n" + line + "\n"
            r = scale.check_delivery("## 交付\nSTATUS: DONE\n" + body)
            self.assertTrue(r["delivered"], line)
        r = scale.check_delivery("## 交付\nSTATUS: DONE\nVERIFY:\n- cmd\n- PASS: 12 tests\nRISKS: none\n")
        self.assertIn("PASS: 12 tests", r["verify"])

    def test_real_fields_still_end_verify(self):
        r = scale.check_delivery("## 交付\nSTATUS: DONE\nVERIFY:\n- cmd ok\nRISKS: - 一条风险\n- 另一行\n")
        self.assertEqual(r["verify"], "- cmd ok")


class ReviewFixes(unittest.TestCase):
    def test_locate_weak_top_dir_overlap_is_unlocated(self):
        group = [{"id": "a", "files": ["src/api/handler.ts"]}, {"id": "b", "files": ["lib/x.ts"]}]
        r = scale.locate(group, ["src/ui/foo.test.ts"])
        self.assertEqual(r["check_first"], [])
        self.assertEqual(r["unresolved"], [{"failure": "src/ui/foo.test.ts", "candidates": []}])
        self.assertEqual(r["next"]["suspects"], ["a", "b"])
        self.assertTrue(r["next"]["revert_and_retest"])

    def test_locate_two_segment_overlap_still_counts(self):
        group = [{"id": "a", "files": ["src/api/handler.ts"]}, {"id": "b", "files": ["lib/x.ts"]}]
        r = scale.locate(group, ["src/api/other.test.ts"])
        self.assertEqual(r["check_first"], ["a"])

    def test_locate_maven_mirror(self):
        group = [{"id": "a", "files": ["src/main/java/com/x/Foo.java"]}, {"id": "b", "files": ["src/main/java/com/x/Bar.java"]}]
        r = scale.locate(group, ["src/test/java/com/x/FooTest.java"])
        self.assertEqual(r["check_first"], ["a"])

    def test_locate_unlocated_suspects_include_clean_ones_when_culprit_found(self):
        group = [{"id": "a", "files": ["src/api/handler.ts"]}, {"id": "b", "files": ["lib/x.ts"]}]
        r = scale.locate(group, ["src/api/handler.ts", "docs/zzz.test.ts"])
        self.assertEqual(r["check_first"], ["a"])
        self.assertEqual(r["next"]["suspects"], ["a", "b"])

    def _stragglers(self):
        now = T0 + timedelta(minutes=60)
        shards = [{"id": "s%d" % i, "elapsed_min": 58, "est_min": 108, "done": 20, "total": 100, "unit_min_est": 1.0}
                  for i in range(4)]
        return shards, now

    def test_straggler_replan_owns_free_slots(self):
        shards, now = self._stragglers()
        rc, o, _ = cli("straggler", "--free-slots", "6", "--now", now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                       stdin=json.dumps(shards))
        self.assertEqual(rc, 0)
        self.assertIsNotNone(o["replan"])
        self.assertEqual(o["free_slots_left"], 6 - o["replan"]["new_sessions"])
        self.assertIn("replan", o["note"])

    def test_straggler_without_replan_keeps_per_shard_accounting(self):
        s = {"id": "a", "elapsed_min": 80, "est_min": 40, "done": 5, "total": 400}
        rc, o, _ = cli("straggler", "--free-slots", "5", stdin=json.dumps([s]))
        self.assertIsNone(o["replan"])
        self.assertNotIn("note", o)

    def test_non_numeric_done_is_no_progress_data(self):
        for bad in ("12", True, [], {}):
            r = scale.straggler_check({"id": "a", "elapsed_min": 30, "done": bad, "total": 100})
            self.assertEqual((r["action"], r["reason"]), ("none", "no_progress_data"), bad)

    def test_missing_done_is_still_no_rate_yet(self):
        r = scale.straggler_check({"id": "a", "elapsed_min": 30, "total": 100})
        self.assertEqual(r["reason"], "no_rate_yet")

    def test_shards_overflow_exits_2(self):
        rc, _, err = cli("shards", "--units", "10", "--unit-min", "1e308", "--limit", "4")
        self.assertEqual(rc, 2)
        self.assertNotIn("Traceback", err)
        with self.assertRaises(ValueError):
            scale.shard_plan(10, 1e308, limit=4)


# ---- regression tests for the 2026-12-15 cross review (items B1 and B3) --------------------

DONE = "## 交付\nSTATUS: DONE\nVERIFY: pytest 12 passed\n"


def keys_of(obj):
    """Every dict key anywhere inside a JSON value."""
    if isinstance(obj, dict):
        return set(obj).union(*[keys_of(v) for v in obj.values()])
    if isinstance(obj, list):
        return set().union(*[keys_of(v) for v in obj])
    return set()


class DeliveryBlockersB1(unittest.TestCase):
    """B1 (CX-06, AG-14): a blocker written below the BLOCKERS line, in a repeated BLOCKERS field or in
    the done file was not seen, and the report counted as delivered."""

    def blocked(self, tail):
        r = scale.check_delivery(DONE + tail)
        self.assertEqual((r["delivered"], r["reason"]), (False, "section_with_blockers"), tail)
        return r

    def test_blockers_listed_on_the_following_lines(self):
        r = self.blocked("BLOCKERS:\n- 未获支付环境权限\n")
        self.assertEqual(r["blockers"], ["未获支付环境权限"])
        r = self.blocked("BLOCKERS: 缺支付沙箱密钥\n- 证据：curl 返回 403\n- 影响：回调没有验证\n")
        self.assertEqual(r["blockers"], ["缺支付沙箱密钥", "证据：curl 返回 403", "影响：回调没有验证"])
        rc, o, _ = cli("delivered", stdin=DONE + "BLOCKERS:\n- 未获支付环境权限\n")
        self.assertEqual((rc, o["delivered"]), (1, False))

    def test_prose_or_code_block_under_an_empty_blockers_field(self):
        self.blocked("BLOCKERS:\n未获支付环境权限，回调没有验证\n")
        self.blocked("BLOCKERS:\n```\ncurl: (7) Failed to connect\n```\n")

    def test_none_cannot_hide_blockers_written_after_it(self):
        self.blocked("BLOCKERS: none\n- 生产环境报错\n")
        r = self.blocked("BLOCKERS: none\nBLOCKERS: 生产错误\n")  # Codex, final round
        self.assertEqual(r["blockers"], ["生产错误"])

    def test_report_written_as_a_bullet_list(self):
        # every field is a bullet: the bullets after "- BLOCKERS: none" are the next fields, not blockers;
        # bullets nested below it, or the bullets after an empty "- BLOCKERS:", are its value
        head = "## 交付\n- STATUS: DONE\n- VERIFY: pytest 12 passed\n"
        for tail in ("- BLOCKERS: none\n- NOTES: 合并后跑 e2e\n- 备注：无\n", "  - BLOCKERS: none\n  - NOTES: x\n- 其他\n"):
            r = scale.check_delivery(head + tail)
            self.assertEqual((r["delivered"], r.get("blockers")), (True, []), tail)
        for tail, want in (("- BLOCKERS: none\n  - 生产环境报错\n", ["生产环境报错"]),
                           ("- BLOCKERS:\n- 未获支付环境权限\n", ["未获支付环境权限"]),
                           ("- BLOCKERS:\n  - 未获支付环境权限\n  - 缺密钥\n", ["未获支付环境权限", "缺密钥"])):
            r = scale.check_delivery(head + tail)
            self.assertEqual((r["delivered"], r["reason"], r.get("blockers")), (False, "section_with_blockers", want), tail)

    def test_an_unfilled_blockers_field_is_not_none(self):
        for v in ("待补", "待定", "TBD", "未验证", "稍后补充"):
            self.blocked("BLOCKERS: %s\n" % v)

    def test_explicit_none_still_delivers(self):
        for tail in ("BLOCKERS: none\n", "BLOCKERS: None.\n", "BLOCKERS: 无\n", "BLOCKERS: N/A\n", "BLOCKERS: （无）\n",
                     "BLOCKERS: <没有就写 none>\n", "BLOCKERS:\n- none\n", "BLOCKERS:\n",
                     "BLOCKERS: none\nSHARED_FIXES: none\nPROGRESS: done=3 total=3 rework=0\n\nHQ-Task: hq/s3\n",
                     "BLOCKERS: none\nHQ-Task: hq/s3\n", "- BLOCKERS: none\n- SHARED_FIXES: none\n"):
            r = scale.check_delivery(DONE + tail)
            self.assertTrue(r["delivered"], tail)
            self.assertEqual(r.get("blockers"), [], tail)

    def test_done_file_blockers(self):
        base = {"status": "DONE", "verify": "pytest 12 passed"}
        blocked = (["未获支付环境权限"], "no network access", True, [{"what": "network"}], ["none", "缺密钥"])
        clear = ("none", "无", "", None, [], ["none", "无"], False)
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "done.json")
            for b in blocked:
                write(f, json.dumps(dict(base, blockers=b), ensure_ascii=False))
                r = scale.check_done_file(f)
                self.assertEqual((r["delivered"], r["reason"]), (False, "done_file_with_blockers"), b)
            for b in clear:
                write(f, json.dumps(dict(base, blockers=b), ensure_ascii=False))
                self.assertTrue(scale.check_done_file(f)["delivered"], b)
            write(f, json.dumps(dict(base, BLOCKERS="no network access")))  # the key spelled as in the text
            self.assertEqual(scale.check_done_file(f)["reason"], "done_file_with_blockers")
            write(f, json.dumps(dict(base, blockers=["未获支付环境权限"]), ensure_ascii=False))
            self.assertEqual(cli("delivered", "--done-file", f)[0], 1)


class DeliveryStrictnessB1(unittest.TestCase):
    """B1 (B-17, B-18, AG-14, Codex final round): STATUS is DONE or it is not; a VERIFY that only says
    "not run yet" is no result; an example inside a longer fence is not a section; a section that
    contradicts itself is rejected. The done file is judged by the same rules as the text."""

    def verdict(self, body):
        r = scale.check_delivery(body)
        return r["delivered"], r["reason"]

    def test_status_must_be_exactly_done(self):
        for st in ("DONE / PARTIAL / NEEDS_INPUT / FAILED", "DONE/PARTIAL", "DONE or PARTIAL", "DONE（部分完成，剩 3 页）",
                   "DONE, but 2 tests still failing", "DONE？", "DONE_WITH_CONCERNS", "完成"):
            self.assertEqual(self.verdict("## 交付\nSTATUS: %s\nVERIFY: pytest 12 passed\n" % st),
                             (False, "section_status_not_done"), st)
        for st in ("DONE", "done", "Done.", "DONE。", "**DONE**", "`DONE`"):
            self.assertEqual(self.verdict("## 交付\nSTATUS: %s\nVERIFY: pytest 12 passed\n" % st), (True, "section"), st)

    def test_verify_that_only_says_not_run_is_no_result(self):
        for v in ("未运行测试", "没有运行测试", "尚未验证", "还没跑", "稍后补充", "待补充验证结果", "回头补", "not run yet",
                  "will add later", "skipped", "跳过", "跳过测试", "无法验证（环境缺依赖）", "TODO: run pytest",
                  "待验证：pytest tests/pkg", "N/A - docs only", "同上", "见上", "未运行测试，原因是环境缺依赖",
                  "none - docs only", "无（纯文档）", "不适用（纯文档改动）", "尚未运行；稍后补充"):
            self.assertEqual(self.verdict("## 交付\nSTATUS: DONE\nVERIFY: %s\n" % v), (False, "section_without_verify"), v)
        self.assertEqual(self.verdict("## 交付\nSTATUS: DONE\nVERIFY:\n- 未运行测试\n- 稍后补充\n"),
                         (False, "section_without_verify"))

    def test_a_result_next_to_a_not_run_clause_still_counts(self):
        for v in ("未运行 e2e；单元测试 12 passed", "not run: e2e (needs a device); unit: 12 passed", "skipped 2, passed 10",
                  "无失败，12 passed", "没有测试失败，12 passed", "none of the 12 tests failed", "跳过 3 个，通过 10 个",
                  "见上方输出，pytest 12 passed", "未发现回归；pytest 12 passed", "部分验证：只核对了文档，没有实机运行",
                  "pytest: 3 failed, 9 passed", "ok", "通过"):
            self.assertEqual(self.verdict("## 交付\nSTATUS: DONE\nVERIFY: %s\n" % v), (True, "section"), v)
        self.assertEqual(self.verdict("## 交付\nSTATUS: DONE\nVERIFY:\n- pytest 12 passed\n- 未运行 e2e\n"), (True, "section"))

    def test_example_inside_a_longer_fence_is_not_a_section(self):
        inner = "```text\n## 交付\nSTATUS: DONE\nVERIFY: pytest 12 passed\n```\n"
        for body in ("模板如下：\n````text\n示例\n" + inner + "````\n还没做完。\n",  # sub-agent B, S04-F
                     "````markdown\n" + inner + "````\n",  # Antigravity EXP 6a
                     "~~~~\n~~~\n## 交付\nSTATUS: DONE\nVERIFY: pytest 12 passed\n~~~\n~~~~\n",
                     "```markdown\n" + inner):  # an opening line with an info string closes nothing
            self.assertEqual(self.verdict(body), (False, "no_delivery_section"), body)
        self.assertEqual(self.verdict("````text\n" + inner + "````\n\n" + DONE), (True, "section"))

    def test_a_field_repeated_with_another_value_is_rejected(self):
        for extra in ("STATUS: PARTIAL", "VERIFY: 失败"):  # Codex, final round
            r = scale.check_delivery(DONE + "BLOCKERS: none\n" + extra + "\n")
            self.assertEqual((r["delivered"], r["reason"]), (False, "section_conflicting_fields"), extra)
            self.assertEqual(len(r["conflicts"][extra.split(":")[0]]), 2, extra)
        self.assertEqual(self.verdict(DONE + "STATUS: DONE\nVERIFY: pytest 12 passed\n"), (True, "section"))

    def test_done_file_follows_the_same_rules(self):
        cases = [({"status": "DONE", "verify": "未运行测试"}, "done_file_without_verify"),
                 ({"status": "DONE", "verify": ["稍后补充"]}, "done_file_without_verify"),
                 ({"status": "DONE（部分完成）", "verify": "12 passed"}, "done_file_status_not_done"),
                 ({"status": "DONE", "STATUS": "PARTIAL", "verify": "12 passed"}, "done_file_conflicting_fields"),
                 ({"status": "Done.", "verify": "12 passed"}, "done_file")]
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "done.json")
            for data, reason in cases:
                write(f, json.dumps(data, ensure_ascii=False))
                r = scale.check_done_file(f)
                self.assertEqual((r["delivered"], r["reason"]), (reason == "done_file", reason), data)


class DeliveryReceivedVsMergeableB1(unittest.TestCase):
    """B1 (CX-06): the text check is a wake-up signal. It can say that a report arrived and whether it
    claims DONE; it cannot say the work may be merged - `VERIFY: pytest 1 failed` reads like any other
    result, and the script does not guess pass or fail from keywords."""

    def answers(self, r):
        return r["delivered"], r.get("received"), r.get("mergeable")

    def test_a_complete_claim_is_received_and_still_unverified(self):
        for v in ("pytest 1 failed", "pytest 12 passed"):
            r = scale.check_delivery("## 交付\nSTATUS: DONE\nVERIFY: %s\n" % v)
            self.assertEqual(self.answers(r), (True, True, "unverified"), v)
            self.assertIn("核对", r.get("note", ""), v)
        rc, o, _ = cli("delivered", stdin="## 交付\nSTATUS: DONE\nVERIFY: pytest 1 failed\n")
        self.assertEqual((rc, o.get("mergeable")), (0, "unverified"))

    def test_partial_or_blocked_report_is_received_and_not_mergeable(self):
        for body in ("## 交付\nSTATUS: PARTIAL\nVERIFY: 3 passed\nBLOCKERS: 缺密钥\n", DONE + "BLOCKERS: 缺密钥\n",
                     "## 交付\nSTATUS: DONE\nVERIFY: 待补记\n", "## 交付\nSTATUS: NEEDS_INPUT\n"):
            self.assertEqual(self.answers(scale.check_delivery(body)), (False, True, "no"), body)

    def test_nothing_filled_in_is_not_received(self):
        for body in ("交付段待补记", "## 交付\nSTATUS:\nVERIFY: ok\n", "## 交付\n稍后补\n",
                     "## 交付\nSTATUS: DONE | PARTIAL | NEEDS_INPUT | FAILED\nVERIFY: <命令及结果>\n",
                     "## 交付\nSTATUS: <DONE 或 PARTIAL>\n"):
            self.assertEqual(self.answers(scale.check_delivery(body)), (False, False, "no"), body)

    def test_done_file_gives_the_same_three_answers(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "done.json")
            for data, want in (({"status": "DONE", "verify": "pytest 1 failed"}, (True, True, "unverified")),
                               ({"status": "PARTIAL", "verify": "3 passed"}, (False, True, "no")),
                               ({"verify": "3 passed"}, (False, False, "no"))):
                write(f, json.dumps(data))
                self.assertEqual(self.answers(scale.check_done_file(f)), want, data)
            self.assertEqual(self.answers(scale.check_done_file(os.path.join(d, "missing.json"))), (False, False, "no"))

    def test_answers_stay_consistent_on_generated_reports(self):
        # whatever the lines and their order: never "mergeable yes", and delivered implies a DONE report
        # with a result, no blockers and no conflict
        lines = ["## 交付", "### 细节", "STATUS: DONE", "STATUS: PARTIAL", "STATUS:", "VERIFY: pytest 12 passed",
                 "VERIFY: 未运行测试", "VERIFY:", "- pytest 3 passed", "- 待补记", "BLOCKERS: none", "BLOCKERS:",
                 "BLOCKERS: 缺密钥", "- 缺支付权限", "- none", "RISKS: none", "", "说明文字", "```", "````", "```text",
                 "HQ-Task: hq/s3"]
        rnd = random.Random(20261215)
        delivered = 0
        for _ in range(4000):
            body = "\n".join(["## 交付", rnd.choice(["STATUS: DONE", "STATUS: DONE", "STATUS: PARTIAL", "说明文字"])]
                             + [rnd.choice(lines) for _ in range(rnd.randint(0, 7))])
            r = scale.check_delivery(body)
            self.assertIn(r.get("mergeable"), ("no", "unverified"), body)
            self.assertEqual(r["delivered"], r["mergeable"] == "unverified", body)
            if r["delivered"]:
                delivered += 1
                self.assertEqual((r["received"], r["status"], r["blockers"], "conflicts" in r), (True, "DONE", [], False), body)
                self.assertFalse(scale.no_result(r["verify"]), body)
        self.assertGreater(delivered, 20)  # the generator does reach delivered reports


class DeliveryTemplateContract(unittest.TestCase):
    """The delivery format in references/brief-template.md is what workers copy: filled in it has to
    pass, copied verbatim it must not."""

    def block(self):
        tpl = read(os.path.join(ROOT, "skills", "hq", "references", "brief-template.md"))
        start = tpl.index("\n## 交付\nSTATUS:") + 1
        return tpl[start:tpl.index("\n```", start)]

    def test_verbatim_template_is_not_a_delivery(self):
        r = scale.check_delivery(self.block())
        self.assertEqual((r["delivered"], r.get("received")), (False, False))

    def test_filled_in_template_is_delivered(self):
        values = {"STATUS": "DONE", "BRANCH": "hq/s3 @ 1a2b3c4", "CHANGES": "src/sort.ts：修复排序",
                  "VERIFY": "code 级；npm test -- src/sort.spec.ts → 12 passed；异常路径断言：不适用（不涉及网络）",
                  "PROGRESS": "done=10 total=10 rework=0"}
        lines, keys = [], []
        for line in self.block().splitlines():
            key = line.split(":", 1)[0]
            if ":" in line and key.replace("_", "").isalpha() and key.isupper():
                keys.append(key)
                line = "%s: %s" % (key, values.get(key, "none"))
            lines.append(line)
        self.assertTrue({"STATUS", "VERIFY", "BLOCKERS"} <= set(keys), keys)
        r = scale.check_delivery("\n".join(lines) + "\n")
        self.assertEqual((r["delivered"], r.get("blockers")), (True, []))


class LocateOrderNotVerdictB3(unittest.TestCase):
    """B3 (CX-05, B-22): a failing path says where to look first. It never clears the other shards: the
    group that is kept has to re-run the failing tests before any of it is merged."""

    # CX-05: A only adds a comment to src/order/bill.py; B changes the rate in src/shared/rate.py and
    # that breaks src/order/test_bill.py. Measured: base PASS / only-A PASS / A+B FAIL / only-B FAIL.
    GROUP = [{"id": "A", "files": ["src/order/bill.py"]}, {"id": "B", "files": ["src/shared/rate.py"]}]
    FAILS = ["src/order/test_bill.py"]
    VERDICT_KEYS = {"culprits", "clean", "merge_others"}

    def follow(self, group, failures, still_fails):
        """Do what `next` says until a kept group passes its re-run: (shards reverted last, kept)."""
        for _ in range(10):
            r = scale.locate(group, failures)
            self.assertEqual(keys_of(r) & self.VERDICT_KEYS, set())
            n = r["next"]
            kept = [g for g in group if g["id"] not in n["revert_and_retest"]]
            self.assertEqual([g["id"] for g in kept], n["kept"])
            if not still_fails({g["id"] for g in kept}):
                return n["revert_and_retest"], n["kept"]
            self.assertTrue(n["revert_and_retest"], "nothing left to revert but the re-run still fails")
            group = kept
        self.fail("did not converge")

    def test_path_hit_is_where_to_look_first_not_a_verdict(self):
        r = scale.locate(self.GROUP, self.FAILS)
        self.assertEqual(keys_of(r) & self.VERDICT_KEYS, set())
        self.assertEqual(r["check_first"], ["A"])
        self.assertEqual(r["next"]["suspects"], ["A", "B"])  # B is still a suspect
        self.assertIn("重跑", r["note"])
        rc, o, _ = cli("locate", stdin=json.dumps({"group": self.GROUP, "failures": self.FAILS}))
        self.assertEqual((rc, keys_of(o) & self.VERDICT_KEYS), (0, set()))

    def test_kept_group_must_rerun_the_failures(self):
        n = scale.locate(self.GROUP, self.FAILS)["next"]
        self.assertEqual((n["action"], n.get("revert_and_retest"), n.get("kept"), n.get("retest"), n.get("retest_scope")),
                         ("revert_and_retest", ["A"], ["B"], self.FAILS, "failures"))

    def test_following_next_never_keeps_the_broken_shard(self):
        reverted, kept = self.follow(self.GROUP, self.FAILS, lambda ids: "B" in ids)
        self.assertEqual((reverted, kept), (["B"], []))

    def test_two_shards_that_only_fail_together(self):
        # each passes alone, the pair fails: the kept one stays only because its re-run passed
        reverted, kept = self.follow(self.GROUP, self.FAILS, lambda ids: {"A", "B"} <= ids)
        self.assertEqual((reverted, kept), (["A"], ["B"]))

    def test_empty_failures_means_every_shard_is_a_suspect(self):  # B-22
        group = [{"id": "s1", "files": ["src/a.ts"]}, {"id": "s2", "files": ["src/b.ts"]}]
        r = scale.locate(group, [])
        self.assertEqual(keys_of(r) & self.VERDICT_KEYS, set())
        n = r["next"]
        self.assertEqual((r["check_first"], n["action"], n["suspects"], n["revert_and_retest"], n["kept"]),
                         ([], "bisect", ["s1", "s2"], ["s1"], ["s2"]))
        self.assertEqual((n["retest"], n["retest_scope"]), ([], "group_check"))
        for payload in ({"group": group, "failures": []}, {"group": group}):  # empty, or left out
            rc, o, _ = cli("locate", stdin=json.dumps(payload))
            self.assertEqual((rc, o["next"]["suspects"], keys_of(o) & self.VERDICT_KEYS), (0, ["s1", "s2"], set()))


if __name__ == "__main__":
    unittest.main()
