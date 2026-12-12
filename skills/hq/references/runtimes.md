# 派发通道总览与宿主索引

`SKILL.md` 里只出现抽象能力和通道字母。每种宿主的具体调用方式见对应宿主文档：

| 宿主 | 文档 | 识别特征 |
|---|---|---|
| Claude Code（含云端会话） | `hosts/claude-code.md` | 有 Agent 工具，或有 `mcp__claude-code-remote__*` 工具 |
| Claude Code 接 DeepSeek 后端 | `hosts/deepseek.md` | 同上，且 `ANTHROPIC_BASE_URL` 指向 deepseek |
| DeepSeek Harness（dsh，DeepSeek 推荐路径） | `hosts/dsh.md` | 有 `subagent`、`list_subagent_models`、`list_agents` 工具，或存在 `~/.dsh/`、`$DSH_HOME` |
| Codex（含接 DeepSeek 后端） | `hosts/codex.md`（DeepSeek 部分另见 `hosts/deepseek.md`） | 能看到 `~/.codex/`，能用 codex 的子代理功能 |
| OpenCode（V2） | `hosts/opencode.md` | 有 `subagent` 工具（参数含 agent ID、`sessionID`），或有 `.opencode/`、`~/.config/opencode/` |
| 辅助执行者 Kimi（不是宿主，经 W 通道调用） | `hosts/kimi.md` | PLAYBOOK `assist.profiles` 里有 kimi，或 `/hq --assist kimi` |
| Antigravity（远程云端容器 devbox / 本地 `agy` 与桌面端，v0.19.0 起可作宿主） | `hosts/antigravity.md` 第 2–6 节 | 有 `invoke_subagent`、`define_subagent`、`manage_subagents` 工具，或存在 `/opt/antigravity/bin`、`agy-plugin-proxy`、`~/.gemini/antigravity-cli/`、`~/.gemini/antigravity/` |
| 辅助执行者 Antigravity（在别的宿主上经 W 通道调用） | `hosts/antigravity.md` 第 7 节 | PLAYBOOK `assist.profiles` 里有 antigravity，或 `/hq --assist antigravity` |
| Cursor 及其他支持 SKILL.md 的工具 | `hosts/generic.md` | 见该文档识别表；有 shell 用 W，否则降级模式 |

## 抽象能力

| 能力 | 含义 |
|---|---|
| spawn_worker | 派出一个带完整说明的 worker，可指定模型、思考深度、隔离方式（worktree / 独立容器） |
| monitor | 查看 worker 状态和交付结果 |
| message_worker | 主会话与 worker 双向发消息（纠偏、回答提问、接收 CHECKPOINT） |
| stop_worker | 中断或停止 worker |
| worker_usage | 读取 worker 用量：`cost_usd` 优先；tokens = input + output + cache_write，不含 cache_read；拿不到填 null。`actual_min` = 从派发到 worker 交付的墙钟分钟，不含等审核、合并的时间（W 通道取 `cli-worker.sh status` 的 `minutes`） |
| schedule_checkin | 定时唤醒主会话做兜底巡检 |
| remote_workers | 在云端独立环境运行 worker |
| local_machine | 在用户电脑上执行（主会话在云端时） |
| concurrency_limit | 同时运行 worker 的上限 |

能力缺口的补救能力（协议见 `blockers.md`，各宿主的具体做法见宿主文档第 6 节）：

| 能力 | 含义 |
|---|---|
| request_env_change | 改当前会话的网络或运行环境（放行主机、换到或新建专用环境、加安装脚本）；会弹审批卡片的直接发起 |
| request_credential | 让用户通过安全表单提供密钥，不经过聊天 |
| attach_local_machine | 连接用户电脑执行（同 local_machine） |
| handoff_local_session | 生成本地会话交接提示词（`handoff-template.md`），任何宿主都有 |
| request_purchase | 告诉用户买什么、为什么、价格、替代办法，等用户决定；绝不代买 |

## 通道（通用规则）

