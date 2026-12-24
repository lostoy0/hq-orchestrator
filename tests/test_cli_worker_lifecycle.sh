#!/usr/bin/env bash
# cli-worker.sh 生命周期的回归测试（2026-12-15 交叉评审第 0 波 F4）：wait、空转时长、clean 与同号重派、尝试编号、
# 启动前检查、stop 停干净、判活核对启动时间、--no-track、--verify-cmd。
# 假 CLI（tests/fixtures/fake-cli，FAKE_SCRIPT 模拟 worker 行为）+ 临时 git 仓库；不调用真实命令行，不联网。
# 每条用例名以条目编号开头；括号里是定稿“来源”栏的反例编号。
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$HERE/skills/hq/scripts/cli-worker.sh"
export PATH="$HERE/tests/fixtures/fake-cli:$PATH"
export FAKE_SLEEP=0 HQ_STOP_GRACE_SEC=2
unset HQ_VERIFY_TIMEOUT_MIN HQ_COMMIT_MAX_MB
pass=0; fail=0
ok()  { echo "PASS: $1"; pass=$((pass+1)); }
bad() { echo "FAIL: $1 ($2)"; fail=$((fail+1)); }
T=$(mktemp -d); T=$(cd "$T" && pwd -P)
# 收尾：停掉各用例起的 worker 进程组和测试自己起的后台进程（pid 记在 $T/spawned）
cleanup() {
  local p
  for p in "$T"/*/repo/.hq/workers/*/pid; do [ -f "$p" ] && kill -KILL -- "-$(cat "$p")" 2>/dev/null; done
  [ -f "$T/spawned" ] && while read -r p; do [ -n "$p" ] && kill -KILL "$p" 2>/dev/null; done < "$T/spawned"
  rm -rf "$T"
}
trap cleanup EXIT
: > "$T/gitconfig-empty"; : > "$T/spawned"
export GIT_CONFIG_GLOBAL="$T/gitconfig-empty" GIT_CONFIG_NOSYSTEM=1

W() { bash "$SCRIPT" "$@"; }
# jv <json> <a.b.0.c>：取嵌套字段（数字是列表下标）；字符串原样输出，其余按 JSON 输出
jv() { python3 -I -c '
import json,sys
try: v=json.loads(sys.argv[1])
except Exception: print("<not-json>"); sys.exit(0)
for k in sys.argv[2].split("."):
    if isinstance(v,list) and k.isdigit(): v=v[int(k)] if int(k)<len(v) else None
    elif isinstance(v,dict): v=v.get(k)
    else: v=None
print(v if isinstance(v,str) else json.dumps(v,ensure_ascii=False))' "$1" "$2"; }
# ids <json> <finished|running>：列表里各 worker 的 id，逗号分隔
ids() { python3 -I -c 'import json,sys
try: print(",".join(x.get("id","") for x in json.loads(sys.argv[1]).get(sys.argv[2]) or []))
except Exception: print("<not-json>")' "$1" "$2"; }
st() { W status --id "$1" 2>&1; }
state() { jv "$(st "$1")" state; }
wait_end() { local i; for i in $(seq 1 "${2:-150}"); do [ -s ".hq/workers/$1/ended_at" ] && return 0; sleep 0.1; done; return 1; }
wait_file() { local i; for i in $(seq 1 50); do [ -s "$1" ] && return 0; sleep 0.1; done; return 1; }
dead() { ! kill -0 "$1" 2>/dev/null; }
# newrepo <名字>：建 $T/<名字>/repo（一次提交），cd 进去；R=实验目录，B=简报，BASE=基线提交
newrepo() {
  R="$T/$1"; mkdir -p "$R" && git init -q "$R/repo" && cd "$R/repo" || exit 1
  git config user.email t@t; git config user.name t
  echo hi > f; git add f; git commit -qm init
  BASE=$(git rev-parse HEAD); echo "do the task" > "$R/brief.md"; B="$R/brief.md"
}
ws() { cat > "$R/$1.sh"; }                       # ws <名字> <<EOF … ：写一个 worker 脚本
run() { local id=$1 script=$2; shift 2; FAKE_SCRIPT="$R/$script.sh" W start --id "$id" --cli codex --model m --brief "$B" "$@" > "$R/$id.start" 2> "$R/$id.err"; local rc=$?; [ $rc -eq 0 ] && wait_end "$id"; return $rc; }
nothing_created() { [ ! -e ".hq/worktrees/$1" ] && [ ! -e ".hq/workers/$1" ] && ! git show-ref --verify --quiet "refs/heads/hq/$1"; }

# ---------------------------------------------------------------- F4 wait：等任一完成或超时（CL-08、CX-30）
newrepo wait
FAKE_SLEEP=1 W start --id w1 --cli codex --model m --brief "$B" >/dev/null 2>&1
FAKE_SLEEP=30 W start --id w2 --cli codex --model m --brief "$B" >/dev/null 2>&1
t0=$(date +%s); out=$(W wait --id w1,w2 --timeout 1); rc=$?; t1=$(date +%s)
[ $rc -eq 0 ] && [ "$(jv "$out" event)" = finished ] && [ "$(ids "$out" finished)" = w1 ] && [ "$(ids "$out" running)" = w2 ] && [ $((t1 - t0)) -lt 20 ] \
  && ok "F4 (CL-08) wait --id w1,w2：w1 一结束就返回（退出码 0），finished 是 w1 的 status，running 是 w2" || bad "F4 wait 任一完成" "rc=$rc $out"
[ "$(jv "$out" finished.0.state)" = done ] && [ "$(jv "$out" finished.0.commit.result)" = no_changes ] \
  && ok "F4 wait 返回的 finished 里是完整的 status（state、commit）" || bad "F4 wait 返回内容" "$out"
t0=$(date +%s); out=$(W wait --id w2 --timeout 0.05); rc=$?; t1=$(date +%s)
idle=$(jv "$out" running.0.idle_sec)
[ $rc -eq 124 ] && [ "$(jv "$out" event)" = timeout ] && [ "$(ids "$out" running)" = w2 ] && [ "$(ids "$out" finished)" = "" ] && [ $((t1 - t0)) -ge 2 ] && [ $((t1 - t0)) -lt 15 ] \
  && ok "F4 wait 超时：退出码 124，event=timeout，running 里是还在跑的 worker" || bad "F4 wait 超时" "rc=$rc $out"
case $idle in ''|*[!0-9]*) bad "F4 wait 超时带 idle_sec 和资源读数" "$out";;
  *) [ "$(jv "$out" resources.level)" != null ] && jv "$out" hint | grep -q '不取消巡检' \
       && ok "F4 wait 超时：每个 worker 带 idle_sec，另附 resources 读数和“核进度与资源、照常巡检”的提示" || bad "F4 wait 超时资源" "$out";;
