#!/usr/bin/env python3
"""Configure hq assist workers (calibration.md rule 10) and read a CLI's model catalog.

  assist-config.py models  [--cli codex] [--catalog FILE] [--json]
  assist-config.py suggest [--cli codex] [--catalog FILE] [--json | --model-map]
  assist-config.py show    [--project DIR] [--json]
  assist-config.py check   [--project DIR] [--catalog FILE] [--json]
  assist-config.py set     --scope user|project [--project DIR] [--use codex,kimi|off] [--max-tier T0|T1|T2|T3|T4]
                           [--max-failures N] [--profile NAME [--cli CLI] [--models T0=m,T1=m,T2=m[,T3=m,T4=m]]
                           [--effort T0=low,...] [--env-file PATH]] [--auto-models] [--catalog FILE]

Where settings live (later wins, field by field):
  user    ${HQ_HOME:-~/.hq}/config.yaml        all projects
  project <project>/.hq/PLAYBOOK.md, assist:   this project only
  /hq --assist ...                             this run only (handled by the /hq skill, not here)
`use: []` and `<placeholder>` values count as "not set", so a PLAYBOOK made from the template does not hide
the user-level settings; `use: off` turns assist off for the project.
max_tier defaults to T2; T3 and T4 are opt-in (rule 10: their output always gets an independent review). Reviews never go to assist.

Model catalog (only codex for now): `codex debug models`, falling back to ${CODEX_HOME:-~/.codex}/models_cache.json.
`suggest` maps T0–T4 from the models' descriptions; it is a guess to confirm once, never a fact.

Exit codes: 0 ok, 1 check found errors, 2 bad arguments / unreadable file, 4 catalog unavailable.
"""
import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tier_effort  # noqa: E402

TIERS = ["T0", "T1", "T2", "T3", "T4"]
ASSIST_TIERS = TIERS              # max_tier may be any of T0–T4
BASE_TIERS = TIERS[:3]            # tiers listed / filled even when max_tier is lower
HIGH_TIERS = TIERS[3:]            # T3, T4: only when max_tier reaches them (opt-in)
DEFAULT_MAX_TIER = "T2"
# 由低到高；none–max 是服务端推理档位，ultra / persistent 是 Codex 客户端模式（2026-12-12 实测）
EFFORTS = ["none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent"]
# Default thinking depth per tier for codex models tier_effort.py has no data on, by catalog class.
# "mid" is the codex column of adapters/tiers.tsv for T0–T2, "strong" for T3–T4.
CLASS_EFFORT = {"small": ("low", "medium", "high", "xhigh", "xhigh"), "mid": ("low", "medium", "xhigh", "xhigh", "xhigh"),
                "strong": ("low", "medium", "medium", "high", "high")}
KNOWN_CLIS = ["codex", "claude", "opencode", "cursor", "dsh", "antigravity", "kimi"]
CLI_EXE = {"cursor": "cursor-agent", "antigravity": "agy"}
CATALOG_CLIS = ["codex"]
SMALL_WORDS = ("affordable", "easier", "simpler", "easy tasks", "lightweight", "mini", "small", "cheap")
STRONG_WORDS = ("most capable", "complex", "frontier", "hardest")
OLD_WORDS = ("legacy", "previous generation", "deprecated")
PLACEHOLDER = re.compile(r"^<.*>$")
# `max_tier: T2` with the comment of playbook-template.md before v0.15.0: the untouched template default, not a choice.
LEGACY_MAX_TIER = re.compile(r"^\s*max_tier:\s*T2\s+#\s*辅助最多承接到哪一档，只能是 T0、T1 或 T2\s*$")
# The codex profile of playbook-template.md before v0.24.2: placeholder models followed by concrete default efforts.
# Untouched, that effort line is the template default, not a choice, and must not hide user-level efforts.
LEGACY_MODELS = re.compile(r"^\s*models:\s*\{T0:\s*<模型>,\s*T1:\s*<模型>,\s*T2:\s*<模型>\}\s*$")
LEGACY_EFFORT = re.compile(r"^\s*effort:\s*\{T0:\s*low,\s*T1:\s*low,\s*T2:\s*medium\}\s*$")
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(SCRIPT_DIR, "..", "references", "playbook-template.md")


def die(msg, code=2):
    print("assist-config: " + msg, file=sys.stderr)
    sys.exit(code)


# ---------- tiny YAML subset: nested maps, {a: b} flow maps, [a, b] flow lists, "- x" lists of scalars, scalars,
# # comments. Anything else is reported with its line number instead of being skipped (it used to be read as
# "not set": a block list under use: turned assist off without a word).

KNOWN_ASSIST_KEYS = ("use", "max_tier", "max_failures", "profiles")
KNOWN_PROFILE_KEYS = ("cli", "env_file", "models", "effort")


def _strip_comment(line):
    """The line without its # comment: a # at the line start or after a blank, outside quotes. A quote opens
    only where a value or key starts (line start, after `:`, `-`, `[`, `{` or `,`), so it's in a word is text."""
    q, prev = None, ""
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q, prev = None, ch
            continue
        if ch in "'\"" and prev in ("", ":", "-", "[", "{", ","):
            q = ch
            continue
        if ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i]
        if not ch.isspace():
            prev = ch
    return line


def _unquote(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1]
    return v


def _scalar(v):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        return v[1:-1]
    if v in ("null", "~", ""):
        return None
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return v


