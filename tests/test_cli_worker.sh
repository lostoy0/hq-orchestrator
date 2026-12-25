#!/usr/bin/env bash
# cli-worker.sh 自测：假 CLI + 临时 git 仓库。
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$HERE/skills/hq/scripts/cli-worker.sh"
export PATH="$HERE/tests/fixtures/fake-cli:$PATH"
pass=0; fail=0
ok()  { echo "PASS: $1"; pass=$((pass+1)); }
bad() { echo "FAIL: $1 ($2)"; fail=$((fail+1)); }
jget() { python3 -c 'import json,sys; v=json.loads(sys.argv[1])[sys.argv[2]]; print("null" if v is None else v)' "$1" "$2"; }

T=$(mktemp -d); trap 'for p in "$T"/repo/.hq/workers/*/pid; do [ -f "$p" ] && kill -KILL -- "-$(cat "$p")" 2>/dev/null; done; rm -rf "$T"' EXIT
git init -q "$T/repo" && cd "$T/repo" || exit 1
git config user.email t@t; git config user.name t
echo hi > f; git add f; git commit -qm init
echo "do the task" > "$T/brief.md"
W() { bash "$SCRIPT" "$@"; }
wait_state() { # id want 最多等 8 秒
  local i s; for i in $(seq 1 40); do s=$(jget "$(W status --id "$1")" state); [ "$s" = "$2" ] && { echo "$s"; return; }; sleep 0.2; done; echo "$s"
}

# 1 start codex
out=$(W start --id c1 --cli codex --model m1 --effort low --brief "$T/brief.md" 2>&1)
[ -d .hq/worktrees/c1 ] && git show-ref --verify --quiet refs/heads/hq/c1 && ok "start creates worktree and branch" || bad "start creates worktree and branch" "$out"
[ -f .hq/workers/c1/pid ] && [ -f .hq/workers/c1/cmd ] && [ -f .hq/workers/c1/started_at ] && ok "state files written" || bad "state files written" "$(ls .hq/workers/c1)"
git check-ignore -q .hq/ && ok ".hq/ is ignored" || bad ".hq/ is ignored" "not ignored"
[ -z "$(git status --porcelain)" ] && ok "git status clean (no .hq noise)" || bad "git status clean" "$(git status --porcelain)"
s=$(jget "$(W status --id c1)" state); [ "$s" = running ] && ok "status running" || bad "status running" "$s"
s=$(wait_state c1 done); [ "$s" = done ] && ok "status running -> done" || bad "status -> done" "$s"
st=$(W status --id c1); [ "$(jget "$st" exit_code)" = 0 ] && [ "$(jget "$st" ended_at)" != null ] && ok "exit_code and ended_at recorded" || bad "exit_code/ended_at" "$st"
grep -q 'exec -m m1' .hq/workers/c1/out.jsonl && grep -q 'model_reasoning_effort=low' .hq/workers/c1/out.jsonl && grep -q -- '-s workspace-write --json' .hq/workers/c1/out.jsonl && ok "codex args passed" || bad "codex args passed" "$(head -1 .hq/workers/c1/out.jsonl)"
grep -q 'do the task' .hq/workers/c1/out.jsonl && ok "brief delivered via stdin" || bad "brief delivered" "no"

# usage codex: (1000-400)+50=650（reasoning 已含在 output 里，不重复加）
u=$(W usage --id c1)
[ "$(jget "$u" tokens)" = 650 ] && [ "$(jget "$u" cost_usd)" = null ] && ok "usage codex parsed" || bad "usage codex" "$u"

# 1b codex 沙箱不能写 .git：workspace-write 正常退出后由 cli-worker 代提交；read-only、失败、无改动都不提交
git log --oneline hq/c1 | wc -l | grep -qx ' *1' && ok "codex no changes -> no extra commit" || bad "codex no changes" "$(git log --oneline hq/c1)"
grep -q 'cli-worker' .hq/workers/c1/notes 2>/dev/null && ok "codex workspace-write notes mention proxy commit" || bad "codex notes" "$(cat .hq/workers/c1/notes 2>/dev/null)"
FAKE_WRITE=out.txt W start --id cw1 --cli codex --model m1 --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state cw1 done)
[ "$s" = done ] && git show hq/cw1:out.txt >/dev/null 2>&1 && [ -z "$(git -C .hq/worktrees/cw1 status --porcelain)" ] && [ -z "$(git status --porcelain)" ] \
  && ok "codex workspace-write changes committed on hq/<id> by cli-worker" || bad "codex proxy commit" "$s $(git log --oneline hq/cw1 | head -2)"
