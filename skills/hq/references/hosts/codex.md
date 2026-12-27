# 宿主适配：OpenAI Codex

## 1. 概述与适用版本

- 适用：Codex CLI（目标版本 0.172.0）作为 hq 的宿主，另可用 W 通道启动 `codex exec` 子进程。
- 2026-12-12 更新：原生子代理 `hq-t0…t4` 已用 codex-cli 0.177.3 实机核实（第 8 节）；Codex 作主宿主的放行规则见第 7 节。
- 核实状态（2026-11-25，本环境装不了 codex，没有实机运行）：
  - **已按官方文档核对**（限定官方域名的搜索摘要）：自定义 agent 放在 `~/.codex/agents/`（个人）或 `<项目>/.codex/agents/`（项目），每个文件一个 agent，必填 `name`、`description`、`developer_instructions`，可选 `model`、`model_reasoning_effort`、`model_reasoning_summary`、`model_verbosity`；文件里的值优先，只设 model 时沿用之前解析出的 effort；`sandbox_mode`、`approval_policy`、`model_provider`、`mcp_servers` 写在 agent 文件里不覆盖父会话；缺 `developer_instructions` 的文件据报被忽略，`instructions`、`reasoning_effort` 键不生效。技能目录：个人 `~/.agents/skills/`，仓库 `.agents/skills/`。`codex exec` 不传提示词或传 `-` 时从 stdin 读到 EOF 再执行；`--json` 逐行输出 JSON 事件，`turn.completed` 带 usage（input_tokens 含 cached_input_tokens，output_tokens 含 reasoning_output_tokens，值为线程累计）。
  - **仍待核实**：`-m`、`-c key=value`、`-s` 的确切写法；并发上限 `agents.max_concurrent_threads_per_session`（旧名 `agents.max_threads`）。
- 本文件涉及的 claude 参数（W 通道用）已用 `claude --help`（2.1.331）核实：`-p/--print`、`--model`、`--output-format stream-json`、`--effort`、`--verbose`、`--permission-mode`。

## 2. 能力表

