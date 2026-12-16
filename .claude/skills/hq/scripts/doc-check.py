#!/usr/bin/env python3
"""Mechanical checks for stage documents. Read-only.

  doc-check.py prd <prd.md>            requirements doc written by /hq-prd
  doc-check.py research <report.md>    competitor research written by /hq-research
  doc-check.py arch <architecture.md> [--detailed <detailed-design.md>] [--prd <prd.md>]
                                       architecture written by /hq-arch (ADRs read from adr/ next to it)
  doc-check.py launch <checklist.md> [--backlog <backlog.json>] [--prd <prd.md>]
                                       launch readiness checklist written by /hq-launch; with --backlog / --prd the
                                       rows about planned tasks and P0 requirements are checked against them

Exit codes: 0 no errors (warnings allowed), 1 errors found, 2 bad arguments / unreadable file.
Formats: skills/hq-prd/template.md, skills/hq-research/template.md, skills/hq-arch/template-*.md, skills/hq-launch/template-checklist.md
"""
import argparse
import json
import re
import sys

# 上线必需项（skills/hq-prd/template.md 第 8 节的行；两处保持一致，tests/test_doc_check.py 会核对）
LAUNCH_ITEMS = ["注册", "登录", "找回密码", "退出登录", "注销账号", "个人资料", "设置", "消息通知",
                "意见反馈", "帮助与客服", "隐私政策", "用户协议", "新手引导", "空状态", "错误与网络异常",
                "搜索", "数据导出", "支付与退款", "管理后台", "内容审核", "版本更新", "多语言",
                "数据看板", "备份与恢复"]
UI_STATES = ["空", "加载", "错误", "无权限", "首次使用"]
NFR_KINDS = {"性能", "可用性", "安全", "隐私", "兼容", "可访问性", "国际化", "合规", "可观测"}
PRIO = {"P0", "P1", "P2"}
PRD_SECTIONS = ["概述", "范围", "用户旅程", "功能需求", "非功能需求", "商业化", "数据与埋点",
                "上线必需项", "风险", "假设与待确认", "需求索引"]
RESEARCH_SECTIONS = ["结论摘要", "调研范围", "竞品概览", "竞品详情", "对比矩阵", "定价", "用户痛点",
                     "机会点", "对需求的建议", "假设与待确认", "来源"]
COMP_TYPES = {"直接", "间接", "替代"}
COMP_DEPTH = {"深挖", "简析"}
MIN_CITES = {"深挖": 5, "简析": 2}
OFFLINE_BANNER = "未联网"
# search engine result pages: a search snippet is not a source (stages/common.md section 7)
SEARCH_HOST_RE = re.compile(r"(^|\.)(google|bing|baidu|sogou|so|sm|yandex|duckduckgo|yahoo|naver|ecosia|startpage|brave|360)\.[a-z.]+$", re.I)
SEARCH_QUERY_RE = re.compile(r"(^|&)(q|wd|word|query|p|text|keyword|search_query)=", re.I)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CITE_RE = re.compile(r"\[(S\d+)\]")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
# Template placeholders such as <功能名>: the templates are Chinese, so a placeholder has a CJK character inside;
# it does not follow a letter or digit (List<Item>, Promise<订单>), does not start with a space, a digit, `!` or `/`
# (`< 1.5s，成功率 >`, `<200ms 且 >`, comments, closing tags) and is not an HTML tag with attributes
# (<input placeholder="邮箱">). Code blocks and inline code are never searched.
PLACEHOLDER_RE = re.compile(r"(?<![A-Za-z0-9_])<(?![\s\d!/])([^<>\n/]{1,40})>")
CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
HTML_TAG_RE = re.compile(r"^[A-Za-z][\w-]*(\s+[\w:-]+(\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s\"'=]+))?)+\s*$")
ELLIPSIS_LINE_RE = re.compile(r"^[ \t]*(?:[-*+][ \t]*|\d+[.、)][ \t]*)?(?:…+|\.{3,})[ \t]*$", re.M)
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
# a reason that says nothing: "不适用（无）", "不做：-", na: {"empty": "无"}
VAGUE_REASON_RE = re.compile(r"^(无|没有|略|不适用|不需要|无需|暂无|暂不|同上|待定|待补|n/?a|na|none|nil|tbd|todo|-+|—+|…+|\.+)$", re.I)
FIELD_RE = re.compile(r"^- ([^：:\s][^：:]{0,15})[：:]\s*(.*)$")


def split_frontmatter(text):
    meta = {}
    if not text.startswith("---\n"):
        return meta, text, False
    end = text.find("\n---", 4)
    if end < 0:
        return meta, text, False
    for line in text[4:end].splitlines():
        line = line.split("#", 1)[0].rstrip()
        if ":" not in line:
            continue
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip()
    return meta, text[end + 4:].lstrip("\n"), True


def fence_ranges(text):
    """[(start, end)] character ranges of fenced code blocks (``` or ~~~, closed by the same character at least as
    long; an unclosed fence runs to the end)."""
    out, pos, open_ = [], 0, None
    for line in text.splitlines(keepends=True):
        m = FENCE_RE.match(line.rstrip("\n"))
        if open_ is None:
            if m and not (m.group(1)[0] == "`" and "`" in m.group(2)):
                open_ = (pos, m.group(1)[0], len(m.group(1)))
        elif m and m.group(1)[0] == open_[1] and len(m.group(1)) >= open_[2] and not m.group(2).strip():
            out.append((open_[0], pos + len(line)))
            open_ = None
        pos += len(line)
    if open_ is not None:
        out.append((open_[0], len(text)))
    return out


def strip_code(text):
    """The text with fenced code blocks and inline code blanked out (same length, newlines kept)."""
    blank_ = lambda s: re.sub(r"[^\n]", " ", s)
    for a, b in reversed(fence_ranges(text)):
        text = text[:a] + blank_(text[a:b]) + text[b:]
    return INLINE_CODE_RE.sub(lambda m: blank_(m.group(0)), text)


def find_placeholders(text):
    """Template placeholders left in the text: <中文说明> and a line that is only "…"."""
    t = strip_code(text)
    out = [m.group(0) for m in PLACEHOLDER_RE.finditer(t)
           if CJK_RE.search(m.group(1)) and not HTML_TAG_RE.match(m.group(1))]
    if ELLIPSIS_LINE_RE.search(t):
        out.append("…")
    return out


def reason_ok(text):
    """A real reason, not 无 / - / 略 (punctuation and brackets around it do not count)."""
    r = re.sub(r"^[\s（(：:，,、/／;；\-—]+|[\s）)。.!！，,;；]+$", "", text or "")
    return len(r) >= 2 and not VAGUE_REASON_RE.match(r)


