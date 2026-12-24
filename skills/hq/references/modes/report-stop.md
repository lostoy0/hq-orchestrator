# 状态汇报与安全停机（`/hq --report`、`/hq --stop`）

本文件由 `SKILL.md` 第 0 步按需读取。文中“第 N 步”指 `SKILL.md` 的步骤；铁律、质量门槛、停止条件和授权表以 `SKILL.md` 为准，这里不重复。

这两个是**控制命令**，收到后立即按本文件执行，**绝不进入第 1–10 步拆任务或派新子会话**。同时适用于 HQ 主会话（单批/常驻/联邦）、F 通道外部会话（`S1..Sk`）与普通会话。

| 命令 / 参数 | 中文短句触发 | 语义与行为 |
|---|---|---|
| `/hq --report [final]` | “出汇报”“生成状态汇报”“出同步卡片”“出终止汇报”“出完工汇报” | **只读快照，不中断在跑任务、不改代码、不提交推送**。按当前会话角色自适应输出可直接复制的进度/完工/终止汇报文案或协议卡片；带 `final`（或说“出终止汇报”/“出完工汇报”）按最终收口口径补齐已完成、未完成中断点与遗留风险 |
| `/hq --stop [--push] [--no-push] [--now]` | “安全停下”“做到这就停”“收口并推送”“优雅退出”“停止并汇报” | **6 步安全刹车收口（Graceful Drain & Land）**：在最近安全边界停下 → 停止派发与自动接力 → 分级校验与提交推送 → 更新状态与进度、清理 worktree → 保留零损耗恢复能力 → 输出标准终止/同步汇报文案 |

## 1. `/hq --report [final]`（按会话角色自适应）

- **HQ 主会话（单批 / `--stay` / `--fed`）**：
  - 读取 `.hq/LEDGER.md`、`git status`、`git log -n 5 --oneline`；若存在联邦锁表则运行 `python3 <scripts>/federated-locks.py status --file <锁表> --markdown`。
  - 输出精简、可直接复制转发的「**HQ 状态汇报**」：
    1. **总目标与最初任务完成度**（明确标出最初任务是否已全部完工、对应分支与最新 commit SHA）；
    2. **已完成清单与验证证据**；
    3. **进行中 / 阻塞 / 待处理**（含本机专属线 `needs_local`）；
    4. **活跃外部锁与公共收敛文件归属**（联邦模式下）；
    5. **未完成中断点、遗留风险与下一步建议**（带 `final` 时按最终终止口径逐项列出；最初任务已全完工时明确声明“最初任务已全部完成，等待下一步指令”）。
- **F 通道外部执行会话（`S1..Sk`）**：
  - 核对 `git status`、当前分支与已推送提交区间、worktree 清理状态、独立审查与本地 CI 记录。
  - 若已有推送提交：优先调用 `python3 <scripts>/federated-locks.py render-report --kind sync --id <会话ID> --status <DONE|PARTIAL> --tasks <已完成> [--remaining <未完成>] --repo . --base <目标旧提交> --review "<审查结论>" --ci "<CI摘要>" --cleanup "<清理状态>" --risks "<风险或 none>" --markdown`（`<目标旧提交>` 取推送前终检的 `git merge-base HEAD origin/<目标分支>`，不是派发基线；脚本不可用时按 `references/federated-sessions.md` 卡片 2 模板填写），输出可直接 1 秒复制回 HQ 的 `【HQ 同步汇报卡片】`。
  - 若尚未推送任何提交且已中止/阻塞：调用 `federated-locks.py render-report --kind release --id <会话ID> --reason <aborted|timeout|blocked|paused> --remote-status "<未推送 | 已推送至 hq/<会话ID>（未合入）>" ... --markdown` 输出 `【HQ 释放锁报备】`。
- **普通非 HQ 会话**：不切入司令部编排，直接结合本会话已完成工作、`git status` 与最近提交生成结构化「当前状态 / 完工 / 终止汇报文案」。

## 2. `/hq --stop [--push] [--no-push] [--now]`（6 步安全刹车收口 SOP）

1. **立即停派（Stop Dispatching）**：禁止再派发任何新子任务或新批次，关闭本次 `auto_relay` 自动接力，取消所有未触发的巡检定时器（`schedule_checkin` / `manage_task`）。发布过任务包（有协同分支）时再运行 `coord.py pause --reason "<原因>"`，让各台机器的派发器都不再启动新任务；没写成功就如实告诉用户。已在云端跑的任务不会因此停下，要说清楚。
2. **停在最近安全边界（Safe Checkpoint）**：
   - 默认模式：正在收尾的短原子操作（单文件收尾、正在跑完的测试、最后一步合并）等它到达干净边界再落袋；长任务/多阶段子会话立即发收口消息要求交付当前已完成部分（`PARTIAL`），不再进入下一阶段。
   - 带 `--now`（或说“立刻停”）：不等任何在跑任务收尾，立即 `stop_worker`（Antigravity 本地形态 `kill` 前先 `git branch -f hq/<id>` 保全子代理已有提交）。
   - **安全红线**：严禁在文件写到一半、语法报错或冲突未解决的状态直接提交到主分支。
