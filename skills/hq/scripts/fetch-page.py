#!/usr/bin/env python3
"""Fetch a public web page through curl and print its title and plain text. Read-only.

  fetch-page.py <URL> [max chars, default 6000]

Why: in cloud sessions with a limited network policy, the host's built-in fetch tool (e.g. WebFetch) may not go
through the session's HTTPS proxy and fails to resolve hosts that curl can reach. Research sub-sessions open
sources with this script instead.

Only public http/https addresses: the URL and every redirect (followed one hop at a time, at most 10) are checked
before they are requested. Loopback, private, link-local, shared and other non-public addresses, local-only host
names (localhost, *.local, *.internal, single-label names), names embedding such an IPv4 (127.0.0.1.nip.io) and
odd IP spellings are refused. Without a proxy the host is resolved here and curl is pinned to the public addresses
among the results (refused if there are none; 198.18.0.0/15 from DNS counts as public because local proxy tools in
fake-ip mode hand those out). Through a proxy (http_proxy / https_proxy / all_proxy) the proxy resolves names, so
only the URL itself is checked. There is no switch to turn any of this off.

Exit codes: 0 fetched a complete page with text; 1 got a response but it cannot be used as a source (HTTP error,
empty text, transfer cut off or timed out, redirected to a login/verification page, looks like a CAPTCHA or
login wall, or a JavaScript-only shell; the NOTE line says why, partial text is printed only for diagnosis);
2 bad arguments; 3 network failure (no response); 4 refused: the URL or a redirect points at this machine,
a private network or a non-http(s) scheme (nothing is requested from that address).
"""
import html
import ipaddress
import os
import re
import socket
import subprocess
import sys
import time
import urllib.parse

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
TIMEOUT = 25            # seconds for the whole redirect chain
MAX_REDIRECTS = 10
REDIRECT_CODES = (301, 302, 303, 307, 308)
LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")
NUMERIC_HOST = re.compile(r"(0x[0-9a-f]*|[0-9]+)(\.(0x[0-9a-f]*|[0-9]+)){0,3}\.?", re.I)  # 127.1、0x7f000001、2130706433
EMBEDDED_V4 = re.compile(r"(?:^|[.-])([0-9]{1,3})[.-]([0-9]{1,3})[.-]([0-9]{1,3})[.-]([0-9]{1,3})(?=$|[.-])")  # 127.0.0.1.nip.io
# 本机代理软件 fake-ip 模式（Clash、Surge、sing-box 的默认段）给每个域名分配的假地址：连接实际由代理按域名转发。
# 只对“域名解析出来的地址”放行；网址里直接写这个段的地址照样拒绝。
FAKE_IP = ipaddress.ip_network("198.18.0.0/15")
CURL_ERRORS = {18: "连接提前断开，正文没传完", 28: "超时", 56: "接收数据时出错", 92: "HTTP/2 流出错", 23: "写入出错", 61: "解压出错"}
# 被重定向到这些路径或主机，多半是登录或验证页（只在发生了重定向时看）
LOGIN_PATH = re.compile(r"(^|/)(login|log-in|logon|signin|sign-in|sign_in|signup|sign-up|sso|passport|oauth2?|"
                        r"authorize|captcha|challenge)(/|\.|$)", re.I)
LOGIN_HOST = re.compile(r"^(login|passport|sso|auth|signin|accounts?)\.", re.I)
# 正文很短且出现这些字样：验证码、人机验证、登录墙
SHORT_PAGE = 1000
BLOCK_HINT = re.compile(r"just a moment|checking (your browser|if the site connection is secure)|attention required|"
                        r"verify (that )?you are (a )?human|are you a robot|captcha|security check|access denied|"
                        r"enable javascript and cookies|安全验证|人机验证|验证码|拖动滑块|访问验证|请先登录|"
                        r"登录后(查看|可见|继续|阅读)|仅对登录用户可见|(sign|log) in to (continue|view)|please (log|sign) in",
                        re.I)
# 正文几乎为空且页面是前端渲染的空壳
JS_SHELL = re.compile(r"<div\b[^>]*\bid=[\"']?(root|app|__next|__nuxt|svelte)\b|"
                      r"<noscript\b[^>]*>(?:(?!</noscript>).){0,500}?javascript", re.I | re.S)


