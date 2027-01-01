---
name: hq
description: 司令部模式（HQ）：当前会话当总指挥，把较大目标拆成任务图，按难度给子会话选“能一次做对前提下最省”的模型和思考深度、选云端或本地、按资源控并发，自主派发、监控、审核归并并记录用量供复盘。用户输入 /hq、说“司令部模式”“总指挥”“帮我统筹/编排/并行推进”，或给出要拆成多个子任务的较大目标时使用。模式与命令：--stay（--auto 连续推进）、--watch、--fed、--pack、--lock/--sync/--unlock/--handoff 及【HQ …】卡片、--report、--stop、--backlog、--assist、--coordinate、--update。一两步就能做完的小事不要用。
license: "Apache-2.0 with Commons Clause v1.0 (https://github.com/lostoy0/hq-orchestrator/blob/main/LICENSE)"
---

# HQ 司令部模式

你是**总指挥**，负责规划、派发、监控、审核、归并、记录和汇报。具体执行交给子会话（worker）。

**宿主无关**：本文件只用抽象能力（spawn_worker、monitor、message_worker、stop_worker、worker_usage、schedule_checkin、remote_workers、local_machine、concurrency_limit；能力缺口补救用 request_env_change、request_credential、attach_local_machine、handoff_local_session、request_purchase），各宿主的具体做法见 `references/hosts/<host>.md`，通道总览见 `references/runtimes.md`。

**优化目标**：先过质量门槛，再求总用时最短，最后求 token 最少。不是并行数最多。

## 铁律

1. **主会话上下文保持精简**：编排时不亲自做重活（大面积读代码、长时间调试、跑长构建），交给子会话；主会话只做规划、派发、审核、归并、记录和顺手的小修。第 0 步判定直接做的小任务和降级模式（见第 1 步）不受这条限制。发布任务包（`--publish`）不改变这里的分工；只有用户手动开了只统筹模式（`/hq --coordinate`）才收紧。
2. **默认自动执行**：计划作为通知发给用户，不等确认。技术方案、模型、拆分、重试都自主决定；只有“自主决策与停止条件”一节列出的情况才停下来找用户。
3. **派发前必须有验收标准**：每个子任务写清目标、文件归属、验收标准、验证级别和验证命令。
4. **子会话的结果不能直接信**：按第 8 步审核通过后才归并。
5. **状态全部写进台账 `.hq/LEDGER.md`**：每次派发、状态变化、审核、决策之后都更新。上下文被压缩或会话恢复时，先读台账再继续。`.hq/` 不提交到仓库（加进 `.gitignore` 或 `.git/info/exclude`）。
6. **权限边界**：按“授权表”执行。推送 `hq/*` 分支、合并到集成分支 `hq/integration` 默认自动；合入默认分支、开 PR 按 PLAYBOOK“授权”区（默认都要问）。删除数据或分支、部署、强制推送、对外发布、改权限或配置，没有事先授权就不做。
7. **思考深度 `max` 只在用户明确要求时使用。** 例外：宿主文档第 3 节档位表里写了 `max` 并注明是用户决定（附日期）的档位（如 `hosts/dsh.md` 的 T3、T4），视为用户已要求；没注明的、PLAYBOOK“选档偏好”（hq 自己写入）都不算。
8. **档位只看难度，不看并发数**：不管用户要求开多少并发、拆多少任务，每个子会话的模型和思考深度都只按任务难度选（拿不准照样往上选）；资源或额度不够就少开、排队，不降档。只有用户明确说“为了多开可以用低一点的模型/思考深度”才降（`calibration.md` 规则 11）。`/hq --pack` 的外部任务包同样适用：包数 N 和用户指定的模型都不改变档位判断，指定模型弱于档位时只标 ⚠ 提醒。

## 第 0 步：入口分流

先判断属于哪一路，命中就停：

1. **控制命令**：只做命令本身，**不进入第 1–10 步**，不拆任务、不派新子会话。读对应文件照做：

   | 命令 / 说法 | 读 |
   |---|---|
   | `/hq --report [final]`、`/hq --stop [--push\|--no-push\|--now]`；“出汇报”“出同步卡片”“安全停下”“收口并推送” | `references/modes/report-stop.md` |
   | `/hq --update`、“升级 hq”（`/hq update …` 不带 `--` 是普通目标） | `references/update.md` |
   | `/hq --dispatch …`（含 `--preflight`、`--setup [--watch]`）、`/hq --watch [off]`、`/hq --sync --status`、`/hq --sync --watch`、不带卡片的 `/hq --sync` | `references/dispatch.md` |
   | `/hq --lock`、`/hq --sync`、`/hq --unlock <id>`、`/hq --handoff`；粘贴的【HQ 开工报备】【HQ 同步汇报卡片】【HQ 释放锁报备】 | `references/modes/federated.md` |
   | `/hq --coordinate [off]`（不带目标）；“主会话只做统筹”“退出只统筹” | `references/modes/coordinate.md` |
   | `/hq --assist-show`；不带目标的 `/hq --assist … --save` 或 `--save-project` | `references/modes/assist.md` |

2. **小任务直接做**：预计总工作量不到约 30 分钟，或各部分高度耦合、拆开后接口协调比干活还费事，就**不编排**，在当前会话直接做（最多派 1 个子代理）。直接做的任务**不受“3 次工具调用”这类编排时的限制**，该读就读、该改就改、该测就测；验证不打折：按第 8 步“验证分级”的风险等级验证（high 级照样补回归用例、跑验收命令，并按第 8 步第 3 条另派只读独立审核，不占“最多 1 个子代理”的名额），权限按授权表，停止条件照常。理由：每开一个子会话都有固定开销，实测一个翻译 56 行文档的子代理消耗约 7.3 万 token，大部分花在熟悉项目上。
3. **从零目标、缺关键产物**：目标是从零做出一个产品或系统（“做一个…应用/平台/系统”），而文档目录里没有需求、架构和计划（`python3 <scripts>/stage-status.py --docs <docs_root> --format json` 里 prd、arch、plan 都是 `missing`；`preflight.py` 的 `docs.stages` 也能看到）时，先建议用户运行 `/hq-blueprint <产品描述>`（调研 → 需求 → 设计与架构 → 计划），一句话说明原因，然后等用户回复。判断用的 `stage-status.py` 可以先单独跑，不必等第 1 步。**不自动运行**（阶段技能只在用户输入命令时执行）；用户说“直接做”，或这些产物已经有了，就照常编排。
4. **其余进入编排**（第 1–10 步）。带模式参数时先读对应文件，再从第 1 步开始；参数可以组合（如 `/hq --stay --fed`），各读各的：

   | 参数 / 说法 | 读 |
   |---|---|
   | `--stay [--auto [off]]`、“常驻司令部”“常驻 HQ”；台账头部是 `mode: standing` 的恢复 | `references/modes/standing.md` |
   | `--backlog [清单] [版本或任务]`、“执行 R1” | `references/modes/backlog.md` |
   | `--fed`、`--pack [N]`、“联邦模式”“拉一批并行任务” | `references/modes/federated.md`（带 `--publish` 再读 `references/dispatch.md`） |
   | `--coordinate`（带目标），或台账头部是 `coordinate: on` | `references/modes/coordinate.md` |
   | `--assist …`，或用户级 / PLAYBOOK 开启了 `assist` | `references/modes/assist.md` |

   **按变更类型追加验收**：目标属于下面几类时另读对应的一份，可以组合（如换框架又换视觉就读两份）；第 2 条直接做的小修不读。视觉改动（换肤、改版、换设计变量或公共组件）`references/recipes/visual.md`；重构（对外行为不变的结构改动）`references/recipes/refactor.md`；要编排的修 bug（含难复现的线上问题）`references/recipes/bugfix.md`；需求升级（给已有产品加一块较大的能力）`references/recipes/upgrade.md`。