def na_reason(rest):
    """The reason written right after “不适用”: “（原因）” or “：原因”; '' when there is none."""
    rest = rest.lstrip()
    m = re.match(r"^[（(]([^）)]*)[）)]", rest) or re.match(r"^[：:]\s*([^/／；;]*)", rest)
    return m.group(1).strip() if m else ""


def ui_not_applicable(states):
    """True when a feature's 界面状态 says the whole feature has no UI and gives a reason: “不适用（原因）”."""
    s = (states or "").strip()
    return s.startswith("不适用") and reason_ok(na_reason(s[3:]))


def headings(body):
    """[(level, title, start, end)] — end is where the next heading of the same or higher level starts.
    Lines inside fenced code blocks are not headings (a `# comment` in a bash block must not cut the section)."""
    fences = fence_ranges(body)
    hs = [(len(m.group(1)), m.group(2).strip(), m.start()) for m in re.finditer(r"^(#{1,6})\s+(.+?)\s*$", body, re.M)
          if not any(a <= m.start() < b for a, b in fences)]
    out = []
    for i, (lv, t, st) in enumerate(hs):
        end = len(body)
        for lv2, _, st2 in hs[i + 1:]:
            if lv2 <= lv:
                end = st2
                break
        out.append((lv, t, st, end))
    return out


def section(body, hs, keyword, level=2):
    for lv, t, st, end in hs:
        if lv == level and keyword in t:
            return body[st:end]
    return None


def fields(block):
    """Top-level '- 字段：值' lines; indented lines and numbered items below a field belong to it."""
    out, cur = {}, None
    for line in block.splitlines()[1:]:
        m = FIELD_RE.match(line)
        if m:
            cur = m.group(1).strip()
            out[cur] = [m.group(2).strip()]
        elif cur and line.strip() and (line.startswith((" ", "\t")) or re.match(r"^\d+[.、)]", line.strip())):
            out[cur].append(line.strip())
        elif line.startswith("#"):
            cur = None
    return out


def items(lines):
    """Numbered or bulleted sub-items under a field (the field's own line excluded)."""
    return [x for x in lines[1:] if re.match(r"^(\d+[.、)]|[-*])\s*\S", x)]


def table_rows(block):
    rows = []
    for line in block.splitlines():
        line = line.strip()
        if not line.startswith("|") or re.match(r"^\|[\s:|-]+\|?$", line):
            continue
        rows.append([c.strip() for c in line.strip("|").split("|")])
    return rows[1:] if rows else []  # drop header


def blank(v):
    return not v or v.strip() in ("", "…", "...", "-", "<", "无")


def check_common(meta, has_fm, stage, E, W):
    if not has_fm:
        E("元数据", "文件开头缺少 --- 元数据块")
        return
    if meta.get("hq_stage") != stage:
        E("元数据", "hq_stage 必须是 %s" % stage)
    if not str(meta.get("version", "")).isdigit():
        E("元数据", "version 必须是整数")
    if meta.get("status") not in ("draft", "reviewed", "approved"):
        E("元数据", "status 必须是 draft/reviewed/approved")
    if not DATE_RE.match(meta.get("updated", "")):
        E("元数据", "updated 必须是 YYYY-MM-DD")
    if "based_on" not in meta:
        E("元数据", "缺 based_on（没有上游写 []）")


def placeholder_errors(body, hs, E, skip=()):
    """Template placeholders anywhere in the body, reported per level-2 section (before the first one: 标题).
    skip: (start, end) ranges already checked elsewhere (e.g. requirement blocks with their own message)."""
    for a, b in skip:
        body = body[:a] + re.sub(r"[^\n]", " ", body[a:b]) + body[b:]
    cuts = [(0, "标题")] + [(st, re.sub(r"^\d+(\.\d+)*[.、)]?\s*", "", t)) for lv, t, st, _ in hs if lv == 2]
    for i, (st, name) in enumerate(cuts):
        end = cuts[i + 1][0] if i + 1 < len(cuts) else len(body)
        ph = find_placeholders(body[st:end])
        if ph:
            E(name, "还有占位符：%s（模板没填完；确实是正文的写法用反引号括起来）" % "、".join(sorted(set(ph))[:3]))


def open_decisions(body, hs):
    s = section(body, hs, "假设与待确认") or ""
    return sorted(set(re.findall(r"\bD-\d{2,}\b", s)))


