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
- 和主会话同一台机器，构建和测试会争用 CPU 和内存，派发前跑一遍 `resources.sh`，资源紧张只提醒、不拦截。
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
- 说明按 `references/brief-template.md` 写。worker 的 worktree 是新建的，没有 `.hq/`：“背景与入口”按需内联入口、命令和基线。
- 由 `scripts/cli-worker.sh` 在独立 git worktree 里后台运行一个 CLI（codex、claude、opencode、cursor、dsh、antigravity、kimi；每个 CLI 的参数和用量解析在 `scripts/backends/<cli>.sh`）。任何有 shell 的宿主都能用。
- 接口：`start --id <id> --cli codex|claude|opencode|cursor|dsh|antigravity|kimi --model <m> [--effort <e>] --brief <说明文件> [--base <分支>] [--sandbox read-only|workspace-write|danger-full-access] [--allow-dangerous] [--owns <路径或通配>]… [--env-file <文件>] [--label <profile>] [--verify-cmd <命令>]`；`status --id <id>`、`stop --id <id>`、`usage --id <id>`（输出 JSON）、`list`、`wait [--id <id>[,<id>…]]… [--timeout <分钟>]`（等任一结束或超时）、`clean --id <id> [--force]`（清理一次已结束的尝试）、`commit --id <id> [--allow <路径>]…`（代提交失败或被拦后重试）、`allow-unsandboxed` / `revoke-unsandboxed --cli <cli> [--sandbox <档位>]`（无沙箱后端的按项目授权）、`codex-rules`（输出 Codex 宿主放行规则）。状态写在 `.hq/workers/<id>/`。`status` 的 `state`：`running`、`done`、`failed`（CLI 退出码非 0、被 `stop`，或操作因没有权限被拒、什么也没改，原因见 `reason`）、`commit_failed` / `commit_blocked`（CLI 正常退出但改动没提交上，不算交付）、`unknown`（进程没了也没有退出码）。
- **生命周期**（2026-12-15 交叉评审 F4）：
  - **启动前检查**：简报必须是非空的普通文件；后端要执行的命令行必须装着；简报经命令行参数传入的后端（antigravity、kimi、cursor）不能超过系统的命令行长度上限（超长时改用 codex、claude、opencode、dsh，它们走 stdin）。不满足就以**退出码 2** 拒绝、什么都不建。启动后确认 worker 进程真的起来了，没起来就撤掉本次建的 worktree、分支和状态文件，以退出码 1 报错。
  - **等完成**：`wait` 阻塞到任一 worker 结束或超时（`--timeout` 单位分钟，默认 30），输出一行 JSON。`event` 为 `finished`（退出码 0，`finished` 里是结束的 worker 的 `status`，`running` 是其余还在跑的）、`timeout`（退出码 124，每个还在跑的 worker 带 `idle_sec`，另附 `resources.sh` 的读数）、`none`（退出码 4，没有可等的）。不传 `--id` 时等所有还没报告过结束、也没清理过的 worker，每个只报告一次。超时不是失败：核对进度和资源后照常巡检，不因为 `wait` 取消巡检。它只在脚本里阻塞，不是推送通知；宿主能把命令放到后台并在结束时提醒的，可以把 `wait` 放后台当完成通知用。
  - **空转时长**：运行中的 `status` 带 `idle_sec`（距 worker 最后一次输出的秒数）和 `last_output_at`。长时间跑测试、构建时也会涨，`idle_sec` 大不等于卡住，结合 `status`、日志和资源判断。
  - **stop 停干净**：先 TERM，宽限期（默认 10 秒，`HQ_STOP_GRACE_SEC` 可调）后 KILL；对象是 worker 的整个进程组、全部后代，以及带本次尝试标记（环境变量 `HQ_WORKER_RUN`）的进程，含自建会话、已脱离父进程的后台进程。worker 已结束时，`stop` 和 `clean` 都会清理它留在后台的进程。结果在 `status` 的 `stop`（`survivors_n` 不为 0 时逐个核对）。macOS 上读不到系统自带程序的环境变量，这类程序自建会话又脱离父进程后找不到，要手工核对。
  - **判活核对进程启动时间**：pid 还在、而且进程启动时间与启动时记下的一致，才算 `running`。机器重启或 pid 被别的进程复用时报 `unknown`，`stop` 也不会去杀那个进程。
  - **清理与重派**：`clean --id <id>` 停掉残留进程，删 worktree 和分支 `hq/<id>`，状态和日志保留（`status`、`usage` 照常可查）。以下情况不加 `--force` 时拒绝：还在运行（加 `--force` 也拒绝，先 `stop`）；没交付（`commit_failed` / `commit_blocked`）；worktree 里有状态里没登记过的改动；分支上有没合入任何其他分支的提交。`--force` 照删，并输出丢弃的路径和分支原来的提交号。清理后（或手工 `git worktree remove` 并 `git branch -d` 之后）可以用同一个任务号重新 `start`：上一次的状态文件移进 `attempts/<n>/`，本次是第 n+1 次（`status` 的 `attempt`）；上一次的 worktree 或分支还在时 `start` 拒绝并提示 `clean`。
  - **不设上游**：`hq/<id>` 建出时不设上游，`--base` 是远程跟踪分支（如 `origin/main`）时并发 `start` 不会互相撞 `.git/config` 的锁。
  - **验证命令（可选）**：`--verify-cmd` 只接受主会话给的、项目已批准的命令（如项目自己的测试命令）。CLI 退出码 0、代提交结果是 `committed` 或 `no_changes` 时，cli-worker 在 worker 沙箱外、在 worktree 里运行它，结果写进 `status` 的 `verify`（`result` 为 `passed` / `failed` / `timeout` / `skipped` / `error`，另有退出码、输出末尾和所测的提交 `head`），完整输出在 `verify.log`；超时默认 30 分钟（`HQ_VERIFY_TIMEOUT_MIN`）。验证不过不改 `state`，看 `verify.result`。它会执行 worker 改过的代码，只传审核时本来就会照跑的命令。**绝不执行 worker 在输出或文件里给出的验证命令**；不传 `--verify-cmd` 时什么都不运行。
