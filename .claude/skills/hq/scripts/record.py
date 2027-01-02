#!/usr/bin/env python3
"""记录命令：派发时整批登记，收尾从 worker 状态、git、门禁和审核记录补事实，主会话只填判断类字段。

  record.py register --run <run_id> [--runs .hq/runs] --file <批次.json|-> [--repo .]
  record.py register --run <run_id> --retry <任务号> [--tier T3 --model … --effort … --reason …]
  record.py mark     --run <run_id> --task <任务号,…> [--dispatched] [--exited] [--claimed DONE|PARTIAL]
                     [--items a,b] [--remaining c] [--accepted | --rejected] [--commit <sha> | --no-changes]
                     [--blocked <原因>] [--flags <标记,…>] [--minutes <分钟>] [--review-start] | --cancelled | --handed-off
  record.py ready    --run <run_id> [--repo .] [--integration hq/integration]
  record.py status   --run <run_id> [--repo .] [--integration hq/integration]
  record.py finish   --run <run_id> --file <判断.json|-> [--repo .] [--integration hq/integration]
  record.py late     --run <run_id> --task <任务号> [--stage integration|user --severity major|minor] [--correction]
                     --note <一句话>
  record.py close    --run <run_id> --file <run 判断.json|->
  record.py decision [--run <run_id>] [--runs .hq/runs] [--file <决策.json|->] | --category <类别> --context <背景>
                     --option <备选>… --chosen <选择> --rationale <理由> [--scope batch|task] [--task <任务号>]
                     [--reversible | --irreversible] [--rollback-hint <回滚提示>]
  record.py decision --list [--run <run_id> | --all-runs] [--category <类别>] [--task <任务号>] [--markdown]
  record.py ledger   --run <run_id> [--write .hq/LEDGER.md]
  record.py show     --run <run_id> [--task <任务号>]

登记（register）：批次顶层必须写 project 和 host（同一 run 后面的批次可省略）。一批任务一次登记，任务号含主会话自己做的（channel main）、派生的审核和重试。每项写归属（owns）、
授权（auth）、基线（base）、验收引用（acceptance）、依赖（deps），F 会话或打包任务可写 items（逐项交付的子项编号）。
每项还要写 score（5 维打分），缺了只告警、照常登记。
登记表在 <runs>/<run_id>.tasks.json（不进复盘统计，中断后用 show 按任务号读回）。没有前置依赖的任务登记时打派发
时间戳；有依赖或写了 "queued": true 的，真正派发时用 mark --dispatched 打。这一批还没有记录时顺带 --start-run。

交付状态（S2）：进程退出（exited）、已提交（committed）、声明交付（claimed: DONE/PARTIAL）、已验收（accepted）、
提交已集成（integrated）分开记。只有自身验收通过、且验收的那个提交已是集成分支的祖先（没有改动的任务验收通过即可）
才算完成、才解锁后继；部分交付逐项算（items），没做完的（remaining）回流。ready 列出可以派发的后继和要回流的项。
没开工就取消的记 --cancelled，还在做、交给下一批的记 --handed-off：这两种不用 finish，close 也不算进应结案数；
已经开工又中止的照常 finish（review_outcome=failed）。重新开工用 mark --dispatched 或 register --retry。

收尾（finish）：每个任务合入或放弃的同一回合就收尾它（也接受一次传多个）。主会话只填判断类字段（见 JUDGEMENT）；事实字段（档位、通道、用时、尝试次数、
越界、审核轮数、交付状态、时间戳……）由脚本从登记表、worker 目录、门禁输出（gate：merge-gate.py check 的 JSON）、
审核记录（review，格式见 references/review-protocol.md；没传而 .hq/reviews/<任务号>.json 存在就直接读，手填的比它少就拒绝）
补，主会话传了就拒绝。issues、drift、user_corrections 必须写全。审核任务只写自己这一轮；found_issues 的来源任务必须是本 run
登记过的非审核任务，在别的 run 时写 <run_id>/<task_id>。写入前用 metrics.py 的同一套规则校验，
有问题整批不写。同一任务再收尾时写一条带全部字段的完整修订。顺带返回运行中告警（alerts）。

事后（late）：收尾之后（包括以前的 run）才发现的问题记到引入它的任务头上，用户事后的纠正同样；追加完整修订，不改旧行。

收口（close）：主会话只填 run 的判断类字段；run_id、project、host、起止时间、wall_min、tasks、起始版本由脚本填，
先按登记表里的任务号跑 metrics.py --check-run 的同一套检查，并核对已合入的任务记了 integrated=true、独立审核都有轮数、
判断类字段没漏，全部通过才写入。capability_gaps 必须写（没有缺口写 []）。有问题退出码 1；执行 /hq --handoff 前也要先通过这一步。

台账（ledger）：任务表由登记表和记录渲染，写在台账的 <!-- hq:tasks --> 与 <!-- /hq:tasks --> 之间；存在 <!-- hq:decisions --> 与 <!-- /hq:decisions --> 时，一并渲染本 run 的自主决策摘要（来自 .hq/decisions.jsonl），其余手写区不动。
决策（decision）：结构化记录常规战术自主决策到 .hq/decisions.jsonl（随 runs-persist.sh 持久化）；close 未显式传 decisions 时按本 run 日志条数回填。

只用标准库。退出码：0 成功；1 校验没通过（finish、close 都什么都没写）；2 输入错误。
"""
import argparse
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = "hq-tasks/1"
DECISION_SCHEMA = "hq-decision/1"
DECISION_CATEGORIES = ("batch_plan", "tier_selection", "rework_or_reclaim", "review_triage", "derived_task",
                       "test_recovery", "merge_cleanup", "persistence", "watch_control", "other")
DECISION_KEYS = {"schema", "timestamp", "run_id", "scope", "task_id", "category", "context", "options_considered",
                 "chosen", "rationale", "reversible", "rollback_hint"}
MARK_BEGIN, MARK_END = "<!-- hq:tasks -->", "<!-- /hq:tasks -->"
DEC_BEGIN, DEC_END = "<!-- hq:decisions -->", "<!-- /hq:decisions -->"


def _load(name, fn):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, fn))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


metrics = _load("hq_metrics", "metrics.py")

# fields a task is registered with (派发时已定)
REG_FIELDS = {"task_id", "title", "kind", "risk", "tier", "plan_tier", "model", "effort", "channel", "verify_level",
              "est_min", "owns", "auth", "base", "acceptance", "deps", "worker_id", "worker_dir", "branch", "assist",
              "score", "tier_score", "flags", "parent", "items", "queued", "shard_group", "task_type", "units_planned",
              "host_model", "chain", "fixes_task"}
REG_REQUIRED = ("task_id", "title", "kind", "risk", "tier", "channel", "verify_level", "acceptance")
# fields only the main session can judge
JUDGEMENT = {"task_id", "verify_pass", "verify_evidence", "issues", "review_outcome", "user_corrections",
             "user_manual_adjust", "drift", "drift_note", "notes", "handoffs", "derived_tasks", "checkpoints",
             "found_issues", "followups", "tokens", "cost_usd", "cost_missing_reason", "tokens_incl_cache_read", "independent_review",
             "review_rounds", "severity_by_round", "review_wait_min", "external_min", "flags", "units_actual",
             "test_scope", "test_min", "rework_rounds", "gate", "review"}
RUN_JUDGEMENT = {"goal", "integration_pass", "decisions", "autonomy_stops", "throttle_events", "max_concurrency",
                 "critical_path_min", "capability_gaps", "plugin_version", "standing_seq", "from_recommendation",
                 "recommended_next", "concurrency_limit", "target_shard_min", "reserved_slots", "max_overhead_ratio",
                 "assist_disabled", "notes", "stage", "stage_mode", "stages_run", "open_assumptions"}
SEV_LETTER = {"critical": "C", "blocker": "C", "high": "H", "major": "H", "medium": "M", "low": "L", "minor": "L",
              "c": "C", "h": "H", "m": "M", "l": "L"}
STATES = ("PLANNED", "READY", "RUNNING", "REVIEW", "PARTIAL", "DONE", "FAILED", "BLOCKED", "CANCELLED",
          "HANDED_OFF")
CHECKS = 1     # 登记表带这个数的 run 是按现在的必填规则开始的；更早的 run 补记时缺新字段只提醒
CLOSED = {"cancelled": "CANCELLED", "handed_off": "HANDED_OFF"}   # 登记表 closed_as → 状态：不在本 run 收尾


