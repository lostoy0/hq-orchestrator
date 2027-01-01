"""Antigravity 云端后端：`agy --remote-agent` 交互模式。

实测依据（agy 1.6.3，macOS，2026-12-23，用户实测）：
- `--remote-agent` 不支持 `-p`，只能在伪终端里用；要应答终端查询，否则界面起不来；
- 从发起到云端开始执行约 2 分钟；看到开工后对本地进程发 SIGKILL，云端任务照常跑完；发 Ctrl-C 会中断云端任务；
- 在没信任过的目录启动会停在信任确认框：只报告，不自动确认，也不改 trustedWorkspaces；
- `--project` 写错时 agy 不报错，改用本机默认的云端项目（见下面“云端项目”）；
- 启动画面和 CLI 日志里，正常登录过程中也会短暂出现“没有登录”（agy 1.6.4 实测），所以只认界面上的明确提示；
- 日志里 `Created conversation <id>` 的 ID 接不回会话，只记录，不使用。
实机端到端（agy 1.6.4，2026-12-23，4 个小任务，开工前后断开本地进程）：都真实推回了代码和结果；其中 2 个断开后停在“编辑文件”约
20 分钟，用 /resume 打开那个会话就立刻接着跑完。原因没查明：单独做的 2 个断开试验没有复现，2 个一直连着的正常。所以默认连到交付。
改文件的授权（agy 1.6.4，2026-12-27，每种情况各 1 次）：云端会话默认每次改文件都要批准，权限预设是 TURBO 也一样；平时由连着的本地 agy 代批，
代批没发出去（网络断一下）就停在授权框 “Allow write access to this path?”。上面的“停在编辑文件”多半也是它，没有直接证实。
带 `--mode accept-edits` 启动后授权请求 0 次，仓库外的路径也一样；改文件前断开本地进程也照常跑完。它不放开别的：命令本来就由 TURBO 放行。
日志里 `Read the global remote settings` 那行加不加参数都一样，不能用来判断是否生效。没测过：`.env`、`.git` 这类路径；事后在 app 里追加消息。
没有实测过的：下面 FAILURES 里除信任确认框以外的提示文字，取自 agy 1.6.4 程序里的字符串。
云端项目（agy 1.6.5，2026-12-29，一次真实事故的日志）：没有对应项目时 agy 改用默认项目 `CLI Project (<电脑名>)`，任务照发。两个任务里只有一个在
界面上提示 `Remote project … not found`，另一个完全没有提示，原因没查明；状态栏在查到项目之前先照抄命令行里的名字，也不能当证据。
唯一可靠的是 `--log-file` 里 `Using cloud project "<名字>" (id=…)` 这一行：改用默认项目时，写的就是默认项目的名字。
不带提示词启动，这一行照样在约 10 秒后出现（agy 1.6.4，2026-12-23、12-24 用户手工启动留下的 12 份日志）。所以先不带提示词启动，
这一行和仓库名完全一致才在同一个终端里输入提示词。同一批日志里，紧接着就有 `Warming up the remote environment`：这一步可能会占一个环境名额。
环境名额满（agy 1.6.5，2026-12-29，3 次）：会话已建好，消息没发出去，日志写 `SendUserMessage failed: resource_exhausted: Reached the limit
of 15 running environments`，界面写 `Failed to send message: …`；之后 agy 不会自己重发。名额整个账号共用。
实机核对（agy 1.6.5，2026-12-29，1 次，项目名正确，直接用派发器的核对和输入代码）：不带提示词启动，约 10 秒后写出项目那一行，核对通过；
在同一个终端里输入提示词，约 1 秒后日志写 `Created conversation`，云端正常回复。没输入提示词之前没有建会话。
没有实机运行过：1.6.5 上项目不存在或名字不符的情况（只有事故日志和假 agy）；预热时名额已满会不会报（报错文字取自程序里的字符串）。
这几处不如预期时，结果都是不发送，或者照常等开工标记，不会发错项目。
父目录信任实机核实（agy 1.6.7，macOS，2027-01-01）：本地模式与 `--remote-agent` 模式**均不继承父目录信任**——`trustedWorkspaces` 只有父目录时，子目录仍弹 `Do you trust the contents of this project?`，仅精确匹配当前目录才放行。因此 `trusted()` 改为精确匹配（保留 worktree 回退到主仓库目录）。
"""
import json
import os
import re
import subprocess

