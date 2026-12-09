# 宿主适配与辅助执行者：Antigravity（agy）

`SKILL.md` 只引用抽象能力（spawn_worker、monitor 等）。本文件写这些能力在 Antigravity 里的具体做法。通道的通用规则见 `../runtimes.md`。

## 1. 概述与核实状态

Antigravity 在 hq 里有两种角色：

- **宿主**（v0.19.0 起）：在 Antigravity CLI（命令 `agy`）或 Antigravity 桌面端的会话里运行 `/hq`。主会话用原生子代理工具 `invoke_subagent` 派活，子代理在隔离的 git worktree 里干活，完成后自动给主会话发消息。第 2–6 节写这种用法。
- **辅助执行者**：别的宿主（Claude Code、Codex 等）按 `calibration.md` 规则 10 把需求明确的 T0–T2 任务（`max_tier` 为 T3/T4 时含到该档）交给它，经 W 通道（`scripts/cli-worker.sh --cli antigravity`）执行，产出由主宿主审核。第 7 节写这种用法。在 Antigravity 宿主上，`assist` 名单里的 `antigravity` 与主宿主相同，按规则 10 跳过（`assist_skip:antigravity:same_as_host`）。

核实状态（2026-12-08，agy 1.5.26，macOS）：

- **已实机核实**：技能发现（项目 `.agents/skills`、个人 `~/.agents/skills` 和 `~/.gemini/config/skills`）；斜杠调用技能（`/hq <参数>`，带 `disable-model-invocation: true` 的阶段技能也能用斜杠调用，只是不出现在模型看到的技能列表里）；会话里的工具名和参数（`invoke_subagent`、`define_subagent`、`manage_subagents`、`send_message`、`schedule`、`manage_task`、`swarm`）；`define_subagent` + `invoke_subagent(Model="flash_lite", Workspace="branch")` 派一个写文件并提交的子代理，完成消息自动回到主会话，提交在主仓库里直接可见。W 通道见第 7 节。
- **只看过工具说明，未实跑**：`Workspace="share"`、`send_message` 给运行中的子代理、`manage_subagents kill`、`schedule`。
- **待核实**：`invoke_subagent` 的 `flash_lite`/`flash`/`pro` 对应的具体模型（`agy models` 只列出主模型的四个思考深度）；子代理用量怎么取。

**识别特征**：工具列表里有 `invoke_subagent`、`define_subagent`、`manage_subagents`（这三个名字是 Antigravity 独有的）；或存在 `~/.gemini/antigravity-cli/`、`~/.gemini/antigravity/`。台账头部 `host: antigravity`。

## 2. 能力表

| 能力 | 怎么做 | 不支持时的降级 |
|---|---|---|
| spawn_worker | A（原生子代理）：本会话第一次派发前用 `define_subagent` 定义两个类型（每个会话定义一次即可）：`hq-worker`（`EnableWriteTools=true`，改代码、跑命令）和 `hq-reader`（`EnableWriteTools=false`，只读调研）；`SystemPrompt` 写“按任务说明工作，只在当前工作目录内读写，完成后按说明里的交付格式回复”，两者都不开 `EnableSubagentTools`（子代理不再派子代理）。然后 `invoke_subagent(TypeName, Role="<2–5 个词的岗位名>", Model=<第 3 节>, Workspace=<见下>, Prompt=<完整任务说明>)`，立即返回子代理的 `conversationId`。**改代码的任务必须 `Workspace="branch"`**（实测：在 `~/.gemini/antigravity-cli/worktrees/<主会话 id>/` 下建同一仓库的 git worktree，分支名自动生成，如 `subagent-<Role>-<TypeName>-<随机串>`）；只读任务用默认 `inherit`。W：`cli-worker.sh start --cli antigravity --model <m> ...`，是宿主自己的 CLI，不需要 `worker_clis` 授权 | 没有 `invoke_subagent` 时用 W；没有 shell 时降级模式（主会话串行亲自做，channel 记 `main`） |
| monitor | A：子代理完成或卡住时自动给主会话发消息，**不要轮询**；需要总览时 `manage_subagents(Action="list")` 看每个子代理的 `conversationId` 和状态。W：`cli-worker.sh status --id <id>` / `list` | 等完成消息 |
| message_worker | A：`send_message(Recipient=<conversationId>, Message=...)`，用于回答 CHECKPOINT、纠偏；同一任务的后续工作发给原子代理，不另派新的 | W 无回信通道：`stop` 后带补充信息重新 `start` |
| stop_worker | A：`manage_subagents(Action="kill", ConversationIds=[...])`。**kill 会删掉它的 branch/share 工作区**：先把要留的提交挂到 `hq/<id>` 分支上（见第 4 节“归并”），再 kill。W：`cli-worker.sh stop --id <id>` | 等它自然结束，不合并其结果 |
| worker_usage | A：待核实。主会话 `stream-json` 的 `result.usage` 只含主会话自己的用量，不含子代理（实测）；拿不到就 tokens、cost_usd 填 null，不估算，`flags` 记 `billing:gemini`。W：`cli-worker.sh usage --id <id>`（tokens = input + output，不给费用）。剩余配额用 `agy usage` 看 | 填 null |
| schedule_checkin | `schedule(DurationSeconds=N, Prompt="HQ 巡检：读取 .hq/LEDGER.md，检查 RUNNING 任务", TimerCondition="any")`：有消息到达就提前取消；不要用 shell 的 sleep 计时。取消用 `manage_task` | A 有完成消息，一般不需要 |
| remote_workers | 不用。agy 有 `--remote-agent`，但 hq 未适配 | 只用本地 A 或 W |
| concurrency_limit | 默认 3。服务端容量不足时报 `UNAVAILABLE (code 503)`（W 实测多个同时跑更容易遇到），遇到后本批降到 2，`throttle_events` 计一次 | — |

