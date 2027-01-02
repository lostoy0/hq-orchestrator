# 宿主适配与辅助执行者：Antigravity（远程云端容器 / 本地 `agy` 与桌面端）

`SKILL.md` 只引用抽象能力（spawn_worker、monitor 等）。本文件写这些能力在 Antigravity 里的具体做法。通道通用规则见 `../runtimes.md`，跨容器联邦并行协议见 `../federated-sessions.md`。

## 1. 概述、双形态区分与探测方法

Antigravity 在 hq 里有两种角色，作宿主时又必须严格区分**远程云端容器**与**本地桌面端/CLI**两种形态：

- **宿主**（v0.19.0 起）：
  - **形态 A：Antigravity 远程云端容器（Remote Cloud / devbox）**——运行在受限 Linux 云端容器内（典型规格 `2 vCPU / 7.8 GiB RAM`，共享同一 Docker daemon），**无 B 通道**（不能把子会话派到独立 VM）、**无 `agy` CLI**（W 通道不可用）、`<subagent_workspace_modes>` 仅支持 `Workspace: "inherit"`（不支持 `branch`/`share`），单会话子 Agent 生命周期上限 **20**。突破单容器物理上限必须启用 **F 通道（联邦多会话，`../federated-sessions.md`）**，严禁靠单容器硬堆子 Agent。
  - **形态 B：Antigravity 本地桌面端 / CLI（Local `agy`）**——运行在用户本机（macOS / Linux / Windows），支持 `Workspace="branch"`/`"share"` 自动建 worktree、支持本机 W 通道（`--cli antigravity`）、无本机能力缺口，同样可叠加 F 通道。
- **辅助执行者**：别的宿主（Claude Code、Codex 等）按 `calibration.md` 规则 10 把需求明确的 T0–T2 任务（`max_tier` 为 T3/T4 时含到该档）交给本地 `agy`，经 W 通道（`scripts/cli-worker.sh --cli antigravity`）执行，产出由主宿主审核。第 7 节写这种用法。在 Antigravity 宿主上，`assist` 名单里的 `antigravity` 与主宿主相同，按规则 10 跳过（`assist_skip:antigravity:same_as_host`）。

### 1.1 双形态精确探测（第 1 步侦察必跑）

**识别为 Antigravity 宿主**：工具列表里有 `invoke_subagent`、`define_subagent`、`manage_subagents`（Antigravity 独有），或存在 `/opt/antigravity/bin`、`agy-plugin-proxy`、`~/.gemini/antigravity-cli/`、`~/.gemini/antigravity/`。台账头部 `host: antigravity`。

**区分形态 A（云端容器）vs 形态 B（本地）**：
```bash
uname -s
[ -d /opt/antigravity/bin ] || command -v agy-plugin-proxy >/dev/null 2>&1 && echo "CLOUD_ENV=1" || echo "CLOUD_ENV=0"
command -v agy >/dev/null 2>&1 && echo "HAS_AGY_CLI=1" || echo "HAS_AGY_CLI=0"
nproc; free -g 2>/dev/null || true
```

| 特征 | 形态 A：远程云端容器（devbox） | 形态 B：本地桌面端 / CLI |
|---|---|---|
| 系统与环境标志 | `Linux` 容器；存在 `/opt/antigravity/bin` 或 `agy-plugin-proxy` | 用户本机（macOS / Linux / Windows） |
| `agy` CLI（W 通道） | 无（`HAS_AGY_CLI=0`，W 不可用） | 有（或可设 `HQ_AGY_BIN`，W 可用） |
| `invoke_subagent` 的 `Workspace` | `<subagent_workspace_modes>` 仅支持 `"inherit"`（必须手动 `git worktree add`） | 支持 `"inherit"`、`"branch"`、`"share"` |
| 单会话子 Agent 上限与容器约束 | 典型 `2 vCPU / 7.8 GiB`、共享 Docker daemon、单会话上限 **20** | 本机资源（`resources.sh`）只提醒、不约束 |
| 本机能力缺口 | 有完整「本机专属线」（1Password、SSH、Stage 运维、真机/Xcode、浏览器登录） | 无（已在本机） |
| 扩展并行通道 | **A（单容器 4–6 路）+ F（跨容器联邦并行）** | **A + W（按需）+ F（可选）** |

### 1.2 为什么不与 Claude Code 混用 B 通道：能力矩阵与路由决策树

| 维度 | Claude Code 云端（A+B+C+W） | Antigravity 远程云端容器（A+F+本机交接） | Antigravity 本地桌面/CLI（A+W+F） |
|---|---|---|---|
| 独立容器/VM 子会话（B 通道） | 有（`create_session` 自动派生独立容器） | **无**（所有 `invoke_subagent` 挤在同一容器内） | 无（本地进程） |
| 子代理目录隔离 | A：`isolation="worktree"`；B：独立容器 | **手动 `git worktree add <repo 外路径>` + `Workspace="inherit"`** | `Workspace="branch"` / `"share"` 自动建 worktree |
| W 通道（`cli-worker.sh`） | 可用（容器内有对应 CLI 时） | **不可用**（无 `agy` CLI） | 可用（`agy --new-project` + 自动清理） |
| 直连用户电脑（C 通道） | 有（`_host` 挂载本机目录） | **无**（须走 `handoff_local_session` 本机专属线） | 不需要（已在本机） |
| 单容器稳定并发 / 生命周期上限 | B 默认 ≤4（可调高），A 不设上限、`resources.sh` 只提醒 | 纯代码/文档 **5–6 路**；重构建/Docker **4–5 路**；单会话上限 **20** | A `resources.sh` 只提醒；W 建议 ≤2（防 503） |
| 突破单容器物理上限的方式 | 派更多 B 云端容器 | **启用 F 通道（`/hq --fed` / `/hq --pack`）**：1 HQ + N 独立容器外部会话 | 叠加 W 通道或 F 通道 |
| 子代理模型选择规约 | 按 T0–T4 显式传 haiku/sonnet/opus + effort | **A 通道默认 `Model: "inherit"`**（仅用户显式要求时切档） | **A 通道默认 `Model: "inherit"`**；W 通道按 `agy models` 显式映射 |

