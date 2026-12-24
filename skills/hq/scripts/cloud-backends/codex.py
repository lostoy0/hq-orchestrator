"""Codex 云端后端：`codex exec --cloud --json -m <模型> --effort <档> "<提示词>"`。

实测依据（codex-cli 0.177.4 和 0.180.0，macOS，2026-12-24）：
- `--effort` 是 0.180.0 才有的，更早的版本在云端指定不了思考深度，所以探测时没有它就不派，提示升级；
- 模型和深度按指定的生效：sol low / high、astra xhigh、luna medium 建的会话，用 `codex resume --cloud <id>` 打开看到的都一致；
  不支持的深度直接报错退出，不建会话；
- 仓库取自当前目录的 GitHub 远程；建好会话先输出 `{"type":"thread.started","thread_id":…}`，之后一直输出到这一轮结束；
- 对本地进程发 SIGKILL，云端那一轮照常跑完；
- 云端默认的文件系统是只读的（包括 .git），要在会话里申请权限才能写，由平台自动审批；克隆到临时目录再做可以提交，
  推送只试过 --dry-run。NOTE 就是告诉执行端这一点；
- `thread/start failed: … request outcome may be unknown`：会话可能已经建了，按“启动不明”处理。
没有实测过的：下面 FAILURES 里除“深度不支持”以外的提示文字，取自 0.180.0 源码或同类提示。
"""
import os
import re
import subprocess

NAME = "codex"
START_TIMEOUT_MIN = 15
MAY_HAVE_STARTED = r"requestoutcomemaybeunknown"
FAILURES = (
    ("model_unavailable", r"Unsupported--effortlevel|modelisnotsupported|modeldoesnotexist|donothaveaccesstothemodel", "这个账号的云端用不了这个模型或思考深度"),
    ("cli_outdated", r"unexpectedargument'--(?:effort|cloud)'", "codex 版本太旧，云端不能指定思考深度：运行 codex update"),
    ("not_logged_in", r"Notloggedin|Run`?codexlogin", "Codex 没有登录：运行 codex login"),
    ("quota", r"hityourusagelimit|usagelimitreached|exceededyourcurrentquota|insufficient_quota", "Codex 额度不足"),
    ("cloud_disabled", r"Cloudisnotavailable|Cloudisnotenabled|Cloudisdisabled", "这个账号或组织不能用 Codex 云端"),
    ("busy", r"atcapacity|serverisoverloaded|server_is_overloaded|TooManyRequests", "Codex 服务忙，稍后再试"),
)
CREATED = re.compile(r'"type"\s*:\s*"thread\.started"\s*,\s*"thread_id"\s*:\s*"([0-9A-Za-z-]{8,64})"')
ERROR_EVENT = re.compile(r'\{"type":"(?:error|turn\.failed)".*?(?=\{"type":"|\Z)', re.S)
NOTE = ("\n\n环境提示：这个环境的仓库目录（包括 .git）可能默认只读。上面的命令因为只读失败，不算“不在正确的仓库里”："
        "用 `mktemp -d` 新建一个临时目录，把 origin 克隆进去，之后所有步骤都在这个克隆里做，它就是只给本任务用的全新副本。"
        "写文件、联网、提交和推送需要权限时，按平台的方式申请后重试同一条命令。")


def binary():
    return os.environ.get("HQ_CODEX_BIN", "codex")


def run(*args):
    p = subprocess.run([binary()] + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=30)
    return p.stdout.decode("utf-8", "replace")


def probe(dirs):
    """{"ok", "code", "message", "version", "cwd"}: can this machine start a cloud session at all. Starts nothing."""
    try:
        version, usage = run("--version").strip()[:60], run("exec", "--help")
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "code": "cli_missing", "message": "运行不了 codex：%s" % e}
    if not all(re.search(r"(?m)^\s*(?:-\w, )?--%s\b" % x, usage) for x in ("cloud", "effort")):
        return {"ok": False, "code": "cli_outdated", "message": "%s 在云端不能指定思考深度，要 0.180.0 或更新：运行 codex update" % version}
    return {"ok": True, "code": "", "message": "", "version": version, "cwd": dirs[0]}


def argv(job):
    return [binary(), "exec", "--cloud", "--json", "-m", job["model"], "--effort", job["effort"], job["prompt"] + NOTE]


def created(text):
    """The session reference if the CLI says a session exists."""
    m = CREATED.search(text)
    return m.group(1) if m else ""


def failure(squeezed):
    head, _, rest = squeezed.partition('{"type":"thread.started"')
    text = head + "".join(ERROR_EVENT.findall(rest))         # 会话建好以后，除报错事件外都是模型说的话，不能当报错
    for code, rx, msg in FAILURES:
        if re.search(rx, text, re.I):
            return code, msg
    return None
