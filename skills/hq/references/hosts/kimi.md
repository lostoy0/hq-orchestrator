# 辅助执行者：Kimi（Moonshot）

## 1. 概述与核实状态

Kimi 在 hq 里**不是宿主**，而是**辅助执行者**：主宿主（运行 hq 的宿主，如 Claude Code、Codex）按 `calibration.md` 规则 10 把需求明确的 T0–T2 任务（用户把 `max_tier` 设成 T3、T4 时含到该档）交给它，经 W 通道（`scripts/cli-worker.sh`）在独立 worktree 里执行，产出由主宿主审核。

核实状态（2026-12-08）：
- **路径一（原生 Kimi Code CLI）已实机核实 CLI 行为**（kimi 2.7.3，macOS）：打印模式、`stream-json` 输出、用量来源、权限行为都实跑过，用的是 CLI 里配置的 DeepSeek 模型。Kimi 自家模型在实测账号上返回 403 `provider.auth_error`（“Your current subscription does not have access to Kimi Code”），**模型本身未跑通**，需要有 Kimi Code 订阅的账号再确认一次。
- **路径二（经 claude CLI）只按公开资料整理，未实机运行**：接口地址、模型名、计费口径都标“待核实”。

三条接入路径：

| 路径 | `--cli` | 做法 | 状态 |
|---|---|---|---|
| **一：原生 Kimi Code CLI** | `kimi` | `kimi -m <模型> --output-format stream-json -p "<简报>"`；用 `kimi login` 登录的账号（需要 Kimi Code 订阅） | CLI 已核实；Kimi 模型待有订阅的账号确认 |
| 二：claude CLI 接 Kimi 的 Anthropic 兼容接口 | `claude` | `env_file` 里设 `ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN`，`--model` 填 Kimi 模型名 | claude 后端参数已核实；Kimi 端点待核实 |
| 三：OpenCode 的 Moonshot 提供方 | `opencode` | `--model <provider>/<model>`，密钥按 OpenCode 的提供方配置 | 未实机 |

怎么选：有 Kimi Code 订阅、任务不需要只读或文件沙箱时用路径一（配置最少，不用密钥文件）；只有 Moonshot API Key（按量计费），或需要 claude CLI 的 `acceptEdits`/`plan` 权限档位时用路径二。

**路径一的限制（实测加官方文档）**：
- **没有沙箱**：`-p` 不能和 `--yolo`、`--auto`、`--plan` 同用，打印模式一律按 `auto`（Never Ask）放行全部文件和命令，实测能提交 git、能联网、能写工作区以外的文件；只有 `~/.kimi-code/config.toml` 里 `[[permission.rules]]` 的 `deny` 规则仍生效。所以 `--sandbox read-only` 直接拒绝（退出码 2）；`workspace-write` 实际是全权限，本项目没有授权记录时 `cli-worker.sh start` 也以退出码 2 拒绝，并输出实际权限和授权命令：把实际权限告诉用户，用户同意后运行一次 `cli-worker.sh allow-unsandboxed --cli kimi`（按项目保存，见 `../runtimes.md` W 节）。授权后隔离只靠 worktree 和任务说明，结束后看 `status` 的 `main_workspace`（按内容核对主工作区有没有被动过）。worker 自己能提交；退出码 0 时还没提交的改动由 cli-worker 代提交到 `hq/<id>`。
- **思考深度**：命令行没有参数，给了 `--effort` 就拒绝启动，所以不要传；按模型的 `default_effort` 跑，要改就在 `~/.kimi-code/config.toml` 的 `[thinking] effort` 里设（对所有 kimi 会话生效）。
- **必须给模型**：不传 `-m` 时用 config.toml 的 `default_model`，可能根本不是 Kimi 模型，所以后端总是显式传 `-m`。
- **用量**：输出里没有 token 数，`usage` 从输出最后的 `session.resume_hint` 拿到会话 ID，再读 `${KIMI_CODE_HOME:-~/.kimi-code}/sessions/*/<会话 ID>/agents/*/wire.jsonl` 的 `usage.record`。
- **订阅不含 Kimi Code、未登录**：退出码 1，日志里是 403 `provider.auth_error`；按“辅助不可用”立即停用，`flags` 记 `assist_unavailable:auth`。

## 2. 能力（作为 W worker）

| 项 | 说明 |
|---|---|
| 隔离 | 独立 git worktree，分支 `hq/<id>`；和其他 W worker 一样占本地资源，派发前过 `resources.sh` |
| 回报 | 没有回信通道，结果写在交付格式里，主会话用 `cli-worker.sh status/usage` 读取 |
| 用量 | 路径一：`tokens` 读会话 `wire.jsonl`，`cost_usd` 为 null，按 Kimi Code 订阅额度计。路径二：`tokens` 可用；`cost_usd` 是 claude CLI 按 Claude 价格算的，**不可信**，task 记录填 null，`flags` 记 `billing:kimi`，以 Moonshot 控制台账单为准 |
| 记录 | `--label kimi`；task 记录 `assist: kimi`，model 写 `kimi:<模型名>` |

