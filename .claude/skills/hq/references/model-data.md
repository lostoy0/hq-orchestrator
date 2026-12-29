# 模型评测数据（选档依据）

`scripts/tier_effort.py` 的 `FAMILIES` 按本文件定。平时选档直接运行脚本，**不用读本文件**；只在校准、复盘、加新模型，或用户问“为什么推荐这个”时读。

- 查询日期：2026-12-22。来源都是 [Artificial Analysis](https://artificialanalysis.ai) 的公开页面，抓到的是 2026-12-18 至 12-22 的存档。
- **代码分**：Coding Agent Index v2.1，在各家自己的命令行工具里实测。**综合分**：Intelligence Index v5.1。两种分数不能互比，旧版指数的分数也不能和它们比。
- 每格写“得分 / 每任务美元 / 每任务分钟”；“-”是没查到。1–2 分的差距可能是波动。美元按 API 单价算，不等于订阅额度的消耗。
- 评测不是本插件的任务。有了自己的运行数据后，以 `metrics.py` 报告 3j 为准。

## 分档规则

1. 代码任务看代码分：T1 约 45 以上，T2 约 50，T3 约 54 以上；约 34 以下不建议做代码任务。其他任务看综合分：T1 约 45 以上，T2 约 48 以上，T3 约 57 以上。
2. 每一档取够线的最低深度；深度更高却不加分时取低的。都够不到时取 `max` 以下得分最高的深度，并标 ⚠。
3. 只有 `max` 才够线的不算胜任（`max` 要用户明确要求）。
4. T4 要求代码分和综合分都在第一梯队，且同一厂商没有更强的可换。
5. 没有可比数据就写“没有数据”，脚本的 `fit` 输出 null，不猜。
6. 分数线是参照各模型的得分定的，只用来排除明显不够的，不能单独证明选档正确。同一平台有几个模型够线时，按“质量、用时、token”的顺序选（所以 Claude 的 T2 用 opus/low，不用刚够线的 sonnet/medium）；T1 例外，用时相当而花费差两倍，留在 sonnet。

## 代码分（Coding Agent Index v2.1）

| 模型族（`FAMILIES` 名） | 模型 | low | medium | high | xhigh | max |
|---|---|---|---|---|---|---|
| `opus` | Claude Opus 5.6 | 57 / 1.56 / 13.4 | 58 / 1.64 / 14.9 | 59 / 2.06 / 18.2 | 60 / 3.11 / 24.3 | 60 / 10.92 / 66 |
| `sonnet` | Claude Sonnet 5.6 | 48 / 0.51 / 12.9 | 50 / 0.66 / 15.4 | 54 / 1.00 / 17.6 | 57 / 1.68 / 24.1 | 57 / 3.93 / 42.1 |
| `claude-fable` | Claude Fable 5.2 | 48 / 2.49 / 13.4 | 53 / 2.89 / 15.1 | 58 / 7.51 / 31.3 | 58 / 15.47 / 53.3 | 56 / 44.22 / 132 |
| `claude-opus-5.5` | Claude Opus 5.5 | - | 47 / 1.88 / 17.4 | - | - | 58 / 12.61 / 66 |
| `claude-sonnet-5.5` | Claude Sonnet 5.5 | - | 29 / 0.63 / 11.1 | - | - | 56 / 11.40 / 84 |
| `haiku` | Claude Haiku 5.5 | - | - | - | - | 30 / 2.25 / 78 |
| `gpt-astra` | GPT-6.3 Astra | 34 / 0.52 / 6.1 | 50 / 1.05 / 8.1 | 54 / 2.15 / 10.5 | 54 / 3.35 / 14.4 | 55 / 6.20 / 22.7 |
| `gpt-astra` | GPT-6.2 Astra | 36 / 0.70 / 7.8 | 49 / 1.20 / 11.6 | 52 / 2.37 / 15.8 | 53 / 3.20 / 16.5 | 53 / 5.12 / 25.1 |
| `gpt-sol` | GPT-6.2 Sol | 37 / 0.33 / 7.2 | 45 / 0.57 / 8.4 | 47 / 0.76 / 10.6 | 50 / 0.90 / 12.6 | 49 / 1.22 / 17.5 |
| `gpt-sol` | GPT-6.1 Sol | - | - | - | - | 52 / 1.51 / 21.9 |
| `gpt-terra` | GPT-6.1 Terra | - | - | - | - | 49 / 1.53 / 28.1 |
| `gpt-luna` | GPT-6 Luna | - | - | - | - | 26 / 0.19 / 23.5 |
| `gemini-neon` | Gemini 4 Neon | - | - | 55 / 4.10 / 23.4 | 59 / 6.86 / 30.5 | 无此深度 |
| `gemini-helium` | Gemini Helium | 14 / 0.22 / 3.9 | 34 / 0.63 / 8.3 | 47 / 1.27 / 13.8 | 50 / 1.72 / 15.7 | 无此深度 |
| `gemini-hydrogen` | Gemini 4 Hydrogen | - | - | 50 / 2.24 / 19.8 | 52 / 4.45 / 32.1 | 无此深度 |
| `gemini-carbon` | Gemini 4 Carbon | - | - | 55 / 9.75 / 33.6 | 无此深度 | 无此深度 |
| `gemini-argon` | Gemini 4 Argon | - | - | 45 / 9.46 / 37.7 | - | - |
| `deepseek-flash` | DeepSeek V4.1 Flash 1214（dsh） | - | 无此深度 | 47 / 0.36 / 16.8 | 无此深度 | 49 / 0.43 / 19.4 |
| `kimi-k3.1-pro` | Kimi K3.1 Pro（Kimi Code CLI） | - | 无此深度 | 39 / 2.50 / 23.4 | 无此深度 | 49 / 2.94 / 41.8 |
| `glm-5.3` | GLM-5.3（OpenCode） | - | - | - | - | 40 / 5.41 / 52.8 |
| `glm-5.3-flash` | GLM-5.3-Flash（ZCode） | - | - | - | - | 37 / 0.54 / 45.6 |
| `grok-4.7` | Grok 4.7（Grok Build） | - | - | - | 42 / 15.35 / 36.6 | - |
| `qwen3.8-max` | Qwen3.8 Max（Claude Code） | - | - | - | - | 33 / 4.03 / 84 |

`deepseek-pro`（DeepSeek V4 Pro 0813）没有这项数据，改用两者都有的单项比：Terminal-Bench 4.1 为 Pro high 6.1%、max 14.1%，Flash 1214 high 52.5%、max 53.0%；FrontierCode-AA 2.0 为 Pro 16.7%、17.1%，Flash 26.9%、28.4%。Flash 单价是 Pro 的约 23%（输入）和 30%（输出）。

## 综合分（Intelligence Index v5.1）

| 模型 | low | medium | high | xhigh | max |
|---|---|---|---|---|---|
| Claude Opus 5.6 | 59 / 1.44 / 4.2 | 59 / 1.62 / 4.6 | 61 / 2.20 / 5.7 | 62 / 3.48 / 8.8 | 65 / 11.56 / 26.1 |
| Claude Sonnet 5.6 | 46 / 0.56 / 2.7 | 49 / 0.74 / 3.4 | 54 / 1.42 / 5.9 | 57 / 2.83 / 10.3 | 59 / 7.89 / 21.9 |
| Claude Opus 5.5 | 32 / - / 3.6 | 45 / - / 8.1 | 48 / - / 11.1 | 54 / - / 18.7 | 55 / 12.22 / 28.3 |
| Claude Sonnet 5.5 | 23 / - / 3.4 | 28 / - / 4.7 | 38 / - / 8.8 | 46 / - / 18.4 | 52 / 12.25 / 38.0 |
| Claude Haiku 5.5 | 17 / - / 2.9 | 22 / - / - | 26 / - / - | 31 / - / - | 34 / 2.28 / 18.1 |
| GPT-6.3 Astra | 39 / - / 1.2 | 54 / - / 3.0 | 58 / - / 5.1 | 59 / - / 7.5 | 61 / - / 16.4 |
| GPT-6.2 Sol | 36 / 0.22 / 2.1 | 48 / 0.47 / 4.1 | 51 / 0.65 / 5.8 | 52 / 0.73 / 6.7 | 54 / 1.14 / 11.1 |
| GPT-6 Luna | 9 / 0.005 / 0.5 | 16 / 0.05 / 3.0 | 19 / 0.11 / 5.2 | 21 / 0.16 / 6.7 | 24 / 0.27 / 10.4 |
| Gemini 4 Neon | 39 / - / - | 51 / - / - | 57 / - / - | 59 / 7.52 / - | 无此深度 |
| Gemini Helium | 25 / 0.21 / - | 40 / 0.91 / - | 50 / 2.28 / - | 55 / 3.80 / - | 无此深度 |
| Gemini 4 Hydrogen | 22 / 0.41 / 1.5 | 36 / 0.90 / 4.0 | 47 / 2.17 / 8.5 | 50 / 3.61 / 14.1 | 无此深度 |
| Gemini 4 Carbon | 50 / 8.01 / 20.4 | 53 / 7.53 / 21.0 | 55 / 8.80 / 24.5 | 无此深度 | 无此深度 |
| DeepSeek V4.1 Flash 1214 | - | 无此深度 | 36 / 0.96 / 17.3 | 无此深度 | 38 / 0.97 / 16.4 |
| Kimi K3.1 Pro | - | 无此深度 | - | 无此深度 | 43 / 4.59 / 37.7 |
| GLM-5.3 | 34 / 3.66 / 6.6 | - | - | - | - |
| GLM-5.3-Flash（深度未注明） | - | - | - | - | 42 / 0.25 / 22.6 |

## 没有查到、不能判断的

- **Kimi**：K3（官方文档标为即将下线）、K2.8 Preview（`kimi-for-coding`）、K2.7 Code Highspeed 没有现行口径的分数。网上 K3 的 57、61 分是旧版指数，不能和上表比。
- **Cursor**：抓到的 Cursor CLI 对比页是旧版指数（Composer 2.5、GPT-5.5 等），没有现行口径的数据；`cursor-agent` 命令行也不能指定深度。
- **OpenCode 免费模型**：`big-pickle` 是匿名模型，没有评测；`deepseek-v4.1-flash-free` 按 DeepSeek Flash 估，实际版本和限速未知。
- **Gemini 3.5 Flash-Lite**（Antigravity 的 `flash_lite`）、`gemini-pro-orchestrator*`：没查到逐档数据。
- 表中只有一个深度有数据的模型，其他深度是按保守方向取的：取较高的深度、不高估胜任档。Claude Opus 5.5 的 high、xhigh 代码分缺失，所以代码只算到 T1。

## 来源页面

- 代码分：<https://artificialanalysis.ai/agents/coding-agents> 及其 `comparisons/` 对比页。
- 综合分：<https://artificialanalysis.ai/models/comparisons/claude-opus-5-6-vs-claude-sonnet-5-6>、<https://artificialanalysis.ai/models/releases/claude-opus-5-5>、<https://artificialanalysis.ai/models/releases/claude-sonnet-5-5>、<https://artificialanalysis.ai/models/comparisons/gemini-4-hydrogen-vs-gemini-4-carbon-low>、<https://artificialanalysis.ai/models/comparisons/deepseek-v4-1-flash-vs-deepseek-v4-pro>、<https://artificialanalysis.ai/providers/kimi>、<https://artificialanalysis.ai/models/comparisons/glm-5-3-flash-vs-glm-5-3-low>。
- 模型名、深度级别、价格、下线：<https://api-docs.deepseek.com/updates/>、<https://api-docs.deepseek.com/quick_start/pricing>、<https://www.kimi.com/code/docs/en/kimi-code/models.html>、<https://www.kimi.com/code/docs/en/third-party-tools/claude-code>、<https://opencode.ai/docs/zen>。

## 更新办法

在 hq-orchestrator 仓库里运行 `/hq-update-models`，它按下面的步骤做完，本地验证通过后直接合并并推送 main（不开 PR）：

查新数据 → 改上面的表和查询日期 → 按“分档规则”改 `FAMILIES` → 跑 `tests/test_tier_effort.py`（会检查每个模型族都在本文件里）→ 宿主文档第 3 节的映射有变时一起改。
