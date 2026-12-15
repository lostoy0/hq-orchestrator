# 规模化执行：按工作量分片、分层校验与批量合入

本文是 `SKILL.md` 第 2、5、7、8、9 步中“分片任务”的完整规则。可执行的版本是同目录的 `scripts/scale.py`：
规则一律调脚本算，不要手算；脚本的输入输出都是 JSON（退出码 0 = 是/成功，1 = 否，如未交付、没有进度行，2 = 输入有误），
单元测试见 `tests/test_scale.py`。脚本只有 7 个子命令：`shards`、`straggler`、`progress`、`delivered`、`test-scope`、
`merge-group`、`locate`。主动监控、阈值校准、标注等功能已推迟，见第 7 节。

**分片任务**指同一种工作单元要做很多遍的任务：页面巡检、路由回归、批量改文件、跑测试用例、翻译条目。
小任务（一两步能做完，或总工作量不到约 30 分钟）不分片，片数下限是 1。下面的分片规则（合入分组、分层校验等）只用于分片任务。

起因（一次真实运行）：前端原型全站带点击巡检，按业务模块切成 4 片、每片 150 页以上，片内基本串行，
每片跑了 2.5–4 小时，并发上限 20 只用了 4；两片各写了一份功能重叠的浮层巡检脚本，两片改了同一个共享页面文件，
合入冲突；每片在自己的容器里跑全量测试（84 个文件、2,500 多个用例），合入后又跑一遍；
有一片的中间提交写了“交付段待补记”，被误判成已交付。

## 1. 片数：按工作量算，不按模块数

1. **估工作量**：工作单元数（页面、路由、文件、用例…）× 单元耗时，加每个子会话的固定开销
   （克隆、装依赖、构建，通常 5–10 分钟，默认 8）。单元耗时拿不准时：先派一个小样本（3–5 个单元）测出来，
   或用 `.hq/runs` 里同类任务的 `unit_min_est` / 实际值（`metrics.py` 报告 4b 节的单元耗时误差）。
2. **算片数**：`scale.py shards --units <N> --unit-min <X> --limit <L> [--reserve <R>] [--overhead-min <O>] [--target-min <T>]`。
   公式（`metrics.py` 用同一个公式）：

   ```
   work = units × unit_min
   by_target = max(1, ⌈work ÷ T⌉)            # 浮点按 9 位小数取整后再向上取整，恰好整除不多 1 片
   usable = max(1, L − R)
   n = max(1, min(usable, by_target, units))
   固定开销 ÷ (work ÷ n + O) > max_overhead_ratio 时 n 逐个减 1，直到不超过或只剩 1 片
   shard_min = work ÷ n + O
   over_target = shard_min > 1.25 × T
   best = 上面的算法在槽位不限时得到的片数（min(units, by_target)，再按固定开销减）
   needed_limit = R + best      # 拿到最多片数所需的并发上限；大于 L 时按它重算一遍，整批不更快就改为 L
   ```

   - `--limit` 并发上限**必须给**，没有默认值：取 PLAYBOOK `remote_concurrency`（或 `max_subtasks`，取两者中真正约束本批的那个）。
     以前默认 4，等于悄悄复现了“上限 20 只用 4”的事故。
   - `--reserve` 预留槽位，整数，默认 0（PLAYBOOK `scale_out.reserve_slots`）：只为**计划内**的前置会话、共享文件修复会话预留；
     开启 `auto_resplit` 时再加 1–2 个给掉队再拆。不再固定预留 20%。
   - 目标单片时长 `T` 默认 40 分钟（`scale_out.target_shard_min`，建议 30–45）；`max_overhead_ratio` 默认 0.3。
   - 例：600 单元 × 1.5 分钟、T=40、上限 20、预留 0 → ⌈900/40⌉=23 > 20 → **20 片**，每片约 53 分钟，整批约 1 小时；
     按模块数切成 4 片则每片 3.8 小时。53 > 1.25 × 40，所以 `over_target` 为真、`needed_limit` = 23。
   - **只在重算确能提速时建议提高上限**：脚本按同一个公式在 `needed_limit` 下重算一遍，整批确实更快才让 `needed_limit` 大于上限，
     并给出 `eta_at_needed_limit`（那时的整批时长）。这时 `why` 写明“并发上限 L 不够：上限提到 needed_limit 时整批约 X 分钟（现在约 Y 分钟），
     可请用户提高 remote_concurrency / max_subtasks”。派发前把两种上限下的时长转告用户，由用户决定是否调高；脚本不放宽上限。
   - 单元数或固定开销已经把片数限制住时（单个单元就很长，或启动开销太大），加并发没有用：`needed_limit` 不大于上限，
     没有 `eta_at_needed_limit`，`why` 写“…把片数限制在 best，提高并发上限没有用”。反例：100 单元 × 1 分钟、启动 30 分钟，
     上限 2 和 3 都是 1 片 130 分钟，以前上限 2 时仍建议提到 3。
