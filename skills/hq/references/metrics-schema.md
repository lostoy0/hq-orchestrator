# HQ 运行数据格式（metrics schema）— 格式版本 v1

主会话把每个子任务和每次运行的数据记录成 JSONL：一行一个 JSON 对象，文件路径 `.hq/runs/<run_id>.jsonl`。
用 `skills/hq/scripts/metrics.py` 汇总成指标报告，`/hq-retro` 复盘时只读报告、不读原始记录。

## 通用规则

- 编码 UTF-8，一行一个对象，行内不能换行。
- `type` 取 `"task"`、`"run"` 或 `"merge"`（v0.11.0 起，合入组）。其他 type（包括旧版本写过的 `"monitor"`）、未知字段，读取方一律忽略。
- 所有字段都可能缺失或为 `null`，读取方必须容错；写入方拿不到值时写 `null`（不要编造）。
- 损坏的行（不是合法 JSON，或不是对象）由读取方跳过并计数。
- 一个 run 对应一个文件：多条 `task` 记录 + 一条 `run` 记录。`task` 通过 `run_id` 关联所属 run。
- 一个任务只记一条 `task`（重试、升档都累加在同一条里），每条都是**完整记录**。要更新一条记录：直接改原来那一行，或在同一个文件里追加一条带全部字段的完整记录；不要追加只含变化字段的行。
- **同一条记录读到多次时**（同一 `run_id`+`task_id`；同一次运行常常既在 `.hq/runs/` 又在 `.hq/runs-archive/`、`~/.claude/hq/runs/`），读取方只算一条，按下面的规则定用哪一条，**不把几行的字段拼成一条**：
  - 内容完全相同：算一条。
  - 同一个文件里，后一行保留了前一行所有有值的字段（嵌套对象里的也算；`null`、空串、空列表不算有值，`false` 和 0 算）：是完整修订，用后一行。
  - 同一个文件里，后一行丢了或清空了前一行已有的值：是**残缺行**，隔离，仍用前一行。（只是把已有的值重复了一部分、没有任何新内容的行直接忽略，不算残缺行。）
  - 不同文件之间没有先后：一份只比另一份多内容（共有的字段值都相同；`null` 填上了值、列表在末尾追加、列表项多了字段都算，比如回填了 `fixed_in` 的 `followups`）时用内容多的那份；一份文件自己的历史里已经有另一份的那一版（它是在那一版之后追加的修订）时用它；其余情况（同一个字段两边的值不一样）是**冲突**，保留先读到的那份（`/hq-retro` 的命令把项目自己的 `.hq/runs` 排在最前），另一份隔离。冲突双方只有一份是完整记录时，保留完整的那份。冲突说明有一份副本过期了：确认哪份对，把另一处改成一样（或删掉过期的副本）。
  - 被隔离的行不计入任何统计，在报告总览、JSON `quarantine` 和 `--check-run` 里逐条列出（文件、行号、涉及的字段）；所在的 run 按“记录异常”处理（见“汇总口径”）。
- `run` 记录按同样的规则处理：一个 run 只有一条有效的 run 行。开始时写了一行、收尾又追加一行而后一行没带上前一行的字段，后一行就是残缺行。
- `merge` 记录也一样：同一 `run_id`+`batch_id`+`group_seq`（`batch_id` 可省略）只算一条；没有 `group_seq` 的 merge 记录，内容完全相同的只算一条。没有 `task_id` 的 task 记录不去重。
- **不同项目的同名 run 分开算**：一个文件里某个 run 的项目取它 run 行的 `project`，没有时取第一条带 `project` 的 task 行的。同一个 `run_id` 出现在两个不同项目的文件里时算两个 run，报告里写作 `<项目>/<run_id>`，总览提示重名（JSON `overview.run_id_collisions`）；`--project` 在这之后筛选。都没写 `project` 的同名 run 无法区分，仍会合在一起，所以 run 行要写 `project`。
- 格式版本：**v1**。run 记录里的 `plugin_version`/`plugin_version_at_start` 是插件版本，不是格式版本。不兼容改动必须升版本号；只新增可选字段、放宽取值的改动（如 v0.3.3 的 `found_issues`、`followups`、`verify_pass: "partial"`）仍是 v1。

## task 记录

写入用 `scripts/record.py`（第 1 波起）：派发时 `register` 整批登记，收尾时 `finish` 写完整记录。**旧 run**：登记表没有 `checks` 的 run 是旧版本开始的，给它补记时，缺 2026-12-31 之后新增的必填字段只提醒、不拒绝。下表“何时填写”是字段的含义和时点；实际由谁填：判断类字段（`verify_pass`、`verify_evidence`、`issues`、`review_outcome`、`user_corrections`、`drift`/`drift_note`、`notes`、用量、`found_issues`、`followups`、`handoffs`、`derived_tasks`、`checkpoints`）由主会话给，其余由脚本从登记表、worker 目录、门禁输出（`merge-gate.py`）、审核记录（`review-protocol.md` 第 9 节）和 git 补，时间戳由脚本打。子会话的交付报告是数据来源。

