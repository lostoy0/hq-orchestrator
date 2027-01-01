# 交接提示词模板（本地任务交接 & 新 HQ 司令部接班）

本文件包含两套模板：
1. **本地任务交接（`handoff_local_session`）**：把云端做不了的本机专属任务交给用户本地会话执行；
2. **新 HQ 司令部接班（`/hq --handoff`）**：在主会话上下文接近上限、或单会话子 Agent 接近生命周期上限（如 Antigravity 20 上限）时，将 100% 联邦规约、活跃外部锁与待办 DAG 无损交给新 HQ 会话。

## 1. 本地任务交接提示词模板（`handoff_local_session`）

当前会话做不了、需要在用户自己电脑上的本地会话里做的事（已登录的浏览器、1Password、SSH、Stage 运维、Xcode/iOS/Android/Windows/HarmonyOS 真机、反爬或前端渲染的页面、只读观察某个后台、本地文件），用这份模板生成交接提示词（handoff_local_session，见 `blockers.md`）。

- 主会话把填好的提示词写进 `.hq/handoff-<任务id>.md`，并在汇报里原样给出（用户要复制到本地会话里）。
- 本地会话看不到本会话的任何上下文：每一项都写全，不写“如前所述”。
- 不写宿主专有的工具名，本地会话可能是任何一种宿主。
- 提示词里不写密钥、密码、用户的个人信息；需要登录的，写“使用你本机已登录的账号”。
- 常驻模式：待办池记一条 `needs_local`（标题、交接文件路径、分支）。用户回来说“继续”后，先拉取该分支并按第 8 步审核本地改动，再继续依赖它的任务。

```
# 本地任务交接：<一句话标题>

你是在我本地电脑上运行的会话。另一个会话（云端/本地，<run_id>）在做 <总目标>，有一部分需要在这台电脑上做，原因：<缺什么能力，如“需要已登录的浏览器打开前端渲染页面”>。请按下面执行，做完推送回同一分支。

## 1. 仓库与分支
- 仓库：<git 远程地址>
- 分支：<hq/<id>>（基于 <基线分支>@<sha>）
- 拉取：
  git fetch origin <hq/<id>> && git checkout <hq/<id>>    # 已有本地仓库时
  git clone <远程地址> && cd <目录> && git checkout <hq/<id>>   # 没有时

## 2. 先读这些
- <文件路径>：<为什么读、读哪一节>
- <台账或上游产物中与本任务相关的部分，摘录写在这里，不要让本地会话去读 .hq/（它不在仓库里）>

## 3. 任务清单（按优先级，做完一项提交一次）
1. [P0] <任务>：<要产出什么、写到哪个文件、验收标准>
2. [P1] <任务>：...
时间不够时按优先级做，做不完的写进最后的总结。

## 4. 红线（必须遵守）
- **购买**：遇到要付费、开通权益、充值、升级套餐才能继续时，停下，告诉用户：买什么（具体产品和档位）、为什么需要、价格（标来源）、不买的替代办法和代价。等用户决定。**你自己绝不点购买、不填写支付信息、不确认订单。**
- **账号**：只用用户本机已登录的账号；不注册新账号、不改账号设置、不发消息、不提交表单、不点任何会产生对外效果的按钮（<如“打招呼”“发布职位”“投递”>）。只读观察。
- **个人信息**：页面上的个人信息（姓名、电话、简历、头像、聊天内容）不记录、不截图保存原样；需要举例时写成脱敏的示意（“候选人 A，3 年经验”）。
- **反爬与条款**：不绕过验证码、登录墙、付费墙、频率限制；不批量抓取；遇到验证码或风控提示就停，记下来交给用户。遵守网站条款。
- **被拒绝的操作**：被权限检查拒绝的不重试、不换办法绕过，写进总结。
- **范围**：只改 <允许修改的文件>；不改其他文件，不改其他分支，不强推，不开 PR。
- <其他本项目的红线>

## 5. 要更新的文件与检查
- 产出写进：<文件路径>（格式：<模板或已有结构>；每条事实写来源：页面名、访问日期、怎么看到的）
- 检查命令：<如 python3 skills/hq/scripts/doc-check.py research docs/research/competitors.md>，全部通过再提交。

## 6. 提交与推送
- 每完成一项提交一次，提交信息以 "[<hq/<id>>] " 开头。
- 做完推送到同一分支：git push origin <hq/<id>>
- 推送被拒（远程有新提交）：git fetch origin <hq/<id>> && git merge --no-edit FETCH_HEAD，解决冲突后再推。**不要强推，不要 rebase 别人的提交。**

## 7. 最后的总结（最后一条消息按这个格式）
## 本地交接结果
STATUS: DONE | PARTIAL | NEEDS_INPUT
BRANCH: <hq/<id>> @ <commit sha>
DONE: <完成的任务编号和一句话结果>
NOT_DONE: <没做完的和原因>
EVIDENCE: <怎么验证的：检查命令输出末尾、观察了哪些页面>
PURCHASE: <遇到的付费点：买什么、价格、为什么；没有写 none>
QUESTIONS: <需要用户决定的事；没有写 none>

## 8. 做完之后
推送后，告诉用户：“已推送到 <hq/<id>>，回到原会话说‘继续’”。原会话会拉取并审核你的改动后继续。
```