**Antigravity 路由决策树（按序命中即停）**：
1. 任务需要 1Password / SSH / Stage 运维 / Xcode、iOS、Android、Windows、HarmonyOS 真机 / 本机交互浏览器登录，且当前是**形态 A（云端容器）** → 划入**本机专属线**，生成 `handoff_local_session` 交接提示词，不派给云端容器；
2. 当前为**形态 A** 或已开启联邦模式（`/hq --fed` / `federated.enabled: true`），且无依赖可并行工作量超过单容器并发甜点（> 5 路）或接近 20 子 Agent 生命周期上限 → HQ 自己跑 1 批（4–6 路 A 通道），其余无交集批次用 **F 通道（`/hq --pack`）**成对下发给用户开启的独立容器外部会话；
3. 当前为**形态 B（本地）** 且用户明确要求精确思考深度或使用特定付费模型族（如 `gemini-4-neon-xhigh`、`claude-opus-5-5-high`），且任务无需联网 → 走 **W 通道**（`--cli antigravity`）；
4. 其余常规任务 → 走 **A 通道**（云端手动 `git worktree add` + `Workspace="inherit"`；本地 `Workspace="branch"`，默认 `Model="inherit"`）。

### 1.3 核实状态

- **形态 B（本地）已实机核实（2026-12-09，agy 1.5.27 + Antigravity 桌面端，macOS，付费账号；W 通道思考深度 2026-12-12 在 agy 1.5.30 上复核，见 7.2）**：技能发现（`~/.gemini/skills`、`~/.gemini/config/skills`、`~/.agents/skills`、`.agents/skills`）；斜杠调用（`/hq` 及带 `disable-model-invocation: true` 的 `/hq-plan`）；`define_subagent`（同名重复定义报错 `already exists`）+ `invoke_subagent`（`inherit`/`flash_lite`/`flash`/`pro`、`Workspace="inherit"/"branch"/"share"`）；`send_message`；`manage_subagents list/kill`（`kill` 删除 worktree 和 `subagent-*` 分支，保留 `hq/<id>` 与 `transcript.jsonl`）；`schedule`/`manage_task`；子代理 `transcript.jsonl` 底层模型名与逐轮 token 读取；W 通道（含 `--new-project`、`be_cleanup`、`--dangerously-skip-permissions`、`--mode auto`、付费多模型族）。
- **形态 A（远程云端 devbox）已实机核实（2026-12，Linux `2 vCPU / 7.8 GiB` 容器实践）**：仅支持 `Workspace: "inherit"`（需手动 `git worktree add`）、无 `agy` CLI、单会话子 Agent 生命周期上限 20、纯代码 5–6 路 / 重构建与 Docker 4–5 路甜点、`flock` 串行 Docker 集成测试与禁 `docker volume prune`、联邦多会话（F 通道）零冲突线性加速；账号级 Customizations 挂载到 `~/.gemini/skills`（默认不含 `.hq-install.json`），仅写容器本地 `~/.gemini/skills/` 不会跨会话持久化，须经工作区/主目录内干净暂存目录调用 `update_skill(name, skill_dir)` 逐个同步全部 9 个技能——**同步前须核验 `<暂存>/hq/VERSION` 与 `<暂存>/hq/CHANGELOG.md` 均已就位**（`update_skill` 会裁剪 `SKILL.md` 首尾空白且不保留点文件 `.hq-install.json`，但会保留顶层非点文件 `VERSION`、`CHANGELOG.md`、`calibration.md` 与脚本可执行权限；同步后 `lookup_skill("hq")` 立即生效，`metrics.py` 自动回退读取 `<hq>/VERSION` 写入 `plugin_version_at_start`，`/hq-retro` 可正常执行 `--check-changelog <hq>/CHANGELOG.md`）。

---

## 2. 能力表

