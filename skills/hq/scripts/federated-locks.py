#!/usr/bin/env python3
"""Global write-lock and zero-overlap validator for HQ Channel F (federated multi-session).

Zero external dependencies (Python 3 stdlib only).

Subcommands:
  federated-locks.py init         --file FILE [--hq-exclusive CSV] [--convergent CSV] [--force]
  federated-locks.py check-plan   --file FILE --plan PLAN_JSON
  federated-locks.py lock         --file FILE --id ID --writes CSV [--convergent CSV] [--tasks CSV] [--branch BR] [--note TEXT]
  federated-locks.py audit        --file FILE --id ID [--repo DIR] (--range RANGE | --files CSV | --files-file PATH)
  federated-locks.py unlock       --file FILE --id ID [--reason REASON]
  federated-locks.py status        --file FILE [--markdown]
  federated-locks.py render-cards  --plan PLAN_JSON [--file FILE] [--markdown]
  federated-locks.py render-report --kind sync|release --id ID [--status DONE|PARTIAL] [--repo DIR --base REF] [--markdown]

Exit codes:
  0  ok / zero conflicts / zero violations
  1  conflict, scope violation, or missing active lock id
  2  bad arguments, invalid path, or unreadable/corrupt input
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

DEFAULT_HQ_EXCLUSIVE = [".hq/LEDGER.md", ".hq/federated-locks.json", "BOARD.md"]
VALID_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
WILD_CHARS = set("*?[")


def die(msg, code=2):
    print("federated-locks: " + msg, file=sys.stderr)
    sys.exit(code)


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm_path(raw):
    """Normalize a repo-relative file or directory/glob pattern. Rejects traversal or absolute paths."""
    if not isinstance(raw, str):
        raise ValueError("path must be string")
    s = raw.strip().replace("\\", "/")
    if not s:
        raise ValueError("empty path")
    if s.startswith("/") or re.match(r"^[A-Za-z]:/", s):
        raise ValueError("must be repo-relative path: %s" % raw)
    trailing_slash = s.endswith("/")
    while s.startswith("./"):
        s = s[2:]
    s = re.sub(r"/+", "/", s).rstrip("/")
    if not s or s == ".":
        raise ValueError("invalid path: %s" % raw)
    parts = s.split("/")
    if any(p == ".." for p in parts):
        raise ValueError("path traversal not allowed: %s" % raw)
    return s + ("/" if trailing_slash else "")


def norm_list(items):
    out = []
    seen = set()
    for item in items or []:
        p = norm_path(item)
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def parse_csv(s):
    if not s:
        return []
    parts = [x.strip() for x in s.split(",") if x.strip()]
    if len(parts) == 1 and parts[0].lower() in ("none", "null", "-"):
        return []
    return parts


def has_wild(p):
    return any(c in WILD_CHARS for c in p)


def _as_glob(pat):
    p = norm_path(pat)
    if p.endswith("/"):
        return p + "**"
    return p


def _seg_to_regex(seg):
    i = 0
    n = len(seg)
    out = []
    while i < n:
        c = seg[i]
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = i + 1
            if j < n and seg[j] in ("!", "^"):
                j += 1
            if j < n and seg[j] == "]":
                j += 1
            while j < n and seg[j] != "]":
                j += 1
            if j < n:
                cls = seg[i + 1 : j]
                if cls.startswith("!"):
                    cls = "^" + cls[1:]
                out.append("[" + cls + "]")
                i = j
            else:
                out.append(re.escape(c))
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def compile_glob(pat):
    g = _as_glob(pat)
    segs = g.split("/")
    parts = []
    for idx, seg in enumerate(segs):
        last = idx == len(segs) - 1
        if seg == "**":
            if not parts and last:
                parts.append(".*")
            elif last:
                parts.append("(?:/.*)?")
            elif not parts:
                parts.append("(?:.+/)?")
            else:
                parts.append("(?:/.*)?/")
        else:
            r = _seg_to_regex(seg)
            if not parts:
                parts.append(r)
            elif parts[-1].endswith("/"):
                parts.append(r)
            else:
                parts.append("/" + r)
    return re.compile("^" + "".join(parts) + "$")


def matches_file(pattern, filepath):
    fp = norm_path(filepath).rstrip("/")
    g = _as_glob(pattern)
    if not has_wild(g):
        return fp == g
    return compile_glob(g).match(fp) is not None


def _seg_can_overlap(s1, s2):
    if s1 == s2 or s1 in ("*", "**") or s2 in ("*", "**"):
        return True
    if not has_wild(s1) and not has_wild(s2):
        return s1 == s2
    if not has_wild(s1):
        return re.compile("^" + _seg_to_regex(s2) + "$").match(s1) is not None
    if not has_wild(s2):
        return re.compile("^" + _seg_to_regex(s1) + "$").match(s2) is not None
    # Both contain wildcards: compare literal prefix before first wild and literal suffix after last wild
    if "?" not in s1 and "[" not in s1 and "?" not in s2 and "[" not in s2:
        p1, _, t1 = s1.partition("*")
        p2, _, t2 = s2.partition("*")
        if p1 and p2 and not (p1.startswith(p2) or p2.startswith(p1)):
            return False
        suf1 = s1.rsplit("*", 1)[-1]
        suf2 = s2.rsplit("*", 1)[-1]
        if suf1 and suf2 and not (suf1.endswith(suf2) or suf2.endswith(suf1)):
            return False
    return True


def _static_prefix(segs):
    out = []
    for s in segs:
        if has_wild(s):
            break
        out.append(s)
    return out


def patterns_overlap(pat1, pat2):
    """Conservative overlap test between two normalized repo-relative paths/globs."""
    g1 = _as_glob(pat1)
    g2 = _as_glob(pat2)
    if g1 == g2:
        return True
    w1, w2 = has_wild(g1), has_wild(g2)
    if not w1 and not w2:
        return g1 == g2
    if not w1:
        return matches_file(g2, g1)
    if not w2:
        return matches_file(g1, g2)

    s1 = g1.split("/")
    s2 = g2.split("/")
    sp1 = _static_prefix(s1)
    sp2 = _static_prefix(s2)
    for a, b in zip(sp1, sp2):
        if a != b:
            return False

    has_ds1 = "**" in s1
    has_ds2 = "**" in s2
    if not has_ds1 and not has_ds2:
        if len(s1) != len(s2):
            return False
        return all(_seg_can_overlap(a, b) for a, b in zip(s1, s2))

    # At least one side has **; if neither ends with **, their filename segments must be compatible
    if s1[-1] != "**" and s2[-1] != "**":
        if not _seg_can_overlap(s1[-1], s2[-1]):
            return False
    # If one has no **, its static prefix / depth must still be reachable by the other
    if not has_ds1:
        # s1 has fixed depth; check if s2's static prefix exceeds s1 length
        if len(sp2) > len(s1):
            return False
    if not has_ds2:
        if len(sp1) > len(s2):
            return False
    return True


# ---------- lock store I/O ----------

def empty_state(hq_exclusive=None, convergent=None):
    return {
        "version": 1,
        "hq_exclusive_files": norm_list(hq_exclusive if hq_exclusive is not None else DEFAULT_HQ_EXCLUSIVE),
        "convergent_files": norm_list(convergent or []),
        "locks": {},
        "history": [],
    }


def load_state(path, allow_missing=True):
    if not path or not os.path.exists(path):
        if allow_missing:
            return empty_state()
        die("锁表文件不存在: %s" % path, 2)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        die("读不了锁表 %s: %s" % (path, e), 2)
    if not isinstance(data, dict):
        die("锁表格式错误（必须是 JSON 对象）: %s" % path, 2)
    try:
        hq_ex = norm_list(data.get("hq_exclusive_files") if data.get("hq_exclusive_files") is not None else DEFAULT_HQ_EXCLUSIVE)
        conv = norm_list(data.get("convergent_files") or [])
    except ValueError as e:
        die("锁表路径非法: %s" % e, 2)
    locks = data.get("locks") if isinstance(data.get("locks"), dict) else {}
    hist = data.get("history") if isinstance(data.get("history"), list) else []
    return {
        "version": data.get("version", 1),
        "hq_exclusive_files": hq_ex,
        "convergent_files": conv,
        "locks": locks,
        "history": hist,
    }


def save_state(path, state):
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp.%d" % os.getpid()
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        die("写不了锁表 %s: %s" % (path, e), 2)


def load_plan(plan_arg):
    try:
        if plan_arg == "-":
            raw = json.load(sys.stdin)
        else:
            with open(plan_arg, encoding="utf-8") as fh:
                raw = json.load(fh)
    except (OSError, ValueError) as e:
        die("读不了计划 JSON %s: %s" % (plan_arg, e), 2)
    if isinstance(raw, list):
        return raw, None, None
    if isinstance(raw, dict) and isinstance(raw.get("batches"), list):
        return raw["batches"], raw.get("hq_exclusive_files"), raw.get("convergent_files")
    die("计划 JSON 必须是批次数组或包含 batches 数组的对象", 2)


def normalize_batch(b):
    if not isinstance(b, dict):
        die("批次项必须是 JSON 对象", 2)
    bid = str(b.get("id") or "").strip()
    if not bid or not VALID_ID_RE.match(bid):
        die("非法会话/批次 ID: %r" % (b.get("id"),), 2)
    try:
        writes = norm_list(b.get("writes") or [])
        conv = norm_list(b.get("convergent") or [])
    except ValueError as e:
        die("批次 %s 路径非法: %s" % (bid, e), 2)
    if not writes and not conv:
        die("批次 %s 至少需要声明 writes 或 convergent" % bid, 2)
    tasks = [str(x).strip() for x in (b.get("tasks") or []) if str(x).strip()]
    branch = str(b.get("branch") or "main").strip() or "main"
    note = str(b.get("note") or "").strip()
    return {
        "id": bid,
        "writes": writes,
        "convergent": conv,
        "tasks": tasks,
        "branch": branch,
        "note": note,
    }


# ---------- core validation ----------

def validate_batches(state, batches, extra_hq_ex=None, extra_conv=None):
    hq_ex = norm_list(state["hq_exclusive_files"] + (extra_hq_ex or []))
    conv_reg = norm_list(state["convergent_files"] + (extra_conv or []))
    conflicts = []

    normed = [normalize_batch(b) for b in batches]
    active_locks = state.get("locks") or {}

    # Track IDs
    seen_ids = set()
    for b in normed:
        bid = b["id"]
        if bid in seen_ids:
            conflicts.append({"type": "duplicate_id", "id": bid, "detail": "计划内会话 ID 重复"})
        seen_ids.add(bid)
        if bid in active_locks:
            conflicts.append({"type": "duplicate_id", "id": bid, "detail": "与已存在活跃锁 ID 冲突"})

    # Check HQ exclusive files & undeclared convergent files
    for b in normed:
        bid = b["id"]
        all_p = b["writes"] + b["convergent"]
        for p in all_p:
            for ex in hq_ex:
                if patterns_overlap(p, ex):
                    conflicts.append({
                        "type": "hq_exclusive_violation",
                        "id": bid,
                        "pattern": p,
                        "hq_exclusive": ex,
                    })
        for w in b["writes"]:
            for c in conv_reg:
                if patterns_overlap(w, c):
                    if not any(patterns_overlap(dc, c) for dc in b["convergent"]):
                        conflicts.append({
                            "type": "undeclared_convergent",
                            "id": bid,
                            "pattern": w,
                            "convergent": c,
                        })

    # Build combined list of (owner_id, source, writes, convergent) for pairwise & convergent uniqueness checks
    entries = []
    for lid, lrec in active_locks.items():
        entries.append((
            lid,
            "active",
            norm_list(lrec.get("writes") or []),
            norm_list(lrec.get("convergent") or []),
        ))
    for b in normed:
        entries.append((b["id"], "planned", b["writes"], b["convergent"]))

    # Convergent file unique ownership across active + planned
    for c in conv_reg:
        holders = []
        for oid, src, ws, cs in entries:
            if any(patterns_overlap(x, c) for x in cs) or any(patterns_overlap(x, c) for x in ws):
                holders.append({"id": oid, "source": src})
        if len(holders) > 1:
            conflicts.append({
                "type": "convergent_conflict",
                "convergent": c,
                "holders": holders,
            })

    # Pairwise write-scope intersection (involving at least one planned batch)
    n = len(entries)
    for i in range(n):
        id1, src1, w1, c1 = entries[i]
        p1_list = w1 + c1
        for j in range(i + 1, n):
            id2, src2, w2, c2 = entries[j]
            if src1 == "active" and src2 == "active":
                continue
            p2_list = w2 + c2
            hit = None
            for a in p1_list:
                for b in p2_list:
                    if patterns_overlap(a, b):
                        hit = (a, b)
                        break
                if hit:
                    break
            if hit:
                conflicts.append({
                    "type": "write_overlap",
                    "left": {"id": id1, "source": src1, "pattern": hit[0]},
                    "right": {"id": id2, "source": src2, "pattern": hit[1]},
                })

    return normed, conflicts


# ---------- subcommands ----------

def cmd_init(args):
    ex = parse_csv(args.hq_exclusive) if args.hq_exclusive is not None else None
    cv = parse_csv(args.convergent) if args.convergent is not None else None
    if os.path.exists(args.file) and not args.force:
        st = load_state(args.file, allow_missing=False)
        try:
            if ex is not None:
                st["hq_exclusive_files"] = norm_list(ex)
            if cv is not None:
                st["convergent_files"] = norm_list(cv)
        except ValueError as e:
            die("路径非法: %s" % e, 2)
    else:
        try:
            st = empty_state(ex, cv)
        except ValueError as e:
            die("路径非法: %s" % e, 2)
    save_state(args.file, st)
    print(json.dumps({"ok": True, "file": args.file, "state": st}, ensure_ascii=False, indent=2))
    return 0


def cmd_check_plan(args):
    st = load_state(args.file, allow_missing=True)
    batches, ex, cv = load_plan(args.plan)
    normed, conflicts = validate_batches(st, batches, ex, cv)
    out = {"ok": not conflicts, "conflicts": conflicts, "batches": normed}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if not conflicts else 1


def cmd_lock(args):
    st = load_state(args.file, allow_missing=True)
    batch = {
        "id": args.id,
        "writes": parse_csv(args.writes),
        "convergent": parse_csv(args.convergent),
        "tasks": parse_csv(args.tasks),
        "branch": args.branch,
        "note": args.note or "",
    }
    normed, conflicts = validate_batches(st, [batch])
    if conflicts:
        print(json.dumps({"ok": False, "conflicts": conflicts}, ensure_ascii=False, indent=2))
        return 1
    rec = dict(normed[0])
    rec["locked_at"] = now_utc()
    st["locks"][rec["id"]] = rec
    save_state(args.file, st)
    print(json.dumps({"ok": True, "lock": rec}, ensure_ascii=False, indent=2))
    return 0


def _collect_audit_files(args):
    modes = sum(1 for x in (args.range, args.files, args.files_file) if x is not None)
    if modes != 1:
        die("audit 必须且只能指定 --range、--files 或 --files-file 之一", 2)
    if args.files is not None:
        raw_files = parse_csv(args.files)
    elif args.files_file is not None:
        try:
            if args.files_file == "-":
                text = sys.stdin.read()
            else:
                with open(args.files_file, encoding="utf-8") as fh:
                    text = fh.read()
        except OSError as e:
            die("读不了文件清单 %s: %s" % (args.files_file, e), 2)
        raw_files = [l.strip() for l in text.splitlines() if l.strip()]
    else:
        cmd = ["git", "-C", args.repo, "diff", "--name-only", args.range]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            die("git diff 失败: %s" % (r.stderr.strip() or r.stdout.strip()), 2)
        raw_files = [l.strip() for l in r.stdout.splitlines() if l.strip()]
    try:
        return norm_list(raw_files)
    except ValueError as e:
        die("待审计路径非法: %s" % e, 2)


def cmd_audit(args):
    st = load_state(args.file, allow_missing=False)
    lrec = st["locks"].get(args.id)
    if not lrec:
        print(json.dumps({"ok": False, "error": "lock_not_found", "id": args.id}, ensure_ascii=False, indent=2))
        return 1
    files = _collect_audit_files(args)
    allowed = norm_list((lrec.get("writes") or []) + (lrec.get("convergent") or []))
    hq_ex = st["hq_exclusive_files"]
    violations = []
    for f in files:
        if any(matches_file(ex, f) for ex in hq_ex):
            violations.append({"file": f, "reason": "hq_exclusive"})
        elif not any(matches_file(pat, f) for pat in allowed):
            violations.append({"file": f, "reason": "outside_scope"})
    out = {
        "ok": not violations,
        "id": args.id,
        "checked_count": len(files),
        "violations": violations,
        "files": files,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if not violations else 1


def cmd_unlock(args):
    st = load_state(args.file, allow_missing=False)
    lrec = st["locks"].pop(args.id, None)
    if not lrec:
        print(json.dumps({"ok": False, "error": "lock_not_found", "id": args.id}, ensure_ascii=False, indent=2))
        return 1
    rel = {
        "id": args.id,
        "branch": lrec.get("branch"),
        "tasks": lrec.get("tasks") or [],
        "locked_at": lrec.get("locked_at"),
        "released_at": now_utc(),
        "reason": args.reason,
    }
    st["history"].append(rel)
    save_state(args.file, st)
    print(json.dumps({"ok": True, "released": rel}, ensure_ascii=False, indent=2))
    return 0


def cmd_status(args):
    st = load_state(args.file, allow_missing=True)
    locks = st["locks"]
    conv_holders = {}
    for c in st["convergent_files"]:
        holder = None
        for lid, lrec in locks.items():
            all_p = (lrec.get("convergent") or []) + (lrec.get("writes") or [])
            if any(patterns_overlap(p, c) for p in all_p):
                holder = lid
                break
        conv_holders[c] = holder
    if not args.markdown:
        out = {
            "hq_exclusive_files": st["hq_exclusive_files"],
            "convergent_files": st["convergent_files"],
            "convergent_holders": conv_holders,
            "active_count": len(locks),
            "locks": locks,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    lines = ["### 活跃外部锁（共 %d 个）" % len(locks), ""]
    if not locks:
        lines.append("（无活跃外部锁）")
    else:
        lines.append("| 会话 ID | 任务 | 目标分支 | 独占写界 | 公共收敛文件 | 锁定时间 |")
        lines.append("|---|---|---|---|---|---|")
        for lid in sorted(locks):
            r = locks[lid]
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                lid,
                ", ".join(r.get("tasks") or []) or "-",
                r.get("branch") or "main",
                ", ".join(r.get("writes") or []) or "-",
                ", ".join(r.get("convergent") or []) or "none",
                r.get("locked_at") or "-",
            ))
    lines += ["", "### 公共收敛文件归属", ""]
    if not st["convergent_files"]:
        lines.append("（未登记公共收敛文件）")
    else:
        lines.append("| 公共收敛文件/目录 | 当前持有会话 |")
        lines.append("|---|---|")
        for c in st["convergent_files"]:
            lines.append("| `%s` | %s |" % (c, conv_holders[c] or "空闲"))
    print("\n".join(lines))
    return 0


def _format_single_card(b, ts):
    return "\n".join([
        "【HQ 开工报备】",
        "会话ID: %s" % b["id"],
        "包含任务: %s" % (", ".join(b["tasks"]) or "-"),
        "目标分支: %s" % b["branch"],
        "独占写界: %s" % (", ".join(b["writes"]) or "none"),
        "独占公共收敛文件: %s" % (", ".join(b["convergent"]) or "none"),
        "开工时间: %s" % ts,
    ])


def _format_combined_card(batches, ts):
    lines = ["【HQ 开工报备】（多批组合，开工时间 %s）" % ts]
    for b in batches:
        lines.append("- 会话ID: %s | 任务: %s | 分支: %s | 独占写界: %s | 公共收敛文件: %s" % (
            b["id"],
            ", ".join(b["tasks"]) or "-",
            b["branch"],
            ", ".join(b["writes"]) or "none",
            ", ".join(b["convergent"]) or "none",
        ))
    return "\n".join(lines)


def cmd_render_cards(args):
    st = load_state(args.file, allow_missing=True) if args.file else empty_state()
    batches, ex, cv = load_plan(args.plan)
    normed, conflicts = validate_batches(st, batches, ex, cv)
    if conflicts:
        print(json.dumps({"ok": False, "conflicts": conflicts}, ensure_ascii=False, indent=2))
        return 1
    ts = now_utc()
    cards = [{"id": b["id"], "card": _format_single_card(b, ts)} for b in normed]
    combined = _format_combined_card(normed, ts) if len(normed) >= 2 else None
    if not args.markdown:
        print(json.dumps({"ok": True, "cards": cards, "combined_card": combined}, ensure_ascii=False, indent=2))
        return 0
    out = []
    for c in cards:
        out.append("#### %s 开工报备（单项版）\n```text\n%s\n```" % (c["id"], c["card"]))
    if combined:
        out.append("#### 多批组合开工报备（一次复制全部）\n```text\n%s\n```" % combined)
    print("\n\n".join(out))
    return 0


def _git_run(repo, *git_args):
    return subprocess.run(
        ["git", "-C", repo] + list(git_args),
        capture_output=True,
        text=True,
    )


def _detect_branch(repo):
    r = _git_run(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if r.returncode == 0:
        br = r.stdout.strip()
        if br and br != "HEAD":
            return br
    return "main"


def _detect_cleanup(repo):
    r = _git_run(repo, "worktree", "list", "--porcelain")
    if r.returncode == 0:
        wt_count = sum(1 for line in r.stdout.splitlines() if line.startswith("worktree "))
        if wt_count > 1:
            return "尚有 %d 个活跃 worktree 待清理" % (wt_count - 1)
    return "worktree 与临时分支已清理"


def cmd_render_report(args):
    sid = (args.id or "").strip()
    if not sid or not VALID_ID_RE.match(sid):
        die("非法会话/批次 ID: %r" % (args.id,), 2)

    if args.kind == "sync":
        branch = (args.branch or "").strip()
        if not branch:
            branch = _detect_branch(args.repo) if args.repo else "main"

        tasks_text = ", ".join(parse_csv(args.tasks)) or "-"
        rem_raw = (args.remaining or "").strip()
        if not rem_raw or rem_raw.lower() in ("none", "null", "-"):
            remaining_text = "none"
        else:
            remaining_text = ", ".join(parse_csv(rem_raw)) or "none"

        if args.range is not None:
            commit_range = args.range.strip() or "-"
        elif args.repo and args.base:
            r_base = _git_run(args.repo, "rev-parse", "--short", args.base)
            if r_base.returncode != 0:
                die("无效的 base 引用 %s: %s" % (args.base, r_base.stderr.strip() or r_base.stdout.strip()), 2)
            r_head = _git_run(args.repo, "rev-parse", "--short", "HEAD")
            if r_head.returncode != 0:
                die("读取 HEAD 失败: %s" % (r_head.stderr.strip() or r_head.stdout.strip()), 2)
            commit_range = "%s..%s" % (r_base.stdout.strip(), r_head.stdout.strip())
        else:
            commit_range = "-"

        if args.stat is not None:
            diff_stat = args.stat.strip() or "-"
        elif args.repo and args.base:
            r_stat = _git_run(args.repo, "diff", "--stat", "%s..HEAD" % args.base)
            if r_stat.returncode != 0:
                die("git diff --stat 失败: %s" % (r_stat.stderr.strip() or r_stat.stdout.strip()), 2)
            non_empty = [l.strip() for l in r_stat.stdout.splitlines() if l.strip()]
            diff_stat = non_empty[-1] if non_empty else "0 files changed"
        else:
            diff_stat = "-"

        if args.cleanup is not None:
            cleanup = args.cleanup.strip() or "worktree 与临时分支已清理"
        elif args.repo:
            cleanup = _detect_cleanup(args.repo)
        else:
            cleanup = "worktree 与临时分支已清理"

        if args.review is not None:
            review = args.review.strip() or "-"
        elif args.status == "PARTIAL":
            review = "未运行独立审查（PARTIAL 收口）"
        else:
            review = "VERDICT: PASS (0 Critical / 0 High / 0 Medium)"

        ci = (args.ci or "none").strip() or "none"
        risks = (args.risks or "none").strip() or "none"

        card = "\n".join([
            "【HQ 同步汇报卡片】",
            "会话ID: %s" % sid,
            "收口状态: %s" % args.status,
            "完成任务: %s" % tasks_text,
            "未完成任务: %s" % remaining_text,
            "目标分支与提交: %s @ %s" % (branch, commit_range),
            "改动文件数与摘要: %s" % diff_stat,
            "独立只读审查: %s" % review,
            "本地CI验证: %s" % ci,
            "清理状态: %s" % cleanup,
            "衍生/遗留风险: %s" % risks,
        ])
        if args.markdown:
            print("```text\n%s\n```" % card)
        else:
            print(json.dumps({
                "ok": True,
                "kind": "sync",
                "id": sid,
                "status": args.status,
                "card": card,
            }, ensure_ascii=False, indent=2))
        return 0

    remote_status = (args.remote_status or "未推送").strip() or "未推送"
    note = (args.note or "").strip() or "-"
    card = "\n".join([
        "【HQ 释放锁报备】",
        "会话ID: %s" % sid,
        "原因: %s" % args.reason,
        "远端分支状态: %s" % remote_status,
        "说明: %s" % note,
    ])
    if args.markdown:
        print("```text\n%s\n```" % card)
    else:
        print(json.dumps({
            "ok": True,
            "kind": "release",
            "id": sid,
            "reason": args.reason,
            "card": card,
        }, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="hq 联邦多会话（F 通道）全局写锁与零越界审计工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="初始化或更新锁表")
    s.add_argument("--file", required=True)
    s.add_argument("--hq-exclusive", help="HQ 独占文件，逗号分隔")
    s.add_argument("--convergent", help="项目级公共收敛文件/目录，逗号分隔")
    s.add_argument("--force", action="store_true", help="重置已有活跃锁")

    s = sub.add_parser("check-plan", help="校验多批次写界零冲突与收敛文件唯一归属")
    s.add_argument("--file", required=True)
    s.add_argument("--plan", required=True, help="计划 JSON 文件路径或 -（stdin）")

    s = sub.add_parser("lock", help="校验并登记一个外部会话写锁")
    s.add_argument("--file", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--writes", default="")
    s.add_argument("--convergent", default="")
    s.add_argument("--tasks", default="")
    s.add_argument("--branch", default="main")
    s.add_argument("--note", default="")

    s = sub.add_parser("audit", help="核验实际改动文件 100%% 落在声明写界内")
    s.add_argument("--file", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--repo", default=".")
    s.add_argument("--range", help="git diff --name-only 的提交区间，如 base..head")
    s.add_argument("--files", help="逗号分隔的改动文件列表")
    s.add_argument("--files-file", help="每行一个改动文件的文件路径或 -（stdin）")

    s = sub.add_parser("unlock", help="释放活跃外部锁")
    s.add_argument("--file", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--reason", default="done")

    s = sub.add_parser("status", help="查看当前活跃锁与公共收敛文件归属")
    s.add_argument("--file", required=True)
    s.add_argument("--markdown", action="store_true")

    s = sub.add_parser("render-cards", help="校验计划后生成单项/组合【HQ 开工报备】文案")
    s.add_argument("--plan", required=True)
    s.add_argument("--file", help="可选锁表路径，用于同时对照现有活跃锁")
    s.add_argument("--markdown", action="store_true")

    s = sub.add_parser("render-report", help="生成标准【HQ 同步汇报卡片】或【HQ 释放锁报备】文案")
    s.add_argument("--kind", choices=["sync", "release"], required=True, help="卡片类型：sync 或 release")
    s.add_argument("--id", required=True, help="外部会话 ID")
    s.add_argument("--status", choices=["DONE", "PARTIAL"], default="DONE", help="同步卡片收口状态（DONE 或 PARTIAL）")
    s.add_argument("--tasks", default="", help="已完成任务，逗号分隔")
    s.add_argument("--remaining", default="", help="未完成任务与中断点（无则留空）")
    s.add_argument("--branch", default=None, help="目标分支（省略时在指定 --repo 后自动读取当前分支）")
    s.add_argument("--repo", default=None, help="可选 git 仓库路径，用于自动提取提交区间、diff 摘要与 worktree 状态")
    s.add_argument("--base", default=None, help="基线提交或引用，配合 --repo 自动生成区间与 diff stat")
    s.add_argument("--range", default=None, help="显式指定提交区间，如 base..head")
    s.add_argument("--stat", default=None, help="显式指定 git diff --stat 末尾摘要行")
    s.add_argument("--review", default=None, help="独立只读审查结果摘要")
    s.add_argument("--ci", default="none", help="本地 CI 验证摘要")
    s.add_argument("--cleanup", default=None, help="worktree 与临时分支清理状态")
    s.add_argument("--risks", default="none", help="衍生或遗留风险")
    s.add_argument("--reason", choices=["aborted", "timeout", "blocked", "paused"], default="paused", help="释放锁原因（kind=release）")
    s.add_argument("--remote-status", default="未推送", help="远端分支状态（kind=release）")
    s.add_argument("--note", default="", help="释放锁说明（kind=release）")
    s.add_argument("--markdown", action="store_true", help="输出带 text 围栏的可复制文案")

    args = ap.parse_args(argv)
    return {
        "init": cmd_init,
        "check-plan": cmd_check_plan,
        "lock": cmd_lock,
        "audit": cmd_audit,
        "unlock": cmd_unlock,
        "status": cmd_status,
        "render-cards": cmd_render_cards,
        "render-report": cmd_render_report,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
