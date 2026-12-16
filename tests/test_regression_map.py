"""E4 (wave 3): the counterexamples of waves 0-2 are all in the regression suite. docs/regression-map.md maps every
item of the cross-review plan to the test cases guarding it; this test keeps the map honest: every referenced case
exists (a Python method under that class, a shell assertion label found exactly once on an assertion line), every
plan item has a row, and no row is left as 缺. Not an evaluation framework: it runs with the ordinary unit tests."""
import ast
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP = os.path.join(ROOT, "docs", "regression-map.md")
NOT_DONE = "**汇报已声明不做**"
ITEMS = (["A%d" % i for i in range(1, 8)] + ["B%d" % i for i in range(1, 6)] + ["C%d" % i for i in range(1, 9)]
         + ["D%d" % i for i in range(1, 4)] + ["E%d" % i for i in range(1, 7)] + ["F%d" % i for i in range(1, 13)]
         + ["S%d" % i for i in range(1, 7)] + ["C%d(W2)" % i for i in range(1, 4)] + ["E%d(W3)" % i for i in range(1, 6)])


def rows():
    out = []
    with open(MAP, encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("## "):  # only the main table; the 汇报已声明不做 list below has its own
                break
            if line.startswith("| ") and not line.startswith("| 条目 "):
                cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
                out.append((cells[0], cells[1], cells[2]))
    return out


def py_cases(path, cache={}):
    if path not in cache:
        with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        cache[path] = {(c.name, f.name) for c in tree.body if isinstance(c, ast.ClassDef)
                       for f in c.body if isinstance(f, ast.FunctionDef) and f.name.startswith("test")}
    return cache[path]


class RegressionMapTest(unittest.TestCase):
    def test_every_item_has_a_row(self):
        have = {r[0] for r in rows()}
        self.assertEqual(sorted(set(ITEMS) - have), [])
        self.assertEqual(sorted(have - set(ITEMS)), [])

    def test_no_row_left_missing(self):
        self.assertEqual([r for r in rows() if "**缺**" in r[2]], [])

    def test_every_case_exists(self):
        bad = []
        for item, what, case in rows():
            if case == NOT_DONE:
                continue
            m = re.match(r"^`(tests/[^`:]+)::(.+)`$", case)
            if not m:
                bad.append((item, case, "格式不对"))
                continue
            path, rest = m.group(1), m.group(2)
            if not os.path.isfile(os.path.join(ROOT, path)):
                bad.append((item, case, "文件不存在"))
            elif path.endswith(".py"):
                parts = rest.split("::")
                if len(parts) != 2 or tuple(parts) not in py_cases(path):
                    bad.append((item, case, "没有这个类下的测试方法"))
            else:
                with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
                    hits = [ln for ln in fh if rest in ln]
                if len(hits) != 1:
                    bad.append((item, case, "断言标签命中 %d 行（要恰好 1 行）" % len(hits)))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
