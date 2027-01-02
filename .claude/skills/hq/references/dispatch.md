# 任务包自动派发和回收（协同分支）

`/hq --pack --publish` 把任务包写进仓库的协同分支，本机的派发器去启动云端会话（必须本地的任务在本机跑），执行端把结果写回协同分支，HQ 用 `/hq --sync` 收。不用再贴提示词和卡片；手贴的老办法照常可用，两种可以混用。为什么这样设计见插件仓库的 `docs/design-dispatch.md`。

## 1. 谁做什么

| 角色 | 在哪 | 命令 |
|---|---|---|
| HQ 主会话 | 云端或本机 | `<scripts>/coord.py`（发布、同步、等待、验收、返工、取消、接管、暂停） |
| 派发器 | 用户本机终端 | `<scripts>/dispatch.py`（认领、启动云端会话或本机任务、确认开工；不用大模型） |
| 执行端 | 平台云端，或派发器所在的电脑 | 只推自己的代码分支，用随任务发下去的登记工具写开工标记和结果 |

协同分支固定为 `hq/dispatch`，是一条不含项目代码的独立历史，永不合入别的分支。要换名字，写 PLAYBOOK `federated.dispatch_branch`，主会话和派发器读同一处；输出里都会显示用的是哪个分支、哪个提交、什么时候取的。

### 在哪跑

只看命令，和任务难度（T 几）无关：

| 方式 | 意思 |
|---|---|
| `--where auto`（默认） | 走云端。云端用不了就停下并写明原因，**不自动改到本机** |
| `--where local` | 这一批都在本机跑 |

- 计划里写了 `must_local` 的任务，不管用哪种方式都在本机跑，从不试云端。
- `--where cloud` 也认，和 `auto` 一样。默认值可以用 PLAYBOOK `federated.dispatch_where` 改。
- 云端没启动成、想改到本机时，派发器会打印一条可以直接粘贴的命令（`--where local --allow-local --task <ID> --retry <ID>`），由用户决定运行不运行。也可以返工时加 `--where local`。

**模型和思考深度必须能准确指定，否则拒绝**，两种方式都一样：不用平台的默认档，不就近换档，不自动换模型。没写思考深度、模型没有那一档、平台不支持指定，都不发布。能派的平台见第 3 节的表。

## 2. `/hq --pack [N] --publish [--where auto|local]`

选任务、打分、选档、写任务说明与 `federated-sessions.md` 第 0 节完全一样，N 的默认规则也一样。不同的是：

1. 先运行 `coord.py status --brief`，把在途任务和待验收结果念给用户一两行。有结果待收只提示，不顺带合入。
2. 写计划 JSON（格式见 `federated-sessions.md` 第 5 节；每批可加 `platform`）。**逐个任务判断是不是只能在用户的电脑上做**，是就写 `must_local`，值是原因，判断标准也在那里。**每个任务都写 `risk`**（风险分 0–2，见 `calibration.md`），写 2 的验收时必须有独立审核。先过 `check-plan`，`warnings` 里有不认识的字段就改掉（发布时会直接拒绝）。**不跑** `render-prompt` 和 `render-cards`，提示词由发布命令生成。
3. `coord.py publish --plan <计划.json> [--where auto|local]`，`--where` 照用户命令里写的传，没写就不传。会话 ID 是 `<批次号>-<计划里的 id>`，全仓库唯一。它会拒绝：和任何未结束任务、任何主会话占用的写界重叠；同一任务重复发布；基线没推到远端；任务说明里有密钥；模型和思考深度不能准确指定；平台没有云端又没用 `--where local`；和 `--push direct` 同用。
4. 仓库是公开的，输出第一条警告就会说：任务说明和结果任何人都能看到。照原样转告用户。
5. 告诉用户在本机运行 `/hq --dispatch`，或已在跑 `--watch` 就不用管。有要在本机跑的任务时（输出的 `warnings` 会列出来），说明要加 `--allow-local`。
6. 照常 `record.py register`，任务 ID 用会话 ID。

上一批没结束也能再发一批。主会话自己要动手做的任务，开工前 `coord.py hold --id <ID> --writes <写界>`，做完 `release-hold`，别的主会话就不会发冲突的任务；本地锁表里手工登记的锁和预留，发布时会自动带上。

### 发布完怎么做

**发布任务包不改变主会话的分工，也不是停下来的理由。**

