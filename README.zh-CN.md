# hq-orchestrator：司令部模式

[English](README.md) | **简体中文**

在普通会话里（Claude Code、Codex 等，本地或云端都可以）实现类似 Projects 的工作方式：**主会话负责统筹，子会话负责执行**。主会话记录每次运行的数据，`/hq-retro` 用这些数据复盘，让插件越用越准。

> **优化目标**：先过质量门槛（不漂移 + 验证到位 + 问题少），再求总用时最短，最后求成本最低。

**目录**

| 入门 | 使用 | 配置 | 参考 |
|---|---|---|---|
| [它解决什么](#它解决什么)<br>[快速开始](#快速开始)<br>[命令速查](#命令速查) | [基本用法](#基本用法)<br>[常驻模式](#常驻模式让一个会话一直当总指挥)<br>[阶段技能](#阶段技能从想法到上线)<br>[自主执行与停止条件](#自主执行与停止条件) | [授权配置](#授权配置)<br>[辅助执行者](#辅助执行者主模型主攻难点codex--kimi-承接中低难度)<br>[W 通道与跨厂商 worker](#w-通道与跨厂商-worker) | [安装](#安装)<br>[升级与卸载](#升级与卸载)<br>[复盘与数据](#复盘与数据)<br>[支持的宿主](#支持的宿主)<br>[设计要点](#设计要点)<br>[仓库结构](#仓库结构)<br>[自测](#自测)<br>[待核实项](#待核实项与本机验证清单)<br>[已知限制](#已知限制) |

---

## 它解决什么

大目标丢给单个会话，容易跑偏、只能串行、上下文被撑爆。`/hq` 让主会话只做统筹：

1. **判断值不值得拆**：预计不到约 30 分钟或高度耦合的工作，直接自己做。
2. **拆成任务图**：优先缩短关键路径，小而相关的任务打包。
3. **按难度配模型**：每个子任务按 5 维打分得到 T0–T4 档位，再换成宿主里具体的模型和思考深度。
4. **按资源控并发**：派发前检测 CPU、内存，本地跑不下就排队或放到云端。
5. **审核归并**：子会话的结果审核通过才合入；巡检时把已交付的合成一组、一次校验，全量测试攒到检查点再跑。
6. **记录与复盘**：每次运行的用量和结果写进 `.hq/runs/`，`/hq-retro` 据此校准选档。

**成熟度**：Claude Code 是主要宿主，实际用过；其他宿主的适配按官方文档完成，多数还没实机运行，见[支持的宿主](#支持的宿主)和[已知限制](#已知限制)。效果取决于所用的模型，见[不同模型的效果差距](#不同模型的效果差距)。

## 快速开始

**Claude Code**（插件方式）：
```
/plugin marketplace add lostoy0/hq-orchestrator
/plugin install hq-orchestrator@hq-orchestrator-marketplace
```

**Codex、OpenCode、Cursor、dsh、Antigravity**（一行脚本，自动检测本机装了哪些工具）：
```bash
curl -fsSL https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v0.37.1/install.sh | bash -s -- --host auto
```

装好后重开会话，给它一个目标：
```
/hq 给 api 服务加上导出 CSV 功能，并补齐测试和文档
```
它会把计划（任务表、各任务的档位和模型、运行位置、并发数、预计用时）作为通知发给你，**不等确认就开始派发**。进度随时可以问，也可以直接看 `.hq/LEDGER.md`。跑过几次之后，运行 `/hq-retro` 复盘。

其他安装方式（项目内副本、云端会话、手动复制等）见[安装](#安装)。

## 命令速查

| 命令 | 作用 | 例子（可直接复制） |
|---|---|---|
| `/hq <目标>` | 统筹完成一个目标（一批） | `/hq 给 api 加导出 CSV，并补齐测试和文档` |
| `/hq --stay [--auto [off]] [目标]` | 常驻模式：本会话一批接一批地统筹，直到你说“退出常驻”；`--auto` 开启批间连续推进（`auto_continue: on`），有明确任务源时不等回复自动规划并派发下一批；不给目标时先探索项目、给出推荐再等你选 | `/hq --stay`<br>`/hq --stay --auto 先把导出 CSV 做完` |
| `/hq --backlog [清单路径] [版本或任务]` | 按 `/hq-plan` 产出的计划清单执行；不给版本时取第一个还有待办的版本 | `/hq --backlog R1`<br>`/hq --backlog B-003,B-004`<br>`/hq --backlog docs/plan/backlog.json R2` |
| `/hq --pack [N] [--model <平台名,…\|auto\|模型名>] [--push branch\|direct] [--sop lite\|full] [目标]` | 任意宿主可用：拉出一批可并行的外部任务包（默认最多 5 个），每包 = 模型中立的启动提示词 + 开工报备；你手动发给任意模型的会话执行，完工卡片贴回 HQ 审核归并。没开工的包会预留写界，下次打包不重叠。详见[跨模型外部任务包](#跨模型外部任务包一个主会话任意模型并行干活) | `/hq --pack`<br>`/hq --pack 3 --model auto`<br>`/hq --pack 2 --model codex,antigravity 给 api 加导出 CSV` |
| `/hq --coordinate [目标]` / `--coordinate off` | 只统筹模式，默认不开：主会话只规划、派发、审核、合并（合并小冲突和几行的小修除外），直到你关掉。发布任务包不会自动打开 | `/hq --coordinate`<br>`/hq --coordinate off` |
| `/hq --fed` | 联邦多会话模式（F 通道）：开启全局写锁、成对启动包与收口自动接力；可和 `--stay`、`--backlog` 组合 | `/hq --stay --fed`<br>`/hq --fed --backlog R1` |
| `/hq --lock` | 登记外部会话的写锁；直接粘贴 `【HQ 开工报备】` 也会自动触发 | `/hq --lock` 后粘贴开工报备 |
| `/hq --pack [N] --publish [--where auto\|local]` | 和 `--pack` 一样选任务，但推到协同分支 `hq/dispatch`，不用手工贴。详见[自动派发和回收](#自动派发和回收) | `/hq --pack 3 --model antigravity --publish` |
| `/hq --dispatch [--preflight\|--setup [--watch]\|--once\|--watch\|--dry-run\|--status\|--stop\|--resume] [选项]` | 在你本机运行：`--preflight` 只读预检授权/CLI/目录信任；`--setup --watch` 一条终端命令完成授权、交互式 CLI 信任引导并原地启动常驻；可配合 `--only`/`--max`/`--max-platform`/`--limit`/`--where`/`--allow-local`/`--max-local`/`--detach` 等。详见[自动派发和回收](#自动派发和回收) | `/hq --dispatch --preflight`<br>`/hq --dispatch --setup --watch --only antigravity`<br>`/hq --dispatch --watch --only antigravity --max 5 --limit 50 --allow-local`<br>`/hq --dispatch --status` / `--stop` / `--resume` |
| `/hq --watch [off]` / `/hq --sync [--status\|--watch]`（不带卡片） | 从协同分支收结果；`--status` 只读查看状态；`--watch` 启动短切片后台轮询（`--wake-on actionable --check-pending`，`/hq --watch off` 关闭） | `/hq --sync --status`<br>`/hq --watch` |
| `/hq --sync` | 拉取外部会话的提交、零越界审计、审核合入并释锁，自动给出下一批包；直接粘贴 `【HQ 同步汇报卡片】` 也会自动触发 | `/hq --sync` 后粘贴同步卡片 |
| `/hq --unlock <会话ID>` | 释放中止的外部会话的写锁，或撤销没开工的预留包；未完成任务回到就绪队列 | `/hq --unlock S2` |
| `/hq --handoff` | 更新交接手册，输出新 HQ 一键接班提示词（含活跃外部锁和全部规约） | `/hq --handoff` |
| `/hq --report [final]` | 只读生成状态汇报文案（不改代码、不中断在跑任务）；`final` 按完工/终止口径写；外部会话里直接输出可复制的卡片 | `/hq --report`<br>`/hq --report final` |
| `/hq --stop [--push\|--no-push\|--now]` | 安全刹车收口：在最近安全边界停下 → 校验并分级提交推送（半成品不推 `main`，改推 `hq/wip-*`）→ 更新进度、清理 worktree → 输出终止汇报。详见[状态汇报与安全停机](#状态汇报与安全停机) | `/hq --stop`<br>`/hq --stop --push`<br>`/hq --stop --no-push`<br>`/hq --stop --now` |
| `/hq --update` | 把本项目和个人目录里的 hq 升级到最新发布版本，并检查有没有重复安装（插件安装的会告诉你在 `/plugin` 里怎么更新） | `/hq --update` |
| `/hq --assist <名单> [--assist-max <档>] <目标>` | 本次把中低难度任务交给辅助执行者；`off` 本次关闭 | `/hq --assist codex 给 api 加导出 CSV`<br>`/hq --assist codex,kimi --assist-max T3 <目标>`<br>`/hq --assist off <目标>` |
| `/hq --assist … --save` / `--save-project` | 保存辅助执行者设置（所有项目 / 只本项目），不开始运行；可带 `--assist-models`、`--assist-effort`、`--assist-cli`、`--assist-env-file`。详见[辅助执行者](#辅助执行者主模型主攻难点codex--kimi-承接中低难度) | `/hq --assist codex --save`<br>`/hq --assist codex --assist-models T2=gpt-6.2-sol --assist-effort T2=high --save`<br>`/hq --assist off --save-project` |
| `/hq --assist-show` | 查看生效的辅助执行者设置（每项来自哪一层）并校验 | `/hq --assist-show` |
| `/hq-retro [--export]` | 复盘运行数据，给出有证据的改进建议；`--export` 只导出脱敏数据 | `/hq-retro`<br>`/hq-retro --export` |
| `/hq-research`、`/hq-prd`、`/hq-design`、`/hq-arch`、`/hq-plan` | 阶段技能：调研、需求、设计、架构、计划。每个参数的例子见[阶段技能的参数](#阶段技能的参数) | `/hq-research 给独立开发者用的记账 App`<br>`/hq-plan --release MVP` |
| `/hq-blueprint` | 一键跑完上面的阶段，产出项目蓝图 | `/hq-blueprint 给独立开发者用的记账 App` |
| `/hq-launch` | 上线前按 46 项清单检查 | `/hq-launch --release R1` |
| `/hq-update-models [厂商…] [--check]` | 更新模型对比数据和选档推荐。**只能在本仓库的会话里用**，不随插件安装。详见[定期更新模型对比数据](#定期更新模型对比数据) | `/hq-update-models`<br>`/hq-update-models --check` |

用插件方式装在 Claude Code 里时，命令带前缀，如 `/hq-orchestrator:hq`。

### 在不同宿主的会话里怎么调用

上表是 Claude Code 的写法。其他宿主触发技能的方式不同，但参数（`--stay`、`--backlog`、`--assist` 等）和用法一样，写在技能名后面即可；没有斜杠命令的宿主，用一句话点名技能，把参数原样写进去。

| 宿主（会话里跑的模型） | 怎么调用 | 例子 | 状态 |
|---|---|---|---|
| Claude Code（Claude 模型，本地 CLI、桌面端、IDE、云端会话） | 斜杠命令；插件方式带前缀 `hq-orchestrator:`。也可以说“司令部模式”“总指挥”让模型自动选中 `/hq` | `/hq 给 api 加导出 CSV`<br>`/hq-orchestrator:hq --stay` | 实际使用 |
| Claude Code 接 DeepSeek 等后端（`ANTHROPIC_BASE_URL` 指向别家） | 同 Claude Code，换后端不影响调用方式 | `/hq --backlog R1` | 同 Claude Code |
| Codex CLI（GPT 系列模型） | 用 `$` 点名技能，或输入 `/skills` 从列表里选；描述匹配时模型也会自动选用 | `$hq 给 api 加导出 CSV`<br>`$hq-retro` | 按官方文档整理，未实机运行 |
| Codex 接 DeepSeek | 同 Codex | `$hq --assist kimi <目标>` | 同 Codex |
| DeepSeek Harness（dsh，DeepSeek 模型） | 用一句话点名技能；是否支持 `/hq` 这类斜杠触发待核实。首次运行前先按 `hosts/dsh.md` 开启子代理模型选择 | `用 hq 技能：给 api 加导出 CSV` | 只读过文档 |
| OpenCode（任意 provider 的模型） | 用一句话点名技能，模型通过 `skill` 工具加载 | `用 hq 技能，--stay：给 api 加导出 CSV` | 只读过文档 |
| Antigravity（`agy` CLI 或桌面端，Gemini 模型） | 斜杠命令，和 Claude Code 写法相同；也可以说“司令部模式”。非交互运行用 `agy -p "/hq <目标>"` | `/hq 给 api 加导出 CSV`<br>`/hq-plan` | 斜杠调用、子代理派发、续发消息、kill 与 schedule 已实机运行（agy 1.5.27 + 桌面端） |
| Cursor（Agent 模式） | 在 Agent 里用一句话点名技能（基础支持，走 W 通道或降级模式） | `用 hq 技能：给 api 加导出 CSV` | 只读过文档 |
| 其他支持 SKILL.md 的工具 | 按该工具的技能触发方式；没有时用一句话点名 | `用 hq-retro 技能复盘` | 见 `hosts/generic.md` |

**Kimi 不是宿主**，不在它的会话里调用 hq。它和 Antigravity 都可以当辅助执行者，由上面任一宿主派活（Antigravity 自己当宿主时不会再把自己当辅助）：

```
/hq --assist kimi 给 api 加导出 CSV          # Claude Code
$hq --assist antigravity 给 api 加导出 CSV   # Codex
```

阶段技能（`/hq-research`、`/hq-prd` 等）在 Claude Code 里只能手动输入命令调用，模型不会自动选中；在其他宿主里同样用上面的方式点名，例如 Codex 里写 `$hq-plan`、Antigravity 里写 `/hq-plan`。

---

## 基本用法

```
/hq 给 api 服务加上导出 CSV 功能，并补齐测试和文档；前端改动要在我本机跑 e2e
```

一次运行的过程：

1. **侦察**：读 `.hq/PLAYBOOK.md`（本项目的经验和授权），识别宿主、可用通道和本机资源。
2. **规划**：拆成任务图，写进台账 `.hq/LEDGER.md`，把计划作为通知发给你。
3. **派发**：按档位选模型，按资源控并发，需要本地资源的在本地跑，能并行的长任务放到云端。
4. **监控与调档**：子会话卡住就升一档新开会话，从它的分支接着做。
5. **审核归并**：审核通过才合入集成分支，每次巡检把已交付的一起合入、一起校验，全量测试只在检查点跑；合入默认分支、开 PR 默认要问你。
6. **汇报与记录**：汇报结果，把用量写进 `.hq/runs/`。

## 常驻模式：让一个会话一直当总指挥

默认 `/hq <目标>` 只管一批。想在同一个会话里一批接一批地推进（比如会话已经有很多上下文，不想换新会话），用常驻模式：
```
/hq --stay 先把导出 CSV 做完
```

- **不给目标**：只输入 `/hq --stay` 时，它先探索项目（台账、路线图、TODO、open issue、最近提交、测试状态等；项目大时派只读子任务去看），给出带编号和来源的推荐任务，然后等你选：回复“做 1、3”只做选中的，回复“按推荐”全部做，或者直接说你自己的目标。进入时一定等你选，不会自动开始。没找到明确的待办时，它会说明查过哪些地方，请你给目标。
- **继续下一批**：直接说下一个目标，例如“下一批：给导出加权限校验”。每批做完会汇报，末尾写“常驻中，等待下一个目标”；中间提问不会退出。
- **自动推荐与连续推进**：每批汇报后推荐下一批（最多 5 条，每条附来源、预计档位和用时），来源是台账待办、之前对话里没做完的事、路线图、TODO、open issue 和失败的测试。一条可执行的都没有、总目标也已达成时，它会明确说“项目当前所有任务都已执行完毕，没有更多可执行任务了”，并列出检查过哪些来源。它不会为凑数编任务；要密钥、部署或需要你操作的事单独列出。用 `/hq --stay --auto`（关闭用 `--auto off`）或 PLAYBOOK `standing.auto_continue: true` 开启连续推进：台账头部持久化 `auto_continue: on|off`（压缩、重启、`/hq --handoff` 后不丢失），有明确任务源时每批归并后不等回复直接规划并派发下一批（协同分支走 `coord.py publish --auto`），仅在完工、硬停止、安全刹车或暂停时停下；首次无目标进入仍等你选。
- **退出 / 安全收口**：说“退出常驻”“安全停下”“收口并推送”或输入 `/hq --stop`（可带 `--push` / `--no-push` / `--now`）：在最近安全边界停下、更新进度与台账（改 `mode: off` 保留恢复能力）、分级校验并安全提交推送，并输出标准终止/同步汇报文案。只想要一份状态/完工汇报文案而不中断执行时用 `/hq --report`（或 `/hq --report final`）。

**接管一个已经开着的会话**：会话启动后才装的技能，通常要重开会话才会出现在 `/hq` 里。不想重开时，在那个会话里输入下面这句（路径换成你的技能目录，可用 `find ~/.claude ~/.agents -path '*hq/SKILL.md'` 查找）：
```
读取 ~/.claude/skills/hq/SKILL.md 全文，再读同目录的 references/modes/standing.md，按常驻模式接管本会话：先把我们之前对话里已做完的事和已定的决策写进台账“接管背景”，然后等我给目标。
```
没有文件访问权限的会话，把 `PROMPT.md` 整段粘进去，再说“常驻”。

注意：
- 主会话会把技能路径记在 `.hq/LEDGER.md` 头部（`skill_path`），上下文被压缩后自己重读技能和台账。万一发现它开始亲自干活、不再派子会话，说一句“重新读取 SKILL.md，继续常驻”即可。
- 子会话看不到聊天记录，所以接管时之前的进度要写进台账“接管背景”。以后即使必须换新会话，也只要让新会话读 SKILL.md 和台账就能接上。
- 每批仍会先判断值不值得编排，小目标会直接自己做；要强制派发就在目标里写“这批也全部派出去”。

### 状态汇报与安全停机

这两个是控制命令：收到后立即执行，不会再拆新任务、派新子会话。HQ 主会话、外部会话、普通会话都能用。

| 场景 | 输入 | 会发生什么 |
|---|---|---|
| 想知道现在做到哪了，不打断任何任务 | `/hq --report` | 只读：输出总目标完成度、已完成（附分支和提交）、进行中和阻塞、活跃外部锁、下一步建议 |
| 要一份收尾或终止汇报，转发给别人 | `/hq --report final` | 同上，按最终口径补齐未完成项的中断点和遗留风险 |
| 外部会话（`S1`…）里想交差 | `/hq --report` | 有推送的提交时输出【HQ 同步汇报卡片】，没有时输出【HQ 释放锁报备】，贴回 HQ 即可 |
| 想安全停下，提交推送按项目授权走 | `/hq --stop` | 停派 → 等正在收尾的短操作到达干净边界 → 校验 → 按 PLAYBOOK 授权提交推送 → 更新台账、清理 worktree → 输出终止汇报 |
| 停下并推到目标分支（这次明确授权） | `/hq --stop --push` | 校验通过的改动先 `fetch` + `rebase` 再推送目标分支；没过校验的半成品仍只推 `hq/wip-*` |
| 停下但只在本地提交 | `/hq --stop --no-push` | 只做本地提交，不推送 |
| 立刻停，不等在跑的任务收尾 | `/hq --stop --now` | 不等在跑的子会话收尾，立即停掉它们，再走后面的校验、推送和汇报 |
| 停下后接着做 | `/hq --stay` | 台账和锁表都保留，从停下的地方继续 |

也可以直接用中文说：“出汇报”“出完工汇报”“安全停下”“收口并推送”“立刻停”。

### 按计划执行

`/hq-plan` 产出计划清单 `docs/plan/backlog.json` 后，`/hq --backlog` 按清单派发，任务做完回写状态：

```text
/hq --backlog                               # 第一个还有待办任务的版本
/hq --backlog R1                            # 执行版本 R1
/hq --backlog B-003,B-004                   # 只执行这两个任务（依赖的未完成任务一并纳入）
/hq --backlog docs/plan/backlog.json R2     # 指定清单路径和版本
/hq --stay --backlog R1                     # 常驻：做完 R1 等你说下一批
/hq --backlog R1 --assist codex             # 中低难度任务交给 codex
```

也可以直接说“执行 R1”。清单检查不过时不会执行，会建议你先运行 `/hq-plan` 补全。

## 阶段技能：从想法到上线

`/hq` 管“怎么把活干完”，阶段技能管“该做出什么”，跑在同一套引擎上（台账、选档、派发、审核、记录都一样）。整体设计和路线见 `docs/design-stages.md`。

```
/hq-research 给独立开发者用的记账 App      # 联网调研竞品（默认 10 家、3 家深挖），每条结论附来源
/hq-research --n 6 --deep 2 --market global
/hq-prd                                   # 结合想法、截图、调研报告写出或补全需求文档
/hq-prd --scope 账号 --ask                 # 只补“账号”模块；关键决策先问
/hq-design --platform ios --explore 3     # 设计规范 + 能从头点到尾的高保真原型；先出 3 个风格方向
/hq-arch --stack nextjs,postgres          # 架构设计和详细设计，带全景架构图和决策记录
/hq-plan                                  # 读需求、设计、技术文档和现有代码，产出版本计划和任务清单
/hq-plan --release MVP 一个人做，两周内上线
/hq --backlog R1                          # 按清单执行第一个版本（也可以直接说“执行 R1”）
/hq-blueprint 给独立开发者用的记账 App     # 一键：调研 → 需求 → 设计和架构（并行）→ 计划，跳过已完成的阶段
/hq-blueprint --until build --skip design  # 一直做到执行第一个版本；纯后端产品跳过设计
/hq-launch                                # 上线前按 46 项清单检查，给出能不能上线的结论
```

### 各阶段产出

| 技能 | 产物 | 要点 |
|---|---|---|
| `/hq-research` | `docs/research/competitors.md` | 竞品分直接、间接、替代方案三类，深挖的写定位、功能、定价、用户规模、用户评价、优势短板；最后是对比矩阵、定价对比、机会点和“对需求的建议”。每条事实标来源编号，文末来源表写链接和访问日期，推断单独标出。不能联网（含能搜索但打不开原文）时不凭模型记忆冒充调研，先补救：申请只放行竞品域名的专用环境，或交给你本地的会话；你明确接受时才加 `--offline`，报告会标明未核实。评审时研究员会抽查 5 条结论和来源是否一致 |
| `/hq-prd` | `docs/product/prd.md` | 目标用户、首版范围和“不做什么”、每个功能的用户故事、验收标准和全部界面状态、非功能需求、商业化、成功指标和埋点、上线必需项核对表（注册登录、找回密码、注销账号、隐私政策等 24 项，每项写包含、不做或不适用）、需求索引（`/hq-plan` 直接读）。没有调研报告时先做一次 5 家的竞品速览（不能联网时先补救，不悄悄跳过；`--no-research` 是你主动选择不调研）。已有需求文档时按上线标准补全，不删你写的内容；不是本格式的，原文件不动，另写一份。评审：设计、架构、测试，涉及账号、支付、个人信息时加安全 |
| `/hq-design` | `docs/design/` | 设计规范（设计变量、组件、交互、文案、可访问性）、页面与流程说明，以及一个能离线打开的高保真可点击原型。原型基于内置的起步套件：模拟登录和演示账号（新用户、老用户、付费、管理员等）、像真的模拟数据、每页的空、加载、错误、无权限、首次使用状态，主要流程（含注册登录）能从头点到尾，左下角工具条可切换页面、状态、账号。`prototype-check.py` 静态检查，`prototype-walk.mjs` 用 Playwright 逐页逐状态截图并把每条流程自动走一遍；再由设计角色看截图做视觉走查。默认风格简洁易懂又现代好看，并列出了要避免的“AI 风格”。评审：产品、开发、测试 |
| `/hq-arch` | `docs/tech/architecture.md`、`detailed-design.md`、`adr/` | 约束和质量属性、系统上下文、容器、组件、数据模型、关键流程时序、部署六类图（Mermaid，按 `skills/hq-arch/diagram-style.md` 的画法：一张图一层、节点不超过 15 个、子图画边界、连线写标签、统一配色）、模块职责和需求映射、非功能设计、技术选型和决策记录、风险与待验证（`/hq-plan` 会排成先行调研）。默认选成熟、托管、一个人维护得了的方案。评审：开发、安全、测试，有部署或成本约束时加运维 |
| `/hq-plan` | `docs/plan/roadmap.md`、`docs/plan/backlog.json` | roadmap 给人看：版本、范围、发布条件、依赖图、需求覆盖表；backlog 给 `/hq` 读：每个任务的依赖、负责的文件、验收标准、验证级别和按 5 维打分得到的预估档位。项目已有文档目录时沿用。等别人决定的任务（如待客户确认的范围变更）标 `hold`，`/hq` 不会派发；要真机、商店账号、支付测试账号、客户资料或人工核对的任务标 `needs_human`，AI 只准备脚本和检查清单，那一步交给你；要等外部就绪的写成里程碑（`milestones`、`ready_after`），关键路径会算上等待。评审：架构、开发、QA（没有需求文档时加产品） |
| `/hq-blueprint` | `docs/blueprint.md` | 一条命令把上面几个阶段串起来。先用 `stage-status.py` 看每个阶段的产物齐不齐、检查有没有错误、依据的上游是否已更新，只跑需要跑的；上游重跑后下游自动对齐。设计和架构并行。每个阶段结束都要过检查关卡，不过关就停在那里。需求阶段之后如果有商业模式、目标市场这类没定的大决定，停下来问你一次（`--no-pause` 不停）。最后写项目蓝图，汇总各阶段的产物、待你决定的事项和下一步 |
| `/hq-launch` | `docs/launch/checklist.md` | 产品完整性、质量、安全、隐私与合规、运维、运营与增长、商务、发布八个方面共 46 项。能用命令验证的实际去跑（全量测试、构建、依赖漏洞审计、密钥扫描），每项“通过”都要有证据，再由独立子会话抽查 5 条。结论按规则给出“可以上线 / 有条件上线 / 暂不上线”，列出阻塞问题和需要你确认的事项（备案、商店后台、真实支付这类只有你能看的）。缺少的材料会起草：运维手册、发布说明、上线运营计划、商店文案，以及隐私政策、用户协议、退款政策草稿（标明需法律专业人士审核，不构成法律意见）。它不部署、不发布 |

### 阶段技能的参数

每个参数都可以单独用，也可以组合；不带参数时按项目里已有的文档自动判断。

| 技能 | 参数 | 作用 | 例子 |
|---|---|---|---|
| `/hq-research` | `[产品描述]` | 要调研的产品；不写时读项目里的需求文档 | `/hq-research 给独立开发者用的记账 App` |
| | `--n <数量>` | 调研几家，默认 10，最多 20 | `/hq-research --n 6` |
| | `--deep <数量>` | 其中深挖几家，默认 3，最多 5 | `/hq-research --n 6 --deep 2` |
| | `--market <市场>` | `cn`、`global` 或具体地区 | `/hq-research --market 日本` |
| | `--offline` | 你明确接受不联网、只按模型知识写（报告标明未核实） | `/hq-research --offline` |
| `/hq-prd` | `[补充说明]` | 补充需求或限制 | `/hq-prd 首版只做 iOS，不做社交功能` |
| | `--from <文件或目录>` | 指定输入（想法文档、截图、旧需求），可写多次 | `/hq-prd --from docs/idea.md --from screenshots/` |
| | `--scope <模块>` | 只新写或补全一个模块 | `/hq-prd --scope 账号` |
| | `--no-research` | 没有调研报告也不做竞品速览（差异化和定价写成假设） | `/hq-prd --no-research` |
| | `--convert` | 已有需求文档不是本格式时，另写一份本格式的 | `/hq-prd --convert` |
| `/hq-design` | `--platform web\|ios\|android\|mini` | 目标平台（mini 是小程序） | `/hq-design --platform ios` |
| | `--explore N` | 先做 N 个风格方向，选定一个再铺开 | `/hq-design --explore 3` |
| | `--brand <文件或说明>` | 品牌素材：logo、主色、字体、已有设计稿 | `/hq-design --brand assets/brand.md` |
| | `--scope <模块或页面>` | 只新做或补全某个模块的页面 | `/hq-design --scope 支付` |
| | `--figma` | 连了 Figma 时把定稿截图推送到 Figma | `/hq-design --figma` |
| | `--convert` | 已有原型不是本格式时按本格式重做 | `/hq-design --convert` |
| `/hq-arch` | `--stack <偏好>` | 技术栈偏好 | `/hq-arch --stack nextjs,postgres` |
| | `--only arch\|detailed` | 只做架构设计，或只补详细设计 | `/hq-arch --only detailed` |
| | `--convert` | 已有技术设计不是本格式时按本格式重写 | `/hq-arch --convert` |
| `/hq-plan` | `--release <版本名>` | 只规划到这个版本 | `/hq-plan --release MVP` |
| | `--horizon <N>` | 规划几个版本 | `/hq-plan --horizon 3` |
| | `--import` | 强制把已有的外来格式计划导入成 `backlog.json` | `/hq-plan --import` |
| `/hq-blueprint` | `[产品描述]` | 一句想法；已有文档时可不写 | `/hq-blueprint 给独立开发者用的记账 App` |
| | `--until <阶段>` | 跑到哪个阶段为止：`research`、`prd`、`design`、`arch`、`plan`（默认）、`build`（接着执行第一个版本） | `/hq-blueprint --until build` |
| | `--from <阶段>` | 从这个阶段开始强制重跑，下游随之对齐 | `/hq-blueprint --from arch` |
| | `--skip <阶段,…>` | 跳过的阶段 | `/hq-blueprint --skip design,research` |
| | `--no-pause` | 需求阶段之后有待决定的大事也不停 | `/hq-blueprint --no-pause` |
| | 各阶段参数 | 原样转给对应阶段 | `/hq-blueprint --n 6 --platform web --stack nextjs,postgres --release MVP` |
| `/hq-launch` | `--release <版本>` | 检查哪个版本 | `/hq-launch --release R1` |
| | `--market <地区>` | 目标市场，决定合规项怎么查 | `/hq-launch --market cn` |
| | `--check-only` | 只检查，不起草材料 | `/hq-launch --check-only` |
| 所有阶段 | `--ask` | 写之前先把待你决定的事问一次（`/hq-launch` 除外） | `/hq-prd --ask` |
| | `--review-only` | 只评审已有产物，不改 | `/hq-arch --review-only` |
| | `--rounds N` | 评审最多几轮，默认 2，上限 3 | `/hq-prd --rounds 3` |
| | `--panel 角色,…` | 换评审角色。可选 `pm`、`designer`、`architect`、`engineer`、`qa`、`security`、`researcher`、`ops`、`legal`、`growth`、`business` | `/hq-prd --panel designer,architect,security` |

### 所有阶段共用的规则

- **评审**：多个角色并行评审，意见分阻塞、重要、次要三级；默认最多 2 轮，第 2 轮只核对阻塞和重要问题，到上限还没解决的交给你确认，不会无限来回。角色卡在 `skills/hq/references/roles/`。
- **决策**：按“合规与安全底线 > 用户价值与体验 > 商业可行 > 技术简单 > 成本”自己定。定价和商业模式、品牌命名、目标市场、法务风险这类改不回来的决定由你拍板，但不会卡住写作：先按推荐选项写，记成待决定事项，阶段结束时一次性问你（加 `--ask` 则写之前先问）；没决定前文档不能标为已批准。其他假设也一并列给你。
- **检查**：`skills/hq/scripts/backlog-check.py` 机械检查计划清单（编号唯一、依赖无环、档位和分数一致、P0 需求都有任务覆盖、没有任务依赖暂缓任务，并按外部里程碑算关键路径）；`skills/hq/scripts/doc-check.py prd|research|arch|launch` 检查需求文档、调研报告和架构文档（架构：每章的图齐全、节点数、统一配色、模块字段、需求都落到模块、ADR 格式；其余：字段齐全、界面状态写全、需求索引和正文一致、上线必需项每行有结论、引用的来源都在来源表里、每家竞品的来源数够）。
- **闭环**：`/hq` 执行时按当时的代码重新打分，记下计划预估的档位；`metrics.py` 报告“3e 计划预估档位 vs 实际”，`/hq-retro` 据此校准计划阶段的打分。
- **已有文档的项目**：项目里已经有需求、原型、技术设计、计划（别的工具生成的，或团队自己的格式）时，不会另起一套。`stage-status.py --discover` 先在全仓库找出这些文档，写成对应表 `hq-artifacts.json`；各阶段对外来格式的文档做**接管评审**：按完成标准判断内容，不看格式，编号照用。已冻结的文档只写修改提案交给你决定，没冻结的在原文件里按原结构补缺口。外来格式的计划由 `/hq-plan` 导入成 `backlog.json`，保留原编号，`/hq --backlog` 可以直接执行；原计划改了会提示重新导入。
- **不会被自动调用**：阶段技能很重，在 Claude Code 里设了 `disable-model-invocation`，只有输入命令才执行；其他宿主靠技能说明里的“仅在用户显式输入时使用”兜底。

## 自主执行与停止条件

- 明确区分 **Hard Stops**（下述四种情况，不可绕过）与**常规战术决策**（批间挑选/排序/拆合、外派 `rework` vs `reclaim`、非阻断 Medium/Low 分诊、测试失败排查重试、合入 `hq/integration` 与清理已合入 `hq/*` 分支、云端未配 `runs_persist` 默认按 `branch`、主动轮询控制）：常规战术决策禁止停下询问，直接执行并用 `record.py decision` 落盘 `.hq/decisions.jsonl`（台账含 `<!-- hq:decisions -->` 标记时自动渲染摘要，并随 `runs-persist.sh` 持久化）。
- 只有四种情况会停下来找你，问题攒齐一次问，每个附推荐选项，同时继续推进不受影响的工作：
  1. 需要密码、密钥、账号、付款，或需要你在界面上、在自己电脑上操作；
  2. 不可逆或影响外部的操作且没有事先授权：未经 PLAYBOOK 授权合入/推送默认分支 `main`、开 PR、强制推送、删除数据或非 `hq/*` 分支、生产部署、对外发布、修改权限/安全策略/CI 工作流、代签任何人工审核署名（如 `Human-Reviewed-By:`）、超出预算；
  3. 需求有歧义，调研后仍判断不了，且猜错的返工代价超过约 1 小时；
  4. 能力缺口影响交付质量或效率且当前会话补救不了（v0.12.0 起，见下），或触发连续真失败/发散型返工上限/超预算等安全刹车。
- **能力缺口不降级、不跳过**（v0.12.0 起，`skills/hq/references/blockers.md`）：侦察时给每个任务做能力预检（联网含“能打开原文”，只拿到搜索摘要不算；密钥、你电脑上的东西、账号或付费、工具、权限），用子任务实际会用的同一个工具验一次。有缺口时：当前会话能自助补救的（如云端会话新建只放行所需域名的专用环境、用表单提交密钥、连接你的电脑）直接发起审批；补救不了的，在计划通知和每次汇报的“能力缺口与需要你授权的事项”一节写清缺什么、影响哪个任务和结论、补救选项（推荐项第一，附代价和耗时），比如“专用环境（推荐）/ 本地会话交接 / 你同意后按降级做法写并标注未核实”。降级只在你明确选择后才做；子任务交 PARTIAL 或依据不足（如事实只来自搜索摘要）的产物不会流到下游。要在你电脑上做的事（已登录的浏览器、真机），生成一份本地会话交接提示词（`references/handoff-template.md`），做完推回同一分支，回来说“继续”。要买账号或权益时只告诉你买什么、为什么、价格和替代办法，绝不代买。操作被权限拒绝时不重试、不绕过，但会写清你可以怎么放行。
- 推送 `hq/*` 分支、合并到 `hq/integration` 默认自动；合入默认分支、开 PR 默认要问。

---

## 授权配置

写在项目的 `.hq/PLAYBOOK.md`“授权”区（第一次运行 `/hq` 时按模板 `skills/hq/references/playbook-template.md` 自动建好），一次设定、之后不再逐次询问：
```yaml
merge_default: ask        # ask | auto-if-gates-pass | hq：合入哪个分支
open_pr: ask              # ask | auto | never
budget_usd: 20            # 单次运行的花费上限，超出前停下来问
remote_concurrency: 4     # 远程子会话并发上限（默认 4）；只调并发，不影响档位
max_subtasks: 12          # 单批最多派多少个子任务（默认 12）
autonomy: auto            # auto | confirm-plan：confirm-plan 时计划要等你确认再派发
worker_clis: []           # 跨厂商 worker，可选 codex/claude/opencode/cursor/dsh/antigravity；默认空即关闭
runs_persist: off         # off | branch | commit：运行记录是否保存进仓库；云端没写时问一次
assist: …                 # 辅助执行者，见下一节；建议用命令配置
cost_weight: …            # 各计费方的额度成本，影响拿不准难度时往上选多少
```

直接编辑 `.hq/PLAYBOOK.md`，把对应的行改成下表里的写法即可（`assist` 例外，用[辅助执行者](#辅助执行者主模型主攻难点codex--kimi-承接中低难度)一节的命令写）。常见场景：

| 你想要 | 在 PLAYBOOK 里写 |
|---|---|
| 质量门槛都通过就自动合入默认分支 | `merge_default: auto-if-gates-pass` |
| 由主会话决定合到哪个分支（含 `main`），不开 PR | `merge_default: hq`<br>`open_pr: never` |
| 合入后自动开 PR | `open_pr: auto` |
| 单次运行最多花 20 美元，超出前停下来问 | `budget_usd: 20` |
| 计划先给我确认再派发 | `autonomy: confirm-plan` |
| 云端多开几个子会话 | `remote_concurrency: 8` |
| 按计划清单整版推进，单批多派一些任务 | `max_subtasks: 20` |
| 允许用 codex、claude 的 CLI 当 worker | `worker_clis: [codex, claude]` |
| 检查优先走 GitHub Actions，而不是本地脚本 | `ci:`<br>`  prefer: github` |
| 云端会话也能跨会话复盘 | `runs_persist: branch` |
| 大批量分片：每片约 30 分钟，掉队自动再拆 | `scale_out:`<br>`  target_shard_min: 30`<br>`  auto_resplit: true` |
| 改了共享组件和状态管理就让子会话跑全量测试 | `scale_out:`<br>`  shared_foundation: ["src/components/common/**", "src/store/**"]` |
| 本项目默认开联邦模式（F 通道） | `federated:`<br>`  enabled: true` |
| 外部会话自审通过后直推目标分支（不经 HQ 合入） | `federated:`<br>`  push_policy: direct` |
| `package-lock.json`、迁移目录同一时刻只能一个会话改 | `federated:`<br>`  convergent_files: ["package-lock.json", "migrations/"]` |
| 常驻模式批间自动规划并派发下一批 | `standing:`<br>`  auto_continue: true` |
| 无被动通知宿主自动启用短切片 `coord.py wait` 轮询 | `federated:`<br>`  auto_watch: auto` |
| 取消自动接力累计个数硬上限（仍受预算/连续真失败/暂停兜底） | `federated:`<br>`  relay_max_total: 0` |

缩进的行写在同名区块下面（如 `ci:`、`scale_out:`、`federated:`），模板里这些区块已经有了，只改对应的那一行。

## 辅助执行者：主模型主攻难点，Codex / Kimi 承接中低难度

默认关闭。大目标拆成很多子任务时，可以让主宿主只做难的、重要的任务，把需求明确的中低难度任务交给更便宜的模型，再由主宿主审核，以节省主宿主额度、增加并行度。**主宿主就是运行 hq 的那个宿主和模型**（Claude Code、Codex、dsh 等都可以），不一定是 Claude。

### 怎么工作

- **怎么分**（`skills/hq/calibration.md` 规则 10）：只有档位 ≤ `max_tier`（默认 T2）、风险低、需求明确、一条命令就能验证对错、且不是共享接口这类前置任务的，才交给辅助；high/e2e 级、架构、安全、数据、并发、迁移、根因不明的问题和所有审核都留给主宿主，T3、T4 默认也留给主宿主（`max_tier` 设到 T3 或 T4 时才交出去）。
- **怎么审**：辅助的产出一律由主宿主审核，不按“审核降一档”的规则降档；改动超过约 150 行另派独立审核；辅助做的 T3、T4 不论行数都另派独立审核。
- **失败怎么办**：辅助失败一次，就由主宿主高一档从它的分支接手；T3、T4 失败或卡住时由主宿主按自己的映射接手，不在辅助里重试。辅助**不可用**（CLI 起不来、未登录、限流、缺密钥）立即停用；**连续失败 2 次**或累计失败达到 `max_failures`（默认 2）也停用。所有辅助都停用后，本次剩余任务**全部由主宿主自己做**，不会停下来问你，只在汇报里说明一次。
- **效果看数据**：task 记录多了 `assist` 字段，`metrics.py` 报告的“3d 辅助执行者 vs 主宿主”按档位对比一次通过率和回收率，`/hq-retro` 据此建议调低 `max_tier` 或停用某个辅助。
- **注意**：辅助走 W 通道，在本机（或云端容器）里运行，占本地 CPU 和内存；云端会话里要装好 CLI、放行接口主机、配好密钥，否则自动全部留给主宿主。外部模型失败重来会吃掉省下的额度，所以拿不准难度的任务不会交出去。

### 能配什么

| 项 | 说明 |
|---|---|
| 平台（profile） | `codex`（装了 codex CLI 就能用，模型自动读取）；`kimi` 可以用原生 Kimi Code CLI（`kimi login` 登录、需 Kimi Code 订阅；没有沙箱），也可以经 `claude` CLI 接 Anthropic 兼容接口、要 `env_file`（见 `skills/hq/references/hosts/kimi.md`）；也可以用 `opencode`、`cursor`、`dsh` CLI，或 `antigravity`（Antigravity CLI `agy`，已实机运行，见 `skills/hq/references/hosts/antigravity.md`）。多个按顺序优先，前一个停用后用下一个 |
| 档位 | 默认只有 **T0–T2** 交给辅助（`max_tier` 默认 T2）；明确设 `max_tier: T3` 或 `T4`（`--assist-max T3|T4`）时到该档的任务也交出去，产出必审。所有审核**始终由主宿主做**，用主宿主自己的映射（Claude Code 为 haiku/sonnet/opus，见 `skills/hq/references/hosts/claude-code.md` 第 3 节） |
| 每档模型、思考深度 | 每个 profile 的 `models`、`effort` 按 T0、T1、T2（开了 T3、T4 再加到该档）分别填；codex 可以不填，按本机模型目录自动推荐（T3、T4 推荐强模型）；其他 CLI 开了 T3/T4 必须填到该档的模型；思考深度没填时按档位和模型由 `scripts/tier_effort.py` 推荐（如 gpt-6.2-sol 的 T1 medium、T2 xhigh，gpt-6.3-astra 的 T3 high） |
| 和宿主的关系 | 配置不分宿主：在 Claude Code 里运行就用这份名单；在 Codex 里运行时 `codex` 和主宿主相同，自动跳过，用名单里的下一个（如 kimi） |
| 生效顺序 | 用户级 `~/.hq/config.yaml`（所有项目）< 项目 `.hq/PLAYBOOK.md` 的 `assist`（只这个项目）< 本次 `/hq --assist …` 参数，**逐项**覆盖：项目里只改 T2 的模型，其余照用用户级 |

### 只用一次

```
/hq --assist codex,kimi <目标>            # 本次运行，按顺序优先
/hq --assist kimi --assist-max T1 <目标>  # 只把 T0–T1 交出去
/hq --assist codex --assist-max T3 <目标> # T3 也交出去（产出必审）
/hq --assist codex --assist-max T4 <目标> # T3、T4 都交出去（产出必审）
/hq --assist off <目标>                   # 本次关闭
```

### 配一次，一直生效

**场景 1：给所有项目统一配置（全局）**。在任意一个装了 hq 的项目里打开会话，输入：
```
/hq --assist codex --save
```
只保存、不开始运行：写进 `~/.hq/config.yaml`，codex 各档模型按本机 `codex debug models` 推荐填好，然后列出每档的模型和思考深度。想自己指定某几档：
```
/hq --assist codex --assist-models T0=gpt-6-luna,T1=gpt-6.2-sol,T2=gpt-6.2-astra --assist-effort T2=high --save
```
加 Kimi 作为第二个辅助（原生 Kimi Code CLI，先 `kimi login`；经 claude CLI 的接法见下面“各辅助模型的完整示例”）：
```
/hq --assist kimi --assist-models T0=kimi-code/k3.1-pro,T1=kimi-code/k3.1-pro,T2=kimi-code/k3.1-pro --save
/hq --assist codex,kimi --save
```
让辅助也承接 T3 或 T4（默认只到 T2；T3、T4 的产出一律另派独立审核，失败由主宿主接手）：
```
/hq --assist codex --assist-max T3 --assist-models T3=gpt-6.2-sol --assist-effort T3=xhigh --save
/hq --assist codex --assist-max T4 --assist-models T3=gpt-6.2-sol,T4=gpt-6.2-astra --assist-effort T3=xhigh,T4=xhigh --save
```
项目 PLAYBOOK 里自己写过 `max_tier` 的，项目值优先，`/hq --assist-show` 会提醒；v0.15.0 之前模板自带、没改过的那行 `max_tier: T2` 视为没写。

也可以直接用中文说，例如“以后辅助都用 codex，T2 用 gpt-6.2-astra、思考 high，全局保存”。

**场景 2：只给某个项目配置**。在那个项目里打开会话，把 `--save` 换成 `--save-project`，写进该项目的 `.hq/PLAYBOOK.md`，只覆盖你写的那几项：
```
/hq --assist codex --assist-max T1 --save-project                    # 本项目只把 T0–T1 交出去
/hq --assist codex --assist-models T2=gpt-6.2-astra --save-project   # 本项目 T2 换个模型，其余沿用全局
/hq --assist off --save-project                                      # 本项目关闭辅助
```

**查看和校验**：`/hq --assist-show` 列出当前项目实际生效的名单、每档模型和思考深度、每项来自哪一层，并校验模型是否还在 codex 的模型目录里、思考深度是否支持、`env_file` 权限。

### 不进会话，用终端配置

命令和会话里一一对应（`set --scope user` = `--save`，`set --scope project --project <项目路径>` = `--save-project`）。脚本在 hq 技能目录的 `scripts/assist-config.py`，先找到它：
```bash
S=$(find ~/.claude/skills ~/.claude/plugins ~/.agents/skills "$PWD/.claude/skills" -path '*hq/scripts/assist-config.py' 2>/dev/null | head -1); echo "$S"
```

| 命令 | 作用 |
|---|---|
| `python3 "$S" models` | 本机 codex 可用的模型、支持的思考深度、下线时间 |
| `python3 "$S" suggest` | 推荐的 T0–T4 映射 |
| `python3 "$S" set --scope user --use codex --auto-models` | 全局启用 codex，模型按推荐填 |
| `python3 "$S" set --scope user --profile codex --models T2=gpt-6.2-astra --effort T2=high` | 全局改某一档 |
| `python3 "$S" set --scope project --project ~/code/my-app --max-tier T1` | 只改指定项目 |
| `python3 "$S" set --scope user --max-tier T3 --profile codex --models T3=gpt-6.2-sol --effort T3=xhigh` | 全局让辅助承接 T3（`--max-tier T4` 则到 T4） |
| `python3 "$S" show --project ~/code/my-app` | 该项目生效的设置和来源 |
| `python3 "$S" check --project ~/code/my-app` | 校验模型、思考深度和 `env_file` |

**注意**
- 读取全局配置要求项目里的 hq 是 v0.10.5 或更新。按项目装的（`.claude/skills/hq`）旧副本不认 `~/.hq/config.yaml`，先在项目里升级：`./install.sh --update --scope project --project-dir <项目路径>`。
- codex 的推荐是按模型说明里的关键词推断的（模型目录里没有价格字段），保存后看一眼 `show` 的结果，不合适就用 `--assist-models` 改那一档。`--auto-models` 不会覆盖你填过的档位和思考深度；项目级只补用户级也没填的。
- 配置里只写 `env_file` 的路径，密钥只放在那个文件里；脚本不会读出或打印它的内容。
- Kimi 有两种接法：原生 Kimi Code CLI（`--cli kimi`，配置最少，但没有沙箱、不支持只读，每个项目第一次用要你同意并授权一次）；或经 `claude` CLI 接它的 Anthropic 兼容接口，`cli-worker.sh --env-file` 只把接口地址和密钥注入这个 worker 进程，值不写进日志。

### 各辅助模型的完整示例

下面每个例子都可以直接复制，把模型名换成你账户里实际可用的就行。约定：

- 会话命令里的 `--save` 写进用户级 `~/.hq/config.yaml`（所有项目生效）；换成 `--save-project` 只写进当前项目的 `.hq/PLAYBOOK.md`。
- 终端命令先按上一节找到 `$S`（`assist-config.py` 的路径）；`--scope user` 对应 `--save`，`--scope project --project <项目路径>` 对应 `--save-project`。
- 每个例子只把这一个辅助设为名单（`use`）；想同时用几个，见本节最后的“组合使用”。
- 只配到 T2（默认）。想交出 T3、T4，再加 `--assist-max T3|T4` 和对应档位的模型（例子见上面“配一次，一直生效”）。
- 保存后用 `/hq --assist-show`（或 `python3 "$S" check`）确认生效的模型、思考深度和来源。
- 辅助执行者不需要在 `worker_clis` 里列出。

#### Codex

前提：装好并登录 `codex` CLI（`codex login`）。模型可以不填，按本机 `codex debug models` 自动推荐；用 `python3 "$S" models` 看可用模型和支持的思考深度。思考深度可填 `low`、`medium`、`high`、`xhigh`、`max`，以及 Codex 的两个客户端模式 `ultra`（最高推理 + 自动分派子任务）和 `persistent`（长任务持续工作）；以该模型在目录里列出的为准，`max`、`ultra`、`persistent` 只在你确实需要时用。

```
/hq --assist codex --save
/hq --assist codex --assist-models T0=gpt-6-luna,T1=gpt-6.2-sol,T2=gpt-6.2-sol --assist-effort T0=medium,T1=medium,T2=xhigh --save
```
```bash
python3 "$S" set --scope user --use codex --profile codex --models T0=gpt-6-luna,T1=gpt-6.2-sol,T2=gpt-6.2-sol --effort T0=medium,T1=medium,T2=xhigh
```
```yaml
assist:
  use: [codex]
  profiles:
    codex:
      models: {T0: gpt-6-luna, T1: gpt-6.2-sol, T2: gpt-6.2-sol}
      effort: {T0: medium, T1: medium, T2: xhigh}
```

#### Claude（Claude Code CLI）

适合主宿主是 Codex、dsh 等其他工具时，把中低难度任务交给 Claude。前提：装好并登录 `claude` CLI。模型可用别名 `haiku`、`sonnet`、`opus`。在 Claude Code 里运行 hq 时它和主宿主相同，会自动跳过。

```
/hq --assist claude --assist-models T0=haiku,T1=sonnet,T2=opus --assist-effort T0=low,T1=low,T2=low --save
```
```bash
python3 "$S" set --scope user --use claude --profile claude --models T0=haiku,T1=sonnet,T2=opus --effort T0=low,T1=low,T2=low
```
```yaml
assist:
  use: [claude]
  profiles:
    claude:
      models: {T0: haiku, T1: sonnet, T2: opus}
      effort: {T0: low, T1: low, T2: low}
```

#### Kimi

两种接法，选一种（详见 `skills/hq/references/hosts/kimi.md`）。

**接法一：原生 Kimi Code CLI**。CLI 行为已实机核实（kimi 2.7.3）；Kimi 模型需要账号有 Kimi Code 订阅（实测账号没有订阅，返回 403，模型本身待确认）。前提：装好 Kimi Code CLI 并 `kimi login`。模型名是 `~/.kimi-code/config.toml` 里的别名（`grep '^\[models' ~/.kimi-code/config.toml` 查看）。注意：**没有沙箱**，打印模式自动放行全部文件、命令和网络，不能交只读任务；命令行不支持思考深度，按模型默认深度跑，不用填 effort。

```
/hq --assist kimi --assist-models T0=kimi-code/k3.1-pro,T1=kimi-code/k3.1-pro,T2=kimi-code/k3.1-pro --save
```
```bash
python3 "$S" set --scope user --use kimi --profile kimi --models T0=kimi-code/k3.1-pro,T1=kimi-code/k3.1-pro,T2=kimi-code/k3.1-pro
```
```yaml
assist:
  use: [kimi]
  profiles:
    kimi:
      models: {T0: kimi-code/k3.1-pro, T1: kimi-code/k3.1-pro, T2: kimi-code/k3.1-pro}
```

**接法二：经 claude CLI 接 Anthropic 兼容接口**（按量计费的 Moonshot API Key）。**只按公开资料整理，未实机运行**；接口地址和模型名以 Moonshot 控制台为准。先建好权限 600 的密钥文件：

```bash
mkdir -p ~/.hq/env
cat > ~/.hq/env/kimi.env <<'ENV'
ANTHROPIC_BASE_URL=https://api.moonshot.cn/anthropic
ANTHROPIC_AUTH_TOKEN=<你的 Moonshot API Key>
ENV
chmod 600 ~/.hq/env/kimi.env
```
```
/hq --assist kimi --assist-cli claude --assist-env-file ~/.hq/env/kimi.env --assist-models T0=<Kimi 模型>,T1=<Kimi 模型>,T2=<Kimi 模型> --save
```
```bash
python3 "$S" set --scope user --use kimi --profile kimi --cli claude --env-file ~/.hq/env/kimi.env --models T0=<Kimi 模型>,T1=<Kimi 模型>,T2=<Kimi 模型>
```
```yaml
assist:
  use: [kimi]
  profiles:
    kimi:
      cli: claude
      env_file: ~/.hq/env/kimi.env
      models: {T0: <Kimi 模型>, T1: <Kimi 模型>, T2: <Kimi 模型>}
```

从接法二换到接法一：`python3 "$S" set --scope user --profile kimi --cli kimi --models …` 再保存一次（`env_file` 留着不影响原生 CLI）。

#### DeepSeek（dsh，DeepSeek Harness）

前提：装好 DeepSeek Harness。桌面版不把 `dsh` 放进 PATH 时，后端会自动找 app 自带的 CLI（也可设 `HQ_DSH_BIN`）。不给 `env_file` 时用桌面端保存的密钥；想让辅助单独计费，就建一个只含 `DEEPSEEK_API_KEY=<密钥>`、权限 600 的文件，用 `--assist-env-file` 指定。dsh 的思考深度只有 `off`/`low`/`high`/`max`（`medium` 按 `high` 跑）。模型名以 dsh 的 `list_subagent_models` 为准，`<provider>/<model>` 或只写模型名都可以。

```
/hq --assist dsh --assist-models T0=deepseek-flash,T1=deepseek-flash,T2=deepseek-flash --assist-effort T0=low,T1=high,T2=high --save
```
```bash
python3 "$S" set --scope user --use dsh --profile dsh --models T0=deepseek-flash,T1=deepseek-flash,T2=deepseek-flash --effort T0=low,T1=high,T2=high
```
```yaml
assist:
  use: [dsh]
  profiles:
    dsh:
      models: {T0: deepseek-flash, T1: deepseek-flash, T2: deepseek-flash}
      effort: {T0: low, T1: high, T2: high}
      # env_file: ~/.hq/env/deepseek.env   # 可选：只含 DEEPSEEK_API_KEY，权限 600
```

#### OpenCode

前提：装好 `opencode` 并配好提供方（`opencode auth login`）。模型写 `<provider>/<model>`，用 `opencode models` 查；下面的免费模型只是示例。思考深度会拼成 `#<variant>`，**不是每个模型都有 low/medium/high**，不确定就不填 effort，或直接把 `#<variant>` 写在模型名里。注意：OpenCode 没有“只限工作区”的沙箱，`workspace-write` 也会放开 shell（未实机运行）。

```
/hq --assist opencode --assist-models T0=opencode/deepseek-v4.1-flash-free,T1=opencode/deepseek-v4.1-flash-free,T2=opencode/big-pickle --save
```
```bash
python3 "$S" set --scope user --use opencode --profile opencode --models T0=opencode/deepseek-v4.1-flash-free,T1=opencode/deepseek-v4.1-flash-free,T2=opencode/big-pickle
```
```yaml
assist:
  use: [opencode]
  profiles:
    opencode:
      models: {T0: opencode/deepseek-v4.1-flash-free, T1: opencode/deepseek-v4.1-flash-free, T2: opencode/big-pickle}
```

#### Cursor（cursor-agent）

**按官方参数页写成，未实机运行**。前提：装好 `cursor-agent` 并登录（或设 `CURSOR_API_KEY`），团队管理员没有禁用无界面模式。命令行不支持思考深度，档位只能靠模型区分；模型名以你的 Cursor 账户可用的为准。`workspace-write` 会放开 shell。

```
/hq --assist cursor --assist-models T0=<小模型>,T1=<中档模型>,T2=<中档模型> --save
```
```bash
python3 "$S" set --scope user --use cursor --profile cursor --models T0=<小模型>,T1=<中档模型>,T2=<中档模型>
```
```yaml
assist:
  use: [cursor]
  profiles:
    cursor:
      models: {T0: <小模型>, T1: <中档模型>, T2: <中档模型>}
```

#### Antigravity（agy）

已实机运行（agy 1.5.27；思考深度在 1.5.30 上复核）。前提：装好并登录 Antigravity CLI，`agy models` 能列出模型（`agy` 不在 PATH 时设 `HQ_AGY_BIN`；付费账号会列出 `gemini-helium-*`、`gemini-4-hydrogen-*`、`gemini-4-carbon-*`、`gemini-4-neon-*`、`claude-sonnet-5-5-*`、`claude-opus-5-5-*` 等多个模型族）。多数模型名自带思考深度后缀（`-low`、`-medium`、`-high`、`-xhigh`），这时不要再填 effort；也可以写不带后缀的名字（如 `gemini-helium`）再填 effort。各模型族能用的思考深度（agy 1.5.30 实测，helium 为 1.6.1）：helium、hydrogen、neon 为 low–xhigh；carbon、claude-opus、claude-sonnet 为 low–high；`gemini-pro-orchestrator*` 不能设；都没有 `none` 和 `max`。填了模型族没有的档位会被拒绝启动，不就近换档。后端会自动传 `--new-project` 隔离当前 worktree 并在退出/stop 后清理临时项目 JSON。workspace-write 沙箱不联网，需要联网的任务不要交给它；服务端忙时会报 503，hq 会停用它、把剩下的任务交回主宿主。详见 `skills/hq/references/hosts/antigravity.md`。

```
/hq --assist antigravity --assist-models T0=gemini-helium-medium,T1=gemini-helium-high,T2=gemini-helium-xhigh --save
```
```bash
python3 "$S" set --scope user --use antigravity --profile antigravity --models T0=gemini-helium-medium,T1=gemini-helium-high,T2=gemini-helium-xhigh
```
```yaml
assist:
  use: [antigravity]
  profiles:
    antigravity:
      models: {T0: gemini-helium-medium, T1: gemini-helium-high, T2: gemini-helium-xhigh}
```
不带后缀、用 effort 指定思考深度的写法（效果和上面相同，T3 再交出去时用 Neon）：
```
/hq --assist antigravity --assist-max T3 --assist-models T0=gemini-helium,T1=gemini-helium,T2=gemini-helium,T3=gemini-4-neon --assist-effort T0=medium,T1=high,T2=xhigh,T3=xhigh --save
```

#### 组合使用

先按上面各例分别保存每个 profile，再设名单顺序：排在前面的优先，前一个停用后用下一个；和主宿主相同的会自动跳过。

```
/hq --assist codex,antigravity,kimi --save
```
```bash
python3 "$S" set --scope user --use codex,antigravity,kimi
```

保存后的 `~/.hq/config.yaml` 大致如下（也可以照这个样子手写，`profiles` 里只留你用的）：

```yaml
assist:
  use: [codex, antigravity, kimi]
  max_tier: T2            # 可选 T0–T4，默认 T2；T3、T4 要明确设置
  max_failures: 2         # 累计失败几次停用
  profiles:
    codex:
      models: {T0: gpt-6-luna, T1: gpt-6.2-sol, T2: gpt-6.2-sol}
      effort: {T0: medium, T1: medium, T2: xhigh}
    antigravity:
      models: {T0: gemini-helium-medium, T1: gemini-helium-high, T2: gemini-helium-xhigh}
    kimi:                 # 原生 Kimi Code CLI；经 claude CLI 时加 cli: claude 和 env_file
      models: {T0: kimi-code/k3.1-pro, T1: kimi-code/k3.1-pro, T2: kimi-code/k3.1-pro}
```

## 跨模型外部任务包：一个主会话，任意模型并行干活

本机内存和 CPU 撑不住太多本地会话；云端会话只能用自己的模型，调不了别家的 agent；单个模型的额度也有限。`/hq --pack` 让任何模型当主会话时，一条命令拉出一批可以并行的任务，由你手动发给任意模型的会话去做：

```text
/hq --pack                     # 默认最多 5 个包，模型用当前会话的模型
/hq --pack --model codex,antigravity <目标>   # 推荐：写你能用的平台，每个包按难度选出模型和思考深度
/hq --pack 3 --model auto      # 3 个包，按难度逐包推荐模型（可以跨厂商）
```

| 参数 | 作用 | 例子 |
|---|---|---|
| `N` | 最多几个包，默认 `min(5, 能零冲突并行的就绪任务数)`；正在做的和预留的包也计入 | `/hq --pack 3` |
| `--model <平台名,…>` | **推荐写法**。可写 `claude`、`codex`、`antigravity`、`deepseek`、`kimi`，一个或多个；每个包按难度给出首选模型和思考深度，其他平台列为备选 | `/hq --pack --model codex`<br>`/hq --pack --model codex,antigravity` |
| `--model auto` | 按难度逐包推荐模型，可以跨厂商 | `/hq --pack --model auto` |
| `--model <模型名>` | 进阶：所有包锁定同一个模型，只在你想指定型号时用。简单任务可能浪费，难任务它不够强时标 ⚠、不降档；型号会随版本过时。Cursor、OpenCode 没有固定映射，要用这种写法 | `/hq --pack --model <模型名>` |
| `--push branch` | 执行端推到 `hq/<会话ID>`，由 HQ 审核合入（默认） | `/hq --pack --push branch` |
| `--push direct` | 执行端自审、本地校验通过后 rebase 直推目标分支 | `/hq --pack 2 --push direct` |
| `--sop lite` | 一个会话一个 worktree 的精简流程，提示词由脚本生成（默认） | `/hq --pack --sop lite` |
| `--sop full` | 执行端在一个会话里再拆 4–6 路的完整流程（如 Antigravity 远程容器） | `/hq --pack 2 --sop full` |
| `[目标]` | 先规划这个目标再打包；不写时取就绪队列、待办池或计划清单 | `/hq --pack 4 给 api 加导出 CSV 和权限校验` |

**一次完整的流程**（以 2 个包为例）：

1. 在主会话（HQ）输入：`/hq --pack 2 --model codex,antigravity`。每个包显示包头（档位、推荐模型和思考深度、备选、该执行端怎么设思考深度、预计用时），下面是“启动提示词”和“开工报备”两段。
2. 打开执行端的新会话（任意模型、任意机器，同一个 git 仓库），按包头设好模型和思考深度，粘贴 S1 的启动提示词。S2 同样发给另一个会话。
3. 执行端开工后，把它的【HQ 开工报备】贴回 HQ（自动当作 `/hq --lock`）。
4. 执行端完工输出【HQ 同步汇报卡片】，贴回 HQ（自动当作 `/hq --sync`）：HQ 拉取分支、检查没有越界、审核合入、释放写锁，并自动给出下一批包。
5. 某个包不做了，或执行端中途放弃：`/hq --unlock S2`，或把执行端输出的【HQ 释放锁报备】贴回 HQ。
6. 换一个会话当 HQ：`/hq --handoff`，把输出的接班提示词发给新会话。

**常驻的联邦模式**：一直由同一个 HQ 派包、收卡片、接力，用 `/hq --stay --fed`；要按计划清单推进就用 `/hq --stay --fed --backlog R1`。

不进会话时，也可以在终端用计划文件重新生成提示词（先找到脚本目录 `$D`）：
```bash
D=$(dirname "$(find ~/.claude/skills ~/.claude/plugins ~/.agents/skills "$PWD/.claude/skills" -path '*hq/scripts/federated-locks.py' 2>/dev/null | head -1)"); echo "$D"
python3 "$D/federated-locks.py" render-prompt --file .hq/federated-locks.json --plan .hq/packs/<pack_id>/plan.json --out-dir .hq/packs/<pack_id> --markdown
```

每个包显示档位、推荐的模型和思考深度、预计用时，下面是两段可以直接复制的文字：
1. **启动提示词**：发给任意模型的新会话。它由脚本按固定模板生成，不含任何模型名、厂商名或某个工具专有的命令，换模型也能直接用；推荐的模型和思考深度只写在包头，发之前在执行端界面里设好。提示词完全自包含：执行端不需要装 hq，自己在同一个 git 仓库里开 worktree，只改分到的文件，验证后推到 `hq/<会话ID>` 分支（不直推主分支），最后输出【HQ 同步汇报卡片】。
2. **开工报备**：执行端开始干活后贴回主会话，主会话登记写锁。

执行端完工后，把同步卡片贴回主会话：主会话检查改动没有越界、审核、合并、更新状态，再补上下一个包。档位只看任务难度，不因为包多就降档；指定的模型弱于任务需要时会标 ⚠ 提醒。包也保存在 `.hq/packs/` 里，提示词太长时直接打开文件复制。没开工的包会预留它的文件范围（默认 24 小时），下次打包不会和它重叠；不打算做的用 `/hq --unlock <会话ID>` 撤销。完整协议见 `skills/hq/references/federated-sessions.md` 第 0 节。

### 自动派发和回收

贴提示词、贴卡片这两步可以换成同一仓库里的一条协同分支（`hq/dispatch`，只存任务和状态，永不合并）：HQ 往上发布，你本机的一个小脚本去启动云端会话，执行端把结果写回来。

1. 在主会话：`/hq --pack 3 --model antigravity --publish`。
2. 在你本机的仓库目录里打开终端运行（`$D` 同上）。可用 `--preflight` 先做只读预检，或用一条交互命令完成仓库授权、引导官方 CLI 目录信任（脚本绝不修改 `settings.json` 或代点信任框）并原地进入常驻派发：
   ```bash
   python3 "$D/dispatch.py" --setup --watch
   ```
   （Antigravity 在 `agy 1.6.7` macOS 实测本地与 `--remote-agent` 均不继承父目录信任，每个仓库目录需各自信任一次。）
3. 回到主会话：`/hq --sync` 收结果，检查越界、审核、合入，和贴卡片时一样。随时用 `/hq --sync --status` 看全部任务；终端里是 `python3 "$D/coord.py" status`。无被动通知宿主可用 `/hq --watch`（或 `federated.auto_watch: auto`）挂短切片后台 `coord.py wait --timeout <分钟> --wake-on actionable --check-pending`（本机默认 15、云端默认 8），含按累计时长触发的空转停止护栏（超时 JSON 自带 `counts`/`active`/`max_silent_min`/`paused`）。审核不过先退回，最多两次；第 2 次返工仍不过，或超过预计 2 倍且 1 小时没推代码，由主会话收回自己接着做。未达返工上限的正常冷审返工不计入连续真失败刹车；`relay_max_total: 0` 表示不设硬性累计个数上限。

主会话就开在你本机时，第 2、3 步可以并成一条命令：`python3 "$D/dispatch.py" --plan <计划.json>`，它发布、派发，等每个任务都有结果再退出。

常用场景（可直接复制）：

```bash
# 只读预检授权、CLI 和目录信任
python3 "$D/dispatch.py" --preflight

# 新仓库一键授权 + 目录信任引导 + 原地常驻（幂等，已初始化直接进 --watch）
python3 "$D/dispatch.py" --setup --watch --only antigravity

# 调高总并发、各平台并发与单进程累计启动上限（默认 --max 3、--limit 20）
python3 "$D/dispatch.py" --watch --only antigravity,claude --max 5 --max-platform antigravity=3,claude=2 --limit 50

# 允许本机执行并限制本机并发（同时跑云端 + must_local 任务）
python3 "$D/dispatch.py" --watch --allow-local --max-local 2

# 强制本批全部在本机执行
python3 "$D/dispatch.py" --watch --where local --allow-local --max-local 2

# 仅演练不启动 / 只派一轮开工即断开
python3 "$D/dispatch.py" --dry-run
python3 "$D/dispatch.py" --once --only antigravity --detach

# 云端启动失败后改到本机重试单个任务
python3 "$D/dispatch.py" --where local --allow-local --task <会话ID> --retry <会话ID>

# 只派指定批次 / 查看状态 / 紧急停止与恢复
python3 "$D/dispatch.py" --watch --pack <批次ID>
python3 "$D/dispatch.py" --status
python3 "$D/dispatch.py" --stop
python3 "$D/dispatch.py" --resume
```

在会话里直接调用（可直接复制，适合已初始化仓库或只读检查/启停）：

```text
/hq --dispatch --preflight                                                      # 只读预检（缺授权/信任时会输出唯一一条终端命令）
/hq --dispatch --status                                                         # 查看本机派发器与协同分支状态
/hq --dispatch --dry-run                                                        # 只读演练：看会派什么、用什么命令
/hq --dispatch --once --only antigravity --detach                               # 派一轮且开工即断开
/hq --dispatch --watch --only antigravity --max 5 --limit 50 --allow-local      # 常驻派发并自定义并发/上限/允许本机
/hq --dispatch --watch --where local --allow-local --max-local 2                # 强制本批全部在本机执行
/hq --dispatch --where local --allow-local --task <会话ID> --retry <会话ID>     # 云端失败后改到本机重试单个任务
/hq --dispatch --stop                                                           # 立即停止继续派发并写协同分支暂停标记
/hq --dispatch --resume                                                         # 解除本机停止与远程暂停标记
```

> 注：`--setup` 与首次 `--authorize` 强校验真实终端（TTY），需在终端运行（会话内先跑 `/hq --dispatch --preflight` 会直接打印那条终端命令）；长时间 `--watch` 也更推荐放在独立终端里，方便看实时日志和按 `Ctrl-C` 退出。

- 任务的状态只从 GitHub 上读，不经过派发器：你的电脑断电断网，云端主会话照样知道云端任务做到哪、做完没有。状态里会写第几步、多久没消息，并标出疑似中断、疑似卡住、电脑可能离线、没有派发器来取，每种都写下一步怎么办。只提示，不自动重派。
- 主会话能自己定时检查：Codex、Claude 云端主会话实测到点会自己醒。Antigravity 云端 `create_trigger` 实测没醒；2027-01-01 实测（样本 `n=1`）Antigravity 云端非 daemon 后台命令结束可自动唤醒，但存在约 10 分钟硬上限（精确 600s），故云端默认 `--timeout 8` 并在遇退出码 `-1`/空输出时补查状态且自适应缩片；本机形态 B 无 10 分钟上限，默认 `--timeout 15`（真实任务交付闭环与长休眠未实机运行）；否则回来发一句 `/hq --sync --status` 就能看到。
- 同一份结果只会有一个会话在验收和合入，另一个会看到“另一个会话正在处理”。

- 任务和主会话用同一个模型也能派：在 Codex 里用 `--model codex`，在 Antigravity 里用 `--model antigravity`，每个任务各开一个云端会话，不占主会话的机器。
- 有结果时，派发器会叫醒主会话去收（Codex 云端和本机、Claude 云端）；Antigravity 主会话自己在后台等。不想要就在 PLAYBOOK 写 `dispatch_notify: false`。
- 任务在哪跑只看命令，不看难度。`--where auto`（默认）走平台的云端，`--where local` 整批在你本机跑。计划里标明必须本地的任务（`must_local`，写明原因）总在你本机跑。
- 云端用不了时，任务停下并写明原因，不会自动改到你本机；派发器会打印改到本机的命令，用不用由你定。
- 模型和思考深度必须能准确指定，否则拒绝派发。Antigravity、Claude Code、Codex（0.180.0 或更新）云端和本机都行，DeepSeek 只能在本机；Kimi、Cursor、OpenCode 会被拒绝，手贴提示词照常可用。
- 在你本机跑要你允许：这次运行加 `--allow-local`，或在终端里运行一次 `python3 "$D/dispatch.py" --authorize --allow-local`。
- 默认整个仓库同时最多 3 个任务（`--max`、`--max-platform`），其中本机最多 2 个（`--max-local`，还要资源够）。
- 上一批没跑完也能再发一批，写界重叠的会被拒绝。
- Antigravity 的任务，派发器会让本机的小进程一直连到交付，因为断开后云端偶尔会停住；加 `--detach` 则开工就断开。
- 启动失败或说不清有没有启动的，都不自动重派：先到平台上看，再 `--retry <会话ID>`。
- `python3 "$D/dispatch.py" --stop` 停止所有机器继续派发；已在云端跑的任务会继续跑。
- 公开仓库里，任务说明和结果也是公开的。能往仓库推送的人，都能让派发器用你的账号启动会话；你允许了本机执行，也能让任务在你的电脑上跑。

详见 `skills/hq/references/dispatch.md`。

## W 通道与跨厂商 worker

默认关闭。`skills/hq/scripts/cli-worker.sh` 在独立 git worktree（`.hq/worktrees/<id>`，分支 `hq/<id>`）里后台运行一个 CLI worker，任何有 shell 的宿主都能用：
```bash
W=$(find ~/.claude/skills ~/.claude/plugins ~/.agents/skills "$PWD/.claude/skills" -path '*hq/scripts/cli-worker.sh' 2>/dev/null | head -1); echo "$W"
bash "$W" start --id t2 --cli codex --model gpt-6.2-sol --effort medium --brief .hq/briefs/t2.md   # 在 hq/t2 分支上后台开工
bash "$W" status --id t2        # 状态（JSON）：running / done / failed / commit_failed / commit_blocked
bash "$W" usage --id t2         # 用量（JSON）：tokens、cost_usd
bash "$W" stop --id t2          # 中止
bash "$W" list                  # 所有 worker
bash "$W" wait --timeout 30      # 等任一 worker 结束或超时（JSON；超时退出码 124）
bash "$W" clean --id t2         # 合入后清理 worktree 和分支；之后可用同一任务号重新 start
```

| 参数 | 作用 | 例子 |
|---|---|---|
| `--id <id>` | worker 编号；worktree 在 `.hq/worktrees/<id>`，分支 `hq/<id>` | `--id t2` |
| `--cli <cli>` | 用哪个 CLI：`codex`、`claude`、`opencode`、`cursor`、`dsh`、`antigravity`、`kimi` | `--cli antigravity` |
| `--model <模型>` | 模型名，按该 CLI 的写法 | `--model gpt-6.2-sol`<br>`--model gemini-helium-high`<br>`--model sonnet` |
| `--effort <深度>` | 思考深度；该 CLI 或模型不支持就拒绝启动，不就近换档；不写就用它自己的默认 | `--effort high` |
| `--brief <文件>` | 任务说明文件（按 `brief-template.md` 写） | `--brief .hq/briefs/t2.md` |
| `--base <分支或提交>` | 从哪里开 worktree，默认当前的 `HEAD` | `--base hq/integration` |
| `--sandbox <模式>` | `read-only`（只读调研或审核）、`workspace-write`（默认）、`danger-full-access` | `--sandbox read-only` |
| `--allow-dangerous` | 用 `danger-full-access` 时必须同时给，否则退出码 2 | `--sandbox danger-full-access --allow-dangerous` |
| `--owns <路径或通配>` | 任务的归属文件，可重复；代提交只提交归属内的改动，归属外的留在 worktree 并列在 `status` 里 | `--owns src/auth --owns 'tests/**/test_auth*.py'` |
| `--env-file <文件>` | 只注入这个 worker 的 CLI 进程的 `KEY=VALUE` 文件（权限必须是 600），按数据解析、不当脚本执行，值不写进日志 | `--env-file ~/.hq/env/kimi.env` |
| `--label <名称>` | 辅助执行者的名字，记录时写成 `<名称>:<模型>` | `--label kimi` |
| `--verify-cmd <命令>` | 主会话给的、项目已批准的验证命令；代提交成功后在 worktree 里跑，结果在 `status` 的 `verify`；绝不执行 worker 自己给的命令 | `--verify-cmd 'npm test -- auth'` |
| `wait [--id <id>]… [--timeout <分钟>]` | 阻塞到任一 worker 结束或超时；超时附 `idle_sec` 和资源读数 | `bash "$W" wait --timeout 30` |
| `clean --id <id> [--force]` | 清理已结束的尝试；没合入、有未登记改动、没交付时拒绝，`--force` 照删并输出分支提交号 | `bash "$W" clean --id t2` |
| `commit --id <id> [--allow <路径>]…` | 代提交失败或被拦、处理掉原因后重试；`--allow` 点名放行核对过的文件 | `bash "$W" commit --id t2` |
| `allow-unsandboxed --cli <cli> [--sandbox <档位>]` | 你同意后，按项目授权一个做不到所请求隔离的后端（opencode、cursor、kimi 的 `workspace-write`）；`revoke-unsandboxed` 撤销 | `bash "$W" allow-unsandboxed --cli kimi` |
| `codex-rules [路径…]` | 输出 Codex 放行规则（Codex 当主宿主时用） | `bash "$W" codex-rules "$W" > ~/.codex/rules/hq.rules` |

退出码：0 成功；1 运行出错（含 `clean` 拒绝、worker 进程没起来）；2 参数不对、命令行没装、简报为空或超长，或后端做不到所请求的隔离而本项目没有授权；3 被宿主沙箱挡住（建不了 worktree），输出里有放行办法；`wait` 另有 124（超时）、4（没有可等的 worker）。
- **开启**：用和宿主不同厂商的 CLI 做 worker（跨厂商），需要在 `.hq/PLAYBOOK.md` 授权区写 `worker_clis`（如 `[codex, claude]`）。宿主自己的 CLI（如 Cursor 宿主用 `--cli cursor`）不需要授权，这也是 Cursor 宿主让档位生效的方式。
- **沙箱**：默认 `workspace-write`。`danger-full-access` 会关闭全部防护，**必须同时传 `--allow-dangerous`**，否则拒绝并以退出码 2 退出。
- **提交**：worker 不用自己提交。除 `read-only` 外，CLI 正常退出后由 cli-worker 在 worker 沙箱外把改动提交到 `hq/<id>`（显式指定 git 目录，禁用钩子、fsmonitor 和签名）。给了 `--owns` 就只提交归属内的文件；像密钥的新文件（`.env`、`*.pem`、`id_rsa` 等）、超过 10MB 的文件（`HQ_COMMIT_MAX_MB` 可调）、嵌套仓库会被拦下，整次不提交。结果单列在 `status` 的 `commit` 里；提交失败或被拦时状态是 `commit_failed` / `commit_blocked`，不算交付，改动留在 worktree，不要清理，处理后用 `commit` 重试。所以 codex、dsh、antigravity 保留各自的 OS 沙箱，不为了提交放宽：这些沙箱把 `.git` 设为只读是有意的，防止 worker 改钩子或配置。
- **宿主沙箱**：cli-worker 自己必须在宿主沙箱外运行，因为建 worktree 要写 `.git`，worker 也要联网。在沙箱里调用时 `start` 以退出码 3 拒绝，并给出放行办法。Codex 当主宿主时装一次放行规则即可：`./install.sh --host codex --with-codex-rules`，见 `skills/hq/references/hosts/codex.md` 第 7 节。
- **各 CLI**：命令和沙箱映射见 `skills/hq/references/runtimes.md` 的 W 节。opencode、cursor 两个后端只按文档和源码写成、用假 CLI 测过，**未实机运行**。opencode、cursor、kimi 没有“只限工作区”的沙箱，`workspace-write` 实际是全权限：每个项目第一次用时 `start` 以退出码 2 拒绝，并输出实际权限和授权命令；你同意后运行一次 `allow-unsandboxed`，授权记在本项目的 git 配置里（`git config --local hq-unsandboxed.<cli>.<档位>`，不随仓库提交、别的项目不继承），之后不再提示。授权后的 worker 结束时，`status` 的 `main_workspace` 报告主工作区在运行期间有没有被改动。dsh 后端已实机运行，`workspace-write` 是真正的文件沙箱（不限网络）；桌面版不把 `dsh` 放进 PATH 时，后端自动找 app 自带的 CLI（也可用 `HQ_DSH_BIN` 指定）。antigravity 后端已实机运行，传 `--new-project` 隔离当前 worktree（退出/stop 后自动清理临时项目 JSON），`workspace-write` 用 `agy --sandbox`（能写文件，命令不能写 `.git`、不联网，由 cli-worker 代提交）。kimi 后端（Kimi Code CLI）已实机核实 CLI 行为：打印模式没有沙箱，按 auto 放行全部文件、命令和网络，不支持 `read-only`（退出码 2）。
- **用量**：`usage` 按统一口径算 tokens（input + output + cache_write，不含 cache_read）。

---

## 安装

### 选哪种方式

| 你的情况 | 推荐方式 |
|---|---|
| 只用 Claude Code，本地 | [Claude Code 插件](#claude-code-插件)，或[一行脚本](#一行脚本推荐所有宿主通用) `--host claude` |
| 用 Codex、OpenCode、Cursor、dsh、Antigravity，或几个工具一起用 | [一行脚本](#一行脚本推荐所有宿主通用) `--host auto` |
| 要在 Claude Code 云端会话里用，或要锁定项目里的版本 | [装进项目仓库](#云端会话与项目内副本) |
| 不想运行脚本 | [手动复制](#手动复制) 或 [`npx skills add`](#社区通用安装器) |

### 一行脚本（推荐，所有宿主通用）

```bash
curl -fsSL https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v0.37.1/install.sh | bash -s -- --host auto
```
不在仓库里运行时，脚本先用 git 把 `v0.37.1` 标签下载到 `~/.hq-orchestrator/v0.37.1`，再执行安装。已 clone 本仓库的直接运行 `./install.sh`。完整说明用 `./install.sh --help` 查看。

**常用命令**

```bash
./install.sh --host auto                                   # 自动检测本机工具，装到个人目录
./install.sh --host claude --scope project                 # 只装进当前项目
./install.sh --host codex --with-agents --model-map auto   # 装 Codex，并按本机模型生成档位模板
./install.sh --list                                        # 先看会装到哪里，不写入
./install.sh --host auto --dry-run                         # 打印将要做的事，不写入
./install.sh --update                                      # 升级已装的副本
./install.sh --uninstall                                   # 删除已装的副本
```

**参数**

| 参数 | 作用 | 例子 |
|---|---|---|
| `--host <宿主>` | 装给哪些工具，逗号分隔。`auto` 自动检测；`all` 全部；可选 `claude`、`codex`、`dsh`、`opencode`、`antigravity`、`cursor`；`both` 是旧写法，等同 `claude,codex` | `--host auto`<br>`--host claude,codex` |
| `--scope user\|project` | `user`（默认）装到个人目录，所有项目都能用；`project` 只装进一个项目 | `--scope project` |
| `--project-dir <路径>` | 配合 `--scope project` 指定项目，默认当前目录 | `--scope project --project-dir ~/code/my-app` |
| `--layout minimal\|per-host` | `minimal`（默认）只装到能覆盖所选工具的最少目录；`per-host` 每个工具装到自己的专属目录 | `--host claude,codex --layout per-host` |
| `--with-agents` | 同时安装子代理档位模板 `hq-t0…hq-t4`（codex、opencode 有模板）；配合 `--update` 时刷新已装的模板，保留文件里填的模型和思考深度 | `--host codex --with-agents`<br>`--update --with-agents` |
| `--model-map <映射>` | 生成模板时填入模型，只能配合一个宿主；codex 写模型名，可带 `#思考深度`（模型只支持部分深度时要带；`auto` 会连深度一起填），opencode 写 `provider/model[#思考深度]`；codex 可写 `auto` | `--model-map auto`<br>`--model-map 'T0=<模型>,T3=<模型>'` |
| `--with-codex-agents` | 旧写法：只装 Codex 模板，不管 `--host` 是什么 | `--host claude --with-codex-agents` |
| `--with-codex-rules` | Codex 当主宿主时用：写 `~/.codex/rules/hq.rules`（项目范围写 `<项目>/.codex/rules/`），让装好的 `cli-worker.sh` 和 hq 用到的几种 git 写操作在 Codex 沙箱外运行；不加就不写，删掉文件即撤销；配合 `--update` 时按新版本刷新已有的规则文件 | `--host codex --with-codex-rules`<br>`--update --with-codex-rules` |
| `--dry-run` | 只打印将要做的事，不写入 | `--host auto --dry-run` |
| `--force` | 目标已存在时覆盖（默认不覆盖，退出码 3）；配合 `--update` 时覆盖本地改动或降级，旧副本另存到 `~/.hq-orchestrator/backup/` | `--host claude --force`<br>`--update --force` |
| `--list` | 显示检测结果、已装副本和安装计划，不写入 | `--list --scope project` |
| `--update` | 把本脚本装过的副本更新到当前版本；副本有本地改动或会降级时先列出差异、不改任何文件（退出码 3）；配合 `--host` 只处理这些工具的副本 | `--update --scope project --project-dir ~/code/my-app` |
| `--latest` | 先查仓库最新的发布标签，比本脚本新就下载那个版本再执行（常配合 `--update`、`--list`）；不能和 `HQ_REF` 同用 | `--update --latest` |
| `--uninstall` | 删除本脚本装过的副本（只删有安装记录的）；配合 `--host` 只删这些工具的，别的工具也在读的目录保留 | `--uninstall`<br>`--uninstall --host codex` |

**环境变量**

| 变量 | 作用 | 例子 |
|---|---|---|
| `HQ_REF` | 一行安装时下载哪个标签或分支，默认 `v0.37.1` | `HQ_REF=main` |
| `HQ_CACHE_DIR` | 下载缓存目录，默认 `~/.hq-orchestrator` | `HQ_CACHE_DIR=/tmp/hq` |
| `HQ_REPO_URL` | 从哪个 git 仓库下载，默认本仓库 | `HQ_REPO_URL=https://example.com/fork.git` |
| `DSH_HOME` | dsh 的主目录，默认 `~/.dsh` | `DSH_HOME=~/tools/dsh` |
| `CODEX_AGENTS_DIR`、`OPENCODE_AGENTS_DIR` | 改放子代理模板的目录 | `CODEX_AGENTS_DIR=~/tmp/agents` |
| `CODEX_RULES_DIR` | 改放 Codex 放行规则的目录 | `CODEX_RULES_DIR=~/tmp/rules` |

**会装到哪里**：`--host auto` 按命令（`claude`、`codex`、`opencode`、`agy`、`agy-plugin-proxy`、`cursor-agent`）或配置/运行目录（`~/.claude`、`~/.codex`、`~/.dsh`、`~/.config/opencode`、`~/.gemini/antigravity-cli`、`~/.gemini/antigravity`、`~/.gemini/skills`、`~/.gemini/config/skills`、`/opt/antigravity/bin`、`~/.cursor`）检测本机装了哪些工具。很多工具会读同一个目录，默认（`--layout minimal`）只装到能覆盖所选工具的最少目录，避免同机版本分裂；全部工具时只装两处（`~/.claude/skills` 与 `~/.agents/skills`）。Antigravity 本机形态 B 统一落到 `~/.agents/skills`（保持单一用户目录，不额外新建 `~/.gemini/skills`），云端形态 A 或已有 `~/.gemini/skills` 时落到 `~/.gemini/skills`：

| 目录（个人 / 项目范围） | 读取它的工具 |
|---|---|
| `~/.gemini/skills` / `-`（项目范围退回到 `<项目>/.agents/skills`） | antigravity（云端形态 A / Customizations 挂载目录；本机形态 B 默认用 `~/.agents/skills`） |
| `~/.gemini/config/skills` / `-` | antigravity（`--list` / `--update` 纳入扫描） |
| `~/.agents/skills` / `<项目>/.agents/skills` | codex、dsh、opencode、antigravity |
| `~/.claude/skills` / `<项目>/.claude/skills` | claude、opencode、cursor |
| 各工具专属目录（只装一个工具或 `--layout per-host` 时使用） | `${DSH_HOME:-~/.dsh}/skills`、`~/.config/opencode/skills`、`~/.cursor/skills`（项目范围为 `.dsh/`、`.opencode/`、`.cursor/` 下的 `skills/`） |

OpenCode 同时读前两个目录，Claude Code 和 Codex 都装时它会看到两份同名技能，按其规则只加载一份。

**子代理档位模板**（`--with-agents`）：让 T0–T4 在宿主里真正用到不同模型。Codex 装到 `~/.codex/agents/*.toml`，OpenCode 装到 `~/.config/opencode/agents/*.md`（项目范围为 `<项目>/.codex/agents/`、`<项目>/.opencode/agents/`）。加 `--model-map` 会现场生成带真实模型的模板；不加时 Codex 模板是占位符（必须替换），OpenCode 模板不设 model（继承父会话模型，档位不生效）。
```bash
./install.sh --host codex --with-agents --model-map auto
./install.sh --host opencode --with-agents --model-map 'T0=<p/小模型>,T1=<p/中档>,T2=<p/中档>,T3=<p/最强>,T4=<p/最强>'
```

**安装记录与退出码**：只复制文件，不改任何配置（唯一例外是显式加 `--with-codex-rules` 时写一个规则文件）；先检查所有目标，再把整套新文件暂存在目标旁边、核对无误后才换上，中途失败就恢复原有副本，不会装一半。每个副本里写 `.hq-install.json`（版本、来源、宿主）和 `.hq-install.sum`（每个文件的校验和，升级时据此发现本地改动）；`hq` 副本另带一份 `CHANGELOG.md`；个人范围另写 `~/.hq/skill-path` 供技能找到自己的脚本。退出码：0 成功；2 参数错误；3 目标已存在（加 `--force` 覆盖，或用 `--update`），或 `--update` 时副本有本地改动、已装的版本更新（看过差异后加 `--force`）；4 没有可操作的对象（未检测到工具、没有可更新或卸载的副本）；5 下载失败或安装包不完整；6 写入失败（已恢复原有副本）。

**装好后**：Codex 的调用方式见 `hosts/codex.md`；dsh 的首次运行步骤见 `hosts/dsh.md`；OpenCode 见 `hosts/opencode.md`；Antigravity 见 `hosts/antigravity.md` 第 4 节；Cursor 见 `hosts/generic.md`。

### Claude Code 插件

```
/plugin marketplace add lostoy0/hq-orchestrator      # 或本地路径
/plugin install hq-orchestrator@hq-orchestrator-marketplace
```
装好后用 `/hq-orchestrator:hq <目标>`、`/hq-orchestrator:hq-retro` 调用。

### 社区通用安装器

覆盖 70 多种代理工具，只装技能：
```bash
npx skills add lostoy0/hq-orchestrator                    # 交互选择工具
npx skills add lostoy0/hq-orchestrator -a opencode -a cursor
```
是否完整复制 `scripts/`、`references/` 待核实；缺脚本时资源检测和 W 通道不可用，此时请改用一行脚本。

### 手动复制

```bash
mkdir -p ~/.claude/skills && cp -r skills/hq skills/hq-retro skills/hq-plan skills/hq-prd skills/hq-research skills/hq-arch skills/hq-design skills/hq-blueprint skills/hq-launch ~/.claude/skills/
```
装好后在任意项目里输入 `/hq <目标>` 和 `/hq-retro` 即可使用。手动复制的副本没有安装记录，`--update` 不会处理它。

### 云端会话与项目内副本

云端会话每次都在新容器里从仓库 clone 代码，**读不到你本机的 `~/.claude`**，本机装的东西（包括本机 `/plugin install` 装的插件）都不会带到云端。实测云端会话能用的 skill 和插件来自两处：目标项目仓库里提交的 `.claude/skills/`，以及 claude.ai 账号或组织里启用的插件。

**推荐做法（云端已实测可用）：把 skill 复制进项目仓库并提交。**
```bash
./install.sh --host claude --scope project --project-dir <项目路径>
```
提交 `.claude/skills/` 后，基于这个仓库新开的云端会话都能用 `/hq`、`/hq-retro`，辅助脚本（如 `scripts/resources.sh`）也能正常运行。好处是不依赖网络和 marketplace，还能锁定版本；坏处是每个项目一份副本，要逐个升级。

**另一种做法：账号或组织级插件。** 在 claude.ai 的插件目录里给账号或组织启用它（前提是插件已在组织目录中，可能需要管理员上架）。

> ⚠️ **不要用项目 `.claude/settings.json` 声明插件来支持云端。** 用 `extraKnownMarketplaces` + `enabledPlugins` 声明 `hq-orchestrator@hq-orchestrator-marketplace` 的写法，2026-11 实测在云端**不会安装插件，也不报错**，skill 列表里没有 `hq-orchestrator:hq`。如果你照别处的教程这样配了却用不了，原因就在这里，改用上面的做法。

也可以用环境的 setup script 或 SessionStart hook 在每次开会话时运行 `install.sh`，但未实测，每次都要重装，一般不如上面的做法省事。

`.hq/`（台账、运行记录、复盘报告）默认不提交，云端容器回收后就没了。要在云端跨会话复盘，在 `.hq/PLAYBOOK.md` 里设 `runs_persist: branch`，见[复盘与数据](#复盘与数据)。

### 避免重复安装

以下是 Claude Code 的行为（依据[官方技能文档](https://code.claude.com/docs/en/skills)“同名技能”一节，2026-12 核对）。其他宿主的同名规则各不相同，原则一样：每台机器每个项目只保留一份。

| 情况 | 效果 | 建议 |
|---|---|---|
| 个人副本（`~/.claude/skills/hq`）+ 项目内副本（`.claude/skills/hq`） | 同名技能个人优先：本地只加载个人副本，项目副本被**静默遮蔽**，不额外占 token。项目副本升级了、个人副本没升级时，本地跑的仍是旧版；云端会话读不到个人目录，用的是项目副本，本地和云端行为可能不一致 | 要支持云端就只留项目副本，删掉个人副本（`./install.sh --uninstall`）；只在本地用就只留个人副本。两份都留时保持同一版本 |
| 插件 + 任意副本（个人或项目） | 插件技能带命名空间，两边**都会加载**：同时出现 `/hq` 和 `/hq-orchestrator:hq`，9 个技能的名字和描述在每个会话都多占一份上下文；模型可能选到任意一个，两份版本会慢慢不一致 | 二选一：只用插件就删掉副本；要在本地改插件、调试就保留，调试时明确用 `/hq` |
| Antigravity 多目录并存（`~/.gemini/skills`、`~/.gemini/config/skills`、`~/.agents/skills` 与项目 `.agents/skills`；形态 A 另含项目 `.claude/skills`） | 本机形态 B 按工作区 `.agents/skills` > 全局 `~/.gemini/config/skills` > `~/.agents/skills` 加载（不读项目 `.claude/skills`）；远程云端容器（形态 A）的 `lookup_skill` 加载账号级挂载的 `~/.gemini/skills`，会盖过项目 `.agents/skills` / `.claude/skills` | 本机用户级建议只保留 `~/.agents/skills` 一份；云端形态 A 须保持账号级与项目副本同版本（`./install.sh --update --host antigravity --force`，并经 `/hq --update` 调用 `update_skill` 持久化） |
| 有个人副本（装过 `--scope user`）时用其他任何一份 | 安装脚本写的 `~/.hq/skill-path` 指向个人副本，`/hq` 找辅助脚本（`resources.sh`、`cli-worker.sh`、`metrics.py` 等）时先读它，插件或项目副本可能配着个人副本里的旧脚本运行 | 同上，只留一份；或保持版本一致 |

技能列表只放名字和描述，完整的 `SKILL.md` 在调用时才加载，所以重复安装的 token 开销只在“插件 + 副本”时出现，且不大；主要风险是**跑的不是你以为的那个版本**。台账和运行记录（`.hq/`、`~/.claude/hq/runs/`）不受影响，几份写的是同一处。不确定本地装了哪些时，运行 `./install.sh --list`（项目副本加 `--scope project --project-dir <路径>`）和 `ls ~/.claude/skills ~/.claude/plugins` 查看。

## 升级与卸载

**最省事**（v0.19.0 起）：在项目里的会话输入 `/hq --update`。它会找到本项目和个人目录里安装脚本装的副本，升级到最新发布版本，列出这之间的改动，提醒重复安装，最后问你要不要提交项目里的副本。插件安装的它只告诉你在 `/plugin` 里怎么更新。

不在会话里时，先看已装的是哪个版本：`./install.sh --list` 会列出每个副本的路径和版本（读取副本里的 `.hq-install.json`），并提醒重复安装。然后按当初的安装方式升级：

| 安装方式 | 升级方法 |
|---|---|
| 一行脚本 | `curl -fsSL https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v0.37.1/install.sh \| bash -s -- --update --latest` |
| 一行脚本（已 clone 仓库） | `./install.sh --update --latest`（或 `git pull` 后 `./install.sh --update`）；项目范围加 `--scope project --project-dir <路径>` |
| Claude Code 插件 | `/plugin marketplace update hq-orchestrator-marketplace`，再在 `/plugin` 里更新 `hq-orchestrator`；本地路径添加的 marketplace 先在那个目录 `git pull`（详细步骤见表格下方） |
| `npx skills add` | 重新运行一次同样的命令覆盖 |
| 手动复制 | 拉取新版本后重新执行 `cp -r` 命令（会覆盖旧文件） |
| 项目内副本 | `./install.sh --update --latest --scope project --project-dir <路径>`，然后提交 |

**Claude Code 插件的升级步骤**（`/hq --update` 不处理插件）：

1. 刷新 marketplace，拿到最新版本信息：`/plugin marketplace update hq-orchestrator-marketplace`。marketplace 是用本地路径添加的，先在那个目录 `git pull`。
2. 输入 `/plugin`，在已安装列表里选中 `hq-orchestrator`，选择更新。
3. 重开会话，或运行 `/reload-skills`，才会加载新版本。
4. 在 `/plugin` 里确认版本号。如果同时用 `install.sh` 装过副本（`~/.claude/skills/hq` 或项目里的 `.claude/skills/hq`），会同时有 `/hq` 和 `/hq-orchestrator:hq` 两套命令，版本也会越差越远，建议只留一份（见[避免重复安装](#避免重复安装)）。

注意：

- `--update` 会把副本更新成**正在运行的这份脚本**的版本。加 `--latest` 时先用 git 查仓库最新的发布标签（vX.Y.Z），比脚本新就下载那个版本的脚本来执行；不加时不联网，要先拿到新版本的脚本（用新标签的一行命令，或先 `git pull`）。已装的版本比脚本新时拒绝（退出码 3），不会降级。
- 改过已装的副本（比如在 `calibration.md` 里加了自己的映射）：`--update` 先列出改过的文件和差异，不改任何文件（退出码 3）。要保留就不升级，或把改动挪到项目自己的文件里（如 `.hq/PLAYBOOK.md`）；确定覆盖就加 `--force`，旧副本另存到 `~/.hq-orchestrator/backup/<时间>/`。v0.24.6 及更早装的副本没有文件清单，判断不了时也会先另存再更新。
- 新版本新增的技能（如 v0.6.0 的 `hq-plan`、v0.9.0 的 `hq-blueprint` 和 `hq-launch`）：`--update` 会补装到已更新 `hq` 的目录里。新版本去掉的技能、以及已不再支持的目录（如原 Gemini CLI 项目级 `.gemini/skills`）里的副本，`--list` 标为“孤儿”，`--update` 移到备份目录，`--uninstall` 删除。个人 `~/.gemini/skills` 已归 Antigravity 正式管理，不再当孤儿处理。
- `--update` 默认不静默覆盖没有安装记录的副本：其他目录里 v0.3 及更早装的或手动复制的副本会被跳过并提示（用 `./install.sh --host <宿主> --force` 重装一次即可）；对 `~/.gemini/skills` / `~/.gemini/config/skills` 下由 Antigravity Customizations 或 `update_skill` 同步、缺少 `.hq-install.json` 的副本，`--list` 与 `--update` 会明确识别并列出差异、默认不改（退出码 3），确认后加 `--force` 备份到 `~/.hq-orchestrator/backup/` 并安全接管。在 Antigravity 远程云端容器（形态 A）里，`/hq --update` 还会引导经 `update_skill` 把全部 9 个技能持久化到账号级 Customizations。
- 子代理模板（`--with-agents` 装的 `hq-t0…t4`）和 Codex 放行规则（`hq.rules`）：`--update` 会和新版本比较，不同时列出差异和刷新命令，但不自己改。加 `--with-agents` 刷新模板（保留文件里填的模型和思考深度），加 `--with-codex-rules` 刷新规则，旧文件另存。要换模型用 `./install.sh --host <宿主> --with-agents --model-map '…' --force` 重装。
- 升级后重开会话，宿主才会读到新技能（Claude Code 也可运行 `/reload-skills`）。

**卸载**：`./install.sh --uninstall`（项目范围加 `--scope project --project-dir <路径>`）只删本脚本装过、有安装记录的副本；加 `--host <宿主>` 只删这些工具的副本，别的工具也在读的目录会保留并提示。插件用 `/plugin` 卸载。

---

## 复盘与数据

### 进化闭环：记录 → 复盘 → 改插件

1. **记录**：派发时用 `record.py register` 整批登记任务，收尾时 `record.py finish` / `close` 往 `.hq/runs/<run_id>.jsonl` 写完整记录：主会话只填判断类字段，用时、尝试次数、越界、审核轮数、交付状态和时间戳由脚本从 worker 状态、git、门禁和审核记录补（格式见 `metrics-schema.md`，记录 `host`；本地运行时另存一份到 `~/.claude/hq/runs/`，Codex 宿主也用这个目录）。成本以 `cost_usd` 为主，`tokens` 不含缓存读取。
2. **复盘**：累计约 5 次运行或 20 个任务时，主会话会提示你运行 `/hq-retro`。它用 `metrics.py` 出指标报告，先按 `CHANGELOG.md` 的验收指标核对上次改动，再交给独立子代理出有证据的建议（至少 3 个任务或 2 次运行出现才算）。只与本项目有关的经验直接写进 `.hq/PLAYBOOK.md`。上次改动是否达标，优先用 CHANGELOG 里的“验收判定”表达式由 `metrics.py --check-changelog` 按插件版本切分数据机器判定（带质量护栏），整项结论按条目的“验证方式”（回归合入即结案、指标等数据、观察到期未观测就暂缓）给出；复盘先读上一次报告（含被否决的建议），回传提示词只带状态有变化的条目和未决证据；报告还按版本、验证级别、规则标记（`flags`）和常驻推荐采纳率分组。
3. **改插件**：涉及插件本身的建议由你把关。报告最后附一段提示词，你复制到 hq-orchestrator 仓库的会话里执行，它会改文件、跑和 CI 相同的测试、在 `CHANGELOG.md` 的“未发布”段记一条“待验证”，不改版本号（发版时由维护者用 `scripts/bump-version.sh` 一次改齐）。下一次复盘再验证它，没达标就撤回。

### 常用命令

会话里：
```text
/hq-retro            # 复盘：指标报告 + 上次改动是否达标 + 有证据的建议 + 改插件的提示词
/hq-retro --export   # 不复盘，只导出脱敏数据
```

终端里（`$D` 是 hq 技能的 `scripts/` 目录，找法见[跨模型外部任务包](#跨模型外部任务包一个主会话任意模型并行干活)最后一段）：

| 场景 | 命令 |
|---|---|
| 看本项目的指标报告 | `python3 "$D/metrics.py" .hq/runs` |
| 合并本项目、云端存档和本机所有项目的记录 | `python3 "$D/metrics.py" .hq/runs .hq/runs-archive ~/.claude/hq/runs` |
| 只看最近 5 次运行 | `python3 "$D/metrics.py" .hq/runs --last 5` |
| 只看某个项目（跨项目目录里） | `python3 "$D/metrics.py" ~/.claude/hq/runs --project my-app` |
| 只看某个插件版本之后的运行 | `python3 "$D/metrics.py" .hq/runs --since-version 0.24.0` |
| 只看某个版本之前的运行（做前后对比） | `python3 "$D/metrics.py" .hq/runs --before-version 0.24.0` |
| 按 CHANGELOG 的“验收判定”判定待验证的改动 | `python3 "$D/metrics.py" .hq/runs --check-changelog CHANGELOG.md` |
| 检查一批的记录（只读；按台账里应有的任务编号核对） | `python3 "$D/metrics.py" .hq/runs --check-run <run_id> --task-ids t1,t2,t3` |
| 一批开始时写下起始插件版本 | `python3 "$D/metrics.py" .hq/runs --start-run <run_id>` |
| 确知版本时补写 run 行缺的版本 | `python3 "$D/metrics.py" .hq/runs --check-run <run_id> --fill-version <版本>` |
| 输出 JSON 给别的工具 | `python3 "$D/metrics.py" .hq/runs --format json` |
| 导出脱敏数据（加逐条记录） | `python3 "$D/metrics.py" .hq/runs --export-anon --raw` |
| 把运行记录存进专用分支 `hq/runs` 并推送 | `bash "$D/runs-persist.sh" save branch` |
| 归并前门禁（四个通道共用：区间、增删改名、未提交项、写界） | `python3 "$D/merge-gate.py" check --base <派发基线> --candidate hq/<id> --target hq/integration --owns 'src/x/**'` |
| 看一批任务的交付状态和运行中告警 | `python3 "$D/record.py" status --run <run_id>` |
| 重新渲染台账任务表 | `python3 "$D/record.py" ledger --run <run_id> --write .hq/LEDGER.md` |
| 侦察时的确定性读取（只读：PLAYBOOK、仓库、CI 触发、资源、辅助配置、文档阶段） | `python3 "$D/preflight.py" --repo .` |
| 不推送（如 `/hq --stop --no-push` 收口时）：只写进本地分支 `hq/runs`，远程零写入 | `bash "$D/runs-persist.sh" save branch --no-push` |
| 提交到当前分支（PLAYBOOK 设了 `runs_persist: commit`，或用户同意本批改用时） | `bash "$D/runs-persist.sh" save commit` |
| 取回 `hq/runs` 上的记录（到 `.hq/runs-archive/`） | `bash "$D/runs-persist.sh" fetch` |

### 保存运行记录

PLAYBOOK 的 `runs_persist`：

| 取值 | 做法 | 适合 |
|---|---|---|
| `off` | 只写本地 `.hq/runs/`（本地运行另存 `~/.claude/hq/runs/`） | 只在本地用 |
| `branch` | 每批结束后 `runs-persist.sh save branch`：把记录写进专用分支 `hq/runs` 的 `runs/` 下并推送；只追加，多个会话同时写不冲突，不碰工作区和当前分支 | 云端（推荐；云端第一次运行结束时 `/hq` 会问你一次） |
| `commit` | `runs-persist.sh save commit`：只把记录文件提交到当前分支，随本批改动一起推 | 不能用专用分支的项目（由你决定；`hq/runs` 推不上去时记录先留在本地分支，保存方式不会自动改成这里） |

`/hq-retro` 会先运行 `runs-persist.sh fetch` 把 `hq/runs` 上的记录取到 `.hq/runs-archive/`，再和本地记录一起汇总（同一次运行只算一次）。`hq/runs` 是独立的历史分支，不要合并进别的分支。

### 分享数据，帮助改进插件

完全自愿，不会自动上传：

1. 运行 `/hq-retro --export`。它用 `metrics.py --export-anon` 按白名单导出：只保留档位、模型、通道、用时、成本、通过率这类枚举和数字字段，删掉所有自由文本（任务标题、目标、备注、验证输出）和项目名，run_id 做哈希，时间只留日期。白名单见 `metrics-schema.md`。
2. 导出内容会完整显示给你，并保存到 `.hq/retro/export-<日期>.json`。
3. 愿意分享的话，用 [retro-data 模板](https://github.com/lostoy0/hq-orchestrator/issues/new?template=retro-data.md) 新建 issue 并贴上。issue 是公开的，贴之前请再看一遍。

`/hq-retro` 只会在第一次复盘的报告末尾提示一次这件事（记在 PLAYBOOK 的 `share_hint`），之后不再提。

---

## 支持的宿主

`SKILL.md` 只用抽象能力（spawn_worker、monitor 等），每个宿主的具体做法写在 `skills/hq/references/hosts/` 下。

| 宿主 | 宿主文档 | 状态 |
|---|---|---|
| Claude Code（本地 CLI、云端会话、桌面端、IDE） | `hosts/claude-code.md` | 主要宿主，v0.2 起实际使用 |
| Codex CLI | `hosts/codex.md` + `adapters/codex/` | `codex exec`、模型目录和原生子代理 `hq-t0…t4` 已实机核实（按档位生效，默认最多 3 个并发，第 8 节）；当主宿主时沙箱不让写 `.git`，W 通道和提交需要装放行规则（`--with-codex-rules`，第 7 节），装上后派 worker、代提交、合入已实机跑通 |
| **DeepSeek Harness（dsh）· DeepSeek 推荐路径** | `hosts/dsh.md` | 原生宿主：`subagent` 逐次指定 provider/model/思考深度；**只读过官方文档，未实机运行** |
| DeepSeek 后端 · 路径二：Claude Code 接 DeepSeek | `hosts/deepseek.md` | 档位压成 flash/pro 两档；云端子会话（B）仍用 Claude 模型 |
| DeepSeek 后端 · 路径三：Codex 接 DeepSeek | `hosts/deepseek.md` + `hosts/codex.md` | 配置示例来自官方摘要，待实测 |
| **OpenCode（V2）** | `hosts/opencode.md` + `adapters/opencode/` | 原生宿主：`hq-t0…t4` 子代理各带 `provider/model#variant`，档位逐任务生效；**只读过官方文档，未实机运行** |
| Cursor | `hosts/generic.md` | 基础支持：技能目录按官方文档登记，**未实机运行**；有 shell 用 W 通道，否则**降级模式**（主会话按同样的计划、台账和质量门槛串行亲自执行）。原生子代理适配见 `docs/design-more-hosts.md` |
| 其他支持 SKILL.md 的工具 | `hosts/generic.md` | 同上；可用 `npx skills add` 安装 |
| Kimi（辅助执行者，不是宿主） | `hosts/kimi.md` | 经 W 通道承接 T0–T2 任务（`max_tier` 为 T3/T4 时含到该档）；原生 Kimi Code CLI（`--cli kimi`）的 CLI 行为已实机核实（kimi 2.7.3），Kimi 模型待有订阅的账号确认；经 claude CLI 的接法只按公开资料整理，未实机运行 |
| **Antigravity（远程云端容器 / 本地 `agy` 与桌面端）** | `hosts/antigravity.md` 第 2–6 节 | 原生宿主（v0.19.0 起），显式区分双形态：**远程云端容器**（仅支持 `Workspace: "inherit"` 需手动 `git worktree add`，单容器 4–6 路 + Docker `flock` 串行，无 W/B 通道，通过 **F 通道** `/hq --stay --fed` 联邦多会话突破单容器上限）与**本地桌面/CLI**（支持 `branch`/`share`、W 通道 `--new-project`、`transcript.jsonl` 用量读取）；A 通道默认遵守 `Model: "inherit"` 规约，仅用户显式要求时才切档 |
| Antigravity 作辅助执行者 | `hosts/antigravity.md` 第 7 节 | 在别的宿主上经 W 通道（`--cli antigravity`，命令 `agy --new-project`）承接 T0–T2 任务（`max_tier` 为 T3/T4 时含到该档）；已实机运行（agy 1.5.27，含付费多模型族） |

### 不同模型的效果差距

**hq 的产出质量和效率首先取决于你能用的模型。** 插件只能在这些模型里挑较合适的模型和思考深度，不能抹平模型之间的差距。同一个目标，在模型较弱的宿主里跑，返工通常更多，难任务可能做不好。

按 2026-12-28 整理的公开评测（Artificial Analysis Coding Agent Index v2.1，个别模型沿用 12-22 的数据），hq 实际推荐的模型在各思考深度下的表现如下。花费按 API 单价算，不等于订阅额度的消耗。

| 模型 | 思考深度 | 代码得分 | 每任务花费 | 每任务用时 | hq 用在哪一档 |
|---|---|---|---|---|---|
| Claude Opus 5.6 | max | 60 | $10.92 | 66 分 | - |
|  | xhigh | 60 | $3.11 | 24.3 分 | - |
|  | high | 59 | $2.06 | 18.2 分 | T3、T4 反复解决不了时试一次 |
|  | medium | 58 | $1.64 | 14.9 分 | T3、T4 |
|  | low | 57 | $1.56 | 13.4 分 | T2 |
| Claude Sonnet 5.6 | max | 57 | $3.93 | 42.1 分 | - |
|  | xhigh | 57 | $1.68 | 24.1 分 | - |
|  | high | 54 | $1.00 | 17.6 分 | - |
|  | medium | 50 | $0.66 | 15.4 分 | T1 拿不准时上调 |
|  | low | 48 | $0.51 | 12.9 分 | T0（代码、查找）、T1 |
| Claude Haiku 5.5 | max | 30 | $2.25 | 78 分 | - |
|  | low | 没有数据 | 没有数据 | 没有数据 | T0（改名、格式化、改文案和配置） |
| GPT-6.3 Astra | max | 55 | $6.20 | 22.7 分 | - |
|  | xhigh | 54 | $3.35 | 14.4 分 | - |
|  | high | 54 | $2.15 | 10.5 分 | T3、T4 |
|  | medium | 50 | $1.05 | 8.1 分 | 赶时间的 T2 |
|  | low | 34 | $0.52 | 6.1 分 | - |
| GPT-6.2 Sol | max | 49 | $1.22 | 17.5 分 | - |
|  | xhigh | 50 | $0.90 | 12.6 分 | T2 |
|  | high | 47 | $0.76 | 10.6 分 | - |
|  | medium | 45 | $0.57 | 8.4 分 | T0（代码）、T1 |
|  | low | 37 | $0.33 | 7.2 分 | - |
| GPT-6 Luna | max | 26 | $0.19 | 23.5 分 | - |
|  | medium | 没有数据 | 没有数据 | 没有数据 | T0（非代码） |
| Gemini Helium | xhigh | 50 | $1.72 | 15.7 分 | T2；没有 Neon 时 T3、T4 ⚠ |
|  | high | 47 | $1.27 | 13.8 分 | T1 |
|  | medium | 34 | $0.63 | 8.3 分 | T0（代码） |
|  | low | 14 | $0.30 | 3.9 分 | T0（非代码） |
| Gemini 4 Neon | xhigh | 59 | $9.96 | 30.5 分 | T3、T4 |
|  | high | 55 | $4.10 | 23.3 分 | - |
| DeepSeek V4.1 Flash | max | 49 | $0.43 | 19.4 分 | dsh 里的 T3、T4 ⚠ |
|  | high | 47 | $0.36 | 16.8 分 | T1、T2 ⚠ |
|  | low | 没有数据 | 没有数据 | 没有数据 | T0 |
| Kimi K3.1 Pro | max | 49 | $2.94 | 41.8 分 | - |
|  | high | 39 | $2.50 | 23.4 分 | T1–T4 ⚠ |
|  | low | 没有数据 | 没有数据 | 没有数据 | T0 |

表里的档位按代码任务写（标“非代码”的除外），T0 最简单，T4 最难；“-”表示默认不用；⚠ 表示模型弱于这一档，只在只能用它时才用。Kimi 原生命令行不能指定深度，实际按默认的 high 跑。

- **加深思考不一定划算**：Opus 从 low 到 max 只多 3 分，花费是 7 倍，用时约 5 倍。Sonnet 加深更有用，从 low 的 48 分到 xhigh 的 57 分。
- **最高分不一定最合适**：Neon / xhigh 比 Opus / medium 只高 1 分，花费约 6 倍，每个任务要 30 分钟（后者 15 分钟）。
- **T3、T4 级的难任务，优先在 Claude Code、Codex 或有 Gemini 4 Neon 的 Antigravity 里跑**。Gemini Helium 最高 50 分，适合到 T2。
- **DeepSeek、Kimi 更适合当辅助**：由上面的宿主统筹和审核，把简单任务交给它们。DeepSeek 得分较低但单价很低，做 T1 级代码任务划算；Kimi 主要适合用掉已有的订阅额度。
- 模型弱于任务档位时，hq 会标 `⚠` 说明，不会悄悄降低任务档位或审核要求。
- 排名会随新模型变化，评测也不是你的项目。其他模型、综合分（非代码任务看这个）、来源和没查到的项见 [model-data.md](skills/hq/references/model-data.md)；用 `/hq-retro` 看自己项目里的实际一次通过率。
- 上表是查询当天的数据，更新方法见下一节。

### 定期更新模型对比数据

各厂商常发新模型，对比表和选档推荐会过时，建议大约每月运行一次，或在有重要新模型发布时运行。在 hq-orchestrator 仓库里开一个 Claude Code 会话，输入：

| 命令 | 做什么 |
|---|---|
| `/hq-update-models` | 联网调研全部厂商的最新模型和评测，更新[对比表](skills/hq/references/model-data.md)、支持的模型和各档推荐 |
| `/hq-update-models kimi deepseek` | 只更新点名的厂商或模型 |
| `/hq-update-models --check` | 只调研并报告变化和建议，不改任何文件 |

- 会改文件的两种用法在本地验证全部通过后，直接合并并推送 main，不开 PR。
- 不发版、不改版本号；不改你本机的 `~/.hq/config.yaml` 和已装的模板；注明“用户的决定”的选项不自动改。
- 这是维护本仓库用的命令，不随插件安装，在别的项目里用不了。

## 设计要点

- **要不要编排**：编排有固定开销，小任务不开子会话。
- **并行以总用时为准**：优先缩短关键路径；小而相关的任务打包，大任务且文件不重叠才拆开。
- **难度分档**：按 `calibration.md` 5 维打分得到抽象档位 T0–T4，再按宿主映射成具体模型（Claude Code 为 haiku/low 到 opus/medium，T3、T4 反复解决不了才升 opus/high）；选档算上失败重来的成本，看不准先调研。
- **思考深度跟着模型走**：同名深度在不同模型上水平不同，派发、`/hq --pack --model <模型>`、辅助执行者、审核、交接都用 `scripts/tier_effort.py` 查该模型在这一档的深度，模型弱于档位时标 ⚠。
- **拿不准就往上选**（`calibration.md` 规则 9）：Codex、dsh、DeepSeek 后端额度更便宜，上调一整档；Claude Code 只上调一步（T1 用 sonnet/medium，T2 用 opus/medium）；T3 已是最强模型，不因拿不准、高风险或难以验证而加深（可在 PLAYBOOK 的 `cost_weight` 调整）。
- **档位只看难度、与并发数无关**（规则 11）：你说“尽量多开”、任务多、资源或额度紧张、遇到限流时，只会少开或排队，不会为多开而降模型或思考深度；只有你明确说“为了多开可以用低一点的模型”才降，且数据、安全、最高档任务和所有审核默认不降。
- **动态调档**：子会话遇到超范围衍生任务、难度超预期或反复失败时发检查点；卡住就升一档新开会话从分支接着做，不做降档交接。
- **运行位置路由**：需要本地资源的任务一定在本地跑，能并行的长任务放到云端，小任务在进程内执行。
- **资源保护**：每次派发前都检测资源，按 GREEN/YELLOW/RED 三级控制派发（读数读不到时报 UNKNOWN，按 YELLOW 最多再开 1 个）；给子会话限定构建并行度；RED 时停掉最新启动的重任务。
- **质量把关**：三项质量门槛；验证按风险分 doc/code/high/e2e 四级，只有 high 级主会话才逐个复跑验收命令，全量测试只在检查点跑；高风险或大改动另派独立审核者。
- **大批量任务按工作量分片**（`references/scale-out.md`，`scripts/scale.py`）：页面巡检、批量改文件这类同一种工作单元做很多遍的任务，按“单元数 × 单元耗时 + 启动开销”和单片目标时长（默认 40 分钟）算片数，不按模块数（例：600 页 × 1.5 分钟、并发上限 20 → 20 片、每片约 53 分钟，而不是 4 片各跑约 4 小时；上限不够时会请你提高）；共享工具先派前置会话改好，共享文件指定唯一归属。巡检时按 `HQ-PROGRESS` 进度行估剩余时间，掉队且剩余够多的再拆给新会话，快完成的不拆。
- **分层校验、批量合入**：子会话只跑类型检查和关联测试（改了共享基础文件才跑全量）；每次巡检把已交付、并核对过验证证据的分片一起合入、一起校验一次；失败时按改动路径给出排查顺序，先回退最可疑的分片，在保留的组合上重跑失败用例，通过了才保留；全量测试攒到一批合入完、累计 N 片、推主干前这类检查点再跑。完成判定看 `## 交付` 小节和验证结果，不再搜“交付”两个字；脚本只回答“已收到”“声明完成”，是否可归并由主会话核对证据后决定。
- **监控先做最小版本**：分片巡检只读进度行和最新事件，掉队或单元耗时普遍估错时提出再拆或重新规划，空转时发一次提醒；批末有严重或反复的问题就建议你跑 `/hq-retro`。阈值监控、限频分析、自动校准等更重的机制等有了真实运行数据再做（触发条件见 `references/scale-out.md`“推迟的功能”）。
- **可恢复**：所有状态写在台账里，上下文被压缩或会话重启后可以接着做。

## 仓库结构

```
插件与扩展清单
  .claude-plugin/plugin.json             Claude Code 插件清单（v0.37.1）
  .claude-plugin/marketplace.json        方便用 /plugin marketplace add 安装

核心技能 /hq 与 /hq-retro
  skills/hq/SKILL.md                     核心流程：要不要编排 → 侦察 → 规划 → 选档 → 选位置 → 控并发 → 派发 → 监控与调档 → 审核归并 → 记录数据 → 汇报
  skills/hq/calibration.md               选档校准表：5 维打分、T0–T4 档位、修正规则（复盘只调这个文件）
  skills/hq-retro/SKILL.md               /hq-retro 复盘：验证上次改动、出有证据的建议、生成改插件的提示词

阶段技能
  skills/hq-research/                    竞品调研（template.md 是报告格式）
  skills/hq-prd/                         需求文档（template.md 是文档格式）
  skills/hq-design/                      设计规范和高保真可点击原型（prototype-starter/ 是原型起步套件）
  skills/hq-arch/                        架构设计、详细设计和决策记录（diagram-style.md 是画图规范）
  skills/hq-plan/                        版本计划和任务清单（带预估档位）
  skills/hq-blueprint/                   一键把各阶段串起来跑完
  skills/hq-launch/                      上线检查：46 项清单、结论、起草上线材料

参考文档（skills/hq/references/）
  runtimes.md                            抽象能力、派发通道（A/B/C/D/W/F）通用规则和宿主索引
  federated-sessions.md                  F 通道（联邦多会话）：全局写锁与公共收敛文件矩阵、外部会话自闭环 SOP、三张协议卡片与收口自动接力
  scale-out.md                           大批量任务：按工作量分片、共享工具与归属、掉队再拆、分层校验、批量合入；推迟的功能及触发条件
  hosts/*.md                             各宿主的能力表、档位映射、安装调用、待核实项；kimi.md 为辅助执行者；antigravity.md 兼作宿主和辅助执行者
  brief-template.md                      子会话任务说明模板（含验证级别、检查点）与交付格式（含 BLOCKERS）
  blockers.md                            能力缺口协议：分类、补救手段、处理原则、预检、告知格式
  handoff-template.md                    本地会话交接提示词模板 & 新 HQ 司令部接班提示词模板（/hq --handoff）
  model-data.md                          全部模型的评测数据、来源和分档规则（选档依据）
  metrics-schema.md                      运行数据格式（JSONL，v1）和用量口径
  playbook-template.md                   项目经验手册 .hq/PLAYBOOK.md 的模板（含授权配置）
  roles/*.md                             角色卡（产品、设计、架构、开发、测试、安全、研究、运维、法务、运营增长、商务）
  stages/common.md                       阶段技能通用规则：产物目录、编号与追溯、模式、评审协议、决策优先级
  backlog-schema.md                      计划清单 backlog.json 的格式
  review-protocol.md                     审核收口办法：首轮全量、逐条分诊、轮次上限、迟到发现、F 通道收口（代码、文档、F 共用）
  dispatch.md                            自动派发和回收：协同分支、发布、派发器、收结果、限制
  modes/*.md                             可选模式（辅助执行者、常驻、按计划执行、联邦与外部任务包、汇报与安全停机），由 SKILL.md 第 0 步按需读取

脚本（skills/hq/scripts/）
  resources.sh                           资源探测（Linux cgroup v1/v2 与 macOS），输出还能新开几个本地任务
  federated-locks.py                     F 通道零依赖校验脚本：多批写界零冲突校验、公共收敛文件唯一归属、git diff 零越界审计与开工报备渲染
  cli-worker.sh、backends/*.sh           W 通道：在独立 git worktree 里后台运行各 CLI；每个 CLI 一个后端文件
  assist-config.py                       辅助执行者配置：读 codex 模型目录、推荐档位、写用户级或项目配置、校验
  metrics.py                             把运行数据汇总成指标报告（只读）；--export-anon 按白名单脱敏导出
  scale.py                               分片规则的可执行版：片数、掉队与重新规划、交付判定、测试范围、合入分组、失败定位
  runs-persist.sh                        把运行记录保存进仓库（专用分支 hq/runs 或当前分支）并取回
  backlog-check.py                       计划清单检查（只读）：编号、依赖、档位与分数、需求覆盖、暂缓任务、关键路径
  doc-check.py                           需求文档、竞品调研报告、架构文档、上线清单检查（只读）
  prototype-check.py、prototype-walk.mjs 可点击原型的静态检查和自动走查（走查需要 Playwright；都支持接管外来格式的原型）
  stage-status.py                        列出各阶段产物的状态（齐不齐、检查结果和错误原文、是否过期）；--require-ok 可做闸门；--trace 列出每条需求的页面与流程、模块和任务；--smoke-check 对同一构件、环境和范围复用通过的冒烟
  visual-diff.mjs                        连已在运行的页面按路由、视口、主题、角色截图（要 Playwright），以及任意两三组 PNG 的改前 / 批准目标 / 改后对照
  fetch-page.py                          用 curl 走会话代理抓取网页正文（宿主自带的抓取工具打不开时用）
  preflight.py                           第 1 步侦察里确定性的读取（PLAYBOOK、台账、仓库、CI 触发、资源、辅助配置、文档阶段），只读，输出 JSON
  coord.py、coord_exec.py                协同分支：发布、状态、同步、验收、返工、收回、取消、暂停；coord_exec.py 是执行端写开工标记和结果的小工具
  dispatch.py、cloud-backends/*.py       在你本机运行：认领已发布的任务包并启动云端会话；每个平台一个后端文件
  merge-gate.py                          归并前门禁（A/B/W/F 共用）：派发基线与候选提交比较、未提交项、增删改名两端、写界；same 确认还是审过的提交
  record.py                              运行记录：整批登记、交付状态分开记、收尾补事实只填判断、写入即校验、运行中告警、渲染台账任务表

维护仓库用（不随插件安装）
  .claude/skills/hq-update-models/       /hq-update-models：联网调研最新模型，更新对比表、支持的模型和推荐深度，验证后合并推送 main

适配器与安装
  scripts/bump-version.sh                发版：一次改齐各处版本号（--check 只核对）
  install.sh                             一键安装：自动检测工具、按最小目录集合复制技能，支持 --list/--update/--uninstall
  adapters/hosts.tsv、skill-dirs.tsv     宿主登记表和技能目录登记表（新增宿主加一行）
  adapters/tiers.tsv、render.sh          档位登记表和模板生成脚本（子代理模板的唯一来源）
  adapters/agent-dirs.tsv                子代理模板的安装目录登记表
  adapters/codex/、opencode/            各宿主的 hq-t0…hq-t4 子代理模板（生成）

文档、测试与仓库管理
  PROMPT.md                              不装插件时直接粘贴用的精简提示词
  CHANGELOG.md                           每条改动的原因、验收指标和验证状态
  docs/design-stages.md                  阶段技能设计草案和路线图
  docs/design-more-hosts.md              支持更多宿主的设计草案与路线
  tests/                                 各脚本的自测（假 CLI 在 tests/fixtures/）
  .github/                               issue 模板、PR 检查清单、全部自测的工作流（只能手动运行，平时在本机验证）
  LICENSE、CONTRIBUTING.md、SECURITY.md  许可、贡献指南、安全问题报告方式
```

## 自测

```bash
for t in tests/test_*.sh; do bash "$t" || echo "FAILED: $t"; done
python3 -m unittest discover tests
```
- `test_cli_worker.sh` 用 `tests/fixtures/fake-cli/` 下的假 `codex`、`claude`、`opencode`、`cursor-agent`、`dsh`、`agy` 测参数拼接和用量解析，不调用真实 CLI。`test_dispatch_*.py` 用本地裸仓库和 `tests/fixtures/fake-cloud/` 测协同分支和派发器，不联网。
- `resources.sh` 支持 `HQ_FAKE_CORES`、`HQ_FAKE_LOAD1`、`HQ_FAKE_MEM_TOTAL_MB` 等环境变量注入模拟读数，用来覆盖 GREEN/YELLOW/RED 各种情况；`HQ_FAKE_UNREADABLE=cores,mem_total,…` 模拟读不到的读数（UNKNOWN）。

## 待核实项与本机验证清单

本仓库的开发环境装不了 dsh 等工具，下面这些需要你在本机实测。结果请写进项目 `.hq/PLAYBOOK.md`（宿主映射）或提 issue。

**待核实**（详见各宿主文档第 5 节）：
- Codex：并发上限新旧配置名并存时的行为；Codex 云端会话的真实推送。（agent 模板加载、档位生效、监控、中止和用量读取已于 2026-12-12 实机核实，见 `hosts/codex.md` 第 8 节。）
- dsh：桌面端子代理模型路由设置的位置；并发上限配置键；非交互 CLI 命令（能否做 W 通道 worker）；`reasoning_effort` 取值范围；用量和成本的读取方式；中止子代理的方式；Schedule 的工具名。
- DeepSeek（路径二、三）：`CLAUDE_CODE_EFFORT_LEVEL=max` 是否覆盖 hq 按档位设的 effort。
- Claude Code：本地 CLI 发起云端任务（通道 D）的参数。
- OpenCode：`hq-t*` 子代理能否被识别、各档 `model#variant` 能否解析；中止子代理的方式；`opencode session export` 里的 token/成本字段；多个后台子代理同时运行时的权限审批。
- W 通道后端：`opencode run`、`cursor-agent -p` 在本机各跑一次 `start/status/usage/stop`，核对参数是否被接受、`usage` 是否有 tokens（cursor 的用量字段名未知）。
- Cursor：`--host auto` 装好后能否发现并触发 hq 技能；Cursor 是否也读 `~/.agents/skills`；`npx skills add` 是否带上 `scripts/` 和 `references/`。

**Codex 冒烟测试**：
```bash
codex --version
./install.sh --host codex --with-agents --model-map auto                       # 按本机模型目录生成 ~/.codex/agents/hq-t*.toml
echo "只回复 OK" | codex exec -m <模型> -c model_reasoning_effort=low -s read-only --json - | tail -3   # 看 turn.completed 的 usage 字段
cd <某个 git 仓库> && echo "列出仓库根目录文件" > /tmp/b.md
bash <路径>/cli-worker.sh start --id smoke --cli codex --model <模型> --effort low --brief /tmp/b.md --sandbox read-only
bash <路径>/cli-worker.sh status --id smoke; bash <路径>/cli-worker.sh usage --id smoke   # tokens 不应为 null
```
在 codex 里让它列出可用 agent，确认 hq-t0…hq-t4 被识别。

**dsh 跑一次小任务**（DeepSeek 路径一，推荐）：`./install.sh --host dsh`（或已装 codex 则跳过），然后：
- 在桌面端开启子代理模型选择；
- 运行 `list_subagent_models`，按 `hosts/dsh.md` 第 3 节把 T0–T4 映射到返回的路由，写进 `.hq/PLAYBOOK.md`；
- 运行 `/hq` 跑一个小任务（一个 T0、一个 T3），核对子代理实际用的模型和思考深度与档位映射一致，并记下用量能否读到。

**DeepSeek 后端跑一次小任务**（路径二）：按 `hosts/deepseek.md` 设好环境变量，在一个小仓库里运行 `/hq` 做一个 T0 任务和一个 T3 任务，然后核对：
- 子代理实际用的模型：T0 和 T3 都应为 flash（按 `hosts/deepseek.md` 设 `ANTHROPIC_DEFAULT_OPUS_MODEL`；`CLAUDE_CODE_SUBAGENT_MODEL` 不要设）；
- effort：分别在设与不设 `CLAUDE_CODE_EFFORT_LEVEL=max` 时各跑一次，比较用时和用量，判断档位的思考深度是否被覆盖；
- 用量：`.hq/runs/*.jsonl` 的 tokens 与 DeepSeek 控制台账单是否对得上（cost_usd 按 Claude 价格算，不可信）。

## 已知限制

- dsh、DeepSeek 后端以及 OpenCode/Cursor 都还没有实机运行数据（Codex 原生子代理已实机核实），见上一节。Cursor 目前只是基础支持，档位不生效；OpenCode 的子代理和主会话共用工作目录，改代码的任务靠 hq 先建 worktree 隔离。
- 本地 CLI 能否直接创建云端子会话，取决于 CLI 版本（见 runtimes.md 的通道 D）。这类子会话监控能力较弱。需要强监控时，把主会话放在云端，再通过“连接电脑”处理本地任务。
- 进程内子代理和主会话共享同一台机器，资源保护只能控制派发节奏，没法限制子代理自己调用的进程。所以任务说明里的并行度限制很重要。
- 进程内子代理的返回结果只有 token 总数、分不出缓存读取，这类任务的 `tokens` 记为空，总数另记在 `tokens_incl_cache_read`、报告单独统计（另一口径，不与 tokens 相加），成本比较以云端子会话的 `cost_usd` 为主。
- 难度分档表是经验默认值，可以按你的账户和实际体验在 `skills/hq/calibration.md` 里调整；更推荐用 `/hq-retro` 按数据调整。

---

## 许可与商用

本项目以 [Apache License 2.0](LICENSE) 加 [Commons Clause](https://commonsclause.com/) 条件授权。下面是通俗摘要，**以 [LICENSE](LICENSE) 正文（英文）为准**。

- **任何人都可以免费使用**：个人、公司内部、商业项目都行。可以修改，也可以免费再分发，分发时保留许可文本和版权声明，并带上 Commons Clause 条件。
- **不可出售**：不得把本项目（或基于它的衍生品）打包出售，也不得收费提供价值主要来自本项目的产品或服务，包括收费的托管、咨询和技术支持。
- **作者不受此限**：作者自己可以出售、上架插件或技能市场、收费提供技术支持。想合作或购买服务，请在 [Issues](https://github.com/lostoy0/hq-orchestrator/issues) 联系作者。
- **不是 OSI 意义上的“开源”**：因为有上面的限制，本项目属于源码公开（source-available）。

参与贡献见 [CONTRIBUTING.md](CONTRIBUTING.md)，安全问题见 [SECURITY.md](SECURITY.md)。