| 能力 | 怎么做 | 不支持时的降级 |
|---|---|---|
| spawn_worker | **A（原生子代理）**：本会话首次派发前用 `define_subagent` 定义 `hq-worker`（`EnableWriteTools=true`）与 `hq-reader`（`EnableWriteTools=false`），两者都不开 `EnableSubagentTools`；同名重复定义会报 `already exists`，恢复会话时容忍并直接复用。`invoke_subagent(TypeName, Role="<2–5 词岗位名>", Model=<见第 3 节，默认 "inherit">, Workspace=<见下>, Prompt=<完整任务说明>)`。<br>• **形态 A（远程云端）**：`<subagent_workspace_modes>` 仅支持 `Workspace="inherit"`。改代码任务必须先由主会话执行 `git worktree add /tmp/hq-wt-<id> -b hq/<id>`（放仓库外避免污染主工作区），并在 Prompt 中写明该绝对路径与“禁止触碰主工作区”，再以 `Workspace="inherit"` 派发；交付合并后主会话 `git worktree remove /tmp/hq-wt-<id>`。<br>• **形态 B（本地）**：改代码用 `Workspace="branch"`（桌面端在 `~/.gemini/antigravity/worktrees/<主会话id>/`、CLI 在 `~/.gemini/antigravity-cli/worktrees/<主会话id>/` 建标准 git worktree，`Workspace="share"` 同样建共享 `.git` 的 worktree）；只读任务用 `inherit`。<br>**W（仅形态 B 本地）**：`cli-worker.sh start --cli antigravity --model <m> ...`，宿主自有 CLI，无需 `worker_clis` 授权。<br>**F（跨容器联邦，形态 A 首选扩展）**：见 `../federated-sessions.md`，用 `/hq --pack [N]` 输出成对启动包。 | 无 `invoke_subagent` 时本地用 W、云端用降级模式（`channel: main`） |
| monitor | A：子代理完成或卡住时自动给主会话发消息，**不要轮询**；总览用 `manage_subagents(Action="list")` 看 `conversationId`、`transcript` 路径与状态。W：`cli-worker.sh wait [--id <id>] --timeout <分钟>` 阻塞到任一 worker 结束或超时（超时输出带各 worker 的 `idle_sec` 和资源读数；宿主的命令有时长上限时，`--timeout` 设得比它短）；`status --id <id>` / `list` 看状态。F：等用户粘贴 `【HQ 同步汇报卡片】` 并 `git fetch` 审计。 | 等完成消息 |
| message_worker | A：`send_message(Recipient=<conversationId>, Message=...)`，用于回答 CHECKPOINT、纠偏与续做。W / F：无直接进程内回信通道（W 停后重派；F 由用户在外部会话交互或贴卡）。 | 重新派发 |
| stop_worker | A：`manage_subagents(Action="kill", ConversationIds=[...])`。形态 B 中 **kill 会同时删掉 branch/share 工作区和自动生成的 `subagent-*` 分支**（保留已挂出的 `hq/<id>` 和 `transcript.jsonl`），务必先 `git branch -f hq/<id> <子代理分支>` 再 kill；形态 A 中 kill 后由主会话手动 `git worktree remove`。W：`cli-worker.sh stop --id <id>`（worktree 和分支保留，确认不要了用 `clean --id <id>` 删）。F：用户粘贴 `【HQ 释放锁报备】` 或 `/hq --unlock <id>`。 | 等自然结束不合入 |
| worker_usage | A（按形态区分）：`flags` 记 `billing:gemini`（默认未切档另记 `model:inherit`）。<br>• **形态 B（本地）**：从 `invoke_subagent` 返回的 `logAbsoluteUri`（或 `manage_subagents(Action="list")` 返回的 `transcript`）读 `transcript.jsonl`（`kill` 后仍保留），累加 `type == "PLANNER_RESPONSE"` 行的 `input_tokens + output_tokens`（`input_tokens` 已不含 `cache_read_tokens`）；`cost_usd` 填 `null`；拿不到再填 `null`。<br>• **形态 A（远程云端 devbox）**：容器内 `brain/<subagentId>/.system_generated/` 不落盘子代理 `logs/transcript.jsonl`，无法读取子代理 token，`tokens` 与 `cost_usd` 均填 `null`（不要估算）。<br>W（仅形态 B 本地）：`cli-worker.sh usage --id <id>`。剩余配额本地可用 `agy usage` 看。 | 填 null |
| schedule_checkin | `schedule(DurationSeconds=N, Prompt="HQ 巡检：读取 .hq/LEDGER.md，检查 RUNNING 任务", TimerCondition="any")`：有消息到达提前取消；不要用 shell 的 sleep 计时。取消用 `manage_task`。 | A 有完成消息，一般不需要 |
| remote_workers | **不用 B 通道**（Antigravity 会话里没有独立容器派生工具）。从用户本机启动云端会话用 `agy --remote-agent`，由 `dispatch.py` 接入，见本文“从本机派到 Antigravity 云端”。需要突破单容器上限时一律走 **F 通道（联邦外部会话，`../federated-sessions.md`）**。 | 只用单容器 A（或本地 W） |
| concurrency_limit | **形态 A（远程云端容器，按 `resources.sh` cgroup 读数 / `nproc` 与 `free -g` 自适应；典型 `2 vCPU / 7.8 GiB`）**：<br>• 纯代码 / 文档 / 静态检查 / 轻构建：**5–6 路**稳定并行；<br>• 含 Next.js / Playwright / PG+Redis+ClickHouse 容器的重型任务：**4–5 路**最稳；<br>• **三条保护铁律**：① Docker 集成测试必须经 `flock`（如 `flock /tmp/hq-docker-it.lock <命令>`）串行容器防 OOM；② **严禁 `docker volume prune`**（同容器共享 Docker daemon，会误删其他并行任务数据卷）；③ 单会话子 Agent 生命周期上限 **20**，必须为**独立只读安全/质量审查员**预留槽位，接近上限前执行 `/hq --handoff` 换新 HQ 接班。<br>**形态 B（本地）**：`resources.sh` 只提醒；W 通道并发 ≤2（服务端忙报 503 时降并发并计 `throttle_events`）。 | 降并发排队，不降档 |

**不用 `swarm` 工具**：它是预览功能，按工具说明只在用户输入 `/swarm` 或已有 swarm 时才能用，所有成员共享公开留言板且配额消耗大；hq 的编排用 `invoke_subagent` + 联邦 F 通道即可。用户自己开了 swarm 时，hq 不接管它。

---

## 3. 模型选择规约与档位映射

### 3.1 A 通道最高优先级规约（工具原生约束）

> **重要**：Antigravity 的 `invoke_subagent` 工具规约明确要求——**`Model` 参数默认必须使用 `"inherit"`，不得擅自切换模型档位**。
> - **默认行为**：无论 T0–T4，只要用户未明确要求切换模型/档位，A 通道一律传 `Model="inherit"`（沿用主会话模型），并在 task 记录的 `flags` 写入 `model:inherit`（便于复盘区分，不与显式分档数据混淆）。
> - **显式切换条件**：**仅当用户明确要求按档位切换模型（或点名使用 `flash_lite` / `flash` / `pro`）时**，才按下方 A 通道列显式传入枚举值。

### 3.2 显式映射表（用户明确要求分档或走本地 W 通道时）

A 通道实测（2026-12-09，桌面端 `transcript.jsonl`）各枚举值对应的底层模型为：`flash_lite` → `gemini-3.5-flash-lite`、`flash` → `gemini-4-hydrogen-tiered-high`、`pro` → `gemini-4-hydrogen-tiered-xhigh`（不能逐任务指定思考深度）。Gemini Helium 2026-12-18 上线后这几个枚举是否改指 Helium 未复核。

