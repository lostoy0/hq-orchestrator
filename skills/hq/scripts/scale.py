#!/usr/bin/env python3
"""hq scale-out rules: shard sizing, straggler re-split and re-plan, delivery marker, test scope,
batched merges and failure location.

Every subcommand is a pure function of its input (JSON on stdin or flags) and prints JSON.
The rules are documented in references/scale-out.md; this script is the executable version so
the main session does not re-derive them by hand. Exit codes: 0 = ok / yes, 1 = a "no" answer
(not delivered, no progress line), 2 = bad input.

Two answers are deliberately not given, because text and paths cannot give them: `delivered` says a
complete DONE report arrived, not that it may be merged (`mergeable` is "no" or "unverified"); and
`locate` says where to look first after a failed group verification, not which shards are clean.

  scale.py shards      --units N --unit-min X --limit L [--reserve 0] [--overhead-min 8]
                       [--target-min 40] [--max-overhead-ratio 0.3] [--units-file F]
  scale.py straggler   [--target-min 40] [--overhead-min 8] [--free-slots K] [--now ISO] < shards.json
  scale.py progress    [--file F]          < text   (last "HQ-PROGRESS done=.. total=.." line; log, JSON or JSONL)
  scale.py delivered   [--done-file F]     < commit body / final message
  scale.py test-scope  --changed F... [--foundation GLOB...] [--require-full]
  scale.py merge-group [--wait-max-min 10] < {"delivered":[..],"pending":[..],"owners":{..},"merged":[ids]}
  scale.py locate                          < {"group":[{"id","files"}],"failures":[paths]}

Monitoring, rate-limited analysis, labelling, threshold calibration and the full-suite gate were
deferred (see scale-out.md "推迟的功能"); the old implementation is in commit b3ead43.
"""
import argparse
import json
import math
import re
import statistics
import sys
from datetime import datetime, timezone

EPS = 1e-9  # every "exactly at the threshold" comparison goes through this tolerance


def out(obj, code=0):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    return code


def die(msg, code=2):
    print("scale.py: " + msg, file=sys.stderr)
    sys.exit(code)


def read_text(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError) as e:
        die("cannot read %s: %s" % (path, e))


def read_json_stdin():
    try:
        return json.load(sys.stdin)
    except ValueError as e:
        die("stdin is not valid JSON: %s" % e)


def num(x):
    """A finite real number, or None (bools and strings are not numbers)."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return x if math.isfinite(x) else None


def parse_ts(s):
    if not isinstance(s, str) or not s.strip():
        return None
    try:
        d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def r1(x):
    return None if x is None else round(x, 1)


def ceil9(x):
    """ceil() that ignores float noise: 440.00000000000006 / 44 is 10, not 11."""
    return int(math.ceil(round(x, 9)))


# =====================================================================================
# 1. shard count: by workload, not by module count
# =====================================================================================

def _shard_fields(work, units, n, overhead_min, target_min):
    per = work / n + overhead_min
    return {"shards": n, "units_per_shard": r1(units / n), "shard_min": r1(per),
            "overhead_ratio": round(overhead_min / per, 3), "batch_eta_min": r1(per),
            "over_target": per > target_min * 1.25 + EPS}


def _n_shards(work, units, by_target, usable, overhead_min, max_overhead_ratio):
    """n = min(usable, by_target, units), then fewer shards while the fixed overhead exceeds
    max_overhead_ratio of a shard."""
    n = max(1, min(usable, by_target, units))
    while n > 1 and overhead_min / (work / n + overhead_min) > max_overhead_ratio + EPS:
        n -= 1
    return n


def shard_plan(units, unit_min, overhead_min=8.0, target_min=40.0, *, limit, reserve=0,
               max_overhead_ratio=0.3):
    """work = units * unit_min; by_target = ceil(work / target); usable = limit - reserve;
    n = min(usable, by_target, units), then fewer shards while the fixed overhead exceeds
    max_overhead_ratio of a shard. Same formula as metrics.py. Raises ValueError on bad input.

    needed_limit is reserve + the most shards this formula gives with unlimited slots. It is above `limit`
    only when the plan recomputed at needed_limit is really faster (then `eta_at_needed_limit`). When it
    would be above `limit` but the recomputed plan is no faster (the overhead rule or the unit count caps
    the shards, or the reserve takes every slot), raising the limit is not suggested: needed_limit = limit."""
    if isinstance(units, bool) or not isinstance(units, int) or units <= 0:
        raise ValueError("units must be an integer > 0")
    for name, v, lo in (("unit_min", unit_min, 0), ("target_min", target_min, 0)):
        if num(v) is None or v <= lo:
            raise ValueError("%s must be a finite number > 0" % name)
    if num(overhead_min) is None or overhead_min < 0:
        raise ValueError("overhead_min must be a finite number >= 0")
    if num(max_overhead_ratio) is None or max_overhead_ratio < 0:
        raise ValueError("max_overhead_ratio must be a finite number >= 0")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("limit must be an integer >= 1")
    if isinstance(reserve, bool) or not isinstance(reserve, int) or reserve < 0:
        raise ValueError("reserve must be an integer >= 0")
    work = units * unit_min
    if not math.isfinite(work):
        raise ValueError("units * unit_min is not a finite number (overflow)")
    by_target = max(1, ceil9(work / target_min))
    usable = max(1, limit - reserve)
    n0 = max(1, min(usable, by_target, units))
    n = _n_shards(work, units, by_target, usable, overhead_min, max_overhead_ratio)
    # the most shards any limit could give, and the plan recomputed at the limit that gives them
    best = _n_shards(work, units, by_target, max(units, by_target), overhead_min, max_overhead_ratio)
    needed_limit = reserve + best
    fields = _shard_fields(work, units, n, overhead_min, target_min)
    faster = None
    if needed_limit > limit:
        alt = _shard_fields(work, units, _n_shards(work, units, by_target, max(1, needed_limit - reserve),
                                                   overhead_min, max_overhead_ratio), overhead_min, target_min)
        if alt["batch_eta_min"] < fields["batch_eta_min"] - EPS:
            faster = alt
        else:
            needed_limit = limit  # recomputed: no faster with more slots, so nothing to ask for
    why = []
    if by_target > usable:
        why.append("并发：⌈%g/%g⌉=%d 超过可用槽位 %d（上限 %d − 预留 %d）"
                   % (work, target_min, by_target, usable, limit, reserve))
    else:
        why.append("工作量：⌈%g 分钟 / 目标 %g 分钟⌉ = %d" % (work, target_min, by_target))
    if n0 == units and units < min(usable, by_target):
        why.append("受单元数 %d 限制" % units)
    if n < n0:
        why.append("减少片数：固定开销 %g 分钟会超过单片时长的 %g%%" % (overhead_min, max_overhead_ratio * 100))
    plan = {"units": units, "total_work_min": r1(work), "serial_min": r1(work + overhead_min),
            "limit": limit, "reserve": reserve, "usable_slots": usable, "needed_limit": needed_limit}
    plan.update(fields)
    if faster:
        plan["eta_at_needed_limit"] = faster["batch_eta_min"]
    if plan["over_target"]:
        if faster:
            why.append("并发上限 %d 不够：上限提到 %d 时整批约 %g 分钟（现在约 %g 分钟），可请用户提高 remote_concurrency / max_subtasks"
                       % (limit, needed_limit, faster["batch_eta_min"], fields["batch_eta_min"]))
        else:  # recomputed with more slots: still `best` shards, so the same length
            why.append("单片仍超过目标时长 1.25 倍：单元数或固定开销把片数限制在 %d，提高并发上限没有用" % best)
    elif faster:
        why.append("上限提到 %d 时整批约 %g 分钟（现在约 %g 分钟）"
                   % (needed_limit, faster["batch_eta_min"], fields["batch_eta_min"]))
    plan["why"] = "；".join(why)
    return plan


def _weight(w):
    v = num(w)
    return v if v is not None and v > 0 else 1.0


def split_units(items, n):
    """Contiguous, weight-balanced split of an ordered unit list into min(n, len(items)) non-empty
    shards (keeps neighbours together, ignores module boundaries). items: [(name, weight)];
    weights <= 0 or non-finite count as 1."""
    items = [(name, _weight(w)) for name, w in items]
    if not items:
        return []
    k = max(1, min(int(n), len(items)))
    total = sum(w for _, w in items)
    shards = [[]]
    acc = 0.0
    for idx, (name, w) in enumerate(items):
        unopened = k - len(shards)
        if shards[-1] and unopened > 0 and (
                len(items) - idx <= unopened or acc + w / 2.0 > total * len(shards) / k + EPS):
            shards.append([])
        shards[-1].append(name)
        acc += w
    return shards


def read_units_file(path):
    items = []
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, w = line.partition("\t")
        name = name.strip()
        if not name:
            continue
        try:
            weight = float(w) if w.strip() else 1.0
        except ValueError:
            weight = 1.0
        items.append((name, _weight(weight)))
    return items


def cmd_shards(a):
    units, items = a.units, None
    if a.units_file:
        items = read_units_file(a.units_file)
        if not items:
            die("--units-file %s has no units" % a.units_file)
        if units and units != len(items):
            die("--units %d does not match %d units in %s" % (units, len(items), a.units_file))
        units = len(items)
    if not units:
        die("give --units or --units-file")
    try:
        plan = shard_plan(units, a.unit_min, a.overhead_min, a.target_min, limit=a.limit,
                          reserve=a.reserve, max_overhead_ratio=a.max_overhead_ratio)
    except ValueError as e:
        die(str(e))
    if items:
        parts = split_units(items, plan["shards"])
        if len(parts) != plan["shards"]:
            plan.update(_shard_fields(units * a.unit_min, units, len(parts), a.overhead_min, a.target_min))
        plan["assignment"] = parts
    return out(plan)


# =====================================================================================
# 4. progress rate, ETA, straggler re-split and batch re-plan
# =====================================================================================

# only a line that *is* a progress line: at line start, optionally after a log timestamp or [tag];
# quoted (> HQ-PROGRESS), echoed (echo "HQ-PROGRESS ..") or inline-code mentions do not count
PROGRESS_LINE = re.compile(
    r"^\s*(?:\d{4}-\d\d-\d\d[T ][\d:.]+(?:Z|[+-]\d\d:?\d\d)?\s+|\[[^\]\n]*\]\s*)*HQ-PROGRESS\b(.*)$")
KV_RE = re.compile(r"(\w+)=(\S+)")
PROGRESS_KEYS = ("done", "total", "rework", "failed")


def _num_text(v):
    v = v.rstrip(",;.。，；、")
    try:
        x = float(v)
    except ValueError:
        return None
    if not math.isfinite(x):
        return None
    return int(x) if x.is_integer() else x


def _progress_record(d):
    """A progress file (or one JSONL line of them): an object with a numeric done or total at the top level
    and no "type" (CLI events carry one, and a usage event's "total" is not progress)."""
    if not isinstance(d, dict) or "type" in d:
        return None
    o = {k: d[k] for k in PROGRESS_KEYS if k in d and num(d[k]) is not None}
    if o and isinstance(d.get("updated_at"), str):
        o["updated_at"] = d["updated_at"]
    return o or None


def _strings(v):
    """Every string inside a JSON value, in document order (keys are not looked at)."""
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)


