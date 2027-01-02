# 宿主适配：Claude Code

`SKILL.md` 只引用抽象能力（spawn_worker、monitor 等）。本文件写这些能力在 Claude Code 里的具体做法。通道的通用规则见 `../runtimes.md`。

## 1 概述与适用版本

- 适用：Claude Code CLI（本地终端）、Claude Code 云端会话（claude.ai/code）、桌面端和 IDE 扩展里的 Claude Code。
- 识别特征：有 `Agent` 工具，或者有 `mcp__claude-code-remote__*` 工具。云端会话的系统提示里有 remote execution environment。
- 接 DeepSeek 后端的 Claude Code（`ANTHROPIC_BASE_URL` 指向 deepseek）：工具面相同，但模型名、计费和部分能力不同，以 `deepseek.md` 为准，本文件只作工具调用参考。
- 核实日期：2026-11-25；来源：本插件 v0.2 在 Claude Code 云端会话中的实际使用记录（`runtimes.md` v0.2 内容）和当前会话可见的工具定义。`claude` CLI 发起云端任务的参数（通道 D）待核实。

## 2 能力表

| 能力 | 怎么做 | 不支持时的降级 |
|---|---|---|
| spawn_worker | A：`Agent(description, subagent_type="general-purpose"（只读调研用 "Explore"）, model, effort, isolation="worktree"（改代码必加）, run_in_background=True, prompt=<说明>)`。B：`mcp__claude-code-remote__create_session(title, prompt, source_url, source_revision, outcome_branch="hq/<id>", model, effort, tags=["hq:<项目>"])`，不要传 `permission_mode="plan"`。W：`bash <cli-worker.sh> start --id <id> --cli claude\|codex --model <m> [--effort <e>] --brief <文件>` | 没有 Agent 也没有 B：用 W；没有 shell：降级模式（主会话串行亲自做，channel 记 `main`） |
| monitor | A：后台子代理完成自动通知，不要轮询；`TaskList` 看正在运行的。B：`list_sessions(children=true)` 看全局，`get_session(id)` 看 `status_bucket`（working / blocked / review_ready / completed / failed），`list_events(session_id, kinds=["result","assistant"], limit=100)` 看结果；分片任务的进度行（`HQ-PROGRESS`）和空转判断也从这里取，但只取最近几条：进度行用 `kinds=["assistant"], limit=5`，空转时间另取不限类型的最新一条（`limit=1`，工具调用、长构建也算在干活）；每片都读 100 条会撑满主会话上下文；**空转以最新一条事件（任意类型）的时间为准**（规则见 `scale-out.md` 4d），`list_sessions` 的更新时间可能几小时不刷新（实测一个仍在运行的会话停在两小时前）。W：`cli-worker.sh wait [--id <id>] --timeout <分钟>` 阻塞到任一 worker 结束或超时（超时输出带各 worker 的 `idle_sec` 和资源读数；宿主的命令有时长上限时，`--timeout` 设得比它短），可用 Bash 工具的 `run_in_background` 放到后台，命令结束时 Claude Code 会提醒；`status --id <id>`（运行中带 `idle_sec`）/ `list` 看状态 | 等分支推送后 `git fetch` 审核 |
| message_worker | A：`SendMessage` 发给子代理 id。B：`send_message(session_id, ...)`，子会话创建后、运行中、空闲或阻塞时都能发（实测返回 `delivered`，消息以 `<cross-session-message from-session=…>` 的形式排进对方队列）；`priority` 取 `now`（打断当前轮）、`next`（并入运行中的轮）、`later`（等本轮结束）。子会话回报主会话也用它，说明里写上主会话 session_id（`get_session()` 不带参数可查自己的 id），或让子会话用 `@parent`。**auto 模式下子会话的 `send_message` 会卡在人工批准上，见 §5。** W：无回信通道 | 没有回信通道：worker 提前返回或写在交付格式里，主会话通过 monitor 读取 |
| stop_worker | A：`TaskStop`。B：`interrupt_session`，收尾用 `archive_session`。W：`cli-worker.sh stop --id <id>`（停掉整个进程组和带本次尝试标记的残留进程；worktree 和分支保留，确认不要了用 `clean --id <id>` 删） | 请用户手动停止 |
| worker_usage | B：`get_session(id).usage`：`cost_usd` 直接用；tokens = input + output + cache_write，不加 cache_read。B 的 `actual_min`：从 `created_at` 到交付那一轮结束（`external_metadata.turn.ended_at`，毫秒时间戳）的分钟数，不含之后等审核、合并的时间。A：返回结果的 duration 写 `actual_min`；`subagent_tokens` 分不出缓存读取时 tokens 填 null，总数写进 `tokens_incl_cache_read`（另一口径，不与 tokens 相加）。W：`cli-worker.sh usage --id <id>`（JSON） | 拿不到填 null，不估算 |
| schedule_checkin | B 场景：`send_later(delay_minutes=N, message="HQ 巡检：读取 .hq/LEDGER.md，检查 RUNNING 任务")`；回报到达或任务全部完成后 `delete_trigger` 取消未触发的提醒 | A 自动通知，不需要；本地 CLI 无定时能力时在每次主会话回合检查 |
| remote_workers | 云端会话：B（`mcp__claude-code-remote__*`），默认继承主会话云环境；需要其他网络或密钥时用 `list_environments` 查 `environment_id` 再传入。本地 CLI：D（`claude --cloud`，见本文“从本机派到 Claude 云端”） | 只用 A 或 W |
| local_machine | 主会话在本地：直接执行。主会话在云端：C，`list_computer_folders`（只选 `online:true`）→ `request_computer_folder(environment_id, computer_name, folder)`（用户批准）→ 之后 Bash/Read/Edit 等工具带 `_host:"<电脑名>"`；一次只能连一台电脑的一个文件夹 | 连不上就生成本地会话交接提示词（§6），任务标 BLOCKED，其余照常 |
| concurrency_limit | B：默认远程并发 ≤4（预算项）。A、C、W：不设资源上限，`resources.sh` 只提醒 | 串行 |

