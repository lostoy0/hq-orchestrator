#!/usr/bin/env python3
"""按“档位 + 指定的模型”给出思考深度，并判断这个模型够不够这一档。只用标准库。

同名思考深度在不同模型上能力差很多（代码评测里 low：Opus 5.6 为 57 分，GPT-6.3 Astra 为 34 分），所以凡是要给任务
指定或推荐模型和思考深度的地方（/hq --pack、--fed、--assist、派发、审核、交接）都查这张表，不直接套用抽象档位的深度。

  tier_effort.py --tier T2 --model gpt-6.2-sol [--kind code|docs|research|review|config] [--risk 0|1|2] [--hard-verify]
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
    ("opus", r"^(claude[- ])?opus$|opus[- ]?5[-.]6", ("low", "low", "low", "medium", "high"), "T4", "T4"),
    ("sonnet", r"^(claude[- ])?sonnet$|sonnet[- ]?5[-.]6", ("low", "low", "medium", "xhigh", "xhigh"), "T3", "T3"),
    ("gpt-astra", r"gpt-6\.[23]-astra", ("low", "medium", "medium", "high", "high"), "T4", "T4"),
    ("gpt-sol", r"gpt-6\.[12]-sol", ("low", "medium", "xhigh", "xhigh", "xhigh"), "T2", "T2"),
    ("gpt-terra", r"gpt-6\.1-terra", ("low", "medium", "xhigh", "xhigh", "xhigh"), UNKNOWN, UNKNOWN),
    ("gpt-luna", r"gpt-6(\.\d+)?-luna", ("medium", "high", "xhigh", "xhigh", "xhigh"), None, "T0"),
    ("gemini-helium", r"gemini-helium", ("low", "high", "xhigh", "xhigh", "xhigh"), "T2", "T2"),
    ("gemini-hydrogen", r"gemini-4-hydrogen", ("low", "high", "high", "xhigh", "xhigh"), "T2", "T2"),
    ("gemini-carbon", r"gemini-4-carbon", ("medium", "medium", "medium", "high", "high"), "T3", "T2"),
    ("gemini-argon", r"gemini-4-argon", ("high", "high", "high", "high", "high"), "T1", UNKNOWN),
    ("gemini-neon", r"gemini-4-neon", ("low", "medium", "high", "xhigh", "xhigh"), "T4", "T4"),
    ("deepseek-flash", r"deepseek-(v4(\.1)?-)?flash", ("low", "high", "high", "high", "high"), "T1", "T0"),
    ("deepseek-pro", r"deepseek-v4-pro", ("high", "high", "high", "high", "high"), "T0", UNKNOWN),
    ("kimi-k3.1-pro", r"k3\.1-pro", ("low", "high", "high", "high", "high"), "T0", "T0"),
    ("glm-5.3-flash", r"glm-5\.3-flash", ("high", "high", "high", "high", "high"), "T0", "T0"),
    ("glm-5.3", r"glm-5\.3(-fast)?$", ("high", "high", "high", "high", "high"), "T0", UNKNOWN),
    ("grok-4.7", r"grok-4\.7", ("high", "xhigh", "xhigh", "xhigh", "xhigh"), "T0", UNKNOWN),
    ("qwen3.8-max", r"qwen3\.8-max", ("high", "high", "high", "high", "high"), None, UNKNOWN),
)
CODE_T0 = {"gemini-helium": "medium", "gemini-hydrogen": "medium"}      # helium low 的代码分只有 14；hydrogen 综合分更低，按同样处理
SUFFIX = re.compile(r"[-#](none|minimal|low|medium|high|xhigh|max|ultra|persistent)$")


def family_of(model):
    """The FAMILIES row for a model name (`<cli>:` / `<provider>/` prefix and an effort suffix are ignored), or None."""
    m = re.split(r"[:/]", (model or "").strip().lower())[-1]
    m = re.sub(r"\[[^\]]*\]$", "", SUFFIX.sub("", m))
    return next((f for f in FAMILIES if re.search(f[1], m)), None)


def recommend(tier, model, kind="code", risk=0, hard_verify=False):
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
    if name == "opus" and tier == "T3" and (risk == 2 or hard_verify):
        effort = "high"                    # T3 只有高风险或难以自动验证时才加深（calibration.md 规则 9）
    top = code_top if code else other_top
    if top == UNKNOWN:
        return {"tier": tier, "model": model, "family": name, "effort": effort, "fit": None,
                "note": "%s 的%s任务没有可比的评测数据" % (name, "代码" if code else "非代码")}
    fit = top is not None and i <= TIERS.index(top)
    note = "" if fit else ("%s 不适合代码任务" % name if top is None else
                           "%s 对%s任务最高到 %s" % (name, "代码" if code else "非代码", top))
    return {"tier": tier, "model": model, "family": name, "effort": effort, "fit": fit, "note": note}


def table():
    def cap(top):
        return "没有数据" if top == UNKNOWN else top or "不建议"

    rows = ["| 模型族 | T0 | T1 | T2 | T3 | T4 | 代码最高胜任 | 其他最高胜任 |", "|---|---|---|---|---|---|---|---|"]
    for name, _, efforts, code_top, other_top in FAMILIES:
        cells = list(efforts)
        if name in CODE_T0:
            cells[0] += "（代码 %s）" % CODE_T0[name]
        if name == "opus":
            cells[3] += "（风险 2 或难以自动验证 high）"
        rows.append("| %s | %s | %s | %s |" % (name, " | ".join(cells), cap(code_top), cap(other_top)))
    rows.append("| 其他（没有数据） | %s | - | - |" % " | ".join(ABSTRACT))
    return "\n".join(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description="按档位和模型推荐思考深度")
    ap.add_argument("--tier", choices=TIERS)
    ap.add_argument("--model")
    ap.add_argument("--kind", choices=KINDS, default="code")
    ap.add_argument("--risk", type=int, choices=(0, 1, 2), default=0, help="5 维打分里的风险分")
    ap.add_argument("--hard-verify", action="store_true", help="验证难度 2 分：难以自动验证")
    ap.add_argument("--table", action="store_true")
    a = ap.parse_args(argv)
    if a.table:
        print(table())
        return 0
    if not a.tier or not (a.model or "").strip():
        ap.error("需要 --tier 和 --model，或 --table")
    print(json.dumps(recommend(a.tier, a.model, a.kind, a.risk, a.hard_verify), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