def _progress_in_json(d):
    """A progress record, or the last progress line in the text of a CLI event (codex `item.text`, claude
    `message.content[].text`, tool output ...): each string is read like a log by the same line rule."""
    rec = _progress_record(d)
    if rec:
        return rec
    last = None
    for s in _strings(d):
        p = _progress_in_text(s, json_lines=False)
        if p:
            last = p
    return last


def _progress_in_text(text, json_lines=True):
    last = None
    fence = False
    for line in text.splitlines():
        t = line.strip()
        if json_lines and not fence and t[:1] in ("{", "["):  # a JSONL event log (W worker out.jsonl)
            try:
                d = json.loads(t)
            except ValueError:
                d = None
            if isinstance(d, (dict, list)):
                p = _progress_in_json(d)
                if p:
                    last = p
                continue
        if t.startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence:
            continue
        m = PROGRESS_LINE.match(line)
        if not m:
            continue
        o = {}
        for k, v in KV_RE.findall(m.group(1)):
            x = _num_text(v)
            if x is not None:
                o[k] = x
        if o:
            last = o
    return last


def parse_progress(text):
    """Last 'HQ-PROGRESS done=37 total=150 rework=1 failed=0' line, or a JSON progress file. The text may be a
    plain log, a JSON progress file, or a JSONL event log (one JSON object per line, as a W worker writes it):
    the progress line is then looked for in the strings of each event, by the same rule as in a plain log.
    Only finite numbers are kept; a line with no usable value is skipped."""
    s = text.strip()
    if s[:1] in ("{", "["):
        try:
            d = json.loads(s)
        except ValueError:
            d = None
        if isinstance(d, (dict, list)):
            return _progress_in_json(d)
    return _progress_in_text(text)


def cmd_progress(a):
    text = read_text(a.file) if a.file else sys.stdin.read()
    p = parse_progress(text)
    return out({"progress": p}, 0 if p else 1)


def _elapsed(s, now):
    e = num(s.get("elapsed_min"))
    if e is not None:
        return e if e >= 0 else None
    st = parse_ts(s.get("started_at") or s.get("created_at"))
    if st and now:
        e = (now - st).total_seconds() / 60.0
        return e if e >= 0 else None
    return None


def _counts(s):
    done, total = num(s.get("done")), num(s.get("total"))
    if s.get("done") is not None and done is None:  # string / bool / NaN done: same as a bad total
        return None, None
    if total is None or total <= 0 or (done is not None and done < 0):
        return None, None
    return done, total


MIN_PROGRESS_SHARE = 0.1   # a shard's rate counts once it has done 10% of its units (as in replan)
NO_MESSAGE_CHANNELS = {"A", "D", "F", "W"}  # runtimes.md: these cannot be told "stop at unit m" while running


def _returned(s):
    """Why a shard is no longer running: its report is in (delivered, or received with another STATUS)."""
    if s.get("delivered"):
        return "delivered"
    if s.get("received"):
        return "report_received"
    return None