def check_prd(text):
    errs, warns = [], []
    E = lambda w, m: errs.append("%s: %s" % (w, m))
    W = lambda w, m: warns.append("%s: %s" % (w, m))
    meta, body, has_fm = split_frontmatter(text)
    body = COMMENT_RE.sub("", body)
    check_common(meta, has_fm, "prd", E, W)
    hs = headings(body)
    for k in PRD_SECTIONS:
        if section(body, hs, k) is None:
            E("章节", "缺少二级标题“%s”" % k)

    feats, nfrs, req_blocks = {}, {}, []
    for lv, t, st, end in hs:
        m = re.match(r"^(F|NFR)-(\d{3,})\b\s*(.*)$", t)
        if lv != 3 or not m:
            continue
        rid, name = "%s-%s" % (m.group(1), m.group(2)), m.group(3).strip()
        w = rid
        target = feats if m.group(1) == "F" else nfrs
        if rid in feats or rid in nfrs:
            E(w, "编号重复"); continue
        f = fields(body[st:end])
        target[rid] = f
        req_blocks.append((st, end))
        if blank(name) or find_placeholders(name):
            E(w, "标题缺少名称")
        ph = find_placeholders(body[st:end].split("\n", 1)[-1])
        if ph:
            E(w, "还有占位符：%s" % "、".join(sorted(set(ph))[:3]))
        prio = (f.get("优先级") or [""])[0]
        if prio not in PRIO:
            E(w, "优先级必须是 P0/P1/P2")
        if not items(f.get("验收标准", [])):
            E(w, "验收标准至少 1 条（写成编号列表）")
        if m.group(1) == "F":
            story = (f.get("用户故事") or [""])[0]
            if blank(story) or find_placeholders(story):
                E(w, "缺用户故事")
            elif not ("作为" in story and "我想" in story and "以便" in story):
                W(w, "用户故事建议写成“作为…，我想…，以便…”")
            st_ = " ".join(f.get("界面状态", []))
            if not st_:
                E(w, "缺界面状态（空、加载、错误、无权限、首次使用；不适用的写“不适用（原因）”）")
            elif st_.startswith("不适用"):
                if not ui_not_applicable(st_):
                    E(w, "界面状态写了“不适用”，没写原因（或原因只是“无”“-”）：写成“不适用（原因）”，例如“不适用（后台定时任务，没有界面）”")
            else:
                miss = [s for s in UI_STATES if not re.search(r"(^|[/／\s；;])" + s + r"[：:]", st_)]
                if miss:
                    E(w, "界面状态缺少：%s" % "、".join(miss))
                if "…" in st_:
                    E(w, "界面状态还有占位符“…”")
                bare = [m for m in re.finditer(r"不适用", st_) if not reason_ok(na_reason(st_[m.end():]))]
                if bare:
                    E(w, "界面状态里的“不适用”要写原因：写成“无权限：不适用（原因）”，原因不能只是“无”“-”")
            if blank((f.get("埋点") or [""])[0]):
                W(w, "没写埋点")
        else:
            kind = (f.get("类别") or [""])[0]
            if kind not in NFR_KINDS:
                E(w, "类别必须是 %s 之一" % "/".join(sorted(NFR_KINDS)))
            if blank((f.get("要求") or [""])[0]):
                E(w, "缺要求")
    if not feats:
        E("功能需求", "没有任何 F-xxx 功能（三级标题“### F-001 名称”）")
    if not nfrs:
        E("非功能需求", "没有任何 NFR-xxx（三级标题“### NFR-001 名称”）")
    p0 = [k for k, f in feats.items() if (f.get("优先级") or [""])[0] == "P0"]
    if feats and not p0:
        E("功能需求", "没有 P0 功能")
    if feats and len(p0) / len(feats) > 0.6 and len(feats) >= 5:
        W("功能需求", "P0 占 %d/%d，首版范围可能偏大" % (len(p0), len(feats)))
    kinds = {(f.get("类别") or [""])[0] for f in nfrs.values()}
    for k in ("性能", "安全", "隐私"):
        if nfrs and k not in kinds:
            W("非功能需求", "没有“%s”类的非功能需求" % k)

    # 需求索引
    idx = section(body, hs, "需求索引")
    if idx is not None:
        rows = {r[0]: r for r in table_rows(idx) if r and re.match(r"^(F|NFR)-\d{3,}$", r[0])}
        allids = dict(feats, **nfrs)
        for rid in sorted(set(allids) - set(rows)):
            E("需求索引", "缺少 %s" % rid)
        for rid in sorted(set(rows) - set(allids)):
            E("需求索引", "%s 在正文里不存在" % rid)
        for rid in sorted(set(rows) & set(allids)):
            r = rows[rid]
            pr = (allids[rid].get("优先级") or [""])[0]
            if len(r) >= 3 and r[2] != pr:
                E("需求索引", "%s 的优先级 %s 和正文 %s 不一致" % (rid, r[2], pr))
            if len(r) < 4 or blank(r[3]):
                W("需求索引", "%s 没写建议版本" % rid)

    # 上线必需项
    lc = section(body, hs, "上线必需项")
    if lc is not None:
        rows = {r[0]: r for r in table_rows(lc) if r}
        for it in LAUNCH_ITEMS:
            r = rows.get(it)
            if not r:
                E("上线必需项", "缺少“%s”这一行" % it); continue
            v = r[1] if len(r) > 1 else ""
            if v.startswith("包含"):
                ref = " ".join(r[1:])
                if not re.search(r"\b(F|NFR)-\d{3,}\b", ref):
                    E("上线必需项", "“%s”写了包含，但没写对应需求编号" % it)
            elif re.match(r"^(不做|不适用)[：:]\s*\S", v):
                if not reason_ok(re.split(r"[：:]", v, maxsplit=1)[1]):
                    E("上线必需项", "“%s”写了“%s”，原因不能只是“无”“-”：写清为什么不做或不适用" % (it, v))
            else:
                E("上线必需项", "“%s”的结论要写“包含（编号）”“不做：原因”或“不适用：原因”" % it)

    placeholder_errors(body, hs, E, req_blocks)  # outside the requirement blocks, which were checked above
    ds = open_decisions(body, hs)
    if ds and meta.get("status") == "approved":
        E("元数据", "还有待决定事项 %s，status 不能是 approved" % ", ".join(ds))
    summary = {"features": len(feats), "p0": len(p0), "nfrs": len(nfrs), "open_decisions": ds}
    return errs, warns, summary


def search_page(url):
    """The search engine's host when the URL is a search results page, else None."""
    m = re.match(r"^https?://([^/?#:]+)[^?#]*\??([^#]*)", url or "", re.I)
    if m and SEARCH_HOST_RE.search(m.group(1)) and SEARCH_QUERY_RE.search(m.group(2)):
        return m.group(1).lower()
    return None


def norm_url(url):
    m = re.match(r"^(https?)://([^/?#]+)([^#]*)", url.strip(), re.I)
    if not m:
        return url.strip()
    rest = m.group(3).rstrip("/") or ""
    return "%s://%s%s" % (m.group(1).lower(), m.group(2).lower(), rest)