esac
W stop --id w2 >/dev/null 2>&1
out=$(W wait --timeout 0.05); rc=$?
[ $rc -eq 4 ] && [ "$(jv "$out" event)" = none ] && ok "F4 wait 不传 --id：已报告过（w1）和 stop 过（w2）的不再等，没有可等的 -> 退出码 4" || bad "F4 wait none" "rc=$rc $out"
W start --id w3 --cli codex --model m --brief "$B" >/dev/null 2>&1; wait_end w3
out=$(W wait --timeout 0.1); rc=$?; out2=$(W wait --timeout 0.05); rc2=$?
[ $rc -eq 0 ] && [ "$(ids "$out" finished)" = w3 ] && [ $rc2 -eq 4 ] \
  && ok "F4 wait 不传 --id：两次调用之间结束的 worker 下一次立即报告，且只报告一次" || bad "F4 wait 未报告的" "rc=$rc $out / rc2=$rc2 $out2"
FAKE_SLEEP=2 W start --id w4 --cli codex --model m --brief "$B" >/dev/null 2>&1
t0=$(date +%s); out=$(W wait --timeout 1); rc=$?; t1=$(date +%s)
[ $rc -eq 0 ] && [ "$(ids "$out" finished)" = w4 ] && [ $((t1 - t0)) -ge 1 ] && ok "F4 wait 不传 --id：阻塞到正在跑的那个结束" || bad "F4 wait 阻塞" "rc=$rc $out"
W wait --id nope --timeout 0.05 >/dev/null 2>&1; rc=$?; [ $rc -eq 1 ] && ok "F4 wait --id 不存在的 worker -> 退出码 1" || bad "F4 wait 不存在" "rc=$rc"
W wait --timeout abc >/dev/null 2>&1; rc=$?; [ $rc -eq 2 ] && ok "F4 wait --timeout 不是数字 -> 退出码 2" || bad "F4 wait 参数" "rc=$rc"