def _can_message(s):
    """Whether the running shard can be told to stop early: `can_message` when given, else by channel
    (B can; A, D, F and W cannot; no channel given: assumed it can, the old behaviour)."""
    v = s.get("can_message")
    if isinstance(v, bool):
        return v
    ch = s.get("channel")
    return not (isinstance(ch, str) and ch.strip().upper() in NO_MESSAGE_CHANNELS)


def straggler_check(s, target_min=40.0, overhead_min=8.0, free_slots=0, now=None):
    """Decide whether to split the rest of one shard into new sessions.

    A shard that already handed in its report is not running: skipped. Straggler: projected total > 2 x
    planned shard length. The rate is only trusted from 10% of the units on; before that it is too early
    (`sample_too_small`), unless the shard is already past 2 x its estimate (then it is late whatever the
    rate). Past 2 x its estimate with no progress at all it is reported as stalled: there is no rate to
    split by. Re-split only if the remainder is still worth it (> 2 x target): a shard close to done is
    left alone because a new session's start-up overhead would eat the gain. Never more pieces than
    remaining units, and never for a shard that cannot be told to stop early. New sessions start only after
    the original confirmed it stops at keep_until (`dispatch_after`)."""
    if not isinstance(s, dict):
        return {"id": None, "action": "none", "reason": "invalid_shard"}
    est = num(s.get("est_min"))
    est_ok = est is not None and est > 0
    est = est if est_ok else target_min
    elapsed = _elapsed(s, now)
    done, total = _counts(s)
    res = {"id": s.get("id"), "elapsed_min": r1(elapsed), "est_min": est, "done": done, "total": total}
    if not est_ok:
        res["est_min_defaulted"] = True
    back = _returned(s)
    if back:
        return dict(res, action="none", reason=back)
    overdue = elapsed is not None and elapsed > 2 * est + EPS
    if elapsed is None or total is None:
        if overdue:  # past 2 x the estimate with no usable progress line at all
            return dict(res, action="report", reason="stalled_zero_progress")
        return dict(res, action="none", reason="no_progress_data")
    remaining_units = max(0, total - (done or 0))
    if remaining_units <= EPS:
        return dict(res, action="none", reason="complete", remaining_min=0)
    work_min = elapsed - overhead_min
    if not done:
        if overdue:
            return dict(res, action="report", reason="stalled_zero_progress")
        return dict(res, action="none", reason="no_rate_yet")
    if work_min <= EPS:
        return dict(res, action="none", reason="no_rate_yet")
    if done < MIN_PROGRESS_SHARE * total - EPS and not overdue:
        # start-up time is still most of the elapsed time: a rate from 1%-5% of the units mostly measures that
        return dict(res, action="none", reason="sample_too_small", min_done=ceil9(MIN_PROGRESS_SHARE * total))
    rate = done / work_min  # units per minute
    remaining_min = remaining_units / rate
    projected = elapsed + remaining_min
    res.update(rate_per_min=round(rate, 3), remaining_units=remaining_units,
               remaining_min=r1(remaining_min), projected_total_min=r1(projected),
               projected_ratio=round(projected / est, 2))
    if projected <= 2 * est + EPS:
        return dict(res, action="none", reason="on_track")
    if remaining_min <= 2 * target_min + EPS:
        return dict(res, action="none", reason="near_done")
    rem_u = int(math.ceil(remaining_units - EPS))
    if rem_u <= 1:
        return dict(res, action="report", reason="straggler_unsplittable")
    if not _can_message(s):
        # the original would keep writing the units handed to new sessions: wait for its report instead
        return dict(res, action="report", reason="straggler_no_message_channel")
    if free_slots <= 0:
        return dict(res, action="report", reason="straggler_no_free_slot")
    k = min(int(free_slots), max(1, ceil9(remaining_min / target_min) - 1), rem_u - 1)
    # the original shard keeps one share; each new session pays the start-up overhead
    new_eta = overhead_min + remaining_min / (k + 1)
    if new_eta >= remaining_min - EPS:
        return dict(res, action="none", reason="no_gain")
    split = [int(math.floor(rem_u * i / (k + 1) + 0.5)) for i in range(k + 2)]
    base = int(done)
    return dict(res, action="resplit", reason="straggler", new_sessions=k,
                eta_after_min=r1(new_eta), saves_min=r1(remaining_min - new_eta),
                extra_overhead_min=r1(k * overhead_min), split=split,
                keep_until=base + split[1],
                ranges=[[base + split[i] + 1, base + split[i + 1]] for i in range(k + 1)],
                dispatch_after="original_confirms_keep_until")


REPLAN_MIN_SHARDS = 3
REPLAN_MIN_PROGRESS = MIN_PROGRESS_SHARE  # a shard's measured unit time counts once it has done 10% of its units
REPLAN_ERROR = 0.5          # |median(measured / estimated - 1)| above this re-plans the rest
REPLAN_AGREEMENT = 0.75     # and at least this share of shards err the same way


def replan(shards, target_min=40.0, overhead_min=8.0, free_slots=0, now=None):
    """Batch-level: when most shards show the unit-time estimate was wrong the same way, re-plan the
    remaining units with the measured unit time (same formula as `shards`). None otherwise.
    `cannot_message` lists running shards that cannot be given a new range while they run."""
    errs, meas, remaining, running, unreachable = [], [], 0.0, 0, []
    for s in shards:
        if not isinstance(s, dict) or _returned(s):
            continue
        done, total = _counts(s)
        if total is None:
            continue
        left = max(0.0, total - (done or 0))
        if left <= EPS:
            continue
        running += 1
        remaining += left
        if not _can_message(s):
            unreachable.append(s.get("id"))
        elapsed = _elapsed(s, now)
        est = num(s.get("unit_min_est"))
        if (elapsed is None or not done or est is None or est <= 0
                or elapsed - overhead_min <= EPS or done / total < REPLAN_MIN_PROGRESS - EPS):
            continue
        um = (elapsed - overhead_min) / done
        meas.append(um)
        errs.append(um / est - 1)
    if len(errs) < REPLAN_MIN_SHARDS or running == 0:
        return None
    e = statistics.median(errs)
    if abs(e) <= REPLAN_ERROR + EPS:
        return None
    agree = sum(1 for x in errs if (x > 0) == (e > 0) and abs(x) > EPS) / len(errs)
    if agree < REPLAN_AGREEMENT - EPS:
        return None
    unit = statistics.median(meas)
    rem_u = int(math.ceil(remaining - EPS))
    free = max(0, int(free_slots))
    plan = shard_plan(rem_u, unit, overhead_min, target_min, limit=running + free)
    res = {"measured_unit_min": round(unit, 3), "median_error": round(e, 2), "shards_measured": len(errs),
           "remaining_units": rem_u, "shards_for_remaining": plan["shards"], "running": running,
           "new_sessions": max(0, min(free, plan["shards"] - running)), "shard_min": plan["shard_min"],
           "why": plan["why"]}
    if unreachable:
        res["cannot_message"] = unreachable
    return res