1. **安排好怎么知道结果**（第 5 节），云端主会话能定时的**必须建好定时检查**，并告诉用户这个会话会不会自己醒、下次什么时候。
2. **照常推进其余任务**：就绪队列里不在这批里的任务，照 `SKILL.md` 第 4–6 步派子会话或子代理，该审核、合并的接着做。
3. 确实没有可推进的任务了（剩下的都在等这批结果或等用户），才结束这一轮，不空等，不在对话里反复查状态。

用户手动开了只统筹模式（`/hq --coordinate`，见 `modes/coordinate.md`）时，按那里的分工。

## 3. `/hq --dispatch`（在用户本机）

`/hq --dispatch …` 只是入口：把参数原样交给 `dispatch.py`，不做编排。首次在一个仓库使用（或本地聊天会话发现未初始化时），先自动运行只读预检：

```bash
python3 <scripts>/dispatch.py --preflight [--only <平台>] [--allow-local] [--json]
```

它一次检查完「仓库是否已授权、`local_allowed` 状态、各目标平台 CLI 是否安装且版本达标、当前仓库目录是否已被 `agy`/`claude` 信任」，汇总全部前置缺口，并输出**唯一一条**可直接粘贴到终端执行的命令：

```bash
python3 <scripts>/dispatch.py --setup --watch [--allow-local] [--only <平台>]
```

- **单命令交互初始化（`--setup`）**必须在真实终端里由用户本人运行（非 TTY 直接退出码 2，绝不静默写 `auth.json`）：
  1. 尚未授权（或传了 `--allow-local` 但未长期允许本机执行）时，一次展示风险说明并由用户输入 `yes` 完成授权与持久化（支持同步询问是否长期允许本机执行）；
  2. 对所选平台跑目录信任预检：若 `agy`（或 `claude`）尚未信任当前仓库目录，向用户说明原因并询问是否现在前台拉起官方 CLI（在仓库目录执行 `agy` / `claude`）由用户本人确认原生目录信任后退出，退出后立即复检 `trusted()`；
  3. 全部就绪且带 `--watch` 时，原地直接进入常驻派发循环，无需退出后再敲第二条命令。
- **安全红线**：**绝不由脚本代填 `yes`、静默修改 `~/.gemini/antigravity-cli/settings.json` 的 `trustedWorkspaces` / `~/.claude.json`，或代点信任确认框**。

常驻也可以单独启动（已经初始化完时），常用场景：

```bash
# 只读演练不认领不启动
python3 <scripts>/dispatch.py --dry-run

# 常驻只派 antigravity（已初始化时用；--setup --watch 也幂等）
python3 <scripts>/dispatch.py --watch --only antigravity

# 调高总并发、各平台并发与单进程累计启动上限（默认 --max 3、--limit 20）
python3 <scripts>/dispatch.py --watch --only antigravity,claude --max 5 --max-platform antigravity=3,claude=2 --limit 50

# 允许本机执行并限制本机并发（同时跑云端 + must_local 任务）
python3 <scripts>/dispatch.py --watch --allow-local --max-local 2

# 强制本批全部在本机执行
python3 <scripts>/dispatch.py --watch --where local --allow-local --max-local 2

# 只派一轮且开工即断开
python3 <scripts>/dispatch.py --once --only antigravity --detach

# 云端启动失败后改到本机重试单个任务
python3 <scripts>/dispatch.py --where local --allow-local --task <会话ID> --retry <会话ID>

# 只派指定批次 / 查看状态 / 紧急停止与恢复
python3 <scripts>/dispatch.py --watch --pack <批次ID>
python3 <scripts>/dispatch.py --status
python3 <scripts>/dispatch.py --stop
python3 <scripts>/dispatch.py --resume
```

会话内直接调用（`/hq --dispatch …`，参数原样透传；`--setup` / 首次授权仍需在真实终端跑，长时间 `--watch` 也建议放独立终端方便看日志与 `Ctrl-C`）：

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

`--once`（默认）派一轮就退出；`--status`、`--stop`、`--resume` 看情况、停、恢复。筛选用 `--only`、`--pack`、`--task`，上限用 `--max`、`--max-platform`、`--max-local`、`--limit`；`--where` 让这次运行改用别的方式。全部参数见脚本开头的说明。

