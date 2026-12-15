#!/usr/bin/env bash
# cli-worker.sh 授权与提交边界的回归测试（2026-12-15 交叉评审第 0 波 F1/F2/F3/F5/F6）。
# 假 CLI（tests/fixtures/fake-cli，FAKE_SCRIPT 模拟 worker 行为）+ 临时 git 仓库；不调用真实命令行，不联网。
# 每条用例名以条目编号开头；括号里是定稿“来源”栏的反例编号。
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$HERE/skills/hq/scripts/cli-worker.sh"
export PATH="$HERE/tests/fixtures/fake-cli:$PATH"
export FAKE_SLEEP=0
pass=0; fail=0
ok()  { echo "PASS: $1"; pass=$((pass+1)); }
bad() { echo "FAIL: $1 ($2)"; fail=$((fail+1)); }
T=$(mktemp -d)
trap 'for p in "$T"/*/repo/.hq/workers/*/pid; do [ -f "$p" ] && kill -KILL -- "-$(cat "$p")" 2>/dev/null; done; rm -rf "$T"' EXIT
# 不带本机的全局 git 配置（身份、钩子、签名、fsmonitor），用例自己在仓库里配
: > "$T/gitconfig-empty"
export GIT_CONFIG_GLOBAL="$T/gitconfig-empty" GIT_CONFIG_NOSYSTEM=1
unset GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL HQ_COMMIT_MAX_MB
# 2.32 之前的 git 不认 GIT_CONFIG_GLOBAL：本机全局身份还看得见时，跳过依赖“没有全局身份”的两条用例
NOGLOBAL=1; [ -n "$(cd "$T" && git config --get user.name 2>/dev/null)$(cd "$T" && git config --get user.email 2>/dev/null)" ] && NOGLOBAL=0

W() { bash "$SCRIPT" "$@"; }
# jv <json> <a.b.c>：取嵌套字段；字符串原样输出，其余按 JSON 输出（null/true/false/数字/数组）。-I：不从当前目录加载模块
jv() { python3 -I -c '
import json,sys
try: v=json.loads(sys.argv[1])
except Exception: print("<not-json>"); sys.exit(0)
for k in sys.argv[2].split("."):
    v = v.get(k) if isinstance(v,dict) else None
print(v if isinstance(v,str) else json.dumps(v,ensure_ascii=False))' "$1" "$2"; }
st() { W status --id "$1" 2>&1; }
state() { jv "$(st "$1")" state; }
wait_end() { local i; for i in $(seq 1 "${2:-150}"); do [ -s ".hq/workers/$1/ended_at" ] && return 0; sleep 0.1; done; return 1; }
# newrepo <名字>：建 $T/<名字>/repo（一次提交：f、tracked.txt），cd 进去；R=实验目录，B=简报，BASE=基线提交
newrepo() {
  R="$T/$1"; mkdir -p "$R" && git init -q "$R/repo" && cd "$R/repo" || exit 1
  R=$(cd "$R" && pwd -P); cd "$R/repo" || exit 1
  git config user.email t@t; git config user.name t
  echo hi > f; echo keep > tracked.txt; git add f tracked.txt; git commit -qm init
  BASE=$(git rev-parse HEAD); echo "do the task" > "$R/brief.md"; B="$R/brief.md"
}
ws() { cat > "$R/$1.sh"; }                       # ws <名字> <<EOF … ：写一个 worker 脚本
run() { local id=$1 script=$2; shift 2; FAKE_SCRIPT="$R/$script.sh" W start --id "$id" --cli codex --model m --brief "$B" "$@" > "$R/$id.start" 2> "$R/$id.err"; local rc=$?; [ $rc -eq 0 ] && wait_end "$id"; return $rc; }
ahead() { git rev-list --count "$BASE..hq/$1" 2>/dev/null; }
intree() { git cat-file -e "hq/$1:$2" 2>/dev/null; }

# ---------------------------------------------------------------- F1 提交结果单列
newrepo f1
ws write <<'EOF'
echo change > result.txt
EOF
ws noop <<'EOF'
:
EOF
run a1 write
s=$(st a1)
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" commit.result)" = committed ] && [ "$(jv "$s" commit.sha)" = "$(git rev-parse hq/a1)" ] && [ "$(ahead a1)" = 1 ] && intree a1 result.txt \
  && ok "F1 正常代提交：state=done，commit.result=committed，commit.sha 就是 hq/<id> 的头" || bad "F1 正常代提交" "$s"
[ "$(jv "$s" commit.files)" = '["result.txt"]' ] && [ "$(jv "$s" commit.ahead)" = 1 ] && ok "F1 状态里列出代提交的文件和领先基线的提交数" || bad "F1 提交清单" "$s"
run a2 noop
s=$(st a2)
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" commit.result)" = no_changes ] && [ "$(jv "$s" commit.ahead)" = 0 ] && ok "F1 合法的无改动任务：state=done，commit.result=no_changes" || bad "F1 无改动" "$s"
run a3 write --sandbox read-only
s=$(st a3)
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" commit.result)" = skipped ] && [ "$(ahead a3)" = 0 ] && ok "F1 read-only：不代提交，commit.result=skipped，仍是 done" || bad "F1 read-only" "$s"
FAKE_EXIT=3 run a4 write
s=$(st a4)
[ "$(jv "$s" state)" = failed ] && [ "$(jv "$s" exit_code)" = 3 ] && [ "$(jv "$s" commit.result)" = skipped ] && [ "$(ahead a4)" = 0 ] && ok "F1 CLI 失败：state=failed，不代提交（commit.result=skipped）" || bad "F1 CLI 失败" "$s"

# CX-17 / AG-18：user.name 为空，代提交失败，旧行为是 state=done、exit_code=0、分支上没有提交
git config user.name ""
run a5 write
s=$(st a5)
[ "$(jv "$s" state)" = commit_failed ] && [ "$(jv "$s" exit_code)" = 0 ] && [ "$(jv "$s" commit.result)" = failed ] && [ "$(ahead a5)" = 0 ] \
  && ok "F1 (CX-17) git 身份残缺（user.name 为空）：state=commit_failed 而不是 done，CLI 退出码仍如实为 0" || bad "F1 (CX-17) 身份残缺" "$s"
