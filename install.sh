#!/usr/bin/env bash
# hq-orchestrator 安装脚本：只复制文件，不修改任何用户配置（唯一例外：显式 --with-codex-rules 时写一个 Codex 规则文件）。
# 兼容 bash 3.2（macOS 自带），不使用关联数组。
# 一行安装：curl -fsSL https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v<版本>/install.sh | bash -s -- --host auto
set -u
HQ_VERSION=0.23.0
SKILLS=(hq hq-retro hq-plan hq-prd hq-research hq-arch hq-design hq-blueprint hq-launch)  # 安装的技能目录（skills/<名>）；新增技能加在这里
HQ_REPO_URL_DEFAULT=https://github.com/lostoy0/hq-orchestrator.git

usage() {
  cat <<U
hq-orchestrator 安装脚本 v${HQ_VERSION}
把 /hq 和各阶段技能复制到 AI 编程工具会读取的目录。只复制文件，不改任何配置（--with-codex-rules 除外）。

用法
  install.sh --host <宿主> [选项]    安装
  install.sh --list        [选项]    只看检测结果、已装副本和安装计划，不写入
  install.sh --update      [选项]    把本脚本装过的副本更新到当前版本（加 --latest 更新到最新发布版本）
  install.sh --uninstall   [选项]    删除本脚本装过的副本（只删有安装记录的）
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
  --host <宿主>          要装给哪些工具，可逗号分隔多个
                           auto    自动检测本机已装的工具
                           all     全部：claude、codex、dsh、opencode、antigravity、cursor
                           both    旧写法，等同 claude,codex
                         例：--host auto
                             --host claude,codex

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
           ~/.agents/skills 被 codex、dsh、opencode、antigravity 读取（详见 adapters/skill-dirs.tsv）
           dsh 也会读取 ~/.agents/skills，所以装过 codex 的不必再装 dsh

━━ 子代理档位模板（让 T0–T4 用不同模型，codex、opencode 有模板）━━
  --with-agents          同时安装 hq-t0…hq-t4 模板
                         例：--host codex --with-agents
  --model-map <映射>     生成模板时填入模型，只能配合一个宿主；没填的档位保留占位符
                           codex           写模型名，可写 auto，按本机 codex 模型目录推荐
                           opencode        写 provider/model，可带 #思考深度
                         例：--host codex --with-agents --model-map auto
                             --host opencode --with-agents --model-map 'T0=<提供方>/<模型>,T4=<提供方>/<模型>#high'
  --with-codex-agents    旧写法：只装 Codex 模板，不管 --host 是什么
                         例：--host claude --with-codex-agents

━━ Codex 宿主放行规则（Codex 当主宿主、要用 W 通道时需要）━━
  --with-codex-rules     写 hq.rules 到 ~/.codex/rules/（--scope project 时写 <项目>/.codex/rules/，项目需被 Codex 信任）。
                         只放行刚装好的 cli-worker.sh 和 git worktree add/remove/prune、add、commit、merge、
                         cherry-pick、branch -d，这些命令在 Codex 沙箱外运行，其余照旧；删掉该文件即撤销。
                         这是本脚本唯一会写入工具配置目录的选项，不加就不写
                         例：--host codex --with-codex-rules

━━ 版本 ━━
  --latest               先查仓库最新的发布标签（vX.Y.Z），比本脚本新就下载那个版本再执行，否则用本脚本；
                         常配合 --update、--list。需要 git 和网络；不能和 HQ_REF 同时用
                         例：--update --latest
                             --list --latest --scope project --project-dir ~/code/my-app

━━ 预览与覆盖 ━━
  --dry-run              只打印将要做的事，不写入
                         例：--host auto --dry-run
  --force                目标已存在时覆盖（默认不覆盖，退出码 3）
                         例：--host claude --force

━━ 环境变量 ━━
  HQ_REF=<标签或分支>    一行安装时下载哪个版本，默认 v${HQ_VERSION}
                         例：HQ_REF=main bash install.sh --host auto
  HQ_CACHE_DIR=<目录>    下载缓存目录，默认 ~/.hq-orchestrator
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
  0 成功    2 参数非法    3 目标已存在（加 --force 覆盖）    4 没有可操作的对象    5 下载失败
U
}
die2() { echo "错误: $1" >&2; echo "运行 install.sh --help 查看用法和例子" >&2; exit 2; }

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
H_ID=(); H_LEVEL=(); H_PRIM=(); H_READS=(); H_CMD=(); H_DIR=(); H_NOTE=()
while read -r id lv pr rd cmd dd note; do
  case "$id" in ''|\#*) continue;; esac
  H_ID+=("$id"); H_LEVEL+=("$lv"); H_PRIM+=("$pr"); H_READS+=("$rd"); H_CMD+=("$cmd"); H_DIR+=("$dd"); H_NOTE+=("$note")