3. **怎么切**：按工作单元清单均匀切（`--units-file` 每行一个单元，可带 TAB 权重；权重 ≤0 或不是有限数时按 1 算），
   输出连续、权重均衡、每片非空的 `assignment`；片数少于计划时，`shards`、`units_per_shard`、`shard_min` 等字段按实际片数重算。
   `--units` 和文件条数不一致时报错。不按业务模块的自然边界切：大模块拆成几片，几个小模块合成一片。
   语言、平台、角色等正交维度也可以作切分轴。
4. **派发前告诉用户**（一两句话）：总工作量估算、片数、预计每片时长和整批完成时间、为什么是这个片数（脚本的 `why`）。
5. 并发上限、巡检间隔遵守 PLAYBOOK，脚本只在上限之内算，不放宽。

## 2. 共享工具先行

规划时检查各片会不会都用到或改到同一批共享文件（共享脚本、测试工具、公共组件、fixtures）。
会的话，先派一个**前置会话**把共享工具改好（断点续跑、超时重试、通用的健壮性处理等），合入主干后再放开分片。
分片说明里写明：“共享工具 `<路径>` 已就绪，不得另起一份；缺功能写进报告的 DERIVED，不要自己加。”

## 3. 共享文件归属

- 跨分片的共享文件指定**唯一归属**：归某一片，或归一个专门的修复会话。台账任务表的“归属”列写清，
  分片说明的“禁止修改”里列出。归属可以按文件，也可以按目录（`shared/` 归 `fix`）。
- 其他分片碰到要改共享文件的问题，只在报告里登记（`SHARED_FIXES: <文件>: <问题与建议改法>`），不直接改。
  所有分片交付后，由修复会话集中处理。
- `merge-group` 的 `owners` 传入这张归属表（`{路径或目录: 片 id | [片 id…] | null}`，最具体的一项生效，`null` 表示不归属）：
  非归属片改了归属文件会被推迟（`touches_owned_file`），主会话剥离那部分改动或交给修复会话。