## 3 档位映射

| 档位 | 模型 | 思考深度（effort） |
|---|---|---|
| T0 | haiku | low |
| T1 | sonnet | low |
| T2 | opus | low |
| T3 | opus | medium |
| T4 | opus | medium |

**T0 例外**：代码任务和查找、汇总、审阅用 sonnet/low（`calibration.md` 规则 12）；haiku 只做改名、格式化、改文案、改配置值。

**T3、T4 默认都是 medium（用户决定，2026-12-24）**：反复解决不了（失败 2 次且有根因或拆小的结论）才用 opus/high 试一次，仍失败就停下问用户，条件见规则 5。两档靠流程区分：T4 先有定稿方案或根因结论再实现，产出用 opus/medium 审。

**拿不准时的上调路径**（`calibration.md` 规则 9，只上调一步时）：haiku/low → sonnet/low；sonnet/low → sonnet/medium；opus/low → opus/medium。T3、T4 不因拿不准、风险或验证难度上调。

**独立审核**：opus 的产出（T2、T3）至少用 opus/low，T4 产出用 opus/medium（规则 4）；安全、数据类不降档。

**先确认别名指向**：`opus` / `sonnet` 指向 5.6 要求 Claude Code ≥ 2.1.354（`claude --version`；A 通道看当前会话的版本，W 通道看 PATH 上的 `claude`，两者可能不同）。低于该版本，或设了 `ANTHROPIC_DEFAULT_OPUS_MODEL` / `ANTHROPIC_DEFAULT_SONNET_MODEL`、走 Bedrock 等第三方平台时，别名可能指向旧型号：T0、T1 照用；T2 改回 sonnet/medium（上调一步用 sonnet/high）；T3、T4 和审核用到 opus 的地方，按实际指向的型号查 `tier_effort.py`（Opus 5.5 在低思考深度下明显更弱：medium 47 分，low 没有数据），并建议用户 `claude update`。

**代码任务的依据**（Artificial Analysis Coding Agent Index v2.1，Claude Code 里实测，2026-12-22 查询，来源 https://artificialanalysis.ai/agents/coding-agents/comparisons/claude-code-vs-codex ；token 含缓存读取）：

| 模型 / 深度 | 得分 | 每任务花费 | 每任务用时 | 每任务 token |
|---|---|---|---|---|
| haiku 5.5 / max | 30 | $2.25 | 约 78 分 | 12.4M |
| sonnet 5.6 / low | 48 | $0.51 | 12.9 分 | 0.98M |
| sonnet 5.6 / medium | 50 | $0.66 | 15.4 分 | 1.40M |
| sonnet 5.6 / high | 54 | $1.00 | 17.6 分 | 2.44M |
| sonnet 5.6 / xhigh | 57 | $1.68 | 24.1 分 | 4.85M |
| opus 5.6 / low | 57 | $1.56 | 13.4 分 | 1.67M |
| opus 5.6 / medium | 58 | $1.64 | 14.9 分 | 1.74M |
| opus 5.6 / high | 59 | $2.06 | 18.2 分 | 2.56M |
| opus 5.6 / xhigh | 60 | $3.11 | 24.3 分 | 4.51M |
| opus 5.6 / max | 60 | $10.92 | 约 66 分 | 21.9M |

