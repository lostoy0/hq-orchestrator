# 任务包自动派发和回收（协同分支）

`/hq --pack --publish` 把任务包写进仓库的协同分支，本机的派发器去启动云端会话，执行端把结果写回协同分支，HQ 用 `/hq --sync` 收。不用再贴提示词和卡片；手贴的老办法照常可用，两种可以混用。为什么这样设计见插件仓库的 `docs/design-dispatch.md`。

## 1. 谁做什么

| 角色 | 在哪 | 命令 |
|---|---|---|
| HQ 主会话 | 云端或本机 | `<scripts>/coord.py`（发布、同步、等待、验收、返工、取消、接管、暂停） |
| 派发器 | 用户本机终端 | `<scripts>/dispatch.py`（认领、启动云端会话、确认开工；不用大模型） |
| 执行端 | 平台云端 | 只推 `hq/<会话ID>`，用随任务发下去的登记工具写开工标记和结果 |

协同分支固定为 `hq/dispatch`，是一条不含项目代码的独立历史，永不合入别的分支。要换名字，写 PLAYBOOK `federated.dispatch_branch`，主会话和派发器读同一处；输出里都会显示用的是哪个分支、哪个提交、什么时候取的。

## 2. `/hq --pack [N] --publish`

选任务、打分、选档、写任务说明与 `federated-sessions.md` 第 0 节完全一样，N 的默认规则也一样。不同的是：

1. 先运行 `coord.py status --brief`，把在途任务和待验收结果念给用户一两行。有结果待收只提示，不顺带合入。
2. 写计划 JSON（格式同 `check-plan`；每批可加 `platform`，必须在本机跑的加 `"local": true`），先过 `check-plan`。**不跑** `render-prompt` 和 `render-cards`，提示词由发布命令生成。
3. `coord.py publish --plan <计划.json>`。会话 ID 是 `<批次号>-<计划里的 id>`，全仓库唯一。它会拒绝：和任何未结束任务、任何主会话占用的写界重叠；同一任务重复发布；基线没推到远端；任务说明里有密钥；模型没有所写的思考深度（不替你降档）；和 `--push direct` 同用。
4. 仓库是公开的，输出第一条警告就会说：任务说明和结果任何人都能看到。照原样转告用户。
5. 告诉用户在本机运行 `/hq --dispatch`，或已在跑 `--watch` 就不用管。
6. 照常 `record.py register`，任务 ID 用会话 ID。

上一批没结束也能再发一批。主会话自己要动手做的任务，开工前 `coord.py hold --id <ID> --writes <写界>`，做完 `release-hold`，别的主会话就不会发冲突的任务；本地锁表里手工登记的锁和预留，发布时会自动带上。

## 3. `/hq --dispatch`（在用户本机）

`/hq --dispatch …` 只是入口：把参数原样交给 `dispatch.py`，不做编排。首次在一个仓库使用，要用户本人在终端里运行它打印的授权命令并输入 yes；**不要替用户确认**。常驻最好让用户直接在终端开：

```bash
python3 <scripts>/dispatch.py --dry-run
```

```bash
python3 <scripts>/dispatch.py --watch --only antigravity
```

`--once`（默认）派一轮就退出；`--status`、`--stop`、`--resume` 看情况、停、恢复。筛选用 `--only`、`--pack`、`--task`，上限用 `--max`、`--max-platform`、`--limit`。全部参数见脚本开头的说明。

- 上限默认整个仓库同时 3 个，按协同分支上所有机器的在途任务算。
- 启动失败或不明都不自动重派。先到平台上看有没有会话在跑，再 `--retry <会话ID>`，或让 HQ 返工、取消。
- Antigravity 的任务会一直连到交付（最多 2 小时），`--once` 也因此等到交付才退出，等的时候不再认领新任务；加 `--detach` 则开工就断开。任务开工后很久没动静（状态里写“已超过预计用时 2 倍”），多半是断开后云端停住了：在本机 `agy --remote-agent` 里用 `/resume` 打开那个会话，它会接着跑。
- 没有云端通道的平台标 `no_cloud_channel`，不会改到本机跑。只有任务标了必须本地、又带 `--allow-local`，才走 `cli-worker.sh`，并看 `resources.sh` 有没有空位。
- 本机的授权、日志、运行记录在 `~/.hq/dispatch/`，不进仓库。

| 平台 | 云端通道 |
|---|---|
| Antigravity | 有，见 `hosts/antigravity.md` |
| Claude Code | 有，见 `hosts/claude-code.md` |
| Codex、Kimi、OpenCode、Cursor、DeepSeek | 没有或没适配，标 `no_cloud_channel` |

## 4. `/hq --sync`（不带卡片）