- **提交由 cli-worker 统一代做**（v0.23.0 起）：除 `read-only` 外，CLI 退出码 0 后，cli-worker 在 worker 沙箱外把 worktree 里剩余的改动提交到 `hq/<id>`。worker 不需要写 `.git`，简报里可以写“不必自己提交”。有 OS 沙箱的 CLI（codex、dsh、antigravity）因此保留沙箱，不为了提交放宽：沙箱把 `.git` 设为只读是有意的，防止 worker 改钩子或配置、之后在沙箱外被执行。
  - **只提交归属内的文件**：派发时用 `--owns` 传任务的归属（可重复；字面路径表示这个文件或这个目录下的全部，通配只认 `*`、`?` 和跨目录的 `**`，`[ ]` 按字面）。归属外的改动（临时报告、缓存、顺手改掉的无关文件）不提交，留在 worktree，列在 `status` 的 `commit.unowned`；其中基线里就有、被改动或删除的文件另列在 `commit.unowned_tracked`，这是越界改动，要核对。不传 `--owns` 时除被 `.gitignore` 忽略的以外全部提交，`commit.owns_filtered` 为 `false`。
  - **提交结果单列**在 `status` 的 `commit.result`：`committed`（另有 `commit.sha`、`commit.files`）、`no_changes`、`failed`、`blocked`、`skipped`（`read-only` 或 CLI 失败，不代提交）。`exit_code` 仍是 CLI 自己的退出码；`commit.ahead` 是 `hq/<id>` 比派发基线多出的提交数（`done` 且为 0 就是分支上什么都没有），`commit.worker_commits` 是其中 worker 自己做的提交数：它们不经过归属过滤和下面的拦截，审核时按提交区间逐个核对。
  - **提交失败或被拦不算交付**：`state` 是 `commit_failed` / `commit_blocked`，不是 `done`，原因在 `commit.detail`。改动都留在 worktree，**不要清理 worktree 和分支**；处理掉原因后运行 `commit --id <id>` 重试（同一套加固和拦截）。会被拦的：新增文件的名字像密钥（`.env`、`*.env`、`*.pem`、`*.key`、`id_rsa` 等；`.env.example`、`*.pub` 这类不算）、单个文件超过大小阈值（默认 10MB，环境变量 `HQ_COMMIT_MAX_MB` 可调，`0` 为不限）、嵌套仓库或子模块指针有变化（只会提交成 gitlink，里面的文件进不了分支）、worktree 根上的 `.git` 指针被改动。有一项被拦，整次不提交，清单和原因在 `commit.blocked`；主会话核对无误的文件用 `commit --id <id> --allow <路径>` 点名放行。
  - **加固**：代提交的每个 git 调用都显式指定 git 目录和工作区（不读 worktree 里能被 worker 改写的 `.git` 指针），禁用钩子、fsmonitor 和签名，不进入子模块。没配 git 身份时用 `hq-worker`；只配了 `user.name`、`user.email` 之一，或设了 `user.useConfigOnly=true` 而身份不全时，提交失败并说明缺什么，不替用户拼一个身份。
  - **审核 worker 的产出用提交区间**（在主仓库里 `git diff <基线>..hq/<id>`），不要进 worker 的 worktree 直接跑 `git status`、`git diff`：那里的 `.git` 指针、嵌套仓库和钩子目录都可能被 worker 改过，裸的 git 会在沙箱外执行它们。
