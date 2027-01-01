#!/usr/bin/env bash
# 把 .hq/runs/*.jsonl（运行记录）和同级 retro/ 下的复盘报告（<YYYY-MM-DD>[-N].md）保存进项目仓库，让云端容器
# 回收后数据不丢；复盘时再取回来。复盘报告只跟着运行记录一起存，规则相同（分支上放在 retro/ 下）。
# 用法:
#   runs-persist.sh save branch [--dir .hq/runs] [--branch hq/runs] [--remote origin] [--no-push] [--overwrite <文件名>]...
#       写进专用分支（默认 hq/runs，文件放在 runs/ 下），并推送。不碰工作区和当前分支。
#       分支上已有同名文件时不盲目覆盖：内容相同不动；分支上的是本目录以前保存过的版本，或者是本地内容的开头
#       （本地只追加了行）时用本地内容更新；本地内容是分支上的开头（本地较旧）时保留分支上的；其余是分叉，
#       不覆盖、报冲突（退出码 5）。--overwrite <文件名>：问过用户后用本地版本覆盖分叉的那个文件（旧版本仍在分支历史里）；
#       复盘报告写 retro/<文件名>。
#   runs-persist.sh save commit [--dir .hq/runs] [--no-push]
#       提交到当前分支（git add -f，只提交运行记录文件），不推送，跟本批改动一起推。
#   runs-persist.sh fetch [--dir .hq/runs-archive] [--branch hq/runs] [--remote origin]
#       把专用分支上的记录取到本地目录，供 metrics.py / hq-retro 读取（文件名含中文等非 ASCII 字符也照常取回）；
#       复盘报告取回到同级的 retro/，本地已有的同名报告不覆盖。
# 禁推：带 --no-push，或环境变量 HQ_NO_PUSH 非空且不是 0/false/no。save 只写本地（branch 模式只更新本地
#   分支），不向远程写任何东西，输出 pushed=no，退出码 0。用户说了不推送（如 /hq --stop --no-push）时必须禁推。
# git 身份：配置或环境变量给全了姓名和邮箱就用；缺姓名或缺邮箱时整个用 hq-orchestrator <hq@localhost>。
# 输出一行结果（SAVED / NOCHANGE / PUSH_FAILED / FETCHED；有冲突时带 conflicts=N，保留分支上较新版本时带
#   kept_remote=N），退出码:
#   0 成功或无变化（branch 模式无变化时，本地分支上没推出去的记录会补推）; 1 不在 git 仓库等错误; 2 参数非法;
#   3 推送失败：记录已写进本地分支（saved_local=yes），可稍后重试；保存方式不变，
#     不要因此改 PLAYBOOK 的 runs_persist，要改先问用户;
#   4 没有可保存的记录 / 远程和本地都没有该分支;
#   5 有同名记录文件与分支上的内容分叉，没有覆盖（其余记录照常保存和推送，冲突文件列在 stderr）；本地文件不动，
#     怎么处理先问用户（比如改名另存，或确认本地版本应覆盖时加 --overwrite <文件名>）。
# 只依赖 bash、coreutils、git。
set -u

usage() { sed -n '2,/^# 只依赖/p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
die() { echo "runs-persist: $*" >&2; exit 1; }

[ $# -ge 1 ] || usage
CMD=$1; shift
MODE=""
if [ "$CMD" = save ]; then
  [ $# -ge 1 ] || usage
  MODE=$1; shift
  case $MODE in branch|commit) ;; *) usage;; esac
elif [ "$CMD" != fetch ]; then
  usage
fi
DIR=""; BRANCH=hq/runs; REMOTE=origin; NO_PUSH=0; OVERWRITE=""
case ${HQ_NO_PUSH:-} in ""|0|false|no) ;; *) NO_PUSH=1;; esac
while [ $# -gt 0 ]; do
  if [ "$1" = --no-push ] && [ "$CMD" = save ]; then NO_PUSH=1; shift; continue; fi
  [ $# -ge 2 ] || usage
  case $1 in
    --dir) DIR=$2;; --branch) BRANCH=$2;; --remote) REMOTE=$2;;
    --overwrite)
      [ "$MODE" = branch ] || usage
      case ${2#retro/} in ""|*/*) usage;; esac
      OVERWRITE="$OVERWRITE$2
";;
    *) usage;;
  esac
  shift 2
done
git rev-parse --git-dir >/dev/null 2>&1 || die "不在 git 仓库里"
git check-ref-format "refs/heads/$BRANCH" || die "分支名不合法: $BRANCH"

has_remote() { git remote | grep -qx "$REMOTE"; }
RREF="refs/remotes/$REMOTE/$BRANCH"

# 拉取远程分支到 ${RREF}；成功返回 0
fetch_remote() {
  has_remote || return 1
  git fetch -q "$REMOTE" "+refs/heads/$BRANCH:$RREF" 2>/dev/null
}