def straggler_batch(shards, target_min=40.0, overhead_min=8.0, free_slots=0, now=None):
    """Every shard's check plus the batch re-plan. Free slots go first to the re-split that saves the most
    minutes (`saves_min` with all free slots), not to whichever shard comes first in the input. A re-plan
    owns the free slots only when it needs new sessions; one that needs none leaves the re-splits alone."""
    free_total = max(0, int(free_slots))
    rp = replan(shards, target_min, overhead_min, free_total, now)
    res = [straggler_check(s, target_min, overhead_min, free_total, now) for s in shards]
    order = sorted((i for i, r in enumerate(res) if r["action"] == "resplit"),
                   key=lambda i: (-res[i]["saves_min"], i))
    free = free_total
    for i in order:  # the others do not depend on the number of free slots
        r = straggler_check(shards[i], target_min, overhead_min, free, now)
        if r["action"] == "resplit":
            free -= r["new_sessions"]
        res[i] = r
    obj = {"shards": res, "free_slots_left": free, "replan": rp}
    if len(order) > 1:
        obj["slot_order"] = [res[i]["id"] for i in order]
    if rp is not None and rp["new_sessions"] > 0:  # the re-plan owns the free slots; resplits are advisory
        obj["free_slots_left"] = max(0, free_total - rp["new_sessions"])
        obj["note"] = "replan 优先，各片 resplit 建议仅供参考"
    elif rp is not None:
        obj["note"] = "replan 不需要新会话、不占空槽：各片 resplit 照常执行，free_slots_left 按它们计算"
    return obj


def cmd_straggler(a):
    data = read_json_stdin()
    shards = data.get("shards") if isinstance(data, dict) else data
    if not isinstance(shards, list) or not all(isinstance(s, dict) for s in shards):
        die("stdin must be a list of shard objects or {\"shards\": [...]}")
    return out(straggler_batch(shards, a.target_min, a.overhead_min, a.free_slots, parse_now(a.now)))


# =====================================================================================
# 8. delivery report: a real "交付" section or the done file, both judged by one rule
# =====================================================================================
#
# The check gives three answers and keeps them apart:
#   received  - a filled-in report is there, whatever its STATUS: go and read it
#   delivered - the report claims DONE, shows a verification result and lists no blockers (exit code 0)
#   mergeable - "no" or "unverified", never yes. Text cannot show that the verification really passed
#               (`VERIFY: pytest 1 failed` reads like any other result, and guessing pass or fail from
#               keywords is not done here), so whoever merges checks the evidence first.

HEAD_RE = re.compile(r"^(#{1,6})\s*(?:\*\*|__)?\s*(交付|delivery)\s*(?:\*\*|__)?\s*[:：]?\s*$", re.I)
ANY_HEAD_RE = re.compile(r"^(#{1,6})\s+\S")
OTHER_FIELD_RE = re.compile(
    r"^\s*(?:[-*+]\s+)?(?:\*\*|__)?\s*(?:BRANCH|CHANGES|CHECKPOINTS|DERIVED|RISKS|QUESTIONS|SHARED_FIXES|PROGRESS|STATUS)"
    r"\s*(?:\*\*|__)?\s*[:：]")
# a continuation line of VERIFY / BLOCKERS is a list item or a command line, never prose
CONT_RE = re.compile(r"^(?:[-*+•$`]|\d+[.)．])")
FIELD_RE = re.compile(r"^(?:[-*+]\s+)?(?:\*\*|__)?\s*(STATUS|VERIFY|BLOCKERS)\s*(?:\*\*|__)?\s*[:：]\s*(?:\*\*|__)?\s*(.*)$", re.I)
STATUS_WORD_RE = re.compile(r"DONE|PARTIAL|NEEDS_INPUT|FAILED")
SLOT_RE = re.compile(r"<[^<>]*>")  # template slot like <命令及结果>
BRACKETED_RE = re.compile(r"[（(]([^（）()]*)[）)]")
TAIL_PUNCT = "。.,，;；!！ "

# VERIFY, rule 1: a clause that is just one of these words (alone, or followed by a remark after a dash,
# colon, comma or bracket) says there is no result: "none", "无（纯文档）", "none - docs only", "同上"
BARE_RE = re.compile(
    r"^(?:none|na|null|nil|无|暂无|没有|略|同上|见上|如上|同前|-+|—+|…+|\.{2,}|\?+|？+)(?:\s*[-—–:：,，、(（\[【/|].*)?$",
    re.I | re.S)
# VERIFY, rule 2: a clause that starts with one of these says the check is still to come, was skipped or
# could not be done, whatever follows: "未运行测试", "稍后补充", "TODO: run pytest", "无法验证（环境缺依赖）"
NOT_YET_RE = re.compile(
    r"^(?:(?:n/a|not\s+applicable|not\s+(?:yet\s+)?(?:run|ran|verified|tested|executed|done|checked)|not\s+yet|"
    r"un(?:verified|tested|checked)|tbd|todo|to\s+do|to\s+be|will|pending|later|skip(?:ped)?(?!\s*\d))(?![A-Za-z0-9])|"
    r"待补|待定|待验证|待运行|待测|待跑|待核|待确认|稍后|回头|之后补|后续补|以后补|不适用|跳过(?!\s*\d)|"
    r"(?:尚未|还没有?|还未|暂未|并未|没有?|未)\s*(?:运行|跑|验证|执行|核实|核对|检查|测试(?!失败|报错|出错|错误)|测(?!试))|"
    r"无法\s*(?:验证|运行|跑|执行|核实|核对|检查|测))", re.I)
# BLOCKERS: only an explicit "nothing" is none
NONE_RE = re.compile(r"^(?:none|n/?a|null|nil|无|暂无|没有|-+|—+)?$", re.I)

FENCED = "（代码块）"
NOTE_UNVERIFIED = ("已收到完整的交付声明，不等于可归并：脚本不判断 VERIFY 里的结果是否通过，"
                   "归并前由主会话核对验证证据（实际运行的命令和结果）与提交")


def _uniq(xs):
    seen = []
    for x in xs:
        if x not in seen:
            seen.append(x)
    return seen


def _clean(v):
    """A field value without HTML comments, markdown emphasis and back-ticks around it."""
    return re.sub(r"<!--.*?-->", "", v, flags=re.S).strip().strip("*_` ").strip()


def _item(line):
    """A list line without its marker: "- x", "* x", "1. x" -> "x"."""
    s = line.strip()
    t = re.sub(r"^\d+[.)．](?:\s+|$)", "", s)
    return t.strip() if t != s else s.lstrip("-*+• ").strip()


def _says_nothing(clause):
    c = _item(_clean(clause))
    m = BRACKETED_RE.fullmatch(c)
    if m:  # （待补记）, (TBD): judged by what is inside; a bracketed result like (pytest 12 passed) is a real value
        c = m.group(1).strip()
    c = c.rstrip(TAIL_PUNCT).strip()
    return not c or bool(SLOT_RE.fullmatch(c) or BARE_RE.match(c) or NOT_YET_RE.match(c))


def no_result(v):
    """True when a VERIFY value shows no verification result: empty, a template slot, or every clause of it
    (clauses end at ；/ ; or a line break) is a placeholder or says the check is still to come. A prefix
    rule, not a word list: "未运行测试" and "稍后补充" are no result, "未运行 e2e；单元测试 12 passed" is one.
    It does not look at whether the result is a pass."""
    if not isinstance(v, str):
        return True
    s = _clean(v)
    return bool(SLOT_RE.fullmatch(s)) or all(_says_nothing(c) for c in re.split(r"[；;\n]", s))