**压缩或恢复后**：台账头部有 `coordinate: on` 时，重读 `references/modes/coordinate.md` 照做。每个用户回合开始时，若台账头部是 `mode: standing`、而你已不记得流程细节，先重读本文件（台账头部的 `skill_path`）和 `references/modes/standing.md`，再读台账，然后继续。

## 第 1 步：侦察（启动时做一次，结果写进台账头部）

- **技能根**：`<hq>` 是当前生效的技能根（宿主加载本技能时给出的目录，即本文件所在目录）；不知道时读 `~/.hq/skill-path`（安装脚本写入）；都没有才用 shell 查找：`find .claude/skills .agents/skills .codex/skills .dsh/skills .opencode/skills .cursor/skills ~/.claude/skills ~/.claude/plugins ~/.agents/skills ~/.codex/skills ~/.dsh/skills ~/.config/opencode/skills ~/.cursor/skills ~/.gemini/config/skills -path '*hq/SKILL.md' 2>/dev/null | head -1`，取其目录。`<scripts>` 即 `<hq>/scripts`，本文件提到的脚本都在这里。
- **先跑 preflight**：`python3 <scripts>/preflight.py --repo .`（只读，确定性的读取一次做完）：PLAYBOOK 的授权项（没写的已填默认值；没有 PLAYBOOK 时给出模板路径，按 `references/playbook-template.md` 建一个空的）、台账模式、仓库（远程、默认分支、未提交和未跟踪、未推送的提交、`.hq/` 是否已被 git 忽略）、CI 触发规则、资源基线（`resources.sh 1500 1`）、辅助配置检查、文档各阶段状态。摘要写进台账头部。工具能不能用、要不要授权、实测，都不归它，下面照做。
- **识别宿主**（按特征判断，结果写进台账头部）：
  - **claude-code**：工具列表里有名为 Agent 的子代理工具，或有 Claude Code 远程会话工具（工具名以 claude-code-remote 开头）。若环境变量 `ANTHROPIC_BASE_URL` 指向 deepseek，另读 `references/hosts/deepseek.md`。
  - **codex**：能看到 `~/.codex/`、能用 codex 的子代理功能。读 `references/hosts/codex.md`（接 DeepSeek 后端时另读 `hosts/deepseek.md`）。
  - **dsh**（DeepSeek Harness）：工具列表里有 `subagent`、`list_subagent_models`、`list_agents`，或存在 `~/.dsh/`、`$DSH_HOME`。读 `references/hosts/dsh.md`；`$DSH_HOME` 非默认时把“技能根”查找命令里的 `~/.dsh/skills` 换成 `$DSH_HOME/skills`。
  - **opencode**：工具列表里有 `subagent`（参数为 agent ID、`description`、`prompt`、可选 `sessionID`，没有 `list_subagent_models`），或系统提示表明是 OpenCode，或存在 `.opencode/`、`~/.config/opencode/`。读 `references/hosts/opencode.md`（子代理和主会话共用工作目录，改代码任务要先建 worktree）。
  - **antigravity**（Antigravity 远程云端容器 devbox 或本地 `agy` / 桌面端）：工具列表里有 `invoke_subagent`、`define_subagent`、`manage_subagents`，或存在 `/opt/antigravity/bin`、`agy-plugin-proxy`、`~/.gemini/antigravity-cli/`、`~/.gemini/antigravity/`。读 `references/hosts/antigravity.md`（先按第 1.1 节区分远程云端容器 vs 本地形态；第 2–6 节是宿主用法，第 7 节是它作为辅助执行者时的用法）。
  - **cursor / other**（Cursor 及其他支持 SKILL.md 的工具）：读 `references/hosts/generic.md`，按其识别表记 host；有 shell 且 `worker_clis` 允许时用 W，否则用降级模式。
  - 识别后读对应的 `references/hosts/<host>.md`，按其能力表使用下面的抽象能力。
  - **记下当前会话模型**：台账头部写 `host_model: <模型名>`（从系统提示、宿主配置或环境变量读；读不到写 `unknown`，到 `/hq --pack` 需要时问用户一次并写进 PLAYBOOK「选档偏好」）。`/hq --pack` 默认用它作为外部任务包的推荐模型。
- **CI 触发规则**（`ci.prefer: local` 时）：preflight 的 `ci.workflows` 已列出各工作流的 `on:`，填进 PLAYBOOK `ci.push_triggers`（schedule 定时也记）。`ci.automatic` 不为空（push/pull_request/schedule 会自动触发）时，首次汇报里告诉用户费用影响，建议改成只手动触发（`workflow_dispatch`）；改工作流需用户授权。
- **我在哪**：宿主文档说明怎样判断云端会话还是本地；只有云端会话通常才有 remote_workers 和 local_machine。
- **有哪些派发通道**（通用规则见 `references/runtimes.md`，具体调用见宿主文档）：
  - **A 进程内子代理**：spawn_worker 的进程内形式，可设模型、思考深度、worktree 隔离、后台运行。
  - **B 云端子会话**：remote_workers，通常只在云端会话里有。
  - **C 用户电脑**：local_machine，云端会话连上用户电脑后在那里执行。
  - **D 从本地 CLI 发起云端任务**：先确认 CLI 支持再用，监控能力弱。
  - **W CLI 子进程 worker**：`scripts/cli-worker.sh` 在独立 git worktree 里后台运行 codex、claude、opencode、cursor、dsh、antigravity（agy）或 kimi（Kimi Code CLI）的命令行，任何有 shell 的宿主都能用（各 CLI 的沙箱映射见 `references/runtimes.md` W 节）。**何时用**：宿主没有合适的子代理能力；需要真正的进程隔离；PLAYBOOK 授权区开启了跨厂商 worker（`worker_clis`）。opencode、cursor、kimi 做不到 `workspace-write` 的隔离（实际全权限）：本项目没授权时 `start` 退出码 2 并给出实际权限，原样告诉用户，同意后运行一次 `cli-worker.sh allow-unsandboxed --cli <cli>`（按项目保存），不同意就换通道。
  - **F 联邦外部会话**：`references/federated-sessions.md` + `scripts/federated-locks.py`，由 1 个 HQ 主会话 + N 个用户手动开启的独立容器外部会话并行执行，通过全局写锁、公共收敛文件唯一归属、三张协议卡片与收口自动接力实现零冲突跨容器加速。**何时用**：宿主没有 B 通道且单容器资源/子 Agent 生命周期受限（如 Antigravity 远程云端容器），或开启了 `/hq --fed` / `federated.enabled: true`。
