"""2026-12-15 cross review, wave 0, package B: items B2 (straggler check and progress lines), B4 (merge groups)
and B5 (test scope lock files, advice to raise the concurrency limit). Each test names the finding it comes from
(AG-xx / CX-xx / B-xx in .hq/retro/2026-12-15-cross-review/)."""
import importlib.util
import json
import os
import random
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "scale.py")
FIXTURES = os.path.join(ROOT, "tests", "fixtures")

spec = importlib.util.spec_from_file_location("scale_b245", SCRIPT)
scale = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scale)


def cli(*args, stdin=None):
    p = subprocess.run([sys.executable, SCRIPT, *args], input=stdin, capture_output=True, text=True)
    return p.returncode, (json.loads(p.stdout) if p.stdout.strip() else None), p.stderr


def straggler(shards, *flags):
    rc, o, err = cli("straggler", *flags, stdin=json.dumps(shards))
    if rc != 0:
        raise AssertionError("straggler exit %d: %s" % (rc, err))
    return o, {s["id"]: s for s in o["shards"]}


# =====================================================================================
# B2: straggler check
# =====================================================================================

class ReturnedShardsAreNotRunningB2(unittest.TestCase):
    """AG-14, CX-18, B-20: a shard that has already handed in its report was still re-split and took the free
    slots, so the shard that was really behind got straggler_no_free_slot."""

    S1 = {"id": "S1", "done": 10, "total": 100, "elapsed_min": 58, "est_min": 108, "delivered": True}
    S2 = {"id": "S2", "done": 10, "total": 100, "elapsed_min": 58, "est_min": 108}

    def test_delivered_shard_is_skipped_and_leaves_the_slots(self):
        o, by = straggler([self.S1, self.S2], "--free-slots", "2")
        self.assertEqual((by["S1"]["action"], by["S1"]["reason"]), ("none", "delivered"))
        self.assertNotIn("new_sessions", by["S1"])
        self.assertEqual((by["S2"]["action"], by["S2"]["new_sessions"]), ("resplit", 2))
        self.assertEqual(o["free_slots_left"], 0)

    def test_a_received_report_is_not_running_either(self):
        # since B1 a PARTIAL / NEEDS_INPUT report is received=true and delivered=false: that shard has stopped too
        s = dict(self.S1, delivered=False, received=True)
        r = scale.straggler_check(s, free_slots=2)
        self.assertEqual((r["action"], r["reason"]), ("none", "report_received"))
        o, by = straggler([s, self.S2], "--free-slots", "2")
        self.assertEqual(by["S2"]["new_sessions"], 2)

    def test_replan_does_not_count_received_shards(self):
        run = [{"id": "s%d" % i, "elapsed_min": 58, "est_min": 108, "done": 20, "total": 100, "unit_min_est": 1.0}
               for i in range(3)]
        rp = scale.replan(run + [dict(run[0], id="r", received=True)], free_slots=2)
        self.assertEqual((rp["running"], rp["remaining_units"]), (3, 240))


class StalledShardsAreReportedB2(unittest.TestCase):
    """B-10: a shard estimated at 40 minutes that had run 300 minutes with no progress (done=0, or no progress
    line at all) got action=none. It is reported as stalled, and never re-split by a rate it does not have."""

    def test_no_progress_far_past_the_estimate_is_reported(self):
        for s in ({"id": "s1", "elapsed_min": 300, "est_min": 40, "done": 0, "total": 100},
                  {"id": "s1", "elapsed_min": 300, "est_min": 40, "total": 100},
                  {"id": "s1", "elapsed_min": 600, "est_min": 40}):
            r = scale.straggler_check(s, free_slots=3)
            self.assertEqual((r["action"], r["reason"]), ("report", "stalled_zero_progress"), s)
            self.assertNotIn("new_sessions", r)
            self.assertNotIn("ranges", r)

    def test_up_to_twice_the_estimate_it_is_not_reported(self):
        # "exactly 2x" does not trigger, as everywhere else in the straggler rules
        r = scale.straggler_check({"id": "s1", "elapsed_min": 80, "est_min": 40, "done": 0, "total": 100})
        self.assertEqual((r["action"], r["reason"]), ("none", "no_rate_yet"))
        r = scale.straggler_check({"id": "s1", "elapsed_min": 80, "est_min": 40})
        self.assertEqual((r["action"], r["reason"]), ("none", "no_progress_data"))
        r = scale.straggler_check({"id": "s1", "elapsed_min": 80.5, "est_min": 40, "done": 0, "total": 100})
        self.assertEqual(r["reason"], "stalled_zero_progress")

    def test_missing_estimate_uses_the_target(self):
        r = scale.straggler_check({"id": "s1", "elapsed_min": 81, "done": 0, "total": 100}, target_min=40)
        self.assertEqual((r["reason"], r["est_min_defaulted"]), ("stalled_zero_progress", True))

    def test_some_progress_far_past_the_estimate_is_a_straggler(self):
        # past 2 x the estimate the shard is late whatever its rate: the minimum sample no longer holds it back
        r = scale.straggler_check({"id": "s1", "elapsed_min": 300, "est_min": 40, "done": 1, "total": 100},
                                  free_slots=3)
        self.assertEqual((r["action"], r["reason"]), ("resplit", "straggler"))

    def test_cli_reports_it_without_using_slots(self):
        o, by = straggler([{"id": "z", "elapsed_min": 300, "est_min": 40, "done": 0, "total": 100}], "--free-slots", "3")
        self.assertEqual(by["z"]["reason"], "stalled_zero_progress")
        self.assertEqual(o["free_slots_left"], 3)