def die(msg, code=2):
    print("record.py: " + msg, file=sys.stderr)
    sys.exit(code)


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s):
    if not isinstance(s, str) or not s.strip():
        return None
    try:
        return datetime.strptime(s.strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def minutes(a, b):
    ta, tb = parse_ts(a), parse_ts(b)
    if ta is None or tb is None or tb < ta:
        return None
    m = (tb - ta).total_seconds() / 60.0
    return int(m) if m == int(m) else round(m, 1)


def _fmt_min(m):
    if m is None:
        return None
    m = round(float(m), 1)
    return int(m) if m == int(m) else m


def _add_min(a, b):
    if a is None and b is None:
        return None
    return _fmt_min((a or 0) + (b or 0))


def _parse_minutes(s):
    try:
        v = float(s)
    except (TypeError, ValueError):
        die("--minutes 应是 ≥ 0 的数字：%s" % s)
    if not math.isfinite(v) or v < 0:
        die("--minutes 应是 ≥ 0 的数字：%s" % s)
    return _fmt_min(v)


def read_input(path):
    try:
        text = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
        return json.loads(text)
    except OSError as e:
        die("读不了 %s：%s" % (path, e))
    except ValueError as e:
        die("%s 不是合法 JSON：%s" % (path, e))


def read_text(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return None


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            v = json.load(fh)
        return v if isinstance(v, dict) else None
    except (OSError, ValueError):
        return None


def atomic_write(path, text):
    d = os.path.dirname(path) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".record-", dir=d)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


def git(repo, *args):
    try:
        r = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True,
                           env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except OSError:
        return 127, ""
    return r.returncode, r.stdout.strip()


def resolve(repo, ref):
    if not repo or not isinstance(ref, str) or not ref.strip() or ref.startswith("-"):
        return None
    rc, out = git(repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
    return out if rc == 0 and re.match(r"^[0-9a-f]{40,64}$", out) else None


# ---------- registry ----------
def reg_path(a):
    return os.path.join(a.runs, a.run + ".tasks.json")


def jsonl_path(a):
    return os.path.join(a.runs, a.run + ".jsonl")


def load_reg(a, must=True):
    p = reg_path(a)
    if not os.path.exists(p):
        if must:
            die("run %s 还没有登记表（%s）：派发时先 register" % (a.run, p))
        return None
    reg = read_json(p)
    if not reg or reg.get("schema") != SCHEMA or not isinstance(reg.get("tasks"), dict):
        die("%s 不是 %s 登记表；不要手改它" % (p, SCHEMA))
    return reg


def save_reg(a, reg):
    atomic_write(reg_path(a), json.dumps(reg, ensure_ascii=False, indent=2) + "\n")


def all_item_ids(reg):
    return {i: tid for tid, t in reg["tasks"].items() for i in t.get("items") or []}


def new_delivery():
    return {"exited": None, "committed": None, "claimed": None, "claimed_at": None, "review_started_at": None,
            "accepted": None, "no_changes": False, "commit": None, "items": {}, "remaining": [], "blocked": None}


def find_task(a, reg, ref, batch=None, recorded=False):
    """(run id, task id, task) that `ref` names: a task of this run, or "<run_id>/<task_id>" of another one. The one
    reading of chain, fixes_task and found_issues[].origin_task_id. recorded: in another run, a finished task only."""
    here = dict(batch or {}, **reg["tasks"])
    if ref in here:
        return a.run, ref, here[ref]
    for n, c in enumerate(ref):                      # a task_id may hold "/" itself, so try every split
        if c == "/" and metrics.valid_run_id(ref[:n]):
            rid, tid = ref[:n], ref[n + 1:]
            known = reg["tasks"] if rid == a.run else run_rows(a, rid)
            if tid not in known and not recorded and rid != a.run:
                known = (read_json(os.path.join(a.runs, rid + ".tasks.json")) or {}).get("tasks") or {}
            if tid in known:
                return rid, tid, known[tid]
    return None, None, None


def fixes_check(a, reg, t, batch):
    """(problems, warnings) of `fixes_task`, the merged task whose problem this new task repairs. `chain` is for repairs
    before the merge, which continue its review rounds; here the problem got past review and belongs in a late record."""
    ref, tid = t.get("fixes_task"), t.get("task_id", "?")
    if ref is None:
        return [], []
    if not isinstance(ref, str) or not ref.strip() or ref in (tid, "%s/%s" % (a.run, tid)):
        return ["%s 的 fixes_task 应是引入问题的那个任务（<run_id>/<task_id>），不能是自己" % tid], []
    if t.get("chain") == ref:
        return ["%s 的 chain 和 fixes_task 写了同一个任务，只留一个：合入前按审核意见返修写 chain，合入后才发现问题写 fixes_task" % tid], []
    rid, src, row = find_task(a, reg, ref, batch)
    if row is None:
        return [], ["%s 的 fixes_task=%s 找不到：那个 run 的记录先取回本机（runs-persist.sh fetch）；真查不到来源就在台账写明" % (tid, ref)]
    return [], ["%s 修的是 %s 合入后的问题，给来源任务补记（还没记的话）：python3 %s late --runs %s --run %s --task %s --stage <integration|user> "
                "--severity <major|minor> --note <一句话>" % (tid, ref, os.path.abspath(__file__), a.runs, rid, src)]


def high_reason(reg, t):
    """Claude Code starts every tier at opus/medium at most; opus/high says why it was needed."""
    cli, _, name = str(t.get("model") or "").lower().rpartition(":")
    why = t.get("flags") if isinstance(t.get("flags"), list) else []
    if reg.get("host") != "claude-code" or cli not in ("", "claude", "claude-code") or "opus" not in name or t.get("effort") != "high" \
            or any(x == "escalation:high" or x.startswith("bias:+1(effort") for x in why if isinstance(x, str)):
        return []
    return ["%s 用 opus/high 却没写原因：反复解决不了才升的补 escalation:high，选档上调的补 bias:+1(effort)"
            "（record.py mark --run %s --task %s --flags <标记>；calibration.md 规则 5、9）" % (t["task_id"], reg["run_id"], t["task_id"])]


def chain_problems(a, reg, t, batch):
    """`chain` names the task whose review findings this one repairs; it must lead to a known task."""
    ref, tid = t.get("chain"), t.get("task_id", "?")
    if ref is None:
        return []
    if t.get("kind") == "review":
        return ["%s 是审核任务，不写 chain：chain 写在返修任务上" % tid]
    if not isinstance(ref, str) or not ref.strip() or ref in (tid, "%s/%s" % (a.run, tid)):
        return ["%s 的 chain 应是它返修的那个任务号（在别的 run 时写 <run_id>/<task_id>），不能是自己" % tid]
    src = find_task(a, reg, ref, batch)[2]
    if src is None:
        return ["%s 的 chain=%s 找不到这个任务：在别的 run 时写 <run_id>/<task_id>，那个 run 的记录要先取回本机（runs-persist.sh fetch）" % (tid, ref)]
    return ["%s 的 chain=%s 是审核任务：写被返修的那个任务" % (tid, ref)] if src.get("kind") == "review" else []


def validate_task(t, known):
    if not isinstance(t, dict):
        return ["任务项应是对象"]
    probs = ["%s 缺 %s" % (t.get("task_id", "?"), k) for k in REG_REQUIRED if t.get(k) in (None, "")]
    unknown = sorted(set(t) - REG_FIELDS)
    if unknown:
        probs.append("%s 有不认识的字段 %s（事实字段由脚本补，判断类字段收尾时填）" % (t.get("task_id", "?"), "、".join(unknown)))
    for k in ("kind", "risk", "tier", "channel", "verify_level"):
        v = t.get(k)
        if v is not None and v not in metrics.ENUMS[k]:
            probs.append("%s 的 %s=%s 不在 %s 里" % (t.get("task_id", "?"), k, json.dumps(v, ensure_ascii=False),
                                                   "/".join(sorted(metrics.ENUMS[k]))))
    if t.get("plan_tier") is not None and t["plan_tier"] not in metrics.ENUMS["tier"]:
        probs.append("%s 的 plan_tier 不是 T0–T4" % t.get("task_id"))
    for k in ("owns", "deps", "items", "flags"):
        v = t.get(k)
        if v is not None and not (isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)):
            probs.append("%s 的 %s 应是字符串数组" % (t.get("task_id", "?"), k))
    if t.get("owns") is None and t.get("kind") in ("code", "config", "docs"):
        probs.append("%s 是改文件的任务，要写 owns（归属文件）" % t.get("task_id", "?"))
    est = t.get("est_min")
    if est is not None and (isinstance(est, bool) or not isinstance(est, (int, float)) or est < 0):
        probs.append("%s 的 est_min 应是 ≥ 0 的数字" % t.get("task_id", "?"))
    for d in t.get("deps") or []:
        if d not in known:
            probs.append("%s 依赖的 %s 不是已登记的任务或子项" % (t.get("task_id", "?"), d))
    return probs


def missing_effort(t):
    """True when a task names a concrete (non-inherit/non-unknown) model but omits a valid effort."""
    m = t.get("model")
    return (isinstance(m, str) and m.strip().lower() not in ("", "inherit", "unknown")
            and not metrics.VALID["effort"](t))


def take_effort(t):
    """A model name with "/" and no effort: take a misspelled effort out of it, in place. Returns (warning, problem);
    a name with nothing to take out is a problem, it would be reported as "<model>/unknown"."""
    m = t.get("model")
    if not isinstance(m, str) or "/" not in m or metrics.VALID["effort"](t):
        return None, None
    model, effort = metrics.split_effort(m, None)
    if effort is None:
        return None, "%s 的 model=%s 没写 effort：补上实际的思考深度，不能指定深度的模型写 none" % (t.get("task_id", "?"), m)
    t["model"], t["effort"] = model, effort
    return "%s 的 model=%s 把思考深度拼进了模型名，已拆成 model=%s、effort=%s：以后分开写" % (
        t.get("task_id", "?"), m, model, effort), None


def real_model(t, default):
    """Replace model=inherit by the model of the main session, in place ("inherit" says which rule picked the model, not
    which one ran). Returns a problem when that is not known."""
    own = t.pop("host_model", None)
    if not isinstance(t.get("model"), str) or t["model"].strip().lower() != "inherit":
        return None
    m = own or default
    if not isinstance(m, str) or m.strip().lower() in ("", "inherit", "unknown"):
        return "%s 的 model=inherit 看不出实际模型：在批次顶层或这个任务上写 host_model（主会话自己的模型，可写成 <模型>/<深度>）" % t.get("task_id", "?")
    t["model"] = m.strip()
    if not metrics.VALID["effort"](t) or t["effort"].strip().lower() == "inherit":
        t["model"], t["effort"] = metrics.split_effort(t["model"], None)
    t["flags"] = sorted(set(t.get("flags") or []) | {"model:inherit"})
    return None


def cmd_register(a):
    reg = load_reg(a, must=False)
    if a.retry:
        if reg is None or a.retry not in reg["tasks"]:
            die("%s 还没有登记，不能重试" % a.retry)
        t = reg["tasks"][a.retry]
        new = {"task_id": a.retry, "model": a.model, "effort": a.effort}
        prob = real_model(new, reg.get("host_model"))
        if prob:
            die(prob)
        a.model, a.effort = new["model"], new.get("effort")
        warn, _ = take_effort(new)
        if warn:
            a.model, a.effort = new["model"], new["effort"]
        ts = now()
        wf = worker_facts(t)
        if t.get("reported_min") is not None:
            t["attempt_min"] = _add_min(t.get("attempt_min"), t["reported_min"])
            t["reported_min"] = None
        elif wf.get("minutes") is not None:
            t["attempt_min"] = _add_min(t.get("attempt_min"), wf["minutes"])
            t["active_min"] = 0
        elif t.get("active_started_at"):
            seg = minutes(t["active_started_at"], ts)
            if seg is not None:
                t["active_min"] = _add_min(t.get("active_min"), seg)
        elif t.get("active_min") is None and t.get("dispatched_at"):
            end = (t.get("delivery") or {}).get("claimed_at") or ts
            seg = minutes(t.get("dispatched_at"), end)
            if seg is not None:
                t["active_min"] = _add_min(t.get("active_min"), seg)
        t["attempts"] = int(t.get("attempts") or 1) + 1
        if a.tier and a.tier != t.get("tier"):
            if a.tier not in metrics.ENUMS["tier"]:
                die("--tier 只能是 T0–T4")
            t.setdefault("tier_changes", []).append({"from": t.get("tier"), "to": a.tier, "reason": a.reason or ""})
            t["tier"] = a.tier
        was = "%s/%s" % (t.get("model") or "unknown", t.get("effort") or "unknown")
        now_ = "%s/%s" % (a.model or t.get("model") or "unknown", a.effort or t.get("effort") or "unknown")
        if now_ != was:                              # 换了模型要留下原来的，否则失败会算到接手的头上
            t.setdefault("model_changes", []).append({"from": was, "to": now_, "reason": a.reason or ""})
        for k in ("model", "effort"):
            if getattr(a, k):
                t[k] = getattr(a, k)
        d_old = t.get("delivery") or {}
        if d_old.get("claimed_at") and d_old.get("review_started_at"):
            rw = minutes(d_old["claimed_at"], d_old["review_started_at"])
            if rw is not None:
                t["last_review_wait_min"] = rw
        t["dispatched_at"] = ts
        t["active_started_at"] = ts
        if t.get("active_min") is None:
            t["active_min"] = 0
        t["delivery"] = new_delivery()
        t["finished_at"] = None
        t.pop("closed_as", None)
        save_reg(a, reg)
        warns = ([warn] if warn else []) + high_reason(reg, t)
        if missing_effort(t):
            warns.append("%s 指定了模型（%s）却缺 effort：补上实际思考深度，不能指定深度的模型写 none" % (a.retry, t.get("model")))
        print(json.dumps(dict({"ok": True, "retried": a.retry, "attempts": t["attempts"]}, **({"warnings": warns} if warns else {})),
                         ensure_ascii=False))
        return 0
    if not a.file:
        die("register 要 --file <批次.json|->（或 --retry <任务号>）")
    doc = read_input(a.file)
    if isinstance(doc, list):
        doc = {"tasks": doc}
    if not isinstance(doc, dict) or not isinstance(doc.get("tasks"), list) or not doc["tasks"]:
        die("批次要写成 {\"project\":…, \"host\":…, \"base\":…, \"tasks\":[…]}，tasks 不能为空")
    fresh = reg is None
    if fresh:
        reg = {"schema": SCHEMA, "run_id": a.run, "created_at": now(), "checks": CHECKS, "tasks": {}, "order": []}
    for k in ("project", "host", "budget_usd", "base", "review_round_limit", "host_model"):
        if doc.get(k) is not None:
            if k == "host" and doc[k] not in metrics.ENUMS["host"]:
                die("host=%s 不在 %s 里" % (doc[k], "/".join(sorted(metrics.ENUMS["host"]))))
            reg[k] = doc[k]
    missing = [k for k in ("project", "host") if not (isinstance(reg.get(k), str) and reg[k].strip())]
    if missing:
        die("批次顶层缺 %s，什么都没写：project 写项目名，host 取 %s（同一 run 后面的批次可省略，沿用首批）"
            % ("、".join(missing), "/".join(sorted(metrics.ENUMS["host"]))))
    repo = os.path.abspath(a.repo) if a.repo else reg.get("repo")
    reg["repo"] = repo
    ids_now = [t.get("task_id") for t in doc["tasks"] if isinstance(t, dict)]
    dup = sorted({x for x in ids_now if ids_now.count(x) > 1} | {x for x in ids_now if x in reg["tasks"]})
    if dup:
        die("任务号 %s 已登记过：重试同一任务用 register --retry <任务号>；新任务换个号" % "、".join(map(str, dup)))
    known = set(reg["tasks"]) | set(all_item_ids(reg)) | set(ids_now)
    for t in doc["tasks"]:
        if isinstance(t, dict):
            known |= set(t.get("items") or [])
    probs, warnings = [], []
    for t in doc["tasks"]:
        probs += validate_task(t, known)
        if isinstance(t, dict):
            batch = {x["task_id"]: x for x in doc["tasks"] if isinstance(x, dict) and isinstance(x.get("task_id"), str)}
            bad, hints = fixes_check(a, reg, t, batch)
            probs += chain_problems(a, reg, t, batch) + bad
            warnings += hints
        prob = real_model(t, reg.get("host_model")) if isinstance(t, dict) else None
        probs += [prob] if prob else []
        warn, prob = take_effort(t) if isinstance(t, dict) else (None, None)
        warnings += [warn] if warn else []
        probs += [prob] if prob else []
    items = [i for t in doc["tasks"] if isinstance(t, dict) for i in t.get("items") or []] + list(all_item_ids(reg))
    clash = sorted({i for i in items if items.count(i) > 1} | (set(items) & (set(reg["tasks"]) | set(ids_now))))
    if clash:
        probs.append("子项编号 %s 重复或与任务号相同" % "、".join(clash))
    if probs:
        die("登记没通过，什么都没写：\n  - " + "\n  - ".join(probs))
    ts = now()
    for t in doc["tasks"]:
        warnings += high_reason(reg, t)
        e = {k: v for k, v in t.items() if k != "queued"}
        base = e.get("base") or reg.get("base")
        if base:
            e["base"] = resolve(repo, base) or base
        else:
            warnings.append("%s 没有基线（base）：归并前门禁要用它" % e["task_id"])
        e.setdefault("deps", [])
        e.setdefault("owns", [])
        e["attempts"] = 1
        immediate = not (e["deps"] or t.get("queued"))
        e["dispatched_at"] = ts if immediate else None
        e["active_started_at"] = ts if immediate else None
        e["active_min"] = 0 if immediate else None
        e["delivery"] = new_delivery()
        e["finished_at"] = None
        reg["tasks"][e["task_id"]] = e
        reg["order"].append(e["task_id"])
    no_score = [t["task_id"] for t in doc["tasks"] if not metrics.VALID["score"](t)]
    if no_score:
        warnings.append("%s 缺 score（5 维打分 %s，各 0–2，至少一维有效）：已照常登记，但打分维度表（3i）用不上这些任务，下次登记时带上"
                        % ("、".join(no_score), "/".join(metrics.SCORE_DIMS)))
    no_model = [t["task_id"] for t in doc["tasks"] if not metrics.VALID["model"](t)]
    if no_model:
        warnings.append("%s 没写实际模型或思考深度（inherit 不算）：写派发时实际用的模型和深度，沿用主会话的就写主会话的；"
                        "不写就没法复盘选档对不对、省不省" % "、".join(no_model))
    no_effort = [t["task_id"] for t in doc["tasks"] if missing_effort(reg["tasks"][t["task_id"]])]
    if no_effort:
        warnings.append("%s 指定了实际模型却缺 effort：补上实际思考深度，不能指定深度的模型写 none" % "、".join(no_effort))
    started = None
    if not os.path.exists(jsonl_path(a)) or os.path.getsize(jsonl_path(a)) == 0:
        res = metrics.start_run(a.runs, a.run)
        started = res.get("ok")
        warnings += (res.get("warnings") or []) if res.get("ok") else (res.get("problems") or [])
    save_reg(a, reg)
    out = {"ok": True, "run_id": a.run, "registered": [t["task_id"] for t in doc["tasks"]], "file": reg_path(a),
           "start_run": started}
    if warnings:
        out["warnings"] = warnings
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


# ---------- delivery facts ----------
def worker_facts(t):
    """Facts a W worker directory holds: exit, commit, minutes. Read-only, never inside the worktree."""
    wd = t.get("worker_dir")
    if not wd or not os.path.isdir(wd):
        return {}
    f = {}
    ec = read_text(os.path.join(wd, "exit_code"))
    ended = read_text(os.path.join(wd, "ended_at"))
    if ec is not None or ended:
        f["exited"] = True
        f["exit_code"] = int(ec) if ec and ec.lstrip("-").isdigit() else None
    started = read_text(os.path.join(wd, "started_at"))
    if started and ended:
        f["minutes"] = minutes(started, ended)
    c = read_json(os.path.join(wd, "commit.json"))
    if c:
        r = c.get("result")
        if r == "committed" and c.get("sha"):
            f["committed"] = c["sha"]
        elif r == "no_changes":
            f["committed"] = "none"
        elif r in ("failed", "blocked"):
            f["committed"] = False
        f["commit_result"] = r
    return f


DEFAULT_INTEGRATION = "hq/integration"


def integration_tip(repo, integration):
    """The commit a delivered commit must be an ancestor of. A project that never made hq/integration merges straight
    into its default branch; without the fallback its merged tasks all stay "not integrated"."""
    tip = resolve(repo, integration)
    if tip or integration != DEFAULT_INTEGRATION:
        return [tip] if tip else []
    return [x for x in (resolve(repo, b) for b in ("origin/HEAD", "origin/main", "origin/master", "main", "master")) if x]


def is_integrated(repo, commit, integration):
    sha = resolve(repo, commit) or commit
    return any(git(repo, "merge-base", "--is-ancestor", sha, tip)[0] == 0 for tip in integration_tip(repo, integration))


def facts(t, repo, integration):
    """Delivery state of one task: the five separate facts, plus the derived state."""
    d = dict(new_delivery(), **(t.get("delivery") or {}))
    w = worker_facts(t)
    exited = w.get("exited") if w.get("exited") is not None else d["exited"]
    committed = d["commit"] or ("none" if d["no_changes"] else None)
    if committed is None and "committed" in w:
        committed = w["committed"]
    items = t.get("items") or []
    acc_items = {i: (d["items"].get(i) or {}).get("accepted") for i in items}
    if items:  # a task with items is accepted only when every item is
        accepted = False if d["accepted"] is False else (True if all(v is True for v in acc_items.values()) else None)
    else:
        accepted = d["accepted"]
    if committed == "none":
        integrated = True
    elif isinstance(committed, str) and committed:
        integrated = is_integrated(repo, committed, integration)
    else:
        integrated = False
    if t.get("closed_as"):
        state = CLOSED[t["closed_as"]]
    elif d["blocked"]:
        state = "BLOCKED"
    elif accepted is False:
        state = "FAILED"
    elif accepted is True and integrated:
        state = "DONE"
    elif items and any(v is True for v in acc_items.values()) or d["claimed"] == "PARTIAL":
        state = "PARTIAL"
    elif d["claimed"] or exited:
        state = "REVIEW"
    elif t.get("dispatched_at"):
        state = "RUNNING"
    else:
        state = "PLANNED"
    item_state = {i: {"claimed": (d["items"].get(i) or {}).get("claimed"), "accepted": acc_items[i],
                      "done": acc_items[i] is True and integrated} for i in items}
    return {"exited": exited, "committed": committed if committed is not None else (False if w.get("committed") is False else None),
            "claimed": d["claimed"], "accepted": accepted, "integrated": integrated, "state": state,
            "items": item_state, "remaining": [i for i in d["remaining"] if acc_items.get(i) is not True],
            "commit_result": w.get("commit_result"), "worker_minutes": w.get("minutes")}


def all_facts(reg, repo, integration):
    repo = repo or reg.get("repo") or "."
    return {tid: facts(t, repo, integration) for tid, t in reg["tasks"].items()}


def done_ids(reg, fs):
    done = {tid for tid, f in fs.items() if f["state"] == "DONE"}
    for tid, f in fs.items():
        done |= {i for i, s in f["items"].items() if s["done"]}
    return done


def unlocked(reg, fs):
    done = done_ids(reg, fs)
    out = []
    for tid in reg["order"]:
        t = reg["tasks"][tid]
        if t.get("dispatched_at") or fs[tid]["state"] in ("DONE", "FAILED", "BLOCKED", *CLOSED.values()):
            continue
        if all(d in done for d in t.get("deps") or []):
            out.append(tid)
    return out


def cmd_mark(a):
    reg = load_reg(a)
    ids = [x.strip() for x in a.task.split(",") if x.strip()]
    bad = [x for x in ids if x not in reg["tasks"]]
    if bad:
        die("没有登记的任务：%s" % "、".join(bad))
    if a.accepted and a.rejected:
        die("--accepted 和 --rejected 只能给一个")
    if a.claimed and a.claimed not in ("DONE", "PARTIAL"):
        die("--claimed 只能是 DONE 或 PARTIAL")
    if a.cancelled and a.handed_off:
        die("--cancelled 和 --handed-off 只能给一个")
    rep_min = _parse_minutes(a.minutes) if a.minutes is not None else None
    ts = now()
    if a.cancelled or a.handed_off:
        return close_off(a, reg, ids, "cancelled" if a.cancelled else "handed_off", ts)
    for tid in ids:
        t = reg["tasks"][tid]
        d = dict(new_delivery(), **(t.get("delivery") or {}))
        if t.get("closed_as"):
            if not a.dispatched:
                die("%s 已记为 %s：重新开工先 mark --dispatched" % (tid, CLOSED[t["closed_as"]]))
            t.pop("closed_as")
        declared = t.get("items") or []
        sel = [x.strip() for x in (a.items or "").split(",") if x.strip()]
        rem = [x.strip() for x in (a.remaining or "").split(",") if x.strip()]
        wrong = [x for x in sel + rem if x not in declared]
        if wrong:
            die("%s 没有声明子项 %s（登记时的 items：%s）" % (tid, "、".join(wrong), "、".join(declared) or "无"))
        if rep_min is not None:
            if t.get("channel") != "F":
                die("%s 的 channel=%s，--minutes 仅用于 channel=F 记录外部同步卡片实报用时" % (tid, t.get("channel")))
            t["reported_min"] = rep_min
        if a.dispatched:
            if not t.get("dispatched_at"):
                t["dispatched_at"] = ts
            if not t.get("active_started_at"):
                if d.get("claimed") and not a.claimed:
                    if d.get("claimed_at") and d.get("review_started_at"):
                        rw = minutes(d["claimed_at"], d["review_started_at"])
                        if rw is not None:
                            t["last_review_wait_min"] = rw
                    d["claimed"] = None
                    d["exited"] = None
                    d["review_started_at"] = None
                t["active_started_at"] = ts
                if t.get("active_min") is None:
                    t["active_min"] = 0
        if a.exited:
            d["exited"] = True
        if a.claimed:
            if t.get("active_started_at"):
                seg = minutes(t["active_started_at"], ts)
                if seg is not None:
                    t["active_min"] = _add_min(t.get("active_min"), seg)
                t["active_started_at"] = None
            elif t.get("active_min") is None and t.get("dispatched_at"):
                seg = minutes(t["dispatched_at"], ts)
                if seg is not None:
                    t["active_min"] = _add_min(t.get("active_min"), seg)
            d["claimed"], d["claimed_at"] = a.claimed, ts
            for i in (sel if declared else []) or ([] if a.claimed == "PARTIAL" else declared):
                d["items"].setdefault(i, {})["claimed"] = True
            d["remaining"] = rem
        if a.review_start:
            d["review_started_at"] = ts
        if a.commit:
            sha = resolve(reg.get("repo"), a.commit)
            if reg.get("repo") and not sha:
                die("解析不了提交 %s（远程分支先 git fetch）" % a.commit)
            d["commit"], d["no_changes"] = sha or a.commit, False
        if a.no_changes:
            d["no_changes"], d["commit"] = True, None
        if a.accepted or a.rejected:
            val = bool(a.accepted)
            if declared:
                for i in sel or declared:
                    d["items"].setdefault(i, {})["accepted"] = val
                if a.rejected:
                    d["accepted"] = False if not sel else d["accepted"]
            else:
                d["accepted"] = val
        if a.blocked:
            d["blocked"] = a.blocked
        if a.flags:
            t["flags"] = sorted(set(t.get("flags") or []) | {x.strip() for x in a.flags.split(",") if x.strip()})
        t["delivery"] = d
    save_reg(a, reg)
    fs = all_facts(reg, None, a.integration)
    print(json.dumps({"ok": True, "tasks": {tid: fs[tid] for tid in ids}}, ensure_ascii=False, indent=2))
    return 0


def close_off(a, reg, ids, how, ts):
    """Mark tasks this run will not finish: cancelled before any work, or still in flight and taken over by the next run."""
    rows, _ = recorded_rows(a)
    fs = all_facts(reg, None, a.integration)
    for tid in ids:
        t, f = reg["tasks"][tid], fs[tid]
        d = t.get("delivery") or {}
        if how == "cancelled" and (tid in rows or int(t.get("attempts") or 1) > 1 or d.get("exited") or d.get("claimed") or d.get("items")
                                   or d.get("accepted") is not None or f["committed"] is not None or f["exited"] or dispatch_facts(a, tid)):
            die("%s 已经开工过，不能记成取消：中止的任务用 finish 收尾，review_outcome 写 failed，notes 写中止原因" % tid)
        if how == "handed_off" and (f["accepted"] is True or f["state"] == "DONE"):
            die("%s 已验收，不用交给下一批：直接 finish" % tid)
    for tid in ids:
        t = reg["tasks"][tid]
        t["closed_as"], t["closed_at"] = how, ts
        if t.get("active_started_at"):
            t["active_min"] = _add_min(t.get("active_min"), minutes(t["active_started_at"], ts) or 0)
            t["active_started_at"] = None
    save_reg(a, reg)
    fs = all_facts(reg, None, a.integration)
    print(json.dumps({"ok": True, "tasks": {tid: fs[tid] for tid in ids}}, ensure_ascii=False, indent=2))
    return 0


def settled_ids(reg, rows):
    """The tasks this run owes a record: all registered ones, less those cancelled or handed off without one."""
    return [tid for tid in reg["order"] if tid in rows or not reg["tasks"][tid].get("closed_as")]


# ---------- alerts ----------
def recorded_rows(a):
    """Latest task row per task_id and the run line(s) of this run, read from <run>.jsonl."""
    rows, runs = {}, []
    p = jsonl_path(a)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line) if line.strip() else None
                except ValueError:
                    continue
                if isinstance(d, dict) and d.get("type") == "task" and isinstance(d.get("task_id"), str):
                    rows[d["task_id"]] = d
                elif isinstance(d, dict) and d.get("type") == "run":
                    runs.append(d)
    return rows, runs


