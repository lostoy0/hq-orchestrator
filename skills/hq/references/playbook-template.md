# 项目经验手册（PLAYBOOK）

实际使用时放在项目的 `.hq/PLAYBOOK.md`。`/hq` 开始前读它；`/hq-retro` 复盘后更新它。
只写与**本项目**有关的内容。涉及插件本身的改进，走 `/hq-retro` 的插件建议，不要写在这里。

## 授权

用户在这里一次性设定，`/hq` 按此执行，不再逐次询问。没写的项取默认值。

```yaml
merge_default: ask        # ask | auto-if-gates-pass | hq：合入哪个分支。默认 ask；auto-if-gates-pass 仅在三项质量门槛都通过时自动合入默认分支；hq 由主会话按安排决定合到哪个分支（含 main），不开 PR
open_pr: ask              # ask | auto | never：开 PR。默认 ask；never 永不开
ci:                       # 检查与 CI（GitHub Actions 按量计费，项目多时费用高）
  prefer: local           # local | github：local = Actions 能做的检查用项目本地脚本跑，只有本地做不了的（特定 runner、分支保护实测）才走 GitHub；默认 local
  push_triggers: []       # 推哪些分支会自动触发 CI，如 [main, "hq/*"]；首次运行时主会话从工作流 on: 读出填入；有 schedule 定时也记下
  push_policy: batch      # 只改记录类文件（台账、计划清单、运行记录）可直接推；代码改动攒批推
budget_usd: <数额>        # 本项目单次运行的预算上限（美元）。超出前必须停下来问用户
remote_concurrency: 4     # 远程子会话（B 通道）并发上限，默认 4；调高前确认审核和归并跟得上。只调并发，不影响档位
max_subtasks: 12          # 单批最多派多少个子任务，默认 12；按计划清单整版推进时可设成该版本的任务数
autonomy: auto            # auto | confirm-plan：默认 auto；confirm-plan 表示派发前计划必须经用户确认
worker_clis: []           # 跨厂商 worker（W 通道）可用的 CLI，可选 codex、claude、opencode、cursor、dsh、antigravity、kimi。默认空，即关闭；宿主自己的 CLI 不需要列
scale_out:                # 分片任务（references/scale-out.md）
  target_shard_min: 40    # 单片目标时长（分钟），建议 30–45
  overhead_min: 8         # 每个子会话的固定开销（克隆、装依赖、构建）；实测后改成本项目的值
  reserve_slots: 0        # 算片数时预留的槽位，只给计划内的前置/修复会话；开启 auto_resplit 时再加 1–2
  max_overhead_ratio: 0.3 # 固定开销超过单片时长的这个比例就减少片数
  auto_resplit: false     # true = 掉队再拆、重新规划直接执行；false = 只作为建议汇报
  merge_wait_max_min: 10  # 巡检时为攒批合入最多等几分钟
  idle_min: 40            # 进度没变且事件流最新事件距今超过这么多分钟，发一次空转提醒
  full_test_every_shards: 0    # 可选：累计合入几片跑一次全量测试；0 = 关闭（默认只在一批全部合入、推主干前、CI 要求时跑）
  shared_foundation: []   # 改了就要子会话跑全量的共享基础文件 glob，如 ["src/components/common/**", "src/store/**"]；构建配置、测试工具、依赖清单已内置
runs_persist: off         # off | branch | commit：运行记录与决策日志是否保存进仓库。branch 写专用分支 hq/runs；commit 随本批改动提交；本地默认 off，云端未设默认按 branch（首次汇报告知可改）
share_hint: pending       # pending | shown：/hq-retro 是否已提示过“可导出脱敏数据帮助改进插件”。只提示一次
assist:                   # 辅助执行者（calibration.md 规则 10），默认关闭。优先级：用户级 ~/.hq/config.yaml < 这里 < /hq --assist …
                          # 建议用命令写，不用手改：/hq --assist codex --save（所有项目）或 --save-project（本项目），或 scripts/assist-config.py set
  use: []                 # 按优先顺序，如 [codex, kimi]；[] = 沿用用户级配置（没有就是关闭）；off = 本项目关闭
  max_tier: <T2>          # 辅助最多承接到哪一档：T0–T4；<T2> = 沿用用户级，没有就是 T2。T3、T4 要用户明确授权，产出必审，见 calibration.md 规则 10
  max_failures: 2         # 本次运行里某个辅助累计失败几次就停用它（连续失败 2 次、不可用时都会立即停用）；全部停用后剩余任务由主宿主做
  profiles:               # 每个辅助执行者一项；模型名填你账户里实际可用的。codex 可不填 models：按本机 `codex debug models` 自动推荐（assist-config.py suggest）；<占位符> 视为没填
    codex:
      cli: codex          # W 通道用哪个 CLI：codex | claude | opencode | cursor | dsh | antigravity | kimi
      models: {T0: <模型>, T1: <模型>, T2: <模型>}
      effort: {T0: <medium>, T1: <medium>, T2: <xhigh>}   # <…> = 沿用用户级，没有就按档位和模型推荐（tier_effort.py）；要本项目单独设，写成不带尖括号的值
    kimi:
      cli: claude         # 经 claude CLI 接 Kimi 的 Anthropic 兼容接口，见 references/hosts/kimi.md
      env_file: ~/.hq/env/kimi.env   # 只写路径；文件里放 ANTHROPIC_BASE_URL、ANTHROPIC_AUTH_TOKEN，chmod 600
      models: {T0: <模型>, T1: <模型>, T2: <模型>}
standing:                 # 常驻模式（references/modes/standing.md）
  auto_continue: false    # true = 批间有明确任务源时自动规划并派发下一批（协同分支走 publish --auto），不等回复“按推荐”
federated:                # 联邦多会话（F 通道，references/federated-sessions.md），单容器受限宿主（如 Antigravity 远程容器）突破并发上限时开启
  enabled: false          # true = 默认开启联邦模式（/hq --fed 可单次开启）
  auto_relay: true        # true = 收到【HQ 同步汇报卡片】审计释锁后不等追问，自动输出下一批成对启动包
  push_policy: direct     # /hq --fed 用：direct（外部会话自审+本地CI通过后 rebase 直推目标分支）| branch（推 hq/<id> 由 HQ 合入）。/hq --pack 默认 branch，命令带 --push direct 才直推
  lock_file: .hq/federated-locks.json
  handoff_file: .hq/handoff-hq.md   # /hq --handoff 更新的交接文件（可指向项目自有交接手册如 01-orchestrator-handoff.md）
  hq_exclusive_files: [".hq/LEDGER.md", ".hq/federated-locks.json", "BOARD.md"]
  convergent_files: []    # 公共收敛文件/目录（任一时刻最多归属 1 个会话），如 ["package-lock.json", "go.work.sum", "openapi/", "migrations/"]
  host_concurrency: {}    # 可选覆写单容器并发，如 {light: 5, heavy: 4}
  pending_ttl_h: 24       # /hq --pack 预留包的有效期（小时），过期不再占用写界
  dispatch_branch: hq/dispatch   # 自动派发用的协同分支（references/dispatch.md），主会话和派发器都读这里
  dispatch_where: auto    # 任务在哪跑：auto（云端，必须本地的除外）| local（都在本机）；命令里的 --where 优先
  dispatch_max_local: 2   # 派发器在本机同时最多跑几个（还要看资源）。允许不允许本机执行不在这里设，由用户在本机授权
  dispatch_max: 3         # 仓库同时在途的任务上限
  dispatch_max_platform: {}      # 各平台在途上限，如 {antigravity: 2}
  dispatch_interval_s: 20 # 派发器轮询间隔（秒）
  dispatch_notify: true  # 任务有结果时，派发器叫醒主会话（Codex、Claude 云端）
  auto_watch: auto        # auto | on | off：发布/返工后是否自动挂后台 coord.py wait 短切片轮询（auto 对无 notify 的宿主自动启用）
  relay_max_round: 5      # 自动接力一轮最多发布几个
  relay_max_total: 20     # 自动接力累计最多发布几个（0 = 不设硬性累计上限，改由 budget_usd、连续真失败刹车、暂停标志和任务池耗尽兜底）
  relay_max_failures: 3   # 最近连续几个真失败就停下自动接力（不含未达上限的正常冷审返工）
cost_weight:              # 按计费方的额度成本，影响 calibration.md 规则 9（拿不准时都上调一步：low 上调一整档，high 默认只上调思考深度一级；T3 都不因拿不准上调）。默认如下
  claude-code: high
  codex: low
  dsh: low
  antigravity: low
  deepseek-backend: low
```

