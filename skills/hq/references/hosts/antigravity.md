# 宿主适配：Antigravity（CLI `agy` / App）

## 1. 概述与适用版本

- 适用：Google Antigravity 作为 hq 的**原生宿主**（命令行 `agy`，或 Antigravity App）。Antigravity 取代了 Gemini CLI（Gemini CLI 改按旧版处理，见 `gemini.md`）。
- 核实状态（2026-12-05）：**只读了官方文档**（antigravity.google/docs 的 subagents、skills、customization-discovery、cli/headless、cli/reference、permissions、sandbox、build-plugins、cli/gcli-migration 等页面，以及服务条款），**没有安装、没有实机运行**。
- 条款：允许 headless 运行，允许被其他 harness 当工具或子代理调用（W 通道就是这种用法）；禁止把 Antigravity 的登录凭据或额度拿到第三方软件里用、禁止当原始模型代理。hq 只调用 `agy` 命令，不读它的凭据。
- **技能发现**（只扫一层：`skills/<名字>/SKILL.md`）：
  - 用户级：`~/.gemini/config/skills/`（App 和 CLI 共用，推荐装这里）；
  - CLI 另读 `~/.gemini/antigravity-cli/skills/`、`~/.gemini/skills/`（App 不读；CLI 里这两个优先级最高）；
  - 项目级：`.agents/skills/`（也读上层目录直到仓库根）；
  - 插件：`~/.gemini/config/plugins/<插件>/skills/`。
  - Gemini CLI 的项目级 `.gemini/skills/` **不再读**。
  - 每个技能自动变成同名斜杠命令（`/hq`、`/hq-retro` 等）；新增技能后 `/skills reload` 或开新对话。
- **识别特征**：系统提示表明是 Antigravity；工具列表里有 `invoke_subagent`、`define_subagent`；或存在 `~/.gemini/antigravity-cli/`。（`~/.gemini/` 本身 Gemini CLI 也用，不能单独作为依据。）

## 2. 能力表

| 能力 | 怎么做 | 不支持时的降级 |
|---|---|---|
| spawn_worker | A：`invoke_subagent` 调用 `hq-t0`…`hq-t4`（按档位），参数给角色和完整任务说明；工作区选 `branch`（独立 git worktree，改代码的任务用它）或 `inherit`（与主会话同一工作区，只读任务）。子代理**异步后台运行**，可同时派多个。首次运行先确认 `hq-t*` 存在（`/agents`），不存在时用 `define_subagent` 临时定义或用内置子代理（档位不生效，`flags` 记 `tier:not-applied`）。W：`cli-worker.sh start --cli agy --model <m> --effort <e> ...`（宿主自己的 CLI，不需 `worker_clis` 授权） | W 通道或降级模式（见 `generic.md`） |
| monitor | 子代理完成后给父代理发结果消息，状态在子代理面板（运行 / 空闲 / 已终止）；W 用 `cli-worker.sh status` / `list` | — |
| message_worker | 向子代理的会话 ID 发消息（`send_message`）；空闲的子代理收到消息会带着原上下文继续 | — |
| stop_worker | 父代理可以中断或终止子代理；用户在面板点 Stop Subagent（CLI 按 k）。W：`cli-worker.sh stop` | 等它结束，不合并其结果 |
| worker_usage | 子代理：文档未给出用量读取方式，填 null。W：`cli-worker.sh usage`（读 stream-json 最后的 `result.usage`） | null，不估算 |
| schedule_checkin | 不需要：子代理完成会主动回报 | — |
| remote_workers | 不支持（本适配不涉及云端） | — |
| local_machine | 不适用：在本地运行 | — |
| concurrency_limit | 文档未写上限（嵌套最多 10 层）；按 `resources.sh` 槽位控制 | — |

### 隔离

- 改代码的任务用 `workspace: branch`（独立 worktree，子代理被终止时自动清理）；合并前主会话照常审核（第 8 步）。拿不准子代理的 worktree 分支名时，在任务说明里要求它在交付的 `BRANCH` 里写明。
- 子代理继承主会话的命令前缀放行规则、文件读写范围和沙箱设置；需要审批的操作会冒泡到主界面。

## 3. 档位映射

子代理模板的 `model` 只能写 `inherit`、`flash`、`pro`，**没有思考深度字段**。默认：

| 档位 | 子代理（A） | W 通道（`--cli agy`） | 说明 |
|---|---|---|---|
| T0 | hq-t0：`flash` | flash 档模型，`--effort low` | |
| T1 | hq-t1：`flash` | flash 档模型，`--effort medium` | |
| T2 | hq-t2：`flash` | flash 档模型，`--effort high` | |
| T3 | hq-t3：`pro` | pro 档模型，`--effort high` | |
| T4 | hq-t4：`pro` | pro 档模型，`--effort xhigh` | `max` 只在用户要求时用（`SKILL.md` 红线 7） |

- 具体模型名以本机 `agy models` 列出的为准，不要凭记忆填；`--effort` 可选 `low|medium|high|xhigh|max`，模型不支持某档时 `agy` 报错退出。
- **要逐任务生效的思考深度走 W**：A 通道 T0–T2 都是 flash、T3–T4 都是 pro，差别只在任务说明。复盘看到 T3/T4 一次通过率没有差别时，把 T3 或 T4 改走 W 并设不同的 `--effort`。
- 模板模型用 `install.sh --host antigravity --with-agents --model-map 'T0=flash,…,T4=pro'` 改。
- **成本系数**（`calibration.md` 规则 9）：订阅额度计费按 `low`；用 Gemini API 密钥按量计费时可在 PLAYBOOK 写 `cost_weight: high`。
- task 记录：`host` 记 `antigravity`；A 任务 `channel` 记 `A`，`model` 记 `flash` / `pro`（`inherit` 时记 `inherit:<主会话模型>`）；W 任务 `channel` 记 `W`，`model` 记 `agy:<模型名>`，`effort` 照实记。
- 首次运行把最终映射写进 PLAYBOOK“选档偏好”（注明宿主 antigravity）。