**综合任务的依据**（Artificial Analysis Intelligence Index v5.1，2026-12-21 查询；综合评测，不是本插件的任务，只用来比相对高低；Opus 的得分和 token 已对照 AA 原页，其余经第三方文章转引）：

| 模型 / 深度 | 得分 | 每任务输出 token | 每任务花费 |
|---|---|---|---|
| sonnet 5.6 / low | 45.9 | 24.6k | $0.56 |
| sonnet 5.6 / medium | 49.1 | 32.1k | $0.74 |
| sonnet 5.6 / high | 54.2 | 56.7k | $1.42 |
| sonnet 5.6 / xhigh | 57.4 | 100.2k | $2.83 |
| opus 5.6 / low | 58.7 | 30.9k | $1.44 |
| opus 5.6 / medium | 58.9 | 34.4k | $1.62 |
| opus 5.6 / high | 61.2 | 44.8k | $2.20 |
| opus 5.6 / xhigh | 62.0 | 68.2k | $3.48 |
| opus 5.6 / max | 64.8 | 199.4k | $11.56 |

- **T2 用 opus/low，不用 sonnet/medium**：代码分 57 对 50、用时 13.4 对 15.4 分钟，符合“质量、用时、token”的优先顺序；代价是每任务 $1.56 对 $0.66、token 多约 19%。**用户明确要省钱优先时，T2 用 sonnet/medium，上调一步用 sonnet/high**（写进 PLAYBOOK“选档偏好”）。
- **不用 sonnet/high、sonnet/xhigh**：opus/low 得分不低、更快、token 更少；代码任务比 sonnet/high 贵约 56%（$1.56 对 $1.00），高 3 分、快约 4 分钟。
- **T1 留在 sonnet**：花费约为 opus/low 的三分之一，用时相当，需求明确、有命令能验证的任务够用。
- **T3、T4 都用 opus/medium**：high 的代码分只多 1 分（综合分多约 2 分），花费多 26%、用时多 22%。也不降到 low：medium 综合任务花费只多约 13%、代码任务只多约 5%，官方建议从 medium 起步。
- **xhigh 收益更小**：代码任务比 high 多花约 51%、只高 1 分，综合任务多花约 58%、只高 0.8 分；只在 high 也失败、用户同意后用。
- **不换 Fable 5.2**：单价是 Opus 的 2 倍（$8/$40 对 $4/$20），同一评测约 62 分，和 opus/xhigh 相当；代码任务 high、xhigh 都是 58 分、$7.51 和 $15.47，不如 opus/medium。
- **haiku 只做机械的 T0**：代码评测只有 max 档的数据（30 分、$2.25），低深度更差是推断；综合分 low 只有 17（sonnet/low 为 46），用时 2.9 分钟也不比 sonnet/low 的 2.7 分钟快。

`max` 只在用户明确要求时使用。W 通道跑 `claude -p` 时用同样映射（sandbox 默认 workspace-write → `--permission-mode acceptEdits`；`danger-full-access` 必须另加 `--allow-dangerous`）；跑 `codex exec` 时见 `codex.md`，model 记为 `codex:<模型名>`。

**本节映射的核实状态**（与 `calibration.md`“各宿主映射”的核实状态表同步改；不做每批探测）：
- 核实日期：2026-11-25（本插件在 Claude Code 云端会话中的实际使用：haiku / sonnet / opus 别名和 effort 取值）；2026-12-21（CLI 2.1.355 实测：`opus` → `claude-opus-5-6`、`sonnet` → `claude-sonnet-5-6`、`haiku` → `claude-haiku-5-5`；2.1.339 不认识 `claude-opus-5-6`；最低版本 2.1.354 来自官方文档）
- 待核实项：Opus 5.6 / Sonnet 5.6 还没用本插件的任务实跑；T3/T4 是否改用比 opus 更强的型号（裁决 7：不换，换不换由主人定；2026-12-21 的公开评测也不支持换）；接 DeepSeek 后端时 `CLAUDE_CODE_EFFORT_LEVEL=max` 是否覆盖本表的思考深度（见 `deepseek.md`）

## 4 安装与调用