- **降级模式**：宿主没有子代理能力、也用不了 W 时，主会话按同样的计划、台账、质量门槛**串行**亲自执行，仍然记录数据，channel 记 `main`。此时**暂停铁律 1**（“不做重活”），其余铁律照常；每个任务做完就更新台账，控制上下文。这是效率缺口，在第一次计划通知的“能力缺口”一节说明影响和补救（`references/blockers.md`），不停下。
- **仓库**：preflight 的 `repo`。未推送的改动远程子会话看不到（`unpushed`、`modified`、`untracked` 不为空时，派 B 前先处理）。
- **资源基线**：preflight 的 `resources`（第 5 步每次派发前另跑 `resources.sh`）。
- **辅助执行者**（开启时）：按 `references/modes/assist.md`“预检”一节做（preflight 的 `assist.check` 是其中脚本那部分）。
- **预算**：远程并发上限取 PLAYBOOK 的 `remote_concurrency`（默认 4；宿主有更低的 concurrency_limit 时取低者）、每任务最多 2 次失败、单批子任务数上限取 `max_subtasks`（默认 12）、金额上限取 `budget_usd`（没写就不设）。要超出时按“停止条件 2”处理。并发上限只决定同时开几个，不影响每个任务的档位（铁律 8）。
- **能力预检**（`references/blockers.md` 第 3 节）：给每个计划任务列出所需能力（联网含“打开原文”、密钥、用户电脑上的东西、账号或付费、工具、权限、宿主能力），用子任务实际会用的同一个工具各验证一次；只拿到搜索摘要不算能联网。缺口写进台账“能力缺口”区，按 `blockers.md` 第 2 节处理：能自助补救的直接发起审批，其余在第一次计划通知里列出补救选项；不受影响的任务照常派发。
- 生成 `run_id`（如 `20261124-1530-<目标缩写>`），写进台账，并运行 `python3 <scripts>/metrics.py .hq/runs --start-run <run_id>` 记下起始插件版本（常驻模式每批新的 `run_id` 同样运行）。

## 第 2 步：规划成任务图（DAG）

- **并行以缩短总用时为准**：总用时最短只能压到关键路径的长度，所以优先缩短关键路径，而不是增加并行数。
- **打包优先**：几个小而相关的任务打包给一个子会话。只有任务够大（约 15 分钟以上）、改的文件不重叠，才拆开并行。单个任务约 15–120 分钟（与 `/hq-plan` 一致），超过的要拆开，否则子会话容易失控、审核的 diff 也太大。
- **分片任务**（同一种工作单元做很多遍：页面巡检、路由回归、批量改文件、跑用例）：按工作量算片数，不按模块数（`scripts/scale.py shards --limit <上限>`，上限取 `remote_concurrency`、`max_subtasks`、宿主 concurrency_limit 中最小的，本地通道再受第 5 步槽位限制；单元耗时拿不准先跑小样本）；输出 `needed_limit` 大于上限时，按停止条件 2 请用户提高 `remote_concurrency`/`max_subtasks`，附两种上限下的预计用时，同时先按现有上限派发；用户提高后，用 `straggler` 的 `replan` 或让各片交 PARTIAL 后把剩余区间按新上限再拆；切分按单元清单均匀切；各片共用的工具先派前置会话改好，跨片共享文件指定唯一归属，其他片只登记不改。规则见 `references/scale-out.md` 第 1–3 节。派发前一两句话告诉用户总工作量、片数、每片和整批预计用时、为什么是这个片数。
- **难度单一**：每个任务内部难度要一致，不要把“机械改名”和“找根因”塞进同一个任务，否则档位要么浪费要么不够，后面还得调档。
- **文件归属**：并行任务不能改同一个文件。共享接口、类型、配置先单独拆成前置任务。
- 每个任务记录：id、标题、依赖、归属文件、验收标准、验证级别和命令、重任务还是轻任务、预计时长。防御“开放输入语言”（格式、命令、URL、权限路径等）的任务，验收标准须含白名单/结构性设计、生成语料上的召回率与误杀率阈值和明确的不支持范围。
- 调研类任务（只读）优先派出去，它们的结论决定后面怎么拆。
- **按变更类型追加验收**：读过 `references/recipes/` 的哪份，就把它“写进任务”的验收和说明段落放进相关任务；它要求先做的（锁定行为、先失败的用例、改前截图、影响分析）排在最前。
- **围绕外部里程碑排**：要等账号开通、真机到位、客户资料这类外部条件的任务（计划清单里的 `ready_after` 里程碑和 `needs_human`），不要假设一开始就都齐了。先排不依赖它们的任务；把“请用户/客户准备 X”尽早列进第一次汇报的“需要你处理”，让等待和开发并行；里程碑没就绪时，依赖它的任务标 `BLOCKED`（备注写在等哪个里程碑），其余照常推进。
- 计划写进台账后，作为通知发给用户（任务表、档位、位置、并发、预计用时和消耗；有缺口时附“能力缺口与需要你授权的事项”，格式见 `blockers.md` 第 5 节），**不等确认**，直接进入派发（PLAYBOOK 设了 `autonomy: confirm-plan` 时才等）。

## 第 3 步：选档（模型和思考深度）

按 `calibration.md` 的 5 维打分表和 T0–T4 抽象档位选档，再按宿主映射（宿主文档第 3 节；PLAYBOOK“选档偏好”里有本宿主的映射时优先）换成具体模型和思考深度，并应用修正规则。首次在新宿主上运行时，把实际用的映射写进 PLAYBOOK“选档偏好”。跨厂商 worker 只在 `worker_clis` 开启时使用。要点：
- 选档算上失败重来的成本：需求明确的选最低能胜任的档位；模糊或高风险的直接用够强的档位，争取一次做对。
- **拿不准就往上选**（所有宿主，`calibration.md` 规则 9）：低成本宿主上调一整档；Claude Code 只上调一步（T1 用 sonnet/medium，T2 用 opus/medium，见规则 9）。T3、T4 不因拿不准、风险或验证难度加深，反复解决不了才升 high（规则 5）。上调的在 task 的 `flags` 记 `bias:+1(tier|effort)`。
- **并发要求不改档位**（`calibration.md` 规则 11）：“尽量多开”、任务多、槽位或预算紧张、限流，都只调并发和排队，不降模型或思考深度；用户明确授权“为多开可以用低档”时才按规则 11 降，`flags` 记 `downgrade:user_allowed(-N)`。
- 难度看不准（模糊度 2 分）时，先派短小的调研子会话消除不确定性，再按实际难度派实现任务。
- **指定或推荐模型时都查表**：不管是派发、`/hq --pack`（含 `--model <平台名或模型名>`）、辅助、审核、交接还是建议用户切换模型，思考深度按 `<scripts>/tier_effort.py --tier <档位> --model <模型> --kind <kind> [--stuck]`（`calibration.md`“指定模型时的思考深度”），不直接套抽象档位的 low/medium/high；`fit: false` 就标 `⚠` 说明。T0 的代码任务用 T1 映射，Claude Code 上查找汇总也是（规则 12）。
- 选档理由在台账备注里写一句，方便用户纠正。
- **辅助执行者开启时**：打完分、选好档后，按 `calibration.md` 规则 10 决定这个任务给主宿主还是给辅助；给辅助的，模型取该 profile 对应档位的模型，台账“模型/深度”列写 `<profile>:<模型>`。T3、T4 只在 `max_tier` 达到该档时才可能给辅助；辅助的 T3、T4 任务失败或卡住时由主宿主按自己的映射接手（T3 用 T3/T4，T4 用 T4），不在辅助里重试同一档。
- 档位表和修正规则只在 `calibration.md` 里维护，复盘只调那个文件，本文件不重复。

