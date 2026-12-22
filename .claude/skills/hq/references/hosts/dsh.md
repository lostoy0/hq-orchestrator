# 宿主适配：DeepSeek Harness（dsh）

## 1. 概述与适用版本

- 适用：DeepSeek Harness（简称 dsh，DeepSeek 官方智能体工具，有桌面端）作为 hq 的**原生宿主**。dsh 原生支持 SKILL.md 技能和子代理，每次派子代理都能指定 provider、model 和思考深度，所以五个档位能逐任务生效。**这是 DeepSeek 的推荐接入路径**（其他路径见 [deepseek.md](deepseek.md)）。
- 核实状态（2026-11-25）：**只读了官方仓库 deepseek-ai/deepseek-harness 提交 4b399c3（2026-11-22）的文档，没有安装、没有实机运行**。来源：`docs/subsystems/skills.md`、`docs/subsystems/subagent.md`、`packages/subagent/tool-subagent/README`、`docs/subsystems/schedule.md`。适用的 dsh 版本：待核实。
- **技能发现**（按优先级，数字小者优先）：`<项目>/.dsh/skills`(100) > `<项目>/.agents/skills`(200) > 自定义目录(300) > `<dshHome>/skills`(400) > `<agentsHome>/skills`(500) > 随包目录(600)。dshHome 默认 `$DSH_HOME` 或 `~/.dsh`；agentsHome 默认 `$DSH_AGENTS_HOME` 或 `~/.agents`；项目根是包含 `.git` 的最近祖先目录。技能名须为 kebab-case；支持 `<name>/SKILL.md` 目录形式；**不支持嵌套递归发现**；目录中 description 默认最多 500 字符。因此**装到 `~/.agents/skills`（Codex 的目录）后 dsh 也能读到**，不必重复安装。
- **识别特征**：工具列表里有 `subagent`、`list_subagent_models`、`list_agents`；或存在 `~/.dsh/`、环境变量 `$DSH_HOME`。

## 2. 能力表

| 能力 | 怎么做 | 不支持时的降级 |
|---|---|---|
| spawn_worker | `subagent` 工具（后端为进程内 spawn），传 `provider`、`model`、`reasoning_effort`（`provider` 和 `model` 必须一起给；`reasoning_effort` 必须和这两个一起出现），可选 `name`、`agent_preset`。调用后立即返回 `started subagent <name>`，不等结果。**首次运行先调用 `list_subagent_models`**，把档位映射写进 PLAYBOOK“选档偏好”（注明宿主 dsh）。需开启 `modelSelection`：文档称 Web 和 Desktop 预设已为 spawn 开启，并提供 `list_subagent_models` | 路由未授权报 `MODEL_ROUTE_NOT_ALLOWED`：先调 `list_subagent_models`，只用返回的路由；设置关闭时只能用父代理当前的 provider/model，档位只靠思考深度区分，台账备注写明 |
| monitor | 子代理完成时 dsh 会通知父代理；另用 `list_agents` 看子代理树（状态 running / inactive，**不代表任务是否完成**，以完成通知和交付内容为准） | 等完成通知，交付格式里写清结果 |
| message_worker | `send_message`，给子代理树里的成员发消息（纠偏、回答 CHECKPOINT） | 停掉后带补充信息重新派 |
| stop_worker | `interrupt_agent` 工具（祖先代理用，`agent` 填 `list_agents` 里的名称）：本地子代理只停当前一轮，排队的消息保留，之后还能用 `send_message` 继续。**随包配置默认关闭这个工具**（`tool-subagent-control` 的 `interrupt: false`，0.2.2-rc.5 `--dump-config` 核实，2026-12-04）；要用时由用户在 profile 的 `cordis.patch.yml` 里把它设为 `true` | 没开时等它自然结束，不合并其结果 |
| worker_usage | 没有给模型用的用量工具。用量记在会话日志里（`$DSH_HOME/sessions/<工作目录>/<session-id>/`，zstd 压缩的 jsonl）；`dsh headless --json` 每步的 `status` 事件带 `usage`（`inputTokens`、`outputTokens`、`cacheReadTokens`、`cacheWriteTokens`），0.2.2-rc.5 实测（2026-12-04）。从主会话读子代理用量的方式仍待核实。tokens 口径同 runtimes.md（input + output + cache_write，不含 cache_read） | 拿不到就 tokens、cost_usd 都填 null，不估算；以 DeepSeek 控制台账单为准，`flags` 记 `billing:deepseek` |
| schedule_checkin | dsh 的 Schedule（宿主级持久定时任务，时间类型 after、at、every、daily、weekly、cron、rrule；目标可复用已有 Session、新建 Session 或每次投递）。用“after/every + 复用当前 Session”做兜底巡检。面向模型的具体工具名：待核实 | 主会话在等待期间定期 `list_agents` |
| remote_workers | 无云端子会话。外部后端（ACP、Codex、Claude Code）**不支持选择模型**（挂载会失败），只能做跨厂商的一次性任务，且需 PLAYBOOK `worker_clis` 授权 | 只用本地 `subagent` |
| local_machine | 不适用：dsh 本来就在本地运行 | — |
| concurrency_limit | 每棵子代理树同时在线的子代理上限是 `maxActiveSubagents`（默认 8，超了报 `ACTIVATION_LIMIT_REACHED`，不排队）；嵌套深度是 `subagent` 设置的 `maxDepth`（默认 1，只允许直接子代理），在桌面端“插件 → 子智能体”页面改（0.2.2-rc.5 随包文档，2026-12-04）。并发数取它与 `resources.sh` 算出的槽位的**较小值** | 读不到容量时按 resources.sh 槽位 |