- **主会话就在这台电脑上时用一条命令**：`dispatch.py --plan <计划.json> [--where auto|local] [--allow-local]`，放后台运行。它发布、派发，等这批都有结果（或再等也没用）才退出，最后一行 JSON 写每个任务的状态和下一步；退出后走第 4 节。没授权过就先停下，什么都不发布。已有派发器在跑时由那个去派，这条命令只等。
- 只在本机跑、又不需要别的会话看见的任务，不必经过 GitHub：`cli-worker.sh run --id <ID> --cli <cli> --model <模型> --effort <深度> --brief <文件>`，一条命令派一个并等它结束，用法见 `runtimes.md` W 节。
- 上限默认整个仓库同时 3 个，按协同分支上所有机器的在途任务算。
- **Antigravity 先核对云端项目，再发任务**：先不带任务内容打开 `agy`，等它的日志写出实际使用的项目名，和仓库的 `owner/repo` 一字不差（大小写也要一样）才认领、才输入启动提示词。项目不存在、名字不一致、90 秒内看不出来，都不认领、不发送，任务留在“等待派发”，不消耗尝试次数。每个任务因此多花约 15 秒，逐个启动。这一步可能会短暂占用一个环境名额。
- 发出去以后再核对一次。发现进了别的项目就断开本地进程、登记失败。**断开不等于云端停了**：照终端里写的项目名和会话 ID，到 Antigravity 打开那个项目手动停掉。项目名可能带电脑名或别的仓库名，所以只写在本机终端和日志里，不写进协同分支。
- 启动失败或不明都不自动重派。先到平台上看有没有会话在跑，再 `--retry <会话ID>`，或让 HQ 返工、取消。
- Antigravity 的任务会一直连到交付（最多 2 小时），`--once` 也因此等到交付才退出，等的时候不再认领新任务；加 `--detach` 则开工就断开。任务开工后很久没动静（状态里写“疑似中断”“疑似卡住”），多半是断开后云端停住了：在本机 `agy --remote-agent` 里用 `/resume` 打开那个会话，它会接着跑。
- **本机执行要单独允许**：这次运行加 `--allow-local`，或让用户在终端里运行一次 `dispatch.py --authorize --allow-local` 一直允许（再运行不带它的 `--authorize` 收回）。没允许时本机任务只报告、不跑。
- 本机任务走 `cli-worker.sh`：单独的工作目录、CLI 自己的沙箱，跑完由派发器推送任务的代码分支并登记结果。默认同时最多 2 个（`--max-local`），`resources.sh` 报资源紧张时照常启动、只在输出里提醒。第一次用的目录和本机分支叫 `<会话ID>`，返工或重派用 `<会话ID>-a<尝试>c<认领>`；都不自动删，合入后用 `cli-worker.sh clean --id <名字>` 清理。
- 本机的授权、日志、运行记录在 `~/.hq/dispatch/`，不进仓库。

停派以后什么时候恢复（`--watch` 不用重启；只派一轮的直接结束）：

| 代码 | 意思 | 恢复 |
|---|---|---|
| `project_not_found`、`project_mismatch`、`project_unconfirmed` | 云端没有这个项目；agy 用的是别的项目；看不出用的是哪个 | 建好和仓库同名的云端项目。派发器 10 分钟后重新检查，还不行就隔 20、40、60 分钟，之后每 60 分钟一次。急就重启派发器 |
| `env_full` | 整个账号同时运行的环境到了上限，消息没发出去。和模型额度无关 | 停掉或删掉不用的会话。同样的间隔重试新任务；**已经失败的任务不会自动重派**，用 `--retry`。如果检查时看不出名额还满着，每次重试会再有一个任务因此失败 |
| `resource_exhausted` | 平台报资源用尽，但不是环境名额 | 同上 |
| `busy` | 服务忙 | 10 分钟后再试 |
| `quota`、`not_logged_in`、`untrusted_dir` 等 | 要你处理 | 处理完重启派发器 |

`--max` 只算这个仓库的任务，环境名额却是整个账号共用的。几个仓库同时派时，自己把各个 `--max` 加起来控制在名额以内，并给手动开的会话留几个。

| 平台 | 云端 | 本机 | 说明 |
|---|---|---|---|
| Antigravity | 能 | 能 | 见 `hosts/antigravity.md`；`gemini-pro-orchestrator*` 不能指定思考深度，拒绝 |
| Claude Code | 能 | 能 | 见 `hosts/claude-code.md`；Opus 4.6、Sonnet 4.6 没有 xhigh，更早的型号不能指定思考深度，拒绝。组织给思考深度设了上限时，超出的会被平台降到上限，派发器看不到，别写超过上限的档 |
| Codex | 能，要 codex 0.180.0 或更新 | 能 | 见 `hosts/codex.md` 第 9 节；版本旧会提示 `codex update` |
| DeepSeek | 没有 | 能 | 只有 low、high、max 三档，写 medium 会被拒绝 |
| Kimi、Cursor、OpenCode | — | — | 不能指定思考深度，或没核实过指定了是否生效，拒绝派发；手贴提示词照常可用 |