| 能力 | 怎么做 | 不支持时的降级 |
|---|---|---|
| spawn_worker | 优先 Codex 原生子代理：`spawn_agent`（参数 `task_name`、`agent_type: "hq-tN"`、`message`；不传模型，由 agent 文件决定），可并行；子代理继承宿主的沙箱和工作目录（第 8 节，已实机核实）。其次 W 通道：`cli-worker.sh start --cli codex --model <m> --effort <e> --brief <文件>`，模型和深度逐任务指定 | Codex 当宿主时 W 通道要先装放行规则（第 7 节），否则 `start` 退出码 3；都不可用则降级为主会话串行亲自执行 |
| monitor | 原生子代理：`list_agents`（返回每个子代理的 `running` / `completed`（附最后回复）/ `interrupted`），`wait_agent`（参数 `timeout_ms`）等待完成。W 通道：`cli-worker.sh wait [--id <id>] --timeout <分钟>` 阻塞到任一 worker 结束或超时（超时输出带各 worker 的 `idle_sec` 和资源读数；宿主的命令有时长上限时，`--timeout` 设得比它短）；`status --id <id>` 看单个（运行中带 `idle_sec`），输出 `out.jsonl` 看进度 | 主会话定期 `cli-worker.sh wait --timeout <分钟>` 或 `list` |
| message_worker | 原生子代理：`send_message`（按官方配置 `agents.interrupt_message` 默认 true，会打断子代理当前这一轮再处理新消息）。W 通道不支持 | `stop` 后带补充信息重新 `start`（新 id）|
| stop_worker | 原生：`interrupt_agent`（返回 `previous_status`，之后 `list_agents` 显示 `interrupted`，正在跑的命令被中止；实测 `sleep 120` 约 30 秒处被停下）。W 通道：`cli-worker.sh stop --id <id>`（对 worker 的整个进程组和带本次尝试标记的残留进程 TERM，10 秒后 KILL；worktree 和分支保留，确认不要了用 `clean --id <id>` 删）| 等它自然结束，不合并其结果 |
| worker_usage | 原生子代理：`codex exec --json` 里宿主 `turn.completed` 的 usage **只含宿主自己**，不含子代理；子代理的线程 id 在 `collab_tool_call`（`tool: spawn_agent`）事件的 `receiver_thread_ids` 里，用量读 `~/.codex/sessions/**/rollout-*-<线程id>.jsonl` 最后一条 `token_count` 事件的 `info.total_token_usage`（字段与 `turn.completed.usage` 相同，口径同下）。交互会话没有 `--json` 时，从宿主 rollout 的 `spawn_agent` 调用找线程。W 通道：`cli-worker.sh usage --id <id>`，解析 `out.jsonl` 里 `turn.completed` 的 usage；tokens = input + output + cache_write，不含 cache_read（codex 的 `input_tokens` 含 cached，脚本已扣除；output 已含 reasoning，不重复加；usage 是线程累计值，单次 exec 取最后一条）；cost_usd 一般拿不到。| 拿不到填 null，不估算 |
| schedule_checkin | **云端会话**：`automations_create` 能定时叫醒当前会话（2026-12-25 实测，10 分钟和约 60 分钟各一次都醒，见 `../dispatch.md` 第 5 节）。**本机会话**：没有定时唤醒，后台命令结束也不会叫醒会话（2026-12-25 实测，本机 0.180.0）。用 `/hq --pack … --publish` 派出去的任务，派发器会来叫醒主会话，见 `../dispatch.md` 第 5 节 | 主会话在等待期间运行 `cli-worker.sh wait --timeout <巡检间隔分钟>`：有 worker 结束就处理，超时就核对进度与资源后接着等；也可定期 `list` |
| remote_workers | `codex exec --cloud --json -m <模型> --effort <深度>`，要 codex 0.180.0 或更新，见第 9 节。通常经 `dispatch.py` 用（`../dispatch.md`） | 用 W 通道在本机跑，或主会话串行 |
| local_machine | 不适用：Codex CLI 本来就在本地运行 | — |
| concurrency_limit | `agents.max_concurrent_threads_per_session`（旧名 `agents.max_threads`）；不设置时实测最多同时 3 个子代理（不含宿主），第 4 个 `spawn_agent` 返回 `agent thread limit reached`，等一个结束再派。并发数取它与 `resources.sh` 算出的槽位的较小值 | 无法读取配置时按 resources.sh 槽位 |

## 3. 档位映射

**额度成本偏好**：本宿主按 `calibration.md` 规则 9 属于低成本（`cost_weight: low`），难度拿不准时上调一整档；关键路径上的小任务不上调，遇到限流先降并发、不撤销上调（规则 11），上调的任务在 `flags` 记 `bias:+1(tier)`。

具体型号以 `codex` 可用模型为准，不要凭记忆填：运行 hq 技能目录下的 `scripts/assist-config.py models` 看本机模型目录（读 `codex debug models`，失败时读 `~/.codex/models_cache.json`；含每个模型支持的思考深度、是否即将下线），`assist-config.py suggest` 按模型说明给出 T0–T4 推荐。首次运行时把实际映射写进 PLAYBOOK。

| 档位 | 模型档次 | reasoning effort |
|---|---|---|
| T0 | 最快的小模型（代码任务派 `hq-t1`，`calibration.md` 规则 12） | medium |
| T1 | 快速的中档模型 | medium |
| T2 | 中档模型 | xhigh |
| T3 | 最强模型 | high |
| T4 | 最强模型 | high（和 T3 相同，升档无效时按 `calibration.md` 规则 5：先调研或拆小） |