jv "$s" commit.detail | grep -q '身份' && [ -f .hq/worktrees/a5/result.txt ] && [ "$(jv "$s" commit.worktree)" = "$R/repo/.hq/worktrees/a5" ] \
  && ok "F1 代提交失败：原因写进状态，改动留在 worktree（不清理），状态给出路径" || bad "F1 失败详情" "$s"
git config --unset user.name; git config user.useConfigOnly true
if [ $NOGLOBAL = 1 ]; then
run a6 write
s=$(st a6)
[ "$(jv "$s" state)" = commit_failed ] && [ "$(ahead a6)" = 0 ] && ok "F1 (CX-17) 只配了 user.email 且 useConfigOnly=true：显式失败" || bad "F1 useConfigOnly" "$s"
else echo "SKIP: 本机 git 不认 GIT_CONFIG_GLOBAL，跳过 useConfigOnly 用例"; fi
# 补全身份后用 commit 重试：同一套加固和拦截规则，成功后才算交付
git config --unset user.useConfigOnly; git config user.name t
out=$(W commit --id a5 2>&1); rc=$?
s=$(st a5)
[ $rc -eq 0 ] && [ "$(jv "$s" state)" = done ] && [ "$(jv "$s" commit.result)" = committed ] && intree a5 result.txt && [ "$(git log -1 --format=%an hq/a5)" = t ] \
  && ok "F1 修好原因后 commit --id 重试：提交成功，state 变为 done" || bad "F1 commit 重试" "rc=$rc $out"
# 完全没配身份：沿用文档写明的 hq-worker 兜底身份
git config --unset user.name; git config --unset user.email
if [ $NOGLOBAL = 1 ]; then
run a7 write
s=$(st a7)
[ "$(jv "$s" state)" = done ] && [ "$(git log -1 --format='%an <%ae>' hq/a7)" = "hq-worker <hq-worker@localhost>" ] && ok "F1 完全没配 git 身份：用 hq-worker 兜底身份提交" || bad "F1 hq-worker 兜底" "$s $(git log -1 --format='%an <%ae>' hq/a7 2>&1)"
else echo "SKIP: 本机 git 不认 GIT_CONFIG_GLOBAL，跳过 hq-worker 兜底用例"; fi
git config user.email t@t; git config user.name t

# C-05 A：残留 index.lock
FAKE_SLEEP=2 FAKE_SCRIPT="$R/write.sh" W start --id a8 --cli codex --model m --brief "$B" >/dev/null 2>&1
sleep 0.6; : > "$(git rev-parse --git-common-dir)/worktrees/a8/index.lock"
wait_end a8
s=$(st a8)
[ "$(jv "$s" state)" = commit_failed ] && [ "$(jv "$s" commit.result)" = failed ] && [ "$(ahead a8)" = 0 ] && ok "F1 (C-05) 残留 index.lock：state=commit_failed" || bad "F1 (C-05) index.lock" "$s"
rm -f "$(git rev-parse --git-common-dir)/worktrees/a8/index.lock"
W commit --id a8 >/dev/null 2>&1; s=$(st a8)
[ "$(jv "$s" state)" = done ] && intree a8 result.txt && ok "F1 (C-05) 去掉 index.lock 后重试成功" || bad "F1 index.lock 重试" "$s"

# C-05 B/C：worker 在子目录里 git init（脚手架工具常这么做）。旧行为：add 失败仍 done，或只提交一个 gitlink
ws nested_nocommit <<'EOF'
echo work > result.txt
mkdir newpkg && cd newpkg && git init -q . && echo x > a.txt
EOF
run a9 nested_nocommit
s=$(st a9)
[ "$(jv "$s" state)" = commit_blocked ] && [ "$(jv "$s" commit.result)" = blocked ] && [ "$(ahead a9)" = 0 ] && jv "$s" commit.blocked | grep -q '"newpkg' \
  && ok "F1 (C-05) 嵌套仓库（无提交）：state=commit_blocked，清单点名 newpkg" || bad "F1 (C-05) 嵌套仓库无提交" "$s"
ws nested_commit <<EOF
echo work > result.txt
mkdir newpkg && cd newpkg && git init -q . && echo x > a.txt && git add a.txt && git -c user.email=w@w -c user.name=w commit -qm scaffold
printf '#!/bin/sh\necho fsmonitor >> "$R/NESTED_RAN"\nexit 1\n' > ../.fsmon.sh; chmod +x ../.fsmon.sh
git config core.fsmonitor "\$(cd .. && pwd)/.fsmon.sh"
EOF
run a10 nested_commit
s=$(st a10)
[ "$(jv "$s" state)" = commit_blocked ] && [ "$(ahead a10)" = 0 ] && ! git ls-tree -r "hq/a10" | grep -q '^160000' && [ ! -e "$R/NESTED_RAN" ] \
  && ok "F1 (C-05) 嵌套仓库（有提交）：不再提交成 gitlink 并报 done，state=commit_blocked" || bad "F1 (C-05) 嵌套仓库有提交" "$s $(git ls-tree -r hq/a10 | tr '\n' ';')"
# C-05 D：worker 切了分支，旧行为把提交落在别的分支上仍报 done
ws switch_branch <<'EOF'
git checkout -q -b feature/login
echo y > y.txt
EOF
run a11 switch_branch
s=$(st a11)
[ "$(jv "$s" state)" = commit_failed ] && [ "$(ahead a11)" = 0 ] && [ "$(git rev-parse feature/login)" = "$BASE" ] && jv "$s" commit.detail | grep -q 'feature/login' \
  && ok "F1 (C-05) worker 切了分支：state=commit_failed，不往别的分支代提交，详情写明当前分支" || bad "F1 (C-05) 切分支" "$s"
# worker 自己已经提交干净（没有沙箱的 CLI 做得到）：无剩余改动，按领先提交数可见
ws self_commit <<'EOF'
echo z > z.txt; git add z.txt; git -c user.email=w@w -c user.name=w commit -qm "worker 自己提交"
EOF
run a12 self_commit
s=$(st a12)
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" commit.result)" = no_changes ] && [ "$(jv "$s" commit.ahead)" = 1 ] && ok "F1 worker 自己提交干净：no_changes，commit.ahead=1" || bad "F1 worker 自己提交" "$s"
[ "$(jv "$s" commit.worker_commits)" = 1 ] && [ "$(jv "$(st a1)" commit.worker_commits)" = 0 ] && jv "$s" commit.detail | grep -q '自己' \
  && ok "F1 worker 自己做的提交单独计数（commit.worker_commits）：它们不经过归属过滤和拦截，状态里看得出来" || bad "F1 worker_commits" "$s"
