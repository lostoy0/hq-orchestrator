# agy 后端：Google Antigravity CLI（命令 agy）无界面模式。依据官方文档（未实机运行）：
#   https://antigravity.google/docs/cli/headless（-p、--output-format stream-json、--model、--effort、result 事件的 usage）、
#   https://antigravity.google/docs/cli/modes（--mode plan|auto、--dangerously-skip-permissions）、
#   https://antigravity.google/docs/cli/install（默认安装到 ~/.local/bin/agy）、
#   https://antigravity.google/docs/cli/reference（参数表）。
# - 本后端未实机运行；usage 里 input_tokens 是否含 cache_read_tokens 文档没写，未实机核实：
#   示例里 total_tokens = input + output，按 Gemini 惯例视为包含，口径 tokens = max(input - cache_read, 0) + output。
# - text 模式从 stdin 读提示词文档没写：简报作为 -p 的参数传入（同 cursor 后端），STDIN_SRC=null。
# - stream-json：init、若干 step_update（每步带 usage）、末尾一条 result（带本次运行的累计 usage）。
#   只读 event=="result" 那条，不累加 step_update，否则重复计数。没有 cache_write、没有成本字段；thinking_tokens 已含在 output 里。
# - headless 遇到需要审批的操作是“软拒绝”：继续运行、退出码 0、stderr 打印提示，所以退出码 0 不代表任务完成。
# - headless 用缓存凭据，要先交互运行一次 agy 登录；未登录时以 authentication required 报错退出。
# - 二进制默认 ~/.local/bin/agy，可能不在 PATH：PATH 里没有时用 HQ_AGY_BIN，再找 $HOME/.local/bin/agy。
be_argv() {
  local bin=agy
  if ! command -v agy >/dev/null 2>&1; then
    if [ -n "${HQ_AGY_BIN:-}" ]; then bin=$HQ_AGY_BIN
    elif [ -x "$HOME/.local/bin/agy" ]; then bin="$HOME/.local/bin/agy"
    fi
  fi
  case $EFFORT in
    ""|low|medium|high|xhigh|max) ;;
    *) NOTES="${NOTES}agy 不支持思考深度 ${EFFORT}（只有 low|medium|high|xhigh|max）；"; return 2;;
  esac
  argv=("$bin" -p "$(cat "$BRIEF")" --output-format stream-json --model "$MODEL")
  [ -n "$EFFORT" ] && argv+=(--effort "$EFFORT")
  case $SANDBOX in
    read-only) argv+=(--mode plan);;
    workspace-write) argv+=(--mode auto); BE_COMMIT=1
      NOTES="${NOTES}agy --mode auto 比 workspace-write 宽：自动批准工作区内编辑，沙箱外命令由模型自动评估后放行；auto 需要终端沙箱，企业账号不可用，会退回 default，此时命令会被软拒绝（跑不了测试，验证需由主会话补做）；沙箱内命令默认不联网；worktree 的 .git 在工作区外，由 cli-worker 在退出码 0 时代提交到 hq/<id>；";;
    danger-full-access) argv+=(--dangerously-skip-permissions);;
  esac
  STDIN_SRC=null
}
be_usage() {
  python3 - "$1" <<'PY'
import sys,json
def n(x): return x if isinstance(x,(int,float)) and not isinstance(x,bool) else None
tokens=None; source=None
for line in open(sys.argv[1],encoding="utf-8",errors="replace"):
    try: o=json.loads(line)
    except Exception: continue
    if not isinstance(o,dict) or o.get("event")!="result": continue
    r=o.get("result"); u=r.get("usage") if isinstance(r,dict) else None
    if not isinstance(u,dict): continue
    i=n(u.get("input_tokens")); out=n(u.get("output_tokens")); cr=n(u.get("cache_read_tokens")) or 0
    if i is not None or out is not None:
        # 只取 result 事件（step_update 的 usage 是每步的，不累加）；input 按含 cache_read 扣除（未实机核实）
        tokens=int(max((i or 0)-cr,0)+(out or 0)); source="agy:result.usage"
print(json.dumps({"tokens":tokens,"cost_usd":None,"source":source}))
PY
}
