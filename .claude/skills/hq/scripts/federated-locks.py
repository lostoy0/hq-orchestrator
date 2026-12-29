#!/usr/bin/env python3
"""Global write-lock and zero-overlap validator for HQ Channel F (federated multi-session).

Zero external dependencies (Python 3 stdlib only).

Subcommands:
  federated-locks.py init         --file FILE [--hq-exclusive CSV] [--convergent CSV] [--handoff-file PATH] [--force]
                                  (the only command that creates a lock table)
  federated-locks.py check-plan   --file FILE --plan PLAN_JSON
  federated-locks.py lock         --file FILE --id ID [--writes CSV] [--convergent CSV] [--tasks CSV] [--branch BR] [--note TEXT]
                                  [--model M] [--effort E] [--executor X]
                                  (same id as a pending reservation => converts it to active, keeping the union of the
                                   reserved and the given write scopes, convergent files and plan-level exclusive files)
  federated-locks.py audit        --file FILE --id ID [--repo DIR] (--target REF --candidate REF | --range A..B | --files CSV | --files-file PATH)
                                  [--allow-empty] [--ignore-worktree]
                                  (audits merge-base(target, candidate)..candidate with --no-renames / NUL-split names;
                                   zero files fails unless --allow-empty; uncommitted items of the candidate's worktree are listed)
  federated-locks.py unlock       --file FILE --id ID [--reason REASON]   (also cancels a pending reservation)
  federated-locks.py status        --file FILE [--markdown]
  federated-locks.py render-cards  --plan PLAN_JSON [--file FILE] [--reserve [--ttl-h H] [--pack-id ID]] [--markdown]
  federated-locks.py render-report --kind sync|release --id ID [--status DONE|PARTIAL] [--tasks CSV] [--remaining TEXT]
                                  [--repo DIR --base REF] [--review TEXT] [--ci TEXT] [--cleanup TEXT] [--risks TEXT]
                                  [--model M --effort E --executor X --minutes N] [--markdown]
                                  (fields the caller does not supply are rendered as 未提供; contradictory fields exit 2)

Write scopes: a path without * or ? means "this file, or everything under this directory"; a trailing "/" marks a
directory (`**/migrations/`); a pattern with * or ? matches only the paths it spells out; `**` is a whole segment
matching any number of directories; `*` and `?` stay inside one segment;
`[` and `]` are ordinary characters (Next.js routes such as app/[slug]/page.tsx). Names that differ only in case
are the same file when the lock table sits on a case-insensitive volume (HQ_FED_CASE=sensitive|insensitive
overrides the probe). File names that git reports are compared exactly as git prints them.

Plan batches may carry optional pack metadata: title, tier (T0-T4), model, effort, est_min, pack_id, kind, risk (0-2),
hard_verify (both accepted, no effect on effort), stuck. With tier and model but no effort, the effort comes from tier_effort.py (per model family); render-prompt
puts a ⚠ in the pack header when the model is too weak for the tier or the given effort differs from the recommended one.
Pending reservations (render-cards --reserve) occupy write scopes like active locks until they
expire (default 24h) or are converted by `lock` / cancelled by `unlock`.
init, lock, unlock and render-cards --reserve hold an exclusive fcntl lock on FILE.lock for their whole
read-check-write of the table (no fcntl, e.g. Windows: a warning, and no mutual exclusion).

Exit codes:
  0  ok / zero conflicts / zero violations
  1  conflict, scope violation, audit with nothing to check, or no active lock with that id
  2  bad input of any kind: bad arguments or paths, non-finite numbers, wrong JSON types, a missing or malformed
     lock table (left untouched), contradictory render-report fields, or an unexpected internal error
"""
import argparse
import contextlib
import datetime
import errno
import functools
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import time
import traceback

try:
    import fcntl
except ImportError:  # Windows: no fcntl; the table transaction then runs without mutual exclusion
    fcntl = None

DEFAULT_HANDOFF_FILE = ".hq/handoff-hq.md"
DEFAULT_HQ_EXCLUSIVE = [".hq/LEDGER.md", ".hq/federated-locks.json", "BOARD.md", DEFAULT_HANDOFF_FILE]
VALID_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
WILD_CHARS = set("*?")
VALID_TIER_RE = re.compile(r"^T[0-4]$")
# none–max 是服务端推理档位；ultra / persistent 是 Codex 客户端模式（2026-12-12 codex-cli 0.177.3 实测，见 hosts/codex.md）
VALID_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")
CODEX_CLIENT_MODES = {
    "ultra": "Codex 客户端模式：最高推理 + 自动分派子任务",
    "persistent": "Codex 客户端模式：长任务持续工作，需 codex-cli 0.177.0 以上",
}
KINDS = ("code", "docs", "research", "review", "config")


def _load_tier_effort():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tier_effort.py")
    spec = importlib.util.spec_from_file_location("hq_tier_effort", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


TS_FMT = "%Y-%m-%dT%H:%M:%SZ"
DEFAULT_PENDING_TTL_H = 24
LOCK_WAIT_S = 30


def die(msg, code=2):
    print("federated-locks: " + msg, file=sys.stderr)
    sys.exit(code)


def now_dt():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def now_utc():
    return now_dt().strftime(TS_FMT)


def parse_ts(raw):
    try:
        return datetime.datetime.strptime(str(raw), TS_FMT).replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None


def finite_number(raw, what):
    """float(raw), or exit 2 when it is not a finite number (NaN and infinity included)."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        die("%s 不是数字: %r" % (what, raw), 2)
    if not math.isfinite(v):
        die("%s 必须是有限的数字，不能是 %r" % (what, raw), 2)
    return v


# ---------- paths ----------
# Text that is never part of a write scope but turns up when a card is copied by hand: Markdown backticks and
# escapes, the "|" before the next column of the combined card, full-width separators, quotes, the template's
# <placeholders>, a label left in front ("独占写界: ...").
_JUNK_CHARS = (
    ("`", "反引号（Markdown 代码标记）"),
    ("|", "竖线（组合卡片里下一栏的分隔）"),
    ('"', "双引号"),
    ("，", "全角逗号（多个写界用英文逗号分隔）"),
    ("、", "顿号（多个写界用英文逗号分隔）"),
    ("；", "全角分号"),
    ("：", "全角冒号（像是没删掉的栏目名）"),
    ("。", "句号"),
    ("\u3000", "全角空格"),
    ("<", "尖括号（模板占位符）"),
    (">", "尖括号（模板占位符）"),
)
_JUNK_PATTERNS = (
    (re.compile(r"[:;]\s"), "后面跟空格的冒号或分号（像是没删掉的栏目名或分隔符）"),
    (re.compile(r"\\[*?\[\]_]"), "Markdown 转义（如 \\*，原样写 * 即可）"),
    (re.compile(r"[\x00-\x1f\x7f]"), "换行或控制字符"),
)


def _reject_junk(s):
    for ch, why in _JUNK_CHARS:
        if ch in s:
            raise ValueError("写界 %r 里有不像路径的字符 %r：%s" % (s, ch, why))
    for rx, why in _JUNK_PATTERNS:
        m = rx.search(s)
        if m:
            raise ValueError("写界 %r 里有 %r：%s" % (s, m.group(0), why))
    if len(s) > 1 and s[0] == s[-1] == "'":
        raise ValueError("写界 %r 带着引号：去掉引号" % s)
    if s.count("{") != s.count("}") or re.search(r"\{[^{}]*,[^{}]*\}", s):
        raise ValueError("写界 %r 里有花括号展开写法（如 {a,b}，或被逗号拆开后剩下的半边）：脚本不展开花括号，逐条列出" % s)


def norm_path(raw, strict=False):
    """Normalize a write scope (file, directory or pattern) to a repo-relative path.

    A trailing "/" (a directory) is kept. Rejects absolute paths, `~`, `..` and empty input. strict=True is for
    scopes typed or pasted in this run (CLI lists, plan JSON); it also rejects text that is clearly not a path —
    card-copy leftovers, `**` glued to other characters, unexpanded braces — instead of storing it as a scope
    that protects nothing. Entries already in the table are read with strict=False so old tables keep working.
    """
    if not isinstance(raw, str):
        raise ValueError("路径必须是字符串: %r" % (raw,))
    s = raw.strip()
    if not s:
        raise ValueError("空路径")
    if strict:
        _reject_junk(s)
    s = s.replace("\\", "/")
    if s.startswith("/") or re.match(r"^[A-Za-z]:/", s) or s == "~" or s.startswith("~/"):
        raise ValueError("必须是仓库内的相对路径: %s" % raw)
    trailing_slash = s.endswith("/")
    parts = [p for p in s.split("/") if p not in ("", ".")]
    if not parts:
        raise ValueError("非法路径: %s" % raw)
    if ".." in parts:
        raise ValueError("不允许 ..（路径要在仓库内）: %s" % raw)
    if strict:
        glued = [p for p in parts if "**" in p and p != "**"]
        if glued:
            raise ValueError("写界 %r 里的 ** 没有单独成段（%s）：跨目录写成 a/**/b、a/**，一层之内用 *；"
                             "多个写界用英文逗号分隔" % (raw, glued[0]))
    return "/".join(parts) + ("/" if trailing_slash else "")


def norm_file(raw):
    """A changed file's name as git (or a caller's file list) gives it, kept exactly: no whitespace trimming and
    no backslash rewriting, because those are legal characters in a git path. Only `.` and empty segments — which
    a path from git never has — are dropped; absolute paths and `..` are rejected."""
    if not isinstance(raw, str) or raw == "":
        raise ValueError("空文件名")
    if raw.startswith("/"):
        raise ValueError("必须是仓库内的相对路径: %r" % raw)
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if not parts:
        raise ValueError("非法文件名: %r" % raw)
    if ".." in parts:
        raise ValueError("不允许 ..: %r" % raw)
    return "/".join(parts)


def norm_list(items, strict=False):
    out = []
    seen = set()
    for item in items or []:
        p = norm_path(item, strict=strict)
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def union(*lists):
    out = []
    for lst in lists:
        for x in lst or []:
            if x not in out:
                out.append(x)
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


# ---------- case ----------
_FOLD = False


def case_insensitive_at(path):
    """True when the volume holding `path` treats names that differ only in case as one entry.

    Read-only probe: walk up from `path` to the first existing entry whose name has cased letters and stat it
    under the case-swapped name; same inode means case-insensitive, no such entry (or a different file) means
    case-sensitive. HQ_FED_CASE=insensitive|sensitive overrides the probe (tests, odd mounts). With nothing to
    probe, assume insensitive: that side reports more overlaps, never fewer.
    """
    env = os.environ.get("HQ_FED_CASE", "").strip().lower()
    if env in ("insensitive", "sensitive"):
        return env == "insensitive"
    p = os.path.abspath(path or ".")
    while True:
        parent, name = os.path.split(p)
        if name and name.swapcase() != name:
            try:
                st = os.lstat(p)
            except OSError:
                st = None
            if st is not None:
                try:
                    return os.path.samestat(st, os.lstat(os.path.join(parent, name.swapcase())))
                except FileNotFoundError:
                    return False
                except OSError:
                    pass
        if not parent or parent == p:
            return True
        p = parent


def _fold_on(fold):
    return _FOLD if fold is None else fold


# ---------- matching ----------
# A plain path (no * or ?) may name a file or a directory. Its last name decides how it is read: one with a file
# extension (BOARD.md, .env.local, index.ts) is that file; any other (apps/api, migrations, .hq, Makefile, v1.2) is
# that file or everything under that directory. A trailing "/" always means a directory (a directory whose name has
# a dot, such as packages/chart.js/, needs it). When git reports a file under a path that reads as a file, that path
# was a directory after all: the audit then counts it as one for HQ-exclusive files (protect more), but not for the
# session's own write scope (permit less), so the mistake is reported rather than passed.
_FILE_NAME_RE = re.compile(r"\A.*[^.]\.[a-z0-9]*[a-z][a-z0-9]*\Z", re.I | re.S)


def looks_like_file(name):
    return _FILE_NAME_RE.match(name) is not None


@functools.lru_cache(maxsize=None)
def _tokens(pattern, fold, broad=False):
    """Segment tokens of a write scope. A trailing "**" token stands for "the entry itself or anything under it":
    added for a directory (trailing "/") and for a plain path (no * or ? anywhere) that does not read as a file
    name, or for any plain path when broad=True. A pattern matches only the paths it spells out. Consecutive "**"
    collapse into one."""
    s = norm_path(pattern)
    if fold:
        s = s.lower()
    segs = s.rstrip("/").split("/")
    if s.endswith("/") or (not has_wild(s) and (broad or not looks_like_file(segs[-1]))):
        segs.append("**")
    out = []
    for t in segs:
        if not (t == "**" and out and out[-1] == "**"):
            out.append(t)
    return tuple(out)


def _seg_regex(seg):
    return "".join("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c) for c in seg)


@functools.lru_cache(maxsize=None)
def _compiled(tokens):
    rx, sep = "", False
    for k, t in enumerate(tokens):
        if t == "**":
            if k == len(tokens) - 1:
                rx += "(?:/.*)?" if sep else ".*"
            else:
                rx += "(?:/[^/]+)*" if sep else "(?:[^/]+/)*"
        else:
            rx += ("/" if sep else "") + _seg_regex(t)
            sep = True
    return re.compile(r"\A" + rx + r"\Z", re.S)


def compile_glob(pat, fold=False, broad=False):
    """Regex for the files a write scope covers, built segment by segment (`**/x`, `a/**/**/b`, `dir/**/`)."""
    return _compiled(_tokens(pat, fold, broad))


def matches_file(pattern, filepath, fold=None, broad=False):
    """Does write scope `pattern` cover the file `filepath` (a name as git reports it)?
    broad=True also reads a plain path that looks like a file name as a possible directory (HQ-exclusive files)."""
    fold = _fold_on(fold)
    toks = _tokens(pattern, fold, broad)
    fp = norm_file(filepath)
    if fold:
        fp = fp.lower()
    if len(toks) > 1 and toks[-1] == "**" and not any(has_wild(t) for t in toks[:-1]):
        lit = "/".join(toks[:-1])  # a plain path: compare literally — this file, or anything under this directory
        return fp == lit or fp.startswith(lit + "/")
    return _compiled(toks).match(fp) is not None


@functools.lru_cache(maxsize=None)
def _seg_witness(p, q):
    """A segment name matched by both one-segment globs p and q (only * and ? are special), or None."""
    memo = {}

    def go(i, j):
        if (i, j) in memo:
            return memo[(i, j)]
        res = None
        if i == len(p) and j == len(q):
            res = ""
        elif i < len(p) and p[i] == "*":
            res = go(i + 1, j)
            if res is None and j < len(q):
                r = go(i, j + 1)
                if r is not None:
                    res = ("" if q[j] == "*" else "x" if q[j] == "?" else q[j]) + r
        elif j < len(q) and q[j] == "*":
            res = go(i, j + 1)
            if res is None and i < len(p):
                r = go(i + 1, j)
                if r is not None:
                    res = ("x" if p[i] == "?" else p[i]) + r
        elif i < len(p) and j < len(q):
            a, b = p[i], q[j]
            if a == "?" or b == "?" or a == b:
                r = go(i + 1, j + 1)
                if r is not None:
                    res = ("x" if a == b == "?" else b if a == "?" else a) + r
        memo[(i, j)] = res
        return res

    w = go(0, 0)
    return "x" if w == "" else w  # only all-* patterns meet at the empty name; any name will do


@functools.lru_cache(maxsize=None)
def _path_witness(a, b):
    """A path covered by both token sequences, or None. Exact: `**` is any number of whole segments."""
    memo = {}

    def go(i, j):
        if (i, j) in memo:
            return memo[(i, j)]
        res = None
        if i == len(a) and j == len(b):
            res = []
        elif i < len(a) and a[i] == "**":
            res = go(i + 1, j)
            if res is None and j < len(b):
                r = go(i, j + 1)
                if r is not None:
                    res = r if b[j] == "**" else [_seg_witness(b[j], "*")] + r
        elif j < len(b) and b[j] == "**":
            res = go(i, j + 1)
            if res is None and i < len(a):
                r = go(i + 1, j)
                if r is not None:
                    res = [_seg_witness(a[i], "*")] + r
        elif i < len(a) and j < len(b):
            w = _seg_witness(a[i], b[j])
            if w is not None:
                r = go(i + 1, j + 1)
                if r is not None:
                    res = [w] + r
        memo[(i, j)] = res
        return res

    segs = go(0, 0)
    if segs is None:
        return None
    return "/".join(segs) if segs else "x"


def overlap_example(pat1, pat2, fold=None):
    """A concrete path both write scopes cover, or None when no file can be in both."""
    fold = _fold_on(fold)
    return _path_witness(_tokens(pat1, fold), _tokens(pat2, fold))


def patterns_overlap(pat1, pat2, fold=None):
    """Exact overlap test between two write scopes (files, directories, patterns)."""
    return overlap_example(pat1, pat2, fold) is not None


# ---------- lock store I/O ----------

def _with_handoff(hq_ex, handoff):
    """The handoff file is always HQ-exclusive, whatever list the table was initialised with."""
    return union(hq_ex, [handoff])


def empty_state(hq_exclusive=None, convergent=None, handoff=None):
    handoff = handoff or DEFAULT_HANDOFF_FILE
    return {
        "version": 1,
        "hq_exclusive_files": _with_handoff(
            norm_list(hq_exclusive if hq_exclusive is not None else DEFAULT_HQ_EXCLUSIVE), handoff),
        "convergent_files": norm_list(convergent or []),
        "handoff_file": handoff,
        "locks": {},
        "pending": {},
        "history": [],
    }


def _missing_table(path):
    return ("锁表不存在：%s（当前目录 %s）。路径写错了，或者 shell 不在 HQ 的仓库根目录？只有 init 会建表：新项目先运行 "
            "federated-locks.py init --file <锁表>" % (os.path.abspath(path), os.getcwd()))


def require_table(path):
    if not path or not os.path.isfile(path):
        die(_missing_table(path or ""), 2)


def _bad_table(path, what):
    die("锁表 %s 格式不对：%s。锁表没有改动；手工改正，或确认没有在跑的外部会话后 init --force 重建（会清空活跃锁和预留）"
        % (os.path.abspath(path), what), 2)


_TYPE_NAMES = {dict: "对象", list: "数组", str: "字符串"}


def _str_list(v):
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _check_record(path, kind, rid, rec, check_paths):
    if not isinstance(rec, dict):
        _bad_table(path, "%s.%s 必须是对象，实际是 %s" % (kind, rid, type(rec).__name__))
    for key in ("writes", "convergent", "tasks", "hq_exclusive_extra", "convergent_extra"):
        if rec.get(key) is not None and not _str_list(rec[key]):
            _bad_table(path, "%s.%s.%s 必须是字符串数组" % (kind, rid, key))
    if check_paths:
        _record_paths(kind, rid, rec, "writes")
        _record_paths(kind, rid, rec, "convergent")


def _record_paths(kind, rid, rec, key):
    """A stored record's path list (read leniently); a path that cannot be read stops the run with a way out."""
    try:
        return norm_list(rec.get(key) or [])
    except ValueError as e:
        what = "活跃锁" if kind == "locks" else "预留"
        die("锁表里%s %s 的 %s 有非法路径（%s）：先 unlock --id %s 释放它，再按正确的写界重新登记" % (what, rid, key, e, rid), 2)


