#!/usr/bin/env bash
# 发版用：把各处版本号一次改齐，并刷新项目内副本（.claude/skills/）。普通改动不要运行——版本号只在发版时改（见 CONTRIBUTING.md）。
#
# 用法：
#   scripts/bump-version.sh --check
#       核对各处版本号一致，不一致时逐处列出、退出 1。核对的地方：
#         install.sh 的 HQ_VERSION（以它为准）、skills/hq/VERSION、.claude-plugin/plugin.json 与 marketplace.json 的 version、
#         README.md / README.zh-CN.md 的版本指针行（一行安装地址、下载缓存目录、HQ_REF 默认值、插件清单说明）、
#         CHANGELOG.md 有这个版本的标题、项目内副本 .claude/skills/*/.hq-install.json（及已存在时的 .claude/skills/hq/VERSION）的版本
#   scripts/bump-version.sh <X.Y.Z> [--date YYYY-MM-DD] [--no-copy]
#       把上面各处改成 X.Y.Z（只能往上升），CHANGELOG.md 第一个“## 未发布…”标题改成“## vX.Y.Z（日期，默认今天）”，
#       再用 install.sh --update --force --scope project --host claude 刷新 .claude/skills/（--no-copy 跳过）；最后跑一遍 --check。
#       不提交、不打标签、不推送：改完自己看 git diff，再提交、打 vX.Y.Z 标签。
# 环境变量 HQ_RELEASE_ROOT=<目录>：改操作的仓库根（测试用；默认本脚本所在仓库）。
# 退出码：0 成功；1 --check 发现不一致（或改完核对不过）；2 参数非法、文件缺失或刷新副本失败。
set -u
ROOT=${HQ_RELEASE_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}
die2() { echo "错误: $1" >&2; exit 2; }
# 版本指针行：这些行上的 vX.Y.Z 都必须是当前版本；README 其他行里的历史版本号（如“v0.12.0 起”）不动
PTR='raw\.githubusercontent\.com/[^/]+/hq-orchestrator/v[0-9]|\.hq-orchestrator/v[0-9]|HQ_REF|plugin\.json'
READMES="README.md README.zh-CN.md"
JSONS=".claude-plugin/plugin.json .claude-plugin/marketplace.json"

cur_version() { sed -n 's/^HQ_VERSION=//p' "$ROOT/install.sh" | head -1; }
is_ver() { printf '%s' "$1" | grep -Eq '^[0-9]+\.[0-9]+\.[0-9]+$'; }
ver_gt() { local IFS=. i; local a=($1) b=($2)
  for i in 0 1 2; do
    [ "${a[$i]}" -gt "${b[$i]}" ] && return 0
    [ "${a[$i]}" -lt "${b[$i]}" ] && return 1
  done; return 1; }
sedi() { sed -E "$1" "$2" >"$2.tmp.$$" && cat "$2.tmp.$$" >"$2" && rm -f "$2.tmp.$$"; }   # 原地改，保留文件权限