## 3. 档位映射

辅助执行者默认最多承接 T2，用户明确授权时可到 T3 或 T4（规则 10；开了 T3/T4 必须给到该档的每档填模型，`check` 否则报错）。

**路径一（原生 CLI）**：模型名是 `~/.kimi-code/config.toml` 里 `[models."<别名>"]` 的别名，以本机为准（`grep '^\[models' ~/.kimi-code/config.toml`）。实测账号上列出的 Kimi 模型如下；思考深度不能按档传，按各模型的 `default_effort` 跑。

| 档位 | 模型 | 说明 |
|---|---|---|
| T0 | `kimi-code/k3.1-pro` | 原来的 `kimi-for-coding-highspeed`（K2.7）2027-01-12 20:00（UTC+8）下线，不再推荐。本机列出 K3.2 Flash 后，非代码的 T0 建议换成它（官方模型名 `k3.2-flash`，别名以本机为准） |
| T1 | `kimi-code/k3.1-pro` | K3.1 Pro（官方文档写 K3 即将从 Kimi Code 下线、改用它；套餐没有它时先用 `kimi-code/k3`） |
| T2 | `kimi-code/k3.1-pro` | 同上 |
| T3（需授权） | `kimi-code/k3.1-pro` | K3.1 Pro |
| T4（需授权） | `kimi-code/k3.1-pro` | K3.1 Pro；和 T3 相同，升档无效时按 `calibration.md` 规则 5 处理 |

**路径二（经 claude CLI）**：模型名按 Kimi Code 官方文档（2026-12-28 查询）：`k3.2-flash`、`k3.1-pro`、`k3.1-pro-highspeed`（额度按 2 倍算）、`kimi-for-coding`（现为 K2.8 Preview，2027-01-12 20:00 UTC+8 起指向 K3.2 Flash）；`kimi-for-coding-highspeed` 同一时间下线，不要再用。非代码的 T0 用 `k3.2-flash`，其余用 `k3.1-pro`，能用哪些看套餐。官方给的 Claude Code 深度对应是 low→low、medium 和 high→high、xhigh 和 max→max，所以非代码的 T0 传 `low`，其余传 `high`；**不要传 `xhigh`**，它等于 Kimi 的 `max`。

**能力和深度**（代码分为 Artificial Analysis Coding Agent Index v2.1，在 Kimi Code CLI 里实测；全部数据见 `../model-data.md`）：

| 模型 / 深度 | 代码分 | 每任务花费 | 每任务用时 |
|---|---|---|---|
| K3.1 Pro / high（默认） | 39 | $2.50 | 23.4 分 |
| K3.1 Pro / max | 49 | $2.94 | 41.8 分 |

- **K3.1 Pro 在 high 下够不到 T1（约 45 分）**：T1 及以上派给它时标 `⚠`。同样价位 sonnet 5.6/low 是 48 分、$0.51，所以 Kimi 只适合用掉已有的订阅额度，不适合为省钱或 T3、T4 开。
- 用户明确要求 `max` 时，在 `config.toml` 的 `[models."<别名>".overrides]` 写 `default_effort = "max"`（官方文档的写法，未实机验证）：多 10 分，花费多约 18%，用时多约 79%。
- **K3.2 Flash**（2026-12-21 发布）没有代码分，不判断能否做代码；综合分 low 28、high 39、max 44，max 和 K3.1 Pro 的 43 相当，每任务花费约为三分之一（$1.64 对 $4.55）。非代码任务最高到 T0。
- K2.7 Code Highspeed、K2.8 Preview 和 K3 没有现行口径的数据，不判断胜任档位。

**本节映射的核实状态**（与 `calibration.md`“各宿主映射”的核实状态表同步改；不做每批探测）：
- 核实日期：2026-12-08（路径一 kimi 2.7.3 实机：模型别名取自账号的 `config.toml`）；2026-12-22；2026-12-28（模型名、深度级别和下线日期，只读官方文档）
- 待核实项：路径一表里的 Kimi 模型还没用有 Kimi Code 订阅的账号实跑；K3.2 Flash 在原生 CLI 里的别名（2026-12-28 本机还没列出）；路径二的 `--effort` 按官方对应表写，未实跑

## 4. 配置

### 路径一：原生 Kimi Code CLI

1. 安装 Kimi Code CLI 并登录（`kimi login`），确认账号有 Kimi Code 订阅；`kimi` 不在 PATH 时设 `HQ_KIMI_BIN=<kimi 的绝对路径>`。
2. 在主宿主会话里一条命令配好（`--save` 对所有项目生效，换成 `--save-project` 只对当前项目生效）。profile 名就叫 `kimi` 且不写 `cli` 时用的就是原生 CLI：