中档档位给的是最强模型时（如 T2 用 `gpt-6.3-astra`），深度按 `tier_effort.py` 取（T2 为 medium），不用 xhigh。是否支持某个深度看模型目录的 `supported_reasoning_levels`。T3 的独立审核用最强模型 / medium。

**依据**（Artificial Analysis Coding Agent Index v2.1，Codex 里实测，2026-12-22 查询，来源同 `claude-code.md` 第 3 节）：

| 模型 / 深度 | 得分 | 每任务花费 | 每任务用时 |
|---|---|---|---|
| gpt-6-luna / max | 26 | $0.19 | 23.5 分 |
| gpt-6.2-sol / low、medium、high、xhigh | 37、45、47、50 | $0.33、$0.57、$0.76、$0.90 | 7.2、8.4、10.6、12.6 分 |
| gpt-6.3-astra / low、medium、high、xhigh、max | 34、50、54、54、55 | $0.52、$1.05、$2.15、$3.35、$6.20 | 6.1、8.1、10.5、14.4、22.7 分 |

- T0 的小模型用 medium：gpt-6-luna 综合分（Intelligence Index v5.1）low 只有 9，medium 16，和 haiku/low 的 17 相当，每任务仍只要约 $0.05。想更稳可用 `gpt-6.2-sol`/low（综合 36、代码 37，$0.22–0.33）。
- GPT 系在低深度掉分多，所以各档深度比抽象档位表高；astra 的 xhigh 不加分、贵 56%，T4 不用。
- 赶时间的 T2（关键路径）可用 `gpt-6.3-astra`/medium：和 sol/xhigh 同为 50 分，用时约少三分之一，花费多约 17%。
- 已装的 `hq-t*` 模板和已保存的配置不会自动改：用 `install.sh --host codex --with-agents --model-map auto --force` 或改 `--assist-effort` 更新。

思考深度的准确取值见第 6 条。HQ 派活只用 `low`–`xhigh`；`max`、`ultra`、`persistent` 只在用户明确要求时用。

跨厂商记录：task 的 `model` 写成 `codex:<模型名>`。

**本节映射的核实状态**（与 `calibration.md`“各宿主映射”的核实状态表同步改；不做每批探测）：
- 核实日期：2026-12-12（codex-cli 0.177.3：原生子代理 `hq-t0…t4` 按档位派出、各思考深度级别逐个实测，见第 5 节、第 8 节）
- 待核实项：各档具体型号不在本表固定，以本机模型目录（`assist-config.py models`）为准，首次运行写进 PLAYBOOK

## 4. 安装与调用

- 技能：复制 `skills/hq/` 到 `~/.agents/skills/hq`（个人）或仓库 `.agents/skills/hq`。
- 调用：在 Codex 会话里用 `$` 点名技能（如 `$hq <目标>`、`$hq --stay`、`$hq-retro`），或输入 `/skills` 从列表里选；描述匹配时模型也会自动选用（按官方文档整理，未实机运行）。
- agent 模板：复制 `adapters/codex/agents/hq-t*.toml` 到 `~/.codex/agents/`（个人）或 `<项目>/.codex/agents/`（项目），或用 `./install.sh --host codex --with-agents`（按 `--scope` 自动选目录；旧写法 `--with-codex-agents` 仍可用）；然后替换模型占位符，见 `adapters/codex/README.md`。也可以安装时直接填模型：`--with-agents --model-map 'T0=<模型>,…,T4=<模型>'`（思考深度按档位写入），本机装了 codex 时写 `--model-map auto` 按模型目录自动推荐。
- 辅助执行者：在别的宿主（如 Claude Code）上用 Codex 当辅助，一条命令配好并对所有项目生效：`python3 <hq 技能目录>/scripts/assist-config.py set --scope user --use codex --auto-models`（或在会话里 `/hq --assist codex --save`）；`assist-config.py check` 校验模型和思考深度。
- Codex 当主宿主时的放行规则：`./install.sh --host codex --with-codex-rules`，或 `bash <hq 技能目录>/scripts/cli-worker.sh codex-rules > ~/.codex/rules/hq.rules`；见第 7 节。
- W 通道：`bash skills/hq/scripts/cli-worker.sh start --id t2 --cli codex --model <m> --brief <文件>`；简报经 stdin 传入。sandbox 默认 `workspace-write`；`danger-full-access` 必须另加 `--allow-dangerous`，否则拒绝（退出码 2）。

