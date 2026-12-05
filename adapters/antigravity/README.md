# hq 的 Antigravity CLI（agy）适配

Antigravity 是 Gemini CLI 的后继（Gemini CLI 已由它取代，仍可用于企业版和付费 API 密钥，见 `adapters/gemini/README.md`）。本页依据 Antigravity 官方文档（skills、subagents、customization-discovery、cli_gcli-migration），**未实机运行**。

## 安装

```bash
./install.sh --host antigravity --with-agents
```
- 技能：个人范围装到 `~/.gemini/config/skills/<技能名>/`（Antigravity App 与 CLI 共享，官方推荐位置）；`--scope project` 装到 `<项目>/.agents/skills/`（与 Codex 共用的目录，同时装 codex 和 antigravity 时只装这一份）。Antigravity 的项目级目录不读 Gemini CLI 的 `.gemini/skills/`。
- 子代理模板（`--with-agents`）：个人范围 `~/.gemini/config/agents/hq-t0.md … hq-t4.md`；项目范围 `<项目>/.agents/agents/`。`ANTIGRAVITY_AGENTS_DIR=<目录>` 可改放位置。
- 自动检测：`--host auto` 认命令 `agy`（默认装在 `~/.local/bin/agy`，不在 PATH 也能认出）或目录 `~/.gemini/antigravity-cli`。
- 装完按 `skills/hq/references/hosts/antigravity.md` 首次运行；没有 `/hq` 命令，在会话里说“用 hq 技能 + 目标”。

同时装 gemini 和 antigravity（个人范围）时，`~/.gemini/skills` 同时被两者读取，只装这一处（Antigravity CLI 读得到，App 读不到，install.sh 会提示）。

## 子代理模板

`agents/hq-t0.md` … `hq-t4.md` 由 `adapters/render.sh` 从 `adapters/tiers.tsv` 生成，**不要手改**。格式依据官方 subagents 文档：
- frontmatter 必填 `name`、`description`，`model` 取 `inherit|flash|pro`，正文是子代理的系统提示。
- 不写 `tools`：文档的已知问题说 `tools` 里写错或未映射的工具名可能让子代理挂起，不写则按默认。
- 默认 `model`：T0–T2 为 `flash`，T3–T4 为 `pro`。可用 `--model-map 'T0=flash,T2=pro,T4=inherit'` 调整（只接受 inherit、flash、pro，其它值退出码 2）：
  ```bash
  ./install.sh --host antigravity --with-agents --model-map 'T1=pro'
  ```
- **没有思考深度字段**：模板里写不进 tiers.tsv 的思考深度，T0/T1、T3/T4 只能靠 flash/pro 区分。要逐任务指定思考深度（或指定具体模型），走 W 通道：`cli-worker.sh --cli agy --model <模型> --effort <low|medium|high|xhigh|max>`（agy 是宿主自己的 CLI，不需要 worker_clis 授权）。

## 局限

- 未实机运行：目录、frontmatter、检测方式都来自官方文档，没有在真实 agy 上验证。
- 子代理并发上限文档未写（嵌套最多 10 层）；子代理异步运行，完成后向父代理发结果消息。
- 子代理继承父代理的权限范围；headless 下需要审批的操作是“软拒绝”（继续运行、退出码 0），交付要看交付段，不能只看退出码。
