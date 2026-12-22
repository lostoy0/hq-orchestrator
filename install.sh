#!/usr/bin/env bash
# hq-orchestrator 安装脚本：只复制文件，不修改任何用户配置（唯一例外：显式 --with-codex-rules 时写一个 Codex 规则文件）。
# 兼容 bash 3.2（macOS 自带），不使用关联数组。
# 一行安装：curl -fsSL https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v<版本>/install.sh | bash -s -- --host auto
set -u
HQ_VERSION=0.25.5
SKILLS=(hq hq-retro hq-plan hq-prd hq-research hq-arch hq-design hq-blueprint hq-launch)  # 安装的技能目录（skills/<名>）；新增技能加在这里
# 已从登记表去掉、但以前装过副本的目录（key 个人范围 项目范围；- 表示该范围不适用）：--list 标为孤儿，--update 移到备份目录，--uninstall 删除
# v0.13.0 移除 Gemini CLI：项目级 .gemini/skills 仍标孤儿；个人 ~/.gemini/skills 自 Antigravity 适配起归 gemini-skills 正式管理
LEGACY_DIRS="gemini - .gemini/skills"
HQ_REPO_URL_DEFAULT=https://github.com/lostoy0/hq-orchestrator.git

usage() {
  cat <<U
hq-orchestrator 安装脚本 v${HQ_VERSION}
把 /hq 和各阶段技能复制到 AI 编程工具会读取的目录。只复制文件，不改任何配置（--with-codex-rules 除外）。

用法
  install.sh --host <宿主> [选项]    安装
  install.sh --list        [选项]    只看检测结果、已装副本和安装计划，不写入
  install.sh --update      [选项]    把本脚本装过的副本更新到当前版本（加 --latest 更新到最新发布版本）；
                                     有本地改动或会降级时先列出差异、不改任何文件（退出码 3）
  install.sh --uninstall   [选项]    删除本脚本装过的副本（只删有安装记录的；加 --host 只删这些工具的）
  install.sh --help                  显示本说明

常用示例
  ./install.sh --host auto                                   自动检测本机工具，装到个人目录（推荐）
  ./install.sh --host claude --scope project                 只装进当前项目
  ./install.sh --host codex --with-agents --model-map auto   装 Codex，并按本机模型生成档位模板
  ./install.sh --list                                        先看会装到哪里
  ./install.sh --update                                      升级已装的副本
  ./install.sh --update --latest                             先查最新发布版本，再升级到那个版本
  curl -fsSL https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v${HQ_VERSION}/install.sh | bash -s -- --host auto
                                                             不 clone 仓库，一行安装

━━ 装给谁 ━━
  --host <宿主>          要装给哪些工具，可逗号分隔多个；配合 --update、--uninstall 时只处理这些工具的副本
                           auto    自动检测本机已装的工具
                           all     全部：claude、codex、dsh、opencode、antigravity、cursor
                           both    旧写法，等同 claude,codex
                         例：--host auto
                             --host claude,codex
                             --uninstall --host codex

━━ 装到哪 ━━
  --scope user|project   user（默认）装到个人目录，所有项目都能用；project 只装进一个项目
                         例：--scope project
  --project-dir <路径>   配合 --scope project 指定项目，默认当前目录
                         例：--scope project --project-dir ~/code/my-app
  --layout minimal|per-host
                         minimal（默认）只装到能覆盖所选工具的最少目录，同一工具不会读到两份
                         per-host 每个工具装到自己的专属目录
                         例：--host claude,codex --layout per-host
  目录对照：~/.claude/skills 被 claude、opencode、cursor 读取；
           ~/.agents/skills 被 codex、dsh、opencode、antigravity（本机默认）读取；
           ~/.gemini/skills（云端形态 A 或已存在时使用）与 ~/.gemini/config/skills 被 antigravity 读取（详见 adapters/skill-dirs.tsv）
           dsh 也会读取 ~/.agents/skills，所以装过 codex 的不必再装 dsh

━━ 子代理档位模板（让 T0–T4 用不同模型，codex、opencode 有模板）━━
  --with-agents          同时安装 hq-t0…hq-t4 模板；配合 --update 时刷新已装的模板（保留文件里填的模型和思考深度）
                         例：--host codex --with-agents
                             --update --with-agents
  --model-map <映射>     生成模板时填入模型，只能配合一个宿主；没填的档位保留占位符
                           codex           写模型名，可带 #思考深度（模型只支持部分深度时要带）；可写 auto，
                                           按本机 codex 模型目录推荐模型和它支持的深度
                           opencode        写 provider/model，可带 #思考深度
                         例：--host codex --with-agents --model-map auto
                             --host codex --with-agents --model-map 'T0=<模型>#high,T3=<模型>'
                             --host opencode --with-agents --model-map 'T0=<提供方>/<模型>,T4=<提供方>/<模型>#high'
  --with-codex-agents    旧写法：只装 Codex 模板，不管 --host 是什么
                         例：--host claude --with-codex-agents

━━ Codex 宿主放行规则（Codex 当主宿主、要用 W 通道时需要）━━
  --with-codex-rules     写 hq.rules 到 ~/.codex/rules/（--scope project 时写 <项目>/.codex/rules/，项目需被 Codex 信任）。
                         只放行刚装好的 cli-worker.sh 和 git worktree add/remove/prune、add、commit、merge、
                         cherry-pick、branch -d，这些命令在 Codex 沙箱外运行，其余照旧；删掉该文件即撤销。
                         这是本脚本唯一会写入工具配置目录的选项，不加就不写。配合 --update 时按本版本刷新已有的规则文件
                         例：--host codex --with-codex-rules
                             --update --with-codex-rules

━━ 版本 ━━
  --latest               先查仓库最新的发布标签（vX.Y.Z），比本脚本新就下载那个版本再执行，否则用本脚本；
                         常配合 --update、--list。需要 git 和网络；不能和 HQ_REF 同时用
                         例：--update --latest
                             --list --latest --scope project --project-dir ~/code/my-app

━━ 预览与覆盖 ━━
  --dry-run              只打印将要做的事，不写入
                         例：--host auto --dry-run
  --force                目标已存在时覆盖（默认不覆盖，退出码 3）；配合 --update 时覆盖本地改动或降级，
                         旧副本另存到 \${HQ_CACHE_DIR:-~/.hq-orchestrator}/backup/
                         例：--host claude --force
                             --update --force

━━ 环境变量 ━━
  HQ_REF=<标签或分支>    一行安装时下载哪个版本，默认 v${HQ_VERSION}
                         例：HQ_REF=main bash install.sh --host auto
  HQ_CACHE_DIR=<目录>    下载缓存目录，默认 ~/.hq-orchestrator；升级时另存的旧副本放在它下面的 backup/
                         例：HQ_CACHE_DIR=/tmp/hq bash install.sh --host auto
  HQ_REPO_URL=<地址>     从哪个 git 仓库下载，默认 GitHub 上的 lostoy0/hq-orchestrator
                         例：HQ_REPO_URL=https://example.com/fork.git bash install.sh --host auto
  DSH_HOME=<目录>        dsh 的主目录，默认 ~/.dsh
                         例：DSH_HOME=~/tools/dsh ./install.sh --host dsh
  CODEX_RULES_DIR=<目录>  改放 Codex 放行规则的目录（--with-codex-rules）
  CODEX_AGENTS_DIR、OPENCODE_AGENTS_DIR=<目录>
                         改放子代理模板的目录
                         例：CODEX_AGENTS_DIR=~/tmp/agents ./install.sh --host codex --with-agents

━━ 退出码 ━━
  0 成功    2 参数非法    3 目标已存在、副本有本地改动或会降级（看过差异后加 --force）
  4 没有可操作的对象    5 下载失败或安装包不完整（没有改动已装副本）
  6 写入失败（复制、核对或切换出错；已装副本已恢复原样，或按提示手动恢复）
U
}
die2() { echo "错误: $1" >&2; echo "运行 install.sh --help 查看用法和例子" >&2; exit 2; }

is_ver() { case "$1" in [0-9]*.[0-9]*.[0-9]*) case "$1" in *[!0-9.]*) return 1;; esac; return 0;; esac; return 1; }
# X.Y.Z 比较：$1 比 $2 新时返回 0
ver_gt() { local IFS=. i; local a=($1) b=($2)
  for i in 0 1 2; do
    [ "${a[$i]:-0}" -gt "${b[$i]:-0}" ] && return 0
    [ "${a[$i]:-0}" -lt "${b[$i]:-0}" ] && return 1
  done; return 1; }
# 仓库里最新的发布标签（只认 vX.Y.Z），输出不带 v 的版本号
latest_tag() { git ls-remote --tags --refs "$1" 'v*' 2>/dev/null \
  | sed -n 's#.*refs/tags/v\([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\)$#\1#p' \
  | sort -t. -k1,1n -k2,2n -k3,3n | tail -1; }