def early_divergence(r, before=()):
    """The last two review rounds both had a Medium-or-above finding (a streak that already ended does not count)."""
    own = metrics.parse_sbr(r.get("severity_by_round"))
    last = metrics.parse_sbr(metrics.chain_sbr([*before[-1:], r])) or own or []
    return bool(own) and len(last) >= 2 and all(d["C"] + d["H"] + d["M"] > 0 for d in last[-2:])


def chain_before(a, rows, r):
    """The recorded tasks a repair task continues, oldest first, over as many runs as its chain crosses."""
    runs = {a.run: rows}

    def find(key, ref):
        for n, rid in [(-1, key)] + [(n, ref[:n]) for n, c in enumerate(ref) if c == "/"]:
            if rid not in runs:
                runs[rid] = run_rows(a, rid)
            if ref[n + 1:] in runs[rid]:
                return rid, runs[rid][ref[n + 1:]]
        return None
    return metrics.chain_rows(a.run, r, find)


def alerts(a, reg, rows):
    out = []
    limit_default = int(reg.get("review_round_limit") or 2)
    for tid in reg["order"]:
        t = reg["tasks"][tid]
        if int(t.get("attempts") or 1) >= 2:
            out.append({"kind": "attempts", "task_id": tid, "value": int(t["attempts"]),
                        "text": "%s 已尝试 %d 次：每任务最多失败 2 次，再失败按 calibration.md 失败规则换档或停下" % (tid, int(t["attempts"]))})
        r = rows.get(tid) or {}
        before = chain_before(a, rows, r)
        sbr = metrics.chain_sbr(before + [r])
        across = "（和 chain 上的 %s 连起来算）" % "、".join(x["task_id"] for x in before) if before else ""
        rr = r.get("review_rounds")
        if isinstance(rr, int) and rr > 0:
            rr += sum(metrics.rounds_of(x) or 0 for x in before)
        limit = 3 if t.get("risk") == "high" else limit_default
        if isinstance(rr, int) and rr >= limit:
            out.append({"kind": "review_rounds", "task_id": tid, "value": rr, "limit": limit,
                        "text": "%s 审核已 %d 轮（上限 %d）%s：仍有未决阻断就停下走根因复核或问用户，不自动通过（review-protocol.md）" % (tid, rr, limit, across)})
        streak = metrics.medium_streak(r, before)
        if streak >= metrics.DIVERGE_ROUNDS:
            out.append({"kind": "review_divergence", "task_id": tid, "value": streak,
                        "text": "%s 连续 %d 轮审核都有 Medium 及以上问题（%s）%s：停止单点续修，只能换新会话做根因重构、"
                                "再做增量复审（review-protocol.md 第 4 节）" % (tid, streak, sbr, across)})
        elif early_divergence(r, before):
            out.append({"kind": "review_divergence_early", "task_id": tid, "value": 2,
                        "text": "%s 最近连续 2 轮审核都有 Medium 及以上问题（%s）%s：派下一轮修复前先分清是哪一种。同类或边界发散（同一文件、"
                                "同一机制上逐条加补丁）：停补丁改架构，换新会话做根因重构；R1 的问题已闭合、这轮是新单点回归：可以定点收口。"
                                "在续修说明和 notes 里用一句话写明依据（为何非补丁式修复）（review-protocol.md 第 4 节）" % (tid, sbr, across)})
        ir = r.get("independent_review")
        if isinstance(ir, dict) and ir.get("ran") is True and metrics.rounds_of(r) is None:
            out.append({"kind": "missing_review_rounds", "task_id": tid,
                        "text": "%s 做了独立审核（independent_review.ran=true）但未传 review 审核记录文件且缺 review_rounds："
                                "请落盘 .hq/reviews/%s.json 后通过 finish 的 review 字段重录，或在 finish 中补录 review_rounds" % (tid, tid)})
    budget = reg.get("budget_usd")
    costs = [r.get("cost_usd") for r in rows.values()]
    known = [c for c in costs if isinstance(c, (int, float)) and not isinstance(c, bool)]
    unknown = len(costs) - len(known)
    if isinstance(budget, (int, float)) and not isinstance(budget, bool) and budget >= 0:
        spent = round(sum(known), 4)
        if spent >= 0.8 * budget:
            out.append({"kind": "budget", "value": spent, "limit": budget,
                        "text": "已记录花费 $%s，达到预算 $%s 的 %s%%%s：超出前按停止条件 2 先问" % (
                            spent, budget, int(round(100 * spent / budget)) if budget else 100,
                            "（另有 %d 条费用未知，没算进去）" % unknown if unknown else "")})
    if unknown:
        out.append({"kind": "cost_unknown", "value": unknown,
                    "text": "%d 条任务记录费用未知（cost_usd 为 null）：预算占比只算了已知部分" % unknown})
    return out