**不用 `swarm` 工具**：它是预览功能，按工具说明只在用户输入 `/swarm` 或已有 swarm 时才能用，所有成员共享一块公开的留言板、配额消耗大；hq 的派发、审核、归并流程用 `invoke_subagent` 就够了。用户自己开了 swarm 时，hq 不接管它。

## 3. 档位映射 T0–T4 →（模型, 思考深度）

A 通道的 `invoke_subagent` 只能选四档模型，**不能逐任务指定思考深度**（子代理沿用各自模型的默认深度）。

| 档位 | A：`invoke_subagent` 的 `Model` | 需要精确深度时走 W（`--cli antigravity --model`） |
|---|---|---|
| T0 | `flash_lite` | `gemini-4-hydrogen-low` |
| T1 | `flash` | `gemini-4-hydrogen-low` |
| T2 | `flash` | `gemini-4-hydrogen-medium` |
| T3 | `pro` | `gemini-4-hydrogen-high` |
| T4 | `pro` | `gemini-4-hydrogen-xhigh` |

- `inherit`（沿用主会话的模型）是工具默认值；hq 按档位显式填，不用 `inherit`，免得所有档位都跑成主会话的模型。
- A 通道 T3 与 T4 都是 `pro`，**从 T3“升一档”到 T4 在 A 里不会更强**：T3 失败要升档时改走 W，用 `gemini-4-hydrogen-xhigh`（W 的沙箱不能写 `.git`、不联网，见第 7 节；需要联网或要自己提交的任务不适合）；W 也不合适时按 `calibration.md` 规则 5 的“升档无效”处理，由主会话亲自接手。
- W 列的模型名以本机 `agy models` 为准（随账号和版本变化）。首次在本宿主运行时把实际用的映射写进 PLAYBOOK“选档偏好”（注明宿主 antigravity）。
- `max` 只在用户明确要求时使用（`SKILL.md` 红线第 7 条）。

## 4. 安装与调用

- **安装**：`./install.sh --host antigravity`（个人范围装到 `~/.agents/skills`，和 Codex 共用；`--scope project` 装到 `<项目>/.agents/skills`）。已用 `--host codex` 装过的，Antigravity 也能读到，不必重复安装。也可以手动复制到 `~/.gemini/config/skills/`（Antigravity 专属的个人目录，实测能读到）。
- **调用**：在 agy 会话里输入 `/hq <目标>`、`/hq --stay`、`/hq-retro`；阶段技能同样用斜杠调用（`/hq-plan` 等）。也可以说“司令部模式”，让模型自己选中 hq。非交互运行：`agy -p "/hq <目标>"`（打印模式会一直等到子代理都交付才返回）。
- **找脚本**：先读 `~/.hq/skill-path`；没有就 `find ~/.agents/skills ~/.gemini/config/skills .agents/skills -path '*hq/scripts/resources.sh' 2>/dev/null | head -1`。
- **worktree**：A 的 branch 工作区在仓库外（`~/.gemini/antigravity-cli/worktrees/`），不需要 git 忽略；W 的 `.hq/worktrees/` 按 `SKILL.md` 第 6 步确认已被忽略。
- **归并**：子代理交付后，主会话在自己的工作目录里 `git branch -f hq/<id> <子代理分支>`（子代理分支名从 `git worktree list` 或子代理回复里取），之后按 `hq/<id>` 审核、合入，台账照常记 `hq/<id>`。合入后先 `manage_subagents kill`（会删掉它的工作区），再 `git worktree prune`、删掉自动生成的子代理分支。
- **首次运行**：确认 `define_subagent` 和 `invoke_subagent` 可用；把第 3 节映射写进 PLAYBOOK“选档偏好”。