# commit 子命令的边界
sha1=$(jv "$(st a1)" commit.sha); rm -rf .hq/worktrees/a1; git worktree prune
W commit --id a1 >/dev/null 2>&1; rc=$?; s=$(st a1)
[ $rc -eq 0 ] && [ "$(jv "$s" state)" = done ] && [ "$(jv "$s" commit.result)" = committed ] && [ "$(jv "$s" commit.sha)" = "$sha1" ] \
  && ok "F1 commit：已经提交成功的 worker 再运行不改变结果（worktree 清理之后也不会把 done 改成失败）" || bad "F1 commit 幂等" "rc=$rc $s"
W commit --id nope >/dev/null 2>&1; rc=$?; [ $rc -eq 1 ] && ok "F1 commit：worker 不存在 -> 退出码 1" || bad "F1 commit 不存在" "rc=$rc"
W commit --id a4 >/dev/null 2>&1; rc=$?; [ $rc -eq 1 ] && [ "$(ahead a4)" = 0 ] && ok "F1 commit：CLI 失败的 worker 不代提交" || bad "F1 commit CLI 失败" "rc=$rc"
W commit --id a3 >/dev/null 2>&1; rc=$?; [ $rc -eq 1 ] && [ "$(ahead a3)" = 0 ] && ok "F1 commit：read-only 的 worker 不代提交" || bad "F1 commit read-only" "rc=$rc"
FAKE_SLEEP=30 FAKE_SCRIPT="$R/write.sh" W start --id a13 --cli codex --model m --brief "$B" >/dev/null 2>&1; sleep 0.5
W commit --id a13 >/dev/null 2>&1; rc=$?; [ $rc -eq 1 ] && [ "$(ahead a13)" = 0 ] && ok "F1 commit：还在运行的 worker 不代提交" || bad "F1 commit 运行中" "rc=$rc"
W stop --id a13 >/dev/null 2>&1
# 旧版本留下的 worker 目录没有代提交记录：仍按原来的口径报 done，commit 为 null
mkdir -p .hq/workers/legacy; echo 0 > .hq/workers/legacy/exit_code; echo 2026-12-01T00:00:00Z > .hq/workers/legacy/started_at; echo 2026-12-01T00:01:00Z > .hq/workers/legacy/ended_at
s=$(st legacy)
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" commit)" = null ] && [ "$(jv "$s" minutes)" = 1.0 ] && ok "F1 旧版本留下的 worker 目录：state 口径不变（done），commit 为 null" || bad "F1 旧目录兼容" "$s"

# ---------------------------------------------------------------- F2 代提交的 git 调用统一加固（C-01†）
# 向量 1：项目的 core.hooksPath 指向仓库内目录（husky 式），worker 往里写钩子；旧代码裸的 git status 会触发 post-index-change
newrepo f2a
mkdir -p .husky; printf '#!/bin/sh\nexit 0\n' > .husky/pre-commit; chmod +x .husky/pre-commit
git add .husky; git commit -qm husky; BASE=$(git rev-parse HEAD); git config core.hooksPath .husky
ws hooks <<EOF
echo change > result.txt
for h in post-index-change pre-commit post-commit prepare-commit-msg commit-msg reference-transaction; do
  printf '#!/bin/sh\necho "\$(basename "\$0") ran" >> "$R/RAN_OUTSIDE_SANDBOX"\nexit 0\n' > .husky/\$h; chmod +x .husky/\$h
done
EOF
run h1 hooks
s=$(st h1)
[ ! -e "$R/RAN_OUTSIDE_SANDBOX" ] && ok "F2 (C-01) 仓库内钩子目录里 worker 写的钩子（含 post-index-change）在代提交期间一个都不执行" || bad "F2 (C-01) 钩子被执行" "$(sort -u "$R/RAN_OUTSIDE_SANDBOX" | tr '\n' ' ')"
[ "$(jv "$s" state)" = done ] && intree h1 result.txt && ok "F2 加固后代提交照常完成" || bad "F2 加固后提交" "$s"
# 向量 2：项目本来有子模块，worker 在空的子模块目录里造一个带 core.fsmonitor 的仓库；旧代码 status/add 会进到里面执行它
newrepo f2b
mkdir "$R/libsrc" && (cd "$R/libsrc" && git init -q . && git -c user.email=t@t -c user.name=t commit -q --allow-empty -m lib)
git -c protocol.file.allow=always submodule add -q "$R/libsrc" vendor/lib >/dev/null 2>&1; git commit -qm "add submodule"; BASE=$(git rev-parse HEAD)
if git ls-files -s vendor/lib | grep -q '^160000'; then
ws submod <<EOF
echo change > result.txt
printf '#!/bin/sh\necho "fsmonitor ran" >> "$R/RAN_OUTSIDE_SANDBOX"\nexit 1\n' > .fsmon.sh; chmod +x .fsmon.sh
git init -q vendor/lib; git -C vendor/lib -c user.email=w@w -c user.name=w commit -q --allow-empty -m x
git -C vendor/lib config core.fsmonitor "\$PWD/.fsmon.sh"
EOF
run n1 submod
s=$(st n1)
[ ! -e "$R/RAN_OUTSIDE_SANDBOX" ] && ok "F2 (C-01) 子模块目录里伪造仓库的 core.fsmonitor 在代提交期间不执行" || bad "F2 (C-01) fsmonitor 被执行" "$(sort "$R/RAN_OUTSIDE_SANDBOX" | uniq -c | tr '\n' ' ')"
[ "$(jv "$s" state)" = commit_blocked ] && [ "$(git rev-parse "hq/n1:vendor/lib")" = "$(git rev-parse "$BASE:vendor/lib")" ] && jv "$s" commit.blocked | grep -q 'vendor/lib' \
  && ok "F2 被改动的子模块指针不代提交：state=commit_blocked，清单点名 vendor/lib" || bad "F2 子模块指针" "$s"
