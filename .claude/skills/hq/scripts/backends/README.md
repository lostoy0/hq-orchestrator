# cli-worker.sh 的 CLI 后端

每个文件 `<cli>.sh` 对应 `cli-worker.sh start --cli <cli>`，由 cli-worker.sh `source` 进来，必须定义：

| 名称 | 作用 |
|---|---|
| `be_argv` | 读 `MODEL`、`EFFORT`、`SANDBOX`、`BRIEF`、`ID`，填数组 `argv`（要执行的命令）；设 `STDIN_SRC=brief`（简报经 stdin 传入）或 `null`；不支持的选项把说明追加到 `NOTES`（写进 `.hq/workers/<id>/notes`） |
| `be_usage <out.jsonl>` | 输出一行 JSON：`{"tokens":…,"cost_usd":…,"source":…}`；口径：tokens = input + output + cache_write，不含 cache_read；拿不到填 null |
| `BE_COMMIT`（可选） | 代提交开关。cli-worker 默认对 `workspace-write`、`danger-full-access` 开启（`read-only` 关闭）：CLI 退出码 0 后在 worker 沙箱外把 worktree 剩余改动提交到 `hq/<id>`（禁用钩子和签名）。只有确认 worker 一定自己提交干净时才设 `0` |
| `be_cleanup <worktree>`（可选） | worker 退出后（及 `cli-worker.sh stop` 时）调用，用于清理后端产生的临时会话/项目元数据（如 antigravity `--new-project` 的临时项目 JSON） |

约定：
- worker 不需要写 `.git`：有 OS 沙箱的 CLI（codex、dsh、agy）保留沙箱，不为提交放宽；提交统一由 cli-worker 代做。
- sandbox 只有 `read-only`、`workspace-write`、`danger-full-access` 三档；`danger-full-access` 的 `--allow-dangerous` 闸门在 cli-worker.sh 里统一检查。CLI 没有对应档位时选**更保守**的映射，并在 `NOTES` 里写明；实在映射不了就 `return 2`（cli-worker.sh 以退出码 2 拒绝，不建 worktree）。
- 参数来源和核实状态写在文件头注释里；新增后端要在 `tests/fixtures/fake-cli/` 加假 CLI，并在 `tests/test_cli_worker.sh` 覆盖参数拼装和用量解析。
- `--env-file`、`--label` 由 cli-worker.sh 统一处理，后端不用管：env 文件在 `run.sh` 里注入 CLI 进程（适合经 claude CLI 接 Kimi 等第三方兼容接口），label 只用于记录。