| 档位 | A：`invoke_subagent` 的 `Model`（**默认 `"inherit"`；仅用户显式要求分档时用下值**） | 本地形态需要精确深度或换模型族时走 W（`--cli antigravity --model`） |
|---|---|---|
| T0 | `flash_lite` | `gemini-helium-low`（代码任务 `gemini-helium-medium`） |
| T1 | `flash` | `gemini-helium-high` |
| T2 | `flash` | `gemini-helium-xhigh` |
| T3 | `pro` | 付费账号 `gemini-4-neon-xhigh`；没有 neon 时 `gemini-helium-xhigh`（弱于 T3，标 ⚠） |
| T4 | `pro` | 付费账号 `gemini-4-neon-xhigh`；没有 neon 时 `gemini-helium-xhigh`（都与 T3 相同，升档无效） |

**W 列依据**（Artificial Analysis Intelligence Index v5.1，2026-12-19 数据，经第三方文章转引；综合评测，只用来比相对高低）：

| 模型 / 深度 | 得分 | 每任务输出 token | 每任务花费 |
|---|---|---|---|
| helium / low | 25.1 | 13.9k | $0.21 |
| helium / medium | 39.9 | 44.3k | $0.91 |
| helium / high | 49.8 | 97.0k | $2.28 |
| helium / xhigh | 54.8 | 165.8k | $3.80 |
| hydrogen / low、medium、high、xhigh | 22.0、36.0、46.8、49.9 | 16.0k、44.6k、96.3k、168.8k | $0.41、$0.90、$2.17、$3.61 |
| carbon / high | 55.1 | 133.7k | $8.80 |
| neon / xhigh | 59.1 | 157.9k | $7.52 |

- **用 helium 换掉 hydrogen**：单价相同，同一深度得分都更高；helium/high 就达到 hydrogen/xhigh 的得分，输出 token 少约 43%。
- **代码任务的依据**（Artificial Analysis Coding Agent Index v2.1，Antigravity CLI 里实测，2026-12-22 用户整理的报告）：helium low 14 分 / $0.22、medium 34 / $0.63、high 47 / $1.27、xhigh 50 / $1.72；neon high 55 / $4.10、xhigh 59 / $9.96（花费 2026-12-28 重查）。
- **按 API 计价，helium 不比 Claude 省钱**：同样 47–50 分，sonnet 5.6 low / medium 只要 $0.51 / $0.66。把 Antigravity 当辅助只在想用掉 Google 账号额度、或主宿主额度紧张时开，不要为了省钱开。
- **不用 `claude-sonnet-5-5-medium` 做 T2**：代码分只有 29。
- **思考深度比抽象档位表高**：helium/low 得分明显掉档，且幻觉率约 30%（xhigh 约 18%），只给 T0；综合分 helium/high 才和 sonnet/medium（49.1 分）持平，代码分要 xhigh 才到 50 分，所以 T1、T2 用 high、xhigh。
- **carbon 不再推荐**：综合分和 helium/xhigh 相当，花费是 2 倍多；代码分 high 55，每任务 $9.75，neon/high 同为 55 分只要 $4.10。
- **hydrogen 仍可用**（基础账号只有它时）：代码分 high 50 / $2.24、xhigh 52 / $4.45，T1、T2 用 high。argon 已于 2026-12-15 下线，请求自动转到 carbon、按 carbon 计价，不要再选。
- **Claude 5.5 的综合分**：opus low、medium、high、xhigh 为 32、45、48、54，sonnet 为 23、28、38、46；代码分 opus/medium 47、sonnet/medium 29。
- **helium 的短板**：xhigh 的幻觉率约 18%，高于 hydrogen 的 8%；Vals 的 Terminal-Bench 4.1 上 helium/high 为 47.0%，低于 hydrogen 的 53.5%。审核时重点核对它声称的事实和命令输出；终端操作很重的任务失败时可换 `gemini-4-hydrogen-xhigh` 试一次。
- agy 1.6.1 里的 Claude 只有 5.5，没有 5.6；要用 Opus 5.6 走 Claude Code。

- 显式分档模式下 A 通道 T3 与 T4 都是 `pro`（升档无效）：形态 B（本地）需要更强且无需联网时可改走 W 通道的 `gemini-4-neon-xhigh`（付费账号）或 `gemini-helium-xhigh`；形态 A（云端无 W）按 `calibration.md` 规则 5 的“升档无效”处理，由主会话接手或拆小。
- 本地 W 列的模型名以本机 `agy models` 为准（基础账号可能只列 `gemini-4-hydrogen-*` 四档，付费账号可列出 20 个左右模型，涵盖 `gemini-helium-*`、`gemini-4-neon-*`、`gemini-4-carbon-*`、`gemini-4-hydrogen-*`、`gemini-pro-orchestrator`（Carbon）/`-neon`/`-argon`、`claude-sonnet-5-5-*`、`claude-opus-5-5-*`）。各模型族的思考深度见 7.2 的表。
- `gemini-pro-orchestrator*` 不支持 `--effort`（给了就拒绝启动）；若本机启用了含 Perl 负向前瞻正则（如 `(?!`）的第三方 MCP 工具（实测如某些 Cloudflare MCP 工具），`gemini-4-neon-*` 构筑工具箱时可能报 Go 正则校验失败（退出码 3），此时改用 `helium`/`carbon`/`claude-*`。Helium 的模型 ID 是 `gemini-helium-*`，**不带 `4`**；`agy models` 没列出它时（旧版 agy 或账号未开放）先升级 agy，仍没有就用同名深度的 `gemini-4-hydrogen-*`。
- `max` 只在用户明确要求时使用（`SKILL.md` 铁律第 7 条）。

**本节映射的核实状态**（与 `calibration.md`“各宿主映射”的核实状态表同步改；不做每批探测）：
- 核实日期：2026-12-09（A 通道枚举值对应的底层模型，桌面端 `transcript.jsonl` 实测）；2026-12-12（W 列各模型族的思考深度，agy 1.5.30）；2026-12-21（`gemini-helium` 的思考深度，agy 1.6.1）
- 待核实项：基础账号在 `agy models` 里能列出哪些模型（W 列以本机为准）；A 通道 `flash` / `pro` 在 Helium 上线后是否换了底层模型；Helium 各档还没用本插件的任务实跑