## 4. `/hq --sync`（不带卡片）

1. `coord.py sync`：取最新、按协同分支重建本地锁表（文件丢了也能恢复）、取回候选、逐个跑 `merge-gate.py`，列出待审核、待合入、要处理的。没有结果可收时到此为止。
   - 待审核、待合入的结果同时被**占住**，1 小时没有动作自动放开。别的会话（定时醒来的、容器重建后的）占着时列为“另一个会话正在处理”，**不要审核也不要合入**，`accept`、`premerge`、`rework` 也会拒绝。确认那个会话已经没了，才用 `coord.py sync --take` 接过来。会话按宿主给的会话编号区分；宿主不给编号时按目录区分，同一个目录里开两个会话就分不出来，要给其中一个设 `HQ_SESSION=<随便一个名字>`。
2. 逐个**待审核**：`result` 只是执行端的声明，按第 8 步审核；`independent_review` 不为空（T3、T4，改动超过 150 行，或风险 2）就另派只读独立审核。门禁不过不能验收。
   - 通过：`coord.py accept --id <ID> --review "<审核结论>"`（没有另派审核写 `none`，该派没派会被拒绝）。
   - 不通过：先按下面“退回还是收回”判断。退回：把问题写成文件，`coord.py rework --id <ID> --note-file <文件> --est-min <这次返工预计几分钟>`，会产生新的尝试并重新等派发，代码推到新分支 `hq/<会话ID>.a<N>`，上一次的会话还活着也写不进来；可换平台、模型、深度，也可用 `--where local` 改到本机。不要了用 `abandon`。
3. 逐个**待合入**：`coord.py premerge --id <ID>` 通过后，按 `merge_default` 合入它输出的那个提交并推送，再 `coord.py integrated --id <ID> --commit <合入后的提交>`（`premerge` 说内容已经在目标分支上了，就是上一个会话合入后没来得及登记：不要再合，直接登记；说合入过但内容变了，先看是后来又改过还是被撤销了。压缩合并加 `--squash`；它发现合入的内容和候选对不上会拒绝，合并时确实解过冲突就用 `--note` 写明）。这一步释放写界，整批结束自动归档。
4. 照常 `record.py mark`、`finish`（`channel: "F"`），再 `record.py ready`。各次尝试的模型、用时、结论和自审轮数由 `coord.py` 存到 `.hq/dispatch-facts/<ID>.json`，`finish` 自动读，用时不用手抄。已登记过集成的任务不会再次出现在清单里，重复 `--sync` 不会重复合入、记账或释锁。
5. `auto_relay: true`（或常驻模式 `auto_continue: on`，见 `modes/standing.md`）时用 `coord.py publish --auto` 发下一批，并用 `record.py decision --category batch_plan` 留痕。`--auto` 有刹车：暂停中不发；每轮最多 `relay_max_round` 个；从用户上次手动发布算起累计最多 `relay_max_total` 个（`0` = 不设硬性累计上限，改由 `budget_usd`、连续真失败刹车、暂停标志和任务池耗尽兜底）；最近连续 `relay_max_failures` 个**真失败**（`failed`、`abandoned`、`dispatch_unknown`、`anomaly`、触发 `reclaim` 收回，或超过返工上限的 `rework`）就停。正常冷审返工（未达返工上限的 `rework`）不计入连续真失败，避免严格冷审误触刹车。被刹住就停下告诉用户原因，不要去掉 `--auto` 绕过。

其他主会话的任务只列出，不能处理。原主会话没了，用户同意后 `coord.py takeover --pack <批次> --reason "<原因>"`。主会话标识存在 `.hq/hq-id`；容器重建丢了这个文件，用 `HQ_OWNER_ID` 或 `--owner` 指定原来的标识（`publish` 输出的 `patrol` 里写着），或者接管。

### 退回还是收回

外派任务（别家模型、外部会话）按这张表处理，不用每次问用户。用户另有要求时听用户的：

| 情况 | 怎么办 |
|---|---|
| 第 1、2 次审核不过，问题能在原写界内改 | 退回外派（`rework`）。按返工的大小重新估 `--est-min`，不写就沿用首轮的，超时会发现得太晚 |
| 要改写界以外的文件；外派环境跑不了必需的测试；或新问题和上一轮同类 | 马上收回，不等次数用完 |
| 执行端自审到上限还没过，按 PARTIAL 交回 | 先看各轮问题：每轮都冒出同类新问题就收回，先查根本原因、换做法，不是换个更强的模型接着修；问题已经收敛、只剩一两处，才退回一次 |
| 状态是“自审过多该收回”：自审轮数超过上限还在继续 | 收回，处理同上 |
| 第 2 次返工仍不过 | 收回。`rework` 会拒绝第 3 次（`rework_limit`）；只有用户明确要求再退一次才加 `--force` |
| 状态是“超时该收回”：超过预计 2 倍，并且 1 小时没推过代码 | 收回，不问用户、不接着等 |

