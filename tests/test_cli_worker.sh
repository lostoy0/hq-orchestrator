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
FAKE_WRITE=out.txt W start --id cw2 --cli codex --model m1 --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state cw2 done); ! git show hq/cw2:out.txt >/dev/null 2>&1 && ! grep -q 'cli-worker' .hq/workers/cw2/notes 2>/dev/null && ok "codex read-only -> no proxy commit" || bad "codex read-only commit" "$s"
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

# 8 v0.4.2 新后端：opencode / gemini / cursor
W start --id o1 --cli opencode --model prov/mod --effort medium --brief "$T/brief.md" >"$T/o1.out" 2>&1
s=$(wait_state o1 done); [ "$s" = done ] && ok "opencode worker done" || bad "opencode done" "$s"
grep -q -- 'run --model prov/mod#medium --format json --title hq/o1 --auto' .hq/workers/o1/out.jsonl && grep -q 'do the task' .hq/workers/o1/out.jsonl && ok "opencode args (#effort, --auto) and stdin brief" || bad "opencode args" "$(head -1 .hq/workers/o1/out.jsonl)"
grep -q '"notes"' "$T/o1.out" && grep -q 'auto' .hq/workers/o1/notes && ok "opencode workspace-write writes notes" || bad "opencode notes" "$(cat "$T/o1.out")"
# (100+20+5+30)+(50+10+0+0)=215，cache.read 不计；cost 0.03
u=$(W usage --id o1); [ "$(jget "$u" tokens)" = 215 ] && [ "$(jget "$u" cost_usd)" = 0.03 ] && ok "usage opencode summed over steps" || bad "usage opencode" "$u"
W start --id o2 --cli opencode --model p/m#max --effort low --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state o2 done); grep -q -- '--model p/m#max ' .hq/workers/o2/out.jsonl && grep -q -- '--agent plan' .hq/workers/o2/out.jsonl && ! grep -q -- '--auto' .hq/workers/o2/out.jsonl && ok "opencode read-only -> --agent plan, explicit variant kept" || bad "opencode ro" "$(head -1 .hq/workers/o2/out.jsonl)"

W start --id g1 --cli gemini --model gm --effort high --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state g1 done); [ "$s" = done ] && ok "gemini worker done" || bad "gemini done" "$s"
grep -q -- '-m gm --output-format stream-json --approval-mode auto_edit -p' .hq/workers/g1/out.jsonl && grep -q 'do the task' .hq/workers/g1/out.jsonl && ok "gemini args and stdin brief" || bad "gemini args" "$(head -1 .hq/workers/g1/out.jsonl)"
grep -q '忽略 --effort high' .hq/workers/g1/notes && ok "gemini notes effort ignored" || bad "gemini notes" "$(cat .hq/workers/g1/notes 2>&1)"
# (1200-800)+100=500
u=$(W usage --id g1); [ "$(jget "$u" tokens)" = 500 ] && [ "$(jget "$u" cost_usd)" = null ] && ok "usage gemini (cached excluded)" || bad "usage gemini" "$u"
W start --id g2 --cli gemini --model gm --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state g2 done); grep -q -- '--approval-mode plan' .hq/workers/g2/out.jsonl && ok "gemini read-only -> plan" || bad "gemini ro" "$s"

W start --id u1 --cli cursor --model cm --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state u1 done); [ "$s" = done ] && ok "cursor worker done" || bad "cursor done" "$s"
grep -q -- '-p --output-format stream-json --model cm --force' .hq/workers/u1/out.jsonl && grep -q '"prompt","text":"do the task' .hq/workers/u1/out.jsonl && grep -q '"stdin","text":""' .hq/workers/u1/out.jsonl && ok "cursor args, brief as positional prompt, no stdin" || bad "cursor args" "$(head -3 .hq/workers/u1/out.jsonl)"
u=$(W usage --id u1); [ "$(jget "$u" tokens)" = 350 ] && ok "usage cursor (cache read excluded)" || bad "usage cursor" "$u"
W start --id u2 --cli cursor --model cm --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state u2 done); ! grep -q -- '--force' .hq/workers/u2/out.jsonl && ok "cursor read-only -> no --force" || bad "cursor ro" "$s"

for c in opencode gemini cursor; do
  W start --id dd-$c --cli $c --model m/m --brief "$T/brief.md" --sandbox danger-full-access >/dev/null 2>&1; rc=$?
  [ $rc -eq 2 ] && [ ! -e .hq/worktrees/dd-$c ] && ok "$c danger without --allow-dangerous -> exit 2" || bad "$c danger gate" "rc=$rc"