class MinimumSampleB2(unittest.TestCase):
    """B-19 (repro s07_s09): plan 100 units x 0.3 min + 8 min start-up = 38 min, real start-up 12 min, the shard
    is on track (done at 42 min). At 1%-5% done the projection was 118-468 min and it was re-split."""

    def check(self, elapsed):
        done = int((elapsed - 12) / 0.3)
        return scale.straggler_check({"id": "s1", "elapsed_min": elapsed, "est_min": 38, "done": done, "total": 100},
                                     free_slots=2)

    def test_one_to_five_percent_is_too_early_to_judge(self):
        for elapsed in (12.6, 13.5):
            r = self.check(elapsed)
            self.assertEqual((r["action"], r["reason"]), ("none", "sample_too_small"), elapsed)
            self.assertEqual(r["min_done"], 10)

    def test_the_on_track_shard_is_never_resplit(self):
        for elapsed in (12.6, 13.5, 15, 18, 21, 27, 33):
            self.assertNotEqual(self.check(elapsed)["action"], "resplit", elapsed)

    def test_ten_percent_is_judged(self):
        r = self.check(15)  # done = 10
        self.assertNotEqual(r["reason"], "sample_too_small")
        self.assertIn("projected_total_min", r)
        # a real straggler with 10% done still gets re-split
        r = scale.straggler_check({"id": "s", "elapsed_min": 108, "est_min": 40, "done": 10, "total": 100},
                                  free_slots=2)
        self.assertEqual(r["action"], "resplit")


class SlotsGoWhereTheyHelpMostB2(unittest.TestCase):
    """B-20: free slots were handed out in input order, so a mild straggler could take them from a severe one;
    and a replan that needed no new session still demoted every per-shard re-split to "advisory"."""

    MILD = {"id": "mild", "elapsed_min": 100, "est_min": 40, "done": 46, "total": 150}
    SEVERE = {"id": "severe", "elapsed_min": 100, "est_min": 40, "done": 10, "total": 150}

    def test_slots_go_to_the_shard_that_saves_most_in_any_input_order(self):
        for shards in ([self.MILD, self.SEVERE], [self.SEVERE, self.MILD]):
            o, by = straggler(shards, "--free-slots", "2")
            self.assertEqual((by["severe"]["action"], by["severe"]["new_sessions"]), ("resplit", 2))
            self.assertEqual((by["mild"]["action"], by["mild"]["reason"]), ("report", "straggler_no_free_slot"))
            self.assertEqual(o["free_slots_left"], 0)
            self.assertEqual(o["slot_order"], ["severe", "mild"])

    def test_left_over_slots_still_reach_the_next_shard(self):
        o, by = straggler([self.MILD, self.SEVERE], "--free-slots", "40")
        self.assertEqual(by["mild"]["action"], "resplit")
        self.assertEqual(o["free_slots_left"], 40 - by["mild"]["new_sessions"] - by["severe"]["new_sessions"])

    def test_replan_without_new_sessions_does_not_override_a_resplit(self):
        # repro s03 #7: three shards faster than planned, one real straggler
        fast = [{"id": "f%d" % i, "elapsed_min": 28, "est_min": 40, "done": 50, "total": 100, "unit_min_est": 1.0}
                for i in range(3)]
        slow = {"id": "slow", "elapsed_min": 208, "est_min": 40, "done": 20, "total": 100, "unit_min_est": 1.0}
        o, by = straggler(fast + [slow], "--free-slots", "3")
        self.assertIsNotNone(o["replan"])
        self.assertEqual(o["replan"]["new_sessions"], 0)
        self.assertEqual((by["slow"]["action"], by["slow"]["new_sessions"]), ("resplit", 3))
        self.assertEqual(o["free_slots_left"], 0)
        self.assertNotIn("仅供参考", o.get("note", ""))

    def test_replan_with_new_sessions_still_owns_the_slots(self):
        shards = [{"id": "s%d" % i, "elapsed_min": 58, "est_min": 108, "done": 20, "total": 100, "unit_min_est": 1.0}
                  for i in range(4)]
        o, _ = straggler(shards, "--free-slots", "6")
        self.assertGreater(o["replan"]["new_sessions"], 0)
        self.assertEqual(o["free_slots_left"], 6 - o["replan"]["new_sessions"])
        self.assertIn("replan", o["note"])


