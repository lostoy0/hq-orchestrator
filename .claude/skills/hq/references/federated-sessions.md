# F 通道：联邦多会话并行协议（Federated Multi-Session）

F 通道有两种用法，共用同一套写锁、卡片和收口流程：
- **跨模型外部任务包（`/hq --pack`，任意宿主）**：任何模型当 HQ 主会话时，一条命令拉出一批可并行的任务包，每包 = 启动提示词 + 【HQ 开工报备】，并标好推荐的模型和思考深度。用户把提示词手动发给**任意厂商、任意机器上**的会话执行（同一个 git 仓库，各自开 worktree），执行端完工后输出【HQ 同步汇报卡片】，用户贴回 HQ，由 HQ 审核、归并、更新状态。解决三件事：本机内存/CPU 撑不住太多本地会话；云端会话只能用自己的模型、调不了其他厂商的 agent；单个模型的额度有限，需要分摊到多个厂商。见第 0 节。
- **联邦司令部（`/hq --fed`，Antigravity 远程容器等）**：见下文第 1–5 节。

## 0. 跨模型外部任务包（`/hq --pack`）

### 0.1 命令

```
/hq --pack [N] [--model <平台名,…|auto|模型名>] [--push branch|direct] [--sop lite|full] [目标]
```
- **任意宿主、任意模式可用**，不用先开 `--fed`：锁表不存在就先运行 `federated-locks.py init --file <锁表> [--hq-exclusive <PLAYBOOK hq_exclusive_files>] [--convergent <PLAYBOOK convergent_files>] [--handoff-file <PLAYBOOK handoff_file>]`。**只有 `init` 会建表**：其他子命令遇到锁表不存在一律退出码 2，报出绝对路径和当前目录（路径写错或 shell 换了目录时，不会悄悄新建一张空表、等于没锁）。台账头部记 `federated: pack`（已是 `--fed` 的保持不变）。
- **任务从哪来**：命令里带了目标，就照常走第 0–3 步（入口分流 → 侦察 → DAG → 选档）；第 0 步判定可直接做的小任务直接说“不值得外包”，在本会话做。没带目标，就取台账的 READY 队列、待办池和 `plan/backlog.json` 里依赖已满足的 `todo`。
- **N（本批包数）**：默认 `min(5, 零冲突可并行的就绪任务数)`；用户给了 N 就按 N，但不超过 `max_subtasks`。**活跃锁和未过期的预留包也算在内**：已有 3 个在跑时，默认只再出 2 个；用户明确给了 N 则按 N 出新包。就绪任务不够时少出，并说明原因（依赖没满足 / 写界冲突）。
- **粒度**：外部会话冷启动要先熟悉项目（实测约 7 万 token），每包工作量至少约 15–30 分钟；几个小的相关任务打成一个包。一个包 = 一个外部会话 = 一个 worktree。
- **自然语言等价**：“拉一批并行任务”“出 3 个外部任务包”“打包几个任务给别的模型做，用 gpt-xxx”。

### 0.2 选档：难度 → 推荐模型和思考深度

每包照常按 `calibration.md` 五维打分得 T0–T4，规则 9（拿不准就往上选；T3 不上调）和规则 12（T0 代码和查找汇总任务）照常生效。**铁律 8 不变：N 是多少、额度紧不紧，都不降档。**

| 模型来源 | 写法 | 每包的模型 | 思考深度 |
|---|---|---|---|
| 默认 | 不带 `--model` | 当前 HQ 会话的模型（台账头部 `host_model`） | 按档位和这个模型查 `tier_effort.py`（见下） |
| 平台名（推荐） | `--model codex,antigravity`，一个或多个，可用 `claude`、`codex`、`antigravity`、`deepseek`、`kimi` | 计划 JSON 的 `model` **原样写这个列表**，脚本按每包的档位选出具体模型作首选，其余写进包头“备选” | 脚本按选出的模型给 |
| 具体模型 | `--model <模型名>`，也可以和平台名混在一个列表里 | 只写一个时全部用这个模型，包括它弱于的档位（标 ⚠） | 同上，按指定的这个模型查 |
| 自动推荐 | `--model auto` | 按 `calibration.md` 宿主映射 + PLAYBOOK「选档偏好」+ `assist.profiles` 给每包推荐具体模型（可以跨厂商）；候选里去掉 `fit: false` 的，剩下的按宿主映射优先，用户要快或关键路径上的 T2 可推荐 `gpt-6.3-astra`；没有任何偏好可依据时，`model` 写成用户能用的平台列表，交给脚本选 | 按所选映射，映射没写深度的查 `tier_effort.py` |

- **同名思考深度在不同模型上不是同一水平**（代码评测里 low：Opus 5.6 为 57 分，GPT-6.3 Astra 为 34 分），所以每包都按“档位 + 实际推荐的模型”定深度：计划 JSON 里写 `tier`、`model`、`kind`（`code`/`docs`/`research`/`review`/`config`，不写按 `code`），反复解决不了、满足规则 5“升 high 的条件”的包加 `"stuck": true`，**不写 `effort`**，由脚本按 `calibration.md`“指定模型时的思考深度”补上，包头和开工报备用同一个值。用户明说了深度才写 `effort`；和建议不同时包头会标 `⚠`。例：`--model gpt-6.3-astra` 的 T1 是 medium、T3 是 high；`--model opus` 的 T2 是 low、T3 和 T4 是 medium（`stuck` 时 high）；`risk`、`hard_verify` 不影响深度（`--publish` 时 `risk: 2` 的任务验收要独立审核，见 `dispatch.md`）；`--model gemini-helium` 的 T1 是 high。
- **平台名怎么换成模型**：映射和优先顺序在 `tier_effort.py` 的 `PLATFORMS`、`PREFER`（用 `tier_effort.py --tier <档位> --model codex,antigravity` 可单独查）。首选只在胜任的候选里比：得分差 1–2 分算持平，再看用时和花费。PLAYBOOK“选档偏好”给某个平台写过具体型号，或用户说明账号里没有某个模型时，把计划里的平台名换成那个具体型号。`cursor`、`opencode` 没有固定映射，要用户写具体模型名（脚本退出码 2）。
- 用户只用自然语言点了平台（“打包给 codex 和 antigravity 做”），等同于写平台名。
- task 记录的 `flags` 加 `pack_model:current|param|auto`（平台名算 `param`）。
- 选的模型比档位需要的强很多时（例如当前会话是最强模型、任务只有 T0/T1），包头加一行“可换更省：<该档映射的模型>”，帮用户省额度。
- 选的模型明显弱于档位需要时（例如 T3/T4 任务指定了小模型），包头标 `⚠` 写明风险（`render-prompt` 按 `tier_effort.py` 的 `fit` 自动加；它不认识的模型由 HQ 判断），**照出、不降档**，由用户决定换不换。
- **思考深度用通用词**（`low` / `medium` / `high` / `xhigh`），由用户发提示词前在执行端界面里设置。下面这张对照表**只用于包头**：`render-prompt` 按推荐模型只取对应的一行写在包头，**不放进启动提示词**（提示词里不出现任何模型名、厂商名或思考深度设置方法，见 0.4）：