---

## 4. 安装与调用

- **安装与升级**：
  - `./install.sh --host antigravity`：**本机形态 B** 默认统一装到 `~/.agents/skills`（与 Codex / OpenCode / dsh 共享唯一用户级目录，不额外新建 `~/.gemini/skills`）；**云端形态 A**（检测到 `/opt/antigravity/bin`、`agy-plugin-proxy` 或已存在 `~/.gemini/skills`）默认装到 `~/.gemini/skills`；`--scope project` 统一装到 `<项目>/.agents/skills`。
  - `./install.sh --host auto` 同时探测形态 B（`agy`、`~/.gemini/antigravity-cli`、`~/.gemini/antigravity`、`~/.gemini/config/skills`）与形态 A（`/opt/antigravity/bin`、`agy-plugin-proxy`、`~/.gemini/skills`）。
  - 对 Antigravity Customizations / `update_skill` 同步过来、缺少 `.hq-install.json` 的 `~/.gemini/skills/hq*` 或 `~/.gemini/config/skills/hq*` 既有副本，`--list` 与 `--update` 会明确识别并展示差异、默认不覆盖（退出码 3），确认后加 `--force` 备份至 `~/.hq-orchestrator/backup/` 并安全接管；云端容器（形态 A）持久化更新账号级技能须按 `../update.md` 第 4b 步经 `update_skill` 同步，且**同步前必须核验 `<暂存>/hq/VERSION` 与 `<暂存>/hq/CHANGELOG.md` 均已就位**（`update_skill` 会保留顶层非点文件，供 `metrics.py` 自动写入 `plugin_version_at_start` 并执行 `--check-changelog`）。本机形态 B 建议用户级只留 `~/.agents/skills` 一份（优先级：工作区 `.agents/skills` > 全局 `~/.gemini/config/skills` > `~/.agents/skills`，不读项目 `.claude/skills`）；形态 A 下 `lookup_skill` 优先加载账号级 `~/.gemini/skills`（盖过项目 `.agents/skills` / `.claude/skills`），多目录并存时 `install.sh --list` 会按形态提示优先级。
- **调用**：在云端、桌面端或 `agy` 会话里输入 `/hq <目标>`、`/hq --stay`、`/hq --stay --fed`（联邦常驻）、`/hq --pack [N]`、`/hq --lock`、`/hq --sync`、`/hq --unlock <id>`、`/hq --handoff`、`/hq --report`（即时出汇报/同步卡片）、`/hq --stop`（如 `/hq --stop --push`，安全刹车收口并推送）、`/hq-retro`、`/hq-plan` 等；也可以直接说中文短句（“进入联邦司令部模式”“打包 3 组启动包”“生成接班提示词”“出同步卡片”“安全停下”“收口并推送”）或粘贴三张协议卡片。非交互运行（仅本地）：`agy -p "/hq <目标>"`。
- **找脚本**：按 `SKILL.md` 第 1 步“技能根”的顺序：当前生效的技能根 → `~/.hq/skill-path` → 那里的查找命令（已含 `~/.gemini/config/skills`）；脚本在 `<hq>/scripts/`。
- **worktree 与归并**：
  - **形态 A（远程云端）**：主会话用 `git worktree add /tmp/hq-wt-<id> -b hq/<id>` 在仓库外创建工作树；子代理交付后直接在主仓库按 `hq/<id>` 审核归并，完成后 `git worktree remove /tmp/hq-wt-<id>` 并删临时分支。
  - **形态 B（本地）**：A 的 `branch`/`share` 工作区在仓库外（桌面端 `~/.gemini/antigravity/worktrees/`，CLI `~/.gemini/antigravity-cli/worktrees/`），无需 git 忽略；交付后先 `git branch -f hq/<id> <子代理分支>` 再审核归并，合入后 `manage_subagents kill` 会自动删除工作区目录和 `subagent-*` 分支（保留 `hq/<id>` 和 `transcript.jsonl`）；W 的 `.hq/worktrees/` 按 `SKILL.md` 第 6 步确认已忽略。
- **首次运行**：先跑第 1.1 节形态探测确定是云端容器还是本地；确认 `define_subagent` / `invoke_subagent` 可用；按需在 `.hq/PLAYBOOK.md` 开启 `federated.enabled: true` 并登记 `convergent_files`。

---

## 5. 已知限制与待核实项

- **空历史派发**（审核用，见 `../review-protocol.md` 第 2 节）：`invoke_subagent` 是否继承主会话历史待核实；本地有 `agy` 时 W 通道新进程总是空历史。

1. **单容器物理上限与 20 生命周期上限（形态 A 云端）**：不能派生独立云端 VM，单会话最多创建 20 个子 Agent；大批量并行必须走 F 通道，且接近 20 上限前用 `/hq --handoff` 换新 HQ 接班。
2. **A 通道模型规约**：默认必须 `Model="inherit"`，不可私自改档；即使在用户显式要求分档时，A 通道也不能逐任务指定思考深度（T3/T4 均为 `pro`）。
3. **A 通道用量与费用限制**：**形态 B（本地）**可从 `transcript.jsonl` 准确读取子代理 token（`input_tokens + output_tokens`，不含 `cache_read_tokens`），但无费用字段（`cost_usd` 填 `null`）；**形态 A（远程云端 devbox）**容器内不落盘子代理 `logs/transcript.jsonl`，实测无法读取子代理 token，`tokens` 与 `cost_usd` 均填 `null`。`metrics.py --export-anon` 已保留 `flash_lite`/`flash`/`pro`、`model:inherit` 及 `channel: "F"`。
4. **同名 `define_subagent`**：重复调用会报错 `agent "<name>" already exists`（已实测）；跨会话是否保留待核实，恢复会话遇到 `already exists` 时直接复用即可。
5. **待核实**：本地 `Workspace="branch"` 是否会带走主会话未提交改动（派发前先提交基线）；交互会话权限预设对子代理命令审批的细粒度影响；W 通道沙箱放行网络的 `--settings` 键名。