## 3. 档位映射 T0–T4 →（模型, 思考深度）

**额度成本偏好**：本宿主按 `calibration.md` 规则 9 属于低成本（`cost_weight: low`），难度拿不准时上调一整档；关键路径上的小任务不上调，遇到限流先降并发、不撤销上调（规则 11），上调的任务在 `flags` 记 `bias:+1(tier)`。

五档都用 flash，靠思考深度区分（2026-12-22 起 T3、T4 由 pro 换成 flash：flash 的编程评测已明显超过 pro、单价更低，依据见 `deepseek.md` 第 3 节）。下表 provider/model 名只是示意（直连 API 名为 deepseek-flash），**以 `list_subagent_models` 返回为准**，首次运行写进 PLAYBOOK。

| 档位 | 模型 | reasoning_effort |
|---|---|---|
| T0 | flash | low |
| T1 | flash | high |
| T2 | flash | high |
| T3 | flash | max |
| T4 | flash | max |

- 思考深度：0.2.2-rc.5 随包文档写 DeepSeek 适配器只有 `off`/`low`/`high`/`max`，**没有 `medium`**（第 5 节第 5 项）。所以 T1、T2 用 `high`（宁可一次做对；T1 也用 `high` 是用户的决定，2026-12-04）。T3、T4 用 `max`：这是用户的决定（2026-12-04），按 `SKILL.md` 红线第 7 条的例外照表使用。T3 与 T4 的模型和深度因此相同，**在 dsh 上从 T3“升一档”不会更强**：按 `calibration.md` 规则 5 的“升档无效”处理，不新开同配置会话重试。以 `list_subagent_models` 为准：不支持 `max` 时 T3、T4 用 `high`，不支持 `high` 时用支持的最高一级。能力提示：flash 的代码分 high 47、max 49（在 dsh 里实测，Coding Agent Index v2.1），T2 以上标 `⚠`，重要的 T3、T4 优先交给更强的模型。W 通道的 dsh 后端遇到 `medium` 按 `high` 跑；T3、T4 派 W 时传 `--effort max`。
- task 记录：`host` 记 `dsh`，`channel` 记 `A`，`model` 记 `list_subagent_models` 返回的 `<provider>/<model>`。

**本节映射的核实状态**（与 `calibration.md`“各宿主映射”的核实状态表同步改；不做每批探测）：
- 核实日期：2026-12-04（0.2.2-rc.5 随包文档：思考深度只有 off/low/high/max；T1–T4 的深度是用户当天的决定）；2026-12-22（T3、T4 换成 flash，按公开评测，未实跑）
- 待核实项：flash 对应的 provider/model 名只是示意，以 `list_subagent_models` 返回为准