## 5. 已知限制与待核实项

- **空历史派发**（审核用，见 `../review-protocol.md` 第 2 节）：原生子代理是否继承主会话历史待核实；W 通道（`cli-worker.sh` 新进程）总是空历史，需要独立审核时走 W 或标“同上下文复核”。

1. **已实机核实**（codex-cli 0.172.0，macOS 26.6.2，2026-11-25）：`codex exec` 的 `-m`、`-c model_reasoning_effort=low|medium`、`-s read-only|workspace-write`、`--json`、`-` 读 stdin 都被接受，经 cli-worker.sh 实跑通过；生效的 model、effort 可在 `~/.codex/sessions/**/rollout-*.jsonl` 的 `turn_context` 里看到。`-s danger-full-access` 只在 `--help` 里核对，未实跑。worktree 本身是 git 仓库，不需要 `--skip-git-repo-check`；`codex exec` 非交互运行，无需额外的自动批准参数。
2. agent TOML 的字段名和放置目录**已实机核实**（codex-cli 0.177.3，2026-12-12）：`hq-t0`…`hq-t4` 放进 `~/.codex/agents/` 即可按 `agent_type` 派出，各子代理会话记录里的 `model`、`effort` 与文件一致（T0 gpt-6-luna/low … T4 gpt-6.3-astra/high），`developer_instructions` 生效（子代理按 STATUS/BRANCH/… 格式交付）。
3. usage 字段已实机核实：`turn.completed.usage` 含 `input_tokens`、`cached_input_tokens`、`cache_write_input_tokens`、`output_tokens`、`reasoning_output_tokens`，`be_usage` 的口径（input − cached + output）不变；恢复会话（`exec resume`）时 usage 是累计值，cli-worker.sh 不处理 resume，用到时需自行做差。
4. 原生子代理的监控、补充信息、中止、用量取法已实机核实，见第 2 节和第 8 节。
5. 是否有定时唤醒能力待核实，暂按没有处理。
6. 0.180.0 之前的 codex 在云端不能指定思考深度（第 9 节）。思考深度按模型而定：`codex debug models` 每个模型带 `supported_reasoning_levels`，`assist-config.py check` 会校验配置的深度是否被支持。
   **已实机核实**（codex-cli 0.177.3，2026-12-12；查了程序里的枚举、模型目录，并用 `codex exec` 逐个级别实测）：
   - `model_reasoning_effort` 一共 9 个合法值，由低到高：`none`、`minimal`、`low`、`medium`、`high`、`xhigh`、`max`、`ultra`、`persistent`。写别的值会被服务端拒绝。
   - **`none`–`max` 是服务端的推理档位**。服务端报错列出的全部合法值只有这 7 个，每个模型只接受其中一部分：gpt-6.3-astra、gpt-6.2-sol 接受 `low`–`max`，拒绝 `none` 和 `minimal`；gpt-6-luna 接受 `none`、`low`–`max`，拒绝 `minimal`。
   - **`ultra` 和 `persistent` 是 Codex 客户端模式**，不是更高的推理档位。按模型目录的说明，`ultra` 是“最高推理 + 自动分派子任务”，`persistent` 是“长任务持续工作”（需要 0.177.0 以上）。目录里 `ultra` 列在大多数 gpt-6.x 模型下，luna 系和隐藏模型没有；`persistent` 目前只有 gpt-6.3-astra。
   - 客户端不按目录拦截：目录没列的模型用 `ultra` / `persistent` 也能跑（实测 gpt-6-luna + ultra、gpt-6.2-sol + persistent 都返回了结果），但效果没有保证。运行记录 `turn_context.effort` 只记客户端的名字，看不到实际发给服务端的档位。
   - 所以推荐级别只用该模型目录列出的值；目录没列的 `none`、`minimal` 不推荐（即使个别模型的服务端接受）。
