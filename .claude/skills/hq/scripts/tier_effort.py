#!/usr/bin/env python3
"""按“档位 + 指定的模型”给出思考深度，并判断这个模型够不够这一档。只用标准库。

同名思考深度在不同模型上能力差很多（代码评测里 low：Opus 5.6 为 57 分，GPT-6.3 Astra 为 34 分），所以凡是要给任务
指定或推荐模型和思考深度的地方（/hq --pack、--fed、--assist、派发、审核、交接）都查这张表，不直接套用抽象档位的深度。

  tier_effort.py --tier T2 --model gpt-6.2-sol [--kind code|docs|research|review|config] [--stuck]
  tier_effort.py --tier T2 --model codex,antigravity     平台名或逗号列表：选出该档的首选，其余放进 alternates
  tier_effort.py --table            打印整张表（Markdown）

输出 JSON：family（认出的模型族，null 为不认识、用抽象档位的默认）、effort、fit（false = 弱于这一档，null = 没有数据、
无法判断）、note（弱在哪里）。退出码：0 正常（fit 为 false 也是 0）；2 参数非法。
依据和更新办法见 calibration.md “指定模型时的思考深度”，逐项数据见 references/model-data.md。
"""
import argparse
import json
import re
import sys

TIERS = ("T0", "T1", "T2", "T3", "T4")
KINDS = ("code", "docs", "research", "review", "config")
ABSTRACT = ("low", "low", "medium", "medium", "high")     # 抽象档位的默认，不认识的模型用它

