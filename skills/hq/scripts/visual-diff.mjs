#!/usr/bin/env node
// Visual changes on a real, already running app: screenshots by route × viewport × theme (× role), and a
// before / approved target / after comparison. Wave 2 C2; how to use it: skills/hq/references/recipes/visual.md.
//
//   node visual-diff.mjs capture --url <http(s) base url> --routes </a,/b | routes file> --out <dir>
//        [--viewports 1440x900,390x844] [--themes light,dark] [--role <name> --storage-state <file>]
//        [--wait <ms>] [--full-page] [--channel chrome|msedge] [--format md|json]
//   node visual-diff.mjs compare --before <dir> --after <dir> [--target <dir>] [--report <file.html>]
//        [--tolerance 0..255] [--format md|json]
//
// capture opens <url><route> for every route, viewport and theme (prefers-color-scheme) and writes
// <route>__<role|anon>__<WxH>__<theme>.png plus index.json into --out. It connects to whatever is already
// running (dev server, preview, staging): it never starts, builds or deploys anything. A routes file has one
// route per line (# comments). Signed-in roles: a Playwright storage state saved by the project (--storage-state).
// It needs Playwright and a browser it can launch (its own Chromium, or an installed Chrome/Edge with --channel):
// without them, exit 3 (a capability gap: install them or use the project's own screenshot tool; compare works on
// any two folders of PNGs with matching names). It never falls back to anything else quietly.
// compare needs only Node: shots are paired by file name. Status per shot: unchanged (same bytes), same_pixels
// (no pixel differs by more than --tolerance), changed (diff_ratio = share of differing pixels, diff_box = where),
// size_changed, missing_after (sampled before, not after), new (after only), unreadable (not an 8-bit
// non-interlaced PNG: only byte equality is known). With --target, target_ratio is how far after is from the
// approved target. --report writes one HTML page with before / target / after side by side, most changed first.
// A visual change is expected to change pixels: compare does not judge, a person reviews the differences.
//
// Exit codes: 0 done; 1 capture: a route failed (HTTP >= 400 or no response); compare: a before shot has no after
// shot or a shot could not be read; 2 bad arguments; 3 Playwright not available.
import { createRequire } from "node:module";
import { readFileSync, writeFileSync, existsSync, mkdirSync, statSync, readdirSync } from "node:fs";
import { join, resolve, dirname, relative, sep } from "node:path";
import { inflateSync } from "node:zlib";

const argv = process.argv.slice(2);
const cmd = argv.shift();
const opt = (name, dflt) => { const i = argv.indexOf(name); return i >= 0 ? argv.splice(i, 2)[1] : dflt; };
const flag = (name) => { const i = argv.indexOf(name); if (i >= 0) argv.splice(i, 1); return i >= 0; };
const USAGE = "用法: node visual-diff.mjs capture --url <http(s) 地址> --routes </a,/b | 路由文件> --out <目录>\n" +
  "        [--viewports 1440x900,390x844] [--themes light,dark] [--role <名> --storage-state <文件>] [--wait <毫秒>] [--full-page]\n" +
  "        [--channel chrome|msedge] [--format md|json]\n" +
  "      node visual-diff.mjs compare --before <目录> --after <目录> [--target <目录>] [--report <文件.html>] [--tolerance 0..255] [--format md|json]";
const bad = (msg) => { console.error((msg ? "错误: " + msg + "\n" : "") + USAGE); process.exit(2); };
const isDir = (p) => !!p && existsSync(p) && statSync(p).isDirectory();

if (cmd === "compare") process.exit(compare());
if (cmd === "capture") process.exit(await capture());
bad(cmd ? "不认识的子命令 " + cmd : "");