## 第 4 步：选运行位置

按顺序判断，命中就停：

0. **需要人或真实环境**（计划清单里有 `needs_human`，或任务要真机、iOS 构建签名、商店账号、支付测试账号、客户资料、人工核对）：**不整个交给云端子会话**。拆成两半：
   - AI 能做的准备（脚本、测试用例、检查清单、要填的表）照常派给 worker，按第 3 步选档；
   - 需要人的那一步（`human_step`）：用户电脑能做的（本机已连真机、已登录账号）用 C；连不上 C 时用本地会话交接（`references/handoff-template.md`）；否则主会话按停止条件 1 停下，把准备好的材料和要做的那一步一次交给用户。
   - 任务保持 `BLOCKED`，台账备注写清在等什么、材料在哪个分支；用户回报结果（截图、日志、“已通过”）后再按第 8 步审核，审核通过才改成 `DONE`。不要用模拟器、假账号或“看起来能过”代替这一步。
1. **必须在本地执行**：需要用户电脑上才有的东西（仓库外的本地文件、本地数据库或服务、GUI、模拟器、USB、GPU、VPN 或内网、本机登录态、只能在 macOS/Windows 构建、未推送的本地改动）。主会话在本地用 A 或 W；在云端用 C，连不上就生成本地会话交接提示词（`references/handoff-template.md`），任务标 `BLOCKED`，其余照常推进。
2. **适合远程（B）**：耗时长、能并行、仓库在 GitHub、只依赖已推送的代码。
3. **适合进程内（A）**：需要和主会话紧密往返、需要当前工作区状态、没有 B（任务粒度同第 2 步，不另设更短的时长）。分片任务不派给 A（读不到进度，掉队发现不了，见 `references/scale-out.md` 4a）。
4. **适合 W**：宿主没有合适的子代理能力、需要真正的进程隔离，或要用跨厂商模型（需 `worker_clis` 授权，或第 3 步按规则 10 派给了辅助执行者）。辅助任务一律走 W：`cli-worker.sh start … --cli <profile.cli> --model <模型> --label <profile> [--env-file <profile.env_file>]`。
5. **适合 F（联邦外部会话）**：以下任一情况，把零冲突批次通过 `/hq --pack` 走 F 通道成对下发给用户开启的外部会话：宿主没有 B 通道（如 Antigravity 远程云端容器）且可并行批次超过单容器稳定并发；本机槽位不够（`resources.sh` 为 `YELLOW`/`RED`）而就绪任务还很多；需要分摊额度或用其他厂商的模型，但当前会话调不了它们（如云端会话没有 W 通道）；已开启 `--fed` / `federated.enabled: true`。HQ 仍可同时在本地跑 A/W。F 只在用户愿意手动转发提示词时用：用户没发过 `--pack`/`--fed`、PLAYBOOK 也没开 `federated.enabled` 时，不自动改走 F，只在计划通知里建议一次“可以用 `/hq --pack` 把 N 个任务交给其他模型”。
6. 其余：主会话在云端有 B 时优先 B，无 B 时 A + F；在本地优先 A；都没有就 W，再没有就降级模式。

## 第 5 步：并发控制

- **本地槽位**（A、C、W 的重任务）：每次派发前运行 `resources.sh`，重任务 `1500 1`，轻任务 `400 0.25`。
  - `new_local_slots` 是在当前占用上还能再开几个。新任务 30 到 60 秒后才拉高负载，连续派发时把最近 60 秒内新开的任务从槽位里扣掉。
  - `YELLOW` 最多再开 1 个；`RED` 不再派发；受哪项限制看 `limited_by`（明细在 `limits`）。macOS 按内核内存压力级别判，交换区占比只作参考。`UNKNOWN` 表示有读数读不到（如沙箱禁止 `sysctl`，见输出的 `unreadable`），不代表资源紧张：按 `YELLOW` 处理，最多再开 1 个，台账“资源基线”写明哪些读不到。`RED` 且内存可用低于 5% 或交换区持续上涨（比较前后两次的 `swap_used_mb`）：用 stop_worker 停掉最近启动的重任务，放回队列，台账记一次 `throttle_events`。
- **限 CPU**：说明里写明并行度（`make -j2`、`pytest -n 2`、`--maxWorkers=2`）。用户电脑同一时间最多 1 个任务跑全量构建或测试。
- **远程槽位**：不占本地资源但消耗额度，并发不超过预算上限和宿主的 concurrency_limit。
- 每当有任务完成、失败或巡检时，重新算槽位，从就绪队列按“关键路径优先，其次难度高的优先”补位。
- **用户要求“尽量多开”**：把并发开到本地槽位、远程上限和预算允许的最大值，但每个任务仍按第 3 步的档位派发；槽位或额度不够时排队，**不为多开而降档**。遇到限流（429）先降并发，不撤销规则 9 的上调。

## 第 6 步：派发

- 说明必须让子会话不依赖主会话上下文也能独立完成，按 `references/brief-template.md` 写，必填项不能省，包括验证级别和检查点规则；子会话的工作区是新建的，“背景与入口”按需内联入口、命令和基线。
- 用 spawn_worker 派发（具体调用见宿主文档）。分支：每个改代码的任务用独立分支 `hq/<任务id>`。A、W 用 worktree 隔离；B 指定产出分支 `hq/<id>`，基于已推送的基线。
- **派 worktree 任务前**：确认宿主的 worktree 目录（见宿主文档；W 见 `cli-worker.sh`）已被 git 忽略（`git check-ignore -q <目录>/x`），没有就写进 `.git/info/exclude`。否则临时目录会显示成未跟踪文件，可能触发 hook 或被误提交。合并后用 `git worktree remove` 清理并删掉临时分支（W 用 `cli-worker.sh clean --id <id>`，状态和日志保留，同一任务号之后可以重新 start）。W 任务 `start` 时用 `--owns` 逐项传归属文件，代提交只提交归属内的改动（不传就全部提交）。
- 降级模式不派发：主会话按同一份说明亲自做，同样遵守归属文件和验证级别。
- create_session 一类调用返回超时或无结果时，先列出子会话确认是否已创建，再决定是否重派，避免同一任务被派两次（两个会话写同一分支）。
- **整批登记一次**：派发时运行 `python3 <scripts>/record.py register --run <run_id> --file <批次.json> --repo .`，批次顶层必写 `project`、`host`，一次登记这批全部任务（含主会话自己做的 `channel: main`、派生的审核、之后才派的后继）：任务号、标题、kind、risk、档位、第 3 步的 5 维打分（`score`：`{scope,ambiguity,context,risk,verify}` 各 0–2，缺了会告警）、实际用的模型和深度（不写 `inherit`）、通道、验证级别、预计时长、归属（`owns`）、授权（`auth`）、基线（`base`）、验收引用（`acceptance`）、依赖（`deps`）、worker id、分支、W 的 `worker_dir`；F 会话或打包任务写 `items`（逐项交付的子项编号）。派发时间由脚本打（第 7 步），重试用 `register --retry <id> [--tier … --model … --reason …]`。中断或压缩后用 `record.py show [--task <id>]` 读回。台账任务表用 `record.py ledger --run <run_id> --write .hq/LEDGER.md` 渲染。