| 执行端 | 设置方法 |
|---|---|
| Claude（Claude Code / claude.ai） | effort 或 thinking 选同名档位 |
| Codex（CLI / 云端） | `model_reasoning_effort` 选同名档位。`ultra`（最高推理 + 自动分派子任务）、`persistent`（长任务持续工作）是 Codex 客户端模式，不是更高的推理档位，只在模型目录列出时推荐 |
| Antigravity | 选同名后缀的模型（如 `gemini-helium-xhigh`）；carbon、Claude 系最高 `high`，`orchestrator` 不能设 |
| Gemini（只有思考等级开关的界面） | thinking level：low→low，medium/high/xhigh→high |
| Kimi、DeepSeek 等只有“思考开/关”的 | `low` 关思考，其余开思考 |
| 不能设置的 | 忽略，用默认 |
| 推荐的是 `ultra` / `persistent` 而执行端不是 Codex | 按 `max` 设置 |

### 0.3 输出格式（聊天里展示，同时落盘）

先给每包写好任务说明 `.hq/packs/<pack_id>/<id>.brief.md`（按 `brief-template.md` 的目标、背景与入口、范围、验收标准、验证几节写，**不写**分支与提交、交付格式、模型和思考深度，这些由脚本统一生成），再把本批写成计划 JSON `.hq/packs/<pack_id>/plan.json`（之后要重新生成提示词或排查时直接复用；字段见第 5 节，带上 `title`、`tier`、`model`、`kind`、`risk`、`hard_verify`、`est_min`、`brief`，`effort` 按 0.2 留空由脚本补，顶层带 `repo`、`base_sha`、`push`），依次运行：
1. `federated-locks.py check-plan --file <锁表> --plan <计划>`；
2. `federated-locks.py render-prompt --file <锁表> --plan <计划> --out-dir .hq/packs/<pack_id> --markdown`：生成每包的包头和启动提示词，同时写进 `<id>.prompt.md`。有 `⚠` 警告（任务说明里出现了模型/厂商名、宿主专有的工具或命令写法、思考深度设置）时，先改任务说明再重新生成；确实是任务内容本身需要的（例如任务就是改某个模型的适配代码），保留并在包头说明；
3. `federated-locks.py render-cards --file <锁表> --plan <计划> --reserve --pack-id <pack_id> --markdown`。`--reserve` 把这批登记为**预留**（pending），防止下一次 `--pack` 生成和它们写界重叠的包（见 0.5）。

每包按下面的格式输出，末尾附**多批组合开工报备**：

````text
### S1 · T-101 <标题> ｜ T2（4 分）｜ 推荐 <模型> / medium ｜ 预计 40 分钟
理由：<一句话：为什么是这个档位>；可换更省：<模型>（有才写）

① 启动提示词（复制到任意模型的新会话）
```text
<render-prompt 生成的启动提示词，见 0.4>
```

② 开工报备（执行端开工后，复制回 HQ）
```text
<render-cards 生成的单项卡片>
```
````

同时把每包写进 `.hq/packs/<pack_id>/`：`render-prompt --out-dir` 写的 `<id>.prompt.md`，加 `S1.md`（包头 + 开工报备），再写一个 `index.md`（包列表、档位、模型、预留到期时间）。提示词很长时，用户直接打开文件复制，不用在聊天里翻。

### 0.4 启动提示词：执行端 SOP（`--sop lite`，默认）

执行端可能是任何厂商的模型、运行在任何工具里，可能没装 hq、没有子代理，所以提示词必须**完全自包含、模型中立**。**不要手写**，一律用 `federated-locks.py render-prompt` 从固定模板生成，HQ 只写任务说明（brief）。模板保证：
- **不出现任何模型名、厂商名、思考深度设置方法**，也不出现某个宿主专有的工具名或命令写法（如 `/hq`、`$hq`、子代理工具名）。推荐模型和思考深度只写在包头给用户看；用户换了模型照样能用同一份提示词。
- **按能力而不是按厂商适配环境**：
  - 第 0 节先确认能读写仓库、能运行 shell 和 git，做不到就直接输出【HQ 释放锁报备】（blocked），不硬做；
  - 工作区二选一：A. 与他人共用的本地仓库开 worktree；B. 已是专属副本（云端容器、新 clone）就在原地建分支；
  - git 写操作被沙箱或权限拒绝时，请用户批准这一条命令，不绕过，批不下来按 PARTIAL/blocked 交付；
  - 平台只允许推送到它指定的分支时，推到那里，并在卡片写实际分支名。
- **执行端未必知道的信息给出取法**：用时用开工、收尾各跑一次 `date -u` 算；`执行模型` 留空让执行端如实填（不知道写 unknown）。HQ 记 runs 时以开工报备里的推荐模型兜底（0.6）。
- 写界和禁止修改清单由脚本从计划、锁表里的活跃锁和预留包算出，HQ 不用手抄。
- **任务说明自检**：`render-prompt` 检查任务说明里的模型/厂商名、宿主专有写法、思考深度设置，给出 `⚠`（`--strict` 时退出码 3）。

模板里的执行步骤和下面 8 步一致。Antigravity 远程容器这类一个会话里能再拆 4–6 路的执行端用 `--sop full`（第 2 节的 8 步），它仍由 HQ 按第 2 节手写。