def check_research(text):
    errs, warns = [], []
    E = lambda w, m: errs.append("%s: %s" % (w, m))
    W = lambda w, m: warns.append("%s: %s" % (w, m))
    meta, body, has_fm = split_frontmatter(text)
    body = COMMENT_RE.sub("", body)
    check_common(meta, has_fm, "research", E, W)
    mode = meta.get("mode")
    if mode not in ("online", "offline"):
        E("元数据", "mode 必须是 online 或 offline")
    try:
        target = int(meta.get("competitors_target", ""))
        deep_target = int(meta.get("deep_target", ""))
    except ValueError:
        E("元数据", "competitors_target、deep_target 必须是整数")
        target = deep_target = None
    if mode == "offline" and OFFLINE_BANNER not in body.split("\n## ", 1)[0]:
        E("离线说明", "mode: offline 时，正文开头必须保留“本报告未联网…”的说明")
    if mode == "offline":  # always said, however clean the rest is: nothing in an offline report was checked
        W("离线说明", "mode: offline：报告未联网，来源和数字都没有核实，结论一律按“未核实”对待；只有用户明确同意降级时"
                   "才能作为需求等下游阶段的依据（在“调研范围”写明），联网后要重跑")
    hs = headings(body)
    for k in RESEARCH_SECTIONS:
        if section(body, hs, k) is None:
            E("章节", "缺少二级标题“%s”" % k)

    # sources
    src = section(body, hs, "来源") or ""
    sources, urls = {}, {}
    for r in table_rows(src):
        if not r or not re.match(r"^S\d+$", r[0]):
            continue
        sid = r[0]
        if sid in sources:
            E("来源", "%s 重复" % sid); continue
        sources[sid] = r
        if len(r) < 4 or not re.match(r"^https?://\S+\.\S+", r[2]):
            E("来源", "%s 的链接必须是 http(s) 地址" % sid)
        elif search_page(r[2]):
            E("来源", "%s 是搜索结果页（%s），不算来源：打开搜到的原始页面，链接写原文地址" % (sid, search_page(r[2])))
        else:
            first = urls.setdefault(norm_url(r[2]), sid)
            if first != sid:
                W("来源", "%s 和 %s 是同一个链接，算一个来源" % (sid, first))
        if len(r) < 4 or not DATE_RE.match(r[3]):
            E("来源", "%s 的访问日期必须是 YYYY-MM-DD" % sid)
    body_wo_src = body.replace(src, "") if src else body
    cited = set(CITE_RE.findall(body_wo_src))
    for sid in sorted(cited - set(sources), key=lambda x: int(x[1:])):
        E("来源", "引用了 [%s]，但来源表里没有" % sid)
    for sid in sorted(set(sources) - cited, key=lambda x: int(x[1:])):
        W("来源", "%s 没有被引用" % sid)

    # competitors
    comps = {}
    for lv, t, st, end in hs:
        m = re.match(r"^(C-\d{2,})\b\s*(.*)$", t)
        if lv != 3 or not m:
            continue
        cid = m.group(1)
        if cid in comps:
            E(cid, "编号重复"); continue
        blk = body[st:end]
        f = fields(blk)
        comps[cid] = f
        if blank(m.group(2)) or find_placeholders(m.group(2)):
            E(cid, "标题缺少名称")
        typ, dep = (f.get("类型") or [""])[0], (f.get("深度") or [""])[0]
        if typ not in COMP_TYPES:
            E(cid, "类型必须是 直接/间接/替代")
        if dep not in COMP_DEPTH:
            E(cid, "深度必须是 深挖/简析")
        if mode == "online" and dep in MIN_CITES:
            # different pages, not different ids: a search results page or the same link under another id adds nothing
            ids = set(CITE_RE.findall(blk))
            n = len({norm_url(sources[s][2]) for s in ids if s in sources and len(sources[s]) >= 4
                     and re.match(r"^https?://", sources[s][2]) and not search_page(sources[s][2])})
            if n < MIN_CITES[dep]:
                E(cid, "%s的竞品至少引用 %d 个不同来源，现在 %d 个%s" % (
                    dep, MIN_CITES[dep], n, "（搜索结果页、重复链接、来源表里没有的编号不算）" if n < len(ids) else ""))
    deep = [c for c, f in comps.items() if (f.get("深度") or [""])[0] == "深挖"]
    if not comps:
        E("竞品详情", "没有任何竞品（三级标题“### C-01 名称”）")
    elif target is not None:
        if len(comps) < target:
            W("竞品详情", "竞品 %d 家，少于目标 %d 家；请在“调研范围”说明原因" % (len(comps), target))
        if len(deep) < deep_target:
            W("竞品详情", "深挖 %d 家，少于目标 %d 家" % (len(deep), deep_target))
    ov = section(body, hs, "竞品概览")
    if ov is not None:
        ids = {r[0] for r in table_rows(ov) if r and re.match(r"^C-\d{2,}$", r[0])}
        for c in sorted(set(comps) - ids):
            E("竞品概览", "缺少 %s" % c)
        for c in sorted(ids - set(comps)):
            E("竞品概览", "%s 在竞品详情里不存在" % c)
    sug = section(body, hs, "对需求的建议")
    if sug is not None and len([l for l in sug.splitlines()[1:] if l.strip()]) == 0:
        E("对需求的建议", "不能为空")
    if mode == "online" and OFFLINE_BANNER in body.split("\n## ", 1)[0]:
        W("离线说明", "mode: online，却保留了“未联网”说明，确认后删掉")
    placeholder_errors(body, hs, E)
    summary = {"competitors": len(comps), "deep": len(deep), "sources": len(sources), "mode": mode,
               "unverified": mode != "online", "open_decisions": open_decisions(body, hs)}
    return errs, warns, summary


ARCH_SECTIONS = ["概述与约束", "系统上下文", "容器视图", "模块", "数据架构", "关键流程", "部署与环境",
                 "非功能设计", "需求映射", "技术选型", "风险与待验证", "假设与待确认"]
# 章节 -> 允许的 Mermaid 图类型（skills/hq-arch/diagram-style.md）
ARCH_DIAGRAMS = {"系统上下文": ("flowchart", "graph", "C4Context"), "容器视图": ("flowchart", "graph", "C4Container"),
                 "数据架构": ("erDiagram", "classDiagram"), "关键流程": ("sequenceDiagram",),
                 "部署与环境": ("flowchart", "graph", "C4Deployment")}
DETAILED_SECTIONS = ["目录结构", "模块详细设计", "接口", "数据模型", "安全", "可观测", "测试策略", "配置"]
ADR_STATUS = ("提议中", "已采纳", "已替代", "已废弃")
MAX_NODES = 20
MERMAID_RE = re.compile(r"```mermaid[ \t]*\n(.*?)```", re.S)
NODE_RE = re.compile(r"(?<![\w-])([A-Za-z_]\w*)\s*(?:\(\[|\[\(|\(\(|\[\[|\[|\(|\{)")
EDGE_RE = re.compile(r"(?:-->|-\.->|==>)(\|[^|]*\|)?")
# a module named in 依赖, optionally followed by a bracket; “存量” in the bracket marks a dependency that already
# exists in the code: a cycle made only of such edges is old (warning), a cycle with any other edge is new (error)
MOD_DEP_RE = re.compile(r"(M-\d{2,})(?![\w-])\s*(?:[（(]([^）)]*)[）)])?")


def diagram_kind(block):
    for line in block.splitlines():
        line = line.strip()
        if line and not line.startswith("%%"):
            return line.split()[0]
    return ""


def diagram_body_lines(block):
    return [l for l in block.splitlines()[1:] if l.strip() and not l.strip().startswith(("%%", "classDef", "class "))]


def flow_stats(block):
    """(node ids, edges, labeled edges) of a flowchart; quoted labels and subgraph titles are ignored."""
    nodes, edges, labeled = set(), 0, 0
    for line in block.splitlines()[1:]:
        s = line.strip()
        if not s or s.startswith(("%%", "classDef", "class ", "style ", "linkStyle", "end", "direction")):
            continue
        s = re.sub(r'"[^"]*"', '""', s)
        if s.startswith("subgraph"):
            continue
        nodes.update(NODE_RE.findall(s))
        for m in EDGE_RE.finditer(s):
            edges += 1
            labeled += 1 if m.group(1) else 0
        # A -- 文本 --> B 形式的标签
        labeled += len(re.findall(r"--\s*[^->|\s][^>]*?-->", s))
    return nodes, edges, labeled