# ---------- finish ----------
def review_path(a, tid):
    """Where the review record of a task is kept: .hq/reviews/<tid>.json, next to the runs directory."""
    return os.path.join(os.path.dirname(os.path.normpath(a.runs)), "reviews", tid + ".json")


def review_deferred(path):
    """Count findings with triage == 'defer' inside a review record JSON (0 if unreadable/malformed)."""
    rv = read_json(path)
    rounds = (rv or {}).get("rounds")
    if not isinstance(rounds, list):
        return 0
    n = 0
    for r in rounds:
        fs = r.get("findings") if isinstance(r, dict) else None
        if isinstance(fs, list):
            for x in fs:
                if isinstance(x, dict) and isinstance(x.get("triage"), str) and x["triage"].strip().lower() == "defer":
                    n += 1
    return n


def review_facts(path):
    rv = read_json(path)
    if rv is None:
        die("审核记录 %s 读不了或不是 JSON 对象" % path)
    rounds = rv.get("rounds")
    if not isinstance(rounds, list):
        die("审核记录 %s 缺 rounds 数组（格式见 references/review-protocol.md）" % path)
    parts, total, major = [], 0, 0
    for r in rounds:
        fs = (r or {}).get("findings") if isinstance(r, dict) else None
        fs = fs if isinstance(fs, list) else []
        cnt = {}
        for x in fs:
            sev = str((x or {}).get("severity", "")).strip().lower() if isinstance(x, dict) else ""
            letter = SEV_LETTER.get(sev)
            if not letter:
                die("审核记录 %s 里有不认识的严重度 %r" % (path, sev))
            cnt[letter] = cnt.get(letter, 0) + 1
            if letter in ("C", "H"):
                major += 1
        total += len(fs)
        parts.append("".join("%s%d" % (k, cnt[k]) for k in "CHML" if cnt.get(k)) or "0")
    out = {"review_rounds": len(rounds), "severity_by_round": ">".join(parts) if parts else None}
    if rv.get("independent"):
        out["independent_review"] = {"ran": True, "trigger": rv.get("trigger") or "other", "findings": total,
                                     "major": major, "reviewer": rv.get("reviewer")}
    return out


def reviewer_problems(reg, tid, ir):
    """An independent review names who did it: the review task, or the session of the reviewer."""
    if not isinstance(ir, dict) or ir.get("ran") is not True:
        return []
    who = ir.get("reviewer")
    who = who.strip() if isinstance(who, str) else ""
    if who and who.lower() not in (tid.lower(), "main", "self") and reg["tasks"].get(who, {}).get("kind", "review") == "review":
        return []
    return ["[task %s] 独立审核的 reviewer=%s：写做审核的那个审核任务号或会话号，不能是任务自己或主会话（review-protocol.md 第 9 节）。"
            "没另派人审的，审核记录写 \"independent\": false，不写 independent_review" % (tid, json.dumps(ir.get("reviewer"), ensure_ascii=False))]


def dispatch_facts(a, tid):
    """What coord.py wrote down about each started attempt of a dispatched task ([] when it was not dispatched that way)."""
    p = os.path.join(os.path.dirname(os.path.normpath(a.runs)), "dispatch-facts", tid + ".json")
    try:
        with open(p, encoding="utf-8") as fh:
            v = json.load(fh)
    except (OSError, ValueError):
        return []
    return v if isinstance(v, list) and all(isinstance(x, dict) for x in v) else []


def understated(e, fact):
    """Hand-filled review fields of one finish entry that claim less than the review record holds."""
    out = []
    n = e.get("review_rounds")
    if isinstance(n, int) and n < fact["review_rounds"]:
        out.append("review_rounds=%d（记录里 %d 轮）" % (n, fact["review_rounds"]))
    ir, fi = e.get("independent_review"), fact.get("independent_review")
    if isinstance(ir, dict) and fi:
        out += ["independent_review.%s=%s（记录里各轮合计 %d）" % (k, ir[k], fi[k]) for k in ("findings", "major")
                if isinstance(ir.get(k), int) and ir[k] < fi[k]]
    return out