# 只读档位“没有代提交”看提交和文件（分支仍在基线、worker 写的文件留在 worktree 没进分支、主工作区干净），
# 不看 notes 里有没有“cli-worker”：网络隔离提示（CODEX_SANDBOX_NETWORK_DISABLED=1）里也有这个词（CX-34）
no_proxy_commit() { # <id> [<worker 写的文件>]
  [ "$(git rev-parse "hq/$1")" = "$(cat ".hq/workers/$1/base_sha")" ] && [ -z "$(git status --porcelain)" ] || return 1
  [ -z "${2:-}" ] || { [ -f ".hq/worktrees/$1/$2" ] && ! git cat-file -e "hq/$1:$2" 2>/dev/null; }
}
FAKE_WRITE=out.txt W start --id cw2 --cli codex --model m1 --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state cw2 done); [ "$s" = done ] && no_proxy_commit cw2 out.txt && ok "codex read-only -> no proxy commit" || bad "codex read-only commit" "$s $(git log --oneline -2 hq/cw2)"
FAKE_WRITE=out.txt FAKE_EXIT=3 W start --id cw3 --cli codex --model m1 --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state cw3 failed); [ "$s" = failed ] && ! git show hq/cw3:out.txt >/dev/null 2>&1 && ok "codex failure -> no proxy commit" || bad "codex failure commit" "$s"

# 2 失败
FAKE_EXIT=3 FAKE_NO_USAGE=1 W start --id f1 --cli codex --model m1 --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state f1 failed); [ "$s" = failed ] && [ "$(jget "$(W status --id f1)" exit_code)" = 3 ] && ok "failure -> failed" || bad "failure -> failed" "$s"
u=$(W usage --id f1); [ "$(jget "$u" tokens)" = null ] && [ "$(jget "$u" cost_usd)" = null ] && ok "usage null when unparsable" || bad "usage null" "$u"

# 3 claude
W start --id k1 --cli claude --model m2 --effort high --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state k1 done); [ "$s" = done ] && ok "claude worker done" || bad "claude worker done" "$s"
grep -q -- '-p --model m2 --output-format stream-json' .hq/workers/k1/out.jsonl && grep -q -- '--effort high' .hq/workers/k1/out.jsonl && ok "claude args passed" || bad "claude args" "$(head -1 .hq/workers/k1/out.jsonl)"
u=$(W usage --id k1); [ "$(jget "$u" tokens)" = 150 ] && [ "$(jget "$u" cost_usd)" = 0.25 ] && ok "usage claude parsed (cache_read excluded)" || bad "usage claude" "$u"

# 4 stop
FAKE_SLEEP=60 W start --id s1 --cli codex --model m1 --brief "$T/brief.md" >/dev/null 2>&1
sleep 0.5; pid=$(cat .hq/workers/s1/pid)
W stop --id s1 >/dev/null 2>&1
if ! kill -0 "$pid" 2>/dev/null && [ "$(jget "$(W status --id s1)" state)" != running ] && [ -d .hq/worktrees/s1 ]; then ok "stop ends process, keeps worktree"; else bad "stop" "$(W status --id s1)"; fi

# 5 分支重复
W start --id c1 --cli codex --model m1 --brief "$T/brief.md" >/dev/null 2>&1; rc=$?
[ $rc -ne 0 ] && [ $rc -ne 2 ] && ok "duplicate branch errors" || bad "duplicate branch errors" "rc=$rc"

# 5b 默认 sandbox 与 danger-full-access 闸门
grep -q -- '--permission-mode acceptEdits' .hq/workers/k1/out.jsonl && ! grep -q -- 'dangerously' .hq/workers/k1/out.jsonl && ok "claude default sandbox is workspace-write (acceptEdits)" || bad "claude default sandbox" "$(head -1 .hq/workers/k1/out.jsonl)"
for c in claude codex; do
  W start --id d-$c --cli $c --model m --brief "$T/brief.md" --sandbox danger-full-access >/dev/null 2>&1; rc=$?
  [ $rc -eq 2 ] && [ ! -e .hq/worktrees/d-$c ] && ! git show-ref --verify --quiet refs/heads/hq/d-$c && ok "$c danger-full-access without --allow-dangerous -> exit 2, nothing created" || bad "$c danger gate" "rc=$rc"
done
W start --id da1 --cli claude --model m --brief "$T/brief.md" --sandbox danger-full-access --allow-dangerous >/dev/null 2>&1
s=$(wait_state da1 done); grep -q -- '--dangerously-skip-permissions' .hq/workers/da1/out.jsonl && ok "claude danger allowed with --allow-dangerous" || bad "claude danger allowed" "$s"
W start --id da2 --cli codex --model m --allow-dangerous --brief "$T/brief.md" --sandbox danger-full-access >/dev/null 2>&1
s=$(wait_state da2 done); grep -q -- '-s danger-full-access' .hq/workers/da2/out.jsonl && ok "codex danger allowed with --allow-dangerous" || bad "codex danger allowed" "$s"

# 6 list / unknown
n=$(W list | wc -l); [ "$n" -ge 4 ] && ok "list shows workers" || bad "list" "$n"
[ "$(jget "$(W status --id nope)" state)" = unknown ] && ok "status unknown for missing id" || bad "status unknown" ""

