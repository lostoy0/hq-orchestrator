# 按计划执行（`/hq --backlog`，可选）

本文件由 `SKILL.md` 第 0 步按需读取。文中“第 N 步”指 `SKILL.md` 的步骤；铁律、质量门槛、停止条件和授权表以 `SKILL.md` 为准，这里不重复。

`/hq-plan` 产出的计划清单（`<docs_root>/plan/backlog.json`，格式见 `references/backlog-schema.md`）可以直接执行。
- **进入**：`/hq --backlog [清单路径] [版本或任务编号，如 R1、B-003,B-004]`，或目标里明确说执行计划里的版本或任务（如“执行 R1”）。路径默认取 PLAYBOOK `docs_root`（没写就是 `docs/`）下的 `plan/backlog.json`；没给版本时取第一个还有 `todo` 任务的版本。可以和 `--stay`、`--assist` 连用。
- **先检查**：运行 `python3 <scripts 目录>/backlog-check.py <清单路径> --prd <需求文档>`（需求文档取清单 `based_on.prd` 指的文件；没有需求文档才不带，这时输出写“需求来源：未核对”，汇报里照提）。选中范围内有错误就不执行，汇报错误并建议运行 `/hq-plan` 补全；需求文档的 P0 没进清单这类不带版本的错误也算在选中范围内；错误只在其他版本时照常执行，汇报里提一句。
- **`hold` 任务从不派发**：它们在等别人的决定（如客户确认范围变更），不进任务图，也不因为“被依赖”而纳入本批（`backlog-check.py` 已把依赖 hold 任务的情况报成错误）。汇报里单列“暂缓（等待中）”：编号、标题、`hold_reason`。用户说已确认时，把状态改回 `todo` 再派发；用户说不做时改成 `dropped`。
- **第 2 步**：选中的 `todo` 任务就是任务图；依赖的任务还不是 `done` 的一并纳入本批（`dropped` 的不纳入）。仍按第 2 步打包小任务、拆大任务，拆出的子任务编号写成 `B-003a`、`B-003b`，只记台账、不写进清单。`owns` 写的是模块编号时，侦察时落到具体文件。任务的 `acceptance`、`verify_level`、`verify_cmd` 直接作为说明里的验收标准和验证。有 `ready_after` 的任务在里程碑就绪前不派发（就绪与否问 `owner`，或看用户是否已告知）；`needs_human` 的任务按第 4 步第 0 条处理。写了 `must_local` 的任务只在用户的电脑上跑，不交给云端子会话；打包时把这个字段原样带进计划 JSON。
- **第 3 步**：清单里的 `tier` 只是计划时的预估。按当前代码重新打分选档（规则 9、12 和“指定模型时的思考深度”照常用，旧清单里因 `bias:+1` 从 T3 上调到 T4 的按 T3 重新判断）；task 记录写 `plan_tier`（清单里的档位），和实际选的档位不同时在 notes 写一句原因。
- **第 8 步之后**：回写清单：任务 `status` 改成 `done` 或 `blocked`（拆开的任务等子任务全部完成才算 `done`），填 `run_id`、`branch`，更新顶层 `updated`；再跑一次 `backlog-check.py`（同样带 `--prd`），随本批改动一起提交。清单以外的新任务不写进清单，记进台账；要改计划时建议用户运行 `/hq-plan`。
- **版本收口**：版本里的发布检查任务（`verify_level: e2e`，依赖本版本其余任务，最后做）跑冒烟时，沿用项目已有的冒烟入口和回滚记录，先跑 `python3 <scripts 目录>/stage-status.py --docs <docs_root> --smoke-check <版本> --candidate <候选提交或构件> --env <环境> --scope <范围>`：`reuse` 直接引用已有的通过结果，`rerun` 只补跑它列出的范围，跑完用 `--record-smoke`（带 `--entry`、`--result`、`--rollback`）记下。只在已经在跑的环境上冒烟，不部署；发布后的回执按 `/hq-launch` 记。
- 没有清单、目标又是“规划”“排期”这类时，不自动转成 `/hq-plan`，按普通目标处理，汇报里可以建议它。
