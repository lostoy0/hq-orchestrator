# dsh 后端：DeepSeek Harness 的 `dsh headless`。已实机核实（桌面版 0.2.2-rc.5 自带 CLI，macOS，2026-12-04）：
#   headless 的 --json、--permission-mode read-only|workspace-write|danger-full-access、--approval-policy never、
#   "-"（stdin）、--patch；status 事件的 usage 字段（inputTokens 不含 cacheReadTokens，按步给出，需相加）。
# - headless 没有 --model：用 backends/dsh.patch.yml 覆盖 agent-default-model，模型经环境变量 HQ_DSH_* 传入。
#   --model 写 <provider>/<model>（list_subagent_models 的写法）；不带 provider 时用 deepseek-official。
# - --effort：DeepSeek 只认 off|low|high|max，没有 medium；medium 按“宁可一次做对”映射为 high，记入 notes。
# - 沙箱只管文件写入，不限网络（dsh 设计如此）。workspace-write 下沙箱不能写主仓库 .git（worktree 的 git 目录在那里），
#   由 cli-worker 在沙箱外代提交；不用 --add-dir <.git>，因为那会放开钩子和配置。
# - 非交互没有审批通道：一律加 --approval-policy never，越权操作直接被拒，不会卡住等待。
# - 桌面版不把 dsh 放进 PATH：PATH 里没有时用 HQ_DSH_BIN，再找 macOS 桌面版自带的 CLI。
be_argv() {
  local bin=${HQ_DSH_BIN:-} app="/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh"
  if [ -z "$bin" ]; then
    if command -v dsh >/dev/null 2>&1; then bin=dsh
    elif [ -x "$app" ]; then bin=$app
    else bin=dsh
    fi
  fi
  local prov=deepseek-official model=$MODEL eff=$EFFORT
  case $MODEL in */*) prov=${MODEL%%/*}; model=${MODEL#*/};; esac
  case $eff in
    ""|off|low|high|max) ;;
    medium) eff=high; NOTES="${NOTES}dsh/DeepSeek 没有 medium 思考深度，按 high 运行；";;
    *) NOTES="${NOTES}dsh 不支持思考深度 ${EFFORT}（只有 off|low|high|max）；"; return 2;;
  esac
  argv=(env "HQ_DSH_PROVIDER=$prov" "HQ_DSH_MODEL=$model")
  [ -n "$eff" ] && argv+=("HQ_DSH_EFFORT=$eff")
  local patch=dsh.patch.yml
  # 显式给了 --env-file 时，以它为准：不打开凭据存储，免得桌面端保存的密钥优先于 env 文件里的密钥
  if [ -n "${ENV_FILE:-}" ]; then patch=dsh-envfile.patch.yml; NOTES="${NOTES}给了 --env-file，dsh 不用桌面端保存的凭据，以 env 文件为准；"; fi
  argv+=("$bin" headless --patch "$BE_DIR/$patch" --json --permission-mode "$SANDBOX" --approval-policy never -)
  if [ "$SANDBOX" = workspace-write ]; then
    NOTES="${NOTES}dsh 沙箱不能写主仓库 .git，worker 无法自行提交：退出码 0 时由 cli-worker 在沙箱外把 worktree 改动提交到 hq/<id>；"
  fi
  STDIN_SRC=brief
}
# 实际隔离能力（cli-worker 启动前核对）：dsh 的沙箱只管文件写入，不限网络
be_isolation() {
  case $SANDBOX in
    read-only) echo "read-only dsh 的 OS 沙箱：不能写文件（不限网络）";;
    workspace-write) echo "workspace-write dsh 的 OS 沙箱：只能写工作区和临时目录，写不了主仓库 .git（不限网络）";;
    *) echo "danger-full-access 不设沙箱";;
  esac
}
be_usage() {
  python3 -I - "$1" <<'PY'
import sys,json
def n(x): return x if isinstance(x,(int,float)) and not isinstance(x,bool) else None
tokens=None; source=None
for line in open(sys.argv[1],encoding="utf-8",errors="replace"):
    try: o=json.loads(line)
    except Exception: continue
    if not isinstance(o,dict) or o.get("type")!="status": continue
    u=o.get("usage")
    if not isinstance(u,dict): continue
    # 每步一条：inputTokens 已不含 cacheReadTokens；口径 input + output + cache_write
    parts=[n(u.get("inputTokens")),n(u.get("outputTokens")),n(u.get("cacheWriteTokens"))]
    if any(p is not None for p in parts):
        tokens=(tokens or 0)+int(sum(p for p in parts if p is not None)); source="dsh:status.usage"
print(json.dumps({"tokens":tokens,"cost_usd":None,"source":source}))
PY
}