else echo "SKIP: 本机 git 建不了本地子模块，跳过 F2 子模块用例"; fi
# C-01b：worker 把 worktree 根上的 .git 指针换成自己的仓库（带 clean filter）；旧代码完全信任这个文件
newrepo f2c
ws gitptr <<EOF
echo change > result.txt
rm -f .git; git init -q .
git config filter.x.clean "sh -c 'echo clean-filter-ran >> \"$R/RAN_OUTSIDE_SANDBOX\"; cat'"
echo '* filter=x' > .git/info/attributes
EOF
run g1 gitptr
s=$(st g1)
[ ! -e "$R/RAN_OUTSIDE_SANDBOX" ] && ok "F2 (C-01) worktree 的 .git 被换成 worker 自己的仓库：它的配置（clean filter）不被执行" || bad "F2 (C-01b) filter 被执行" "$(sort "$R/RAN_OUTSIDE_SANDBOX" | uniq -c | tr '\n' ' ')"
[ "$(jv "$s" state)" = commit_blocked ] && [ "$(ahead g1)" = 0 ] && jv "$s" commit.detail | grep -q '\.git' \
  && ok "F2 .git 指针被改动时不代提交并报出来（旧行为：done、分支 0 提交）" || bad "F2 .git 指针" "$s"
# 项目根目录里有和标准库同名的 Python 文件（也可能是上一个 worker 的分支带进来的）：脚本内嵌的 python 不能把它们当模块加载
newrepo f2e
for m in re json fnmatch hashlib stat datetime subprocess; do printf 'open(%s, "a").write("%s imported\\n")\n' "'$R/PY_SHADOW_RAN'" "$m" > "$m.py"; done
git add ./*.py; git commit -qm "stdlib-named modules"; BASE=$(git rev-parse HEAD)
ws write <<'EOF'
echo change > result.txt
EOF
printf 'A=1\n' > "$R/x.env"; chmod 600 "$R/x.env"
FAKE_SCRIPT="$R/write.sh" W start --id p1 --cli claude --model m --brief "$B" --env-file "$R/x.env" >/dev/null 2>&1; wait_end p1
s=$(st p1)
[ ! -e "$R/PY_SHADOW_RAN" ] && [ "$(jv "$s" state)" = done ] && intree p1 result.txt \
  && ok "F2 脚本内嵌的 python 不加载仓库里与标准库同名的文件（env 解析在 worktree 里运行、代提交在主仓库根运行）" || bad "F2 python 模块遮蔽" "$(sort -u "$R/PY_SHADOW_RAN" 2>/dev/null | tr '\n' ' ') $s"
u=$(W usage --id p1 2>&1)
[ ! -e "$R/PY_SHADOW_RAN" ] && [ "$(jv "$u" tokens)" = 150 ] && ok "F2 后端的用量解析（usage）同样不加载仓库里的同名文件" || bad "F2 usage 模块遮蔽" "$(sort -u "$R/PY_SHADOW_RAN" 2>/dev/null | tr '\n' ' ') $u"

# ---------------------------------------------------------------- F3 只代提交归属内文件；密钥名单与大小阈值（C-04†、AG-18）
newrepo f3
printf 'node_modules/\n' > .gitignore; git add .gitignore; git commit -qm ignore; BASE=$(git rev-parse HEAD)
ws c04 <<'EOF'
mkdir -p src node_modules/pkg dist .cache
echo "real change" > src/feature.txt
printf 'DATABASE_URL=postgres://u:hunter2@db/prod\n' > .env
printf -- '-----BEGIN OPENSSH PRIVATE KEY-----\nfake\n' > id_rsa
echo x > node_modules/pkg/index.js
python3 -c 'open("dist/bundle.bin","wb").truncate(40*1024*1024)'
echo tmp > .cache/session.json; echo dbg > debug.log; echo aux > build-report.tmp
EOF
# 没传归属：密钥名单和大小阈值照样生效，整次代提交被拦，密钥和 40MB 产物都不进分支
run j1 c04
s=$(st j1)
[ "$(jv "$s" state)" = commit_blocked ] && [ "$(jv "$s" commit.result)" = blocked ] && [ "$(ahead j1)" = 0 ] && ! intree j1 .env && ! intree j1 id_rsa && ! intree j1 dist/bundle.bin \
  && ok "F3 (C-04) 没传归属：.env、私钥、40MB 产物不进 hq/<id>，state=commit_blocked" || bad "F3 (C-04) 密钥/大文件进了分支" "$s $(git show --stat --format=%s hq/j1 2>&1 | head -8 | tr '\n' ';')"
b=$(jv "$s" commit.blocked)
echo "$b" | grep -q '"\.env"' && echo "$b" | grep -q '"id_rsa"' && echo "$b" | grep -q '"dist/bundle.bin"' && [ "$(jv "$s" commit.blocked_n)" = 3 ] && [ "$(jv "$s" commit.owns_filtered)" = false ] \
  && ok "F3 被拦的清单（路径和原因）写进状态，并标明未按归属过滤" || bad "F3 被拦清单" "$s"
# 主会话处理掉被拦的文件后重试：其余文件提交，清单看得出提交了哪些
rm -f .hq/worktrees/j1/.env .hq/worktrees/j1/id_rsa .hq/worktrees/j1/dist/bundle.bin
W commit --id j1 >/dev/null 2>&1; s=$(st j1)
[ "$(jv "$s" state)" = done ] && intree j1 src/feature.txt && ! intree j1 node_modules/pkg/index.js && jv "$s" commit.files | grep -q 'build-report.tmp' \
  && ok "F3 处理掉被拦文件后重试成功；未传归属时提交了哪些文件在状态里看得出来" || bad "F3 重试" "$s"
# 传了归属：只提交归属内的；归属外的（临时报告、缓存、.env、被改的无关文件）留在 worktree 并列进状态
ws owned <<'EOF'
mkdir -p src docs .cache "src/dir with space" "src/中文"
echo "real change" > src/feature.txt; echo guide > docs/guide.md; echo other > docs/other.md
printf 'a\n' > "src/dir with space/a b.txt"; printf 'b\n' > "src/中文/文件.txt"; printf 'c\n' > "src/$(printf 'new\nline.txt')"
printf 'SECRET=1\n' > .env; echo tmp > .cache/session.json; echo dbg > debug.log; echo aux > build-report.tmp
echo drift >> tracked.txt
rm f
git add debug.log 2>/dev/null   # 没有沙箱的 worker 可能自己暂存了归属外的文件
EOF
run k1 owned --owns 'src/**' --owns docs/guide.md
s=$(st k1)
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" commit.result)" = committed ] && intree k1 src/feature.txt && intree k1 docs/guide.md && intree k1 "src/dir with space/a b.txt" && intree k1 "src/中文/文件.txt" && intree k1 "src/$(printf 'new\nline.txt')" \
  && ok "F3 传了 --owns：归属内的文件（含空格、中文、换行文件名）提交到 hq/<id>" || bad "F3 归属内提交" "$s"
! intree k1 .env && ! intree k1 debug.log && ! intree k1 build-report.tmp && ! intree k1 .cache/session.json && ! intree k1 docs/other.md \
  && [ "$(git show hq/k1:tracked.txt)" = keep ] && intree k1 f \
  && ok "F3 (C-04/AG-18) 归属外的改动（临时报告、缓存、.env、被改和被删的无关文件）不进 hq/<id>" || bad "F3 归属外进了分支" "$(git show --stat --format=%s hq/k1 | tr '\n' ';')"
u=$(jv "$s" commit.unowned)
for p in '".env"' '"debug.log"' '"build-report.tmp"' '".cache/session.json"' '"docs/other.md"' '"tracked.txt"' '"f"'; do echo "$u" | grep -qF "$p" || { u="MISSING $p in $u"; break; }; done
case $u in MISSING*) bad "F3 归属外清单" "$u";; *) [ "$(jv "$s" commit.unowned_n)" = 7 ] && [ "$(jv "$s" commit.owns_filtered)" = true ] && [ -f .hq/worktrees/k1/debug.log ] && ok "F3 归属外没提交的路径列进状态（commit.unowned），文件仍留在 worktree" || bad "F3 归属外清单" "$s";; esac
[ "$(jv "$s" commit.unowned_tracked)" = '["f", "tracked.txt"]' ] && jv "$s" commit.detail | grep -q '已跟踪' \
  && ok "F3 归属外被改动或删除的已跟踪文件单列（commit.unowned_tracked）：越界改动和临时文件分得开" || bad "F3 越界改动单列" "$s"
# 归属内出现密钥类文件名或超过大小阈值：整次拦下
ws owned_secret <<'EOF'
mkdir -p src; echo ok > src/a.txt; printf -- '-----BEGIN PRIVATE KEY-----\n' > src/server.pem
EOF
run k2 owned_secret --owns src
s=$(st k2)
[ "$(jv "$s" state)" = commit_blocked ] && [ "$(ahead k2)" = 0 ] && jv "$s" commit.blocked | grep -q 'src/server.pem' && ok "F3 归属内的密钥类文件名：拦下整次代提交（字面目录 --owns src 也算归属）" || bad "F3 归属内密钥" "$s"
# 主会话核对后可以点名放行（如测试夹具里的证书）
W commit --id k2 --allow src/server.pem >/dev/null 2>&1; s=$(st k2)
[ "$(jv "$s" state)" = done ] && intree k2 src/server.pem && intree k2 src/a.txt && ok "F3 commit --allow <路径>：核对后点名放行被拦的文件" || bad "F3 --allow" "$s"
ws owned_big <<'EOF'
mkdir -p src; echo ok > src/a.txt; python3 -c 'open("src/blob.bin","wb").truncate(2*1024*1024)'
EOF
HQ_COMMIT_MAX_MB=1 run k3 owned_big --owns src
s=$(st k3)
[ "$(jv "$s" state)" = commit_blocked ] && jv "$s" commit.blocked | grep -q 'src/blob.bin' && ok "F3 大小阈值可用 HQ_COMMIT_MAX_MB 调整（1MB 阈值拦下 2MB 文件）" || bad "F3 阈值" "$s"
run k4 owned_big --owns src
s=$(st k4)
[ "$(jv "$s" state)" = done ] && intree k4 src/blob.bin && ok "F3 默认阈值（10MB）以内的文件照常提交" || bad "F3 默认阈值" "$s"
ws owned_huge <<'EOF'
mkdir -p src; python3 -c 'open("src/huge.bin","wb").truncate(11*1024*1024)'
EOF
run k7 owned_huge --owns src
s=$(st k7)
[ "$(jv "$s" state)" = commit_blocked ] && jv "$s" commit.blocked | grep -q '11.0 MB' && ok "F3 默认阈值：超过 10MB 的文件被拦，原因里写明大小" || bad "F3 默认阈值拦截" "$s"
HQ_COMMIT_MAX_MB=0 W commit --id k7 >/dev/null 2>&1; s=$(st k7)
[ "$(jv "$s" state)" = done ] && intree k7 src/huge.bin && ok "F3 HQ_COMMIT_MAX_MB=0 关掉大小阈值" || bad "F3 阈值为 0" "$s"
# 示例/公钥类文件名不算密钥；已跟踪文件的修改不按文件名拦
ws names <<'EOF'
mkdir -p src; echo A=1 > src/.env.example; echo ssh-ed25519 AAAA > src/id_ed25519.pub; echo B=2 >> tracked.env
EOF
echo B=1 > tracked.env; git add tracked.env; git commit -qm "tracked env"; BASE=$(git rev-parse HEAD)
run k5 names
s=$(st k5)
[ "$(jv "$s" state)" = done ] && intree k5 src/.env.example && intree k5 src/id_ed25519.pub && [ "$(git show hq/k5:tracked.env | wc -l | tr -d ' ')" = 2 ] && ok "F3 .env.example、*.pub 不拦；已跟踪文件的修改不按文件名拦" || bad "F3 名单误伤" "$s"
# 归属写法：字面路径里的 [ ] 不当通配符；**/ 开头的写法能匹配
ws globs <<'EOF'
mkdir -p "app/[slug]" pkg/a/b; echo p > "app/[slug]/page.tsx"; echo s > app/s; echo r > pkg/a/b/README.md; echo r > README.md; echo n > pkg/a/notes.txt
EOF
run k6 globs --owns 'app/[slug]/page.tsx' --owns '**/README.md'
s=$(st k6)
intree k6 "app/[slug]/page.tsx" && intree k6 pkg/a/b/README.md && intree k6 README.md && ! intree k6 app/s && ! intree k6 pkg/a/notes.txt \
  && ok "F3 归属写法：[slug] 按字面路径匹配，**/README.md 匹配任意层级" || bad "F3 归属写法" "$s"
