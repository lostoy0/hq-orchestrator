# 计划清单格式（backlog.json）— 格式版本 hq-backlog/1

`/hq-plan` 写，`/hq` 读（按计划执行，见 `references/modes/backlog.md`）。给人看的版本计划在同目录的 `roadmap.md`；两者冲突时以本文件为准，`roadmap.md` 由它生成。

用 JSON 而不是 YAML：标准库就能读写和检查（`scripts/backlog-check.py`），不依赖第三方包。缩进 2 空格，每个任务一个对象，便于看 diff。

## 顶层

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| schema | `"hq-backlog/1"` | 是 | 格式版本 |
| project | 字符串 | 是 | 项目名 |
| updated | `YYYY-MM-DD` | 是 | 最后修改日期 |
| based_on | 对象 | 是 | 依据的产物及版本，如 `{"prd": "docs/product/prd.md@3", "architecture": "docs/tech/architecture.md@2"}`；没有的项省略 |
| requirements | 数组 | 是 | 需求索引，见下 |
| releases | 数组 | 是 | 版本，按先后排列，见下 |
| tasks | 数组 | 是 | 任务，见下 |
| milestones | 数组 | 否 | 外部就绪里程碑（账号开通、真机到位、客户交付资料等），见下 |
| imported_from | 字符串 | 否 | 由 `/hq-plan` 导入时写原计划路径。有这个字段时，任务超过 120 分钟的警告合并成一条（保留原计划的粒度，`/hq` 派发时再拆） |

## requirements（需求索引）

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| id | 大写前缀加编号，如 `F-001`、`NFR-001`、`REQ-001` | 是 | 和需求文档一致（需求文档用自己的编号时照用）；需求文档没有编号时由 `/hq-plan` 分配（见 `stages/common.md` 第 3 节） |
| title | 字符串 | 是 | 一句话 |
| priority | `P0` / `P1` / `P2` | 是 | P0 不做就不能上线。和需求文档一致：清单不能把需求文档的 P0 降级，确实要降级或改期先改需求文档 |
| release | 版本 id 或 `null` | 是 | 计划在哪个版本交付；`null` 表示暂不安排（P0 不允许 `null`，写了 `implemented` 的除外） |
| source | 字符串 | 否 | 出处，如 `docs/product/prd.md#登录` |
| implemented | 字符串 | 否 | 已有实现的证据：这条需求在现有代码里已经做完时写，写清去哪里核对（代码位置、测试名、提交或版本号），如 `src/auth/**，tests/auth/login.test.ts，v1.0 已上线`。写了它的需求不要求任务覆盖；只写“已实现”、`true` 不算。`backlog-check.py` 把这些需求单列出来供人核对 |

## releases（版本）

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| id | 以字母开头，如 `R1`、`M1` | 是 | 版本编号 |
| name | 字符串 | 是 | 如 `MVP`、`v1.1` |
| goal | 字符串 | 是 | 这个版本交付的用户价值，一两句 |
| exit_criteria | 字符串数组 | 是 | 发布条件（可检验） |

## milestones（外部就绪里程碑，可选）

不由 AI 决定、要等人或外部条件就绪的时间点。任务用 `ready_after` 引用它，`backlog-check.py` 算关键路径时这个任务不早于里程碑开始。

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| id | 大写前缀加名称，如 `M-ACCOUNTS`、`M-DEVICE` | 是 | 唯一 |
| name | 字符串 | 是 | 一句话，如“商店账号和支付测试账号开通” |
| at_min | 数字 ≥0 | 是 | 预计在项目开始后第几分钟就绪（和 `est_min` 同一把尺子；拿不准时往后估） |
| owner | 字符串 | 是 | 谁负责让它就绪，如 `客户`、`用户`、`运营` |

## tasks（任务）