def prd_requirements(text, live_only=False):
    """{id: priority} for F-/NFR- headings of a /hq-prd document; live_only leaves out headings marked 已废弃."""
    _, body, _ = split_frontmatter(text.replace("\r\n", "\n"))
    body = COMMENT_RE.sub("", body)
    out = {}
    for lv, t, st, end in headings(body):
        m = re.match(r"^((?:F|NFR)-\d{3,})\b", t)
        if lv == 3 and m and not (live_only and re.search(r"已废弃|已作废|deprecated", t, re.I)):
            out[m.group(1)] = (fields(body[st:end]).get("优先级") or [""])[0]
    return out


def module_cycles(mods):
    """[(cycle as a list of module ids, first == last, legacy)] — one example cycle per strongly connected group of
    modules (or self-dependency) in the 依赖 fields. legacy: every edge inside the group is marked “存量”."""
    edges = {}
    for a, f in mods.items():
        for m in MOD_DEP_RE.finditer(" ".join(f.get("依赖", []))):
            if m.group(1) in mods:
                e = (a, m.group(1))
                edges[e] = edges.get(e, True) and "存量" in (m.group(2) or "")
    adj = {a: [b for (x, b) in edges if x == a] for a in mods}
    index, low, stack, on, groups = {}, {}, [], set(), []

    def strong(v):  # Tarjan; module counts are small, recursion is fine
        index[v] = low[v] = len(index)
        stack.append(v)
        on.add(v)
        for w in adj[v]:
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            g = []
            while True:
                w = stack.pop()
                on.discard(w)
                g.append(w)
                if w == v:
                    break
            groups.append(set(g))

    for v in mods:
        if v not in index:
            strong(v)
    out = []
    for g in groups:
        inner = [e for e in edges if e[0] in g and e[1] in g]
        if not inner or (len(g) == 1 and (next(iter(g)),) * 2 not in edges):
            continue
        new = [e for e in inner if not edges[e]]
        a, b = (new or inner)[0]
        path, prev, todo = None, {b: None}, [b]  # shortest way back from b to a inside the group
        while todo and path is None:
            n = todo.pop(0)
            if n == a:
                path = []
                while n is not None:
                    path.append(n)
                    n = prev[n]
                path.reverse()
                break
            for w in adj[n]:
                if w in g and w not in prev:
                    prev[w] = n
                    todo.append(w)
        out.append(([a] + (path or [b]), not new))
    return sorted(out)


def check_adrs(adr_dir, E, W):
    import os
    found = {}
    if not os.path.isdir(adr_dir):
        return found
    for f in sorted(os.listdir(adr_dir)):
        m = re.match(r"^(\d{4})-.+\.md$", f)
        if not m:
            continue
        aid = "ADR-" + m.group(1)
        w = "%s（%s）" % (aid, f)
        with open(os.path.join(adr_dir, f), encoding="utf-8", errors="replace") as fh:
            t = COMMENT_RE.sub("", fh.read())
        found[aid] = f
        if not re.search(r"^#\s+" + aid + r"\b", t, re.M):
            E(w, "标题必须以“# %s”开头" % aid)
        st = re.search(r"^- 状态[：:]\s*(\S+)", t, re.M)
        if not st or not st.group(1).startswith(ADR_STATUS):
            E(w, "状态必须是 %s 之一" % "/".join(ADR_STATUS))
        hs = headings(t)
        for k in ("背景", "选项", "决定", "后果"):
            sec = section(t, hs, k)
            if sec is None:
                E(w, "缺少二级标题“%s”" % k)
            elif not [l for l in sec.splitlines()[1:] if l.strip()]:
                E(w, "“%s”是空的" % k)
        opts = section(t, hs, "选项") or ""
        if len(re.findall(r"^\s*(?:\d+[.、)]|[-*])\s*\S", opts, re.M)) < 2:
            E(w, "选项至少写 2 个")
        ph = find_placeholders(t)
        if ph:
            E(w, "还有占位符：%s" % "、".join(sorted(set(ph))[:3]))
    return found