class ResplitWaitsForTheOriginalB2(unittest.TestCase):
    """CX-18 and the Codex final review: new sessions only after the original shard confirmed it stops at
    keep_until; a W worker cannot receive that message, so it is not re-split."""

    BEHIND = {"id": "w1", "elapsed_min": 90, "est_min": 40, "done": 20, "total": 150}

    def test_resplit_says_to_wait_for_the_original(self):
        r = scale.straggler_check(self.BEHIND, free_slots=3)
        self.assertEqual(r["action"], "resplit")
        self.assertEqual(r["dispatch_after"], "original_confirms_keep_until")

    def test_a_shard_that_cannot_be_messaged_is_reported(self):
        for extra in ({"channel": "W"}, {"channel": "w"}, {"channel": "F"}, {"can_message": False},
                      {"channel": "B", "can_message": False}):
            r = scale.straggler_check(dict(self.BEHIND, **extra), free_slots=3)
            self.assertEqual((r["action"], r["reason"]), ("report", "straggler_no_message_channel"), extra)
            self.assertNotIn("new_sessions", r)
        for extra in ({"channel": "B"}, {"channel": "W", "can_message": True}, {}):
            self.assertEqual(scale.straggler_check(dict(self.BEHIND, **extra), free_slots=3)["action"], "resplit", extra)

    def test_cli_keeps_the_slots_for_others(self):
        o, by = straggler([dict(self.BEHIND, channel="W"), dict(self.BEHIND, id="b1", channel="B")], "--free-slots", "2")
        self.assertEqual(by["w1"]["reason"], "straggler_no_message_channel")
        self.assertEqual((by["b1"]["action"], by["b1"]["new_sessions"]), ("resplit", 2))

    def test_replan_names_the_shards_it_cannot_reach(self):
        shards = [{"id": "s%d" % i, "elapsed_min": 58, "est_min": 108, "done": 20, "total": 100, "unit_min_est": 1.0,
                   "channel": "W" if i == 0 else "B"} for i in range(4)]
        rp = scale.replan(shards, free_slots=4)
        self.assertEqual(rp["cannot_message"], ["s0"])
        self.assertNotIn("cannot_message", scale.replan([dict(s, channel="B") for s in shards], free_slots=4))