- 归属表只写**文件和目录**（目录写成 `shared/`）。写成通配（`shared/**`、`src/*.ts`，含 `*` 或 `?`）、绝对路径、仓库根本身、
  `..` 跳出仓库的，`merge-group` 直接以退出码 2 拒绝并指出该改成什么（以前通配会被静默忽略，等于没有归属）。
  路径先规范化再比较：`\` 换成 `/`，去掉 `./` 和重复的 `/`，折叠 `.` 和 `..`（`src/a/../shared/x` 就是 `src/shared/x`）；`[ ]` 按字面（Next.js 的 `[slug]`）。
  两个键规范化后是同一路径而归属不同时也拒绝。
- 合入时仍有冲突：汇报里写冲突文件和取舍。

## 4. 进度、掉队与重新规划

### 4a. 进度行

- **只适用于能读到中间过程的通道**：B 云端子会话（从事件流读）、W CLI 子进程（从日志读）。
  A 进程内子代理拿不到中间进度，只能等它结束；所以**分片任务不派给 A 通道**（掉队发现不了）；宿主只有 A 时，分片按普通任务处理：超过预计 2 倍没返回按 `SKILL.md` 的“卡住”处理。
- **格式**（分片说明里约定）：子会话每完成约 10% 的单元，单独输出一行
  `HQ-PROGRESS done=<已完成> total=<总数> rework=<返工轮数> failed=<失败单元数>`；W 通道写进日志。
  也可以写进度文件（JSON，同名字段，不带 `type`）。主会话用 `scale.py progress` 取最后一行。
- 输入可以是普通日志、进度文件，也可以是 **JSONL 事件日志**（W 的 `.hq/workers/<id>/out.jsonl`：`scale.py progress --file <它>`）：
  每行一个事件时，按同样的规则在事件里的各段文字（codex 的 `item.text`、claude 的 `message.content[].text`、命令输出等）里找进度行，
  取整个文件里最后一条。带 `type` 的事件不会被当成进度文件（用量事件里的 `total` 不算进度）。以前事件里的进度行读不出来。
- 只认行首（可带日志时间戳或 `[标签]` 前缀）的进度行；被引用（`> HQ-PROGRESS …`）、被回显（`echo "HQ-PROGRESS …"`）、
  写在行内代码或代码块里的不算。值只接受有限数字（尾部标点会去掉），`done=37/150`、`total=abc`、JSON 里的字符串 `"37"` 都被丢弃。

### 4b. 掉队再拆

- 每次巡检：`scale.py straggler --free-slots <剩余槽位> --target-min T --overhead-min O` 输入各片
  `{id, started_at|elapsed_min, est_min, done, total, unit_min_est, delivered, received, channel}`（数组，或 `{"shards": [...]}`），
  得到速率、剩余时间、预计总时长。`elapsed_min` 不给时用 `started_at` 和 `--now`（不给就是当前时间；`--now` 写错会报错）。
  `delivered`、`received` 照抄这片 `scale.py delivered` 的输出（还没交报告就不写或写 `false`）；`channel` 写派发通道（`B`、`W`…）。
- **先剔除已交报告的**：`delivered` 或 `received` 为真的片已经停了，不分析、不占空槽（`reason` 为 `delivered` / `report_received`），
  也不算进 4c 的运行中片数。以前已交付的片仍会被建议再拆，把空槽抢光，真正掉队的片反而拿不到。
- **再拆**：预计总时长 > 2 × 预估，**且**剩余工作 > 2 × T 时，提出把剩余单元拆给 k 个新会话（原片保留一份），
  说明代价（k × 启动开销）和预计节省；k 受剩余槽位限制，且总份数不超过剩余单元数。“恰好 2 倍”按容差算作不触发。
  PLAYBOOK `scale_out.auto_resplit: true` 时直接执行，否则作为建议汇报。
- **空槽先给能省时间最多的片**：几片同时要再拆时，按各自的 `saves_min`（假设空槽都给它时能省的分钟数）从大到小分，
  分完为止，与输入顺序无关；顶层 `slot_order` 是分配顺序。没分到的报 `straggler_no_free_slot`。
- **执行方式：先让原片缩小范围，确认后再派新会话**（输出里的 `dispatch_after: original_confirms_keep_until`）：
  给原片发消息“只做到第 `keep_until` 个单元为止，之后提交交付”，等它回信确认（或已交 PARTIAL 并列出完成到哪）再按 `ranges`
  （按单元序号，含两端）派新会话；原片在 `keep_until` 之后已经做了的单元从对应区间里去掉。没确认就派，两边会写同一段单元。
- **收不到消息的片不拆**（`straggler_no_message_channel`，只汇报）：`channel` 是 `W`、`F`、`D`、`A`，或 `can_message: false`。
  W 子进程没有回信通道（`runtimes.md`），没法让它停在 `keep_until`。做法：等它交付（DONE 或 PARTIAL）后，按它实际完成到的位置
  把剩余单元拆给新会话；同类任务下一批改用更小的静态分片（第 1 节 `--target-min` 取小一些）。不给 `channel` 时按能收消息处理（旧行为）。
- **快完成的不拆**：剩余 ≤ 2 × T（`near_done`），重新启动的开销会抵消收益。
- 只剩 1 个单元拆不开（`straggler_unsplittable`），或没有空槽位（`straggler_no_free_slot`）时只汇报。
- **样本太少不判断**：完成不到 10% 的单元时，速率主要反映的是启动开销估得准不准，不判断（`sample_too_small`，`min_done` 是开始判断的单元数）。
  反例：计划启动 8 分钟、实际 12 分钟的片，完成 1%–5% 时被算成预计 118–468 分钟并建议再拆，其实 42 分钟就做完了。
  已经超过预估 2 倍的片不受这条限制（无论速率多少都已经晚了）。
- **超时无进度单独报告**（`stalled_zero_progress`，`action=report`，不占空槽）：已用时间超过预估 2 倍，`done` 仍是 0，
  或者根本没有可用的进度数据。没有速率就算不出该怎么拆，不要盲目再拆：按 4d 看事件流（W 看日志）最新事件的时间，
  还在干活（长构建、等后台任务）就继续等；没有动静按 `SKILL.md` 的“卡住”处理。以前这种片永远是 `none`（跑了 300 分钟也不报）。
- 没到预估 2 倍时：`done`/`total` 不是数字、`total` ≤ 0、`elapsed` 为负不判断（`no_progress_data`），`done` 为 0 是 `no_rate_yet`；
  `est_min` 缺失或 ≤ 0 时按 T 算并标 `est_min_defaulted`。

### 4c. 重新规划（批次级，替代单片再拆）

单元耗时估错时，所有片会一起变慢，单片规则看不出来。`straggler` 输出的顶层 `replan`：

- 条件：至少 3 个完成 ≥10% 的运行中分片带 `unit_min_est`；实测单元耗时 =（elapsed − 固定开销）÷ done；
  实测与预估的误差中位数 > 50%（恰好 50% 不算），且 3/4 以上的分片偏向同一边。
- 满足时给出 `{measured_unit_min, remaining_units, shards_for_remaining, running, new_sessions}`：
  用实测单元耗时，按第 1 节的公式（上限 = 运行中片数 + 剩余槽位）算剩余单元需要几片；`new_sessions` 不超过 `--free-slots`。
  否则为 `null`。
- `replan` 不为 `null` 且 `new_sessions` > 0 时按它执行（输出带 `note`，`free_slots_left` 按 `replan` 计算），本次各片的 `resplit` 建议不再单独执行：把运行中各片的剩余单元按
  `shards_for_remaining` 重新均分，原片各保留一份，其余交给 `new_sessions` 个新会话。`auto_resplit: false` 时作为建议汇报。
  和 4b 一样，各原片确认缩到新区间后再派新会话；`cannot_message` 列出收不到消息的运行中片（如 W），它们的区间改不了，
  只能等它们交付后按实际进度再规划剩余单元。
- `replan` 的 `new_sessions` 为 0（例如单元耗时估高了，大多数片比计划快）时它不占空槽，各片的 `resplit` 照常执行，
  `free_slots_left` 按它们计算。以前这种 `replan` 也会把真正掉队片的再拆压成“仅供参考”。
- **超时不升档**：分片任务实际时长超过预估 2 倍时，不按 `SKILL.md` 的动态调档升档重跑，按 `straggler` 的结果处理：`action=resplit` 时才让该片交 PARTIAL、剩余区间拆给新会话；`near_done`、`straggler_unsplittable`、`straggler_no_free_slot`、`straggler_no_message_channel` 时不动它（后三者只汇报）
  （提交已完成的单元和交付小节），剩余区间按本节再拆给新会话。`stalled_zero_progress` 不是“慢”，是没有进展：按 4b 那条先看事件流，没有动静再按“卡住”处理。

### 4d. 空转提醒（文字规则，不用脚本）

- 以**事件流里最新事件的时间**为准（B：`list_events` 最新一条的时间；W：日志最后一行的时间），不看会话列表的“最后更新时间”
  （实测一个仍在运行的会话停在两小时前）。
- 进度（`done`）与上次巡检相同，且距最新事件超过 PLAYBOOK `scale_out.idle_min`（默认 40 分钟）时，给该片发**一次**提醒，
  请它报告进度或卡点。后台长任务等结果时也会显得空闲，所以进度在涨就不算空转；同一片提醒过、之后没有新进度的，不重复提醒，改为在汇报里写出。

## 5. 分层校验

| 层 | 谁 | 跑什么 |
|---|---|---|
| 关联校验（默认） | 子会话 | 类型检查 + 与改动文件相关的测试：`vitest related <改动文件>`、`jest --findRelatedTests`、按包过滤（`pnpm --filter <包> test`）、`pytest <对应测试目录>`，或项目已有的受影响分析工具（nx affected、turbo --filter…）。交付时在 VERIFY 里列出实际跑了哪些测试 |
| 升级为全量 | 子会话 | 只在改了被大量依赖的共享基础文件（公共组件、测试工具、构建配置、全局状态、依赖清单和锁文件，含 monorepo 子包里的，以及 `Makefile`），或项目规则要求时。规划时 `scale.py test-scope --changed <归属文件> --foundation <PLAYBOOK shared_foundation>` 判断，写进该片说明 |
| 合入后校验 | 主会话 | 每组合入后：类型检查 + 各片改动并集的关联测试，一次 |
| 全量测试 | 主会话 | 默认只在这几个节点：一批全部合入后；推到主干或发布前；项目 CI 规则要求的节点。“累计合入 N 片跑一次”是可选配置（PLAYBOOK `scale_out.full_test_every_shards`，默认 0 = 关闭）；按改动行数/文件数触发的规则已取消 |

依赖清单和锁文件按生态成对内置（脚本里的 `DEPENDENCY_FILES`，任意目录下的同名文件都算；两边改了哪一边都升级为全量）：

| 生态 | 清单 | 锁文件 |
|---|---|---|
| npm / pnpm / yarn / bun | `package.json`、`pnpm-workspace.yaml` | `package-lock.json`、`npm-shrinkwrap.json`、`pnpm-lock.yaml`、`yarn.lock`、`bun.lockb`、`bun.lock` |
| Python（Poetry / uv / PDM / Pipenv / pip） | `pyproject.toml`、`Pipfile`、`setup.py`、`setup.cfg`、`requirements*.txt` | `poetry.lock`、`uv.lock`、`pdm.lock`、`Pipfile.lock` |
| Go | `go.mod`、`go.work` | `go.sum`、`go.work.sum` |
| Rust | `Cargo.toml` | `Cargo.lock` |
| Ruby / PHP | `Gemfile`、`composer.json` | `Gemfile.lock`、`composer.lock` |
| Gradle / Maven | `build.gradle(.kts)`、`settings.gradle(.kts)`、`pom.xml` | `gradle.lockfile` |
| Swift / Dart | `Package.swift`、`pubspec.yaml` | `Package.resolved`、`pubspec.lock` |

以前只认清单不认锁文件：`Cargo.lock`、`poetry.lock`、`uv.lock` 都判成“关联校验”。表外的生态用 PLAYBOOK `shared_foundation` 补。

路径一律按仓库相对路径比较：反斜杠换成 `/`，只去掉开头的 `./`（点开头的目录如 `.github/`、`.storybook/` 照常匹配）。
原有的验证分级（doc/code/high/e2e）不变：分片任务的 code 级就是“关联校验”。

## 6. 巡检时批量合入（只用于分片任务）

1. 每次巡检，把这一轮发现的**所有**已交付、并且主会话已经核对过验证证据的分片作为一组
   （`scale.py delivered` 为真只表示“已收到完整的交付声明”，不等于“可归并”，见第 6a 节），运行
   `scale.py merge-group`（输入 `delivered:[{id, files, depends_on}]`、`pending:[{id, eta_min}]`、`owners`、`merged:[id…]`）。
   `files` 是这片实际改动的文件（`git diff --name-only <基线>...hq/<id>`），路径规则同第 3 节：通配、绝对路径、跳出仓库的直接退出码 2。
   `merged` 是之前已经合入集成分支的片 id。
   它按依赖排序，推迟改动文件重叠的（含目录与其下文件、`./x` 与 `x`、折叠 `..` 后相同的）、依赖未交付工作的、改了别人归属文件的分片；
   依赖成环或依赖自己的标 `dependency_cycle`；缺 id 的标 `missing_id`、重复 id 的标 `duplicate_id`，都不进组，需要主会话处理。
   既在 `delivered` 又在 `pending` 的按已交付算（列在 `ignored_pending`），不会等它自己。
   - **不认识的前置不算已满足**：`depends_on` 里的 id 既不在 `delivered`、`pending`，也不在 `merged` 里时，推迟这片
     （`unknown_dependency:<id>`，`unknown` 列出全部）。主会话核对：前置早已合入就补进 `merged`；写错了 id 就改正；还没派就先派。
     以前这种依赖直接当作已满足。
   - **`files` 缺失或不是列表**（如 `{}`）的推迟（`files_unknown`）：没有文件清单就查不了归属和重叠。确实没改文件的写 `[]`。
   - **归属双向判断**：片里的路径在别人的归属文件或目录之下，是 `touches_owned_file`；片里报的是一个目录，而它**下面**有别人的归属文件，
     是 `covers_owned_file`（`inside` 列出目录下被别人归属的路径）。后者不能说明那个文件真被改了，也不能放行：
     把这个目录换成实际改动的文件清单再分组。以前只按“路径在归属目录之下”单向判断，报父目录就绕过了归属。
2. 预计几分钟内还有分片交付（`pending` 的 `eta_min` ≤ `merge_wait_max_min`，默认 10，负数按 0）时，可以先等 `wait_min` 再合，
   攒到一起；等待只做一次，不为攒批反复拖延。
3. 依次合入组内分片，然后**一次**校验：类型检查 + 各片改动并集的关联测试；这一轮也到了全量节点就只跑一次全量。
4. 一起校验失败：`scale.py locate` 输入 `group` 和失败的测试文件或模块路径（`failures`）。**路径只决定排查顺序，不是结论**：
   出错的位置和引入问题的改动可以不在同一个模块。实测反例：A 片只给 `src/order/bill.py` 加了注释，B 片改了 `src/shared/rate.py` 里的费率，
   失败的是 `src/order/test_bill.py`，路径指向 A，而只保留 B 时仍然失败。所以脚本不输出“干净的分片”，也不给“其余照常合入”的建议：
   - `check_first`：路径指向的分片，优先排查。依据是同一文件 > 同目录或镜像目录里的同名测试（`foo.test.ts`、`foo.spec.ts`、`test_foo.py`、
     `foo_test.go`、`FooTest.java`，镜像指 `src/pkg/` ↔ `tests/pkg/`、`__tests__/`、Maven 的 `src/main/java/…` ↔ `src/test/java/…` 等）> 最深的共同目录；
     只共享第一段目录（如都在 `src/` 下）不算证据，不相关目录里的同名文件也不算。`evidence` 是每片对应的失败路径，对不上任何分片的失败列在 `unresolved`。
   - `next.suspects`：全组分片按排查顺序排列（路径指向的 → 并列候选 → 其余）。没被路径指到的分片排在后面，**仍是嫌疑**。
     `failures` 为空（校验失败但没提取出失败路径）时所有分片都是嫌疑。
   - 按 `next` 做：从集成分支回退 `next.revert_and_retest`（`action=revert_and_retest` 时就是 `check_first`；`action=bisect` 表示路径给不出指向，
     取并列候选或全组的前一半），然后**在保留组 `next.kept` 上重跑 `next.retest`**（原失败用例；`retest_scope=group_check` 表示没有失败路径，重跑整组校验）。
     - 重跑通过：保留组留在集成分支上。刚回退的分片修复后重新进组；更早回退、还没有定性的分片原样重新进组。进组后的校验照常要过
       （两片各自单独能过、合在一起才失败时，就是在这里被拦住的，不会各自照常合入）。
     - 重跑仍失败：路径猜错了，或者不止一片有问题。被回退的分片既没有证实有问题，也没有证实没问题；对保留组再运行一次 `locate`
       （`group` 只传保留组），重复这一步，直到某个保留组通过。全部回退后仍失败，说明失败不来自本组（基线或环境），按 `SKILL.md` 的“卡住”处理。
   - 没有在重跑中通过的组合不得照常合入。merge 记录的 `culprits` 写重跑证实的分片（回退它之后失败用例转为通过），不要照抄 `check_first`。
5. 汇报写清：这一组合入了哪几片、跑了哪些校验、为什么这次跑或没跑全量（第 5 节的节点）。
6. 每组写一条 `type:"merge"` 记录（见 `metrics-schema.md`）。

### 6a. 完成判定：已收到、声明完成、可归并是三件事

不能只在提交正文里搜“交付”两个字。`scale.py delivered < 正文`（或 `--done-file <完成文件>`）只读文字，把三件事分开回答：

| 输出字段 | 含义 | 什么时候为真 |
|---|---|---|
| `received` | 已收到报告，该去看了 | 最后一个 `## 交付` 小节（或完成文件）里 STATUS 填了值，不论 DONE、PARTIAL、NEEDS_INPUT 还是 FAILED；没填、仍是模板原文的不算 |
| `delivered`（退出码 0，否则 1） | 报告声明完成 | STATUS 恰为 DONE，VERIFY 有结果，没有 BLOCKERS，同一字段没有写出两个不同的值 |
| `mergeable` | 可归并 | 脚本从不给肯定答案：`delivered` 为假时是 `no`，为真时是 `unverified` |

