#!/usr/bin/env bash
# runs-persist.sh 自测：用本地 bare 仓库模拟远程，覆盖 branch / commit / fetch 和各失败分支。
SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/skills/hq/scripts/runs-persist.sh"
pass=0; fail=0
ok()  { echo "PASS: $1"; pass=$((pass+1)); }
bad() { echo "FAIL: $1 ($2)"; fail=$((fail+1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "want [$3] got [$2]"; fi; }

T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
export GIT_CONFIG_GLOBAL=$T/gitconfig GIT_CONFIG_NOSYSTEM=1
git config --global init.defaultBranch main
git init -q --bare "$T/remote.git"
mk() {  # mk 目录：克隆并建一个有 main 提交、忽略 .hq/ 的工作仓库
  git clone -q "$T/remote.git" "$1" 2>/dev/null
  ( cd "$1" && git config user.email t@t && git config user.name t
    if ! git rev-parse -q --verify origin/main >/dev/null; then
      echo ".hq/" >.gitignore && git add .gitignore && git commit -qm init && git push -q origin main
    else git checkout -q main; fi
    mkdir -p .hq/runs )
}
run() { ( cd "$1" && shift && bash "$SCRIPT" "$@" ); }

mk "$T/a"; mk "$T/b"

# 1. 没有记录
run "$T/a" save branch >/dev/null 2>&1; check "无记录时退出码 4" $? 4

# 2. 首次保存到专用分支
echo '{"type":"run","run_id":"r1"}' >"$T/a/.hq/runs/r1.jsonl"
: >"$T/a/.hq/runs/empty.jsonl"
out=$(run "$T/a" save branch); rc=$?
check "首次保存退出码 0" $rc 0
case $out in SAVED*pushed=yes*) ok "首次保存输出 SAVED";; *) bad "首次保存输出" "$out";; esac
files=$(git --git-dir="$T/remote.git" ls-tree -r --name-only hq/runs | tr '\n' ' ')
check "远程分支内容（跳过空文件，带 README）" "$files" "README.md runs/r1.jsonl "
check "工作区干净、仍在 main" "$(cd "$T/a" && git status --porcelain)|$(cd "$T/a" && git branch --show-current)" "|main"
check "main 没有被改动" "$(git --git-dir="$T/remote.git" log --oneline main | wc -l | tr -d ' ')" 1

# 3. 无变化
out=$(run "$T/a" save branch); check "重复保存为 NOCHANGE" "${out%% *}" NOCHANGE

# 4. 另一个会话保存不同的 run，再由 a 追加：两边记录都保留
echo '{"type":"run","run_id":"r2"}' >"$T/b/.hq/runs/r2.jsonl"
run "$T/b" save branch >/dev/null; check "b 保存退出码 0" $? 0
echo '{"type":"task","run_id":"r1","task_id":"t1"}' >>"$T/a/.hq/runs/r1.jsonl"
run "$T/a" save branch >/dev/null; check "a 追加保存退出码 0" $? 0
files=$(git --git-dir="$T/remote.git" ls-tree -r --name-only hq/runs runs/ | tr '\n' ' ')
check "并发保存后两个 run 都在" "$files" "runs/r1.jsonl runs/r2.jsonl "
check "r1 是最新内容" "$(git --git-dir="$T/remote.git" show hq/runs:runs/r1.jsonl | wc -l | tr -d ' ')" 2
git --git-dir="$T/remote.git" merge-base --is-ancestor "$(cd "$T/b" && git rev-parse hq/runs)" hq/runs
check "历史只追加（b 的提交是祖先）" $? 0

# 5. fetch 取回
out=$(run "$T/b" fetch); rc=$?
check "fetch 退出码 0" $rc 0
check "fetch 文件数" "$(ls "$T/b/.hq/runs-archive" | tr '\n' ' ')" "r1.jsonl r2.jsonl "
check "fetch 内容是最新的" "$(wc -l <"$T/b/.hq/runs-archive/r1.jsonl" | tr -d ' ')" 2
run "$T/b" fetch --branch nope >/dev/null 2>&1; check "分支不存在时 fetch 退出码 4" $? 4