class ProgressFromEventLogsB2(unittest.TestCase):
    """CX-18: a W worker's log is JSONL; the progress line inside an event came back as progress=null."""

    def test_codex_event_line(self):
        line = '{"type":"item.completed","item":{"type":"agent_message","text":"HQ-PROGRESS done=10 total=100"}}\n'
        rc, o, _ = cli("progress", stdin=line)
        self.assertEqual((rc, o["progress"]), (0, {"done": 10, "total": 100}))

    def test_codex_worker_log(self):
        # last real line wins; a template mention, an echoed command, a quote and a code block inside events do not count
        rc, o, _ = cli("progress", "--file", os.path.join(FIXTURES, "scale-progress-codex.jsonl"))
        self.assertEqual((rc, o["progress"]), (0, {"done": 37, "total": 150, "rework": 1, "failed": 0}))

    def test_claude_stream_log(self):
        # nested content blocks are read; an event with a top-level "total" (and a "type") is not a progress file
        rc, o, _ = cli("progress", "--file", os.path.join(FIXTURES, "scale-progress-claude.jsonl"))
        self.assertEqual((rc, o["progress"]), (0, {"done": 12, "total": 40, "rework": 1}))

    def test_jsonl_of_progress_records_and_mixed_logs(self):
        text = ('{"done": 5, "total": 40}\n'
                "plain log line\n"
                '{"type": "item.completed", "item": {"text": "HQ-PROGRESS done=9 total=40"}}\n')
        self.assertEqual(scale.parse_progress(text), {"done": 9, "total": 40})
        text = 'HQ-PROGRESS done=3 total=40\n{"done": 7, "total": 40, "updated_at": "2026-12-15T01:00:00Z"}\n'
        self.assertEqual(scale.parse_progress(text), {"done": 7, "total": 40, "updated_at": "2026-12-15T01:00:00Z"})

    def test_events_without_progress_are_no_progress(self):
        rc, o, _ = cli("progress", stdin='{"type":"turn.completed","usage":{"total":5}}\n')
        self.assertEqual((rc, o["progress"]), (1, None))
        self.assertIsNone(scale.parse_progress('{"type":"x","item":{"text":"> HQ-PROGRESS done=1 total=2"}}'))

    def test_existing_forms_are_unchanged(self):
        self.assertEqual(scale.parse_progress('{"done": 37, "total": 150}'), {"done": 37, "total": 150})
        self.assertEqual(scale.parse_progress("x\nHQ-PROGRESS done=3 total=40\n"), {"done": 3, "total": 40})
        self.assertEqual(scale.parse_progress('```\n{"done": 9, "total": 9}\n```\nHQ-PROGRESS done=2 total=9'),
                         {"done": 2, "total": 9})


# =====================================================================================
# B5: advice to raise the limit only when the recomputed plan is faster; lock files escalate the test scope
# =====================================================================================

class LimitAdviceOnlyWhenFasterB5(unittest.TestCase):
    """CX-18 / B5: 100 units x 1 min with 30 min start-up: at limit 2 the script asked to raise the limit to 3;
    at limit 3 it was still 1 shard and 130 minutes ("raising the limit does not help")."""

    def test_codex_counterexample(self):
        for limit in ("2", "3"):
            rc, p, _ = cli("shards", "--units", "100", "--unit-min", "1", "--limit", limit, "--overhead-min", "30")
            self.assertEqual(rc, 0)
            self.assertEqual((p["shards"], p["batch_eta_min"]), (1, 130.0))
            self.assertLessEqual(p["needed_limit"], p["limit"], limit)
            self.assertNotIn("不够", p["why"])
            self.assertNotIn("eta_at_needed_limit", p)
            self.assertIn("没有用", p["why"])

    def test_overhead_bound_plans_do_not_ask_for_more(self):
        # repro s02: 110 x 1 min, target 20, start-up 10: the overhead rule allows 4 shards at any limit >= 4
        p = scale.shard_plan(110, 1, overhead_min=10, target_min=20, limit=5)
        self.assertEqual(p["shards"], 4)
        self.assertLessEqual(p["needed_limit"], 5)
        self.assertNotIn("不够", p["why"])
        p = scale.shard_plan(110, 1, overhead_min=10, target_min=20, limit=3)
        self.assertEqual((p["needed_limit"], p["eta_at_needed_limit"]), (4, 37.5))

    def test_doc_example_still_advises_with_both_times(self):
        p = scale.shard_plan(600, 1.5, overhead_min=8, target_min=40, limit=4)
        self.assertEqual(p["needed_limit"], 23)
        self.assertEqual(p["eta_at_needed_limit"], scale.shard_plan(600, 1.5, limit=23)["batch_eta_min"])
        self.assertIn("并发上限 4 不够", p["why"])
        self.assertIn(str(p["eta_at_needed_limit"]), p["why"])

    def test_advice_matches_a_recomputation(self):
        rnd = random.Random(20261215)
        for _ in range(3000):
            units = rnd.randint(1, 400)
            unit_min = rnd.choice([0.1, 0.5, 1, 1.5, 3, 10, 45])
            overhead = rnd.choice([0, 5, 8, 15, 30, 60])
            target = rnd.choice([10, 20, 40, 60])
            limit = rnd.randint(1, 30)
            reserve = rnd.randint(0, 5)
            ratio = rnd.choice([0, 0.1, 0.3, 0.5])
            args = (units, unit_min, overhead, target)
            p = scale.shard_plan(*args, limit=limit, reserve=reserve, max_overhead_ratio=ratio)
            case = (args, limit, reserve, ratio, p["needed_limit"])
            if p["needed_limit"] > limit:
                alt = scale.shard_plan(*args, limit=p["needed_limit"], reserve=reserve, max_overhead_ratio=ratio)
                self.assertLess(alt["batch_eta_min"], p["batch_eta_min"], case)
                self.assertEqual(p["eta_at_needed_limit"], alt["batch_eta_min"], case)
                # and it is the smallest limit that gives that many shards
                fewer = scale.shard_plan(*args, limit=p["needed_limit"] - 1, reserve=reserve, max_overhead_ratio=ratio)
                self.assertLess(fewer["shards"], alt["shards"], case)
            else:
                self.assertNotIn("eta_at_needed_limit", p, case)
                for more in (1, 5, 50):
                    q = scale.shard_plan(*args, limit=limit + more, reserve=reserve, max_overhead_ratio=ratio)
                    self.assertEqual(q["batch_eta_min"], p["batch_eta_min"], (case, more))