`unverified` 的意思是：从文字看不出验证是不是真的通过了（`VERIFY: pytest 1 failed` 和 `pytest 12 passed` 在格式上没有区别，脚本不靠关键词猜成败）。
进合入组之前，主会话逐片核对：VERIFY 里有实际运行的命令和结果，而且结果是通过的（有失败、写明“部分验证”、只有“通过”两个字而没有命令和输出的都不算）；
`BRANCH` 写的提交确实在分支上。核对不过的按 `SKILL.md` 第 8 步“看报告”处理，不进合入组。
`received` 为真而 `delivered` 为假的分片（PARTIAL、NEEDS_INPUT、有 BLOCKERS、缺验证结果）已经停下来了，不用再等，按输出里的 `reason` 处理。

判定规则（小节正文和完成文件用同一套）：

- **小节**：提交正文或最后一条消息里有一行小节标题 `## 交付`（任意级别的 `#`，标题只有这两个字，可加粗，英文 `## Delivery` 也行），
  取**最后一个**这样的小节。代码块里的标题和字段不算，代码块里的 `# 注释` 也不会结束小节；围栏按长度配对，
  四个反引号包住的三反引号示例整块都算代码块。没有这样的小节是 `no_delivery_section`。
- **STATUS** 必须恰为 `DONE`（不分大小写，可加粗或加反引号，句末可带一个句号），否则是 `section_status_not_done`。
  `STATUS：DONE`（全角冒号）、`**STATUS:** DONE`、`- STATUS: DONE` 都认；`DONE / PARTIAL`、`DONE（部分完成）`、`DONE, but 2 tests failing`、`DONE？` 都不算。
  原样抄来的模板行 `STATUS: DONE | PARTIAL | …` 不算，也不算已收到。