## 项目事实

- 测试命令：`<命令>`
- 构建命令：`<命令>`
- lint 命令：`<命令>`
- 验证需要的环境：`<依赖的服务、数据、环境变量名（不写值）、系统>`
- 必须在本地执行的部分：`<比如需要 VPN、本机登录态、GPU、模拟器的步骤；没有就写“无”>`
- 其他：`<目录约定、不能动的文件、分支规则>`

## 经验

最多 30 条。满了就用新的替换最旧或证据最弱的，不要追加到 31 条。
每条都要有证据，没有证据的不写。

| # | 内容 | 证据（run/task） | 日期 |
|---|------|------------------|------|
| 1 | `<一句话，可执行。例：集成测试要先起 docker compose，否则超时>` | `<run-id / t3>` | `<YYYY-MM-DD>` |

## 选档偏好

本项目里某类任务适合的档位，及依据。`/hq` 选档时优先参考这里，其次才是 `calibration.md`。
降档只能写已经通过小范围实验验证的内容。
**按宿主分别记录**：同一档位在不同宿主上对应的模型不同，每行写明宿主。首次在新宿主上运行时，`/hq` 把实际用的档位映射（T0–T4 → 模型/深度）写在下方“宿主映射”表。

| 宿主 | 任务类型 | 档位 | 依据（run/task、一次通过率等） | 日期 |
|------|----------|------|--------------------------------|------|
| `<claude-code>` | `<例：给已有函数补单元测试>` | `<T1>` | `<run-id: 5 个任务一次通过 5 个，返工 0>` | `<YYYY-MM-DD>` |

### 宿主映射

| 宿主 | T0 | T1 | T2 | T3 | T4 | 依据 / 日期 |
|------|----|----|----|----|----|-------------|
| `<codex>` | `<模型/深度>` | | | | | `<首次运行 run-id>` |
