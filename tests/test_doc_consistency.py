"""S5: static consistency checks for the skill documents.

- entry triage (control commands / small tasks done directly / from-zero goals → blueprint);
- optional modes live in references/modes/ and are read on demand; the main file keeps the iron rules,
  quality gates, stop conditions and one authorization table;
- description length, no version number in titles;
- cross-referenced files exist and the script flags the documents use exist in the scripts;
- the contradictions the review found stay fixed (dsh tier table, assist reviewers, read-only research tier,
  how to find the skill root, parallel writers of one document, --skip research);
- a size increment reminder (prints, never fails: there is no hard size limit).
"""
import glob
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills")
HQ = os.path.join(SKILLS, "hq")
sys.path.insert(0, os.path.join(HQ, "scripts"))
import metrics  # noqa: E402

SKILL_MD = os.path.join(HQ, "SKILL.md")
MODES = ["assist", "standing", "backlog", "federated", "report-stop"]
# SKILL.md size when wave 1 started (bytes). Growth past this prints a reminder; it is not a limit.
SIZE_BASELINE = 75689
SIZE_REMIND_PCT = 5


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def section(text, heading_re):
    """Text from the heading matching heading_re up to the next heading of the same or higher level."""
    m = re.search(r"^(#+) +" + heading_re + r".*$", text, re.M)
    if not m:
        return ""
    level = len(m.group(1))
    rest = text[m.end():]
    n = re.search(r"^#{1,%d} " % level, rest, re.M)
    return rest[:n.start()] if n else rest


def frontmatter(text, key):
    m = re.search(r"^%s:\s*(.*)$" % key, text.split("\n---", 1)[0], re.M)
    return m.group(1).strip() if m else None


def skill_docs():
    out = []
    for p in glob.glob(os.path.join(SKILLS, "**", "*.md"), recursive=True):
        if "prototype-starter" in p:
            continue
        out.append(p)
    return sorted(out)


class DescriptionAndTitleTest(unittest.TestCase):
    def test_descriptions_within_500(self):
        for p in glob.glob(os.path.join(SKILLS, "*", "SKILL.md")):
            d = frontmatter(read(p), "description")
            self.assertIsNotNone(d, p)
            self.assertLessEqual(len(d), 500, "%s description %d 字符" % (p, len(d)))

    def test_hq_description_keeps_triggers(self):
        d = frontmatter(read(SKILL_MD), "description")
        for word in ("/hq", "司令部模式", "--stay", "--fed", "--pack", "--report", "--stop", "--backlog", "--update"):
            self.assertIn(word, d)

    def test_titles_have_no_version(self):
        for p in glob.glob(os.path.join(SKILLS, "*", "SKILL.md")) + [os.path.join(ROOT, "PROMPT.md")]:
            for line in read(p).splitlines():
                if line.startswith("# "):
                    self.assertNotRegex(line, r"v\d+\.\d+", p)
                    break


class ModesTest(unittest.TestCase):
    def setUp(self):
        self.md = read(SKILL_MD)

    def test_mode_files_exist_and_are_routed(self):
        for m in MODES:
            p = os.path.join(HQ, "references", "modes", m + ".md")
            self.assertTrue(os.path.isfile(p), p)
            self.assertIn("references/modes/%s.md" % m, self.md)

    def test_mode_sections_moved_out(self):
        for h in ("辅助执行者", "常驻模式", "按计划执行", "联邦多会话模式", "状态汇报与安全停机"):
            self.assertNotRegex(self.md, r"(?m)^## %s" % h)

    def test_mode_files_carry_the_moved_rules(self):
        modes = os.path.join(HQ, "references", "modes")
        self.assertIn("推荐下一批", read(os.path.join(modes, "standing.md")))
        self.assertIn("完工判断", read(os.path.join(modes, "standing.md")))
        self.assertIn("backlog-check.py", read(os.path.join(modes, "backlog.md")))
        self.assertIn("hold", read(os.path.join(modes, "backlog.md")))
        self.assertIn("assist-config.py", read(os.path.join(modes, "assist.md")))
        fed = read(os.path.join(modes, "federated.md"))
        for cmd in ("--pack", "--lock", "--sync", "--unlock", "--handoff", "HQ 独占红线"):
            self.assertIn(cmd, fed)
        rs = read(os.path.join(modes, "report-stop.md"))
        for word in ("--report", "--stop", "--now", "--no-push", "hq/wip-"):
            self.assertIn(word, rs)

    def test_standing_resume_rule_stays_in_main(self):
        # after compaction the main file must still say to re-read the standing mode file
        tri = section(self.md, r"第 0 步")
        self.assertIn("mode: standing", tri)
        self.assertIn("references/modes/standing.md", tri)


