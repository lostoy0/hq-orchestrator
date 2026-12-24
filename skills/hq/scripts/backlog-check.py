#!/usr/bin/env python3
"""Check a /hq-plan backlog (hq-backlog/1). Read-only.

  backlog-check.py <backlog.json> [--prd <requirements doc>] [--format md|json]

With --prd the requirements doc is the requirement index both planning and execution check against: a P0 there
(functional or non-functional) must be in the backlog and covered by a task, or carry `implemented` evidence.
Without it the output says the requirement source was not checked.

Exit codes: 0 no errors (warnings allowed), 1 errors found, 2 bad arguments / unreadable file.
Format: skills/hq/references/backlog-schema.md
"""
import argparse
import json
import re
import sys

SCHEMA = "hq-backlog/1"
KINDS = {"code", "docs", "research", "review", "config"}
VERIFY = {"doc", "code", "high", "e2e"}
STATUS = {"todo", "in_progress", "done", "blocked", "dropped", "hold"}
# hold: waiting on someone else's decision (e.g. a scope change the customer has not confirmed); never dispatched
HUMAN = {"device", "ios_build", "store_account", "test_account", "customer_doc", "manual_check"}
PRIO = {"P0", "P1", "P2"}
TIERS = ["T0", "T1", "T2", "T3", "T4"]
DIMS = ("scope", "ambiguity", "context", "risk", "verify")
# Ids keep the project's own scheme (hq writes F-001 / B-001 / R1; an imported plan may use REQ-001, NFR-01,
# LC-01, DF-V1-BASE01, M1 ...). Only the shape is checked: an upper-case prefix, a dash, a number.
REQ_RE = re.compile(r"^[A-Z][A-Z0-9]*-\d+$")
TASK_RE = re.compile(r"^[A-Z][A-Z0-9]*(-[A-Z0-9]+)+$")
REL_RE = re.compile(r"^[A-Za-z][\w.-]{0,31}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LONG_TASK_MIN = 120
NEED_CMD = ("code", "high")        # verify levels that must come with a command that can be re-run
BELOW_HIGH = ("doc", "code")       # on the doc < code < high ladder (e2e is not on it): too weak for risk 2
EPS = 1e-9
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
PRIO_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])(P[0-2])(?![A-Za-z0-9])")
PRIO_FIELD_RE = re.compile(r"^\s*[-*]\s*\**优先级\**\s*[：:]\s*\**\s*(P[0-2])(?![A-Za-z0-9])")
PRIO_CELL_RE = re.compile(r"^[\[（(〔【]?\s*(P[0-2])\s*[\]）)〕】]?$")
DEPRECATED_RE = re.compile(r"已废弃|已作废|deprecated", re.I)  # ids are never reused: a removed requirement is marked
# `implemented` must say where to look; a bare status word is a self-declared waiver, not evidence
VAGUE_EVIDENCE_RE = re.compile(
    r"^(已经?(有|有实现|实现|完成|上线|做完?)了?|实现了?|完成了?|做了|有|是|同上|见代码|见仓库|略|无|"
    r"yes|y|true|done|ok|implemented|n/?a|tbd|todo|[-—…。.．\s]+)$", re.I)
# an acceptance item that cannot be checked: the whole item is “功能正常” / “没问题” / “works”, nothing to test against
VAGUE_ACCEPT_RE = re.compile(
    r"^(功能|功能都|各项功能|页面|接口|系统|程序|一切|全部|整体|运行|使用)?"
    r"(正常|正常工作|正常运行|正常使用|可用|能用|好用|没问题|没有问题|无问题|无误|无bug|没有bug|没bug|ok|完成|已完成|实现|已实现|"
    r"符合预期|达到预期|满足需求|满足要求|符合需求|符合要求|按需求实现|按设计实现|跟设计一致|与设计一致|测试通过|通过测试|验收通过|通过|"
    r"同上|待定|待补|略|无)$"
    r"|^(it )?(works?|working|ok|okay|done|pass(es|ed)?|as expected|works as expected|no bugs?|tbd|todo|n/?a|lgtm)$", re.I)