# ---------- --latest：先查最新发布版本，比本脚本新就改用它（参数里去掉 --latest 再转交） ----------
url=${HQ_REPO_URL:-$HQ_REPO_URL_DEFAULT}
latest=0; ARGS=()
for a in "$@"; do if [ "$a" = --latest ]; then latest=1; else ARGS+=("$a"); fi; done
set -- ${ARGS[@]+"${ARGS[@]}"}
boot_ref=""
if [ $latest -eq 1 ]; then
  [ -z "${HQ_REF:-}" ] || die2 "--latest 不能和 HQ_REF 同时使用"
  command -v git >/dev/null 2>&1 || { echo "错误: --latest 需要 git 查询版本" >&2; exit 5; }
  lv=$(latest_tag "$url")
  [ -n "$lv" ] || { echo "错误: 查不到 $url 的发布版本（网络不通或没有 vX.Y.Z 标签）" >&2; exit 5; }
  if ver_gt "$lv" "$HQ_VERSION"; then echo "最新发布版本 v${lv}（本脚本 v${HQ_VERSION}），改用 v${lv} 执行"; boot_ref=v$lv
  elif [ "$lv" = "$HQ_VERSION" ]; then echo "本脚本 v${HQ_VERSION} 就是最新发布版本"
  else echo "本脚本 v${HQ_VERSION} 比最新发布版本 v${lv} 还新（开发中的版本），用本脚本执行"; fi
fi

# ---------- 引导：不在仓库里运行（或 --latest 要换版本）时先下载 ----------
src="${BASH_SOURCE[0]:-}"
ROOT=""
if [ -n "$src" ] && [ -f "$src" ]; then ROOT="$(cd "$(dirname "$src")" && pwd)"; fi
if [ -n "$boot_ref" ] || [ -z "$ROOT" ] || [ ! -f "$ROOT/skills/hq/SKILL.md" ]; then
  ref=${boot_ref:-${HQ_REF:-v$HQ_VERSION}}
  cache=${HQ_CACHE_DIR:-$HOME/.hq-orchestrator}
  dst="$cache/$(printf '%s' "$ref" | tr '/' '_')"
  # 版本标签（vX.Y.Z）下载过就复用；分支名每次重新下载
  if [ ! -f "$dst/install.sh" ] || ! printf '%s' "$ref" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
    command -v git >/dev/null 2>&1 || { echo "错误: 需要 git 才能下载 hq-orchestrator" >&2; exit 5; }
    mkdir -p "$cache" || exit 5
    tmp=$(mktemp -d "$cache/.dl.XXXXXX") || exit 5
    echo "下载 hq-orchestrator $ref <- $url"
    if ! git clone -q --depth 1 --branch "$ref" "$url" "$tmp/src" 2>"$tmp/err"; then
      cat "$tmp/err" >&2; rm -rf "$tmp"
      echo "错误: 下载失败（ref=${ref}）。可设置 HQ_REF=<标签或分支> 后重试" >&2; exit 5
    fi
    rm -rf "$dst"; mv "$tmp/src" "$dst"; rm -rf "$tmp"
  fi
  [ -f "$dst/skills/hq/SKILL.md" ] || { echo "错误: 下载内容不完整: $dst" >&2; exit 5; }
  exec bash "$dst/install.sh" "$@"
fi

# ---------- 参数 ----------
action=install; host=""; scope="user"; pdir=""; layout="minimal"; agents=0; codex_agents=0; codex_rules=0; mmap=""; force=0; dry=0
while [ $# -gt 0 ]; do
  case "$1" in
    --host) [ $# -ge 2 ] || die2 "--host 缺少值"; host=$2; shift 2;;
    --scope) [ $# -ge 2 ] || die2 "--scope 缺少值"; scope=$2; shift 2;;
    --project-dir) [ $# -ge 2 ] || die2 "--project-dir 缺少值"; pdir=$2; shift 2;;
    --layout) [ $# -ge 2 ] || die2 "--layout 缺少值"; layout=$2; shift 2;;
    --with-agents) agents=1; shift;;
    --with-codex-agents) codex_agents=1; shift;;
    --with-codex-rules) codex_rules=1; shift;;
    --model-map) [ $# -ge 2 ] || die2 "--model-map 缺少值"; mmap=$2; shift 2;;
    --force) force=1; shift;;
    --dry-run) dry=1; shift;;
    --list) action=list; shift;;
    --update) action=update; shift;;
    --uninstall) action=uninstall; shift;;
    -h|--help) usage; exit 0;;
    *) die2 "未知参数: $1";;
  esac
done
case "$scope" in user|project) ;; *) die2 "--scope 必须是 user|project";; esac
case "$layout" in minimal|per-host) ;; *) die2 "--layout 必须是 minimal|per-host";; esac
if [ "$scope" = project ]; then
  [ -n "$pdir" ] || pdir=$PWD
  [ -d "$pdir" ] || die2 "项目目录不存在: $pdir"
  pdir="$(cd "$pdir" && pwd)"
fi
[ "$action" = install ] && [ -z "$host" ] && die2 "安装需要 --host（不确定就用 --host auto）"
[ "$action" = list ] && [ -z "$host" ] && host=auto

# ---------- 读登记表 ----------
[ -f "$ROOT/adapters/hosts.tsv" ] && [ -f "$ROOT/adapters/skill-dirs.tsv" ] || {
  echo "错误: 缺少登记表 adapters/hosts.tsv 或 adapters/skill-dirs.tsv" >&2; exit 2; }
D_KEY=(); D_USER=(); D_PROJ=()
while read -r k u p; do
  case "$k" in ''|\#*) continue;; esac
  D_KEY+=("$k"); D_USER+=("$u"); D_PROJ+=("$p")