class LockFilesEscalateB5(unittest.TestCase):
    """CX-31: Cargo.lock, poetry.lock and uv.lock gave scope=related. Manifests and lock files are defined in
    pairs per ecosystem; this table is written out independently of the script's."""

    PAIRS = {
        "npm": (["package.json"], ["package-lock.json", "npm-shrinkwrap.json"]),
        "pnpm": (["package.json", "pnpm-workspace.yaml"], ["pnpm-lock.yaml"]),
        "yarn": (["package.json"], ["yarn.lock"]),
        "bun": (["package.json"], ["bun.lockb", "bun.lock"]),
        "poetry": (["pyproject.toml"], ["poetry.lock"]),
        "uv": (["pyproject.toml"], ["uv.lock"]),
        "pdm": (["pyproject.toml"], ["pdm.lock"]),
        "pipenv": (["Pipfile"], ["Pipfile.lock"]),
        "pip": (["setup.py", "setup.cfg", "requirements.txt", "requirements-dev.txt"], []),
        "go": (["go.mod", "go.work"], ["go.sum", "go.work.sum"]),
        "cargo": (["Cargo.toml"], ["Cargo.lock"]),
        "bundler": (["Gemfile"], ["Gemfile.lock"]),
        "composer": (["composer.json"], ["composer.lock"]),
        "gradle": (["build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"],
                   ["gradle.lockfile"]),
        "maven": (["pom.xml"], []),
        "swiftpm": (["Package.swift"], ["Package.resolved"]),
        "pub": (["pubspec.yaml"], ["pubspec.lock"]),
    }

    def test_codex_counterexample(self):
        rc, o, _ = cli("test-scope", "--changed", "Cargo.lock", "apps/foo/poetry.lock", "apps/foo/uv.lock")
        self.assertEqual((rc, o["scope"], o["reason"]), (0, "full", "shared_foundation"))
        self.assertEqual([h["file"] for h in o["foundation_hits"]], ["Cargo.lock", "apps/foo/poetry.lock", "apps/foo/uv.lock"])

    def test_every_manifest_and_lock_file_at_the_root_and_in_a_package(self):
        for eco, (manifests, locks) in sorted(self.PAIRS.items()):
            for name in manifests + locks:
                for path in (name, "apps/foo/" + name, "./services/" + name):
                    self.assertEqual(scale.test_scope([path])["scope"], "full", (eco, path))

    def test_script_table_pairs_each_manifest_with_its_lock_files(self):
        table = {eco: (list(m), list(l)) for eco, m, l in scale.DEPENDENCY_FILES}
        for eco, (manifests, locks) in self.PAIRS.items():
            self.assertIn(eco, table)
            for name in manifests:
                self.assertTrue(scale.match_any(name, table[eco][0]), (eco, name))
            for name in locks:
                self.assertTrue(scale.match_any(name, table[eco][1]), (eco, name))
        for eco, (manifests, _) in table.items():
            self.assertTrue(manifests, eco)  # a lock file never stands alone

    def test_lookalikes_stay_related(self):
        for f in ("src/cargo_lock.rs", "docs/uv.lock.md", "src/package.json.ts", "notes/requirements.md",
                  "web/Gemfile_helper.rb", "app/poetry.lock.bak"):
            self.assertEqual(scale.test_scope([f])["scope"], "related", f)


