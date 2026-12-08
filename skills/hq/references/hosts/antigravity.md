# 辅助执行者：Antigravity（agy）

## 1. 概述与核实状态

Antigravity 在 hq 里**不是宿主**，而是**辅助执行者**：主宿主（运行 hq 的宿主，如 Claude Code、Codex）按 `calibration.md` 规则 10 把需求明确的 T0–T2 任务（用户把 `max_tier` 设成 T3、T4 时含到该档）交给它，经 W 通道（`scripts/cli-worker.sh --cli antigravity`）在独立 worktree 里用 Antigravity CLI（命令 `agy`）执行，产出由主宿主审核。hq 不安装到 Antigravity 里，也不把它当宿主识别。

核实状态（2026-12-08，agy 1.5.26，macOS）：**已实机运行**打印模式、`stream-json` 输出、用量字段、read-only 和 workspace-write 两档沙箱、模型名与 `--effort` 的组合；`danger-full-access`（`--dangerously-skip-permissions`）只按 `--help` 核对，未实跑。

## 2. 能力（作为 W worker）

| 项 | 说明 |
|---|---|
| 命令 | `agy --output-format stream-json --model <模型> [--sandbox \| --mode plan] [--effort <深度>] -p "<简报>"`。`-p` 不读 stdin，简报作为 `-p` 的值传入 |
| read-only | `--mode plan`：只在 `~/.gemini/antigravity-cli/brain/` 下写计划，工作区不变，命令被自动拒绝，退出码 0；结论在 `out.jsonl` 最后一行 `result.response` 里 |
| workspace-write（默认） | `--sandbox`：能写工作区文件；命令在沙箱里跑，**不能写 `.git`**（`index.lock: Operation not permitted`）、**不联网**（`curl` 退出码 7）；需要提权的命令在无界面模式下被自动拒绝。worker 提交不了，由 cli-worker 在 CLI 退出码为 0 时在沙箱外代提交到 `hq/<id>` |
| danger-full-access | `--dangerously-skip-permissions`，必须同时给 `--allow-dangerous`（未实跑） |
| 隔离 | 独立 git worktree，分支 `hq/<id>`；和其他 W worker 一样占本地资源，派发前过 `resources.sh` |
| 回报 | 没有回信通道，结果写在交付格式里，主会话用 `cli-worker.sh status/usage` 读取 |
| 用量 | `result.usage`：`input_tokens` 不含 `cache_read_tokens`，`output_tokens` 已含 `thinking_tokens`，tokens = input + output；不给费用（`cost_usd` 为 null），按 Google 账号配额计，可用 `agy usage` 看剩余额度 |
| 记录 | `--label antigravity`；task 记录 `assist: antigravity`，model 写 `antigravity:<模型名>` |
| 失败 | 服务端容量不足时报 `UNAVAILABLE (code 503)`、退出码 3（实测多个 worker 同时跑更容易遇到）；按“辅助不可用”处理，`flags` 记 `assist_unavailable:rate_limited`。并发不要超过 2 |

## 3. 档位映射 T0–T4 →（模型, 思考深度）

模型名以本机 `agy models` 的输出为准（随账号和版本变化），写进 PLAYBOOK `assist.profiles.antigravity.models`。实测时列出的是同一个模型的四个思考深度：`gemini-4-hydrogen-low`、`-medium`、`-high`、`-xhigh`。

| 档位 | 模型 | 思考深度 |
|---|---|---|
| T0 | `gemini-4-hydrogen-low` | 已含在模型名里 |
| T1 | `gemini-4-hydrogen-low` | 同上 |
| T2 | `gemini-4-hydrogen-medium` | 同上 |
| T3（需授权） | `gemini-4-hydrogen-high` | 同上 |
| T4（需授权） | `gemini-4-hydrogen-xhigh` | 同上 |

- 思考深度有两种写法，二选一：模型名带后缀（如上表，`effort` 不填）；或模型名不带后缀（`gemini-4-hydrogen`）、在 `effort` 里填 `low|medium|high|xhigh|max`。两者同时给时 agy 会报 `conflicts with --effort`，所以后端在模型名已带后缀时不传 `--effort`，只在 notes 里记一句。
- 列表里只有一个模型族时，T3、T4 和 T2 的差别只有思考深度；按 `calibration.md` 规则 5，升档无效时不在这里重试，由主宿主接手。

## 4. 配置

1. 安装并登录 Antigravity CLI，确认 `agy` 在 PATH 上（不在时可设 `HQ_AGY_BIN=<agy 的绝对路径>`），`agy models` 能列出模型。
2. 在主宿主会话里一条命令配好（`--save` 对所有项目生效，换成 `--save-project` 只对当前项目生效）：

```
/hq --assist antigravity --assist-models T0=gemini-4-hydrogen-low,T1=gemini-4-hydrogen-low,T2=gemini-4-hydrogen-medium --save
/hq --assist codex,antigravity --save        # 想让 codex 优先、antigravity 兜底时再执行这一条
```

终端里等价的命令是 `python3 <hq 技能目录>/scripts/assist-config.py set --scope user --use antigravity --profile antigravity --cli antigravity --models T0=gemini-4-hydrogen-low,T1=gemini-4-hydrogen-low,T2=gemini-4-hydrogen-medium`。保存后用 `/hq --assist-show` 确认。写进文件的内容等同于：

```yaml
assist:
  use: [antigravity]
  max_tier: T2            # 可选 T0–T4，默认 T2；T3、T4 要明确授权（规则 10）
  profiles:
    antigravity:
      cli: antigravity
      models: {T0: gemini-4-hydrogen-low, T1: gemini-4-hydrogen-low, T2: gemini-4-hydrogen-medium}
```

- 不需要 `env_file`：agy 用本机已登录的 Google 账号。
- 跨厂商使用时（主宿主不是 Antigravity），PLAYBOOK 授权区的 `worker_clis` 要包含 `antigravity`。
- 云端会话：容器里通常没有 agy 和登录态，主会话把 antigravity 从本次名单去掉，任务留给主宿主。

## 5. 待核实

- `--dangerously-skip-permissions` 的实际行为（未实跑）。
- 沙箱放行网络的写法（`--settings` / `settings.json` 的哪个键）。
- `--mode auto` 对哪些账号可用（实测账号报 “not available for this account” 并退回默认模式，后端不用它）。

## 6. 能力缺口

Antigravity 是辅助执行者，不是宿主，不自己处理缺口：它在沙箱里缺联网、缺权限时会在回复里写明被拒的命令，worker 应在交付格式的 BLOCKERS 里写清，由主宿主按 `../blockers.md` 和主宿主文档第 6 节处理（需要联网的任务不要交给 antigravity 的 workspace-write worker）。
