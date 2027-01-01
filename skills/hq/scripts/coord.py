#!/usr/bin/env python3
"""协同分支（默认 hq/dispatch）的协议和主会话命令：发布任务包、看状态、同步、等待、验收、返工、取消、接管、暂停。

  coord.py status   [--pack P] [--platform X] [--state S] [--all] [--brief] [--json]     只读，可直接在终端运行
  coord.py publish  --plan <计划.json> [--where auto|local] [--pack-id ID] [--auto] [--dry-run]    发布一批（写界冲突、密钥、直推都会拒绝）
  coord.py sync     [--discover] [--from-branch <会话ID>=<分支>]                          重建本地锁表，取回候选并跑归并门禁，列出要处理的事
  coord.py wait     [--timeout 分钟] [--interval 秒] [--wake-on actionable|all] [--check-pending] [--all]  阻塞到有新事件，返回一行 JSON
  coord.py accept   --id ID --review "<独立审核结论>|none"                               验收：重跑门禁，确认候选没变
  coord.py premerge --id ID                                                              合入前最后核对，输出要合入的提交
  coord.py integrated --id ID --commit <合入后的提交> [--into <分支>] [--squash]          登记已集成，释放写界
  coord.py rework   --id ID --note-file <返工说明.md> [--est-min N] [--platform X --model M --effort E --where W]  新开一次尝试（最多退两次）
  coord.py reclaim  --id ID --reason "<原因>"              收回自己做：作废外派，写界转给主会话，告诉从哪个提交接着做
  coord.py abandon | cancel --id ID --reason "<原因>"      cancel 也可用 --pack P 取消整批
  coord.py discard --id ID --reason "<原因>"               放弃一个“异常”任务并释放它的写界（先看过 show）
  coord.py takeover --pack P --reason "<原因>"             接管别的主会话的批次（留记录）
  coord.py pause | resume [--reason …]                     暂停或恢复所有派发器和自动接力
  coord.py hold --id ID --writes a/**,b.py [--convergent …] [--title …]   登记主会话自己占用的写界
  coord.py release-hold --id ID [--owner O --force --reason …]
  coord.py import-card --id ID --card <卡片.txt|->          执行端没法写分支时，把用户贴回的卡片登记成结果
  coord.py show     --id ID [--prompt]                     看一个任务的全部记录，或手工启动用的提示词
  coord.py archive  [--pack P]     coord.py validate      coord.py whoami

发布、返工、接管、同步时顺手把“这个主会话在哪”登记到协同分支，派发器有新结果就去叫醒它（Codex、Claude 云端；见 wake_address）。
HQ_WAKE=off 不登记，HQ_WAKE=codex:local:<线程ID> 这样写可以手工指定；PLAYBOOK federated.dispatch_notify: false 整个关掉。

在哪跑（--where，默认 PLAYBOOK federated.dispatch_where，再默认 auto）：auto 走云端，只有计划里标了 must_local 的任务在本机跑；
local 整批在本机跑。cloud 是 auto 的另一种写法。云端失败不会自动改到本机。平台不能准确指定模型和思考深度的，一律不发布。

公共参数：--repo . --remote origin --branch <协同分支> --owner <主会话标识> --file <本地锁表>
每条命令先只取协同分支的最新状态，输出里带 basis（分支、提交号、获取时间）。取不到最新状态时只有 status 会用缓存，并标“已过期”。
退出码：0 成功；1 拒绝（冲突、不是归属主会话、状态不对、越界）；2 参数或内容不合格；3 网络或推送失败；124 wait 超时。
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import random
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import coord_exec as cx                                    # noqa: E402
from coord_exec import CoordError, ID_RE, SHA_RE, BRANCH_RE, SCHEMA, dump, now_utc, parse_ts, scrub   # noqa: E402


def _load(name, fn):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, fn))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fl = _load("hq_federated_locks", "federated-locks.py")
te = _load("hq_tier_effort", "tier_effort.py")

RESERVED = ("dispatch", "runs", "integration", "main", "master", "wip", "retro", "archive", "head")
RESERVED_PREFIX = ("wip-", "retro-")
LMHX = ("low", "medium", "high", "xhigh")
# 平台 → (模型名整串匹配, 能准确指定的思考深度)。派发器只接受这里有的；深度不在列表里就拒绝，不就近降档，也不用平台的默认档。
# antigravity 的深度和 backends/antigravity.sh 的 agy_efforts 一致，改表时两处一起改；deepseek 见 backends/dsh.sh。
MODELS = {
    "antigravity": ((r"gemini-(?:helium|4-hydrogen|4-neon)", LMHX),
                    (r"gemini-4-(?:carbon|argon)|claude-(?:opus|sonnet)-5-5", LMHX[:3]),
                    (r"gemini-pro-orchestrator(?:-neon|-argon)?", ())),
    # 各型号支持的档位见 code.claude.com/docs/en/model-config（2026-12-24 核对）；不支持的档位 CLI 会悄悄换成别的，所以按型号写死
    "claude": ((r"(?:claude-)?(?:fable(?:-\d{1,2}){0,2}|opus(?:-4-[7-9]|-[5-9](?:-\d{1,2})?)?|sonnet(?:-[5-9](?:-\d{1,2})?)?|haiku(?:-5-5)?)",
                LMHX + ("max",)),
               (r"(?:claude-)?(?:opus|sonnet)-4-6", LMHX[:3] + ("max",)),
               (r"(?:claude-)?(?:opus|sonnet|haiku)(?:-\d{1,2}){1,2}", ())),
    "codex": ((r"gpt-\d{1,2}(?:\.\d{1,2})?(?:-[a-z]{2,12}){0,2}", LMHX),),
    "deepseek": ((r"deepseek-[a-z0-9.-]{1,40}", ("low", "high", "max")),),
    "kimi": (), "opencode": (), "cursor": (),
}
NO_DEPTH = {      # 不能指定、或没法确认生效的平台：不派发，手贴提示词照常可用
    "kimi": "Kimi 命令行没有思考深度参数",
    "opencode": "OpenCode 会不会按指定的思考深度运行还没有核实过",
    "cursor": "Cursor 命令行没有思考深度参数",
}
WHERE = ("auto", "local")                                      # auto：走云端，标了 must_local 的在本机；命令里写 cloud 也认
CLOUD = ("antigravity", "claude", "codex")                    # 有云端后端的平台：cloud-backends/<平台>.py
NO_CLOUD = {"deepseek": "DeepSeek 没有云端任务入口"}
STATES = {
    "published": "等待派发", "claimed": "已认领", "launched": "已启动", "started": "已开工", "delivered": "已交付",
    "accepted": "已验收", "integrated": "已集成", "failed": "失败", "rework": "待返工", "cancelled": "取消",
    "abandoned": "放弃", "dispatch_unknown": "启动不明", "anomaly": "异常",
}
TERMINAL = ("integrated", "cancelled", "abandoned")
IN_FLIGHT = ("claimed", "launched", "started", "dispatch_unknown")
EVENT_STATES = ("started", "delivered", "failed", "dispatch_unknown", "anomaly")
ACTIONABLE_STATES = ("delivered", "failed", "dispatch_unknown", "anomaly")
CLAIM_STALE_MIN = 30          # 认领或启动后这么久没有下文，算启动不明
BEAT_MIN = 10                 # 执行端和派发器隔多久报一次“还在”
SILENT_MIN = 30               # 一直在报的，这么久没消息就算疑似出事
PUSH_MIN = 60                 # 超过预计 2 倍、又这么久没推过代码，就该主会话收回
MAX_REWORKS = 2               # 交付后最多退回外派重做几次，再不过由主会话收回
SILENT_WIDE_MIN = 60          # 平台不让后台定时报的，放宽到这么久，还要超过预计用时
LEASE_MIN = 60                # 一次验收占位的有效期；同一会话每步都会续
ALARMS = ("lost", "offline", "stuck", "overdue", "looping", "undispatched")          # wait 会为这些返回一次；脚本自己不重派、不收回
SUSPECT = {"lost": "疑似中断", "offline": "电脑可能离线", "stuck": "疑似卡住", "slow": "比预计慢", "overdue": "超时该收回", "looping": "自审过多该收回", "undispatched": "没有派发器来取"}
TAKE_BACK = ("overdue", "looping")          # 还在跑，但该主会话收回
RECENT_H = 72
ERROR_CODES = ("no_cloud_channel", "untrusted_dir", "not_logged_in", "quota", "busy", "model_unavailable",
               "project_not_found", "cli_missing", "cli_failed", "start_timeout", "interrupted", "local_refused",
               "no_local_slot", "worker_failed", "cloud_disabled", "cli_outdated",
               "project_mismatch", "project_unconfirmed", "env_full", "resource_exhausted")


# ---------- schemas ----------
def _s(maxlen=500, rx=None, empty=True):
    def chk(v):
        if not isinstance(v, str) or len(v) > maxlen or (not empty and not v.strip()):
            return "要是不超过 %d 字的字符串%s" % (maxlen, "" if empty else "，不能为空")
        if rx and not rx.match(v):
            return "写法不合法: %r" % v[:80]
        return None
    return chk


def _one(*vals):
    return lambda v: None if v in vals and not isinstance(v, bool) else "只能是 %s" % "、".join(map(str, vals))


def _int(lo, hi):
    return lambda v: None if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else "要是 %d–%d 的整数" % (lo, hi)


def _num(v):
    return None if v is None or (isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1e6) else "要是数字"


def _bool(v):
    return None if isinstance(v, bool) else "要是 true 或 false"


def _ts(v):
    return None if parse_ts(v) else "要是 UTC 时间（2026-01-02T03:04:05Z）"


def _strs(maxlen=200, rx=None):
    one = _s(maxlen, rx, empty=False)

    def chk(v):
        if not isinstance(v, list) or len(v) > 200:
            return "要是字符串数组"
        return next((e for e in map(one, v) if e), None)
    return chk


def _paths(v):
    if not isinstance(v, list) or len(v) > 500 or not all(isinstance(x, str) for x in v):
        return "要是路径数组"
    try:
        fl.norm_list(v, strict=True)
    except ValueError as e:
        return str(e)
    return None


def _obj(v):
    return None if isinstance(v, dict) and len(json.dumps(v)) < 20000 else "要是对象"


ID, SHA, BR = _s(64, ID_RE, False), _s(64, SHA_RE, False), _s(200, BRANCH_RE, False)
REPO_ID_RE = re.compile(r"\A[A-Za-z0-9._:/@~-]{1,300}\Z")
MODEL_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._/-]{0,100}\Z")
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
WAKE = {("codex", "cloud"): UUID, ("codex", "local"): UUID, ("claude", "cloud"): r"session_[0-9A-Za-z]{8,64}"}   # 能从外面叫醒的主会话和它的 ID 写法
TOOL_RE = re.compile(r"\Atools/exec-[0-9a-f]{16}\.py\Z")
HEX64 = re.compile(r"\A[0-9a-f]{64}\Z")
OPT = True
_ATT = {"id": (ID,), "attempt": (_int(1, 999),)}
_RES = dict(_ATT, **{
    "claim": (_int(0, 99),), "status": (_one("DONE", "PARTIAL", "FAILED"),), "done": (_strs(), OPT), "remaining": (_s(4000), OPT),
    "target": (_s(200), OPT), "base": (SHA, OPT), "candidate": (SHA, OPT), "code_branch": (BR,), "diff_stat": (_s(300), OPT),
    "review": (_s(4000), OPT), "ci": (_s(4000), OPT), "cleanup": (_s(1000), OPT), "risks": (_s(4000), OPT),
    "executor": (_s(100),), "model": (_s(100),), "effort": (_s(40),), "minutes": (_num, OPT), "finished_at": (_ts,),
    "reason": (_one("blocked", "aborted", "timeout", "paused"), OPT), "note": (_s(2000), OPT)})
SCHEMAS = {   # kind → {字段: (检查, 可选?)}；字段清单是固定的，多出来的字段不合格
    "meta": {"branch": (BR,), "created_at": (_ts,)},
    "pack": {"pack_id": (ID,), "owner": (ID,), "repo": (_s(300, REPO_ID_RE, False),), "base_sha": (SHA,), "target": (BR,),
             "created_at": (_ts,), "auto": (_bool,), "tasks": (_strs(64, ID_RE),), "hq_exclusive_files": (_paths,),
             "convergent_files": (_paths,)},
    "owner": {"pack_id": (ID,), "seq": (_int(1, 9999),), "owner": (ID,), "previous": (ID,), "at": (_ts,), "reason": (_s(1000, None, False),)},
    "task": {"pack_id": (ID,), "id": (ID,), "title": (_s(300),), "tasks": (_strs(),), "tier": (_s(2),), "work_kind": (_s(20),),
             "est_min": (_num,), "writes": (_paths,), "convergent": (_paths,), "code_branch": (BR,), "must_local": (_s(300),), "created_at": (_ts,), "risk": (_int(2, 2), OPT)},
    "attempt": dict(_ATT, pack_id=(ID,), where=(_one(*WHERE),), platform=(_one(*MODELS),), model=(_s(100, MODEL_RE, False),), effort=(_s(20),),
                    base_sha=(SHA,), start_from=(SHA,), start_branch=(BR, OPT), code_branch=(BR, OPT), target=(BR,), est_min=(_num, OPT), prompt_sha256=(_s(64, HEX64),), brief_sha256=(_s(64, HEX64),),
                    tool=(_s(100, TOOL_RE),), by=(ID,), reason=(_s(1000),), created_at=(_ts,)),
    "claim": dict(_ATT, pack_id=(ID,), claim=(_int(1, 99),), dispatcher=(ID,), nonce=(ID,), channel=(_one("cloud", "local"),),
                  platform=(_one(*MODELS),), model=(_s(100, MODEL_RE, False),), effort=(_s(20),), claimed_at=(_ts,)),
    "dispatch": dict(_ATT, claim=(_int(1, 99),), dispatcher=(ID,), state=(_one("launched", "failed", "unknown"),),
                     code=(_one("", *ERROR_CODES),), message=(_s(500),), session_ref=(_s(200),), launched_at=(_s(20),), updated_at=(_ts,)),
    "start": dict(_ATT, claim=(_int(0, 99),), started_at=(_ts,), executor=(_s(100),), model=(_s(100),), effort=(_s(40),), code_branch=(BR,),
                  session=(ID, OPT)),
    "result": _RES, "card": _RES,
    "progress": dict(_ATT, claim=(_int(0, 99),), at=(_ts,), step=(_int(0, 99),), steps=(_int(0, 99),), step_at=(_ts,), auto=(_int(0, 9999),), review_round=(_int(1, 99), OPT)),
    "lease": dict(_ATT, holder=(ID,), by=(ID,), at=(_ts,)),
    "dispatcher": {"dispatcher": (ID,), "at": (_ts,), "state": (_one("online", "offline"),), "local": (_bool,)},
    "verdict": dict(_ATT, decision=(_one("accept", "rework", "abandon"),), by=(ID,), at=(_ts,), candidate=(SHA, OPT),
                    gate=(_obj, OPT), review=(_s(4000), OPT), note=(_s(4000),)),
    "integrated": dict(_ATT, by=(ID,), at=(_ts,), commit=(SHA,), into=(BR,), candidate=(SHA,), note=(_s(1000), OPT)),
    "cancel": {"id": (ID,), "by": (ID,), "at": (_ts,), "reason": (_s(1000, None, False),)},
    "discard": {"id": (ID,), "by": (ID,), "at": (_ts,), "reason": (_s(1000, None, False),)},
    "hold": {"id": (ID,), "owner": (ID,), "title": (_s(300),), "writes": (_paths,), "convergent": (_paths,), "created_at": (_ts,),
             "source": (_one("manual", "lock_table"),)},
    "session": {"owner": (ID,), "platform": (_one("codex", "claude"),), "place": (_one("cloud", "local"),), "ref": (_s(80),),
                "at": (_ts,)},
    "pause": {"paused": (_bool,), "by": (ID,), "at": (_ts,), "reason": (_s(1000),)},
}


def record(kind, **fields):
    return dict({"schema": SCHEMA, "kind": kind}, **fields)


def check_record(kind, rec):
    """None when the record is exactly what the protocol allows, else a sentence saying what is wrong."""
    if not isinstance(rec, dict):
        return "不是 JSON 对象"
    if rec.get("schema") != SCHEMA:
        return "协议版本是 %r，这个版本的 hq 只认 %d（先升级 hq）" % (rec.get("schema"), SCHEMA)
    if rec.get("kind") != kind:
        return "kind 应为 %s，实际 %r" % (kind, rec.get("kind"))
    spec = SCHEMAS[kind]
    extra = sorted(set(rec) - set(spec) - {"schema", "kind"})
    if extra:
        return "有协议外的字段: %s" % ", ".join(extra)[:200]
    for k, rule in spec.items():
        if k not in rec:
            if len(rule) > 1:
                continue
            return "缺字段 %s" % k
        err = rule[0](rec[k])
        if err:
            return "%s %s" % (k, err)
    if kind in ("result", "card"):
        need = ("reason", "note") if rec["status"] == "FAILED" else ("done", "remaining", "base", "candidate")
        lack = [k for k in need if k not in rec]
        if lack:
            return "缺字段 %s" % "、".join(lack)
    if kind == "session" and not re.fullmatch(WAKE.get((rec["platform"], rec["place"]), r"(?!)"), rec["ref"]):
        return "主会话地址不合法"
    if kind == "attempt":
        return model_error(rec["platform"], rec["model"], rec["effort"])
    return None


def model_error(platform, model, effort):
    if platform not in MODELS:
        return "不认识的平台 %r" % platform
    if platform in NO_DEPTH:
        return "%s，不能保证按指定的模型和思考深度跑，不派发：换平台，或手贴提示词" % NO_DEPTH[platform]
    for rx, efforts in MODELS[platform]:
        if re.fullmatch(rx, model or ""):
            if effort in efforts:
                return None
            if not efforts:
                return "%s 上的 %s 不能指定思考深度，不派发：换一个模型" % (platform, model)
            return "%s 上的 %s %s（可用：%s）" % (platform, model, "没有思考深度 %r" % effort if effort else "没有写思考深度", "、".join(efforts))
    return "平台 %s 的白名单里没有模型 %r" % (platform, model)


# ---------- snapshot ----------
def _pat(tail):
    return re.compile(r"\A(?:packs|archive)/(?P<pack>[^/]+)/" + tail + r"\Z")


FILES = (   # (路径模式, kind, 写入方, 写一次)
    (_pat(r"pack\.json"), "pack", "hq", True),
    (_pat(r"owners/(?P<seq>\d{4})\.json"), "owner", "hq", True),
    (_pat(r"(?P<sid>[^/]+)/task\.json"), "task", "hq", True),
    (_pat(r"(?P<sid>[^/]+)/cancel\.json"), "cancel", "hq", True),
    (_pat(r"(?P<sid>[^/]+)/discard\.json"), "discard", "hq", True),
    (_pat(r"(?P<sid>[^/]+)/a(?P<n>\d+)/attempt\.json"), "attempt", "hq", True),
    (_pat(r"(?P<sid>[^/]+)/a(?P<n>\d+)/(?:brief|prompt)\.md"), None, "hq", True),
    (_pat(r"(?P<sid>[^/]+)/a(?P<n>\d+)/(?P<name>verdict|integrated|card)\.json"), "*", "hq", True),
    (_pat(r"(?P<sid>[^/]+)/a(?P<n>\d+)/claim-(?P<k>\d+)\.json"), "claim", "dispatcher", True),
    (_pat(r"(?P<sid>[^/]+)/a(?P<n>\d+)/dispatch-(?P<k>\d+)\.json"), "dispatch", "dispatcher", False),
    (_pat(r"(?P<sid>[^/]+)/a(?P<n>\d+)/(?P<name>start|result)\.json"), "*", "executor", True),
    (_pat(r"(?P<sid>[^/]+)/a(?P<n>\d+)/result\.md"), None, "executor", True),
    (_pat(r"(?P<sid>[^/]+)/a(?P<n>\d+)/progress\.json"), "progress", "executor", False),
    (_pat(r"(?P<sid>[^/]+)/a(?P<n>\d+)/lease\.json"), "lease", "hq", False),
    (re.compile(r"\Adispatchers/(?P<disp>[^/]+)\.json\Z"), "dispatcher", "dispatcher", False),
    (re.compile(r"\Aholds/(?P<owner>[^/]+)/(?P<hid>[^/]+)\.json\Z"), "hold", "hq", False),
    (re.compile(r"\Asessions/(?P<owner>[^/]+)\.json\Z"), "session", "hq", False),
    (re.compile(r"\Acontrol/pause\.json\Z"), "pause", "hq", False),
    (re.compile(r"\Ameta\.json\Z"), "meta", "hq", True),
    (re.compile(r"\AREADME\.md\Z"), None, "hq", False),
    (re.compile(r"\Atools/exec-[0-9a-f]{16}\.py\Z"), None, "hq", True),
)


def classify(path):
    for rx, kind, role, once in FILES:
        m = rx.match(path)
        if m:
            g = m.groupdict()
            return g.get("name") if kind == "*" else kind, role, once, g
    return None, None, None, {}


def history_problems(co, commit):
    """{path: why} for write-once files that were changed, removed or created by the wrong kind of commit."""
    rc, out, err = co.git("log", "--first-parent", "-m", "--no-renames", "--raw", "--no-abbrev", "-z", "--format=%x01%H", commit)
    if rc != 0:
        raise CoordError("git_failed", "读不了协同分支的历史: %s" % err, 3)
    bad, items = {}, []

    def close():
        adds = {(p, new) for st, p, _old, new in items if st == "A"}
        roles, dirs = {}, set()
        for st, p, old, new in items:
            if st == "D" and p.startswith("packs/") and ("archive/" + p[6:], old) in adds:
                continue
            if st == "A" and p.startswith("archive/") and any(s == "D" and q == "packs/" + p[8:] and o == new for s, q, o, _n in items):
                continue
            _k, role, once, g = classify(p)
            if role is None:
                continue
            if st != "A" and once:
                bad[p] = "只写一次的文件被%s过" % ("删除" if st == "D" else "修改")
            roles.setdefault(role, []).append(p)
            if role == "executor":
                dirs.add((g["pack"], g["sid"], g["n"]))
        if len(roles) > 1 or len(dirs) > 1:
            for ps in roles.values():
                for p in ps:
                    bad.setdefault(p, "同一个提交写了不同角色或不同任务的文件")

    toks, i = out.decode("utf-8", "replace").split("\0"), 0
    while i < len(toks):
        t = toks[i].lstrip("\n")
        if t.startswith("\x01"):
            close()
            items = []
        elif t.startswith(":"):
            f = t[1:].split()
            items.append((f[4][0], toks[i + 1], f[2], f[3]))
            i += 1
        i += 1
    close()
    return bad


class Snap:
    """Everything on the branch at one commit, with every record checked."""

    def __init__(self, co, commit, heads=None, from_branch=None):
        self.co, self.commit, self.basis = co, commit, dict(co.basis)
        self.packs, self.holds, self.sessions, self.pause, self.problems = {}, {}, {}, None, []
        self.dispatchers = {}
        self.tree = co.tree(commit) if commit else {}
        if commit:
            self._load()
            self._attach_fallback(heads or {}, from_branch or {})

    def _slot(self, g):
        p = self.packs.setdefault(g["pack"], {"id": g["pack"], "pack": None, "owners": [], "archived": False, "tasks": {}, "bad": []})
        if "sid" not in g:
            return p, None, None
        t = p["tasks"].setdefault(g["sid"], {"id": g["sid"], "task": None, "cancel": None, "discard": None, "attempts": {}, "bad": []})
        if "n" not in g:
            return p, t, None
        return p, t, t["attempts"].setdefault(int(g["n"]), {"n": int(g["n"]), "claims": {}, "dispatch": {}})

    def _load(self):
        want = {}
        for path, (mode, blob) in self.tree.items():
            kind, _role, _once, g = classify(path)
            if kind is None:
                if not any(rx.match(path) for rx, _k, _r, _o in FILES):
                    self.problems.append("协议外的文件: %s" % path)
                continue
            if mode != "100644":
                self.problems.append("%s 不是普通文件" % path)
                continue
            want[path] = (blob, kind, g)
        blobs = self.co.blobs([b for b, _k, _g in want.values()])
        for path in sorted(want):
            blob, kind, g = want[path]
            try:
                rec = json.loads((blobs[blob] or b"").decode("utf-8"))
                err = check_record(kind, rec)
            except ValueError:
                rec, err = None, "不是合法 JSON（或太大）"
            err = err or self._path_mismatch(kind, rec, g)
            self._put(path, kind, g, rec, err)
        meta = self.co.read_json(self.commit, "meta.json")
        if not meta:
            raise CoordError("not_coord_branch", "分支 %s 上没有 meta.json，不是 hq 的协同分支：核对分支名" % self.co.branch, 2)
        if meta.get("schema") != SCHEMA:
            raise CoordError("schema", "协同分支的协议版本是 %r，这个版本的 hq 只认 %d" % (meta.get("schema"), SCHEMA), 2)
        if meta.get("branch") != self.co.branch:
            raise CoordError("branch_mismatch", "协同分支登记的名字是 %r，这里用的是 %r：主会话和派发器的 PLAYBOOK dispatch_branch 要一致"
                             % (meta.get("branch"), self.co.branch), 2)
        for path, why in history_problems(self.co, self.commit).items():
            _k, _r, _o, g = classify(path)
            msg = "%s：%s" % (path, why)
            if "pack" in g and (g["pack"] in self.packs or path.startswith("packs/")):        # 整个目录被删掉的批次也要占着写界
                p, t, _a = self._slot({k: v for k, v in g.items() if k in ("pack", "sid", "n") and v is not None})
                (t or p)["bad"].append(msg)
            else:
                self.problems.append(msg)
        for p, t in self.tasks():
            t["scope"] = self._scope(p, t)

    def _scope(self, p, t):
        """(writes, convergent) this task holds. When task.json was changed or cannot be read, what it first said counts too;
        when nothing readable is left, everything, so that nobody publishes over an unknown scope."""
        recs = [t["task"]] if t["task"] else []
        if not recs or any("/task.json" in x for x in t["bad"]):
            path = "packs/%s/%s/task.json" % (p["id"], t["id"])
            rc, out, _ = self.co.git("log", "--first-parent", "--reverse", "--diff-filter=A", "--format=%H", self.commit, "--", path)
            for sha in out.decode().split()[:1] if rc == 0 else []:
                old = self.co.read_json(sha, path)
                if old and not check_record("task", old):
                    recs.append(old)
        if not recs:
            return ["**"], []
        return fl.union(*[r["writes"] for r in recs]) if len(recs) > 1 else recs[0]["writes"], \
            fl.union(*[r["convergent"] for r in recs]) if len(recs) > 1 else recs[0]["convergent"]

    @staticmethod
    def _path_mismatch(kind, rec, g):
        for key, field in (("pack", "pack_id"), ("sid", "id"), ("hid", "id"), ("owner", "owner"), ("disp", "dispatcher")):
            if g.get(key) is not None and field in SCHEMAS[kind] and rec[field] != g[key]:
                return "%s 和路径对不上" % field
        for key, field in (("n", "attempt"), ("k", "claim"), ("seq", "seq")):
            if g.get(key) is not None and field in SCHEMAS[kind] and rec[field] != int(g[key]):
                return "%s 和路径对不上" % field
        return None

    def _put(self, path, kind, g, rec, err):
        if kind == "hold":
            if err:
                self.problems.append("%s：%s" % (path, err))
            else:
                self.holds[(rec["owner"], rec["id"])] = rec
            return
        if kind == "dispatcher":
            if err:
                self.problems.append("%s：%s" % (path, err))
            else:
                self.dispatchers[rec["dispatcher"]] = rec
            return
        if kind in ("progress", "lease") and err:            # 只是提示用的，坏了不算任务异常
            self.problems.append("%s：%s" % (path, err))
            return
        if kind == "session":
            if err:
                self.problems.append("%s：%s" % (path, err))
            else:
                self.sessions[rec["owner"]] = rec
            return
        if kind == "pause":
            if err:          # an unreadable stop sign is still a stop sign
                self.problems.append("%s：%s" % (path, err))
                rec = {"paused": True, "by": "?", "at": "", "reason": "暂停标记读不了，按已暂停处理"}
            self.pause = rec
            return
        if kind == "meta":
            return
        p, t, a = self._slot(g)
        if path.startswith("archive/") and kind == "pack":
            p["archived"] = True
        if err:
            (t or p)["bad"].append("%s：%s" % (path, err))
            if kind in ("start", "result", "card") and a is not None:
                a["bad_" + kind] = err
            return
        if kind == "pack":
            p["pack"] = rec
        elif kind == "owner":
            p["owners"].append(rec)
        elif kind in ("task", "cancel", "discard"):
            t[kind] = rec
        elif kind in ("claim", "dispatch"):
            a[{"claim": "claims", "dispatch": "dispatch"}[kind]][rec["claim"]] = rec
        else:
            a[kind] = rec

    def _attach_fallback(self, heads, from_branch):
        """Executors that could not push this branch leave their record in empty commits on the code branch."""
        for p, t in self.tasks():
            if not t["attempts"] or t["cancel"]:
                continue
            a = t["attempts"][max(t["attempts"])]
            br = from_branch.get(t["id"]) or branch_of(t["id"], a)
            head = heads.get(br)
            if a.get("result") or a.get("card") or a.get("verdict") or not head:
                continue
            if not self.co.rev(head):
                self.co.fetch_refs("+refs/heads/%s:refs/remotes/%s/%s" % (br, self.co.remote, br))
            if a.get("start") and self.co.rev(head) and head != (a.get("attempt") or {}).get("start_from"):
                when = self.co.git("show", "-s", "--format=%ct", head)[1].decode().strip()
                if when.isdigit() and int(when) < time.time() + 300:      # 提交时间由执行端的机器说了算：离谱的、在将来的都不当消息
                    a["code_at"] = time.strftime(cx.TS_FMT, time.gmtime(int(when)))
            for rec in self.co.fallback_records(head)[0]:
                kind = rec.get("kind")
                if kind in ("start", "result") and kind not in a and not check_record(kind, rec) \
                        and rec["id"] == t["id"] and rec["attempt"] == a["n"]:
                    a[kind] = dict(rec, code_branch=br)
                    a["via"] = br

    def tasks(self):
        for pid in sorted(self.packs):
            for sid in sorted(self.packs[pid]["tasks"]):
                yield self.packs[pid], self.packs[pid]["tasks"][sid]

    def find(self, sid):
        for p, t in self.tasks():
            if t["id"] == sid:
                return p, t
        raise CoordError("no_task", "协同分支上没有任务 %s" % sid, 1)

    def paused(self):
        return self.pause if self.pause and self.pause.get("paused") else None

    def views(self, now=None):
        seen = self.dispatcher_seen()
        return [derive_task(p, t, now, seen) for p, t in self.tasks()]

    def dispatcher_seen(self):
        """{"any": rec, "local": rec}: the newest sign of life of a dispatcher, and of one that may run tasks itself.
        One-shot dispatchers write no presence record, so claims count too, but never hide one that says it is online."""
        recs = list(self.dispatchers.values())
        for _p, t in self.tasks():
            for a in t["attempts"].values():
                recs += [{"at": c["claimed_at"], "state": "offline", "local": c["channel"] == "local"} for c in a["claims"].values()]
        fresh = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=SILENT_MIN)).strftime(cx.TS_FMT)
        recs.sort(key=lambda r: (r["state"] == "online" and r["at"] > fresh, r["at"]))
        return {"any": recs[-1] if recs else None, "local": next((r for r in reversed(recs) if r["local"]), None)}


def owner_of(p):
    """(current owner, everyone who ever owned it, problem)."""
    if not p["pack"]:
        return None, set(), "缺 pack.json"
    cur, ever = p["pack"]["owner"], {p["pack"]["owner"]}
    for i, o in enumerate(sorted(p["owners"], key=lambda x: x["seq"]), 1):
        if o["seq"] != i or o["previous"] != cur:
            return cur, ever, "接管记录不连续"
        cur = o["owner"]
        ever.add(cur)
    return cur, ever, None


def minutes_since(ts, now):
    t = parse_ts(ts)
    return max(0.0, (now - t).total_seconds() / 60.0) if t else None


def branch_of(sid, a):
    """The code branch of one attempt. Attempts published before 0.30 do not name it: they all used hq/<id>."""
    return (a.get("attempt") or {}).get("code_branch") or "hq/" + sid


def estimate(a, task):
    """Minutes this attempt should take: a rework may have its own number, otherwise the task's."""
    return (a.get("attempt") or {}).get("est_min") or task.get("est_min") or 60


