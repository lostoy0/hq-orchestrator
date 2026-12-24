"""E5 (wave 3, 裁决 7): the host mapping tables carry their verification state in two separate columns /
lines -- 核实日期 and 待核实项 -- in calibration.md and at the end of section 3 of every hosts/*.md, and the two
places agree. The Claude Code mapping itself is not changed (T3/T4 stay opus; whether to switch is the owner's
call), and no per-batch probing is added."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HQ = os.path.join(ROOT, "skills", "hq")
HOSTS = os.path.join(HQ, "references", "hosts")
# host file -> its row label in calibration.md's verification table
LABELS = {"claude-code": "Claude Code", "codex": "Codex", "dsh": "DeepSeek Harness（dsh）", "opencode": "OpenCode",
          "antigravity": "Antigravity", "deepseek": "DeepSeek 后端", "kimi": "Kimi（辅助执行者）",
          "generic": "其他 / 降级模式"}
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def read(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def section3(text):
    m = re.search(r"^## 3[ .].*?$(.*?)^## 4[ .]", text, re.S | re.M)
    return m.group(1) if m else ""


def state_lines(sec):
    """(核实日期 text, 待核实项 text) from a section's `- 核实日期：` / `- 待核实项：` lines."""
    d = re.search(r"^- 核实日期：(.+)$", sec, re.M)
    t = re.search(r"^- 待核实项：(.+)$", sec, re.M)
    return (d.group(1).strip() if d else None), (t.group(1).strip() if t else None)


def calibration_rows():
    text = read(os.path.join(HQ, "calibration.md"))
    sec = re.search(r"^## 各宿主映射.*?$(.*?)^## ", text, re.S | re.M).group(1)
    rows, on = {}, False
    for line in sec.splitlines():
        if line.startswith("| 宿主 | 核实日期 | 待核实项 |"):
            on = True
            continue
        if on and line.startswith("|---"):
            continue
        if on and line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            rows[cells[0]] = cells[1:]
        elif on and rows:
            break
    return rows


class HostDocs(unittest.TestCase):
    def test_every_host_file_is_known(self):
        names = sorted(f[:-3] for f in os.listdir(HOSTS) if f.endswith(".md"))
        self.assertEqual(names, sorted(LABELS))

    def test_section3_has_separate_date_and_open_items(self):
        for name in LABELS:
            with self.subTest(host=name):
                d, t = state_lines(section3(read(os.path.join(HOSTS, name + ".md"))))
                self.assertTrue(d and DATE.search(d), "%s 第 3 节缺“- 核实日期：<日期>”" % name)
                self.assertTrue(t, "%s 第 3 节缺“- 待核实项：…”（没有写“无”）" % name)


class Calibration(unittest.TestCase):
    def test_table_has_both_columns_for_every_host(self):
        rows = calibration_rows()
        self.assertEqual(sorted(rows), sorted(LABELS.values()))
        for label, (d, t) in rows.items():
            self.assertTrue(DATE.search(d), label)
            self.assertTrue(t, label)

    def test_two_places_agree(self):
        rows = calibration_rows()
        for name, label in LABELS.items():
            with self.subTest(host=name):
                d, t = state_lines(section3(read(os.path.join(HOSTS, name + ".md"))))
                cd, ct = rows[label]
                self.assertEqual(DATE.findall(cd), DATE.findall(d))
                self.assertEqual(ct, t)

    def test_claude_code_mapping(self):
        # 裁决 7: T3/T4 stay on opus. 2026-12-24 user decision: both start at medium, high only after repeated failures
        cal = read(os.path.join(HQ, "calibration.md"))
        row = next(l for l in cal.splitlines() if l.startswith("| Claude Code | haiku"))
        cells = [c.split("（")[0].strip() for c in row.strip("|").split("|")]
        self.assertEqual(cells[1:], ["haiku / low", "sonnet / low", "opus / low", "opus / medium", "opus / medium"])
        sec = section3(read(os.path.join(HOSTS, "claude-code.md")))
        self.assertIn("| T3 | opus | medium |", sec)
        self.assertIn("| T4 | opus | medium |", sec)
        self.assertIn("| T2 | opus | low |", sec)
        _, t = state_lines(sec)
        self.assertIn("比 opus 更强", t)
        self.assertIn("裁决 7", t)


if __name__ == "__main__":
    unittest.main()