---

## 6. 能力缺口补救

协议见 `../blockers.md`。按形态区分：

| 抽象能力 | 形态 A：Antigravity 远程云端容器（devbox） | 形态 B：Antigravity 本地桌面端 / CLI |
|---|---|---|
| request_env_change | 无自助审批工具；容器受限或无法拉取外部服务时告知用户或在容器外解决，否则走 `handoff_local_session` | 无自助审批工具；默认不在沙箱里，若开了 `--sandbox` / `enableTerminalSandbox`（不联网、不能写 `.git`），请用户关掉沙箱或换非沙箱会话 |
| request_credential | 无安全表单；绝不让用户在聊天里贴密钥，需要本机 1Password / SSH / 私钥的任务划入**本机专属线** | 无表单；请用户在终端环境变量或本机密钥管理器里配置，不贴进聊天 |
| attach_local_machine | **不支持**（无类似 Claude Code `_host` 能力）：凡依赖本机环境的任务自动划入**本机专属线**，走 `handoff_local_session` | 不需要：已在本机 |
| handoff_local_session | **核心补救路径**：按 `../handoff-template.md` 第 1 节生成本地交接提示词，记入台账 `needs_local`。**典型本机专属线清单**：1Password、SSH 跳板与 Stage/Prod 运维、Xcode / iOS / Android / Windows / HarmonyOS 真机与签名构建、需要本机交互登录态的浏览器操作 | 按 `../handoff-template.md` 第 1 节交给本机其他有浏览器/设备的会话 |
| request_purchase | 只说明，不代买 | 只说明，不代买；配额不够用 `agy usage` 查看 |

**权限被拒时**：把被拒的命令原文告诉用户，请用户在会话里批准或调整权限预设；不建议 `--dangerously-skip-permissions`，除非用户明确授权。

---

## 7. 作为辅助执行者（W 通道，仅本地有 `agy` CLI 时可用）

### 7.1 能力（作为 W worker）

| 项 | 说明 |
|---|---|
| 命令 | `agy --output-format stream-json --new-project --model <模型> [--sandbox \| --mode plan \| --dangerously-skip-permissions] [--effort <深度>] -p "<简报>"`。`-p` 不读 stdin，简报作为 `-p` 的值传入；**必须带 `--new-project`**，否则 agy 会加载 `~/.gemini/config/projects/default-cli-project.json` 里的历史仓库并忽略当前 worktree。worker 退出或 `stop` 后，后端 `be_cleanup` 自动删除本次新建的临时项目 JSON |
| read-only | `--mode plan`：只在 `~/.gemini/antigravity-cli/brain/` 下写计划，工作区不变，命令被自动拒绝，退出码 0；结论在 `out.jsonl` 最后一行 `result.response` 里 |
| workspace-write（默认） | `--sandbox`：能写工作区文件；命令在沙箱里跑，**不能写 `.git`**（`index.lock: Operation not permitted`）、**不联网**（`curl` 退出码 6/7）；需要提权的命令在无界面模式下被自动拒绝。worker 提交不了，由 cli-worker 在 CLI 退出码为 0 时在沙箱外代提交到 `hq/<id>` |
| danger-full-access | `--dangerously-skip-permissions`，必须同时给 `--allow-dangerous`（已实机核实：可无提示写文件并自行执行 `git commit`） |
| 隔离 | 独立 git worktree（分支 `hq/<id>`）+ `--new-project` 项目隔离；和其他 W worker 一样占本地资源，派发前跑 `resources.sh`（只提醒） |
| 回报 | 没有回信通道，结果写在交付格式里，主会话用 `cli-worker.sh status/usage` 读取 |
| 用量 | `result.usage`：`input_tokens` 不含 `cache_read_tokens`，`output_tokens` 已含 `thinking_tokens`，tokens = input + output；不给费用（`cost_usd` 为 null），按 Google 账号配额计，可用 `agy usage` 看剩余额度。被中断（`status: "ERROR"` 且用量为 0）时忽略 0 值，退回已完成步骤的 `step_update.usage` 或 `null` |
| 记录 | `--label antigravity`；task 记录 `assist: antigravity`，model 写 `antigravity:<模型名>` |
| 失败 | 服务端容量不足时报 `UNAVAILABLE (code 503)`、退出码 3（实测多个 worker 同时跑更容易遇到）；按“辅助不可用”处理，`flags` 记 `assist_unavailable:rate_limited`。并发不要超过 2 |

### 7.2 档位映射（W 通道：辅助执行者，或本地宿主需要精确思考深度时）

模型名以本机 `agy models` 的输出为准（随账号和版本变化），写进 PLAYBOOK `assist.profiles.antigravity.models`。基础账号可能只列 `gemini-4-hydrogen-{low,medium,high,xhigh}`；付费账号可列出多个模型族（如 `gemini-helium-*`、`gemini-4-hydrogen-*`、`gemini-4-carbon-*`、`gemini-4-neon-*`、`gemini-pro-orchestrator*`、`claude-sonnet-5-5-*`、`claude-opus-5-5-*`），可按需要组合到各档。以下为默认示例，依据见 3.2 节：

| 档位 | 模型（默认示例 / 付费可选） | 思考深度 |
|---|---|---|
| T0 | `gemini-helium-low` | 已含在模型名里 |
| T1 | `gemini-helium-high` | 同上 |
| T2 | `gemini-helium-xhigh` | 同上 |
| T3（需授权） | `gemini-4-neon-xhigh`（没有 neon 时 `gemini-helium-xhigh`，标 ⚠） | 同上 |
| T4（需授权） | `gemini-4-neon-xhigh`（没有 neon 时 `gemini-helium-xhigh`） | 同上 |