NAME = "antigravity"
START_TIMEOUT_MIN = 15
MODE = "accept-edits"              # 云端改文件不逐个弹授权；只对这次启动的会话生效
HOLD = True                        # 开工后继续连着，直到交付
OPEN_S = float(os.environ.get("HQ_AGY_OPEN_S", 90))        # 启动后最多等多久报出项目名；等不到就不发送
SETTLE_S = float(os.environ.get("HQ_AGY_SETTLE_S", 3))     # 项目对上以后、提示词发出以后，各再看这么久有没有报错
FULL = "Antigravity 同时运行的环境到了上限，消息没有发出去。名额整个账号共用：等别的会话停下，或到 Antigravity 里删掉不用的会话"
EXHAUSTED = "Antigravity 报资源用尽（resource_exhausted，不是环境名额），消息没有发出去"
# (代码, 去掉空白后的正则, 说明, 确定没有启动成)；终端界面会用光标移动代替空格，所以按去空白的文本找
FAILURES = (
    ("untrusted_dir", r"Doyoutrustthecontentsofthisproject|Yes,Itrustthisfolder", "停在目录信任确认框：先在这个目录手工运行一次 agy 并自己决定是否信任"),
    ("not_logged_in", r"YouarenotloggedintoAntigravity|Youaresignedout|Signintoyouraccount", "Antigravity 没有登录：运行 agy login"),
    ("quota", r"(?:individual|third-party|Model)quotareached|exhaustedyourquota|prepaidbalanceisinsufficient", "Antigravity 额度不足"),
    ("model_unavailable", r"requestedmodelisnotavailable|hasno\"\w+\"effort|conflictswith--effort", "这个账号用不了这个模型或思考深度"),
    ("project_not_found", r"Remoteproject.{0,120}?notfound", "云端没有这个仓库对应的项目：先在 Antigravity 里把仓库建成云端项目"),
    ("env_full", r"Reachedthelimitof\d+runningenvironments", FULL),
    ("resource_exhausted", r"Failedtosendmessage:resource_exhausted", EXHAUSTED),
    ("busy", r"experiencinghightraffic|MODEL_CAPACITY_EXHAUSTED|modelisoverloaded|servicebusy", "Antigravity 服务忙，稍后再试"),
)
WORKING = re.compile(r"[●○](?:Running|Ran|Thought)")
# 只认日志里完整的一行；提示词、设置内容里出现同样的字不算
LOGGED = r"(?m)^[IWEF]\d{4} [\d:.]+ +\d+ [\w.]+:\d+\] "
USING = re.compile(LOGGED + r'Using cloud project ("(?:[^"\\\n]|\\.)*") \(id=[0-9A-Za-z-]+\)\r?\n')
REFUSED = re.compile(LOGGED + r"(?:SendUserMessage failed|Failed to warm up a remote environment): (resource_exhausted\b.*|.*running environments.*)\n")
SENT = re.compile(LOGGED + r"(?:HandleUserInput called with text|Created conversation )")
KEEP = re.compile(LOGGED + r"(?:Using cloud project|Cloud projects:|Created conversation|SendUserMessage failed|Failed to warm up).*")
BAR = re.compile(r"remote\s*·\s*([^·]{1,120}?)\s*·\s*%s" % MODE)
CREATED = re.compile(r"Created conversation ([0-9A-Za-z-]{8,64})")


def binary():
    return os.environ.get("HQ_AGY_BIN", "agy")


def trusted(dirs):
    """The first of `dirs` the user has already trusted; None when the list is readable and holds none; dirs[0] when unknown."""
    path = os.environ.get("HQ_AGY_SETTINGS", os.path.expanduser("~/.gemini/antigravity-cli/settings.json"))
    try:
        with open(path, encoding="utf-8") as fh:
            known = json.load(fh)["trustedWorkspaces"]
        known = {os.path.realpath(x) for x in known}
    except (OSError, ValueError, KeyError, TypeError):
        return dirs[0]
    # agy 1.6.7 实测（2027-01-01，macOS，本地与 --remote-agent 均复核）：不继承父目录信任，只认精确匹配的目录
    return next((d for d in dirs if os.path.realpath(d) in known), None)