| 字段 | 类型 / 取值 | 含义 | 何时填写 |
|---|---|---|---|
| type | `"task"` | 记录类型 | 创建时 |
| run_id | 字符串 | 所属 run | 创建时 |
| task_id | 字符串 | 任务 id（如 `t2`） | 规划完成时 |
| title | 字符串 | 任务标题 | 规划完成时 |
| project | 字符串 | 项目名 | 规划完成时 |
| kind | `code`/`docs`/`research`/`review`/`config` | 任务类型 | 规划完成时 |
| risk | `low`/`med`/`high` | 风险等级 | 规划完成时 |
| tier_score | 整数 0–10 | 难度评估总分 | 难度评估时 |
| tier | `T0`–`T4` | 最终使用的档位 | 难度评估时；升降档后更新为最终值 |
| plan_tier | `T0`–`T4`（可选，v0.6.0 起） | 按计划清单执行时，清单里预估的档位（`/hq-plan` 打分）；不是按计划执行的任务省略 | 规划完成时 |
| host | `claude-code`/`codex`/`dsh`/`opencode`/`cursor`/`antigravity`/`other`（可选） | 主会话所在宿主 | 派发时 |
| model | 字符串 | 最终使用的模型（写实际模型；`inherit`、`unknown` 按没填算，比不了选档）；沿用主会话模型时可写 `inherit`，但批次顶层或任务上必须有 `host_model`（主会话自己的模型，可写 `<模型>/<深度>`），`record.py register` 换成它并加 `model:inherit` 标记，没有就拒绝登记；跨厂商（非宿主自带模型）写成 `<cli>:<模型名>`，如 `codex:<模型名>`。思考深度写在 `effort`，不拼进模型名：`<模型名>/<深度>` 又没写 `effort` 的，`record.py` 拆开并提醒；本来就带 `/` 的模型名（`<供应商>/<模型名>`）必须写 `effort`，不能指定深度的写 `none` | 派发时（升降档后更新） |
| effort | 字符串 | 思考深度（low/medium/high/xhigh…） | 派发时（升降档后更新） |
| channel | `A`/`B`/`C`/`D`/`W`/`F`/`main` | 派发通道。`W` 是 CLI 子进程 worker（`cli-worker.sh`）；`F` 是联邦外部会话（`federated-sessions.md`）；`main` 表示主会话自己做（含降级模式） | 派发时 |
| est_min | 数字 | 预计用时（分钟） | 派发前 |
| actual_min | 数字或 null | 实际用时（分钟）：从派发到 worker 交付的墙钟时间，**不含**等待审核、合并的时间；多轮复用子代理支持分段活跃计时（`record.py mark --claimed` 结束当前活跃段累加至 `active_min`，`mark --dispatched` 续做或 `register --retry` 再派开新段，不计空闲等待）；`channel: "F"` 仅计外部实耗，通过 `record.py mark --minutes <N>` 或 `finish` 的 `external_min` 写入同步卡片实报用时，没写就加 `dispatch_attempts` 里各次的 `minutes`，都没有才写 `null`（**禁止**回退为 HQ 同步耗时 `dispatched_at→end`）；`kind: "review"`（`REV-*`）仅计审核任务自身活跃耗时，拿不到写 `null`（不填整批 `wall_min`）。任何通道算出 0 都说明没计到时，按缺失写 `null` 并提醒（主会话自己做的任务要开工前先 `register`）。其余取法见 `runtimes.md` 的 worker_usage | 审核归并后 |
| tokens | 整数或 null | 消耗 token，口径见下方“用量口径” | 子会话交付后，拿不到写 null |
| tokens_incl_cache_read | 整数或 null（可选，2026-12-15 起） | **含缓存读取**的 token 总量。只拿得到总数、分不出缓存读取时（A 通道的 `subagent_tokens`）写这里，`tokens` 照样写 null；两个口径不相加、不互相回填，见“用量口径” | 子会话交付后，拿不到写 null |
| cost_usd | 数字或 null | 花费（美元），**主要成本指标** | 同上 |
| cost_missing_reason | 字符串（可选，2027-01-01 起） | `cost_usd` 为什么拿不到。B 通道任务两个都没写时 `finish` 拒收；之后补上 `cost_usd` 就自动去掉 | 收尾时 |
| attempts | 整数 ≥ 1 | 尝试次数（首次为 1）；审核退回同一 worker 修复 major 后重新交付时（含经 `message_worker` 复用原空闲 worker 原地修复）同样加 1。缺失、null、布尔（`true` 不是 1）、文字（`"1"`）、0 或小数都算“尝试次数未知”：不算一次通过，也不算未通过 | 每次重试或审核退回修 major 重交付时累加 |
| tier_changes | `[{from,to,reason}]` | 档位变更历史，无变更为 `[]`。`to` 比 `from` 高是升档，低是降档；同档（如辅助执行者交回主宿主同档）两者都不算；`from`/`to` 缺失或不是 `T0`–`T4` 的算“方向不明” | 每次升降档时追加 |
| model_changes | `[{from,to,reason}]`（可选，v0.33.0 起） | `register --retry` 换了模型或深度时自动追加，`from`/`to` 写 `<模型>/<深度>`；没换过就没有这个字段 | 重试时 |
| dispatch_attempts | `[{attempt,model,effort,est_min,minutes,status,decision,self_review_rounds}]`（可选，v0.33.0 起） | 经协同分支外派的每次尝试，`record.py finish` 从 `.hq/dispatch-facts/<任务号>.json` 读，不手填。`minutes` 是这次尝试的用时，`decision` 取 `accept`/`rework`/`abandon`/`cancel`，`self_review_rounds` 是执行端自己审了几轮，没报就是 null，和 `review_rounds`（HQ 侧冷审）是两回事。没手报用时时，各次 `minutes` 的和就是 `actual_min`；最后被收回的（`cancel`）也先这样加，但缺接手那段，`finish` 会提示用 `external_min` 补全 | 收尾时 |
| handoffs | 整数 | 中途交接给其他会话/模型的次数。外派任务失败或被收回时必须写：收回给自己人接手的 ≥ 1，直接放弃的 0 | 发生交接时累加 |
| derived_tasks | 整数 | 由本任务派生出的新任务数 | 审核时 |
| checkpoints | 整数 | 子会话发出 CHECKPOINT 的次数 | 收到时累加 |
| user_manual_adjust | 布尔 | 用户是否手动调整过模型/档位/计划 | 发生时 |
| scope_violation | 布尔 | 是否改了范围之外的文件 | 审核时 |
| drift | 布尔 | 是否偏离任务目标 | 审核时 |
| drift_note | 字符串 | 偏离说明 | 审核时 |
| verify_level | `doc`/`code`/`high`/`e2e` | 说明里规定的验证级别（见 `SKILL.md` 第 8 步分级表） | 派发时 |
| verify_evidence | 字符串 | 验证证据（命令输出摘要等），空表示没做验证或没给证据 | 审核时 |
| verify_pass | 布尔或 `"partial"` | 验证是否通过。被审/实现任务只做了部分验证（如缺环境未实机运行）写 `"partial"`，并在 `verify_evidence` 写明缺了哪一步，不要为了好看写 `true`；只读审核任务（`kind: "review"`）只要完整审阅了规定范围的 diff/代码与契约并输出结构化发现清单，其自身 `verify_pass` 记 `true`（仅未审完规定范围时才记 `"partial"`） | 审核时 |
| issues | `{review,integration,user,severity_max,severity_by_stage}` | 问题数：审核发现 / 合并时发现 / 用户反馈（≥ 0 的整数）；`severity_max` 取 `none`/`minor`/`major`，是整个任务最严重的一个。`severity_by_stage`（可选，2026-12-15 起）是 `{review, integration, user}`，每个环节发现的问题里最严重的一个（`none`/`minor`/`major`）：审核拦住了 major、用户又报了 minor 时写 `{"review":"major","user":"minor"}`，否则只看 `severity_max` 分不出 major 是不是漏到了用户（见“漏网 major”） | 审核、合并、用户反馈时更新 |
| found_issues | `[{severity, origin_task_id, stage}]`（可选，v0.3.3 起；`stage` 可选） | 审核类任务（合入前独立冷审、合入后集成审核）**自己发现的**问题，每个问题一项：`severity` 取封闭二级枚举 `minor`/`major`（统一映射：`Critical`/`High` → `major`，`Medium`/`Low` → `minor`；阻断级 `Medium` 退修由 `review_outcome: "rework"` 与 `severity_by_round` 的 `M` 体现），`origin_task_id` 是引入问题的任务的 `task_id`（必须是同一 run 已登记的非审核任务；在别的 run 的写 `<run_id>/<task_id>`，那个 run 里要有它的记录；否则 `record.py finish` 拒绝写入），`stage`（可选）取 `"review"`（合入前独立冷审）或 `"integration"`（合入后集成审核）。仅 `stage: "integration"`（或兼容旧数据未写 `stage` 且来源任务 `issues.review == 0`）汇总时计入来源任务的 `integration` 问题数与漏网 major，不计入审核任务自己；合入前独立冷审（`stage: "review"`）不叠加到 `integration` 与漏网 major；合入后集成审核不要再把同一批问题重复写进来源任务的 `issues.integration` | 审核任务交付后 |
| followups | `[{desc, fixed_in}]`（可选，v0.3.3 起） | 本任务留下的待修项（审核时“先合并、之后再修”的小问题）：`desc` 一句话描述；`fixed_in` 是修复它的版本号、`run_id/task_id` 或已转入的外部待办编号（如 `B-017`），还没修且未转出写 `null`。延期 Low 转入外部待办或在后续批次修复完成后，须回填原记录的 `fixed_in`（直接改旧记录那一行的这个字段，或通过 `record.py finish` 追加完整修订行；不要另追加一条只含这个字段的行，那是残缺行，会被隔离） | 审核时登记，修复或转待办时回填 |
| review_outcome | `pass`/`pass_with_fixes`/`rework`/`failed` | 审核结论：`pass`（无实质问题）、`pass_with_fixes`（仅 minor 且无 major 退回）、`rework`（检出任一 major 缺陷或退回 worker 重做/修复，含通过 `message_worker` 复用原空闲 worker 原地修复）、`failed`（未通过/放弃）。审核任务（`kind: "review"`）只写自己这一轮：审完了写 `pass`，没审完写 `failed`；被审任务的 `rework`、累计 `review_rounds` 和 `severity_by_round`、`independent_review`、`severity_max: "major"` 只写在被审任务上，`record.py finish` 拒绝写到审核任务；审核任务自己不要求再做独立审核 | 审核时 |
| user_corrections | 整数 | 用户纠正次数；没填按“未知”报覆盖率，不等于 0 | 发生时累加；收尾后发生的用 `record.py late --correction` |
| assist | 字符串或 null | 可选（v0.5.0 起）。由辅助执行者完成时写 profile 名（如 `kimi`、`codex`），主宿主自己做的写 null 或省略。辅助失败被主宿主接手时仍写原 profile，靠 `handoffs` 区分 | 任务结束时 |
| shard_group / task_type | 字符串（可选，v0.11.0 起） | 分片任务所属的分片组（同一批同一种工作单元，如 `patrol`）；任务类型（`patrol` 巡检、`dev` 开发、`docs`、`test`…） | 规划完成时 |
| units_planned / units_actual | 整数（可选） | 计划和实际完成的工作单元数 | 规划时 / 交付后 |
| unit_min_est / overhead_min | 数字（可选） | 预估的单元耗时、子会话固定开销（分钟） | 规划时 |
| resplit / resplit_from | 布尔 / 字符串（可选） | 本片是否被再拆；由哪片拆出来 | 再拆时 |
| test_scope / test_min | `related`/`full`、数字（可选） | 子会话的测试范围（关联 / 全量）和测试耗时 | 交付后 |
| rework_rounds | 整数（可选） | 返工轮数（修复后复测、同一问题反复出现、被退回） | 交付后 |
| review_rounds | 整数 ≥ 0（可选，v0.24.6 起） | 冷审轮数：独立/冷审查一共审了几轮（第一次审核算第 1 轮，每次修复后再审加 1）。≥ 2 计入返工率；拿不到写 null，不要只在 notes 里写“第 N 轮” | 每轮审核后更新 |
| severity_by_round | 字符串（可选，v0.24.6 起） | 每轮冷审发现的问题按严重度计数，旧轮在前、轮间用 `>`：`M2L5>M1L4` 是第 1 轮 2 个 Medium、5 个 Low，第 2 轮 1 个 Medium、4 个 Low。`C`/`H`/`M`/`L` = Critical/High/Medium/Low，没有问题的轮写 `0`。轮数应等于 `review_rounds`；只写了这个字段时按它的轮数算 `review_rounds`。用于“严重度不降”信号 | 每轮审核后追加 |
| flags | 字符串数组（可选，v0.11.0 起） | 规则标记，用于按规则分组复盘：`bias:+1(tier)`、`bias:+1(effort)`（规则 9 上调）、`downgrade:user_allowed(-N)`（规则 11 授权降档）、`rate_limited`、`assist_unavailable:<原因>`、`assist_auto_models`、`billing:<计费方>`、`effort_env:<值>`、`tier:not-applied`、`model:inherit`（A 通道默认沿用主会话模型、未显式切档）、`model:assumed`（F 通道同步卡片未回报实际模型而按开工报备或包推荐回填，隔离假设模型免污染 3b 对比）、`escalation:noop`（高一档与当前档配置相同，升档无效，v0.12.0 起）、`escalation:high`（T3、T4 反复解决不了，档位不变、思考深度升到 high，规则 5）、`pack_model:current|param|auto`（`/hq --pack` 外部任务包的模型来源：当前会话模型 / 命令参数指定 / 按映射自动推荐，v0.22.0 起）。旧数据写在 notes 里的同样识别（`bias:+1(cost_low)` 视为 `bias:+1(tier)`） | 发生时追加 |
| score | `{scope,ambiguity,context,risk,verify}`（可选，v0.12.0 起） | 难度评估 5 维打分（`calibration.md` “5 维打分”表），每项整数 0–2。用来检验哪一维打偏了；拿不到的维度写 null | 难度评估时 |
| chain | 字符串（可选，2026-12-31 起） | 返修任务换了任务号或换了 run 时，写它返修的那个任务：同一 run 写任务号，别的 run 写 `<run_id>/<task_id>`。`register` 时写，找不到那个任务就拒绝；审核任务不写。每个任务的 `review_rounds`、`severity_by_round` 只写自己这几轮，轮数上限和连续多轮 Medium 及以上的告警由脚本沿 `chain` 接起来算。没换任务号、同一 run 里 `register --retry` 的不用写 | 派发时 |
| fixes_task | 字符串（可选，2027-01-01 起） | 修的是合入后才发现的问题时，写引入它的任务 `<run_id>/<task_id>`；`register` 给出为来源任务补记的完整 `late` 命令，找不到来源只提醒。三个引用各管一件事，写法和查找规则相同，不重复填：合入前按审核意见返修写 `chain`（接着算审核轮数），合入后修问题写 `fixes_task`（不接轮数），审核任务指出问题是谁引入的写 `found_issues[].origin_task_id` | 派发时 |
| independent_review | `{ran,trigger,findings,major,reviewer}`（可选，v0.12.0 起） | 独立审核：`ran` 布尔（本任务是否实际做了独立审核；触发了但没做写 false）；`reviewer` 是做审核的审核任务号或会话号（2026-12-31 起 `ran` 为 true 时 `finish` 必须有，不能是任务自己或主会话；脱敏导出不带）；`trigger` 取 `high`（high 级）/`tier`（T3 及以上）/`lines`（改动超过约 300 行）/`assist_lines`（辅助执行者产出超过约 150 行）/`other`；`findings` 审核发现的问题数（含 Medium 和 Low），`major` 其中 major 数（整数），只数 Critical 和 High，**Medium 不算**，与 `found_issues[].severity` 同一映射。先合入、后批量独立审核的任务在审核完成后，须向同一 jsonl 追加该 `run_id`+`task_id` 的完整覆盖行（`record.py finish` 修订），补全 `independent_review` 并同步更新 `review_outcome` 与 `issues.severity_max`。没触发独立审核的任务省略整个字段 | 审核时（批量后审完成后补记） |
| review_wait_min | 数字（可选，v0.12.0 起） | 子会话交付到主会话开始审核的分钟数（不含在 `actual_min` 里）；用来判断巡检间隔是否偏长。`record.py` 可结合 `claimed_at` 与 `mark --review-start` 或关联审核任务的派发时间自动计算，也可在 `finish` 中直接传入 | 开始审核时 |
| dispatched_at / finished_at | ISO8601 字符串（可选，第 1 波起） | 实际开工时间（排队的到真正开工才打）、收尾时间，由 `record.py` 打（不是主会话手写）。补记已收尾的任务不改 `finished_at`，只记 `revised_at`；重新派发后再收尾才写新时间 | 派发时 / 收尾时 |
| revised_at | ISO8601 字符串（可选，2027-01-01 起） | 最近一次补记的时间，由 `record.py finish` 打 | 补记时 |
| delivery | `{exited, committed, claimed, accepted, integrated, items_done, items_remaining}`（可选，第 1 波起） | 交付状态分开记：`exited` 进程已退出（布尔）；`committed` 已提交的提交号，`"none"` 表示无改动，`false` 表示没提交上（W 代提交失败或被拦）；`claimed` 声明交付 `DONE`/`PARTIAL`；`accepted` 自身验收是否通过（布尔）；`integrated` 验收的提交是否已是集成分支的祖先（布尔）。部分交付逐项算：`items_done` 已验收且已集成的子项，`items_remaining` 没做完、要回流的子项。只有 `accepted` 且 `integrated` 才算完成、才解锁后继 | 由 `record.py` 写 |
| notes | 字符串 | 备注。没有专门字段的问题原因写在这里，便于复盘检索（如 `worktree 未忽略`、`删远程分支失败`） | 任意 |

示例：

```json
{"type":"task","run_id":"20260101-a","task_id":"t2","title":"metrics.py","project":"hq-orchestrator","kind":"code","risk":"low","tier_score":4,"tier":"T2","model":"sonnet","effort":"medium","channel":"B","est_min":15,"actual_min":22,"tokens":180000,"cost_usd":0.85,"attempts":1,"tier_changes":[],"handoffs":0,"derived_tasks":0,"checkpoints":0,"user_manual_adjust":false,"scope_violation":false,"drift":false,"drift_note":"","verify_level":"code","verify_evidence":"unittest 12 passed","verify_pass":true,"issues":{"review":1,"integration":0,"user":0,"severity_max":"minor"},"review_outcome":"pass_with_fixes","user_corrections":0,"followups":[{"desc":"补 Windows 路径用例","fixed_in":null}],"notes":""}
{"type":"task","run_id":"20260101-a","task_id":"t5","title":"独立审核 t2","kind":"review","risk":"low","tier":"T2","verify_level":"doc","verify_evidence":"已完整审阅 t2 规定范围的 diff/代码与契约并输出结构化发现清单","verify_pass":true,"found_issues":[{"severity":"minor","origin_task_id":"t2"}],"review_outcome":"pass"}
{"type":"task","run_id":"20260101-a","task_id":"t6","title":"真机蓝牙连接实现","kind":"code","risk":"med","tier":"T3","verify_level":"e2e","verify_evidence":"单测与构建通过；缺真机环境未实机验证","verify_pass":"partial","attempts":1,"review_outcome":"pass"}
```

## run 记录

一个 run 一条 run 行。**开始时**运行 `metrics.py <记录目录> --start-run <run_id>`：脚本在 `<记录目录>/<run_id>.jsonl` 写下这一行的开头（`run_id`、`started_at`、`plugin_version_at_start` = 当时已安装的版本）；这个 run 已经有记录时它拒绝写入。**收尾时**主会话把其余字段（`project`、`goal`、`plugin_version` 等）补进这一行，或追加一条带上开头那几个字段的完整 run 行。没有在开始时运行 `--start-run` 的批次，起始版本事后无从确定：收尾时版本字段见下表和“记录检查”。

