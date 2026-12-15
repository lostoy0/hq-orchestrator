# cli-worker.sh 的 CLI 后端

每个文件 `<cli>.sh` 对应 `cli-worker.sh start --cli <cli>`，由 cli-worker.sh `source` 进来，必须定义：

| 名称 | 作用 |
|---|---|
| `be_argv` | 读 `MODEL`、`EFFORT`、`SANDBOX`、`BRIEF`、`ID`，填数组 `argv`（要执行的命令）；设 `STDIN_SRC=brief`（简报经 stdin 传入）或 `null`；不支持的选项把说明追加到 `NOTES`（写进 `.hq/workers/<id>/notes`）。`argv[0]` 必须是要执行的程序（命令名或可执行文件路径；用 `env NAME=VALUE … <程序>` 开头时，`env` 后面第一个不是选项、不是变量赋值的才是程序）：`start` 在建 worktree 之前检查它装着，没装就以退出码 2 拒绝。`STDIN_SRC=null`（简报经命令行参数传入）时，`start` 还检查参数总长不超过系统上限（Linux 另有单个参数 128KB 的上限），超了以退出码 2 拒绝 |
| `be_isolation` | 读 `SANDBOX`，输出一行“`<实际权限档位> <说明>`”：这个 CLI 在所请求档位下**实际**能做到的隔离，档位取 `read-only`、`workspace-write`、`danger-full-access` 之一。有真正的沙箱或权限模式兜底就写请求的档位；做不到（如没有只限工作区的沙箱）就如实写更宽的档位，说明里写清实际能做什么。cli-worker 在 `start` 时核对：实际权限比请求的宽、本项目又没有授权记录时以退出码 2 拒绝。没有定义这个函数的后端按 `danger-full-access` 处理 |
| `be_usage <out.jsonl>` | 输出一行 JSON：`{"tokens":…,"cost_usd":…,"source":…}`；口径：tokens = input + output + cache_write，不含 cache_read；拿不到填 null |
| `BE_COMMIT`（可选） | 代提交开关。cli-worker 默认对 `workspace-write`、`danger-full-access` 开启（`read-only` 关闭）：CLI 退出码 0 后在 worker 沙箱外把 worktree 里归属内的改动提交到 `hq/<id>`（显式指定 git 目录，禁用钩子、fsmonitor 和签名；密钥类文件名、超大文件、嵌套仓库会被拦），结果记在 `status` 的 `commit` 里。只有确认 worker 一定自己提交干净时才设 `0` |
| `be_cleanup <worktree>`（可选） | worker 退出后（及 `cli-worker.sh stop` 时）调用，用于清理后端产生的临时会话/项目元数据（如 antigravity `--new-project` 的临时项目 JSON） |

约定：
- worker 不需要写 `.git`：有 OS 沙箱的 CLI（codex、dsh、agy）保留沙箱，不为提交放宽；提交统一由 cli-worker 代做。
- sandbox 只有 `read-only`、`workspace-write`、`danger-full-access` 三档；`danger-full-access` 的 `--allow-dangerous` 闸门在 cli-worker.sh 里统一检查。CLI 没有对应档位时选**更保守**的映射，并在 `NOTES` 里写明；实在映射不了就 `return 2`（cli-worker.sh 以退出码 2 拒绝，不建 worktree）。只能映射成更宽的权限时（opencode、cursor、kimi 的 `workspace-write`），不在后端里悄悄放行：`be_isolation` 如实声明实际权限，由 cli-worker 默认拒绝，用户按项目授权（`cli-worker.sh allow-unsandboxed`）后才启动。
- 参数来源和核实状态写在文件头注释里；新增后端要在 `tests/fixtures/fake-cli/` 加假 CLI，并在 `tests/test_cli_worker.sh` 覆盖参数拼装和用量解析；`tests/test_cli_worker_boundary.sh` 会检查每个后端都对三个档位声明了 `be_isolation`。
- 后端里内嵌的 `python3` 一律写 `python3 -I`（隔离模式）：`be_usage` 等在主仓库根或 worktree 里运行，那里与标准库同名的文件（`json.py`、`re.py`…）不能被当成模块加载。
- 生命周期由 cli-worker.sh 统一处理，后端不用管：worker 进程是新进程组的组长，并带着环境变量 `HQ_WORKER_RUN=<本次尝试的标记>`（所有子进程继承），`stop`、`clean` 按进程组、后代和这个标记停掉它们。后端不要清掉或改写这个变量（例如用 `env -i` 启动 CLI），否则自建会话、脱离父进程的后台进程就找不回来。`--verify-cmd`（主会话给的验证命令）也由 cli-worker.sh 运行，后端不要执行 worker 输出里的任何命令。
- `--env-file`、`--label` 由 cli-worker.sh 统一处理，后端不用管：env 文件按数据解析（`KEY=VALUE`，不当脚本执行），只注入 CLI 进程（适合经 claude CLI 接 Kimi 等第三方兼容接口），label 只用于记录。后端可以读 `ENV_FILE` 是否为空来调整参数（如 dsh），但不要自己读它的内容。