# 8 v0.4.2 新后端：opencode / cursor
# opencode、cursor、kimi 的 workspace-write 实际没有沙箱：没有本项目的授权记录时 start 默认拒绝
# （默认拒绝、授权范围和撤销在 test_cli_worker_boundary.sh 的 F6 里测）。这里先按项目授权，下面照旧测参数拼装和用量解析
for c in opencode cursor kimi; do W allow-unsandboxed --cli $c >/dev/null 2>&1 || bad "allow-unsandboxed $c" "rc=$?"; done
W start --id o1 --cli opencode --model prov/mod --effort medium --brief "$T/brief.md" >"$T/o1.out" 2>&1
s=$(wait_state o1 done); [ "$s" = done ] && ok "opencode worker done" || bad "opencode done" "$s"
grep -q -- 'run --model prov/mod#medium --format json --title hq/o1 --auto' .hq/workers/o1/out.jsonl && grep -q 'do the task' .hq/workers/o1/out.jsonl && ok "opencode args (#effort, --auto) and stdin brief" || bad "opencode args" "$(head -1 .hq/workers/o1/out.jsonl)"
grep -q '"notes"' "$T/o1.out" && grep -q 'auto' .hq/workers/o1/notes && ok "opencode workspace-write writes notes" || bad "opencode notes" "$(cat "$T/o1.out")"
# (100+20+5+30)+(50+10+0+0)=215，cache.read 不计；cost 0.03
u=$(W usage --id o1); [ "$(jget "$u" tokens)" = 215 ] && [ "$(jget "$u" cost_usd)" = 0.03 ] && ok "usage opencode summed over steps" || bad "usage opencode" "$u"
W start --id o2 --cli opencode --model p/m#max --effort max --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state o2 done); grep -q -- '--model p/m#max ' .hq/workers/o2/out.jsonl && grep -q -- '--agent plan' .hq/workers/o2/out.jsonl && ! grep -q -- '--auto' .hq/workers/o2/out.jsonl && ok "opencode read-only -> --agent plan, explicit variant kept" || bad "opencode ro" "$(head -1 .hq/workers/o2/out.jsonl)"


W start --id u1 --cli cursor --model cm --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state u1 done); [ "$s" = done ] && ok "cursor worker done" || bad "cursor done" "$s"
grep -q -- '-p --output-format stream-json --model cm --force' .hq/workers/u1/out.jsonl && grep -q '"prompt","text":"do the task' .hq/workers/u1/out.jsonl && grep -q '"stdin","text":""' .hq/workers/u1/out.jsonl && ok "cursor args, brief as positional prompt, no stdin" || bad "cursor args" "$(head -3 .hq/workers/u1/out.jsonl)"
u=$(W usage --id u1); [ "$(jget "$u" tokens)" = 350 ] && ok "usage cursor (cache read excluded)" || bad "usage cursor" "$u"
W start --id u2 --cli cursor --model cm --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state u2 done); ! grep -q -- '--force' .hq/workers/u2/out.jsonl && ok "cursor read-only -> no --force" || bad "cursor ro" "$s"

for c in opencode cursor; do
  W start --id dd-$c --cli $c --model m/m --brief "$T/brief.md" --sandbox danger-full-access >/dev/null 2>&1; rc=$?
  [ $rc -eq 2 ] && [ ! -e .hq/worktrees/dd-$c ] && ok "$c danger without --allow-dangerous -> exit 2" || bad "$c danger gate" "rc=$rc"