7. W 通道 sandbox 默认 workspace-write。**实测沙箱不能写 `.git`**：worktree 的 git 目录在主仓库 `.git/worktrees/<id>`，`git add` 建不了 `index.lock`，worker 自己提交会失败；用 `--add-dir` 把主仓库 `.git` 加为可写目录也无效。官方文档把可写根目录下的 `.git` 列为只读保护路径，没有放开的配置项。这是有意的：worker 能改钩子或 git 配置的话，之后在沙箱外运行 git 时就会执行它写的代码。所以**保留沙箱，提交交给 cli-worker**：Codex 正常退出（退出码 0）后，cli-worker 在沙箱外把 worktree 里的改动提交到 `hq/<id>`（提交信息“<id>: worker 交付（cli-worker 代提交）”；禁用钩子和签名；失败只写进 `log`）。v0.23.0 起所有后端的可写档位都默认这样代提交。read-only 和失败的 worker 不代提交。简报里可以写“不必自己提交”，省掉一次失败的尝试。
8. 旧名 `agents.max_threads` 与新名并存的行为待核实；不设置时默认最多 3 个并发子代理（实测）。
9. **Codex 作主宿主、开启 `assist` 时**（2026-11-25 实测：codex-cli 0.172.0，`codex exec --approve-for-me`，即 workspace-write 加自动审核。下面 W 通道和提交两条已由第 7 节的放行规则解决，保留原记录供对照）：
   - `assist.use` 里的 `codex` 与主宿主相同，按 `calibration.md` 规则 10 跳过（`assist_skip:codex:same_as_host`）；想用更便宜的 Codex 模型，直接按第 3 节映射派自己的子代理。
   - **W 通道用不了**：沙箱禁止写 `.git`，`git worktree add` 建不了 worktree，辅助一个都派不出去，按“不可用”停用（实测记为 `unavailable:git_worktree_protected`），剩余任务全部由 Codex 自己做，没有停下来问用户。
   - **主宿主自己也提交不了**：改动留在当前工作区未提交，`hq/<id>` 分支流程走不通；自动审核（`--approve-for-me`）没有为写 `.git` 申请权限。交互运行时用户批准写 `.git` 能否解决，待核实。
   - **`resources.sh` 读不到 `sysctl`**：v0.5.1 及以前会把读不到当成 0、报 `RED`/0 槽位；现已改为报 `UNKNOWN`、最多 1 个槽位，并列出 `unreadable`。
   - `--approve-for-me` 已隐含 workspace-write，不能再加 `-s`（会以参数错误退出）。

## 6. 能力缺口补救

协议见 `../blockers.md`。Codex CLI 在用户电脑上运行，没有“用户电脑”类缺口；常见的是沙箱限制网络和写权限。以下写法已在 codex-cli 0.172.0（macOS，seatbelt 沙箱）上实机核实（2026-12-04）；版本升级后以 `codex --help` 为准。