def _split_flow(s):
    """Items of a flow list or map body, split at commas outside quotes."""
    parts, cur, q = [], "", None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
        elif ch in "'\"" and not cur.strip():
            q = ch
            cur += ch
        elif ch == ",":
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p for p in parts if p.strip()]


def _value(v):
    """(value, error message or None) of what follows `key:` on one line."""
    v = v.strip()
    if v[0] in "'\"" and not (len(v) >= 2 and v[-1] == v[0]):
        return None, "引号没有闭合：%s" % v
    if v[0] in "|>":
        return None, "不支持多行文本写法（| 或 >）：%s" % v
    if v[0] in "&*!":
        return None, "不支持锚点、引用或类型标记：%s" % v
    if v[0] in "{[":
        close = "}" if v[0] == "{" else "]"
        if not v.endswith(close):
            return None, "%s…%s 要在同一行写完：%s" % (v[0], close, v)
        items = _split_flow(v[1:-1])
        if any(x.strip()[:1] in ("{", "[") for x in items) or any(
                x.strip()[:1] in ("{", "[") for x in (i.partition(":")[2] for i in items)):
            return None, "不支持嵌套的 {…} 或 […]：%s" % v
        if v[0] == "[":
            return [_scalar(x) for x in items], None
        out = {}
        for part in items:
            k, sep, x = part.partition(":")
            if not sep or not _unquote(k):
                return None, "{…} 里每一项要写成“键: 值”：%s" % part.strip()
            out[_unquote(k)] = _scalar(x)
        return out, None
    return _scalar(v), None


def parse_yaml(text, first=1):
    """(tree, errors, where): errors are (line number, message) for lines this subset does not understand
    (they are left out of the tree); where maps a key path (tuple) to its line number. `first` is the line
    number of the first line of `text` in its file."""
    root = {}
    stack = [(-1, root, None, None, ())]  # (indent, container, parent, key, path) of the open blocks
    errors, where = [], {}
    prev_ind, prev_open = -1, True        # the previous entry's indent; whether it opened a block
    for n, raw in enumerate(text.splitlines(), first):
        if raw.strip().startswith("```"):
            continue
        line = _strip_comment(raw).rstrip()
        if not line.strip():
            continue
        lead = line[:len(line) - len(line.lstrip())]
        if "\t" in lead:
            errors.append((n, "缩进里有制表符，YAML 只能用空格缩进"))
            continue
        ind, s = len(lead), line.strip()
        if ind > prev_ind >= 0 and not prev_open:
            errors.append((n, "缩进不对：上一行的值已经写完，这一行不该缩进得更深：%s" % s))
            continue
        while stack[-1][0] >= ind:
            stack.pop()
        top_ind, cont, parent, key, path = stack[-1]
        if s == "-" or s.startswith("- "):
            if isinstance(cont, dict) and not cont and parent is not None:
                cont = []
                parent[key] = cont
                stack[-1] = (top_ind, cont, parent, key, path)
            if not isinstance(cont, list):
                errors.append((n, "列表项要写在一个没写值的键下面、比键多缩进（如 use: 下一行写“    - codex”）：%s" % s))
                continue
            item = s[1:].strip()
            if not item or item[0] in "{[" or (":" in item and item[0] not in "'\""):
                errors.append((n, "列表项只支持简单的值（如 - codex）：%s" % s))
                continue
            v, err = _value(item)
            if err:
                errors.append((n, err))
                continue
            cont.append(v)
            prev_ind, prev_open = ind, False
            continue
        k, sep, val = s.partition(":")
        name = _unquote(k)
        if not sep or (val and not val[0].isspace()) or not name or not isinstance(cont, dict):
            errors.append((n, "不认识的写法（既不是“键: 值”，也不是“- 列表项”）：%s" % s))
            continue
        p = path + (name,)
        where.setdefault(p, n)
        if not val.strip():
            cont[name] = {}
            stack.append((ind, cont[name], cont, name, p))
            prev_ind, prev_open = ind, True
            continue
        v, err = _value(val)
        if err:
            errors.append((n, err))
        else:
            cont[name] = v
        prev_ind, prev_open = ind, False
    return root, errors, where


def lint_assist(a, where, label):
    """(errors, warnings) for an assist block whose shape this script cannot use: a wrong type is an error,
    an unknown key (a typo like max_teir, model) a warning, both with the line number."""
    errs, warns = [], []

    def at(*path):
        n = where.get(("assist",) + path)
        return "%s 第 %d 行" % (label, n) if n else label
    if a is None or a == {}:
        return errs, warns
    if not isinstance(a, dict):
        return ["%s：assist 下面要写成“键: 值”（use、max_tier、max_failures、profiles）" % at()], warns
    for k in a:
        if k not in KNOWN_ASSIST_KEYS:
            warns.append("%s：assist.%s 不认识，这一项不生效（可写的有 %s）" % (at(k), k, "、".join(KNOWN_ASSIST_KEYS)))
    if isinstance(a.get("use"), dict) and a["use"]:
        errs.append("%s：use 要写成 [codex, kimi]、逐行的 - codex 或 off" % at("use"))
    profs = a.get("profiles")
    if profs is not None and not isinstance(profs, dict):
        errs.append("%s：profiles 要写成映射（下一行缩进写 codex:、kimi: 等）" % at("profiles"))
        profs = {}
    for name, p in (profs or {}).items():
        if p is None or p == {}:
            continue
        if not isinstance(p, dict):
            errs.append("%s：profiles.%s 要写成映射（cli、env_file、models、effort）" % (at("profiles", name), name))
            continue
        for k, v in p.items():
            if k not in KNOWN_PROFILE_KEYS:
                warns.append("%s：profiles.%s.%s 不认识，这一项不生效（可写的有 %s）" % (
                    at("profiles", name, k), name, k, "、".join(KNOWN_PROFILE_KEYS)))
            elif k in ("models", "effort") and v is not None and not isinstance(v, dict):
                errs.append("%s：profiles.%s.%s 要写成 {T0: …, T1: …}" % (at("profiles", name, k), name, k))
            elif k in ("models", "effort"):
                bad = [t for t in v if t not in TIERS]
                if bad:
                    errs.append("%s：profiles.%s.%s 的档位只能是 T0–T4：%s" % (
                        at("profiles", name, k), name, k, "、".join(map(str, bad))))
    return errs, warns