def is_none(v):
    """True when a BLOCKERS value explicitly says there is nothing: empty, none / 无 / n/a, a template slot.
    Narrower than no_result() on purpose: "待定", "TBD" or "未验证" under BLOCKERS is an open question."""
    s = _clean(v)
    if SLOT_RE.fullmatch(s):
        return True

    def bare(x):
        return bool(NONE_RE.match(x.strip().rstrip(TAIL_PUNCT).strip()))
    # brackets are only dropped around the none words: （无）, none（均已验证）
    m = BRACKETED_RE.fullmatch(s)
    if m:
        return bare(m.group(1))
    m = re.fullmatch(r"(.*?)\s*[（(][^（）()]*[）)]", s)
    if m and m.group(1).strip():
        return bare(m.group(1))
    return bare(s)


def _status_word(v):
    """A STATUS value for comparison: no emphasis, upper case, one closing full stop dropped."""
    return re.sub(r"\s*[.。]$", "", _clean(v)).upper()


def _filled_status(v):
    """A STATUS somebody filled in (any state): not empty, not a placeholder, not the template's choice list."""
    s = _clean(v)
    return bool(s) and "|" not in s and not no_result(s) and len(set(STATUS_WORD_RE.findall(s.upper()))) < 2


def _outside_fences(lines):
    """Stripped lines; None for fence lines and everything inside a code block. A fence closes only on a
    line of the same character, at least as long as the opening one and with nothing after it (CommonMark),
    so a ```` block can show a ``` example without ending early."""
    fence = None  # (character, length) of the open fence
    for line in lines:
        t = line.strip()
        m = re.match(r"^(`{3,}|~{3,})(.*)$", t)
        if m and fence is None:
            fence = (m.group(1)[0], len(m.group(1)))
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= fence[1] and not m.group(2).strip():
            fence = None
        elif not fence:
            yield t
            continue
        yield None


def _section_fields(lines, indents, level):
    """Every STATUS / VERIFY / BLOCKERS of one section, in order of appearance.
    STATUS: its value. VERIFY: the value on its line or, when that is empty, the list / command lines right
    below it (a placeholder on the line is not rescued by what follows). BLOCKERS: the value on its line
    plus the list / command lines right below it; when the line itself is empty, prose and code blocks
    below it too. Anything hanging under BLOCKERS may be a blocker, so all of it is kept - except that
    when the report is a bullet list ("- BLOCKERS: none"), the bullets after it at the same depth are the
    next fields; only deeper ones belong to it."""
    out = {"STATUS": [], "VERIFY": [], "BLOCKERS": []}
    key = items = None  # the VERIFY / BLOCKERS that is still collecting lines
    empty = False       # its own line had no value
    floor = -1          # a list line continues a value only when indented deeper than this
    for l, indent in zip(lines, indents):
        if l is None:
            if key == "BLOCKERS" and empty and FENCED not in items:
                items.append(FENCED)
            continue
        h = ANY_HEAD_RE.match(l)
        if h and len(h.group(1)) <= level:
            break
        m = None if h else FIELD_RE.match(l)
        if m:
            key, val = m.group(1).upper(), m.group(2).strip().strip("*_ ").strip()
            if key == "STATUS":
                out["STATUS"].append(val)
                key = None
            else:
                items, empty = ([val] if val else []), not val
                floor = indent if re.match(r"[-*+]\s", l) else -1
                out[key].append(items)
            continue
        listed = bool(CONT_RE.match(l))
        if h or key is None or OTHER_FIELD_RE.match(l):
            key = None  # a sub-heading or another delivery field (CHANGES:, RISKS: ...) ends the value
        elif key == "VERIFY" and empty and listed:
            items.append(l)
        elif key == "BLOCKERS" and l and (empty or (listed and indent > floor)):
            items.append(_item(l))
        else:
            key = None  # a blank line or prose ends the value
    return out


def _nothing(reason):
    return {"delivered": False, "received": False, "mergeable": "no", "reason": reason}


def _judge(kind, statuses, verifies, blockers, verify_out=None):
    """The one rule for the text section and the done file (kind: "section" | "done_file").
    statuses: every STATUS value found; verifies: one list of result lines per VERIFY found; blockers: every
    line found under BLOCKERS. Delivered needs all of: no field repeated with a different value, STATUS
    exactly DONE, a VERIFY result, no blocker."""
    real = [" ".join(x for x in items if not no_result(x)) for items in verifies]
    found = [b for b in blockers if not is_none(b)]
    conflicts = {}
    if len(_uniq(_status_word(s) for s in statuses)) > 1:
        conflicts["STATUS"] = list(statuses)
    if len(_uniq(" ".join(t.split()) for t in real)) > 1:
        conflicts["VERIFY"] = [" ".join(items) for items in verifies]
    if conflicts:
        why = "conflicting_fields"
    elif not statuses or _status_word(statuses[0]) != "DONE":
        why = "status_not_done"
    elif not real or not real[0]:
        why = "without_verify"
    elif found:
        why = "with_blockers"  # a capability gap must not flow downstream (references/blockers.md section 4)
    else:
        why = None
    res = {"delivered": why is None, "received": any(_filled_status(s) for s in statuses),
           "mergeable": "no" if why else "unverified", "reason": "%s_%s" % (kind, why) if why else kind,
           "status": _clean(statuses[0]) if statuses else None}
    shown = (real[0] if real else "") or " ".join(x for items in verifies for x in items)
    if shown:
        res["verify"] = verify_out if why is None and verify_out is not None else shown
    res["blockers"] = found
    if conflicts:
        res["conflicts"] = conflicts
    if why is None:
        res["note"] = NOTE_UNVERIFIED
    return res


def check_delivery(text):
    """Judge the last '## 交付' section outside code blocks (see _judge)."""
    raw = text.splitlines()
    lines = list(_outside_fences(raw))
    heads = [(i, len(m.group(1))) for i, l in enumerate(lines) if l is not None for m in [HEAD_RE.match(l)] if m]
    if not heads:
        return _nothing("no_delivery_section")
    i, level = heads[-1]
    f = _section_fields(lines[i + 1:], [len(x) - len(x.lstrip()) for x in raw[i + 1:]], level)
    return _judge("section", f["STATUS"], f["VERIFY"], [b for items in f["BLOCKERS"] for b in items])


def _done_verify(v):
    if isinstance(v, str):
        return [v]
    if isinstance(v, list) and v and all(isinstance(x, str) and not no_result(x) for x in v):
        return list(v)
    return []  # true, numbers, objects, a list with a placeholder in it: no verification result


def _done_blockers(v):
    """A done file's blockers as lines of text. Whatever is not an explicit "none" counts: true, a number
    or an object is a blocker as well (kept as JSON text so the reader can see it)."""
    if isinstance(v, str):
        return [v]
    if isinstance(v, list):
        return [b for x in v for b in _done_blockers(x)]
    return [json.dumps(v, ensure_ascii=False)] if v else []


