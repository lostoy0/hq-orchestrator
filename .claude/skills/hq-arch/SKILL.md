---
name: hq-arch
description: HQ 架构阶段。仅在用户显式输入 /hq-arch 时使用：根据需求文档、设计稿和现有代码，做技术架构设计和详细技术设计，产出带全景架构图（系统上下文、容器、组件、数据、关键流程、部署）的架构文档、详细设计文档和架构决策记录，交付前由开发、安全、测试等角色评审，评审轮次有上限。用户只是提到“架构”“技术方案”时不要自动使用。
argument-hint: "[补充说明] [--stack <技术偏好>] [--only arch|detailed] [--convert] [--ask] [--review-only] [--rounds N] [--panel 角色,…]"
disable-model-invocation: true
license: "Apache-2.0 with Commons Clause v1.0 (https://github.com/lostoy0/hq-orchestrator/blob/main/LICENSE)"
---

# HQ 架构阶段（/hq-arch）

把需求变成能直接开工的技术方案：系统由哪些部分组成、怎么连、数据怎么存、关键流程怎么走、跑在哪里、每个重要选择为什么这么定。**图要让人一眼看懂全景；方案要一个人维护得了，不为不存在的需求过度设计。本阶段不写产品代码。**

## 先读

1. 找 hq 技能目录 `<hq>`：本文件同级的 `../hq/`（里面有 `SKILL.md`）；没有就读 `~/.hq/skill-path`；再没有就用 shell 查找：`find ~/.claude/skills ~/.claude/plugins ~/.agents/skills ~/.codex/skills ~/.dsh/skills ~/.config/opencode/skills ~/.cursor/skills ~/.gemini/config/skills ~/.gemini/config/plugins ~/.gemini/antigravity-cli/skills ~/.gemini/skills ~/.gemini/extensions/hq-orchestrator/skills .claude/skills .agents/skills .codex/skills .dsh/skills .opencode/skills .cursor/skills .gemini/skills -path '*hq/SKILL.md' 2>/dev/null | head -1`，取其目录。
2. 读 `<hq>/SKILL.md`（主流程：本次运行按它执行）、`<hq>/references/stages/common.md`（阶段通用规则）、`<hq>/references/roles/architect.md`，以及本文件同级的 `diagram-style.md`（画图规范）、`template-architecture.md`、`template-detailed.md`、`template-adr.md`。
3. 台账头部写 `stage: arch`。

## 参数

- 命令后面的文字：补充说明（如“只用 Serverless”“预算每月 50 美元以内”“一个人维护”），作为约束写进台账头部和架构文档第 1 章。
- `--stack <偏好>`：技术栈偏好（如 `nextjs,postgres`）。与需求或约束冲突时按 `common.md` 第 6 节的优先级取舍，在 ADR 里写明。
- `--convert`：已有技术设计不是本模板格式时，按本模板重写（默认是接管）。
- `--only arch|detailed`：只做架构设计，或只在已有架构上补详细设计。
- `--ask`、`--review-only`、`--rounds N`、`--panel 角色,…`：见 `common.md` 第 4–6 节。默认评审团：`engineer`、`security`、`qa`；有部署、高可用或成本约束时加 `ops`（最多 4 个）。

## 1. 输入

在 `docs_root`（`common.md` 第 2 节）和仓库里找：需求文档（含需求索引）、设计稿和原型、竞品调研、已有架构文档和 ADR、README，以及现有代码（技术栈、目录结构、依赖、部署配置、CI）。

| 情况 | 做法 |
|---|---|
| 有需求文档 | 正常设计；先运行 `doc-check.py prd`，有错误照常设计，把错误列进“假设与待确认”，汇报里建议先修需求文档 |
| 没有需求文档，只有想法或设计稿 | 可以设计，但先由侦察任务整理一份需求索引写进架构文档第 1 章，并在“假设与待确认”写明“需求未经评审”；汇报里建议运行 `/hq-prd` |
| 已有代码 | 以现有架构为起点：先画出现状，改动要写迁移路径；不为了“更好看”推倒重来，除非需求做不到 |
| 已有架构或技术设计文档，但不是本模板格式 | 按 `common.md` 第 10 节**接管**：先建或读对应表 `hq-artifacts.json`，再做接管评审（按完成标准判断内容，不看格式），把结果用 `stage-status.py --record-audit` 记下；已冻结的只写提案，没冻结的在原文件里按原结构补缺口，编号照用；ADR 和接口、数据契约照原样接管。缺的图（上下文、容器、部署等）可以作为补充文件加在原目录里，不改原文件结构。只有带 `--convert` 时才按本模板重写 |
| 已有按本模板写的架构文档 | 补全模式：按完成标准和 `doc-check.py arch` 找缺项；已有 ADR 不改写，要推翻时新写一条并把旧的标“已替代” |
| 什么都没有，命令后面也没写 | 问用户一句：“要设计架构的产品是什么？一两句话描述，或给需求文档路径。”这是本阶段唯一需要等用户的输入 |

## 2. 任务图（hq 主流程第 2 步按这个模板拆）