class MainFileKeepsHardRulesTest(unittest.TestCase):
    def setUp(self):
        self.md = read(SKILL_MD)

    def test_iron_rules(self):
        iron = section(self.md, r"铁律")
        nums = re.findall(r"(?m)^(\d+)\. ", iron)
        self.assertEqual(nums, [str(i) for i in range(1, 9)])
        self.assertNotIn("3 次工具调用", iron)
        for word in ("验收标准", "台账", "max", "档位只看难度", "权限边界"):
            self.assertIn(word, iron)

    def test_quality_gates_and_stops(self):
        self.assertIn("质量门槛", self.md)
        self.assertIn("验证分级", self.md)
        stops = section(self.md, r"自主决策与停止条件")
        self.assertTrue(stops)
        for n in ("1. ", "2. ", "3. ", "4. "):
            self.assertIn(n, stops)
        self.assertIn("被权限检查拒绝", stops)

    def test_one_authorization_table(self):
        self.assertEqual(len(re.findall(r"(?m)^#+ .*授权表", self.md)), 1)
        table = section(self.md, r".*授权表")
        rows = [l for l in table.splitlines() if l.startswith("| ") and not l.startswith("|---")]
        joined = "\n".join(rows)
        for word in ("hq/*", "hq/integration", "merge_default", "open_pr", "runs_persist", "worktree",
                     "远程", "--no-push", "强制推送", "部署"):
            self.assertIn(word, joined, word)
        # with pushing forbidden every exit writes nothing remote, archive and backup included
        self.assertRegex(joined, r"--no-push[^\n]*(远端|远程)[^\n]*零")
        self.assertRegex(joined, r"未交付[^\n]*不清理|不清理[^\n]*未交付")
        # step 9 and the --stop flow point at it instead of repeating it
        self.assertIn("授权表", section(self.md, r"第 9 步"))
        self.assertIn("授权表", read(os.path.join(HQ, "references", "modes", "report-stop.md")))


class EntryTriageTest(unittest.TestCase):
    def setUp(self):
        self.tri = section(read(SKILL_MD), r"第 0 步")

    def test_three_routes(self):
        self.assertIn("控制命令", self.tri)
        for cmd in ("--report", "--stop", "--update", "--sync"):
            self.assertIn(cmd, self.tri)
        self.assertIn("小任务", self.tri)
        self.assertIn("不受", self.tri)
        self.assertIn("3 次工具调用", self.tri)  # says the limit does not apply
        self.assertIn("验证", self.tri)
        self.assertIn("/hq-blueprint", self.tri)
        self.assertIn("stage-status.py", self.tri)

    def test_control_commands_do_not_orchestrate(self):
        self.assertRegex(self.tri, r"不进入第 [01]")


class PreflightWiringTest(unittest.TestCase):
    def test_step1_runs_preflight_and_keeps_live_checks(self):
        step1 = section(read(SKILL_MD), r"第 1 步")
        self.assertIn("preflight.py", step1)
        self.assertIn("能力预检", step1)  # live checks stay with the main session
        self.assertIn("识别宿主", step1)