---

## 2. 新 HQ 司令部接班提示词模板（`/hq --handoff`）

执行 `/hq --handoff`（或说“生成接班提示词”“司令部交接”）时，主会话先运行 `python3 <scripts>/federated-locks.py status --file <锁表> --markdown` 获取最新活跃外部锁，然后按下面模板更新 `federated.handoff_file`（默认 `.hq/handoff-hq.md`，也可指向项目自有交接手册如 `01-orchestrator-handoff.md`），并在回复中原样给出以下一键接班提示词，让新 HQ 零信息损失接班：

```
# HQ 司令部接班：继续统筹 <总目标>

你是接班的新 HQ 司令部主会话（常驻联邦模式）。请先读取以下文件恢复完整规约与状态，再立即进入常驻待命（不要重复派发已上锁的外部任务）：

## 1. 必读规约与状态文件
- HQ 技能入口：<skill_path>（如 ~/.agents/skills/hq/SKILL.md 或 .claude/skills/hq/SKILL.md）
- 联邦多会话协议：<hq 目录>/references/federated-sessions.md
- 当前宿主文档：<hq 目录>/references/hosts/<host>.md
- 项目配置与经验：.hq/PLAYBOOK.md（含 `federated:` 区块）
- 实时台账与看板：.hq/LEDGER.md（及项目看板如 BOARD.md，如有）
- 全局写锁表：<federated.lock_file，如 .hq/federated-locks.json>
- 交接手册：<federated.handoff_file>

## 2. 必须 100% 继承的联邦与宿主规约
- federated_mode: <true | false>
- auto_continue: <on | off>（常驻连续推进标记；与 `.hq/LEDGER.md` 头部保持一致）
- auto_watch: <auto | on | off>（无被动通知宿主是否自动挂 `coord.py wait --timeout <分钟> --wake-on actionable --check-pending`（本机默认 15、云端默认 8）短切片轮询）
- auto_relay: <true | false>（true = 收到【HQ 同步汇报卡片】审计释锁后不等追问，自动输出下一批成对启动包）
- push_policy: <direct | branch>
- 宿主形态与并发策略：<如 Antigravity 远程云端容器 2 vCPU / 7.8 GiB；纯代码 5–6 路，重构建/Docker 4–5 路；Docker 集成测试用 flock 串行，严禁 docker volume prune；A 通道默认 Model: "inherit"；预留独立只读审查员槽位，单会话接近 20 上限前再次 /hq --handoff>
- HQ 独占文件（严禁外部会话触碰）：<hq_exclusive_files 列表>
- 公共收敛文件（任一时刻最多归属 1 个会话）：<convergent_files 列表>
- 成对下发规约：每次输出外部会话启动提示词时，必须同步在下方配好可直接 1 秒复制的【HQ 开工报备】（单项版 + 多批组合版）
- 三张卡片自动响应：收到【HQ 开工报备】→ 落锁不打断在跑子 Agent；收到【HQ 同步汇报卡片】→ git fetch + 合并前 federated-locks.py audit 零越界审计（分支模式 --target/--candidate，直推模式 --range；审计通过前不 merge、不 pull）+ 按 SKILL.md 第 8 步审核后合入 + 释锁 + 自动接力；收到【HQ 释放锁报备】→ 释锁并回流队列

## 3. 当前活跃外部锁快照（接班后请以锁表文件为准）
<粘贴 `federated-locks.py status --file <锁表> --markdown` 输出；无活跃锁写“无”>

## 4. 进行中的本地/容器内状态与待办接力
- 基线仓库与分支：<remote> / <branch>@<sha>
- 上一任 HQ 已完成与最新决策：<不超过 10 行要点>
- 本机专属线（needs_local，勿派云端容器）：<列出或写“无”>
- 下一批可立即打包/解锁的 DAG 任务：<列出任务 ID、依赖与推荐写界>

## 5. 接班后的第一步动作
1. 执行 `git fetch && git status` 与 `python3 <scripts>/federated-locks.py status --file <锁表>` 核对最新远端提交与锁表；
2. 用简短状态表回报已接管的活跃外部锁与下一批可开槽位；
3. 保持 `/hq --stay --fed` 常驻待命，等待【HQ 开工报备】、【HQ 同步汇报卡片】、【HQ 释放锁报备】或新指令。
```
