# 联邦多会话模式与快捷命令（`/hq --fed`、`/hq --pack`，F 通道）

本文件由 `SKILL.md` 第 0 步按需读取。文中“第 N 步”指 `SKILL.md` 的步骤；铁律、质量门槛、停止条件和授权表以 `SKILL.md` 为准，这里不重复。

两种用法：
- **跨模型外部任务包（`/hq --pack`，任意宿主，不用先开 `--fed`）**：本机资源有限开不了太多会话、云端会话调不了其他厂商的模型、单个模型额度不够时，HQ 一条命令拉出一批可并行的任务包，用户手动发给任意厂商、任意机器上的会话执行（同一个 git 仓库，各自开 worktree），执行端完工后输出同步卡片贴回 HQ，由 HQ 审核归并。协议见 `references/federated-sessions.md` 第 0 节。
- **联邦司令部（`/hq --fed`）**：宿主无法派生独立云端容器（如 Antigravity 远程云端 devbox，无 B 通道、单容器受限且单会话子 Agent 上限 20），或需要 1 个 HQ + N 个用户开启的独立容器外部会话零冲突常驻并行时启用。

完整协议、全局写锁与公共收敛文件矩阵、外部会话自闭环 8 步 SOP 与三张卡片模板见 `references/federated-sessions.md`。所有写锁校验、越界审计与报备卡片生成一律调 `scripts/federated-locks.py`（不靠肉眼比对）。