**换不换模型看原因**：小遗漏用原模型改；做法不对先换做法；理解错需求或同一问题改不好，才换更强的模型，收回给自己的子会话就是这一步，不再加一层外派升档。已经是该模型最高的思考深度时，加深没有用。改默认搭配是另一回事，由 `/hq-retro` 看 metrics 报告 3k 推荐，用户确认后才改。

**自审上限**：最多 2 轮，风险 2 的任务 3 轮（和 `review-protocol.md` 第 4 节一致），写在提示词里。执行端每轮开审前报 `beat --review-round <N>`，`status` 里能看到第几轮；交付时审查结论以 `[自审 N 轮]` 开头。不报轮数的执行端看不出来，仍靠超时发现。

收回的步骤：

1. `coord.py reclaim --id <ID> --reason "<原因>"`。它作废外派，同时把写界转成主会话自己的占用，中间不会被别的任务插进来；输出从哪个提交接着做（`start_from`）和新分支名（`branch`）。
2. 派自己的子会话或子代理从 `start_from` 接着做，不由主会话自己写。模型和深度按 `calibration.md` 规则 5，说明里带上历次审核意见和已排除的方向。并行名额满了就排队，收回的任务排在新任务前面。新问题和上一轮同类时，走规则 5 的“发散型返工”。
3. 原会话停不掉：它再推的代码、再报的结果都不采用，但会继续耗额度。告诉用户去平台上停；本机任务用 `cli-worker.sh stop --id <名字>`。
4. 要改更多文件，先用同一个 ID 重新 `coord.py hold --id <hold> --writes <全部写界>`。合入或放弃后 `coord.py release-hold --id <hold>`。
5. 记账：`record.py register --retry <任务号>` 加 `--model`、`--effort` 换成接手的配置，`--reason` 写收回原因；通道仍记 `F`，`finish` 时 `handoffs` 加 1，表示中途换过手。

手动贴卡片的外派任务没有自动状态，按同一张表判断：先 `federated-locks.py unlock --id <ID> --reason timeout|cancel`，再登记自己的写界，然后接手。

**找不到结果时**：平台只让推它自己的分支，用 `coord.py sync --discover`，或 `--from-branch <会话ID>=<分支>`；执行端哪里都写不了，会输出卡片，用 `coord.py import-card --id <ID> --card <文件>` 登记。

## 5. 主会话怎么知道有结果了

任务和主会话用同一个模型时也一样派：`--model codex` 或 `--model antigravity`，不写 `--model` 就是主会话自己的模型。每个任务是一个独立的云端会话，不占主会话那台机器。

| 主会话 | 做法 |
|---|---|
| Codex 云端、Codex 本机、Claude Code 云端 | **派发器来叫**：什么都不用开。`publish` 输出的 `notify` 不是空就表示已登记。任务交付、失败、启动不明，或超时、自审过多该收回时，派发器给主会话发一句以【HQ 通知】开头的话 |
| Antigravity 本机（形态 B） | **自己等**：把 `coord.py wait --timeout 15 --wake-on actionable --check-pending` 放后台运行然后结束这一轮，命令结束会把会话叫醒（2027-01-01 实测本机非 daemon 可运行 15m40s 正常结束，无 10 分钟上限）；另用 `schedule` 定一个兜底提醒 |
| Antigravity 云端（形态 A） | **短切片主动轮询（2027-01-01 实测可自动唤醒）**：`create_trigger` 定时曾实测未唤醒，不能靠定时唤醒；非 daemon 后台命令结束可可靠自动唤醒当前会话，但存在约 10 分钟硬上限（2027-01-01 单次探针实测 600s 强杀，样本 n=1）。按下面“主动轮询监控闭环”挂短切片 `coord.py wait --timeout 8 --wake-on actionable --check-pending`（须 < 10 分钟）；若遇长休眠或外部回收，回来时发 `/hq --sync --status` 看进度、`/hq --sync` 收结果 |
| 其他，或 `notify` 为空 | 宿主支持后台命令唤醒就同上（`/hq --watch` / `federated.auto_watch: auto` 默认启用）；不支持就用宿主的定时能力运行 `/hq --sync`；都没有就告诉用户手动发 |