# 6. 推送失败：本地 ref 已更新，退出码 3
mk "$T/c"; ( cd "$T/c" && git remote set-url origin "$T/missing.git" )
echo '{"type":"run","run_id":"r3"}' >"$T/c/.hq/runs/r3.jsonl"
out=$(run "$T/c" save branch 2>/dev/null); rc=$?
check "推送失败退出码 3" $rc 3
case $out in PUSH_FAILED*) ok "推送失败输出 PUSH_FAILED";; *) bad "推送失败输出" "$out";; esac
check "推送失败时本地分支已有记录" "$(cd "$T/c" && git show hq/runs:runs/r3.jsonl)" '{"type":"run","run_id":"r3"}'

# 7. commit 模式：只提交运行记录，不带上其他已暂存的改动，不推送
( cd "$T/c" && echo x >other.txt && git add other.txt )
out=$(run "$T/c" save commit); rc=$?
check "commit 模式退出码 0" $rc 0
check "commit 只含运行记录" "$(cd "$T/c" && git show --name-only --format= HEAD | tr '\n' ' ')" ".hq/runs/r3.jsonl "
check "其他暂存改动保留" "$(cd "$T/c" && git diff --cached --name-only)" "other.txt"
out=$(run "$T/c" save commit); check "commit 模式重复为 NOCHANGE" "${out%% *}" NOCHANGE

# 8. 参数和环境错误
run "$T/a" save nope >/dev/null 2>&1; check "非法模式退出码 2" $? 2
run "$T/a" bogus >/dev/null 2>&1; check "非法命令退出码 2" $? 2
( cd "$T" && bash "$SCRIPT" fetch >/dev/null 2>&1 ); check "不在仓库里退出码 1" $? 1

# 9. F12 禁推：--no-push 或 HQ_NO_PUSH 时远程零写入（ref 和对象都不变），记录只写本地分支，退出码 0
snap() { ( cd "$T/remote.git" && git for-each-ref --format='%(refname) %(objectname)' && find objects -type f | sort ) | cksum; }
mk "$T/d"
echo '{"type":"run","run_id":"r4"}' >"$T/d/.hq/runs/r4.jsonl"
before=$(snap)
out=$(run "$T/d" save branch --no-push); rc=$?
check "--no-push 退出码 0" $rc 0
case $out in SAVED*pushed=no*) ok "--no-push 输出 SAVED pushed=no";; *) bad "--no-push 输出" "$out";; esac
check "--no-push 远程没有任何写入" "$(snap)" "$before"
check "--no-push 记录写进本地分支" "$(cd "$T/d" && git show hq/runs:runs/r4.jsonl 2>&1)" '{"type":"run","run_id":"r4"}'
echo '{"type":"task","run_id":"r4","task_id":"t1"}' >>"$T/d/.hq/runs/r4.jsonl"
out=$(cd "$T/d" && HQ_NO_PUSH=1 bash "$SCRIPT" save branch); rc=$?
check "HQ_NO_PUSH=1 退出码 0" $rc 0
case $out in SAVED*pushed=no*) ok "HQ_NO_PUSH=1 输出 pushed=no";; *) bad "HQ_NO_PUSH=1 输出" "$out";; esac
check "HQ_NO_PUSH=1 远程没有任何写入" "$(snap)" "$before"
check "HQ_NO_PUSH=1 本地分支是最新内容" "$(cd "$T/d" && git show hq/runs:runs/r4.jsonl | wc -l | tr -d ' ')" 2
( cd "$T/d" && git remote remove origin )   # 没有远程时禁推也算成功，不报 PUSH_FAILED
echo '{"type":"run","run_id":"r5"}' >"$T/d/.hq/runs/r5.jsonl"
out=$(run "$T/d" save branch --no-push); check "无远程时 --no-push 退出码 0" $? 0
case $out in SAVED*pushed=no*) ok "无远程时 --no-push 输出 pushed=no";; *) bad "无远程时 --no-push 输出" "$out";; esac
out=$(run "$T/d" save commit --no-push); rc=$?
check "save commit --no-push 退出码 0" $rc 0
case $out in SAVED*mode=commit*pushed=no*) ok "save commit --no-push 只做本地提交";; *) bad "save commit --no-push" "$out";; esac
mk "$T/e"; echo '{"type":"run","run_id":"r6"}' >"$T/e/.hq/runs/r6.jsonl"
out=$(cd "$T/e" && HQ_NO_PUSH=0 bash "$SCRIPT" save branch); rc=$?
check "HQ_NO_PUSH=0 照常推送" "$rc|$(git --git-dir="$T/remote.git" show hq/runs:runs/r6.jsonl 2>&1)" '0|{"type":"run","run_id":"r6"}'

