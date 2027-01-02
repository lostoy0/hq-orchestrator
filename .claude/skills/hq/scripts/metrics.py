#!/usr/bin/env python3
"""Summarize hq run records (JSONL, schema v1) into a metrics report.

Usage: metrics.py <file|dir...> [--format md|json] [--last N] [--project NAME]
                  [--since-version V] [--before-version V]
       metrics.py <file|dir...> --lint [--format md|json] [--last N] [--project NAME]
                  [--since-version V] [--before-version V]
       metrics.py <file|dir...> --check-changelog CHANGELOG.md [--format md|json]
       metrics.py <file|dir...> --export-anon [--raw] [--last N] [--project NAME]
       metrics.py <file|dir...> --check-run RUN_ID [--task-ids IDS|@FILE] [--fill-version V] [--format md|json]
       metrics.py <dir> --start-run RUN_ID [--format md|json]
--lint checks records across runs for data-hygiene warnings (corrupt lines, key-field coverage <50%,
tasks with tier_score but missing score, invalid enums on task / found_issues / capability_gaps,
unknown keys on capability_gaps, missing review_rounds on reworked/independently-reviewed/multi-round tasks,
missing effort on tasks specifying a concrete (non-inherit) model,
missing run project or task host metadata, and found_issues origin_task_id missing independent_review or
mismatching findings/major counts) and exits 1 when any warning is found. It is read-only.
--check-run validates one run's records (enum values, keys of nested objects, the run line and its task
count, partial / conflicting lines, severity_max vs independent_review.major) and exits 1 when anything is
wrong. It is read-only. Only two explicit options write: --start-run, called when a batch starts, records
started_at and the installed plugin version as plugin_version_at_start; --fill-version V (with --check-run)
writes V into a run line whose version fields are missing, atomically. Nothing fills a version on its own.
--export-anon prints an anonymized JSON for sharing: records are first reduced to a
whitelist of enum/number/boolean fields (all free text, project and goal dropped, run ids
hashed, timestamps cut to dates), then summarized; --raw also includes those records.
Records of type "monitor" (written by older versions) are ignored.
"""
import argparse
import hashlib
import json
import math
import os
import re
import statistics
import sys
import tempfile
from datetime import datetime, timedelta, timezone

MIN_N = 3
REVIEW_OUTCOMES = ("pass", "pass_with_fixes", "rework", "failed")
TIER_ORDER = ["T0", "T1", "T2", "T3", "T4"]


def num(x):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    if isinstance(x, float) and not math.isfinite(x):
        return None
    return x


def cnt(x):
    v = num(x)
    return v if v is not None else 0


def parse_ts(s):
    if not isinstance(s, str):
        return None
    try:
        d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def collect_files(paths):
    files = []
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, names in os.walk(p):
                dirs.sort()
                files += [os.path.join(root, n) for n in sorted(names) if n.endswith(".jsonl")]
        elif os.path.isfile(p):
            files.append(p)
        else:
            sys.exit("metrics.py: path not found: %s" % p)
    return files


def _canon(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False)


def _empty(v):
    """No information: null, "", [] or {} (False and 0 are observations)."""
    return v is None or (isinstance(v, (str, list, dict)) and not v)


CLEARABLE = ("cancelled_tasks", "handed_off_tasks")  # run-line lists that say who is left: [] is the later truth


def _keeps(new, old):
    """True when `new` still has every value `old` has (nested objects included). This is what makes a later
    line a complete revision; a line that leaves out or blanks a field the record already had is partial."""
    for k, v in old.items():
        if _empty(v) or (k in CLEARABLE and new.get(k) == []):
            continue
        nv = new.get(k)
        if _empty(nv) or (isinstance(v, dict) and not (isinstance(nv, dict) and _keeps(nv, v))):
            return False
    return True


def _lost(new, old, pre=""):
    """Dotted names of the fields `old` has and `new` leaves out or blanks."""
    out = []
    for k, v in old.items():
        if _empty(v) or (k in CLEARABLE and new.get(k) == []):
            continue
        nv = new.get(k)
        if _empty(nv) or (isinstance(v, dict) and not isinstance(nv, dict)):
            out.append(pre + k)
        elif isinstance(v, dict):
            out += _lost(nv, v, pre + k + ".")
    return out


def _adds_only(big, small):
    """True when `big` carries every value of `small` unchanged (an empty value counts as absent): it only adds
    fields, so taking it loses nothing and contradicts nothing, whatever order the two were read in. A list may
    grow at the end and its items may gain fields the same way (followups whose fixed_in was filled in later)."""
    if isinstance(big, dict) and isinstance(small, dict):
        return all(_empty(v) or (k in big and _adds_only(big[k], v)) for k, v in small.items())
    if isinstance(big, list) and isinstance(small, list):
        return len(big) >= len(small) and all(_adds_only(b, s) for b, s in zip(big, small))
    return _canon(big) == _canon(small)


def _blanks(new, old):
    """True when `new` spells out an empty value for a field `old` has a value for (clearing it by appending)."""
    for k, v in new.items():
        ov = old.get(k)
        if _empty(ov):
            continue
        if _empty(v) or (isinstance(v, dict) and isinstance(ov, dict) and _blanks(v, ov)):
            return True
    return False


def _differing(a, b):
    return sorted(k for k in set(a) | set(b) if k not in a or k not in b or _canon(a[k]) != _canon(b[k]))


def _settle(versions):
    """Reconcile every line read for one record (one task of one run, one run line, one merge group).
    versions: [(file, line_no, rec)] in read order. Returns (kept, quarantined): kept is one of the lines as
    written (lines are never stitched together); quarantined lists the lines left out of the statistics.

    Within a file the append order is the time order: a later line that keeps every value of the current one
    is a complete revision and replaces it; a later line that drops values the record had is `partial` and is
    quarantined. Across files there is no order: an identical copy counts once, a copy that only adds fields
    wins, a copy whose own history already contains the other file's version wins (it moved on from it) and
    a version another file already replaced is stale. Anything else is a `conflict`: the version read first
    stays (the retro command lists the project's own records first), unless only the other one is complete.
    """
    if len(versions) == 1:  # the usual case: written once, read once
        return versions[0] + (None,), []
    by_file = {}
    for f, ln, rec in versions:
        by_file.setdefault(f, []).append((ln, rec, _canon(rec)))
    kept, gone, out = None, set(), []
    for f, seq in by_file.items():
        cur, hist = seq[0], set()
        for x in seq[1:]:
            if x[2] == cur[2]:
                continue
            if _keeps(x[1], cur[1]):
                hist.add(cur[2])
                cur = x
            elif _adds_only(cur[1], x[1]) and not _blanks(x[1], cur[1]):
                continue  # repeats values the record already has: nothing to replace, nothing lost
            else:
                out.append({"kind": "partial", "file": f, "line": x[0], "kept_file": f, "kept_line": cur[0],
                            "fields": _lost(x[1], cur[1])})
        new = (f,) + cur
        if kept is None:
            kept = new
        elif new[3] == kept[3] or new[3] in gone or _adds_only(kept[2], new[2]):
            pass
        elif kept[3] in hist or _adds_only(new[2], kept[2]):
            gone.add(kept[3])
            kept = new
        else:
            if _keeps(new[2], kept[2]) and not _keeps(kept[2], new[2]):
                kept, new = new, kept  # a partial line never outranks the complete record
            out.append({"kind": "conflict", "file": new[0], "line": new[1], "kept_file": kept[0], "kept_line": kept[1],
                        "fields": _differing(kept[2], new[2])})
        gone |= hist
    return kept, out


def load(files):
    """Return (runs, corrupt). runs: ordered dict run key -> {'run': dict|None, 'tasks': [..], 'merges': [..],
    'rid': run_id, 'quarantine': [..]}.

    The same run is often read from several places (.hq/runs, .hq/runs-archive, ~/.claude/hq/runs), so every
    record is reconciled over all the lines read for it (see _settle): a task by (run, task_id), a merge by
    (run, batch_id, group_seq), the run line by run. Identical copies count once and a complete revision
    appended to the same file replaces the earlier line, but a partial line, a second run line that drops what
    the first had, or a differing copy from another file no longer replaces anything: it goes to the run's
    'quarantine' list (kind partial / conflict, with file and line) and is reported. A merge without group_seq
    is dropped when an identical record was already read; tasks without task_id are all kept.

    Runs are told apart by project as well as run_id: when copies of two projects share a run_id they become
    two runs keyed "<project>/<run_id>" (flagged 'collision'); otherwise the key is the run_id. The project is
    taken per copy (one run_id in one file): its run line's `project`, else the first task's that has one, so a
    mistyped project on a single task line does not split a run.
    Records of type "monitor" (older versions) and other types are ignored.
    """
    corrupt, raw = 0, []
    run_proj, task_proj = {}, {}
    for f in files:
        stem = os.path.splitext(os.path.basename(f))[0]
        with open(f, encoding="utf-8", errors="replace") as fh:
            for ln, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    corrupt += 1
                    continue
                if not isinstance(rec, dict):
                    corrupt += 1
                    continue
                t = rec.get("type")
                if t not in ("task", "run", "merge"):
                    continue
                rid = rec.get("run_id")
                rid = rid if isinstance(rid, str) and rid else stem
                p = rec.get("project")
                if isinstance(p, str) and p and t != "merge":
                    (run_proj if t == "run" else task_proj).setdefault((f, rid), p)
                raw.append((f, ln, t, rid, rec))
    copy_proj = lambda f, rid: run_proj.get((f, rid)) or task_proj.get((f, rid))
    projects = {}  # run_id -> known projects of its copies, in read order
    for f, rid in list(run_proj) + list(task_proj):
        p = copy_proj(f, rid)
        if p not in projects.setdefault(rid, []):
            projects[rid].append(p)
    runs, slots, order = {}, {}, {}
    for f, ln, t, rid, rec in raw:
        p, clash = copy_proj(f, rid), len(projects.get(rid, ())) > 1
        key = "%s/%s" % (p, rid) if clash and p else rid
        if key not in runs:
            runs[key] = {"run": None, "tasks": [], "merges": [], "rid": rid, "quarantine": []}
            if clash:
                runs[key].update(collision=True, project=p)
            slots[key], order[key] = {}, []
        if t == "run":
            slot = ("run",)
        elif t == "task":
            tid = rec.get("task_id")
            slot = ("task", tid) if isinstance(tid, str) and tid else None
        else:  # v0.11.0: group merges
            gs, bid = num(rec.get("group_seq")), rec.get("batch_id")
            # without group_seq: identical records count once (the content is the key)
            slot = ("merge", bid if isinstance(bid, str) else None, gs) if gs is not None else ("merge=", _canon(rec))
        if slot is None:
            order[key].append((t, rec))
            continue
        if slot not in slots[key]:
            slots[key][slot] = []
            order[key].append(slot)
        slots[key][slot].append((f, ln, rec))
    for key, r in runs.items():
        for item in order[key]:
            if item[0] == "task" and isinstance(item[1], dict):  # a task without task_id
                r["tasks"].append(item[1])
                continue
            kept, bad = _settle(slots[key][item])
            kind = "merge" if item[0] == "merge=" else item[0]
            if kind == "run":
                r["run"] = kept[2]
            else:
                r["tasks" if kind == "task" else "merges"].append(kept[2])
            r["quarantine"] += [dict(q, type=kind, task_id=item[1] if kind == "task" else None) for q in bad]
    known = {(run_project(r), r["rid"], t["task_id"]) for r in runs.values() for t in r["tasks"] if isinstance(t.get("task_id"), str)}
    for r in runs.values():
        r["known"] = known  # shared: still tells a run that was filtered out later (--last) from one that never existed
    return runs, corrupt


def run_project(r):
    p = (r["run"] or {}).get("project")
    if isinstance(p, str) and p:
        return p
    for t in r["tasks"]:
        if isinstance(t.get("project"), str) and t["project"]:
            return t["project"]
    return None


def rate(k, n):
    return k / n if n else None


SPARSE_BELOW = 0.5  # a signal that depends on a field present in fewer than half of the records is marked sparse


def wilson(k, n, z=1.96):
    """Wilson score interval (95% by default) for k successes in n trials; None when n == 0."""
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def judge(k, n, thr, side):
    """Confidence of a proportion signal against its threshold. side='below': the signal fires when the rate is
    under thr, 'above': when it is over thr. strong = the whole interval is on the firing side of thr."""
    ci = wilson(k, n)
    if ci is None:
        return None, None
    ok = ci[1] < thr if side == "below" else ci[0] > thr
    return ("strong" if ok else "weak"), ci


def med(xs):
    return statistics.median(xs) if xs else None


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def ratio(t):
    a, e = num(t.get("actual_min")), num(t.get("est_min"))
    return a / e if a is not None and e and e > 0 else None


def attempts_of(t):
    """`attempts` as a count (a whole number >= 1); None when it is missing, null, a boolean, text, 0 or fractional.
    A reviewed task without a usable count is "尝试次数未知": it is neither a first pass nor a failed one (the
    schema's own example review task has no attempts, and True == 1 in Python)."""
    v = num(t.get("attempts"))
    return int(v) if v is not None and v >= 1 and float(v).is_integer() else None


def first_pass(t):
    """一次通过 (the old measure, kept as it is: ruling 4 of the 2026-12-15 review): one attempt and the review
    passed. A task that took several cold review rounds still counts; first_round_clean() is the stricter one."""
    return attempts_of(t) == 1 and t.get("review_outcome") in ("pass", "pass_with_fixes")


def first_round_clean(t):
    """首轮无返工: a first pass that was not reworked either (no rework / failed outcome and fewer than 2 cold
    review rounds; a task without review_rounds is judged by its outcome, as in the rework rate)."""
    return first_pass(t) and not is_rework(t)


def reviewed(t):
    return t.get("review_outcome") in REVIEW_OUTCOMES


SBR_ROUND_RE = re.compile(r"^(?:0|(?:[CHML]\d+)+)$")
SBR_PART_RE = re.compile(r"([CHML])(\d+)")


def parse_sbr(v):
    """severity_by_round (v0.24.6) 'M2L5>M1L4>0' -> [{'C': 0, 'H': 0, 'M': 2, 'L': 5}, ...]; None when malformed.
    One part per cold review round, oldest first; C/H/M/L = critical/high/medium/low counts, 0 = no findings."""
    if not isinstance(v, str) or not v.strip():
        return None
    out = []
    for part in v.strip().split(">"):
        part = part.strip()
        if not SBR_ROUND_RE.match(part):
            return None
        d = dict.fromkeys("CHML", 0)
        for k, c in SBR_PART_RE.findall(part):
            d[k] += int(c)
        out.append(d)
    return out


def rounds_of(t):
    """Cold review rounds (v0.24.6): review_rounds when it is an integer >= 0, else the number of rounds in a
    well-formed severity_by_round, else None."""
    v = num(t.get("review_rounds"))
    if v is not None and v >= 0 and float(v).is_integer():
        return int(v)
    sbr = parse_sbr(t.get("severity_by_round"))
    return len(sbr) if sbr else None


def is_rework(t, rounds=True):
    """review_outcome rework/failed; since v0.24.6 also a task that took >= 2 cold review rounds
    (multi-round fixes used to pass as one 'pass_with_fixes' and stayed invisible)."""
    if t.get("review_outcome") in ("rework", "failed"):
        return True
    r = rounds_of(t) if rounds else None
    return r is not None and r >= 2


def rework_base(t, rounds=True):
    """已审任务, the denominator of every rework rate: a review outcome, or at least one recorded cold review round.
    An unreviewed task says nothing about rework; counting it as "no rework" made more reviewing look like worse
    quality (A-03: review coverage 20% -> 100% read as a rising rework rate)."""
    return reviewed(t) or (rounds and (rounds_of(t) or 0) >= 1)


def rework_stats(ts):
    """(rework rate over reviewed tasks, reviewed count)."""
    base = [t for t in ts if rework_base(t)]
    return rate(sum(1 for t in base if is_rework(t)), len(base)), len(base)


def medium_streak(t, before=()):
    """Longest run of consecutive review rounds that still had a Medium-or-above finding, and that reaches into the
    rounds of t itself. before: the earlier tasks of its repair chain (chain_rows); each holds only its own rounds."""
    cur = 0
    for x in before:
        for d in parse_sbr(x.get("severity_by_round")) or [dict.fromkeys("CHML", 0)]:    # 不知道的轮次不连着算
            cur = cur + 1 if d["C"] + d["H"] + d["M"] > 0 else 0
    best = 0
    for d in parse_sbr(t.get("severity_by_round")) or []:
        cur = cur + 1 if d["C"] + d["H"] + d["M"] > 0 else 0
        best = max(best, cur)
    return best


def chain_rows(key, t, find):
    """The earlier tasks of the repair chain of t, oldest first: `chain` names the task this one repairs, in the same run
    or as "<run_id>/<task_id>". find(run key, reference) -> (run key, row) or something else when it is not recorded."""
    out, seen = [], {id(t)}
    while isinstance(t.get("chain"), str):
        got = find(key, t["chain"])
        if not isinstance(got, tuple) or id(got[1]) in seen:
            break
        key, t = got
        seen.add(id(t))
        out.insert(0, t)
    return out


def chain_sbr(ts):
    """severity_by_round of a whole chain, for messages."""
    return ">".join(x["severity_by_round"].strip() if parse_sbr(x.get("severity_by_round")) else "?" for x in ts)


def pass_conflict(t, any_rounds=False):
    """Why review_outcome=pass / pass_with_fixes contradicts the review facts of the task, or None. A Critical/High
    (independent_review.major or severity_by_round), or two and more cold rounds with a Medium-or-above finding.
    any_rounds: two and more rounds are enough by themselves (record.py finish, which writes new records; an old
    record is only reported when it shows what the extra round was for)."""
    if t.get("review_outcome") not in ("pass", "pass_with_fixes"):
        return None
    sbr = parse_sbr(t.get("severity_by_round")) or []
    ir = t.get("independent_review") if isinstance(t.get("independent_review"), dict) else {}
    if (num(ir.get("major")) or 0) > 0 or any(d["C"] + d["H"] > 0 for d in sbr):
        return "检出 Critical/High（major）缺陷"
    n = rounds_of(t) or 0
    if n >= 2 and (any_rounds or any(d["M"] > 0 for d in sbr)):
        return "经过 %d 轮审核退修" % n
    return None


def pass_conflict_text(t, why):
    return ("审核记录显示%s，禁止记 review_outcome=%s：按口径须记 rework（或 failed），退修重交付须用 register --retry "
            "使 attempts >= 2" % (why, json.dumps(t.get("review_outcome"))))


def review_conflicts(t):
    """[(field, text)]: contradictions between severity_by_round and the hand-written review fields of one task."""
    out = []
    sbr = parse_sbr(t.get("severity_by_round")) or []
    ch, total = sum(d["C"] + d["H"] for d in sbr), sum(sum(d.values()) for d in sbr)
    sm = t["issues"].get("severity_max") if isinstance(t.get("issues"), dict) else None
    if ch and sm != "major":
        out.append(("issues.severity_max", "severity_by_round 有 %d 个 Critical/High，issues.severity_max 却是 %s（应为 major）"
                    % (ch, json.dumps(sm, ensure_ascii=False))))
    ir = t.get("independent_review")
    if isinstance(ir, dict) and ir.get("ran") is True:
        for k, need, what in (("major", ch, "Critical/High 数"), ("findings", total, "问题总数")):
            if (num(ir.get(k)) or 0) < need:
                out.append(("independent_review." + k, "independent_review.%s=%s 小于 severity_by_round 的%s %d"
                            % (k, json.dumps(ir.get(k), ensure_ascii=False), what, need)))
    why = pass_conflict(t)
    if why:
        out.append(("review_outcome", pass_conflict_text(t, why)))
    return out


def verified_unreviewed(t):
    """No review outcome, but verified: verify_pass true and attempts <= 1 (a numeric attempts is required)."""
    a = num(t.get("attempts"))
    return not reviewed(t) and t.get("verify_pass") is True and a is not None and a <= 1


def fp_stats(ts):
    """First-pass rate counted over reviewed tasks only (v0.11.2): tasks without a review_outcome are
    listed as unreviewed instead of being counted as not passed. Reviewed tasks without a usable `attempts` are
    listed as attempts_unknown_n and left out of the denominator (first_pass_n) as well.
    first_round_clean_*: 首轮无返工 over the same denominator (ruling 4: shown next to the old rate)."""
    rev = [t for t in ts if reviewed(t)]
    known = [t for t in rev if attempts_of(t) is not None]
    k = sum(1 for t in known if first_pass(t))
    c = sum(1 for t in known if first_round_clean(t))
    return {"first_pass_rate": rate(k, len(known)), "first_pass_k": k, "first_pass_n": len(known),
            "first_round_clean_rate": rate(c, len(known)), "first_round_clean_k": c,
            "reviewed_n": len(rev), "attempts_unknown_n": len(rev) - len(known),
            "unreviewed_n": len(ts) - len(rev), "verified_unreviewed_n": sum(1 for t in ts if verified_unreviewed(t))}


def is_review(t):
    return t.get("kind") == "review"


def nonreview_stats(ts):
    """非审核任务一次通过率: the first-pass rate over tasks that are not kind=review (a task without a kind counts as
    not a review, as in review_rounds_coverage). Review tasks pass at the first attempt almost by definition, so the
    mixed rate overstates how well a tier or model does; tier-choice and downgrade signals read this one. The
    coverages are over the same tasks."""
    nr = [t for t in ts if not is_review(t)]
    fp = fp_stats(nr)
    out = {"nonreview_" + k: fp[k] for k in ("first_pass_rate", "first_pass_k", "first_pass_n", "reviewed_n",
                                             "attempts_unknown_n")}
    out.update(nonreview_n=len(nr), nonreview_first_pass_ci=wilson(fp["first_pass_k"], fp["first_pass_n"]),
               nonreview_cov_first_pass=cov_frac(nr, ("attempts", "review_outcome")),
               nonreview_cov_review=cov_frac(nr, ("review_outcome",)))
    return out


def issue(t, k):
    i = t.get("issues")
    return cnt(i.get(k)) if isinstance(i, dict) else 0


FOUND_ISSUE_STAGES = ("review", "integration")


def found_issues(t):
    """v0.3.3 optional field on review tasks: [{severity, origin_task_id, stage?}] (non-dict items ignored)."""
    fi = t.get("found_issues")
    return [x for x in fi if isinstance(x, dict)] if isinstance(fi, list) else []


OUTSIDE = object()  # the origin is recorded, in a run that is not part of this report


def origin_resolver(runs):
    """resolve(run, oid) -> (run key, task row) | OUTSIDE | None for a found_issues[].origin_task_id. Besides a task of
    the same run, an origin can be "<run_id>/<task_id>" of another run of the same project, or a task this run handed
    off: then it is the record of the next run that has one under the same task_id."""
    own, by_ref = {}, {}
    for key, r in runs.items():
        own[key] = {t["task_id"]: t for t in r["tasks"] if isinstance(t.get("task_id"), str) and t["task_id"]}
        for tid, t in own[key].items():
            by_ref.setdefault((run_project(r), r.get("rid", key), tid), (key, t))
    order = run_order(runs)

    def resolve(key, oid):
        if not isinstance(oid, str) or not oid:
            return None
        if oid in own[key]:
            return key, own[key][oid]
        r, proj = runs[key], run_project(runs[key])
        for n, c in enumerate(oid):                          # a task_id may hold "/" itself, so try every split
            if c == "/":
                ref = (proj, oid[:n], oid[n + 1:])
                if ref in by_ref:
                    return by_ref[ref]
                if ref in (r.get("known") or ()):
                    return OUTSIDE
        if oid in handed_off(r):
            later = [k for k in runs if order[k] > order[key] and run_project(runs[k]) == proj and oid in own[k]]
            if later:
                k = min(later, key=order.get)
                return k, own[k][oid]
        return None
    return resolve


def run_order(runs):
    """{run key: position in time}; runs started in the same second, or without a time, stay in read order."""
    when = {k: run_time(r) for k, r in runs.items()}
    return {k: n for n, k in enumerate(sorted(runs, key=lambda k: (when[k] is None, when[k].timestamp() if when[k] else 0)))}


def handed_off(r):
    v = (r["run"] or {}).get("handed_off_tasks")
    return v if isinstance(v, list) else []


def attribute_detail(tasks, resolve=None, extra=None):
    """Attribute review tasks' found_issues to their origin tasks.

    resolve(oid) -> the origin's row, OUTSIDE or None; without it an origin is looked up among `tasks` (one run).
    Returns (extra, unattributed, majors): extra maps id(origin task) -> {"n": integration_count,
    "major": integration_major} (plus optional "review_n"/"review_major" when pre-merge review items exist);
    only stage=="integration" (or legacy items omitting stage when the origin task has issues.review==0) count
    toward integration and escaped_major; stage=="review" (or legacy items when issues.review>0) stay out of
    integration/escaped_major while still contributing to major_issues.
    unattributed counts found issues whose origin_task_id is missing, names no recorded task, or the
    review task itself (a review task's own findings are never counted on itself); majors lists the unattributed
    ones of severity major ({task_id of the review task, origin_task_id}), which no per-task count can show.
    """
    by_id = {t["task_id"]: t for t in tasks if isinstance(t.get("task_id"), str) and t["task_id"]}
    resolve = resolve or (lambda oid: by_id.get(oid) if isinstance(oid, str) else None)
    extra = {} if extra is None else extra
    unattributed, majors = 0, []
    for t in tasks:
        for x in found_issues(t):
            oid = x.get("origin_task_id")
            o = resolve(oid)
            if o is OUTSIDE:
                continue
            if o is None or o is t:
                unattributed += 1
                if x.get("severity") == "major":
                    majors.append({"task_id": t.get("task_id") if isinstance(t.get("task_id"), str) else None,
                                   "origin_task_id": oid if isinstance(oid, str) and oid else None})
                continue
            st = x.get("stage")
            is_integ = (st == "integration") or (st is None and issue(o, "review") == 0)
            e = extra.setdefault(id(o), {"n": 0, "major": False})
            if is_integ:
                e["n"] += 1
                e["major"] = e["major"] or x.get("severity") == "major"
            else:
                e["review_n"] = e.get("review_n", 0) + 1
                e["review_major"] = e.get("review_major", False) or x.get("severity") == "major"
    return extra, unattributed, majors


def attribute(tasks):
    """(extra, unattributed) of attribute_detail()."""
    return attribute_detail(tasks)[:2]


def attribute_runs(runs):
    """attribute_detail() over every run: (merged extra, {run_id: unattributed}, {run_id: unattributed majors})."""
    extra, un, maj, resolve = {}, {}, {}, origin_resolver(runs)

    def row(rid, oid):
        got = resolve(rid, oid)
        return got[1] if isinstance(got, tuple) else got
    for rid, r in runs.items():
        _, un[rid], maj[rid] = attribute_detail(r["tasks"], lambda oid, rid=rid: row(rid, oid), extra)
    return extra, un, maj


def integ(t, extra):
    """issues.integration plus the integration-stage issues review tasks attributed to t."""
    return issue(t, "integration") + (extra or {}).get(id(t), {}).get("n", 0)


def is_major(t, extra=None):
    e = (extra or {}).get(id(t), {})
    return (isinstance(t.get("issues"), dict) and t["issues"].get("severity_max") == "major") or \
        e.get("major", False) or e.get("review_major", False)


STAGES = ("review", "integration", "user")  # where a problem was found: issues.<stage> counts it
SEV_RANK = {"none": 0, "minor": 1, "major": 2}


def stage_severity(t):
    """issues.severity_by_stage as {stage: none/minor/major} (valid stages only); None when not recorded."""
    i = t.get("issues")
    s = i.get("severity_by_stage") if isinstance(i, dict) else None
    if not isinstance(s, dict):
        return None
    out = {k: s[k] for k in STAGES if s.get(k) in SEV_RANK}
    return out or None


def escaped_major(t, extra=None):
    """Did a major get past review, i.e. was one found at integration or by the user? True / False, or None when
    the record cannot tell. issues.severity_by_stage takes priority when present. Otherwise, an integration-stage
    found_issues major attributed from a review task (stage=="integration", or legacy without stage when
    issues.review==0) counts as integration. Without either, severity_max is the worst problem of the whole task:
    it is placed when only one side has problems (none found after review -> the major was in review; none found
    in review -> it came later); a task with problems both in review and later, or with a major and no counts at
    all, is unknown (CX-D8)."""
    i = t.get("issues") if isinstance(t.get("issues"), dict) else {}
    ss = stage_severity(t)
    ext_major = bool((extra or {}).get(id(t), {}).get("major"))
    if ss is not None:
        if ss.get("integration") == "major" or ss.get("user") == "major":
            return True
        if ext_major and "integration" not in ss:
            return True
        if all(k in ss for k in ("integration", "user") if issue(t, k) > 0):
            return False
    if ext_major:
        return True
    if i.get("severity_max") != "major":
        return False
    later, rev = issue(t, "integration") + issue(t, "user"), issue(t, "review")
    if later > 0 and rev <= 0:
        return True
    if later <= 0 and rev > 0:
        return False
    return None


def quality(tasks, runs, extra=None, unattributed=0, unattributed_major=0):
    """extra/unattributed: from attribute(); found_issues are counted on their origin task's integration column.
    unattributed_major: how many of the unattributed found issues are major (they reach no task's major count)."""
    extra = extra or {}
    n = len(tasks)
    ip = [r["integration_pass"] for r in runs if isinstance((r or {}).get("integration_pass"), bool)]
    attributed = sum(extra[id(t)]["n"] for t in tasks if id(t) in extra)
    rw, rwn = rework_stats(tasks)
    esc_ = [escaped_major(t, extra) for t in tasks]
    rr_base = [t for t in tasks if reviewed(t) and t.get("kind") != "review"]
    rr_n = sum(1 for t in rr_base if rounds_of(t) is not None)
    return {
        "n": n,
        "insufficient": n < MIN_N,
        "drift_rate": rate(sum(1 for t in tasks if t.get("drift") is True or t.get("scope_violation") is True), n),
        # only verify_pass == true counts; "partial" is a value but not a pass (counted separately)
        "verify_rate": rate(sum(1 for t in tasks if t.get("verify_evidence") and t.get("verify_pass") is True), n),
        "verify_partial": sum(1 for t in tasks if t.get("verify_pass") == "partial"),
        "avg_issues_review": rate(sum(issue(t, "review") for t in tasks), n),
        "avg_issues_integration": rate(sum(integ(t, extra) for t in tasks), n),
        "attributed_issues": attributed,
        "unattributed_found_issues": unattributed,
        "unattributed_major": unattributed_major,
        "has_found_issues": any(found_issues(t) for t in tasks),
        "avg_issues_user": rate(sum(issue(t, "user") for t in tasks), n),
        "major_issues": sum(1 for t in tasks if is_major(t, extra)),
        # majors found after review (integration / user); unknown: the record cannot place its major
        "escaped_major": sum(1 for x in esc_ if x is True),
        "escaped_major_unknown": sum(1 for x in esc_ if x is None),
        # rework over reviewed tasks (a review outcome or a recorded cold review round); review_coverage = rework_n / n
        "rework_rate": rw,
        "rework_n": rwn,
        "review_coverage": rate(rwn, n),
        # v0.24.6: tasks that needed >= 3 cold review rounds; review_rounds coverage over non-review reviewed tasks
        "multi_round_n": sum(1 for t in tasks if (rounds_of(t) or 0) >= 3),
        "has_review_rounds": any(rounds_of(t) is not None for t in tasks),
        "review_rounds_n": rr_n,
        "review_rounds_base_n": len(rr_base),
        "review_rounds_coverage": rate(rr_n, len(rr_base)),
        "reviewed_n": sum(1 for t in tasks if reviewed(t)),
        "integration_pass_rate": rate(sum(ip), len(ip)),
        "unreviewed_n": sum(1 for t in tasks if not reviewed(t)),
        "verified_unreviewed_n": sum(1 for t in tasks if verified_unreviewed(t)),
        # coverage of the key fields the quality columns are computed from (verify rate, issues, rework rate)
        "key_coverage": key_coverage(tasks),
    }


