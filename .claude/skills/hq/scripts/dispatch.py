#!/usr/bin/env python3
"""任务包派发器：在用户本机运行，从协同分支认领任务，调用各平台的 CLI 启动云端会话，或在本机执行。不依赖大模型，只用标准库。

  dispatch.py                 派发一轮：并发上限内能派的都派出去，等到都交付（或启动失败、超时）后退出（同 --once）；加 --detach 则开工就退出
  dispatch.py --plan <计划.json>   一条命令：发布这份计划、派发、等到每个任务都有结果（或停住了）再退出。主会话就在这台电脑上时用，
                              放后台运行，命令结束就去 /hq --sync。最后一行是 JSON；全部交付退出码 0，否则 1
  dispatch.py --watch         常驻：轮询协同分支，有新任务就派；Ctrl-C 或 --stop 结束
  dispatch.py --dry-run       只看会派什么、用什么命令，不认领、不启动
  dispatch.py --status        本机派发器和协同分支的情况
  dispatch.py --stop          立即停止本机继续派发，并给协同分支写暂停标记（已在云端跑的任务不受影响）
  dispatch.py --resume        解除停止和暂停
  dispatch.py --preflight [--only <平台>] [--allow-local] [--json]   只读预检：一次汇总授权、CLI、目录信任缺口与单条初始化命令
  dispatch.py --setup [--watch] [--allow-local] [--only <平台>]      在真实终端一次完成授权、交互引导目录信任与（可选）进入常驻派发
  dispatch.py --authorize [--allow-local]   允许在这个仓库派发（首次使用时要你在终端里确认）；加 --allow-local 同时允许在本机执行，
                              再运行一次不带它的 --authorize 就收回本机执行

在哪跑由发布时的 --where 决定，和任务难度无关：
  auto   走云端（cloud 同义）。用不了就报告原因，不会自动改到本机
  local  在本机跑。标明必须本地的任务不管写的是什么，都在本机跑
  --where auto|local          这次运行改用这个方式（必须本地的任务除外）。云端没启动成、想改到本机时：
                              --where local --allow-local --task <会话ID> --retry <会话ID>
  --allow-local               这次运行允许在本机执行（走 cli-worker.sh；resources.sh 只提醒资源紧张，不拦截）。没有这个权限，本机的任务只报告、不跑
  --max-local N               本机同时最多跑几个（默认 PLAYBOOK federated.dispatch_max_local，再默认 2）

筛选和上限：
  --only antigravity,claude   只派这些平台      --pack P   --task <会话ID>[,…]
  --max N                     仓库总在途上限（默认 PLAYBOOK federated.dispatch_max，再默认 3）
  --max-platform antigravity=2,claude=1         各平台在途上限（默认 PLAYBOOK federated.dispatch_max_platform，不设就只看总上限）
  --limit N                   这次运行最多启动几个（默认 20）；连续 3 次启动失败也会停
  --interval 秒               轮询间隔（默认 PLAYBOOK federated.dispatch_interval_s，再默认 20）；取不到远端时逐步拉长，最长 5 分钟
  --start-timeout 分钟        启动后多久没有开工标记算“启动不明”
  --detach                    看到开工标记就断开本地进程，也不等结果去叫醒主会话。默认会一直连到交付，因为有的平台断开后偶尔会停住（见 cloud-backends/）
  --retry <会话ID>[,…]        重新派“启动失败”或“启动不明”的任务。先到平台上确认没有会话在跑

有结果时，派发器会叫醒发布任务的主会话（Codex 云端和本机、Claude 云端；PLAYBOOK federated.dispatch_notify: false 关闭）。
认领成功推上远端后才启动；开工只认协同分支上的开工标记。退出码：0 正常；1 有任务启动失败或不明；2 参数、授权或环境问题；3 网络。
本机状态（授权、日志、运行记录）在 ~/.hq/dispatch/，不进仓库。
"""
import argparse
import errno
import fcntl
import fnmatch
import hashlib
import importlib.util
import json
import os
import random
import re
import select
import shlex
import signal
import struct
import subprocess
import sys
import termios
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import coord as hq                                          # noqa: E402
import coord_exec as cx                                     # noqa: E402
from coord_exec import CoordError, dump, now_utc, scrub     # noqa: E402

LOCAL_CLI = {"claude": "claude", "codex": "codex", "antigravity": "antigravity", "deepseek": "dsh"}
PLATFORM_WIDE = ("cli_missing", "cli_outdated", "untrusted_dir", "not_logged_in", "quota", "project_not_found", "busy", "cloud_disabled",
                 "project_mismatch", "project_unconfirmed", "env_full", "resource_exhausted")