// ---- compare ----
function compare() {
  const before = opt("--before"), after = opt("--after"), target = opt("--target", null);
  const report = opt("--report", null), format = opt("--format", "md"), tol = Number(opt("--tolerance", "0"));
  if (!isDir(before) || !isDir(after) || (target && !isDir(target))) bad("--before、--after（和 --target）要是存在的目录");
  if (!["md", "json"].includes(format) || !(tol >= 0 && tol <= 255)) bad();
  const list = (d) => new Map(readdirSync(d).filter((f) => /\.png$/i.test(f)).sort().map((f) => [f, join(d, f)]));
  const B = list(before), A = list(after), T = target ? list(target) : new Map();
  const shots = [];
  for (const [name, bp] of B) {
    const s = { name, status: null, diff_ratio: null, diff_box: null };
    if (!A.has(name)) { s.status = "missing_after"; shots.push(s); continue; }
    const r = diff(bp, A.get(name), tol);
    Object.assign(s, r);
    if (T.has(name)) s.target_ratio = diff(A.get(name), T.get(name), tol).diff_ratio;
    shots.push(s);
  }
  for (const name of A.keys()) if (!B.has(name)) shots.push({ name, status: "new", diff_ratio: null, diff_box: null });
  const order = { missing_after: 0, unreadable: 1, size_changed: 2, changed: 3, new: 4, same_pixels: 5, unchanged: 6 };
  shots.sort((x, y) => order[x.status] - order[y.status] || (y.diff_ratio ?? 0) - (x.diff_ratio ?? 0) || (x.name < y.name ? -1 : 1));
  const summary = {};
  for (const s of shots) summary[s.status] = (summary[s.status] || 0) + 1;
  const res = { before: resolve(before), after: resolve(after), target: target ? resolve(target) : null, tolerance: tol, summary, shots };
  if (report) {
    mkdirSync(dirname(resolve(report)), { recursive: true });
    writeFileSync(report, html(res, dirname(resolve(report)), B, A, T));
    res.report = resolve(report);
  }
  if (format === "json") console.log(JSON.stringify(res, null, 2));
  else {
    const NAMES = { unchanged: "没变", same_pixels: "像素没变", changed: "变了", size_changed: "尺寸变了", missing_after: "改后缺这张",
      new: "新增", unreadable: "读不了像素" };
    const pct = (v) => v == null ? "-" : (v * 100).toFixed(2) + "%";
    console.log("# 截图对照\n\n改前 " + res.before + "；改后 " + res.after + (target ? "；批准目标 " + res.target : "") + "\n");
    console.log("| 截图 | 状态 | 差异像素 | 差异范围 | 和批准目标的差异 |\n|---|---|---|---|---|");
    for (const s of shots) {
      const box = s.diff_box ? `x${s.diff_box.x} y${s.diff_box.y} ${s.diff_box.w}×${s.diff_box.h}` : "-";
      console.log(`| ${s.name} | ${NAMES[s.status]} | ${pct(s.diff_ratio)} | ${box} | ${pct(s.target_ratio)} |`);
    }
    console.log("\n合计：" + Object.entries(summary).map(([k, v]) => NAMES[k] + " " + v).join("，") +
      "。差异要人看：改动本来就会改像素，脚本不判断对错。" + (res.report ? "\n并排对照：" + res.report : ""));
  }
  return shots.some((s) => s.status === "missing_after" || s.status === "unreadable") ? 1 : 0;
}

function diff(pa, pb, tol) {
  const a = readFileSync(pa), b = readFileSync(pb);
  if (a.equals(b)) return { status: "unchanged", diff_ratio: 0, diff_box: null };
  let A, B;
  try { A = decodePNG(a); B = decodePNG(b); } catch (e) { return { status: "unreadable", diff_ratio: null, diff_box: null, error: e.message }; }
  if (A.width !== B.width || A.height !== B.height)
    return { status: "size_changed", diff_ratio: null, diff_box: null, size_before: [A.width, A.height], size_after: [B.width, B.height] };
  let n = 0, x0 = Infinity, y0 = Infinity, x1 = -1, y1 = -1;
  for (let y = 0; y < A.height; y++) for (let x = 0; x < A.width; x++) {
    const i = (y * A.width + x) * 4;
    if (Math.max(Math.abs(A.data[i] - B.data[i]), Math.abs(A.data[i + 1] - B.data[i + 1]),
      Math.abs(A.data[i + 2] - B.data[i + 2]), Math.abs(A.data[i + 3] - B.data[i + 3])) > tol) {
      n++; x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y);
    }
  }
  if (!n) return { status: "same_pixels", diff_ratio: 0, diff_box: null };
  return { status: "changed", diff_ratio: n / (A.width * A.height), diff_box: { x: x0, y: y0, w: x1 - x0 + 1, h: y1 - y0 + 1 } };
}

