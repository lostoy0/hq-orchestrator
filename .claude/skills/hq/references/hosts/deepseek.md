# 宿主适配：DeepSeek（宿主 + DeepSeek 后端）

## 1. 概述与适用版本

DeepSeek 是模型，不是宿主。使用方式有三条路径：

- **路径一（推荐）：DeepSeek Harness（dsh）。** DeepSeek 官方智能体工具，作为 hq 的原生宿主，每次派子代理都能指定模型和思考深度。完整说明见 [dsh.md](dsh.md)（只读过文档、未实机运行）。本文件以下内容只针对路径二、三。
- **路径二：Claude Code 接 DeepSeek。** 能力与 [claude-code.md](claude-code.md) 相同。例外是 B 通道（claude.ai 云端子会话）不在 DeepSeek 后端上运行，用的是 Claude 模型和你的 Claude 套餐额度。
- **路径三：Codex 接 DeepSeek。** 能力与 [codex.md](codex.md) 相同。

核实日期：2026-11-25。来源：api-docs.deepseek.com 的 Anthropic API 指南、Claude Code 接入指南、“Integrate with Codex”页（均经搜索摘要核实，未直接抓取全文）。适用的 Claude Code / Codex 版本：待核实（Codex 官方脚本要求 0.164 及以上，来自搜索摘要，待核实）。

## 2. 能力表

能力沿用所选宿主，下表只写与 DeepSeek 后端相关的差异（路径一 dsh 的能力表见 dsh.md）。

| 能力 | 怎么做 | 不支持时的降级 |
|---|---|---|
| spawn_worker | 路径二：A 通道（`Agent` 工具）；路径三：见 codex.md。B 通道仍是 Claude 模型，不走 DeepSeek | B 不可用或不想用 Claude 额度时改用 A/W |
| monitor | 同所选宿主（claude-code.md / codex.md） | 同宿主文档 |
| message_worker | 同所选宿主 | 同宿主文档 |
| stop_worker | 同所选宿主 | 同宿主文档 |
| worker_usage | cost_usd 优先；tokens = input + output + cache_write，不含 cache_read；拿不到填 null。DeepSeek 后端下 Claude Code 的 cost_usd 按 Claude 价格算，不可信：以 DeepSeek 控制台账单为准，task 记录 `flags` 记 `billing:deepseek` | cost_usd 填 null，tokens 照常 |
| schedule_checkin | 同所选宿主 | 同宿主文档 |
| remote_workers | 路径二：仅 B 通道，且该通道是 Claude 后端；路径三：见 codex.md | 无云端时只用本地 A/W |
| local_machine | 同所选宿主（C 通道依赖云端会话，仅路径二的云端主会话可用） | 主会话直接在本机运行 |
| concurrency_limit | 同所选宿主；DeepSeek 的并发/速率限制待核实 | 先过 resources.sh，保守并发 |

## 3. 档位映射 T0–T4 →（模型, 思考深度）

**额度成本偏好**：DeepSeek 计费的三条路径都按 `calibration.md` 规则 9 属于低成本（`cost_weight: low`），难度拿不准时上调一整档；关键路径上的小任务不上调，遇到限流先降并发、不撤销上调（规则 11），上调的任务在 `flags` 记 `bias:+1(tier)`；但经 Claude Code 派到 claude.ai 云端子会话（B 通道）的任务按 Claude 额度计，仍算 high（拿不准时默认只上调思考深度一级）。

### 路径二：Claude Code

五档都用 flash，靠思考深度区分。`deepseek-flash` 是官方现行名（`deepseek-v4-flash` 是旧名，暂时转到同一模型）；深度只有 low / high / max，没有 medium：

| 档位 | 模型别名 | 服务端映射 | 思考深度 |
|---|---|---|---|
| T0 | haiku 或 sonnet | deepseek-flash | low |
| T1 | haiku 或 sonnet | deepseek-flash | high |
| T2 | haiku 或 sonnet | deepseek-flash | high（弱于 T2，标 ⚠） |
| T3 | opus | deepseek-flash | high（弱于 T3，标 ⚠） |
| T4 | opus | deepseek-flash | high（和 T3 相同，升档无效） |

**为什么不再用 pro**：DeepSeek-V4.1-Flash-1214（2026-12-14）在编程类评测上已明显超过 V4-Pro-0813，单价约为它的四分之一到三分之一。Artificial Analysis：Terminal-Bench 4.1 为 flash/high 52.5%、flash/max 53.0%，pro/high 6.1%、pro/max 14.1%；FrontierCode-AA 2.0 为 26.9%、28.4%，对 16.7%、17.1%。flash 的代码分（Coding Agent Index v2.1）high 47、max 49，每任务 $0.36、$0.43；pro 没有这项数据。pro 只在不用工具的知识问答上略好（官方对比，旧版 flash）。DeepSeek 出新的 pro 后重新评估。

T2 以上要更高质量时，优先把任务留给 Claude、GPT 等更强的模型；`max` 只多约 2 分，只在用户明确要求时用。