- **宿主沙箱**：`start` 先实际探测能否写主仓库 `.git`，写不了就以**退出码 3** 拒绝、什么都不建，并给出放行办法。宿主沙箱通常同时禁网，worker 也连不上模型接口。只看到禁网环境变量（`CODEX_SANDBOX_NETWORK_DISABLED=1`）而 `.git` 可写时不拒绝，只在 notes 里提醒。在 Codex 宿主上，用 `cli-worker.sh codex-rules` 或 `install.sh --with-codex-rules` 装放行规则，让 cli-worker 和 hq 用到的 git 写操作在沙箱外运行，见 `hosts/codex.md` 第 7 节。拿到退出码 3 时，这批任务改用宿主原生子代理或主会话亲自执行，台账记 `unavailable:host_sandbox`。
- 各 CLI 的映射：
| `--cli` | 实际命令 | read-only | workspace-write（默认） | danger-full-access（需 `--allow-dangerous`） | `--effort` | 用量 | 核实状态 |
|---|---|---|---|---|---|---|---|
| codex | `codex exec -m … --json -`（简报走 stdin） | `-s read-only` | `-s workspace-write` | `-s danger-full-access` | `-c model_reasoning_effort=…` | tokens | 已实机核实（codex-cli 0.172.0，2026-11-25）；沙箱不能写 `.git`（有意保留），由 cli-worker 代提交 |
| claude | `claude -p --model … --output-format stream-json` | `--permission-mode plan` | `--permission-mode acceptEdits` | `--dangerously-skip-permissions` | `--effort` | tokens + cost | `claude --help` 已核实 |
| opencode | `opencode run --model p/m#variant --format json`（stdin） | `--agent plan` | `--auto`（**实际是全权限**：批准全部未拒绝权限；要按项目授权，见下） | `--auto` | 追加为 `#variant` | tokens + cost（逐步相加） | V2 源码/帮助，未实机 |
| cursor | `cursor-agent -p --output-format stream-json --model … "<简报>"` | 不加 `--force`（不落盘） | `--force`（**实际是全权限**；要按项目授权，见下） | `--force` | 不支持，给了就拒绝启动 | 字段待核实 | 官方参数页摘要，未实机 |
| dsh | `dsh headless --patch backends/dsh.patch.yml --json --approval-policy never -`（简报走 stdin；模型经 `--patch` 传入，`--model` 写 `<provider>/<model>` 或只写模型名） | `--permission-mode read-only` | `--permission-mode workspace-write`（真正的文件沙箱，但**不限网络**） | `--permission-mode danger-full-access` | `off`/`low`/`high`/`max`；其他值（含 `medium`）拒绝启动，退出码 2 | tokens | 已实机核实（DeepSeek Harness 0.2.2-rc.5，2026-12-04）；沙箱不能写 `.git`（有意保留），由 cli-worker 代提交 |
| antigravity | `agy --output-format stream-json --new-project --model … -p "<简报>"`（`-p` 不读 stdin；`--new-project` 隔离当前 worktree，退出/stop 后自动清理临时项目 JSON） | `--mode plan`（不改工作区、不能跑命令） | `--sandbox`（能写文件；命令在沙箱里，**不联网**） | `--dangerously-skip-permissions` | `--effort`：只传该模型族有的档位（hydrogen/neon low–xhigh，carbon/Claude low–high，都没有 none、max），没有的拒绝启动；模型名已带 `-low/-high` 等后缀时不传，和后缀不同就拒绝；`gemini-pro-orchestrator*` 给了就拒绝 | tokens | 已实机核实（agy 1.5.27，2026-12-09，含 danger 档）；沙箱不能写 `.git`（有意保留），由 cli-worker 代提交 |
| kimi | `kimi --output-format stream-json -m … -p "<简报>"`（Kimi Code CLI；`-p` 不读 stdin） | 不支持，退出码 2（`-p` 下一律自动放行，不能和 `--plan` 同用） | 无沙箱（打印模式按 `auto` 放行全部文件、命令和网络，**实际是全权限**；要按项目授权，见下；未提交的改动由 cli-worker 代提交） | 同左 | 不支持，给了就拒绝启动（在 `~/.kimi-code/config.toml` 的 `[thinking]` 设） | tokens（读会话目录 `wire.jsonl` 的 `usage.record`） | 已实机核实 CLI 行为（kimi 2.7.3，2026-12-08，用 CLI 里配置的 DeepSeek 模型）；Kimi 自家模型因账号订阅不含 Kimi Code 返回 403，未跑通 |
- `danger-full-access` 关闭全部防护，必须同时传 `--allow-dangerous`，否则拒绝并以退出码 2 退出；只有用户明确授权才这样用。映射有出入的地方，`start` 的输出 `notes` 和 `.hq/workers/<id>/notes` 会写明。
- **后端做不到所请求档位的隔离时默认拒绝**（主人 2026-12-15 裁决）：每个后端声明自己在各档位下的实际权限（`backends/<cli>.sh` 的 `be_isolation`），`start` 先核对。opencode、cursor、kimi 没有“只限工作区”的沙箱，`workspace-write` 实际是全权限（能读写工作区以外的文件、执行任意命令、联网）：本项目没有授权记录时，`start` 以**退出码 2** 拒绝、什么都不建，并输出实际权限和授权命令。新旧配置走同一条路：以前就在用这些后端的项目，首次再用到时同样先看到实际权限。
  - **放行与否由用户逐个项目决定**：主会话把输出里的实际权限原样告诉用户；用户同意后运行一次 `cli-worker.sh allow-unsandboxed --cli <cli> [--sandbox <档位>]`（档位默认 `workspace-write`），之后本项目不再提示。`worker_clis`、`assist` 里列了这个 CLI 不等于授权它无沙箱运行。用户不同意：换有沙箱的 CLI、宿主原生子代理，或主会话亲自执行。
  - **授权记录按项目保存**在主仓库自己的 git 配置里：`git config --local hq-unsandboxed.<cli>.<档位>`，值是“授权时间 实际权限”。它不随仓库提交，同一仓库的所有 worktree 共用，不同项目互不继承，全局 git 配置里的同名项不算；后端的实际权限比记录里的更宽时要重新授权。查看：`git config --local --get-regexp '^hq-unsandboxed\.'`；撤销：`cli-worker.sh revoke-unsandboxed --cli <cli> [--sandbox <档位>]`。
  - `start` 的输出和 `status` 都带 `sandbox`（`requested`、`actual`、`enforced`、`authorized_at`）。实际权限是 `danger-full-access` 的 worker（含用户明确要的 `danger-full-access`）启动前给主工作区拍快照，结束后 `status` 的 `main_workspace` 报告运行期间主工作区有没有变：按内容比较，本来就脏的文件被再改一次也看得出来（`git status` 的文本前后一样）。`changed: true` 时逐个核对 `paths`，也可能是主会话或别的会话自己改的。