| 字段 | 类型 / 取值 | 含义 |
|---|---|---|
| type | `"run"` | 记录类型 |
| run_id | 字符串 | run id，与文件名一致 |
| project | 字符串 | 项目名 |
| host | `claude-code`/`codex`/`dsh`/`opencode`/`cursor`/`antigravity`/`other`（可选） | 主会话所在宿主 |
| goal | 字符串 | 用户目标 |
| started_at / ended_at | ISO8601 字符串 | 开始 / 结束时间 |
| wall_min | 数字 | 总耗时（墙钟分钟） |
| critical_path_min | 数字 | 关键路径耗时（分钟）：按本批同步任务（不含异步 `channel: "F"`）依赖图最长链的**实际活跃耗时（`actual_min`）**之和计算（**禁止**填 `est_min` 之和或直接抄 `wall_min`）。`record.py close` 未传 `critical_path_min` 时按登记表 `deps` 与各任务 `actual_min` 自动回填缺省值 |
| tasks | 整数 | 本批应结案的任务数：登记过的，减去取消的和交给下一批、又没有记录的。由 `record.py close` 填 |
| cancelled_tasks / handed_off_tasks | 字符串数组（可选，2026-12-31 起） | 没开工就取消的（`mark --cancelled`）、还在做就交给下一批的（`mark --handed-off`）任务编号，由 `record.py close` 填。都不用 `finish`。交出去的任务在本批审核里发现的问题，归到下一批里同一任务号的记录 |
| max_concurrency | 整数 | 实际达到的最大同步并发：同一时刻在 HQ 侧重叠运行的全部同步 task 数（包含并行的 `REV-*` 审核任务，不含异步外部 `channel: "F"` 会话）。`close` 按每个任务从 `dispatched_at` 起的 `actual_min`（不晚于交付）算峰值，手填的比它小或没填就改用峰值并提示 |
| throttle_events | 整数 | 因资源不足降并发/排队的次数 |
| autonomy_stops | 整数 | 因需要用户决定而停下的次数 |
| decisions | 整数 | 主会话自行做出的重要决定数 |
| integration_pass | 布尔 | 最终合并验证是否通过 |
| plugin_version_at_start | 字符串（v0.3.3 起） | 运行开始时生效的 hq 插件版本（本次运行按哪个版本的规则执行）。开始时由 `--start-run` 写入；只有这个时刻“已安装版本”才确定是起始版本，事后脚本不补猜 |
| plugin_version | 字符串 | 运行**产出**的 hq 插件版本：本次运行改了插件自身并升了版本时写新版本，否则与 `plugin_version_at_start` 相同。收尾时填。旧记录只有这一个字段，含义是运行时生效的版本。两个版本字段互不回填；都缺失或解析不出（如 `unknown`）的 run 是“版本未知”，报告单列、不进按版本的比较。`--check-run` 只报告、不写（v0.24.6 曾按已安装版本自动写入，会把旧运行改记成当前版本，已取消）；确知版本时用 `--check-run <run_id> --fill-version <版本>` 显式补 |
| standing_seq | 整数（可选） | 常驻模式下本会话的第几批；非常驻不写 |
| from_recommendation | 布尔（可选） | 常驻模式：本批是否来自上一批的推荐（用户回复“按推荐”或自动继续） |
| recommended_next | 整数（可选） | 常驻模式：本批结束时推荐了几条下一批任务；完工声明时为 0 |
| concurrency_limit / target_shard_min | 整数 / 数字（可选，v0.11.0 起） | 本次的并发上限、分片目标时长；用于并发利用率和片数建议 |
| reserved_slots / max_overhead_ratio | 整数 / 数字（可选） | 片数建议用：为再拆、公共文件修复等预留的并发槽数（没有时 0），子会话固定开销占一片时长的上限（没有时 0.3；可以是 0）。与 `scale.py shards` 的同名参数一致 |
| assist_disabled | `[{profile,reason}]`（可选，v0.5.1 起） | 本次被停用（熔断）的辅助执行者及原因（`unavailable:<原因>` / `consecutive_failures` / `max_failures` / `same_as_host`）；没有就省略 |
| capability_gaps | `[{kind, task_id, remedy, resolved_by, degraded, user_accepted}]`（可选，v0.12.0 起；格式版本仍是 v1） | 能力缺口：会话缺联网、缺密钥、要用户电脑、要购买等，每个缺口一项；**无缺口的 run 应显式写 `"capability_gaps": []`**（表示“本次检查过、没有缺口”，不要省略；`record.py close` 在省略时会提醒）。主会话发现缺口、告知用户并给出补救方案时登记，解决或降级交付后回填 `resolved_by`/`degraded`/`user_accepted`（**勿用旧键名 `status`**，`metrics.py --lint` 与 `--check-run` 会报错提示改用 `resolved_by`）。<br>`kind`：`network`（含“能搜不能打开原文”）/`credential`（缺密钥）/`local`（需要用户电脑上的东西：本地文件、已登录浏览器、真机、GUI）/`purchase`（需要账号或付费）/`tool`（工具、命令或依赖缺失）/`permission`（操作被权限检查拒绝）/`host`（宿主/容器环境能力或配额受限：无子代理、无联网工具、磁盘/内存配额不足）；其他值归 `other`。<br>`task_id`：受影响的任务 id，可为 null（影响整批）。<br>`remedy`：实际采用（或推荐、尚未执行）的补救：`env_change`（改环境设置）/`credential`（提供密钥）/`attach_local`（连接用户电脑）/`handoff_local`（交接给本地会话）/`purchase`/`install`/`permission_change`/`degrade`（降级）/`none`；其他值归 `other`。<br>`resolved_by`：`self`（当前会话自助发起的审批被批准）/`user`（用户自己操作：改设置、购买、提供密钥）/`local_session`（交接给本地会话完成）/`degraded`（降级交付）/`unresolved`（没解决）；其他值归 `other`，缺失按 `unresolved`。<br>`degraded`：布尔，有没有按降级方式交付产物（如只靠搜索摘要、`--offline`、跳过某项检查）。<br>`user_accepted`：布尔，降级是否经用户明确同意。`degraded` 为 true 且 `user_accepted` 不为 true，就是“未经同意的降级交付”（违反能力缺口协议）。不要把原始报错、密钥、路径等自由文本写进这个字段，它会进汇总和导出 |
| stage / stage_mode / review_rounds / review_findings / open_assumptions（可选，v0.6.0 起） | 见 `stages/common.md` 第 8 节 | 阶段技能（如 `/hq-plan`）的运行：阶段名、模式、评审轮数、各级意见数、交给用户的待确认条数。`metrics.py` 报告 6g 节按蓝图编号（`<蓝图 run_id>-<阶段>` 归到 `stage: blueprint` 的 run）汇总这些字段和各自的缺失率，JSON 在 `stages`；阶段 run 不足 3 条时只列观察，缺失超过一半的字段出“数据不足”信号 |

示例：

```json
{"type":"run","run_id":"20260101-a","project":"hq-orchestrator","goal":"增加指标汇总","started_at":"2026-01-01T10:00:00Z","ended_at":"2026-01-01T11:00:00Z","wall_min":60,"critical_path_min":40,"tasks":5,"max_concurrency":3,"throttle_events":1,"autonomy_stops":1,"decisions":2,"integration_pass":true,"host":"claude-code","plugin_version_at_start":"0.3.0","plugin_version":"0.3.0"}
{"type":"run","run_id":"20260102-b","project":"hq-orchestrator","goal":"调研并写报告","tasks":2,"integration_pass":true,"capability_gaps":[{"kind":"network","task_id":"t1","remedy":"env_change","resolved_by":"user","degraded":false,"user_accepted":null},{"kind":"credential","task_id":"t2","remedy":"degrade","resolved_by":"degraded","degraded":true,"user_accepted":true}]}
```

## merge 记录（v0.11.0 起）

每次巡检合入一组已交付分片后写一条：

| 字段 | 类型 | 含义 |
|---|---|---|
| type / run_id | `"merge"` / 字符串 | |
| group_seq | 整数 | 本批第几组 |
| shards | 字符串数组 | 这一组合入的 task_id（推迟的不算） |
| verify_runs | 整数 | 这一组跑了几次校验（正常为 1；失败定位后复测会增加） |
| full_test / full_test_min | 布尔 / 数字 | 这次是否跑了全量测试、耗时 |
| reasons | 字符串数组 | 跑或没跑全量的原因（主会话按 `scale-out.md` 第 5 节的全量节点判断，自由文本，不导出） |
| pass / culprits / conflicts | 布尔 / 数组 / 数组 | 校验结果、定位到的分片、冲突文件 |
| wait_min | 数字 | 为攒批等待的分钟 |

## 用量口径

- **`cost_usd` 是主要成本指标**：它已经按各类 token 的不同单价折算，跨模型、跨通道可比。比较开销、写验收指标时优先用它。
- **`tokens` = input + output + cache_write（创建缓存）**，**不含 cache_read（读取缓存）**。缓存读取单价很低、数量却很大，算进去会让 tokens 虚高，看不出真实工作量。
  - 以下 A、B 是 Claude Code 宿主的取法（详见 `hosts/claude-code.md`）。
  - B 通道：从 `get_session` 的 `usage` 里按上式相加；拿不到分项就写 null。
  - W 通道：`cli-worker.sh usage --id <id>` 输出的 JSON，按同一口径取值。
  - 其他宿主：按宿主文档的 worker_usage 一行取值。
  - A 通道：返回结果里的 `subagent_tokens` 只是总数、分不出缓存读取时，`tokens` 写 null，原始总数写进 `tokens_incl_cache_read`（重试几次就把几次相加），避免两种口径混在一起。旧记录写在 `notes` 里的 `subagent_tokens=73000`（几次尝试写成 `subagent_tokens=208636+225464`）读取方照样认，作为没有 `tokens_incl_cache_read` 时的后备。
- **`tokens_incl_cache_read` 单独统计**（2026-12-15 起）：报告里有它自己的覆盖率（1b）、分组均值（`avg_tokens_incl_cache_read`、有值数 `tokens_incl_cache_read_n`，3a–3d 的 JSON 和“5. 开销”的两列）和合计（JSON 顶层 `usage_incl_cache_read`：`n` 有值任务数、`tasks` 任务总数、`sum` 合计、`from_notes` 取自 notes 的条数；md 第 5 节表下一行）。它含大量低价的缓存读取，**不与 `tokens` 相加、不能和 `tokens` 比较**；比较开销用 `cost_usd`。依据：仓库真实记录 14 个任务的 `tokens` 全是 null，约 285 万 token 只在 notes 里，成本覆盖率是 0%。不进脱敏导出（导出白名单没有改）。
- 主会话自己的消耗不计入任何 task 记录。

## 冷启动对比口径（复盘用，第 2 波 C3）

用来回答“任务说明内联入口、命令和基线以后，子会话熟悉项目的开销有没有降”。只是口径，不是新统计命令；样本够了再决定要不要扩展。
- **比什么**：同宿主、同类任务（`kind`、档位、模型和思考深度都相同），改动前后各取样，每边至少 3 条（同“样本 n”的默认值）。
- **总 token**：task 记录的 `tokens`（不含缓存读取，用 worker_usage 或 `cli-worker.sh usage` 读）；只有含缓存读取的总数时用 `tokens_incl_cache_read`。两种口径分开比，不混用；null 的不进样本，不估算。
- **总用时**：`actual_min`（脚本按派发和交付时间打，不手填）。返工看 `attempts` 和 `review_rounds`。
- **首个有效动作耗时**：从派发到子会话第一次改归属内的文件、或第一次跑任务的验证命令，经过的分钟数（只读、找文件不算）。**现在没有采集**：`record.py` 不记，W 的 `out.jsonl` 也没有逐条时间戳。要比时从宿主自己带时间戳的会话记录里人工读，数值和出处写进 `notes`；读不到就留空，不估算、不用总用时代替。
- **结论怎么写**：给出两边的样本数、中位数和取样的 run；样本不够就写“数据不足”，不下结论。

## 汇总口径（metrics.py）

`metrics.py` 只读取和汇总；记录由主会话直接追加。`--check-run`（见下方“记录检查”）校验一个 run 的记录，同样**只读**，每批写完运行一次 `metrics.py .hq/runs --check-run <run_id>`。会写文件的只有两个显式入口：`--start-run`（一批开始时写起始版本）和 `--check-run … --fill-version <版本>`（显式补版本，原子写）。

缺失/null 的布尔按“否”、计数按 0 处理，分母为全部任务（一次通过率、首轮无返工率、返工率除外，见下）；均值、中位数、比值只统计有有效数值的记录；分母为 0 时显示 `-`。