| 字段 | 类型 | 必填 | 含义 |
|---|---|---|---|
| id | 大写前缀加编号，如 `B-001`；导入的计划保留原编号（如 `DF-V1-BASE01`） | 是 | 唯一，发布后不复用 |
| release | 版本 id | 是 | 所属版本 |
| title | 字符串 | 是 | 一句话 |
| kind | `code` / `docs` / `research` / `review` / `config` | 是 | 同 `metrics-schema.md` |
| requirements | 编号数组 | 是 | 实现哪些需求；纯基础设施任务可为空数组，但要在 `notes` 写明为谁服务 |
| depends_on | 任务 id 数组 | 是 | 前置任务；只能依赖同一版本或更早版本的任务 |
| owns | 字符串数组 | 是 | 负责的文件、目录或 glob（如 `src/auth/**`）；还不确定时写模块编号（如 `M-03`），`/hq` 派发时再落到文件。目录写成 `src/auth/` 或 `src/auth/**`（名字里带点的目录不加斜杠会被当成文件） |
| acceptance | 字符串数组 | 是 | 验收标准，至少 1 条，可检验：写成能判定对错的条件（“密码错 5 次锁定 10 分钟”），整条只是“功能正常”“没问题”“符合预期”“测试通过”“works”这类话的会报错 |
| verify_level | `doc` / `code` / `high` / `e2e` | 是 | 同 `SKILL.md` 第 8 步。风险（`score.risk`）为 2 的任务至少 `high`，不能是 `doc`、`code` |
| verify_cmd | 字符串或 `null` | `code`、`high` 时必填 | 能复跑的验证命令；`doc`、`e2e` 可为 `null` |
| score | 对象 | 是 | `calibration.md` 5 维打分：`{"scope":0-2,"ambiguity":0-2,"context":0-2,"risk":0-2,"verify":0-2}` |
| tier_score | 整数 0–10 | 是 | 5 维之和 |
| tier | `T0`–`T4` | 是 | 预估档位。按 `calibration.md` 分数线得出，可以按规则 9 上调；低于分数线时必须在 `tier_note` 写依据（例如 PLAYBOOK“选档偏好”里已验证的条目） |
| tier_note | 字符串 | 否 | 选档理由，一句话 |
| est_min | 数字 | 是 | 预计用时（分钟）；超过 120 建议拆分 |
| status | `todo` / `in_progress` / `done` / `blocked` / `dropped` / `hold` | 是 | 计划时一般是 `todo`；`hold` 表示在等别人的决定（例如客户还没确认的范围变更），`/hq` 不会派发，也不算进覆盖和关键路径；`dropped` 表示不做了，还没完成的任务不能再依赖它 |
| hold_reason | 字符串 | `hold` 时必填 | 在等谁的什么决定，如“等客户确认是否加入导出功能” |
| needs_human | 数组 | 否 | 需要人或真实环境的部分：`device`（真机）、`ios_build`（iOS 构建/签名）、`store_account`（应用商店账号）、`test_account`（支付等测试账号）、`customer_doc`（客户提供的资料）、`manual_check`（人工核对）。有这个字段的任务不会整个交给云端子会话 |
| human_step | 字符串 | 有 `needs_human` 时必填 | 需要人做的那一步，一句话，如“在真机上用测试账号下单并截图” |
| must_local | 字符串 | 否 | 只能在用户的电脑上执行的任务写原因，一句话，如“要用这台电脑上的 iOS 模拟器”。有这个字段的任务从不交给云端；判断标准见 `federated-sessions.md` 第 5 节。需要**人**动手的写 `needs_human`，两者可以同时有 |
| ready_after | 里程碑 id | 否 | 不早于这个里程碑开始，如 `"M-ACCOUNTS"` |
| run_id | 字符串或 `null` | 否 | `/hq` 执行它的 run |
| branch | 字符串或 `null` | 否 | 合并来源分支 |
| notes | 字符串 | 否 | 备注 |

## 示例

```json
{
  "schema": "hq-backlog/1",
  "project": "demo",
  "updated": "2026-11-26",
  "based_on": {"prd": "docs/product/prd.md@3"},
  "requirements": [
    {"id": "F-001", "title": "邮箱注册登录", "priority": "P0", "release": "R1", "source": "docs/product/prd.md#账号"}
  ],
  "releases": [
    {"id": "R1", "name": "MVP", "goal": "新用户能注册并完成第一次记账", "exit_criteria": ["F-001 验收标准全部通过", "e2e 冒烟通过"]}
  ],
  "tasks": [
    {
      "id": "B-001", "release": "R1", "title": "用户表与迁移", "kind": "code",
      "requirements": ["F-001"], "depends_on": [], "owns": ["db/migrations/**", "src/models/user.*"],
      "acceptance": ["迁移可正向和回滚", "邮箱唯一约束有测试"],
      "verify_level": "high", "verify_cmd": "npm test -- models/user",
      "score": {"scope": 1, "ambiguity": 0, "context": 1, "risk": 2, "verify": 0},
      "tier_score": 4, "tier": "T2", "tier_note": "数据迁移，风险 2",
      "est_min": 30, "status": "todo", "run_id": null, "branch": null
    },
    {
      "id": "B-002", "release": "R1", "title": "真机支付冒烟", "kind": "review",
      "requirements": ["F-001"], "depends_on": ["B-001"], "owns": ["tests/e2e/pay.*"],
      "acceptance": ["测试账号在真机上下单成功并有截图"],
      "verify_level": "e2e", "verify_cmd": null,
      "score": {"scope": 1, "ambiguity": 0, "context": 1, "risk": 1, "verify": 1},
      "tier_score": 4, "tier": "T2", "est_min": 30, "status": "todo",
      "needs_human": ["device", "test_account"], "human_step": "在真机上用支付测试账号走一遍下单，回报截图",
      "ready_after": "M-ACCOUNTS"
    },
    {
      "id": "B-003", "release": "R1", "title": "订单导出为表格", "kind": "code",
      "requirements": ["F-001"], "depends_on": [], "owns": ["src/export/**"],
      "acceptance": ["导出的表格列和页面一致"],
      "verify_level": "code", "verify_cmd": "npm test -- export",
      "score": {"scope": 1, "ambiguity": 1, "context": 0, "risk": 0, "verify": 0},
      "tier_score": 2, "tier": "T1", "est_min": 40, "status": "hold",
      "hold_reason": "范围变更，等客户确认是否加入本版本"
    }
  ],
  "milestones": [
    {"id": "M-ACCOUNTS", "name": "支付测试账号开通", "at_min": 240, "owner": "客户"}
  ]
}
```

