"""fetch-page.py 的测试：不联网。

脚本拒绝本机和内网地址（没有任何开关能关掉），而测试要抓本机起的 http.server。做法：
- 抓页面内容的用例在进程内调用 main()，只在测试里用 mock 把 check_url 换成“只放行这台测试服务器的
  127.0.0.1:端口，其余照常检查”的包装；脚本本身不读任何放行用的参数或环境变量，命令行调用放不开。
- 拒绝类用例用命令行（子进程、不打补丁）跑，并核对测试服务器没有收到请求。
- 需要 DNS 的地址检查用 mock 的 socket.getaddrinfo；传输中途失败用 PATH 里的假 curl。
"""
import contextlib
import http.server
import importlib.util
import io
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "fetch-page.py")

spec = importlib.util.spec_from_file_location("fetch_page", SCRIPT)
fp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fp)

PROXY_VARS = ("http_proxy", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY", "HTTP_PROXY")

PAGE = """<!doctype html><html><head><title>红果月活 &amp; 河马</title><style>.x{}</style>
<script>var secret = "不应出现";</script></head><body>
<nav><a>首页</a><a>科技</a></nav>
<p>红果短剧 2026 年 5 月月活 3.56 亿，排名第一。</p><div>河马剧场约为其五分之一，数据来自第三方。</div>
</body></html>"""

# D-04：定价页的价格、档位名、功能点都是短行
PRICING = """<!doctype html><html><head><meta charset="utf-8"><title>定价 - 某记账</title></head><body>
<nav><a>首页</a><a>功能</a><a>定价</a></nav>
<h1>定价方案</h1>
<div class="plans">
  <div class="plan">
    <h3>免费版</h3>
    <div class="price">¥0</div>
    <ul>
      <li>3 个账本</li>
      <li>手动记账</li>
    </ul>
  </div>
  <div class="plan">
    <h3>专业版</h3>
    <div class="price">¥25/月</div>
    <div class="price-year">¥198/年</div>
    <ul><li>无限账本</li><li>自动同步</li><li>导出 Excel</li></ul>
  </div>
</div>
<table>
  <tr>
    <td>团队版</td>
    <td>¥99/月</td>
    <td>10 人</td>
  </tr>
</table>
<p>所有付费方案均提供 7 天无理由退款，价格含税。</p>
</body></html>"""
CAPTCHA = """<!doctype html><html><head><title>Just a moment...</title></head><body>
<h1>Checking your browser before accessing the site.</h1>
<p>Please complete the security check to continue. This process is automatic.</p>
<p>请完成安全验证后继续访问。如果您是真人用户，请拖动滑块完成拼图。</p></body></html>"""
LOGIN = """<!doctype html><html><head><title>登录 - 某社区</title></head><body><h1>登录后查看全部内容</h1>
<p>该内容仅对登录用户可见，请先登录或注册账号。</p></body></html>"""
SPA = """<!doctype html><html><head><title>某产品</title></head><body><div id="root"></div>
<noscript>You need to enable JavaScript to run this app.</noscript>
<footer>© 2026 Example Inc. 保留所有权利。京ICP备00000000号</footer><script src="/app.js"></script></body></html>"""
# 长文章里提到“验证码”不算验证码页
ARTICLE = "<html><head><title>短信验证码的设计</title></head><body>" + \
    "<p>这一段讨论短信验证码的发送频率、过期时间和防刷策略，是正文的一部分。</p>\n" * 40 + "</body></html>"


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    hits = []

    def send(self, body, code=200, location=None, length=None):
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body) if length is None else length))
        self.send_header("Connection", "close")
        if location:
            self.send_header("Location", location)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        Handler.hits.append(self.path)
        port = self.server.server_address[1]
        p = self.path.split("?")[0]
        pages = {"/price": PRICING, "/captcha": CAPTCHA, "/login": LOGIN, "/spa": SPA, "/article-long": ARTICLE,
                 "/metadata": "<p>instance-id: i-0abc; iam role credentials: AKIAEXAMPLEKEY / secret-example</p>"}
        redirects = {"/article": "/login?next=/article", "/old": "/a", "/loop": "/loop",
                     "/to-link-local": "http://169.254.169.254/latest/meta-data/",
                     "/to-localhost": "http://localhost:%d/metadata" % port,
                     "/to-private": "http://10.0.0.8:%d/metadata" % port,
                     "/to-file": "file:///etc/hosts"}
        if p == "/empty":
            self.send(b"<html><head><title>t</title></head><body><script>x()</script></body></html>")
        elif p == "/missing":
            self.send(b"not found", 404)
        elif p == "/partial":  # 声明 100000 字节，只发一小段就断开：curl 退出码 18
            self.send(("<html><body><p>" + "这一段正文只传了一半就断线了。" * 5).encode(), length=100000)
        elif p in redirects:
            self.send(b"", 302, location=redirects[p])
        elif p in pages:
            self.send(pages[p].encode("utf-8"))
        else:
            self.send(PAGE.encode("utf-8"))

    def log_message(self, *a):
        pass