1. `coord.py sync`：取最新、按协同分支重建本地锁表（文件丢了也能恢复）、取回候选、逐个跑 `merge-gate.py`，列出待审核、待合入、要处理的。没有结果可收时到此为止。
2. 逐个**待审核**：`result` 只是执行端的声明，按第 8 步审核；`independent_review` 不为空就另派只读独立审核。门禁不过不能验收。
   - 通过：`coord.py accept --id <ID> --review "<审核结论>"`（没有另派审核写 `none`，该派没派会被拒绝）。
   - 不通过：把问题写成文件，`coord.py rework --id <ID> --note-file <文件>`，会产生新的尝试并重新等派发；可换平台、模型、深度。不要了用 `abandon`。
3. 逐个**待合入**：`coord.py premerge --id <ID>` 通过后，按 `merge_default` 合入它输出的那个提交并推送，再 `coord.py integrated --id <ID> --commit <合入后的提交>`（压缩合并加 `--squash`；它发现合入的内容和候选对不上会拒绝，合并时确实解过冲突就用 `--note` 写明）。这一步释放写界，整批结束自动归档。
4. 照常 `record.py mark`、`finish`（`channel: "F"`），再 `record.py ready`。已登记过集成的任务不会再次出现在清单里，重复 `--sync` 不会重复合入、记账或释锁。
5. `auto_relay: true` 时用 `coord.py publish --auto` 发下一批。`--auto` 有刹车：暂停中不发；每轮最多 `relay_max_round` 个；从用户上次手动发布算起累计最多 `relay_max_total` 个；最近连续 `relay_max_failures` 个失败或返工就停。被刹住就停下告诉用户原因，不要去掉 `--auto` 绕过。

其他主会话的任务只列出，不能处理。原主会话没了，用户同意后 `coord.py takeover --pack <批次> --reason "<原因>"`。主会话标识存在 `.hq/hq-id`；容器重建丢了这个文件，用 `HQ_OWNER_ID` 或 `--owner` 指定原来的标识，或者接管。

**找不到结果时**：平台只让推它自己的分支，用 `coord.py sync --discover`，或 `--from-branch <会话ID>=<分支>`；执行端哪里都写不了，会输出卡片，用 `coord.py import-card --id <ID> --card <文件>` 登记。

## 5. `/hq --sync --watch`

`coord.py wait --timeout <分钟>` 会一直等到有新的开工、交付或失败，返回一行 JSON（超时退出码 124）。

- 宿主支持“后台命令结束后唤醒会话”：后台运行它，醒来后按第 4 节处理，再起下一次等待。
- 不支持：用宿主的定时能力，到点运行一次 `/hq --sync`。
- 都没有：告诉用户手动发 `/hq --sync`。

Claude Code 云端会话和 Antigravity 云端会话能不能被后台命令唤醒、容器休眠后怎样，都**未实机运行**。第一次用时先短等一次（`--timeout 1`）看会不会醒，不醒就退到下一种。

## 6. 看状态

`/hq --sync --status` 只读，等于 `coord.py status`，也可以在终端直接运行：

```bash
python3 <scripts>/coord.py status
```

要处理的排最前，默认只显示没结束的和 3 天内结束的。`--all` 看全部，`--pack`、`--platform`、`--state` 筛选，`--json` 给程序用。断网时显示上次的缓存并标“已过期”，其他命令断网一律停下。

状态：已发布 `published`、已认领 `claimed`、已启动 `launched`、已开工 `started`、已交付 `delivered`、已验收 `accepted`、已集成 `integrated`；另有失败 `failed`、待返工 `rework`、取消 `cancelled`、放弃 `abandoned`、启动不明 `dispatch_unknown`、异常 `anomaly`（记录互相矛盾或被改过，`coord.py show --id <ID>` 看原始记录，交给用户判断；异常任务一直占着写界，用户决定不要了用 `coord.py discard --id <ID> --reason "<原因>"`）。

## 7. 停

- `/hq --stop`：主会话先停下自动接力，再 `coord.py pause`，所有机器的派发器都不再启动新任务。
- 本机 `dispatch.py --stop`：立即停本机，再写同样的暂停标记；断网写不上会说明，网络好了再运行一次。
- 两种都**不会停掉已经在云端跑的任务**，要停得到平台上停。恢复用 `coord.py resume` 或 `dispatch.py --resume`。

## 8. 要知道的限制

- 能往仓库推送的人都能发布任务、伪造记录。归属和验收记录是协作约定，不是身份认证，所以门禁和独立审核一步不能少。
- 平台 CLI 的输出只留在派发那台机器的 `~/.hq/dispatch/` 日志里，协同分支上只写结论。
- 协同分支的历史被改写或分支被删掉时，所有命令都停下并报告，不自动接受。
- 取协同分支只更新它自己的远程跟踪引用。收结果时还会取目标分支和 `hq/<会话ID>` 的远程跟踪引用，浅克隆会补齐历史；不动当前分支、暂存区和未提交改动。
- 执行端在云端没有逐条确认命令，任务边界靠提示词、只推任务分支和合入前审计。
