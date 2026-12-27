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
| Antigravity Customizations 副本 | `<hq>` 在 `~/.gemini/skills` 或 `~/.gemini/config/skills` 且无 `.hq-install.json` | Antigravity 的 `update_skill` / Customizations 同步默认不保留 `.hq-install.json`；不要直接当“手动复制”停下：第 2 步从 `main` 或当前已知标签取 `install.sh`（配合 `--latest` 自动切到最新正式版），跑完第 3、4 步后走第 4b 步同步账号级技能 |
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

从输出里读出：最新发布版本、每份副本的路径和版本、标了“孤儿”的副本（新版本已没有的技能、或已不支持的目录，升级时会移到备份目录）、`注意:` 开头的重复安装提醒。

- 所有副本都已是最新版本：告诉用户“已是最新 v<版本>”，转述重复安装提醒（有的话），结束。
- 项目副本所在目录（如 `<proj>/.claude/skills/hq*`）在 git 里有未提交的改动：先列出改动的文件告诉用户。安装脚本也会自己核对（见第 4 步的退出码 3），不会悄悄覆盖。

## 4. 升级

对有副本的范围各运行一次（只升级有安装记录的副本，没装过的范围会退出码 4，不算失败）：

```bash
bash "$T/install.sh" --update --latest --scope project --project-dir "<proj>"
bash "$T/install.sh" --update --latest --scope user
```

两个范围都升级的原因：个人副本和项目副本并存时，Claude Code 本机只用个人副本，只升项目副本本机还是旧版。

脚本先暂存、核对整套新文件，全部成功才换上；任何一步失败都恢复原有副本。失败时：

- 退出码 3（副本有本地改动、Antigravity 目录无安装记录需接管，或已装的版本比要装的新）：脚本**没有改任何文件**，输出里有“本地改动”“无安装记录（Antigravity）”“不降级”和每个改过文件的差异（若仅 `SKILL.md` 首尾空白不同，也会明确说明）。把差异转述给用户（文件多时列文件名和前几行），问用户：保留改动就不升级（或先把改动挪到项目自己的文件里，如 `.hq/PLAYBOOK.md`）；确定覆盖/接管就加 `--force` 重跑同一条命令，旧副本会另存到 `~/.hq-orchestrator/backup/<时间>/`（`$HQ_CACHE_DIR` 可改）。不要自己决定加 `--force`。
- 退出码 5（下载失败、查不到版本、安装包不完整）：通常是不能联网。按 `blockers.md` 的 network 缺口处理，告诉用户在能联网的终端运行同样的命令，并把命令写全。已装副本没动过。
- 退出码 6（写入失败）：已装副本已恢复原样（恢复不了时输出里写了旧副本在哪、怎么移回），把错误原样告诉用户（常见是目录没有写权限或磁盘满），不加 `--force` 重试。
- 其他非 0：把错误原样告诉用户，不加 `--force` 重试。

## 4b. Antigravity 专属：账号级 Customizations 同步（`update_skill`）

在 Antigravity 宿主下，跑完第 4 步的 `install.sh --update --latest` 后，还须检查账号级 Customizations 技能（调用 `list_skills` 并核对 `~/.gemini/skills/hq*`）：