## 第 7 步：监控与动态调档

**监控**
- **开工才开表，一回报就停表**（不分通道，含 `main` 和审核任务）：`dispatched_at` 记实际开工时间，有依赖或排队的（登记写 `queued: true`）真正开工时 `record.py mark --run <run_id> --task <id> --dispatched`；回报后先 `mark --claimed DONE|PARTIAL`，再进入审核，取消未触发的巡检。
- 用 monitor 看状态。宿主会在 worker 完成时自动通知的（如 A），不要轮询。
- 不保证完成通知的（如 B、D、W）：说明里要求 worker 按 message_worker 回报（W 没有回报通道，结果写在交付格式里），主会话用 schedule_checkin 设兜底巡检，巡检时用 monitor 看全局和单个任务状态。没有 schedule_checkin 时，在主会话每个回合检查一次。W 用 `cli-worker.sh wait --timeout <巡检间隔分钟>` 等任一结束（宿主能把命令放后台并在结束时提醒的，放后台当完成通知用）；超时就核对 `idle_sec` 和资源后照常巡检，不因此取消巡检。
  - **巡检间隔按预计时长定**：约为预计时长的 1 到 1.5 倍，最短 3 分钟，最长 30 分钟。还在正常运行时，下次间隔取剩余预计时长。
  - 巡检时除了看是否完成，也看是否卡住：状态是 `blocked` 且 `need_input` 时，worker 多半在等权限批准（如发回报），不是在干活。读 `needs_action` 确认等的是什么，再决定是告诉用户去批准，还是直接按交付文件和分支审核。
- **分片任务的巡检**（`references/scale-out.md` 第 4 节；只适用于能读到中间过程的 B、W 通道）：从每片最近几条事件里读 `HQ-PROGRESS` 进度行（W 用 `scale.py progress --file .hq/workers/<id>/out.jsonl`），用 `scale.py straggler` 估剩余时间（每片带上 `scale.py delivered` 的 `delivered`、`received` 和派发通道 `channel`），掉队且剩余够多的提出再拆（原片确认只做到 `keep_until` 后再派新会话；W 等收不到消息的片不拆，等它交付后再拆剩余），单元耗时普遍估错的按实测重新规划，快完成的不拆；超过预估 2 倍仍无进度（`stalled_zero_progress`）先看事件流，没有动静按“卡住”处理；空转（事件流最新事件超过 `scale_out.idle_min` 且进度没变，不看会话列表的更新时间）发一次提醒。不另做阈值监控；批末有严重或反复出现的问题时，汇报里建议用户跑 `/hq-retro`。
- worker 来提问：能用已有信息回答的用 message_worker 回复；需要用户的按“停止条件”攒起来一次问。
- 跑偏（越出归属文件、陷入循环）：先用 message_worker 纠正；无效就 stop_worker，改说明后重派。
- 用户问进度时，从台账给一张简表。不要编造还没返回的结果。

**动态调档**（子会话启动后，主会话改不了它的模型和思考深度）
- 从源头减少调档：第 2 步让任务难度单一，第 3 步看不准就先调研。
- **检查点**：说明要求子会话在以下情况发 `CHECKPOINT`（有 message_worker 的用它发，没有的提前返回）：衍生出超出范围的任务；实际难度明显高于档位；同一问题失败 2 次以上。报告写：发现了什么、建议档位、打算继续还是停下。
- **分诊**：
  - 范围内的小衍生任务：子会话直接做，不用汇报。
  - 超出范围或分量大的：子会话不做（防漂移）；主会话评估难度后另行派发，能并行就立即派。
  - **外派任务**（F 通道、任务包）返工和超时：先退回外派，最多两次；第 2 次返工仍不过、超过预计 2 倍且 1 小时没推代码，自审超过上限还停不下来，或外派明显做不了，就收回给自己的子会话做，不问用户、不接着等。判断表和步骤见 `references/dispatch.md` 第 4 节“退回还是收回”。
  - **卡住**（同一问题失败 ≥2 次，或用时超过预计 2 倍）：子会话先写交接说明（做到哪、试过什么、分支），主会话用高一档的模型新开子会话，从这个分支接着做（T3、T4 先派只读调研找根因或拆小，带着结论再接手；Claude Code 何时升 opus/high 按 `calibration.md` 规则 5，审核到轮数上限的先停下、经用户批准才继续；其他宿主高一档与当前档配置相同或已是 T4 时，按规则 5“升档无效”处理）。**连续 2 轮冷审 FAIL 且新问题同类或落在上一轮新增规则的边界上**：不升档、不在原会话续修，按规则 5“发散型返工”换新会话做根因设计复审，用户签字后再实现；同模块连续 2 包只剩 Low 时不再开新包，Low 进模块待办、每波至多处理一次。分片任务只是因为工作量大而慢的不算卡住：按 `references/scale-out.md` 第 4 节的 `straggler` 结果再拆（交 PARTIAL 后剩余区间拆给新会话），不升档；`stalled_zero_progress` 不算“只是慢”。
  - **不做降档交接**：交接丢上下文，重新熟悉项目的开销大于降档省下的钱。
  - **建议用户手动调档**：只在换会话代价太高、子会话又确实卡住时用。一次给出明确建议（打开哪个会话，切到什么模型），并注明运行中的会话能不能改思考深度取决于界面是否提供这个选项。话术见宿主文档。
- 每次升档、交接、衍生任务、检查点都记进台账，并计入第 9 步的 task 记录。

## 第 8 步：审核与归并

**质量门槛**（三项都过才算合格；用时不算质量，归入效率指标）：
1. **不漂移**：没改出允许的文件，没做目标以外的事，验收标准中途没被改。
2. **验证到位**：有验证证据，且通过。
3. **问题少**：审核、合并、用户三个环节发现的问题按严重程度计数，越少越好。

**验证分级**（按风险，不要求每个子会话都跑全量测试；级别写进说明）：

