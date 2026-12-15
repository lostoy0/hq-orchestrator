"""federated-locks.py 写界匹配与重叠判断的随机对拍（2026-12-15 交叉评审 A1，来源 AG-01、B-01）。

参照实现 ref_match 独立写成：逐段递归，单段用标准库 fnmatch（把 `[` 转义成字面），不调用被测脚本的任何函数。
它也是写界语义的说明：
- `**` 单独成段，表示任意多层目录（含零层）；`*`、`?` 只在一段之内；`[`、`]` 是普通字符；
- 结尾带 `/` 的是目录，覆盖它下面的全部；
- 整条不含 `*`、`?` 的字面路径：最后一段带扩展名（x.md、t.ts）的就是这个文件，其余（a、ab、v.1）表示
  “这个文件，或这个目录下的全部”；broad=True（审计里的 HQ 独占文件）时带扩展名的也按后者；
- 带 `*`、`?` 的模式只匹配它字面描述的路径（`**/migrations` 只匹配名叫 migrations 的文件，目录要写 `**/migrations/`）；
- 大小写不敏感的卷上两边都按小写比较。
对拍内容：
1. matches_file 与参照在一个有限路径全集上逐个结果相同；
2. overlap_example 给出的例子路径两边的参照都认；它说没有重叠时，全集里确实找不到两边都匹配的路径
   （patterns_overlap 就是“有没有例子”）。
随机数种子固定，CI 上每次跑的是同一批用例。
"""
import fnmatch
import functools
import importlib.util
import itertools
import os
import random
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "federated-locks.py")

SEED = 20261215
SEGS = ["a", "b", "ab", "A", "*", "**", "a*", "*b", "*.md", "x.md", "?", "a?", "[x]", "*.ts", "t.ts", "v.1", "X.MD"]
NAMES = ["a", "b", "ab", "A", "x", "x.md", "a.md", "t.ts", "[x]", "v.1"]