报告各节与字段的对应：
- **一次通过率的分母**（v0.11.2 起；2026-12-15 起再去掉“尝试次数未知”）：只算有有效 `review_outcome`、且 `attempts` 是 ≥ 1 的整数的任务（JSON `first_pass_n`）；一次通过 = `attempts`=1 且 `review_outcome` 为 pass/pass_with_fixes，`first_pass_rate` = `first_pass_k` ÷ `first_pass_n`。有审核结论但 `attempts` 缺失或不是整数（布尔 `true`、文字 `"1"`）的任务单列为“尝试次数未知”（`attempts_unknown_n`，`reviewed_n` = `first_pass_n` + `attempts_unknown_n`），各表备注写“尝试次数未知 N 条”，全组都是时一次通过率写“尝试次数未知”。依据：本文件自己的 task 示例里审核任务没写 `attempts`，旧口径把它算成未通过（A-06）。下文“按 `reviewed_n`”的地方（95% 区间、信号、样本量）现在都按 `first_pass_n`。
- **首轮无返工率**（2026-12-15 起，JSON `first_round_clean_rate`、`first_round_clean_k`，分母同为 `first_pass_n`）：一次通过、且没有返工（`review_outcome` 不是 rework/failed，冷审不到 2 轮；没写 `review_rounds` 的按审核结论）的比例。一次通过率保留旧口径不变（主人裁决 4），所以冷审 4 轮才通过的任务仍算一次通过，但不算首轮无返工。3a–3d 表在“已验证未审核”后、3f 和 3h 在一次通过率后加这一列；`--check-changelog` 可以读 `first_round_clean_rate`。没有 `review_outcome` 的任务不再算作未通过，单列为“未审核”（`unreviewed_n`）；其中 `verify_pass` 为 `true`、`attempts` 是 ≤ 1 的数字的另列“已验证未审核”（`verified_unreviewed_n`；`attempts` 缺失不算）。适用于 3a–3d、3e、3f、3h、3i 所有一次通过率，各表“备注”写“未审核 N 条”，3a–3d 另有“未审核”“已验证未审核”两列；全组都未审核时一次通过率写“未审核”（JSON 为 null）。95% 区间、“一次通过率 < 60%”信号（要求 `reviewed_n` ≥ 3，信号 `n` = `reviewed_n`）、规则 9/11 标记信号（`reviewed_n` ≥ 5 / ≥ 3；这几个信号 2026-12-24 起只算非审核任务，见下条）和 `--check-changelog` 里 `first_pass_rate` 的样本量都按 `reviewed_n`。依据：opc-forge 复盘（2026-11-26）审核覆盖率约 22%，未审核任务被算成未通过，所有档位都报“一次通过率 < 60%”。
- **非审核任务一次通过率**（2026-12-24 起，JSON `nonreview_first_pass_rate`、`nonreview_first_pass_k`、`nonreview_first_pass_n`、`nonreview_first_pass_ci`、`nonreview_n`；3a–3d 在“首轮无返工率”后加这一列，写成“34.8%（8/23）”，全组都是审核任务时写 `-`）：口径同一次通过率，只算 `kind` 不是 `review` 的任务（没写 `kind` 的算非审核），分母是该组非审核、已审且 `attempts` 可用的任务数。**选档和降档信号按这一列判断**：“一次通过率 < 60%”、规则 9/11 标记信号的数值、样本量、区间和覆盖率都只用非审核任务，“可能降档”的样本也不含审核任务；原来的一次通过率列和 `first_pass_*` 不变（主人裁决 4）。依据：2026-12-24 复盘，审核任务 35/35 一次通过、非审核 15/50，T4 混合 73%、非审核 35%。
- 总览的“有 task 行但没有 run 行的 run”（v0.11.2 起，JSON `overview.runs_without_run_record`）：有 task 记录、却没有 `type:"run"` 记录的 run 单独列出，提示这些批次收尾时漏写了 run 行。
- 质量门槛：漂移率（`drift` 或 `scope_violation`）、验证到位率（有 `verify_evidence` 且 `verify_pass` 为 `true`；`"partial"` 不算到位，单列“partial 数”，JSON `verify_partial`）、各环节问题/任务（`issues`；integration 另加审核任务 `found_issues` 归到来源任务的问题）、major 数（`severity_max` 为 major，或被归因了 major 问题）、返工率（`review_outcome` 为 rework/failed，或 v0.24.6 起 `review_rounds` ≥ 2；按 3f、3g、3h 分组的返工率口径相同）、合并通过率（run 的 `integration_pass`）。
  - **返工率的分母**（2026-12-15 起）：只算已审任务——有有效 `review_outcome`，或记了 ≥ 1 轮冷审（`review_rounds`）的任务（JSON `rework_n`）；没审的任务看不出有没有返工，不再当“没返工”算进分母。同时报审核覆盖率 `review_coverage` = `rework_n` ÷ n（md 质量表下一行）。依据：旧口径下审核覆盖率从 20% 升到 100% 会读成返工率上升（A-03）。`quality`、`by_version`、`by_flag`、`by_verify_level` 都带 `rework_n`、`review_coverage`；验收判定读 `rework_rate` 时样本 n 取 `rework_n`。
  - **≥3 轮任务数**（v0.24.6 起，数据里有 `review_rounds` 或 `severity_by_round` 时才出这一列，旧数据的报告不变）：冷审 3 轮及以上的任务数（JSON `multi_round_n`）。表下注明非审核类已审任务的 `review_rounds` 覆盖率（JSON `review_rounds_coverage` = 有 `review_rounds` 的非 `kind=="review"` 已审任务 ÷ `review_rounds_base_n`，`review_rounds_n` 是分子）。依据：x-argus 复盘（2026-12-14）返工率 2.1%（2/96），原始行却有 21/96 个任务经过多轮审查，15 轮的任务在 runs 里零记录；x-miniapp 复盘（2026-12-21）中 13 条 `kind=="review"` 审核任务自身并无冷审轮数却拉低覆盖率分母。
  - **关键字段不足**（v0.11.2 起）：本范围（总体或单个 run）`verify_evidence`、`issues`、`review_outcome` 覆盖率 < 50% 时，md 表里由它算出的列（分别是验证到位率；review/integration/user 问题数；返工率）写“数据不足”而不是 0%，备注写“数据不足：<字段> x%”；integration 列里含审核归因的问题时照常显示。备注另写“未审核 N 条”。JSON 的 `quality` 仍给数值，另有 `key_coverage`、`unreviewed_n`、`verified_unreviewed_n`。
  - **审核归因**（v0.3.3；按 `stage` 分流）：按 `task_id` 把审核任务的 `found_issues` 归到 `origin_task_id` 那个任务头上，不计入审核任务自己；写 `<run_id>/<task_id>` 的归到同项目那个 run 的任务，本 run 交给下一批的任务归到之后第一个记录了它的 run。来源 run 有记录、只是不在这次统计范围里（如 `--last`）的，不算归不到。按 `stage` 分流：仅 `stage == "integration"`（或兼容旧数据未写 `stage` 且来源任务 `issues.review == 0`）才叠加到来源任务的 `integration` 问题数、`attributed_issues` 与漏网 major；合入前独立冷审（`stage == "review"`，或旧数据未写 `stage` 且来源任务 `issues.review > 0`）不叠加到 `integration` 与漏网 major（其中 major 仍计入来源任务的 `major_issues`）。“审核归因数”（JSON `attributed_issues`）是归入本范围任务 `integration` 的个数，“未归因数”（`unattributed_found_issues`）是 `origin_task_id` 缺失、不在本 run 或等于审核任务自己 `task_id` 的个数（不会归到审核任务自己）。其中 major 的个数单列（2026-12-15 起，JSON `unattributed_major`，md 未归因数写成“2（major 1）”）：它们没有计进任何任务的 major 数和漏网 major，所以每个有这种 major 的 run 出一条信号“N 个 major 问题归不到来源任务（审核任务→来源编号）……”，这是记录事实，`confidence` 固定 `strong`。依据：真实记录 20261127-1520-trim 的审核任务找到来源 p3 的 major，p3 没有 task 行，这个 major 在统计里消失（A-10）。若合入后集成审核任务的 `found_issues`（`stage: "integration"`）和来源任务自己的 `issues.integration` 都记了同一问题会重复计数，按约定只记在审核任务里。归因同样用于 3f 的漏网问题/任务和 3g 的漏到合并/漏网 major（按来源任务的档位、版本、验证级别统计）。
  - “partial 数”列和归因两列只在数据里有 `"partial"` / `found_issues` 时才出现，旧数据的报告不变。
- 按档位、按模型/深度：一次通过率（已审核任务中 `attempts`=1 且审核通过的比例）、首轮无返工率、升档率、交接率、平均 cost_usd 和 tokens、actual/est 中位数。
  - **升档率只算向上**（2026-12-15 起）：`tier_changes` 里有一项 `to` 比 `from` 高的任务才算升档（JSON `escalation_rate`）；降档另算 `downgrade_rate`（分组 JSON、3h），6b 另列“降档任务数”和“方向不明”（JSON `adjust.downgraded`、`adjust.tier_change_unknown`）。3i 的升档率和“升档率偏高”信号同样只算向上。依据：旧口径把 T3→T2 也算升档，降档越多“升档率偏高”越容易触发（A-08）。
  - **有值数与假设模型标注**（v0.3.3；2026-12-21 起加假设模型数）：3a/3b/3c/3d 分组表在 n 旁有“有值数 cost/tokens/ratio”列（JSON `cost_n`、`tokens_n`、`ratio_n`），是各均值、中位数实际用到的任务数；“5. 开销”表有“有值数 tokens/cost”（`tokens_n`、`cost_n`）。n 大而有值数小时均值不可靠，复盘引用均值时同时引用有值数。组内含 `flags: ["model:assumed"]` 的任务时，JSON 带 `assumed_model_n`、表备注注明“含假设模型 N 条”，提醒复盘区分实报模型与兜底回填。3d（`by_assist`）将未填 `assist` 的 `channel == "F"` 任务单列为 `fed/<tier>`，不再混入主宿主 `main/<tier>`。
  - **归一化用时比**（v0.3.3）：分组 JSON 另有 `low_n`、`low_reviewed_n`、`low_first_pass_k`、`low_first_pass_rate`（只算 `risk`=low 的任务，通过率分母是 `low_reviewed_n`）和 `low_norm_ratio_median`、`low_norm_ratio_n`：每个任务的 actual/est 先除以所在 run 全部任务（所有档位，排除数据矛盾 run）actual/est 的中位数，再取该组 risk=low 任务的中位数。
  - **信号“可能降档”**（v0.3.3 起；2026-12-15 起改为看交集）：只看 `risk`=low 的非审核任务（2026-12-24 起），而且只用**同时**有归一化用时比、可用的 `attempts`、`review_outcome` 和 `verify_pass`（布尔或 `"partial"`）的任务（JSON `low_eligible_n`）；缺任一项的不进样本，也不挡信号。交集 ≥ 5 个、其中全部一次通过、全部首轮无返工、`verify_pass` 全部为 `true`（`low_eligible_ok_k` = `low_eligible_n`），且交集的归一化中位数（`low_eligible_norm_ratio_median`）< 0.7（留 1e-9 容差，恰好 0.7 的浮点误差不触发）才触发。信号的 `n` 是交集大小，置信度按 n/n 对 80%（`FULL_PASS_FLOOR`）计算；交集里 `review_rounds` 覆盖率 < 50% 时标“数据不足：review_rounds”（非关键字段，信号保留）。依据：用时只在一批任务上、审核和验证只在另一批上时，旧规则在交集为 0 的数据上给出 strong 降档（Codex 复现），冷审 4 轮才通过的任务也被当成“降档空间”（AG-08）。分组 JSON 另有 `low_eligible_first_pass_k`、`low_eligible_clean_k`、`low_eligible_verified_k`、`low_eligible_rounds_cov`；旧字段 `low_n`、`low_reviewed_n`、`low_first_pass_*`、`low_norm_ratio_*` 照旧给出（`low_first_pass_rate` 的分母是 `low_first_pass_n`）。归一化消除“整次运行都估时偏保守”的影响，只看低风险任务是为了不对中高风险任务给出降档提示。旧规则（全组一次通过率 100% 且原始 actual/est 中位数 < 0.7）已废弃。
  - **信号“估时偏保守”**（2026-12-15 起）：分组或总体的 actual/est 中位数 < 0.5（`ratio_n` ≥ 3，留 1e-9 容差）→“预估普遍偏长”，与“估时偏乐观”（> 1.5）对称，依赖同样是 `est_min+actual_min`。依据：以前只有偏乐观一个方向（A-21）。
- 效率（每个 run）：wall/关键路径、并行加速比（各同步任务 actual_min 之和 / wall_min，即平均同时在跑几个任务）、加速比上限（同步任务 actual_min 之和 / critical_path_min，任务图允许的最好情况）、max_concurrency、throttle_events。**排除异步 F 通道任务**：`channel == "F"` 的外部会话在独立容器异步执行、不与本次同步 run 的 `wall_min` / `max_concurrency` 共享墙钟，计算 `speedup`、`speedup_ceiling` 与 `speedup>max_concurrency`/`task>wall` 数据矛盾校验时排除 `channel == "F"` 的任务；但这些 F 通道任务照常保留在 3a/3b/3c 分组和总体的 `actual/est` 用时比统计中（`actual_cov` 覆盖率亦统计全部任务）。
  - **数据矛盾**：加速比 > max_concurrency × 1.1，或某个同步任务（非 `channel == "F"`）的 actual_min > wall_min，说明 actual_min 口径不对（常见原因是把等审核、合并的时间也算了进去）。备注列标“数据矛盾”，该 run 不产生加速比信号，改为提示核对口径；它的任务也不计入按档位、按模型/深度、按宿主/通道和总体的 actual/est 用时比（备注列写“用时比排除矛盾 run 的 N 条”），所以“估时偏乐观”“可能存在降档空间”这两类用时信号不受它影响。一次通过率、升档率、成本等与时间无关的统计照常包含这些任务。
  - **关键路径口径异常**：当 `speedup > speedup_ceiling × 1.1` 时，`efficiency[*].critical_path_anomaly` 为 `true`（汇总于 `overview.critical_path_anomalies`），效率表备注与第 7 节信号报“关键路径口径异常”，提示核对 `critical_path_min` 口径（不将任务排除出 `actual/est` 用时比）。
  - “加速比偏低”信号只在加速比 < 1.3、且加速比上限 ≥ 1.3（任务图本来允许并行）时给出；没记 critical_path_min 的 run 不判断。