## 4. 安装与调用

- 安装：`./install.sh --host dsh`（个人范围装到 `${DSH_HOME:-~/.dsh}/skills`；`--scope project` 装到 `<项目>/.dsh/skills`）。已用 `--host codex` 装到 `~/.agents/skills` 的，dsh 也能读到，不必重复安装。
- 调用：在 dsh（桌面端或其他前端）里调用 hq 技能（具体触发方式，如 `/hq`，待核实）。
- 首次运行：
  1. 在桌面端开启子代理模型选择（设置位置待核实，文档提到 `/model-selection-settings`）；
  2. 调用 `list_subagent_models`，按上表把 T0–T4 映射到返回的路由，写进 `.hq/PLAYBOOK.md`“选档偏好”；
  3. 跑一个 T0 和一个 T3 小任务，核对实际用的模型和深度。
- **W 通道**：`cli-worker.sh start --cli dsh --model <provider>/<model> --effort <off|low|high|max> …`，底层是 `dsh headless`（0.2.2-rc.5 实机核实，2026-12-04）。dsh 宿主用 `--cli dsh` 是宿主自己的 CLI，不需要 `worker_clis` 授权。适合要真正进程隔离的任务；一般派发仍优先用 `subagent`（有完成通知、能 `send_message`）。注意：
  - headless 没有 `--model` 参数，后端用 `backends/dsh.patch.yml` 覆盖默认模型。模型名以 DeepSeek 接口为准（实测本机可用 `deepseek-flash`、`deepseek-v4-pro`；写错会报 `INVALID_REQUEST` 并列出可用名，worker 状态为 failed）。
  - 思考深度只有 `off`/`low`/`high`/`max`，档位表里的 `medium` 会按 `high` 跑并写进 notes。
  - 没给 `--env-file` 时，后端打开凭据存储，桌面端保存的密钥可直接用；给了 `--env-file`（如辅助执行者单独计费的密钥）时，改用 `backends/dsh-envfile.patch.yml`，不打开凭据存储，以 env 文件里的 `DEEPSEEK_API_KEY` 为准（显式配置优先于隐式配置）。
  - `workspace-write` 是真正的文件沙箱（不限网络），沙箱写不了主仓库 `.git`，由 cli-worker 在沙箱外代提交。
  - 每次运行在 `${DSH_HOME:-~/.dsh}/sessions/` 留一份会话日志；首次使用会在 `${DSH_HOME:-~/.dsh}/profiles/` 下建 `headless` profile。

## 5. 已知限制与待核实项

- **空历史派发**（审核用，见 `../review-protocol.md` 第 2 节）：`subagent` 是否继承主会话历史待核实；W 通道新进程总是空历史，核实前独立审核走 W 或标“同上下文复核”。

1. **只读过文档、没有实机运行**（提交 4b399c3），以下各项都可能与实际版本不符。
2. 待核实：桌面端子代理模型路由设置在界面的哪个位置。
3. 已核实（0.2.2-rc.5 随包文档，2026-12-04）：子代理并发上限是 `maxActiveSubagents`（默认 8），嵌套深度是 `maxDepth`（默认 1），见第 2 节 concurrency_limit。
4. 已核实：非交互命令是 `dsh headless`，已接入 W 通道（`--cli dsh`，见第 4 节）。
5. 已按随包文档核实（0.2.2-rc.5，2026-12-04）：DeepSeek 适配器的思考深度只有 `off`/`low`/`high`/`max`，没有 `medium`（不支持的值报 `UNSUPPORTED_REASONING_EFFORT`）。子代理路由实际支持哪些深度仍以 `list_subagent_models` 为准。
6. 部分核实：用量在会话日志和 `dsh headless --json` 的 `status` 事件里（见第 2 节 worker_usage）；主会话读取子代理用量的方式仍待核实（暂填 null）。
7. 中止子代理用 `interrupt_agent`，但随包配置默认关闭（见第 2 节 stop_worker）。待核实：Schedule 面向模型的工具名；技能的调用方式。
8. 外部后端（ACP、Codex、Claude Code）不能选择模型，档位在这些后端上不生效。
9. flash 承担 T0–T2，复盘看这三档与 T3/T4 的一次通过率差异。

