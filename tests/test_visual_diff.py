"""visual-diff.mjs：连真实页面地址截图、改前 / 批准目标 / 改后对照（第 2 波 C2，视觉改动；AG-10、CX-11、CL-06）。

- compare 只用 Node 自带模块：两个（或三个）截图目录按文件名配对，报告没变、变了多少（像素占比和范围）、尺寸变了、
  改后缺的、新增的；给了批准目标目录时另报改后和目标差多少；可以出一页并排对照的 HTML。截图可以来自项目已有的工具。
- capture 连已经在跑的页面（http/https），按路由 × 视口 × 主题（可带角色的登录态）截图。要 Playwright：没装时退出码 3，
  不悄悄降级。CI 装了 Playwright（HQ_REQUIRE_PLAYWRIGHT=1），这里的走查用例在 CI 上必须真跑。
"""
import http.server
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_prototype import have_playwright  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "visual-diff.mjs")
HAVE_NODE = shutil.which("node") is not None


def png(path, w, h, color=(255, 255, 255, 255), dots=()):
    """An 8-bit RGBA PNG filled with color; dots = [(x, y, (r, g, b, a))]."""
    px = [[list(color) for _ in range(w)] for _ in range(h)]
    for x, y, c in dots:
        px[y][x] = list(c)
    raw = b"".join(b"\x00" + bytes(v for p in row for v in p) for row in px)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


# 本机的 Playwright 浏览器版本对不上时，可以设 HQ_PW_CHANNEL=chrome 用已装的 Chrome 跑截图用例（CI 不设）
CHANNEL = ["--channel", os.environ["HQ_PW_CHANNEL"]] if os.environ.get("HQ_PW_CHANNEL") else []


def run(*args, env=None, cwd=None):
    if args and args[0] == "capture" and "--channel" not in args:
        args = args + tuple(CHANNEL)
    r = subprocess.run(["node", SCRIPT, *args], capture_output=True, text=True, env=env, cwd=cwd, timeout=300)
    out = json.loads(r.stdout) if r.stdout.strip().startswith("{") else None
    return r.returncode, out, r.stdout + r.stderr