# ---------- assist settings ----------

def _set(v):
    """None for 'not set': empty, placeholder, empty list/map."""
    if v is None:
        return None
    if isinstance(v, str) and (not v.strip() or PLACEHOLDER.match(v.strip())):
        return None
    if isinstance(v, (list, dict)) and not v:
        return None
    return v


def normalize(a):
    a = a if isinstance(a, dict) else {}
    out = {}
    use = a.get("use")
    if isinstance(use, str):
        use = [x.strip() for x in use.split(",") if x.strip()]
    if isinstance(use, list):
        use = [str(x) for x in use if _set(x) is not None]
        if use == ["off"]:
            out["use"] = "off"
        elif use:
            out["use"] = use
    for k in ("max_tier", "max_failures"):
        if _set(a.get(k)) is not None:
            out[k] = a[k]
    profs = {}
    for name, p in (a.get("profiles") if isinstance(a.get("profiles"), dict) else {}).items():
        if not isinstance(p, dict):
            continue
        q = {}
        for k in ("cli", "env_file"):
            if _set(p.get(k)) is not None:
                q[k] = str(p[k])
        for k in ("models", "effort"):
            m = {t: str(v) for t, v in (p.get(k) or {}).items() if _set(v) is not None} if isinstance(p.get(k), dict) else {}
            if m:
                q[k] = m
        if q:
            profs[str(name)] = q
    if profs:
        out["profiles"] = profs
    return out


def merge(layers):
    """layers: [(source, assist)], later wins. Returns (effective, sources)."""
    eff, src = {}, {}
    for source, a in layers:
        for k in ("use", "max_tier", "max_failures"):
            if k in a:
                eff[k], src[k] = a[k], source
        for name, p in a.get("profiles", {}).items():
            base = eff.setdefault("profiles", {}).setdefault(name, {})
            for k, v in p.items():
                if isinstance(v, dict):
                    base.setdefault(k, {}).update(v)
                    for t in v:
                        src["profiles.%s.%s.%s" % (name, k, t)] = source
                else:
                    base[k] = v
                    src["profiles.%s.%s" % (name, k)] = source
    return eff, src


def user_path():
    return os.path.join(os.path.expanduser(os.environ.get("HQ_HOME") or "~/.hq"), "config.yaml")


def playbook_path(project):
    return os.path.join(project, ".hq", "PLAYBOOK.md")


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return None
    except OSError as e:
        die("读不了 %s: %s" % (path, e))


def _read_keep(path):
    """(text with \\n line ends, whether the file used \\r\\n), or (None, False) when there is no file."""
    try:
        with open(path, encoding="utf-8", newline="") as f:
            raw = f.read()
    except FileNotFoundError:
        return None, False
    except OSError as e:
        die("读不了 %s: %s" % (path, e))
    return raw.replace("\r\n", "\n"), "\r\n" in raw


def _assist_span(lines, fenced=True):
    """(start, end) line indexes of the top-level `assist:` block (inside a ```yaml fence when fenced), or None.
    Blank lines and column-0 comments at the end belong to what follows, not to the block."""
    fence = False
    for i, l in enumerate(lines):
        if l.strip().startswith("```"):
            fence = not fence
            continue
        if (fence or not fenced) and re.match(r"""^["']?assist["']?\s*:""", l):
            j = i + 1
            while j < len(lines):
                s = lines[j]
                if s.strip().startswith("```") or (s and not s[0].isspace() and not s.startswith("#")):
                    break
                j += 1
            while j > i + 1 and (not lines[j - 1].strip() or lines[j - 1].startswith("#")):
                j -= 1
            return i, j
    return None


def _layer(text, fenced, label):
    """(assist settings, errors, warnings, span) of one settings file: the user config.yaml (not fenced) or a
    PLAYBOOK.md (the assist block inside its ```yaml fence). Only the assist block is read."""
    if not text:
        return {}, [], [], None
    lines = text.splitlines()
    span = _assist_span(lines, fenced)
    if not span:
        return {}, [], [], span
    raw = lines[span[0]:span[1]]
    if fenced:  # template defaults left untouched are not a choice: blank them out, keeping line numbers
        raw = ["" if LEGACY_MAX_TIER.match(l) or (LEGACY_EFFORT.match(l) and i > 0 and LEGACY_MODELS.match(raw[i - 1]))
               else l for i, l in enumerate(raw)]
    tree, perrs, where = parse_yaml("\n".join(raw), span[0] + 1)
    a = tree.get("assist")
    errs = ["%s 第 %d 行：%s" % (label, n, m) for n, m in perrs]
    e2, w2 = lint_assist(a, where, label)
    return normalize(a), errs + e2, w2, span


