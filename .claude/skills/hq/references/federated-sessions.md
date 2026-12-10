# F 通道：联邦多会话并行协议（Federated Multi-Session）

当主会话所在宿主**无法从当前会话直接派生独立云端容器/VM**（典型如 Antigravity 远程云端 devbox：典型 `2 vCPU / 7.8 GiB RAM`、共享同一 Docker daemon、单会话子 Agent 生命周期上限 20，没有 B 通道），单靠往一个容器里硬堆子 Agent 会触发 OOM、Docker 争抢或 20 上限。

**解法**：用 **1 个 HQ 司令部主会话 + N 个由用户手动开启的独立外部执行会话** 组成联邦并行（F 通道）——每个外部会话独享自己的独立容器/主机，内部自行拆 4–6 路 worktree 并行开发、独立只读审查、跑本地 CI 并推送，主会话通过全局写锁与三张标准化极简通信卡片完成零冲突编排与自动接力。

> 适用范围：优先用于 Antigravity 远程云端容器；本地 Antigravity、Claude Code、Codex 等宿主需要跨机器或跨多容器突破单机上限时也可叠加使用。

---

## 1. 全局写锁与公共收敛文件矩阵（Global Write-Lock Protocol）

### 1.1 HQ 独占文件（永远仅由 HQ 主会话写入）

下列调度与状态文件**严禁任何外部会话修改、创建或格式化**：
- 台账与看板：`.hq/LEDGER.md`、`BOARD.md`
- 联邦锁表：`.hq/federated-locks.json`
- 交接手册：`.hq/handoff-hq.md`（或项目 PLAYBOOK `federated.handoff_file` 指定的路径，如 `01-orchestrator-handoff.md`）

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

---

## 2. 外部会话自闭环标准（External Session Self-Closed-Loop SOP）

每个外部会话（`S1`、`S2`…）必须在自己独立容器内完整走完以下 8 步，再向 HQ 汇报收口：

1. **对齐基线**：`git fetch origin && git pull --rebase origin <目标分支>`。
2. **容器内并行开发**：按本容器规格拆 **4–6 路**独立 git worktree（建议放仓库外路径如 `/tmp/hq-wt-<子任务id>`，避免污染主工作区），每路严格遵守本会话获授的独占写界与公共收敛文件清单。
3. **写界自检**：合并本会话各子任务前，核对 `git diff --name-only <基线>..HEAD`，确认 **100% 落在声明写界与已获授公共收敛文件内**，零触碰 HQ 独占文件与未授权公共文件。
4. **独立只读安全/质量审查**：在本会话内另派 **1 个独立只读审查子 Agent**——**绝不传入实现者的自评摘要或结论，只给代码 diff 与验收标准**；发现问题就修并复审，直至 **`0 Critical / 0 High / 0 Medium`（`VERDICT: PASS`）**。
5. **全量本地 CI**：跑本批次所需的类型检查、单测、lint 与集成测试。若涉及 Docker 集成测试，强制用 `flock`（如 `flock /tmp/hq-docker-it.lock <测试命令>`）串行容器防 OOM；**严禁执行 `docker volume prune`**。
6. **变基推送**：`git fetch origin <目标分支> && git rebase origin/<目标分支>`，按 PLAYBOOK `federated.push_policy` 推送（默认 `direct` 直推目标分支；设为 `branch` 时推送 `hq/<会话id>` 由 HQ 审后合入）。禁止强推他人提交。
7. **清理工作区**：删除本会话创建的全部临时 worktree 与临时分支，执行 `git worktree prune`。
8. **输出收口卡片**：最后一条消息严格输出标准 `【HQ 同步汇报卡片】`（可运行 `scripts/federated-locks.py render-report --kind sync ... --markdown` 生成），方便用户 1 秒复制回 HQ。

> **中途快捷汇报与安全刹车**：外部会话运行中或完工后，用户随时可发 `/hq --report`（只读即时生成 `【HQ 同步汇报卡片】`/`【HQ 释放锁报备】`，不中断执行）或 `/hq --stop [--push|--no-push|--now]`（在最近安全边界停下 → 校验并推送已验证提交或将半成品推到 `hq/wip-<会话id>` 备份 → 清理 worktree 且不碰 HQ 独占文件 → 自动输出 `DONE`/`PARTIAL` 同步卡片或释放锁卡片，详见 `SKILL.md`「状态汇报与安全停机」）。

---

## 3. 三张标准化极简通信协议卡片与成对下发规则

### 3.0 成对下发规则（HQ 必须遵守）

HQ 每次通过 `/hq --pack [N]`、`/hq --fed` 或收口自动接力输出外部会话批次（`S1..Sk`）时：
1. 先用 `python3 <scripts>/federated-locks.py check-plan --file <锁表> --plan <计划JSON>` 核验零冲突；
2. 对每个外部会话输出**完整自包含的启动提示词**（外部会话看不到 HQ 上下文，必须写清仓库/分支、独占写界、禁止修改列表、公共收敛文件归属、验收标准、自闭环 8 步 SOP、汇报卡片模板，并附一句“运行中随时可用 `/hq --report` 出卡片、`/hq --stop` 安全刹车收口”）；
3. **在每条启动提示词下方同步配好可直接 1 秒复制的 `【HQ 开工报备】` 文案（单项版），多于 1 批时在末尾再附一份「多批组合版」**（可用 `federated-locks.py render-cards --markdown` 生成）。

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