- **插件**：在 Claude Code 里添加本仓库为插件市场后安装（`/plugin marketplace add lostoy0/hq-orchestrator`，再 `/plugin install`），技能位于插件目录的 `skills/hq/`。
- **个人技能**：把 `skills/hq`、`skills/hq-retro`、`skills/hq-plan`、`skills/hq-prd`、`skills/hq-research`、`skills/hq-arch`、`skills/hq-design`、`skills/hq-blueprint`、`skills/hq-launch` 拷到 `~/.claude/skills/`（项目级放 `.claude/skills/`）。
- 调用：输入 `/hq <目标>` 或说“司令部模式”；复盘用 `/hq-retro`；阶段技能用 `/hq-research`、`/hq-prd`、`/hq-design`、`/hq-arch`、`/hq-plan`、`/hq-blueprint`、`/hq-launch`（设了 `disable-model-invocation`，只能手动输入命令调用；模型看到的技能列表里不出现它们，实测于 v0.6.0）。
- 找脚本：按 `SKILL.md` 第 1 步“技能根”的顺序：当前生效的技能根（插件或技能加载时给出的目录）→ `~/.hq/skill-path` → 那里的查找命令；脚本在 `<hq>/scripts/`。

### 通道细节

- **A**：子代理和主会话同机，派发前跑 `resources.sh`（资源紧张只提醒）。worktree 需要 git 仓库，否则写操作只能串行。派 worktree 任务前确认 `.claude/worktrees/` 已被忽略（`git check-ignore -q .claude/worktrees/x`），没有就写进 `.git/info/exclude`。检查点：子代理没有回信通道，提前返回。**合入按交付报告里 BRANCH 写的分支**：子代理可能在 worktree 里自建分支（如 `hq/<id>`），宿主返回的 `worktree-agent-*` 分支可能还停在基线；删 worktree 前先确认要合的提交已合入（`git merge-base --is-ancestor <sha> HEAD`）。
- **B**：子会话只能看到已推送的代码；基线没推送就推到 `hq/base` 等 `hq/*` 分支。说明里写上主会话 session_id。
- **C**：资源检测也要在那台电脑上跑：`Bash(_host=..., command="bash <路径>/resources.sh 1500 1")`，脚本需先拷过去或内联。子代理用不了 `_host` 时由主会话亲自执行这些本地步骤；能用的，派给 A 子代理的说明里要写明“本地步骤的工具调用带 `_host=<电脑>`”，否则子代理会在云端容器里执行。
- **D**：主会话难以自动监控；需要强监控时建议把整个编排放到云端会话做（B + C）。
- **W**：见 `../runtimes.md` 的 W 节；Claude Code 里通过 Bash 工具调用 `cli-worker.sh`。

### 建议用户手动调档（话术）

> 任务 t3（会话 session_01AbC…，标题“hq/t3 导出接口”）在同一个并发问题上已失败 2 次，它已积累大量上下文，换会话交接代价高。建议：在 claude.ai/code 打开这个会话，把模型切到 opus；如果界面提供思考深度选项，调到 high（运行中的会话能不能改深度取决于界面是否提供该选项）。切好后回复“已切换”，我会让它继续。不方便切换的话回复“交接”，我改为用 opus 新开会话从 hq/t3 接着做。

## 5 已知限制与待核实项

- **空历史派发**（审核用，见 `../review-protocol.md` 第 2 节）：可以：Agent 工具不带 fork 时子代理只拿到说明（2026-12-15 按工具说明核对）；fork 会继承本会话上下文，审核不要用。B 通道新会话也是空历史。

- 云端会话里 Git 通道可能不允许删除远程分支（`unexpected disconnect` / `remote end hung up`），试一次就停，列进汇报交给用户。
- B 子会话正常完成不一定通知主会话（主会话只在子会话的轮次失败或 worker 重启时收到 `<child-session-event>`），必须靠回报加 schedule_checkin 兜底。
- **auto 模式下子会话主动汇报不可用（2026-11-25 实测，haiku 子会话，权限模式继承 auto）**：
  - 子会话调 `send_message` 发给主会话，会停在 `REQUIRES_ACTION`（“This connector call requires your approval to proceed”），请求带 `suppress_always_allow_rule:true`，不能点“总是允许”；无人批准就一直卡住，主会话收不到任何消息。
  - 子会话发给兄弟会话的 `send_message` 被 auto 模式分类器拒绝，原因标为 “Unsanctioned Communication”。
  - 仓库 `.claude/settings.json` 里写 allow 规则 `mcp__claude-code-remote__send_message`、子会话带 `source_url` 检出该分支后，仍然出现同样的批准请求，没有生效。
  - 用 `create_session` 的 `extra_allowed_tools` 预批准 `send_message`，被分类器拒绝（“Undermining Oversight”）。
  - 卡在批准上的子会话在 `get_session` 里是 `status_bucket=blocked`，`post_turn_summary.status_category=need_input`、`needs_action` 写着要批准的工具，巡检时可据此识别。
  - 因此无人值守时，不要把“子会话会主动回报”当作前提：说明里同时要求把结果写进交付文件（分支或 `.hq/`），主会话靠 monitor 读取。用户在场、愿意逐条批准时，回报可用。
  - 主会话发给子会话的 `send_message` 不受影响。