- **VERIFY** 要有结果，否则是 `section_without_verify`。结果写在同一行，或者 `VERIFY:` 同一行留空、下面用列表或命令行
  （以 `-`、`*`、`$`、反引号、`1.` 等开头）写；同一行写了占位词（如“待补记”）时，下面的行不能把它“救活”；遇到 `CHANGES:`、`CHECKPOINTS:`、`RISKS:` 等交付字段行结束。
  占位按前缀判断，不是固定词表。两类话算没有结果：只有 `none`、`n/a`、`无`、`暂无`、`<命令及结果>`、`<!-- fill -->` 这类空话（后面可以跟括号或破折号里的说明）；
  以“还没做”开头的话，如 `未运行…`、`未验证…`、`尚未…`、`还没跑…`、`待补…`、`待验证…`、`稍后…`、`回头…`、`无法验证…`、`跳过`、`同上`、`不适用…`、
  `not run…`、`TBD`、`TODO…`、`pending`、`will …`、`skipped`。按分句判断（`；`、`;` 或换行分隔），有一个分句是结果就算有结果：
  `未运行 e2e；单元测试 12 passed` 有结果，`未运行测试，原因是环境缺依赖` 没有。脚本只滤掉空话，不判断结果是通过还是失败。
- **BLOCKERS** 里有任何内容都算有缺口（`section_with_blockers`，输出的 `blockers` 是逐条列出的数组）。只有空着，或写 `none`、`n/a`、`无`、`暂无`、`没有`
  （可加括号说明）才算没有；`待定`、`TBD`、`未验证` 不算“没有”。缺口可以写在同一行，也可以写在紧跟的列表里；同一行留空时，紧跟的普通文字和代码块也算。
  `BLOCKERS: none` 下面又列了条目，或者 BLOCKERS 写了两次，都按有缺口处理。整份报告写成列表（`- BLOCKERS: none`）时，
  后面同级的条目是下一个字段，不算它的内容；缩进更深的条目才算。