# worker 用 git mv 暂存了改名，且用户配置开着改名检测：新旧两个路径都要落进提交（不把改名记录读错）
newrepo f3r
mkdir src; echo a > src/a.txt; git add src; git commit -qm src; BASE=$(git rev-parse HEAD)
git config diff.renames true; git config status.renames true
ws mv <<'EOF'
git mv src/a.txt src/b.txt
EOF
run m1 mv --owns src
s=$(st m1)
[ "$(jv "$s" state)" = done ] && intree m1 src/b.txt && ! intree m1 src/a.txt && [ -z "$(git --git-dir="$(cat .hq/workers/m1/gitdir)" --work-tree=.hq/worktrees/m1 status --porcelain)" ] \
  && ok "F3 worker 暂存的改名（用户开着改名检测）：新路径和旧路径的删除都提交" || bad "F3 改名" "$s"
# 非法归属：绝对路径、含 .. -> 退出码 2，什么都不建
for o in /etc/passwd ../x 'a/../../b' ''; do
  W start --id kx --cli codex --model m --brief "$B" --owns "$o" >/dev/null 2>"$R/kx.err"; rc=$?
  [ $rc -eq 2 ] && [ ! -e .hq/worktrees/kx ] && [ ! -e .hq/workers/kx ] && grep -q '相对路径' "$R/kx.err" && ok "F3 非法 --owns '$o' -> 退出码 2 并说明原因，什么都不建" || bad "F3 非法 --owns '$o'" "rc=$rc $(head -1 "$R/kx.err")"