done
FAKE_NO_USAGE=1 W start --id on --cli opencode --model p/m --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state on done); u=$(W usage --id on); [ "$(jget "$u" tokens)" = null ] && ok "usage opencode null without step_finish" || bad "usage opencode null" "$u"
# gemini 已移除（v0.13.0）：--cli gemini 被拒绝，不创建 worktree
W start --id gx --cli gemini --model m --brief "$T/brief.md" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/gx ] && [ ! -e .hq/workers/gx ] && ok "--cli gemini rejected (removed)" || bad "gemini rejected" "rc=$rc"
# 后端目录里每个 CLI 都有假 CLI（测试覆盖约定）
miss=""; for f in "$HERE"/skills/hq/scripts/backends/*.sh; do c=$(basename "$f" .sh); b=$c; [ $c = cursor ] && b=cursor-agent; [ $c = antigravity ] && b=agy; [ -x "$HERE/tests/fixtures/fake-cli/$b" ] || miss="$miss $c"; done
[ -z "$miss" ] && ok "every backend has a fake CLI" || bad "fake CLI missing" "$miss"

# 8b dsh 后端：headless --json，模型经 --patch + HQ_DSH_* 传入，medium 映射为 high，workspace-write 代提交
W start --id ds1 --cli dsh --model deepseek-flash --effort low --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ds1 done); [ "$s" = done ] && ok "dsh worker done" || bad "dsh done" "$s"
grep -q -- 'headless --patch .*/backends/dsh.patch.yml --json --permission-mode workspace-write --approval-policy never -' .hq/workers/ds1/out.jsonl && grep -q 'do the task' .hq/workers/ds1/out.jsonl && ok "dsh args and stdin brief" || bad "dsh args" "$(head -1 .hq/workers/ds1/out.jsonl)"
grep -q '"provider":"deepseek-official","model":"deepseek-flash","effort":"low"' .hq/workers/ds1/out.jsonl && ok "dsh model via HQ_DSH_* (default provider)" || bad "dsh env" "$(sed -n 2p .hq/workers/ds1/out.jsonl)"
# (600+40+10)+(200+50+0)=900，cacheRead 不计
u=$(W usage --id ds1); [ "$(jget "$u" tokens)" = 900 ] && [ "$(jget "$u" cost_usd)" = null ] && ok "usage dsh summed over steps (cache read excluded)" || bad "usage dsh" "$u"
FAKE_WRITE=out.txt W start --id ds2 --cli dsh --model myprov/v4-pro --effort high --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ds2 done); grep -q '"provider":"myprov","model":"v4-pro","effort":"high"' .hq/workers/ds2/out.jsonl && grep -q -- '--permission-mode read-only' .hq/workers/ds2/out.jsonl && no_proxy_commit ds2 out.txt && ok "dsh provider/model split, read-only no proxy commit" || bad "dsh ro" "$(sed -n 2p .hq/workers/ds2/out.jsonl) $(cat .hq/workers/ds2/notes 2>&1)"
W start --id ds3 --cli dsh --model m --effort medium --brief "$T/brief.md" >"$T/ds3.err" 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/ds3 ] && grep -q '没有思考深度 medium' "$T/ds3.err" && ok "dsh unsupported effort -> exit 2, nothing created" || bad "dsh effort" "rc=$rc"
FAKE_WRITE=out.txt W start --id ds4 --cli dsh --model m --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ds4 done); [ "$s" = done ] && git show hq/ds4:out.txt >/dev/null 2>&1 && ! grep -q '"effort":"[a-z]' .hq/workers/ds4/out.jsonl && ok "dsh workspace-write proxy commit, no effort env when omitted" || bad "dsh commit" "$s"
W start --id ds5 --cli dsh --model m --brief "$T/brief.md" --sandbox danger-full-access >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/ds5 ] && ok "dsh danger without --allow-dangerous -> exit 2" || bad "dsh danger gate" "rc=$rc"
W start --id ds6 --cli dsh --model m --brief "$T/brief.md" --sandbox danger-full-access --allow-dangerous >/dev/null 2>&1
s=$(wait_state ds6 done); grep -q -- '--permission-mode danger-full-access' .hq/workers/ds6/out.jsonl && ok "dsh danger with --allow-dangerous" || bad "dsh danger" "$s"
printf 'DEEPSEEK_API_KEY=sk-test\n' > "$T/ds.env"; chmod 600 "$T/ds.env"
W start --id ds8 --cli dsh --model m --env-file "$T/ds.env" --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ds8 done); grep -q -- 'backends/dsh-envfile.patch.yml' .hq/workers/ds8/out.jsonl && grep -q 'env 文件为准' .hq/workers/ds8/notes && ok "dsh --env-file -> no saved-credential patch" || bad "dsh envfile" "$s $(head -1 .hq/workers/ds8/out.jsonl)"
FAKE_NO_USAGE=1 FAKE_EXIT=1 W start --id ds7 --cli dsh --model m --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ds7 failed); u=$(W usage --id ds7); [ "$s" = failed ] && [ "$(jget "$u" tokens)" = null ] && ok "dsh failure -> failed, usage null" || bad "dsh fail" "$s $u"