class CrossReferenceTest(unittest.TestCase):
    PATH_RE = re.compile(r"`((?:\.\./|\./)*(?:<hq>/)?(?:references|scripts|stages|hosts|roles|modes)/"
                         r"[^`\s*<>|]+?\.(?:md|py|sh|json|mjs))")

    def test_referenced_files_exist(self):
        missing = []
        for p in skill_docs():
            for m in self.PATH_RE.finditer(read(p)):
                rel = m.group(1).replace("<hq>/", "")
                cands = [os.path.join(os.path.dirname(p), rel), os.path.join(HQ, rel),
                         os.path.join(HQ, "references", rel)]
                if not any(os.path.exists(c) for c in cands):
                    missing.append("%s: %s" % (os.path.relpath(p, ROOT), rel))
        self.assertEqual(missing, [])

    def test_script_flags_exist(self):
        scripts = {os.path.basename(p): read(p) for p in glob.glob(os.path.join(HQ, "scripts", "*"))
                   if os.path.isfile(p)}
        name_re = re.compile(r"(?<![\w.-])(%s)(?![\w.-])" % "|".join(re.escape(s) for s in scripts))
        bad = set()
        for p in skill_docs() + [SKILL_MD]:
            for line in read(p).splitlines():
                for span in re.findall(r"`([^`]+)`", line):
                    span = re.sub(r"\"[^\"]*\"|'[^']*'", "", span)
                    hits = list(name_re.finditer(span))
                    for i, h in enumerate(hits):
                        end = hits[i + 1].start() if i + 1 < len(hits) else len(span)
                        tail = re.split(r"&&|;|\|\||\| ", span[h.end():end])[0]
                        for flag in re.findall(r"(?<![\w-])(--[a-z][\w-]*)", tail):
                            if flag not in scripts[h.group(1)]:
                                bad.add("%s: %s %s" % (os.path.relpath(p, ROOT), h.group(1), flag))
        self.assertEqual(sorted(bad), [])


class ContradictionsTest(unittest.TestCase):
    def test_dsh_tiers_live_in_host_doc_only(self):
        cal = read(os.path.join(HQ, "calibration.md"))
        row = [l for l in cal.splitlines() if l.startswith("| dsh")]
        self.assertEqual(len(row), 1)
        self.assertNotIn("medium", row[0])
        self.assertIn("hosts/dsh.md", row[0])
        dsh = section(read(os.path.join(HQ, "references", "hosts", "dsh.md")), r"3\.")
        efforts = re.findall(r"(?m)^\| T\d \| [^|]+ \| ([^|]+) \|", dsh)
        self.assertEqual(len(efforts), 5)
        for e in efforts:
            self.assertIn(e.strip(), ("off", "low", "high", "max"))

    def test_assist_may_add_opinions_but_not_count(self):
        cal = read(os.path.join(HQ, "calibration.md"))
        common = read(os.path.join(HQ, "references", "stages", "common.md"))
        design = read(os.path.join(ROOT, "docs", "design-stages.md"))
        for text in (common, design):
            self.assertNotIn("可以把其中一个评审派给辅助", text)
            self.assertNotIn("优先用别家模型做其中一个评审", text)
        for text in (cal, common):
            self.assertIn("不算独立通过", text)
            self.assertIn("最终裁决", text)

    def test_read_only_research_tier(self):
        cal = read(os.path.join(HQ, "calibration.md"))
        rule3 = re.search(r"(?m)^3\. (.*)$", cal).group(1)
        t3_recon = []
        for p in glob.glob(os.path.join(SKILLS, "hq-*", "SKILL.md")):
            for l in read(p).splitlines():
                cells = [c.strip() for c in l.split("|")]
                if len(cells) > 5 and cells[3] == "research" and "T3" in cells[4]:
                    t3_recon.append(cells[1].split()[0])
        self.assertTrue(t3_recon)  # a1, p1
        self.assertIn("阶段技能", rule3)
        for t in t3_recon:
            self.assertIn(t, rule3)

    CANON = ("当前生效的技能根", "~/.hq/skill-path")

    def test_skill_root_lookup_is_unified(self):
        finders = []
        for p in glob.glob(os.path.join(SKILLS, "*", "SKILL.md")):
            text = read(p)
            if "skill-path" in text:
                finders.append(p)
                for c in self.CANON:
                    self.assertIn(c, text, p)
                i, j = text.index(self.CANON[0]), text.index(self.CANON[1])
                self.assertLess(i, j, "%s: 先看当前生效的技能根，再读 skill-path" % p)
        self.assertGreaterEqual(len(finders), 9)
        finds = set()
        for p in skill_docs():
            for m in re.finditer(r"find ((?:~/|\.)[^`]*?)-path", read(p)):
                finds.add(m.group(1))
        self.assertLessEqual(len(finds), 1, finds)  # one search list, written the same everywhere
        for host in ("claude-code.md", "antigravity.md", "generic.md"):
            text = read(os.path.join(HQ, "references", "hosts", host))
            self.assertIn(self.CANON[0], text, host)

    def test_parallel_writers_write_fragments(self):
        common = read(os.path.join(HQ, "references", "stages", "common.md"))
        self.assertIn("各写片段、一人合稿", common)
        prd = [l for l in read(os.path.join(SKILLS, "hq-prd", "SKILL.md")).splitlines() if l.startswith("| d4 ")][0]
        arch = [l for l in read(os.path.join(SKILLS, "hq-arch", "SKILL.md")).splitlines() if l.startswith("| a4 ")][0]
        for row in (prd, arch):
            self.assertIn("片段", row)
            self.assertIn("合稿", row)

    def test_skip_research_reaches_prd(self):
        bp = read(os.path.join(SKILLS, "hq-blueprint", "SKILL.md"))
        self.assertRegex(bp, r"--skip research[^\n]*--no-research")
        self.assertIn("--no-research", read(os.path.join(SKILLS, "hq-prd", "SKILL.md")))

    def test_small_tasks_rule_agrees(self):
        md = read(SKILL_MD)
        self.assertNotIn("不超过 3 次工具调用就能做完的小事自己做", md)

    def test_a_channel_duration_agrees(self):
        md = read(SKILL_MD)
        self.assertNotIn("小任务（约 10 分钟内）", md)