# ---------------------------------------------------------------- F4 空转时长（C-07）
FAKE_SLEEP=30 W start --id i1 --cli codex --model m --brief "$B" >/dev/null 2>&1
sleep 2.5; s=$(st i1); idle=$(jv "$s" idle_sec)
case $idle in ''|*[!0-9]*) bad "F4 (C-07) 空转时长" "$s";;
  *) [ "$(jv "$s" state)" = running ] && [ "$idle" -ge 2 ] && [ "$(jv "$s" last_output_at)" != null ] \
       && ok "F4 (C-07) 运行中的 status 带 idle_sec（距最后一次输出的秒数）和 last_output_at" || bad "F4 (C-07) 空转时长" "$s";;
esac
[ "$(jv "$(st w1)" idle_sec)" = null ] && [ "$(jv "$(st w1)" attempt)" = 1 ] && ok "F4 已结束的 worker 没有 idle_sec；attempt=1" || bad "F4 结束后 idle_sec" "$(st w1)"
W stop --id i1 >/dev/null 2>&1

# 同一次尝试不能并发重复启动
FAKE_SLEEP=30 W start --id x1 --cli codex --model m --brief "$B" >/dev/null 2>&1
W start --id x1 --cli codex --model m --brief "$B" > /dev/null 2> "$R/x1b.err"; rc=$?
[ $rc -eq 1 ] && grep -q '正在运行' "$R/x1b.err" && [ "$(state x1)" = running ] && [ "$(jv "$(st x1)" attempt)" = 1 ] \
  && ok "F4 同一任务号还在运行时再 start -> 退出码 1，原来那次照常运行" || bad "F4 并发重复启动" "rc=$rc $(cat "$R/x1b.err")"
W stop --id x1 >/dev/null 2>&1

# ---------------------------------------------------------------- F4 清理后同一任务号重新派发（CX-D6、C-12）
newrepo restart
ws write <<'EOF'
echo v > out.txt
EOF
run t1 write
git merge -q --ff-only hq/t1 && W stop --id t1 >/dev/null 2>&1
git worktree remove .hq/worktrees/t1 && git branch -q -d hq/t1          # 按 SKILL.md 第 6 步手工清理
W start --id t1 --cli codex --model m --brief "$B" > "$R/t1b.out" 2> "$R/t1b.err"; rc=$?; wait_end t1
s=$(st t1)
[ $rc -eq 0 ] && [ "$(jv "$s" attempt)" = 2 ] && [ "$(jv "$(cat "$R/t1b.out")" attempt)" = 2 ] && [ "$(jv "$s" state)" = done ] \
  && ok "F4 (CX-D6) 合入并手工删掉 worktree 和分支后，同一任务号可以重新 start（第 2 次尝试）" || bad "F4 (CX-D6) 同号重派" "rc=$rc $(cat "$R/t1b.err") $s"
[ -s .hq/workers/t1/attempts/1/out.jsonl ] && grep -q '"result": "committed"' .hq/workers/t1/attempts/1/commit.json && [ ! -e .hq/workers/t1/attempts/2 ] \
  && ok "F4 上一次尝试的状态和日志移进 attempts/1/，仍可查" || bad "F4 attempts 归档" "$(ls -R .hq/workers/t1 | head -20)"

# clean：合入后清理（归属外的临时文件已登记在状态里，不需要 --force），状态保留，可重派
ws own <<'EOF'
mkdir -p src; echo a > src/a.txt; echo report > tmp-report.md
EOF
run t2 own --owns src
s=$(st t2)
W clean --id t2 > "$R/t2c.out" 2> "$R/t2c.err"; rc=$?
[ $rc -eq 1 ] && [ -d .hq/worktrees/t2 ] && git show-ref --verify --quiet refs/heads/hq/t2 && grep -q '没合入' "$R/t2c.err" \
  && ok "F4 clean：分支上有没合入任何其他分支的提交 -> 退出码 1，什么都不删" || bad "F4 clean 未合入" "rc=$rc $(cat "$R/t2c.err")"
git merge -q --ff-only hq/t2
W clean --id t2 > "$R/t2c.out" 2> "$R/t2c.err"; rc=$?; c=$(cat "$R/t2c.out")
[ $rc -eq 0 ] && [ ! -e .hq/worktrees/t2 ] && ! git show-ref --verify --quiet refs/heads/hq/t2 && [ "$(jv "$c" worktree_removed)" = true ] && [ "$(jv "$c" branch_deleted)" = true ] \
  && ok "F4 clean：合入后删掉 worktree 和分支（归属外的临时文件已登记在 commit.unowned，不需要 --force）" || bad "F4 clean 合入后" "rc=$rc $(cat "$R/t2c.err") $c"
