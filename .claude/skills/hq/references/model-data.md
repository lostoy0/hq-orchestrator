# 模型评测数据（选档依据）

`scripts/tier_effort.py` 的 `FAMILIES` 按本文件定。平时选档直接运行脚本，**不用读本文件**；只在校准、复盘、加新模型，或用户问“为什么推荐这个”时读。

- 查询日期：2026-12-28。来源都是 [Artificial Analysis](https://artificialanalysis.ai) 的公开页面。代码分里 DeepSeek Flash、Haiku、Fable、Claude 5.5、GPT-6 Luna 和 GPT-6.2 Astra 的 max 以下各档这次没有重查到，沿用 2026-12-22 的数据（指数版本相同）。
- **代码分**：Coding Agent Index v2.1，在各家自己的命令行工具里实测。**综合分**：Intelligence Index v5.1.1。两种分数不能互比，旧版指数的分数也不能和它们比。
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
| `gemini-neon` | Gemini 4 Neon | - | - | 55 / 4.10 / 23.3 | 59 / 9.96 / 30.5 | 无此深度 |
| `gemini-helium` | Gemini Helium | 14 / 0.30 / 3.9 | 34 / 0.63 / 8.3 | 47 / 1.27 / 13.8 | 50 / 1.72 / 15.7 | 无此深度 |
| `gemini-hydrogen` | Gemini 4 Hydrogen | - | - | 50 / 2.25 / 19.0 | 52 / 4.42 / 32.0 | 无此深度 |
| `gemini-carbon` | Gemini 4 Carbon | - | - | 55 / 9.75 / 33.6 | 无此深度 | 无此深度 |
| `deepseek-flash` | DeepSeek V4.1 Flash 1214（dsh） | - | 无此深度 | 47 / 0.36 / 16.8 | 无此深度 | 49 / 0.43 / 19.4 |
| `kimi-k3.1-pro` | Kimi K3.1 Pro（Kimi Code CLI） | - | 无此深度 | 39 / 2.50 / 23.4 | 无此深度 | 49 / 2.94 / 41.8 |
| `kimi-k3.2-flash` | Kimi K3.2 Flash（2026-12-21 发布） | - | 无此深度 | - | 无此深度 | - |
| `glm-5.4` | GLM-5.4（2026-12-02 发布） | - | - | - | - | - |
| `glm-5.3` | GLM-5.3（OpenCode） | - | - | - | - | 40 / 5.41 / 52.8 |
| `glm-5.3-flash` | GLM-5.3-Flash（ZCode） | - | - | - | - | 37 / 0.83 / 45.6 |
| `grok-4.7` | Grok 4.7（Grok Build） | - | - | - | 42 / 15.35 / 36.6 | - |
| `qwen4-max` | Qwen4 Max（2026-11-16 发布） | - | - | - | - | - |
| `qwen3.8-max` | Qwen3.8 Max（Claude Code） | - | - | - | - | 33 / 4.03 / 84 |
| 不进脚本 | SubQ Savant 1.5（Claude Code） | - | - | - | - | 51 / 0.50 / 31.8 |

- **Gemini 4 Argon 已于 2026-12-15 下线**，请求自动转到 Carbon、按 Carbon 计价，脚本把旧名字按 `gemini-carbon` 处理。下线前 high 为 45 / 9.47 / 37.8。
- **SubQ Savant 1.5** 只有 `max` 的数据，按分档规则 3 不推荐，只作记录。

`deepseek-pro`（DeepSeek V4 Pro 0813）没有这项数据，改用两者都有的单项比：Terminal-Bench 4.1 为 Pro high 6.1%、max 14.1%，Flash 1214 high 52.5%、max 53.0%；FrontierCode-AA 2.0 为 Pro 16.7%、17.1%，Flash 26.9%、28.4%。Flash 单价是 Pro 的约 23%（输入）和 30%（输出）。

## 综合分（Intelligence Index v5.1.1）

2026-12-28 整列换成 v5.1.1（官方没有说明能否和 v5.1 直接比，所以不混用）。多数模型只公布最高深度的每任务花费，其他深度写“-”。

| 模型 | low | medium | high | xhigh | max |
|---|---|---|---|---|---|
| Claude Opus 5.6 | 59 / 1.44 / 4.4 | 59 / 1.62 / 4.9 | 61 / 2.20 / 6.4 | 62 / 3.48 / 9.8 | 65 / 11.54 / 27.1 |
| Claude Sonnet 5.6 | 46 / 0.56 / 2.6 | 49 / 0.74 / 3.4 | 54 / 1.42 / 5.9 | 57 / 2.84 / 10.5 | 59 / 7.96 / 22.0 |
| Claude Fable 5.2 | 51 / - / 7.3 | 54 / - / 8.5 | 58 / - / 18.9 | 59 / - / 30.7 | 62 / 32.67 / 51.1 |
| Claude Opus 5.5 | 32 / - / 3.7 | 45 / - / 8.4 | 48 / - / 10.8 | 54 / - / 18.9 | 55 / 12.22 / 28.7 |
| Claude Sonnet 5.5 | 23 / - / 3.3 | 28 / - / 4.7 | 38 / - / 8.9 | 46 / - / 17.7 | 52 / 12.24 / 37.9 |
| Claude Haiku 5.5 | 17 / - / 3.0 | 22 / - / 5.3 | 26 / - / 8.0 | 31 / - / 11.4 | 34 / 2.28 / 18.3 |
| GPT-6.3 Astra | 39 / - / 1.2 | 54 / - / 2.8 | 58 / - / 5.0 | 59 / - / 7.5 | 61 / 8.71 / 15.8 |
| GPT-6.2 Sol | 36 / - / 1.8 | 48 / - / 3.6 | 51 / - / 5.1 | 52 / - / 5.8 | 54 / 1.14 / 9.2 |
| GPT-6.1 Terra | 25 / - / 1.4 | 34 / - / 3.3 | 38 / - / 5.0 | 41 / - / 7.2 | 47 / 1.08 / 14.9 |
| GPT-6 Luna | 9 / - / 0.5 | 16 / - / 3.2 | 19 / - / 5.4 | 21 / - / 6.7 | 24 / 0.27 / 10.8 |
| Gemini 4 Neon | 39 / - / 3.6 | 51 / - / 7.7 | 57 / - / 14.2 | 59 / 10.81 / 23.4 | 无此深度 |
| Gemini Helium | 25 / - / 1.2 | 40 / - / 3.3 | 50 / - / 7.3 | 55 / 3.80 / 12.8 | 无此深度 |
| Gemini 4 Hydrogen | 22 / - / 1.5 | 36 / - / 4.0 | 47 / - / 8.9 | 51 / 3.74 / 15.9 | 无此深度 |
| Gemini 4 Carbon | 50 / - / 20.7 | 53 / - / 24.7 | 55 / 8.75 / 30.2 | 无此深度 | 无此深度 |
| DeepSeek V4.1 Flash 1214 | 35 / - / - | 无此深度 | 37 / - / 20.4 | 无此深度 | 40 / 1.17 / 22.7 |
| Kimi K3.2 Flash | 28 / 0.35 / 7.3 | 见下 | 39 / 0.80 / 14.6 | 见下 | 44 / 1.64 / 35.8 |
| Kimi K3.1 Pro | - | 无此深度 | - | 无此深度 | 43 / 4.55 / 38.1 |
| GLM-5.4 | 27 / - / 8.2 | - | - | - | 37 / 9.25 / 13.4 |
| GLM-5.3-Flash | - | - | - | - | 26 / 1.26 / 36.2 |
| Grok 4.7 | 28 / - / 12.3 | - | 34 / - / 26.1 | 34 / 16.07 / 31.4 | - |
| Qwen4 Max（页面没标深度，默认 xhigh） | - | - | - | 39 / 2.38 / 23.4 | - |
| SubQ Savant 1.5（页面没标深度，按 max 记） | - | - | - | - | 38 / 0.92 / 33.2 |

- Kimi K3.2 Flash：评测页还列了 medium 33、xhigh 41，但 Kimi 官方只有 low、high、max（medium 按 high 跑，xhigh 按 max 跑），以官方为准，不采用。
- GLM-5.3 在 v5.1.1 里没有得分。

## 没有查到、不能判断的

- **没有代码分的新模型**：Kimi K3.2 Flash、GLM-5.4、Qwen4 Max。它们的代码胜任档写“没有数据”；GLM-5.4 的 high 综合分也没有查到。
- **综合分缺失**：Kimi K3.1 Pro 的 low、high，GLM-5.3 全部；GLM-5.3-Flash 只有 max，按规则 3 不能定档。
- **Kimi**：K3（官方文档标为即将下线）、K2.8 Preview（`kimi-for-coding`）、K2.7 Code Highspeed 没有现行口径的分数；后两个 2027-01-12 20:00（UTC+8）下线，`kimi-for-coding` 从那时起指向 K3.2 Flash。网上 K3 的 57、61 分是旧版指数，不能和上表比。
- **Cursor**：抓到的 Cursor CLI 对比页是旧版指数（Composer 2.5、GPT-5.5 等），没有现行口径的数据；`cursor-agent` 命令行也不能指定深度。Cursor 官网 2026-12 起写明已改名 Grok Build，新命令行能否指定深度没有查到。
- **OpenCode 免费模型**：`big-pickle` 是匿名模型，没有评测；`deepseek-v4.1-flash-free` 按 DeepSeek Flash 估，实际版本和限速未知。
- **Gemini 3.5 Flash-Lite**（Antigravity 的 `flash_lite`）、`gemini-pro-orchestrator*`：没查到逐档数据。
- 表中只有一个深度有数据的模型，其他深度是按保守方向取的：取较高的深度、不高估胜任档。Claude Opus 5.5 的 high、xhigh 代码分缺失，所以代码只算到 T1。

## 来源页面

- 代码分：<https://artificialanalysis.ai/agents/coding-agents> 及其 `comparisons/` 对比页（`claude-code-vs-codex`、`claude-code-vs-opencode`、`claude-code-vs-antigravity-cli`、`claude-code-vs-zcode`、`claude-code-vs-grok-build`、`codex-vs-kimi-code-cli`；总榜页的数字在图里，抓不到文字）。
- 综合分：<https://artificialanalysis.ai/models/comparisons/claude-opus-5-6-vs-claude-sonnet-5-6>、<https://artificialanalysis.ai/leaderboards/models>、<https://artificialanalysis.ai/providers/kimi>；逐档得分在 `https://artificialanalysis.ai/models/releases/<模型>`（如 `gpt-6-1-terra`、`grok-4-7`）和 `https://artificialanalysis.ai/models/<模型>`（`glm-5-4`、`qwen4-max`、`deepseek-v4-1-flash`）。指数版本说明：<https://artificialanalysis.ai/methodology/intelligence-benchmarking>。
- 模型名、深度级别、价格、下线：<https://api-docs.deepseek.com/updates/>、<https://api-docs.deepseek.com/quick_start/pricing>、<https://www.kimi.com/code/docs/en/kimi-code/models.html>、<https://www.kimi.com/code/docs/en/third-party-tools/claude-code>、<https://opencode.ai/docs/zen>、<https://aistudio.google.com/docs/deprecations>、<https://platform.claude.com/docs/en/about-claude/model-deprecations>、<https://developers.openai.com/api/docs/deprecations.md>、<https://cursor.com/changelog>。

## 更新办法

在 hq-orchestrator 仓库里运行 `/hq-update-models`，它按下面的步骤做完，本地验证通过后直接合并并推送 main（不开 PR）：

查新数据 → 改上面的表和查询日期 → 按“分档规则”改 `FAMILIES` → 跑 `tests/test_tier_effort.py`（会检查每个模型族都在本文件里）→ 宿主文档第 3 节的映射有变时一起改。
