# 审核收口办法（代码、文档、F 通道共用）

代码审核（`SKILL.md` 第 8 步）、阶段文档评审（`stages/common.md` 第 5 节）、F 通道外部会话的自审（`federated-sessions.md` 第 2 节）都按这一份收口。各处只规定“谁来审、意见写什么格式、看哪些产物”，轮次、分诊和停下的条件以本文件为准。

## 1. 触发：保留现有门槛，不给小修加审核

- 独立审核的触发门槛不变：high 级、T3 及以上、改动超过约 300 行；辅助执行者的产出超过约 150 行；辅助执行者的 T3、T4 产出必审（`SKILL.md` 第 8 步第 3 条）。阶段文档按各阶段技能的评审团。审核者用什么模型和思考深度按 `calibration.md` 规则 4（T3 产出至少用最强模型的低一级深度，如 opus/low；审核模型不弱于产出模型）。
- **跨厂商终审**：权限或提权、核心 SQL 迁移、加密、资金守恒这几类要用户签字的高风险任务（风险 2），已授权且预检通过的跨厂商只读 CLI（如 W 通道 `read-only`）可用时，最后一次独立冷审至少有 1 轮由**不同厂商**的模型做，占用第 4 节的轮数、不另加轮；裁决仍归主会话。不可用时，汇报和签字请求里都写明“仅同厂商审核，未做跨厂商复核”和原因。
- **不给小修新增全量审核**：没达到门槛的任务按验证分级由主会话看 diff 和证据，不另派审核。

## 2. 首轮：全量审，审核者不看实现者的结论

- 首轮全量审：审核者只拿到候选改动（门禁 `merge-gate.py check` 审过的那个提交）、验收标准和必要的上游产物，不看实现者的自评、思路和结论。
- **空历史派发**：宿主文档写明能否给审核者一个没有本会话历史的新上下文（`references/hosts/<host>.md` 第 5 节“空历史派发”）。做不到时（只能在同一会话里复核），审核记录标“同上下文复核”，汇报里照写，不算独立审核。
- 只读审核者返回**结构化意见**（每条：编号、严重度、位置、问题、依据、建议改法），不改文件；由主会话落盘到 `.hq/reviews/<任务号>.json`（格式见第 7 节）。

## 3. 分诊：主会话逐条定

每条意见标一种（非阻断的 Medium/Low 延后或立刻修属于常规战术决策，直接判定并用 `record.py decision --category review_triage` 留痕，不停下询问用户；轮数上限、发散型返工与 Hard Stops 仍须停下）：
- **采纳**（accept）：交给实现者修。
- **驳回**（reject）：必须写理由（按决策优先级：正确性 > 用户体验 > 一致性和可维护性 > 简单 > 成本）。
- **延后**（defer）：进待办（台账“待办池”或任务的 `followups`），写清什么时候做。

## 4. 次轮：只看上轮意见和受影响的部分

- 次轮只看上轮采纳的意见是否改好、驳回理由是否成立、修复的改动本身，以及受这次修复影响的回归；不重新全量审。
- **派第 2 轮及以后的修复之前**（即第 2 轮起，审完仍有要修的），先写 `.hq/reviews/<id>.json`（含本轮意见，格式见第 9 节）并 `record.py finish` 这个任务（`review` 传该文件，`review_outcome` 记 `rework`），按返回的 `alerts` 决定：有 `review_rounds`（到上限）就按下面“到上限”一条停下，不派修复；没有才 `register --retry` 后派。用户批准超过上限继续的，写进台账“决策”区和任务的 `notes`。修完再审后，对同一任务再 `finish` 一次写完整修订。
- **连续 2 轮都有 Medium 及以上**（`alerts` 出现 `review_divergence_early`）：这是预警，不是硬停。派下一轮修复前（R2→R3 分诊），主会话先分清是哪一种：
  - **同类或边界发散**（新问题和上一轮同类、落在上一轮新增规则的边界上，或在同一文件、同一机制上逐条加黑名单式补丁）：停补丁改架构，不在原会话续修，按 `calibration.md` 规则 5“发散型返工”换新会话做根因重构。
  - **新单点回归**（R1 的问题已闭合，这轮是修复引入的或别处新发现的单点问题）：可以在原会话定点收口。
  - 不论哪一种，都在续修说明和任务的 `notes` 里用一句话写明依据（定点收口的写“为何非补丁式修复”）。
- **返修换了任务号或换了批次**：`register` 时写 `chain`（被返修的任务，格式见 `metrics-schema.md`），每个任务只记自己这几轮；上限和连续多轮的告警由脚本沿 `chain` 接起来算，不从头数。
- 轮数上限：**默认 2 轮，高风险 3 轮**（high 级、或数据、安全、资金、迁移类任务）。阶段技能的 `--rounds` 在这个范围内取值。
- **硬边界**：触及轮数上限，或 `alerts` 出现 `review_divergence`（连续 3 轮有 Medium 及以上）时，禁止单点续修（针对意见逐条打补丁再审；主会话自己按意见小修也算）。即使 PLAYBOOK 授权自主加轮，加的轮也只能用于根因重构加增量复审：换新会话先定根因再改；复审只看重构的部分和受影响的回归，没改动的测试套件沿用已有结果，不重跑。
- 到上限仍有未决的阻断（blocker、Critical、High，或下面第 5 条照拦的问题）：**停下**，按 `calibration.md` 规则 5 走根因复核，或攒进“待问用户”问用户；**不自动通过**，也不再开新一轮碰运气。升高思考深度（规则 5 的 `escalation:high`）不重置轮数，到上限后同样要用户批准才能继续修。