## 检查

```bash
python3 <hq 技能目录>/scripts/backlog-check.py docs/plan/backlog.json [--prd docs/product/prd.md] [--format json]
```

退出码 0 = 没有错误（可能有警告），1 = 有错误，2 = 参数错误或文件读不了。错误必须改掉；警告要么改，要么在 `notes` 或 `tier_note` 写明理由。

- **需求来源**：`--prd` 给出的需求文档是计划和执行共用的需求索引，`/hq-plan` 的检查和 `/hq --backlog` 执行前的检查都带它。优先级只在定义处读：以编号开头的标题（下面的“优先级：P0”字段，或标题里直接写的 `〔P0〕`），和首列是编号的表格行；别处只是提到的编号算“优先级未识别”；标题或表格行里写了“已废弃”的编号不再要求进清单。没给 `--prd`，或需求文档里认不出编号时，输出写“需求来源：未核对”（`summary.prd_check.checked` 为 `false`），这时 P0 只按清单自己的需求索引检查。
- **错误**：缺必填字段（含 `hold` 没写 `hold_reason`、有 `needs_human` 没写 `human_step`）；取值不合法；`ready_after` 引用了不存在的里程碑；没有 hold 的任务依赖了 hold 的任务（会一直等下去）；还没完成的任务依赖了已取消（`dropped`）的任务；编号重复；依赖不存在、有环、依赖了更晚的版本；`tier_score` 不等于 5 维之和；档位低于分数线又没写 `tier_note`；P0 需求没有安排版本，或所在版本里没有任务覆盖它（`hold` 和 `dropped` 的任务不算覆盖；写了 `implemented` 证据的需求不要求）；`implemented` 没写出证据；需求文档里是 P0（含非功能需求）、清单的需求索引里却没有的编号，以及需求文档里是 P0、清单降了级又没有任务的需求；`code`、`high` 级的任务没有 `verify_cmd`；风险 2 的任务 `verify_level` 是 `doc` 或 `code`；验收标准整条只是“功能正常”“没问题”这类无法检验的话（这三条不追溯已完成、已取消的任务）；任务引用了不存在的需求或版本。
- **警告**：`est_min` 超过 120；档位低于分数线（已写 `tier_note`）；同一版本里没有依赖关系、都还没做完的两个任务 `owns` 重叠（并行时会改同一批文件）：条目相同、一个是目录而另一个在它下面、或通配能匹配到同一路径（如 `src/auth/**` 和 `src/auth/login.ts`），模块编号只比较是否相同；需求文档里出现、清单里却没有的非 P0 编号（认不出优先级的注明“是否 P0 未核对”）；清单里的优先级比需求文档低（按需求文档的优先级检查）；需求文档里认不出任何编号；P1 需求没有任务覆盖；写了 `human_step` 却没有 `needs_human`。
- **汇总**（`summary`）：每个版本的任务数、预计用时、最早完成时间（`finish_min`）、hold 数；全项目的关键路径（`critical_path_min`、`critical_path`，任务按依赖和 `ready_after` 里程碑排，资源不限；被里程碑卡住时路径以里程碑 id 开头；不含 `hold`、`dropped`）；`critical_tasks` 是所有没有余量的任务（`critical_path` 只是其中一条示例路径，并列的最长前驱都算，和 `depends_on` 的书写顺序无关）；`hold` 任务列表和原因；`needs_human` 任务数，以及其中哪些在关键路径上（按 `critical_tasks` 算，这些最该提前安排人）；`implemented`（已有实现、不要求任务覆盖的需求和各自的证据）；`prd_check`（需求来源核对情况）。