done
W start --id dg --cli gemini --model m --brief "$T/brief.md" --sandbox danger-full-access --allow-dangerous >/dev/null 2>&1
s=$(wait_state dg done); grep -q -- '--approval-mode yolo' .hq/workers/dg/out.jsonl && ok "gemini danger -> yolo with --allow-dangerous" || bad "gemini danger" "$s"
FAKE_NO_USAGE=1 W start --id on --cli opencode --model p/m --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state on done); u=$(W usage --id on); [ "$(jget "$u" tokens)" = null ] && ok "usage opencode null without step_finish" || bad "usage opencode null" "$u"
# 后端目录里每个 CLI 都有假 CLI（测试覆盖约定）
miss=""; for f in "$HERE"/skills/hq/scripts/backends/*.sh; do c=$(basename "$f" .sh); b=$c; [ $c = cursor ] && b=cursor-agent; [ -x "$HERE/tests/fixtures/fake-cli/$b" ] || miss="$miss $c"; done
[ -z "$miss" ] && ok "every backend has a fake CLI" || bad "fake CLI missing" "$miss"

# 8b dsh 后端：headless --json，模型经 --patch + HQ_DSH_* 传入，medium 映射为 high，workspace-write 代提交
W start --id ds1 --cli dsh --model deepseek-flash --effort low --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ds1 done); [ "$s" = done ] && ok "dsh worker done" || bad "dsh done" "$s"
grep -q -- 'headless --patch .*/backends/dsh.patch.yml --json --permission-mode workspace-write --approval-policy never -' .hq/workers/ds1/out.jsonl && grep -q 'do the task' .hq/workers/ds1/out.jsonl && ok "dsh args and stdin brief" || bad "dsh args" "$(head -1 .hq/workers/ds1/out.jsonl)"
grep -q '"provider":"deepseek-official","model":"deepseek-flash","effort":"low"' .hq/workers/ds1/out.jsonl && ok "dsh model via HQ_DSH_* (default provider)" || bad "dsh env" "$(sed -n 2p .hq/workers/ds1/out.jsonl)"
# (600+40+10)+(200+50+0)=900，cacheRead 不计
u=$(W usage --id ds1); [ "$(jget "$u" tokens)" = 900 ] && [ "$(jget "$u" cost_usd)" = null ] && ok "usage dsh summed over steps (cache read excluded)" || bad "usage dsh" "$u"
W start --id ds2 --cli dsh --model myprov/v4-pro --effort medium --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ds2 done); grep -q '"provider":"myprov","model":"v4-pro","effort":"high"' .hq/workers/ds2/out.jsonl && grep -q -- '--permission-mode read-only' .hq/workers/ds2/out.jsonl && grep -q 'medium' .hq/workers/ds2/notes && ! grep -q 'cli-worker' .hq/workers/ds2/notes && ok "dsh provider/model split, medium->high noted, read-only no proxy commit" || bad "dsh ro" "$(sed -n 2p .hq/workers/ds2/out.jsonl) $(cat .hq/workers/ds2/notes 2>&1)"
W start --id ds3 --cli dsh --model m --effort xhigh --brief "$T/brief.md" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/ds3 ] && ok "dsh unsupported effort -> exit 2, nothing created" || bad "dsh effort" "rc=$rc"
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