def load_state(path, check_paths=True):
    """Read the table. A missing table, unreadable JSON or a value of the wrong type stops the run with exit 2
    before anything is written, so a typo in the path or a hand-edited table is never replaced by an empty one.
    check_paths=False (unlock, init) still reads a table whose records hold unusable paths, so they can be fixed."""
    require_table(path)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        die("读不了锁表 %s: %s。锁表没有改动" % (os.path.abspath(path), e), 2)
    if not isinstance(data, dict):
        _bad_table(path, "顶层必须是 JSON 对象，实际是 %s" % type(data).__name__)
    for key, typ in (("locks", dict), ("pending", dict), ("history", list),
                     ("hq_exclusive_files", list), ("convergent_files", list), ("handoff_file", str)):
        if key in data and not isinstance(data[key], typ):
            _bad_table(path, "%s 必须是%s，实际是 %s" % (key, _TYPE_NAMES[typ],
                                                       "null" if data[key] is None else type(data[key]).__name__))
    for key in ("hq_exclusive_files", "convergent_files"):
        if key in data and not _str_list(data[key]):
            _bad_table(path, "%s 必须是字符串数组" % key)
    locks, pending = data.get("locks", {}), data.get("pending", {})
    for kind, recs in (("locks", locks), ("pending", pending)):
        for rid, rec in recs.items():
            _check_record(path, kind, rid, rec, check_paths)
    handoff = data.get("handoff_file") or DEFAULT_HANDOFF_FILE
    try:
        handoff = norm_path(handoff)
        hq_ex = norm_list(data["hq_exclusive_files"] if "hq_exclusive_files" in data else DEFAULT_HQ_EXCLUSIVE)
        conv = norm_list(data.get("convergent_files", []))
    except ValueError as e:
        _bad_table(path, "路径非法：%s" % e)
    return {
        "version": data.get("version", 1),
        "hq_exclusive_files": _with_handoff(hq_ex, handoff),
        "convergent_files": conv,
        "handoff_file": handoff,
        "locks": locks,
        "pending": pending,
        "history": data.get("history", []),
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


@contextlib.contextmanager
def table_lock(path):
    """Hold an exclusive lock for one read-check-write of the table.

    The table is replaced atomically (os.replace), so the lock sits on a side file `<table>.lock` that is never
    replaced or removed. Without fcntl (Windows), or on a file system that refuses flock, the transaction runs
    unlocked after a warning, as it did before locking existed.
    """
    if fcntl is None:
        print("federated-locks: 这个平台没有 fcntl 文件锁，锁表的读-校验-写不互斥：同一时刻只让一个进程写锁表",
              file=sys.stderr)
        yield
        return
    lp = os.path.abspath(path) + ".lock"
    try:
        fd = os.open(lp, os.O_RDWR | os.O_CREAT, 0o644)
    except OSError as e:
        die("建不了锁表的锁文件 %s: %s" % (lp, e), 2)
    try:
        deadline = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as e:
                if e.errno not in (errno.EAGAIN, errno.EWOULDBLOCK, errno.EACCES):
                    print("federated-locks: 锁不住 %s（%s），这次读-校验-写不互斥" % (lp, e), file=sys.stderr)
                    break
                if time.monotonic() > deadline:
                    die("锁表 %s 被另一个进程占着超过 %d 秒：看看有没有卡住的 federated-locks.py 进程" % (path, LOCK_WAIT_S), 2)
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)  # closing the descriptor releases the lock


PLAN_KEYS = ("batches", "hq_exclusive_files", "convergent_files", "repo", "base_sha", "push", "pack_id", "where", "note")
BATCH_KEYS = ("id", "title", "tasks", "writes", "convergent", "branch", "note", "tier", "kind", "risk", "hard_verify", "stuck", "est_min",
              "model", "platform", "effort", "executor", "pack_id", "brief", "must_local")


def unknown_fields(plan):
    """Fields the plan format does not have. A misspelt `must_local` would otherwise send a local-only task to the cloud."""
    out = []
    batches = plan
    if isinstance(plan, dict):
        out += ["计划顶层有不认识的字段 %s" % k for k in plan if k not in PLAN_KEYS]
        batches = plan.get("batches")
    for b in batches if isinstance(batches, list) else []:
        for k in b if isinstance(b, dict) else ():
            if k not in BATCH_KEYS and not k.startswith("_"):
                out.append("批次 %s 有不认识的字段 %s%s" % (b.get("id"), k, "：必须本地的任务写 must_local，值是原因"
                                                 if "local" in k.lower() else ""))
    return out


def resolve_platforms(batches):
    """Plan `model` may be a platform name or a comma list (`codex,antigravity`): replace it with the pick for the
    batch's tier and keep the other candidates in `_alternates`. Batches with other problems are left to normalize_batch."""
    te, out = _load_tier_effort(), []
    for b in batches:
        spec = b.get("model") if isinstance(b, dict) else None
        if isinstance(spec, str) and te.is_choice(spec):
            tier = str(b.get("tier") or "").strip().upper()
            kind, risk = str(b.get("kind") or "code").strip().lower(), b.get("risk") or 0
            if not tier:
                die("批次 %s 的 model 写的是平台名或列表（%s），要同时写 tier 才能选出具体模型" % (b.get("id"), spec), 2)
            if VALID_TIER_RE.match(tier) and kind in KINDS and risk in (0, 1, 2):
                try:
                    p = te.pick(tier, spec, kind, b.get("stuck") is True)
                except ValueError as e:
                    die("批次 %s 的 model 非法: %s" % (b.get("id"), e), 2)
                b = dict(b, model=p["model"], _alternates=p["alternates"])
        out.append(b)
    return out


def load_plan(plan_arg):
    """(batches, plan-level hq_exclusive_files, plan-level convergent_files), lists checked strictly."""
    try:
        if plan_arg == "-":
            raw = json.load(sys.stdin)
        else:
            with open(plan_arg, encoding="utf-8") as fh:
                raw = json.load(fh)
    except (OSError, ValueError) as e:
        die("读不了计划 JSON %s: %s" % (plan_arg, e), 2)
    if isinstance(raw, list):
        return resolve_platforms(raw), [], []
    if not (isinstance(raw, dict) and isinstance(raw.get("batches"), list)):
        die("计划 JSON 必须是批次数组或包含 batches 数组的对象", 2)
    extra = []
    for key in ("hq_exclusive_files", "convergent_files"):
        v = raw.get(key)
        if v is not None and not _str_list(v):
            die("计划的 %s 必须是字符串数组（如 [\"BOARD.md\"]），实际是 %s" % (key, type(v).__name__), 2)
        try:
            extra.append(norm_list(v or [], strict=True))
        except ValueError as e:
            die("计划的 %s 路径非法: %s" % (key, e), 2)
    return resolve_platforms(raw["batches"]), extra[0], extra[1]


