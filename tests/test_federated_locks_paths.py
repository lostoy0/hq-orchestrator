"""federated-locks.py 写界的写法（2026-12-15 交叉评审 A1–A3 的命令行反例）。

- A1（AG-01、B-01）：以 `**/` 开头、连续 `**`、`dir/**/` 的写界原来永远匹配不上，独占和收敛文件保护静默失效
- A2（B-02）：不带结尾斜杠的目录被当成单个文件
- A3（B-07、B-14、CX-14、B-11、Codex 终审）：`[slug]` 被当通配符；大小写不同的同一文件、`packages/./billing/`
  不算重叠；卡片抄错的字段照单全收；git 给出的文件名被裁掉空白、反斜杠被改写
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "federated-locks.py")
GIT_ID = ["-c", "user.email=t@example.invalid", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


class PathFormsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.lockfile = os.path.join(self.tmp, "locks.json")
        # 大小写按卷处理：除专门测大小写的用例外，固定成区分大小写，CI 的两种系统结果一致
        self.env = dict(os.environ, HQ_FED_CASE="sensitive")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def cli(self, *args, rc=0, env=None):
        r = subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True, text=True,
                           env=env or self.env)
        self.assertEqual(r.returncode, rc, "args=%s\nstdout=%s\nstderr=%s" % (args, r.stdout, r.stderr))
        self.assertNotIn("Traceback", r.stderr)
        return r

    def js(self, *args, rc=0, env=None):
        return json.loads(self.cli(*args, rc=rc, env=env).stdout)

    def init(self, *extra, f=None):
        self.cli("init", "--file", f or self.lockfile, *extra)

    def lock(self, sid, writes="", conv="", rc=0, f=None, env=None):
        args = ["lock", "--file", f or self.lockfile, "--id", sid]
        if writes:
            args += ["--writes", writes]
        if conv:
            args += ["--convergent", conv]
        r = self.cli(*args, rc=rc, env=env)
        return json.loads(r.stdout) if r.stdout.strip().startswith("{") else None

    def types(self, d):
        return sorted({c["type"] for c in d["conflicts"]})

    def audit(self, sid, files, rc=0, f=None, env=None):
        return self.js("audit", "--file", f or self.lockfile, "--id", sid, "--files", files, rc=rc, env=env)

    def write_plan(self, obj, name="plan.json"):
        p = os.path.join(self.tmp, name)
        with open(p, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False)
        return p

    # ---- A1 ----
    def test_leading_globstar_scope_is_checked_against_hq_exclusive_files(self):
        self.init()
        d = self.lock("S1", "**/*.md", rc=1)          # 会碰到 BOARD.md、.hq/LEDGER.md
        self.assertEqual(self.types(d), ["hq_exclusive_violation"])
        self.lock("S2", "docs/*.md")
        d = self.lock("S3", "**/*.md", rc=1)          # 也和 S2 的 docs/*.md 重叠
        self.assertIn("write_overlap", self.types(d))
        self.lock("S4", "**/*.ts")
        self.assertTrue(self.audit("S4", "src/app.ts,app.ts,a/b/c.ts")["ok"])

    def test_leading_globstar_hq_exclusive_and_convergent_entries_protect(self):
        self.init("--hq-exclusive", "**/LEDGER.md")
        self.assertEqual(self.types(self.lock("A", "a/LEDGER.md", rc=1)), ["hq_exclusive_violation"])
        self.assertEqual(self.types(self.lock("B", "a/**", rc=1)), ["hq_exclusive_violation"])
        self.lock("C", "docs/*.txt")
        d = self.audit("C", "docs/LEDGER.md,docs/a.txt", rc=1)
        self.assertEqual(d["violations"], [{"file": "docs/LEDGER.md", "reason": "hq_exclusive"}])
        conv = os.path.join(self.tmp, "conv.json")
        self.init("--convergent", "**/package-lock.json", f=conv)
        d = self.lock("W", "apps/web/package-lock.json", rc=1, f=conv)
        self.assertEqual(self.types(d), ["undeclared_convergent"])
        self.lock("W", "apps/web/src/**", "apps/web/package-lock.json", f=conv)
        d = self.lock("A2", "apps/api/src/**", "apps/api/package-lock.json", rc=1, f=conv)
        self.assertEqual(self.types(d), ["convergent_conflict"])
        self.assertEqual(self.js("status", "--file", conv)["convergent_holders"], {"**/package-lock.json": "W"})

    def test_double_globstar_and_globstar_dir_scopes(self):
        self.init()
        self.lock("A", "apps/api/**/")
        self.assertEqual(self.types(self.lock("B", "apps/api/users.py", rc=1)), ["write_overlap"])
        self.assertTrue(self.audit("A", "apps/api/users.py,apps/api/v1/x.py")["ok"])
        self.lock("C", "lib/**/**/core")
        self.assertTrue(self.audit("C", "lib/x/core,lib/core")["ok"])
        self.assertEqual(self.types(self.lock("D", "lib/x/core", rc=1)), ["write_overlap"])

    # ---- A2 ----
    def test_bare_directory_means_the_file_or_everything_under_it(self):
        self.init()
        self.lock("S1", "apps/api")
        self.assertEqual(self.types(self.lock("S2", "apps/api/users.py", rc=1)), ["write_overlap"])
        self.assertEqual(self.types(self.lock("S3", "apps/api/*.ts", rc=1)), ["write_overlap"])
        self.assertTrue(self.audit("S1", "apps/api/users.py,apps/api/v1/a.py")["ok"])
        self.lock("S4", "apps/apix")                 # 只是前缀相同的兄弟目录，不算重叠
        self.lock("S5", "src/a")
        self.lock("S6", "src/ab/x.py")
        self.assertEqual(self.types(self.lock("S7", "apps/**/*.py", rc=1)), ["write_overlap"])

    def test_plain_path_with_a_file_extension_is_that_file(self):
        # 带扩展名的字面路径按文件处理：不会因为“它万一是个目录”就和上一级的通配写界互相冲突
        self.init()
        self.lock("S1", "src/index.ts")
        self.lock("S2", "src/**/*.test.ts")
        self.lock("S3", "**/*.py")                   # 默认独占清单（BOARD.md 等）都是文件，不冲突
        self.assertEqual(self.types(self.lock("S4", "**/*.json", rc=1)), ["hq_exclusive_violation"])  # 真碰到锁表
        # 独占文件反过来按宽的认：git 报出 BOARD.md/ 下面的文件，说明它其实是目录，照样算独占
        d = self.audit("S3", "BOARD.md/x.py", rc=1)
        self.assertEqual(d["violations"], [{"file": "BOARD.md/x.py", "reason": "hq_exclusive"}])
        self.js("unlock", "--file", self.lockfile, "--id", "S3")
        # 目录名本身带点的要写结尾 /；没写的，审计按文件认，越界会报出来而不是放过
        self.lock("C1", "packages/chart.js")
        d = self.audit("C1", "packages/chart.js/src/a.ts", rc=1)
        self.assertEqual(d["violations"], [{"file": "packages/chart.js/src/a.ts", "reason": "outside_scope"}])
        self.lock("C2", "packages/moment.js/")
        self.assertTrue(self.audit("C2", "packages/moment.js/src/a.ts")["ok"])
        self.assertEqual(self.types(self.lock("C3", "packages/**/*.ts", rc=1)), ["write_overlap"])

    def test_bare_directory_in_convergent_and_hq_exclusive_lists(self):
        self.init("--convergent", "migrations,openapi", "--hq-exclusive", ".hq,BOARD.md")
        self.assertEqual(self.types(self.lock("A", "migrations/0042_add_col.sql", rc=1)), ["undeclared_convergent"])
        self.lock("A", "src/a/**", "migrations")
        self.assertIn("convergent_conflict", self.types(self.lock("B", "src/b/**", "migrations/0042_drop_idx.sql", rc=1)))
        self.assertEqual(self.types(self.lock("C", ".hq/LEDGER.md", rc=1)), ["hq_exclusive_violation"])
        self.lock("D", "docs/**")
        d = self.audit("D", ".hq/notes.md", rc=1)
        self.assertEqual(d["violations"], [{"file": ".hq/notes.md", "reason": "hq_exclusive"}])
        st = self.js("status", "--file", self.lockfile)
        self.assertEqual(st["convergent_holders"]["migrations"], "A")

    # ---- A3：方括号按字面 ----
    def test_bracket_route_paths_are_literal(self):
        self.init()
        self.lock("S1", "app/blog/[slug]/page.tsx")
        self.assertTrue(self.audit("S1", "app/blog/[slug]/page.tsx")["ok"])
        d = self.audit("S1", "app/blog/s/page.tsx", rc=1)
        self.assertEqual(d["violations"], [{"file": "app/blog/s/page.tsx", "reason": "outside_scope"}])
        self.lock("S2", "app/shop/[id]/")
        self.assertTrue(self.audit("S2", "app/shop/[id]/page.tsx")["ok"])
        self.audit("S2", "app/shop/i/page.tsx", rc=1)
        self.lock("S3", "app/docs/[...all]/**")
        self.assertTrue(self.audit("S3", "app/docs/[...all]/page.tsx")["ok"])
        self.lock("S4", "app/shop/d/x.ts")            # 和 [id] 不是同一个目录
        self.assertEqual(self.types(self.lock("S5", "app/shop/[id]/edit.tsx", rc=1)), ["write_overlap"])

    # ---- A3：路径写法 ----
    def test_dot_segments_and_repeated_slashes_are_the_same_path(self):
        self.init()
        d = self.lock("D", "packages/./billing/")
        self.assertEqual(d["lock"]["writes"], ["packages/billing/"])
        self.assertEqual(self.types(self.lock("E", "packages/billing/", rc=1)), ["write_overlap"])
        self.assertEqual(self.types(self.lock("F", "packages//billing/./x.py", rc=1)), ["write_overlap"])
        self.assertTrue(self.audit("D", "packages/billing/bill.py")["ok"])
        self.lock("G", "../outside", rc=2)
        self.lock("G", "src/b/../a/x.py", rc=2)
        self.lock("G", "/abs/repo/x.py", rc=2)
        self.lock("G", "~/repo/src/x.py", rc=2)

    # ---- A3：大小写按卷 ----
    def test_case_follows_the_volume(self):
        ins = dict(self.env, HQ_FED_CASE="insensitive")
        self.init()
        self.lock("A", "docs/README.md", env=ins)
        self.assertEqual(self.types(self.lock("B", "docs/Readme.md", rc=1, env=ins)), ["write_overlap"])
        self.assertEqual(self.types(self.lock("C", "board.md", rc=1, env=ins)), ["hq_exclusive_violation"])
        self.assertTrue(self.audit("A", "DOCS/readme.md", env=ins)["ok"])
        self.assertTrue(self.js("status", "--file", self.lockfile, env=ins)["case_insensitive"])
        # 区分大小写的卷上它们是不同的文件
        self.lock("B", "docs/Readme.md")
        self.lock("C", "board.md")
        self.audit("A", "DOCS/readme.md", rc=1)
        self.assertFalse(self.js("status", "--file", self.lockfile)["case_insensitive"])

    def test_case_probe_matches_the_volume_it_runs_on(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("fl_case", SCRIPT)
        fl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fl)
        probe = os.path.join(self.tmp, "CaseProbe.json")
        with open(probe, "w") as fh:
            fh.write("{}")
        real = os.path.exists(os.path.join(self.tmp, "cASEpROBE.JSON"))   # 独立的判断：换了大小写还找得到
        old = os.environ.pop("HQ_FED_CASE", None)
        try:
            self.assertEqual(fl.case_insensitive_at(probe), real)
            self.assertEqual(fl.case_insensitive_at(os.path.join(self.tmp, "not-yet", "locks.json")), real)
            os.environ["HQ_FED_CASE"] = "insensitive"
            self.assertTrue(fl.case_insensitive_at(probe))
            os.environ["HQ_FED_CASE"] = "sensitive"
            self.assertFalse(fl.case_insensitive_at(probe))
        finally:
            os.environ.pop("HQ_FED_CASE", None)
            if old is not None:
                os.environ["HQ_FED_CASE"] = old

    # ---- A3：卡片抄错的字段 ----
    SLOPPY = [
        ("apps/api/**，packages/auth/**", "，"),
        ("apps/api/**、packages/auth/**", "、"),
        ("`apps/api/**`, `packages/auth/**`", "`"),
        ('"apps/api/**"', '"'),
        ("apps/api/\\*\\*", "\\*"),
        ("apps/api/** | 公共收敛文件: none", "|"),
        ("apps/api/**。", "。"),
        ("独占写界: apps/api/**", ":"),
        ("apps/{api,web}/**", "{"),
        ("apps/api/** packages/auth/**", "**"),
        ("apps/api/**; packages/auth/**", ";"),
        ("<写界>", "<"),
        ("src/**.ts", "**"),
    ]

    def test_card_copy_leftovers_are_rejected(self):
        self.init()
        before = open(self.lockfile, encoding="utf-8").read()
        for value, mark in self.SLOPPY:
            r = self.cli("lock", "--file", self.lockfile, "--id", "S1", "--writes", value, rc=2)
            self.assertIn(mark, r.stderr, value)
            self.cli("lock", "--file", self.lockfile, "--id", "S1", "--writes", "src/**",
                     "--convergent", value, rc=2)
        self.assertEqual(open(self.lockfile, encoding="utf-8").read(), before)
        # 计划 JSON、init 的清单同样检查
        p = self.write_plan([{"id": "S1", "writes": ["lib/{a,b}"]}])
        self.cli("check-plan", "--file", self.lockfile, "--plan", p, rc=2)
        p = self.write_plan({"hq_exclusive_files": ["`BOARD.md`"], "batches": [{"id": "S1", "writes": ["a/**"]}]})
        self.cli("check-plan", "--file", self.lockfile, "--plan", p, rc=2)
        self.cli("init", "--file", self.lockfile, "--convergent", "openapi/，migrations/", rc=2)
        # 合法的写法照常接受
        for i, value in enumerate(["apps/api/**, packages/auth/**", "my docs/", "文档/**", "app/[slug]/page.tsx",
                                   "{{cookiecutter.name}}/README.md", "src\\win\\path.py", "a b/c d.txt"]):
            self.lock("OK%d" % i, value)

    # ---- A3：git 给出的文件名原样保留 ----
    def git(self, repo, *args):
        r = subprocess.run(["git", "-C", repo] + GIT_ID + list(args), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def test_git_file_names_are_not_trimmed_or_rewritten(self):
        repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
        os.makedirs(os.path.join(repo, "src", "a"))
        with open(os.path.join(repo, "README.md"), "w") as fh:
            fh.write("x\n")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "base")
        base = self.git(repo, "rev-parse", "HEAD")
        for name in ("src/space ", "src/a\\b.py", "src/a/ok.py"):
            with open(os.path.join(repo, name), "w") as fh:
                fh.write("y\n")
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-qm", "work")
        self.init()
        self.lock("W", "src/space,src/a/**")
        d = self.js("audit", "--file", self.lockfile, "--id", "W", "--repo", repo, "--range", "%s..HEAD" % base,
                    rc=1)
        self.assertEqual(sorted(d["files"]), ["src/a/ok.py", "src/a\\b.py", "src/space "])
        self.assertEqual(sorted(v["file"] for v in d["violations"]), ["src/a\\b.py", "src/space "])
        # 文件清单也原样读：每行一个，或 git -z 的 NUL 分隔
        lst = os.path.join(self.tmp, "files.txt")
        with open(lst, "w", encoding="utf-8") as fh:
            fh.write("src/space \nsrc/a/ok.py\n")
        d = self.js("audit", "--file", self.lockfile, "--id", "W", "--files-file", lst, rc=1)
        self.assertEqual(d["violations"], [{"file": "src/space ", "reason": "outside_scope"}])
        with open(lst, "w", encoding="utf-8") as fh:
            fh.write("src/a/ok.py\0src/space\0")
        self.assertTrue(self.js("audit", "--file", self.lockfile, "--id", "W", "--files-file", lst)["ok"])
        # 工作区里未提交的同类文件名同样原样列出
        with open(os.path.join(repo, "src", "a", "tab\t.py"), "w") as fh:
            fh.write("z\n")
        d = self.js("audit", "--file", self.lockfile, "--id", "W", "--repo", repo, "--target", base,
                    "--candidate", "HEAD", rc=1)
        self.assertEqual(d["worktree"]["untracked"], ["src/a/tab\t.py"])


if __name__ == "__main__":
    unittest.main()