PROJECT = ("project_not_found", "project_mismatch", "project_unconfirmed")      # 用户建好项目就好了
FULL = ("env_full", "resource_exhausted")                                       # 平台没收下消息；等一等会好
BUSY_WAIT_S = float(os.environ.get("HQ_RECHECK_S", 600))           # 过多久再试；项目和名额的问题每次加倍，最长 6 倍
SENT_S = 20                  # 输入提示词以后，最多等这么久看 agy 收下没有
BEAT_S = float(os.environ.get("HQ_BEAT_S", hq.BEAT_MIN * 60))      # 隔多久报一次“派发器还在、本机任务还在跑”
MAX_FAILS = 3
PLAN_MAX_MIN = 720           # --plan 最多等这么久，兜底
HOLD_MAX_MIN = 120           # 开工后最多连这么久，之后断开，云端自己跑
ANSI = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[\[(][0-9;?>=]*[ -/]*[@-~]|\x1b[=>78cDEHM]|[\x00-\x08\x0b-\x1f\x7f]")


def say(msg):
    try:
        print("%s  %s" % (time.strftime("%H:%M:%S"), scrub(msg)), flush=True)
    except OSError:                                          # 终端已经关了：收尾还要做完
        sys.stdout = open(os.devnull, "w")


def backend(platform):
    path = os.path.join(HERE, "cloud-backends", platform + ".py")
    if platform not in hq.CLOUD:
        return None
    spec = importlib.util.spec_from_file_location("hq_cloud_" + platform, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def cli_env():
    """The environment for a CLI: without the variable that outranks Claude Code's --effort."""
    return {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_EFFORT_LEVEL"}


def outer_env():
    """cli_env() for a CLI that talks to the cloud: 从 Claude Code 会话里运行时，不让它以为自己是嵌套会话。"""
    env = cli_env()
    if "CLAUDECODE" in env:
        env = {k: v for k, v in env.items() if not k.startswith("CLAUDE") or k == "CLAUDE_CONFIG_DIR"}
    return env


# ---------- commits a local worker made by itself ----------
# 和 cli-worker.sh 代提交同一套规则（归属匹配、密钥文件名、单文件大小），改一处同时改另一处；tests/test_dispatch_run.py 核对两份一致
SECRET_EXACT = {".env", ".netrc", ".npmrc", ".pypirc", ".git-credentials", ".htpasswd", ".dockercfg",
                "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials.json",
                "secrets.json", "secrets.yaml", "secrets.yml"}
SECRET_GLOB = [".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx", "*.ppk",
               "*_rsa", "*_dsa", "*_ecdsa", "*_ed25519"]
SECRET_OK = ["*.pub", "*.example", "*.sample", "*.template", "*.dist", "*.defaults"]
SECRET_DIRS = {".ssh", ".aws", ".gnupg"}


def secret_name(path):
    parts = path.lower().split("/")
    if any(fnmatch.fnmatchcase(parts[-1], g) for g in SECRET_OK):
        return False
    return any(x in SECRET_DIRS for x in parts[:-1]) or parts[-1] in SECRET_EXACT or \
        any(fnmatch.fnmatchcase(parts[-1], g) for g in SECRET_GLOB)


def _pat_match(ps, xs):
    """`*` and `?` stay within one path segment, `**` takes any number of them, [ ] are literal; a pattern also covers
    everything below what it matches."""
    if not ps:
        return True
    if ps[0] == "**":
        return any(_pat_match(ps[1:], xs[k:]) for k in range(len(xs) + 1))
    rx = "".join("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c) for c in ps[0])
    return bool(xs) and re.fullmatch(rx, xs[0], re.S) is not None and _pat_match(ps[1:], xs[1:])


def owned(pats, path):
    return any(path == p or path.startswith(p + "/") or _pat_match(p.split("/"), path.split("/")) for p in pats)


def printable(text):
    """A path that is not UTF-8 holds surrogates, which a record cannot store."""
    return os.fsencode(text).decode("utf-8", "backslashreplace")


def self_commit_problems(co, start, head, owns, clean, known=()):
    """Why the commits start..head must not be pushed; [] when every one of them stays in scope. Each commit is looked at,
    not just the end result: pushing publishes the whole history, including what a later commit removed again.
    start: where the worker began; what is before it is on the remote already. clean: the target commit to compare with, so
    that putting an out-of-scope file back to what the target has (or removing one it lacks) is not held against a rework.
    known: commits that are on the target already (the worker merged it); only the merge itself is looked at, against `clean`."""
    pats = [re.sub(r"^(\./)+", "", x.strip()).rstrip("/") for x in owns or []]
    pats = [x for x in pats if x]
    if not pats:
        return ["没有写界清单，核对不了"]
    try:
        max_mb = float(os.environ.get("HQ_COMMIT_MAX_MB", "") or 10)
    except ValueError:
        max_mb = 10.0
    out, blobs = {}, {}
    real = {"GIT_NO_REPLACE_OBJECTS": "1"}                   # 推送发出去的是真实对象，不看 git replace 换上的

    def undone(path, mode, blob):
        rc, raw, err = co.git("--literal-pathspecs", "ls-tree", "-z", clean, "--", path, env=real)
        if rc != 0:
            raise CoordError("git_failed", err, 3)
        was = raw.split(b"\t")[0].decode("ascii").split()
        return (was[0], was[2]) == (mode, blob) if was else mode == "000000"
    try:
        for sha in co.out("rev-list", head, "^" + start, *["^" + x for x in known], env=real).split():
            rc, raw, err = co.git("diff-tree", "-r", "-m", "--root", "--no-commit-id", "--no-renames", "--no-abbrev", "--raw", "-z", sha, env=real)
            if rc != 0:
                raise CoordError("git_failed", err, 3)
            recs = raw.split(b"\0")
            for meta, pb in zip(recs[0::2], recs[1::2]):
                _old, mode, _a, blob, status = meta.decode("ascii").lstrip(":").split()
                path = os.fsdecode(pb)
                why = "写界外" if not owned(pats, path) else None if status == "D" else "嵌套仓库或子模块指针" if mode == "160000" else \
                    "密钥类文件名" if status == "A" and secret_name(path) else None
                if why:
                    if not undone(path, mode, blob):
                        out.setdefault(path, why)
                elif mode.startswith("100"):
                    blobs[blob] = path
        if blobs and max_mb > 0:
            for line in co.out("cat-file", "--batch-check=%(objectname) %(objectsize)", input="\n".join(blobs).encode("ascii"), env=real).splitlines():
                blob, size = line.split()
                if int(size) > max_mb * 1048576:
                    out.setdefault(blobs[blob], "%.1f MB，超过大小阈值 %g MB" % (int(size) / 1048576.0, max_mb))
    except (CoordError, ValueError) as e:
        return ["提交区间核对不了：%s" % e]
    return ["%s（%s）" % (printable(p), why) for p, why in sorted(out.items())]


class Terminal:
    """One CLI in a pseudo-terminal. A thread keeps reading and answers the queries a real terminal would answer."""
    ANSWERS = ((b"\x1b[6n", b"\x1b[1;1R"), (b"\x1b[c", b"\x1b[?62;c"), (b"\x1b[0c", b"\x1b[?62;c"), (b"\x1b[>c", b"\x1b[>0;10;1c"),
               (b"\x1b[5n", b"\x1b[0n"), (b"\x1b[?u", b"\x1b[?0u"))
    # makes the pty the child's controlling terminal, then becomes the CLI (same pid)
    BOOT = "import fcntl,os,sys,termios;fcntl.ioctl(0,termios.TIOCSCTTY,0);os.execvp(sys.argv[1],sys.argv[1:])"

    def __init__(self, argv, cwd):
        master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 160, 0, 0))
        env = dict(outer_env(), TERM=os.environ.get("TERM") if os.environ.get("TERM") not in (None, "", "dumb") else "xterm-256color")
        try:
            self.proc = subprocess.Popen([sys.executable, "-I", "-c", self.BOOT] + argv, stdin=slave, stdout=slave, stderr=slave, cwd=cwd,
                                         env=env, start_new_session=True, close_fds=True)
        except OSError:
            os.close(master)
            raise
        finally:
            os.close(slave)
        self.fd, self.raw, self.lock, self.closed = master, b"", threading.Lock(), False
        self.thread = threading.Thread(target=self._pump, daemon=True)
        self.thread.start()

    def _pump(self):
        tail = b""
        while not self.closed:
            try:
                if not select.select([self.fd], [], [], 0.2)[0]:
                    continue
                data = os.read(self.fd, 65536)
            except (OSError, ValueError):
                break
            if not data:
                break
            seen = tail + data
            for ask, answer in self.ANSWERS:
                # count only queries that end in the new bytes, so a query split over two reads is answered once
                n = seen.count(ask) - tail.count(ask)
                for _ in range(n):
                    try:
                        os.write(self.fd, answer)
                    except OSError:
                        pass
            tail = seen[-8:]
            with self.lock:
                self.raw += data
                if len(self.raw) > 400000:                   # 开头留着：“会话已建好”那一行在开头，丢了就会把模型的话当成报错
                    self.raw = self.raw[:50000] + self.raw[-300000:]

    def type(self, text):
        """Type one line and press Enter. OSError when the CLI does not read it; without the Enter nothing is sent."""
        with self.lock:
            paste = self.raw.rfind(b"\x1b[?2004h") > self.raw.rfind(b"\x1b[?2004l")
        data = text.encode("utf-8")
        data = b"\x1b[200~" + data + b"\x1b[201~" if paste else data
        for part in [data[i:i + 256] for i in range(0, len(data), 256)] + [b"\r"]:
            if part == b"\r":
                time.sleep(0.3)                              # 和正文分开送，免得被当成粘贴内容里的换行
            if not select.select([], [self.fd], [], 10)[1]:
                raise OSError("CLI 不接收输入")
            while part:
                part = part[os.write(self.fd, part):]

    def text(self):
        with self.lock:
            return ANSI.sub("", re.sub(r"\x1b\[\d*C", " ", self.raw.decode("utf-8", "replace")))   # 光标右移当空格

    def alive(self):
        return self.proc.poll() is None

    def kill(self):
        """SIGKILL to the local process group. Never Ctrl-C: that would cancel the cloud task."""
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            pass
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            pass
        self.closed = True
        self.thread.join(2)
        try:
            os.close(self.fd)
        except OSError:
            pass


class Home:
    """This machine's private state for one repository and one coordination branch."""

    def __init__(self, repo, branch):
        self.root = os.environ.get("HQ_DISPATCH_HOME") or os.path.expanduser("~/.hq/dispatch")
        key = hashlib.sha256(("%s\n%s" % (repo, branch)).encode()).hexdigest()[:12]
        self.dir = os.path.join(self.root, re.sub(r"[^a-z0-9]+", "-", repo.lower()).strip("-")[-40:] + "-" + key)
        self.repo, self.branch, self.lock_fh = repo, branch, None
        os.makedirs(os.path.join(self.dir, "logs"), mode=0o700, exist_ok=True)
        os.chmod(self.dir, 0o700)

    def path(self, name):
        return os.path.join(self.dir, name)

    def read(self, name, default=None):
        try:
            with open(self.path(name), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return default

    def write(self, name, val):
        tmp = self.path(name) + ".%d.tmp" % os.getpid()
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(val, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self.path(name))

    @property
    def dispatcher(self):
        """Random id of this machine; says nothing about the machine or its user."""
        path = os.path.join(self.root, "id")
        try:
            with open(path, encoding="utf-8") as fh:
                v = fh.read().strip()
            if cx.ID_RE.match(v):
                return v
        except OSError:
            pass
        v = "disp-%08x" % random.SystemRandom().getrandbits(32)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(v + "\n")
        return v

    @staticmethod
    def stop_file(repo):
        """One stop marker for a repository on this machine, whatever the coordination branch is called."""
        root = os.environ.get("HQ_DISPATCH_HOME") or os.path.expanduser("~/.hq/dispatch")
        return os.path.join(root, "stop-" + hashlib.sha256(repo.encode()).hexdigest()[:12])

    def stopped(self):
        return os.path.exists(self.stop_file(self.repo))

    def lock(self):
        """False when another dispatcher of this repository runs on this machine."""
        self.lock_fh = open(self.path("lock"), "a+", encoding="utf-8")
        try:
            fcntl.flock(self.lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            if e.errno in (errno.EAGAIN, errno.EACCES):
                return False
            raise
        self.lock_fh.seek(0)
        self.lock_fh.truncate()
        self.lock_fh.write(str(os.getpid()))
        self.lock_fh.flush()
        return True

    def running(self):
        """pid of the running dispatcher, or None."""
        try:
            with open(self.path("lock"), "r+", encoding="utf-8") as fh:
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return None
                except OSError:
                    return fh.read().strip() or "?"
        except OSError:
            return None

    def authorized(self):
        v = self.read("auth.json", {})
        return v.get("repo") == self.repo and v.get("branch") == self.branch

    def local_ok(self, flag=False):
        """May tasks run on this machine: --allow-local on this run, or the user's standing permission."""
        return flag or (self.authorized() and self.read("auth.json", {}).get("local") is True)


def parse_caps(raw):
    """{"antigravity": 2} from a mapping or `antigravity=2,claude=1`."""
    if isinstance(raw, dict):
        items = raw.items()
    else:
        items = [x.partition("=")[::2] for x in str(raw or "").split(",") if x.strip()]
    out = {}
    for k, v in items:
        k = str(k).strip().lower()
        if k not in hq.MODELS or not re.fullmatch(r"\d{1,3}", str(v).strip()):
            raise CoordError("bad_arg", "平台上限写成 <平台>=<个数>，平台可用 %s: %r" % ("、".join(hq.MODELS), raw), 2)
        out[k] = int(v)
    return out


class Nudger:
    """Wakes the main session when a task this machine launched has something for it. A nudge is a fixed sentence with task
    ids in it, never text from the branch; losing one costs time only, because /hq --sync reads everything from the branch."""
    STATES = ("delivered", "failed", "dispatch_unknown")
    RETRY_S = (60, 300, 900)
    TIMEOUT_S = 1800

    def __init__(self, d):
        self.d, self.on = d, hq.notify_on(d.ctx.playbook) and not d.a.plan      # --plan：主会话自己在等这条命令，不用再叫
        self.watching = {}       # 这次运行派出去、还没做完的任务：等到有结果，好去通知
        self.due, self.jobs, self.turns, self.after, self.tries, self.dead = {}, {}, {}, {}, {}, {}

    def watch(self, job):
        if self.on and not self.d.a.detach:
            self.watching[job["id"], job["attempt"], job["claim"]] = time.monotonic()

    def pending(self):
        old = time.monotonic() - HOLD_MAX_MIN * 60
        return bool(self.jobs or [t for t in list(self.watching.values()) + list(self.due.values()) if t > old])

    def step(self, snap, views):
        """Collect what is new per main session, send what is ripe, follow what is being sent."""
        if not self.on:
            return
        self.follow()
        sent, news, busy, live = self.d.home.read("notified.json", {}) or {}, {}, set(), set()
        for v in views.values():
            claim = snap.find(v["id"])[1]["attempts"].get(v["attempt"], {"claims": {}})["claims"].get(v["claim"])
            running = v["in_flight"] and v["state"] != "dispatch_unknown"
            if not running or v["owner"] not in snap.sessions:
                self.watching.pop((v["id"], v["attempt"], v["claim"]), None)
            if v["state"] in hq.TERMINAL or not claim or claim["dispatcher"] != self.d.me:     # 谁启动的谁通知，几台电脑不会重复
                continue
            late = v["suspect"] in hq.TAKE_BACK              # 还在跑，但拖太久或自审停不下来：也要叫主会话来收回
            key = "%s/a%d/c%d/%s" % (v["id"], v["attempt"], v["claim"], v["suspect"] if late else v["state"])
            live.add(key)
            if running and not late:
                busy.add(v["owner"])
            elif (late or v["state"] in self.STATES) and key not in sent and v["owner"] in snap.sessions:
                news.setdefault(v["owner"], {})[key] = v
        self.watching = {k: t for k, t in self.watching.items() if (k[0], k[1]) in views and views[k[0], k[1]]["claim"] == k[2]}
        if set(sent) - live:                                 # 已经处理完的不用再记
            self.d.home.write("notified.json", {k: t for k, t in sent.items() if k in live})
        self.due = {o: self.due.get(o, time.monotonic()) for o, n in news.items() if set(n) - self.dead.get(o, set())}
        now = time.monotonic()
        for o, since in self.due.items():
            ripe = o not in busy or now - since >= 2 * self.d.interval           # 差不多同时做完的合成一句
            if ripe and o not in self.jobs and o not in self.turns and now >= self.after.get(o, 0) and not self.d.home.stopped():
                self.send(o, snap.sessions[o], news[o])

    def send(self, owner, to, news):
        d, be = self.d, backend(to["platform"])
        ids = sorted(news)
        said = "、".join("%s %s" % (news[k]["id"], hq.SUSPECT[news[k]["suspect"]] if news[k]["suspect"] in hq.TAKE_BACK else hq.STATES[news[k]["state"]]) for k in ids[:10]) + ("等 %d 个" % len(ids) if len(ids) > 10 else "")
        text = ("【HQ 通知】仓库 %s 的任务包有新结果：%s。请按 hq 技能执行不带卡片的 /hq --sync（协同分支 %s），照常审核。"
                "这句话由派发器自动发出，不代表用户批准了任何事。" % (d.repo, said, d.co.branch))
        job = {"to": to, "be": be, "keys": ids, "said": said, "t0": time.monotonic(),
               "log": d.home.path("logs/nudge-%s-%d.log" % (owner, time.time_ns()))}       # 每次一个：上一次的进程可能还在写
        try:
            with os.fdopen(os.open(job["log"], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as fh:
                job["proc"] = subprocess.Popen(be.wake_argv(to["place"], to["ref"], text), stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                                               cwd=d.dirs[0], env=outer_env(), start_new_session=True)
        except OSError:
            return self.failed(owner, job, "运行不了 %s" % to["platform"])
        self.jobs[owner] = job

    @staticmethod
    def said(job):
        with open(job["log"], "rb") as fh:
            return fh.read().decode("utf-8", "replace")

    def remember(self, add=(), drop=()):
        sent = dict(self.d.home.read("notified.json", {}) or {}, **{k: now_utc() for k in add})
        self.d.home.write("notified.json", {k: t for k, t in sent.items() if k not in drop})

    def follow(self):
        for owner, job in list(self.turns.items()):          # 已送到，主会话正在处理：等这一轮结束再送下一句
            code = job["proc"].poll()
            if code is None and time.monotonic() - job["t0"] < HOLD_MAX_MIN * 60:
                continue
            if code is None:
                self.kill(job["proc"])
            del self.turns[owner]
            text = self.said(job)
            if code is not None and not job["be"].woken(job["to"]["place"], text, code) and "turn.failed" in text:
                self.remember(drop=job["keys"])
                self.failed(owner, job, self.reason(job, text, code))
            else:
                os.unlink(job["log"])
        for owner, job in list(self.jobs.items()):
            text, code = self.said(job), job["proc"].poll()
            if job["be"].woken(job["to"]["place"], text, code):
                del self.jobs[owner]
                self.turns[owner] = job
                self.remember(add=job["keys"])
                self.tries.pop(owner, None)
                self.after.pop(owner, None)
                say("已通知主会话 %s（%s %s）：%s" % (owner, job["to"]["platform"], job["to"]["place"], job["said"]))
            elif code is not None or time.monotonic() - job["t0"] > self.TIMEOUT_S:
                if code is None:
                    self.kill(job["proc"])
                del self.jobs[owner]
                rx = getattr(job["be"], "WAKE_BUSY", None)
                if rx and re.search(rx, re.sub(r"\s+", "", text), re.I):          # 主会话正忙不算失败：等它这一轮结束
                    self.after[owner] = time.monotonic() + min(60, 3 * self.d.interval)
                    os.unlink(job["log"])
                    self.d.note_once("busy:" + owner, "主会话 %s 正忙，等它空下来再通知：%s" % (owner, job["said"]))
                    continue
                self.failed(owner, job, self.reason(job, text, code))

    @staticmethod
    def reason(job, text, code):
        hit = job["be"].failure(re.sub(r"\s+", "", text))
        return hit[1] if hit else "超时" if code is None else "退出码 %s" % code

    def failed(self, owner, job, why):
        n = self.tries[owner] = self.tries.get(owner, 0) + 1
        if self.d.a.watch and n <= len(self.RETRY_S):
            self.after[owner] = time.monotonic() + self.RETRY_S[n - 1]
            say("没通知到主会话 %s：%s；%d 分钟后再试" % (owner, why, self.RETRY_S[n - 1] // 60))
            return
        self.tries.pop(owner)
        self.dead.setdefault(owner, set()).update(job["keys"])
        say("没通知到主会话 %s：%s。到主会话里发 /hq --sync 收结果（%s）；输出在 %s" % (owner, why, job["said"], job["log"]))

    @staticmethod
    def kill(proc):
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        proc.wait()

    def close(self):
        """Give what is being sent a moment to be confirmed; the next dispatcher repeats the rest."""
        end = time.monotonic() + 10
        while self.jobs and time.monotonic() < end:
            time.sleep(0.2)
            self.follow()
        for job in self.jobs.values():
            self.kill(job["proc"])
        for owner in self.due:
            if owner not in self.dead and owner not in self.turns:
                say("还没通知到主会话 %s：下次启动派发器会补发，也可以在主会话里发 /hq --sync" % owner)
        for job in self.turns.values():                      # 已送到的不打断，主会话照常处理
            try:
                os.unlink(job["log"])
            except OSError:
                pass


class Dispatcher:
    def __init__(self, ctx, a):
        self.ctx, self.co, self.a = ctx, ctx.co, a
        rc, out, _ = self.co.git("remote", "get-url", self.co.remote)
        url = out.decode("utf-8", "replace").strip() if rc == 0 else ""
        self.repo = hq.repo_identity(url)
        if not self.repo:
            raise CoordError("no_remote", "仓库没有远程 %s" % self.co.remote, 2)
        m = re.search(r"([A-Za-z0-9._-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?$", url)
        self.slug = m.group(1) if m else self.repo                       # 保留大小写，平台按项目名找仓库
        self.home = Home(self.repo, self.co.branch)
        self.me = self.home.dispatcher
        pb = ctx.playbook
        try:
            self.max = a.max if a.max is not None else int(pb.get("dispatch_max") or 3)
            self.max_local = a.max_local if a.max_local is not None else int(pb.get("dispatch_max_local") or 2)
            self.interval = a.interval if a.interval is not None else float(pb.get("dispatch_interval_s") or 20)
        except (TypeError, ValueError):
            raise CoordError("playbook", "PLAYBOOK 的 dispatch_max、dispatch_max_local 或 dispatch_interval_s 不是数字", 2)
        self.caps = parse_caps(a.max_platform if a.max_platform is not None else pb.get("dispatch_max_platform"))
        self.only = {x.strip().lower() for x in a.only.split(",")} if a.only else None
        if self.only and self.only - set(hq.MODELS):
            raise CoordError("bad_arg", "--only 里有不认识的平台: %s" % "、".join(sorted(self.only - set(hq.MODELS))), 2)
        self.tasks = {x.strip() for x in a.task.split(",")} if a.task else None
        self.retry = {x.strip() for x in a.retry.split(",")} if a.retry else set()
        self.active, self.blocked, self.probes, self.notes = {}, {}, {}, {}
        self.round_over = False                              # 只派一轮时：这一轮派完了，不再认领
        self.cut = False                                     # 这一轮派到一半断网了：恢复后接着派完
        self.waiting = False                                 # 有任务在等本机资源或平台恢复：远端没变化也要再看
        self.leftover = set()                                # 上次留在本机、还没停掉的任务
        self.gaps = set()                                    # 云端探测没过、已经报告过的任务
        self.rechecks = {}                                   # 平台 → 因为项目或名额连续停了几次
        self.halt = []                                       # 收到了退出信号
        self.held = {}                                       # 已开工、还连着本地进程的任务
        self.reconcile = True                                # journal.json has to be compared with the branch
        self.launched = self.fails = self.bad = 0
        self.unsent = {}                                     # dispatch records the network has not taken yet
        self.nudger = Nudger(self)
        self.deadline = float("inf")
        self.settled = False                                 # --plan：这批任务都有结果了，或者等也没用了
        self.online = False                                  # 上一次联网成功
        self.present = None                                  # 上次在协同分支上报“还在”的时间
        self.dirs = list(dict.fromkeys([ctx.top, os.path.dirname(os.path.realpath(self.co.common_dir))]))

    # ---------- bookkeeping ----------
    def journal(self, key, **kw):
        j = self.home.read("journal.json", {})
        if kw:
            j[key] = dict(j.get(key) or {}, **kw)
        else:
            j.pop(key, None)
        self.home.write("journal.json", j)

    def note_once(self, key, msg):
        if self.notes.get(key) != msg:
            self.notes[key] = msg
            say(msg)

    def put_dispatch(self, job, state, code="", message="", ref=""):
        """Write dispatch-K.json; if the line is down, keep it and try again in the main loop."""
        rec = hq.record("dispatch", id=job["id"], attempt=job["attempt"], claim=job["claim"], dispatcher=self.me, state=state, code=code,
                        message=scrub(message)[:500], session_ref=ref[:200], launched_at=job.get("launched_at") or "", updated_at=now_utc())
        self.unsent[job["key"]] = (job, rec)
        self.flush()

    def flush(self):
        for key, (job, rec) in list(self.unsent.items()):
            path = "packs/%s/%s/a%d/dispatch-%d.json" % (job["pack_id"], job["id"], job["attempt"], job["claim"])

            def build(tip):
                s = hq.Snap(self.co, tip, self.co.heads)
                p, t = s.find(job["id"])
                a = t["attempts"].get(job["attempt"], {})
                mine = a.get("claims", {}).get(job["claim"], {})
                if p["archived"] or t["cancel"] or a.get("verdict") or mine.get("dispatcher") != self.me:
                    return {}
                old = a["dispatch"].get(job["claim"])
                return {} if old and dict(old, updated_at="") == dict(rec, updated_at="") else {path: dump(rec)}
            try:
                self.co.transact(build, "派发状态 %s: %s\n\nHQ-Actor: dispatcher:%s" % (job["id"], rec["state"], self.me))
            except CoordError as e:
                if e.exit_code != 3 or e.code == "history_rewritten":
                    raise
                self.note_once("unsent", "派发状态还没写上去，稍后重试：%s" % e)
                return
            self.unsent.pop(key, None)
            self.notes.pop("unsent", None)

    def presence(self, snap, state="online"):
        """Tell main sessions, wherever they run, that a dispatcher is alive. Only a resident dispatcher, and only while
        something is unfinished, so that an idle branch does not fill up with commits."""
        if not self.a.watch or state == "online" and (
                self.present and time.monotonic() - self.present < BEAT_S or not any(v["state"] not in hq.TERMINAL for v in snap.views())):
            return
        rec = hq.record("dispatcher", dispatcher=self.me, at=now_utc(), state=state, local=self.home.local_ok(self.a.allow_local))
        self.present = time.monotonic()
        try:
            self.co.transact(lambda tip: {"dispatchers/%s.json" % self.me: dump(rec)} if tip else {}, "派发器%s\n\nHQ-Actor: dispatcher:%s" % (
                "在线" if state == "online" else "退出", self.me))
        except CoordError as e:                              # 报不上不影响派发
            self.note_once("presence", "没报上派发器在线状态：%s" % e)

    # ---------- choosing ----------
    def candidates(self, snap):
        """[(view, pack, task)] this run may start, oldest first; explains what it leaves out."""
        out = []
        for p, t in snap.tasks():
            v = hq.derive_task(p, t)
            if not self.wanted(v):
                continue
            if not self.plan(v, t):
                continue
            if v["id"] in self.leftover:
                self.note_once("left:" + v["id"], "先不派 %s：它上次在本机的任务还停不掉" % v["id"])
                continue
            if p["pack"]["repo"] != self.repo:
                self.note_once("repo:" + v["id"], "跳过 %s：任务写的仓库是 %s，本机 origin 是 %s" % (v["id"], p["pack"]["repo"], self.repo))
                continue
            out.append((v, p, t))
        return sorted(out, key=lambda x: (x[0]["created_at"], x[0]["id"]))

    def where(self, v):
        return "local" if v["must_local"] or (self.a.where or v["where"]) == "local" else "cloud"

    def plan(self, v, t):
        """The channel of a task's next claim, or None when it is not ours to start."""
        again = v["id"] in self.retry and v["state"] in ("failed", "dispatch_unknown") and v["claim"] and not self.has_start(t, v)
        return self.where(v) if v["state"] == "published" or again else None

    def cloud_gap(self, platform):
        """(code, message) when this machine cannot start cloud sessions of a platform now, else None."""
        be, pr = self.ready(platform)
        if not be:
            return "no_cloud_channel", hq.NO_CLOUD.get(platform, "没有适配")
        if not pr["ok"]:
            return pr["code"], pr["message"]
        until, why, code = self.blocked.get(platform, (0, "", ""))
        if until is None or time.monotonic() < until:
            return code, why
        self.blocked.pop(platform, None)
        return None

    def wanted(self, v):
        return not ((self.only and v["platform"] not in self.only) or (self.a.pack and v["pack_id"] != self.a.pack)
                    or (self.tasks and v["id"] not in self.tasks))

    @staticmethod
    def has_start(t, v):
        a = t["attempts"][v["attempt"]]
        return bool(a.get("start") or a.get("result") or a.get("card"))

    def room(self, views, platform):
        """Why there is no room for one more task of this platform, or None. Counts every machine's tasks on the branch."""
        busy = [v for v in views if v["in_flight"]]
        if len(busy) >= self.max:
            return "仓库在途 %d 个，到了总上限 %d" % (len(busy), self.max)
        mine = [v for v in busy if v["platform"] == platform]
        if platform in self.caps and len(mine) >= self.caps[platform]:
            return "%s 在途 %d 个，到了平台上限 %d" % (platform, len(mine), self.caps[platform])
        return None

    def ready(self, platform):
        """(backend, probe result) for a platform; probes once per run."""
        if platform not in self.probes:
            be = backend(platform)
            self.probes[platform] = (be, (be.probe(self.dirs, checks=True) if hasattr(be, "check") else be.probe(self.dirs)) if be else None)
        return self.probes[platform]

    def local_slots(self):
        p = subprocess.run(["bash", os.path.join(HERE, "resources.sh"), "1500", "1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL)
        try:
            r = json.loads(p.stdout.decode("utf-8"))
            return int(r.get("new_local_slots") or 0), r.get("reason", "")
        except ValueError:
            return 0, "读不到资源情况"

    def local_gap(self, v):
        """Why this machine cannot run one more task itself, or None."""
        if not self.home.local_ok(self.a.allow_local):
            return "要在本机执行，这台电脑还没有允许：加 --allow-local，或用 --authorize --allow-local 一直允许"
        n = sum(1 for j in self.active.values() if j["channel"] == "local")
        if n >= self.max_local:
            return "本机已在跑 %d 个，到了 --max-local，先等着" % n
        return None

    def local_warning(self):
        """Resource pressure on this machine, as a reminder only: it never holds a task back."""
        n, why = self.local_slots()
        return None if n >= 1 else "本机资源紧张（%s），照常启动，只提醒" % (why or "没有空余槽位")

    # ---------- claiming ----------
    def claim(self, v, channel):
        """Push claim-K.json on the newest state, or say why not."""
        sid, nonce = v["id"], "n%016x" % random.SystemRandom().getrandbits(64)
        job = {}

        def build(tip):
            job.clear()
            s = hq.Snap(self.co, tip, self.co.heads)
            if self.home.stopped() or s.paused():
                raise CoordError("paused", "已停止或暂停", 1)
            views = s.views()
            p, t = s.find(sid)
            now = next(x for x in views if x["id"] == sid)
            if now["attempt"] != v["attempt"] or self.plan(now, t) != channel:
                raise CoordError("taken", "%s 刚被改动过，现在是“%s”，不认领" % (sid, hq.STATES[now["state"]]), 1)
            if p["pack"]["repo"] != self.repo:
                raise CoordError("repo_mismatch", "仓库不符", 1)
            full = self.room([x for x in views if x["id"] != sid], now["platform"])
            if full:
                raise CoordError("full", full, 1)
            att = t["attempts"][now["attempt"]]["attempt"]
            d = "packs/%s/%s/a%d/" % (p["id"], sid, now["attempt"])
            files = self.co.blobs([s.tree[x][1] for x in (d + "prompt.md", d + "brief.md", att["tool"]) if x in s.tree])
            digest = [hashlib.sha256(files.get(s.tree.get(x, (0, 0))[1]) or b"").hexdigest() for x in (d + "prompt.md", d + "brief.md", att["tool"])]
            if digest[:2] != [att["prompt_sha256"], att["brief_sha256"]] or not att["tool"].endswith("-%s.py" % digest[2][:16]):
                raise CoordError("tampered", "%s 的提示词、任务说明或登记工具和发布时的哈希对不上，不派发" % sid, 1)
            k = now["claim"] + 1
            job.update(id=sid, pack_id=p["id"], attempt=now["attempt"], claim=k, platform=att["platform"], model=att["model"], effort=att["effort"],
                       channel=channel, title=now["title"], key="%s/a%d/%d" % (sid, now["attempt"], k), nonce=nonce, start_from=att["start_from"], start_branch=att.get("start_branch") or "hq/" + sid, code_branch=hq.branch_of(sid, t["attempts"][now["attempt"]]),
                       worker=sid if now["attempt"] == k == 1 else "%s-a%dc%d" % (sid, now["attempt"], k),      # 上次的目录和分支留着，不删也不撞
                       base=att["base_sha"], target=att["target"], owns=t["task"]["writes"] + t["task"]["convergent"], tasks=t["task"]["tasks"],
                       brief=(files[s.tree[d + "brief.md"][1]] or b"").decode("utf-8"))
            out = {d + "claim-%d.json" % k: dump(hq.record(
                "claim", pack_id=p["id"], id=sid, attempt=now["attempt"], claim=k, dispatcher=self.me, nonce=nonce, channel=channel,
                platform=att["platform"], model=att["model"], effort=att["effort"], claimed_at=now_utc()))}
            self.journal(job["key"], phase="claiming", **{x: y for x, y in job.items() if x not in ("brief", "key")})
            return out
        try:
            job_commit = self.co.transact(build, "认领 %s\n\nHQ-Actor: dispatcher:%s" % (sid, self.me))
        except CoordError as e:
            if e.code == "push_unknown":                     # 说不清推上去没有：留着日志，下一轮核对
                self.reconcile = True
                if sid in self.retry:                        # 这次重派由核对接着做，不能再认领一次
                    self.retry.discard(sid)
                    say("%s 的重派认领不知道写上去没有：写上去了会接着启动，没写上去要再运行一次 --retry" % sid)
            elif job:
                self.journal(job["key"])
            raise
        self.retry.discard(sid)
        job["commit"] = job_commit
        self.journal(job["key"], phase="claimed", commit=job_commit)
        return job

    # ---------- starting ----------
    def open_seat(self, v):
        """Open the CLI without the prompt and wait until it names the right cloud project: (seat, None) or (None, problem).
        Not being able to tell is a problem too. Nothing of the task reaches the CLI here."""
        be, pr = self.ready(v["platform"])
        base = "logs/%s-a%d-" % (v["id"], v["attempt"])
        seat = {"id": v["id"], "be": be, "model": v["model"], "effort": v["effort"], "log": self.home.path(base + "check.log"),
                "cli_log": self.home.path(base + "%d.cli.log" % time.time_ns())}         # 每次一个新文件：旧日志里的项目名不能算数
        try:
            seat["term"] = Terminal(be.argv(dict(seat, slug=self.slug)), pr["cwd"])
        except OSError as e:
            return None, ("cli_missing", "启动不了 %s 的 CLI" % v["platform"], str(e))
        end, since, problem = time.monotonic() + be.OPEN_S, None, None
        while not problem:
            alive = seat["term"].alive()
            got = self.look_at(seat)
            now = time.monotonic()
            since = (since or now) if got == "ok" else None
            if self.halt or self.home.stopped():
                problem = ("interrupted", "核对云端项目时收到停止，没有发送", "")
            elif isinstance(got, tuple):
                problem = got
            elif not alive:
                problem = ("cli_failed", "CLI 还没报出云端项目就退出了（退出码 %s），没有发送" % seat["term"].proc.returncode, "")
            elif since and now - since >= be.SETTLE_S:
                return seat, None
            elif now > end:
                problem = ("project_unconfirmed", "等了 %d 秒，确认不了 agy 用的是不是云端项目 %s，没有发送" % (be.OPEN_S, self.slug), "")
            else:
                time.sleep(0.1)
        seat["term"].kill()
        self.save_log(seat)
        return None, problem

    def look_at(self, job):
        """The backend's verdict on a CLI that is open: None, "ok" or (code, message, detail for this machine only)."""
        text = job["term"].text()
        got = job["be"].check(self.cli_text(job, True), text, self.slug)
        hit = None if isinstance(got, tuple) else job["be"].failure(re.sub(r"\s+", "", text))
        return hit + ("",) if hit else got

    def refuse(self, v, problem):
        """The check before claiming did not pass: the task stays as it is, and the platform pauses."""
        code, message, detail = problem
        if code == "interrupted":
            return
        again = self.rechecks.get(v["platform"])
        wait = self.block(v["platform"], code, message)
        self.waiting = self.waiting or wait is not None
        if again and self.notes.get("refuse:" + v["platform"]) == code:       # 定期重新检查，结果没变：不再报
            return
        self.notes["refuse:" + v["platform"]] = code
        self.bad += 1
        say("%s 没有认领，任务内容没有发送：%s（%s）%s" % (v["id"], message, code, "。" + detail if detail else ""))
        self.offer_local(v["id"], v["id"] in self.retry)
        self.say_block(v["platform"], wait)

    def block(self, platform, code, why):
        """Stop sending to a platform; returns the seconds until it is tried again, None for the rest of this run."""
        until, wait = self.blocked.get(platform, (0, "", ""))[0], None
        if until is None:
            return None
        if code == "busy":
            wait = BUSY_WAIT_S
        elif code in PROJECT + FULL:
            if until > time.monotonic():           # 同一次故障里先后失败的几个任务，只算停一次
                return until - time.monotonic()
            n = self.rechecks[platform] = self.rechecks.get(platform, 0) + 1
            wait = BUSY_WAIT_S * min(6, 2 ** (n - 1))
        self.blocked[platform] = (None if wait is None else time.monotonic() + wait, why, code)
        return wait

    @staticmethod
    def say_block(platform, wait):
        say("%s 的云端先不再派任务%s" % (platform, "，这次运行里都不再试" if wait is None else "，%d 分钟后自动重新检查；已经失败的任务不会自动重派" % max(1, round(wait / 60))))

    def send(self, job, prompt):
        """Type the prompt into the CLI whose project was confirmed. False when nothing was sent."""
        be, term = job["be"], job["term"]
        got = self.look_at(job)                              # 认领要花几秒，发之前再看一眼
        if got != "ok" or not term.alive():
            code, message, detail = got if isinstance(got, tuple) else ("project_unconfirmed", "发送前又确认不了云端项目了，没有发送", "")
            if detail:
                say("%s：%s" % (job["id"], detail))
            self.finish(job, "failed", code, message)
            return False
        self.journal(job["key"], phase="launching", launched_at=job["launched_at"])
        try:
            term.type(prompt)
        except OSError as e:
            self.finish(job, "failed", "cli_failed", "提示词没能输入进 CLI，没有发送：%s" % e)
            return False
        end, taken = time.monotonic() + SENT_S, False
        while time.monotonic() < end and term.alive() and not self.halt:       # 发错项目、名额已满，一两秒内就看得出来
            if isinstance(self.look_at(job), tuple):
                break
            if not taken and be.sent(self.cli_text(job, True)):
                taken, end = True, min(end, time.monotonic() + be.SETTLE_S)
            time.sleep(0.1)
        return True

    def launch(self, job, seat=None):
        self.launched += 1
        if job["channel"] == "local":
            return self.launch_local(job)
        be, pr = self.ready(job["platform"])
        base = self.home.path(os.path.join("logs", job["key"].replace("/", "-")))
        job.update(cli_log=base + ".cli.log", log=base + ".log", launched_at=now_utc(), t0=time.monotonic(), be=be)
        prompt = hq.bootstrap(self.co.branch, job["commit"], job["pack_id"], job["id"], job["attempt"], job["claim"])
        checked = hasattr(be, "check")
        if checked and not seat:                             # 上次认领了、没来得及启动的：同样要先核对
            seat, problem = self.open_seat(job)
            if not seat:
                if problem[2]:
                    say("%s：%s" % (job["id"], problem[2]))
                self.finish(job, "failed", *problem[:2])
                return None
        if checked:
            job.update(term=seat["term"], cli_log=seat["cli_log"])
        if self.home.stopped():                              # 认领之后、启动之前收到停止
            self.finish(job, "failed", "interrupted", "认领后收到停止，没有启动")
            return None
        if checked:
            if not self.send(job, prompt):
                return None
        else:
            argv = be.argv(dict(job, prompt=prompt, slug=self.slug))
            self.journal(job["key"], phase="launching", launched_at=job["launched_at"])
            try:
                job["term"] = Terminal(argv, pr["cwd"])
            except OSError as e:
                say("启动不了 %s：%s" % (argv[0], e))
                self.finish(job, "failed", "cli_missing", "启动不了 %s 的 CLI" % job["platform"])
                return None
        self.journal(job["key"], phase="launched", pid=job["term"].proc.pid)
        self.active[job["key"]] = job
        if checked and isinstance(self.look_at(job), tuple):                    # 刚发就看出不对：马上登记，别再派下一个
            self.watch_cloud(job, None)
            return None
        say("已启动 %s（%s · %s · %s），等开工标记" % (job["id"], job["platform"], job["model"], job["effort"] or "默认深度"))
        self.put_dispatch(job, "launched")
        return job

    def finish(self, job, state, code="", message="", ref=""):
        """End this machine's part of a claim: 'started' or a dispatch record that says failed / unknown."""
        hold = state == "started" and not self.a.detach and getattr(job["be"], "HOLD", False) and job["term"].alive()
        if job.get("term") and not hold:
            job["term"].kill()
            self.save_log(job)
        self.active.pop(job["key"], None)
        if state == "started":
            self.fails, self.round_over = 0, True
            self.unsent.pop(job["key"], None)
            if job["channel"] == "cloud":
                self.rechecks.pop(job["platform"], None)
                self.nudger.watch(job)
            if hold:
                self.held[job["key"]] = dict(job, held=time.monotonic())
            say("已开工 %s；%s" % (job["id"], "本地进程连到交付为止，提前退出不影响云端" if hold else "本地进程已断开，云端继续跑"))
        else:
            self.bad += 1
            self.fails += code not in FULL                   # 名额满了会停一阵再试，不算进“连续失败就停”
            say("%s %s：%s（%s）" % ("启动失败" if state == "failed" else "启动不明", job["id"], message, code))
            if state == "failed" and job["channel"] == "cloud":
                self.offer_local(job["id"], True)
            self.put_dispatch(job, state, code, message, ref)
            if code in PLATFORM_WIDE and job["channel"] == "cloud":
                self.say_block(job["platform"], self.block(job["platform"], code, message))
        self.journal(job["key"])

    def offer_local(self, sid, retry):
        """Moving a task to this machine is the user's decision: name the command, never do it."""
        say("不会自动改到本机。要在这台电脑上跑 %s，运行：\n%s" % (sid, self.command(
            "--where local --allow-local --task %s%s" % (sid, " --retry " + sid if retry else ""))))

    def command(self, args):
        """This script with `args`, ready to paste into any terminal."""
        return "python3 %s %s --repo %s" % (shlex.quote(os.path.join(HERE, "dispatch.py")), args, shlex.quote(self.ctx.top))

    def drop(self, key, why):
        job = self.held.pop(key)
        job["term"].kill()
        self.save_log(job)
        say("%s %s，断开本地进程" % (job["id"], why))

    def expire(self):
        """Needs no network: let go of processes that ended by themselves or were held long enough."""
        for key, job in list(self.held.items()):
            if not job["term"].alive():
                self.drop(key, "的本地进程已自己退出")
            elif time.monotonic() - job["held"] >= HOLD_MAX_MIN * 60:
                self.drop(key, "连了 %g 分钟还没交付" % HOLD_MAX_MIN)

    def release(self, views):
        """Let go of processes whose task is no longer running."""
        for key, job in list(self.held.items()):
            v = views.get((job["id"], job["attempt"]))
            if not v or v["state"] != "started":
                self.drop(key, hq.STATES[v["state"]] if v else "不再跟踪")

    def save_log(self, job):
        """Keep the end of the terminal output with secrets blanked, and the lines of the CLI's own log that say what
        happened; drop the rest of that log."""
        try:
            fd = os.open(job["log"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(cx.SECRET_HINTS.sub("[已隐藏]", scrub(job["term"].text()))[-100000:])
                if hasattr(job["be"], "evidence"):
                    fh.write("\n--- CLI 日志里的关键几行 ---\n" + cx.SECRET_HINTS.sub("[已隐藏]", scrub("\n".join(job["be"].evidence(self.cli_text(job, True))))) + "\n")
            os.unlink(job["cli_log"])
        except OSError:
            pass

    def cli_text(self, job, whole=False):
        try:
            with open(job["cli_log"], "rb") as fh:
                fh.seek(0, 2)
                fh.seek(0 if whole else max(0, fh.tell() - 200000))
                return fh.read().decode("utf-8", "replace")
        except OSError:
            return ""

    def watch_cloud(self, job, view):
        """Look at one cloud launch: started, gone, failed, or still waiting."""
        if view and view["state"] in hq.TERMINAL:
            say("%s 已%s，断开本地进程" % (job["id"], hq.STATES[view["state"]]))
            job["term"].kill()
            self.save_log(job)
            self.active.pop(job["key"], None)
            self.journal(job["key"])
            return
        if view and view["started"]:
            return self.finish(job, "started")
        alive, text = job["term"].alive(), job["term"].text()
        log = self.cli_text(job)
        ref = job["be"].created(log) or job["be"].created(text)
        got = job["be"].check(self.cli_text(job, True), text, self.slug) if hasattr(job["be"], "check") else None
        if isinstance(got, tuple):                           # 发出去以后再核对一次；这几种都能确定没有正常开始
            code, message, detail = got
            if code in PROJECT:
                say("%s 发进了别的云端项目。%s；会话 %s。断开本地进程不会停掉云端会话：到 Antigravity 打开那个项目，停掉这个会话" % (
                    job["id"], detail or "实际进了哪个项目，看 " + job["log"], ref or "ID 没查到，按时间找最新的一个"))
                message += "。任务可能已经发进去：要到那个项目里手动停掉会话，项目名在派发那台机器的终端输出和本机日志里"
            elif detail:
                say("%s：%s" % (job["id"], detail))
            return self.finish(job, "failed", code, message, ref)
        squeezed, maybe = re.sub(r"\s+", "", text), getattr(job["be"], "MAY_HAVE_STARTED", None)
        maybe = bool(maybe and re.search(maybe, squeezed, re.I))
        hit = job["be"].failure(squeezed)                    # 只看界面：CLI 自己的日志里，正常启动也会出现“没登录”
        if hit:
            return self.finish(job, "unknown" if maybe or ref and hit[0] != "project_not_found" else "failed", hit[0], hit[1], ref)
        waited = (time.monotonic() - job["t0"]) / 60.0
        limit = self.a.start_timeout if self.a.start_timeout is not None else job["be"].START_TIMEOUT_MIN
        done = not alive and ref and job["term"].proc.returncode == 0 and getattr(job["be"], "EXITS_WHEN_CREATED", False)
        if not alive and not done and waited * 60 > job.setdefault("grace", waited * 60 + 2 * self.interval):
            code = job["term"].proc.returncode               # 输出只留在本机日志：协同分支可能是公开的
            say("%s 的输出结尾：%s" % (job["id"], cx.SECRET_HINTS.sub("[已隐藏]", " ".join(text.split()))[-300:]))
            return self.finish(job, "unknown" if ref or code == 0 or maybe else "failed", "cli_failed",
                               "CLI 已退出（退出码 %s），没看到开工标记；输出在派发那台机器的本机日志里" % code, ref)
        if waited > limit:
            return self.finish(job, "unknown", "start_timeout", "启动 %d 分钟还没有开工标记" % waited, ref)

    # ---------- local channel ----------
    def worker(self, *args):
        p = subprocess.run(["bash", os.path.join(HERE, "cli-worker.sh")] + list(args), cwd=self.ctx.top, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, env=cli_env())
        return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")

    def stop_worker(self, j):
        """Stop the worker an earlier run left behind for a claim that is over. False when it still runs."""
        wid = j.get("worker") or j["id"]

        def running():
            rc, out, _ = self.worker("status", "--id", wid)
            try:
                st = json.loads(out) if rc == 0 else {}
                return st.get("state") == "running" or bool((st.get("stop") or {}).get("survivors_n"))
            except ValueError:
                return True
        if j["phase"] not in ("launching", "launched") or not running():
            return True
        say("%s 已经返工、取消或结束，停掉上次留下的本机任务 %s；改动留在 .hq/worktrees/%s" % (j["id"], wid, wid))
        self.worker("stop", "--id", wid)
        return not running()

    @staticmethod
    def branch(job):
        return job.get("code_branch") or "hq/" + job["id"]   # 旧版本留下的日志没有这一项

    def exec_ns(self, job):
        return argparse.Namespace(task="%s/%s/a%d" % (job["pack_id"], job["id"], job["attempt"]), claim=job["claim"], executor="cli-worker（本机）",
                                  model=job["model"], depth=job["effort"], code_branch=job.get("code_branch"), steps=None, review_round=None)

    def local_start(self, job):
        """The commit a local worker starts from: the attempt's start, plus record-only commits already on hq/<id>,
        so that its work can be pushed there without force."""
        co, start = self.co, job["start_from"]
        head, cand = hq.code_candidate(co, self.branch(job))
        if not co.rev(start):
            co.fetch_refs("+refs/heads/%s:refs/remotes/%s/%s" % (job["start_branch"], co.remote, job["start_branch"]))
        if not head or co.is_ancestor(head, start):
            return start
        if co.is_ancestor(cand, start):                      # 起点里已有它的代码，只差空的登记提交：并进来，文件不变
            return head if cand == start else co.out("commit-tree", start + "^{tree}", "-p", start, "-p", head, env=co.identity(),
                                                     input="chore: 并入登记记录".encode("utf-8"))
        hq.fetch_target(self.ctx, job["target"])             # 登记记录下面只有目标分支自己的提交，也可以接着用
        if co.is_ancestor(start, cand) and co.is_ancestor(cand, "refs/remotes/%s/%s" % (co.remote, job["target"])):
            return head
        raise CoordError("diverged", "远端 %s 上有起点里没有的提交，做完也推不上去" % self.branch(job), 1)

    def launch_local(self, job):
        brief = self.home.path(os.path.join("logs", job["key"].replace("/", "-") + ".brief.md"))
        with open(brief, "w", encoding="utf-8") as fh:
            fh.write(job["brief"])
        job.update(launched_at=now_utc(), t0=time.monotonic())
        self.journal(job["key"], phase="launching", launched_at=job["launched_at"])
        try:
            start = self.local_start(job)
        except CoordError as e:
            say("%s 没有启动：%s" % (job["id"], e))
            if e.code == "diverged":
                self.finish(job, "failed", "local_refused", str(e))
            else:
                self.finish(job, "failed", "interrupted", "取不到代码的起点，没有启动")
            return None
        args = ["start", "--id", job["worker"], "--cli", LOCAL_CLI[job["platform"]], "--model", job["model"], "--brief", brief, "--base", start]
        if job["effort"]:
            args += ["--effort", job["effort"]]
        for x in job["owns"]:
            args += ["--owns", x]
        job["start"] = start
        self.journal(job["key"], start=start)
        rc, _out, err = self.worker(*args)
        if rc != 0:
            say("cli-worker 没有启动 %s：%s" % (job["id"], cx.SECRET_HINTS.sub("[已隐藏]", " ".join(err.split()))[-400:]))
            self.finish(job, "failed", "local_refused", "cli-worker.sh 拒绝启动（退出码 %d），原因在派发那台机器的终端输出里" % rc)
            return None
        self.journal(job["key"], phase="launched")
        self.active[job["key"]] = job
        say("已在本机启动 %s（%s · %s · %s）" % (job["id"], job["platform"], job["model"], job["effort"]))
        ns, self.fails = self.exec_ns(job), 0
        try:
            cx.put_record(self.co, ns, cx.start_record(self.co, ns, job["id"], job["attempt"]))
        except CoordError as e:                              # 收尾时会再写一次
            say("%s 的开工标记没写上：%s" % (job["id"], e))
        return job

    def push_work(self, job, head, br):
        """True: pushed. False: it cannot be pushed. None: look again later. Raises only when the remote cannot be reached,
        so one task that cannot be pushed never stops the others."""
        rc, _, err = self.co.git("push", "-q", self.co.remote, "%s:refs/heads/%s" % (head, br), timeout=300)
        if rc == 0 or self.co.ls_remote("refs/heads/" + br).get(br) == head:
            return True
        job["pushes"] = job.get("pushes", 0) + 1
        say("%s 推不上 %s：%s" % (job["id"], br, cx.SECRET_HINTS.sub("[已隐藏]", scrub(" ".join(err.split())))[-300:]))
        if re.search(r"non-fast-forward|fetch first", err) or job["pushes"] >= 5:
            return False
        job["next"] = time.monotonic() + 10 * self.interval
        return None

    def own_commits(self, job, head, commit):
        """Is there anything on the branch besides the one commit cli-worker made and checked itself?"""
        start = job.get("start") or job["base"]
        if commit.get("result") == "no_changes":
            return int(commit.get("ahead") or 0) > 0 and head != job["base"]
        rc, out, _ = self.co.git("rev-list", "--count", "%s..%s" % (start, head), env={"GIT_NO_REPLACE_OBJECTS": "1"})
        return rc != 0 or out.strip() != b"1" or head != commit.get("sha")

    def check_own(self, job, head, wrapped):
        """(number of commits the worker made itself, self_commit_problems of what this attempt added); None: look again later."""
        co, base = self.co, job["base"]
        start, tip = job.get("start") or base, "refs/remotes/%s/%s" % (co.remote, job["target"])      # 旧版本的日志没有 start
        real, rc = {"GIT_NO_REPLACE_OBJECTS": "1"}, 1        # 目标分支没了：本机留下的 tip 可能被 worker 挪过，不能拿来比
        try:
            hq.fetch_target(self.ctx, job["target"])
            rc, out, _ = co.git("merge-base", head, tip, env=real)
        except CoordError as e:
            if job["target"] in co.ls_remote("refs/heads/" + job["target"]):      # 断网会在这里抛出，等下一轮
                job["fetches"] = job.get("fetches", 0) + 1
                if job["fetches"] >= 5:                      # 远端好好的，是本机取不下来：不拖住别的任务
                    return 1, ["取不到目标分支 %s，核对不了：%s" % (job["target"], cx.SECRET_HINTS.sub("[已隐藏]", scrub(" ".join(str(e).split())))[-300:])]
                job["next"] = time.monotonic() + 10 * self.interval
                return None
        clean = out.decode("ascii").strip() if rc == 0 else base
        if co.git("merge-base", "--is-ancestor", base, clean, env=real)[0] != 0:
            clean = base                                     # 目标分支被退回过：不和比基线更旧的比
        known = [tip] if rc == 0 else []
        rc, out, _ = co.git("rev-list", "--count", head, "^" + start, *["^" + x for x in known], env=real)
        n = int(out) - wrapped if rc == 0 else 1
        return n, self_commit_problems(co, start, head, job.get("owns"), clean, known) if n else []

    def watch_local(self, job, view):
        wid = job.get("worker") or job["id"]
        if view is None or view["state"] in hq.TERMINAL:
            say("%s 已结束或取消，停掉本机任务；改动留在 .hq/worktrees/%s" % (job["id"], wid))
            self.worker("stop", "--id", wid)
            self.active.pop(job["key"], None)
            self.journal(job["key"])
            return
        if time.monotonic() < job.get("next", 0):
            return
        job["next"] = time.monotonic() + min(5, self.interval)
        rc, out, err = self.worker("status", "--id", wid)
        try:
            st = json.loads(out)
        except ValueError:
            st = {"state": "unknown"}
        if st.get("state") == "running":
            if time.monotonic() >= job.setdefault("beat", time.monotonic() + BEAT_S):
                job["beat"] = time.monotonic() + BEAT_S
                try:
                    cx.put_beat(self.co, self.exec_ns(job), None, True)
                except CoordError as e:                      # 只是报个平安：写不上下次再报
                    self.note_once("beat:" + job["id"], "%s 的进展没报上：%s" % (job["id"], e))
            return
        ns, co, br = self.exec_ns(job), self.co, self.branch(job)
        commit = st.get("commit") or {}
        head = co.rev("refs/heads/hq/" + wid)
        rec = {"schema": cx.SCHEMA, "id": job["id"], "attempt": job["attempt"], "claim": job["claim"], "kind": "result", "code_branch": br,
               "executor": ns.executor, "model": job["model"], "effort": job["effort"], "finished_at": now_utc()}
        finished = st.get("state") == "done" and bool(head)
        done = finished and commit.get("result") == "committed"
        own, bad = 0, []                                     # worker 自己提交过的，代提交不看：核对过再算交付
        if (done or finished and commit.get("result") == "no_changes") and self.own_commits(job, head, commit):
            got = self.check_own(job, head, done and head == commit.get("sha"))
            if got is None:
                return
            own, bad = got
            done = not bad and (done or own > 0)             # 只是跟上了目标分支，自己什么都没做：不算交付
        pushed = done and self.push_work(job, head, br)
        if pushed is None:
            return
        if done and not pushed:
            rec.update(status="FAILED", reason="blocked", note="做完了，但推不上 %s（原因在派发那台机器的终端输出里）；提交 %s 留在那台电脑的分支 hq/%s" % (br, head, wid))
        elif done:
            extra = commit.get("unowned") or []
            risks = ["worker 自提交 %d 个提交，已核验写界" % own] if own else []
            risks += ["归属外的改动没有提交：%s" % printable(", ".join(map(str, extra)))[:500]] if extra else []
            rec.update(status="DONE", done=job["tasks"], remaining="none", target="", base=job["base"], candidate=head,
                       diff_stat=co.out("diff", "--no-renames", "--shortstat", job["base"], head) or "0 files changed", review="未独立审查",
                       ci=cx.NOT_PROVIDED, cleanup="worktree 保留在本机 .hq/worktrees/%s" % wid,
                       risks="；".join(risks) or "none", minutes=st.get("minutes"))
        elif bad:
            rec.update(status="FAILED", reason="blocked", note="worker 自提交 %d 个提交，没有推送：%d 处越过写界或含禁提交项：%s；提交 %s 留在那台电脑的分支 hq/%s" % (
                own, len(bad), "、".join(bad)[:500], head, wid))
        else:
            rec.update(status="FAILED", reason="aborted", note="本机执行没有交付（%s，%s）：看 cli-worker.sh status --id %s" % (
                st.get("state"), commit.get("result") or "没有提交", wid))
        cx.put_record(co, ns, rec)
        self.active.pop(job["key"], None)
        self.journal(job["key"])
        say("本机任务 %s 结束：%s" % (job["id"], rec["status"]))
        if rec["status"] != "DONE":
            self.bad += 1

    # ---------- loop ----------
    def recover(self, snap):
        """Pick up what an earlier run left behind. Anything that may have started is never started again."""
        fails = self.fails
        for key, j in list((self.home.read("journal.json", {}) or {}).items()):
            if key in self.active:
                continue
            v = None
            try:
                _p, t = snap.find(j["id"])
                v = hq.derive_task(_p, t)
                a = t["attempts"].get(j["attempt"], {})
                c = a.get("claims", {}).get(j["claim"])
            except CoordError:
                t, a, c = None, {}, None
            open_ = c and c["nonce"] == j["nonce"] and not (t["cancel"] or a.get("verdict") or a.get("result") or a.get("card"))
            job = dict(j, key=key)
            if not open_ or (a.get("start") and j["channel"] == "cloud"):
                if j["channel"] == "local" and not self.stop_worker(j):
                    self.bad += j["id"] not in self.leftover
                    self.leftover.add(j["id"])               # 日志留着，下一轮再停；停掉之前不派它的新尝试
                    self.reconcile = True
                    continue
                self.leftover.discard(j["id"])
                self.journal(key)
            elif j["channel"] == "local" and j["phase"] in ("launching", "launched"):
                rc, _o, _e = self.worker("status", "--id", j.get("worker") or j["id"])
                if rc == 0:
                    say("接着等本机任务 %s" % j["id"])
                    self.active[key] = job
                else:
                    self.finish(job, "failed", "interrupted", "派发器中断，本机任务没有启动")
            elif j["phase"] in ("claiming", "claimed"):       # 启动之前一定先记 launching，所以这里可以确定没启动过
                # 只有它仍是最新一次认领、还在“已认领”、离判定不明还早，才接着启动；否则别处可能已经重派
                fresh = (hq.minutes_since(c["claimed_at"], hq.datetime.datetime.now(hq.datetime.timezone.utc)) or 0) < hq.CLAIM_STALE_MIN - 10
                same = (v["state"], v["attempt"], v["claim"], self.where(v)) == ("claimed", j["attempt"], j["claim"], j["channel"])
                pr = self.ready(j["platform"])[1] if j["channel"] == "cloud" and same and fresh and self.wanted(v) else None
                if not pr or not pr["ok"] or self.home.stopped() or snap.paused():
                    self.finish(job, "failed", "interrupted", "派发器中断，没有启动")
                    continue
                say("继续启动上次已认领、还没启动的 %s" % j["id"])
                self.launch(dict(job, commit=snap.commit))
            else:
                self.finish(job, "unknown", "interrupted", "派发器在启动过程中中断，不知道云端会话有没有建出来")
        self.fails = fails                                   # 上次留下的不算这次的连续失败

    def views(self, snap):
        out = {}
        for p, t in snap.tasks():
            v = hq.derive_task(p, t)
            a = t["attempts"].get(v["attempt"]) or {}
            out[v["id"], v["attempt"]] = dict(v, started=bool(a.get("start") or a.get("result")))
        return out

    def start_some(self, snap):
        """Claim and launch while there is room."""
        self.waiting = False
        for v, _p, t in self.candidates(snap):
            if self.home.stopped():
                return
            if self.launched >= self.a.limit:
                self.note_once("limit", "这次运行已启动 %d 个，到了 --limit" % self.launched)
                return
            if self.fails >= MAX_FAILS:
                self.note_once("fails", "连续 %d 次启动失败，停止派发：先处理上面的原因" % self.fails)
                return
            plat, channel = v["platform"], self.plan(v, t)
            gap, seat = self.cloud_gap(plat) if channel == "cloud" else None, None
            if channel == "local":
                why = self.local_gap(v)
                if why:
                    self.waiting = self.waiting or self.home.local_ok(self.a.allow_local)
                    self.note_once("slot:" + v["id"], "%s %s" % (v["id"], why))
                    continue
                warn = self.local_warning()
                if warn:
                    self.note_once("res:" + v["id"], "%s %s" % (v["id"], warn))
            elif gap:
                self.waiting = self.waiting or self.blocked.get(plat, (None,))[0] is not None
                if plat not in self.blocked and v["id"] not in self.gaps:      # 探测就没过；启动后才发现的，当时已经报告过
                    say("%s 没有认领：%s 的云端在这台机器上用不了（%s）：%s" % (v["id"], plat, gap[0], gap[1]))
                    self.offer_local(v["id"], v["id"] in self.retry)
                    self.bad += 1
                    self.gaps.add(v["id"])
                continue
            try:
                if channel == "cloud" and hasattr(self.ready(plat)[0], "check"):
                    fresh = self.ctx.snap()                  # 打开 CLI 可能就占一个环境名额：先看有没有空位
                    full = self.room([x for x in fresh.views() if x["id"] != v["id"]], plat)
                    if full or fresh.paused():
                        raise CoordError("full" if full else "paused", full or "已停止或暂停", 1)
                    seat, problem = self.open_seat(v)
                    if not seat:
                        self.refuse(v, problem)
                        if self.halt:
                            return
                        continue
                    if self.notes.pop("refuse:" + plat, None):
                        say("%s 的云端项目核对通过，恢复派发" % plat)
                job = self.claim(v, channel)
            except CoordError as e:
                if seat:                                     # 没认领成：关掉刚打开的 CLI，里面什么都没输入过
                    seat["term"].kill()
                    self.save_log(seat)
                if e.code == "full":
                    self.note_once("full:" + plat, "%s：%s 先等着" % (e, v["id"]))
                    continue
                if e.code == "paused":
                    return
                if e.exit_code == 1:
                    say(str(e))
                    continue
                raise
            self.launch(job, seat)

    def banner(self):
        a = self.a
        say("仓库 %s，协同分支 %s（来自%s），派发器 %s" % (self.repo, self.co.branch, self.ctx.branch_source, self.me))
        say("在途上限 %d%s；这次最多启动 %d 个；%s；筛选：%s；本机执行：%s" % (
            self.max, "".join("，%s %d" % kv for kv in sorted(self.caps.items())), a.limit,
            "每 %g 秒看一次" % self.interval if a.watch else "只派一轮",
            "，".join(x for x in (a.only, a.pack, a.task) if x) or "无",
            "允许，同时最多 %d 个" % self.max_local if self.home.local_ok(a.allow_local) else "不允许"))
        if a.where:
            say("这次运行按 --where %s 派发，不看任务发布时写的方式；必须本地的任务仍在本机跑" % ("local" if a.where == "local" else "auto"))

    def run(self):
        try:
            return self.loop()
        finally:
            self.nudger.close()
            if self.present and self.online:
                self.presence(None, "offline")
            for key in list(self.held):
                self.drop(key, "不再跟踪")
            if self.home.lock_fh:
                self.home.lock_fh.close()

    def loop(self):
        if self.home.stopped():
            raise CoordError("stopped", "这台机器上的派发已停止，先运行 dispatch.py --resume", 2)
        self.authorize()
        if not self.home.lock():
            raise CoordError("running", "这台机器上已有派发器在跑这个仓库（pid %s），不再起第二个" % self.home.running(), 2)
        self.banner()
        stop = self.halt
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):      # 关掉终端窗口也要正常收尾
            signal.signal(sig, lambda *_: stop.append(1))
        last, delay, next_poll, again = None, self.interval, 0, True
        while True:
            if stop:
                left, views = [j for j in self.active.values() if j.get("term")], {}
                if left and self.online:                     # 可能刚刚开工，还没来得及看到
                    try:
                        views = self.views(self.ctx.snap())
                    except CoordError:
                        pass
                for job in left:
                    if (views.get((job["id"], job["attempt"])) or {}).get("started"):
                        self.finish(job, "started")
                    else:
                        self.finish(job, "unknown", "interrupted", "派发器被中断，还没等到开工标记")
                say("派发器退出；已在云端跑的任务不受影响")
                return 1 if self.bad else 0
            if time.monotonic() < next_poll:
                time.sleep(min(0.3, self.interval))
                continue
            self.expire()
            try:
                self.flush()
                heads = self.co.ls_remote(self.co.ref, "refs/heads/hq/*")
                if heads != last or again or self.active or self.held or self.reconcile or self.waiting or self.nudger.pending():
                    last, again = heads, self.look()
                if delay != self.interval:
                    say("远端恢复")
                delay, self.online = self.interval, True
            except CoordError as e:
                if e.exit_code != 3 or e.code == "history_rewritten" or not (
                        self.a.watch or self.active or self.held or self.unsent or self.nudger.pending() or e.code == "push_unknown"):
                    raise
                delay, again, self.online = min(120, max(delay, 0.01) * 2), True, False
                say("取不到或写不上远端，%g 秒后再试，期间不派发：%s" % (delay, e))
            if self.done(again):
                return 1 if self.bad else 0
            next_poll = time.monotonic() + (min(1, delay) if again and delay == self.interval else delay)

    def look(self):
        """One look at a fresh snapshot: recover, follow what is running, start more. True when something was written,
        so that the next look sees the result."""
        snap = self.ctx.snap()
        if not snap.commit:
            self.note_once("none", "还没有发布过任务（远端没有 %s）" % self.co.branch)
            return False
        if self.reconcile:
            self.reconcile = False
            self.recover(snap)
        views = self.views(snap)
        self.release(views)
        self.nudger.step(snap, views)
        self.presence(snap)
        if self.a.plan:
            self.settle(snap, views)
        for job in list(self.active.values()):
            view = views.get((job["id"], job["attempt"]))
            if job["channel"] == "cloud":
                self.watch_cloud(job, view)
                continue
            try:
                self.watch_local(job, view)
            except CoordError as e:
                if e.exit_code == 3:
                    raise
                say("%s 的结果没有登记：%s" % (job["id"], e))      # 一个任务的问题不拖垮派发器
                self.active.pop(job["key"], None)
                self.journal(job["key"])
                self.bad += 1
        if snap.paused():
            self.note_once("pause", "协同分支已暂停：%s" % (snap.pause["reason"] or snap.pause["by"]))
        elif not self.home.stopped() and (self.a.watch or not self.round_over or self.cut):
            self.notes.pop("pause", None)
            self.cut = True
            self.start_some(snap)
            self.cut = False
        return self.co.basis["commit"] != snap.commit

    def settle(self, snap, views, following=False):
        """--plan: nothing of this pack can still change by waiting here."""
        now, quiet = hq.datetime.datetime.now(hq.datetime.timezone.utc), ("lost", "offline", "stuck")
        mine = {j["id"] for j in self.active.values()}
        silent = all(v["suspect"] in quiet or v["state"] == "dispatch_unknown" for v in views.values() if v["in_flight"])

        def over(v):
            if v["state"] not in ("published", "claimed", "launched", "started"):
                return True
            if v["suspect"] in hq.TAKE_BACK:                 # 再等也没用，让主会话来收回
                return True
            if v["id"] in mine:                              # 还在这台机器上跑、由这里盯着：电脑刚睡醒时看着像没消息，也不能丢下
                return False
            if v["suspect"] in quiet:
                return True
            if v["state"] != "published":
                return False
            if following:                                    # 那个派发器可能带着筛选，永远不会来取这个任务
                return bool(snap.paused()) or hq.minutes_since(v["created_at"], now) > hq.SILENT_MIN
            return bool(snap.paused()) or self.fails >= MAX_FAILS or v["id"] in self.gaps or self.launched >= self.a.limit or (
                silent and bool(self.room(list(views.values()), v["platform"]))) or (      # 名额全被没消息的任务占着
                self.where(v) == "local" and not self.home.local_ok(self.a.allow_local)) or (
                self.where(v) == "cloud" and v["platform"] in self.blocked and self.blocked[v["platform"]][2] not in ("busy",) + FULL)
        self.settled = time.monotonic() > self.deadline or all(over(v) for v in views.values() if v["pack_id"] == self.a.pack)

    def report(self):
        """The last line of --plan: what became of each task."""
        try:
            snap = self.ctx.snap()
        except CoordError as e:
            print(json.dumps({"ok": False, "pack_id": self.a.pack, "error": str(e), "next": "/hq --sync --status"}, ensure_ascii=False), flush=True)
            return 3
        views = sorted((v for v in snap.views() if v["pack_id"] == self.a.pack), key=lambda v: v["id"])
        ok = all(v["state"] in ("delivered", "accepted", "integrated") for v in views)
        print(json.dumps({"ok": ok, "pack_id": self.a.pack, "tasks": [{k: v[k] for k in ("id", "state", "suspect", "why", "next")} for v in views],
                          "next": "/hq --sync"}, ensure_ascii=False), flush=True)
        return 0 if ok else 1

    def follow_only(self):
        """Another dispatcher of this machine is running and will take the pack: just wait for the results."""
        say("这台机器上已有派发器在跑，由它来派；这里只等结果")
        fails = 0
        while not self.settled and not self.home.stopped():
            time.sleep(self.interval * min(8, 2 ** fails))
            try:
                snap = self.ctx.snap()
                self.settle(snap, self.views(snap), True)
                fails = 0
            except CoordError as e:
                if e.exit_code != 3 or e.code == "history_rewritten":
                    raise
                fails += 1

    def run_plan(self):
        """Publish a plan, run it, wait for it: one command for a main session on this machine."""
        a = self.a
        if a.only or a.task or a.pack or a.retry:
            raise CoordError("bad_arg", "--plan 只管这份计划里的任务，不能和 --only、--task、--pack、--retry 一起用", 2)
        if self.home.stopped():                              # 先确认能派，再发布
            raise CoordError("stopped", "这台机器上的派发已停止，没有发布。先运行 dispatch.py --resume", 2)
        self.authorize()
        argv = ["publish", "--plan", a.plan, "--repo", a.repo, "--remote", a.remote] + (["--branch", a.branch] if a.branch else []) + (["--where", a.where] if a.where else [])
        out = hq.cmd_publish(hq.Ctx(hq.parser().parse_args(argv)))
        a.pack, a.watch, a.where = out["pack_id"], True, None
        self.deadline = time.monotonic() + PLAN_MAX_MIN * 60
        say("已发布 %s：%s" % (a.pack, "、".join("%s（%s · %s · %s）" % (t["id"], t["platform"], t["model"], t["effort"]) for t in out["tasks"])))
        for w in out["warnings"]:
            say(w)
        try:
            if self.home.running():
                self.follow_only()
            else:
                self.run()
        except CoordError as e:                              # 已经发布了：照样说清批次号和每个任务的状态
            say(str(e))
        return self.report()

    def done(self, again):
        if self.a.plan and self.settled and not self.unsent:
            return True
        if self.active or self.unsent:
            return False
        if self.home.stopped():
            say("收到停止，派发器退出；已在云端跑的任务不受影响")
            return True
        if self.held or self.nudger.pending():
            return False
        if self.a.plan:
            return False
        if self.a.watch:
            return self.fails >= MAX_FAILS or self.launched >= self.a.limit
        return not again

    # ---------- one-shot commands ----------
    def target_platforms(self):
        return sorted(self.only) if self.only else list(hq.CLOUD)

    def setup_command(self, watch=True, allow_local=None):
        parts = ["--setup"]
        if watch:
            parts.append("--watch")
        loc = self.a.allow_local if allow_local is None else allow_local
        if loc:
            parts.append("--allow-local")
        if self.a.only:
            parts += ["--only", self.a.only]
        if self.a.branch:
            parts += ["--branch", self.a.branch]
        return self.command(" ".join(x if x.startswith("--") else shlex.quote(x) for x in parts))

    def preflight_info(self):
        """Read-only check of repo authorization, local execution permission, platform CLIs and workspace trust."""
        authorized = self.home.authorized()
        local_allowed = self.home.local_ok()
        stopped = self.home.stopped()
        platforms = {}
        for plat in self.target_platforms():
            be, pr = self.ready(plat)
            if not be:
                platforms[plat] = {"ok": False, "code": "no_cloud_channel", "message": hq.NO_CLOUD.get(plat, "没有云端适配"),
                                   "version": "", "trusted": None, "cwd": ""}
            else:
                has_trust = hasattr(be, "trusted")
                trusted_state = (False if pr["code"] == "untrusted_dir" else (True if pr["ok"] else None)) if has_trust else None
                platforms[plat] = {"ok": bool(pr["ok"]), "code": pr["code"], "message": pr["message"],
                                   "version": pr.get("version", ""), "trusted": trusted_state, "cwd": pr.get("cwd", "")}
        gaps = []
        if stopped:
            gaps.append({"kind": "stopped", "platform": None, "code": "stopped", "message": "本机派发已停止，需先运行 dispatch.py --resume"})
        if not authorized:
            gaps.append({"kind": "auth", "platform": None, "code": "not_authorized", "message": "当前仓库尚未在本机授权派发"})
        if self.a.allow_local and not local_allowed:
            gaps.append({"kind": "auth", "platform": None, "code": "local_not_allowed", "message": "尚未持久允许本机执行（--allow-local）"})
        if self.only:
            for plat, pinfo in platforms.items():
                if not pinfo["ok"]:
                    gaps.append({"kind": "platform", "platform": plat, "code": pinfo["code"], "message": pinfo["message"]})
        else:
            non_missing = False
            for plat, pinfo in platforms.items():
                if not pinfo["ok"] and pinfo["code"] != "cli_missing":
                    non_missing = True
                    gaps.append({"kind": "platform", "platform": plat, "code": pinfo["code"], "message": pinfo["message"]})
            if not any(pinfo["ok"] for pinfo in platforms.values()) and not non_missing:
                gaps.append({"kind": "platform", "platform": None, "code": "cli_missing",
                             "message": "未检测到任何已安装的云端平台 CLI（antigravity / claude / codex）"})
        ready = not gaps
        setup_cmd = self.setup_command(watch=True, allow_local=bool(self.a.allow_local or local_allowed))
        watch_parts = ["--watch"]
        if self.a.allow_local:
            watch_parts.append("--allow-local")
        if self.a.only:
            watch_parts += ["--only", shlex.quote(self.a.only)]
        if self.a.branch:
            watch_parts += ["--branch", shlex.quote(self.a.branch)]
        watch_cmd = self.command(" ".join(watch_parts))
        other_gaps = [g for g in gaps if g["kind"] != "stopped"]
        if ready:
            next_cmd = watch_cmd
        elif stopped:
            next_cmd = "%s && %s" % (self.command("--resume"), setup_cmd if other_gaps else watch_cmd)
        else:
            next_cmd = setup_cmd
        return {
            "ok": ready,
            "ready": ready,
            "repo": self.repo,
            "slug": self.slug,
            "repo_path": self.ctx.top,
            "branch": self.co.branch,
            "branch_source": self.ctx.branch_source,
            "stopped": stopped,
            "authorized": authorized,
            "local_allowed": local_allowed,
            "platforms": platforms,
            "gaps": gaps,
            "next_command": next_cmd,
            "setup_command": setup_cmd,
        }

    def preflight(self):
        info = self.preflight_info()
        if self.a.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print("派发器预检（只读）")
            print("  仓库      %s（%s）" % (info["repo"], info["repo_path"]))
            print("  协同分支  %s（来自%s）" % (info["branch"], info["branch_source"]))
            print("  仓库授权  %s" % ("已授权" if info["authorized"] else "未授权"))
            print("  本机执行  %s" % ("已长期允许" if info["local_allowed"] else "未长期允许"))
            if info["stopped"]:
                print("  停止标记  已停止（需先 --resume）")
            for plat, pinfo in info["platforms"].items():
                if pinfo["ok"]:
                    trust_txt = "，目录已信任" if pinfo["trusted"] is True else ""
                    print("  平台 %-12s ✓ %s%s" % (plat, pinfo["version"] or "就绪", trust_txt))
                else:
                    print("  平台 %-12s ✗ %s：%s" % (plat, pinfo["code"], pinfo["message"]))
            if info["gaps"]:
                print("\n存在 %d 项前置缺口：" % len(info["gaps"]))
                for g in info["gaps"]:
                    who = "[%s] " % g["platform"] if g["platform"] else ""
                    print("  - %s%s：%s" % (who, g["code"], g["message"]))
                print("\n请在真实终端执行这一条命令完成初始化并启动常驻派发器：\n%s" % info["next_command"])
            else:
                print("\n✓ 全部前置项已就绪。启动常驻派发器：\n%s" % info["next_command"])
        return 0 if info["ready"] else 1

    def setup(self):
        """Interactive one-command setup in a real TTY: authorize (with optional local), guide native CLI trust, optionally enter --watch."""
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise CoordError("not_tty", "交互式初始化（--setup）必须在真实终端里由你本人运行：\n%s" % self.setup_command(watch=self.a.watch), 2)
        if self.home.stopped():
            raise CoordError("stopped", "这台机器上的派发已停止，请先运行 %s" % self.command("--resume"), 2)
        if not self.home.authorized():
            if self.a.allow_local:
                want_local = True
            else:
                ans = input("是否同时长期允许本机执行（--allow-local，用于 must_local 或 --where local 任务）？[y/N]：").strip().lower()
                want_local = ans in ("y", "yes")
            self.authorize(local=want_local)
        elif self.a.allow_local and not self.home.local_ok():
            self.authorize(local=True)
        else:
            print("✓ 仓库授权已就绪：%s（本机执行：%s）" % (self.repo, "允许" if self.home.local_ok() else "不允许"))
        self.probes.clear()
        info = self.preflight_info()
        for plat, pinfo in info["platforms"].items():
            if pinfo["ok"]:
                print("✓ %s 已就绪（%s）" % (plat, pinfo["version"] or "ok"))
                continue
            if pinfo["code"] == "cli_missing":
                mark = "✗" if self.only else "-"
                print("%s %s：未安装（%s）" % (mark, plat, pinfo["message"]))
                continue
            if pinfo["code"] != "untrusted_dir":
                print("✗ %s：%s（%s）" % (plat, pinfo["message"], pinfo["code"]))
                continue
            be = backend(plat)
            if plat == "antigravity":
                print("提示：agy 不继承父目录信任（1.6.7 实测），每个仓库目录需各自信任一次；本脚本绝不会修改 settings.json 或代点信任框。")
            else:
                print("提示：%s 尚未信任 %s；本脚本绝不会修改其配置文件或代点信任框。" % (plat, self.dirs[0]))
            ans = input("是否现在前台拉起官方 %s CLI（目录：%s），由你本人确认目录信任后退出（Ctrl-C / /exit）再继续？[Y/n]：" % (plat, self.dirs[0])).strip().lower()
            if ans in ("", "y", "yes"):
                argv = be.trust_argv()
                subprocess.run(argv, cwd=self.dirs[0], env=outer_env())
                self.probes.pop(plat, None)
                _be, pr2 = self.ready(plat)
                if pr2["ok"]:
                    print("✓ %s 目录信任复检通过：%s" % (plat, pr2["cwd"]))
                else:
                    print("✗ %s 目录信任复检未通过（%s）：%s" % (plat, pr2["code"], pr2["message"]))
            else:
                print("已跳过 %s 目录信任；稍后可在 %s 手工运行 %s 完成信任。" % (plat, self.dirs[0], " ".join(be.trust_argv())))
        self.probes.clear()
        final = self.preflight_info()
        if not final["ready"]:
            print("\n仍有 %d 项前置缺口未解决：" % len(final["gaps"]))
            for g in final["gaps"]:
                who = "[%s] " % g["platform"] if g["platform"] else ""
                print("  - %s%s：%s" % (who, g["code"], g["message"]))
            return 1
        print("✓ 初始化完成，全部前置项已就绪。")
        if self.a.watch:
            print("正在进入常驻派发循环（--watch）...")
            return self.run()
        print("下一步：运行以下命令启动常驻派发器：\n%s" % final["next_command"])
        return 0

    def authorize(self, local=None):
        """`local`: also decide whether this machine may run tasks itself; None leaves that as it is."""
        if self.home.authorized() and (local is None or local == self.home.local_ok()):
            return
        cmd = self.command("--authorize%s" % (" --allow-local" if local else ""))
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise CoordError("not_authorized", "在 %s 派发%s，要你本人在终端里确认。运行：\n%s" % (self.repo, "" if local is None else "和本机执行的权限", cmd), 2)
        print("在这个仓库派发，请确认：\n  仓库      %s\n  协同分支  %s\n  在途上限  %d\n"
              "允许后，派发器会读取这个分支上的任务，用你已登录的账号启动云端会话。能往这个仓库推送的人都能让它启动任务，会消耗你的额度。\n"
              "任务有结果时，它还会给发布任务的主会话发一句固定的通知，让它来收（PLAYBOOK dispatch_notify: false 关闭）。\n"
              "%s\n授权只存在本机：%s" % (
                  self.repo, self.co.branch, self.max,
                  "本机执行  允许：标明必须本地的任务，和用 local 方式派的任务，会在这台电脑上用你的 CLI 直接跑。\n"
                  "          能往这个仓库推送的人都能让你的电脑执行任务说明里的事；隔离靠各 CLI 自己的沙箱和单独的工作目录。" if local
                  else "本机执行  只这一次运行允许（--allow-local），不记下来：这次的本机任务会在这台电脑上用你的 CLI 直接跑" if self.a.allow_local
                  else "本机执行  不允许", self.home.path("auth.json")))
        if input("输入 yes 允许：").strip().lower() != "yes":
            raise CoordError("not_authorized", "没有授权，未派发", 2)
        self.home.write("auth.json", {"repo": self.repo, "branch": self.co.branch, "local": bool(local), "at": now_utc()})
        print("已授权。")

    def dry_run(self):
        self.banner()
        snap = self.ctx.snap()
        if not snap.commit:
            say("还没有发布过任务（远端没有 %s）" % self.co.branch)
            return 0
        print(hq.basis_line(snap.basis))
        if snap.paused():
            say("协同分支已暂停，实际运行时不会派发")
        views = snap.views()
        for v, p, t in self.candidates(snap):
            head = "%s（%s · %s · %s）" % (v["id"], v["platform"], v["model"], v["effort"])
            channel = self.plan(v, t)
            gap = self.cloud_gap(v["platform"]) if channel == "cloud" else None
            full = self.room(views, v["platform"])
            if channel == "local":
                why = self.local_gap(v)
                warn = self.local_warning() if not why else None
                print("- %s：%s在本机用 cli-worker.sh 执行%s%s" % (
                    head, "必须本地（%s），" % v["must_local"] if v["must_local"] else "",
                    "。现在不行：" + why if why else "", "。注意：" + warn if warn else ""))
            elif gap:
                print("- %s：%s，%s" % (head, gap[0], gap[1]))
            elif full:
                print("- %s：等待，%s" % (head, full))
            else:
                be, pr = self.ready(v["platform"])
                argv = be.argv({"slug": self.slug, "model": v["model"], "effort": v["effort"], "cli_log": "<日志>", "prompt": "<启动提示词>"})
                print("- %s：在 %s 运行 %s%s" % (head, pr["cwd"], " ".join(map(shlex.quote, argv)),
                                              "，确认云端项目是 %s 以后才输入启动提示词" % self.slug if hasattr(be, "check") else ""))
                v["in_flight"] = True
                views = [v if x["id"] == v["id"] else x for x in views]
        return 0

    def status(self):
        h = self.home
        out = {"ok": True, "repo": self.repo, "branch": self.co.branch, "dispatcher": self.me, "running_pid": h.running(), "stopped": h.stopped(),
               "authorized": h.authorized(), "local_allowed": h.local_ok(), "journal": list((h.read("journal.json", {}) or {}).values()), "logs": h.path("logs"),
               "max": self.max, "max_platform": self.caps}
        for j in out["journal"]:
            j.pop("owns", None)
        try:
            snap = self.ctx.snap()
            out.update(basis=snap.basis, paused=snap.paused(), counts=hq.counts(snap.views()))
        except CoordError as e:
            out.update(ok=False, error=str(e), basis=self.co.basis)
        if self.a.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print("本机派发器：%s；%s；%s" % ("运行中（pid %s）" % out["running_pid"] if out["running_pid"] else "没有运行",
                                       "已停止，--resume 解除" if out["stopped"] else "没有停止标记", ("已授权，%s本机执行" % ("允许" if out["local_allowed"] else "不允许")) if out["authorized"] else "还没授权"))
            for j in out["journal"]:
                print("- %s 第 %d 次尝试：%s" % (j["id"], j["attempt"], j["phase"]))
            if out["ok"]:
                print(hq.basis_line(out["basis"]) + "\n协同分支：%s%s" % ("，".join("%s %d" % (hq.STATES[k], n) for k, n in out["counts"].items()) or "没有未结束的任务",
                                                                 "；已暂停" if out["paused"] else ""))
            else:
                print("取不到协同分支的最新状态：%s" % out["error"])
        return 0 if out["ok"] else 3

    def stop(self):
        """The remote half of --stop; main() has already stopped this machine."""
        try:
            hq.set_pause(self.co, self.me, True, self.a.reason or "dispatch.py --stop")
            snap = self.ctx.snap()
            run = [v["id"] for v in snap.views() if v["in_flight"]]
            print("协同分支的暂停标记已写好，其他机器也不会再派。%s" % (
                "已派出的 %d 个任务（%s）会在云端继续跑完，要停得到平台上停。" % (len(run), "、".join(run)) if run else "现在没有在途任务。"))
            return 0
        except CoordError as e:
            if e.code == "no_branch":
                print("还没有发布过任务，不需要远程暂停标记。")
                return 0
            print("⚠ 协同分支的暂停标记没有写成功：%s\n其他机器上的派发器可能还在派；网络恢复后再运行一次 --stop。已在云端的任务会继续跑。" % e)
            return 3

    def resume(self):
        try:
            hq.set_pause(self.co, self.me, False, self.a.reason or "dispatch.py --resume")
        except CoordError as e:
            if e.code != "no_branch":
                raise
        try:
            os.unlink(self.home.stop_file(self.repo))
        except OSError:
            pass
        print("已恢复：本机停止标记和协同分支暂停标记都解除了。派发器要重新启动。")
        return 0


def stop_here(a):
    """Stop every dispatcher of this repository on this machine. Needs nothing but the remote's address."""
    p = subprocess.run(["git", "-C", a.repo, "remote", "get-url", a.remote], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    repo = hq.repo_identity(p.stdout.decode("utf-8", "replace").strip())
    if not repo:
        raise CoordError("no_remote", "不在 git 仓库里，或没有远程 %s：不知道要停哪个仓库的派发器" % a.remote, 2)
    path = Home.stop_file(repo)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"repo": repo, "at": now_utc(), "reason": a.reason or ""}, fh, ensure_ascii=False)
    print("本机已停止继续派发 %s；正在跑的派发器确认完手上的启动后退出。" % repo)


def main(argv=None):
    ap = argparse.ArgumentParser(description="hq 任务包派发器：认领协同分支上的任务，启动云端会话")
    mode = ap.add_mutually_exclusive_group()
    for name, h in (("--once", "派发一轮后退出（默认）"), ("--dry-run", "只看不做"), ("--status", "本机派发器情况"),
                    ("--stop", "停止继续派发"), ("--resume", "解除停止"), ("--authorize", "允许在这个仓库派发"),
                    ("--preflight", "只读预检授权、CLI 和目录信任")):
        mode.add_argument(name, action="store_true", help=h)
    mode.add_argument("--plan", help="发布这份计划、派发并等到都有结果")
    ap.add_argument("--watch", action="store_true", help="常驻（可单独使用，也可与 --setup 组合原地启动）")
    ap.add_argument("--setup", action="store_true", help="交互式初始化：授权、引导官方 CLI 目录信任、可选直接进入 --watch")
    ap.add_argument("--repo", default=".")
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--branch", help="协同分支名（默认和 coord.py 一样从 PLAYBOOK 取）")
    ap.add_argument("--only")
    ap.add_argument("--pack")
    ap.add_argument("--task")
    ap.add_argument("--retry")
    ap.add_argument("--max", type=int)
    ap.add_argument("--max-platform")
    ap.add_argument("--limit", type=int, default=20)
    ap.add_argument("--interval", type=float)
    ap.add_argument("--start-timeout", type=float)
    ap.add_argument("--where", choices=hq.WHERE + ("cloud",))
    ap.add_argument("--allow-local", action="store_true")
    ap.add_argument("--max-local", type=int)
    ap.add_argument("--detach", action="store_true")
    ap.add_argument("--reason")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    other_mode = any((a.once, a.dry_run, a.status, a.stop, a.resume, a.authorize, bool(a.plan), a.preflight))
    if a.setup and other_mode:
        ap.error("--setup 只能单独使用，或与 --watch / --allow-local / --only 组合")
    if a.watch and other_mode:
        ap.error("--watch 不能与该模式同时使用（仅可与 --setup 组合）")
    try:
        if a.stop:                                           # 先停本机，再读配置：配置写坏了也要停得下来
            stop_here(a)
        d = Dispatcher(hq.Ctx(a), a)
        if a.preflight:
            return d.preflight()
        if a.setup:
            return d.setup()
        if a.authorize:
            d.authorize(local=a.allow_local)
            print("已授权在 %s 派发，%s本机执行。" % (d.repo, "允许" if a.allow_local else "不允许"))
            return 0
        for name in ("dry_run", "status", "stop", "resume"):
            if getattr(a, name):
                return getattr(d, name)()
        return d.run_plan() if a.plan else d.run()
    except CoordError as e:
        print("dispatch: " + str(e), file=sys.stderr)
        if a.stop:
            print("⚠ 协同分支的暂停标记没有写成功，其他机器上的派发器可能还在派。")
        return e.exit_code


if __name__ == "__main__":
    sys.exit(main())