1. **建独立工作区**：`git fetch origin`，与他人共用的本地仓库运行 `git worktree add ../<仓库名>-wt-<会话ID> -b hq/<会话ID> <base_sha>`；已是专属副本（云端容器、新 clone）就 `git switch -c hq/<会话ID> <base_sha>`。路径或分支已存在就停下报告，不覆盖、不删别人的；git 写操作被沙箱拒绝就请用户批准该命令，不绕过。
2. **只改独占写界**：提示词里列出独占写界、可写的公共收敛文件、禁止修改清单（HQ 独占文件 + 其他会话的写界）。
3. **按验证级别验证**：跑 HQ 给的命令，并行度按提示词限制；只跑受影响部分。
4. **写界自检**（开发中随时做）：`git status --short` 和 `git diff --no-renames --name-only <base_sha> HEAD` 列出的文件必须全部落在写界内，改名、移动、删除的旧路径也算。
5. **自审**：执行端有子代理就派一个只读审查，只给 diff 和验收标准，最多 2 轮（风险 2 的任务 3 轮），到上限还没过就停下按 PARTIAL 交回；没有就跳过，在卡片里写“未独立审查”（HQ 收口时会审）。
6. **变基、写界终检、推送**：
   - 变基：`git fetch origin && git rebase origin/<目标分支>`。
   - **写界终检**（在最后一次提交和变基之后、推送之前做；之后又提交或变基过就重做）：`git status --short` 没有输出（有暂存、未提交或未跟踪的改动先处理）；取 `git merge-base HEAD origin/<目标分支>` 为 OLD（取不到就用 `base_sha`）、`git rev-parse HEAD` 为 NEW，`git diff --no-renames --name-only <OLD> <NEW>` 列出的文件全部落在写界内；列表为空不能按 DONE 交付。不用派发时的 `base_sha` 当起点：变基之后 `base_sha..HEAD` 会把目标分支上别人的提交也算进来。
   - 推送按 `--push`：默认 `branch` 只推 `hq/<会话ID>`，**不直推目标分支**；`direct` 才直推（需用户在命令里明确给出），并且只在收口状态是 DONE、终检通过时直推——被拒（目标分支又变了）就重新变基、验证、终检后再推；`PARTIAL`、终检做不了或反复推不上去时改推 `hq/<会话ID>`，由 HQ 审后合入。仓库没有远程、执行端和 HQ 在同一台机器上时，只在本地分支 `hq/<会话ID>` 上提交，HQ 在同一个 `.git` 里直接看得到。禁止强推。
7. **清理**：`git worktree remove ../<仓库名>-wt-<会话ID>`，`git worktree prune`。
8. **输出同步卡片**：最后一条消息按内联模板手填【HQ 同步汇报卡片】（`目标分支与提交` 填终检记下的 `<OLD>..<NEW>`；含 `执行端`、`执行模型`、`用时`）。

做不完时照样推送已完成部分（`direct` 模式下也只推 `hq/<会话ID>`，不直推），卡片写 `收口状态: PARTIAL` 和中断点；一个提交都没推送就输出【HQ 释放锁报备】（模板同样内联）。

### 0.5 预留锁

- `render-cards --reserve` 把整批写进锁表的 `pending`，带 `pack_id`、`reserved_at`、`expires_at`（默认 24 小时，PLAYBOOK `federated.pending_ttl_h` 可改，传 `--ttl-h`）。
- 未过期的预留和活跃锁一样占用写界：`check-plan`、`render-cards`、其他 ID 的 `lock` 都会因为重叠而拒绝。
- 用户贴回【HQ 开工报备】时，`lock --id S1` 把同 ID 的预留**转为活跃锁**：写界和公共收敛文件取**预留与卡片的并集**——卡片只能加、不能减（手抄时 `src/**/*.ts` 丢成 `src/*.ts`、漏了收敛文件那栏，都不会缩小预留占的范围），两边不同时输出 `scope_diff`（`kept_from_reservation` 是卡片没写、按预留保留的，`added_by_card` 是卡片新加的）；任务、分支和档位卡片没写的从预留继承，卡片里的 `执行模型` 用 `--model --effort --executor` 覆盖。要缩小范围，先 `unlock` 再按新写界 `lock`。
- 计划顶层的 `hq_exclusive_files`、`convergent_files` 随预留存进锁表，转成活跃锁后照样生效，直到这个包释放；它们是在锁表清单上**追加**，不会顶掉锁表里已有的（`render-prompt` 的禁止修改清单同样取并集）。
- 不打算开工的包：`unlock --id S2 --reason cancel` 撤销预留。过期的预留自动不再占用，下次写锁表时移进 `history`（`reason: expired`）。预留过期后才贴回的开工报备：`lock --id` 不带写界会退出码 2 并提示按卡片写界重新 `lock --writes ...`（会重新检查冲突，期间别的会话可能已经锁了同一片）。
- 再次 `--pack` 时，先用 `status --markdown` 列出还在预留的包，并提示“可以直接重发这些包”；同 ID 不重复生成。

### 0.6 收口（用户贴回【HQ 同步汇报卡片】）

按第 3 节卡片 2 的 `/hq --sync` 流程，另加：
- `push_policy: branch` 时：`git fetch origin hq/<会话ID>`（同机无远程就直接读本地分支）→ **合并前** `audit --target <目标分支> --candidate <取回的 hq/<会话ID> 提交>` 零越界（区间取法见第 3 节卡片 2）→ **按 `SKILL.md` 第 8 步审核**。外部执行端一律按“辅助执行者”的标准审：改动超过约 150 行，或档位 T3 及以上，另派只读独立审核 → 按 PLAYBOOK `merge_default` 合入 → `unlock --reason done|partial`。
- runs 记录：`channel: "F"`，`host` 必须写齐（填当前 HQ 主会话所在宿主，避免 3c 落入 `unknown/F`）；`model: "<执行端>:<模型>"`（取卡片的 `执行端`、`执行模型`；未回报或写 `unknown` 时优先继承 `【HQ 开工报备】` 中的 `执行模型`，仍缺失才按包推荐模型回填，且**必须**在 `flags` 写入 `"model:assumed"` 并在 `notes` 注明“未回报”，隔离假设模型免污染 3b 模型对比），`effort` 同理；`actual_min` 仅计外部会话实耗——通过 `record.py mark --task <id> --minutes <N>` 或 `record.py finish` 传 `external_min` 写入同步卡片实报的 `用时`，卡片未回报用时写 `null`，**禁止**回退为 HQ 侧同步耗时（`dispatched_at→end`）。这样 `/hq-retro` 能按模型准确比较外部执行端的一次通过率与用时比。
- `auto_relay` 补位时同样遵守 0.1 的 N 上限：空出几个位就补几个包，补的包同样 `--reserve`。