## 4. 安装与调用

- **插件**（推荐，带全部技能和斜杠命令）：`agy plugin install https://github.com/lostoy0/hq-orchestrator`（仓库根有 `.antigravity-plugin/plugin.json`）；装好后 `agy plugin list` 确认。子代理模板不在插件里，用下一条单独装。
- **install.sh**：`./install.sh --host antigravity --with-agents`，技能装到 `~/.gemini/config/skills/`（`--scope project` 时为 `<项目>/.agents/skills/`），子代理模板装到 `~/.gemini/config/agents/`（项目级 `.agents/agents/`）。
- 两种都装时同名技能会重复，建议只留一种。
- 以前装过 Gemini CLI 扩展的：`agy plugin import gemini` 可以转换，但建议直接装上面的插件（版本更新）。
- **登录**：`agy` 的 headless（`-p`）用已缓存的登录，先交互运行一次 `agy` 登录；或在 `~/.gemini/antigravity-cli/settings.json` 设 `"modelProvider": "gemini"` 并导出 `GEMINI_API_KEY`（只设变量不生效）。未登录时报 `authentication required` 退出。
- 二进制默认在 `~/.local/bin/agy`，可能不在 PATH；W 通道会依次找 PATH、`HQ_AGY_BIN`、`~/.local/bin/agy`。
- 首次运行：
  1. `/skills` 确认 `hq` 已加载；
  2. `/agents` 确认 `hq-t0…hq-t4` 存在、模型正确；
  3. 每档派一个只回复 OK 的小任务；W 跑一次 `cli-worker.sh start --cli agy --sandbox read-only …`；
  4. 把映射写进 `.hq/PLAYBOOK.md`。
- 脚本路径：先读 `~/.hq/skill-path`（install.sh 写入）；插件安装时在 `~/.gemini/config/plugins/hq-orchestrator/skills/hq/`（`SKILL.md` 第 1 步的 find 已包含）。

## 5. 已知限制与待核实项

1. **只读过文档、没有实机运行**。
2. 待核实：`invoke_subagent` 的参数名（角色、提示词、工作区）以实际工具说明为准；`branch` 工作区的分支名怎么取得。
3. 待核实：子代理的用量读取方式（暂填 null）；W 的 `result.usage.input_tokens` 是否包含 `cache_read_tokens`（后端按包含处理）。
4. headless 遇到需要审批的操作是**软拒绝**：跳过那一步、继续运行、退出码 0，只在 stderr 提示。所以退出码 0 不代表做完，照常看交付段和验证证据。
5. W 的 `--mode auto`（workspace-write 映射）比 workspace-write 宽：沙箱外的命令由模型自动评估，安全可逆的直接放行。企业或商务账号没有 auto，会退回 default，命令被软拒绝（跑不了测试），交付的 VERIFY 会缺证据。
6. 终端沙箱里的命令默认**不联网**；网页读取（`read_url`）默认要询问，headless 下等于被拒。联网调研类任务要先放行域名（见第 6 节）。
7. 子代理模板不写 `tools`：文档说写错工具名可能让子代理挂起。

## 6. 能力缺口补救

协议见 `../blockers.md`。Antigravity 在用户电脑上运行，没有“用户电脑”类缺口。以下按官方文档写，**未实机核实**。

| 抽象能力 | Antigravity |
|---|---|
| request_env_change | 无自助审批工具。网络：终端沙箱默认不联网，`read_url` 放行的域名会加进沙箱出站白名单。请用户在 `~/.gemini/antigravity-cli/settings.json` 的 `permissions.allow` 加 `read_url(<域名>)`（只放行需要的域名，不建议 `read_url(*)`），或交互会话里 `/permissions` 添加；需要访问工作区外目录时 `--add-dir <路径>`。网络本身不通请用户检查代理；或 handoff_local_session |
| request_credential | 无表单。`agy` 自己的鉴权见第 4 节“登录”。任务要用的密钥请用户设成环境变量或写进不提交的 `.env`，不贴进聊天 |
| attach_local_machine | 不需要：已在本机 |
| handoff_local_session | 按 `../handoff-template.md` 生成，交给本机有已登录浏览器的会话（Antigravity 的浏览器子代理也能用，但打开页面要 `execute_url` 放行） |
| request_purchase | 只说明，不代买（额度用完时 `/usage` 查看，买不买由用户决定） |

**权限被拒时**：告诉用户怎么放行，推荐第二种（只放行这一类）：
1. 换权限预设（`/permissions` 或启动参数 `--mode`：`plan` 只读 / `accept-edits` 自动批准编辑 / `auto` 自动评估；`--dangerously-skip-permissions` 不建议）；
2. 在 `~/.gemini/antigravity-cli/settings.json` 的 `permissions.allow` 加规则，写法 `动作(目标)`，如 `command(git)`、`command(regex:npm run (build|lint|test))`、`write_file(/abs/path)`、`read_url(example.com)`。优先级 Deny > Ask > Allow：被 deny 或 ask 规则挡住的，要先删掉那条。
headless（W 通道）不能弹询问，需要审批的操作被软拒绝：要提前用 allow 规则放行，或在本地另开交互会话执行。