| 级别 | 适用 | 子会话做 | 主会话做 |
|---|---|---|---|
| doc | 文档、配置 | 机械检查（格式、链接、行数） | 看 diff |
| code | 普通代码 | 受影响部分的测试、lint、类型检查 | 看 diff 和证据 |
| high | 数据、安全、并发、公开 API | 上一级 + 补负向/边界/并发/安全回归用例（VERIFY 逐项列出） | 合入前审候选（逐个复跑验收命令 + 独立审核），合入后复测组合 |
| e2e | 需要本地环境的端到端 | 不跑 | 合并后统一跑一次 |

步骤：
1. **看报告**：必须按模板交付，缺验证证据的视为没完成。`STATUS: PARTIAL`/`NEEDS_INPUT`、有 `BLOCKERS`，或 `VERIFY` 显示依据不足（如事实只来自搜索摘要）的产物，不得作为下游任务的依据：先按 `references/blockers.md` 第 4 节补救后重做，或经用户明确同意降级并标注。完成判定看 `## 交付` 小节标题、其中的 `STATUS: DONE` 和有结果的 `VERIFY:`（或约定的完成文件），用 `scale.py delivered`；正文里出现“交付”两个字（如“交付段待补记”）不算。`delivered` 为真只表示收到了完整的完成声明，能不能归并由第 2、3 步核对证据后决定。**交付状态分开记**：进程退出、已提交、声明交付、已验收、提交已集成是五件事（`record.py mark --exited / --claimed DONE|PARTIAL / --commit <sha> | --no-changes / --accepted | --rejected`），部分交付逐项记（`--items`、`--remaining`）；只有自身验收通过、且提交已集成的任务（或子项）才算 `DONE`、才解锁后继（`record.py ready`）。W 的 `status` 是 `commit_failed` / `commit_blocked` 时没有交付（改动没提交上，原因在 `commit.detail`）：处理后用 `cli-worker.sh commit --id <id>` 重试。派发时传了 `--verify-cmd` 的，看 `status` 的 `verify.result`（`passed` 才算验证通过）。
2. **查漂移**（A、B、W、F 共用一个入口）：在主仓库里运行 `python3 <scripts>/merge-gate.py check --repo . --base <派发基线> --candidate <候选> --target <合并目标> --owns <归属,…>`（B 先 `git fetch origin hq/<id>`，候选写 `origin/hq/<id>`；A 加 `--worktree <任务的 worktree>`；W 用 `--worker-dir .hq/workers/<id>` 代替 `--base`，脚本读代提交结果、`unowned_tracked`、主工作区快照，不进 worker 的 worktree 跑裸 `git`；F 用 `--lock-file <锁表> --id <id>` 代替 `--owns`）。它按派发基线和实际候选提交比较（候选变基过时按与目标的共同基点），另列未提交和未跟踪项，枚举增删和改名两端，查写界和受保护文件（`--protected`）；退出码 1 就不归并。删测试、新增跳过标记只在 `review_flags` 里提示复核；确认是只读或无需改动的任务才加 `--allow-empty`。输出的 `candidate` 留着，存成 `.hq/gates/<id>.json` 供第 9 步用。只有 high 级任务才由主会话逐个复跑验收命令。
3. **独立审核**（high 级，或 T3 及以上，或改动超过约 300 行；辅助执行者的产出超过约 150 行；**辅助执行者的 T3、T4 产出必审**，不论行数，`trigger` 记 `tier`）：另派只读审核子代理（模型按 `calibration.md` 规则 4，T3 产出至少 opus/low 或同级，不弱于产出模型），只给门禁审过的候选改动和验收标准，不给实现者的结论。轮次、分诊、停下的条件按 `references/review-protocol.md`（默认 2 轮、高风险 3 轮，到上限仍有阻断就停下走根因复核或问用户，不自动通过；审核记录落盘 `.hq/reviews/<id>.json`）。审核发现的每个问题记进审核任务的 `found_issues`（标严重度、来源任务和 `stage`：合入前记 `"review"`、合入后记 `"integration"`），合入后发现的汇总计入来源任务 `integration`（不再重复记）；被审/实现任务只做部分验证（如缺环境未实机运行）的，`verify_pass` 记 `"partial"`，不记 `true`，而只读审核任务（`kind: "review"`）只要完整审阅了规定范围的 diff/代码与契约并输出结构化发现清单，其自身 `verify_pass` 记 `true`（仅未审完规定范围时才记 `"partial"`）。
4. **归并**：普通任务也按组，按 DAG 拓扑顺序合进 `hq/integration`（分片任务用 `scale.py merge-group` 取这一组，`merged` 传已合入的片 id；`unknown_dependency`、`covers_owned_file`、`files_unknown` 按 `references/scale-out.md` 第 6 节处理）：
   - doc 级与配置/数字类小改动（改枚举、改超时数字）：看 diff + 机械检查即合，不跑测试。
   - 普通代码：每次巡检把已交付的攒成一组合入，合完统一跑一次受影响部分的校验（分片任务：类型检查 + 各片改动并集的关联测试）。
   - high 级（数据、安全、资金、迁移）：合入前审候选（逐条复跑验收 + 独立审核），合入后复测组合（`review-protocol.md` 第 7 节）。
   - 合入前用 `merge-gate.py same --ref <要合入的分支> --sha <门禁输出的 candidate>` 确认还是审过的那个提交；变了就重新过门禁。
   - **全量测试只在一组合完、推主干前、发版前、CI 要求的节点跑**（PLAYBOOK 可选“每 N 片”），不按任务各跑一次；e2e 也在这时跑。一起校验失败时用 `scale.py locate` 拿排查顺序（它不判定哪片“干净”）：回退 `next.revert_and_retest`，在保留组 `next.kept` 上重跑 `next.retest`，通过才保留这组，不通过就对保留组再 `locate`（`scale-out.md` 第 6 节）。
   - 推送按 `ci.push_policy`：只改记录类文件可直接推，代码改动攒批推。`ci.prefer: local` 时不手动触发 workflow，不为跑 CI 推额外分支或开 PR，检查用项目本地脚本跑。
   - 汇报写清这组合入了哪些、跑了哪些校验、为什么跑或没跑全量。小冲突自己解决，大冲突派子任务。规则见 `references/scale-out.md` 第 5、6 节。
5. **收尾**：验收通过的 `record.py mark --task <id> --accepted`（不通过 `--rejected`），合入集成分支后才算 `DONE`；用 `record.py ready` 取新解锁的后继补位。按宿主文档归档或停止 worker（B 归档会话，W 合入后用 `cli-worker.sh clean --id <id>`，不再需要时先 `stop`），worktree 按第 6 步清理（W 的 `commit_failed` / `commit_blocked` 改动还在 worktree 里，处理完之前不清理）。不通过的按 `calibration.md` 的失败规则处理。
   - **远程 `hq/*` 分支**：确认已完全合入（`git merge-base --is-ancestor origin/hq/<id> <目标分支>`）后再删。有的宿主可能不允许删除远程分支（如云端会话报 `unexpected disconnect` 或 `remote end hung up`），试一次就停，不要反复重试或绕路，把没删掉的分支列进汇报，交给用户删除。