def auto_review_wait(reg, tid, prev_rows=None, batch_entries=None):
    """Auto-compute review_wait_min from claimed_at and mark --review-start or associated review task's dispatched_at."""
    t = reg["tasks"][tid]
    if t.get("kind") == "review":
        return None
    d = t.get("delivery") or {}
    claimed_at = d.get("claimed_at")
    if claimed_at:
        rs = d.get("review_started_at")
        if rs:
            w = minutes(claimed_at, rs)
            if w is not None:
                return w
        target_ids = {tid} | set(t.get("items") or [])
        assoc_rids = set()
        for r_tid, rv in reg["tasks"].items():
            if r_tid == tid or rv.get("kind") != "review":
                continue
            if rv.get("parent") in target_ids or (target_ids & set(rv.get("deps") or [])):
                assoc_rids.add(r_tid)
        for src in list((prev_rows or {}).values()) + list(batch_entries or []):
            if not isinstance(src, dict):
                continue
            s_tid = src.get("task_id")
            if not s_tid or s_tid == tid or s_tid not in reg["tasks"]:
                continue
            fi = src.get("found_issues")
            if isinstance(fi, list) and any(isinstance(x, dict) and x.get("origin_task_id") == tid for x in fi):
                assoc_rids.add(s_tid)
        cands = []
        for r_tid in assoc_rids:
            dts = reg["tasks"][r_tid].get("dispatched_at")
            if dts:
                w = minutes(claimed_at, dts)
                if w is not None:
                    cands.append(w)
        if cands:
            return min(cands)
    return t.get("last_review_wait_min")


def build_row(a, reg, tid, j, prev, fs, prev_rows=None, batch_entries=None):
    t = reg["tasks"][tid]
    row = {"type": "task", "run_id": a.run}
    for k in ("project", "host"):
        if reg.get(k):
            row[k] = reg[k]
    for k in ("task_id", "title", "kind", "risk", "tier", "plan_tier", "model", "effort", "channel", "verify_level",
              "est_min", "assist", "score", "tier_score", "shard_group", "task_type", "units_planned", "chain", "fixes_task"):
        if t.get(k) is not None:
            row[k] = t[k]
    row["attempts"] = int(t.get("attempts") or 1)
    row["tier_changes"] = t.get("tier_changes") or []
    fin = now()
    if prev and prev.get("finished_at") and t.get("finished_at") and not t.get("active_started_at"):
        fin, row["revised_at"] = prev["finished_at"], fin      # 补记旧记录：完成时间不变；重新派发后才是新的一次
    row["dispatched_at"], row["finished_at"] = t.get("dispatched_at"), fin
    f = fs[tid]
    if t.get("model_changes"):
        row["model_changes"] = t["model_changes"]
    facts = (dispatch_facts(a, tid) or (prev or {}).get("dispatch_attempts") or []) if t.get("channel") == "F" else []
    if facts:
        row["dispatch_attempts"] = facts
        row["attempts"] = max(row["attempts"], sum(x.get("status") in ("DONE", "PARTIAL") for x in facts))
    if t.get("channel") == "F":
        ext = j.get("external_min")
        if ext is not None:
            total = _add_min(t.get("attempt_min"), _fmt_min(ext))
        elif t.get("reported_min") is not None:
            total = _add_min(t.get("attempt_min"), t["reported_min"])
        elif any(x.get("minutes") is not None for x in facts):
            # 外派记录里各次尝试的用时，不用手抄；收回自己做的还缺接手那段，finish 会提示补
            total = sum(x["minutes"] for x in facts if x.get("minutes") is not None)
        else:
            # F channel runs asynchronously outside HQ: never fall back to HQ local dispatched_at -> end
            total = None
        row["actual_min"] = _fmt_min(total) if total is not None else None
    else:
        if f["worker_minutes"] is not None:
            total = _add_min(t.get("attempt_min"), f["worker_minutes"])
        elif t.get("active_started_at") or t.get("active_min") is not None:
            open_seg = minutes(t["active_started_at"], fin) if t.get("active_started_at") else 0
            total = _add_min(t.get("attempt_min"), _add_min(t.get("active_min"), open_seg or 0))
        else:
            end = (t.get("delivery") or {}).get("claimed_at") or fin
            cur = minutes(t.get("dispatched_at"), end)
            total = _add_min(t.get("attempt_min"), cur) if cur is not None else None
        if total is not None:
            row["actual_min"] = _fmt_min(total)
    row["delivery"] = {k: f[k] for k in ("exited", "committed", "claimed", "accepted", "integrated")}
    if t.get("items"):
        row["delivery"]["items_done"] = sorted(i for i, s in f["items"].items() if s["done"])
        row["delivery"]["items_remaining"] = f["remaining"]
    gate = j.get("gate")
    if gate:
        g = read_json(gate)
        if g is None:
            die("门禁输出 %s 读不了（merge-gate.py check 的 JSON）" % gate)
        row["scope_violation"] = bool(g.get("violations"))
        if row["delivery"]["committed"] is None and g.get("candidate"):
            row["delivery"]["committed"] = g["candidate"]
    sha = row["delivery"]["committed"]
    if sha is None:                      # 上次收尾时从门禁得到的提交号，登记表里没有，再收尾不能丢
        sha = row["delivery"]["committed"] = ((prev or {}).get("delivery") or {}).get("committed")
    if isinstance(sha, str) and sha != "none" and not row["delivery"]["integrated"]:
        row["delivery"]["integrated"] = is_integrated(a.repo or reg.get("repo") or ".", sha, a.integration)
    if j.get("review"):
        if any(j.get(k) is not None for k in ("independent_review", "review_rounds", "severity_by_round")):
            die("%s 同时给了 review 记录和 independent_review/review_rounds/severity_by_round：审核事实从审核记录读" % tid)
        row.update(review_facts(j["review"]))
    if j.get("review_wait_min") is None:
        rw = auto_review_wait(reg, tid, prev_rows, batch_entries)
        if rw is not None:
            row["review_wait_min"] = rw
    for k, v in j.items():
        if k in ("gate", "review", "external_min"):
            continue
        if k == "flags":
            row["flags"] = sorted(set((t.get("flags") or []) + (v or [])))
        else:
            row[k] = v
    if "flags" not in row and t.get("flags"):
        row["flags"] = t["flags"]
    said = dict(prev or {}, **row)       # 再收尾时可以只传要改的字段
    if row["delivery"]["accepted"] is None and said.get("review_outcome") in ("pass", "pass_with_fixes") \
            and said.get("verify_pass") is True:
        row["delivery"]["accepted"] = True
    merged = dict(prev or {})
    for k, v in row.items():
        if v is not None or k not in merged:
            merged[k] = v
    if "revised_at" not in row:
        merged.pop("revised_at", None)
    if metrics.num(merged.get("actual_min")) == 0:       # 0 说明没计到时，不是真的没花时间
        merged["actual_min"] = None
    if merged.get("cost_usd") is not None:
        merged.pop("cost_missing_reason", None)
    return merged


def review_task_problems(tid, e):
    """A review task records its own round only. The totals over all rounds belong to the reviewed task; copied here
    they count the same rework once per round."""
    out = []
    if e.get("review_outcome") == "rework":
        out.append("review_outcome=rework（审核任务自己审完了就写 pass，没审完写 failed）")
    n, sbr = e.get("review_rounds"), metrics.parse_sbr(e.get("severity_by_round")) or []
    if isinstance(n, int) and n > 1:
        out.append("review_rounds=%d" % n)
    ir = e.get("independent_review") if isinstance(e.get("independent_review"), dict) else {}
    if len(sbr) > 1 or any(d["C"] + d["H"] for d in sbr):
        out.append("severity_by_round=%s" % e["severity_by_round"])
    if ir:
        out.append("independent_review")
    iss = e.get("issues") if isinstance(e.get("issues"), dict) else {}
    if iss.get("severity_max") == "major":
        out.append("issues.severity_max=major")
    if e.get("review"):
        out.append("review=%s" % e["review"])
    return ["%s 是审核任务，不写 %s：累计轮数、严重度和 rework 记到被审任务，这里只写本轮，发现的问题写 found_issues" % (tid, x) for x in out]


def run_rows(a, rid):
    """{task_id: row} recorded for another run, from .hq/runs or .hq/runs-archive."""
    if not metrics.valid_run_id(rid):
        return {}
    for d in (a.runs, os.path.join(os.path.dirname(os.path.normpath(a.runs)), "runs-archive")):
        p = os.path.join(d, rid + ".jsonl")
        if os.path.isfile(p):
            runs, _ = metrics.load([p])
            return {t["task_id"]: t for r in runs.values() if r["rid"] == rid for t in r["tasks"] if isinstance(t.get("task_id"), str)}
    return {}


def origin_problems(a, reg, tid, e):
    """found_issues that neither a registered non-review task of this run nor a recorded one of another run
    ("<run_id>/<task_id>") can take."""
    def takes(oid):
        row = find_task(a, reg, oid, recorded=True)[2] if isinstance(oid, str) else None
        return row is not None and row.get("kind") != "review"
    fi = e.get("found_issues")
    oids = [x.get("origin_task_id") for x in fi if isinstance(x, dict)] if isinstance(fi, list) else []
    bad = dict.fromkeys(x if isinstance(x, str) else None for x in oids if not takes(x))
    return ["%s 的 found_issues[].origin_task_id=%s 不是本 run 登记过的非审核任务：写引入问题的那个任务；它在别的 run 时写"
            " <run_id>/<task_id>，那个 run 的记录要先取回本机（runs-persist.sh fetch）" % (tid, json.dumps(x, ensure_ascii=False)) for x in bad]


def field_gaps(row):
    """[(field, text)]: facts only the main session knows, and that used to be left out without anyone noticing."""
    tid, da, out = row["task_id"], row.get("dispatch_attempts") or [], []
    if row.get("channel") == "B" and row.get("cost_usd") is None and not str(row.get("cost_missing_reason") or "").strip():
        out.append(("cost_usd", "[task %s] B 通道没写 cost_usd：读 worker_usage 填上，读不到就在 cost_missing_reason 写原因" % tid))
    back = bool(da) and da[-1].get("decision") == "cancel"
    if row.get("channel") == "F" and (row.get("review_outcome") == "failed" or back) and row.get("handoffs") is None:
        out.append(("handoffs", "[task %s] 外派%s却没写 handoffs：被收回给自己人接手的写次数（≥ 1），直接放弃的写 0" % (tid, "任务被收回" if back else "失败")))
    ss = metrics.stage_severity(row) or {}
    lack = [k for k in ("integration", "user") if metrics.issue(row, k) > 0 and k not in ss]
    if lack:
        out.append(("severity_by_stage", "[task %s] 有合入后发现的问题，缺 issues.severity_by_stage 的 %s：写那个环节最严重的一个（minor/major）" % (tid, "、".join(lack))))
    return out


def required_problems(reg, row):
    """[(field, text)] of everything a record must say. A refusal for runs registered under these rules (reg["checks"]),
    a reminder for older ones: adding to an old record must not fail over a field that did not exist then."""
    return [("judgement", x) for x in metrics.judgement_problems(row)] + field_gaps(row) + \
        [("reviewer", x) for x in reviewer_problems(reg, row["task_id"], row.get("independent_review"))]


def minutes_warnings(row, e):
    """Every task took time; 0 (written as null) or nothing means the clock was not read. One rule for all channels."""
    tid, da = row["task_id"], row.get("dispatch_attempts") or []
    if metrics.undelivered(row):
        return []
    if not metrics.num(row.get("actual_min")):
        return ["%s 没有算出 actual_min，记为缺失（%s 通道）：%s" % (tid, row.get("channel"),
                "用 external_min 补外部实际用时" if row.get("channel") == "F" else
                "主会话自己做的也要开工前先 register，做完再 finish" if row.get("channel") == "main" else
                "核对派发（mark --dispatched）和交付（mark --claimed）是不是当时打的，W 通道另看 worker_dir 对不对")]
    if da and da[-1].get("decision") == "cancel" and e.get("external_min") is None:
        return ["%s 的 actual_min=%s 只加了外派各次的用时，不含收回后自己做的：用 external_min 写全部用时" % (tid, row["actual_min"])]
    return []


