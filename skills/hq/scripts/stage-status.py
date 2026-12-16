#!/usr/bin/env python3
"""Report the state of every stage artifact in a project.

  stage-status.py [--docs <docs_root>] [--format md|json] [--require-ok <stage,...|all>]
  stage-status.py --discover [--root <repo>]                 suggest hq-artifacts.json from existing files
  stage-status.py --docs <docs_root> --record-audit <stage> --report <file> --blockers N [--majors N]
  stage-status.py --docs <docs_root> --record-source <stage>   remember the fingerprint of a stage's "source"
  stage-status.py --docs <docs_root> --record-inputs <stage>   remember the fingerprints of a stage's upstream
  stage-status.py --docs <docs_root> --record-review <stage> --report <file> --blockers N
                                                             evidence that an ok stage may be skipped
  stage-status.py --docs <docs_root> --approve-skip <stage> --reason <text> --by <who>
                                                             an explicitly approved exception instead of a review
  stage-status.py --docs <docs_root> --record-release <release> --candidate <commit|artifact> --deployed <version>
                  --env <environment> --smoke <result> --observation <result>     release receipt
  stage-status.py --docs <docs_root> --trace [--format md|json]       requirement → pages and flows → modules → tasks
  stage-status.py --docs <docs_root> --record-smoke <release> --candidate <commit|artifact> --env <environment>
                  --scope <a,b> --entry <the project's own smoke entry> --result passed|failed --rollback <record>
  stage-status.py --docs <docs_root> --smoke-check <release> --candidate <…> --env <…> --scope <a,b>
                                                             reuse a passed smoke, or say what to run again

For each stage (research, prd, design, arch, plan) it lists the artifacts, their version, whether they are
stale and what the stage's checker finds (error and warning text included). /hq-blueprint uses it to decide
which stages to run.

Stale: once a stage has recorded its inputs (--record-inputs, run after the stage is aligned with its upstream),
any change to the content of an upstream stage makes it stale, whatever the version numbers say. Without a
record, a based_on entry whose version differs from the upstream's current version makes it stale, and so does
an upstream that based_on cannot be compared with (a commit sha, free text, nothing at all): that cannot be
judged, so it is not reported as up to date. Upstream stages: research for prd; prd for design, arch and plan;
plus every other stage a based_on entry names.

Projects that already have their own documents (another tool's layout, another format) describe them in
<docs_root>/hq-artifacts.json (schema hq-artifacts/1, see skills/hq/references/stages/common.md section 10).
A stage marked "foreign" is not checked by format; it is ok once a content audit was recorded with
--record-audit, found no blockers, and the files have not changed since (sha256 fingerprint).

Stage state: ok | missing | partial | needs_work (checker errors or audit blockers) | unaudited (foreign,
not audited or changed since the audit) | stale.
A foreign stage that is not frozen also needs work while the audit recorded majors (they are fixed in place,
then re-audited); for a frozen one, majors are only proposals.

Skipping (wave 1 S6): an ok stage is skippable only with evidence for its current content and inputs: a review or
walkthrough recorded with --record-review (no blockers, report file present) or an exception approved with
--approve-skip, taken when the stage's own fingerprint and its upstream fingerprints were what they are now (a
foreign stage's current audit counts too). "recheck" lists the ok stages whose evidence is missing or out of date:
only those are re-reviewed. "next_command" uses the plan's real first release that still has work, not R1.
Releases: a release whose tasks are all done is "pending_release" (待发布) until a receipt recorded with
--record-release (<docs_root>/launch/releases.json: candidate checked, version deployed, environment, smoke and
observation results) makes it "released"; nothing is reported as live without one.
Trace (wave 2 C1, --trace): one row per requirement of the requirements doc with its pages and flows (prototype
manifest, the screens table's 关联需求 column), its modules (architecture.md: a module's 关联需求 field and the
需求映射 table) and its tasks with their status (backlog.json; dropped tasks do not count; a requirement with
implemented evidence needs no task). Errors: a P0 row with an empty column (non-functional requirements, NFR-, need
no page); a downstream document naming a requirement id the requirements doc does not have. Warnings: a page or
module no task mentions (by id, page file, or by covering one of its requirements); a downstream reference to a
requirement marked 已废弃. A column whose stage has no artifacts is not checked and says so; a foreign
requirements doc (or design or architecture) is matched by id only and the trace says 未完全核对 (verified: partial).
Smoke reuse (wave 2 C1): --record-smoke keeps a release-closing smoke result with the project's own entry
(command or document, any form) and rollback record; --smoke-check reuses passed results for the same candidate
(commit or artifact), environment and scope (a narrower scope is covered), and lists what has to run again when
one of them changed. Nothing here deploys.
Exit codes: 0 done, 1 a stage named in --require-ok is not ok, a --trace error, or --smoke-check says run it
again, 2 bad arguments.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ORDER = ["research", "prd", "design", "arch", "plan"]
MAP_FILE = "hq-artifacts.json"
MAP_SCHEMA = "hq-artifacts/1"
# (stage, key, path under docs_root, names other artifacts use for it in based_on)
ARTIFACTS = [
    ("research", "competitors", "research/competitors.md", ["competitors", "research"]),
    ("prd", "prd", "product/prd.md", ["prd", "prd-hq"]),
    ("design", "design-system", "design/design-system.md", ["design-system", "design"]),
    ("design", "screens", "design/screens.md", ["screens"]),
    ("design", "prototype", "design/prototype/manifest.js", ["prototype"]),
    ("arch", "architecture", "tech/architecture.md", ["architecture", "arch"]),
    ("arch", "detailed-design", "tech/detailed-design.md", ["detailed-design", "detailed"]),
    ("plan", "roadmap", "plan/roadmap.md", ["roadmap"]),
    ("plan", "backlog", "plan/backlog.json", ["backlog", "plan"]),
]
ALT_PATHS = {"prd": ["product/prd-hq.md"]}  # /hq-prd writes here when product/prd.md is someone else's file
NAME_STAGE = dict([(n, s) for s, _, _, ns in ARTIFACTS for n in ns] + [(s, s) for s in
                  ("research", "prd", "design", "arch", "plan")])
# upstream stages every artifact of a stage depends on, named in based_on or not
DEFAULT_UPSTREAM = {"prd": ["research"], "design": ["prd"], "arch": ["prd"], "plan": ["prd"]}
# design system, screens and roadmap have no checker of their own: sections that may stay empty
OPTIONAL_SECTION_RE = re.compile(r"假设|待确认|待决定|变更记录|附录|参考")
FILLER_RE = re.compile(r"^(略|…+|\.{3,}|待定|待补|待写|tbd|todo|-+|—+)$", re.I)
SKIP_DIRS = {".git", "node_modules", "vendor", "dist", "build", "target", ".venv", "venv", "__pycache__",
             ".hq", ".claude", ".agents", ".next", ".turbo", "coverage"}
DOC_ROOTS = ["docs", "doc", "documentation", ".opc", "specs", "spec"]  # checked in this order
# directories that exist to hold a set of files: the directory is the artifact, so files added later are noticed
COLLECTION_DIR_RE = re.compile(r"(^|/)(adrs?|contracts?|api[-_]?specs?|prototype|原型|mockups?|wireframes?)$", re.I)
FROZEN_RE = re.compile(r"已冻结|冻结版|\bfrozen\b|status:\s*approved|\|\s*状态\s*\|\s*(已批准|已确认)|v\d[\d.]*\s*(已确认|已批准|已签字)", re.I)
# discovery heuristics: (stage, regex on the repo-relative path)
DISCOVER = [
    ("research", re.compile(r"(competitor|竞品|market[-_ ]?research|调研)[^/]*\.md$", re.I)),
    ("prd", re.compile(r"(^|/)(prd|需求|requirements?|product[-_ ]?spec)[^/]*\.md$", re.I)),
    ("design", re.compile(r"(^|/)(prototype|原型|mockups?|wireframes?)/[^/]+\.html$|(design[-_ ]?system|设计规范|screens)[^/]*\.md$", re.I)),
    ("arch", re.compile(r"(^|/)(architecture|架构|detailed[-_ ]?design|技术设计|tech[-_ ]?design)[^/]*\.md$|(^|/)tech/[^/]*design[^/]*\.md$|(^|/)adrs?/[^/]+\.md$|(^|/)(contracts?|api[-_]?specs?)/[^/]+\.(ya?ml|json|sql|md|proto|graphql)$", re.I)),
    ("plan", re.compile(r"(^|/)(roadmap|backlog|plan|计划)[^/]*\.(md|json|ya?ml)$|\.dag\.ya?ml$|(^|/)plan/[^/]+\.(md|json|ya?ml)$", re.I)),
]


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read(p):
    with open(p, encoding="utf-8", errors="replace") as fh:
        return fh.read().replace("\r\n", "\n")


def frontmatter(text):
    meta = {}
    if not text.startswith("---\n"):
        return meta
    end = text.find("\n---", 4)
    for line in text[4:end if end > 0 else 0].splitlines():
        line = line.split("#", 1)[0].rstrip()
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta


def based_on_tokens(meta_value):
    """'[prd@3, competitors@1]' -> [('prd', '3'), ('competitors', '1')]"""
    return [(m.group(1).strip(), m.group(2).strip()) for m in re.finditer(r"([\w.-]+)@([\w.-]+)", meta_value or "")]


def repo_root(start):
    d = os.path.abspath(start)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return os.path.dirname(os.path.abspath(start))
        d = parent


def walk_files(path):
    if os.path.isfile(path):
        return [path]
    out = []
    for dp, dns, fns in os.walk(path):
        dns[:] = sorted(x for x in dns if x not in SKIP_DIRS)
        out += [os.path.join(dp, f) for f in sorted(fns)]
    return out


def fingerprint(root, paths, exclude=()):
    """sha256 over the content of every file under the given repo-relative paths (first 16 hex chars).
    The artifact map itself and the files in exclude (absolute paths of files hq writes) are left out, so
    recording an audit or writing back task status does not change the fingerprint."""
    skip = {os.path.realpath(x) for x in exclude}
    h = hashlib.sha256()
    for p in sorted(paths):
        full = os.path.join(root, p)
        if not os.path.exists(full):
            h.update(("missing:" + p).encode())
            continue
        for f in walk_files(full):
            if os.path.basename(f) == MAP_FILE or os.path.realpath(f) in skip:
                continue
            h.update(os.path.relpath(f, root).encode() + b"\0")
            with open(f, "rb") as fh:
                h.update(fh.read())
    return h.hexdigest()[:16]


def load_map(docs):
    p = os.path.join(docs, MAP_FILE)
    if not os.path.isfile(p):
        return None
    m = json.loads(read(p))
    if m.get("schema") != MAP_SCHEMA or not isinstance(m.get("stages"), dict):
        raise ValueError("%s: schema 必须是 %s，且有 stages 对象" % (p, MAP_SCHEMA))
    return m


def collect(docs, amap=None):
    arts = {}
    overrides = {}
    for stage, conf in ((amap or {}).get("stages") or {}).items():
        if conf.get("format", "hq") == "hq" and isinstance(conf.get("paths"), dict):
            overrides.update(conf["paths"])  # key -> path under docs_root
    for stage, key, rel, names in ARTIFACTS:
        rel = overrides.get(key, rel)
        path = os.path.join(docs, rel)
        if not os.path.exists(path):
            for alt in ALT_PATHS.get(key, []):
                if os.path.exists(os.path.join(docs, alt)):
                    path, rel = os.path.join(docs, alt), alt
                    break
        a = {"stage": stage, "key": key, "path": rel, "exists": os.path.exists(path), "abs": path,
             "names": names, "version": None, "status": None, "based_on": [], "format": "hq"}
        if a["exists"] and path.endswith(".md"):
            meta = frontmatter(read(path))
            a["version"] = int(meta["version"]) if str(meta.get("version", "")).isdigit() else None
            a["status"] = meta.get("status")
            a["based_on"] = based_on_tokens(meta.get("based_on", ""))
        elif a["exists"] and key == "backlog":
            try:
                doc = json.loads(read(path))
                for v in (doc.get("based_on") or {}).values():
                    m = re.match(r"^(.*?)@([\w.-]+)$", str(v))
                    if m:
                        name = os.path.splitext(os.path.basename(m.group(1)))[0]
                        a["based_on"].append((name, m.group(2)))
                a["status"] = doc.get("updated")
            except ValueError:
                pass
        arts[key] = a
    for stage, conf in ((amap or {}).get("stages") or {}).items():
        if conf.get("format", "hq") == "hq":
            for k in conf.get("skip") or []:  # e.g. an imported plan needs no roadmap.md
                if k in arts and arts[k]["stage"] == stage:
                    del arts[k]
    return arts


def artifact_files(a):
    """What an artifact's content is: the file, or for the prototype its whole directory."""
    return os.path.dirname(a["abs"]) if a["key"] == "prototype" and a["format"] == "hq" else a["abs"]