def read_user():
    return _layer(_read_keep(user_path())[0], False, user_path())


def read_project(project):
    return _layer(_read_keep(playbook_path(project))[0], True, os.path.abspath(playbook_path(project)))


def load_user():
    return read_user()[0]


def load_project(project):
    return read_project(project)[0]


def effective(project):
    return merge([("user", load_user()), ("project", load_project(project))])


def diagnostics(project):
    """(errors, warnings) about how the two settings files are written."""
    u, p = read_user(), read_project(project)
    return u[1] + p[1], u[2] + p[2]


def _flow(m):
    return "{" + ", ".join("%s: %s" % (k, m[k]) for k in sorted(m)) + "}"


def render(a):
    use = a.get("use")
    use_s = "off" if use == "off" else "[" + ", ".join(use or []) + "]"
    out = ["assist:                   # 辅助执行者（calibration.md 规则 10），由 scripts/assist-config.py 维护；/hq --assist … 可在单次运行覆盖",
           "  use: %s%s" % (use_s, "" if use else "                 # [] = 沿用用户级 ~/.hq/config.yaml；off = 关闭")]
    for k in ("max_tier", "max_failures"):
        if k in a:
            out.append("  %s: %s" % (k, a[k]))
    if a.get("profiles"):
        out.append("  profiles:")
        for name in a["profiles"]:
            p = a["profiles"][name]
            out.append("    %s:" % name)
            for k in ("cli", "env_file"):
                if k in p:
                    out.append("      %s: %s" % (k, p[k]))
            for k in ("models", "effort"):
                if k in p:
                    out.append("      %s: %s" % (k, _flow(p[k])))
    return out


# ---------- model catalog ----------

def load_catalog(cli, catalog_file=None):
    if cli not in CATALOG_CLIS:
        return None, "unsupported_cli"
    data, source = None, None
    if catalog_file:
        try:
            with open(catalog_file, encoding="utf-8") as f:
                data, source = json.load(f), catalog_file
        except (OSError, ValueError) as e:
            die("读不了模型目录 %s: %s" % (catalog_file, e))
    else:
        exe = shutil.which("codex")
        if exe:
            try:
                r = subprocess.run([exe, "debug", "models"], capture_output=True, text=True, timeout=60)
                if r.returncode == 0:
                    data, source = json.loads(r.stdout), "codex debug models"
            except (subprocess.TimeoutExpired, ValueError, OSError):
                data = None
        if data is None:
            cache = os.path.join(os.path.expanduser(os.environ.get("CODEX_HOME") or "~/.codex"), "models_cache.json")
            try:
                with open(cache, encoding="utf-8") as f:
                    data, source = json.load(f), cache
            except (OSError, ValueError):
                return None, "codex_not_found" if not exe else "catalog_unreadable"
    models = []
    for m in (data.get("models") if isinstance(data, dict) else data) or []:
        if not isinstance(m, dict) or not m.get("slug"):
            continue
        desc = m.get("description") or ""
        low = desc.lower()
        efforts = [x.get("effort") for x in m.get("supported_reasoning_levels") or [] if isinstance(x, dict)]
        up = m.get("upgrade") if isinstance(m.get("upgrade"), dict) else None
        models.append({
            "slug": m["slug"], "name": m.get("display_name") or m["slug"], "description": desc,
            "listed": m.get("visibility", "list") == "list", "priority": m.get("priority", 999),
            "efforts": [e for e in efforts if e], "default_effort": m.get("default_reasoning_level"),
            "retires_at": (up or {}).get("retirement_at"), "replaced_by": (up or {}).get("model"),
            "old": any(w in low for w in OLD_WORDS),
            "class": "small" if any(w in low for w in SMALL_WORDS) else "strong" if any(w in low for w in STRONG_WORDS) else "mid",
        })
    models.sort(key=lambda m: (m["priority"] if isinstance(m["priority"], int) else 999, m["slug"]))
    return {"cli": cli, "source": source, "models": models}, None


def max_tier_of(a):
    t = a.get("max_tier")
    return t if t in ASSIST_TIERS else DEFAULT_MAX_TIER


def opted_high(a):
    """T3/T4 tiers the max_tier opts in to."""
    return [t for t in HIGH_TIERS if TIERS.index(t) <= TIERS.index(max_tier_of(a))]


def active_tiers(a, p=None):
    """Tiers to list, validate and fill: T0–T2, plus T3/T4 when max_tier reaches them or a model/effort is configured."""
    p = p or {}
    on = opted_high(a)
    return BASE_TIERS + [t for t in HIGH_TIERS if t in on or t in p.get("models", {}) or t in p.get("effort", {})]


def host_note(a):
    on = opted_high(a)
    if not on:
        return "T3、T4 和所有审核始终由主宿主做（calibration.md 规则 10）。"
    hi = "、".join(on)
    rest = "T4 和所有审核" if on == ["T3"] else "所有审核"
    return "%s始终由主宿主做；辅助的 %s 产出一律另派只读独立审核，失败由主宿主接手（calibration.md 规则 10）。" % (rest, hi)