# 10. F12 推送失败：记录留在本地分支，保存方式不变；提示不得建议改 PLAYBOOK 或改用 commit 模式，要改先问用户
mk "$T/f"; ( cd "$T/f" && git remote set-url origin "$T/missing.git" )
echo '{"type":"run","run_id":"r7"}' >"$T/f/.hq/runs/r7.jsonl"
out=$(run "$T/f" save branch 2>"$T/f.err"); rc=$?
check "推送失败仍是退出码 3" $rc 3
case $out in PUSH_FAILED*saved_local=yes*) ok "推送失败输出写明本地已保存";; *) bad "推送失败输出 saved_local" "$out";; esac
err=$(cat "$T/f.err")
case $err in *PLAYBOOK*先问用户*) ok "推送失败提示：不改 PLAYBOOK，要改先问用户";; *) bad "推送失败提示" "$err";; esac
use=$(bash "$SCRIPT" 2>&1)
case $use in *"改用 commit 模式"*) bad "用法说明不再建议推送失败就改用 commit 模式" "$use";; *--no-push*) ok "用法说明含 --no-push、不建议改用 commit 模式";; *) bad "用法说明缺 --no-push" "$use";; esac

# 以下是 F10（运行记录保存）的回归用例；每个用例用自己的远程，互不影响
newremote() { rm -rf "$T/$1.git"; git init -q --bare "$T/$1.git"; }
mkr() {  # mkr 远程名 目录：克隆指定远程并建工作仓库（同 mk）
  git clone -q "$T/$1.git" "$2" 2>/dev/null
  ( cd "$2" && git config user.email t@t && git config user.name t
    if ! git rev-parse -q --verify origin/main >/dev/null; then
      echo ".hq/" >.gitignore && git add .gitignore && git commit -qm init && git push -q origin main
    else git checkout -q main; fi
    mkdir -p .hq/runs )
}
rshow() { git --git-dir="$T/$1.git" show "hq/runs:runs/$2" 2>&1; }

# 11. AG-D05 身份：有邮箱没姓名（容器里常见）、禁止猜测时只配了一半，都要能保存；身份给全时照用
newremote id; mkr id "$T/i1"
( cd "$T/i1" && git config user.name "" )
echo '{"type":"run","run_id":"i1"}' >"$T/i1/.hq/runs/i1.jsonl"
out=$(run "$T/i1" save branch 2>&1); rc=$?
check "AG-D05 姓名为空时 save branch 退出码 0" $rc 0
check "AG-D05 姓名为空时用兜底身份提交" "$(git --git-dir="$T/id.git" log -1 --format='%an <%ae>|%cn' hq/runs 2>&1)" "hq-orchestrator <hq@localhost>|hq-orchestrator"
( cd "$T/i1" && git config --unset user.name; git config user.useConfigOnly true )
echo '{"type":"run","run_id":"i2"}' >"$T/i1/.hq/runs/i2.jsonl"
run "$T/i1" save branch >/dev/null 2>&1; check "AG-D05 useConfigOnly 且缺姓名时 save branch 退出码 0" $? 0
( cd "$T/i1" && git config --unset user.useConfigOnly; git config user.name "" )
out=$(run "$T/i1" save commit 2>&1); rc=$?
check "AG-D05 姓名为空时 save commit 退出码 0" $rc 0
check "AG-D05 save commit 用兜底身份" "$(cd "$T/i1" && git log -1 --format='%an <%ae>')" "hq-orchestrator <hq@localhost>"
mkr id "$T/i2"; ( cd "$T/i2" && git config user.name "某人" && git config user.email "mou@example.com" )
echo '{"type":"run","run_id":"i3"}' >"$T/i2/.hq/runs/i3.jsonl"
run "$T/i2" save branch >/dev/null 2>&1
check "AG-D05 姓名邮箱都配了就用用户自己的身份" "$(git --git-dir="$T/id.git" log -1 --format='%an <%ae>' hq/runs)" "某人 <mou@example.com>"
mkr id "$T/i3"; ( cd "$T/i3" && git config --unset user.name; git config --unset user.email )
echo '{"type":"run","run_id":"i4"}' >"$T/i3/.hq/runs/i4.jsonl"
( cd "$T/i3" && GIT_AUTHOR_NAME=env GIT_AUTHOR_EMAIL=env@e GIT_COMMITTER_NAME=env GIT_COMMITTER_EMAIL=env@e bash "$SCRIPT" save branch >/dev/null 2>&1 )
check "AG-D05 环境变量给全的身份不被兜底身份顶掉" "$(git --git-dir="$T/id.git" log -1 --format='%an <%ae>' hq/runs)" "env <env@e>"