| 命令 / 触发方式 | 中文短句 / 卡片自动触发 | 行为 |
|---|---|---|
| `/hq --fed`（等价 `--federated`，可与 `--stay`/`--backlog` 组合，如 `/hq --stay --fed`） | “进入联邦司令部模式”“开启联邦并行”“联邦模式” | 启用联邦司令部模式：开启全局写锁（默认 `.hq/federated-locks.json`；锁表不存在时先运行 `federated-locks.py init --file <锁表> --hq-exclusive <hq_exclusive_files> --convergent <convergent_files> --handoff-file <handoff_file>`，其他子命令不建表）、成对下发（启动提示词 + 可 1 秒复制的【HQ 开工报备】单项版 & 多批组合版）、以及收口自动接力（`auto_relay: true`） |
| `/hq --pack [N] [--model <平台名,…\|auto\|模型名>] [--push branch\|direct] [--sop lite\|full] [目标]` | “拉一批并行任务”“出 N 个外部任务包”“打包 N 组启动包”“生成外部会话包”“打包几个任务给别的模型做，用 <模型>” | **任意宿主可用**（锁表不存在就先 `init`）。带目标先规划，不带就取 READY 队列/待办池/backlog。N 默认 `min(5, 零冲突可并行就绪数)`，活跃锁和预留包计入。每包按难度打分选档：模型默认当前会话模型（`--model codex,antigravity` 这种平台名或列表原样写进计划的 `model`，脚本逐包选出具体模型并列备选；`--model auto` 按映射逐包推荐，可跨厂商；`--model <模型名>` 所有包锁定同一个模型），思考深度按档位和该模型查 `tier_effort.py`（计划里写 `kind`、`risk`，不写 `effort`，脚本补；弱于档位自动标 ⚠）；**不因 N 降档**。运行 `check-plan`、`render-prompt`（HQ 只写任务说明，其中“背景与入口”按需内联入口、命令和基线（执行端的工作区是新建的），缺了输出带 `cold_start` 提示；提示词由脚本按模型中立模板生成：不含模型名、厂商名、思考深度设置和宿主专有命令，有 ⚠ 先改说明）与 `render-cards --reserve` 后逐包输出：包头（档位、推荐模型/深度及该执行端的设置方法、预计用时、理由）+ 自包含启动提示词（默认 `lite`：一个会话一个 worktree，推 `hq/<id>`，不直推目标分支）+ 单项【HQ 开工报备】，末尾附组合版；同时落盘 `.hq/packs/<pack_id>/`。详见 `federated-sessions.md` 第 0 节 |
| `/hq --pack … --publish [--where auto\|local]` | “发布任务包”“自动派发这批” | 选任务和选档同上，但不输出提示词和卡片，改用 `coord.py publish` 推到协同分支 `hq/dispatch`，由用户本机的派发器启动云端会话；标明必须本地的任务，和 `--where local` 的整批，在用户本机跑。不能和 `--push direct` 同用。见 `references/dispatch.md` 第 2 节 |
| `/hq --dispatch [--once\|--watch\|--dry-run\|--status\|--stop\|--resume] [--only <平台>]` | “派发任务包” | 用户本机运行 `dispatch.py`，参数原样传入。见 `references/dispatch.md` 第 3 节 |
| `/hq --sync [--status\|--watch]`（不带卡片） | “看看任务包状态”“收结果” | 先运行 `coord.py sync`（`--status` 只读，用 `coord.py status`；`--watch` 等到有变化再收），从协同分支读结果，流程见 `references/dispatch.md` 第 4–6 节。协同分支不存在时按下面贴卡片的办法 |
| `/hq --lock` | 直接粘贴 `【HQ 开工报备】` / “开工报备”“登记外部锁” | 运行 `federated-locks.py lock` 核查零重叠与公共收敛文件唯一归属（同 ID 的预留包转为活跃锁，写界和收敛文件取预留与卡片的并集，卡片里的 `执行模型` 用 `--model/--effort/--executor` 记下），落盘写锁并更新台账（按项目约定推送），**不打断 HQ 自身正在运行的子 Agent** |
| `/hq --sync` | 直接粘贴 `【HQ 同步汇报卡片】` / “同步外部会话”“收口接力” | `git fetch`（`push_policy: branch` 时取 `hq/<id>`）→ **合并前**过归并前门禁 `merge-gate.py check --lock-file <锁表> --id <id> --base <派发基线> --candidate <候选> [--target origin/<目标分支>]`（与第 8 步同一个入口；直推模式取法见 `federated-sessions.md` 第 3 节；通过前不 `merge`、不 `pull`）→ 卡片只是声明（`未提供` 或互相矛盾的栏按没有证据处理），按第 8 步审核（外部执行端按辅助执行者标准，超过约 150 行或 T3+ 另派只读独立审核；收口按 `references/review-protocol.md` 第 8 节）→ `merge-gate.py same` 确认还是审过的提交后按 `merge_default` 合入 → 释锁（`DONE` 用 `unlock --reason done`；`PARTIAL` 用 `unlock --reason partial`，**逐项算**：`record.py mark --claimed PARTIAL --items <完成任务> --remaining <未完成任务>`，逐项核对后 `--accepted --items <通过的项>`，未完成的回流）→ 合入后 `record.py ready` 列出新解锁任务和回流项（只有验收通过且提交已集成的任务或子项才解锁后继），`record.py finish` 记 `channel: "F"`（`model` 记 `<执行端>:<模型>`）→ **`auto_relay: true` 时不等用户追问**，按 `ready` 的结果直接输出下一批可顶替空位的成对启动包 |
| `/hq --unlock <id>` | 直接粘贴 `【HQ 释放锁报备】` / “释放锁”“外部会话中止”“这个包不做了” | 运行 `federated-locks.py unlock` 释放异常/中止外部会话的写锁（没开工的预留包用 `--reason cancel` 撤销），将未完成任务回流就绪队列 |
| `/hq --handoff` | “生成接班提示词”“司令部交接” | **先收口**：`record.py close` 必须退出码 0，并核对已合入的任务都是 `integrated=true`（不是就再 `finish` 一次后重跑 `close`），没通过不交接。还在做的先 `record.py mark --task <id> --handed-off`，没开工就取消的 `--cancelled`，都不算缺记录；新 HQ 用同一个任务号登记接着做，审核发现的问题来自上一批已收尾的任务时，`found_issues[].origin_task_id` 写 `<run_id>/<task_id>`。然后运行 `federated-locks.py status --markdown`，按 `references/handoff-template.md` 第 2 节更新 `federated.handoff_file` 并输出含最新活跃锁表、公共收敛文件与宿主并发策略的新 HQ 一键接班提示词 |

- **持久化配置**：写在 `.hq/PLAYBOOK.md` 授权区的 `federated:` 区块（`enabled`、`auto_relay`、`push_policy`、`lock_file`、`handoff_file`、`hq_exclusive_files`、`convergent_files`、`host_concurrency`、`pending_ttl_h`，以及自动派发用的 `dispatch_*`、`relay_*`，见 `references/playbook-template.md`）；`/hq --pack` 的 `push_policy` 默认 `branch`（命令里 `--push direct` 才直推），`--fed` 沿用 PLAYBOOK 的设置；新 HQ 接班读取即可 100% 继承全部规约。
- **HQ 独占红线**：看板/台账/锁表/交接手册永远只由 HQ 主会话写入，外部会话严禁触碰；审计发现越界时暂停释锁并上报处理。
- **外部会话侧快捷收口**：在独立开启的外部联邦会话（`S1..Sk`）内，用户可随时执行 `/hq --report` 即时生成可复制的 `【HQ 同步汇报卡片】`/`【HQ 释放锁报备】`，或执行 `/hq --stop` 在最近安全边界停下、校验推送并清理 worktree 后自动吐出对应卡片（见 `references/modes/report-stop.md`）。
