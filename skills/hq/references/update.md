# 升级 hq（`/hq --update`）

用户输入 `/hq --update`，或说“升级 hq”“把 hq 更新到最新”时按本文件执行。**不进入司令部模式**：不建台账、不写 run 记录、不派子会话，做完汇报就结束。

核心逻辑在安装脚本里（`install.sh --update --latest`），本流程只负责找到副本、调用脚本、把结果讲清楚。

## 1. 判断安装方式

`<hq>` 是本技能所在目录（`SKILL.md` 的目录）。项目根目录 `<proj>` 取 `git rev-parse --show-toplevel`，不是 git 仓库就用当前目录。

| 情况 | 判断 | 做法 |
|---|---|---|
| 安装脚本装的副本 | `<hq>/.hq-install.json` 存在 | 往下走第 2 步；`<ver>` 取其中的 `version` |
| Claude Code 插件 | `<hq>` 在 `~/.claude/plugins/` 下 | 插件只能由用户在 Claude Code 里更新：告诉用户运行 `/plugin marketplace update hq-orchestrator-marketplace`，再在 `/plugin` 里更新 `hq-orchestrator`。仍执行第 2、3 步的 `--list`，检查有没有和插件并存的副本 |
| 插件源码仓库 | `<hq>` 的上两级有 `install.sh` 和 `.claude-plugin/` | 这是开发副本，不处理；告诉用户在仓库里 `git pull` |
| 没有安装记录 | 以上都不是 | 手动复制或 v0.3 及更早装的，脚本不处理。给出重装命令 `install.sh --host <宿主> --scope <user\|project> --force`，问用户要不要执行 |

## 2. 取安装脚本

技能副本里不带安装脚本，从发布标签下载到临时目录，先下载、再运行（不用 `curl | bash`，出错时能看到是哪一步）：

```bash
T=$(mktemp -d) && curl -fsSL "https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v<ver>/install.sh" -o "$T/install.sh"
```

用的是当前副本版本的标签，内容固定；`--latest` 会再查仓库最新的发布标签，比它新就自动换用新版本的脚本。

## 3. 预检

```bash
bash "$T/install.sh" --list --latest --scope project --project-dir "<proj>"
bash "$T/install.sh" --list --latest --scope user
```

从输出里读出：最新发布版本、每份副本的路径和版本、`注意:` 开头的重复安装提醒。

- 所有副本都已是最新版本：告诉用户“已是最新 v<版本>”，转述重复安装提醒（有的话），结束。
- 项目副本所在目录（如 `<proj>/.claude/skills/hq*`）在 git 里有未提交的改动：升级会覆盖这些改动。先列出改动的文件，问用户是否继续，不要自己决定。

## 4. 升级

对有副本的范围各运行一次（只升级有安装记录的副本，没装过的范围会退出码 4，不算失败）：

```bash
bash "$T/install.sh" --update --latest --scope project --project-dir "<proj>"
bash "$T/install.sh" --update --latest --scope user
```

两个范围都升级的原因：个人副本和项目副本并存时，Claude Code 本机只用个人副本，只升项目副本本机还是旧版。

失败时：

- 退出码 5（下载失败、查不到版本）：通常是不能联网。按 `blockers.md` 的 network 缺口处理，告诉用户在能联网的终端运行同样的命令，并把命令写全。
- 其他非 0：把错误原样告诉用户，不加 `--force` 重试。

## 5. 汇报

1. **版本**：每份副本“旧版本 → 新版本”和路径。
2. **改了什么**：读下载缓存里的 `CHANGELOG.md`（默认 `~/.hq-orchestrator/v<新版本>/CHANGELOG.md`，`$HQ_CACHE_DIR` 可改），列出旧版本之后各版本的标题；标了“不兼容”“不再支持”“移除”的改动单独写出来。
3. **子代理模板**：`--update` 不更新 `hq-t0…t4` 模板。这几个版本的 CHANGELOG 提到改了模板（`adapters/`）时，给出重装命令 `install.sh --host <宿主> --with-agents [--model-map …] --force`，并提醒会覆盖手动改过的模板。
4. **重复安装**：脚本输出的 `注意:` 提醒原样转述，并给出建议（见 README.zh-CN.md“避免重复安装”）。
5. **生效**：Claude Code 下运行 `/reload-skills` 或重开会话；其他宿主重开会话。本次会话后面的步骤仍按旧版说明执行。
6. **提交**：项目副本有改动时，运行 `git status --short -- <升级过的项目目录>` 列出来，问用户要不要提交（云端会话只读得到提交了的项目副本）。不要自己提交或推送。