def check_done_file(path):
    """Judge the done file {"status", "verify", "blockers"} by the same rule as the text (see _judge).
    Keys are matched without regard to case (STATUS / Blockers, as the text spells them)."""
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return _nothing("done_file_unreadable")
    f = {"status": [], "verify": [], "blockers": []}
    for k, v in (d.items() if isinstance(d, dict) else ()):
        if isinstance(k, str) and k.strip().lower() in f:
            f[k.strip().lower()].append(v)
    return _judge("done_file", [s if isinstance(s, str) else "" for s in f["status"]],
                  [_done_verify(v) for v in f["verify"]], [b for v in f["blockers"] for b in _done_blockers(v)],
                  f["verify"][0] if len(f["verify"]) == 1 else None)


def cmd_delivered(a):
    r = check_done_file(a.done_file) if a.done_file else check_delivery(sys.stdin.read())
    return out(r, 0 if r["delivered"] else 1)


# =====================================================================================
# 5. layered verification: related tests in workers, full suite only for shared foundation
# =====================================================================================

# dependency manifests and their lock files, per ecosystem (file names, matched in any directory): a change to
# either side of a pair changes what every test runs against, so it escalates to the full suite
DEPENDENCY_FILES = (
    ("npm", ("package.json",), ("package-lock.json", "npm-shrinkwrap.json")),
    ("pnpm", ("package.json", "pnpm-workspace.yaml"), ("pnpm-lock.yaml",)),
    ("yarn", ("package.json",), ("yarn.lock",)),
    ("bun", ("package.json",), ("bun.lockb", "bun.lock")),
    ("poetry", ("pyproject.toml",), ("poetry.lock",)),
    ("uv", ("pyproject.toml",), ("uv.lock",)),
    ("pdm", ("pyproject.toml",), ("pdm.lock",)),
    ("pipenv", ("Pipfile",), ("Pipfile.lock",)),
    ("pip", ("setup.py", "setup.cfg", "requirements*.txt"), ()),
    ("go", ("go.mod", "go.work"), ("go.sum", "go.work.sum")),
    ("cargo", ("Cargo.toml",), ("Cargo.lock",)),
    ("bundler", ("Gemfile",), ("Gemfile.lock",)),
    ("composer", ("composer.json",), ("composer.lock",)),
    ("gradle", ("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"), ("gradle.lockfile",)),
    ("maven", ("pom.xml",), ()),
    ("swiftpm", ("Package.swift",), ("Package.resolved",)),
    ("pub", ("pubspec.yaml",), ("pubspec.lock",)),
)


def _dependency_globs():
    seen = []
    for _, manifests, locks in DEPENDENCY_FILES:
        for name in manifests + locks:
            g = "**/" + name
            if g not in seen:
                seen.append(g)
    return seen


DEFAULT_FOUNDATION = _dependency_globs() + [
    "**/tsconfig*.json",
    "**/vite.config.*", "**/vitest.config.*", "**/vitest.workspace.*", "**/jest.config.*",
    "**/webpack.config.*", "**/babel.config.*", "**/.eslintrc*", "**/eslint.config.*",
    "**/setupTests.*", "**/test/setup*", "**/test-utils/**", "**/testing/**", "**/__mocks__/**",
    "**/.storybook/**",
    "**/conftest.py", "**/Makefile", ".github/workflows/**",
]


def norm_path(p):
    """Repo-relative form: backslashes to '/', leading './' (only that prefix) removed."""
    p = str(p).replace("\\", "/")
    p = re.sub(r"/{2,}", "/", p)
    return re.sub(r"^(\./)+", "", p)


def glob_re(g):
    """Glob with ** (any depth), * (no slash), ? ; anchored at the path start."""
    g = norm_path(g)
    i, rx = 0, ""
    while i < len(g):
        c = g[i]
        if g.startswith("**/", i):
            rx += "(?:.*/)?"
            i += 3
            continue
        if g.startswith("**", i):
            rx += ".*"
            i += 2
            continue
        rx += {"*": "[^/]*", "?": "[^/]"}.get(c, re.escape(c))
        i += 1
    return re.compile("^" + rx + "$")


def match_any(path, globs):
    p = norm_path(path)
    return next((g for g in globs if glob_re(g).match(p)), None)


def test_scope(changed, foundation=None, require_full=False):
    globs = list(foundation or []) + DEFAULT_FOUNDATION
    hits = []
    for f in changed:
        g = match_any(f, globs)
        if g:
            hits.append({"file": f, "glob": g})
    if require_full:
        return {"scope": "full", "reason": "project_rule", "foundation_hits": hits}
    if hits:
        return {"scope": "full", "reason": "shared_foundation", "foundation_hits": hits}
    return {"scope": "related", "reason": "no_shared_foundation", "foundation_hits": []}


def cmd_test_scope(a):
    return out(test_scope(a.changed or [], a.foundation, a.require_full))


# =====================================================================================
# 6. batched merge: everything delivered this check-in merges and verifies as one group
# =====================================================================================

def _eta(v):
    x = num(v)
    if x is None and isinstance(v, str):
        try:
            x = float(v.strip())
        except ValueError:
            x = None
        x = x if x is not None and math.isfinite(x) else None
    return None if x is None else max(0.0, x)


def _under(path, key):
    """path equals key, or lies under directory key."""
    k = key.rstrip("/")
    return path == k or path.startswith(k + "/")


def _overlaps(a, b):
    return _under(a, b) or _under(b, a)


def _owner_ids(v):
    return {str(x) for x in v if x is not None} if isinstance(v, list) else ({str(v)} if v not in (None, "") else set())


def _owner_of(path, owners):
    """Most specific owner entry (exact file or enclosing directory). Returns (key, set) or None."""
    best = None
    for key, v in owners.items():
        if _under(path, key) and (best is None or len(key.rstrip("/")) > len(best[0].rstrip("/"))):
            best = (key, v)
    if best is None:
        return None
    ids = _owner_ids(best[1])
    return (best[0], ids) if ids else None


def _owned_inside(path, owners):
    """Owner entries strictly below path (path is a directory, or written like one): {key: ids}, unowned
    (null) entries left out. Each is more specific than anything above path, so its own ids decide."""
    return {k: ids for k, v in owners.items() if k.rstrip("/") != path.rstrip("/") and _under(k.rstrip("/"), path)
            for ids in [_owner_ids(v)] if ids}


def _list(v):
    if v is None:
        return []
    return [v] if isinstance(v, str) else list(v) if isinstance(v, list) else []


PATTERN_RE = re.compile(r"[*?]")


def merge_path(p, where):
    """A path as merge-group compares it: repo-relative, '.' and '..' folded ('src/a/../shared/x' ->
    'src/shared/x'), a trailing '/' kept (a directory). Ownership and overlap are decided on files and
    directories only, so a pattern (* or ?), an absolute path, the repository root or a path that leaves the
    repository is refused with ValueError instead of being silently compared as text. [ ] are literal."""
    if not isinstance(p, str):
        raise ValueError("%s: %r is not a path" % (where, p))
    s = norm_path(p)
    if PATTERN_RE.search(s):
        head = re.split(r"[^/]*[*?]", s, maxsplit=1)[0]
        hint = ("write %r for everything under that directory" % head) if head else "list the files"
        raise ValueError("%s: %r is a pattern; merge-group only takes files and directories (%s)" % (where, p, hint))
    if s.startswith("/") or re.match(r"^[A-Za-z]:/", s):
        raise ValueError("%s: %r is absolute; give the path relative to the repository root" % (where, p))
    parts = []
    for seg in s.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if not parts:
                raise ValueError("%s: %r leaves the repository" % (where, p))
            parts.pop()
            continue
        parts.append(seg)
    if not parts:
        raise ValueError("%s: %r is the repository root; name files or directories" % (where, p))
    is_dir = s.endswith("/") or s.split("/")[-1] in (".", "..")
    return "/".join(parts) + ("/" if is_dir else "")