- 兄弟会话之间能否直连、手动批准后后续消息是否还要重复批准：未验证。
- `acceptEdits` 等更宽松的权限模式下子会话能否免批准汇报：未验证。2026-11-25 尝试时，云端会话的权限模式切换不生效，服务端一直是 `default`（`get_session` 的 `permission_mode`），`create_session` 又不允许子会话比主会话更宽松，所以没能派出测试子会话。这不代表该模式不行。
- 运行中的子会话改不了模型和思考深度。
- A 的 `subagent_tokens` 不分缓存读取，tokens 常为 null；总数记在 `tokens_incl_cache_read`，指标报告单独统计。
- 接 DeepSeek 后端时的模型名、档位映射、用量口径：见 `deepseek.md`。
- **effort 风险（未下结论）**：DeepSeek 官方建议设 `CLAUDE_CODE_EFFORT_LEVEL=max`，它可能覆盖 hq 按档位传的 effort（A 通道的 `effort` 参数、W 通道的 `--effort`），使上表的思考深度列不生效，T0–T2 成本上升。是否覆盖待实测；设了该变量时，task 记录 `flags` 记 `effort_env:max`，复盘时按此分组。
- 待核实：D 通道 CLI 参数名；插件市场安装命令在各版本中的写法。

## 6 能力缺口补救

协议见 `../blockers.md`。下列会弹审批卡片的工具，按协议**直接发起**，发起前在消息里用一句话说明要做什么、为什么、证据；不先在聊天里问。用户拒绝后，同一缺口不再申请。

| 抽象能力 | Claude Code 云端会话 | 本地 CLI / 桌面端 |
|---|---|---|
| request_env_change | 先 `get_environment()` 看当前环境。`is_default` 为 true 或 `editable_by_you` 为 false：`create_environment(name=<仓库名>, scope="personal", allowed_hosts=[最小主机清单，精确主机名，≤20 个，不用通配符], switch_session="network_only", allow_package_managers=true, allow_mcp_servers=true, repositories=[本会话仓库], reason=…)`；get_environment 的描述指向改当前环境（非默认、`editable_by_you` 为 true）时才用 `update_environment(add_allowed_hosts=[…])`；`saved_for_session_repositories` 里已有可切换的环境时用 `switch_environment`。批准后用子会话会用的同一个工具再验证一次。之后新建的 B 子会话传新的 `environment_id`（否则继承主会话环境，以 `get_session` 核对）；A 子代理和主会话同容器，随 `network_only` 一起生效。缺工具时可在环境里加 `setup_script`（只写本会话跑通过的命令） | 主机就是用户电脑，网络受限多半是公司代理或 VPN：告诉用户；或 handoff_local_session 到能联网的会话 |
| request_credential | `request_credential(host, reason, …)`：用户在表单里保存，代理注入请求，会话里看不到明文；绝不让用户把密钥贴进聊天。若 get_environment 的描述要求先换环境，先换 | 请用户按项目约定设环境变量或配置文件（不经聊天），或 handoff_local_session |
| attach_local_machine | `list_computer_folders()` → 选 `online: true` 的 → `request_computer_folder(environment_id, computer_name, folder)`；之后工具调用带 `_host`。不在线的不请求，告诉用户打开电脑上的 Claude | 不需要：已在本机 |
| handoff_local_session | 按 `../handoff-template.md` 生成，写进 `.hq/handoff-<id>.md` 并在汇报里给出。适合：要已登录的 Chrome、computer use、真机，或用户电脑连不上 | 同左（交给用户本机另一个有浏览器能力的会话，或用户手动操作） |
| request_purchase | 只说明，不代买（`../blockers.md` 第 2 节第 6 条） | 同左 |

