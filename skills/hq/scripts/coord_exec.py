#!/usr/bin/env python3
"""协同分支的 git 读写层，也是执行端用的小工具。只用标准库，单文件可独立运行。

发布任务时，这个文件原样放进协同分支的 tools/，执行端从那里取出来运行（它可能没装 hq）：

  python3 -I exec.py start  --task <pack>/<会话ID>/a<N> --claim <K> [--branch hq/dispatch] [--remote origin] [--repo .]
                            [--executor <工具>] [--model <模型>] [--depth <思考深度>] [--code-branch <实际推送的分支>]
  python3 -I exec.py beat   --task … --claim <K> [--step 2/4] [--review-round <第几轮自审>] [--background [--every 10] [--for 240]]
                            报进展：只写时间、第几步和第几轮自审。--background 在后台定时报“还活着”，交付、取消后自己结束
  python3 -I exec.py result --task … --claim <K> --status DONE|PARTIAL --done T-1,T-2 [--remaining "T-3：中断点"]
                            --base <OLD> --candidate <NEW> [--review …] [--ci …] [--cleanup …] [--risks …]
                            [--minutes <N>] [--code-branch …] [--note-file <说明.md>] …
  python3 -I exec.py fail   --task … --claim <K> --reason blocked|aborted|timeout|paused --note "<一句话>"

写入只新增自己的文件，不碰当前分支、索引和工作区，不强推。协同分支推不上去时，把记录写进代码分支上一个不改文件的空提交；
还不行就打印【HQ 同步汇报卡片】，请用户贴回。
退出码：0 写成功（含重复执行）；1 不该继续（别的会话已开工、任务已取消或已有结论）；2 参数或内容不合格；3 网络或权限原因没写上。
"""
import argparse
import datetime
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time

SCHEMA = 1
DEFAULT_BRANCH = "hq/dispatch"
TS_FMT = "%Y-%m-%dT%H:%M:%SZ"
ZERO = "0" * 40
MAX_TRIES = 8
MAX_FILE = 512 * 1024
FALLBACK_TAG = "HQ-Dispatch-Record: "
NOT_PROVIDED = "未提供"

ID_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
SHA_RE = re.compile(r"\A[0-9a-f]{40}(?:[0-9a-f]{24})?\Z")
BRANCH_RE = re.compile(r"\A(?!-)[A-Za-z0-9._/-]{1,200}\Z")
TASK_REF_RE = re.compile(r"\A([A-Za-z0-9][A-Za-z0-9._-]{0,63})/([A-Za-z0-9][A-Za-z0-9._-]{0,63})/a([1-9][0-9]{0,2})\Z")