# 12. A-17 文件名含中文的记录：fetch 要取回来（git 默认会转义非 ASCII 路径）
newremote zh; mkr zh "$T/z1"
echo '{"type":"run","run_id":"20261201-1000-ascii"}' >"$T/z1/.hq/runs/20261201-1000-ascii.jsonl"
echo '{"type":"run","run_id":"20261201-1100-修复登录"}' >"$T/z1/.hq/runs/20261201-1100-修复登录.jsonl"
run "$T/z1" save branch >/dev/null 2>&1; check "A-17 含中文文件名的保存退出码 0" $? 0
mkr zh "$T/z2"; ( cd "$T/z2" && git config core.quotePath true )   # 显式用 git 的默认值：转义非 ASCII 路径
out=$(run "$T/z2" fetch); rc=$?
check "A-17 fetch 退出码 0" $rc 0
case $out in *files=2*) ok "A-17 fetch 计数含中文文件";; *) bad "A-17 fetch 计数" "$out";; esac
check "A-17 中文文件名的记录取回来了、内容对" "$(cat "$T/z2/.hq/runs-archive/20261201-1100-修复登录.jsonl" 2>&1)" '{"type":"run","run_id":"20261201-1100-修复登录"}'

# 13. A-18 两个会话用了同一个 run_id：后保存的不能整文件覆盖先保存的（分叉 → 退出码 5），本地文件不动；
#     同一次保存里不冲突的记录照常写进分支并推送
newremote cf; mkr cf "$T/c1"; mkr cf "$T/c2"
printf '%s\n' '{"type":"task","run_id":"20261201-a","task_id":"t1","title":"会话 A 的任务 1"}' '{"type":"run","run_id":"20261201-a","goal":"会话 A","tasks":1}' >"$T/c1/.hq/runs/20261201-a.jsonl"
run "$T/c1" save branch >/dev/null 2>&1; check "A-18 会话 A 保存退出码 0" $? 0
printf '%s\n' '{"type":"task","run_id":"20261201-a","task_id":"t1","title":"会话 B 的任务 1"}' '{"type":"run","run_id":"20261201-a","goal":"会话 B","tasks":1}' >"$T/c2/.hq/runs/20261201-a.jsonl"
echo '{"type":"run","run_id":"20261201-b"}' >"$T/c2/.hq/runs/20261201-b.jsonl"
out=$(run "$T/c2" save branch 2>"$T/c2.err"); rc=$?
check "A-18 同名分叉时退出码 5" $rc 5
case $out in SAVED*pushed=yes*conflicts=1*) ok "A-18 结果行：其余照常保存推送，带 conflicts=1";; *) bad "A-18 结果行" "$out";; esac
case $(cat "$T/c2.err") in *20261201-a.jsonl*先问用户*) ok "A-18 stderr 列出冲突文件并要求先问用户";; *) bad "A-18 stderr" "$(cat "$T/c2.err")";; esac
check "A-18 分支上仍是会话 A 的内容" "$(rshow cf 20261201-a.jsonl | grep -c '会话 A')" 2
check "A-18 不冲突的记录已推送" "$(rshow cf 20261201-b.jsonl)" '{"type":"run","run_id":"20261201-b"}'
check "A-18 会话 B 的本地文件不动" "$(grep -c '会话 B' "$T/c2/.hq/runs/20261201-a.jsonl")" 2
run "$T/c2" save branch >/dev/null 2>&1; check "A-18 冲突没解决时重跑仍是 5（不会因为分支已含对方版本就放行）" $? 5
check "A-18 重跑后分支上仍是会话 A 的内容" "$(rshow cf 20261201-a.jsonl | grep -c '会话 A')" 2
out=$(run "$T/c2" save branch --overwrite 20261201-a.jsonl 2>/dev/null); rc=$?
check "A-18 问过用户后 --overwrite 退出码 0" $rc 0
check "A-18 --overwrite 后分支上是本地版本" "$(rshow cf 20261201-a.jsonl | grep -c '会话 B')" 2
git --git-dir="$T/cf.git" log --format=%H hq/runs | while read -r c; do git --git-dir="$T/cf.git" show "$c:runs/20261201-a.jsonl" 2>/dev/null; done | grep -q '会话 A'
check "A-18 被覆盖的旧版本仍在分支历史里" $? 0
run "$T/c2" save branch --overwrite a/b.jsonl >/dev/null 2>&1; check "--overwrite 只收文件名（带 / 退出码 2）" $? 2
run "$T/c2" fetch --overwrite x.jsonl >/dev/null 2>&1; check "--overwrite 只用于 save branch（fetch 退出码 2）" $? 2