SCORE_DIMS = ("scope", "ambiguity", "context", "risk", "verify")
VERIFY_LEVELS = ("doc", "code", "high", "e2e")
IR_TRIGGERS = ("high", "tier", "lines", "assist_lines", "other")


def score_val(t, d):
    s = t.get("score")
    v = num(s.get(d)) if isinstance(s, dict) else None
    return int(v) if v is not None and v in (0, 1, 2) else None


def ir_rec(t):
    """The independent_review record when it is a dict with a boolean `ran`, else None."""
    r = t.get("independent_review")
    return r if isinstance(r, dict) and isinstance(r.get("ran"), bool) else None


# field -> "has a usable value" (a missing / null / wrong-typed field counts as absent)
VALID = {
    "est_min": lambda t: num(t.get("est_min")) is not None,
    "actual_min": lambda t: num(t.get("actual_min")) is not None,
    "tokens": lambda t: num(t.get("tokens")) is not None,
    "cost_usd": lambda t: num(t.get("cost_usd")) is not None,
    "tier": lambda t: t.get("tier") in TIER_ORDER,
    # "inherit" says which rule picked the model, not which model ran: nothing can be compared by it
    "model": lambda t: isinstance(t.get("model"), str) and t["model"].strip() not in ("", "inherit", "unknown"),
    "effort": lambda t: isinstance(t.get("effort"), str) and bool(t["effort"].strip()),
    "kind": lambda t: isinstance(t.get("kind"), str) and bool(t["kind"].strip()),
    "verify_level": lambda t: t.get("verify_level") in VERIFY_LEVELS,
    "verify_evidence": lambda t: isinstance(t.get("verify_evidence"), str) and bool(t["verify_evidence"].strip()),
    "verify_pass": lambda t: isinstance(t.get("verify_pass"), bool) or t.get("verify_pass") == "partial",
    "review_outcome": lambda t: t.get("review_outcome") in REVIEW_OUTCOMES,
    "attempts": lambda t: num(t.get("attempts")) is not None,
    "issues": lambda t: isinstance(t.get("issues"), dict) and any(num(t["issues"].get(k)) is not None for k in ("review", "integration", "user")),
    "score": lambda t: any(score_val(t, d) is not None for d in SCORE_DIMS),
    "independent_review": lambda t: ir_rec(t) is not None,
    "review_wait_min": lambda t: num(t.get("review_wait_min")) is not None and t["review_wait_min"] >= 0,
    "review_rounds": lambda t: rounds_of(t) is not None,
    "tokens_incl_cache_read": lambda t: tokens_incl_cache_read(t)[0] is not None,
    "drift": lambda t: isinstance(t.get("drift"), bool) or isinstance(t.get("scope_violation"), bool),
    "user_corrections": lambda t: num(t.get("user_corrections")) is not None,
}


# old A-channel records keep the total in notes: "subagent_tokens=208636+225464+237978" (one number per attempt)
NOTE_TOKENS_RE = re.compile(r"(?<![A-Za-z0-9_])subagent_tokens=(\d+(?:\+\d+)*)")


def tokens_incl_cache_read(t):
    """(total tokens including cache reads, taken_from_notes). This is a different measure from `tokens` (input +
    output + cache_write) and is never added to it: the A channel only reports this total. The field
    tokens_incl_cache_read when it is a whole number >= 0; when the field is absent or null, a
    `subagent_tokens=N[+N...]` in notes (the way older records kept it); otherwise (None, False)."""
    v = t.get("tokens_incl_cache_read")
    if v is not None:
        x = num(v)
        return (x, False) if x is not None and x >= 0 and float(x).is_integer() else (None, False)
    m = NOTE_TOKENS_RE.search(t["notes"]) if isinstance(t.get("notes"), str) else None
    return (sum(int(p) for p in m.group(1).split("+")), True) if m else (None, False)


def usage_incl_cache_read(tasks):
    vals = [tokens_incl_cache_read(t) for t in tasks]
    got = [v for v in vals if v[0] is not None]
    return {"n": len(got), "tasks": len(tasks), "sum": sum(v for v, _ in got) if got else None,
            "from_notes": sum(1 for _, nt in got if nt)}


# v0.11.2: key fields. Below SPARSE_BELOW coverage, signals that depend on one of them are not output
# (kept under suppressed_signals) and the quality table shows "数据不足" instead of a rate.
KEY_FIELDS = ("tier", "model", "effort", "kind", "verify_level", "verify_evidence", "issues", "review_outcome")
QUALITY_FIELDS = ("verify_evidence", "issues", "review_outcome", "drift")


def cov_frac(ts, fields):
    """Share of tasks that have a usable value for every one of `fields`; None when there are no tasks."""
    return rate(sum(1 for t in ts if all(VALID[k](t) for k in fields)), len(ts))


def key_coverage(ts):
    """Coverage of the fields the quality rates are computed from (the md tables write 数据不足 below 50%,
    and a 验收判定 on such a rate cannot be judged 达到)."""
    return {k: cov_frac(ts, (k,)) for k in QUALITY_FIELDS}


def coverage(tasks):
    n = len(tasks)
    fields = {}
    for k in VALID:
        c = sum(1 for t in tasks if VALID[k](t))
        # tasks: the denominator, so `coverage.fields.<f>.rate` in a 验收判定 is sized by all tasks, not by n
        fields[k] = {"n": c, "tasks": n, "rate": rate(c, n), "sparse": n > 0 and c / n < SPARSE_BELOW}
    return {"tasks": n, "fields": fields, "key_fields": list(KEY_FIELDS),
            "key_sparse": [k for k in KEY_FIELDS if fields[k]["sparse"]],
            "joint": {"est_min+actual_min": cov_frac(tasks, ("est_min", "actual_min")),
                      "attempts+review_outcome": cov_frac(tasks, ("attempts", "review_outcome"))}}


def normalized_ratios(runs, skip=frozenset()):
    """id(task) -> actual/est divided by the median actual/est of all tasks (all tiers) of the same run.
    Tasks in `skip` (runs with contradictory time data) are left out."""
    out = {}
    for r in runs.values():
        rs = [(t, ratio(t)) for t in r["tasks"] if id(t) not in skip and ratio(t) is not None]
        m = med([x for _, x in rs])
        if m is None or m <= 0:  # zero / negative median (bad actual_min): normalizing would flip or blow up
            continue
        for t, x in rs:
            out[id(t)] = x / m
    return out


def downgrade_eligible(t, norm):
    """A risk=low task the downgrade hint may use: it has a run-normalized actual/est (time), a usable attempts
    count, a review outcome and a verification result (verify_pass true / false / "partial"). C3 of the 2026-12-15
    review: the hint used to combine the time of some tasks with the review of others (an intersection of zero gave
    a strong hint); now its sample is the tasks that carry all four. Review tasks are left out: they nearly always
    pass at the first attempt and say nothing about whether the tier is too high for the other work."""
    return (not is_review(t) and t.get("risk") == "low" and norm.get(id(t)) is not None
            and attempts_of(t) is not None and reviewed(t) and VALID["verify_pass"](t))


def group(tasks, keyf, skip=frozenset(), norm=None):
    """skip: id()s of tasks from runs with contradictory time data; left out of actual/est only.
    norm: normalized_ratios(); fills the risk=low / run-normalized actual/est fields."""
    norm = norm or {}
    g = {}
    for t in tasks:
        g.setdefault(keyf(t), []).append(t)
    out = []
    for k in sorted(g):
        ts = g[k]
        n = len(ts)
        toks = [num(t.get("tokens")) for t in ts if num(t.get("tokens")) is not None]
        ctoks = [v for v, _ in (tokens_incl_cache_read(t) for t in ts) if v is not None]
        cost = [num(t.get("cost_usd")) for t in ts if num(t.get("cost_usd")) is not None]
        rs = [ratio(t) for t in ts if id(t) not in skip and ratio(t) is not None]
        fp = fp_stats(ts)
        low = [t for t in ts if t.get("risk") == "low"]
        low_norm = [norm[id(t)] for t in low if norm.get(id(t)) is not None]
        lfp = fp_stats(low)
        elig = [t for t in low if downgrade_eligible(t, norm)]
        moves = [tier_moves(t) for t in ts]
        out.append(dict(fp, **nonreview_stats(ts), **{
            "key": k, "n": n, "insufficient": n < MIN_N,
            "cost_n": len(cost), "tokens_n": len(toks),
            "first_pass_ci": wilson(fp["first_pass_k"], fp["first_pass_n"]),
            "low_n": len(low), "low_reviewed_n": lfp["reviewed_n"], "low_first_pass_k": lfp["first_pass_k"],
            "low_first_pass_n": lfp["first_pass_n"], "low_first_pass_rate": lfp["first_pass_rate"],
            "low_norm_ratio_median": med(low_norm), "low_norm_ratio_n": len(low_norm),
            # the downgrade hint's sample (C3): risk=low non-review tasks with time, attempts, review outcome and
            # verify result
            "low_eligible_n": len(elig),
            "low_eligible_first_pass_k": sum(1 for t in elig if first_pass(t)),
            "low_eligible_clean_k": sum(1 for t in elig if first_round_clean(t)),
            "low_eligible_verified_k": sum(1 for t in elig if t.get("verify_pass") is True),
            "low_eligible_ok_k": sum(1 for t in elig if first_round_clean(t) and t.get("verify_pass") is True),
            "low_eligible_norm_ratio_median": med([norm[id(t)] for t in elig]),
            "low_eligible_rounds_cov": cov_frac(elig, ("review_rounds",)),
            "cov_time": cov_frac(ts, ("est_min", "actual_min")),
            "cov_first_pass": cov_frac(ts, ("attempts", "review_outcome")),
            "cov_review": cov_frac(ts, ("review_outcome",)),
            # tier changes by direction (A-08): only a move to a higher tier is an escalation
            "escalation_rate": rate(sum(1 for m in moves if "up" in m), n),
            "downgrade_rate": rate(sum(1 for m in moves if "down" in m), n),
            "handoff_rate": rate(sum(1 for t in ts if cnt(t.get("handoffs")) > 0), n),
            "avg_cost_usd": mean(cost), "avg_tokens": mean(toks),
            # total including cache reads: a different measure from tokens, never mixed into avg_tokens (C8)
            "avg_tokens_incl_cache_read": mean(ctoks), "tokens_incl_cache_read_n": len(ctoks),
            "ratio_median": med(rs), "ratio_n": len(rs),
            "ratio_excluded": sum(1 for t in ts if id(t) in skip and ratio(t) is not None),
            "assumed_model_n": sum(1 for t in ts if "model:assumed" in task_flags(t)),
        }))
    return out


CHANNEL_PREFIX_RE = re.compile(r"^(?:codex|kimi|claude-code|claude|opencode|cursor|dsh|antigravity):(?=.)", re.I)


def split_effort(model, effort):
    """(model, effort) with an effort misspelled into the model name taken out ("m/xhigh" without an effort). A
    recorded effort always wins; "provider/model" names are left alone."""
    if isinstance(model, str):
        head, _, tail = model.strip().rpartition("/")
        e = effort.strip().lower() if isinstance(effort, str) else ""
        if head and tail.lower() in EFFORTS and e in ("", "unknown", tail.lower()):
            return head, tail.lower() if e in ("", "unknown") else effort
    return model, effort


def bare_model(model):
    return CHANNEL_PREFIX_RE.sub("", model.strip())


def split_config(cfg):
    """"model/effort" (model_changes[].from) -> (model, effort), the model name cleaned by split_effort()."""
    model, sep, effort = cfg.rpartition("/")
    return split_effort(model, effort) if sep else (cfg, None)


def model_names(tasks):
    """model -> the name reports use. A channel prefix ("codex:") and capitals are redundant, and dropped, when the same
    model is also recorded under another spelling; a model with one spelling keeps it (it says which CLI ran it)."""
    seen = {}
    for t in tasks:
        cfgs = [(t.get("model"), t.get("effort"))]
        cfgs += [(x.get("model"), x.get("effort")) for x in _dicts(t.get("dispatch_attempts"))]
        for m, e in cfgs:
            if isinstance(m, str):
                m = split_effort(m, e)[0]
                seen.setdefault(bare_model(m).lower(), set()).add(m)
        for x in _dicts(t.get("model_changes")):
            if isinstance(x.get("from"), str):
                m = split_config(x["from"])[0]
                seen.setdefault(bare_model(m).lower(), set()).add(m)
    return {m: (m if len(ms) == 1 else bare) for bare, ms in seen.items() for m in ms}


def same_model(a, b):
    """Two "model/effort" names that may be one configuration: equal without prefix, capitals and "claude-", or one is
    the alias without a version ("opus") of the other ("claude-opus-5-6")."""
    (ma, _, ea), (mb, _, eb) = a.rpartition("/"), b.rpartition("/")
    ma, mb = sorted((re.sub(r"^claude-", "", bare_model(m).lower()).replace(".", "-") for m in (ma, mb)), key=len)
    return ea.lower() == eb.lower() and (ma == mb or not re.search(r"\d", ma) and re.fullmatch(re.escape(ma) + r"(-\d+)+", mb) is not None)


def _dicts(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def config_key(t, names):
    """"model/effort" of a task as the by-model tables group it."""
    m, e = split_effort(t.get("model"), t.get("effort"))
    return "%s/%s" % (names.get(m, m) if isinstance(m, str) else "unknown", e if isinstance(e, str) else "unknown")


# a task split off for one repair round: "B-118-R4fix", "B-118-R2"; a plain "-R1" may be a name of its own
ROUND_ROW_RE = re.compile(r"^(.+?)[-_]R(?:\d+[-_]?fix|[2-9]|\d{2,})$", re.I)


def base_task_id(tid):
    """The task a repair-round row belongs to, or the id itself."""
    m = ROUND_ROW_RE.match(tid) if isinstance(tid, str) else None
    return m.group(1) if m else tid


def base_tasks(tasks):
    """[(task, [its repair-round rows])] within one run. A round row whose base task is not recorded in the run is left
    out: which configuration came first is not known."""
    key = lambda t, tid: (t.get("project"), t.get("run_id"), tid)
    out = [(t, []) for t in tasks if base_task_id(t.get("task_id")) == t.get("task_id")]
    base = {}
    for t, rounds in out:
        if isinstance(t.get("task_id"), str):
            base.setdefault(key(t, t["task_id"]), (t, rounds))
    for t in tasks:
        b = base_task_id(t.get("task_id"))
        if b != t.get("task_id") and key(t, b) in base:
            base[key(t, b)][1].append(t)
    return out


def first_config(t):
    """(tier, "model/effort") a task was first given to; None when unknown. A failure belongs to the configuration that
    failed, not to the one that took over, so later changes are not counted here."""
    ch, da, mc = _dicts(t.get("tier_changes")), _dicts(t.get("dispatch_attempts")), _dicts(t.get("model_changes"))
    tier = ch[0].get("from") if ch else t.get("tier")
    if da:
        model, effort = split_effort(da[0].get("model"), da[0].get("effort"))
    elif mc and isinstance(mc[0].get("from"), str):
        model, effort = split_config(mc[0]["from"])
    else:
        model, effort = split_effort(t.get("model"), t.get("effort"))
    cfg = "%s/%s" % (model, effort)
    known = tier in TIER_ORDER and not set(re.split(r"[:/]", cfg.lower())) & {"", "none", "unknown", "inherit", "default"}
    # "m/high" recorded with another effort contradicts itself: neither configuration can be credited
    if known and "/" in model and model.rpartition("/")[2].lower() in EFFORTS:
        known = False
    return (tier, cfg) if known else None


CONFIG_MIN_N = 5                # reviewed tasks a configuration needs before it is compared
SELF_REVIEW_MANY = 3            # self-review rounds from here on count as "many"


def by_tier_config(tasks, skip=frozenset()):
    """3k: how the first configuration did, per tier and kind of work, and what that says about the default one.
    Nothing is changed here: a recommendation is for the user to confirm."""
    g, names, split = {}, model_names(tasks), {}
    for t, rounds in base_tasks([t for t in tasks if not is_review(t)]):
        fc = first_config(t)
        if fc:
            model, _, effort = fc[1].rpartition("/")
            cfg = "%s/%s" % (names.get(model, model), effort)
            g.setdefault((fc[0], "代码" if t.get("kind") == "code" else "非代码"), {}).setdefault(cfg, []).append(t)
            split[id(t)] = rounds
    out = []
    for (tier, kind), cfgs in sorted(g.items()):
        rows = []
        for cfg, ts in sorted(cfgs.items()):
            # 没记审核轮数的是旧记录或没审过，口径宽得多，和现在的比会偏高：不算进通过率
            rated = [t for t in ts if num(t.get("review_rounds")) is not None]
            # 按轮拆出修复行的任务不是一次通过
            fp = fp_stats([dict(t, attempts=max(2, attempts_of(t) or 0)) if split[id(t)] else t for t in rated])
            late, rounds, back = [], [], 0
            for t in ts:
                da = t.get("dispatch_attempts") if isinstance(t.get("dispatch_attempts"), list) else []
                da = [x for x in da if isinstance(x, dict)]
                if da:
                    m, e = num(da[0].get("minutes")), num(da[0].get("est_min"))
                    r = m / e if m is not None and e else None
                    rounds += [num(da[0]["self_review_rounds"])] if num(da[0].get("self_review_rounds")) is not None else []
                    back += da[-1].get("decision") in ("cancel", "abandon")
                else:                                        # 只有一次尝试时，总用时才是第一个搭配自己的
                    r = ratio(t) if attempts_of(t) == 1 and id(t) not in skip else None
                if r is not None:
                    late.append(r > 2)
            cost = [[num(x.get("cost_usd")) for x in [t] + split[id(t)]] for t in ts]
            cost = [sum(c) for c in cost if None not in c]
            rows.append({"config": cfg, "n": len(ts), "first_pass_k": fp["first_pass_k"], "first_pass_n": fp["first_pass_n"],
                         "first_pass_rate": fp["first_pass_rate"], "first_pass_ci": wilson(fp["first_pass_k"], fp["first_pass_n"]),
                         "late_k": sum(late), "late_n": len(late), "many_reviews_k": sum(x >= SELF_REVIEW_MANY for x in rounds),
                         "many_reviews_n": len(rounds), "taken_back": back, "runs": len({t.get("run_id") for t in rated}), "avg_cost_usd": mean(cost),
                         "enough": fp["first_pass_n"] >= CONFIG_MIN_N})
        out.append(dict({"tier": tier, "kind": kind, "configs": rows}, **tier_advice(rows)))
    return out


def tier_advice(rows):
    ok = [r for r in rows if r["enough"]]
    pct = lambda r: "%s %d/%d" % (r["config"], r["first_pass_k"], r["first_pass_n"])
    if not ok:
        return {"advice": "wait", "advice_text": "样本不足（每个搭配至少 %d 个已审核任务），先不调整" % CONFIG_MIN_N}
    if all(r["first_pass_ci"][1] < 0.6 for r in ok):
        return {"advice": "not_model", "advice_text": "够样本的搭配首次通过率都低（%s）：先查任务说明、拆分大小和审核口径，不急着换模型" % "、".join(map(pct, ok))}
    if len(ok) == 1:
        return {"advice": "wait", "advice_text": "只有 %s 够样本，没有可比的搭配，先不调整" % pct(ok[0])}
    cur, best = max(ok, key=lambda r: r["n"]), max(ok, key=lambda r: (r["first_pass_rate"], r["n"]))
    if best is not cur and same_model(cur["config"], best["config"]):
        return {"advice": "wait", "advice_text": "%s 和 %s 可能是同一个模型的两种写法：先把模型名写成一样再比" % (pct(cur), pct(best))}
    if best["first_pass_rate"] <= cur["first_pass_rate"]:
        return {"advice": "keep", "advice_text": "保持现在用得最多的 %s" % pct(cur)}
    if best["first_pass_ci"][0] > cur["first_pass_ci"][1] and best["runs"] < 2:
        return {"advice": "wait", "advice_text": "%s 明显高于用得最多的 %s，但只来自 1 次运行，再有 1 次运行也这样才建议换" % (pct(best), pct(cur))}
    if best["first_pass_ci"][0] > cur["first_pass_ci"][1]:
        return {"advice": "switch", "from": cur["config"], "to": best["config"],
                "advice_text": "建议默认从 %s 换成 %s，要用户确认后才改" % (pct(cur), pct(best))}
    return {"advice": "wait", "advice_text": "%s 比用得最多的 %s 高，但差距可能是波动，继续攒样本" % (pct(best), pct(cur))}


def cost_by_kind(tasks):
    g = {}
    for t in tasks:
        k = t.get("kind") if isinstance(t.get("kind"), str) else "unknown"
        g.setdefault(k, []).append(t)
    out = []
    for k in sorted(g):
        ts = g[k]
        toks = [num(t.get("tokens")) for t in ts if num(t.get("tokens")) is not None]
        ctoks = [v for v, _ in (tokens_incl_cache_read(t) for t in ts) if v is not None]
        both = [(num(t["cost_usd"]), num(t["est_min"])) for t in ts
                if num(t.get("cost_usd")) is not None and num(t.get("est_min")) and num(t["est_min"]) > 0]
        est = sum(e for _, e in both)
        out.append({"key": k, "n": len(ts), "insufficient": len(ts) < MIN_N, "avg_tokens": mean(toks),
                    "tokens_n": len(toks), "cost_n": len(both),
                    "avg_tokens_incl_cache_read": mean(ctoks), "tokens_incl_cache_read_n": len(ctoks),
                    "cost_per_est_min": (sum(c for c, _ in both) / est) if est else None})
    return out


SPEEDUP_TOL = 1.1  # allowed slack over max_concurrency (rounding of minutes)


def record_check(run, ts, ids=None):
    """Recorded task lines against what the run should have, in both directions.
    ids: an independent list of task ids (ledger / dispatch plan) -> compared by task_id (basis "ids");
    otherwise the run line's `tasks` count (basis "count", a self-declared number); neither -> basis None and
    every line is `unknown` (it cannot be told whether lines are missing). missing / extra are counts (None when
    unknown); missing_ids / extra_ids are only known on basis "ids"."""
    n = len(ts)
    if ids is not None:
        want = list(dict.fromkeys(ids))
        have = [t["task_id"] for t in ts if isinstance(t.get("task_id"), str) and t["task_id"]]
        hs, ws = set(have), set(want)
        miss, extra = [i for i in want if i not in hs], [i for i in have if i not in ws]
        return {"basis": "ids", "declared": len(want), "recorded": n, "missing": len(miss), "extra": len(extra),
                "unknown": n - len(have), "missing_ids": miss, "extra_ids": extra}
    d = num((run or {}).get("tasks"))
    if d is None:
        return {"basis": None, "declared": None, "recorded": n, "missing": None, "extra": None, "unknown": n,
                "missing_ids": None, "extra_ids": None}
    return {"basis": "count", "declared": d, "recorded": n, "missing": max(0, d - n), "extra": max(0, n - d),
            "unknown": 0, "missing_ids": None, "extra_ids": None}


def record_issue_text(e):
    """'缺 2 条、隔离 1 条' for an efficiency row with record_issues."""
    return "、".join(x for x in ("缺 %s 条" % f(e["missing_records"], "d") if e.get("missing_records") else "",
                                 "多 %s 条" % f(e["extra_records"], "d") if e.get("extra_records") else "",
                                 "隔离 %d 条" % e["quarantined_records"] if e.get("quarantined_records") else "") if x)


def efficiency(rid, r):
    run, ts = r["run"] or {}, r["tasks"]
    wall, crit = num(run.get("wall_min")), num(run.get("critical_path_min"))
    acts = [num(t.get("actual_min")) for t in ts if num(t.get("actual_min")) is not None]
    # Asynchronous external F-channel tasks do not share this run's synchronous wall clock or concurrency slots:
    # exclude them from speedup / speedup_ceiling and time-contradiction checks (still kept in group() / overall ratios).
    sync_acts = [num(t.get("actual_min")) for t in ts if t.get("channel") != "F" and num(t.get("actual_min")) is not None]
    rc = record_check(run, ts)
    quarantined = len(r.get("quarantine") or [])
    conc = num(run.get("max_concurrency"))
    speedup = sum(sync_acts) / wall if sync_acts and wall else None
    speedup_ceiling = sum(sync_acts) / crit if sync_acts and crit else None
    cp_anomaly = bool(speedup is not None and speedup_ceiling is not None and speedup > speedup_ceiling * SPEEDUP_TOL + EPS)
    # Impossible combinations mean actual_min was measured differently (e.g. including review/merge waits)
    problems = []
    if speedup is not None and conc and speedup > conc * SPEEDUP_TOL:
        problems.append("speedup>max_concurrency")
    if wall and any(a > wall for a in sync_acts):
        problems.append("task>wall")
    waits = [t["review_wait_min"] for t in ts if VALID["review_wait_min"](t)]
    return {
        "run_id": rid, "tasks": len(ts),
        # lines the run declared but nobody recorded count as "no actual_min" (they used to be left out,
        # so a run with 2 of 6 lines missing still showed 100%)
        "actual_cov": rate(len(acts), max(len(ts), rc["declared"] or 0)),
        "wait_n": len(waits), "wait_median": med(waits), "wait_max": max(waits) if waits else None,
        "declared_tasks": rc["declared"], "record_basis": rc["basis"],
        "missing_records": rc["missing"], "extra_records": rc["extra"], "unknown_records": rc["unknown"],
        "quarantined_records": quarantined,
        # broken records: the ratios below are computed from what was recorded and must not be used to calibrate
        "record_issues": (["missing_records"] if rc["missing"] else []) + (["extra_records"] if rc["extra"] else [])
                         + (["quarantined_records"] if quarantined else []),
        "wall_over_critical": wall / crit if wall is not None and crit else None,
        "speedup": speedup,
        # best speedup the task graph allowed: total synchronous work / critical path
        "speedup_ceiling": speedup_ceiling,
        "critical_path_anomaly": cp_anomaly,
        "max_concurrency": conc,
        "throttle_events": num(run.get("throttle_events")),
        "inconsistent": problems,
    }


def tier_moves(t):
    """Directions in tier_changes: "up" (to a higher tier), "down", "unknown" (from / to missing or not a tier).
    A change within the same tier (an assist handed back to the host at the same tier) is neither."""
    out = set()
    for c in t.get("tier_changes") if isinstance(t.get("tier_changes"), list) else []:
        a, b = (c.get("from"), c.get("to")) if isinstance(c, dict) else (None, None)
        if a in TIER_ORDER and b in TIER_ORDER:
            d = TIER_ORDER.index(b) - TIER_ORDER.index(a)
            if d:
                out.add("up" if d > 0 else "down")
        else:
            out.add("unknown")
    return out


def adjust(tasks):
    moves = [(t, tier_moves(t)) for t in tasks]
    esc = [t for t, m in moves if "up" in m]
    return {
        "escalated": len(esc),
        "downgraded": sum(1 for _, m in moves if "down" in m),
        "tier_change_unknown": sum(1 for _, m in moves if "unknown" in m),
        "escalated_after_checkpoint_rate": rate(sum(1 for t in esc if cnt(t.get("checkpoints")) > 0), len(esc)),
        "checkpoints": sum(cnt(t.get("checkpoints")) for t in tasks),
        "handoffs": sum(cnt(t.get("handoffs")) for t in tasks),
        "derived_tasks": sum(cnt(t.get("derived_tasks")) for t in tasks),
        "user_manual_adjust": sum(1 for t in tasks if t.get("user_manual_adjust") is True),
    }


def fixed(x):
    v = x.get("fixed_in")
    return isinstance(v, str) and bool(v.strip())


def followups(tasks):
    """v0.3.3 optional field followups: [{desc, fixed_in}]; fixed_in null/empty/missing = still open."""
    items = [(t, x) for t in tasks for x in (t.get("followups") if isinstance(t.get("followups"), list) else [])
             if isinstance(x, dict)]
    open_ = [(t, x) for t, x in items if not fixed(x)]
    return {"total": len(items), "open": len(open_), "fixed": len(items) - len(open_),
            "open_items": [{"run_id": t.get("run_id"), "task_id": t.get("task_id"),
                            "desc": x["desc"] if isinstance(x.get("desc"), str) else None} for t, x in open_]}


def plan_accuracy(tasks):
    """Tasks executed from a /hq-plan backlog carry plan_tier (the planned estimate); tier is what was used."""
    ts = [t for t in tasks if t.get("plan_tier") in TIER_ORDER and t.get("tier") in TIER_ORDER]
    n = len(ts)
    d = [TIER_ORDER.index(t["tier"]) - TIER_ORDER.index(t["plan_tier"]) for t in ts]
    return {
        "n": n, "insufficient": n < MIN_N,
        "cov_tier": cov_frac([t for t in tasks if t.get("plan_tier") in TIER_ORDER], ("tier",)),
        "same_rate": rate(sum(1 for x in d if x == 0), n),
        "under_rate": rate(sum(1 for x in d if x > 0), n),  # plan estimated lower than needed
        "over_rate": rate(sum(1 for x in d if x < 0), n),
        "under_k": sum(1 for x in d if x > 0), "over_k": sum(1 for x in d if x < 0),
        **{k: v for k, v in fp_stats(ts).items() if k != "first_pass_k"},
    }


# ---------- scale-out (v0.11.0): shards, layered verification, group merges ----------
DEFAULT_TARGET_MIN = 40
DEFAULT_OVERHEAD_MIN = 8
DEFAULT_MAX_OVERHEAD_RATIO = 0.3
EPS = 1e-9  # tolerance for "exactly at the threshold" float comparisons


def is_shard(t):
    return isinstance(t.get("shard_group"), str) or num(t.get("units_planned")) is not None


def suggest_shards(units, unit_min, overhead_min, target_min, limit, reserve=0,
                   max_overhead_ratio=DEFAULT_MAX_OVERHEAD_RATIO):
    """Same formula as scale.py shard_plan (tests/test_metrics_scaleout.py checks they agree):
    n = min(limit - reserve, ceil(work / target), units), then fewer shards while the fixed overhead
    exceeds max_overhead_ratio of a shard. None when the inputs can't give a plan."""
    if not units or units <= 0 or unit_min is None or unit_min <= 0 or not target_min or target_min <= 0 or not limit:
        return None
    work = units * unit_min
    by_target = max(1, int(math.ceil(round(work / target_min, 9))))
    usable = max(1, int(limit) - int(reserve))
    n = max(1, min(usable, by_target, int(units)))
    while n > 1 and overhead_min / (work / n + overhead_min) > max_overhead_ratio + EPS:
        n -= 1
    return n


def shard_units(t):
    u = num(t.get("units_actual"))
    return u if u else num(t.get("units_planned"))


def scale_out(rid, r):
    run, ts = r["run"] or {}, r["tasks"]
    sh = [t for t in ts if is_shard(t)]
    merges = r.get("merges") or []
    if not sh and not merges:
        return None
    acts = [num(t.get("actual_min")) for t in sh if num(t.get("actual_min")) is not None]
    longest = max(acts) if acts else None
    med_ = med(acts)
    limit, peak = num(run.get("concurrency_limit")), num(run.get("max_concurrency"))
    errs, unit_actual = [], []
    for t in sh:
        a, u, e = num(t.get("actual_min")), shard_units(t), num(t.get("unit_min_est"))
        if a is None or not u or u <= 0:
            continue
        ua = max(0.0, a - (num(t.get("overhead_min")) or 0)) / u
        unit_actual.append(ua)
        if e and e > 0:
            errs.append(ua / e - 1)
    # full test runs: hq-side (merge records) + worker-side (test_scope == full)
    full, acc, covered = [], 0, []
    for m in merges:
        k = len(m["shards"]) if isinstance(m.get("shards"), list) else cnt(m.get("shards_n"))
        acc += k
        if m.get("full_test") is True:
            full.append(num(m.get("full_test_min")))
            covered.append(acc)
            acc = 0
    worker_full = [t for t in sh if t.get("test_scope") == "full"]
    full_n = len(full) + len(worker_full)
    full_min = [x for x in full if x is not None] + [num(t.get("test_min")) for t in worker_full if num(t.get("test_min")) is not None]
    groups = [len(m["shards"]) if isinstance(m.get("shards"), list) else cnt(m.get("shards_n")) for m in merges]
    units_total = sum(cnt(shard_units(t)) for t in sh)
    target = num(run.get("target_shard_min")) or DEFAULT_TARGET_MIN
    ov = med([num(t.get("overhead_min")) for t in sh if num(t.get("overhead_min")) is not None])
    ov = ov if ov is not None else DEFAULT_OVERHEAD_MIN  # a measured 0 stays 0
    reserve = num(run.get("reserved_slots"))
    reserve = max(0, int(reserve)) if reserve is not None else 0
    mor = num(run.get("max_overhead_ratio"))
    mor = mor if mor is not None and mor >= 0 else DEFAULT_MAX_OVERHEAD_RATIO  # 0 is a valid cap, as in scale.py
    return {
        "run_id": rid, "shards": len(sh),
        "parallel_efficiency": sum(acts) / (len(acts) * longest) if acts and longest else None,
        "straggler_ratio": longest / med_ if longest and med_ else None,
        "concurrency_utilization": peak / limit if peak is not None and limit else None,
        "unit_est_error_median": med([abs(x) for x in errs]), "unit_est_bias_median": med(errs), "unit_est_n": len(errs),
        "resplit": sum(1 for t in sh if t.get("resplit") is True),
        "test_related": sum(1 for t in sh if t.get("test_scope") == "related"),
        "full_tests": full_n, "full_tests_hq": len(full), "full_tests_worker": len(worker_full),
        "full_test_min": sum(full_min) if full_min else None,
        "shards_per_full_test": mean(covered) if covered else None,
        "merge_groups": len(merges), "shards_per_group": mean(groups) if groups else None,
        "verify_runs": sum(cnt(m.get("verify_runs")) for m in merges),
        "concurrency_limit": limit, "reserved_slots": reserve, "max_overhead_ratio": mor,
        "suggest_shards": suggest_shards(units_total, med(unit_actual), ov, target, int(limit), reserve, mor)
                          if units_total and unit_actual and limit and limit >= 1 else None,
    }


def scale_signals(sc, add):
    for x in sc:
        scope = "run %s" % x["run_id"]
        n = x["shards"]
        if n < 2:
            continue
        u = x["concurrency_utilization"]
        if u is not None and u < 0.5 - EPS and x["concurrency_limit"] and x["concurrency_limit"] > n:
            msg = "并发利用率 %.0f%% (<50%%)" % (u * 100)
            if x["suggest_shards"] and x["suggest_shards"] > n:
                msg += "，同类任务下次切成 %d 片（按实测单元耗时和上限 %d 计算）" % (x["suggest_shards"], x["concurrency_limit"])
            add(scope, msg, n)
        if x["straggler_ratio"] is not None and x["straggler_ratio"] > 2 + EPS:
            add(scope, "掉队比 %.2f (>2)：按工作单元清单均匀切，并在巡检时对掉队片再拆" % x["straggler_ratio"], n)
        if x["full_tests"] >= 2 and x["full_tests"] > n * 0.5 + EPS:
            add(scope, "全量测试 %d 次 / %d 片（>0.5 次每片）：子会话只跑关联测试，全量测试改成每 %d 片合入后跑一次"
                % (x["full_tests"], n, max(2, min(n, 4))), n)
        if x["unit_est_error_median"] is not None and x["unit_est_n"] >= 3 and x["unit_est_error_median"] > 0.5 + EPS:
            add(scope, "单元耗时估算误差中位数 %.0f%% (>50%%)：开工前先跑小样本测单元耗时" % (x["unit_est_error_median"] * 100), x["unit_est_n"])


FULL_PASS_FLOOR = 0.8  # "一次通过率 100%" counts as strong only when the interval's lower bound is above this
DOWNGRADE_RATIO = 0.7  # downgrade hint: run-normalized actual/est median of risk=low tasks below this
PESSIMISTIC_RATIO = 0.5  # actual/est median below this: estimates are too long (A-21: only "偏乐观" existed)


def make_add(out):
    """add(scope, msg, n, prop=(k, n, thr, side), deps=[(field, coverage)], conf=None) appends a signal.
    prop adds confidence/ci (Wilson 95% vs thr); deps adds data='sparse' when a needed field covers < 50%,
    and suppressed=True when that field is one of KEY_FIELDS; conf sets `confidence` directly (rule violations)."""
    def add(scope, msg, n, prop=None, deps=(), conf=None):
        sig = {"scope": scope, "message": msg, "n": n}
        if conf:  # a rule violation is a fact, not an estimate: no interval, the caller states the confidence
            sig["confidence"] = conf
        if prop:
            conf, ci = judge(*prop)
            if conf:
                sig.update(confidence=conf, ci=[ci[0], ci[1]], threshold=prop[2])
        low = [(k, v) for k, v in deps if v is not None and v < SPARSE_BELOW]
        if low:
            key = [x for x in low if x[0] in KEY_FIELDS]
            k, v = min(key or low, key=lambda x: x[1])
            sig.update(data="sparse", data_field=k, data_coverage=v)
            if key:  # a key field covers < 50%: the signal is not output (build() moves it to suppressed_signals)
                sig["suppressed"] = True
        out.append(sig)
    return add


def signals(tiers, models, overall_ratio, effs, plan=None, scale=None, cov=None):
    s = []
    add = make_add(s)
    jt = (cov or {}).get("joint", {})
    for label, groups in (("tier", tiers), ("model/effort", models)):
        for g in groups:
            # tier choice is judged on non-review tasks only (nonreview_stats)
            fp, rn, rm = g["nonreview_first_pass_rate"], g["nonreview_first_pass_n"], g["ratio_median"]
            sc = "%s %s" % (label, g["key"])
            d_fp = fp_deps(g)
            d_tm = [("est_min+actual_min", g.get("cov_time"))]
            # denominator = reviewed tasks with a usable attempts count; unreviewed ones and reviewed ones without
            # attempts are not counted as failures
            if rn >= 3 and fp is not None and fp < 0.6:
                unk = g.get("nonreview_attempts_unknown_n") or 0
                add(sc, "非审核任务一次通过率 %.0f%% (<60%%，已审核 %d 条%s)"
                    % (fp * 100, rn, "，另有尝试次数未知 %d 条不计" % unk if unk else ""), rn,
                    prop=(g["nonreview_first_pass_k"], rn, 0.6, "below"), deps=d_fp)
            # 降档（v0.3.3）：只看 risk=low 的任务；actual/est 先除以所在 run 全部任务的中位数做归一化，
            # 避免把“整次运行估时偏保守”读成“档位过高”。1e-9：恰好 0.7 的浮点误差不算触发
            # C3（2026-12-15）：样本是同时有用时、尝试次数、审核结论和验证结果的任务（交集），要求一次通过、
            # 首轮无返工（冷审不到 2 轮）且验证通过，样本量按交集算
            ln, lrm = g.get("low_eligible_n", 0), g.get("low_eligible_norm_ratio_median")
            if ln >= 5 and g.get("low_eligible_ok_k") == ln and lrm is not None and lrm < DOWNGRADE_RATIO - 1e-9:
                add(sc, "risk=low 非审核任务一次通过、首轮无返工、验证通过均为 100%%（%d 条同时有用时、尝试次数、审核和验证结果），"
                    "归一化 actual/est 中位数 %.2f (<0.7)，可能存在降档空间" % (ln, lrm), ln,
                    prop=(ln, ln, FULL_PASS_FLOOR, "above"),
                    deps=d_fp + d_tm + [("review_rounds", g.get("low_eligible_rounds_cov"))])
            if rm is not None and g["ratio_n"] >= 3 and rm > 1.5:
                add(sc, "actual/est 用时比中位数 %.2f (>1.5)，估时偏乐观" % rm, g["ratio_n"], deps=d_tm)
            if rm is not None and g["ratio_n"] >= 3 and rm < PESSIMISTIC_RATIO - 1e-9:
                add(sc, "actual/est 用时比中位数 %.2f (<%.1f)，估时偏保守：预估普遍偏长" % (rm, PESSIMISTIC_RATIO),
                    g["ratio_n"], deps=d_tm)
    if plan and plan["n"] >= 5:
        if plan["under_rate"] is not None and plan["under_rate"] > 0.3:
            add("plan", "%.0f%% 的计划任务实际用了比预估更高的档位 (>30%%)，/hq-plan 打分偏低" % (plan["under_rate"] * 100), plan["n"],
                prop=(plan["under_k"], plan["n"], 0.3, "above"), deps=[("tier", plan.get("cov_tier"))])
        if plan["over_rate"] is not None and plan["over_rate"] > 0.3:
            add("plan", "%.0f%% 的计划任务实际用了比预估更低的档位 (>30%%)，/hq-plan 打分偏高" % (plan["over_rate"] * 100), plan["n"],
                prop=(plan["over_k"], plan["n"], 0.3, "above"), deps=[("tier", plan.get("cov_tier"))])
    om, on = overall_ratio
    if om is not None and on >= 3 and om > 1.5:
        add("overall", "actual/est 用时比中位数 %.2f (>1.5)，估时偏乐观" % om, on,
            deps=[("est_min+actual_min", jt.get("est_min+actual_min"))])
    if om is not None and on >= 3 and om < PESSIMISTIC_RATIO - 1e-9:
        add("overall", "actual/est 用时比中位数 %.2f (<%.1f)，估时偏保守：预估普遍偏长" % (om, PESSIMISTIC_RATIO), on,
            deps=[("est_min+actual_min", jt.get("est_min+actual_min"))])
    bad = set()
    for e in effs:
        if e.get("record_issues"):
            # a fact about the records, not an estimate: stated once per run, and the run's speedup / shard
            # ratios produce no calibration signal until the records are corrected
            bad.add(e["run_id"])
            add("run %s" % e["run_id"], "记录异常（已记录 %d 条%s：%s）：该 run 的加速比、耗时覆盖率、分片比率不用于校准，先改正记录"
                % (e["tasks"], "，应有 %s 条" % f(e["declared_tasks"], "d") if e.get("declared_tasks") is not None else "",
                   record_issue_text(e)), e["tasks"], conf="strong")
            continue
        if e.get("critical_path_anomaly"):
            add("run %s" % e["run_id"],
                "关键路径口径异常（并行加速比 %.2f > 加速比上限 %.2f × 1.1）：critical_path_min 应按同步任务依赖图最长链的"
                "实际活跃耗时计算（勿填 est_min 之和或直接抄 wall_min）"
                % (e["speedup"], e["speedup_ceiling"]), e["tasks"])
        if e["tasks"] < 3:
            continue
        if e["inconsistent"]:
            add("run %s" % e["run_id"], "时间数据矛盾（%s），该 run 的加速比不可信，先核对 actual_min 口径"
                % ", ".join(e["inconsistent"]), e["tasks"])
            continue
        # only flag low speedup when the task graph left room to parallelize
        if (e["speedup"] is not None and e["speedup"] < 1.3
                and e["speedup_ceiling"] is not None and e["speedup_ceiling"] >= 1.3):
            add("run %s" % e["run_id"], "并行加速比 %.2f (<1.3)，而任务图允许的上限为 %.2f"
                % (e["speedup"], e["speedup_ceiling"]), e["tasks"], deps=[("actual_min", e.get("actual_cov"))])
    scale_signals([x for x in scale or [] if x["run_id"] not in bad], add)
    return s


# ---------- v0.11.0: plugin versions, rule flags, verify-level escapes, recommendations ----------
VER_RE = re.compile(r"^\[?v?(\d+)\.(\d+)\.(\d+)", re.I)


def vtuple(v):
    m = VER_RE.match(v.strip()) if isinstance(v, str) else None
    return tuple(int(x) for x in m.groups()) if m else None


def vnorm(v):
    """'v0.11.0' / '0.11.0' / '[0.11.0]' -> '0.11.0'; None when unparseable."""
    t = vtuple(v)
    return ".".join(str(x) for x in t) if t else None


def run_version(r):
    """The plugin version the run was executed under: plugin_version_at_start (v0.3.3) when it parses,
    else plugin_version (older records only have this one, and it meant the version in effect).
    When neither parses, the first non-empty string of the two (e.g. "dev"), else None."""
    run = r["run"] or {}
    vals = [run[k] for k in ("plugin_version_at_start", "plugin_version") if isinstance(run.get(k), str) and run[k].strip()]
    for v in vals:
        if vtuple(v):
            return v
    return vals[0] if vals else None


RUN_ID_TIME_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})(?:[-_T]?(\d{2})(\d{2})(?!\d))?")