def load_module():
    spec = importlib.util.spec_from_file_location("fl_glob", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def universe(depth):
    out = []
    for d in range(1, depth + 1):
        out += ["/".join(c) for c in itertools.product(NAMES, repeat=d)]
    return out


def is_file_name(name):
    """名字带扩展名：最后一个点前面有不是点的字符，点后面全是 ASCII 字母数字、至少一个字母。"""
    stem, dot, ext = name.rpartition(".")
    return (bool(dot) and bool(stem.strip(".")) and not stem.endswith(".")
            and ext.isascii() and ext.isalnum() and any(c.isalpha() for c in ext))


def ref_match(pattern, path, fold=False, broad=False):
    """参照实现：pattern 是写界（可带结尾 /），path 是仓库内的文件路径。"""
    if fold:
        pattern, path = pattern.lower(), path.lower()
    is_dir = pattern.endswith("/")
    ps = [s for s in pattern.split("/") if s not in ("", ".")]
    literal = not any(c in "*?" for c in "".join(ps))
    if is_dir or (literal and (broad or not is_file_name(ps[-1]))):
        ps.append("**")
    fs = path.split("/")

    def seg_ok(p, name):
        return fnmatch.fnmatchcase(name, p.replace("[", "[[]"))

    @functools.lru_cache(maxsize=None)
    def rec(i, j):
        if i == len(ps):
            return j == len(fs)
        if ps[i] == "**":
            return any(rec(i + 1, k) for k in range(j, len(fs) + 1))
        return j < len(fs) and seg_ok(ps[i], fs[j]) and rec(i + 1, j + 1)

    return rec(0, 0)


def rand_pattern(rng):
    p = "/".join(rng.choice(SEGS) for _ in range(rng.randint(1, 4)))
    if rng.random() < 0.25:
        p += "/"
    return p


# 评审里复现过的形状一定在样本里
FIXED = ["**/x.md", "**/*.md", "**", "**/", "a/**/**/b", "**/**/x.md", "a/**/", "a/**/b/*.ts",
         "**/a/**/b", "[x]", "a/[x]/", "a", "a/", "A/b", "*/x.md", "a?/**", "x.md", "a/t.ts", "v.1", "x.md/"]


class GlobCrossCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fl = load_module()
        rng = random.Random(SEED)
        pats = list(FIXED)
        while len(pats) < 260:
            p = rand_pattern(rng)
            if p not in pats:
                pats.append(p)
        cls.patterns = pats
        cls.paths = universe(3)
        cls.ref_sets = {p: frozenset(f for f in cls.paths if ref_match(p, f)) for p in pats}
        cls.pairs = [(rng.choice(pats), rng.choice(pats)) for _ in range(4000)]

    def test_matches_file_agrees_with_reference(self):
        bad = []
        for broad in (False, True):
            for p in self.patterns:
                mine = frozenset(f for f in self.paths if self.fl.matches_file(p, f, fold=False, broad=broad))
                ref = self.ref_sets[p] if not broad else frozenset(f for f in self.paths if ref_match(p, f, broad=True))
                if mine != ref:
                    bad.append((broad, p, sorted(ref - mine)[:2], sorted(mine - ref)[:2]))
        self.assertEqual(bad[:8], [], "%d 个写界与参照不一致（broad, 写界, 漏配, 多配）" % len(bad))

    def test_overlap_agrees_with_reference(self):
        bad = []
        for p1, p2 in self.pairs:
            w = self.fl.overlap_example(p1, p2, fold=False)
            common = self.ref_sets[p1] & self.ref_sets[p2]
            if w is None:
                if common:
                    bad.append(("说不重叠，但有共同路径", p1, p2, sorted(common)[0]))
            elif not (ref_match(p1, w) and ref_match(p2, w)):
                bad.append(("给的例子不同时落在两边", p1, p2, w))
            if (self.fl.overlap_example(p2, p1, fold=False) is None) != (w is None):
                bad.append(("两个方向结论不同", p1, p2, w))
            if self.fl.patterns_overlap(p1, p2, fold=False) != (w is not None):
                bad.append(("patterns_overlap 与 overlap_example 不一致", p1, p2, w))
        self.assertEqual(bad[:8], [], "%d 处不一致" % len(bad))

    def test_case_insensitive_volume_agrees_with_reference(self):
        rng = random.Random(SEED + 1)
        pats = self.patterns[:120]
        paths = universe(2)
        ref = {p: frozenset(f for f in paths if ref_match(p, f, fold=True)) for p in pats}
        bad = []
        for p in pats:
            mine = frozenset(f for f in paths if self.fl.matches_file(p, f, fold=True))
            if mine != ref[p]:
                bad.append(("matches_file", p, sorted(ref[p] ^ mine)[:2]))
        for _ in range(1500):
            p1, p2 = rng.choice(pats), rng.choice(pats)
            w = self.fl.overlap_example(p1, p2, fold=True)
            if w is None and ref[p1] & ref[p2]:
                bad.append(("overlap 漏报", p1, p2))
            if w is not None and not (ref_match(p1, w, True) and ref_match(p2, w, True)):
                bad.append(("例子不成立", p1, p2, w))
        self.assertEqual(bad[:8], [], "%d 处不一致" % len(bad))

    def test_reviewed_counterexamples(self):
        fl = self.fl
        # AG-01 / B-01：以 **/ 开头、连续 **、dir/**/ 的写界原来永远匹配不上
        for pat, path in [("**/LEDGER.md", "LEDGER.md"), ("**/LEDGER.md", "a/LEDGER.md"),
                          ("**/*.ts", "src/app.ts"), ("**/package-lock.json", "apps/web/package-lock.json"),
                          ("a/**/**/b", "a/x/b"), ("a/**/**/b", "a/b"), ("apps/api/**/", "apps/api/users.py"),
                          ("**/", "x/y"), ("**/docs/**", "docs/a.md")]:
            self.assertTrue(fl.matches_file(pat, path, fold=False), (pat, path))
        self.assertTrue(fl.patterns_overlap("**/LEDGER.md", "a/**", fold=False))
        self.assertTrue(fl.patterns_overlap("**/*.md", "BOARD.md", fold=False))
        self.assertTrue(fl.patterns_overlap("**/package-lock.json", "apps/web/package-lock.json", fold=False))
        # B-02：不带结尾斜杠的目录覆盖它下面的全部；带扩展名的字面路径就是那个文件
        for a, b in [("apps/api", "apps/api/users.py"), ("migrations", "migrations/001.sql"), (".hq", ".hq/LEDGER.md"),
                     ("apps/api", "apps/*/src/**"), ("apps/api", "**/*.py"), ("packages/chart.js/", "packages/**/*.ts")]:
            self.assertTrue(fl.patterns_overlap(a, b, fold=False), (a, b))
        for a, b in [("BOARD.md", "**/*.ts"), ("src/index.ts", "src/**/*.test.ts"), (".hq/LEDGER.md", "**/*.json")]:
            self.assertFalse(fl.patterns_overlap(a, b, fold=False), (a, b))
        self.assertFalse(fl.matches_file("BOARD.md", "BOARD.md/x.ts", fold=False))
        self.assertTrue(fl.matches_file("BOARD.md", "BOARD.md/x.ts", fold=False, broad=True))
        # 不该重叠的仍然不重叠
        for a, b in [("src/a", "src/ab"), ("src/a/", "src/ab/x.py"), ("a/*.ts", "a/*.tsx"),
                     ("a/x*", "a/y*"), ("a/**/x.ts", "a/**/y.ts"), ("apps/*/src/**", "apps/web/test/**"),
                     ("*.md", "docs/README.md"), ("src/a/*", "src/a/b/c.py")]:
            self.assertFalse(fl.patterns_overlap(a, b, fold=False), (a, b))
        # 例子路径能直接给人看
        w = fl.overlap_example("**/LEDGER.md", "a/**", fold=False)
        self.assertTrue(w.startswith("a/") and w.endswith("LEDGER.md"), w)
        # compile_glob 生成的正则不再带 ^(?:.+/)?/ 这种永远匹配不上的写法
        self.assertIsNotNone(fl.compile_glob("**/LEDGER.md").match("LEDGER.md"))


if __name__ == "__main__":
    unittest.main()