def cmd_finish(a):
    reg = load_reg(a)
    doc = read_input(a.file)
    entries = doc if isinstance(doc, list) else [doc]
    if not entries or not all(isinstance(e, dict) for e in entries):
        die("finish 要一个判断对象或判断数组")
    probs_in = []
    for e in entries:
        tid = e.get("task_id")
        if tid not in reg["tasks"]:
            probs_in.append("%s 不是登记过的任务" % tid)
        extra = sorted(set(e) - JUDGEMENT)
        if extra:
            probs_in.append("%s 传了事实字段或不认识的字段 %s：这些由脚本从登记表、worker 目录、门禁和审核记录补，主会话只填判断类字段（%s）"
                            % (tid, "、".join(extra), "、".join(sorted(JUDGEMENT - {"task_id", "gate", "review"}))))
        if "external_min" in e and e["external_min"] is not None:
            if tid in reg["tasks"] and reg["tasks"][tid].get("channel") != "F":
                probs_in.append("%s 的 channel=%s，external_min 仅用于 channel=F 记录外部同步卡片实报用时"
                                % (tid, reg["tasks"][tid].get("channel")))
            ev = e["external_min"]
            if isinstance(ev, bool) or not isinstance(ev, (int, float)) or not math.isfinite(ev) or ev < 0:
                probs_in.append("%s 的 external_min 应是 ≥ 0 的数字" % tid)
        if tid in reg["tasks"]:
            if reg["tasks"][tid].get("closed_as") == "cancelled":
                probs_in.append("%s 已取消，不用收尾：其实开工了就先 mark --dispatched" % tid)
            probs_in += origin_problems(a, reg, tid, e)
            if reg["tasks"][tid].get("kind") == "review":
                probs_in += review_task_problems(tid, e)
    if probs_in:
        die("收尾没通过，什么都没写：\n  - " + "\n  - ".join(probs_in))
    prev_rows, _ = recorded_rows(a)
    fs = all_facts(reg, a.repo, a.integration)
    rows, problems, warnings = [], [], []
    for i, e in enumerate(entries):
        tid = e["task_id"]
        is_rev = reg["tasks"][tid].get("kind") == "review"
        warn, prob = take_effort(reg["tasks"][tid])          # 升级前登记的
        warnings += [x for x in (warn, prob) if x]
        rp = review_path(a, tid)
        if is_rev and os.path.isfile(rp):
            warnings.append("%s 是审核任务，没有读 %s：审核记录按被审任务的任务号命名，改名后对被审任务 finish" % (tid, rp))
        elif not e.get("review") and os.path.isfile(rp):
            by_hand = [k for k in ("review_rounds", "severity_by_round", "independent_review") if e.get(k) is not None]
            if not by_hand:
                e = entries[i] = dict(e, review=rp)
                warnings.append("%s 没传 review，已直接读审核记录 %s（不是这个任务的就移走它再收尾）" % (tid, rp))
            else:
                problems += ["[task %s] 手填的 %s，比审核记录 %s 少：改成传 review，由脚本读（记录不是这个任务的就移走它）"
                             % (tid, x, rp) for x in understated(e, review_facts(rp))]
        ir = e.get("independent_review")
        bp = review_path(a, metrics.base_task_id(tid))       # 按轮拆出的任务用基础任务的审核记录
        if not is_rev and not reg["tasks"][tid].get("chain") and not e.get("review") and isinstance(ir, dict) and ir.get("ran") is True \
                and metrics.rounds_of(dict(prev_rows.get(tid) or {}, **e)) is None and os.path.isfile(bp):
            e = entries[i] = dict(e, review_rounds=review_facts(bp)["review_rounds"])
            warnings.append("%s 没写 review_rounds，已按审核记录 %s 填 %d" % (tid, bp, e["review_rounds"]))
        row = build_row(a, reg, tid, e, prev_rows.get(tid), fs, prev_rows, entries)
        if missing_effort(row):
            warnings.append("%s 指定了模型（%s）却缺 effort：补上实际思考深度，不能指定深度的模型写 none（缺 effort 会拉低关键字段覆盖率）"
                            % (tid, row.get("model")))
        rev_file = e.get("review") or (rp if not is_rev and os.path.isfile(rp) else None)
        if rev_file:
            deferred = review_deferred(rev_file)
            if deferred > 0 and not (isinstance(row.get("followups"), list) and any(isinstance(x, dict) for x in row["followups"])):
                warnings.append("%s 的审核记录 %s 含 %d 条 triage=defer 意见，但 followups 为空：请将延后项记入 followups（已转待办写明 fixed_in），避免 6e 待修追踪失真"
                                % (tid, rev_file, deferred))
        problems += metrics.check_task(row)
        (problems if reg.get("checks") else warnings).extend(x for _, x in required_problems(reg, row))
        warnings += minutes_warnings(row, e)
        before = metrics.chain_sbr(chain_before(a, prev_rows, row)) if row.get("chain") else ""
        if before and str(row.get("severity_by_round") or "").startswith(before + ">"):
            warnings.append("%s 有 chain，severity_by_round=%s 开头和前面各批（%s）一样：前面的轮次由脚本按 chain 接上，这里只写本轮"
                            % (tid, row["severity_by_round"], before))
        # the same rule for facts read from a review record and for hand-filled ones; check_task already reports
        # the contradictions the record itself shows
        why = metrics.pass_conflict(row, any_rounds=True)
        if why and not metrics.pass_conflict(row):
            problems.append("[task %s] %s" % (tid, metrics.pass_conflict_text(row, why)))
        elif row.get("review_outcome") == "rework" and int(row.get("attempts") or 1) <= 1 \
                and metrics.pass_conflict(dict(row, review_outcome="pass"), any_rounds=True):
            warnings.append("%s 审核记录显示多轮退修或检出 major 但 attempts=1：退回修复重交付请记 register --retry %s 使 attempts 累加"
                            % (tid, tid))
        if not is_rev and not e.get("review") and os.path.isfile(rp):
            warnings.append("%s 有审核记录 %s 但 finish 没传 review：传该文件，审核轮数和严重度由脚本读，不要手抄"
                            % (tid, rp))
        ir = row.get("independent_review")
        if isinstance(ir, dict) and ir.get("ran") is True and not e.get("review") and metrics.rounds_of(row) is None:
            warnings.append("%s 做了独立审核（independent_review.ran=true）但未传 review 文件且缺 review_rounds："
                            "请落盘 .hq/reviews/%s.json 后重录，或补录 review_rounds" % (tid, tid))
        rows.append(row)
    res = {"ok": not problems, "run_id": a.run, "written": [], "problems": problems}
    if warnings:
        res["warnings"] = warnings
    if not problems:
        p = jsonl_path(a)
        os.makedirs(a.runs, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        by_e = {e["task_id"]: e for e in entries}
        for row in rows:
            t = reg["tasks"][row["task_id"]]
            t["finished_at"] = row["finished_at"]
            if t.pop("closed_as", None):
                warnings.append("%s 之前记为交给下一批，现在在本 run 收尾了：仍要交出去就再 mark --handed-off" % row["task_id"])
                res["warnings"] = warnings
            ext = (by_e.get(row["task_id"]) or {}).get("external_min")
            if t.get("channel") == "F" and ext is not None:
                t["reported_min"] = _fmt_min(ext)
            if t.get("active_started_at"):
                seg = minutes(t["active_started_at"], row["finished_at"])
                if seg is not None:
                    t["active_min"] = _add_min(t.get("active_min"), seg)
                t["active_started_at"] = None
        save_reg(a, reg)
        res["written"] = [r["task_id"] for r in rows]
        prev_rows.update({r["task_id"]: r for r in rows})
    res["alerts"] = alerts(a, reg, prev_rows)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


# ---------- late: found after the task was finished ----------
def cmd_late(a):
    """Append a complete revision of a finished task's row with a problem found later, or a user correction. The
    origin task gets it, so escaped problems count where they were introduced. Works without the registry; a run
    that is only in runs-archive (rebuilt container) is copied back first, so the file only ever grows."""
    if not a.correction and not (a.stage and a.severity):
        die("late 要写 --stage integration|user 和 --severity major|minor（事后发现的问题），或 --correction（用户纠正）")
    p = jsonl_path(a)
    arch = os.path.join(os.path.dirname(os.path.normpath(a.runs)), "runs-archive", a.run + ".jsonl")
    src = p if os.path.exists(p) else arch
    if not os.path.exists(src):
        die("找不到 run %s 的记录（%s、%s）：先 runs-persist.sh fetch" % (a.run, p, arch))
    runs, _ = metrics.load([src])
    row = next((t for r in runs.values() if r["rid"] == a.run for t in r["tasks"] if t.get("task_id") == a.task), None)
    if row is None:
        die("run %s 里没有任务 %s 的记录" % (a.run, a.task))
    row, what = json.loads(json.dumps(row)), []
    if a.correction:
        row["user_corrections"] = int(metrics.num(row.get("user_corrections")) or 0) + 1
        what.append("用户纠正")
    if a.stage:
        iss = row["issues"] = row["issues"] if isinstance(row.get("issues"), dict) else {}
        by = iss["severity_by_stage"] = dict(iss["severity_by_stage"]) if isinstance(iss.get("severity_by_stage"), dict) else {}
        worse = lambda old: max((x for x in (old, a.severity) if x in metrics.SEV_RANK), key=metrics.SEV_RANK.get)
        iss[a.stage] = metrics.issue(row, a.stage) + 1
        by[a.stage], iss["severity_max"] = worse(by.get(a.stage)), worse(iss.get("severity_max"))
        what.append("%s/%s" % (a.stage, a.severity))
    text = "[事后 %s %s] %s" % (now()[:10], "、".join(what), a.note)
    row["notes"] = "%s；%s" % (row["notes"], text) if row.get("notes") else text
    os.makedirs(a.runs, exist_ok=True)
    if src != p:
        with open(src, encoding="utf-8") as fh:
            atomic_write(p, fh.read())
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({"ok": True, "run_id": a.run, "task_id": a.task, "issues": row.get("issues"),
                      "user_corrections": row.get("user_corrections"), "note": text}, ensure_ascii=False))
    return 0


# ---------- close ----------
def unsaved_runs(a):
    """Record files that the project's records branch (hq/runs) does not hold in their current form; [] when the
    project does not keep one. Reads local refs only."""
    repo = os.path.dirname(os.path.abspath(a.runs))
    refs = [r for r in ("refs/heads/hq/runs", "refs/remotes/origin/hq/runs") if resolve(repo, r)]
    if not refs:
        return []
    out = []
    for fn in sorted(os.listdir(a.runs)):
        p = os.path.abspath(os.path.join(a.runs, fn))
        if fn.endswith(".jsonl") and os.path.getsize(p):
            rc, here = git(repo, "hash-object", p)
            if rc == 0 and here not in [git(repo, "rev-parse", "-q", "--verify", "%s:runs/%s" % (r, fn))[1] for r in refs]:
                out.append(fn[:-len(".jsonl")])
    return out


def close_problems(a, reg, rows):
    """What a run must not be closed (or handed off) with: a merged task still recorded as not integrated, and an
    independent review without its number of rounds."""
    repo, out = a.repo or reg.get("repo") or ".", []
    fs = all_facts(reg, a.repo, a.integration)
    for tid in reg["order"]:
        r = rows.get(tid)
        if not r:
            continue
        if reg["tasks"][tid].get("kind") == "review":
            continue
        dl, ir = r.get("delivery"), r.get("independent_review")
        if isinstance(dl, dict) and dl.get("integrated") is False:
            sha = dl.get("committed")
            if fs[tid]["integrated"] or isinstance(sha, str) and sha != "none" and is_integrated(repo, sha, a.integration):
                out.append("[task %s] 已合入，记录里还是 integrated=false：再 finish 一次更新，然后重跑 close" % tid)
        if isinstance(ir, dict) and ir.get("ran") is True and metrics.rounds_of(r) is None:
            out.append("[task %s] 做了独立审核但缺 review_rounds：finish 补上审核记录或轮数，然后重跑 close" % tid)
    return out