# (模型族, 名字匹配, T0–T4 的思考深度, 代码任务最高胜任档, 其他任务最高胜任档)；从上到下取第一个匹配。
# 胜任档为 None：这类任务哪一档都不建议用它；UNKNOWN：没有可比的数据，fit 输出 null。
# 每个数字的来源在 references/model-data.md，改表时两处一起改。
UNKNOWN = "?"
FAMILIES = (
    ("claude-opus-5.5", r"opus[- ]?5[-.]5", ("low", "medium", "high", "xhigh", "xhigh"), "T1", "T2"),
    ("claude-sonnet-5.5", r"sonnet[- ]?5[-.]5", ("medium", "xhigh", "xhigh", "xhigh", "xhigh"), None, "T1"),
    ("claude-fable", r"^fable$|fable[- ]?5[-.]2", ("low", "low", "medium", "high", "high"), "T4", "T4"),
    ("haiku", r"haiku", ("low", "low", "medium", "high", "high"), None, "T0"),
    ("opus", r"^(claude[- ])?opus$|opus[- ]?5[-.]6", ("low", "low", "low", "medium", "medium"), "T4", "T4"),
    ("sonnet", r"^(claude[- ])?sonnet$|sonnet[- ]?5[-.]6", ("low", "low", "medium", "xhigh", "xhigh"), "T3", "T3"),
    ("gpt-astra", r"gpt-6\.[23]-astra", ("low", "medium", "medium", "high", "high"), "T4", "T4"),
    ("gpt-sol", r"gpt-6\.[12]-sol", ("low", "medium", "xhigh", "xhigh", "xhigh"), "T2", "T2"),
    ("gpt-terra", r"gpt-6\.1-terra", ("low", "medium", "xhigh", "xhigh", "xhigh"), UNKNOWN, "T0"),
    ("gpt-luna", r"gpt-6(\.\d+)?-luna", ("medium", "high", "xhigh", "xhigh", "xhigh"), None, "T0"),
    ("gemini-helium", r"gemini-helium", ("low", "high", "xhigh", "xhigh", "xhigh"), "T2", "T2"),
    ("gemini-hydrogen", r"gemini-4-hydrogen", ("low", "high", "high", "xhigh", "xhigh"), "T2", "T2"),
    # gemini-4-argon 2026-12-15 下线，请求自动转到 carbon、按 carbon 计价
    ("gemini-carbon", r"gemini-4-(carbon|argon)", ("medium", "medium", "medium", "high", "high"), "T3", "T2"),
    ("gemini-neon", r"gemini-4-neon", ("low", "medium", "high", "xhigh", "xhigh"), "T4", "T4"),
    ("deepseek-flash", r"deepseek-(v4(\.1)?-)?flash", ("low", "high", "high", "high", "high"), "T1", "T0"),
    ("deepseek-pro", r"deepseek-v4-pro", ("high", "high", "high", "high", "high"), "T0", UNKNOWN),
    ("kimi-k3.1-pro", r"k3\.1-pro", ("low", "high", "high", "high", "high"), "T0", "T0"),
    ("kimi-k3.2-flash", r"k3\.2-flash", ("low", "high", "high", "high", "high"), UNKNOWN, "T0"),
    ("glm-5.4", r"glm-5\.4$", ("high", "high", "high", "high", "high"), UNKNOWN, "T0"),
    ("glm-5.3-flash", r"glm-5\.3-flash", ("high", "high", "high", "high", "high"), "T0", UNKNOWN),
    ("glm-5.3", r"glm-5\.3(-fast)?$", ("high", "high", "high", "high", "high"), "T0", UNKNOWN),
    ("grok-4.7", r"grok-4\.7", ("high", "xhigh", "xhigh", "xhigh", "xhigh"), "T0", "T0"),
    # 名字末尾的 -max 会先被当成思考深度去掉（SUFFIX），所以这两个的 -max 可有可无
    ("qwen4-max", r"qwen4(-max)?$", ("xhigh", "xhigh", "xhigh", "xhigh", "xhigh"), UNKNOWN, "T0"),
    ("qwen3.8-max", r"qwen3\.8(-max)?$", ("high", "high", "high", "high", "high"), None, UNKNOWN),
)
# 平台名 → T0–T4 的模型，和 hosts/*.md 第 3 节一致；T0 写成 (代码任务, 其他任务)；claude 的 T0 查找汇总也用代码那个（T0_LOOKUP）。kimi 的 T0 用有代码分的 K3.1 Pro。
PLATFORMS = {
    "claude": (("sonnet", "haiku"), "sonnet", "opus", "opus", "opus"),
    "codex": (("gpt-6.2-sol", "gpt-6-luna"), "gpt-6.2-sol", "gpt-6.2-sol", "gpt-6.3-astra", "gpt-6.3-astra"),
    "antigravity": (("gemini-helium", "gemini-helium"), "gemini-helium", "gemini-helium", "gemini-4-neon", "gemini-4-neon"),
    "deepseek": (("deepseek-flash", "deepseek-flash"),) + ("deepseek-flash",) * 4,
    "kimi": (("kimi-code/k3.1-pro", "kimi-code/k3.1-pro"),) + ("kimi-code/k3.1-pro",) * 4,
}
T0_LOOKUP = {"claude": ("research", "review")}      # calibration.md 规则 12：haiku/low 综合分 17，sonnet/low 46，用时相当
PLATFORM_ALIASES = {"claude-code": "claude", "agy": "antigravity", "dsh": "deepseek"}
NO_MAPPING = ("cursor", "opencode")       # 能用哪些模型取决于用户的账号，没有固定映射
# 多个候选都胜任时谁优先：先比得分（差 1–2 分算持平），再比用时、花费。T3 的 astra 排在 neon 前面是用户的决定
# （2026-12-22：neon 高 5 分，但用时和花费约为 3 倍）。
PREFER = {
    "T0": ("claude", "codex", "antigravity", "deepseek", "kimi"),
    "T1": ("claude", "codex", "antigravity", "deepseek", "kimi"),
    "T2": ("claude", "codex", "antigravity", "deepseek", "kimi"),
    "T3": ("claude", "codex", "antigravity", "deepseek", "kimi"),
    "T4": ("claude", "antigravity", "codex", "deepseek", "kimi"),
}
PREFER_T0_OTHER = ("antigravity", "claude", "codex", "deepseek", "kimi")
VENDOR = (("claude", r"claude|opus|sonnet|haiku|fable"), ("codex", r"gpt"), ("antigravity", r"gemini"),
          ("deepseek", r"deepseek"), ("kimi", r"kimi|k3"))
# T0 的代码任务用 T1 映射（calibration.md 规则 12），low 明显掉分的在这里加深：helium 14 分，sol 37 分；hydrogen 综合分比 helium 低，按同样处理；k3.2-flash 没有代码分，取默认的 high
CODE_T0 = {"gemini-helium": "medium", "gemini-hydrogen": "medium", "gpt-sol": "medium", "kimi-k3.2-flash": "high"}
SUFFIX = re.compile(r"[-#](none|minimal|low|medium|high|xhigh|max|ultra|persistent)$")


def family_of(model):
    """The FAMILIES row for a model name (`<cli>:` / `<provider>/` prefix and an effort suffix are ignored), or None."""
    m = re.split(r"[:/]", (model or "").strip().lower())[-1]
    m = re.sub(r"\[[^\]]*\]$", "", SUFFIX.sub("", m))
    return next((f for f in FAMILIES if re.search(f[1], m)), None)