# 14. AG-22 本地是旧副本（只是分支上内容的开头）：不回退分支上较新的记录，退出码 0，标 kept_remote
newremote st; mkr st "$T/s1"; mkr st "$T/s2"
printf '%s\n' '{"type":"task","run_id":"r1","task_id":"t1"}' >"$T/s2/.hq/runs/r1.jsonl"
printf '%s\n' '{"type":"task","run_id":"r1","task_id":"t1"}' '{"type":"task","run_id":"r1","task_id":"t2","followups":[{"desc":"x","fixed_in":"r2"}]}' >"$T/s1/.hq/runs/r1.jsonl"
run "$T/s1" save branch >/dev/null 2>&1
out=$(run "$T/s2" save branch 2>/dev/null); rc=$?
check "AG-22 旧副本保存退出码 0" $rc 0
case $out in *kept_remote=1*) ok "AG-22 结果行标 kept_remote=1";; *) bad "AG-22 结果行" "$out";; esac
check "AG-22 分支上较新的记录没被旧副本盖掉" "$(rshow st r1.jsonl | wc -l | tr -d ' ')" 2
# 另一个会话在别人存的记录后面只追加了行：照常更新
cp "$T/s1/.hq/runs/r1.jsonl" "$T/s2/.hq/runs/r1.jsonl"; echo '{"type":"task","run_id":"r1","task_id":"t3"}' >>"$T/s2/.hq/runs/r1.jsonl"
run "$T/s2" save branch >/dev/null 2>&1; check "只追加了行时退出码 0" $? 0
check "只追加了行时分支更新到本地内容" "$(rshow st r1.jsonl | wc -l | tr -d ' ')" 3

# 15. 本目录自己存过的记录，事后原地改一行（回填 fixed_in、补版本）再存：不算冲突，照常更新
newremote own; mkr own "$T/o1"
printf '%s\n' '{"type":"run","run_id":"o1","plugin_version":"unknown"}' '{"type":"task","run_id":"o1","task_id":"t1"}' >"$T/o1/.hq/runs/o1.jsonl"
run "$T/o1" save branch >/dev/null 2>&1
printf '%s\n' '{"type":"run","run_id":"o1","plugin_version":"0.24.6"}' '{"type":"task","run_id":"o1","task_id":"t1"}' >"$T/o1/.hq/runs/o1.jsonl"
out=$(run "$T/o1" save branch 2>&1); rc=$?
check "原地改了自己存过的记录：退出码 0" $rc 0
check "原地改了自己存过的记录：分支是新内容" "$(rshow own o1.jsonl | head -1)" '{"type":"run","run_id":"o1","plugin_version":"0.24.6"}'
# 推送失败（本地分支领先）之后又原地改，远程恢复后再存：仍认得是自己的版本
( cd "$T/o1" && git remote set-url origin "$T/gone.git" )
printf '%s\n' '{"type":"run","run_id":"o1","plugin_version":"0.24.6"}' '{"type":"task","run_id":"o1","task_id":"t1","attempts":2}' >"$T/o1/.hq/runs/o1.jsonl"
run "$T/o1" save branch >/dev/null 2>&1; check "远程不可用时退出码 3" $? 3
printf '%s\n' '{"type":"run","run_id":"o1","plugin_version":"0.24.6","tasks":1}' '{"type":"task","run_id":"o1","task_id":"t1","attempts":2}' >"$T/o1/.hq/runs/o1.jsonl"
( cd "$T/o1" && git remote set-url origin "$T/own.git" )
run "$T/o1" save branch >/dev/null 2>&1; check "推送失败后原地再改、远程恢复：退出码 0" $? 0
check "推送失败后原地再改、远程恢复：分支是最新内容" "$(rshow own o1.jsonl | head -1)" '{"type":"run","run_id":"o1","plugin_version":"0.24.6","tasks":1}'