- **各模型族的思考深度**（已实机核实，`agy models` 加逐个 `--effort` 实测：helium 为 agy 1.6.1，2026-12-21；其余为 agy 1.5.30，2026-12-12）：

  | 模型族 | 思考深度 |
  |---|---|
  | `gemini-helium`、`gemini-4-hydrogen`、`gemini-4-neon` | low / medium / high / xhigh |
  | `gemini-4-carbon`、`claude-opus-5-5`、`claude-sonnet-5-5` | low / medium / high（**没有 xhigh**） |
  | `gemini-pro-orchestrator`、`-neon`、`-argon` | 不能设置 |

  所有模型族都**没有 `none` 和 `max`**；`agy --help` 列的 `none|low|medium|high|xhigh|max` 是所有模型的总集合，不代表每个模型都支持。
- 思考深度有两种写法，二选一：模型名带后缀（如上表，`effort` 不填），或模型名不带后缀（如 `gemini-helium`）、在 `effort` 里填该模型族有的档位。后端的处理：
  - 带后缀时不传 `--effort`（同名档位 agy 接受，不同的报 `conflicts with --effort`），和后缀不同时拒绝启动；
  - `gemini-pro-orchestrator*` 给了 `--effort` 就拒绝启动；
  - 上表里的已知模型族，只接受它有的档位，想要的没有就拒绝启动并列出可用的，不就近换档；
  - 不认识的模型族原样传，由 agy 校验。
- 列表里只有一个模型族时，T3、T4 和 T2 的差别只有思考深度；按 `calibration.md` 规则 5，升档无效时不在这里重试，由主宿主接手。

### 7.3 配置（在别的宿主上把 Antigravity 当辅助）

1. 安装并登录 Antigravity CLI，确认 `agy` 在 PATH 上（不在时可设 `HQ_AGY_BIN=<agy 的绝对路径>`），`agy models` 能列出模型。
2. 在主宿主会话里一条命令配好（`--save` 对所有项目生效，换成 `--save-project` 只对当前项目生效）：

```
/hq --assist antigravity --assist-models T0=gemini-helium-medium,T1=gemini-helium-high,T2=gemini-helium-xhigh --save
/hq --assist codex,antigravity --save        # 想让 codex 优先、antigravity 兜底时再执行这一条
```

终端里等价的命令是 `python3 <hq 技能目录>/scripts/assist-config.py set --scope user --use antigravity --profile antigravity --cli antigravity --models T0=gemini-helium-medium,T1=gemini-helium-high,T2=gemini-helium-xhigh`。保存后用 `/hq --assist-show` 确认。写进文件的内容等同于：

```yaml
assist:
  use: [antigravity]
  max_tier: T2            # 可选 T0–T4，默认 T2；T3、T4 要明确授权（规则 10）
  profiles:
    antigravity:
      cli: antigravity
      models: {T0: gemini-helium-medium, T1: gemini-helium-high, T2: gemini-helium-xhigh}
```

- 不需要 `env_file`：agy 用本机已登录的 Google 账号。
- 作为辅助执行者不需要在 `worker_clis` 里列出（`worker_clis` 只管辅助之外的跨厂商 worker）。
- 云端会话：容器里通常没有 `agy` 和登录态，主会话把 `antigravity` 从本次名单去掉，任务留给主宿主或 F 通道。

### 7.4 待核实（W 通道）

- 沙箱放行网络的写法（`--settings` / `settings.json` 的哪个键）。
- `--mode auto` 对哪些账号类型开放（2026-12-09 实测付费账号仍报 “not available for this account” 并退回默认模式，后端不用它）。

### 7.5 能力缺口（作为辅助时）

作为辅助执行者时它不自己处理缺口：它在沙箱里缺联网、缺权限时会在回复里写明被拒的命令，worker 应在交付格式的 BLOCKERS 里写清，由主宿主按 `../blockers.md` 和主宿主文档第 6 节处理（需要联网的任务不要交给 antigravity 的 workspace-write worker）。

## 从本机派到 Antigravity 云端（`dispatch.py`，`../dispatch.md`）

派发器在伪终端里运行 `agy --remote-agent --project <owner/repo> --model <模型> --mode accept-edits --effort <深度> --log-file <日志>`，不带提示词；从日志确认云端项目就是这个仓库以后，才在同一个终端里输入启动提示词。然后等协同分支上出现开工标记，默认继续连到任务交付，再对本地进程发 SIGKILL 断开（`--detach`：开工就断开）。