done <"$ROOT/adapters/hosts.tsv"

expand() { local s=$1; s=${s/@DSH_HOME@/${DSH_HOME:-$HOME/.dsh}}; s=${s/#\~/$HOME}; printf '%s' "$s"; }
host_idx() { local i; for i in "${!H_ID[@]}"; do [ "${H_ID[$i]}" = "$1" ] && { echo "$i"; return 0; }; done; return 1; }
dir_idx()  { local i; for i in "${!D_KEY[@]}"; do [ "${D_KEY[$i]}" = "$1" ] && { echo "$i"; return 0; }; done; return 1; }
dir_path() { local i; i=$(dir_idx "$1") || return 1
  if [ "$scope" = project ]; then printf '%s/%s' "$pdir" "${D_PROJ[$i]}"; else expand "${D_USER[$i]}"; fi; }
reads() { local i; i=$(host_idx "$1"); case ",${H_READS[$i]}," in *",$2,"*) return 0;; esac; return 1; }
in_list() { local x n=$1; shift; for x in "$@"; do [ "$x" = "$n" ] && return 0; done; return 1; }

detect() {  # 本机装了哪些工具：检测命令（HQ_NO_CMD_DETECT=1 时跳过，测试用）或检测目录存在
  local i out=()
  for i in "${!H_ID[@]}"; do
    local c=${H_CMD[$i]} d=${H_DIR[$i]} hit=0
    if [ "${HQ_NO_CMD_DETECT:-0}" != 1 ] && [ "$c" != - ] && command -v "$c" >/dev/null 2>&1; then hit=1; fi
    if [ "$d" != - ]; then
      local dd old_ifs=$IFS; IFS=,
      for dd in $d; do [ -d "$(expand "$dd")" ] && hit=1; done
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
KEYS=()
plan_dirs() {
  local h i k
  if [ "$layout" = per-host ]; then
    for h in "${HOSTS[@]}"; do i=$(host_idx "$h"); k=${H_PRIM[$i]}
      in_list "$k" ${KEYS[@]+"${KEYS[@]}"} || KEYS+=("$k"); done
    return
  fi
  # 贪心最小覆盖：每轮选能覆盖最多未覆盖宿主的目录；打平时优先“某个未覆盖宿主的专属目录”，再按 skill-dirs.tsv 顺序
  local left=("${HOSTS[@]}")
  while [ ${#left[@]} -gt 0 ]; do
    local best="" bn=0 bp=0
    for k in "${D_KEY[@]}"; do
      local n=0 p=0
      for h in "${left[@]}"; do
        reads "$h" "$k" && n=$((n+1))
        i=$(host_idx "$h"); [ "${H_PRIM[$i]}" = "$k" ] && p=1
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
write_marker() {  # $1=技能目录 $2=dir key $3=hosts json
  [ $dry -eq 1 ] && return 0
  printf '{"name":"%s","version":"%s","source":"%s","dir_key":"%s","scope":"%s","hosts":%s,"installed_at":"%s"}\n' \
    "$(basename "$1")" "$HQ_VERSION" "$ROOT" "$2" "$scope" "$3" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$1/.hq-install.json"
}
marker_hosts() { sed -n 's/.*"hosts":\(\[[^]]*\]\).*/\1/p' "$1" 2>/dev/null; }
marker_version() { sed -n 's/.*"version":"\([^"]*\)".*/\1/p' "$1" 2>/dev/null; }
write_skill_path() {  # 个人范围：记下 hq 技能目录，供 SKILL.md 查找脚本
  [ "$scope" = user ] && [ $dry -eq 0 ] || return 0
  mkdir -p "$HOME/.hq" && printf '%s\n' "$1" >"$HOME/.hq/skill-path"
}

# 扫描所有登记目录里的已装副本：输出 “key|路径|状态|版本”
scan_installed() {
  local k b s
  for k in "${D_KEY[@]}"; do b=$(dir_path "$k")
    for s in "${SKILLS[@]}"; do
      if [ -f "$b/$s/.hq-install.json" ]; then echo "$k|$b/$s|managed|$(marker_version "$b/$s/.hq-install.json")"
      elif [ -f "$b/$s/SKILL.md" ]; then echo "$k|$b/$s|unmanaged|"; fi
    done
  done
}

# 重复安装检查：同一类目录个人和项目各有一份、或装了 Claude Code 插件又有副本时提醒（见 README.zh-CN.md“避免重复安装”）
dup_notes() {
  local dp=${pdir:-$PWD} i u p uv pv any=0 plug
  for i in "${!D_KEY[@]}"; do
    u="$(expand "${D_USER[$i]}")/hq"; p="$dp/${D_PROJ[$i]}/hq"
    [ -f "$u/SKILL.md" ] && any=1; [ -f "$p/SKILL.md" ] && any=1
    [ -f "$u/SKILL.md" ] && [ -f "$p/SKILL.md" ] || continue
    [ "$(cd "$u" && pwd -P)" = "$(cd "$p" && pwd -P)" ] && continue
    uv=$(marker_version "$u/.hq-install.json"); pv=$(marker_version "$p/.hq-install.json")
    echo "注意: 个人目录和项目里都装了 hq：${u}（v${uv:-未知}）、${p}（v${pv:-未知}）。"
    echo "      Claude Code 同名技能个人优先，项目副本在本机不生效（云端会话用项目副本）；辅助脚本也会先用 ~/.hq/skill-path 指向的个人副本。只留一份最省事。"
    [ "$uv" != "$pv" ] && echo "      两份版本不同，本机实际跑的是个人副本 v${uv:-未知}。"
  done
  plug=$(find "$HOME/.claude/plugins/cache" -path '*hq-orchestrator*' -path '*/skills/hq/SKILL.md' 2>/dev/null | head -1)
  if [ -n "$plug" ]; then
    echo "注意: 还装了 Claude Code 插件（$(dirname "$plug")）。插件不归本脚本管，要在 Claude Code 里运行 /plugin marketplace update hq-orchestrator-marketplace，再在 /plugin 里更新。"
    [ $any -eq 1 ] && echo "      插件和副本并存时会同时出现 /hq 和 /hq-orchestrator:hq，两份技能描述都占上下文。只留一种最省事。"
  fi
  return 0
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
      if [ "$st" = managed ]; then echo "  $p  v$v"; else echo "  $p  （无安装记录：旧版本或手动复制）"; fi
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
  found=$(scan_installed | grep '|managed|' || true)
  legacy=$(scan_installed | grep '|unmanaged|' || true)
  if [ -n "$legacy" ]; then
    echo "提示: 以下副本没有安装记录（v0.3 及更早或手动复制），不会被处理；需要时用 --host <宿主> --force 重装或手动删除："
    echo "$legacy" | while IFS='|' read -r k p st v; do echo "  $p"; done
  fi
  [ -n "$found" ] || { echo "没有找到本脚本安装的副本（${scope} 范围）。" >&2; exit 4; }
  first=""; added=()
  while IFS='|' read -r k p st v; do
    s=$(basename "$p")
    if [ "$action" = uninstall ]; then
      run rm -rf "$p"; echo "删除 $p"
      if [ "$scope" = user ] && [ $dry -eq 0 ] && [ "$(cat "$HOME/.hq/skill-path" 2>/dev/null)" = "$p" ]; then rm -f "$HOME/.hq/skill-path"; fi
    else
      hj=$(marker_hosts "$p/.hq-install.json"); [ -n "$hj" ] || hj='[]'
      run rm -rf "$p"; run cp -r "$ROOT/skills/$s" "$p"; write_marker "$p" "$k" "$hj"
      echo "更新 $p  v$v -> v$HQ_VERSION"
      [ "$s" = hq ] && { [ -z "$first" ] && first=$p; added+=("$k|$(dirname "$p")|$hj"); }
    fi
  done <<EOF
$found
EOF
  # 新版本新增的技能（如 v0.6.0 的 hq-plan）：装进每个已更新 hq 的目录，沿用 hq 的宿主记录
  for e in ${added[@]+"${added[@]}"}; do
    IFS='|' read -r k b hj <<<"$e"
    for s in "${SKILLS[@]}"; do
      [ -e "$b/$s" ] && continue
      run cp -r "$ROOT/skills/$s" "$b/$s"; write_marker "$b/$s" "$k" "$hj"
      echo "新增 ${b}/${s}（v${HQ_VERSION} 新增的技能）"
    done
  done
  [ -n "$first" ] && write_skill_path "$first"
  [ "$action" = update ] && { dup_notes; echo "完成（v${HQ_VERSION}）。重开会话后生效（Claude Code 也可运行 /reload-skills）；项目里的副本记得提交，云端会话才用得上。"; }
  [ "$action" = uninstall ] && echo "完成。Codex 放行规则（如装过）不会自动删除：~/.codex/rules/hq.rules 或项目里的 .codex/rules/hq.rules。子代理模板（如装过）不会自动删除：~/.codex/agents/hq-t*.toml、~/.config/opencode/agents/hq-t*.md，或项目里的 .codex/agents/、.opencode/agents/。"
  exit 0
fi

# ---------- 安装 ----------
resolve_hosts "$host"
plan_dirs

# 子代理档位模板（--with-agents / --with-codex-agents）：目录见 adapters/agent-dirs.tsv；
# 不带 --model-map 时复制仓库里预生成的 adapters/<格式>/agents/，带时用 adapters/render.sh 现场生成。
A_FMT=(); A_USER=(); A_PROJ=(); A_ENV=(); A_EXT=()
if [ -f "$ROOT/adapters/agent-dirs.tsv" ]; then
  while read -r f u p e x; do
    case "$f" in ''|\#*) continue;; esac
    A_FMT+=("$f"); A_USER+=("$u"); A_PROJ+=("$p"); A_ENV+=("$e"); A_EXT+=("$x")
  done <"$ROOT/adapters/agent-dirs.tsv"
fi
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
  mmap=$(python3 "$ROOT/skills/hq/scripts/assist-config.py" suggest --cli codex --model-map) && [ -n "$mmap" ] \
    || { echo "错误: 读不到 codex 的模型目录（codex 没装或未登录），改用 --model-map 'T0=<模型>,…'" >&2; exit 2; }
  echo "按本机 codex 模型目录推荐的映射: ${mmap}（不合适就用 --model-map 手填后加 --force 重装）"
fi
AG_SRC=(); AG_DST=(); AG_NOTE=()
render_tmp=""
for i in ${FMTS[@]+"${FMTS[@]}"}; do
  if [ "$i" = -1 ]; then f=codex; ext=toml; envv=CODEX_AGENTS_DIR; ud='~/.codex/agents'; pd=.codex/agents
  else f=${A_FMT[$i]}; ext=${A_EXT[$i]}; envv=${A_ENV[$i]}; ud=${A_USER[$i]}; pd=${A_PROJ[$i]}; fi
  eval "ov=\${$envv:-}"
  if [ -n "$ov" ]; then adir=$ov; elif [ "$scope" = user ]; then adir=$(expand "$ud"); else adir="$pdir/$pd"; fi
  sdir="$ROOT/adapters/$f/agents"
  if [ -n "$mmap" ]; then
    render_tmp=$(mktemp -d); trap 'rm -rf "$render_tmp"' EXIT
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

# Codex 放行规则（--with-codex-rules）：装完技能后用装好的 cli-worker.sh 生成，放行所有装了 hq 的目录里的 cli-worker.sh
RULES_DST=""
if [ $codex_rules -eq 1 ]; then
  if [ -n "${CODEX_RULES_DIR:-}" ]; then RULES_DST="$CODEX_RULES_DIR/hq.rules"
  elif [ "$scope" = user ]; then RULES_DST="$HOME/.codex/rules/hq.rules"
  else RULES_DST="$pdir/.codex/rules/hq.rules"; fi
fi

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

first=""
for k in "${KEYS[@]}"; do base=$(dir_path "$k"); rd=$(readers_of "$k")
  for s in "${SKILLS[@]}"; do
    run mkdir -p "$base"
    [ -e "$base/$s" ] && run rm -rf "$base/$s"
    run cp -r "$ROOT/skills/$s" "$base/$s"
    write_marker "$base/$s" "$k" "$(json_hosts $rd)"
    echo "安装 $s -> $base/${s}（供 $rd 读取）"
  done
  [ -z "$first" ] && first="$base/hq"
done
write_skill_path "$first"

# 同一工具从多个目录读到同名技能时提醒
for h in "${HOSTS[@]}"; do n=0
  for k in "${KEYS[@]}"; do reads "$h" "$k" && n=$((n+1)); done
  [ $n -gt 1 ] && echo "注意: $h 会从 $n 个目录读到同名技能 hq（多个工具共用时无法避免），按该工具的规则只加载其中一份。"
done

for i in ${AG_SRC[@]+"${!AG_SRC[@]}"}; do
  run mkdir -p "$(dirname "${AG_DST[$i]}")"
  run cp "${AG_SRC[$i]}" "${AG_DST[$i]}"
  echo "安装子代理模板 -> ${AG_DST[$i]}"
done
for m in ${AG_NOTE[@]+"${AG_NOTE[@]}"}; do echo "$m"; done
if [ -n "$RULES_DST" ]; then
  RW=(); for k in "${KEYS[@]}"; do RW+=("$(dir_path "$k")/hq/scripts/cli-worker.sh"); done
  if [ $dry -eq 1 ]; then echo "[dry-run] 生成 Codex 放行规则 -> ${RULES_DST}（放行 ${RW[*]}）"
  else
    mkdir -p "$(dirname "$RULES_DST")" && bash "$ROOT/skills/hq/scripts/cli-worker.sh" codex-rules "${RW[@]}" >"$RULES_DST" \
      || { echo "错误: 写不了 $RULES_DST" >&2; exit 2; }
    echo "安装 Codex 放行规则 -> ${RULES_DST}（重开 Codex 会话生效；删除该文件即撤销）"
    [ "$scope" = project ] && [ -z "${CODEX_RULES_DIR:-}" ] && echo "注意: 项目级规则只在 Codex 信任该项目时加载（codex 里信任项目，或 codex exec --trust）"
  fi
fi

echo "完成（v${HQ_VERSION}）。下一步:"
for h in "${HOSTS[@]}"; do i=$(host_idx "$h"); echo "  ${H_NOTE[$i]}"; done
exit 0