// 8-bit, non-interlaced PNG (grey, RGB, grey+alpha, RGBA) -> RGBA. Screenshots from browsers are of this kind.
function decodePNG(buf) {
  if (buf.readUInt32BE(0) !== 0x89504e47) throw new Error("不是 PNG");
  let p = 8, w, h, depth, type, inter;
  const idat = [];
  while (p < buf.length) {
    const len = buf.readUInt32BE(p), t = buf.toString("ascii", p + 4, p + 8), d = buf.subarray(p + 8, p + 8 + len);
    if (t === "IHDR") { w = d.readUInt32BE(0); h = d.readUInt32BE(4); depth = d[8]; type = d[9]; inter = d[12]; }
    else if (t === "IDAT") idat.push(d);
    else if (t === "IEND") break;
    p += 12 + len;
  }
  const ch = { 0: 1, 2: 3, 4: 2, 6: 4 }[type];
  if (depth !== 8 || !ch || inter !== 0) throw new Error(`不支持的 PNG（位深 ${depth}、颜色类型 ${type}、隔行 ${inter}）`);
  const raw = inflateSync(Buffer.concat(idat)), stride = w * ch, px = Buffer.alloc(stride * h);
  for (let y = 0; y < h; y++) {
    const f = raw[y * (stride + 1)], row = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1)), o = y * stride;
    for (let i = 0; i < stride; i++) {
      const a = i >= ch ? px[o + i - ch] : 0, b = y ? px[o - stride + i] : 0, c = i >= ch && y ? px[o - stride + i - ch] : 0;
      let v = row[i];
      if (f === 1) v += a; else if (f === 2) v += b; else if (f === 3) v += (a + b) >> 1;
      else if (f === 4) { const q = a + b - c, pa = Math.abs(q - a), pb = Math.abs(q - b), pc = Math.abs(q - c); v += pa <= pb && pa <= pc ? a : pb <= pc ? b : c; }
      px[o + i] = v & 255;
    }
  }
  const data = Buffer.alloc(w * h * 4);
  for (let i = 0; i < w * h; i++) {
    const s = i * ch, g = px[s];
    if (ch === 1) data.set([g, g, g, 255], i * 4);
    else if (ch === 2) data.set([g, g, g, px[s + 1]], i * 4);
    else if (ch === 3) data.set([px[s], px[s + 1], px[s + 2], 255], i * 4);
    else data.set(px.subarray(s, s + 4), i * 4);
  }
  return { width: w, height: h, data };
}

function html(res, base, B, A, T) {
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const src = (m, name) => m.has(name) ? `<img src="${esc(relative(base, m.get(name)).split(sep).join("/"))}">` : "<em>无</em>";
  const pct = (v) => v == null ? "-" : (v * 100).toFixed(2) + "%";
  const rows = res.shots.map((s) => `<tr><td>${esc(s.name)}<br>${esc(s.status)} ${pct(s.diff_ratio)}` +
    `${s.target_ratio != null ? "<br>和目标差 " + pct(s.target_ratio) : ""}</td><td>${src(B, s.name)}</td>` +
    (T.size ? `<td>${src(T, s.name)}</td>` : "") + `<td>${src(A, s.name)}</td></tr>`).join("\n");
  return `<!doctype html><meta charset="utf-8"><title>截图对照</title><style>body{font:14px sans-serif;margin:16px}` +
    `table{border-collapse:collapse}td,th{border:1px solid #ccc;padding:6px;vertical-align:top}img{max-width:420px}</style>` +
    `<h1>截图对照</h1><table><tr><th>截图</th><th>改前</th>${T.size ? "<th>批准目标</th>" : ""}<th>改后</th></tr>\n${rows}</table>\n`;
}