## 5. 已知限制与待核实项

1. A 通道不能逐任务指定思考深度，T3 和 T4 相同（第 3 节）。
2. `flash_lite`/`flash`/`pro` 对应的具体模型和价格未知；台账“模型/深度”列照写 `flash` 等原值，复盘时按原值分组。
3. 子代理用量取不到（第 2 节 worker_usage），成本指标在本宿主上会缺失。
4. branch 工作区从主会话当前的提交建立；主会话未提交的改动会不会带过去，待核实。派发前先提交基线（SKILL.md 本来就要求子任务基于已提交的基线）。
5. 子代理定义（`define_subagent`）是否跨会话保留，待核实；每个新会话按第 2 节重新定义一次，同名重复定义的行为待核实。
6. 交互会话里子代理跑命令是否要逐条审批，取决于用户的权限预设（`~/.gemini/config/config.json` 的 `permissionPreset`、`autoExecutionPolicy`），实测打印模式下 `git commit` 不需审批。

## 6. 能力缺口补救

协议见 `../blockers.md`。agy 在用户电脑上运行，没有“用户电脑”类缺口。

| 抽象能力 | Antigravity |
|---|---|
| request_env_change | 无自助审批工具。主会话和 A 子代理默认不在沙箱里（实测）；用户开了终端沙箱（`config.json` 的 `enableTerminalSandbox`、启动参数 `--sandbox`）时命令不联网、不能写 `.git`，告诉用户本次关掉沙箱或改用不带 `--sandbox` 的会话；或 handoff_local_session |
| request_credential | 无表单。请用户在启动 agy 的终端里设成环境变量，不贴进聊天 |
| attach_local_machine | 不需要：已在本机 |
| handoff_local_session | 按 `../handoff-template.md` 生成，交给本机其他会话，或请用户换环境 |
| request_purchase | 只说明，不代买；配额不够时告诉用户 `agy usage` 查看剩余额度 |

**权限被拒时**：把被拒的命令原文告诉用户，请用户在会话里批准，或调整权限预设；不建议 `--dangerously-skip-permissions`，除非用户明确授权。

## 7. 作为辅助执行者（W 通道）

### 7.1 能力（作为 W worker）

| 项 | 说明 |
|---|---|
| 命令 | `agy --output-format stream-json --model <模型> [--sandbox \| --mode plan] [--effort <深度>] -p "<简报>"`。`-p` 不读 stdin，简报作为 `-p` 的值传入 |
| read-only | `--mode plan`：只在 `~/.gemini/antigravity-cli/brain/` 下写计划，工作区不变，命令被自动拒绝，退出码 0；结论在 `out.jsonl` 最后一行 `result.response` 里 |
| workspace-write（默认） | `--sandbox`：能写工作区文件；命令在沙箱里跑，**不能写 `.git`**（`index.lock: Operation not permitted`）、**不联网**（`curl` 退出码 7）；需要提权的命令在无界面模式下被自动拒绝。worker 提交不了，由 cli-worker 在 CLI 退出码为 0 时在沙箱外代提交到 `hq/<id>` |
| danger-full-access | `--dangerously-skip-permissions`，必须同时给 `--allow-dangerous`（未实跑） |
| 隔离 | 独立 git worktree，分支 `hq/<id>`；和其他 W worker 一样占本地资源，派发前过 `resources.sh` |
| 回报 | 没有回信通道，结果写在交付格式里，主会话用 `cli-worker.sh status/usage` 读取 |
| 用量 | `result.usage`：`input_tokens` 不含 `cache_read_tokens`，`output_tokens` 已含 `thinking_tokens`，tokens = input + output；不给费用（`cost_usd` 为 null），按 Google 账号配额计，可用 `agy usage` 看剩余额度 |
| 记录 | `--label antigravity`；task 记录 `assist: antigravity`，model 写 `antigravity:<模型名>` |
| 失败 | 服务端容量不足时报 `UNAVAILABLE (code 503)`、退出码 3（实测多个 worker 同时跑更容易遇到）；按“辅助不可用”处理，`flags` 记 `assist_unavailable:rate_limited`。并发不要超过 2 |