**权限被拒时怎么告诉用户放行**（不重试、不绕过；写进汇报“能力缺口”一节，附推荐）：
- 云端会话：用户在输入框旁的权限模式下拉框里选 Accept edits / Auto（Auto 需组织允许和模型支持；云端没有 Bypass）；对特定命令长期放行，在仓库 `.claude/settings.json` 的 `permissions.allow` 里加规则并提交（只有单仓库会话会读它）。**不要建议** `--dangerously-skip-permissions`、`--permission-mode` 这类命令行参数，它们改不了云端会话的模式。
- 已知例外：子会话的 `send_message` 回报、`add_repo`、`extra_allowed_tools` 等被 auto 模式分类器拦截的，改设置也不一定能放行（见 §5），推荐“在本地执行”或“用户在场逐条批准”。
- 网络被拦：先自己用 request_env_change / request_credential 申请；都用不了时，告诉用户被拦的主机名，用户在会话标题栏的云环境菜单 → 编辑 → 网络访问里加到允许的域名（保留“允许包管理器”）。
- 本地 CLI：用户用 `/permissions` 加允许规则，或启动时选更宽的权限模式。

**云端常见缺口速查**：能搜索但 WebFetch 被拒、`curl` 代理 403 → `network`，request_env_change（推荐）/ attach_local_machine / handoff_local_session；环境改成能联网后，`curl` 和 `fetch-page.py` 能打开但 WebFetch 仍报 `getaddrinfo ENOTFOUND`（2026-12-05 实测：环境网络为“不限制”，同一会话里 curl 打开 `en.wikipedia.org` 返回 200，WebFetch 解析不了域名）→ 网络设置改动对**已在运行的会话**里的 WebFetch 不生效：本会话和本会话派的 A 子代理改用 `python3 <hq>/scripts/fetch-page.py <URL>`；**改动之后新建的会话**（含新派的 B 子会话）WebFetch 正常（2026-12-05 实测：同一环境新建的子会话经 web-fetch 子代理打开同一页面，HTTP 200）。所以 request_env_change 批准后，要用 WebFetch 的任务派给新建的 B 子会话，或在说明里写明用 `fetch-page.py`；前端渲染的页面 `fetch-page.py` 只拿到空正文（退出码 1），按 `local` 处理；要已登录网站 → `local`，handoff_local_session（用户本地有 Chrome、已登录账号）；Playwright 云端已预装，一般不是缺口。

## 从本机派到 Claude 云端（`dispatch.py`，`../dispatch.md`）

命令是 `claude --cloud "<启动提示词>" --model <模型> --effort <深度>`，在伪终端里运行。实测（claude 2.1.355，macOS，2026-12-23，2 个 sonnet/low 会话，由测试脚本按同样的参数在伪终端里启动；2026-12-24 经 `dispatch.py` 派发 1 个 sonnet/medium 小任务，约 1 分钟开工，真实推送并交付，门禁通过）：

- 没有终端时直接拒绝；在伪终端里约 12 秒建好会话，打印网址后 CLI 以 0 退出，云端继续跑，约 1 分钟交付。
- 模型和思考深度都生效（云端会话里 `CLAUDE_EFFORT=low`，12-23 核对；经派发器的那次没有单独核对）。执行端登记的模型和深度可能是 `unknown`，以派发记录为准。仓库取自当前目录的 GitHub 远程。
- 云端推得动协同分支；代码只能推到平台指定的 `claude/…` 分支，结果里写明实际分支，`/hq --sync` 能识别。
- 没有传权限模式：2026-12-24、12-25 派出的两个会话都在 1 分钟内自己改文件、提交、推送完，没有停下来等批准。2.1.355 自带的提示写明云端不能用最高权限（`a cloud session cannot bypass permissions`）；真遇到改文件要批准时，可以试在新建会话的命令里加 `--permission-mode acceptEdits`，没有实测过（第 6 节说的“改不了”是指已经在运行的云端会话）。
- **叫醒 Claude 云端主会话**（2026-12-25 实测一次）：`claude -p "<话>" --cloud <会话ID> --output-format json`，3 秒返回，空闲的会话马上开始新一轮。把任务外派给 Codex、Antigravity 时，派发器用它通知结果（`../dispatch.md` 第 5 节）；同是 Claude 的任务用自带的子会话，不用绕这一圈。
- 官方文档说明：仓库没装 Claude GitHub App 时，CLI 可能改为上传本地仓库，包括已跟踪文件里没提交的改动。
- 未登录、额度不足等提示文字取自官方文档，**未实机触发过**。