# 8c antigravity 后端（agy）：提示词是 -p 的值；--new-project 隔离当前 worktree 并退出/stop 后清理临时项目 JSON；workspace-write → --sandbox + 代提交；read-only → --mode plan
export HQ_AGY_PROJECTS_DIR="$T/ag-projects"
mkdir -p "$HQ_AGY_PROJECTS_DIR"
printf '{"id":"default-cli-project","name":"CLI Project","projectResources":{"resources":[{"gitFolder":{"folderUri":"file:///other/repo"}}]}}\n' > "$HQ_AGY_PROJECTS_DIR/default-cli-project.json"
printf '{"id":"user-keep","name":"other","projectResources":{"resources":[{"folderUri":"file:///other/repo"}]}}\n' > "$HQ_AGY_PROJECTS_DIR/keep-other.json"
FAKE_WRITE=out.txt W start --id ag1 --cli antigravity --model gemini-x --effort high --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag1 done); [ "$s" = done ] && ok "antigravity worker done" || bad "antigravity done" "$s"
grep -q -- '--output-format stream-json --new-project --model gemini-x --sandbox --effort high -p do the task' .hq/workers/ag1/out.jsonl && grep -q '"prompt","text":"do the task' .hq/workers/ag1/out.jsonl && grep -q '"stdin","text":""' .hq/workers/ag1/out.jsonl && ok "antigravity args (--new-project, brief as -p value, no stdin)" || bad "antigravity args" "$(head -3 .hq/workers/ag1/out.jsonl)"
[ -f "$HQ_AGY_PROJECTS_DIR/default-cli-project.json" ] && [ -f "$HQ_AGY_PROJECTS_DIR/keep-other.json" ] && [ "$(ls "$HQ_AGY_PROJECTS_DIR"/*.json | wc -l | tr -d ' ')" = 2 ] && ok "antigravity cleans temp --new-project JSON, keeps unrelated projects" || bad "antigravity project cleanup" "$(ls "$HQ_AGY_PROJECTS_DIR")"
git show hq/ag1:out.txt >/dev/null 2>&1 && grep -q 'cli-worker' .hq/workers/ag1/notes && ok "antigravity workspace-write proxy commit" || bad "antigravity commit" "$(cat .hq/workers/ag1/notes 2>&1)"
# result.usage：1200+120=1320，cache_read 不计
u=$(W usage --id ag1); [ "$(jget "$u" tokens)" = 1320 ] && [ "$(jget "$u" cost_usd)" = null ] && [ "$(jget "$u" source)" = antigravity:result.usage ] && ok "usage antigravity from result (cache read excluded)" || bad "usage antigravity" "$u"
FAKE_WRITE=out.txt W start --id ag2 --cli antigravity --model gemini-x-low --effort low --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag2 done); grep -q -- '--mode plan' .hq/workers/ag2/out.jsonl && ! grep -q -- '--sandbox' .hq/workers/ag2/out.jsonl && ! grep -q -- '--effort' .hq/workers/ag2/out.jsonl && no_proxy_commit ag2 out.txt && ok "antigravity read-only -> --mode plan; suffixed model drops --effort" || bad "antigravity ro" "$(head -1 .hq/workers/ag2/out.jsonl) $(cat .hq/workers/ag2/notes 2>&1)"
FAKE_NO_RESULT=1 W start --id ag3 --cli antigravity --model m --effort low --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag3 done); u=$(W usage --id ag3); [ "$(jget "$u" tokens)" = 1320 ] && [ "$(jget "$u" source)" = antigravity:step_update.usage ] && ok "usage antigravity summed over steps without result" || bad "usage antigravity steps" "$u"
W start --id ag4 --cli antigravity --model m --brief "$T/brief.md" --sandbox danger-full-access >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/ag4 ] && ok "antigravity danger without --allow-dangerous -> exit 2" || bad "antigravity danger gate" "rc=$rc"
W start --id ag5 --cli antigravity --model m --brief "$T/brief.md" --sandbox danger-full-access --allow-dangerous >/dev/null 2>&1
s=$(wait_state ag5 done); grep -q -- '--dangerously-skip-permissions' .hq/workers/ag5/out.jsonl && ! grep -q -- '--effort' .hq/workers/ag5/out.jsonl && ok "antigravity danger with --allow-dangerous, no effort when omitted" || bad "antigravity danger" "$s"
FAKE_NO_USAGE=1 FAKE_EXIT=3 W start --id ag6 --cli antigravity --model m --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag6 failed); u=$(W usage --id ag6); [ "$s" = failed ] && [ "$(jget "$u" tokens)" = null ] && ! git log --oneline hq/ag6 | grep -q 'cli-worker' && ok "antigravity failure -> failed, usage null, no proxy commit" || bad "antigravity fail" "$s $u"
W start --id ag8 --cli antigravity --model gemini-x --effort none --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag8 done); [ "$s" = done ] && grep -q -- '--effort none' .hq/workers/ag8/out.jsonl && ok "antigravity accepts --effort none" || bad "antigravity effort none" "$(head -1 .hq/workers/ag8/out.jsonl)"
# 指定的深度做不到就拒绝，什么都不建：不就近换档，也不悄悄用默认档
refuse() { # <id> <cli> <模型> <深度>
  W start --id "$1" --cli "$2" --model "$3" --effort "$4" --brief "$T/brief.md" >"$T/$1.err" 2>&1
  [ $? -eq 2 ] && [ ! -e ".hq/worktrees/$1" ] && [ ! -e ".hq/workers/$1" ] && grep -q '没有启动。换一个有的深度' "$T/$1.err" && ok "$2 $3 refuses --effort $4" || bad "effort refusal $1" "$(cat "$T/$1.err")"
}
refuse ag7 antigravity gemini-pro-orchestrator-neon low
refuse ag8b antigravity gemini-4-hydrogen max
refuse ag8c antigravity claude-opus-5-5 xhigh
refuse ag8f antigravity gemini-x-low high
refuse ki8 kimi kimi-code/k3 high
refuse cu8 cursor m high
refuse oc8 opencode p/m#max low
refuse cl8 claude claude-opus-4-6 xhigh
W start --id ag8d --cli antigravity --model gemini-4-carbon --effort medium --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag8d done); grep -q -- '--effort medium -p' .hq/workers/ag8d/out.jsonl && ok "antigravity passes a supported effort" || bad "antigravity effort" "$s"
# run：一条命令派一个并等它结束
out=$(FAKE_WRITE=out.txt W run --id run1 --cli codex --model m1 --effort low --brief "$T/brief.md" --timeout 1 2>/dev/null); rc=$?
[ $rc -eq 0 ] && [ "$(jget "$out" event)" = finished ] && git show hq/run1:out.txt >/dev/null 2>&1 && ok "run starts one worker and waits for it" || bad "run" "rc=$rc $out"
out=$(FAKE_DENIED=1 W run --id run3 --cli claude --model m1 --brief "$T/brief.md" --timeout 1 2>/dev/null); rc=$?
[ $rc -eq 1 ] && [ "$(jget "$(W status --id run3)" state)" = failed ] && printf %s "$out" | grep -q '2 次操作被拒（Bash、Write）' && ok "run: permission denied and nothing changed is a failure" || bad "run denied" "rc=$rc $out"
out=$(FAKE_DENIED=1 FAKE_WRITE=out.txt W run --id run4 --cli claude --model m1 --brief "$T/brief.md" --timeout 1 2>/dev/null); rc=$?
[ $rc -eq 0 ] && [ "$(jget "$(W status --id run4)" state)" = done ] && ok "run: a denied step with real changes still counts" || bad "run denied with changes" "rc=$rc $out"
FAKE_EXIT=3 W run --id run5 --cli codex --model m1 --brief "$T/brief.md" --timeout 1 >/dev/null 2>&1; [ $? -eq 1 ] && ok "run: a failed worker gives exit 1" || bad "run failed worker" "rc"
W run --id run2 --cli dsh --model m --effort medium --brief "$T/brief.md" >/dev/null 2>&1; [ $? -eq 2 ] && ok "run: a refused start does not wait" || bad "run refused" "rc"
FAKE_INTERRUPTED=1 FAKE_NO_USAGE=1 FAKE_EXIT=143 W start --id ag9 --cli antigravity --model m --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag9 failed); u=$(W usage --id ag9); [ "$s" = failed ] && [ "$(jget "$u" tokens)" = null ] && [ "$(jget "$u" source)" = null ] && ok "antigravity interrupted 0-usage ERROR -> usage null" || bad "antigravity interrupted null" "$s $u"
FAKE_INTERRUPTED=1 FAKE_EXIT=143 W start --id ag10 --cli antigravity --model m --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag10 failed); u=$(W usage --id ag10); [ "$s" = failed ] && [ "$(jget "$u" tokens)" = 1320 ] && [ "$(jget "$u" source)" = antigravity:step_update.usage ] && ok "antigravity interrupted after steps -> falls back to step_update.usage" || bad "antigravity interrupted steps" "$s $u"
FAKE_SLEEP=60 W start --id ag11 --cli antigravity --model m --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
sleep 0.5; W stop --id ag11 >/dev/null 2>&1
[ "$(ls "$HQ_AGY_PROJECTS_DIR"/*.json | wc -l | tr -d ' ')" = 2 ] && ok "antigravity stop cleans temp --new-project JSON" || bad "antigravity stop cleanup" "$(ls "$HQ_AGY_PROJECTS_DIR")"
unset HQ_AGY_PROJECTS_DIR