### 7.2 档位映射（W 通道：辅助执行者，或宿主上需要精确思考深度时）

模型名以本机 `agy models` 的输出为准（随账号和版本变化），写进 PLAYBOOK `assist.profiles.antigravity.models`。实测时列出的是同一个模型的四个思考深度：`gemini-4-hydrogen-low`、`-medium`、`-high`、`-xhigh`。

| 档位 | 模型 | 思考深度 |
|---|---|---|
| T0 | `gemini-4-hydrogen-low` | 已含在模型名里 |
| T1 | `gemini-4-hydrogen-low` | 同上 |
| T2 | `gemini-4-hydrogen-medium` | 同上 |
| T3（需授权） | `gemini-4-hydrogen-high` | 同上 |
| T4（需授权） | `gemini-4-hydrogen-xhigh` | 同上 |

- 思考深度有两种写法，二选一：模型名带后缀（如上表，`effort` 不填）；或模型名不带后缀（`gemini-4-hydrogen`）、在 `effort` 里填 `low|medium|high|xhigh|max`。两者同时给时 agy 会报 `conflicts with --effort`，所以后端在模型名已带后缀时不传 `--effort`，只在 notes 里记一句。
- 列表里只有一个模型族时，T3、T4 和 T2 的差别只有思考深度；按 `calibration.md` 规则 5，升档无效时不在这里重试，由主宿主接手。

### 7.3 配置（在别的宿主上把 Antigravity 当辅助）

1. 安装并登录 Antigravity CLI，确认 `agy` 在 PATH 上（不在时可设 `HQ_AGY_BIN=<agy 的绝对路径>`），`agy models` 能列出模型。
2. 在主宿主会话里一条命令配好（`--save` 对所有项目生效，换成 `--save-project` 只对当前项目生效）：

```
/hq --assist antigravity --assist-models T0=gemini-4-hydrogen-low,T1=gemini-4-hydrogen-low,T2=gemini-4-hydrogen-medium --save
/hq --assist codex,antigravity --save        # 想让 codex 优先、antigravity 兜底时再执行这一条
```

终端里等价的命令是 `python3 <hq 技能目录>/scripts/assist-config.py set --scope user --use antigravity --profile antigravity --cli antigravity --models T0=gemini-4-hydrogen-low,T1=gemini-4-hydrogen-low,T2=gemini-4-hydrogen-medium`。保存后用 `/hq --assist-show` 确认。写进文件的内容等同于：

```yaml
assist:
  use: [antigravity]
  max_tier: T2            # 可选 T0–T4，默认 T2；T3、T4 要明确授权（规则 10）
  profiles:
    antigravity:
      cli: antigravity
      models: {T0: gemini-4-hydrogen-low, T1: gemini-4-hydrogen-low, T2: gemini-4-hydrogen-medium}
```

- 不需要 `env_file`：agy 用本机已登录的 Google 账号。
- 作为辅助执行者不需要在 `worker_clis` 里列出（`worker_clis` 只管辅助之外的跨厂商 worker）。
- 云端会话：容器里通常没有 agy 和登录态，主会话把 antigravity 从本次名单去掉，任务留给主宿主。

### 7.4 待核实（W 通道）

- `--dangerously-skip-permissions` 的实际行为（未实跑）。
- 沙箱放行网络的写法（`--settings` / `settings.json` 的哪个键）。
- `--mode auto` 对哪些账号可用（实测账号报 “not available for this account” 并退回默认模式，后端不用它）。

### 7.5 能力缺口（作为辅助时）

作为辅助执行者时它不自己处理缺口：它在沙箱里缺联网、缺权限时会在回复里写明被拒的命令，worker 应在交付格式的 BLOCKERS 里写清，由主宿主按 `../blockers.md` 和主宿主文档第 6 节处理（需要联网的任务不要交给 antigravity 的 workspace-write worker）。