def merge_owners(owners):
    """The owners table with merge_path keys; two keys that fold to the same path must agree."""
    res, seen = {}, {}
    for k, v in (owners or {}).items():
        key = merge_path(k, "owners key")
        same = seen.get(key.rstrip("/"))
        if same is not None and _owner_ids(res[same]) != _owner_ids(v):
            raise ValueError("owners keys %r and %r are the same path with different owners" % (same, k))
        if same is None:
            seen[key.rstrip("/")] = key
            res[key] = v
    return res


def merge_group(delivered, pending=(), owners=None, wait_max_min=10, merged=()):
    """One merge group for this check-in (see scale-out.md section 6). Raises ValueError for a path it cannot
    compare (merge_path). A dependency counts as met only when it merged earlier (`merged`) or joins this
    group first; one that is neither delivered, pending nor merged keeps the shard out (unknown_dependency)."""
    owners = merge_owners(owners)
    merged = {str(x) for x in merged}
    wait_max_min = max(0.0, wait_max_min)
    deferred, by_id, ids = [], {}, []
    dup = set()
    for d in delivered:
        i = d.get("id")
        if i is None or i == "":
            deferred.append({"id": None, "reason": "missing_id", "files": _list(d.get("files"))})
            continue
        i = str(i)
        if i in by_id:
            dup.add(i)
            continue
        by_id[i] = d
        ids.append(i)
    for i in dup:
        deferred.append({"id": i, "reason": "duplicate_id"})
    ids = [i for i in ids if i not in dup]
    pending_ids, soon, ignored = set(), [], []
    for p in pending:
        pid = None if p.get("id") is None else str(p.get("id"))
        if pid in by_id or pid in dup:
            ignored.append(pid)  # delivered wins over a stale pending entry
            continue
        pending_ids.add(pid)
        eta = _eta(p.get("eta_min"))
        if eta is not None and eta <= wait_max_min + EPS:
            soon.append((pid, eta))
    deps = {i: [str(x) for x in _list(by_id[i].get("depends_on"))] for i in ids}
    files_of = {}
    for i in ids:  # every path is checked up front, so a bad one fails the call whatever else is deferred
        v = by_id[i].get("files")
        if isinstance(v, (str, list)):
            files_of[i] = [merge_path(f, "delivered %s files" % i) for f in _list(v)]

    # cycles among delivered shards (self-dependency included)
    state, cyclic = {}, set()

    def visit(i, stack):
        state[i] = 1
        stack.append(i)
        for x in deps[i]:
            if x not in deps:
                continue
            if state.get(x) == 1:
                cyclic.update(stack[stack.index(x):])
            elif x not in state:
                visit(x, stack)
        stack.pop()
        state[i] = 2

    for i in ids:
        if i not in state:
            visit(i, [])
    order, seen = [], set()

    def topo(i):
        if i in seen:
            return
        seen.add(i)
        for x in deps[i]:
            if x in deps and x not in cyclic:
                topo(x)
        order.append(i)

    for i in ids:
        topo(i)
    group, claimed, in_group = [], {}, set()
    for i in order:
        if i in cyclic:
            deferred.append({"id": i, "reason": "dependency_cycle",
                             "with": sorted(x for x in deps[i] if x in cyclic)})
            continue
        bad = next((x for x in deps[i] if x in pending_ids or (x in by_id and x not in in_group) or x in dup), None)
        if bad:
            deferred.append({"id": i, "reason": "depends_on:%s" % bad})
            continue
        unknown = [x for x in deps[i] if x not in by_id and x not in pending_ids and x not in merged]
        if unknown:  # not delivered, not pending, not merged: nothing shows it is done
            deferred.append({"id": i, "reason": "unknown_dependency:%s" % unknown[0], "unknown": unknown})
            continue
        if i not in files_of:  # no file list: ownership and overlap cannot be checked
            deferred.append({"id": i, "reason": "files_unknown"})
            continue
        files = files_of[i]
        foreign, covers, inside = {}, {}, {}
        for f in files:
            o = _owner_of(f, owners)
            if o and i not in o[1]:
                foreign[f] = sorted(o[1])
            below = {k: sorted(ids) for k, ids in _owned_inside(f, owners).items() if i not in ids}
            if below:
                inside[f] = sorted(below)
                covers.update(below)
        if foreign:
            deferred.append({"id": i, "reason": "touches_owned_file", "files": sorted(foreign),
                             "owners": foreign})
            continue
        if covers:  # a directory over someone else's file: expand it to the changed files, then group again
            deferred.append({"id": i, "reason": "covers_owned_file", "files": sorted(inside),
                             "inside": inside, "owners": covers})
            continue
        clash = {f: c for f in files for c in claimed if _overlaps(f, c)}
        if clash:
            deferred.append({"id": i, "reason": "overlap", "files": sorted(clash),
                             "with": sorted({claimed[c] for c in clash.values()})})
            continue
        for f in files:
            claimed[f] = i
        group.append(i)
        in_group.add(i)
    res = {
        "group": group, "deferred": deferred,
        "verify_files": sorted(claimed),
        "wait_min": r1(max(e for _, e in soon)) if soon else 0,
        "wait_for": [p for p, _ in soon],
        "note": "merge in this order, then verify once over the union of files",
    }
    if ignored:
        res["ignored_pending"] = ignored
    return res


def _objs(d, key):
    v = d.get(key)
    if v is None:
        return []
    if not isinstance(v, list) or not all(isinstance(x, dict) for x in v):
        die("%s must be a list of objects" % key)
    return v


def cmd_merge_group(a):
    d = read_json_stdin()
    if not isinstance(d, dict):
        die("stdin must be an object {delivered, pending, owners}")
    owners = d.get("owners") or {}
    if not isinstance(owners, dict):
        die("owners must be an object {path: shard id}")
    merged = d.get("merged") or []
    if not isinstance(merged, list) or not all(isinstance(x, (str, int)) and not isinstance(x, bool) for x in merged):
        die("merged must be a list of shard ids that were merged earlier")
    w = num(d.get("wait_max_min"))
    try:
        r = merge_group(_objs(d, "delivered"), _objs(d, "pending"), owners,
                        w if w is not None else a.wait_max_min, merged)
    except ValueError as e:
        die(str(e))
    return out(r)


# ---- failure location -------------------------------------------------------------------

TEST_DIRS = {"test", "tests", "__tests__", "spec", "specs", "testing"}
SRC_ROOTS = {"src", "lib", "app", "source"}


def _parts(p):
    p = norm_path(p).lstrip("/")
    parts = [x for x in p.split("/") if x]
    return parts[:-1], (parts[-1] if parts else "")