def check_arch(text, path=None, detailed=None, prd=None):
    import os
    errs, warns = [], []
    E = lambda w, m: errs.append("%s: %s" % (w, m))
    W = lambda w, m: warns.append("%s: %s" % (w, m))
    meta, body, has_fm = split_frontmatter(text)
    body = COMMENT_RE.sub("", body)
    check_common(meta, has_fm, "arch", E, W)
    hs = headings(body)
    for k in ARCH_SECTIONS:
        if section(body, hs, k) is None:
            E("章节", "缺少二级标题“%s”" % k)

    diagrams = 0
    for k, kinds in ARCH_DIAGRAMS.items():
        sec = section(body, hs, k)
        if sec is None:
            continue
        blocks = MERMAID_RE.findall(sec)
        if not any(diagram_kind(b) in kinds for b in blocks):
            E(k, "缺少 Mermaid 图（%s）" % " / ".join(kinds))
        for b in blocks:
            if not diagram_body_lines(b):
                E(k, "有一张 %s 图是空的" % (diagram_kind(b) or "Mermaid"))
    for i, b in enumerate(MERMAID_RE.findall(body), 1):
        diagrams += 1
        if diagram_kind(b) not in ("flowchart", "graph"):
            continue
        nodes, edges, labeled = flow_stats(b)
        w = "第 %d 张图" % i
        if len(nodes) > MAX_NODES:
            W(w, "有 %d 个节点（>%d），建议拆图或收成子图" % (len(nodes), MAX_NODES))
        if len(nodes) >= 6 and "classDef" not in b:
            W(w, "没有用统一配色（diagram-style.md 的 classDef）")
        if edges and labeled / edges < 0.5:
            W(w, "%d 条连线里只有 %d 条写了标签" % (edges, labeled))

    mods, titles = {}, []
    for lv, t, st, end in hs:
        m = re.match(r"^(M-\d{2,})\b\s*(.*)$", t)
        if lv != 3 or not m:
            continue
        mid = m.group(1)
        if mid in mods:
            E(mid, "编号重复"); continue
        f = fields(body[st:end])
        mods[mid] = f
        titles.append((st, st + len(body[st:end].split("\n", 1)[0])))
        if blank(m.group(2)) or find_placeholders(m.group(2)):
            E(mid, "标题缺少名称")
        for k in ("职责", "依赖", "关联需求"):
            v = " ".join(f.get(k, []))
            # a base module depends on nothing: “依赖：无” is an answer, not a blank
            if (blank(v) and not (k == "依赖" and v.strip() == "无")) or find_placeholders(v):
                E(mid, "缺“%s”" % k)
    if not mods:
        E("模块", "没有任何模块（三级标题“### M-01 名称”）")
    cycles = module_cycles(mods)
    for cyc, legacy in cycles:
        if legacy:
            W("模块", "存量循环依赖：%s（依赖里都标了“存量”）；拆开之前不要再往这个环里加依赖" % " → ".join(cyc))
        else:
            E("模块", "依赖有环：%s；改成单向依赖（或把共用部分抽成新模块）。代码里早就有的环，在依赖里写成"
                     "“M-xx（存量：原因）”标出来，只拦新加的环" % " → ".join(cyc))

    reqs = prd_requirements(prd) if prd is not None else {}
    mapped = {}
    mp = section(body, hs, "需求映射")
    if mp is not None:
        for r in table_rows(mp):
            if not r or not re.match(r"^(F|NFR)-\d{3,}$", r[0]):
                continue
            ms = re.findall(r"M-\d{2,}", r[1] if len(r) > 1 else "")
            if not ms:
                E("需求映射", "%s 没写模块" % r[0])
            for x in ms:
                if x not in mods:
                    E("需求映射", "%s 对应的 %s 不存在" % (r[0], x))
            mapped[r[0]] = ms
            if prd is not None and r[0] not in reqs:
                E("需求映射", "%s 在需求文档里不存在" % r[0])
    if prd is not None:
        for rid, pr in sorted(reqs.items()):
            if rid in mapped:
                continue
            if rid.startswith("NFR-") or pr == "P0":
                E("需求映射", "%s（%s）没有落到任何模块" % (rid, pr or "?"))
            elif pr == "P1":
                W("需求映射", "%s（P1）没有落到任何模块" % rid)
        for mid, f in mods.items():
            for x in re.findall(r"\b(?:F|NFR)-\d{3,}\b", " ".join(f.get("关联需求", []))):
                if x not in reqs:
                    E(mid, "关联需求 %s 在需求文档里不存在" % x)

    adr_dir = os.path.join(os.path.dirname(os.path.abspath(path)), "adr") if path else None
    adrs = check_adrs(adr_dir, E, W) if adr_dir else {}
    tech = section(body, hs, "技术选型") or ""
    for x in sorted(set(re.findall(r"ADR-\d{4}", tech + (mp or "")))):
        if x not in adrs:
            E("技术选型", "引用了 %s，但 adr/ 下没有 %s-*.md" % (x, x[4:]))
    if not adrs:
        W("ADR", "adr/ 下没有任何决策记录，重要的技术选择要写 ADR")

    if detailed is not None:
        dmeta, dbody, dfm = split_frontmatter(detailed.replace("\r\n", "\n"))
        dbody = COMMENT_RE.sub("", dbody)
        check_common(dmeta, dfm, "arch-detailed", lambda w, m: E("详细设计 " + w, m), W)
        dhs = headings(dbody)
        for k in DETAILED_SECTIONS:
            if section(dbody, dhs, k) is None:
                E("详细设计", "缺少二级标题“%s”" % k)
        dmods = {re.match(r"^(M-\d{2,})", t).group(1) for lv, t, _, _ in dhs if lv == 3 and re.match(r"^M-\d{2,}", t)}
        for mid in sorted(set(mods) - dmods):
            E("详细设计", "缺少 %s 的详细设计（三级标题“### %s …”）" % (mid, mid))
        for mid in sorted(dmods - set(mods)):
            E("详细设计", "%s 在架构设计里不存在" % mid)
        api = section(dbody, dhs, "接口")
        if api is not None and not [r for r in table_rows(api) if r and not blank(r[0])]:
            W("详细设计", "接口表是空的")
        placeholder_errors(dbody, dhs, lambda w, m: E("详细设计 " + w, m))

    placeholder_errors(body, hs, E, titles)  # module titles already said “标题缺少名称”
    ds = open_decisions(body, hs)
    if ds and meta.get("status") == "approved":
        E("元数据", "还有待决定事项 %s，status 不能是 approved" % ", ".join(ds))
    summary = {"modules": len(mods), "diagrams": diagrams, "adrs": len(adrs), "mapped": len(mapped),
               "cycles": len(cycles), "open_decisions": ds}
    return errs, warns, summary


LAUNCH_CHECK_COUNT = 46  # L-01..L-46 in skills/hq-launch/template-checklist.md
LAUNCH_RESULTS = ("通过", "不通过", "不适用", "待人工确认")
LAUNCH_VERDICTS = ["可以上线", "有条件上线", "暂不上线"]  # optimistic -> pessimistic
SEVERITIES = ("blocker", "major", "minor")
LAUNCH_SECTIONS = ["结论", "阻塞问题", "需要你确认", "检查结果", "起草的材料", "假设与待确认"]
# 否决项（skills/hq-launch/SKILL.md 第 3 节）：结论不跟着填表人自报的严重程度和结果走。
# 编号 -> (否决理由, 适用条件)；适用条件 None = 总是适用，"paid" = 本版本收费（元数据 paid: yes）时适用。
# “不通过”一律按 blocker 算，“待人工确认”按 blocker 算（最多有条件上线），适用时不能写“不适用”。
LAUNCH_VETO = {"L-02": ("P0 需求没做完", None), "L-42": ("收费流程不通", "paid")}
# 法律文本只有草稿、未经专业人士审核时记“待人工确认 + blocker”（同一节）：这几项的“待人工确认”按 blocker 算
LAUNCH_LEGAL = {"L-18": None, "L-19": None, "L-43": "paid"}
# 证据里出现这些说法、结果却不是“不通过”的行，列进 recheck_first 让抽查先看
CONTRA_RE = re.compile(r"未实现|未接入|未完成|未上线|未开启|未配置|未做|没做|没实现|没接入|没完成|没开启|待补|待实现|待接入|TODO", re.I)


def _lnum(lid):
    return int(lid[2:])


def _brief(pairs, n=5):
    return "、".join("%s %s" % x for x in pairs[:n]) + ("…" if len(pairs) > n else "")