done <"$ROOT/adapters/skill-dirs.tsv"
L_KEY=(); L_USER=(); L_PROJ=()
set -- $LEGACY_DIRS
while [ $# -ge 3 ]; do L_KEY+=("$1"); L_USER+=("$2"); L_PROJ+=("$3"); shift 3; done
H_ID=(); H_LEVEL=(); H_PRIM=(); H_READS=(); H_CMD=(); H_DIR=(); H_NOTE=()
while read -r id lv pr rd cmd dd note; do
  case "$id" in ''|\#*) continue;; esac
  H_ID+=("$id"); H_LEVEL+=("$lv"); H_PRIM+=("$pr"); H_READS+=("$rd"); H_CMD+=("$cmd"); H_DIR+=("$dd"); H_NOTE+=("$note")
done <"$ROOT/adapters/hosts.tsv"
# 子代理模板登记表（--with-agents 安装、--update 核对与刷新）
A_FMT=(); A_USER=(); A_PROJ=(); A_ENV=(); A_EXT=()
if [ -f "$ROOT/adapters/agent-dirs.tsv" ]; then
  while read -r f u p e x; do
    case "$f" in ''|\#*) continue;; esac
    A_FMT+=("$f"); A_USER+=("$u"); A_PROJ+=("$p"); A_ENV+=("$e"); A_EXT+=("$x")
  done <"$ROOT/adapters/agent-dirs.tsv"
fi

expand() { local s=$1; s=${s/@DSH_HOME@/${DSH_HOME:-$HOME/.dsh}}; s=${s/#\~/$HOME}; printf '%s' "$s"; }
host_idx() { local i; for i in "${!H_ID[@]}"; do [ "${H_ID[$i]}" = "$1" ] && { echo "$i"; return 0; }; done; return 1; }
dir_idx()  { local i; for i in "${!D_KEY[@]}"; do [ "${D_KEY[$i]}" = "$1" ] && { echo "$i"; return 0; }; done; return 1; }
dir_path() { local i p; i=$(dir_idx "$1") || return 1
  if [ "$scope" = project ]; then p=${D_PROJ[$i]}; [ "$p" = - ] && return 1; printf '%s/%s' "$pdir" "$p"
  else p=${D_USER[$i]}; [ "$p" = - ] && return 1; expand "$p"; fi; }
legacy_path() { local i p; for i in ${L_KEY[@]+"${!L_KEY[@]}"}; do [ "${L_KEY[$i]}" = "$1" ] || continue
  if [ "$scope" = project ]; then p=${L_PROJ[$i]}; [ "$p" = - ] && return 1; printf '%s/%s' "$pdir" "$p"
  else p=${L_USER[$i]}; [ "$p" = - ] && return 1; expand "$p"; fi; return 0; done; return 1; }
reads() { local i; i=$(host_idx "$1"); case ",${H_READS[$i]}," in *",$2,"*) return 0;; esac; return 1; }
in_list() { local x n=$1; shift; for x in "$@"; do [ "$x" = "$n" ] && return 0; done; return 1; }

detect() {  # 本机装了哪些工具：检测命令与系统绝对路径（HQ_NO_CMD_DETECT=1 时跳过，测试用）或检测用户目录存在
  local i out=()
  for i in "${!H_ID[@]}"; do
    local c=${H_CMD[$i]} d=${H_DIR[$i]} hit=0 old_ifs=$IFS
    if [ "${HQ_NO_CMD_DETECT:-0}" != 1 ] && [ "$c" != - ]; then
      local cc; IFS=,
      for cc in $c; do command -v "$cc" >/dev/null 2>&1 && hit=1; done
      IFS=$old_ifs
    fi
    if [ "$d" != - ]; then
      local dd; IFS=,
      for dd in $d; do
        if [ "$dd" = /opt/antigravity/bin ] && [ -n "${HQ_ANTIGRAVITY_OPT_DIR:-}" ]; then
          [ -d "$HQ_ANTIGRAVITY_OPT_DIR" ] && hit=1
        else
          case "$dd" in
            /*) [ "${HQ_NO_CMD_DETECT:-0}" != 1 ] && [ -d "$dd" ] && hit=1;;
            *)  [ -d "$(expand "$dd")" ] && hit=1;;
          esac
        fi
      done
      IFS=$old_ifs
    fi
    if [ "${H_ID[$i]}" = dsh ] && [ -n "${DSH_HOME:-}" ]; then hit=1; fi
    [ $hit = 1 ] && out+=("${H_ID[$i]}")
  done
  [ ${#out[@]} -gt 0 ] && echo "${out[@]}"
}

# 解析 --host 为宿主列表 HOSTS
HOSTS=()
resolve_hosts() {
  local v=$1 h
  case "$v" in
    auto) local d; d=$(detect)
          [ -n "$d" ] || { echo "未检测到任何已知工具（${H_ID[*]}）。请用 --host 指定。" >&2; exit 4; }
          for h in $d; do HOSTS+=("$h"); done;;
    all) HOSTS=("${H_ID[@]}");;
    both) HOSTS=(claude codex);;
    *) local IFS=,; for h in $v; do
         [ -n "$h" ] || continue
         [ "$h" = gemini ] && die2 "已不支持 Gemini CLI（v0.13.0 起移除）。其余可选宿主: ${H_ID[*]}"
         host_idx "$h" >/dev/null || die2 "--host 不认识的宿主: ${h}（可选 auto|all|${H_ID[*]}；both 为旧写法）"
         in_list "$h" ${HOSTS[@]+"${HOSTS[@]}"} || HOSTS+=("$h")
       done
       [ ${#HOSTS[@]} -gt 0 ] || die2 "--host 为空";;
  esac
}

# 计算要装的目录 KEYS
is_agy_form_a() {  # 形态 A（远程云端 devbox）或已有 ~/.gemini/skills 时个人主目录选 gemini-skills；本机形态 B 统一用 agents（~/.agents/skills）
  [ -d "$HOME/.gemini/skills" ] && return 0
  if [ -n "${HQ_ANTIGRAVITY_OPT_DIR:-}" ]; then
    [ -d "$HQ_ANTIGRAVITY_OPT_DIR" ] && return 0
  elif [ "${HQ_NO_CMD_DETECT:-0}" != 1 ]; then
    [ -d /opt/antigravity/bin ] && return 0
  fi
  [ "${HQ_NO_CMD_DETECT:-0}" != 1 ] && command -v agy-plugin-proxy >/dev/null 2>&1 && return 0
  return 1
}
host_prim() {  # $1=宿主名：返回该宿主在当前形态下的主目录 key
  local i; i=$(host_idx "$1")
  if [ "$1" = antigravity ] && [ "$scope" = user ] && is_agy_form_a; then echo gemini-skills
  else echo "${H_PRIM[$i]}"; fi
}
KEYS=()
plan_dirs() {
  local h i k
  if [ "$layout" = per-host ]; then
    for h in "${HOSTS[@]}"; do i=$(host_idx "$h"); k=$(host_prim "$h")
      if ! dir_path "$k" >/dev/null 2>&1; then
        local rk old_ifs=$IFS; IFS=,; k=""
        for rk in ${H_READS[$i]}; do dir_path "$rk" >/dev/null 2>&1 && { k=$rk; break; }; done
        IFS=$old_ifs
      fi
      [ -n "$k" ] || { echo "错误: 宿主 ${h} 在 ${scope} 范围没有可用目录" >&2; exit 2; }
      in_list "$k" ${KEYS[@]+"${KEYS[@]}"} || KEYS+=("$k"); done
    return
  fi
  # 贪心最小覆盖：每轮选能覆盖最多未覆盖宿主的目录；打平时优先“某个未覆盖宿主的专属目录”，再按 skill-dirs.tsv 顺序
  local left=("${HOSTS[@]}")
  while [ ${#left[@]} -gt 0 ]; do
    local best="" bn=0 bp=0
    for k in "${D_KEY[@]}"; do
      dir_path "$k" >/dev/null 2>&1 || continue
      local n=0 p=0
      for h in "${left[@]}"; do
        reads "$h" "$k" && n=$((n+1))
        [ "$(host_prim "$h")" = "$k" ] && p=1
      done
      if [ $n -gt $bn ] || { [ $n -eq $bn ] && [ $n -gt 0 ] && [ $p -gt $bp ]; }; then best=$k; bn=$n; bp=$p; fi
    done
    [ -n "$best" ] || { echo "错误: 登记表有误，无法覆盖: ${left[*]}" >&2; exit 2; }
    KEYS+=("$best")
    local nl=(); for h in "${left[@]}"; do reads "$h" "$best" || nl+=("$h"); done
    left=(${nl[@]+"${nl[@]}"})
  done
}
readers_of() { local h out=(); for h in "${HOSTS[@]}"; do reads "$h" "$1" && out+=("$h"); done; echo "${out[*]}"; }

run() { if [ $dry -eq 1 ]; then echo "[dry-run] $*"; else "$@"; fi; }
json_hosts() { local h s=""; for h in "$@"; do s="$s${s:+,}\"$h\""; done; printf '[%s]' "$s"; }
write_marker() {  # $1=技能目录 $2=dir key $3=hosts json $4=技能名（默认目录名）
  [ $dry -eq 1 ] && return 0
  printf '{"name":"%s","version":"%s","source":"%s","dir_key":"%s","scope":"%s","hosts":%s,"installed_at":"%s"}\n' \
    "${4:-$(basename "$1")}" "$HQ_VERSION" "$ROOT" "$2" "$scope" "$3" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$1/.hq-install.json"
}
marker_hosts() { sed -n 's/.*"hosts":\(\[[^]]*\]\).*/\1/p' "$1" 2>/dev/null; }
marker_version() { sed -n 's/.*"version":"\([^"]*\)".*/\1/p' "$1" 2>/dev/null; }
write_skill_path() {  # 个人范围：记下 hq 技能目录，供 SKILL.md 查找脚本
  [ "$scope" = user ] && [ $dry -eq 0 ] || return 0
  mkdir -p "$HOME/.hq" && printf '%s\n' "$1" >"$HOME/.hq/skill-path" || echo "警告: 写不了 ~/.hq/skill-path" >&2
}

# ---------- 文件清单：每个副本里的 .hq-install.sum 记下装进去时每个文件的 cksum，升级前据此判断本地改动 ----------
CACHE=${HQ_CACHE_DIR:-$HOME/.hq-orchestrator}
BK="$CACHE/backup/$(date -u +%Y%m%dT%H%M%SZ)-$$"   # 本次另存旧副本的目录（用到才建）
SUM_TMP=""
sum_tmp() { [ -n "$SUM_TMP" ] || SUM_TMP=$(mktemp -d 2>/dev/null) || { echo "错误: 建不了临时目录" >&2; exit 6; }; }
sums() {  # 目录里每个文件的 “cksum 字节数 ./相对路径”，按路径排序；不含安装记录、__pycache__、.DS_Store
  (cd "$1" && find . -type f ! -name .hq-install.json ! -name .hq-install.sum ! -name .DS_Store ! -path '*/__pycache__/*' \
     -exec cksum {} + ) | LC_ALL=C sort -k3
}
src_sums() {  # 安装包里技能 $1 装好后应有的清单（hq 另带仓库根的 CHANGELOG.md 与同步到 HQ_VERSION 的 VERSION）
  { if [ "$1" = hq ]; then
      sums "$ROOT/skills/$1" | awk '$3 != "./VERSION"'
      printf '%s\n' "$HQ_VERSION" | cksum | awk '{print $1, $2, "./VERSION"}'
    else
      sums "$ROOT/skills/$1"
    fi
    if [ "$1" = hq ] && [ -f "$ROOT/CHANGELOG.md" ]; then
      (cd "$ROOT" && cksum CHANGELOG.md) | awk '{print $1, $2, "./CHANGELOG.md"}'; fi
  } | LC_ALL=C sort -k3
}
src_of() { if [ "$1" = hq ] && [ "$2" = ./CHANGELOG.md ]; then echo "$ROOT/CHANGELOG.md"; else echo "$ROOT/skills/$1/${2#./}"; fi; }
# 副本 $1（技能 $2，安装记录版本 $3）相对装进去时改了哪些文件：输出相对路径；返回 0 没改、1 改了、2 无从判断
# 依据：副本里的 .hq-install.sum；没有清单（v0.24.6 及更早装的）时用下载缓存里同版本的原件（$CACHE/v<版本>）
local_changes() {
  sum_tmp; local base="$SUM_TMP/base" cur="$SUM_TMP/cur"
  if [ -f "$1/.hq-install.sum" ]; then LC_ALL=C sort -k3 "$1/.hq-install.sum" >"$base"
  elif [ -n "$3" ] && [ -f "$CACHE/v$3/skills/$2/SKILL.md" ]; then
    { sums "$CACHE/v$3/skills/$2"
      if [ "$2" = hq ] && [ -f "$1/CHANGELOG.md" ] && [ -f "$CACHE/v$3/CHANGELOG.md" ]; then
        (cd "$CACHE/v$3" && cksum CHANGELOG.md) | awk '{print $1, $2, "./CHANGELOG.md"}'; fi
    } | LC_ALL=C sort -k3 >"$base"
  else return 2; fi
  sums "$1" >"$cur"
  cmp -s "$base" "$cur" && return 0
  LC_ALL=C sort "$base" >"$base.s"; LC_ALL=C sort "$cur" >"$cur.s"
  comm -3 "$base.s" "$cur.s" | sed 's/^[[:space:]]*//' | cut -d' ' -f3- | LC_ALL=C sort -u
  return 1
}
show_changes() {  # $1=副本 $2=技能名，其余是 local_changes 列出的相对路径：给出本地文件与新版本的差异
  local c=$1 n=$2 f new; shift 2
  for f in "$@"; do
    if [ "$n" = hq ] && [ "$f" = ./VERSION ]; then
      sum_tmp; printf '%s\n' "$HQ_VERSION" >"$SUM_TMP/src_ver"; new="$SUM_TMP/src_ver"
    else
      new=$(src_of "$n" "$f")
    fi
    if [ ! -e "$c/$f" ]; then echo "    本地删掉了 ${f#./}"
    elif [ ! -e "$new" ]; then echo "    本地新增 ${f#./}（新版本没有这个文件）"
    else
      echo "    本地改过 ${f#./}（--- 新版本  +++ 本地）："
      diff -u "$new" "$c/$f" 2>/dev/null | sed -n '3,42p' | sed 's/^/      /'
      [ "$(diff -u "$new" "$c/$f" 2>/dev/null | wc -l)" -gt 42 ] && echo "      …（完整差异：diff -u '$new' '$c/$f'）"
    fi
  done
  return 0
}
backup_move() {  # $1=要另存的路径 $2=它原来的位置：移到 $BK 下同样的路径
  local d="$BK$2"
  if mkdir -p "$(dirname "$d")" 2>/dev/null && mv "$1" "$d" 2>/dev/null; then echo "  旧的 $2 另存到 $d"; return 0; fi
  echo "警告: 没能把 $2 的旧副本另存到 ${d}，它留在 $1" >&2; return 1
}

# ---------- 暂存与切换：先在目标的同级暂存目录里放好全套并核对，全部成功才逐个换上；中途失败恢复已换的 ----------
TX_DST=(); TX_STG=(); TX_BAK=(); TX_OLD=(); TX_MSG=(); TX_PAR=(); TX_ROOTS=(); TXR=""; TX_LIVE=0; TX_KEEP=0
tx_cleanup() {
  local r
  if [ $TX_LIVE -eq 1 ] || [ $TX_KEEP -eq 1 ]; then
    for r in ${TX_ROOTS[@]+"${TX_ROOTS[@]}"}; do echo "注意: 暂存目录 $r 里还有旧副本（*.old），确认无误后手动删除" >&2; done
  else
    for r in ${TX_ROOTS[@]+"${TX_ROOTS[@]}"}; do rm -rf "$r"; done
  fi
  TX_ROOTS=(); TX_PAR=()
  [ -n "$SUM_TMP" ] && rm -rf "$SUM_TMP"
  [ -n "${render_tmp:-}" ] && rm -rf "$render_tmp"
  return 0
}
trap tx_cleanup EXIT
tx_root() {  # 在父目录 $1 下建（或复用）暂存目录，结果放在 TXR
  local i; TXR=""
  for i in ${TX_PAR[@]+"${!TX_PAR[@]}"}; do [ "${TX_PAR[$i]}" = "$1" ] && { TXR=${TX_ROOTS[$i]}; return 0; }; done
  mkdir -p "$1" 2>/dev/null && TXR=$(mktemp -d "$1/.hq-stage.XXXXXX" 2>/dev/null) \
    || { echo "错误: 无法在 $1 里暂存（目录不存在或不可写）" >&2; return 1; }
  TX_PAR+=("$1"); TX_ROOTS+=("$TXR")
}
tx_add() { TX_DST+=("$1"); TX_STG+=("$2"); TX_BAK+=("$3"); TX_OLD+=(""); TX_MSG+=("$4"); }
stage_skill() {  # $1=技能名 $2=目标路径 $3=dir key $4=hosts json $5=1 时旧副本另存 $6=成功后输出的一行
  tx_root "$(dirname "$2")" || return 1
  local n=${#TX_DST[@]}; local t="$TXR/new.$n"
  if ! cp -R "$ROOT/skills/$1" "$t" 2>"$TXR/err.$n"; then
    cat "$TXR/err.$n" >&2; echo "错误: 复制 skills/$1 到 $(dirname "$2") 失败" >&2; return 1; fi
  if [ "$1" = hq ] && [ -f "$ROOT/CHANGELOG.md" ] && ! cp "$ROOT/CHANGELOG.md" "$t/CHANGELOG.md"; then
    echo "错误: 复制 CHANGELOG.md 失败" >&2; return 1; fi
  if [ "$1" = hq ] && ! printf '%s\n' "$HQ_VERSION" >"$t/VERSION"; then
    echo "错误: 写入 VERSION 失败" >&2; return 1; fi
  sums "$t" >"$TXR/sum.$n"; src_sums "$1" >"$TXR/want.$n"
  cmp -s "$TXR/sum.$n" "$TXR/want.$n" || { echo "错误: 暂存的 $1 与安装包不一致（复制不完整）" >&2; return 1; }
  if ! { cp "$TXR/sum.$n" "$t/.hq-install.sum" && write_marker "$t" "$3" "$4" "$1"; } 2>/dev/null; then
    echo "错误: 写不了 $1 的安装记录" >&2; return 1; fi
  tx_add "$2" "$t" "$5" "$6"
}
stage_file() {  # $1=已生成的源文件 $2=目标路径 $3=1 时旧文件另存 $4=成功后输出的一行
  tx_root "$(dirname "$2")" || return 1
  local t="$TXR/new.${#TX_DST[@]}"
  cp "$1" "$t" 2>/dev/null && cmp -s "$1" "$t" || { echo "错误: 暂存 $2 失败" >&2; return 1; }
  tx_add "$2" "$t" "$3" "$4"
}
tx_undo() {  # 把前 $1 项换回旧的
  local j
  for ((j=$1-1; j>=0; j--)); do
    rm -rf "${TX_DST[$j]}"
    if [ -n "${TX_OLD[$j]}" ] && ! mv "${TX_STG[$j]}.old" "${TX_DST[$j]}" 2>/dev/null; then
      echo "错误: 没能恢复 ${TX_DST[$j]}，旧副本在 ${TX_STG[$j]}.old，请手动移回" >&2; TX_KEEP=1; fi
  done
}
tx_commit() {  # 逐个换上；失败时恢复已换的，返回 1
  local i n=${#TX_DST[@]}
  TX_LIVE=1
  for ((i=0; i<n; i++)); do
    if [ -e "${TX_DST[$i]}" ] || [ -L "${TX_DST[$i]}" ]; then
      if mv "${TX_DST[$i]}" "${TX_STG[$i]}.old" 2>/dev/null; then TX_OLD[$i]=1
      else echo "错误: 移不走旧的 ${TX_DST[$i]}" >&2; tx_undo "$i"; TX_LIVE=0; return 1; fi
    fi
    if ! mv "${TX_STG[$i]}" "${TX_DST[$i]}" 2>/dev/null; then
      echo "错误: 换不上新的 ${TX_DST[$i]}" >&2
      [ -n "${TX_OLD[$i]}" ] && { mv "${TX_STG[$i]}.old" "${TX_DST[$i]}" 2>/dev/null \
        || { echo "错误: 旧副本在 ${TX_STG[$i]}.old，请手动移回 ${TX_DST[$i]}" >&2; TX_KEEP=1; }; }
      tx_undo "$i"; TX_LIVE=0; return 1
    fi
  done
  TX_LIVE=0
  for ((i=0; i<n; i++)); do
    echo "${TX_MSG[$i]}"
    [ -n "${TX_OLD[$i]}" ] || continue
    if [ "${TX_BAK[$i]}" = 1 ]; then backup_move "${TX_STG[$i]}.old" "${TX_DST[$i]}" || TX_KEEP=1
    else rm -rf "${TX_STG[$i]}.old"; fi
  done
  return 0
}
tx_run() {  # 换上暂存的全套；失败退出码 6
  [ ${#TX_DST[@]} -gt 0 ] || return 0
  tx_commit || { echo "失败：已恢复原有副本，没有装上新版本。" >&2; exit 6; }
}
src_complete() {  # 安装包里每个技能都在
  local s miss=""
  for s in "${SKILLS[@]}"; do [ -f "$ROOT/skills/$s/SKILL.md" ] || miss="$miss skills/$s"; done
  [ -z "$miss" ] && return 0
  echo "错误: 安装包不完整（来源 ${ROOT}），缺:${miss}；没有改动任何已装副本" >&2; exit 5
}

# 去掉文本首尾空白行与行尾空白（用于识别 Antigravity update_skill 裁剪 SKILL.md 首尾空白的场景）
trim_ws() {
  awk '{lines[NR]=$0} END{
    a=1; while(a<=NR && lines[a]~/^[[:space:]]*$/) a++
    b=NR; while(b>=a && lines[b]~/^[[:space:]]*$/) b--
    for(i=a;i<=b;i++){ sub(/[[:space:]]+$/,"",lines[i]); if(i==a) sub(/^[[:space:]]+/,"",lines[i]); print lines[i] }
  }' "$1"
}
# 对比无安装记录副本 $1（技能 $2）与当前新版本：返回 0 完全一致、2 仅 SKILL.md 首尾空白不同、1 有实际差异（输出相对路径）
unmanaged_diff() {
  sum_tmp; local want="$SUM_TMP/uwant" cur="$SUM_TMP/ucur" ch
  src_sums "$2" >"$want"; sums "$1" >"$cur"
  cmp -s "$want" "$cur" && return 0
  LC_ALL=C sort "$want" >"$want.s"; LC_ALL=C sort "$cur" >"$cur.s"
  ch=$(comm -3 "$want.s" "$cur.s" | sed 's/^[[:space:]]*//' | cut -d' ' -f3- | LC_ALL=C sort -u)
  if [ "$ch" = "./SKILL.md" ] && [ -f "$1/SKILL.md" ] && [ -f "$ROOT/skills/$2/SKILL.md" ]; then
    trim_ws "$1/SKILL.md" >"$SUM_TMP/t1"; trim_ws "$ROOT/skills/$2/SKILL.md" >"$SUM_TMP/t2"
    cmp -s "$SUM_TMP/t1" "$SUM_TMP/t2" && return 2
  fi
  printf '%s\n' "$ch"
  return 1
}
is_agy_dir() { [ "$1" = gemini-skills ] || [ "$1" = gemini-config ]; }
dir_readers_json() {
  local h out=()
  if dir_idx "$1" >/dev/null 2>&1; then
    for h in "${H_ID[@]}"; do reads "$h" "$1" && out+=("$h"); done
  fi
  if [ ${#out[@]} -gt 0 ]; then json_hosts "${out[@]}"; else printf '[]'; fi
}
normalize_marker_hosts() {  # $1=dir key $2=marker file：若原记录里没有当前仍登记的宿主（如旧 gemini），回落到目录读取者
  local h l valid=0
  l=$(marker_host_list "$2")
  for h in $l; do host_idx "$h" >/dev/null 2>&1 && valid=1; done
  if [ $valid -eq 1 ]; then marker_hosts "$2"; else dir_readers_json "$1"; fi
}
# 扫描已装副本（按安装记录，不按当前技能清单）：输出 “key|路径|状态|版本”，状态是
#   managed 本脚本装的；orphan 本脚本装的，但当前版本已没有这个技能或已不支持这个目录；unmanaged 没有安装记录的同名技能
scan_installed() {
  local k b d s i
  for k in "${D_KEY[@]}" ${L_KEY[@]+"${L_KEY[@]}"}; do
    if i=$(dir_idx "$k"); then b=$(dir_path "$k") || continue
    else b=$(legacy_path "$k") || continue; fi
    [ -d "$b" ] || continue
    for d in "$b"/*; do
      [ -d "$d" ] || continue; s=$(basename "$d")
      if [ -f "$d/.hq-install.json" ]; then
        if dir_idx "$k" >/dev/null && in_list "$s" "${SKILLS[@]}"; then echo "$k|$d|managed|$(marker_version "$d/.hq-install.json")"
        else echo "$k|$d|orphan|$(marker_version "$d/.hq-install.json")"; fi
      elif in_list "$s" "${SKILLS[@]}" && [ -f "$d/SKILL.md" ]; then echo "$k|$d|unmanaged|"; fi
    done
  done
}
orphan_why() { if dir_idx "$1" >/dev/null; then echo "当前版本已没有这个技能"; else echo "${1} 目录已不再支持"; fi; }
# --host 过滤（--update、--uninstall）：安装记录里的宿主；记录里没有有效宿主时按目录的读取者
marker_host_list() { marker_hosts "$1" | tr -d '[]"' | tr ',' ' '; }
host_match() {  # $1=key $2=副本：至少一个所选宿主用它
  local h l valid=0; l=$(marker_host_list "$2/.hq-install.json")
  for h in $l; do host_idx "$h" >/dev/null 2>&1 && valid=1; done
  if [ $valid -eq 1 ]; then for h in $l; do in_list "$h" "${HOSTS[@]}" && return 0; done; return 1; fi
  dir_idx "$1" >/dev/null || return 1
  for h in "${HOSTS[@]}"; do reads "$h" "$1" && return 0; done; return 1
}
host_others() {  # $1=key $2=副本：用它但没被选中的宿主
  local h l out="" valid=0; l=$(marker_host_list "$2/.hq-install.json")
  for h in $l; do host_idx "$h" >/dev/null 2>&1 && valid=1; done
  if [ $valid -eq 0 ] && dir_idx "$1" >/dev/null; then l=""; for h in "${H_ID[@]}"; do reads "$h" "$1" && l="$l $h"; done; fi
  for h in $l; do in_list "$h" "${HOSTS[@]}" || out="$out${out:+,}$h"; done
  echo "$out"
}

# 重复安装检查：同一类目录个人和项目各有一份、Antigravity 多目录并存、或装了 Claude Code 插件又有副本时提醒（见 README.zh-CN.md“避免重复安装”）
dup_notes() {
  local dp=${pdir:-$PWD} i u p uv pv any=0 plug
  for i in "${!D_KEY[@]}"; do
    u=""; p=""
    [ "${D_USER[$i]}" != - ] && u="$(expand "${D_USER[$i]}")/hq"
    [ "${D_PROJ[$i]}" != - ] && p="$dp/${D_PROJ[$i]}/hq"
    [ -n "$u" ] && [ -f "$u/SKILL.md" ] && any=1
    [ -n "$p" ] && [ -f "$p/SKILL.md" ] && any=1
    [ -n "$u" ] && [ -n "$p" ] && [ -f "$u/SKILL.md" ] && [ -f "$p/SKILL.md" ] || continue
    [ "$(cd "$u" && pwd -P)" = "$(cd "$p" && pwd -P)" ] && continue
    uv=$(marker_version "$u/.hq-install.json"); pv=$(marker_version "$p/.hq-install.json")
    echo "注意: 个人目录和项目里都装了 hq：${u}（v${uv:-未知}）、${p}（v${pv:-未知}）。"
    echo "      Claude Code 同名技能个人优先，项目副本在本机不生效（云端会话用项目副本）；辅助脚本也会先用 ~/.hq/skill-path 指向的个人副本。只留一份最省事。"
    [ "$uv" != "$pv" ] && echo "      两份版本不同，本机实际跑的是个人副本 v${uv:-未知}。"
  done
  # Antigravity 多目录并存检查：
  # - 本机形态 B 实际读取 ~/.gemini/config/skills、~/.agents/skills、项目 .agents/skills（不读项目 .claude/skills）
  # - 云端形态 A 挂载 ~/.gemini/skills，其 lookup_skill 会盖过项目副本（含 .agents/skills 与 .claude/skills）
  local ag_cands=("$HOME/.gemini/skills/hq" "$HOME/.gemini/config/skills/hq" "$HOME/.agents/skills/hq" "$dp/.agents/skills/hq")
  local has_gem_skills=0
  [ -f "$HOME/.gemini/skills/hq/SKILL.md" ] && { has_gem_skills=1; ag_cands+=("$dp/.claude/skills/hq"); }
  local AG_P=() AG_V=() AG_R=() cand rp ver
  for cand in "${ag_cands[@]}"; do
    if [ -f "$cand/SKILL.md" ]; then
      rp=$(cd "$cand" && pwd -P)
      if ! in_list "$rp" ${AG_R[@]+"${AG_R[@]}"}; then
        ver=$(marker_version "$cand/.hq-install.json")
        AG_P+=("$cand"); AG_V+=("${ver:-无安装记录}"); AG_R+=("$rp")
      fi
    fi
  done
  if [ ${#AG_P[@]} -ge 2 ]; then
    local desc="" diff_v=0 first_v="" k
    for k in "${!AG_P[@]}"; do
      local tag="${AG_V[$k]}"; [ "$tag" != "无安装记录" ] && tag="v${tag}"
      desc="${desc}${desc:+、}${AG_P[$k]}（${tag}）"
      if [ -z "$first_v" ]; then first_v="${AG_V[$k]}"
      elif [ "${AG_V[$k]}" != "$first_v" ]; then diff_v=1; fi
      [ "${AG_V[$k]}" = "无安装记录" ] && diff_v=1
    done
    echo "注意: Antigravity 多目录并存 hq：${desc}。"
    if [ $has_gem_skills -eq 1 ]; then
      echo "      加载优先级（云端形态 A）：账号级 ~/.gemini/skills 会被 lookup_skill 优先加载，盖过项目副本（.agents/skills、.claude/skills）与 ~/.agents/skills。"
    else
      echo "      加载优先级（本机形态 B）：工作区 .agents/skills > 全局 ~/.gemini/config/skills > ~/.agents/skills；建议用户级只保留 ~/.agents/skills 一份，避免重复加载或版本漂移。"
    fi
    [ $diff_v -eq 1 ] && echo "      各副本版本不一致（或含无安装记录副本），Antigravity 可能仍在加载旧版；建议只留一份，或用 install.sh --update --host antigravity --force（形态 A 另经 /hq --update 调用 update_skill）同步到同一版本。"
  fi
  plug=$(find "$HOME/.claude/plugins/cache" -path '*hq-orchestrator*' -path '*/skills/hq/SKILL.md' 2>/dev/null | head -1)
  if [ -n "$plug" ]; then
    echo "注意: 还装了 Claude Code 插件（$(dirname "$plug")）。插件不归本脚本管，要在 Claude Code 里运行 /plugin marketplace update hq-orchestrator-marketplace，再在 /plugin 里更新。"
    [ $any -eq 1 ] && echo "      插件和副本并存时会同时出现 /hq 和 /hq-orchestrator:hq，两份技能描述都占上下文。只留一种最省事。"
  fi
  return 0
}

agent_dir() {  # $1=agent-dirs.tsv 的行号：本范围的模板目录
  local ov; eval "ov=\${${A_ENV[$1]}:-}"
  if [ -n "$ov" ]; then echo "$ov"; elif [ "$scope" = user ]; then expand "${A_USER[$1]}"; else echo "$pdir/${A_PROJ[$1]}"; fi
}
rules_path() {
  if [ -n "${CODEX_RULES_DIR:-}" ]; then echo "$CODEX_RULES_DIR/hq.rules"
  elif [ "$scope" = user ]; then echo "$HOME/.codex/rules/hq.rules"; else echo "$pdir/.codex/rules/hq.rules"; fi
}
installed_map() {  # $1=格式 $2=模板目录：已装模板里填过的模型（codex 连同思考深度），写成 --model-map
  local n f m e map=""
  for n in 0 1 2 3 4; do
    if [ "$1" = codex ]; then f="$2/hq-t$n.toml"; [ -f "$f" ] || continue
      m=$(sed -n 's/^model = "\(.*\)"$/\1/p' "$f" | head -1); e=$(sed -n 's/^model_reasoning_effort = "\(.*\)"$/\1/p' "$f" | head -1)
    else f="$2/hq-t$n.md"; [ -f "$f" ] || continue
      m=$(awk 'NR==1{next} /^---$/{exit} /^model: /{sub(/^model: /,""); print; exit}' "$f"); e=""; fi
    case "$m" in ''|'<'*'>') continue;; esac
    map="$map${map:+,}T$n=$m${e:+#$e}"
  done
  echo "$map"
}

# ---------- --list ----------
if [ "$action" = list ]; then
  echo "本脚本版本 v${HQ_VERSION}（来源 ${ROOT}）"
  echo "检测到的工具（${scope} 范围）："
  det=" $(detect) "
  for i in "${!H_ID[@]}"; do
    case "$det" in *" ${H_ID[$i]} "*) m="✓";; *) m="·";; esac
    echo "  $m ${H_ID[$i]} (${H_LEVEL[$i]})"
  done
  echo "已装副本："
  found=$(scan_installed)
  if [ -z "$found" ]; then echo "  （无）"; else
    echo "$found" | while IFS='|' read -r k p st v; do
      case "$st" in
        managed) echo "  $p  v$v";;
        orphan) echo "  $p  v$v  （孤儿：$(orphan_why "$k")；--update 会移到备份目录，--uninstall 会删除）";;
        *) if is_agy_dir "$k"; then echo "  $p  （无安装记录：可能由 Antigravity Customizations / update_skill 同步或手动复制；可用 --update --host antigravity --force 核对差异并备份接管）"
           else echo "  $p  （无安装记录：旧版本或手动复制）"; fi;;
      esac
    done
  fi
  if [ "$host" = auto ] && [ "$det" = "  " ]; then echo "安装计划：未检测到工具，请用 --host 指定"; dup_notes; exit 0; fi
  resolve_hosts "$host"; plan_dirs
  echo "安装计划（--host $host --layout ${layout}）："
  for k in "${KEYS[@]}"; do echo "  $(dir_path "$k")/{$(IFS=,; echo "${SKILLS[*]}")}  <- $(readers_of "$k")"; done
  dup_notes
  exit 0
fi

# ---------- --update / --uninstall ----------
if [ "$action" = update ] || [ "$action" = uninstall ]; then
  [ -z "$mmap" ] || die2 "--model-map 只用于安装；--update --with-agents 沿用已装模板里的模型，换模型用 --host <宿主> --with-agents --model-map … --force"
  filter=0; if [ -n "$host" ]; then resolve_hosts "$host"; filter=1; fi
  all_rows=$(scan_installed)
  legacy=""; unm_agy=""
  while IFS='|' read -r k p st v; do
    [ "$st" = unmanaged ] || continue
    if [ "$action" = update ] && is_agy_dir "$k" && { [ $filter -eq 0 ] || host_match "$k" "$p"; }; then
      unm_agy="$unm_agy$k|$p|$st|$v
"
    else
      legacy="$legacy$k|$p|$st|$v
"
    fi
  done <<EOF
$all_rows
EOF
  if [ -n "$legacy" ]; then
    echo "提示: 以下副本没有安装记录（v0.3 及更早或手动复制），不会被处理；需要时用 --host <宿主> --force 重装或手动删除："
    printf '%s' "$legacy" | while IFS='|' read -r k p st v; do [ -n "$p" ] && echo "  $p"; done
  fi
  found=""
  while IFS='|' read -r k p st v; do
    case "$st" in managed|orphan) ;; *) continue;; esac
    [ $filter -eq 1 ] && ! host_match "$k" "$p" && continue
    found="$found$k|$p|$st|$v