```
/hq --assist kimi --assist-models T0=kimi-code/k3.1-pro,T1=kimi-code/k3.1-pro,T2=kimi-code/k3.1-pro --save
/hq --assist codex,kimi --save        # 想让 codex 优先、kimi 兜底时再执行这一条
```

终端里等价的命令是 `python3 <hq 技能目录>/scripts/assist-config.py set --scope user --use kimi --profile kimi --models T0=kimi-code/k3.1-pro,T1=kimi-code/k3.1-pro,T2=kimi-code/k3.1-pro`。写进文件的内容：

```yaml
assist:
  use: [kimi]
  profiles:
    kimi:
      models: {T0: kimi-code/k3.1-pro, T1: kimi-code/k3.1-pro, T2: kimi-code/k3.1-pro}
```

- 不需要 `env_file`，用 `kimi login` 的登录态。以前按路径二保存过 `cli: claude` 的 kimi profile 会照旧走 claude；要换成原生 CLI，用 `--profile kimi --cli kimi` 再保存一次。
- 想对 kimi 加硬限制（比如禁止删除），在 `~/.kimi-code/config.toml` 里加 `[[permission.rules]]`，`decision = "deny"`，例如 `pattern = "Bash(rm -rf*)"`；打印模式下 deny 规则仍生效。

### 路径二：claude CLI 接 Anthropic 兼容接口

```bash
mkdir -p ~/.hq/env
cat > ~/.hq/env/kimi.env <<'EOF'
ANTHROPIC_BASE_URL=https://api.moonshot.cn/anthropic
ANTHROPIC_AUTH_TOKEN=<你的 Moonshot API Key>
EOF
chmod 600 ~/.hq/env/kimi.env
```

- 接口地址待核实：国内站一般是 `api.moonshot.cn`，国际站是 `api.moonshot.ai`，以官方文档为准。
- 不要在这个文件里设 `CLAUDE_CODE_SUBAGENT_MODEL` 之类会覆盖 `--model` 的变量。
- `cli-worker.sh` 只把它注入这一个 worker 进程，不影响主会话；权限不是 600 时拒绝启动（退出码 2）。

然后在会话里一条命令配好：

```
/hq --assist kimi --assist-cli claude --assist-env-file ~/.hq/env/kimi.env --assist-models T0=<模型>,T1=<模型>,T2=<模型> --save
```

终端里等价的命令是 `python3 <hq 技能目录>/scripts/assist-config.py set --scope user --use kimi --profile kimi --cli claude --env-file ~/.hq/env/kimi.env --models T0=<模型>,T1=<模型>,T2=<模型>`。保存后用 `/hq --assist-show` 确认。写进文件的内容：

```yaml
assist:
  use: [kimi]
  max_tier: T2            # 可选 T0–T4，默认 T2；T3、T4 要明确授权（规则 10）
  profiles:
    kimi:
      cli: claude
      env_file: ~/.hq/env/kimi.env
      models: {T0: <模型>, T1: <模型>, T2: <模型>}
```

单次运行也可以不改配置：`/hq --assist kimi <目标>`（profile 从用户级配置或 PLAYBOOK 读；都没有时直接用原生 CLI）。

### 云端会话

路径一需要容器里装好 Kimi Code CLI 并有登录态，云端通常做不到，主会话把 kimi 从本次名单去掉。路径二在云端要满足三件事，缺一项时同样去掉，任务全部留给主宿主：
1. 容器里有 `claude` CLI（云端会话通常自带）。
2. 网络放行 Moonshot 接口主机，并把密钥作为环境的网络密钥保存（由代理注入，容器里看不到明文）；此时 `env_file` 只需写 `ANTHROPIC_BASE_URL`，`ANTHROPIC_AUTH_TOKEN` 填一个占位值。
3. `env_file` 不能提交进仓库；用环境的 setup script 生成，或在会话里临时创建。

## 5. 待核实

- **空历史派发**（审核用，见 `../review-protocol.md` 第 2 节）：只作 W worker：每次都是新进程，总是空历史。

- 路径一：用有 Kimi Code 订阅的账号实跑一次 Kimi 模型（`kimi-code/k3` 等），确认 `wire.jsonl` 的 `usage.record` 字段和用 DeepSeek 模型时一致。
- 路径一：项目级 `<worktree>/.kimi-code/local.toml` 的 deny 规则能否在打印模式下实现只读（官方文档说法互相矛盾，未实测）；能的话可以支持 `--sandbox read-only`。
- 路径二：Kimi Anthropic 兼容接口的确切地址、可用模型名、是否支持 `--effort` 和工具调用的全部格式；claude CLI 走第三方接口时 `result.usage` 是否完整。

## 6. 能力缺口

Kimi 是辅助执行者，不是宿主，不自己处理缺口：它缺联网、密钥等能力时在交付格式的 BLOCKERS 里写明，由主宿主按 `../blockers.md` 和主宿主文档第 6 节处理（云端会话放行 Moonshot 主机、保存密钥见上面第 4 节）。