def normalize_batch(b, strict=True):
    if not isinstance(b, dict):
        die("批次项必须是 JSON 对象", 2)
    bid = str(b.get("id") or "").strip()
    if not bid or not VALID_ID_RE.match(bid):
        die("非法会话/批次 ID: %r" % (b.get("id"),), 2)
    for key in ("writes", "convergent", "tasks"):
        v = b.get(key)
        if v is None:
            continue
        if not isinstance(v, list) or (key != "tasks" and not _str_list(v)) \
                or any(isinstance(x, (dict, list)) for x in v):
            die("批次 %s 的 %s 必须是%s数组（如 [\"%s\"]），实际是 %s" % (
                bid, key, "" if key == "tasks" else "字符串", "T-101" if key == "tasks" else "apps/api/**",
                json.dumps(v, ensure_ascii=False)[:80]), 2)
    try:
        writes = norm_list(b.get("writes") or [], strict=strict)
        conv = norm_list(b.get("convergent") or [], strict=strict)
    except ValueError as e:
        die("批次 %s 路径非法: %s" % (bid, e), 2)
    if not writes and not conv:
        die("批次 %s 至少需要声明 writes 或 convergent" % bid, 2)
    tasks = [str(x).strip() for x in (b.get("tasks") or []) if str(x).strip()]
    branch = str(b.get("branch") or "main").strip() or "main"
    note = str(b.get("note") or "").strip()
    out = {
        "id": bid,
        "writes": writes,
        "convergent": conv,
        "tasks": tasks,
        "branch": branch,
        "note": note,
    }
    out.update(normalize_meta(b, bid))
    return out


def _tier_pick(meta):
    """tier_effort.py's pick for a batch that has both tier and model."""
    return _load_tier_effort().recommend(meta["tier"], meta["model"], meta.get("kind", "code"),
                                         meta.get("stuck", False))


def tier_warnings(b):
    """Header warnings: the model is too weak for the tier, or the given effort is not the recommended one."""
    if not (b.get("tier") and b.get("model")):
        return []
    rec, out = _tier_pick(b), []
    if rec["fit"] is False:
        out.append("推荐的模型弱于 %s：%s；照出、不降档，换不换由用户决定" % (b["tier"], rec["note"]))
    if rec["family"] and b.get("effort") != rec["effort"]:
        out.append("思考深度写的是 %s，这个模型做 %s 建议 %s" % (b["effort"], b["tier"], rec["effort"]))
    return out


def normalize_meta(b, bid):
    """Optional pack metadata: title, tier, model, effort, est_min, pack_id, kind, risk, hard_verify, stuck."""
    meta = {}
    title = str(b.get("title") or "").strip()
    if title:
        meta["title"] = title
    tier = str(b.get("tier") or "").strip().upper()
    if tier:
        if not VALID_TIER_RE.match(tier):
            die("批次 %s 的 tier 非法: %r（应为 T0-T4）" % (bid, b.get("tier")), 2)
        meta["tier"] = tier
    model = str(b.get("model") or "").strip()
    if model:
        meta["model"] = model
    effort = str(b.get("effort") or "").strip().lower()
    if effort:
        if effort not in VALID_EFFORTS:
            die("批次 %s 的 effort 非法: %r（可选 %s）" % (bid, b.get("effort"), "/".join(VALID_EFFORTS)), 2)
        meta["effort"] = effort
    kind = str(b.get("kind") or "").strip().lower()
    if kind:
        if kind not in KINDS:
            die("批次 %s 的 kind 非法: %r（可选 %s）" % (bid, b.get("kind"), "/".join(KINDS)), 2)
        meta["kind"] = kind
    risk = b.get("risk")
    if risk not in (None, ""):
        if isinstance(risk, bool) or risk not in (0, 1, 2):
            die("批次 %s 的 risk 非法: %r（5 维打分里的风险分，0、1 或 2）" % (bid, risk), 2)
        meta["risk"] = int(risk)
    for key in ("hard_verify", "stuck"):
        v = b.get(key)
        if v is not None:
            if not isinstance(v, bool):
                die("批次 %s 的 %s 必须是 true 或 false" % (bid, key), 2)
            meta[key] = v
    if tier and model:
        meta.setdefault("effort", _tier_pick(meta)["effort"])
    est = b.get("est_min")
    if est not in (None, ""):
        est_v = finite_number(est, "批次 %s 的 est_min" % bid)
        if est_v <= 0:
            die("批次 %s 的 est_min 必须为正数" % bid, 2)
        meta["est_min"] = int(est_v) if est_v == int(est_v) else est_v
    executor = str(b.get("executor") or "").strip()
    if executor:
        meta["executor"] = executor
    local = b.get("must_local")
    if local not in (None, ""):
        if not isinstance(local, str) or not local.strip() or len(local) > 300:
            die("批次 %s 的 must_local 要写原因（一句话，不超过 300 字），例如“要用这台电脑上的 iOS 模拟器”；不需要就去掉这个字段" % bid, 2)
        meta["must_local"] = " ".join(local.split())
    pack_id = str(b.get("pack_id") or "").strip()
    if pack_id:
        meta["pack_id"] = pack_id
    return meta


def split_pending(state, now=None):
    """Return (live, expired) dicts of pending reservations."""
    now = now or now_dt()
    live, expired = {}, {}
    for pid, rec in (state.get("pending") or {}).items():
        exp = parse_ts(rec.get("expires_at")) if isinstance(rec, dict) else None
        if exp is not None and exp <= now:
            expired[pid] = rec
        else:
            live[pid] = rec
    return live, expired


def purge_expired(state):
    """Move expired pending reservations into history. Returns list of purged ids."""
    _live, expired = split_pending(state)
    ts = now_utc()
    for pid, rec in expired.items():
        state["pending"].pop(pid, None)
        state["history"].append({
            "id": pid,
            "branch": rec.get("branch"),
            "tasks": rec.get("tasks") or [],
            "reserved_at": rec.get("reserved_at"),
            "expires_at": rec.get("expires_at"),
            "released_at": ts,
            "reason": "expired",
        })
    return sorted(expired)


def effective_lists(state, extra_hq_ex=(), extra_conv=()):
    """HQ-exclusive files and the convergent registry in force: the table's own lists, plus the lists a plan carried
    into a reservation (kept with that reservation and with the lock it becomes, until it is released), plus extras."""
    hq_ex, conv = list(state["hq_exclusive_files"]), list(state["convergent_files"])
    live, _expired = split_pending(state)
    for kind, recs in (("locks", state.get("locks") or {}), ("pending", live)):
        for rid, rec in recs.items():
            hq_ex += _record_paths(kind, rid, rec, "hq_exclusive_extra")
            conv += _record_paths(kind, rid, rec, "convergent_extra")
    return union(hq_ex, extra_hq_ex), union(conv, extra_conv)


def whereabouts(state, sid, file_path):
    """For an id that is not an active lock: (state, hint) — reserved, expired, released, or never seen."""
    pend = (state.get("pending") or {}).get(sid)
    if isinstance(pend, dict):
        exp = parse_ts(pend.get("expires_at"))
        if exp is None or exp > now_dt():
            return "pending", ("%s 还只是预留（包 %s，预留到 %s），没有转成活跃锁：用户贴回它的开工报备后先运行 "
                               "lock --file <锁表> --id %s（写界从预留继承），再审计或释放；不开工就 unlock --id %s --reason cancel"
                               % (sid, pend.get("pack_id") or "-", pend.get("expires_at") or "-", sid, sid))
        return "expired", _expired_hint(sid, pend.get("expires_at"))
    for h in reversed(state.get("history") or []):
        if isinstance(h, dict) and h.get("id") == sid:
            if h.get("reason") == "expired":
                return "expired", _expired_hint(sid, h.get("expires_at") or h.get("released_at"))
            return "released", ("%s 已在 %s 释放（原因 %s），不用再释放；审计要在释放之前做。要补审，按它原来的写界重新 "
                                "lock 后用 audit --files 列出改动文件" % (sid, h.get("released_at") or "-", h.get("reason") or "-"))
    return "unknown", ("锁表 %s 里没有 %s（活跃锁、预留、历史里都没有）：核对会话 ID，以及 --file 是不是 HQ 在用的那张锁表"
                       "（当前目录 %s）" % (os.path.abspath(file_path), sid, os.getcwd()))


def _expired_hint(sid, when):
    return ("%s 的预留已在 %s 过期，不再占用写界，其间别的会话可能已经锁了同一片：按开工报备里的写界重新 "
            "lock --id %s --writes <写界> [--convergent <收敛文件>]，会重新检查冲突" % (sid, when or "-", sid))


def lock_not_found(state, sid, file_path):
    where, hint = whereabouts(state, sid, file_path)
    print(json.dumps({"ok": False, "error": "lock_not_found", "id": sid, "state": where, "hint": hint},
                     ensure_ascii=False, indent=2))
    return 1


# ---------- core validation ----------

def validate_batches(state, batches, extra_hq_ex=None, extra_conv=None, claim_ids=(), strict=True):
    """claim_ids: pending reservation ids that this call is converting (lock of the same id).
    strict: check the batches' paths as new input (lock passes False for scopes it already checked or inherited)."""
    hq_ex, conv_reg = effective_lists(state, extra_hq_ex or [], extra_conv or [])
    conflicts = []

    normed = [normalize_batch(b, strict=strict) for b in batches]
    active_locks = state.get("locks") or {}
    live_pending, _expired = split_pending(state)
    live_pending = {k: v for k, v in live_pending.items() if k not in set(claim_ids)}

    # Track IDs
    seen_ids = set()
    for b in normed:
        bid = b["id"]
        if bid in seen_ids:
            conflicts.append({"type": "duplicate_id", "id": bid, "detail": "计划内会话 ID 重复"})
        seen_ids.add(bid)
        if bid in active_locks:
            conflicts.append({"type": "duplicate_id", "id": bid, "detail": "与已存在活跃锁 ID 冲突"})
        if bid in live_pending:
            conflicts.append({"type": "duplicate_id", "id": bid, "detail": "与未过期的预留包 ID 冲突（可直接重发该包，或先 unlock --reason cancel）"})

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
        entries.append((lid, "active", _record_paths("locks", lid, lrec, "writes"),
                        _record_paths("locks", lid, lrec, "convergent")))
    for pid, prec in live_pending.items():
        entries.append((pid, "pending", _record_paths("pending", pid, prec, "writes"),
                        _record_paths("pending", pid, prec, "convergent")))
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
            if src1 != "planned" and src2 != "planned":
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
    try:
        ex = norm_list(parse_csv(args.hq_exclusive), strict=True) if args.hq_exclusive is not None else None
        cv = norm_list(parse_csv(args.convergent), strict=True) if args.convergent is not None else None
        handoff = norm_path(args.handoff_file, strict=True) if args.handoff_file else None
    except ValueError as e:
        die("路径非法: %s" % e, 2)
    if handoff and (handoff.endswith("/") or has_wild(handoff)):
        die("--handoff-file 要写交接文件本身的路径（PLAYBOOK federated.handoff_file），不是目录或通配: %s" % handoff, 2)
    try:
        os.makedirs(os.path.dirname(os.path.abspath(args.file)), exist_ok=True)
    except OSError as e:
        die("建不了锁表所在的目录: %s" % e, 2)
    with table_lock(args.file):
        if os.path.exists(args.file) and not args.force:
            st = load_state(args.file, check_paths=False)
            if ex is not None:
                st["hq_exclusive_files"] = ex
            if cv is not None:
                st["convergent_files"] = cv
            if handoff:
                st["handoff_file"] = handoff
            st["hq_exclusive_files"] = _with_handoff(st["hq_exclusive_files"], st["handoff_file"])
        else:
            st = empty_state(ex, cv, handoff)
        save_state(args.file, st)
    print(json.dumps({"ok": True, "file": args.file, "state": st}, ensure_ascii=False, indent=2))
    return 0


def cmd_check_plan(args):
    require_table(args.file)
    batches, ex, cv = load_plan(args.plan)
    st = load_state(args.file)
    normed, conflicts = validate_batches(st, batches, ex, cv)
    out = {"ok": not conflicts, "conflicts": conflicts, "batches": normed}
    if args.plan != "-":
        with open(args.plan, encoding="utf-8") as fh:
            unknown = unknown_fields(json.load(fh))
        if unknown:
            out["warnings"] = unknown
    _live, expired = split_pending(st)
    if expired:
        out["expired_pending"] = sorted(expired)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if not conflicts else 1