- 准备：`agy` 已登录；在仓库目录手工运行过一次 `agy` 并信任该目录；仓库在 Antigravity 云端有对应项目。推荐在新仓库直接跑一条命令 `python3 <scripts>/dispatch.py --setup --watch --only antigravity`（先做预检用 `--preflight`）：会在真实终端引导仓库授权、前台拉起官方 `agy` 由你本人完成信任确认并复检，然后原地启动 `--watch`。派发器绝不替你点信任框，也不改 `trustedWorkspaces`。
- **父目录信任实机核实（agy 1.6.7，macOS，2027-01-01）**：本地模式与 `--remote-agent` 模式**均不继承父目录信任**——`trustedWorkspaces` 只登记父目录时，子目录仍弹 `Do you trust the contents of this project?`，仅精确匹配仓库目录才放行。`cloud-backends/antigravity.py` 的 `trusted()` 已改为精确匹配（保留 worktree 回退到主仓库目录），因此每个新仓库目录都需各自信任一次，不要靠信任公共代码根目录省步骤。
- **交互初始化实测（agy 1.6.7 + claude 2.1.355，macOS，2027-01-01）**：在未授权、未信任的新仓库真实终端运行 `dispatch.py --setup --watch --only antigravity,claude`，一次完成授权（含本机执行）、分别前台拉起 `agy` 与 `claude` 完成原生目录信任并复检通过，随后原地进入 `--watch` 常驻循环并 `Ctrl-C` 正常退出。
- 用户实测（agy 1.6.3，macOS，2026-12-23）：三个会话并行成功，各在独立虚拟机，容器里已有仓库；从发起到开始执行约 2 分钟；SIGKILL 本地进程后云端跑完，Ctrl-C 会中断云端；`--remote-agent` 不能配 `-p`；日志里的会话 ID 接不回会话，接回用 `/resume` 或 `--continue`。
- 端到端实测（agy 1.6.4，macOS，2026-12-23，5 个小任务）：neon·low、carbon·high、carbon·low、helium·medium 都把代码真实推到 `hq/<会话ID>`、把结果写进协同分支；从发起到开工约 1.5–2 分钟；运行中追加的一批等到有空位才派出；中止也能正常登记。
- 同一次实测里，4 个在开工前后就断开本机的任务有 2 个停在“编辑文件”约 20 分钟，用 `/resume` 打开那个会话就立刻接着跑完。多半是停在改文件的授权框（见下），没有直接证实（另做 2 个断开试验没有复现），所以派发器默认连到交付；这样改之后只实测过 1 个不改文件的任务。
- 执行端登记的模型和思考深度可能是 `unknown`，以派发记录为准。
- 云端权限预设读到的是 TURBO，命令没有逐条确认；但改文件由另一个开关 Agent Mode 管，默认每次都要批准。平时由连着的本地 `agy` 代批，网络断一下就会停在“Allow write access to this path?”，每个会话都要手点。所以派发器启动时带 `--mode accept-edits`，只对这次启动的会话生效，不改用户的全局设置，也不用 `--dangerously-skip-permissions`。
- 上一条的实测（agy 1.6.4，macOS，2026-12-27，每种情况各 1 次）：不带参数，3 次改文件都发了授权请求；带参数 0 次，写仓库外的文件也一样；改文件前就断开本机，任务照常跑完。没测过：`.env`、`.git` 这类路径，事后在 app 里追加消息会不会又问。官方只写明自动批准工作区内的改动，仓库外不弹是实测结果，以后版本可能变。
- 前提是用户的云端权限预设仍是 TURBO（默认值）：改成 Request Review，或自己加了 ask 规则，还是可能弹授权。已经在跑的会话不受影响，要在授权框里手点。
- **Antigravity 当主会话**（2026-12-25 实测，agy 1.6.4）：本机会话（形态 B）的后台命令结束、`schedule` 到点都会自己醒，所以用后台 `coord.py wait --timeout 15 --wake-on actionable --check-pending` 等结果（2027-01-01 实测本机非 daemon 命令可运行 15m40s 正常结束，无 10 分钟上限；详见 `../dispatch.md` 第 5 节）。从外面给打开着的本机会话发消息不行：`agy --conversation <ID> -p` 会另起一个进程回答，原界面收不到。默认沙箱不联网，`coord.py` 要申请在沙箱外运行（申请这一步没有实测）。
- **Antigravity 云端主会话（形态 A）**：用 `create_trigger` 定时（`resume_current_conversation=true`，2026-12-25 实测一次）设置成功，但 10 分钟和 60 分钟两次到点都没有动静，**不要依赖 `create_trigger` 定时唤醒**。2027-01-01 实测（样本 n=1）非 daemon 后台 `coord.py wait` 结束（含正常 `124` 与外部强杀 `-1`）均可可靠自动唤醒会话，但单次非 daemon 后台命令存在约 10 分钟硬上限（`--timeout 2` 在 2m05s 正常返回 `124` 与完整状态 JSON；`--timeout 15` 从 `16:14:27Z` 发起至 `16:24:27Z` 精确 600s 被强杀、退出码 `-1` 且空输出，被杀前 3.3s 仍在正常轮询写 `.hq/dispatch-cursor.json` 且无残留进程）。统一按 `../dispatch.md` 第 5 节挂短切片后台 `coord.py wait --timeout 8 --wake-on actionable --check-pending`（严格 `< 10` 分钟，留足 fetch 与收尾余量；若遇退出码 `-1`/空输出兜底补查状态并把后续切片自适应缩短至存活时长约 70% 或减半、下限 2 分钟；空转停止护栏：无任务/暂停即停，累计无进展 ≥ 60 分钟且 `basis.commit` 无变化、`max_silent_min >= 60` 退出汇报）；长休眠后仍不保证存活，回来时发 `/hq --sync --status` 看进度。**云端真实任务 `started`/`delivered` 跨切片交付闭环与长休眠边界尚未实机运行**。
- 云端会话能用 `agy --remote-agent --conversation <ID> -i "<话>"` 叫醒，但会话自己不知道 ID，日志里 `Created conversation` 后面的也不是能用的那个，所以派发器不叫醒 Antigravity 主会话。接回时不带 `--model` 会变成另一个模型。
- `--project` 找不到时 agy 改用这台电脑的默认项目 `CLI Project (<电脑名>)`，不退出，界面上也不一定有提示（agy 1.6.5，2026-12-29 事故：2 个任务里 1 个没有提示）。状态栏在查到项目之前先照抄命令行里的名字，不能当证据。只认日志里 `Using cloud project "<名字>"` 这一行。
- 不带提示词启动也会写这一行（agy 1.6.4 的 12 份旧日志，约 10 秒后出现），紧接着会预热云端环境。1.6.5 上实机核对过 1 次（2026-12-29，项目名正确）：不带提示词启动能报出项目名，再输入提示词能正常送达。**项目不存在时的 1.6.5 只有事故日志和假 agy，没有再实机跑**；看不出来时结果是不发送。
- 环境名额满时（1.6.5，3 次）会话建好了但消息发不出去，报 `resource_exhausted: Reached the limit of 15 running environments`，之后不会自己重发，派发器标 `env_full`。
- 未登录、额度不足、服务忙、模型不可用的识别文字取自 agy 1.6.4 程序内的字符串，**未实机触发过**；正常登录过程中界面和日志也会短暂出现“没有登录”，不算失败；认不出时按超时处理，标启动不明。