def version_warning(a, reg, run):
    """Outside the plugin's own repository a run cannot change the plugin version, so two different versions mean the
    scripts of one copy and the rules of another were used. Not a refusal: the start version cannot be corrected any
    more, and a refusal would only get the other field filled in to match."""
    start, end = (metrics.vnorm(run.get(k)) for k in metrics.RUN_VERSION_KEYS)
    if not start or not end or start == end:
        return []
    for d in {os.path.abspath(a.repo or reg.get("repo") or "."), os.path.dirname(os.path.dirname(os.path.abspath(a.runs)))}:
        if (read_json(os.path.join(d, ".claude-plugin", "plugin.json")) or {}).get("name") == "hq-orchestrator":
            return []
    old = ["%s（%s）" % x for x in metrics.other_copies(end)]
    here = metrics.installed_version()[0]
    if here and here != end:
        old.insert(0, "%s（%s，这次运行的脚本）" % (metrics.SKILL_DIR, here))
    return ["【版本错归】plugin_version_at_start=%s、plugin_version=%s 不一致，而这里不是插件仓库：按版本的对比会把这一批算到 %s 头上。"
            "下一批开始前把落后的 hq 副本同步到同一版本：%s" % (start, end, start, "、".join(old) or "没找到版本不同的副本，核对 plugin_version 填得对不对")]


def measured_critical_path(reg, rows):
    """Longest dependency-chain duration (sum of synchronous actual_min) across the registered task DAG."""
    tasks = reg.get("tasks") or {}
    item_owner = all_item_ids(reg)
    weights = {}
    for tid in tasks:
        r = rows.get(tid) or {}
        m = metrics.num(r.get("actual_min")) if r.get("channel") != "F" else None
        weights[tid] = float(m) if m is not None and m > 0 else 0.0
    if not any(v > 0 for v in weights.values()):
        return None
    memo, visiting = {}, set()

    def longest(tid):
        if tid in memo:
            return memo[tid]
        if tid in visiting or tid not in tasks:
            return 0.0
        visiting.add(tid)
        prev = 0.0
        for dep in tasks[tid].get("deps") or []:
            owner = dep if dep in tasks else item_owner.get(dep)
            if owner and owner != tid and owner not in visiting:
                prev = max(prev, longest(owner))
        visiting.remove(tid)
        memo[tid] = prev + weights[tid]
        return memo[tid]

    best = max((longest(tid) for tid in tasks), default=0.0)
    return _fmt_min(best) if best > 0 else None


def measured_peak(a, reg, rows):
    """Most synchronous tasks that were under way at the same moment. Each took its actual_min from dispatched_at on, and
    no longer than until it was handed in, so waiting for the review does not count."""
    marks = []
    for tid, r in rows.items():
        start, m = metrics.parse_ts(r.get("dispatched_at")), metrics.num(r.get("actual_min"))
        if r.get("channel") == "F" or start is None or not m:
            continue
        end = start + timedelta(minutes=m)
        done = metrics.parse_ts(((reg["tasks"].get(tid) or {}).get("delivery") or {}).get("claimed_at") or r.get("finished_at"))
        if done is not None:
            end = min(end, done)
        if end > start:
            marks += [(start, 1), (end, -1)]
    cur = peak = 0
    for _, step in sorted(marks):            # 同一时刻先结束再开始
        cur += step
        peak = max(peak, cur)
    return peak


def check_before_writing(a, reg, run, ids):
    """metrics.py --check-run on the records as they would be with this run line; the real file is not touched."""
    path = jsonl_path(a)
    with tempfile.TemporaryDirectory(prefix="hq-close-") as d:
        tmp = os.path.join(d, os.path.basename(path))
        text = ""
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(text + json.dumps(run, ensure_ascii=False) + "\n")
        res = metrics.check_run([tmp], a.run, task_ids=ids, project=reg.get("project"))
    for k in ("problems", "warnings"):
        res[k] = [x.replace(tmp, path) for x in res[k]]
    return res


def cmd_close(a):
    reg = load_reg(a)
    doc = read_input(a.file)
    if not isinstance(doc, dict):
        die("close 要一个 run 判断对象")
    extra = sorted(set(doc) - RUN_JUDGEMENT)
    if extra:
        die("传了事实字段或不认识的字段 %s：run_id、project、host、started_at、ended_at、wall_min、tasks、"
            "plugin_version_at_start 由脚本填；主会话只填 %s" % ("、".join(extra), "、".join(sorted(RUN_JUDGEMENT))))
    rows, runs = recorded_rows(a)
    run = {}
    for r in runs:
        run.update({k: v for k, v in r.items() if v is not None})
    run.update({"type": "run", "run_id": a.run})
    for k in ("project", "host"):
        if reg.get(k):
            run[k] = reg[k]
    run.setdefault("started_at", reg.get("created_at"))
    run["ended_at"] = now()
    w = minutes(run.get("started_at"), run["ended_at"])
    if w is not None:
        run["wall_min"] = w
    ids = settled_ids(reg, rows)
    run["tasks"] = len(ids)
    for how in CLOSED:
        run[how + "_tasks"] = [tid for tid in reg["order"] if reg["tasks"][tid].get("closed_as") == how]
    run.update(doc)
    if doc.get("decisions") is None:
        logged = len(load_decisions(a, run_id=a.run))
        if logged > 0:
            run["decisions"] = logged
    if run.get("critical_path_min") is None:
        cp = measured_critical_path(reg, rows)
        if cp is not None:
            run["critical_path_min"] = cp
    peak, said = measured_peak(a, reg, rows), run.get("max_concurrency")
    if said is None and peak or metrics.num(said) is not None and peak > said:
        run["max_concurrency"] = peak
    res = check_before_writing(a, reg, run, ids)
    res["warnings"] += version_warning(a, reg, run)
    if said is not None and run["max_concurrency"] != said:
        res["warnings"].append("max_concurrency 手填 %s，按各任务的起止时间算最多同时在做 %d 个，已改用 %d" % (said, peak, peak))
    problems, gaps = list(res["problems"]) + close_problems(a, reg, rows), {}
    for tid, r in rows.items():
        need = required_problems(reg, r)
        (problems if reg.get("checks") else res["warnings"]).extend(x for _, x in need)
        idle = not metrics.undelivered(r) and not metrics.num(r.get("actual_min"))
        no_eff = missing_effort(r)
        for k in dict.fromkeys([k for k, _ in need] + ["actual_min"] * idle + ["effort"] * no_eff):
            gaps.setdefault(k, []).append(tid)
    if gaps.get("actual_min"):
        res["warnings"].append("%s 没有用时（actual_min 为 0 或空）：按 finish 的提示补" % "、".join(gaps["actual_min"]))
    if gaps.get("effort"):
        res["warnings"].append("%s 指定了模型却缺 effort：补上实际思考深度，不能指定深度的模型写 none" % "、".join(gaps["effort"]))
    if not isinstance(run.get("capability_gaps"), list):
        problems.append("[run] 没写 capability_gaps（列表）：没有能力缺口也要显式写 \"capability_gaps\": []，补上后重跑 close")
    if not problems:
        with open(jsonl_path(a), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(run, ensure_ascii=False) + "\n")
    unsaved = unsaved_runs(a)
    if unsaved:
        res["warnings"].append("%d 个 run 的记录还没存进 hq/runs 分支（%s）：现在运行 runs-persist.sh save branch，"
                               "云端容器回收后没存的就没了" % (len(unsaved), "、".join(unsaved[-5:])))
    out = {"ok": not problems, "run_id": a.run, "problems": problems, "warnings": res["warnings"], "gaps": gaps,
           "records": res.get("records")}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


# ---------- ready / status / show / ledger ----------
def cmd_ready(a):
    reg = load_reg(a)
    fs = all_facts(reg, a.repo, a.integration)
    req = sorted({i for f in fs.values() for i in f["remaining"]})
    print(json.dumps({"ok": True, "integration": a.integration, "unlocked": unlocked(reg, fs), "requeue": req,
                      "tasks": fs}, ensure_ascii=False, indent=2))
    return 0


def cmd_status(a):
    reg = load_reg(a)
    fs = all_facts(reg, a.repo, a.integration)
    rows, _ = recorded_rows(a)
    counts = {}
    for f in fs.values():
        counts[f["state"]] = counts.get(f["state"], 0) + 1
    print(json.dumps({"ok": True, "run_id": a.run, "states": counts, "unlocked": unlocked(reg, fs),
                      "unfinished": [tid for tid in settled_ids(reg, rows) if tid not in rows],
                      "alerts": alerts(a, reg, rows), "tasks": fs}, ensure_ascii=False, indent=2))
    return 0