s=$(st t2); u=$(W usage --id t2)
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" cleaned_at)" != null ] && [ "$(jv "$u" tokens)" = 650 ] && [ -z "$(git worktree list --porcelain | grep 'hq/t2')" ] \
  && ok "F4 clean 保留状态和日志：status 仍是 done（带 cleaned_at），usage 照常可查" || bad "F4 clean 保留状态" "$s $u"
W start --id t2 --cli codex --model m --brief "$B" >/dev/null 2>&1; rc=$?; wait_end t2
[ $rc -eq 0 ] && [ "$(jv "$(st t2)" attempt)" = 2 ] && [ -f .hq/workers/t2/attempts/1/cleaned_at ] && ok "F4 clean 之后同一任务号重新 start：第 2 次尝试" || bad "F4 clean 后重派" "rc=$rc $(st t2)"

# clean 不丢未交付的改动：CLI 失败留下的改动、还在运行的、代提交失败的，不加 --force 都拒绝
ws dirty <<'EOF'
echo "$RANDOM$RANDOM" > dirty.txt
EOF
FAKE_EXIT=3 run t3 dirty
W clean --id t3 > /dev/null 2> "$R/t3c.err"; rc=$?
[ $rc -eq 1 ] && [ -f .hq/worktrees/t3/dirty.txt ] && grep -q 'dirty.txt' "$R/t3c.err" \
  && ok "F4 clean：worktree 里有状态里没登记过的改动（CLI 失败留下的）-> 退出码 1 并列出路径" || bad "F4 clean 脏 worktree" "rc=$rc $(cat "$R/t3c.err")"
W clean --id t3 --force > "$R/t3f.out" 2>&1; rc=$?; c=$(cat "$R/t3f.out")
[ $rc -eq 0 ] && [ ! -e .hq/worktrees/t3 ] && ! git show-ref --verify --quiet refs/heads/hq/t3 && [ "$(jv "$c" discarded)" = '["dirty.txt"]' ] && [ "$(jv "$c" branch_sha)" = "$(git rev-parse HEAD)" ] \
  && ok "F4 clean --force：照删，并输出丢弃的路径和分支原来的提交号" || bad "F4 clean --force" "rc=$rc $c"
FAKE_SLEEP=30 W start --id t4 --cli codex --model m --brief "$B" >/dev/null 2>&1; sleep 0.5
W clean --id t4 --force > /dev/null 2> "$R/t4c.err"; rc=$?
[ $rc -eq 1 ] && [ "$(state t4)" = running ] && [ -d .hq/worktrees/t4 ] && ok "F4 clean：还在运行的 worker 即使加 --force 也拒绝（先 stop）" || bad "F4 clean 运行中" "rc=$rc"
W stop --id t4 >/dev/null 2>&1
git config user.name ""
run t5 dirty
W clean --id t5 > /dev/null 2> "$R/t5c.err"; rc=$?
[ "$(state t5)" = commit_failed ] && [ $rc -eq 1 ] && [ -f .hq/worktrees/t5/dirty.txt ] && grep -q '没有交付' "$R/t5c.err" \
  && ok "F4 clean：代提交失败（没交付）的不清理，改动留在 worktree" || bad "F4 clean commit_failed" "rc=$rc $(cat "$R/t5c.err")"
git config user.name t
# C-12：手工 rm -rf 了 worktree 和状态目录（没 prune），分支删不掉也重派不了；clean 能收拾
run t6 write; git merge -q --ff-only hq/t6
rm -rf .hq/worktrees/t6 .hq/workers/t6
W clean --id t6 > /dev/null 2> "$R/t6c.err"; rc=$?
W start --id t6 --cli codex --model m --brief "$B" >/dev/null 2>&1; rc2=$?; wait_end t6
[ $rc -eq 0 ] && [ $rc2 -eq 0 ] && [ "$(state t6)" = done ] && ok "F4 (C-12) 手工删了 worktree 和状态目录后：clean 清掉登记和已合入的分支，同号可以重派" || bad "F4 (C-12) 残留" "rc=$rc rc2=$rc2 $(cat "$R/t6c.err")"
W clean --id nope > /dev/null 2>&1; rc=$?; [ $rc -eq 1 ] && ok "F4 clean：不存在的 worker -> 退出码 1" || bad "F4 clean 不存在" "rc=$rc"
# 上一次尝试的 worktree 或分支还在时，同号 start 拒绝并提示 clean
W start --id t5 --cli codex --model m --brief "$B" > /dev/null 2> "$R/t5s.err"; rc=$?
[ $rc -eq 1 ] && grep -q 'clean --id t5' "$R/t5s.err" && [ "$(jv "$(st t5)" attempt)" = 1 ] && ok "F4 上一次尝试的 worktree 或分支还在：同号 start 退出码 1 并提示 clean，原状态不动" || bad "F4 同号未清理" "rc=$rc $(cat "$R/t5s.err")"