- **何时执行**：当前处于 **形态 A（远程云端 devbox）**（只改容器本地 `~/.gemini/skills/` 不会持久化到账号 Customizations，重开容器会回退），或检测到账号级 `hq*` 仍停留在旧版本时。
- **操作步骤**（先向用户说明新旧版本与影响，**经用户确认后再执行**）：
  1. **构建干净暂存目录**：从 `install.sh --latest` 已下载的 `~/.hq-orchestrator/v<新版本>/skills/`（`$HQ_CACHE_DIR` 可改）复制全部 9 个技能（`hq`、`hq-retro`、`hq-plan`、`hq-prd`、`hq-research`、`hq-arch`、`hq-design`、`hq-blueprint`、`hq-launch`）到**工作区或用户主目录允许的路径内**（如 `<proj>/.hq/tmp-sync-skills/` 或 `~/.hq/tmp-sync-skills/`；**不要放在 `/tmp` 等工作区外路径**，`update_skill` 会拒绝工作区外目录）：
     - 给 `hq` 附带仓库根的 `CHANGELOG.md`（复制到 `<暂存>/hq/CHANGELOG.md`），并确保 `<暂存>/hq/VERSION` 内容为 `<新版本>`（顶层非点文件；若旧归档缺失或不一致则写入 `printf '%s\n' "<新版本>" > <暂存>/hq/VERSION`）；
     - 清除暂存目录内任何 `scope: project` 的安装记录（`rm -f <暂存>/*/.hq-install.json <暂存>/*/.hq-install.sum`），避免把项目元数据混进账号级 Customizations；
     - **同步前核验**：运行 `test -s <暂存>/hq/VERSION && test -s <暂存>/hq/CHANGELOG.md`，确认两个文件都存在且非空后再调用 `update_skill`。
  2. **逐个同步**：对全部 9 个技能依次调用 `update_skill(name=<技能名>, skill_dir=<暂存>/<技能名>)`。
     - 已知行为（形态 A 已实测）：`update_skill` 会自动保留脚本可执行权限与顶层非点文件（如 `VERSION`、`CHANGELOG.md`、`calibration.md`），但会剥离/裁剪 `SKILL.md` 首尾空白且不会保留 `.hq-install.json`（`install.sh --list` / `--update` 与 `metrics.py` 已兼容该情况，`metrics.py` 会回退读取 `<hq>/VERSION` 写入 `plugin_version_at_start`）。
  3. **同步后核验，再清理**：运行 `test -s ~/.gemini/skills/hq/VERSION && test -s ~/.gemini/skills/hq/CHANGELOG.md`，两个文件都要存在且非空，`VERSION` 的内容等于 `<新版本>`；再调用 `lookup_skill("hq")` 确认返回内容已切到新版。任一项不符：对 `hq` 重新 `update_skill` 一次再核验，仍不符就在汇报里写明缺哪个文件、停在哪个版本，不要说已同步完成。核验完再删除暂存目录（`rm -rf <暂存>`）。

## 5. 汇报

1. **版本**：每份副本“旧版本 → 新版本”和路径；若执行了第 4b 步，一并汇报 9 个技能的 `update_skill` 同步结果与 `lookup_skill("hq")` 核验结论。
2. **改了什么**：读升级后副本里的 `CHANGELOG.md`（`<hq>/CHANGELOG.md`，随安装附带；没有时读下载缓存 `~/.hq-orchestrator/v<新版本>/CHANGELOG.md`，`$HQ_CACHE_DIR` 可改），列出旧版本之后各版本的标题；标了“不兼容”“不再支持”“移除”的改动单独写出来。移走的孤儿副本（输出里“移走孤儿副本”）和另存的旧副本（“另存到”）写明路径。
3. **子代理模板和 Codex 放行规则**：`--update` 会把已装的 `hq-t0…t4` 模板和 `hq.rules` 与新版本比较，不同时输出 `注意:`、差异和刷新命令，但不自己改。把提醒转述给用户；用户同意后运行 `install.sh --update --with-agents`（模板，保留文件里填的模型和思考深度）或 `--with-codex-rules`（规则，放行路径沿用原文件），旧文件另存到备份目录。要换模型才用 `install.sh --host <宿主> --with-agents --model-map … --force` 重装。
4. **重复安装**：脚本输出的 `注意:` 提醒原样转述，并给出建议（见 README.zh-CN.md“避免重复安装”）。
5. **生效**：Claude Code 下运行 `/reload-skills` 或重开会话；其他宿主重开会话。本次会话后面的步骤仍按旧版说明执行。
6. **提交**：项目副本有改动时，运行 `git status --short -- <升级过的项目目录>` 列出来，问用户要不要提交（云端会话只读得到提交了的项目副本）。不要自己提交或推送。