def fit_effort(want, supported):
    """The supported effort closest to `want`, preferring one at or below it."""
    if not supported or want in supported:
        return want
    order = {e: i for i, e in enumerate(EFFORTS)}
    w = order.get(want, 1)
    known = [e for e in supported if e in order]
    if not known:
        return want
    below = [e for e in known if order[e] <= w]
    return max(below, key=order.get) if below else min(known, key=order.get)


def default_effort(tier, model):
    """The depth for a catalog model at a tier: tier_effort.py when it knows the family, else by catalog class."""
    rec = tier_effort.recommend(tier, model["slug"])
    want = rec["effort"] if rec["family"] else CLASS_EFFORT[model["class"]][TIERS.index(tier)]
    return fit_effort(want, model["efforts"])


def suggest(cat):
    usable = [m for m in cat["models"] if m["listed"]]
    fresh = [m for m in usable if not m["retires_at"] and not m["old"]] or [m for m in usable if not m["retires_at"]] or usable
    by = {c: [m for m in fresh if m["class"] == c] for c in ("small", "mid", "strong")}
    want = {"T0": ("small", "mid", "strong"), "T1": ("mid", "small", "strong"), "T2": ("mid", "strong", "small"),
            "T3": ("strong", "mid", "small"), "T4": ("strong", "mid", "small")}
    out = {}
    for t in TIERS:
        pick = next((by[c][0] for c in want[t] if by[c]), None)
        if not pick:
            continue
        out[t] = {"model": pick["slug"], "effort": default_effort(t, pick),
                  "basis": "%s：%s" % (pick["class"], pick["description"] or "无说明")}
    return out


# ---------- commands ----------

def cmd_models(args):
    cat, err = load_catalog(args.cli, args.catalog)
    if not cat:
        die("拿不到 %s 的模型目录（%s）" % (args.cli, err), 4)
    ms = cat["models"] if args.all else [m for m in cat["models"] if m["listed"]]
    if args.json:
        print(json.dumps({"cli": cat["cli"], "source": cat["source"], "models": ms}, ensure_ascii=False, indent=2))
        return 0
    print("来源：%s" % cat["source"])
    for m in ms:
        tag = "（%s 下线，改用 %s）" % (m["retires_at"][:10], m["replaced_by"]) if m["retires_at"] else ""
        print("%-18s %-6s %-28s %s%s" % (m["slug"], m["class"], ",".join(m["efforts"]), m["description"], tag))
    return 0


def cmd_suggest(args):
    cat, err = load_catalog(args.cli, args.catalog)
    if not cat:
        die("拿不到 %s 的模型目录（%s）" % (args.cli, err), 4)
    s = suggest(cat)
    # model#effort: the effort is the one the model supports (a model that only does high gets #high, not the
    # tier default low), so render.sh / install.sh --model-map auto write what the catalog allows
    mm = ",".join("%s=%s#%s" % (t, s[t]["model"], s[t]["effort"]) for t in TIERS if t in s)
    if args.model_map:
        print(mm)
    elif args.json:
        print(json.dumps({"cli": args.cli, "source": cat["source"], "tiers": s, "model_map": mm,
                          "note": "按模型说明里的关键词推断，需确认一次"}, ensure_ascii=False, indent=2))
    else:
        print("来源：%s（按模型说明推断，确认一次后保存）" % cat["source"])
        for t in TIERS:
            if t in s:
                print("%s  %-18s %-7s %s" % (t, s[t]["model"], s[t]["effort"], s[t]["basis"]))
        print("\n保存为所有项目的辅助执行者：\n  python3 %s set --scope user --use %s --auto-models" % (os.path.abspath(__file__), args.cli))
    return 0


def cmd_show(args):
    eff, src = effective(args.project)
    derrs, dwarns = diagnostics(args.project)
    rc = 1 if derrs else 0
    if args.json:
        print(json.dumps({"effective": eff, "sources": src, "files": {"user": user_path(), "project": playbook_path(args.project)},
                          "errors": derrs, "warnings": dwarns}, ensure_ascii=False, indent=2))
        return rc
    name = {"user": "用户级", "project": "项目级"}
    up, pp = user_path(), os.path.abspath(playbook_path(args.project))
    print("用户级（所有项目）：%s%s" % (up, "" if os.path.exists(up) else "（还没有）"))
    print("项目级（本项目）  ：%s%s\n" % (pp, "" if os.path.exists(pp) else "（还没有）"))
    for e in derrs:
        print("错误：" + e)
    for w in dwarns:
        print("提醒：" + w)
    if derrs or dwarns:
        print("（上面这些行没有生效，下面是去掉它们之后的设置）\n")
    use = eff.get("use")
    if not use or use == "off":
        print("辅助执行者：关闭%s" % ("（来源：%s）" % name.get(src.get("use"), src.get("use")) if use == "off" else "（没有配置）"))
        return rc
    print("辅助执行者：%s，最多承接到 %s，累计失败 %s 次停用（名单来源：%s）" % (
        " > ".join(use), max_tier_of(eff), eff.get("max_failures", 2), name.get(src.get("use"), src.get("use"))))
    for n in use:
        p = eff.get("profiles", {}).get(n, {})
        cli = p.get("cli") or (n if n in KNOWN_CLIS else "?")
        print("\n%s（cli: %s%s）" % (n, cli, "，env_file: %s" % p["env_file"] if p.get("env_file") else ""))
        print("  档位  %-20s %-9s 来源" % ("模型", "思考深度"))
        for t in active_tiers(eff, p):
            m = p.get("models", {}).get(t)
            e = p.get("effort", {}).get(t)
            if m:
                s = name.get(src.get("profiles.%s.models.%s" % (n, t)), "")
                se = name.get(src.get("profiles.%s.effort.%s" % (n, t)), "")
                if e and se and se != s:
                    s = "模型：%s，思考深度：%s" % (s, se)
                print("  %s    %-20s %-9s %s" % (t, m, e or "未设", s))
            else:
                hint = "运行时按模型目录推荐" if cli in CATALOG_CLIS else "运行时按 hosts/%s.md 第 3 节" % cli
                print("  %s    —（%s）" % (t, hint))
    print("\n思考深度“未设”：codex 按档位默认（T0/T1 low，T2/T3 medium，T4 high），其他 CLI 不传 --effort。")
    print("\n" + host_note(eff))
    for w in override_warnings(args.project):
        print("提醒：" + w)
    return rc