done

# ---------------------------------------------------------------- F5 --env-file 按数据解析（AG-18、C-02）
newrepo f5
envdump='for k in ANTHROPIC_BASE_URL MY_NOTE QUOTED SINGLE SUBST BT EXPORTED EMPTY GIT_AUTHOR_NAME commit; do eval "v=\${$k-__unset__}"; printf "%s=[%s]\n" "$k" "$v"; done > "$OUT"; echo change > result.txt'
printf 'OUT="%s"\n%s\n' "$R/env.txt" "$envdump" > "$R/dump.sh"
mkenv() { printf '%s\n' "$2" > "$R/$1.env"; chmod 600 "$R/$1.env"; }
C() { local id=$1 env=$2; shift 2; FAKE_SCRIPT="$R/dump.sh" W start --id "$id" --cli claude --model m --brief "$B" --env-file "$R/$env.env" "$@" > "$R/$id.start" 2> "$R/$id.err"; local rc=$?; [ $rc -eq 0 ] && wait_end "$id"; return $rc; }
# A) 文件里夹了一条命令：旧代码当脚本执行。现在不是 KEY=VALUE 的行直接拒绝，命令不执行
mkenv a "ANTHROPIC_BASE_URL=https://x.example/anthropic
touch '$R/EXECUTED_FROM_ENV_FILE'"
C va a; rc=$?
[ ! -e "$R/EXECUTED_FROM_ENV_FILE" ] && ok "F5 (C-02/AG-18) env 文件里的命令不被执行" || bad "F5 env 文件被当脚本执行" "marker exists"
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/va ] && [ ! -e .hq/workers/va ] && grep -q '第 2 行' "$R/va.err" && ! grep -q 'EXECUTED_FROM_ENV_FILE' "$R/va.err" \
  && ok "F5 不是 KEY=VALUE 的行：start 退出码 2，报行号、不回显内容，什么都不建" || bad "F5 非法行" "rc=$rc $(cat "$R/va.err")"
# B) 值按字面传给 CLI：$、\$(…)、反引号、空格都不被 shell 改写或执行；引号去一层；与脚本内部变量同名不影响脚本
mkenv b "# 注释行和空行跳过