def health(a, start, task, elapsed, local, now):
    """(suspect, sentence) for a started task: is it alive, is it moving, has it run so long that the main session should take it back?
    Nothing is restarted or taken back here; that is the main session's step."""
    pr = a.get("progress") if (a.get("progress") or {}).get("claim") == start["claim"] else None
    ago = lambda *ts: min(minutes_since(x, now) for x in ts if x)
    quiet, still = ago(start["started_at"], (pr or {}).get("at"), a.get("code_at")), ago(start["started_at"], (pr or {}).get("step_at"), a.get("code_at"))
    est, auto, unpushed = estimate(a, task), (pr or {}).get("auto", 0), ago(start["started_at"], a.get("code_at"))
    timed = auto >= (1 if local else 2)                      # 定时报真的跑起来过，之后没声音才说明问题
    late = "已超过预计用时 2 倍" if elapsed > 2 * est else ""
    silent = quiet > SILENT_MIN and timed or quiet > SILENT_WIDE_MIN and elapsed > est
    if late and unpushed > PUSH_MIN and not (local and silent):          # 本机没声音多半是电脑关了：开机后会接着做，不算拖
        return "overdue", "超时该收回：已用 %d 分钟，预计 %g 分钟，%d 分钟没有推送代码" % (elapsed, est, unpushed)
    if silent:
        if local:
            return "offline", "电脑可能关机、断网，或派发器停了：%d 分钟没有消息%s" % (quiet, "，" + late if late else "")
        return "lost", "疑似中断：%d 分钟没有消息，也没有新提交%s" % (quiet, "，" + late if late else "")
    rnd, cap = (pr or {}).get("review_round") or 0, fl.self_review_cap(task.get("risk"))
    if rnd > cap:
        return "looping", "自审过多该收回：已经到第 %d 轮，上限 %d 轮，多半是做法不对，再审也收不住" % (rnd, cap)
    if late and pr and still > SILENT_MIN:
        return "stuck", "疑似卡住：还在运行，但 %d 分钟没有进展，%s" % (still, late)
    return ("slow", late + ("，会话还在运行" if pr else "，这个平台没有报进展")) if late else ("", "")


def unclaimed(att, task, local, seen, now):
    """(suspect, attention, sentence) for a published task nobody has claimed: does a dispatcher look alive?"""
    rec = (seen or {}).get("local" if local else "any")
    gone = minutes_since(rec["at"], now) if rec else None
    if rec and rec["state"] == "online" and gone <= SILENT_MIN:
        return "", None, "等派发器来取，它 %d 分钟前还在" % gone
    who = "能在本机执行（--allow-local）的派发器" if local else "派发器"
    why = "%s %d 分钟没露面，任务还没开始" % (who, gone) if rec else "还没有%s露过面，任务还没开始" % who
    waited = minutes_since(att.get("created_at"), now) or 0
    return ("undispatched", "human", why) if waited > SILENT_MIN else ("", "human" if local else None, why)