# 8d kimi 后端（Kimi Code CLI）：提示词是 -p 的值；没有沙箱，read-only 拒绝；用量读会话 wire.jsonl
export KIMI_CODE_HOME="$T/kimihome"
FAKE_WRITE=out.txt W start --id ki1 --cli kimi --model kimi-code/k3 --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ki1 done); [ "$s" = done ] && ok "kimi worker done" || bad "kimi done" "$s"
grep -q -- '--output-format stream-json -m kimi-code/k3 -p do the task' .hq/workers/ki1/out.jsonl && grep -q '"prompt","text":"do the task' .hq/workers/ki1/out.jsonl && grep -q '"stdin","text":""' .hq/workers/ki1/out.jsonl && ! grep -q -- '--effort\|--yolo\|--auto' .hq/workers/ki1/out.jsonl && ok "kimi args, brief as -p value, no effort/mode flags" || bad "kimi args" "$(head -3 .hq/workers/ki1/out.jsonl)"
grep -q '没有沙箱' .hq/workers/ki1/notes && git show hq/ki1:out.txt >/dev/null 2>&1 && ok "kimi notes: no sandbox; leftover changes proxy-committed" || bad "kimi notes" "$(cat .hq/workers/ki1/notes 2>&1)"
# (1000+50+20)+(300+30)+(100+10)=1510，inputCacheRead 不计，token_counting 不计，子 agent 计入
u=$(W usage --id ki1); [ "$(jget "$u" tokens)" = 1510 ] && [ "$(jget "$u" source)" = kimi:wire.usage.record ] && ok "usage kimi from session wire (all agents, cache read excluded)" || bad "usage kimi" "$u"
W start --id ki2 --cli kimi --model m --sandbox read-only --brief "$T/brief.md" >"$T/ki2.out" 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/ki2 ] && [ ! -e .hq/workers/ki2 ] && grep -q '无法保证只读' "$T/ki2.out" && ok "kimi read-only -> exit 2, nothing created" || bad "kimi ro" "rc=$rc $(cat "$T/ki2.out")"
W start --id ki3 --cli kimi --model m --brief "$T/brief.md" --sandbox danger-full-access >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/ki3 ] && ok "kimi danger without --allow-dangerous -> exit 2" || bad "kimi danger gate" "rc=$rc"
FAKE_NO_USAGE=1 FAKE_EXIT=1 W start --id ki4 --cli kimi --model m --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ki4 failed); u=$(W usage --id ki4); [ "$s" = failed ] && [ "$(jget "$u" tokens)" = null ] && ok "kimi failure -> failed, usage null without session" || bad "kimi fail" "$s $u"
unset KIMI_CODE_HOME

