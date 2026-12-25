"""协同分支测试的公共部分：裸仓库当远端，几个互相独立的克隆当主会话、派发器和执行端。不联网，不调真实 CLI。"""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "hq", "scripts")
FAKE_BIN = os.path.join(ROOT, "tests", "fixtures", "fake-cloud")
BRANCH = "hq/dispatch"


def load(name, fn):
    spec = importlib.util.spec_from_file_location(name, os.path.join(SCRIPTS, fn))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


sys.path.insert(0, SCRIPTS)
coord = load("hq_coord_under_test", "coord.py")
cx = coord.cx


class DispatchBase(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hq-dispatch-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        with open(os.path.join(self.home, ".gitconfig"), "w") as fh:
            fh.write("[user]\n\tname = t\n\temail = t@example.invalid\n[commit]\n\tgpgsign = false\n[init]\n\tdefaultBranch = main\n"
                     "[protocol \"file\"]\n\tallow = always\n[gc]\n\tauto = 0\n[advice]\n\tdetachedHead = false\n")
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "HQ_", "CODEX_", "CLAUDE_CODE_"))}
        env = dict(keep, HOME=self.home, HQ_COORD_PAUSE="0", HQ_REPO_VISIBILITY="private", GIT_CONFIG_NOSYSTEM="1",
                   HQ_DISPATCH_HOME=os.path.join(self.home, "dispatch"))
        old = dict(os.environ)
        os.environ.clear()
        os.environ.update(env)
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(old)))
        self.origin = os.path.join(self.tmp, "origin.git")
        self.git("init", "-q", "--bare", "-b", "main", self.origin, cwd=self.tmp)
        seed = os.path.join(self.tmp, "seed")
        self.git("clone", "-q", self.origin, seed, cwd=self.tmp)
        for i in range(1, 7):
            self.write(seed, "src/m%d/a.py" % i, "x = %d\n" % i)
        self.write(seed, "shared.txt", "s\n")
        self.git("add", "-A", cwd=seed)
        self.git("commit", "-qm", "base", cwd=seed)
        self.git("push", "-q", "origin", "HEAD:main", cwd=seed)
        self.base = self.git("rev-parse", "HEAD", cwd=seed)
        self.seed = seed
        self.hq = self.clone("hq1")

    # ---------- plumbing ----------
    def git(self, *args, cwd=None, ok=True):
        r = subprocess.run(["git"] + list(args), cwd=cwd or self.hq, capture_output=True, text=True)
        if ok:
            self.assertEqual(r.returncode, 0, "git %s\n%s%s" % (" ".join(args), r.stdout, r.stderr))
        return r.stdout.strip()

    def clone(self, name, *opts):
        path = os.path.join(self.tmp, name)
        self.git("clone", "-q", *opts, self.origin if not opts else "file://" + self.origin, path, cwd=self.tmp)
        return path

    def write(self, repo, rel, text):
        p = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def call(self, mod, argv, rc=0):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                got = mod.main([str(x) for x in argv])
            except SystemExit as e:
                got = e.code if isinstance(e.code, int) else 2
        self.assertEqual(got, rc, "%s\nstdout=%s\nstderr=%s" % (argv, out.getvalue(), err.getvalue()))
        self.err = err.getvalue()
        return out.getvalue()

    def coord(self, cmd, *args, repo=None, rc=0, text=False):
        out = self.call(coord, [cmd, "--repo", repo or self.hq] + list(args) + ([] if text else ["--json"]), rc)
        if text:
            return out
        if not out.strip():
            return {"message": self.err}
        return json.loads(out)

    # ---------- steps of the flow ----------
    def batch(self, n, model="gemini-4-carbon", effort="high", brief=None, **kw):
        b = {"id": "s%d" % n, "title": "任务 %d" % n, "tasks": ["T-%d" % n], "writes": ["src/m%d/**" % n], "model": model, "effort": effort,
             "tier": "T2", "est_min": 10}
        b.update(kw)
        b["_brief"] = brief or "## 目标\n给 m%d 加一行\n\n## 背景与入口\n入口 src/m%d/a.py；命令 python3；基线通过\n" % (n, n)
        return b

    def plan(self, *batches, repo=None, name="plan", **top):
        d = os.path.join(repo or self.hq, ".hq", "in")
        os.makedirs(d, exist_ok=True)
        out = []
        for b in batches:
            b = dict(b)
            text = b.pop("_brief", None)
            if text is not None:
                b["brief"] = "%s-%d.md" % (name, len(out))
                with open(os.path.join(d, b["brief"]), "w", encoding="utf-8") as fh:
                    fh.write(text)
            out.append(b)
        path = os.path.join(d, name + ".json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(dict({"batches": out}, **top), fh, ensure_ascii=False)
        return path

    def publish(self, *batches, repo=None, rc=0, args=(), pack=None, **top):
        extra = ["--pack-id", pack] if pack else []
        return self.coord("publish", "--plan", self.plan(*batches, repo=repo, **top), *extra, *args, repo=repo, rc=rc)

    def tip(self):
        return self.git("rev-parse", "--verify", "--quiet", "refs/heads/" + BRANCH, cwd=self.origin, ok=False)

    def show(self, path):
        return self.git("show", "%s:%s" % (BRANCH, path), cwd=self.origin)

    def state(self, sid, repo=None):
        return self.coord("show", "--id", sid, repo=repo)["view"]

    def executor(self, sid):
        """A fresh cloud container: single-branch clone, nothing of hq installed."""
        path = os.path.join(self.tmp, "exec-" + sid)
        n = 0
        while os.path.exists(path):
            n += 1
            path = os.path.join(self.tmp, "exec-%s-%d" % (sid, n))
        self.git("clone", "-q", "--single-branch", "--branch", "main", "file://" + self.origin, path, cwd=self.tmp)
        return path

    def tool(self, repo, sid, verb, *args, attempt=1, claim=0, rc=0):
        pack = sid.rsplit("-", 1)[0]
        self.git("fetch", "-q", "origin", "+refs/heads/%s:refs/remotes/origin/%s" % (BRANCH, BRANCH), cwd=repo)
        att = json.loads(self.git("show", "origin/%s:packs/%s/%s/a%d/attempt.json" % (BRANCH, pack, sid, attempt), cwd=repo))
        exe = os.path.join(self.tmp, "exec.py")
        with open(exe, "w", encoding="utf-8") as fh:
            fh.write(self.git("show", "origin/%s:%s" % (BRANCH, att["tool"]), cwd=repo) + "\n")
        r = subprocess.run([sys.executable, "-I", exe, verb, "--repo", repo, "--task", "%s/%s/a%d" % (pack, sid, attempt), "--claim", str(claim),
                            "--executor", "fake", "--model", "m", "--depth", "high"] + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r.stdout

    @staticmethod
    def branch(sid, attempt=1):
        return "hq/" + sid + (".a%d" % attempt if attempt > 1 else "")

    def work(self, repo, sid, rel, text="y = 1\n", start=None, push=None, attempt=1):
        """Commit one change on the attempt's code branch and push it."""
        self.git("switch", "-q", "-c", "hq/" + sid, *([start] if start else []), cwd=repo)
        self.write(repo, rel, text)
        self.git("add", "-A", cwd=repo)
        self.git("commit", "-qm", "work " + sid, cwd=repo)
        self.git("push", "-q", "origin", "HEAD:" + (push or self.branch(sid, attempt)), cwd=repo)
        return self.git("rev-parse", "HEAD", cwd=repo)

    def execute(self, sid, rel, claim=0, attempt=1, start=None, status=("--status", "DONE", "--done", "T-1")):
        repo = self.executor(sid)
        if start:
            self.git("fetch", "-q", "origin", self.branch(sid, attempt - 1), cwd=repo)
        self.tool(repo, sid, "start", claim=claim, attempt=attempt)
        cand = self.work(repo, sid, rel, start=start, attempt=attempt)
        self.tool(repo, sid, "result", *status, "--base", self.base, "--candidate", cand, claim=claim, attempt=attempt)
        return cand

    def merge(self, cand, message="merge"):
        """The main session's own merge into the target, done in the seed clone."""
        self.git("fetch", "-q", "origin", cwd=self.seed)
        self.git("reset", "-q", "--hard", "origin/main", cwd=self.seed)
        self.git("merge", "-q", "--no-ff", "-m", message, cand, cwd=self.seed)
        self.git("push", "-q", "origin", "HEAD:main", cwd=self.seed)
        return self.git("rev-parse", "HEAD", cwd=self.seed)