"
  done <<EOF
$all_rows
EOF
  if [ "$action" = uninstall ]; then
    [ -n "$found" ] || { echo "没有找到本脚本安装的副本（${scope} 范围${host:+、--host $host}）。" >&2; exit 4; }
  else
    [ -n "$found" ] || [ -n "$unm_agy" ] || { echo "没有找到本脚本安装的副本（${scope} 范围${host:+、--host $host}）。" >&2; exit 4; }
  fi

  if [ "$action" = uninstall ]; then
    fail=0
    while IFS='|' read -r k p st v; do
      [ -n "$p" ] || continue
      if [ $filter -eq 1 ]; then o=$(host_others "$k" "$p")
        [ -n "$o" ] && { echo "保留 ${p}：还供 $o 读取（要一起删，--host 里加上它们）"; continue; }; fi
      run rm -rf "$p"
      if [ $dry -eq 0 ] && [ -e "$p" ]; then echo "错误: 删不掉 $p" >&2; fail=1; continue; fi
      echo "删除 $p"
      if [ "$scope" = user ] && [ $dry -eq 0 ] && [ "$(cat "$HOME/.hq/skill-path" 2>/dev/null)" = "$p" ]; then rm -f "$HOME/.hq/skill-path"; fi
    done <<EOF
$found
EOF
    echo "完成。Codex 放行规则（如装过）不会自动删除：~/.codex/rules/hq.rules 或项目里的 .codex/rules/hq.rules。子代理模板（如装过）不会自动删除：~/.codex/agents/hq-t*.toml、~/.config/opencode/agents/hq-t*.md，或项目里的 .codex/agents/、.opencode/agents/。"
    [ $fail -eq 0 ] || { echo "有副本没删掉（见上），退出码 6" >&2; exit 6; }
    exit 0
  fi

  # ---- --update：先核对（降级、本地改动），有问题就什么都不改 ----
  src_complete; sum_tmp
  problems=0; nobase=""; chg=""   # chg/nobase：更新时要另存旧副本的（有本地改动或会降级 / 判断不了）
  while IFS='|' read -r k p st v; do
    [ -n "$p" ] || continue
    s=$(basename "$p")
    if is_ver "$v" && ver_gt "$v" "$HQ_VERSION"; then
      echo "不降级：$p 已是 v${v}，比本脚本 v${HQ_VERSION} 新"; problems=1; chg="$chg$p