check() {
  local v bad=0 f n line got
  v=$(cur_version); is_ver "$v" || { echo "install.sh 的 HQ_VERSION 不是 X.Y.Z：'$v'"; return 1; }
  if [ ! -f "$ROOT/skills/hq/VERSION" ]; then
    echo "缺少 skills/hq/VERSION"; bad=1
  else
    got=$(tr -d '[:space:]' <"$ROOT/skills/hq/VERSION")
    [ "$got" = "$v" ] || { echo "skills/hq/VERSION 的版本是 '${got}'，应为 $v"; bad=1; }
  fi
  for f in $JSONS; do
    [ -f "$ROOT/$f" ] || { echo "缺少 $f"; bad=1; continue; }
    got=$(sed -n 's/.*"version": *"\([^"]*\)".*/\1/p' "$ROOT/$f")
    [ "$got" = "$v" ] || { echo "$f 的 version 是 '$(echo $got)'，应为 $v"; bad=1; }
  done
  for f in $READMES; do
    [ -f "$ROOT/$f" ] || { echo "缺少 $f"; bad=1; continue; }
    n=0
    while IFS=: read -r line got; do
      n=$((n+1))
      for x in $(printf '%s\n' "$got" | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+'); do
        [ "$x" = "v$v" ] || { echo "$f:$line 的版本是 ${x}，应为 v$v"; bad=1; }
      done
    done <<EOT
$(grep -nE "$PTR" "$ROOT/$f" | grep -E 'v[0-9]+\.[0-9]+\.[0-9]+')
EOT
    [ $n -ge 1 ] || { echo "$f 里找不到版本指针行（一行安装地址等），核对规则需要更新"; bad=1; }
  done
  grep -qE "^## v$v([（( ]|$)" "$ROOT/CHANGELOG.md" 2>/dev/null || { echo "CHANGELOG.md 没有 v$v 的标题（## v${v}（日期））"; bad=1; }
  for f in "$ROOT"/.claude/skills/*/.hq-install.json; do
    [ -f "$f" ] || continue
    got=$(sed -n 's/.*"version":"\([^"]*\)".*/\1/p' "$f")
    [ "$got" = "$v" ] || { echo "${f#$ROOT/} 的版本是 ${got}，应为 ${v}（发版时用本脚本刷新项目内副本）"; bad=1; }
  done
  if [ -f "$ROOT/.claude/skills/hq/VERSION" ]; then
    got=$(tr -d '[:space:]' <"$ROOT/.claude/skills/hq/VERSION")
    [ "$got" = "$v" ] || { echo ".claude/skills/hq/VERSION 的版本是 '${got}'，应为 ${v}（发版时用本脚本刷新项目内副本）"; bad=1; }
  fi
  [ $bad -eq 0 ] && echo "版本号一致：v$v"
  return $bad
}

if [ "${1:-}" = --check ]; then [ $# -eq 1 ] || die2 "--check 不带其他参数"; check; exit $?; fi
usage() { sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; }
case "${1:-}" in -h|--help) usage; exit 0;; '') usage >&2; exit 2;; esac

new=$1; shift; date=$(date -u +%Y-%m-%d); copy=1
while [ $# -gt 0 ]; do
  case "$1" in
    --date) [ $# -ge 2 ] || die2 "--date 缺少值"; date=$2; shift 2;;
    --no-copy) copy=0; shift;;
    *) die2 "未知参数: $1";;
  esac
done
is_ver "$new" || die2 "版本号要写成 X.Y.Z：$new"
printf '%s' "$date" | grep -Eq '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' || die2 "--date 要写成 YYYY-MM-DD：$date"
for f in install.sh $JSONS $READMES CHANGELOG.md; do [ -f "$ROOT/$f" ] || die2 "缺少 $f"; done
old=$(cur_version); is_ver "$old" || die2 "install.sh 的 HQ_VERSION 不是 X.Y.Z：'$old'"
ver_gt "$new" "$old" || die2 "新版本号 $new 必须比当前 $old 大"
grep -qE '^## 未发布' "$ROOT/CHANGELOG.md" || die2 "CHANGELOG.md 没有“## 未发布”段：先把这次发版的改动记进去"

sedi "s/^HQ_VERSION=.*/HQ_VERSION=$new/" "$ROOT/install.sh"
printf '%s\n' "$new" >"$ROOT/skills/hq/VERSION"
for f in $JSONS; do sedi "s/(\"version\": *\")[^\"]*\"/\1$new\"/" "$ROOT/$f"; done
for f in $READMES; do sedi "\\#$PTR# s/v[0-9]+\.[0-9]+\.[0-9]+/v$new/g" "$ROOT/$f"; done
awk -v h="## v${new}（${date}）" '!done && /^## 未发布/ { print h; done=1; next } { print }' "$ROOT/CHANGELOG.md" >"$ROOT/CHANGELOG.md.tmp.$$" \
  && cat "$ROOT/CHANGELOG.md.tmp.$$" >"$ROOT/CHANGELOG.md" && rm -f "$ROOT/CHANGELOG.md.tmp.$$"
echo "版本号 ${old} -> ${new}：install.sh、skills/hq/VERSION、${JSONS}、${READMES}、CHANGELOG.md 标题"
if [ $copy -eq 1 ]; then
  bash "$ROOT/install.sh" --update --force --scope project --project-dir "$ROOT" --host claude \
    || die2 "刷新项目内副本失败（见上）；版本号已改，修好后重跑 install.sh --update --force --scope project --host claude，或 git checkout 撤回"
fi
check || exit 1
echo "下一步：git diff 看一遍，提交（提交说明以 v${new}： 开头），打标签 v$new 并推送。"
