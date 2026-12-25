# kimi 后端：Kimi Code CLI（kimi）打印模式。已实机核实（kimi 2.7.3，macOS，2026-12-08；用 CLI 里配置的
# DeepSeek/deepseek-flash 跑通，Kimi 自家模型因账号订阅不含 Kimi Code 返回 403 provider.auth_error，未跑通）：
#   - 提示词是 -p 的值；--output-format stream-json 每行一个对象：{"role":"assistant","content":…}、
#     最后一行 {"role":"meta","type":"session.resume_hint","session_id":…}；输出里没有用量；
#   - -p 不能和 --yolo / --auto / --plan 同用（报 "Cannot combine --prompt with …"）；官方文档：打印模式一律按 auto
#     （Never Ask）跑，文件和命令全部自动放行，只有 config.toml 的 [[permission.rules]] deny 规则仍生效；
#     实测能提交 git、能联网、能写工作区以外的文件，没有沙箱；
#   - 不传 -m 时用 config.toml 的 default_model（可能不是 Kimi 模型），所以总是显式传 --model；
#   - 命令行没有思考深度参数（只能在 config.toml 的 [thinking] effort 或模型的 default_effort 里设）；
#   - 用量写在会话目录 ${KIMI_CODE_HOME:-~/.kimi-code}/sessions/*/<session_id>/agents/*/wire.jsonl 的 usage.record 事件里。
be_argv() {
  argv=("${HQ_KIMI_BIN:-kimi}" --output-format stream-json -m "$MODEL")
  case $SANDBOX in
    read-only)
      NOTES="${NOTES}kimi 打印模式一律自动放行文件和命令（-p 不能和 --plan 同用），无法保证只读；"
      return 2;;
    workspace-write)
      # worker 自己能提交；没提交的剩余改动在退出码 0 时由 cli-worker 代提交（默认行为），保证交付落在 hq/<id>
      NOTES="${NOTES}kimi 没有沙箱：打印模式按 auto 放行全部文件和命令（含工作区以外、联网、git），隔离只靠 worktree 和任务说明；退出码 0 时未提交的改动由 cli-worker 代提交；";;
    danger-full-access) ;;
  esac
  [ -z "$EFFORT" ] || { EFFORT_ERR="kimi 命令行不能指定思考深度（--effort ${EFFORT}），只能在 ~/.kimi-code/config.toml 的 [thinking] effort 里设"; return 2; }
  argv+=(-p "$(cat "$BRIEF")")
  STDIN_SRC=null
}
# 实际隔离能力（cli-worker 启动前核对）：kimi 打印模式没有沙箱，任何档位实际都是全权限（read-only 另由 be_argv 直接拒绝）
be_isolation() {
  echo "danger-full-access kimi 没有沙箱：打印模式按 auto 放行全部文件和命令，能读写工作区以外的文件、提交 git、执行任意命令并联网"
}
be_usage() {
  python3 -I - "$1" "${KIMI_CODE_HOME:-$HOME/.kimi-code}" <<'PY'
import sys,json,glob,os
def n(x): return x if isinstance(x,(int,float)) and not isinstance(x,bool) else None
sid=None
for line in open(sys.argv[1],encoding="utf-8",errors="replace"):
    try: o=json.loads(line)
    except Exception: continue
    if isinstance(o,dict) and o.get("type")=="session.resume_hint" and isinstance(o.get("session_id"),str):
        sid=o["session_id"]
tokens=None; source=None
if sid and all(c.isalnum() or c in "_-" for c in sid):
    # 每个 agent（主 agent 和子 agent）各有一个 wire.jsonl；usage.record 的 usage：inputOther 不含缓存，
    # inputCacheRead 不计，inputCacheCreation 计入（统一口径 input + output + cache_write）
    for f in glob.glob(os.path.join(sys.argv[2],"sessions","*",sid,"agents","*","wire.jsonl")):
        for line in open(f,encoding="utf-8",errors="replace"):
            try: o=json.loads(line)
            except Exception: continue
            if not isinstance(o,dict) or o.get("type")!="usage.record" or not isinstance(o.get("usage"),dict): continue
            u=o["usage"]
            tokens=(tokens or 0)+int((n(u.get("inputOther")) or 0)+(n(u.get("output")) or 0)+(n(u.get("inputCacheCreation")) or 0))
            source="kimi:wire.usage.record"
print(json.dumps({"tokens":tokens,"cost_usd":None,"source":source}))
PY
}