# 16. 同一仓库的两个工作区共用本地分支（没有远程）：另一个工作区存过的同名文件不算“本目录存过的”
newremote wt; mkr wt "$T/w1"; ( cd "$T/w1" && git remote remove origin && git worktree add -q "$T/w2" -b side 2>/dev/null; mkdir -p "$T/w2/.hq/runs" )
echo '{"type":"run","run_id":"w","by":"w1"}' >"$T/w1/.hq/runs/w.jsonl"
run "$T/w1" save branch --no-push >/dev/null 2>&1
echo '{"type":"run","run_id":"w","by":"w2"}' >"$T/w2/.hq/runs/w.jsonl"
run "$T/w2" save branch --no-push >/dev/null 2>&1; check "另一个工作区的同名分叉文件：退出码 5" $? 5
check "另一个工作区的同名分叉文件：本地分支上仍是 w1 的" "$(cd "$T/w1" && git show hq/runs:runs/w.jsonl)" '{"type":"run","run_id":"w","by":"w1"}'

# 17. A-26 / CX-23 推送失败后重试：远程还是不可用时不能报 NOCHANGE 退出码 0（那等于说已保存到远程）
newremote rt; mkr rt "$T/r1"; ( cd "$T/r1" && git remote set-url origin "$T/nowhere.git" )
echo '{"type":"run","run_id":"rt"}' >"$T/r1/.hq/runs/rt.jsonl"
run "$T/r1" save branch >/dev/null 2>&1; check "首次推送失败退出码 3" $? 3
out=$(run "$T/r1" save branch 2>/dev/null); rc=$?
check "内容没变、远程仍不可用时重试仍是退出码 3" $rc 3
case $out in PUSH_FAILED*saved_local=yes*) ok "重试输出 PUSH_FAILED saved_local=yes";; *) bad "重试输出" "$out";; esac
( cd "$T/r1" && git remote remove origin )
run "$T/r1" save branch >/dev/null 2>&1; check "没有远程时重试也是退出码 3" $? 3
out=$(run "$T/r1" save branch --no-push 2>/dev/null); rc=$?
check "禁推时无变化仍是退出码 0" "$rc|${out%% *}" "0|NOCHANGE"
( cd "$T/r1" && git remote add origin "$T/rt.git" )
out=$(run "$T/r1" save branch 2>/dev/null); rc=$?
check "远程恢复后重试把本地分支上的记录推上去" "$rc|$(rshow rt rt.jsonl)" '0|{"type":"run","run_id":"rt"}'
out=$(run "$T/r1" save branch 2>/dev/null); check "推上去之后再存是 NOCHANGE" "${out%% *}" NOCHANGE

# 复盘报告跟着运行记录一起存、一起取（云端容器回收后，下次复盘还读得到“被否决的建议”和“未决证据”）
git init -q --bare "$T/rr.git"
rmk() { git clone -q "$T/rr.git" "$1" 2>/dev/null; ( cd "$1" && git config user.email t@t && git config user.name t
  git rev-parse -q --verify HEAD >/dev/null || { echo ".hq/" >.gitignore; git add .gitignore; git commit -qm init; git push -q origin HEAD:main; }
  mkdir -p .hq/runs .hq/retro ); }
rmk "$T/v1"
echo '{"type":"run","run_id":"v"}' >"$T/v1/.hq/runs/v.jsonl"
echo '报告一' >"$T/v1/.hq/retro/2026-12-27.md"
echo '{}' >"$T/v1/.hq/retro/export-2026-12-27.json"
echo '别的评审' >"$T/v1/.hq/retro/notes.md"
run "$T/v1" save branch >/dev/null 2>&1; rc=$?
check "复盘报告随记录保存，其他文件不存" "$rc|$(git --git-dir="$T/rr.git" ls-tree -r --name-only hq/runs | tr '\n' ' ')" \
  "0|README.md retro/2026-12-27.md runs/v.jsonl "