# ---------------------------------------------------------------- F4 启动前检查（C-13†）
newrepo pre
HQ_AGY_BIN="$R/not-installed/agy" W start --id m1 --cli antigravity --model m --brief "$B" > /dev/null 2> "$R/m1.err"; rc=$?
[ $rc -eq 2 ] && nothing_created m1 && grep -q '没装' "$R/m1.err" && ok "F4 (C-13) 命令行没装 -> 退出码 2，什么都不建" || bad "F4 (C-13) 命令行没装" "rc=$rc $(cat "$R/m1.err")"
HQ_DSH_BIN="$R/not-installed/dsh" W start --id m2 --cli dsh --model m --brief "$B" > /dev/null 2> "$R/m2.err"; rc=$?
[ $rc -eq 2 ] && nothing_created m2 && grep -q 'not-installed/dsh' "$R/m2.err" && ok "F4 (C-13) 命令前面带 env 和变量的后端（dsh）也查到真正要执行的程序" || bad "F4 (C-13) dsh 没装" "rc=$rc $(cat "$R/m2.err")"
python3 -I -c 'import sys; open(sys.argv[1],"w").write("任务说明 padding line\n"*60000)' "$R/big.md"      # 约 1.4MB
W start --id big --cli antigravity --model m --brief "$R/big.md" > /dev/null 2> "$R/big.err"; rc=$?
[ $rc -eq 2 ] && nothing_created big && grep -q 'stdin' "$R/big.err" && ok "F4 (C-13) 简报经命令行参数传入且超过系统上限 -> 退出码 2，提示改用走 stdin 的后端" || bad "F4 (C-13) 简报超长" "rc=$rc $(cat "$R/big.err")"
W start --id big2 --cli codex --model m --brief "$R/big.md" > /dev/null 2>&1; rc=$?; wait_end big2
[ $rc -eq 0 ] && [ "$(state big2)" = done ] && ok "F4 同一份长简报走 stdin 的后端（codex）照常运行" || bad "F4 长简报 stdin" "rc=$rc $(st big2)"
mkdir "$R/dirbrief"
W start --id d1 --cli codex --model m --brief "$R/dirbrief" > /dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && nothing_created d1 && ok "F4 (C-13) 简报是目录 -> 退出码 2，什么都不建" || bad "F4 (C-13) 简报是目录" "rc=$rc"
: > "$R/empty.md"
W start --id e1 --cli codex --model m --brief "$R/empty.md" > /dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && nothing_created e1 && ok "F4 简报是空文件 -> 退出码 2，什么都不建" || bad "F4 空简报" "rc=$rc"
# runner 没起来（用一个立即失败的 nohup 模拟 exec 失败）：start 报错，撤掉本次建的东西
mkdir -p "$R/badbin"; printf '#!/bin/sh\necho "simulated exec failure" >&2\nexit 126\n' > "$R/badbin/nohup"; chmod +x "$R/badbin/nohup"
PATH="$R/badbin:$PATH" W start --id lf --cli codex --model m --brief "$B" > /dev/null 2> "$R/lf.err"; rc=$?
[ $rc -eq 1 ] && nothing_created lf && grep -q 'simulated exec failure' "$R/lf.err" && ok "F4 (C-13) worker 进程没起来 -> 退出码 1 并给出原因，worktree、分支、状态目录都撤掉" || bad "F4 (C-13) 启动失败" "rc=$rc $(cat "$R/lf.err")"
W start --id lf --cli codex --model m --brief "$B" > /dev/null 2>&1; rc=$?; wait_end lf
[ $rc -eq 0 ] && [ "$(state lf)" = done ] && ok "F4 启动失败撤干净后，同一任务号可以直接重来" || bad "F4 启动失败后重来" "rc=$rc"