### A：进程内子代理
- 和主会话同一台机器，构建和测试会争用 CPU 和内存，派发前必须过一遍 `resources.sh`。
- 改代码的任务必须用 worktree 隔离；不是 git 仓库时写操作只能串行。worktree 临时目录要先确认被 git 忽略。
- 通常没有回信通道：遇到检查点就提前返回，主会话处理后再派新的接着做。

### B：云端子会话
- 每个子会话有独立容器，不占本地资源，但消耗额度；并发不超过预算上限。
- 只能看到已推送的代码。派发前确认基线已推送；还没推送时推到 `hq/*` 分支（如 `hq/base`）作基线（默认自动，推其他分支需要授权）。
- 正常完成不一定通知：说明里要求按 message_worker 回报，主会话用 schedule_checkin 设兜底巡检。
- 回报可能发不出去：auto 模式下子会话发消息要人工批准（详见 `hosts/claude-code.md` §5）。因此说明里还要把结果写进交付文件，巡检时除了看是否完成，也看是否 `blocked` 且 `need_input`（在等批准）。
- 不要让子会话进入需要人工批准计划的模式，否则没人批准会一直卡住。

### C：用户电脑（主会话在云端时）
- 只能连在线的电脑；连接需要用户批准；一次只连一台电脑的一个文件夹。
- 资源检测也要在那台电脑上跑。worker 无法在那台电脑上执行时，由主会话亲自执行这些本地步骤（同样控制规模）。

### D：从本地 CLI 发起云端任务
- 先确认 CLI 支持再用。主会话很难自动监控，只能等分支推送后 `git fetch` 审核。需要强监控时，把整个编排放到云端会话做（B + C）。