def resolve_report(report, root):
    """The audit report as an existing, non-empty file: absolute, or relative to the repository root or the
    current directory. None when there is no such file."""
    if not isinstance(report, str) or not report.strip():
        return None
    cands = [report] if os.path.isabs(report) else [os.path.join(root, report), os.path.abspath(report)]
    for c in cands:
        if os.path.isfile(c) and read(c).strip():
            return c
    return None


def apply_foreign(arts, amap, root):
    """Replace the hq artifacts of every stage marked foreign with the mapped files."""
    for stage, conf in ((amap or {}).get("stages") or {}).items():
        if conf.get("format") != "foreign" or stage not in ORDER:
            continue
        for k in [k for k, a in arts.items() if a["stage"] == stage]:
            del arts[k]
        paths = conf.get("paths") if isinstance(conf.get("paths"), list) else []
        audit = conf.get("audit") if isinstance(conf.get("audit"), dict) else None
        fp = fingerprint(root, paths)
        report_ok = bool(audit) and resolve_report(audit.get("report"), root) is not None
        for p in paths or ["(未指定路径)"]:
            full = os.path.join(root, p)
            arts["%s:%s" % (stage, p)] = {
                "stage": stage, "key": "%s:%s" % (stage, p), "path": p, "abs": full, "exists": bool(paths) and os.path.exists(full),
                "names": [], "version": None, "status": "frozen" if conf.get("frozen") else None, "based_on": [],
                "format": "foreign", "frozen": bool(conf.get("frozen")), "audit": audit, "fingerprint": fp,
                "audit_current": bool(audit) and audit.get("fingerprint") == fp and report_ok,
                "audit_report_missing": bool(audit) and not report_ok,
            }


def source_fingerprint(arts, stage, src, root):
    """Fingerprint of a stage's source, leaving out the stage's own artifacts: a plan imported from docs/plan/
    writes backlog.json there, and writing back task status is not a change of the source."""
    own = [artifact_files(a) for a in arts.values() if a["stage"] == stage and a["format"] == "hq" and a["exists"]]
    return fingerprint(root, src, exclude=[f for o in own for f in walk_files(o)])