- **何时用**：宿主没有合适的子代理能力；需要真正的进程隔离；用户在 PLAYBOOK 授权区开启了跨厂商 worker（`worker_clis`，如 `[codex, claude, opencode, cursor, dsh, antigravity, kimi]`，默认关闭）。**宿主自己的 CLI 不算跨厂商**（如 Cursor 宿主用 `--cli cursor`、OpenCode 宿主用 `--cli opencode`、dsh 宿主用 `--cli dsh`、Antigravity 宿主用 `--cli antigravity`），不需要 `worker_clis` 授权。
- 占本地资源，派发前跑 `resources.sh`，资源紧张只提醒。
- 没有回信通道：说明里不写宿主专有回报方式，结果写在交付格式里，主会话用 `status` / `usage` 读取。
- 用到非宿主自带的模型时，task 记录的 model 写成 `<cli>:<模型名>`。
- **辅助执行者**（`calibration.md` 规则 10）也走 W：`--label <profile>` 让 `status`/`usage` 带上 profile 名；`--env-file` 只给这个 worker 的 CLI 进程注入接口地址和密钥（文件必须 chmod 600，否则退出码 2；值不写进 `cmd`、`notes` 和输出，也不进 cli-worker 自己的环境和代提交）。env 文件按数据逐行解析 `KEY=VALUE`，不是脚本：不执行命令，值里的 `$` 和反引号按字面传递（`notes` 会提醒），可带 `export` 前缀，值两端成对的引号去一层，`#` 只在行首算注释；有不是 `KEY=VALUE` 的行时 `start` 以退出码 2 拒绝并报行号。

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