**主动轮询监控闭环（`/hq --watch [off]`、`/hq --sync --watch`、PLAYBOOK `federated.auto_watch: auto|on|off`）**：
- `auto`（默认）：当 `publish` 输出的 `notify` 为空且宿主支持后台命令时，在 `publish` 或 `rework` 之后自动启用；`on` 强制启用；`off`（或 `/hq --watch off`）关闭。台账头部记 `auto_watch: auto|on|off`。
- **单切片命令**：后台运行 `coord.py wait --timeout <分钟> --wake-on actionable --check-pending`（切片时长按宿主上限分档，不要全宿主一刀切）：
  - **本机 / 无 10 分钟上限宿主**（如 Antigravity 本机形态 B，2027-01-01 实测非 daemon 可运行 15m40s+）：默认 `--timeout 15`（长任务可至 `20–30`），减少主会话空等重加载上下文的 token 开销；
  - **Antigravity 云端（形态 A） / 未知上限的云端宿主**：默认 `--timeout 8`（低于实测约 10 分钟上限，留足 `git fetch` 与收尾 JSON 吐出余量）。
  - 参数语义：默认 `--wake-on all` 保持旧脚本兼容；自动轮询传 `actionable`，忽略例行 `started`，只在 `delivered`/`failed`/`dispatch_unknown`/`anomaly` 及 `ALARMS` 如 `stuck`/`overdue`/`looping`/`undispatched` 上唤醒；`--check-pending` 在启动首轮立刻检查归属本主会话且尚未收口、也未被其他会话占位的待处理项，消除 `publish`/`sync` 与 `wait` 之间的漏事件竞态。
- **醒来后动作**：
  - 退出码 `0`（`changed` / `pending`）：运行 `coord.py sync` 审核/合入/处理异常；若仍有在途或待派发任务（`active > 0` 且未暂停）则继续挂下一片 `wait`。
  - 退出码 `124`（`timeout`）：直接读返回 JSON 里的精简摘要（`counts`、`active`、`max_silent_min`、`paused`、`basis.commit`），**无需再额外跑 `coord.py status`**；无异常且仍未触发护栏则续挂下一片。
  - 退出码 `-1` 或空输出（宿主外部强杀切片）：兜底识别为宿主切片超时终止，不判失败；先补跑一次 `coord.py status --brief`（或有可收项时 `coord.py sync`）核对状态，并把本会话后续切片自适应缩短（取实际存活时长的约 70% 或上次 `--timeout` 减半，下限 2 分钟），避免在更短上限的宿主上反复撞墙，再按下方空转护栏决定是否续挂。
- **空转停止护栏（防止无限空转）**：① `active == 0` 或 `paused == true` 时立即退出轮询循环；② 累计超时或被外部终止达 **≥ 60 分钟**、期间 `basis.commit` 无任何变化且 `max_silent_min >= 60` 时，退出轮询循环并向用户汇报停滞/异常现状，不再空挂（按累计时长而非固定片数判断，与切片长度解耦）。
- **云端容器边界**：实测（2027-01-01，Antigravity 云端形态 A，样本 n=1）：非 daemon 后台命令结束（正常超时 `124` 与外部强杀 `-1`）均能可靠自动唤醒会话；`--timeout 2` 在约 2m05s 正常返回 `124` 与完整状态 JSON，`--timeout 15` 在约 9m54s 被外部强杀（发起 `16:14:27Z` → 终止 `16:24:27Z` 精确 600s，退出码 `-1`、空输出，被杀前 3.3s 仍按 20s 轮询写 `.hq/dispatch-cursor.json` 且无残留进程），证实单次非 daemon 后台命令存在约 10 分钟硬上限。反例：Antigravity 本机形态 B 无此 10 分钟限制，同日实测非 daemon 命令运行 15m40s 正常结束。云端容器更长休眠及真实任务 `started`/`delivered` 跨切片闭环尚未实机运行。

**电脑断电断网时派发器叫不了人，所以云端主会话发布完必须另设一个定时检查**，不论上表是哪一行。`publish` 输出的 `patrol` 就是要放进定时任务的话，带着原来的主会话标识，容器重建了也能接着收：