def extract(raw):
    title = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
    body = re.sub(r"<(script|style|noscript|template|nav|title)\b[^>]*>.*?</\1\s*>", " ", raw, flags=re.S | re.I)
    body = re.sub(r"<br\s*/?>|</p>|</div>|</h\d>|</li>", "\n", body, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", " ", body))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    # 导航菜单（<nav>）上面已整块去掉；其余的行不按长度丢：价格、档位名、功能点这类短行就是要找的事实
    text = "\n".join(l.strip() for l in text.split("\n") if l.strip()).strip()
    return (html.unescape(title.group(1)).strip() if title else ""), text


def blocked_ip(ip):
    if ip.version == 6:
        v4 = ip.ipv4_mapped or (ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF) if int(ip) >> 32 == 0 else None)
        if v4 is not None and blocked_ip(v4):  # ::ffff:a.b.c.d、::a.b.c.d 按内嵌的 IPv4 判
            return True
    return (not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
            or ip.is_reserved or ip.is_unspecified)


def via_proxy(scheme):
    # curl 的规则：http 只认小写 http_proxy；https 认 https_proxy / HTTPS_PROXY；都可退回 all_proxy / ALL_PROXY。
    # 本脚本给 curl 的 --noproxy 只有 127.0.0.1,localhost（这两个本来就拒绝），所以环境里的 NO_PROXY 不起作用。
    names = ("http_proxy",) if scheme == "http" else ("https_proxy", "HTTPS_PROXY")
    return any(os.environ.get(n) for n in names + ("all_proxy", "ALL_PROXY"))


def check_url(url):
    """检查一跳要请求的网址。返回 (拒绝原因或 None, 额外传给 curl 的参数)。"""
    if re.search(r"[\s\\\x00-\x1f\x7f]", url):
        return "网址里有空白、反斜杠或控制字符", []
    try:
        p = urllib.parse.urlsplit(url)
        port = p.port
    except ValueError:
        return "网址解析不了（主机或端口写法不对）", []
    scheme = p.scheme.lower()
    if scheme not in ("http", "https"):
        return "不是 http/https 网址（%s）" % (p.scheme or "无协议"), []
    if "@" in p.netloc:
        return "网址里带用户名或密码（@）", []
    host = (p.hostname or "").rstrip(".")
    if not host:
        return "网址里没有主机名", []
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii").lower().rstrip(".")
        except UnicodeError:
            return "主机名写法不对：%s" % host, []
    port = port or (443 if scheme == "https" else 80)
    if NUMERIC_HOST.fullmatch(host) and re.search(r"(^|\.)0[0-9x]", host, re.I):
        return "%s 是非标准写法的 IP 地址" % host, []  # 0177.0.0.1、0x7f.1：老版本 Python 会按十进制解析，curl 按八/十六进制
    try:
        ip = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        ip = None
    if ip is not None:
        return ("%s 是本机或内网地址" % host if blocked_ip(ip) else None), []
    if NUMERIC_HOST.fullmatch(host):
        return "%s 是非标准写法的 IP 地址" % host, []
    if host == "localhost" or host.endswith(LOCAL_SUFFIXES) or "." not in host:
        return "主机名 %s 只在本机或内网有效" % host, []
    for m in EMBEDDED_V4.finditer(host):
        try:
            if blocked_ip(ipaddress.IPv4Address(".".join(m.groups()))):
                return "主机名 %s 里嵌着本机或内网地址" % host, []
        except ValueError:
            pass
    if via_proxy(scheme):
        return None, []  # 经代理：名字由代理解析，本机解析的结果不代表代理实际连到哪里
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return None, []  # 本机解析不了：curl 同样连不上，按“连不上”报
    addrs, bad = [], []
    for info in infos:
        a = str(info[4][0])
        try:
            aip = ipaddress.ip_address(a.split("%", 1)[0])
        except ValueError:
            aip = None
        if aip is None or (blocked_ip(aip) and not (aip.version == 4 and aip in FAKE_IP)):
            if a not in bad:
                bad.append(a)
        elif a not in addrs:
            addrs.append(a)
    if not addrs:
        return ("%s 只解析到本机或内网地址 %s" % (host, "、".join(bad)) if bad else None), []
    # 把 curl 钉在检查过的公网地址上：不让它自己再解析一次，拿到（或挑中）内网地址
    return None, ["--resolve", "%s:%d:%s" % (host, port, ",".join("[%s]" % a if ":" in a else a for a in addrs))]