# =====================================================================================
# B4: merge groups
# =====================================================================================

class MergeGroupPathsB4(unittest.TestCase):
    """AG-D03, B-21: an owners key written as shared/** was ignored; '..' was not folded, so
    src/a/../shared/btn.tsx and src/shared/btn.tsx went into one group past the owner."""

    def test_pattern_owner_key_is_refused(self):
        d = {"delivered": [{"id": "s1", "files": ["shared/util.ts", "pages/a.tsx"]}], "owners": {"shared/**": "fix"}}
        rc, o, err = cli("merge-group", stdin=json.dumps(d))
        self.assertEqual((rc, o), (2, None))
        self.assertIn("shared/**", err)
        self.assertIn("'shared/'", err)  # what to write instead
        self.assertNotIn("Traceback", err)
        for key in ("src/*.ts", "a/?/b", "**/LEDGER.md"):
            with self.assertRaises(ValueError):
                scale.merge_group([{"id": "s1", "files": ["x"]}], owners={key: "fix"})

    def test_pattern_in_changed_files_is_refused(self):
        rc, _, err = cli("merge-group", stdin=json.dumps(
            {"delivered": [{"id": "s1", "files": ["pages/a/**"]}, {"id": "s2", "files": ["pages/a/x.tsx"]}]}))
        self.assertEqual(rc, 2)
        self.assertIn("s1", err)
        self.assertNotIn("Traceback", err)

    def test_brackets_are_literal_path_characters(self):
        r = scale.merge_group([{"id": "s1", "files": ["app/blog/[slug]/page.tsx"]},
                               {"id": "s2", "files": ["app/blog/s/page.tsx"]}],
                              owners={"app/blog/[slug]/": "s1"})
        self.assertEqual((r["group"], r["deferred"]), (["s1", "s2"], []))

    def test_dotdot_is_folded(self):
        delivered = [{"id": "s1", "files": ["src/shared/btn.tsx"]}, {"id": "s2", "files": ["src/a/../shared/btn.tsx"]}]
        r = scale.merge_group(delivered, owners={"src/shared/": "fix"})
        self.assertEqual(r["group"], [])
        self.assertEqual({d["id"]: d["reason"] for d in r["deferred"]},
                         {"s1": "touches_owned_file", "s2": "touches_owned_file"})
        r = scale.merge_group(delivered)
        self.assertEqual(r["group"], ["s1"])
        self.assertEqual(r["deferred"][0]["reason"], "overlap")
        self.assertEqual(r["verify_files"], ["src/shared/btn.tsx"])
        r = scale.merge_group([{"id": "s1", "files": ["src/x.ts"]}], owners={"lib/../src/./x.ts": "fix"})
        self.assertEqual(r["deferred"][0]["reason"], "touches_owned_file")
        r = scale.merge_group([{"id": "s1", "files": ["pages/a/..", "./lib//b.ts"]}])
        self.assertEqual(r["verify_files"], ["lib/b.ts", "pages/"])

    def test_absolute_and_escaping_paths_are_refused(self):
        for bad in ("/work/repo/src/util.ts", "../other/x.ts", "src/../../x.ts", "C:/repo/x.ts", ".", "./", ""):
            with self.assertRaises(ValueError, msg=bad):
                scale.merge_group([{"id": "s1", "files": [bad]}])
            with self.assertRaises(ValueError, msg=bad):
                scale.merge_group([{"id": "s1", "files": ["a"]}], owners={bad: "fix"})
        rc, _, err = cli("merge-group", stdin=json.dumps({"delivered": [{"id": "s1", "files": [7]}]}))
        self.assertEqual(rc, 2)
        self.assertNotIn("Traceback", err)

    def test_owner_keys_that_fold_together_must_agree(self):
        with self.assertRaises(ValueError):
            scale.merge_group([{"id": "s1", "files": ["a"]}], owners={"lib/x.ts": "s1", "./lib/x.ts": "s2"})
        r = scale.merge_group([{"id": "s1", "files": ["lib/x.ts"]}], owners={"lib/x.ts": "s1", "./lib/x.ts": "s1"})
        self.assertEqual(r["group"], ["s1"])