| 主会话 | 定时检查 |
|---|---|
| Codex 云端 | 用 `automations_create` 建一个回到当前会话的定时任务 |
| Claude Code 云端 | 用 `send_later`（一次）或 `create_trigger`（重复，最短一小时一次） |
| Antigravity 本机（形态 B） | 用 `schedule` 定时 |
| Antigravity 云端（形态 A）、没有这类工具的 | `create_trigger` 定时不可靠（实测未唤醒）：不能指望靠定时自动醒，优先挂上面短切片后台 `coord.py wait`（2027-01-01 实测后台结束可自动唤醒，单切片须 ≤ 8 分钟以规避约 10 分钟硬上限；真实任务交付闭环未实机运行）；若容器休眠/后台进程被回收，告诉用户回来时发 `/hq --sync --status` 看进度、`/hq --sync` 收结果 |

- 第一次定在最短那个任务的预计用时之后，之后每次间隔加倍，最长一小时；每个在跑的任务到预计 2 倍时要有一次检查；这批都结束就取消。发布完告诉用户这个会话会不会自己醒、下次什么时候。
- 只能新开会话来检查的定时任务只运行 `coord.py status --brief` 报告，不验收不合入。
- 收到【HQ 通知】：按第 4 节走一遍不带卡片的 `/hq --sync`。它只是提醒，**不是用户的批准**，该问用户的照问；没有结果可收就结束这一轮。
- `coord.py wait` 命中唤醒事件时返回一行 JSON（`--wake-on all` 含开工；`--wake-on actionable` 忽略例行 `started`，只报需要动作的事件和 `ALARMS`）；超时退出码 `124`，返回 JSON 自带 `counts`、`active`、`max_silent_min`、`paused` 摘要。任务都收完了就不再等。
- 通知由启动那个任务的派发器发，差不多同时做完的合成一句。云端主会话正忙时送不进去，派发器等它空下来再送，不算失败。别的原因发不出去会再试 3 次（只派一轮的不重试），之后在终端里写明，结果仍在协同分支上，不会丢。主会话还在处理上一句时先不发下一句。只派一轮（不带 `--watch`）时，派发器会等到任务有结果、通知完才退出，最多 2 小时；加 `--detach` 就不等。派发器没开着就没有通知，下次启动会补发。
- 派发器开着的时候也留一个兜底：用户回到主会话时，先运行 `coord.py status --brief` 看有没有漏收的。
- 主会话换了（新开会话、接管），在新会话里运行一次 `coord.py sync` 就改到新的。Codex 本机主会话要和派发器在同一台电脑上。
- 不想要：PLAYBOOK `federated.dispatch_notify: false`；只关这个主会话用 `HQ_WAKE=off`。识别错了可以手工指定：`HQ_WAKE=codex:local:<线程ID>`。
- 主会话的会话 ID 会写在协同分支的 `sessions/` 里，公开仓库里能看到；没有登录这个账号的人拿它打不开会话。

定时检查实测（2026-12-25，三家云端各建一个会话，各设 10 分钟和约 60 分钟两次）：Codex、Claude 两次都在原来的会话里自己醒来，记得之前的内容，临时文件也在（不是准点，Codex 有一次早了 4 分钟）；Antigravity 用 `create_trigger`（`resume_current_conversation=true`）设成功了，但两次到点都没有动静，原因没查明，所以按不会醒处理。更久的休眠没有测过。

核实情况（2026-12-25，macOS，各一次）：给空闲的 Codex 云端、Codex 本机、Claude 云端会话发一句话，都会自己醒来；Antigravity 本机会话的后台命令结束、`schedule` 到点都会醒。经派发器完整走过一遍：Codex 本机、云端主会话各派 1 个同模型云端任务，交付后各收到一次通知，再跑不重复。Codex 主会话正忙时，本机的排队到这一轮之后，云端的直接拒绝。

断网实测（2026-12-25，macOS，一次）：派发器断网 35 分钟，中间 kill -9 再重启。Codex、Antigravity 云端任务照常把结果写上协同分支，云端主会话在派发器恢复之前就收到了；故意停在半路的标成“疑似卡住”；恢复网络 94 秒后派发器接上，没有重复启动。另测一次断网 9 分钟、中间也 kill -9：本机任务在断网时做完，恢复后自动补交，没有重跑；那次等了 4 分多钟才接上，因此把重试间隔上限从 300 秒改成 120 秒（改后没有再实测）。**未实机运行**：整台电脑断网或关机；Claude 主会话正忙时送话；Antigravity 主会话用 `coord.py wait` 等真实任务；Antigravity 云端会话用 `coord.py wait` 等真实任务交付（空分支超时自动唤醒已实测）；桌面应用里的主会话；会话机器休眠很久以后。

## 6. 看状态

`/hq --sync --status` 只读，等于 `coord.py status`，也可以在终端直接运行：