def cmd_show(a):
    reg = load_reg(a)
    if a.task:
        if a.task not in reg["tasks"]:
            die("没有登记的任务：%s" % a.task)
        f = facts(reg["tasks"][a.task], reg.get("repo") or ".", a.integration)
        print(json.dumps({"ok": True, "task": reg["tasks"][a.task], "facts": f}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(reg, ensure_ascii=False, indent=2))
    return 0


def cell(v):
    return str(v).replace("|", "\\|").replace("\n", " ") if v not in (None, "") else "-"


def render_table(reg, fs, rows):
    yn = lambda v: "✓" if v is True else ("✗" if v is False else "·")
    L = ["| id | 标题 | 依赖 | 档位 | 模型/深度 | 位置 | 验证级别 | 状态 | 交付（退出/提交/声明/验收/集成） | worker id | 分支 | 尝试 | 预计/实际(分) |",
         "|----|------|------|------|-----------|------|----------|------|------|------|------|------|------|"]
    for tid in reg["order"]:
        t, f, r = reg["tasks"][tid], fs[tid], rows.get(tid) or {}
        committed = f["committed"]
        com = "无改动" if committed == "none" else (yn(bool(committed)) if committed is not None else "·")
        claim = {"DONE": "DONE", "PARTIAL": "PARTIAL"}.get(f["claimed"], "·")
        if f["items"]:
            claim += " %d/%d 项" % (sum(1 for s in f["items"].values() if s["done"]), len(f["items"]))
        L.append("| %s |" % " | ".join(cell(x) for x in (
            tid, t.get("title"), ",".join(t.get("deps") or []) or "-", t.get("tier"),
            "%s/%s" % (t.get("model") or "-", t.get("effort") or "-"), t.get("channel"), t.get("verify_level"),
            f["state"], "%s/%s/%s/%s/%s" % (yn(f["exited"]), com, claim, yn(f["accepted"]), yn(f["integrated"])),
            t.get("worker_id"), t.get("branch"), t.get("attempts"),
            "%s/%s" % (t.get("est_min") if t.get("est_min") is not None else "-",
                       r.get("actual_min") if r.get("actual_min") is not None else "-"))))
    return "\n".join(L)


# ---------- decisions ----------
def decisions_path(a):
    explicit = getattr(a, "decisions_file", None)
    if explicit:
        return explicit
    return os.path.join(os.path.dirname(os.path.normpath(a.runs)), "decisions.jsonl")


def _read_jsonl(path):
    items = []
    if not os.path.isfile(path):
        return items
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if isinstance(d, dict):
                    items.append(d)
    except OSError:
        return items
    return items


def load_decisions(a, run_id=None, all_runs=False, category=None, task=None):
    paths = [decisions_path(a)]
    if getattr(a, "cmd", None) == "decision" and getattr(a, "list", False) and not getattr(a, "decisions_file", None):
        arch = os.path.join(os.path.dirname(os.path.normpath(a.runs)), "decisions-archive.jsonl")
        if os.path.isfile(arch):
            paths.append(arch)
    seen, out = set(), []
    for p in paths:
        for d in _read_jsonl(p):
            key = (d.get("timestamp"), d.get("run_id"), d.get("task_id"), d.get("category"), d.get("chosen"))
            if key in seen:
                continue
            seen.add(key)
            if not all_runs and run_id and d.get("run_id") != run_id:
                continue
            if category and d.get("category") != category:
                continue
            if task and d.get("task_id") != task:
                continue
            out.append(d)
    return out


def validate_decision(d):
    probs = []
    if not isinstance(d, dict):
        return ["决策记录应是 JSON 对象"]
    extra = sorted(set(d) - DECISION_KEYS)
    if extra:
        probs.append("有不认识的字段: %s" % "、".join(extra))
    for k, mx in (("run_id", 120), ("scope", 80), ("category", 60), ("context", 1000), ("chosen", 500), ("rationale", 1000)):
        v = d.get(k)
        if not isinstance(v, str) or not v.strip():
            probs.append("缺必填字符串字段 %s" % k)
        elif len(v) > mx:
            probs.append("%s 超过 %d 字" % (k, mx))
    tid = d.get("task_id")
    if tid is not None and (not isinstance(tid, str) or not tid.strip() or len(tid) > 120):
        probs.append("task_id 应为非空字符串（≤120 字）或 null")
    if d.get("category") in (None, "") or d.get("category") not in DECISION_CATEGORIES:
        probs.append("category 须为 %s 之一" % "/".join(DECISION_CATEGORIES))
    opts = d.get("options_considered")
    if not isinstance(opts, list) or not opts or len(opts) > 20 or not all(isinstance(x, str) and x.strip() for x in opts):
        probs.append("options_considered 应为 1–20 项的非空字符串数组")
    rev = d.get("reversible")
    if not isinstance(rev, bool):
        probs.append("reversible 应为 true 或 false")
    rb = d.get("rollback_hint")
    if not isinstance(rb, str) or len(rb) > 500:
        probs.append("rollback_hint 应为字符串（≤500 字）")
    elif rev is True and not rb.strip():
        probs.append("reversible=true 时必须填写 rollback_hint（如何撤回/回滚）")
    return probs


def render_decisions(items):
    if not items:
        return "（本批暂无已记录的自主决策）"
    L = ["| 时间 | 范围/任务 | 类别 | 选择 | 理由 | 可撤回 / 回滚 |",
         "|------|-----------|------|------|------|---------------|"]
    for d in items:
        who = "%s/%s" % (d.get("scope") or "-", d.get("task_id")) if d.get("task_id") else (d.get("scope") or "-")
        rev = "是：%s" % d.get("rollback_hint") if d.get("reversible") else ("否" + ("（%s）" % d.get("rollback_hint") if d.get("rollback_hint") else ""))
        L.append("| %s |" % " | ".join(cell(x) for x in (d.get("timestamp"), who, d.get("category"), d.get("chosen"), d.get("rationale"), rev)))
    return "\n".join(L)


def cmd_decision(a):
    path = decisions_path(a)
    if a.list:
        if not a.all_runs and not a.run:
            die("decision --list 需指定 --run <run_id> 或 --all-runs")
        items = load_decisions(a, run_id=a.run, all_runs=a.all_runs, category=a.category, task=a.task)
        if a.markdown:
            print(render_decisions(items))
        else:
            print(json.dumps({"ok": True, "file": path, "count": len(items), "decisions": items}, ensure_ascii=False, indent=2))
        return 0
    if not a.run:
        die("记录决策需指定 --run <run_id>")
    if a.file:
        raw = read_input(a.file)
        if not isinstance(raw, dict):
            die("decision --file 应是一个 JSON 对象")
        d = dict(raw)
        d.setdefault("schema", DECISION_SCHEMA)
        d.setdefault("timestamp", now())
        d.setdefault("run_id", a.run)
        if "task_id" not in d:
            d["task_id"] = a.task or None
        if not d.get("scope"):
            d["scope"] = "task" if d.get("task_id") else "batch"
        if "rollback_hint" not in d:
            d["rollback_hint"] = ""
    else:
        if a.reversible and a.irreversible:
            die("--reversible 和 --irreversible 不能同时指定")
        opts = [x.strip() for x in (a.option or []) if x.strip()]
        if a.options:
            s = a.options.strip()
            if s.startswith("["):
                try:
                    parsed = json.loads(s)
                except ValueError as e:
                    die("--options JSON 解析失败：%s" % e)
                if not isinstance(parsed, list) or not all(isinstance(x, str) for x in parsed):
                    die("--options 应为字符串数组或逗号分隔文本")
                opts.extend(x.strip() for x in parsed if x.strip())
            else:
                opts.extend(x.strip() for x in s.split(",") if x.strip())
        d = {
            "schema": DECISION_SCHEMA,
            "timestamp": now(),
            "run_id": a.run,
            "scope": a.scope or ("task" if a.task else "batch"),
            "task_id": a.task or None,
            "category": a.category,
            "context": a.context,
            "options_considered": opts,
            "chosen": a.chosen,
            "rationale": a.rationale,
            "reversible": False if a.irreversible else True,
            "rollback_hint": a.rollback_hint or "",
        }
    probs = validate_decision(d)
    if probs:
        die("决策记录校验没通过，未写入：\n  - " + "\n  - ".join(probs))
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(d, ensure_ascii=False) + "\n")
    count_in_run = len(load_decisions(a, run_id=d["run_id"]))
    print(json.dumps({"ok": True, "file": path, "count_in_run": count_in_run, "decision": d}, ensure_ascii=False, indent=2))
    return 0


def cmd_ledger(a):
    reg = load_reg(a)
    fs = all_facts(reg, a.repo, a.integration)
    rows, _ = recorded_rows(a)
    table = render_table(reg, fs, rows)
    if not a.write:
        print(table)
        return 0
    try:
        text = open(a.write, encoding="utf-8").read()
    except OSError as e:
        die("读不了台账 %s：%s" % (a.write, e))
    i, j = text.find(MARK_BEGIN), text.find(MARK_END)
    if i < 0 or j < i:
        die("台账 %s 里没有 %s … %s 标记：任务表由记录渲染、写在这两行之间（SKILL.md 台账格式）；先把标记加在任务表的位置" % (
            a.write, MARK_BEGIN, MARK_END))
    new = text[:i + len(MARK_BEGIN)] + "\n" + table + "\n" + text[j:]
    dec_items = load_decisions(a, run_id=a.run)
    di, dj = new.find(DEC_BEGIN), new.find(DEC_END)
    if di >= 0 and dj > di:
        new = new[:di + len(DEC_BEGIN)] + "\n" + render_decisions(dec_items) + "\n" + new[dj:]
    atomic_write(a.write, new)
    print(json.dumps({"ok": True, "ledger": a.write, "tasks": len(reg["order"]), "decisions": len(dec_items)}, ensure_ascii=False))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="HQ 记录命令：登记、交付状态、收尾、收口、台账")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(s, repo=False, integration=False):
        s.add_argument("--runs", default=".hq/runs", help="记录目录（默认 .hq/runs）")
        s.add_argument("--run", required=True, help="run_id")
        if repo:
            s.add_argument("--repo", default=None, help="主仓库（默认登记时的仓库）")
        if integration:
            s.add_argument("--integration", default=DEFAULT_INTEGRATION, help="集成分支（默认 hq/integration；没有这个分支时看默认分支）")

    s = sub.add_parser("register", help="派发时整批登记（或 --retry 一个任务）")
    common(s, repo=True)
    s.add_argument("--file")
    s.add_argument("--retry")
    s.add_argument("--tier")
    s.add_argument("--model")
    s.add_argument("--effort")
    s.add_argument("--reason")
    s = sub.add_parser("mark", help="记交付状态：退出、提交、声明、验收（可逐项）")
    common(s, integration=True)
    s.add_argument("--task", required=True)
    s.add_argument("--dispatched", action="store_true")
    s.add_argument("--exited", action="store_true")
    s.add_argument("--claimed")
    s.add_argument("--items")
    s.add_argument("--remaining")
    s.add_argument("--accepted", action="store_true")
    s.add_argument("--rejected", action="store_true")
    s.add_argument("--commit")
    s.add_argument("--no-changes", action="store_true")
    s.add_argument("--blocked")
    s.add_argument("--flags", help="补规则标记，逗号分隔（如 escalation:high）")
    s.add_argument("--cancelled", action="store_true", help="没开工就取消：不用 finish，不算进本 run 应结案数")
    s.add_argument("--handed-off", action="store_true", help="还在做、交给下一批：不用 finish，不算进本 run 应结案数")
    s.add_argument("--minutes", help="仅 channel=F：同步卡片实报的外部用时（分钟）")
    s.add_argument("--review-start", action="store_true", help="记录开始审核的时间戳（用于自动计算 review_wait_min）")
    for name, fn in (("ready", "列出可以派发的后继和要回流的项"), ("status", "交付状态与运行中告警（只读）")):
        s = sub.add_parser(name, help=fn)
        common(s, repo=True, integration=True)
    s = sub.add_parser("finish", help="收尾：一批任务的判断类字段，脚本补事实、校验后写入")
    common(s, repo=True, integration=True)
    s.add_argument("--file", required=True)
    s = sub.add_parser("late", help="收尾之后才发现的问题、用户事后的纠正：记到引入它的任务头上")
    common(s)
    s.add_argument("--task", required=True)
    s.add_argument("--stage", choices=("integration", "user"), help="在哪发现的：合并后（含主干、CI、别的任务） / 用户")
    s.add_argument("--severity", choices=("major", "minor"))
    s.add_argument("--correction", action="store_true", help="用户纠正一次（user_corrections 加 1）")
    s.add_argument("--note", required=True, help="一句话：什么问题、哪里看到的")
    s = sub.add_parser("close", help="收口：按登记表核对，通过才写 run 行")
    common(s, repo=True, integration=True)
    s.add_argument("--file", required=True)
    s = sub.add_parser("decision", help="记录或查询常规战术自主决策（写入 .hq/decisions.jsonl）")
    s.add_argument("--runs", default=".hq/runs", help="记录目录（默认 .hq/runs）")
    s.add_argument("--run", default=None, help="run_id（--list --all-runs 时可省）")
    s.add_argument("--decisions-file", help="决策日志路径（默认 <runs 同级>/decisions.jsonl）")
    s.add_argument("--file", help="从 JSON 文件或 - 读取一条决策")
    s.add_argument("--list", action="store_true", help="查询已记录的决策")
    s.add_argument("--all-runs", action="store_true", help="配合 --list 查看所有 run")
    s.add_argument("--markdown", action="store_true", help="配合 --list 输出 Markdown 表格")
    s.add_argument("--category", choices=DECISION_CATEGORIES, help="决策类别")
    s.add_argument("--scope", help="决策作用域（默认 batch 或 task）")
    s.add_argument("--task", help="关联任务号")
    s.add_argument("--context", help="决策背景")
    s.add_argument("--option", action="append", help="考虑过的备选方案（可重复）")
    s.add_argument("--options", help="备选方案 JSON 数组或逗号分隔文本")
    s.add_argument("--chosen", help="最终选择")
    s.add_argument("--rationale", help="选择理由")
    s.add_argument("--reversible", action="store_true", help="可撤回（默认）")
    s.add_argument("--irreversible", action="store_true", help="不可撤回")
    s.add_argument("--rollback-hint", help="如何撤回/回滚（可撤回时必填）")
    s = sub.add_parser("ledger", help="渲染台账任务表（及可选的决策摘要）")
    common(s, repo=True, integration=True)
    s.add_argument("--decisions-file", help="决策日志路径（默认 <runs 同级>/decisions.jsonl）")
    s.add_argument("--write")
    s = sub.add_parser("show", help="读回登记表（中断恢复）")
    common(s, integration=True)
    s.add_argument("--task")
    a = ap.parse_args(argv)
    return {"register": cmd_register, "mark": cmd_mark, "ready": cmd_ready, "status": cmd_status,
            "finish": cmd_finish, "late": cmd_late, "close": cmd_close, "decision": cmd_decision,
            "ledger": cmd_ledger, "show": cmd_show}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