---

## F 联邦司令部（`/hq --fed`）

当主会话所在宿主**无法从当前会话直接派生独立云端容器/VM**（典型如 Antigravity 远程云端 devbox：典型 `2 vCPU / 7.8 GiB RAM`、共享同一 Docker daemon、单会话子 Agent 生命周期上限 20，没有 B 通道），单靠往一个容器里硬堆子 Agent 会触发 OOM、Docker 争抢或 20 上限。

**解法**：用 **1 个 HQ 司令部主会话 + N 个由用户手动开启的独立外部执行会话** 组成联邦并行（F 通道）——每个外部会话独享自己的独立容器/主机，内部自行拆 4–6 路 worktree 并行开发、独立只读审查、跑本地 CI 并推送，主会话通过全局写锁与三张标准化极简通信卡片完成零冲突编排与自动接力。

> 适用范围：优先用于 Antigravity 远程云端容器；本地 Antigravity、Claude Code、Codex 等宿主需要跨机器或跨多容器突破单机上限时也可叠加使用。只想把一批任务发给其他模型/机器执行、不需要常驻联邦时，用第 0 节的 `/hq --pack` 即可。

---

## 1. 全局写锁与公共收敛文件矩阵（Global Write-Lock Protocol）

### 1.1 HQ 独占文件（永远仅由 HQ 主会话写入）

下列调度与状态文件**严禁任何外部会话修改、创建或格式化**：
- 台账与看板：`.hq/LEDGER.md`、`BOARD.md`
- 联邦锁表：`.hq/federated-locks.json`
- 交接手册：`.hq/handoff-hq.md`（或项目 PLAYBOOK `federated.handoff_file` 指定的路径，如 `01-orchestrator-handoff.md`）

脚本的默认独占清单就是这四个文件。项目用别的交接文件时 `init --handoff-file <PLAYBOOK federated.handoff_file>`；交接文件**一直算 HQ 独占**，`--hq-exclusive` 换了清单也不会把它挤掉，旧版本建的锁表没有这一项时按默认的 `.hq/handoff-hq.md` 补上。

### 1.2 项目级公共收敛文件（Convergent Shared Files）

跨模块改动容易同时碰到的高频冲突文件/目录，登记在 PLAYBOOK 的 `federated.convergent_files` 中，例如：
- OpenAPI / Protobuf / GraphQL 契约及生成目录（如 `openapi/`、`gen/`）
- 根依赖锁文件（如 `package-lock.json`、`pnpm-lock.yaml`、`go.work.sum`、`Cargo.lock`）
- 一致性向量或全局注册清单（如 `manifest.json`、总路由/导出索引）
- 递增序号数据库迁移目录（如 `migrations/`、`db/migrations/`）

**硬性规则**：
1. **任一时刻，每类公共收敛文件最多归属 1 个活跃会话**（HQ 自身或某个外部会话）；
2. 其他并发会话对未获授权的公共收敛文件**严格只读或禁碰**；确有改动需求时只在回报卡片的「衍生/待收敛项」里登记，由持锁会话或下一轮收敛批次统一处理；
3. **禁止靠肉眼比对写界**：规划批次与登记写锁一律运行 `scripts/federated-locks.py` 机械校验（路径规范化 + 目录包含 + glob 交集 + 独占文件与收敛文件校验）。

**写界写法**（计划 JSON、开工报备、`--hq-exclusive`、`--convergent` 通用）：
- 结尾带 `/` 的是目录，覆盖它下面的全部：`migrations/`、`apps/api/`。
- 不带 `*`、`?` 的字面路径：最后一段带扩展名的（`BOARD.md`、`src/index.ts`、`.env.local`）就是这个文件；其余（`apps/api`、`migrations`、`.hq`、`Makefile`）表示“这个文件，或这个目录下的全部”。**目录名本身带点的**（`packages/chart.js`、`config.d`）要写结尾 `/`，否则按文件处理：审计时目录里的文件算越界，会报出来。
- `**` 单独成段，表示任意多层目录（含零层）：`**/LEDGER.md`、`apps/**/*.ts`、`a/**/**/b`；`*`、`?` 只在一段之内；带 `*`、`?` 的模式只匹配它写出来的路径（`**/migrations` 只匹配名叫 migrations 的文件，目录写 `**/migrations/`）。
- `[`、`]` 是普通字符（Next.js 动态路由 `app/[slug]/page.tsx`），不是字符集合；`{a,b}` 不展开，逐条列出。
- `./`、重复的 `/` 会被去掉，`packages/./billing/` 就是 `packages/billing/`；`..`、绝对路径、`~` 拒绝。
- 锁表所在的卷不区分大小写时（macOS、Windows 默认），只差大小写的路径算同一个（`docs/README.md` 和 `docs/Readme.md` 重叠，`board.md` 碰到 `BOARD.md`）。脚本探测锁表所在目录来判断；`HQ_FED_CASE=insensitive|sensitive` 可强制指定。
- 明显不是路径的写法直接退出码 2 并指出是哪个字符，不登记：反引号、`|`（组合卡片里没切掉的下一栏）、全角逗号/顿号/分号/冒号/句号/空格、引号、`<占位符>`、后面跟空格的 `:`/`;`（没删掉的栏目名）、Markdown 转义 `\*`、没单独成段的 `**`（如 `src/**.ts`、空格分隔的两个写界）。多个写界用英文逗号分隔。
- 审计时 git 给出的文件名**原样比较**：不裁首尾空白、不把反斜杠当分隔符（`src/space `、`src/a\b.py` 是仓库里真实存在的名字，不等于 `src/space`、`src/a/b.py`）。

---

## 2. 外部会话自闭环标准（External Session Self-Closed-Loop SOP）

每个外部会话（`S1`、`S2`…）必须在自己独立容器内完整走完以下 8 步，再向 HQ 汇报收口：