3. **验证与分级提交推送矩阵（Verify & Land）**（推送、保存、清理以 `SKILL.md` 授权表为准，本步只写 `--stop` 时的顺序和取舍）：
   - **未完成或未过对应级别校验的半成品**：任何情况下**严禁直推默认主分支（`main`/`master`）**；除非用户指定 `--no-push`，否则提交并推送到安全备份分支 `hq/wip-<run_id或会话id>` 保全进度，汇报标 `PARTIAL` 并写明分支与中断点。
   - **干净且通过对应级别本地校验的可交付改动**：
     - 带 `--no-push`：只做本地提交，不推送远程；
     - 带 `--push`（或中文明确说“推主分支”/“提交并推送”）：视为本次显式授权，先 `git fetch && git rebase`（或安全合入，严禁 `--force` 覆写他人提交）后推送当前/目标主分支；
     - 未带 `--push`/`--no-push` 时按项目 PLAYBOOK 授权自动决策：
       - HQ 侧 `merge_default` 为 `hq` 或 `auto-if-gates-pass`、或外部会话侧 `federated.push_policy: direct`（只限 `DONE`，见下）、或本次仅更新状态/文档记录文件时 → **直接提交并推送目标分支（如 `main`）**；
       - HQ 侧 `merge_default: ask` 且含代码改动时 → 合入并推送集成分支 `hq/integration`（或 `hq/<id>`），并在汇报末尾给出一行可直接确认的合入主分支命令，不越权直推 `main`。
     - **F 通道外部会话直推目标分支**：只在 `DONE` 时、变基后写界终检通过才推（`git status --short` 无输出，`federated-locks.py audit --file <锁表> --id <会话ID> --repo . --target origin/<目标分支> --candidate HEAD` 零越界；之后又提交或变基就重做）；被拒就重新变基、验证、终检。`PARTIAL`、终检做不了或反复推不上时改推 `hq/<会话ID>`。
4. **更新状态与进度 + 清理临时资源**：
   - **HQ 主会话**：更新 `.hq/LEDGER.md`（常驻模式头部改为 `mode: off`，将未派发或中断的 `PARTIAL` 任务记入“待办池”并标明中断点与分支）、补全 `.hq/runs/<run_id>.jsonl`（`runs_persist` 开启时照常保存；带 `--no-push` 时用 `save branch --no-push`，远端零写入）、同步更新项目看板（如 `BOARD.md`）与 `backlog.json`（如有）；清理本会话已归并的临时 worktree（未交付的不清理，见授权表）；**严禁误删仍在运行的活跃外部联邦锁**（完整保留在 `.hq/federated-locks.json`，供后续 `/hq --sync` 或新 HQ 接管）。
   - **F 通道外部会话（`S1..Sk`）**：**严格遵守 HQ 独占红线，严禁触碰看板、台账、锁表与交接手册**；删除本会话创建的、提交已推送（或能从保留的引用恢复）的临时 worktree 与临时分支，执行 `git worktree prune`；没推上去的（含 `--no-push`）保留，在卡片里写本地 SHA 和路径（授权表“清理”一行）。
5. **保留零损耗续跑能力**：不销毁台账、锁表和交接上下文；之后随时可发 `/hq --stay`（或 `/hq --stay --fed`）无缝恢复，或发 `/hq --handoff` 移交新 HQ。
6. **输出标准收口/终止汇报文案**：
   - **HQ 主会话**：输出精简「最终 / 终止汇报」（最初任务完成度、已提交/推送的分支与 SHA、验证结果、未完成项与中断点、当前活跃外部锁表、后续建议或是否需要 `/hq --handoff`）；
   - **F 通道外部会话**：本次已推送有效提交（无论 `DONE` 还是 `PARTIAL`）→ 调用 `federated-locks.py render-report --kind sync --status <DONE|PARTIAL> --base <目标旧提交> --cleanup … --risks … ... --markdown`（参数同第 1 节）输出 `【HQ 同步汇报卡片】`；未推送任何提交 → 调用 `federated-locks.py render-report --kind release --reason paused --remote-status 未推送 ... --markdown` 输出 `【HQ 释放锁报备】`，方便用户 1 秒贴回 HQ 释锁。
