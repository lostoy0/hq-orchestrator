"""选档优化（2026-12-22）：思考深度按“档位 × 模型”查表，/hq --pack 自动补深度并提示弱模型，metrics 3j 交叉表。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "hq", "scripts")
sys.path.insert(0, SCRIPTS)
import tier_effort as te  # noqa: E402


def run(script, *args):
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, script)] + list(args), capture_output=True, text=True)


class RecommendTest(unittest.TestCase):
    def efforts(self, model, **kw):
        return [te.recommend(t, model, **kw)["effort"] for t in te.TIERS]

    def test_effort_depends_on_the_model(self):
        self.assertEqual(self.efforts("opus"), ["low", "low", "low", "medium", "medium"])
        self.assertEqual(self.efforts("claude-sonnet-5-6"), ["low", "low", "medium", "xhigh", "xhigh"])
        self.assertEqual(self.efforts("gpt-6.3-astra"), ["low", "medium", "medium", "high", "high"])
        self.assertEqual(self.efforts("gpt-6.2-sol"), ["medium", "medium", "xhigh", "xhigh", "xhigh"])
        self.assertEqual(self.efforts("gpt-6.2-sol", kind="docs")[0], "low")
        self.assertEqual(self.efforts("gemini-helium"), ["medium", "high", "xhigh", "xhigh", "xhigh"])
        self.assertEqual(self.efforts("gemini-helium", kind="docs")[0], "low")

    def test_opus_goes_to_high_only_when_stuck_on_t3_or_t4(self):
        self.assertEqual(self.efforts("opus", stuck=True), ["low", "low", "low", "high", "high"])
        for m in ("sonnet", "gpt-6.3-astra", "gemini-4-neon"):
            self.assertEqual(self.efforts(m, stuck=True), self.efforts(m), m)

    def test_fit_flags_models_too_weak_for_the_tier(self):
        self.assertFalse(te.recommend("T0", "haiku")["fit"])
        self.assertTrue(te.recommend("T0", "haiku", kind="research")["fit"])
        self.assertTrue(te.recommend("T2", "gpt-6.2-sol")["fit"])
        self.assertFalse(te.recommend("T3", "gpt-6.2-sol")["fit"])
        self.assertFalse(te.recommend("T4", "sonnet")["fit"])

    def test_name_forms_and_unknown_models(self):
        for m, fam in (("codex:gpt-6.3-astra", "gpt-astra"), ("anthropic/claude-opus-5-6#high", "opus"),
                       ("claude-opus-5-6[1m]", "opus"), ("gemini-helium-xhigh", "gemini-helium"),
                       ("claude-sonnet-5-5-medium", "claude-sonnet-5.5"), ("claude-opus-5-5", "claude-opus-5.5"),
                       ("deepseek-official/deepseek-flash", "deepseek-flash"), ("opencode/deepseek-v4.1-flash-free", "deepseek-flash"),
                       ("deepseek-v4-pro", "deepseek-pro"), ("kimi-code/k3.1-pro", "kimi-k3.1-pro"), ("k3.1-pro[1m]", "kimi-k3.1-pro"),
                       ("glm-5.3-flash", "glm-5.3-flash"), ("z/glm-5.3", "glm-5.3"), ("gemini-4-hydrogen-xhigh", "gemini-hydrogen"),
                       ("kimi-code/k3.2-flash", "kimi-k3.2-flash"), ("k3.2-flash[1m]", "kimi-k3.2-flash"),
                       ("z/glm-5.4", "glm-5.4"), ("qwen4-max", "qwen4-max"), ("qwen3.8-max", "qwen3.8-max"),
                       ("qwen4-max#xhigh", "qwen4-max"), ("qwen3.8-flash", None),
                       ("gemini-4-argon", "gemini-carbon"), ("opencode/big-pickle", None),
                       ("kimi-code/k3", None), ("gpt-7-sol", None), ("claude-opus-6", None)):
            self.assertEqual(te.recommend("T2", m)["family"], fam, m)
        r = te.recommend("T3", "kimi-code/k3")
        self.assertEqual((r["effort"], r["fit"]), ("medium", None))

    def test_efforts_stay_below_max(self):
        for f in te.FAMILIES:
            self.assertTrue(set(f[2]) <= {"low", "medium", "high", "xhigh"}, f[0])
        for m in ("deepseek-flash", "kimi-code/k3.1-pro"):          # these only accept low / high / max
            self.assertEqual(self.efforts(m), ["low", "high", "high", "high", "high"])

    def test_known_family_without_comparable_data_has_null_fit(self):
        r = te.recommend("T1", "deepseek-v4-pro", kind="docs")
        self.assertEqual((r["family"], r["fit"]), ("deepseek-pro", None))
        self.assertFalse(te.recommend("T1", "deepseek-v4-pro")["fit"])
        self.assertTrue(te.recommend("T1", "deepseek-flash")["fit"])
        self.assertFalse(te.recommend("T1", "kimi-code/k3.1-pro")["fit"])

    def test_data_checked_on_2026_12_28(self):
        # new models: composite scores only, so code is unknown and other work stops at T0
        for m in ("k3.2-flash", "glm-5.4", "qwen4-max", "gpt-6.1-terra"):
            self.assertIsNone(te.recommend("T0", m)["fit"], m)
            self.assertTrue(te.recommend("T0", m, kind="docs")["fit"], m)
            self.assertFalse(te.recommend("T1", m, kind="docs")["fit"], m)
        self.assertEqual(self.efforts("k3.2-flash"), ["high"] * 5)           # no code score: not low, not max
        self.assertEqual(self.efforts("k3.2-flash", kind="docs"), ["low", "high", "high", "high", "high"])
        self.assertTrue(te.recommend("T0", "grok-4.7", kind="docs")["fit"])
        self.assertFalse(te.recommend("T1", "grok-4.7", kind="docs")["fit"])
        # only a max score is left for GLM-5.3-Flash, and max alone does not count
        self.assertIsNone(te.recommend("T0", "glm-5.3-flash", kind="docs")["fit"])
        # retired on 2026-12-15, requests are routed to (and billed as) Carbon
        self.assertNotIn("gemini-argon", [f[0] for f in te.FAMILIES])
        self.assertEqual(self.efforts("gemini-4-argon"), self.efforts("gemini-4-carbon"))

    def test_every_family_is_documented(self):
        with open(os.path.join(ROOT, "skills", "hq", "references", "model-data.md"), encoding="utf-8") as f:
            doc = f.read()
        for f in te.FAMILIES:
            self.assertIn("`%s`" % f[0], doc)

    def test_cli(self):
        r = run("tier_effort.py", "--tier", "T1", "--model", "gpt-6.3-astra")
        self.assertEqual((r.returncode, json.loads(r.stdout)["effort"]), (0, "medium"))
        self.assertIn("| gpt-sol |", run("tier_effort.py", "--table").stdout)
        self.assertEqual(run("tier_effort.py", "--tier", "T1").returncode, 2)


class PlatformTest(unittest.TestCase):
    def picks(self, spec, **kw):
        return [(p["model"], p["effort"]) for p in (te.pick(t, spec, **kw) for t in te.TIERS)]

    def test_codex_and_antigravity_cover_every_tier(self):
        self.assertEqual(self.picks("codex"), [("gpt-6.2-sol", "medium"), ("gpt-6.2-sol", "medium"), ("gpt-6.2-sol", "xhigh"),
                                               ("gpt-6.3-astra", "high"), ("gpt-6.3-astra", "high")])
        self.assertEqual(self.picks("agy"), [("gemini-helium", "medium"), ("gemini-helium", "high"), ("gemini-helium", "xhigh"),
                                             ("gemini-4-neon", "xhigh"), ("gemini-4-neon", "xhigh")])
        self.assertEqual(self.picks("codex", kind="docs")[0], ("gpt-6-luna", "medium"))

    def test_claude_mapping(self):
        self.assertEqual(self.picks("claude"), [("sonnet", "low"), ("sonnet", "low"), ("opus", "low"),
                                                ("opus", "medium"), ("opus", "medium")])
        self.assertEqual(self.picks("claude", stuck=True)[3:], [("opus", "high")] * 2)
        for kind, model in (("research", "sonnet"), ("review", "sonnet"), ("docs", "haiku"), ("config", "haiku")):
            self.assertEqual(self.picks("claude", kind=kind)[0], (model, "low"), kind)
        self.assertEqual(self.picks("codex", kind="research")[0], ("gpt-6-luna", "medium"))      # other hosts unchanged
        self.assertEqual(te.pick("T2", "codex,claude")["model"], "opus")

    def test_list_picks_one_and_keeps_the_rest(self):
        for spec in ("codex,antigravity", " Antigravity , CODEX "):      # the order written does not matter
            got = [te.pick(t, spec) for t in te.TIERS]
            self.assertEqual([p["platform"] for p in got], ["codex", "codex", "codex", "codex", "antigravity"])
            self.assertTrue(all(len(p["alternates"]) == 1 and p["fit"] for p in got))

    def test_weak_candidates_come_last_but_are_kept(self):
        p = te.pick("T3", "kimi,deepseek,gpt-6.2-sol,opus")
        self.assertEqual((p["model"], p["effort"]), ("opus", "medium"))
        self.assertEqual([a["fit"] for a in p["alternates"]], [False] * 3)
        self.assertFalse(te.pick("T3", "kimi")["fit"])

    def test_what_counts_as_a_choice(self):
        for s in ("codex", "Claude", "dsh", "opus,codex", "cursor"):
            self.assertTrue(te.is_choice(s), s)
        for s in ("opus", "gpt-6.2-sol", "auto", "kimi-code/k3.1-pro", "some-model", ""):
            self.assertFalse(te.is_choice(s), s)
        for s in ("cursor", "codex,opencode", "auto,codex", ","):
            with self.assertRaises(ValueError):
                te.pick("T2", s)

    def test_kimi_examples_do_not_use_the_retiring_model(self):
        # kimi-for-coding-highspeed leaves Kimi Code on 2027-01-12
        for p in ("README.md", "README.zh-CN.md", "skills/hq/references/hosts/kimi.md"):
            with open(os.path.join(ROOT, p), encoding="utf-8") as f:
                self.assertNotIn("T0=kimi-code/kimi-for-coding-highspeed", f.read(), p)

    def test_platform_models_are_known_and_in_the_host_docs(self):
        docs = {"claude": "claude-code", "codex": "codex", "antigravity": "antigravity", "deepseek": "deepseek", "kimi": "kimi"}
        for plat, row in te.PLATFORMS.items():
            with open(os.path.join(ROOT, "skills", "hq", "references", "hosts", docs[plat] + ".md"), encoding="utf-8") as f:
                doc = f.read()
            for m in row[0] + row[1:]:
                self.assertIsNotNone(te.family_of(m), m)
                self.assertIn(m, doc, plat)

    def test_cli(self):
        r = run("tier_effort.py", "--tier", "T4", "--model", "codex,antigravity")
        self.assertEqual(json.loads(r.stdout)["alternates"][0]["model"], "gpt-6.3-astra")
        self.assertEqual(run("tier_effort.py", "--tier", "T1", "--model", "cursor").returncode, 2)
        for extra, want in ((["--stuck"], "high"), (["--risk", "2", "--hard-verify"], "medium")):   # old flags: accepted, no effect
            r = run("tier_effort.py", "--tier", "T4", "--model", "claude", *extra)
            self.assertEqual(json.loads(r.stdout)["effort"], want, r.stderr)


class PackTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = t.name
        with open(os.path.join(self.tmp, "b.md"), "w", encoding="utf-8") as f:
            f.write("## 目标\n加接口。\n")

    def plan(self, **batch):
        b = {"id": "S1", "title": "导出", "tasks": ["T-1"], "writes": ["api/**"], "brief": "b.md"}
        b.update(batch)
        p = os.path.join(self.tmp, "plan.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"repo": "git@github.com:acme/shop.git", "base_sha": "0123456789abcdef0123456789abcdef01234567",
                       "batches": [b]}, f)
        return p

    def header(self, **batch):
        r = run("federated-locks.py", "render-prompt", "--plan", self.plan(**batch), "--markdown")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split("①")[0]

    def test_missing_effort_is_filled_per_model(self):
        for tier, model, extra, want in (("T1", "gpt-6.3-astra", {}, "medium"), ("T2", "gpt-6.2-sol", {}, "xhigh"),
                                         ("T2", "opus", {}, "low"), ("T3", "opus", {}, "medium"),
                                         ("T3", "opus", {"risk": 2, "hard_verify": True}, "medium"),
                                         ("T4", "opus", {}, "medium"), ("T4", "claude", {"stuck": True}, "high"),
                                         ("T0", "gemini-helium", {"kind": "docs"}, "low")):
            h = self.header(tier=tier, model=model, **extra)
            self.assertIn("推荐 %s / %s" % ({"claude": "opus"}.get(model, model), want), h)
            self.assertNotIn("⚠", h)

    def test_card_uses_the_same_effort(self):
        r = run("federated-locks.py", "render-cards", "--plan", self.plan(tier="T3", model="gpt-6.3-astra"), "--markdown")
        self.assertIn("gpt-6.3-astra / high", r.stdout)

    def test_weak_model_and_odd_effort_are_flagged_not_changed(self):
        h = self.header(tier="T3", model="gpt-6.2-sol")
        self.assertIn("弱于 T3", h)
        h = self.header(tier="T1", model="gpt-6.3-astra", effort="low")
        self.assertIn("推荐 gpt-6.3-astra / low", h)
        self.assertIn("建议 medium", h)

    def test_platform_list_is_resolved_per_pack(self):
        h = self.header(tier="T2", model="codex,antigravity")
        self.assertIn("推荐 gpt-6.2-sol / xhigh", h)
        self.assertIn("备选：gemini-helium / xhigh", h)
        self.assertNotIn("⚠", h)
        h = self.header(tier="T4", model="codex,antigravity")
        self.assertIn("推荐 gemini-4-neon / xhigh", h)
        self.assertIn("付费账号", h)
        r = run("federated-locks.py", "render-cards", "--plan", self.plan(tier="T3", model="codex,antigravity"), "--markdown")
        self.assertIn("执行模型: gpt-6.3-astra / high", r.stdout)

    def test_platform_needs_a_tier_and_a_mapping(self):
        for b in ({"model": "codex"}, {"tier": "T1", "model": "cursor"}, {"tier": "T1", "model": "codex,auto"}):
            r = run("federated-locks.py", "render-prompt", "--plan", self.plan(**b), "--markdown")
            self.assertEqual(r.returncode, 2, b)
            self.assertIn("S1", r.stderr)

    def test_no_model_or_unknown_model(self):
        self.assertNotIn("推荐", self.header(tier="T2"))
        h = self.header(tier="T4", model="some-model")
        self.assertIn("some-model / high", h)
        self.assertNotIn("⚠", h)

    def test_bad_metadata_exits_2(self):
        for bad in ({"kind": "x"}, {"risk": 3}, {"risk": True}, {"hard_verify": "yes"}, {"stuck": 1}):
            r = run("federated-locks.py", "render-prompt", "--plan", self.plan(tier="T1", model="opus", **bad))
            self.assertEqual(r.returncode, 2, bad)


class KindModelTableTest(unittest.TestCase):
    def report(self, recs):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "r.jsonl"), "w", encoding="utf-8") as f:
                f.writelines(json.dumps(r) + "\n" for r in recs)
            js, md = run("metrics.py", d, "--format", "json"), run("metrics.py", d)
        self.assertEqual((js.returncode, md.returncode), (0, 0), js.stderr + md.stderr)
        return json.loads(js.stdout), md.stdout

    def test_same_model_is_split_by_kind(self):
        t = lambda i, kind, outcome: {"type": "task", "run_id": "r", "task_id": "t%d" % i, "kind": kind, "tier": "T3",
                                      "model": "opus", "effort": "medium", "attempts": 1, "review_outcome": outcome}
        rep, md = self.report([t(i, "code", "pass") for i in range(5)] + [t(9, "docs", "rework")])
        g = {x["key"]: x for x in rep["by_kind_model"]}
        self.assertEqual((g["code · opus/medium"]["n"], g["code · opus/medium"]["first_pass_rate"]), (5, 1))
        self.assertEqual((g["docs · opus/medium"]["n"], g["docs · opus/medium"]["first_pass_rate"]), (1, 0))
        sec = md.split("## 3j. ")[1].split("\n## ")[0]
        code, docs = (next(l for l in sec.splitlines() if l.startswith("| %s · " % k)) for k in ("code", "docs"))
        self.assertNotIn("样本不足", code)
        self.assertIn("样本不足", docs)

    def test_old_data_without_kind_hides_the_section(self):
        self.assertNotIn("3j.", self.report([{"type": "task", "run_id": "o", "task_id": "t"}])[1])


if __name__ == "__main__":
    unittest.main()