- 总览的“缺记录任务数 / 多记录任务数 / 未核对任务数”（JSON `overview.missing_task_records`、`extra_task_records`、`unknown_task_records`）：每个 run 实际记录的 task 行与 run 行 `tasks` 双向比较——少记的条数算“缺”，多记的条数算“多”（声明 10 条实有 16 条是多 6 条，不是缺 0 条）；没有 run 行、或 run 行没写 `tasks` 的 run，它的 task 行算“未核对”（看不出缺没缺，不当作齐全）。`overview.checked_task_records` 是这次比较覆盖的 task 行数（每个能比较的 run 取“已记录”和“声明”中较大的那个），验收判定读 `missing_task_records`/`extra_task_records` 时样本 n 取它。每个 run 的明细在 `efficiency[*]`：`declared_tasks`、`missing_records`、`extra_records`、`unknown_records`、`record_basis`（`count` = 按 run 行的 `tasks`；null = 没有可比对象）。run 行的 `tasks` 是自报数，只能按条数比；按任务编号比用 `--check-run … --task-ids`（见“记录检查”）。
  - **记录异常的 run**（缺记录、多记录，或有被隔离的残缺行/冲突行；`efficiency[*].record_issues` 非空，`overview.runs_with_record_issues` 列出）：总览逐个写明“已记录 / 应有 / 缺、多、隔离各几条”；效率表的任务数写成“4（应有 6）”，加速比和加速比上限后面标“（记录异常）”，备注写“比率不用于校准”；耗时覆盖率（`actual_cov`）的分母取“已记录”和“应有”中较大的那个，缺 2/6 条时不再是 100%。这个 run 不产生加速比偏低、分片（并发利用率、掉队比、全量测试、单元耗时）信号，改出一条“记录异常……不用于校准，先改正记录”（`confidence` 固定 `strong`：这是事实，不是估计）。JSON 里的 `speedup` 等数值照常给出，由 `record_issues` 标明不可靠。**改正方法是把缺的行补上（或更正写错的 `tasks`），不是把 `tasks` 改成实有行数。**
  - **隔离的记录**（JSON `overview.quarantined_records` 和顶层 `quarantine`，每项 `run_id`、`type`、`task_id`、`kind`（`partial` 残缺行 / `conflict` 冲突）、`file`、`line`、`kept_file`、`kept_line`、`fields`）：规则见“通用规则”。
  - **版本未知的 run**（JSON `overview.runs_without_version`）：run 行里没有能解析的 `plugin_version_at_start`/`plugin_version`（含没有 run 行的），总览单列。它们在 3f 归入 `unknown` 或原字符串一行，不进 `--since-version`/`--before-version` 和验收判定的版本切分。
- 计划预估 vs 实际（有 `plan_tier` 的任务才出这一节）：`tier` 与 `plan_tier` 一致、偏低（实际档位更高）、偏高的比例，以及一次通过率；n ≥ 5 且偏低或偏高超过 30% 时给出信号，提示调整 `/hq-plan` 的打分说明。
- 分片、分层校验与合入（4b，有分片任务或 merge 记录的 run 才出）：并行效率 = 各片 actual_min 之和 ÷（片数 × 最长片）；掉队比 = 最长片 ÷ 中位片；并发利用率 = `max_concurrency` ÷ `concurrency_limit`；单元耗时估算误差 = |（actual_min − overhead_min）÷ 单元数 ÷ unit_min_est − 1| 的中位数；全量测试次数 = merge 的 `full_test` + 子会话 `test_scope: full`，每次全量覆盖片数 = 两次全量之间合入的片数均值；合入组数、每组片数、校验次数；建议片数（JSON `suggest_shards`）。
  - **建议片数**与 `scale.py shards`（`shard_plan`）用同一公式（`tests/test_metrics_scaleout.py` 对随机输入核对两者一致）：units = 各片 `units_actual`（没有用 `units_planned`）之和，unit_min = 实测单元耗时中位数，overhead_min = 各片 `overhead_min` 中位数（没有记录时 8；实测为 0 就用 0），target_min = run 的 `target_shard_min`（没有时 40），limit = `concurrency_limit`，reserve = `reserved_slots`（没有时 0），max_overhead_ratio 同名字段（没有时 0.3）：
    ```
    work = units * unit_min
    by_target = max(1, ceil(round(work / target_min, 9)))
    usable = max(1, limit - reserve)
    n = max(1, min(usable, by_target, units))
    while n > 1 and overhead_min / (work / n + overhead_min) > max_overhead_ratio + 1e-9: n -= 1
    ```
    实测单元耗时中位数 ≤ 0、没有 `concurrency_limit` 或没有单元数时为 null。
- 信号（片数 ≥ 2 的 run）：并发利用率 < 50%（附“下次切成 N 片”）、掉队比 > 2、全量测试 > 0.5 次每片（附“每 N 片合入后跑一次”）、单元耗时误差 > 50%。比较都留 1e-9 容差：恰好等于阈值（如误差中位数算出 0.5000000000000002）不触发。
- 按插件版本（3f）：按**运行时生效的版本**分组——`plugin_version_at_start` 能解析出 X.Y.Z 时用它，没有或解析不出（如 `dev`）时用 `plugin_version`。版本号按 X.Y.Z 规范化后分组（`v0.11.0`、`V0.11.0`、`0.11.0` 是同一行；都解析不出时按原字符串，没有为 `unknown`）；所有 run 都没有版本（只有 `unknown` 一行）时不出这一节。`--since-version`/`--before-version` 和 `--check-changelog` 的 since/before 切分都用同一口径。每个版本的 run 数、task 数、一次通过率、返工率、首轮 C/H 率、漂移率、验证到位率、漏网问题/任务（integration + user）、actual/est 中位数、平均 cost_usd。首轮 C/H 率（`first_round_major_rate`，样本 `first_round_n`）是第一轮冷审就检出 Critical/High 的任务占比，只算记了 `severity_by_round` 的非审核任务：它反映交付时的质量，之后多审几轮也改不了它。每行另有 `ratio_n`、`cost_n`（actual/est 中位数、平均 cost_usd 实际用到的任务数）；actual/est 排除数据矛盾 run 的任务，与 3a 相同。`--since-version V` 只看 ≥V 的 run，`--before-version V` 只看 <V 的；给了任一项时，没有版本号的 run 被排除。V 解析不出 X.Y.Z（如 `0.11`）时报错退出，不会静默忽略。
- 按验证级别（3g）：每级的验证到位率、漏到合并/漏到用户的问题数每任务、漏网 major 数、返工率。所有任务都没有 `verify_level`（只有 `unknown` 一行）时不出这一节。n ≥ 5 且漏网 > 0.3 个/任务，或出现漏网 major 时给出信号。
  - **漏网 major 按发现环节算**（2026-12-15 起；按 `found_issues[].stage` 分流）：major 是在合并或用户环节发现的才算漏网（JSON `escaped_major`）。判断顺序：优先尊重 `issues.severity_by_stage`（`integration` 或 `user` 为 major 即漏网；未在 `severity_by_stage` 写明 `integration` 时若被审核任务归因了合入后 major 亦算漏网；之后环节的严重度都写了且都不是 major 即没漏）；未写 `severity_by_stage` 时，被审核任务以 `stage == "integration"`（或旧数据未写 `stage` 且来源任务 `issues.review == 0`）归因了 major 的算合并环节、漏网（`stage == "review"` 的合入前冷审不算漏网）；都没有时只看 `severity_max`——审核没发现问题、之后才发现的，major 只能是之后的，算漏网；之后没发现问题的，不算；审核和之后**都**发现了问题的，以及 `severity_max` 是 major 而三个环节计数都是 0（没记计数）的，分不出来，计入“漏网 major 未知”（`escaped_major_unknown`，md 3g 出现时多一列），不算漏网、出一条提示补记 `severity_by_stage` 的信号。依据：审核拦住 major、用户又报了一个 minor 的同一任务，旧口径算成漏到用户的 major（CX-D8）；合入前独立冷审 `found_issues` 拦下的 major 旧口径无条件短路判为漏网（2026-12-21 复盘）。总体 `quality` 也有 `escaped_major`、`escaped_major_unknown`。
- **同一模型的不同写法合成一行**（3b、3j、3k）：误拼进模型名的 `/<深度>` 只在 `effort` 缺失（或两者相同）时拆出，两处深度不一致的不改、也不进 3k；同一模型既有带通道前缀（`codex:`、`antigravity:` 等）又有不带的，去掉前缀、不分大小写合并，只有一种写法的保留原样；`opus` 和 `claude-opus-5-6` 这种带不带版本号的分开列，但不互相建议换。所以 3k 不会建议从一个模型换成它自己的另一种写法。
- **Medium 的统一口径**：`found_issues[].severity` 记 `minor`，不计入 `independent_review.major`，`issues.severity_max` 也是 `minor`；要拦的 Medium 用 `review_outcome: "rework"` 和 `severity_by_round` 的 `M` 体现。
- 按任务类型 × 模型/思考深度（3j，JSON `by_kind_model`，2026-12-22 起；键为 `<kind> · <model>/<effort>`，字段同 `by_model`）：同一个模型做代码和非代码任务水平不同，判断选档映射用这张表；n < 5 标“样本不足”。全部任务都没写 `kind` 时不出这张表。
- 按难度 × 首次派发的模型/思考深度（3k，JSON `by_tier_config`，v0.33.0 起）：推荐各难度的默认搭配用这张表。
  - 同一 run 里按轮拆出的修复行（`<任务号>-R<N>fix`、`<任务号>-R2` 及以后）并入基础任务，算 1 个样本、不算一次通过，花费合计；基础任务不在本 run 的不算，因为不知道最初用的是哪个搭配。
  - 每个任务算在**第一次**派发的难度和搭配上（`dispatch_attempts` 第一项，其次 `model_changes`、`tier_changes` 第一项的 `from`，都没有才用当前值），接手的不替失败的背账。审核任务和模型未知、`inherit` 的不算；代码和非代码分开。
  - 列：首次通过（同“一次通过率”，只算记了 `review_rounds` 的任务；没记的是旧口径，偏高，不能拿来比）、首次用时超过预计 2 倍、自审 ≥ 3 轮、被收回。同一格里多次尝试又没有逐次用时的，不算进超时一列。
  - 结论 `advice`：每个搭配至少 5 个已审核任务才比较。`not_model` 够样本的搭配 95% 区间上限都低于 60%，先查任务说明、拆分和审核口径；`switch` 最好的搭配区间下限高于用得最多的那个的上限，且来自至少 2 次运行，建议换，**要用户确认**；`keep` 用得最多的就是最好的；`wait` 样本不足，或差距可能是波动。
- 按规则标记（3h）：notes 里只识别前后不紧挨英文字母、数字、`_`（前面也不能是 `:`）的标记，`not rate_limited_at_all` 不算。每个 flag 的一次通过率、返工率、升档率、平均 cost_usd，另有“(无标记)”基线行（归入条件：不含调档或异常规则标记 `bias:*`、`downgrade:*`、`rate_limited`、`assist_unavailable:*`、`escalation:noop`、`escalation:high`，排除 `billing:*`、`model:inherit`、`effort_env:*` 等纯环境元标签）。规则 9 上调的任务排除审核任务和带 `model:inherit`（实际未生效分档切换）的任务后，有效分档样本 n ≥ 5 且一次通过率 100%、返工 0 时给出信号；规则 11 授权降档的非审核任务（n ≥ 3）一次通过率 < 60% 时给出信号。
- 常驻模式推荐（6c）：按（项目，`started_at`，`standing_seq`）排序后，同一项目、`standing_seq` 连续的两批算前后批（`started_at` 相同或缺失时按序号，与文件顺序无关）；推荐过（前一批 `recommended_next` > 0）的批数、下一批 `from_recommendation` 为真的批数、采纳率、完工声明数（`recommended_next` 是数字 0；`false` 不算）。推荐过 ≥ 5 次且采纳率 < 30% 时给出信号。
- 待修追踪（6e，v0.3.3；有 `followups` 时才出）：待修项总数、未修数（`fixed_in` 为 null、空串或缺失）、已修数（`fixed_in` 是非空字符串），并列出未修项（`[run_id/task_id] desc`）。JSON `followups`：`total`、`open`、`fixed`、`open_items`。
- **信号“严重度不降”**（v0.24.6 起）：某个任务的 `severity_by_round` 里连续 ≥ 3 轮都有 Medium 及以上（C/H/M 任一 > 0）的问题 → “严重度不降：连续 N 轮冷审都有 Medium 及以上问题，按 `calibration.md` 失败规则停止原会话续修，换新会话做根因设计复审”。有 `chain` 的按返修链跨 run 接起来算，整条链只报最后一个仍在延续的任务。`scope` 是 `task <run_id>/<task_id>`，`n` 是连续轮数。这是熔断规则，不是统计估计：不设样本量门槛，`confidence` 固定为 `"strong"`。JSON `review_divergence` 逐项列出（`run_id`、`task_id`、`rounds`、`streak`、`severity_by_round`）。
- 调档与检查点：升档任务数（只算向上）、其中 `checkpoints`>0 的比例（近似“升档由检查点触发、而不是等失败”）、降档任务数、方向不明的任务数、checkpoints / handoffs / derived_tasks 合计、`user_manual_adjust` 次数。
- **`--last N` 和版本筛选**（2026-12-15 起）：`--last N` 按 run 的时间取最近 N 个：run 行的 `started_at`，没有用 `ended_at`，再没有用 run_id 开头的日期（`20261203-…`、`20261127-1520-…`）。三者都没有的 run 排不出先后，**全部保留**并在总览列出（JSON `overview.runs_untimed`），不再当成最旧的丢掉——收尾前中断、没写 run 行的往往是最新一批（A-07）。`--since-version`/`--before-version` 排除版本未知的 run 时，总览列出被排除的（JSON `overview.runs_excluded_unversioned`）。