def tier_for(score):
    """calibration.md score bands: T0 0-1, T1 2-3, T2 4-5, T3 6-7, T4 8-10."""
    return TIERS[min(4, score // 2)]


def is_str(v):
    return isinstance(v, str) and v.strip() != ""


def is_str_list(v, allow_empty=True):
    return isinstance(v, list) and all(is_str(x) for x in v) and (allow_empty or len(v) > 0)


def is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def evidence_ok(v):
    return is_str(v) and not VAGUE_EVIDENCE_RE.match(v.strip())


def vague_acceptance(v):
    """True for an acceptance item with nothing to check, such as “功能正常。” or “works”."""
    if not isinstance(v, str):
        return False
    s = re.sub(r"\s+", " ", re.sub(r"[\s。.!！,，;；、~～]+$", "", v.strip())).lower()
    return bool(VAGUE_ACCEPT_RE.match(s) or VAGUE_ACCEPT_RE.match(s.replace(" ", "")))


def prd_index(text, prefixes):
    """{id: "P0" | "P1" | "P2" | None} for the requirement ids a requirements doc mentions.

    The priority is read only where an id is defined: a heading that starts with the id (`### F-001 登录` with a
    `- 优先级：P0` field below it, or `### REQ-001 〔P0〕登录` carrying the priority itself), or a table row whose
    first cell is the id (`| F-001 | 登录 | P0 | MVP |`). Ids that are only mentioned get None (priority unknown).
    When two places disagree the stricter priority wins. An id whose heading or table row says 已废弃 is left out:
    that is how the requirements doc drops a requirement."""
    text = COMMENT_RE.sub("", text.replace("\r\n", "\n"))
    id_re = r"(?:%s)-\d+" % "|".join(map(re.escape, prefixes))
    out = {m: None for m in re.findall(r"\b%s\b" % id_re, text)}
    dead = set()

    def note(rid, pr):
        if rid in out and pr and (out[rid] is None or pr < out[rid]):
            out[rid] = pr

    head_re = re.compile(r"^#{1,6}\s+(?:\d+(?:\.\d+)*[.、)]?\s+)?[*`\[【（(]*(%s)\b(.*)$" % id_re)
    lines = text.split("\n")
    for i, line in enumerate(lines):
        m = head_re.match(line)
        if m:
            if DEPRECATED_RE.search(line):
                dead.add(m.group(1))
            tok = PRIO_TOKEN_RE.search(m.group(2))
            note(m.group(1), tok.group(1) if tok else None)
            for nxt in lines[i + 1:]:  # the id's own block: up to the next heading
                if re.match(r"^#{1,6}\s", nxt):
                    break
                f = PRIO_FIELD_RE.match(nxt)
                if f:
                    note(m.group(1), f.group(1))
                    break
        elif line.lstrip().startswith("|"):
            cells = [c.strip().strip("*`") for c in line.strip().strip("|").split("|")]
            if cells and re.match(r"^%s$" % id_re, cells[0]):
                if DEPRECATED_RE.search(line):
                    dead.add(cells[0])
                for c in cells[1:]:
                    pm = PRIO_CELL_RE.match(c)
                    if pm:
                        note(cells[0], pm.group(1))
                        break
    return {k: v for k, v in out.items() if k not in dead}


def _own_parse(raw):
    """(normalized entry, path segments, may be a directory). Segments are None for a module id such as M-03
    (a name, not a path). An entry may be a directory unless its last segment looks like a file name
    (`login.ts`, `user.*`); a trailing slash or a final `**` always means a directory."""
    p = re.sub(r"/+", "/", raw.strip())
    while p.startswith("./"):
        p = p[2:]
    slash = p.endswith("/") and len(p) > 1
    p = p.rstrip("/") or p
    if TASK_RE.match(p):
        return p, None, False
    # character classes and brace lists are widened to ? and *: this only feeds a warning, so over-matching is fine
    segs = [re.sub(r"\{[^{}]*\}", "*", re.sub(r"\[[^\]]*\]", "?", x)) for x in p.split("/")]
    return p, segs, slash or segs[-1] == "**" or "." not in segs[-1][1:]


def _seg_meet(a, b):
    """True when some file or directory name matches both segment patterns (* and ? wildcards)."""
    if a == b:
        return True
    if "*" not in a and "?" not in a and "*" not in b and "?" not in b:
        return False
    memo = {}

    def go(i, j):
        k = (i, j)
        if k not in memo:
            if i == len(a) and j == len(b):
                r = True
            elif i < len(a) and a[i] == "*":
                r = go(i + 1, j) or (j < len(b) and go(i, j + 1))
            elif j < len(b) and b[j] == "*":
                r = go(i, j + 1) or (i < len(a) and go(i + 1, j))
            elif i == len(a) or j == len(b):
                r = False
            else:
                r = (a[i] == "?" or b[j] == "?" or a[i] == b[j]) and go(i + 1, j + 1)
            memo[k] = r
        return memo[k]
    return go(0, 0)


def _path_meet(A, dir_a, B, dir_b):
    """True when the two entries can cover the same path. An entry that may be a directory also covers
    everything under it, so `src/auth` meets `src/auth/login.ts`; so does any entry the other one literally
    puts files under (`conf.d` and `conf.d/app.conf`)."""
    short, long_ = (A, B) if len(A) < len(B) else (B, A)
    if long_[:len(short)] == short and not any("*" in x or "?" in x for x in short):
        return True
    if not dir_a and not dir_b:  # both name files: a shared path has to end the same way too (cheap early no)
        for x, y in zip(reversed(A), reversed(B)):
            if x == "**" or y == "**":
                break
            if not _seg_meet(x, y):
                return False
    memo = {}

    def go(i, j):
        if i == len(A):
            return dir_a or all(x == "**" for x in B[j:])
        if j == len(B):
            return dir_b or all(x == "**" for x in A[i:])
        k = (i, j)
        if k not in memo:
            if A[i] == "**":
                memo[k] = go(i + 1, j) or go(i, j + 1)
            elif B[j] == "**":
                memo[k] = go(i, j + 1) or go(i + 1, j)
            else:
                memo[k] = _seg_meet(A[i], B[j]) and go(i + 1, j + 1)
        return memo[k]
    return go(0, 0)


def owns_overlap(a, b):
    """True when two owns entries can cover the same file: the same path, a directory and something under it
    (`src/auth` and `src/auth/login.ts`), or globs that can match the same path (`src/auth/**` and
    `src/auth/login.ts`). Module ids (`M-03`) only overlap with themselves."""
    (pa, A, da), (pb, B, db) = _own_parse(a), _own_parse(b)
    if pa == pb:
        return True
    return A is not None and B is not None and _path_meet(A, da, B, db)


def overlapping_owns(entries):
    """entries: [(key, owns entry)] in order. Yields (key1, entry1, key2, entry2) for every overlapping pair,
    earlier entry first. Entries are indexed by their leading literal segments (two entries can only overlap
    when one's literal prefix is a prefix of the other's), so disjoint backlogs stay close to linear."""
    root = {"kids": {}, "here": [], "below": []}
    names = {}
    for key, raw in entries:
        p, segs, isdir = _own_parse(raw)
        if segs is None:  # module id: only an identical id overlaps
            for okey, oraw in names.setdefault(p, []):
                yield okey, oraw, key, raw
            names[p].append((key, raw))
            continue
        item = (key, raw, p, segs, isdir)
        node, path, cands = root, [root], []
        for x in segs:
            if "*" in x or "?" in x:
                break
            cands += node["here"]
            node = node["kids"].setdefault(x, {"kids": {}, "here": [], "below": []})
            path.append(node)
        cands += node["below"]
        for okey, oraw, op, osegs, odir in cands:
            if op == p or _path_meet(osegs, odir, segs, isdir):
                yield okey, oraw, key, raw
        node["here"].append(item)
        for n in path:
            n["below"].append(item)


def check(doc, prd_text=None):
    errs, warns = [], []
    E = lambda where, msg: errs.append("%s: %s" % (where, msg))
    W = lambda where, msg: warns.append("%s: %s" % (where, msg))

    if not isinstance(doc, dict):
        E("root", "顶层必须是对象")
        return errs, warns, {}
    if doc.get("schema") != SCHEMA:
        E("schema", "必须是 %r" % SCHEMA)
    if not is_str(doc.get("project")):
        E("project", "缺失或为空")
    if not (isinstance(doc.get("updated"), str) and DATE_RE.match(doc["updated"])):
        E("updated", "必须是 YYYY-MM-DD")
    if not isinstance(doc.get("based_on"), dict):
        E("based_on", "必须是对象")
    for k in ("requirements", "releases", "tasks"):
        if not isinstance(doc.get(k), list):
            E(k, "必须是数组")
    if "milestones" in doc and not isinstance(doc.get("milestones"), list):
        E("milestones", "必须是数组")
    if errs:
        return errs, warns, {}

    # milestones: external readiness (accounts, devices, customer documents), as an offset from project start
    miles = {}
    for i, m in enumerate(doc.get("milestones") or []):
        w = "milestones[%d]" % i
        if not isinstance(m, dict):
            E(w, "必须是对象"); continue
        mid = m.get("id")
        if not (isinstance(mid, str) and TASK_RE.match(mid)):
            E(w, "id 必须是大写前缀加名称，如 M-ACCOUNTS"); continue
        w = "milestone %s" % mid
        if mid in miles:
            E(w, "id 重复"); continue
        miles[mid] = m
        for k in ("name", "owner"):
            if not is_str(m.get(k)):
                E(w, "%s 缺失或为空" % k)
        at = m.get("at_min")
        if not (isinstance(at, (int, float)) and not isinstance(at, bool) and at >= 0):
            E(w, "at_min 必须是 ≥0 的数字（距项目开始的分钟数）")

    # releases
    rel_order = {}
    for i, r in enumerate(doc["releases"]):
        w = "releases[%d]" % i
        if not isinstance(r, dict):
            E(w, "必须是对象"); continue
        rid = r.get("id")
        if not (isinstance(rid, str) and REL_RE.match(rid)):
            E(w, "id 必须以字母开头，如 R1、M1、v1.1"); continue
        w = "release %s" % rid
        if rid in rel_order:
            E(w, "id 重复"); continue
        rel_order[rid] = i
        for k in ("name", "goal"):
            if not is_str(r.get(k)):
                E(w, "%s 缺失或为空" % k)
        if not is_str_list(r.get("exit_criteria"), allow_empty=False):
            E(w, "exit_criteria 必须是非空字符串数组")
    if not rel_order:
        E("releases", "至少要有一个版本")

    # requirements
    reqs = {}
    for i, q in enumerate(doc["requirements"]):
        w = "requirements[%d]" % i
        if not isinstance(q, dict):
            E(w, "必须是对象"); continue
        qid = q.get("id")
        if not (isinstance(qid, str) and REQ_RE.match(qid)):
            E(w, "id 必须是大写前缀加编号，如 F-001、NFR-001、REQ-001"); continue
        w = "requirement %s" % qid
        if qid in reqs:
            E(w, "id 重复"); continue
        reqs[qid] = q
        if not is_str(q.get("title")):
            E(w, "title 缺失或为空")
        if q.get("priority") not in PRIO:
            E(w, "priority 必须是 P0/P1/P2")
        if "release" not in q:
            E(w, "缺 release（暂不安排写 null）")
        elif q["release"] is not None and q["release"] not in rel_order:
            E(w, "release %r 不存在" % q["release"])
        if q.get("implemented") not in (None, False) and not evidence_ok(q["implemented"]):
            E(w, "implemented 要写证据：去哪里核对已有实现（代码位置、测试名、提交或版本号），不能只写“已实现”或 true")

    # tasks
    tasks = {}
    imported = bool(doc.get("imported_from"))  # converted from another plan: its own task granularity is kept
    long_imported = []
    for i, t in enumerate(doc["tasks"]):
        w = "tasks[%d]" % i
        if not isinstance(t, dict):
            E(w, "必须是对象"); continue
        tid = t.get("id")
        if not (isinstance(tid, str) and TASK_RE.match(tid)):
            E(w, "id 必须是大写前缀加编号，如 B-001、DF-V1-BASE01"); continue
        w = "task %s" % tid
        if tid in tasks:
            E(w, "id 重复"); continue
        tasks[tid] = t
        if t.get("release") not in rel_order:
            E(w, "release %r 不存在" % t.get("release"))
        if not is_str(t.get("title")):
            E(w, "title 缺失或为空")
        if t.get("kind") not in KINDS:
            E(w, "kind 必须是 %s 之一" % "/".join(sorted(KINDS)))
        if not is_str_list(t.get("requirements")):
            E(w, "requirements 必须是字符串数组")
        else:
            for q in t["requirements"]:
                if q not in reqs:
                    E(w, "引用了不存在的需求 %s" % q)
            if not t["requirements"] and not is_str(t.get("notes")):
                W(w, "没有关联需求，notes 里写明它为谁服务")
        if not is_str_list(t.get("depends_on")):
            E(w, "depends_on 必须是字符串数组")
        if not is_str_list(t.get("owns"), allow_empty=False):
            E(w, "owns 必须是非空字符串数组")
        if not is_str_list(t.get("acceptance"), allow_empty=False):
            E(w, "acceptance 至少 1 条")
        if t.get("verify_level") not in VERIFY:
            E(w, "verify_level 必须是 doc/code/high/e2e")
        if t.get("verify_cmd") is not None and not isinstance(t["verify_cmd"], str):
            E(w, "verify_cmd 必须是字符串或 null")
        if t.get("status") not in STATUS:
            E(w, "status 必须是 %s 之一" % "/".join(sorted(STATUS)))
        elif t["status"] == "hold" and not is_str(t.get("hold_reason")):
            E(w, "status 为 hold 时必须写 hold_reason（在等谁的什么决定）")
        if "needs_human" in t:
            nh = t["needs_human"]
            if not (is_str_list(nh, allow_empty=False) and all(x in HUMAN for x in nh)):
                E(w, "needs_human 必须是非空数组，取值 %s" % "/".join(sorted(HUMAN)))
            if not is_str(t.get("human_step")):
                E(w, "有 needs_human 时必须写 human_step（需要人做的那一步，一句话）")
        elif "human_step" in t:
            W(w, "写了 human_step 却没有 needs_human")
        if "must_local" in t and not is_str(t["must_local"]):
            E(w, "must_local 要写原因（为什么只能在用户的电脑上做，一句话）；不需要就去掉这个字段")
        if t.get("ready_after") is not None:
            ra = t["ready_after"]
            if not isinstance(ra, str) or ra not in miles:
                E(w, "ready_after %r 不是顶层 milestones 里的里程碑" % (ra,))
        est = t.get("est_min")
        if not (isinstance(est, (int, float)) and not isinstance(est, bool) and est > 0):
            E(w, "est_min 必须是正数")
        elif est > LONG_TASK_MIN:
            if imported:
                long_imported.append(tid)
            else:
                W(w, "est_min=%s 超过 %d，建议拆分" % (est, LONG_TASK_MIN))
        # tier
        sc = t.get("score")
        ok_score = isinstance(sc, dict) and all(is_int(sc.get(d)) and 0 <= sc[d] <= 2 for d in DIMS)
        if not ok_score:
            E(w, "score 必须含 %s，每项 0–2 的整数" % "/".join(DIMS))
        if t.get("status") not in ("done", "dropped"):  # finished and cancelled tasks are history, not re-judged
            for i, a in enumerate(t.get("acceptance") if is_str_list(t.get("acceptance")) else []):
                if vague_acceptance(a):
                    E(w, "acceptance 第 %d 条“%s”无法检验：写成能判定对错的条件，例如“断网时显示重试按钮”“密码错 5 次锁定 10 分钟”"
                      % (i + 1, a.strip()))
            vl = t.get("verify_level")
            if vl in NEED_CMD and not is_str(t.get("verify_cmd")):
                E(w, "verify_level 为 %s 时必须写 verify_cmd（能复跑的验证命令）" % vl)
            if ok_score and sc["risk"] == 2 and vl in BELOW_HIGH:
                E(w, "风险 2 的任务 verify_level 至少是 high，现在是 %s（数据、安全、并发、迁移、公开 API 不能只做文档级或普通代码级验证）" % vl)
        ts = t.get("tier_score")
        if not (is_int(ts) and 0 <= ts <= 10):
            E(w, "tier_score 必须是 0–10 的整数")
        elif ok_score and ts != sum(sc[d] for d in DIMS):
            E(w, "tier_score=%d 不等于 5 维之和 %d" % (ts, sum(sc[d] for d in DIMS)))
        tier = t.get("tier")
        if tier not in TIERS:
            E(w, "tier 必须是 T0–T4")
        elif is_int(ts) and 0 <= ts <= 10:
            base = tier_for(ts)
            if TIERS.index(tier) < TIERS.index(base):
                if is_str(t.get("tier_note")):
                    W(w, "档位 %s 低于分数线 %s（tier_score=%d），依据：%s" % (tier, base, ts, t["tier_note"]))
                else:
                    E(w, "档位 %s 低于分数线 %s（tier_score=%d），必须在 tier_note 写依据" % (tier, base, ts))

    if long_imported:
        W("tasks", "%d 个任务 est_min 超过 %d（导入自 %s，保留原计划的粒度，/hq 派发时再拆）：%s" % (
            len(long_imported), LONG_TASK_MIN, doc.get("imported_from"), "、".join(long_imported[:8]) + ("…" if len(long_imported) > 8 else "")))

    # dependencies
    for tid, t in tasks.items():
        for d in t.get("depends_on") or []:
            if not isinstance(d, str):
                continue
            if d == tid:
                E("task %s" % tid, "依赖了自己"); continue
            if d not in tasks:
                E("task %s" % tid, "依赖的任务 %s 不存在" % d); continue
            a, b = rel_order.get(t.get("release")), rel_order.get(tasks[d].get("release"))
            if a is not None and b is not None and b > a:
                E("task %s" % tid, "依赖了更晚版本的任务 %s" % d)
    deps = {tid: [d for d in (t.get("depends_on") or []) if d in tasks and d != tid] for tid, t in tasks.items()}
    color, cycle = {}, []

    def visit(n, path):
        color[n] = 1
        for m in deps[n]:
            if color.get(m) == 1:  # m is on the current DFS path
                cycle.append(path[path.index(m):] + [m]); continue
            if not color.get(m):
                visit(m, path + [m])
        color[n] = 2

    for n in tasks:
        if not color.get(n):
            visit(n, [n])
    for c in cycle[:3]:
        E("depends_on", "依赖有环：%s" % " -> ".join(c))

    # ancestors for overlap check
    anc = {}

    def ancestors(n, stack=()):
        if n in anc:
            return anc[n]
        if n in stack:
            return set()
        s = set()
        for m in deps[n]:
            s.add(m)
            s |= ancestors(m, stack + (n,))
        anc[n] = s
        return s

    live = [tid for tid, t in tasks.items() if t.get("status") != "dropped"]
    held = [tid for tid in live if tasks[tid].get("status") == "hold"]
    active = [tid for tid in live if tasks[tid].get("status") != "hold"]  # hold tasks are not scheduled
    for tid in active:
        for d in deps[tid]:
            if d in held:
                E("task %s" % tid, "依赖了 hold 的任务 %s，会一直等下去；先确认 %s，或把它也改成 hold、或去掉依赖" % (d, d))
    for tid in live:  # a cancelled dependency never finishes; done tasks no longer wait for anything
        if tasks[tid].get("status") == "done":
            continue
        for d in deps[tid]:
            if tasks[d].get("status") == "dropped":
                E("task %s" % tid, "依赖了已取消（dropped）的任务 %s：改依赖、把 %s 恢复成 todo，或把本任务也取消" % (d, d))
    # parallel tasks (same release, neither depends on the other) whose owns can cover the same file;
    # a finished task no longer runs next to anything
    pos = {tid: i for i, tid in enumerate(active)}
    by_release = {}
    for tid in active:
        rel = tasks[tid].get("release")
        owns = tasks[tid].get("owns")
        if isinstance(rel, str) and isinstance(owns, list) and tasks[tid].get("status") != "done":
            by_release.setdefault(rel, []).extend((tid, o) for o in owns if is_str(o))
    clash = {}
    for entries in by_release.values():
        for x, ox, y, oy in overlapping_owns(entries):
            if x == y or x in ancestors(y) or y in ancestors(x):
                continue
            clash.setdefault((pos[x], pos[y]), []).append((ox, oy))
    for (i, j), pairs in sorted(clash.items()):
        same = sorted({a for a, b in pairs if a == b})
        diff = ["%s ↔ %s" % ab for ab in pairs if ab[0] != ab[1]]
        where = "task %s/%s" % (active[i], active[j])
        if diff:
            W(where, "同一版本、没有依赖关系，负责的范围重叠（%s）；并行会冲突，加依赖或合并" % "、".join(same + diff))
        else:
            W(where, "同一版本、没有依赖关系，却负责相同的 %s；并行会冲突，加依赖或合并" % ", ".join(same))

    # requirement source: the requirements doc says which requirements are P0; the backlog cannot lower that
    prefixes = sorted({r.split("-")[0] for r in reqs} | {"F", "NFR"})  # the backlog's own prefixes plus hq's
    src = prd_index(prd_text, prefixes) if prd_text is not None else {}
    based = doc["based_on"].get("prd")
    if prd_text is None:
        prd_check = {"checked": False, "note": "没有给 --prd，P0 只按清单自己的需求索引检查" + (
            "；清单 based_on 写的需求文档是 %s，带上 --prd 再跑一次" % based if is_str(based) else "")}
    elif not src:
        prd_check = {"checked": False, "note": "需求文档里没有识别出需求编号"}
        W("prd", "需求文档里没有识别出任何需求编号（认的前缀：%s），P0 是否都进了清单未核对" % "/".join(prefixes))
    else:
        unknown = sorted(x for x in src if src[x] is None)
        prd_check = {"checked": True, "ids": len(src), "p0": sum(1 for v in src.values() if v == "P0"),
                     "unknown_priority": len(unknown),
                     "note": "需求文档里 %d 条编号，其中 P0 %d 条，%d 条优先级未识别" % (
                         len(src), sum(1 for v in src.values() if v == "P0"), len(unknown))}
        missing = sorted(set(src) - set(reqs))
        for x in missing:
            if src[x] == "P0":
                E("requirement %s" % x, "需求文档里是 P0，清单的需求索引里没有：补进 requirements 并安排任务；"
                  "已有实现的写 implemented（证据）；确实不做或改期的先改需求文档（降优先级，或把它标成“已废弃”）")
        known = ["%s（%s）" % (x, src[x]) for x in missing if src[x] in ("P1", "P2")]
        blind = [x for x in missing if src[x] is None]
        if known or blind:
            W("prd", "需求文档里有、清单里没有的编号：" + "；".join(
                ([", ".join(known)] if known else []) + (["优先级未识别（是否 P0 未核对）：" + ", ".join(blind)] if blind else [])))

    def effective(qid):
        """(priority to check against, note) — the stricter of the backlog's and the requirements doc's."""
        mine, theirs = reqs[qid].get("priority"), src.get(qid)
        if mine in PRIO and theirs and theirs < mine:
            return theirs, "（需求文档里是 %s，清单写成 %s）" % (theirs, mine)
        return mine, ""

    # coverage
    done_reqs = [qid for qid, q in reqs.items() if evidence_ok(q.get("implemented"))]
    for qid, q in reqs.items():
        pr, lowered = effective(qid)
        if lowered:
            W("requirement %s" % qid, "优先级和需求文档不一致（需求文档 %s，清单 %s），按 %s 检查；确实要降级先改需求文档" % (
                pr, q.get("priority"), pr))
        if qid in done_reqs:  # already implemented, evidence given: no task has to cover it
            continue
        rel = q.get("release")
        if "release" in q and rel is None and pr == "P0":
            E("requirement %s" % qid, "P0 需求必须安排版本%s；已有实现的写 implemented（证据）" % lowered)
        if rel not in rel_order:  # unscheduled (null) or already reported as invalid
            continue
        cover = [tid for tid in active if qid in (tasks[tid].get("requirements") or [])
                 and rel_order.get(tasks[tid].get("release"), 1 << 30) <= rel_order[rel]]
        if not cover:
            on_hold = [tid for tid in held if qid in (tasks[tid].get("requirements") or [])]
            note = ("（hold 的任务不算：%s）" % "、".join(on_hold) if on_hold else "") + lowered
            if pr == "P0":
                E("requirement %s" % qid, "P0 需求在 %s 及以前没有任务覆盖%s；已有实现的写 implemented（证据）" % (rel, note))
            elif pr == "P1":
                W("requirement %s" % qid, "P1 需求在 %s 及以前没有任务覆盖%s" % (rel, note))

    # earliest finish and critical path from project start (unlimited workers): a task starts when its
    # dependencies are finished and its ready_after milestone is reached; hold and dropped tasks are left out
    finish, why, begin = {}, {}, {}
    active_set = set(active)
    if not cycle:
        def ef(n):
            if n in finish:
                return finish[n]
            t = tasks[n]
            start, prev = 0, None
            for d in deps[n]:
                if d in active_set and ef(d) > start:
                    start, prev = finish[d], d
            m = miles.get(t.get("ready_after")) if isinstance(t.get("ready_after"), str) else None
            at = m.get("at_min") if m else None
            if isinstance(at, (int, float)) and not isinstance(at, bool) and at > start:
                start, prev = at, "@" + t["ready_after"]
            est = t.get("est_min")
            est = est if isinstance(est, (int, float)) and not isinstance(est, bool) and est > 0 else 0
            finish[n], why[n], begin[n] = start + est, prev, start
            return finish[n]
        for n in active:
            ef(n)

    def path_to(n):
        p = []
        while n is not None:
            if n.startswith("@"):
                p.append(n[1:]); break
            p.append(n)
            n = why.get(n)
        return p[::-1]

    crit, on_crit = [], set()
    if finish:
        crit = path_to(max(active, key=lambda n: finish[n]))  # one example path
        # every task without slack: walk back from the last finishers through ALL predecessors that finish exactly
        # when the task starts, so a tie does not hide a task depending on the order of depends_on
        top = max(finish.values())
        stack = [n for n in active if abs(finish[n] - top) < EPS]
        while stack:
            n = stack.pop()
            if n not in on_crit:
                on_crit.add(n)
                stack.extend(d for d in deps[n] if d in active_set and abs(finish[d] - begin[n]) < EPS)
    human = [tid for tid in active if tasks[tid].get("needs_human")]
    by_rel = {}
    for tid in live:
        r = tasks[tid].get("release")
        e = by_rel.setdefault(r, {"tasks": 0, "est_min": 0, "tiers": {}, "hold": 0, "finish_min": 0})
        if tid in held:
            e["hold"] += 1
            continue
        e["finish_min"] = max(e["finish_min"], finish.get(tid, 0))
        e["tasks"] += 1
        if isinstance(tasks[tid].get("est_min"), (int, float)):
            e["est_min"] += tasks[tid]["est_min"]
        tr = tasks[tid].get("tier")
        e["tiers"][tr] = e["tiers"].get(tr, 0) + 1
    summary = {"releases": len(rel_order), "requirements": len(reqs), "tasks": len(tasks),
               "by_release": {r: by_rel[r] for r in sorted(by_rel, key=lambda r: rel_order.get(r, 1 << 30))},
               "milestones": len(miles),
               "critical_path_min": max(finish.values()) if finish else None,
               "critical_path": crit,
               "critical_tasks": [tid for tid in active if tid in on_crit],
               "hold": [{"id": tid, "release": tasks[tid].get("release"), "reason": tasks[tid].get("hold_reason")} for tid in held],
               "needs_human": {"tasks": len(human), "ids": human, "on_critical_path": [x for x in human if x in on_crit]},
               "implemented": [{"id": qid, "priority": reqs[qid].get("priority"), "evidence": reqs[qid]["implemented"]} for qid in done_reqs],
               "prd_check": prd_check}
    return errs, warns, summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check a /hq-plan backlog.json (read-only)")
    ap.add_argument("backlog")
    ap.add_argument("--prd", metavar="FILE", help="requirements doc: its P0 ids must be in the backlog with tasks or "
                    "implemented evidence (error); other ids missing from the backlog are warnings")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    a = ap.parse_args(argv)
    try:
        with open(a.backlog, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        print("错误: 读不了 %s: %s" % (a.backlog, e), file=sys.stderr)
        return 2
    prd = None
    if a.prd:
        try:
            with open(a.prd, encoding="utf-8", errors="replace") as fh:
                prd = fh.read()
        except OSError as e:
            print("错误: 读不了 %s: %s" % (a.prd, e), file=sys.stderr)
            return 2
    errs, warns, summary = check(doc, prd)
    if a.format == "json":
        print(json.dumps({"errors": errs, "warnings": warns, "summary": summary}, ensure_ascii=False, indent=2))
    else:
        print("# backlog 检查：%s" % a.backlog)
        if summary:
            print("\n版本 %d 个，需求 %d 条，任务 %d 个" % (summary["releases"], summary["requirements"], summary["tasks"]))
            for r, e in summary["by_release"].items():
                tiers = " ".join("%s×%d" % (k, v) for k, v in sorted(e["tiers"].items(), key=lambda kv: str(kv[0])))
                print("- %s：%d 个任务，预计 %s 分钟，最早 %s 分钟完成，档位 %s%s" % (
                    r, e["tasks"], e["est_min"], e["finish_min"], tiers, "；hold %d 个" % e["hold"] if e["hold"] else ""))
            pc = summary["prd_check"]
            print("需求来源：%s（%s）" % ("已对照需求文档" if pc["checked"] else "未核对", pc["note"]))
            if summary["critical_path"]:
                print("\n关键路径（含外部里程碑，不含 hold）：%s 分钟：%s" % (summary["critical_path_min"], " -> ".join(summary["critical_path"])))
                tied = [x for x in summary["critical_tasks"] if x not in summary["critical_path"]]
                if tied:
                    print("并列在关键路径上的还有：%s" % "、".join(tied))
            nh = summary["needs_human"]
            if nh["tasks"]:
                print("需要人或外部条件的任务 %d 个（%s）；在关键路径上的：%s" % (
                    nh["tasks"], "、".join(nh["ids"]), "、".join(nh["on_critical_path"]) or "无"))
            if summary["hold"]:
                print("\n## 暂缓（hold，%d）" % len(summary["hold"]))
                for h in summary["hold"]:
                    print("- %s（%s）：%s" % (h["id"], h["release"], h["reason"]))
            if summary["implemented"]:
                print("\n## 已有实现（不要求任务覆盖，%d）" % len(summary["implemented"]))
                for x in summary["implemented"]:
                    print("- %s（%s）：%s" % (x["id"], x["priority"], x["evidence"]))
        print("\n## 错误（%d）" % len(errs))
        print("\n".join("- " + x for x in errs) or "- 无")
        print("\n## 警告（%d）" % len(warns))
        print("\n".join("- " + x for x in warns) or "- 无")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
