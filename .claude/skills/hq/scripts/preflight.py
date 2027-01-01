#!/usr/bin/env python3
"""Step 1 deterministic reads in one call (read-only; Python stdlib only).

  preflight.py [--repo .] [--no-resources] [--heavy MB CORES]

Prints one JSON object:
  skill_root   the hq skill directory this script belongs to (the skill root in effect)
  playbook     .hq/PLAYBOOK.md: exists, the authorization keys with defaults filled in (auth), which of them the
               file sets (set), parse errors; template path when there is no PLAYBOOK
  ledger       .hq/LEDGER.md: exists, mode (single/standing/off), skill_path, batch
  repo         is_git, remotes, default_branch, branch, head, modified/staged/untracked, unpushed commits,
               tracked_files, whether .hq/ is ignored by git
  ci           workflows under .github/workflows with their `on:` triggers; automatic = the ones that run
               without a manual dispatch (push, pull_request, schedule, ...)
  resources    output of resources.sh <MB> <CORES> (default 1500 1), unless --no-resources
  assist       effective assist settings and, when enabled, `assist-config.py check --json`
  docs         docs_root (PLAYBOOK docs_root, default docs), whether it exists, stage states from stage-status.py
  main_session what this script does not decide (tool availability, authorization, live tests)

It writes nothing. Exit code 0 unless the arguments are wrong (2).
"""
import argparse
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_ROOT = os.path.dirname(HERE)

AUTH_DEFAULTS = {
    "merge_default": "ask",
    "open_pr": "ask",
    "autonomy": "auto",
    "budget_usd": None,
    "remote_concurrency": 4,
    "max_subtasks": 12,
    "worker_clis": [],
    "runs_persist": None,  # local default off; cloud sessions default to branch when unset
    "ci": {"prefer": "local", "push_triggers": [], "push_policy": "batch"},
    "standing": {"auto_continue": False},
    "federated": {
        "enabled": False,
        "auto_relay": True,
        "push_policy": "branch",
        "lock_file": ".hq/federated-locks.json",
        "handoff_file": ".hq/handoff-hq.md",
        "hq_exclusive_files": [".hq/LEDGER.md", ".hq/federated-locks.json", "BOARD.md"],
        "convergent_files": [],
        "host_concurrency": {},
        "pending_ttl_h": 24,
        "dispatch_branch": "hq/dispatch",
        "dispatch_where": "auto",
        "dispatch_max_local": 2,
        "dispatch_max": 3,
        "dispatch_max_platform": {},
        "dispatch_interval_s": 20,
        "dispatch_notify": True,
        "auto_watch": "auto",
        "relay_max_round": 5,
        "relay_max_total": 20,
        "relay_max_failures": 3,
    },
    "docs_root": "docs",
}
MANUAL_TRIGGERS = {"workflow_dispatch", "workflow_call", "repository_dispatch"}

MAIN_SESSION = [
    "宿主识别和派发通道：看工具列表和宿主文档，脚本不判断",
    "工具可用性（联网能否打开原文、CLI 是否登录、密钥是否可用）：用子任务会用的同一个工具实测一次",
    "授权：只报告 PLAYBOOK 写了什么，要不要做由主会话按授权表决定",
    "能力预检的实测和 CI 触发规则的费用提醒：主会话做",
]


def load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(repo, *args):
    try:
        p = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return p.stdout if p.returncode == 0 else None


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError):
        return None


def fenced_yaml(text):
    """The first ```yaml block after the 授权 heading (or the first yaml block at all), with its first line number."""
    lines = text.splitlines()
    start = 0
    for i, l in enumerate(lines):
        if re.match(r"^#+\s*授权", l):
            start = i
            break
    for i in range(start, len(lines)):
        if re.match(r"^\s*```\s*ya?ml\s*$", lines[i]):
            for j in range(i + 1, len(lines)):
                if lines[j].strip().startswith("```"):
                    return "\n".join(lines[i + 1:j]), i + 2
            return "\n".join(lines[i + 1:]), i + 2
    return "", 0


def is_placeholder(v):
    return isinstance(v, str) and v.startswith("<") and v.endswith(">")


def _coerce(default, val):
    if isinstance(default, bool) and isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "yes", "on"):
            return True
        if low in ("false", "no", "off"):
            return False
    return val