def next_step(v):
    """What to do about a task, in one line."""
    if v["state"] == "started":
        return {"lost": "到平台上看那个会话还在不在：在就等，没了就返工（rework）或取消（cancel）",
                "offline": "看那台电脑开着没有、派发器在不在跑：恢复后重开派发器会接着等，不用重派",
                "stuck": "到平台上打开那个会话看卡在哪：能继续就让它继续，不行就返工（rework）",
                "overdue": "主会话收回自己做，不用再问用户：coord.py reclaim --id %s --reason \"<原因>\"" % v["id"],
                "looping": "主会话收回，先查根本原因、换做法再做：coord.py reclaim --id %s --reason \"<原因>\"" % v["id"],
                "slow": "可以再等等，或到平台上看一眼"}.get(v["suspect"], "等着，不用处理")
    return {"published": "在装了 hq 的电脑上开派发器：dispatch.py --watch%s" % (" --allow-local" if v["where"] == "local" else ""),
            "claimed": "等着，不用处理", "launched": "等着，不用处理",
            "dispatch_unknown": "到平台上看有没有会话在跑：有就等，没有就 dispatch.py --retry %s" % v["id"],
            "failed": "看原因，再返工（rework）、重派（dispatch.py --retry %s）或取消（cancel）" % v["id"],
            "delivered": "运行 /hq --sync 收结果", "accepted": "运行 /hq --sync 合入", "rework": "运行 /hq --sync 发布下一次尝试",
            "anomaly": "coord.py show --id %s 看原始记录" % v["id"]}.get(v["state"], "")


def derive_task(p, t, now=None, seen=None):
    """The one place that turns records into a state. Main sessions and dispatchers both use it."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    owner, ever, owner_err = owner_of(p)
    task, pack = t["task"] or {}, p["pack"] or {}
    bad = list(p["bad"]) + list(t["bad"]) + ([owner_err] if owner_err else [])
    notes = []
    if not t["task"]:
        bad.append("缺 task.json")
    elif t["id"] not in pack.get("tasks", [t["id"]]) or task["code_branch"] != "hq/" + t["id"]:
        bad.append("任务不在批次清单里，或代码分支名不对")
    ns = sorted(t["attempts"])
    a = t["attempts"][ns[-1]] if ns else {"n": 0, "claims": {}, "dispatch": {}}
    if ns != list(range(1, len(ns) + 1)) or any("attempt" not in t["attempts"][n] for n in ns) or not ns:
        bad.append("尝试编号不连续，或缺 attempt.json")
    for n in ns:
        x = t["attempts"][n]
        att, ver, res = x.get("attempt") or {}, x.get("verdict"), x.get("result") or x.get("card")
        ks = sorted(x["claims"])
        if ks != list(range(1, len(ks) + 1)):
            bad.append("a%d 的认领编号不连续" % n)
        for k, d in x["dispatch"].items():
            if k not in x["claims"] or x["claims"][k]["dispatcher"] != d["dispatcher"]:
                bad.append("a%d 的派发记录不是认领者写的" % n)
        for k in ks:
            if any(x["claims"][k][f] != att.get(f) for f in ("platform", "model", "effort")):
                bad.append("a%d 认领的平台、模型或深度和任务不一致" % n)
        for kind in ("start", "result"):
            if x.get(kind) and x[kind]["claim"] and x[kind]["claim"] not in x["claims"]:
                bad.append("a%d 的%s引用了不存在的认领" % (n, "开工标记" if kind == "start" else "结果"))
        if x.get("start") and x.get("result") and x["start"]["claim"] != x["result"]["claim"]:
            bad.append("a%d 的开工标记和结果来自不同会话" % n)
        if ver:
            if ver["by"] not in ever:
                bad.append("a%d 的验收人不是归属主会话" % n)
            if ver["decision"] == "accept" and (not res or res["status"] == "FAILED" or ver.get("candidate") != res.get("candidate")):
                bad.append("a%d 已验收，但没有对应的结果" % n)
        if x.get("integrated") and (not ver or ver["decision"] != "accept" or x["integrated"]["by"] not in ever
                                    or x["integrated"]["candidate"] != ver.get("candidate")):
            bad.append("a%d 已集成，但没有对应的验收" % n)
        if n != ns[-1] and (not ver or ver["decision"] != "rework"):
            bad.append("a%d 没有返工结论就有了下一次尝试" % n)
    if t["cancel"] and t["cancel"]["by"] not in ever:
        bad.append("取消人不是归属主会话")

    att, start, res = a.get("attempt") or {}, a.get("start"), a.get("result") or a.get("card")
    k = max(a["claims"]) if a["claims"] else 0
    claim, disp, ver = a["claims"].get(k), a["dispatch"].get(k), a.get("verdict")
    code, message = "", ""
    if t["cancel"]:
        state = "cancelled"
        if res or (start and not res):
            notes.append("取消前已开工：云端会话可能还在跑，它的结果不会被采用")
    elif a.get("integrated"):
        state = "integrated"
    elif ver:
        state = {"accept": "accepted", "rework": "rework", "abandon": "abandoned"}[ver["decision"]]
    elif res:
        state = "failed" if res["status"] == "FAILED" else "delivered"
        if state == "failed":
            code, message = res["reason"], res["note"]
    elif start:
        state = "started"
    elif claim:
        state = "claimed"
        since = minutes_since(claim["claimed_at"], now)
        if disp:
            state = {"launched": "launched", "failed": "failed", "unknown": "dispatch_unknown"}[disp["state"]]
            code, message = disp["code"], disp["message"]
            since = minutes_since(disp["launched_at"] or claim["claimed_at"], now)
        if state in ("claimed", "launched") and claim["channel"] == "cloud" and (since or 0) > CLAIM_STALE_MIN:
            state, code = "dispatch_unknown", "start_timeout"
            message = "认领 %d 分钟还没有开工标记" % since
    else:
        state = "published"
    maybe = state
    gone = t["discard"] and (not ever or t["discard"]["by"] in ever) and not any("/discard.json" in x for x in t["bad"])
    if bad and gone:                       # 归属主会话看过之后明确丢弃的异常任务
        state = maybe = "cancelled"
        notes.append("异常任务，已由归属主会话丢弃：" + t["discard"]["reason"])
    elif bad:
        state = "anomaly"
    begin = (start or {}).get("started_at") or (claim or {}).get("claimed_at")
    end = (res or {}).get("finished_at") or (a.get("integrated") or ver or t["cancel"] or t["discard"] or {}).get("at")
    elapsed = None
    if begin:
        stop = parse_ts(end) if end else now
        elapsed = round(max(0.0, (stop - parse_ts(begin)).total_seconds() / 60.0), 1)
        elapsed = max(elapsed, (res or {}).get("minutes") or 0)      # 断网时在本机做完的，开工和交付是恢复后一起补写的
    where = "local" if task.get("must_local") else att.get("where", "")
    attention, why, suspect = None, "", ""
    if state == "anomaly":
        attention, why = "human", "记录互相矛盾：" + "；".join(bad[:3])
    elif state == "failed":
        attention, why = "human", "%s%s" % (code, "：" + message if message else "")
    elif state == "dispatch_unknown":
        attention, why = "human", "不确定有没有启动：%s。先到平台上看有没有在跑，再决定等、--retry 还是取消" % (message or code)
    elif state == "started":
        suspect, why = health(a, start, task, elapsed or 0, where == "local" or bool(claim and claim["channel"] == "local"), now)
        attention = "hq" if suspect in TAKE_BACK else "human" if suspect else None
    elif state == "published":
        suspect, attention, why = unclaimed(att, task, where == "local", seen, now)
    elif state in ("delivered", "accepted", "rework"):
        attention, why = "hq", {"delivered": "等归属主会话审核", "accepted": "已验收，等合入", "rework": "等主会话发布下一次尝试"}[state]
    times = [x for x in (task.get("created_at"), begin, end, (a.get("integrated") or {}).get("at"), (t["cancel"] or t["discard"] or {}).get("at")) if x]
    pr = (a.get("progress") or {}) if state == "started" else {}
    out = {
        "id": t["id"], "pack_id": p["id"], "title": task.get("title", ""), "tasks": task.get("tasks", []), "tier": task.get("tier", ""),
        "platform": att.get("platform", ""), "model": att.get("model", ""), "effort": att.get("effort", ""), "owner": owner,
        "state": state, "would_be": maybe if state != maybe else None, "attempt": a["n"], "claim": k, "code": code,
        "elapsed_min": elapsed, "est_min": (a.get("attempt") or {}).get("est_min") or task.get("est_min"), "code_branch": (res or start or {}).get("code_branch") or branch_of(t["id"], a),
        "step": pr.get("step") or None, "steps": pr.get("steps") or None, "review_round": pr.get("review_round"), "beat_at": pr.get("at"), "suspect": suspect,
        "attention": attention, "why": why, "anomalies": bad, "notes": notes, "archived": p["archived"],
        "where": where, "must_local": task.get("must_local", ""),
        "holds_scope": state not in TERMINAL,
        "in_flight": maybe in IN_FLIGHT, "updated_at": max(times) if times else "", "via": a.get("via"),
        "created_at": task.get("created_at", ""), "channel": (claim or {}).get("channel"),
    }
    return dict(out, next=next_step(out))


# ---------- context ----------
class Ctx:
    def __init__(self, a):
        self.a = a
        r = subprocess.run(["git", "-C", a.repo, "rev-parse", "--show-toplevel"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.top = r.stdout.decode("utf-8", "replace").strip() or os.path.abspath(a.repo)
        self.playbook = read_playbook(self.top)
        name, self.branch_source = resolve_branch(getattr(a, "branch", None), self.playbook)
        self.co = cx.Coord(a.repo, a.remote, name)
        self.lock_file = getattr(a, "file", None) or os.path.join(self.top, self.playbook.get("lock_file") or ".hq/federated-locks.json")
        fl._FOLD = os.environ.get("HQ_FED_CASE", "").strip().lower() != "sensitive"   # 只差大小写也算重叠：宁可多报

    def hq_path(self, *parts):
        return os.path.join(self.top, ".hq", *parts)

    @property
    def owner(self):
        """This main session's id: --owner, HQ_OWNER_ID, or .hq/hq-id (made on first use; random, no host name in it)."""
        v = getattr(self.a, "as_owner", None) or os.environ.get("HQ_OWNER_ID")
        path = self.hq_path("hq-id")
        if not v:
            try:
                with open(path, encoding="utf-8") as fh:
                    v = fh.read().strip()
            except OSError:
                v = "hq-%08x" % random.SystemRandom().getrandbits(32)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(v + "\n")
        if not ID_RE.match(v):
            raise CoordError("bad_owner", "主会话标识不合法: %r" % v, 2)
        return v

    def snap(self, tip="fetch", from_branch=None):
        if tip == "fetch":
            tip = self.co.refresh()
        return Snap(self.co, tip, self.co.heads, from_branch)

    def need(self, **kw):
        s = self.snap(**kw)
        if not s.commit:
            raise CoordError("no_branch", "还没有发布过任务（远端没有协同分支 %s，分支名来自 %s）" % (self.co.branch, self.branch_source), 1)
        return s


def read_playbook(top):
    try:
        pb = _load("hq_preflight", "preflight.py").read_playbook(top)
        fed = pb["auth"].get("federated") or {}
        explicit = set((pb.get("set_nested") or {}).get("federated") or ())
    except Exception:                                      # a broken PLAYBOOK must not decide the branch silently
        raise CoordError("playbook", "读不了 %s/.hq/PLAYBOOK.md 的授权区" % top, 2)
    out = {k: v for k, v in fed.items() if v not in (None, "") and not (isinstance(v, str) and v.startswith("<"))}
    if "dispatch_branch" not in explicit:
        out.pop("dispatch_branch", None)
    return out


def resolve_branch(arg, playbook):
    if arg:
        return arg, "--branch"
    if playbook.get("dispatch_branch"):
        return str(playbook["dispatch_branch"]), "PLAYBOOK federated.dispatch_branch"
    return cx.DEFAULT_BRANCH, "默认"


def repo_identity(url):
    """`github.com/owner/repo` for a remote URL, without credentials; a local path stays a path."""
    u = (url or "").strip()
    if re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", u):
        return ("github.com/" + u).lower()
    m = re.match(r"(?i)^[a-z][a-z0-9+.-]*://(?:[^/@]*@)?([^/]+)/(.+)$", u) or re.match(r"^(?:[^/@:]+@)?([^/:]+):(?!/)(.+)$", u)
    if m and not u.lower().startswith("file:"):
        host, path = m.group(1).lower(), re.sub(r"\.git$", "", m.group(2).strip("/"))
        if re.match(r"^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$", host) and len(path.split("/")) >= 2:
            host, path = "github.com", "/".join(path.split("/")[-2:])       # 云端容器里的本地 git 代理
        elif host == "ssh.github.com:443" or host == "ssh.github.com":
            host = "github.com"
        return (host + "/" + path).lower()
    return os.path.realpath(re.sub(r"(?i)^file://", "", u)) if u else ""


def my_repo(ctx):
    given = getattr(ctx.a, "repo_id", None) or ctx.playbook.get("repo")
    rc, out, _ = ctx.co.git("remote", "get-url", ctx.co.remote)
    ident = repo_identity(given or (out.decode().strip() if rc == 0 else ""))
    if not ident:
        raise CoordError("no_remote", "仓库没有远程 %s：协同分支要靠远程传递" % ctx.co.remote, 2)
    return ident