def regression_gaps(text):
    """What keeps each 待验证 entry with 验证方式 回归 of a CHANGELOG from being closed on merge."""
    out = []
    for e in metrics.parse_changelog(text):
        if e["status"] != "待验证" or metrics.method_of(e["method"]) != "回归":
            continue
        if not metrics.TEST_REF_RE.search(e["method"]):
            out.append("%s：验证方式没写回归测试（tests/…）" % e["title"])
        if "通过" not in e["method"]:
            out.append("%s：验证方式没写实跑通过的结果" % e["title"])
        if metrics.WAIT_RE.search(e["crit_text"]):
            out.append("%s：验收指标里有要等数据或观察的条件，不能写回归" % e["title"])
    return out


class RegressionEntriesCloseOnMergeTest(unittest.TestCase):
    def gaps(self, method, crit="甲不重叠。", status="待验证"):
        return regression_gaps("## 未发布\n\n### 甲\n- **验收指标**：%s\n- **验证方式**：%s\n- **状态**：%s\n" % (crit, method, status))

    def test_changelog_entries_can_be_closed(self):
        self.assertEqual(regression_gaps(read(os.path.join(ROOT, "CHANGELOG.md"))), [])

    def test_each_gap_is_reported(self):
        ok = "回归：`tests/test_x.py`（2026-12-27 实跑通过）"
        self.assertEqual(self.gaps(ok), [])
        self.assertEqual(len(self.gaps("回归：`tests/test_x.py`")), 1)
        self.assertEqual(len(self.gaps("回归：已实跑通过")), 1)
        self.assertEqual(len(self.gaps(ok, crit="之后的复盘里不再出现甲。")), 1)

    def test_other_methods_and_closed_entries_are_left_alone(self):
        self.assertEqual(self.gaps("指标"), [])
        self.assertEqual(self.gaps("回归：`tests/test_x.py`", status="已验证"), [])


class UpdateSyncCheckTest(unittest.TestCase):
    def test_account_copy_is_checked_after_the_sync(self):
        step = section(read(os.path.join(HQ, "references", "update.md")), r"4b\.")
        before, _, after = step.partition("**逐个同步**")
        self.assertIn("test -s <暂存>/hq/VERSION && test -s <暂存>/hq/CHANGELOG.md", before)
        check = "test -s ~/.gemini/skills/hq/VERSION && test -s ~/.gemini/skills/hq/CHANGELOG.md"
        self.assertIn(check, after)
        self.assertLess(after.index(check), after.index("rm -rf <暂存>"))  # staging is still there for a second try


class SizeReminderTest(unittest.TestCase):
    def test_size_increment_reminder(self):
        size = os.path.getsize(SKILL_MD)
        grow = (size - SIZE_BASELINE) * 100.0 / SIZE_BASELINE
        if grow > SIZE_REMIND_PCT:
            print("\n提醒：skills/hq/SKILL.md %d 字节，比基线 %d 多 %.1f%%。新内容能放进按需读取的参考文件就放过去；"
                  "这是提醒，不是上限。" % (size, SIZE_BASELINE, grow))
        self.assertGreater(size, 0)


if __name__ == "__main__":
    unittest.main()
