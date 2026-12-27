"""Antigravity 云端后端：`agy --remote-agent` 交互模式。

实测依据（agy 1.6.3，macOS，2026-12-23，用户实测）：
- `--remote-agent` 不支持 `-p`，只能在伪终端里用 `-i "<提示词>"`；要应答终端查询，否则界面起不来；
- 从发起到云端开始执行约 2 分钟；看到开工后对本地进程发 SIGKILL，云端任务照常跑完；发 Ctrl-C 会中断云端任务；
- 在没信任过的目录启动会停在信任确认框：只报告，不自动确认，也不改 trustedWorkspaces；
- `--project` 写错时 agy 不报错，改用本机默认的云端项目，所以要从输出里认出来并停下；
- 启动画面和 CLI 日志里，正常登录过程中也会短暂出现“没有登录”（agy 1.6.4 实测），所以只认界面上的明确提示；
- 日志里 `Created conversation <id>` 的 ID 接不回会话，只记录，不使用。
实机端到端（agy 1.6.4，2026-12-23，4 个小任务，开工前后断开本地进程）：都真实推回了代码和结果；其中 2 个断开后停在“编辑文件”约
20 分钟，用 /resume 打开那个会话就立刻接着跑完。原因没查明：单独做的 2 个断开试验没有复现，2 个一直连着的正常。所以默认连到交付。
改文件的授权（agy 1.6.4，2026-12-27，每种情况各 1 次）：云端会话默认每次改文件都要批准，权限预设是 TURBO 也一样；平时由连着的本地 agy 代批，
代批没发出去（网络断一下）就停在授权框 “Allow write access to this path?”。上面的“停在编辑文件”多半也是它，没有直接证实。
带 `--mode accept-edits` 启动后授权请求 0 次，仓库外的路径也一样；改文件前断开本地进程也照常跑完。它不放开别的：命令本来就由 TURBO 放行。
日志里 `Read the global remote settings` 那行加不加参数都一样，不能用来判断是否生效。没测过：`.env`、`.git` 这类路径；事后在 app 里追加消息。
没有实测过的：下面 FAILURES 里除信任确认框以外的提示文字，取自 agy 1.6.4 程序里的字符串。
"""
import json
import os
import re
import subprocess

NAME = "antigravity"
START_TIMEOUT_MIN = 15
MODE = "accept-edits"              # 云端改文件不逐个弹授权；只对这次启动的会话生效
HOLD = True                        # 开工后继续连着，直到交付
# (代码, 去掉空白后的正则, 说明, 确定没有启动成)；终端界面会用光标移动代替空格，所以按去空白的文本找
FAILURES = (
    ("untrusted_dir", r"Doyoutrustthecontentsofthisproject|Yes,Itrustthisfolder", "停在目录信任确认框：先在这个目录手工运行一次 agy 并自己决定是否信任"),
    ("not_logged_in", r"YouarenotloggedintoAntigravity|Youaresignedout|Signintoyouraccount", "Antigravity 没有登录：运行 agy login"),
    ("quota", r"(?:individual|third-party|Model)quotareached|exhaustedyourquota|prepaidbalanceisinsufficient", "Antigravity 额度不足"),
    ("model_unavailable", r"requestedmodelisnotavailable|hasno\"\w+\"effort|conflictswith--effort", "这个账号用不了这个模型或思考深度"),
    ("project_not_found", r"Remoteproject.{0,120}?notfound", "云端没有这个仓库对应的项目：先在 Antigravity 里把仓库建成云端项目"),
    ("busy", r"experiencinghightraffic|MODEL_CAPACITY_EXHAUSTED|modelisoverloaded|servicebusy", "Antigravity 服务忙，稍后再试"),
)
WORKING = re.compile(r"[●○](?:Running|Ran|Thought)")
CREATED = re.compile(r"Created conversation ([0-9A-Za-z-]{8,64})")


def binary():
    return os.environ.get("HQ_AGY_BIN", "agy")


def trusted(dirs):
    """The first of `dirs` the user has already trusted; None when the list is readable and holds none; dirs[0] when unknown."""
    path = os.environ.get("HQ_AGY_SETTINGS", os.path.expanduser("~/.gemini/antigravity-cli/settings.json"))
    try:
        with open(path, encoding="utf-8") as fh:
            known = json.load(fh)["trustedWorkspaces"]
        known = [os.path.realpath(x) for x in known]
    except (OSError, ValueError, KeyError, TypeError):
        return dirs[0]
    exact = [d for d in dirs if os.path.realpath(d) in known]        # 先用原样登记过的目录，再考虑它的子目录
    return next(iter(exact + [d for d in dirs if any(os.path.realpath(d).startswith(k + os.sep) for k in known)]), None)


def probe(dirs):
    """{"ok", "code", "message", "version", "cwd"}: can this machine start a cloud session at all. Starts nothing."""
    try:
        p = subprocess.run([binary(), "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "code": "cli_missing", "message": "运行不了 agy：%s" % e}
    cwd = trusted(dirs)
    if not cwd:
        return {"ok": False, "code": "untrusted_dir", "message": "agy 没有信任过 %s：先在这个目录手工运行一次 agy，自己决定是否信任" % dirs[0]}
    return {"ok": True, "code": "", "message": "", "version": p.stdout.decode("utf-8", "replace").strip()[:60], "cwd": cwd}


def argv(job):
    out = [binary(), "--remote-agent", "--project", job["slug"], "--model", job["model"], "--mode", MODE]
    if job["effort"]:
        out += ["--effort", job["effort"]]
    return out + ["--log-file", job["cli_log"], "-i", job["prompt"]]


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