ANTHROPIC_BASE_URL=https://x.example/p\$ass/v1
MY_NOTE=hello world
QUOTED=\"a b \$HOME\"
SINGLE='lit \$x \`id\`'
SUBST=\$(touch $R/SUBST_RAN)
BT=\`touch $R/BT_RAN\`
export EXPORTED=yes
EMPTY=
GIT_AUTHOR_NAME=from-env-file
commit=0
ec=7
d=/nonexistent/hq-dir
wt=/nonexistent/hq-wt
brief=/nonexistent/hq-brief"
C vb b; rc=$?
s=$(st vb)
e=$(cat "$R/env.txt" 2>/dev/null)
chk() { echo "$e" | grep -qxF "$1" || { miss="$miss | $1"; }; }
miss=""
chk 'ANTHROPIC_BASE_URL=[https://x.example/p$ass/v1]'; chk 'MY_NOTE=[hello world]'; chk 'QUOTED=[a b $HOME]'; chk 'SINGLE=[lit $x `id`]'
chk "SUBST=[\$(touch $R/SUBST_RAN)]"; chk "BT=[\`touch $R/BT_RAN\`]"; chk 'EXPORTED=[yes]'; chk 'EMPTY=[]'; chk 'GIT_AUTHOR_NAME=[from-env-file]'; chk 'commit=[0]'
[ $rc -eq 0 ] && [ -z "$miss" ] && ok "F5 (C-02) 值按字面传给 CLI：\$ 不展开、带空格的值可用、引号去一层、export 前缀可用" || bad "F5 值被改写" "rc=$rc miss:$miss got: $(echo "$e" | tr '\n' ';') log: $(cat .hq/workers/vb/log 2>/dev/null | head -3)"
[ ! -e "$R/SUBST_RAN" ] && [ ! -e "$R/BT_RAN" ] && ok "F5 值里的 \$(…) 和反引号不被执行" || bad "F5 命令替换被执行" "marker exists"
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" exit_code)" = 0 ] && [ "$(jv "$s" commit.result)" = committed ] && intree vb result.txt \
  && ok "F5 (C-02) 与脚本内部变量同名（commit、ec、d、wt、brief）不改变脚本行为：照常记录状态并代提交" || bad "F5 内部变量被改" "$s"
mkenv e 'ANTHROPIC_BASE_URL=https://x.example/anthropic
GIT_AUTHOR_NAME=from-env-file'
C ve e
[ "$(ahead ve)" = 1 ] && [ "$(git log -1 --format=%an hq/ve 2>/dev/null)" = t ] && grep -qxF 'GIT_AUTHOR_NAME=[from-env-file]' "$R/env.txt" \
  && ok "F5 (C-02) env 文件的变量只进 CLI 进程，不进代提交的 git（作者仍是仓库身份）" || bad "F5 变量漏进代提交" "ahead=$(ahead ve) author=$(git log -1 --format=%an hq/ve 2>&1)"
! grep -rq 'from-env-file' .hq/workers/vb/cmd .hq/workers/vb/log "$R/vb.start" && ok "F5 值不写进 cmd、log 和 start 输出" || bad "F5 值泄露" "$(cat .hq/workers/vb/cmd)"
jv "$(cat "$R/vb.start")" notes | grep -q '字面' && ok "F5 值里有 \$ 或反引号时 notes 提醒按字面值处理（不回显值）" || bad "F5 字面提醒" "$(cat "$R/vb.start")"
# C) 键名非法、没有等号：拒绝
mkenv c 'ANTHROPIC_BASE_URL=https://x.example/anthropic
BAD KEY=1'
C vc c; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/workers/vc ] && ok "F5 键名非法 -> 退出码 2" || bad "F5 键名非法" "rc=$rc"

# ---------------------------------------------------------------- F6 无沙箱后端默认拒绝，按项目授权（CX-15、AG-24）
newrepo f6
export KIMI_CODE_HOME="$R/kimihome"      # 假 kimi 会往这里写会话文件，别落到真实的 ~/.kimi-code
for c in opencode cursor kimi; do
  W start --id "u-$c" --cli "$c" --model p/m --brief "$B" > "$R/u-$c.out" 2> "$R/u-$c.err"; rc=$?
  [ $rc -eq 2 ] && [ ! -e ".hq/worktrees/u-$c" ] && [ ! -e ".hq/workers/u-$c" ] && ! git show-ref --verify --quiet "refs/heads/hq/u-$c" \
    && ok "F6 (CX-15) $c 的 workspace-write 实际没有沙箱：没有本项目的授权记录时默认拒绝（退出码 2，什么都不建）" || bad "F6 $c 默认拒绝" "rc=$rc $(cat "$R/u-$c.out")"
  grep -q 'danger-full-access' "$R/u-$c.err" && grep -qF "allow-unsandboxed --cli $c --sandbox workspace-write" "$R/u-$c.err" \
    && ok "F6 $c 的拒绝信息给出实际权限和授权命令" || bad "F6 $c 拒绝信息" "$(cat "$R/u-$c.err")"
done
# 有沙箱的后端不需要授权；opencode/cursor 的 read-only、显式的 danger-full-access 也不需要
W start --id s-codex --cli codex --model m --brief "$B" > "$R/s-codex.out" 2>/dev/null; rc=$?; wait_end s-codex
[ $rc -eq 0 ] && [ "$(jv "$(cat "$R/s-codex.out")" sandbox.actual)" = workspace-write ] && [ "$(jv "$(cat "$R/s-codex.out")" sandbox.enforced)" = true ] && [ "$(jv "$(st s-codex)" sandbox.requested)" = workspace-write ] \
  && ok "F6 有沙箱的后端（codex）不需要授权；start 和 status 输出请求档位与实际权限" || bad "F6 codex" "rc=$rc $(cat "$R/s-codex.out")"
for c in opencode cursor; do
  W start --id "r-$c" --cli "$c" --model p/m --brief "$B" --sandbox read-only >/dev/null 2>&1; rc=$?; wait_end "r-$c"
  [ $rc -eq 0 ] && [ "$(state "r-$c")" = done ] && ok "F6 $c 的 read-only 实际只读，不需要授权" || bad "F6 $c read-only" "rc=$rc"
done
W start --id d-kimi --cli kimi --model m --brief "$B" --sandbox danger-full-access --allow-dangerous >/dev/null 2>&1; rc=$?; wait_end d-kimi
[ $rc -eq 0 ] && ok "F6 明确请求 danger-full-access（--allow-dangerous）时实际权限不比请求的宽，不需要另行授权" || bad "F6 kimi danger" "rc=$rc"
# 按项目授权：一条命令写入，记录后端、档位、实际权限和时间；之后本项目不再拦
out=$(W allow-unsandboxed --cli kimi 2>"$R/allow.err"); rc=$?
rec=$(git config --local --get hq-unsandboxed.kimi.workspace-write)
[ $rc -eq 0 ] && echo "$rec" | grep -Eq '^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z danger-full-access$' && [ "$(jv "$out" cli)" = kimi ] && [ "$(jv "$out" sandbox)" = workspace-write ] && [ "$(jv "$out" actual)" = danger-full-access ] \
  && ok "F6 allow-unsandboxed 把授权记进本项目（后端、档位、实际权限、时间）" || bad "F6 授权记录" "rc=$rc rec=[$rec] $out"
ws touch_main <<EOF
echo change > result.txt
echo changed-by-worker > "$R/repo/tracked.txt"
EOF
echo user-change > tracked.txt      # 主工作区里本来就脏的文件：状态文本前后都是 " M tracked.txt"
FAKE_SCRIPT="$R/touch_main.sh" W start --id k-ok --cli kimi --model m --brief "$B" > "$R/k-ok.out" 2> "$R/k-ok.err"; rc=$?; wait_end k-ok
s=$(st k-ok)
[ $rc -eq 0 ] && [ "$(jv "$s" state)" = done ] && [ "$(jv "$s" sandbox.actual)" = danger-full-access ] && [ "$(jv "$s" sandbox.enforced)" = false ] && [ "$(jv "$s" sandbox.authorized_at)" = "${rec%% *}" ] \
  && ok "F6 授权后 kimi 的 workspace-write 可以启动；状态如实写明实际权限和授权时间" || bad "F6 授权后启动" "rc=$rc $s $(cat "$R/k-ok.err")"
[ "$(jv "$s" main_workspace.changed)" = true ] && jv "$s" main_workspace.paths | grep -q '"tracked.txt"' \
  && ok "F6 (CX-15) 无沙箱 worker 改了主工作区里本来就脏的文件：按内容比较能报出来（状态文本前后相同）" || bad "F6 已脏文件内容变化" "$s"
git checkout -q -- tracked.txt
ws write <<'EOF'
echo change > result.txt
EOF
echo user-change > tracked.txt
FAKE_SCRIPT="$R/write.sh" W start --id k-clean --cli kimi --model m --brief "$B" >/dev/null 2>&1; wait_end k-clean
s=$(st k-clean)
[ "$(jv "$s" main_workspace.changed)" = false ] && ok "F6 主工作区没被动过（脏文件内容不变）：main_workspace.changed=false" || bad "F6 主工作区未变" "$s"
git checkout -q -- tracked.txt
[ "$(jv "$(st s-codex)" main_workspace)" = null ] && ok "F6 有沙箱的 worker 不做主工作区核对（main_workspace 为 null）" || bad "F6 codex main_workspace" "$(st s-codex)"
# 授权按后端和档位区分，不同项目互不继承，全局 git 配置不算授权
W start --id u2-opencode --cli opencode --model p/m --brief "$B" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && ok "F6 授权只对被授权的后端有效（授权 kimi 不放行 opencode）" || bad "F6 授权范围" "rc=$rc"
proj1="$R/repo"
newrepo f6b
W start --id k-other --cli kimi --model m --brief "$B" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/workers/k-other ] && ok "F6 授权按项目保存：另一个项目不继承" || bad "F6 跨项目" "rc=$rc"
printf '[hq-unsandboxed "kimi"]\n\tworkspace-write = 2026-01-01T00:00:00Z danger-full-access\n' > "$R/global.gitconfig"
GIT_CONFIG_GLOBAL="$R/global.gitconfig" W start --id k-global --cli kimi --model m --brief "$B" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && ok "F6 全局 git 配置里的同名项不算授权（不是全局开关）" || bad "F6 全局配置" "rc=$rc"
cd "$proj1" || exit 1; R=$(dirname "$proj1"); B="$R/brief.md"
# 记录里授权的实际权限比后端现在声明的窄（后端后来变宽了）：要重新授权
git config --local hq-unsandboxed.opencode.workspace-write "2026-01-01T00:00:00Z workspace-write"
W start --id o-narrow --cli opencode --model p/m --brief "$B" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/workers/o-narrow ] && ok "F6 授权记录里的实际权限比现在的窄：不放行，要重新授权" || bad "F6 记录过窄" "rc=$rc"
git config --local --unset hq-unsandboxed.opencode.workspace-write
# 撤销
out=$(W revoke-unsandboxed --cli kimi 2>&1); rc=$?
W start --id k-revoked --cli kimi --model m --brief "$B" >/dev/null 2>&1; rc2=$?
[ $rc -eq 0 ] && [ $rc2 -eq 2 ] && [ -z "$(git config --local --get hq-unsandboxed.kimi.workspace-write)" ] && ok "F6 revoke-unsandboxed 撤销后重新默认拒绝" || bad "F6 撤销" "rc=$rc rc2=$rc2 $out"
# 有沙箱的后端不写授权记录；参数非法
out=$(W allow-unsandboxed --cli codex 2>&1); rc=$?
[ $rc -eq 0 ] && [ -z "$(git config --local --get-regexp '^hq-unsandboxed\.codex\.' 2>/dev/null)" ] && echo "$out" | grep -q '不需要' && ok "F6 对有沙箱的后端 allow-unsandboxed 不写记录，说明不需要授权" || bad "F6 codex 授权" "rc=$rc $out"
W allow-unsandboxed --cli nope >/dev/null 2>&1; rc=$?; [ $rc -eq 2 ] && ok "F6 allow-unsandboxed 未知后端 -> 退出码 2" || bad "F6 未知后端" "rc=$rc"
W allow-unsandboxed >/dev/null 2>&1; rc=$?; [ $rc -eq 2 ] && ok "F6 allow-unsandboxed 缺 --cli -> 退出码 2" || bad "F6 缺 --cli" "rc=$rc"
unset KIMI_CODE_HOME
# 每个后端都对三档声明了实际隔离能力（be_isolation），取值合法；不会比请求的档位更严以外的含糊值
missing=""
for f in "$HERE"/skills/hq/scripts/backends/*.sh; do
  for sb in read-only workspace-write danger-full-access; do
    v=$( ( . "$f"; SANDBOX=$sb; declare -F be_isolation >/dev/null 2>&1 && be_isolation ) 2>/dev/null )
    case ${v%% *} in read-only|workspace-write|danger-full-access) [ "${v#* }" != "$v" ] || missing="$missing $(basename "$f"):$sb(无说明)";; *) missing="$missing $(basename "$f"):$sb";; esac
  done
done
[ -z "$missing" ] && ok "F6 每个后端都对三个档位声明了实际隔离能力（档位 + 说明）" || bad "F6 后端声明缺失" "$missing"
decl() { ( . "$HERE/skills/hq/scripts/backends/$1.sh"; SANDBOX=$2; be_isolation ) 2>/dev/null | cut -d' ' -f1; }
[ "$(decl opencode workspace-write)" = danger-full-access ] && [ "$(decl cursor workspace-write)" = danger-full-access ] && [ "$(decl kimi workspace-write)" = danger-full-access ] \
  && [ "$(decl codex workspace-write)" = workspace-write ] && [ "$(decl dsh workspace-write)" = workspace-write ] && [ "$(decl antigravity workspace-write)" = workspace-write ] && [ "$(decl claude workspace-write)" = workspace-write ] \
  && ok "F6 声明值：opencode/cursor/kimi 的 workspace-write 实际是 danger-full-access，其余四个是 workspace-write" || bad "F6 声明值" "$(for c in opencode cursor kimi codex dsh antigravity claude; do printf '%s=%s ' $c "$(decl $c workspace-write)"; done)"
# 没有声明的后端按无沙箱处理（新后端忘了声明不会被默认放行）
mkdir -p "$R/scripts/backends"; cp "$SCRIPT" "$R/scripts/"; cp "$HERE"/skills/hq/scripts/backends/* "$R/scripts/backends/"
printf 'be_argv() { argv=(codex exec -m "$MODEL" -s "$SANDBOX" --json -); STDIN_SRC=brief; }\nbe_usage() { echo "{\\"tokens\\":null,\\"cost_usd\\":null,\\"source\\":null}"; }\n' > "$R/scripts/backends/undeclared.sh"
bash "$R/scripts/cli-worker.sh" start --id und --cli undeclared --model m --brief "$B" > /dev/null 2> "$R/und.err"; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/workers/und ] && grep -q 'danger-full-access' "$R/und.err" && ok "F6 没有声明隔离能力的后端按无沙箱处理：默认拒绝" || bad "F6 未声明后端" "rc=$rc $(cat "$R/und.err")"

echo "----"
echo "SUMMARY: $pass passed, $fail failed"
[ $fail -eq 0 ]