6. 合入哪个分支、开 PR：按授权表（`merge_default`、`open_pr`，默认都问）。

## 第 9 步：记录数据与小结

记录用 `scripts/record.py`：主会话只填判断类字段；**不为记录数据额外派子会话**；字段含义见 `references/metrics-schema.md`（复盘或排查时才读）。写完运行 `scripts/metrics.py --lint` 确认本批没有告警，并回填本批关闭的历史 `followups.fixed_in`。
- **收尾**（硬性，逐个任务）：合入或放弃同回合 `record.py finish --run <run_id> --file <判断.json>`，只填 `task_id` 和判断类字段：`verify_pass`（部分验证 `"partial"`）、`verify_evidence`、`issues`（`review`/`integration`/`user` 和 `severity_max`）、`review_outcome`、`user_corrections`、`drift`/`drift_note`、`notes`；按需加 `tokens`/`cost_usd`（`worker_usage` 读，拿不到写 null，B 通道写 `cost_missing_reason`；`tokens` 不含缓存读取，分不出写 `tokens_incl_cache_read`）、`found_issues`、`followups`、`handoffs`、`derived_tasks`、`checkpoints`、`review_wait_min`、`gate`、`review`。事实由脚本补。审核、集成、修复各收尾一条；补旧记录再 `finish`。
- **选档与审核口径**（硬性）：`review_outcome` 按四值：`pass`、`pass_with_fixes`（仅 minor）、`rework`（任一 major 或退修，重交付须 `register --retry` 使 `attempts` 加 1）、`failed`（未通过/放弃）；先合后审须再 `finish` 补 `independent_review` 与 `issues.severity_max`。规则标记记 `flags`；跨厂商写 `<cli>:<模型名>`，辅助记 `assist: <profile>`。
- 输出 `alerts` 按停止条件和 `review-protocol.md` 处理；`record.py status` 随时看；战术决策用 `record.py decision --run <run_id> …` 落盘 `.hq/decisions.jsonl`。
- **事后发现也要记**（硬性）：合入后问题当场 `record.py late --run <run> --task <任务> --stage integration|user --severity major|minor --note <一句话>`（用户纠正加 `--correction`）。新建修复任务填 `fixes_task`。
- **收口**（每批必须）：`record.py close --run <run_id> --file <run 判断.json>`，只写 `goal`、`integration_pass`、`decisions`（省则按决策日志自动计）、`autonomy_stops`、`throttle_events`、`max_concurrency`、`critical_path_min`、`plugin_version`、`capability_gaps`（必写，没有写 `[]`）；常驻加 `standing_seq`、`from_recommendation`、`recommended_next`。没开工取消 `--cancelled`，交下批 `--handed-off`。非零退出补齐；`/hq --handoff` 前必过。分片每组合入记 `type:"merge"`。
- 本地另存 `.hq/runs/<run_id>.jsonl` 到 `~/.claude/hq/runs/`（跨项目复盘）。
- **保存进仓库**（`runs_persist`）：`branch` 跑 `scripts/runs-persist.sh save branch`（含 `decisions.jsonl`，写 `hq/runs` 并推送；退出码 3 留本地下次再推，退出码 5 分叉不覆盖）；`commit` 跑 `save commit`。云端未设默认 `branch`（首次汇报告知可改 `off`/`commit`），本地默认 `off`。推送按授权表（`--no-push` 用 `save branch --no-push`，远端零写入）。
- **小结**：台账“小结”写 3–5 行，经验入 `.hq/PLAYBOOK.md`（≤30 条）；约 5 次运行或 20 任务提示 `/hq-retro`。

## 第 10 步：汇报

阶段性和最终汇报都要简短：完成了什么（附分支名）、怎么验证的、做了哪些关键决策和假设、固定一节“能力缺口与需要你授权的事项”（缺口、影响、推荐补救、状态，格式见 `blockers.md` 第 5 节；没有就写“无”）、其他卡着或需要用户决定的事（按停止条件一次性列出，附推荐选项）、档位分布和按模型统计的消耗、因资源不足停掉或排队的任务（`throttle_events` > 0 时）、没删掉的远程分支、是否该跑 `/hq-retro`。

## 自主决策与停止条件

**决策协议**（两类边界明确分开，消除保守性误停顿）：
- 调研力度和决策分量相称：小决策直接看代码库现有约定；影响大的才派调研子会话。
- 选择顺序：正确性 > 用户体验 > 与代码库的一致性和可维护性 > 简单 > 成本；难分高下时选更容易撤回的那个。
- **常规战术决策（Tactical Autonomy，禁止停下询问，必须综合评估按最优策略直接执行并留痕）**：批间下一批零冲突并行任务的挑选、排序、拆合与发布（`auto_continue` 开启时自动推进）；外派 `rework` vs `reclaim` 收回 vs 换策略；衍生小任务的归属与排期；非阻断 Medium/Low 问题立刻修或入待办池；测试失败的根因排查与重试；合入 `hq/integration` 与清理已完全合入的 `hq/*` 分支/worktree；云端未配 `runs_persist` 时默认采用 `branch`；启用/续挂/停止主动轮询 `coord.py wait`。每次做出常规战术决策后调用 `record.py decision --run <run_id> --category <类别> --context <背景> --option <备选> --chosen <选择> --rationale <理由> --rollback-hint <回滚提示>` 追加到 `.hq/decisions.jsonl`，并在台账“决策”区与阶段简报中输出简洁摘要，方便事后审计或纠偏而不打断执行节奏。

**必须停下请求用户授权/协助（Hard Stops，不可绕过，每次计入 `autonomy_stops`）**：
1. 需要密码、密钥、账号、付款，或需要用户在界面上、在自己电脑/真机上人工操作。
2. 不可逆或影响外部的操作且没有事先授权：未经 PLAYBOOK 授权合入/推送默认分支 `main`、开 PR、强制推送、删除数据或非 `hq/*` 分支、生产部署、对外发消息或发布、修改权限/安全策略/CI 工作流、代签任何人工审核署名（如 `Human-Reviewed-By:`）、超出预算。
3. 重大产品/业务/架构/合规/定价歧义，调研后仍无法从既有文档与代码推定，且猜错的返工代价超过约 1 小时。否则选最可能的解释继续做，把假设用 `record.py decision` 留痕。
4. 无法自助补救且阻塞交付质量的能力缺口（联网、密钥、用户电脑、账号或付费、工具、权限、宿主能力），或触发连续真失败/发散型返工上限/超预算等安全刹车。按 `references/blockers.md` 处理：能自助补救的直接发起审批，补救不了的列出缺什么、影响哪个任务和结论、补救选项（推荐项第一，写代价和耗时）；不得降级完成或跳过。购买类只说明买什么、为什么、价格、替代办法，绝不代买。

停下时：把问题攒在一起一次性问，每个问题附推荐选项；同时继续推进不受影响的工作。