# 9 v0.5.0 --env-file / --label（辅助执行者，如 Kimi 经 claude CLI）
printf 'ANTHROPIC_BASE_URL=https://kimi.example/anthropic\nANTHROPIC_AUTH_TOKEN=sekret-123\n' > "$T/kimi.env"; chmod 600 "$T/kimi.env"
out=$(W start --id km --cli claude --model kimi-x --env-file "$T/kimi.env" --label kimi --brief "$T/brief.md" 2>&1)
s=$(wait_state km done); [ "$s" = done ] && grep -q 'kimi.example/anthropic' .hq/workers/km/out.jsonl && ok "env-file injected into worker" || bad "env-file injected" "$s $(head -3 .hq/workers/km/out.jsonl)"
! grep -rq 'sekret-123' .hq/workers/km/cmd .hq/workers/km/log <(echo "$out") $( [ -f .hq/workers/km/notes ] && echo .hq/workers/km/notes ) && grep -q 'env_file=' .hq/workers/km/cmd && ok "secret not in cmd/log/output, cmd records path" || bad "secret leak" "$(cat .hq/workers/km/cmd)"
[ -z "${ANTHROPIC_AUTH_TOKEN:-}" ] && ok "env-file does not leak into caller" || bad "caller env" "set"
[ "$(jget "$out" label)" = kimi ] && [ "$(jget "$(W status --id km)" label)" = kimi ] && [ "$(jget "$(W usage --id km)" label)" = kimi ] && [ "$(jget "$(W usage --id km)" tokens)" = 150 ] && ok "label in start/status/usage" || bad "label" "$(W status --id km) $(W usage --id km)"
[ "$(jget "$(W status --id k1)" label)" = null ] && [ "$(jget "$(W usage --id k1)" label)" = null ] && ok "label null when not given" || bad "label null" "$(W status --id k1)"
chmod 644 "$T/kimi.env"
W start --id kp --cli claude --model m --env-file "$T/kimi.env" --brief "$T/brief.md" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/kp ] && ok "env-file readable by others -> exit 2, nothing created" || bad "env-file perms" "rc=$rc"