### W：CLI 子进程 worker
- 由 `scripts/cli-worker.sh` 在独立 git worktree 里后台运行一个 CLI（codex、claude、opencode、cursor、dsh、antigravity、kimi；每个 CLI 的参数和用量解析在 `scripts/backends/<cli>.sh`）。任何有 shell 的宿主都能用。
- 接口：`start --id <id> --cli codex|claude|opencode|cursor|dsh|antigravity|kimi --model <m> [--effort <e>] --brief <说明文件> [--base <分支>] [--sandbox read-only|workspace-write|danger-full-access] [--allow-dangerous] [--env-file <文件>] [--label <profile>]`；`status --id <id>`、`stop --id <id>`、`usage --id <id>`（输出 JSON）、`list`、`codex-rules`（输出 Codex 宿主放行规则）。状态写在 `.hq/workers/<id>/`。
- **提交由 cli-worker 统一代做**（v0.23.0 起）：除 `read-only` 外，CLI 退出码 0 后，cli-worker 在 worker 沙箱外把 worktree 里剩余的改动提交到 `hq/<id>`（禁用钩子和签名；没配 git 身份时用 `hq-worker`）。worker 不需要写 `.git`，简报里可以写“不必自己提交”。有 OS 沙箱的 CLI（codex、dsh、antigravity）因此保留沙箱，不为了提交放宽：沙箱把 `.git` 设为只读是有意的，防止 worker 改钩子或配置、之后在沙箱外被执行。
- **宿主沙箱**：`start` 先实际探测能否写主仓库 `.git`，写不了就以**退出码 3** 拒绝、什么都不建，并给出放行办法。宿主沙箱通常同时禁网，worker 也连不上模型接口。只看到禁网环境变量（`CODEX_SANDBOX_NETWORK_DISABLED=1`）而 `.git` 可写时不拒绝，只在 notes 里提醒。在 Codex 宿主上，用 `cli-worker.sh codex-rules` 或 `install.sh --with-codex-rules` 装放行规则，让 cli-worker 和 hq 用到的 git 写操作在沙箱外运行，见 `hosts/codex.md` 第 7 节。拿到退出码 3 时，这批任务改用宿主原生子代理或主会话亲自执行，台账记 `unavailable:host_sandbox`。
- 各 CLI 的映射：
| `--cli` | 实际命令 | read-only | workspace-write（默认） | danger-full-access（需 `--allow-dangerous`） | `--effort` | 用量 | 核实状态 |
|---|---|---|---|---|---|---|---|
| codex | `codex exec -m … --json -`（简报走 stdin） | `-s read-only` | `-s workspace-write` | `-s danger-full-access` | `-c model_reasoning_effort=…` | tokens | 已实机核实（codex-cli 0.172.0，2026-11-25）；沙箱不能写 `.git`（有意保留），由 cli-worker 代提交 |
| claude | `claude -p --model … --output-format stream-json` | `--permission-mode plan` | `--permission-mode acceptEdits` | `--dangerously-skip-permissions` | `--effort` | tokens + cost | `claude --help` 已核实 |
| opencode | `opencode run --model p/m#variant --format json`（stdin） | `--agent plan` | `--auto`（**比工作区宽**：批准全部未拒绝权限） | `--auto` | 追加为 `#variant` | tokens + cost（逐步相加） | V2 源码/帮助，未实机 |
| cursor | `cursor-agent -p --output-format stream-json --model … "<简报>"` | 不加 `--force`（不落盘） | `--force`（**比工作区宽**） | `--force` | 不支持，记入 notes | 字段待核实 | 官方参数页摘要，未实机 |
| dsh | `dsh headless --patch backends/dsh.patch.yml --json --approval-policy never -`（简报走 stdin；模型经 `--patch` 传入，`--model` 写 `<provider>/<model>` 或只写模型名） | `--permission-mode read-only` | `--permission-mode workspace-write`（真正的文件沙箱，但**不限网络**） | `--permission-mode danger-full-access` | `off`/`low`/`high`/`max`；`medium` 按 `high` 跑并记入 notes，其他值退出码 2 | tokens | 已实机核实（DeepSeek Harness 0.2.2-rc.5，2026-12-04）；沙箱不能写 `.git`（有意保留），由 cli-worker 代提交 |
| antigravity | `agy --output-format stream-json --new-project --model … -p "<简报>"`（`-p` 不读 stdin；`--new-project` 隔离当前 worktree，退出/stop 后自动清理临时项目 JSON） | `--mode plan`（不改工作区、不能跑命令） | `--sandbox`（能写文件；命令在沙箱里，**不联网**） | `--dangerously-skip-permissions` | `--effort`：只传该模型族有的档位（hydrogen/neon low–xhigh，carbon/Claude low–high，都没有 none、max），没有时就近取档并记入 notes；模型名已带 `-low/-high` 等后缀或为 `gemini-pro-orchestrator*` 时不传 | tokens | 已实机核实（agy 1.5.27，2026-12-09，含 danger 档）；沙箱不能写 `.git`（有意保留），由 cli-worker 代提交 |
| kimi | `kimi --output-format stream-json -m … -p "<简报>"`（Kimi Code CLI；`-p` 不读 stdin） | 不支持，退出码 2（`-p` 下一律自动放行，不能和 `--plan` 同用） | 无沙箱（打印模式按 `auto` 放行全部文件、命令和网络，**比工作区宽**；未提交的改动由 cli-worker 代提交） | 同左 | 不支持，记入 notes（在 `~/.kimi-code/config.toml` 的 `[thinking]` 设） | tokens（读会话目录 `wire.jsonl` 的 `usage.record`） | 已实机核实 CLI 行为（kimi 2.7.3，2026-12-08，用 CLI 里配置的 DeepSeek 模型）；Kimi 自家模型因账号订阅不含 Kimi Code 返回 403，未跑通 |
- `danger-full-access` 关闭全部防护，必须同时传 `--allow-dangerous`，否则拒绝并以退出码 2 退出；只有用户明确授权才这样用。opencode、cursor、kimi 没有“只限工作区”的沙箱，`workspace-write` 也会放开 shell 等权限（kimi 连工作区以外的文件和网络都不限），隔离只靠 worktree 和说明约束：派这几种 worker 前后检查主工作区 `git status` 不变。映射有出入的地方，`start` 的输出 `notes` 和 `.hq/workers/<id>/notes` 会写明。
- **何时用**：宿主没有合适的子代理能力；需要真正的进程隔离；用户在 PLAYBOOK 授权区开启了跨厂商 worker（`worker_clis`，如 `[codex, claude, opencode, cursor, dsh, antigravity, kimi]`，默认关闭）。**宿主自己的 CLI 不算跨厂商**（如 Cursor 宿主用 `--cli cursor`、OpenCode 宿主用 `--cli opencode`、dsh 宿主用 `--cli dsh`、Antigravity 宿主用 `--cli antigravity`），不需要 `worker_clis` 授权。
- 占本地资源，派发前过 `resources.sh`，按 A 的规则计槽位。
- 没有回信通道：说明里不写宿主专有回报方式，结果写在交付格式里，主会话用 `status` / `usage` 读取。
- 用到非宿主自带的模型时，task 记录的 model 写成 `<cli>:<模型名>`。
- **辅助执行者**（`calibration.md` 规则 10）也走 W：`--label <profile>` 让 `status`/`usage` 带上 profile 名；`--env-file` 只给这个 worker 进程注入接口地址和密钥（文件必须 chmod 600，否则退出码 2；值不写进 `cmd`、`notes` 和输出）。