1. **对齐基线**：`git fetch origin && git pull --rebase origin <目标分支>`。
2. **容器内并行开发**：按本容器规格拆 **4–6 路**独立 git worktree（建议放仓库外路径如 `/tmp/hq-wt-<子任务id>`，避免污染主工作区），每路严格遵守本会话获授的独占写界与公共收敛文件清单。
3. **写界自检**：合并本会话各子任务前，核对 `git diff --no-renames --name-only <基线> HEAD`（改名、移动、删除的旧路径也算），确认 **100% 落在声明写界与已获授公共收敛文件内**，零触碰 HQ 独占文件与未授权公共文件。
4. **独立只读安全/质量审查**：在本会话内另派 **1 个独立只读审查子 Agent**——**绝不传入实现者的自评摘要或结论，只给代码 diff 与验收标准**；轮次、分诊和收口按 `review-protocol.md`：**Critical 和 High 清零**；首轮的 Medium 逐条分诊，影响验收、数据、权限、回滚的必须修，高风险任务里修复引入的也必须修，其余写明理由和负责人后可以收口（裁决 1）；默认 2 轮、高风险 3 轮，到上限仍有阻断就停下汇报，不自动通过。
5. **全量本地 CI**：跑本批次所需的类型检查、单测、lint 与集成测试。若涉及 Docker 集成测试，强制用 `flock`（如 `flock /tmp/hq-docker-it.lock <测试命令>`）串行容器防 OOM；**严禁执行 `docker volume prune`**。
6. **变基、写界终检、推送**：
   - 变基：`git fetch origin <目标分支> && git rebase origin/<目标分支>`，变基后重跑受影响的验证。
   - **写界终检**（在最后一次提交和变基之后、推送之前做；之后又提交或变基过就重做）：`git status --short` 没有输出；记下 `<目标旧提交>` = `git merge-base HEAD origin/<目标分支>`、`<候选提交>` = `git rev-parse HEAD`，`git diff --no-renames --name-only <目标旧提交> <候选提交>` 100% 落在写界与已获授公共收敛文件内。本会话读得到锁表时直接运行 `federated-locks.py audit --file <锁表> --id <会话id> --target origin/<目标分支> --candidate HEAD`（它连暂存、未暂存、未跟踪项一起查）。
   - 推送：终检通过后按 PLAYBOOK `federated.push_policy` 推送（默认 `direct` 直推目标分支；设为 `branch` 时推送 `hq/<会话id>` 由 HQ 审后合入）。直推被拒（目标分支又变了）：重新变基、验证、终检后再推；终检做不了或反复推不上去：改推 `hq/<会话id>`。**`PARTIAL`（没做完）一律不直推**，推 `hq/<会话id>`（或 `hq/wip-<会话id>`）。禁止强推他人提交。
7. **清理工作区**：删除本会话创建的全部临时 worktree 与临时分支，执行 `git worktree prune`。
8. **输出收口卡片**：最后一条消息严格输出标准 `【HQ 同步汇报卡片】`，`目标分支与提交` 填终检的 `<目标旧提交>..<候选提交>`（可运行 `scripts/federated-locks.py render-report --kind sync ... --markdown` 生成；各字段要显式传入，没传的会写成“未提供”），方便用户 1 秒复制回 HQ。

> **中途快捷汇报与安全刹车**：外部会话运行中或完工后，用户随时可发 `/hq --report`（只读即时生成 `【HQ 同步汇报卡片】`/`【HQ 释放锁报备】`，不中断执行）或 `/hq --stop [--push|--no-push|--now]`（在最近安全边界停下 → 校验并推送已验证提交或将半成品推到 `hq/wip-<会话id>` 备份 → 清理 worktree 且不碰 HQ 独占文件 → 自动输出 `DONE`/`PARTIAL` 同步卡片或释放锁卡片，详见 `SKILL.md`「状态汇报与安全停机」）。

---

## 3. 三张标准化极简通信协议卡片与成对下发规则

### 3.0 成对下发规则（HQ 必须遵守）

HQ 每次通过 `/hq --pack [N]`、`/hq --fed` 或收口自动接力输出外部会话批次（`S1..Sk`）时：
1. 先用 `python3 <scripts>/federated-locks.py check-plan --file <锁表> --plan <计划JSON>` 核验零冲突（锁表还不存在时先按 0.1 运行 `init`，`--fed` 也一样：其他子命令不会建表）；
2. 每包先写一行包头：会话 ID、标题、档位（分数）、推荐模型 / 思考深度、预计用时、选档理由（见 0.2、0.3）；
3. 对每个外部会话输出**完整自包含、模型中立的启动提示词**：`lite` 用 `render-prompt` 生成（见 0.4），它已写清仓库与 `base_sha`、独占写界、禁止修改列表、公共收敛文件归属、SOP 和内联的汇报卡片模板；HQ 只负责任务说明（目标、背景、验收、验证）。提示词里不放思考深度对照表、模型名和宿主专有命令；`full` 按第 2 节手写，同样遵守这条；
4. **在每条启动提示词下方同步配好可直接 1 秒复制的 `【HQ 开工报备】` 文案（单项版），多于 1 批时在末尾再附一份「多批组合版」**（用 `federated-locks.py render-cards --reserve --markdown` 生成并登记预留）；
5. 把每包写进 `.hq/packs/<pack_id>/`（见 0.3）。

---

### 卡片 1：`【HQ 开工报备】`（开跑即锁）

用户在新的外部会话发车后，复制粘贴此卡片给 HQ。

**单项版模板**：
```text
【HQ 开工报备】
会话ID: S1
包含任务: T-101, T-102
目标分支: main
独占写界: apps/api/**, packages/auth/**
独占公共收敛文件: none
开工时间: 2026-12-10T03:00:00Z
```

计划里带了 `tier`、`model`/`effort` 时，卡片在“包含任务”后多两行：`难度档位: T2`、`执行模型: <模型> / <深度>`（执行端换了模型，用户改这一行再贴回即可）。

**多批组合版模板**：
```text
【HQ 开工报备】
- 会话ID: S1 | 任务: T-101, T-102 | 分支: main | 独占写界: apps/api/** | 公共收敛文件: openapi/
- 会话ID: S2 | 任务: T-103 | 分支: main | 独占写界: apps/web/** | 公共收敛文件: none
```

**HQ 自动响应（对应 `/hq --lock`）**：
1. 逐条运行 `federated-locks.py lock --file <锁表> --id <id> --writes <写界> [--convergent <收敛文件>] --tasks <任务> --branch <分支> [--model <模型> --effort <深度> --executor <执行端>]`；同 ID 已有预留包时转为活跃锁，写界和收敛文件取预留与卡片的并集，其余卡片没写的字段从预留继承（0.5）。卡片字段里有抄写残留（全角逗号、反引号、`|` 尾巴等）时退出码 2 并指出是哪个字符：改正后重跑；有预留的，也可以不带 `--writes`、按预留转；
2. 零冲突则更新 `.hq/LEDGER.md`「活跃外部锁」区与看板（按项目约定推送），回复一行锁表确认；若发现冲突立即拦截并指出冲突路径，不落锁；
3. **绝不打断 HQ 自身正在运行的 A 通道子 Agent**。