def override_warnings(project):
    """Project values that hide a different user-level value for the fields /hq --save writes most."""
    u, p = load_user(), load_project(project)
    out = []
    if "max_tier" in u and "max_tier" in p and u["max_tier"] != p["max_tier"]:
        out.append("项目 PLAYBOOK 的 max_tier: %s 覆盖了用户级的 %s；要用用户级的，删掉 PLAYBOOK 里这一行或改成 <T2>，"
                   "或用 set --scope project --max-tier %s" % (p["max_tier"], u["max_tier"], u["max_tier"]))
    for name, up in (u.get("profiles") or {}).items():
        pp = (p.get("profiles") or {}).get(name) or {}
        for k, label in (("models", "模型"), ("effort", "思考深度")):
            diff = ["%s=%s（用户级 %s）" % (t, pp[k][t], v) for t, v in sorted((up.get(k) or {}).items())
                    if t in (pp.get(k) or {}) and pp[k][t] != v]
            if diff:
                out.append("项目 PLAYBOOK 里 %s 的%s覆盖了用户级：%s；要用用户级的，把 PLAYBOOK 里这几项改成 <占位符> 或删掉"
                           % (name, label, "、".join(diff)))
    return out


def check(eff, catalog_file=None, also=(), src=None):
    """(errors, warnings, fills) of merged settings. Profiles in `use` are checked in full; the ones named in
    `also` (the profile a set command just wrote) have their configured models and efforts checked even when
    they are not in use. With `src` (from merge), a profile whose cli and env_file come from different files
    is flagged: switching the CLI in one file keeps an environment file written for another CLI."""
    errors, warnings, fills = [], [], {}
    use = eff.get("use")
    if eff.get("max_tier") is not None and eff["max_tier"] not in ASSIST_TIERS:
        errors.append("max_tier 只能是 T0、T1、T2、T3、T4：%s" % eff["max_tier"])
    active = list(use) if use and use != "off" else []
    names = active + [n for n in also if n and n not in active]
    where = {"user": "用户级", "project": "项目级"}
    cats = {}
    for name in names:
        in_use = name in active
        p = eff.get("profiles", {}).get(name, {})
        cli = p.get("cli") or (name if name in KNOWN_CLIS else None)
        if not cli:
            errors.append("%s：还没有配置。先加 profile，例如 --profile %s --cli claude --env-file ~/.hq/env/%s.env --models T0=<模型>,T1=<模型>,T2=<模型>（见 references/hosts/kimi.md）" % (name, name, name))
            continue
        if cli not in KNOWN_CLIS:
            errors.append("%s：cli 必须是 %s 之一：%s" % (name, "、".join(KNOWN_CLIS), cli))
            continue
        exe = CLI_EXE.get(cli, cli)
        if in_use and not shutil.which(exe):
            warnings.append("%s：PATH 上没有 %s" % (name, exe))
        ef = p.get("env_file")
        if ef:
            fp = os.path.expanduser(ef)
            if not os.path.isfile(fp):
                errors.append("%s：env_file 不存在：%s" % (name, ef))
            elif os.stat(fp).st_mode & 0o077:
                errors.append("%s：env_file 权限必须是 600：%s" % (name, ef))
            sc, se = (src or {}).get("profiles.%s.cli" % name), (src or {}).get("profiles.%s.env_file" % name)
            if sc and se and sc != se:
                warnings.append("%s：cli: %s 写在%s，env_file 写在%s；换了 CLI 时先确认这个环境文件适用于 %s，不适用就在同一处一起改" % (
                    name, cli, where.get(sc, sc), where.get(se, se), cli))
        if cli not in CATALOG_CLIS:
            if not in_use:
                continue
            need = [t for t in opted_high(eff) if t not in p.get("models", {})]
            if need:
                errors.append("%s：max_tier 是 %s，但 %s 没填模型；%s 没有可读的模型目录，用 --profile %s --models %s 指定" % (
                    name, max_tier_of(eff), "、".join(need), cli, name, ",".join("%s=<模型>" % t for t in need)))
            missing = [t for t in BASE_TIERS if t not in p.get("models", {})]
            if missing:
                warnings.append("%s：%s 没填模型，按 hosts/%s 第 3 节映射选" % (name, ",".join(missing), cli))
            continue
        if cli not in cats:
            cats[cli] = load_catalog(cli, catalog_file)
        cat, err = cats[cli]
        if not cat:
            warnings.append("%s：拿不到模型目录（%s），模型和思考深度未校验" % (name, err))
            continue
        idx = {m["slug"]: m for m in cat["models"]}
        sug = suggest(cat)
        for t in (active_tiers(eff, p) if in_use else [t for t in TIERS if t in p.get("models", {})]):
            model = p.get("models", {}).get(t)
            if not model:
                if in_use and t in sug and (t in BASE_TIERS or t in opted_high(eff)):
                    fills.setdefault(name, {})[t] = sug[t]
                    warnings.append("%s：%s 没填模型，本次用推荐的 %s/%s" % (name, t, sug[t]["model"], sug[t]["effort"]))
                continue
            m = idx.get(model)
            if not m:
                errors.append("%s：%s 的模型 %s 不在 %s 的模型目录里" % (name, t, model, cli))
                continue
            if m["retires_at"]:
                warnings.append("%s：%s 的模型 %s 将于 %s 下线，建议换成 %s" % (name, t, model, m["retires_at"][:10], m["replaced_by"]))
            effort = p.get("effort", {}).get(t) or default_effort(t, m)
            if m["efforts"] and effort not in m["efforts"]:
                errors.append("%s：%s 的模型 %s 不支持思考深度 %s（支持 %s）" % (name, t, model, effort, ",".join(m["efforts"])))
    return errors, warnings, fills