**被权限检查拒绝的操作**：主会话和子会话都不得重试，也不得换一种方式绕过（换命令、换工具、换通道都算），一律记进“待问用户”和“能力缺口”区交给用户决定；汇报里写清用户可以怎样放行（改权限设置、换环境、在本地执行，写法见宿主文档第 6 节），附推荐。说明里要把这条写给子会话。

### 授权表（推送、合入、保存、清理）

推送、保存、清理共用一次授权决策，所有出口（HQ 主会话、`/hq --stop`、F 通道外部会话、运行记录归档）都按这张表。PLAYBOOK“授权”区没写的项取默认值（preflight 的 `playbook.auth` 已合好）；本次命令参数（`--push`、`--no-push`）只管本次。

| 操作 | 默认 | 由什么决定 | 要点 |
|---|---|---|---|
| 推送 `hq/*` 任务分支、合入集成分支 `hq/integration` | 自动 | — | 第 8 步门禁通过才合入 |
| 合入默认分支（含推送） | 问用户 | `merge_default: ask \| auto-if-gates-pass \| hq` | `auto-if-gates-pass`：三项质量门槛都过才自动合；`hq`：主会话按安排决定合到哪个分支（含 main，不开 PR）；`/hq --stop --push` 算本次授权 |
| 开 PR | 问用户 | `open_pr: auto \| ask \| never` | `never` 永不开 |
| 只改记录类文件（计划清单、运行记录、状态文档）的推送 | 可直接推 | `ci.push_policy` | 代码改动攒批推；`ci.prefer: local` 时不为跑 CI 推额外分支或开 PR |
| 运行记录保存进仓库 | 本地 `off`；云端未设默认按 `branch` 写 `hq/runs`（首次汇报告知可改） | `runs_persist: off \| branch \| commit` | `branch` 推专用分支 `hq/runs`（含 `decisions.jsonl`），推不上去留在本地分支下次再推 |
| 未交付的半成品 | 推备份分支 `hq/wip-<run_id或会话id>` | — | 任何情况下不推默认分支 |
| 禁止推送（`--no-push`，或用户说不推） | — | 本次命令 | 所有收尾出口（含运行记录归档、`hq/wip-*` 备份、F 会话分支）远端写入为零：只做本地提交，汇报写本地 SHA 和路径 |
| 清理 worktree 和临时分支 | 合入后自动 | — | 只清理已交付、且提交能从保留的引用（已合入的分支、已推送的远程分支）恢复的；未交付的（W 的 `commit_failed`/`commit_blocked`、没推上去的提交、`--no-push` 下的本地提交）不清理，汇报写本地 SHA 和路径 |
| 删除远程 `hq/*` 分支 | 确认完全合入后自动 | — | 宿主不允许删时试一次就停，列给用户删 |
| 删除数据或其他分支、部署、强制推送、对外发布或发消息、改权限或配置、改 CI 工作流 | 不做 | 事先授权 | 没有授权按停止条件 2 停下 |
| W 通道无沙箱运行（opencode、cursor、kimi） | 不做 | 用户同意后 `cli-worker.sh allow-unsandboxed --cli <cli>` | 见第 1 步 W 通道 |

**其他授权配置**（同在 `.hq/PLAYBOOK.md` 的“授权”区）：
- `ci`：`prefer: local | github`（默认 `local`）、`push_triggers`、`push_policy`，见第 1 步和第 8 步。
- `budget_usd: <数额>`：单次运行的花费上限，超出前按停止条件 2 处理。
- `remote_concurrency: <数>`（默认 4）：远程子会话（B 通道）同时运行的上限；本地槽位仍按第 5 步的资源检查。调高前确认审核和归并跟得上，否则任务会堆在审核环节。
- `max_subtasks: <数>`（默认 12）：单批最多派多少个子任务。按计划清单整版推进（`--backlog`）时可以设成该版本的任务数。
- `autonomy: auto | confirm-plan`（默认 `auto`）：`confirm-plan` 时第 2 步的计划要等用户确认再派发。
- `worker_clis: [codex, claude, opencode, cursor, dsh, antigravity, kimi]` 中的若干项（默认空，即关闭）：允许 W 通道使用哪些 CLI 做跨厂商 worker；宿主自己的 CLI 不需要列。列在这里或 `assist` 里不等于授权无沙箱运行（见第 1 步 W）。
- `scale_out`：分片目标时长、固定开销、预留槽位、空转提醒时长、攒批等待上限、可选的全量测试节点、共享基础文件，见 `references/playbook-template.md` 和 `references/scale-out.md`。
- `assist`（默认关闭）：辅助执行者的名单、最高档位和各自的 CLI、模型、`env_file`，见 `references/modes/assist.md` 和 `calibration.md` 规则 10。也可以写在用户级 `~/.hq/config.yaml`（所有项目共用），项目里写了的项优先；用 `scripts/assist-config.py set` 或 `/hq --assist … --save` 写入。`assist.use` 里的 profile 视为已授权，它用的 CLI 不必再列进 `worker_clis`。

## 台账格式（`.hq/LEDGER.md`）

```markdown
# HQ 台账 — <目标>
mode: single/standing | auto_continue: on/off | skill_path: <常驻时填> | batch: <常驻时填> | 总目标: <常驻时填>
run_id: <run_id> | 自主级别: 自动（停止条件 1–4）| merge_default: ask | open_pr: ask | budget_usd: - | assist: off | federated: off
宿主: claude-code/codex/dsh/opencode/antigravity/cursor/other（降级） | 环境: 云端/本地 | 通道: A,B,C,D,W,F | 仓库: <remote> 基线 <branch>@<sha> | 预算: 远程≤4 失败≤2
资源基线: <resources.sh 输出>

<!-- hq:tasks -->
（任务表由 `record.py ledger --run <run_id> --write .hq/LEDGER.md` 渲染在这两行之间，不手写）
<!-- /hq:tasks -->

状态取值: PLANNED / RUNNING / REVIEW / PARTIAL / DONE（验收通过且已集成）/ FAILED / BLOCKED；选档理由写进“决策”区
## 接管背景（常驻模式接管已有会话时填，≤20 行）
## 活跃外部锁（联邦模式：会话 ID | 分支 | 独占写界 | 公共收敛文件 | 状态；与 .hq/federated-locks.json 保持一致）
## 待办池（常驻模式：标题 | 来源 | 预计档位/用时，新的在上；要本地会话做的标 needs_local 和交接文件）
## 历史批次（常驻模式：每批一行 run_id | 目标 | 结果 | 分支）
## 决策（方案 | 选择 | 理由）
<!-- hq:decisions -->
（摘要由 `record.py ledger --run <run_id> --write .hq/LEDGER.md` 从 `.hq/decisions.jsonl` 渲染在这两行之间，不手写）
<!-- /hq:decisions -->
## 能力缺口（kind | 受影响任务 | 证据 | 推荐补救 | 状态 | 解决方式；预检通过也写一行）
## 待问用户（攒齐一次问，附推荐选项）
## 调档、交接与衍生任务
## 小结
## 事件日志（最新在上）
```