class OwnershipBothWaysB4(unittest.TestCase):
    """CX-D7: S1 owns src/money/rate.js; S2 reporting the parent src/money joined the group, while reporting the
    file itself was deferred. A path that contains someone else's owned path is deferred too, under its own
    reason: it is not proof that the owned file changed, so it is expanded to the real files first."""

    OWNERS = {"src/money/rate.js": "S1"}

    def test_parent_directory_of_an_owned_file_is_deferred(self):
        for path in ("src/money", "src/money/", "src", "src/./money"):
            r = scale.merge_group([{"id": "S2", "files": [path]}], owners=self.OWNERS)
            self.assertEqual(r["group"], [], path)
            d = r["deferred"][0]
            self.assertEqual(d["reason"], "covers_owned_file", path)
            self.assertEqual(d["owners"], {"src/money/rate.js": ["S1"]})

    def test_the_file_itself_is_still_touches_owned_file(self):
        r = scale.merge_group([{"id": "S2", "files": ["src/money/rate.js"]}], owners=self.OWNERS)
        self.assertEqual(r["deferred"][0]["reason"], "touches_owned_file")

    def test_the_owner_and_unowned_entries_inside_are_fine(self):
        r = scale.merge_group([{"id": "S1", "files": ["src/money/"]}], owners=self.OWNERS)
        self.assertEqual(r["group"], ["S1"])
        r = scale.merge_group([{"id": "S2", "files": ["src/money/"]}],
                              owners={"src/": "S2", "src/money/free.js": None, "src/money/both.js": ["S1", "S2"]})
        self.assertEqual(r["group"], ["S2"])

    def test_cli_counterexample(self):
        rc, o, _ = cli("merge-group", stdin=json.dumps(
            {"delivered": [{"id": "S2", "files": ["src/money"]}], "owners": self.OWNERS}))
        self.assertEqual((rc, o["group"], o["deferred"][0]["reason"]), (0, [], "covers_owned_file"))


class DependenciesB4(unittest.TestCase):
    """B-21, CX-D7: a dependency that was neither delivered nor pending counted as met. Merged prerequisites
    are passed as `merged`; anything else unknown keeps the shard out of the group."""

    def test_unknown_dependency_is_not_met(self):
        d = {"delivered": [{"id": "backend", "files": ["service/"], "depends_on": ["absent"]}],
             "owners": {"service/auth.py": "auth"}}
        rc, o, _ = cli("merge-group", stdin=json.dumps(d))
        self.assertEqual((rc, o["group"]), (0, []))
        r = scale.merge_group([{"id": "s2", "files": ["b.ts"], "depends_on": ["s1"]}])
        self.assertEqual(r["group"], [])
        self.assertEqual(r["deferred"][0]["reason"], "unknown_dependency:s1")

    def test_merged_dependency_is_met(self):
        r = scale.merge_group([{"id": "s2", "files": ["b.ts"], "depends_on": ["s1", 3]}], merged=["s1", 3])
        self.assertEqual(r["group"], ["s2"])
        rc, o, _ = cli("merge-group", stdin=json.dumps(
            {"delivered": [{"id": "s2", "files": ["b.ts"], "depends_on": ["s1"]}], "merged": ["s1"]}))
        self.assertEqual((rc, o["group"]), (0, ["s2"]))

    def test_pending_still_wins_over_merged(self):
        r = scale.merge_group([{"id": "s2", "files": ["b.ts"], "depends_on": ["s1"]}],
                              pending=[{"id": "s1", "eta_min": 30}], merged=["s1"])
        self.assertEqual(r["deferred"][0]["reason"], "depends_on:s1")

    def test_merged_must_be_a_list_of_ids(self):
        for bad in ('"s1"', '[{"id": "s1"}]', '[true]', '{"s1": 1}'):
            rc, _, err = cli("merge-group", stdin='{"delivered": [], "merged": %s}' % bad)
            self.assertEqual(rc, 2, bad)
            self.assertNotIn("Traceback", err)

    def test_files_that_are_not_a_list_keep_the_shard_out(self):
        # Codex final review: files={} plus an unknown prerequisite joined the group
        r = scale.merge_group([{"id": "a", "files": {}}, {"id": "b"}, {"id": "c", "files": []}, {"id": "d", "files": "x.ts"}])
        self.assertEqual({d["id"]: d["reason"] for d in r["deferred"]}, {"a": "files_unknown", "b": "files_unknown"})
        self.assertEqual(r["group"], ["c", "d"])


if __name__ == "__main__":
    unittest.main()
