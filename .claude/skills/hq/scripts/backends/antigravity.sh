# antigravity 后端：Antigravity CLI（agy）打印模式。已实机核实（agy 1.5.26，macOS，2026-12-08）：
#   - 提示词必须是 -p 的值（-p 不读 stdin，后面紧跟别的参数会被当成提示词并报错），所以简报作为 -p 的值传入；
#   - --output-format stream-json 每行一个事件，最后一行 {"event":"result","result":{"status","response","usage"}}；
#   - read-only → --mode plan：只在 ~/.gemini/antigravity-cli/brain 下写计划，工作区不变，命令被自动拒绝，退出码 0；
#   - workspace-write → --sandbox：能写工作区文件，命令在沙箱里跑，不能写 .git（index.lock: Operation not permitted），
#     不联网（curl 退出码 7）；无界面模式下需要提权的命令被自动拒绝；
#   - danger-full-access → --dangerously-skip-permissions：只按 --help 核对，未实跑；
#   - `agy models` 列出的模型 ID 带思考深度后缀（如 gemini-4-hydrogen-high），这时再传 --effort 会报
#     "conflicts with --effort"；用不带后缀的名字（gemini-4-hydrogen）加 --effort low|medium|high|xhigh|max 可以；
#   - --mode auto 对部分账号不可用（会退回默认模式并告警），不使用；服务端容量不足时报 503、退出码 3，可稍后重试。
be_argv() {
  argv=("${HQ_AGY_BIN:-agy}" --output-format stream-json --model "$MODEL")
  case $SANDBOX in
    read-only) argv+=(--mode plan)
      NOTES="${NOTES}antigravity read-only 用 --mode plan：不改工作区、不能跑命令，结论只在 out.jsonl 的 result.response 里；";;
    workspace-write) argv+=(--sandbox)
      BE_COMMIT=1
      NOTES="${NOTES}antigravity 沙箱不能写 .git、不联网，worker 无法自行提交：退出码 0 时由 cli-worker 在沙箱外把 worktree 改动提交到 hq/<id>；";;
    danger-full-access) argv+=(--dangerously-skip-permissions);;
  esac
  if [ -n "$EFFORT" ]; then
    if [[ $MODEL =~ -(low|medium|high|xhigh|max)$ ]]; then
      [ "${BASH_REMATCH[1]}" = "$EFFORT" ] || NOTES="${NOTES}antigravity 模型名 ${MODEL} 已含思考深度，忽略 --effort ${EFFORT}（要换深度请换模型名或用不带后缀的名字）；"
    else
      case $EFFORT in
        low|medium|high|xhigh|max) argv+=(--effort "$EFFORT");;
        *) NOTES="${NOTES}antigravity 只支持思考深度 low|medium|high|xhigh|max，忽略 --effort ${EFFORT}；";;
      esac
    fi
  fi
  argv+=(-p "$(cat "$BRIEF")")
  STDIN_SRC=null
}
be_usage() {
  python3 - "$1" <<'PY'
import sys,json
def n(x): return x if isinstance(x,(int,float)) and not isinstance(x,bool) else None
tokens=None; cost=None; source=None
for line in open(sys.argv[1],encoding="utf-8",errors="replace"):
    try: o=json.loads(line)
    except Exception: continue
    if not isinstance(o,dict): continue
    # 实测：result.usage 是各步之和；input_tokens 不含 cache_read_tokens，output_tokens 已含 thinking_tokens
    # （total_tokens = input + output），没有 cache_write 概念，不给费用。没有 result 行（被中止）时按各步累加。
    if o.get("event")=="result" and isinstance(o.get("result"),dict):
        u=o["result"].get("usage")
        if isinstance(u,dict):
            i=n(u.get("input_tokens")); out=n(u.get("output_tokens"))
            if i is not None or out is not None:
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