rmk "$T/v2"
out=$(run "$T/v2" fetch 2>/dev/null)
check "取回时复盘报告放回 .hq/retro" "$(cat "$T/v2/.hq/retro/2026-12-27.md" 2>/dev/null)" "报告一"
case $out in "FETCHED branch=hq/runs files=1 "*"retro=1"*) ok "fetch 分开报记录数和报告数";; *) bad "fetch 分开报记录数和报告数" "$out";; esac
echo '本地改过' >"$T/v2/.hq/retro/2026-12-27.md"
run "$T/v2" fetch >/dev/null 2>&1
check "本地已有的报告不被取回的覆盖" "$(cat "$T/v2/.hq/retro/2026-12-27.md")" "本地改过"
echo '{"type":"run","run_id":"v2"}' >"$T/v2/.hq/runs/v2.jsonl"
err=$(run "$T/v2" save branch 2>&1 >/dev/null); rc=$?
check "同名报告分叉时不覆盖，退出码 5" "$rc|$(git --git-dir="$T/rr.git" show hq/runs:retro/2026-12-27.md)" "5|报告一"
case $err in *retro/2026-12-27.md*) ok "分叉的报告列出路径";; *) bad "分叉的报告列出路径" "$err";; esac
run "$T/v2" save branch --overwrite retro/2026-12-27.md >/dev/null 2>&1; rc=$?
check "--overwrite retro/<文件名> 用本地的" "$rc|$(git --git-dir="$T/rr.git" show hq/runs:retro/2026-12-27.md)" "0|本地改过"
run "$T/v1" save commit >/dev/null 2>&1
check "commit 方式也带上复盘报告" "$(cd "$T/v1" && git show --name-only --format= HEAD | tr '\n' ' ')" \
  ".hq/retro/2026-12-27.md .hq/runs/v.jsonl "

# 18. 自主决策日志 decisions.jsonl 随 save branch / save commit / fetch 持久化，且分叉不覆盖
newremote dec; mkr dec "$T/dec1"; mkr dec "$T/dec2"
echo '{"type":"run","run_id":"d1"}' >"$T/dec1/.hq/runs/d1.jsonl"
printf '%s\n' '{"schema":"hq-decision/1","run_id":"d1","chosen":"a"}' >"$T/dec1/.hq/decisions.jsonl"
out=$(run "$T/dec1" save branch 2>&1); rc=$?
check "decisions.jsonl 随 save branch 保存退出码 0" "$rc|$(git --git-dir="$T/dec.git" show hq/runs:decisions.jsonl 2>&1)" \
  '0|{"schema":"hq-decision/1","run_id":"d1","chosen":"a"}'
out=$(run "$T/dec2" fetch 2>/dev/null); rc=$?
check "本地无 decisions.jsonl 时 fetch 落到 .hq/decisions.jsonl" "$rc|$(cat "$T/dec2/.hq/decisions.jsonl" 2>/dev/null)" \
  '0|{"schema":"hq-decision/1","run_id":"d1","chosen":"a"}'
case $out in *"decisions=1"*) ok "fetch 报告 decisions=1";; *) bad "fetch 未报告 decisions=1" "$out";; esac
printf '%s\n' '{"schema":"hq-decision/1","run_id":"d2","chosen":"local"}' >"$T/dec2/.hq/decisions.jsonl"
run "$T/dec2" fetch >/dev/null 2>&1
check "本地已有 decisions.jsonl 时不被覆盖" "$(cat "$T/dec2/.hq/decisions.jsonl")" '{"schema":"hq-decision/1","run_id":"d2","chosen":"local"}'
check "远端版本另存到 decisions-archive.jsonl" "$(cat "$T/dec2/.hq/decisions-archive.jsonl" 2>/dev/null)" '{"schema":"hq-decision/1","run_id":"d1","chosen":"a"}'
echo '{"type":"run","run_id":"d2"}' >"$T/dec2/.hq/runs/d2.jsonl"
err=$(run "$T/dec2" save branch 2>&1 >/dev/null); rc=$?
check "decisions.jsonl 分叉时不覆盖，退出码 5" "$rc|$(git --git-dir="$T/dec.git" show hq/runs:decisions.jsonl)" \
  '5|{"schema":"hq-decision/1","run_id":"d1","chosen":"a"}'
case $err in *decisions.jsonl*) ok "分叉错误列出 decisions.jsonl";; *) bad "分叉错误未列出 decisions.jsonl" "$err";; esac
run "$T/dec1" save commit >/dev/null 2>&1
check "commit 方式也带上 decisions.jsonl" "$(cd "$T/dec1" && git show --name-only --format= HEAD | tr '\n' ' ')" \
  ".hq/decisions.jsonl .hq/runs/d1.jsonl "

echo "passed=$pass failed=$fail"
[ $fail -eq 0 ]