- **同一字段写了两次且取值不同**（先 `STATUS: DONE` 后 `STATUS: PARTIAL`，或两行结果不同的 `VERIFY:`）：哪个都不采信，
  是 `section_conflicting_fields`，`conflicts` 列出各个取值。
- **完成文件**（JSON：`{"status":"DONE","verify":"<结果>" 或 ["<结果>", …],"blockers":"none" 或 ["<缺口>", …]}`，键名不分大小写）按同样的规则判断，
  `reason` 以 `done_file_` 开头。`verify: true` 不算结果，列表里有一项是占位就整体不算；`blockers` 里只要有不是 `none` 这类的内容
  （字符串、列表项、`true`、对象）就算有缺口（`done_file_with_blockers`）。

“交付段待补记”“本次交付了一半”这类中间提交不算，`received` 也是假。

## 7. 推迟的功能

原设计还有主动监控（第二级分析与限频）、阈值校准和触发标注、按累计行数/文件数的全量节点、拆分合理性的不均/闲置/边界检查。
审核结论是推迟，代码已从 `scale.py` 删除，**旧实现见提交 `b3ead43`**。原因：

- **没有运行数据**：阈值、限频参数、标注规则都是拍的，没有一批真实分片数据验证过；校准在样本不足时只是在噪声上调参。
- **与已有规则重复**：掉队再拆（4b）、重新规划（4c）、空转提醒（4d）、合入失败定位（第 6 节）已经覆盖第一级处置；
  第二级分析和 `/hq-retro` 重复。
