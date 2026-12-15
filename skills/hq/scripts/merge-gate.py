#!/usr/bin/env python3
"""归并前统一门禁：A、B、W、F 四个通道共用一个入口（SKILL.md 第 8 步“查漂移”）。

  merge-gate.py check --repo . --candidate <候选提交或分支> (--base <派发基线> | --worker-dir .hq/workers/<id>)
                      [--target <合并目标，如 hq/integration 或 origin/main>]
                      (--owns <写界,…> | --owns-file <文件> | --lock-file <锁表> --id <会话ID>)
                      [--protected <受保护路径,…>] [--worktree <任务工作区> | --ignore-worktree]
                      [--channel A|B|C|D|W|F|main]
                      [--allow-empty]
  merge-gate.py same --repo . --ref <要合入的分支> --sha <check 输出的 candidate>

check 做的事：
- 用派发基线和实际候选提交比较。候选变基到更新的目标上时（给了 --target），起点取目标与候选的共同基点，
  不把目标上别人的提交算进来；候选不在基线之上又没给 --target 是输入错误（退出码 2）。
- 枚举新增、删除、修改、改名（两端都列，两端都查写界），路径不转义、按 NUL 切分。
- 另列未提交和未跟踪项：--worktree 指定的任务工作区，或 --repo 的 HEAD 就是候选时它的工作区；
  写界外的算越界，写界内的只提醒（不在候选里，合不进去）。
- W：读 worker 目录（不进它的 worktree 跑 git）：commit.json 的 result 是 failed/blocked 时不能归并；
  committed 的提交必须就是候选；unowned_tracked（被改的归属外已跟踪文件）算越界；main_check.json 报告主工作区变了也算。
- F：写界取锁表里该会话的 writes + convergent，HQ 独占文件按受保护路径查（与 federated-locks.py audit 同一套匹配）。
- 测试文件被删、新增跳过标记（skip / xfail / only / Disabled …）只列进 review_flags 提示复核，不判失败。
- 一个文件都没审到默认失败（区间取错的样子）；确认是只读或无需改动的任务才加 --allow-empty。

same：归并前确认要合入的引用仍指向 check 审过的那个提交；变了就重新跑 check。

只读：不改仓库、不写文件。路径匹配、git 区间与工作区状态复用 federated-locks.py 的实现。
退出码：0 可以归并；1 有越界、没提交上、审到的不是这个提交或改动集为空；2 输入错误。
"""
import argparse
import importlib.util
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_locks():
    spec = importlib.util.spec_from_file_location("hq_federated_locks", os.path.join(HERE, "federated-locks.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fl = _load_locks()
die = fl.die

TEST_PATH_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec|specs)/|(^|/)test_[^/]*$|_test\.[A-Za-z0-9]+$|\.(test|spec)\.[A-Za-z0-9]+$|(^|/)[^/]*Tests?\.(java|kt|cs|swift)$")
SKIP_RE = re.compile(
    r"@pytest\.mark\.(skip|skipif|xfail)\b|\bpytest\.(skip|xfail)\(|@unittest\.(skip|skipIf|skipUnless|expectedFailure)\b"
    r"|\bself\.skipTest\(|\b(it|test|describe|context)\.(skip|only|todo)\(|\b(xit|xdescribe|xtest|fit|fdescribe)\("
    r"|@(Disabled|Ignore)\b|#\[ignore\]|\bt\.Skip(Now|f)?\(|\bskip:\s*true\b|\bmarkTestSkipped\(")


def git(repo, *args):
    rc, out, err = fl._git_bytes(repo, "-c", "core.quotePath=false", "-c", "core.fsmonitor=false", *args)
    return rc, out, err


def name_status(repo, start, end, renames):
    """[(status letter, [path(s)])] between two commits. With renames off, a rename is a D and an A."""
    flag = ["-M"] if renames else ["--no-renames"]
    rc, out, err = git(repo, "diff", "--name-status", "-z", *flag, start, end, "--")
    if rc != 0:
        die("git diff 失败: %s" % err, 2)
    fields = [x.decode("utf-8", "replace") for x in out.split(b"\0")]
    res, i = [], 0
    while i < len(fields):
        st = fields[i]
        i += 1
        if not st:
            continue
        n = 2 if st[0] in "RC" else 1
        res.append((st[0], fields[i:i + n]))
        i += n
    return res


def added_skip_lines(repo, start, end):
    """Added lines that carry a test-skip marker: [(file, line text)]."""
    rc, out, err = git(repo, "diff", "--no-renames", "--no-color", "--unified=0", start, end, "--")
    if rc != 0:
        die("git diff 失败: %s" % err, 2)
    found, cur = [], None
    for raw in out.decode("utf-8", "replace").splitlines():
        if raw.startswith("+++ "):
            p = raw[4:]
            cur = p[2:] if p.startswith("b/") else None
        elif raw.startswith("+") and not raw.startswith("+++") and cur and SKIP_RE.search(raw[1:]):
            found.append((cur, raw[1:].strip()[:160]))
    return found


def read_text(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return None


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            v = json.load(fh)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def scope_from_args(a):
    """(owns patterns, protected patterns, channel implied by the scope source)."""
    sources = sum(1 for x in (a.owns, a.owns_file, a.lock_file) if x is not None)
    if sources != 1:
        die("写界必须且只能给一种：--owns <写界,…>、--owns-file <文件> 或 --lock-file <锁表> --id <会话ID>", 2)
    protected = fl.parse_csv(a.protected) if a.protected else []
    try:
        protected = fl.norm_list(protected)
    except ValueError as e:
        die("--protected 有非法路径: %s" % e, 2)
    if a.lock_file is not None:
        if not a.id:
            die("--lock-file 要和 --id <会话ID> 一起给", 2)
        st = fl.load_state(a.lock_file)
        rec = st["locks"].get(a.id)
        if not rec:
            fl.lock_not_found(st, a.id, a.lock_file)
            sys.exit(2)
        owns = fl._record_paths("locks", a.id, rec, "writes") + fl._record_paths("locks", a.id, rec, "convergent")
        hq_ex, _conv = fl.effective_lists(st)
        return owns, fl.union(protected, hq_ex), "F"
    if a.owns is not None:
        raw = fl.parse_csv(a.owns)
    else:
        text = read_text(a.owns_file)
        if text is None:
            die("读不了 --owns-file %s" % a.owns_file, 2)
        raw = [x.strip() for x in re.split(r"[\n,]", text) if x.strip() and not x.strip().startswith("#")]
    try:
        owns = fl.norm_list(raw, strict=True)
    except ValueError as e:
        die("写界有非法路径: %s" % e, 2)
    if not owns:
        die("写界是空的：只读或无需改动的任务也要写它能碰的范围，再加 --allow-empty", 2)
    return owns, protected, None


def classify(files, owns, protected):
    out = []
    for f in files:
        if any(fl.matches_file(p, f, broad=True) for p in protected):
            out.append({"file": f, "reason": "protected"})
        elif not any(fl.matches_file(p, f) for p in owns):
            out.append({"file": f, "reason": "outside_scope"})
    return out


def worktree_status(repo, path, candidate):
    """Uncommitted items of a task worktree: it must belong to the same repository and stand on the candidate."""
    rc, out, _ = git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    rc2, out2, _ = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if rc != 0 or rc2 != 0 or os.path.realpath(out.decode().strip()) != os.path.realpath(out2.decode().strip()):
        return {"checked": False, "reason": "not_a_worktree_of_repo"}
    rc, out, _ = git(path, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    head = out.decode("ascii", "replace").strip()
    if head != candidate:
        return {"checked": False, "reason": "head_is_not_candidate", "head": head or None}
    rc, out, err = git(path, "-c", "status.renames=false", "-c", "core.hooksPath=/dev/null",
                       "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if rc != 0:
        die("git status 失败: %s" % err, 2)
    staged, unstaged, untracked = fl._parse_status_z(out)
    try:
        return {"checked": True, "path": path, "staged": sorted(fl.file_list(staged)),
                "unstaged": sorted(fl.file_list(unstaged)), "untracked": sorted(fl.file_list(untracked))}
    except ValueError as e:
        die("工作区里有非法路径: %s" % e, 2)


def cmd_check(a):
    repo = a.repo
    owns, protected, implied = scope_from_args(a)
    channel = a.channel or implied or ("W" if a.worker_dir else None)
    worker = None
    base_ref = a.base
    if a.worker_dir:
        if not os.path.isdir(a.worker_dir):
            die("worker 目录不存在: %s" % a.worker_dir, 2)
        commit = read_json(os.path.join(a.worker_dir, "commit.json"))
        ec = read_text(os.path.join(a.worker_dir, "exit_code"))
        worker = {"dir": a.worker_dir, "exit_code": int(ec) if ec and ec.lstrip("-").isdigit() else None,
                  "commit_result": (commit or {}).get("result"), "commit_sha": (commit or {}).get("sha"),
                  "worker_commits": (commit or {}).get("worker_commits"),
                  "main_workspace": read_json(os.path.join(a.worker_dir, "main_check.json"))}
        if base_ref is None:
            base_ref = read_text(os.path.join(a.worker_dir, "base_sha"))
    if not base_ref:
        die("缺派发基线：传 --base <派发时的基线提交>（W 不传时取 worker 目录里的 base_sha）", 2)
    base = fl._resolve_commit(repo, base_ref, "派发基线")
    cand = fl._resolve_commit(repo, a.candidate, "候选")
    target = fl._resolve_commit(repo, a.target, "目标") if a.target else None
    out = {"ok": False, "channel": channel, "base": base, "candidate": cand, "target": target, "rebased": False}
    warnings, hints, errors = [], [], []

    # the comparison start: the dispatch baseline, or the merge base once the candidate moved onto a newer target
    if fl._is_ancestor(repo, base, cand):
        start = base
        if target:
            mb = fl._merge_base(repo, target, cand)
            if mb != base and fl._is_ancestor(repo, base, mb):
                start, out["rebased"] = mb, True
    elif target:
        start, out["rebased"] = fl._merge_base(repo, target, cand), True
        warnings.append("候选不在派发基线 %s 之上（变基过或换了基线）：按目标与候选的共同基点 %s 审" % (base[:12], start[:12]))
    else:
        die("候选 %s 不在派发基线 %s 之上（变基到了别的提交上）：两点比较会把别人的提交算成这次的改动。"
            "加 --target <合并目标> 按共同基点审" % (a.candidate, base_ref), 2)
    out["start"] = start

    changes = {"added": [], "deleted": [], "modified": [], "type_changed": [], "renamed": []}
    files = []
    for st, paths in name_status(repo, start, cand, renames=False):
        key = {"A": "added", "D": "deleted", "M": "modified", "T": "type_changed"}.get(st, "modified")
        changes[key] += paths
        files += paths
    for st, paths in name_status(repo, start, cand, renames=True):
        if st == "R" and len(paths) == 2:
            changes["renamed"].append({"from": paths[0], "to": paths[1]})
    try:
        files = fl.file_list(files)
    except ValueError as e:
        die("改动里有非法路径: %s" % e, 2)
    for k in ("added", "deleted", "modified", "type_changed"):
        changes[k] = sorted(changes[k])
    out["changes"], out["files"] = changes, sorted(files)
    violations = [dict(v, state="committed") for v in classify(out["files"], owns, protected)]

    # uncommitted / untracked items
    if a.ignore_worktree:
        wt = {"checked": False, "reason": "ignored"}
    elif a.worktree:
        wt = worktree_status(repo, a.worktree, cand)
        if not wt["checked"]:
            errors.append("worktree_head_mismatch" if wt["reason"] == "head_is_not_candidate" else "worktree_unusable")
            hints.append("--worktree 的 HEAD 不是要审的候选（%s）：worker 之后又提交过，按最新提交重审；"
                         "或者它不是本仓库的工作区" % (wt.get("head") or "读不到")[:12])
    else:
        wt = fl._worktree_state(repo, cand)
        if wt.get("checked"):
            wt = {"checked": True, "path": repo, "staged": sorted(wt["staged"]), "unstaged": sorted(wt["unstaged"]),
                  "untracked": sorted(wt["untracked"])}
        elif worker is None:
            wt = dict(wt, note="--repo 的 HEAD 不是候选，工作区不属于这个任务：任务工作区用 --worktree 指定")
    if wt.get("checked"):
        pending_in_scope = 0
        for state in ("staged", "unstaged", "untracked"):
            vs = classify(wt[state], owns, protected)
            violations += [dict(v, state=state) for v in vs]
            pending_in_scope += len(wt[state]) - len(vs)
        if pending_in_scope:
            warnings.append("任务工作区还有 %d 项写界内的未提交改动，不在候选提交里，合不进去：要的就提交后重审" % pending_in_scope)
    out["uncommitted"] = wt

    if worker is not None:
        cr = worker["commit_result"]
        if cr in ("failed", "blocked"):
            errors.append("commit_failed" if cr == "failed" else "commit_blocked")
            hints.append("代提交%s：改动没提交上，不算交付；看 status 的 commit.detail，处理后 cli-worker.sh commit --id <id> 重试"
                         % ("失败" if cr == "failed" else "被拦"))
        elif cr == "committed" and worker["commit_sha"] and worker["commit_sha"] != cand:
            errors.append("candidate_mismatch")
            hints.append("worker 代提交的是 %s，要审的候选是 %s：审 worker 的那个提交" % (worker["commit_sha"][:12], cand[:12]))
        elif cr is None:
            warnings.append("worker 目录里没有代提交结果（commit.json）：确认 worker 已结束、改动已提交")
        commit = read_json(os.path.join(a.worker_dir, "commit.json")) or {}
        for f in commit.get("unowned_tracked") or []:
            if isinstance(f, str) and not any(v["file"] == f and v["state"] == "worker_unowned" for v in violations):
                violations.append({"file": f, "reason": "outside_scope", "state": "worker_unowned"})
        stray = [f for f in commit.get("unowned") or [] if f not in (commit.get("unowned_tracked") or [])]
        if stray:
            warnings.append("worker 工作区里还有 %d 个归属外的未跟踪路径没提交（见 commit.unowned），不会合入" % len(stray))
        mw = worker["main_workspace"]
        if isinstance(mw, dict) and mw.get("changed"):
            errors.append("main_workspace_changed")
            hints.append("无沙箱 worker 运行期间主工作区变了（见 status 的 main_workspace），先核对再归并")
        if worker["exit_code"] not in (None, 0):
            warnings.append("worker 进程退出码 %s：进程退出不等于交付，按交付格式和验证证据判断" % worker["exit_code"])

    flags = [{"kind": "test_deleted", "file": f} for f in changes["deleted"] if TEST_PATH_RE.search(f)]
    for f, line in added_skip_lines(repo, start, cand):
        flags.append({"kind": "skip_added", "file": f, "line": line})
    out["review_flags"] = flags
    if flags:
        warnings.append("有 %d 处删测试或新增跳过标记，只提示复核（确认是有意的，并写进审核记录）" % len(flags))

    if not out["files"] and not a.allow_empty:
        errors.append("empty_change_set")
        hints.append("一个文件都没审到：候选已在目标里（合并之后才审？）、区间取错，或者 worker 没提交。"
                     "确认是只读或无需改动的任务，才加 --allow-empty")
    out["violations"] = violations
    if errors:
        out["error"] = errors[0]
        if len(errors) > 1:
            out["errors"] = errors
    if worker is not None:
        out["worker"] = worker
    if violations and not target:
        hints.append("候选若变基到过更新的目标上，越界文件可能来自目标上别人的提交：加 --target <合并目标> 按共同基点重审。")
    if violations:
        hints.append("越界的文件：写界内的提交进去、写界外的撤回或移走，再重审；确需扩大写界先更新归属再审")
    if warnings:
        out["warnings"] = warnings
    if hints:
        out["hint"] = " ".join(hints)
    out["ok"] = not violations and not errors
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


def cmd_same(a):
    want = (a.sha or "").strip()
    if not re.match(r"^[0-9a-f]{40,64}$", want):
        die("--sha 要写 check 输出的完整 candidate", 2)
    rc, out, err = fl._git_bytes(a.repo, "rev-parse", "--verify", "--quiet", a.ref + "^{commit}") if a.ref and not a.ref.startswith("-") else (1, b"", "")
    actual = out.decode("ascii", "replace").strip() or None
    if rc != 0:
        die("解析不了 %s：%s" % (a.ref, err or "没有这个引用（远程分支先 git fetch）"), 2)
    res = {"ok": actual == want, "ref": a.ref, "expected": want, "actual": actual}
    if not res["ok"]:
        res["hint"] = "%s 现在指向 %s，不是审过的 %s：不要合入，按新提交重新跑 check（必要时重新审核）" % (a.ref, actual[:12], want[:12])
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="归并前统一门禁（A、B、W、F 共用）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("check", help="审候选提交：区间、增删改名、未提交项、写界与归属、删测试与跳过标记")
    s.add_argument("--repo", default=".")
    s.add_argument("--candidate", required=True, help="要审的候选提交或分支（B 先 git fetch 再写 origin/hq/<id>）")
    s.add_argument("--base", help="派发基线（派发时记下的提交）；W 不传时取 worker 目录里的 base_sha")
    s.add_argument("--target", help="合并目标；候选变基到它上面时按共同基点审")
    s.add_argument("--owns", help="写界（归属文件），逗号分隔，可用通配")
    s.add_argument("--owns-file", help="写界清单文件，每行一个或逗号分隔")
    s.add_argument("--lock-file", help="F 通道：联邦锁表")
    s.add_argument("--id", help="F 通道：会话 ID")
    s.add_argument("--protected", help="受保护路径（如台账、锁表、看板），写界内也不许改，逗号分隔")
    s.add_argument("--worktree", help="任务工作区（A 通道的 worktree）：查它的未提交和未跟踪项")
    s.add_argument("--ignore-worktree", action="store_true",
                   help="不看 --repo 的工作区（HQ 自己的检出，候选已在目标上时它没提交的台账、看板改动不属于候选）")
    s.add_argument("--worker-dir", help="W 通道：.hq/workers/<id>，读代提交结果和基线，不进它的 worktree")
    s.add_argument("--channel", choices=["A", "B", "C", "D", "W", "F", "main"])
    s.add_argument("--allow-empty", action="store_true", help="没有改动也算通过：只用于已确认的只读或无需改动任务")
    s = sub.add_parser("same", help="归并前确认引用仍指向审过的提交")
    s.add_argument("--repo", default=".")
    s.add_argument("--ref", required=True)
    s.add_argument("--sha", required=True)
    a = ap.parse_args(argv)
    return cmd_check(a) if a.cmd == "check" else cmd_same(a)


if __name__ == "__main__":
    sys.exit(main())