# 输出要保存的文件（非空 .jsonl，按名字排序）
list_files() {
  local f
  for f in "$DIR"/*.jsonl; do [ -s "$f" ] && printf '%s\n' "$f"; done
}

# 输出要一起保存的复盘报告：只认日期命名的，export-*.json 和别的文件不存
list_retro() {
  local f
  for f in "$(dirname "$DIR")"/retro/[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*.md; do [ -s "$f" ] && printf '%s\n' "$f"; done
}

# 输出自主决策日志（<runs 同级>/decisions.jsonl，非空时保存）
list_decisions() {
  local f="$(dirname "$DIR")/decisions.jsonl"
  [ -s "$f" ] && printf '%s\n' "$f"
}

# 姓名和邮箱都能从配置或环境变量确定（不让 git 猜）就用；缺任何一个就整个用兜底身份，不拼半个
ensure_identity() {
  git -c user.useConfigOnly=true var GIT_AUTHOR_IDENT >/dev/null 2>&1 &&
    git -c user.useConfigOnly=true var GIT_COMMITTER_IDENT >/dev/null 2>&1 && return
  export GIT_AUTHOR_NAME=hq-orchestrator GIT_AUTHOR_EMAIL=hq@localhost
  export GIT_COMMITTER_NAME=hq-orchestrator GIT_COMMITTER_EMAIL=hq@localhost
}

# 本目录保存过的版本（每行“<blob> <文件名>”）：按记录目录的绝对路径区分，放在本工作区的 git 目录里，不进任何分支。
# 用来区分“分支上的是我以前存的（本地改动可以覆盖）”和“分支上的是别人写的（分叉就不覆盖）”。
state_path() {
  local abs key
  abs=$(cd "$DIR" 2>/dev/null && pwd -P) || return 1
  key=$(printf '%s' "$abs" | git hash-object --stdin) || return 1
  printf '%s/%s\n' "$(git rev-parse --git-path hq-runs-persist)" "$key"
}

saved_before() {  # saved_before <blob> <文件名>
  [ -n "$STATE" ] && [ -f "$STATE" ] && grep -qxF -- "$1 $2" "$STATE"
}

# 本次写进本地分支（或与分支相同）的版本记为“本目录保存过”
record_saved() {
  local line
  [ -n "$STATE" ] && [ -s "$WORK/record" ] || return 0
  mkdir -p "$(dirname "$STATE")" 2>/dev/null || return 0
  while IFS= read -r line; do
    [ -f "$STATE" ] && grep -qxF -- "$line" "$STATE" && continue
    printf '%s\n' "$line" >>"$STATE"
  done <"$WORK/record"
}

# blob 的内容是不是文件内容的开头（文件比它长）：is_blob_prefix <blob> <文件>
is_blob_prefix() {
  local bs fs
  bs=$(git cat-file -s "$1") || return 1
  fs=$(wc -c <"$2" | tr -d ' ')
  [ "$bs" -lt "$fs" ] || return 1
  head -c "$bs" "$2" | cmp -s - <(git cat-file blob "$1")
}

# 文件内容是不是 blob 内容的开头（blob 比它长）：is_file_prefix <文件> <blob>
is_file_prefix() {
  local bs fs
  bs=$(git cat-file -s "$2") || return 1
  fs=$(wc -c <"$1" | tr -d ' ')
  [ "$fs" -lt "$bs" ] || return 1
  git cat-file blob "$2" | head -c "$fs" | cmp -s - "$1"
}

wants_overwrite() { printf '%s' "$OVERWRITE" | grep -qxF -- "$1"; }

# 在 parent（可空）的基础上写入记录文件，输出新 commit；没有变化时输出空。
# 每个同名文件按开头的规则决定用本地还是保留分支上的；分叉的写进 $WORK/conflicts，保留分支较新版本的写进
# $WORK/kept，本目录这次保存（或与分支相同）的版本写进 $WORK/record。
build_commit() {
  local parent=$1 idx=$WORK/index f name dest b r tree
  rm -f "$idx"; : >"$WORK/record"; : >"$WORK/conflicts"; : >"$WORK/kept"
  if [ -n "$parent" ]; then GIT_INDEX_FILE=$idx git read-tree "$parent" || die "read-tree 失败"
  else GIT_INDEX_FILE=$idx git read-tree --empty; fi
  if ! GIT_INDEX_FILE=$idx git ls-files --error-unmatch README.md >/dev/null 2>&1; then
    printf '%s\n' "# hq 运行记录" "" \
      "由 hq-orchestrator 的 runs-persist.sh 自动写入（runs/<run_id>.jsonl），供 /hq-retro 复盘。" \
      "这是独立的历史分支，不要合并进其他分支。" >"$WORK/README.md"
    b=$(git hash-object -w "$WORK/README.md")
    GIT_INDEX_FILE=$idx git update-index --add --cacheinfo "100644,$b,README.md"
  fi
  while IFS= read -r f; do
    name=$(basename "$f"); dest=runs/$name
    case $name in
      *.md) name=retro/$name; dest=$name;;
      decisions.jsonl) dest=decisions.jsonl;;
    esac
    b=$(git hash-object -w "$f") || die "hash-object 失败: $f"
    r=""
    [ -n "$parent" ] && r=$(git rev-parse -q --verify "$parent:$dest" 2>/dev/null)
    if [ "$r" = "$b" ]; then
      printf '%s %s\n' "$b" "$name" >>"$WORK/record"; continue
    fi
    if [ -n "$r" ] && ! saved_before "$r" "$name" && ! is_blob_prefix "$r" "$f"; then
      if is_file_prefix "$f" "$r"; then printf '%s\n' "$name" >>"$WORK/kept"; continue; fi
      if ! wants_overwrite "$name"; then printf '%s\n' "$name" >>"$WORK/conflicts"; continue; fi
    fi
    GIT_INDEX_FILE=$idx git update-index --add --cacheinfo "100644,$b,$dest" || die "update-index 失败: $name"
    printf '%s %s\n' "$b" "$name" >>"$WORK/record"
  done < <(list_files; list_retro; list_decisions)
  tree=$(GIT_INDEX_FILE=$idx git write-tree) || die "write-tree 失败"
  if [ -n "$parent" ] && [ "$(git rev-parse "$parent^{tree}")" = "$tree" ]; then return 0; fi
  local n; n=$(list_files | wc -l | tr -d ' ')
  if [ -n "$parent" ]; then git commit-tree "$tree" -p "$parent" -m "hq runs: 保存 $n 个运行记录文件"
  else git commit-tree "$tree" -m "hq runs: 保存 $n 个运行记录文件"; fi
}

# 结果行末尾的冲突 / 保留字段
extra_fields() {
  local c k
  c=$(wc -l <"$WORK/conflicts" | tr -d ' '); k=$(wc -l <"$WORK/kept" | tr -d ' ')
  [ "$c" -gt 0 ] && printf ' conflicts=%s' "$c"
  [ "$k" -gt 0 ] && printf ' kept_remote=%s' "$k"
  return 0
}

# 输出结果行；有冲突时在 stderr 列出并以 5 退出，否则以给定的退出码退出
finish() {  # finish <结果行> <退出码>
  echo "$1$(extra_fields)"
  if [ -s "$WORK/kept" ]; then
    echo "runs-persist: 以下文件分支 $BRANCH 上的版本比本地的长（本地内容是它的开头），保留分支上的：$(tr '\n' ' ' <"$WORK/kept")" >&2
  fi
  if [ -s "$WORK/conflicts" ]; then
    echo "runs-persist: 以下记录文件与分支 $BRANCH 上的同名文件内容分叉（不是本目录以前存的，也不是只追加了行），没有覆盖，本地文件保留：$(tr '\n' ' ' <"$WORK/conflicts")；怎么处理先问用户（比如改名另存，或确认本地版本应覆盖时加 --overwrite <文件名> 重跑，旧版本仍在分支历史里）" >&2
    exit 5
  fi
  exit "$2"
}

# 推送失败：记录已在本地分支上；保存方式由用户决定，脚本和调用方都不自动改
push_failed() {
  echo "runs-persist: 推送失败，运行记录已保存在本地分支 ${BRANCH}（${commit}），可稍后重试 save branch；保存方式不变，不要因此改 PLAYBOOK 的 runs_persist，要改或本批改用 save commit 先问用户" >&2
  finish "PUSH_FAILED branch=$BRANCH commit=$commit reason=$1 saved_local=yes" 3
}

save_branch() {
  ensure_identity
  STATE=$(state_path) || STATE=""
  local try parent src before
  commit=""
  for try in 1 2 3; do
    parent=""; src=""
    if fetch_remote; then parent=$(git rev-parse "$RREF"); src=remote
    elif git rev-parse -q --verify "refs/heads/$BRANCH" >/dev/null; then parent=$(git rev-parse "refs/heads/$BRANCH"); src=local; fi
    commit=$(build_commit "$parent") || exit 1
    if [ -z "$commit" ]; then
      # 内容已在分支上；本地分支落后时顺手跟上
      [ -n "$parent" ] && git update-ref "refs/heads/$BRANCH" "$parent"
      record_saved
      # 内容只在本地分支上（上次没推出去、远程也没见过这个提交）：不报“无变化”，补推
      if [ "$src" = local ] && [ "$NO_PUSH" != 1 ] &&
        ! { git rev-parse -q --verify "$RREF" >/dev/null && git merge-base --is-ancestor "$parent" "$RREF"; }; then
        commit=$parent
      else
        finish "NOCHANGE branch=$BRANCH$([ "$NO_PUSH" = 1 ] && echo ' pushed=no reason=no-push')" 0
      fi
    else
      git update-ref "refs/heads/$BRANCH" "$commit"
      record_saved
    fi
    if [ "$NO_PUSH" = 1 ]; then   # 禁推：只更新本地分支，远程零写入
      finish "SAVED branch=$BRANCH commit=$commit files=$(list_files | wc -l | tr -d ' ') pushed=no reason=no-push" 0
    fi
    if ! has_remote; then push_failed "no-remote:$REMOTE"; fi
    if git push -q "$REMOTE" "refs/heads/$BRANCH:refs/heads/$BRANCH" 2>/dev/null; then
      git update-ref "$RREF" "$commit"
      finish "SAVED branch=$BRANCH commit=$commit files=$(list_files | wc -l | tr -d ' ') pushed=yes" 0
    fi
    # 只有别的会话同时推送（远程前进了）才重试；其他原因（无权限、网络）直接放弃
    before=$parent
    fetch_remote || break
    [ "$(git rev-parse "$RREF")" = "$before" ] && break
  done
  push_failed push-rejected
}

save_commit() {
  local files=() f
  while IFS= read -r f; do files+=("$f"); done < <(list_files; list_retro; list_decisions)
  git add -f -- "${files[@]}" || die "git add 失败"
  if git diff --cached --quiet -- "${files[@]}"; then echo "NOCHANGE mode=commit"; return 0; fi
  ensure_identity
  git commit -q -m "hq runs: 保存 ${#files[@]} 个文件（运行记录、复盘报告、决策日志）" --only -- "${files[@]}" || die "git commit 失败"
  echo "SAVED mode=commit commit=$(git rev-parse HEAD) files=${#files[@]} pushed=no$([ "$NO_PUSH" = 1 ] && echo ' reason=no-push')"
}

if [ "$CMD" = save ]; then
  DIR=${DIR:-.hq/runs}
  [ -n "$(list_files)" ] || { echo "runs-persist: $DIR 下没有运行记录" >&2; exit 4; }
  if [ "$MODE" = branch ]; then
    WORK=$(mktemp -d) || die "mktemp 失败"
    trap 'rm -rf "$WORK"' EXIT
    save_branch
  else save_commit; fi
  exit 0
fi

# fetch：用 -z 列文件名，git 不转义中文等非 ASCII 字符；只取 runs/ 下一层的 .jsonl，不会有两个文件落到同一个名字
DIR=${DIR:-.hq/runs-archive}
REF=""
if fetch_remote; then REF=$RREF
elif git rev-parse -q --verify "refs/heads/$BRANCH" >/dev/null; then REF=refs/heads/$BRANCH
else echo "runs-persist: 远程和本地都没有分支 $BRANCH" >&2; exit 4; fi
mkdir -p "$DIR" || die "无法创建目录 $DIR"
n=0
while IFS= read -r -d '' p; do
  case $p in runs/*/*) continue;; runs/*.jsonl) ;; *) continue;; esac
  git cat-file blob "$REF:$p" >"$DIR/${p#runs/}" || die "读取失败: $p"
  n=$((n + 1))
done < <(git ls-tree -r -z --name-only "$REF" -- runs/)
RETRO=$(dirname "$DIR")/retro; m=0
while IFS= read -r -d '' p; do
  case $p in retro/*/*) continue;; retro/*.md) ;; *) continue;; esac
  [ -e "$RETRO/${p#retro/}" ] && continue
  mkdir -p "$RETRO" || die "无法创建目录 $RETRO"
  git cat-file blob "$REF:$p" >"$RETRO/${p#retro/}" || die "读取失败: $p"
  m=$((m + 1))
done < <(git ls-tree -r -z --name-only "$REF" -- retro/)
d=0
if git cat-file -e "$REF:decisions.jsonl" 2>/dev/null; then
  DEC_LOCAL=$(dirname "$DIR")/decisions.jsonl
  DEC_ARCH=$(dirname "$DIR")/decisions-archive.jsonl
  mkdir -p "$(dirname "$DEC_LOCAL")" || die "无法创建目录 $(dirname "$DEC_LOCAL")"
  if [ ! -e "$DEC_LOCAL" ]; then
    git cat-file blob "$REF:decisions.jsonl" >"$DEC_LOCAL" || die "读取失败: decisions.jsonl"
  else
    git cat-file blob "$REF:decisions.jsonl" >"$DEC_ARCH" || die "读取失败: decisions.jsonl"
  fi
  d=1
fi
echo "FETCHED branch=$BRANCH files=$n dir=$DIR$([ "$m" -gt 0 ] && echo " retro=$m")$([ "$d" -gt 0 ] && echo " decisions=$d")"