def _dir_overlap(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _stem(base):
    s = base.split(".", 1)[0]
    s = re.sub(r"^test_", "", s)
    s = re.sub(r"(_test|_spec|Test|Tests|Spec)$", "", s)
    return s


def _mirror(da, db):
    """Same directory, or the same once test directories (tests/, __tests__/…) and one leading
    src/lib root are ignored: src/pkg/mod.py <-> tests/pkg/test_mod.py."""
    def key(d):
        d = [x for x in d if x not in TEST_DIRS]
        d = d[1:] if d and d[0] in SRC_ROOTS else d
        return d[1:] if d and d[0] == "main" else d  # Maven: src/main/java <-> src/test/java
    return da == db or key(da) == key(db)


def _same_file(a, b):
    a, b = norm_path(a), norm_path(b)
    if a == b:
        return True
    if a.startswith("/") != b.startswith("/"):  # absolute vs repo-relative
        rel, ab = (a, b) if b.startswith("/") else (b, a)
        return ab.endswith("/" + rel)
    return False


def _score(changed, failure):
    if _same_file(changed, failure):
        return 1000
    dc, bc = _parts(changed)
    df, bf = _parts(failure)
    ov = _dir_overlap(dc, df)
    if ov < 2:
        ov = 0  # sharing only the top-level directory (src/, lib/ ...) proves nothing
    if _stem(bc) and _stem(bc) == _stem(bf):
        if _mirror(dc, df):
            return 800 + ov
        return ov + 0.5 if ov else 0  # same name in an unrelated directory: only a tie-breaker
    return ov


LOCATE_NOTE = ("路径只决定排查顺序，不是结论：回退 revert_and_retest 后，在保留组 kept 上重跑 retest"
               "（为空时重跑整组校验）；通过才保留这一组，仍失败就对保留组再定位。没有重跑通过的分片不要照常合入")


def locate(group, failures):
    """In which order to investigate a failed group verification. A failing path points at the shard whose
    changes most plausibly caused it (exact file > test file of a changed file in the same or mirrored
    directory > deepest shared directory), but where a failure shows and what caused it can be in different
    modules. So a hit is where to look first (`check_first`), never a verdict: no shard is reported clean,
    and `next` names the shards to revert and the failures the kept group has to re-run before any of it
    stays merged. Ties below a test-pair match, failures no path explains and an empty failure list
    (every shard is a suspect) are bisected."""
    hits, unresolved = {}, []
    ids = _uniq(str(g.get("id")) for g in group)
    for fpath in failures:
        best, score = [], 0
        for g in group:
            s = max([_score(c, fpath) for c in _list(g.get("files"))] or [0])
            if s > score + EPS:
                best, score = [str(g.get("id"))], s
            elif abs(s - score) <= EPS and s > 0:
                best.append(str(g.get("id")))
        if score <= EPS or (len(best) > 1 and score < 800):
            unresolved.append({"failure": fpath, "candidates": best})
        else:
            for b in best:
                hits.setdefault(b, []).append(fpath)
    check_first = [i for i in ids if i in hits]
    tied = _uniq(c for u in unresolved for c in u["candidates"] if c not in hits)
    order = check_first + tied + [i for i in ids if i not in hits and i not in tied]
    if check_first:
        action, revert = "revert_and_retest", check_first
    else:  # bisect: inside the tied candidates when every failure has some, else over the whole group
        pool = tied if tied and all(u["candidates"] for u in unresolved) else order
        action, revert = "bisect", pool[: (len(pool) + 1) // 2]
    return {"check_first": check_first, "evidence": hits, "unresolved": unresolved,
            "next": {"action": action, "suspects": order, "revert_and_retest": list(revert),
                     "kept": [i for i in ids if i not in revert], "retest": list(failures),
                     "retest_scope": "failures" if failures else "group_check"},
            "note": LOCATE_NOTE}


def cmd_locate(a):
    d = read_json_stdin()
    if not isinstance(d, dict):
        die("stdin must be an object {group, failures}")
    group = _objs(d, "group")
    if any(g.get("id") is None for g in group):
        die("every group entry needs an id")
    failures = d.get("failures") or []
    if not isinstance(failures, list) or not all(isinstance(f, str) for f in failures):
        die("failures must be a list of paths")
    return out(locate(group, failures))


# =====================================================================================

def parse_now(s):
    if not s:
        return datetime.now(timezone.utc)
    d = parse_ts(s)
    if d is None:
        die("--now is not an ISO time: %r" % s)
    return d


def _typed(kind, lo, strict):
    def conv(v):
        try:
            x = kind(v)
        except ValueError:
            raise argparse.ArgumentTypeError("not a number: %r" % v)
        if not math.isfinite(x) or (x <= lo if strict else x < lo):
            raise argparse.ArgumentTypeError("must be %s %g" % (">" if strict else ">=", lo))
        return x
    return conv


POS_F, NONNEG_F = _typed(float, 0, True), _typed(float, 0, False)
POS_I, NONNEG_I = _typed(int, 0, True), _typed(int, 0, False)


def main(argv=None):
    ap = argparse.ArgumentParser(description="hq scale-out rules (see references/scale-out.md)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("shards", help="how many shards for a workload")
    p.add_argument("--units", type=POS_I, default=0)
    p.add_argument("--unit-min", type=POS_F, required=True)
    p.add_argument("--limit", type=POS_I, required=True,
                   help="concurrency limit (PLAYBOOK remote_concurrency / max_subtasks); no default on purpose")
    p.add_argument("--reserve", type=NONNEG_I, default=0,
                   help="slots kept for planned prerequisite/fix sessions (+1-2 with auto_resplit)")
    p.add_argument("--overhead-min", type=NONNEG_F, default=8.0)
    p.add_argument("--target-min", type=POS_F, default=40.0)
    p.add_argument("--max-overhead-ratio", type=NONNEG_F, default=0.3)
    p.add_argument("--units-file", help="one unit per line, optional TAB weight; prints the assignment")
    p.set_defaults(fn=cmd_shards)

    p = sub.add_parser("straggler", help="ETA per shard, re-split proposals and batch re-plan")
    p.add_argument("--target-min", type=POS_F, default=40.0)
    p.add_argument("--overhead-min", type=NONNEG_F, default=8.0)
    p.add_argument("--free-slots", type=NONNEG_I, default=0)
    p.add_argument("--now")
    p.set_defaults(fn=cmd_straggler)

    p = sub.add_parser("progress", help="parse the last HQ-PROGRESS line")
    p.add_argument("--file")
    p.set_defaults(fn=cmd_progress)

    p = sub.add_parser("delivered", help="has a 交付 report arrived and does it claim DONE (never says mergeable)")
    p.add_argument("--done-file")
    p.set_defaults(fn=cmd_delivered)

    p = sub.add_parser("test-scope", help="related tests or full suite for a worker")
    p.add_argument("--changed", nargs="*")
    p.add_argument("--foundation", nargs="*", help="extra shared-foundation globs (PLAYBOOK scale_out.shared_foundation)")
    p.add_argument("--require-full", action="store_true")
    p.set_defaults(fn=cmd_test_scope)

    p = sub.add_parser("merge-group", help="which delivered shards merge together this check-in")
    p.add_argument("--wait-max-min", type=NONNEG_F, default=10.0)
    p.set_defaults(fn=cmd_merge_group)

    p = sub.add_parser("locate", help="where to look first after a failed group verification, and what to re-run")
    p.set_defaults(fn=cmd_locate)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