def cmd_check(args):
    eff, src = effective(args.project)
    derrs, dwarns = diagnostics(args.project)
    errors, warnings, fills = check(eff, args.catalog, src=src)
    errors, warnings = derrs + errors, dwarns + warnings
    warnings += override_warnings(args.project)
    if args.json:
        print(json.dumps({"ok": not errors, "errors": errors, "warnings": warnings, "fills": fills, "effective": eff},
                         ensure_ascii=False, indent=2))
    else:
        if not eff.get("use") or eff.get("use") == "off":
            print("assist: 关闭")
        for e in errors:
            print("错误：" + e)
        for w in warnings:
            print("提醒：" + w)
        if not errors and eff.get("use") and eff.get("use") != "off":
            print("assist: %s ≤%s，检查通过" % (",".join(eff["use"]), max_tier_of(eff)))
    return 1 if errors else 0


def _kv(s, what, keys, values=None):
    out = {}
    for part in s.split(","):
        if not part.strip():
            continue
        k, sep, v = part.partition("=")
        k, v = k.strip(), v.strip()
        if not sep or not v:
            die("%s 写成 T0=<值>,T1=<值>：%s" % (what, part))
        if k not in keys:
            die("%s 的键只能是 %s：%s" % (what, "、".join(keys), k))
        if values and v not in values:
            die("%s 的值只能是 %s：%s" % (what, "、".join(values), v))
        if re.search(r"[\s\"'{}\[\],:#\\]", v):
            die("%s 的值不能含空白、引号、括号、逗号、冒号或 #：%s" % (what, v))
        out[k] = v
    return out