---

### 卡片 2：`【HQ 同步汇报卡片】`（收口即自动接力）

外部会话自闭环推送完成后，在最后一条消息输出此卡片，用户复制粘贴给 HQ。

```text
【HQ 同步汇报卡片】
会话ID: S1
收口状态: DONE | PARTIAL
完成任务: T-101, T-102
未完成任务: none | <未完成任务ID与中断点>
目标分支与提交: main @ <目标旧提交>..<候选提交>
改动文件数与摘要: <git diff --stat <目标旧提交> <候选提交> 末尾行>
独立只读审查: <审查结论原文，如 VERDICT: PASS (0 Critical / 0 High / 1 Medium 已分诊：延后→B-017 负责人 S2)；没做就写“未独立审查”>
本地CI验证: <命令与结果摘要>
清理状态: <worktree 与临时分支是否已清理>
衍生/遗留风险: none | <写界外发现的问题、做的假设>
执行端: codex
执行模型: <模型> / medium
用时: 38 分钟
```

- **`<目标旧提交>..<候选提交>`** 是执行端推送前写界终检用的那一对提交：`<目标旧提交>` 是最后一次变基之后的 `git merge-base HEAD origin/<目标分支>`，`<候选提交>` 是当时的 HEAD。不填派发时的 `base_sha`：按提示词变基之后，`base_sha..HEAD` 会把目标分支上别人的提交也算进来。
- **卡片是执行端的声明，只用来触发核对。** HQ 不凭卡片上的 `DONE`、`VERDICT: PASS`、“已清理”放行或释锁，以自己做的审计、审核和验证为准。某一栏写着 `未提供`、整行缺失，或几栏互相矛盾（如 `DONE` 却列了未完成任务）时，按“没有这项证据”处理：HQ 自己核对，核对不了就向用户问清，不替执行端补成通过。
- **用脚本生成**：`scripts/federated-locks.py render-report --kind sync --status <DONE|PARTIAL> --tasks <已完成> [--remaining <未完成>] --repo . --base <目标旧提交> --review "<审查结论>" --ci "<CI 摘要>" [--cleanup <清理状态>] [--risks <风险>] [--executor --model --effort --minutes] --markdown`。脚本不替执行端填结论：没传的字段一律写 `未提供`（传了 `--status DONE` 时 `未完成任务` 记 `none`；有 `--repo` 时 `清理状态` 只报 `git worktree list` 看到的）；互相冲突的字段（`DONE` 却有未完成任务、`PARTIAL` 却写 `none`、同一任务既完成又未完成、`DONE` 却带 `VERDICT: FAIL`）直接拒绝，退出码 2，不生成卡片。
- **兼容**：`执行端`、`执行模型`、`用时` 三行可选，缺了照常解析（runs 记录按 0.6 处理）。旧卡片省略 `收口状态` 时不再默认当成 `DONE`，按未提供处理；省略 `未完成任务` 时，只有明确写了 `收口状态: DONE` 才视为 `none`。

**HQ 自动响应（对应 `/hq --sync`）**：
1. `git fetch origin`（`push_policy: branch` 时另取 `hq/<id>` / `hq/wip-<id>` 分支）。**先审计、后合并**：审计通过之前不 `merge`、不 `pull` 候选分支——合并之后候选已经在目标里，再取分叉点就审不到这批改动了。
2. 做**零越界审计**。HQ 侧用四个通道共用的归并前门禁 `merge-gate.py check --lock-file <锁表> --id <id> --repo . --base <派发基线或卡片的目标旧提交> --candidate <候选> [--target origin/<目标分支>] [--ignore-worktree]`（写界匹配、区间取法与下面的 `federated-locks.py audit` 是同一套，另列删测试和新增跳过标记供复核；输出的 `candidate` 留着，合入前用 `merge-gate.py same` 确认没变）；执行端自审和下面各条仍可直接用 `federated-locks.py audit`。脚本用 `git diff --no-renames --name-only -z` 取文件：改名的新旧两端都审，中文文件名不转义。区间按推送方式取：
   - **分支模式**（候选在 `hq/<id>`）：`federated-locks.py audit --file <锁表> --id <id> --repo . --target origin/<目标分支> --candidate origin/hq/<id>`，审“合并前的目标与候选的共同基点..候选”。先确认 `git rev-parse origin/hq/<id>` 就是卡片里的 `<候选提交>`；同机无远程时两个引用换成本地分支名。
   - **直推模式**（候选已经在目标分支上）：执行端在最终变基和提交之后、推送之前自审过 `<目标旧提交>..<候选提交>`，卡片报的就是这一对。HQ 先核对候选确实在目标上（`git merge-base --is-ancestor <候选提交> origin/<目标分支>`），再运行 `federated-locks.py audit --file <锁表> --id <id> --repo . --range <目标旧提交>..<候选提交> --ignore-worktree`（`--repo` 是 HQ 自己的检出，它没提交的台账、看板改动不属于候选）。卡片没给这一对提交、提交对不上，或区间里混进了别的会话的提交：不放行，请执行端改推 `hq/<id>`，按分支模式重交。`PARTIAL` 不许直推：卡片写 `PARTIAL` 却直推了目标分支，同样按越界处理。
   - **一个文件都没审到默认判失败**（`error: empty_change_set`，退出码 1）：多半是区间取错了，例如分支模式下拿 `<base_sha>..HEAD` 去审，而 HQ 的 HEAD 还停在基线上。确认是只读或无需改动的任务，才加 `--allow-empty`。
   - `--repo` 的 HEAD 就是候选提交时（在执行端自己的工作区里审），脚本另列暂存、未暂存、未跟踪项（输出的 `worktree`），其中越界的同样判失败。
   - 若存在 `hq_exclusive` 或 `outside_scope` 越界：暂停自动释锁，列出越界文件并决定回退/剥离或补审；
   - 零越界且审查/CI 证据齐全（`DONE`；审查或 CI 一栏是 `未提供`、“未独立审查”时不算齐全，HQ 先按 `SKILL.md` 第 8 步自己审核、验证）：运行 `federated-locks.py unlock --file <锁表> --id <id> --reason done`，更新台账、看板与 `.hq/runs/<run_id>.jsonl`（`channel: "F"`）；
   - 若 `收口状态: PARTIAL` 且零越界：运行 `federated-locks.py unlock --file <锁表> --id <id> --reason partial`。部分交付**逐项算**，卡片上的 `完成任务` 只是声明：用 `record.py mark --task <id> --claimed PARTIAL --items <完成任务> --remaining <未完成任务> --commit <候选>` 记下，逐项按第 8 步核对验证证据，核对通过的项 `record.py mark --task <id> --accepted --items <通过的项>`；合入后这些项才算完成。`未完成任务` 及其中断点回流 `READY` 队列以便重派；
   - 进程退出、已提交、声明交付、已验收、已集成分开记（`SKILL.md` 第 8 步）：只有自身验收通过、且提交已集成的任务（或子项）才解锁后继，`record.py ready` 列出可派发的后继和要回流的项；
