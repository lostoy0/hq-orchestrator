# dispatch.py 的云端后端

每个文件 `<平台>.py` 由 `dispatch.py` 加载，用来在某个平台上启动**云端**会话。本地 CLI 的后端在 `../backends/`，两者分开：没有后端文件的平台没有云端通道。只收能准确指定模型和思考深度的平台；做不到的不写后端。

| 名称 | 作用 |
|---|---|
| `NAME`、`START_TIMEOUT_MIN` | 平台名；启动后多久没有开工标记算“启动不明” |
| `probe(dirs)` | 只探测、不启动任何会话。返回 `ok`、`code`、`message`、`version`、`cwd`（从哪个目录启动） |
| `check(log, text, slug)`（可选） | 平台可能悄悄用错项目时必须有。看 CLI 日志和界面，返回 `None`（还看不出来）、`"ok"`（确认就是 `slug`）或 `(代码, 说明, 只给本机看的细节)`。有它时 `argv` 不能带提示词：`dispatch.py` 等到 `"ok"` 才认领并用键盘输入，发送后再核对。看不出来不能返回 `"ok"`。说明会写进协同分支，不能带电脑名和别的项目名。还要一起提供 `OPEN_S`、`SETTLE_S`、`sent(log)`（CLI 收下提示词没有）、`evidence(log)`（值得留在本机日志里的几行），`probe` 要接受 `checks` |
| `argv(job)` | 返回启动命令的**参数数组**。`job` 有 `slug`（owner/repo，取自本机 origin）、`model`、`effort`、`prompt`、`cli_log` |
| `created(text)` | 从输出或日志里认出“会话已经建出来”，返回会话标识；认不出返回空串 |
| `HOLD`（可选） | `True` 表示开工后本地进程继续连着，直到交付（`--detach` 时除外）；断开后云端会停住的平台用 |
| `EXITS_WHEN_CREATED`（可选） | `True` 表示 CLI 建好会话后自己正常退出，退出后继续等开工标记，不算失败 |
| `MAY_HAVE_STARTED`（可选） | 正则，按去掉空白的输出匹配：CLI 报错退出但会话可能已经建了，记“启动不明” |
| `wake_argv(place, ref, text)`、`woken(place, text, code)`（可选） | 给已有的主会话送一句话的命令；输出和退出码是不是说明已经送到。加了要同时写进 `coord.py` 的 `WAKE` |
| `WAKE_BUSY`（可选） | 正则，按去掉空白的输出匹配：主会话正忙、消息没送进去，过一会儿再送，不算失败 |
| `failure(text)` | 输入是去掉空白的终端输出，只会给界面输出，不给 CLI 日志；认出已知的失败，返回 `(代码, 说明)`；认不出返回 `None` |

约定：
- 开工只认协同分支上的开工标记，不认 CLI 的输出；CLI 退出不等于任务完成。
- `failure` 命中而 `created` 也命中时，`dispatch.py` 记成“启动不明”，因为云端可能已经在跑。
- 断开一律是对本地进程组发 SIGKILL，不发 Ctrl-C。伪终端、终端查询应答、超时、日志由 `dispatch.py` 统一处理。
- 不自动确认信任框、登录框和付费提示，不换模型，不降思考深度。
- 文件头写清哪些实测过、版本和日期，哪些没有。新增后端要在 `tests/fixtures/fake-cloud/` 加假 CLI，并加进 `coord.py` 的 `CLOUD`。