### 信号的可信度与数据覆盖（v0.12.0 起）

- **字段覆盖率（1b，紧跟总览）**：先列 8 个**关键字段**（v0.11.2 起）tier、model、effort、kind、verify_level、verify_evidence、issues、review_outcome，再列 est_min、actual_min、tokens、cost_usd、verify_pass、attempts、score、independent_review、review_wait_min、review_rounds（v0.24.6 起；有 `review_rounds` 或可解析的 `severity_by_round` 算有值）、tokens_incl_cache_read（2026-12-15 起；≥ 0 的整数，或 notes 里的 `subagent_tokens=` 算有值），各自“有有效值”的任务占全部任务的比例。有效值指类型和取值合法：数字字段是有限数字，`tier`/`verify_level`/`review_outcome` 在取值表内，`model`/`effort`/`kind`/`verify_evidence` 是去掉空白后非空的字符串，`verify_pass` 是布尔或 `"partial"`，`issues` 至少有一个数字计数，`score` 至少有一维是 0/1/2，`independent_review` 是带布尔 `ran` 的对象，`review_wait_min` 是 ≥ 0 的数字。JSON 报告的 `coverage` 含 `fields`（每个字段的 `n`、`tasks`（分母，验收判定里 `coverage.fields.<字段>.rate` 的样本量按它算）、`rate`、`sparse`）、`key_fields`、`key_sparse`（覆盖率 < 50% 的关键字段）和 `joint`（`est_min+actual_min`、`attempts+review_outcome` 两个组合的覆盖率）。
- **`data: "sparse"`**：信号依赖的字段覆盖率 < 50% 时，信号加 `data: "sparse"`、`data_field`、`data_coverage`，md 末尾标“（数据不足：<字段> 覆盖 x%）”。依赖关系：一次通过率类依赖 `review_outcome` 和 `attempts+review_outcome`；用时比类依赖 `est_min+actual_min`；加速比偏低依赖 `actual_min`；3i 信号依赖 `score`；规则 9/规则 11 的 flag 信号依赖该 flag 分组的 `review_outcome` 和 `attempts+review_outcome`；计划预估偏低/偏高依赖 `tier`（在有 `plan_tier` 的任务里算）；验证级别漏网信号依赖 `issues`；6d 信号依赖 `independent_review`；审核等待信号依赖 `review_wait_min`。按档位/模型的信号用该分组自己的覆盖率，其余用全部任务的。依赖的是**关键字段**（`tier`、`issues`、`review_outcome` 等，不含 `attempts+review_outcome` 这类组合）且覆盖率 < 50% 时（v0.11.2 起），信号**不输出**到 `signals` 和第 7 节，移到 JSON `suppressed_signals`（带 `suppressed: true`），第 7 节末尾写“另有 N 条信号因关键字段覆盖率 < 50% 未输出（字段）”；依赖的是非关键字段时信号仍保留，只标“数据不足”。恰好 50% 不算不足。
- **`confidence`**：所有基于比例的信号（一次通过率 < 60%、risk=low 任务一次通过率 100% 的降档空间、计划预估偏低/偏高 > 30%、规则 9/规则 11 标记的通过率、推荐采纳率 < 30%、3i 升档率偏高、6d 有发现比例 < 10%）加 `confidence`、`ci`（Wilson 95% 区间 `[下限, 上限]`）、`threshold`。区间整体落在越界一侧（“低于”类的上限 < 阈值，“高于”类的下限 > 阈值）为 `"strong"`，跨过阈值为 `"weak"`，md 末尾标“（弱：95% 区间 a–b 跨过阈值）”。“一次通过率 100%”这类信号的阈值取 80%（下限 > 80% 才算 strong），样本少时（约 n<17）几乎总是 weak；3i 的阈值是“该维度其他取值的升档率 + 30 个百分点”。weak 的信号仍然保留在列表里，复盘时只有 `strong` 的当改进建议依据，weak 的只作线索。非比例信号（用时比、加速比、审核等待、掉队比等）没有 `confidence`。
- 按档位、按模型两张表在一次通过率旁边加了“95% 区间”列（JSON 里是各分组的 `first_pass_ci`、`first_pass_k`）。

### 打分维度、独立审核、审核等待（v0.12.0 起；旧数据没有这些字段时不出对应小节）

- **3i 按打分维度**：每个维度（scope/ambiguity/context/risk/verify）的每个取值（0/1/2）的 n、一次通过率、升档率（各带 95% 区间）。信号：某维度某取值 n ≥ 5 且升档率比该维度其他取值（合并计算）高 30 个百分点以上 → “维度 X=v 的任务升档率偏高，打分可能低估了这一维”。该维度没有其他取值的记录时不判断。JSON：`by_score`（`{维度: [{value, n, first_pass_*, escalation_*}]}`，没数据是 `{}`）。
- **6d 独立审核**：只统计 `ran` 为 true 的被审任务（`kind: "review"` 不算），按 `trigger` 分组（不在枚举内的算 `other`）：触发次数、有发现（`findings` > 0）的次数和比例、发现总数、其中 major 数；标题里另注 `ran` 为 false 的记录数。信号：某 trigger n ≥ 5 且有发现比例 < 10% → “这一触发条件几乎发现不了问题，可考虑放宽”。JSON：`independent_review`（`ran`、`not_run`、`by_trigger`，没数据是 `{}`）。
- **审核等待**：每个 run 里有效 `review_wait_min` 的个数、中位数、最大值，写进效率表（4 节）的“审核等待中位数/最大”两列（有任一 run 有数据时才出这两列；JSON 在 `efficiency[*]` 的 `wait_n`/`wait_median`/`wait_max`）。信号：某 run n ≥ 3 且中位数 > 15 分钟 → “交付后平均 X 分钟才审核，巡检间隔偏长”。
- **6f 能力缺口**（run 记录的 `capability_gaps`；没有任何 run 带这个字段时不出这一节，JSON `capability_gaps` 为 `{}`，旧数据报告不变）：只统计 run 记录里是列表的 `capability_gaps`；不是列表的整个忽略，列表里不是对象的项跳过，`degraded`/`user_accepted` 只有布尔 `true` 才算真（字符串 `"true"`、数字 1 按缺省），枚举值不在取值表内（含非字符串）归 `other`，`resolved_by` 缺失归 `unresolved`、`kind`/`remedy` 缺失归 `other`。写了 `[]` 的 run 算“记录了该字段”（计入 `n`），但没有缺口。节标题给出记录了该字段的 run 数、有缺口的 run 数、缺口总数、未解决数；表按 kind 一行：缺口数 | 补救方式分布 | 解决方式分布 | 降级交付 | 其中未经同意；表后逐项列出未经同意的降级交付（`[run_id/task_id] kind`）。JSON `capability_gaps`：`n`（记录了该字段的 run 数）、`total`（缺口数）、`runs_with_gaps`、`by_kind`/`by_remedy`/`by_resolved_by`（封闭枚举各取值的计数，0 也列出）、`degraded`（降级交付数）、`degraded_unapproved`（`degraded` 为真且 `user_accepted` 不为真的个数）、`unresolved`（`resolved_by` 为 `unresolved` 或缺失）、`unapproved_items`（`run_id`/`task_id`/`kind`）、`kinds`（md 表的数据：每个 kind 的 `total`/`by_remedy`/`by_resolved_by`/`degraded`/`degraded_unapproved`）。
  - **信号**：`degraded_unapproved` ≥ 1 时给出一条“出现未经用户同意的降级交付 N 次（run/task 列表）：应按能力缺口协议先告诉用户并给补救选项”，`n` 是未经同意的个数。这是规则违反，不是统计估计：不设样本量门槛，`confidence` 固定为 `"strong"`（没有 `ci`、不会标“弱”），复盘时直接当作高优先级问题。`unresolved` 占比不出信号，只在表里供复盘参考。

## CHANGELOG 验收判定（`metrics.py --check-changelog CHANGELOG.md`）

每条改动除了自由文本的“验收指标”，再写一行机器可判定的“验收判定”：

```markdown
- **验收判定**：`<路径> <比较> <数值> [n>=<最少样本>] [since=<版本>] [before=<版本>]`；`…`
```

- **路径**是 `metrics.py --format json` 报告里的字段，用点连接：`quality.overall.rework_rate`。列表用 `[字段=值]` 选一项（`by_tier[key=T2].first_pass_rate`、`efficiency[run_id=r2].speedup`），或用 `[*]` 配合聚合函数 `median`/`mean`/`max`/`min`/`sum`（`median(scale_out[*].straggler_ratio)`）。
- **比较**：`<=`、`>=`、`<`、`>`、`==`、`!=`，都带 1e-9 容差（`sum(c[*].x) <= 0.3` 在 0.1 + 0.2 = 0.30000000000000004 时判达到；`<`、`>` 恰好等于时判未达到）。
- **样本 n**：按读的字段取对应的有值数——`missing_task_records`/`extra_task_records` → `checked_task_records`（与声明数比较所覆盖的 task 行；没写 `tasks` 的 run 不算进来），`critical_path_anomalies` → `runs`，`ratio_median` → `ratio_n`，`avg_cost_usd`/`cost_per_est_min` → `cost_n`，`avg_tokens` → `tokens_n`，`low_norm_ratio_median` → `low_norm_ratio_n`，`low_eligible_norm_ratio_median` → `low_eligible_n`，`low_first_pass_rate` → `low_first_pass_n`，`nonreview_first_pass_rate` → `nonreview_first_pass_n`，`first_pass_rate`/`first_round_clean_rate` → `first_pass_n`（2026-12-15 前是 `reviewed_n`），`rework_rate` → `rework_n`（已审任务数），`avg_tokens_incl_cache_read` → `tokens_incl_cache_read_n`，`unit_est_*_median` → `unit_est_n`，`wait_median`/`wait_max` → `wait_n`，`acceptance_rate` → `offered`；其他字段取所在对象的 `n`，再依次 `tasks`、`shards`、`offered`；所在对象都没有（如 `adjust.escalated`）时用 `overview.tasks`。聚合时 n 是有值的项数。默认至少 3。
  - **能力缺口**（v0.12.0 起）：`capability_gaps.total`、`.runs_with_gaps`、`.degraded`、`.degraded_unapproved`、`.unresolved` 的样本 n 是 `capability_gaps.n`，即记录了 `capability_gaps` 字段（含 `[]`）的 run 数，不是任务数——没有写这个字段的 run 说明不了“没有缺口”。如 `capability_gaps.degraded_unapproved <= 0` 在 n ≥ 3（可用 `n>=` 调整）时才判定。所有 run 都没有这个字段时 `capability_gaps` 是 `{}`，取不到值，判“样本不足”（不会误判“达到”）。`by_kind.<kind>` 之类的子表路径没有自己的 n，按上面的规则回退到 `overview.tasks`，不建议用来验收。