# ---------------------------------------------------------------- F4 stop 停干净（C-06†）
newrepo stop
cat > "$R/tree.sh" <<EOF
( trap '' TERM; exec sleep 3011 ) &
echo \$! > "$R/pa"; echo \$! >> "$T/spawned"
python3 -I -c 'import os,time;os.setsid();time.sleep(3012)' &
echo \$! > "$R/pb"; echo \$! >> "$T/spawned"
EOF
FAKE_SLEEP=60 FAKE_SCRIPT="$R/tree.sh" W start --id s1 --cli codex --model m --brief "$B" >/dev/null 2>&1
wait_file "$R/pa"; wait_file "$R/pb"; sleep 0.3
pa=$(cat "$R/pa"); pb=$(cat "$R/pb")
W stop --id s1 > "$R/s1.out" 2>&1; sleep 0.3; s=$(cat "$R/s1.out")
dead "$pa" && ok "F4 (C-06) stop：同组里忽略 TERM 的进程，宽限期后对整个进程组 KILL" || bad "F4 (C-06) 忽略 TERM" "pid $pa 还活着 $s"
dead "$pb" && ok "F4 (C-06) stop：自建会话、已脱离父进程的后台进程也停掉（按本次尝试的标记）" || bad "F4 (C-06) 自建会话" "pid $pb 还活着 $s"
[ "$(jv "$s" stop.survivors_n)" = 0 ] && [ "$(jv "$s" stop.runner_verified)" = true ] && [ "$(jv "$s" state)" = failed ] && [ "$(jv "$s" exit_code)" = 143 ] \
  && ok "F4 stop 结果写进 status 的 stop（runner 已核实、没有残留），state=failed、exit_code=143" || bad "F4 stop 结果" "$s"
ws bg <<EOF
nohup sleep 3021 >/dev/null 2>&1 &
echo \$! > "$R/pc"; echo \$! >> "$T/spawned"
echo x > built.txt
EOF
run s2 bg; wait_file "$R/pc"; pc=$(cat "$R/pc")
kill -0 "$pc" 2>/dev/null && [ "$(state s2)" = done ] || bad "F4 (C-06) 前提：worker 结束后后台进程还在" "$(st s2)"
W stop --id s2 > "$R/s2.out" 2>&1; sleep 0.3
dead "$pc" && [ "$(state s2)" = done ] && [ "$(jv "$(st s2)" exit_code)" = 0 ] \
  && ok "F4 (C-06) worker 已正常结束（done）时 stop 停掉它留在后台的进程，退出码和状态不变" || bad "F4 (C-06) done 后残留" "pid $pc 还活着 $(cat "$R/s2.out")"
ws bg2 <<EOF
nohup sleep 3022 >/dev/null 2>&1 &
echo \$! > "$R/pd"; echo \$! >> "$T/spawned"
EOF
run s3 bg2; wait_file "$R/pd"; pd=$(cat "$R/pd")
W clean --id s3 > "$R/s3.out" 2>&1; rc=$?; sleep 0.3
[ $rc -eq 0 ] && dead "$pd" && ok "F4 clean 也停掉已结束 worker 留在后台的进程" || bad "F4 clean 残留进程" "rc=$rc pid $pd $(cat "$R/s3.out")"

# ---------------------------------------------------------------- F4 判活核对进程启动时间（C-09†）
newrepo pid
W start --id p1 --cli codex --model m --brief "$B" >/dev/null 2>&1; wait_end p1
sleep 1.2      # 重启后复用 pid 的进程启动时间一定不同；macOS 的 ps 启动时间只精确到秒
python3 -I -c 'import os,time;os.setsid();time.sleep(300)' & v1=$!; echo $v1 >> "$T/spawned"
sleep 0.3
# 模拟“机器重启后 pid 被复用”：p1 的 runner 没写出退出码就没了，它记下的 pid 现在属于一个无关进程
echo "$v1" > .hq/workers/p1/pid; rm -f .hq/workers/p1/exit_code .hq/workers/p1/ended_at
[ "$(state p1)" = unknown ] && ok "F4 (C-09) pid 被无关进程复用：status 不报 running（启动时间对不上），报 unknown" || bad "F4 (C-09) 判活" "$(st p1)"
W stop --id p1 > "$R/p1.out" 2>&1; sleep 0.3
kill -0 "$v1" 2>/dev/null && [ "$(jv "$(cat "$R/p1.out")" stop.runner_verified)" = false ] \
  && ok "F4 (C-09) stop 不杀复用了这个 pid 的无关进程" || bad "F4 (C-09) stop 误杀" "$(cat "$R/p1.out")"