3. **自动接力（`federated.auto_relay: true` 时默认开启）**：**不等用户追问**，合入后先跑 `record.py ready --integration <目标分支>`，按它的 `unlocked`（新解锁任务）和 `requeue`（`PARTIAL` 回流项）重排，调 `federated-locks.py check-plan` 与 `render-cards`，直接输出下一批可顶替该空位的**成对启动包（启动提示词 + 单项/组合 `【HQ 开工报备】`）**；若 DAG 已全部排空或仅剩本机专属线，明确说明。

---

### 卡片 3：`【HQ 释放锁报备】`（异常中止/超时释锁）

某外部会话中止、超时或被阻塞且未推送时，用户复制粘贴此卡片给 HQ。

```text
【HQ 释放锁报备】
会话ID: S2
原因: aborted | timeout | blocked | paused
远端分支状态: 未推送 / 已推送至 hq/S2（未合入）
说明: <一句话说明中断点或阻塞原因>
```

**HQ 自动响应（对应 `/hq --unlock <id>`）**：
1. 运行 `federated-locks.py unlock --file <锁表> --id <id> --reason <aborted|timeout|blocked|paused>` 立即释放其写锁与公共收敛文件；`远端分支状态` 是 `未提供` 时（`render-report` 没传 `--remote-status` 就是这样），先用 `git ls-remote origin 'hq/<id>' 'hq/wip-<id>'` 看有没有已推送的半成品，再决定任务从哪里接着做；
2. 将对应任务状态从 `RUNNING` 回流为 `READY`（或 `BLOCKED`），更新台账并告知当前可重派的新批次。

---

## 4. 跨新 HQ 接班 100% 规约继承

当 HQ 上下文接近上限、或单会话子 Agent 即将触及 20 生命周期上限时，执行 `/hq --handoff`（或说“生成接班提示词”）：
1. 确认 `.hq/PLAYBOOK.md` 的 `federated:` 区块已持久化：`enabled`、`auto_relay`、`push_policy`、`lock_file`、`handoff_file`、`hq_exclusive_files`、`convergent_files`、`host_concurrency`；
2. 运行 `federated-locks.py status --file <锁表> --markdown` 导出最新活跃外部锁表与公共收敛文件归属；
3. 按 `handoff-template.md` 第 2 节「新 HQ 司令部接班提示词模板」更新 `federated.handoff_file`（如 `.hq/handoff-hq.md` 或项目自有交接手册），并在回复中输出完整一键接班提示词；
4. 新 HQ 开局读完 `SKILL.md` + `federated-sessions.md` + `PLAYBOOK.md` + `LEDGER.md` + `.hq/federated-locks.json` 即可零信息损失接管全部活跃锁、成对下发与自动接力规约。

---

## 5. 校验脚本 `scripts/federated-locks.py` 接口速查

零外部依赖（纯 Python 3 标准库），默认输出 JSON；退出码：`0` 通过、`1` 冲突/越界/审计空集/锁不存在、`2` 一切输入错误（参数、路径、NaN 和无穷大、JSON 类型不对、锁表不存在或格式不对、`render-report` 字段互相冲突，以及脚本内部的意外错误），报错写明下一步怎么做。`render-prompt` 另有 `3`（`--strict` 下任务说明有警告）、`4`（提示词自相矛盾）。

- **并发**：`init`、`lock`、`unlock`、`render-cards --reserve` 在整个“读锁表-校验-写回”期间持有锁表旁边 `<锁表>.lock` 文件的独占锁（`fcntl.flock`），同时跑的多条命令排队执行，不会丢锁；等超过 30 秒退出码 2。计划在拿锁之前读完，拿锁之后重读锁表再校验。没有 `fcntl` 的平台（Windows）或不支持文件锁的文件系统上，脚本打印警告后照常执行、不互斥：这时同一时刻只让一个进程写锁表。锁表本身仍是整体原子替换，冲突时不改动文件。
- **锁表格式不对**（`locks`、`pending` 不是对象，`history` 不是数组，清单不是字符串数组，记录里的 `writes` 是字符串等）：退出码 2，锁表原样保留，不会当成空表覆盖。手工改正，或确认没有在跑的外部会话后 `init --force` 重建。某条记录里的路径不能用时，报错指名那条记录，`unlock` 仍可释放它。
- **找不到锁**（`audit`、`unlock` 的 `error: lock_not_found`，退出码 1）带 `state` 和 `hint`：`pending`（还只是预留，先 `lock --id` 转成活跃锁）、`expired`（预留已过期，按卡片写界重新 `lock`）、`released`（何时、因为什么释放的）、`unknown`（核对会话 ID 和 `--file` 是不是 HQ 在用的那张锁表）。