**重点：`CLAUDE_CODE_SUBAGENT_MODEL`。** 官方示例设置了它，它会统一指定所有子代理的模型，可能覆盖插件按档位选的模型。使用 hq 时**建议不要设置**。T2 以上在 flash 上有质量风险，复盘时重点看这几档的一次通过率。

**opus 指向。** 服务端默认把 claude-opus* 映射到 deepseek-v4-pro，所以要按官方示例设 `ANTHROPIC_DEFAULT_OPUS_MODEL=deepseek-flash[1m]`，让 T3/T4 也用 flash。

### 路径三：Codex

在 Codex 模型提供方配置里使用 deepseek-flash，按 codex.md 的方式映射档位（五档都用 `deepseek-flash`，思考深度同上）。Codex 模板文件名与 reasoning 字段以 codex.md 为准。

**本节映射的核实状态**（与 `calibration.md`“各宿主映射”的核实状态表同步改；不做每批探测）：
- 核实日期：2026-11-25（官方 Anthropic API 指南、Claude Code 接入指南，经搜索摘要核实，未抓取全文）；2026-12-22（模型名、深度级别、价格，只读官方更新日志和价格页）
- 待核实项：`CLAUDE_CODE_EFFORT_LEVEL` 与按档位思考深度的关系；思考深度在 DeepSeek 上的实际效果

## 4. 安装与调用

安装技能：路径二、三用 `./install.sh --host claude|codex|all`（见仓库根目录）；路径一用 `--host dsh`，见 dsh.md。调用方式同宿主（Claude Code 用 `/hq`；Codex 见 codex.md）。

### 路径二配置示例（bash）

```bash
export ANTHROPIC_BASE_URL="https://api.deepseek.com/anthropic"
export ANTHROPIC_AUTH_TOKEN="<YOUR_DEEPSEEK_API_KEY>"   # 占位符，替换为自己的 key，不要提交到仓库
export ANTHROPIC_DEFAULT_OPUS_MODEL="deepseek-flash[1m]"   # 官方示例的写法；不设时 claude-opus* 会被映射到更弱更贵的 pro
export ANTHROPIC_DEFAULT_SONNET_MODEL="deepseek-flash"
export ANTHROPIC_DEFAULT_HAIKU_MODEL="deepseek-flash"
export CLAUDE_CODE_EFFORT_LEVEL="max"                   # 官方建议；可能覆盖 hq 按档位设的 effort（待实测），见下文
# 不要设置 CLAUDE_CODE_SUBAGENT_MODEL（原因见第 3 节）
```

变量名 `ANTHROPIC_BASE_URL`、`ANTHROPIC_AUTH_TOKEN` 为 Claude Code 通用写法，DeepSeek 页具体用哪个待核实。

**`CLAUDE_CODE_EFFORT_LEVEL` 与档位的关系（未下结论）**：若它覆盖 A 通道的 `effort` 参数和 W 通道的 `--effort`，第 3 节的思考深度列就不生效，所有档位都按 max 跑（T0–T2 成本上升、用时变长）。设了该变量时，task 记录 `flags` 记 `effort_env:max`；想让档位生效可不设它，再用小任务对比两种设置（见 README 验证清单）。`claude-code.md`、`calibration.md` 已同步标注此风险。

### 路径三配置示例（`~/.codex/config.toml`，依官方“Integrate with Codex”摘要，字段细节待核实）

```toml
model = "deepseek-flash"            # 官方示例默认值；不用 pro 的原因见第 3 节
model_provider = "deepseek"
model_catalog_json = "~/.codex/models.json"   # 需先按官方页创建模型目录，内含 deepseek-flash 条目

[model_providers.deepseek]
name = "DeepSeek"
base_url = "https://api.deepseek.com/"
wire_api = "responses"
experimental_bearer_token = "<YOUR_DEEPSEEK_API_KEY>"   # 官方示例明文写在配置里；更稳妥的做法待核实
```

官方也提供交互式设置脚本（会备份原 config.toml）。本仓库的 install.sh 不会修改任何配置文件。

## 5. 已知限制与待核实项

- **空历史派发**（审核用，见 `../review-protocol.md` 第 2 节）：按所在宿主（Claude Code 或 Codex）的说明；W 通道新进程总是空历史。

- 思考深度在 DeepSeek 上的实际效果：待验证。
- cost_usd 在 DeepSeek 后端下可能不准（Claude Code 按 Claude 价格计算）：以 DeepSeek 控制台账单为准，`flags` 记 `billing:deepseek`。
- B 通道不可用或不走 DeepSeek：用 Claude 模型和 Claude 套餐额度，混用时账单要分开记。
- flash 对 T3/T4 的质量风险：复盘看这两档的一次通过率。
- 待核实：Claude Code 与 Codex 的适用版本；DeepSeek 并发/速率限制；`CLAUDE_CODE_EFFORT_LEVEL` 与 hq 按档位 effort 的关系；Codex 配置字段是否随版本变化；官方示例里 `deepseek-flash` 与 `deepseek-v4-flash` 两个名字是否等价。

## 6. 能力缺口补救

按所用宿主文档第 6 节：路径二（Claude Code）见 `claude-code.md`，路径三（Codex）见 `codex.md`，dsh 见 `dsh.md`。协议见 `../blockers.md`。