def visibility(ident):
    """public | private | unknown. Asks gh, then the anonymous API; never sends anything but the repository name."""
    env = os.environ.get("HQ_REPO_VISIBILITY")
    if env:
        return env
    if not ident.startswith("github.com/"):
        return "unknown"
    slug = ident.split("/", 1)[1]
    try:
        p = subprocess.run(["gh", "api", "repos/" + slug, "--jq", ".visibility"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL, timeout=15)
        v = p.stdout.decode().strip().lower()
        if p.returncode == 0 and v in ("public", "private", "internal"):
            return "public" if v == "public" else "private"
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        import urllib.request
        req = urllib.request.Request("https://api.github.com/repos/" + slug, headers={"User-Agent": "hq-orchestrator"})
        with urllib.request.urlopen(req, timeout=8) as r:
            return "public" if r.status == 200 else "unknown"
    except Exception:
        return "unknown"


# ---------- scopes and the local lock table ----------
def scope_state(ctx, snap, base=None, skip=()):
    """A lock-table shaped view of every scope held on the branch, plus this checkout's own manual locks."""
    st = base or fl.empty_state(ctx.playbook.get("hq_exclusive_files"), ctx.playbook.get("convergent_files"), ctx.playbook.get("handoff_file"))
    known = {t["id"] for _p, t in snap.tasks()}
    st["locks"] = {k: v for k, v in st["locks"].items() if k not in known and not k.startswith("hold.")}
    st["pending"] = {k: v for k, v in fl.split_pending(st)[0].items() if k not in known}
    mine = ctx.owner
    for p, t in snap.tasks():
        v = derive_task(p, t)
        if v["holds_scope"] and t["id"] not in skip:
            st["locks"][t["id"]] = lock_record(p, t, v)
    for (own, hid), h in snap.holds.items():
        if own == mine and (hid in st["locks"] or hid in st["pending"] or (h["source"] == "lock_table" and base is not None)):
            continue
        st["locks"]["hold.%s.%s" % (own, hid)] = {"id": hid, "writes": h["writes"], "convergent": h["convergent"], "tasks": [], "owner": own}
    return st


def lock_record(p, t, v):
    task = t["task"] or {"tasks": [], "title": "", "tier": "", "created_at": now_utc()}
    pack, (writes, conv) = p["pack"] or {}, t["scope"]
    a = t["attempts"].get(v["attempt"], {"claims": {}})
    c = a["claims"].get(v["claim"])
    rec = {"id": t["id"], "writes": writes, "convergent": conv, "tasks": task["tasks"],
           "branch": pack.get("target") or "main", "note": "协同分支登记", "title": task["title"], "tier": task["tier"],
           "model": v["model"], "effort": v["effort"], "pack_id": p["id"], "source": "dispatch", "owner": v["owner"]}
    for key in ("hq_exclusive_files", "convergent_files"):
        if pack.get(key):
            rec[key.replace("files", "extra")] = pack[key]
    if c or v["state"] not in ("published",):
        rec["locked_at"] = (c or a.get("start") or {}).get("claimed_at") or (a.get("start") or {}).get("started_at") or task["created_at"]
        rec["executor"] = v["platform"]
    else:
        rec["reserved_at"] = task["created_at"]            # no expires_at: the branch decides when it ends, not a clock
    return rec


def read_table(ctx, create=False):
    if not os.path.isfile(ctx.lock_file):
        if not create:
            return None
        return fl.empty_state(ctx.playbook.get("hq_exclusive_files"), ctx.playbook.get("convergent_files"), ctx.playbook.get("handoff_file"))
    return fl.load_state(ctx.lock_file)


def attempt_facts(t):
    """What each started attempt of one task cost and who did it: the run record takes these instead of hand-copied numbers."""
    out = []
    for n in sorted(t["attempts"]):
        x = t["attempts"][n]
        att, start, res, ver = x.get("attempt") or {}, x.get("start"), x.get("result") or x.get("card"), x.get("verdict")
        if not att or not (start or res):
            continue                                         # 没开工的不算一次尝试
        end = (res or {}).get("finished_at") or (ver or t["cancel"] or t["discard"] or {}).get("at")
        mins = (res or {}).get("minutes")
        if mins is None and start and end:
            mins = round(max(0.0, (parse_ts(end) - parse_ts(start["started_at"])).total_seconds() / 60.0), 1)
        out.append({"attempt": n, "model": "%s:%s" % (att["platform"], att["model"]), "effort": att["effort"],
                    "est_min": att.get("est_min") or (t["task"] or {}).get("est_min"), "minutes": mins, "status": (res or {}).get("status"),
                    "decision": (ver or {}).get("decision") or ("cancel" if t["cancel"] else None),
                    "self_review_rounds": fl.self_review_rounds((res or {}).get("review")) or (x.get("progress") or {}).get("review_round")})
    return out


def save_facts(ctx, snap):
    """.hq/dispatch-facts/<ID>.json for this main session's tasks; record.py finish reads them."""
    for p, t in snap.tasks():
        facts = attempt_facts(t) if owner_of(p)[0] == ctx.owner else []
        path, text = ctx.hq_path("dispatch-facts", t["id"] + ".json"), json.dumps(facts, ensure_ascii=False, indent=2) + "\n"
        if not facts:
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                if fh.read() == text:
                    continue
        except OSError:
            pass
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(path + ".tmp", path)


def rebuild_locks(ctx, snap):
    """Make the local table say what the branch says. Entries the branch does not know (manual packs) are left alone."""
    save_facts(ctx, snap)
    os.makedirs(os.path.dirname(os.path.abspath(ctx.lock_file)), exist_ok=True)
    out = {"created": not os.path.isfile(ctx.lock_file), "locked": [], "reserved": [], "released": []}
    with fl.table_lock(ctx.lock_file):
        st = read_table(ctx, create=True)
        before = json.dumps(st, sort_keys=True)
        locks, pend = dict(st["locks"]), dict(st["pending"])
        want = scope_state(ctx, snap, json.loads(json.dumps(st)))
        known = {t["id"] for _p, t in snap.tasks()}
        views = {v["id"]: v for v in snap.views()}
        new_locks = {k: v for k, v in locks.items() if k not in known and not k.startswith("hold.")}
        new_pend = {k: v for k, v in pend.items() if k not in known}
        if out["created"]:              # 锁表丢了：手工登记过的锁在 holds/ 里有一份，一并恢复
            for (own, hid), h in snap.holds.items():
                if own == ctx.owner and h["source"] == "lock_table":
                    new_locks[hid] = {"id": hid, "writes": h["writes"], "convergent": h["convergent"], "tasks": [], "branch": "main",
                                      "note": "从协同分支恢复", "title": h["title"], "locked_at": h["created_at"]}
                    out["locked"].append(hid)
        for k, rec in want["locks"].items():
            if k.startswith("hold.%s." % ctx.owner) and k.split(".", 2)[2] in new_locks:
                continue
            if k in new_locks:
                continue
            if k in known and "locked_at" not in rec:
                new_pend[k] = rec
                if k not in pend:
                    out["reserved"].append(k)
            else:
                new_locks[k] = dict(rec, locked_at=rec.get("locked_at") or now_utc())
                if k not in locks:
                    out["locked"].append(k)
                else:
                    new_locks[k]["locked_at"] = locks[k].get("locked_at") or new_locks[k]["locked_at"]
        for k, rec in list(locks.items()) + list(pend.items()):
            if k not in new_locks and k not in new_pend:
                out["released"].append(k)
                st["history"].append({"id": k, "state": "active" if k in locks else "pending", "branch": rec.get("branch"),
                                      "tasks": rec.get("tasks") or [], "locked_at": rec.get("locked_at"), "released_at": now_utc(),
                                      "reason": {"integrated": "done", "cancelled": "cancel", "abandoned": "aborted"}.get(
                                          views.get(k, {}).get("state"), "released")})
        st["locks"], st["pending"] = new_locks, new_pend
        if out["created"] or json.dumps(st, sort_keys=True) != before:
            fl.save_state(ctx.lock_file, st)
    return out


def hold_changes(ctx, snap):
    """Mirror this checkout's manual locks and reservations into holds/, so other main sessions see them."""
    st, me, out = read_table(ctx), ctx.owner, {}
    known = {t["id"] for _p, t in snap.tasks()}
    cur = {}
    if st:
        for k, r in list(st["locks"].items()) + list(fl.split_pending(st)[0].items()):
            if k not in known and not k.startswith("hold.") and (r.get("writes") or r.get("convergent")):
                cur[k] = r
    for k, r in cur.items():
        old = snap.holds.get((me, k))
        if not old or (old["source"] == "lock_table" and (old["writes"], old["convergent"]) != (r.get("writes") or [], r.get("convergent") or [])):
            out["holds/%s/%s.json" % (me, k)] = dump(record(
                "hold", id=k, owner=me, title=(r.get("title") or "")[:300], writes=r.get("writes") or [], convergent=r.get("convergent") or [],
                created_at=now_utc(), source="lock_table"))
    for (own, hid), h in snap.holds.items():
        if st and own == me and h["source"] == "lock_table" and hid not in cur:       # 锁表丢了不等于锁释放了
            out["holds/%s/%s.json" % (own, hid)] = None
    return out


# ---------- where to wake the main session ----------
def notify_on(playbook):
    return str(playbook.get("dispatch_notify", True)).strip().lower() not in ("false", "no", "off", "0")


def wake_address(env=os.environ):
    """(platform, place, ref) of the session this command runs in; None when nothing says; "off" when the user said no."""
    given = (env.get("HQ_WAKE") or "").strip()
    if given.lower() == "off":
        return "off"
    if given:
        plat, _, rest = given.partition(":")
        place, _, ref = rest.partition(":")
        if not re.fullmatch(WAKE.get((plat, place), r"(?!)"), ref):
            raise CoordError("bad_wake", "HQ_WAKE 写成 off，或 <平台>:<cloud|local>:<会话ID>（可用 %s）: %r" % (
                "、".join(":".join(w) for w in WAKE), given[:120]), 2)
        return plat, place, ref
    ref = env.get("CODEX_THREAD_ID") or ""
    if re.fullmatch(UUID, ref) and ref[14] in "78":                            # 实测：本机线程是 v7 UUID，云端线程是 v8；别的版本不猜
        return "codex", "cloud" if ref[14] == "8" else "local", ref
    ref = re.sub(r"\Acse_", "session_", env.get("CLAUDE_CODE_REMOTE_SESSION_ID") or "")      # 同一个会话的两种写法，实测过的是 session_
    if re.fullmatch(WAKE["claude", "cloud"], ref):
        return "claude", "cloud", ref
    return None


def session_changes(ctx, snap):
    """{path: bytes} that makes the branch say where this main session can be woken; {} when it already does."""
    me = ctx.owner
    path, old, now = "sessions/%s.json" % me, snap.sessions.get(me), wake_address() if notify_on(ctx.playbook) else "off"
    if now is None:                                         # 换到普通终端里跑一条命令，不等于主会话搬家了
        return {}
    if now == "off":
        return {path: None} if path in snap.tree else {}
    plat, place, ref = now
    if old and (old["platform"], old["place"], old["ref"]) == now:
        return {}
    return {path: dump(record("session", owner=me, platform=plat, place=place, ref=ref, at=now_utc()))}


def note_session(ctx, snap):
    """Keep the address fresh while this main session still has open tasks. Never the reason a sync fails."""
    if not any(v["owner"] == ctx.owner and v["holds_scope"] for v in snap.views()) or not session_changes(ctx, snap):
        return
    try:
        ctx.co.transact(lambda tip: session_changes(ctx, Snap(ctx.co, tip, ctx.co.heads)) if tip else {}, "主会话位置\n\nHQ-Actor: hq:%s" % ctx.owner)
    except CoordError as e:
        if e.code == "history_rewritten":
            raise


def conflicts_text(conflicts):
    out = []
    for c in conflicts:
        if c["type"] == "write_overlap":
            r, l = c["right"], c["left"]
            who = l if r["source"] == "planned" else r
            out.append("%s 的写界 %s 和 %s 的 %s 重叠" % (
                (r if who is l else l)["id"], (r if who is l else l)["pattern"], who["id"], who["pattern"]))
        elif c["type"] == "convergent_conflict":
            out.append("公共收敛文件 %s 同时被 %s 占用" % (c["convergent"], "、".join(h["id"] for h in c["holders"])))
        elif c["type"] == "hq_exclusive_violation":
            out.append("%s 的写界 %s 碰到 HQ 独占文件 %s" % (c["id"], c["pattern"], c["hq_exclusive"]))
        elif c["type"] == "undeclared_convergent":
            out.append("%s 的写界 %s 包含公共收敛文件 %s，要写进 convergent" % (c["id"], c["pattern"], c["convergent"]))
        else:
            out.append("%s：%s" % (c.get("id"), c.get("detail") or c["type"]))
    return out


# ---------- publish ----------
README = """# hq 协同分支

由 hq-orchestrator 自动维护：任务记录、认领、开工标记和结果都在这里，代码在各任务自己的 `hq/<会话ID>` 分支。
这是独立历史，不要合并进其他分支，不要强推，不要手工改文件。说明见插件的 `references/dispatch.md`。
"""


def tool_file():
    with open(os.path.join(HERE, "coord_exec.py"), "rb") as fh:
        data = fh.read()
    return "tools/exec-%s.py" % hashlib.sha256(data).hexdigest()[:16], data


def split_model(platform, model, effort):
    """`gemini-helium-high` and `gemini-helium` + high are the same thing; store the second form."""
    m = re.fullmatch(r"(.+)-(low|medium|high|xhigh)", model)
    if m and platform == "antigravity":
        if effort and effort != m.group(2):
            raise CoordError("effort_conflict", "模型名 %s 已带思考深度，和 effort=%s 不一致" % (model, effort), 2)
        return m.group(1), m.group(2)
    return model, effort


def plan_batches(raw):
    """Plan batches with the platform decided: written out, picked by tier_effort, or the model's vendor."""
    out = []
    for b in raw:
        if not isinstance(b, dict):
            raise CoordError("bad_plan", "计划的批次必须是对象", 2)
        b = dict(b)
        plat = str(b.pop("platform", "") or "").strip().lower()
        spec = str(b.get("model") or "").strip()
        tier = str(b.get("tier") or "").strip().upper()
        if te.is_choice(spec) and tier in te.TIERS:
            try:
                p = te.pick(tier, spec, str(b.get("kind") or "code").lower(), b.get("stuck") is True)
            except ValueError as e:
                raise CoordError("bad_model", "批次 %s 的 model 非法: %s" % (b.get("id"), e), 2)
            b["model"], plat = p["model"], plat or p["platform"]
        elif not plat:
            low = spec.lower()
            plat = next((v for v, rx in te.VENDOR if re.search(rx, low)), "")
        plat = te.PLATFORM_ALIASES.get(plat, plat)
        if plat not in MODELS:
            raise CoordError("bad_platform", "批次 %s 看不出平台（model=%r）：写 platform，可用 %s" % (b.get("id"), spec, "、".join(MODELS)), 2)
        if not spec:
            raise CoordError("bad_model", "批次 %s 没有 model" % b.get("id"), 2)
        out.append((b, plat))
    return out


def pick_where(ctx, plan=None):
    """The mode this command asks for: --where, then the plan, then the PLAYBOOK, then auto. Difficulty plays no part."""
    for src, v in (("--where", ctx.a.where), ("计划的 where", (plan or {}).get("where")), ("PLAYBOOK 的 dispatch_where", ctx.playbook.get("dispatch_where"))):
        if v not in (None, ""):
            v = "auto" if v == "cloud" else v
            if v not in WHERE:
                raise CoordError("bad_where", "%s 只能是 %s: %r" % (src, "、".join(WHERE), v), 2)
            return v
    return "auto"


def check_where(sid, plat, where, must_local):
    """Refuse at publish what could never run: the cloud of a platform without one."""
    if where == "auto" and not must_local and plat not in CLOUD:
        raise CoordError("no_cloud_channel", "任务 %s：%s，没有派发：换平台，或改用 --where local 在本机跑" % (sid, NO_CLOUD.get(plat, plat + " 没有云端")), 2)


def where_text(v):
    """Where a task runs, for people: the actual place once it is claimed, else where it will go."""
    if v["must_local"]:
        return "本机（必须：%s）" % v["must_local"]
    return {"cloud": "云端", "local": "本机", "auto": "云端"}.get(v["channel"] or v["where"], "-")


def check_sid(sid):
    low = sid.lower()
    if not ID_RE.match(sid) or low in RESERVED or low.startswith(RESERVED_PREFIX) or low.endswith((".lock", ".")) or ".." in sid \
            or re.search(r"\.a\d+$", low):                    # hq/<id>.a<N> 是返工用的代码分支
        raise CoordError("bad_id", "会话 ID %r 不合法或是保留字" % sid, 2)


def render_prompt(ctx, st, b, info):
    """federated-locks.py's own template, with the hand-over sections pointing at the coordination branch."""
    hq_ex, _c = fl.effective_lists(st)
    forbid = list(hq_ex)
    for k, r in sorted(st["locks"].items()) + sorted(st["pending"].items()):
        if k != b["id"]:
            forbid += r["writes"] + r["convergent"]
    pctx = {"repo": info["repo"], "repo_name": fl._repo_name(info["repo"]), "base_sha": info["base_sha"], "push": "branch",
            "parallel": 2, "forbidden": lambda _sid: fl.union(forbid), "dispatch": dict(info, coord=ctx.co.branch)}
    text = fl._build_prompt(b, pctx)
    bad = fl.push_contradictions(text)
    if bad:
        raise CoordError("prompt", "提示词自相矛盾：分支 %s 既要推又不让推" % "、".join(bad), 2)
    return text


def attempt_files(ctx, st, b, info, brief, plat, model, effort, reason):
    """Files of one attempt: attempt.json, brief.md, prompt.md and the executor tool."""
    tool, tool_data = tool_file()
    d = "packs/%s/%s/a%d/" % (info["pack_id"], b["id"], info["attempt"])
    prompt = render_prompt(ctx, st, dict(b, _brief=brief), dict(info, tool=tool)) + "\n"
    att = record("attempt", pack_id=info["pack_id"], id=b["id"], attempt=info["attempt"], where=info["where"], platform=plat, model=model, effort=effort or "",
                 base_sha=info["base_sha"], start_from=info["start_from"], target=b["branch"],
                 prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(), brief_sha256=hashlib.sha256((brief + "\n").encode()).hexdigest(),
                 tool=tool, by=ctx.owner, reason=reason, created_at=now_utc())
    if info["code_branch"] != "hq/" + b["id"]:               # 第一次尝试不写：旧版本的派发器也认得
        att["code_branch"] = info["code_branch"]
    if info.get("est_min"):                                  # 同上：只在返工重新估了时间时写
        att["est_min"] = info["est_min"]
    if info.get("start_branch"):
        att["start_branch"] = info["start_branch"]
    err = check_record("attempt", att)
    if err:
        raise CoordError("bad_model", "任务 %s：%s" % (b["id"], err), 2)
    files = {d + "attempt.json": dump(att), d + "brief.md": (brief + "\n").encode(), d + "prompt.md": prompt.encode()}
    return files, tool, tool_data


def fetch_target(ctx, *branches):
    co = ctx.co
    co.fetch_refs(*["+refs/heads/%s:refs/remotes/%s/%s" % (b, co.remote, b) for b in dict.fromkeys(branches)])


def _int_opt(pb, key, default, allow_zero=False):
    v = pb.get(key)
    if v is None or v == "":
        return default
    try:
        if isinstance(v, bool):
            raise ValueError
        num = int(v)
    except (TypeError, ValueError):
        raise CoordError("playbook", "PLAYBOOK 的 %s 不是合法整数: %r" % (key, v), 2)
    if num < 0 or (num == 0 and not allow_zero):
        raise CoordError("playbook", "PLAYBOOK 的 %s 须为%s整数: %r" % (key, "非负" if allow_zero else "正", v), 2)
    return num


def is_reclaimed(co, snap, p, t, v):
    """True when a cancelled task was reclaimed by the main session (via holds/ or the cancel commit message)."""
    if v["state"] != "cancelled" or not t["cancel"]:
        return False
    hid = ("%s-hq" % t["id"])[-64:].lstrip("-._")
    if (v["owner"], hid) in snap.holds:
        return True
    rc, out, _ = co.git("log", "-1", "--diff-filter=A", "--format=%s", snap.commit, "--", "packs/%s/%s/cancel.json" % (p["id"], t["id"]))
    return rc == 0 and out.decode("utf-8", "replace").strip().startswith("收回 ")


def relay_brakes(ctx, snap, n):
    """Limits of automatic hand-over: per round, in total since the last batch a person asked for (0 = no cap),
    and consecutive true failures (normal cold-review reworks under MAX_REWORKS do not trip the brake)."""
    me, pb = ctx.owner, ctx.playbook
    per = _int_opt(pb, "relay_max_round", 5, allow_zero=False)
    total = _int_opt(pb, "relay_max_total", 20, allow_zero=True)
    fails = _int_opt(pb, "relay_max_failures", 3, allow_zero=False)
    if snap.paused():
        raise CoordError("paused", "已暂停（%s，%s）：自动接力不再发布" % (snap.pause["by"], snap.pause["reason"] or "没写原因"), 1)
    if n > per:
        raise CoordError("relay_limit", "自动接力一轮最多发布 %d 个，这次是 %d 个" % (per, n), 1)
    mine = sorted((p for p in snap.packs.values() if p["pack"] and owner_of(p)[0] == me), key=lambda p: p["pack"]["created_at"])
    since = 0
    for p in reversed(mine):
        if not p["pack"]["auto"]:
            break
        since += len(p["pack"]["tasks"])
    if total > 0 and since + n > total:
        raise CoordError("relay_limit", "自动接力累计已发布 %d 个，上限 %d：请用户确认后手动发布一批再继续" % (since, total), 1)
    outcomes = []
    for p, t in snap.tasks():
        v = derive_task(p, t)
        if v["owner"] != me:
            continue
        reworks = sum(1 for x in t["attempts"].values() if (x.get("verdict") or {}).get("decision") == "rework")
        bad = (v["state"] in ("failed", "abandoned", "dispatch_unknown", "anomaly")
               or (v["state"] == "cancelled" and is_reclaimed(ctx.co, snap, p, t, v))
               or (v["state"] == "rework" and reworks > MAX_REWORKS))
        good = v["state"] in ("delivered", "accepted", "integrated")
        if bad or good:
            outcomes.append((v["updated_at"], v["id"], bad, v))
    outcomes.sort(key=lambda x: (x[0], x[1]))
    tail = outcomes[-fails:]
    if len(tail) == fails and all(x[2] for x in tail):
        raise CoordError("relay_failures", "最近连续 %d 个任务失败（%s）：自动接力停下，先看原因" % (fails, "、".join(x[3]["id"] for x in tail)), 1)


def cmd_publish(ctx):
    a, co = ctx.a, ctx.co
    try:
        with open(a.plan, encoding="utf-8") as fh:
            plan = json.load(fh)
    except (OSError, ValueError) as e:
        raise CoordError("bad_plan", "读不了计划 %s: %s" % (a.plan, e), 2)
    if not isinstance(plan, dict) or not isinstance(plan.get("batches"), list) or not plan["batches"]:
        raise CoordError("bad_plan", "计划要是带 batches 数组的对象", 2)
    if (a.push or plan.get("push") or "branch") != "branch":
        raise CoordError("push_direct", "--publish 不能和 --push direct 一起用：云端执行端只推 hq/<会话ID>，由主会话审核后合入", 2)
    unknown = fl.unknown_fields(plan)
    if unknown:
        raise CoordError("bad_plan", "；".join(unknown), 2)
    where = pick_where(ctx, plan)
    me, repo = ctx.owner, my_repo(ctx)
    if plan.get("repo") and repo_identity(str(plan["repo"])) != repo:
        raise CoordError("repo_mismatch", "计划里的仓库 %s 不是当前仓库 %s" % (repo_identity(str(plan["repo"])), repo), 2)
    pack_id = a.pack_id or str(plan.get("pack_id") or "") or "p%s-%04x" % (time.strftime("%y%m%d", time.gmtime()), random.SystemRandom().getrandbits(16))
    check_sid(pack_id)
    base_dir = os.path.dirname(os.path.abspath(a.plan))
    try:
        ex = fl.norm_list(plan.get("hq_exclusive_files") or [], strict=True)
        cv = fl.norm_list(plan.get("convergent_files") or [], strict=True)
    except ValueError as e:
        raise CoordError("bad_plan", "计划的独占或收敛清单不合法: %s" % e, 2)
    items, warnings, secrets = [], [], []
    for raw, plat in plan_batches(plan["batches"]):
        b = fl.normalize_batch(raw)
        short, sid = b["id"], "%s-%s" % (pack_id, b["id"].lower())
        check_sid(sid)
        b["id"] = sid
        b["model"], b["effort"] = split_model(plat, b["model"], b.get("effort") or "")
        err = model_error(plat, b["model"], b["effort"])
        if err:
            raise CoordError("bad_model", "任务 %s：%s" % (short, err), 2)
        check_where(short, plat, where, b.get("must_local"))
        brief = fl._read_brief(raw.get("brief"), base_dir)
        if not brief:
            raise CoordError("no_brief", "批次 %s 缺少任务说明（brief）" % short, 2)
        text = "\n".join((brief, b.get("title", ""), b["note"], b.get("must_local", "")))
        secrets += ["%s：%s" % (short, x) for x in cx.find_secrets(text)]
        if cx.SECRET_HINTS.search(text):
            warnings.append("%s 的任务说明里有像“密码=…”的写法，确认不是真的密钥" % short)
        warnings += ["%s：任务说明里有%s（%s），提示词要能发给任何模型" % (
            short, {"model_or_vendor_name": "模型或厂商名", "host_specific_tool": "宿主专有写法", "effort_setting": "思考深度设置"}[w["kind"]],
            ", ".join(w["matches"])) for w in fl.lint_pack_text(brief)]
        warnings += ["%s：%s" % (short, w) for w in fl.cold_start_hints(brief)]
        if b.get("risk") is None:
            warnings.append("%s：计划里没写 risk（风险分 0–2），高风险任务验收时不会要求独立审核" % short)
        if b.get("tier"):
            warnings += ["%s：%s" % (short, w) for w in fl.tier_warnings(b)]
        items.append((b, plat, brief))
    if secrets:
        raise CoordError("secret", "任务说明里有像密钥的文字，没有发布（%s）：删掉，改成说明去哪里取" % "；".join(secrets), 2)
    targets = {b["branch"] for b, _p, _t in items}
    if len(targets) != 1:
        raise CoordError("bad_plan", "一批任务要有同一个目标分支，现在是 %s" % "、".join(sorted(targets)), 2)
    target = targets.pop()
    if target == co.branch:
        raise CoordError("bad_plan", "目标分支不能是协同分支", 2)
    fetch_target(ctx, target)
    track = "refs/remotes/%s/%s" % (co.remote, target)
    base = co.rev(str(plan["base_sha"])) if plan.get("base_sha") else co.rev(track)
    if not base or not co.is_ancestor(base, track):
        raise CoordError("base_not_pushed", "基线 %s 不在远端 %s 上，云端执行端拿不到：先推送，或换成已推送的提交" % (plan.get("base_sha"), target), 2)
    seen = {}

    def build(tip):
        snap = Snap(co, tip, co.heads)
        seen["before"] = snap.views() if tip else []
        seen["paused"] = snap.paused()
        if snap.packs.get(pack_id):
            raise CoordError("duplicate_pack", "批次 ID %s 已经用过" % pack_id, 1)
        used = {t["id"].lower() for _p, t in snap.tasks()} | {h.lower()[3:] for h in co.heads if h.lower().startswith("hq/")}
        clash = [b["id"] for b, _p, _t in items if b["id"].lower() in used]
        if clash:
            raise CoordError("duplicate_id", "会话 ID 或同名代码分支已存在: %s" % "、".join(clash), 1)
        if a.auto:
            relay_brakes(ctx, snap, len(items))
        busy = {x: v["id"] for v in seen["before"] if v["holds_scope"] for x in v["tasks"]}
        again = ["%s（在 %s）" % (x, busy[x]) for b, _p, _t in items for x in b["tasks"] if x in busy]
        if again:
            raise CoordError("already_published", "这些任务已发布且没结束，不重复发布: %s" % "、".join(again), 1)
        st = scope_state(ctx, snap, read_table(ctx))
        normed, conflicts = fl.validate_batches(st, [b for b, _p, _t in items], ex, cv, strict=False)
        if conflicts:
            raise CoordError("conflict", "写界冲突，没有发布：" + "；".join(conflicts_text(conflicts)), 1, conflicts=conflicts)
        for b in normed:
            st["locks"][b["id"]] = dict(b, hq_exclusive_extra=ex, convergent_extra=cv)
        files = {}
        if not tip:
            files = {"meta.json": dump(record("meta", branch=co.branch, created_at=now_utc())), "README.md": README.encode()}
        files.update(hold_changes(ctx, snap))
        files.update(session_changes(ctx, snap))
        seen["wake"] = snap.sessions.get(me)
        for b, plat, brief in items:
            info = {"repo": repo, "where": where, "pack_id": pack_id, "base_sha": base, "start_from": base, "attempt": 1, "code_branch": "hq/" + b["id"]}
            fs, tool, data = attempt_files(ctx, st, b, info, brief, plat, b["model"], b["effort"], "")
            files.update(fs)
            if tool not in snap.tree:
                files[tool] = data
            files["packs/%s/%s/task.json" % (pack_id, b["id"])] = dump(record(
                "task", pack_id=pack_id, id=b["id"], title=b.get("title", "")[:300], tasks=b["tasks"], tier=b.get("tier", ""),
                work_kind=b.get("kind", "code"), est_min=b.get("est_min"), writes=b["writes"], convergent=b["convergent"],
                code_branch="hq/" + b["id"], must_local=b.get("must_local", ""), created_at=now_utc(),
                # 只记高风险：旧版 hq 不认识这个字段，这样只有高风险任务会要求它先升级
                **({"risk": 2} if b.get("risk") == 2 else {})))
        files["packs/%s/pack.json" % pack_id] = dump(record(
            "pack", pack_id=pack_id, owner=me, repo=repo, base_sha=base, target=target, created_at=now_utc(), auto=bool(a.auto),
            tasks=[b["id"] for b, _p, _t in items], hq_exclusive_files=ex, convergent_files=cv))
        for path, data in files.items():
            if data and path.endswith(".json"):
                err = check_record(classify(path)[0], json.loads(data))
                if err:
                    raise CoordError("bad_record", "%s：%s" % (path, err), 2)
        seen["files"] = files
        return {} if a.dry_run else files

    sha = co.transact(build, "发布 %s：%d 个任务\n\nHQ-Actor: hq:%s" % (pack_id, len(items), me))
    out = {"ok": True, "dry_run": bool(a.dry_run), "pack_id": pack_id, "where": where, "owner": me, "repo": repo, "commit": sha if not a.dry_run else None,
           "tasks": [{"id": b["id"], "title": b.get("title", ""), "tier": b.get("tier", ""), "platform": p, "model": b["model"],
                      "effort": b["effort"], "code_branch": "hq/" + b["id"], "where": "local" if b.get("must_local") else where,
                      "must_local": b.get("must_local", ""), "writes": b["writes"]} for b, p, _t in items],
           "in_flight_before": counts(seen["before"]), "warnings": warnings, "paused": bool(seen["paused"])}
    raw = seen["files"].get("sessions/%s.json" % me, b"")
    wake = json.loads(raw) if raw else None if raw is None else seen["wake"]
    out["notify"] = "%s %s" % (wake["platform"], wake["place"]) if wake else None
    if not wake:
        warnings.append("派发器叫不醒这个主会话：用 coord.py wait 在后台等结果，或定时、手动 /hq --sync（references/dispatch.md 第 5 节）")
    # 电脑断电断网时派发器叫不了人，所以无论叫不叫得醒，都给一份能直接放进定时任务的话；不写进仓库
    out["patrol"] = ("定时检查派出去的任务（批次 %s，仓库 %s）：按 hq 技能执行不带卡片的 /hq --sync，协同分支 %s，运行 coord.py 时都带上 --owner %s。"
                     "没有新结果就结束这一轮，不用汇报；有结果照常审核，该问用户的照问；疑似中断、卡住或没有派发器来取的，告诉用户下一步怎么做，不自动重派。"
                     "这批都结束后取消这个定时任务。" % (pack_id, repo, co.branch, me))
    here = [b["id"] for b, _p, _t in items if b.get("must_local") or where == "local"]
    if here:
        warnings.append("%s 会在派发器所在的电脑上跑：那台电脑要有本机执行的权限（dispatch.py --allow-local）" % "、".join(here))
    vis = visibility(repo)
    out["visibility"] = vis
    if vis == "public":
        warnings.insert(0, "⚠ 仓库 %s 是公开的：任务说明、写界和结果任何人都能看到" % repo)
    elif vis == "unknown":
        warnings.append("没查到仓库是不是公开的；如果公开，任务说明和结果任何人都能看到")
    if seen["paused"]:
        warnings.append("协同分支处于暂停状态，派发器不会启动这批，先 coord.py resume")
    out_dir = ctx.hq_path("packs", pack_id)
    os.makedirs(out_dir, exist_ok=True)
    for path, data in seen["files"].items():
        if data and path.startswith("packs/") and path.endswith("prompt.md"):
            with open(os.path.join(out_dir, "%s.prompt.md" % path.split("/")[2]), "wb") as fh:
                fh.write(data)
    if not a.dry_run:
        out["locks"] = rebuild_locks(ctx, Snap(co, sha))
    return out


def counts(views):
    out = {}
    for v in views:
        if v["state"] not in TERMINAL:
            out[v["state"]] = out.get(v["state"], 0) + 1
    return out


# ---------- status ----------
def sort_key(v):
    rank = 0 if v["attention"] == "human" else 1 if v["attention"] == "hq" else 2 if v["in_flight"] else 3 if v["state"] == "published" else 4
    return rank, v["updated_at"] if rank < 4 else "~", v["id"]


def select(views, a, now):
    keep = []
    for v in views:
        if (a.pack and v["pack_id"] != a.pack) or (a.platform and v["platform"] not in a.platform.split(",")) \
                or (a.state and v["state"] not in a.state.split(",")):
            continue
        if not a.all and not a.state and v["state"] in TERMINAL and (minutes_since(v["updated_at"], now) or 1e9) > RECENT_H * 60:
            continue
        keep.append(v)
    done = sorted((v for v in keep if v["state"] in TERMINAL), key=lambda v: v["updated_at"], reverse=True)
    return sorted((v for v in keep if v["state"] not in TERMINAL), key=sort_key) + done


def basis_line(basis):
    return "依据：分支 %s，提交 %s，%s %s" % (basis["branch"], (basis["commit"] or "无")[:12], "缓存于" if basis["stale"] else "获取于",
                                      basis["fetched_at"] or "时间不明")


def cell(v):
    return str(v if v not in (None, "") else "-").replace("|", "\\|").replace("\n", " ")


def state_text(v):
    s = STATES[v["state"]]
    if v.get("steps"):
        s += "（第 %d/%d 步%s）" % (v["step"], v["steps"], "，自审第 %d 轮" % v["review_round"] if v.get("review_round") else "")
    return s + ("·" + SUSPECT[v["suspect"]] if v.get("suspect") else "")


def status_text(out):
    L = []
    if out["basis"]["stale"]:
        L += ["⚠⚠ 已过期：取不到远端最新状态，下面是上次的缓存，不能据此派发、验收或合入。原因：%s" % out.get("error", ""), ""]
    L.append(basis_line(out["basis"]))
    if not out["published"]:
        return "\n".join(L + ["还没有发布过任务（分支名来自%s）。" % out["branch_source"]])
    if out["paused"]:
        L.append("⏸ 已暂停：%s，%s" % (out["paused"]["at"], out["paused"]["reason"] or "没写原因"))
    c = out["counts"]
    L.append("未结束：" + ("，".join("%s %d" % (STATES[k], n) for k, n in c.items()) or "无"))
    for x in out["problems"][:10]:
        L.append("⚠ " + x)
    if out.get("brief"):
        for v in out["tasks"]:
            if v["attention"]:
                L.append("- %s %s：%s（%s）。%s" % (v["id"], v["title"], state_text(v), v["why"], v["next"]))
        return "\n".join(L)
    seen = out["dispatcher"]
    if any(v["state"] not in TERMINAL for v in out["tasks"]):
        L.append("派发器：" + ("还没有露过面" if not seen else "%s，最后露面 %d 分钟前" % ("在线" if seen["alive"] else "没在运行或连不上", seen["minutes"])))
    if out["tasks"]:
        L += ["", "| 会话 ID | 标题 | 平台 / 模型 / 深度 | 在哪跑 | 状态 | 尝试 | 已用时 | 代码分支 | 归属 | 需要处理 |", "|---|---|---|---|---|---|---|---|---|---|"]
        for v in out["tasks"]:
            L.append("| %s |" % " | ".join(map(cell, (
                v["id"], v["title"], " / ".join(x or "-" for x in (v["platform"], v["model"], v["effort"])), where_text(v), state_text(v),
                v["attempt"], "%g 分钟" % v["elapsed_min"] if v["elapsed_min"] is not None else "-", v["code_branch"], v["owner"],
                {"human": "是：", "hq": "主会话："}.get(v["attention"], "") + v["why"] if v["attention"] else "否" + ("（%s）" % v["why"] if v["why"] else "")))))
        todo = [v for v in out["tasks"] if v["attention"]]
        L += ["", "下一步："] + ["- %s：%s" % (v["id"], v["next"]) for v in todo] if todo else []
    if out["holds"]:
        L += ["", "主会话自己占用的写界："] + ["- %s（%s）：%s" % (h["id"], h["owner"], ", ".join(h["writes"] + h["convergent"])) for h in out["holds"]]
    return "\n".join(L)


def cmd_status(ctx):
    a, now = ctx.a, datetime.datetime.now(datetime.timezone.utc)
    err = None
    try:
        snap = ctx.snap()
    except CoordError as e:
        if e.code != "fetch_failed":
            raise
        err = str(e)
        snap = Snap(ctx.co, ctx.co.cached())
    views = snap.views(now)
    seen = snap.dispatcher_seen()["any"]
    gone = minutes_since(seen["at"], now) if seen else None
    out = {"ok": err is None, "basis": snap.basis, "branch_source": ctx.branch_source,
           "dispatcher": {"minutes": round(gone), "alive": seen["state"] == "online" and gone <= SILENT_MIN} if seen else None, "published": bool(snap.commit), "counts": counts(views),
           "paused": snap.paused(), "problems": snap.problems, "tasks": select(views, a, now), "holds": list(snap.holds.values()),
           "brief": bool(a.brief)}
    if err:
        out["error"] = err
    a.text = status_text(out)
    return out


# ---------- sync ----------
def keep_fallback(ctx, snap, heads=None, given=None):
    """Copy results that only exist on a code branch into this branch as card.json, so later steps need not look there."""
    co, me = ctx.co, ctx.owner

    def todo(s):
        out = {}
        for p, t in s.tasks():
            a = t["attempts"][max(t["attempts"])] if t["attempts"] else {}
            v = derive_task(p, t)
            if a.get("via") and a.get("result") and v["owner"] == me and v["state"] in ("delivered", "failed"):
                out[adir(p, t, v) + "card.json"] = dump(dict(a["result"], kind="card"))
        return out
    if not todo(snap):
        return snap
    sha = co.transact(lambda tip: todo(Snap(co, tip, dict(co.heads, **(heads or {})), given)), "登记代码分支上的结果\n\nHQ-Actor: hq:%s" % me)
    return Snap(co, sha, dict(co.heads, **(heads or {})), given)


def code_candidate(co, br):
    """(head of the remote code branch, the commit to review: the head without trailing record-only commits)."""
    head = co.ls_remote("refs/heads/" + br).get(br)
    if not head:
        return None, None
    co.fetch_refs("+refs/heads/%s:refs/remotes/%s/%s" % (br, co.remote, br))
    head = co.rev("refs/remotes/%s/%s" % (co.remote, br))
    return head, co.fallback_records(head)[1]


def run_gate(ctx, p, t, cand, allow_empty=False):
    """merge-gate.py check on a candidate, against the scope the branch holds for this task."""
    co, att = ctx.co, t["attempts"][max(t["attempts"])]["attempt"]
    fetch_target(ctx, att["target"])
    if co.git("rev-parse", "--is-shallow-repository")[1].strip() == b"true":
        co.git("fetch", "-q", "--no-tags", "--unshallow", co.remote, timeout=600)      # merge bases need history
    args = [sys.executable, os.path.join(HERE, "merge-gate.py"), "check", "--repo", ctx.top, "--lock-file", ctx.lock_file, "--id", t["id"],
            "--base", att["base_sha"], "--candidate", cand, "--target", "refs/remotes/%s/%s" % (co.remote, att["target"]),
            "--ignore-worktree"] + (["--allow-empty"] if allow_empty else [])
    r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL)
    try:
        gate = json.loads(r.stdout.decode("utf-8"))
    except ValueError:
        gate = {"ok": False, "errors": ["gate_failed"], "hints": [scrub(r.stderr.decode("utf-8", "replace"))[-500:]]}
    gate["ok"] = bool(gate.get("ok")) and r.returncode == 0
    if gate.get("start"):
        rc, out, _ = co.git("diff", "--no-renames", "--numstat", gate["start"], cand)
        gate["lines"] = sum(int(x) for ln in out.decode("utf-8", "replace").splitlines() for x in ln.split("\t")[:2] if x.isdigit())
    path = ctx.hq_path("gates", t["id"] + ".json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(gate, fh, ensure_ascii=False, indent=2)
    return gate


def needs_review(task, gate):
    why = []
    if task["tier"] in ("T3", "T4"):
        why.append("档位 " + task["tier"])
    if task.get("risk") == 2:
        why.append("风险 2")
    if (gate.get("lines") or 0) > 150:
        why.append("改动 %d 行" % gate["lines"])
    return why


def cursor_path(ctx):
    return ctx.hq_path("dispatch-cursor.json")


def read_cursor(ctx):
    try:
        with open(cursor_path(ctx), encoding="utf-8") as fh:
            v = json.load(fh)
        return v if isinstance(v, dict) and v.get("branch") == ctx.co.branch else {}
    except (OSError, ValueError):
        return {}


def write_cursor(ctx, snap, views):
    path = cursor_path(ctx)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump({"branch": ctx.co.branch, "commit": snap.commit, "states": {v["id"]: [v["attempt"], v["claim"], v["state"], v["suspect"]] for v in views}}, fh)
    os.replace(path + ".tmp", path)


def discover(ctx, snap):
    """Branches a platform chose by itself: any remote head whose tip carries a record of one of our open tasks."""
    co, want = ctx.co, {t["id"] for _p, t in snap.tasks()}
    heads = {b: s for b, s in co.ls_remote("refs/heads/*").items() if not b.startswith("hq/") and b != co.branch}
    missing = [b for b, s in heads.items() if not co.rev(s)]
    if missing:
        co.fetch_refs(*["+refs/heads/%s:refs/hq/discover/%s" % (b, b) for b in missing[:50]])
    found = {}
    for b, s in heads.items():
        for rec in co.fallback_records(s)[0] if co.rev(s) else []:
            if rec.get("id") in want:
                found[rec["id"]] = b
    co.heads.update({b: heads[b] for b in found.values()})
    return found


def cmd_sync(ctx):
    a, co, me = ctx.a, ctx.co, ctx.owner
    given = {}
    for x in a.from_branch or []:
        sid, _, br = x.partition("=")
        if not ID_RE.match(sid) or not BRANCH_RE.match(br):
            raise CoordError("bad_arg", "--from-branch 要写成 <会话ID>=<分支>: %r" % x, 2)
        given[sid] = br
    snap = ctx.need()
    note_session(ctx, snap)
    if a.discover:
        given = dict(discover(ctx, snap), **given)
    extra = co.ls_remote(*["refs/heads/" + b for b in given.values()]) if given else {}
    if given:
        snap = Snap(co, snap.commit, dict(co.heads, **extra), given)
    snap = keep_fallback(ctx, snap, extra, given)
    snap, busy = take_leases(ctx, snap, a.take, extra, given)
    locks = rebuild_locks(ctx, snap)
    views = snap.views()
    out = {"ok": True, "basis": snap.basis, "owner": me, "busy": [], "locks": locks, "paused": snap.paused(), "problems": snap.problems,
           "review": [], "merge": [], "attention": [], "others": [], "running": [], "waiting": []}
    for v in sorted(views, key=sort_key):
        brief = {k: v[k] for k in ("id", "pack_id", "title", "state", "attempt", "platform", "model", "effort", "where", "channel", "why", "suspect", "next", "step", "steps", "review_round", "code_branch", "elapsed_min", "owner")}
        if v["state"] in TERMINAL:
            continue
        if v["attention"] and v["owner"] != me:
            out["others"].append(brief)
        elif v["id"] in busy:
            out["busy"].append(dict(brief, minutes=round(busy[v["id"]])))
        elif v["state"] == "delivered":
            p, t = snap.find(v["id"])
            at = t["attempts"][v["attempt"]]
            res = at.get("result") or at["card"]
            head, cand = code_candidate(co, res["code_branch"])
            item = dict(brief, result=res, note_path=None, candidate=cand, via="card" if "card" in at else "branch")
            if cand != res["candidate"]:
                item["gate"] = {"ok": False, "errors": ["candidate_changed"],
                                "hints": ["执行端声明的候选是 %s，分支 %s 现在是 %s" % (res["candidate"][:12], res["code_branch"], (cand or "不存在")[:12])]}
            else:
                item["gate"] = run_gate(ctx, p, t, cand)
            item["independent_review"] = needs_review(t["task"], item["gate"])
            out["review"].append(item)
        elif v["state"] == "accepted":
            out["merge"].append(dict(brief, candidate=snap.find(v["id"])[1]["attempts"][v["attempt"]]["verdict"]["candidate"]))
        elif v["attention"]:
            out["attention"].append(brief)
        else:
            out["running" if v["in_flight"] else "waiting"].append(brief)
    done = archive_packs(ctx, None)
    if done:
        out["archived"] = done
    write_cursor(ctx, snap, views)
    a.text = sync_text(out)
    return out


def sync_text(o):
    L = [basis_line(o["basis"]), "主会话 %s" % o["owner"]]
    if o["paused"]:
        L.append("⏸ 已暂停：%s" % (o["paused"]["reason"] or "没写原因"))
    L += ["⚠ " + x for x in o["problems"][:10]]
    lk = o["locks"]
    if lk["created"]:
        L.append("本地锁表不存在，已按协同分支重建")
    for key, name in (("locked", "转为活跃锁"), ("reserved", "登记预留"), ("released", "释放")):
        if lk[key]:
            L.append("%s：%s" % (name, "、".join(lk[key])))
    for x in o["review"]:
        g = x["gate"]
        L.append("待审核 %s（%s，%s）候选 %s：门禁%s%s%s" % (
            x["id"], x["title"], x["result"]["status"], (x["candidate"] or "")[:12], "通过" if g["ok"] else "不通过",
            "" if g["ok"] else "：" + "；".join(["%s %s" % (v["reason"], v["file"]) for v in g.get("violations", [])[:5]] + g.get("errors", []) + g.get("hints", [])[:2]),
            "；要另派独立审核（%s）" % "、".join(x["independent_review"]) if x["independent_review"] else ""))
    L += ["待合入 %s：候选 %s，先 coord.py premerge" % (x["id"], x["candidate"][:12]) for x in o["merge"]]
    L += ["另一个会话 %d 分钟前正在处理 %s：不用管；确认那个会话已经没了，加 --take 接过来" % (x["minutes"], x["id"]) for x in o["busy"]]
    L += ["要处理 %s（%s）：%s。%s" % (x["id"], STATES[x["state"]], x["why"], x["next"]) for x in o["attention"]]
    L += ["别的主会话的 %s（归属 %s，%s）：只能由归属者处理，换人先 takeover" % (x["id"], x["owner"], STATES[x["state"]]) for x in o["others"]]
    L.append("在途 %d 个，待派发 %d 个" % (len(o["running"]), len(o["waiting"])))
    L += ["- %s %s：%s" % (x["id"], state_text(x), x["why"] or x["next"]) for x in o["running"] + o["waiting"]]
    return "\n".join(L)


def _event_row(v):
    return {k: v[k] for k in ("id", "pack_id", "title", "state", "attempt", "platform", "model", "code", "why", "suspect", "next", "owner")}


def wait_summary(ctx, snap, views, now):
    """Compact status summary included with wait responses so callers need not invoke `status` after timeout."""
    scoped = [v for v in views if (ctx.a.all or v["owner"] == ctx.owner) and v["state"] not in TERMINAL]
    buckets = {"running": 0, "waiting": 0, "delivered": 0, "accepted": 0, "attention": 0}
    silences = []
    for v in scoped:
        if v["state"] == "delivered":
            buckets["delivered"] += 1
        elif v["state"] == "accepted":
            buckets["accepted"] += 1
        elif v["attention"]:
            buckets["attention"] += 1
        elif v["in_flight"]:
            buckets["running"] += 1
        else:
            buckets["waiting"] += 1
        if v["state"] in ("published", "claimed", "launched", "started"):
            _p, t = snap.find(v["id"])
            at = t["attempts"].get(v["attempt"]) or {}
            if v["state"] == "started":
                cands = [(at.get("start") or {}).get("started_at"), (at.get("progress") or {}).get("at"), at.get("code_at")]
            elif v["state"] in ("claimed", "launched"):
                cands = [(at.get("dispatch", {}).get(v["claim"]) or {}).get("updated_at"), (at.get("claims", {}).get(v["claim"]) or {}).get("claimed_at")]
            else:
                cands = [(at.get("attempt") or {}).get("created_at") or v["created_at"]]
            ages = [minutes_since(ts, now) for ts in cands if ts]
            ages = [x for x in ages if x is not None]
            if ages:
                silences.append(min(ages))
    return {"counts": buckets, "active": len(scoped), "max_silent_min": round(max(silences), 1) if silences else None,
            "paused": bool(snap.paused())}


def _pending_events(ctx, snap, views):
    """Tasks owned by this session that already need action on entry (excluding results leased by another live session
    and freshly published local tasks whose suspect is still empty)."""
    out = []
    for v in views:
        if not (ctx.a.all or v["owner"] == ctx.owner) or v["state"] in TERMINAL:
            continue
        if v["state"] in ("delivered", "accepted"):
            _p, t = snap.find(v["id"])
            at = t["attempts"].get(v["attempt"]) or {}
            if lease_left(ctx, at)[0] is not None:
                continue
            out.append(_event_row(v))
        elif v["state"] in ("rework", "failed", "dispatch_unknown", "anomaly") or v["suspect"] in ALARMS:
            out.append(_event_row(v))
    return out


def cmd_wait(ctx):
    a = ctx.a
    deadline = time.monotonic() + a.timeout * 60
    seen, last, err, fails = read_cursor(ctx).get("states", {}), None, None, 0
    me = ctx.owner
    watch_states = ACTIONABLE_STATES if a.wake_on == "actionable" else EVENT_STATES
    first, summary = True, None
    while True:
        try:
            snap = ctx.snap()
            err, fails = None, 0
            now = datetime.datetime.now(datetime.timezone.utc)
            views = snap.views(now)
            events = []
            for v in views:
                old = seen.get(v["id"]) or []
                same = old[:3] == [v["attempt"], v["claim"], v["state"]]
                worse = v["suspect"] in ALARMS and old[3:] != [v["suspect"]]
                if (not same and v["state"] in watch_states or worse) and (a.all or v["owner"] == me):
                    if a.wake_on == "actionable" and v["state"] in ("delivered", "accepted"):
                        _p, t = snap.find(v["id"])
                        at = t["attempts"].get(v["attempt"]) or {}
                        if lease_left(ctx, at)[0] is not None:
                            continue
                    events.append(_event_row(v))
            summary = wait_summary(ctx, snap, views, now)
            last = snap.basis
            pend = _pending_events(ctx, snap, views) if (first and a.check_pending) else []
            first = False
            seen = {v["id"]: [v["attempt"], v["claim"], v["state"], v["suspect"]] for v in views}
            write_cursor(ctx, snap, views)
            if events:
                have = {e["id"] for e in events}
                events.extend(e for e in pend if e["id"] not in have)
                return dict({"ok": True, "event": "changed", "basis": snap.basis, "events": events}, **summary)
            if pend:
                return dict({"ok": True, "event": "pending", "basis": snap.basis, "events": pend}, **summary)
        except CoordError as e:
            if e.code != "fetch_failed":
                raise
            err, fails = str(e), fails + 1
        left = deadline - time.monotonic()
        if left <= 0:
            a.exit_code = 124
            return dict({"ok": err is None, "event": "timeout", "basis": last, "error": err},
                        **(summary or {"counts": None, "active": None, "max_silent_min": None, "paused": None}))
        time.sleep(min(left, a.interval * min(8, 2 ** max(0, fails - 1))))


# ---------- owner-only decisions ----------
def holder_id(ctx):
    """Which session is asking. Two sessions may share one main-session id (a rebuilt container, a scheduled check);
    only one of them may review and merge a result. Hosts that do not say which session it is fall back to one id per directory."""
    for k in ("HQ_SESSION", "CODEX_THREAD_ID", "CLAUDE_CODE_REMOTE_SESSION_ID", "CLAUDE_CODE_SESSION_ID"):
        if os.environ.get(k):
            return "s" + hashlib.sha256(os.environ[k].encode()).hexdigest()[:16]
    path = ctx.hq_path("holder")
    try:
        with open(path, encoding="utf-8") as fh:
            v = fh.read().strip()
        if ID_RE.match(v):
            return v
    except OSError:
        pass
    v = "s%016x" % random.SystemRandom().getrandbits(64)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(v + "\n")
    return v


def lease_left(ctx, a):
    """(minutes since another session took this result, None) or (None, minutes since we did); (None, None) when free."""
    ls = a.get("lease")
    ago = minutes_since(ls["at"], datetime.datetime.now(datetime.timezone.utc)) if ls else None
    if ls is None or ago >= LEASE_MIN:
        return None, None
    return (None, ago) if ls["holder"] == holder_id(ctx) else (ago, None)


def lease_files(ctx, p, t, v, take=False):
    """The file that reserves this result for this session; {} when it already is. Refuses when another session has it."""
    other, own = lease_left(ctx, t["attempts"][v["attempt"]])
    if other is not None and not take:
        raise CoordError("busy", "另一个会话 %d 分钟前正在处理 %s：不要重复审核或合入。确认那个会话已经没了，运行 coord.py sync --take 接过来" % (other, t["id"]), 1)
    if own is not None and own < LEASE_MIN / 3:
        return {}
    return {adir(p, t, v) + "lease.json": dump(record("lease", id=t["id"], attempt=v["attempt"], holder=holder_id(ctx), by=ctx.owner, at=now_utc()))}


def take_leases(ctx, snap, take, extra, given):
    """Reserve every result of ours that is waiting for review or merge. Returns (snapshot, {id: minutes} held by other sessions)."""
    co, busy = ctx.co, {}

    def build(tip):
        busy.clear()
        s, files = Snap(co, tip, co.heads), {}
        for p, t in s.tasks():
            v = derive_task(p, t)
            if v["owner"] != ctx.owner or v["state"] not in ("delivered", "accepted"):
                continue
            other = lease_left(ctx, t["attempts"][v["attempt"]])[0]
            if other is not None and not take:
                busy[t["id"]] = other
            else:
                files.update(lease_files(ctx, p, t, v, take))
        return files
    if not any(v["owner"] == ctx.owner and v["state"] in ("delivered", "accepted") for v in snap.views()):
        return snap, busy
    sha = co.transact(build, "开始处理结果\n\nHQ-Actor: hq:%s" % ctx.owner)
    return (Snap(co, sha, dict(co.heads, **extra), given) if sha != snap.commit else snap), busy


def mine(ctx, snap, sid, *states):
    """(pack, task, view) after checking ownership and state against the newest records."""
    p, t = snap.find(sid)
    v = derive_task(p, t)
    if v["owner"] != ctx.owner:
        raise CoordError("not_owner", "%s 归主会话 %s，你是 %s：只有归属者能处理；要接手先 takeover --pack %s" % (sid, v["owner"], ctx.owner, p["id"]), 1)
    if states and v["state"] not in states:
        extra = "：" + v["why"] if v["why"] else ""
        raise CoordError("bad_state", "%s 现在是“%s”%s，不能做这一步（要 %s）" % (sid, STATES[v["state"]], extra, "、".join(STATES[s] for s in states)), 1)
    return p, t, v


def adir(p, t, v):
    return "%s/%s/%s/a%d/" % ("archive" if p["archived"] else "packs", p["id"], t["id"], v["attempt"])


def cmd_accept(ctx):
    a, co = ctx.a, ctx.co
    snap = keep_fallback(ctx, ctx.need())
    p, t, v = mine(ctx, snap, a.id, "delivered", "accepted", "integrated")
    at = t["attempts"][v["attempt"]]
    if v["state"] != "delivered":
        return {"ok": True, "already": v["state"], "id": a.id, "candidate": at["verdict"]["candidate"], "basis": snap.basis}
    lease_files(ctx, p, t, v)
    res = at.get("result") or at["card"]
    _head, cand = code_candidate(co, res["code_branch"])
    if cand != res["candidate"] or (a.candidate and co.rev(a.candidate) != cand):
        raise CoordError("candidate_changed", "候选提交变了：声明 %s，现在 %s。重新 sync 审核" % (res["candidate"][:12], (cand or "不存在")[:12]), 1)
    rebuild_locks(ctx, snap)
    gate = run_gate(ctx, p, t, cand, a.allow_empty)
    if not gate["ok"]:
        raise CoordError("gate", "归并门禁不通过，不能验收", 1, gate=gate)
    why, review = needs_review(t["task"], gate), a.review.strip()
    if review.lower() in ("", "none", "无"):
        if why:
            raise CoordError("review_required", "要先另派独立审核（%s）" % "、".join(why), 1)
        review = "未另派独立审核（%s，%s 行）" % (t["task"]["tier"] or "无档位", gate.get("lines"))
    elif re.search(r"(?i)verdict\s*[:：]\s*fail", review):
        raise CoordError("review_failed", "审核结论是 FAIL：返工，不能验收", 1)
    ver = record("verdict", id=a.id, attempt=v["attempt"], decision="accept", by=ctx.owner, at=now_utc(), candidate=cand, review=review[:4000],
                 gate={"ok": True, "start": gate.get("start"), "files": len(gate.get("files") or []), "lines": gate.get("lines")}, note=a.note or "")

    def build(tip):
        s = Snap(co, tip, co.heads)
        p2, t2, v2 = mine(ctx, s, a.id, "delivered", "accepted")
        if v2["state"] == "accepted":
            return {}
        if co.heads.get(res["code_branch"], _head) != _head:
            raise CoordError("candidate_changed", "验收期间 %s 又有新提交，重新 sync 审核" % res["code_branch"], 1)
        return dict(lease_files(ctx, p2, t2, v2), **{adir(p2, t2, v2) + "verdict.json": dump(ver)})
    sha = co.transact(build, "验收 %s\n\nHQ-Actor: hq:%s" % (a.id, ctx.owner))
    return {"ok": True, "id": a.id, "candidate": cand, "commit": sha, "next": "coord.py premerge --id %s，再合入" % a.id, "basis": co.basis}


def cmd_premerge(ctx):
    a, co = ctx.a, ctx.co
    snap = ctx.need()
    p, t, v = mine(ctx, snap, a.id, "accepted")
    at = t["attempts"][v["attempt"]]
    want, br = at["verdict"]["candidate"], (at.get("result") or at["card"])["code_branch"]
    _head, cand = code_candidate(co, br)
    if cand != want:
        raise CoordError("candidate_changed", "验收的是 %s，分支 %s 现在是 %s：不要合入，重新审核" % (want[:12], br, (cand or "不存在")[:12]), 1)

    def build(tip):
        return lease_files(ctx, *mine(ctx, Snap(co, tip, co.heads), a.id, "accepted"))
    co.transact(build, "准备合入 %s\n\nHQ-Actor: hq:%s" % (a.id, ctx.owner))
    done = already_merged(ctx, at["attempt"]["target"], cand, (at["verdict"].get("gate") or {}).get("start") or at["attempt"]["base_sha"])
    if done == "changed":
        raise CoordError("merged_then_changed", "候选 %s 早就合入过 %s，但那里现在的内容和它不一样：后来又改过，或者被撤销了。先看 git log。"
                         "改动还在就直接登记 coord.py integrated；被撤销了就返工或取消，不要登记成已集成" % (cand[:12], at["attempt"]["target"]), 1)
    if done:
        os.makedirs(ctx.hq_path("gates"), exist_ok=True)
        with open(ctx.hq_path("gates", a.id + ".json"), "w", encoding="utf-8") as fh:
            json.dump({"premerge": cand}, fh)
        return {"ok": True, "id": a.id, "already_merged": True, "merge": None, "target": at["attempt"]["target"], "basis": snap.basis,
                "next": "候选 %s 的内容已经在 %s 上了，不要再合入。找到当时合入的提交，运行 coord.py integrated --id %s --commit <那个提交>%s" % (
                    cand[:12], at["attempt"]["target"], a.id, "" if done == "commit" else " --squash")}
    rebuild_locks(ctx, snap)
    gate = run_gate(ctx, p, t, cand, a.allow_empty)
    if not gate["ok"]:
        raise CoordError("gate", "归并门禁不通过，不要合入", 1, gate=gate)
    with open(ctx.hq_path("gates", a.id + ".json"), "w", encoding="utf-8") as fh:
        json.dump(dict(gate, premerge=cand), fh, ensure_ascii=False, indent=2)
    return {"ok": True, "id": a.id, "merge": cand, "target": at["attempt"]["target"], "basis": snap.basis,
            "next": "按 merge_default 合入 %s 并推送，再 coord.py integrated --id %s --commit <合入后的提交>" % (cand[:12], a.id)}


def already_merged(ctx, target, cand, start):
    """'commit' when the target has the candidate itself, 'content' when it has all of its changes (squashed), 'changed' when it
    was merged but the target's files differ now (edited later, or reverted), else None.
    A session may have merged and died before it could say so."""
    co = ctx.co
    fetch_target(ctx, target)
    track = "refs/remotes/%s/%s" % (co.remote, target)
    merged = co.is_ancestor(cand, track)
    if not merged:
        rc, out, _ = co.git("merge-base", cand, track)
        if rc != 0:
            return None
        start = out.decode().strip()
    files = [x for x in co.git("diff", "--no-renames", "--name-only", "-z", start, cand)[1].decode("utf-8", "replace").split("\0") if x]
    same = bool(files) and co.git("--literal-pathspecs", "diff", "--quiet", cand, track, "--", *files)[0] == 0
    return ("commit" if same or not files else "changed") if merged else "content" if same else None


def merge_doubts(ctx, sid, base, cand, commit, squash):
    """Reasons to doubt that `commit` really is the merge of the accepted candidate."""
    co, out = ctx.co, []
    try:
        with open(ctx.hq_path("gates", sid + ".json"), encoding="utf-8") as fh:
            checked = json.load(fh).get("premerge")
    except (OSError, ValueError):
        checked = None
    if checked != cand:
        out.append("没有合入前核对（coord.py premerge）这个候选的记录")
    if squash:
        if co.is_ancestor(commit, base):
            raise CoordError("not_integrated", "%s 在派发基线里就有了，不是这次合入的提交" % commit[:12], 1)
        start = co.out("merge-base", commit + "^", cand)
        files = [x for x in co.git("diff", "--no-renames", "--name-only", "-z", start, cand)[1].decode("utf-8", "replace").split("\0") if x]
        if files and co.git("--literal-pathspecs", "diff", "--quiet", cand, commit, "--", *files)[0] != 0:
            out.append("%s 里这个任务改过的文件和候选 %s 不一样" % (commit[:12], cand[:12]))
    return out


def cmd_integrated(ctx):
    a, co = ctx.a, ctx.co
    snap = ctx.need()
    p, t, v = mine(ctx, snap, a.id, "accepted", "integrated")
    at = t["attempts"][v["attempt"]]
    if v["state"] == "accepted":
        into = a.into or at["attempt"]["target"]
        if not BRANCH_RE.match(into) or into == co.branch:
            raise CoordError("bad_arg", "--into 不合法: %r" % into, 2)
        fetch_target(ctx, into)
        track, commit, cand = "refs/remotes/%s/%s" % (co.remote, into), co.rev(a.commit), at["verdict"]["candidate"]
        if not commit or not co.is_ancestor(commit, track):
            raise CoordError("not_integrated", "%s 不在远端 %s 上：先合入并推送" % (a.commit, into), 1)
        if not co.is_ancestor(cand, commit) and not a.squash:
            raise CoordError("not_integrated", "%s 里没有验收过的候选 %s；是压缩合并就加 --squash" % (commit[:12], cand[:12]), 1)
        doubt = merge_doubts(ctx, a.id, at["attempt"]["base_sha"], cand, commit, a.squash)
        if doubt and not (a.note or "").strip():
            raise CoordError("not_integrated", "%s。确认没问题就加 --note 写明原因" % "；".join(doubt), 1)
        rec = record("integrated", id=a.id, attempt=v["attempt"], by=ctx.owner, at=now_utc(), commit=commit, into=into, candidate=cand,
                     note=(a.note or "").strip()[:1000])

        def build(tip):
            s = Snap(co, tip, co.heads)
            p2, t2, v2 = mine(ctx, s, a.id, "accepted", "integrated")
            return {} if v2["state"] == "integrated" else {adir(p2, t2, v2) + "integrated.json": dump(rec)}
        co.transact(build, "已集成 %s\n\nHQ-Actor: hq:%s" % (a.id, ctx.owner))
    done = archive_packs(ctx, None)
    snap = ctx.need()
    return {"ok": True, "id": a.id, "already": v["state"] == "integrated", "locks": rebuild_locks(ctx, snap), "archived": done, "basis": snap.basis}


def close_changes(ctx, snap, sid, decision, note):
    """Files that end the current attempt with a verdict, or cancel the task."""
    if decision == "cancel":
        p, t, v = mine(ctx, snap, sid)
        if v["state"] in TERMINAL:
            return {}
        if v["state"] == "anomaly":
            raise CoordError("bad_state", "%s 是异常任务，取消不了：看过 coord.py show 之后用 discard" % sid, 1)
        return {"packs/%s/%s/cancel.json" % (p["id"], sid): dump(record("cancel", id=sid, by=ctx.owner, at=now_utc(), reason=note))}
    p, t, v = mine(ctx, snap, sid, "delivered", "failed", "dispatch_unknown", "started", "launched", "claimed", "accepted", "abandoned")
    if v["state"] == "abandoned":
        return {}
    if v["state"] == "accepted":
        raise CoordError("bad_state", "%s 已验收：不合入就用 cancel" % sid, 1)
    return {adir(p, t, v) + "verdict.json": dump(record("verdict", id=sid, attempt=v["attempt"], decision=decision, by=ctx.owner, at=now_utc(), note=note))}


def cmd_close(ctx):
    a, co = ctx.a, ctx.co
    if a.cmd == "abandon" and not a.id or bool(a.id) == bool(getattr(a, "pack", None)):
        raise CoordError("bad_arg", "要给 --id 或 --pack 其中一个", 2)
    snap = ctx.need()
    info = {}

    def ids(s):
        if a.id:
            return [a.id]
        if a.pack not in s.packs:
            raise CoordError("no_pack", "没有批次 %s" % a.pack, 1)
        st = {x: derive_task(s.packs[a.pack], t)["state"] for x, t in sorted(s.packs[a.pack]["tasks"].items())}
        info["skipped"] = [x for x in st if st[x] == "anomaly"]           # 异常任务只能逐个 discard
        return [x for x in st if st[x] not in TERMINAL and st[x] != "anomaly"]

    def build(tip):
        s = Snap(co, tip, co.heads)
        files = {}
        info["running"] = []
        for sid in ids(s):
            p, t = s.find(sid)
            if derive_task(p, t)["in_flight"]:
                info["running"].append(sid)
            files.update(close_changes(ctx, s, sid, a.cmd, a.reason))
        return files
    co.transact(build, "%s %s\n\nHQ-Actor: hq:%s" % ({"cancel": "取消", "abandon": "放弃"}[a.cmd], a.id or a.pack, ctx.owner))
    done = archive_packs(ctx, None)
    snap = ctx.need()
    out = {"ok": True, "ids": a.id or a.pack, "locks": rebuild_locks(ctx, snap), "archived": done, "basis": snap.basis}
    if info.get("skipped"):
        out["skipped_anomaly"] = info["skipped"]
    if info["running"]:
        out["warning"] = "这些任务的云端会话可能还在跑，这里只是不再采用它们的结果，不会替你停掉：%s" % "、".join(info["running"])
    return out


def cmd_discard(ctx):
    """The only way out of `anomaly`: the owner looked at it and gives the task up."""
    a, co = ctx.a, ctx.co

    def build(tip):
        s = Snap(co, tip, co.heads)
        p, t = s.find(a.id)
        v, ever = derive_task(p, t), owner_of(p)[1]
        if ever and v["owner"] != ctx.owner:
            mine(ctx, s, a.id)
        if t["discard"]:
            return {}
        if v["state"] != "anomaly":
            raise CoordError("bad_state", "%s 不是异常状态，用 cancel" % a.id, 1)
        return {"%s/%s/%s/discard.json" % ("archive" if p["archived"] else "packs", p["id"], a.id): dump(
            record("discard", id=a.id, by=ctx.owner, at=now_utc(), reason=a.reason))}
    co.transact(build, "丢弃异常任务 %s\n\nHQ-Actor: hq:%s" % (a.id, ctx.owner))
    snap = ctx.need()
    return {"ok": True, "id": a.id, "locks": rebuild_locks(ctx, snap), "basis": snap.basis,
            "warning": "写界已释放。云端会话如果还在跑，要到平台上停"}


def resume_point(ctx, t, n):
    """(commit, branch) to go on from after attempt n: its newest pushed work, else its own starting point; branch "" means nothing was left."""
    co, x = ctx.co, t["attempts"][n]
    att, res, own = x["attempt"], x.get("result") or x.get("card") or {}, branch_of(t["id"], x)
    _head, cand = code_candidate(co, own)
    fetch_target(ctx, att["target"])
    if cand and cand != res.get("candidate") and co.is_ancestor(cand, "refs/remotes/%s/%s" % (co.remote, att["target"])):
        cand = None                                              # 只有登记记录，没有这个任务自己的提交
    start, sbr = cand or att["base_sha"], own if cand else ""
    prev, other = att.get("start_branch") or "", None            # 有的平台只能推自己的分支，上次的代码在那里
    seen = res.get("code_branch") if res.get("candidate") else (x.get("start") or {}).get("code_branch")      # 没交付就中断的，看开工时登记的分支
    if seen and seen != own:
        other = code_candidate(co, seen)[1]
        if other and not res.get("candidate") and co.is_ancestor(other, "refs/remotes/%s/%s" % (co.remote, att["target"])):
            other = None
    if other:
        return other, seen
    if not res.get("candidate") and prev not in ("", own):
        tip_ = code_candidate(co, prev)[0]                       # 上次没交出东西：退回它自己的起点，不丢更早的提交
        # 自己的分支有起点之外的提交，就是上次在它上面做过（可能变基过），以它为准，否则推送会分叉
        if tip_ and co.is_ancestor(att["start_from"], tip_) and (not cand or co.is_ancestor(cand, att["start_from"])):
            return att["start_from"], prev
    return start, sbr


def delivered_reworks(t, n):
    """How many times a delivered result was already sent back before attempt n. Failed starts and blocked runs do not count."""
    return sum((t["attempts"][k].get("result") or t["attempts"][k].get("card") or {}).get("status") in ("DONE", "PARTIAL") for k in t["attempts"] if k < n)


def cmd_reclaim(ctx):
    """The main session takes one task back: cancel it and keep its write scope as our own hold, in one commit, so nobody slips in between."""
    a, co, me, out = ctx.a, ctx.co, ctx.owner, {}

    def build(tip):
        snap = Snap(co, tip, co.heads)
        p, t = snap.find(a.id)
        hid, br = ("%s-hq" % a.id)[-64:].lstrip("-._"), "hq/%s-hq" % a.id
        if t["cancel"] and (me, hid) in snap.holds and t["cancel"]["by"] == me:       # 重复运行：上次已经收回
            v = derive_task(p, t)
            files = {}
        else:
            p, t, v = mine(ctx, snap, a.id, "published", "claimed", "launched", "dispatch_unknown", "started", "failed", "delivered", "rework")
            if v["state"] == "delivered":
                lease_files(ctx, p, t, v)
            writes, conv = t["scope"]
            files = {"packs/%s/%s/cancel.json" % (p["id"], a.id): dump(record("cancel", id=a.id, by=me, at=now_utc(), reason=a.reason)),
                     "holds/%s/%s.json" % (me, hid): dump(record("hold", id=hid, owner=me, title=t["task"]["title"], writes=writes, convergent=conv,
                                                                 created_at=now_utc(), source="manual"))}
            out["running"] = v["in_flight"]
        start, sbr = resume_point(ctx, t, v["attempt"])
        h = snap.holds.get((me, hid)) or {"writes": t["scope"][0], "convergent": t["scope"][1]}
        out.update(ok=True, id=a.id, hold=hid, branch=br, start_from=start, start_branch=sbr, writes=h["writes"], convergent=h["convergent"])
        return files
    co.transact(build, "收回 %s\n\nHQ-Actor: hq:%s" % (a.id, me))
    archive_packs(ctx, None)
    snap = ctx.need()
    out["next"] = ("派自己的子会话从 %s 接着做，用新分支 %s，说明里带上已有的审核意见；要改更多文件先 coord.py hold --id %s --writes … 重新登记；"
                   "合入或放弃后 coord.py release-hold --id %s" % (out["start_from"][:12], out["branch"], out["hold"], out["hold"]))
    if not out["start_branch"]:
        out["next"] = "外派没有推送过可用的提交，要从头做。" + out["next"]
    if out.pop("running", False):
        out["warning"] = "原会话可能还在跑，这里停不掉它：它之后推的代码不会被采用，但会继续耗额度。提醒用户到平台上停；本机任务用 cli-worker.sh stop"
    return dict(out, locks=rebuild_locks(ctx, snap), basis=snap.basis)


def cmd_rework(ctx):
    a, co = ctx.a, ctx.co
    if a.est_min is not None and not 0 < a.est_min < 1e5:
        raise CoordError("bad_arg", "--est-min 要是正数（分钟）", 2)
    try:
        with (sys.stdin if a.note_file == "-" else open(a.note_file, encoding="utf-8")) as fh:
            note = fh.read().strip()
    except OSError as e:
        raise CoordError("bad_note", "读不了 --note-file: %s" % e, 2)
    if not note or cx.find_secrets(note):
        raise CoordError("bad_note", "返工说明是空的，或里面有像密钥的文字", 2)
    out = {}

    def build(tip):
        snap = Snap(co, tip, co.heads)
        p, t, v = mine(ctx, snap, a.id, "delivered", "failed", "dispatch_unknown", "started", "rework")
        att = t["attempts"][v["attempt"]]["attempt"]
        d, n = "packs/%s/%s/" % (p["id"], a.id), v["attempt"] + 1
        first = co.blobs([snap.tree[d + "a1/brief.md"][1]])[snap.tree[d + "a1/brief.md"][1]].decode("utf-8").strip()
        if v["state"] == "delivered":
            if delivered_reworks(t, v["attempt"]) >= MAX_REWORKS and not a.force:
                raise CoordError("rework_limit", "%s 已经退回过 %d 次，还不过就由主会话收回：coord.py reclaim --id %s --reason \"<原因>\"。"
                                 "只有用户明确要求再退一次才加 --force" % (a.id, MAX_REWORKS, a.id), 1)
            lease_files(ctx, p, t, v)
        br = "hq/%s.a%d" % (a.id, n)                                 # 每次尝试一个分支：上次的会话还活着也写不进来
        start, sbr = resume_point(ctx, t, v["attempt"])
        brief = "%s\n\n## 返工说明（第 %d 次尝试）\n\n%s\n\n%s" % (
            first, n, "上一次的提交已经在起点里，只改下面说的问题，不要重做。" if sbr else "以前的尝试没有留下可用的提交，从头做，并注意下面说的问题。", note)
        plat = a.platform or att["platform"]
        model, effort = split_model(plat, a.model or att["model"], a.effort or ("" if a.model else att["effort"]))
        if a.model and not effort and t["task"]["tier"]:
            effort = te.recommend(t["task"]["tier"], model, t["task"]["work_kind"] or "code")["effort"]
        st = scope_state(ctx, snap, read_table(ctx))
        task, where = t["task"], pick_where(ctx, {"where": att["where"]})
        check_where(a.id, plat, where, task["must_local"])
        b = {"id": a.id, "title": task["title"], "tasks": task["tasks"], "writes": task["writes"], "convergent": task["convergent"],
             "branch": att["target"], "risk": task.get("risk"), "est_min": a.est_min or task["est_min"], "must_local": task["must_local"]}
        info = {"repo": p["pack"]["repo"], "where": where, "pack_id": p["id"], "base_sha": att["base_sha"], "start_from": start, "start_branch": sbr, "attempt": n, "code_branch": br, "est_min": a.est_min,
                "exists": bool(co.ls_remote("refs/heads/" + br))}
        files, tool, data = attempt_files(ctx, st, b, info, brief, plat, model, effort, " ".join(note.split())[:300])
        if tool not in snap.tree:
            files[tool] = data
        if v["state"] != "rework":
            files.update(close_changes(ctx, snap, a.id, "rework", " ".join(note.split())[:1000]))
        files.update(session_changes(ctx, snap))
        if not a.est_min:
            out["note"] = "没有给 --est-min，仍按首轮的 %g 分钟判断超时；返工通常小得多，下次按返工的大小估" % (task["est_min"] or 60)
        out.update(ok=True, id=a.id, attempt=n, platform=plat, model=model, effort=effort, start_from=start,
                   where="local" if task["must_local"] else where)
        if v["in_flight"]:
            out["warning"] = "上一次尝试的云端会话可能还在跑；它写不进新的尝试（这次用新分支 %s），但会继续消耗额度，最好先到平台上停掉它" % br
        return files
    co.transact(build, "返工 %s\n\nHQ-Actor: hq:%s" % (a.id, ctx.owner))
    snap = ctx.need()
    return dict(out, locks=rebuild_locks(ctx, snap), basis=snap.basis)


def cmd_takeover(ctx):
    a, co, me = ctx.a, ctx.co, ctx.owner
    out = {}

    def build(tip):
        snap = Snap(co, tip, co.heads)
        p = snap.packs.get(a.pack)
        if not p or not p["pack"]:
            raise CoordError("no_pack", "没有批次 %s" % a.pack, 1)
        cur, _ever, err = owner_of(p)
        if err:
            raise CoordError("anomaly", "%s：%s" % (a.pack, err), 1)
        out.update(ok=True, pack=a.pack, previous=cur, owner=me)
        if cur == me:
            return {}
        seq = len(p["owners"]) + 1
        return dict(session_changes(ctx, snap), **{"%s/%s/owners/%04d.json" % ("archive" if p["archived"] else "packs", a.pack, seq): dump(
            record("owner", pack_id=a.pack, seq=seq, owner=me, previous=cur, at=now_utc(), reason=a.reason))})
    co.transact(build, "接管 %s\n\nHQ-Actor: hq:%s" % (a.pack, me))
    snap = ctx.need()
    return dict(out, locks=rebuild_locks(ctx, snap), basis=snap.basis)


def set_pause(co, who, paused, reason):
    """Shared with dispatch.py --stop / --resume."""
    def build(tip):
        if tip is None:
            raise CoordError("no_branch", "还没有发布过任务", 1)
        cur = co.read_json(tip, "control/pause.json") or {}
        if bool(cur.get("paused")) == paused:
            return {}
        return {"control/pause.json": dump(record("pause", paused=paused, by=who, at=now_utc(), reason=reason[:1000]))}
    return co.transact(build, "%s派发\n\nHQ-Actor: hq:%s" % ("暂停" if paused else "恢复", who))


def cmd_pause(ctx):
    on = ctx.a.cmd == "pause"
    set_pause(ctx.co, ctx.owner, on, ctx.a.reason or "")
    snap = ctx.need()
    run = [v["id"] for v in snap.views() if v["in_flight"]]
    out = {"ok": True, "paused": on, "basis": snap.basis}
    if on:
        out["message"] = "派发器和自动接力不再启动新任务。已在云端运行的 %d 个不受影响，会继续跑完%s" % (len(run), "：" + "、".join(run) if run else "")
    return out


def cmd_hold(ctx):
    a, co, me = ctx.a, ctx.co, ctx.owner
    if not ID_RE.match(a.id):
        raise CoordError("bad_id", "--id 不合法: %r" % a.id, 2)
    who = (a.of_owner or me) if a.cmd == "release-hold" else me
    if who != me and not (a.force and a.reason):
        raise CoordError("not_owner", "这是主会话 %s 登记的：要替它释放，加 --force --reason" % who, 1)
    path = "holds/%s/%s.json" % (who, a.id)

    def build(tip):
        snap = Snap(co, tip, co.heads)
        if a.cmd == "release-hold":
            return {path: None} if path in snap.tree else {}
        b = fl.normalize_batch({"id": a.id, "writes": fl.parse_csv(a.writes), "convergent": fl.parse_csv(a.convergent)})
        old = snap.holds.get((me, a.id))
        if old and (old["writes"], old["convergent"]) == (b["writes"], b["convergent"]):
            return {}
        st = scope_state(ctx, snap, read_table(ctx))
        for d in (st["locks"], st["pending"]):
            d.pop(a.id, None)
            d.pop("hold.%s.%s" % (me, a.id), None)
        st["hq_exclusive_files"] = []                       # the main session may write its own files
        _n, conflicts = fl.validate_batches(st, [b], strict=False)
        if conflicts:
            raise CoordError("conflict", "写界冲突，没有登记：" + "；".join(conflicts_text(conflicts)), 1, conflicts=conflicts)
        files = {path: dump(record("hold", id=a.id, owner=me, title=(a.title or "")[:300], writes=b["writes"], convergent=b["convergent"],
                                   created_at=now_utc(), source="manual"))}
        if not tip:
            files.update({"meta.json": dump(record("meta", branch=co.branch, created_at=now_utc())), "README.md": README.encode()})
        return files
    co.transact(build, "%s写界 %s\n\nHQ-Actor: hq:%s%s" % ("释放" if a.cmd == "release-hold" else "占用", a.id, me, "\n\n" + a.reason if a.cmd == "release-hold" and a.reason else ""))
    return {"ok": True, "id": a.id, "owner": who, "basis": co.basis}


CARD_KEYS = {"会话ID": "id", "收口状态": "status", "完成任务": "done", "未完成任务": "remaining", "目标分支与提交": "where", "改动文件数与摘要": "diff_stat",
             "独立只读审查": "review", "本地CI验证": "ci", "清理状态": "cleanup", "衍生/遗留风险": "risks", "执行端": "executor", "执行模型": "model",
             "用时": "minutes", "原因": "reason", "说明": "note", "远端分支状态": "remote"}


def parse_card(text):
    out = {"release": "【HQ 释放锁报备】" in text}
    if not out["release"] and "【HQ 同步汇报卡片】" not in text:
        raise CoordError("bad_card", "里面没有【HQ 同步汇报卡片】或【HQ 释放锁报备】", 2)
    for line in text.splitlines():
        k, sep, v = line.strip().partition(":") if ":" in line else line.strip().partition("：")
        if sep and k.strip() in CARD_KEYS:
            out[CARD_KEYS[k.strip()]] = v.strip()
    return out


def cmd_import_card(ctx):
    a, co = ctx.a, ctx.co
    try:
        with (sys.stdin if a.card == "-" else open(a.card, encoding="utf-8")) as fh:
            text = fh.read()
    except OSError as e:
        raise CoordError("bad_card", "读不了卡片: %s" % e, 2)
    c = parse_card(text)
    if c.get("id") != a.id:
        raise CoordError("bad_card", "卡片的会话ID 是 %s，不是 %s" % (c.get("id"), a.id), 2)
    if cx.find_secrets(text):
        raise CoordError("secret", "卡片里有像密钥的文字，没有登记", 2)
    model, _, effort = (c.get("model") or "").partition("/")
    t = ctx.need().find(a.id)[1]
    own = branch_of(a.id, t["attempts"][max(t["attempts"])] if t["attempts"] else {})
    mins = re.search(r"\d+(?:\.\d+)?", c.get("minutes") or "")
    common = dict(id=a.id, executor=(c.get("executor") or "")[:100], model=model.strip()[:100], effort=effort.strip()[:40], finished_at=now_utc())
    if c["release"]:
        rec = record("card", status="FAILED", reason=c.get("reason") if c.get("reason") in ("blocked", "aborted", "timeout", "paused") else "aborted",
                     note=(c.get("note") or "-")[:2000], code_branch=own, **common)
    else:
        m = re.search(r"([0-9a-f]{7,64})\s*\.\.\s*([0-9a-f]{7,64})", c.get("where") or "")
        br = re.search(r"实际推送的分支[：:]\s*([A-Za-z0-9._/-]+)", c.get("where") or "")
        br = br.group(1) if br else own
        _head, cand = code_candidate(co, br)
        if not cand or not m or not cand.startswith(m.group(2)):
            raise CoordError("bad_card", "卡片的候选提交和远端 %s（%s）对不上" % (br, (cand or "不存在")[:12]), 1)
        if c.get("status") not in ("DONE", "PARTIAL"):
            raise CoordError("bad_card", "卡片没有写清收口状态", 2)
        rec = record("card", status=c["status"], done=[x for x in fl.parse_csv(c.get("done") or "")], remaining=c.get("remaining") or "none",
                     base=co.rev(m.group(1)) or cand, candidate=cand, code_branch=br, minutes=float(mins.group(0)) if mins else None,
                     **dict(common, **{k: (c.get(k) or cx.NOT_PROVIDED)[:300] for k in ("diff_stat", "review", "ci", "cleanup", "risks")}))

    def build(tip):
        snap = Snap(co, tip, co.heads)
        p, t, v = mine(ctx, snap, a.id, "published", "claimed", "launched", "started", "dispatch_unknown", "failed", "delivered")
        at = t["attempts"][v["attempt"]]
        if "result" in at or "card" in at:
            raise CoordError("exists", "这次尝试已经有结果了", 1)
        full = dict(rec, attempt=v["attempt"], claim=(at.get("start") or {}).get("claim", 0))
        err = check_record("card", full)
        if err:
            raise CoordError("bad_card", err, 2)
        return {adir(p, t, v) + "card.json": dump(full)}
    co.transact(build, "登记卡片 %s\n\nHQ-Actor: hq:%s" % (a.id, ctx.owner))
    return {"ok": True, "id": a.id, "status": rec["status"], "basis": co.basis}


def bootstrap(branch, commit, pack_id, sid, attempt, claim):
    """The short start prompt: fixed commit, one path, no model or vendor names. Used by dispatchers and for manual starts."""
    d = "packs/%s/%s/a%d" % (pack_id, sid, attempt)
    return ("你是被单独派来完成一项任务的执行会话。先在仓库根目录依次运行两条命令：`git fetch origin +refs/heads/%s:refs/remotes/origin/%s` 和 "
            "`git show %s:%s/prompt.md`。第二条的输出就是完整的任务说明，从头读完，逐条照做。"
            "会话ID %s，第 %d 次尝试，认领号 %d，协同提交 %s。两条命令有一条失败，说明你不在正确的仓库里：不要改任何文件，说明原因并结束。") % (
                branch, branch, commit, d, sid, attempt, claim, commit)


def cmd_show(ctx):
    a, co = ctx.a, ctx.co
    snap = ctx.need()
    p, t = snap.find(a.id)
    v = derive_task(p, t, None, snap.dispatcher_seen())
    out = {"ok": True, "basis": snap.basis, "view": v, "pack": p["pack"], "task": t["task"], "cancel": t["cancel"], "discard": t["discard"],
           "attempts": {str(n): {k: x for k, x in at.items() if k != "n"} for n, at in t["attempts"].items()}}
    if a.prompt:
        out["bootstrap"] = bootstrap(co.branch, snap.commit, p["id"], a.id, v["attempt"], 0)
        a.text = basis_line(snap.basis) + "\n把下面这段贴到新会话（平台 %s，模型 %s，思考深度 %s）：\n\n%s" % (
            v["platform"], v["model"], v["effort"] or "默认", out["bootstrap"])
    return out


def archive_packs(ctx, only):
    """Move finished packs of this owner under archive/. The history keeps the old paths."""
    co, me, moved = ctx.co, ctx.owner, []

    def build(tip):
        del moved[:]
        if tip is None:
            return {}
        snap, files = Snap(co, tip, co.heads), {}
        for pid, p in snap.packs.items():
            if p["archived"] or (only and pid != only) or owner_of(p)[0] != me or not p["tasks"]:
                continue
            if any(derive_task(p, t)["state"] not in TERMINAL for t in p["tasks"].values()):
                if only:
                    raise CoordError("bad_state", "批次 %s 还有没结束的任务" % pid, 1)
                continue
            for path, val in snap.tree.items():
                if path.startswith("packs/%s/" % pid):
                    files[path] = None
                    files["archive/" + path[6:]] = val
            moved.append(pid)
        return files
    co.transact(build, lambda: "归档 %s\n\nHQ-Actor: hq:%s" % ("、".join(moved), me))
    return list(moved)


def cmd_archive(ctx):
    return {"ok": True, "archived": archive_packs(ctx, ctx.a.pack), "basis": ctx.co.basis}


def cmd_validate(ctx):
    snap = ctx.need()
    bad = {v["id"]: v["anomalies"] for v in snap.views() if v["anomalies"]}
    bad.update({p["id"]: p["bad"] for p in snap.packs.values() if p["bad"]})
    ok = not bad and not snap.problems
    ctx.a.exit_code = 0 if ok else 1
    return {"ok": ok, "basis": snap.basis, "schema": SCHEMA, "packs": len(snap.packs), "tasks": len(snap.views()), "problems": snap.problems, "anomalies": bad}


def cmd_whoami(ctx):
    return {"ok": True, "owner": ctx.owner, "repo": my_repo(ctx), "branch": ctx.co.branch, "branch_source": ctx.branch_source, "lock_file": ctx.lock_file}


def parser():
    ap = argparse.ArgumentParser(description="hq 协同分支：发布、状态、同步、等待、验收")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, fn, *opts, **kw):
        s = sub.add_parser(name, help=kw.get("help"))
        s.set_defaults(fn=fn)
        s.add_argument("--repo", default=".")
        s.add_argument("--remote", default="origin")
        s.add_argument("--branch", help="协同分支名（默认取 PLAYBOOK federated.dispatch_branch，再默认 hq/dispatch）")
        s.add_argument("--owner", dest="as_owner" if name != "release-hold" else "of_owner", help="主会话标识（默认 .hq/hq-id）")
        s.add_argument("--file", help="本地锁表（默认 PLAYBOOK federated.lock_file）")
        s.add_argument("--json", action="store_true")
        for o in opts:
            s.add_argument(o[0], **(o[1] if len(o) > 1 else {}))
        return s
    req, flag = {"required": True}, {"action": "store_true"}
    cmd("status", cmd_status, ("--pack",), ("--platform",), ("--state",), ("--all", flag), ("--brief", flag))
    place = ("--where", {"choices": WHERE + ("cloud",), "help": "在哪跑：auto 走云端（必须本地的除外，cloud 同义），local 在本机"})
    cmd("publish", cmd_publish, ("--plan", req), place, ("--pack-id",), ("--auto", flag), ("--dry-run", flag),
        ("--push", {"choices": ("branch", "direct")}), ("--repo-id", {"help": "仓库名 owner/repo（默认从 origin 读）"}))
    cmd("sync", cmd_sync, ("--discover", flag), ("--take", flag), ("--from-branch", {"action": "append"}))
    cmd("wait", cmd_wait, ("--timeout", {"type": float, "default": 30}), ("--interval", {"type": float, "default": 20}),
        ("--wake-on", {"choices": ("actionable", "all"), "default": "all", "help": "唤醒条件：all（默认，含 started）或 actionable（只在需要处理的状态和告警上唤醒）"}),
        ("--check-pending", dict(flag, help="启动首轮立即检查归属本主会话且尚未收口的待处理任务，有则立刻返回")),
        ("--all", flag))
    cmd("accept", cmd_accept, ("--id", req), ("--review", req), ("--candidate",), ("--note",), ("--allow-empty", flag))
    cmd("premerge", cmd_premerge, ("--id", req), ("--allow-empty", flag))
    cmd("integrated", cmd_integrated, ("--id", req), ("--commit", req), ("--into",), ("--squash", flag), ("--note",))
    cmd("rework", cmd_rework, ("--id", req), ("--note-file", req), ("--platform", {"choices": sorted(MODELS)}), ("--model",), ("--effort",), place,
        ("--est-min", {"type": float, "help": "这次返工预计几分钟（不写就沿用首轮的）"}), ("--force", flag))
    cmd("reclaim", cmd_reclaim, ("--id", req), ("--reason", req))
    cmd("abandon", cmd_close, ("--id", req), ("--reason", req))
    cmd("cancel", cmd_close, ("--id",), ("--pack",), ("--reason", req))
    cmd("discard", cmd_discard, ("--id", req), ("--reason", req))
    cmd("takeover", cmd_takeover, ("--pack", req), ("--reason", req))
    cmd("pause", cmd_pause, ("--reason",))
    cmd("resume", cmd_pause, ("--reason",))
    cmd("hold", cmd_hold, ("--id", req), ("--writes", {"default": ""}), ("--convergent", {"default": ""}), ("--title",))
    cmd("release-hold", cmd_hold, ("--id", req), ("--force", flag), ("--reason",))
    sub.choices["release-hold"].set_defaults(as_owner=None)
    s = cmd("import-card", cmd_import_card, ("--id", req))
    s.add_argument("--card", required=True, help="卡片文本文件，或 -（标准输入）")
    cmd("show", cmd_show, ("--id", req), ("--prompt", flag))
    cmd("archive", cmd_archive, ("--pack",))
    cmd("validate", cmd_validate)
    cmd("whoami", cmd_whoami, ("--repo-id",))
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    a.text, a.exit_code = None, 0
    try:
        out = a.fn(Ctx(a))
    except CoordError as e:
        out = dict({"ok": False, "error": e.code, "message": str(e)}, **e.detail)
        if a.json or e.detail:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        print("coord: " + str(e), file=sys.stderr)
        return 0 if e.code == "no_branch" and a.cmd in ("sync", "validate", "archive") else e.exit_code
    if a.cmd == "wait":
        print(json.dumps(out, ensure_ascii=False))
    elif a.text is not None and not a.json:
        print(a.text)
    else:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    return a.exit_code


if __name__ == "__main__":
    sys.exit(main())