def read_playbook(repo):
    path = os.path.join(repo, ".hq", "PLAYBOOK.md")
    text = read(path)
    out = {"path": path, "exists": text is not None}
    auth = json.loads(json.dumps(AUTH_DEFAULTS))
    if text is None:
        out.update(auth=auth, set=[], set_nested={}, errors=[],
                   template=os.path.join(SKILL_ROOT, "references", "playbook-template.md"))
        return out
    ac = load_module("assist_config", "assist-config.py")
    block, first = fenced_yaml(text)
    tree, errs, _ = ac.parse_yaml(block, first) if block else ({}, [], {})
    given = []
    set_nested = {}
    nested_keys = ("ci", "standing", "federated")
    for k in AUTH_DEFAULTS:
        if k not in tree or k in nested_keys:
            continue
        v = tree[k]
        if not is_placeholder(v):
            auth[k] = _coerce(AUTH_DEFAULTS[k], v)
            given.append(k)
    for k in nested_keys:
        if isinstance(tree.get(k), dict):
            sub_set = []
            for ck, cv in tree[k].items():
                if not is_placeholder(cv):
                    if ck in auth[k]:
                        auth[k][ck] = _coerce(auth[k][ck], cv)
                    else:
                        auth[k][ck] = cv
                    sub_set.append(ck)
            given.append(k)
            set_nested[k] = sub_set
    for k in ("scale_out", "cost_weight"):
        if isinstance(tree.get(k), dict):
            auth[k] = tree[k]
            given.append(k)
    out.update(auth=auth, set=given, set_nested=set_nested, errors=["第 %d 行：%s" % (n, m) for n, m in errs])
    return out


def read_ledger(repo):
    path = os.path.join(repo, ".hq", "LEDGER.md")
    text = read(path)
    out = {"path": path, "exists": text is not None, "mode": None, "skill_path": None, "batch": None,
           "auto_continue": None, "auto_watch": None}
    if text:
        head = "\n".join(text.splitlines()[:8])
        for key in ("mode", "skill_path", "batch", "auto_continue", "auto_watch"):
            m = re.search(r"(?:^|\|)\s*%s:\s*([^|\n]*?)\s*(?=\||$)" % key, head, re.M)
            if m and m.group(1) and not m.group(1).startswith("<"):
                out[key] = m.group(1)
    return out