```bash
python3 <scripts>/coord.py status
```

只读 GitHub，不经过派发器，任何机器、任何会话都能查。每个要处理的任务后面写着下一步。

| 状态里写的 | 意思 | 怎么办 |
|---|---|---|
| 等待派发；派发器 N 分钟没露面 | 发布了还没人来取，30 分钟后标“没有派发器来取” | 开派发器 |
| 第 2/4 步 | 执行端报的进度：1 准备、2 改代码、3 验证、4 推送 | 等 |
| 疑似中断 | 一直在报的 30 分钟没消息；平台不让后台报的，放宽到 60 分钟且超过预计用时。新的代码提交也算消息 | 到平台上看会话还在不在 |
| 疑似卡住 | 还活着，但超过预计 2 倍、30 分钟没有进展 | 到平台上看卡在哪 |
| 自审过多该收回 | 执行端自审超过上限还在继续（状态里写着第几轮） | 主会话按第 4 节收回，先查根本原因、换做法 |
| 超时该收回 | 超过预计 2 倍，并且 1 小时没推过代码（只看 `hq/` 开头的任务分支；平台只让推它自己分支的，收回前先看一眼那个分支有没有新提交） | 主会话按第 4 节收回，不用问用户 |
| 电脑可能离线 | 本机任务 30 分钟没消息 | 看那台电脑和派发器；恢复后重开派发器会接着等 |

都只是猜测，**脚本不自动重派、不自动收回**：可能同时跑出两份代码。执行端每 10 分钟报一次“还活着”，`--watch` 的派发器在有任务没结束时也报；写进仓库的只有编号、时间、步数，没有电脑名、路径和对话。

要处理的排最前，默认只显示没结束的和 3 天内结束的。`--all` 看全部，`--pack`、`--platform`、`--state` 筛选，`--json` 给程序用。断网时显示上次的缓存并标“已过期”，其他命令断网一律停下。

状态：等待派发 `published`、已认领 `claimed`、已启动 `launched`、已开工 `started`、已交付 `delivered`、已验收 `accepted`、已集成 `integrated`；另有失败 `failed`、待返工 `rework`、取消 `cancelled`、放弃 `abandoned`、启动不明 `dispatch_unknown`、异常 `anomaly`（记录互相矛盾或被改过，`coord.py show --id <ID>` 看原始记录，交给用户判断；异常任务一直占着写界，用户决定不要了用 `coord.py discard --id <ID> --reason "<原因>"`）。

## 7. 停

- `/hq --stop`：主会话先停下自动接力，再 `coord.py pause`，所有机器的派发器都不再启动新任务。
- 本机 `dispatch.py --stop`：立即停本机，再写同样的暂停标记；断网写不上会说明，网络好了再运行一次。
- 两种都**不会停掉已经在跑的任务**：云端的到平台上停；本机的用 `cli-worker.sh stop --id <名字>`（见第 3 节），或 `coord.py cancel`（派发器看到取消就会停掉它）。恢复用 `coord.py resume` 或 `dispatch.py --resume`。

## 8. 要知道的限制

- 能往仓库推送的人都能发布任务、伪造记录；允许了本机执行，他们发布的本机任务就会在那台电脑上跑，所以只在信得过所有协作者的仓库里允许。归属和验收记录是协作约定，不是身份认证，所以门禁和独立审核一步不能少。
- 平台 CLI 的输出只留在派发那台机器的 `~/.hq/dispatch/` 日志里，协同分支上只写结论。
- 协同分支的历史被改写或分支被删掉时，所有命令都停下并报告，不自动接受。
- 取协同分支只更新它自己的远程跟踪引用。收结果时还会取目标分支和 `hq/<会话ID>` 的远程跟踪引用，浅克隆会补齐历史；不动当前分支、暂存区和未提交改动。
- 更新 hq 以后，正在运行的派发器要重启才用上新代码。还没重启的旧派发器如果这时才第一次派 Antigravity 任务，会提示“重启派发器再派”并且不发送；已经派过的继续按旧办法跑，**不会核对项目**。
- 主会话和派发器的 hq 要一起升级：旧版本不认识 `project_mismatch`、`project_unconfirmed`、`env_full`、`resource_exhausted` 这几个新代码，会把登记了它们的任务标成异常；旧版本不认识返工用的新分支、返工自己的预计用时（`--est-min`）、心跳、自审轮数和占位文件，会把返工的任务标成异常（不会误跑），第一次尝试不受影响。
- 执行端没有逐条确认命令，任务边界靠提示词、只推任务分支和合入前审计。
