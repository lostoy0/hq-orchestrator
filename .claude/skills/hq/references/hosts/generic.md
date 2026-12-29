# 宿主适配：通用（Cursor 及其他支持 SKILL.md 的工具）

## 1. 概述与适用范围

- 适用：还没有专门宿主文档的工具。v0.4.0 起 `install.sh` 能把技能装到 Cursor 等工具读取的目录（见 `adapters/hosts.tsv`，级别 `basic`），这些工具在 hq 里统一按本文件运行。**OpenCode（v0.4.1 起）有专门文档 `opencode.md`**；它没装 `hq-t*` 子代理（或 OpenCode 为 V1）时也可按本文件降级运行。
- 核实状态（2026-11-25）：技能目录来自各工具官方文档，**没有实机运行**。各工具的原生子代理（Cursor `.cursor/agents/`）**暂不使用**，等专门的宿主文档核实后再接（计划见 `docs/design-more-hosts.md`）。
- **识别特征**（任一即可；结果写进台账头部，`host` 记对应 id）：

| host | 特征 |
|---|---|
| `opencode` | 见 `opencode.md`；只在它无法使用时（V1 版本、没装 `hq-t*`）按本文件降级 |
| `cursor` | 系统提示表明是 Cursor Agent；有 `.cursor/` 或 `~/.cursor/` |
| `other` | 都不符合 |

## 2. 能力表

| 能力 | 怎么做 | 不支持时的降级 |
|---|---|---|
| spawn_worker | 有 shell 时用 W 通道。**优先用宿主自己的 CLI**（不需要 `worker_clis` 授权）：Cursor 宿主用 `cli-worker.sh start --cli cursor --model <m> ...`；能按任务指定模型，档位因此生效。cursor 的 `workspace-write` 实际是全权限（`--force`），每个项目首次使用前要用户同意并运行一次 `cli-worker.sh allow-unsandboxed --cli cursor`，否则 `start` 以退出码 2 拒绝（见 `../runtimes.md` W 节）。其他 CLI（codex、claude、opencode）属跨厂商，需 `worker_clis` 授权 | 降级模式：主会话按同样的计划**串行**亲自执行，channel 记 `main` |
| monitor | W：`cli-worker.sh wait [--id <id>] --timeout <分钟>` 阻塞到任一 worker 结束或超时（超时输出带各 worker 的 `idle_sec` 和资源读数；宿主的命令有时长上限时，`--timeout` 设得比它短）；`status --id <id>`（运行中带 `idle_sec`）/ `list` 看状态 | 降级模式下不需要 |
| message_worker | 不支持 | W 任务 `stop` 后带补充信息重新 `start` |
| stop_worker | W：`cli-worker.sh stop --id <id>`（worktree 和分支保留，确认不要了用 `clean --id <id>` 删） | — |
| worker_usage | W：`cli-worker.sh usage --id <id>`；主会话自身用量通常拿不到 | 填 null，不估算 |
| schedule_checkin | 不支持 | 等待期间运行 `cli-worker.sh wait --timeout <巡检间隔分钟>`：有 worker 结束就处理，超时就核对进度与资源后接着等；也可定期 `list` |
| remote_workers | 不支持 | — |
| local_machine | 不适用：这些工具在本地运行 | — |
| concurrency_limit | 只用 `resources.sh` 算出的本地槽位 | — |

## 3. 档位映射

- 用 W 通道跑宿主自己的 CLI 时，档位按 `--model` 生效（Cursor 命令行不支持思考深度，只能靠模型区分档位）；task 的 `channel` 记 `W`，`model` 记 `<cli>:<模型名>`。
- 降级模式下档位**不改变模型**：主会话用的就是当前模型，task 的 `tier` 照常按 `calibration.md` 打分记录（复盘用来对照难度和返工），`model` 记当前模型名（不知道就记 `unknown`），`flags` 写 `tier:not-applied`。
- W 通道的任务按目标 CLI 的映射选模型：`claude` 见 `hosts/claude-code.md` 第 3 节，`codex` 见 `hosts/codex.md` 第 3 节，其他模型的思考深度查 `tier_effort.py`；model 记成 `<cli>:<模型名>`。
- 成本系数（`calibration.md` 规则 9）：按实际计费方在 PLAYBOOK 写 `cost_weight`；没写时按 `high` 处理（拿不准时默认只上调思考深度一级，模糊度 ≥1 或风险 2 时上调一整档）。

**本节映射的核实状态**（与 `calibration.md`“各宿主映射”的核实状态表同步改；不做每批探测）：
- 核实日期：2026-11-25（各工具官方文档，没有实机运行）
- 待核实项：Cursor 命令行 `agent -p` 的 `--model` 参数（团队管理员可禁用 headless）

## 4. 安装与调用

- 一键安装：`./install.sh --host auto`（自动检测）或 `--host opencode,cursor`。默认的最小目录布局下，OpenCode 通常从 `~/.agents/skills` 读到，Cursor 从 `~/.claude/skills` 读到；`./install.sh --list` 可以先看计划。
- 也可用社区通用安装器：`npx skills add lostoy0/hq-orchestrator -a opencode -a cursor`（是否完整复制 `scripts/`、`references/` 待核实；缺了脚本时资源检测和 W 通道不可用）。
- 调用：在会话里说“用 hq 技能 + 目标”，或按该工具的技能触发方式。
- 脚本路径：按 `SKILL.md` 第 1 步“技能根”的顺序找：当前生效的技能根 → `~/.hq/skill-path`（安装脚本写入的 hq 目录）→ 那里的查找命令；脚本在 `<hq>/scripts/`。

## 5. 已知限制与待核实项

- **空历史派发**（审核用，见 `../review-protocol.md` 第 2 节）：看宿主自己的子代理说明，查不到就按“不能”处理、标“同上下文复核”；W 通道新进程总是空历史。

1. 只装了技能，档位不生效；大目标在降级模式下是串行的，用时会明显长于原生宿主。
2. OpenCode（v0.4.1）已升级为原生宿主（见 `opencode.md`）。Gemini CLI 从 v0.13.0 起不再支持。
3. 待核实：Cursor 子代理的文件格式、能否指定模型；`agent -p` 的 `--model` 参数（团队管理员可禁用 headless）。Cursor 官网 2026-12 起写明已改名 Grok Build；命令行是否跟着改名、能否指定思考深度没有查到，本文仍按 `cursor-agent` 写。
4. 待核实：Cursor 是否读取 `~/.agents/skills`（登记表暂未计入，Cursor 按 `~/.claude/skills` 覆盖）。

## 6. 能力缺口补救

协议见 `../blockers.md`。这些工具在用户电脑上运行，一般没有自助审批类工具：

| 抽象能力 | 通用 |
|---|---|
| request_env_change | 无：告诉用户被挡的主机、工具或命令，请用户在本工具的设置里放行，或换一个能联网的会话/环境 |
| request_credential | 无：请用户用环境变量或配置文件提供（不贴进聊天） |
| attach_local_machine | 不需要：已在本机 |
| handoff_local_session | 按 `../handoff-template.md` 生成，交给本机有浏览器能力的会话，或请用户换环境 |
| request_purchase | 只说明，不代买 |

**权限被拒时**：告诉用户被拒的操作原文和放行位置（本工具的权限或审批设置），或在本地另开会话执行。