- **路径写错**（2026-12-15 起）：路径对照一份把报告每一节都填满的模板报告检查，字段名拼错、选择器的键不存在、读到的不是数值（如 `quality.overall.insufficient`）判“无法解析”，`error` 写明哪一段不对；以前和“样本不足”分不出来（A-19）。路径对、只是数据里选不到那一行（`by_tier[key=T9]`）或该节没数据时仍是“样本不足”，`note` 写“数据里选不到 [key=T9] 的行”；分母为 0（如没有已审任务时的 `rework_rate`）时 `note` 写“数据不足：rework_n=0”。
- **since**：只用这个插件版本及以后的 run 计算；条目在 `## vX.Y.Z`（或 `## [X.Y.Z]`）下时默认就是这个版本，在“未发布”下（或在第一个 `## ` 之前、在解析不出版本的标题下）要写明即将发布的版本号，没写的判“无法解析”。since/before 解析不出 X.Y.Z 时也判“无法解析”，不会退回用全部数据。
- **解析**：` ``` `/`~~~` 代码块里的内容（包括其中的 `##`、`###`）忽略。状态行取开头的“待验证 / 已验证 / 已撤回”（`**待验证**`、`待验证，自测通过`、`待验证（…）` 都算待验证）。验收判定可以写成多行，续行一直收到下一个 `- **`、标题或空行。判定文字以“不适用”开头时没有表达式；否则只把能解析或含比较符号的反引号片段当表达式（`` `scale.py shards` `` 这类提及忽略），一个都没有时全部当表达式（判“无法解析”）。
- 只判定状态为“待验证”的条目。每条判定给出“达到 / 未达到 / 样本不足 / 无法解析”，机器判定（JSON `machine_verdict`）：任一未达到（或质量护栏判定变差）→ 未达到；否则任一无法解析 → 无法解析；全部达到且质量护栏没有提示 → 达到；否则样本不足。
- **人工条件**（2026-12-15 起）：条目“验收指标”里写明要人工核对的条件（含“人工”“无法机器判定”“手工核对”等字样；验收指标的首行和每个子项各算一条）收进 `manual_conditions`。机器判定“达到”而有人工条件时，整项结论（JSON `verdict`）是“**待人工核对**”，复盘逐条核对后再定；机器判定是别的时整项结论与它相同（“未达到”不因人工条件变软）。md 表的列是“条目 | 版本 | 机器判定 | 待人工核对 | 整项结论 | 依据”，表后逐条列出待核对的条件。依据：机器子指标通过就把条目里写明的人工条件一起盖掉（CX-D9）。
- **“达到”要有站得住的依据**（“未达到”不受下面两条影响）。数值满足表达式、样本量也够，但出现下面任一情况时，这条判定改为“样本不足”，并在 `note`（md 的“依据”列）写明原因：
  - **数据不足**：读的是由关键字段算出的比率，而这个字段在取值对象里的覆盖率 < 50%（与质量门槛表写“数据不足”同一条规则；没记录的任务会被当成“没有问题”，零覆盖也是 0）。对应关系：`verify_rate` → `verify_evidence`；`rework_rate` → `review_outcome`；`major_issues`、`avg_issues_review`/`_integration`/`_user`、`escaped_integration`/`_user`/`_per_task`、`escaped_major` → `issues`；`drift_rate` → `drift`（`drift` 或 `scope_violation` 任一有布尔值就算填了）。覆盖率取自取值对象的 `key_coverage`（`quality.overall`、`quality.per_run[*]`、`by_version[*]`、`by_flag[*]`、`by_verify_level[*]` 都带）。判定结果另有 `data: "sparse"`、`data_field`、`data_coverage`。
  - **漏网 major 分不清**（2026-12-15 起）：读 `escaped_major` 时取值对象里有“漏网 major 未知”的任务（判定结果另有 `escaped_major_unknown`），或读 `escaped_major`/`major_issues` 时数据里有归不到来源任务的 major（`unattributed_major`）：这些 major 可能就是漏网的。
  - **版本未知的批次可能在这一段**（2026-12-15 起）：有版本未知的 run（没有 run 行或版本字段），时间上不早于这一段最早的 run（有 before 时还早于 before 版本最早的 run），或根本没有时间信息——它们放不进任何版本段，而收尾前中断的往往就是最新一批。判定结果另有 `unplaced_runs`，`note` 写明是哪些 run、怎么补版本。
  - **记录异常**：参与计算的 run（按 since/before 切分后）里有记录异常的（缺记录、多记录、有隔离行）。`note` 列出是哪些 run、各缺或多几条，判定结果另有 `record_issues`（run 列表）。所以“声明 6 条实有 4 条”和“声明 10 条实有 16 条”都不会让 `overview.missing_task_records <= 0` 判“达到”；要问多记，直接写 `overview.extra_task_records <= 0`。
- **质量护栏**：对条目里每组不同的 since/before 分别算：since 之前的 run 与 [since, before) 的 run 各有 ≥ 5 个**已审的非审核任务**（分母同返工率，只算已审任务；审核任务几乎不返工，占比一变返工率就跟着变，所以不算）、且改动后返工率比之前高出**超过** 5 个百分点时触发。按整数比较，恰好高 5 个百分点（如 7/20 → 8/20）不触发。触发后再做单侧 Fisher 精确检验：p < 0.1、且这一段（[since, before) 内发布、没撤回的）只有这一条改动时，判为“未达到”（不能拿质量换别的指标，JSON `quality_guard`）；同一段有多条改动时，返工率是整段的，归不到某一条：不逐条判“未达到”，写进 `quality_watch` 和 `manual_conditions`（表达式全达到时整项结论是“待人工核对”），报告开头另写一条“整体返工率上升”；p ≥ 0.1（如 0/5 → 1/5，p = 0.5）只说明上升可能是偶然，整条不判“达到”、改为“样本不足”，写进 `quality_watch`。两者的文字都带前后已审数和总数（如“返工率 20% → 100%（已审 10/10 → 5/20，单侧 Fisher p=0.01）”）。依据：5 对 5 的样本上一次返工就判“未达到”，分母还含未审核任务（A-03、AG-08）。**只比同宿主**：两边都写了宿主、又不完全相同时，只比共同宿主上的任务（文字写明“只比共同宿主 …”）；共同宿主上任一边不足 5 个已审任务时改比全部任务，但只写进 `quality_watch`，注明“跨宿主基线不可直接对比，请人工核对”。`review_rounds` ≥ 2 只在前后两边都有一半以上的非审核任务记录了 `review_rounds` 时才计入护栏的返工率，否则只按 `review_outcome` 比，免得“之前没记轮数”看起来比之后好。缺文件时报错退出。
- `quality.overall.review_rounds_coverage` 的样本 n 是 `review_rounds_base_n`（非 `kind=="review"` 的已审任务数）。
- **验证方式**（2026-12 起，E1）：条目的 `- **验证方式**：` 行写 `回归`、`指标` 或 `观察`（格式见 CHANGELOG 开头的“格式说明”）。写了验证方式的待验证条目即使没有表达式也会列出（JSON 多出 `method`、`note`、`due`、`status`、`proposed_status`、`status_changed`；没有表达式时 `machine_verdict` 是 null）。整项结论（`verdict`）按验证方式定，机器判定“未达到”一律不变软：
  - `回归`：验证方式里写了回归测试（`tests/…`）和实跑通过的结果，且没有表达式、没有人工条件、验收指标里没有要等数据或观察的条件（“之后的复盘”“不再出现”“有样本后”之类）→ **可结案**（合入即结案，建议状态“已验证”）；任一不满足 → “待人工核对”（有表达式时按表达式的结论），`note` 写明缺什么。
  - `指标`：有表达式时同上面的机器判定和人工条件规则；没有表达式 → **人工判定**（用 `--since-version` / `--before-version` 出改动前后的报告对比）。
  - `观察`：验证方式里写 `到期 <YYYY-MM-DD 或版本>`。没到期 → **观察中**；日期已过、或 CHANGELOG 里已发布的最新版本不低于到期版本 → **未观测、暂缓**（建议状态“待验证（未观测、暂缓）”，不算已验证）；没写到期 → 观察中，`note` 提醒补上。机器判定“达到”也不会让观察类变成“已验证”：没出事不等于验证过（裁决 5）。
  - 不认识的写法 → 待人工核对。没写验证方式、也没有表达式的旧条目不列出，md 表后只写条数，不由脚本重新分类。
  - **建议状态**（`proposed_status`）：可结案、达到 → 已验证；未达到 → 已撤回（先撤回改动）；未观测、暂缓 → 待验证（未观测、暂缓）；其余保持当前状态。`status_changed` 表示建议状态和当前状态不同，`/hq-retro` 只把这些条目写进回传提示词的“状态回写”。md 表在原来六列后加“验证方式”“建议状态”两列（不变的写“（不变）”）。

## 记录检查（`metrics.py <目录> --check-run <run_id>`，v0.24.6 起）

每批写完 run 行后运行。**只读**：不改任何文件（v0.24.6 曾在这一步按已安装版本补写 run 行的版本，结果对旧运行复查一次就把它改记成当前版本，已取消）。逐项检查这个 run 的记录，任一不对就退出码 1 并逐条列出（`--format json` 时在 `problems` 里）：

- **缺 run 行**、损坏行（所在文件里有本 run 记录的才算）；
- **run 行 `tasks` 不等于实际 task 行数**（多了少了都算；按“通用规则”定下每条记录用哪一行之后再数）；
- **残缺行和冲突行**（“通用规则”里被隔离的行，含同一个 run 的第二条残缺 run 行）：逐条给出文件、行号和涉及的字段；
- **版本未知**：run 行的 `plugin_version_at_start`、`plugin_version` 都缺失或解析不出 X.Y.Z（如 `unknown`）。只有一个解析得出时不算问题，只提醒（报告按解析得出的那个归组）；
- **枚举越界**：task 的 `kind`、`risk`、`tier`、`plan_tier`、`host`、`channel`、`verify_level`、`review_outcome`、`verify_pass`（布尔或 `"partial"`）、`issues.severity_max`、`independent_review.trigger`、`score` 各维（0/1/2）、`found_issues[].severity`、`found_issues[].stage`（`review`/`integration`）、`tier_changes[].from/to`；run 的 `host`、`capability_gaps[].kind/remedy/resolved_by`。null 和缺失不算越界；
- **未知键**：只查有封闭键集的嵌套对象——`issues`、`independent_review`、`score`，和 `found_issues`、`followups`、`tier_changes`、`capability_gaps`、`assist_disabled` 列表里的每一项（如 `capability_gaps[].status`）。顶层的未知字段仍按“通用规则”忽略，不报错；
- **`review_rounds` 不是 ≥ 0 的整数**、`severity_by_round` 格式不对或轮数与 `review_rounds` 不符；
- **审核字段互相矛盾**：`independent_review.major` > 0 或 `severity_by_round` 有 C/H 而 `issues.severity_max` 不是 major；`independent_review` 的 `major`、`findings` 小于 `severity_by_round` 各轮合计；含 C/H、或多轮且有 Medium 及以上，却记 `pass`/`pass_with_fixes`；
- **类型和范围**（2026-12-15 起）：null 和缺失都允许，有值时必须是——布尔：task 的 `user_manual_adjust`、`scope_violation`、`drift`、`resplit`，run 的 `integration_pass`、`from_recommendation`，`independent_review.ran`、`capability_gaps[].degraded`/`user_accepted`，merge 的 `full_test`、`pass`（字符串 `"true"`、数字 1 都不行）；≥ 0 的整数：task 的 `tokens`、`tokens_incl_cache_read`、`handoffs`、`derived_tasks`、`checkpoints`、`user_corrections`、`units_planned`、`units_actual`、`rework_rounds`，`issues` 的三个计数，`independent_review.findings`/`major`（`major` 不大于 `findings`），run 的 `tasks`、`max_concurrency`、`throttle_events`、`autonomy_stops`、`decisions`、`standing_seq`、`recommended_next`、`concurrency_limit`、`reserved_slots`，merge 的 `group_seq`、`shards_n`、`verify_runs`；≥ 1 的整数：`attempts`（`true` 不算）；0–10 的整数：`tier_score`；≥ 0 的数字：`est_min`、`actual_min`、`cost_usd`、`unit_min_est`、`overhead_min`、`test_min`、`review_wait_min`，run 的 `wall_min`、`critical_path_min`、`target_shard_min`、`max_overhead_ratio`，merge 的 `full_test_min`、`wait_min`；字符串：`run_id`、`task_id`、`title`、`project`、`goal`、`model`、`effort`、`drift_note`、`verify_evidence`、`notes`、`assist`、`shard_group`、`task_type`、`resplit_from`、`chain`、`fixes_task`、`cost_missing_reason`、`independent_review.reviewer`、两个版本字段、`capability_gaps[].task_id`；字符串数组：`flags`、merge 的 `shards`；ISO 8601 时间、且不晚于现在 1 天：`started_at`、`ended_at`（`ended_at` 不能早于 `started_at`）。`effort` 是开放取值（各宿主自己的档名），只查是字符串；
- **没有 `task_id` 的 task 行**；本 run 的行里 `type` 拼错（`"Task"`、`" task"`）或没写 `type`：这些行读取时被忽略、不进统计，逐行列出文件和行号（旧版本的 `"monitor"` 等其他 type 按“通用规则”忽略，不报）；
- 没交付就中止的任务（`review_outcome` 为 `failed`、`verify_pass` 为 `false`，没有提交、没有声明交付或验收，外派也没交回过 DONE/PARTIAL）和审核任务自己，不要求 `independent_review.ran=true`；
- **验证和审核自相矛盾**：`verify_pass` 为 `true` 或 `"partial"` 却没有 `verify_evidence`；`review_outcome` 为 pass/pass_with_fixes 而 `verify_pass` 为 `false`；`verify_level` 为 high 而 `independent_review.ran` 不是 `true`；`independent_review.ran` 为 `false`（触发了却没做）；
- **`issues.severity_by_stage`**：只能有 `review`/`integration`/`user` 三个键，值在 `none`/`minor`/`major` 内；其中最严重的比 `severity_max` 还严重，或某环节写了 minor/major 而该环节计数是 0；
- **引用指向不存在的任务**：`found_issues[].origin_task_id` 不是本 run 记录里的任务或指向审核任务自己（写成 `<run_id>/<task_id>` 的到那个 run 里找，那个 run 没读到就只提醒；已交给下一批的任务，下一批还没收尾时也只提醒），`resplit_from`、run 的 `capability_gaps[].task_id`（null 表示整批，不算）、merge 的 `shards` 里有不是本 run 记录里的任务。`found_issues` 项没写 `origin_task_id` 只提醒；
- 同一个 `run_id` 在给出的目录里属于几个项目时，加 `--project <项目名>` 指定检查哪一个，否则报重名。

