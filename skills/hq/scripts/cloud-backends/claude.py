"""Claude Code 云端后端：`claude --cloud "<提示词>"`。

实测依据（claude 2.1.355，macOS，2026-12-23，各一次）：
- 没有终端时拒绝启动（`--cloud requires an interactive terminal`），在伪终端里可以，不用应答任何确认；
- 约 12 秒建好会话，打印 `Created cloud session: …` 和网址，CLI 自己以 0 退出，云端继续跑；从启动到写回结果约 1 分钟；
- `--model sonnet` 生效（执行端登记的是 claude-sonnet-5-6）；
- 仓库取自当前目录的 GitHub 远程；云端推得动协同分支，但代码只能推到平台指定的 `claude/…` 分支，结果里的 code_branch 会写明。
- `--effort low` 生效（云端会话里 CLAUDE_EFFORT=low）；
- 叫醒云端主会话（2026-12-25，一次）：`claude -p "<话>" --cloud <会话ID> --output-format json` 3 秒返回 `{"ok":true,…}`，空闲的会话随即开始新一轮。
没有实测过的：下面 FAILURES 的提示文字，取自官方文档的错误说明。
官方文档：仓库没装 Claude GitHub App 时，CLI 可能改为上传本地仓库（含已跟踪文件的未提交改动）。
"""
import json
import os
import re
import subprocess

NAME = "claude"
START_TIMEOUT_MIN = 15
EXITS_WHEN_CREATED = True          # CLI 建好会话就正常退出，退出后继续等开工标记
FAILURES = (
    ("untrusted_dir", r"Doyoutrust|Isthisaprojectyou|Yes,Itrustthisfolder|thisfolderisn'ttrusted",
     "停在目录信任确认框：先在这个目录手工运行一次 claude 并自己决定是否信任"),
    ("not_logged_in", r"needaclaude\.aisign-in|Unabletogetorganization|NotloggedIn|Pleaserun/login", "Claude 没有用 claude.ai 账号登录：运行 claude auth login"),
    ("cloud_disabled", r"Cloudsessionsaredisabled|Cloudsessionsaren'tavailable|organization'spolicyforcloudsessions", "这个账号或组织不能用云端会话"),
    ("quota", r"You'vehityour.{0,40}(?:limit|budget)|Creditbalanceistoolow|spendlimitreached", "Claude 额度不足"),
    ("busy", r"529Overloaded|experiencinghighload|temporarilylimitingrequests", "Claude 服务忙，稍后再试"),
)
CREATED = re.compile(r"Created cloud session.{0,400}?(session_[0-9A-Za-z]{8,64})", re.S)


def binary():
    return os.environ.get("HQ_CLAUDE_BIN", "claude")


def trusted(dirs):
    """The first of `dirs` the user has already trusted; None when the list is readable and holds none; dirs[0] when unknown."""
    path = os.environ.get("HQ_CLAUDE_SETTINGS") or os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~"), ".claude.json")
    try:
        with open(path, encoding="utf-8") as fh:
            known = {os.path.realpath(k) for k, v in json.load(fh)["projects"].items() if v.get("hasTrustDialogAccepted")}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return dirs[0]
    return next((d for d in dirs if os.path.realpath(d) in known), None)


def trust_argv():
    """Interactive official CLI invocation for the user to confirm workspace trust themselves."""
    return [binary()]


def probe(dirs):
    """{"ok", "code", "message", "version", "cwd"}: can this machine start a cloud session at all. Starts nothing."""
    try:
        p = subprocess.run([binary(), "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "code": "cli_missing", "message": "运行不了 claude：%s" % e}
    cwd = trusted(dirs)
    if not cwd:
        return {"ok": False, "code": "untrusted_dir", "message": "claude 没有信任过 %s：先在这个目录手工运行一次 claude，自己决定是否信任" % dirs[0]}
    return {"ok": True, "code": "", "message": "", "version": p.stdout.decode("utf-8", "replace").strip()[:60], "cwd": cwd}


def argv(job):
    out = [binary(), "--cloud", job["prompt"], "--model", job["model"]]
    return out + (["--effort", job["effort"]] if job["effort"] else [])


def wake_argv(place, ref, text):
    """The command that puts `text` into an existing cloud main session."""
    return [binary(), "-p", text, "--cloud", ref, "--output-format", "json"]


def woken(place, text, code):
    return code == 0 and bool(re.search(r'"ok"\s*:\s*true', text))


def created(text):
    """The session reference if the CLI says a session exists."""
    m = CREATED.search(text)
    return m.group(1) if m else ""


def failure(squeezed):
    for code, rx, msg in FAILURES:
        if re.search(rx, squeezed, re.I):
            return code, msg
    return None