| 子命令 | 作用 |
|---|---|
| `init --file <锁表> [--hq-exclusive a,b] [--convergent c,d] [--handoff-file <路径>] [--force]` | 初始化或更新锁表结构（默认保留已有活跃锁）；唯一会新建锁表的子命令。交接文件（默认 `.hq/handoff-hq.md`）始终算 HQ 独占 |
| `check-plan --file <锁表> --plan <plan.json \| ->` | 校验候选批次之间及与现有活跃锁是否零写界重叠、零触碰 HQ 独占文件、公共收敛文件唯一归属 |
| `lock --file <锁表> --id <S1> [--writes <csv>] [--convergent <csv>] [--tasks <csv>] [--branch <br>] [--note <str>] [--model <m> --effort <e> --executor <x>]` | 校验通过后原子写入活跃写锁；同 ID 有预留时转为活跃锁，写界和收敛文件取预留与卡片的并集（输出 `scope_diff`），计划带进预留的独占/收敛清单一并转过去，其余元数据卡片没写的从预留继承；冲突时返回码 1 且不改动文件 |
| `audit --file <锁表> --id <S1> [--repo <dir>] (--target <合并前目标> --candidate <候选提交> \| --range <起点..终点> \| --files <csv> \| --files-file <path>) [--allow-empty] [--ignore-worktree]` | 核验实际改动文件 100% 落在声明写界+收敛文件内且未触碰 HQ 独占文件。`--target/--candidate` 审两者的共同基点到候选（分支模式合并前、执行端推送前自审）；`--range` 的起点必须是终点的祖先（直推模式用 `<目标旧提交>..<候选提交>`），`A...B` 等同 `--target A --candidate B`。改名两端都审、文件名不转义；一个文件都没审到默认失败（`--allow-empty` 放行）；`--repo` 的 HEAD 是候选提交时另列暂存、未暂存、未跟踪项，越界即失败（`--ignore-worktree` 跳过）。输出带解析后的 `base`、`candidate`（和 `target`）提交，合并前可据此确认还是同一个提交。git 给出的文件名原样比较；`--files-file` 每行一个或按 NUL 分隔（`git diff --name-only -z` 的输出），同样不裁空白（`--files` 是手写的逗号清单，会去掉两端空白） |
| `unlock --file <锁表> --id <S1> [--reason done\|partial\|aborted\|timeout\|cancel\|manual]` | 释放活跃锁或撤销预留包，记入 `history` |
| `status --file <锁表> [--markdown]` | 输出当前活跃锁、预留包与公共收敛文件归属（JSON 或 Markdown 表） |
| `render-cards --plan <plan.json \| -> [--file <锁表>] [--reserve [--ttl-h <小时>] [--pack-id <id>]] [--markdown]` | 校验计划无冲突（含活跃锁与预留包）后生成单项版 + 多批组合版 `【HQ 开工报备】` 文案；`--reserve` 同时把这批登记为预留 |
| `render-prompt --plan <plan.json> [--file <锁表>] [--id <S1>] [--repo <名或地址>] [--base-sha <sha>] [--push branch\|direct] [--parallel <n>] [--out-dir <目录>] [--strict] [--markdown]` | 按固定模板生成外部任务包的**模型中立**启动提示词（任务说明取批次的 `brief` 文件，禁止修改清单从计划和锁表算出），包头给出推荐模型/思考深度和对应执行端的设置方法；检查任务说明里的模型/厂商名、宿主专有写法、思考深度设置并给出 `warnings`，`--strict` 时有警告退出码 3 |
| `render-report --kind sync\|release --id <S1> [--status DONE\|PARTIAL] [--tasks <csv>] [--remaining <文本>] [--repo <dir> --base <目标旧提交>] [--review <结论>] [--ci <摘要>] [--cleanup <状态>] [--risks <文本>] [--executor <x> --model <m> --effort <e> --minutes <n>] [--markdown]` | 生成标准 `【HQ 同步汇报卡片】`（`DONE`/`PARTIAL`）或 `【HQ 释放锁报备】`；有 `--repo --base` 时从 git 提取分支、提交区间、`diff --stat` 摘要和 worktree 数。**没传的字段一律写“未提供”**（JSON 输出的 `missing` 列出是哪几栏），不替执行端填 `DONE`、`VERDICT: PASS`、“已清理”；互相冲突的字段退出码 2，不生成卡片 |

**计划 JSON**：批次数组，或 `{"batches": [...], "hq_exclusive_files": [...], "convergent_files": [...]}`（顶层这两个清单追加在锁表清单上，见 0.5）。每个批次：`id`（必填）、`writes`/`convergent`（至少一个，必须是字符串数组：`"writes": "Makefile"` 这种写成字符串的退出码 2）、`tasks`（数组）、`branch`（默认 `main`）、`note`；`/hq --pack` 另带可选的 `title`、`tier`（`T0`–`T4`）、`model`（具体模型名，或平台名 / 逗号列表；后者必须同时有 `tier`）、`effort`（`minimal/low/medium/high/xhigh/max/none`）、`est_min`、`pack_id`，以及 `render-prompt` 用的 `brief`（任务说明文件路径，相对计划文件）；计划对象顶层可带 `repo`、`base_sha`、`push`（`branch`/`direct`）。不带这些字段的旧计划照常可用，卡片格式不变。

一个任务一个批次对象，任务说明另写成 Markdown（`brief`）给执行端看：脚本要用的都是固定字段，不从说明文字里猜。`/hq --pack` 写成这样：

```json
{
  "repo": "owner/repo", "base_sha": "<基线提交>", "push": "branch",
  "batches": [
    {"id": "s1", "title": "登录限流", "tasks": ["T-101"], "tier": "T2", "kind": "code", "est_min": 40,
     "model": "codex,antigravity", "writes": ["src/auth/**"], "convergent": [], "brief": "s1.brief.md"},
    {"id": "s2", "title": "修模拟器截图用例", "tasks": ["T-102"], "tier": "T1", "kind": "code", "est_min": 30,
     "model": "codex", "writes": ["ios/UITests/**"], "brief": "s2.brief.md",
     "must_local": "要用这台电脑上的 iOS 模拟器"}
  ]
}
```

- **`must_local`**：只能在用户的电脑上做的任务才写，值是原因（不是 `true`），提示词、包头和状态表都会显示。出包时逐个任务判断，符合下面任一条就写：要用本机的模拟器、真机、图形界面或系统权限；要用只在本机有的文件、数据、服务或内网；要用不能放到云端的登录态或证书；依赖没推送的改动又不便先推送。**任务难、改动大、怕云端慢都不是理由**。手贴提示词时，用户也据此知道该贴到哪里。
- **`where`**（顶层，可选）：`auto` 或 `local`，只对 `--publish` 有用，见 `dispatch.md`。命令里的 `--where` 优先。
- 不认识的字段：`check-plan` 放进 `warnings`，`coord.py publish` 直接拒绝。写错一个字母的 `must_local` 会把只能在本机做的任务发到云端，所以不能忽略。