## 5. 后发问题：照拦的和记待办的

- 任何轮次里发现的、影响**验收、数据、权限、回滚**的问题照拦，不管是第几轮才发现、是不是这次修复引入的。
- 其余后来才发现的问题（不是上轮意见、也不是修复引入的）记为**迟到发现**，进待办，不阻塞本次收口。

## 6. 两个现有触发条件，含义不同，分别保留

- **连续两轮同类不通过**（新问题和上一轮同类，或落在上一轮新增规则的边界上）：不升档、不在原会话续修，换新会话做根因复审（`calibration.md` 规则 5“发散型返工”）。
- **连续三轮有 Medium 及以上**（`metrics.py` 的“严重度不降”信号，看 `severity_by_round`）：另作风险提示，写进汇报和复盘，同样按规则 5 处理。

## 7. 高风险任务：合入前审候选、合入后复测组合

统一成一句：高风险任务（high 级：数据、安全、资金、迁移、公开 API）**合入前审候选**改动（独立审核 + 主会话逐条复跑验收命令），**合入后复测组合**（这一组合进集成分支后，跑受影响部分的校验；到了全量节点再跑全量）。不在合入后才第一次审。要用户签字的，请求签字前先完成第 1 节的跨厂商终审，或标注没做。

## 8. F 通道收口（裁决 1，2026-12-15）

外部会话自审和 HQ 侧审核外部会话产出时：
- 自审轮数上限同第 4 节：2 轮，风险 2 的任务 3 轮。到上限仍有阻断问题就停下，按 PARTIAL 交回，由 HQ 决定换做法还是收回（`dispatch.md` 第 4 节）；不在会话里接着修。
- **Critical 和 High 清零**才能收口。
- 首轮的 Medium **逐条分诊**（第 3 节）：影响验收、数据、权限、回滚的保留否决权，必须修；高风险任务里**修复引入**的 Medium 仍须修；其余写明**理由和负责人**（进待办）后可以收口（按常规战术决策用 `record.py decision --category review_triage` 留痕，不停下询问）。
- 同步卡片的“独立只读审查”栏写结论原文，带上未修的 Medium 及其处理，例如 `VERDICT: PASS (0 Critical / 0 High / 2 Medium 已分诊：1 修复、1 延后→B-017 负责人 S2)`。

## 9. 审核记录格式

主会话落盘到 `.hq/reviews/<任务号>.json`，`record.py finish` 从这里取审核轮数、每轮严重度和独立审核的事实（`review_rounds`、`severity_by_round`、`independent_review`），主会话不手抄：

```json
{
  "task_id": "t3",
  "independent": true,
  "reviewer": "t3-rev",
  "trigger": "high",
  "context": "fresh",
  "rounds": [
    {"findings": [
      {"id": "r1-1", "severity": "High", "where": "src/pay.py:40", "issue": "退款金额没校验", "triage": "accept"},
      {"id": "r1-2", "severity": "Low", "where": "src/pay.py:12", "issue": "命名", "triage": "defer", "to": "B-021"}
    ]},
    {"findings": []}
  ]
}
```

- `severity` 取 `Critical`/`High`/`Medium`/`Low`（阶段评审的 `blocker`/`major`/`minor` 分别按 Critical、High、Low 计；也接受单字母 `C`/`H`/`M`/`L`，大小写均可）。映射到 `metrics-schema.md` 的二级严重度（`found_issues[].severity`、`issues.severity_max`、`independent_review.major`）时统一为：`Critical`/`High` → `major`，`Medium`/`Low` → `minor`（与 `record.py review_facts()` 一致；阻断级 `Medium` 退修通过 `review_outcome: "rework"` 与 `severity_by_round` 的 `M` 体现，不新增 `medium` 枚举）。
- `independent`：是否做了独立审核（`context: "same"` 的同上下文复核写 `false`）；写 `true` 就必须写 `reviewer`（做审核的审核任务号或会话号，不能是任务自己或主会话），缺了 `finish` 拒收；手填 `independent_review` 同样要写。纯归档、合并任务不另记独立审核：审核记在被合入的任务上，它自己的 `verify_level` 按 `doc` 或 `code` 写；解决冲突时改了代码的，那部分按普通改动另审；`trigger` 取 `high`/`tier`/`lines`/`assist_lines`/`other`。
- `triage` 取 `accept`/`reject`/`defer`；`reject` 带 `reason`，`defer` 带 `to`（待办去处）。迟到发现加 `"late": true`。
- `finish` 没传 `review` 时，`.hq/reviews/<任务号>.json` 存在就直接读它；手填的轮数或问题数比它少就拒绝写入；手填了 `independent_review` 却没写轮数的，轮数从它补（按轮拆出的 `B-1-R2fix` 用基础任务 `B-1` 的文件）。文件按**被审任务**命名，审核任务自己不读，也不写累计轮数、`rework`、`independent_review` 和 `severity_max: "major"`。文件不是这个任务的（任务号重名），先移走。
- 每轮一项，没有问题的轮写空数组。不论审核事实来自这个文件还是手填，轮数 `≥ 2` 或检出 `Critical`/`High`（`major`），`record.py finish` 都拒绝写入 `review_outcome: "pass"` 或 `"pass_with_fixes"`（须记 `"rework"` 或 `"failed"`，退修重交付须用 `register --retry` 使 `attempts ≥ 2`）。
