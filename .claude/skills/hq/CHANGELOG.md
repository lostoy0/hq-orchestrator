# 更新记录

## 格式说明

按版本倒序。每个版本下面，**每条改动**都写下面几项：

- **改动**：改了什么（到文件和段落）。
- **原因/假设**：为什么改；预期会带来什么变化。
- **验收指标**：之后用哪项指标、达到什么数值才算有效（来自 `skills/hq/scripts/metrics.py` 的报告）。
- **验收判定**（v0.11.0 起，能写就写）：同一指标的机器可判定写法，如 `` `quality.overall.rework_rate <= 0.2 n>=10 since=0.11.0` ``，`/hq-retro` 用 `metrics.py --check-changelog` 直接判定。语法见 `skills/hq/references/metrics-schema.md`“CHANGELOG 验收判定”。
- **验证方式**（2026-12 起，新条目必写）：下面三种之一。一条改动有几类条件时按最慢的那类写（观察 > 指标 > 回归）。
  - `回归`：固定回归测试覆盖了验收指标的**全部**条件，且已实跑通过。写明测试和结果，如“回归：`tests/test_x.py`（改前 12 个失败，改后通过）”。**合入即结案**：下次 `/hq-retro` 建议把状态改为“已验证”。验收指标里还有要等数据、要观察或要人工核对的条件时不能写回归。
  - `指标`：要等运行数据。能写验收判定表达式就写，不强制；写不出就写“不适用”和原因，复盘用改动前后的报告人工判定。
  - `观察`：只能观察（如“之后的复盘里不再出现 X”）。写到期，如“观察，到期 2027-03-15”或“观察，到期 v0.26.0”（版本按 CHANGELOG 里已发布的最新版本算）。到期仍没观察到，状态改为“待验证（未观测、暂缓）”，**不算已验证**；没出事不等于验证过，不自动结案。
- **状态**：`待验证` / `已验证` / `已撤回`。观察类到期未观测的写 `待验证（未观测、暂缓）`；超过主版本周期或 60 天未观测的无验证方式旧条目，经用户确认后可标 `待验证（历史冻结）` 分区展示（不算已验证）。
- **复盘报告**：对应的 `.hq/retro/<日期>.md`；没有就写“无（人工改动）”。
- **复盘记录**（可选，由 `/hq-retro` 的回传提示词追加）：状态没变、但复盘拿到了新证据时，追加一行“`<日期>` `<结论>`：`<证据>`”（如样本从 1 个增到 2 个、待人工核对的条件核对了一部分），不改状态。

规则：

- 一条改动只撤回了一部分时，状态仍写“待验证”，括号里写明撤回了哪部分（复盘工具只认三种状态）。
- 新改动一律先标“待验证”。`/hq-retro` 按验证方式核对后，才改为“已验证”或“已撤回”。2026-12 之前的旧条目没有验证方式，照旧按验收指标人工判定，不批量改状态。
- 撤回时保留原条目，只改状态，并在原因里写撤回理由，不要删除；写明是“已改回”还是“只撤回效果说法、代码保留”。
- 改动不能以牺牲质量门槛（不漂移、验证到位、问题少）换取省钱。返工率或问题数上升的改动要撤回。
- 跨项目状态冲突：若条目已被其他项目回写且与新复盘结论冲突，禁止静默反转状态，须标注“跨项目冲突，待维护者裁决”并保留双方复盘依据。

---

## v0.38.1（2027-01-02）

### 本机资源紧张只提醒，不再拦截派发或停掉任务
- **改动**（`skills/hq/scripts/dispatch.py` 的 `local_gap`、新增 `local_warning`；`skills/hq/scripts/resources.sh` 头注释；`skills/hq/SKILL.md` 第 5 步、第 4 步分片一条和规则 8；`references/runtimes.md`、`references/dispatch.md`、`references/hosts/{claude-code,codex,dsh,opencode,generic,antigravity}.md`）：
  - `dispatch.py`：本机任务不再因 `resources.sh` 的 `new_local_slots` 为 0 而等待；资源紧张时照常启动，并输出“本机资源紧张”提醒（预演输出也带）。仍保留授权（`--allow-local`）和 `--max-local` 两个限制。
  - `SKILL.md` 第 5 步：本地槽位改为“本地资源”，`YELLOW`/`RED`/`UNKNOWN` 照常派发，只在计划通知、台账“资源基线”和汇报里提醒；不再因资源停派、排队或 stop_worker 停掉已启动的任务。宿主并发上限、远程并发、预算、`--limit` 不变。`SKILL.md` 行数减少，没有变长。
  - 各宿主文档和 `runtimes.md`：并发上限不再取 `resources.sh` 槽位的较小值，改为只提醒。
- **原因/假设**：用户要求（2027-01-02）资源检测只给警告，不限制任务执行。预期：资源紧张时任务照常启动，警告仍可见；用户自己决定是否减并发。
- **验收指标**：资源紧张时 `dispatch.py` 照常启动本机任务并输出“本机资源紧张”提醒；`SKILL.md` 第 5 步不再要求按 `resources.sh` 停派、排队或停任务。
- **验收判定**：不适用：是否拦截由回归测试覆盖，不在运行记录字段内。
- **验证方式**：回归（`tests/test_dispatch_run.py`、`tests/test_dispatch_where.py`、`tests/test_resource_advisory.py` 改前失败，改后通过）
- **状态**：待验证
- **复盘报告**：无（人工改动，来自用户要求）

---

## v0.38.0（2027-01-02）

### 非 inherit 模型缺 effort 警告与 lint 检查，审核 defer 漏写 followups 提醒
- **改动**（`skills/hq/scripts/record.py`、`skills/hq/scripts/metrics.py`）：
  - `register()`（含 `--retry`）、`finish()` 与 `close()` 在指定了非 `inherit`/`unknown` 模型却缺 `effort` 时输出警告并提示填 `none`（`close()` 列入 `gaps["effort"]`，不阻断写入）；`metrics.py --lint` 新增 `missing_effort` 告警。
  - `finish()` 检测到审核记录 JSON 含 `"triage": "defer"` 且 `followups` 为空时输出提醒，避免 6e 待修追踪失真。
- **原因/假设**：`batch50..51` 有 16 条任务漏填 `effort` 导致关键字段覆盖率跌至 `46.7%`；`batch49..51` 有 9 个任务 / 25 条 `defer` 漏写 `followups` 致 6e 失真。改为即时警告与 lint 检查后可恢复 `effort` 与 6e 完整性。
- **验收指标**：后续 ≥ 3 个 run 中 `coverage.fields.effort.rate == 1.0`，含 `defer` 意见任务的 `followups` 覆盖 100%（后一项人工核对）。
- **验收判定**：`coverage.fields.effort.rate == 1 n>=10 since=0.38.0`
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20270102.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2027-01-02.md`（在执行复盘的项目 x-miniapp 里，不在本仓库）

### 关键路径按依赖图实际活跃耗时自动回填与口径异常告警
- **改动**（`skills/hq/references/metrics-schema.md`、`skills/hq/scripts/record.py`、`skills/hq/scripts/metrics.py`）：
  - `metrics-schema.md` 明确 `critical_path_min` 按同步任务依赖图最长链的实际活跃耗时（`actual_min`）计算，禁止填 `est_min` 之和或直接抄 `wall_min`。
  - `record.py close()` 在未显式传入 `critical_path_min` 时按登记表 `deps`（含子项映射）与各同步任务 `actual_min` 自动回填缺省值。
  - `metrics.py` 的 `efficiency()` 在 `speedup > speedup_ceiling × 1.1` 时标记 `critical_path_anomaly: true`（汇总于 `overview.critical_path_anomalies`，不排除出 `actual/est`），效率表备注与第 7 节信号报“关键路径口径异常”。
- **原因/假设**：`batch45/48` 将 `sum(est_min)` 误填 `critical_path_min`，`batch46/47` 亦远大于墙钟，`batch49..51` 直接抄 `wall_min`（最近 10 个 run 中 5 个 `speedup > ceiling`）。自动回填与异常告警可恢复效率表可信度。
- **验收指标**：后续 ≥ 3 个 run 中 `speedup > speedup_ceiling * 1.1` 的异常 run 数为 `0`。
- **验收判定**：`overview.critical_path_anomalies <= 0 n>=3 since=0.38.0`
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20270102.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2027-01-02.md`（在执行复盘的项目 x-miniapp 里，不在本仓库）

### 高危状态机三态一致性 R2 核验与同厂商审核收尾补标提醒
- **改动**（`skills/hq/references/review-protocol.md`）：
  - 第 4 节“连续 2 轮都有 Medium 及以上”补 1 句：涉状态机/熔断/撤销标记时，R2 必须核验在线路径、晚订阅/重放路径、持久化重启路径三态一致性，任一未覆按发散走根因复审。
  - 第 1 节“跨厂商终审”补 1 句：适用高危任务仅同厂商审核时，收尾显式提醒补标不可用原因。
- **原因/假设**：`b49-t2` 漏网 `integration/major`（`permit-revocations.bin` 持久化），且 `batch49` `t2/t3/t4`、`batch51` `t1/t2`（5 项）高危任务仅同厂商审核且未标不可用原因。收紧 R2 核验与收尾提醒可减少跨层状态漏网并确保签字前缺口可见。
- **验收指标**：后续 ≥ 3 个同类高危任务漏网 `integration/major == 0`、跨厂商不可用原因标注覆盖 100%（人工核对）。
- **验收判定**：不适用：任务是否涉状态机/熔断/撤销标记及跨厂商不可用原因标注不在运行记录 JSONL 结构化字段内。
- **验证方式**：观察，到期 2027-04-02
- **状态**：待验证
- **复盘报告**：`.hq/retro/2027-01-02.md`（在执行复盘的项目 x-miniapp 里，不在本仓库）

### 复盘跨项目状态冲突禁止静默反转与旧条目历史冻结分区展示
- **改动**（`skills/hq-retro/SKILL.md`、`CHANGELOG.md`）：
  - `skills/hq-retro/SKILL.md` 第 3 步与 `CHANGELOG.md` 格式说明规定：遇其他项目已回写且与新复盘结论冲突的条目，禁止静默反转状态，须标“跨项目冲突，待维护者裁决”；超过主版本周期或 60 天未观测的无验证方式旧条目经用户确认后可标 `待验证（历史冻结）` 分区展示（不算已验证）。
- **原因/假设**：`待验证` 积压 `188/223`（含 `145` 条无验证方式旧条目），且 `score`/`验证前移` 在 `2026-12-26` 与 `2026-12-27` 间出现跨项目反向覆写。新规可消除跨项目拉锯并降低复盘噪音。
- **验收指标**：后续 2 次复盘无静默反转冲突条目（人工核对）。
- **验收判定**：不适用：跨项目状态冲突处理与历史冻结分区展示属于复盘流程规范，不在运行记录 JSONL 字段内。
- **验证方式**：观察，到期 2027-04-02
- **状态**：待验证
- **复盘报告**：`.hq/retro/2027-01-02.md`（在执行复盘的项目 x-miniapp 里，不在本仓库）

### 主动轮询切片改为按宿主分档、遇强杀自适应缩片与按时长护栏
- **改动**（`skills/hq/references/dispatch.md`、`skills/hq/references/hosts/antigravity.md`、`skills/hq/references/modes/federated.md`、`skills/hq/references/handoff-template.md`、`README.md`、`README.zh-CN.md`）：
  - 将主动轮询切片时长从全宿主一刀切 `--timeout 8` 改为按宿主分档：本机/无 10 分钟上限宿主（如 Antigravity 本机形态 B，2027-01-01 实测非 daemon 可运行 15m40s 正常结束）默认 `--timeout 15`（长任务可至 `20–30`）；Antigravity 云端形态 A（2027-01-01 单次探针 `n=1` 精确 600s 强杀）及未知上限云端宿主默认 `--timeout 8`。
  - 退出码 `-1` / 空输出兜底新增自适应缩片（后续切片取实际存活时长的约 70% 或上次 `--timeout` 减半，下限 2 分钟）；空转停止护栏改为按累计超时/终止时长 ≥ 60 分钟且 `basis.commit` 无变化、`max_silent_min >= 60` 判断，与切片长度解耦。
- **原因/假设**：`v0.37.1` 把云端单次探针（`n=1`）观察到的约 10 分钟硬上限一刀切套给本机宿主，导致本机空等期每小时空醒次数几乎翻倍、徒增上下文重加载 token 消耗；且固定片数护栏与切片长度耦合。分档 + 自适应缩片 + 按时长护栏更通用也更省成本。
- **验收指标**：本机形态 B 长任务空等期默认每 15 分钟才醒 1 次（事件仍 20s 内唤醒）；云端形态 A 与未知更短上限宿主在无硬编码下可稳定返回 `124` 或经 `-1` 自适应收敛（人工核对）。
- **验收判定**：不适用：切片长度、空醒频率与宿主强杀自适应行为不在运行记录 JSONL 字段内。
- **验证方式**：观察，到期 2027-04-01（本机形态 B 无 10 分钟上限与云端形态 A 单次 600s 强杀均于 2027-01-01 实测；多样本云端行为及真实任务跨切片闭环待观测）
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.37.1（2027-01-01）

### Antigravity 云端短切片轮询收紧至 8 分钟并补齐外部强杀兜底
- **改动**（`skills/hq/references/dispatch.md`、`skills/hq/references/hosts/antigravity.md`、`skills/hq/references/modes/federated.md`、`skills/hq/references/handoff-template.md`、`README.md`、`README.zh-CN.md`）：
  - 将主动轮询推荐短切片由 `--timeout 15` 收紧至 `--timeout 8`（空转停止护栏由连续 4 片调整为连续 8 片约 64 分钟），规避 Antigravity 云端单次非 daemon 后台命令约 10 分钟硬上限，确保正常返回退出码 `124` 与完整状态 JSON。
  - 补充主会话侧对退出码 `-1` / 空输出的兜底规约（识别为宿主外部终止切片、补查状态后按护栏续挂），并回写 2027-01-01 Antigravity 云端（形态 A）探针实测数据。
- **原因/假设**：2027-01-01 在 Antigravity 云端（形态 A）实测确认后台命令结束可可靠自动唤醒会话，但 `--timeout 15` 在约 9m54s 被外部强杀返回 `-1` 且丢失收尾 JSON（`--timeout 2` 在 2m05s 正常返回 `124` 与完整 JSON）。收紧到 `8` 分钟后既保住自动唤醒又留足 fetch 与吐出 JSON 的余量。
- **验收指标**：Antigravity 云端形态 A 挂 `--timeout 8` 切片时，正常超时退出码 `124` 且 JSON 完整率 100%，不因 10 分钟硬上限出现空输出中断（人工核对）。
- **验收判定**：不适用：云端宿主切片退出码与 JSON 完整性不在运行记录 JSONL 字段内。
- **验证方式**：观察，到期 2027-04-01（2027-01-01 已在 Antigravity 云端形态 A 实测 `--timeout 2` 自动唤醒返回 `124` 与完整 JSON、`--timeout 15` 触及 9m54s 硬上限；真实任务 `started`/`delivered` 跨切片闭环待观测）
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.37.0（2027-01-01）

### 常驻连续推进一等模式（批间自动规划与接力）
- **改动**（`skills/hq/SKILL.md`、`skills/hq/references/modes/standing.md`、`skills/hq/references/dispatch.md`、`skills/hq/references/playbook-template.md`、`skills/hq/references/handoff-template.md`、`skills/hq/scripts/preflight.py`、`skills/hq/scripts/coord.py`）：
  - 新增 `/hq --stay --auto [off]` 与 PLAYBOOK `standing.auto_continue: false|true`，在 `.hq/LEDGER.md` 头部持久化 `auto_continue: on|off`，并在 `/hq --handoff` 交接模板中继承；有明确任务源时批间自动规划并派发（协同分支走 `coord.py publish --auto`），仅在全部完工、Hard Stops、安全刹车、暂停或 `autonomy: confirm-plan` 时停下；首次无目标进入仍等用户选择。
  - `preflight.py` 补齐 `standing` 与 `federated` 全量默认值解析（含 YAML 布尔归一化与 `set_nested` 子键追踪，避免影响 `dispatch_branch` 来源判断），并解析台账头部 `auto_continue`/`auto_watch`。
  - `coord.py` 的 `relay_brakes()` 区分正常冷审返工（未达返工上限）与真失败（`failed`/`abandoned`/`dispatch_unknown`/`anomaly`/触发 `reclaim` 收回/超返工上限），并支持 `relay_max_total: 0` 表示不设硬性累计个数上限。
- **原因/假设**：长期运行中每批完工仍默认停下等用户回复“按推荐”，且严格冷审下正常 R1 返工会误触 `relay_max_failures` 刹车。改后连续推进不再无谓中断，同时保留全部安全刹车与默认兼容行为。
- **验收指标**：多批常驻协同运行中，正常 R1/R2 冷审返工触发 `relay_failures` 误刹次数为 0；开启 `auto_continue: on` 且无 Hard Stops 时批间人工确认停顿为 0（人工核对）。
- **验收判定**：不适用：`relay_brakes` 误刹次数与批间人工停顿不在运行记录 JSONL 字段内。
- **验证方式**：观察，到期 2027-04-01（脚本行为由 `tests/test_preflight.py` 与 `tests/test_automation_enhancements.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2027-01-02 观察中：`batch48..51` `auto_continue: on` 批间停顿 0，未测协同分支 `relay_failures`

### 无被动通知宿主主动轮询监控闭环（`coord.py wait` 增强）
- **改动**（`skills/hq/scripts/coord.py`、`skills/hq/references/dispatch.md`、`skills/hq/references/hosts/antigravity.md`、`skills/hq/references/modes/federated.md`、`skills/hq/references/playbook-template.md`、`skills/hq/SKILL.md`）：
  - 新增 `/hq --watch [off]`、强化 `/hq --sync --watch`，在 PLAYBOOK 新增 `federated.auto_watch: auto|on|off`（`auto` 在无 `notify` 且支持后台命令的宿主自动启用）。
  - `coord.py wait` 新增 `--wake-on actionable|all`（默认 `all` 兼容旧行为；`actionable` 忽略例行 `started` 仅在交付/失败/不明/异常与 `ALARMS` 唤醒）、`--check-pending`（首轮立即返回本主会话未被其他会话占位的待处理项，避免漏事件竞态）及超时精简摘要（`counts`/`active`/`max_silent_min`/`paused`）。
  - 统一 `dispatch.md` 第 5 节与 `hosts/antigravity.md` 中 Antigravity 云端（形态 A）的矛盾描述，明确 15 分钟短切片后台 `wait` 规约、空转停止护栏与云端容器休眠/回收边界，并标明多切片云端闭环尚未实机运行。
- **原因/假设**：无被动通知宿主在 `publish` 后缺少自动轻量轮询闭环，且旧 `coord.py wait` 会被例行 `started` 频繁无效唤醒并膨胀上下文。
- **验收指标**：主动轮询模式下例行 `started` 导致的无效唤醒次数为 0；超时返回后不再需要额外执行 `coord.py status`（人工核对，且云端形态 A 多切片自动唤醒待实机验证）。
- **验收判定**：不适用：唤醒事件分布不在运行记录 JSONL 字段内。
- **验证方式**：观察，到期 2027-04-01（脚本行为由 `tests/test_automation_enhancements.py` 覆盖并实跑通过；Antigravity 云端多切片闭环未实机运行）
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2027-01-01 探针实测（Antigravity 云端形态 A）：`--timeout 2` 在 2m05s 正常退出 `124` 并自动唤醒、输出完整 JSON；`--timeout 15` 在 9m54s 被外部强杀（退出码 `-1`、空输出），证实非 daemon 后台命令可自动唤醒但存在约 10 分钟硬上限；已在未发布改动中将短切片默认值收紧至 `--timeout 8` 并补齐退出码 `-1` 兜底，真实任务 `started`/`delivered` 闭环待观测。

### 常规战术决策自主化与结构化决策日志
- **改动**（`skills/hq/SKILL.md`、`skills/hq/references/modes/standing.md`、`skills/hq/references/review-protocol.md`、`skills/hq/references/playbook-template.md`、`skills/hq/scripts/record.py`、`skills/hq/scripts/runs-persist.sh`）：
  - 在 `SKILL.md` 与对应参考文档明确划分 4 类 Hard Stops（新增禁止代签人工审核署名、未经授权改 CI/权限/合入 `main`、发散型返工上限/安全刹车）与常规战术决策（Tactical Autonomy，禁止停下询问，直接执行并留痕），云端未配 `runs_persist` 默认按 `branch` 保存并首次告知可改。
  - `record.py` 新增 `decision` 子命令（追加写 `.hq/decisions.jsonl`，支持 `--list`/`--all-runs`/`--markdown` 与字段校验）；`ledger` 在存在 `<!-- hq:decisions -->` 标记时自动渲染摘要；`close` 未显式传 `decisions` 时按日志条数回填；`runs-persist.sh` 同步持久化与取回 `decisions.jsonl`。
- **原因/假设**：常规战术决策仍容易触发保守性停顿询问，且缺少结构化可审计的决策记录。改后可减少误停顿并支持事后追溯或纠偏。
- **验收指标**：之后 ≥ 3 个 run 中，非 Hard Stop 的常规战术停顿为 0，`decisions.jsonl` 经 `runs-persist.sh` 正常保存（人工核对）。
- **验收判定**：不适用：停顿原因与决策日志完整性需人工核对。
- **验证方式**：观察，到期 2027-04-01（脚本行为由 `tests/test_automation_enhancements.py` 与 `tests/test_runs_persist.sh` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2027-01-02 观察中：连续 4 run（`batch48..51`）非 Hard Stop 停顿 0，`decisions.jsonl` 6 条与 run 行一致；`runs_persist: off` 未验证持久化

### 派发器一键只读预检、单命令交互初始化与 `agy` 精确信任核实
- **改动**（`skills/hq/scripts/dispatch.py`、`skills/hq/scripts/cloud-backends/antigravity.py`、`skills/hq/scripts/cloud-backends/claude.py`、`skills/hq/references/dispatch.md`、`skills/hq/references/hosts/antigravity.md`、`skills/hq/references/modes/federated.md`）：
  - 新增只读预检 `dispatch.py --preflight [--only <平台>] [--allow-local] [--json]`：一次汇总仓库授权、`local_allowed`、平台 CLI 与目录信任缺口并输出唯一一条 `--setup --watch` 初始化命令。
  - 新增交互初始化 `dispatch.py --setup [--watch] [--allow-local] [--only <平台>]`：强校验真实 TTY，一次由用户本人输入 `yes` 完成授权（可选本机执行），对未信任目录征得同意后前台拉起官方 CLI 由用户本人确认退出并立即复检 `trusted()`，带 `--watch` 时原地进入常驻派发循环；绝不修改 `settings.json` / `.claude.json` 或代点信任框。
  - 实机核实 `agy 1.6.7`（macOS，2027-01-01）：本地与 `--remote-agent` 模式均不继承父目录信任，据此将 `cloud-backends/antigravity.py` 的 `trusted()` 改为精确匹配（保留 worktree 回退主仓库目录）并同步文档。
- **原因/假设**：新项目首次启用派发器需要分开跑 `--authorize`、`--authorize --allow-local`、事后踩到 `untrusted_dir` 再手工处理信任最后再启动 `--watch`，链路过碎；且旧 `trusted()` 误判父目录继承。
- **验收指标**：新项目启用派发器只需运行 `--setup --watch` 一条命令即可完成授权、信任引导并进入常驻派发，且脚本从不修改第三方 CLI 的信任配置文件。
- **验收判定**：不适用：初始化交互链路与真实 CLI 信任确认不在运行记录 JSONL 字段内。
- **验证方式**：观察，到期 2027-04-01（`--preflight`、`--setup` 非 TTY 拒绝/PTY 交互及不改 `settings.json` 断言由 `tests/test_automation_enhancements.py` 覆盖并实跑通过；2027-01-01 已在 macOS 未信任新仓库实机跑通 `agy 1.6.7` + `claude 2.1.355` 的 `--setup --watch` 交互全流程）
- **状态**：已验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2027-01-01 已验证：macOS 真实终端对未授权、未信任新仓库运行 `dispatch.py --setup --watch --only antigravity,claude`，`agy 1.6.7` 与 `claude 2.1.355` 均前台完成目录信任并复检通过，原地进入 `--watch` 并正常退出。

---

## v0.36.0（2027-01-01）

### 同一个模型不再拆成几行，审核任务不再抄被审任务的累计返工
- **改动**（`skills/hq/scripts/metrics.py` 的 `first_config`、`by_tier_config`、3b 和 3j 的分组；`skills/hq/scripts/record.py` 的 `register`、`finish`；`skills/hq/references/metrics-schema.md`、`review-protocol.md` 第 9 节）：
  - 误拼进模型名的 `/<深度>` 只在 `effort` 缺失（或两者相同）时拆出。同一模型既有带通道前缀又有不带的，去掉前缀合成一行；只有一种写法的保留原样，前缀说明是哪个 CLI 跑的。
  - 3k 按基础任务统计：同一 run 里的 `<任务号>-R<N>fix` 并入基础任务，不算一次通过；基础任务不在本 run 的不算。
  - `register` 和 `finish` 遇到 `<模型名>/<深度>` 又没写 `effort` 的，拆开并提醒；本来就带 `/` 的模型名缺 `effort` 时，`register` 拒绝，不能指定深度的写 `none`。
  - `finish` 拒绝审核任务写 `rework`、累计轮数、多轮或含 C/H 的严重度；按审核任务名存的审核记录不读，只提醒。
  - 写明 Medium 的统一口径：`found_issues[].severity` 记 `minor`，不计入 `independent_review.major`。
- **原因/假设**：r1d–r1h 五个 run 里，`gemini-4-neon/xhigh` 因前缀和拼写拆成几行，3k 误报“建议换”；按轮拆行并复制累计审核统计，使 r1g、r1h 的返工率虚抬到 100%，`review_mismatch` 35 条，Medium 的映射各 run 不一致。改后这些假象应消失。
- **验收指标**：发布后连续 ≥ 3 个含多轮冷审的 run（人工核对）：模型名含斜杠的 `/unknown` 行为 0；`--lint` 的 `review_mismatch` ≤ 2；当轮通过的审核任务误记 `rework` 为 0。
- **验收判定**：不适用：`review_mismatch` 只在 `--lint` 输出里，含斜杠的行数和审核任务的误记数也没有对应字段。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261230.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-30.md`（在执行复盘的项目 x-texas-holdem 里，不在本仓库）

### 来源任务和审核轮数缺了就收不了尾，交接前必须先收口
- **改动**（`skills/hq/scripts/record.py` 的 `finish`、`close`；`skills/hq/references/modes/federated.md` 的 `/hq --handoff` 行；`skills/hq/SKILL.md` 第 9 步“收口”，改写一句，行数和长度没有增加）：
  - `finish` 的 `found_issues[].origin_task_id` 必须是本 run 登记过的非审核任务，否则什么都不写；来源在别的 run 时提示改用 `late`。
  - 写了 `independent_review.ran=true` 却没写轮数、而审核记录存在时，轮数从记录补；按轮拆出的任务用基础任务的记录。没有记录文件时 `finish` 仍只提醒，留到 `close` 拦。
  - `close` 新增两项检查，不过就退出码 1：任务已合入但记录还是 `integrated=false`；做了独立审核却缺轮数。
  - 执行 `/hq --handoff` 前必须先通过 `close`。
  - 顺带修复：再次 `finish` 只传要改的字段时，会丢掉之前的 `delivery.accepted`，整行被当成残缺行隔离。
- **原因/假设**：8 个 run 里 5 个（r1b–r1f）跨会话交接时没收口：`missing_run_meta` 5、未核对任务 163、`capability_gaps` 3/8；40 个 major 归不到来源任务，24 条缺 `review_rounds`，部分已合入任务仍记 `integrated=false`。只提醒不够，改后在收尾和交接时拦住。
- **验收指标**：
  - 发布后连续 ≥ 3 个 run：未核对任务数为 0，未归因 major 为 0。
  - 同一批 run 的 `--lint`：`missing_run_meta` 为 0、`missing_review_rounds` 为 0；`capability_gaps` 覆盖率 100%（人工核对）。
- **验收判定**：`overview.unknown_task_records <= 0 n>=10 since=0.36.0`；`quality.overall.unattributed_major <= 0 n>=10 since=0.36.0`
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261230.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-30.md`（在执行复盘的项目 x-texas-holdem 里，不在本仓库）
- **复盘记录**：2027-01-02 样本不足：表达式全部达标（`n=30`），受 `p=0.15` 护栏阻挡；`batch50..51` `effort` 漏填致覆盖率跌至 `46.7%`、`model` 填枚举 `pro`

### 要签字的高风险任务，最后一轮冷审换不同厂商的模型
- **改动**（`skills/hq/references/review-protocol.md` 第 1、7 节；`skills/hq/calibration.md` 规则 4 末尾）：权限或提权、核心 SQL 迁移、加密、资金守恒这几类要用户签字的高风险任务，跨厂商只读 CLI（如 W 通道）可用时，最终独立冷审至少 1 轮由不同厂商的模型做，不另加轮数；不可用时，汇报和签字请求都标注“仅同厂商审核，未做跨厂商复核”。
- **原因/假设**：B-143 经同厂商 3 轮冷审判通过后，用户另派跨厂商的 `claude:opus/medium`，又查出 1 个 Critical、1 个 High 的提权漏洞（3 轮 $5.8554）。依据是单次严重事故，按例外处理。假设：不同厂商的模型盲区不同，签字前多一种视角能拦住这类漏洞。
- **验收指标**：之后 ≥ 3 个这类任务：跨厂商冷审覆盖率 100%（或标注了不可用原因），通过后漏网的 Critical/High 为 0（人工核对）。
- **验收判定**：不适用：运行记录里没有审核者厂商的字段。
- **验证方式**：观察，到期 2027-03-31
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-30.md`（在执行复盘的项目 x-texas-holdem 里，不在本仓库）
- **复盘记录**：2027-01-02 观察中：`batch49` `t2/t3/t4`、`batch51` `t1/t2`（5 项）仅同厂商冷审且未标注不可用原因

### 连续 2 轮有 Medium 及以上就先预警
- **改动**（`skills/hq/scripts/record.py` 的 `alerts`；`skills/hq/references/review-protocol.md` 第 4 节）：`finish` 和 `status` 新增告警 `review_divergence_early`：最近连续 2 轮都有 Medium 及以上时，要求主会话先核查是不是同一文件、同一机制上的黑名单式补丁；是就换新会话做根因重构，不是就在 R2、R3 的续修说明里用一句话写明“为何非补丁式修复”。连续 3 轮的 `review_divergence` 和硬停规则不变，两个告警不会同时出现。
- **原因/假设**：3 轮才报太晚：6 个基础任务（B-420、B-152、B-166、B-948、B-422、B-118）反复打黑名单补丁，到 R4–R6 才改成白名单或解析器收敛；0.35.0 里 5/38（13.2%）的基础任务达到 ≥ 4 轮。提前到第 2 轮，能在 R2 和 R3 之间止损。
- **验收指标**：发布后连续 ≥ 3 个 run（人工核对）：冷审 ≥ 4 轮的基础任务占比低于 13.2%；连续 ≥ 3 轮有 Medium 及以上的任务数比这次的 13 条少。
- **验收判定**：不适用：报告里只有 ≥ 3 轮的任务数，没有 ≥ 4 轮的占比。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261230.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-30.md`（在执行复盘的项目 x-texas-holdem 里，不在本仓库）

### 取消的和交给下一批的任务不再算缺记录，收口先核对、通过才写入
- **改动**（`skills/hq/scripts/record.py` 的 `mark`、`close`；`skills/hq/scripts/metrics.py` 的 `check_task`、`--lint`；`metrics-schema.md`“run 记录”“记录检查”；`modes/federated.md`；`SKILL.md` 第 9 步“收口”）：
  - `mark` 新增 `--cancelled`（没开工就取消）和 `--handed-off`（还在做、交给下一批）。这两种不用 `finish`；开工过的不能记成取消，已验收的不能交出去；重新开工用 `mark --dispatched` 或 `register --retry`。
  - `close` 把 run 行 `tasks` 写成本批应结案数，另记 `cancelled_tasks`、`handed_off_tasks`（任务编号）；先在临时副本上核对，全部通过才写 run 行。
  - 没交付就中止的任务（`failed`、没提交、没声明交付）不再要求独立审核。
  - `--lint` 新增 `missing_records`、`extra_records`，和 `--check-run` 用同一个数。
- **原因/假设**：3 个 run 共 7 个任务（r1i 缺 5、r1j 缺 1、r1l 缺 1）被算成缺记录，挡住 `--check-changelog`；高风险任务没交付就中止时没法如实收尾；`--lint` 看不出缺行。改后虚假的记录异常和收不了口的死锁应消失。
- **验收指标**：发布后连续 ≥ 3 个含外派交接、取消或中止任务的 run：`overview.missing_task_records` 为 0、`overview.runs_with_record_issues` 为空、`close` 和 `--lint` 退出码都是 0（后两项人工核对）。
- **验收判定**：`overview.missing_task_records <= 0 n>=10 since=0.36.0`；`overview.extra_task_records <= 0 n>=10 since=0.36.0`
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261231.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-31-2.md`（在执行复盘的项目 x-texas-holdem 里，不在本仓库）
- **复盘记录**：2027-01-02 样本不足：表达式全部达标（`n=30`），受 `p=0.15` 护栏阻挡；`batch50..51` `effort` 漏填致覆盖率跌至 `46.7%`、`model` 填枚举 `pro`

### 本机任务自己提交过代码，核对写界后照常交付
- **改动**（`skills/hq/scripts/dispatch.py` 的 `watch_local`、新函数 `self_commit_problems`；`tests/test_dispatch_run.py`）：本机任务正常结束、代提交报 `no_changes`、但分支上有它自己的提交时，逐个提交核对写界、密钥文件名和单文件大小（和 `cli-worker.sh` 同一套规则，测试核对两份一致）。通过就按 DONE 推送，`risks` 写明自提交个数；不通过就不推送，记 FAILED/blocked 并列出路径。中途提交过、后来又删掉的越界文件或密钥也会被拦，因为推送会带上全部历史。它自己提交过、又留下改动由 `cli-worker.sh` 代提交的，同样逐个核对（以前直接推送，不看它自己的那些提交）。中途合入目标分支不算越界，合入时丢掉别人的改动才算。只跟上目标分支、自己什么都没做的不算交付；目标分支连续 5 次取不下来就记失败，不拖住别的任务。只核对这次尝试新增的提交，返工时已经推过的历史不重复算；把越界文件改回目标分支的样子不算越界。
- **原因/假设**：3 个 run 里 4 个本机 agy 任务（r1d/p261230-f3b8-b-330、r1i/p261231-r1j-b-148、r1i/p261231-r1j-b-301、r1l/p261231-r1l1-b-403）已经做完并自己提交，却被记成 aborted (no_changes)。
- **验收指标**：发布后 ≥ 3 个本机 F 通道 agy 任务，因自提交被记成 aborted (no_changes) 的次数为 0。
- **验收判定**：不适用：失败原因在协同分支上，不进运行数据。
- **验证方式**：观察，到期 2027-03-31（脚本行为已由 `tests/test_dispatch_run.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-31-2.md`（在执行复盘的项目 x-texas-holdem 里，不在本仓库）

### 收尾漏填、填错当场拦下，`inherit` 必须换成实际模型
- **改动**（`skills/hq/scripts/record.py` 的 `register`、`finish`、`close`；`skills/hq/scripts/metrics.py` 的 `judgement_problems`、`check_task`、`--lint`、`model_names`、`tier_advice`；`metrics-schema.md`“task 记录”“汇总口径”；`review-protocol.md` 第 9 节）：
  - `finish` 缺 `issues`（四项都要）、`drift`、`user_corrections` 就拒绝；非审核任务的 `issues.review` 不能小于 `independent_review.findings`。`close` 再查一遍；旧版本登记的 run 只提醒（见下面 2027-01-01 的条目）。
  - `capability_gaps` 里不是对象的项：`close` 报错且不写入，`--lint` 新增 `not_an_object`。
  - 审核任务不能写 `independent_review`，也不能把 `severity_max` 记成 `major`；审核任务自己不再要求做独立审核。
  - `register` 遇到 `model=inherit` 必须有 `host_model`（批次顶层或任务上），自动换成实际模型并加 `model:inherit` 标记；没有就拒绝登记。
  - 3k：模型名不分大小写合并；`opus` 和 `claude-opus-5-6` 这类可能是同一模型的，不互相建议换。前缀和误拼深度已在上面 2026-12-30 的条目里改好。
- **原因/假设**：r1l 漏填 5 条 `issues`、7 条 `drift`，字符串写法的能力缺口被静默丢掉；r1k/B-125-hq 的 `issues.review=3` 小于 `findings=16`；r1k/B-125-sec 让 code 级未知 major 由 7 变 8；34 条 `inherit` 把模型覆盖率拉到 0.87，0.30.1 一条因此撤回。只提醒不够，改成拦截。
- **验收指标**：发布后连续 ≥ 3 个 run：`issues`、`drift`、`user_corrections` 覆盖率 100%；不是对象的 `capability_gaps` 一条都没写进记录；审核任务造成的 `escaped_major_unknown` 为 0；3k 里同一模型不同写法互相建议换的为 0（后三项人工核对）。
- **验收判定**：`coverage.fields.issues.rate >= 1 n>=10 since=0.36.0`；`coverage.fields.drift.rate >= 1 n>=10 since=0.36.0`；`coverage.fields.user_corrections.rate >= 1 n>=10 since=0.36.0`；`coverage.fields.model.rate >= 0.9 n>=10 since=0.36.0`
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261231.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-31-2.md`（在执行复盘的项目 x-texas-holdem 里，不在本仓库）
- **复盘记录**：2027-01-02 样本不足：表达式全部达标（`n=30`），受 `p=0.15` 护栏阻挡；`batch50..51` `effort` 漏填致覆盖率跌至 `46.7%`、`model` 填枚举 `pro`

### 跨 run 的审核能归到来源任务，收口核对合入状态和插件版本
- **改动**（`skills/hq/scripts/record.py` 的 `finish`、`close`；`skills/hq/scripts/metrics.py` 的 `origin_resolver`、`attribute_runs`、`reference_findings`、`--lint`、脱敏导出；`metrics-schema.md`；`modes/federated.md` 的 `/hq --handoff` 行）：
  - `found_issues[].origin_task_id` 可以写 `<run_id>/<task_id>`，写入时核对那个 run 里有这条记录。交给下一批的任务，在本批审核发现的问题归到下一批同一任务号的记录。
  - 报告和 `--lint` 跨 run 对账；来源 run 有记录、只是不在这次统计范围里的，不算归不到来源。
  - 提交号只在门禁结果里的任务，`close` 也核对是否已合入；再次 `finish` 不传门禁结果时不再丢提交号。（已合入却 `integrated=false` 就报错，2026-12-30 的条目已做。）
  - 不在插件仓库、起始版本和 `plugin_version` 却不同时，`close` 给“版本错归”告警并列出落后的副本。只告警不拦截：起始版本事后不能改，拦了只会逼人把另一个改成一样。
- **原因/假设**：仓内 0.34.0 副本让 r1j/r1k/r1l 连续 3 批（43 个任务）算错版本；r1k/p261231-r1j2-b-376 的跨 run 复审让 `review_mismatch` 由 43 变 44，历史上有 40 个 major 归不到来源；3 个已合入任务记成 `integrated=false`。
- **验收指标**：发布后连续 ≥ 3 个 run：未归因 major 为 0；跨 run 审核的 `review_mismatch`、非插件仓的版本错归、抽查已合入却 `integrated=false` 的、`missing_run_meta` 都为 0（后几项人工核对）。
- **验收判定**：`quality.overall.unattributed_major <= 0 n>=10 since=0.36.0`
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261231.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-31-2.md`（在执行复盘的项目 x-texas-holdem 里，不在本仓库）
- **复盘记录**：2027-01-02 样本不足：表达式全部达标（`n=30`），受 `p=0.15` 护栏阻挡；`batch50..51` `effort` 漏填致覆盖率跌至 `46.7%`、`model` 填枚举 `pro`

### 2 轮预警要求分清“同类发散”和“新单点回归”
- **改动**（`skills/hq/scripts/record.py` 的 `alerts`；`review-protocol.md` 第 4 节）：预警 `review_divergence_early` 本身是上面 2026-12-30 的条目加的，这次改它要求主会话做什么：同类或边界发散，停补丁改架构；R1 的问题已闭合、这轮是新单点回归，可以定点收口。依据用一句话写进续修说明和 `notes`。连续 3 轮的硬告警不变。
- **原因/假设**：12 个 run 里 10 个基础任务（跨 8 个 run）出现连续 ≥ 3 轮 Medium 及以上，r1k/r1l 新增 B-353、B-135、B-309。提前分清两种情况，能早停发散的，又不误伤单点回归。
- **验收指标**：发布后连续 ≥ 3 个 run（人工核对）：连续 ≥ 3 轮有 Medium 及以上的基础任务占比下降；冷审 ≥ 4 轮的基础任务占比低于 13.3%（0.35.0 实算 6/45）；非发散的单点回归没有在第 2 轮被误拦。
- **验收判定**：不适用：报告里没有 ≥ 4 轮的占比，误拦要看审核记录。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261231.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-31-2.md`（在执行复盘的项目 x-texas-holdem 里，不在本仓库）

### 独立审核必须写明是谁审的，6d 不再统计审核任务自己
- **改动**（`skills/hq/scripts/record.py` 的 `finish`、`review_facts`；`skills/hq/scripts/metrics.py` 的 6d；`review-protocol.md` 第 9 节；`metrics-schema.md`）：
  - 审核记录写 `"independent": true`（或手填 `independent_review.ran=true`）必须带 `reviewer`：审核任务号或会话号，不能是任务自己、主会话或非审核任务；缺了 `finish` 拒收。脱敏导出不带这个字段。
  - 纯归档、合并任务不另记独立审核，写进规则。6d 排除 `kind=review`。
  - `verify_level=high` 豁免审核任务、审核任务不能写 `independent_review`，已在上面“收尾漏填、填错当场拦下”一条做了，这里不重复。
- **原因/假设**：281 条里 137 条审核任务标了 `independent_review.ran=true`（136 条 `findings=0`）；b22/b27/b28 的合并任务 1 秒内完成也有“独立审核”文件。6d 因此看着像“审核几乎发现不了问题”。
- **验收指标**：发布后连续 ≥ 3 个 run：所有 `independent: true` 都能追溯到 `reviewer`；审核任务自带 `independent_review.ran=true` 的为 0。
- **验收判定**：不适用：报告里没有 `reviewer` 覆盖率，要人工核对记录。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261231b.py` 覆盖并实跑通过）
- **状态**：已验证（2027-01-02 维护者裁决：人工核对“达到”——batch48..51 连续 4 run 15/15 带合法 reviewer、审核任务自带 independent_review=0、6d 纯净排除 review；表面返工率 65%→87% p=0.15 系 100% risk: high 首创任务混杂，同口径 87.5%→86.7% 无退化）
- **复盘报告**：`.hq/retro/2026-12-31.md`（在执行复盘的项目 Vaultia 里，不在本仓库）
- **复盘记录**：2027-01-02 人工判定：`batch48..51` 15/15 带合法 `reviewer`、审核任务自带 `independent_review=0`、6d 纯净排除 `review`（返工率 `65%→87% p=0.15` 已核查系 100% `risk: high` 首创任务混杂，同口径为 `7/8=87.5%` vs `13/15=86.7%`）

### 跨批返修按 `chain` 接起来算审核轮数
- **改动**（`skills/hq/scripts/record.py` 的 `register`、`alerts`；`skills/hq/scripts/metrics.py` 的“严重度不降”；`metrics-schema.md`；`review-protocol.md` 第 4 节）：
  - 返修任务登记时可写 `chain`（被返修的任务，别的 run 写 `<run_id>/<task_id>`，和 `origin_task_id` 同一种写法）。找不到来源就拒绝登记。
  - 每个任务只记自己这几轮。2 轮预警、3 轮硬告警、审核轮数上限都沿 `chain` 接起来算，报告里一条链只报一次。开头和前面各批一样时提醒“只写本轮”。
- **原因/假设**：REL-107（b14–b16）和 T-DP-1（b23–b25）各跨 3 批、每批只记 1 轮，没有告警；T-SL-2 在 b27/b28 又按累计记 2、3 轮，口径冲突。
- **验收指标**：发布后 ≥ 2 条跨批返修链带 `chain`，满足条件的 100% 触发告警。
- **验收判定**：不适用：报告里没有返修链的条数，要人工核对。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261231b.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-31.md`（在执行复盘的项目 Vaultia 里，不在本仓库）

### 外派用时自动补齐，并发峰值按起止时间核对
- **改动**（`skills/hq/scripts/record.py` 的 `finish`、`close`；`SKILL.md` 第 6、7 步；`metrics-schema.md`）：
  - F 通道没写用时的，加 `dispatch_attempts` 各次的分钟数；被收回的也先这样加（以前留空），并提示用 `external_min` 补上接手那段。
  - `actual_min` 是 0 或空时，`finish` 和 `close` 提醒（0 怎么记见下面“收尾漏填的花费、交接和严重度由脚本拦住”，所有通道一套规则）。
  - `close` 按起止时间算同时在做的最多任务数，比手填的 `max_concurrency` 大（或没填）就改用它并提示。
  - `SKILL.md` 第 7 步写明 `dispatched_at` 记实际开工时间；第 6 步的重复说法已删。
- **原因/假设**：20261229-r1-p5、b18、b19、b20 的时间数据矛盾（手填并发 1，各任务用时之和却大于总用时）；F 通道 27 条里 18 条没有用时，其中 8 条在 `dispatch_attempts` 里有。
- **验收指标**：发布后连续 ≥ 3 个 run：时间矛盾为 0；非 `main` 任务的 `actual_min` 没有 0 或空。
- **验收判定**：不适用：时间矛盾在报告里是逐 run 的列表；用时的覆盖率字段还包含 `main` 任务。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261231b.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-31.md`（在执行复盘的项目 Vaultia 里，不在本仓库）

### 开放输入和高风险任务，先定规则再写代码
- **改动**（`calibration.md` 规则 2；`brief-template.md`“验收标准”；`review-protocol.md` 第 4 节“硬边界”）：规则匹配、脱敏、解析、分类这类开放输入，或风险 2 且涉及一致性、删除、去重、资源上限的任务，第一次派发就先交不变式和判定表、生成语料的验收办法、不支持的范围，主会话看过再实现；跨多种语言或多份实现的先拆开。任务说明加一行必填。写明主会话自己按审核意见小修也算单点续修。
- **原因/假设**：这类任务靠逐轮加例子收敛不了。batch49 的 R1-FIX-INGSCRUB 审了 6 轮、R1-FIX-ERROBJ 5、R1-FIX-JSONKEY 4、R1-FIX-INGDUP 4、R1-B8A 4；batch51 的 R1-FIX-SCRUBTEXT 8、R1-FIX-MCPSCRUB2 5、R1-FIX-ROLLCHK2 5。
- **验收指标**：之后至少 5 个这类任务，冷审中位数 ≤ 3，且没有超过 5 轮又无根因重构记录的。
- **验收判定**：不适用：记录里没有“是不是这类任务”的字段，要人工挑出来核对。
- **验证方式**：观察，到期 2027-03-31
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-30.md`、`.hq/retro/2027-01-01.md`（在执行复盘的项目 x-argus 里，不在本仓库）
- **复盘记录**：2027-01-02 观察中：`b49-t2` 反向例（4 轮 + `integration/major`）

### 补记旧记录时不改完成时间
- **改动**（`skills/hq/scripts/record.py` 的 `build_row`；`metrics-schema.md`）：已收尾的任务再次 `finish` 沿用原来的 `finished_at`，另记 `revised_at`；`register --retry`（或重新 `mark --dispatched`）之后的那次收尾才写新时间。
- **原因/假设**：给 batch49 的 12 条、batch51 的 6 条旧记录补 `handoffs`，18 条的 `finished_at` 全被改成了当前时间。
- **验收指标**：回归测试覆盖“修订不改 `finished_at`”和“重派后更新 `finished_at`”。
- **验收判定**：不适用：由回归测试覆盖。
- **验证方式**：回归（`tests/test_retro_20270101.py` 改前失败，2027-01-01 实跑通过）
- **状态**：已验证（2027-01-02 复盘：`--check-changelog` 整项结论“可结案”，`tests/test_retro_20270101.py` 回归覆盖且实跑通过，x-miniapp `batch49/b49-t1` 与 `b49-t2` 补记实绩亦保留原 `finished_at`）
- **复盘报告**：`.hq/retro/2026-12-30.md`、`.hq/retro/2027-01-01.md`（在执行复盘的项目 x-argus 里，不在本仓库）

### 收尾漏填的花费、交接和严重度由脚本拦住
- **改动**（`skills/hq/scripts/record.py` 的 `finish`、`close`；`metrics-schema.md`；`SKILL.md` 第 9 步）：
  - B 通道没写 `cost_usd` 的，要在新字段 `cost_missing_reason` 写原因。
  - 外派任务失败或被收回却没写 `handoffs` 的，要写明是收回（≥ 1）还是放弃（0）。
  - 有合入后发现的问题却缺 `issues.severity_by_stage` 的，要补上那个环节的严重度。
  - 任何通道的 `actual_min` 算出 0 都记成缺失并提醒，主会话自己做的提示“开工前先 register”。
  - `close` 用 `gaps` 汇总列出以上缺项。
  - 前三项漏填就拒收。**旧 run 不受影响**：旧版本登记的 run 补记时，这三项和 2026-12-31 新增的必填字段（`issues`、`drift`、`user_corrections`、`reviewer`）缺了只提醒。
  - `SKILL.md` 删掉脚本本来就会报的字段清单，三批改动合起来比改前短 105 字节。
- **原因/假设**：手册写了要填，仍然漏。B 通道 108 条只有 2 条有花费，batch51 为 0/9；被收回的 18 条外派 `handoffs` 全漏，交接率被报成 0%；主会话任务用时记成 0 的，batch49 有 8/17，batch51 有 2/2。
- **验收指标**：发布后 3 个 run：B 通道任务都有 `cost_usd` 或原因，且 `cost_usd` 覆盖 ≥ 80%；被收回的外派任务 `handoffs` 全部有值；`actual_min` 为 0 的记录为 0 条。
- **验收判定**：不适用：覆盖率字段不分通道，单看 B 通道要人工核对。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20270101.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-30.md`、`.hq/retro/2027-01-01.md`（在执行复盘的项目 x-argus 里，不在本仓库）

### 合入后的问题和没收口的 run 由脚本提醒
- **改动**（`skills/hq/scripts/metrics.py` 的 `--start-run`；`skills/hq/scripts/record.py` 的 `register`；`SKILL.md` 第 9 步；`metrics-schema.md`）：
  - 开新 run 时列出同一目录里有任务记录但没收口的旧 run，给出 `close` 命令；只提醒，不阻断。没有登记表、`close` 用不了的单独列出。
  - 登记可写 `fixes_task`（引入问题的任务），`register` 给出完整的 `late` 命令；找不到来源只提醒。
  - `fixes_task`、`chain`、`found_issues[].origin_task_id` 共用一套写法和查找逻辑，分工写进 `metrics-schema.md`；`chain` 和 `fixes_task` 写成同一个任务时拒绝。
- **原因/假设**：硬性规则靠记忆执行会漏。两次复盘共查到 3 个合入后的问题没有 `late` 记录；2026-12-30 时 53 个 run 文件里 14 个没收口。
- **验收指标**：发布后 3 个 run 都有收口；复盘抽查的事后问题都有 `late` 记录。
- **验收判定**：不适用：有没有漏记要和台账对照，人工核对。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20270101.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-30.md`、`.hq/retro/2027-01-01.md`（在执行复盘的项目 x-argus 里，不在本仓库）

### 用 high 深度要记原因
- **改动**（`skills/hq/scripts/record.py` 的 `register`、`mark`）：Claude Code 宿主登记（含 `--retry`）opus/high，而 `flags` 里没有 `escalation:high` 或 `bias:+1(effort)` 时提醒补上。登记后补标记用新参数 `mark --flags`。
- **原因/假设**：opus/high 8 条里 `escalation:high` 为 0 条，只有 1 条带 `bias:+1(effort)`，看不出升 high 是不是因为反复解决不了，也判断不了有没有用。
- **验收指标**：发布后的 opus/high 任务 100% 带原因标记。
- **验收判定**：不适用：报告没有“某个配置里带标记的比例”，要人工核对。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20270101.py` 覆盖并实跑通过）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-30.md`、`.hq/retro/2027-01-01.md`（在执行复盘的项目 x-argus 里，不在本仓库）

---

## v0.35.0（2026-12-29）

### 派发到 Antigravity 前先确认云端项目，确认不了就不发送

- **改动**：
  - `dispatch.py`、`cloud-backends/antigravity.py`：先不带提示词打开 `agy`，从它的日志确认实际使用的云端项目和仓库完全一致，才认领任务并输入提示词；不存在、不一致、超时、看不出来都不认领、不发送。发送后再核对一次，进了别的项目就断开并登记失败，提示到哪里手动停。
  - 新错误代码 `project_mismatch`、`project_unconfirmed`、`env_full`（环境名额已满，和模型额度分开）、`resource_exhausted`（`coord.py`）。项目和名额的问题停派后定期重新检查，不用重启；失败的任务不自动重派。
  - CLI 日志里关于项目、会话和发送失败的几行留在本机日志，不再整份删掉。只派一轮时中途断网，恢复后接着派完。
  - 还在运行的旧派发器加载到新后端时会拒绝派发并提示重启。
- **原因/假设**：云端没有同名项目时 agy 会改用默认项目并照发任务，界面上不一定有提示；名额已满时派发器认不出来，一直干等到超时。
- **验收指标**：项目不存在、静默改用默认项目、名字相近、检查超时、看不出来时，提示词一个字都没有发给 agy；名额已满 30 秒内报告；修好后不重启就恢复。
- **验收判定**：不适用（派发器行为，没有对应的运行指标）
- **验证方式**：观察，到期 2027-01-31：假 agy 的回归测试 `tests/test_dispatch_project.py` 已覆盖上面各项；真实 agy 1.6.5 上项目正确的情况已核对 1 次（先报项目名，再输入提示词，云端正常回复）。还要在真实派发里观察项目不对和名额已满的情况。
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-29 观察中：本 run 插件为 0.34.0 未生效；同期 v1b3/v1b4 10 项遇 resource_exhausted

### README 的模型对比表细化到每个思考深度

- **改动**：两份 README“不同模型的效果差距”一节改为列出 hq 推荐的 10 个模型，每个思考深度一行，写明代码得分、每任务花费、用时和 hq 用在哪一档，表下补结论；`/hq-update-models` 写明以后一起更新这张表。推荐的模型和思考深度没有变。
- **原因/假设**：原表只给每家最强模型的一个分数，没写深度和用时（Opus 的 $3.11 其实是 xhigh，hq 平时用 low、medium），也缺 Sonnet、GPT Sol、Gemini Helium 这些常用模型，容易误导。
- **验收指标**：不适用（只改文档）。
- **验证方式**：观察，到期 2027-03-15：下次更新模型数据时这张表跟着更新，和 `model-data.md` 一致。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.34.0（2026-12-29）

### 模型对比数据更新到 2026-12-28，换掉即将下线的 Kimi T0 模型
- **改动**（`skills/hq/references/model-data.md`；`skills/hq/scripts/tier_effort.py` 的 `FAMILIES`、`CODE_T0`；`references/hosts/kimi.md`、`antigravity.md` 第 3 节、`generic.md`；`calibration.md` 核实状态表；两份 README 的 Kimi 示例和模型差距表；`tests/test_tier_effort.py`）：
  - Kimi 的 T0 由 `kimi-for-coding-highspeed`（2027-01-12 下线）改为 `kimi-code/k3.1-pro`；经 claude CLI 接入时，非代码的 T0 用 `k3.2-flash`。
  - 新增 Kimi K3.2 Flash、GLM-5.4、Qwen4 Max：非代码最高 T0，代码没有数据。
  - GPT-6.1 Terra、Grok 4.7 的非代码任务由“没有数据”改为最高 T0；GLM-5.3-Flash 的非代码由 T0 改为“没有数据”（现行指数只有 max 的得分）。
  - 删去已下线的 `gemini-argon`，旧名字按 `gemini-carbon` 处理。
  - 修复：`qwen3.8-max` 末尾的 `-max` 被当成思考深度去掉，一直认不出来。
  - 综合分整列换成 Intelligence Index v5.1.1；Gemini 4 Neon xhigh 的代码任务花费由 $6.86 改为 $9.96。
  - Claude Code、Codex、Antigravity 各档推荐的模型和思考深度不变。
- **原因/假设**：旧的 Kimi T0 到期后会直接报错；综合指数换了版本，旧分数不能混用。
- **验收指标**：README 和宿主文档的示例不再用即将下线的模型；新模型能认出并给出正确的胜任判断。
- **验收判定**：不适用（查表数据和文档，没有对应的运行指标）。
- **验证方式**：回归：`tests/test_tier_effort.py`（改前 3 个失败，改后通过）。
- **状态**：已验证（2026-12-29 复盘：`--check-changelog` 整项结论“可结案”，回归 `tests/test_tier_effort.py` 改前 3 失败、改后通过）
- **复盘报告**：无（人工改动）

## v0.33.0（2026-12-29）

### 补全模型数据更新命令的说明，改为验证后直接推 main
- **改动**（两份 README 的命令速查、新增“定期更新模型对比数据”一节、仓库结构；`.claude/skills/hq-update-models/SKILL.md`；`references/model-data.md`“更新办法”）：写明 `/hq-update-models` 的用法、限制和建议频率；完成后不再开 PR，本地验证全部通过后合并推送 main，仍不发版、不改版本号。
- **原因/假设**：用户找不到这个命令；原有的“开 PR”与本仓库现行合并方式不一致。
- **验收指标**：下一次运行该命令时按新方式交付。
- **验收判定**：不适用（只是文档和维护命令说明，没有对应指标）。
- **验证方式**：观察，到期 2027-03-15。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 外派任务自审有上限，复盘按难度推荐默认搭配
- **改动**（`skills/hq/scripts/federated-locks.py` 的提示词；`coord_exec.py` 的 `beat --review-round`；`coord.py` 的 `health`、`save_facts`；`dispatch.py` 的通知；`record.py` 的 `register --retry`、`finish`；`metrics.py` 新增 3k 节；`references/dispatch.md` 第 4–6、8 节、`review-protocol.md` 第 8 节、`federated-sessions.md`、`metrics-schema.md`；`hq-retro/SKILL.md` 复盘清单第 9 项；`SKILL.md` 第 7 步；`calibration.md` 规则 10）：
  - 执行端自审最多 2 轮，风险 2 的任务 3 轮；到上限还没过就停下，按 PARTIAL 交回。每轮开审前报轮数，状态里能看到；超过上限还在审，标“自审过多该收回”并通知主会话。
  - 收回后先看原因：每轮都冒出同类新问题先换做法，不是直接换更强的模型。
  - 外派任务每次尝试的模型、用时、结论、自审轮数自动进运行记录，用时不用手抄；重试换模型时留下原来的。
  - 复盘报告新增 3k 节：按难度和首次派发的搭配比较首次通过、超时、自审过多、被收回，给出换、不换或先查说明的结论。只算记了审核轮数的任务，建议换要有至少 2 次运行的数据。只推荐，用户确认后才改默认。
  - 兼容：轮数只在执行端报了才写进进展文件，结果文件没有新字段。旧版派发器读到带轮数的进展会忽略它并提示，不影响任务状态；仍建议主会话和派发器一起升级。
- **原因/假设**：x-argus `p261228-agy2-s9` 预计 50 分钟、用了 106 分钟，执行端自己审了 9 轮，前 8 轮每轮都有新的同类问题，过程中看不到。同一批记录里 30 个外派任务的 `actual_min` 全空，按模型看不出超时。假设：到上限就交回能更早止损；数据补全后，默认搭配可以按自己的任务校准，不只靠公开评测。
- **验收指标**：外派任务自审不再超过上限后还继续跑到交付；新版本收尾的外派任务都有用时；复盘报告 3k 能给出结论。
- **验收判定**：不适用（自审轮数和用时的覆盖率不在 `--check-changelog` 能取的字段里）
- **验证方式**：观察，到期 2027-03-15（上限、通知、自动记录和推荐逻辑由 `tests/test_dispatch_health.py`、`test_dispatch_flow.py`、`test_dispatch_wake.py`、`test_metrics_tier_config.py` 覆盖）
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-29 观察中：5 条带 self_review_rounds 的 F 任务均未超上限；3k 表正常渲染，但 5 条收回本机的 F 任务顶层 actual_min 仍为 null
- **复盘记录**：2026-12-30 观察中：r1d 4 个 F 通道任务 3 个有 dispatch_attempts 且 self_review_rounds ≤ 2，2 个有 actual_min，2 个被收回/取消者仍 null；3k 已能出结论（但受同模型前缀混拼污染）
- **复盘记录**：2026-12-30 观察中：x-wallet 20261229-0150-v1-batch 3k 表新增本机 A 通道样本（T2·代码 3/6→3/7、T3·代码 0/17→1/18、T4·代码 0/12→1/13）
- **复盘记录**：2026-12-31 观察中：r1k/r1l 7 项云端外派 self_review_rounds 均 ≤ 2；r1l/p261231-r1l1-b-403 报 aborted: no_changes
- **复盘记录**：2026-12-31 观察中：Vaultia dispatch_attempts 已记 self_review_rounds，p6-r1w6-s3 触发上限后交回收回；反向证据：r1w5-s3、r1w6-s2、r1w6-s3 的 actual_min 仍为空

## v0.32.0（2026-12-28）

### 外派任务返工两次不过或拖太久，由主会话收回
- **改动**（`skills/hq/scripts/coord.py` 的 `health`、`cmd_rework`、新命令 `reclaim`；`dispatch.py` 的通知和 `--plan` 等待；`federated-locks.py` 的提示词；`references/dispatch.md` 第 4–6、8 节；`SKILL.md` 第 7 步；`calibration.md` 规则 10；`references/modes/coordinate.md`；`docs/design-dispatch.md`）：
  - 返工用 `--est-min` 单独估时间，超时按它算；不写就沿用首轮的，并提醒。
  - 超过预计 2 倍且 1 小时没推代码，状态标“超时该收回”，`wait`、派发器通知、`--sync` 都会报给主会话，不再请用户去看。本机任务没声音时仍标“电脑可能离线”。
  - 交付后最多退回两次，第 3 次 `rework` 被拒绝；用户明确要求才用 `--force`。没启动成、中途受阻的不算次数。
  - `coord.py reclaim` 一步完成作废外派和写界转移，并给出从哪个提交接着做。
  - 提示词要求每做完一步就推一次代码，到预计 2 倍必须停下交付。
  - 兼容：只有写了 `--est-min` 的返工多一个字段。派发器和主会话要一起升级，旧版本读到它会标异常、不运行。
- **原因/假设**：外派流程只写了“不通过就退回”，没写退几次、拖多久该收回。x-argus 2026-12-27、28 的 34 个外派任务里 26 个返过工；第一次返工已有结论的 23 个里 14 个通过，所以保留退回，只收回反复不过和拖太久的。`p261228-agy1-s2` 返工预计 70 分钟，跑了 201 分钟没推代码，主会话一直在等。
- **验收指标**：外派任务交付后的退回不超过 2 次（脚本拦截）；不再出现外派任务超过预计 2 倍、1 小时没推代码，主会话仍继续等的情况。
- **验收判定**：不适用（外派每次尝试的用时在协同分支上，不进运行数据）
- **验证方式**：观察，到期 2027-03-15（判断、次数拦截和收回由 `tests/test_dispatch_health.py`、`test_dispatch_flow.py`、`test_dispatch_wake.py` 覆盖）
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-29 观察中：6/7 条 F 任务收回本机（3 条超预计 2 倍、1 条 done>200 异常）
- **复盘记录**：2026-12-30 观察中：w6-b-452 与 p261230-f3b8-b-330 均安全 reclaim，未见退回超 2 次
- **复盘记录**：2026-12-31 观察中：r1k 收回 b-353/b-466 本地收口；r1l 3 项 SQL 迁移云端 a2 PASS，b-111 退回云端 a3
- **复盘记录**：2027-01-01 观察中：x-argus batch51 有 6 个外派任务按此收回，接手后都合入了，但收回时 handoffs 全部漏填

## v0.31.1（2026-12-27）

### 派到 Antigravity 云端的任务改文件不再弹授权
- **改动**（`skills/hq/scripts/cloud-backends/antigravity.py` 的 `argv`；`references/hosts/antigravity.md`、`codex.md`、`claude-code.md` 的“从本机派到云端”）：启动云端会话时带 `--mode accept-edits`。只对这次启动的会话生效，不改用户的全局设置，不用 `--dangerously-skip-permissions`。Codex、Claude 云端查过，不用改，依据写进文档。
- **原因/假设**：云端会话默认每次改文件都要批准，靠连着的本地 `agy` 代批；网络断一下就停在授权框，会话多时要逐个手点。
- **验收指标**：派出去的 Antigravity 任务不再停在“Allow write access to this path?”。
- **验收判定**：不适用（弹窗不进运行数据）
- **验证方式**：观察，到期 2027-03-15（启动参数由 `tests/test_dispatch_run.py` 覆盖；2026-12-27 实机各测 1 次：不带参数 3 次授权请求，带参数 0 次）
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.31.0（2026-12-27）

### 高风险任务派出去也要独立审核；新增只统筹模式 `/hq --coordinate`
- **改动**（`skills/hq/scripts/coord.py` 的 `cmd_publish`、`needs_review`、`task` 记录；`skills/hq/references/dispatch.md` 第 2、4、5 节；`SKILL.md` 第 0 步和铁律 1；新增 `references/modes/coordinate.md`；两份 README）：
  - 发布时把 `risk: 2` 记进任务，验收时和 T3/T4、超过 150 行一样要求独立审核；计划里没写 `risk` 的给警告。
  - 发布任务包不改变主会话分工：建好定时检查后照常派其余任务，没有可推进的才结束这一轮。
  - 只有用户手动 `/hq --coordinate` 才进入只统筹模式，`--coordinate off` 退出；状态记在台账头部。
  - 兼容：只有高风险任务多一个字段。派发器和主会话要一起升级，旧版本读到它会标异常、不运行。
- **原因/假设**：说明要求高风险任务独立审核，但风险等级没存进任务，高风险的小改动不会被拦；用户要求发布任务包后主会话照常干活，只统筹由用户手动开。
- **验收指标**：之后的 `--publish` 批次里，风险 2 的任务没有独立审核就验收的为 0（脚本拦截）；发布后忘建定时检查、有可推进任务却停下、只统筹模式下自己写实现的情况不再出现（只能观察）。
- **验证方式**：观察，到期 2027-03-15（脚本拦截部分已由 `tests/test_dispatch_flow.py` 覆盖）
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-29 观察中：本 run 执行独立审核 52 次、记录未执行 0 次
- **复盘记录**：2026-12-30 观察中：x-wallet 20261229-0150-v1-batch 独立审核执行 52 → 64 次（high 61/lines 2/other 1，616 发现 / 146 major），记录未执行仍 0
- **复盘记录**：2026-12-31 观察中：r1l 4 项外派高风险任务 100% 独立冷审（R1 2H/11M/19L、R2 1H/3M/1L），并发布本机 claude:opus/medium 跨厂商包 xrev1/xrev2

## v0.30.1（2026-12-27）

### 手填审核字段也受退修强拦截，`--check-run` 和 `--lint` 查出跨字段矛盾
- **改动**（`skills/hq/scripts/record.py` 的 `SEV_LETTER`、`finish`；`skills/hq/scripts/metrics.py` 的 `check_task`、`lint_runs`；`skills/hq/references/review-protocol.md` 第 9 节）：
  - `finish` 不再只在传了 `review` 文件时拦截：审核 ≥ 2 轮、`severity_by_round` 含 C/H、或 `independent_review.major > 0`，一律拒绝 `review_outcome` 写 `pass` 或 `pass_with_fixes`（退出码 1）。`.hq/reviews/<任务号>.json` 存在却没传 `review` 时给 warning。
  - `--check-run` 报错、`--lint` 新增告警 `review_conflict`：`severity_by_round` 有 C/H 而 `severity_max` 不是 major；`independent_review` 的 `major`、`findings` 小于各轮合计；含 C/H、或多轮且有 Medium 及以上，却记 `pass` 或 `pass_with_fixes`。
  - 审核记录的 `severity` 接受单字母 `C`/`H`/`M`/`L`，大小写均可。
- **原因/假设**：手填字段绕过强拦截：`batch15/T-62-04` 及 `batch17–25` 共 11 个多轮任务（2–21 轮）误记 `pass, attempts=1, issues.review=0`；`batch9–25` 12 个含 C/H 的任务漏记 49 项（各轮合计 67，`independent_review.major` 18）。改后误记写不进去，单字母可用也减少不传审核记录文件的理由。
- **验收指标**：上线后连续 ≥ 3 个含多轮冷审的 run 里，多轮或含 C/H 的任务误记 `pass` 为 0，`review_conflict` 告警为 0。
- **验收判定**：不适用：`--lint` 的告警数不在报告 JSON 里，写不成表达式。
- **验证方式**：指标（脚本行为已由 `tests/test_retro_20261227.py` 覆盖并实跑通过）
- **状态**：已验证（2026-12-31 Vaultia 复盘：人工判定达到，281 条中多轮或含 C/H 却记 `pass` 的为 0，`metrics.py --lint` 告警为 0；同日 x-texas-holdem 的漏填和跨批归因问题见下面的复盘记录，由“未发布”段 2026-12-31 的改动处理；2027-01-01 x-argus 复盘同样达到：batch49、50、51 连续 3 个 run 误记 `pass` 为 0、`review_conflict` 为 0）
- **复盘报告**：`.hq/retro/2026-12-27.md`（在执行复盘的项目 x-argus 里，不在本仓库）
- **复盘记录**：2026-12-29 人工判定：20261229-0150-v1-batch 存在 auth03-pr2b 跨字段矛盾（M1L4>L3 标 major:1 vs -rev 7 条 minor）、3 条 -rev 误写 severity_max=major 及 auth02-7b3b-rev 缺 issues
- **复盘记录**：2026-12-30 人工判定：214 条任务 0 误记 pass、0 review_conflict；但缺 <0.30.1 基线且仍有 review_mismatch=35、missing_review_rounds=24
- **复盘记录**：2026-12-30 人工判定：x-wallet 20261229-0150-v1-batch Wave 4/5 新增 25 项任务未新增跨字段矛盾或 --lint 告警，issues 覆盖率 98.8% → 99.1%（105/106）
- **复盘记录**：2026-12-31 人工判定：r1k 因跨批 R1/R2 归因断裂致 review_mismatch 43 → 44；r1l --lint 0 告警但 5 条漏 issues、7 条漏 drift/user_corrections

### 连续 3 轮有 Medium 及以上就告警，触及上限或发散后禁止单点续修
- **改动**（`skills/hq/scripts/record.py` 的 `alerts`；`skills/hq/references/review-protocol.md` 第 4 节）：`finish` 和 `status` 新增告警 `review_divergence`，判断与复盘信号“严重度不降”相同；第 4 节加硬边界：即使 PLAYBOOK 授权自主加轮，加的轮也只能做根因重构和增量复审。
- **原因/假设**：发散型返工只在复盘时才看得到：`--last 23` 有 11 条“严重度不降”信号（`R1-B9A` 21 轮、`T-62-08` 10 轮、`R1-B3A` 5 轮 694.4 分钟、`T-31-01` 5 轮 340.1 分钟）；≥ 4 轮的任务 actual/est 中位数 2.65，1–2 轮 1.29。改后第 3 轮就停下换做法。
- **验收指标**：上线后 ≥ 10 个非审核任务里，冷审 > 5 轮且没有根因重构记录的为 0（人工核对）；T3 的 actual/est 中位数 ≤ 1.5；漏网 major 为 0。
- **验收判定**：`by_tier[key=T3].ratio_median <= 1.5 n>=10 since=0.30.1`；`quality.overall.escaped_major <= 0 n>=10 since=0.30.1`
- **验证方式**：指标（告警触发与不误报已由 `tests/test_retro_20261227.py` 覆盖并实跑通过）
- **状态**：已撤回（2026-12-30 复盘：只撤回效果说法、代码保留；20261229-0150-v1-batch quality.overall.escaped_major = 1 > 0 n=106 未达到，溯源至 auth03-pr2 Mac 缺 packages/risk-policy/node_modules 引发的 integration/major；by_tier[key=T3].ratio_median = 0.40 <= 1.5 n=36 达到且 8 个 ≥3 轮任务均在 3 轮内收敛；2027-01-01 x-argus 复盘人工核对也未达到：冷审超过 5 轮的 3 个任务里，R1-FIX-SCRUBTEXT 8 轮没有根因重构，主会话仍逐条小修；替代改法见“未发布”段“开放输入和高风险任务，先定规则再写代码”）
- **复盘报告**：`.hq/retro/2026-12-27.md`（在执行复盘的项目 x-argus 里，不在本仓库）
- **复盘记录**：2026-12-29 样本不足：20261229-0150-v1-batch T3 ratio_median=0.44(n=21) 达标，6 个 ≥3 轮任务均未超 3 轮，但 3 条 doc 审核行（sim01-facts-rev/shell01-classifier-rev/auth02-pr8-rev）误标 severity_max=major 致 escaped_major_unknown=3
- **复盘记录**：2026-12-30 样本不足：T3 actual/est=0.19 (n=82) 达标；rr>5 仅 B-166-R6fix（有根因重构）；仍缺 24 条 severity_by_stage 与 40 条未归因 major
- **复盘记录**：2026-12-31 样本不足：T3 ratio_median=0.20 (n=102)；r1k/r1l 新增 B-353/B-135/B-309 共 3 项连续 3 轮 M+ 告警；未知 major 27 → 28（+1 系 r1k/B-125-sec）
- **复盘记录**：2026-12-31 人工判定：Vaultia 机器判定“达到”（by_tier[T3].ratio_median=0.43 n=127、escaped_major=0 n=281），单任务和跨批返修链最高 4 轮，> 5 轮且无根因重构记录的为 0；其他项目仍未达到，状态保持已撤回

### 质量护栏同口径比较，返工率上升归不到某一条时不逐条判“未达到”
- **改动**（`skills/hq/scripts/metrics.py` 的 `rework_k`、`has_rounds`、`quality_guard`、`window_changes`、`check_changelog`、`render_check`；`skills/hq-retro/SKILL.md` 第 3 步；`metrics-schema.md`）：
  - 返工率只看非审核任务；前后宿主不同时只比共同宿主上的任务，共同宿主样本不足 5 个时只提示“请人工核对”；两边都有一半以上任务记了审核轮数时，轮数才算进返工。
  - 同一段版本里有多条改动时，返工率上升不再让每一条都“未达到”，改为“待人工核对”，并在判定结果开头单列一条“整体返工率上升”，复盘必须查原因。这一段只有一条改动时照旧判“未达到”。
- **原因/假设**：用项目 x-argus 的 50 个 run（326 个任务）重跑：0.27.1 前后返工率 64% → 95%，同时发布的 10 条改动里带表达式的两条（“逐任务收尾”“登记清单加 `score`”）自身指标都是 100%，仍被判“未达到”并撤回。只剔除审核任务、只比同宿主（56% → 93%）都救不回来，因为返工率是整段的，不是哪一条的。上升本身是真的，所以要报出来查，而不是怪到每一条头上。改后不再误撤回，也不漏报整体变差。
- **验收指标**：后续复盘里，自身指标达标的条目因整段返工率上升被误撤回 0 次；出现“整体返工率上升”时报告里都有原因调查。
- **验收判定**：不适用：是否误撤回、有没有调查要看复盘报告，指标报告里没有这个字段。
- **验证方式**：观察，到期 2027-03-31（各场景已由 `tests/test_monitor_fidelity.py`、`tests/test_retro_20261227.py` 覆盖并实跑通过；同一份真实数据上，那两条由“未达到”变为“待人工核对”）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-27.md`（在执行复盘的项目 x-argus 里，不在本仓库）；2026-12-27 监控审核后重写（人工改动）

### 登记必须写 `project` 和 `host`、收口必须写 `capability_gaps`，回归条目漏写“通过”测试就不过
- **改动**（`skills/hq/scripts/record.py` 的 `register`、`close`；`tests/test_doc_consistency.py`；`skills/hq/references/update.md` 第 4b 步）：
  - `register` 的批次顶层缺 `project` 或 `host` 时退出码 2、什么都不写；同一 run 后面的批次可省略，沿用首批。
  - `close` 缺 `capability_gaps` 由提醒改为问题，退出码 1；没有缺口写 `[]`，补上后重跑。
  - 新增测试：本文件里“待验证”的回归条目必须写明测试文件和“通过”，验收指标不能含要等数据或观察的条件。据此给已有 3 条回归条目补了 2026-12-27 的实跑结果。
  - 第 4b 步：`update_skill` 之后核验账号级 `VERSION` 和 `CHANGELOG.md` 都存在且非空，通过后才清理暂存目录；不符时重试一次，仍不符就在汇报里写明。
- **原因/假设**：只提醒不拦截，缺漏照样发生：`--lint --last 23` 的 `missing_run_meta` 22 条；`capability_gaps` 覆盖 32.4%（since 0.25.4）、21.7%（since 0.27.1）；3 条回归条目因漏写“通过”一直待核对；实测账号级 `~/.gemini/skills/hq/CHANGELOG.md` 缺失。改后新 run 的这些字段不会再缺。
- **验收指标**：上线后连续 ≥ 3 个 run 的 `missing_run_meta` 为 0、`capability_gaps` 覆盖 100%；已有 3 条回归条目 `--check-changelog` 全判“可结案”。
- **验收判定**：不适用：`missing_run_meta` 只在 `--lint` 输出里，`capability_gaps` 覆盖率要用两个计数相除，都写不成表达式。
- **验证方式**：指标（脚本行为和文档核对已由 `tests/test_retro_20261227.py`、`tests/test_retro_20261221.py`、`tests/test_doc_consistency.py` 覆盖并实跑通过）
- **状态**：已验证（2026-12-31 Vaultia 复盘：人工判定达到，未收口的 p5-r1w5 之外，其后连续 6 个 run b26/p6/b27/b28/b30/b31 的 `missing_run_meta` 为 0、`capability_gaps` 覆盖 100%，4 条回归条目全判“可结案”；2027-01-01 x-argus 复盘同样达到：batch49、50、51 连续 3 个 run 的 `missing_run_meta` 为 0、`capability_gaps` 都有，回归条目全判“可结案”）
- **复盘报告**：`.hq/retro/2026-12-27.md`（在执行复盘的项目 x-argus 里，不在本仓库）
- **复盘记录**：2026-12-29 人工判定：20261229-0150-v1-batch 的 run 行仍缺 project/host/capability_gaps（及 tasks/ended_at）
- **复盘记录**：2026-12-30 人工判定：r1b–r1f 5 个历史 run 未执行 close 致总体 missing_run_meta=5、capability_gaps 3/8 (37.5%)，最近连续 2 个已 close 的 run（r1g/r1h）均为 0 与 100%，距连续 3 个差 1 个
- **复盘记录**：2026-12-30 人工判定：x-wallet 20261229-0150-v1-batch 新增 25 条 task 行均填 project/host，run 尚未 close 故 run 行仍缺元数据（missing_run_meta=1）
- **复盘记录**：2026-12-31 人工判定：r1g–r1l 连续 6 批填齐 project/host/capability_gaps，但 r1l 字符串化 capability_gaps 被静默忽略且缺 1 行（7/8）

### 日志反映实际：没填的不当 0，事后问题有处记，审核和集成以事实为准
- **改动**（`skills/hq/scripts/metrics.py`、`skills/hq/scripts/record.py`；`skills/hq/SKILL.md` 第 7–9 步；`metrics-schema.md`、`review-protocol.md` 第 9 节）：
  - 新增 `record.py late`：收尾之后才发现的问题（主干或 CI 失败、用户指出）和用户事后的纠正，记到引入它的任务头上，以前的 run 也能补。
  - 漂移没填的超过一半时，报告写“数据不足”，读漂移率的验收判定不判“达到”；用户纠正没填全时写明填了几条。`model` 写 `inherit` 或 `unknown` 按没填算，登记时缺实际模型或思考深度会提醒。
  - `finish` 没传审核记录但 `.hq/reviews/<任务号>.json` 存在时直接读；手填的轮数或问题数比它少就拒绝写入。
  - 没有 `hq/integration` 分支的项目，合入默认分支就算已集成。
  - 一批开始时，发现还有版本不同的 hq 副本就提醒。
- **原因/假设**：用真实记录核对：326 个任务的漏网 major、用户纠正全是 0，而台账和 PLAYBOOK 里写着主干上 3 项既有失败和用户要求停止单点打补丁；0.29.0 以后漂移只有约 14% 填写却显示 0%；同期 41 个任务的模型全是 `inherit`，看不出选档对不对；74 个已验收的任务记成“未集成”（该项目没有 `hq/integration` 分支，直接合主干）；版本在 0.29.0 和 0.30.0 之间来回跳。原来的报告因此偏乐观。
- **SKILL.md 变长的原因**：“事后发现也要记”是主会话在收尾之后任何时候都要执行的硬性规则，只放在参考文档里读不到；命令参数的细节在 `record.py` 的帮助里。
- **验收指标**：上线后连续 ≥ 10 个任务：`drift` 覆盖率 ≥ 90%，`model` 覆盖率 ≥ 90%；复盘时抽查台账和 PLAYBOOK 里写到的事后问题，都有对应的 `late` 记录（人工核对）。
- **验收判定**：`coverage.fields.drift.rate >= 0.9 n>=10 since=0.30.1`；`coverage.fields.model.rate >= 0.9 n>=10 since=0.30.1`
- **验证方式**：指标（脚本行为已由 `tests/test_monitor_fidelity.py` 覆盖并实跑通过）
- **状态**：已撤回（2026-12-29 复盘：只撤回效果说法、代码保留；20261229-0150-v1-batch drift 覆盖 0.80 < 0.9，n=81，缺失集中于 auth02-7b3b~auth03-pr2 16 条；model 覆盖 1.0 达标；疑似事后发现未见 record.py late 补记；2026-12-31 复盘再次未达到，维持“只撤回效果说法、代码保留”：coverage.fields.model.rate = 0.87 < 0.90，n=280，since=0.30.1，34 条 inherit、2 条 unknown；r1l 漂移记录 0%，r1g/B-337 漏记 late；根治改动见“未发布”段 2026-12-31 的三条；2026-12-31 Vaultia 复盘同样未达到：drift 1.0（n=281），model 0.88 = 246/281 < 0.9，缺的 35 条全在 0.34.0 的 b1–b4/p1，0.35.0 为 242/242；2027-01-01 x-argus 复盘：drift 99%、model 100% 达标，但合入后的问题仍漏记 late，2026-12-30 查到 2 个、2027-01-01 又查到 1 个；替代改法见“未发布”段“合入后的问题和没收口的 run 由脚本提醒”）
- **复盘报告**：无（人工改动，2026-12-27 监控审核）
- **复盘记录**：2026-12-30 待人工核对：drift 98.1%、model 92.1% 达标，w6-b-446 有 late、B-143-sec-r3 已补记 late --correction；但 2 项 run 级通道策略纠偏无挂载字段，B-120-fix/B-320 缺 severity_by_stage

### 复盘能接上次、能回答“插件变好了没有”
- **改动**（`skills/hq/scripts/runs-persist.sh`、`record.py` 的 `close`、`metrics.py` 的 3f 节；`skills/hq-retro/SKILL.md` 第 3、4 步和“输出”；本文件“格式说明”的规则）：
  - 复盘报告（`.hq/retro/<日期>.md`）随运行记录一起存到 `hq/runs` 分支、一起取回；分叉和覆盖规则与运行记录相同。
  - 收口时，项目用 `hq/runs` 分支而有记录还没存进去，就列出来提醒。
  - 按版本对比表加“首轮 C/H 率”（交付时第一轮审核就查出严重问题的占比）；复盘清单第 20 项先回答插件有没有变好，第 6 项先抽查记录与 git、CI、台账是否一致。
  - 撤回要写明是“已改回”还是“只撤回效果说法、代码保留”。
- **原因/假设**：复盘第 1 步要读上一份报告的“被否决的建议”和“未决证据”，但报告只留在云端容器里，两个项目的仓库里一份都没有；`hq/runs` 曾约 47 小时没存，其间 22 个以上 run 只在容器里；191 条改动里 165 条待验证，14 条已撤回的几乎都没改回代码；按版本看返工率分不清是质量变差还是审得更细。改后每次复盘能接着上次做，并有一个多审几轮也改不了的结果指标。
- **验收指标**：之后连续 2 次复盘都读到了上一份报告；每份报告都写了“插件变好了没有”的结论和样本量。
- **验收判定**：不适用：要看复盘报告的内容，指标报告里没有这个字段。
- **验证方式**：观察，到期 2027-03-31（脚本行为已由 `tests/test_runs_persist.sh`、`tests/test_monitor_fidelity.py` 覆盖并实跑通过）
- **状态**：已验证（2026-12-31 复盘：人工核对“达到”，连续 2 次复盘 `.hq/retro/2026-12-31.md`、`.hq/retro/2026-12-31-2.md` 都经 `runs-persist.sh fetch` 读到了上一份报告，并给出结论和样本量）
- **复盘报告**：无（人工改动，2026-12-27 监控审核）
- **复盘记录**：2026-12-30 观察中：x-wallet 连续第 1/2 次成功接续上次复盘报告 .hq/retro/2026-12-29.md 并给出成效结论

## v0.30.0（2026-12-25）

### 派出去的任务，断电断网也知道做到哪、出没出事
- **改动**（`skills/hq/scripts/` 的 `coord.py`、`coord_exec.py`、`dispatch.py`、`federated-locks.py`；`references/dispatch.md` 第 3–6、8 节；`docs/design-dispatch.md`、两份 README）：
  - 执行端每 10 分钟往协同分支报一次“还活着”，每进一步报第几步；`--watch` 的派发器有任务没结束时也报。状态据此写出疑似中断、疑似卡住、电脑可能离线、没有派发器来取，每种带下一步怎么办。只提示，不自动重派。`coord.py wait` 会为这些各返回一次。
  - 同一个主会话标识下的两个会话不会重复验收、合入：先占住结果，1 小时没动作自动放开，`sync --take` 接手。已经合入、没来得及登记的，`premerge` 会认出来。
  - 返工每次用新的代码分支 `hq/<会话ID>.a<N>`，上一次的会话还活着也写不进来。
  - `publish` 输出 `patrol`：可以直接放进定时任务的话，带原来的主会话标识，云端容器重建后也能接着收。
  - 派发器断网后的重试间隔最长 120 秒（原来 300 秒）；断网时在本机做完的任务，“已用时”按实际用时显示。
  - `dispatch.py --plan <计划>`：主会话在本机时，一条命令发布、派发、等到都有结果。
- **原因/假设**：用户要求云端主会话也能派任务，而且知道结果不能靠派发器。此前状态本来就只读 GitHub，但任务中途断了只会一直显示“已开工”，要等到预计用时 2 倍。改后 30 分钟左右就能看出来。
- **验收指标**：之后 3 批云端主会话派出的任务里，执行会话中断的都在 60 分钟内被标出来；同一结果重复合入 0 次；正常任务被误标疑似中断不超过 1 次。
- **验收判定**：不适用：要人工核对，指标报告里没有这些字段。
- **验证方式**：观察，到期 2027-03-31（判断规则、占位、过期、返工分支、一条命令已由 `tests/test_dispatch_health.py`、`tests/test_dispatch_flow.py` 覆盖；2026-12-25 实测过派发器断网 35 分钟和 9 分钟、中间强制退出再恢复，经过见 `references/dispatch.md` 第 5 节）
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-30 观察中：w6-b-166 30m 无消息后安全 reclaim（已推 20 提交）
- **复盘记录**：2026-12-31 观察中：r1k 跨批回收 b-376/b-353 零重复合入；r1l 持续跟踪 b-111 a3 步骤 1/4（4.4m）

### 指定的思考深度做不到就拒绝启动
- **改动**（`skills/hq/scripts/cli-worker.sh`、`backends/` 的 `antigravity.sh`、`claude.sh`、`cursor.sh`、`dsh.sh`、`kimi.sh`、`opencode.sh`；`references/runtimes.md`、`hosts/` 的 `antigravity.md`、`dsh.md`、`kimi.md`；两份 README）：
  - `--effort` 写了模型没有的档位、或 CLI 不能指定深度时，退出码 2，什么都不建，并列出可用的。以前会就近换档或忽略，只在 notes 里写一句。
  - Claude worker 指定深度时去掉环境变量 `CLAUDE_CODE_EFFORT_LEVEL`，它会盖过 `--effort`。
  - 新增 `cli-worker.sh run`：一条命令派一个本机任务并等它结束，不经过 GitHub。任务没做成时退出码是 1；CLI 说做完了、但操作因为没有权限被拒又什么也没改的，算失败并说明原因（实测 Claude 在没信任过的目录里会这样，原来误报成功）。
- **原因/假设**：用户要求能指定模型档位和思考深度；悄悄换档时，用户以为的和实际跑的不一样，用量和质量都没法对比。
- **验收指标**：之后的运行里，worker 实际深度和指定的不一致 0 次。
- **验收判定**：不适用：指标报告里没有实际深度字段。
- **验证方式**：回归：`tests/test_cli_worker.sh` 的 “refuses --effort” 各项和 `run:` 各项（2026-12-27 实跑通过：该文件 116 项全过）。
- **状态**：已验证（2026-12-29 复盘：`--check-changelog` 整项结论“可结案”，回归 `tests/test_cli_worker.sh` 116 项实跑通过）
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-27 待人工核对：验证方式缺“通过”与实跑结果，被 `--check-changelog` 拦截；本条已补写 2026-12-27 实跑通过的结果，等下次复盘结案

### 任务有结果时，派发器自动叫醒主会话
- **改动**（`skills/hq/scripts/` 的 `coord.py`、`dispatch.py`、`cloud-backends/codex.py`、`cloud-backends/claude.py`；`skills/hq/references/` 的 `dispatch.md` 第 5 节、`playbook-template.md`、`hosts/codex.md`、`hosts/antigravity.md`、`hosts/claude-code.md`；`docs/design-dispatch.md`、两份 README）：
  - 发布、返工、接管、同步时，把主会话的平台和会话 ID 登记到协同分支 `sessions/`。任务交付、失败或启动不明后，启动它的派发器给主会话发一句固定的通知，让它运行 `/hq --sync`。支持 Codex 云端和本机、Claude 云端。
  - Antigravity 主会话从外面叫不到，改为自己在后台运行 `coord.py wait` 等结果。
  - 写明主会话可以派同模型的任务。PLAYBOOK `federated.dispatch_notify: false` 关闭通知。
- **原因/假设**：Codex 和 Antigravity 的主会话不能自己开独立的云端会话，并行多了只能手工开会话、来回报状态。派发 v0.29.0 已经自动，剩下的手工是“告诉主会话做完了”。改后这一步应为 0 次。
- **验收指标**：之后 3 批 Codex 或 Antigravity 主会话派出的任务，用户手工提醒主会话收结果 0 次；同一结果重复通知 0 次。
- **验收判定**：不适用：要人工核对，指标报告里没有这些字段。
- **验证方式**：观察，到期 2027-03-31（登记、合并通知、不重复、补发、失败重试、关闭已由 `tests/test_dispatch_wake.py` 覆盖；三种叫醒命令 2026-12-25 在 macOS 上各实测一次，Codex 本机和云端主会话各用 1 个真实任务走通）
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.29.0（2026-12-24）

### 任务包经协同分支自动派发和回收，不用再手工贴提示词和卡片
- **改动**（新增 `skills/hq/scripts/` 的 `coord.py`、`coord_exec.py`、`dispatch.py`、`cloud-backends/`，`skills/hq/references/dispatch.md`，`docs/design-dispatch.md`；`federated-locks.py` 的提示词模板多一种交付方式；`skills/hq/SKILL.md` 第 0 步、`references/modes/federated.md`、`references/modes/report-stop.md`、`references/playbook-template.md`、`references/hosts/antigravity.md`、`references/hosts/claude-code.md`、`references/hosts/codex.md`、`references/backlog-schema.md`、`references/federated-sessions.md` 第 5 节、两份 README）：
  - `/hq --pack [N] --publish` 把整批任务推到固定的协同分支 `hq/dispatch`（独立历史，只存任务和状态）。写界、公共收敛文件、归属主会话都存在上面，本地锁表成为可重建的副本，任务在跑时预留不再因 24 小时到期。
  - `/hq --dispatch` 在用户本机认领任务并启动云端会话，不依赖大模型。接了 Antigravity（`agy --remote-agent`）、Claude（`claude --cloud`）和 Codex（`codex exec --cloud`，要 0.180.0 或更新）。首次在一个仓库使用要用户在终端里确认。
  - 在哪跑用 `--where` 选：`auto`（默认）走云端，`local` 整批在本机跑；和任务难度无关。计划里标了 `must_local`（写明原因）的任务总在本机跑。云端用不了就停下写明原因，不自动改到本机。在本机跑要用户在本机单独允许。
  - 模型和思考深度不能准确指定的一律拒绝：Kimi、Cursor、OpenCode、没有对应档位的模型、太旧的 Codex。
  - 计划 JSON 和 `backlog.json` 加 `must_local` 字段；`check-plan` 报出不认识的字段，发布时直接拒绝。
  - `/hq --sync` 不贴卡片时从协同分支收结果，验收、合入前核对、登记集成都要归属主会话；`--status` 看全部任务，`--watch` 等到有变化再收；自动接力加了每轮、累计、连续失败三道刹车。
  - 不带 `--publish` 的 `--pack` 和三张卡片不变。
- **原因/假设**：云端主会话调不了其他厂商的 CLI，每个包要手工贴两次、贴回两次。改后每批只剩发布和收取，手工贴的次数应为 0，且不因抢占或中断重复启动。
- **验收指标**：之后 3 批用 `--publish` 的任务，手工贴提示词或卡片 0 次、同一尝试重复启动 0 次、写界冲突后合入 0 次；F 通道非审核任务一次通过率不低于改动前。
- **验收判定**：不适用：要按批次人工核对协同分支上的记录，指标报告里没有这些字段。
- **验证方式**：观察，到期 2027-03-31（协议和派发逻辑已由 `tests/test_dispatch_flow.py`、`tests/test_dispatch_sync.py`、`tests/test_dispatch_run.py`、`tests/test_dispatch_guards.py`、`tests/test_dispatch_where.py` 覆盖；2026-12-23 在公开仓库上用 Antigravity 端到端跑过 5 个小任务、Claude 云端 1 个；2026-12-24 又经派发器跑通 Codex 云端 2 个、Claude 云端 1 个、必须本地的任务 1 个）
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-29 观察中：7 条 F 任务仅 v1b2-obs01(T2) 云端收口，6 条 T3 全收回本机
- **复盘记录**：2026-12-30 观察中：0.35.0 F 通道非审核一次通过率 1/4=25.0%（vs 0.34.0 7/19=36.8%，样本小且已停用外派）
- **复盘记录**：2026-12-31 观察中：antigravity/F 样本 9 → 16（一次通过 1/16=6.2%、交接率 31.2%）；r1k/b-466 done[]>200 触发 anomaly；本机派发器缺 --only claude 未认领 xrev1/xrev2
- **复盘记录**：2026-12-31 观察中：Vaultia p5-r1w5 被异机 disp-f64c2709 认领后，因缺起点提交而 interrupted

### 几个本机任务同时启动时，不再偶尔有一个建不出 worktree
- **改动**（`skills/hq/scripts/cli-worker.sh` 的 `start`）：`git worktree add` 改成排队执行，用 `.hq/worktree-add.lock` 上的文件锁；锁随进程退出由系统释放，等 60 秒还拿不到就照常建。
- **原因/假设**：git 建 worktree 时会读其他 worktree 的登记文件，读到另一个 `start` 刚建出、还没写完的就报 `failed to read .git/worktrees/<ID>/commondir`，那个任务启动失败。2026-12-24 在 GitHub 的 macOS 自动测试里出现 1 次（12 个里 1 个）。
- **验收指标**：同时 `start` 的几个任务，建 worktree 的步骤不重叠，全部启动成功。
- **验收判定**：不适用：由回归测试覆盖，指标报告里没有这个字段。
- **验证方式**：回归：`tests/test_cli_worker_lifecycle.sh` 的“4 个同时 start：建 worktree 排队，不重叠”（改前重叠 3 次，改后 0 次；2026-12-27 实跑通过：该文件 53 项全过）。
- **状态**：已验证（2026-12-29 复盘：`--check-changelog` 整项结论“可结案”，回归 `tests/test_cli_worker_lifecycle.sh` 53 项实跑通过）
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-27 待人工核对：验证方式缺“通过”二字，被 `--check-changelog` 拦截；本条已补写 2026-12-27 实跑通过的结果，等下次复盘结案

## v0.28.0（2026-12-24）

### Claude Code 选档：T2 改用 opus/low，T3、T4 默认都用 opus/medium，反复解决不了才升 high
- **改动**（`skills/hq/calibration.md` 规则 4、5、9、12 和映射表；`skills/hq/references/hosts/claude-code.md` 第 3 节；`skills/hq/SKILL.md` 第 3、7、8 步；`skills/hq/references/` 的 `review-protocol.md`、`federated-sessions.md`、`metrics-schema.md`、`model-data.md`、`stages/common.md`；`skills/hq-plan/SKILL.md`；`skills/hq/scripts/` 的 `tier_effort.py`、`federated-locks.py`、`metrics.py`；`PROMPT.md`、两份 README）：
  - T2 由 sonnet/medium 改为 opus/low；T1 拿不准时固定用 sonnet/medium（不升到 opus），T2 上调一步用 opus/medium。用户要省钱优先时 T2 仍可用 sonnet/medium。
  - T4 由 opus/high 改为 opus/medium，T3 不再因风险 2 或验证难度 2 加到 high（用户决定，2026-12-24）。同一问题失败 2 次、且有根因或拆小的结论，才用 opus/high 试一次，`flags` 记 `escalation:high`；仍失败就停下问用户，`xhigh` 要用户同意。升 high 不重置审核轮数，到上限照旧停下，用户批准后才继续。
  - T3、T4 配置相同，靠流程区分：T4 先有定稿方案或根因结论再实现，产出用 opus/medium 审。
  - T0 的查找、汇总、审阅由 haiku/low 改为 sonnet/low；haiku 只做改名、格式化、改文案、改配置值。
  - opus 的产出（含 T2）至少用 opus/low 审。
  - `tier_effort.py` 加 `--stuck`，计划 JSON 加可选的 `stuck`；`--risk`、`--hard-verify` 和计划里的 `risk`、`hard_verify` 仍接受，不再影响深度。`--model` 列表里 T2 的首选由 codex 改为 claude（opus/low 57 分对 gpt-6.2-sol 50 分）。
  - 其他宿主的映射不变。已写进 PLAYBOOK“选档偏好”的旧映射优先级更高，不会自动改。
- **原因/假设**：Artificial Analysis Coding Agent Index v2.1（2026-12-24 复核）：opus/low 57 分、13.4 分钟，sonnet/medium 50 分、15.4 分钟，按“质量、用时、token”的顺序应选前者，代价是每任务 $1.56 对 $0.66；opus 从 medium 到 high 只多 1 分、花费多 26%，而旧规则下 T3 的 75 种打分组合有 57 种会用 high；haiku/low 综合分 17，sonnet/low 46，用时相当。评测不是本插件的任务，分数线也是参照得分定的，需运行数据验证。
- **验收指标**：T2 的非审核任务一次通过率不低于改动前，平均 actual_min 不升高；T3、T4 的非审核任务一次通过率不低于改动前、平均 cost_usd 更低；`escalation:high` 的任务过半能解决（每组至少 5 个任务）。T3、T4 的一次通过率下降就撤回对应部分。
- **验收判定**：不适用：要按档位和模型对比改动前后，单个表达式写不出，由复盘人工判定。
- **验证方式**：指标（脚本行为已由 `tests/test_tier_effort.py`、`tests/test_metrics_retro.py` 覆盖；新映射未在真实任务上实跑）
- **状态**：待验证
- **复盘报告**：无（人工改动，依据为用户 2026-12-24 的决定和对公开评测的复核）
- **复盘记录**：2027-01-01 样本不足：x-argus opus/low 只有 4 条；opus/high 8 条都没有 escalation:high 标记，这项指标算不出

## v0.27.1（2026-12-24）

### 逐任务收尾：任务合入或放弃的同一回合就 `finish`，子会话一回报就 `mark --claimed`
- **改动**（`skills/hq/SKILL.md` 第 7 步“监控”、第 9 步“收尾”；`skills/hq/scripts/record.py` 只改开头说明）：第 9 步由“审核归并后，一批一次”改为每个任务合入或放弃的同一回合就 `record.py finish` 这一个任务，批末只做 `close`；第 7 步新增“子会话一回报就停表”（不分通道，含审核任务），先 `record.py mark --claimed` 再审核。第 7 步原来的“回报一到就进入审核”并入这一条，第 9 步删掉两处重复说明；SKILL.md 因本条和下一条净增 277 字节，都是执行时必须看到的硬性步骤和登记字段，不能移到按需读取的文件。
- **原因/假设**：常驻模式滚动派发，没有明确的批末，整批记录漏写，用时也把等待算了进去。2026-12-23 的 6 个 run、51 条任务是事后补录，actual_min 0/51；w38 的 4 条 REV 任务 actual_min 都是 616 分钟。改后中断不丢记录，用时可信。
- **验收指标**：之后 3 个 run 里 issues 覆盖率 ≥ 90%，actual_min 覆盖率 ≥ 80%；事后补录 0 条（人工核对：看 `finished_at` 和合入提交的时间）。
- **验收判定**：`coverage.fields.issues.rate >= 0.9 n>=10 since=0.27.1`；`coverage.fields.actual_min.rate >= 0.8 n>=10 since=0.27.1`
- **验证方式**：指标
- **状态**：已撤回（2026-12-27 复盘：触发 quality_guard 35%→95% p=0.00，仅撤回效果声明、保留代码与规则；自身 issues/actual_min 覆盖率均 100%，但 mark --claimed 退化致 review_wait_min 46.2%，且返工率差异受审核行占比 76/176→0/39 与跨宿主混杂）
- **复盘报告**：`.hq/retro/2026-12-24.md`
- **复盘记录**：2026-12-27 待人工核对：护栏改为同口径、不再逐条归因后重跑，本条由“未达到”变为“待人工核对”（返工率 56% → 93%，同一段有 10 条改动）；另有 `review_wait_min` 覆盖率 46.2% 的退化，撤回结论不变

### 登记清单加 `score`，缺了告警、不拦截
- **改动**（`skills/hq/SKILL.md` 第 6 步“整批登记一次”、`skills/hq/scripts/record.py` 的 `register`）：字段清单加 5 维打分 `score` 和各维键名；登记时没有 `score`、或没有一维是 0/1/2（与覆盖率口径相同）的任务合并成一条 `warnings`，照常登记。
- **原因/假设**：字段清单没提 score，选档打分无法复盘：score 覆盖率 0.27.0 为 1/51，之前为 61/202。改后打分维度表（3i）可用。
- **验收指标**：score 覆盖率 ≥ 80%。
- **验收判定**：`coverage.fields.score.rate >= 0.8 n>=10 since=0.27.1`
- **验证方式**：指标
- **状态**：已验证（2027-01-02 维护者裁决：x-miniapp 2026-12-26 与 x-argus 2026-12-27 自身 score 覆盖率均达 100% ≥ 80%；原 2026-12-27 撤回系旧版 quality_guard 混入审核行与单条归因所致，纯告警不拦截规则不会抬高返工率）
- **复盘报告**：`.hq/retro/2026-12-24.md`
- **复盘记录**：2026-12-27 待人工核对：护栏改为同口径、不再逐条归因后重跑，本条由“未达到”变为“待人工核对”（返工率 56% → 93%，同一段有 10 条改动）；自身指标达标，撤回依据只剩整段返工率，建议下次复盘改回“待验证”再判

### 一次通过率另列“非审核任务”，选档和降档信号按它判断
- **改动**（`skills/hq/scripts/metrics.py` 的 3a–3d 分组、“一次通过率 < 60%”“可能降档”和规则 9/11 标记信号；`skills/hq/references/metrics-schema.md` 汇总口径）：3a–3d 加一列“非审核任务一次通过率”（写成“34.8%（8/23）”；JSON `nonreview_first_pass_*`，验收判定可读）；上述信号的数值、样本量、区间和覆盖率都只用非审核任务，“可能降档”的样本也去掉审核任务。原来的一次通过率列和 `first_pass_*` 不变，不推翻“一次通过率保留旧口径”的裁决。
- **原因/假设**：审核任务几乎必然一次通过，混在一起会高估选档效果：最近 10 个 run 审核任务 35/35，非审核任务 15/50；T4 混合 41/56（73%），非审核只有 8/23（35%）。改后选档判断不被抬高。
- **验收指标**：3a 各档新列的分母等于该档非审核已审任务数（人工核对；`attempts` 不可用的任务与旧列一样不进分母，在备注列出）。
- **验收判定**：不适用：表达式只能拿一个字段和常数比，不能比较两个计数是否相等。
- **验证方式**：指标（下次复盘出报告后核对 3a；口径和信号已有回归测试并实跑通过：`tests/test_retro_20261224.py`，v0.27.1 发布后补入）
- **状态**：已验证（2026-12-27 复盘：人工判定“达到”，3a 各档新列分母与非审核已审任务数 100% 吻合：`since=0.27.1` T2 `4/9`、T3 `8/29`、T4 `1/1`；全量 49 runs T1 `2/4`、T2 `17/33`、T3 `50/91`、T4 `42/76`）
- **复盘报告**：`.hq/retro/2026-12-24.md`

### 第 2 轮及以后的修复派出前先落盘审核记录并 `finish`，按 `alerts` 决定去留
- **改动**（`skills/hq/references/review-protocol.md` 第 4 节“次轮”）：第 2 轮起审完仍要修的，派修复前先写 `.hq/reviews/<id>.json` 并 `record.py finish`（`review_outcome` 记 `rework`）；返回的 `alerts` 有 `review_rounds` 就停下，没有才派；用户批准超限的写进“决策”区和 `notes`。
- **原因/假设**：轮次超限的告警只在收尾时才出现，过程中看不到：5 个任务审查 ≥ 4 轮（R1E 5 轮，R1-CI1、T-11-64、R1P-S2、R1P-S5 各 4 轮，跨 3 个 run），“严重度不降”信号 3 条。改后到上限前就停下换做法。
- **验收指标**：审查 ≥ 4 轮且没有用户批准记录的任务为 0（人工核对 `review_rounds` 和 `notes`）。
- **验收判定**：不适用：报告只有“≥3 轮任务数”，也读不出用户是否批准。
- **验证方式**：指标（下次复盘逐个核对 ≥ 4 轮的任务）
- **状态**：已撤回（2026-12-27 复盘：效果未达到，保留规则方向；since=0.27.1 有 12 个任务 ≥4 轮无用户批准记录，最高 21 轮，11/12 无中间 finish）
- **复盘报告**：`.hq/retro/2026-12-24.md`

## v0.27.0（2026-12-22）

### `/hq --pack --model` 支持平台名和逗号列表
- **改动**（`skills/hq/scripts/tier_effort.py`、`federated-locks.py`、`skills/hq/SKILL.md`、`calibration.md`、`references/federated-sessions.md`、`references/modes/federated.md`、两份 README、`.claude/skills/hq-update-models/`）：
  - `--model codex,antigravity`：每个包按档位选出具体模型和思考深度作首选，其余平台列为备选。可用 `claude`、`codex`、`antigravity`、`deepseek`、`kimi`；`cursor`、`opencode` 没有固定映射，要写具体模型名（退出码 2）。
  - 首选顺序：先比得分（差 1–2 分算持平），再比用时、花费；T3 的 gpt-6.3-astra 先于 gemini-4-neon、T4 反过来，是用户的决定（2026-12-22）。
  - `gpt-6.2-sol` 做 T0 代码任务由 low 改为 medium，与规则 12（T0 代码用 T1 映射）一致。
  - 文档主推平台名写法，`--model <具体模型>` 保留为进阶用法。单个模型名、`auto` 和旧计划的行为不变。
- **原因/假设**：以前平台名被当成不认识的模型，只给通用深度，也不提示强弱；写死型号会让所有档位用同一个模型，型号还会过时。
- **验收指标**：平台名和列表在 T0–T4 都给出具体模型和对应深度；不支持的写法报错。
- **验收判定**：不适用：脚本行为由回归测试覆盖。
- **验证方式**：回归：`tests/test_tier_effort.py`（`PlatformTest`、`PackTest`；2026-12-27 实跑通过）
- **状态**：已验证（2026-12-29 复盘：`--check-changelog` 整项结论“可结案”，回归 `tests/test_tier_effort.py` 实跑通过）
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-27 待人工核对：验证方式缺“通过”与实跑结果，被 `--check-changelog` 拦截；本条已补写 2026-12-27 实跑通过的结果，等下次复盘结案

### 修正 Codex 文档里 T0 思考深度与实际不一致
- **改动**（两份 README、`adapters/codex/README.md`、`skills/hq/references/playbook-template.md`、`skills/hq/scripts/assist-config.py`）：Codex 示例、模板默认值说明和 PLAYBOOK 占位值里的 T0 由 low 改为 medium；`assist-config.py show` 对“未设”深度的说明由旧的固定默认值改为“按档位和模型推荐（tier_effort.py）”。只改文字，选档逻辑不变。
- **原因/假设**：v0.26.0 已把 Codex T0 改为 medium，这几处没有同步，照抄示例会存成旧深度。
- **验收指标**：上述各处与 `adapters/tiers.tsv` 的 Codex 列、`tier_effort.py` 对 gpt-6-luna 的 T0 建议一致。
- **验收判定**：不适用：文字修正，没有对应的运行指标。
- **验证方式**：观察，到期 2027-03-15（人工比对一致；`tests/test_assist_config.py` 只覆盖占位值的解析）
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.26.0（2026-12-22）

### 选档优化：T3 不再默认加深、思考深度按模型查表，应用到 `/hq --pack` 等所有推荐模型的场景
- **改动**（`skills/hq/calibration.md` 0.6.0、`skills/hq/SKILL.md`、`skills/hq/scripts/tier_effort.py`（新）、`federated-locks.py`、`assist-config.py`、`metrics.py`、`references/` 下的 `federated-sessions.md`、`review-protocol.md`、`metrics-schema.md`、`brief-template.md`、`playbook-template.md`、`modes/`、`stages/common.md`、`hosts/`（claude-code、codex、antigravity、opencode、generic）、`skills/hq-plan`、`skills/hq-retro`、`adapters/tiers.tsv`、`adapters/render.sh` 和生成的 Codex 模板、两份 README、`PROMPT.md`）：
  - 规则 9：T3 不因拿不准上调到 T4，只有风险 2 或验证难度 2 时把深度加到 high；规则 5：T3 失败先调研或拆小，`xhigh` 只留给最后一次尝试；规则 4：T3 产出的独立审核至少 opus/low；新增规则 12：T0 的代码任务用 T1 映射（Claude Code 为 sonnet/low）。
  - 新增 `tier_effort.py`：按“档位 + 模型 + 任务类型”给思考深度，并判断模型够不够这一档。派发、`--pack`、`--fed`、`--assist`、`--backlog`、审核、交接都查它。
  - `/hq --pack`：计划里不写 `effort` 时由脚本按指定的模型补上（包头和开工报备一致）；模型弱于档位、或写的深度和建议不同时，包头自动标 `⚠`；计划 JSON 新增可选字段 `kind`、`risk`、`hard_verify`。
  - Codex：T0 medium、T1 medium、T2 xhigh、T3 high（原为 low、low、medium、medium），`tiers.tsv` 为 Codex 单列一栏；`assist-config.py suggest` 和自动补全按模型给深度。
  - Antigravity：T1、T2 的 helium 提到 high、xhigh，T3 首选 neon-xhigh，去掉 `claude-sonnet-5-5-medium`；写明 helium 按 API 计价不比 Claude 省钱。
  - `metrics.py` 新增 3j“按任务类型 × 模型/思考深度”（JSON `by_kind_model`）。
  - T2 上调仍用 opus/low，更正理由：代码任务比 sonnet/high 贵约 56%，但得分更高、更快、token 更少。
  - 新增 `references/model-data.md`：插件支持的全部模型的逐档得分、花费、用时、来源、分档规则和没查到的项；`tier_effort.py` 由 10 个模型族补到 22 个，没有可比数据的 `fit` 输出 null。
  - DeepSeek：T3、T4 由 `deepseek-v4-pro` 换成 `deepseek-flash`（1214 版的编程评测已明显超过 Pro、单价更低）；路径二、三的 T1、T2 深度改为 high（没有 medium）。dsh 的深度仍按用户 2026-12-04 的决定（含 T3、T4 的 `max`），只换模型。
  - Kimi：T1、T2 由 K3（官方标为即将下线）换成 K3.1 Pro；写明 high 深度下代码分只有 39；`claude` 接法补官方的深度对应。
  - Codex T0 的深度由 low 改为 medium（gpt-6-luna/low 综合分只有 9）。
  - 新增维护命令 `/hq-update-models`（`.claude/skills/hq-update-models/`，只在本仓库可用、不随插件安装）：一条命令完成调研、更新对比表和支持的模型、调整推荐、测试并开 PR。
  - 两份 README 新增“不同模型的效果差距”：写明效果首先取决于所用模型，插件不能抹平差距。
  - 已保存的用户配置（`~/.hq/config.yaml`、PLAYBOOK）和已装的 `hq-t*` 模板不会自动改。
- **原因/假设**：Artificial Analysis Coding Agent Index v2.1（2026-12-22）里，opus 5.6 从 medium 到 high 只多 1 分、花费多 26%，而旧规则下 T3 的打分组合约 87% 会落到 opus/high；同名思考深度在不同模型上水平差很多（low：opus 57 分，gpt-6.3-astra 34 分），`--pack --model <名>` 按抽象档位给深度会偏低或偏高；haiku 5.5 开到 max 代码分也只有 30。假设改后 T3 花费下降、一次通过率不降。评测不是本插件的任务，需运行数据验证。
- **验收指标**：3j 里 `code · opus/medium` 的一次通过率不低于 `code · opus/high`、平均 cost_usd 更低；Codex T1–T3 的一次通过率不低于改动前；T3 返工率不上升（每组至少 5 个任务）。
- **验收判定**：不适用：要按任务类型和模型分组对比改动前后，单个表达式写不出，由复盘人工判定。
- **验证方式**：指标（脚本行为已由 `tests/test_tier_effort.py`、`tests/test_assist_config.py`、`tests/test_install.sh` 覆盖；新的 Codex、DeepSeek、Kimi 映射和 `/hq-update-models` 未在真实任务上实跑）
- **状态**：待验证
- **复盘报告**：无（人工改动，依据为用户 2026-12-22 提供的六款模型对比报告和同日补充的公开评测调研）
- **复盘记录**：2026-12-27 样本不足：`since=0.26.0` 中 `code · opus/medium` 仅 3 条（还差 2），Codex T1–T3 0 条（还差 5）
- **复盘记录**：2027-01-01 样本不足：x-argus 改动前后任务不可比，且没有花费数据

## v0.25.5（2026-12-22）

### 模型列表更新：Claude Opus 5.6 / Sonnet 5.6 与 Gemini Helium，按“够质量线、花费最低”重定选档
- **改动**（`skills/hq/calibration.md`、`skills/hq/SKILL.md`、`skills/hq/references/hosts/claude-code.md`、`skills/hq/references/hosts/antigravity.md`、`skills/hq/references/federated-sessions.md`、`skills/hq/scripts/backends/antigravity.sh`、两份 README、`tests/test_cli_worker.sh`、`tests/test_federated_locks.py`）：
  - Claude Code：T0–T4 映射不变（`opus` / `sonnet` 别名随版本指向 5.6）；规则 9 的 T2 上调一步由 sonnet/high 改为 opus/low，只在 `opus` 指向 Opus 5.6 时用；写明最低版本 2.1.354、别名指向的判断方法和逐档数据；T3/T4 不换 Fable（与裁决 7 一致）。
  - Antigravity（W 通道）：默认模型由 `gemini-4-hydrogen` 换成 `gemini-helium`，T0–T3 为 low / medium / high / xhigh，T4 用 `gemini-4-neon-xhigh`（没有时用 `gemini-helium-xhigh`）；不再推荐 carbon 和 Claude Opus 5.5。A 通道默认 `inherit` 不变。
  - `antigravity.sh`：`gemini-helium` 登记为 low–xhigh，`max` 就近取 `xhigh`（原样传会退出码 1、worker 失败）。
  - 已保存的用户配置（`~/.hq/config.yaml`、PLAYBOOK）不会自动改。
- **原因/假设**：公开评测（Artificial Analysis v5.1）里 opus 5.6/low 与 sonnet 5.6/high 花费相当（$1.44 对 $1.42），得分更高（58.7 对 54.2），输出 token 更少（30.9k 对 56.7k）；helium/high 达到 hydrogen/xhigh 的得分，输出 token 少约 43%。假设换用后同档一次通过率不降、token 下降。评测不是本插件的任务，需运行数据验证。
- **验收指标**：上线后 T2 上调（`bias:+1(effort)`、模型 opus）的一次通过率不低于此前 sonnet/high，`cost_usd` 不升高；antigravity 辅助 T0–T2 的一次通过率不低于换型号前（每组至少 5 个任务）。
- **验收判定**：不适用：要按模型分组对比改动前后，单个表达式写不出，由复盘人工判定。
- **验证方式**：指标（思考深度就近取档已由 `tests/test_cli_worker.sh` 覆盖；`gemini-helium` 接受 low–xhigh、拒绝 none/max 已在 agy 1.6.1 实测）
- **状态**：待验证
- **复盘报告**：无（人工改动）
- **复盘记录**：2026-12-27 样本不足：`since=0.25.5` 中 `bias:+1(effort)` 仅 1 条（还差 4），antigravity 辅助 T0–T2 0 条（还差 5）
- **复盘记录**：2026-12-31 人工判定：--last 10 中 antigravity:gemini-helium/xhigh 代码 1/8=12.5%、antigravity:gemini-4-neon/xhigh 代码 0/5=0.0%（缺改前对照）

## v0.25.4（2026-12-21）

来源：x-miniapp 复盘 `.hq/retro/2026-12-21.md`（10 runs / 36 tasks，antigravity 形态 A，2026-12-20 ~ 2026-12-21）与 x-argus 复盘 `.hq/retro/2026-12-21.md`（10 runs / 85 tasks，2026-12-13 ~ 2026-12-21）。

### 外部 F 通道用时与分段活跃计时：`mark --minutes`、`finish` `external_min`、禁止回退 HQ 同步耗时、`active_min` 分段与 `efficiency()` 排除异步 F 任务
- **改动**（`skills/hq/scripts/record.py`、`skills/hq/scripts/metrics.py`、`skills/hq/references/federated-sessions.md`、`skills/hq/references/metrics-schema.md`、`tests/test_retro_20261221.py`）：
  - `record.py`：`mark` 新增 `--minutes <N>` 且 `finish` 新增判断字段 `external_min`（均仅限 `channel == "F"`，记录外部同步卡片实报用时写入 `actual_min`，重试时累加）；未提供外部用时时 `actual_min` 显式写 `null`，**禁止**回退为 HQ 侧同步耗时（`dispatched_at→end`）；为多轮复用子代理引入分段活跃计时（`register` / `mark --dispatched` / `register --retry` 开启 `active_started_at`，`mark --claimed` 与成功 `finish` 结束当前活跃段累加至 `active_min`，不计空闲等待）。
  - `metrics.py`：`efficiency()` 计算同步 run 的 `speedup`、`speedup_ceiling` 以及 `speedup>max_concurrency` / `task>wall` 数据矛盾校验时排除 `channel == "F"` 的异步外部任务（`--check-run` 的 `task>wall` 提醒同步排除 `channel == "F"`），但保留其在 `group()`（3a/3b/3c）和总体的 `actual/est` 统计与 `actual_cov` 覆盖率。
  - `federated-sessions.md`（0.6 节）与 `metrics-schema.md`（`actual_min`、`max_concurrency`、“汇总口径 → 效率 / 数据矛盾”）：明确 F 通道 `actual_min` 仅计外部实耗（未知填 `null`）、`REV-*` 审核任务仅计自身活跃耗时（不填整批 `wall_min`）、`max_concurrency` 计实际重叠运行的全部同步 task（含并行 `REV-*`、不含异步 F 通道）。
- **原因/假设**：x-miniapp 中 `record.py` 禁止 `finish` 传 `actual_min` 且按单段首尾计时，致 9/9 F 通道任务 `actual_min=0` 且多轮复用子代理吞入等待时长，触发 4/10 run 时间矛盾并排除 18/36 任务用时比；x-argus 中 7/7 `sync-*` run 将 F 任务回退写成 HQ 同步耗时（如 `w33abc` 6 条任务统一写成 `53m` 而外部卡片报 `129m`/`148m`/`81m`），致全部 7/7 触发 `speedup>max_concurrency` 矛盾并排除 42 条（含全部 T4 39 条）。假设支持 F 通道实报用时（未知填 `null`）、多轮分段活跃计时并排除异步 F 任务参与同步墙钟矛盾校验后，可消除 F 通道 `actual_min=0`/伪耗时与虚假时间矛盾，恢复 `T3`/`T4` 有效用时比与加速比可信度。
- **验收指标**：`tests/test_retro_20261221.py` 回归测试通过；上线后连续 ≥3 个含 F 通道或多轮冷审的 run（since 0.25.4）中 F 通道实报用时覆盖 100%（未报写 `null`，需复盘人工核对）、`efficiency[*].inconsistent` 为空（0 矛盾，需复盘人工核对）、各组 `ratio_excluded == 0`、`T4` 有效用时比样本恢复且 `rework_rate` 不上升。
- **验收判定**：`sum(by_tier[*].ratio_excluded) <= 0 n>=3 since=0.25.4`
- **验证方式**：指标（单元测试已实跑通过：`tests/test_retro_20261221.py`；另需真实运行数据验证 F 通道覆盖与零时间矛盾）
- **状态**：已撤回（2026-12-24 复盘：效果未达到，代码保留；ratio_excluded 37，目标 0，n=4。只撤回效果声明，代码和字段保留）
- **复盘报告**：`.hq/retro/2026-12-21.md`（分别在 x-miniapp 与 x-argus 项目里，不在本仓库）

### 审核归因按 `stage` 分流、统一 `Medium` 严重度映射与 `record.py` 退修强拦截
- **改动**（`skills/hq/references/metrics-schema.md`、`skills/hq/references/review-protocol.md`、`skills/hq/scripts/metrics.py`、`skills/hq/scripts/record.py`、`skills/hq/SKILL.md`、`tests/test_record.py`、`tests/test_retro_20261221.py`）：
  - `metrics-schema.md` 与 `review-protocol.md`：为 `found_issues[]` 新增可选枚举键 `stage`（`"review"` 合入前独立冷审 / `"integration"` 合入后集成审核）；统一 4 级→2 级严重度映射口径（`Critical`/`High` → `major`，`Medium`/`Low` → `minor`，阻断级 `Medium` 退修由 `review_outcome: "rework"` 与 `severity_by_round` 的 `M` 体现，保持 v1 封闭二级枚举）。
  - `metrics.py`：`LIST_KEYS`、`check_task()`、`anon_task()` 增加 `found_issues[].stage` 校验与脱敏（并保留 `issues.severity_by_stage`）；`attribute_detail()`、`integ()`、`is_major()` 按 `stage` 分流——仅 `stage == "integration"`（或兼容旧数据未写 `stage` 且来源任务 `issues.review == 0`）叠加到 `integration` 与 `escaped_major`；`escaped_major()` 优先尊重 `issues.severity_by_stage`（不再被 `extra` 无条件短路）。
  - `record.py`：`cmd_finish()` 在传入 `review` 审核记录文件且 `review_rounds >= 2` 或检出 `Critical`/`High`（`major`）时，拒绝写入 `review_outcome: "pass"` 或 `"pass_with_fixes"`（退出码 1、不写盘），并在 `review_outcome: "rework"` 且 `attempts <= 1` 时提醒补记 `register --retry`。
  - `SKILL.md`：第 8 步第 3 条就地替换原归因括号说明（0 净增行数），注明合入前记 `stage: "review"`、合入后记 `stage: "integration"`。
  - **`SKILL.md` 仍变长的原因**：本批两处修改（第 8 步第 3 条 + 第 9 步补 `review_wait_min`）总行数保持 283 行不变，字节数 52,002 → 52,064（+62 字节，约 +0.12%），已紧缩原归因重复字句，增量来自必须留在主文件的硬性记录规则与 finish 字段名（第 9 步 3,804 字节，仍低于 4,000 字节约束）。
- **原因/假设**：x-miniapp（12 条合入前冷审任务 `found_issues=67`、6 个任务误判漏网 major）与 x-argus（6 条合入前 `REV-*` 误归因 117 项并致 6 个假阳性 `escaped_major`、`Medium` 跨批映射冲突、`w33abc` 3 轮退修误填 `pass_with_fixes` 致返工率虚报 0%）共同暴露该缺陷。假设按 `stage` 分流、优先尊重 `severity_by_stage`、统一 `Medium` 映射并在 `record.py finish` 对多轮/major 退修硬拦截后，可彻底区分合入前拦截与合入后漏网，恢复 3g 验证分级信号与真实返工率。
- **验收指标**：`tests/test_retro_20261221.py` 与全量回归测试全绿；上线后 ≥3 个含合入前独立冷审且合入后无新缺陷的 run（since 0.25.4）中，合入前拦下的 major 不再计入 `by_verify_level[*].escaped_major`（`== 0`），`avg_issues_integration` 仅反映合入后发现的问题（需复盘结合 runs 明细人工核对）。
- **验收判定**：`by_verify_level[key=high].escaped_major <= 0 n>=3 since=0.25.4`；`by_verify_level[key=code].escaped_major <= 0 n>=3 since=0.25.4`
- **验证方式**：指标（单元测试已实跑通过：`tests/test_record.py`、`tests/test_retro_20261221.py`；另需真实运行数据验证 3g 信号与返工率）
- **状态**：已撤回（2026-12-27 复盘：效果未达到，保留 stage 分流代码；quality_guard 25%→49% p=0.04，且 record.py:777 强拦截未覆盖无 review 文件路径致 12 个多轮任务误记 pass/pass_with_fixes、12 个 C/H 任务误记 minor）
- **复盘报告**：`.hq/retro/2026-12-21.md`（分别在 x-miniapp 与 x-argus 项目里，不在本仓库）

### 非点文件版本回退与同步核验：`skills/hq/VERSION`、`installed_version()` 回退及 Antigravity `update_skill` 同步前检查
- **改动**（`skills/hq/VERSION`、`skills/hq/scripts/metrics.py`、`scripts/bump-version.sh`、`install.sh`、`skills/hq/references/update.md`、`skills/hq/references/hosts/antigravity.md`、`tests/test_retro_20261221.py`）：
  - `metrics.py`：`installed_version()` 在 `.hq-install.json` 与 `.claude-plugin/plugin.json` 之后增加非点文件回退，依次读取 `SKILL_DIR/VERSION` 与 `SKILL_DIR/SKILL.md` frontmatter 的 `version:` 字段。
  - `skills/hq/VERSION`、`scripts/bump-version.sh`、`install.sh`：新增并同步维护顶层非点文件 `skills/hq/VERSION`（发版脚本核对与同步写入，安装脚本在 `stage_skill()` / `src_sums()` 写入并计入 `.hq-install.sum`）。
  - `update.md`（第 4b 步）与 `hosts/antigravity.md`（第 1.3、4 节）：明确 `update_skill` 同步前必须核验 `<暂存>/hq/VERSION` 与 `<暂存>/hq/CHANGELOG.md` 均已就位，并同步后核验云端副本存在这两个非点文件。
- **原因/假设**：Antigravity 形态 A 经 `update_skill` 同步会剥离点文件 `.hq-install.json` 且云端副本缺 `CHANGELOG.md`，导致 x-miniapp（10/10）与 x-argus（10/10）全部 run 报“版本未知”，按版本对比（3f）与 `--check-changelog` 失效。假设以顶层非点文件 `VERSION` + `SKILL.md` frontmatter 回退并在 `update_skill` 前强制核验 `VERSION` 与 `CHANGELOG.md` 就位后，云端形态 A 可自动写入 `plugin_version_at_start` 并恢复 `--check-changelog` 闭环。
- **验收指标**：`tests/test_retro_20261221.py`、`tests/test_release.sh`、`tests/test_install.sh` 通过；经 `update_skill` 同步至 Antigravity 云端后连续 ≥3 个 run（since 0.25.4）中 `overview.runs_without_version` 为空（版本覆盖 100%），且 `metrics.py --check-changelog <hq>/CHANGELOG.md` 正常输出判定表（需云端实测人工核对）。
- **验收判定**：不适用：`overview.runs_without_version` 是字符串列表而非数值，且 `--check-changelog` 需核验云端同步后的文件就位，待真实运行后人工核对。
- **验证方式**：指标（单元测试与安装/发版脚本测试已实跑通过：`tests/test_retro_20261221.py`、`tests/test_release.sh`、`tests/test_install.sh`；另需 Antigravity 云端真实同步后核验）
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-21.md`（分别在 x-miniapp 与 x-argus 项目里，不在本仓库）
- **复盘记录**：2026-12-27 待人工核对：`VERSION` 回退已实证生效（`since=0.25.4` 37/37 run 覆盖 100%，15 个 run 经无 `.hq-install.json` 的 `~/.gemini/skills/hq/VERSION` 写入），但账号级 `~/.gemini/skills/hq/CHANGELOG.md` 仍缺失且停在 `0.29.0`
- **复盘记录**：2026-12-29 人工判定：0.34.0 写入成功，无版本未知 run；云端待续核
- **复盘记录**：2026-12-30 人工判定：8/8 run 100% 记录版本、runs_without_version 为空；但 .claude/skills/hq 仍 0.34.0，账号级 CHANGELOG.md 未核验，3 组测试未复跑
- **复盘记录**：2026-12-30 人工判定：x-wallet Antigravity 云端容器 ~/.gemini/skills/hq/VERSION=0.35.0 存在，但同目录 CHANGELOG.md 仍缺失；本仓仍仅 1 个 run（0.34.0，还差 2 个）
- **复盘记录**：2026-12-31 人工判定：账号级 ~/.gemini/skills/hq 已升 0.35.0 但缺 CHANGELOG.md；仓内 0.34.0 副本致 r1j/r1k/r1l 连续 3 批（43 任务）plugin_version_at_start="0.34.0" != "0.35.0"
- **复盘记录**：2027-01-02 人工判定：Mac 形态 B `batch48..51` 4/4 run 版本 `0.37.1`，仍缺云端形态 A 实测

### 模型假设隔离、`by_assist` 分离 F 通道与审核覆盖率修复：`model:assumed`、`assumed_model_n`、`fed/<tier>`、`review_wait_min` 自动计算与 `review_rounds_coverage` 分母修正
- **改动**（`skills/hq/references/federated-sessions.md`、`skills/hq/references/metrics-schema.md`、`skills/hq/scripts/record.py`、`skills/hq/scripts/metrics.py`、`skills/hq/SKILL.md`、`tests/test_retro_20261221.py`）：
  - `federated-sessions.md`（0.6 节）、`metrics-schema.md`（`flags`、汇总口径与脱敏导出）、`metrics.py`（`EXPORT_FLAGS`、`NOTE_FLAG_RE`、`group()`、`render_md()`）：规定 F 通道收口必须写齐 `host`（当前 HQ 主宿主），同步卡片未回报实际模型（`unknown`）而优先继承开工报备或按包推荐回填时必须打 `flags: ["model:assumed"]`（不另加与 `channel: "F"` 重复的 `external_session` flag）；`group()` 新增 `assumed_model_n` 并在 3a–3d 备注标注“含假设模型 N 条”；`by_assist`（3d）将未填 `assist` 的 `channel == "F"` 任务单列为 `fed/<tier>`，不再混入主宿主 `main/<tier>`。
  - `record.py`：在 `independent_review.ran=true` 且未传 `review` 文件也缺 `review_rounds` 时于 `alerts`（`missing_review_rounds`）和 `warnings` 提醒落盘 `.hq/reviews/<id>.json` 或在 `finish` 补录 `review_rounds`（无 `review` 文件时允许 `finish` 补录 `review_rounds`/`severity_by_round`）；新增 `mark --review-start` 并结合 `claimed_at` 与 `--review-start` 或关联审核任务（`parent`/`deps`/`found_issues`）派发时间自动计算 `review_wait_min`。
  - `metrics.py`：`quality()` 将 `review_rounds_coverage` 分母改为非 `kind == "review"` 的已审任务（`review_rounds_base_n`，同步更新 `N_FIELD`、`render_md` 与 `metrics-schema.md`）。
  - `SKILL.md`：第 9 步 `finish` 字段清单补入 `review_wait_min`（仅补 1 个字段名，不新增段落）。
- **原因/假设**：x-miniapp 中 9/9 F 通道任务未实报模型静默兜底污染 3b、`review_rounds` 覆盖 30.6%（8/19 漏记且分母含 13 条审核任务自身）、`review_wait_min` 覆盖 0.0%；x-argus 中 15 条 F 通道任务在 `by_assist` 被混入 `main/T4`、`14/15` Antigravity F 任务 `model` 记 `unknown`、`w32e` 漏 `host`、`review_rounds` 覆盖仅 4.7%（4/85）。假设隔离假设模型并分离 `fed/<tier>`、要求写齐 `host`、自动计算 `review_wait_min`、提醒补录 `review_rounds` 并修正分母后，可消除 3b/3c/3d 混杂污染并将两项覆盖率显著拉升。
- **验收指标**：`tests/test_retro_20261221.py` 通过；上线后连续 ≥3 个 run（since 0.25.4）中 `quality.overall.review_rounds_coverage >= 0.5`（非审核类已审任务，`x-argus` 目标 ≥ 90%）、`coverage.fields.review_wait_min.rate >= 0.5`、`by_assist` 中 F 通道不再混入 `main/*` 且 `by_host_channel` 无 `unknown/*`、F 通道未实报模型时 `flags` 含 `model:assumed` 覆盖 100%（后三项需复盘人工核对）。
- **验收判定**：`quality.overall.review_rounds_coverage >= 0.5 n>=3 since=0.25.4`；`coverage.fields.review_wait_min.rate >= 0.5 n>=3 since=0.25.4`
- **验证方式**：指标（单元测试已实跑通过：`tests/test_retro_20261221.py`；覆盖率与分组纯净度待真实运行数据验证）
- **状态**：已撤回（2026-12-24 复盘：效果未达到，代码保留；review_wait_min 覆盖 2%，目标 50%，n=124；同条的 review_rounds 覆盖 94% 已达到。只撤回效果声明，代码和字段保留）
- **复盘报告**：`.hq/retro/2026-12-21.md`（分别在 x-miniapp 与 x-argus 项目里，不在本仓库）

### 数据卫生检查扩展与能力缺口/待修规范：`--lint` 新增 4 类告警、`record.py close` 提醒显式写 `capability_gaps: []`
- **改动**（`skills/hq/scripts/metrics.py`、`skills/hq/scripts/record.py`、`skills/hq/references/metrics-schema.md`、`tests/test_metrics_lint.py`、`tests/test_retro_20261221.py`）：
  - `metrics.py`：`lint_runs()` 新增 `missing_review_rounds`（非审核类任务有 `review_outcome == "rework"`、`independent_review.ran == true` 或存在多轮审核任务如 `REV-*-R2`/`R3` 却缺 `review_rounds` 时告警）、`missing_run_meta`（run 缺 `project` 或 task 缺 `host` 时告警）、`unknown_key`（`capability_gaps[]` 含未知键时告警，旧写法 `status` 专门提示改用 `resolved_by`），以及 `found_issues[].{severity,stage}` 枚举越界检查（`invalid_enum`）。
  - `record.py`：`cmd_close()` 在 run 行未包含 `capability_gaps` 时输出提醒（不自动编造 `[]`，提醒主会话显式写 `"capability_gaps": []`）。
  - `metrics-schema.md`（`followups`、`capability_gaps`、“记录检查 → `--lint`”）：保持 `GAP_KINDS` 既有 8 枚举（明确磁盘/容器配额受限归 `host`、工具/依赖缺失归 `tool`），明确无缺口 run 应显式写 `"capability_gaps": []` 且禁用旧键 `status`，明确延期 Low 转入外部待办编号（如 `B-017`）或在后续批次完成时须回填原 `followups[].fixed_in`。
- **原因/假设**：x-argus 中 2 条已解决能力缺口因误用旧键 `status: "resolved"` 被误计为 `unresolved`（6f 虚报 5 未解决，实为 3），5/10 run 省略 `capability_gaps` 致 6f 覆盖率仅 50%；25/25 `followups` 长期停留在 `null` 未闭环；`w17-pack` 写非法 `review_outcome`、`w32e` 漏 `host`、`w33abc` 多轮审核漏记 `review_rounds`。假设通过 `--lint` 机械拦截、`record.py close` 提醒及明确规范后，可消除旧键误计与元数据遗漏，提升 6f 覆盖率与 6e 待修闭环率。
- **验收指标**：`tests/test_metrics_lint.py` 与 `tests/test_retro_20261221.py` 通过；后续 ≥3 个 run（since 0.25.4）的 `capability_gaps` 记录覆盖率 100%（`capability_gaps.n >= 3` 且等于 run 总数，需复盘人工核对）、`--lint` 的 `unknown_key` / `invalid_enum` / `missing_run_meta` 告警均为 0（需复盘人工核对）。
- **验收判定**：不适用：`metrics.py --lint` 的各类告警数与 `capability_gaps` 记录覆盖率占比（`capability_gaps.n / overview.runs`）在报告 JSON 中没有直接对应的单一比率路径，待后续复盘结合 `--lint` 输出与 6f 标题人工核对。
- **验证方式**：指标（单元测试已实跑通过：`tests/test_metrics_lint.py`、`tests/test_retro_20261221.py`；上线后覆盖率与零告警待真实运行数据验证）
- **状态**：已撤回（2026-12-27 复盘：效果未达到，保留 --lint 与提醒代码；since=0.25.4 capability_gaps 覆盖 32.4% [12/37]、since=0.27.1 21.7% [5/23]，missing_run_meta=23）
- **复盘报告**：`.hq/retro/2026-12-21.md`（在执行复盘的项目 x-argus 里，不在本仓库）

---

## v0.25.3（2026-12-17）

### Antigravity 本机单目录收敛与 `dup_notes` 去噪：形态 B 统一落 `~/.agents/skills`，仅形态 A 写 `~/.gemini/skills`
- **改动**（`adapters/hosts.tsv`、`install.sh`、`skills/hq/references/hosts/antigravity.md`、`README.md`、`README.zh-CN.md`、`tests/test_install.sh`）：
  - **按形态自动选择主目录**：`adapters/hosts.tsv` 将 `antigravity` 默认主目录回归 `agents`（`~/.agents/skills`），`reads` 保留 `agents,gemini-skills,gemini-config`；`install.sh` 新增 `is_agy_form_a()` 与 `host_prim()`——本机形态 B（无 `/opt/antigravity/bin`、`agy-plugin-proxy` 与 `~/.gemini/skills`）无论 `--host antigravity`、`--host auto` 还是 `--layout per-host` 均只落唯一用户级目录 `~/.agents/skills`，不再凭空新建 `~/.gemini/skills`；仅在形态 A（云端 devbox）或已存在 `~/.gemini/skills` 时使用 `~/.gemini/skills` 并保留全部无记录接管与非孤儿保护。
  - **收紧 `dup_notes()` 告警与优先级文案**：本机形态 B 不再把项目 `.claude/skills/hq`（仅 Claude Code 读取）误报为 Antigravity 多目录并存，仅在 `~/.gemini/config/skills`、`~/.agents/skills`、工作区 `.agents/skills` 真正并存时提示并按本机优先级（工作区 `.agents/skills` > 全局 `~/.gemini/config/skills` > `~/.agents/skills`）建议用户级只留 `~/.agents/skills` 一份；仅当 `~/.gemini/skills/hq` 存在（形态 A）时纳入项目 `.claude/skills/hq` 检查并提示账号级 `lookup_skill` 覆盖风险。
- **原因/假设**：v0.25.2 在 macOS 本机实测发现，Antigravity 桌面端与 `agy` 已原生读取 `~/.agents/skills`，把默认主目录设为 `~/.gemini/skills` 会导致本机单装 `--host antigravity` 或 `--layout per-host` 凭空多出一份副本；同时在含 `.claude/skills/hq` 的仓库里跑 `--update --host auto` 会对本机不读取的 `.claude/skills` 弹出误报提示。假设按形态分流主目录并收紧 `dup_notes()` 判定后，本机用户只维护单一 `~/.agents/skills`，云端形态 A 仍完整保留 `~/.gemini/skills` 探测、非孤儿升级与 `update_skill` 同步。
- **验收指标**：`tests/test_install.sh` 157 项全过（覆盖形态 B 不新建 `~/.gemini/skills`、形态 A 仍落 `~/.gemini/skills`、`dup_notes` 形态 B 不误报 `.claude/skills`、形态 A 仍告警 `.gemini/skills` 与 `.claude/skills` 并存）；`tests/test_release.sh` 与文档一致性/宿主单测全过；本机仓库实跑 `bash install.sh --list` 与 `--update --host auto` 无多余告警。
- **验证方式**：回归：`tests/test_install.sh`、`tests/test_doc_consistency.py`、`tests/test_doc_wiring.py`、`tests/test_host_verification.py`、`tests/test_release.sh`（157 + 14 + 81 项全部通过）
- **验收判定**：不适用：目录分流与告警去噪由固定回归测试把关。
- **状态**：已验证（2026-12-24 复盘：`--check-changelog` 整项结论“可结案”，回归测试覆盖全部条件）
- **复盘报告**：无（基于 v0.25.2 macOS 本机实测优化）

---

## v0.25.2（2026-12-17）

### Antigravity 目录与升级适配：解除 `~/.gemini/skills` 废弃标记，补全形态 A 探测、无记录副本安全接管与 `update_skill` 流程
- **改动**（`adapters/skill-dirs.tsv`、`adapters/hosts.tsv`、`install.sh`、`skills/hq/references/update.md`、`skills/hq/references/hosts/antigravity.md`、`README.md`、`README.zh-CN.md`、`tests/test_install.sh`）：
  - **目录登记与 `LEGACY_DIRS` 解绑**：`install.sh` 将 `~/.gemini/skills` 移出 `LEGACY_DIRS`（仅保留原 Gemini CLI 项目级目录 `.gemini/skills` 作孤儿清理，继续拒绝 `--host gemini` 退出码 2）；`adapters/skill-dirs.tsv` 新增 `gemini-skills`（`~/.gemini/skills` / `-`）与 `gemini-config`（`~/.gemini/config/skills` / `-`）；`adapters/hosts.tsv` 将 `antigravity` 的专属目录设为 `gemini-skills`、`reads` 设为 `gemini-skills,gemini-config,agents`（单装 `antigravity` 落到 `~/.gemini/skills`，项目范围退回 `<项目>/.agents/skills`，与 `codex` 同装默认 `minimal` 共用 `~/.agents/skills` 防本机版本分裂，`per-host` 分别安装）。
  - **形态 A 探测与 bash 3.2 兼容**：`hosts.tsv` 与 `install.sh` 的 `detect()` 支持多命令（`agy,agy-plugin-proxy`）及多目录（`~/.gemini/antigravity-cli`、`~/.gemini/antigravity`、`~/.gemini/skills`、`~/.gemini/config/skills`、`/opt/antigravity/bin`）；保持 `HQ_NO_CMD_DETECT=1` 屏蔽命令与系统绝对路径探测（另支持 `HQ_ANTIGRAVITY_OPT_DIR` 供回归测试），全程无关联数组且兼容 bash 3.2。
  - **无 `.hq-install.json` 副本安全接管与 `dup_notes`**：`--list` 与 `--update` 识别 `~/.gemini/skills` / `~/.gemini/config/skills` 下由 Antigravity Customizations / `update_skill` 同步、缺少 `.hq-install.json` 的副本，对比新版本展示差异（兼容 `update_skill` 剥离点文件与裁剪 `SKILL.md` 首尾空白）、默认不覆盖（退出码 3），加 `--force` 才先备份至 `$CACHE/backup/` 后接管并补全全部 9 个技能及安装记录；旧版遗留的 `dir_key: gemini` 记录亦就地升级为 `antigravity` 而不当孤儿移走。`dup_notes()` 新增 Antigravity 多目录并存（`~/.gemini/skills`、`~/.gemini/config/skills`、`~/.agents/skills` 与项目 `.agents/skills` / `.claude/skills`）告警与加载优先级说明。
  - **文档与升级流程**：`skills/hq/references/update.md` 新增第 4b 节 Antigravity 账号级 Customizations 同步流程（形态 A 或账号级停在旧版时经用户确认在工作区/主目录内建干净暂存目录、`hq` 附带 `CHANGELOG.md` 并剥离 `scope: project` 安装记录、逐个调用 `update_skill(name, skill_dir)` 同步 9 个技能、清理后 `lookup_skill("hq")` 核验）；同步更新 `skills/hq/references/hosts/antigravity.md`（§1.3、§4）与中英文 `README`。
- **原因/假设**：v0.25.1 实测发现 `install.sh` 仍把 `~/.gemini/skills` 当废弃目录（有 `.hq-install.json` 会被 `--update` 当孤儿移走，无记录的 Customizations 副本则被跳过致 `lookup_skill` 长期停在旧版），`detect()` 漏检形态 A（`/opt/antigravity/bin`、`agy-plugin-proxy`、`~/.gemini/skills`），且云端 devbox 仅改本地磁盘不持久化。假设解绑 `LEGACY_DIRS`、补全形态 A 探测、引入差异展示+备份接管路径并在 `/hq --update` 补齐 `update_skill` 流程后，Antigravity 本地与云端形态的安装、检测、去重与升级均不再误删或遗漏个人技能副本。
- **验收指标**：`tests/test_install.sh` 153 项全过（覆盖形态 A/B 探测、`~/.gemini/skills` 安装/列出/升级不误判孤儿/卸载、无 `.hq-install.json` 副本防误覆盖与 `--force` 备份接管、多目录 `dup_notes`、`--host gemini` 退出码 2 及 bash 3.2 多字节变量检查，改动前新增 21 项全部失败）；`tests/test_doc_consistency.py`、`tests/test_doc_wiring.py`、`tests/test_host_verification.py`、`tests/test_preflight.py`、`tests/test_release.sh` 及全量单测通过。
- **验证方式**：回归：`tests/test_install.sh`、`tests/test_doc_consistency.py`、`tests/test_doc_wiring.py`、`tests/test_host_verification.py`、`tests/test_preflight.py`、`tests/test_release.sh`（改动前 21 项失败，改动后全部通过）
- **验收判定**：不适用：安装、探测、接管、多目录提示与文档接线均由固定回归测试把关。
- **状态**：已验证（2026-12-24 复盘：`--check-changelog` 整项结论“可结案”，回归测试覆盖全部条件）
- **复盘报告**：无（基于 v0.25.1 Antigravity 形态 A 实测问题修复）

---

## v0.25.1（2026-12-17）

来源：x-miniapp 复盘 `.hq/retro/2026-12-17.md`（3 次运行 / 20 个任务，antigravity/A 形态 A 远程云端 devbox，基线 v0.25.0）。

### 验证前移：high 级强制补负向/边界回归用例，code 级跨包接口补契约联调用例
- **改动**（`skills/hq/references/brief-template.md` 验证段 `code`、`high` 两行；`skills/hq/SKILL.md` 第 8 步验证分级表 `high` 行“子会话做”列）：
  - `brief-template.md` `code` 行补充“涉及跨模块/跨包接口调用时，补至少 1 条真实契约联调用例”。
  - `brief-template.md` `high` 行改为在 code 级基础上必须按风险面补齐负向/边界用例（输入大小/OOM 上限、路径与权限边界、CORS/SSRF/沙箱隔离、并发与生命周期竞态、非法契约输入），并在 VERIFY 逐项列出新增负向用例名与结果；仅跑正向单测不得交付 `STATUS: DONE`。
  - `SKILL.md` 第 8 步验证分级表 `high` 行“子会话做”列同行替换为“上一级 + 补负向/边界/并发/安全回归用例（VERIFY 逐项列出）”（不增行数）。
- **原因/假设**：x-miniapp Run 1（t3/t4/t5）与 Run 2（m2-w1a/m2-w1b/m2-w1c/m2-w2a/m2-w2b/m2-w3a）中，high 与 code 级任务仅跑正向单测就交付，导致安全边界、OOM、并发竞态与跨包接口不匹配等 major 缺陷大面积漏到独立审核与合并环节——metrics 3g 与第 7 节 3 条非弱信号显示 verify high（n=9）漏网 4.22 问题/任务、7 任务漏过 major（共 13 个），verify code（n=3）漏网 2.33 问题/任务、2 任务漏过 major（共 4 个）。假设在不加码 doc 级、不强制全量测试的前提下，强制子会话自检补齐负向/边界与跨包契约用例，可把高风险与跨模块代码的 major 缺陷前移暴露。
- **验收指标**：since 0.25.1（n ≥ 5），`by_verify_level[key=high].escaped_per_task <= 1.0`、`by_verify_level[key=high].escaped_major / n <= 0.25`（后者判定语法不支持除法，需复盘人工核对）、`by_verify_level[key=code].escaped_major == 0`，且 `drift_rate == 0`、`integration_pass_rate == 1.0`。
- **验证方式**：指标
- **验收判定**：`by_verify_level[key=high].escaped_per_task <= 1.0 n>=5 since=0.25.1`；`by_verify_level[key=code].escaped_major <= 0 n>=5 since=0.25.1`；`quality.overall.drift_rate <= 0 n>=5 since=0.25.1`；`quality.overall.integration_pass_rate >= 1.0 n>=5 since=0.25.1`
- **状态**：已验证（2026-12-27 复盘：人工核对“达到”，4 项机器表达式全达标，`high.escaped_major/n` 最坏 `1/110=0.0091≤0.25`，剔除 0.27.0 补录 run 后 `0/89=0.0`；`code.escaped_major=0 (n=17)`）
- **复盘报告**：`.hq/retro/2026-12-17.md`（在执行复盘的项目 x-miniapp 里，不在本仓库）
- **复盘记录**：2026-12-24 待人工核对：high 级漏网 major 为 0，但样本（n=54 至 65）里 0.27.0 的部分是补录，独立性不足，下次用当场记录的数据再核对
- **复盘记录**：2027-01-02 维护者裁决：维持“已验证”——2026-12-27 大样本（n=89/17）四项表达式与人工条件全达标；2026-12-26 x-miniapp 小样本撤回建议不反转状态，高危三态漏网已由 v0.38.0 R2 三态核验补强

### 审核与返工记录口径：原地修复 major 计 `rework` 与 `attempts+1`，批量后审须补写覆盖行
- **改动**（`skills/hq/references/metrics-schema.md` task 表格 `attempts`、`review_outcome`、`independent_review` 三行；`skills/hq/SKILL.md` 第 9 步）：
  - `metrics-schema.md` 明确 `review_outcome` 四值边界：`pass`（无实质问题）、`pass_with_fixes`（仅 minor 且无 major 退回）、`rework`（检出任一 major 缺陷或退回 worker 重做/修复，含通过 `message_worker` 复用原空闲 worker 原地修复）、`failed`（未通过/放弃）；`attempts` 补充审核退回同一 worker 修复 major 后重新交付时加 1；`independent_review` 补充先合入、后批量独立审核的任务在审核完成后须向同一 jsonl 追加该 `run_id`+`task_id` 的完整覆盖行（`record.py finish` 修订），补全 `independent_review` 并同步更新 `review_outcome` 与 `issues.severity_max`。
  - `SKILL.md` 第 9 步紧缩重复表述后原地补充上述“选档与审核口径”硬性规则（防质量门槛指标失真，不搬出主文件）。
  - **`SKILL.md` 仍变长的原因**：总行数不变（283 行），字节数 51,562 → 52,002（+440 字节，约 +0.85%）；已先删去第 9 步重复措辞（第 9 步 3,784 字节，仍低于 4,000 字节约束），增量来自留存在主文件的硬性记录口径（`review_outcome` 四值边界与批量后审补写、`kind="review"` 的 `verify_pass` 口径、收尾 `--lint` 自检）。
- **原因/假设**：x-miniapp Run 1（t3/t4/t5）与 Run 2（m2-w1a/m2-w1b/m2-w1c/m2-w2a/m2-w2b/m2-w3a）共 9 个任务检出 17 个 major 后经 `message_worker` 原地修复却仍记 `attempts=1` + `pass_with_fixes`/`pass`，导致表观返工率 0.0%、一次通过率 100.0%，令 `--check-changelog` 质量护栏失效；Run 2 m2-w0/m2-w2a/m2-w2b/m2-w2c 共 4 任务被 m2-r1/m2-r2 归因 13 项（含 5 major）却漏写 `independent_review`，致 6d 漏统计。假设收紧硬性记录口径后，返工率、一次通过率与质量护栏恢复真实灵敏度，6d 与 `found_issues` 归因 100% 一致。
- **验收指标**：改动后复盘中，被 `found_issues` 归因 ≥1 个 major 并退回修复的来源任务记为 `rework` 占比 = 100%（当前 0/9），被 `found_issues` 引用的非审核来源任务携带 `independent_review` 占比 = 100%（当前 8/12 = 66.7%）；需复盘时结合 `metrics.py --lint` 与 runs 明细人工核对。
- **验证方式**：指标
- **验收判定**：不适用：`metrics.py` 汇总 JSON 暂无“归因 major 记 rework 占比”和“被 `found_issues` 引用任务携带 `independent_review` 占比”字段，需复盘时结合 `--lint` 与 runs 明细核对。
- **状态**：已撤回（2026-12-27 复盘：效果未达到，保留口径定义；归因 major 记 rework 仅 13/16=81.3%，且 batch15–25 有 11 条多轮任务误记 pass, attempts=1）
- **复盘报告**：`.hq/retro/2026-12-17.md`（在执行复盘的项目 x-miniapp 里，不在本仓库）

### 验证到位率口径：只读审核任务完整审阅即记 `verify_pass: true`
- **改动**（`skills/hq/SKILL.md` 第 8 步第 3 条“独立审核”末句；`skills/hq/references/metrics-schema.md` `verify_pass` 行与 task 示例）：
  - `SKILL.md` 原地改写该末句（不增行数），区分“被审/实现任务只做部分验证（如缺环境未实机运行）记 `verify_pass: "partial"`”与“只读审核任务（`kind: "review"`）只要完整审阅了规定范围的 diff/代码与契约并输出结构化发现清单，其自身 `verify_pass` 记 `true`（仅未审完规定范围时才记 `"partial"`）”。
  - `metrics-schema.md` `verify_pass` 行同步写明上述口径；将 `t5`（完整审阅 diff 的 `kind: "review"` 示例）改为 `"verify_pass":true`，另增 `t6`（缺真机环境未实机验证的 `kind: "code"` 实现任务）说明 `"verify_pass":"partial"`。
- **原因/假设**：x-miniapp 全部 3 次运行 5/5 个只读 `kind="review"` 任务（r1/r2/m2-r1/m2-r2/r-device）因无 shell 均被误标 `verify_pass="partial"`，占全部 7 个 partial 中的 5 个，将总体验证到位率虚降 25 个百分点（90.0% → 65.0%）、doc 级虚降 62.5 个百分点（100.0% → 37.5%）。假设区分两类任务口径后，验证到位率与 partial 数准确反映真实环境/测试缺口，消除多做独立审核反而压低验证到位率的扭曲。
- **验收指标**：改动后复盘中，完成规定范围审阅的 `kind="review"` 任务 `verify_pass==true` 占比 = 100%（当前 0/5，需复盘人工核对），`by_verify_level[key=doc].verify_rate >= 0.9`（当前 37.5%，n ≥ 3）。
- **验证方式**：指标
- **验收判定**：`by_verify_level[key=doc].verify_rate >= 0.9 n>=3 since=0.25.1`
- **状态**：已验证（2026-12-27 复盘：人工核对“达到”，`doc.verify_rate=1.0 (n=86)`，`kind="review"` `76/76=100%`，剔除补录 run 仍 `60/60=100%`）
- **复盘报告**：`.hq/retro/2026-12-17.md`（在执行复盘的项目 x-miniapp 里，不在本仓库）
- **复盘记录**：2026-12-24 待人工核对：审核任务 60/60 记为 true，0.27.0 的部分是补录

### 规则标记与信号：`model:inherit` 入白名单，3h 基线行排除纯环境元标签，规则 9 信号排除未生效分档
- **改动**（`skills/hq/scripts/metrics.py` 的 `NOTE_FLAG_RE`、`EXPORT_FLAGS`、`is_rule_flag`、`by_flag`、`extra_signals`、`build`；`skills/hq/references/metrics-schema.md` `flags` 行、3h 汇总口径与脱敏导出白名单；`tests/test_metrics_retro.py` 新增 3 个用例）：
  - 在 `EXPORT_FLAGS`、`NOTE_FLAG_RE` 及 `metrics-schema.md` 中注册 `model:inherit`。
  - `by_flag()` 归入 `(无标记)` 基线行的条件改为“不含调档或异常规则标记（`bias:*`、`downgrade:*`、`rate_limited`、`assist_unavailable:*`、`escalation:noop`）”，排除 `billing:*`、`model:inherit`、`effort_env:*` 等纯环境元标签。
  - `extra_signals()` 对 `bias:+1(...)` 规则 9 信号排除带 `model:inherit`（实际未生效分档切换）的任务，仅当有效分档样本 ≥ 5 时触发。
  - `tests/test_metrics_retro.py` 补充 3 个单元测试覆盖基线行排除环境标签、`--export-anon --raw` 保留 `model:inherit` 及 notes 边界提取、以及全量/混合 `model:inherit` 的规则 9 信号行为（改动前 3 个均失败，改动后全部通过）。
- **原因/假设**：x-miniapp 全部 20/20 任务均含 `billing:gemini` 与 `model:inherit`，导致 3h 节 `(无标记)` 基线恒为 n=0 致对照失效、脱敏导出丢弃 `model:inherit`，且 6 个未实际切档的 `bias:+1(tier)` 任务触发无效规则 9 降档信号。假设分离环境元标签与规则标记后，可恢复 Antigravity 等宿主的 3h 对照基线，避免无效降档信号并保证脱敏导出字段完整。
- **验收指标**：`tests/test_metrics_retro.py` 新增 3 个单测通过；下次复盘（总样本 n ≥ 5）全量带 `billing:*`/`model:inherit` 时 3h `(无标记)` 基线行 `n > 0`（当前 0）、`--export-anon --raw` 保留 `model:inherit`、全量 `model:inherit` 不再误报 `[flag bias:+1(tier)]` 信号（后两项需结合真实运行数据复盘人工核对）。
- **验证方式**：指标（单元测试已实跑通过：`tests/test_metrics_retro.py`；另需真实运行数据验证 3h 基线与信号行为）
- **验收判定**：`by_flag[key=(无标记)].n >= 1 n>=1 since=0.25.1`
- **状态**：已验证（2026-12-27 复盘：人工核对“达到”，`batch3–5` 全量元标签下 `(无标记)` `n=9>0`，`--export-anon --raw` 保留 `9/9` `model:inherit`，零误报 bias 信号）
- **复盘报告**：`.hq/retro/2026-12-17.md`（在执行复盘的项目 x-miniapp 里，不在本仓库）

### 数据卫生收尾：`metrics.py --lint`、第 9 步自检接入与 Antigravity 形态 A/B 用量边界
- **改动**（`skills/hq/scripts/metrics.py` 新增 `lint_runs`/`render_lint` 与 `--lint` CLI 入口；`skills/hq/SKILL.md` 第 9 步首段自检句；`skills/hq/references/hosts/antigravity.md` 第 2 节 `worker_usage` 行与第 5 节第 3 条；新增 `tests/test_metrics_lint.py` 6 个用例）：
  - `metrics.py` 新增只读 `--lint` 模式（支持 `--format md|json` 及 `--project`/`--last`/`--since-version`/`--before-version` 过滤，发现告警退出码 1），检查：① 损坏行与关键字段覆盖 <50%；② 有 `tier_score` 却缺 `score` 的任务；③ `risk`/`kind`/`verify_level`/`review_outcome`/`capability_gaps.{kind,remedy,resolved_by}` 非法枚举值；④ `found_issues` 引用的 `origin_task_id` 缺 `independent_review`（`ran=true`）或 `findings`/`major` 计数不匹配。
  - `SKILL.md` 第 9 步首段接入“写完运行 `scripts/metrics.py --lint` 确认损坏行数为 0、关键字段 ≥50%、无 score/批量审核漏写与枚举越界，并回填本批关闭的历史 `followups.fixed_in`”。
  - `antigravity.md` 明确区分形态 B（本地可读 `transcript.jsonl` 累加 token，`cost_usd` 填 `null`）与形态 A（远程云端 devbox 容器内不落盘子代理 `logs/transcript.jsonl`，`tokens` 与 `cost_usd` 均填 `null`）。
  - `tests/test_metrics_lint.py` 6 个用例覆盖干净数据通过、缺 `score`、枚举越界、`found_issues` 与 `independent_review` 缺漏/计数不匹配、损坏行与稀疏关键字段、只读与过滤器（改动前 6 个均失败，改动后全部通过）。
- **原因/假设**：x-miniapp 3 次运行因无收尾数据卫生 lint，导致 `score` 覆盖率跌至 30.0%（缺 14/20）、Run 3 出现 2 处枚举越界（`risk:"medium"`、`resolved_by:"user_local_run"` 致 6f `other×1`）、Run 2 `m2-w1c` `findings=6` 与 `m2-r1` 5 条不匹配且 4 任务漏填 `independent_review`、Run 1 `t6` followup 未回填 `fixed_in`；且 `antigravity.md` 未说明形态 A 无子代理 `transcript.jsonl` 导致 tokens 0% 口径模糊。假设每批收尾运行 `--lint` 可即时拦截卫生问题、拉回 `score` 覆盖率并厘清形态 A 用量边界。
- **验收指标**：`tests/test_metrics_lint.py` 6 个单测通过；下次复盘（n ≥ 10）`coverage.fields.score.rate >= 0.8`（当前 30.0%）、6f `other` 枚举越界数 = 0（当前 1）、`found_issues` 与 `independent_review` 不一致数 = 0（当前 1 处差值 + 4 处漏写；后两项需复盘人工核对并结合 `--lint` 确认）。
- **验证方式**：指标（单元测试已实跑通过：`tests/test_metrics_lint.py`；覆盖率与卫生指标待真实运行数据验证）
- **验收判定**：`coverage.fields.score.rate >= 0.8 n>=10 since=0.25.1`
- **状态**：已撤回（2026-12-24 复盘：效果未达到，代码保留；score 覆盖 19%，目标 80%，n=144。只撤回效果声明，代码和字段保留）
- **复盘报告**：`.hq/retro/2026-12-17.md`（在执行复盘的项目 x-miniapp 里，不在本仓库）

---

## v0.25.0（2026-12-15）

来源：三方交叉评审定稿 `.hq/retro/2026-12-15-cross-review.md` 第 0 波到第 3 波。普通改动，不升版本号。本段分五批，新的在前：

- 第 3 波 E1–E5（自进化：改动验证方式分类、状态回写通道、阶段数据进复盘、行为回归对照表、宿主映射表核实状态），见下面以“第 3 波”开头的五条。只有这五条写了“验证方式”；本段和更早的旧条目没写，照旧按验收指标人工判定，没有批量改状态。
- 第 2 波 C1–C3（场景能力：从零到上线的追溯和冒烟复用、按变更类型追加验收、子会话冷启动），见下面以“第 2 波”开头的三条。
- 第 1 波 S1–S6（结构性改造：归并前统一门禁、交付状态分开记、审核收口办法、记录命令、入口分流与侦察脚本、蓝图跳过证据与发布回执），见下面以“第 1 波”开头的六条。
- 其余条目（包 A：A1、A2、A3、A5、A7；包 B：B2、B4、B5；包 C：C3、C4、C5、C7、C8；包 D：D2、D3；包 E：E1 余项、E2、E4、E5、E6；包 F：F4、F7、F8、F9、F10、F11），主流程和相关文档的接线见“第 0 波其余条目的接线”一条；
- 优先 5 组（上线与需求否决、归并与接力、授权与提交边界、记录保护、资源误判），接线见“接线（优先 5 组）”一条。

### 第 3 波 E1：每条改动标明验证方式（回归 / 指标 / 观察），`--check-changelog` 按它下整项结论
- **改动**：`CHANGELOG.md` 格式说明加“验证方式”和“复盘记录”两项：`回归`（固定回归测试覆盖验收指标的全部条件且实跑通过，写明测试和结果，合入即结案）、`指标`（等运行数据，表达式不强制）、`观察`（只能观察，写到期；到期仍没观察到改为“待验证（未观测、暂缓）”，不算已验证）。`skills/hq/scripts/metrics.py` 的 `--check-changelog`：`parse_changelog` 读“验证方式”行、验收指标全文和暂缓状态；写了验证方式的待验证条目即使没有表达式也列出，JSON 加 `method`、`note`、`due`、`status`、`proposed_status`、`status_changed`（没有表达式时 `machine_verdict` 为 null）；整项结论按验证方式定：回归 → 可结案（缺测试或实跑结果、还有表达式、人工条件或“之后的复盘”“不再出现”这类要等数据的条件时不结案，改为待人工核对并写明原因）；指标 → 机器判定，没有表达式时“人工判定”；观察 → 观察中 / 未观测、暂缓（日期按今天，版本按 CHANGELOG 里已发布的最新版本），机器“达到”也不变成已验证，“未达到”不变软。md 表在原来的“机器判定 / 待人工核对 / 整项结论 / 依据”后加“验证方式”“建议状态”两列，表后写没写验证方式的旧条目条数（不列、不重新分类）。没有新增统计子命令。`references/metrics-schema.md` 的“CHANGELOG 验收判定”、`CONTRIBUTING.md`、README 复盘一段同步。
- **原因/假设**：CL-04、AG-07、CX-24、CX-D9、裁决 5：105 条改动里 102 条一直是“待验证”，只有 6 条有机器表达式；纯靠测试就能确认的改动没有结案的出口，只能观察的改动又容易被“没出事”当成验证过。假设按验证方式分类后，回归类在下次复盘即可结案，观察类到期明确暂缓，待验证积压下降，而不出现“无事故自动结案”。
- **验收指标**：`tests/test_metrics_verify_method.py` 19 个用例（改动前 16 个失败；另 3 个是守护：旧条目不被重新分类、观察类机器未达到不变软、回归类有表达式时按表达式判，改动前就过）；`tests/test_retro_wiring.py` 的 E1Format 3 个（改动前失败）；全量测试通过。之后的复盘里，写了验证方式的条目按方式给出结论，回归类在合入后的第一次复盘被回写为“已验证”，观察类到期的被标“未观测、暂缓”，没有观察类被标“已验证”而没有观察记录。
- **验证方式**：观察，到期 2027-03-15（要看之后几次复盘是否按方式结案；测试部分已实跑通过：`tests/test_metrics_verify_method.py`、`tests/test_retro_wiring.py`）
- **验收判定**：不适用：效果是复盘的结案行为，没有运行指标可写；测试部分由固定回归把关。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`
- **复盘记录**：2026-12-27 观察中（到期 2027-03-15）：`--check-changelog` 准确分流 27 条、保留 145 条旧条目未重分类，并正确拦住 3 条缺“通过”的回归条目
- **复盘记录**：2026-12-29 观察中：本次已正确分流 30 条并保留 145 条旧条目
- **复盘记录**：2026-12-30 观察中：本次准确分流 30 条（4 可结案/15 观察中/6 人工判定/3 样本不足/2 待人工核对），保留 145 条旧条目未重分类
- **复盘记录**：2026-12-30 观察中：x-wallet 上次 5 条回写后分类表由 30 → 25 条，保留 145 条无验证方式旧条目
- **复盘记录**：2026-12-31 观察中：在 model.rate=0.87 时正确输出未达到并对其余受异常 run 影响项保持样本不足

### 第 3 波 E2：`/hq-retro` 状态回写通道：先读上一次复盘报告，回传提示词只带状态有变化的条目和未决证据
- **改动**：`skills/hq-retro/SKILL.md`：路径约定写明复盘报告的文件名格式（`<YYYY-MM-DD>[-N].md`，不含导出和其他评审报告）；第 1 步新增“读上一次复盘报告”（建议、被否决的建议、未决证据；否决过的不再提，除非有新证据并写明）；第 2 步把 `--check-changelog` 结果和上次的否决记录、未决证据交给独立复盘子代理；第 3 步改为直接采用整项结论和建议状态，按验证方式分行（可结案、达到、未达到、样本不足、待人工核对、人工判定、观察中、未观测暂缓、无法解析），写明“无事故不结案”和旧条目不批量改状态；第 4 步清单加“阶段运行”一项；输出的第 2 节分“状态回写”“未决证据”两小节，新增第 7 节“被否决的建议”（用户否决后补记）；提示词改为在有建议、有状态变化或有未决证据任一项时输出，不再只看有没有新建议；提示词模板加“状态回写（只列状态有变化的条目）”“未决证据（只追加复盘记录）”两段，约束里写明状态没变的条目不动，新条目要写验证方式。测试入口与 CI 一致、普通改动不升版本、发版用 `scripts/bump-version.sh`：第 0 波 F11 已改好，核对无缺口，本次未改。按改后抽样补了三处：数据太少时不出建议，但回归类可结案、观察类到期暂缓照常回写；第 1 步的“运行数”只算执行批次，不含阶段运行；只有状态回写和未决证据的提示词不新增 CHANGELOG 条目。
- **原因/假设**：A-12、A-24：只有“有新建议”时才生成回流提示词，“这几条已达到”的结论无处可去；复盘也不读上一次的报告，“否决过的不再提”没有来源。假设改后，已达到或到期的条目在下一次复盘就能回写，被否决的建议不再反复出现。
- **验收指标**：`tests/test_retro_wiring.py` 的 E2Writeback 7 个用例（改动前全部失败）；`tests/test_release.sh` 第 5 节（提示词测试入口、版本号）照常通过；全量测试通过；改前改后各一次同宿主同模型抽样（汇报第四节）。之后的复盘：没有新建议但有状态变化时照样输出提示词；上一次被否决的建议没有新证据时不再出现。
- **验证方式**：观察，到期 2027-03-15（要等真实复盘；测试部分已实跑通过：`tests/test_retro_wiring.py`、`tests/test_release.sh`）
- **验收判定**：不适用：复盘流程的行为，没有运行指标可写。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`
- **复盘记录**：2026-12-29 观察中：本次首次按新通道产出状态回写与未决证据
- **复盘记录**：2026-12-30 观察中：x-wallet 首次完整跑通读上次报告 → 仅回传状态变化（1 条）与有新证据未决证据（10 条）
- **复盘记录**：2026-12-31 观察中：连续第 2 次走通读上次报告并过滤增量未决证据

### 第 3 波 E3：阶段数据进复盘：`metrics.py` 按蓝图编号汇总阶段运行的字段和缺失率
- **改动**：`skills/hq/scripts/metrics.py` 新增 `stage_runs`：有 `stage` 字段的 run 记录按蓝图编号分组（`<蓝图 run_id>-<阶段>` 归到 `stage: blueprint` 的 run，最长前缀优先；其他归“未归入蓝图”），每组列各阶段的 `stage_mode`、`review_rounds`、`review_findings`、`open_assumptions` 和合计，以及蓝图 `stages_run` 里没有 run 记录的阶段；整体给出每个字段的缺失率（无效值算缺失）和阶段记录缺失率。阶段 run 不足 3 条时只列观察，不出按阶段的汇总和信号；够 3 条时出按阶段的评审轮数中位数和意见合计，缺失超过一半的字段出一条“数据不足”信号。报告新增 6g 节，JSON 在 `stages`（没有阶段 run 时为 null，旧报告不变）。`references/metrics-schema.md`、`references/stages/common.md` 第 8 节、`docs/design-stages.md` 去掉“metrics.py 不汇总”的说法；`/hq-retro` 清单第 19 项读 6g 节。
- **原因/假设**：CX-24：阶段技能写了这些字段，但 `metrics.py` 完全忽略，复盘看不到哪个阶段评审轮数多、交给用户的待确认多、哪些字段根本没记。假设汇总后，阶段记录的缺失能被看见并补上，样本够了再据此调整阶段技能。
- **验收指标**：`tests/test_metrics_stages.py` 9 个用例（改动前全部失败）；`tests/test_retro_wiring.py` 的 E3Wiring 2 个（改动前失败）；`--check-run` 对带阶段字段的 run 行照常通过；全量测试通过。
- **验证方式**：回归：`tests/test_metrics_stages.py`、`tests/test_retro_wiring.py`（改动前 11 个失败，改动后全部通过）
- **验收判定**：不适用：报告新增一节，由固定回归测试把关。
- **状态**：已验证（2026-12-24 复盘：`--check-changelog` 整项结论“可结案”，回归测试覆盖全部条件）
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 3 波 E4：行为回归：第 0–2 波的反例对照表入库，缺的补上
- **改动**：新增 `docs/regression-map.md`：定稿第 0 波 41 个条目、第 1 波 S1–S6、第 2 波 C1–C3（另加第 3 波 E1–E5）的每个子反例对应的回归用例，共 327 行；5 行是各波汇报已声明不做的部分。新增 `tests/test_regression_map.py`：每个条目都有行、没有“缺”、引用的 Python 用例在所写的类下、shell 用例的断言标签在文件里恰好出现一次。对照时唯一缺的是 S1 的 B 通道（云端会话推到远程的分支）：`tests/test_merge_gate.py` 新增 `CloudBranchTest` 2 个用例（远程分支的越界改动被拦、本地工作区不算这个任务的；审过后远程又推了一次，`same` 判为不同）。门禁本身的行为本来就对，只是没测到，没有改脚本。不建评测框架，不加 CI 步骤。
- **原因/假设**：CL-05（收窄）：各波反例散在各自的测试文件里，没有一张表能看出哪条定稿条目由哪个用例看守，测试被改名或删掉时也没人发现。假设有了对照表和存在性检查，之后改测试时不会悄悄丢掉某条反例。
- **验收指标**：`tests/test_regression_map.py` 3 个用例（改动前对照表不存在，全部失败）；`tests/test_merge_gate.py::CloudBranchTest` 2 个用例（改动前代码上也通过：补的是覆盖，不是修复）；全量测试通过。
- **验证方式**：回归：`tests/test_regression_map.py`、`tests/test_merge_gate.py`（改动前对照表测试 3 个失败，改动后全部通过）
- **验收判定**：不适用：由固定回归测试把关。
- **状态**：已验证（2026-12-24 复盘：`--check-changelog` 整项结论“可结案”，回归测试覆盖全部条件）
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 3 波 E5：宿主映射表分列“核实日期”和“待核实项”
- **改动**：`skills/hq/calibration.md`“各宿主映射”加一张核实状态表（宿主、核实日期、待核实项，8 个宿主文档各一行）；8 个 `references/hosts/*.md` 的第 3 节末尾加“本节映射的核实状态”两行（`- 核实日期：`、`- 待核实项：`），日期和待核实项从各文档已有的核实记录里摘出，不新写结论，两处文字一致。Claude Code 的待核实项写明“T3/T4 是否改用比 opus 更强的型号：可用性和成本收益未核实；裁决 7：本轮不换，换不换由主人定”。档位映射本身一个字没改，不加每批探测。
- **原因/假设**：CL-10（降级）、裁决 7：映射表的核实时间散在各文档的不同段落，有的只有“待核实”没有日期，看不出哪一档该复核。假设分列后，换型号或复核时能直接看到哪些是旧结论、哪些从没核实过。
- **验收指标**：`tests/test_host_verification.py` 5 个用例（改动前 4 个失败；“宿主文档都在表里”那个是守护，改动前就过）；全量测试通过。
- **验证方式**：回归：`tests/test_host_verification.py`（改动前 4 个失败，改动后全部通过）
- **验收判定**：不适用：文档结构由固定回归测试把关。
- **状态**：已验证（2026-12-24 复盘：`--check-changelog` 整项结论“可结案”，回归测试覆盖全部条件）
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 2 波 C1：从零到上线的追溯表（`stage-status.py --trace`）和版本收口冒烟复用
- **改动**：`skills/hq/scripts/stage-status.py` 加 `--trace`：每条需求一行，列出页面与流程（原型清单的 `requirements`、页面清单的“关联需求”列）、模块（架构文档模块的“关联需求”和“需求映射”表）、任务及状态（计划清单，已取消的不算，写了 `implemented` 证据的不要求任务）。P0 行任一列为空报错（非功能需求不要求页面）；下游引用了需求文档里没有的编号报错，引用已废弃编号警告；没有任务提到（按编号、页面文件或覆盖其关联需求）的页面和模块警告；某阶段没有产物时那一列写“未核对”，外来格式的需求、设计、架构只按编号核对并标“未完全核对”（`verified: partial`）；有错误时退出码 1。另加 `--record-smoke`（候选、环境、范围、项目已有的冒烟入口、结果、回滚记录，六项缺一不记，写进 `launch/releases.json` 的 `smoke`）和 `--smoke-check`（同一构件、环境的通过结果覆盖了范围就 `reuse`，退出码 0；构件、环境或范围变了就 `rerun` 并列出要补跑的范围、沿用的入口和回滚记录，退出码 1）；发布回执显示回执的构件和环境有没有对应的通过冒烟。脚本不部署、不调用任何命令。接线：`/hq-plan` p3 和完成标准、`/hq-blueprint` 计划阶段关卡和完成标准、`/hq-launch` c2 和发布回执、`references/modes/backlog.md` 版本收口、README 脚本表。
- **原因/假设**：AG-17、CX-28、D-15：从想法到计划很细，但没有一张表能看出每条需求落到了哪些页面、模块和任务，P0 漏做只能靠人看；版本收口的冒烟每次重跑，换了构件又可能沿用旧结论。假设有追溯表后，P0 漏页面、漏模块、漏任务在计划阶段就被拦下；冒烟按构件、环境、范围复用后，不改构件不重跑，换了构件一定重跑。
- **验收指标**：`tests/test_stage_status_trace.py` 31 个用例（改动前 27 个失败；另 4 个改动前就过：两个是 argparse 拒收未知参数退出码 2，两个是“不加 --trace 输出不变”“脚本不部署”的守护）；全量测试通过。之后的复盘里不再出现“上线检查时才发现 P0 没有任务或没有页面”“换包后沿用旧冒烟结论”。
- **验收判定**：不适用：由固定回归测试把关；是否减少漏项要看之后的阶段运行记录，复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 2 波 C2：按变更类型追加验收（`references/recipes/`），视觉改动有截图对照脚本（`visual-diff.mjs`）
- **改动**：新增按需读取的 `skills/hq/references/recipes/visual.md`、`refactor.md`、`bugfix.md`、`upgrade.md`（各不超过一页：22、31、23、21 行）。视觉改动：改前 / 批准目标 / 改后截图，按路由、状态、角色、主题、视口抽样，不做全量；先用项目已有的截图工具，没有才用新脚本。重构：先锁定行为（同一组输入比输出、副作用、错误码，事先写“允许的差异”），机械变换优先 codemod，附可直接放进任务说明的段落。修 bug：先失败、后通过，两次结果都写进 VERIFY；难复现时用故障日志、定向断言、未复现说明代替。需求升级：先做影响分析（可用 `--trace`），再对齐文档。新增 `skills/hq/scripts/visual-diff.mjs`：`capture` 连已经在跑的 http/https 页面，按路由 × 视口 × 主题（可带角色登录态）截图，打不开的路由退出码 1；没有 Playwright、或有包但启动不了浏览器时退出码 3（能力缺口，不悄悄降级；可用 `--channel chrome` 用已装的浏览器）；`compare` 只用 Node 自带模块，按文件名配对两三组 PNG，报没变、变了多少（像素占比和范围）、尺寸变了、改后缺图（退出码 1）、新增，带批准目标时报和目标的差距，可出并排对照 HTML。`SKILL.md` 第 0 步第 4 条加一段按变更类型路由（可以组合，第 2 条直接做的小修不读），第 2 步加一条把对应验收写进任务。
- **原因/假设**：CL-06、AG-10、AG-11、CX-11、CX-12：技能文档里“视觉回归、截图对比”出现 0 次，“重构”没有作为一类任务出现；视觉升级靠人看、重构靠现有测试碰运气。假设按类型追加验收后，这几类任务的审核和用户环节发现的问题减少，小修的入口负担不变。
- **验收指标**：`tests/test_visual_diff.py` 16 个用例（改动前脚本不存在，全部失败；截图用例要 Playwright，CI 上 `HQ_REQUIRE_PLAYWRIGHT=1` 必须真跑）；`tests/test_wave2_wiring.py` 的 C2 用例（recipes 被入口和第 2 步引用、每份不超过一页、小修路径不引用 recipes、各份含定稿要求的要点；改动前失败）；全量测试通过。之后同类任务的 `issues.review`、`issues.user` 不上升。
- **验收判定**：不适用：文档和脚本由固定回归测试把关；效果要等同类任务有记录后人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 2 波 C3：子会话冷启动：任务说明按需内联入口、命令和基线，不新建速览文件；复盘有对比口径
- **改动**：`skills/hq/references/brief-template.md` 的“背景与入口”加入口、命令、基线三行，基线分支带 sha；“写说明的要点”加一条冷启动（子会话、W、F 的工作区是新建的，按需内联，不整段搬文档，不新建速览文件）。`SKILL.md` 第 6 步、`references/runtimes.md` W 节、`references/modes/federated.md` 的 `--pack` 说明同样要求。`scripts/federated-locks.py render-prompt` 在任务说明缺“背景与入口”或其中没写入口、命令、基线时输出 `cold_start` 提示（markdown 里是“ℹ 冷启动”），不算模型中立检查的 warnings，`--strict` 不受影响。`references/metrics-schema.md` 加“冷启动对比口径”：同宿主、同类任务比总 token（`tokens` 与 `tokens_incl_cache_read` 分开）、总用时和返工；“首个有效动作耗时”现在没有采集（`record.py` 不记，W 的 `out.jsonl` 没有逐条时间戳），只写定义，不估算。
- **原因/假设**：`SKILL.md` 记载翻译 56 行文档的子代理消耗约 7.3 万 token，大部分花在熟悉项目上；速览文件放在 `.hq/` 下，新建的工作区里没有（定稿已否决）。假设说明里直接给出入口、命令和基线后，同类任务的首个有效动作耗时和总 token 下降、返工不上升。
- **验收指标**：`tests/test_wave2_wiring.py` 的 C3 用例和 render-prompt 冷启动提示用例（改动前失败）；`tests/test_federated_locks.py` 原有 render-prompt 用例不变通过；全量测试通过。效果按新口径比，样本不够写“数据不足”。
- **验收判定**：不适用：首个有效动作耗时还没有采集，口径之外的数据不估算；有样本后人工比较。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 1 波 S1：归并前统一门禁（`merge-gate.py`），A、B、W、F 四个通道共用一个入口
- **改动**：新增 `skills/hq/scripts/merge-gate.py`（复用 `federated-locks.py` 的 git 与写界函数，不另起一套）。`check` 用派发基线和实际候选提交比较（候选变基过时按与目标的共同基点，并提示），另列未提交、已暂存和未跟踪项（A 用 `--worktree` 指向任务的 worktree，W 读 `cli-worker` 的代提交结果、`unowned_tracked` 和主工作区快照），枚举新增、删除、改名两端，查写界（`--owns`/`--owns-file`/锁表 `--lock-file --id`）和受保护文件；删测试、新增跳过标记只进 `review_flags` 提示复核；没有改动默认不通过，只读或无需改动的任务加 `--allow-empty`。`same` 在合入前确认分支还指着审过的那个提交。`SKILL.md` 第 8 步“查漂移”、`/hq --sync` 和 `federated-sessions.md` 的收口改为调用它。
- **原因/假设**：三方评审（CX-02、AG-11、AG-16、CX-D7）复现：第 8 步写的是 `git fetch` 加无参数 `git diff --stat`，看不见已提交的越界改动；各通道各查各的。假设统一入口按提交区间审之后，越界改动在合入前都能拦下，合法的无改动任务照样通过。
- **验收指标**：`tests/test_merge_gate.py` 24 个用例（改动前脚本不存在，全部失败），全量测试通过；之后的复盘里不再出现“合入后才发现越界或审的不是合入的那个提交”。
- **验收判定**：不适用：由固定回归测试把关；运行记录里的 `scope_violation` 由门禁输出填，复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 1 波 S2：交付状态分开记，只有验收通过且提交已集成的任务才解锁后继
- **改动**：`record.py mark` 分开记进程退出、已提交（或无需改动）、声明交付（`DONE`/`PARTIAL`）、已验收、提交已集成；部分交付逐项记（`--items`、`--remaining`、`--accepted --items`）；`record.py ready` 只把自身验收通过且提交已集成（是 `--integration` 分支的祖先）的任务或子项算完成，列出新解锁的后继和要回流的项。`metrics.py` 认识 `delivery` 嵌套字段和 `dispatched_at`/`finished_at`。`SKILL.md` 第 8 步、`/hq --sync` 的 PARTIAL 收口和自动接力改用它。
- **原因/假设**：CX-06、CX-17、AG-02、CX-D1：现在只查越界就把卡片里声明完成的项标 DONE 并自动接力，进程退出、提交、声明、验收混成一个状态。假设分开记之后，没验收或没集成的产物不再被后继当作依据。
- **验收指标**：`tests/test_record_delivery.py` 的四态与逐项用例（改动前全部失败），全量测试通过；复盘里不再出现“后继基于未验收或未合入的产物开工”。
- **验收判定**：不适用：由固定回归测试把关。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 1 波 S3：审核的通用收口办法（`references/review-protocol.md`），代码、文档、F 通道共用
- **改动**：新增 `skills/hq/references/review-protocol.md`：保留现有触发门槛（不给小修新增全量审核）；首轮全量审、审核者不看实现者的结论，宿主文档第 5 节注明能否空历史派发（不能就标“同上下文复核”）；只读审核者返回结构化意见、主会话落盘；逐条分诊（采纳、驳回写理由、延后进待办）；次轮只看上轮意见、修复改动和受影响的回归；默认 2 轮、高风险 3 轮，到上限仍有阻断就停下走根因复核或问用户，不自动通过；影响验收、数据、权限、回滚的问题任何轮次照拦，其余后发问题记迟到发现；“连续两轮同类不通过”和“连续三轮有 Medium 及以上”分别保留；高风险任务统一为“合入前审候选、合入后复测组合”；F 通道按裁决 1 收口（Critical 和 High 清零，Medium 逐条分诊）。`stages/common.md` 第 5 节、`federated-sessions.md` 的审核环节、8 个宿主文档、`SKILL.md` 第 8 步改为引用它。
- **原因/假设**：CL-02、CX-13、CX-09、AG-21、AG-09：审核轮次无上限容易发散，第 8 步两处对高风险任务的写法相反，F 通道的收口标准各写各的。假设统一后审核轮数收敛、不再出现“到上限自动通过”。
- **验收指标**：`tests/test_doc_wiring.py` 的 S3 用例（改动前失败），全量测试通过；复盘时审核轮数达到上限的任务都有根因复核或用户决定的记录。
- **验收判定**：不适用：文档规则，由接线测试把关；轮数和每轮严重度由 `record.py finish` 从审核记录补进 `review_rounds`、`severity_by_round`，复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 1 波 S4：记录命令（`record.py`），派发时整批登记一次，收尾只填判断类字段
- **改动**：新增 `skills/hq/scripts/record.py`：`register` 派发时整批登记一次（任务号含主会话自己做的、派生的审核和重试；归属、授权、基线、验收引用、依赖），登记表 `<run>.tasks.json`；`finish` 从登记表、worker 目录、门禁输出、审核记录和 git 补事实（档位、模型、通道、用时、尝试次数、越界、审核轮数和每轮严重度、交付状态），主会话只填约 10 个判断类字段，传事实字段会被拒；时间戳由脚本打；写入前按 `metrics.py` 校验，不过整批不写；返回运行中告警（审核轮数到上限、尝试 2 次、花费到预算 80%、费用未知）；`close` 收口 run 行并按登记的任务号跑 `--check-run`；`ledger` 把台账任务表渲染在 `<!-- hq:tasks -->` 标记之间；`show`、`status` 中断后读回。兼容没有 worker 目录的 A 通道和主会话任务，不做状态机。`SKILL.md` 第 6、9 步改用它（第 9 步缩短，主会话不必再读 `metrics-schema.md`），台账模板的任务表改为由记录渲染。
- **原因/假设**：CL-03、AG-16、CX-22、CX-29、CX-32 等：手写记录漏行（一批声明 6 条只写了 4 条）、字段靠主会话抄、写错了到复盘才发现。假设改成登记加补事实后，记录不再缺行，主会话花在记录上的上下文明显减少。
- **验收指标**：`tests/test_record.py`、`tests/test_record_delivery.py`（改动前脚本不存在，全部失败），全量测试通过；之后的运行 `--check-run` 的 `missing_records` 为 0。
- **验收判定**：不适用：由固定回归测试把关；缺行情况复盘时看 `--check-run` 输出。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 1 波 S5：入口分流、可选模式按需读取、侦察脚本（`preflight.py`）、矛盾清理
- **改动**：
  - `SKILL.md` 第 0 步改为入口分流：控制命令（`--report`、`--stop`、`--update`、`--lock`/`--sync`/`--unlock`/`--handoff` 和粘贴的卡片、`--assist-show`）只做命令本身；可直接做的小任务写明不受“3 次工具调用”限制，仍按风险验证；从零目标且缺需求、架构、计划时建议 `/hq-blueprint`（不自动运行）；其余进入编排。铁律 1 同步改写。
  - 可选模式移到按需读取的 `references/modes/`：`assist.md`、`standing.md`、`backlog.md`、`federated.md`、`report-stop.md`（内容原样搬移，只改了互相引用）；铁律、质量门槛、验证分级、停止条件、被权限拒绝的处理留在主文件。`SKILL.md` 从 75,689 字节降到 50,676 字节。
  - description 从 815 字符压到 317 字符（dsh 默认截断在 500），去掉标题里的版本号（`SKILL.md`、`PROMPT.md`）。
  - 推送、合入、保存、清理的授权收成一张“授权表”（`自主决策与停止条件` 一节）：`--no-push` 时所有收尾出口远端零写入；未交付的工作区不清理，汇报写本地 SHA 和路径；第 9 步、`report-stop.md` 改为引用它。
  - 新增 `scripts/preflight.py`：第 1 步确定性的读取一次做完（PLAYBOOK 授权项含默认值、台账模式、仓库、CI 触发规则、资源、辅助配置检查、文档阶段状态），只读；工具可用性、授权和实测仍由主会话做。
  - 矛盾清理：`calibration.md` 的 dsh 档位行改为指向 `hosts/dsh.md` 第 3 节（原行含 dsh 不支持的 `medium`，且与宿主文档不一致）；辅助执行者可在评审里提供额外意见但不算独立通过、最终裁决归主宿主（裁决 3；`calibration.md` 规则 10、`stages/common.md`、`docs/design-stages.md`）；规则 3“只读调研最高 T2”写明阶段技能的 T3 侦察例外（`/hq-arch` a1、`/hq-plan` p1）；九处查找技能目录统一为“当前生效的技能根 → `~/.hq/skill-path` → 同一条查找命令”（含 `~/.gemini/config/skills`，项目目录在前），宿主文档的找脚本改为引用它；A 通道“约 10 分钟内的小任务”与第 2 步粒度不一致，删去时长；`/hq-prd` d4、`/hq-arch` a4 并行写同一份文档改为“各写片段、一人合稿”（`stages/common.md` 第 1 节写成通用规则）。
- **原因/假设**：CL-01、AG-06、CX-25、CL-09、CL-13、AG-09、CX-04、CX-26、CX-27、CX-33：可选模式占主文件约 38% 且排在第 0 步之前；描述被截断；规则互相矛盾时模型只能猜。假设主文件变短、入口先分流后，小任务不再被硬拆或卡在“3 次调用”上，从零目标更早走蓝图，压缩后重读的开销变小。
- **验收指标**：`tests/test_doc_consistency.py`（24 个用例，改动前 18 个失败或报错）、`tests/test_preflight.py`（14 个用例，改动前全部失败），全量测试通过；同宿主同模型的前后人工抽样（8 个场景）结果见第 1 波实施汇报；之后的复盘里小任务（预计不到 30 分钟）的运行不再被拆成多个子任务。
- **验收判定**：不适用：文档结构和规则由静态一致性测试把关；行为变化只有人工抽样，复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 1 波 S6：蓝图“可跳过”要有本阶段证据，下一步命令用清单里的首版编号；发布回执
- **改动**：`stage-status.py` 新增 `--record-review`（评审或走查记录，绑定本阶段和上游的指纹）、`--approve-skip`（明确批准的例外，写理由和批准人）、`--record-release`（检查过的候选提交或构件、实际部署的版本、环境、冒烟和观察结果，写进 `<docs_root>/launch/releases.json`）；输出增加每个阶段的 `skippable`、`skip_evidence`，顶层 `recheck`（只重查受影响的阶段）、`first_release`、`next_command`（按清单里实际的首版编号），以及各版本的发布状态（没有回执显示“待发布”，不显示已上线）。`/hq-blueprint` 只在有证据时跳过、`--skip research` 传 `--no-research` 给需求阶段；`/hq-plan`、`/hq-blueprint` 的下一步命令取 `next_command`；`/hq-launch` 写发布回执。
- **原因/假设**：CX-08、CX-28、CX-D3：蓝图判断“可跳过”只看产物齐不齐，下一步命令写死 R1，上线后没有回执。假设有证据才跳过之后，过期或没评审的阶段不会被跳过；有回执之后“已上线”的判断有据可查。
- **验收指标**：`tests/test_stage_status_s6.py` 15 个用例（改动前 13 个失败或报错），原有阶段状态测试照常通过，全量测试通过。
- **验收判定**：不适用：由固定回归测试把关。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 联邦写锁（`federated-locks.py`）：写界匹配按段重写，`**/` 开头、连续 `**`、不带斜杠的目录、`[slug]` 路由都按字面意思生效
- **改动**（`skills/hq/scripts/federated-locks.py` 的路径与匹配部分：`norm_path`、新增的 `norm_file`/`file_list`/`looks_like_file`/`_tokens`/`_seg_witness`/`_path_witness`/`overlap_example`/`case_insensitive_at`，重写的 `compile_glob`/`matches_file`/`patterns_overlap`，`_collect_audit`、`_worktree_state`、`_scope_violations`、`status`；`skills/hq/references/federated-sessions.md` 1.2 的“写界写法”、第 5 节 audit 一行；新增 `tests/test_federated_locks_glob.py`、`tests/test_federated_locks_paths.py`）：
  - 通配按段编译：`**` 单独成段，表示任意多层目录（含零层）；`*`、`?` 只在一段之内；`[`、`]` 是普通字符（Next.js 的 `app/[slug]/page.tsx`），和 cli-worker `--owns` 的写法一致。`**/LEDGER.md`、`a/**/**/b`、`apps/api/**/` 原来编译出永远匹配不上的正则，现在都按字面意思生效。
  - 写界分三类：结尾带 `/` 的是目录；不含 `*`、`?` 的字面路径，最后一段带扩展名的（`BOARD.md`、`src/index.ts`）就是这个文件，其余（`apps/api`、`migrations`、`.hq`）是“这个文件，或这个目录下的全部”；带通配的模式只匹配它写出来的路径。目录名本身带点的要写结尾 `/`。审计时 HQ 独占文件按宽的规则认，本会话写界按窄的规则认，判错时报出来而不是放过。
  - 重叠判断从启发式改成两条写界的精确求交，能给出一条两边都匹配的例子路径。
  - 路径规整：`./`、重复的 `/` 去掉；`..`、绝对路径、`~` 拒绝。锁表所在的卷不区分大小写时，只差大小写的路径算同一个（探测锁表所在目录，`HQ_FED_CASE=insensitive|sensitive` 可强制指定）。
  - 手抄残留直接退出码 2 并指出是哪个字符，不登记：反引号、`|` 尾巴、全角逗号/顿号/分号/冒号/句号、引号、`<占位符>`、没删掉的栏目名、Markdown 转义 `\*`、`{a,b}`、没单独成段的 `**`。
  - git 给出的文件名原样比较，不裁空白、不改反斜杠；`--files-file` 同样原样读，并支持 NUL 分隔。
  - 测试：随机对拍（固定种子，参照实现独立写成，不调用被测函数）对照 `matches_file`、`overlap_example`、`patterns_overlap`；另有 12 个命令行反例用例。
- **原因/假设**：三方交叉评审（AG-01、B-01、B-02、B-07、B-11、B-14、CX 终审）复现了以下问题：
  - `**/*.md` 能锁上，而它覆盖 `BOARD.md`；`**/LEDGER.md`、`**/package-lock.json` 登记成独占或收敛文件后不起作用；
  - `apps/api` 和 `apps/api/users.py` 能同时上锁；`--convergent migrations`、`--hq-exclusive .hq` 形同虚设；
  - `[slug]` 被当成字符集合，自己的文件报越界，无关的单字母目录反而放行；
  - macOS 上大小写不同的同一个文件、`packages/./billing/` 不算重叠；
  - 全角逗号、反引号、`|` 尾巴照单全收；
  - 文件名 `src/space ` 被裁成 `src/space`。

  同一套参照测原始代码：260 个写界里 54 个匹配结果不对，4000 对里 37 对该重叠却说不重叠。假设：匹配和求交按段精确计算、输入先挡掉明显不是路径的写法之后，写锁的保护范围和声明的一致，不再有静默失效的写界。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试（新增 16 个用例，改动前全部失败），对拍里漏配、多配、漏报的重叠均为 0，全量测试通过；之后的复盘里没有“声明了写界或独占文件，却被另一个会话写到”的记录。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有写锁冲突和越界的逐项字段，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 联邦写锁：锁表读写加文件锁；只有 init 建表；坏表不覆盖；预留转活跃取并集；交接文件默认受保护
- **改动**（`skills/hq/scripts/federated-locks.py` 的 `table_lock`、`require_table`、`load_state`、`load_plan`、`effective_lists`、`cmd_init`（新增 `--handoff-file`）、`cmd_lock`、`cmd_unlock`、`cmd_render_cards`、`cmd_render_prompt`、`cmd_status`；`skills/hq/references/federated-sessions.md` 0.1、0.5、1.1、3.0 第 1 步、卡片 1 的 HQ 响应、第 5 节；新增 `tests/test_federated_locks_table.py` 的 11 个用例）：
  - `init`、`lock`、`unlock`、`render-cards --reserve` 在整个“读锁表-校验-写回”期间持有 `<锁表>.lock` 的独占文件锁（`fcntl.flock`），最多等 30 秒。计划在拿锁之前读完，拿锁之后重读锁表再校验。没有 fcntl 的平台打印警告后照常执行。锁表原子替换、冲突不落盘、预留状态机不变。
  - 只有 `init` 会建表。其他子命令遇到锁表不存在退出码 2，报出绝对路径和当前目录，不再静默新建空表。
  - 锁表内容类型不对时退出码 2，锁表原样保留，提示手工改正或 `init --force`。类型不对的例子：`locks` 是数组、记录是字符串、`writes` 是字符串。记录里的路径不能用时，指名那条记录，`unlock` 仍能释放它。
  - 预留转活跃时，写界和收敛文件取预留与卡片的并集：卡片只能加、不能减，输出 `scope_diff`。
  - 计划顶层的 `hq_exclusive_files`、`convergent_files` 随预留存进锁表，转成活跃锁后继续生效，直到释放；它们是在锁表清单上追加。`render-prompt` 的禁止修改清单由“计划顶替锁表”改为取并集。
  - 交接文件 `.hq/handoff-hq.md` 加进默认独占清单。`init --handoff-file` 可以换路径；不管独占清单怎么改，交接文件一直算独占；老表也会补上。
- **原因/假设**：三方交叉评审（CX-14、AG-19、B-03、B-08、B-12、B-15、Codex 终审）复现了以下问题：
  - 5 个进程同时 `lock` 跑 20 轮，19 轮丢锁、共丢 40 个；
  - 两个重叠的写界同时上锁成功，40 轮里 40 轮；
  - `unlock` 和 `lock` 同时跑，40 轮里 38 轮锁表错乱；
  - 预留在等计划输入时，被别的 `lock` 覆盖；
  - 锁表路径写错，`lock` 静默新建空表；
  - `locks` 类型不对时被当成空表覆盖；
  - 卡片只给 `--writes` 时，预留的收敛文件丢掉；手抄丢了 `**` 时，预留范围缩小，别的会话可以进来；
  - 计划只写 `ADDED` 一项独占文件，就把锁表里的 `SECRET` 从禁止修改清单里挤掉；
  - `.hq/handoff-hq.md` 能被外部会话锁上。

  假设：事务互斥、只有 `init` 建表、坏表拒绝、预留只增不减之后，锁表不再丢锁或缩小保护范围，路径写错能当场发现。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试（11 个用例，改动前全部失败）。评审的并发复现脚本 r03 在新代码上：丢锁 0、重叠同时成功 0、锁表错乱 0。全量测试通过。之后的复盘里没有“锁表丢锁”“锁表被清空”的记录。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有锁表事务的字段，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 联邦写锁：输入错误统一退出码 2，找不到锁时说明是哪种情况
- **改动**（`skills/hq/scripts/federated-locks.py` 的 `finite_number`、`normalize_batch`、`normalize_meta`、`load_plan`、`_executor_lines`、`cmd_render_cards`、`cmd_render_prompt`、新增的 `whereabouts`/`lock_not_found`/`run`、模块说明里的退出码；`skills/hq/references/federated-sessions.md` 第 5 节退出码说明和计划 JSON 字段；`tests/test_federated_locks_table.py` 的 5 个用例；`tests/test_federated_locks.py` 改 1 条断言）：
  - `est_min`、`--ttl-h`、`--minutes` 是 NaN、无穷大，或大到日期溢出时，退出码 2。
  - 计划里 `writes`、`convergent`、`tasks` 写成字符串、对象时，退出码 2 并给出正确写法；原来 `"writes": "Makefile"` 会被逐字符拆开。
  - `render-prompt --id` 不在计划里时，退出码由 1 改为 2，并列出计划里有哪些 ID。
  - 脚本内部意外出错时，打印堆栈并退出码 2，不再和“有冲突”一样是 1。
  - `audit`、`unlock` 找不到锁时输出 `state` 和 `hint`，退出码仍是 1：
    - `pending`：还只是预留，先 `lock --id` 转成活跃锁；
    - `expired`：预留已过期，按卡片写界重新 `lock`；
    - `released`：说明何时、因为什么释放的；
    - `unknown`：核对 ID 和锁表路径。
  - `lock` 不带写界又没有可继承的预留时，按“已过期、已释放、未知”分别提示；同一张开工报备贴了两次时，报 `duplicate_id`。
  - 改过的旧断言：`tests/test_federated_locks.py` 里 `render-prompt --id S7` 的预期退出码由 1 改为 2。
- **原因/假设**：三方交叉评审（AG-19、B-13、B-24）复现了以下问题：
  - NaN 和类型不对的输入抛出 Python 堆栈，退出码 1，和“有冲突”分不开；
  - `render-prompt --id` 写错，退出码也是 1；
  - 找不到锁时只有 `lock_not_found`，HQ 不知道该先转预留、重新上锁，还是已经释放过了。

  假设：退出码分清“冲突”和“输入错误”，报错写明下一步之后，HQ 按退出码和提示就能处理，不用读堆栈猜原因。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试（5 个用例，改动前全部失败）；新增的命令行用例每次调用都检查 stderr 里没有 `Traceback`；全量测试通过。
- **验收判定**：不适用：由固定回归测试把关。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 分片巡检（`scale.py straggler` / `progress`）：已交报告的不再抢空槽，超时无进度单独报告，样本太少不判断，W 日志里的进度行读得出来
- **改动**（`skills/hq/scripts/scale.py` 的 `straggler_check`、`replan`、新增 `straggler_batch`、`parse_progress`；`skills/hq/references/scale-out.md` 4a、4b、4c；新增 `tests/test_scale_b2_b4_b5.py` 的 B2 部分和夹具 `tests/fixtures/scale-progress-codex.jsonl`、`tests/fixtures/scale-progress-claude.jsonl`，`tests/test_scale.py` 改 1 个用例）：
  - 先剔除已交报告的片：输入的 `delivered` 或 `received`（照抄 `scale.py delivered` 的输出）为真时不分析、不占空槽（`delivered` / `report_received`），`replan` 也不把它算作运行中。
  - 超过预估 2 倍仍没有进度（`done` 为 0，或没有可用的进度数据）报 `stalled_zero_progress`（`action=report`），不给再拆区间；先看事件流，没有动静按“卡住”处理。
  - 完成不到 10% 的单元且没超过预估 2 倍时不判断（`sample_too_small`，带 `min_done`）：这时的速率主要反映启动开销估得准不准。
  - 几片同时要再拆时，空槽按各自的 `saves_min` 从大到小分，与输入顺序无关（顶层 `slot_order`）；`replan` 不需要新会话时不再把各片的再拆压成“仅供参考”。
  - 再拆输出带 `dispatch_after: original_confirms_keep_until`：原片确认只做到 `keep_until` 后才派新会话。输入新增 `channel` / `can_message`：W、F、D、A 等收不到消息的片不拆（`straggler_no_message_channel`），等它交付后按实际进度拆剩余单元，同类任务下一批改用更小的静态分片；`replan` 用 `cannot_message` 列出这类运行中片。不给 `channel` 时按能收消息处理（旧行为）。
  - `progress` 能读 JSONL 事件日志（W 的 `.hq/workers/<id>/out.jsonl`）：在每个事件的各段文字里按原来的行规则找进度行；带 `type` 的事件不当进度文件。普通日志和进度文件的行为不变。
  - 测试：新增 25 个用例（改动前 19 个失败，6 个是守护不该变的行为），`tests/test_scale.py` 的 `test_bad_shard_values` 改为：未超 2 倍时坏数据仍是 `no_progress_data`，超过 2 倍时是 `stalled_zero_progress`（原断言一律 `none`）。
- **原因/假设**：三方交叉评审（2026-12-15，AG-14、CX-18、B-10、B-19、B-20，Antigravity 终审补充）复现：`delivered: true` 的片仍得 `resplit` 并拿走全部 2 个空槽，真正掉队的片得 `straggler_no_free_slot`；估 40 分钟、跑了 300 分钟、0/100 或没有进度行的片返回 `none`；启动开销比计划多 4 分钟的正常片在完成 1%、5% 时被预计成 468、118 分钟并建议再拆；空槽按输入顺序分，轻度掉队片能抢走重度掉队片的槽；W 日志里事件内嵌的 `HQ-PROGRESS` 读成 `null`；再拆假定能通知原片缩小范围，而 W 没有回信通道。假设：剔除已交报告的片、单列零进度、加样本门槛并按收益分槽之后，巡检建议的再拆都落在真正掉队且能被缩界的片上，不会出现两边写同一段单元。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试，全量测试通过；之后的分片批次复盘里，“已交付分片被再拆”“零进度分片超时未被发现”“完成 10% 以前的再拆建议”“W 分片被再拆后重复写同一段”的记录为 0。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有每次巡检的 `straggler` 输出，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 批量合入分组（`scale.py merge-group`）：不支持的路径写法直接拒绝，`..` 折叠，归属双向判断，不认识的前置不算已满足
- **改动**（`skills/hq/scripts/scale.py` 新增 `merge_path`、`merge_owners`、`_owned_inside`，`merge_group` 新增 `merged` 参数，`cmd_merge_group`；`skills/hq/references/scale-out.md` 第 3 节、第 6 节第 1 步；新增 `tests/test_scale_b2_b4_b5.py` 的 B4 部分）：
  - 归属表和各片 `files` 的路径先规范化（`\`→`/`、去 `./` 和重复 `/`、折叠 `.` 和 `..`，保留结尾 `/`）；通配（含 `*`、`?`）、绝对路径、仓库根本身、跳出仓库的路径以退出码 2 拒绝，并给出替代写法（`shared/**` → `shared/`）；`[ ]` 按字面。两个归属键规范化后相同而归属不同时也拒绝。
  - 归属双向判断：片里报的目录下面有别人的归属路径时推迟（新原因 `covers_owned_file`，带 `inside`），要求换成实际改动的文件清单再分组；路径在别人归属之下仍是 `touches_owned_file`。
  - 新输入 `merged`（之前已合入的片 id）。`depends_on` 里既不在 `delivered`、`pending`，也不在 `merged` 的 id 推迟这片（`unknown_dependency:<id>`）；`files` 缺失或不是列表的推迟（`files_unknown`），`[]` 照常。
  - 测试：新增 15 个用例（改动前 12 个失败，3 个守护）。
- **原因/假设**：三方交叉评审（AG-D03、CX-D7、B-21，Codex 终审补充）复现：`owners` 写成 `shared/**` 被静默忽略，改了共享文件的片照常进组；`src/a/../shared/btn.tsx` 和 `src/shared/btn.tsx` 不算重叠，两片同组且都绕过 `src/shared/` 的归属；S1 拥有 `src/money/rate.js`，S2 报父目录 `src/money` 就进组；依赖一个既没交付也不在等待列表里的 id 被当作已满足，`files: {}` 也能进组。假设：路径只按文件和目录、规范化后比较，未知前置单独列出之后，分组不会再把越过归属或缺前置的片合进集成分支。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试，全量测试通过；之后的分片批次复盘里，“合入组里有改了别人归属文件的片”“前置未合入就合入了后继片”的记录为 0。
- **验收判定**：不适用：由固定回归测试把关；`merge` 记录里没有分组被推迟原因的字段，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 片数与测试范围（`scale.py shards` / `test-scope`）：重算确能提速才建议提高并发上限；依赖清单和锁文件成对升级全量
- **改动**（`skills/hq/scripts/scale.py` 的 `shard_plan`、新增 `_n_shards`、`DEPENDENCY_FILES` 与由它生成的 `DEFAULT_FOUNDATION`；`skills/hq/references/scale-out.md` 第 1 节第 2 步、第 5 节；新增 `tests/test_scale_b2_b4_b5.py` 的 B5 部分，`tests/test_scale.py` 改 1 个用例）：
  - `needed_limit` 改为“含固定开销规则、拿到最多片数所需的上限”；大于当前上限时按它重算一遍，整批确实更快才保留并给出 `eta_at_needed_limit`，`why` 写两种上限下的整批时长；不更快时 `needed_limit` 等于当前上限，`why` 写“单元数或固定开销把片数限制在 N，提高并发上限没有用”。
  - 依赖清单和锁文件按生态成对内置（npm、pnpm、yarn、bun、Poetry、uv、PDM、Pipenv、pip、Go、Cargo、Bundler、Composer、Gradle、Maven、SwiftPM、Dart pub），任意目录下改了任一边都升级为全量；原有各项保留。
  - 测试：新增 8 个用例（改动前 7 个失败，1 个守护），其中一个是固定种子的 3000 组随机对拍（建议提额时按建议值重算必更快；不建议时多给槽位时长不变）；`tests/test_scale.py` 的 `test_formula_matches_spec` 改为新的 `needed_limit` 公式（原断言 `R + min(units, by_target)` 忽略固定开销规则）。
- **原因/假设**：三方交叉评审（CX-31、CX-18、子代理 B 的 s02）复现：`test-scope --changed Cargo.lock apps/foo/poetry.lock apps/foo/uv.lock` 判成只跑关联测试；100 单元 × 1 分钟、启动 30 分钟时上限 2 建议提到 3，提到 3 后仍是 1 片 130 分钟、改口说“提高并发上限没有用”，另有 5 组同类输入。假设：只在重算确有收益时才请用户提高上限，锁文件改动一定触发全量，用户不会被无效的调额请求打扰，依赖升级不会只跑关联测试就合入。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试，全量测试通过；之后复盘里“按建议提高并发上限后整批时长没有变化”“改了锁文件只跑了关联测试、合入后全量失败”的记录为 0。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有派发前 `shards` 建议和 `test-scope` 结论的字段，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 指标：一次通过率保留，新增“首轮无返工率”；降档提示只看同时有用时、尝试次数、审核和验证结果的任务
- **改动**（`skills/hq/scripts/metrics.py`：新增 `attempts_of`、`first_round_clean`、`downgrade_eligible`，修改 `fp_stats`、`group`、`signals` 的降档规则、`N_FIELD`，以及 `render_md` 3a–3d、3f、3h 的列；`skills/hq/references/metrics-schema.md`“汇总口径”的一次通过率分母、首轮无返工率、“可能降档”三段；新增 `tests/test_metrics_first_round.py`；`tests/test_metrics_quality.py`、`tests/test_metrics_review_coverage.py`、`tests/test_metrics_v033.py` 的降档夹具补 `verify_pass`）：
  - 一次通过率（`attempts`=1 且审核通过）的口径不变。新增首轮无返工率 `first_round_clean_rate`：一次通过、且没有返工（冷审不到 2 轮；没写 `review_rounds` 的按审核结论）的比例，分母与一次通过率相同。3a–3d 表在“已验证未审核”后、3f 和 3h 在一次通过率后加这一列，`--check-changelog` 可以读取。
  - 降档提示的样本改为 risk=low、且同时有归一化用时比、可用的 `attempts`、`review_outcome` 和 `verify_pass` 的任务（交集，`low_eligible_n`）。缺任一项的任务不进样本，也不挡提示。触发条件：交集 ≥ 5，全部一次通过、全部首轮无返工、`verify_pass` 全为 true，且交集的归一化中位数 < 0.7。信号的 n 和置信度按交集计算；交集里 `review_rounds` 覆盖率 < 50% 时标“数据不足”。旧的 `low_*` 字段照旧给出。
- **原因/假设**：三方交叉评审（2026-12-15，AG-08、主人裁决 4）复现：5 个任务各冷审 4 轮、严重度一直不降，仍算 100% 一次通过并触发降档提示；Codex 复现中，用时只在 20 个任务上、审核和验证只在另 20 个任务上，交集为 0，却给出 strong 降档。假设：降档提示同时看首轮无返工和验证结果、样本按交集算之后，不会再对多轮返工的任务或拼凑出来的样本建议降档；旧口径保留，跨版本对比不断档。
- **验收指标**：上述反例入库为回归测试（`tests/test_metrics_first_round.py` 共 13 例，改动前 12 例失败），全量测试通过；之后的复盘里，降档提示的样本里没有冷审 ≥ 2 轮或验证没通过的任务（需复盘时人工对照 `review_divergence` 和原始记录核对）。
- **验收判定**：不适用：由固定回归测试把关；“降档提示的样本里有没有多轮返工任务”在报告里没有单独字段，需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 记录检查：字段类型和范围、自相矛盾的记录、指向不存在任务的引用
- **改动**（`skills/hq/scripts/metrics.py`：新增 `TASK_FIELD_TYPES`、`RUN_FIELD_TYPES`、`MERGE_FIELD_TYPES`、`_type_problems`、`task_warnings`、`check_merge`、`reference_findings`、`stray_records`，扩充 `check_task`、`check_run_record`、`check_run`，`NESTED_KEYS` 的 issues 加入 `severity_by_stage`；`skills/hq/references/metrics-schema.md`“记录检查”新增 5 条、提醒项一段；新增 `tests/test_metrics_check_types.py`）：
  - 类型和范围：布尔字段只认 true/false（不认字符串 `"true"` 和数字 1）；计数只认 ≥ 0 的整数；`attempts` 只认 ≥ 1 的整数（不认 `true`）；`tier_score` 只认 0–10；分钟数和成本只认 ≥ 0 的数字；文本字段只认字符串；时间必须是 ISO 8601、不晚于现在 1 天，且 `ended_at` 不早于 `started_at`；`issues` 的三个计数和 `independent_review.findings`/`major` 要求 ≥ 0，`major` 不大于 `findings`。null 和缺失照旧允许。
  - 记录本身：没有 `task_id` 的 task 行；本 run 的行里 `type` 拼错或没写（这些行读取时会被忽略），逐行列出文件和行号。
  - 自相矛盾：`verify_pass` 为 true 或 `"partial"` 却没有 `verify_evidence`；审核通过而 `verify_pass` 为 false；high 级任务没有做独立审核；`independent_review.ran` 为 false。
  - 引用：`found_issues[].origin_task_id` 不在本 run 或指向审核任务自己，`resplit_from`、`capability_gaps[].task_id`、merge 的 `shards` 悬空，都报为问题；缺 `origin_task_id` 只提醒。
  - 只提醒、不影响退出码的：risk=high 而不是 high 级、又没有独立审核；T3/T4 没有 `independent_review`；`tier_score` 不等于五维之和；`actual_min` 大于 `wall_min`。
- **原因/假设**：三方交叉评审（CX-22、AG-08、A-05）复现：布尔写成字符串、负数计数、`attempts: true`、`tier_score: 999`、没有证据的通过、high 级没审、type 拼成 `"Task"`、指向不存在任务的问题归因，`--check-run` 全部放过。真实记录 20261127-1520-trim 的审核任务把 major 归给了没有 task 行的 p3，检查也没报。假设：每批写完就跑的检查拦下这些写法之后，报告里不会再有被悄悄当成“否”、0 或直接丢掉的记录。
- **验收指标**：上述反例入库为回归测试（`tests/test_metrics_check_types.py` 共 23 例，改动前 21 例失败），全量测试通过；之后的复盘里，`--check-run` 通过的批次没有出现报告层面才发现的类型错误或悬空引用（需复盘时人工核对）。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有“检查拦下了什么”的字段，`metrics.py` 的报告取不到。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 漏网 major 按发现环节算；归不到来源任务的 major 单列并出信号
- **改动**（`skills/hq/scripts/metrics.py`：新增 `stage_severity`、`escaped_major`、`attribute_detail`、`unattributed_signals`，修改 `attribute_runs`、`quality`、`by_verify_level`、`extra_signals`、`eval_expr`，以及 `render_md` 的 3g 和质量表；`attribute()` 返回值不变；`skills/hq/references/metrics-schema.md` 的 task 字段表 `issues` 一行、“审核归因”、3g“漏网 major 按发现环节算”、验收判定“漏网 major 分不清”；新增 `tests/test_metrics_stage_severity.py`）：
  - 新增可选字段 `issues.severity_by_stage`（`{review, integration, user}`，取值 none/minor/major），记每个环节发现的问题里最严重的一个。
  - 漏网 major（`escaped_major`）只算在合并或用户环节发现的 major：
    - 审核任务归因过来的 major 算漏网。
    - 写了 `severity_by_stage` 的按它判断。
    - 都没有时：只有审核发现问题的不算漏网，只有之后发现问题的算漏网；审核和之后都发现了问题、或 major 没有任何环节计数的，算“漏网 major 未知”（`escaped_major_unknown`）。“未知”不计入漏网，单出一条提示，并挡住验收判定的“达到”。
  - 归不到来源任务的 major 单列为 `unattributed_major`：质量表的“未归因数”写成“1（major 1）”；每个这样的 run 出一条 strong 信号，列出“审核任务→来源编号”；读 `escaped_major`、`major_issues` 的验收判定不再判“达到”。
  - `--check-run` 校验 `severity_by_stage` 的键和取值，以及它与 `severity_max`、各环节计数是否一致。
- **原因/假设**：三方交叉评审（CX-D8、A-10）复现：同一任务“审核拦住 major、用户又报了一个 minor”被算成漏到用户的 major（同样两个问题分在两个任务上则算 0）；trim 那一批归给 p3 的 major 因为 p3 没有 task 行，在所有 major 统计里消失。假设：按发现环节记严重度、分不出时标“未知”而不是猜，验收判定就不会因为审核做得好而判“未达到”，也不会因为漏记来源任务而判“达到”。
- **验收指标**：上述反例入库为回归测试（`tests/test_metrics_stage_severity.py` 共 13 例，改动前 12 例失败），全量测试通过；之后两次复盘里，`escaped_major_unknown` 合计不超过 major 任务的 20%（新记录按环节记严重度）。
- **验收判定**：`quality.overall.escaped_major_unknown <= 0 n>=10 since=0.24.7`
- **状态**：已验证（2026-12-24 复盘：`--check-changelog` 整项结论“达到”，escaped_major_unknown = 0，n=144）
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 指标口径修正：尝试次数未知、--last 和版本筛选、升降档分方向、返工率和质量护栏、路径拼错、估时偏保守、人工条件
- **改动**（`skills/hq/scripts/metrics.py`：`attempts_of`、`fp_stats`；`run_time`、`last_runs`、`unversioned`、`unplaced_runs` 和 `main()` 的 `--last`、版本筛选；`tier_moves`、`adjust`、`group`、`by_flag`、`esc`；`rework_base`、`rework_stats`、`quality`、`by_version`、`by_verify_level`、`rework_k`、`fisher_greater`、`quality_guard`；`_template_runs`、`report_template`、`path_problem`、`eval_expr`；`PESSIMISTIC_RATIO` 和 `signals`；`parse_changelog`、`manual_conditions`、`check_changelog`、`render_check`；`render_md` 的总览、质量表、6b。`skills/hq/references/metrics-schema.md` 的 task 字段表 `attempts`、`tier_changes` 两行，“汇总口径”的分母、返工率、升档率、估时偏保守、`--last` 和版本筛选，“CHANGELOG 验收判定”的样本 n、路径写错、人工条件、版本未知批次、质量护栏。新增 `tests/test_metrics_caliber.py`；`tests/test_metrics.py` 的 4 个用例按新口径改写）：
  - 尝试次数未知：有审核结论但 `attempts` 缺失，或不是 ≥ 1 的整数（`true`、`"1"`）的任务，单列为“尝试次数未知”，不算一次通过，也不算未通过。一次通过率、95% 区间、“< 60%”信号、规则 9/11 信号的分母都改用 `first_pass_n`。
  - `--last N`：按 run 的时间排序，取值顺序是 started_at、ended_at、run_id 开头的日期。三者都没有的 run 全部保留，并列在总览（`overview.runs_untimed`）。版本筛选排除的版本未知 run 也在总览列出（`overview.runs_excluded_unversioned`）。验收判定里，版本未知、时间上可能属于这一段的批次挡住“达到”，结果里给出 `unplaced_runs`。
  - 升档率只算升到更高档；降档另算 `downgrade_rate`。6b 加“降档任务数”“方向不明”两列；3i 和“升档率偏高”信号同样只算向上。
  - 返工率以已审任务（有审核结论或冷审轮数）为分母，同时报审核覆盖率 `review_coverage`。质量护栏的分母相同；触发后做单侧 Fisher 精确检验：p < 0.1 判“未达到”；否则写进 `quality_watch`，整条判“样本不足”、不判“达到”。
  - 验收判定的路径对照一份每一节都填满的模板报告：字段拼错、选择器键不存在、读到的不是数值都判“无法解析”并写明原因；选不到行时 note 写明是哪个选择器。
  - 新增“估时偏保守”信号（actual/est 中位数 < 0.5）。
  - CHANGELOG 条目“验收指标”里写明要人工核对的条件收进 `manual_conditions`：机器判定“达到”而有人工条件时，整项结论是“待人工核对”。md 表改为“条目 | 版本 | 机器判定 | 待人工核对 | 整项结论 | 依据”，表后逐条列出待核对的条件。
- **原因/假设**：三方交叉评审（A-06、A-07、A-08、A-03、A-19、A-21、AG-08、CX-D9）复现：
  - schema 自带的审核任务示例没写 `attempts`，被算成“一次未通过”。
  - `--last 2` 和版本筛选把没写 run 行的最新一批（全部返工）丢掉，返工率显示 0%。
  - T3→T2 被算成升档。
  - 审核覆盖率从 20% 升到 100% 被读成返工率上升；5 对 5 的样本上一次返工就判“未达到”。
  - 路径拼错只显示“样本不足”。
  - 估时只有“偏乐观”一个方向的信号。
  - 机器子指标通过，就把条目里写明的人工条件一起盖掉。

  假设：这些口径修正之后，复盘的“达到/未达到”只由真实的质量变化决定，不再随审核覆盖率、记录缺漏或表达式笔误摇摆。
- **验收指标**：上述反例入库为回归测试（`tests/test_metrics_caliber.py` 共 27 例，改动前 24 例失败），全量测试通过；之后的复盘里，“无法解析”的判定都能在 `error` 里看到原因；判“未达到”的条目不再出现“0/5 → 1/5”这类单个返工造成的结论（需复盘时人工核对）。
- **验收判定**：不适用：由固定回归测试把关；口径修正本身没有运行记录可判。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 用量：含缓存读取的 token 总量单独成字段 `tokens_incl_cache_read`
- **改动**（`skills/hq/scripts/metrics.py`：新增 `NOTE_TOKENS_RE`、`tokens_incl_cache_read`、`usage_incl_cache_read`，修改 `VALID`、`group`、`cost_by_kind`、`build`（顶层 `usage_incl_cache_read`）、`N_FIELD`、`TASK_FIELD_TYPES`，以及 `render_md` 第 5 节；`skills/hq/references/metrics-schema.md` 的 task 字段表新增一行、“用量口径”的 A 通道一条和新增的“单独统计”一条、1b 字段列表；新增 `tests/test_metrics_cache_tokens.py`）：
  - 新增可选 task 字段 `tokens_incl_cache_read`：含缓存读取的 token 总量。A 通道只拿得到 `subagent_tokens` 总数时写这里，`tokens` 照样写 null。
  - 旧记录写在 notes 里的 `subagent_tokens=N`（多次尝试写成 `N+N`）在读取时识别，作为后备；字段有值时以字段为准。
  - 这个字段单独统计：1b 覆盖率；分组的 `avg_tokens_incl_cache_read`、`tokens_incl_cache_read_n`；第 5 节在有值时多两列，表下一行写合计和其中来自 notes 的条数。不和 `tokens` 相加，`tokens` 的口径不变，也不进脱敏导出。
  - `--check-run` 要求这个字段是 ≥ 0 的整数。
- **原因/假设**：三方交叉评审（A-13、AG-08）复现：A 通道拿不到不含缓存的用量，`tokens` 全写 null，仓库真实记录 14 个任务的成本覆盖率是 0%，约 285 万 token 只在 notes 里。改动后同一份数据显示 9/14 个任务有值，合计 2,847,250。假设：A 通道的用量有了结构化字段之后，复盘能在同一口径内比较各类任务的开销，又不会和 `tokens` 混在一起。
- **验收指标**：上述反例入库为回归测试（`tests/test_metrics_cache_tokens.py` 共 6 例，改动前全部失败），全量测试通过；之后的运行记录里，A 通道任务 `tokens_incl_cache_read` 的覆盖率 ≥ 80%。
- **验收判定**：`coverage.fields.tokens_incl_cache_read.rate >= 0.5 n>=10 since=0.24.7`
- **状态**：已撤回（2026-12-24 复盘：效果未达到，代码保留；tokens_incl_cache_read 覆盖 17%，目标 50%，n=144。只撤回效果声明，代码和字段保留）
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 资源检测（`resources.sh`）：Linux 从自己的 cgroup 路径逐级取限额，有限额读不到用量记 UNKNOWN；固定 C 区域设置；0 个槽位写明受限项
- **改动**（`skills/hq/scripts/resources.sh` 的 Linux 分支和开头、末尾输出；`tests/test_resources.sh` 第 9、10 节）：
  - Linux 的 CPU 配额和内存上限不再只读 cgroup 挂载点根：按 `/proc/self/cgroup` 给出的自己那条路径（v2 取 `0::` 行，v1 按 `memory`、`cpu` 控制器各自的路径）从自己这一级逐级往上读到根，取最紧的一级；内存可用量取各级“上限 − 用量”的最小值。路径里含 `..` 或 `.` 时只读根。新增测试钩子 `HQ_PROC_SELF_CGROUP`（代替 `/proc/self/cgroup`）。
  - 某一级有生效的内存上限（比宿主机总量小）却读不到用量（`memory.current` / `memory.usage_in_bytes` 缺失或不是数字）时，可用内存记为读不到：输出 `mem_avail_mb: null`、列进 `unreadable`，等级 UNKNOWN、最多 1 个槽位；已读到的读数显示 RED 时仍为 RED。原来按“整个额度都可用”算。
  - 开头固定 `export LC_ALL=C`：小数点为逗号的区域设置下，macOS 的负载读数和 awk 输出不再带逗号。
  - `new_local_slots` 为 0 时，`reason` 追加“0个槽位，受限于:<项>;”（与 `limited_by` 相同）；有槽位时 `reason` 不变。
  - 测试：第 9 节 8 项、第 10 节 6 项；其中 12 项在改动前失败，2 项是守护（`..` 路径不跟出根目录、有槽位时 reason 仍为空）。区域设置不存在的机器上逗号小数用例记为跳过。
- **原因/假设**：三方交叉评审（2026-12-15，CX-19、C-15、C-16、C-17）复现：模拟 cgroup v2 限额 8192MiB、缺 `memory.current` 时报 GREEN、4 个槽位；本机 docker 起 `--cpus 2 --memory 4g --cgroupns host` 的容器，脚本读成宿主机的 14 核、7933MB、4 个槽位（改后 2 核、4096MB，有无 cgroup 命名空间结果一致）；`de_DE.UTF-8` 下输出 `"load1":2,90` 不是合法 JSON，真实读数时负载读不到；GREEN 但 0 槽位时 `reason` 为空。假设：信息不全时不再放开派发，容器里不再按宿主机的核数和内存开重任务，非英语区域设置的 macOS 能正常判资源。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试，全量测试通过；之后的复盘里不再出现“容器或云端会话按宿主机读数派发导致 OOM 或严重争用”的记录。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有资源读数字段，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 清单检查：验收写“功能正常”报错
- **改动**（`skills/hq/scripts/backlog-check.py`；`skills/hq/references/backlog-schema.md` 的 tasks 字段表和“检查”一节；`tests/test_backlog_check.py`）：还没完成、没取消的任务，`acceptance` 里整条只是“功能正常”“没问题”“符合预期”“测试通过”“正常工作”“works”“OK”这类无法检验的话时报错，指出第几条；含这些字眼的具体条件不报；已完成、已取消的任务不追溯。测试夹具 `task()` 的默认验收从 `["works"]` 改成具体条件（原值正是要拦的写法）。
- **原因/假设**：三方交叉评审（2026-12-15，D-03）复现：验收只写“功能正常”的任务 0 错 0 警告，执行和评审都没有可以对照的完成条件。假设：笼统验收在起草阶段就被拦下，执行任务的验证依据会更具体。
- **验收指标**：反例入库为回归测试（`tests/test_backlog_check.py` 新增 1 个用例，改动前失败），全量测试通过；之后的复盘里不再出现“任务验收只写功能正常”的记录。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有清单检查拦截内容的字段，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 文档检查：代码块注释、“依赖：无”、标签和不等式不再误报
- **改动**（`skills/hq/scripts/doc-check.py` 的 `headings`、新增 `fence_ranges`、`strip_code`、`find_placeholders`，`check_arch` 的模块字段；`tests/test_doc_check_gaps.py`）：
  - 找标题时跳过代码围栏（``` 和 ~~~），代码块里的 `# 注释` 不再截断章节或需求块。
  - 占位符只认尖括号里有中文、前面不是字母数字、开头不是空白数字的写法，排除带属性的 HTML 标签；代码块和行内代码不查。`<input>`、`List<Item>`、`Promise<Order>`、`< 1.5s，成功率 > 99.9%` 不再报；长度上限从 20 放宽到 40，模板里最长的占位符也能认出。
  - 模块“依赖：无”算写了（只对“依赖”放行）。
- **原因/假设**：三方交叉评审（2026-12-15，AG-12、AG-D02）复现：合格的架构文档因为 bash 代码块里的 `# Start local gateway` 被判“系统上下文缺少 Mermaid 图”，基础模块写“依赖：无”被判缺依赖，需求里写 `<input>`、不等式被当成占位符，合格文档被反复打回。
- **验收指标**：反例入库为回归测试（`tests/test_doc_check_gaps.py` 的 7 个用例，其中 6 个改动前失败、1 个是守卫），全量测试通过；之后的复盘里不再出现“文档检查误报导致返工”的记录。
- **验收判定**：不适用：由固定回归测试把关；误报返工只能复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 文档检查：离线调研标“未核实”、搜索结果页不算来源、“不适用”要写原因、占位符全文检查、模块依赖查环
- **改动**（`skills/hq/scripts/doc-check.py` 的 `check_research`、`check_prd`、`check_arch`、`check_adrs`，新增 `search_page`、`norm_url`、`reason_ok`、`ui_not_applicable`、`placeholder_errors`、`module_cycles`；`skills/hq/scripts/prototype-check.py` 的 `prd_ui_requirements` 和 `na` 检查；`skills/hq-research/SKILL.md` 第 2 节、`skills/hq-arch/SKILL.md` 第 3 节、`skills/hq-arch/template-architecture.md` 的“依赖”字段；`tests/test_doc_check_gaps.py`、`tests/test_prototype_gaps.py`）：
  - 离线调研固定给一条“未核实”警告，`summary.unverified` 为真；SKILL 写明这条警告不用改掉，下游按未核实对待。
  - 搜索引擎结果页不算来源（报错）；深挖、简析的最少来源数按不同的原文链接计，同一链接挂多个编号给警告。
  - 需求文档的“界面状态：不适用”、单个状态的“不适用”、上线必需项的“不做/不适用”都要带原因，“无”“-”“略”不算；原型检查里不带原因的“不适用”不再豁免 P0 页面，`na` 的原因写“无”报错。
  - 模板占位符（含只有“…”的一行）在需求文档、调研报告、架构、详细设计、ADR 全文检查，按章节报。
  - 模块依赖成环报错（含自依赖），`summary.cycles`；代码里早就有的环在依赖里写“M-xx（存量：原因）”，环上每条边都标了才降为警告，新加的边闭合成环照样报错。
- **原因/假设**：三方交叉评审（2026-12-15，CX-12、D-10、D-11、D-12）复现：离线报告没有任何来源 0 错 0 警告、阶段状态判“已完成”；7 个来源全是同一个 google 搜索页 0 错；三个 P0 功能写“界面状态：不适用”，原型一页都不用对应；`na` 原因全写“无”0 错；模板只改 9 处的空心需求文档 0 错；模块依赖成环不报。
- **验收指标**：反例入库为回归测试（`tests/test_doc_check_gaps.py` 12 个、`tests/test_prototype_gaps.py` 2 个，改动前全部失败），全量测试通过；之后的复盘里不再出现“空心文档、搜索页来源、无原因豁免通过检查”的记录。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有检查拦截内容的字段，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 阶段状态：没有正文不算完成、按内容指纹判过期、评审报告要存在、输出错误原文并可卡退出码
- **改动**（`skills/hq/scripts/stage-status.py`；`skills/hq/references/stages/common.md` 第 2、9、10 节；`skills/hq-blueprint/SKILL.md` 状态表和第 3 节阶段关卡；`tests/test_stage_status.py`、`tests/test_stage_status_gaps.py`）：
  - 设计规范、页面说明、版本计划也做检查：没有正文、留着模板占位符、有空的二级章节（“假设与待确认”等除外）都算“需要修改”。
  - `--discover` 判格式只看主文档，ADR、契约、原型页面不影响。
  - 新增 `--record-inputs <阶段>`：阶段定稿后记下上游阶段的内容指纹（存进 `hq-artifacts.json`）；记过的阶段，上游内容一改就“上游已更新”，不管版本号、不管上游是不是外来格式。没记过时按版本号比，版本不同（变大或回退）算过期；based_on 写的是提交号、自由文本、空的或没写上游，无法比较，也算过期。`prd-hq` 作为需求文档的别名能被认出。
  - `--record-audit` 要求评审记录已存在且非空、问题数非负；评审记录事后被删，阶段回到“待接管评审”。
  - 指纹不含对应表本身；导入计划的来源指纹不含本阶段生成的 `backlog.json`，回写任务状态不再误报过期。
  - JSON 每个产物加 `error_list`、`warning_list`，md 输出列出错误和警告原文；新参数 `--require-ok <阶段,…|all>`：指定阶段不是“已完成”时退出码 1（不加时行为不变）。`/hq-blueprint` 的阶段关卡改用 `--record-inputs` + `--require-ok`。
  - 测试夹具：设计文档夹具补上正文（原夹具只有 `# x`，正是要拦的写法）；外来格式的生命周期用例先写出评审记录再记评审结果。
- **原因/假设**：三方交叉评审（2026-12-15，AG-13、CX-08、CX-D4、D-01、D-09、D-24）复现：三份 0 字节文件、原样模板都判“已完成”；带 ADR 的 hq 格式架构被判成外来格式；based_on 写提交号、留空、自由文本时上游怎么改都不过期，上游改正文不加版本号也不过期；不存在的评审报告被接受；导入计划回写状态后误报过期；输出只有错误条数，退出码恒为 0，关卡没法机械判断。
- **验收指标**：反例入库为回归测试（`tests/test_stage_status_gaps.py` 13 个，改动前 12 个失败），全量测试通过；之后的蓝图运行里，阶段关卡用 `--require-ok` 判定，不再出现“空产物或过期产物过了关卡”的记录。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有关卡判定的字段，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 原型：P0 流程要有操作和终态断言、空状态区块拦下、退出登录不再被补回会话、CI 跑走查测试
- **改动**（`skills/hq/scripts/prototype-check.py`、`skills/hq/scripts/prototype-walk.mjs`、`.github/workflows/test.yml`；`skills/hq-design/SKILL.md` 完成标准第 3、4 条；`tests/test_prototype_gaps.py`）：
  - 静态检查：声明了的状态，`data-hq-state` 区块里没有文字也没有元素时报错；没有点击、输入、选择，或最后一个操作之后没有 expect/see 的流程算“冒烟流程”（`summary.smoke_flows`），带 `--prd` 时冒烟流程声称覆盖 P0 报错，也不计入 P0 的流程覆盖。
  - 走查：带账号的流程在打开第一页之前登录一次（`storageState`），不再每次导航都补回会话；状态区块显示了但是空的算失败；流程结果带 `kind`（smoke / interaction）。
  - CI：Python 测试前把 Playwright 装到仓库外的临时目录并装好 chromium，设 `HQ_REQUIRE_PLAYWRIGHT=1`；这时找不到 Playwright 的话测试失败，不再悄悄跳过。Python 侧仍只用标准库。
- **原因/假设**：三方交叉评审（2026-12-15，CX-11、CX-D5、D-06、D-22）复现：只 goto 某页的流程就算覆盖了 P0；带账号的流程点“退出”后再打开首页，会话被重新注入、停在首页（真实浏览器里第 6 步超时）；照模板拷出来、六个状态区块全空的页面静态检查和走查都通过；走查脚本的 6 个测试在 CI 上永远跳过。
- **验收指标**：反例入库为回归测试（`tests/test_prototype_gaps.py` 12 个，其中 10 个改动前失败），全量测试通过；CI 上 `tests/test_prototype.py` 不再出现 skipped；之后的复盘里不再出现“原型走查通过但流程实际走不通”的记录。
- **验收判定**：不适用：由固定回归测试和 CI 把关；第三项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### W 通道生命周期：wait 等完成、空转时长、clean 与同号重派、启动前检查、stop 停干净、判活核对启动时间、不设上游、可选验证命令
- **改动**（`skills/hq/scripts/cli-worker.sh`：文件头注释、`usage`、参数解析（`--timeout`、`--verify-cmd`、`--force`、可重复的 `--id`）、`hq_py` 新增 `proc_table`/`marked`/`reap`/`run_verify`/`clean_check` 和 `reap`/`verify`/`vskip`/`cleancheck` 模式、`proc_start`/`alive`/`legacy_alive`、`do_status`、`do_start`（含 `preflight_cli`、`preflight_argv`、`last_attempt`、`archive_attempt`、`start_rollback`）、`do_finish`、`run_verify_cmd`、`do_commit`、`reap_worker`、`do_stop`、新增 `ended`/`do_wait`/`do_clean`；`skills/hq/references/runtimes.md` W 节接口行和新增“生命周期”一条；`skills/hq/references/hosts/claude-code.md`、`codex.md`、`generic.md`、`antigravity.md` 的 W monitor/stop_worker/schedule_checkin 句子；`skills/hq/scripts/backends/README.md` 的 `be_argv` 一行和新增“生命周期”约定；新增 `tests/test_cli_worker_lifecycle.sh`）：
  - `wait [--id <id>[,<id>…]]… [--timeout <分钟>]`：阻塞到任一 worker 结束或超时，输出一行 JSON。`finished`（退出码 0，带结束 worker 的完整 status，`running` 列其余）、`timeout`（退出码 124，每个运行中的 worker 带 `idle_sec`，另附 `resources.sh` 读数和“核对进度与资源后照常巡检”的提示）、`none`（退出码 4）。不传 `--id` 时等所有没报告过、没清理过的 worker，每个只报告一次（`reported_at`）。只在脚本内阻塞，不做外部推送通知。
  - `status` 新增 `attempt`、`idle_sec`、`last_output_at`（运行中时按 out.jsonl、log、verify.log 的最后写入时间算）、`verify`、`stop`、`cleaned_at`。
  - `clean --id <id> [--force]`：停掉残留进程，删 worktree 和 `hq/<id>`，状态和日志保留。拒绝：还在运行（`--force` 也拒绝）；`commit_failed`/`commit_blocked`；worktree 里有状态里没登记过的改动；分支上有没被任何其他 ref 包含的提交。`--force` 照删并输出丢弃的路径和分支原提交号。核对 worktree 只用加固的 git。
  - 同一任务号可多次尝试：上一次的 worktree 和分支都没了（`clean` 或手工 `git worktree remove` + `git branch -d`）后再 `start`，旧状态文件移进 `attempts/<n>/`，本次是第 n+1 次；上一次还在运行，或 worktree、分支还在时拒绝并提示 `clean`。分支名仍是 `hq/<id>`。
  - 启动前检查：简报必须是非空普通文件；后端 `argv` 里真正要执行的程序（跳过 `env` 和变量赋值）必须装着；简报经命令行参数传入的后端（antigravity、kimi、cursor）不超过系统命令行长度上限（Linux 另查单个参数 128KB）。不满足以退出码 2 拒绝，什么都不建。启动后最多等 5 秒确认 runner 起来了，没起来就撤掉本次建的 worktree、分支和状态文件，以退出码 1 报错并带上原因。
  - `stop`：先 TERM，宽限期（默认 10 秒，`HQ_STOP_GRACE_SEC`）后 KILL；对象是已核实的 runner 的整个进程组和全部后代、带本次尝试标记（环境变量 `HQ_WORKER_RUN`）的进程，以及 runner 已结束时它进程组里在这次尝试期间启动的残留进程；不碰自己和自己的祖先。结果写 `stop.json`（status 的 `stop`）。
  - 判活：启动时记下 runner 的启动时间（Linux：开机 id + 启动时刻；其他系统：`ps` 的 lstart），pid 在但启动时间对不上时不算运行中，`stop` 也不杀它。旧版本启动、没有记录的，按进程启动时间是否在 `started_at` 前后判断。
  - 建 worktree 时加 `--no-track`：`--base` 是远程跟踪分支时不写上游配置。
  - 可选 `--verify-cmd <命令>`：只运行主会话传入的这一条命令（项目已批准的），CLI 退出码 0 且代提交结果是 `committed`/`no_changes` 时，在 worker 沙箱外、在 worktree 里用 `bash -c` 跑；结果写进 status 的 `verify`（`passed`/`failed`/`timeout`/`skipped`/`error`、退出码、输出末尾、所测提交），完整输出在 `verify.log`；超时默认 30 分钟（`HQ_VERIFY_TIMEOUT_MIN`），超时停掉它的整个进程组。验证不过不改 `state`。`commit` 重试成功后补跑。从不执行 worker 输出或文件里的命令；不传时什么都不跑。
- **原因/假设**：三方交叉评审（2026-12-15，CL-08、CX-30、CX-D6、C-06、C-07、C-09、C-10、C-13）复现：W 没有完成通知，只能靠巡检轮询；没有空转时长；`stop` 只 TERM 进程组，忽略 TERM 的进程、自建会话的进程、worker 结束后留在后台的进程都停不掉；机器重启后 pid 被复用会被报成 running，`stop` 会去杀无关进程；清理后同一任务号因状态目录还在而无法重启；命令行没装或简报超长时 `start` 仍返回 0；`--base origin/main` 并发 `start` 时写上游配置互相撞 `.git/config` 锁。假设：有了脚本内的 `wait` 和 `idle_sec`，主会话能在 worker 结束后及时审核、在卡住时及早发现，而不取消兜底巡检；进程清理和判活收紧后不再留下残留进程或误杀。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试（`tests/test_cli_worker_lifecycle.sh` 新增 52 个用例，改动前失败 48 个），全量测试通过；之后的运行记录里，W 任务从结束到主会话开始审核的等待时间（结束时间到审核开始）比本次之前的中位数短；复盘中“W worker 停不掉或残留进程”“同号无法重派”“start 返回成功但 worker 没起来”的记录为 0。
- **验收判定**：不适用：第一项由固定回归测试把关；第二项需 `metrics.py` 能取到 W 任务的结束时间和审核开始时间，目前运行记录没有审核开始时间字段，复盘时人工核对；第三项复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 测试：W 只读档位“没有代提交”的断言不受网络隔离环境变量影响
- **改动**（`tests/test_cli_worker.sh` 的 `codex read-only -> no proxy commit`、`dsh provider/model split, medium->high noted, read-only no proxy commit`、`antigravity read-only -> --mode plan; suffixed model drops --effort` 三个用例，新增辅助函数 `no_proxy_commit`）：只读档位“没有代提交”改为核对提交和文件：`hq/<id>` 仍等于派发基线（`base_sha`）、主工作区干净、worker 写的文件留在 worktree 而没进分支；不再用 `notes` 里有没有“cli-worker”判断（`CODEX_SANDBOX_NETWORK_DISABLED=1` 时的网络提示里也有这个词）。dsh、antigravity 两个用例补上 `FAKE_WRITE`，让“没提交”有东西可核对。
- **原因/假设**：三方交叉评审 CX-34 复现：`CODEX_SANDBOX_NETWORK_DISABLED=1 bash tests/test_cli_worker.sh` 有 3 个用例失败，实际行为没错，是断言误命中网络提示。假设：断言直接看分支和文件后，测试结果不再受宿主环境变量影响。
- **验收指标**：`CODEX_SANDBOX_NETWORK_DISABLED=1 /bin/bash tests/test_cli_worker.sh` 0 失败（改动前 3 失败）；不带该变量时同样 0 失败。
- **验收判定**：不适用：由固定回归测试把关。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 安装与升级：先暂存核对再切换，失败恢复原副本；有本地改动或会降级时先给差异、不覆盖；按安装记录清理孤儿副本；--host 限定更新和卸载；附带 CHANGELOG；新增发版脚本（F7）
- **改动**：
  - `install.sh`：
    - 用法说明和退出码：新增 6（写入失败，原副本已恢复）；5 增加“安装包不完整”。
    - 新增“文件清单”一段：每个副本写 `.hq-install.sum`，升级时据此判断本地改动。没有清单时，拿下载缓存里同版本的原件比。
    - 新增“暂存与切换”一段：在目标旁边的 `.hq-stage.*` 里复制整套文件，核对校验和、写好安装记录，全部成功后才逐个换上；中途失败就逆序恢复，退出码 6。
    - `scan_installed()` 改成按安装记录扫描，能认出孤儿副本：新版本去掉的技能，以及 `~/.gemini/skills` 这类已不再支持的目录。
    - `--list` 标出孤儿副本。
    - `--update`/`--uninstall` 段重写：
      - `--host` 起过滤作用；卸载时保留其他工具也在读的目录。
      - 升级前先核对：会降级，或者有本地改动，就列出差异，不改任何文件，退出码 3；加 `--force` 才覆盖，旧副本另存到 `~/.hq-orchestrator/backup/`。
      - 同版本、同内容的副本不重写。
      - 孤儿副本移到备份目录。
      - 已装的子代理模板和 Codex 放行规则与新版本比较，不同时提示；带 `--with-agents` / `--with-codex-rules` 才刷新，沿用文件里的模型、深度和放行路径。
    - 安装段同样先暂存再切换。
    - `hq` 副本附带 `CHANGELOG.md`。
    - `--model-map auto` 改用 `python3 -I`。
  - 新增 `scripts/bump-version.sh`：`--check` 核对 install.sh、两个插件清单、两份 README 的版本指针行、CHANGELOG 标题、`.claude/skills/` 副本的版本是否一致；`<X.Y.Z>` 一次改齐这些地方，把“## 未发布”改成版本标题，并刷新项目内副本。
  - `skills/hq/references/update.md` 第 3、4、5 节：退出码 3/5/6 怎么处理、孤儿副本、模板和规则的刷新、CHANGELOG 先读 `<hq>/CHANGELOG.md`。
  - `README.md`、`README.zh-CN.md`：参数表 5 行，以及“安装记录与退出码”“升级说明”“卸载”“改插件”几段。
  - `CONTRIBUTING.md`：发版步骤。
  - `tests/test_install.sh`：第 17 节改写，新增“F7 安装与升级”一段。
  - 新增 `tests/test_release.sh`。
- **原因/假设**：三方交叉评审（2026-12-15）的 CX-03、C-18～C-22、AG-07、AG-D04/D-04。在 0de63a5 上复现的问题：
  - 安装包缺一个技能时，`--update` 先删后拷，hq-plan 没了，退出码仍是 0。
  - `--uninstall --host codex` 把 claude 的副本也删了。
  - 新版本去掉的技能和 gemini 目录里的副本，list、update、uninstall 都看不到。
  - 用户在 calibration.md 里加的映射被静默覆盖；已装 v0.99.0 时，`--update` 会降级到 0.24.6。
  - 已装的模板和规则过期了，也不提示。
  - README 里 14 处版本号没有测试守护，最近两个版本发版后都补过“同步版本号”的提交。

  假设：升级要么完整成功，要么原样不动；用户改过的文件不会在没确认的情况下丢失；发版不再漏改版本号。
- **验收指标**：上述反例全部转为回归测试。test_install.sh 新增 22 个断言、改写 2 个，改动前这 24 个都失败；test_release.sh 共 14 个断言，改动前全部失败。全量测试通过。之后的复盘和 issue 里，“升级后副本缺文件”“升级覆盖了自己改过的校准表”“发版后补提交同步版本号”的记录为 0。
- **验收判定**：不适用：由固定回归测试把关；安装和发版不进运行记录，`metrics.py` 取不到，第二项需复盘时人工核对提交历史和 issue。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 辅助配置：显式值优先；先合并再校验；不认识的写法报行号；项目启用不再换掉继承的命令行；只支持部分深度的模型连深度一起渲染（F8）
- **改动**：
  - `skills/hq/scripts/assist-config.py`：
    - YAML 解析重写（`_strip_comment()`、`_value()`、`parse_yaml()`）：支持块状列表、带引号的键、引号里的 `#`；不认识的写法报错并给出行号。
    - 新增 `lint_assist()`：类型错算错误，不认识的键给警告。
    - 新增 `read_user()`、`read_project()`、`diagnostics()`。
    - `cmd_show`、`cmd_check` 输出诊断。
    - `cmd_suggest --model-map` 输出 `模型#深度`。
    - `check()` 也校验没启用的 profile；cli 和 env_file 来自不同层时给出提醒。
    - `cmd_set` 重写：
      - 显式的思考深度和模型优先，`--auto-models` 只补合并后仍然缺的。
      - 项目级只写 `use`，不复制一份 `{cli: 名}` 去盖住继承来的 CLI。
      - 先合并再校验。
      - 已有的 assist 块解析不了或有不认识的键时，拒绝写入（`--force` 才写）。
      - 只替换 assist 块：保留 config.yaml 的其他内容、相邻注释、CRLF、权限位和符号链接。
  - `adapters/render.sh`：codex 的 `--model-map` 接受 `模型#深度`，非法深度退出码 2。
  - `adapters/codex/README.md`。
  - 新增夹具 `tests/fixtures/codex-models/high-only.json`。
  - `tests/test_assist_config.py`：新增 10 个用例，改 1 个用例的期望值。
  - `tests/test_install.sh`：新增 3 个断言。
- **原因/假设**：三方交叉评审（2026-12-15）的 AG-15、CX-16、D-26、D-27。在 0de63a5 上复现的问题：
  - 显式写的 `T2=high` 被 `--auto-models` 改成 medium。
  - 项目级 `set` 退出码 0，随后 `check` 退出码 1。
  - `use:` 写成块状列表时，被静默读成“关闭”。
  - 项目级启用 kimi 时，用户级的 `cli: claude` 被换成 `cli: kimi`。
  - 只支持 high 的模型，模板里渲染成 low。
  - 用户级 `set` 把整个 config.yaml 重写；项目级吃掉相邻注释，CRLF 变成 LF，600 变成 644。

  假设：用户写下的设置不会被推荐值或继承覆盖；写错的配置当场报出行号，不再等到派发时才发现；codex 子代理不会因为模板里的深度不受支持而起不来。
- **验收指标**：上述反例全部转为回归测试。test_assist_config.py 改动前 11 个不过，test_install.sh 里的 3 个改动前也都失败。全量测试通过。之后的运行记录里，因为辅助配置不合法或深度不受支持导致的辅助派发失败为 0。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有“失败原因是配置不合法”的字段，`metrics.py` 取不到，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 子代理模板带 `## 交付` 和 BLOCKERS 并直接用交付判定测试；Codex 模板写明 workdir；复盘回流提示词跑和 CI 相同的测试、不改版本号（F11）
- **改动**：
  - `adapters/render.sh`：`body()` 加上格式参数。交付块改为先单独一行 `## 交付`，字段增加 BLOCKERS，并写明 STATUS 只写一个、没验证不写 DONE。codex 正文加了提交约束：用 shell 工具的 `workdir` 参数，不用 `cd … &&`，也不用 `git -C`。opencode 正文保留“命令先 cd 进去”。
  - 用 `render.sh --all` 重新生成 `adapters/codex/agents/hq-t*.toml` 和 `adapters/opencode/agents/hq-t*.md`。
  - `skills/hq-retro/SKILL.md`“提示词模板”的约束和汇报两段：测试改成 CI 的 `for t in tests/test_*.sh …` 和 `python3 -m unittest discover tests`；CHANGELOG 记到“未发布”段；不改任何版本号，发版用 `scripts/bump-version.sh`；汇报里去掉“新版本号”。
  - `tests/test_install.sh`：把每份模板的交付块填好后喂给 `scale.py delivered`，也把原样的模板喂进去；检查 codex 模板写了 workdir。
  - `tests/test_release.sh`：核对提示词和 CI 的测试入口一致，并且不出现“版本号加 1”。
- **原因/假设**：三方交叉评审（2026-12-15）的 AG-09、AG-07、CX-31、A-24 复现：
  - 子代理照模板交付时，没有 `## 交付` 标题，`scale.py delivered` 判定为 no_delivery_section；模板也没有 BLOCKERS 字段。
  - Codex 子代理用 `cd … && git commit` 提交，被沙箱拦下。
  - 复盘回流提示词只跑 2 个测试入口，只改 plugin.json 一处版本号，导致发版后反复补“同步版本号”的提交。

  假设：子代理照模板写的交付能直接通过机器判定，不再需要主会话人工补判；回流改动不再引入版本号不一致。
- **验收指标**：10 份模板填好后全部通过 `scale.py delivered`；相关的 14 个断言改动前全部失败。之后的运行记录里，原生子代理的交付被判为 `no_delivery_section` 的次数为 0；复盘回流的提交不再改版本号。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有按交付判定原因计数的字段，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 网页抓取：短行不再丢；半截正文、验证码页、登录墙不算成功；拒绝本机和内网地址（F9）
- **改动**（`skills/hq/scripts/fetch-page.py` 的文档字符串、`extract()`、新增 `blocked_ip()`/`via_proxy()`/`check_url()`/`curl()`/`unusable()`、`main()`；`tests/test_fetch_page.py` 重写）：
  - 正文：不再丢掉少于 8 个字符的行（价格、档位名、功能点就是这种短行），只丢空行；导航改为整块去掉 `<nav>`；`<title>` 只出现在 TITLE 行，不再重复进 TEXT。
  - 传输：curl 退出码非 0 但收到过响应（断线、超时）时返回 1，NOTE 行写“传输没有完成……只供诊断”，半截正文照样打印。
  - 重定向：不再交给 curl `-L`，一跳一跳跟随（最多 10 次，整条链 25 秒），每跳请求前检查；输出 `REDIRECT: a -> b`；落到登录类路径或主机（`/login`、`/signin`、`/sso`、`passport.`、`accounts.` 等）返回 1。
  - 页面：正文不足 1000 字且有验证码、人机验证、登录墙字样，或正文不足 200 字且是前端渲染空壳，返回 1，NOTE 写原因。
  - 地址：拒绝回环、私网、链路本地（169.254 元数据）、共享段、0.0.0.0、IPv6 的 ::1/fc00::/7/fe80::/10、内嵌 IPv4 的 IPv6、非标准 IP 写法（`2130706433`、`0x7f000001`、`127.1`、`0177.0.0.1`、全角数字）、`localhost`/`*.local`/`*.internal`/`*.home.arpa`/单标签主机名、嵌内网 IP 的名字（`127.0.0.1.nip.io`）、带 `@` 或反斜杠的网址、非 http(s) 的重定向；新退出码 4，拒绝时不发请求。没有代理时本机解析域名，只解析到内网就拒绝，混有内网时用 `--resolve` 把 curl 钉在公网地址上；本机代理软件 fake-ip 模式解析出的 198.18.0.0/15 当公网（网址里直接写仍拒绝）；有代理变量时由代理解析，只做不依赖解析的检查。没有任何关闭开关。
  - 参数：字数不是正整数、参数多余时返回 2，不再抛 ValueError。另加 `-g`、`--proto =http,https`。
  - 测试：26 个用例，不联网：内容类用例进程内调用 `main()`，只在测试里 mock `check_url` 放行测试服务器那一个 `127.0.0.1:端口`；命令行拒绝类用例不打补丁；DNS 用 mock 的 `getaddrinfo`，超时用 PATH 里的假 curl。旧的 4 个用例改为进程内调用（命令行现在拒绝 127.0.0.1），断言不变。
- **原因/假设**：三方交叉评审（2026-12-15，CX-27、AG-23、D-04、D-05、D-28）复现：定价页 13 行价格、档位全丢，退出码 0；验证码页、被重定向到登录墙、JS 空壳、断线和超时的半截正文都返回 0（CX-27：curl 退出 18 + HTTP 200 + “Offer Only $9 for this offer if” 返回 0）；直接抓 127.0.0.1 或被重定向到本机都返回其中的假凭据，退出码 0；字数写 `abc` 抛堆栈。假设：调研子会话只把退出码 0 的结果当来源，这些页面改成非 0 后不会再引用残缺或不相干的正文；拒绝内网地址后，恶意页面无法借重定向让抓取脚本读出本机或云元数据。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试（26 个用例，改动前 19 个失败），全量测试通过；之后的调研报告抽查中，“来源正文是验证码页、登录页或半截正文”的记录为 0，价格类事实不再因抓取丢行而缺失。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有抓取结果的字段，第二项需复盘时人工抽查调研报告。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 运行记录保存：补身份检查；中文文件名能取回；同名分叉不覆盖；推送失败后重试不再报“无变化”（F10）
- **改动**（`skills/hq/scripts/runs-persist.sh` 的用法说明、参数解析、`ensure_identity()`、`build_commit()`、`save_branch()`、fetch 段，新增 `state_path()`/`saved_before()`/`record_saved()`/`is_blob_prefix()`/`is_file_prefix()`/`wants_overwrite()`/`extra_fields()`/`finish()`；`skills/hq/references/metrics-schema.md`“保存进仓库与脱敏导出”的“保存”一条及其“推不上去”子条、新增“同名文件”子条；`tests/test_runs_persist.sh` 第 11–17 节）：
  - 身份：姓名和邮箱都能从配置或环境变量确定（不让 git 猜）才用；缺任何一个就整个用 `hq-orchestrator <hq@localhost>`，save branch 和 save commit 都一样；环境变量给全的身份不再被兜底身份顶掉。
  - fetch：用 `git ls-tree -z` 列文件，文件名含中文等非 ASCII 字符也取回；只取 `runs/` 下一层。
  - save branch 遇到同名文件不再整文件覆盖：内容相同不动；分支上的是本目录以前保存过的版本，或是本地内容的开头（只追加了行），才用本地内容；本地较旧时保留分支上的（`kept_remote=N`）；其余算分叉，不覆盖，`conflicts=N`、新退出码 5，冲突文件列在 stderr，其余记录照常保存推送，本地文件不动。用户确认后可用 `--overwrite <文件名>` 覆盖（旧版本留在分支历史里）。“本目录保存过的版本”记在本工作区 git 目录的 `hq-runs-persist/` 下，不进任何分支。不做按行去重或按字段合并。
  - 推送失败后重跑、记录没变时：本地分支上远程没见过的提交会补推，推不上仍是 `PUSH_FAILED … saved_local=yes` 退出码 3，不再报 `NOCHANGE` 退出码 0。F12 的禁推和“保存方式不变，要改先问用户”不变。
- **原因/假设**：三方交叉评审（2026-12-15，AG-D05、A-17、AG-22、A-18、A-26，以及 CX-23 关于 runs-persist 的一句）复现：有邮箱、姓名为空（容器里常见）或 `useConfigOnly` 缺姓名时保存直接失败；`20261201-1100-修复登录.jsonl` 存上分支后 fetch 只取回 1 个；两个会话用同一个 run_id，后保存的把先保存的整文件盖掉；旧副本把分支上较新的记录回退；无远程时第一次 `PUSH_FAILED` 退出 3，第二次同样内容 `NOCHANGE` 退出 0。假设：保存在缺身份的容器里也能完成；跨会话的同名记录冲突被暴露给用户而不是静默丢失；主会话不会把“只在本地”误当成“已存到远程”。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试（`tests/test_runs_persist.sh` 新增 44 个断言，改动前 23 个失败，其余是“本目录原地改自己的记录不算冲突”“只追加行照常更新”等守卫），全量测试通过；之后的复盘里，“分支上的运行记录被另一个会话的同名文件盖掉”“复盘取不回某个运行记录”的记录为 0。
- **验收判定**：不适用：由固定回归测试把关；保存结果不进运行记录，`metrics.py` 取不到，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 第 0 波其余条目的接线：主流程和相关文档改用新脚本行为
- **改动**（只做让本批脚本行为生效所必需的句子，不拆文件、不搬章节）：
  - `skills/hq/SKILL.md`：辅助配置一句（`--auto-models` 也不覆盖已填的思考深度，项目级按合并后的设置判断）；`/hq --fed` 一行（锁表不存在时先 `federated-locks.py init`，其他子命令不建表）；`/hq --lock` 一行（预留转活跃时写界和收敛文件取并集）；派 worktree 任务前（W 用 `cli-worker.sh clean`）；完成通知一条（W 用 `cli-worker.sh wait --timeout` 等任一结束，超时不取消巡检）；分片巡检一条（带 `delivered`、`received`、`channel`，W 用 `scale.py progress --file` 读 JSONL，原片确认后再派，`stalled_zero_progress`）；“卡住”一条（`stalled_zero_progress` 不算只是慢）；第 8 步看报告（`--verify-cmd` 的 `verify.result`）、归并（`merge-group` 传 `merged`）、收尾（W 合入后 `clean`）；记录用量（`tokens_incl_cache_read` 代替写进 notes）；保存进仓库（`runs-persist.sh` 退出码 5 的处理）。
  - `skills/hq-retro/SKILL.md`：改动历史先找 hq 技能目录下随安装带来的 `CHANGELOG.md`；直接采用 `--check-changelog` 的整项结论；判定表加“待人工核对”“无法解析”两行，“样本不足”补 `quality_watch`、`unplaced_runs`；清单第 1、2、8、14 条和“不为提高并发建议降档”一条按首轮无返工、估时两个方向、含缓存读取的用量、按发现环节的 major 改写。（回流提示词由 F11 那一条改。）
  - `skills/hq/references/hosts/claude-code.md` 第 20、72 行：A 通道的总用量写进 `tokens_incl_cache_read`。
  - `skills/hq/references/stages/common.md`：`fetch-page.py` 的退出码 1、3、4。
  - `skills/hq-design/prototype-schema.md`：`account` 只在打开第一页前登录一次；`prototype-check.py`、`prototype-walk.mjs` 两条补新的检查。
  - `README.md`、`README.zh-CN.md`：辅助配置的 `--auto-models`、`--model-map` 的 `#思考深度`；W 通道命令块加 `wait`、`clean`，参数表加 `--verify-cmd`、`wait`、`clean`，退出码一行；运行记录“提交到当前分支”一行不再写“推不上时改为提交”；用量口径补 `tokens_incl_cache_read`；目录结构加 `scripts/bump-version.sh`，`stage-status.py` 不再写“只读”。
- **原因/假设**：脚本行为变了而主流程还按旧说法执行，新检查就不会生效（例如不传 `merged` 时依赖早已合入的分片会被推迟，`lock` 不再自动建表时 `--fed` 首次启用会失败，主会话会继续把 A 通道用量写进 notes）。假设：这些句子改完后，主会话按新脚本的输入和退出码执行，不需要再读脚本源码。
- **验收指标**：全量测试通过；之后的复盘里没有“主会话按旧说法调用脚本导致报错或检查没生效”的记录。
- **验收判定**：不适用：文档改动，无对应指标字段，复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 清单检查：需求文档的 P0 必须进清单；依赖已取消任务、验证下限、归属重叠、并列关键任务
- **改动**（`skills/hq/scripts/backlog-check.py`；`skills/hq/references/backlog-schema.md` 的 requirements、tasks 字段表和“检查”一节；`skills/hq/SKILL.md`“按计划执行”的“先检查”一条；`skills/hq-plan/SKILL.md` 第 6 节“转换”一处；`tests/test_backlog_check.py`、`tests/test_stage_status.py`）：
  - 需求来源：`--prd` 给出的需求文档是计划和执行共用的需求索引。需求文档里是 P0（含非功能需求）、清单需求索引里没有的编号，由警告改为错误；需求文档里是 P0、清单写成 P1/P2 的按 P0 检查（没排版本或没有任务覆盖报错，另给一条“优先级和需求文档不一致”的警告）。优先级只在定义处读取：以编号开头的标题（下面的“优先级”字段，或标题里的 `〔P0〕`）和首列是编号的表格行；认不出优先级的缺失编号仍是警告，并注明“是否 P0 未核对”；标题或表格行标了“已废弃”的编号不再要求。没给 `--prd`、或需求文档里认不出任何编号时，输出写“需求来源：未核对”（`summary.prd_check.checked` 为 `false`）。
  - 已有实现：需求新增可选字段 `implemented`（证据字符串：代码位置、测试名、提交或版本号）。写了证据的需求不要求任务覆盖、可以不排版本，汇总（`summary.implemented`）和 md 输出单列“已有实现”供人核对；只写“已实现”、`true` 这类不算证据，报错。
  - 还没完成的任务（含 `hold`）依赖已取消（`dropped`）的任务，报错。
  - `owns` 重叠告警从“字符串完全相同”改为按路径判断：目录和它下面的文件、能匹配到同一路径的通配（`src/auth/**` 与 `src/auth/login.ts`）、`./` 前缀和结尾斜杠归一；模块编号只比较是否相同；已完成的任务不参与比较。候选对按字面前缀索引，5000 个互不重叠的任务从约 4.1 秒降到约 0.1 秒。
  - 验证：`code`、`high` 级的任务必须有 `verify_cmd`（非空字符串）；风险 2 的任务 `verify_level` 不能是 `doc`、`code`（`e2e` 不在这条线上，不算低于下限）；`verify_cmd` 写了就必须是字符串。前两条不追溯已完成、已取消的任务。
  - 关键路径：新增 `summary.critical_tasks`（所有没有余量的任务，从最晚完成的任务沿全部并列的最长前驱回溯）；`needs_human.on_critical_path` 按它计算，不再取决于 `depends_on` 的书写顺序；md 输出在示例路径后列出并列的关键任务。
  - `SKILL.md` 执行前检查的命令加 `--prd <需求文档>`，并写明没有需求文档时输出“需求来源：未核对”、不带版本的 P0 错误算在选中范围内（原句内替换，行数不变，+257 字节，约 0.4%：新增的是一条必须在执行前生效的硬性检查，不能只写在参考文件里）。`/hq-plan` 导入计划时要补的字段加上 `verify_cmd`。
  - 测试：`tests/test_backlog_check.py` 新增 16 个用例；`task()` 夹具的默认验证级别由 `code` 改成 `high`（原夹具是风险 2 配 `code`，正是新规则要拦的写法）。`tests/test_stage_status.py` 的“全部完成”夹具补上需求文档里的 3 条 P0 非功能需求（原夹具漏了它们），新增 1 个用例：清单丢了需求文档的 P0 时计划阶段是 `needs_work`。
- **原因/假设**：三方交叉评审（2026-12-15，CX-07、CX-09、CX-10、AG-05、CX-D2、D-02、D-03、D-16、D-17）复现：需求文档 3 条 P0 非功能需求没进清单，只报 1 条警告、退出码 0，执行前检查还不带 `--prd`；清单把 P0 写成 P2 完全不报；按 `/hq-plan` 的要求不给已实现的 P0 排任务反而报“没有任务覆盖”；活跃任务依赖 `dropped` 任务、`src/auth/**` 与 `src/auth/login.ts` 并行、风险 2 的不可逆迁移配文档级验证且没有命令、`code`/`high` 级没有验证命令，全是 0 错 0 警告；两条等长的并行前驱只调换书写顺序，人工任务就从“在关键路径上”变成不在。假设：这些输入在计划和执行前被拦下或标出后，首版需求不会在计划里无声丢失；存量项目可以用证据豁免而不被卡住；高风险任务派发前就有可复跑的验证；该提前准备的人工条件不再漏报。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试（`tests/test_backlog_check.py` 新增 16 个用例、`tests/test_stage_status.py` 新增 1 个，其中 16 个在改动前失败，另 1 个是“schema 示例过得了检查”的守卫），全量测试通过；之后的复盘里，“需求文档的 P0 到执行或上线阶段才发现没进计划”的记录为 0。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有“清单检查拦下了什么”的字段，`metrics.py` 的报告取不到，第二项需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 上线检查：否决项不跟着自报的严重程度走，L-01、L-02 对照计划清单和需求文档
- **改动**（`skills/hq/scripts/doc-check.py` 的 `check_launch` 和命令行；`skills/hq-launch/SKILL.md` 第 1、2、3、5 节；`skills/hq-launch/template-checklist.md` 的元数据和填写说明；`tests/test_doc_check.py`）：
  - 范围：清单元数据新增必填的 `paid: yes | no`（本版本是否收费，c1 侦察的结论），和已有的 `release` 一起决定否决项是否适用。缺失或写了别的值报错，并按收费处理。模板默认 `paid: yes`。
  - 否决项表（脚本里的 `LAUNCH_VETO`）：L-02（P0 需求没做完）总是适用，L-42（收费流程不通）在 `paid: yes` 时适用。适用的否决项“不通过”一律按 blocker 计（暂不上线）；“待人工确认”按 blocker 计（最多有条件上线）；写“不适用”报错，并按没核实计（最多有条件上线）；自报的严重程度不是 blocker 时报错。`paid: no` 时 L-42 可以写“不适用”并写依据。
  - L-18、L-19（收费时还有 L-43）的“待人工确认”必须是 blocker（第 3 节原有的规则，原来脚本不检查）。
  - 对照：新增可选参数 `--backlog <backlog.json>`，`--prd` 对 launch 生效。清单里本版本还有任务没完成（不算 `hold`、`dropped`）时，L-01 不能写“通过”或“不适用”；本版本及以前的 P0 需求（含需求文档里是 P0、清单降了级的）有任务没做完、没有任务，或根本没排版本，又没有 `implemented` 证据时，L-02 按“不通过”计：写别的结果报错，结论按暂不上线；需求文档里的 P0（标了“已废弃”的除外）不在清单里时 L-02 不能写“通过”，结论最多有条件上线；`paid: no` 而需求文档“支付与退款”是“包含”、对应需求又在本版本范围内（或没有清单可查）时报错。没带这两个参数时各给一条警告，`summary.backlog_checked`、`summary.prd_checked` 为 `false`。
  - 抽查：`summary.recheck_first` 列出否决项写了“不适用”或“待人工确认”的、“不通过”却标 minor 的、证据里写着“未实现 / 未接入 / 待补”之类而结果不是“不通过”的行。c9 先逐条复核这些，不足 5 条再随机抽“通过”补足。
  - `/hq-launch`：c1 把 `release`、`paid` 写进清单元数据；c8 的检查命令带 `--backlog`、`--prd`；第 3 节写明否决项规则；完成标准 1、3 相应调整；没有需求文档或计划清单时 L-02 写“待人工确认 + blocker”。
  - 测试新增 12 个用例。
- **原因/假设**：三方交叉评审（CX-01、D-14）复现：L-02“P0 支付功能未实现”、L-42“本版支付未接入”两项“不通过”标成 minor，`doc-check.py launch` 0 错误、结论“可以上线”；同样的事实改填“待人工确认”或“不适用”也通过；L-01、L-02 写“通过”而清单里本版本的任务全是 `todo`，查不出来，脚本也没有对照清单的参数；c9 只抽“通过”，抓不到这类降级。假设：否决项的结论由事实和适用范围决定之后，改标签不能把没做完的首版放行；对照清单把“任务都做完了”从自述变成可核对的事实；抽查预算先花在自相矛盾的行上。
- **验收指标**：上述反例全部转为预期结果并入库为回归测试（`tests/test_doc_check.py` 新增的 12 个用例，改动前全部失败），全量测试通过；结论为“可以上线”的版本上线后一周内没有发现“P0 没做完”或“收费流程不通”（至少 3 次上线后统计，沿用 `/hq-launch` 原条目的口径）。
- **验收判定**：不适用：由固定回归测试把关；运行记录里没有上线检查逐项结果的字段，上线后的问题需复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 联邦审计（`federated-locks.py audit`）：审的是最终提交
- **改动**（`skills/hq/scripts/federated-locks.py` 的 `audit` 与 `_build_prompt`；`skills/hq/references/federated-sessions.md` 0.4、0.6、第 2 节第 3/6/8 步、第 3 节卡片 2 和卡片 3、第 5 节；新增 `tests/test_federated_locks_audit.py`，`tests/test_federated_locks.py` 增 3 个、改 1 个用例）：
  - 取文件改为 `git -c core.quotePath=false diff --no-renames --name-only -z <起点> <终点>`，按 NUL 切分：改名、移动的新旧两端都审；中文等非 ASCII 文件名不再被 git 转义后误报越界。
  - 新增 `--target <合并前的目标> --candidate <候选提交>`：审两者的共同基点到候选（`--range A...B` 等同）。候选已经在目标里（已合入，或没有新提交）时判失败，不再“合并后审到 0 个文件也通过”。
  - `--range A..B` 的两端先解析成提交再比较：起点不是终点的祖先时退出码 2，并提示改用 `--target/--candidate`；不再接受单个引用（那是和工作区比较）；带 `-`、`^` 前缀的引用被拒绝。发现越界时输出 `hint`，提醒“起点若是派发时的旧基线、候选又变基过，越界可能来自别人的提交”。
  - 一个文件都没审到默认失败（`error: empty_change_set`，退出码 1，`empty_reason` 说明是哪种空）；`--allow-empty` 才放行，只用于已核实的只读或无需改动任务。`--files`、`--files-file` 同样适用。
  - `--repo` 的 HEAD 就是候选提交时，另列工作区的暂存、未暂存、未跟踪项（输出 `worktree`）：越出写界或触碰 HQ 独占文件的判失败，写界内的只给 `warnings`。`--ignore-worktree` 跳过（HQ 在自己的检出里审已经拉下来的提交时用）。HEAD 不是候选时不看工作区，HQ 自己没提交的看板改动不会算到外部会话头上。
  - 输出新增 `mode`（`target` / `range` / `files`）和解析后的 `base`、`candidate`、`target` 提交。
  - 启动提示词（`render-prompt`）：第 5 节拆成“变基 → 写界终检 → 推送”三步。终检在最后一次提交和变基之后、推送之前做：`git status --short` 没有输出；`git diff --no-renames --name-only <OLD> <NEW>` 全部在写界内且不为空，OLD 取 `git merge-base HEAD origin/<目标分支>`（取不到才用派发基线）。同步卡片模板的 `目标分支与提交` 改填 `<OLD>..<NEW>`，不再把派发时的基线写死成区间起点。直推模式：只在收口状态是 DONE 且终检通过时直推；被拒（目标分支又变了）就重新变基、验证、终检；PARTIAL、终检做不了或反复推不上去时改推 `hq/<id>`。
  - 文档：`/hq --sync` 的自动响应改为“先审计、后合并”，分支模式用 `--target origin/<目标分支> --candidate origin/hq/<id>`，直推模式用 `--range <目标旧提交>..<候选提交> --ignore-worktree`；lite 和 full 两套 SOP 的写界自检、推送步骤与提示词模板对齐；接口速查同步。
- **原因/假设**：2026-12-15 三方交叉评审 A4（CX-02、B-04、B-05、B-06、AG-D01，Codex 终审 precheck）均已复现：`R100 .hq/LEDGER.md → api/moved.md` 只审到新名，`ok: true`；`文档/设计.md` 在默认配置下被转义成 `"\346\226\207…"`，报 `outside_scope`；分支模式按文档写的 `<base_sha>..HEAD` 审到 0 个文件仍 `ok: true`，换成取回的提交才报越界；按提示词变基后，`<base_sha>..<候选>` 把别的会话和 HQ 看板的提交算成本会话越界（`BOARD.md: hq_exclusive`）；合并之后 `main...hq/S1` 又是 0 个文件；已有 1 个合法提交时，另暂存的越界文件审计看不见，再提交才检出。假设：区间改按合并前目标与候选的共同基点取、空集判失败、未提交项另列之后，越界提交不再漏审，并行批次变基后也不再误报，HQ 不必再靠人工猜分支和基线。
- **验收指标**：上述反例全部转为预期结果并收进回归测试（`tests/test_federated_locks_audit.py` 19 个用例；`tests/test_federated_locks.py` 的 `test_render_prompt_final_scope_check_follows_rebase_and_uses_actual_base`、`…_when_target_is_the_task_branch`、`test_render_prompt_direct_push_checks_before_push_and_partial_goes_to_task_branch`），全量测试通过。之后的 F 通道批次里，“审计通过但合入后才发现越界”和“因变基误报越界”的次数都为 0（这两项要人工核对同步卡片、审计输出和台账）。
- **验收判定**：不适用：运行记录里没有“审计结果”“越界是否误报”的字段，`metrics.py` 的报告取不到；代码行为由固定回归测试判定，运行中的表现在复盘时人工核对 F 通道批次的审计输出。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 同步卡片（`federated-locks.py render-report`）：没提供的字段写“未提供”，互相冲突的字段拒绝
- **改动**（`skills/hq/scripts/federated-locks.py` 的 `render-report`；`skills/hq/references/federated-sessions.md` 第 2 节第 8 步、第 3 节卡片 2 和卡片 3、第 5 节；`tests/test_federated_locks.py` 增 5 个、改 1 个用例）：
  - `--kind sync`：`--status`、`--tasks`、`--remaining`、`--review`、`--ci`、`--cleanup`、`--risks`、分支、提交区间、改动摘要，凡是没传又读不出来的，一律写“未提供”。不再默认写 `收口状态: DONE`、`VERDICT: PASS (0 Critical / 0 High / 0 Medium)`、“worktree 与临时分支已清理”、`本地CI验证: none`、`衍生/遗留风险: none`、分支 `main`；PARTIAL 也不再替执行端写“未运行独立审查”。只有两处由已有输入推出：明确传了 `--status DONE` 时 `未完成任务` 记 `none`；有 `--repo` 时 `清理状态` 只报 `git worktree list` 看到的（“未发现额外 worktree（临时分支未核对）”或“尚有 N 个活跃 worktree 待清理”）。
  - JSON 输出新增 `missing`（哪几栏是未提供），没传 `--status` 时 `status` 为 `null`；`--markdown` 时缺失的栏目在 stderr 提醒，卡片本身不变。
  - 互相冲突的字段直接拒绝，退出码 2，不生成卡片：`DONE` 却有未完成任务；`PARTIAL` 却写 `--remaining none`；同一任务既在完成任务又在未完成任务里；`DONE` 却带 `VERDICT: FAIL` 的审查结论（取最后一个结论）。
  - `--repo` 指向的不是 git 仓库时退出码 2（原来回退成分支 `main`、“已清理”）；游离 HEAD 读不出分支名时写“未提供”。
  - `--kind release`：`--remote-status` 不传时写“未提供”（原来默认“未推送”）。
  - 文档：卡片 2 的示例改成占位写法并写明“卡片是执行端的声明，只用来触发核对”，HQ 不凭卡片上的 `DONE`、`VERDICT: PASS`、“已清理”放行或释锁；旧卡片省略 `收口状态` 时不再默认当成 `DONE`；审查或 CI 一栏是“未提供”“未独立审查”时不算证据齐全。
  - 测试：`test_render_report_sync_and_release_cards` 原来把缺省的 `VERDICT: PASS`、“已清理”和 PARTIAL 的“未运行独立审查”写进了断言，改为显式传入结论，并断言缺省值是“未提供”。
- **原因/假设**：2026-12-15 三方交叉评审 A6（AG-02、CX-06、B-09）已复现：`render-report --kind sync --id S1 --markdown` 不带任何凭据就输出 `收口状态: DONE`、`main @ -`、`VERDICT: PASS (0 Critical / 0 High / 0 Medium)`、“worktree 与临时分支已清理”；`--repo` 指向非 git 目录时照样写“已清理”。没做审查的外部会话可以拿到一张“审查通过”的卡片，跨会话交接时阻塞项和缺失的证据就此丢掉。假设：缺省写“未提供”并在 HQ 侧写明“声明只触发核对”之后，HQ 不会再因为卡片上的默认值签发“已完成”或提前释锁。
- **验收指标**：上述反例全部转为预期结果并收进回归测试（`tests/test_federated_locks.py` 的 `test_render_report_sync_defaults_are_not_provided`、`…_partial_without_review_is_not_provided`、`…_repo_fields_come_from_git_or_are_not_provided`、`…_rejects_conflicting_fields`、`…_release_remote_status_default_is_not_provided`，以及改过断言的 `test_render_report_sync_and_release_cards`），全量测试通过。之后的 F 通道批次里，没有“卡片写着审查通过、实际没做审查”而被直接释锁的记录（需人工核对卡片原文和台账）。
- **验收判定**：不适用：运行记录不保存同步卡片原文，也没有“卡片声明与实际证据是否一致”的字段，`metrics.py` 取不到；代码行为由固定回归测试判定，复盘时人工核对 F 通道批次贴回的卡片。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### `scale.py delivered`：已收到、声明完成、可归并分开回答；带缺口、状态含糊、没有验证结果的报告不再判已交付
- **改动**（`skills/hq/scripts/scale.py` 第 8 节；`skills/hq/references/scale-out.md` 第 6 节第 1 步、6a 节；`tests/test_scale.py`）：
  - 小节正文和完成文件（`--done-file`）改用同一套解析和同一条判定规则。完成文件新增 `blockers`，键名不分大小写。
  - 输出分开三个回答：`received`（收到了填了 STATUS 的报告，不论 DONE、PARTIAL、NEEDS_INPUT 还是 FAILED）、`delivered`（报告声明完成，退出码仍是 0 / 1）、`mergeable`（只有 `no` 和 `unverified`，脚本从不说可归并）。`delivered` 为真时附一句 `note`，说明归并前要核对验证证据。脚本不靠关键词判断测试成败。
  - STATUS 必须恰为 DONE（不分大小写，可加粗或加反引号，句末可带一个句号）。`DONE / PARTIAL`、`DONE（部分完成）`、`DONE, but …`、`DONE？` 不再算。
  - VERIFY 的占位判断从固定词表改成前缀规则，按分句判断（`；`、`;` 或换行分隔）。`未运行测试`、`稍后补充`、`尚未验证`、`TODO: run pytest`、`N/A - docs only` 等算没有结果；`未运行 e2e；单元测试 12 passed` 仍算有结果。
  - BLOCKERS：同一行的值、紧跟的列表项和命令行都算内容；同一行留空时，紧跟的普通文字和代码块也算；写了多次取并集。只有空或 `none`、`n/a`、`无`、`暂无`、`没有` 算没有，`待定`、`TBD`、`未验证` 不再算“没有”。整份报告写成列表时，`- BLOCKERS: none` 后面同级的条目是下一个字段，不算它的内容。输出的 `blockers` 从字符串改为数组。
  - 同一字段（STATUS、VERIFY）写了两次且取值不同时不采信任何一个，新 reason `section_conflicting_fields`、`done_file_conflicting_fields`；完成文件带缺口是 `done_file_with_blockers`。
  - 代码围栏按字符和长度配对：四个反引号包住的三反引号示例不再提前结束围栏。
  - `scale-out.md` 6a 节改写为“已收到、声明完成、可归并是三件事”；第 6 节第 1 步写明进合入组前主会话要核对验证证据。
  - 测试新增 20 个用例（`DeliveryBlockersB1`、`DeliveryStrictnessB1`、`DeliveryReceivedVsMergeableB1`、`DeliveryTemplateContract`），修改 1 处旧断言：`BLOCKERS: none` 下面的列表项原来被丢弃，现在算缺口。
- **原因/假设**：三方交叉评审（CX-06、AG-14、B-17、B-18）复现：跨行的 BLOCKERS、完成文件里的 blockers、四反引号里的示例、`DONE / PARTIAL`、“未运行测试”、`VERIFY: pytest 1 failed` 都得到 `delivered: true`。交付判定是进合入组的入口，判松了，带能力缺口或没有验证的半成品会流到下游。假设：收紧后这些输入不再判已交付；文字检测只当“该去核对”的信号，能否归并由主会话核对证据后决定。
- **验收指标**：`tests/test_scale.py` 里对应反例全部得到预期结果，全量测试通过。之后的分片批次里，没有带 BLOCKERS 或没有验证结果的分片进入合入组（复盘时人工核对各片的交付小节和 merge 记录）。
- **验收判定**：不适用：运行记录里没有分片交付小节的原文，也没有“进组时是否带缺口”的字段，`metrics.py` 的报告取不到；由固定回归测试判定，复盘时人工抽查。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### `scale.py locate`：路径只给排查顺序，不再输出“干净的分片”和“其余照常合入”
- **改动**（`skills/hq/scripts/scale.py` 的 `locate`；`skills/hq/references/scale-out.md` 第 6 节第 4 步；`tests/test_scale.py`）：
  - 输出改为 `check_first`（路径指向的分片，原 `culprits`）、`evidence`、`unresolved`、`next` 和 `note`。`next` 含 `action`（`revert_and_retest` 或 `bisect`）、`suspects`（全组按排查顺序）、`revert_and_retest`（先回退的分片）、`kept`（保留组）、`retest`（保留组要重跑的失败用例）、`retest_scope`。
  - 删除 `culprits`、`clean`、`next.merge_others` 和 `fix_or_revert_culprits` 这个 action（不兼容改动；仓库里没有脚本读这些字段）。
  - `failures` 为空或省略时所有分片都是嫌疑（`action: bisect`，`retest_scope: group_check`），不再输出“全部照常合入”。
  - 没被路径指到的分片不再从嫌疑里去掉，排在并列候选之后。既有路径指向、又有定位不到的失败时，先回退路径指向的分片；原来只在其余分片里二分。
  - `scale-out.md` 第 6 节第 4 步改写：回退后在保留组上重跑失败用例，通过才保留；仍失败就对保留组再定位；merge 记录的 `culprits` 写重跑证实的分片。
  - 测试新增 5 个用例（`LocateOrderNotVerdictB3`，其中两个按 `next` 一步步走完 CX-05 场景和“两片合在一起才失败”的场景），修改 10 个旧用例的断言：`culprits` 改 `check_first`，去掉对 `clean` 的断言，`suspects` 改为含全组。
- **原因/假设**：评审复现（CX-05）：A 片只给 `src/order/bill.py` 加注释，B 片改 `src/shared/rate.py` 的费率，失败的是 `src/order/test_bill.py`；实测 base PASS / only-A PASS / A+B FAIL / only-B FAIL，脚本却给 `culprits: [A]`、`merge_others: [B]`，照做会把真正的故障片留在集成分支。B-22：`failures` 为空时 `merge_others` 是全组。假设：路径只决定先查谁，保留组重跑失败用例通过后才保留，故障片不会因为路径没对上而留下；校验通过的正常批次不增加任何成本。
- **验收指标**：`tests/test_scale.py` 里 CX-05、B-22 反例得到预期结果，全量测试通过。之后的批次里，合入校验失败后没有未经重跑就保留的分片（复盘时人工核对 merge 记录的 `pass`、`culprits` 和台账）。
- **验收判定**：不适用：merge 记录没有“保留组是否重跑过失败用例”的字段，`metrics.py` 的报告取不到；由固定回归测试判定，复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### W 通道代提交：结果单列，提交失败或被拦不算交付（F1）
- **改动**（`skills/hq/scripts/cli-worker.sh`；`skills/hq/references/runtimes.md` W 节；`skills/hq/scripts/backends/README.md`；`README.md`、`README.zh-CN.md` W 通道一节；新增 `tests/test_cli_worker_boundary.sh` 的 F1 段）：
  - 代提交从 `run.sh` 里的几行 shell 改为 `cli-worker.sh` 的内部收尾入口（`__finish`），结果写进 `.hq/workers/<id>/commit.json`，`status` 多出 `commit` 一项：`result` 取 `committed`（另有 `sha`、`files`）、`no_changes`、`failed`、`blocked`、`skipped`（`read-only`、后端关闭代提交或 CLI 退出码非 0），`detail` 写原因，`ahead` 是 `hq/<id>` 比派发基线多出的提交数，`worker_commits` 是其中 worker 自己做的提交（不经过归属过滤和拦截，审核时按提交区间核对）。
  - CLI 退出码 0 但代提交失败、被拦或没留下结果时，`state` 是 `commit_failed` / `commit_blocked`，不再是 `done`；改动留在 worktree。`exit_code` 仍是 CLI 自己的退出码。
  - 新增 `cli-worker.sh commit --id <id> [--allow <路径>]…`：处理掉原因后重试，走同一套加固和拦截；上次已是 `committed`/`no_changes` 的不再重做；worker 还在运行、没有退出码、CLI 失败、`read-only` 时拒绝。
  - git 身份：完全没配时仍用 `hq-worker` 兜底；只配了 `user.name`/`user.email` 之一，或设了 `user.useConfigOnly=true` 而身份不全时，提交失败并说明缺什么，不替用户拼一个身份。
  - 测试 23 项（改前 21 项失败；没失败的 2 项是守护：完全没配身份时仍用 `hq-worker` 兜底，旧版本留下的 worker 目录 `state` 口径不变）。覆盖：正常提交、无改动、`read-only`、CLI 失败、身份残缺、`useConfigOnly`、`index.lock` 占用后重试、嵌套仓库（有无提交）、worker 切走分支、worker 自己提交、`commit` 子命令的幂等和各种拒绝。
- **原因/假设**：CX-17、AG-18、C-05：代提交失败（身份残缺、`index.lock`、嵌套仓库、worker 切了分支）时旧脚本只往日志里写一句，`status` 仍是 `done`、退出码 0，分支上没有提交，主会话按“已交付”归并的是空分支。假设：提交结果单列后，主会话不再把空分支当交付；失败的改动留在 worktree 可重试，不会被清理掉。
- **验收指标**：W 通道任务里“`done` 但 `hq/<id>` 没有新提交”的情况为 0；`commit_failed`/`commit_blocked` 的任务没有被清理 worktree。
- **验收判定**：不适用：运行记录里没有代提交结果的字段；行为由 `tests/test_cli_worker_boundary.sh` 的固定回归把关，复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### W 通道代提交加固：显式指定 git 目录，禁用钩子、fsmonitor 和过滤器入口；脚本内嵌 python 用隔离模式（F2）
- **改动**（`skills/hq/scripts/cli-worker.sh`；`skills/hq/scripts/backends/*.sh` 的 `be_usage`、`be_cleanup`；`skills/hq/scripts/backends/README.md`；`runtimes.md` W 节；`tests/test_cli_worker_boundary.sh` 的 F2 段）：
  - 代提交的每个 git 调用都显式给 `--git-dir`（`start` 时记下的真实 git 目录）和 `--work-tree`，不读 worktree 根上 worker 能改写的 `.git` 指针；统一带 `core.hooksPath=/dev/null`、`core.fsmonitor=false`、`commit.gpgsign=false`、不进入子模块、不做改名检测。旧脚本只有 `add`、`commit` 带了禁用钩子，提交前的 `git status` 没带，项目钩子目录在仓库内（husky 这样配）或 worker 写了 fsmonitor 时，会在沙箱外执行 worker 写的东西。
  - `.git` 指针被改成别的仓库、换成目录或链接时，不代提交，`commit.result` 为 `blocked` 并说明（旧行为：照常 `done`，分支 0 提交，且会执行那个仓库配置里的 clean filter）。
  - 主工作区快照与比对同样用这组参数。
  - 脚本和各后端里内嵌的 `python3` 一律带 `-I`（隔离模式）：当前目录是 worktree 或主仓库根，里面与标准库同名的文件（`json.py`、`re.py`…）不再被当成模块执行。
  - `runtimes.md` 写明审核 worker 产出用主仓库里的提交区间（`git diff <基线>..hq/<id>`），不要进 worker 的 worktree 跑裸 git。
  - 测试 8 项（改前 7 项失败；“加固后代提交照常完成”是守护）。覆盖：仓库内钩子目录（`post-index-change`）、fsmonitor、子模块指针、`.git` 指针换成另一个带 clean filter 的仓库、仓库里与标准库同名的 python 文件（启动、代提交和 `usage` 三条路径）。
- **原因/假设**：C-01†（已复现）：提交前的 `git status` 会触发仓库内钩子目录里的 `post-index-change` 和 fsmonitor，在 worker 沙箱外执行；C-01b：`.git` 指针可被 worker 改写。假设：加固后，有 OS 沙箱的 worker（codex、dsh、antigravity）写下的任何东西都不会在沙箱外被执行；“在沙箱外代提交、保留各 CLI 的沙箱”的设计不变（定稿第六节）。
- **验收指标**：无（安全加固，没有可观测的运行指标）。
- **验收判定**：不适用：运行记录里没有相应字段；由 `tests/test_cli_worker_boundary.sh` 的固定回归把关。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### W 通道代提交范围：只提交归属内的文件，密钥类文件名、大文件、嵌套仓库被拦（F3）
- **改动**（`skills/hq/scripts/cli-worker.sh`；`runtimes.md` W 节；`backends/README.md`；`README.md`、`README.zh-CN.md` W 通道一节；`tests/test_cli_worker_boundary.sh` 的 F3 段）：
  - `start` 新增 `--owns <路径或通配>`（可重复；字面路径表示这个文件或这个目录下的全部，通配只认 `*`、`?` 和跨目录的 `**`，`[ ]` 按字面；绝对路径、`..`、空值、换行以退出码 2 拒绝）。代提交只提交归属内的改动；归属外的留在 worktree，列在 `commit.unowned`，其中基线里就有、被改动或删除的已跟踪文件另列在 `commit.unowned_tracked`（越界改动）。不传 `--owns` 时与旧行为一致，除被 `.gitignore` 忽略的以外全部提交，`commit.owns_filtered` 为 `false`。
  - 提交前拦截（有一项被拦，整次不提交，清单和原因在 `commit.blocked`）：新增文件的名字像密钥（`.env`、`.env.*`、`*.env`、`*.pem`、`*.key`、`id_rsa` 等，`.ssh/`、`.aws/`、`.gnupg/` 下的文件；`*.pub`、`*.example`、`*.sample` 等不算；只看文件名，不看内容）、单个文件超过大小阈值（默认 10MB，环境变量 `HQ_COMMIT_MAX_MB` 可调，`0` 为不限）、嵌套仓库或子模块指针有变化。主会话核对后用 `commit --id <id> --allow <路径>` 点名放行。
  - 测试 20 项（改前 19 项失败；“`.env.example`、`*.pub` 和已跟踪文件的修改不拦”是守护）。覆盖：`.env`、私钥、40MB 产物、临时报告进分支（C-04 原例）、被拦清单、放行重试、归属内外、越界改动单列、归属内的密钥、阈值（自定义、默认、`0`）、各种归属写法、改名、非法 `--owns`。
- **原因/假设**：C-04†（已复现）、AG-18：代提交范围只受 `.gitignore` 约束，`.env`、私钥、40MB 产物、临时报告都进了任务分支，`status` 里看不出来。假设：传了 `--owns` 的任务分支上只有归属内的文件；密钥类文件和大文件不会被悄悄提交。
- **验收指标**：`SKILL.md` 接线（派发时传 `--owns`）后，W 任务分支上的归属外文件数为 0。
- **验收判定**：不适用：运行记录里没有分支文件清单；由 `tests/test_cli_worker_boundary.sh` 的固定回归把关，接线后复盘人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### W 通道 `--env-file`：按数据逐行解析，变量只进 CLI 进程（F5）
- **改动**（`skills/hq/scripts/cli-worker.sh`；`runtimes.md` W 节；`backends/README.md`；`README.md`、`README.zh-CN.md` W 通道参数表；`tests/test_cli_worker_boundary.sh` 的 F5 段）：
  - env 文件不再 `source`：用 python 逐行解析 `KEY=VALUE`（`#` 开头的行和空行跳过，可带 `export` 前缀，值两端成对的引号去一层，双引号里的 `\\`、`\"`、`\$`、`` \` `` 去转义），不执行命令、不展开 `$` 和反引号；值里有 `$`、反引号或“ #”时在 `notes` 里提醒按字面传递（不含值）。有不是 `KEY=VALUE` 的行或变量名不合法时，`start` 以退出码 2 拒绝并只报行号。
  - 变量经内部入口 `__envexec` 只并入 CLI 进程的环境：`run.sh` 自己的变量、之后的代提交（如 `GIT_AUTHOR_NAME`）都不受影响。
  - 测试 9 项（改前 8 项失败；“值不写进 cmd、log 和 start 输出”是守护）。覆盖：env 文件里的命令被执行、`$` 被改写、命令替换、与脚本内部变量同名（`commit`、`ec`、`d`、`wt`、`brief`）、变量漏进代提交、非法行、非法键名、字面提醒。
- **原因/假设**：AG-18、C-02：`run.sh` 用 `set -a; . "$envf"` 读 env 文件，值里有 `$` 被改写（密钥被截断），与 `run.sh` 内部变量同名会改掉脚本行为（如 `commit=0` 关掉代提交），文件里的命令会被执行。假设：按数据解析后，密钥按字面到达 CLI，env 文件不再能改变 cli-worker 的行为。
- **验收指标**：无（正确性修复，没有可观测的运行指标）。
- **验收判定**：不适用：运行记录里没有相应字段；由 `tests/test_cli_worker_boundary.sh` 的固定回归把关。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### W 通道无沙箱后端：默认拒绝，用户按项目授权后放行；主工作区按内容核对（F6，按主人 2026-12-15 裁决 2 实现）
- **改动**（`skills/hq/scripts/cli-worker.sh`；7 个 `skills/hq/scripts/backends/*.sh` 各加 `be_isolation`；`backends/README.md`；`runtimes.md` W 节；`skills/hq/references/hosts/generic.md`、`kimi.md`、`opencode.md`；`README.md`、`README.zh-CN.md`；`tests/test_cli_worker_boundary.sh` 的 F6 段；`tests/test_cli_worker.sh` 第 8 节前先按项目授权 opencode、cursor、kimi）：
  - 每个后端用 `be_isolation` 声明自己在所请求档位下**实际**能做到的隔离（档位 + 说明）：codex、dsh、antigravity、claude 四个照请求的档位；opencode、cursor、kimi 的 `workspace-write` 实际是 `danger-full-access`。没有声明的后端按无沙箱处理。
  - `start` 先核对：实际权限比请求的宽、本项目又没有授权记录时，以退出码 2 拒绝、什么都不建，输出实际权限、授权命令和 `--sandbox` 该档位下有隔离的后端。新旧配置走同一条路：以前就在用这些后端的项目，首次再用到时同样先看到实际权限、由用户决定（裁决 2：不静默放行，也不一律拒绝）。
  - 授权：用户同意后，主会话运行一次 `cli-worker.sh allow-unsandboxed --cli <cli> [--sandbox <档位>]`（档位默认 `workspace-write`）。记录按项目保存在主仓库自己的 git 配置里：`git config --local hq-unsandboxed.<cli>.<档位>`，值是“授权时间 实际权限”；不随仓库提交，同一仓库的所有 worktree 共用，不同项目互不继承，全局 git 配置里的同名项不算；后端的实际权限比记录里的更宽时要重新授权。查看：`git config --local --get-regexp '^hq-unsandboxed\.'`；撤销：`cli-worker.sh revoke-unsandboxed --cli <cli> [--sandbox <档位>]`。授权只对被授权的后端和档位有效；对有沙箱的后端运行 `allow-unsandboxed` 不写记录。
  - `start` 的输出和 `status` 都带 `sandbox`（`requested`、`actual`、`enforced`、`authorized_at`）。实际权限是 `danger-full-access` 的 worker 启动前给主工作区拍快照（HEAD、暂存内容和每个脏路径的内容指纹），结束后 `status` 的 `main_workspace` 报告运行期间主工作区有没有变：按内容比较，本来就脏的文件被再改一次也看得出来。
  - 测试 26 项（改前 20 项失败；没失败的 6 项是守护：只读档不需要授权、明确请求 `danger-full-access` 不需要授权、有沙箱的 worker 不核对主工作区、参数错误）。`tests/test_cli_worker.sh` 原有 105 项不变，只在第 8 节前加 3 行授权（改前这 3 行失败）。覆盖：三个无沙箱后端默认拒绝且什么都不建、拒绝信息、授权后放行、主工作区被改（含已脏文件再改）与没被改、有沙箱的后端不核对主工作区、授权范围（后端、项目、全局配置、实际权限变宽）、撤销、参数错误、每个后端对三个档位的声明及取值、未声明的后端按无沙箱处理。
- **原因/假设**：CX-15、AG-24：opencode、cursor、kimi 在 `workspace-write` 档位下实际是全权限，违反后端约定“做不到就更保守或拒绝”；旧文档只要求“派发前后检查主工作区 `git status`”，已脏文件再被改时看不出来。定稿第五节明确不做“对无隔离后端只加一个状态位”。假设：没有用户按项目明确同意，无沙箱 worker 不会启动；授权过的项目里，主工作区被越界改动时能被发现。
- **验收指标**：W 通道里实际权限比请求宽、且本项目没有授权记录的启动次数为 0；`main_workspace.changed` 为真的任务都在汇报里核对过。
- **验收判定**：不适用：运行记录里没有沙箱档位和主工作区核对的字段；由 `tests/test_cli_worker_boundary.sh` 的固定回归把关，复盘时人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 运行记录保存：禁推时远程零写入，推送失败不改保存方式（F12 的脚本部分）
- **改动**（`skills/hq/scripts/runs-persist.sh`；`tests/test_runs_persist.sh`；`skills/hq/references/metrics-schema.md`“保存进仓库与脱敏导出”的“保存”一条；`README.md`、`README.zh-CN.md`“常用命令”表加一行）：
  - `save branch`、`save commit` 新增 `--no-push`；环境变量 `HQ_NO_PUSH` 非空且不是 `0`/`false`/`no` 时同样禁推。禁推时 `save branch` 只更新本地分支 `hq/runs`、不调用 `git push`，输出 `SAVED … pushed=no reason=no-push`，退出码 0（没有远程时也一样）；`save commit` 本来就不推送，输出同样带 `reason=no-push`。`fetch` 只读远程，不受影响。
  - 推送失败（退出码仍是 3）：输出加 `saved_local=yes`，stderr 写明记录已在本地分支、可稍后重试 `save branch`、保存方式不变，不要因此改 PLAYBOOK 的 `runs_persist`，要改或本批改用 `save commit` 先问用户；用法说明去掉“可改用 commit 模式”。
  - 测试新增 17 个断言（改前 12 个失败）：禁推时远程的 ref 和对象文件都不变（`--no-push`、`HQ_NO_PUSH=1`、没有远程三种情况）、本地分支是最新记录、`HQ_NO_PUSH=0` 照常推送、`save commit --no-push`、推送失败的输出与提示、用法说明；旧用例 6 只是不再把 stderr 打到测试输出。
  - `SKILL.md` 第 157、325 行和 README“推不上 `hq/runs` 时自动降级到这里”的接线见本段最后一条。
- **原因/假设**：CX-04：`/hq --stop --no-push` 要求只做本地提交，`runs_persist: branch` 的收尾保存却照常推送；A-26：推送失败一次就把 PLAYBOOK 永久改成 commit 模式，运行记录进主干历史且不问用户。假设：脚本层有了禁推开关并在失败时明说“保存方式不变”，`SKILL.md` 接线后，禁推的收尾不再有远端写入，推送失败不再悄悄改策略。
- **验收指标**：`SKILL.md` 接线后，带 `--no-push` 收口的运行在远端 `hq/runs` 上没有新提交；PLAYBOOK 的 `runs_persist` 不再因推送失败被改。
- **验收判定**：不适用：运行记录里没有“收尾是否禁推”“远端写入次数”“保存方式是否变更”的字段；行为由 `tests/test_runs_persist.sh` 的固定回归把关，接线后复盘人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### `metrics.py --check-run` 改为只读；起始版本在开工时由 `--start-run` 写，补写走显式的 `--fill-version`
- **改动**（`skills/hq/scripts/metrics.py`；`skills/hq/references/metrics-schema.md` 的 run 记录说明、版本字段两行、“汇总口径”首段、“记录检查”一节；新增 `tests/test_metrics_record_guard.py` 的 `CheckRunReadOnlyTest`、`FillVersionTest`、`StartRunTest`，改 `tests/test_metrics_review_rounds.py` 两个用例）：
  - `--check-run` 不再写任何文件。v0.24.6 加的“版本缺失就按已安装版本写进 run 行”取消；两个版本字段互不回填。
  - 版本判定：`plugin_version_at_start`、`plugin_version` 都缺失或解析不出时报“版本未知”（退出码 1），提示里给出当前已安装版本和显式补写的命令；只有一个解析得出时通过，只提醒（报告按解析得出的那个归组，与读取侧原有口径一致）。
  - 报告总览单列“版本未知的 run”（JSON `overview.runs_without_version`）；它们本来就不进 `--since-version`/`--before-version` 和验收判定的版本切分。
  - 新增 `metrics.py <记录目录> --start-run <run_id>`：一批开始时调用，在 `<目录>/<run_id>.jsonl` 写下 run 行的开头（`started_at`、`plugin_version_at_start` = 当时已安装的版本）。这个 run 已有任何记录、找不到已安装版本、`run_id` 不能当文件名时拒绝写入。这是脚本唯一自己取“已安装版本”的地方。
  - 新增 `--check-run <run_id> --fill-version <版本>`：显式补写，版本由调用方给出。已有合法版本的字段不改；与 run 行已记的版本矛盾时不补并说明（要补的起始版本晚于已记的 `plugin_version`，或要补的 `plugin_version` 早于已记的起始版本）；同一个 run 有多条 run 行时不补。只重写 run 行这一行，其余各行逐字节保留；写同目录临时文件后 `os.replace` 原子替换，读取之后文件被追加过就放弃、原文件不动。
  - `--start-run`、`--task-ids` 接进主流程见本段最后一条；接线之前开工的批次没有起始版本，`--check-run` 会报“版本未知”，确知版本时补一次 `--fill-version`。
- **原因/假设**：三方交叉评审（2026-12-15）C1，来源 AG-04、CX-20、A-01、A-15。对本仓库 5 个真实运行（全部是 v0.10.6）各跑一次 `--check-run`，其中 2 个只有 `plugin_version`、没有起始版本的 run 被写成 `plugin_version_at_start=0.24.6`，按版本分组从 `0.10.6 × 5` 变成 `0.10.6 × 3 + 0.24.6 × 2`，6 条待验证条目的判定从“样本不足”一起翻成“未达到”（质量护栏“返工率 0% → 14%”）。写入方式是读全文后以 `"w"` 重开：截断后中断会留下 0 字节文件，读写之间别的会话追加的行会丢，非 UTF-8 的行被按替换字符重编码。假设：校验只读之后，复查旧运行不再改变被测对象；起始版本只在开工那一刻取，事后不猜，版本切分才可信。
- **验收指标**：上述反例全部转为预期结果并收进回归测试（校验前后文件哈希一致、按版本分组不变、判定不翻转；写入失败或写入期间被追加时原文件不动；非 UTF-8 行逐字节保留），全量测试通过。运行期：下次复盘的 3f 里不再出现“旧运行被归到当前版本”，总览的“版本未知的 run”能对上实际缺版本的批次。
- **验收判定**：不适用：这条改的是校验是否改写文件，由固定回归测试判定（`tests/test_metrics_record_guard.py`）；运行期要看的“有没有旧运行被改记版本”在 `metrics.py` 的 JSON 报告里没有可取的数值（`runs_without_version` 是列表，判定语法取不到“0 个”）。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 运行记录完整性：缺、多、未核对分列；记录异常的批次降级显示，“达到”要有站得住的依据
- **改动**（`skills/hq/scripts/metrics.py` 的 `record_check`、`efficiency`、`signals`、`eval_expr`、`build`、`render_md`、`check_run`；`skills/hq/references/metrics-schema.md` 的“汇总口径”总览一条、“CHANGELOG 验收判定”、“记录检查”；`tests/test_metrics_record_guard.py` 的 `RecordCountTest`）：
  - 报告把每个 run 实际记录的 task 行与 run 行 `tasks` 双向比较：总览表由“缺记录任务数”一列变成“缺记录 / 多记录 / 未核对”三列（JSON `overview.missing_task_records` 口径不变，新增 `extra_task_records`、`unknown_task_records`、`checked_task_records`、`runs_with_record_issues`）。没有 run 行或 run 行没写 `tasks` 的 run，它的 task 行算“未核对”，不当作齐全。每个 run 的明细在 `efficiency[*]`：`declared_tasks`、`extra_records`、`unknown_records`、`record_basis`、`record_issues`。
  - 记录异常的 run（缺、多，或有被隔离的行）降级显示：效率表任务数写“4（应有 6）”，加速比和上限后标“（记录异常）”，备注写“比率不用于校准”；耗时覆盖率 `actual_cov` 的分母改为“已记录”和“应有”中较大者；该 run 不出加速比偏低和分片类信号，改出一条“记录异常……不用于校准，先改正记录”。JSON 里的数值照常给，由 `record_issues` 标明。
  - 验收判定：数值满足、样本也够，但（a）读的是由关键字段算出的比率而该字段在取值对象里覆盖率 < 50%（`verify_rate`→`verify_evidence`，`rework_rate`→`review_outcome`，`major_issues`、`avg_issues_*`、`escaped_*`→`issues`；与质量门槛表写“数据不足”同一条规则），或（b）参与计算的 run 里有记录异常的，这条判定改为“样本不足”，原因写进新增的 `note`。“未达到”不受影响。`by_version`、`by_flag`、`by_verify_level` 各行新增 `key_coverage`。读 `missing_task_records`/`extra_task_records` 时样本 n 取 `checked_task_records`（比较所覆盖的行数）。
  - `--check-run` 新增 `--task-ids <编号,…|@文件>`：给出这批应有的任务编号（来自台账或派发计划），按编号比，缺、多、无法核对（没有 `task_id` 的行）各列一条问题；没给清单时提醒“只按条数核对，run 行的 tasks 是自报数”。JSON 结果新增 `records`、`quarantined`。
  - “一次通过率”等所有指标的计算口径不变。
- **原因/假设**：三方交叉评审（2026-12-15）C2，来源 CX-21、CX-32、AG-08、A-16。声明 10 条实有 16 条时“缺记录任务数”是 0，v0.24.6 那条 `overview.missing_task_records <= 0` 被判“达到”；实有 5 条、声明分别为 6/5/4 时 `--check-run` 是拒/过/拒，`--check-changelog` 却是未达到/达到/达到。本仓库 `20261127-1520-trim` 台账 6 项只记了 4 条，耗时覆盖率仍是 100%，加速比 0.88 照常显示（按台账试补两条后是 1.47，这是敏感性试算，不是实绩）。5 条只有 `verify_level` 的任务让 `by_verify_level[key=code].escaped_major <= 0` 判“达到”，同一行的 `cov_issues` 是 0。run 行的 `tasks` 是收尾时自报的数，把它改成实有行数检查就过。假设：计数双向比、异常批次不进校准、没有观测就不判达到之后，错误的肯定结论会变成“样本不足”并带原因；不会因此多出错误的“未达到”。
- **验收指标**：上述反例全部转为预期结果并收进回归测试（声明 6 实 4、声明 10 实 16 都不判“达到”；零覆盖不判“达到”；缺行的批次不再显示完整覆盖率、不出加速比信号；改小 `tasks` 后按清单仍能查出缺的编号），全量测试通过。运行期：下次复盘里判为“达到”的条目，其数据范围内没有记录异常的 run。
- **验收判定**：不适用：改的是判定逻辑本身，由固定回归测试判定；`overview.missing_task_records`、`extra_task_records` 反映的是记录是否齐全，不是这条改动是否有效（记录不齐时它们“未达到”，不该据此撤回本条）。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 记录读取：残缺行、第二条 run 行和过期副本不再覆盖原记录，隔离并提示；不同项目的同名 run 分开
- **改动**（`skills/hq/scripts/metrics.py` 的 `load`、新增 `_settle` 等，`build`、`render_md`、`check_run`、`anonymize`；`skills/hq/references/metrics-schema.md` 的“通用规则”、`followups` 字段说明、“汇总口径”、“记录检查”、脱敏导出；`tests/test_metrics_record_guard.py` 的 `RecordMergeTest`）：
  - 同一条记录（task 按 run+`task_id`，run 行按 run，merge 按 run+`batch_id`+`group_seq`）读到多次时不再“后读覆盖先读”，也不把几行的字段拼成一条：内容相同算一条；同一文件里后一行保留了前一行所有有值的字段（`null`、空串、空列表不算有值，`false` 和 0 算）是完整修订，用后一行；丢了或清空了已有值的是残缺行，隔离，仍用前一行。
  - 不同文件之间没有先后：一份只比另一份多内容（`null` 填上了值、列表末尾追加、列表项多了字段，如回填 `fixed_in`）用内容多的；一份文件自己的历史里已有另一份那一版的用它；其余是冲突，保留先读到的（`/hq-retro` 的命令把 `.hq/runs` 排在最前），另一份隔离；冲突双方只有一份完整时保留完整的。
  - 被隔离的行不计入统计，在总览、JSON `overview.quarantined_records` 和顶层 `quarantine`（`run_id`、`type`、`task_id`、`kind`、文件、行号、涉及字段）里逐条列出；所在 run 按“记录异常”处理；`--check-run` 把它们列为问题（退出码 1）。脱敏导出只带每条的 `kind`、`type`。
  - run 按项目和 `run_id` 一起区分：一个文件里某个 run 的项目取 run 行的 `project`（没有时取第一条带 `project` 的 task 行）；同一 `run_id` 出现在两个项目的文件里时算两个 run，写作 `<项目>/<run_id>`，总览提示重名（`overview.run_id_collisions`），`--project` 在这之后筛选；`--check-run` 遇到重名要求加 `--project`。`metrics.py` 不加默认的项目筛选。
  - 复盘命令（`skills/hq-retro/SKILL.md`，主会话合稿时改）：第 1 步读 `~/.claude/hq/runs` 时加 `--project <本项目名>`（取本项目 `.hq/runs` 里 run 行的 `project`），本项目的 run 行都没写 `project` 时不读这个目录；复盘清单第 6 项、数据概览写进缺/多/未核对、隔离的记录、版本未知、同名 run；第 3 步判定表“样本不足”补“或判定依据里写明数据不足、记录异常”。`README.md`、`README.zh-CN.md` 的指标命令表补 `--check-run … --task-ids`、`--start-run`、`--fill-version` 三行。
  - 没做的部分：更新记录的“记录命令”（写完整修订、带修订号）属于第 1 波 S4。
- **原因/假设**：三方交叉评审（2026-12-15）C6，来源 A-04、A-20、A-02、CX-23、AG-22、A-14。给同一任务追加一条只含变化字段的行，整条旧记录被替换，漂移率、返工率、major 数从 0.5/0.5/1 归零，`--check-run` 照样通过。同一运行先写开始行、收尾再追加一行时只认后一行，起始版本、开始时间、项目全丢，`--project` 筛出 0 批。按 `/hq-retro` 的目录顺序读，后读的旧副本盖掉项目里更正过的记录（返工率 1.0 → 0.0，用户问题 2 → 0）。另一个项目有同名 `run_id` 和 `task_id` 时，筛本项目得到 0 批。假设：记录只在有依据时才被替换，其余情况留下原记录并说清楚哪一行有问题，统计不再被静默改写。
- **验收指标**：上述反例全部转为预期结果并收进回归测试（残缺行不改变原记录且 `--check-run` 不通过；两条 run 行保留第一条并提示；过期副本不盖掉更正；追加的完整修订和只增不改的副本与读取顺序无关；同名 run 不串项目），全量测试通过。运行期：下次复盘时总览里“隔离的记录”能对上实际的残缺行和过期副本，改正后归零。
- **验收判定**：不适用：隔离条数反映的是记录写得对不对，不是这条改动是否有效（有残缺行时 `overview.quarantined_records <= 0` 会判“未达到”，不该据此撤回本条）；由固定回归测试判定。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 资源检测：macOS 改用内核内存压力级别作主判据，逐项输出限制项（D1）
- **改动**（`skills/hq/scripts/resources.sh`；`tests/test_resources.sh`）：
  - macOS 分支读内核内存压力级别 `kern.memorystatus_vm_pressure_level`（1 正常、2 警告、4 严重）：2 记 YELLOW、4 记 RED，其他取值或读不到记 UNKNOWN（最多 1 个槽位）。不再用“交换区已用 ÷ 总量 > 50%”判 RED：交换区占比照常输出，标为只作参考、不参与判定。Linux 判据不变（固定交换分区占用过半仍是 RED，不读压力级别）。
  - 内存底线不放宽：仍先预留 15%（至少 1024MB）再按每任务内存算槽位，可用低于 25% 为 YELLOW、低于 10% 为 RED；macOS 的可用内存仍按 `vm_stat` 页统计估算（偏保守），没有改用内核的 `kern.memorystatus_level`（那会把本机从 23% 抬到 46% 左右，等于放宽底线）。
  - 输出新增 `limits`（memory、mem_pressure（仅 macOS）、swap、cpu、disk、cap 每项的 `level`、`slots`、`trust`）、`limited_by`（把槽位压到当前值的项）、`mem_pressure_level`、`swap_used_mb`（供比较前后两次读数判断交换区是否持续上涨）；原有字段和含义不变，`reason` 在 macOS 上不再出现“大量使用交换区”，压力级别为 2/4 时出现“内存压力警告/严重”。新增模拟变量 `HQ_FAKE_MEM_PRESSURE`，`HQ_FAKE_UNREADABLE` 支持 `mem_pressure`。
  - 测试新增 25 项检查（改前 23 项失败），改 3 处旧用例：C-08 的模拟机器（16G、75% 可用、交换区 59%、压力正常）不再 RED；AG-03 评审机回放（14 核、可用 20%、交换区 90%、压力 2）重任务 YELLOW/0（只受内存限制）、轻任务 YELLOW/1；压力 2、4、读不到、未知取值；压力正常时内存 <10%、<25% 照旧；Linux 交换区过半仍 RED 且不读压力级别；各限制项的输出（含 GREEN 但 0 槽时指出受限的是内存）。原用例“RED by swap >50%”固定为 Linux（它在 macOS 上断言的正是这个缺陷）；基线读数固定压力正常，避免在 macOS 上跑测试时受本机真实压力影响（不固定时，本机压力为 2 会让 3 个 GREEN 用例变 YELLOW）；真实运行用例改为同时检查新字段。
- **原因/假设**：macOS 按需创建 1GB 交换文件，用过 1GB 以上占比就会过半，`swap_used_pct > 50 → RED` 让开发机常年 RED/0 槽（AG-03、C-08：评审机实测 RED/0，而内核压力级别只是 2；台账靠用户口头豁免）。假设：改判据后 macOS 不再因交换区占比被判 RED；重任务仍受真实可用内存约束（Codex 的公式对照：本机重任务仍是 0 槽，轻任务 0→1；本次实现在 2026-12-15 本机实跑结果相同），不以放宽资源换并发。
- **验收指标**：macOS 本机运行的资源基线里，`limited_by` 不再出现 `swap`，`reason` 不再出现“大量使用交换区”；`throttle_events` 不因此上升。
- **验收判定**：不适用：`metrics.py` 的报告没有资源等级和受限项的字段；行为由 `tests/test_resources.sh` 的固定回归把关，复盘时人工核对台账“资源基线”和 `throttle_events`。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

### 接线（优先 5 组）：主流程和相关文档改用优先 5 组各条的新行为
- **改动**（`skills/hq/SKILL.md`；`PROMPT.md`；`skills/hq/references/handoff-template.md`、`references/stages/common.md`；`skills/hq-plan/SKILL.md`；`skills/hq-launch/SKILL.md`；`skills/hq/scripts/doc-check.py` 的缺 `paid` 报错；`tests/test_doc_check.py`；`README.md`、`README.zh-CN.md`“保存运行记录”表）：
  - `SKILL.md`（70468 → 73948 字节，388 → 389 行；main 上是 70211 字节）。先删被替代的旧说法再写新的，不搬章节、不拆文件：
    - 按计划执行（E）：依赖纳入本批时不纳入 `dropped`；拆出的子任务（`B-003a`）只记台账、不写进清单（清单的编号规则也不收这种写法），拆开的任务等子任务全部完成才回写 `done`；回写后的 `backlog-check.py` 同样带 `--prd`。
    - `/hq --sync`（A）：`git fetch` → **合并前** `federated-locks.py audit`（分支模式 `--target/--candidate`，直推模式 `--range`）→ 审核 → 合入；审计通过前不 `merge`、不 `pull`；卡片只是声明，`未提供` 或互相矛盾的栏按没有证据处理。替换原来的“`git fetch/pull` → 对 `git diff --name-only` 审计”。
    - `/hq --report`、`/hq --stop` 的卡片（A）：同步卡片 `--base` 改为推送前终检的目标旧提交（不是派发基线），补 `--cleanup`、`--risks`；释放卡补 `--remote-status`。
    - `/hq --stop` 第 3 步（A）：外部会话直推目标分支只限 `DONE`，且要在变基后做写界终检（`git status --short` 无输出、`audit --target origin/<目标分支> --candidate HEAD` 零越界）；`PARTIAL`、终检做不了或反复推不上时改推 `hq/<会话ID>`。
    - `/hq --stop` 第 4 步、第 9 步保存（F12）：带 `--no-push` 收口时用 `save branch --no-push`；`save branch` 退出码 3 时记录已在本地分支，保存方式不变，要改成 `commit` 先问用户。删掉原来的“改用 `save commit` 并把 PLAYBOOK 改成 `runs_persist: commit`”。
    - 第 1 步（F、C）：W 通道写明无沙箱后端默认拒绝、问过用户后 `allow-unsandboxed`；生成 `run_id` 后运行 `metrics.py --start-run`。
    - 第 5 步（D1）：受限项看 `limited_by`/`limits`；macOS 按内核内存压力级别判，交换区占比只作参考；“交换区持续上涨”比较前后两次的 `swap_used_mb`。
    - 第 6 步（F3）：W 任务 `start` 用 `--owns` 传归属文件。
    - 第 8 步（B、F）：`delivered` 为真只表示收到完整的完成声明；W 的 `commit_failed`/`commit_blocked` 不算交付，处理后 `commit --id` 重试，worktree 不清理；查漂移用主仓库里的提交区间，不进 worker 的 worktree 跑裸 git，W 另看 `commit.unowned_tracked`、`worker_commits` 和 `main_workspace`；分片校验失败时按 `locate` 的 `next` 回退并在保留组上重跑，替换原来的“只回退或修复那一片”。未做 S1 的统一门禁。
    - 第 9 步（C）：`--check-run` 加 `--task-ids <本批应有的任务编号>`，写明它只读、不把 `tasks` 改成实有行数凑数；更新记录写完整行；版本字段由 `--start-run` 写起始版本、确知版本才 `--fill-version`（删掉“`--check-run` 按已安装版本补写”）；写进 `~/.claude/hq/runs/` 的行都带 `project`。
    - PLAYBOOK `worker_clis`（F6）：列在这里或 `assist` 里不等于授权无沙箱运行。
  - 清单外：`PROMPT.md` 控并发一条把“大量用交换区”改为内存压力级别（macOS 不看交换区占比）；`handoff-template.md` 同步卡片的响应改为“fetch → 合并前审计 → 审核后合入”；`stages/common.md` 上线检查命令带 `--backlog`、`--prd`；`hq-plan/SKILL.md` 第 1 节“已有代码实现了部分需求”改为写 `implemented` 证据；README“保存运行记录”表的 `commit` 一行不再写“推不上时自动降级到这里”。
  - 旧检查表缺 `paid`：`hq-launch/SKILL.md` 的 c1 写明更新已有 `launch/checklist.md` 时先按 c1 的结论补上 `paid`；`doc-check.py launch` 在缺这一行时报“这份检查表没有 paid 这一行……在文件开头的元数据（两行 `---` 之间）补一行 `paid: yes` 或 `paid: no`，取 c1 侦察的结论”，取值写错时报错不变；退出码和判定不变。测试在 `test_paid_scope_must_be_declared` 里加断言（改前失败）。
- **原因/假设**：优先 5 组各条的脚本行为要靠主流程的文字触发：不接线时主会话不传 `--owns`、不读 `status.commit`、收尾不带 `--no-push`、推送失败仍改 PLAYBOOK、每批 `--check-run` 都报“版本未知”、`/hq --sync` 先 pull 再审计。假设：接线后这些行为在实际运行里生效；第四节待主人决定的问题一律按各条现有的默认做法写，不改脚本行为。
- **验收指标**：接线后的头 3 个批次：`--check-run` 不再报“版本未知”；`overview.missing_task_records`、`extra_task_records` 为 0；W 任务分支上没有归属外文件；没有因推送失败被改掉的 `runs_persist`。
- **验收判定**：不适用：本段还没有版本号，`since` 无从切分；W 分支文件和 `runs_persist` 变更也不在运行记录里。发版后可补 `overview.missing_task_records <= 0 since=<版本>`。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-15-cross-review.md`

## v0.24.6（2026-12-14）

### 外部任务包提示词：推送指令不再自相矛盾，生成后自检
- **改动**（`skills/hq/scripts/federated-locks.py` 的 `_build_prompt`“## 5. 提交与推送”；`tests/test_federated_locks.py`）：
  - 提交说明：标题遵守仓库自己的提交规范（如 Conventional Commits），正文写清改了什么、怎么验证的，正文末尾加一行 `HQ-Task: <branch>`；替换原来的“提交信息以 `[branch]` 开头”。
  - 非 direct 推送按 `target == br` 分流：相等时写 `git push origin HEAD:<br>`（远端还没有这个分支时就是新建；远端已有且领先时先 `git fetch origin <br> && git rebase FETCH_HEAD`），“只推 <br>，不要推送到 main 或任何默认分支”；不相等时保持原文，推送命令改为 `git push origin HEAD:<br>`。
  - `render-prompt` 生成每份提示词后自检（`push_contradictions`）：同一分支名既出现在推送指令（`git push origin …`、“推送到”“只推”）里，又出现在“不要/禁止/不得推送到”里，就报错退出（退出码 4），不输出提示词。任务说明里写了相反的推送要求同样会被拦下。
  - 测试新增 2 个用例：`target == br` 与 `target != br` 两种推送行、`HQ-Task` 行、自检函数对旧模板文本报矛盾、任务说明含矛盾指令时退出码 4。
- **原因/假设**：`target == br`（批次的 `branch` 就是 `hq/<id>`）时，旧模板生成“`git push origin hq/S1`……**不要推送到 hq/S1**”，执行端无所适从。pack-20261214-w24 的 10 个任务里有 7 个因此没推送（flag `template_push_contradiction`）。假设：分流后外部包不再漏推；自检能拦住以后模板或任务说明再引入的同类矛盾。
- **验收指标**：下一个 ≥5 包的 pack run 中 `template_push_contradiction` = 0、未推送的任务 = 0。
- **验收判定**：不适用：`metrics.py` 的 JSON 报告没有“某个 flag 出现 0 次”可取的值（没出现的 flag 不成行，判定只会是“样本不足”），也没有“任务是否已推送”的字段；复盘时人工核对该 pack run 的同步卡片和 `flags`。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-14.md`（在执行复盘的项目里，不在本仓库）

### 运行记录：冷审轮数进指标，返工率计入多轮审查，新增“严重度不降”信号
- **改动**（`skills/hq/references/metrics-schema.md` 的 task 字段表、“汇总口径”质量门槛和信号；`skills/hq/scripts/metrics.py`；新增 `tests/test_metrics_review_rounds.py`）：
  - 新增 task 可选字段 `review_rounds`（冷审轮数，整数）和 `severity_by_round`（每轮 C/H/M/L 计数，轮间用 `>`，如 `M2L5>M1L4`；没问题的轮写 `0`）。只写了后者时按它的轮数算轮数。
  - 返工率 = `review_outcome` 为 rework/failed，**或 `review_rounds` ≥ 2**（总体、每个 run、3f/3g/3h 分组同一口径）。第 2 节在“返工率”后加“≥3 轮任务数”列（JSON `multi_round_n`），表下写已审任务的 `review_rounds` 覆盖率（JSON `quality.*.review_rounds_coverage`，样本 n 为 `reviewed_n`）；数据里没有这两个字段时不出这一列，旧报告不变。字段覆盖率表加 `review_rounds`。
  - 新信号“严重度不降”：某任务连续 ≥3 轮冷审都有 Medium 及以上 → 第 7 节报出，提示按 `calibration.md` 失败规则换新会话做根因设计复审；熔断规则，`confidence` 固定 strong。JSON 另有 `review_divergence` 列表。
  - `--check-changelog` 的质量护栏：只有改动前后两边都记录了 `review_rounds` 时才把 ≥2 轮算作返工，避免“之前没记轮数”让之后显得变差而误判撤回。
  - 脱敏导出保留 `review_rounds`（数字）和规范化后的 `severity_by_round`（只剩字母与计数，格式不对写 null）。
- **原因/假设**：x-argus 复盘（2026-12-14，7 个 run / 96 个 task，v0.24.4）返工率 2.1%（2/96），原始行却有 21/96 个任务经过多轮审查，15 轮的任务在 runs 里零记录——多轮返工在指标里看不见，也就触发不了熔断。全仓返工审计里 23 个模块 ≥3 轮冷审，其中 1 个单计划 15 轮全 FAIL、R5–R15 每轮 1–3 个 Medium 不降（约 49 小时 / $602）。假设：轮数和每轮严重度入库后，发散型返工能在第 3 轮被信号看见、触发熔断；返工率会如实上升，这是口径修正，不是质量变差。
- **验收指标**：下次复盘 `review_rounds` 在已审任务上覆盖 ≥90%；返工率与按原始行重算的返工率相差 ≤2 个百分点（后者需要人工按原始行重算，机器判定只覆盖前者）。
- **验收判定**：`quality.overall.review_rounds_coverage >= 0.9 n>=10 since=0.24.6`
- **状态**：已撤回（2026-12-24 复盘：效果未达到，代码保留；review_rounds 覆盖 88%，目标 90%，n=78。只撤回效果声明，代码和字段保留）
- **复盘报告**：`.hq/retro/2026-12-14.md`（在执行复盘的项目里，不在本仓库）

### `metrics.py --check-run`：逐 run 校验记录口径，自动写入插件版本
- **改动**（`skills/hq/scripts/metrics.py`；`skills/hq/references/metrics-schema.md` 新增“记录检查”一节、run 字段表的版本字段；`skills/hq/SKILL.md` 第 9 步）：
  - 新增 `metrics.py <目录> --check-run <run_id> [--format json]`：枚举越界（`review_outcome`、`tier`、`issues.severity_max`、`capability_gaps[].kind` 等）、嵌套对象的未知键（如 `capability_gaps[].status`、`issues.<未知>`）、缺 run 行、损坏行、run 行 `tasks` 不等于实际 task 行数、`review_rounds`/`severity_by_round` 格式或轮数不符、`independent_review.major` > 0 而 `severity_max` 不是 major，任一出现就退出码 1 并逐条列出。顶层未知字段仍按 schema 忽略，不报错。关键字段覆盖率 < 50% 只提醒。
  - `plugin_version_at_start`/`plugin_version` 缺失或解析不出（如 `unknown`）时，脚本从已安装版本（`SKILL.md` 同目录的 `.hq-install.json`，没有时读 `.claude-plugin/plugin.json`）写进 run 行；这是 `metrics.py` 唯一会写文件的模式。
  - `SKILL.md` 第 9 步把“写完运行一次 `scripts/metrics.py` 确认损坏行数为 0……”替换为运行 `--check-run`（原句替换，不增行）；run 要点里的版本字段说明相应缩短。
- **原因/假设**：同一次复盘里 25/96 条 `review_outcome` 不在枚举内被算成“未审核”；3/3 条 `capability_gaps` 写成了 `status`；`plugin_version` 全缺失或为 `unknown`，21 条 CHANGELOG 待验证条目无法按版本判定；1 个 run 缺 run 行；1 个 run 行 `tasks=10` 实际 16；1 个任务 `severity_max=medium` 而独立审核 `major=3`。记录口径错误让验收与版本对比失效。假设：每批写完就机器校验、版本由脚本填写后，下次复盘的版本切分和待验证条目可以判定。
- **验收指标**：下次复盘 `plugin_version` 覆盖 100%、缺 run 行 0、待验证条目至少一半能给出“达到/未达到”的判定。版本覆盖率和缺 run 行在报告里是列表/分组（`by_version` 的 `unknown` 行、`overview.runs_without_run_record`），判定语法取不到“0 个”，需复盘人工核对；机器判定只覆盖 task 记录与 run 行 `tasks` 的一致性。
- **验收判定**：`overview.missing_task_records <= 0 since=0.24.6`
- **状态**：已撤回（2026-12-27 复盘：效果未达到，保留 --check-run 代码；since=0.24.6 仍存在 10 个未收口 run / 57 条未核对任务，待验证可判占比不足 50%）
- **复盘报告**：`.hq/retro/2026-12-14.md`（在执行复盘的项目里，不在本仓库）
- **复盘记录**：2026-12-24 待人工核对：6 个 run 没有收口，51 条任务补录，“缺 run 行为 0”目前不成立

### 失败规则：发散型返工换会话做根因设计复审；开放输入语言的验收标准
- **改动**（`skills/hq/calibration.md` 规则 5，校准表 0.5.7；`skills/hq/SKILL.md` 第 2 步“每个任务记录”一句、第 7 步“卡住”分诊）：
  - 规则 5 新增“发散型返工”：连续 2 轮冷审 FAIL，且新问题同类或落在上一轮新增规则的边界上 → 不升档、不在原会话续修，换新会话做根因设计复审（形式化问题空间、可收敛架构、生成器式验收），用户签字后再实现；修复轮只跑受影响面的校验。“严重度不降”信号同样按此处理。
  - 同一模块连续 2 包冷审只剩 Low 时不再开新包，Low 进模块待办、每波至多处理一次。
  - 第 2 步：防御“开放输入语言”（格式、命令、URL、权限路径等）的任务，验收标准须含白名单/结构性设计、生成语料上的召回率与误杀率阈值和明确的不支持范围。
  - 第 7 步“卡住”：在原有升档规则后加上述两条硬性规则的简述（不搬出 `SKILL.md`），细节在 `calibration.md`。
  - **`SKILL.md` 仍变长的原因**：行数不变（388 行），字节数 +620（约 1%）。已先删去重复/过时的表述（第 9 步原句被 `--check-run` 一句替换、版本字段说明缩短、去掉“不再只写在 notes 里”），剩下的增量是两条新的硬性规则（发散型返工熔断、只剩 Low 收口）和第 2 步的验收要求；按约束硬性规则必须留在 `SKILL.md`，不能只写在 `calibration.md`。
- **原因/假设**：x-argus 全仓返工审计（仓库计划与 git 历史）：23 个模块 ≥3 轮冷审，1 个发散（单计划 15 轮全 FAIL、R5–R15 每轮 1–3 个 Medium 不降、约 49 小时 / $602），5 个同类复发（PG 权限加固约 14 轮、search_path 劫持出现 3 次；URL 判定 9 轮）。升档、同会话续做都没有收敛；枚举式补丁对开放输入语言不收敛。假设：在第 2–3 轮截住发散型返工，换成结构性设计后轮数和花费下降；这条规则不降档、不减少审核，不以质量换钱。
- **验收指标**：之后的复盘中没有模块连续冷审 >5 轮而没有根因复审记录；同模块“只剩 Low 的连续包” ≤2。
- **验收判定**：不适用：运行记录按任务记，没有“模块”和“是否做过根因复审”的字段，判定语法也取不到“列表为空”；复盘时用 `review_divergence` 列表和台账“决策”区人工核对。
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-14.md`（在执行复盘的项目里，不在本仓库）

---

## v0.24.5（2026-12-13）

### 任务说明模板：code 级加异常路径断言
- **改动**（`skills/hq/references/brief-template.md`，“验证”一节和“交付格式”的 VERIFY 行）：
  - code 级保留原有要求（只跑受影响部分的测试、lint、类型检查），新增一条：改动涉及不完整响应（截断、超时、半包、解析失败）、取消或重试时，首次送审前至少补一条适用的定向断言（如截断响应的错误链不带可识别信息、取消后旧回调不再写入、终态后不再重试），并在 VERIFY 里写明断言位置、命令和实测结果；不涉及时写“不适用（原因）”。high 级“在 code 级基础上”，同样适用。
  - VERIFY 行加上“异常路径断言”的填写格式。
  - 不调整档位，不减少独立审核。
- **原因/假设**：最近 10 批 105 项任务漂移率 0%、一次通过率 60%、合并通过率 100%；code 级 52 项里有两个来源任务出现 major：`20261213-0040-preflight` 的 `s3-mail`（截断响应的错误链可能暴露可识别信息），`20261213-0144-boundaries` 的 `s4-client`（取消后旧回调仍写入、进入终态后继续重试）。两者都是常规测试没覆盖的异常路径，code 级要求里也没提。假设：首次送审前要求一条定向断言并贴实测结果，能在执行端就发现这类问题，同类 major 不再漏到审核和合并之后；代价是少量额外耗时，质量优先。
- **验收指标**：
  - 接下来至少 5 项适用任务（涉及不完整响应、取消或重试的 code/high 级任务）全部在 VERIFY 里给出定向断言和实测结果。**无法机器判定**：运行记录里没有“是否涉及这三类路径”和“是否给出定向断言”的字段，`verify_evidence` 是自由文本且脱敏导出只留有无，需复盘时人工核对这些任务的 VERIFY。
  - code 级同类 major 漏网为零。机器判定的是 code 级所有漏网 major（`escaped_major` 不区分问题类别），“同类”需人工对照 `found_issues` 的来源任务和审核原文确认。
  - 用户环节问题不增加：code 级 `escaped_user` 不高于改动前。判定语法只能和固定数值比较，不能和改动前的版本比，需复盘时用 `metrics.py` 分别按 `before=0.24.5` 和 `since=0.24.5` 出报告人工对比。
- **验收判定**：`by_verify_level[key=code].escaped_major <= 0 n>=5 since=0.24.5`
- **状态**：待验证
- **复盘报告**：`.hq/retro/2026-12-13.md`（在执行复盘的项目里，不在本仓库）
- **复盘记录**：2026-12-27 待人工核对：条件 2（`code` 级漏网 major=0, n=17）满足；条件 1 在 17 条 `code` 级 `verify_evidence` 中未见异常路径定向断言；条件 3 无 `<0.24.5` 版本 run 可比
- **复盘记录**：2026-12-29 样本不足：code.escaped_major=0（n=4，还差 1 条）
- **复盘记录**：2026-12-30 样本不足：code 级 7 条漏网 major 未知 + 40 条未归因 major；抽查 31 条非审核 code 级仅 2 条含关键词（均非定向断言实测格式）、84 条非审核 high 级 0/84 命中
- **复盘记录**：2026-12-30 待人工核对：x-wallet 20261229-0150-v1-batch n=4 → 5（新增 env2-linux-devbox），by_verify_level[key=code].escaped_major=0 达到；人工条件 2 满足、条件 1 未见定向断言（disc01 R89-8/R89-R2-1 涉及取消/超时路径）、条件 3 无 <0.24.5 run 对照
- **复盘记录**：2026-12-31 样本不足：r1k/B-125-hq 为第 3 项明确写明定向断言位置与实测结果的高风险任务（2 → 3 项，差 2 项）
- **复盘记录**：2026-12-31 待人工核对：Vaultia code 级 escaped_major=0（n=54）、escaped_user=0；已筛出 5 条适用候选（REL-117、sec-fix-storage、w0-fix-rel117、b15-verify-rel104-1-r3、b15-fix-rel104-1-r3），VERIFY 断言还没逐条核对
- **复盘记录**：2027-01-02 样本不足：`code` `escaped_major=0 (n=11)`，仍受 `b28-gap` 隔离阻塞

---

## v0.24.4（2026-12-12）

### README：每个参数、每种场景都给可复制的例子
- **改动**（`README.md`、`README.zh-CN.md` 同步）：
  - 命令速查表加“例子”一列，每个命令至少一条可直接复制的写法；补上原来没列出的 `--backlog` 的路径和任务编号写法、`--pack` 的 `--push`、`--sop`、`--fed` 的组合、`--lock`/`--sync`/`--unlock` 的触发方式、`--assist` 的 `off`、`--save-project` 和 `--assist-cli`/`--assist-env-file`、`/hq-retro --export`。
  - 新增“状态汇报与安全停机”：`/hq --report`、`--report final`、`/hq --stop` 及 `--push`、`--no-push`、`--now` 各对应一个场景。
  - 新增“按计划执行”：`/hq --backlog` 的 6 种写法。
  - 新增“阶段技能的参数”：7 个阶段技能的全部参数（含共用的 `--ask`、`--review-only`、`--rounds`、`--panel` 和可选角色），每个参数一个例子。
  - 授权配置：补上 `merge_default: hq`、`open_pr: never`，新增 16 个常见场景的 PLAYBOOK 写法（自动合入、预算、确认计划、并发、跨厂商 worker、CI、运行记录、分片、联邦模式等）。
  - 跨模型外部任务包：参数表（`N`、`--model`、`--push`、`--sop`、目标），一次完整流程（打包 → 发执行端 → 开工报备 → 同步卡片 → 撤销 → 交接），常驻联邦模式，终端重新生成提示词的命令。
  - W 通道：原来 `--cli codex|claude|…` 这种不能直接复制的写法换成真实命令，加全部参数表（含 `--base`、`--env-file`、`--label`、`--allow-dangerous`、`codex-rules`）和退出码。
  - 复盘与数据：新增“常用命令”，`metrics.py` 的每个参数和 `runs-persist.sh` 的三种用法各一个场景。
  - 辅助示例：Codex 写明可用的思考深度（含 `ultra`、`persistent`）；Antigravity 写明各模型族的思考深度，加不带后缀、用 effort 指定的完整例子。
  - `federated-sessions.md` 0.3：计划文件固定存到 `.hq/packs/<pack_id>/plan.json`，README 里重新生成提示词的命令才能直接复用。
- **原因/假设**：用户要求每个参数、每种场景都带例子，方便一键复制。原 README 的命令速查表没有例子；阶段技能 20 多个参数只出现在零散的示例里；PLAYBOOK 配置只有默认值，没有“想要 X 就写 Y”；W 通道的示例不能直接运行。假设：用户照 README 复制就能完成常见操作，不用再去翻技能文件。
- **验收指标**：README 站内链接全部有效（脚本核对 28 个，0 个失效）；新加的配置命令在临时 `HQ_HOME` 下实际执行通过；用户反馈或 issue 里“不知道参数怎么写”的问题减少。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.24.3（2026-12-12）

### Antigravity（agy）思考深度按模型族处理
- **改动**：
  - `backends/antigravity.sh`：不带后缀的模型名只传该模型族有的 `--effort`（新增 `agy_efforts`、`agy_fit_effort`）。hydrogen、neon 为 low–xhigh；carbon、claude-opus/sonnet 为 low–high。想要的档位没有时，取不高于它的最高一档（`max`→`xhigh`、carbon 上 `xhigh`→`high`），都更高时取最低一档（`none`→`low`），记入 notes。不认识的模型族原样传，由 agy 校验。
  - `hosts/antigravity.md` 7.2 新增各模型族的思考深度表并重写后端处理说明；补上新模型 `gemini-pro-orchestrator-argon`；`runtimes.md` 的 W 表同步。
  - `federated-sessions.md` 0.2 对照表拆成 Antigravity（选同名后缀的模型，carbon/Claude 最高 high，orchestrator 不能设）和只有思考等级开关的 Gemini 两行；`render-prompt` 包头提示同步。
  - 测试：`test_cli_worker.sh`、`test_federated_locks.py` 各补 agy 用例。
- **原因/假设**：2026-12-12 在 agy 1.5.30 上实测：
  - 不带后缀的名字配 `max`、`none`，以及 carbon、Claude 配 `xhigh`，都报 `has no "<档>" effort`、退出码 1。原文档说 `none`–`max` 都可用，后端原样传，worker 会直接失败。
  - 带后缀的名字配同名 `--effort` 可以，配不同的才冲突。
  - 原对照表“medium 及以上选 high”是 Gemini 思考等级开关的规则；Antigravity 按带后缀的模型选，hydrogen/neon 推荐 `xhigh` 时会被少选一档。
  
  假设：agy worker 不再因思考深度不被支持而失败，推荐的档位和实际用的一致。
- **验收指标**：`assist_unavailable` / FAILED 的 antigravity worker 里，没有因 `has no "<档>" effort` 失败的；notes 里的“改用”记录可追溯。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.24.2（2026-12-12）

### 修复：项目 PLAYBOOK 的模板默认思考深度盖住用户级设置
- **改动**：
  - `playbook-template.md` 里 codex 的 `effort` 改成占位符 `{T0: <low>, T1: <low>, T2: <medium>}`，视为没填，沿用用户级。
  - `assist-config.py` 读取项目 PLAYBOOK 时，旧模板原样留下的 `effort: {T0: low, T1: low, T2: medium}`（紧跟在占位符 `models` 行之后）视为没填，和旧模板的 `max_tier: T2` 同样处理。用户自己写的值照常优先。
  - `show` 的“来源”列：思考深度和模型来源不同时分开写（如“模型：用户级，思考深度：项目级”）。原来只按模型的来源显示，被项目级盖住的思考深度也标成“用户级”。
  - `check` / `show` 的覆盖提醒扩展到各 profile 的模型和思考深度（原来只提醒 `max_tier`）。
  - 测试：`test_assist_config.py` 新增 1 个用例。
- **原因/假设**：用 `/hq --assist codex … --assist-effort T0=medium,T1=high,T2=xhigh,… --save` 保存到用户级后，本项目实际生效的 T0–T2 思考深度仍是 low/low/medium：从模板生成的 PLAYBOOK 带着具体默认值，项目级又优先于用户级；`show` 还把它标成“用户级”，用户看不出来。假设：用户级保存后，在从模板生成、没改过的项目里一律按用户级生效。
- **验收指标**：在从模板（新、旧两版）生成的项目里，`assist-config.py show` 显示的思考深度和用户级一致；项目里有意设置的值仍然优先，且有覆盖提醒。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.24.1（2026-12-12）

### Codex 思考级别对齐实测结果
- **改动**：
  - `federated-locks.py`、`assist-config.py`、`metrics.py` 的思考级别列表统一为 9 个：`none`、`minimal`、`low`、`medium`、`high`、`xhigh`、`max`、`ultra`、`persistent`。原来三处各不相同：`federated-locks.py` 缺 `ultra` 和 `persistent`（计划里写了会被 `check-plan` 判为非法），`assist-config.py` 缺 `none` 和 `persistent`，`metrics.py` 缺 `ultra` 和 `persistent`（脱敏导出时被改写成 `other`）。
  - `render-prompt` 包头提示：推荐 `ultra` / `persistent` 时注明它们是 Codex 客户端模式，并提醒先确认模型目录列出了它；执行端不是 Codex 时按 `max` 设置。
  - `hosts/codex.md` 第 6 条写入实测结论，T4 行下补一句派活只用 `low`–`xhigh`；`federated-sessions.md` 0.2 对照表的 Codex 行补充两个客户端模式，并加一行“非 Codex 执行端按 `max`”。
  - 测试：`test_federated_locks.py`、`test_assist_config.py` 各新增 1 个用例。
- **原因/假设**：2026-12-12 在 codex-cli 0.177.3 上核实（程序里的枚举、模型目录、`codex exec` 逐级实测）：
  - 客户端认 9 个值，乱写的值会被服务端拒绝；
  - 服务端推理档位只有 `none`–`max` 7 个，每个模型只接受一部分（gpt-6.3-astra 拒绝 `none` 和 `minimal`）；
  - `ultra`（最高推理 + 自动分派子任务）和 `persistent`（长任务持续工作，需 0.177.0 以上）是客户端模式，不是更高的推理档位；
  - 客户端不按模型目录拦截，目录没列的模型用这两个也能跑，但效果没有保证。
  
  假设：插件按模型目录推荐级别以后，不会再出现合法级别被校验拒绝、或在脱敏导出时变成 `other` 的情况。
- **验收指标**：计划里写 `ultra` / `persistent` 时 `check-plan` 通过；`assist-config.py check` 只接受模型目录列出的级别；`metrics.py --export-anon` 保留这两个值。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.24.0（2026-12-12）

### `/hq --pack` 启动提示词改为脚本生成、模型中立
- **改动**：
  - `skills/hq/scripts/federated-locks.py` 新增 `render-prompt`。它按固定模板生成外部任务包的启动提示词，HQ 只写任务说明（批次的 `brief` 文件）。模板的特点：
    - 不含任何模型名、厂商名、思考深度设置方法，也不含宿主专有的工具名或命令写法；
    - 按能力而不是按厂商适配环境：先确认能读写仓库、能运行 shell 和 git，做不到就输出释放锁报备（blocked）；共用的本地仓库开 worktree，专属副本就在原地建分支；git 写操作被沙箱拒绝时请用户批准，不绕过；平台只允许推到它指定的分支时推到那里，并如实回报分支名；
    - 用时用 `date -u` 自己计算，`执行模型` 由执行端如实填写；
    - 禁止修改清单从计划和锁表（活跃锁、预留包）算出；
    - 任务说明的标题降级，挂到提示词的“任务说明”一节下面。
    
    推荐的模型、思考深度和该执行端的设置方法只写在包头。`render-prompt` 还会检查任务说明里的模型/厂商名、宿主专有写法、思考深度设置，有警告时给出 `warnings`，加 `--strict` 时退出码 3。支持 `--out-dir` 落盘、`--push direct`、`--parallel`。
  - `federated-sessions.md`：0.2 的对照表改为只用于包头；0.3 的流程加入写任务说明和 `render-prompt`；0.4 改为“不要手写，用 `render-prompt`”，并写明模板保证的内容；SOP 第 1 步补上专属副本和沙箱拒绝两种情况，第 8 步去掉 `/hq --report`；3.0 第 3 条去掉“思考深度对照表”和 `/hq --report`；0.6 规定 `执行模型` 写 `unknown` 视同没写；第 5 节接口表和计划 JSON 字段同步。`brief-template.md`、`SKILL.md`、两份 README 同步；`.claude/skills/` 同步。
  - 测试：`tests/test_federated_locks.py` 新增 3 个用例，覆盖整段提示词不含模型/宿主专有写法、必需段落齐全、禁止修改清单、标题降级（代码块不动）、包头设置方法、对任务说明报警与 `--strict`、锁表写界、`direct` 推送、`--out-dir` 和参数校验。
- **原因/假设**：
  - 原来启动提示词由 HQ 模型按协议自由书写，只靠一句“宿主中立”约束，不同模型当 HQ 时写法不一，容易混入宿主专有写法（`/hq --report` 就是 Claude Code 的斜杠写法）。
  - 协议要求每份提示词都附跨厂商思考深度对照表，这本身就是模型相关信息，而且执行端在会话里改不了自己的思考深度。
  - SOP 默认本地 shell 加 `git worktree add ../…`，在 Codex 等沙箱里（`.git` 只读）、云端专属容器、纯聊天环境里会卡在第一步，或者被迫绕路。
  - 执行端常常说不准自己的模型名和用时。
  
  改成固定模板以后，同一份提示词换任何模型都能直接用。2026-12-12 在临时仓库里把同一份生成的提示词发给两家模型：
  - Codex（gpt-6-luna，workspace-write 沙箱）在 `git commit` 被沙箱拒绝后没有绕过，输出了 blocked 的释放锁报备，附报错原文；
  - DeepSeek（deepseek-flash，经 Kimi Code CLI，无沙箱）走完了 worktree → 提交 `[hq/S1]` → 只推 `hq/S1` → 推送后清理 → 同步卡片的全流程，子代理审查失败时如实写了“未独立审查”。
  
  实测暴露两处问题，已修：被拒后它试图清理 worktree，会丢掉未提交的改动，现在要求被拒时保留工作区、写明改动所在目录，推送成功后才清理且不加 `--force`；“完成任务”被填成描述，现在要求只写任务 ID。假设：外部执行端第一次就按 SOP 交付的比例上升，因环境不符中途失败、越界的次数下降。
- **验收指标**：F 通道（`channel: "F"`）外部任务的一次通过率不低于此前；`audit` 越界次数为 0；卡片 `执行模型` 为空或 `unknown` 的比例下降（人工核对 runs 的 notes“未回报”）。
- **状态**：待验证（推送模板部分回归，本版修复）
- **复盘报告**：无（人工改动）

---

## v0.23.1（2026-12-12）

### Codex 原生子代理 hq-t0…hq-t4 实机核实
- **改动**：`skills/hq/references/hosts/codex.md` 新增第 8 节，第 1、2、5 节同步。能力表写明 `spawn_agent`（`task_name`/`agent_type`/`message`）、`list_agents`、`wait_agent`、`send_message`、`interrupt_agent` 的用法；写明子代理用量要读各自 rollout 的 `token_count`，宿主 `turn.completed` 不含子代理；写明默认最多 3 个并发子代理；写明在 worktree 里提交要用 shell 工具的 `workdir` 参数，并依赖第 7 节的放行规则。`adapters/render.sh` 与重新生成的 `adapters/codex/agents/hq-t*.toml`、`adapters/codex/README.md` 的核实状态改为已实机核实；`README.md`、`README.zh-CN.md` 同步；`.claude/skills/` 同步。
- **原因/假设**：此前原生子代理只按官方文档整理，监控、补充、中止、用量都标“待核实”，宿主文档没给出可执行的写法。2026-12-12 用 codex-cli 0.177.3 实测：
  - 五个档位按 `agent_type` 派出，各子代理会话记录里的模型和思考深度与模板一致，`developer_instructions` 生效；
  - 第 4 个并发子代理返回 `agent thread limit reached`；
  - 装上放行规则后，子代理用 `workdir` 在 worktree 里提交成功；
  - `interrupt_agent` 约 30 秒停下了 `sleep 120`；
  - 宿主 `turn.completed` 的 usage 与宿主自己 rollout 的 `total_token_usage` 相同，所以不含子代理。
  
  假设：Codex 宿主按第 8 节派原生子代理，档位生效，用量能逐任务记录。
- **验收指标**：Codex 宿主运行的台账里，原生子代理任务的 `model` 与 PLAYBOOK 档位映射一致；tokens 有值的比例 ≥ 80%（`metrics.py` 的 `tokens_n` / 任务数）。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.23.0（2026-12-12）

### Codex 作主宿主：W 通道与提交在沙箱外放行；cli-worker 代提交改为所有可写档位默认、禁用钩子；宿主沙箱提前以退出码 3 拒绝
- **改动**：
  - `skills/hq/scripts/cli-worker.sh`：
    - 代提交改为默认：除 `read-only` 外的所有档位，CLI 退出码 0 后都由 cli-worker 在 worker 沙箱外提交剩余改动。原来只有 codex、dsh、antigravity、kimi 后端开启，claude、opencode、cursor 的改动可能留在 worktree 里没提交。代提交加 `-c core.hooksPath=/dev/null -c commit.gpgsign=false` 和 `--no-verify`，没配 git 身份时用 `hq-worker` 兜底。
    - `start` 前先实际探测能否写主仓库 `.git`。写不了（在宿主沙箱里）就以新退出码 3 拒绝，不建分支和 worktree，并给出放行办法。只有 `CODEX_SANDBOX_NETWORK_DISABLED=1` 而 `.git` 可写时不拒绝，只写进 notes 提醒。
    - 新增子命令 `codex-rules [<绝对路径>…]`，输出 Codex execpolicy 放行规则，放行范围：`bash <cli-worker.sh>`、`<cli-worker.sh>`、`git worktree add/remove/prune`、`git add/commit/merge/cherry-pick`、`git branch -d`。不放行 push、`branch -D`、rebase、checkout。
  - `skills/hq/scripts/backends/{codex,dsh,antigravity,kimi}.sh` 去掉各自的 `BE_COMMIT=1`，改用 cli-worker 的默认值；`backends/README.md` 写明 `BE_COMMIT` 约定，以及“有 OS 沙箱的 CLI 保留沙箱，不为提交放宽”。
  - `install.sh` 新增 `--with-codex-rules`（选择加入），写入 `~/.codex/rules/hq.rules`；`--scope project` 时写入 `<项目>/.codex/rules/hq.rules`；可用 `CODEX_RULES_DIR` 改目录。规则放行所有装了 hq 的目录里的 `cli-worker.sh`，支持 `--dry-run`，目标已存在时要加 `--force`。
  - 文档：`skills/hq/references/hosts/codex.md` 新增第 7 节“Codex 作主宿主：沙箱与放行规则”，第 2、4、5 节同步；`runtimes.md` W 节写明代提交、退出码 3；`SKILL.md` 辅助执行者检查改为看退出码 3；`adapters/codex/README.md`、`README.md`、`README.zh-CN.md` 同步；`.claude/skills/` 同步。
  - 测试：`tests/test_cli_worker.sh` 新增 11 项，覆盖 claude 默认代提交、read-only 不提交、代提交不执行钩子、`.git` 只读时退出码 3、只有禁网变量时照常运行并提醒、`codex-rules` 的输出与参数校验，以及本机装了 codex 时用 `codex execpolicy check` 核对匹配结果。`tests/test_install.sh` 新增 5 项。`fake-cli/claude` 支持 `FAKE_WRITE`。
- **原因/假设**：2026-12-12 用 codex-cli 0.177.3 实测，`workspace-write` 沙箱把所有可写根目录下的 `.git` 设为只读，官方没有放开的配置，而且沙箱默认不联网。所以 Codex 当主宿主时，不只是 worker，宿主自己也建不了 worktree、提交不了，W 通道整体不可用。直接关掉沙箱（`danger-full-access`）代价过大。Codex 的 execpolicy 规则 `allow` 能让少数命令在沙箱外运行、不弹确认，其余仍在沙箱里：实测被放行的 `git commit` 成功，未放行的 `git tag` 仍被拒。worker 一侧保留沙箱并由 cli-worker 代提交是正确做法，`.git` 只读能防止 worker 写入钩子或配置后在沙箱外被执行，所以把代提交推广到所有后端，并禁用钩子堵住 `.husky` 这类仓库内钩子目录的绕过。端到端已实测（同日，codex-cli 0.177.3）：没装规则时退出码 3；装上规则后，Codex 宿主经 `cli-worker.sh` 派出 Codex worker，worker 连上模型接口，cli-worker 代提交到 `hq/e1`，宿主 `git merge`、`git worktree remove`、`git branch -d` 全部成功。实测还发现，经规则在沙箱外运行的命令仍继承 `CODEX_SANDBOX_NETWORK_DISABLED=1`，所以这个变量只提醒、不拒绝。假设：装了规则后，Codex 宿主在真实 hq 运行中能经 W 通道派出 worker、按 `hq/<id>` 交付并合入，`assist_unavailable` 中因宿主沙箱停用的比例降到 0。
- **验收指标**：Codex 宿主上开启辅助执行者的运行里，因宿主沙箱停用（台账 `host_sandbox`）的次数为 0（人工核对台账）；W 任务交付时 worktree 里有未提交改动的次数为 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.22.0（2026-12-12）

### `/hq --pack` 升级为任意宿主可用的跨模型外部任务包（按难度推荐模型与思考深度、默认最多 5 个、预留锁）
- **改动**：
  - 协议：`skills/hq/references/federated-sessions.md` 新增第 0 节「跨模型外部任务包」：`/hq --pack [N] [--model <名|auto>] [--push branch|direct] [--sop lite|full] [目标]` 在任意宿主可用、不用先开 `--fed`；N 默认 `min(5, 零冲突可并行就绪数)`，活跃锁和预留包计入；每包按 `calibration.md` 选档，模型默认当前会话模型（`--model <名>` 统一指定、`--model auto` 逐包推荐可跨厂商），思考深度按档位并附跨厂商对照表，铁律 8 不因 N 或指定模型降档（弱于档位只标 ⚠）；输出包头 + 自包含启动提示词 + 单项开工报备 + 组合版，并落盘 `.hq/packs/<pack_id>/`；新增 `lite` 执行端 SOP（一个会话一个 worktree、推 `hq/<id>` 不直推目标分支、内联卡片模板手填，不要求执行端装 hq 或有子代理）；收口时外部执行端按辅助执行者标准审核，runs 记 `model: <执行端>:<模型>`。原第 1–5 节（`/hq --fed`）不变，卡片与接口速查补充新字段。
  - 脚本：`skills/hq/scripts/federated-locks.py` 计划批次支持可选 `title/tier/model/effort/est_min/pack_id`（非法值退出码 2），开工报备卡片多出 `难度档位`、`执行模型` 两行（旧计划输出不变）；新增预留锁：`render-cards --reserve [--ttl-h] [--pack-id]` 写入 `pending`（默认 24 小时），未过期预留在 `check-plan`/`render-cards`/`lock` 中占用写界，同 ID `lock` 把预留转为活跃锁并继承写界与元数据，`unlock --reason cancel` 撤销，过期预留不再占用并在下次写锁表时移入 `history`；`lock` 新增 `--model/--effort/--executor`；`status` 分开显示预留包；`render-report` 新增 `--executor/--model/--effort/--minutes`（同步卡片可选三行）。旧锁表（无 `pending` 键）照常读取。
  - `skills/hq/SKILL.md`：frontmatter 与「联邦多会话」一节改写 `--pack`/`--lock`/`--sync`/`--unlock` 行；第 1 步侦察在台账头部记 `host_model`；第 4 步第 5 条把 F 的适用条件扩展到本机槽位不够、需要分摊额度或用其他厂商模型（用户没发过 `--pack`/`--fed` 时只建议、不自动改走 F）；铁律 8 补一句适用于外部任务包。`brief-template.md`、`playbook-template.md`（`pending_ttl_h`、`push_policy` 说明）、`metrics-schema.md` 与 `metrics.py`（导出白名单放行 `pack_model:current|param|auto`）同步；`tests/test_federated_locks.py` 新增 5 个用例，`tests/test_metrics_scaleout.py` 补导出用例；`README.md`、`README.zh-CN.md` 新增「跨模型外部任务包」一节与命令表；`.claude/skills/` 同步。
- **原因/假设**：本机内存和 CPU 限制了本地并行会话数，云端会话只能用自己的模型，单个模型额度有限。让任意模型当 HQ 时都能一键拉出一批带推荐档位的外部任务包，由用户转发给任意厂商的会话执行、再贴回卡片审核归并，可以把额度分摊到多个厂商、突破单机并发上限。预留锁解决“打包了但还没开工的包没上锁，下次打包重叠”的问题；`lite` SOP 让没装 hq、没有子代理的执行端也能按同一协议交付。
- **验收指标**：外部任务包（`channel: "F"` 且 `flags` 含 `pack_model:*`）的一次通过率比同档 A/W 通道任务低不超过 15 个百分点（每组至少 5 个任务）；`/hq --sync` 审计出的越界（`scope_violation`）次数 = 0；因写界重叠被拒的 `lock` 次数 = 0。
- **验收判定**：不适用：新增命令参数与锁表状态，按单测与真实外部任务包运行记录核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.21.0（2026-12-10）

### 新增 `/hq --report` 即时汇报命令、升级 `/hq --stop` 6 步安全刹车收口与 `render-report` 卡片生成
- **改动**：
  - 控制命令与安全收口协议：`skills/hq/SKILL.md` 新增「状态汇报与安全停机（`/hq --report`、`/hq --stop`）」独立控制小节（绝不重新触发第 0–10 步派发），并同步更新 frontmatter 触发描述：
    - 新增 `/hq --report [final]`（及“出汇报”“出同步卡片”“出终止汇报”等中文短句）：只读不中断、不改代码，按 HQ 主会话 / F 通道外部会话 / 普通会话自适应输出全局战报或可直接 1 秒复制的 `【HQ 同步汇报卡片】` / `【HQ 释放锁报备】`；
    - 升级 `/hq --stop [--push] [--no-push] [--now]`（及“安全停下”“做到这就停”“收口并推送”等短句）：固化 6 步 Graceful Drain & Land 协议（立即停派与关停自动接力 → 停在最近安全边界 → 分级校验与提交推送矩阵：干净且已验证改动按 PLAYBOOK 或 `--push` 推目标分支，半成品/未过校验严禁直推 `main` 改推 `hq/wip-*` 备份，`--no-push` 仅本地提交 → HQ 更新台账/看板/进度并保留活跃外部锁，外部会话严禁碰 HQ 独占文件并清理 worktree → 保留零损耗 `/hq --stay` 续跑能力 → 自动输出最终终止战报或同步/释锁卡片）。
  - 联邦协议扩展：`skills/hq/references/federated-sessions.md`、`brief-template.md` 与 `hosts/antigravity.md` 同步补充外部会话内随时触发 `/hq --report` 与 `/hq --stop`；`【HQ 同步汇报卡片】` 新增可选字段 `收口状态: DONE | PARTIAL` 与 `未完成任务`（向后兼容旧卡片），`/hq --sync` 支持 `PARTIAL` 卡片审计释锁（`unlock --reason partial`）与未完成任务自动回流接力；`【HQ 释放锁报备】` 新增 `paused` 原因。
  - 机械卡片生成与单测：`skills/hq/scripts/federated-locks.py` 新增零外部依赖 `render-report` 子命令（`--kind sync|release`，支持 `--repo`/`--base` 自动读取分支、短 SHA 区间、`git diff --stat` 摘要与 worktree 清理状态并输出 JSON 或 `--markdown` 可复制围栏）；`tests/test_federated_locks.py` 新增 `test_render_report_sync_and_release_cards`；`README.md`、`README.zh-CN.md` 与 `.claude/skills/hq/` 同步。
- **原因/假设**：高频使用中用户常需一键获取当前阶段/完工/终止汇报文案，或在上下文/配额/节奏边界让会话安全停下、落盘进度并安全提交推送而不留脏 worktree 或误推半成品到 `main`。收敛为「只读 `--report` + 安全收口 `--stop`」2 个入口并配合 `render-report` 机械渲染，既避免命令膨胀，又补齐 F 通道外部会话侧闭环并降低模型漏步骤风险。
- **验收指标**：`/hq --stop` 安全收口后未验证半成品误推默认主分支次数 = 0；外部会话 `render-report` 生成的同步/释锁卡片一次通过 `/hq --sync` 与 `/hq --unlock` 解析率 = 100%。
- **验收判定**：不适用：新增控制命令与卡片渲染工具，按单测与真实会话收口记录核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.20.0（2026-12-10）

### 联邦多会话（F 通道）、Antigravity 云端/本地双形态适配与写锁校验工具
- **改动**：
  - F 通道协议与模板：新增 `skills/hq/references/federated-sessions.md` 并在 `runtimes.md` 登记 `F` 通道（1 HQ + N 独立容器外部会话），固化全局写锁与公共收敛文件矩阵（HQ 独占看板/台账/锁表/交接手册、公共收敛文件任一时刻最多归属 1 个会话）、外部会话自闭环 8 步 SOP（独立只读审查不给作者自评直到 `0C/0H/0M` `VERDICT: PASS`）、三张标准协议卡片（`【HQ 开工报备】`/`【HQ 同步汇报卡片】`/`【HQ 释放锁报备】`）+ 成对下发与收口自动接力；`handoff-template.md` 新增第 2 节「新 HQ 司令部接班提示词模板」，`brief-template.md` 与 `playbook-template.md`（新增默认关闭的 `federated:` 区块）同步；`metrics.py` 与 `metrics-schema.md` 放行 `channel: "F"`。
  - Antigravity 双形态重构：`skills/hq/references/hosts/antigravity.md` 显式拆分「形态 A：远程云端容器 devbox」与「形态 B：本地桌面端/CLI」并给出探测命令，新增 Claude Code vs Antigravity 云端 vs Antigravity 本地能力对照表与路由决策树，补充单容器自适应并发（纯代码 5–6 路、重构建/Docker 4–5 路、`flock` 串行容器、禁 `docker volume prune`、预留独立审查员槽位避开 20 上限）与本机专属线缺口清单；修正第 3 节 A 通道模型规约（默认必须 `Model: "inherit"`，仅用户显式要求时才切档）。
  - `/hq` 快捷命令与触发器：`skills/hq/SKILL.md` 新增 `/hq --fed`（`--federated`，可组合 `--stay`/`--backlog`）、`/hq --pack [N]`、`/hq --lock`、`/hq --sync`、`/hq --unlock <id>`、`/hq --handoff` 及对应中文短句与三张协议卡片自动识别（保留全部既有命令与宿主 100% 兼容，不拆分独立 skill 以免上下文膨胀）。
  - 零依赖脚本与容器资源探测：新增 `skills/hq/scripts/federated-locks.py`（`init`/`check-plan`/`lock`/`audit`/`unlock`/`status`/`render-cards`），支持路径/glob 写界零重叠校验、公共收敛文件唯一归属、真实 `git diff --name-only` 零越界审计与成对开工报备渲染；`skills/hq/scripts/resources.sh` 在既有 cgroup v2 基础上补齐 cgroup v1 CPU quota 与内存限额探测。
  - 测试与文档：新增 `tests/test_federated_locks.py`，`tests/test_resources.sh` 新增 3 项 cgroup v1/v2 容器限额测试，`tests/test_metrics.py` 新增 `channel: "F"` 导出保留断言；`README.md`、`README.zh-CN.md` 同步，`.claude/skills/hq/` 由 `skills/hq/` 同步。
- **原因/假设**：Antigravity 远程云端 devbox（`2 vCPU / 7.8 GiB`）不具备 Claude Code 的 B 通道独立容器派生能力、仅支持 `Workspace: "inherit"` 且单会话子 Agent 生命周期上限 20；强行套用旧文档会误切模型档位或挤爆单容器。通过 F 通道联邦多会话 + 机械写锁校验 + 双形态适配，可在不破坏其他宿主的前提下实现跨容器线性并发与跨 HQ 无损接班。
- **验收指标**：联邦多会话运行中跨会话写冲突/越界提交数 = 0；新 HQ 接班后活跃写锁与自动接力规约继承完整率 = 100%。
- **验收判定**：不适用：新增通道、宿主双形态适配与校验工具，按单测与真实联邦运行台账核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.19.1（2026-12-09）

### 修复 Antigravity W 通道工作区隔离、脱敏导出、桌面端检测并补齐实机核实文档
- **改动**：
  - W 通道隔离与清理：`skills/hq/scripts/backends/antigravity.sh` 强制传 `--new-project` 将 `agy` 工作区锁定到当前 worktree（避免加载 `~/.gemini/config/projects/default-cli-project.json` 导致跨仓库写入），新增 `be_cleanup <worktree>` 按单一 worktree `file://` URI 自动清理本次新建的临时项目 JSON（跳过 `default-cli-project`）；`skills/hq/scripts/cli-worker.sh` 在 `run.sh`（退出与 `EXIT` trap）及 `do_stop` 接入可选的 `be_cleanup` 钩子，`backends/README.md` 同步接口说明。
  - W 通道参数与用量：`antigravity.sh` 对 `gemini-pro-orchestrator*` 自动跳过 `--effort` 并记入 `notes`，新增支持 `agy 1.5.27` 的 `--effort none`；`be_usage` 忽略被中断时 `status == "ERROR"` 且全 0 用量的 `result` 行，返回 `null` 或回退到已完成步骤的 `step_update.usage`。
  - 脱敏导出：`skills/hq/scripts/metrics.py` 的 `MODEL_RE` 精确白名单新增 `flash_lite`、`flash`、`pro`（不放宽前缀，形似凭据的自由串仍脱敏为 `other`），`metrics-schema.md` 同步。
  - 桌面端自动检测：`adapters/hosts.tsv` 与 `install.sh` 的 `detect()` 支持逗号分隔检测目录，登记 `~/.gemini/antigravity-cli,~/.gemini/antigravity`（仅含 `~/.gemini` 的 Gemini CLI 仍不误判）；`SKILL.md` 与 `runtimes.md` 补桌面端识别路径，台账头部补 `antigravity`。
  - 选档、模板与实机文档：`calibration.md` 各宿主映射表补 `Antigravity` 行、规则 9 默认成本系数与 `playbook-template.md` 补 `antigravity: low`；`hosts/antigravity.md` 与中英文 README 按 `2026-12-09` `agy 1.5.27` + 桌面端付费账号实测结果更新（桌面端 worktree 路径、`transcript.jsonl` 子代理底层模型与 token 用量读取、同名 `define_subagent`、`send_message`/`kill`/`schedule`、`--dangerously-skip-permissions`、付费多模型族与 Cloudflare MCP 正则提示）。
  - 测试：`tests/fixtures/fake-cli/agy` 支持 `--new-project` 假项目 JSON 与 `FAKE_INTERRUPTED=1`；`test_cli_worker.sh` 新增 6 项、`test_install.sh` 新增 1 项、`test_metrics.py` 扩展 A 通道模型别名与防泄露断言。
- **原因/假设**：在 Antigravity 桌面端 + `agy 1.5.27` 付费账号上做全量实机核查时发现，不传 `--new-project` 时 `agy` 会把 `default-cli-project.json` 中的历史仓库当作工作区并跨仓库修改/提交，属于 P0 缺陷；同时暴露出 `metrics.py --export-anon` 误脱敏 `flash_lite`/`flash`/`pro`、仅装桌面端漏检、`gemini-pro-orchestrator*` 传 `--effort` 报错、中断用量报 `0` 等问题。修复后已在独立 `/tmp` 仓库用真实 `agy 1.5.27` 全量复测（V1–V5）通过，且临时项目 JSON 零残留。预期：W 通道零跨仓库越界，脱敏导出保留 A 通道模型分布。
- **验收指标**：`assist: antigravity` 或 W 通道运行中，跨仓库越界次数 = 0、临时项目 JSON 残留数 = 0；`--export-anon` 导出记录中 `host: antigravity` 的 A 通道 `model` 保留率 = 100%。
- **验收判定**：不适用：修复与文档核实更新，按运行记录与单测核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.19.0（2026-12-08）

### Antigravity 可作宿主（`host: antigravity`）
- **改动**：
  - `hosts/antigravity.md` 重写为“宿主适配与辅助执行者”：第 2–6 节是宿主用法（能力表、档位映射、安装与调用、已知限制、能力缺口补救），原辅助执行者内容移到第 7 节。A 通道用原生 `define_subagent` + `invoke_subagent`：档位 T0 `flash_lite`、T1/T2 `flash`、T3/T4 `pro`；改代码的任务 `Workspace="branch"`（git worktree 在 `~/.gemini/antigravity-cli/worktrees/` 下），交付后主会话把子代理分支挂到 `hq/<id>` 再审核归并；monitor 靠完成消息，message_worker 用 `send_message`，stop_worker 用 `manage_subagents kill`（会删工作区，先挂分支），schedule_checkin 用 `schedule`；不用预览版 `swarm`。A 不能逐任务指定思考深度，T3 升档改走 W 通道的 `gemini-4-hydrogen-xhigh`（宿主自己的 CLI，不需要 `worker_clis`）。
  - `SKILL.md` 第 1 步宿主识别加 `antigravity`（`invoke_subagent`、`define_subagent`、`manage_subagents` 或 `~/.gemini/antigravity-cli/`），脚本查找路径加 `~/.gemini/config/skills`（`hq-retro` 同步）；`runtimes.md` 宿主表拆成“宿主”和“辅助执行者”两行，“宿主自己的 CLI”补 Antigravity。
  - `adapters/hosts.tsv` 登记 `antigravity`（native，读 `agents` 目录，检测命令 `agy`、检测目录 `~/.gemini/antigravity-cli`，只有 `~/.gemini` 不算）；`install.sh` 帮助文字同步。`metrics.py` 脱敏导出的 `host` 白名单加 `antigravity`，`metrics-schema.md` 同步。
  - 两份 README：调用方式表加 Antigravity 行、安装参数与目录表、支持的宿主表、仓库结构说明同步。
  - 测试：`test_install.sh` 新增 5 项（个人/项目范围、与 codex 共用目录、auto 检测、只有 `~/.gemini` 不误判）；`test_metrics.py` 新增 1 项（导出保留 `host: antigravity`）。
- **原因/假设**：用户希望在 Antigravity 会话里直接用 hq。实测（agy 1.5.26，2026-12-08）：agy 读项目 `.agents/skills`（向上找到仓库根）、个人 `~/.agents/skills` 和 `~/.gemini/config/skills`；`/hq <参数>` 斜杠调用可用，带 `disable-model-invocation` 的阶段技能也能斜杠调用；`invoke_subagent(Model="flash_lite", Workspace="branch")` 的子代理在独立 worktree 里提交，完成消息自动回到主会话，提交在主仓库可见；主会话 `result.usage` 不含子代理用量。`flash_lite`/`flash`/`pro` 对应的具体模型、`share` 工作区、`kill`、`schedule` 未实跑。预期：Antigravity 宿主上 T0–T2 任务的一次通过率与其他原生宿主相当。
- **验收指标**：`host: antigravity` 的运行中，T0–T2 任务一次通过率 ≥ 0.8、返工率 ≤ 0.2（至少 10 个任务）；T3 任务因“升档无效”转主会话接手的比例单列人工核对。
- **验收判定**：不适用：新宿主，`metrics.py` 目前不按 host 分组判定，按运行记录人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.18.0（2026-12-08）

### 辅助执行者支持原生 Kimi Code CLI（`--cli kimi`）
- **改动**：
  - 新增 W 通道后端 `skills/hq/scripts/backends/kimi.sh`：`kimi --output-format stream-json -m <模型> -p "<简报>"`（`HQ_KIMI_BIN` 可指定可执行文件）。打印模式不能和 `--yolo`/`--auto`/`--plan` 同用、一律按 auto 放行，没有沙箱：`read-only` 返回 2 拒绝，`workspace-write` 记 notes 说明比工作区宽，退出码 0 时未提交的改动由 cli-worker 代提交；`--effort` 不支持、记入 notes；总是显式传 `-m`（否则用 config.toml 的 `default_model`，可能不是 Kimi）。用量从输出的 `session.resume_hint` 取会话 ID，读 `${KIMI_CODE_HOME:-~/.kimi-code}/sessions/*/<会话 ID>/agents/*/wire.jsonl` 的 `usage.record`（inputOther + output + inputCacheCreation，不含 inputCacheRead）。
  - `assist-config.py` 的 `KNOWN_CLIS` 加 `kimi`：没有 kimi profile、或 profile 不写 `cli` 时用原生 CLI；已保存 `cli: claude` 的 kimi profile 照旧走 claude。
  - `hosts/kimi.md` 重写：原生 CLI 为路径一（已核实 CLI 行为、限制、档位映射 `kimi-code/kimi-for-coding-highspeed`/`k3`/`k3.1-pro`、配置），经 claude CLI 改为路径二；`runtimes.md` W 节映射表、`SKILL.md`、`playbook-template.md`、`cli-worker.sh` 头注释、两份 README（平台说明、示例、宿主表、W 通道）同步。
  - 测试：假 CLI `tests/fixtures/fake-cli/kimi`；`test_cli_worker.sh` 新增 7 项；`test_assist_config.py` 新增 1 项、原“未配置 kimi 报错”用例改用 `moonshot`。
- **原因/假设**：kimi 原来只有经 claude CLI 接第三方接口一种接法，需要 Moonshot API Key、从未实机运行；用户本机装了 Kimi Code CLI 并已登录。实测（kimi 2.7.3，2026-12-08）：CLI 机制用其中配置的 DeepSeek 模型跑通；Kimi 自家模型因账号订阅不含 Kimi Code 返回 403，未跑通。预期：有 Kimi Code 订阅的用户不用建密钥文件，一条命令就能把 kimi 配成辅助。
- **验收指标**：`assist: kimi`（原生 CLI）的 T0–T2 任务一次通过率 ≥ 主宿主同档的 80%，且没有因“无沙箱”改动主工作区或工作区以外文件的事故（人工核对台账，至少 5 个任务）。
- **验收判定**：不适用：新增后端，按 metrics 3d 节和台账人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 文档：GitHub 默认显示英文 README，可切换简体中文；每个辅助模型补完整配置示例
- **改动**：
  - `README.en.md` 改名为 `README.md`（GitHub 默认显示英文），原中文 `README.md` 改名为 `README.zh-CN.md`；两份开头都加语言切换（`**English** | [简体中文](README.zh-CN.md)`）。`CONTRIBUTING.md`、PR 模板、`SKILL.md`、`references/update.md`、`install.sh` 注释里的 README 引用同步。
  - 两份 README 的辅助执行者一节新增“各辅助模型的完整示例”：codex、claude、kimi、dsh、opencode、cursor、antigravity 各给前提、会话命令、终端命令和 YAML，最后给组合使用的完整 `~/.hq/config.yaml`。示例里的终端命令和组合 YAML 均用 `assist-config.py` 实测可保存、可解析。
  - `hosts/antigravity.md`：更正“跨厂商使用时 `worker_clis` 要包含 antigravity”，辅助执行者不需要列在 `worker_clis` 里。
- **原因/假设**：GitHub 访客多数读英文，默认显示中文不利于传播；用户反馈配置辅助模型要在几处文档之间拼命令。预期：新用户能直接复制对应例子改好模型名就完成配置。
- **验收指标**：首次配置辅助时因参数写错导致 `assist-config.py set` 失败的反馈数 = 0（人工核对 issue）。
- **验收判定**：不适用：文档改动，人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.17.0（2026-12-08）

### 辅助执行者支持 Antigravity（`--cli antigravity`，命令 `agy`）
- **改动**：
  - 新增 W 通道后端 `skills/hq/scripts/backends/antigravity.sh`：`agy --output-format stream-json --model … -p "<简报>"`（`-p` 不读 stdin，简报作为它的值）；read-only → `--mode plan`，workspace-write → `--sandbox`（沙箱不能写 `.git`、不联网，`BE_COMMIT=1` 由 cli-worker 代提交），danger-full-access → `--dangerously-skip-permissions`；`--effort` 只在模型名不带 `-low/-medium/-high/-xhigh/-max` 后缀时传（两者同给 agy 会报冲突），否则记入 notes；用量取 `result.usage` 的 input + output（input 不含 cache_read，output 已含 thinking），没有 result 行时按各步累加；`HQ_AGY_BIN` 可指定可执行文件。
  - 新增宿主文档 `references/hosts/antigravity.md`（辅助执行者，不是宿主）：能力表、实测沙箱行为、档位映射（`gemini-4-hydrogen-low/low/medium/high/xhigh`）、配置命令、待核实项。
  - `assist-config.py`：`KNOWN_CLIS` 加 `antigravity`，PATH 检查按 `CLI_EXE` 找 `agy`；`metrics.py` 脱敏导出的 `assist` 白名单加 `antigravity`（`metrics-schema.md` 同步）。
  - `SKILL.md`（辅助执行者一节、W 通道、`worker_clis`）、`runtimes.md`（宿主文档表、W 节映射表）、`playbook-template.md`、`cli-worker.sh` 头注释、README（中英）同步。
  - 测试：假 CLI `tests/fixtures/fake-cli/agy`；`test_cli_worker.sh` 新增 9 项（参数、`-p` 传简报、代提交、两种用量来源、read-only、带后缀模型忽略 effort、danger 闸门、失败）；`test_assist_config.py` 新增 1 项；`test_metrics_scaleout.py` 的 profile 名单补 dsh、antigravity。
- **原因/假设**：用户本机已装 Antigravity CLI（agy 1.5.26），希望把它作为便宜的辅助模型承接 T0–T2 任务（v0.13.0 撤回 Antigravity 时是“不支持”，本次按用户要求只作为辅助执行者加回，不作为宿主）。后端参数、输出格式、用量字段、read-only 与 workspace-write 两档沙箱均已实机核实（2026-12-08）；danger 档只核对 `--help`。服务端容量不足时 agy 报 503（退出码 3），并发多时更常见。预期：antigravity 辅助的 T0–T2 一次通过率不低于其他辅助。
- **验收指标**：`metrics.py` 3d 节中 `assist: antigravity` 的 T0–T2 任务一次通过率 ≥ 主宿主同档的 80%，回收率 ≤ 30%（至少 5 个任务后统计）；因 503 停用的次数单列核对。
- **验收判定**：不适用：新增后端，按 3d 节人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.16.0（2026-12-07）

### 辅助执行者最高可设到 T4（`--assist-max T4`），默认仍到 T2
- **改动**：
  - `skills/hq/scripts/assist-config.py`：`max_tier` 允许 T0–T4（T5 等其他值仍拒绝）；`--models`、`--effort` 接受 `T4=…`；`max_tier` 为 T4 时 T3、T4 都按 codex 模型目录校验和推荐（T4 默认思考深度 high），其他 CLI 缺 T3 或 T4 的模型报错；`show` 的说明按实际 `max_tier` 生成（T4 时为“所有审核始终由主宿主做；辅助的 T3、T4 产出一律另派只读独立审核”）。默认 `max_tier` 仍是 T2。
  - `calibration.md` 规则 10（0.5.6）：`assist.max_tier` 可设到 T4；T4 与 T3 同样产出必审、失败或卡住由主宿主接手（T4 按主宿主的 T4 映射，已无更高档时按规则 5“升档无效时”处理），不在辅助里重试；high/e2e 级和所有审核仍始终留给主宿主。
  - `SKILL.md`（辅助执行者一节、第 3、8 步）、`hq-retro/SKILL.md`（T3、T4 组分别复盘，差时建议调低一档）、`playbook-template.md`、`hosts/kimi.md`、README（中英）同步。
  - `tests/test_assist_config.py`：新增 3 项（set/check 接受 T4 并按目录校验深度、codex 自动补 T3/T4、其他 CLI 缺 T4 模型报错），原“拒绝 T4”的断言改为拒绝 T5。
- **原因/假设**：用户要求辅助的最高档可设到 T4，默认仍到 T2。T4 难度和出错代价最高，沿用 T3 的“必审 + 失败直接收回”兜住质量。预期：开了 T4 的运行里主宿主 tokens 进一步下降，辅助 T4 组的一次通过率和返工率不比主宿主同档差太多。
- **验收指标**：开了 T4 的 run 中，辅助 T4 组（3d，`assist:<profile>/T4`）一次通过率不低于主宿主同档 20 个百分点以上、接手率 ≤ 30%（至少 5 个任务）；不开的 run 行为不变。
- **验收判定**：不适用：3d 分组按 profile 和档位拼键，样本积累前人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.15.0（2026-12-07）

### 辅助执行者可选承接 T3（`--assist-max T3`），默认仍到 T2
- **改动**：
  - `skills/hq/scripts/assist-config.py`：`max_tier` 允许 T0–T3，T4 仍拒绝（`set --max-tier T4` 退出码 2，手写进配置的 T4 由 `check` 报错）；`--models`、`--effort` 接受 `T3=…`；`check` 对 T3 的模型和思考深度按 codex 模型目录校验（不写死，`supported_reasoning_levels` 里有就通过）；`max_tier: T3` 而 T3 没填模型时，codex 按目录推荐强模型（`--auto-models` 写入，否则 `check` 的 `fills` 本次照用），其他 CLI 报错；`show` 列出 T3 一行并按实际 `max_tier` 打印说明（T3 时为“T4 和所有审核始终由主宿主做；辅助的 T3 产出一律另派只读独立审核”）。默认 `max_tier` 仍是 T2，不配置时行为不变。
  - 项目级覆盖：`playbook-template.md` 的 `max_tier` 改成占位符 `<T2>`（沿用用户级）；v0.15.0 之前模板自带、没改过的 `max_tier: T2 # …只能是 T0、T1 或 T2` 那一行视为没写，否则用户级 `--save` 的 T3 会被每个项目的模板默认值盖掉；项目里有意写的 `max_tier` 仍优先，`show`/`check` 提醒“项目 PLAYBOOK 的 max_tier 覆盖了用户级”。
  - `calibration.md` 规则 10（0.5.5）：辅助最多承接到 `assist.max_tier`（默认 T2，可选 T3）；T4、high/e2e 级、所有审核始终留给主宿主。T3 交给辅助时：产出一律另派只读独立审核（不论行数）；失败或卡住由主宿主按自己的 T3/T4 映射接手，不在辅助里重试同一档。变更记录注明用户偏好、待复盘验证。
  - `SKILL.md`“辅助执行者”一节：`--assist-max` 取值 T0–T3、默认 T2、T4 不接受，`--save` 可带 `--assist-max`、`T3=` 的模型和深度；第 3 步写明 T3 只在 `max_tier: T3` 时给辅助、失败由主宿主接手；第 8 步独立审核触发条件加“辅助执行者的 T3 产出必审”（`trigger` 记 `tier`）。
  - `hq-retro/SKILL.md` 复盘第 10 项：不主动建议开 T3；已开的单独看辅助 T3 组，差于主宿主同档 20 个百分点或接手率超过 30% 时建议调回 T2。
  - README（中英）、`hosts/kimi.md` 同步；`tests/test_assist_config.py` 新增 7 项（默认仍 T2、set/check 接受 T3、T3 深度按目录校验、codex 自动推荐 T3、其他 CLI 缺 T3 模型报错、拒绝 T4、模板不再钉死 max_tier），原“拒绝 T3”的断言改为拒绝 T4。
- **原因/假设**：用户想把 codex 辅助的最高档设成 T3（gpt-6.2-sol / xhigh），原来 `--max-tier` 只认 T0–T2。T3 难度高、出错代价大，所以只做成显式选项，并用“必审 + 失败直接收回”兜住质量。预期：开了 T3 的运行里，主宿主在 T3 上花的 tokens 下降，T3 一次通过率和返工率不比主宿主自己做差。
- **验收指标**：开了 T3 的 run 中，辅助 T3 组（3d 按档位，`assist:<profile>/T3`）一次通过率不低于主宿主同档 20 个百分点以上、接手率 ≤ 30%（至少 5 个任务）；不开 T3 的 run 行为不变。
- **验收判定**：不适用：3d 分组按 profile 和档位拼键，样本积累前人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.14.0（2026-12-05）

### `/hq --update` 一条命令升级；安装脚本 `--latest`；重复安装提醒
- **改动**：
  - `install.sh` 新增 `--latest`：用 `git ls-remote` 查仓库最新的 `vX.Y.Z` 标签（按数字比较，忽略预发布等其他标签），比本脚本新就下载那个版本的脚本执行，否则用本脚本，不会降级；参数里去掉 `--latest` 再转交，旧版本脚本也能接。不能和 `HQ_REF` 同用（退出码 2），查不到版本退出码 5。`--help` 加“版本”一节。
  - `install.sh` 新增重复安装检查（`dup_notes`），`--list` 和 `--update` 末尾输出：同一类目录个人和项目各有一份时，提醒 Claude Code 个人优先、项目副本本机不生效、辅助脚本先用个人副本，版本不同时写明本机实际跑的版本；`~/.claude/plugins/cache` 里有 hq-orchestrator 插件时，提醒插件要在 `/plugin` 里更新、和副本并存会出现两套技能。`--list` 首行显示脚本版本和来源；`--update` 结束时提示重开会话（或 `/reload-skills`）和提交项目副本。
  - 新增 `skills/hq/references/update.md`：`/hq --update` 流程（判断安装方式 → 按副本版本的标签下载安装脚本 → `--list --latest` 预检 → 项目和个人范围各 `--update --latest` → 汇报版本变化、CHANGELOG 摘要、子代理模板、重复安装、生效方式，问用户是否提交）。项目副本有未提交改动时先问；不能联网按 `blockers.md` 处理；插件安装只告诉用户 `/plugin` 命令。`SKILL.md` 加“升级”一节（只指向该文件，`/hq update …` 不带 `--` 仍按普通目标处理）和描述里一句。
  - `tests/test_install.sh` 新增 9 项：`--latest` 升级到最新（9.10.0 > 9.9.0 数字比较）、不降级且忽略非 `vX.Y.Z` 标签、管道运行、查不到版本、与 `HQ_REF` 冲突；个人与项目重复、版本不同、单份不误报、插件并存。
  - README（中英）：命令速查加 `/hq --update`；参数表加 `--latest`；升级章节以 `/hq --update` 为首选，一行脚本和项目副本命令加 `--latest`；“避免重复安装”按 Claude Code 官方技能文档改正（个人与项目同名时个人优先、项目副本被遮蔽，原写法“读到两个同名 `/hq`”有误；插件与副本两套都加载；`~/.hq/skill-path` 让其他副本用个人副本的脚本；只有“插件 + 副本”多占 token）。版本号 0.14.0。
- **原因/假设**：按项目装的副本要逐个项目升级，原来要记一长串 curl 参数，而且 `--update` 只升到正在运行的脚本版本，用户用旧标签的命令“升级”后版本其实没变。个人副本会静默遮蔽项目副本，升级了项目副本本机仍跑旧版，用户很难发现。核心逻辑放进安装脚本，任何宿主和终端都能用、能测；`/hq --update` 只做薄包装，`SKILL.md` 只加一行，不增加每次调用的上下文。预期：升级不再需要查 README；重复安装在升级或 `--list` 时就被发现。
- **验收指标**：全部测试通过；之后的复盘中不再出现“本机跑的 hq 版本和项目副本不一致”导致的问题。
- **验收判定**：不适用：安装流程改动，人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.13.0（2026-12-05）

### 不再支持 Gemini CLI
- **改动**：
  - 删除：宿主文档 `skills/hq/references/hosts/gemini.md`、W 通道后端 `backends/gemini.sh` 与假 CLI、子代理模板 `adapters/gemini/`、扩展清单 `gemini-extension.json`、扩展命令 `commands/*.toml`。
  - `install.sh`：去掉 `gemini` 宿主（登记表、技能目录、子代理目录、检测、帮助、卸载提示）；`--host gemini` 报错并说明已移除。`cli-worker.sh --cli gemini` 不再可用。
  - `SKILL.md` 宿主识别、W 通道 CLI 名单、`worker_clis`；`runtimes.md`、`calibration.md`、`hosts/generic.md`、`metrics-schema.md`、`playbook-template.md`；9 个技能的 find 路径去掉 `~/.gemini/skills`、`~/.gemini/extensions/...`、`.gemini/skills`。
  - `assist-config.py`、`metrics.py`：CLI 和宿主名单去掉 gemini（旧数据里的 `host: gemini` 导出时记为 `other`）。`gemini-` 开头的模型名照常识别（经 OpenCode 等仍可能用到 Gemini 模型）。
  - README（中英）、CONTRIBUTING、SECURITY、`.claude-plugin/` 描述与关键词同步；`docs/design-*.md` 加说明，正文保留作设计记录。
  - 同期曾短暂加入 Antigravity（`agy`）支持（71dfc2d..5c68b66），按用户决定整体撤回（f4943f0），未发布。
- **原因/假设**：用户决定不再支持 Gemini CLI（已由 Antigravity 取代，用户本机已删除），也不支持 Antigravity。去掉没有实机验证、无人使用的宿主，减少维护面和文档噪音。
- **验收指标**：`grep -rni gemini` 只剩模型名、历史记录和设计记录；全部测试通过。
- **验收判定**：不适用：移除功能，人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 升档无效时换方案；`max` 例外收紧；dsh 后端显式 `--env-file` 优先
- **改动**：
  - `calibration.md` 规则 5 新增“升档无效时”：高一档与当前档模型和深度完全相同（如 dsh 的 T3、T4）或已是 T4 时，不新开同配置会话重试，改为先调研或拆小、交给已授权的更强跨厂商模型，或列为卡住项；`flags` 记 `escalation:noop`（`metrics-schema.md`、脱敏导出白名单同步）。`SKILL.md` 第 7 步“卡住”一句指向这条；`hosts/dsh.md` 档位说明补一句。
  - `max` 例外收紧：宿主文档档位表里的 `max` 必须注明是用户的决定和日期才算用户已要求（`SKILL.md` 红线第 7 条、`calibration.md`）。
  - `backends/dsh.sh`：给了 `--env-file` 时改用新的 `backends/dsh-envfile.patch.yml`，不打开凭据存储，以 env 文件里的密钥为准；没给时照旧用桌面端保存的密钥。`hosts/dsh.md` 第 4 节同步；`tests/test_cli_worker.sh` 加 1 项。
- **原因/假设**：审核 dsh 改动时发现三点：dsh 上 T3、T4 配置相同，“升一档”只是重复同一次尝试；`max` 例外对所有宿主生效，只要宿主文档写了 `max` 就算数，口子偏大；dsh 后端打开凭据存储后，桌面端保存的密钥会压过辅助执行者显式配置的 `env_file`，计费可能落到错误的账户。按“显式配置优先于隐式配置”“升档要真的换能力”的原则修正。预期：dsh 上不再出现同配置重试；`max` 只出现在注明用户决定的档位；配了 `env_file` 的 dsh worker 用的就是那把密钥。
- **验收指标**：`escalation:noop` 的任务之后没有同配置的重试（人工核对台账）；`max` 只出现在宿主文档注明用户决定的档位上。
- **验收判定**：不适用：规则修正，样本不足前人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

### dsh 档位表改深度；`max` 红线加“宿主档位表”例外
- **改动**：
  - `references/hosts/dsh.md` 第 3 节档位表：T1 low→high，T2 medium→high，T3 medium→max，T4 high→max（用户决定）。DeepSeek 适配器没有 `medium`；表下补说明：`list_subagent_models` 不支持 `max` 时，T3、T4 退回 `high`。
  - `SKILL.md` 红线第 7 条、`calibration.md` 档位表说明：`max` 仍只在用户明确要求时用。例外：宿主文档第 3 节档位表里明确写了 `max` 的档位，视为用户已要求。PLAYBOOK“选档偏好”由 hq 自己写入，不算。
- **原因/假设**：原表的 `medium` 在 DeepSeek 上不可用（传了报 `UNSUPPORTED_REASONING_EFFORT`）。用户希望 dsh 宿主上 T1 起用 `high`、T3/T4 用 `max`，DeepSeek 成本低（`cost_weight: low`），宁可一次做对。原红线会让模型不敢照表用 `max`，所以加例外；例外只认宿主文档，避免 hq 自己写进 PLAYBOOK 就绕过红线。预期：dsh 宿主上 T1–T4 的一次通过率上升，单任务 tokens 上升但总返工下降。
- **验收指标**：dsh 宿主的 run 中，T1–T4 task 的一次通过率高于改动前同档位（样本各 ≥ 5）；`max` 只出现在 host 为 `dsh` 的 T3/T4 task 上（人工核对台账）。
- **验收判定**：不适用：样本不足前人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

### W 通道新增 dsh 后端（`cli-worker.sh --cli dsh`）
- **改动**：
  - 新增 `skills/hq/scripts/backends/dsh.sh` 和 `backends/dsh.patch.yml`：底层是 `dsh headless --json --permission-mode <档> --approval-policy never -`。headless 没有 `--model` 参数，后端用 `--patch` 覆盖 `agent-default-model`，`--model` 可写 `<provider>/<model>`。思考深度只接受 `off`/`low`/`high`/`max`，`medium` 按 `high` 跑并记入 notes。覆盖层同时打开凭据存储，桌面端保存的密钥可以直接用。`workspace-write` 由 cli-worker 在沙箱外代提交；不用 `--add-dir <.git>`，避免放开钩子。用量把每步 `status.usage` 相加（input + output + cache_write）。PATH 里没有 `dsh` 时，依次用 `HQ_DSH_BIN` 和 macOS 桌面版自带的 CLI。
  - `tests/fixtures/fake-cli/dsh` 和 `tests/test_cli_worker.sh` 新增 10 项断言：参数、模型传递、用量、深度映射、沙箱闸门、代提交、失败。
  - `assist-config.py` 的 `KNOWN_CLIS`、`metrics.py` 的 `ASSIST_NAMES` 加上 `dsh`。
  - 同步 `references/runtimes.md` W 节（接口和映射表）、`SKILL.md`、`README.md`/`README.en.md`、`hosts/dsh.md` 第 3 节深度说明、第 4 节 W 通道、第 5 节第 4、5 项。
- **原因/假设**：dsh 宿主之前没有 W 通道，要真正进程隔离时只能借用 codex、claude（跨厂商，需授权）。dsh 的 `workspace-write` 是系统级文件沙箱，比 opencode、cursor 的“全自动批准”更安全。预期：dsh 宿主（或开了 `worker_clis` 的其他宿主）能用 DeepSeek 模型跑隔离 worker，用量能自动记账，不再填 null。
- **验收指标**：`channel` 为 `W` 且 model 以 `dsh:` 开头的 task，tokens 非 null 的比例 ≥ 0.9，且一次通过率不低于同档位 A 通道 task（人工核对台账，样本 ≥ 5）。
- **验收判定**：不适用：样本不足前人工核对
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 宿主文档第 6 节“能力缺口补救”在真实 CLI 上核实（codex、opencode、gemini、dsh）
- **改动**：
  - `references/hosts/codex.md` 第 6 节（codex-cli 0.172.0 实测）：确认 workspace-write 沙箱默认不联网（连本机代理也被挡），`sandbox_workspace_write.network_access = true` 能放行，补只对单次运行生效的 `-c sandbox_workspace_write.network_access=true`；去掉不存在的 `env_file`，改为环境变量（实测会传进沙箱）和 `codex login`/`--with-api-key`；权限放行补会话内 `/permissions`、`--add-dir`，注明 `-a` 只有交互式 `codex` 有，`codex exec` 要用 `-c approval_policy=...`。
  - `references/hosts/opencode.md` 第 6 节（opencode v2.2.6 实测，项目级临时 `opencode.json`）：配置键改为 `permissions` 规则数组（`{action, resource, effect}`；旧 `permission` 仍生效但已标弃用），新写法里命令工具叫 `shell`（写 `bash` 不生效）；补拒绝原文、`opencode run` 遇 `ask` 自动拒绝、OpenCode 无网络沙箱、`opencode auth login`；不建议 `--auto`。
  - `references/hosts/gemini.md` 第 6 节（Gemini CLI 0.45.0）：沙箱网络用安装包自带 seatbelt 配置实测（默认 `permissive-open` 能联网，`*-proxied` 档挡外网，用 `SEATBELT_PROFILE` 切换）；权限放行改为 `--approval-mode` 与策略引擎（`~/.gemini/policies/`、`.gemini/policies/`、`--policy`，`--allowed-tools` 已弃用），补非交互模式拒绝原文；密钥补 `GEMINI_API_KEY`/`GOOGLE_API_KEY`/`.env`。审批和密钥部分按源码核实，未端到端实测（Google 个人免费档报 `UNSUPPORTED_CLIENT`），已在文档注明。
  - `references/hosts/dsh.md` 第 6 节（DeepSeek Harness 桌面版 0.2.2-rc.5 自带的 CLI，`dsh headless` 加临时 `DSH_HOME` 实测）：沙箱只管文件写入、不限网络（bash 工具 `curl` 实测 200），去掉“在 dsh 配置里放行网络”的写法；权限补拒绝原文、`/permission`、`--permission-mode`、`--approval-policy`，headless 没有审批通道时提权直接报 `SANDBOX_ESCALATION_UNAVAILABLE`，推荐只放行单个目录的 `--add-dir`（实测生效）；密钥补 `DEEPSEEK_API_KEY` 的来源和优先级（headless 默认不用桌面端保存的凭据），实测父进程普通环境变量能传进 bash 工具，`DSH_` 开头的会被替换；注明 CLI 在 app 包内、不在 PATH。
- **原因/假设**：v0.12.0 新增的各宿主第 6 节里，codex、opencode、gemini、dsh 的设置写法未经实机验证，其中 codex 的 `env_file`、opencode 的 `permission`/`bash` 键名、gemini 的放行方式、dsh 的“在配置里放行网络”与当前版本不符。用户照着错误写法放行会失败，缺口处理就会卡住或被迫降级。预期：在这四个宿主上遇到网络、权限、密钥缺口时，按文档给出的放行方式一次就能生效。
- **验收指标**：在 codex、opencode、gemini、dsh 宿主上的 run 中，`capability_gaps` 的 `resolved_by` 为 `user` 的缺口，没有因“文档写的放行方式不对”而再次被拒或改走降级（人工核对台账“能力缺口”区）。
- **验收判定**：不适用：文档核实
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.12.0（2026-12-05）

### 能力缺口协议：缺联网、密钥、用户电脑、账号、工具、权限时主动告诉用户并给出可授权的补救方案，不跳过、不悄悄降级
- **改动**：
  - 新增 `references/blockers.md`：7 类缺口（network 含“能搜不能打开原文”、credential、local、purchase、tool、permission、host）及各自补救手段；5 个抽象补救能力（request_env_change、request_credential、attach_local_machine、handoff_local_session、request_purchase）；处理原则（区分质量缺口和效率缺口；能自助补救的直接发起审批；补救不了按停止条件 4 告诉用户，推荐项第一、写代价和耗时；降级只在用户明确选择后才做并显著标注；购买只说明不代买；红线不放松）；能力预检；质量门槛；告知格式；台账与记录；两个推演示例。
  - 新增 `references/handoff-template.md`：本地会话交接提示词（仓库与分支、拉取命令、背景文件、任务优先级、红线含购买和反爬规则、个人信息边界、检查命令、推送同一分支且冲突合并不强推、总结格式、“回到原会话说继续”）。
  - `SKILL.md`：第 1 步新增“能力预检”（用子任务实际会用的同一工具验证，只拿到搜索摘要不算联网）；第 2 步计划通知附能力缺口；第 4 步连不上用户电脑时生成交接提示词；第 8 步 PARTIAL/BLOCKERS/依据不足的产物不流向下游；第 10 步汇报固定一节“能力缺口与需要你授权的事项”；停止条件新增第 4 类；权限被拒规则补“写清用户怎样放行”；常驻模式 `needs_local` 待办与“继续”时先审核本地改动；台账新增“能力缺口”区；run 记录加 `capability_gaps`。降级模式改为在计划通知里说明（效率缺口）。
  - `references/brief-template.md`：子会话开始前验证所需能力，缺口不降级、写进新字段 `BLOCKERS`。`scripts/scale.py delivered`：认识 `BLOCKERS` 字段，写了实际缺口的交付判为未交付（`section_with_blockers`），`tests/test_scale.py` 加用例。
  - `references/hosts/*.md` 各加第 6 节“能力缺口补救”：claude-code 云端写 get_environment → create_environment（personal、最小主机清单、network_only）/ update_environment / switch_environment、request_credential、list_computer_folders/request_computer_folder、交接，以及权限被拒时的放行方式；codex、dsh、opencode、gemini、generic 写各自可用的手段（没有自助审批的写“请用户放行 / 本地交接”，设置写法未实机核实的已注明）；deepseek、kimi 指向主宿主。`runtimes.md` 抽象能力表补 5 项。
  - 阶段技能统一说法：`common.md` 第 7 节不能联网一律按 blockers.md，新增“依据不足不流转”；`hq-prd` 第 2 节“不能联网就跳过”改为先补救、用户选择后才 `--no-research`；`hq-research` 第 2 节选项补专用环境和本地交接；`hq-arch` a2 去掉“能联网时才查”的静默降级；`hq-design` 没有 Playwright 时先补救、用户同意后才“未自动走查”（`prototype-schema.md` 同步）；`hq-launch` 需要账号、真机、生产环境的项先连用户电脑或交接，不用模拟代替；`hq-blueprint` 开始通知列出预检缺口。
  - `metrics.py`：新增 6f“能力缺口”小节和 JSON `capability_gaps`（缺口数、按 kind/补救方式/解决方式分布、降级交付数、未经同意的降级交付数）；出现未经用户同意的降级交付时给 strong 信号；脱敏导出只留枚举和布尔。`metrics-schema.md` 同步；新增 `tests/test_metrics_capability_gaps.py`（30 项）。`hq-retro` 检查清单新增第 18 条“能力缺口”。
  - README（中英）停止条件改为四类并说明能力缺口处理；版本号 0.12.0。
- **原因/假设**：boss-recruit-assistant（hq 0.11.2，Claude Code 云端会话）侦察时已发现只能搜索、打不开原文，主会话仍派出竞品调研，子任务靠搜索摘要写报告（PARTIAL），主会话提一句就继续写需求文档；用户主动授权联网后才建专用环境，核查发现 65 条里 4 条不实、C-05 选错竞品、差异化结论要改写，返工两份文档。原规则“能搜不能抓算不能联网”只在阶段规则里，`hq-prd` 与 `hq-research` 说法矛盾，停止条件没有“能力缺口”，补救手段只写了“换会话或 --offline”，宿主实际有的建专用环境、request_credential、连接用户电脑、本地交接都没用上。预期：缺口在侦察时发现、第一份计划通知就给出补救选项并自助发起审批，未经同意的降级交付归零，因依据不足造成的下游返工减少。
- **验收指标**：未经用户同意的降级交付数 = 0（`metrics.py` 6f）；记录了 `capability_gaps` 的 run 中，缺口在侦察阶段（第一份计划通知前）发现的比例 ≥ 80%（人工核对台账“能力缺口”区）；因上游依据不足返工的下游产物数 = 0（人工核对）。
- **验收判定**：`capability_gaps.degraded_unapproved <= 0 n>=3 since=0.12.0`
- **状态**：待验证
- **复盘报告**：无（人工改动，来自用户反馈和 boss-recruit-assistant 运行记录）
- **复盘记录**：2026-12-27 待人工核对：`degraded_unapproved=0 (n=12)` 已达标；但 12/12 均写 `[]`（0 实际缺口），台账登记的 3 项缺口未写入 run 行
- **复盘记录**：2026-12-29 样本不足：run 行缺 capability_gaps，10 项 resource_exhausted 未入运行记录
- **复盘记录**：2026-12-30 待人工核对：degraded_unapproved=0 (n=3)，r1g/r1h 登记 7 个缺口（6/7 侦察期），r1b–r1f 5 个 run 缺 capability_gaps
- **复盘记录**：2026-12-30 样本不足：x-wallet 20261229-0150-v1-batch n=81 → 106；Wave 5 key06-pr1b 新增工具链缺口（Gradle 离线 jar、CocoaPods 1.16.2 vs 1.17.0、无 iOS 模拟器，verify_pass=partial），未写入 run.capability_gaps
- **复盘记录**：2026-12-31 样本不足：填报 run 5 → 7（degraded_unapproved=0），但 r1l 2 个缺口写成纯字符串被静默忽略
- **复盘记录**：2026-12-31 待人工核对：Vaultia 未经同意降级 0（n=31）；缺发现阶段的时间戳，算不出“侦察阶段 ≥ 80%”；agy 沙箱拒读 .git、异机 disp-f64c2709 中断都是执行期才暴露
- **复盘记录**：2027-01-01 待人工核对：x-argus degraded_unapproved 为 0（15 个 run），共记到 2 个缺口，但记录里看不出是不是在侦察阶段发现的
- **复盘记录**：2027-01-02 样本不足：`degraded_unapproved=0 (n=25)`，仍受 `b28-gap` 隔离阻塞

## v0.11.2（2026-11-30）

### 复盘数据口径：一次通过率只算已审核任务，关键字段覆盖率不足时报“数据不足”
- **改动**：
  - `scripts/metrics.py`：一次通过率的分母改为有 `review_outcome` 的任务（`reviewed_n`），没有审核结论的单列“未审核”（`unreviewed_n`），其中 `verify_pass` 为真、`attempts` ≤ 1 的另列“已验证未审核”（`verified_unreviewed_n`）；3a–3d 加这两列，各表备注写“未审核 N 条”；适用于按档位/模型/宿主/辅助、计划、版本、规则标记、打分维度的全部一次通过率，以及“一次通过率 < 60%”、降档、规则 9/11 信号和 `--check-changelog` 的样本量。
  - `scripts/metrics.py`：1b 字段覆盖率先列 8 个关键字段（tier、model、effort、kind、verify_level、verify_evidence、issues、review_outcome；新增 model、effort、kind、verify_evidence 的统计）。关键字段覆盖率 < 50% 时，质量门槛表对应列写“数据不足”而不是 0%，备注写明字段和覆盖率；依赖它的信号不进第 7 节（JSON 移到 `suppressed_signals`），第 7 节末尾提示条数和字段。总览单列“有 task 行但没有 run 行的 run”（`overview.runs_without_run_record`）。
  - `references/metrics-schema.md`：同步上述口径。`SKILL.md` 第 9 步：审核、集成、修复任务也各写一条 task 行，每批收尾必须写 run 行，写完用 metrics.py 确认关键字段覆盖率（原行改写，行数不变，307 行）。
  - 测试：新增 `tests/test_metrics_review_coverage.py`（21 项）；`test_metrics_quality.py` 里 4 个“稀疏信号仍保留”的用例改为断言不输出。
- **原因/假设**：opc-forge 复盘（2026-11-26，4 次运行、约 130 条任务记录）审核覆盖率约 22%，未审核任务被算成未通过，所有档位都报“一次通过率 < 60%”的假信号；首轮复盘时 issues、verify_evidence 覆盖率为 0%，约 35 个任务没有记录，报告却显示 0% 而不是“没有数据”。预期改后不再出现因缺审核结论造成的整列低通过率，低覆盖时明确显示“数据不足”，并促使主会话补全记录。
- **验收指标**：下次复盘关键字段覆盖率 ≥ 90%；报告中不再出现由缺少审核结论造成的整列低通过率（人工核对 3a/3b 的“未审核”列与第 7 节）；低覆盖时报告显示“数据不足”。
- **验收判定**：`coverage.fields.issues.rate >= 0.9 n>=20`；`coverage.fields.verify_evidence.rate >= 0.9 n>=20`；`coverage.fields.review_outcome.rate >= 0.9 n>=20`
- **状态**：已撤回（2026-12-24 复盘：效果未达到，代码保留；issues 覆盖 75%，目标 90%，n=144；verify_evidence 100%、review_outcome 96% 已达到。只撤回效果声明，代码和字段保留）
- **复盘报告**：opc-forge 复盘（2026-11-26，报告在该项目 `.hq/retro/` 下，不在本仓库）

## v0.11.1（2026-11-29）

### 本地优先的检查与合入：不为小改动各跑一次全量，不触发 GitHub Actions
- **改动**：
  - `references/playbook-template.md`：授权区新增 `ci` 段（`prefer: local | github` 默认 local、`push_triggers`、`push_policy`）；`merge_default` 可取 `hq`（主会话按安排决定合到哪个分支，含 main，不开 PR），`open_pr` 可取 `never`。
  - `SKILL.md`：第 1 步新增“CI 触发规则”（读工作流 `on:`，发现 push/pull_request/schedule 自动触发就在首次汇报告知费用影响并建议改成只手动触发，改工作流需授权）；第 6 步加“create_session 超时先列出子会话确认再决定是否重派”；第 8 步第 4 条改为普通任务也按组归并（doc 与小改动看 diff 即合，普通代码攒组后统一校验，high 级仍逐条复跑并独立审核，全量只在一组合完、推主干前、发版前跑），推送按 `ci.push_policy`，`ci.prefer: local` 时不手动触发 workflow、不为跑 CI 推额外分支或开 PR；第 6 条与授权配置同步 `hq`、`never`。
  - `references/brief-template.md`：验证级别必填，默认写入“只跑受影响部分、不跑全量、不触发 GitHub Actions、不开 PR”。
  - `references/hosts/*.md` 无与此冲突的说法，未改。
  - 净增约 13 行（skills 下 +21 −8，不含 CHANGELOG）：`ci` 段和 CI 触发规则是全新规则，归并一条改写原有“分片任务改为”的内容而非追加。
- **原因/假设**：一次常驻运行里，几个很小的改动（改枚举、改超时数字）各自单独跑约 40 分钟全量，子会话也自己跑全量；工作流用 push/pull_request/schedule 自动触发，Actions 按量计费，插件不知道这点；还出现过一次重复派发（两个会话写同一分支）。原先“攒组合入”只写在分片任务里。没有运行数据，所以只改文字规则、不加脚本。预期每个合入任务摊到的全量次数下降，不再产生 Actions 费用和重复派发。
- **验收指标**：每个合入任务平均摊到的全量测试次数 ≤ 0.5；`ci.prefer: local` 时每批手动触发的 Actions 次数 = 0；重复派发次数 = 0。
- **验收判定**：暂无（metrics.py 尚未记录这三项，先人工从运行记录核对）
- **状态**：待验证
- **复盘报告**：无（人工改动，来自用户反馈）

## v0.11.0（2026-11-27）

### 事后审核：精简分片监控，修复自写代码的边界问题和脱敏导出的隐私泄露
- **改动**：
  - 对 `4001ddf..b3ead43`（约 8,200 行，3 小时内完成）补做三路只读审核：设计必要性（opus/high）、`scale.py` 与 `metrics.py` 自写部分的正确性（sonnet/high），汇总见 `.hq/retro/2026-11-27-review.md`。用户选方案 A：精简 + 修。
  - `scale.py`（1458 → 约 940 行）：删除 `monitor`、`calibrate`、`thresholds`、`label`、`full-gate` 和 PLAYBOOK 阈值读写、三项拆分合理性检查；保留 `shards`、`straggler`（新增批次级 `replan`）、`progress`、`delivered`、`test-scope`、`merge-group`、`locate` 并修复审核发现的问题（片数 ceil 浮点多切、掉队边界浮点误判、再拆超过剩余单元、空 STATUS 崩溃、点开头路径匹配不到、同名测试文件误怪分片等）。片数公式：`--limit` 必填，默认不预留槽位（`--reserve`），输出 `needed_limit`，上限不够时提示请用户提高。交付判定接受多行 VERIFY（子会话常这样写，旧判定把已交付判成未交付），其他字段行结束 VERIFY。
  - `metrics.py`：删除 4c（监控）和 `--changelog-stats`；修复脱敏导出把自由文本带出去（`billing:SECRET` 等，flags 后缀改为封闭名单）、枚举字段为列表时导出崩溃、merge 记录读两处时翻倍、单元耗时误差/表达式/质量护栏的浮点边界、验收判定样本数取错字段与缺样本时误判达到、版本参数写错时被静默忽略、代码块里的标题被当成条目等；`suggest_shards` 与 `scale.py shard_plan` 用同一公式并有一致性测试；报告小节按编号排序，旧数据不出 3f/3g。
  - `scale-out.md` 第 7 节“推迟的功能”：写明推迟了什么、为什么（没有运行数据、与已有规则重复、主会话每次巡检多 35–50 次调用）、各阶段的触发条件，旧实现见提交 `b3ead43`。
  - `SKILL.md`：分片时必须给并发上限，上限不够按停止条件 2 请用户提高；分片巡检只读最近几条事件的进度行，掉队再拆或重新规划，空转发一次提醒，不另做阈值监控；分片任务因工作量大而慢不算卡住，交 PARTIAL 后再拆、不升档（说明模板同步，解决“2 倍自停→升档”绕开再拆）；批量合入只用于分片任务；删去监控记录、标注、校准。`hosts/claude-code.md`：`list_events` 只取最近 5 条。`hq-retro`：删去阈值校准一步和 changelog-stats；验收判定能写就写。README 中英文同步。净行数：SKILL.md 不变（298）。
  - 整批独立审核（PASS_WITH_FIXES）后再修：说明模板第二处“超过 2 倍就停”补上分片例外（原 major），辅助执行者熔断不再把分片的“慢”算失败，分片不派给 A 通道，`--limit` 取各上限的最小值、以 `needed_limit` 判断是否请用户提高，超 2 倍按 `straggler` 结果处理；交付判定修正上一步引入的回归（`VERIFY: 待补记` 后跟一行散文被判已交付），同一行有值只看同一行、续行只认列表或命令行、字段名限定为真实交付字段；`locate` 只共享第一段目录不算证据、补 Maven 镜像、无候选时全部分片为嫌疑；`replan` 优先并按它计算剩余槽位；溢出报错；脱敏导出的 `model`、`assist` 改为封闭形状，防止带出自由文本；空转取任意类型的最新事件时间。
- **原因/假设**：用户追问 3 小时的改动是否都审过、是否必要。答案是约 5,000 行自写代码没有独立审核、必要性从未评审；审核后确认约一半功能违背插件自己的证据门槛（零运行数据就建了监控、限频、校准），默认并发 4 会原样复现原事故，校准同一份数据连跑会越调越松，导出有隐私泄露。预期：保留部分在真实运行中可用、主会话负担降到每次巡检多 12–25 次调用；推迟部分等数据触发再做。
- **验收指标**：首个真实分片批次的片数不再被默认上限压成 4；复盘导出中没有自由文本；推迟功能的触发条件在复盘中被检查。
- **验收判定**：不适用（还没有分片运行数据）
- **状态**：待验证（自测通过：全部 Python 与 shell 测试；整批独立审核见下一步）
- **复盘报告**：`.hq/retro/2026-11-27-review.md`

### 复盘小改进：验收判定分“可机器判定 / 不适用”、监控标注来源、审核等待驱动巡检间隔
- **改动**：`metrics.py --changelog-stats` 把“带验收判定”拆成“可机器判定”（判定行里有表达式，`checkable`）和“判定写了不适用”（`not_applicable`），`judged` 保留为两者之和；报告 4c 新增“标注来源 规则/审核/用户/其他/未标”和“规则标注占比”（JSON `label_sources`、`rule_label_share`），脱敏导出保留 `label_source` 枚举。`SKILL.md` 第 7 步：审核等待中位数偏高时按它缩短巡检间隔，宿主能通知完成的改用通知。`hq-retro/SKILL.md` 第 18 项改用“可机器判定”占比，并看标注来源。`metrics-schema.md` 同步。“第 1 批常驻”条目的验收判定从“不适用”改为可判定的 `rule_label_share` 表达式。测试 `tests/test_metrics_batch4.py`。
- **原因/假设**：原来写“不适用”的条目也算“带验收判定”，统计虚高（第 1 批复核发现）；规则标注占比是“不自评”是否落地的直接指标，之前算不出来；审核等待指标有了，但没有对应动作。
- **验收指标**：`--changelog-stats` 的可机器判定占比逐版上升；复盘报告里规则标注占比可见。
- **验收判定**：不适用（统计口径改动，本身没有运行数据指标）
- **状态**：已撤回（2026-11-27 事后审核方案 A：`--changelog-stats` 删除，4c 标注来源随监控推迟，第 7 步“审核等待驱动巡检间隔”删去；见“事后审核：精简分片监控”条目）
- **复盘报告**：无（常驻第 4 批，run 20261127-1430-small）

### 恢复丢失的规则，补回从未进主线的 v0.3.3 修复
- **改动**：
  - 审计 `skills/hq/SKILL.md` 全部历史（31 个提交、约 90 条被删内容）：没有因 260 行规则压缩而丢失的功能；改写中漏掉 1 条、疑似 3 条，本次恢复：第 2 步恢复任务粒度上限“约 15–120 分钟，超过的要拆”（v0.2 改写时漏掉，“按计划执行”里“拆大任务”的引用因此落空，数值与 `/hq-plan` 对齐）；第 10 步汇报加“因资源不足停掉或排队的任务”；9 个技能文件的 find 查找列表补 `~/.codex/skills`、`.codex/skills`（`adapters/skill-dirs.tsv` 有这个安装位置）；`hosts/claude-code.md` C 通道写明派给 A 子代理的说明要带 `_host`。
  - v0.3.3（`ff29854`，2026-11-25 复盘后的 8 项修复）只在旧分支上、从未合进主线，其中 7 项在主线上不存在。按当前代码重新实现：`found_issues` 把审核发现的问题归到来源任务（指向审核任务自己的算未归因），`verify_pass` 允许 `"partial"`（到位率只算 true），run 新增 `plugin_version_at_start` 且按版本切分优先用它，分组表与开销表显示有值数，降档信号改为只看低风险任务、用时比按 run 中位数归一化（中位数 ≤ 0 的 run 跳过，阈值留 1e-9 容差；**旧规则废弃**，`tests/test_metrics.py` 两条断言和 `test_metrics_quality.py` 的 `test_full_pass_signal` 按新规则调整），`followups` 待修追踪（报告 6e），脱敏白名单同步。`SKILL.md` 第 8、9 步和“自主决策与停止条件”写入这些记录要求，并恢复“被权限检查拒绝的操作不重试、不绕过，交给用户”；`brief-template.md` 把这条写给子会话，并与“发回报被拒时不停下等”分开写。测试 `tests/test_metrics_v033.py`（29 项）。第 8 项（`--host all` 不重复装 dsh）已由后来的安装改动实现，不再处理。
  - `SKILL.md` 净增 2 行（298 行）：粒度上限、记录字段、权限拒绝规则都是主会话每次执行或记录时必须看到的，按软规则写明原因。
- **原因/假设**：用户要求审核 260 行规则是否导致技能缺失；审计没找到这类缺失，但发现一条改写遗漏和一批从未合入的修复，其中权限拒绝规则涉及安全。预期：大任务被拆开（审核 diff 变小、卡住减少）；审核问题计到真正引入它的任务，档位校准更准；降档信号不再被跨 run 的用时差异和高风险任务误导。
- **验收指标**：复盘报告里审核归因数 / 审核发现问题数 ≥ 80%；单个子任务 actual_min > 120 的比例下降；被权限拒绝后重试或绕过的次数 = 0（审核时检查）。
- **验收判定**：不适用（多数是记录口径与流程规则，尚无对应字段的运行数据）
- **状态**：待验证（自测通过）
- **复盘报告**：无（常驻第 2、3 批，run 20261127-1330-audit-260、20261127-1345-restore）

### 第 1 批常驻：监控触发规则标注、复盘置信度与数据完整度、新指标；取消 SKILL.md 硬性行数上限
- **改动**：
  - `scale.py label`（新子命令）：按规则给监控触发记录标 `effective`/`false_positive`（`label_source: rule`），按规则补记两类漏报（时长 > 2 倍预估却没有 duration_ratio 触发；合入校验失败却没有 failure_rate 触发），判不了的进 `unlabeled` 交独立审核；比较带 1e-9 容差，`action_taken`/`located`/`rerun_passed` 只认明确值，输入类型不对时退出码 2。`scale-out.md` 第 9 节写明 outcomes 字段和规则表；`hq-retro/SKILL.md` 第 8 步改为“先 label、剩下的交独立复盘子代理，主会话不自评”；`metrics-schema.md` 补 `label_source`、`label_reason`。测试 `tests/test_scale_label.py`（46 项）。
  - `metrics.py`：比例信号加 Wilson 95% 区间和 `confidence`（strong/weak，md 标“弱”），按档位/模型表加区间列；新增 1b 字段覆盖率，依赖字段覆盖 < 50% 的信号标 `data: sparse`；新增 `--changelog-stats`（按版本统计状态数、已验证率、撤回率、带验收判定占比；无法解析的版本标题如 `v0.1.x` 单列，不再并入“未发布”，`--check-changelog` 同样受益）；新字段 `score`、`independent_review`、`review_wait_min` 与报告 3i（按打分维度）、6d（独立审核）、效率表“审核等待”列及三个信号，脱敏白名单同步。测试 `tests/test_metrics_quality.py`。
  - `hq-retro/SKILL.md`：证据门槛加“只有 strong 信号能作建议依据、sparse 先补字段”；复盘清单加第 17（选档维度与独立审核）、18（复盘成效，`--changelog-stats`）项；“SKILL.md 不能超过 260 行”改为软规则：先删重复，仍变长的在 CHANGELOG 写明原因，硬性规则不搬出 SKILL.md。
  - `SKILL.md` 第 9 步：记录 `score`、`independent_review`、`review_wait_min`；标注按 `scale-out.md` 第 9 节。净增 1 行（296 行），原因：新字段必须在记录时就写，放在参考文件里主会话会漏记。
  - `hosts/claude-code.md`：A 通道合入按交付报告的 BRANCH 分支，不按宿主返回的 `worktree-agent-*` 分支（本批 t4 误合了停在基线的空分支，已纠正）。
- **原因/假设**：阈值校准依赖触发标签，原先由主会话自评；小样本信号被当成建议依据；字段缺失时信号悄悄只基于少数记录；选档 5 维、独立审核触发条件、巡检间隔三条规则没有数据可验证；260 行上限来自 v0.1 的初始假设、没有依据，压缩 SKILL.md 有让主会话漏读规则的风险（用户叫停了压缩任务）。
- **验收指标**：复盘报告里 `label_source: rule` 的触发占比 ≥ 60%；复盘建议里依据 weak 或 sparse 信号的条数 = 0；规则 9、11 和 5 维打分在样本 ≥ 5 后各得到一次 strong/weak 结论；`--changelog-stats` 的撤回率出现在每次复盘报告里。
- **验收判定**：不适用（规则标注与校准已推迟，`rule_label_share` 字段已删除）
- **状态**：待验证（部分撤回：`scale.py label` 与 hq-retro 第 8 步校准随监控推迟；置信区间、覆盖率、3i/6d 等统计保留，待验证）
- **复盘报告**：无（常驻第 1 批，run 20261127-1500-retro-next）

### 复盘：按版本切分、机器判定验收、规则标记、验证分级漏网、常驻推荐采纳率
- **改动**：`metrics.py` 新增 `--since-version` / `--before-version`（按 `plugin_version` 只看一段），报告新增 3f 按插件版本、3g 按验证级别（漏到合并/用户的问题、漏网 major）、3h 按规则标记（含“(无标记)”基线）、6c 常驻模式推荐（推荐过的批数、下一批采纳数、采纳率、完工声明数）和对应信号；新增 `--check-changelog`：解析 CHANGELOG“待验证”条目里的 `- **验收判定**：` 表达式（字段路径、比较、数值、`n>=`、`since=`/`before=`，支持 `[字段=值]` 选择和 `median(...[*]...)` 聚合），按版本切分数据判定“达到 / 未达到 / 样本不足 / 无法解析”，并带质量护栏（改动后返工率高出 5 个百分点以上即判未达到）。task 新增 `flags` 数组，规则标记（`bias:+1(…)`、`downgrade:user_allowed(-N)`、`rate_limited`、`assist_unavailable:*`、`billing:*`、`effort_env:*`、`tier:not-applied`）从 notes 移到这里；旧数据仍从 notes 识别，`bias:+1(cost_low)` 归为 `bias:+1(tier)`；脱敏导出只保留已知标记。`SKILL.md` 第 3、9 步、`calibration.md` 规则 9/10/11、各宿主文档改为写 `flags`。`hq-retro/SKILL.md`：第 1 步运行 `--check-changelog`，第 3 步有验收判定的直接采用、没有的用版本切分人工对比并注明；复盘清单加第 13–16 项；提示词模板要求新条目写验收判定。CHANGELOG 格式说明加“验收判定”。测试：新增 `tests/test_metrics_retro.py`（12 项）。
- **原因/假设**：评审复盘覆盖面发现：上次改动的前后对比没有按版本切分（默认最近 10 次运行混着新旧版本）；验收指标是自由文本，靠复盘子代理自己理解；规则 9、11 等“待验证”的用户偏好只记在 notes 里，无法统计；验证分级是否漏问题、常驻推荐是否有用都没有指标（后者的字段已在记录却没汇总）。预期复盘对“待验证”条目的判定可复现，规则 9、11 终于能用数据验证或撤回。
- **验收指标**：之后每次复盘里“人工判定”的待验证条目占比逐次下降；`--check-changelog` 的判定与复盘子代理人工复核不一致的次数 = 0；规则 9、11 在 3h 节样本 ≥ 5 后各得到一次“达到 / 未达到”结论。
- **验收判定**：不适用（流程改动，没有对应的运行数据指标）
- **状态**：待验证（自测通过）
- **复盘报告**：无（人工改动，来自对复盘覆盖面的评审）

### 大批量任务：按工作量分片、分层校验、批量合入、主动监控与阈值校准
- **改动**：新增 `skills/hq/references/scale-out.md`（规则说明）和 `skills/hq/scripts/scale.py`（可执行版，子命令 `shards`、`straggler`、`progress`、`delivered`、`test-scope`、`full-gate`、`merge-group`、`locate`、`monitor`、`calibrate`、`thresholds`）。`SKILL.md` 第 2 步加“分片任务”：片数 = min(可用槽位, ⌈总工作量 ÷ 单片目标时长⌉, 单元数)，可用槽位为并发上限减去 20% 预留，固定开销超过单片 30% 时减片；按单元清单均匀切；共享工具先行、共享文件唯一归属。第 7 步加按进度速率估剩余时间、掉队再拆（预计 > 2 倍且剩余 > 2 个目标时长才拆，快完成的不拆），以及主动监控（连续 2 次超阈值或严重级别触发，两级处置，第二级分析按“指标 + 根因”去重、冷却 2 小时、每批 1 次、每天 3 次、非严重批次结束合并、重活进行中顺延）；空转以事件流最新事件时间为准。第 8 步：完成判定改为 `## 交付` 小节标题 + `STATUS: DONE` + 有结果的 `VERIFY:`（或完成文件）；归并改为每次巡检一组合入、一次校验，全量测试只在检查点跑，一起校验失败时定位到具体分片。`brief-template.md` 加分片一节（`HQ-PROGRESS` 进度行、测试范围、共享工具和归属、`SHARED_FIXES`），交付格式加 `## 交付` 标题。`playbook-template.md` 加 `scale_out`、`monitor` 配置和自动校准的阈值区块。`metrics-schema.md` 加分片字段和 `merge`、`monitor` 两种记录。`metrics.py` 新增 4b（并行效率、掉队比、并发利用率、单元耗时估算误差、全量测试次数/耗时/每次覆盖片数、合入组数、建议片数）和 4c（监控触发、各级处置、限频跳过、漏报、分析花费、各阈值有效率/误报率/漏报）两节和对应信号，脱敏导出覆盖新字段；旧数据缺字段时不出这两节、不报错。`hq-retro/SKILL.md` 复盘清单加第 12 项，新增第 8 步校准监控阈值（误报 > 30% 放宽、漏报 > 20% 收紧、单次 ≤ 20%、有上下限、按任务类型、样本 < 5 用全局或默认、用户手动值不覆盖、可回退）。`hosts/claude-code.md` 注明空转看 `list_events` 最新事件时间。监控另加四项拆分合理性检查（`scale-out.md` 7.5）：`split_unit_error`（完成 ≥10% 的分片多数同向偏离单元耗时预估）、`split_uneven`（预计完成时间“最晚 ÷ 中位”，不等跑完）、`split_underused`（运行片数远少于剩余工作能用的片数）、`split_boundary`（文件重叠推迟、改归属外文件、登记 SHARED_FIXES 的分片数）；前三项的处置是用实测单元耗时重算剩余工作的片数，每批各处置一次，第二级分析按 `split:<原因>` 去重。校准支持“越低越差”的阈值，整数阈值每次至少调 1。测试：新增 `tests/test_scale.py`（64 项）。
- **原因/假设**：一次前端原型全站带点击巡检按模块切成 4 片、每片 150 页以上，片内串行，每片 2.5–4 小时，并发上限 20 只用了 4；两片各写一份重叠的浮层巡检脚本、两片改同一共享页面文件导致冲突；每片和合入后各跑一遍全量测试（84 个文件、2,500 多个用例）；中间提交的“交付段待补记”被误判为已交付；监督只看有没有交付，掉队时只能干等。预期同类任务按工作量切成 12–16 片后整批约 1 小时；全量测试次数降到每批 1–3 次；不再出现误判交付和共享文件冲突。
- **验收指标**：拆分合理性检查在批次进行到一半之前触发的比例 ≥ 80%（看 monitor 记录的 ts），其有效率 ≥ 70%；`metrics.py` 4b 节，同类分片任务并发利用率 ≥ 50%、掉队比 ≤ 2、并行效率 ≥ 60%；全量测试次数 ÷ 片数 ≤ 0.5；共享文件合入冲突 = 0；误判交付 = 0；4c 节各阈值误报率 ≤ 30%，第二级分析每批 ≤ 1 次。质量门槛（漂移率、返工率、问题数）不变差。
- **验收判定**：`median(scale_out[*].concurrency_utilization) >= 0.5 n>=3 since=0.11.0`；`median(scale_out[*].straggler_ratio) <= 2 n>=3 since=0.11.0`；`median(scale_out[*].parallel_efficiency) >= 0.6 n>=3 since=0.11.0`
- **状态**：待验证（部分撤回：主动监控、第二级分析限频、阈值校准、四项拆分合理性检查中的三项、全量节点脚本已推迟，见“事后审核：精简分片监控”；其余待验证，未在真实分片任务上运行）
- **复盘报告**：无（人工改动，来自一次真实运行的问题记录）
- **复盘记录**：2026-12-31 样本不足：Vaultia scale_out 仍为 n=0

## v0.10.6（2026-11-26）

### 文档：install.sh --help 重新排版，README 中英文重排结构
- **改动**：`install.sh` 的 `usage()` 改为分组说明：用法、常用示例、装给谁、装到哪、子代理档位模板、预览与覆盖、环境变量（新写入 `HQ_CACHE_DIR`、`HQ_REPO_URL`、`DSH_HOME`、`*_AGENTS_DIR`）、退出码，每个参数和环境变量都带例子；参数错误时只打印错误和“运行 install.sh --help 查看用法和例子”，不再整屏输出说明。`README.md`、`README.en.md` 按“入门 → 使用 → 配置 → 安装与升级 → 复盘与数据 → 参考”重排：开头加目录表、“它解决什么”、精简的快速开始和命令速查表；阶段技能的产出改成表格；辅助执行者拆成“怎么工作 / 能配什么 / 只用一次 / 配一次一直生效 / 终端配置”；安装改为“选哪种方式”表 + 一行脚本（常用命令、参数表、环境变量表、目录布局、子代理模板、安装记录与退出码）+ 其他方式各一小节，“方式 0/0a/0b/1/2/3”改为直接写方式名；升级与卸载合并一节；“包含什么”改为“仓库结构”，按清单、核心技能、阶段技能、参考文档、脚本、适配器与安装、文档测试分组，移到参考部分。Codex 已实机核实的项从待核实清单移出，冒烟测试改用 `--model-map auto`；自测命令改为跑全部 `tests/test_*.sh`。测试：`tests/test_install.sh` 新增 `--help` 覆盖全部参数、每个参数带例子、参数错误只给简短提示。
- **原因/假设**：用户反馈 `--help` 和 README 内容混成一团、不好区分。预期第一次安装的人能按场景直接找到命令，参数说明和 README 不再和脚本实际参数脱节（测试会拦下漏写的参数）。
- **验收指标**：新增参数没写进 `--help` 的次数 = 0（测试保证）；关于安装方式、参数用法的 issue 数下降。
- **状态**：待验证（自测通过）
- **复盘报告**：无（人工改动，来自用户反馈）

### 辅助执行者：在会话里按档配置模型和思考深度，show 逐档列出，README 按“全局 / 指定项目”重写
- **改动**：`SKILL.md`“辅助执行者”：`--save`/`--save-project` 可以带 `--assist-models`、`--assist-effort`（作用于 `--assist` 名单里第一个 profile），新 profile 可带 `--assist-cli`、`--assist-env-file`；新增 `/hq --assist-show`（只看不改）；保存后原样给出 `show` 的结果；`set` 校验失败时把错误告诉用户，不加 `--force` 重试；自然语言等同参数。`scripts/assist-config.py show` 文本输出改为逐 profile、逐档列出模型、思考深度和来源层（用户级 / 项目级），并说明 T3、T4 始终由主宿主做；名单里有未配置的 profile（如 kimi）时，错误信息给出要补的参数；`--auto-models` 遇到没有模型目录的 CLI 时提示手填。README 中英文“配置辅助执行者”改成独立小节：能配什么（平台、只到 T2、每档模型和深度、与宿主的关系、生效顺序）、场景 1 全局、场景 2 指定项目、查看校验、终端用法（附查找脚本路径的命令，原来的 `~/.hq/skill-path` 只在个人范围安装时才有）、旧版项目副本要先升级。`hosts/kimi.md` 第 4 节改为用命令配置。测试：`tests/test_assist_config.py` 新增 show 逐档输出和未配置 profile 的提示。
- **原因/假设**：用户问“全局怎么配、指定项目怎么配”，原文档只给了 `--save` 和终端命令；按档指定模型只能用终端，而 README 里的终端命令依赖 `~/.hq/skill-path`，按项目安装或用插件安装时没有这个文件，命令直接失败。预期用户不离开会话就能配好每档模型，文档按两个场景一步到位。
- **验收指标**：用户为配置辅助手改 `~/.hq/config.yaml` 或 PLAYBOOK 的次数 = 0；`/hq --assist … --save` 后因配置不对被停用（`unavailable:bad_model`）的次数 = 0。
- **状态**：待验证（自测通过）
- **复盘报告**：无（人工改动，来自用户反馈）

## v0.10.5（2026-11-26）

### 辅助执行者：命令一次配好、用户级配置、自动读取 Codex 模型目录
- **改动**：新增 `skills/hq/scripts/assist-config.py`：`models` 读本机 `codex debug models`（失败时读 `~/.codex/models_cache.json`），列出可用模型、支持的思考深度和下线时间；`suggest` 按模型说明把 T0–T4 映射到 小而便宜 / 日常主力 / 最强 三类，避开即将下线和 legacy 模型；`set --scope user|project` 写用户级 `~/.hq/config.yaml`（`$HQ_HOME` 可改）或项目 `.hq/PLAYBOOK.md` 的 `assist` 块，`--auto-models` 只补没填的档位；`show` 显示合并后的设置和来源；`check` 校验模型是否在目录里、思考深度是否被支持、`env_file` 权限。设置三层逐项覆盖：用户级 < PLAYBOOK < `/hq --assist`；PLAYBOOK 的 `use: []` 和 `<占位符>` 视为没填，`use: off` 才关闭。`SKILL.md`“辅助执行者”新增 `--save`（写用户级）、`--save-project`（写项目），没给目标时只保存不运行；第 1 步先跑 `assist-config.py check`，模型或深度不对的 profile 按不可用停用；codex profile 没填模型时按推荐自动选、在台账记 `assist_auto_models` 并提示保存。`install.sh --model-map auto`（仅 codex 模板）用同样的推荐。`playbook-template.md`、`hosts/codex.md`（第 3、4、5 节，xhigh 待核实项改为看模型目录）、`adapters/codex/README.md`、`README.md`、`README.en.md` 同步。测试：新增 `tests/test_assist_config.py`；`tests/test_install.sh` 新增 `--model-map auto`。
- **原因/假设**：用户反馈辅助模型只能手改每个项目的 PLAYBOOK 或每次带 `--assist`，Codex 模型名要自己查。预期配一次就对所有项目生效，codex 模型名不再靠手填或凭记忆，配置错的模型在派发前就被发现。
- **验收指标**：辅助 worker 因模型名或思考深度不对而启动失败的次数 = 0；开启 assist 的运行里，台账出现 `assist_auto_models` 后用户保存配置的比例（复盘时看下一次运行是否还出现同一条）；用户为配置辅助手改 PLAYBOOK 的次数下降。
- **状态**：待验证（自测通过）
- **复盘报告**：无（人工改动，来自用户反馈）

## v0.10.4（2026-11-26）

### 计划清单：新增 hold（暂缓）状态
- **改动**：`references/backlog-schema.md` 的任务 `status` 新增 `hold`，配必填的 `hold_reason`。`scripts/backlog-check.py` 接受 `hold`；`hold` 没写 `hold_reason` 报错；没有 hold 的任务依赖 hold 任务报错（会一直等下去）；hold 任务不算进 P0/P1 覆盖、`owns` 重叠检查和关键路径，汇总里单列（`summary.hold`，各版本的 `hold` 数，md 报告的“暂缓”一节）。`/hq` 的 `SKILL.md`“按计划执行”：hold 任务从不派发，汇报里列为等待中并附原因。`/hq-plan` 第 3、4 节：范围变更和其他等别人决定的任务用 `hold`。测试：`tests/test_backlog_check.py` 新增 hold、依赖 hold 报错、hold 不算覆盖。
- **原因/假设**：在一个真实项目上，有几项范围变更要等客户确认，清单里只能写成 `todo`，`/hq --backlog` 会把它们当成可执行任务派出去。预期等待中的任务和可执行任务分开，派发不会再碰到它们，依赖它们的任务在计划阶段就被发现。
- **验收指标**：按计划执行时，派发出去的 `hold` 任务数 = 0；因“任务还在等客户确认”而中途撤回的派发次数 = 0。
- **状态**：待验证（自测通过）
- **复盘报告**：无（人工改动，来自实测）

### 计划清单：标出需要人或外部条件的任务（needs_human、外部里程碑）
- **改动**：`references/backlog-schema.md` 新增任务字段 `needs_human`（取值 `device`、`ios_build`、`store_account`、`test_account`、`customer_doc`、`manual_check`）和 `human_step`（人要做的那一步），顶层新增可选的 `milestones: [{id, name, at_min, owner}]`（外部就绪时间点，距项目开始的分钟数），任务用 `ready_after: "M-ACCOUNTS"` 引用。`scripts/backlog-check.py` 校验这些字段；新增最早完成时间和关键路径计算（依赖加 `ready_after` 里程碑，资源不限，不含 hold 和 dropped），汇总给出 `critical_path_min`、`critical_path`、各版本 `finish_min`，以及 `needs_human` 任务数和其中在关键路径上的任务。`/hq` 的 `SKILL.md` 第 4 步新增第 0 条：`needs_human` 任务不整个交给云端子会话，worker 只做脚本、用例和检查清单，需要人的那一步用 C 通道或按停止条件 1 交给用户，任务保持 `BLOCKED` 直到用户回报；第 2 步围绕外部里程碑排，“按计划执行”里 `ready_after` 未就绪不派发。`/hq-plan` 第 3、4 节同步。测试：`tests/test_backlog_check.py` 新增 `needs_human` 校验、里程碑推迟关键路径、里程碑校验和 md 报告。
- **原因/假设**：在一个真实项目上，有些任务要真机、商店账号、支付测试账号或客户提供的资料，计划却假设这些在第 0 分钟就齐了，关键路径偏短；AI 还会把这些任务派给云端子会话，后者只能用模拟器或假数据交差。预期关键路径反映外部等待，需要人的步骤提早交给用户，和开发并行。
- **验收指标**：`needs_human` 任务整个派给云端子会话的次数 = 0；这类任务以模拟代替真实验证而被审核打回的次数 = 0；有里程碑的版本，实际完成时间与 `finish_min` 的偏差比没有里程碑时小（复盘时对照 `critical_path_min`）。
- **状态**：待验证（自测通过）
- **复盘报告**：无（人工改动，来自实测）

### 原型走查（外来格式）：脚本输出不污染 JSON、baseUrl 去掉结尾斜杠、标明只是冒烟、页面文字占位符警告
- **改动**：`skills/hq/scripts/prototype-walk.mjs` 外来格式模式：`--script` 脚本载入和运行期间的 `console.log` 等输出改写到 stderr，并记进报告的 `script_log`（md 报告列前 20 行）；传给脚本的 `baseUrl` 改为原型目录根地址、结尾不带斜杠（写 `baseUrl + "/web.html"`），本地服务先合并开头的多个斜杠（原来 `//web.html` 被当成主机名，打开的是 index.html），脚本页的 `page.goto` 兼容旧写法 `baseUrl + "cart.html"` 和相对路径；报告开头写明“只是冒烟”或“冒烟 + 项目脚本”，JSON 新增 `coverage`（`smoke` / `smoke+script`）和 `note`，提示状态、角色和流程要用 `--script`；每个视图（以及脚本里每个带函数的 `step` 结束时）检查可见文字，出现 `[object Object]`、单独的 `undefined` 或 `NaN` 时给警告（新增 `warnings`，不算失败）。`/hq-design` 的 `prototype-schema.md`、`SKILL.md`，`stages/common.md` 第 10 节同步。测试：`tests/test_prototype.py` 新增脚本输出、按路径打开第二个页面、文字占位符警告和冒烟报告头。
- **原因/假设**：在一个真实项目上用 `--script` 走查接管的原型时，脚本里的 `console.log` 混进 JSON 输出，结果解析失败；`baseUrl + '/web.html'` 实际打开的是 index.html，断言全部落在错误的页面上；默认走查被当成“状态和流程都验过了”，其实它只打开页面；页面上渲染出 `[object Object]`、`NaN` 这类问题截图里才看得到，没人逐张看。预期脚本可以随手打日志，多页面脚本打开的就是写的那一页，评审记录不再把冒烟当成完整走查，占位符问题在报告里直接列出。
- **验收指标**：`--format json` 输出解析失败的次数 = 0；外来格式原型的脚本里因打开错页面导致的误报 = 0；评审记录把不带脚本的走查写成“状态和流程已验证”的次数 = 0；人工看截图才发现的 `[object Object]`/`undefined`/`NaN` 问题数 = 0。
- **状态**：待验证（自测通过；用旧脚本复现了 `baseUrl + '/web.html'` 打开 index.html，修改后打开正确）
- **复盘报告**：无（人工改动，来自实测）

### 原型检查（外来格式）：需求编号覆盖警告按前缀分组
- **改动**：`skills/hq/scripts/prototype-check.py` 带 `--prd` 时，缺失的需求编号超过 20 个就按前缀分组，每个前缀一条警告（个数和前 10 个编号），汇总新增 `prd_ids_missing_by_prefix` 和 `hint`（md 报告末尾的“提示”）；新增 `--ids-detail` 逐个列出；20 个以内照旧逐条列。`prototype-schema.md`、`stages/common.md` 第 10 节写明：在 HTML 里标出需求级编号（如 `REQ-xxx`）通常就能消掉大部分，`--id-prefixes` 可以只看需求级。测试：`tests/test_prototype.py` 新增分组警告、`--ids-detail` 和 `--id-prefixes` 组合。
- **原因/假设**：在一个真实项目的需求文档上，覆盖检查列出 89 个在 HTML 里没出现的验收级编号，大部分本来就没有界面，真正缺页面的需求淹没在里面，评审者只能整段忽略。预期分组后警告条数降到前缀数量级，信号仍在，需要时再看全部。
- **验收指标**：真实项目上外来格式检查的需求覆盖警告条数 ≤ 前缀数；评审记录里因“警告太多”整体忽略覆盖检查的次数 = 0。
- **状态**：待验证（自测通过）
- **复盘报告**：无（人工改动，来自实测）

## v0.10.3（2026-11-26）

### PLAYBOOK：并发上限和单批子任务上限可配置
- **改动**：`references/playbook-template.md` 授权区新增 `remote_concurrency`（远程子会话并发上限，默认 4）和 `max_subtasks`（单批子任务上限，默认 12）；`/hq` 第 1 步“预算”和“授权配置”改为读取这两项，写明并发只影响同时开几个、不影响档位。
- **原因/假设**：一个真实项目决定全部由 AI 开发、按计划整版并行推进，需要把并发调到 8、单批任务数调到版本任务总数；原来这两个值写死在 SKILL.md 里，只能在 PLAYBOOK 里自造字段。
- **验收指标**：需要改并发或单批上限的项目里，自造 PLAYBOOK 字段的次数 = 0；调高并发后因审核或归并积压而回调的情况在台账里有记录可查。
- **状态**：待验证（文档改动，自测通过）
- **复盘报告**：无（人工改动，来自实测）

## v0.10.2（2026-11-26）

### 原型检查和走查：新增外来格式模式和 --script 项目流程
- **改动**：`skills/hq/scripts/prototype-check.py` 在目录里没有 `manifest.js` 或加 `--foreign` 时做外来格式检查：列出所有 .html，本地 `href`/`src` 都要存在，`script`/`link`/`img` 等引用外部网络资源默认算错误（`--allow-external` 降为警告），带 `--prd` 时收集需求文档里的编号（或 `--id-prefixes` 指定的前缀），在哪个 HTML 里都没出现的给警告（覆盖信号）；报告开头写明模式，JSON 多了 `mode`。`skills/hq/scripts/prototype-walk.mjs` 同样新增外来格式模式：启动本地服务，打开顶层每个 .html（或 `--pages`），记录控制台报错、页面异常、失败请求和 HTTP ≥400，自动发现页内 `#` 路由（`a[href^="#"]`、`[data-page]`）最多 `--max-views` 个（默认 200）并截图；`--script <file.mjs>` 载入项目脚本（默认导出 `async ({ page, baseUrl, step, check, shot }) => {}`）跑项目自己的状态和流程，`check` 记断言，脚本期间的报错算失败；新增 `--viewport`；hq 格式模式不变。`stages/common.md` 第 10 节第 2 步：接管评审和补缺口时跑两个原型脚本的外来格式模式，项目脚本存在 `.hq/` 下，`doc-check.py`、`backlog-check.py` 仍只认 hq 格式。`/hq-design` 的 `SKILL.md`、`prototype-schema.md`（新增“外来格式原型”一节）、README 中英文同步。测试：`tests/test_prototype.py` 新增临时目录里的外来格式小原型（2 个页面、1 个 `#` 路由、1 个坏的本地链接、1 个外部脚本），覆盖检查的错误和需求覆盖警告；有 Playwright 时覆盖外来格式走查（带和不带 `--script`，含一条不成立的断言）。
- **原因/假设**：在一个真实项目上接管已有原型时，原型是一组普通 .html 文件、自带状态切换器，两个脚本都因为没有 `manifest.js` 直接退出（退出码 2）。子会话只好每次从头写一套 Playwright 走查（本地服务、逐页逐状态、零报错、流程），每次约 20 分钟，结果彼此没法比较。预期外来格式模式给出统一的基线，项目只写一次流程脚本，之后的接管评审和补缺口直接复用。
- **验收指标**：接管外来格式原型的任务里，子会话自己从头写走查脚本的次数 = 0；原型走查任务的平均耗时比此前（约 20 分钟）下降至少一半；同一原型前后两次走查的报告可以逐项对比（视图、断言、失败）。
- **状态**：待验证（自测通过；在真实项目的原型上试跑：需求编号按完整多段编号提取，修正了 `AC-002-1` 被截成 `AC-002` 导致的误报）
- **复盘报告**：无（人工改动，来自实测）

## v0.10.1（2026-11-26）

### 调研抓取：新增 fetch-page.py，验证用子会话会用的同一个工具
- **改动**：新增 `skills/hq/scripts/fetch-page.py`（用 curl 走会话代理抓取公开网页，输出标题和正文纯文本，去掉脚本和导航短行；退出码 0 成功、1 空页面或 HTTP 错误、2 参数错误、3 连不上）和 `tests/test_fetch_page.py`（本地 HTTP 服务测试）。`stages/common.md` 第 7 节：侦察时要用子会话实际会用的同一个工具验证能否打开网页，宿主自带的抓取工具打不开时改用 fetch-page.py。`/hq-research` 第 2 节同步。
- **原因/假设**：在一个真实项目上做竞品调研时，网络放行后 `curl` 能打开来源，但宿主的 WebFetch 不走会话代理，5 个调研子会话全部报域名解析失败（它们没有用搜索摘要冒充来源，按规则交回）。改用 curl 脚本后，5 个子会话共核对 42 篇原文，其中还排除了一篇注明“由 AI 生成”、数字与其他来源冲突的文章。
- **验收指标**：联网调研中因抓取工具打不开而整轮失败的次数 = 0；调研报告里的来源都能用 fetch-page.py 重新打开（研究员抽查时）。
- **状态**：待验证（自测通过；已在真实项目的调研中使用）
- **复盘报告**：无（人工改动，来自实测）

---

## v0.10.0（2026-11-26）

接管已有产物：项目里已经有别的工具或团队自己格式的文档时，阶段技能接管它们，而不是另起一套。来自一个真实项目的实测。

### 接管已有产物（发现、接管评审、冻结保护、计划导入）
- **改动**：`stage-status.py` 新增 `--discover`（按路径和文件名在全仓库找各阶段文档，建议对应表，识别是否已冻结，`adr/`、`contracts/`、`prototype/` 这类目录整体作为产物）、读取 `<docs_root>/hq-artifacts.json`（`hq-artifacts/1`：每个阶段的格式 `hq | foreign`、路径、是否冻结、编号前缀、评审记录）、外来格式阶段的状态 `unaudited`、`--record-audit`（写入评审结果和文件 sha256 指纹，文件改动后回到 `unaudited`）、hq 格式阶段的路径覆盖、`skip`（如导入的计划不需要 `roadmap.md`）、`source` 和 `--record-source`（从别的文件转换来的阶段在来源改动后标为过期）。`backlog-check.py` 的编号只检查形状（大写前缀-编号），接受 `REQ-001`、`NFR-01`、`DF-V1-BASE01`、`M1` 等；需求文档里遗漏编号的检查按清单里的前缀加 `F`、`NFR` 扫描。`stages/common.md` 第 2 节 `docs_root` 认 `.opc/`、`specs/`，已有文档时必须先接管；第 3 节编号照用；第 4 节加“接管”模式；新增第 10 节“接管已有产物”（发现、对应表、接管评审、补缺口：冻结的只写提案、没冻结的在原文件里按原结构补，`--convert` 才改写格式）。`/hq-prd`、`/hq-design`、`/hq-arch`、`/hq-research` 的输入表改为接管，新增 `--convert`；`/hq-plan` 新增第 6 节“导入已有计划”和 `--import`；`/hq-blueprint` 侦察时先发现、`unaudited` 阶段只做接管评审或导入、冻结产物有 blocker 时停下交给用户；`/hq-launch` 按内容读外来格式的需求。`backlog-schema.md`、README 中英文、`docs/design-stages.md` 同步。测试：`tests/test_stage_status.py` 新增发现、接管生命周期、路径覆盖、导入计划的 `skip` 和 `source`；`tests/test_backlog_check.py` 新增外来编号。
- **原因/假设**：在一个已有文档的真实项目上实测，`.opc/` 下已有另一套工具生成的完整产物（已冻结的需求 v1.1、可点击原型、技术设计和 6 条 ADR、接口契约、带难度分级的任务图），但阶段技能只认自己的目录和格式：会在 `docs/` 下全部重做，需求检查判成 0 个功能，需求阶段会另写一份已冻结的需求，计划无法被 `/hq --backlog` 执行。真实项目大多已有文档，接管应是默认行为。
- **验收指标**：在已有文档的项目上运行 `/hq-blueprint`，新建的、和已有文档重复的阶段产物数 = 0；对已冻结文档的改动数 = 0（只有提案）；导入的计划经 `backlog-check.py` 0 错误，任务数与原计划一致。
- **状态**：待验证（自测通过；PR #31 的 CI 在 ubuntu 和 macOS 上全部通过；已在一个已有文档的真实项目上运行：发现、接管评审、冻结保护、计划导入均按设计生效，导入的 92 个任务与原计划逐项一致）
- **复盘报告**：无（人工改动，来自实测）

---

### 实测后的修正（同一真实项目上跑完 /hq-blueprint）
- **改动**：`common.md` 第 10 节：接管评审上游阶段时把已有的下游产物一并给评审者，下游已解决的只记“上游缺验收标准”；`stage-status.py` 对没冻结的外来格式阶段，评审有 major 时状态为 `needs_work`（冻结的阶段 major 只是提案）；`/hq-blueprint`：接管评审都是只读的，不受阶段关卡限制，可一次并行评审全部 `unaudited` 阶段；`backlog-check.py`：清单有 `imported_from` 时，超过 120 分钟的警告合并成一条，`/hq-plan` 导入时写这个字段、保留原计划粒度；`common.md` 第 7 节：能搜索但打不开原文也算不能联网；第 5 节：评审者把完整意见写进 `.hq/reviews/`，只回摘要；`stage-status.py --discover` 识别“vX 已确认”为已冻结。测试同步。
- **原因/假设**：实测中：需求评审把技术设计已解决的支付验签、后台分权报成 blocker，主会话核对后才降级；原型没冻结、22 条 major 未补却显示“已完成”；关卡停下后架构没有评审，用户拿到的问题不完整；导入的 92 个任务产生 78 条相同警告；运行环境只放行搜索，调研子任务只拿到摘要；7 份长评审意见占满主会话上下文。
- **验收指标**：接管评审中被主会话降级的 blocker 占比 ≤ 20%；一次 `/hq-blueprint` 结束时所有已有阶段都有评审记录（停在关卡的除外写作）；主会话上下文因评审意见触发压缩的次数 = 0。
- **状态**：待验证（自测通过；PR #31 的 CI 在 ubuntu 和 macOS 上全部通过）
- **复盘报告**：无（人工改动，来自实测）

---

## v0.9.0（2026-11-26）

新增 `/hq-blueprint`（一键把各阶段串起来）和 `/hq-launch`（上线检查），以及 `stage-status.py`。`docs/design-stages.md` 第 8 节的落地顺序全部完成。

### 新增 `/hq-blueprint` 一键蓝图和 `stage-status.py`
- **改动**：新增 `skills/hq-blueprint/SKILL.md`（`disable-model-invocation: true`）：按 research → prd → design 与 arch 并行 → plan（可选 build）的顺序串联各阶段，每个阶段按它自己的技能执行；参数 `--until`、`--from`、`--skip`、`--no-pause`、`--ask`，各阶段参数原样转交；阶段关卡（不过关就停）；只在需求阶段之后为未决 `D-xx` 暂停一次；产出 `blueprint.md` 项目索引。新增 `scripts/stage-status.py`（只读）：列出每个阶段产物是否齐全、版本、是否过期（`based_on` 引用的上游版本已更新）、调用各检查脚本得到的错误数，给出 `ok / missing / partial / needs_work / stale`。测试 `tests/test_stage_status.py`（用其他测试的样例搭一个完整项目，再逐项改坏）。`hq/SKILL.md` 常驻模式推荐下一批时，有文档目录就先看 `stage-status.py`，一个版本做完时推荐 `/hq-launch`。
- **原因/假设**：用户希望把一人公司的工作流尽量一键自动执行，遇到决策先按最优策略自己定，实在定不了再问。逐个敲阶段命令既繁琐又容易漏掉“上游改了、下游没跟”；`stage-status.py` 让串联只跑需要跑的。单个阶段里“按推荐先写、最后一次问”没问题，但在串联里需求阶段的大决定被三个下游阶段依赖，猜错的返工超过 hq 停止条件 3 的门槛，所以只在这里停一次。
- **验收指标**：一次 `/hq-blueprint` 运行结束时 `stage-status.py` 的 `todo` 为空（停在关卡的除外，且汇报写明原因）；`autonomy_stops` ≤ 2（输入为空时的提问和需求后的决策暂停）；设计和架构的并行让这两步的总用时比串行少 30% 以上（至少 3 次运行后统计）。
- **状态**：待验证（`stage-status.py` 自测通过；PR #29 的 CI 在 ubuntu 和 macOS 上全部通过；尚未在真实项目上运行）
- **复盘报告**：无（人工改动）

### 新增 `/hq-launch` 上线检查
- **改动**：新增 `skills/hq-launch/SKILL.md`（`disable-model-invocation: true`）、`template-checklist.md`（八个方面 46 项标准清单 L-01–L-46、结论规则、阻塞问题和需要你确认两节）、`template-runbook.md`（运维手册）。参数 `--release`、`--market`、`--check-only`、`--panel`。任务图：侦察 → 产品与质量、安全、隐私与合规、运维、运营商务发布五路并行（能用命令验证的实际跑：全量测试、构建、依赖漏洞审计、密钥扫描）→ 起草缺少的材料 → 汇总 → 独立抽查 5 条“通过”。结论规则：有不通过的 blocker → 暂不上线；有不通过的 major 或待人工确认的 blocker → 有条件上线；否则可以上线。法律文本只有草稿时记“待人工确认 + blocker”。不部署、不发布、不付费、不注册外部账号。`doc-check.py` 新增 `launch` 子命令：46 项齐全、结果和严重程度取值、“通过”有证据、“不适用”有原因、结论不比规则更乐观、阻塞问题和待确认项都已列出。新增角色卡 `roles/legal.md`（只做风险提示和草稿，不构成法律意见）、`roles/growth.md`、`roles/business.md`。新增 Gemini 命令 `commands/hq-blueprint.toml`、`commands/hq-launch.toml`；`install.sh` 技能列表加入两者；`stages/common.md` 产物目录、第 8、9 节同步；README 中英文、宿主文档、`adapters/gemini/README.md`、`docs/design-stages.md` 同步。
- **原因/假设**：用户希望插件覆盖从想法到上线的全部工作流，包括安全、运维、法务、商务、运营。上线前的问题往往不在代码里（备案、法律文本、备份、告警、收费流程），一份带证据要求和固定结论规则的清单能防止“看起来都好”的乐观判断；只有用户能看的项明确交给用户确认。
- **验收指标**：首次交付时 `doc-check.py launch` 错误数 = 0；抽查的 5 条“通过”全部属实；结论为“可以上线”的版本上线后一周内发现的、清单本应覆盖的问题 = 0（至少 3 次上线后统计）。
- **状态**：待验证（`doc-check.py launch` 自测通过；PR #29 的 CI 在 ubuntu 和 macOS 上全部通过；尚未在真实项目上运行）
- **复盘报告**：无（人工改动）

---

## v0.8.0（2026-11-26）

新增 `/hq-design`（设计规范和高保真可点击原型）和 `/hq-arch`（架构设计、详细设计和决策记录）两个阶段技能，以及配套的检查脚本。

### 新增 `/hq-design` 设计阶段
- **改动**：新增 `skills/hq-design/SKILL.md`（`disable-model-invocation: true`）、`template-design-system.md`、`template-screens.md`、`prototype-schema.md`（`hq-prototype/1`），以及原型起步套件 `prototype-starter/`：纯 HTML/CSS/JS、离线可开；`assets/tokens.css`（默认“简洁易懂、现代好看”的设计变量，含深色模式）、`assets/base.css`（通用组件和五种状态样式）、`assets/app.js`（模拟登录和演示账号、本地模拟数据、模拟接口延迟、`?state=` 强制状态、原型工具条）、`manifest.js`（页面、账号、流程的单一清单）、登录和首页两个示例页、页面模板、原型目录页。参数 `--platform`、`--explore N`、`--brand`、`--scope`、`--figma`。任务图：侦察 → 页面与流程 → 风格（可并行探索 N 个方向）→ 模拟数据 → 页面按流程分组并行 → 静态检查和自动走查 → 视觉走查 → 产品、开发、测试评审。设计规则写明了默认风格和要避免的“AI 风格”。新增 `scripts/prototype-check.py`（静态检查：清单格式、状态区块齐全、本地链接、从入口可达、流程引用的页面和 testid、外部资源、写死颜色、带 `--prd` 时的需求覆盖）和 `scripts/prototype-walk.mjs`（Playwright：逐页逐状态截图、记录控制台报错、执行流程；没有 Playwright 时退出码 3）。测试 `tests/test_prototype.py`（走查部分在没有 Node 或 Playwright 的环境自动跳过）。
- **原因/假设**：用户要求原型按上线标准把所有页面串起来，有一比一的完整交互流程、模拟账号和模拟数据，覆盖尽量多的场景，风格默认简洁易懂又时尚美观，交付前由相关专家评审且轮次可控。起步套件让并行写页面的子会话共用同一套登录、数据、状态和变量，保证一致；“状态区块 + 清单 + testid”让完整性可以用脚本验证，而不是靠自述。
- **验收指标**：首次交付时 `prototype-check.py` 错误数 = 0、`prototype-walk.mjs` 全部通过；评审中“流程走不通”“缺状态”类 blocker = 0；用户事后指出的缺页或走不通的流程 ≤ 1 处/次（至少 3 次运行后统计）。
- **状态**：待验证（自测通过；PR #27 的 CI 在 ubuntu 和 macOS 上全部通过：起步套件静态检查和 Playwright 走查都通过，手机和桌面截图人工看过；尚未在真实项目上运行）
- **复盘报告**：无（人工改动）

### 新增 `/hq-arch` 架构阶段
- **改动**：新增 `skills/hq-arch/SKILL.md`（`disable-model-invocation: true`）、`template-architecture.md`（12 章，含上下文、容器、数据、时序、部署图和需求映射）、`template-detailed.md`、`template-adr.md`、`diagram-style.md`（一张图一层、节点不超过 15 个、子图画边界、连线写标签、统一 `classDef` 配色，附示例）。参数 `--stack`、`--only arch|detailed`。任务图：侦察 → 关键选择并行调研 → 架构设计（T4）→ 详细设计（按模块并行）→ 检查 → 开发、安全、测试评审（有部署或成本约束时加运维）。`doc-check.py` 新增 `arch` 子命令：章节、第 2/3/5/6/7 章的图及类型、空图、节点数、配色、连线标签、模块字段、需求映射和 `--prd` 覆盖（P0 和非功能需求必须落到模块）、ADR 格式（标题、状态、背景、至少两个选项、决定、后果）、`--detailed` 覆盖每个模块。新增角色卡 `roles/ops.md`。`/hq-plan` 的输入表加一条：按模块写 `owns`，风险与待验证项排成先行调研任务，界面任务引用 `P-xx`、`FL-xx`。新增 Gemini 命令 `commands/hq-arch.toml`、`commands/hq-design.toml`；`install.sh` 技能列表加入两者；`stages/common.md` 的产物目录和第 9 节同步；README 中英文、`hosts/claude-code.md`、`hosts/gemini.md`、`adapters/gemini/README.md`、`docs/design-stages.md` 同步。
- **原因/假设**：用户要求根据需求文档和设计稿做架构设计和详细设计，架构图要简洁清晰、美观，让人一眼看懂全景和模块关联。画图规范把“好看、清楚”变成可检查的规则；需求映射保证没有需求落空；默认选一个人维护得了的方案，避免过度设计。
- **验收指标**：首次交付时 `doc-check.py arch`（带 `--detailed`、`--prd`）错误数 = 0；评审中架构图可读性类意见 ≤ 1 条/次；后续 `/hq --backlog` 执行中因架构缺项导致的升档或返工 ≤ 10%（至少 3 次运行后统计）。
- **状态**：待验证（自测通过；PR #27 的 CI 在 ubuntu 和 macOS 上全部通过；画图规范里的示例通过同一套检查；Mermaid 渲染未在本环境实测；尚未在真实项目上运行）
- **复盘报告**：无（人工改动）

---

## v0.7.0（2026-11-26）

新增 `/hq-research`（竞品调研）和 `/hq-prd`（需求文档）两个阶段技能，以及检查这两类文档的 `doc-check.py`。

### 新增 `/hq-research` 竞品调研阶段
- **改动**：新增 `skills/hq-research/SKILL.md`（`disable-model-invocation: true`）和 `template.md`（报告格式：元数据、结论摘要、调研范围、竞品概览、竞品详情 C-xx、对比矩阵、定价对比、用户痛点、机会点、对需求的建议、来源表）。参数 `--n`（默认 10，最多 20）、`--deep`（默认 3，最多 5）、`--market`、`--offline`。任务图：范围与候选 → 深挖每家一个任务并行、简析每任务 4–5 家并行 → 综合 → 机械检查 → 研究员事实核查（抽查 5 条）和产品评审。不能联网又没有 `--offline` 时停下说明，不凭模型记忆冒充调研。新增角色卡 `roles/researcher.md`。`stages/common.md` 新增第 7 节“联网与来源”（来源编号、推断标注、数字口径、只用公开信息），编号表加 `C-`、`S`、`D-`。新增 Gemini 命令 `commands/hq-research.toml`。
- **原因/假设**：用户要求按需求文档、产品描述或设计稿调研默认 10 家竞品，数量可指定，项目为空时提示输入。竞品调研最大的风险是编造，所以每条事实都要有来源、来源数按深度设下限、由研究员抽查。假设：深挖和简析并行后，10 家的调研总用时接近单家深挖的用时加综合。
- **验收指标**：首次交付时 `doc-check.py research` 错误数 = 0；研究员抽查的结论与来源一致率 ≥ 90%；用户事后指出的事实错误 ≤ 1 条/份（至少 3 份报告后统计）。
- **状态**：待验证（自测通过；PR #25 的 CI 在 ubuntu 和 macOS 上全部通过；尚未在真实项目上运行）
- **复盘报告**：无（人工改动）

### 新增 `/hq-prd` 需求阶段
- **改动**：新增 `skills/hq-prd/SKILL.md`（`disable-model-invocation: true`）和 `template.md`（12 章：概述、范围、用户旅程、功能需求 F-xxx、非功能需求 NFR-xxx、商业化、数据与埋点、上线必需项核对 24 项、风险、假设与待确认、需求索引、变更记录）。参数 `--from`、`--scope`、`--no-research`、`--ask`。没有调研报告时先做 5 家竞品速览；已有非模板格式的需求文档时原文件不动、另写一份；已有代码时已实现的功能也写成需求。任务图的关键是“骨架与关键决策”一步，主会话复核后才派功能详写，功能多时按模块并行。`/hq-plan` 的输入表加一条：直接读需求文档的“需求索引”。新增 Gemini 命令 `commands/hq-prd.toml`。
- **原因/假设**：用户要求按上线标准，结合想法、产品描述、设计稿或竞品截图产出完整需求文档，兼顾竞品、用户体验和商业化，交付前由相关岗位评审、轮次可控。上线必需项核对表防止漏掉注册登录、找回密码、注销账号、隐私政策这类基础功能；需求索引让 `/hq-plan` 不必再整理需求。
- **验收指标**：首次交付时 `doc-check.py prd` 错误数 = 0；评审发现的 blocker 中位数 ≤ 2；后续 `/hq-plan` 运行中因需求文档缺项而记的假设 ≤ 3 条/次（至少 3 次运行后统计）。
- **状态**：待验证（自测通过；PR #25 的 CI 在 ubuntu 和 macOS 上全部通过；尚未在真实项目上运行）
- **复盘报告**：无（人工改动）

### `doc-check.py`；改不回来的决定不再阻塞写作
- **改动**：新增 `skills/hq/scripts/doc-check.py prd|research`（只读）：需求文档检查元数据、必需章节、每个功能的优先级、用户故事、验收标准、五种界面状态、模板占位符、非功能类别、需求索引与正文一致、上线必需项每行有结论、有未决 `D-xx` 时不能 approved；调研报告检查元数据、必需章节、竞品类型和深度、每家竞品的来源数（深挖 ≥ 5、简析 ≥ 2）、引用都在来源表里、来源有 http(s) 链接和访问日期、竞品概览与详情一致、离线说明。测试 `tests/test_doc_check.py`（含模板与脚本的上线必需项清单一致性）。`stages/common.md` 第 6 节改为：改不回来的决定由用户拍板，但按推荐先写、记 `D-xx`、阶段结束时一次问（`--ask` 时先问）；真正的动作（付费、注册、对外发布）仍按停止条件。`install.sh` 技能列表加入 `hq-prd`、`hq-research`；README 中英文、`hosts/claude-code.md`、`hosts/gemini.md`、`adapters/gemini/README.md`、`docs/design-stages.md` 同步。
- **原因/假设**：用户希望尽量自动化，只在实在决定不了时找人。文档能改回，因此等用户回答再写只会拖慢进度；把格式问题交给脚本，评审者只看内容。
- **验收指标**：阶段运行的 `autonomy_stops` 中位数 ≤ 1（只计输入为空时的那一次提问）；评审意见里属于格式问题（缺字段、编号不一致）的比例 ≤ 10%。
- **状态**：待验证（自测通过；PR #25 的 CI 在 ubuntu 和 macOS 上全部通过）
- **复盘报告**：无（人工改动）

---

## v0.6.0（2026-11-26）

新增阶段技能的共用底座和第一个阶段技能 `/hq-plan`：把需求拆成版本计划和任务清单（带预估档位），评审后由 `/hq --backlog` 直接执行。整体设计见 `docs/design-stages.md`。

### 阶段技能共用底座：角色卡、通用规则、计划清单格式与检查脚本
- **改动**：新增 `docs/design-stages.md`（阶段技能的定位、命令命名、共用机制、自动调用的风险与对策、落地顺序）；`skills/hq/references/roles/` 6 张角色卡（pm、designer、architect、engineer、qa、security）和索引；`skills/hq/references/stages/common.md`（产物目录与元数据、编号与追溯、新建/补全/只评审三种模式、评审协议、决策优先级与找人条件、run 记录的阶段字段）；`skills/hq/references/backlog-schema.md`（`hq-backlog/1`）；`skills/hq/scripts/backlog-check.py`（只读检查：编号、依赖与环、版本顺序、档位与分数线、P0/P1 覆盖、并行任务的文件归属重叠、需求文档里遗漏的编号）及 `tests/test_backlog_check.py`。角色做成写进说明的角色卡，不放插件根目录 `agents/`。
- **原因/假设**：用户希望把一人公司从想法到上线的工作流放进插件，并由多岗位评审。角色和档位分开（角色决定看什么，档位决定花多少算力），所有宿主都能用；评审有轮次上限和严重程度分级，保证能收尾；改不回来的决定才找人。假设：共用规则让后续每个阶段技能只需写任务图和完成标准。
- **验收指标**：`/hq-plan` 产出的清单首次交付时 `backlog-check.py` 错误数 = 0；阶段运行的 `review_rounds` 全部 ≤ 3、≥ 80% 的运行 ≤ 2；`review_findings.unresolved` 中位数 ≤ 2（至少 5 次阶段运行后统计）。
- **状态**：待验证（自测通过；PR #23 的 CI 在 ubuntu 和 macOS 上全部通过；尚未在真实项目上运行）
- **复盘报告**：无（人工改动）

### 新增 `/hq-plan` 计划阶段
- **改动**：新增 `skills/hq-plan/SKILL.md`（`disable-model-invocation: true`，只能手动输入命令调用）：输入判断（有需求文档 / 只有想法 / 什么都没有 / 全新项目 / 已有代码）、任务图模板（侦察、起草、机械检查、评审、修改、复核）、起草规则（纵向切版本、任务粒度 15–120 分钟、测试跟着代码任务走、每版本一个 e2e 发布检查、按 5 维打分预估档位）、10 条完成标准、交付与汇报。新增 Gemini 命令 `commands/hq-plan.toml`；`install.sh` 的技能列表改为 `SKILLS` 变量并加入 `hq-plan`，`--update` 时把新版本新增的技能补装到已更新 `hq` 的目录（`tests/test_install.sh` 17b）；README 中英文、`hosts/claude-code.md`、`hosts/gemini.md`、`adapters/gemini/README.md` 同步。
- **原因/假设**：用户要求按需求、设计、技术文档拆分版本计划和任务，并评估每个任务的难度，方便执行时分配模型和思考深度。它离现有引擎最近，产出可以用脚本检查，先做它。阶段技能很重，不能因为用户随口提到“计划”就自动触发。
- **验收指标**：按计划执行的任务里，`plan_tier` 与实际 `tier` 一致的比例 ≥ 70%（至少 10 个任务）；用户手动调整计划（`user_manual_adjust`）的任务 ≤ 20%；没有阶段技能被自动调用的报告。
- **状态**：待验证（自测通过；PR #23 的 CI 在 ubuntu 和 macOS 上全部通过；尚未在真实项目上运行）
- **复盘报告**：无（人工改动）

### `/hq --backlog` 按计划执行，记录计划预估档位
- **改动**：`skills/hq/SKILL.md` 新增“按计划执行”一节（进入方式、先跑 `backlog-check.py`、清单任务作为第 2 步的任务图、第 3 步按当前代码重新打分并记 `plan_tier`、合并后回写清单状态）；常驻模式“推荐下一批”加入计划清单来源，并可以推荐阶段命令但不自动运行；第 9 步 task 字段加 `plan_tier`。`metrics-schema.md` 加 `plan_tier` 和阶段可选字段；`metrics.py` 新增“3e 计划预估档位 vs 实际”和对应信号（n ≥ 5 且偏低或偏高超过 30%），脱敏导出保留 `plan_tier`；`hq-retro/SKILL.md` 复盘清单第 11 项：据此改 `/hq-plan` 的打分说明，不改 `calibration.md`。
- **原因/假设**：计划阶段的预估只是起点，执行时代码状态可能已经变化；记下预估和实际的差别，`/hq-retro` 就能校准计划阶段的打分，形成“计划 → 执行 → 复盘”闭环。
- **验收指标**：按计划执行的任务一次通过率不低于非计划任务（每组至少 5 个）；“3e”一节的预估偏低比例在两次复盘之间下降或保持 ≤ 30%。
- **状态**：待验证（`tests/test_metrics.py` 新增用例通过；PR #23 的 CI 在 ubuntu 和 macOS 上全部通过）
- **复盘报告**：无（人工改动）

---

## v0.5.4（2026-11-25）

选档只看任务难度：用户要求尽量多开并发时不降模型和思考深度，只有明确授权才降。

### 档位只看任务难度，不因多开并发而降档
- **改动**：`calibration.md` 新增规则 11：模型和思考深度只按 5 维打分和规则 1–10 选，与并发数、任务总数无关；“尽量多开”、槽位或预算紧张、接近上限、限流都只能调并发、排队、打包和批次，不准降档，规则 9 的“拿不准往上选”照常执行；唯一例外是用户原话明确授权“为多开可以用低档”，此时按用户说的范围降（没说就最多一档），风险 2、T4、决定拆分的调研和所有审核默认不降，notes 记 `downgrade:user_allowed(-N)`，失败后升回按难度选的档位。规则 9 的“不上调的情况”去掉限流，改为限流时先降并发、不撤销上调。`SKILL.md` 新增铁律 8，第 3 步和第 5 步各补一条；`hq-retro/SKILL.md` 禁止以“多开”为理由建议降档；`hosts/codex.md`、`dsh.md`、`deepseek.md` 的限流说法、`PROMPT.md`、README 中英文同步；校准表版本升到 0.5.4。
- **原因/假设**：用户要求（2026-11-25）：用户说“尽量多开并发”时，不能因此降低子会话的模型和思考深度；档位必须严格按难度匹配，不确定时还要上调，除非用户明确说为了多开可以用低一点的。原规则没写并发和档位的关系，限流时还会撤销上调，多开场景下容易被理解成“降档换并发”。假设：分开处理后，多开场景的一次通过率与普通运行持平，返工不上升，代价只是部分任务排队。
- **验收指标**：没有 `downgrade:user_allowed` 标记的任务里，档位低于其打分对应档位（含规则 9 上调）的记录 = 0；`max_concurrency` ≥ 4 的运行，一次通过率比其他运行低不超过 5 个百分点（每组至少 5 个运行）；带 `rate_limited` 的任务没有同时出现档位下调。
- **状态**：待验证（自测全部通过；PR #20 的 CI 在 ubuntu 和 macOS 上全部通过）
- **复盘报告**：无（人工改动）

---

## v0.5.3（2026-11-25）

加许可证（Apache-2.0 加 Commons Clause）和仓库配套文件，不改任何技能行为。

### 增加许可证、贡献与安全文档、CI
- **改动**：新增 `LICENSE`（Apache-2.0 官方全文，前面加 Commons Clause v1.0 条件）；`plugin.json`、`marketplace.json` 加 `author`、`homepage`、`repository`、`license`（`SEE LICENSE IN LICENSE`，组合协议没有单一 SPDX 标识）；两个 `SKILL.md` 的 frontmatter 加 `license`（只装技能目录时也能看到许可）；中英文 README 末尾加“许可与商用”一节；新增 `CONTRIBUTING.md`（含贡献授权条款）、`SECURITY.md`、PR 模板、问题报告模板、`.github/workflows/test.yml`（ubuntu 和 macOS 上跑全部自测）。
- **原因/假设**：任何人可以免费使用（含公司内部和商业项目），但不得把本项目打包出售或收费提供托管、咨询、支持；作者自己可以出售和收费支持。贡献条款让作者能把外部贡献放进自己出售的版本。假设：这些文件不影响技能行为，也不影响安装和测试。
- **验收指标**：`tests/` 全部通过（与改动前一致）；CI 在 ubuntu 和 macOS 上首次运行通过。
- **状态**：待验证（macOS 本机自测全部通过；PR #17 的 CI 在 ubuntu 和 macOS 上全部通过）
- **复盘报告**：无（人工改动）

---

## v0.5.2（2026-11-25）

`resources.sh` 读不到读数时报 UNKNOWN，不再误报 RED；写明 Codex 作主宿主时的沙箱限制（实测 assist 熔断的结论）。

### resources.sh 读不到读数时报 UNKNOWN；写明 Codex 作主宿主时的沙箱限制
- **改动**：`scripts/resources.sh` 每项读数读不到（`sysctl`、`vm_stat`、`/proc` 被拒或没有）时不再当成 0：输出里记为 `null`，新增 `unreadable` 数组和 `reason` 里的“无法读取:…”；已读到的读数没到 RED 时 `level` 为 `UNKNOWN`、`new_local_slots` 最多 1，读到的读数显示 RED 时仍为 RED；新增测试注入 `HQ_FAKE_UNREADABLE`。`tests/test_resources.sh` 的 `over()` 不再用 `local -n`（macOS 自带 bash 3.2 不支持，原先 4 项失败），新增 7 项 UNKNOWN 用例。`SKILL.md` 第 5 步补 `UNKNOWN` 的处理（按 YELLOW），第 1 步辅助预检补“能否建 worktree”；`calibration.md` 规则 10 的关键路径条件加 `UNKNOWN`；`hosts/codex.md` §5 第 9 条改为实测结论；README 中英文同步。
- **原因/假设**：2026-11-25 在 Codex（0.172.0，`codex exec --approve-for-me`）里实测 assist 熔断：沙箱禁止 `sysctl`，旧脚本把读不到当成 0，报 `RED`/0 槽位，会挡住所有本地派发；同时沙箱禁止写 `.git`，W 通道建不了 worktree、主宿主也提交不了。熔断本身按规则 10 正常工作（`same_as_host` 跳过、缺 `env_file` 和建不了 worktree 都记为不可用、剩余任务全部由 Codex 自己做、`autonomy_stops: 0`）。假设：区分“读不到”和“资源紧张”后，沙箱宿主不会再被误判为 RED。
- **验收指标**：沙箱宿主（Codex 等）的运行里，因 `resources.sh` 误报 RED 而 `throttle_events` > 0 的次数 = 0；`level: UNKNOWN` 的运行里，因资源不足被 stop_worker 的任务 = 0。
- **状态**：待验证（`test_resources.sh` 26/26；在 `codex sandbox` 里实跑：旧脚本 RED/0、新脚本 UNKNOWN/1）
- **复盘报告**：无（人工改动）

## v0.5.1（2026-11-25）

Codex 辅助执行者实机核实与 macOS 修复；选档“拿不准往上选”扩展到所有宿主；辅助执行者停用（熔断）规则，主宿主不再假定是 Claude。

### 辅助执行者：不可用或屡次失败就停用，主宿主不再假定是 Claude
- **改动**：`calibration.md` 规则 10 写明“主宿主”是运行本插件的宿主和模型（不一定是 Claude），profile 与主宿主相同（如 Codex 宿主上的 `codex`）时跳过；新增“停用（熔断）”：不可用（预检不过、worker 起不来、认证失败、限流、额度用完）立即停用，连续失败 2 次或累计失败达到 `assist.max_failures`（默认 2）停用，并定义了“失败”；全部停用时本次剩余任务全部由主宿主执行、按主宿主映射重新选档、不停下问用户，台账头部记 `assist: off（熔断：…）`；常驻模式停用持续到会话结束。`SKILL.md` 辅助执行者一节和第 1 步预检、`playbook-template.md` 新增 `max_failures`、`metrics-schema.md` run 记录新增可选字段 `assist_disabled`、`hosts/codex.md` §5 新增第 9 条、`hosts/kimi.md`、README 中英文、`PROMPT.md` 同步。
- **原因/假设**：用户要求（2026-11-25）：辅助模型不可用、频繁或连续失败时，放弃辅助、全部由主模型执行；插件也会运行在 Codex 等宿主上，不能假定主模型是 Claude。原规则只写“累计失败 2 次跳过”，没写全部停用后怎么办，文案里多处写“主宿主（如 Claude）”，在 Codex 宿主上还可能把 `codex` 当成自己的辅助。假设：熔断后不再反复派给坏掉的辅助，回收浪费下降，总用时不因辅助拖长。
- **验收指标**：开启 `assist` 的运行里，同一 profile 在被停用后仍被派发的任务数 = 0；单次运行里辅助失败任务数 ≤ `max_failures`（不可用导致的除外）；非 Claude Code 宿主上 `assist_skip:*:same_as_host` 之外，没有把主宿主自己的 CLI 当辅助派发的记录。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 拿不准难度时所有宿主都往上选一步
- **改动**：`calibration.md` 规则 9 从“只对低成本宿主上调一档”改为所有宿主都上调一步：`cost_weight: low` 上调一整档；`high`（如 Claude Code）默认只把思考深度上调一级、模型不变，模糊度 ≥1 或风险 2 时上调一整档；上限一步，不动用 `xhigh`/`max`；notes 标记改为 `bias:+1(tier)` / `bias:+1(effort)`（旧 `bias:+1(cost_low)` 等同 `tier`）。规则 1 补一句指向规则 9。`SKILL.md` 第 3 步、`hosts/codex.md`、`dsh.md`、`deepseek.md`、`generic.md`、`playbook-template.md` 的 `cost_weight` 注释、README 中英文、PROMPT.md 同步。
- **原因/假设**：用户偏好（2026-11-25）：难度评估不太确定时，尽量提高一档模型或思考深度。原规则在 Claude Code 上拿不准仍选最低档，失败重来的代价（重新熟悉项目、交接丢上下文）通常大于差价。假设：高成本宿主只上调思考深度就能拿到大部分收益，花费增幅小于换模型。
- **验收指标**：带 `bias:+1(*)` 标记的任务，一次通过率比同档未上调的任务高至少 10 个百分点（每组至少 5 个任务）；`high` 宿主上调后每任务平均 cost_usd 增幅不超过 30%；返工率不上升。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### Codex 辅助执行者实机核实；修 macOS 上 W 通道起不来、Codex worker 提交不了
- **改动**：`scripts/cli-worker.sh` 启动 runner 时，没有 `setsid`（macOS）就改用 `python3` 的 `os.setsid()` + exec；runner 新增第 5 个参数，后端设 `BE_COMMIT=1` 时，CLI 退出码为 0 且 worktree 有改动，就在沙箱外 `git add -A && git commit` 到 `hq/<id>`（失败只写 `log`）。`scripts/backends/codex.sh` 在 `workspace-write` 下设 `BE_COMMIT=1` 并写 notes，文件头改为“已实机核实”。`tests/fixtures/fake-cli/codex` 按实测事件格式补 `thread.started`、`error` 警告项、`agent_message`、`cache_write_input_tokens`，新增 `FAKE_WRITE`；`tests/test_cli_worker.sh` 新增代提交 5 项用例；`tests/test_install.sh` 的 `wc -l` 去掉 BSD 前导空格。`references/hosts/codex.md` §5 第 1、3、7 条、`references/runtimes.md` W 节 codex 行的核实状态同步更新。
- **原因/假设**：2026-11-25 在 macOS 26.6.2 上用 codex-cli 0.172.0（模型 gpt-6.2-sol）实跑：① macOS 没有 `setsid`，`cli-worker.sh start` 后 runner 根本没起来，状态一直是 `unknown`（`test_cli_worker.sh` 27 项失败）；② Codex `workspace-write` 沙箱把 `.git` 当受保护路径，worktree 里 `git add` 建不了 `index.lock`，worker 无法提交，`--add-dir` 主仓库 `.git` 也无效。`-m`、`-c model_reasoning_effort=low|medium`、`-s read-only|workspace-write`、`--json`、`-` 都被接受（会话记录 `turn_context` 显示生效），usage 字段与 `be_usage` 一致，无需改。假设：代提交后，Codex 辅助任务在 macOS 上能按 `hq/<id>` 分支交付，主宿主照常审核。
- **验收指标**：开启 `assist: [codex]` 的运行里，codex 辅助任务因“分支上没有提交”而回收的次数 = 0；W 通道在 macOS 上 `state: unknown` 的 worker 数 = 0。
- **状态**：待验证（三套自测通过；smoke1c / smoke2 / smoke3 与 3 任务端到端（assist: codex，metrics 出现 3d）已实跑；`danger-full-access` 只在 `--help` 里核对，未实跑）
- **复盘报告**：无（人工改动）

## v0.5.0（2026-11-25）

### 辅助执行者：主宿主主攻难点，Codex / Kimi 承接中低难度
- **改动**：`calibration.md` 新增规则 10“分工路由”；`SKILL.md` 新增“辅助执行者”一节，第 1、3、4、8、9 步和授权配置、台账头部相应补充，支持 `/hq --assist <名单> [--assist-max T0|T1|T2]` 和 PLAYBOOK `assist`；`scripts/cli-worker.sh` 新增 `--env-file`（只注入 worker 进程，文件须 600，值不进 cmd/notes/输出）和 `--label`（写进 status/usage）；新建 `references/hosts/kimi.md`；`metrics-schema.md` task 新增可选字段 `assist`；`metrics.py` 新增“3d 辅助执行者 vs 主宿主”分组，脱敏导出保留 `assist`；`hq-retro` 复盘清单新增第 10 项；README 中英文、PROMPT.md 同步。
- **原因/假设**：用户希望大目标里难的、重要的任务由 Claude 自己做，其余交给 Codex、Kimi 等更便宜的模型并由 Claude 审核，以节省 Claude 额度、加快交付且不降质量。原来的 `worker_clis` 只是“允许用”，选档不会主动分流，也接不了 Kimi。假设：只把需求明确、低风险、易验证的 T0–T2 交出去，审核不降档、失败即收回，质量门槛不变，主宿主 tokens 明显下降。
- **验收指标**：开启 `assist` 的运行里（每组至少 5 个任务）：辅助各档一次通过率与主宿主同档相差不超过 20 个百分点；回收率（辅助任务的交接率）≤ 30%；返工率、合并通过率不劣于未开启时；主宿主侧每任务平均 tokens 下降。
- **状态**：待验证（`cli-worker.sh` 新参数和 metrics 分组已有自测；Kimi 接口、Codex 实际调用未实机运行）
- **复盘报告**：无（人工改动）

### 随 0.5.0 发布的此前未发布改动

补充 B 通道（云端子会话）通信能力的实测结论。只改文档。

### 子会话汇报在 auto 模式下不可用，补降级写法
- **改动**：`skills/hq/references/hosts/claude-code.md` §2 `message_worker` 行补主会话向子会话发消息的实测行为和 `priority` 三档，§5 新增“auto 模式下子会话主动汇报不可用”及巡检识别方法；`runtimes.md` B 通道补“回报可能发不出去”；`brief-template.md` 补“回报发不出去时不要停下，以交付格式和分支为准”；`SKILL.md` 监控一节补“`blocked` 且 `need_input` 多半是在等批准”。
- **原因/假设**：2026-11-25 用 haiku 子会话实测（权限模式继承 auto）：子会话 `send_message` 发给主会话会卡在人工批准上，发给兄弟会话被分类器拒绝，仓库里的 allow 规则和 `extra_allowed_tools` 预批准都没有放行。原文档默认子会话会主动回报，无人值守时会让主会话一直等不到消息。假设：说明里同时要求写交付文件、巡检识别 `need_input`，能让这类卡住在一次巡检内被发现。
- **验收指标**：auto 模式的云端运行里，因子会话等批准而卡住、且主会话超过 2 个巡检间隔才发现的任务 = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.4.8（2026-11-25）

用时比信号也排除时间数据矛盾的 run。

### actual/est 排除矛盾 run
- **改动**：`skills/hq/scripts/metrics.py` 先算效率表，再把标了“数据矛盾”的 run 的任务排除在 actual/est 用时比之外：按档位、按模型/深度、按宿主/通道的中位数和总体中位数都不再计入它们；分组新增 `ratio_excluded`，报告备注列写“用时比排除矛盾 run 的 N 条”。依赖用时比的“估时偏乐观”“可能存在降档空间”信号随之不受矛盾数据影响；一次通过率、升档率、成本等照常统计。`metrics-schema.md` 同步说明。`tests/test_metrics.py` 更新断言：fixtures 里 T2、sonnet/medium 的用时比只来自 r2，现在为空且不报“估时偏乐观”，T1 不受影响。
- **原因/假设**：v0.4.7 只让加速比信号跳过矛盾 run，档位和模型的用时比仍在用同一批不可信的 `actual_min`。测试数据里 T2 的“估时偏乐观”信号全部来自 r2，属于误报；真实数据把等审核、合并时间算进 `actual_min` 时，也会把估时偏差夸大，进而误导选档校准。
- **验收指标**：复盘中“估时偏乐观”“可能存在降档空间”信号所依据的任务里，来自矛盾 run 的 = 0；这两类信号给出后经复盘查证属实的比例 ≥ 80%。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.4.7（2026-11-25）

加速比口径：识别矛盾的时间数据，减少“加速比偏低”误报，写清 `actual_min` 怎么取。

### 加速比数据矛盾检测与信号收紧
- **改动**：`skills/hq/scripts/metrics.py` 效率表新增“加速比上限”（actual_min 之和 / critical_path_min）和“备注”列；加速比 > max_concurrency × 1.1、或某个任务的 actual_min > wall_min 时备注“数据矛盾”，该 run 不再产生加速比信号，改为提示“时间数据矛盾，先核对 actual_min 口径”；“加速比 < 1.3”信号只在加速比上限 ≥ 1.3（任务图本来允许并行）时给出，没记 critical_path_min 的 run 不判断。`metrics-schema.md` 写明 `actual_min` = 从派发到 worker 交付的墙钟时间、不含等审核和合并，并补充效率各列与矛盾判定；`runtimes.md` 的 worker_usage 加通用取法（W 取 `cli-worker.sh status` 的 `minutes`），`hosts/claude-code.md` 加 B 通道取法（`created_at` 到交付那一轮结束）。`tests/test_metrics.py` 更新 r2（矛盾）、r3（无关键路径不报）的断言，新增串行依赖链不报、可并行却串行执行要报、容差边界的测试。
- **原因/假设**：2026-11-25 云端复盘中，子代理发现测试数据 r2 加速比 3 而 max_concurrency 只有 1，怀疑公式有误。核实后公式正确（平均同时在跑的任务数），是数据自相矛盾：1 个并发下 3 个任务合计 90 分钟、单个任务 40 分钟，都超过整批 30 分钟。真实运行里如果 `actual_min` 把等审核、合并的时间算进去，会出现同样的虚高，而原报告不会提示。另外，原“加速比偏低”信号在串行依赖链上必然触发，是误报。
- **验收指标**：真实运行的复盘里，标“数据矛盾”的 run 占比在口径写清后的 5 次运行内降到 0；“加速比偏低”信号给出后，复盘确认属实（确有可以并行却没并行的任务）的比例 ≥ 80%。
- **状态**：待验证
- **复盘报告**：无（人工改动；起因见 2026-11-25 云端 hq-retro 验证）

---

## v0.4.6（2026-11-25）

运行记录可以保存进项目仓库，云端跨会话也能复盘；可以手动导出脱敏数据分享给插件作者。

### 运行记录保存进仓库
- **改动**：新增 `skills/hq/scripts/runs-persist.sh`：`save branch` 用 git 底层命令把 `.hq/runs/*.jsonl` 写进专用分支 `hq/runs` 的 `runs/` 下并推送（不碰工作区和当前分支；只追加；别的会话同时推送时重新拉取再试，最多 3 次；推不上退出码 3）；`save commit` 只把记录文件提交到当前分支；`fetch` 取回到 `.hq/runs-archive/`。`SKILL.md` 第 9 步删去“云端不需要保存”，按 PLAYBOOK 新项 `runs_persist: off|branch|commit` 保存，`branch` 推不上就降级为 `commit` 并改写 PLAYBOOK；云端没写这项时在第一次汇报里问一次。授权配置、`playbook-template.md` 加 `runs_persist`。`hq-retro` 第 1 步先 `fetch` 再把 `.hq/runs-archive` 一起汇总。新增 `tests/test_runs_persist.sh`（26 项）。README 中英文加“运行记录与数据分享”一节。
- **原因/假设**：云端容器回收后 `.hq/runs/` 丢失（2026-11-25 云端实测 `/hq-retro` 只看到本会话数据），主要在云端使用的项目永远凑不够复盘门槛。存进项目仓库后数据和代码在同一信任范围，不涉及第三方。
- **验收指标**：开了 `runs_persist: branch` 的云端项目，`/hq-retro` 的 run 数等于实际运行过的批次数（缺失 = 0）；`runs-persist.sh` 推送失败后降级为 `commit` 的次数单独记进 notes，比例不应超过 50%（超过说明云端默认应改为 `commit`）；保存步骤导致的 `autonomy_stops` 只有云端首次那一次。
- **状态**：待验证（本地用 bare 仓库测过并发、降级和取回；2026-11-25 云端会话实测 `save branch` 推送 `hq/runs` 成功、`fetch` 取回成功，但云端删不掉远程分支，测试分支需手动删除）
- **复盘报告**：无（人工改动）

### 手动导出脱敏数据
- **改动**：`metrics.py` 加 `--export-anon [--raw]`：先按白名单裁剪每条记录再汇总，只保留枚举、数字、布尔字段，删掉 `title`、`project`、`goal`、`notes`、`drift_note`、`tier_changes.reason` 和未知字段，`run_id` 哈希、`task_id` 换序号、时间只留日期、`verify_evidence` 只留有无；非法枚举和不合规的 model/effort 写 `other`。`hq-retro` 加 `/hq-retro --export`：完整显示导出内容并存到 `.hq/retro/export-<日期>.json`，由用户自己用新增的 `.github/ISSUE_TEMPLATE/retro-data.md` 开 issue，绝不自动上传；复盘报告末尾只提示一次（PLAYBOOK `share_hint`）。`metrics-schema.md` 写明白名单。`tests/test_metrics.py` 加 3 个测试（导出后指标不变、自由文本和未知字段不泄露、`--raw` 必须配 `--export-anon`）。
- **原因/假设**：插件作者只能看到自己的运行数据，选档校准缺少别的宿主、项目的样本。自动上传无处可传（其他用户没有仓库写权限，PR 和 issue 公开，自建服务要运维且会被云端代理拦），靠模型脱敏也不可靠；改为确定性白名单加用户主动分享，用户每次都能看到传出的完整内容。
- **验收指标**：收到的 retro-data issue 中，含任何自由文本或项目名的 = 0；`share_hint` 提示后用户反馈“被打扰”= 0；出现来自至少 2 个不同宿主的分享后，`calibration.md` 至少有 1 条改动的依据来自分享数据。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.4.5（2026-11-25）

新增常驻模式：同一个会话一批接一批地当总指挥，并支持接管已有会话。

### 常驻模式
- **改动**：`skills/hq/SKILL.md` 新增“常驻模式”一节（`/hq --stay`、“常驻司令部”进入，`/hq --stop`、“退出常驻”退出）：批次结束不退出、新目标开新一批（新 run_id，第 0 步照常判断）、提问不退出、上一批仍在跑时新批不能改其归属文件；接管已有会话时把聊天里的进度写进台账“接管背景”；台账头部加 `mode`、`skill_path`、`batch`，每回合发现记不清流程就重读 `skill_path`；每批任务表压成一行移到“历史批次”。description 加常驻触发词。`metrics-schema.md` run 记录加可选字段 `standing_seq`（读取方忽略未知字段，`metrics.py` 不需改）。`PROMPT.md` 加“常驻”一段。README 中英文加“常驻模式”一节，含不重开会话、靠读取 SKILL.md 接管的写法。版本号同步为 0.4.5。
- **原因/假设**：用户常在已积累大量上下文的会话里连续推进多批工作，开新会话要重新交代进度。常驻后不必换会话；状态写在台账里，压缩或换会话后也能接上。
- **验收指标**：带 `standing_seq` 的 run 中，第 2 批及以后的 run 质量门槛（漂移率、验证到位率、返工率）不差于非常驻 run；用户反馈“压缩后不再派子会话 / 忘了常驻”的次数 = 0；常驻 run 的 `autonomy_stops` 中因“接不上之前进度”而问用户的次数 = 0。
- **状态**：待验证（只做了文档改动和现有测试，未在真实会话里跑过多批）
- **复盘报告**：无（人工改动）

### 常驻模式：推荐下一批与完工声明
- **改动**：`SKILL.md` 常驻模式加“推荐下一批”：每批汇报后从台账（待办池、未派衍生任务、BLOCKED/FAILED、后续问题）、会话（接管背景未完成项、总目标未覆盖部分）和项目（路线图、待验证项、TODO/FIXME、open issue、失败测试）收集候选，只保留有来源的，最多 5 条并排序；回复“按推荐”开始，用户说过“按推荐自动继续”时直接开下一批。没有可执行候选且总目标已满足时明确声明“项目当前所有任务都已执行完毕，没有更多可执行任务了”，附检查过的来源。进入常驻时建“总目标”和“待办池”。内容多时派 T0/T1 只读调研，主会话不亲自读。`metrics-schema.md` run 加可选字段 `from_recommendation`、`recommended_next`。`PROMPT.md`、README 中英文、PROMPT.md 同步。
- **原因/假设**：用户不用每批自己想下一步；有证据的推荐减少遗漏，明确的完工声明避免空转或硬编任务。
- **补充（无目标进入）**：`/hq --stay` 不带目标时先探索项目（推荐来源之外补看 README/docs 定位、近 20 条提交、未合并分支、轻量测试和 lint、过期依赖或文档；大项目派 T1 只读调研），给出编号推荐，等用户回复编号、“按推荐”或自己的目标，进入时一律不自动开始；没找到待办时请用户给目标，不说完工。推荐统一编号，可按编号挑选。
- **验收指标**：无目标进入时，用户选用了至少一条推荐的比例 ≥ 50%；常驻 run 中 `from_recommendation=true` 的占比 ≥ 50%（推荐有用）；来自推荐的批次质量门槛不差于用户直接给目标的批次；完工声明后用户又指出“还有没做的既有任务”的次数 = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.4.4（2026-11-25）

修复版本：macOS 自带 bash 3.2 下 `install.sh` 无法安装。

### 修复 bash 3.2 下 unbound variable
- **改动**：macOS 自带 bash 3.2 在 UTF-8 locale 下会把非 ASCII 字节当成变量名的一部分，`install.sh` 第 312 行的 `$s（供` 被读成变量 `s\xEF…`，在 `set -u` 下报 `unbound variable` 并退出（用户实测 `./install.sh --host auto` 复现）。把所有紧跟非 ASCII 字符的变量改成 `${var}`，共 14 处：`install.sh`（下载失败、未知宿主、安装计划、安装、完成提示）、`adapters/render.sh`（模板描述、占位符注释、`--check` 提示）、`skills/hq/scripts/backends/{cursor,gemini,opencode}.sh`（忽略 `--effort` 的提示）。生成的模板内容不变（`render.sh --check` 三种格式一致）。`tests/test_install.sh` 加第 33 项回归检查（用 perl 扫描所有 `.sh`，macOS grep 不支持 `-P`），增至 72 项。版本号在 install.sh、两个 Claude 清单、Gemini 清单和 README 的安装命令同步为 0.4.4。
- **原因/假设**：macOS 是主要用户平台之一，默认 bash 就是 3.2；修复后 macOS 上能一次装好，W 通道的 cursor、gemini、opencode 后端在带 `--effort` 时也不会中途退出。
- **验收指标**：`tests/test_install.sh` 全部通过；macOS 自带 bash 下 `./install.sh --host auto` 退出码 0；用户反馈“install.sh 报 unbound variable”的问题数 = 0。
- **状态**：待验证（只在 Linux 的 bash 5 上跑过测试，macOS bash 3.2 待实机确认）
- **复盘报告**：无（人工改动）

---

## v0.4.3（2026-11-25）

本版本让整个仓库可以作为 Gemini CLI 扩展安装，并把 Gemini CLI 升级为原生宿主。依据 GitHub google-gemini/gemini-cli 的官方文档（2026-11-24 的提交：`docs/extensions/reference.md`、`docs/core/subagents.md`、`docs/cli/skills.md`、`docs/cli/custom-commands.md`），**没有实机运行**；官方把子代理标为预览功能。

### Gemini 扩展
- **改动**：仓库根目录新增 `gemini-extension.json`（name `hq-orchestrator`，不设 `contextFileName`）和 `commands/hq.toml`、`commands/hq-retro.toml`（`/hq <目标>`、`/hq-retro`，提示模型用 `activate_skill` 激活对应技能，`{{args}}` 传目标）；扩展的技能直接用现有 `skills/`。扩展**不带**子代理：根目录 `agents/` 会被 Claude Code 插件当成自己的子代理加载，所以模板放在 `adapters/gemini/agents/` 由 install.sh 安装。`install.sh` 在 `--host gemini` 且已装扩展时提示重复（用户目录的技能优先于扩展）；卸载提示包含 Gemini 模板和扩展卸载命令。版本号在 install.sh、两个 Claude 清单和 Gemini 清单四处一致（有测试）。
- **原因/假设**：只用 Gemini CLI 的用户一条 `gemini extensions install` 就能装好，并有和 Claude Code 一致的 `/hq` 入口。
- **验收指标**：`tests/test_install.sh` 全部通过；用户反馈“扩展装不上 / `/hq` 激活不了技能”的问题数 = 0；Claude Code 插件里不出现 `commands/*.toml` 对应的命令。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### Gemini CLI 原生宿主
- **改动**：新增 `skills/hq/references/hosts/gemini.md`（子代理以同名工具 `hq-t0…t4` 调用、同步返回、不能续发消息；与主会话共用工作区，改代码任务先建 worktree；没有思考深度，只靠模型区分档位；用量填 null，W 通道可读；成本系数默认 low）。`adapters/render.sh` 新增 gemini 格式（`name`、`description`、`kind: local`、可选 `model`、`max_turns: 100`、`timeout_mins: 60`），生成 `adapters/gemini/agents/` 和 README；`agent-dirs.tsv` 加 `~/.gemini/agents`；`hosts.tsv` 中 gemini 改为 native。`SKILL.md` 加 gemini 识别，脚本查找路径加扩展目录；`runtimes.md`、`calibration.md`（Gemini 行、规则 9 成本系数）、`generic.md` 同步。`tests/test_install.sh` 增至 71 项。
- **原因/假设**：Gemini CLI 子代理可在定义文件里设 `model`，档位能逐任务生效，比降级模式快。
- **验收指标**：3c 按宿主/通道 → `gemini/A` 组有 ≥3 个任务时一次通过率 ≥ 70%；notes 含 `tier:not-applied` 的 gemini 任务占比 ≤ 20%；问题数里“子代理越界改主工作区” = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.4.2（2026-11-25）

### W 通道后端化，新增 opencode、gemini、cursor
- **改动**：`skills/hq/scripts/cli-worker.sh` 拆成公共框架 + `scripts/backends/<cli>.sh`（`be_argv` 拼命令、`be_usage` 解析用量，接口见 `backends/README.md`）；codex、claude 行为不变。新增三个后端：opencode（`opencode run --model p/m#variant --format json`，简报走 stdin，`--effort` 追加为 variant，用量为 `step_finish` 的 input+output+reasoning+cache.write 逐步相加、cost 相加）、gemini（`gemini -m … --output-format stream-json --approval-mode … -p …`，简报走 stdin，用量取 `result.stats` 的 input_tokens−cached+output_tokens，不支持思考深度）、cursor（`cursor-agent -p --output-format stream-json --model … [--force] "<简报>"`，用量字段待核实）。后端可在建 worktree 前拒绝组合；映射有出入时写 `.hq/workers/<id>/notes` 并在 `start` 输出里返回。`--allow-dangerous` 闸门对所有 CLI 统一生效。`runtimes.md` W 节加各 CLI 映射表；`worker_clis` 可选值扩为五个，宿主自己的 CLI 不需授权；`generic.md` 让 Cursor、Gemini CLI 宿主经 W 用自己的 CLI 让档位生效；`opencode.md` 加 W 用法。假 CLI 加 opencode、gemini、cursor-agent；`tests/test_cli_worker.sh` 增至 53 项。
- **原因/假设**：Cursor、Gemini CLI 的原生子代理还不能按任务选模型，用它们自己的无界面命令做 worker 就能让档位生效；后端文件化后新增 CLI 只加一个文件。
- **依据**：opencode 来自 GitHub sst/opencode（2026-11-25）的 `run` 帮助夹具和 `run.rs`/`prompt.rs`；gemini 来自 google-gemini/gemini-cli 的 `docs/cli/headless.md`、`cli-reference.md` 和 `packages/core/src/output/types.ts`（2026-11-24）；cursor 来自官方参数页的检索摘要。**三者都未实机运行。**
- **验收指标**：`tests/test_cli_worker.sh` 全部通过；3c 按宿主/通道 → W 通道下 opencode/gemini/cursor 各组有 ≥3 个任务时一次通过率 ≥ 70%，`usage` 的 tokens 非 null 占比 ≥ 80%（cursor 除外，字段待核实）；问题数里“W worker 越界改主工作区” = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.4.1（2026-11-25）

本版本把 OpenCode（V2）升级为原生宿主，并让子代理档位模板由一份档位表生成。OpenCode 部分**只读过官方文档源码（GitHub sst/opencode，2026-11-25），没有实机运行**。

### OpenCode 宿主适配
- **改动**：新增 `skills/hq/references/hosts/opencode.md`（5 节：`subagent` 工具按 `hq-t0…t4` 派发、后台运行并以 `<subagent>` 消息通知、带 `sessionID` 续发消息；stop_worker、worker_usage 待核实；子代理与主会话共用工作目录，改代码任务由主会话先建 `.hq/worktrees/<id>` 并在派发前后检查主工作区 `git status`；成本系数按 provider 判断）。`SKILL.md` 第 1 步加 opencode 识别（与 dsh 的 `subagent` 以参数区分）；`runtimes.md`、`calibration.md` 加 OpenCode 行；`generic.md` 移出 OpenCode；`hosts.tsv` 中 opencode 改为 native。
- **原因/假设**：OpenCode V2 的子代理可在 agent 文件里设 `model: provider/model#variant`，五档能逐任务生效，比降级模式快且省。
- **验收指标**：3c 按宿主/通道 → `opencode/A` 组有 ≥3 个任务时一次通过率 ≥ 70%；notes 含 `tier:not-applied` 的 opencode 任务占比 ≤ 20%；问题数里“子代理越界改主工作区”= 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 子代理模板生成器与 `--with-agents`
- **改动**：新增 `adapters/tiers.tsv`（T0–T4 的思考深度、模型档次、适合任务）、`adapters/render.sh`（生成 codex TOML 和 OpenCode V2 Markdown，`--model-map` 填模型，`--check` 校验、`--all` 重新生成）、`adapters/agent-dirs.tsv`（模板安装目录）；`adapters/codex/agents/` 改为生成产物（内容只改了注释），新增 `adapters/opencode/agents/` 和 README。`install.sh` 新增 `--with-agents`（按所选宿主装模板）和 `--model-map`（只对一个宿主），保留 `--with-codex-agents`；卸载提示包含 OpenCode 模板目录。`tests/test_install.sh` 增至 64 项（生成结果与仓库一致、V2 格式、映射规则、非法映射、安装目录、多宿主、已存在不装一半、dry-run）。
- **原因/假设**：每加一个宿主就多 5 个手写模板，容易漂移；安装时直接填模型，避免用户手改占位符。
- **验收指标**：`tests/test_install.sh` 全部通过；用户反馈“模板模型未替换/格式错误”的问题数 = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.4.0（2026-11-25）

本版本让 hq 能一键安装到更多代理工具（OpenCode、Cursor、Gemini CLI），并把安装逻辑改为登记表驱动。新工具只是**基础支持**（降级模式 + W 通道，档位不生效），目录来自官方文档检索，**未实机运行**。设计与后续路线见 `docs/design-more-hosts.md`。

### 宿主登记表 + install.sh 重写
- **改动**：新增 `adapters/hosts.tsv`（宿主、级别、专属目录、会读取的目录、检测命令/目录、下一步说明）和 `adapters/skill-dirs.tsv`（目录 key 与个人/项目路径）；`install.sh` 改为读登记表，`--host` 支持 `auto`（按命令或配置目录检测）、逗号列表、`all`（全部登记宿主）、`both`（兼容）；新增 `--layout minimal|per-host`（默认 minimal：贪心选能覆盖所选工具的最少目录，打平时优先单个工具的专属目录），`--list`、`--update`、`--uninstall`；每个副本写 `.hq-install.json`，个人范围写 `~/.hq/skill-path`；不在仓库内运行时（`curl | bash`）先用 git 下载 `v<版本>` 标签（`HQ_REF`、`HQ_REPO_URL`、`HQ_CACHE_DIR` 可覆盖）到 `~/.hq-orchestrator/`。新增退出码 4（没有可操作的对象）、5（下载失败）。保持 bash 3.2 兼容、只复制文件、先检查后写入。
- **行为变化**：`--host all` 从“claude、codex、dsh 三处”改为“全部登记宿主 + 最小集合”，即只装 `~/.agents/skills` 和 `~/.claude/skills`；要旧行为用 `--layout per-host`。
- **原因/假设**：多数工具已共用 `.agents/skills`、`.claude/skills`，分发不难，难在别重复装、别让用户自己查目录；登记表让新增宿主只需加一行。
- **验收指标**：`tests/test_install.sh` 全部通过（48 项，含新宿主、最小集合、auto、list/update/uninstall、引导下载、登记表自洽）；用户反馈的安装问题数 = 0；在 OpenCode、Cursor、Gemini CLI 各实测一次能发现并触发 hq 技能。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 通用宿主文档与技能内的路径
- **改动**：新增 `skills/hq/references/hosts/generic.md`（OpenCode/Cursor/Gemini CLI/其他的识别表、能力表、档位记录方式 `tier:not-applied`、待核实项）；`SKILL.md` 第 1 步识别 opencode/cursor/gemini/other 并指向 generic.md，脚本查找先读 `~/.hq/skill-path` 再 find（路径加入 opencode/cursor/gemini 目录）；`hq-retro/SKILL.md` 同步；`metrics-schema.md` 的 host 取值加 `opencode`/`cursor`/`gemini`；`runtimes.md` 宿主索引更新；README 中英文更新安装说明并加入 `npx skills add`。
- **原因/假设**：装到新工具后，技能要能找到自己的脚本，并按统一方式记录 host，复盘才能按宿主比较。
- **验收指标**：3c 按宿主/通道 → opencode/cursor/gemini 的任务 host 字段都有值；缺记录任务数 = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.3.2（2026-11-25）

### 低成本宿主拿不准时上调一档
- **改动**：`calibration.md` 新增规则 9：按实际计费方设成本系数（Claude Code 为 high；Codex、dsh、DeepSeek 后端为 low），low 宿主拿不准难度时（离上一档 ≤1 分、模糊度 ≥1，或在两档间犹豫）上调一档，最多一档；关键路径上的小任务或遇到限流时不上调；上调的任务在 notes 记 `bias:+1(cost_low)`。`playbook-template.md` 授权区新增 `cost_weight`；`hosts/codex.md`、`dsh.md`、`deepseek.md` 第 3 节引用此规则；README 中英同步。
- **原因/假设**：用户偏好。Codex 和 DeepSeek 的额度比 Claude 耐用，选高的边际成本低，用低档失败重来的代价相对更高；上调一档能提高一次通过率，而用时增加可以接受。
- **验收指标**：low 宿主上 notes 含 `bias:+1(cost_low)` 的任务 ≥5 个后，其一次通过率不低于同宿主未上调的任务，且 actual/est 中位数不高于后者的 1.5 倍；否则收回或缩小适用范围。
- **状态**：待验证
- **复盘报告**：无（用户偏好，人工改动）

## v0.3.1（2026-11-25）

本版本把 DeepSeek Harness（dsh）作为第三个原生宿主接入，DeepSeek 的推荐路径改为 dsh。dsh 部分**只读过官方仓库 deepseek-ai/deepseek-harness 提交 4b399c3 的文档，没有实机运行**，验证清单见 README“待核实项与本机验证清单”。

### dsh 宿主适配
- **改动**：新增 `skills/hq/references/hosts/dsh.md`（5 节、9 项能力：`subagent` 逐次传 provider/model/reasoning_effort，首次先 `list_subagent_models`；完成通知 + `list_agents` 监控；`send_message`；Schedule 做 schedule_checkin；stop_worker、worker_usage 待核实；外部后端不能选模型；并发取子代理树容量与 resources.sh 槽位较小值；W 通道暂不接入）。`hosts/deepseek.md` 改为三条路径，路径一（推荐）为 dsh，原两条顺延为路径二、三。`SKILL.md` 第 1 步加 dsh 识别特征，`SKILL.md` 与 `hq-retro/SKILL.md` 的 find 路径加 `~/.dsh/skills`、`.dsh/skills`。`calibration.md` 加 dsh 映射行（T0–T2 flash low/low/medium，T3–T4 pro medium/high），`runtimes.md` 宿主索引、`metrics-schema.md` host 取值加 `dsh`。
- **原因/假设**：dsh 每次派子代理都能指定模型和思考深度，五个档位能逐任务生效，比经 Claude Code（`CLAUDE_CODE_EFFORT_LEVEL`/`CLAUDE_CODE_SUBAGENT_MODEL` 可能覆盖档位、B 通道走 Claude 模型）或 Codex 接入更直接。
- **验收指标**：3c 按宿主/通道 → `dsh/A` 组有 ≥3 个任务时一次通过率 ≥ 70%；3a 按档位 → dsh 宿主下 T3/T4 一次通过率不低于 T0–T2；PLAYBOOK 有 dsh 映射行；缺记录任务数 = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### install.sh：`--host dsh` 与 `--host all`
- **改动**：`install.sh` 的 `--host` 新增 `dsh`（个人范围 `${DSH_HOME:-~/.dsh}/skills`，项目范围 `<项目>/.dsh/skills`）和 `all`（三处都装）；`both` 保留作兼容（claude + codex）。usage 说明 dsh 也读 `~/.agents/skills`，装过 codex 不必重复装。`tests/test_install.sh` 补 dsh 个人/项目范围、`DSH_HOME`、`all`、`both` 兼容和 usage 说明的用例。
- **原因/假设**：让 dsh 用户一条命令装好；`all` 覆盖三种宿主，`both` 不破坏旧脚本。
- **验收指标**：`tests/test_install.sh` 全部通过；用户反馈的安装问题数 = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.3.0（2026-11-25）

本版本让插件宿主无关：能在 Claude Code、Codex 上运行，并能通过这两者接入 DeepSeek 后端；其他工具走 W 通道或降级模式。Codex 和 DeepSeek 部分**都没有实机运行过**，验证清单见 README“待核实项与本机验证清单”。验收指标都能从 `metrics.py` 报告直接读出（“小节名 → 列名”），新增“3c. 按宿主/通道”小节。

### SKILL.md 宿主无关化与宿主文档
- **改动**：`skills/hq/SKILL.md` 只用抽象能力（spawn_worker、monitor、message_worker、stop_worker、worker_usage、schedule_checkin、remote_workers、local_machine、concurrency_limit）；第 1 步按特征识别宿主；具体调用移到 `references/hosts/{claude-code,codex,deepseek}.md`，`runtimes.md` 改为能力和通道总览。
- **原因/假设**：同一套流程能跑在多个宿主上，宿主差异集中在宿主文档里维护，SKILL.md 不再随某个宿主的工具名变化。
- **验收指标**：3c 按宿主/通道 → 每个有 ≥3 个任务的宿主组，一次通过率 ≥ 70%；质量门槛 → Claude Code 宿主的漂移率不高于 v0.2 同类运行；缺记录任务数 = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 抽象档位 + 宿主映射
- **改动**：`skills/hq/calibration.md` 档位改为与宿主无关的 T0–T4“所需能力”，另列各宿主映射；首次在新宿主上运行时把实际映射写进 PLAYBOOK“选档偏好”。数值和修正规则不变。
- **原因/假设**：不同宿主模型名不同，但难度分档逻辑相同；按宿主分开记录，复盘才能比较。
- **验收指标**：3a 按档位 → 各档一次通过率 ≥ 80%（与 v0.2 相同阈值，不因换宿主下降）；PLAYBOOK 中每个用过的宿主都有映射行。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### W 通道：CLI 子进程 worker（含 sandbox 闸门）
- **改动**：新增 `skills/hq/scripts/cli-worker.sh`（start/status/stop/usage/list），在 `.hq/worktrees/<id>` 里后台运行 `codex exec` 或 `claude -p`。sandbox 默认 `workspace-write`；`danger-full-access`（claude 为 `--dangerously-skip-permissions`）必须同时传 `--allow-dangerous`，否则退出码 2。codex 用量按 `turn.completed.usage` 计算：input 扣除 cached，output 已含 reasoning 不重复加，usage 为线程累计值。跨厂商 worker 须在 PLAYBOOK 授权区开启 `worker_clis`，默认关闭。测试 `tests/test_cli_worker.sh`（假 CLI）。
- **原因/假设**：没有子代理能力的宿主也能并行；需要真正的进程隔离时有选择；高风险权限不能因一个参数或默认值被打开。
- **验收指标**：3c 按宿主/通道 → `*/W` 组一次通过率 ≥ 70%、tokens 为 null 的比例 ≤ 20%；W 任务的漂移率 ≤ 10%。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### Codex 适配模板
- **改动**：新增 `adapters/codex/agents/hq-t0…hq-t4.toml` 和说明。字段（必填 name/description/developer_instructions，可选 model/model_reasoning_effort）和目录（`~/.codex/agents/`、`<项目>/.codex/agents/`）已按官方文档核对（2026-11-25），未实机运行；模型名是占位符。
- **原因/假设**：Codex 原生子代理按档位选 agent，比 W 通道开销小、能并行。
- **验收指标**：3c 按宿主/通道 → `codex/*` 组一次通过率 ≥ 70%；复盘时 codex 宿主的 PLAYBOOK 有完整 T0–T4 映射。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### DeepSeek 后端两条接入路径
- **改动**：新增 `references/hosts/deepseek.md`：路径一 Claude Code 接 DeepSeek（档位合成 flash/pro 两档，不设 `CLAUDE_CODE_SUBAGENT_MODEL`），路径二 Codex 接 DeepSeek。标注风险：官方建议的 `CLAUDE_CODE_EFFORT_LEVEL=max` 可能覆盖按档位设置的 effort（未下结论），`claude-code.md`、`calibration.md` 同步标注，task notes 记 `effort_env:max`；cost_usd 不可信，notes 记 `billing:deepseek`。
- **原因/假设**：用户想用更便宜的后端；flash/pro 两档加思考深度能覆盖 T0–T4。
- **验收指标**：DeepSeek 后端的 T3/T4 任务一次通过率 ≥ 70%（3a 按档位，按 notes 过滤）；带 `effort_env:max` 与不带的同档任务，平均 tokens 差异在复盘中有结论。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 降级模式
- **改动**：`SKILL.md` 第 1 步：宿主没有子代理能力也用不了 W 时，主会话按同样的计划、台账、质量门槛串行亲自执行，channel 记 `main`；此时暂停铁律 1（不做重活），其余铁律照常。`PROMPT.md` 同步。
- **原因/假设**：在 OpenCode、Gemini CLI、Cursor 等工具里也能用同一套流程和数据记录。
- **验收指标**：3c 按宿主/通道 → `*/main` 组漂移率 ≤ 10%、缺记录任务数 = 0。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### install.sh
- **改动**：新增 `install.sh --host claude|codex|both [--scope user|project] [--with-codex-agents] [--force] [--dry-run]`：技能装到 `.claude/skills` 或 `.agents/skills`；agent 模板个人范围装到 `~/.codex/agents`，项目范围装到 `<项目>/.codex/agents`。先检查全部目标（含 agent 模板），已存在退出码 3，不装一半；不改任何配置。测试 `tests/test_install.sh`。
- **原因/假设**：多宿主的安装位置不同，手工复制容易放错。
- **验收指标**：用户反馈的安装问题数 = 0（复盘看 user_corrections 备注）；`tests/test_install.sh` 全部通过。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 运行数据增加宿主维度
- **改动**：`metrics-schema.md` 的 task/run 增加可选字段 `host`；跨厂商 model 写成 `<cli>:<模型名>`；`metrics.py` 报告新增“3c. 按宿主/通道”；`/hq-retro` 复盘清单第 9 项做跨宿主、跨厂商对比（每组 ≥3 个任务才比较）。
- **原因/假设**：没有宿主维度就无法判断哪个宿主、哪条通道更划算。
- **验收指标**：3c 按宿主/通道 → `unknown/*` 组任务占比 ≤ 10%（新运行都应填 host）。
- **状态**：待验证
- **复盘报告**：无（人工改动）

## v0.2.0（2026-11-24）

本版本是一次整体升级，下面每条都是假设，还没有数据。v0.1 没有运行数据，所以验收指标都写成绝对阈值，不和 v0.1 比；所有指标都能从 `metrics.py` 报告直接读出（“小节名 → 列名”）。

### 要不要编排的判断
- **改动**：`skills/hq/SKILL.md` 新增“第 0 步：要不要编排”：预计不到约 30 分钟或高度耦合的工作不编排，直接在当前会话做。
- **原因/假设**：编排有固定成本（实测一个小子代理约 7.3 万 token 花在熟悉项目上），小任务开子会话得不偿失。
- **验收指标**：效率 → 任务数 ≤ 2 的 run 占比 ≤ 20%（这类 run 本应不编排）；自主性 → user_corrections 每任务 ≤ 0.1。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 并行以总用时为准、小任务打包、难度单一
- **改动**：`skills/hq/SKILL.md` 第 2 步：以缩短关键路径为目标而不是并行数最多；小而相关的任务打包给一个子会话，约 15 分钟以上且文件不重叠才拆开；每个任务内部难度一致。
- **原因/假设**：每开一个会话都有启动成本；打包后总用时和成本都会下降，难度单一能减少中途调档。
- **验收指标**：效率 → 并行加速比 ≥ 1.3 且 wall/关键路径 ≤ 1.5；按档位 → 各档一次通过率 ≥ 80%；调档与检查点 → 升档任务数 / 总任务数 ≤ 15%。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 按风险分级验证
- **改动**：`skills/hq/SKILL.md` 第 8 步“验证分级”（doc / code / high / e2e）和 `references/brief-template.md` 的“验证”节：子会话只做本级该做的验证，只有 high 级主会话才逐个复跑验收命令，全量测试在归并后统一跑一次。
- **原因/假设**：减少多余验证，同时不放过高风险任务的问题。
- **验收指标**：质量门槛 → 验证到位率 ≥ 90%、合并通过率 ≥ 90%、integration 问题/任务 ≤ 0.2（少验证的代价会先在合并环节暴露）。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 选档移入 calibration.md，并算上失败重来的成本
- **改动**：打分表、档位表和修正规则从 `skills/hq/SKILL.md` 移到 `skills/hq/calibration.md`；新增规则 1（算上失败重来的成本）、规则 2（看不准先调研）、规则 6（不降档交接）。
- **原因/假设**：低档失败重来的总成本可能高于一次选对高档；复盘只调一个文件。
- **验收指标**：按档位 → 各档一次通过率 ≥ 80%、升档率 ≤ 15%；质量门槛 → 返工率 ≤ 10%。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 动态调档与检查点
- **改动**：`skills/hq/SKILL.md` 第 7 步“动态调档”、`references/brief-template.md`“遇到问题时”、`references/runtimes.md`“建议用户手动调档”：子会话在超范围衍生、难度超预期、同一问题失败 2 次时发 CHECKPOINT；卡住时升一档新开会话从分支接着做；不做降档交接。
- **原因/假设**：尽早发现选档错误，减少整任务失败后重来。
- **验收指标**：调档与检查点 → 升档任务中有检查点的比例 ≥ 50%（近似“升档发生在检查点，而不是等失败之后”）；质量门槛 → 漂移率 ≤ 10%。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 三项质量门槛
- **改动**：`skills/hq/SKILL.md` 第 8 步：把“不漂移、验证到位、问题少”定为质量门槛，审核和复盘（`skills/hq-retro/SKILL.md`）都以此为准；用时归入效率指标。
- **原因/假设**：用统一标准判断质量，优先于比时间和成本。
- **验收指标**：metrics 能稳定算出漂移率、验证到位率、各环节问题数（总览 → 缺记录任务数为 0 或 `-`，损坏行数为 0）；质量门槛 → 漂移率 ≤ 10%。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 记录数据与复盘
- **改动**：`skills/hq/SKILL.md` 第 9 步：每个任务、每次运行往 `.hq/runs/<run_id>.jsonl` 追加记录；新增 `references/metrics-schema.md`（格式 v1，含用量口径：`cost_usd` 为主要成本指标，`tokens` 不含缓存读取）、`scripts/metrics.py`（只读汇总，同一任务重复记录只算一次）、`/hq-retro` 技能、`references/playbook-template.md`、本文件。
- **原因/假设**：用数据而不是印象改进插件，改动可追溯、可验证、可撤回。
- **验收指标**：总览 → 缺记录任务数 / 任务数 ≤ 5%、损坏行数为 0；连续 2 次复盘能从数据中得出至少 1 条通过证据门槛的结论或明确的“无建议”（看 `.hq/retro/` 报告）。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 自主决策与停止条件
- **改动**：`skills/hq/SKILL.md` 铁律 2 和“自主决策与停止条件”：计划只通知不等确认，只有 3 类情况停下找用户，问题攒齐一次问；授权写在 PLAYBOOK“授权”区（`merge_default`、`open_pr`、`budget_usd`、`autonomy`）。
- **原因/假设**：减少不必要的打断，同时保证越权的事一定停下来。
- **验收指标**：自主性 → autonomy_stops / run 数 ≤ 1、user_corrections 每任务 ≤ 0.1；质量门槛 → major 数为 0（越权操作会表现为用户反馈的严重问题，原因写进 notes）。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.1.x（复盘后的小改进）

这三条来自 v0.1.0 实际运行后的人工复盘。当时还没有运行数据记录，所以只能等 v0.2 的数据来验证，状态都是“待验证”。

### 派 worktree 任务前检查忽略规则
- **改动**：`skills/hq/SKILL.md` 第 5 步（v0.2 起为第 6 步“派发”）：派 worktree 任务前确认 `.claude/worktrees/` 被 git 忽略，否则写入 `.git/info/exclude`；合并后清理 worktree 和临时分支。
- **原因/假设**：未被忽略时，子代理的临时目录显示为未跟踪文件，可能触发 hook 或被误提交。
- **验收指标**：之后的运行里，`notes` 写明由 worktree 目录未跟踪导致的问题数为 0（metrics 不单独统计，复盘时检索 notes）。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 巡检间隔按预计时长设定
- **改动**：`skills/hq/SKILL.md` 第 6 步（v0.2 起为第 7 步“监控”）：巡检间隔取预计时长的 1 到 1.5 倍，最短 3 分钟，最长 30 分钟。
- **原因/假设**：固定间隔对小任务太长、对大任务太密，会空转或拖慢收尾。
- **验收指标**：效率 → wall/关键路径 ≤ 1.5（巡检太稀会拖慢收尾、拉高这个比值）。巡检次数本身不记录，太密的代价只体现在主会话消耗上，暂不量化。
- **状态**：待验证
- **复盘报告**：无（人工改动）

### 云端删除远程分支可能失败时交给用户
- **改动**：`skills/hq/SKILL.md` 第 7 步（v0.2 起为第 8 步“审核与归并”第 5 项）：云端 Git 通道删除远程分支失败时，试一次就停，把分支列在最终汇报里交给用户。
- **原因/假设**：云端通道可能不允许删分支，反复重试和绕路只会浪费时间。
- **验收指标**：行为规则，无量化指标。之后的运行里，`notes` 写明由反复重试删分支造成的问题数为 0（复盘时检索 notes）。
- **状态**：待验证
- **复盘报告**：无（人工改动）

---

## v0.1.0（初版）

### 司令部模式初版
- **改动**：新增 `/hq` 技能（`skills/hq/SKILL.md`）、`references/brief-template.md`、`references/runtimes.md`、`scripts/resources.sh`、中英文 README。
- **原因/假设**：由主会话统筹规划，按难度给子会话选模型和思考深度，按系统资源控制并发，审核后归并。
- **验收指标**：初版，无量化指标。由 v0.2 的数据记录接手评估。
- **状态**：已验证（能完成真实的多任务编排运行；`tests/test_resources.sh` 通过）
- **复盘报告**：无