# 误报极少的密钥形状：命中就拒绝写入
SECRET_RULES = (
    ("私钥", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
    ("GitHub 令牌", re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("模型平台密钥", re.compile(r"\bsk-(?:ant-|proj-|or-)?[A-Za-z0-9_-]{24,}")),
    ("AWS 密钥", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("Google 密钥", re.compile(r"\bAIza[A-Za-z0-9_-]{35}\b|\bya29\.[A-Za-z0-9_-]{20,}")),
    ("Slack 令牌", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}")),
    ("网址里的账号密码", re.compile(r"\b[a-z][a-z0-9+.-]*://[^/\s:@<>]+:[^/\s@<>]{6,}@")),
)
# 可能是密钥，也可能只是说明文字：只提醒
SECRET_HINTS = re.compile(
    r"(?i)\b(?:password|passwd|secret|token|api[_-]?key|authorization)\b\s*[:=]\s*[\"']?(?:bearer\s+)?(?!<|\$|\{|xxx|\*)[^\s\"']{8,}")
DENIED_RE = re.compile(r"(?i)denied|forbidden|\b403\b|protected|not allowed|read[- ]only|declined|not permitted|"
                       r"unauthori[sz]ed|authentication failed|unexpected disconnect|repository rule")


class CoordError(Exception):
    """A refusal or failure with a machine-readable code; exit_code is what a CLI should return."""

    def __init__(self, code, msg, exit_code=1, **detail):
        super().__init__(msg)
        self.code, self.exit_code, self.detail = code, exit_code, detail


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime(TS_FMT)


def parse_ts(raw):
    try:
        return datetime.datetime.strptime(raw, TS_FMT).replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        return None


def find_secrets(text):
    return [name for name, rx in SECRET_RULES if rx.search(text or "")]


def scrub(text):
    """Text safe to print or store: secrets and URL credentials are blanked."""
    text = re.sub(r"(\b[a-z][a-z0-9+.-]*://)[^/\s@]+@", r"\1", text or "")
    for _name, rx in SECRET_RULES:
        text = rx.sub("[已隐藏]", text)
    return text


def dump(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


class Coord:
    """The coordination branch of one repository, read and written without touching the user's checkout."""

    def __init__(self, repo=".", remote="origin", branch=DEFAULT_BRANCH):
        if not BRANCH_RE.match(branch) or ".." in branch or not BRANCH_RE.match(remote):
            raise CoordError("bad_branch", "协同分支名或远程名不合法: %r %r" % (branch, remote), 2)
        self.repo, self.remote, self.branch = repo, remote, branch
        self.ref = "refs/heads/" + branch
        self.track = "refs/remotes/%s/%s" % (remote, branch)
        self.heads = {}
        rc, out, _ = self.git("rev-parse", "--git-common-dir")
        if rc != 0:
            raise CoordError("not_git", "不在 git 仓库里: %s" % os.path.abspath(repo), 2)
        self.common_dir = os.path.join(os.path.abspath(repo), out.decode("utf-8", "replace").strip())
        self.basis = {"branch": branch, "commit": None, "fetched_at": None, "stale": False}
        if self.git("check-ref-format", self.ref)[0] != 0:
            raise CoordError("bad_branch", "协同分支名不合法: %r" % branch, 2)

    # ---------- git ----------
    def git(self, *args, **kw):
        """(rc, stdout bytes, stderr text). Never prompts; optional locks off so nothing in the checkout is rewritten."""
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
        env.update(kw.get("env") or {})
        try:
            p = subprocess.run(["git", "-C", self.repo, "-c", "core.quotePath=false", "-c", "gc.auto=0"] + list(args),
                               input=kw.get("input"), stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                               timeout=kw.get("timeout", 120), stdin=None if "input" in kw else subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return 124, b"", "git %s 超时" % args[0]
        except OSError as e:
            return 127, b"", str(e)
        return p.returncode, p.stdout, scrub(p.stderr.decode("utf-8", "replace")).strip()

    def out(self, *args, **kw):
        rc, out, err = self.git(*args, **kw)
        if rc != 0:
            raise CoordError("git_failed", "git %s 失败: %s" % (args[0], err or rc), 3)
        return out.decode("utf-8", "replace").strip()

    def rev(self, ref):
        rc, out, _ = self.git("rev-parse", "--verify", "--quiet", ref + "^{commit}")
        return out.decode().strip() if rc == 0 else None

    def is_ancestor(self, older, newer):
        return self.git("merge-base", "--is-ancestor", older, newer)[0] == 0

    def _net(self, what, fn):
        """Run a read-only network call a few times; a flaky line is common, a wrong answer is not an option."""
        err = ""
        for i in range(3):
            if i:
                time.sleep(_pause(i))
            ok, val = fn()
            if ok:
                return val
            err = val
        raise CoordError("fetch_failed", "取不到远端 %s 的最新状态（%s）: %s" % (self.remote, what, err[-300:]), 3)

    def ls_remote(self, *patterns):
        def call():
            rc, out, err = self.git("ls-remote", self.remote, *patterns, timeout=60)
            if rc != 0:
                return False, err or "ls-remote 退出码 %s" % rc
            heads = {}
            for line in out.decode("utf-8", "replace").splitlines():
                sha, _, ref = line.partition("\t")
                if ref.startswith("refs/heads/"):
                    heads[ref[len("refs/heads/"):]] = sha
            return True, heads
        return self._net("ls-remote", call)

    def fetch_refs(self, *specs):
        def call():
            rc, _, err = self.git("fetch", "-q", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
                                  self.remote, *specs, timeout=300)
            return rc == 0, err or "fetch 退出码 %s" % rc
        self._net("fetch", call)

    def refresh(self):
        """Fetch only the coordination branch; the tip, or None when it does not exist yet. Also remembers hq/* heads."""
        self.heads = self.ls_remote(self.ref, "refs/heads/hq/*")
        tip = self.heads.get(self.branch)
        old, redo = self.rev(self.track), "git update-ref -d %s，并删除 %s" % (self.track, self._cache_file())
        if not old:                  # git fetch --prune 会删掉跟踪引用；自己记的那份还在
            seen = self._last_seen()
            old = seen if tip is None else self.rev(seen) if seen else None
        if tip is None:
            if old:
                raise CoordError("history_rewritten", "协同分支 %s 以前有（%s），现在远端没有了：先查清是谁删的；确认是有意删掉的，"
                                 "运行 %s，再试" % (self.branch, old[:12], redo), 3)
            self._note_fetch(None)
            return None
        if tip != self.rev(self.track):
            self.fetch_refs("+%s:%s" % (self.ref, self.track))
            new = self.rev(self.track)
            if old and new and not self.is_ancestor(old, new):
                self.git("update-ref", self.track, old)
                raise CoordError("history_rewritten", "协同分支 %s 的历史被改写过（原来的 %s 不在 %s 里）：先查清是谁做的；"
                                 "确认是有意删掉重建的，运行 %s，再试" % (self.branch, old[:12], new[:12], redo), 3)
            tip = new
        self._note_fetch(tip)
        return tip

    def _cache_file(self):
        return os.path.join(self.common_dir, "hq-dispatch", (self.remote + "%" + self.branch).replace("/", "%") + ".json")

    def _last_seen(self):
        try:
            with open(self._cache_file(), encoding="utf-8") as fh:
                sha = json.load(fh).get("commit")
            return sha if isinstance(sha, str) and SHA_RE.match(sha) else None
        except (OSError, AttributeError, ValueError):
            return None

    def _note_fetch(self, tip):
        self.basis = {"branch": self.branch, "commit": tip, "fetched_at": now_utc(), "stale": False}
        path = self._cache_file()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".%d" % os.getpid(), "w", encoding="utf-8") as fh:
                json.dump(self.basis, fh)
            os.replace(path + ".%d" % os.getpid(), path)
        except (OSError, TypeError):
            pass

    def cached(self):
        """The last fetched tip without the network, marked stale (status queries only)."""
        try:
            with open(self._cache_file(), encoding="utf-8") as fh:
                at = json.load(fh).get("fetched_at")
        except (OSError, TypeError, ValueError):
            at = None
        tip = self.rev(self.track)
        self.basis = {"branch": self.branch, "commit": tip, "fetched_at": at, "stale": True}
        return tip

    # ---------- reading ----------
    def tree(self, commit):
        """{path: (mode, blob)} of a commit."""
        rc, out, err = self.git("ls-tree", "-r", "-z", commit)
        if rc != 0:
            raise CoordError("git_failed", "读不了协同分支的文件清单: %s" % err, 3)
        res = {}
        for item in out.split(b"\0"):
            if item:
                meta, _, name = item.partition(b"\t")
                mode, _typ, blob = meta.decode().split()
                res[name.decode("utf-8", "replace")] = (mode, blob)
        return res

    def blobs(self, shas):
        """{sha: bytes}; objects over MAX_FILE come back as None."""
        shas = list(dict.fromkeys(shas))
        if not shas:
            return {}
        rc, out, err = self.git("cat-file", "--batch", input=("\n".join(shas) + "\n").encode())
        if rc != 0:
            raise CoordError("git_failed", "读不了协同分支的内容: %s" % err, 3)
        res, i = {}, 0
        for sha in shas:
            nl = out.index(b"\n", i)
            head = out[i:nl].split()
            i = nl + 1
            if len(head) != 3:
                res[sha] = None
                continue
            size = int(head[2])
            res[sha] = out[i:i + size] if size <= MAX_FILE else None
            i += size + 1
        return res

    def read_json(self, commit, path):
        rc, out, _ = self.git("cat-file", "blob", "%s:%s" % (commit, path))
        if rc != 0:
            return None
        try:
            v = json.loads(out.decode("utf-8"))
            return v if isinstance(v, dict) else None
        except ValueError:
            return None

    # ---------- writing ----------
    def identity(self):
        args = ("-c", "user.useConfigOnly=true", "var")
        if self.git(*args, "GIT_AUTHOR_IDENT")[0] == 0 and self.git(*args, "GIT_COMMITTER_IDENT")[0] == 0:
            return {}
        return {"GIT_AUTHOR_NAME": "hq-orchestrator", "GIT_AUTHOR_EMAIL": "hq@localhost",
                "GIT_COMMITTER_NAME": "hq-orchestrator", "GIT_COMMITTER_EMAIL": "hq@localhost"}

    def commit(self, parent, changes, message):
        """commit-tree on top of `parent` with {path: bytes | (mode, blob) | None (delete)}, through a throwaway index."""
        fd, idx = tempfile.mkstemp(prefix="hq-coord-")
        os.close(fd)
        os.unlink(idx)
        env = dict(self.identity(), GIT_INDEX_FILE=idx)
        try:
            self.out("read-tree", *([parent] if parent else ["--empty"]), env=env)
            lines = []
            for path, val in changes.items():
                if val is None:
                    lines.append("0 %s\t%s" % (ZERO, path))
                    continue
                if isinstance(val, tuple):
                    mode, blob = val
                else:
                    mode, blob = "100644", self.out("hash-object", "-w", "--stdin", input=val)
                lines.append("%s %s\t%s" % (mode, blob, path))
            self.out("update-index", "-z", "--index-info", env=env, input=("\0".join(lines) + "\0").encode("utf-8"))
            tree = self.out("write-tree", env=env)
            return self.out("commit-tree", tree, *(["-p", parent] if parent else []), env=env, input=message.encode("utf-8"))
        finally:
            for p in (idx, idx + ".lock"):
                if os.path.exists(p):
                    os.unlink(p)

    def push(self, sha, parent):
        """'ok' or 'moved' (someone else pushed first). Raises when neither is certain. Never forces."""
        err = ""
        for i in range(3):
            if i:
                time.sleep(_pause(i))
            # --no-verify：只推任务记录，不触发用户仓库里给代码用的 pre-push 钩子
            rc, _, err = self.git("push", "-q", "--no-verify", self.remote, "%s:%s" % (sha, self.ref), timeout=180)
            if rc == 0:
                self.git("update-ref", self.track, sha, *([parent] if parent else []))
                self._note_fetch(sha)
                return "ok"
            try:                      # the line may have dropped after the server took the push: look, do not guess
                tip = self.refresh()
            except CoordError as e:
                if e.code == "history_rewritten":
                    raise
                raise CoordError("push_unknown", "推送协同分支时断线，查不到远端有没有收到: %s" % err[-300:], 3, commit=sha)
            if tip and self.is_ancestor(sha, tip):
                return "ok"
            if tip != parent:
                return "moved"
            if DENIED_RE.search(err):
                break
        raise CoordError("push_denied" if DENIED_RE.search(err) else "push_failed",
                         "推不上协同分支 %s: %s" % (self.branch, err[-300:]), 3)

    def transact(self, build, message):
        """Fetch, let build(tip) check the newest state and return {path: content}, push; start over when someone was first.
        build raises CoordError to refuse and returns {} / None when there is nothing left to write."""
        for i in range(MAX_TRIES):
            if i:
                time.sleep(_pause(min(i, 4)) * random.random())
            tip = self.refresh()
            changes = build(tip)
            if not changes:
                return tip
            sha = self.commit(tip, changes, message() if callable(message) else message)
            if self.push(sha, tip) == "ok":
                return sha
        raise CoordError("too_many_conflicts", "协同分支一直有别人在写，试了 %d 次没推上去，稍后再试" % MAX_TRIES, 3)

    # ---------- records on the code branch (executors that cannot push the coordination branch) ----------
    def fallback_records(self, tip):
        """Records carried by the empty commits at the tip of a code branch, and the commit below them."""
        recs, cur = [], tip
        for _ in range(10):
            rc, out, _ = self.git("show", "-s", "--format=%T%x00%P%x00%B", cur)
            if rc != 0:
                break
            tree, parents, body = (out.decode("utf-8", "replace").split("\0") + ["", ""])[:3]
            line = next((x for x in body.splitlines() if x.startswith(FALLBACK_TAG)), None)
            parents = parents.split()
            if not line or len(parents) != 1 or self.out("rev-parse", parents[0] + "^{tree}") != tree:
                break
            try:
                rec = json.loads(line[len(FALLBACK_TAG):])
            except ValueError:
                break
            if isinstance(rec, dict):
                recs.append(rec)
            cur = parents[0]
        return recs, cur


def _pause(i):
    return float(os.environ.get("HQ_COORD_PAUSE", "1")) * (2 ** (i - 1))


# ---------- executor commands ----------

def attempt_dir(ref):
    m = TASK_REF_RE.match(ref or "")
    if not m:
        raise CoordError("bad_task", "--task 要写成 <pack>/<会话ID>/a<N>: %r" % ref, 2)
    return m.group(1), m.group(2), int(m.group(3)), "packs/%s/%s/a%s/" % m.groups()


def card(rec, sid):
    """The manual card for a record that could not be pushed anywhere."""
    if rec["kind"] == "result" and rec["status"] == "FAILED":
        return "\n".join(["【HQ 释放锁报备】", "会话ID: %s" % sid, "原因: %s" % rec["reason"],
                          "远端分支状态: %s" % ("已推送至 " + rec["code_branch"] if rec.get("candidate") else "未推送"),
                          "说明: %s" % rec["note"]])
    g = lambda k: rec.get(k) or NOT_PROVIDED
    return "\n".join([
        "【HQ 同步汇报卡片】", "会话ID: %s" % sid, "收口状态: %s" % rec["status"],
        "完成任务: %s" % (", ".join(rec["done"]) or "none"), "未完成任务: %s" % rec["remaining"],
        "目标分支与提交: %s @ %s..%s（实际推送的分支：%s）" % (g("target"), g("base"), g("candidate"), g("code_branch")),
        "改动文件数与摘要: %s" % g("diff_stat"), "独立只读审查: %s" % g("review"), "本地CI验证: %s" % g("ci"),
        "清理状态: %s" % g("cleanup"), "衍生/遗留风险: %s" % g("risks"), "执行端: %s" % g("executor"),
        "执行模型: %s / %s" % (rec.get("model") or "unknown", rec.get("effort") or "unknown"),
        "用时: %s" % (rec["minutes"] if rec.get("minutes") is not None else NOT_PROVIDED)])


def own_branch(co, a):
    """The code branch of this attempt as published; attempts before 0.30 did not say and all used hq/<id>."""
    _pack, sid, _n, d = attempt_dir(a.task)
    tip = co.rev(co.track)
    br = ((co.read_json(tip, d + "attempt.json") if tip else None) or {}).get("code_branch")
    return br if isinstance(br, str) and BRANCH_RE.match(br) else "hq/" + sid


def check_open(co, a, tip):
    """The branch's files at `tip`, after making sure that this claim may still write to its attempt."""
    pack, sid, n, d = attempt_dir(a.task)
    if tip is None:
        raise CoordError("no_branch", "远端没有协同分支 %s" % co.branch, 1)
    have = co.tree(tip)
    if d + "attempt.json" not in have:
        raise CoordError("no_task", "协同分支上没有 %s（可能已归档或取消），停下，不要改任何文件" % a.task, 1)
    for p, why in (("packs/%s/%s/cancel.json" % (pack, sid), "任务已取消"), ("packs/%s/%s/discard.json" % (pack, sid), "任务已作废"),
                   (d + "verdict.json", "这次尝试已有验收结论"),
                   ("packs/%s/%s/a%d/attempt.json" % (pack, sid, n + 1), "任务已进入下一次尝试")):
        if p in have:
            raise CoordError("closed", "%s：停下，不要继续" % why, 1)
    started = co.read_json(tip, d + "start.json")
    if started and started.get("claim") != a.claim:
        raise CoordError("other_session", "另一个会话（认领号 %s）已经在做这个任务：停下，不要改文件、不要推送" % started.get("claim"), 1)
    return have


def put_record(co, a, rec, extra=None):
    """Create this executor's own file once. Returns how it was delivered: branch | code_branch."""
    _pack, sid, n, d = attempt_dir(a.task)
    name = "start.json" if rec["kind"] == "start" else "result.json"
    text = json.dumps(rec, ensure_ascii=False) + json.dumps({k: v.decode() for k, v in (extra or {}).items()}, ensure_ascii=False)
    hit = find_secrets(text)
    if hit:
        raise CoordError("secret", "内容里有像密钥的文字（%s），没有写入：删掉后重试" % "、".join(hit), 2)

    def build(tip):
        have = check_open(co, a, tip)
        old = co.read_json(tip, d + name)
        if old:
            same = {k: v for k, v in old.items() if not k.endswith("_at") and k != "minutes"} == \
                   {k: v for k, v in rec.items() if not k.endswith("_at") and k != "minutes"}
            if rec["kind"] == "start" and a.claim == 0 and old.get("session") != rec["session"]:
                raise CoordError("other_session", "另一个会话已经在做这个任务：停下，不要改文件、不要推送", 1)
            if rec["kind"] == "start" or same:
                return {}
            raise CoordError("exists", "这次尝试已经交过结果，不能覆盖；要改请等 HQ 返工", 1)
        if d + name in have:
            raise CoordError("exists", "%s 已存在但读不了，不覆盖" % name, 1)
        if rec["kind"] == "result" and d + "start.json" not in have:
            files = {d + "start.json": dump(start_record(co, a, sid, n))}
        else:
            files = {}
        files[d + name] = dump(rec)
        files.update({d + k: v for k, v in (extra or {}).items()})
        return files

    try:
        sha = co.transact(build, "%s: %s\n\nHQ-Actor: executor:%s" % ("开工" if rec["kind"] == "start" else "交付", a.task, sid))
        return {"ok": True, "via": "branch", "commit": sha}
    except CoordError as e:
        if e.code not in ("push_denied", "push_failed", "push_unknown"):
            raise
        why = str(e)
    # 退路：代码分支上的空提交（不改文件，审计区间不受影响）
    br = rec["code_branch"]
    head = rec.get("candidate") or co.rev("HEAD")
    try:
        cur = co.ls_remote("refs/heads/" + br).get(br)
        if cur:
            co.fetch_refs("+refs/heads/%s:refs/hq/fallback/%s" % (br, sid))
            if co.is_ancestor(head, cur):
                head = cur
        tree = co.out("rev-parse", head + "^{tree}")
        body = "chore: 任务记录 %s（空提交）\n\n%s%s\n" % (a.task, FALLBACK_TAG, json.dumps(rec, ensure_ascii=False, sort_keys=True))
        sha = co.out("commit-tree", tree, "-p", head, env=co.identity(), input=body.encode("utf-8"))
        rc, _, err = co.git("push", "-q", "--no-verify", co.remote, "%s:refs/heads/%s" % (sha, br), timeout=180)
        if rc == 0:
            return {"ok": True, "via": "code_branch", "branch": br, "commit": sha, "why": why,
                    "next": "远端 %s 多了一个空提交：之后推代码前先 git fetch %s %s && git merge --no-edit FETCH_HEAD，不要变基"
                            % (br, co.remote, br)}
        why += "；代码分支也推不了: " + err[-200:]
    except CoordError as e:
        why += "；" + str(e)
    if rec["kind"] == "start":
        raise CoordError("start_not_written", "开工标记写不上（%s）。可以继续做任务，收尾时按提示输出卡片" % why, 3)
    print("协同分支和代码分支都写不上。把下面这张卡片作为最后一条消息原样输出，由用户贴回：\n\n%s\n" % card(rec, sid))
    raise CoordError("not_written", why, 3)


def start_record(co, a, sid, n):
    return {"schema": SCHEMA, "kind": "start", "id": sid, "attempt": n, "claim": a.claim, "started_at": now_utc(),
            "executor": a.executor or "", "model": a.model or "", "effort": a.depth or "",
            "code_branch": a.code_branch or own_branch(co, a)}


def session_id(co, sid, n):
    """Random id of this executor, kept in the clone's git directory, so that running `start` again is not taken for a second session."""
    path = os.path.join(co.common_dir, "hq-dispatch", "session-%s-a%d" % (sid, n))
    try:
        with open(path, encoding="utf-8") as fh:
            v = fh.read().strip()
        if ID_RE.match(v):
            return v
    except OSError:
        pass
    v = "x%016x" % random.SystemRandom().getrandbits(64)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(v)
    except OSError:
        pass
    return v


def cmd_start(co, a):
    _p, sid, n, _d = attempt_dir(a.task)
    return put_record(co, a, dict(start_record(co, a, sid, n), session=session_id(co, sid, n)))


def cmd_result(co, a):
    pack, sid, n, d = attempt_dir(a.task)
    done = [x.strip() for x in re.split(r"[,，]", a.done or "") if x.strip() and x.strip().lower() != "none"]
    remaining = (a.remaining or "none").strip()
    if a.status == "DONE" and remaining.lower() not in ("none", "无"):
        raise CoordError("conflict", "收口状态是 DONE，未完成任务却不为空：没做完用 --status PARTIAL", 2)
    if a.status == "PARTIAL" and remaining.lower() in ("none", "无"):
        raise CoordError("conflict", "收口状态是 PARTIAL，要用 --remaining 写明没完成的任务和中断点", 2)
    cand, base = co.rev(a.candidate or "HEAD"), co.rev(a.base) if a.base else None
    if not cand or not base:
        raise CoordError("bad_commit", "--base / --candidate 不是本地能找到的提交", 2)
    br = a.code_branch or own_branch(co, a)
    if not BRANCH_RE.match(br):
        raise CoordError("bad_branch", "--code-branch 不合法: %r" % br, 2)
    heads = co.ls_remote("refs/heads/" + br)
    if br not in heads:
        raise CoordError("not_pushed", "远端没有代码分支 %s：先 git push %s HEAD:refs/heads/%s" % (br, co.remote, br), 2)
    if heads[br] != cand:
        co.fetch_refs("+refs/heads/%s:refs/hq/fallback/%s" % (br, sid))
        if co.fallback_records(heads[br])[1] != cand:
            raise CoordError("not_pushed", "远端 %s 是 %s，候选提交是 %s：先把候选推上去" % (br, heads[br][:12], cand[:12]), 2)
    tip = co.rev(co.track)
    att = (co.read_json(tip, d + "attempt.json") if tip else None) or {}
    started = (co.read_json(tip, d + "start.json") if tip else None) or {}
    minutes = a.minutes
    if minutes is None and parse_ts(started.get("started_at")):
        minutes = round((parse_ts(now_utc()) - parse_ts(started["started_at"])).total_seconds() / 60.0, 1)
    stat = co.out("diff", "--no-renames", "--shortstat", base, cand) or "0 files changed"
    rec = {"schema": SCHEMA, "kind": "result", "id": sid, "attempt": n, "claim": a.claim, "status": a.status,
           "done": done, "remaining": remaining, "target": att.get("target") or "", "base": base, "candidate": cand,
           "code_branch": br, "diff_stat": stat, "review": a.review or "未独立审查", "ci": a.ci or NOT_PROVIDED,
           "cleanup": a.cleanup or NOT_PROVIDED, "risks": a.risks or NOT_PROVIDED, "executor": a.executor or "",
           "model": a.model or "", "effort": a.depth or "", "minutes": minutes, "finished_at": now_utc()}
    extra = {}
    if a.note_file:
        try:
            with open(a.note_file, "rb") as fh:
                note = fh.read(MAX_FILE + 1)
            note.decode("utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise CoordError("bad_note", "读不了 --note-file: %s" % e, 2)
        if len(note) > MAX_FILE:
            raise CoordError("bad_note", "--note-file 超过 %d KB" % (MAX_FILE // 1024), 2)
        extra["result.md"] = note
    return put_record(co, a, rec, extra)


def cmd_fail(co, a):
    _p, sid, n, _d = attempt_dir(a.task)
    note = " ".join((a.note or "").split())[:500]
    if not note:
        raise CoordError("bad_note", "--note 要写一句话：卡在哪、缺什么", 2)
    rec = {"schema": SCHEMA, "kind": "result", "id": sid, "attempt": n, "claim": a.claim, "status": "FAILED",
           "reason": a.reason, "note": note, "code_branch": a.code_branch or own_branch(co, a), "executor": a.executor or "",
           "model": a.model or "", "effort": a.depth or "", "finished_at": now_utc()}
    return put_record(co, a, rec)


def put_beat(co, a, step=None, auto=False):
    """Say "still here" and which step it is on. Numbers and times only: the repository may be public.
    `auto` counts beats sent by a timer: two of them prove that this environment lets a timer run."""
    _p, sid, n, d = attempt_dir(a.task)

    def build(tip):
        have = check_open(co, a, tip)
        if d + "start.json" not in have:
            raise CoordError("not_started", "还没有登记开工，先运行 start", 1)
        if d + "result.json" in have:
            raise CoordError("closed", "已经交付，不用再报进展", 1)
        old, now = co.read_json(tip, d + "progress.json") or {}, now_utc()
        if old.get("claim") != a.claim:
            old = {}
        at = [step or old.get("step") or 0, a.steps or old.get("steps") or 0]
        rnd = a.review_round or old.get("review_round")
        moved = at != [old.get("step"), old.get("steps")] or rnd != old.get("review_round") or not parse_ts(old.get("step_at"))
        return {d + "progress.json": dump({
            "schema": SCHEMA, "kind": "progress", "id": sid, "attempt": n, "claim": a.claim, "at": now, "step": at[0], "steps": at[1],
            "step_at": now if moved else old["step_at"], "auto": min(9999, int(old.get("auto") or 0) + bool(auto)),
            **({"review_round": rnd} if rnd else {})})}           # 没自审过就不写：旧版本也认得
    return {"ok": True, "commit": co.transact(build, "进展: %s\n\nHQ-Actor: executor:%s" % (a.task, sid))}


def cmd_beat(co, a):
    m = re.match(r"\A([1-9]\d?)/([1-9]\d?)\Z", a.step) if a.step else None
    if a.step and (not m or int(m.group(1)) > int(m.group(2))):
        raise CoordError("bad_step", "--step 要写成 第几步/共几步，例如 2/4", 2)
    step, a.steps = (int(m.group(1)), int(m.group(2))) if m else (None, None)
    if a.review_round is not None and not 1 <= a.review_round <= 99:
        raise CoordError("bad_round", "--review-round 要写第几轮，从 1 开始", 2)
    if a.background:
        argv = [sys.executable, "-I", os.path.abspath(__file__), "beat", "--timer", "--task", a.task, "--claim", str(a.claim), "--repo", os.path.abspath(a.repo),
                "--remote", a.remote, "--branch", a.branch, "--every", str(a.every), "--for", str(a.for_min)] + (["--step", a.step] if a.step else [])
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, cwd=os.path.abspath(a.repo))
        return {"ok": True, "background": True}
    if not a.timer:
        return put_beat(co, a, step)
    end = time.monotonic() + a.for_min * 60
    while time.monotonic() < end and os.path.isdir(co.common_dir):
        try:
            put_beat(co, a, step, True)
            step = None                                      # 之后的步数由 --step 单独报，这里只报还活着
        except CoordError as e:
            if e.exit_code != 3 or e.code in ("push_denied", "history_rewritten"):
                break                                        # 任务结束了，或这里写不了：安静结束
        time.sleep(a.every * 60)
    return {"ok": True}


def main(argv=None):
    ap = argparse.ArgumentParser(description="执行端：在协同分支上写开工标记和结果")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("start", "beat", "result", "fail"):
        s = sub.add_parser(name)
        s.add_argument("--task", required=True, help="<pack>/<会话ID>/a<N>")
        s.add_argument("--claim", type=int, required=True, help="启动提示词里的认领号；手工启动写 0")
        s.add_argument("--repo", default=".")
        s.add_argument("--remote", default="origin")
        s.add_argument("--branch", default=DEFAULT_BRANCH)
        for opt in ("--executor", "--model", "--depth", "--code-branch"):
            s.add_argument(opt)
        if name == "result":
            s.add_argument("--status", choices=("DONE", "PARTIAL"), required=True)
            s.add_argument("--minutes", type=float)
            for opt in ("--done", "--remaining", "--base", "--candidate", "--review", "--ci", "--cleanup", "--risks", "--note-file"):
                s.add_argument(opt)
        if name == "beat":
            s.add_argument("--step", help="第几步/共几步")
            s.add_argument("--review-round", type=int, help="马上开始第几轮自审")
            s.add_argument("--background", action="store_true", help="放到后台定时报")
            s.add_argument("--timer", action="store_true", help=argparse.SUPPRESS)
            s.add_argument("--every", type=float, default=10, help="隔几分钟报一次")
            s.add_argument("--for", dest="for_min", type=float, default=240, help="最多报多少分钟")
        if name == "fail":
            s.add_argument("--reason", choices=("blocked", "aborted", "timeout", "paused"), required=True)
            s.add_argument("--note", required=True)
    a = ap.parse_args(argv)
    try:
        out = {"start": cmd_start, "beat": cmd_beat, "result": cmd_result, "fail": cmd_fail}[a.cmd](Coord(a.repo, a.remote, a.branch), a)
    except CoordError as e:
        print(json.dumps({"ok": False, "error": e.code, "message": str(e)}, ensure_ascii=False))
        return e.exit_code
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