@unittest.skipUnless(HAVE_NODE, "需要 node")
class CompareTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.before, self.after, self.target = (os.path.join(self.tmp, x) for x in ("before", "after", "target"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def compare(self, *extra):
        return run("compare", "--before", self.before, "--after", self.after, "--format", "json", *extra)

    def test_identical_shots_are_unchanged(self):
        for d in (self.before, self.after):
            png(os.path.join(d, "home__anon__1440x900__light.png"), 8, 6)
        rc, out, log = self.compare()
        self.assertEqual(rc, 0, log)
        self.assertEqual(out["shots"][0]["status"], "unchanged")
        self.assertEqual(out["summary"]["unchanged"], 1)

    def test_changed_pixels_are_measured(self):
        png(os.path.join(self.before, "home.png"), 10, 10)
        png(os.path.join(self.after, "home.png"), 10, 10, dots=[(2, 3, (0, 0, 0, 255)), (5, 7, (0, 0, 0, 255))])
        rc, out, log = self.compare()
        self.assertEqual(rc, 0, log)
        s = out["shots"][0]
        self.assertEqual(s["status"], "changed")
        self.assertAlmostEqual(s["diff_ratio"], 0.02)
        self.assertEqual(s["diff_box"], {"x": 2, "y": 3, "w": 4, "h": 5})

    def test_tolerance_ignores_tiny_differences(self):
        png(os.path.join(self.before, "home.png"), 4, 4)
        png(os.path.join(self.after, "home.png"), 4, 4, dots=[(1, 1, (250, 255, 255, 255))])
        _, out, _ = self.compare("--tolerance", "8")
        self.assertEqual(out["shots"][0]["status"], "same_pixels")

    def test_size_change_is_reported(self):
        png(os.path.join(self.before, "home.png"), 10, 10)
        png(os.path.join(self.after, "home.png"), 10, 12)
        _, out, _ = self.compare()
        self.assertEqual(out["shots"][0]["status"], "size_changed")

    def test_missing_after_shot_fails(self):
        png(os.path.join(self.before, "home.png"), 4, 4)
        png(os.path.join(self.before, "settings.png"), 4, 4)
        png(os.path.join(self.after, "home.png"), 4, 4)
        png(os.path.join(self.after, "new-page.png"), 4, 4)
        rc, out, _ = self.compare()
        self.assertEqual(rc, 1)
        st = {s["name"]: s["status"] for s in out["shots"]}
        self.assertEqual(st["settings.png"], "missing_after")
        self.assertEqual(st["new-page.png"], "new")

    def test_target_comparison(self):
        png(os.path.join(self.before, "home.png"), 4, 4)
        png(os.path.join(self.after, "home.png"), 4, 4, color=(0, 0, 0, 255))
        png(os.path.join(self.target, "home.png"), 4, 4, color=(0, 0, 0, 255))
        rc, out, _ = self.compare("--target", self.target)
        self.assertEqual(rc, 0)
        s = out["shots"][0]
        self.assertEqual(s["status"], "changed")
        self.assertEqual(s["target_ratio"], 0)

    def test_html_report_puts_shots_side_by_side(self):
        png(os.path.join(self.before, "home.png"), 4, 4)
        png(os.path.join(self.after, "home.png"), 4, 4, color=(0, 0, 0, 255))
        png(os.path.join(self.target, "home.png"), 4, 4, color=(0, 0, 0, 255))
        rep = os.path.join(self.tmp, "report", "visual.html")
        rc, _, log = self.compare("--target", self.target, "--report", rep)
        self.assertEqual(rc, 0, log)
        html = open(rep, encoding="utf-8").read()
        for must in ("改前", "批准目标", "改后", 'src="../before/home.png"', 'src="../target/home.png"', 'src="../after/home.png"'):
            self.assertIn(must, html)

    def test_markdown_summary(self):
        png(os.path.join(self.before, "home.png"), 4, 4)
        png(os.path.join(self.after, "home.png"), 4, 4, color=(0, 0, 0, 255))
        r = subprocess.run(["node", SCRIPT, "compare", "--before", self.before, "--after", self.after],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("| home.png | 变了 | 100.00% |", r.stdout)

    def test_bad_arguments(self):
        self.assertEqual(run("compare", "--before", self.before)[0], 2)
        self.assertEqual(run("compare", "--before", os.path.join(self.tmp, "nope"), "--after", self.after)[0], 2)
        self.assertEqual(run("nonsense")[0], 2)


@unittest.skipUnless(HAVE_NODE, "需要 node")
class CaptureArgsTest(unittest.TestCase):
    def test_only_http_urls(self):
        with tempfile.TemporaryDirectory() as d:
            rc, _, log = run("capture", "--url", "file:///etc", "--routes", "/", "--out", d)
            self.assertEqual(rc, 2, log)

    def test_bad_viewport_and_theme(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run("capture", "--url", "http://127.0.0.1:9", "--routes", "/", "--out", d,
                                 "--viewports", "big")[0], 2)
            self.assertEqual(run("capture", "--url", "http://127.0.0.1:9", "--routes", "/", "--out", d,
                                 "--themes", "sepia")[0], 2)

    def test_without_playwright_exits_3(self):
        env = dict(os.environ)
        env.pop("NODE_PATH", None)
        with tempfile.TemporaryDirectory() as d:
            rc, _, log = run("capture", "--url", "http://127.0.0.1:9", "--routes", "/", "--out", d, env=env, cwd=d)
        self.assertEqual(rc, 3, log)
        self.assertIn("Playwright", log)
        self.assertNotIn("跳过", log)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@unittest.skipUnless(have_playwright(), "需要 node 和 playwright")
class CaptureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.site = os.path.join(self.tmp, "site")
        os.makedirs(self.site)
        self.page("a.html", "red")
        self.page("b.html", "green")
        handler = lambda *a, **k: QuietHandler(*a, directory=self.site, **k)  # noqa: E731
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def page(self, name, color):
        with open(os.path.join(self.site, name), "w", encoding="utf-8") as fh:
            fh.write("<!doctype html><style>body{background:%s;margin:0}@media (prefers-color-scheme: dark)"
                     "{body{background:#111}}</style><body><h1>%s</h1></body>" % (color, name))

    def capture(self, out, *extra):
        return run("capture", "--url", self.url, "--routes", "/a.html,/b.html", "--out", out,
                   "--viewports", "800x600,390x844", "--themes", "light,dark", "--format", "json", *extra)

    def test_routes_viewports_and_themes_then_compare(self):
        before, after = os.path.join(self.tmp, "before"), os.path.join(self.tmp, "after")
        rc, out, log = self.capture(before)
        self.assertEqual(rc, 0, log)
        self.assertEqual(len(out["shots"]), 8)
        names = sorted(os.listdir(before))
        self.assertIn("a-html__anon__800x600__light.png", names)
        self.assertIn("index.json", names)
        self.page("a.html", "blue")
        self.assertEqual(self.capture(after)[0], 0)
        rc, cmp_, log = run("compare", "--before", before, "--after", after, "--format", "json")
        self.assertEqual(rc, 0, log)
        st = {s["name"]: s["status"] for s in cmp_["shots"]}
        self.assertEqual(st["a-html__anon__800x600__light.png"], "changed")
        self.assertEqual(st["a-html__anon__800x600__dark.png"], "unchanged")
        self.assertEqual(st["b-html__anon__800x600__light.png"], "unchanged")

    def test_broken_route_fails(self):
        rc, out, log = run("capture", "--url", self.url, "--routes", "/a.html,/missing.html", "--out",
                           os.path.join(self.tmp, "x"), "--themes", "light", "--viewports", "800x600", "--format", "json")
        self.assertEqual(rc, 1, log)
        bad = [s for s in out["shots"] if not s["ok"]]
        self.assertEqual([s["route"] for s in bad], ["/missing.html"])
        self.assertEqual(bad[0]["status"], 404)

    def test_browser_that_cannot_start_exits_3(self):
        env = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=os.path.join(self.tmp, "no-browsers"))
        rc, _, log = run("capture", "--url", self.url, "--routes", "/a.html", "--out", os.path.join(self.tmp, "n"),
                         "--themes", "light", "--viewports", "800x600", "--channel", "chromium-nonexistent-x", env=env)
        self.assertEqual(rc, 2, log)  # an unknown channel is a bad argument
        if CHANNEL:
            self.skipTest("HQ_PW_CHANNEL 指定了已装浏览器，测不到缺浏览器")
        rc, _, log = run("capture", "--url", self.url, "--routes", "/a.html", "--out", os.path.join(self.tmp, "n"),
                         "--themes", "light", "--viewports", "800x600", env=env)
        self.assertEqual(rc, 3, log)
        self.assertIn("启动不了浏览器", log)

    def test_role_label_goes_into_the_name(self):
        state = os.path.join(self.tmp, "admin.json")
        with open(state, "w") as fh:
            json.dump({"cookies": [], "origins": []}, fh)
        rc, out, log = run("capture", "--url", self.url, "--routes", "/a.html", "--out", os.path.join(self.tmp, "r"),
                           "--themes", "light", "--viewports", "800x600", "--role", "admin", "--storage-state", state,
                           "--format", "json")
        self.assertEqual(rc, 0, log)
        self.assertEqual(out["shots"][0]["name"], "a-html__admin__800x600__light.png")


if __name__ == "__main__":
    unittest.main()