| 抽象能力 | Codex |
|---|---|
| request_env_change | 无自助审批工具。workspace-write 沙箱默认不联网（沙箱内 `CODEX_SANDBOX_NETWORK_DISABLED=1`，`curl` 连不上，连本机代理 `127.0.0.1` 也被挡）。放行方式：只对这次运行加 `-c sandbox_workspace_write.network_access=true`（`codex` 和 `codex exec` 都支持，实测由 000 变为 200）；需要长期放行时由用户自己在 `~/.codex/config.toml` 的 `[sandbox_workspace_write]` 写 `network_access = true`。推荐只在需要联网的那批任务用命令行参数，不改全局配置 |
| request_credential | 无表单。请用户在启动 codex 的终端里设好环境变量（实测父进程的环境变量会传进沙箱，名字含 `KEY` 的也在），不贴进聊天；主会话只引用变量名。Codex 自己的登录用 `codex login`（ChatGPT 账号），或 `printenv OPENAI_API_KEY \| codex login --with-api-key` 从标准输入读密钥；`codex login status` 查看状态 |
| attach_local_machine | 不需要：已在本机 |
| handoff_local_session | 按 `../handoff-template.md` 生成；适合要已登录浏览器、GUI、真机，交给用户本机另一个有浏览器能力的会话或用户手动操作 |
| request_purchase | 只说明，不代买 |

**权限被拒时怎么放行**：交互会话里用户输入 `/permissions`（“choose what Codex is allowed to do”）切换权限档位；启动参数是 `--sandbox`/`-s`（`read-only` / `workspace-write` / `danger-full-access`）和 `--ask-for-approval`/`-a`（`on-request` / `never`，**只有交互式 `codex` 有，`codex exec` 不认 `-a`**，要写成 `-c approval_policy="on-request"`）；要写工作区外的目录用 `--add-dir <DIR>`。推荐只放行需要的那一项（如加 `--add-dir` 或只开网络），或在本地另开会话执行；不建议 `danger-full-access` 或 `--dangerously-bypass-approvals-and-sandbox`，除非用户明确授权。

## 7. Codex 作主宿主：沙箱与放行规则（v0.23.0）

**问题**：Codex 的 `workspace-write` 沙箱把**所有**可写根目录下的 `.git` 设为只读，而且默认不联网。宿主会话自己也受这条限制，不只是 worker。2026-12-12 用 codex-cli 0.177.3 的 `codex sandbox` 实测，以下三件事都失败（`Operation not permitted`）：worktree 里 `git add`/`git commit`、主仓库里 `git worktree add`、主仓库里 `git commit`。由此带来三个后果：
- W 通道派不出去：`cli-worker.sh start` 建不了 worktree。即使建得了，worker 进程继承宿主沙箱，也连不上模型接口。
- hq 的 `hq/<id>` 分支、合入、清理流程走不通。
- Codex 原生子代理（`hq-tN`）同样在沙箱里，改动只能留在工作区。

**为什么不直接关掉沙箱**：`danger-full-access` 或 `--dangerously-bypass-approvals-and-sandbox` 会让宿主和所有子代理的每一条命令都失去隔离，只为解决少数几条 git 命令不划算。Codex 自带的机制正好够用：execpolicy 规则（`~/.codex/rules/*.rules`）里 `decision="allow"` 的命令**在沙箱外运行、不弹确认**，其余命令照旧在沙箱里。2026-12-12 实测：`approval_policy=never` 下，被放行的 `git commit` 成功，没放行的 `git tag` 仍被沙箱拒绝。

**怎么装**：
- 推荐：`./install.sh --host codex --with-codex-rules`。写入 `~/.codex/rules/hq.rules`，放行刚装好的 `cli-worker.sh` 的绝对路径。`--scope project` 时写入 `<项目>/.codex/rules/hq.rules`，只在 Codex 信任该项目时加载。
- 手动：`bash <hq 技能目录>/scripts/cli-worker.sh codex-rules > ~/.codex/rules/hq.rules`。可以带多个绝对路径参数，一次放行多个安装位置。
- 装完要重开 Codex 会话才生效。核对：`codex execpolicy check --pretty --rules ~/.codex/rules/hq.rules -- git commit -m x`。撤销：删掉该文件。