def cmd_lock(args):
    require_table(args.file)
    with table_lock(args.file):
        st = load_state(args.file)
        purged = purge_expired(st)
        pend = st["pending"].get(args.id)
        try:
            card_w = norm_list(parse_csv(args.writes), strict=True)
            card_c = norm_list(parse_csv(args.convergent), strict=True)
        except ValueError as e:
            die("开工报备的写界不能用：%s%s" % (e, (
                "。%s 有预留：不带 --writes/--convergent 运行 lock --id %s，就按预留里的写界转成活跃锁"
                % (args.id, args.id)) if pend else ""), 2)
        batch = {
            "id": args.id,
            "writes": card_w,
            "convergent": card_c,
            "tasks": parse_csv(args.tasks),
            "branch": args.branch,
            "note": args.note or "",
            "model": args.model or "",
            "effort": args.effort or "",
            "executor": args.executor or "",
        }
        scope_diff = None
        if pend:
            # Converting a reservation keeps everything it reserved: the card can add to the scope, never shrink it
            # (a card copied by hand loses `**`, drops the convergent column). Releasing part needs an explicit unlock.
            p_w = _record_paths("pending", args.id, pend, "writes")
            p_c = _record_paths("pending", args.id, pend, "convergent")
            batch["writes"], batch["convergent"] = union(p_w, card_w), union(p_c, card_c)
            if card_w or card_c:
                kept = [x for x in p_w if x not in card_w] + [x for x in p_c if x not in card_c]
                added = [x for x in card_w if x not in p_w] + [x for x in card_c if x not in p_c]
                if kept or added:
                    scope_diff = {"kept_from_reservation": kept, "added_by_card": added}
            if not batch["tasks"]:
                batch["tasks"] = pend.get("tasks") or []
            if args.branch is None:
                batch["branch"] = pend.get("branch") or "main"
            for k in ("title", "tier", "model", "effort", "est_min", "executor", "pack_id"):
                if not batch.get(k) and pend.get(k) not in (None, ""):
                    batch[k] = pend[k]
            if not batch["note"]:
                batch["note"] = pend.get("note") or ""
        elif not card_w and not card_c:
            if args.id in st["locks"]:
                print(json.dumps({"ok": False, "conflicts": [{
                    "type": "duplicate_id", "id": args.id,
                    "detail": "已经是活跃锁（同一张开工报备贴了两次？），不用再 lock"}]}, ensure_ascii=False, indent=2))
                return 1
            where, hint = whereabouts(st, args.id, args.file)
            if where == "expired":
                die(hint, 2)
            if where == "released":
                h = next(x for x in reversed(st["history"]) if isinstance(x, dict) and x.get("id") == args.id)
                die("%s 已在 %s 释放（原因 %s），没有预留可以继承：要重新开工，按开工报备里的写界 lock --id %s --writes <写界>"
                    % (args.id, h.get("released_at") or "-", h.get("reason") or "-", args.id), 2)
            die("批次 %s 至少需要声明 writes 或 convergent（锁表里也没有同 ID 的预留可以继承）" % args.id, 2)
        if batch["branch"] is None:
            batch["branch"] = "main"
        normed, conflicts = validate_batches(st, [batch], claim_ids=(args.id,) if pend else (), strict=False)
        if conflicts:
            print(json.dumps({"ok": False, "conflicts": conflicts}, ensure_ascii=False, indent=2))
            return 1
        rec = dict(normed[0])
        rec["locked_at"] = now_utc()
        if pend:
            rec["reserved_at"] = pend.get("reserved_at")
            for k in ("hq_exclusive_extra", "convergent_extra"):
                if pend.get(k):
                    rec[k] = list(pend[k])
            st["pending"].pop(args.id, None)
        st["locks"][rec["id"]] = rec
        save_state(args.file, st)
    out = {"ok": True, "lock": rec, "from_pending": bool(pend)}
    if scope_diff:
        out["scope_diff"] = scope_diff
    if purged:
        out["expired_pending"] = purged
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _git_bytes(repo, *git_args):
    """Run git in `repo`; return (returncode, raw stdout bytes, stderr text).

    An audit only reads: GIT_OPTIONAL_LOCKS=0 keeps `git status` from rewriting the index of the audited checkout.
    """
    try:
        r = subprocess.run(["git", "-C", repo] + list(git_args), capture_output=True,
                           env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except OSError as e:
        die("运行不了 git: %s" % e, 2)
    return r.returncode, r.stdout, r.stderr.decode("utf-8", "replace").strip()


def _z_names(raw):
    """Names from NUL-delimited git output. With -z git prints file names as they are, never quoted."""
    return [x.decode("utf-8", "replace") for x in raw.split(b"\0") if x]


def _resolve_commit(repo, ref, what):
    """Full sha of the commit `ref` names. Resolving first means git never sees a caller-supplied range/option."""
    ref = (ref or "").strip()
    if not ref or ref.startswith("-"):
        die("%s不是合法的提交引用: %r" % (what, ref), 2)
    rc, out, err = _git_bytes(repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    sha = out.decode("ascii", "replace").strip()
    if rc != 0 or not re.match(r"^[0-9a-f]{40,64}$", sha):
        die("解析不了%s %s：%s" % (what, ref, err or "仓库里没有这个提交（还没取回就先 git fetch）"), 2)
    return sha


def _is_ancestor(repo, older, newer):
    rc, _out, err = _git_bytes(repo, "merge-base", "--is-ancestor", older, newer)
    if rc not in (0, 1):
        die("git merge-base 失败: %s" % err, 2)
    return rc == 0


def _merge_base(repo, target, candidate):
    rc, out, err = _git_bytes(repo, "merge-base", target, candidate)
    lines = out.decode("ascii", "replace").split()
    if rc != 0 or not lines:
        die("目标 %s 与候选 %s 没有共同祖先，取不出共同基点%s" % (target[:12], candidate[:12], ("：" + err) if err else ""), 2)
    return lines[0]


def _diff_names(repo, base, head):
    """Files that differ between two commits: both ends of a rename, real (unquoted) names."""
    rc, out, err = _git_bytes(repo, "-c", "core.quotePath=false", "diff", "--no-renames", "--name-only", "-z", base, head, "--")
    if rc != 0:
        die("git diff 失败: %s" % err, 2)
    return _z_names(out)


def _collect_audit(args):
    """Files to audit plus how they were obtained: (files, info).

    info["mode"] is "files", "range" (explicit start..end) or "target" (merge base of the pre-merge target
    and the candidate .. candidate). Git modes carry the resolved shas: base, candidate and, for "target", target.
    """
    pair = args.target is not None or args.candidate is not None
    modes = sum(1 for x in (args.range, args.files, args.files_file) if x is not None) + (1 if pair else 0)
    if modes != 1:
        die("audit 必须且只能指定一种来源：--target 加 --candidate、--range、--files 或 --files-file", 2)
    if pair and (args.target is None or args.candidate is None):
        die("--target 和 --candidate 必须成对给出：--candidate 是要审的候选提交（分支模式下是取回的 hq/<id>，"
            "不是 HQ 当前的 HEAD），--target 是合并前的目标分支", 2)
    info = {}
    if args.files is not None:
        raw_files = parse_csv(args.files)
        info["mode"] = "files"
    elif args.files_file is not None:
        try:
            if args.files_file == "-":
                text = sys.stdin.read()
            else:
                with open(args.files_file, encoding="utf-8") as fh:
                    text = fh.read()
        except OSError as e:
            die("读不了文件清单 %s: %s" % (args.files_file, e), 2)
        # Names are kept exactly as listed (git allows leading/trailing spaces and backslashes): one per line, or
        # NUL-separated as `git diff --name-only -z` prints them. Only a CRLF line ending and blank lines are dropped.
        if "\0" in text:
            raw_files = [x for x in text.split("\0") if x.strip()]
        else:
            raw_files = [x[:-1] if x.endswith("\r") else x for x in text.split("\n")]
            raw_files = [x for x in raw_files if x.strip()]
        info["mode"] = "files"
    else:
        repo = args.repo
        left = right = dots = None
        if not pair:
            m = re.match(r"^(.*?)(\.\.\.?)(.*)$", args.range.strip())
            if not m:
                die("--range 要写成 <起点>..<终点>，或 <目标>...<候选>（按共同基点）；单个引用是拿工作区去比，不是提交区间。"
                    "未提交的改动不用另外比：在候选的工作区里审，暂存、未暂存、未跟踪项会另列", 2)
            left, dots, right = m.group(1).strip() or "HEAD", m.group(2), m.group(3).strip() or "HEAD"
        if pair or dots == "...":
            target = _resolve_commit(repo, args.target if pair else left, "目标")
            cand = _resolve_commit(repo, args.candidate if pair else right, "候选")
            info.update(mode="target", target=target, candidate=cand, base=_merge_base(repo, target, cand))
        else:
            base = _resolve_commit(repo, left, "区间起点")
            cand = _resolve_commit(repo, right, "区间终点")
            if not _is_ancestor(repo, base, cand):
                die("区间起点 %s 不是终点 %s 的祖先：两点区间会把起点一侧别人的提交也算成这次的改动。"
                    "按共同基点审：--target %s --candidate %s" % (left, right, left, right), 2)
            info.update(mode="range", base=base, candidate=cand)
        raw_files = _diff_names(repo, info["base"], info["candidate"])
    try:
        return file_list(raw_files), info
    except ValueError as e:
        die("待审计路径非法: %s" % e, 2)


def file_list(names):
    out = []
    for n in names:
        f = norm_file(n)
        if f not in out:
            out.append(f)
    return out


def _parse_status_z(raw):
    """Split `git status --porcelain=v1 -z` output into (staged, unstaged, untracked) path lists.

    Entries are `XY path` separated by NUL; a rename/copy entry is `XY to` followed by one more field, the
    source path. Both ends of a staged rename count as staged changes.
    """
    staged, unstaged, untracked = [], [], []
    fields = raw.split(b"\0")
    i = 0
    while i < len(fields):
        ent = fields[i]
        i += 1
        if len(ent) < 4:
            continue
        x, y = chr(ent[0]), chr(ent[1])
        paths = [ent[3:].decode("utf-8", "replace")]
        if x in "RC" or y in "RC":
            if i < len(fields) and fields[i]:
                paths.append(fields[i].decode("utf-8", "replace"))
            i += 1
        if x == "?":
            untracked += paths
        elif x != "!":
            if x != " ":
                staged += paths if x in "RC" else paths[:1]
            if y != " ":
                unstaged += paths if y in "RC" else paths[:1]
    return staged, unstaged, untracked


def _worktree_state(repo, candidate):
    """Staged / unstaged / untracked paths in `repo`'s working tree, when its HEAD is the audited commit.

    A working tree whose HEAD is some other commit belongs to someone else's work (HQ's own checkout while it
    audits a fetched branch), so it is not examined.
    """
    rc, out, _err = _git_bytes(repo, "rev-parse", "--is-inside-work-tree")
    if rc != 0 or out.strip() != b"true":
        return {"checked": False, "reason": "no_worktree"}
    rc, out, _err = _git_bytes(repo, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if rc != 0 or out.decode("ascii", "replace").strip() != candidate:
        return {"checked": False, "reason": "head_is_not_candidate"}
    rc, out, err = _git_bytes(repo, "-c", "core.quotePath=false", "-c", "status.renames=false",
                              "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if rc != 0:
        die("git status 失败: %s" % err, 2)
    staged, unstaged, untracked = _parse_status_z(out)
    try:
        return {"checked": True, "staged": file_list(staged), "unstaged": file_list(unstaged),
                "untracked": file_list(untracked)}
    except ValueError as e:
        die("工作区里有非法路径: %s" % e, 2)


def _scope_violations(files, allowed, hq_ex):
    out = []
    for f in files:
        if any(matches_file(ex, f, broad=True) for ex in hq_ex):
            out.append({"file": f, "reason": "hq_exclusive"})
        elif not any(matches_file(pat, f) for pat in allowed):
            out.append({"file": f, "reason": "outside_scope"})
    return out


EMPTY_HINTS = {
    "candidate_in_target": "候选提交已经在目标里（没有新提交，或已经合入）：合并之后就取不出这批改动了。分支模式要在合并前审；"
                           "直推模式审 --range <目标旧提交>..<候选提交>。",
    "same_commit": "区间两端是同一个提交，一个文件都没审到。分支模式下 HQ 的 HEAD 不是候选："
                   "改用 --target <合并前的目标> --candidate <取回的候选提交>。",
    "no_file_changes": "区间里没有任何文件改动。",
    "no_files_given": "文件清单是空的。",
}


def cmd_audit(args):
    st = load_state(args.file)
    lrec = st["locks"].get(args.id)
    if not lrec:
        return lock_not_found(st, args.id, args.file)
    files, info = _collect_audit(args)
    allowed = _record_paths("locks", args.id, lrec, "writes") + _record_paths("locks", args.id, lrec, "convergent")
    hq_ex, _conv = effective_lists(st)
    violations = _scope_violations(files, allowed, hq_ex)
    out = {
        "ok": True,
        "id": args.id,
        "checked_count": len(files),
        "violations": violations,
        "files": files,
        "mode": info["mode"],
    }
    for k in ("target", "base", "candidate"):
        if info.get(k):
            out[k] = info[k]
    hints, warnings = [], []
    wt_violations = []
    if info["mode"] != "files":
        # Uncommitted work is not part of the audited commit: list it separately and hold it to the same scope.
        wt = {"checked": False, "reason": "ignored"} if args.ignore_worktree else _worktree_state(args.repo, info["candidate"])
        if wt["checked"]:
            for state in ("staged", "unstaged", "untracked"):
                for v in _scope_violations(wt[state], allowed, hq_ex):
                    wt_violations.append(dict(v, state=state))
            wt["violations"] = wt_violations
            pending = len(wt["staged"]) + len(wt["unstaged"]) + len(wt["untracked"])
            if wt_violations:
                hints.append("--repo 的工作区（HEAD 就是候选提交）里有没提交的越界改动，见 worktree.violations："
                             "写界内的提交进去、写界外的移走，再重审。这里若是 HQ 自己的检出而不是执行端的工作区，加 --ignore-worktree。")
            elif pending:
                warnings.append("工作区还有 %d 项未提交的改动（暂存 %d、未暂存 %d、未跟踪 %d），不在本次审计的提交里；"
                                "提交后候选会变，要重审" % (pending, len(wt["staged"]), len(wt["unstaged"]), len(wt["untracked"])))
        out["worktree"] = wt
    if violations and info["mode"] == "range":
        hints.append("区间起点若是派发时的旧基线、而候选后来变基过，越界文件可能来自目标分支上别人的提交："
                     "改用 --target <合并前的目标> --candidate <候选提交>，按共同基点重审。")
    empty_fail = not files and not args.allow_empty
    if empty_fail:
        # Zero audited files is what a wrong range looks like; it must not read as "zero violations".
        if info["mode"] == "files":
            reason = "no_files_given"
        elif info["base"] == info["candidate"]:
            reason = "candidate_in_target" if info["mode"] == "target" else "same_commit"
        else:
            reason = "no_file_changes"
        out["error"] = "empty_change_set"
        out["empty_reason"] = reason
        hints.append(EMPTY_HINTS[reason] + "确认是只读或无需改动的任务，才加 --allow-empty。")
    if warnings:
        out["warnings"] = warnings
    if hints:
        out["hint"] = " ".join(hints)
    out["ok"] = not violations and not wt_violations and not empty_fail
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


def cmd_unlock(args):
    require_table(args.file)
    with table_lock(args.file):
        st = load_state(args.file, check_paths=False)
        lrec = st["locks"].pop(args.id, None)
        state_kind = "active"
        if not lrec:
            lrec = st["pending"].pop(args.id, None)
            state_kind = "pending"
        if not lrec:
            return lock_not_found(st, args.id, args.file)
        rel = _release_record(args, lrec, state_kind)
        st["history"].append(rel)
        save_state(args.file, st)
    print(json.dumps({"ok": True, "released": rel}, ensure_ascii=False, indent=2))
    return 0


def _release_record(args, lrec, state_kind):
    rel = {
        "id": args.id,
        "state": state_kind,
        "branch": lrec.get("branch"),
        "tasks": lrec.get("tasks") or [],
        "locked_at": lrec.get("locked_at"),
        "released_at": now_utc(),
        "reason": args.reason,
    }
    if state_kind == "pending":
        rel["reserved_at"] = lrec.get("reserved_at")
    return rel


def cmd_status(args):
    st = load_state(args.file)
    locks = st["locks"]
    pending, expired = split_pending(st)
    hq_ex, conv_files = effective_lists(st)
    conv_holders = {}
    for c in conv_files:
        holder = None
        for lid, lrec in list(locks.items()) + list(pending.items()):
            kind = "locks" if lid in locks else "pending"
            all_p = _record_paths(kind, lid, lrec, "convergent") + _record_paths(kind, lid, lrec, "writes")
            if any(patterns_overlap(p, c) for p in all_p):
                holder = lid if lid in locks else "%s（预留）" % lid
                break
        conv_holders[c] = holder
    if not args.markdown:
        out = {
            "hq_exclusive_files": hq_ex,
            "convergent_files": conv_files,
            "handoff_file": st["handoff_file"],
            "case_insensitive": _FOLD,
            "convergent_holders": conv_holders,
            "active_count": len(locks),
            "locks": locks,
            "pending_count": len(pending),
            "pending": pending,
            "expired_pending": sorted(expired),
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
    lines += ["", "### 预留未开工的包（共 %d 个）" % len(pending), ""]
    if not pending:
        lines.append("（无预留包）")
    else:
        lines.append("| 会话 ID | 任务 | 档位 | 执行模型 | 独占写界 | 预留到期 |")
        lines.append("|---|---|---|---|---|---|")
        for pid in sorted(pending):
            r = pending[pid]
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                pid,
                ", ".join(r.get("tasks") or []) or "-",
                r.get("tier") or "-",
                _model_text(r) or "-",
                ", ".join((r.get("writes") or []) + (r.get("convergent") or [])) or "-",
                r.get("expires_at") or "-",
            ))
    if expired:
        lines += ["", "已过期、不再占用写界的预留：%s（下次写入锁表时移入 history）" % ", ".join(sorted(expired))]
    lines += ["", "### 公共收敛文件归属", ""]
    if not conv_files:
        lines.append("（未登记公共收敛文件）")
    else:
        lines.append("| 公共收敛文件/目录 | 当前持有会话 |")
        lines.append("|---|---|")
        for c in conv_files:
            lines.append("| `%s` | %s |" % (c, conv_holders[c] or "空闲"))
    print("\n".join(lines))
    return 0


def _model_text(b):
    model = b.get("model") or ""
    effort = b.get("effort") or ""
    if model and effort:
        return "%s / %s" % (model, effort)
    return model or (("- / %s" % effort) if effort else "")


def _format_single_card(b, ts):
    lines = [
        "【HQ 开工报备】",
        "会话ID: %s" % b["id"],
        "包含任务: %s" % (", ".join(b["tasks"]) or "-"),
    ]
    if b.get("tier"):
        lines.append("难度档位: %s" % b["tier"])
    if _model_text(b):
        lines.append("执行模型: %s" % _model_text(b))
    lines += [
        "目标分支: %s" % b["branch"],
        "独占写界: %s" % (", ".join(b["writes"]) or "none"),
        "独占公共收敛文件: %s" % (", ".join(b["convergent"]) or "none"),
        "开工时间: %s" % ts,
    ]
    return "\n".join(lines)


def _format_combined_card(batches, ts):
    lines = ["【HQ 开工报备】（多批组合，开工时间 %s）" % ts]
    for b in batches:
        line = "- 会话ID: %s | 任务: %s | 分支: %s | 独占写界: %s | 公共收敛文件: %s" % (
            b["id"],
            ", ".join(b["tasks"]) or "-",
            b["branch"],
            ", ".join(b["writes"]) or "none",
            ", ".join(b["convergent"]) or "none",
        )
        if _model_text(b):
            line += " | 执行模型: %s" % _model_text(b)
        lines.append(line)
    return "\n".join(lines)


def cmd_render_cards(args):
    if args.reserve and not args.file:
        die("--reserve 需要同时指定 --file（锁表路径）", 2)
    now = now_dt()
    ts = now.strftime(TS_FMT)
    expires = None
    if args.ttl_h is not None:
        ttl_h = finite_number(args.ttl_h, "--ttl-h")
        if ttl_h <= 0:
            die("--ttl-h 必须为正数", 2)
    else:
        ttl_h = DEFAULT_PENDING_TTL_H
    if args.reserve:
        try:
            expires = (now + datetime.timedelta(hours=ttl_h)).strftime(TS_FMT)
        except (OverflowError, ValueError):
            die("--ttl-h %r 太大：预留到期时间超出了日期范围（默认 %d 小时）" % (args.ttl_h, DEFAULT_PENDING_TTL_H), 2)
        pack_id = (args.pack_id or "").strip() or ("pack-" + now.strftime("%Y%m%d-%H%M%S"))
        if not VALID_ID_RE.match(pack_id):
            die("非法 pack id: %r" % pack_id, 2)
    if args.file:
        require_table(args.file)
    # The plan is read before the table is locked and loaded, so a slow plan source never leaves a stale table in hand.
    batches, ex, cv = load_plan(args.plan)
    reserved, purged = [], []
    with (table_lock(args.file) if args.reserve else contextlib.nullcontext()):
        st = load_state(args.file) if args.file else empty_state()
        if args.reserve:
            purged = purge_expired(st)
        normed, conflicts = validate_batches(st, batches, ex, cv)
        if conflicts:
            print(json.dumps({"ok": False, "conflicts": conflicts}, ensure_ascii=False, indent=2))
            return 1
        if args.reserve:
            for b in normed:
                rec = dict(b)
                rec.setdefault("pack_id", pack_id)
                rec["reserved_at"] = ts
                rec["expires_at"] = expires
                # The plan's own exclusive / convergent lists travel with the reservation and the lock it becomes.
                if ex:
                    rec["hq_exclusive_extra"] = list(ex)
                if cv:
                    rec["convergent_extra"] = list(cv)
                st["pending"][b["id"]] = rec
                reserved.append(b["id"])
            save_state(args.file, st)
    cards = [{"id": b["id"], "card": _format_single_card(b, ts)} for b in normed]
    combined = _format_combined_card(normed, ts) if len(normed) >= 2 else None
    if not args.markdown:
        out = {"ok": True, "cards": cards, "combined_card": combined}
        if args.reserve:
            out["reserved"] = reserved
            out["expires_at"] = st["pending"][reserved[0]]["expires_at"] if reserved else None
        if purged:
            out["expired_pending"] = purged
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    out = []
    by_id = {b["id"]: b for b in normed}
    for c in cards:
        title = by_id[c["id"]].get("title")
        head = "%s · %s" % (c["id"], title) if title else c["id"]
        out.append("#### %s 开工报备（单项版）\n```text\n%s\n```" % (head, c["card"]))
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


NOT_PROVIDED = "未提供"


def _detect_branch(repo):
    """Current branch name, or None when git cannot name one (detached HEAD, unborn branch)."""
    r = _git_run(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if r.returncode == 0:
        br = r.stdout.strip()
        if br and br != "HEAD":
            return br
    return None


def _detect_cleanup(repo):
    """What `git worktree list` shows, or None when it cannot be read. Temporary branches are not inspected,
    so the text never claims they were cleaned up."""
    r = _git_run(repo, "worktree", "list", "--porcelain")
    if r.returncode != 0:
        return None
    wt_count = sum(1 for line in r.stdout.splitlines() if line.startswith("worktree "))
    if wt_count > 1:
        return "尚有 %d 个活跃 worktree 待清理" % (wt_count - 1)
    return "未发现额外 worktree（临时分支未核对）"


def _given(raw):
    """A card argument the caller actually supplied: stripped text, or None when omitted or blank."""
    text = (raw or "").strip()
    return text or None


def _is_none_word(text):
    return text.lower() in ("none", "null", "-")


def _executor_lines(args):
    lines = []
    if (args.executor or "").strip():
        lines.append("执行端: %s" % args.executor.strip())
    mt = _model_text({"model": (args.model or "").strip(), "effort": (args.effort or "").strip()})
    if mt:
        lines.append("执行模型: %s" % mt)
    if args.minutes is not None:
        minutes = finite_number(args.minutes, "--minutes")
        if minutes < 0:
            die("--minutes 不能为负数", 2)
        lines.append("用时: %s 分钟" % (int(minutes) if minutes == int(minutes) else minutes))
    return lines


def cmd_render_report(args):
    sid = (args.id or "").strip()
    if not sid or not VALID_ID_RE.match(sid):
        die("非法会话/批次 ID: %r" % (args.id,), 2)

    if args.kind == "sync":
        # The card is the executor's declaration. Anything the caller did not supply is rendered as 未提供:
        # the script never signs "DONE", "PASS" or "已清理" on the executor's behalf.
        if args.repo and _git_run(args.repo, "rev-parse", "--git-dir").returncode != 0:
            die("--repo 不是 git 仓库，读不出分支、提交区间和 worktree 状态: %s" % args.repo, 2)

        status = args.status
        tasks_raw, rem_raw, review = _given(args.tasks), _given(args.remaining), _given(args.review)
        done_ids = [] if tasks_raw is None else parse_csv(tasks_raw)
        tasks_text = None if tasks_raw is None else (", ".join(done_ids) or "none")
        rem_none = rem_raw is not None and _is_none_word(rem_raw)
        rem_items = [] if (rem_raw is None or rem_none) else parse_csv(rem_raw)
        if rem_raw is None:
            # An explicit DONE already says nothing is left; without it, what remains is simply not stated.
            remaining_text = "none" if status == "DONE" else None
        else:
            remaining_text = ", ".join(rem_items) or "none"

        conflicts = []
        if status == "DONE" and rem_items:
            conflicts.append("收口状态是 DONE，未完成任务却不为空（%s）：没做完用 --status PARTIAL" % remaining_text)
        if status == "PARTIAL" and rem_raw is not None and not rem_items:
            conflicts.append("收口状态是 PARTIAL，未完成任务却写了 none：全部做完用 --status DONE，否则用 --remaining 写明没完成的任务和中断点")
        both = sorted({i for i in (re.split(r"[\s:：(（]", x, maxsplit=1)[0] for x in rem_items) if i in done_ids})
        if both:
            conflicts.append("任务 %s 同时出现在完成任务和未完成任务里" % ", ".join(both))
        verdicts = re.findall(r"(?i)VERDICT\s*[:：]\s*(PASS|FAIL)", review or "")
        if status == "DONE" and verdicts and verdicts[-1].upper() == "FAIL":
            conflicts.append("收口状态是 DONE，独立只读审查的结论却是 FAIL：修到通过再报 DONE，或按 PARTIAL 如实交付")
        if conflicts:
            die("同步卡片的字段互相冲突，没有生成卡片：" + "；".join(conflicts), 2)

        branch = _given(args.branch) or (_detect_branch(args.repo) if args.repo else None)

        commit_range = _given(args.range)
        if commit_range is None and args.repo and args.base:
            r_base = _git_run(args.repo, "rev-parse", "--short", args.base)
            if r_base.returncode != 0:
                die("无效的 base 引用 %s: %s" % (args.base, r_base.stderr.strip() or r_base.stdout.strip()), 2)
            r_head = _git_run(args.repo, "rev-parse", "--short", "HEAD")
            if r_head.returncode != 0:
                die("读取 HEAD 失败: %s" % (r_head.stderr.strip() or r_head.stdout.strip()), 2)
            commit_range = "%s..%s" % (r_base.stdout.strip(), r_head.stdout.strip())

        diff_stat = _given(args.stat)
        if diff_stat is None and args.repo and args.base:
            r_stat = _git_run(args.repo, "diff", "--stat", "%s..HEAD" % args.base)
            if r_stat.returncode != 0:
                die("git diff --stat 失败: %s" % (r_stat.stderr.strip() or r_stat.stdout.strip()), 2)
            non_empty = [l.strip() for l in r_stat.stdout.splitlines() if l.strip()]
            diff_stat = non_empty[-1] if non_empty else "0 files changed"

        cleanup = _given(args.cleanup) or (_detect_cleanup(args.repo) if args.repo else None)

        if branch is None and commit_range is None:
            where = None
        else:
            where = "%s @ %s" % (branch or NOT_PROVIDED, commit_range or NOT_PROVIDED)
        rows = [
            ("收口状态", status, status is None),
            ("完成任务", tasks_text, tasks_text is None),
            ("未完成任务", remaining_text, remaining_text is None),
            ("目标分支与提交", where, branch is None or commit_range is None),
            ("改动文件数与摘要", diff_stat, diff_stat is None),
            ("独立只读审查", review, review is None),
            ("本地CI验证", _given(args.ci), _given(args.ci) is None),
            ("清理状态", cleanup, cleanup is None),
            ("衍生/遗留风险", _given(args.risks), _given(args.risks) is None),
        ]
        missing = [label for label, _value, absent in rows if absent]
        card = "\n".join(["【HQ 同步汇报卡片】", "会话ID: %s" % sid]
                         + ["%s: %s" % (label, value or NOT_PROVIDED) for label, value, _absent in rows]
                         + _executor_lines(args))
        if args.markdown:
            print("```text\n%s\n```" % card)
            if missing:
                print("federated-locks: 这几栏没有提供，卡片里写的是“%s”：%s。确实有内容就带上对应参数重新生成"
                      % (NOT_PROVIDED, "、".join(missing)), file=sys.stderr)
        else:
            print(json.dumps({
                "ok": True,
                "kind": "sync",
                "id": sid,
                "status": status,
                "missing": missing,
                "card": card,
            }, ensure_ascii=False, indent=2))
        return 0

    remote_status = _given(args.remote_status) or NOT_PROVIDED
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


# ---------------------------------------------------------------------------
# render-prompt：外部任务包的启动提示词（模型中立）
# 提示词会被发给任意厂商、任意工具里的会话，所以：
#   - 不写任何具体模型名、厂商名、思考深度设置方法，也不写某个宿主专有的工具名或命令写法；
#     推荐模型和思考深度只放在包头（给用户看），不进提示词；
#   - 按“能力”而不是按“厂商”适配环境：有没有 shell、是不是专属副本、git 写操作会不会被沙箱拒绝；
#   - 用时、执行模型这类执行端自己未必知道的信息，给出取得的办法或留空让它如实填写。
# HQ 写的任务说明（brief）会被检查，含模型/厂商名或宿主专有工具名时给出 warnings。

PACK_LINT_RULES = [
    ("model_or_vendor_name", re.compile(
        r"(?i)(?<![A-Za-z0-9])(claude|opus|sonnet|haiku|fable|anthropic|openai|chatgpt|gpt-?\d[\w.-]*|o[1-9](?:-mini)?|codex|gemini|antigravity|kimi|moonshot|deepseek|qwen|glm-?\d|grok|llama|mistral)(?![A-Za-z0-9])")),
    ("host_specific_tool", re.compile(
        r"(?<![A-Za-z0-9_])(/hq(?:-[a-z]+)?\b|\$hq\b|TaskCreate|TaskUpdate|subagent_type|spawn_agent|send_message|SendMessage|wait_agent|interrupt_agent|run_in_background|ScheduleWakeup|AskUserQuestion|_host\b|Agent 工具|Task 工具)")),
    ("effort_setting", re.compile(
        r"(?i)(model_reasoning_effort|reasoning[_ ]effort|thinking[_ ]level|--effort\b|思考深度设为|effort\s*[:=])")),
]

EFFORT_HINTS = [
    # (模型名里包含的关键词, 该执行端设置思考深度的方法)；只用于包头，不进提示词
    (("claude", "opus", "sonnet", "haiku", "fable"), "在 Claude 的 effort / thinking 里选同名档位"),
    (("gpt", "codex", "o1", "o3", "o4"), "在 Codex 里设 model_reasoning_effort 为同名档位"),
    (("gemini-pro-orchestrator",), "Antigravity 的 orchestrator 模型不能设思考深度，用默认"),
    (("gemini-4-carbon",), "在 Antigravity 里选同名后缀的模型（carbon 最高 high，xhigh 选 high）"),
    (("gemini", "antigravity"), "在 Antigravity 里选同名后缀的模型（如 -xhigh）；只有思考等级开关的界面：low 选 low，其余选 high"),
    (("kimi", "moonshot", "deepseek", "qwen", "glm"), "只有 low/high/max 三级时：medium 选 high，xhigh 也先选 high；只有思考开/关时：low 关思考，其余开思考"),
]


def effort_hint(model, effort):
    if not effort:
        return ""
    m = (model or "").lower()
    hint = "按执行端界面选同名思考深度；不能设置就用默认"
    codex = False
    for keys, h in EFFORT_HINTS:
        if any(k in m for k in keys):
            hint, codex = h, "model_reasoning_effort" in h
            break
    mode = CODEX_CLIENT_MODES.get(effort)
    if mode:
        # 只有 Codex 认 ultra / persistent；其他执行端按 max 设置
        if codex:
            return "在 Codex 里设 model_reasoning_effort 为 %s（%s；先确认该模型的目录列出了它）" % (effort, mode)
        return "%s 只有 Codex 认（%s），这个执行端按 max 设置：%s" % (effort, mode, hint)
    return hint


def lint_pack_text(text):
    out = []
    for kind, rx in PACK_LINT_RULES:
        hits = sorted(set(mt.group(1) if mt.groups() else mt.group(0) for mt in rx.finditer(text or "")))
        if hits:
            out.append({"kind": kind, "matches": hits[:10]})
    return out


COLD_START_NEEDS = (("入口", "要改的入口文件或函数"), ("命令", "构建、启动、相关测试的命令"), ("基线", "基线提交和相关测试在基线上的结果"))


def cold_start_hints(brief):
    """执行端的工作区是新建的、看不到 HQ 读过的东西：任务说明的“背景与入口”要按需内联入口、命令和基线（第 2 波 C3）。
    只是提示，不算模型中立检查的 warnings，--strict 不因它失败。"""
    m = re.search(r"^#{1,6}\s*背景与入口[^\n]*\n(.*?)(?=^#{1,6}\s|\Z)", brief or "", re.M | re.S)
    if not m:
        return ["任务说明没有“背景与入口”一节：执行端要自己找入口、命令和基线，冷启动开销大；按需内联入口、命令和基线"]
    lack = [what for key, what in COLD_START_NEEDS if key not in m.group(1)]
    return ["“背景与入口”没写%s：按需内联，省得执行端自己找" % "、".join(lack)] if lack else []


def _read_brief(path, base_dir):
    if not path:
        return None
    full = path if os.path.isabs(path) else os.path.join(base_dir, path)
    try:
        with open(full, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError as e:
        die("读不了任务说明 %s: %s" % (full, e), 2)


def _repo_name(repo):
    r = (repo or "").rstrip("/")
    name = r.rsplit("/", 1)[-1].rsplit(":", 1)[-1] if r else ""
    if name.endswith(".git"):
        name = name[:-4]
    return name or "repo"


def _demote_headings(text):
    """任务说明里的 Markdown 标题降两级（# → ###），挂到提示词“## 1. 任务说明”下面；代码块里的不动。"""
    out, fence = [], None
    for line in text.splitlines():
        m = re.match(r"^\s*(`{3,}|~{3,})", line)
        if m:
            tok = m.group(1)
            if fence is None:
                fence = tok
            elif tok.startswith(fence[0]) and len(tok) >= len(fence):
                fence = None
        elif fence is None and re.match(r"^#{1,4}\s", line):
            line = "##" + line
        out.append(line)
    return "\n".join(out)


def _format_list(items):
    return ", ".join(items) if items else "none"


def _exec_cmd(b, d, verb, rest=""):
    return ('python3 -I "$TASK_TOOL" %s --branch %s --task %s/%s/a%d --claim <认领号>%s '
            '--executor "<你运行在哪个工具或平台>" --model "<你的模型名>" --depth "<思考深度，不知道就写 unknown>"') % (
                verb, d["coord"], d["pack_id"], b["id"], d["attempt"], rest)


def _beat_cmd(b, d, rest):
    return 'python3 -I "$TASK_TOOL" beat --branch %s --task %s/%s/a%d --claim <认领号> %s' % (d["coord"], d["pack_id"], b["id"], d["attempt"], rest)


SELF_REVIEW_RE = re.compile(r"自审\s*(\d{1,2})\s*轮")            # 交付结论开头的 [自审 N 轮]


def self_review_cap(risk):
    """How many times an executor may review its own work: the same limits as review-protocol.md section 4."""
    return 3 if risk == 2 and not isinstance(risk, bool) else 2


def self_review_rounds(text):
    """N from "[自审 N 轮] …" at the start of a review conclusion; None when the executor did not say."""
    m = SELF_REVIEW_RE.search((text or "")[:40])
    return int(m.group(1)) if m else None


def _self_review(b, d):
    cap = self_review_cap(b.get("risk"))
    return [
        "- 自审：你的环境能开只读的子会话或子代理，就让它只看 diff 和验收标准审查；不能就在卡片写“未独立审查”。"
        "**最多审 %d 轮**（改完再审算新的一轮），第 2 轮起只看上一轮的问题和这次的修复，不重新全量审。%s" % (
            cap, "每轮开审前报一次：`%s`。" % _beat_cmd(b, d, "--review-round <第几轮>") if d else ""),
        "  - 第 %d 轮仍有 Critical、High，或影响验收、数据、权限的问题：**停下，不要再改再审**。把已完成的部分提交推送，按 PARTIAL 交付，"
        "在“未完成任务”写清还剩什么问题、各轮是不是同一类、你判断的根本原因。派发方会决定换做法还是换人接手。" % cap,
        "  - 只剩小问题：记进“衍生/遗留风险”，直接交付，不为它再开一轮。",
        "  - 审查结论最前面写明实际审了几轮，例如 `[自审 1 轮] PASS（0 Critical / 0 High）`。",
    ]


def _dispatch_start(b, d, target, base, br):
    """第 0 节里协同分支派发专用的几条：取基线、取登记工具、登记开工。"""
    more = list(dict.fromkeys(([br] if d.get("exists") else []) + ([d["start_branch"]] if d.get("start_branch") else [])))
    return [
        "- 取到目标分支和起点：`git fetch origin +refs/heads/%s:refs/remotes/origin/%s`%s；是浅克隆（`git rev-parse --is-shallow-repository` 输出 true）"
        "就再运行 `git fetch --unshallow origin`。然后 `git cat-file -e %s^{commit}` 必须成功。" % (
            target, target, "，再 `git fetch origin %s`" % " ".join(more) if more else "", d["start_from"]),
        "- 取出登记工具（只用 Python 3 标准库，放在仓库外）：`TASK_TOOL=\"${TMPDIR:-/tmp}/task-tool-%s.py\" && git show refs/remotes/origin/%s:%s > \"$TASK_TOOL\"`。"
        "每次开新的 shell 都要重新设置 TASK_TOOL。" % (b["id"], d["coord"], d["tool"]),
        "- **改任何文件之前先登记开工**（认领号在启动你的那段话里，没有就写 0）：",
        "  `%s`" % _exec_cmd(b, d, "start"),
        "  退出码 1：任务已取消，或另一个会话已经在做。立刻结束，不要改文件、不要推送。退出码 3：登记没写上，可以继续做，收尾时再试。",
        "- 登记开工后马上运行一次，它会在后台每 10 分钟报一次“还活着”，交付后自己结束：`%s`" % _beat_cmd(
            b, d, "--step 1/4 --background --for %d" % max(240, 4 * int(b.get("est_min") or 0))),
        "- 每进入下一步就报一次进展：开始改代码报 2/4，开始验证报 3/4，开始提交推送报 4/4，例如：`%s`。"
        "这两条命令失败都不影响任务：不用重试，接着做。" % _beat_cmd(b, d, "--step 2/4"),
        "- 分支 %s 只存任务记录：不要切换过去，不要手工往里提交；登记工具会自己处理。不要把结果文件提交到代码分支。" % d["coord"],
        "- 密钥、令牌、登录信息不得写进代码、提交说明和登记内容。",
    ]


def _dispatch_finish(b, d, tasks):
    """第 6 节：用登记工具交付，写不上时它会退到代码分支，再不行才输出卡片。"""
    L = ["## 6. 收尾登记（代码推送成功后运行，照实填写）",
         "- 完成全部或部分任务并已推送时（上文说的“卡片”就是这条命令的各个参数；没做完用 `--status PARTIAL` 和 `--remaining \"<任务ID：中断点>\"`）：",
         "```bash",
         _exec_cmd(b, d, "result", ' --status DONE --done "<从 %s 里选已完成的>" --base <OLD> --candidate <NEW> '
                                   '--review "[自审 <N> 轮] <独立只读审查结论；没做就只写“未独立审查”>" --ci "<运行的命令与结果摘要>" --cleanup "<worktree 是否已清理>" '
                                   '--risks "<写界外发现的问题、做的假设；没有写 none>"' % tasks),
         "```",
         "- `<OLD>`、`<NEW>` 是写界终检里记下的两个提交。实际推送的分支不是 %s 时，加 `--code-branch <实际分支>`。要附更长的说明就写成仓库外的文件，加 `--note-file <文件>`。" % d["code_branch"],
         "- 没有可交付的提交就中止时：",
         "```bash",
         _exec_cmd(b, d, "fail", ' --reason blocked --note "<一句话：卡在哪、缺什么（命令原文和报错）>"'),
         "```",
         "- 原因可选 blocked、aborted、timeout、paused。",
         "- 退出码 2：按提示改好再运行。退出码 3：网络或权限问题，隔一分钟再试，最多三次；仍不行，把命令打印的卡片作为最后一条消息原样输出。",
         "- 登记成功后，最后一条消息只写一句话说明结果。登记之后不要再往代码分支推送新提交。"]
    return L


def _build_prompt(b, ctx):
    sid = b["id"]
    d = ctx.get("dispatch")          # 经协同分支派发（coord.py publish）：开工和收尾改用命令登记，不贴卡片
    br = d["code_branch"] if d else "hq/%s" % sid
    base = ctx["base_sha"]
    target = b["branch"]
    wt = "../%s-wt-%s" % (ctx["repo_name"], br[3:])
    push = ctx["push"]
    title = b.get("title") or (", ".join(b["tasks"]) or sid)
    tasks = ", ".join(b["tasks"]) or sid
    start = d["start_from"] if d else base
    L = []
    L.append("# 外部任务 %s：%s" % (sid, title))
    L.append("")
    L.append("你是被单独派来完成一项开发任务的执行会话。你看不到派发方的任何上下文，本提示词就是全部信息。"
             "你可能运行在任何工具里：只用你环境里实际可用的能力，不要假设有某个特定工具；"
             "下文的命令都是普通 shell 和 git 命令。")
    L.append("")
    if d:
        L.append("## 0. 开工前确认环境（任一项做不到：不要改任何文件，直接按第 6 节报告中止，原因写 blocked）")
    else:
        L.append("## 0. 开工前确认环境（任一项做不到：不要改任何文件，直接按第 6 节输出【HQ 释放锁报备】，原因写 blocked）")
    L.append("- 你能读写仓库 %s 的文件，并能运行 shell 和 git 命令。只能聊天、不能执行命令的环境做不了本任务。" % ctx["repo"])
    if b.get("must_local"):
        L.append("- 本任务只能在派发方指定的那台电脑上做（%s）。你运行在云端容器或别的机器上：属于上面说的“做不到”。" % b["must_local"])
    if d:
        L += _dispatch_start(b, d, target, base, br)
    else:
        L.append("- 基线提交存在：`git cat-file -e %s^{commit}`（失败先运行 `git fetch origin` 再试）。" % base)
        L.append("- 记下开工时间：`date -u +%Y-%m-%dT%H:%M:%SZ`。收尾时再运行一次，两者相差的分钟数填进卡片的“用时”。")
    L.append("")
    L.append("## 1. 任务说明")
    L.append("")
    L.append(_demote_headings(b["_brief"]))
    L.append("")
    L.append("## 2. 写界（只改这里）")
    L.append("- 只允许修改：%s" % _format_list(b["writes"]))
    L.append("- 可写的公共收敛文件（本会话独占）：%s" % _format_list(b["convergent"]))
    L.append("- 禁止修改：%s" % _format_list(ctx["forbidden"](sid)))
    L.append("- 写界外的问题不要顺手改，记进卡片的“衍生/遗留风险”。")
    L.append("")
    L.append("## 3. 工作区（按你的环境选一种）")
    L.append("- A. 本地仓库，可能有别人在同一个仓库里工作（默认）：`git worktree add %s -b %s %s`，之后只在这个目录里工作。" % (wt, br, start))
    L.append("- B. 当前就是只给本任务用的全新副本（例如云端容器、刚 clone 的仓库）：不建 worktree，运行 `git switch -c %s %s`。" % (br, start))
    if d and d.get("exists"):
        L.append("- 远端的 %s 是上一次尝试留下的，起点 %s 就是从它来的，接着做。本地已有同名目录或分支：停下报告，不覆盖、不删除别人的东西。" % (br, start))
    else:
        L.append("- 目录或分支 %s 已存在：停下报告，不覆盖、不删除别人的东西。" % br)
    L.append("- git 写操作（建 worktree、提交、推送）被沙箱或权限拒绝：按你所在工具的方式请用户批准这一条命令；"
             "不要换写法、换工具绕过；批不下来就停下：**保留工作区和改动，不要删除 worktree、不要丢弃或强制清理**，按第 6 节交付"
             "（有提交没推送写 PARTIAL，一个提交都没有就输出释放锁报备，原因 blocked，并写明未提交的改动在哪个目录）。")
    L.append("")
    L.append("## 4. 实现与验证")
    L.append("- 按任务说明里的验收标准和验证级别做；只跑受影响部分的检查，并行度不超过 %d，不启动常驻服务。" % ctx["parallel"])
    if b.get("est_min"):
        L.append("- 预计约 %s 分钟。到 %g 分钟（2 倍）还没完成就停下，把已完成的部分提交推送，按 PARTIAL 收尾；再拖下去任务会被收回，之后推的不再采用。" % (b["est_min"], 2 * float(b["est_min"])))
    if push == "branch":
        L.append("- 每做完一步就提交，过一遍写界自检，再推送到第 5 节的任务分支，最长不超过 30 分钟推一次（没有远程就只提交）。万一中断，别人只能从推上来的提交接着做。")
    L.append("- 不要为了通过而删除、跳过测试或放宽断言。需求有歧义时选最符合目标的解释继续，把假设写进卡片。")
    L.append("- 写界自检（开发中随时做）：`git status --short` 和 `git diff --no-renames --name-only %s HEAD` 列出的每个文件都必须在第 2 节的写界内，"
             "改名、移动、删除的旧路径也算。推送前还有一次终检，见第 5 节。" % base)
    L += _self_review(b, d)
    L.append("")
    L.append("## 5. 提交与推送")
    L.append("- 在分支 %s 上提交。提交说明：标题遵守仓库自己的提交规范（如 Conventional Commits），正文写清改了什么、怎么验证的，"
             "正文末尾加一行 `HQ-Task: hq/%s`。" % (br, sid))
    # 写界终检放在最后一次提交和变基之后、推送之前：变基之前查的区间，变基后会把目标分支上别人的提交算进来；
    # 区间起点取“和目标的共同基点”而不是派发时的旧基线，卡片报的也是这一对提交。
    check = [
        "- 写界终检（在最后一次提交和变基之后、推送之前做；之后又提交或变基过就重做）：",
        "  1. `git status --short` 必须没有输出。有暂存、未提交或未跟踪的改动：写界内的提交进去，写界外的移走，不带着它们推送。",
        "  2. 取 `git merge-base HEAD origin/%s` 记为 OLD（取不到，例如仓库没有远程或远端还没有这个分支，就用基线 %s）；"
        "`git rev-parse HEAD` 记为 NEW。" % (target, base),
        "  3. `git diff --no-renames --name-only <OLD> <NEW>` 列出的每个文件都必须在第 2 节的写界内（改名、移动、删除的旧路径也会列出，同样算）。"
        "没有任何输出说明分支上没有你的改动，不能按 DONE 交付。",
        "  4. 有文件在写界外：从提交里拿掉后重做终检。拿不掉：%s，收口状态写 PARTIAL，并把这些文件写进卡片的“衍生/遗留风险”。"
        % ("不直推，按下面“不直推”的做法推任务分支" if push == "direct" else "照常只推任务分支"),
    ]
    if push == "direct":
        L.append("- 变基：`git fetch origin && git rebase origin/%s`，变基后重跑受影响的验证。" % target)
        L += check
        L.append("- 推送：验证和终检都通过、且收口状态是 DONE 时 `git push origin HEAD:%s`。禁止强推，不开 PR。"
                 "被拒绝（目标分支又有了新提交）就回到“变基”一步，重跑验证和终检后再推。" % target)
        L.append("- 以下情况不直推，改为 `git push origin HEAD:%s`，在卡片写明实际推送的分支，由派发方审后合入："
                 "收口状态是 PARTIAL（没做完）；终检做不了；反复被拒推不上去。" % br)
    elif target == br:
        # the batch's target IS the task branch: push it, never forbid it (v0.24.6: the old text said both)
        L += check
        L.append("- 推送：`git push origin HEAD:%s`（远端还没有这个分支时就是新建；远端已有且领先时先 `git fetch origin %s && git rebase FETCH_HEAD`，再重做终检）。"
                 "只推 %s，不要推送到 main 或任何默认分支，禁止强推，不开 PR。" % (br, br, br))
    else:
        if d:
            sync = "git fetch origin +refs/heads/%s:refs/remotes/origin/%s && git " % (target, target)
            if d.get("exists"):
                L.append("- 合并目标分支的最新提交：`%smerge --no-edit origin/%s`。这个分支已经推送过，**不要变基**。" % (sync, target))
            else:
                L.append("- 变基：`%srebase origin/%s`。分支一旦推送过就不再变基，改用 `git merge --no-edit origin/%s`。" % (sync, target, target))
        else:
            L.append("- 变基：`git fetch origin && git rebase origin/%s`。" % target)
        L += check
        L.append("- 推送：`git push origin HEAD:%s`。**不要推送到 %s**，禁止强推，不开 PR。" % (br, target))
        if d and d.get("exists"):
            L.append("- 推送因为远端 %s 有你没有的提交被拒（多半是上次留下的空的登记提交）：`git fetch origin %s && git merge --no-edit FETCH_HEAD`，重做写界终检再推。" % (br, br))
    L.append("- 平台只允许推送到它自己指定的分支：推到那个分支，在卡片里写实际的分支名。仓库没有远程：只在本地分支 %s 上提交，不用推送。" % br)
    L.append("- 用了 A 方式且已推送成功时才清理：`git worktree remove %s`，再 `git worktree prune`；没推送成功就保留，不加 --force。" % wt)
    L.append("")
    if d:
        return "\n".join(L + _dispatch_finish(b, d, tasks))
    L.append("## 6. 收尾输出（最后一条消息只输出下面一张卡片，照实手填）")
    L.append("完成全部或部分任务并已推送（或本地已提交）时：")
    L.append("```text")
    L.append("【HQ 同步汇报卡片】")
    L.append("会话ID: %s" % sid)
    L.append("收口状态: DONE | PARTIAL")
    L.append("完成任务: <只写任务ID，逗号分隔，从 %s 里选已完成的>" % tasks)
    L.append("未完成任务: none | <任务ID：中断点>")
    L.append("目标分支与提交: %s @ <OLD>..<NEW>（写界终检里记下的两个提交的 sha，推送后不要重新取；实际推送的分支：<分支名>）" % target)
    L.append("改动文件数与摘要: <git diff --stat <OLD> <NEW> 的最后一行>")
    L.append("独立只读审查: [自审 <N> 轮] <审查结论；没做就只写“未独立审查”>")
    L.append("本地CI验证: <运行的命令与结果摘要>")
    L.append("清理状态: <worktree 是否已清理>")
    L.append("衍生/遗留风险: none | <写界外发现的问题、做的假设>")
    L.append("执行端: <你运行在哪个工具或平台>")
    L.append("执行模型: <你的模型名> / <思考深度，不知道就写 unknown>")
    L.append("用时: <分钟数>")
    L.append("```")
    L.append("一个提交都没推送（也没在本地提交）就中止时：")
    L.append("```text")
    L.append("【HQ 释放锁报备】")
    L.append("会话ID: %s" % sid)
    L.append("原因: blocked | aborted | timeout")
    L.append("远端分支状态: 未推送")
    L.append("说明: <一句话：卡在哪、缺什么（命令原文和报错）；有未提交的改动写明所在目录>")
    L.append("```")
    return "\n".join(L)


_BR = r"[`*]*([A-Za-z0-9._/-]+)"
_PUSH_RE = re.compile(r"git push origin (?:HEAD:)?([A-Za-z0-9._/-]+)|(?<!不要)(?<!禁止)(?<!不得)推送到\s*" + _BR + r"|只推\s*" + _BR)
_NOPUSH_RE = re.compile(r"(?:不要|禁止|不得)推送到\s*" + _BR)


def push_contradictions(text):
    """Branch names that a prompt both tells the executor to push to and not to push to (sorted)."""
    pushed = {x for m in _PUSH_RE.finditer(text) for x in m.groups() if x}
    banned = {m.group(1) for m in _NOPUSH_RE.finditer(text)}
    return sorted(pushed & banned)


def cmd_render_prompt(args):
    raw_batches, ex, cv = load_plan(args.plan)
    plan_obj = {}
    if args.plan != "-":
        try:
            with open(args.plan, encoding="utf-8") as fh:
                plan_obj = json.load(fh)
        except (OSError, ValueError):
            plan_obj = {}
    if not isinstance(plan_obj, dict):
        plan_obj = {}
    base_dir = os.path.dirname(os.path.abspath(args.plan)) if args.plan != "-" else os.getcwd()
    st = load_state(args.file) if args.file else empty_state()
    # The plan's list adds to the table's (and to what live reservations carried in); it never replaces them.
    hq_ex, _conv = effective_lists(st, ex, cv)
    repo = (args.repo or plan_obj.get("repo") or "").strip()
    base_sha = (args.base_sha or plan_obj.get("base_sha") or "").strip()
    if not repo or not base_sha:
        die("render-prompt 需要仓库（--repo 或计划里的 repo）和基线提交（--base-sha 或计划里的 base_sha）", 2)
    if not re.match(r"^[0-9a-fA-F]{7,64}$", base_sha):
        die("base_sha 必须是提交 sha: %r" % base_sha, 2)
    push = (args.push or plan_obj.get("push") or "branch").strip()
    if push not in ("branch", "direct"):
        die("push 只能是 branch 或 direct", 2)
    normed = []
    for rb in raw_batches:
        b = normalize_batch(rb)
        brief = _read_brief((rb.get("brief") if isinstance(rb, dict) else None), base_dir)
        if not brief:
            die("批次 %s 缺少任务说明（brief：HQ 写好的说明文件路径）" % b["id"], 2)
        b["_brief"] = brief
        b["_alternates"] = rb.get("_alternates") or []
        normed.append(b)
    if args.id:
        if args.id not in [b["id"] for b in normed]:
            die("计划里没有批次 %s（计划里有：%s）：核对 --id，或换成对应的计划文件"
                % (args.id, ", ".join(b["id"] for b in normed) or "无"), 2)
    live_pending, _ = split_pending(st)
    others = {}
    for kind, recs in (("locks", st.get("locks") or {}), ("pending", live_pending)):
        for k, rec in recs.items():
            others[k] = _record_paths(kind, k, rec, "writes") + _record_paths(kind, k, rec, "convergent")
    for b in normed:
        others[b["id"]] = b["writes"] + b["convergent"]

    def forbidden(sid):
        items = list(hq_ex)
        for k, ws in sorted(others.items()):
            if k != sid:
                items += ws
        seen, out = set(), []
        for x in items:
            if x not in seen:
                seen.add(x); out.append(x)
        return out

    ctx = {"repo": repo, "repo_name": _repo_name(repo), "base_sha": base_sha, "push": push,
           "parallel": max(1, int(args.parallel)), "forbidden": forbidden}
    results = []
    for b in normed:
        if args.id and b["id"] != args.id:
            continue
        prompt = _build_prompt(b, ctx)
        bad = push_contradictions(prompt)
        if bad:  # self-check: one branch both pushed to and forbidden would leave the executor unable to push
            die("批次 %s 的提示词自相矛盾：分支 %s 同时出现在推送和“不要推送到”指令里（检查任务说明和 branch）"
                % (b["id"], ", ".join(bad)), 4)
        rec = {"id": b["id"], "prompt": prompt, "warnings": lint_pack_text(b["_brief"]),
               "cold_start": cold_start_hints(b["_brief"])}
        if b.get("model") or b.get("effort"):
            rec["recommend"] = {"model": b.get("model"), "effort": b.get("effort"),
                                "effort_hint": effort_hint(b.get("model"), b.get("effort")),
                                "tier_warnings": tier_warnings(b),
                                "alternates": [{k: c[k] for k in ("model", "effort", "fit", "note")} for c in b["_alternates"]]}
        results.append(rec)
    if args.out_dir:
        os.makedirs(args.out_dir, exist_ok=True)
        for r in results:
            with open(os.path.join(args.out_dir, "%s.prompt.md" % r["id"]), "w", encoding="utf-8") as fh:
                fh.write(r["prompt"] + "\n")
    has_warn = any(r["warnings"] for r in results)
    if args.markdown:
        out = []
        by_id = {b["id"]: b for b in normed}
        for r in results:
            b = by_id[r["id"]]
            head = "### %s · %s" % (r["id"], b.get("title") or ", ".join(b["tasks"]) or r["id"])
            if b.get("tier"):
                head += " ｜ %s" % b["tier"]
            if r.get("recommend"):
                rc = r["recommend"]
                head += " ｜ 推荐 %s" % " / ".join(x for x in (rc["model"], rc["effort"]) if x)
                if rc["effort_hint"]:
                    head += "（%s）" % rc["effort_hint"]
            if b.get("est_min"):
                head += " ｜ 预计 %s 分钟" % b["est_min"]
            if b.get("must_local"):
                head += " ｜ 必须在本机执行：%s" % b["must_local"]
            block = [head, ""]
            alts = (r.get("recommend") or {}).get("alternates")
            if alts:
                block.append("> 备选：%s" % "；".join("%s / %s%s" % (
                    c["model"], c["effort"], "（⚠ 弱于这一档）" if c["fit"] is False else "") for c in alts))
            if any("gemini-4-neon" in m for m in [b.get("model") or ""] + [c["model"] for c in alts or []]):
                block.append("> ℹ gemini-4-neon 需要 Antigravity 付费账号；没有时用 gemini-helium / xhigh（弱于 T3）")
            block += ["> ⚠ 选档：%s" % w for w in (r.get("recommend") or {}).get("tier_warnings", [])]
            for w in r["warnings"]:
                block.append("> ⚠ 任务说明里有%s：%s（提示词要能发给任何模型，确认是任务内容本身需要，否则改掉）" % (
                    {"model_or_vendor_name": "模型/厂商名", "host_specific_tool": "宿主专有的工具或命令写法",
                     "effort_setting": "思考深度设置"}[w["kind"]], ", ".join(w["matches"])))
            for h in r["cold_start"]:
                block.append("> ℹ 冷启动：%s" % h)
            block += ["① 启动提示词（复制到任意模型的新会话）", "````text", r["prompt"], "````"]
            out.append("\n".join(block))
        print("\n\n".join(out))
    else:
        print(json.dumps({"ok": True, "prompts": results}, ensure_ascii=False, indent=2))
    return 3 if (has_warn and args.strict) else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="hq 联邦多会话（F 通道）全局写锁与零越界审计工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init", help="初始化或更新锁表")
    s.add_argument("--file", required=True)
    s.add_argument("--hq-exclusive", help="HQ 独占文件，逗号分隔")
    s.add_argument("--convergent", help="项目级公共收敛文件/目录，逗号分隔")
    s.add_argument("--handoff-file", default=None,
                   help="HQ 交接文件（PLAYBOOK federated.handoff_file，默认 %s），始终算 HQ 独占" % DEFAULT_HANDOFF_FILE)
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
    s.add_argument("--branch", default=None, help="目标分支（默认 main；转换预留包时继承包里的分支）")
    s.add_argument("--note", default="")
    s.add_argument("--model", default="", help="执行端实际使用的模型")
    s.add_argument("--effort", default="", help="执行端实际使用的思考深度")
    s.add_argument("--executor", default="", help="执行端（claude-code、codex、gemini、kimi…）")

    s = sub.add_parser("audit", help="核验实际改动文件 100%% 落在声明写界内")
    s.add_argument("--file", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--repo", default=".")
    s.add_argument("--target", help="合并前的目标提交或分支（如 origin/main）；与 --candidate 成对：审两者的共同基点到候选")
    s.add_argument("--candidate", help="要审的候选提交（分支模式下是取回的 hq/<id>；执行端推送前自审用 HEAD）")
    s.add_argument("--range", help="显式提交区间 <起点>..<终点>（起点须是终点的祖先；直推模式用 <目标旧提交>..<候选提交>）；"
                                   "<目标>...<候选> 等同 --target/--candidate")
    s.add_argument("--files", help="逗号分隔的改动文件列表")
    s.add_argument("--files-file", help="改动文件清单的路径或 -（stdin）：每行一个，或按 NUL 分隔（git diff --name-only -z）；"
                                        "文件名原样读，不裁空白")
    s.add_argument("--allow-empty", action="store_true", help="一个文件都没审到时仍算通过（默认失败）；只用于已核实的只读或无需改动任务")
    s.add_argument("--ignore-worktree", action="store_true",
                   help="不检查 --repo 工作区里未提交的改动（默认在 HEAD 就是候选提交时另列暂存、未暂存、未跟踪项，越界即失败）")

    s = sub.add_parser("unlock", help="释放活跃外部锁")
    s.add_argument("--file", required=True)
    s.add_argument("--id", required=True)
    s.add_argument("--reason", default="done", help="done | partial | aborted | timeout | blocked | paused | cancel | manual")

    s = sub.add_parser("status", help="查看当前活跃锁与公共收敛文件归属")
    s.add_argument("--file", required=True)
    s.add_argument("--markdown", action="store_true")

    s = sub.add_parser("render-cards", help="校验计划后生成单项/组合【HQ 开工报备】文案")
    s.add_argument("--plan", required=True)
    s.add_argument("--file", help="可选锁表路径，用于同时对照现有活跃锁与预留包")
    s.add_argument("--reserve", action="store_true", help="校验通过后把这批登记为预留（pending），防止下次打包重叠")
    s.add_argument("--ttl-h", type=float, default=None, help="预留有效期（小时，默认 24）")
    s.add_argument("--pack-id", default=None, help="本次打包 ID（默认 pack-<时间戳>）")
    s.add_argument("--markdown", action="store_true")

    s = sub.add_parser("render-report", help="生成标准【HQ 同步汇报卡片】或【HQ 释放锁报备】文案")
    s.add_argument("--kind", choices=["sync", "release"], required=True, help="卡片类型：sync 或 release")
    s.add_argument("--id", required=True, help="外部会话 ID")
    s.add_argument("--status", choices=["DONE", "PARTIAL"], default=None, help="同步卡片收口状态（DONE 或 PARTIAL）；不传写“未提供”")
    s.add_argument("--tasks", default=None, help="已完成任务，逗号分隔；不传写“未提供”")
    s.add_argument("--remaining", default=None, help="未完成任务与中断点；确实没有就传 none，不传写“未提供”")
    s.add_argument("--branch", default=None, help="目标分支（省略时在指定 --repo 后自动读取当前分支）")
    s.add_argument("--repo", default=None, help="可选 git 仓库路径，用于自动提取提交区间、diff 摘要与 worktree 状态")
    s.add_argument("--base", default=None, help="区间起点，配合 --repo 自动生成区间与 diff stat；传推送前写界终检的“目标旧提交”"
                                               "（git merge-base HEAD origin/<目标分支>），不要传派发时的旧基线")
    s.add_argument("--range", default=None, help="显式指定提交区间，如 <目标旧提交>..<候选提交>")
    s.add_argument("--stat", default=None, help="显式指定 git diff --stat 末尾摘要行")
    s.add_argument("--review", default=None, help="独立只读审查结果摘要（原文，如 VERDICT: PASS (...)；没做就写“未独立审查”）；不传写“未提供”")
    s.add_argument("--ci", default=None, help="本地 CI 验证摘要；不传写“未提供”")
    s.add_argument("--cleanup", default=None, help="worktree 与临时分支清理状态；不传时有 --repo 只报 git worktree list 看到的，否则写“未提供”")
    s.add_argument("--risks", default=None, help="衍生或遗留风险；确实没有就传 none，不传写“未提供”")
    s.add_argument("--reason", choices=["aborted", "timeout", "blocked", "paused"], default="paused", help="释放锁原因（kind=release）")
    s.add_argument("--remote-status", default=None, help="远端分支状态（kind=release，如 未推送 / 已推送至 hq/S2（未合入））；不传写“未提供”")
    s.add_argument("--note", default="", help="释放锁说明（kind=release）")
    s.add_argument("--executor", default=None, help="执行端（claude-code、codex、gemini、kimi…，kind=sync 可选）")
    s.add_argument("--model", default=None, help="执行端实际使用的模型（kind=sync 可选）")
    s.add_argument("--effort", default=None, help="执行端实际使用的思考深度（kind=sync 可选）")
    s.add_argument("--minutes", type=float, default=None, help="实际用时（分钟，kind=sync 可选）")
    s.add_argument("--markdown", action="store_true", help="输出带 text 围栏的可复制文案")

    s = sub.add_parser("render-prompt", help="生成外部任务包的模型中立启动提示词（检查任务说明里的模型/宿主专有写法；同一分支既要推又不让推时退出码 4）")
    s.add_argument("--plan", required=True, help="计划 JSON；批次带 brief（HQ 写好的任务说明文件，相对计划文件）")
    s.add_argument("--file", help="可选锁表路径：把活跃锁和预留包的写界列进禁止修改")
    s.add_argument("--id", default=None, help="只生成这个批次")
    s.add_argument("--repo", default=None, help="仓库名或地址（默认取计划里的 repo）")
    s.add_argument("--base-sha", default=None, help="基线提交 sha（默认取计划里的 base_sha）")
    s.add_argument("--push", choices=["branch", "direct"], default=None, help="推送方式（默认取计划里的 push，再默认 branch）")
    s.add_argument("--parallel", type=int, default=2, help="验证命令并行度上限（默认 2）")
    s.add_argument("--out-dir", default=None, help="同时把每包提示词写成 <dir>/<id>.prompt.md")
    s.add_argument("--strict", action="store_true", help="任务说明有警告时退出码 3")
    s.add_argument("--markdown", action="store_true")

    args = ap.parse_args(argv)
    global _FOLD
    _FOLD = case_insensitive_at(getattr(args, "file", None) or ".")
    return {
        "init": cmd_init,
        "check-plan": cmd_check_plan,
        "lock": cmd_lock,
        "audit": cmd_audit,
        "unlock": cmd_unlock,
        "status": cmd_status,
        "render-cards": cmd_render_cards,
        "render-report": cmd_render_report,
        "render-prompt": cmd_render_prompt,
    }[args.cmd](args)


def run(argv=None):
    """main() with one exit code for every failure that is not a conflict: an unexpected error exits 2, never 1."""
    try:
        return main(argv)
    except Exception:  # SystemExit / KeyboardInterrupt pass through
        traceback.print_exc()
        print("federated-locks: 内部错误（堆栈见上），按输入错误处理、退出码 2。锁表只在校验通过后整体替换，不会留下写了一半的锁表；"
              "把这条命令和堆栈交给 HQ 维护者", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(run())