def launch_backlog_facts(backlog, release, prd_p0=()):
    """What a hq-backlog/1 document says about the release under check:
    tasks (not dropped) of the release, the unfinished ones, the ones on hold, and every P0 requirement that is
    not finished: not scheduled at all, or scheduled in this release or an earlier one without `implemented`
    evidence and with no task, or with a task of this or an earlier release that is not done.
    prd_p0: ids the requirements doc marks P0 (they count as P0 whatever the backlog says; the ones missing from
    the backlog are returned as untracked). Returns {"error": message} when the backlog cannot be used."""
    if not isinstance(backlog, dict) or not all(isinstance(backlog.get(k), list) for k in ("requirements", "releases", "tasks")):
        return {"error": "清单不是 hq-backlog/1 的格式（要有 requirements、releases、tasks）"}
    order = {}
    for i, r in enumerate(backlog["releases"]):
        if isinstance(r, dict) and isinstance(r.get("id"), str):
            order.setdefault(r["id"], i)
    if release not in order:
        return {"error": "元数据 release %s 不在清单的版本里（%s）" % (release, "、".join(order) or "清单没有版本")}
    cur = order[release]
    rel_of = lambda x: order.get(x.get("release"), 1 << 30) if isinstance(x.get("release"), str) else 1 << 30
    tasks = [t for t in backlog["tasks"] if isinstance(t, dict) and isinstance(t.get("id"), str) and t.get("status") != "dropped"]
    mine = [t for t in tasks if t.get("release") == release]
    reqs = {}
    for q in backlog["requirements"]:
        if isinstance(q, dict) and isinstance(q.get("id"), str):
            reqs.setdefault(q["id"], q)
    p0_open = []
    for qid, q in reqs.items():
        if not (q.get("priority") == "P0" or qid in prd_p0):
            continue
        if isinstance(q.get("implemented"), str) and q["implemented"].strip():
            continue  # already implemented; backlog-check.py judges the evidence
        if q.get("release") is None:  # a P0 nobody scheduled is not done, whichever release is being launched
            p0_open.append((qid, "没有排版本"))
            continue
        if rel_of(q) > cur:  # scheduled for a later release: outside the scope of this launch
            continue
        cover = [t for t in tasks if isinstance(t.get("requirements"), list) and qid in t["requirements"] and rel_of(t) <= cur]
        pending = [(t["id"], t.get("status")) for t in cover if t.get("status") != "done"]
        if not cover:
            p0_open.append((qid, "没有任务"))
        elif pending:
            p0_open.append((qid, _brief(pending)))
    return {"tasks": len(mine), "open": [(t["id"], t.get("status")) for t in mine if t.get("status") not in ("done", "hold")],
            "held": [t["id"] for t in mine if t.get("status") == "hold"], "p0_open": p0_open,
            "untracked": sorted(x for x in prd_p0 if x not in reqs),
            "later": {qid for qid, q in reqs.items() if rel_of(q) > cur}}


def prd_payment(prd_text):
    """(是否包含, [需求编号]) from the 支付与退款 row of the requirements doc's 上线必需项核对; (None, []) without the row."""
    _, body, _ = split_frontmatter(prd_text)
    body = COMMENT_RE.sub("", body)
    for r in table_rows(section(body, headings(body), "上线必需项") or ""):
        if r and r[0] == "支付与退款":
            return (r[1] if len(r) > 1 else "").startswith("包含"), re.findall(r"\b(?:F|NFR)-\d{3,}\b", " ".join(r[1:]))
    return None, []


def check_launch(text, backlog=None, prd=None):
    errs, warns = [], []
    E = lambda w, m: errs.append("%s: %s" % (w, m))
    W = lambda w, m: warns.append("%s: %s" % (w, m))
    meta, body, has_fm = split_frontmatter(text)
    body = COMMENT_RE.sub("", body)
    check_common(meta, has_fm, "launch", E, W)
    release = meta.get("release")
    if not release:
        E("元数据", "缺 release（检查的是哪个版本）")
    # scope decided by the recon step (c1): it says which veto items apply to this release
    paid = meta.get("paid")
    if paid not in ("yes", "no"):
        if paid is None:  # checklists written before paid existed: say where to add it and what to put
            E("元数据", "paid 必须是 yes 或 no：这份检查表没有 paid 这一行（旧版本生成的检查表没有），在文件开头的元数据"
                      "（两行 `---` 之间）补一行 `paid: yes` 或 `paid: no`，取 c1 侦察的结论（本版本是否收费；"
                      "`paid: no` 要有依据）；它决定收费流程这类否决项是否适用")
        else:
            E("元数据", "paid 必须是 yes 或 no（本版本是否收费，取 c1 侦察的结论；它决定收费流程这类否决项是否适用）")
        paid = None  # not declared: the paid veto items are treated as applicable
    applies = lambda cond: cond is None or paid != "no"
    hs = headings(body)
    for k in LAUNCH_SECTIONS:
        if section(body, hs, k) is None:
            E("章节", "缺少二级标题“%s”" % k)
    rows = {}
    for r in table_rows(section(body, hs, "检查结果") or ""):
        if not r or not re.match(r"^L-\d{2,}$", r[0]):
            continue
        if r[0] in rows:
            E(r[0], "编号重复"); continue
        rows[r[0]] = (r + [""] * 6)[:6]
    for i in range(1, LAUNCH_CHECK_COUNT + 1):
        if "L-%02d" % i not in rows:
            E("检查结果", "缺少标准项 L-%02d（不要删行，不适用就写“不适用”和原因）" % i)
    counts = {k: 0 for k in LAUNCH_RESULTS}
    blockers, majors, confirm, recheck = set(), set(), [], set()
    for lid, (_, item, res, sev, ev, nxt) in sorted(rows.items(), key=lambda kv: _lnum(kv[0])):
        if res not in LAUNCH_RESULTS:
            E(lid, "结果必须是 %s 之一" % "/".join(LAUNCH_RESULTS)); continue
        counts[res] += 1
        veto = LAUNCH_VETO.get(lid)
        veto = veto if veto and applies(veto[1]) else None
        if (lid in LAUNCH_VETO and res in ("不适用", "待人工确认")) or (res == "不通过" and sev == "minor") \
                or (res != "不通过" and CONTRA_RE.search(ev)):
            recheck.add(lid)
        if res in ("通过", "不适用") and blank(ev):
            E(lid, "“%s”要在证据栏写%s" % (res, "怎么确认的" if res == "通过" else "原因"))
        if res == "不适用" and veto:
            E(lid, "否决项（%s）在本版本适用，不能写“不适用”；没做完写“不通过”，没核实写“待人工确认”" % veto[0])
            majors.add(lid)  # a veto item nobody verified: at most 有条件上线
        if res in ("不通过", "待人工确认"):
            floor = "否决项（%s）" % veto[0] if veto else \
                "法律文本" if res == "待人工确认" and lid in LAUNCH_LEGAL and applies(LAUNCH_LEGAL[lid]) else None
            if floor:
                if sev != "blocker":
                    E(lid, "%s“%s”的严重程度只能是 blocker，%s；不能靠降低严重程度放行" % (
                        floor, res, "现在是 %s" % sev if sev else "现在没写"))
                sev = "blocker"
            elif sev not in SEVERITIES:
                E(lid, "“%s”要写严重程度（blocker/major/minor）" % res)
            if blank(nxt):
                E(lid, "“%s”要写下一步" % res)
            if res == "不通过" and sev == "blocker":
                blockers.add(lid)
            elif (res == "不通过" and sev == "major") or (res == "待人工确认" and sev == "blocker"):
                majors.add(lid)
            if res == "待人工确认":
                confirm.append(lid)

    # cross-checks against the requirements doc and the backlog; what was not checked is said, not implied
    prd_p0, prd_checked, backlog_checked = set(), False, False
    if prd is None:
        W("对照", "没有给 --prd，P0 范围和是否收费没有对照需求文档")
    else:
        pr = prd_requirements(prd, live_only=True)
        if pr:
            prd_checked, prd_p0 = True, {k for k, v in pr.items() if v == "P0"}
        else:
            W("对照", "需求文档里没有识别出 hq 格式的需求（三级标题“### F-001 名称”），P0 范围没有对照")
    facts = None
    if backlog is None:
        W("对照", "没有给 --backlog，L-01、L-02 没有对照计划清单；项目没有清单时在“假设与待确认”写明")
    elif release:
        facts = launch_backlog_facts(backlog, release, prd_p0)
        if "error" in facts:
            E("对照", facts["error"])
            facts = None
        else:
            backlog_checked = True
    claim = lambda lid: rows[lid][2] if lid in rows else None
    if facts:
        c1, c2 = claim("L-01"), claim("L-02")
        if facts["open"] and c1 in ("通过", "不适用"):
            E("L-01", "写的是“%s”，但清单里 %s 还有 %d 个任务没完成（%s）" % (c1, release, len(facts["open"]), _brief(facts["open"])))
        elif facts["tasks"] and c1 == "不适用":
            E("L-01", "写的是“不适用”，但清单里 %s 有 %d 个任务" % (release, facts["tasks"]))
        if facts["held"]:
            W("L-01", "清单里 %s 有 %d 个暂缓（hold）的任务（%s），确认它们不在这次上线的范围内" % (
                release, len(facts["held"]), "、".join(facts["held"][:5])))
        if facts["p0_open"]:  # the backlog says a P0 is not finished: that is a failed veto item whatever the row says
            if c2 in LAUNCH_RESULTS and c2 != "不通过":
                E("L-02", "写的是“%s”，但清单里 %s 及以前的 P0 需求没做完：%s" % (
                    c2, release, "；".join("%s（%s）" % x for x in facts["p0_open"][:5]) + ("…" if len(facts["p0_open"]) > 5 else "")))
            blockers.add("L-02")
        if facts["untracked"]:  # P0 in the requirements doc that the backlog does not track: nothing shows it is done
            if c2 in ("通过", "不适用"):
                E("L-02", "写的是“%s”，但需求文档里的 P0 需求不在清单里：%s；补进清单（已有实现的写 implemented 证据）后再判断" % (
                    c2, "、".join(facts["untracked"])))
            majors.add("L-02")
    if prd is not None and paid == "no":
        included, ids = prd_payment(prd)
        if included and not (facts and ids and all(x in facts["later"] for x in ids)):
            E("元数据", "paid: no，但需求文档“上线必需项核对”里“支付与退款”是“包含”（%s）%s；这一版确实不收费时，"
              "把对应需求排到后面的版本并带上 --backlog，或把需求文档这一行改成“不做：原因”" % (
                  "、".join(ids) or "没写需求编号", "" if facts else "，又没有清单能确认对应需求不在本版本"))

    blockers, majors = sorted(blockers, key=_lnum), sorted(majors - blockers, key=_lnum)
    expect = "暂不上线" if blockers else "有条件上线" if majors else "可以上线"
    m = re.search(r"结论[：:]\s*(\S+)", section(body, hs, "结论") or "")
    got = m.group(1) if m else None
    if got not in LAUNCH_VERDICTS:
        E("结论", "要写“结论：可以上线 / 有条件上线 / 暂不上线”")
    elif LAUNCH_VERDICTS.index(got) < LAUNCH_VERDICTS.index(expect):
        E("结论", "写的是“%s”，但按规则最多是“%s”（%s）" % (got, expect, "、".join((blockers or majors)[:5])))
    for name, ids in (("阻塞问题", blockers), ("需要你确认", confirm)):
        sec = section(body, hs, name) or ""
        miss = [x for x in ids if not re.search(r"\b%s\b" % x, sec)]
        if miss:
            E(name, "没有列出 %s" % "、".join(miss))
    if counts["通过"] and counts["通过"] == len(rows):
        W("检查结果", "全部是“通过”，确认没有不适用或需要人工确认的项")
    summary = dict(counts, verdict=got, expected_verdict=expect, blockers=blockers, to_confirm=len(confirm),
                   paid=paid, backlog_checked=backlog_checked, prd_checked=prd_checked,
                   recheck_first=sorted(recheck, key=_lnum))
    return errs, warns, summary