def cmd_set(args):
    """Write one layer. Precedence is explicit value > project > user > catalog suggestion: --auto-models fills
    only tiers that have no model in the merged settings, and never replaces an effort that is set. The merged
    result (user + project for --scope project) is checked before anything is written."""
    label = path = user_path() if args.scope == "user" else playbook_path(args.project)
    text, crlf = _read_keep(path)
    fresh = text is None
    if args.scope == "project":
        label = os.path.abspath(path)
        if fresh:
            text = _read(TEMPLATE)
            if text is None:
                die("没有 %s，也找不到模板 %s" % (path, TEMPLATE))
    cur, perrs, pwarns, span = _layer(text, args.scope == "project", label)
    if fresh:
        cur = {}
    if (perrs or pwarns) and not fresh and not args.force:
        die("没有保存：%s 的 assist 里有本脚本读不懂或不认识的内容，重写这一块会丢掉它们：\n  %s\n"
            "  改正或删掉这些行后再保存；确认可以丢掉就加 --force" % (label, "\n  ".join(perrs + pwarns)), 1)
    new = copy.deepcopy(cur)
    if args.use is not None:
        use = [x.strip() for x in args.use.split(",") if x.strip()]
        if use == ["off"]:
            new["use"] = "off"
        elif use:
            bad = [x for x in use if not re.fullmatch(r"[A-Za-z][\w-]*", x) or x == "off"]
            if bad:
                die("--use 写成 codex,kimi 或 off：%s" % args.use)
            new["use"] = use
        else:
            new.pop("use", None)
    if args.max_tier is not None:
        if args.max_tier not in ASSIST_TIERS:
            die("--max-tier 只能是 T0、T1、T2、T3、T4")
        new["max_tier"] = args.max_tier
    if args.max_failures is not None:
        if args.max_failures < 1:
            die("--max-failures 至少为 1")
        new["max_failures"] = args.max_failures
    profs = new.setdefault("profiles", {})
    if args.profile:
        if not re.fullmatch(r"[A-Za-z][\w-]*", args.profile):
            die("--profile 名字只能含字母、数字、下划线和短横线")
        p = profs.setdefault(args.profile, {})
        if args.cli:
            if args.cli not in KNOWN_CLIS:
                die("--cli 只能是 " + "、".join(KNOWN_CLIS))
            p["cli"] = args.cli
        if args.env_file:
            if re.search(r"[\s\"'#]", args.env_file):
                die("--env-file 路径不能含空白、引号或 #")
            p["env_file"] = args.env_file
        if args.models:
            p.setdefault("models", {}).update(_kv(args.models, "--models", ASSIST_TIERS))
        if args.effort:
            p.setdefault("effort", {}).update(_kv(args.effort, "--effort", ASSIST_TIERS, EFFORTS))
    elif args.cli or args.models or args.effort or args.env_file:
        die("--cli/--models/--effort/--env-file 要配合 --profile")
    # the user level is the base: naming a CLI in use gives it a profile there. A project only switches it on
    # and inherits the user-level profile (writing cli: kimi here would replace an inherited cli: claude)
    use = new.get("use") if isinstance(new.get("use"), list) else []
    if args.scope == "user":
        for name in use:
            if name in KNOWN_CLIS and name not in profs:
                profs[name] = {"cli": name}
    lower = [("user", load_user())] if args.scope == "project" else []
    if args.auto_models:
        base = merge(lower + [(args.scope, new)])[0]
        busy = base.get("use") if isinstance(base.get("use"), list) else []
        targets = [args.profile] if args.profile else busy
        filled = False
        for name in targets:
            bp = base.get("profiles", {}).get(name, {})
            cli = bp.get("cli") or (name if name in KNOWN_CLIS else None)
            if cli not in CATALOG_CLIS:
                print("提醒：%s 没有可读的模型目录（目前只支持 codex），--auto-models 跳过；用 --profile %s --models T0=…,T1=…,T2=…%s 手填" % (name, name, "".join(",%s=…" % t for t in opted_high(base))), file=sys.stderr)
                continue
            cat, err = load_catalog(cli, args.catalog)
            if not cat:
                die("拿不到 %s 的模型目录（%s）" % (cli, err), 4)
            s = suggest(cat)
            p = profs.setdefault(name, {})
            for t in active_tiers(base, bp):
                if t in s and t not in bp.get("models", {}):
                    p.setdefault("models", {})[t] = s[t]["model"]
                    if t not in bp.get("effort", {}):  # an effort given now or inherited stays
                        p.setdefault("effort", {})[t] = s[t]["effort"]
                    filled = True
            if not p:
                profs.pop(name)
        if not filled and targets:
            print("提醒：没有需要自动填的模型（已经填过的不会覆盖）", file=sys.stderr)
    if not profs:
        new.pop("profiles", None)
    eff, src = merge(lower + [(args.scope, new)])
    errors = [e for e in check(eff, args.catalog, [args.profile] if args.profile else [], src)[0] if "env_file" not in e]
    if args.scope == "project":
        errors = read_user()[1] + errors
    if errors and not args.force:
        die("没有保存：\n  " + "\n  ".join(errors) + "\n  确认无误可加 --force", 1)
    block = render(new)
    lines = text.splitlines() if text else []
    if span:
        lines[span[0]:span[1]] = block
    elif args.scope == "user":
        if not lines:
            lines = ["# hq 用户级配置：所有项目共用；项目 .hq/PLAYBOOK.md 里写了的项优先。由 assist-config.py 维护。"]
        elif lines[-1].strip():
            lines.append("")
        lines += block
    else:
        fence = next((i for i, l in enumerate(lines) if l.strip() == "```yaml"), None)
        if fence is None:
            lines += ["", "## 授权", "", "```yaml"] + block + ["```"]
        else:
            end = next((i for i in range(fence + 1, len(lines)) if lines[i].strip().startswith("```")), len(lines))
            lines[end:end] = block
    body = "\n".join(lines) + "\n"
    if crlf:
        body = body.replace("\n", "\r\n")
    # write where a symlink points, keep the file's permissions and line ends (other keys and comments outside
    # the assist block are kept as they are)
    target = os.path.realpath(path) if os.path.islink(path) else path
    mode = os.stat(target).st_mode & 0o7777 if os.path.exists(target) else None
    os.makedirs(os.path.dirname(target), exist_ok=True)
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(body)
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, target)
    print("已写入 %s\n" % path + "\n".join(block))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="hq 辅助执行者配置与模型目录")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("models", "suggest"):
        s = sub.add_parser(name)
        s.add_argument("--cli", default="codex")
        s.add_argument("--catalog")
        s.add_argument("--json", action="store_true")
        if name == "models":
            s.add_argument("--all", action="store_true", help="包括隐藏的模型")
        else:
            s.add_argument("--model-map", action="store_true", help="只输出 T0=…,T4=…（给 install.sh --model-map）")
    for name in ("show", "check"):
        s = sub.add_parser(name)
        s.add_argument("--project", default=".")
        s.add_argument("--json", action="store_true")
        if name == "check":
            s.add_argument("--catalog")
    s = sub.add_parser("set")
    s.add_argument("--scope", choices=["user", "project"], required=True)
    s.add_argument("--project", default=".")
    s.add_argument("--use")
    s.add_argument("--max-tier")
    s.add_argument("--max-failures", type=int)
    s.add_argument("--profile")
    s.add_argument("--cli")
    s.add_argument("--models")
    s.add_argument("--effort")
    s.add_argument("--env-file")
    s.add_argument("--auto-models", action="store_true", help="没填的 T0–T2（max_tier 为 T3/T4 时含到该档）按模型目录推荐填上")
    s.add_argument("--catalog")
    s.add_argument("--force", action="store_true", help="校验有错误也保存")
    args = ap.parse_args(argv)
    return {"models": cmd_models, "suggest": cmd_suggest, "show": cmd_show, "check": cmd_check, "set": cmd_set}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