def trust_argv():
    """Interactive official CLI invocation for the user to confirm workspace trust themselves."""
    return [binary()]


def probe(dirs, checks=False):
    """{"ok", "code", "message", "version", "cwd"}: can this machine start a cloud session at all. Starts nothing.
    `checks`: the caller confirms the project before it sends. A dispatcher from before that, still running while the
    files were updated, does not say so and is turned away."""
    if not checks:
        return {"ok": False, "code": "cli_outdated", "message": "正在运行的派发器是旧版，发送前不核对云端项目：重启派发器再派"}
    try:
        p = subprocess.run([binary(), "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "code": "cli_missing", "message": "运行不了 agy：%s" % e}
    cwd = trusted(dirs)
    if not cwd:
        return {"ok": False, "code": "untrusted_dir", "message": "agy 没有信任过 %s：先在这个目录手工运行一次 agy，自己决定是否信任" % dirs[0]}
    return {"ok": True, "code": "", "message": "", "version": p.stdout.decode("utf-8", "replace").strip()[:60], "cwd": cwd}


def argv(job):
    """Opens agy without the prompt; the dispatcher types it once check() says "ok"."""
    out = [binary(), "--remote-agent", "--project", job["slug"], "--model", job["model"], "--mode", MODE]
    if job["effort"]:
        out += ["--effort", job["effort"]]
    return out + ["--log-file", job["cli_log"]]


def wrong_project(name, slug):
    default = name.replace(" ", "").startswith("CLIProject")
    public = "agy 用的云端项目不是 %s，而是%s" % (slug, "这台电脑的默认项目 CLI Project" if default else "另一个项目")
    if name.lower() == slug.lower():
        public += "（只有大小写不同）"
    return "project_mismatch", public + "。先在 Antigravity 里建好和仓库同名的云端项目", "agy 实际用的云端项目是“%s”" % name


def check(log, text, slug):
    """What agy says about the project: None (nothing certain yet), "ok", or (code, message, detail for this machine only)."""
    screen = re.split(r"[●○]\s*(?:Running|Ran|Thought)", text, maxsplit=1)[0]            # 会话干活以后，界面上是模型说的话
    names = [json.loads(x) for x in USING.findall(log)]
    wrong = [x for x in names if x != slug]
    for shown in BAR.findall(screen):
        left = iter(slug)                                    # 状态栏可能只重画一部分：缺几个字不算，多出别的字才算
        if not all(c in left for c in re.sub(r"\s+", "", shown)):
            wrong.append(" ".join(shown.split()))
    hit = failure(re.sub(r"\s+", "", screen))
    if hit and hit[0] == "project_not_found":
        return hit + ("agy 实际用的云端项目是“%s”" % wrong[0] if wrong else "",)
    if wrong:
        return wrong_project(wrong[0], slug)
    refused = REFUSED.search(log)
    if refused:
        code = "env_full" if "running environments" in refused.group(1) else "resource_exhausted"
        return code, FULL if code == "env_full" else EXHAUSTED, "agy 的原话：" + refused.group(1)[:200]
    if hit and hit[0] in ("env_full", "resource_exhausted"):
        return hit + ("",)
    return "ok" if names else None


def sent(log):
    """True once agy's log shows that it took the prompt."""
    return bool(SENT.search(log))


def evidence(log):
    """The log lines worth keeping: which project, which session, why a message was refused. No prompt, no settings."""
    return [m.group(0) for m in KEEP.finditer(log)][:40]


def created(text):
    """The session reference if the CLI says a session exists."""
    m = CREATED.search(text)
    return m.group(1) if m else ""


def failure(squeezed):
    squeezed = WORKING.split(squeezed, maxsplit=1)[0]        # 会话开始干活以后，界面上是模型说的话，不能当报错
    for code, rx, msg in FAILURES:
        if re.search(rx, squeezed, re.I):
            return code, msg
    return None