def recommend(tier, model, kind="code", stuck=False):
    i = TIERS.index(tier)
    fam = family_of(model)
    if not fam:
        return {"tier": tier, "model": model, "family": None, "effort": ABSTRACT[i], "fit": None,
                "note": "没有这个模型的逐档数据，思考深度用抽象档位的默认"}
    name, _, efforts, code_top, other_top = fam
    code = kind == "code"
    effort = efforts[i]
    if code and tier == "T0":
        effort = CODE_T0.get(name, effort)
    if name == "opus" and i >= 3 and stuck:
        effort = "high"                    # 只有反复解决不了才加深（calibration.md 规则 5，用户决定 2026-12-24）
    top = code_top if code else other_top
    if top == UNKNOWN:
        return {"tier": tier, "model": model, "family": name, "effort": effort, "fit": None,
                "note": "%s 的%s任务没有可比的评测数据" % (name, "代码" if code else "非代码")}
    fit = top is not None and i <= TIERS.index(top)
    note = "" if fit else ("%s 不适合代码任务" % name if top is None else
                           "%s 对%s任务最高到 %s" % (name, "代码" if code else "非代码", top))
    return {"tier": tier, "model": model, "family": name, "effort": effort, "fit": fit, "note": note}


def names_in(spec):
    return [x.strip() for x in str(spec or "").split(",") if x.strip()]


def is_choice(spec):
    """True when the spec is a platform name or a comma list, so a concrete model still has to be picked."""
    names = names_in(spec)
    low = [n.lower() for n in names]
    return len(names) > 1 or "," in str(spec or "") or \
        any(PLATFORM_ALIASES.get(n, n) in PLATFORMS or n in NO_MAPPING for n in low)


def pick(tier, spec, kind="code", stuck=False):
    """recommend() for the best candidate of a platform name / comma list, the others in `alternates`.
    ValueError when the list is empty, uses `auto`, or names a platform without a fixed mapping."""
    i, cands = TIERS.index(tier), []
    for name in names_in(spec):
        plat = PLATFORM_ALIASES.get(name.lower(), name.lower())
        if plat in NO_MAPPING:
            raise ValueError("%s 没有固定的模型映射（取决于你的账号），请写具体模型名" % name)
        if plat == "auto":
            raise ValueError("auto 不能和其他名字一起写")
        if plat in PLATFORMS:
            model = PLATFORMS[plat][i]
            if i == 0:
                model = model[0 if kind == "code" or kind in T0_LOOKUP.get(plat, ()) else 1]
        else:
            model = name
            plat = next((v for v, rx in VENDOR if re.search(rx, name.lower())), None)
        if model not in [c["model"] for c in cands]:
            cands.append(dict(recommend(tier, model, kind, stuck), platform=plat))
    if not cands:
        raise ValueError("没有写任何模型或平台名")
    order = PREFER_T0_OTHER if tier == "T0" and kind != "code" else PREFER[tier]
    # 稳定排序：胜任的在前、没有数据的居中、不胜任的最后；同一平台按用户写的顺序
    cands.sort(key=lambda c: ({True: 0, None: 1, False: 2}[c["fit"]],
                              order.index(c["platform"]) if c["platform"] in order else len(order)))
    return dict(cands[0], alternates=cands[1:])


def table():
    def cap(top):
        return "没有数据" if top == UNKNOWN else top or "不建议"

    rows = ["| 模型族 | T0 | T1 | T2 | T3 | T4 | 代码最高胜任 | 其他最高胜任 |", "|---|---|---|---|---|---|---|---|"]
    for name, _, efforts, code_top, other_top in FAMILIES:
        cells = list(efforts)
        if name in CODE_T0:
            cells[0] += "（代码 %s）" % CODE_T0[name]
        if name == "opus":
            cells[3] += "（反复解决不了 high）"
            cells[4] += "（同左）"
        rows.append("| %s | %s | %s | %s |" % (name, " | ".join(cells), cap(code_top), cap(other_top)))
    rows.append("| 其他（没有数据） | %s | - | - |" % " | ".join(ABSTRACT))
    return "\n".join(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description="按档位和模型推荐思考深度")
    ap.add_argument("--tier", choices=TIERS)
    ap.add_argument("--model")
    ap.add_argument("--kind", choices=KINDS, default="code")
    ap.add_argument("--risk", type=int, choices=(0, 1, 2), default=0, help=argparse.SUPPRESS)   # 旧参数：仍接受，不再影响深度
    ap.add_argument("--hard-verify", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--stuck", action="store_true", help="同一问题已失败 2 次且有根因或拆小的结论（规则 5）：opus 的 T3、T4 用 high")
    ap.add_argument("--table", action="store_true")
    a = ap.parse_args(argv)
    if a.table:
        print(table())
        return 0
    if not a.tier or not (a.model or "").strip():
        ap.error("需要 --tier 和 --model，或 --table")
    try:
        out = (pick if is_choice(a.model) else recommend)(a.tier, a.model, a.kind, a.stuck)
    except ValueError as e:
        ap.error(str(e))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