def source_staleness(arts, amap, root):
    """hq-format stages converted from another file (e.g. a plan imported by /hq-plan) go stale when it changes."""
    for stage, conf in ((amap or {}).get("stages") or {}).items():
        src = conf.get("source")
        if conf.get("format", "hq") != "hq" or not src:
            continue
        src = src if isinstance(src, list) else [src]
        if source_fingerprint(arts, stage, src, root) != conf.get("source_fingerprint"):
            for a in arts.values():
                if a["stage"] == stage and a["exists"]:
                    a["stale"].append("来源 %s 在转换后改过" % "、".join(src))


def stage_live(arts, stage):
    return any(a["exists"] for a in arts.values() if a["stage"] == stage)


def upstream_stages(arts, stage):
    """The default upstream of the stage plus every other stage its artifacts' based_on names."""
    ups = set(DEFAULT_UPSTREAM.get(stage, []))
    for a in arts.values():
        if a["stage"] == stage:
            ups.update(NAME_STAGE[n] for n, _ in a["based_on"] if NAME_STAGE.get(n, stage) != stage)
    return [s for s in ORDER if s in ups]


def stage_fingerprint(arts, stage, root):
    """Fingerprint of the content of a stage's existing artifacts (hq or foreign); None when it has none."""
    files = sorted(artifact_files(a) for a in arts.values() if a["stage"] == stage and a["exists"])
    return fingerprint(root, files) if files else None


def staleness(arts, amap=None, root="."):
    by_name = {}
    for a in arts.values():
        for n in a["names"]:
            by_name[n] = a
    confs = (amap or {}).get("stages") or {}
    for a in arts.values():
        a["stale"] = []
    for s in ORDER:
        mine = [a for a in arts.values() if a["stage"] == s and a["exists"] and a["format"] == "hq"]
        if not mine:
            continue
        rec = (confs.get(s) or {}).get("inputs")
        rec = rec if isinstance(rec, dict) and isinstance(rec.get("fingerprints"), dict) else None
        recorded = rec["fingerprints"] if rec else {}
        covered = set()
        for a in mine:
            for name, ver in a["based_on"]:
                up = by_name.get(name)
                if not up or not up["exists"]:
                    continue
                if up["version"] is not None and ver.isdigit():
                    covered.add(up["stage"])
                    if up["version"] != int(ver):  # moved on, or rolled back
                        a["stale"].append("%s@%s → 现在是 %s@%d" % (name, ver, up["key"], up["version"]))
                elif up["stage"] != s and up["stage"] not in recorded:
                    covered.add(up["stage"])
                    a["stale"].append("based_on 的 %s@%s 无法和上游比较（%s），无法判断是否过期：对齐上游后运行 "
                                      "stage-status.py --record-inputs %s" % (
                                          name, ver, "上游没有版本号" if up["version"] is None else "写的不是版本号", s))
        live = [u for u in upstream_stages(arts, s) if stage_live(arts, u)]
        if rec:
            for u in [x for x in ORDER if x in set(live) | set(recorded)]:
                now = stage_fingerprint(arts, u, root)
                if recorded.get(u) == now:
                    continue
                msg = ("上游 %s 在 %s 记录之后改过（内容指纹变了）" % (u, rec.get("date")) if recorded.get(u) and now else
                       "上游 %s 是 %s 记录之后才有的" % (u, rec.get("date")) if now else
                       "上游 %s 在 %s 记录之后没了" % (u, rec.get("date")))
                for a in mine:
                    a["stale"].append(msg + "：对齐后运行 stage-status.py --record-inputs %s" % s)
        else:
            for u in live:
                if u not in covered:
                    for a in mine:
                        a["stale"].append("based_on 没有能和上游 %s 比较的版本号（没写、写的是提交号或自由文本），也没记录过上游"
                                          "指纹，无法判断是否过期：对齐上游后运行 stage-status.py --record-inputs %s" % (u, s))