# 10 v0.23.0 代提交对所有可写档位默认开启，且在沙箱外禁用钩子；宿主沙箱探测；Codex 放行规则
FAKE_WRITE=out.txt W start --id cl1 --cli claude --model m --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state cl1 done); [ "$s" = done ] && git show hq/cl1:out.txt >/dev/null 2>&1 && [ -z "$(git -C .hq/worktrees/cl1 status --porcelain)" ] && ok "claude workspace-write: leftover changes proxy-committed (default for all backends)" || bad "claude proxy commit" "$s $(cat .hq/workers/cl1/log)"
FAKE_WRITE=out.txt W start --id cl2 --cli claude --model m --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state cl2 done); [ "$s" = done ] && ! git show hq/cl2:out.txt >/dev/null 2>&1 && ok "read-only: no proxy commit" || bad "read-only no commit" "$s"
# 钩子：core.hooksPath 指向仓库内目录（如 husky），worker 能改；代提交必须不执行它
mkdir -p "$T/hooks"; printf '#!/bin/sh\ntouch "%s/HOOK_RAN"\nexit 1\n' "$T" > "$T/hooks/pre-commit"; cp "$T/hooks/pre-commit" "$T/hooks/post-commit"; chmod +x "$T/hooks/"*
git config core.hooksPath "$T/hooks"
FAKE_WRITE=out.txt W start --id hk1 --cli codex --model m --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state hk1 done); [ "$s" = done ] && git show hq/hk1:out.txt >/dev/null 2>&1 && [ ! -e "$T/HOOK_RAN" ] && ok "proxy commit skips hooks (pre/post-commit not run)" || bad "proxy commit hooks" "$s hook=$( [ -e "$T/HOOK_RAN" ] && echo ran) $(cat .hq/workers/hk1/log)"
git config --unset core.hooksPath
# 宿主沙箱：.git 写不了、或沙箱禁网 -> 退出码 3，什么都不建
gcd=$(cd "$(git rev-parse --git-common-dir)" && pwd)
chmod a-w "$gcd"
W start --id sb1 --cli codex --model m --brief "$T/brief.md" >"$T/sb1.out" 2>&1; rc=$?
chmod u+w "$gcd"
[ $rc -eq 3 ] && ! git show-ref --verify --quiet refs/heads/hq/sb1 && [ ! -e .hq/worktrees/sb1 ] && [ ! -e .hq/workers/sb1 ] && grep -q 'codex-rules' "$T/sb1.out" && ! ls "$gcd"/hq-probe.* >/dev/null 2>&1 && ok "unwritable .git -> exit 3 with fix hint, nothing created" || bad "host sandbox .git" "rc=$rc $(cat "$T/sb1.out")"
chmod a-w "$gcd"
CODEX_SANDBOX=seatbelt CODEX_SANDBOX_NETWORK_DISABLED=1 W start --id sb2 --cli codex --model m --brief "$T/brief.md" >"$T/sb2.out" 2>&1; rc=$?
chmod u+w "$gcd"
[ $rc -eq 3 ] && [ ! -e .hq/worktrees/sb2 ] && grep -q '不能联网' "$T/sb2.out" && grep -q 'seatbelt' "$T/sb2.out" && ok "sandboxed + no network -> exit 3 naming both" || bad "host sandbox net" "rc=$rc $(cat "$T/sb2.out")"
# 只有禁网变量、.git 可写（经放行规则在沙箱外运行）：不拒绝，只在 notes 提醒
CODEX_SANDBOX_NETWORK_DISABLED=1 W start --id sb3 --cli codex --model m --brief "$T/brief.md" >/dev/null 2>&1; rc=$?
s=$(wait_state sb3 done); [ $rc -eq 0 ] && [ "$s" = done ] && grep -q 'CODEX_SANDBOX_NETWORK_DISABLED' .hq/workers/sb3/notes && ok "network env only -> runs, warns in notes" || bad "net env only" "rc=$rc $s"
# codex-rules：默认放行本脚本的绝对路径；只收绝对路径
r=$(W codex-rules); [ $? -eq 0 ] && grep -qF "\"bash\", [\"$SCRIPT\"]" <<<"$r" && grep -q '"git", "worktree"' <<<"$r" && ! grep -q '"push"' <<<"$r" && ok "codex-rules default: own path, git writes, no push" || bad "codex-rules" "$r"
r=$(W codex-rules /x/cli-worker.sh "/y z/cli-worker.sh"); grep -qF '["/x/cli-worker.sh", "/y z/cli-worker.sh"]' <<<"$r" && ok "codex-rules multiple paths" || bad "codex-rules multi" "$r"
chk3() { W codex-rules "$@" >/dev/null 2>&1; [ $? -eq 2 ] && ok "codex-rules rejects: $*" || bad "codex-rules rejects: $*" "rc!=2"; }
chk3 rel/cli-worker.sh; chk3 '/a"b/cli-worker.sh'
# PATH 前面是假 codex：找真的 codex（跳过 fixtures 目录）
real_codex() { local p IFS=:; for p in $PATH; do [ "$p" = "$HERE/tests/fixtures/fake-cli" ] && continue; [ -x "$p/codex" ] && { echo "$p/codex"; return; }; done; }
RC=$(real_codex)
if [ -n "$RC" ] && "$RC" execpolicy --help >/dev/null 2>&1 </dev/null; then
  W codex-rules /x/cli-worker.sh > "$T/hq.rules"
  d() { "$RC" execpolicy check --rules "$T/hq.rules" -- "$@" 2>/dev/null </dev/null | python3 -c 'import json,sys;print(json.load(sys.stdin).get("decision","none"))' 2>/dev/null; }
  [ "$(d bash /x/cli-worker.sh start --id a)" = allow ] && [ "$(d git commit -m x)" = allow ] && [ "$(d git worktree add -b hq/a x HEAD)" = allow ] && [ "$(d git push)" = none ] && [ "$(d git branch -D x)" = none ] \
    && ok "codex execpolicy accepts rules and matches as intended" || bad "codex execpolicy" "$("$RC" execpolicy check --rules "$T/hq.rules" -- git commit 2>&1 | head -3)"
else echo "SKIP: codex 未安装，跳过 execpolicy 实测"; fi

# 7 非法参数 → 2
chk() { local name=$1; shift; W "$@" >/dev/null 2>&1; local rc=$?; [ $rc -eq 2 ] && ok "invalid args exit 2: $name" || bad "invalid args exit 2: $name" "rc=$rc"; }
chk "no command"
chk "unknown command" bogus
chk "start missing args" start --id x
chk "bad cli" start --id x --cli foo --model m --brief "$T/brief.md"
chk "bad id" start --id 'a b' --cli codex --model m --brief "$T/brief.md"
chk "missing brief file" start --id x --cli codex --model m --brief "$T/none"
chk "bad sandbox" start --id x --cli codex --model m --brief "$T/brief.md" --sandbox yolo
chk "unknown flag" status --id x --zzz 1
chk "status without id" status
chk "missing env file" start --id x --cli claude --model m --brief "$T/brief.md" --env-file "$T/none.env"
chk "bad label" start --id x --cli claude --model m --brief "$T/brief.md" --label "a b"

echo "----"
echo "SUMMARY: $pass passed, $fail failed"
[ $fail -eq 0 ]