**端到端实测**（2026-12-12，codex-cli 0.177.3，macOS）：
- **对照组**：没装规则时，在 Codex 沙箱里调用 `cli-worker.sh start`，退出码 3，什么都没建。
- **装上规则后**：用 `codex exec -s workspace-write -c approval_policy=never` 当宿主，依次执行 `bash <绝对路径>/cli-worker.sh start --cli codex --model gpt-6-luna …`，轮询 `status`，再执行 `git merge --no-edit hq/e1`、`git worktree remove`、`git branch -d`。结果：
  - 全部退出码 0；
  - worker 正常连上模型接口，约 30 秒完成；
  - cli-worker 把改动代提交到 `hq/e1`，宿主快进合入。
- **环境变量**：经规则在沙箱外运行的命令**仍会继承** `CODEX_SANDBOX_NETWORK_DISABLED=1`，但实际能联网。所以 cli-worker 只把这个变量写进 notes 提醒，不据此拒绝。

**放行范围**（只有这些，`git push`、`git branch -D`、`git rebase`、`git checkout` 等仍走沙箱或确认）：
| 命令前缀 | 用途 |
|---|---|
| `bash <cli-worker.sh>`、`<cli-worker.sh>` | 建 worktree、启动和管理 worker、代提交；worker 本身仍按 `--sandbox` 隔离 |
| `git worktree add/remove/prune` | 为任务建、删 worktree |
| `git add`、`git commit`、`git merge`、`git cherry-pick` | 提交、合入审核通过的任务 |
| `git branch -d` | 删除已合入的 `hq/<id>` 分支 |

**调用要求**：规则按命令参数前缀精确匹配。要写字面路径，如 `bash /Users/me/.agents/skills/hq/scripts/cli-worker.sh start …`、`git commit -m …`，并且在仓库根目录执行。用变量（`"$S"`）、`$(…)`、重定向或 `git -C <目录>` 的写法匹配不上，会回到沙箱里执行；这时 cli-worker 以退出码 3 提示。

**没装规则时**：`cli-worker.sh start` 退出码 3，W 通道和辅助执行者按“不可用”处理，任务由原生子代理或主会话执行，改动留在工作区不提交。汇报里给出上面的安装命令，提交留给用户。交互会话里，用户逐条批准宿主的提权请求也能临时解决。

**风险说明**：被放行的 `git commit`/`git merge` 在沙箱外运行，会执行仓库自己的钩子，等同于用户自己在终端里提交。cli-worker 的代提交禁用了钩子，因为 worker 改得了 `.husky` 之类仓库内的钩子目录。

## 8. 原生子代理（hq-t0…hq-t4）实测（2026-12-12）

2026-12-12 用 codex-cli 0.177.3（macOS）实测，宿主是 `codex exec -s workspace-write -c approval_policy=never`，档位模板用 `adapters/render.sh --model-map` 生成，放在 `~/.codex/agents/`。

- **派发与档位**：宿主用 `spawn_agent` 按 `agent_type` 并行派出五个档位。各子代理会话记录（`turn_context`）里的模型和思考深度都与模板一致，T0 gpt-6-luna/low、T1 gpt-6.2-sol/low、T2 gpt-6.2-sol/medium、T3 gpt-6.3-astra/medium、T4 gpt-6.3-astra/high。子代理按模板里的 STATUS/BRANCH/… 格式交付。
- **并发**：默认最多同时 3 个子代理，超出时 `spawn_agent` 返回 `agent thread limit reached`。宿主会先 `wait_agent` 再补派，派发计划要按 3 个槽位排，或者在 `~/.codex/config.toml` 的 `[agents]` 设 `max_concurrent_threads_per_session`。
- **沙箱与目录**：子代理继承宿主的沙箱（workspace-write）和工作目录，模板里不能单独设置。
- **在 worktree 里交付**：要在宿主装了第 7 节的放行规则之后才能走通。流程是：
  1. 宿主 `git worktree add -b hq/<id> .hq/worktrees/<id> HEAD`；
  2. 简报里要求子代理只在该 worktree 里改，提交时用 shell 工具的 **`workdir` 参数**指向 worktree，再执行 `git add …`、`git commit -m …`，**不要用 `cd …&&` 或 `git -C`**，否则匹配不上放行规则；
  3. 实测子代理在 `hq/a` 上提交成功，说明放行规则对子代理同样生效。
  
  没装规则时子代理提交不了，改动留在 worktree 里，由宿主经规则代为提交，或者改用 W 通道。