| 步 | 内容 | kind | 典型档位 | 依赖 |
|---|---|---|---|---|
| a1 侦察 | 只读：读需求、设计和代码，产出约束清单（规模、性能、合规、预算、团队）、质量属性优先级、现有技术栈和结构、需要外部服务的地方、候选的关键选择 | research | T2（已有大型代码库时 T3） | - |
| a2 关键选择调研 | 对 a1 列出的关键选择（如数据库、部署方式、实时通信方案），每个选择一个只读任务并行，比较 2–3 个选项的成熟度、成本、维护负担、和需求的匹配度；查官方文档和定价，按 `common.md` 第 7 节标来源（不能联网时按 `<hq>/references/blockers.md` 先补救，用户明确同意后才只凭模型知识写，并标“未核实”） | research | T2 | a1 |
| a3 架构设计 | 按模板写 `tech/architecture.md` 全部 12 章和各章的图（按 `diagram-style.md`），每个关键选择写一条 ADR | docs | T4 | a1、a2 |
| a4 详细设计 | 按模板写 `tech/detailed-design.md`；模块多时按模块并行，每个任务只写自己的 `### M-xx` 一节，接口和数据模型由一个任务统一写 | docs | T3 | a3 |
| a5 检查 | 主会话运行 `python3 <hq>/scripts/doc-check.py arch <architecture.md> --detailed <detailed-design.md> --prd <需求文档>`，有错误就交回对应任务修改，直到没有错误；能渲染 Mermaid 时按 `diagram-style.md` 最后一节渲染并查看每张图 | - | - | a3、a4 |
| a6 评审 | 评审团并行，按 `common.md` 第 5 节 | review | 按角色卡 | a5 |
| a7 修改与复核 | 按分诊结果修改，再跑一次 a5；第 1 轮有 blocker 或 major 时做第 2 轮评审 | docs / review | 同 a3 / a6 | a6 |

- a3 是全阶段分量最重的一步，给它最强的档位；主会话按 `common.md` 第 6 节的优先级复核 a3 的技术选型后再派 a4。带 `--ask` 时，把属于 `D-xx` 的选择（比如会显著影响每月成本或绑定某个云厂商的）在 a3 之后先问。
- 产品小（模块少于约 4 个）时，a3、a4 合成一个任务。
- `--only detailed`：跳过 a2、a3，a1 只读已有架构文档。

## 3. 设计规则（写进 a3、a4 的说明）

**取舍**
- 先满足约束和非功能需求，再谈优雅。按质量属性优先级做取舍，写进 ADR。
- 默认选成熟、托管、一个人能维护的方案：能用托管数据库、托管认证、对象存储、平台自带的部署就不自己搭；能单体就不拆微服务，除非约束要求。
- 和现有代码一致优先；引入新技术要有 ADR 说明为什么现有的不行。
- 高风险、不确定的技术点写进第 11 章“风险与待验证”，写明怎么验证；`/hq-plan` 会把它们排成先行的调研任务。

**模块**（第 4 章）
- 每个模块职责单一，写清只做什么、不做什么；依赖方向清楚，没有循环依赖；每份数据只有一个拥有者模块。
- 共享的接口、类型、数据模型单独说明，方便计划阶段拆成前置任务。

**图**：按 `diagram-style.md`：一张图一层，节点不超过 15 个，子图画边界，连线写标签，统一配色。第 2、3、5、6、7 章都要有图；每个 P0 核心流程一张时序图。

**需求映射**（第 9 章）：每个 P0、P1 功能和每个非功能需求都要落到模块上。

**详细设计**：接口写方法、路径、请求、响应、错误、权限、关联需求；数据模型写字段、类型、约束、索引和迁移策略；安全写认证授权流程和密钥放在哪（不写值）；测试策略写清各层测什么。

**ADR**：放在 `tech/adr/NNNN-<短名>.md`，按 `template-adr.md`；每条至少两个选项，写清代价和以后什么情况要重新考虑。

## 4. 完成标准（自检和评审都按这个清单）

1. `doc-check.py arch`（带 `--detailed` 和 `--prd`）没有错误；每条警告都已改掉，或在“假设与待确认”里写明理由。
2. 约束和质量属性优先级写清，技术选型能追溯到它们。
3. 六类图齐全（上下文、容器、复杂容器的组件、数据、每个 P0 核心流程的时序、部署），符合 `diagram-style.md`；渲染检查过，或评审记录里写明未渲染。
4. 每个模块职责单一、依赖无环、数据有唯一拥有者；共享接口和数据模型单独列出。
5. 每个 P0、P1 功能和每个非功能需求都落到了模块上。
6. 每个重要选择有 ADR，至少两个选项；用到的外部服务写了费用和替代方案。
7. 非功能设计覆盖性能、可用性、安全、隐私、可观测、成本，每项引用对应的 NFR。
8. 详细设计覆盖每个模块、全部接口、数据模型和迁移、安全、可观测、测试策略、配置项（不含密钥的值）。
9. 风险和待验证项写明了验证方法。
10. 评审：没有未解决的 blocker；评审记录已写进 `reviews/arch-<YYYYMMDD>.md`。

## 5. 交付与汇报

- 产物（`tech/architecture.md`、`tech/detailed-design.md`、`tech/adr/`）在 `hq/<任务id>` 分支上，按 PLAYBOOK 授权合并（`common.md` 第 1 节）。
- run 记录写 `common.md` 第 8 节的阶段字段。
- 汇报（按 hq 主流程第 10 步，再加以下内容）：一段话的架构概要和容器视图（直接贴 Mermaid 源码，能渲染的界面会显示成图）；技术选型表；每月成本估算；评审轮次、各级问题数、未解决项；待决定事项 `D-xx` 和其他假设；下一步：运行 `/hq-plan` 拆成版本计划（还没有设计稿时，可以先跑 `/hq-design`）。