def read_repo(repo):
    if git(repo, "rev-parse", "--git-dir") is None:
        return {"is_git": False}
    out = {"is_git": True}
    remotes = {}
    for line in (git(repo, "remote", "-v") or "").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            remotes.setdefault(parts[0], parts[1])
    out["remotes"] = remotes
    default = None
    ref = git(repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")
    if ref:
        default = ref.strip().rsplit("/", 1)[-1]
    else:
        for cand in ("main", "master"):
            if git(repo, "rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + cand) is not None:
                default = cand
                break
    out["default_branch"] = default
    out["branch"] = (git(repo, "rev-parse", "--abbrev-ref", "HEAD") or "").strip() or None
    out["head"] = (git(repo, "rev-parse", "HEAD") or "").strip() or None
    modified, staged, untracked = [], [], []
    raw = git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=all") or ""
    items = raw.split("\0")
    i = 0
    while i < len(items):
        e = items[i]
        i += 1
        if len(e) < 4:
            continue
        x, y, name = e[0], e[1], e[3:]
        if x in "RC":
            i += 1  # the original name follows
        if x == "?":
            untracked.append(name)
            continue
        if x not in " ?":
            staged.append(name)
        if y != " ":
            modified.append(name)
    out.update(modified=modified, staged=staged, untracked=untracked)
    up = git(repo, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    base = up.strip() if up else ("origin/" + default if default else None)
    unpushed = None
    if base and git(repo, "rev-parse", "--verify", "--quiet", base) is not None:
        n = git(repo, "rev-list", "--count", base + "..HEAD")
        unpushed = int(n.strip()) if n else None
    out["upstream"] = base
    out["unpushed"] = unpushed
    files = git(repo, "ls-files", "-z")
    out["tracked_files"] = len([f for f in (files or "").split("\0") if f])
    p = subprocess.run(["git", "-C", repo, "check-ignore", "-q", ".hq/x"], capture_output=True)
    out["hq_ignored"] = p.returncode == 0
    return out


def workflow_triggers(text):
    """Trigger names from a workflow's top-level `on:` (inline scalar, inline list, or a block)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"""^["']?(on|true)["']?\s*:\s*(.*?)\s*(#.*)?$""", line)
        if not m:
            continue
        val = m.group(2)
        if val:
            if val.startswith("["):
                return [v.strip().strip("'\"") for v in val.strip("[]").split(",") if v.strip()]
            if val.startswith("{"):
                return [v.split(":")[0].strip().strip("'\"") for v in val.strip("{}").split(",") if v.strip()]
            return [val.strip("'\"")]
        out, indent = [], None
        for l in lines[i + 1:]:
            if not l.strip() or l.lstrip().startswith("#"):
                continue
            ind = len(l) - len(l.lstrip())
            if ind == 0:
                break
            if indent is None:
                indent = ind
            if ind == indent:
                if l.strip().startswith("- "):
                    out.append(l.strip()[2:].strip().strip("'\""))
                else:
                    out.append(l.strip().split(":")[0].strip().strip("'\""))
        return out
    return []


def read_ci(repo):
    wfs = []
    for p in sorted(glob.glob(os.path.join(repo, ".github", "workflows", "*.y*ml"))):
        text = read(p) or ""
        on = workflow_triggers(text)
        wfs.append({"file": os.path.relpath(p, repo), "on": on,
                    "automatic": any(t not in MANUAL_TRIGGERS for t in on)})
    return {"workflows": wfs, "automatic": [w["file"] for w in wfs if w["automatic"]]}


def read_resources(mb, cores):
    try:
        p = subprocess.run(["bash", os.path.join(HERE, "resources.sh"), str(mb), str(cores)],
                           capture_output=True, text=True, timeout=60)
        return json.loads(p.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return {"level": "UNKNOWN", "error": str(e)}


def read_assist(repo):
    try:
        ac = load_module("assist_config", "assist-config.py")
        eff, src = ac.effective(repo)
    except SystemExit as e:
        return {"enabled": False, "error": "assist-config 读取失败（退出码 %s）" % e.code}
    use = eff.get("use")
    enabled = bool(use) and use != "off"
    out = {"enabled": enabled, "effective": eff}
    if enabled:
        try:
            p = subprocess.run([sys.executable, os.path.join(HERE, "assist-config.py"), "check", "--project", repo,
                                "--json"], capture_output=True, text=True, timeout=120)
            out["check"] = json.loads(p.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            out["check"] = {"ok": False, "errors": [str(e)]}
    return out


def read_docs(repo, docs_root):
    d = os.path.join(repo, docs_root)
    out = {"docs_root": docs_root, "exists": os.path.isdir(d), "stages": {}}
    if not out["exists"]:
        return out
    try:
        p = subprocess.run([sys.executable, os.path.join(HERE, "stage-status.py"), "--docs", d, "--format", "json"],
                           capture_output=True, text=True, timeout=60)
        data = json.loads(p.stdout)
        for st in data.get("stages") or []:
            out["stages"][st.get("stage")] = st.get("state")
        out["next_command"] = data.get("next_command")
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        out["error"] = str(e)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="第 1 步侦察里确定性的读取，只读，输出 JSON")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--no-resources", action="store_true", help="不跑 resources.sh")
    ap.add_argument("--heavy", nargs=2, metavar=("MB", "CORES"), default=["1500", "1"],
                    help="resources.sh 的参数，默认 1500 1（重任务）")
    a = ap.parse_args(argv)
    repo = os.path.abspath(a.repo)
    if not os.path.isdir(repo):
        print("没有这个目录：%s" % repo, file=sys.stderr)
        return 2
    pb = read_playbook(repo)
    docs_root = pb["auth"].get("docs_root") or "docs"
    out = {
        "schema": "hq-preflight/1",
        "skill_root": SKILL_ROOT,
        "repo_path": repo,
        "playbook": pb,
        "ledger": read_ledger(repo),
        "repo": read_repo(repo),
        "ci": read_ci(repo),
        "resources": {"skipped": True} if a.no_resources else read_resources(*a.heavy),
        "assist": read_assist(repo),
        "docs": read_docs(repo, docs_root),
        "main_session": MAIN_SESSION,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