关键字段覆盖率 < 50% 只作提醒，不影响退出码；以下也只提醒：`risk` 为 high 而 `verify_level` 不是 high、又没有做独立审核；T3/T4 任务没有 `independent_review` 记录；`tier_score` 不等于 `score` 五维之和；某任务的 `actual_min` 大于 run 的 `wall_min`。JSON 结果另有 `records`（`basis`、`declared`、`recorded`、`missing`、`extra`、`unknown`、`missing_ids`、`extra_ids`）和 `quarantined`（被隔离的行数）。

**跨批数据卫生检查（`--lint`）**：`metrics.py <目录…> --lint [--format md|json]`（只读，有告警退出码 1）扫描所有 run 的数据卫生问题：task 记录比 run 行 `tasks` 少或多（`missing_records`、`extra_records`，和 `--check-run` 同一个数）、`capability_gaps[]` 里不是对象的项（`not_an_object`）、损坏行（`corrupt_lines`）、关键字段覆盖率 < 50%（`key_sparse`）、有 `tier_score` 但缺 `score`（`missing_score`）、非 `inherit` 模型缺 `effort`（`missing_effort`）、task / `found_issues[].{severity,stage}` / `capability_gaps[]` 枚举越界（`invalid_enum`）、`capability_gaps[]` 未知键（`unknown_key`，旧键 `status` 提示改用 `resolved_by`）、`found_issues` 归因计数与来源任务 `independent_review` 不匹配（`review_mismatch`；别的 run 的审核也算进来，任务中途交给下一批的，按累计数或本批数对上都行）、非审核类任务有 `review_outcome=="rework"` / `independent_review.ran==true` / 多轮审核任务（`REV-*-R2`/`R3`）却缺 `review_rounds`（`missing_review_rounds`）、审核字段互相矛盾（`review_conflict`，规则同 `--check-run`）、以及 run 缺 `project` 或 task 缺 `host`（`missing_run_meta`）。

**按任务清单核对（`--task-ids`）**：run 行的 `tasks` 是主会话收尾时自报的数，把它改成实有行数检查就能通过，所以只按条数核对时会提醒“没有提供任务清单”。把这批**应有**的任务编号交给它——来自台账的任务表或派发计划，不要从已写的记录里抄——就按编号比：`--task-ids t1,t2,t3`，或 `--task-ids @文件`（编号用逗号、空白或换行分隔，`#` 起注释；JSON 字符串数组也行）。清单里有而没有 task 记录的（缺）、有记录而不在清单里的（多）、没有 `task_id` 因而无法核对的行（未知）各列一条问题。

**版本字段谁来写**：

- **开始时**：`metrics.py <记录目录> --start-run <run_id>` 在 `<记录目录>/<run_id>.jsonl` 写入 run 行的开头：`started_at`（当时的 UTC 时间）和 `plugin_version_at_start`（已安装版本：依次查 `SKILL.md` 同目录的 `.hq-install.json`、插件根目录 `.claude-plugin/plugin.json`，以及非点文件回退 `<hq>/VERSION`、`<hq>/SKILL.md` frontmatter 的 `version:`）。目录不存在会创建。这个 run 已经有任何记录时拒绝写入（此时已不是开始时刻），找不到已安装版本时也不写。当前项目或用户目录下还有版本不同的 hq 副本时照常写入，并提醒列出（`warnings`）：规则按哪份执行就该记哪份，否则按版本的对比会归错。成功退出码 0，未写入 1；`run_id` 不能当文件名（含路径分隔符、控制字符，或是 `.`、`..`）按参数错误处理，退出码 2。
- **收尾时**：主会话填 `plugin_version`（没升插件就与起始版本相同）。不在插件自己的仓库里、两个版本却不同时，`record.py close` 给出“版本错归”告警并列出落后的副本；不拦截，因为起始版本事后不能改，拦了只会逼人把另一个改成一样。
- **显式补写**：`--check-run <run_id> --fill-version <版本>` 把 run 行里缺失或解析不出的版本字段补成给定的版本，输出“已写入 …”。版本由调用方给出并负责（脚本不替一个已经跑完的 run 猜“当前已安装版本”）；已有合法版本号的字段不改，两个字段互不回填；与 run 行已有的版本矛盾时不补并说明原因（要补的起始版本晚于已记的 `plugin_version`，或要补的 `plugin_version` 早于已记的起始版本）；同一个 run 有多条 run 行时不补。只重写 run 行这一行，其余各行逐字节保留；先写同目录的临时文件再原子替换，读取之后文件被别的会话追加过就放弃写入、原文件不动（重跑即可）。
- 历史 run 的版本以当时的记录为准：查不到来源就保持缺失，让它留在“版本未知”里，不要补成当前版本。

## 保存进仓库与脱敏导出

- **保存**：`scripts/runs-persist.sh save branch` 把 `.hq/runs/*.jsonl` 原样写到专用分支 `hq/runs` 的 `runs/` 下，同级 `.hq/retro/` 的复盘报告（`<YYYY-MM-DD>[-N].md`）写到 `retro/` 下（`fetch` 放回 `.hq/retro/`，不覆盖本地已有的）（每次运行一个文件，文件名不同的多个会话同时写不冲突；git 姓名或邮箱没配全时用 `hq-orchestrator <hq@localhost>` 提交）；`fetch` 取回到 `.hq/runs-archive/`（文件名含中文等非 ASCII 字符也照常取回）。同一次运行在几个目录里都有时，`metrics.py` 按 `run_id`+`task_id`（merge 记录按上面“通用规则”的口径）去重，用哪一行按“通用规则”定。
  - **不推送**：`save branch --no-push`（或环境变量 `HQ_NO_PUSH=1`；`/hq --stop --no-push` 收口时用）只写本地分支 `hq/runs`，不连远程；输出 `pushed=no reason=no-push`。`save commit` 同样认这两个开关（它本来就不推送）。
  - **推不上去**：输出 `PUSH_FAILED … saved_local=yes`、退出码 3，记录已在本地分支 `hq/runs` 里，之后重跑 `save branch` 即可推送（记录没变也会补推本地分支上没推出去的提交；还是推不上去就仍是退出码 3，不会报 `NOCHANGE` 冒充已存到远程）。这次失败不改变保存方式：不要因此把 `PLAYBOOK.md` 的 `runs_persist` 改成 `commit`，要改或本批改用 `save commit` 先问用户。
  - **同名文件**：分支上已有同名记录文件时不整文件覆盖。内容相同不动；分支上的是本目录以前保存过的版本（本目录事后改了自己的记录，如回填 `fixed_in`），或者是本地内容的开头（本地只追加了行），才用本地内容更新；本地内容是分支上的开头（本地较旧）时保留分支上的，结果行带 `kept_remote=N`；其余算分叉（如两个会话用了同一个 `run_id`），不覆盖，结果行带 `conflicts=N`、退出码 5，冲突文件列在 stderr，其余记录照常保存和推送，本地文件不动。分叉怎么处理先问用户：改名另存，或确认本地版本应覆盖时加 `--overwrite <文件名>`（旧版本仍在分支历史里）。“本目录保存过的版本”记在本工作区 git 目录的 `hq-runs-persist/` 下，不进任何分支。
- **脱敏导出**：`metrics.py <目录…> --export-anon [--raw]` 先把每条记录按白名单裁剪，再汇总：
  - 保留：task 的 `kind`、`risk`、`tier`、`plan_tier`、`host`、`channel`、`verify_level`、`review_outcome`（不在取值表内的写 `other`），`model`（只保留已知厂商或模型族前缀的形状，如 `claude-`、`gpt-`、`gemini-`、`deepseek`、`kimi`、`haiku`/`sonnet`/`opus`、`codex` 以及精确别名 `flash_lite`/`flash`/`pro`，可带 `<cli>:` 前缀；含 24 位以上连续字母数字的写 `other`；其他写 `other`）、`assist`（只保留 codex/kimi/claude/opencode/cursor/dsh/antigravity，其他写 `other`），`effort`（只允许 minimal/low/medium/high/xhigh/max/none，否则写 `other`），`task_type`、`test_scope`、`shard_group`（只留有没有），各数字字段、布尔字段，`issues` 的三个计数和 `severity_max`，`tier_changes` 的 `from`/`to`；run 的 `host`、各数字和布尔字段、`plugin_version`、`plugin_version_at_start`（规范化成 X.Y.Z，后缀丢弃，解析不出写 `other`）；merge 的计数、数字和布尔字段。`verify_pass` 为 `"partial"` 时原样保留。枚举字段的值不是字符串（列表、对象）时一律写 `other`（或 null），不会让导出失败。
  - `flags`（含从 notes 识别出的）只保留已知规则标记：`bias:+1(tier)`、`bias:+1(effort)`、`downgrade:user_allowed(-N)`（N 最多两位）、`rate_limited`、`assist_auto_models`、`tier:not-applied`、`escalation:noop`、`escalation:high`、`model:inherit`、`model:assumed`；带后缀的四种只保留白名单后缀，其他后缀压成 `<前缀>:other`：`billing:` deepseek/kimi/moonshot/codex/openai/anthropic/claude/gemini/other，`effort_env:` minimal/low/medium/high/xhigh/max，`assist_unavailable:` rate_limited/cli_missing/cli_unavailable/no_key/missing_key/auth/quota/timeout/network/same_as_host/other，`pack_model:` current/param/auto/other。其他写法丢弃。
  - `found_issues` 每项只保留 `severity`（`minor`/`major`，其他写 `other`）、`origin_task_id`（换成本 run 内的序号；不在本 run 或指向审核任务自己的写 null）与可选的 `stage`（`review`/`integration`，其他写 `other`），即只剩严重程度、环节和个数。
  - `followups` 只保留计数：每项变成 `{"fixed_in": "fixed"}` 或 `{"fixed_in": null}`，`desc` 和原 `fixed_in` 文本丢弃。
  - `score` 每一维只保留整数 0/1/2（其他写 null）；`independent_review` 只保留 `ran`（布尔）、`trigger`（枚举，不在内的写 `other`）、`findings`、`major`（数字）；`review_wait_min`、`review_rounds` 按数字字段保留；`severity_by_round` 格式正确的按 C/H/M/L 顺序规范化保留（只有字母和计数），其他写 null。
  - `capability_gaps`（run 记录）每项只保留 `kind`、`remedy`、`resolved_by`（都按上面的封闭枚举，不在内的、非字符串的写 `other`，缺失为 null）、`degraded`、`user_accepted`（只留布尔，其他为 null），`task_id` 换成本 run 内的序号（与 task 记录的序号一致；不在本 run 或不是字符串的写 null）；不是列表的字段不导出，列表里不是对象的项丢弃，其他键和所有自由文本一律丢弃。
  - 改写：`run_id` 换成哈希（`r-` + 10 位），`task_id` 换成本 run 内的序号，`started_at`/`ended_at` 只留日期，`verify_evidence` 只留“有没有”（`[redacted]` 或空）。
  - 删除：`title`、`project`、`goal`、`notes`、`drift_note`、`tier_changes.reason`、merge 的 `shards`（只留个数）/`reasons`/`culprits`/`conflicts`，和所有未知字段；旧数据里的 monitor 记录不导出。
  - 被隔离的行（残缺行、冲突行）不导出，只在汇总的 `quarantine` 里留下每条的 `kind`、`type` 和哈希后的 `run_id`（文件路径、行号、字段名、`task_id` 都不带）；`overview.run_id_collisions` 在导出里恒为空（导出里没有 `project`）。
  - 与原始数据的差异：导出里没有 `project`，所以汇总里的常驻推荐（`recommendations`）可能把不同项目、序号相邻的批次配成前后批；按项目看推荐采纳率要用原始数据。