def curl(url, pin, timeout):
    """请求一跳（不自动跟随重定向）。返回 (curl 退出码, HTTP 状态码, 重定向目标, 正文)。"""
    cmd = ["curl", "-s", "-g", "--compressed", "-m", str(timeout), "-A", UA, "--noproxy", "127.0.0.1,localhost",
           "--proto", "=http,https"] + pin + ["-w", "\n__HQ_META__%{http_code} %{redirect_url}", url]
    r = subprocess.run(cmd, capture_output=True)
    out = r.stdout.decode("utf-8", "replace")
    body, sep, meta = out.rpartition("\n__HQ_META__")  # 取最后一处：页面正文里伪造的标记在它前面
    if not sep:
        return r.returncode, 0, "", out
    code, _, redirect = meta.strip().partition(" ")
    return r.returncode, int(code) if code.isdigit() else 0, redirect.strip(), body


def unusable(title, text, raw, final, redirected):
    """拿到了完整页面但不能当来源的原因；没有就返回 None。"""
    if redirected:
        p = urllib.parse.urlsplit(final)
        if LOGIN_PATH.search(p.path) or LOGIN_HOST.match(p.hostname or ""):
            return "被重定向到登录或验证页面"
    if len(text) < SHORT_PAGE and BLOCK_HINT.search(title + "\n" + text):
        return "像是验证码、人机验证或登录墙页面"
    if len(text) < 200 and JS_SHELL.search(raw):
        return "正文几乎是空的，页面要靠 JavaScript 渲染"
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    usage = "用法: fetch-page.py <http(s) URL> [最多字符数，正整数]"
    if not argv or len(argv) > 2 or not re.match(r"^https?://", argv[0], re.I):
        print(usage, file=sys.stderr)
        return 2
    if len(argv) > 1 and not re.fullmatch(r"[1-9][0-9]*", argv[1]):
        print(usage, file=sys.stderr)
        return 2
    url, limit = argv[0], int(argv[1]) if len(argv) > 1 else 6000
    chain = [url]
    deadline = time.monotonic() + TIMEOUT
    while True:
        reason, pin = check_url(url)
        if reason:
            print("URL: %s | 拒绝：%s；只抓公开网址，没有发出这个请求" % (url, reason))
            if len(chain) > 1:
                print("REDIRECT: %s" % " -> ".join(chain))
            return 4
        left = deadline - time.monotonic()
        if left < 1:
            print("URL: %s | 连不上（重定向链超过 %d 秒）" % (url, TIMEOUT))
            return 3
        rc, code, redirect, raw = curl(url, pin, int(left))
        if code == 0:
            print("URL: %s | 连不上（网络策略拒绝或域名解析失败；curl 退出码 %d）" % (url, rc))
            return 3
        if rc != 0 or code not in REDIRECT_CODES or not redirect:
            break
        if len(chain) > MAX_REDIRECTS:
            print("URL: %s | HTTP: %d" % (url, code))
            print("REDIRECT: %s" % " -> ".join(chain))
            print("NOTE: 重定向超过 %d 次；不能当来源" % MAX_REDIRECTS)
            return 1
        url = redirect
        chain.append(url)
    title, text = extract(raw)
    if rc != 0:
        note = "传输没有完成（curl 退出码 %d：%s），下面的正文可能只有一部分，只供诊断" % (rc, CURL_ERRORS.get(rc, "传输出错"))
    else:
        note = unusable(title, text, raw, url, len(chain) > 1) if code < 400 and text else None
    print("URL: %s | HTTP: %d" % (url, code))
    if len(chain) > 1:
        print("REDIRECT: %s" % " -> ".join(chain))
    if note:
        print("NOTE: %s；不能当来源" % note)
    print("TITLE: %s" % title)
    print("TEXT: %s" % (text[:limit] if text else "(空：可能需要 JavaScript 渲染，或站点拒绝访问；不能当来源)"))
    return 0 if rc == 0 and code < 400 and text and not note else 1


if __name__ == "__main__":
    sys.exit(main())
