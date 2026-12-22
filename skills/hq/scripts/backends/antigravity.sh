# antigravity 后端：Antigravity CLI（agy）打印模式。已实机核实（agy 1.5.27，macOS，2026-12-09；思考深度部分 agy 1.5.30，2026-12-12；helium 为 agy 1.6.1，2026-12-21）：
#   - 提示词必须是 -p 的值（-p 不读 stdin，后面紧跟别的参数会被当成提示词并报错），所以简报作为 -p 的值传入；
#   - 必须传 --new-project，否则 agy 会加载 ~/.gemini/config/projects/default-cli-project.json 里的历史项目，
#     忽略当前 worktree 并把文件改动落到无关仓库；退出或 stop 后由 be_cleanup 删除 --new-project 建出的临时项目 JSON；
#   - --output-format stream-json 每行一个事件，最后一行 {"event":"result","result":{"status","response","usage"}}；
#   - read-only → --mode plan：只在 ~/.gemini/antigravity-cli/brain 下写计划，工作区不变，命令被自动拒绝，退出码 0；
#   - workspace-write → --sandbox：能写工作区文件，命令在沙箱里跑，不能写 .git（index.lock: Operation not permitted），
#     不联网（curl 退出码 6/7）；无界面模式下需要提权的命令被自动拒绝；
#   - danger-full-access → --dangerously-skip-permissions：已实机核实，可无提示写文件并执行 git commit；
#   - `agy models` 列出的多数模型 ID 带思考深度后缀（如 gemini-4-hydrogen-high）；再传不同的 --effort 报
#     "conflicts with --effort"（同名的可以），所以带后缀时一律不传；gemini-pro-orchestrator* 不支持 --effort（退出码 1）；
#   - 不带后缀的模型名（如 gemini-4-hydrogen）可加 --effort，但只接受该模型族有的档位，其他的报
#     "has no \"<档>\" effort"、退出码 1：helium / hydrogen / neon 为 low–xhigh，carbon 和 claude-opus/sonnet 为 low–high，
#     都没有 none 和 max（agy --help 列的 none|…|max 是总集合）。已知模型族按下面 agy_efforts 就近取档，未知的原样传；
#   - --mode auto 对测试付费账号仍不可用（告警并退回默认模式），不使用；服务端容量不足时报 503、退出码 3，可稍后重试；
#   - 被 stop 中断时 agy 输出 status="ERROR" 且 usage 全 0 的 result 事件，be_usage 忽略该 0 值，退回已完成的 step_update 或 null。
be_argv() {
  argv=("${HQ_AGY_BIN:-agy}" --output-format stream-json --new-project --model "$MODEL")
  case $SANDBOX in
    read-only) argv+=(--mode plan)
      NOTES="${NOTES}antigravity read-only 用 --mode plan：不改工作区、不能跑命令，结论只在 out.jsonl 的 result.response 里；";;
    workspace-write) argv+=(--sandbox)
      NOTES="${NOTES}antigravity 沙箱不能写 .git、不联网，worker 无法自行提交：退出码 0 时由 cli-worker 在沙箱外把 worktree 改动提交到 hq/<id>；";;
    danger-full-access) argv+=(--dangerously-skip-permissions);;
  esac
  if [ -n "$EFFORT" ]; then
    local sup fit
    sup=$(agy_efforts "$MODEL")
    if [[ $MODEL =~ -(low|medium|high|xhigh|max)$ ]]; then
      [ "${BASH_REMATCH[1]}" = "$EFFORT" ] || NOTES="${NOTES}antigravity 模型名 ${MODEL} 已含思考深度，忽略 --effort ${EFFORT}（要换深度请换模型名或用不带后缀的名字）；"
    elif [[ $MODEL == gemini-pro-orchestrator* ]]; then
      NOTES="${NOTES}antigravity 模型 ${MODEL} 不支持 --effort，忽略 --effort ${EFFORT}；"
    else
      case $EFFORT in
        none|low|medium|high|xhigh|max)
          if [ -n "$sup" ]; then
            fit=$(agy_fit_effort "$EFFORT" "$sup")
            [ "$fit" = "$EFFORT" ] || NOTES="${NOTES}antigravity 模型 ${MODEL} 只有思考深度 ${sup// /|}，--effort ${EFFORT} 改用 ${fit}；"
            argv+=(--effort "$fit")
          else
            argv+=(--effort "$EFFORT")
          fi;;
        *) NOTES="${NOTES}antigravity 只支持思考深度 none|low|medium|high|xhigh|max，忽略 --effort ${EFFORT}；";;
      esac
    fi
  fi
  argv+=(-p "$(cat "$BRIEF")")
  STDIN_SRC=null
}
# 不带后缀的模型名能用哪些 --effort（agy 1.5.30 实测，helium 为 1.6.1）；未知模型族输出空串，由 agy 自己校验。
agy_efforts() {
  case $1 in
    gemini-helium|gemini-4-hydrogen|gemini-4-neon) echo "low medium high xhigh";;
    gemini-4-carbon|claude-opus-*|claude-sonnet-*) echo "low medium high";;
    *) echo "";;
  esac
}
# 在支持的档位里取不高于想要的最高一档；没有就取最低一档。
agy_fit_effort() {
  local want=$1 order="none low medium high xhigh max" e i=0 wi=0 best="" lowest=""
  for e in $order; do i=$((i+1)); [ "$e" = "$want" ] && wi=$i; done
  i=0
  for e in $order; do
    i=$((i+1))
    case " $2 " in *" $e "*) [ -z "$lowest" ] && lowest=$e; [ $i -le $wi ] && best=$e;; esac
  done
  echo "${best:-$lowest}"
}
# 实际隔离能力（cli-worker 启动前核对）
be_isolation() {
  case $SANDBOX in
    read-only) echo "read-only --mode plan：不改工作区、命令被自动拒绝";;
    workspace-write) echo "workspace-write --sandbox：能写工作区文件，命令在 OS 沙箱里跑，不能写 .git、不联网";;
    *) echo "danger-full-access --dangerously-skip-permissions：关闭全部权限检查";;
  esac
}
be_cleanup() {
  local wt=$1 pdir="${HQ_AGY_PROJECTS_DIR:-$HOME/.gemini/config/projects}"
  [ -n "$wt" ] && [ -d "$pdir" ] || return 0
  python3 -I - "$wt" "$pdir" <<'PY'
import glob, json, os, pathlib, sys
wt, pdir = sys.argv[1], sys.argv[2]
targets = set()
for p in (os.path.abspath(wt), os.path.realpath(wt)):
    try:
        targets.add(pathlib.Path(p).as_uri().rstrip("/"))
    except ValueError:
        pass
if not targets:
    sys.exit(0)
for f in glob.glob(os.path.join(pdir, "*.json")):
    try:
        with open(f, encoding="utf-8") as fh:
            obj = json.load(fh)
    except Exception:
        continue
    if not isinstance(obj, dict) or obj.get("id") == "default-cli-project":
        continue
    res = (obj.get("projectResources") or {}).get("resources")
    if not isinstance(res, list) or len(res) != 1 or not isinstance(res[0], dict):
        continue
    r0 = res[0]
    uri = r0.get("folderUri") or (r0.get("gitFolder") or {}).get("folderUri")
    if isinstance(uri, str) and uri.rstrip("/") in targets:
        try:
            os.unlink(f)
        except OSError:
            pass
PY
}
be_usage() {
  python3 -I - "$1" <<'PY'
import sys,json
def n(x): return x if isinstance(x,(int,float)) and not isinstance(x,bool) else None
tokens=None; cost=None; source=None
for line in open(sys.argv[1],encoding="utf-8",errors="replace"):
    try: o=json.loads(line)
    except Exception: continue
    if not isinstance(o,dict): continue
    # 实测：result.usage 是各步之和；input_tokens 不含 cache_read_tokens，output_tokens 已含 thinking_tokens
    # （total_tokens = input + output），没有 cache_write 概念，不给费用。被中断/报错且 usage 全 0 时跳过，保留 step_update 累加或 null。
    if o.get("event")=="result" and isinstance(o.get("result"),dict):
        res=o["result"]
        u=res.get("usage")
        if isinstance(u,dict):
            i=n(u.get("input_tokens")); out=n(u.get("output_tokens"))
            if (i is not None or out is not None) and not (res.get("status")=="ERROR" and (i or 0)==0 and (out or 0)==0):
                tokens=int((i or 0)+(out or 0)); source="antigravity:result.usage"
    elif o.get("event")=="step_update" and source!="antigravity:result.usage":
        su=o.get("step_update")
        u=su.get("usage") if isinstance(su,dict) else None
        if isinstance(u,dict) and su.get("state")=="DONE":
            i=n(u.get("input_tokens")) or 0; out=n(u.get("output_tokens")) or 0
            tokens=(tokens or 0)+int(i+out); source="antigravity:step_update.usage"
print(json.dumps({"tokens":tokens,"cost_usd":cost,"source":source}))
PY
}