TITLES = {"prd": "需求文档", "research": "竞品调研", "arch": "架构设计", "launch": "上线检查"}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Mechanical checks for /hq-prd, /hq-research, /hq-arch and /hq-launch documents (read-only)")
    ap.add_argument("kind", choices=["prd", "research", "arch", "launch"])
    ap.add_argument("file")
    ap.add_argument("--prd", metavar="FILE", help="arch: requirements doc to check the mapping against; "
                    "launch: requirements doc to check the P0 requirements and the paid scope against")
    ap.add_argument("--backlog", metavar="FILE", help="launch: backlog.json to check L-01 / L-02 against")
    ap.add_argument("--detailed", metavar="FILE", help="arch: detailed design doc to check alongside")
    ap.add_argument("--format", choices=["md", "json"], default="md")
    a = ap.parse_args(argv)
    texts = {}
    for k, p in (("file", a.file), ("prd", a.prd), ("detailed", a.detailed), ("backlog", a.backlog)):
        if p is None:
            continue
        try:
            with open(p, encoding="utf-8") as fh:
                texts[k] = fh.read().replace("\r\n", "\n")
        except OSError as e:
            print("错误: 读不了 %s: %s" % (p, e), file=sys.stderr)
            return 2
    backlog = None
    if "backlog" in texts:
        try:
            backlog = json.loads(texts["backlog"])
        except ValueError as e:
            print("错误: %s 不是 JSON: %s" % (a.backlog, e), file=sys.stderr)
            return 2
        if backlog is None:  # a file holding `null` was still given: report its format, do not treat it as absent
            backlog = {}
    if a.kind == "arch":
        errs, warns, summary = check_arch(texts["file"], a.file, texts.get("detailed"), texts.get("prd"))
    elif a.kind == "launch":
        errs, warns, summary = check_launch(texts["file"], backlog, texts.get("prd"))
    else:
        errs, warns, summary = {"prd": check_prd, "research": check_research}[a.kind](texts["file"])
    if a.format == "json":
        print(json.dumps({"errors": errs, "warnings": warns, "summary": summary}, ensure_ascii=False, indent=2))
    else:
        print("# %s 检查：%s\n" % (TITLES[a.kind], a.file))
        print("、".join("%s %s" % (k, v) for k, v in summary.items()))
        print("\n## 错误（%d）" % len(errs))
        print("\n".join("- " + x for x in errs) or "- 无")
        print("\n## 警告（%d）" % len(warns))
        print("\n".join("- " + x for x in warns) or "- 无")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