## 6. 能力缺口补救

协议见 `../blockers.md`。dsh 在用户电脑上运行，没有“用户电脑”类缺口。以下写法已在 DeepSeek Harness 桌面版 0.2.2-rc.5 自带的 CLI 上实机核实（2026-12-04，macOS，Seatbelt 沙箱；用 `dsh headless` 加临时 `DSH_HOME` 跑，默认 workspace-write 档）。桌面版不会把 `dsh` 放进 PATH，CLI 在 `/Applications/DeepSeek Harness.app/Contents/Resources/runtime/cli/bin/dsh`。桌面界面里的审批卡片和 `/permission` 命令按随包文档写，没有在界面上实测；版本升级后以 `dsh --help`、`dsh headless --help` 为准。

| 抽象能力 | dsh |
|---|---|
| request_env_change | **dsh 默认不限网络**：沙箱模式只管文件写入，不限网络（随包文档写明“网络仍不受限制”）。实测 bash 工具里 `curl ... https://example.com` 返回 200，没有放行开关可调。命令工具联不上网时，原因在本机网络、代理或防火墙，不在 dsh：告诉用户被挡的主机，请用户在本机网络或代理里放行；或 handoff_local_session |
| request_credential | 无表单。DeepSeek 密钥的环境变量名是 `DEEPSEEK_API_KEY`。三个来源，按优先级：桌面端设置里保存的密钥（写进 `$DSH_HOME/.credentials.yaml`，优先于环境变量）→ 启动 dsh 时的环境变量 → `<启动目录>/.env` → `$DSH_HOME/.env`。`dsh headless` 默认**不用**桌面端保存的密钥和登录凭据，只认环境变量和两个 `.env`。请用户用其中一种方式配好，不贴进聊天。实测父进程的普通环境变量会传进 bash 工具（`HQ_TEST_VAR` 能读到）；**`DSH_` 开头的变量会被 dsh 替换成自己管理的值**（`DSH_TEST_VAR` 读到空），给子任务传值时不要用 `DSH_` 前缀 |
| attach_local_machine | 不需要：已在本机 |
| handoff_local_session | 按 `../handoff-template.md` 生成，交给本机其他有浏览器能力的会话，或请用户换环境 |
| request_purchase | 只说明，不代买 |

**权限被拒时怎么放行**：dsh 的权限由沙箱档位（`read-only` / `workspace-write` / `danger-full-access`，只管文件写入）和审批策略（`ask` / `never`）组成，用权限预设（permission preset）一起切换。默认 `workspace-write` + `ask`：能写会话工作目录和临时目录，写其他位置会被拒。

- 拒绝原文（实测，写工作区外的文件）：`Operation not permitted`，后面跟 `[sandbox: file access denied under workspace-write mode]` 和 `[sandbox: escalation available — retry this exact command once with sandbox_permissions (the narrowest wider mode that suffices) + justification; the approval prompt asks the user]`。
- 交互会话（桌面端）：模型带 `sandbox_permissions` 和一句理由重试同一条命令，会弹审批卡片，用户批准后**只对这一次调用**生效。要长期切换，用户在会话里输入 `/permission`（不带参数列出可选预设，带预设名就切换过去），只影响当前会话。
- 非交互运行（`dsh headless`）：没有审批通道。实测提权重试直接失败：`sandbox escalation to "danger-full-access" requires approval, but no approval channel is available`（`SANDBOX_ESCALATION_UNAVAILABLE`），不会卡住等待。`--approval-policy never` 时同样被拒。
- **只放行需要的那一项（推荐）**：要写工作区外的某个目录，启动时加 `--add-dir <物理绝对路径>`（可重复）。只对这次运行生效，恢复会话时要重新给。实测同一条写命令加 `--add-dir` 后成功，其他目录仍然受限。也可以用 `--permission-mode <预设名>` 换预设，同样只对这次运行生效。
- 不建议 `--permission-mode danger-full-access`（不限文件写入、不审批），也不建议 `--permission-mode auto`（实验性的 Auto review，不提供文件沙箱），除非用户明确授权。也可以请用户在本地另开会话执行。