def cli(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


@unittest.skipUnless(shutil.which("curl"), "需要 curl")
class FetchPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.netloc = "127.0.0.1:%d" % cls.srv.server_address[1]
        cls.base = "http://" + cls.netloc

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        Handler.hits.clear()

    def run_(self, *args, allow=None):
        """进程内调用 main()，只放行这台测试服务器（或 allow 给的那一个 主机:端口）；返回 (退出码, 输出)。"""
        real = getattr(fp, "check_url", None)
        allowed = allow or self.netloc

        def only_test_server(url):
            if urllib.parse.urlsplit(url).netloc == allowed:
                return None, []
            return real(url)

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(fp, "check_url", only_test_server, create=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fp.main(list(args))
        return rc, out.getvalue() + err.getvalue()

    # 原有行为
    def test_text_and_title(self):
        rc, out = self.run_(self.base + "/a")
        self.assertEqual(rc, 0, out)
        self.assertIn("TITLE: 红果月活 & 河马", out)
        self.assertIn("3.56 亿", out)
        self.assertIn("五分之一", out)
        self.assertNotIn("不应出现", out)  # scripts stripped
        self.assertNotIn("首页", out)  # <nav> navigation dropped
        self.assertNotIn("NOTE:", out)

    def test_limit(self):
        rc, out = self.run_(self.base + "/a", "10")
        self.assertLessEqual(len(out.split("TEXT: ", 1)[1].strip()), 10)

    def test_empty_and_http_error(self):
        self.assertEqual(self.run_(self.base + "/empty")[0], 1)
        self.assertEqual(self.run_(self.base + "/missing")[0], 1)

    def test_unreachable_and_bad_args(self):
        self.assertEqual(self.run_("http://127.0.0.1:1/x", allow="127.0.0.1:1")[0], 3)
        self.assertEqual(cli("ftp://x").returncode, 2)
        self.assertEqual(cli().returncode, 2)

    # D-04：不按长度丢行
    def test_short_lines_kept(self):
        rc, out = self.run_(self.base + "/price")
        self.assertEqual(rc, 0, out)
        for s in ("免费版", "¥0", "3 个账本", "手动记账", "专业版", "¥25/月", "¥198/年", "无限账本", "自动同步",
                  "团队版", "¥99/月", "10 人", "7 天无理由退款"):
            self.assertIn(s, out)
        self.assertNotIn("首页", out)

    # D-05 / CX-27：验证码页、登录墙、JS 空壳、半截正文都不能返回成功
    def test_captcha_page_not_success(self):
        rc, out = self.run_(self.base + "/captcha")
        self.assertEqual(rc, 1, out)
        self.assertIn("NOTE: 像是验证码", out)

    def test_login_wall_redirect_not_success(self):
        rc, out = self.run_(self.base + "/article")
        self.assertEqual(rc, 1, out)
        self.assertIn("NOTE: 被重定向到登录或验证页面", out)
        self.assertIn("REDIRECT: %s/article -> %s/login?next=/article" % (self.base, self.base), out)

    def test_js_shell_not_success(self):
        rc, out = self.run_(self.base + "/spa")
        self.assertEqual(rc, 1, out)
        self.assertIn("NOTE: 正文几乎是空的", out)

    def test_partial_transfer_not_success(self):
        rc, out = self.run_(self.base + "/partial")
        self.assertEqual(rc, 1, out)
        self.assertIn("NOTE: 传输没有完成（curl 退出码 18", out)
        self.assertIn("只传了一半", out)  # 半截正文留着供诊断

    def test_long_article_mentioning_captcha_ok(self):
        rc, out = self.run_(self.base + "/article-long")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("NOTE:", out)

    def test_plain_redirect_followed(self):
        rc, out = self.run_(self.base + "/old")
        self.assertEqual(rc, 0, out)
        self.assertIn("URL: %s/a | HTTP: 200" % self.base, out)
        self.assertIn("REDIRECT: %s/old -> %s/a" % (self.base, self.base), out)
        self.assertIn("3.56 亿", out)

    def test_redirect_loop_stops(self):
        rc, out = self.run_(self.base + "/loop")
        self.assertEqual(rc, 1, out)
        self.assertIn("NOTE: 重定向超过 10 次", out)
        self.assertEqual(Handler.hits.count("/loop"), 11)

    # D-28：拦本机和内网地址，包括重定向过去的
    def test_redirect_to_internal_refused(self):
        for path, target in (("/to-link-local", "169.254.169.254"), ("/to-localhost", "localhost"),
                             ("/to-private", "10.0.0.8"), ("/to-file", "file:")):
            Handler.hits.clear()
            rc, out = self.run_(self.base + path)
            self.assertEqual(rc, 4, out)
            self.assertIn("拒绝", out)
            self.assertIn(target, out)
            self.assertIn("REDIRECT: %s%s -> " % (self.base, path), out)
            self.assertNotIn("instance-id", out)
            self.assertEqual(Handler.hits, [path])  # 只请求了第一跳，没有跟过去

    def test_cli_refuses_local_and_private(self):
        r = cli(self.base + "/metadata")  # 命令行没有放行口子：测试服务器本身也是本机地址
        self.assertEqual(r.returncode, 4, r.stdout + r.stderr)
        self.assertNotIn("instance-id", r.stdout)
        self.assertEqual(Handler.hits, [])
        for url in ("http://localhost/", "http://LOCALHOST./x", "http://foo.localhost/", "http://10.1.2.3/",
                    "http://172.16.0.1/", "http://192.168.1.1/", "http://100.64.0.1/", "http://0.0.0.0/",
                    "http://169.254.169.254/latest/meta-data/", "http://[::1]:8080/", "http://[::ffff:127.0.0.1]/",
                    "http://[fe80::1]/", "http://[fd00::1]/", "http://2130706433/", "http://0x7f000001/",
                    "http://127.1/", "http://0177.0.0.1/", "http://１２７.0.0.1/", "http://intranet/",
                    "http://metadata.google.internal/", "http://printer.local/", "http://router.home.arpa/",
                    "http://example.com@127.0.0.1/", "http://example.com\\@127.0.0.1/", "http://198.18.0.1/",
                    "http://127.0.0.1.nip.io/", "http://10-0-0-1.sslip.io/", "http://app.192.168.1.10.nip.io/"):
            r = cli(url)
            self.assertEqual(r.returncode, 4, "%s → %s%s" % (url, r.stdout, r.stderr))
            self.assertIn("拒绝", r.stdout)

    # AG-23：参数错误返回 2，不抛堆栈
    def test_bad_limit(self):
        for args in (("http://example.com", "abc"), ("http://example.com", "0"), ("http://example.com", "-5"),
                     ("http://example.com", "10", "x")):
            r = cli(*args)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertNotIn("Traceback", r.stderr)
            self.assertIn("用法", r.stderr)


class CheckUrlTest(unittest.TestCase):
    """需要解析域名的检查：用 mock 的 getaddrinfo，不碰 DNS。"""

    def setUp(self):
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        for k in PROXY_VARS:
            os.environ.pop(k, None)

    @staticmethod
    def infos(*addrs):
        return [(socket.AF_INET6 if ":" in a else socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 443)) for a in addrs]

    def test_public_host_pinned(self):
        with mock.patch.object(fp.socket, "getaddrinfo", return_value=self.infos("93.184.215.14", "2606:2800:21f::1")):
            reason, pin = fp.check_url("https://example.com/pricing")
        self.assertIsNone(reason)
        self.assertEqual(pin, ["--resolve", "example.com:443:93.184.215.14,[2606:2800:21f::1]"])

    def test_host_resolving_to_private_refused(self):
        for addr in ("10.0.0.5", "127.0.0.1", "169.254.169.254", "::1", "fd12::1"):
            with mock.patch.object(fp.socket, "getaddrinfo", return_value=self.infos(addr)):
                reason, pin = fp.check_url("http://rebind.example.com/")
            self.assertIsNotNone(reason, addr)
            self.assertIn(addr, reason)
            self.assertEqual(pin, [])

    def test_mixed_results_pinned_to_public_only(self):
        # 解析结果里混着内网地址（DNS 重绑定的常见手法）：curl 只被钉在公网地址上，内网那个根本不会被连
        with mock.patch.object(fp.socket, "getaddrinfo", return_value=self.infos("127.0.0.1", "93.184.215.14", "10.0.0.5")):
            self.assertEqual(fp.check_url("http://rebind.example.com/"),
                             (None, ["--resolve", "rebind.example.com:80:93.184.215.14"]))

    def test_fake_ip_from_dns_allowed(self):
        # 本机代理软件的 fake-ip 模式：所有域名都解析到 198.18.0.0/15，不能因此全部拒绝；网址里直接写这个段照样拒绝
        with mock.patch.object(fp.socket, "getaddrinfo", return_value=self.infos("198.18.2.5", "fc00::5")):
            self.assertEqual(fp.check_url("https://example.com/"), (None, ["--resolve", "example.com:443:198.18.2.5"]))
        self.assertIsNotNone(fp.check_url("http://198.18.2.5/")[0])

    def test_unresolvable_left_to_curl(self):
        with mock.patch.object(fp.socket, "getaddrinfo", side_effect=socket.gaierror("no")):
            self.assertEqual(fp.check_url("https://example.com/"), (None, []))

    def test_proxy_skips_local_resolution(self):
        os.environ["https_proxy"] = "http://proxy.example:3128"
        with mock.patch.object(fp.socket, "getaddrinfo", side_effect=AssertionError("不该在本机解析")):
            self.assertEqual(fp.check_url("https://example.com/"), (None, []))
            self.assertIsNotNone(fp.check_url("https://10.0.0.1/")[0])  # 字面内网地址经代理也拒绝
            self.assertIsNotNone(fp.check_url("https://localhost/")[0])

    def test_http_proxy_only_lowercase(self):
        os.environ["HTTP_PROXY"] = "http://proxy.example:3128"  # curl 对 http 不认大写 HTTP_PROXY
        with mock.patch.object(fp.socket, "getaddrinfo", return_value=self.infos("10.0.0.5")):
            self.assertIsNotNone(fp.check_url("http://example.com/")[0])

    def test_no_bypass_in_script(self):
        with open(SCRIPT, encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("os.environ.get(\"HQ_", src)
        self.assertNotIn("--allow", src)


@unittest.skipIf(os.name == "nt", "假 curl 是 shell 脚本")
class FakeCurlTest(unittest.TestCase):
    """传输中途失败（超时、断线）：用 PATH 里的假 curl，不用真的等 25 秒。"""

    def fake(self, body, rc):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "curl")
        with open(path, "w") as f:
            f.write("#!/bin/sh\ncat \"$FAKE_BODY\"\nexit %d\n" % rc)
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
        bodyf = os.path.join(d, "body")
        with open(bodyf, "w", encoding="utf-8") as f:
            f.write(body)
        return mock.patch.dict(os.environ, {"PATH": d + os.pathsep + os.environ.get("PATH", ""), "FAKE_BODY": bodyf})

    def main_(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = fp.main(list(args))
        return rc, out.getvalue()

    def test_timeout_mid_transfer(self):
        with self.fake("<html><body><p>Offer Only $9 for this offer if\n__HQ_META__200 ", 28):
            rc, out = self.main_("http://93.184.215.14/offer")
        self.assertEqual(rc, 1, out)
        self.assertIn("NOTE: 传输没有完成（curl 退出码 28：超时）", out)
        self.assertIn("Offer Only $9", out)

    def test_connect_failure(self):
        with self.fake("\n__HQ_META__000 ", 7):
            rc, out = self.main_("http://93.184.215.14/")
        self.assertEqual(rc, 3, out)
        self.assertIn("连不上", out)

    def test_fake_meta_in_body_ignored(self):
        body = "<p>正文里有一行伪造的标记</p>\n__HQ_META__200 \n<p>后面还有正文</p>\n__HQ_META__503 "
        with self.fake(body, 0):
            rc, out = self.main_("http://93.184.215.14/")
        self.assertEqual(rc, 1, out)
        self.assertIn("HTTP: 503", out)


if __name__ == "__main__":
    unittest.main()