def run_time(r):
    """When a run happened: its run line's started_at, else ended_at, else the date (and HHMM) a run id like
    20261203-1520-x starts with. None when there is nothing to go by (A-07: such runs used to sort as the
    oldest, so --last dropped a newest batch that crashed before its run line was written)."""
    run = r["run"] or {}
    for k in ("started_at", "ended_at"):
        d = parse_ts(run.get(k))
        if d:
            return d
    m = RUN_ID_TIME_RE.match(r.get("rid") or "") if isinstance(r.get("rid"), str) else None
    if m:
        try:
            return datetime(*(int(x) for x in m.groups(default="0")), tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def last_runs(runs, n):
    """(runs kept by --last n, untimed run ids). The n latest runs by run_time(); runs without any time cannot be
    placed and are kept as well (listed, never dropped silently)."""
    timed = [k for k in runs if run_time(runs[k]) is not None]
    untimed = [k for k in runs if run_time(runs[k]) is None]
    timed.sort(key=lambda k: run_time(runs[k]))  # stable: equal times keep file order
    keep = (timed[-n:] if n > 0 else []) + untimed
    return {k: runs[k] for k in keep}, untimed


def unversioned(runs):
    return [k for k, r in runs.items() if (r["run"] is not None or r["tasks"]) and vtuple(run_version(r)) is None]


def unplaced_runs(runs, sub, before=None):
    """Runs without a version that may belong to the version range `sub` was cut for: no time at all, or not
    older than the earliest run of the range (and, with `before`, older than the first run at or after it).
    A batch that died before its run line (no version) is usually the newest one: judging the range without it
    would read 达到 on the batches that went well (A-07)."""
    seg = [run_time(r) for r in sub.values() if run_time(r) is not None]
    lo = min(seg) if seg else None
    hi = None
    if before:
        later = [run_time(r) for r in runs.values() if vtuple(run_version(r)) and vtuple(run_version(r)) >= vtuple(before)
                 and run_time(r) is not None]
        hi = min(later) if later else None
    out = []
    for k in unversioned(runs):
        t = run_time(runs[k])
        if t is None or ((lo is None or t >= lo) and (hi is None or t < hi)):
            out.append(k)
    return out


def filter_versions(runs, since=None, before=None):
    """since: keep runs whose version in effect (run_version) >= since; before: < before. Runs without a
    parseable version are dropped when either bound is given (they can't be placed before/after).
    An unparseable bound raises ValueError (callers report it instead of silently ignoring it)."""
    if not since and not before:
        return runs
    lo, hi = vtuple(since) if since else None, vtuple(before) if before else None
    if (since and lo is None) or (before and hi is None):
        raise ValueError("cannot parse version: %s" % (since if since and lo is None else before))
    out = {}
    for k, r in runs.items():
        v = vtuple(run_version(r))
        if v is None or (lo and v < lo) or (hi and v >= hi):
            continue
        out[k] = r
    return out


def first_round_major(ts):
    """(k, n): tasks whose first cold review round found a Critical/High, over the non-review tasks that recorded
    severity_by_round. It measures what was delivered before any fix, so more rounds cannot improve it."""
    first = [(parse_sbr(t.get("severity_by_round")) or [None])[0] for t in ts if not is_review(t)]
    first = [d for d in first if d is not None]
    return sum(1 for d in first if d["C"] + d["H"] > 0), len(first)


def by_version(runs, extra=None, skip=frozenset()):
    """Rows per version in effect, normalized ('v0.11.0' and '0.11.0' are one row); skip: tasks of runs
    with contradictory time data, left out of ratio_median as in by_tier."""
    g = {}
    for rid, r in runs.items():
        v = run_version(r)
        g.setdefault(vnorm(v) or v or "unknown", []).append(r)
    rows = []
    for v in sorted(g, key=lambda x: (vtuple(x) is None, vtuple(x) or (0,), x)):
        rs = g[v]
        ts = [t for r in rs for t in r["tasks"]]
        q = quality(ts, [r["run"] or {} for r in rs], extra)
        rr = [ratio(t) for t in ts if id(t) not in skip and ratio(t) is not None]
        cost = [num(t.get("cost_usd")) for t in ts if num(t.get("cost_usd")) is not None]
        rows.append({"key": v, "runs": len(rs), "n": len(ts), "insufficient": len(ts) < MIN_N,
                     **fp_stats(ts),
                     "rework_rate": q["rework_rate"], "rework_n": q["rework_n"], "review_coverage": q["review_coverage"],
                     "first_round_major_rate": rate(*first_round_major(ts)), "first_round_n": first_round_major(ts)[1],
                     "drift_rate": q["drift_rate"], "verify_rate": q["verify_rate"],
                     "verify_partial": q["verify_partial"],
                     "escaped_per_task": rate(sum(integ(t, extra) + issue(t, "user") for t in ts), len(ts)),
                     "key_coverage": q["key_coverage"],
                     "ratio_median": med(rr), "ratio_n": len(rr), "avg_cost_usd": mean(cost), "cost_n": len(cost)})
    return rows


# rule markers used to live only in notes; structured `flags` (v0.11.0) wins, notes are a fallback for old data.
# ASCII boundaries: "not rate_limited_at_all" or "x:billing:y" is not a marker (CJK neighbours are fine).
NOTE_FLAG_RE = re.compile(r"(?<![A-Za-z0-9_:])(bias:\+1\((?:tier|effort|cost_low)\)|downgrade:user_allowed\(-\d{1,2}\)"
                          r"|rate_limited|assist_unavailable:[A-Za-z0-9_.-]+|assist_auto_models|effort_env:[A-Za-z0-9_-]+"
                          r"|billing:[A-Za-z0-9_-]+|tier:not-applied|model:inherit|model:assumed)(?![A-Za-z0-9_])")
FLAG_RE = re.compile(r"^[A-Za-z0-9_.:()+-]{1,48}$")
# --export-anon keeps only these flags; a prefixed marker whose suffix is not listed becomes "<prefix>:other"
EXPORT_FLAGS = {"bias:+1(tier)", "bias:+1(effort)", "rate_limited", "assist_auto_models", "tier:not-applied",
                "escalation:noop", "escalation:high", "model:inherit", "model:assumed"}
EXPORT_FLAG_SUFFIXES = {
    "billing": {"deepseek", "kimi", "moonshot", "codex", "openai", "anthropic", "claude", "gemini", "other"},
    "effort_env": {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"},
    "assist_unavailable": {"rate_limited", "cli_missing", "cli_unavailable", "no_key", "missing_key", "auth",
                           "quota", "timeout", "network", "same_as_host", "other"},
    "pack_model": {"current", "param", "auto", "other"},  # /hq --pack model source (v0.22.0)
}
DOWNGRADE_RE = re.compile(r"^downgrade:user_allowed\(-\d{1,2}\)$")


def export_flag(x):
    """The exported form of one rule marker, or None to drop it (no free text survives)."""
    if x in EXPORT_FLAGS or DOWNGRADE_RE.match(x):
        return x
    pre, sep, suf = x.partition(":")
    if sep and pre in EXPORT_FLAG_SUFFIXES:
        return "%s:%s" % (pre, suf if suf in EXPORT_FLAG_SUFFIXES[pre] else "other")
    return None


def task_flags(t):
    fl = [x for x in t.get("flags") if isinstance(x, str) and FLAG_RE.match(x)] if isinstance(t.get("flags"), list) else []
    if isinstance(t.get("notes"), str):
        fl += NOTE_FLAG_RE.findall(t["notes"])
    out = []
    for x in fl:
        x = "bias:+1(tier)" if x == "bias:+1(cost_low)" else x  # old spelling
        if x not in out:
            out.append(x)
    return out


# Rule-adjustment or anomaly markers excluded from the "(无标记)" baseline row.
# Pure environment meta-tags (billing:*, model:inherit, effort_env:*, pack_model:*, etc.) stay in the baseline.
RULE_FLAG_PREFIXES = ("bias:", "downgrade:", "assist_unavailable:")
RULE_FLAGS = frozenset({"rate_limited", "escalation:noop", "escalation:high"})


def is_rule_flag(x):
    return x in RULE_FLAGS or x.startswith(RULE_FLAG_PREFIXES)


def by_flag(tasks):
    g, plain = {}, []
    for t in tasks:
        fl = task_flags(t)
        for x in fl:
            g.setdefault(x, []).append(t)
        if not any(is_rule_flag(x) for x in fl):
            plain.append(t)
    if not g:
        return []
    g["(无标记)"] = plain  # baseline to compare flagged tasks against
    rows = []
    for k in sorted(g, key=lambda x: (x == "(无标记)", x)):
        ts = g[k]
        n = len(ts)
        cost = [num(t.get("cost_usd")) for t in ts if num(t.get("cost_usd")) is not None]
        rw, rwn = rework_stats(ts)
        rows.append({"key": k, "n": n, "insufficient": n < MIN_N, **fp_stats(ts), **nonreview_stats(ts),
                     "cov_first_pass": cov_frac(ts, ("attempts", "review_outcome")),
                     "cov_review": cov_frac(ts, ("review_outcome",)),
                     "key_coverage": key_coverage(ts),
                     "rework_rate": rw, "rework_n": rwn, "review_coverage": rate(rwn, n),
                     "escalation_rate": rate(sum(1 for t in ts if "up" in tier_moves(t)), n),
                     "downgrade_rate": rate(sum(1 for t in ts if "down" in tier_moves(t)), n),
                     "avg_cost_usd": mean(cost)})
    return rows


def by_verify_level(tasks, extra=None):
    """Problems that got past a verification level: found at integration or by the user
    (integration includes issues review tasks attributed to the task via found_issues).
    escaped_major: tasks with a major found after review (escaped_major()); escaped_major_unknown: tasks whose
    record cannot tell where their major was found (problems both in review and later, no severity_by_stage)."""
    g = {}
    for t in tasks:
        g.setdefault(t["verify_level"] if isinstance(t.get("verify_level"), str) else "unknown", []).append(t)
    rows = []
    for k in sorted(g):
        ts = g[k]
        n = len(ts)
        esc_ = [escaped_major(t, extra) for t in ts]
        rw, rwn = rework_stats(ts)
        rows.append({"key": k, "n": n, "insufficient": n < MIN_N,
                     "verify_rate": rate(sum(1 for t in ts if t.get("verify_evidence") and t.get("verify_pass") is True), n),
                     "cov_issues": cov_frac(ts, ("issues",)),
                     "key_coverage": key_coverage(ts),
                     "verify_partial": sum(1 for t in ts if t.get("verify_pass") == "partial"),
                     "escaped_integration": rate(sum(integ(t, extra) for t in ts), n),
                     "escaped_user": rate(sum(issue(t, "user") for t in ts), n),
                     "escaped_per_task": rate(sum(integ(t, extra) + issue(t, "user") for t in ts), n),
                     "escaped_major": sum(1 for x in esc_ if x is True),
                     "escaped_major_unknown": sum(1 for x in esc_ if x is None),
                     "rework_rate": rw, "rework_n": rwn, "review_coverage": rate(rwn, n)})
    return rows


def recommendations(runs):
    """Standing mode: was the next batch taken from the previous batch's recommendations?
    Consecutive batches of one standing session = same project, standing_seq k then k+1, ordered by
    (project, started_at, standing_seq): equal or missing started_at falls back to seq order, so file order
    doesn't matter."""
    rs = []
    for rid, r in runs.items():
        run = r["run"] or {}
        if num(run.get("standing_seq")) is None:
            continue
        rs.append((run_project(r) or "", parse_ts(run.get("started_at")) or datetime.min.replace(tzinfo=timezone.utc),
                   run["standing_seq"], run))
    rs.sort(key=lambda x: (x[0], x[1], x[2]))
    offered = accepted = done_claims = 0
    for a, b in zip(rs, rs[1:]):
        if a[0] != b[0] or b[2] != a[2] + 1:
            continue
        if cnt(a[3].get("recommended_next")) > 0:
            offered += 1
            if b[3].get("from_recommendation") is True:
                accepted += 1
    for x in rs:
        if num(x[3].get("recommended_next")) == 0:  # False is not a completion claim
            done_claims += 1
    return {"standing_runs": len(rs), "offered": offered, "accepted": accepted,
            "acceptance_rate": rate(accepted, offered), "completion_claims": done_claims,
            "recommended_total": sum(cnt(x[3].get("recommended_next")) for x in rs)}


def nr_val(g, k, default=None):
    """The non-review value of field k in a group row; a row built without nonreview_* falls back to the plain field."""
    return g.get("nonreview_" + k, g.get(k, default))


def fp_deps(g):
    """What a signal on the non-review first-pass rate depends on, over the same non-review tasks."""
    return [("review_outcome", nr_val(g, "cov_review")), ("attempts+review_outcome", nr_val(g, "cov_first_pass"))]


def extra_signals(add, flags, levels, rec, tasks=None):
    for g in flags:
        if g["key"].startswith("bias:+1"):
            if tasks is not None:
                eff = [t for t in tasks if g["key"] in task_flags(t) and "model:inherit" not in task_flags(t)]
                erw, _ = rework_stats(eff)
                eg = dict(nonreview_stats(eff), rework_rate=erw)
            else:
                eg = g
            rn = nr_val(eg, "first_pass_n", eg.get("n", 0))
            if rn >= 5 and nr_val(eg, "first_pass_rate") == 1 and (eg["rework_rate"] or 0) == 0:
                add("flag %s" % g["key"], "规则 9 上调的任务一次通过率 100%（只算非审核任务）、返工 0：可以小范围实验不上调", rn,
                    prop=(nr_val(eg, "first_pass_k"), rn, FULL_PASS_FLOOR, "above"), deps=fp_deps(eg))
            continue
        rn, fp = nr_val(g, "first_pass_n", g["n"]), nr_val(g, "first_pass_rate")
        if rn >= 3 and g["key"].startswith("downgrade:") and fp is not None and fp < 0.6:
            add("flag %s" % g["key"], "规则 11 授权降档的任务一次通过率 %.0f%% (<60%%，只算非审核任务)：降档代价偏高" % (fp * 100), rn,
                prop=(nr_val(g, "first_pass_k"), rn, 0.6, "below"), deps=fp_deps(g))
    for g in levels:
        d_is = [("issues", g.get("cov_issues"))]
        if g["n"] >= 5 and g["escaped_per_task"] is not None and g["escaped_per_task"] > 0.3:
            add("verify %s" % g["key"], "%.2f 个问题/任务漏到合并或用户环节 (>0.3)：考虑加严这一级的子会话验证" % g["escaped_per_task"], g["n"], deps=d_is)
        if g["escaped_major"]:
            add("verify %s" % g["key"], "%d 个 major 问题漏过了这一级的验证" % g["escaped_major"], g["n"], deps=d_is)
        if g.get("escaped_major_unknown"):
            add("verify %s" % g["key"], "%d 个任务整体最高是 major，但审核和之后都发现了问题（或没记各环节计数），又没记 "
                "issues.severity_by_stage，看不出 major 是在审核里拦住的还是漏到了合并/用户：按发现环节补记严重度"
                % g["escaped_major_unknown"], g["n"],
                deps=d_is)
    if rec["offered"] >= 5 and rec["acceptance_rate"] is not None and rec["acceptance_rate"] < 0.3:
        add("standing", "推荐被采纳 %.0f%% (<30%%)：推荐的来源或排序不贴合用户" % (rec["acceptance_rate"] * 100), rec["offered"],
            prop=(rec["accepted"], rec["offered"], 0.3, "below"))


# ---------- structured acceptance criteria in CHANGELOG (`- **验收判定**：` lines) ----------
# EPS tolerance: sum/mean/median are not exact, a value that equals the threshold on paper must compare equal
OPS = {"<=": lambda a, b: a <= b + EPS, ">=": lambda a, b: a >= b - EPS, "<": lambda a, b: a < b - EPS,
       ">": lambda a, b: a > b + EPS, "==": lambda a, b: abs(a - b) <= EPS, "!=": lambda a, b: abs(a - b) > EPS}
EXPR_RE = re.compile(r"^\s*(?P<path>\S+)\s*(?P<op><=|>=|==|!=|<|>)\s*(?P<val>-?\d+(?:\.\d+)?)"
                     r"(?P<opts>(?:\s+(?:n>=\d+|since=\S+|before=\S+))*)\s*$")
AGG = {"median": med, "mean": mean, "max": lambda xs: max(xs) if xs else None,
       "min": lambda xs: min(xs) if xs else None, "sum": lambda xs: sum(xs) if xs else None}
SEG_RE = re.compile(r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*)(?:\[(?P<sel>[^\]]+)\])?$")
# sample size of a selected value: the count that value was computed from, else the row's own size
N_FIELD = {"missing_task_records": "checked_task_records", "extra_task_records": "checked_task_records",
           "critical_path_anomalies": "runs",
           "ratio_median": "ratio_n", "avg_cost_usd": "cost_n", "avg_tokens": "tokens_n", "cost_per_est_min": "cost_n",
           "low_norm_ratio_median": "low_norm_ratio_n", "low_first_pass_rate": "low_first_pass_n",
           "low_eligible_norm_ratio_median": "low_eligible_n",
           # first-pass rates are over reviewed tasks with a usable attempts count; rework over reviewed tasks
           "nonreview_first_pass_rate": "nonreview_first_pass_n",
           "first_pass_rate": "first_pass_n", "first_round_clean_rate": "first_pass_n", "rework_rate": "rework_n",
           "first_round_major_rate": "first_round_n",
           "avg_tokens_incl_cache_read": "tokens_incl_cache_read_n",
           "rate": "tasks", "review_rounds_coverage": "review_rounds_base_n",
           "unit_est_error_median": "unit_est_n", "unit_est_bias_median": "unit_est_n",
           "wait_median": "wait_n", "wait_max": "wait_n", "acceptance_rate": "offered"}
N_KEYS = ("n", "tasks", "shards", "offered")
# a rate read by a 验收判定 -> the key field it is computed from. A missing field counts as "no problem", so
# when that field covers < 50% of the object the rate was read from (its key_coverage, the same rule that makes
# the md tables write 数据不足) the criterion cannot be judged 达到.
EXPR_DEPS = {"verify_rate": "verify_evidence", "rework_rate": "review_outcome", "major_issues": "issues",
             "avg_issues_review": "issues", "avg_issues_integration": "issues", "avg_issues_user": "issues",
             "escaped_integration": "issues", "escaped_user": "issues", "escaped_per_task": "issues",
             "escaped_major": "issues", "drift_rate": "drift"}
BLOCK_LIST_MAX = 5  # runs spelled out in a criterion's note


def _walk(node, segs):
    """Returns (values, n, parents). A [*] segment fans out; [key=val] picks the element whose key (or run_id)
    matches; parents are the objects the values were read from."""
    cur = [(node, None)]
    leaf = None
    for seg in segs:
        m = SEG_RE.match(seg)
        if not m:
            raise ValueError("bad path segment: %s" % seg)
        leaf = m.group("name")
        nxt = []
        for x, _ in cur:
            if not isinstance(x, dict) or m.group("name") not in x:
                continue
            v = x[m.group("name")]
            sel = m.group("sel")
            if sel is None:
                nxt.append((v, x))
            elif sel == "*" and isinstance(v, list):
                nxt += [(e, e) for e in v]
            elif isinstance(v, list):
                k, _, want = sel.partition("=")
                nxt += [(e, e) for e in v if isinstance(e, dict) and str(e.get(k)) == want]
        cur = nxt
    vals = [num(v) for v, _ in cur if num(v) is not None]
    parents = [p for _, p in cur if isinstance(p, dict)]
    n = None
    if len(cur) == 1 and parents:
        p = parents[0]
        keys = ((N_FIELD[leaf],) if leaf in N_FIELD else ()) + N_KEYS
        n = next((p[k] for k in keys if num(p.get(k)) is not None), None)
    return vals, n, parents


def _template_runs():
    """Made-up records that fill every section of the report, so a 验收判定 path can be checked for misspelled
    fields even when the real data leaves that section empty. Never shown or counted."""
    score = {d: 1 for d in SCORE_DIMS}
    base = {"type": "task", "run_id": "tpl", "kind": "code", "risk": "low", "tier": "T2", "plan_tier": "T2",
            "host": "claude-code", "channel": "B", "model": "sonnet", "effort": "medium", "est_min": 10, "actual_min": 8,
            "tokens": 10, "cost_usd": 0.1, "tokens_incl_cache_read": 100, "attempts": 1, "handoffs": 1,
            "derived_tasks": 0, "checkpoints": 1, "user_corrections": 0, "user_manual_adjust": False,
            "scope_violation": False, "drift": False, "verify_level": "code", "verify_evidence": "ok",
            "verify_pass": True, "review_outcome": "pass", "review_rounds": 3, "severity_by_round": "M1>M1>M1",
            "review_wait_min": 5, "tier_score": 5, "score": score, "flags": ["rate_limited"], "assist": "codex",
            "independent_review": {"ran": True, "trigger": "high", "findings": 1, "major": 0},
            "issues": {"review": 1, "integration": 0, "user": 0, "severity_max": "minor"},
            "tier_changes": [{"from": "T1", "to": "T2", "reason": "x"}], "followups": [{"desc": "x", "fixed_in": None}],
            "shard_group": "g", "units_planned": 2, "units_actual": 2, "unit_min_est": 3, "overhead_min": 1,
            "test_scope": "full", "test_min": 2, "resplit": False}
    tasks = [dict(base, task_id="a"), dict(base, task_id="b", kind="review", verify_pass="partial",
                                            found_issues=[{"severity": "major", "origin_task_id": "a"},
                                                          {"severity": "minor", "origin_task_id": None}])]
    run = {"type": "run", "run_id": "tpl", "project": "p", "tasks": 2, "wall_min": 10, "critical_path_min": 8,
           "max_concurrency": 2, "concurrency_limit": 4, "throttle_events": 0, "autonomy_stops": 0, "decisions": 1,
           "integration_pass": True, "standing_seq": 1, "recommended_next": 1, "started_at": "2026-01-01T00:00:00Z",
           "ended_at": "2026-01-01T00:10:00Z", "plugin_version_at_start": "0.1.0", "plugin_version": "0.1.0",
           "capability_gaps": [{"kind": "network", "task_id": "a", "remedy": "degrade", "resolved_by": "degraded",
                                "degraded": True, "user_accepted": False}]}
    run2 = dict(run, run_id="tpl2", standing_seq=2, from_recommendation=True, started_at="2026-01-02T00:00:00Z",
                ended_at="2026-01-02T00:10:00Z")
    merge = {"type": "merge", "run_id": "tpl", "group_seq": 1, "shards": ["a"], "verify_runs": 1, "full_test": True,
             "full_test_min": 2}
    return {"tpl": {"run": run, "tasks": tasks, "merges": [merge], "rid": "tpl", "quarantine": []},
            "tpl2": {"run": run2, "tasks": [dict(t, run_id="tpl2") for t in tasks], "merges": [], "rid": "tpl2",
                     "quarantine": []}}


_TEMPLATE = []


def report_template():
    if not _TEMPLATE:
        _TEMPLATE.append(build(_template_runs(), 0))
    return _TEMPLATE[0]


def path_problem(segs):
    """Why a 验收判定 path cannot name a number in any report: a field that does not exist (misspelled), a
    selector key the rows do not have, or a leaf that is not a number. Checked against the template report (every
    section filled), because the real one leaves sections empty when there is no data: a path that names nothing
    there is a typo, not a small sample (A-19). None when the path is fine or cannot be checked (a list that is
    empty even in the template)."""
    cur, done = [report_template()], []
    for seg in segs:
        m = SEG_RE.match(seg)
        name, sel = m.group("name"), m.group("sel")
        done.append(seg)
        ds = [x for x in cur if isinstance(x, dict)]
        if not ds:
            return None  # nothing to look into
        if not any(name in x for x in ds):
            return "未知字段 %s（%s 下没有这个字段）" % (name, ".".join(done[:-1]) or "报告顶层")
        vals = [x[name] for x in ds if name in x]
        if sel is None:
            cur = vals
            continue
        lists = [v for v in vals if isinstance(v, list)]
        if not lists:
            return "%s 不是列表，不能用 [%s] 选取" % (name, sel)
        items = [e for v in lists for e in v]
        if sel != "*":
            k = sel.partition("=")[0]
            es = [e for e in items if isinstance(e, dict)]
            if es and not any(k in e for e in es):
                return "选择器 [%s] 的键 %s 不存在（%s 的行里没有这个字段）" % (sel, k, name)
        cur = items
    leaf = [v for v in cur if v is not None]
    if leaf and not any(num(v) is not None for v in leaf):
        return "%s 不是数值" % ".".join(segs)
    return None


def split_path(path):
    """Split on dots outside [...] so selectors like by_version[key=0.11.0] stay whole."""
    segs, cur, depth = [], "", 0
    for ch in path:
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "." and depth == 0:
            segs.append(cur)
            cur = ""
        else:
            cur += ch
    return segs + [cur]


def eval_expr(expr, rep):
    m = EXPR_RE.match(expr)
    if not m:
        return {"expr": expr, "verdict": "无法解析"}
    path, op, want = m.group("path"), m.group("op"), float(m.group("val"))
    agg = None
    am = re.match(r"^(\w+)\((.+)\)$", path)
    if am and am.group(1) in AGG:
        agg, path = am.group(1), am.group(2)
    segs = split_path(path)
    try:
        vals, n, parents = _walk(rep, segs)
    except ValueError as e:
        return {"expr": expr, "verdict": "无法解析", "error": str(e)}
    if agg:
        value, n = AGG[agg](vals), len(vals)
    else:
        value = vals[0] if len(vals) == 1 else None
        if n is None:  # the value's object has no size of its own: fall back to the task count
            n = num((rep.get("overview") or {}).get("tasks"))
    need = re.search(r"n>=(\d+)", m.group("opts"))
    need = int(need.group(1)) if need else MIN_N
    res = {"expr": expr, "value": value, "n": n, "need_n": need}
    if not vals:
        err = path_problem(segs)
        if err:
            return dict(res, verdict="无法解析", error=err)
        sels = [x for x in segs if SEG_RE.match(x).group("sel") not in (None, "*")]
        base = N_FIELD.get(SEG_RE.match(segs[-1]).group("name"))
        if sels and not parents:
            res["note"] = "数据里选不到 %s 的行" % "、".join("[%s]" % SEG_RE.match(x).group("sel") for x in sels)
        elif base and any(num(p.get(base)) == 0 for p in parents):
            res["note"] = "数据不足：%s=0，没有能算这个值的任务" % base
    if value is None or n is None or n < need:
        return dict(res, verdict="样本不足")
    if not OPS[op](value, want):
        return dict(res, verdict="未达到")
    # 达到 needs evidence that can carry it; 未达到 above is never softened
    notes = []
    dep = EXPR_DEPS.get(SEG_RE.match(segs[-1]).group("name"))
    low = [p["key_coverage"][dep] for p in parents if dep and isinstance(p.get("key_coverage"), dict)
           and num(p["key_coverage"].get(dep)) is not None and p["key_coverage"][dep] < SPARSE_BELOW]
    if low:
        res.update(data="sparse", data_field=dep, data_coverage=min(low))
        notes.append("数据不足：%s 覆盖 %.0f%%（< 50%%），没记录的任务被当成没有问题" % (dep, min(low) * 100))
    leaf = SEG_RE.match(segs[-1]).group("name")
    if leaf == "escaped_major":  # C5: a major the record cannot place may be an escape
        unk = sum(cnt(p.get("escaped_major_unknown")) for p in parents)
        if unk:
            res["escaped_major_unknown"] = unk
            notes.append("%d 个任务整体最高是 major，没记 issues.severity_by_stage，审核和之后都发现了问题"
                         "（或没记各环节计数），看不出 major 是否漏网" % unk)
    if leaf in ("escaped_major", "major_issues"):
        um = cnt(((rep.get("quality") or {}).get("overall") or {}).get("unattributed_major"))
        if um:
            res["unattributed_major"] = um
            notes.append("%d 个 major 问题归不到来源任务（origin_task_id 缺失、不在本 run 或指向审核任务自己），"
                         "没有计进任何任务，可能就是漏网的" % um)
    bad = [e for e in rep.get("efficiency") or [] if isinstance(e, dict) and e.get("record_issues")]
    if bad:
        res["record_issues"] = [e["run_id"] for e in bad]
        listed = "；".join("%s %s" % (e["run_id"], record_issue_text(e)) for e in bad[:BLOCK_LIST_MAX])
        notes.append("记录异常：%s%s，改正记录前不判“达到”" % (listed, " 等共 %d 个 run" % len(bad) if len(bad) > BLOCK_LIST_MAX else ""))
    if notes:
        return dict(res, verdict="样本不足", note="；".join(notes))
    return dict(res, verdict="达到")


STATUS_RE = re.compile(r"^(待验证|已验证|已撤回)(?:$|[（(\s，；,;:：])")
# E1 (wave 3): how an entry is verified. 回归 = fixed regression tests cover every condition and ran green: closed
# on merge; 指标 = waits for run data; 观察 = can only be observed: past its due point it is parked as
# 待验证（未观测、暂缓）, never 已验证 (no incident is no proof, 裁决 5)
METHODS = ("回归", "指标", "观察")
PARKED = "未观测、暂缓"
# a 验收指标 condition that waits for later data or observation: tests alone cannot close it
WAIT_RE = re.compile(r"之后的复盘|复盘里|复盘时|观察|不再出现|有样本后|有记录后|等数据|样本够")
TEST_REF_RE = re.compile(r"tests/[\w./-]+")
DUE_RE = re.compile(r"到期[:：\s]*(\d{4}-\d{2}-\d{2}|v?\d+\.\d+\.\d+)")
OP_CHARS = re.compile(r"<|>|==|!=")
FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")


def judge_exprs(text):
    """Backtick fragments of a 验收判定 text that are meant as expressions. A "不适用…" text has none;
    otherwise fragments that parse or contain a comparison are kept (a mention like `scale.py shards`
    is not); when no fragment qualifies they are all kept, so they come out as 无法解析."""
    if re.sub(r"^[\s:：*]+", "", text).startswith("不适用"):
        return []
    frags = re.findall(r"`([^`]+)`", text)
    keep = [x for x in frags if EXPR_RE.match(x) or OP_CHARS.search(x)]
    return keep or frags


def parse_changelog(text):
    """Entries under `### ` headings with their version (`## vX.Y.Z` or `## [X.Y.Z]`; None under 未发布 or an
    unparseable heading), status and 验收判定 expressions (a 验收判定 may continue on following lines up to
    the next `- **`, heading or blank line). Lines inside ``` / ~~~ fences are ignored."""
    entries, ver, cur, fence, judge, crit = [], None, None, None, None, None

    def flush(cur, judge):
        if cur is not None and judge is not None:
            cur["exprs"] += judge_exprs(judge)

    def flush_crit(cur, crit):
        if cur is not None and crit is not None:
            cur["manual"] += manual_conditions(crit)
            cur["crit_text"] += " ".join(crit)

    for line in text.splitlines():
        fm = FENCE_RE.match(line)
        if fm:
            mark = fm.group(1)[0]
            fence = None if fence == mark else (fence or mark)
            continue
        if fence:
            continue
        if line.startswith("## ") or line.startswith("### ") or line.startswith("- **") or not line.strip():
            flush(cur, judge)
            flush_crit(cur, crit)
            judge = crit = None
        if line.startswith("## "):
            m = VER_RE.match(line[3:].strip())
            ver = ".".join(m.groups()) if m else None
            ver = vnorm(ver) if ver else None
            cur = None
        elif line.startswith("### "):
            cur = {"title": line[4:].strip(), "version": ver, "status": None, "exprs": [], "manual": [],
                   "method": None, "crit_text": "", "parked": False}
            entries.append(cur)
        elif cur is not None:
            st = re.match(r"^- \*\*状态\*\*[:：]\s*(.*)$", line)
            if st:
                v = st.group(1).replace("*", "").strip()
                sm = STATUS_RE.match(v)
                cur["status"] = sm.group(1) if sm else (v.split()[0] if v.split() else None)
                cur["parked"] = PARKED in v
            vm = re.match(r"^- \*\*验证方式\*\*[:：]?\s*(.*)$", line)
            if vm:
                cur["method"] = vm.group(1).replace("**", "").strip()
            jm = re.match(r"^- \*\*验收判定\*\*(.*)$", line)
            cm = re.match(r"^- \*\*验收指标\*\*[:：]?(.*)$", line)
            if jm:
                judge = jm.group(1)
            elif cm:
                crit = [cm.group(1)]
            elif judge is not None:  # continuation line of a multi-line 验收判定
                judge += " " + line
            elif crit is not None:  # a sub-bullet starts a new condition, other lines continue the last one
                if re.match(r"^\s+[-*]\s", line):
                    crit.append(re.sub(r"^\s+[-*]\s+", "", line))
                else:
                    crit[-1] += " " + line.strip()
    flush(cur, judge)
    flush_crit(cur, crit)
    return entries


# a 验收指标 condition that says it needs a person: the machine verdict cannot close it (CX-D9)
MANUAL_RE = re.compile(r"人工|无法机器判定|不能机器判定|机器判不了|机器无法判定|手工核对|手动核对")


def manual_conditions(parts):
    """The conditions of a 验收指标 text (its first line and each sub-bullet) that call for a manual check."""
    return [re.sub(r"\s+", " ", x).strip() for x in parts if x.strip() and MANUAL_RE.search(x)]


def rework_k(runs, rounds=True):
    """(reworked, reviewed, all tasks) over the runs' non-review tasks: the guard's rate is over reviewed tasks
    (rework_base). Review tasks are left out as in nonreview_stats: they are hardly ever reworked, so a change in
    their share alone moved the rate."""
    ts = [t for r in runs.values() for t in r["tasks"] if not is_review(t)]
    base = [t for t in ts if rework_base(t, rounds)]
    return sum(1 for t in base if is_rework(t, rounds)), len(base), len(ts)


GUARD_ALPHA = 0.1  # one-sided Fisher exact p below this: the rise of the rework rate is taken as shown


def fisher_greater(k1, n1, k2, n2):
    """One-sided Fisher exact p that the second group's rate is not higher than the first's: P(X >= k2) for the
    reworked count of group 2 given the margins (hypergeometric)."""
    n, k = n1 + n2, k1 + k2
    den = math.comb(n, n2)
    return sum(math.comb(k, x) * math.comb(n - k, n2 - x) for x in range(k2, min(k, n2) + 1)) / den


def has_rounds(runs):
    """Whether at least half of the non-review tasks recorded review_rounds. "Any of them did" let a side with one
    recorded task stand against a side with all of them, so better recording read as more rework."""
    ts = [t for r in runs.values() for t in r["tasks"] if not is_review(t)]
    return bool(ts) and sum(1 for t in ts if rounds_of(t) is not None) >= SPARSE_BELOW * len(ts)


def task_host(r, t):
    """The task's host, else its run line's; None when neither names one."""
    h = t.get("host") or (r["run"] or {}).get("host")
    return h if isinstance(h, str) and h.strip() else None


def hosts_of(runs):
    """Hosts of the runs' non-review tasks (the run line's host when the task has none)."""
    return {task_host(r, t) for r in runs.values() for t in r["tasks"] if not is_review(t)} - {None}


def on_hosts(runs, hosts):
    """The runs with only the tasks that ran on one of `hosts`."""
    return {k: dict(r, tasks=[t for t in r["tasks"] if task_host(r, t) in hosts]) for k, r in runs.items()}


def quality_guard(runs, since, before):
    """Rework rate of runs in [since, before) vs runs < since, over reviewed non-review tasks on both sides (rework_base: an
    unreviewed task says nothing about rework, and counting it as "no rework" made more reviewing look like worse
    quality, A-03). None unless both sides have >= 5 reviewed tasks and the rate rose by MORE than 5 percentage
    points (exactly +5pp does not fire; compared in integers). Otherwise {"text", "strong", "p", ...}: strong when
    the one-sided Fisher exact p < GUARD_ALPHA (the rise is unlikely to be chance); a weaker rise (1 rework in 5
    against 0 in 5, AG-08) only keeps the entry from 达到.
    Hosts rework at different rates, so when both sides name their hosts only tasks of the hosts they share are
    compared. With fewer than 5 of those on a side all tasks are compared, never strong: a person has to look.
    review_rounds >= 2 counts as rework only when both sides recorded review_rounds for half of their tasks: a side
    without the field would otherwise look better only because its multi-round fixes were not recorded."""
    pre, post = filter_versions(runs, None, since), filter_versions(runs, since, before)
    ha, hb = hosts_of(pre), hosts_of(post)
    note, cross = "", False
    if ha and hb and ha != hb:
        names = lambda hs: "、".join(sorted(hs))
        a, b = on_hosts(pre, ha & hb), on_hosts(post, ha & hb)
        if min(rework_k(a)[1], rework_k(b)[1]) >= 5:
            pre, post, note = a, b, "；只比共同宿主 %s" % names(ha & hb)
        else:
            cross, note = True, "；宿主 %s → %s，跨宿主基线不可直接对比，请人工核对" % (names(ha), names(hb))
    both = has_rounds(pre) and has_rounds(post)
    pk, pn, pall = rework_k(pre, both)
    qk, qn, qall = rework_k(post, both)
    if pn >= 5 and qn >= 5 and (qk * pn - pk * qn) * 100 > 5 * pn * qn:
        p = fisher_greater(pk, pn, qk, qn)
        return {"text": "返工率 %.0f%% → %.0f%%（已审 %d/%d → %d/%d，单侧 Fisher p=%.2f%s）"
                        % (pk / pn * 100, qk / qn * 100, pn, pall, qn, qall, p, note),
                "strong": p < GUARD_ALPHA and not cross, "p": p, "before": [pk, pn, pall], "after": [qk, qn, qall]}
    return None


def window_changes(entries, since, before):
    """How many changes of the CHANGELOG are in effect only from this window on: released in [since, before), not
    withdrawn. An unreleased entry counts by the since= of its criteria."""
    lo, hi, n = vtuple(since), vtuple(before) if before else None, 0
    for e in entries:
        m = next((x for x in (re.search(r"since=(\S+)", x) for x in e["exprs"]) if x), None)
        v = vtuple(e["version"] or (m.group(1) if m else None))
        n += e["status"] != "已撤回" and v is not None and v >= lo and (hi is None or v < hi)
    return n


def method_of(text):
    """The declared 验证方式 (回归 / 指标 / 观察), 未知 for another word, None when the entry has no such line."""
    if text is None:
        return None
    t = re.sub(r"^[\s:：*`]+", "", text)
    return next((m for m in METHODS if t.startswith(m)), "未知")


def due_passed(due, released, today=None):
    """Whether an 观察 entry's due point has passed: a date is compared with today, a version with the newest
    released version of the CHANGELOG (released >= due)."""
    if re.match(r"^\d{4}-\d{2}-\d{2}$", due):
        return due <= (today or datetime.now().date().isoformat())
    v = vtuple(due)
    return released is not None and v is not None and released >= v


def by_method(e, machine, manual, released):
    """(verdict, note, due) of an entry by its 验证方式; machine is the expressions' verdict (None without any).
    A failing machine verdict is never softened."""
    method, text, notes = method_of(e["method"]), e["method"] or "", []
    if method is None:  # an old entry without 验证方式: judged as before
        return ("待人工核对" if machine == "达到" and manual else machine), None, None
    if method == "回归":
        if not (TEST_REF_RE.search(text) and "通过" in text):
            notes.append("验证方式写回归，但没写是哪些回归测试（tests/…）和实跑通过的结果：补上才能合入即结案")
        waits = [x for x in re.split(r"[；;]", e["crit_text"]) if WAIT_RE.search(x)]
        if machine is not None:
            notes.append("验证方式写回归，但还有验收判定表达式（要等运行数据）：按表达式判定，不能合入即结案")
        if manual:
            notes.append("验证方式写回归，但验收指标里有要人工核对的条件，回归测试覆盖不了")
        if waits:
            notes.append("验证方式写回归，但验收指标里有要等数据或观察的条件：%s" % "；".join(x.strip() for x in waits))
        if not notes:
            return "可结案", None, None
        if machine is not None:
            return ("待人工核对" if machine == "达到" else machine), "；".join(notes), None
        return "待人工核对", "；".join(notes), None
    if method == "指标":
        if machine is None:
            return "人工判定", "没有验收判定表达式：用 --since-version / --before-version 出改动前后的报告人工对比", None
        return ("待人工核对" if machine == "达到" and manual else machine), None, None
    if method == "观察":
        if machine == "未达到":
            return "未达到", None, None
        m = DUE_RE.search(text)
        if not m:
            return "观察中", "观察类没写到期（到期 <日期或版本>）：补上，到期仍没观察到才能暂缓", None
        due = m.group(1)
        if e.get("parked") or due_passed(due, released):
            return PARKED, "到期 %s，仍没观察到：标“%s”，不算已验证" % (due, PARKED), due
        return "观察中", None, due
    return "待人工核对", "验证方式“%s”不认识：只认回归、指标、观察" % text, None


PROPOSED = {"可结案": "已验证", "达到": "已验证", "未达到": "已撤回", PARKED: "待验证（%s）" % PARKED}


def check_changelog(path, runs, corrupt, stats=None):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as e:
        sys.exit("metrics.py: cannot read %s: %s" % (path, e))
    entries = parse_changelog(text)
    released = max((vtuple(m.group(1)) for m in re.finditer(r"^## \[?v?(\d+\.\d+\.\d+)", text, re.M)),
                   default=None)
    out, unmarked = [], 0
    for e in entries:
        if e["status"] != "待验证":
            continue
        if not e["exprs"] and not e["method"]:
            unmarked += 1
            continue
        rows, bounds = [], []
        for x in e["exprs"]:
            m = EXPR_RE.match(x)
            opts = m.group("opts") if m else ""
            since = re.search(r"since=(\S+)", opts)
            before = re.search(r"before=(\S+)", opts)
            since = since.group(1) if since else e["version"]
            before = before.group(1) if before else None
            if m and not since:
                rows.append({"expr": x, "verdict": "无法解析", "since": None,
                             "error": "no since= and the entry is not under a version heading"})
                continue
            try:
                sub = filter_versions(runs, since, before) if m else runs
            except ValueError as err:
                rows.append({"expr": x, "verdict": "无法解析", "since": since, "error": str(err)})
                continue
            r = eval_expr(x, build(sub, corrupt))
            r["since"] = since
            loose = unplaced_runs(runs, sub, before) if m else []
            if loose:
                r["unplaced_runs"] = loose
                if r["verdict"] == "达到":  # 未达到 is never softened
                    listed = "、".join(loose[:BLOCK_LIST_MAX]) + (" 等共 %d 个" % len(loose) if len(loose) > BLOCK_LIST_MAX else "")
                    r["note"] = "；".join(y for y in (r.get("note"), "版本未知的批次 %s 时间上可能属于这一段（没有 run 行或版本字段），"
                                                       "不含它们的结果不判“达到”：补上它们的版本（--check-run … --fill-version）" % listed) if y)
                    r["verdict"] = "样本不足"
            rows.append(r)
            if m and (since, before) not in bounds:
                bounds.append((since, before))
        # quality guard: rework rate after the change must not rise against the runs before it,
        # checked for every distinct since/before pair of the entry's criteria. The rate belongs to the window, not
        # to one entry: with several changes in the window a rise fails none of them by itself, a person decides
        # which one (if any) caused it.
        guards, watch, shared = [], [], []
        for sb in bounds:
            g = quality_guard(runs, *sb)
            if g:
                txt = g["text"] if len(bounds) == 1 else "%s（since %s）" % (g["text"], sb[0])
                k = window_changes(entries, *sb) if g["strong"] else 0
                if k > 1:
                    shared.append("%s；同一段有 %d 条改动，归不到某一条，人工判断是否与这条有关" % (txt, k))
                    if stats is not None:
                        stats.setdefault("shared_rises", {})[sb] = (g["text"], k)
                else:
                    (guards if g["strong"] else watch).append(txt)
        guard, watch = "；".join(guards) or None, "；".join(watch) or None
        vs = [r["verdict"] for r in rows]
        # a rise that may be chance (watch) does not fail the entry, but the entry is not 达到 with it either
        machine = None if not rows else (
            "未达到" if guard or "未达到" in vs else "无法解析" if "无法解析" in vs
            else "达到" if all(v == "达到" for v in vs) and not watch else "样本不足")
        manual = (e.get("manual") or []) + shared
        watch = "；".join(([watch] if watch else []) + shared) or None
        verdict, why, due = by_method(e, machine, manual, released)
        current = "待验证（%s）" % PARKED if e.get("parked") else "待验证"
        proposed = PROPOSED.get(verdict, current)
        out.append({"title": e["title"], "version": e["version"],
                    # machine_verdict: the 验收判定 lines and the guard (None without any); manual_conditions:
                    # 验收指标 conditions that need a person; verdict: the entry as a whole, by its 验证方式
                    # (method; None for old entries without one: machine 达到 with open manual ones -> 待人工核对)
                    "machine_verdict": machine, "manual_conditions": manual, "verdict": verdict,
                    "method": method_of(e["method"]), "note": why, "due": due,
                    # E2: the status the retro proposes to write back, and whether that is a change
                    "status": current, "proposed_status": proposed, "status_changed": proposed != current,
                    "quality_guard": guard, "quality_watch": watch, "criteria": rows})
    if stats is not None:
        stats["unmarked"] = unmarked
    return out


def render_check(res, unmarked=0, rises=None):
    L = ["# CHANGELOG 验收判定", ""]
    for (since, before), (txt, k) in sorted((rises or {}).items(), key=lambda x: vtuple(x[0][0])):
        L += ["**整体返工率上升**（%s 起%s）：%s。这一段有 %d 条改动，单看返工率分不出是哪一条造成的，所以不逐条判“未达到”；"
              "先查清原因，确定与某条有关再撤回那一条。" % (since, "、%s 之前" % before if before else "", txt, k), ""]
    tail = (["", "另有 %d 条待验证条目没写验证方式、也没有验收判定表达式：按旧办法用验收指标人工判定"
                 "（不由脚本重新分类）。" % unmarked] if unmarked else [])
    if not res:
        return "\n".join(L + ["没有带“验收判定”或“验证方式”的待验证条目。"] + tail) + "\n"
    cell = lambda x: x.replace("|", "/")
    L += table(["条目", "版本", "机器判定", "待人工核对", "整项结论", "依据", "验证方式", "建议状态"], [[
        r["title"], r["version"] or "未发布", r.get("machine_verdict") or "-",
        "需人工核对 %d 项（见下）" % len(r["manual_conditions"]) if r.get("manual_conditions") else "-", r["verdict"],
        cell("；".join("%s → %s (值 %s, n=%s, since %s%s)" % (c["expr"], c["verdict"], f(c.get("value")),
                       c.get("n") if c.get("n") is not None else "-", c.get("since") or "-",
                       "；" + c["note"] if c.get("note") else "") for c in r["criteria"])
             + ("；质量变差：" + r["quality_guard"] if r["quality_guard"] else "")
             + ("；返工率上升（证据不足以判定变差，不判“达到”）：" + r["quality_watch"] if r.get("quality_watch") else "")
             + ("；" + r["note"] if r.get("note") else "")).lstrip("；") or "-",
        r.get("method") or "未标", r.get("proposed_status", "-") + ("" if r.get("status_changed") else "（不变）")]
        for r in res])
    todo = [r for r in res if r.get("manual_conditions")]
    if todo:
        L += ["", "机器判定只覆盖“验收判定”的表达式；下面这些“验收指标”写明要人工核对，机器结果不能替它们下结论"
              "（机器判定“达到”而有待核对项时，整项结论是“待人工核对”）："]
        for r in todo:
            L += ["", "- %s（%s）：" % (r["title"], r["version"] or "未发布")] + ["  - " + x for x in r["manual_conditions"]]
    return "\n".join(L + tail) + "\n"


# ---------- v0.12: score dimensions, independent review, review wait ----------
def esc(t):
    """An escalation: a tier change to a higher tier (A-08: a downgrade used to count as one)."""
    return "up" in tier_moves(t)


def by_score(tasks):
    """{dimension: [{value, n, first_pass_*, escalation_*}]} over tasks that carry that dimension; {} for old data."""
    out = {}
    for d in SCORE_DIMS:
        rows = []
        for v in (0, 1, 2):
            ts = [t for t in tasks if score_val(t, d) == v]
            if not ts:
                continue
            n = len(ts)
            fp, ek = fp_stats(ts), sum(1 for t in ts if esc(t))
            rows.append({"value": v, "n": n, "insufficient": n < MIN_N, **fp,
                         "first_pass_ci": wilson(fp["first_pass_k"], fp["first_pass_n"]),
                         "escalation_rate": rate(ek, n), "escalation_k": ek, "escalation_ci": wilson(ek, n)})
        if rows:
            out[d] = rows
    return out


def independent_review(tasks):
    """By trigger over reviewed tasks whose independent_review.ran is true; `not_run` counts ran=false records.
    Review tasks are left out: they are the review, and older records marked them as reviewed with 0 findings."""
    recs = [ir_rec(t) for t in tasks if ir_rec(t) is not None and not is_review(t)]
    ran = [r for r in recs if r["ran"]]
    if not recs:
        return {}
    g = {}
    for r in ran:
        k = r.get("trigger") if r.get("trigger") in IR_TRIGGERS else "other"
        g.setdefault(k, []).append(r)
    rows = []
    for k in IR_TRIGGERS:
        if k not in g:
            continue
        rs = g[k]
        n = len(rs)
        found = sum(1 for r in rs if cnt(r.get("findings")) > 0)
        rows.append({"trigger": k, "n": n, "insufficient": n < MIN_N,
                     "found": found, "found_rate": rate(found, n), "found_ci": wilson(found, n),
                     "findings": sum(cnt(r.get("findings")) for r in rs), "major": sum(cnt(r.get("major")) for r in rs)})
    return {"ran": len(ran), "not_run": len(recs) - len(ran), "by_trigger": rows}


def quality_signals(add, score, ir, effs, cov):
    fields = cov["fields"]
    for d, rows in score.items():
        for r in rows:
            others = [x for x in rows if x is not r]
            on = sum(x["n"] for x in others)
            if r["n"] < 5 or not on:
                continue
            orate = sum(x["escalation_k"] for x in others) / on
            if r["escalation_rate"] - orate >= 0.3 - 1e-9:  # tolerance: 0.7 - 0.4 is 0.29999999999999993
                add("score %s=%d" % (d, r["value"]),
                    "维度 %s=%d 的任务升档率偏高（%.0f%%，该维度其他取值 %.0f%%），打分可能低估了这一维"
                    % (d, r["value"], r["escalation_rate"] * 100, orate * 100), r["n"],
                    prop=(r["escalation_k"], r["n"], orate + 0.3 - 1e-9, "above"),
                    deps=[("score", fields["score"]["rate"])])
    for r in (ir or {}).get("by_trigger", []):
        if r["n"] >= 5 and r["found_rate"] is not None and r["found_rate"] < 0.1:
            add("review %s" % r["trigger"], "这一触发条件几乎发现不了问题（%d 次审核 %d 次有发现），可考虑放宽" % (r["n"], r["found"]), r["n"],
                prop=(r["found"], r["n"], 0.1, "below"), deps=[("independent_review", fields["independent_review"]["rate"])])
    for e in effs:
        if e["wait_n"] >= 3 and e["wait_median"] is not None and e["wait_median"] > 15:
            add("run %s" % e["run_id"], "交付后平均 %.0f 分钟才审核（中位数，最长 %.0f 分钟），巡检间隔偏长"
                % (e["wait_median"], e["wait_max"]), e["wait_n"], deps=[("review_wait_min", fields["review_wait_min"]["rate"])])


# ---------- v0.24.6: multi-round cold reviews whose severity does not come down ----------
DIVERGE_ROUNDS = 3  # consecutive rounds with a Medium-or-above finding


def review_divergence(runs):
    """One entry per task, or per repair chain (its last task that still continued the streak)."""
    out, earlier, find = [], set(), origin_resolver(runs)
    for rid, r in runs.items():
        for t in r["tasks"]:
            before = chain_rows(rid, t, find)
            k = medium_streak(t, before)
            if k >= DIVERGE_ROUNDS:
                earlier |= {id(x) for x in before}
                out.append((id(t), {"run_id": rid, "task_id": t.get("task_id") if isinstance(t.get("task_id"), str) else None,
                                    "rounds": sum(rounds_of(x) or 0 for x in before + [t]), "streak": k,
                                    "severity_by_round": chain_sbr(before + [t])}))
    return [d for i, d in out if i not in earlier]


def unattributed_signals(add, majors):
    """C5: a major found by a review task that cannot be attributed to the task that introduced it reaches no
    task's major count and no escaped-major count. It is a fact about the records, stated per run."""
    for rid, ms in majors.items():
        if ms:
            listed = "、".join("%s→%s" % (m["task_id"] or "?", m["origin_task_id"] or "未写来源") for m in ms[:GAP_LIST_MAX])
            add("run %s" % rid, "%d 个 major 问题归不到来源任务（%s%s）：origin_task_id 缺失、不在本 run 的记录里或指向审核任务自己，"
                "major 数和漏网 major 都没有计入它们；补上来源任务的 task 行或改正 origin_task_id"
                % (len(ms), listed, " 等" if len(ms) > GAP_LIST_MAX else ""), len(ms), conf="strong")


def divergence_signals(add, div):
    # a stop rule (calibration.md 失败规则), not an estimate: no sample threshold, confidence fixed
    for d in div:
        add("task %s/%s" % (d["run_id"], d["task_id"] or "-"),
            "严重度不降：连续 %d 轮冷审都有 Medium 及以上问题（%s），按 calibration.md 失败规则停止原会话续修，"
            "换新会话做根因设计复审" % (d["streak"], d["severity_by_round"]), d["streak"], conf="strong")


# ---------- v0.12.0: capability gaps (run record field capability_gaps) ----------
GAP_KINDS = ("network", "credential", "local", "purchase", "tool", "permission", "host", "other")
GAP_REMEDIES = ("env_change", "credential", "attach_local", "handoff_local", "purchase", "install",
                "permission_change", "degrade", "none", "other")
GAP_RESOLVED = ("self", "user", "local_session", "degraded", "unresolved", "other")
GAP_LIST_MAX = 8  # unapproved items spelled out in the signal message


def gap_enum(v, allowed, missing="other"):
    """Closed enum: a missing value -> `missing`, a value outside the set (or not a string) -> "other"."""
    if v is None:
        return missing
    return v if isinstance(v, str) and v in allowed else "other"


def capability_gaps(runs):
    """Run-level capability_gaps: [{kind, task_id, remedy, resolved_by, degraded, user_accepted}].
    {} when no run carries the field as a list (old data). A run that writes [] counts in `n` (it reported
    "no gaps"); a non-list field and non-dict items are ignored. degraded / user_accepted count only when they
    are the boolean true. unapproved = degraded and user_accepted is not true. resolved_by missing = unresolved."""
    n = with_gaps = total = degraded = unapproved = unresolved = 0
    by_kind, by_remedy, by_res = ({k: 0 for k in e} for e in (GAP_KINDS, GAP_REMEDIES, GAP_RESOLVED))
    rows = {k: {"kind": k, "total": 0, "by_remedy": {x: 0 for x in GAP_REMEDIES},
                "by_resolved_by": {x: 0 for x in GAP_RESOLVED}, "degraded": 0, "degraded_unapproved": 0}
            for k in GAP_KINDS}
    items = []
    for rid, r in runs.items():
        gaps = (r["run"] or {}).get("capability_gaps")
        if not isinstance(gaps, list):
            continue
        n += 1
        valid = [g for g in gaps if isinstance(g, dict)]
        with_gaps += 1 if valid else 0
        for g in valid:
            k = gap_enum(g.get("kind"), GAP_KINDS)
            rm = gap_enum(g.get("remedy"), GAP_REMEDIES)
            rb = gap_enum(g.get("resolved_by"), GAP_RESOLVED, "unresolved")
            dg = g.get("degraded") is True
            bad = dg and g.get("user_accepted") is not True
            total += 1
            degraded += dg
            unapproved += bad
            unresolved += rb == "unresolved"
            by_kind[k] += 1
            by_remedy[rm] += 1
            by_res[rb] += 1
            row = rows[k]
            row["total"] += 1
            row["by_remedy"][rm] += 1
            row["by_resolved_by"][rb] += 1
            row["degraded"] += dg
            row["degraded_unapproved"] += bad
            if bad:
                tid = g.get("task_id")
                items.append({"run_id": rid, "task_id": tid if isinstance(tid, str) and tid else None, "kind": k})
    if not n:
        return {}
    return {"n": n, "total": total, "runs_with_gaps": with_gaps, "by_kind": by_kind, "by_remedy": by_remedy,
            "by_resolved_by": by_res, "degraded": degraded, "degraded_unapproved": unapproved,
            "unresolved": unresolved, "unapproved_items": items,
            "kinds": [rows[k] for k in GAP_KINDS if rows[k]["total"]]}


def capability_signals(add, cap):
    """An unapproved degraded delivery breaks the capability-gap protocol (tell the user and offer remedies
    first): a rule violation, so one occurrence is enough and the confidence is stated as strong, not estimated."""
    if not cap or not cap["degraded_unapproved"]:
        return
    its = cap["unapproved_items"]
    listed = "、".join("%s/%s %s" % (x["run_id"], x["task_id"] or "-", x["kind"]) for x in its[:GAP_LIST_MAX])
    if len(its) > GAP_LIST_MAX:
        listed += " 等共 %d 项" % len(its)
    add("capability_gaps", "出现未经用户同意的降级交付 %d 次（%s）：应按能力缺口协议先告诉用户并给补救选项"
        % (cap["degraded_unapproved"], listed), cap["degraded_unapproved"], conf="strong")


# ---------- E3 (wave 3): stage runs by blueprint id ----------
STAGE_MODES = ("create", "complete", "review_only")
FINDING_KEYS = ("blocker", "major", "minor", "accepted", "rejected", "deferred", "unresolved")
STAGE_FIELDS = ("stage_mode", "review_rounds", "review_findings", "open_assumptions")


def stage_field(r, k):
    """A stage run's field when it holds a usable value, else None (an invalid value counts as missing)."""
    v = r.get(k)
    if k == "stage_mode":
        return v if v in STAGE_MODES else None
    if k == "review_findings":
        return {x: cnt(v.get(x)) for x in FINDING_KEYS} if isinstance(v, dict) else None
    n = num(v)
    return n if n is not None and n >= 0 else None


def stage_runs(runs):
    """Stage skills' run records (`stage` set) grouped by blueprint id: a run `<bp>-<stage>` belongs to the
    blueprint run `<bp>` (stage: blueprint; the longest matching id wins), others to None. Sums and missing rates
    of the fields they already write (stages/common.md section 8); per-stage medians and signals only from
    MIN_N stage runs on -- below that only observations. None when no run has `stage`."""
    recs = [(k, r["run"]) for k, r in runs.items() if isinstance((r["run"] or {}).get("stage"), str)]
    if not recs:
        return None
    bps = {r.get("run_id") or k: r for k, r in recs if r["stage"] == "blueprint"}
    st = [(k, r) for k, r in recs if r["stage"] != "blueprint"]
    groups = {b: [] for b in bps}
    for k, r in st:
        rid = r.get("run_id") or k
        owner = max((b for b in bps if rid.startswith(b + "-")), key=len, default=None)
        groups.setdefault(owner, []).append(r)

    def total(rs):
        fs = [stage_field(r, "review_findings") for r in rs]
        return {"review_rounds": sum(stage_field(r, "review_rounds") or 0 for r in rs),
                "review_findings": {x: sum(f_[x] for f_ in fs if f_) for x in FINDING_KEYS},
                "open_assumptions": sum(stage_field(r, "open_assumptions") or 0 for r in rs)}

    blueprints, planned, absent = [], 0, 0
    for b, rs in groups.items():
        run_ = bps.get(b) or {}
        plan_ = [x for x in run_.get("stages_run") or [] if isinstance(x, str)] if isinstance(run_.get("stages_run"), list) else []
        have = {r["stage"] for r in rs}
        miss = [x for x in plan_ if x not in have]
        planned, absent = planned + len(plan_), absent + len(miss)
        blueprints.append(dict({"blueprint": b, "stages_run": plan_, "missing_stages": miss,
                                "stages": [dict({"run_id": r.get("run_id"), "stage": r["stage"]},
                                                **{x: stage_field(r, x) for x in STAGE_FIELDS}) for r in rs]}, **total(rs)))
    n = len(st)
    missing = {x: round(sum(1 for _, r in st if stage_field(r, x) is None) / n, 4) if n else None for x in STAGE_FIELDS}
    missing["stage_records"] = round(absent / planned, 4) if planned else None
    obs, by_stage = [], None
    if n < MIN_N:
        obs.append("阶段运行 %d 条（不足 %d 条），样本不足：只列观察，不出按阶段的汇总和信号" % (n, MIN_N))
    else:
        by_stage = []
        for name in sorted({r["stage"] for _, r in st}):
            rs = [r for _, r in st if r["stage"] == name]
            rounds = [stage_field(r, "review_rounds") for r in rs if stage_field(r, "review_rounds") is not None]
            by_stage.append(dict({"stage": name, "n": len(rs), "review_rounds_median": med(rounds)}, **{
                k: v for k, v in total(rs).items() if k != "review_rounds"}))
    if absent:
        obs.append("蓝图列了 %d 个阶段，其中 %d 个没有阶段 run 记录" % (planned, absent))
    obs += ["%s 缺失 %d/%d" % (x, round(missing[x] * n), n) for x in STAGE_FIELDS if n and missing[x]]
    return {"runs": n, "sample": "enough" if n >= MIN_N else "insufficient", "blueprints": blueprints,
            "by_stage": by_stage, "missing": missing, "observations": obs}


def stage_signals(add, stg):
    """A stage field present in fewer than half of the stage runs: record it before reading anything into it."""
    if not stg or stg["sample"] != "enough":
        return
    n = stg["runs"]
    for x in STAGE_FIELDS:
        m = stg["missing"][x]
        if m is not None and 1 - m < SPARSE_BELOW:
            add("stages", "阶段运行的 %s 缺失 %d/%d（%.0f%%）：阶段技能收尾时补记（stages/common.md 第 8 节），"
                "补齐前不据此比较各阶段" % (x, round(m * n), n, m * 100), n, deps=[(x, 1 - m)])


def build(runs, corrupt):
    ids = list(runs)
    tasks = [t for i in ids for t in runs[i]["tasks"]]
    rr = [runs[i]["run"] or {} for i in ids]
    stamps = []
    for r in rr:
        for k in ("started_at", "ended_at"):
            d = parse_ts(r.get(k))
            if d:
                stamps.append((d, r[k]))
    effs = [efficiency(i, runs[i]) for i in ids]
    # actual_min of runs with contradictory time data is unreliable: keep those tasks out of actual/est
    skip = frozenset(id(t) for e in effs if e["inconsistent"] for t in runs[e["run_id"]]["tasks"])
    norm = normalized_ratios(runs, skip)
    tiers = group(tasks, lambda t: t["tier"] if isinstance(t.get("tier"), str) else "unknown", skip, norm)
    names = model_names(tasks)
    models = group(tasks, lambda t: config_key(t, names), skip, norm)
    s_ = lambda t, k: t[k] if isinstance(t.get(k), str) else "unknown"
    # the same model does code and non-code work at different quality, so tier mappings are judged per kind (3j)
    kind_models = group(tasks, lambda t: "%s · %s" % (s_(t, "kind"), config_key(t, names)), skip, norm)
    hosts = group(tasks, lambda t: "%s/%s" % (s_(t, "host"), s_(t, "channel")), skip, norm)
    extra, unattr, unattr_major = attribute_runs(runs)
    # 辅助执行者（v0.5.0 可选字段 assist）：null/缺失时 F 通道单列为 fed/<tier>，其余记为 main/<tier>（主宿主自己的模型）
    assist = group(tasks, lambda t: "assist:%s/%s" % (t["assist"], s_(t, "tier")) if isinstance(t.get("assist"), str) and t["assist"]
                   else ("fed/%s" % s_(t, "tier") if t.get("channel") == "F" else "main/%s" % s_(t, "tier")), skip)
    rs = [ratio(t) for t in tasks if id(t) not in skip and ratio(t) is not None]
    miss = [e["missing_records"] for e in effs if e["missing_records"] is not None]
    more = [e["extra_records"] for e in effs if e["extra_records"] is not None]
    quarantine = [dict(q, run_id=i) for i in ids for q in runs[i].get("quarantine") or []]
    clash = {}
    for i in ids:
        if runs[i].get("collision"):
            clash.setdefault(runs[i].get("rid", i), []).append(runs[i].get("project"))
    plan = plan_accuracy(tasks)
    sc = [x for x in (scale_out(i, runs[i]) for i in ids) if x]
    flags, levels, rec = by_flag(tasks), by_verify_level(tasks, extra), recommendations(runs)
    cov = coverage(tasks)
    sig = signals(tiers, models, (med(rs), len(rs)), effs, plan, sc, cov)
    add = make_add(sig)
    extra_signals(add, flags, levels, rec, tasks)
    bs, ir = by_score(tasks), independent_review(tasks)
    quality_signals(add, bs, ir, effs, cov)
    cap = capability_gaps(runs)
    capability_signals(add, cap)
    div = review_divergence(runs)
    divergence_signals(add, div)
    unattributed_signals(add, unattr_major)
    stg = stage_runs(runs)
    stage_signals(add, stg)
    suppressed = [s for s in sig if s.get("suppressed")]
    sig = [s for s in sig if not s.get("suppressed")]
    return {
        "overview": {"runs": len(ids), "tasks": len(tasks), "corrupt_lines": corrupt,
                     # recorded task lines vs what each run declared, both directions; `unknown` are the lines
                     # of runs that declared nothing (no run line, or no `tasks`); `checked` is how many lines the
                     # comparison covered (per run the larger of recorded and declared), the sample size of the two
                     "missing_task_records": sum(miss) if miss else None,
                     "extra_task_records": sum(more) if more else None,
                     "unknown_task_records": sum(e["unknown_records"] for e in effs),
                     "checked_task_records": sum(max(e["tasks"], e["declared_tasks"]) for e in effs if e["record_basis"]),
                     "critical_path_anomalies": sum(1 for e in effs if e.get("critical_path_anomaly")),
                     "runs_with_record_issues": [e["run_id"] for e in effs if e["record_issues"]],
                     # partial / conflicting lines left out of the statistics (listed under `quarantine`)
                     "quarantined_records": len(quarantine),
                     # runs with task records but no run record (the batch was not closed with a run line)
                     "runs_without_run_record": [i for i in ids if runs[i]["run"] is None and runs[i]["tasks"]],
                     # no parseable version in effect: left out of every by-version comparison
                     "runs_without_version": [i for i in ids if (runs[i]["run"] is not None or runs[i]["tasks"])
                                              and vtuple(run_version(runs[i])) is None],
                     # one run_id used by several projects (kept apart as "<project>/<run_id>")
                     "run_id_collisions": [{"run_id": k, "projects": sorted(x for x in v if x)}
                                           for k, v in clash.items() if len(v) > 1],
                     "time_from": min(stamps)[1] if stamps else None, "time_to": max(stamps)[1] if stamps else None},
        "quarantine": quarantine,
        "quality": {"overall": quality(tasks, rr, extra, sum(unattr.values()), sum(len(v) for v in unattr_major.values())),
                    "per_run": [dict(quality(runs[i]["tasks"], [runs[i]["run"] or {}], extra, unattr[i],
                                             len(unattr_major[i])), run_id=i)
                                for i in ids]},
        # total tokens including cache reads (tokens_incl_cache_read, or subagent_tokens= in notes): its own measure
        "usage_incl_cache_read": usage_incl_cache_read(tasks),
        "by_tier": tiers, "by_model": models, "by_kind_model": kind_models, "by_tier_config": by_tier_config(tasks, skip), "by_host_channel": hosts, "by_assist": assist,
        "efficiency": effs,
        "cost": cost_by_kind(tasks),
        "adjust": adjust(tasks),
        "followups": followups(tasks),
        "autonomy": {"autonomy_stops": sum(cnt(r.get("autonomy_stops")) for r in rr),
                     "decisions": sum(cnt(r.get("decisions")) for r in rr),
                     "user_corrections": sum(cnt(t.get("user_corrections")) for t in tasks)},
        "plan": plan,
        "scale_out": sc,
        "stages": stg,
        "coverage": cov, "by_score": bs, "independent_review": ir, "capability_gaps": cap, "review_divergence": div,
        "by_version": by_version(runs, extra, skip), "by_flag": flags, "by_verify_level": levels, "recommendations": rec,
        "signals": sig, "suppressed_signals": suppressed,
    }


def f(v, kind="n"):
    if v is None:
        return "-"
    if kind == "p":
        return "%.1f%%" % (v * 100)
    if kind == "c":
        return "%.4f" % v
    if kind == "d":
        return "%d" % v if float(v).is_integer() else "%.1f" % v
    return "%.2f" % v if not float(v).is_integer() else "%d" % v


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out


def ci_s(ci):
    return "-" if not ci else "%.0f%%–%.0f%%" % (ci[0] * 100, ci[1] * 100)


def sig_notes(s):
    out = ""
    if s.get("confidence") == "weak":
        out += "（弱：95%% 区间 %s 跨过阈值）" % ci_s(s["ci"])
    if s.get("data") == "sparse":
        out += "（数据不足：%s 覆盖 %.0f%%）" % (s["data_field"], s["data_coverage"] * 100)
    return out


def note(g):
    """备注 of a row with a first-pass rate: sample size, tasks without a review outcome, reviewed tasks without a
    usable attempts count."""
    return "；".join(x for x in ("样本不足" if g.get("insufficient") else "",
                                 "未审核 %d 条" % g["unreviewed_n"] if g.get("unreviewed_n") else "",
                                 "尝试次数未知 %d 条" % g["attempts_unknown_n"] if g.get("attempts_unknown_n") else "")
                    if x)


def fp_cell(g, key="first_pass_rate"):
    """一次通过率 / 首轮无返工率 cell: 未审核 when nothing was reviewed, 尝试次数未知 when no reviewed task has attempts."""
    if not g.get("reviewed_n"):
        return "未审核"
    if not g.get("first_pass_n"):
        return "尝试次数未知"
    return f(g[key], "p")


def nonreview_cell(g):
    """非审核任务一次通过率 cell with its counts; - when the group holds review tasks only."""
    if not g["nonreview_n"]:
        return "-"
    if not g["nonreview_reviewed_n"]:
        return "未审核"
    if not g["nonreview_first_pass_n"]:
        return "尝试次数未知"
    return "%s（%d/%d）" % (f(g["nonreview_first_pass_rate"], "p"), g["nonreview_first_pass_k"], g["nonreview_first_pass_n"])


def render_md(rep):
    o = rep["overview"]
    L = ["# HQ 指标报告 (schema v1)", "", "## 1. 总览", ""]
    L += table(["run 数", "task 数", "损坏行数", "缺记录任务数", "多记录任务数", "未核对任务数", "时间范围"],
               [[o["runs"], o["tasks"], o["corrupt_lines"], f(o["missing_task_records"], "d"),
                 f(o.get("extra_task_records"), "d"), f(o.get("unknown_task_records"), "d"),
                 "%s ~ %s" % (o["time_from"] or "-", o["time_to"] or "-")]])
    L += [""] if any(o.get(k) for k in ("runs_without_run_record", "runs_with_record_issues", "quarantined_records",
                                         "runs_without_version", "run_id_collisions", "unknown_task_records",
                                         "runs_untimed", "runs_excluded_unversioned")) else []
    if o.get("runs_untimed"):
        L += ["- 没有时间信息的 run（%d 个）：%s。run 行没有 started_at/ended_at，run_id 也不以日期开头，--last 排不出先后，"
              "已全部保留在本报告里（不会被当成最旧的丢掉）。" % (len(o["runs_untimed"]), ", ".join(o["runs_untimed"]))]
    if o.get("runs_excluded_unversioned"):
        L += ["- 按版本筛选排除了版本未知的 run（%d 个）：%s。它们没有能解析的版本号，放不进 --since-version/--before-version 的区间；"
              "其中可能有最新的批次（如收尾前中断、没写 run 行），确认版本后用 --check-run … --fill-version 补上。"
              % (len(o["runs_excluded_unversioned"]), ", ".join(o["runs_excluded_unversioned"]))]
    orphan = o.get("runs_without_run_record") or []
    if orphan:
        L += ["- 有 task 行但没有 run 行的 run（%d 个）：%s。这些批次收尾时没写 run 行，wall_min、integration_pass 等 run 级指标缺失。"
              % (len(orphan), ", ".join(orphan))]
    if o.get("unknown_task_records"):
        L += ["- 未核对任务数：%s 条 task 行所在的 run 没写应有多少任务（缺 run 行，或 run 行里没有 tasks），看不出有没有缺行或多行。"
              % f(o["unknown_task_records"], "d")]
    bad = [e for e in rep["efficiency"] if e.get("record_issues")]
    if bad:
        L += ["- 记录异常的 run（%d 个）：%s。它们的耗时覆盖率、加速比等比率只按已记录的行算，不用于校准；CHANGELOG 验收判定"
              "在数据含这些 run 时不判“达到”。先改正记录（缺的行补上，不要把 run 行的 tasks 改成实有行数）。"
              % (len(bad), "；".join("%s（已记录 %d 条%s，%s）" % (
                  e["run_id"], e["tasks"], "，应有 %s 条" % f(e["declared_tasks"], "d") if e.get("declared_tasks") is not None else "",
                  record_issue_text(e)) for e in bad))]
    qs = rep.get("quarantine") or []
    if qs:
        L += ["- 隔离的记录 %d 条（残缺行 %d 条、冲突 %d 条），没有计入统计，也没有拼进原记录："
              % (len(qs), sum(1 for q in qs if q["kind"] == "partial"), sum(1 for q in qs if q["kind"] == "conflict"))]
        for q in qs:
            who = "%s/%s" % (q["run_id"], q["task_id"]) if q["type"] == "task" else "%s 的 %s 行" % (q["run_id"], q["type"])
            fl = q.get("fields") or []
            fs = "、".join(fl[:6]) + (" 等 %d 个" % len(fl) if len(fl) > 6 else "")
            if not q.get("file"):  # anonymized export: kind and type only
                L += ["  - [%s] %s" % (who, "残缺行" if q["kind"] == "partial" else "冲突")]
            elif q["kind"] == "partial":
                L += ["  - [%s] 残缺行：%s 第 %d 行缺原记录（第 %d 行）已有的字段 %s；要更新就写一条带全部字段的完整记录，或直接改原来那一行"
                      % (who, q["file"], q["line"], q["kept_line"], fs or "-")]
            else:
                L += ["  - [%s] 冲突：%s 第 %d 行与 %s 第 %d 行不一致（%s），保留的是后者；确认哪条是对的，改掉另一处"
                      % (who, q["file"], q["line"], q["kept_file"], q["kept_line"], fs or "-")]
    nover = o.get("runs_without_version") or []
    if nover:
        L += ["- 版本未知的 run（%d 个）：%s。run 行里没有能解析的 plugin_version_at_start / plugin_version，"
              "不参与按版本的比较（--since-version、--before-version、CHANGELOG 验收判定都不含它们）。"
              % (len(nover), ", ".join(nover))]
    for c in o.get("run_id_collisions") or []:
        L += ["- run_id 重名：%s 同时出现在项目 %s 的记录里，已按项目分开统计，报告里写作 <项目>/<run_id>。"
              % (c["run_id"], "、".join(c["projects"]) or "-")]
    cv = rep.get("coverage")
    if cv:
        keys = cv.get("key_fields") or []
        order = [k for k in keys if k in cv["fields"]] + [k for k in cv["fields"] if k not in keys]
        L += ["", "## 1b. 字段覆盖率（有有效值的任务占比；关键字段 < 50% 时，质量门槛表对应列写“数据不足”，"
              "第 7 节不输出依赖它的信号；其他字段 < 50% 时信号标“数据不足”）", ""]
        L += table(["字段", "关键字段", "有值任务数", "覆盖率", "备注"],
                   [[k, "是" if k in keys else "", cv["fields"][k]["n"], f(cv["fields"][k]["rate"], "p"),
                     "数据不足" if cv["fields"][k]["sparse"] else ""] for k in order])
    L += ["", "## 2. 质量门槛", ""]
    qo = rep["quality"]["overall"]
    # v0.3.3 columns appear only when the data has them, so old reports look the same
    show_partial, show_attr = bool(qo.get("verify_partial")), bool(qo.get("has_found_issues"))
    show_rounds = bool(qo.get("has_review_rounds"))
    qh = (["范围", "n", "漂移率", "验证到位率"] + (["partial 数"] if show_partial else [])
          + ["问题/任务 review", "integration（含审核归因）" if show_attr else "integration"]
          + (["审核归因数", "未归因数"] if show_attr else []) + ["user", "major 数", "返工率"]
          + (["≥3 轮任务数"] if show_rounds else []) + ["合并通过率", "备注"])
    def qrow(name, q):
        kc = q.get("key_coverage") or {}
        low = [k for k in QUALITY_FIELDS if kc.get(k) is not None and kc[k] < SPARSE_BELOW]
        # a rate from a field present in < 50% is not shown; integration that includes review-attributed
        # found_issues has a second data source and stays visible
        g = lambda field, v: "数据不足" if field in low else v
        note = ["样本不足" if q["insufficient"] else "",
                "数据不足：" + "、".join("%s %.0f%%" % (k, kc[k] * 100) for k in low) if low else "",
                "未审核 %d 条" % q["unreviewed_n"] if q.get("unreviewed_n") else ""]
        return ([name, q["n"], g("drift", f(q["drift_rate"], "p")), g("verify_evidence", f(q["verify_rate"], "p"))]
                + ([q["verify_partial"]] if show_partial else [])
                + [g("issues", f(q["avg_issues_review"])), (f(q["avg_issues_integration"]) if q["attributed_issues"] else g("issues", f(q["avg_issues_integration"])))]
                + ([q["attributed_issues"], "%d（major %d）" % (q["unattributed_found_issues"], q["unattributed_major"])
                    if q.get("unattributed_major") else q["unattributed_found_issues"]] if show_attr else [])
                + [g("issues", f(q["avg_issues_user"])), q["major_issues"], g("review_outcome", f(q["rework_rate"], "p"))]
                + ([q["multi_round_n"]] if show_rounds else [])
                + [f(q["integration_pass_rate"], "p"), "；".join(x for x in note if x)])
    L += table(qh, [qrow("总体", qo)] + [qrow(q["run_id"], q) for q in rep["quality"]["per_run"]])
    L += ["", "返工率只算已审任务（有 review_outcome，或记了冷审轮数）：总体已审 %d/%d 条，审核覆盖率 %s。"
          "没审的任务看不出有没有返工，不再当作“没返工”算进分母（审核覆盖率变化会让旧口径的返工率跟着变）。"
          % (qo.get("rework_n") or 0, qo["n"], f(qo.get("review_coverage"), "p"))]
    if qo.get("unattributed_major"):
        L += ["", "未归因数里有 %d 个 major：归不到来源任务，major 数、漏网 major 都没有计入它们（见第 7 节信号）。"
              % qo["unattributed_major"]]
    if show_rounds:
        L += ["", "返工率 = review_outcome 为 rework/failed，或冷审 ≥ 2 轮（review_rounds，v0.24.6 起）；"
              "≥3 轮任务数是冷审 3 轮及以上的任务。非审核类已审任务的 review_rounds 覆盖率 %s。" % f(qo.get("review_rounds_coverage"), "p")]
    if show_partial:
        L += ["", "验证到位率只算 verify_pass=true；partial（只做了部分验证，如只核对文档、未实机运行）单列，不算到位。"]
    if show_attr:
        L += ["", "integration 含审核任务 found_issues 归到来源任务（同一 run 的 origin_task_id）的合入后问题（stage=\"integration\"，或旧数据未写 stage 且来源任务 issues.review==0），不计入审核任务自己；"
              "合入前独立冷审（stage=\"review\"）不叠加到 integration 与漏网 major；被归因了 major 问题的来源任务计入 major 数；未归因数是 origin_task_id 缺失、不在本 run 或指向审核任务自己的问题。"
              "若审核任务的 found_issues 和来源任务自己的 issues.integration 都记了同一问题，会重复计数；按约定只记在审核任务里。"]
    gh = ["分组", "n", "有值数 cost/tokens/ratio", "一次通过率", "未审核", "已验证未审核", "首轮无返工率", "非审核任务一次通过率",
          "升档率", "交接率", "平均 cost_usd", "平均 tokens", "actual/est 中位数", "备注"]
    def grow(g):
        return [g["key"], g["n"], "%d/%d/%d" % (g["cost_n"], g["tokens_n"], g["ratio_n"]),
                fp_cell(g), g["unreviewed_n"], g["verified_unreviewed_n"], fp_cell(g, "first_round_clean_rate"),
                nonreview_cell(g), f(g["escalation_rate"], "p"), f(g["handoff_rate"], "p"),
                f(g["avg_cost_usd"]), f(g["avg_tokens"], "d"), f(g["ratio_median"]),
                "；".join(x for x in ("样本不足" if g["insufficient"] else "",
                                     "未审核 %d 条" % g["unreviewed_n"] if g["unreviewed_n"] else "",
                                     "尝试次数未知 %d 条" % g["attempts_unknown_n"] if g.get("attempts_unknown_n") else "",
                                     "用时比排除矛盾 run 的 %d 条" % g["ratio_excluded"] if g["ratio_excluded"] else "",
                                     "含假设模型 %d 条" % g["assumed_model_n"] if g.get("assumed_model_n") else "") if x)]
    gh2 = gh[:4] + ["一次通过率 95% 区间"] + gh[4:]
    def grow2(g):
        r = grow(g)
        return r[:4] + [ci_s(g.get("first_pass_ci"))] + r[4:]
    L += ["", "有值数：平均 cost_usd / 平均 tokens / actual/est 中位数实际用到的任务数；n 大而有值数小时均值不可靠。",
          "", "一次通过率只算有 review_outcome、且 attempts 是 ≥ 1 的整数的任务（attempts=1 且审核通过 ÷ 这些任务）；没有审核结论的单列为“未审核”，"
          "其中 verify_pass 为 true、attempts ≤ 1 的另列“已验证未审核”；有审核结论但没写 attempts（或写成布尔、文字）的在备注列“尝试次数未知”，"
          "不算未通过。全组都未审核时一次通过率写“未审核”。",
          "", "首轮无返工率：同一分母里一次通过、且没有返工（冷审不到 2 轮，没写 review_rounds 的按审核结论）的比例。"
          "一次通过率保留旧口径，冷审 4 轮才通过的任务仍算一次通过；看降档空间时两个都要看。",
          "", "非审核任务一次通过率：同一口径只算 kind 不是 review 的任务，括号里是一次通过数/已审任务数；全组都是审核任务时写 -。"
          "审核任务几乎必然一次通过，混在一起会高估选档效果；选档和降档信号按这一列判断。",
          "", "升档率只算升到更高档位的任务（tier_changes 里 to 比 from 高）；降档单独计数（6b 的降档任务数）。"]
    L += ["", "## 3a. 按档位", ""] + table(gh2, [grow2(g) for g in rep["by_tier"]])
    L += ["", "## 3b. 按模型/思考深度", ""] + table(gh2, [grow2(g) for g in rep["by_model"]])
    L += ["", "## 3c. 按宿主/通道", ""] + table(gh, [grow(g) for g in rep["by_host_channel"]])
    if any(g["key"].startswith(("assist:", "fed/")) for g in rep["by_assist"]):
        L += ["", "## 3d. 辅助执行者 / 联邦外部会话 vs 主宿主（按档位；交接率≈被收回给主宿主的比例）", ""] + table(gh, [grow(g) for g in rep["by_assist"]])
    p = rep["plan"]
    if p["n"]:
        L += ["", "## 3e. 计划预估档位 vs 实际（按计划执行的任务，plan_tier）", ""] + table(
            ["n", "一致", "预估偏低", "预估偏高", "一次通过率", "备注"],
            [[p["n"], f(p["same_rate"], "p"), f(p["under_rate"], "p"), f(p["over_rate"], "p"),
              f(p["first_pass_rate"], "p"), note(p)]])
    if any(g["key"] != "unknown" for g in rep["by_version"]):
        fr = any(g["first_round_n"] for g in rep["by_version"])
        dr = lambda g: "数据不足" if (g["key_coverage"].get("drift") or 0) < SPARSE_BELOW else f(g["drift_rate"], "p")
        vh = ["版本", "run 数", "task 数", "一次通过率", "首轮无返工率", "返工率"] + (["首轮 C/H 率"] if fr else []) + ["审核覆盖率", "漂移率", "验证到位率", "漏网问题/任务",
              "actual/est 中位数", "平均 cost_usd", "备注"]
        L += ["", "## 3f. 按插件版本（运行时生效的版本：plugin_version_at_start，解析不出时用 plugin_version；"
              "--since-version / --before-version 可只看一段）", ""] + table(vh, [
            [g["key"], g["runs"], g["n"], f(g["first_pass_rate"], "p"), f(g["first_round_clean_rate"], "p"),
             f(g["rework_rate"], "p")]
            + (["%s（%d 条）" % (f(g["first_round_major_rate"], "p"), g["first_round_n"])] if fr else [])
            + [f(g["review_coverage"], "p"), dr(g),
             f(g["verify_rate"], "p"), f(g["escaped_per_task"]), f(g["ratio_median"]), f(g["avg_cost_usd"]),
             note(g)] for g in rep["by_version"]])
    if any(g["key"] != "unknown" for g in rep["by_verify_level"]):
        unk = any(g.get("escaped_major_unknown") for g in rep["by_verify_level"])
        L += ["", "## 3g. 按验证级别（漏网 = 合并或用户环节才发现的问题）", ""] + table(
            ["级别", "n", "验证到位率", "漏到合并/任务", "漏到用户/任务", "漏网 major"] + (["漏网 major 未知"] if unk else [])
            + ["返工率", "备注"],
            [[g["key"], g["n"], f(g["verify_rate"], "p"), f(g["escaped_integration"]), f(g["escaped_user"]),
              g["escaped_major"]] + ([g.get("escaped_major_unknown", 0)] if unk else [])
             + [f(g["rework_rate"], "p"), "样本不足" if g["insufficient"] else ""] for g in rep["by_verify_level"]])
        L += ["", "漏网 major：major 是在合并或用户环节发现的（issues.severity_by_stage 优先；未标明时，被审核任务以 stage=\"integration\""
              "（或旧数据未写 stage 且来源任务 issues.review==0）归因了 major 的算合并环节；都没有时只有审核没发现问题、之后才发现的任务能确定）。"
              + ("“漏网 major 未知”是整体最高是 major、却没写 severity_by_stage 的任务里，审核和之后都发现了问题"
                 "（或三个环节都没记计数）的，看不出 major 是否漏网，不计入漏网 major。" if unk else "")]
    if rep["by_flag"]:
        L += ["", "## 3h. 按规则标记（flags；旧数据从 notes 识别）", ""] + table(
            ["标记", "n", "一次通过率", "首轮无返工率", "返工率", "升档率", "平均 cost_usd", "备注"],
            [[g["key"], g["n"], f(g["first_pass_rate"], "p"), f(g["first_round_clean_rate"], "p"), f(g["rework_rate"], "p"),
              f(g["escalation_rate"], "p"),
              f(g["avg_cost_usd"]), note(g)] for g in rep["by_flag"]])
    if rep.get("by_score"):
        L += ["", "## 3i. 按打分维度（score 各维 0-2；升档率高说明这一维打分偏低）", ""]
        L += table(["维度", "取值", "n", "一次通过率", "一次通过率 95% 区间", "升档率", "升档率 95% 区间", "备注"],
                   [[d, r["value"], r["n"], f(r["first_pass_rate"], "p"), ci_s(r["first_pass_ci"]), f(r["escalation_rate"], "p"),
                     ci_s(r["escalation_ci"]), note(r)]
                    for d, rows in rep["by_score"].items() for r in rows])
    if any(not g["key"].startswith("unknown · ") for g in rep["by_kind_model"]):
        L += ["", "## 3j. 按任务类型 × 模型/思考深度（判断选档映射用这张表；每组至少 5 个任务再下结论）", ""] + table(
            ["任务类型 · 模型/深度", "n", "一次通过率", "一次通过率 95% 区间", "首轮无返工率", "升档率", "平均 cost_usd",
             "actual/est 中位数", "备注"],
            [[g["key"], g["n"], fp_cell(g), ci_s(g["first_pass_ci"]), fp_cell(g, "first_round_clean_rate"),
              f(g["escalation_rate"], "p"), f(g["avg_cost_usd"]), f(g["ratio_median"]),
              "样本不足（<5）" if g["n"] < 5 else ""] for g in rep["by_kind_model"]])
    if rep["by_tier_config"]:
        frac = lambda k, n: "%d/%d" % (k, n) if n else "-"
        L += ["", "## 3k. 按难度 × 首次派发的模型/思考深度（推荐默认搭配用这张表，改默认要用户确认）", ""] + table(
            ["难度 · 类型", "模型/深度", "n", "首次通过", "95% 区间", "首次超预计 2 倍", "自审 ≥%d 轮" % SELF_REVIEW_MANY, "被收回", "平均 cost_usd", "备注"],
            [["%s · %s" % (g["tier"], g["kind"]), r["config"], r["n"], frac(r["first_pass_k"], r["first_pass_n"]), ci_s(r["first_pass_ci"]),
              frac(r["late_k"], r["late_n"]), frac(r["many_reviews_k"], r["many_reviews_n"]), r["taken_back"], f(r["avg_cost_usd"]),
              "" if r["enough"] else "样本不足（<%d）" % CONFIG_MIN_N] for g in rep["by_tier_config"] for r in g["configs"]])
        L += [""] + ["- %s · %s：%s。" % (g["tier"], g["kind"], g["advice_text"]) for g in rep["by_tier_config"]]
    L += ["", "## 4. 效率", ""]
    has_wait = any(e.get("wait_n") for e in rep["efficiency"])
    def erow(e):
        off = bool(e.get("record_issues"))
        # a ratio computed from broken records is shown marked, never as an ordinary number
        mark = lambda v: f(v) + ("（记录异常）" if off and v is not None else "")
        n = "%d（应有 %s）" % (e["tasks"], f(e["declared_tasks"], "d")) if e.get("missing_records") or e.get("extra_records") else e["tasks"]
        note = ["数据矛盾：" + ", ".join(e["inconsistent"]) if e["inconsistent"] else "",
                "关键路径口径异常" if e.get("critical_path_anomaly") else "",
                "记录异常：%s，比率不用于校准" % record_issue_text(e) if off else ""]
        return ([e["run_id"], n, f(e["wall_over_critical"]), mark(e["speedup"]), mark(e["speedup_ceiling"]),
                 f(e["max_concurrency"], "d"), f(e["throttle_events"], "d")]
                + ([f(e["wait_median"], "d"), f(e["wait_max"], "d")] if has_wait else []) + ["；".join(x for x in note if x)])
    L += table(["run", "任务数", "wall/关键路径", "并行加速比", "加速比上限", "max_concurrency", "throttle_events"]
               + (["审核等待中位数(分)", "审核等待最大(分)"] if has_wait else []) + ["备注"], [erow(e) for e in rep["efficiency"]])
    if rep.get("scale_out"):
        L += ["", "## 4b. 分片、分层校验与合入（v0.11.0 起的字段；旧数据没有就不出）", ""]
        L += table(["run", "片数", "并行效率", "掉队比", "并发利用率", "单元耗时误差", "再拆", "关联/全量(片内)",
                    "全量测试次数", "全量耗时(分)", "每次全量覆盖片数", "合入组数", "每组片数", "校验次数"],
                   [[x["run_id"], x["shards"], f(x["parallel_efficiency"], "p"), f(x["straggler_ratio"]),
                     f(x["concurrency_utilization"], "p"), f(x["unit_est_error_median"], "p"), x["resplit"],
                     "%d/%d" % (x["test_related"], x["full_tests_worker"]), x["full_tests"], f(x["full_test_min"], "d"),
                     f(x["shards_per_full_test"]), x["merge_groups"], f(x["shards_per_group"]), x["verify_runs"]]
                    for x in rep["scale_out"]])
    L += ["", "## 5. 开销（按 kind）", ""]
    uc = rep.get("usage_incl_cache_read") or {}
    show_c = bool(uc.get("n"))
    L += table(["kind", "n", "有值数 tokens/cost", "平均 tokens"] + (["有值数 含缓存读取", "平均 tokens（含缓存读取）"] if show_c else [])
               + ["每预计分钟成本 (USD)", "备注"],
               [[c["key"], c["n"], "%d/%d" % (c["tokens_n"], c["cost_n"]), f(c["avg_tokens"], "d")]
                + ([c["tokens_incl_cache_read_n"], f(c["avg_tokens_incl_cache_read"], "d")] if show_c else [])
                + [f(c["cost_per_est_min"], "c"), "样本不足" if c["insufficient"] else ""] for c in rep["cost"]])
    if show_c:
        L += ["", "含缓存读取的总量（tokens_incl_cache_read；旧记录从 notes 的 subagent_tokens= 读出）是另一种口径：%d/%d 条任务有值，"
              "合计 {:,}（其中 %d 条取自 notes）。它含大量低价的缓存读取，不与 tokens 相加、不能和 tokens 比较；比较开销用 cost_usd。"
              .format(int(uc["sum"])) % (uc["n"], uc["tasks"], uc["from_notes"])]
    a = rep["autonomy"]
    L += ["", "## 6. 自主性", ""] + table(["autonomy_stops", "decisions", "user_corrections"],
                                          [[f(a["autonomy_stops"], "d"), f(a["decisions"], "d"), f(a["user_corrections"], "d")]])
    uc = ((rep.get("coverage") or {}).get("fields") or {}).get("user_corrections")
    if uc and uc["n"] < uc["tasks"]:
        L += ["", "用户纠正次数只有 %d/%d 条任务填了：没填的不等于 0 次，这个合计只会偏少。" % (uc["n"], uc["tasks"])]
    d = rep["adjust"]
    L += ["", "## 6b. 调档与检查点", ""] + table(
        ["升档任务数", "其中有检查点的比例", "降档任务数", "方向不明", "checkpoints", "handoffs", "derived_tasks", "user_manual_adjust"],
        [[d["escalated"], f(d["escalated_after_checkpoint_rate"], "p"), d["downgraded"], d["tier_change_unknown"],
          d["checkpoints"], d["handoffs"], d["derived_tasks"], d["user_manual_adjust"]]])
    rc = rep["recommendations"]
    if rc["standing_runs"]:
        L += ["", "## 6c. 常驻模式推荐", ""] + table(
            ["常驻批次", "推荐过的批次", "下一批采纳推荐", "采纳率", "推荐总条数", "完工声明"],
            [[rc["standing_runs"], rc["offered"], rc["accepted"], f(rc["acceptance_rate"], "p"),
              rc["recommended_total"], rc["completion_claims"]]])
    ir = rep.get("independent_review")
    if ir:
        L += ["", "## 6d. 独立审核（按触发条件；执行 %d 次，记录了但未执行 %d 次）" % (ir["ran"], ir["not_run"]), ""]
        L += table(["trigger", "触发次数", "有发现", "有发现比例", "有发现比例 95% 区间", "发现总数", "其中 major", "备注"],
                   [[r["trigger"], r["n"], r["found"], f(r["found_rate"], "p"), ci_s(r["found_ci"]), r["findings"], r["major"],
                     "样本不足" if r["insufficient"] else ""] for r in ir["by_trigger"]])
    fu = rep.get("followups") or {}
    if fu.get("total"):
        L += ["", "## 6e. 待修追踪（task 的 followups；fixed_in 为空算未修）", ""]
        L += table(["待修项总数", "未修", "已修"], [[fu["total"], fu["open"], fu["fixed"]]])
        if fu["open_items"]:
            L += [""] + ["- [%s/%s] %s" % (x["run_id"] or "-", x["task_id"] or "-", x["desc"] or "-") for x in fu["open_items"]]
    cg = rep.get("capability_gaps")
    if cg:
        dist = lambda d: "、".join("%s×%d" % (k, v) for k, v in d.items() if v) or "-"
        L += ["", "## 6f. 能力缺口（run 的 capability_gaps；%d 个 run 记录了该字段，其中 %d 个有缺口，共 %d 个缺口，未解决 %d 个）"
              % (cg["n"], cg["runs_with_gaps"], cg["total"], cg["unresolved"]), ""]
        if cg["kinds"]:
            L += table(["kind", "缺口数", "补救方式分布", "解决方式分布", "降级交付", "其中未经同意"],
                       [[x["kind"], x["total"], dist(x["by_remedy"]), dist(x["by_resolved_by"]), x["degraded"],
                         x["degraded_unapproved"]] for x in cg["kinds"]])
        else:
            L += ["- 没有记录到能力缺口。"]
        if cg["unapproved_items"]:
            L += ["", "未经用户同意的降级交付（%d 项）：" % len(cg["unapproved_items"])]
            L += ["- [%s/%s] %s" % (x["run_id"], x["task_id"] or "-", x["kind"]) for x in cg["unapproved_items"]]
    stg = rep.get("stages")
    if stg:
        L += ["", "## 6g. 阶段运行（按蓝图编号）", "",
              "阶段技能的 run 记录（有 `stage` 字段）；`<蓝图 run_id>-<阶段>` 归到该蓝图。阶段 run 不足 %d 条时只列观察。" % MIN_N, ""]
        rf = lambda d: "/".join(str(d[x]) for x in ("blocker", "major", "minor", "unresolved"))
        L += table(["蓝图", "阶段（run 记录）", "未记录的阶段", "评审轮数合计", "blocker/major/minor/未解决", "待确认"],
                   [[b["blueprint"] or "（未归入蓝图）", "、".join(x["stage"] for x in b["stages"]) or "-",
                     "、".join(b["missing_stages"]) or "-", b["review_rounds"], rf(b["review_findings"]),
                     b["open_assumptions"]] for b in stg["blueprints"]])
        if stg["by_stage"]:
            L += [""] + table(["阶段", "n", "评审轮数中位数", "blocker/major/minor/未解决", "待确认合计"],
                              [[x["stage"], x["n"], f(x["review_rounds_median"]), rf(x["review_findings"]),
                                x["open_assumptions"]] for x in stg["by_stage"]])
        L += ["", "缺失率（阶段 run %d 条）：" % stg["runs"] + "，".join(
            "%s %s" % (k, f(v, "p")) for k, v in stg["missing"].items())]
        L += ["- 观察：" + x for x in stg["observations"]]
    L += ["", "## 7. 信号", ""]
    L += ["- [%s] %s（n=%d）%s" % (s["scope"], s["message"], s["n"], sig_notes(s)) for s in rep["signals"]] or ["- 无"]
    sup = rep.get("suppressed_signals") or []
    if sup:
        fs = sorted({s["data_field"] for s in sup})
        L += ["", "另有 %d 条信号因关键字段覆盖率 < 50%% 未输出（%s）：先补齐这些字段的记录。" % (len(sup), "、".join(fs))]
    return "\n".join(L) + "\n"


# ---------- anonymized export (whitelist only; anything not listed is dropped) ----------
ENUMS = {
    "kind": {"code", "docs", "research", "review", "config"},
    "risk": {"low", "med", "high"},
    "tier": {"T0", "T1", "T2", "T3", "T4"},
    "host": {"claude-code", "codex", "dsh", "opencode", "cursor", "antigravity", "other"},
    "channel": {"A", "B", "C", "D", "W", "F", "main"},
    "verify_level": {"doc", "code", "high", "e2e"},
    "review_outcome": {"pass", "pass_with_fixes", "rework", "failed"},
}
SEVERITY = {"none", "minor", "major"}
EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"}
TOKEN_RE = re.compile(r"^[A-Za-z0-9._:/@+-]{1,64}$")  # model / effort names
TASK_NUMS = ("tier_score", "est_min", "actual_min", "tokens", "cost_usd", "attempts", "handoffs",
             "derived_tasks", "checkpoints", "user_corrections",
             "units_planned", "units_actual", "unit_min_est", "overhead_min", "test_min", "rework_rounds",
             "review_wait_min", "review_rounds")
TASK_BOOLS = ("user_manual_adjust", "scope_violation", "drift", "verify_pass", "resplit")
RUN_NUMS = ("wall_min", "critical_path_min", "tasks", "max_concurrency", "throttle_events",
            "autonomy_stops", "decisions", "standing_seq", "recommended_next", "concurrency_limit",
            "target_shard_min", "reserved_slots", "max_overhead_ratio")
TASK_TYPES = {"patrol", "dev", "docs", "test", "research", "review", "config", "code", "*"}
RUN_BOOLS = ("integration_pass", "from_recommendation")


def anon_id(rid):
    return "r-" + hashlib.sha256(("hq-anon:" + rid).encode("utf-8")).hexdigest()[:10]


def a_enum(k, v):
    return None if v is None else (v if isinstance(v, str) and v in ENUMS[k] else "other")


def a_set(v, allowed):
    """Enum value from a closed set; anything else (incl. lists / dicts) becomes "other"."""
    return None if v is None else (v if isinstance(v, str) and v in allowed else "other")


def a_token(v):
    return None if v is None else (v if isinstance(v, str) and TOKEN_RE.match(v) else "other")


# only vendor-shaped model names leave the machine ("claude-opus-4-5", "gpt-5.1-codex", "o3", "codex:gpt-5.2");
# a free-form string that merely fits TOKEN_RE could be a pasted secret
MODEL_RE = re.compile(
    r"^(?:[a-z][a-z0-9_-]{0,15}:)?(?:"
    r"(?:claude-|gpt-|o\d|gemini-|deepseek|kimi|haiku|sonnet|opus|codex)[a-z0-9._-]{0,40}"
    r"|flash_lite|flash|pro)$",
    re.I,
)
ASSIST_NAMES = {"codex", "kimi", "claude", "opencode", "cursor", "dsh", "antigravity"}


def a_model(v):
    return None if v is None else (v if isinstance(v, str) and len(v) <= 64 and MODEL_RE.match(v)
                                   and not re.search(r"[A-Za-z0-9]{24,}", v) else "other")


def a_assist(v):
    return None if v is None else (v if isinstance(v, str) and v in ASSIST_NAMES else "other")


def a_bool(v):
    return v if isinstance(v, bool) else None


def a_date(v):
    d = parse_ts(v)
    return d.strftime("%Y-%m-%d") if d else None


def anon_task(t, rid, idx, idmap=None):
    """idmap: original task_id -> anonymized task_id of the same run (for found_issues.origin_task_id)."""
    o = {"type": "task", "run_id": rid, "task_id": "t%d" % idx}
    for k in ENUMS:
        if k in t:
            o[k] = a_enum(k, t[k])
    if "plan_tier" in t:
        o["plan_tier"] = a_enum("tier", t["plan_tier"])
    for k in ("chain", "fixes_task"):
        if isinstance(t.get(k), str):
            o[k] = (idmap or {}).get(t[k])
    if "model" in t:
        o["model"] = a_model(t["model"])
    if "assist" in t:
        o["assist"] = a_assist(t["assist"])
    if "effort" in t:
        o["effort"] = a_set(t["effort"], EFFORTS)
    for k in TASK_NUMS:
        if k in t:
            o[k] = num(t[k])
    for k in TASK_BOOLS:
        if k in t:
            o[k] = a_bool(t[k])
    if t.get("verify_pass") == "partial":
        o["verify_pass"] = "partial"
    if isinstance(t.get("found_issues"), list):  # severity/stage enum + origin mapped to this run's sequence ids
        fi_out = []
        for x in found_issues(t):
            item = {"severity": a_set(x.get("severity"), ("minor", "major")),
                    "origin_task_id": (idmap or {}).get(x.get("origin_task_id"))
                    if isinstance(x.get("origin_task_id"), str) and x.get("origin_task_id") != t.get("task_id")
                    else None}  # self-reference → unattributed, as in attribute()
            if "stage" in x:
                item["stage"] = a_set(x.get("stage"), FOUND_ISSUE_STAGES)
            fi_out.append(item)
        o["found_issues"] = fi_out
    if isinstance(t.get("followups"), list):  # counts only: desc dropped, fixed_in reduced to fixed / open
        o["followups"] = [{"fixed_in": "fixed" if fixed(x) else None} for x in t["followups"] if isinstance(x, dict)]
    if "verify_evidence" in t:  # keep only whether evidence was given
        o["verify_evidence"] = "[redacted]" if t["verify_evidence"] else ""
    if isinstance(t.get("issues"), dict):
        i = t["issues"]
        o["issues"] = {k: num(i.get(k)) for k in ("review", "integration", "user")}
        sm = i.get("severity_max")
        o["issues"]["severity_max"] = sm if isinstance(sm, str) and sm in SEVERITY else None
        if isinstance(i.get("severity_by_stage"), dict):
            o["issues"]["severity_by_stage"] = {k: a_set(i["severity_by_stage"].get(k), SEVERITY)
                                                for k in STAGES if k in i["severity_by_stage"]}
    if "flags" in t or "notes" in t:
        fl = []
        for x in task_flags(t):  # known rule markers only; unknown suffixes collapse to "<prefix>:other"
            x = export_flag(x)
            if x and x not in fl:
                fl.append(x)
        if fl:
            o["flags"] = fl
    if isinstance(t.get("score"), dict):  # only the integers 0/1/2 per dimension survive
        o["score"] = {d: score_val(t, d) for d in SCORE_DIMS}
    if isinstance(t.get("independent_review"), dict):
        r = t["independent_review"]
        o["independent_review"] = {"ran": a_bool(r.get("ran")),
                                   "trigger": a_set(r.get("trigger"), IR_TRIGGERS),
                                   "findings": num(r.get("findings")), "major": num(r.get("major"))}
    if "severity_by_round" in t:  # structure only: well-formed values survive, anything else is dropped to null
        sbr = parse_sbr(t["severity_by_round"])
        o["severity_by_round"] = ">".join("".join("%s%d" % (k, d[k]) for k in "CHML" if d[k]) or "0" for d in sbr) if sbr else None
    if "test_scope" in t:
        o["test_scope"] = t["test_scope"] if isinstance(t["test_scope"], str) and t["test_scope"] in ("related", "full") else None
    if "task_type" in t:
        o["task_type"] = a_set(t["task_type"], TASK_TYPES)
    if "shard_group" in t:
        o["shard_group"] = "g" if isinstance(t["shard_group"], str) else None
    if isinstance(t.get("dispatch_attempts"), list):  # numbers and closed sets only
        o["dispatch_attempts"] = [{
            "attempt": num(x.get("attempt")), "model": a_model(x.get("model")), "effort": a_set(x.get("effort"), EFFORTS),
            "est_min": num(x.get("est_min")), "minutes": num(x.get("minutes")), "status": a_set(x.get("status"), {"DONE", "PARTIAL", "FAILED"}),
            "decision": a_set(x.get("decision"), {"accept", "rework", "abandon", "cancel"}), "self_review_rounds": num(x.get("self_review_rounds"))}
            for x in t["dispatch_attempts"] if isinstance(x, dict)]
    if isinstance(t.get("model_changes"), list):
        cfg = lambda v: "/".join((str(a_model(v.rpartition("/")[0])), str(a_set(v.rpartition("/")[2], EFFORTS)))) if isinstance(v, str) else None
        o["model_changes"] = [{"from": cfg(c.get("from")), "to": cfg(c.get("to"))} for c in t["model_changes"] if isinstance(c, dict)]
    if isinstance(t.get("tier_changes"), list):
        o["tier_changes"] = [{"from": a_enum("tier", c.get("from")), "to": a_enum("tier", c.get("to"))}
                             if isinstance(c, dict) else {} for c in t["tier_changes"]]
    return o


def anon_run(r, rid, idmap=None):
    """idmap: original task_id -> anonymized task_id of the same run (for capability_gaps.task_id)."""
    o = {"type": "run", "run_id": rid}
    if "host" in r:
        o["host"] = a_enum("host", r["host"])
    for k in ("started_at", "ended_at"):
        if k in r:
            o[k] = a_date(r[k])
    for k in RUN_NUMS:
        if k in r:
            o[k] = num(r[k])
    for k in RUN_BOOLS:
        if k in r:
            o[k] = a_bool(r[k])
    for k in ("plugin_version_at_start", "plugin_version"):
        v = r.get(k)
        if v is not None:  # empty string stays empty-ish (null) so run_version still falls back like on raw data
            o[k] = None if isinstance(v, str) and not v.strip() else (vnorm(v) or "other")
    if isinstance(r.get("capability_gaps"), list):  # closed enums + booleans; task_id becomes this run's sequence id
        o["capability_gaps"] = [
            {"kind": a_set(g.get("kind"), GAP_KINDS),
             "task_id": (idmap or {}).get(g.get("task_id")) if isinstance(g.get("task_id"), str) else None,
             "remedy": a_set(g.get("remedy"), GAP_REMEDIES), "resolved_by": a_set(g.get("resolved_by"), GAP_RESOLVED),
             "degraded": a_bool(g.get("degraded")), "user_accepted": a_bool(g.get("user_accepted"))}
            for g in r["capability_gaps"] if isinstance(g, dict)]
    return o


def anon_merge(m, rid):
    o = {"type": "merge", "run_id": rid,
         "shards_n": len(m["shards"]) if isinstance(m.get("shards"), list) else num(m.get("shards_n"))}
    for k in ("group_seq", "verify_runs", "full_test_min", "wait_min", "conflicts_n"):
        if k in m:
            o[k] = num(m[k])
    for k in ("full_test", "pass"):
        if k in m:
            o[k] = a_bool(m[k])
    return o


def anonymize(runs):
    out, idmaps, resolve = {}, {}, origin_resolver(runs)
    for rid, r in runs.items():
        idmaps[rid] = {}
        for i, t in enumerate(r["tasks"]):
            if isinstance(t.get("task_id"), str) and t["task_id"]:
                idmaps[rid].setdefault(t["task_id"], "t%d" % (i + 1))
    for rid, r in runs.items():
        h, idmap = anon_id(rid), dict(idmaps[rid])
        for oid in [o for t in r["tasks"] for o in [t.get("chain"), t.get("fixes_task")] + [x.get("origin_task_id") for x in found_issues(t)]]:
            got = resolve(rid, oid)
            if isinstance(got, tuple) and oid not in idmap:  # an origin in another run keeps pointing there
                there = idmaps[got[0]][got[1]["task_id"]]
                idmap[oid] = there if got[0] == rid else "%s/%s" % (anon_id(got[0]), there)
        out[h] = {"run": anon_run(r["run"], h, idmap) if r["run"] else None,
                  "tasks": [anon_task(t, h, i + 1, idmap) for i, t in enumerate(r["tasks"])],
                  "merges": [anon_merge(m, h) for m in r.get("merges") or []],
                  # how many lines were quarantined and why; files, lines, field names and task ids stay home
                  "quarantine": [{"kind": q["kind"], "type": q["type"], "task_id": None}
                                 for q in r.get("quarantine") or [] if q.get("kind") in ("partial", "conflict")
                                 and q.get("type") in ("task", "run", "merge")]}
    return out


def export_anon(runs, corrupt, raw):
    ar = anonymize(runs)
    versions = sorted({(r["run"] or {}).get(k) for r in ar.values()
                       for k in ("plugin_version", "plugin_version_at_start")} - {None})
    o = {"format": "hq-anon/v1", "schema": "v1", "plugin_versions": versions,
         "note": "Whitelisted enum/number/boolean fields only; free text, project and goal removed; "
                 "run ids hashed; timestamps cut to dates. Without project, standing batches of different "
                 "projects may be paired in summary.recommendations.",
         "summary": build(ar, corrupt)}
    if raw:
        o["records"] = [x for r in ar.values() for x in ([r["run"]] if r["run"] else []) + r["tasks"]
                        + r["merges"]]
    return o


# ---------- --check-run: validate one run's records (read-only); --fill-version / --start-run write versions ----------
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NESTED_KEYS = {
    "issues": {"review", "integration", "user", "severity_max", "severity_by_stage"},
    "independent_review": {"ran", "trigger", "findings", "major", "reviewer"},
    "score": set(SCORE_DIMS),
    # S2 (wave 1): the separate delivery facts record.py writes
    "delivery": {"exited", "committed", "claimed", "accepted", "integrated", "items_done", "items_remaining"},
}
LIST_KEYS = {  # list fields whose items are objects with a closed set of keys
    "found_issues": {"severity", "origin_task_id", "stage"},
    "followups": {"desc", "fixed_in"},
    "tier_changes": {"from", "to", "reason"},
    "model_changes": {"from", "to", "reason"},
    "dispatch_attempts": {"attempt", "model", "effort", "est_min", "minutes", "status", "decision", "self_review_rounds"},
    "capability_gaps": {"kind", "task_id", "remedy", "resolved_by", "degraded", "user_accepted"},
    "assist_disabled": {"profile", "reason"},
}
RUN_VERSION_KEYS = ("plugin_version_at_start", "plugin_version")


def installed_version(root=None):
    """(version, source file) of the installed plugin: .hq-install.json next to SKILL.md (install.sh copies),
    else .claude-plugin/plugin.json two levels up (plugin installs and the repository itself),
    else non-dotfile fallbacks for sync channels that strip dotfiles (e.g. Antigravity update_skill):
    <root>/VERSION, then <root>/SKILL.md YAML frontmatter `version:`. root: a skill directory, SKILL_DIR by default."""
    root = root or SKILL_DIR
    for path in (os.path.join(root, ".hq-install.json"),
                 os.path.join(root, "..", "..", ".claude-plugin", "plugin.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                v = json.load(fh).get("version")
        except (OSError, ValueError, AttributeError):
            continue
        if vnorm(v):
            return vnorm(v), os.path.normpath(path)
    ver_file = os.path.join(root, "VERSION")
    try:
        with open(ver_file, encoding="utf-8") as fh:
            for line in fh:
                s = line.strip()
                if s:
                    if vnorm(s):
                        return vnorm(s), os.path.normpath(ver_file)
                    break
    except OSError:
        pass
    skill_md = os.path.join(root, "SKILL.md")
    try:
        with open(skill_md, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        lines = []
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            m = re.match(r"^\s*version\s*:\s*['\"]?([^'\"#\n]+?)['\"]?\s*(?:#.*)?$", line)
            if m and vnorm(m.group(1)):
                return vnorm(m.group(1)), os.path.normpath(skill_md)
    return None, None


SKILL_HOMES = (".claude/skills", ".agents/skills", ".codex/skills", ".dsh/skills", ".opencode/skills", ".cursor/skills",
               ".config/opencode/skills", ".gemini/skills", ".gemini/config/skills")


def other_copies(ver):
    """[(directory, version)] of the hq copies in the current project and the home directory whose version is not
    `ver`. A session may load any of them, so the version a run records depends on whose script it happened to call."""
    out, seen = [], {os.path.realpath(SKILL_DIR)}
    for base in (os.getcwd(), os.path.expanduser("~")):
        for h in SKILL_HOMES:
            d = os.path.join(base, *h.split("/"), "hq")
            if os.path.realpath(d) in seen or not os.path.isfile(os.path.join(d, "SKILL.md")):
                continue
            seen.add(os.path.realpath(d))
            v = installed_version(d)[0]
            if v and v != ver:
                out.append((d, v))
    return out


def _atomic_rewrite(path, data, seen):
    """Replace `path` with `data` (bytes) through a temp file in the same directory and os.replace, so a crash or
    a failed write never leaves a truncated file. `seen` is the os.stat() taken when the file was read: when the
    file changed since (another session appended a line), nothing is replaced. Returns an error text or None."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)), prefix="." + os.path.basename(path) + ".",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, seen.st_mode & 0o7777)
        now = os.stat(path)
        if (now.st_ino, now.st_size, now.st_mtime_ns) != (seen.st_ino, seen.st_size, seen.st_mtime_ns):
            raise OSError("文件在读取之后被改动（可能有会话正在追加记录）")
        os.replace(tmp, path)
    except BaseException as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        if isinstance(e, OSError):
            return str(e)
        raise
    return None


def fill_run_version(files, rid, version):
    """--fill-version V: write V into the run line of `rid` where plugin_version / plugin_version_at_start is
    missing or does not parse as X.Y.Z. Explicit and per run: the caller states the version the run was executed
    under (the script never takes the installed version for a run that is not just starting). It never overwrites
    a recorded version, never copies one field into the other, and refuses a V that contradicts what the line
    records (a start version later than plugin_version, a produced version earlier than the start version).
    Only the run line is re-serialized; every other line is written back byte for byte, atomically.
    Returns (filled {key: version}, notes [why something was not filled], error)."""
    ver, vt = vnorm(version), vtuple(version)
    filled, notes = {}, []
    for path in files:
        stem = os.path.splitext(os.path.basename(path))[0]
        try:
            seen = os.stat(path)
            with open(path, "rb") as fh:
                lines = fh.read().splitlines(keepends=True)
        except OSError as e:
            return filled, notes, "读不了 %s：%s" % (path, e)
        hits = []
        for i, line in enumerate(lines):
            try:
                rec = json.loads(line.decode("utf-8"))
            except ValueError:  # not JSON, or not UTF-8: left as it is
                continue
            if not isinstance(rec, dict) or rec.get("type") != "run":
                continue
            r = rec.get("run_id")
            if (r if isinstance(r, str) and r else stem) == rid:
                hits.append((i, rec))
        if not hits:
            continue
        if len(hits) > 1:
            notes.append("%s 里 run %s 有 %d 条 run 行：先合成一条完整的 run 行再补版本，没有写入" % (path, rid, len(hits)))
            continue
        i, rec = hits[0]
        a, p = vtuple(rec.get("plugin_version_at_start")), vtuple(rec.get("plugin_version"))
        todo = {}
        if a is None and p is None:
            todo = {"plugin_version_at_start": ver, "plugin_version": ver}
        elif a is None:
            if vt > p:
                notes.append("run 行已记 plugin_version=%s，早于要补的起始版本 %s：来源不确定，不补 plugin_version_at_start"
                             "（报告仍按 plugin_version 归组）" % (vnorm(rec["plugin_version"]), ver))
            else:
                todo = {"plugin_version_at_start": ver}
        elif p is None:
            if vt < a:
                notes.append("run 行已记 plugin_version_at_start=%s，晚于要补的 %s：来源不确定，不补 plugin_version"
                             % (vnorm(rec["plugin_version_at_start"]), ver))
            else:
                todo = {"plugin_version": ver}
        if not todo:
            continue
        rec.update(todo)
        eol = b"\r\n" if lines[i].endswith(b"\r\n") else b"\n" if lines[i].endswith(b"\n") else b""
        lines[i] = json.dumps(rec, ensure_ascii=False).encode("utf-8") + eol
        err = _atomic_rewrite(path, b"".join(lines), seen)
        if err:
            return filled, notes, "没有写入 %s：%s；原文件未改动，重跑一次" % (path, err)
        filled.update(todo)
    return filled, notes, None


RUN_ID_BAD = re.compile(r"[/\\\x00-\x1f]")


def valid_run_id(rid):
    """A run id names its file (<run_id>.jsonl): no path separators or control characters, not "." / ".."."""
    return bool(rid) and rid not in (".", "..") and not RUN_ID_BAD.search(rid)


def start_run(directory, rid):
    """--start-run RUN_ID: called when a batch starts, before any record of it exists. Appends the run's start
    line (started_at = now, plugin_version_at_start = the installed version) to <directory>/<rid>.jsonl. This is
    the only moment the installed version is known to be the version the run starts under, so it is the only
    place the script takes it. Refuses a run that already has records."""
    ver, src = installed_version()
    path = os.path.join(directory, rid + ".jsonl")
    res = {"run_id": rid, "ok": False, "file": path, "written": None, "version_source": src, "problems": [],
           "warnings": []}
    if not ver:
        res["problems"].append("找不到已安装版本（%s/.hq-install.json、.claude-plugin/plugin.json、VERSION 或 SKILL.md frontmatter），没有写入" % SKILL_DIR)
        return res
    try:
        os.makedirs(directory, exist_ok=True)
        runs, _ = load(collect_files([directory]))
        if any(r.get("rid", k) == rid for k, r in runs.items()) or (os.path.exists(path) and os.path.getsize(path) > 0):
            res["problems"].append("run %s 已有记录：起始版本只在一批开始、还没有任何记录时写，现在写就成了猜；没有写入"
                                   "（确实知道它在哪个版本下运行，用 --check-run %s --fill-version <版本>）" % (rid, rid))
            return res
        rec = {"type": "run", "run_id": rid, "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "plugin_version_at_start": ver}
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as e:
        res["problems"].append("没有写入 %s：%s" % (path, e))
        return res
    res["open_runs"] = sorted(r.get("rid", k) for k, r in runs.items() if r["tasks"]
                              and not any((r["run"] or {}).get(x) is not None for x in ("ended_at", "integration_pass")))
    close = [x for x in res["open_runs"] if os.path.isfile(os.path.join(directory, x + ".tasks.json"))]
    if close:
        res["warnings"].append("%d 个旧 run 有任务记录但没有收口（还在跑的不用管）：%s"
                               % (len(close), "；".join("python3 %s close --runs %s --run %s --file <run 判断.json>"
                                                       % (os.path.join(SKILL_DIR, "scripts", "record.py"), directory, x) for x in close)))
    bare = [x for x in res["open_runs"] if x not in close]
    if bare:
        res["warnings"].append("%d 个旧 run 没有收口，也没有登记表，close 用不了：%s。按 metrics-schema.md“run 记录”补一条 run 行"
                               % (len(bare), "、".join(bare)))
    copies = other_copies(ver)
    if copies:
        res["warnings"].append("这次记的版本是 %s（%s），但还有别的 hq 副本版本不同：%s。规则按哪份执行，版本就该记哪份，否则按版本"
                               "的对比会归错；先把各份同步到同一版本（/hq --update）"
                               % (ver, SKILL_DIR, "、".join("%s 是 %s" % c for c in copies)))
    return dict(res, ok=True, written=rec)


def render_start_run(res):
    L = ["# run %s 开始记录" % res["run_id"], ""]
    if res["written"]:
        w = res["written"]
        L += ["- 已写入 %s：started_at=%s、plugin_version_at_start=%s（已安装版本，来源 %s）"
              % (res["file"], w["started_at"], w["plugin_version_at_start"], res["version_source"]),
              "- 收尾时把其余字段补进这一行，或追加一条带上这两个字段的完整 run 行；plugin_version（运行产出的版本）收尾时填"]
    L += ["- " + x for x in res["problems"]] + ["- 提醒：" + x for x in res["warnings"]]
    L += ["", "结论：%s" % ("已记录" if res["ok"] else "未写入")]
    return "\n".join(L) + "\n"


def parse_task_ids(v):
    """--task-ids: 'a,b,c', or '@FILE' (ids separated by commas / whitespace / newlines, '#' starts a comment;
    a JSON array of strings also works). Raises ValueError when nothing usable is given."""
    text = v
    if v.startswith("@"):
        try:
            with open(v[1:], encoding="utf-8") as fh:
                text = fh.read()
        except OSError as e:
            raise ValueError("cannot read %s: %s" % (v[1:], e))
        if text.lstrip().startswith("["):
            try:
                arr = json.loads(text)
            except ValueError as e:
                raise ValueError("%s is not a JSON array: %s" % (v[1:], e))
            ids = [x.strip() for x in arr if isinstance(x, str) and x.strip()] if isinstance(arr, list) else []
            if not ids or len(ids) != len(arr):
                raise ValueError("%s: expected a JSON array of non-empty strings" % v[1:])
            return ids
        text = "\n".join(line.split("#", 1)[0] for line in text.splitlines())
    ids = [x for x in re.split(r"[,\s]+", text) if x]
    if not ids:
        raise ValueError("no task ids given")
    return ids


# --check-run type and range table (C4 of the 2026-12-15 review: booleans written as strings, negative counts and the
# like used to pass). null / missing is always allowed. Enums keep their own checks below.
#   bool: true/false; int0 / int1: a whole number >= 0 / >= 1 (not a boolean); num0: a number >= 0;
#   str: text; ts: an ISO 8601 time; strs: a list of strings; score10: a whole number 0-10
TASK_FIELD_TYPES = {
    "run_id": "str", "task_id": "str", "title": "str", "project": "str", "model": "str", "effort": "str",
    "drift_note": "str", "verify_evidence": "str", "notes": "str", "assist": "str", "shard_group": "str",
    "task_type": "str", "resplit_from": "str",
    "tier_score": "score10", "tokens": "int0", "tokens_incl_cache_read": "int0", "attempts": "int1",
    "handoffs": "int0", "derived_tasks": "int0", "checkpoints": "int0", "user_corrections": "int0",
    "units_planned": "int0", "units_actual": "int0", "rework_rounds": "int0",
    "est_min": "num0", "actual_min": "num0", "cost_usd": "num0", "unit_min_est": "num0", "overhead_min": "num0",
    "test_min": "num0", "review_wait_min": "num0",
    "user_manual_adjust": "bool", "scope_violation": "bool", "drift": "bool", "resplit": "bool",
    "flags": "strs", "chain": "str", "fixes_task": "str", "cost_missing_reason": "str", "revised_at": "ts", "dispatched_at": "ts", "finished_at": "ts",
}
RUN_FIELD_TYPES = {
    "run_id": "str", "project": "str", "goal": "str", "plugin_version": "str", "plugin_version_at_start": "str",
    "started_at": "ts", "ended_at": "ts",
    "wall_min": "num0", "critical_path_min": "num0", "target_shard_min": "num0", "max_overhead_ratio": "num0",
    "tasks": "int0", "max_concurrency": "int0", "throttle_events": "int0", "autonomy_stops": "int0",
    "decisions": "int0", "standing_seq": "int0", "recommended_next": "int0", "concurrency_limit": "int0",
    "reserved_slots": "int0",
    "integration_pass": "bool", "from_recommendation": "bool", "cancelled_tasks": "strs", "handed_off_tasks": "strs",
}
MERGE_FIELD_TYPES = {
    "run_id": "str", "batch_id": "str", "group_seq": "int0", "shards_n": "int0", "verify_runs": "int0",
    "full_test": "bool", "full_test_min": "num0", "pass": "bool", "wait_min": "num0", "shards": "strs",
}
TYPE_TEXT = {"bool": "布尔（true/false）", "int0": "≥ 0 的整数", "int1": "≥ 1 的整数", "num0": "≥ 0 的数字",
             "str": "字符串", "ts": "ISO 8601 时间（如 2026-12-01T10:00:00Z）", "strs": "字符串数组",
             "score10": "0–10 的整数"}
FUTURE_SLACK = timedelta(days=1)


def _type_ok(v, kind):
    if v is None:
        return True
    if kind == "bool":
        return isinstance(v, bool)
    if kind == "str":
        return isinstance(v, str)
    if kind == "strs":
        return isinstance(v, list) and all(isinstance(x, str) for x in v)
    if kind == "ts":
        d = parse_ts(v)
        return d is not None and d <= datetime.now(timezone.utc) + FUTURE_SLACK
    x = num(v)
    if x is None or x < 0:
        return False
    if kind == "num0":
        return True
    whole = float(x).is_integer()
    return whole and (x >= 1 if kind == "int1" else x <= 10 if kind == "score10" else True)


def _type_problems(where, rec, types, pre=""):
    out = []
    for k, kind in types.items():
        if k in rec and not _type_ok(rec[k], kind):
            d = parse_ts(rec[k]) if kind == "ts" else None
            out.append("%s %s%s=%s %s" % (where, pre, k, json.dumps(rec[k], ensure_ascii=False),
                                          "是将来的时间" if d else "应是" + TYPE_TEXT[kind]))
    return out


def _enum_problem(where, key, v, allowed):
    if v is None or (isinstance(v, str) and v in allowed):
        return []
    return ["%s %s=%s 不在取值表内（%s）" % (where, key, json.dumps(v, ensure_ascii=False), "/".join(sorted(allowed)))]


def _shape_problems(where, rec):
    out = []
    for k, keys in NESTED_KEYS.items():
        v = rec.get(k)
        if v is None:
            continue
        if not isinstance(v, dict):
            out.append("%s %s 应是对象" % (where, k))
            continue
        out += ["%s 未知键 %s.%s" % (where, k, x) for x in sorted(set(v) - keys)]
    for k, keys in LIST_KEYS.items():
        v = rec.get(k)
        if v is None:
            continue
        if not isinstance(v, list):
            out.append("%s %s 应是列表" % (where, k))
            continue
        for j, it in enumerate(v):
            if not isinstance(it, dict):
                out.append("%s %s[%d] 应是对象" % (where, k, j))
                continue
            out += ["%s 未知键 %s[].%s" % (where, k, x) for x in sorted(set(it) - keys)]
    return out


def undelivered(t):
    """An aborted task that handed in nothing (no_changes, never committed or claimed): there was nothing to review.
    Only a task honestly recorded as failed counts; anything delivered still needs its review."""
    dl = t.get("delivery") if isinstance(t.get("delivery"), dict) else {}
    sent = any(x.get("status") in ("DONE", "PARTIAL") for x in _dicts(t.get("dispatch_attempts")))
    return (t.get("review_outcome") == "failed" and t.get("verify_pass") is False and dl.get("claimed") is None and not sent
            and dl.get("accepted") is not True and (dl.get("committed") in (None, "none") or dl.get("committed") is False))


def judgement_problems(t):
    """Judgement fields a finished task must carry (record.py finish and close): left out, they read as "no problem"."""
    where = "[task %s]" % t.get("task_id")
    i = t.get("issues") if isinstance(t.get("issues"), dict) else {}
    lack = [k for k in ("drift", "user_corrections") if t.get(k) is None]
    if any(i.get(k) is None for k in STAGES + ("severity_max",)):
        lack.insert(0, "issues（review/integration/user 和 severity_max 四项）")
    out = ["%s 缺 %s：没有问题也要写明（issues 各项 0 和 none、drift=false、user_corrections=0）" % (where, "、".join(lack))] if lack else []
    fn, rv = num((ir_rec(t) or {}).get("findings")), num(i.get("review"))
    if not is_review(t) and fn is not None and rv is not None and rv < fn:
        out.append("%s issues.review=%s 小于 independent_review.findings=%s：审核发现的都要计入 issues.review" % (where, f(rv), f(fn)))
    return out


def check_task(t):
    where = "[task %s]" % (t.get("task_id") if isinstance(t.get("task_id"), str) else "?")
    out = _shape_problems(where, t)
    for k in ("kind", "risk", "tier", "host", "channel", "verify_level", "review_outcome"):
        out += _enum_problem(where, k, t.get(k), ENUMS[k])
    out += _enum_problem(where, "plan_tier", t.get("plan_tier"), ENUMS["tier"])
    vp = t.get("verify_pass")
    if vp is not None and not isinstance(vp, bool) and vp != "partial":
        out.append("%s verify_pass=%s 只能是布尔或 \"partial\"" % (where, json.dumps(vp, ensure_ascii=False)))
    i = t.get("issues") if isinstance(t.get("issues"), dict) else {}
    out += _enum_problem(where, "issues.severity_max", i.get("severity_max"), SEVERITY)
    ir = t.get("independent_review") if isinstance(t.get("independent_review"), dict) else {}
    out += _enum_problem(where, "independent_review.trigger", ir.get("trigger"), set(IR_TRIGGERS))
    sc = t.get("score") if isinstance(t.get("score"), dict) else {}
    out += ["%s score.%s=%s 只能是 0/1/2" % (where, d, json.dumps(sc[d])) for d in SCORE_DIMS
            if sc.get(d) is not None and score_val(t, d) is None]
    for x in t.get("found_issues") if isinstance(t.get("found_issues"), list) else []:
        if isinstance(x, dict):
            out += _enum_problem(where, "found_issues[].severity", x.get("severity"), {"minor", "major"})
            out += _enum_problem(where, "found_issues[].stage", x.get("stage"), set(FOUND_ISSUE_STAGES))
    for x in t.get("tier_changes") if isinstance(t.get("tier_changes"), list) else []:
        if isinstance(x, dict):
            out += _enum_problem(where, "tier_changes[].from", x.get("from"), ENUMS["tier"])
            out += _enum_problem(where, "tier_changes[].to", x.get("to"), ENUMS["tier"])
    rr, sbr = t.get("review_rounds"), t.get("severity_by_round")
    rv = num(rr)
    if rr is not None and (rv is None or rv < 0 or not float(rv).is_integer()):
        out.append("%s review_rounds=%s 应是 ≥ 0 的整数" % (where, json.dumps(rr, ensure_ascii=False)))
    if sbr is not None:
        p = parse_sbr(sbr)
        if p is None:
            out.append("%s severity_by_round=%s 格式不对（每轮如 M2L5，轮间用 >，无问题写 0）" % (where, json.dumps(sbr, ensure_ascii=False)))
        elif rv is not None and float(rv).is_integer() and rv >= 0 and len(p) != int(rv):
            out.append("%s severity_by_round 有 %d 轮，review_rounds=%d" % (where, len(p), int(rv)))
    major = num(ir.get("major"))
    conflicts = review_conflicts(t)
    out += ["%s %s" % (where, text) for _, text in conflicts]
    if major and major > 0 and i.get("severity_max") != "major" and "issues.severity_max" not in dict(conflicts):
        out.append("%s independent_review.major=%s，issues.severity_max 却是 %s（应为 major）"
                   % (where, f(major), json.dumps(i.get("severity_max"), ensure_ascii=False)))
    # C4: types and ranges, nested counts, and cross-field rules
    if "task_id" not in t or not isinstance(t.get("task_id"), str) or not t["task_id"].strip():
        out.append("%s 没有 task_id（无法去重、无法核对，也归不了审核发现的问题）" % where)
    out += _type_problems(where, t, TASK_FIELD_TYPES)
    out += _type_problems(where, i, {k: "int0" for k in STAGES}, "issues.")
    out += _type_problems(where, ir, {"ran": "bool", "findings": "int0", "major": "int0", "reviewer": "str"}, "independent_review.")
    dl = t.get("delivery") if isinstance(t.get("delivery"), dict) else {}
    out += _type_problems(where, dl, {"exited": "bool", "accepted": "bool", "integrated": "bool",
                                      "items_done": "strs", "items_remaining": "strs"}, "delivery.")
    out += _enum_problem(where, "delivery.claimed", dl.get("claimed"), {"DONE", "PARTIAL"})
    cm = dl.get("committed")
    if cm is not None and cm is not False and not (isinstance(cm, str) and cm.strip()):
        out.append("%s delivery.committed=%s 应是提交号、\"none\"（无改动）或 false（没提交上）"
                   % (where, json.dumps(cm, ensure_ascii=False)))
    fn = num(ir.get("findings"))
    if major is not None and fn is not None and major > fn:
        out.append("%s independent_review.major=%s 大于 findings=%s" % (where, f(major), f(fn)))
    ss = i.get("severity_by_stage")
    if ss is not None:
        if not isinstance(ss, dict):
            out.append("%s issues.severity_by_stage 应是对象（{review, integration, user}）" % where)
        else:
            out += ["%s 未知键 issues.severity_by_stage.%s" % (where, k) for k in sorted(set(ss) - set(STAGES))]
            for k in STAGES:
                out += _enum_problem(where, "issues.severity_by_stage.%s" % k, ss.get(k), SEVERITY)
            worst = max((SEV_RANK[ss[k]] for k in STAGES if ss.get(k) in SEV_RANK), default=0)
            sm = i.get("severity_max")
            if sm in SEV_RANK and worst > SEV_RANK[sm]:
                out.append("%s issues.severity_by_stage 里有 %s，issues.severity_max 却是 %s"
                           % (where, [x for x, r in SEV_RANK.items() if r == worst][0], json.dumps(sm, ensure_ascii=False)))
            for k in STAGES:
                if ss.get(k) in ("minor", "major") and num(i.get(k)) == 0:
                    out.append("%s issues.severity_by_stage.%s=%s，issues.%s 却是 0" % (where, k, ss[k], k))
    vp, ev = t.get("verify_pass"), t.get("verify_evidence")
    if (vp is True or vp == "partial") and not (isinstance(ev, str) and ev.strip()):
        out.append("%s verify_pass=%s 但没有 verify_evidence：通过（或部分通过）要写验证证据，没做验证写 false"
                   % (where, json.dumps(vp, ensure_ascii=False)))
    if vp is False and t.get("review_outcome") in ("pass", "pass_with_fixes"):
        out.append("%s review_outcome=%s 但 verify_pass=false：验证没通过的任务不能审核通过" % (where, t["review_outcome"]))
    if undelivered(t) or is_review(t):       # 没有东西可审；审核任务自己不再派人审
        pass
    elif t.get("verify_level") == "high" and ir.get("ran") is not True:
        out.append("%s verify_level=high 的任务没有做独立审核（independent_review.ran 不是 true）" % where)
    elif ir.get("ran") is False:
        out.append("%s independent_review.ran=false：触发了独立审核却没做" % where)
    return out


def task_warnings(t, run):
    """Reminders that do not fail the check: rules whose trigger the record cannot fully show."""
    where = "[task %s]" % (t.get("task_id") if isinstance(t.get("task_id"), str) else "?")
    out = []
    ir = t.get("independent_review") if isinstance(t.get("independent_review"), dict) else {}
    if t.get("verify_level") != "high" and ir.get("ran") is not True and not undelivered(t):
        if t.get("risk") == "high":
            out.append("%s risk=high 而没有做独立审核：verify_level 不是 high 时按规则不强制，确认风险评估" % where)
        elif t.get("tier") in ("T3", "T4") and not ir:
            out.append("%s %s 任务没有 independent_review 记录（T3 及以上按规则要独立审核）" % (where, t["tier"]))
    vals = [score_val(t, d) for d in SCORE_DIMS]
    ts_ = num(t.get("tier_score"))
    if ts_ is not None and all(v is not None for v in vals) and ts_ != sum(vals):
        out.append("%s tier_score=%s 不等于 score 五维之和 %d" % (where, f(ts_), sum(vals)))
    a, w = num(t.get("actual_min")), num((run or {}).get("wall_min"))
    if t.get("channel") != "F" and a is not None and w and a > w:
        out.append("%s actual_min=%s 大于 run 的 wall_min=%s（actual_min 口径不对时报告会标数据矛盾）" % (where, f(a), f(w)))
    return out


def check_run_record(run, n_tasks):
    where = "[run]"
    out = _shape_problems(where, run)
    out += _enum_problem(where, "host", run.get("host"), ENUMS["host"])
    out += _type_problems(where, run, RUN_FIELD_TYPES)
    a, b = parse_ts(run.get("started_at")), parse_ts(run.get("ended_at"))
    if a and b and b < a:
        out.append("%s ended_at 早于 started_at" % where)
    for j, x in enumerate(run.get("capability_gaps") if isinstance(run.get("capability_gaps"), list) else []):
        if isinstance(x, dict):
            for k, allowed in (("kind", GAP_KINDS), ("remedy", GAP_REMEDIES), ("resolved_by", GAP_RESOLVED)):
                out += _enum_problem(where, "capability_gaps[].%s" % k, x.get(k), set(allowed))
            out += _type_problems(where, x, {"degraded": "bool", "user_accepted": "bool", "task_id": "str"},
                                  "capability_gaps[%d]." % j)
    tn = num(run.get("tasks"))
    if tn is None or tn != n_tasks:
        out.append("%s tasks=%s，实际 task 行 %d 条" % (where, json.dumps(run.get("tasks"), ensure_ascii=False), n_tasks))
    return out


def check_merge(m):
    where = "[merge %s]" % (f(m["group_seq"], "d") if num(m.get("group_seq")) is not None else "?")
    return _type_problems(where, m, MERGE_FIELD_TYPES)


def reference_findings(r, resolve=None):
    """(problems, warnings) for references between the records of one run: found_issues[].origin_task_id,
    resplit_from, capability_gaps[].task_id and merge shards must name a task of this run (A-05: an origin that was
    never recorded used to vanish from every major count). resolve(oid): finds origins in other runs; an origin there
    that was not read, or a handed-off task its next run has not recorded yet, only produces a reminder."""
    ids = {t["task_id"] for t in r["tasks"] if isinstance(t.get("task_id"), str) and t["task_id"]}
    show = lambda v: json.dumps(v, ensure_ascii=False)
    probs, warns = [], []
    for t in r["tasks"]:
        tid = t.get("task_id") if isinstance(t.get("task_id"), str) else None
        where = "[task %s]" % (tid or "?")
        for j, x in enumerate(t.get("found_issues") if isinstance(t.get("found_issues"), list) else []):
            if not isinstance(x, dict):
                continue
            o = x.get("origin_task_id")
            if o is None or o == "":
                warns.append("%s found_issues[%d] 没有 origin_task_id：这个%s问题归不到来源任务"
                             % (where, j, " major " if x.get("severity") == "major" else ""))
            elif isinstance(o, str) and o not in ids and resolve and resolve(o):
                pass
            elif isinstance(o, str) and o not in ids and o in handed_off(r):
                warns.append("%s found_issues[%d].origin_task_id=%s 已交给下一批：下一批收尾后才归得到来源" % (where, j, show(o)))
            elif isinstance(o, str) and o not in ids and "/" in o and not any(o.startswith(x[1] + "/") for x in r.get("known") or ()):
                warns.append("%s found_issues[%d].origin_task_id=%s 指向别的 run，这次读到的记录里没有它，没有核对" % (where, j, show(o)))
            elif not isinstance(o, str) or o not in ids:
                probs.append("%s found_issues[%d].origin_task_id=%s 不是本 run 记录里的任务：补上来源任务的 task 行，"
                             "或改正编号" % (where, j, show(o)))
            elif o == tid:
                probs.append("%s found_issues[%d].origin_task_id=%s 指向审核任务自己：写引入问题的那个任务"
                             % (where, j, show(o)))
        rf = t.get("resplit_from")
        if rf is not None and (not isinstance(rf, str) or rf not in ids):
            probs.append("%s resplit_from=%s 不是本 run 记录里的任务" % (where, show(rf)))
    run = r["run"] or {}
    for j, x in enumerate(run.get("capability_gaps") if isinstance(run.get("capability_gaps"), list) else []):
        if isinstance(x, dict) and x.get("task_id") is not None and x.get("task_id") not in ids:
            probs.append("[run] capability_gaps[%d].task_id=%s 不是本 run 记录里的任务（影响整批写 null）" % (j, show(x["task_id"])))
    for m in r.get("merges") or []:
        bad = [x for x in m.get("shards") if x not in ids] if isinstance(m.get("shards"), list) else []
        if bad:
            probs.append("[merge %s] shards 里的 %s 不是本 run 记录里的任务"
                         % (f(m["group_seq"], "d") if num(m.get("group_seq")) is not None else "?", show(bad)))
    return probs, warns


def stray_records(files, rid):
    """Lines of run `rid` that load() skips because their type is not task/run/merge: a misspelled type
    ("Task") or none at all (A-05: such a line silently left the statistics). Old "monitor" lines and other
    explicit types are ignored by design and not listed."""
    out = []
    for path in files:
        stem = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding="utf-8", errors="replace") as fh:
            for ln, line in enumerate(fh, 1):
                try:
                    rec = json.loads(line) if line.strip() else None
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                r = rec.get("run_id") if isinstance(rec.get("run_id"), str) and rec.get("run_id") else stem
                t = rec.get("type")
                if r != rid or t in ("task", "run", "merge"):
                    continue
                if "type" not in rec or t is None:
                    out.append("%s 第 %d 行没有 type：这一行不会被统计（task 行写 \"type\":\"task\"）" % (path, ln))
                elif not isinstance(t, str) or t.strip().lower() in ("task", "run", "merge"):
                    out.append("%s 第 %d 行 type=%s 不是 task/run/merge（大小写、空格都要一致），这一行不会被统计"
                               % (path, ln, json.dumps(t, ensure_ascii=False)))
    return out


def version_findings(run):
    """(problems, warnings) about the run line's version fields. Nothing is filled in here. The version in effect
    is unknown only when neither field parses: a problem, because the run cannot be placed in any by-version
    comparison. One parseable field places the run (run_version) and only produces a reminder."""
    a, p = (vtuple(run.get(k)) for k in RUN_VERSION_KEYS)
    show = lambda k: json.dumps(run.get(k), ensure_ascii=False)
    if a is None and p is None:
        ver, src = installed_version()
        inst = ("当前已安装版本是 %s（来源 %s），只有本批确实在它下面运行才填它" % (ver, src) if ver else
                "找不到已安装版本：%s/.hq-install.json、.claude-plugin/plugin.json、VERSION 或 SKILL.md frontmatter" % SKILL_DIR)
        return ["[run] 版本未知：plugin_version_at_start=%s、plugin_version=%s 都解析不出版本号。--check-run 只校验、不改文件；"
                "确认本批是在哪个版本下运行的，再用 --check-run <run_id> --fill-version <版本> 写入（%s）；"
                "确认不了就保持缺失，报告会把它单列为版本未知" % (show(RUN_VERSION_KEYS[0]), show(RUN_VERSION_KEYS[1]), inst)], []
    if a is None:
        return [], ["run 行的 plugin_version_at_start=%s 解析不出版本号，报告按 plugin_version=%s 归组；起始版本在一批开始时用 "
                    "--start-run 记录，事后不由脚本补猜" % (show(RUN_VERSION_KEYS[0]), vnorm(run["plugin_version"]))]
    if p is None:
        return [], ["run 行的 plugin_version=%s 解析不出版本号：运行产出的版本收尾时填，没升插件就与 plugin_version_at_start 相同"
                    % show(RUN_VERSION_KEYS[1])]
    return [], []


def quarantine_text(q):
    """One quarantined line as a --check-run problem."""
    fl = q.get("fields") or []
    fs = ("、".join(fl[:6]) + (" 等 %d 个" % len(fl) if len(fl) > 6 else "")) or "-"
    if q["kind"] == "conflict":
        who = "[task %s] 两处记录" % q["task_id"] if q["type"] == "task" else "[%s] 两处的 %s 行" % (q["type"], q["type"])
        return ("%s不一致：%s 第 %d 行与 %s 第 %d 行（字段 %s），保留的是后者，前者已隔离、没有计入统计；确认哪条是对的，改掉另一处"
                % (who, q["file"], q["line"], q["kept_file"], q["kept_line"], fs))
    if q["type"] == "task":
        return ("[task %s] %s 第 %d 行是残缺行：缺原记录（第 %d 行）已有的字段 %s，已隔离、没有计入统计也没有拼进原记录；"
                "要更新就写一条带全部字段的完整记录，或直接改原来那一行" % (q["task_id"], q["file"], q["line"], q["kept_line"], fs))
    return ("[%s] %s 第 %d 行是残缺的 %s 行：缺前一条（第 %d 行）已有的字段 %s，已隔离；同一条记录只留一行完整的，把两行合成一行"
            % (q["type"], q["file"], q["line"], q["type"], q["kept_line"], fs))


def corrupt_in(files, rid):
    """Corrupt lines in the files that hold at least one record of `rid` (or are named <rid>.jsonl)."""
    bad = 0
    for path in files:
        stem = os.path.splitext(os.path.basename(path))[0]
        mine, n = stem == rid, 0
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    n += 1
                    continue
                if not isinstance(rec, dict):
                    n += 1
                elif (rec.get("run_id") if isinstance(rec.get("run_id"), str) and rec.get("run_id") else stem) == rid:
                    mine = True
        bad += n if mine else 0
    return bad


def check_run(files, rid, fill_version=None, task_ids=None, project=None):
    """Validate the records of one run. Read-only: no file is written unless fill_version is given (the explicit
    --fill-version). task_ids: an independent list of the task ids the run should have (--task-ids); without it
    only the self-declared count on the run line can be compared. project: picks the run when the run_id is
    used by several projects."""
    filled, notes, err = fill_run_version(files, rid, fill_version) if fill_version else ({}, [], None)
    runs, _ = load(files)
    keys = [k for k, r in runs.items() if r.get("rid", k) == rid and (r["run"] is not None or r["tasks"])]
    if project is not None:
        keys = [k for k in keys if run_project(runs[k]) == project]
    cands = [runs[k] for k in keys]
    problems, warnings = ([err] if err else []), list(notes)
    res = {"run_id": rid, "ok": False, "tasks": 0, "filled": filled, "version_source": "--fill-version" if filled else None,
           "problems": problems, "warnings": warnings, "records": None, "quarantined": 0}
    if not cands:
        problems.append("没有找到 run %s 的记录" % rid)
        return res
    if len(cands) > 1:
        problems.append("run_id %s 在多个项目的记录里重名（%s）：加 --project <项目名> 指定要检查哪一个"
                        % (rid, "、".join(run_project(r) or "项目未知" for r in cands)))
        return res
    r = cands[0]
    bad = corrupt_in(files, rid)
    if bad:
        problems.append("损坏行 %d 条（不是合法 JSON 或不是对象）" % bad)
    problems += [quarantine_text(q) for q in r.get("quarantine") or []]
    if r["run"] is None:
        problems.append("[run] 缺 run 行（每批收尾必须追加一行 type:\"run\"）")
    else:
        problems += check_run_record(r["run"], len(r["tasks"]))
        vp, vw = version_findings(r["run"])
        problems += vp
        warnings += vw
    rc = record_check(r["run"], r["tasks"], task_ids)
    if task_ids is None:
        if rc["basis"] == "count":
            warnings.append("没有提供任务清单（--task-ids），只按条数核对：run 行的 tasks 是自报数，把它改成实有行数也能对上")
    else:
        if rc["missing_ids"]:
            problems.append("[run] 任务清单里有 %d 条没有 task 记录：%s" % (rc["missing"], "、".join(rc["missing_ids"])))
        if rc["extra_ids"]:
            problems.append("[run] 有 %d 条 task 记录不在任务清单里：%s" % (rc["extra"], "、".join(rc["extra_ids"])))
        if rc["unknown"]:
            problems.append("[run] %d 条 task 行没有 task_id，无法与任务清单核对" % rc["unknown"])
    for t in r["tasks"]:
        problems += check_task(t)
        warnings += task_warnings(t, r["run"])
    for m in r.get("merges") or []:
        problems += check_merge(m)
    resolve = origin_resolver(runs)
    rp, rw = reference_findings(r, lambda oid: resolve(keys[0], oid))
    problems += rp
    warnings += rw
    problems += stray_records(files, rid)
    cov = coverage(r["tasks"])["fields"]
    warnings += ["关键字段 %s 覆盖率 %s（< 50%%，报告会写“数据不足”）" % (k, f(cov[k]["rate"], "p"))
                 for k in KEY_FIELDS if cov[k]["sparse"]]
    return dict(res, ok=not problems, tasks=len(r["tasks"]), records=rc, quarantined=len(r.get("quarantine") or []))


def render_check_run(res):
    L = ["# run %s 记录检查" % res["run_id"], ""]
    if res["filled"]:
        L.append("- 已写入 %s（--fill-version 显式指定）" % "、".join("%s=%s" % kv for kv in sorted(res["filled"].items())))
    L.append("- task 行 %d 条；问题 %d 条" % (res["tasks"], len(res["problems"])))
    L += ["  - " + x for x in res["problems"]]
    rc = res.get("records")
    if rc:
        basis = {"ids": "按任务清单", "count": "按 run 行的 tasks（自报数）"}.get(rc["basis"], "run 行没写 tasks，无从核对")
        L.append("- 记录核对（%s）：应有 %s 条，已记录 %d 条，缺 %s、多 %s、无法核对 %d"
                 % (basis, f(rc["declared"], "d"), rc["recorded"], f(rc["missing"], "d"), f(rc["extra"], "d"), rc["unknown"]))
    L += ["- 提醒：" + x for x in res["warnings"]]
    L += ["", "结论：%s" % ("通过" if res["ok"] else "不通过（改正上面的问题后重跑）")]
    return "\n".join(L) + "\n"


# ---------- --lint: cross-run data-hygiene warnings (read-only) ----------
LINT_TASK_ENUMS = ("risk", "kind", "verify_level", "review_outcome")
LINT_KINDS = ("missing_records", "extra_records", "not_an_object", "corrupt_lines", "key_sparse", "missing_score", "missing_effort", "invalid_enum", "unknown_key",
              "review_mismatch", "review_conflict", "missing_review_rounds", "missing_run_meta")
MULTI_ROUND_REV_RE = re.compile(r"(?:^|[-_])R[2-9]\d*(?:$|[-_])", re.I)


def lint_runs(runs, corrupt):
    """Read-only data-hygiene lint across runs:
    1. corrupt JSONL lines and key fields with <50% coverage;
    2. tasks with tier_score but missing/empty score;
    3. invalid enum values on task.{risk,kind,verify_level,review_outcome}, found_issues[].{severity,stage}
       and run.capability_gaps.{kind,remedy,resolved_by}, plus unknown keys on run.capability_gaps[] (e.g. status);
    4. origin_task_id referenced by found_issues lacking independent_review (ran=true) or mismatching findings/major counts;
    5. missing review_rounds on non-review tasks that had rework, independent_review.ran=true, or multi-round review tasks;
    6. missing run.project or task.host metadata;
    7. hand-written review fields that contradict severity_by_round (review_conflicts);
    8. task lines missing or extra against the run line's `tasks` (the same count --check-run compares);
    9. capability_gaps items that are not objects (every count skips them);
    10. tasks with a concrete (non-inherit/non-unknown) model but missing effort (missing_effort).
    """
    all_tasks = [t for r in runs.values() for t in r["tasks"]]
    cov = coverage(all_tasks)
    warnings = []
    counts = {k: 0 for k in LINT_KINDS}

    def add_w(kind, message, run_id=None, task_id=None, field=None):
        counts[kind] += 1
        warnings.append({"kind": kind, "run_id": run_id, "task_id": task_id, "field": field, "message": message})

    if corrupt:
        add_w("corrupt_lines", "损坏行 %d 条（不是合法 JSON 或不是对象）" % corrupt)
    for k in cov["key_sparse"]:
        add_w("key_sparse", "关键字段 %s 覆盖率 %s（< 50%%）" % (k, f(cov["fields"][k]["rate"], "p")), field=k)

    resolve, order = origin_resolver(runs), run_order(runs)
    attr, reviewers = {}, {}  # (run key, task_id) -> what reviews of any run found there / the review tasks
    for rid, r in runs.items():
        for t in r["tasks"]:
            for x in found_issues(t):
                got = resolve(rid, x.get("origin_task_id"))
                if not isinstance(got, tuple) or got[1] is t:
                    continue
                at = (got[0], got[1]["task_id"])
                slot = attr.setdefault(at, {"findings": 0, "major": 0})
                slot["findings"] += 1
                slot["major"] += x.get("severity") == "major"
                reviewers.setdefault(at, set()).add(t.get("task_id") if isinstance(t.get("task_id"), str) and t["task_id"] else str(id(t)))

    def up_to(rid, oid):
        """Findings on a task that several runs recorded (handed off in between), this run and the earlier ones."""
        at = [(k, oid) for k in runs if k == rid or order[k] < order[rid] and run_project(runs[k]) == run_project(runs[rid])
              and oid in handed_off(runs[k])]
        return tuple(sum(attr.get(x, {}).get(k, 0) for x in at) for k in ("findings", "major"))

    for rid, r in runs.items():
        run = r["run"]
        rc = record_check(run, r["tasks"])
        for k, what in (("missing", "缺"), ("extra", "多")):
            if rc[k]:
                add_w(k + "_records", "[%s/run] %s %s 条 task 记录：run 行 tasks=%s，实有 %d 条"
                      % (rid, what, f(rc[k], "d"), f(rc["declared"], "d"), rc["recorded"]), rid, None, "tasks")
        if isinstance(run, dict) and not (isinstance(run.get("project"), str) and run["project"].strip()):
            add_w("missing_run_meta", "[%s/run] 缺少 project（不同项目的同名 run 将无法区分）" % rid,
                  rid, None, "project")
        for t in r["tasks"]:
            tid = t.get("task_id") if isinstance(t.get("task_id"), str) and t["task_id"] else None
            where = "[%s/%s]" % (rid, tid or "?")
            if not (isinstance(t.get("host"), str) and t["host"].strip()):
                add_w("missing_run_meta", "%s 缺少 host（3c 按宿主/通道会落入 unknown）" % where, rid, tid, "host")
            ts_ = num(t.get("tier_score"))
            if ts_ is not None and not VALID["score"](t):
                add_w("missing_score", "%s 有 tier_score=%s 但缺少 score（5 维打分）" % (where, f(ts_, "d")),
                      rid, tid, "score")
            m_val = t.get("model")
            if isinstance(m_val, str) and m_val.strip().lower() not in ("", "inherit", "unknown") and not VALID["effort"](t):
                add_w("missing_effort", "%s 指定了模型（%s）但缺少 effort：补上实际思考深度，不能指定深度的模型写 none"
                      % (where, m_val.strip()), rid, tid, "effort")
            for fld, text in review_conflicts(t):
                add_w("review_conflict", "%s %s" % (where, text), rid, tid, fld)
            for k in LINT_TASK_ENUMS:
                v = t.get(k)
                if v is not None and not (isinstance(v, str) and v in ENUMS[k]):
                    add_w("invalid_enum", "%s %s=%s 不在取值表内（%s）"
                          % (where, k, json.dumps(v, ensure_ascii=False), "/".join(sorted(ENUMS[k]))), rid, tid, k)
            for j, fi in enumerate(t.get("found_issues") if isinstance(t.get("found_issues"), list) else []):
                if not isinstance(fi, dict):
                    continue
                sv = fi.get("severity")
                if sv is not None and not (isinstance(sv, str) and sv in ("minor", "major")):
                    fld = "found_issues[%d].severity" % j
                    add_w("invalid_enum", "%s %s=%s 不在取值表内（major/minor）"
                          % (where, fld, json.dumps(sv, ensure_ascii=False)), rid, tid, fld)
                st = fi.get("stage")
                if st is not None and not (isinstance(st, str) and st in FOUND_ISSUE_STAGES):
                    fld = "found_issues[%d].stage" % j
                    add_w("invalid_enum", "%s %s=%s 不在取值表内（integration/review）"
                          % (where, fld, json.dumps(st, ensure_ascii=False)), rid, tid, fld)
        run_d = run or {}
        for j, g in enumerate(run_d.get("capability_gaps") if isinstance(run_d.get("capability_gaps"), list) else []):
            if not isinstance(g, dict):
                add_w("not_an_object", "[%s/run] capability_gaps[%d] 应是对象，这一项没有计入任何统计" % (rid, j), rid, None, "capability_gaps[%d]" % j)
                continue
            for bk in sorted(set(g) - LIST_KEYS["capability_gaps"]):
                fld = "capability_gaps[%d].%s" % (j, bk)
                hint = ("（旧写法请改用 resolved_by）" if bk == "status"
                        else "（允许键：%s）" % "/".join(sorted(LIST_KEYS["capability_gaps"])))
                add_w("unknown_key", "[%s/run] 未知键 %s%s" % (rid, fld, hint), rid, None, fld)
            for k, allowed in (("kind", GAP_KINDS), ("remedy", GAP_REMEDIES), ("resolved_by", GAP_RESOLVED)):
                v = g.get(k)
                if v is not None and not (isinstance(v, str) and v in allowed):
                    fld = "capability_gaps[%d].%s" % (j, k)
                    add_w("invalid_enum", "[%s/run] %s=%s 不在取值表内（%s）"
                          % (rid, fld, json.dumps(v, ensure_ascii=False), "/".join(sorted(allowed))), rid, None, fld)
        by_id = {t["task_id"]: t for t in r["tasks"] if isinstance(t.get("task_id"), str) and t["task_id"]}
        reviewers_by_oid = {oid: set(v) for (k, oid), v in reviewers.items() if k == rid}
        for t in r["tasks"]:
            rv_tid = t.get("task_id") if isinstance(t.get("task_id"), str) and t["task_id"] else str(id(t))
            if t.get("kind") == "review" and isinstance(t.get("task_id"), str) and MULTI_ROUND_REV_RE.search(rv_tid):
                stem = re.sub(r"[-_]R[2-9]\d*(?:$|[-_].*)", "", rv_tid, flags=re.I)
                stem = re.sub(r"^(?:REV|REVIEW)[-_]+", "", stem, flags=re.I)
                if stem in by_id and stem != rv_tid:
                    reviewers_by_oid.setdefault(stem, set()).add(rv_tid)
        for oid, expected in [(o, e) for (k, o), e in attr.items() if k == rid]:
            o = by_id[oid]
            where = "[%s/%s]" % (rid, oid)
            ir = ir_rec(o)
            if ir is None or ir.get("ran") is not True:
                add_w("review_mismatch",
                      "%s 被 found_issues 引用（%d 项，其中 major %d），但缺少有效的 independent_review（ran=true）"
                      % (where, expected["findings"], expected["major"]), rid, oid, "independent_review")
                continue
            ir_f, ir_m = num(ir.get("findings")), num(ir.get("major"))
            if (ir_f, ir_m) not in ((expected["findings"], expected["major"]), up_to(rid, oid)):
                add_w("review_mismatch",
                      "%s independent_review 计数（findings=%s, major=%s）与 found_issues 归因计数（findings=%d, major=%d）不匹配"
                      % (where, f(ir_f, "d"), f(ir_m, "d"), expected["findings"], expected["major"]),
                      rid, oid, "independent_review")
        for t in r["tasks"]:
            if t.get("kind") == "review" or rounds_of(t) is not None:
                continue
            tid = t.get("task_id") if isinstance(t.get("task_id"), str) and t["task_id"] else None
            where = "[%s/%s]" % (rid, tid or "?")
            reasons = []
            if t.get("review_outcome") == "rework":
                reasons.append("review_outcome=rework")
            ir = ir_rec(t)
            if ir is not None and ir.get("ran") is True:
                reasons.append("independent_review.ran=true")
            revs = reviewers_by_oid.get(tid, set()) if tid else set()
            if len(revs) >= 2 or any(MULTI_ROUND_REV_RE.search(rv_id) for rv_id in revs):
                reasons.append("存在多轮审核任务（%s）" % "、".join(sorted(revs)))
            if reasons:
                add_w("missing_review_rounds",
                      "%s %s 但缺少 review_rounds（补录冷审轮数或传 .hq/reviews/%s.json）"
                      % (where, "、".join(reasons), tid or "<id>"), rid, tid, "review_rounds")

    return {"ok": not warnings, "runs": len(runs), "tasks": len(all_tasks), "corrupt_lines": corrupt,
            "key_sparse": cov["key_sparse"], "counts": counts, "warnings": warnings}


def render_lint(res):
    L = ["# HQ 数据卫生检查（--lint）", ""]
    ks = "、".join(res["key_sparse"]) if res["key_sparse"] else "无"
    L.append("- run 数：%d；task 数：%d；损坏行数：%d；关键字段覆盖 <50%%：%s；告警 %d 条"
             % (res["runs"], res["tasks"], res["corrupt_lines"], ks, len(res["warnings"])))
    L += ["  - [%s] %s" % (w["kind"], w["message"]) for w in res["warnings"]]
    L += ["", "结论：%s" % ("通过（无数据卫生告警）" if res["ok"] else "发现 %d 条数据卫生告警（改正后重跑）" % len(res["warnings"]))]
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Summarize hq run records into a metrics report.")
    ap.add_argument("paths", nargs="*", help="jsonl files or directories")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--last", type=int, metavar="N")
    ap.add_argument("--project", metavar="NAME")
    ap.add_argument("--export-anon", action="store_true", help="print an anonymized JSON for sharing")
    ap.add_argument("--raw", action="store_true", help="with --export-anon: also include the anonymized records")
    ap.add_argument("--since-version", metavar="V",
                    help="only runs whose version in effect (plugin_version_at_start, else plugin_version) >= V")
    ap.add_argument("--before-version", metavar="V", help="only runs whose version in effect < V")
    ap.add_argument("--lint", action="store_true",
                    help="check records for data-hygiene warnings (corrupt lines, sparse key fields, missing score, "
                         "invalid enums, unknown capability_gaps keys, missing review_rounds/run metadata, "
                         "found_issues vs independent_review mismatch); read-only, exit 1 on warnings")
    ap.add_argument("--check-changelog", metavar="CHANGELOG", help="evaluate `验收判定` lines of 待验证 entries")
    ap.add_argument("--check-run", metavar="RUN_ID",
                    help="validate one run's records (exit 1 on problems); read-only unless --fill-version is given")
    ap.add_argument("--task-ids", metavar="IDS",
                    help="with --check-run: the task ids the run should have, from the ledger or dispatch plan "
                         "(comma separated, or @FILE), compared with the recorded lines by id")
    ap.add_argument("--fill-version", metavar="V",
                    help="with --check-run: write V into the run line's missing plugin_version / "
                         "plugin_version_at_start (explicit, atomic; never overwrites a recorded version)")
    ap.add_argument("--start-run", metavar="RUN_ID",
                    help="when a batch starts: record started_at and the installed plugin version as "
                         "plugin_version_at_start in <dir>/<RUN_ID>.jsonl (refused once the run has records)")
    a = ap.parse_args(argv)
    if a.raw and not a.export_anon:
        ap.error("--raw requires --export-anon")
    for opt, v in (("--since-version", a.since_version), ("--before-version", a.before_version),
                   ("--fill-version", a.fill_version)):
        if v is not None and vtuple(v) is None:
            ap.error("%s: cannot parse version %r (expected X.Y.Z)" % (opt, v))
    for opt, v in (("--fill-version", a.fill_version), ("--task-ids", a.task_ids)):
        if v is not None and not a.check_run:
            ap.error("%s requires --check-run" % opt)
    if not a.paths:
        ap.error("paths are required")
    if a.start_run is not None:
        if a.check_run or a.check_changelog or a.export_anon or a.lint:
            ap.error("--start-run cannot be combined with --check-run / --check-changelog / --export-anon / --lint")
        if len(a.paths) != 1 or os.path.isfile(a.paths[0]):
            ap.error("--start-run takes exactly one directory (the runs directory, e.g. .hq/runs)")
        if not valid_run_id(a.start_run):
            ap.error("--start-run: run id %r cannot be used as a file name" % a.start_run)
        res = start_run(a.paths[0], a.start_run)
        sys.stdout.write(json.dumps(res, ensure_ascii=False, indent=2) + "\n" if a.format == "json" else render_start_run(res))
        return 0 if res["ok"] else 1
    if a.lint and (a.check_run or a.check_changelog or a.export_anon):
        ap.error("--lint cannot be combined with --check-run / --check-changelog / --export-anon")
    if a.check_run:
        ids = None
        if a.task_ids is not None:
            try:
                ids = parse_task_ids(a.task_ids)
            except ValueError as e:
                ap.error("--task-ids: %s" % e)
        res = check_run(collect_files(a.paths), a.check_run, a.fill_version, ids, a.project)
        sys.stdout.write(json.dumps(res, ensure_ascii=False, indent=2) + "\n" if a.format == "json" else render_check_run(res))
        return 0 if res["ok"] else 1
    runs, corrupt = load(collect_files(a.paths))
    if a.project:
        runs = {k: v for k, v in runs.items() if run_project(v) == a.project}
    seen = {}
    if a.last is not None:
        # by run_time (started_at, ended_at, the date in the run id); runs with no time at all are kept and listed
        runs, seen["runs_untimed"] = last_runs(runs, a.last)
    if a.since_version or a.before_version:
        seen["runs_excluded_unversioned"] = unversioned(runs)
    runs = filter_versions(runs, a.since_version, a.before_version)
    if a.lint:
        res = lint_runs(runs, corrupt)
        sys.stdout.write(json.dumps(res, ensure_ascii=False, indent=2) + "\n" if a.format == "json" else render_lint(res))
        return 0 if res["ok"] else 1
    if a.check_changelog:
        st = {}
        res = check_changelog(a.check_changelog, runs, corrupt, st)
        sys.stdout.write(json.dumps(res, ensure_ascii=False, indent=2) + "\n" if a.format == "json"
                         else render_check(res, st.get("unmarked", 0), st.get("shared_rises")))
        return
    if a.export_anon:
        sys.stdout.write(json.dumps(export_anon(runs, corrupt, a.raw), ensure_ascii=False, indent=2) + "\n")
        return
    rep = build(runs, corrupt)
    rep["overview"].update(seen)
    sys.stdout.write(json.dumps(rep, ensure_ascii=False, indent=2) + "\n" if a.format == "json" else render_md(rep))


if __name__ == "__main__":
    sys.exit(main())