python3 -I -c 'import os,time;os.setsid();time.sleep(300)' & v2=$!; echo $v2 >> "$T/spawned"
sleep 0.3
mkdir -p .hq/workers/legacy; echo "$v2" > .hq/workers/legacy/pid; echo 2026-12-01T00:00:00Z > .hq/workers/legacy/started_at
echo codex > .hq/workers/legacy/cli; : > .hq/workers/legacy/out.jsonl
[ "$(state legacy)" = unknown ] && W stop --id legacy >/dev/null 2>&1 && sleep 0.3 && kill -0 "$v2" 2>/dev/null \
  && ok "F4 (C-09) 旧版本启动的 worker（没有 pid_start）：按 started_at 核对，复用 pid 的无关进程不算、不杀" || bad "F4 (C-09) 旧目录" "$(st legacy)"
kill "$v1" "$v2" 2>/dev/null; wait "$v1" "$v2" 2>/dev/null

# ---------------------------------------------------------------- F4 基线是远程跟踪分支：不设上游，并发 start 不撞锁（C-10†）
newrepo track
git init -q --bare "$R/remote.git"; git remote add origin "$R/remote.git"; git push -q origin HEAD:main 2>/dev/null; git fetch -q origin
W start --id n1 --cli codex --model m --brief "$B" --base origin/main >/dev/null 2>&1; rc=$?; wait_end n1
[ $rc -eq 0 ] && [ -z "$(git config --get branch.hq/n1.remote)" ] && [ "$(git rev-parse hq/n1)" = "$(git rev-parse origin/main)" ] \
  && ok "F4 (C-10) --base origin/main：hq/<id> 从它建出，但不设上游（不写 .git/config）" || bad "F4 (C-10) 上游" "rc=$rc remote=$(git config --get branch.hq/n1.remote)"
fails=0
for r in 1 2 3; do
  jobs_=""
  for i in 1 2 3 4; do ( W start --id "c$r$i" --cli codex --model m --brief "$B" --base origin/main > "$R/c$r$i.out" 2>&1; echo $? > "$R/c$r$i.rc" ) & jobs_="$jobs_ $!"; done
  wait $jobs_        # 只等这 4 个（不等前面用例留着的后台进程）
  for i in 1 2 3 4; do [ "$(cat "$R/c$r$i.rc")" = 0 ] || fails=$((fails + 1)); done
done
[ $fails = 0 ] && ok "F4 (C-10) 4 个同时 start × 3 轮（基线 origin/main）：全部成功" || bad "F4 (C-10) 并发 start" "$fails/12 失败：$(cat "$R"/c*.out | grep -v '^{' | sort | uniq -c | head -3)"

# 同时 start 时 git worktree add 要排队：重叠时会读到对方没写完的登记文件（2026-12-24 在 macOS CI 上出现过）。
# 用一个包着真 git 的 git 放慢 worktree add，并记下有没有重叠
mkdir "$R/slowgit"; REALGIT=$(command -v git)
cat > "$R/slowgit/git" <<EOF
#!/usr/bin/env bash
case " \$* " in *" worktree add "*) ;; *) exec "$REALGIT" "\$@";; esac
mkdir "$R/adding" 2>/dev/null || echo overlap >> "$R/overlaps"
sleep 0.4; "$REALGIT" "\$@"; rc=\$?
rmdir "$R/adding" 2>/dev/null; echo add >> "$R/adds"; exit \$rc
EOF
chmod +x "$R/slowgit/git"; jobs_=""
for i in 1 2 3 4; do ( PATH="$R/slowgit:$PATH" W start --id "q$i" --cli codex --model m --brief "$B" > "$R/q$i.out" 2>&1 ) & jobs_="$jobs_ $!"; done
wait $jobs_
[ "$(grep -c add "$R/adds" 2>/dev/null)" = 4 ] && [ ! -e "$R/overlaps" ] && [ "$(git worktree list | grep -c 'worktrees/q[1-4] ')" = 4 ] \
  && ok "F4 (C-10) 4 个同时 start：建 worktree 排队，不重叠" || bad "F4 (C-10) worktree add 排队" "add=$(cat "$R/adds" 2>/dev/null | wc -l) 重叠=$(cat "$R/overlaps" 2>/dev/null | wc -l)"