# 8c agy 后端：简报作为 -p 参数、--mode 映射、effort 透传、用量只取 result 事件、HQ_AGY_BIN 回退
W start --id ag1 --cli agy --model gem-x --effort high --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag1 done); [ "$s" = done ] && ok "agy worker done" || bad "agy done" "$s"
grep -q -- '-p do the task --output-format stream-json --model gem-x --effort high --mode auto' .hq/workers/ag1/out.jsonl && grep -q '"prompt","text":"do the task' .hq/workers/ag1/out.jsonl && grep -q '"stdin","text":""' .hq/workers/ag1/out.jsonl && ok "agy args, brief as -p value, no stdin, effort passed through" || bad "agy args" "$(head -3 .hq/workers/ag1/out.jsonl)"
grep -q '比 workspace-write 宽' .hq/workers/ag1/notes && grep -q '软拒绝' .hq/workers/ag1/notes && grep -q 'cli-worker' .hq/workers/ag1/notes && ok "agy workspace-write -> --mode auto, notes explain" || bad "agy ww notes" "$(cat .hq/workers/ag1/notes 2>&1)"
# result 事件：(1000-500)+50=550；step_update 的 usage（700/500/30 和 300/0/20）不得累加
u=$(W usage --id ag1); [ "$(jget "$u" tokens)" = 550 ] && [ "$(jget "$u" cost_usd)" = null ] && [ "$(jget "$u" source)" = agy:result.usage ] && ok "usage agy from result only (cache_read excluded, steps not summed)" || bad "usage agy" "$u"
W start --id ag2 --cli agy --model gem-x --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag2 done); grep -q -- '--mode plan' .hq/workers/ag2/out.jsonl && ! grep -q -- '--mode auto\|--effort\|--dangerously' .hq/workers/ag2/out.jsonl && ! grep -q 'cli-worker' .hq/workers/ag2/notes 2>/dev/null && ok "agy read-only -> --mode plan, no effort when omitted, no proxy commit" || bad "agy ro" "$s $(sed -n 1p .hq/workers/ag2/out.jsonl)"
W start --id ag3 --cli agy --model gem-x --effort ultra --brief "$T/brief.md" >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/ag3 ] && ! git show-ref --verify --quiet refs/heads/hq/ag3 && ok "agy invalid effort -> exit 2, nothing created" || bad "agy effort" "rc=$rc"
for e in low medium xhigh max; do
  W start --id ae-$e --cli agy --model gem-x --effort $e --sandbox read-only --brief "$T/brief.md" >/dev/null 2>&1
  s=$(wait_state ae-$e done); grep -q -- "--effort $e --mode plan" .hq/workers/ae-$e/out.jsonl && ok "agy effort $e passed through" || bad "agy effort $e" "$s"
done
FAKE_WRITE=out.txt W start --id ag4 --cli agy --model gem-x --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag4 done); [ "$s" = done ] && git show hq/ag4:out.txt >/dev/null 2>&1 && [ -z "$(git -C .hq/worktrees/ag4 status --porcelain)" ] && ok "agy workspace-write changes committed on hq/<id> by cli-worker" || bad "agy commit" "$s"
W start --id ag5 --cli agy --model gem-x --brief "$T/brief.md" --sandbox danger-full-access >/dev/null 2>&1; rc=$?
[ $rc -eq 2 ] && [ ! -e .hq/worktrees/ag5 ] && ok "agy danger without --allow-dangerous -> exit 2" || bad "agy danger gate" "rc=$rc"
W start --id ag6 --cli agy --model gem-x --brief "$T/brief.md" --sandbox danger-full-access --allow-dangerous >/dev/null 2>&1
s=$(wait_state ag6 done); grep -q -- '--dangerously-skip-permissions' .hq/workers/ag6/out.jsonl && ! grep -qE -- '--mode (plan|auto)' .hq/workers/ag6/out.jsonl && ok "agy danger -> --dangerously-skip-permissions with --allow-dangerous" || bad "agy danger" "$s"
FAKE_NO_USAGE=1 FAKE_EXIT=1 FAKE_WRITE=out.txt W start --id ag7 --cli agy --model gem-x --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag7 failed); u=$(W usage --id ag7); [ "$s" = failed ] && [ "$(jget "$u" tokens)" = null ] && ! git show hq/ag7:out.txt >/dev/null 2>&1 && ok "agy failure -> failed, usage null, no proxy commit" || bad "agy fail" "$s $u"
# PATH 里没有 agy：先用 HQ_AGY_BIN，再退回 $HOME/.local/bin/agy
mkdir -p "$T/altbin" "$T/home/.local/bin"
cp "$HERE/tests/fixtures/fake-cli/agy" "$T/altbin/my-agy"; cp "$HERE/tests/fixtures/fake-cli/agy" "$T/home/.local/bin/agy"
NOAGY_PATH="${PATH#"$HERE/tests/fixtures/fake-cli":}"
PATH="$NOAGY_PATH" HQ_AGY_BIN="$T/altbin/my-agy" W start --id ag8 --cli agy --model gem-x --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag8 done); [ "$s" = done ] && grep -q "^$T/altbin/my-agy -p" .hq/workers/ag8/cmd && ok "agy not on PATH -> HQ_AGY_BIN" || bad "agy HQ_AGY_BIN" "$s $(cat .hq/workers/ag8/cmd 2>&1)"
PATH="$NOAGY_PATH" HOME="$T/home" W start --id ag9 --cli agy --model gem-x --brief "$T/brief.md" >/dev/null 2>&1
s=$(wait_state ag9 done); [ "$s" = done ] && grep -q "^$T/home/.local/bin/agy -p" .hq/workers/ag9/cmd && ok "agy not on PATH, no HQ_AGY_BIN -> \$HOME/.local/bin/agy" || bad "agy HOME bin" "$s $(cat .hq/workers/ag9/cmd 2>&1)"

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