// ---- capture ----
async function capture() {
  const url = opt("--url"), routesOpt = opt("--routes"), out = opt("--out"), format = opt("--format", "md");
  const viewports = opt("--viewports", "1440x900,390x844").split(",").map((x) => x.trim()).filter(Boolean);
  const themes = opt("--themes", "light,dark").split(",").map((x) => x.trim()).filter(Boolean);
  const role = opt("--role", null), stateFile = opt("--storage-state", null), wait = Number(opt("--wait", "300"));
  const fullPage = flag("--full-page"), channel = opt("--channel", null);
  if (channel && !["chrome", "msedge", "chrome-beta", "msedge-beta"].includes(channel)) bad("--channel 只能是 chrome、msedge（及 -beta）");
  if (!url || !/^https?:\/\/[^/\s]+/i.test(url)) bad("--url 要是 http 或 https 地址（连已经在跑的页面，脚本不启动、不部署）");
  if (!routesOpt || !out || !["md", "json"].includes(format) || !(wait >= 0)) bad();
  if (!viewports.length || viewports.some((v) => !/^\d+x\d+$/.test(v))) bad("--viewports 写成 1440x900,390x844");
  if (!themes.length || themes.some((t) => !["light", "dark", "no-preference"].includes(t))) bad("--themes 只能是 light、dark、no-preference");
  if (stateFile && !existsSync(stateFile)) bad("--storage-state 文件不存在：" + stateFile);
  if (role && !/^[\w.-]+$/.test(role)) bad("--role 只用字母、数字、点、横线、下划线");
  const routes = (existsSync(routesOpt) && statSync(routesOpt).isFile()
    ? readFileSync(routesOpt, "utf8").split("\n").map((l) => l.replace(/#.*/, "").trim())
    : routesOpt.split(",").map((x) => x.trim())).filter(Boolean).map((r) => r.startsWith("/") ? r : "/" + r);
  if (!routes.length) bad("--routes 没有路由");
  const pw = loadPlaywright();
  if (!pw) {
    console.error("能力缺口：没有找到 Playwright（require('playwright') 失败），截不了图。补救：装 Playwright（npm i -D playwright 后 " +
      "npx playwright install chromium），或用项目已有的截图工具截改前改后两组同名 PNG，再用 compare 对照。");
    return 3;
  }
  mkdirSync(out, { recursive: true });
  const slug = (r) => (r.replace(/^\/+|\/+$/g, "").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "root");
  const base = url.replace(/\/+$/, "");
  let browser;
  try {
    browser = await pw.chromium.launch(channel ? { channel } : {});
  } catch (e) {
    console.error("能力缺口：有 Playwright，但启动不了浏览器（" + String(e.message || e).split("\n")[0].slice(0, 200) + "）。补救：" +
      "npx playwright install chromium，或用 --channel chrome 用已装的 Chrome，或用项目已有的截图工具截两组同名 PNG 再 compare。");
    return 3;
  }
  const shots = [];
  try {
    for (const v of viewports) {
      const [width, height] = v.split("x").map(Number);
      for (const theme of themes) {
        const ctx = await browser.newContext({ viewport: { width, height }, colorScheme: theme, deviceScaleFactor: 1,
          ...(stateFile ? { storageState: stateFile } : {}) });
        const page = await ctx.newPage();
        let errs = [];
        page.on("console", (m) => { if (m.type() === "error") errs.push(m.text().slice(0, 300)); });
        page.on("pageerror", (e) => errs.push(String(e.message || e).slice(0, 300)));
        for (const route of routes) {
          errs = [];
          const name = `${slug(route)}__${role || "anon"}__${v}__${theme}.png`;
          const s = { name, route, url: base + route, viewport: v, theme, role: role || null, status: null, ok: false, errors: [] };
          try {
            const resp = await page.goto(base + route, { waitUntil: "load", timeout: 30000 });
            s.status = resp ? resp.status() : null;
            if (wait) await page.waitForTimeout(wait);
            await page.screenshot({ path: join(out, name), fullPage });
            s.ok = !!resp && resp.status() < 400;
          } catch (e) {
            s.errors.push(String(e.message || e).split("\n")[0].slice(0, 300));
          }
          s.errors.push(...errs);
          shots.push(s);
        }
        await ctx.close();
      }
    }
  } finally {
    await browser.close();
  }
  const res = { url: base, routes, viewports, themes, role: role || null, out: resolve(out), shots };
  writeFileSync(join(out, "index.json"), JSON.stringify(res, null, 2) + "\n");
  const failed = shots.filter((s) => !s.ok);
  if (format === "json") console.log(JSON.stringify(res, null, 2));
  else {
    console.log(`截图 ${shots.length} 张（路由 ${routes.length} × 视口 ${viewports.length} × 主题 ${themes.length}${role ? "，角色 " + role : ""}），` +
      `写在 ${res.out}；打不开的 ${failed.length} 个。`);
    for (const s of failed) console.log(`- ${s.route} ${s.viewport} ${s.theme}：HTTP ${s.status ?? "无响应"} ${s.errors.join("；")}`);
    for (const s of shots.filter((x) => x.ok && x.errors.length)) console.log(`- 控制台报错 ${s.name}：${s.errors.join("；")}`);
  }
  return failed.length ? 1 : 0;
}

function loadPlaywright() {
  for (const b of [import.meta.url, join(process.cwd(), "noop.js")]) {
    try { return createRequire(b)("playwright"); } catch { /* try next */ }
  }
  return null;
}
