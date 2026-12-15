#!/usr/bin/env bash
# HQ W 通道：在独立 git worktree 里后台启动 CLI worker 进程（codex exec / claude -p / opencode run / cursor-agent / dsh headless / agy -p / kimi -p）。
# 每个 CLI 的参数拼装、实际隔离能力和用量解析在 backends/<cli>.sh（接口见 backends/README.md）。
# 用法:
#   cli-worker.sh start --id <id> --cli <cli> --model <m> [--effort <e>] --brief <文件> [--base <分支>]
#                       [--sandbox read-only|workspace-write|danger-full-access] [--allow-dangerous]
#                       [--owns <路径或通配>]… [--env-file <文件>] [--label <名称>]
#   --owns：这个任务的归属文件，可重复。代提交只提交归属内的改动；归属外的留在 worktree，列在 status 的 commit.unowned。
#           写法：字面路径（文件，或目录及其下全部）；通配只认 *、?（不跨 /）和 **（跨任意层目录），[ ] 按字面。
#           不传时除被 .gitignore 忽略的以外全部提交（status 里 commit.owns_filtered=false）。
#   --env-file：KEY=VALUE 文件，按数据逐行解析（不是脚本：不执行、不展开 $ 和反引号），只注入这个 worker 的 CLI 进程
#               （如 Kimi 的 ANTHROPIC_BASE_URL/ANTHROPIC_AUTH_TOKEN）；不能被同组或其他用户读取（chmod 600），值不写进 cmd/notes/输出。
#               # 开头的行和空行跳过，可带 export 前缀；值两端成对的引号去一层；不支持行内注释。
#   --label：辅助执行者名称（如 kimi、codex），写进 status/usage 的 label 字段，供记录 model 为 <label>:<模型>。
#   默认 sandbox 为 workspace-write。danger-full-access 必须同时加 --allow-dangerous，否则报错退出（码 2）。
#   cli-worker.sh status|stop|usage --id <id>
#   cli-worker.sh list
#   cli-worker.sh commit --id <id> [--allow <路径>]…        代提交失败或被拦、处理掉原因后重试（同一套加固和拦截）
#   cli-worker.sh allow-unsandboxed --cli <cli> [--sandbox <档位>]    按项目授权一个无沙箱后端（见下方“实际隔离能力”）
#   cli-worker.sh revoke-unsandboxed --cli <cli> [--sandbox <档位>]   撤销
#   cli-worker.sh codex-rules [<cli-worker.sh 路径>…]   输出 Codex 放行规则（见下方“宿主沙箱”）
# 实际隔离能力：start 先向后端核对它在所请求档位下的实际权限（backends/<cli>.sh 的 be_isolation）。实际权限比请求的宽
#   （opencode、cursor、kimi 的 workspace-write 实际是全权限）时，本项目没有授权记录就以退出码 2 拒绝、什么都不建，并给出
#   实际权限和授权命令。授权按项目保存在主仓库的 git 配置里（git config --local hq-unsandboxed.<cli>.<档位> = "<时间> <实际权限>"），
#   不随仓库提交、不同项目互不继承、全局 git 配置不算；由主会话问过用户后用 allow-unsandboxed 写入。
#   实际权限是 danger-full-access 的 worker 结束后，status 的 main_workspace 报告主工作区内容在运行期间有没有变（按内容比，不只看状态）。
# 代提交：除 read-only 外，CLI 退出码 0 时由 cli-worker 在 worker 沙箱外把 worktree 里归属内的改动提交到 hq/<id>
#   （后端可设 BE_COMMIT=0 关闭）。worker 不需要、也不应该写 .git。结果单列在 status 的 commit.result：
#   committed 已提交 / no_changes 无改动 / failed 失败 / blocked 被拦 / skipped 不代提交（read-only、CLI 失败）。
#   失败或被拦时 state 是 commit_failed / commit_blocked（不是 done，不算交付）：改动留在 worktree，不要清理；处理后用 commit 重试。
#   被拦：密钥类文件名的新文件、超过大小阈值（默认 10MB，环境变量 HQ_COMMIT_MAX_MB 可调，0 为不限）的文件、
#         嵌套仓库或子模块指针变化、worktree 根上的 .git 指针被改动。有一项被拦，整次不提交。
#   加固：代提交的所有 git 调用都显式指定 git 目录和工作区（不读 worktree 里可被 worker 改写的 .git 指针），
#         并禁用钩子、fsmonitor、签名，不进入子模块。没配 git 身份时用 hq-worker 兜底；只配了一半时失败并说明。
# 宿主沙箱：start 先实际探测能否写主仓库 .git；在 Codex 等宿主的沙箱里写不了（建不了 worktree，通常也不能联网），
#   以退出码 3 拒绝并给出放行办法。Codex 宿主用 codex-rules 生成规则放进 ~/.codex/rules/。
# 状态目录 .hq/workers/<id>/: out.jsonl log cmd pid exit_code started_at ended_at cli notes label run.sh
#   commit_mode gitdir base_sha owns commit.json sandbox.json main_before.json main_check.json
# worktree: .hq/worktrees/<id>，分支 hq/<id>。只依赖 bash、coreutils、git、python3。
# 脚本里的 python3 一律带 -I（隔离模式）：不从当前目录加载模块。当前目录可能是 worktree 或主仓库根，
# 里面与标准库同名的文件（re.py、json.py…）不能被当成模块执行。
set -u
SELF="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
BE_DIR="$(dirname "$SELF")/backends"
CLIS=""
for f in "$BE_DIR"/*.sh; do [ -e "$f" ] && CLIS="$CLIS${CLIS:+|}$(basename "$f" .sh)"; done

usage() {
  cat >&2 <<U
用法:
  cli-worker.sh start --id <id> --cli <$CLIS> --model <m> [--effort <e>] --brief <文件> [--base <分支>] [--sandbox read-only|workspace-write|danger-full-access] [--allow-dangerous] [--owns <路径或通配>]… [--env-file <文件>] [--label <名称>]
  （danger-full-access 必须同时加 --allow-dangerous；--owns 是任务的归属文件，代提交只提交归属内的改动）
  cli-worker.sh status --id <id>
  cli-worker.sh stop --id <id>
  cli-worker.sh usage --id <id>
  cli-worker.sh list
  cli-worker.sh commit --id <id> [--allow <路径>]…   （代提交失败或被拦，处理后重试；--allow 点名放行被拦的文件）
  cli-worker.sh allow-unsandboxed --cli <cli> [--sandbox <档位>]    （用户同意后按项目授权无沙箱后端，默认档位 workspace-write）
  cli-worker.sh revoke-unsandboxed --cli <cli> [--sandbox <档位>]
  cli-worker.sh codex-rules [<cli-worker.sh 路径>…]
退出码：0 成功；1 运行错误；2 参数非法、后端不支持，或后端做不到所请求的隔离且本项目没有授权；3 宿主沙箱阻止（写不了主仓库 .git）
U
  exit 2
}
die() { echo "cli-worker: $*" >&2; exit 1; }

[ $# -ge 1 ] || usage
CMD=$1; shift

# Codex 宿主的放行规则（execpolicy .rules）：匹配的命令在 Codex 沙箱外运行、不弹确认。
# 参数是要放行的 cli-worker.sh 绝对路径（可多个），默认本脚本自己的路径。
do_codex_rules() {
  local p paths="" first=1
  [ $# -gt 0 ] || set -- "$SELF"
  for p in "$@"; do
    case $p in /*) ;; *) echo "cli-worker: codex-rules 只接受绝对路径: $p" >&2; exit 2;; esac
    case $p in *'"'*|*'\'*) echo "cli-worker: 路径含引号或反斜杠: $p" >&2; exit 2;; esac
    if [ $first = 1 ]; then paths="\"$p\""; first=0; else paths="$paths, \"$p\""; fi
  done
  cat <<EOF
# hq-orchestrator：让 Codex 宿主在沙箱外运行 W 通道和 hq 收口用到的 git 写操作。由 \`cli-worker.sh codex-rules\` 生成。
# 为什么要放行：Codex 的 workspace-write 沙箱把 .git 设为只读、默认不联网。不放行时宿主建不了 worktree、
# 提交不了 hq/<id>，W 通道的 worker 也连不上模型接口。放行的只有下面这些命令，其余照旧在沙箱里。
# worker 本身仍按 cli-worker.sh --sandbox 隔离（默认 workspace-write），改动由 cli-worker 在沙箱外代提交（禁用钩子）。
# 规则按命令参数前缀精确匹配：调用时写字面路径，如 bash /绝对路径/cli-worker.sh start …、git commit -m …；
# 用变量、\$(…)、重定向或 git -C 的写法不匹配，会回到沙箱里执行（cli-worker 以退出码 3 提示）。
# 撤销：删除本文件。核对：codex execpolicy check --pretty --rules <本文件> -- git commit -m x
prefix_rule(pattern=["bash", [$paths]], decision="allow", justification="hq W 通道：建 worktree、启动和管理 worker、代提交")
prefix_rule(pattern=[[$paths]], decision="allow", justification="hq W 通道：建 worktree、启动和管理 worker、代提交")
prefix_rule(pattern=["git", "worktree", ["add", "remove", "prune"]], decision="allow", justification="hq：为任务建、删 worktree")
prefix_rule(pattern=["git", ["add", "commit", "merge", "cherry-pick"]], decision="allow", justification="hq：提交和合入审核通过的任务")
prefix_rule(pattern=["git", "branch", "-d"], decision="allow", justification="hq：删除已合入的 hq/<id> 分支（-D 强删仍需确认）")
EOF
}
if [ "$CMD" = codex-rules ]; then do_codex_rules "$@"; exit 0; fi

# --env-file 的解析：按数据逐行读 KEY=VALUE，不经过 shell（不执行、不展开）。两种用法：
#   check <文件>            校验；合法时把提醒（不含值）写到 stdout，非法时报行号（不回显内容）并以 2 退出
#   exec <文件> <命令…>     解析后把变量并入环境并 exec 命令：变量只进这个命令的进程，调用它的脚本不受影响
envfile_py() {
  cat <<'PY'
import os, re, sys

KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")

def say(stream, text):
    stream.buffer.write((text + "\n").encode("utf-8", "backslashreplace"))
    stream.flush()

def parse(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    if b"\0" in raw:
        raise ValueError("含 NUL 字节，不是 KEY=VALUE 文本")
    pairs, literal, hashes = [], [], []
    for n, line in enumerate(raw.decode("utf-8", "surrogateescape").split("\n"), 1):
        s = line.rstrip("\r").strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("export") and s[6:7] in (" ", "\t"):
            s = s[6:].lstrip()
        if "=" not in s:
            raise ValueError("第 %d 行不是 KEY=VALUE（env 文件按数据解析，不执行命令）" % n)
        k, v = s.split("=", 1)
        if not KEY.match(k):
            raise ValueError("第 %d 行的变量名不合法（要写成 KEY=VALUE，KEY 只含字母、数字、下划线且不以数字开头）" % n)
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            quote, v = v[0], v[1:-1]
            if quote == '"':
                v = re.sub(r"\\([\\\"$`])", r"\1", v)
        elif re.search(r"\s#", v):
            hashes.append(n)
        if "$" in v or "`" in v:
            literal.append(n)
        pairs.append((k, v))
    return pairs, literal, hashes

def main():
    mode, path = sys.argv[1], sys.argv[2]
    try:
        pairs, literal, hashes = parse(path)
    except ValueError as e:
        say(sys.stderr, "cli-worker: env 文件%s" % e)
        sys.exit(2 if mode == "check" else 126)
    except OSError as e:
        say(sys.stderr, "cli-worker: env 文件读不了: %s（%s）" % (path, e.strerror or e))
        sys.exit(2 if mode == "check" else 126)
    if mode == "check":
        if literal:
            say(sys.stdout, "env 文件第 %s 行的值含 $ 或反引号：按字面值传给 CLI，不做变量展开和命令替换；" % "、".join(map(str, literal)))
        if hashes:
            say(sys.stdout, "env 文件第 %s 行的值含“ #”：整行按字面值处理，不当作行内注释；" % "、".join(map(str, hashes)))
        return
    cmd = sys.argv[3:]
    for k, v in pairs:
        os.environ[k] = v
    try:
        os.execvp(cmd[0], cmd)
    except OSError as e:
        say(sys.stderr, "cli-worker: 无法执行 %s: %s" % (cmd[0], e.strerror or e))
        sys.exit(127)

main()
PY
}
# 内部入口（run.sh 调用）：stdin/stdout/stderr 原样留给 CLI
if [ "$CMD" = __envexec ]; then exec python3 -I -c "$(envfile_py)" exec "$@"; fi

ID=""; CLI=""; MODEL=""; EFFORT=""; BRIEF=""; BASE=""; SANDBOX="workspace-write"; ALLOW_DANGER=0; ENV_FILE=""; LABEL=""
OWNS=(); ALLOWS=(); CLI_EXIT=""
while [ $# -gt 0 ]; do
  if [ "$1" = --allow-dangerous ]; then ALLOW_DANGER=1; shift; continue; fi
  [ $# -ge 2 ] || usage
  case $1 in
    --id) ID=$2;; --cli) CLI=$2;; --model) MODEL=$2;; --effort) EFFORT=$2;;
    --brief) BRIEF=$2;; --base) BASE=$2;; --sandbox) SANDBOX=$2;;
    --env-file) ENV_FILE=$2;; --label) LABEL=$2;;
    --owns) OWNS+=("$2");; --allow) ALLOWS+=("$2");;
    --cli-exit) CLI_EXIT=$2;;   # 内部：run.sh 把 CLI 的退出码传给 __finish
    *) usage;;
  esac
  shift 2
done

ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || die "不在 git 仓库内"
WDIR="$ROOT/.hq/workers"

need_id() { [[ $ID =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || usage; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
epoch() { python3 -I -c 'import sys,datetime;print(int(datetime.datetime.strptime(sys.argv[1],"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()))' "$1"; }
rd() { [ -r "$1" ] && cat "$1" || true; }

alive() { local p; p=$(rd "$WDIR/$ID/pid"); [ -n "$p" ] && kill -0 "$p" 2>/dev/null; }

# 代提交与主工作区核对的实现（python3 标准库）。模式：
#   commit <id> <worktree> <git 目录> <基线提交> <归属文件> <结果 json> [放行的路径…]
#   skip <结果 json> <原因>
#   mainsnap <主仓库根> <快照 json>
#   maincmp <主仓库根> <快照 json> <结果 json>
hq_py() {
  python3 -I - "$@" <<'PY'
import datetime, fnmatch, hashlib, json, os, re, stat, subprocess, sys

PIPE, DEVNULL = subprocess.PIPE, subprocess.DEVNULL
LIST_CAP = 50          # 状态里每张清单最多列这么多条，总数另记在 *_n
# 所有代提交的 git 调用都带这组参数：不跑任何钩子（core.hooksPath 可能指向 worker 能改的仓库内目录，如 .husky）、
# 不跑 fsmonitor、不签名（后台无法输入口令）、不进入子模块（里面的仓库和配置可能是 worker 造的）、不做改名检测
HARD = ["-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "commit.gpgsign=false",
        "-c", "diff.ignoreSubmodules=dirty", "-c", "status.submoduleSummary=false",
        "-c", "diff.renames=false", "-c", "status.renames=false"]      # 不做改名检测：每条记录只有一个路径
# 密钥文件名单（按文件名，不看内容；只拦新增的文件）。*_OK 优先：示例文件和公钥不算
SECRET_EXACT = {".env", ".netrc", ".npmrc", ".pypirc", ".git-credentials", ".htpasswd", ".dockercfg",
                "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials.json",
                "secrets.json", "secrets.yaml", "secrets.yml"}
SECRET_GLOB = [".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "*.kdbx", "*.ppk",
               "*_rsa", "*_dsa", "*_ecdsa", "*_ed25519"]
SECRET_OK = ["*.pub", "*.example", "*.sample", "*.template", "*.dist", "*.defaults"]
SECRET_DIRS = {".ssh", ".aws", ".gnupg"}


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh)      # ensure_ascii：文件名里的任意字节都能安全落盘
        fh.write("\n")
    os.replace(tmp, path)


def tail(err):
    lines = [x.strip() for x in err.splitlines() if x.strip()]
    return (lines[-1] if lines else "没有错误输出")[:300]


def parse_status(out):
    """`git status --porcelain=v1 -z` 的输出 → [(XY, 路径 bytes)]。HARD 已关掉改名检测，改名记录不该出现；出现时跳过原路径。"""
    recs, res, i = out.split(b"\0"), [], 0
    while i < len(recs):
        r = recs[i]
        i += 1
        if len(r) < 4:
            continue
        xy = r[:2].decode("ascii", "replace")
        res.append((xy, r[3:]))
        if xy[0] in "RC" or xy[1] in "RC":
            i += 1
    return res


# ---------- 归属匹配：字面比较在先，通配只认 *、?（不跨 /）和 **（任意层），[ ] 按字面 ----------
_SEG = {}


def seg_ok(pat, name):
    rx = _SEG.get(pat)
    if rx is None:
        rx = _SEG[pat] = re.compile(
            "".join("[^/]*" if c == "*" else "[^/]" if c == "?" else re.escape(c) for c in pat) + r"\Z", re.S)
    return rx.match(name) is not None


def pat_match(ps, i, xs, j):
    if i == len(ps):                # 模式用完：路径就是它，或在它匹配到的目录之下
        return True
    if ps[i] == "**":
        return any(pat_match(ps, i + 1, xs, k) for k in range(j, len(xs) + 1))
    return j < len(xs) and seg_ok(ps[i], xs[j]) and pat_match(ps, i + 1, xs, j + 1)


def pat_under(ps, i, xs, j):
    """目录 xs 之下是否可能有该模式匹配的路径（用于整个目录只作为一条记录出现的嵌套仓库）。"""
    if j == len(xs) or i == len(ps) or ps[i] == "**":
        return True
    return seg_ok(ps[i], xs[j]) and pat_under(ps, i + 1, xs, j + 1)


def load_owns(path):
    try:
        with open(path, encoding="utf-8", errors="surrogateescape") as fh:
            pats = [x.strip() for x in fh.read().split("\n")]
    except OSError:
        return None
    out = []
    for p in pats:
        while p.startswith("./"):
            p = p[2:]
        p = p.rstrip("/")
        if p:
            out.append(p)
    return out


def owned(pats, path, isdir):
    parts = path.split("/")
    for raw in pats:
        if path == raw or path.startswith(raw + "/"):
            return True
        ps = raw.split("/")
        if pat_match(ps, 0, parts, 0) or (isdir and pat_under(ps, 0, parts, 0)):
            return True
    return False


def secret_name(path):
    parts = path.lower().split("/")
    name = parts[-1]
    if any(fnmatch.fnmatchcase(name, g) for g in SECRET_OK):
        return False
    if any(seg in SECRET_DIRS for seg in parts[:-1]):
        return True
    return name in SECRET_EXACT or any(fnmatch.fnmatchcase(name, g) for g in SECRET_GLOB)


def run_commit(wid, wt, gd, base, owns_file, out_path, allow):
    branch = "hq/" + wid
    res = {"result": "failed", "sha": None, "head": None, "ahead": None, "worker_commits": None, "branch": branch,
           "files": [], "files_n": 0, "unowned": [], "unowned_n": 0, "unowned_tracked": [], "unowned_tracked_n": 0,
           "blocked": [], "blocked_n": 0, "owns_filtered": False, "detail": "", "worktree": wt, "at": now()}

    def git(*args, **kw):
        env = dict(os.environ)
        env.update({"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"})
        env.update(kw.get("env") or {})
        # 显式指定 git 目录和工作区：worktree 根上的 .git 只是个指针文件，worker 能改写它，不能信
        p = subprocess.run(["git", "--git-dir=" + gd, "--work-tree=" + wt] + HARD + list(args),
                           cwd=wt, env=env, stdin=DEVNULL, stdout=PIPE, stderr=PIPE)
        return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")

    def finish(result, detail):
        res["result"], res["detail"] = result, detail
        if gd and os.path.isdir(gd) and os.path.isdir(wt):
            rc, out, _ = git("rev-parse", "--verify", "-q", "refs/heads/" + branch)
            if rc == 0:
                res["head"] = out.decode("ascii", "replace").strip()
                if base:
                    rc, out, _ = git("rev-list", "--count", base + "..refs/heads/" + branch)
                    if rc == 0 and out.strip().isdigit():
                        res["ahead"] = int(out.strip())
                        # 基线之后、不是这次代提交的提交，都是 worker 自己做的：没经过归属过滤和拦截
                        own = res["ahead"] - (1 if result == "committed" else 0)
                        res["worker_commits"] = own
                        if own > 0:
                            res["detail"] += "%sworker 自己做了 %d 个提交（不经过归属过滤和密钥、大小拦截），审核时按提交区间逐个核对" % ("；" if detail else "", own)
        write_json(out_path, res)
        return res

    retry = "运行 cli-worker.sh commit --id %s 重试" % wid
    if not os.path.isdir(wt):
        return finish("failed", "worktree 不存在：" + wt)
    if not gd or not os.path.isfile(os.path.join(gd, "HEAD")):
        return finish("failed", "找不到这个 worktree 的 git 目录（start 时记下的是 %s）" % (gd or "空"))
    ptr = os.path.join(wt, ".git")
    ptr_ok = False
    if os.path.isfile(ptr) and not os.path.islink(ptr):
        try:
            with open(ptr, "rb") as fh:
                s = fh.read(8192).decode("utf-8", "replace").strip()
        except OSError:
            s = ""
        if s.startswith("gitdir:"):
            tgt = s[len("gitdir:"):].strip()
            ptr_ok = os.path.realpath(tgt if os.path.isabs(tgt) else os.path.join(wt, tgt)) == os.path.realpath(gd)
    if not ptr_ok:
        return finish("blocked", "worktree 根上的 .git 被改动（应是指向 %s 的指针文件）：没有代提交。"
                                 "不要在这个 worktree 里直接运行 git；核对内容、恢复指针后%s" % (gd, retry))
    rc, out, err = git("symbolic-ref", "-q", "HEAD")
    cur = out.decode("utf-8", "replace").strip()
    if rc != 0 or cur != "refs/heads/" + branch:
        where = cur[len("refs/heads/"):] if cur.startswith("refs/heads/") else (cur or "游离的 HEAD")
        return finish("failed", "worktree 不在分支 %s 上（当前：%s），没有代提交；处理后%s" % (branch, where, retry))
    rc, out, err = git("status", "--porcelain=v1", "-z", "-uall", "--ignore-submodules=dirty")
    if rc != 0:
        return finish("failed", "git status 失败：%s" % tail(err))
    entries = parse_status(out)
    if any("U" in xy or xy in ("AA", "DD") for xy, _ in entries):
        return finish("failed", "worktree 里有未解决的合并冲突，没有代提交；解决后%s" % retry)

    pats = load_owns(owns_file)
    res["owns_filtered"] = pats is not None
    cand, unowned, strayed = [], [], []
    for xy, pb in entries:
        p = os.fsdecode(pb)
        if pats is not None and not owned(pats, p.rstrip("/"), p.endswith("/")):
            unowned.append(p)
            if xy != "??" and "A" not in xy:        # 基线里就有的文件被改或被删：越界改动，和新冒出来的临时文件分开列
                strayed.append(p)
        else:
            cand.append((xy, pb, p))
    res["unowned_n"], res["unowned"] = len(unowned), unowned[:LIST_CAP]
    res["unowned_tracked_n"], res["unowned_tracked"] = len(strayed), strayed[:LIST_CAP]
    scope = ("归属外有 %d 个路径没有提交，仍留在 worktree（见 unowned）" % len(unowned)) if unowned else ""
    if strayed:
        scope += "，其中 %d 个是被改动或删除的已跟踪文件（见 unowned_tracked），属于越界改动" % len(strayed)
    if pats is None:
        scope = "没有传 --owns：除被 .gitignore 忽略的以外全部提交（未按归属过滤）"

    try:
        max_mb = float(os.environ.get("HQ_COMMIT_MAX_MB", "") or 10)
    except ValueError:
        max_mb = 10.0
    allowed = set()
    for a in allow:
        while a.startswith("./"):
            a = a[2:]
        allowed.add(a.rstrip("/"))
    blocked = []
    for xy, pb, p in cand:
        try:
            st = os.lstat(os.path.join(os.fsencode(wt), pb.rstrip(b"/")))
        except OSError:
            st = None
        if p.endswith("/") or (st is not None and stat.S_ISDIR(st.st_mode)):
            blocked.append({"path": p, "reason": "嵌套仓库或子模块指针：只会提交成 gitlink，里面的文件进不了分支"})
        elif st is None or p in allowed:
            continue                # 删除，或主会话核对后点名放行
        elif (xy == "??" or "A" in xy) and secret_name(p):
            blocked.append({"path": p, "reason": "密钥类文件名"})
        elif max_mb > 0 and stat.S_ISREG(st.st_mode) and st.st_size > max_mb * 1048576:
            blocked.append({"path": p, "reason": "%.1f MB，超过大小阈值 %g MB" % (st.st_size / 1048576.0, max_mb)})
    if blocked:
        res["blocked_n"], res["blocked"] = len(blocked), blocked[:LIST_CAP]
        return finish("blocked", "有 %d 个路径被拦（见 blocked），整次代提交没有进行，改动都留在 worktree。删掉或忽略它们后%s；"
                                 "核对无误的文件可加 --allow <路径> 点名放行，嵌套仓库要先去掉里面的 .git" % (len(blocked), retry))
    if not cand:
        return finish("no_changes", scope if unowned else "worktree 里没有要提交的改动")

    rc, _, err = git("reset", "-q")         # 索引回到 HEAD：worker 自己暂存的内容不混进这次提交
    if rc != 0:
        return finish("failed", "重置索引失败：%s；处理后%s" % (tail(err), retry))
    paths, chunk, size = [pb for _, pb, _ in cand], [], 0
    for pb in paths + [None]:
        if pb is None or len(chunk) >= 200 or size + len(pb) > 100000:
            if chunk:
                rc, _, err = git("add", "-A", "--", *chunk, env={"GIT_LITERAL_PATHSPECS": "1"})
                if rc != 0:
                    return finish("failed", "git add 失败：%s；处理后%s" % (tail(err), retry))
            chunk, size = [], 0
        if pb is not None:
            chunk.append(pb)
            size += len(pb) + 1
    rc, out, err = git("diff", "--cached", "--name-only", "-z", "--no-renames", "HEAD")
    if rc != 0:
        return finish("failed", "读取暂存内容失败：%s；处理后%s" % (tail(err), retry))
    staged = [os.fsdecode(x) for x in out.split(b"\0") if x]
    if not staged:
        return finish("no_changes", scope if unowned else "worktree 里的改动内容与基线相同，没有要提交的")

    # git 身份：显式给全了（配置或环境变量）就用；完全没配用 hq-worker 兜底；只配了一半或禁止猜测时失败，不替用户拼一个
    ident = []
    strict = all(git("-c", "user.useConfigOnly=true", "var", v)[0] == 0 for v in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"))
    if not strict:
        name = git("config", "--get", "user.name")[1].strip()
        email = git("config", "--get", "user.email")[1].strip()
        only = git("config", "--bool", "--get", "user.useConfigOnly")[1].strip() == b"true"
        from_env = any(os.environ.get(k) for k in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL"))
        if name or email or from_env or only:
            miss = "、".join(k for k, v in (("user.name", name), ("user.email", email)) if not v) or "环境变量给的身份不完整"
            return finish("failed", "git 身份不完整（缺 %s%s），没有代提交；补全身份后%s"
                          % (miss, "，且 user.useConfigOnly=true" if only else "", retry))
        ident = ["-c", "user.name=hq-worker", "-c", "user.email=hq-worker@localhost"]
    before = git("rev-parse", "HEAD")[1].strip()
    rc, _, err = git(*(ident + ["commit", "-q", "--no-verify", "-m", "%s: worker 交付（cli-worker 代提交）" % wid]))
    if rc != 0:
        return finish("failed", "git commit 失败：%s；处理后%s" % (tail(err), retry))
    sha = git("rev-parse", "HEAD")[1].strip()
    tip = git("rev-parse", "--verify", "-q", "refs/heads/" + branch)[1].strip()
    if not sha or sha != tip or sha == before:
        return finish("failed", "提交之后 %s 没有指向新的提交，改动可能没有落在这个分支上" % branch)
    res["sha"] = sha.decode("ascii", "replace")
    res["files_n"], res["files"] = len(staged), staged[:LIST_CAP]
    return finish("committed", scope)


# ---------- 主工作区快照：HEAD、暂存内容和每个脏路径的内容指纹（状态文本相同、内容不同也要看得出来） ----------
def file_print(path):
    try:
        st = os.lstat(path)
    except OSError:
        return "missing"
    if stat.S_ISLNK(st.st_mode):
        try:
            return "link:" + os.fsdecode(os.readlink(path))
        except OSError:
            return "link:?"
    if stat.S_ISDIR(st.st_mode):
        h, n = hashlib.sha256(), 0
        for base, dirs, files in os.walk(path):
            dirs.sort()
            for f in sorted(files):
                try:
                    s = os.lstat(os.path.join(base, f))
                except OSError:
                    continue
                h.update(os.path.join(base, f) + b"\0" + ("%d:%d" % (s.st_size, s.st_mtime_ns)).encode() + b"\0")
                n += 1
                if n >= 2000:
                    return "tree>2000:" + h.hexdigest()
        return "tree:" + h.hexdigest()
    if st.st_size > 64 * 1048576:
        return "big:%d:%d" % (st.st_size, st.st_mtime_ns)
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for blk in iter(lambda: fh.read(1 << 20), b""):
                h.update(blk)
    except OSError:
        return "unreadable"
    return "sha256:" + h.hexdigest()


def main_snapshot(root):
    def git(*args):
        env = dict(os.environ)
        env.update({"GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"})
        p = subprocess.run(["git", "-C", root] + HARD + list(args), env=env, stdin=DEVNULL, stdout=PIPE, stderr=DEVNULL)
        return p.returncode, p.stdout
    snap = {"head": git("rev-parse", "-q", "--verify", "HEAD")[1].decode("ascii", "replace").strip(),
            "ref": git("symbolic-ref", "-q", "HEAD")[1].decode("utf-8", "replace").strip(), "entries": {}}
    staged = {}
    rc, out = git("diff", "--cached", "--raw", "-z", "--no-renames", "--abbrev=40", "HEAD")
    if rc == 0:
        recs = out.split(b"\0")
        for i in range(0, len(recs) - 1, 2):
            staged[recs[i + 1]] = recs[i].decode("ascii", "replace")
    rc, out = git("status", "--porcelain=v1", "-z", "--ignore-submodules=dirty")
    if rc != 0:
        snap["error"] = "git status 失败"
    for xy, pb in parse_status(out):
        snap["entries"][os.fsdecode(pb)] = "%s %s %s" % (xy, file_print(os.path.join(os.fsencode(root), pb.rstrip(b"/"))), staged.get(pb, ""))
    return snap


def main():
    mode, a = sys.argv[1], sys.argv[2:]
    if mode == "commit":
        run_commit(a[0], a[1], a[2], a[3], a[4], a[5], a[6:])
    elif mode == "skip":
        write_json(a[0], {"result": "skipped", "sha": None, "head": None, "ahead": None, "worker_commits": None, "files": [], "files_n": 0,
                          "unowned": [], "unowned_n": 0, "unowned_tracked": [], "unowned_tracked_n": 0,
                          "blocked": [], "blocked_n": 0, "detail": a[1], "at": now()})
    elif mode == "mainsnap":
        write_json(a[1], main_snapshot(a[0]))
    elif mode == "maincmp":
        with open(a[1], encoding="utf-8") as fh:
            before = json.load(fh)
        after = main_snapshot(a[0])
        b, c = before.get("entries") or {}, after.get("entries") or {}
        paths = sorted(p for p in set(b) | set(c) if b.get(p) != c.get(p))
        head = before.get("head") != after.get("head") or before.get("ref") != after.get("ref")
        detail = ""
        if paths or head:
            detail = "worker 运行期间主工作区有变化（按内容比较）：可能是这个无沙箱 worker 越界写的，也可能是主会话或其他会话自己改的，逐个核对"
        if before.get("error") or after.get("error"):
            detail = (detail + "；" if detail else "") + "主工作区的 git status 没读成，结果不完整"
        write_json(a[2], {"changed": bool(paths or head), "head_changed": head, "paths": paths[:LIST_CAP],
                          "paths_n": len(paths), "detail": detail, "checked_at": now()})


main()
PY
}

# 重新（或首次）代提交 worker <ID> 的改动；参数是点名放行的路径。结果写 commit.json
proxy_commit() {
  local d="$WDIR/$ID"
  hq_py commit "$ID" "$ROOT/.hq/worktrees/$ID" "$(rd "$d/gitdir")" "$(rd "$d/base_sha")" "$d/owns" "$d/commit.json" "$@"
}

do_status() {
  local d="$WDIR/$ID" pid ec st en lb state="unknown" minutes=null
  [ -d "$d" ] || { echo "{\"id\":\"$ID\",\"state\":\"unknown\",\"pid\":null,\"exit_code\":null,\"started_at\":null,\"ended_at\":null,\"minutes\":null,\"label\":null,\"commit\":null,\"sandbox\":null,\"main_workspace\":null}"; return 0; }
  pid=$(rd "$d/pid"); ec=$(rd "$d/exit_code"); st=$(rd "$d/started_at"); en=$(rd "$d/ended_at"); lb=$(rd "$d/label")
  if [ -n "$ec" ]; then
    if [ "$ec" = 0 ]; then state=done; else state=failed; fi
  elif alive; then state=running
  else state=unknown   # 进程没了也没有退出码（被 KILL 或宿主重启）
  fi
  python3 -I - "$ID" "$state" "$pid" "$ec" "$st" "$en" "$lb" "$d" <<'PY'
import sys,json,datetime,os
i,state,pid,ec,st,en,lb,d=sys.argv[1:9]
def p(s):
    return datetime.datetime.strptime(s,"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc) if s else None
def load(name):
    try:
        with open(os.path.join(d,name),encoding="utf-8") as fh: return json.load(fh)
    except Exception: return None
def text(name):
    try:
        with open(os.path.join(d,name),encoding="utf-8") as fh: return fh.read().strip()
    except Exception: return ""
a,b=p(st),p(en)
if a and not b and state=="running": b=datetime.datetime.now(datetime.timezone.utc)
m=round((b-a).total_seconds()/60,1) if a and b else None
commit=load("commit.json")
if not isinstance(commit,dict): commit=None
# CLI 正常退出不等于交付：要代提交的 worker，提交失败、被拦或没有结果记录都不算 done
if state=="done" and text("commit_mode")=="1":
    r=commit.get("result") if commit else None
    if r=="blocked": state="commit_blocked"
    elif r not in ("committed","no_changes"):
        state="commit_failed"
        if commit is None: commit={"result":"failed","detail":"没有代提交结果记录（收尾没有正常完成），看 .hq/workers/%s/log；处理后运行 cli-worker.sh commit --id %s 重试"%(i,i)}
o={"id":i,"state":state,"pid":int(pid) if pid else None,"exit_code":int(ec) if ec!="" else None,
 "started_at":st or None,"ended_at":en or None,"minutes":m,"label":lb.strip() or None,
 "commit":commit,"sandbox":load("sandbox.json"),"main_workspace":load("main_check.json")}
sys.stdout.buffer.write((json.dumps(o,ensure_ascii=False)+"\n").encode("utf-8","backslashreplace"))
PY
}

# 宿主沙箱探测：在 Codex 等宿主的沙箱里，主仓库 .git 只读（建不了 worktree），通常也不能联网（worker 连不上模型接口）。
# 以实际写探测为准，写不了就以退出码 3 拒绝，不留半截 worktree，并说明怎么放行；
# 只有禁网环境变量时不拒绝（经放行规则在沙箱外运行的命令可能仍继承该变量），写进 notes 提醒。
host_sandbox_check() {
  local gd probe why=""
  gd=$(git -C "$ROOT" rev-parse --git-common-dir 2>/dev/null) || gd=.git
  case $gd in /*) ;; *) gd="$ROOT/$gd";; esac
  probe="$gd/hq-probe.$$"
  if ( : > "$probe" ) 2>/dev/null; then rm -f "$probe"; else why="写不了 ${gd}（建不了 worktree、提交不了 hq/<id>）"; fi
  if [ -z "$why" ]; then
    [ "${CODEX_SANDBOX_NETWORK_DISABLED:-}" = 1 ] && NOTES="${NOTES}环境变量 CODEX_SANDBOX_NETWORK_DISABLED=1：若 worker 连不上模型接口，说明 cli-worker 仍在宿主沙箱里；"
    return 0
  fi
  [ "${CODEX_SANDBOX_NETWORK_DISABLED:-}" = 1 ] && why="${why}；沙箱也不能联网（worker 连不上模型接口）"
  {
    echo "cli-worker: 当前在宿主沙箱里${CODEX_SANDBOX:+（CODEX_SANDBOX=${CODEX_SANDBOX}）}：${why}。W 通道要在宿主沙箱外运行 cli-worker.sh："
    echo "  Codex 宿主：生成放行规则 bash $SELF codex-rules > ~/.codex/rules/hq.rules（或 install.sh --host codex --with-codex-rules），"
    echo "              重开 Codex 会话后用字面路径调用：bash $SELF start …；交互会话里也可以批准本命令在沙箱外运行一次。"
    echo "  其他宿主：按宿主文档申请在沙箱外执行本命令；做不到就把这些任务改为宿主原生子代理或主会话亲自执行。"
  } >&2
  exit 3
}

# ---------- 后端的实际隔离能力与按项目的无沙箱授权 ----------
sb_rank() { case $1 in read-only) echo 0;; workspace-write) echo 1;; *) echo 2;; esac; }
# 读已 source 的后端在 $SANDBOX 档位下声明的实际权限：设置 ACTUAL、ACTUAL_NOTE。没声明或声明不合法的按无沙箱处理
be_actual() {
  local v=""
  if declare -F be_isolation >/dev/null 2>&1; then v=$(be_isolation 2>/dev/null) || v=""; fi
  ACTUAL=${v%% *}; ACTUAL_NOTE=${v#* }; [ "$ACTUAL_NOTE" = "$v" ] && ACTUAL_NOTE=""
  case $ACTUAL in read-only|workspace-write|danger-full-access) ;;
    *) ACTUAL=danger-full-access; ACTUAL_NOTE="后端没有声明实际隔离能力（be_isolation），按没有沙箱处理";;
  esac
}
# 在档位 $1 下实际权限不比请求宽的后端，顿号分隔（给拒绝信息用）
sandboxed_clis() {
  local f v out=""
  for f in "$BE_DIR"/*.sh; do
    [ -e "$f" ] || continue
    v=$( ( unset -f be_isolation; . "$f"; SANDBOX=$1; declare -F be_isolation >/dev/null 2>&1 && be_isolation ) 2>/dev/null ) || v=""
    case ${v%% *} in read-only|workspace-write|danger-full-access)
      [ "$(sb_rank "${v%% *}")" -le "$(sb_rank "$1")" ] && out="$out${out:+、}$(basename "$f" .sh)";;
    esac
  done
  echo "$out"
}
# 授权记录按项目保存在主仓库自己的 git 配置里（--local：不读全局和系统配置，所有 worktree 共用，不随仓库提交）。
# authz_get <cli> <档位> <实际权限>：有覆盖这个实际权限的记录时输出授权时间
authz_get() {
  local rec t a
  rec=$(git -C "$ROOT" config --local --get "hq-unsandboxed.$1.$2" 2>/dev/null) || return 1
  t=${rec%% *}; a=${rec#* }
  [ -n "$t" ] && [ "$a" != "$rec" ] || return 1
  case $a in read-only|workspace-write|danger-full-access) ;; *) return 1;; esac
  [ "$(sb_rank "$a")" -ge "$(sb_rank "$3")" ] || return 1
  echo "$t"
}
do_authz() { # grant|revoke
  local key t
  [ -n "$CLI" ] || usage
  case "|$CLIS|" in *"|$CLI|"*) ;; *) usage;; esac
  case $SANDBOX in read-only|workspace-write|danger-full-access) ;; *) usage;; esac
  key="hq-unsandboxed.$CLI.$SANDBOX"
  if [ "$1" = revoke ]; then
    git -C "$ROOT" config --local --unset-all "$key" 2>/dev/null
    case $? in 0|5) ;; *) die "改不了本项目的 git 配置（${ROOT}）；在宿主沙箱里时要在沙箱外运行本命令";; esac
    python3 -I -c 'import json,sys;print(json.dumps({"cli":sys.argv[1],"sandbox":sys.argv[2],"revoked":True,"project":sys.argv[3]},ensure_ascii=False))' "$CLI" "$SANDBOX" "$ROOT"
    return 0
  fi
  # shellcheck source=/dev/null
  . "$BE_DIR/$CLI.sh"
  be_actual
  if [ "$(sb_rank "$ACTUAL")" -le "$(sb_rank "$SANDBOX")" ]; then
    echo "cli-worker: $CLI 在 --sandbox $SANDBOX 下的实际权限是 ${ACTUAL}，不比请求的宽，不需要授权，没有写记录"
    return 0
  fi
  t=$(now)
  git -C "$ROOT" config --local --replace-all "$key" "$t $ACTUAL" 2>/dev/null \
    || die "写不了本项目的 git 配置（${ROOT}）；在宿主沙箱里时要在沙箱外运行本命令"
  python3 -I -c 'import json,sys;a=sys.argv;print(json.dumps({"cli":a[1],"sandbox":a[2],"actual":a[3],"note":a[4],"authorized_at":a[5],"project":a[6],"stored_in":"git config --local "+a[7],"revoke":"bash %s revoke-unsandboxed --cli %s --sandbox %s"%(a[8],a[1],a[2])},ensure_ascii=False))' \
    "$CLI" "$SANDBOX" "$ACTUAL" "$ACTUAL_NOTE" "$t" "$ROOT" "$key" "$SELF"
}

do_start() {
  need_id
  [ -n "$CLI" ] && [ -n "$MODEL" ] && [ -n "$BRIEF" ] || usage
  case "|$CLIS|" in *"|$CLI|"*) ;; *) usage;; esac
  case $SANDBOX in read-only|workspace-write|danger-full-access) ;; *) usage;; esac
  # 高风险：各 CLI 的 danger-full-access 映射（codex 原样、claude --dangerously-skip-permissions、opencode/cursor 的全自动批准）都关闭全部防护，
  # 只能由调用方显式确认，不能靠默认值或单个参数开启
  if [ "$SANDBOX" = danger-full-access ] && [ "$ALLOW_DANGER" != 1 ]; then
    echo "cli-worker: --sandbox danger-full-access 需要同时传 --allow-dangerous（会关闭全部沙箱/权限防护）" >&2; exit 2
  fi
  [ -r "$BRIEF" ] || { echo "cli-worker: brief 文件不可读: $BRIEF" >&2; exit 2; }
  BRIEF=$(cd "$(dirname "$BRIEF")" && pwd)/$(basename "$BRIEF")
  if [ -n "$LABEL" ] && ! [[ $LABEL =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$ ]]; then usage; fi
  local o
  for o in ${OWNS[@]+"${OWNS[@]}"}; do
    case $o in ''|/*|..|../*|*/..|*/../*|*$'\n'*)
      echo "cli-worker: --owns 只接受仓库内的相对路径或通配（不能为空、不能以 / 开头、不能含 .. 或换行）: $o" >&2; exit 2;;
    esac
  done
  local env_notes=""
  if [ -n "$ENV_FILE" ]; then
    [ -f "$ENV_FILE" ] && [ -r "$ENV_FILE" ] || { echo "cli-worker: env 文件不可读: $ENV_FILE" >&2; exit 2; }
    # 密钥文件不能被同组或其他用户读取
    python3 -I -c 'import os,sys,stat;sys.exit(1 if os.stat(sys.argv[1]).st_mode & (stat.S_IRWXG|stat.S_IRWXO) else 0)' "$ENV_FILE" \
      || { echo "cli-worker: env 文件权限过宽（需 chmod 600）: $ENV_FILE" >&2; exit 2; }
    ENV_FILE=$(cd "$(dirname "$ENV_FILE")" && pwd)/$(basename "$ENV_FILE")
    # 启动前就按数据解析一遍：不是 KEY=VALUE 的行在这里拒绝（只报行号），不留到后台才失败
    env_notes=$(python3 -I -c "$(envfile_py)" check "$ENV_FILE" | tr -d '\n'; exit "${PIPESTATUS[0]}") || exit 2
  fi
  [ -n "$BASE" ] || BASE=HEAD
  # 先拼好命令（后端可能拒绝某些组合），再建 worktree，避免失败时留下分支
  local -a argv; STDIN_SRC=brief; NOTES=""
  # 代提交默认开启（read-only 除外）；后端确认 worker 一定自己提交干净时可设 BE_COMMIT=0
  BE_COMMIT=1; [ "$SANDBOX" = read-only ] && BE_COMMIT=0
  # shellcheck source=/dev/null
  . "$BE_DIR/$CLI.sh"
  be_argv || { echo "cli-worker: $CLI 不支持 --sandbox $SANDBOX 的组合${NOTES:+：$NOTES}" >&2; exit 2; }
  NOTES="${NOTES}${env_notes}"
  # 后端做不到所请求档位的隔离（实际权限更宽）：本项目没有授权记录就拒绝，什么都不建。授权由用户按项目决定，脚本不替用户决定
  local AUTH_AT=""
  be_actual
  if [ "$(sb_rank "$ACTUAL")" -gt "$(sb_rank "$SANDBOX")" ]; then
    if AUTH_AT=$(authz_get "$CLI" "$SANDBOX" "$ACTUAL"); then
      NOTES="${NOTES}${CLI} 做不到 --sandbox ${SANDBOX} 的隔离，实际权限是 ${ACTUAL}；本项目已于 ${AUTH_AT} 授权放行（撤销：revoke-unsandboxed）；结束后看 status 的 main_workspace 核对主工作区；"
    else
      {
        echo "cli-worker: $CLI 做不到 --sandbox $SANDBOX 这一档的隔离，实际权限是 ${ACTUAL}：${ACTUAL_NOTE}"
        echo "  本项目（${ROOT}）没有这个后端在该档位下运行的授权记录，默认拒绝，什么都没有创建。"
        echo "  先把上面的实际权限原样告诉用户，由用户决定本项目是否放行。用户同意后运行一次（记录按项目保存，以后不再提示）："
        echo "    bash $SELF allow-unsandboxed --cli $CLI --sandbox $SANDBOX"
        echo "  用户不同意：改用 --sandbox $SANDBOX 下有隔离的后端（$(sandboxed_clis "$SANDBOX")），或宿主原生子代理、主会话亲自执行。"
      } >&2
      exit 2
    fi
  fi
  local stdin_file=$BRIEF; [ "$STDIN_SRC" = null ] && stdin_file=/dev/null
  local br="hq/$ID" wt="$ROOT/.hq/worktrees/$ID" d="$WDIR/$ID"
  host_sandbox_check
  git -C "$ROOT" show-ref --verify --quiet "refs/heads/$br" && die "分支 $br 已存在"
  [ -e "$wt" ] && die "worktree 已存在: $wt"
  [ -e "$d" ] && die "worker 目录已存在: $d"
  # .hq/ 必须被 git 忽略；没忽略就写进 .git/info/exclude
  if ! git -C "$ROOT" check-ignore -q .hq/ 2>/dev/null && ! git -C "$ROOT" check-ignore -q .hq/x 2>/dev/null; then
    local ex; ex=$(git -C "$ROOT" rev-parse --git-path info/exclude)
    case $ex in /*) ;; *) ex="$ROOT/$ex";; esac
    mkdir -p "$(dirname "$ex")"; echo ".hq/" >> "$ex"
  fi
  git -C "$ROOT" worktree add -q -b "$br" "$wt" "$BASE" || die "创建 worktree 失败"
  mkdir -p "$d"

  { [ -n "$ENV_FILE" ] && printf 'env_file=%q ' "$ENV_FILE"; printf '%q ' "${argv[@]}"; printf '< %q\n' "$stdin_file"; } > "$d/cmd"
  [ -n "$LABEL" ] && printf '%s\n' "$LABEL" > "$d/label"
  [ -n "$NOTES" ] && printf '%s\n' "$NOTES" > "$d/notes"
  : > "$d/out.jsonl"; : > "$d/log"
  now > "$d/started_at"; printf '%s\n' "$CLI" > "$d/cli"
  # 代提交要用的参数现在就记下（此时 worktree 还没交给 worker）：真正的 git 目录、基线提交、归属、是否代提交
  printf '%s\n' "$BE_COMMIT" > "$d/commit_mode"
  git -C "$wt" rev-parse --absolute-git-dir > "$d/gitdir" 2>/dev/null
  git -C "$wt" rev-parse HEAD > "$d/base_sha" 2>/dev/null
  [ ${#OWNS[@]} -gt 0 ] && printf '%s\n' "${OWNS[@]}" > "$d/owns"
  python3 -I -c 'import json,sys
a=sys.argv
with open(a[1],"w",encoding="utf-8") as fh:
    json.dump({"requested":a[2],"actual":a[3],"enforced":a[4]=="1","note":a[5] or None,"authorized_at":a[6] or None},fh)' \
    "$d/sandbox.json" "$SANDBOX" "$ACTUAL" "$([ "$(sb_rank "$ACTUAL")" -le "$(sb_rank "$SANDBOX")" ] && echo 1 || echo 0)" "$ACTUAL_NOTE" "$AUTH_AT"
  # worker 实际能写工作区以外时，先给主工作区拍快照（按内容），结束后比对
  [ "$ACTUAL" = danger-full-access ] && hq_py mainsnap "$ROOT" "$d/main_before.json"
  # runner：在 worktree 里执行 CLI，结束后收尾并写 exit_code 与 ended_at
  cat > "$d/run.sh" <<'R'
#!/usr/bin/env bash
d=$1; wt=$2; brief=$3; envf=$4; bef=$5; self=$6; root=$7; id=$8; shift 8
cleaned=0
cleanup_be() {
  [ "$cleaned" = 1 ] && return 0; cleaned=1
  if [ -n "$bef" ] && [ -f "$bef" ]; then
    ( . "$bef"; declare -F be_cleanup >/dev/null 2>&1 && be_cleanup "$wt" ) >> "$d/log" 2>&1 || true
  fi
}
trap cleanup_be EXIT
cd "$wt" || { echo 127 > "$d/exit_code"; date -u +%Y-%m-%dT%H:%M:%SZ > "$d/ended_at"; exit 127; }
# env 文件按数据解析（不 source），变量只进 CLI 进程：本脚本的变量和之后代提交的 git 都不受它影响
if [ -n "$envf" ]; then bash "$self" __envexec "$envf" "$@" < "$brief" > "$d/out.jsonl" 2> "$d/log"
else "$@" < "$brief" > "$d/out.jsonl" 2> "$d/log"
fi
ec=$?
# 收尾在 worker 沙箱外：代提交（结果写 commit.json，失败不改 CLI 的退出码）和主工作区核对。
# 没写出 commit.json 时 status 报 commit_failed，不会报 done
( cd "$root" && bash "$self" __finish --id "$id" --cli-exit "$ec" ) >> "$d/log" 2>&1 \
  || echo "cli-worker: 收尾（代提交、主工作区核对）没有正常完成" >> "$d/log"
cleanup_be
echo "$ec" > "$d/exit_code"; date -u +%Y-%m-%dT%H:%M:%SZ > "$d/ended_at"
R
  # 新会话 + 进程组组长（stop 按进程组发信号）。macOS 没有 setsid(1)，退回 python3 的 os.setsid()+exec（pid 不变）
  local -a detach
  if command -v setsid >/dev/null 2>&1; then detach=(setsid)
  else detach=(python3 -I -c 'import os,sys;os.setsid();os.execvp(sys.argv[1],sys.argv[1:])')
  fi
  nohup "${detach[@]}" bash "$d/run.sh" "$d" "$wt" "$stdin_file" "$ENV_FILE" "$BE_DIR/$CLI.sh" "$SELF" "$ROOT" "$ID" "${argv[@]}" > /dev/null 2>&1 < /dev/null &
  echo $! > "$d/pid"
  python3 -I - "$ID" "$br" "$wt" "$(cat "$d/pid")" "$NOTES" "$LABEL" "$d" <<'PY'
import json,os,sys
a=sys.argv
def load(name):
    try:
        with open(os.path.join(a[7],name),encoding="utf-8") as fh: return fh.read()
    except Exception: return None
sb=load("sandbox.json"); owns=load("owns")
o={"id":a[1],"branch":a[2],"worktree":a[3],"pid":int(a[4]),"notes":a[5] or None,"label":a[6] or None,
   "sandbox":json.loads(sb) if sb else None,"owns":[x for x in owns.split("\n") if x] if owns else None}
sys.stdout.buffer.write((json.dumps(o,ensure_ascii=False)+"\n").encode("utf-8","backslashreplace"))
PY
}

# run.sh 在 CLI 退出后调用（内部入口）：代提交和主工作区核对，结果只写状态文件
do_finish() {
  need_id
  local d="$WDIR/$ID"
  [ -d "$d" ] || die "worker 不存在: $ID"
  if [ "$(rd "$d/commit_mode")" != 1 ]; then hq_py skip "$d/commit.json" "read-only 或后端关闭了代提交：不代提交"
  elif [ "$CLI_EXIT" != 0 ]; then hq_py skip "$d/commit.json" "CLI 退出码 ${CLI_EXIT:-未知}：不代提交，改动留在 worktree"
  else proxy_commit
  fi
  if [ -f "$d/main_before.json" ]; then hq_py maincmp "$ROOT" "$d/main_before.json" "$d/main_check.json"; fi
}

commit_result() { # <worker 状态目录>：输出 commit.json 里的 result，读不到输出空
  python3 -I -c 'import json,sys
try:
    with open(sys.argv[1],encoding="utf-8") as fh: print(json.load(fh).get("result") or "")
except Exception: print("")' "$1/commit.json"
}
# 代提交失败或被拦，处理掉原因后重试；--allow 点名放行被密钥名单或大小阈值拦下的路径
do_commit() {
  need_id
  local d="$WDIR/$ID" ec
  [ -d "$d" ] || die "worker 不存在: $ID"
  ec=$(rd "$d/exit_code")
  if [ -z "$ec" ]; then
    if alive; then die "worker 还在运行: ${ID}（结束后再提交）"; fi
    die "worker 没有正常结束（没有退出码）: $ID"
  fi
  [ "$ec" = 0 ] || die "CLI 退出码 ${ec}，不代提交: $ID"
  [ "$(rd "$d/commit_mode")" = 1 ] || die "这个 worker 不代提交（read-only、后端关闭了代提交，或由旧版本启动）: $ID"
  # 只有上次失败、被拦或没留下结果时才重做：已经提交成功的不再动（worktree 可能已被清理，重做只会把记录改坏）
  case $(commit_result "$d") in
    committed|no_changes) echo "cli-worker: $ID 上次的代提交结果不是失败或被拦，不需要重试" >&2;;
    *) proxy_commit ${ALLOWS[@]+"${ALLOWS[@]}"};;
  esac
  do_status
  case $(commit_result "$d") in committed|no_changes) return 0;; *) return 1;; esac
}

do_stop() {
  need_id
  [ -d "$WDIR/$ID" ] || die "worker 不存在: $ID"
  local pid; pid=$(rd "$WDIR/$ID/pid")
  if alive; then
    # run.sh 是 setsid 的进程组组长：对整个进程组发信号
    kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null
    local i; for i in $(seq 1 20); do alive || break; sleep 0.5; done
    if alive; then kill -KILL -- "-$pid" 2>/dev/null || kill -KILL "$pid" 2>/dev/null; sleep 0.3; fi
  fi
  if [ ! -s "$WDIR/$ID/ended_at" ]; then now > "$WDIR/$ID/ended_at"; fi
  [ -s "$WDIR/$ID/exit_code" ] || echo 143 > "$WDIR/$ID/exit_code"
  local cli; cli=$(rd "$WDIR/$ID/cli")
  if [ -n "$cli" ] && [ -f "$BE_DIR/$cli.sh" ]; then
    ( . "$BE_DIR/$cli.sh"; declare -F be_cleanup >/dev/null 2>&1 && be_cleanup "$ROOT/.hq/worktrees/$ID" ) >/dev/null 2>&1 || true
  fi
  do_status
}

do_usage() {
  need_id
  local f="$WDIR/$ID/out.jsonl"
  [ -f "$f" ] || die "worker 不存在: $ID"
  local cli; cli=$(rd "$WDIR/$ID/cli")
  if [ -n "$cli" ] && [ -f "$BE_DIR/$cli.sh" ]; then
    # shellcheck source=/dev/null
    . "$BE_DIR/$cli.sh"; be_usage "$f"
  else
    echo '{"tokens":null,"cost_usd":null,"source":null}'
  fi | python3 -I -c 'import json,sys;o=json.loads(sys.stdin.read());o["label"]=sys.argv[1] or None;print(json.dumps(o,ensure_ascii=False))' "$(rd "$WDIR/$ID/label" | tr -d '\n')"
}

do_list() {
  [ -d "$WDIR" ] || exit 0
  local d
  for d in "$WDIR"/*/; do [ -d "$d" ] || continue; ID=$(basename "$d"); do_status; done
}

case $CMD in
  start) do_start;;
  status) need_id; do_status;;
  stop) do_stop;;
  usage) do_usage;;
  list) [ -z "$ID$CLI$MODEL$BRIEF" ] || usage; do_list;;
  commit) do_commit;;
  allow-unsandboxed) do_authz grant;;
  revoke-unsandboxed) do_authz revoke;;
  __finish) do_finish;;
  *) usage;;
esac