"; fi
    [ "$st" = managed ] || continue
    ch=$(local_changes "$p" "$s" "$v"); rc=$?
    if [ $rc -eq 1 ]; then
      echo "本地改动：${p}（v${v:-未知} 装进去之后改过下面这些文件）"
      ( IFS='
'; show_changes "$p" "$s" $ch )
      problems=1; chg="$chg$p
"
    elif [ $rc -eq 2 ]; then nobase="$nobase$p
"; fi
  done <<EOF
$found
EOF
  if [ -n "$unm_agy" ]; then
    while IFS='|' read -r k p st v; do
      [ -n "$p" ] || continue
      s=$(basename "$p")
      ch=$(unmanaged_diff "$p" "$s"); rc=$?
      if [ $rc -eq 0 ]; then
        echo "无安装记录（Antigravity）：${p}（内容与 v${HQ_VERSION} 一致，仅缺 .hq-install.json，可能由 update_skill 同步）"
      elif [ $rc -eq 2 ]; then
        echo "无安装记录（Antigravity）：${p}（仅 SKILL.md 首尾空白与 v${HQ_VERSION} 不同，典型 update_skill 行为，其余文件一致）"
      else
        echo "无安装记录（Antigravity）：${p}（可能由 Antigravity Customizations / update_skill 同步或手动复制，与 v${HQ_VERSION} 差异如下）"
        ( IFS='
'; show_changes "$p" "$s" $ch )
      fi
      problems=1
    done <<EOF
$unm_agy
EOF
  fi
  if [ $problems -eq 1 ] && [ $force -eq 0 ]; then
    echo "没有改动任何文件。默认不覆盖本地改动、无安装记录副本或降级；看过上面的差异，确定要更新/接管就加 --force（旧副本另存到 ${CACHE}/backup/ 下）。" >&2
    exit 3
  fi

  # ---- 暂存全套 ----
  first=""; added=(); orphans=""; skipped=""
  while IFS='|' read -r k p st v; do
    [ -n "$p" ] || continue
    s=$(basename "$p")
    if [ "$st" = orphan ]; then orphans="$orphans$k|$p|$v
"; continue; fi
    hj=$(normalize_marker_hosts "$k" "$p/.hq-install.json")
    [ "$s" = hq ] && { [ -z "$first" ] && first=$p; added+=("$k|$(dirname "$p")|$hj"); }
    sum_tmp; sums "$p" >"$SUM_TMP/now"; src_sums "$s" >"$SUM_TMP/want"
    if [ "$v" = "$HQ_VERSION" ] && cmp -s "$SUM_TMP/now" "$SUM_TMP/want"; then
      [ $dry -eq 0 ] && [ ! -f "$p/.hq-install.sum" ] && cp "$SUM_TMP/want" "$p/.hq-install.sum" 2>/dev/null
      skipped="$skipped  $p
"; continue
    fi
    bak=0
    case "
$chg$nobase" in *"
$p
"*) bak=1;; esac
    msg="更新 $p  v$v -> v$HQ_VERSION"
    if [ $dry -eq 1 ]; then echo "[dry-run] $msg"; continue; fi
    stage_skill "$s" "$p" "$k" "$hj" "$bak" "$msg" || { echo "失败：没有改动任何已装副本。" >&2; exit 6; }
  done <<EOF
$found
EOF
  # --force 接管 Antigravity 目录里无安装记录的既有副本（旧副本先另存到 ${BK}）
  while IFS='|' read -r k p st v; do
    [ -n "$p" ] || continue
    s=$(basename "$p")
    hj=$(dir_readers_json "$k")
    [ "$s" = hq ] && { [ -z "$first" ] && first=$p; added+=("$k|$(dirname "$p")|$hj"); }
    msg="接管并更新 ${p}（无安装记录 -> v${HQ_VERSION}）"
    if [ $dry -eq 1 ]; then echo "[dry-run] $msg"; continue; fi
    stage_skill "$s" "$p" "$k" "$hj" 1 "$msg" || { echo "失败：没有改动任何已装副本。" >&2; exit 6; }
  done <<EOF
$unm_agy
EOF
  # 新版本新增的技能（如 v0.6.0 的 hq-plan）：装进每个装了 hq 的目录，沿用 hq 的宿主记录
  for e in ${added[@]+"${added[@]}"}; do
    IFS='|' read -r k b hj <<<"$e"
    for s in "${SKILLS[@]}"; do
      [ -e "$b/$s" ] && continue
      msg="新增 ${b}/${s}（v${HQ_VERSION} 新增的技能）"
      if [ $dry -eq 1 ]; then echo "[dry-run] $msg"; continue; fi
      stage_skill "$s" "$b/$s" "$k" "$hj" 0 "$msg" || { echo "失败：没有改动任何已装副本。" >&2; exit 6; }
    done
  done

  # 已装的子代理模板和 Codex 放行规则：与本版本生成的比较（模板保留文件里填的模型和思考深度）。
  # 不同时：带 --with-agents / --with-codex-rules 就一起刷新（旧文件另存），否则列出差异和刷新命令
  notes=""; ag_found=0
  for i in ${A_FMT[@]+"${!A_FMT[@]}"}; do
    f=${A_FMT[$i]}; ext=${A_EXT[$i]}; adir=$(agent_dir "$i")
    ls "$adir"/hq-t[0-4]."$ext" >/dev/null 2>&1 || continue
    ag_found=1; refresh=0
    if [ $agents -eq 1 ] || { [ $codex_agents -eq 1 ] && [ "$f" = codex ]; }; then refresh=1; fi
    map=$(installed_map "$f" "$adir"); out="$SUM_TMP/ag-$f"; rm -rf "$out"
    if ! bash "$ROOT/adapters/render.sh" --format "$f" --out "$out" ${map:+--model-map "$map"} >/dev/null 2>"$SUM_TMP/render.err"; then
      notes="${notes}注意: 无法按 $adir 里已填的模型（${map}）重新生成 $f 子代理模板：$(head -1 "$SUM_TMP/render.err")；请手动核对
"; continue; fi
    diffs=""; dtext=""
    for g in "$adir"/hq-t[0-4]."$ext"; do
      [ -f "$out/$(basename "$g")" ] || continue
      cmp -s "$g" "$out/$(basename "$g")" && continue
      diffs="$diffs $(basename "$g")"
      if [ $refresh -eq 1 ]; then
        if [ $dry -eq 1 ]; then echo "[dry-run] 刷新子代理模板 $g"
        else stage_file "$out/$(basename "$g")" "$g" 1 "刷新子代理模板 ${g}（模型和思考深度沿用原文件）" \
          || { echo "失败：没有改动任何已装副本。" >&2; exit 6; }; fi
      else
        dtext="${dtext}  --- ${g}（已装）  +++ v${HQ_VERSION} 生成：
$(diff -u "$g" "$out/$(basename "$g")" | sed -n '3,30p' | sed 's/^/    /')
"
      fi
    done
    if [ -n "$diffs" ] && [ $refresh -eq 0 ]; then
      notes="${notes}注意: $adir 里的 $f 子代理模板与 v${HQ_VERSION} 不同（${diffs# }）。刷新（保留已填的模型和思考深度，旧文件另存）：install.sh --update --with-agents$( [ "$scope" = project ] && echo " --scope project --project-dir $pdir")
$dtext"
    fi
  done
  rp=$(rules_path)
  if [ -f "$rp" ]; then
    rl=$(sed -n 's/^prefix_rule(pattern=\["bash", \[\(.*\)\]\], decision=.*/\1/p' "$rp" | head -1)
    RWP=(); rs=${rl#\"}; rs=${rs%\"}
    while [ -n "$rs" ]; do case "$rs" in *'", "'*) RWP+=("${rs%%\", \"*}"); rs=${rs#*\", \"};; *) RWP+=("$rs"); rs="";; esac; done
    if [ ${#RWP[@]} -eq 0 ] || ! bash "$ROOT/skills/hq/scripts/cli-worker.sh" codex-rules "${RWP[@]}" >"$SUM_TMP/hq.rules" 2>/dev/null; then
      notes="${notes}注意: 读不懂 $rp 里放行的路径，没有核对 Codex 放行规则；需要时用 --host codex --with-codex-rules --force 重装
"
    elif ! cmp -s "$rp" "$SUM_TMP/hq.rules"; then
      if [ $codex_rules -eq 1 ]; then
        if [ $dry -eq 1 ]; then echo "[dry-run] 刷新 Codex 放行规则 $rp"
        else stage_file "$SUM_TMP/hq.rules" "$rp" 1 "刷新 Codex 放行规则 ${rp}（放行的路径沿用原文件；重开 Codex 会话生效）" \
          || { echo "失败：没有改动任何已装副本。" >&2; exit 6; }; fi
      else
        notes="${notes}注意: Codex 放行规则 $rp 与 v${HQ_VERSION} 生成的不同。刷新（放行的路径沿用原文件，旧文件另存）：install.sh --update --with-codex-rules$( [ "$scope" = project ] && echo " --scope project --project-dir $pdir")
$(diff -u "$rp" "$SUM_TMP/hq.rules" | sed -n '3,20p' | sed 's/^/    /')
"
      fi
    fi
  elif [ $codex_rules -eq 1 ]; then notes="${notes}注意: 没有已装的 Codex 放行规则（${rp}），--with-codex-rules 不起作用；要新装用 --host codex --with-codex-rules
"; fi
  if { [ $agents -eq 1 ] || [ $codex_agents -eq 1 ]; } && [ $ag_found -eq 0 ]; then
    notes="${notes}注意: 没有已装的子代理模板，--with-agents 不起作用；要新装用 --host <宿主> --with-agents
"; fi

  # ---- 切换：全套暂存成功才换上；失败恢复原有副本 ----
  [ -n "$nobase" ] && [ $dry -eq 0 ] && echo "提示: 下面的副本没有文件清单（v0.24.6 及更早装的），也找不到同版本的原件，判断不了有没有本地改动；更新后旧副本另存到 ${BK}：" && printf '%s' "$nobase" | sed 's/^/  /'
  tx_run
  [ -n "$skipped" ] && echo "已是最新：$(printf '%s' "$skipped" | grep -c .) 个副本已是 v${HQ_VERSION}、内容一致，没有改动"
  # 孤儿副本：移到备份目录（不直接删），宿主就不会再加载旧技能
  while IFS='|' read -r k p v; do
    [ -n "$p" ] || continue
    if [ $dry -eq 1 ]; then echo "[dry-run] 移走孤儿副本 $p"; continue; fi
    echo "移走孤儿副本 ${p}（v${v:-未知} 装的，$(orphan_why "$k")）"
    backup_move "$p" "$p" || TX_KEEP=1
    [ "$scope" = user ] && [ "$(cat "$HOME/.hq/skill-path" 2>/dev/null)" = "$p" ] && [ -z "$first" ] && rm -f "$HOME/.hq/skill-path"
  done <<EOF
$orphans
EOF
  [ -n "$first" ] && write_skill_path "$first"
  [ -n "$notes" ] && printf '%s' "$notes"
  dup_notes
  [ $TX_KEEP -eq 0 ] || { echo "有旧副本没能另存或移走（见上），退出码 6" >&2; exit 6; }
  echo "完成（v${HQ_VERSION}）。重开会话后生效（Claude Code 也可运行 /reload-skills）；项目里的副本记得提交，云端会话才用得上。"
  exit 0
fi

# ---------- 安装 ----------
resolve_hosts "$host"
plan_dirs

# 子代理档位模板（--with-agents / --with-codex-agents）：目录见 adapters/agent-dirs.tsv；
# 不带 --model-map 时复制仓库里预生成的 adapters/<格式>/agents/，带时用 adapters/render.sh 现场生成。
FMTS=()
for i in ${A_FMT[@]+"${!A_FMT[@]}"}; do
  f=${A_FMT[$i]}
  if { [ $agents -eq 1 ] && in_list "$f" "${HOSTS[@]}"; } || { [ $codex_agents -eq 1 ] && [ "$f" = codex ]; }; then FMTS+=("$i"); fi
done
if [ $codex_agents -eq 1 ] && [ ${#FMTS[@]} -eq 0 ]; then FMTS=(-1); fi   # 登记表缺失时按旧路径处理
[ -n "$mmap" ] && [ ${#FMTS[@]} -ne 1 ] && die2 "--model-map 需要且只能对应一个宿主的模板（当前 ${#FMTS[@]} 个）；分多次安装"
[ -n "$mmap" ] && [ "${FMTS[0]}" = -1 ] && die2 "缺少 adapters/agent-dirs.tsv，无法使用 --model-map"
if [ "$mmap" = auto ]; then
  [ "${A_FMT[${FMTS[0]}]}" = codex ] || die2 "--model-map auto 目前只支持 codex 模板"
  mmap=$(python3 -I "$ROOT/skills/hq/scripts/assist-config.py" suggest --cli codex --model-map) && [ -n "$mmap" ] \
    || { echo "错误: 读不到 codex 的模型目录（codex 没装或未登录），改用 --model-map 'T0=<模型>,…'" >&2; exit 2; }
  echo "按本机 codex 模型目录推荐的映射（模型#思考深度）: ${mmap}（不合适就用 --model-map 手填后加 --force 重装）"
fi
AG_SRC=(); AG_DST=(); AG_NOTE=()
render_tmp=""
for i in ${FMTS[@]+"${FMTS[@]}"}; do
  if [ "$i" = -1 ]; then f=codex; ext=toml; ud='~/.codex/agents'; pd=.codex/agents; adir=${CODEX_AGENTS_DIR:-}
    [ -n "$adir" ] || { if [ "$scope" = user ]; then adir=$(expand "$ud"); else adir="$pdir/$pd"; fi; }
  else f=${A_FMT[$i]}; ext=${A_EXT[$i]}; adir=$(agent_dir "$i"); fi
  sdir="$ROOT/adapters/$f/agents"
  if [ -n "$mmap" ]; then
    render_tmp=$(mktemp -d)
    bash "$ROOT/adapters/render.sh" --format "$f" --out "$render_tmp" --model-map "$mmap" || exit 2
    sdir=$render_tmp
  fi
  n=0
  for src in "$sdir"/hq-t*."$ext"; do
    [ -e "$src" ] || continue
    AG_SRC+=("$src"); AG_DST+=("$adir/$(basename "$src")"); n=$((n+1))
  done
  if [ $n -eq 0 ]; then AG_NOTE+=("提示: 未找到 adapters/$f/agents/hq-t*.$ext 模板，跳过 $f 的子代理模板")
  elif [ -n "$mmap" ]; then AG_NOTE+=("$f 子代理模板已按 --model-map 填入模型；没填的档位见文件内注释")
  elif [ "$f" = codex ]; then AG_NOTE+=("codex 子代理模板里的 model 是占位符，必须按 adapters/codex/README.md 替换（或重装时加 --model-map）")
  else AG_NOTE+=("$f 子代理模板未设置 model（继承父会话模型，档位不生效）；按 adapters/$f/README.md 用 --model-map 重装"); fi
done
if [ $agents -eq 1 ] && [ ${#FMTS[@]} -eq 0 ]; then AG_NOTE+=("提示: 所选宿主（${HOSTS[*]}）没有子代理模板，--with-agents 不起作用"); fi

# Codex 放行规则（--with-codex-rules）：放行所有装了 hq 的目录里的 cli-worker.sh
RULES_DST=""
[ $codex_rules -eq 1 ] && RULES_DST=$(rules_path)

echo "宿主: ${HOSTS[*]}  范围: $scope  布局: $layout"
# 先检查所有目标（技能和 agent 模板），避免装一半
for k in "${KEYS[@]}"; do base=$(dir_path "$k")
  for s in "${SKILLS[@]}"; do
    if [ -e "$base/$s" ] && [ $force -eq 0 ]; then
      echo "错误: 目标已存在: $base/$s ；如需覆盖请加 --force（或用 --update 更新本脚本装过的副本）" >&2; exit 3
    fi
  done
done
for dst in ${AG_DST[@]+"${AG_DST[@]}"} ${RULES_DST:+"$RULES_DST"}; do
  if [ -e "$dst" ] && [ $force -eq 0 ]; then
    echo "错误: 目标已存在: $dst ；如需覆盖请加 --force" >&2; exit 3
  fi
done
src_complete

# 暂存全套（技能、模板、规则）并核对，全部成功才换上；中途失败恢复原状、退出码 6
first=""
for k in "${KEYS[@]}"; do base=$(dir_path "$k"); rd=$(readers_of "$k")
  for s in "${SKILLS[@]}"; do
    msg="安装 $s -> $base/${s}（供 $rd 读取）"
    if [ $dry -eq 1 ]; then echo "[dry-run] $msg"; continue; fi
    bak=0; [ -e "$base/$s" ] && [ $force -eq 1 ] && bak=1
    stage_skill "$s" "$base/$s" "$k" "$(json_hosts $rd)" "$bak" "$msg" || { echo "失败：没有改动任何已装副本。" >&2; exit 6; }
  done
  [ -z "$first" ] && first="$base/hq"
done
for i in ${AG_SRC[@]+"${!AG_SRC[@]}"}; do
  if [ $dry -eq 1 ]; then echo "[dry-run] 安装子代理模板 -> ${AG_DST[$i]}"; continue; fi
  stage_file "${AG_SRC[$i]}" "${AG_DST[$i]}" 0 "安装子代理模板 -> ${AG_DST[$i]}" || { echo "失败：没有改动任何已装副本。" >&2; exit 6; }
done
if [ -n "$RULES_DST" ]; then
  RW=(); for k in "${KEYS[@]}"; do RW+=("$(dir_path "$k")/hq/scripts/cli-worker.sh"); done
  if [ $dry -eq 1 ]; then echo "[dry-run] 生成 Codex 放行规则 -> ${RULES_DST}（放行 ${RW[*]}）"
  else
    sum_tmp
    bash "$ROOT/skills/hq/scripts/cli-worker.sh" codex-rules "${RW[@]}" >"$SUM_TMP/hq.rules" && [ -s "$SUM_TMP/hq.rules" ] \
      && stage_file "$SUM_TMP/hq.rules" "$RULES_DST" 0 "安装 Codex 放行规则 -> ${RULES_DST}（重开 Codex 会话生效；删除该文件即撤销）" \
      || { echo "错误: 生成不了 ${RULES_DST}；没有改动任何已装副本" >&2; exit 6; }
  fi
fi
tx_run
write_skill_path "$first"

# 同一工具从多个目录读到同名技能时提醒
for h in "${HOSTS[@]}"; do n=0
  for k in "${KEYS[@]}"; do reads "$h" "$k" && n=$((n+1)); done
  [ $n -gt 1 ] && echo "注意: $h 会从 $n 个目录读到同名技能 hq（多个工具共用时无法避免），按该工具的规则只加载其中一份。"
done
for m in ${AG_NOTE[@]+"${AG_NOTE[@]}"}; do echo "$m"; done
[ -n "$RULES_DST" ] && [ $dry -eq 0 ] && [ "$scope" = project ] && [ -z "${CODEX_RULES_DIR:-}" ] && echo "注意: 项目级规则只在 Codex 信任该项目时加载（codex 里信任项目，或 codex exec --trust）"
[ $TX_KEEP -eq 0 ] || { echo "有旧副本没能清理（见上），退出码 6" >&2; exit 6; }

echo "完成（v${HQ_VERSION}）。下一步:"
for h in "${HOSTS[@]}"; do i=$(host_idx "$h"); echo "  ${H_NOTE[$i]}"; done
exit 0