**多批组合版模板**：
```text
【HQ 开工报备】
- 会话ID: S1 | 任务: T-101, T-102 | 分支: main | 独占写界: apps/api/** | 公共收敛文件: openapi/
- 会话ID: S2 | 任务: T-103 | 分支: main | 独占写界: apps/web/** | 公共收敛文件: none
```

**HQ 自动响应（对应 `/hq --lock`）**：
1. 逐条运行 `federated-locks.py lock --file <锁表> --id <id> --writes <写界> [--convergent <收敛文件>] --tasks <任务> --branch <分支>`；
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
目标分支与提交: main @ <base_sha>..<head_sha>
改动文件数与摘要: <git diff --stat 末尾行>
独立只读审查: VERDICT: PASS (0 Critical / 0 High / 0 Medium)
本地CI验证: <命令与通过结果摘要>
清理状态: worktree 与临时分支已清理
衍生/遗留风险: none
```

> 兼容说明：省略 `收口状态` 与 `未完成任务` 两行的旧卡片默认按 `收口状态: DONE`、`未完成任务: none` 处理。外部会话可用 `scripts/federated-locks.py render-report --kind sync ... --markdown` 一键生成。

**HQ 自动响应（对应 `/hq --sync`）**：
1. `git fetch origin && git pull --ff-only`（或拉取对应 `hq/<id>` / `hq/wip-<id>` 分支）；
2. 运行 `federated-locks.py audit --file <锁表> --id <id> --repo . --range <base_sha>..HEAD` 执行 **`git diff --name-only` 零越界审计**：
   - 若存在 `hq_exclusive` 或 `outside_scope` 越界：暂停自动释锁，列出越界文件并决定回退/剥离或补审；
   - 零越界且审查/CI 证据齐全（`DONE`）：运行 `federated-locks.py unlock --file <锁表> --id <id> --reason done`，更新台账、看板与 `.hq/runs/<run_id>.jsonl`（`channel: "F"`）；
   - 若 `收口状态: PARTIAL` 且零越界：运行 `federated-locks.py unlock --file <锁表> --id <id> --reason partial`，将 `完成任务` 标 `DONE`，把 `未完成任务` 及其中断点回流 `READY` 队列以便重派；
3. **自动接力（`federated.auto_relay: true` 时默认开启）**：**不等用户追问**，立即重算 DAG 新解锁任务（含 `PARTIAL` 回流任务），调 `federated-locks.py check-plan` 与 `render-cards`，直接输出下一批可顶替该空位的**成对启动包（启动提示词 + 单项/组合 `【HQ 开工报备】`）**；若 DAG 已全部排空或仅剩本机专属线，明确说明。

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
1. 运行 `federated-locks.py unlock --file <锁表> --id <id> --reason <aborted|timeout|blocked|paused>` 立即释放其写锁与公共收敛文件；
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

零外部依赖（纯 Python 3 标准库），默认输出 JSON；退出码：`0` 通过、`1` 冲突/越界/锁不存在、`2` 参数或文件非法。

| 子命令 | 作用 |
|---|---|
| `init --file <锁表> [--hq-exclusive a,b] [--convergent c,d] [--force]` | 初始化或更新锁表结构（默认保留已有活跃锁） |
| `check-plan --file <锁表> --plan <plan.json \| ->` | 校验候选批次之间及与现有活跃锁是否零写界重叠、零触碰 HQ 独占文件、公共收敛文件唯一归属 |
| `lock --file <锁表> --id <S1> --writes <csv> [--convergent <csv>] [--tasks <csv>] [--branch <br>] [--note <str>]` | 校验通过后原子写入活跃写锁；冲突时返回码 1 且不改动文件 |
| `audit --file <锁表> --id <S1> [--repo <dir>] (--range <base..head> \| --files <csv> \| --files-file <path>)` | 核验实际改动文件 100% 落在声明写界+收敛文件内且未触碰 HQ 独占文件 |
| `unlock --file <锁表> --id <S1> [--reason done\|aborted\|timeout\|manual]` | 释放活跃锁并记入 `history` |
| `status --file <锁表> [--markdown]` | 输出当前活跃锁与公共收敛文件归属（JSON 或 Markdown 表） |
| `render-cards --plan <plan.json \| -> [--file <锁表>] [--markdown]` | 校验计划无冲突后生成单项版 + 多批组合版 `【HQ 开工报备】` 文案 |
| `render-report --kind sync\|release --id <S1> [--status DONE\|PARTIAL] [--repo <dir> --base <ref>] [--markdown]` | 自动从 git 提取提交区间、`diff --stat` 摘要与 worktree 状态，生成标准 `【HQ 同步汇报卡片】`（`DONE`/`PARTIAL`）或 `【HQ 释放锁报备】` |