- **监控、补充、中止**：分别用 `list_agents`、`send_message`、`interrupt_agent`、`wait_agent`。中止后状态为 `interrupted`，正在跑的命令被停下。实测这次没有用到单独的关闭工具；`codex` 二进制里还有 `close_agent`、`resume_agent`、`followup_task` 等名字，没有实测。
- **用量**：见第 2 节 `worker_usage`。宿主 `turn.completed` 不含子代理，要逐个读子代理的 rollout。

## 9. 从本机派到 Codex 云端（`dispatch.py`，`../dispatch.md`）

命令是 `codex exec --cloud --json -m <模型> --effort <深度> "<启动提示词>"`，从仓库目录运行。实测（2026-12-24，macOS，codex-cli 0.177.4 和 0.180.0）：

- **思考深度要 0.180.0**：`codex exec` 从这一版起有 `--effort`。更早的版本在云端没有办法指定深度（`-c model_reasoning_effort=` 会被拒绝），派发器探测不到 `--effort` 就不派，提示运行 `codex update`。
- 指定的模型和深度都生效：sol·low、sol·high、astra·xhigh、luna·medium 建的会话，用 `codex resume --cloud <线程 ID>` 打开看到的和指定的一致。写不支持的深度直接报错，不建会话。
- 仓库取自当前目录的 GitHub 远程；不在仓库里启动会得到空工作区。
- 建好会话先输出带 `thread_id` 的 `thread.started`，之后一直输出到这一轮结束。中途杀掉本地进程，云端照常跑完，所以开工后派发器就断开。
- **云端默认只读**，连 `.git` 也写不了；写文件、联网要在会话里申请权限，由平台自动审批。派发器在启动提示词最前面写明这一点，并让它先克隆到临时目录，在克隆里做、提交、推送。
- 云端权限由平台决定，本地改不了：0.180.0 程序里写着 `--cloud uses server-managed permissions and web search`、`--cloud cannot apply local provider, profile, permission, or worktree options`，所以派发器不加 `--sandbox` 之类的参数（2026-12-27 只查了程序里的文字，没有实跑）。
- 经派发器真实推送：sol·high 约 1.5 分钟开工，正常交付。**luna·medium 3 次都没开工**（两次遇到只读没申请权限就结束，一次说云端环境不可用），按“启动不明”登记；云端代码任务不要用 luna。
- 报 `request outcome may be unknown` 时会话可能已经建了，按“启动不明”处理，不自动重派。
- **叫醒 Codex 主会话**（2026-12-25 实测，各一次）：云端 `codex exec resume --cloud --json <线程ID> "<话>"`，约 13 秒回复，线程 ID、模型和深度不变；本机 `codex queue --thread <线程ID> --message "<话>"`，打开着的界面 5 秒内自己开始新一轮。会话里 `CODEX_THREAD_ID` 就是自己的线程 ID，本机是 v7 UUID，云端是 v8，脚本据此分辨。
- **Codex 本机当主会话**：默认沙箱不联网，`coord.py` 取不到也推不上协同分支，要在沙箱外运行。`approval_policy = "never"` 时不会弹确认，只能由用户自己在 `~/.codex/rules/` 里加一条放行（写实际的绝对路径）：`prefix_rule(pattern=["python3", "<hq 技能目录>/scripts/coord.py"], decision="allow")`。`--with-codex-rules` 不带这一条：它让 Codex 能联网推送协同分支，由用户决定。不要替用户加。
- 额度不足、没登录、账号不能用云端的提示文字取自源码或同类提示，没有实际遇到过。