### F：联邦外部会话（Federated Multi-Session）
- **定位**：1 个 HQ 司令部主会话 + N 个由用户手动开启的独立外部执行会话（每个外部会话独享独立容器/主机，内部自行拆 4–6 路 worktree 并行开发、独立只读审查直至 `0C/0H/0M` `VERDICT: PASS`、本地 CI 后 rebase 推送）。完整协议、三张通信卡片与自闭环标准见 `federated-sessions.md`。
- **何时用**：主会话所在宿主**没有 B 通道**且受单容器物理资源或单会话子 Agent 生命周期上限约束（典型如 Antigravity 远程云端 devbox `2 vCPU / 7.8 GiB`、上限 20）；或用户显式开启 `/hq --fed` / `/hq --pack [N]` / PLAYBOOK `federated.enabled: true`。
- **全局写锁与零越界审计**：HQ 独占文件（`BOARD.md`、`.hq/LEDGER.md`、`.hq/federated-locks.json`、交接手册）严禁外部会话触碰；项目级公共收敛文件（如 OpenAPI/codegen、根锁文件、迁移目录、manifest）任一时刻最多归属 1 个会话。规划、登记、审计、释锁一律由 `scripts/federated-locks.py` 机械校验。
- **三张协议卡片与自动接力**：成对下发启动提示词 + 可 1 秒复制的 `【HQ 开工报备】`（单项/组合版）；粘贴开工报备即锁（不打断 HQ 在跑子 Agent）；粘贴 `【HQ 同步汇报卡片】` 即自动 `git fetch/pull` + `git diff --name-only` 零越界审计 + 释锁 + 自动接力输出下一批启动包；异常中止粘贴 `【HQ 释放锁报备】` 一键释锁。
- **记录**：task 记录 `channel: "F"`（`metrics.py --export-anon` 白名单已支持）。

### 降级模式（channel 记 `main`）
- 宿主没有子代理能力、也没有 shell 可用 W 时，主会话按同样的计划、台账、质量门槛**串行**亲自执行，仍然记录 task 数据。

## 建议用户手动调档

主会话改不了运行中 worker 的模型和思考深度。只有换会话交接代价太高（上下文很重、即将完成）、worker 又确实卡住时，才一次性给出明确建议：打开哪个会话、切到什么模型和深度、切好后怎么回复；不方便切换就改为升档新开 worker 交接。具体话术见宿主文档（如 `hosts/claude-code.md`）。记录：task 的 `user_manual_adjust` 记为 true，并写进台账“调档、交接与衍生任务”区。

## 位置与通道速查

| 主会话位置 \ 任务需求 | 普通任务 | 需要本地资源的任务 |
|---|---|---|
| 云端（有 B，如 Claude Code 云端） | B（首选）或 A（小任务）；跨厂商用 W | C（连不上则本地交接） |
| 云端单容器受限（无 B，如 Antigravity 远程容器） | A（单容器内 4–6 路）+ F（跨容器联邦并行） | 本机专属线（`handoff_local_session`） |
| 本地 | A（受资源限制）或 W；需跨容器/多会话可叠加 F；大任务可考虑 D | A 或 W |
| 无子代理能力 | W；没有 shell 就降级模式；大批量可配 F | 主会话亲自做 |