- **主会话负担**：每次巡检要组装大 snapshot、维护状态文件、批末标注再校准，执行成本高、容易漏做或做错。

替代做法：批末汇报时，如果本批出现了严重的问题（失败率高、花费超限、大面积掉队）或同一类问题在多片重复出现，
建议用户运行 `/hq-retro`，由复盘做根因分析（替代运行中的第二级分析）。

什么时候再做（以 `.hq/runs` 里的记录为准）：

| 阶段 | 触发条件 | 做什么 |
|---|---|---|
| 2 | 已有 ≥2 个真实分片批次，并且：`metrics.py` 4b 节的单元耗时误差 >50% 出现 ≥2 次，或复盘发现本该当场处置的漏报 ≥2 次 | 运行中的主动监控（指标、连续两次超阈值才触发、第一级处置），先用固定阈值 |
| 3 | ≥3 批，且某个指标有 ≥20 条带结果（能判定有效/误报）的触发记录 | 自动标注和阈值校准；校准必须幂等（同一批数据重复运行结果不变、不重复记账） |
| 4 | 同一根因跨 ≥2 批出现，且复盘判断在批中就能避免 | 运行中的第二级分析（带去重和限频） |

## 8. 记录

分片任务的 task 记录、合入组的 `merge` 记录字段见 `metrics-schema.md`；
`/hq-retro` 用 `metrics.py` 报告 4b 节出并行效率、掉队比、并发利用率、单元耗时估算误差、全量测试次数和耗时。