def record_inputs(docs, stage):
    """Remember the content fingerprint of every upstream stage of a stage that has just been aligned with them."""
    p = os.path.join(docs, MAP_FILE)
    amap = load_map(docs) or {"schema": MAP_SCHEMA, "stages": {}}
    conf = amap["stages"].setdefault(stage, {})
    if conf.get("format", "hq") != "hq":
        raise ValueError("阶段 %s 是外来格式，用 --record-audit 记接管评审" % stage)
    root = repo_root(docs)
    arts = collect(docs, amap)
    apply_foreign(arts, amap, root)
    if not stage_live(arts, stage):
        raise ValueError("阶段 %s 还没有产物" % stage)
    fps = {u: stage_fingerprint(arts, u, root) for u in upstream_stages(arts, stage) if stage_live(arts, u)}
    conf["inputs"] = {"date": date.today().isoformat(), "fingerprints": fps}
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(amap, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return {"stage": stage, "inputs": conf["inputs"]}


def meaningful(block, dc):
    """True when a part of a document says something: not only headings, comments, empty tables or “略”."""
    lines = dc.COMMENT_RE.sub("", block).splitlines()
    sep = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$")
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith("#") or sep.match(s) or re.match(r"^(`{3,}|~{3,})\w*$", s):
            continue
        if s.startswith("|"):
            if i + 1 < len(lines) and sep.match(lines[i + 1].strip()):
                continue  # table header
            if not [c for c in s.strip("|").split("|") if c.strip()]:
                continue
        if FILLER_RE.match(re.sub(r"^[-*+]\s*", "", s)):
            continue
        return True
    return False


def check_plain(text, dc):
    """Design system, screens and roadmap: a body, no template placeholders, no empty sections."""
    errs, warns = [], []
    E = lambda w, m: errs.append("%s: %s" % (w, m))  # noqa: E731
    meta, body, has_fm = dc.split_frontmatter(text)
    if not has_fm or not meta.get("hq_stage"):
        warns.append("元数据: 缺开头的元数据块（hq_stage、version、based_on），版本和过期判断都靠它")
    body = dc.COMMENT_RE.sub("", body)
    if not meaningful(body, dc):
        E("正文", "没有正文（只有标题、注释或空白），不算完成")
        return errs, warns
    hs = dc.headings(body)
    dc.placeholder_errors(body, hs, E)
    lv2 = [(t, st) for lv, t, st, _ in hs if lv == 2]
    for i, (title, st) in enumerate(lv2):
        end = lv2[i + 1][1] if i + 1 < len(lv2) else len(body)
        if not OPTIONAL_SECTION_RE.search(title) and not meaningful(body[st:end].split("\n", 1)[-1], dc):
            E(title, "这一节是空的：写上内容，或写明不需要的原因")
    return errs, warns


def run_checks(arts):
    dc, bc, pc = load("doc-check"), load("backlog-check"), load("prototype-check")
    prd = arts.get("prd")
    prd_text = read(prd["abs"]) if prd and prd["exists"] else None
    for a in arts.values():
        a["errors"], a["warnings"] = None, None
        a["error_list"], a["warning_list"] = [], []
        if not a["exists"] or a["format"] != "hq":
            continue
        try:
            if a["key"] in ("prd", "competitors"):
                e, w, _ = (dc.check_prd if a["key"] == "prd" else dc.check_research)(read(a["abs"]))
            elif a["key"] == "architecture":
                det = arts.get("detailed-design")
                e, w, _ = dc.check_arch(read(a["abs"]), a["abs"], read(det["abs"]) if det and det["exists"] else None, prd_text)
            elif a["key"] == "prototype":
                _, e, w, _ = pc.check(os.path.dirname(a["abs"]), prd_text)
            elif a["key"] == "backlog":
                e, w, _ = bc.check(json.loads(read(a["abs"])), prd_text)
            elif a["key"] in ("design-system", "screens", "roadmap"):
                e, w = check_plain(read(a["abs"]), dc)
            else:
                continue
            a["errors"], a["warnings"] = len(e), len(w)
            a["error_list"], a["warning_list"] = list(e), list(w)
        except Exception as ex:  # a broken artifact must not hide the rest of the report
            a["errors"], a["warnings"] = 1, 0
            a["check_failed"] = "%s: %s" % (type(ex).__name__, ex)
            a["error_list"] = ["检查失败：" + a["check_failed"]]


def stage_states(arts):
    out = []
    for s in ORDER:
        mine = [a for a in arts.values() if a["stage"] == s]
        have = [a for a in mine if a["exists"]]
        foreign = bool(mine) and mine[0]["format"] == "foreign"
        audit = mine[0].get("audit") if foreign else None
        if not have:
            state = "missing"
        elif len(have) < len(mine):
            state = "partial"
        elif foreign and audit and mine[0]["audit_current"] and (
                int(audit.get("blockers") or 0) > 0
                or (not mine[0]["frozen"] and int(audit.get("majors") or 0) > 0)):
            # frozen: majors are only proposals; not frozen: majors must be fixed in place and re-audited
            state = "needs_work"
        elif foreign and not (audit and mine[0]["audit_current"]):
            state = "unaudited"
        elif any(a["errors"] for a in mine):
            state = "needs_work"
        elif any(a["stale"] for a in mine):
            state = "stale"
        else:
            state = "ok"
        entry = {"stage": s, "state": state, "format": "foreign" if foreign else "hq", "artifacts": [
            {k: a[k] for k in ("key", "path", "exists", "version", "status", "stale", "errors", "warnings",
                               "error_list", "warning_list")}
            | ({"check_failed": a["check_failed"]} if "check_failed" in a else {}) for a in mine]}
        if foreign:
            entry.update(frozen=mine[0]["frozen"], audit=audit, fingerprint=mine[0]["fingerprint"],
                         audit_current=mine[0]["audit_current"], audit_report_missing=mine[0]["audit_report_missing"])
        out.append(entry)
    return out


def discover(root):
    """Suggest an hq-artifacts.json for a repository that already has documents."""
    hits = {s: [] for s in ORDER}
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(x for x in dns if x not in SKIP_DIRS or x == ".opc")
        rel_dir = os.path.relpath(dp, root)
        if re.search(r"(^|/)reviews?(/|$)", rel_dir):
            continue
        for f in sorted(fns):
            rel = os.path.normpath(os.path.join(rel_dir, f))
            for stage, rx in DISCOVER:
                if rx.search(rel):
                    hits[stage].append(rel)
                    break
    docs_root = next((d for d in DOC_ROOTS if os.path.isdir(os.path.join(root, d))), "docs")
    stages = {}
    for s, files in hits.items():
        if not files:
            continue
        # the format is the main documents' format: ADRs, contracts and prototype pages in a collection
        # directory never carry hq metadata, so they say nothing about it
        main_md = [f for f in files if f.endswith(".md") and not COLLECTION_DIR_RE.search(os.path.dirname(f))]
        hq = bool(main_md) and all(frontmatter(read(os.path.join(root, f))).get("hq_stage") for f in main_md)
        # several hits in one directory (ADRs, contracts, prototype pages) -> the directory itself
        per_dir = {}
        for f in files:
            per_dir.setdefault(os.path.dirname(f), []).append(f)
        paths = []
        for d, fs in per_dir.items():
            collapse = d not in ("", ".") and (len(fs) > 1 or bool(COLLECTION_DIR_RE.search(d)))
            paths += [d] if collapse else fs
        paths = sorted(set(paths))
        frozen = any(FROZEN_RE.search("\n".join(read(os.path.join(root, f)).splitlines()[:30]))
                     for f in files if f.endswith(".md"))
        stages[s] = {"format": "hq" if hq else "foreign", "paths": paths, "frozen": frozen}
        if hq:
            del stages[s]["paths"]  # hq-format stages use the default layout under docs_root
    return {"schema": MAP_SCHEMA, "docs_root": docs_root, "stages": stages}


def record_audit(docs, stage, report, blockers, majors):
    p = os.path.join(docs, MAP_FILE)
    amap = load_map(docs)
    if amap is None:
        raise ValueError("%s 不存在，先建对应表" % p)
    conf = amap["stages"].get(stage)
    if not conf or conf.get("format") != "foreign":
        raise ValueError("阶段 %s 在对应表里不是 foreign 格式" % stage)
    if blockers < 0 or majors < 0:
        raise ValueError("--blockers 和 --majors 不能是负数")
    root = repo_root(docs)
    found = resolve_report(report, root)
    if found is None:
        raise ValueError("评审报告 %s 不存在或是空的：先把接管评审写成文件，再记结果（相对路径按仓库根目录算）" % report)
    rel = os.path.relpath(found, root)
    report = found if rel.startswith("..") else rel
    conf["audit"] = {"date": date.today().isoformat(), "report": report, "blockers": blockers, "majors": majors,
                     "fingerprint": fingerprint(root, conf.get("paths") or [])}
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(amap, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return conf["audit"]


RELEASES_FILE = os.path.join("launch", "releases.json")
RECEIPT_KEYS = ("candidate", "deployed", "env", "smoke", "observation")
RELEASE_NAMES = {"in_progress": "开发中", "pending_release": "待发布", "released": "已发布（有回执）", "empty": "没有任务"}


def _stage_context(docs):
    amap = load_map(docs) or {"schema": MAP_SCHEMA, "stages": {}}
    root = repo_root(docs)
    arts = collect(docs, amap)
    apply_foreign(arts, amap, root)
    return amap, root, arts


def evidence_fingerprints(arts, stage, root):
    """(the stage's own content fingerprint, {upstream stage: fingerprint}) that skip evidence is bound to."""
    own = stage_fingerprint(arts, stage, root)
    ups = {u: stage_fingerprint(arts, u, root) for u in upstream_stages(arts, stage) if stage_live(arts, u)}
    return own, ups


def _write_map(docs, amap):
    with open(os.path.join(docs, MAP_FILE), "w", encoding="utf-8") as fh:
        json.dump(amap, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def record_review(docs, stage, report, blockers):
    """Remember a review (or walkthrough) of a stage, bound to its current content and inputs."""
    if blockers is None or blockers < 0:
        raise ValueError("--record-review 要 --blockers N（未解决的 blocker 数，≥ 0）")
    amap, root, arts = _stage_context(docs)
    if not stage_live(arts, stage):
        raise ValueError("阶段 %s 还没有产物" % stage)
    found = resolve_report(report, root)
    if found is None:
        raise ValueError("评审报告 %s 不存在或是空的：先把评审或走查记录写成文件，再记结果（相对路径按仓库根目录算）" % report)
    rel = os.path.relpath(found, root)
    own, ups = evidence_fingerprints(arts, stage, root)
    conf = amap["stages"].setdefault(stage, {})
    conf["review"] = {"date": date.today().isoformat(), "report": found if rel.startswith("..") else rel,
                      "blockers": blockers, "fingerprint": own, "inputs": ups}
    _write_map(docs, amap)
    return {"stage": stage, "review": conf["review"]}


def approve_skip(docs, stage, reason, by):
    """Remember an explicitly approved exception: skip the stage without a review, for its current content only."""
    if not (reason or "").strip() or not (by or "").strip():
        raise ValueError("--approve-skip 要 --reason <为什么可以不评审就跳过> 和 --by <谁批准的、哪天>")
    amap, root, arts = _stage_context(docs)
    if not stage_live(arts, stage):
        raise ValueError("阶段 %s 还没有产物" % stage)
    own, ups = evidence_fingerprints(arts, stage, root)
    conf = amap["stages"].setdefault(stage, {})
    conf["skip_exception"] = {"date": date.today().isoformat(), "reason": reason.strip(), "by": by.strip(),
                              "fingerprint": own, "inputs": ups}
    _write_map(docs, amap)
    return {"stage": stage, "skip_exception": conf["skip_exception"]}


def skip_evidence(stages, arts, amap, root):
    """Add skippable / skip_evidence to every stage entry; return the ok stages that need a recheck."""
    recheck = []
    for e in stages:
        s, conf = e["stage"], ((amap or {}).get("stages") or {}).get(e["stage"]) or {}
        ev = None
        if e["state"] == "ok":
            own, ups = evidence_fingerprints(arts, s, root)
            rv, ex = conf.get("review"), conf.get("skip_exception")
            if isinstance(rv, dict) and int(rv.get("blockers") or 0) == 0 and rv.get("fingerprint") == own \
                    and rv.get("inputs") == ups and resolve_report(rv.get("report"), root):
                ev = "review"
            elif isinstance(ex, dict) and ex.get("fingerprint") == own and ex.get("inputs") == ups:
                ev = "exception"
            elif e["format"] == "foreign" and e.get("audit_current"):
                ev = "audit"
            if ev is None:
                recheck.append(s)
        e["skippable"], e["skip_evidence"] = ev is not None, ev
    return recheck


def plan_releases(arts, docs):
    """(first release that still has work, [release status]) from the backlog; (None, []) without one."""
    bl = arts.get("backlog")
    if not bl or not bl["exists"]:
        return None, []
    try:
        doc = json.loads(read(bl["abs"]))
    except ValueError:
        return None, []
    receipts = {}
    rp = os.path.join(docs, RELEASES_FILE)
    if os.path.isfile(rp):
        try:
            receipts = (json.loads(read(rp)).get("releases") or {})
        except ValueError:
            receipts = {}
    smokes = load_smokes(docs)
    first, out = None, []
    tasks = [t for t in doc.get("tasks") or [] if isinstance(t, dict)]
    for r in doc.get("releases") or []:
        rid = r.get("id") if isinstance(r, dict) else None
        if not rid:
            continue
        mine = [t for t in tasks if t.get("release") == rid and t.get("status") != "dropped"]
        open_ = [t for t in mine if t.get("status") != "done"]
        if open_ and first is None:
            first = rid
        st = "empty" if not mine else "in_progress" if open_ else ("released" if rid in receipts else "pending_release")
        e = {"id": rid, "status": st, "tasks": len(mine), "open": len(open_)}
        if rid in receipts:
            e["receipt"] = receipts[rid]
            rc_ = receipts[rid] if isinstance(receipts[rid], dict) else {}
            # the receipt's candidate and environment have a passed smoke on record (wave 2 C1)
            e["smoke_covered"] = any(s.get("result") == "passed" and s.get("candidate") == rc_.get("candidate")
                                     and s.get("env") == rc_.get("env") for s in smokes)
        out.append(e)
    return first, out


def record_release(docs, release, vals):
    missing = ["--" + k for k in RECEIPT_KEYS if not (vals.get(k) or "").strip()]
    if missing:
        raise ValueError("发布回执缺 %s：记下检查过的候选提交或构件、实际部署的版本、环境、冒烟和观察结果" % "、".join(missing))
    amap, root, arts = _stage_context(docs)
    _first, rels = plan_releases(arts, docs)
    if release not in {r["id"] for r in rels}:
        raise ValueError("计划清单里没有版本 %s（有：%s）" % (release, "、".join(r["id"] for r in rels) or "没有计划清单"))
    p = os.path.join(docs, RELEASES_FILE)
    data = {"schema": "hq-releases/1", "releases": {}}
    if os.path.isfile(p):
        data = json.loads(read(p))
        data.setdefault("releases", {})
    data["releases"][release] = dict({k: vals[k].strip() for k in RECEIPT_KEYS}, date=date.today().isoformat())
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return {"release": release, "receipt": data["releases"][release]}


SMOKE_KEYS = ("candidate", "env", "scope", "entry", "result", "rollback")


def split_scope(v):
    return sorted({x.strip() for x in re.split(r"[,，、]", v or "") if x.strip()})


def _releases_doc(docs):
    p = os.path.join(docs, RELEASES_FILE)
    if not os.path.isfile(p):
        return p, {"schema": "hq-releases/1", "releases": {}}
    data = json.loads(read(p))
    data.setdefault("releases", {})
    return p, data


def load_smokes(docs):
    try:
        _p, data = _releases_doc(docs)
    except ValueError:
        return []
    return [s for s in data.get("smoke") or [] if isinstance(s, dict)]


def _known_release(docs, release):
    _amap, _root, arts = _stage_context(docs)
    _first, rels = plan_releases(arts, docs)
    if release not in {r["id"] for r in rels}:
        raise ValueError("计划清单里没有版本 %s（有：%s）" % (release, "、".join(r["id"] for r in rels) or "没有计划清单"))


def record_smoke(docs, release, vals):
    """Keep a release-closing smoke result: which candidate, environment and scope, run through which of the
    project's own entries, with which rollback record. Never runs or deploys anything."""
    missing = ["--" + k for k in SMOKE_KEYS if not (vals.get(k) or "").strip()]
    if missing:
        raise ValueError("冒烟记录缺 %s：写检查的候选提交或构件、环境、范围、项目已有的冒烟入口（命令或文档）、结果和回滚记录"
                         % "、".join(missing))
    if vals["result"].strip() not in ("passed", "failed"):
        raise ValueError("--result 只能是 passed 或 failed")
    if not split_scope(vals["scope"]):
        raise ValueError("--scope 至少写一项（逗号分隔）")
    _known_release(docs, release)
    p, data = _releases_doc(docs)
    rec = {"release": release, "candidate": vals["candidate"].strip(), "env": vals["env"].strip(),
           "scope": split_scope(vals["scope"]), "entry": vals["entry"].strip(), "result": vals["result"].strip(),
           "rollback": vals["rollback"].strip(), "date": date.today().isoformat()}
    if (vals.get("report") or "").strip():
        rec["report"] = vals["report"].strip()
    data.setdefault("smoke", []).append(rec)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return {"release": release, "smoke": rec}


def smoke_check(docs, release, vals):
    """reuse: passed smoke results for the same candidate and environment already cover the scope.
    rerun: what changed since the latest result for this release, and which scope items still have to run, with
    the project's own entry and rollback record to run them with."""
    missing = ["--" + k for k in ("candidate", "env", "scope") if not (vals.get(k) or "").strip()]
    if missing:
        raise ValueError("--smoke-check 要 %s" % "、".join(missing))
    _known_release(docs, release)
    cand, env, scope = vals["candidate"].strip(), vals["env"].strip(), split_scope(vals["scope"])
    smokes = load_smokes(docs)
    same = [s for s in smokes if s.get("result") == "passed" and s.get("candidate") == cand and s.get("env") == env]
    covered = {x for s in same for x in s.get("scope") or []}
    todo = [x for x in scope if x not in covered]
    mine = [s for s in smokes if s.get("release") == release] or smokes
    last = mine[-1] if mine else None
    out = {"release": release, "candidate": cand, "env": env, "scope": scope,
           "entry": last.get("entry") if last else None, "rollback": last.get("rollback") if last else None}
    if not todo:
        used = [s for s in same if set(s.get("scope") or []) & set(scope)]
        out.update(decision="reuse", reused=used[-1], reused_records=len(used), changed=[], rerun_scope=[])
        return out, 0
    changed = []
    if last:
        changed = [k for k, v in (("candidate", cand), ("env", env)) if last.get(k) != v]
        if set(scope) - set(last.get("scope") or []):
            changed.append("scope")
        if last.get("result") != "passed":
            changed.append("result")
    out.update(decision="rerun", reused=None, changed=changed if last else ["no_record"], rerun_scope=todo,
               note="用项目已有的冒烟入口补跑 rerun_scope，跑完用 --record-smoke 记下；不自动部署" if last else
               "没有冒烟记录：用项目已有的冒烟入口跑一次，跑完用 --record-smoke 记下（入口和回滚记录照项目现有的写）")
    return out, 1


# ---- trace (wave 2 C1) ----
ID_ANY_RE = re.compile(r"\b([A-Z][A-Z0-9]*-\d+)\b")
MOD_ID_RE = re.compile(r"\bM-\d{2,}\b")


def _ids(v):
    return [x for x in ID_ANY_RE.findall(v if isinstance(v, str) else " ".join(map(str, v or [])))]


def _arch_links(text, dc):
    """({module id: title}, [(module id, requirement id, where)]) from an hq architecture document."""
    _meta, body, _ = dc.split_frontmatter(text)
    body = dc.COMMENT_RE.sub("", body)
    mods, links = {}, []
    for lv, t, st, end in dc.headings(body):
        m = re.match(r"^(M-\d{2,})\s*(.*)$", t)
        if lv == 3 and m:
            mods[m.group(1)] = m.group(2).strip()
            for q in _ids(dc.fields(body[st:end]).get("关联需求") or []):
                links.append((m.group(1), q, "模块 %s 的“关联需求”" % m.group(1)))
        if lv == 2 and "需求映射" in t:
            for row in dc.table_rows(body[st:end]):
                if row and ID_ANY_RE.fullmatch(row[0].strip("*` ")):
                    for mod in MOD_ID_RE.findall(" ".join(row[1:2])):
                        links.append((mod, row[0].strip("*` "), "“需求映射”表"))
    return mods, links


def _screens_links(text, dc):
    """[(page id, title, [requirement ids])] from tables in screens.md that have a 关联需求 column."""
    out, header = [], None
    for line in dc.COMMENT_RE.sub("", text).splitlines():
        s = line.strip()
        if not s.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if re.match(r"^\|[\s:|-]+\|?$", s):
            continue
        if header is None:
            header = cells
            continue
        if "关联需求" in header and cells and re.match(r"^[A-Z][A-Z0-9]*-\d+$", cells[0]):
            qi = header.index("关联需求")
            title = cells[header.index("页面")] if "页面" in header and header.index("页面") < len(cells) else ""
            out.append((cells[0], title, _ids(cells[qi]) if qi < len(cells) else []))
    return out


def _foreign_mentions(arts, stage, root, prefixes):
    """{requirement id: [file]} for files of a foreign stage that mention the id (text files only)."""
    id_re = re.compile(r"\b(?:%s)-\d+\b" % "|".join(map(re.escape, sorted(prefixes))))
    out = {}
    for a in arts.values():
        if a["stage"] != stage or not a["exists"]:
            continue
        for f in walk_files(a["abs"]):
            if not re.search(r"\.(md|markdown|txt|html?|ya?ml|json|csv)$", f, re.I):
                continue
            for q in set(id_re.findall(read(f))):
                out.setdefault(q, []).append(os.path.relpath(f, root))
    return out


def build_trace(arts, root):
    dc, bc, pc = load("doc-check"), load("backlog-check"), load("prototype-check")
    errors, warnings, notes = [], [], []
    partial = False

    def stage_artifacts(stage):
        return [a for a in arts.values() if a["stage"] == stage and a["exists"]]

    def foreign(stage):
        return any(a["format"] == "foreign" for a in stage_artifacts(stage))

    # backlog
    bl, bl_rel = None, None
    b = arts.get("backlog")
    if b and b["exists"]:
        try:
            bl = json.loads(read(b["abs"]))
            bl_rel = os.path.relpath(b["abs"], root)
        except ValueError:
            notes.append("计划清单读不了（不是合法 JSON），任务列未核对")
    breqs = {q.get("id"): q for q in (bl or {}).get("requirements") or [] if isinstance(q, dict) and q.get("id")}
    tasks = [t for t in (bl or {}).get("tasks") or [] if isinstance(t, dict) and t.get("id")]
    live_tasks = [t for t in tasks if t.get("status") != "dropped"]

    # downstream references: (requirement id, where)
    refs = []
    pages, page_reqs, page_files = {}, {}, {}
    proto = arts.get("prototype")
    if proto and proto["exists"] and proto["format"] == "hq":
        mp = os.path.relpath(proto["abs"], root)
        try:
            man = pc.load_manifest(os.path.dirname(proto["abs"]))
            for kind in ("pages", "flows"):
                for x in man.get(kind) or []:
                    if not isinstance(x, dict) or not x.get("id"):
                        continue
                    pages[x["id"]] = x.get("title") or ""
                    page_reqs.setdefault(x["id"], set()).update(_ids(x.get("requirements") or []))
                    if x.get("file"):
                        page_files[x["id"]] = x["file"]
                    refs += [(q, "%s 的 %s" % (mp, x["id"])) for q in _ids(x.get("requirements") or [])]
        except (ValueError, OSError) as e:
            notes.append("原型清单读不了（%s），原型的页面和流程未核对" % e)
    scr = arts.get("screens")
    if scr and scr["exists"] and scr["format"] == "hq":
        sp = os.path.relpath(scr["abs"], root)
        for pid, title, qs in _screens_links(read(scr["abs"]), dc):
            pages.setdefault(pid, title)
            page_reqs.setdefault(pid, set()).update(qs)
            refs += [(q, "%s 的 %s" % (sp, pid)) for q in qs]
    mods, mod_links = {}, []
    arch = arts.get("architecture")
    if arch and arch["exists"] and arch["format"] == "hq":
        ap = os.path.relpath(arch["abs"], root)
        mods, mod_links = _arch_links(read(arch["abs"]), dc)
        refs += [(q, "%s 的%s" % (ap, where)) for _m, q, where in mod_links]
    for qid in breqs:
        refs.append((qid, "%s 的需求索引" % bl_rel))
    for t in live_tasks:
        refs += [(q, "%s 的任务 %s" % (bl_rel, t["id"])) for q in _ids(t.get("requirements") or [])]

    # requirement source
    prefixes = {"F", "NFR"} | {q.split("-")[0] for q, _ in refs}
    prd_arts = stage_artifacts("prd")
    src_text, source = None, None
    if prd_arts:
        src_text = "\n".join(read(f) for a in prd_arts for f in walk_files(a["abs"]) if f.endswith((".md", ".txt", ".markdown")))
        source = "、".join(os.path.relpath(a["abs"], root) for a in prd_arts)
    index, dead = {}, set()
    if src_text is not None:
        index = bc.prd_index(src_text, sorted(prefixes))
        dead = set(re.findall(r"\b(?:%s)-\d+\b" % "|".join(map(re.escape, sorted(prefixes))),
                              bc.COMMENT_RE.sub("", src_text))) - set(index)
        if foreign("prd"):
            partial = True
            notes.append("需求文档是外来格式（%s）：只按编号核对，编号对应的内容是否一致未完全核对" % source)
        if not index:
            partial = True
            notes.append("需求文档里认不出需求编号（认的前缀：%s），追溯表按计划清单的需求索引列，未核对" % "/".join(sorted(prefixes)))
    else:
        partial = True
        notes.append("没有需求文档：追溯表按计划清单的需求索引列，需求来源未核对")
    by_index = bool(index)
    if not by_index:
        index = {q: None for q in breqs}

    def prio(qid):
        ps = [p for p in (index.get(qid), (breqs.get(qid) or {}).get("priority")) if p in ("P0", "P1", "P2")]
        return min(ps) if ps else None

    # unknown and deprecated references
    if by_index:
        seen = set()
        for q, where in refs:
            if (q, where) in seen or q in index:
                continue
            seen.add((q, where))
            if q in dead:
                warnings.append("%s：需求文档里已废弃，仍被 %s 引用" % (q, where))
            else:
                errors.append("%s：需求文档里没有这个编号，却被 %s 引用" % (q, where))

    # columns
    design_live, arch_live, plan_live = bool(stage_artifacts("design")), bool(stage_artifacts("arch")), bl is not None
    f_design = _foreign_mentions(arts, "design", root, prefixes) if foreign("design") else None
    f_arch = _foreign_mentions(arts, "arch", root, prefixes) if foreign("arch") else None
    for name, live, fm in (("页面与流程", design_live, f_design), ("模块", arch_live, f_arch), ("任务及状态", plan_live, None)):
        if not live:
            partial = True
            notes.append("%s：没有%s产物，这一列未核对" % (name, {"页面与流程": "设计", "模块": "架构", "任务及状态": "计划"}[name]))
        elif fm is not None:
            partial = True
            notes.append("%s：产物是外来格式，按文件里提到的编号列出文件，未完全核对" % name)
    rows = []
    for qid in sorted(index, key=lambda x: (x.split("-")[0] != "F", x.split("-")[0], int(x.rsplit("-", 1)[1]))):
        pr = prio(qid)
        pg = sorted(p for p, qs in page_reqs.items() if qid in qs) + sorted((f_design or {}).get(qid, []))
        md = sorted({m for m, q, _ in mod_links if q == qid}) + sorted((f_arch or {}).get(qid, []))
        ts = [{"id": t["id"], "status": t.get("status"), "release": t.get("release")}
              for t in live_tasks if qid in (t.get("requirements") or [])]
        impl = (breqs.get(qid) or {}).get("implemented")
        impl = impl if bc.evidence_ok(impl) else None
        row = {"id": qid, "priority": pr, "pages": pg, "modules": md, "tasks": ts}
        if impl:
            row["implemented"] = impl
        rows.append(row)
        if pr != "P0":
            continue
        if design_live and not pg and qid.split("-")[0] != "NFR":
            errors.append("%s（P0）：没有页面或流程（原型清单的 requirements、页面清单的“关联需求”都没提到它）" % qid)
        if arch_live and not md:
            errors.append("%s（P0）：没有模块（架构文档的模块“关联需求”和“需求映射”表都没提到它）" % qid)
        if plan_live and not ts and not impl:
            errors.append("%s（P0）：没有任务（计划清单里没有未取消的任务覆盖它，也没写已有实现的证据）" % qid)

    # pages and modules no task mentions
    if plan_live:
        def mentioned(token_list, reqs):
            for t in live_tasks:
                text = json.dumps({k: t.get(k) for k in ("title", "owns", "notes", "acceptance")}, ensure_ascii=False)
                if any(tok and tok in text for tok in token_list):
                    return True
                if reqs & set(t.get("requirements") or []):
                    return True
            return False
        for pid in sorted(pages):
            if not mentioned([pid, page_files.get(pid)], page_reqs.get(pid, set())):
                warnings.append("%s（%s）：没有任务提到它，也没有任务覆盖它关联的需求" % (pid, pages[pid] or "页面或流程"))
        for mid in sorted(mods):
            if not mentioned([mid], {q for m, q, _ in mod_links if m == mid}):
                warnings.append("%s（%s）：没有任务提到它，也没有任务覆盖它关联的需求" % (mid, mods[mid] or "模块"))
    return {"source": source, "verified": "partial" if partial else "full", "notes": notes, "rows": rows,
            "errors": errors, "warnings": warnings}


def print_trace(t):
    print("\n## 追溯（需求 → 页面与流程 → 模块 → 任务）\n")
    print("需求来源：%s；核对：%s" % (t["source"] or "无需求文档（用计划清单的需求索引）",
                                 "完整" if t["verified"] == "full" else "未完全核对"))
    for n in t["notes"]:
        print("- %s" % n)
    print("\n| 需求 | 优先级 | 页面与流程 | 模块 | 任务及状态 |\n|---|---|---|---|---|")
    for r in t["rows"]:
        tasks = "、".join("%s（%s）" % (x["id"], x["status"]) for x in r["tasks"])
        if r.get("implemented"):
            tasks = (tasks + "；" if tasks else "") + "已有实现：" + r["implemented"]
        print("| %s | %s | %s | %s | %s |" % (r["id"], r["priority"] or "?", "、".join(r["pages"]) or "—",
                                             "、".join(r["modules"]) or "—", tasks or "—"))
    for e in t["errors"]:
        print("- 错误：%s" % e)
    for w in t["warnings"]:
        print("- 警告：%s" % w)


STATE_NAMES = {"ok": "已完成", "missing": "没有", "partial": "不完整", "needs_work": "需要修改", "stale": "上游已更新",
               "unaudited": "外来格式，待接管评审"}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Report the state of stage artifacts")
    ap.add_argument("--docs", default="docs", help="docs_root (default: docs)")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    ap.add_argument("--discover", action="store_true", help="suggest hq-artifacts.json from existing files")
    ap.add_argument("--root", default=".", help="--discover: repository root (default: .)")
    ap.add_argument("--record-audit", metavar="STAGE", choices=ORDER)
    ap.add_argument("--record-source", metavar="STAGE", choices=ORDER)
    ap.add_argument("--record-inputs", metavar="STAGE", help="remember the content fingerprints of the stage's upstream")
    ap.add_argument("--require-ok", metavar="STAGES",
                    help="comma-separated stages (or all) that must be ok; exit 1 when one is not")
    ap.add_argument("--record-review", metavar="STAGE", choices=ORDER, help="evidence that an ok stage may be skipped")
    ap.add_argument("--approve-skip", metavar="STAGE", choices=ORDER, help="approved exception: skip without a review")
    ap.add_argument("--reason", help="--approve-skip: why")
    ap.add_argument("--by", help="--approve-skip: who approved it, and when")
    ap.add_argument("--record-release", metavar="RELEASE", help="release receipt for a plan release")
    for k in RECEIPT_KEYS:
        ap.add_argument("--" + k, help="--record-release: receipt field")
    ap.add_argument("--trace", action="store_true", help="requirement → pages and flows → modules → tasks; errors exit 1")
    ap.add_argument("--record-smoke", metavar="RELEASE", help="keep a release-closing smoke result")
    ap.add_argument("--smoke-check", metavar="RELEASE", help="reuse a passed smoke result or say what to run again")
    ap.add_argument("--scope", help="--record-smoke / --smoke-check: what the smoke covers, comma-separated")
    ap.add_argument("--entry", help="--record-smoke: the project's own smoke entry (command or document)")
    ap.add_argument("--result", help="--record-smoke: passed | failed")
    ap.add_argument("--rollback", help="--record-smoke: where the rollback record is")
    ap.add_argument("--report", help="--record-audit / --record-review / --record-smoke: path of the report")
    ap.add_argument("--blockers", type=int, help="--record-audit: unresolved blockers")
    ap.add_argument("--majors", type=int, default=0, help="--record-audit: unresolved majors")
    a = ap.parse_args(argv)

    if a.discover:
        if not os.path.isdir(a.root):
            print("错误: 不是目录：%s" % a.root, file=sys.stderr)
            return 2
        print(json.dumps(discover(a.root), ensure_ascii=False, indent=2))
        return 0
    required = []
    if a.require_ok:
        required = ORDER if a.require_ok.strip() == "all" else [x.strip() for x in a.require_ok.split(",") if x.strip()]
        bad = [x for x in required if x not in ORDER]
        if bad or not required:
            print("错误: --require-ok 的阶段只能是 %s 或 all，收到 %s" % ("、".join(ORDER), a.require_ok), file=sys.stderr)
            return 2
    if a.record_inputs is not None and a.record_inputs not in ORDER:
        print("错误: --record-inputs 的阶段只能是 %s" % "、".join(ORDER), file=sys.stderr)
        return 2
    if not os.path.isdir(a.docs):
        print("错误: 文档目录不存在：%s（新项目可以先建好目录，或用 --docs 指定；已有文档的项目先运行 --discover）" % a.docs, file=sys.stderr)
        return 2
    if a.record_inputs:
        try:
            print(json.dumps(record_inputs(a.docs, a.record_inputs), ensure_ascii=False))
        except (ValueError, OSError) as e:
            print("错误: %s" % e, file=sys.stderr)
            return 2
        return 0
    if a.record_source:
        try:
            amap = load_map(a.docs)
            conf = (amap or {}).get("stages", {}).get(a.record_source) or {}
            if not conf.get("source"):
                raise ValueError("阶段 %s 在对应表里没有 source" % a.record_source)
            src = conf["source"] if isinstance(conf["source"], list) else [conf["source"]]
            arts = collect(a.docs, amap)
            apply_foreign(arts, amap, repo_root(a.docs))
            conf["source_fingerprint"] = source_fingerprint(arts, a.record_source, src, repo_root(a.docs))
            with open(os.path.join(a.docs, MAP_FILE), "w", encoding="utf-8") as fh:
                json.dump(amap, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            print(json.dumps({"stage": a.record_source, "source_fingerprint": conf["source_fingerprint"]}))
        except (ValueError, OSError, AttributeError) as e:
            print("错误: %s" % e, file=sys.stderr)
            return 2
        return 0
    if a.smoke_check:
        try:
            res, code = smoke_check(a.docs, a.smoke_check, {k: getattr(a, k) for k in ("candidate", "env", "scope")})
        except (ValueError, OSError) as e:
            print("错误: %s" % e, file=sys.stderr)
            return 2
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return code
    for flag, fn in (("record_smoke", lambda: record_smoke(a.docs, a.record_smoke,
                                                           {k: getattr(a, k) for k in SMOKE_KEYS + ("report",)})),
                     ("record_review", lambda: record_review(a.docs, a.record_review, a.report, a.blockers)),
                     ("approve_skip", lambda: approve_skip(a.docs, a.approve_skip, a.reason, a.by)),
                     ("record_release", lambda: record_release(a.docs, a.record_release,
                                                               {k: getattr(a, k) for k in RECEIPT_KEYS}))):
        if getattr(a, flag):
            try:
                print(json.dumps(fn(), ensure_ascii=False))
            except (ValueError, OSError) as e:
                print("错误: %s" % e, file=sys.stderr)
                return 2
            return 0
    if a.record_audit:
        if not a.report or a.blockers is None:
            print("错误: --record-audit 需要 --report 和 --blockers", file=sys.stderr)
            return 2
        try:
            print(json.dumps(record_audit(a.docs, a.record_audit, a.report, a.blockers, a.majors), ensure_ascii=False))
        except (ValueError, OSError) as e:
            print("错误: %s" % e, file=sys.stderr)
            return 2
        return 0
    try:
        amap = load_map(a.docs)
    except ValueError as e:
        print("错误: %s" % e, file=sys.stderr)
        return 2
    arts = collect(a.docs, amap)
    root = repo_root(a.docs)
    apply_foreign(arts, amap, root)
    staleness(arts, amap, root)
    source_staleness(arts, amap, root)
    run_checks(arts)
    stages = stage_states(arts)
    recheck = skip_evidence(stages, arts, amap, root)
    first, releases = plan_releases(arts, a.docs)
    nxt = None
    if first:
        nxt = "/hq --backlog %s %s" % (os.path.join(a.docs, arts["backlog"]["path"]), first)
    todo = [s["stage"] for s in stages if s["state"] != "ok"]
    failed = [s["stage"] for s in stages if s["stage"] in required and s["state"] != "ok"]
    tr = build_trace(arts, root) if a.trace else None
    rc = 1 if failed or (tr and tr["errors"]) else 0
    if a.format == "json":
        res = {"docs": a.docs, "map": bool(amap), "stages": stages, "todo": todo, "recheck": recheck,
               "first_release": first, "next_command": nxt, "releases": releases,
               "required": required, "required_failed": failed}
        if tr is not None:
            res["trace"] = tr
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return rc
    print("# 阶段产物状态：%s%s\n" % (a.docs, "（按 %s）" % MAP_FILE if amap else ""))
    print("| 阶段 | 状态 | 产物 | 版本 | 检查（错误/警告） | 说明 |\n|---|---|---|---|---|---|")
    for s in stages:
        for i, x in enumerate(s["artifacts"]):
            chk = "-" if x["errors"] is None else "%d/%d" % (x["errors"], x["warnings"])
            if s["format"] == "foreign":
                au = s.get("audit")
                note = ("外来格式" + ("，已冻结" if s.get("frozen") else "") +
                        ("；评审 %s，blocker %s%s" % (au.get("date"), au.get("blockers"),
                                                     "" if s["audit_current"] else "，评审报告找不到了" if s.get("audit_report_missing")
                                                     else "，评审后文件改过")
                         if au else "；未评审"))
                note = note if x["exists"] else "不存在"
            else:
                note = "；".join(x["stale"]) or x.get("check_failed", "") or ("" if x["exists"] else "不存在")
            print("| %s | %s | %s | %s | %s | %s |" % (s["stage"] if i == 0 else "", STATE_NAMES[s["state"]] if i == 0 else "",
                                                     x["path"], x["version"] if x["version"] is not None else "-", chk, note))
    print("\n待处理：%s" % ("、".join(todo) if todo else "无，全部阶段已完成"))
    skip = ["%s（%s）" % (s["stage"], {"review": "评审", "exception": "批准的例外", "audit": "接管评审"}[s["skip_evidence"]])
            for s in stages if s["skippable"]]
    print("可跳过（有本阶段证据）：%s" % ("、".join(skip) if skip else "无"))
    if recheck:
        print("已完成但没有当前证据、要重查：%s（--record-review 记评审，或 --approve-skip 记批准的例外）" % "、".join(recheck))
    if releases:
        print("\n## 版本\n\n| 版本 | 状态 | 任务（未完成/全部） | 发布回执 |\n|---|---|---|---|")
        for r in releases:
            rc_ = r.get("receipt")
            print("| %s | %s | %d/%d | %s |" % (r["id"], RELEASE_NAMES[r["status"]], r["open"], r["tasks"],
                                              "%s %s %s，冒烟：%s%s" % (rc_["date"], rc_["env"], rc_["deployed"], rc_["smoke"],
                                                                     "" if r.get("smoke_covered") else
                                                                     "（回执的构件和环境没有对应的通过冒烟记录）")
                                              if rc_ else "-"))
    if nxt:
        print("\n下一步命令：`%s`" % nxt)
    if tr is not None:
        print_trace(tr)
    found = [(x["path"], x) for s in stages for x in s["artifacts"] if x["error_list"] or x["warning_list"]]
    if found:
        print("\n## 检查明细")
        for path, x in found:
            print("\n### %s（错误 %d，警告 %d）" % (path, len(x["error_list"]), len(x["warning_list"])))
            print("\n".join(["- 错误：" + m for m in x["error_list"]] + ["- 警告：" + m for m in x["warning_list"]]))
    if failed:
        print("\n未通过 --require-ok：%s" % "、".join("%s（%s）" % (s["stage"], STATE_NAMES[s["state"]])
                                                 for s in stages if s["stage"] in failed))
    return rc


if __name__ == "__main__":
    sys.exit(main())