# ---------------------------------------------------------------- F4 --verify-cmd：只运行主会话给的验证命令（CL-08）
newrepo verify
ws vwrite <<EOF
echo v > out.txt
# worker 在文件和输出里给出“验证命令”：cli-worker 绝不执行
printf 'touch "%s/PWNED"\n' "$R" > verify.sh
echo "VERIFY: bash verify.sh && touch $R/PWNED"
EOF
run v1 vwrite --verify-cmd 'test -f out.txt && echo VERIFIED-OK'
s=$(st v1)
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" verify.result)" = passed ] && [ "$(jv "$s" verify.exit_code)" = 0 ] && jv "$s" verify.tail | grep -q VERIFIED-OK \
  && [ "$(jv "$s" verify.head)" = "$(git rev-parse hq/v1)" ] && [ "$(jv "$s" verify.cmd)" = 'test -f out.txt && echo VERIFIED-OK' ] \
  && ok "F4 (CL-08) --verify-cmd：代提交后在 worktree 里运行，结果、退出码、输出末尾和所测的提交写进 status 的 verify" || bad "F4 verify 通过" "$s"
[ "$(jv "$(cat "$R/v1.start")" verify_cmd)" = 'test -f out.txt && echo VERIFIED-OK' ] && [ -s .hq/workers/v1/verify.log ] && ok "F4 start 输出回显验证命令；完整输出在 verify.log" || bad "F4 verify 回显" "$(cat "$R/v1.start")"
run v2 vwrite
[ "$(jv "$(st v2)" verify)" = null ] && [ ! -e "$R/PWNED" ] && ok "F4 绝不执行 worker 自己给的验证命令（输出里的 VERIFY 行、worktree 里的 verify.sh）" || bad "F4 worker 的验证命令" "$(st v2)"
run v3 vwrite --verify-cmd 'echo boom; exit 7'
s=$(st v3)
[ "$(jv "$s" state)" = done ] && [ "$(jv "$s" verify.result)" = failed ] && [ "$(jv "$s" verify.exit_code)" = 7 ] && jv "$s" verify.tail | grep -q boom \
  && ok "F4 验证不过：verify.result=failed、退出码 7；state 仍是 done（交付和验收分开记）" || bad "F4 verify 失败" "$s"
FAKE_EXIT=3 run v4 vwrite --verify-cmd "touch '$R/V4RAN'"
[ "$(jv "$(st v4)" verify.result)" = skipped ] && [ ! -e "$R/V4RAN" ] && ok "F4 CLI 失败：不跑验证（verify.result=skipped）" || bad "F4 verify CLI 失败" "$(st v4)"
run v5 vwrite --sandbox read-only --verify-cmd "touch '$R/V5RAN'"
[ "$(jv "$(st v5)" verify.result)" = skipped ] && [ ! -e "$R/V5RAN" ] && ok "F4 read-only：不改代码，不跑验证" || bad "F4 verify read-only" "$(st v5)"
HQ_VERIFY_TIMEOUT_MIN=0.03 run v6 vwrite --verify-cmd "sleep 300 & echo \$! > '$R/v6pid'; wait"
s=$(st v6); wait_file "$R/v6pid"; v6=$(cat "$R/v6pid" 2>/dev/null); echo "$v6" >> "$T/spawned"
[ "$(jv "$s" verify.result)" = timeout ] && [ "$(jv "$s" state)" = done ] && [ -n "$v6" ] && dead "$v6" \
  && ok "F4 验证命令超时：停掉它起的整组进程，verify.result=timeout" || bad "F4 verify 超时" "$s"
git config user.name ""
run v7 vwrite --verify-cmd "touch '$R/V7RAN'"
s1=$(st v7); git config user.name t
W commit --id v7 > "$R/v7c.out" 2>&1; rc=$?; s=$(st v7)
[ "$(jv "$s1" state)" = commit_failed ] && [ "$(jv "$s1" verify.result)" = skipped ] && [ $rc -eq 0 ] && [ "$(jv "$s" verify.result)" = passed ] && [ -e "$R/V7RAN" ] \
  && ok "F4 代提交失败时不跑验证；commit 重试成功后补跑" || bad "F4 verify 重试" "$s1 / rc=$rc $s"
W start --id v8 --cli codex --model m --brief "$B" --verify-cmd '   ' >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && nothing_created v8 && ok "F4 空白的 --verify-cmd -> 退出码 2" || bad "F4 空白验证命令" "rc=$rc"

echo "----"
echo "SUMMARY: $pass passed, $fail failed"
[ $fail -eq 0 ]
