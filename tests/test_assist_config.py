import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "hq", "scripts", "assist-config.py")
CATALOG = os.path.join(ROOT, "tests", "fixtures", "codex-models", "catalog.json")
TEMPLATE = os.path.join(ROOT, "skills", "hq", "references", "playbook-template.md")


class AssistConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "hq")
        self.proj = os.path.join(self.tmp, "p")
        os.makedirs(self.proj)
        # A codex that is not on PATH and no cache: only --catalog gives a catalog.
        self.env = dict(os.environ, HQ_HOME=self.home, CODEX_HOME=os.path.join(self.tmp, "nocodex"),
                        PATH=os.path.dirname(sys.executable) + os.pathsep + "/usr/bin" + os.pathsep + "/bin")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_(self, *args, rc=0):
        r = subprocess.run([sys.executable, SCRIPT] + list(args), capture_output=True, text=True, env=self.env)
        self.assertEqual(r.returncode, rc, r.stdout + r.stderr)
        return r

    def js(self, *args, rc=0):
        return json.loads(self.run_(*args, "--json", rc=rc).stdout)

    def playbook(self):
        with open(os.path.join(self.proj, ".hq", "PLAYBOOK.md"), encoding="utf-8") as f:
            return f.read()

    def test_models_lists_visible_with_efforts_and_retirement(self):
        d = self.js("models", "--catalog", CATALOG)
        slugs = [m["slug"] for m in d["models"]]
        self.assertNotIn("m-hidden", slugs)
        old = next(m for m in d["models"] if m["slug"] == "m-small-old")
        self.assertEqual(old["replaced_by"], "m-small")
        self.assertEqual(next(m for m in d["models"] if m["slug"] == "m-big")["efforts"], ["medium", "high", "xhigh"])

    def test_suggest_maps_classes_and_fits_effort(self):
        t = self.js("suggest", "--catalog", CATALOG)["tiers"]
        self.assertEqual(t["T0"]["model"], "m-small")          # retiring m-small-old skipped
        self.assertEqual(t["T1"]["model"], "m-main")
        self.assertEqual(t["T2"], {"model": "m-main", "effort": "xhigh", "basis": t["T2"]["basis"]})
        self.assertEqual(t["T3"]["model"], "m-big")
        self.assertEqual(t["T4"]["effort"], "high")
        mm = self.run_("suggest", "--catalog", CATALOG, "--model-map").stdout.strip()
        # each model with the effort it gets (v0.24.6 printed models only, and render.sh fell back to tiers.tsv)
        self.assertEqual(mm, "T0=m-small#low,T1=m-main#medium,T2=m-main#xhigh,T3=m-big#high,T4=m-big#high")

    def test_no_catalog_exits_4(self):
        self.run_("models", rc=4)
        self.run_("suggest", "--cli", "claude", rc=4)

    def test_user_level_applies_to_project_from_template(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--auto-models", "--catalog", CATALOG)
        os.makedirs(os.path.join(self.proj, ".hq"))
        shutil.copy(TEMPLATE, os.path.join(self.proj, ".hq", "PLAYBOOK.md"))   # use: [] + <模型> placeholders
        d = self.js("show", "--project", self.proj)
        eff = d["effective"]
        self.assertEqual(eff["use"], ["codex"])
        self.assertEqual(eff["profiles"]["codex"]["models"], {"T0": "m-small", "T1": "m-main", "T2": "m-main"})
        self.assertEqual(eff["profiles"]["codex"]["effort"]["T2"], "xhigh")
        self.assertEqual(d["sources"]["use"], "user")

    def test_project_overrides_and_off(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--auto-models", "--catalog", CATALOG)
        self.run_("set", "--scope", "project", "--project", self.proj, "--max-tier", "T1",
                  "--profile", "codex", "--models", "T2=m-big")
        pb = self.playbook()
        self.assertIn("cost_weight:", pb)                      # rest of the template kept
        self.assertEqual(pb.count("\nassist:"), 1)
        eff = self.js("show", "--project", self.proj)["effective"]
        self.assertEqual(eff["max_tier"], "T1")
        self.assertEqual(eff["profiles"]["codex"]["models"], {"T0": "m-small", "T1": "m-main", "T2": "m-big"})
        self.run_("set", "--scope", "project", "--project", self.proj, "--use", "off")
        self.assertEqual(self.js("show", "--project", self.proj)["effective"]["use"], "off")
        self.assertIn("assist: 关闭", self.run_("check", "--project", self.proj).stdout)

    def test_auto_models_does_not_overwrite(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--profile", "codex", "--models", "T0=m-main", "--effort", "T0=medium",
                  "--auto-models", "--catalog", CATALOG)
        p = self.js("show", "--project", self.proj)["effective"]["profiles"]["codex"]
        self.assertEqual(p["models"]["T0"], "m-main")
        self.assertEqual(p["effort"]["T0"], "medium")
        self.assertEqual(p["models"]["T1"], "m-main")

    def test_check_flags_bad_model_effort_and_retiring(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--profile", "codex",
                  "--models", "T0=m-small-old,T1=nope,T2=m-big", "--effort", "T2=low", "--catalog", CATALOG, "--force")
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG, rc=1)
        text = " ".join(d["errors"])
        self.assertIn("nope", text)
        self.assertIn("不支持思考深度 low", text)
        self.assertTrue(any("下线" in w for w in d["warnings"]))

    def test_set_refuses_bad_model_without_force(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--profile", "codex", "--models", "T0=nope",
                  "--catalog", CATALOG, rc=1)
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.yaml")))

    def test_check_fills_missing_models(self):
        self.run_("set", "--scope", "user", "--use", "codex")
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG)
        self.assertTrue(d["ok"])
        self.assertEqual(d["fills"]["codex"]["T0"]["model"], "m-small")

    def test_env_file_permission(self):
        ef = os.path.join(self.tmp, "kimi.env")
        with open(ef, "w") as f:
            f.write("X=1\n")
        os.chmod(ef, 0o644)
        self.run_("set", "--scope", "user", "--use", "kimi", "--profile", "kimi", "--cli", "claude", "--env-file", ef,
                  "--models", "T0=k,T1=k,T2=k")
        self.assertIn("600", " ".join(self.js("check", "--project", self.proj, rc=1)["errors"]))
        os.chmod(ef, 0o600)
        self.assertTrue(self.js("check", "--project", self.proj)["ok"])

    def test_bad_args(self):
        self.run_("set", "--scope", "user", "--max-tier", "T5", rc=2)
        self.run_("set", "--scope", "user", "--models", "T0=a", rc=2)
        self.run_("set", "--scope", "user", "--profile", "codex", "--models", "T5=a", rc=2)
        self.run_("set", "--scope", "user", "--profile", "codex", "--effort", "T5=high", rc=2)
        self.run_("set", "--scope", "user", "--profile", "codex", "--effort", "T0=huge", rc=2)
        self.run_("set", "--scope", "user", "--profile", "codex", "--models", "T0=a b", rc=2)

    def test_show_lists_tiers_with_source(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--auto-models", "--catalog", CATALOG)
        self.run_("set", "--scope", "project", "--project", self.proj, "--profile", "codex", "--models", "T2=m-big",
                  "--effort", "T2=high", "--catalog", CATALOG)
        out = self.run_("show", "--project", self.proj).stdout
        self.assertRegex(out, r"T0\s+m-small\s+low\s+用户级")
        self.assertRegex(out, r"T2\s+m-big\s+high\s+项目级")
        self.assertIn("T3、T4", out)

    def test_unconfigured_profile_says_what_to_add(self):
        r = self.run_("set", "--scope", "user", "--use", "moonshot", rc=1)
        self.assertIn("--profile moonshot --cli claude --env-file", r.stderr)
        self.env["HQ_HOME"] = os.path.join(self.tmp, "empty")
        self.assertIn("没有配置", self.run_("show", "--project", self.proj).stdout)

    def test_insert_into_playbook_without_assist(self):
        os.makedirs(os.path.join(self.proj, ".hq"))
        with open(os.path.join(self.proj, ".hq", "PLAYBOOK.md"), "w", encoding="utf-8") as f:
            f.write("# PB\n\n## 授权\n\n```yaml\nmerge_default: ask\n```\n\n## 项目事实\n")
        self.run_("set", "--scope", "project", "--project", self.proj, "--use", "codex", "--profile", "codex",
                  "--models", "T0=m-small", "--catalog", CATALOG)
        pb = self.playbook()
        self.assertLess(pb.index("merge_default"), pb.index("assist:"))
        self.assertLess(pb.index("assist:"), pb.index("## 项目事实"))
        self.assertEqual(self.js("show", "--project", self.proj)["effective"]["profiles"]["codex"]["models"], {"T0": "m-small"})


    # ---------- T3 opt-in (calibration.md rule 10, v0.15.0) ----------

    def test_default_max_tier_still_t2(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--auto-models", "--catalog", CATALOG)
        eff = self.js("show", "--project", self.proj)["effective"]
        self.assertNotIn("max_tier", eff)
        self.assertNotIn("T3", eff["profiles"]["codex"]["models"])
        out = self.run_("show", "--project", self.proj).stdout
        self.assertIn("最多承接到 T2", out)
        self.assertIn("T3、T4 和所有审核始终由主宿主做", out)
        self.assertNotRegex(out, r"\n  T3 ")
        self.assertNotIn("T3", self.js("check", "--project", self.proj, "--catalog", CATALOG)["fills"].get("codex", {}))
        self.assertIn("≤T2", self.run_("check", "--project", self.proj, "--catalog", CATALOG).stdout)

    def test_set_and_check_accept_t3_with_model_and_effort(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--auto-models", "--catalog", CATALOG)
        self.run_("set", "--scope", "user", "--max-tier", "T3", "--profile", "codex", "--models", "T3=m-big",
                  "--effort", "T3=xhigh", "--catalog", CATALOG)
        eff = self.js("show", "--project", self.proj)["effective"]
        self.assertEqual(eff["max_tier"], "T3")
        self.assertEqual(eff["profiles"]["codex"]["models"]["T3"], "m-big")
        self.assertEqual(eff["profiles"]["codex"]["effort"]["T3"], "xhigh")
        self.assertEqual(eff["profiles"]["codex"]["models"]["T2"], "m-main")       # lower tiers kept
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG)
        self.assertTrue(d["ok"], d)
        self.assertIn("≤T3", self.run_("check", "--project", self.proj, "--catalog", CATALOG).stdout)
        out = self.run_("show", "--project", self.proj).stdout
        self.assertIn("最多承接到 T3", out)
        self.assertRegex(out, r"T3\s+m-big\s+xhigh\s+用户级")
        self.assertIn("T4 和所有审核始终由主宿主做", out)
        self.assertNotIn("T3、T4 和", out)

    def test_t3_effort_checked_against_catalog(self):
        # m-big supports medium/high/xhigh only: low is refused, a model outside the catalog too.
        r = self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T3", "--profile", "codex",
                      "--models", "T3=m-big", "--effort", "T3=low", "--auto-models", "--catalog", CATALOG, rc=1)
        self.assertIn("T3 的模型 m-big 不支持思考深度 low", r.stderr)
        r = self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T3", "--profile", "codex",
                      "--models", "T3=nope", "--auto-models", "--catalog", CATALOG, rc=1)
        self.assertIn("T3 的模型 nope 不在 codex 的模型目录里", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.home, "config.yaml")))
        # m-main supports xhigh too; m-small does not.
        self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T3", "--profile", "codex",
                  "--models", "T3=m-small", "--effort", "T3=xhigh", "--auto-models", "--catalog", CATALOG, rc=1)

    def test_codex_client_mode_efforts_follow_catalog(self):
        # ultra / persistent are Codex client modes (codex-cli 0.177.3): accepted only where the catalog lists them.
        cat = os.path.join(self.tmp, "cat-modes.json")
        lv = lambda *e: [{"effort": x} for x in e]
        with open(cat, "w") as fh:
            json.dump({"models": [
                {"slug": "m-astra", "visibility": "list", "description": "Our most capable model.",
                 "supported_reasoning_levels": lv("low", "medium", "high", "xhigh", "max", "ultra", "persistent")},
                {"slug": "m-luna", "visibility": "list", "description": "Fast and affordable model for easier tasks.",
                 "supported_reasoning_levels": lv("low", "medium", "high", "xhigh", "max")}]}, fh)
        self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T3", "--profile", "codex",
                  "--models", "T3=m-astra", "--effort", "T3=persistent", "--auto-models", "--catalog", cat)
        r = self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T3", "--profile", "codex",
                      "--models", "T3=m-luna", "--effort", "T3=ultra", "--auto-models", "--catalog", cat, rc=1)
        self.assertIn("T3 的模型 m-luna 不支持思考深度 ultra", r.stderr)

    def test_t3_auto_models_picks_strong_model_for_codex(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T3", "--auto-models", "--catalog", CATALOG)
        p = self.js("show", "--project", self.proj)["effective"]["profiles"]["codex"]
        self.assertEqual(p["models"]["T3"], "m-big")
        self.assertEqual(p["effort"]["T3"], "high")
        # Without --auto-models, check recommends T3 at run time.
        self.env["HQ_HOME"] = os.path.join(self.tmp, "h2")
        self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T3")
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG)
        self.assertTrue(d["ok"])
        self.assertEqual(d["fills"]["codex"]["T3"]["model"], "m-big")

    def test_t3_other_cli_requires_model(self):
        r = self.run_("set", "--scope", "user", "--use", "kimi", "--max-tier", "T3", "--profile", "kimi", "--cli", "claude",
                      "--models", "T0=k,T1=k,T2=k", rc=1)
        self.assertIn("max_tier 是 T3，但 T3 没填模型", r.stderr)
        self.run_("set", "--scope", "user", "--use", "kimi", "--max-tier", "T3", "--profile", "kimi", "--cli", "claude",
                  "--models", "T0=k,T1=k,T2=k,T3=k2", "--auto-models")
        self.assertTrue(self.js("check", "--project", self.proj)["ok"])
        self.run_("set", "--scope", "user", "--max-tier", "T2")
        self.assertNotIn("T3", " ".join(self.js("check", "--project", self.proj)["errors"]))

    def test_check_rejects_t5_written_by_hand(self):
        os.makedirs(self.home)
        with open(os.path.join(self.home, "config.yaml"), "w", encoding="utf-8") as f:
            f.write("assist:\n  use: [codex]\n  max_tier: T5\n")
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG, rc=1)
        self.assertIn("max_tier 只能是 T0、T1、T2、T3、T4", " ".join(d["errors"]))

    def test_project_t3_in_playbook(self):
        self.run_("set", "--scope", "project", "--project", self.proj, "--use", "codex", "--max-tier", "T3",
                  "--profile", "codex", "--models", "T3=m-big", "--effort", "T3=xhigh", "--auto-models", "--catalog", CATALOG)
        pb = self.playbook()
        self.assertIn("  max_tier: T3", pb)
        self.assertIn("T3: m-big", pb)
        self.assertTrue(self.js("check", "--project", self.proj, "--catalog", CATALOG)["ok"])

    def test_template_does_not_pin_max_tier(self):
        # New template: placeholder <T2>; PLAYBOOKs from the old template: `max_tier: T2  # …只能是 T0、T1 或 T2`.
        self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T3", "--auto-models", "--catalog", CATALOG)
        os.makedirs(os.path.join(self.proj, ".hq"))
        pb = os.path.join(self.proj, ".hq", "PLAYBOOK.md")
        shutil.copy(TEMPLATE, pb)
        self.assertEqual(self.js("show", "--project", self.proj)["effective"]["max_tier"], "T3")
        with open(TEMPLATE, encoding="utf-8") as f:
            old = f.read()
        old = re.sub(r"(?m)^  max_tier: .*$", "  max_tier: T2            # 辅助最多承接到哪一档，只能是 T0、T1 或 T2", old)
        with open(pb, "w", encoding="utf-8") as f:
            f.write(old)
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG)
        self.assertEqual(d["effective"]["max_tier"], "T3")
        self.assertFalse(any("覆盖了用户级" in w for w in d["warnings"]))
        # A project value set on purpose still wins, and check/show say so.
        self.run_("set", "--scope", "project", "--project", self.proj, "--max-tier", "T1", "--catalog", CATALOG)
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG)
        self.assertEqual(d["effective"]["max_tier"], "T1")
        self.assertTrue(any("max_tier: T1 覆盖了用户级的 T3" in w for w in d["warnings"]))
        self.assertIn("覆盖了用户级", self.run_("show", "--project", self.proj).stdout)

    def test_template_does_not_pin_effort(self):
        # New template: <low>/<medium> placeholders; PLAYBOOKs from the old template carry concrete defaults
        # right under placeholder models. Neither may hide the user-level efforts.
        self.run_("set", "--scope", "user", "--use", "codex", "--profile", "codex",
                  "--models", "T0=m-main,T1=m-main,T2=m-main", "--effort", "T0=medium,T1=high,T2=xhigh", "--catalog", CATALOG)
        want = {"T0": "medium", "T1": "high", "T2": "xhigh"}
        os.makedirs(os.path.join(self.proj, ".hq"))
        pb = os.path.join(self.proj, ".hq", "PLAYBOOK.md")
        shutil.copy(TEMPLATE, pb)
        self.assertEqual(self.js("show", "--project", self.proj)["effective"]["profiles"]["codex"]["effort"], want)
        with open(TEMPLATE, encoding="utf-8") as f:
            old = re.sub(r"(?m)^      effort: \{T0: <medium>.*$", "      effort: {T0: low, T1: low, T2: medium}", f.read())
        self.assertIn("      effort: {T0: low, T1: low, T2: medium}\n", old)
        with open(pb, "w", encoding="utf-8") as f:
            f.write(old)
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG)
        self.assertEqual(d["effective"]["profiles"]["codex"]["effort"], want)
        self.assertFalse(any("覆盖了用户级" in w for w in d["warnings"]))
        out = self.run_("show", "--project", self.proj).stdout
        self.assertRegex(out, r"T1\s+m-main\s+high\s+用户级")
        # The same values set on purpose (models filled in too) are a choice: they win, and show/check say so.
        self.run_("set", "--scope", "project", "--project", self.proj, "--profile", "codex", "--effort", "T1=low",
                  "--catalog", CATALOG)
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG)
        self.assertEqual(d["effective"]["profiles"]["codex"]["effort"]["T1"], "low")
        self.assertTrue(any("思考深度覆盖了用户级：T1=low（用户级 high）" in w for w in d["warnings"]))
        out = self.run_("show", "--project", self.proj).stdout
        self.assertRegex(out, r"T1\s+m-main\s+low\s+模型：用户级，思考深度：项目级")

    # ---------- T4 opt-in (v0.16.0) ----------

    def test_set_and_check_accept_t4(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T4", "--auto-models", "--catalog", CATALOG)
        eff = self.js("show", "--project", self.proj)["effective"]
        self.assertEqual(eff["max_tier"], "T4")
        p = eff["profiles"]["codex"]
        self.assertEqual((p["models"]["T3"], p["models"]["T4"]), ("m-big", "m-big"))
        self.assertEqual((p["effort"]["T3"], p["effort"]["T4"]), ("high", "high"))
        self.assertIn("≤T4", self.run_("check", "--project", self.proj, "--catalog", CATALOG).stdout)
        out = self.run_("show", "--project", self.proj).stdout
        self.assertIn("最多承接到 T4", out)
        self.assertRegex(out, r"T4\s+m-big\s+high\s+用户级")
        self.assertIn("所有审核始终由主宿主做；辅助的 T3、T4 产出一律另派只读独立审核", out)
        self.assertNotIn("T4 和所有审核", out)
        # Explicit T4 model and effort, validated against the catalog.
        self.run_("set", "--scope", "user", "--profile", "codex", "--models", "T4=m-main", "--effort", "T4=xhigh", "--catalog", CATALOG)
        self.assertTrue(self.js("check", "--project", self.proj, "--catalog", CATALOG)["ok"])
        r = self.run_("set", "--scope", "user", "--profile", "codex", "--models", "T4=m-small", "--effort", "T4=xhigh",
                      "--catalog", CATALOG, rc=1)
        self.assertIn("T4 的模型 m-small 不支持思考深度 xhigh", r.stderr)

    def test_t4_check_fills_t3_and_t4_for_codex(self):
        self.run_("set", "--scope", "user", "--use", "codex", "--max-tier", "T4")
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG)
        self.assertTrue(d["ok"])
        self.assertEqual(d["fills"]["codex"]["T4"], {"model": "m-big", "effort": "high", "basis": d["fills"]["codex"]["T4"]["basis"]})
        self.assertIn("T3", d["fills"]["codex"])

    def test_t4_other_cli_requires_t3_and_t4_models(self):
        r = self.run_("set", "--scope", "user", "--use", "kimi", "--max-tier", "T4", "--profile", "kimi", "--cli", "claude",
                      "--models", "T0=k,T1=k,T2=k,T3=k2", rc=1)
        self.assertIn("max_tier 是 T4，但 T4 没填模型", r.stderr)
        self.run_("set", "--scope", "user", "--use", "kimi", "--max-tier", "T4", "--profile", "kimi", "--cli", "claude",
                  "--models", "T0=k,T1=k,T2=k,T3=k2,T4=k3")
        self.assertTrue(self.js("check", "--project", self.proj)["ok"])

    def test_kimi_without_profile_uses_native_cli(self):
        # 没有 kimi profile 时按原生 Kimi Code CLI（--cli kimi）；写了 cli: claude 的 kimi profile 照旧走 claude
        fake = os.path.join(ROOT, "tests", "fixtures", "fake-cli")
        self.env["PATH"] = fake + os.pathsep + self.env["PATH"]
        self.run_("set", "--scope", "user", "--use", "kimi", "--profile", "kimi",
                  "--models", "T0=kimi-code/kimi-for-coding-highspeed,T1=kimi-code/k3,T2=kimi-code/k3")
        d = self.js("check", "--project", self.proj)
        self.assertTrue(d["ok"], d)
        self.assertFalse([w for w in d["warnings"] if "PATH" in w])
        self.run_("set", "--scope", "user", "--profile", "kimi", "--cli", "claude")
        self.assertIn("cli: claude", self.run_("show", "--project", self.proj).stdout)

    def test_antigravity_profile_by_name_and_exe_agy(self):
        # profile 名正好是 CLI 名时不用 --cli；PATH 上找的是 agy，不是 antigravity
        self.run_("set", "--scope", "user", "--use", "antigravity", "--profile", "antigravity",
                  "--models", "T0=gemini-4-hydrogen-low,T1=gemini-4-hydrogen-low,T2=gemini-4-hydrogen-medium")
        d = self.js("check", "--project", self.proj)
        self.assertTrue(d["ok"], d)
        self.assertIn("antigravity：PATH 上没有 agy", d["warnings"])
        fake = os.path.join(ROOT, "tests", "fixtures", "fake-cli")
        self.env["PATH"] = fake + os.pathsep + self.env["PATH"]
        self.assertFalse([w for w in self.js("check", "--project", self.proj)["warnings"] if "PATH" in w])
        r = self.run_("set", "--scope", "user", "--use", "antigravity", "--max-tier", "T3", rc=1)
        self.assertIn("max_tier 是 T3，但 T3 没填模型", r.stderr)

    # ---------- F8 (2026-12-15 cross review: AG-15, CX-16, D-26, D-27) ----------

    def write(self, path, text, mode=None):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if mode is not None:
            os.chmod(path, mode)

    def read(self, path):
        with open(path, encoding="utf-8", newline="") as f:
            return f.read()

    def test_auto_models_keeps_explicit_effort(self):
        # AG-15 / CX-16: --effort T2=high --auto-models used to be written back as T2: medium
        self.run_("set", "--scope", "user", "--use", "codex", "--profile", "codex", "--effort", "T2=high",
                  "--auto-models", "--catalog", CATALOG)
        p = self.js("show", "--project", self.proj)["effective"]["profiles"]["codex"]
        self.assertEqual(p["effort"], {"T0": "low", "T1": "medium", "T2": "high"})
        self.assertEqual(p["models"]["T2"], "m-main")

    def test_project_set_checks_merged_settings(self):
        # AG-15: a project-level set without --use was saved unchecked; check failed only afterwards
        r = self.run_("set", "--scope", "project", "--project", self.proj, "--profile", "codex",
                      "--models", "T2=TOTALLY_NONEXISTENT", "--catalog", CATALOG, rc=1)
        self.assertIn("TOTALLY_NONEXISTENT 不在 codex 的模型目录里", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.proj, ".hq", "PLAYBOOK.md")))
        # merged with the user level: user turns codex on, the project sets an effort its model does not support
        self.run_("set", "--scope", "user", "--use", "codex", "--profile", "codex", "--models", "T2=m-big", "--catalog", CATALOG)
        r = self.run_("set", "--scope", "project", "--project", self.proj, "--profile", "codex", "--effort", "T2=low",
                      "--catalog", CATALOG, rc=1)
        self.assertIn("T2 的模型 m-big 不支持思考深度 low", r.stderr)
        self.run_("set", "--scope", "project", "--project", self.proj, "--profile", "codex", "--effort", "T2=high",
                  "--catalog", CATALOG)
        self.assertTrue(self.js("check", "--project", self.proj, "--catalog", CATALOG)["ok"])

    def test_project_auto_models_does_not_hide_user_models(self):
        # precedence project > user > suggestion: a project switching codex on inherits the user-level models
        self.run_("set", "--scope", "user", "--use", "codex", "--profile", "codex", "--models", "T0=m-main,T1=m-main,T2=m-big",
                  "--catalog", CATALOG)
        self.run_("set", "--scope", "project", "--project", self.proj, "--use", "codex", "--auto-models", "--catalog", CATALOG)
        d = self.js("show", "--project", self.proj)
        self.assertEqual(d["effective"]["profiles"]["codex"]["models"], {"T0": "m-main", "T1": "m-main", "T2": "m-big"})
        self.assertEqual(d["sources"]["profiles.codex.models.T0"], "user")

    def test_block_list_is_read(self):
        # D-26 / AG-15: "use:" followed by "- codex" lines used to read as "not set": assist off, exit 0
        self.write(os.path.join(self.home, "config.yaml"), "assist:\n  use:\n    - codex\n    - kimi\n  max_tier: T2\n")
        d = self.js("show", "--project", self.proj)
        self.assertEqual(d["effective"]["use"], ["codex", "kimi"])
        self.assertEqual(d["errors"], [])
        pb = os.path.join(self.proj, ".hq", "PLAYBOOK.md")
        self.write(pb, "# PB\n\n```yaml\nassist:\n  use:\n    - codex\n  max_tier: T1\n```\n")
        self.assertEqual(self.js("show", "--project", self.proj)["effective"]["max_tier"], "T1")

    def test_unrecognized_syntax_reported_with_line(self):
        # D-26: a flow map over two lines, a list where a map belongs, typos: reported, not silently dropped
        cfg = os.path.join(self.home, "config.yaml")
        self.write(cfg, "assist:\n  use: [codex]\n  profiles:\n    codex:\n      cli: codex\n"
                        "      models: {T0: m-small,\n               T1: m-main, T2: m-big}\n")
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG, rc=1)
        text = " ".join(d["errors"])
        self.assertIn("config.yaml 第 6 行", text)
        self.assertIn("要在同一行写完", text)
        self.run_("show", "--project", self.proj, rc=1)
        self.write(cfg, "assist:\n  use: [codex]\n  profiles: [codex]\n")
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG, rc=1)
        self.assertIn("第 3 行：profiles 要写成映射", " ".join(d["errors"]))
        self.write(cfg, "assist:\n  use: [codex]\n  max_teir: T4\n  profiles:\n    codex:\n      model: {T0: m-small}\n")
        d = self.js("check", "--project", self.proj, "--catalog", CATALOG)
        w = " ".join(d["warnings"])
        self.assertIn("第 3 行：assist.max_teir 不认识", w)
        self.assertIn("第 6 行：profiles.codex.model 不认识", w)
        self.write(cfg, "assist:\n  use: codex\n    - kimi\n")
        self.assertIn("第 3 行：缩进不对", " ".join(self.js("check", "--project", self.proj, rc=1)["errors"]))

    def test_quoted_keys_and_hash_in_quotes(self):
        # D-26: "use" in quotes was a different key; a # inside quotes cut the value
        cfg = os.path.join(self.home, "config.yaml")
        self.write(cfg, 'assist:\n  "use": [kimi]\n  profiles:\n    kimi:\n      cli: claude\n      env_file: "~/keys #1/kimi.env"   # note\n')
        eff = self.js("show", "--project", self.proj)["effective"]
        self.assertEqual(eff["use"], ["kimi"])
        self.assertEqual(eff["profiles"]["kimi"]["env_file"], "~/keys #1/kimi.env")

    def test_project_enable_keeps_inherited_cli(self):
        # CX-16: user-level kimi runs through claude; switching it on in a project wrote cli: kimi and kept
        # the claude env_file
        ef = os.path.join(self.tmp, "kimi.env")
        self.write(ef, "X=1\n", 0o600)
        self.run_("set", "--scope", "user", "--use", "kimi", "--profile", "kimi", "--cli", "claude", "--env-file", ef,
                  "--models", "T0=k1,T1=k2,T2=k2")
        self.run_("set", "--scope", "project", "--project", self.proj, "--use", "kimi", "--auto-models")
        d = self.js("show", "--project", self.proj)
        self.assertEqual(d["effective"]["profiles"]["kimi"]["cli"], "claude")
        self.assertNotIn("cli: kimi", self.playbook())
        self.assertTrue(self.js("check", "--project", self.proj)["ok"])
        # switching the CLI in the project while the env_file stays at user level: flagged
        self.run_("set", "--scope", "project", "--project", self.proj, "--profile", "kimi", "--cli", "kimi")
        w = " ".join(self.js("check", "--project", self.proj)["warnings"])
        self.assertIn("kimi：cli: kimi 写在项目级，env_file 写在用户级", w)

    def test_suggest_high_only_model_keeps_its_effort(self):
        # CX-16: a model that only supports high was suggested at high, but the model map dropped the effort
        cat = os.path.join(ROOT, "tests", "fixtures", "codex-models", "high-only.json")
        self.assertEqual(self.js("suggest", "--catalog", cat)["tiers"]["T0"]["effort"], "high")
        mm = self.run_("suggest", "--catalog", cat, "--model-map").stdout.strip()
        self.assertEqual(mm.split(",")[0], "T0=high-only#high")
        self.assertNotIn("#low", mm)

    def test_set_keeps_the_rest_of_the_files(self):
        # D-27: user-level set rewrote the whole config.yaml; project-level set ate the comment after the
        # assist block, turned CRLF into LF, 600 into 644 and replaced a symlink with a file
        cfg = os.path.join(self.home, "config.yaml")
        self.write(cfg, "# 我的备注\ndefault_docs_root: docs   # 别的设置\nnotify:\n  channel: feishu\n"
                        "assist:\n  use: [codex]\n  max_failures: 3\n# 尾注\nother: 1\n", 0o600)
        self.run_("set", "--scope", "user", "--max-tier", "T1", "--catalog", CATALOG)
        t = self.read(cfg)
        for kept in ("# 我的备注", "default_docs_root: docs   # 别的设置", "notify:\n  channel: feishu", "# 尾注\nother: 1"):
            self.assertIn(kept, t)
        self.assertIn("  max_tier: T1", t)
        self.assertEqual(os.stat(cfg).st_mode & 0o777, 0o600)
        pb = os.path.join(self.proj, ".hq", "PLAYBOOK.md")
        self.write(pb, "# PB\r\n\r\n```yaml\r\nmerge_default: ask\r\nassist:\r\n  use: [codex]\r\n\r\n"
                       "# 下面这行注释属于 federated\r\nfederated:\r\n  enabled: false\r\n```\r\n", 0o600)
        self.run_("set", "--scope", "project", "--project", self.proj, "--max-tier", "T1", "--catalog", CATALOG)
        t = self.read(pb)
        self.assertNotIn("\n", t.replace("\r\n", ""))
        self.assertIn("# 下面这行注释属于 federated\r\nfederated:", t)
        self.assertEqual(os.stat(pb).st_mode & 0o777, 0o600)
        real = os.path.join(self.tmp, "shared", "PLAYBOOK.md")
        self.write(real, "# PB\n\n```yaml\nmerge_default: ask\n```\n")
        p2 = os.path.join(self.tmp, "p2")
        os.makedirs(os.path.join(p2, ".hq"))
        os.symlink(real, os.path.join(p2, ".hq", "PLAYBOOK.md"))
        self.run_("set", "--scope", "project", "--project", p2, "--use", "codex", "--catalog", CATALOG)
        self.assertTrue(os.path.islink(os.path.join(p2, ".hq", "PLAYBOOK.md")))
        self.assertIn("use: [codex]", self.read(real))

    def test_set_refuses_to_drop_unknown_keys(self):
        # D-27: set re-renders the assist block; keys it does not know would be dropped silently
        cfg = os.path.join(self.home, "config.yaml")
        self.write(cfg, "assist:\n  use: [codex]\n  profiles:\n    codex:\n      timeout_min: 45\n")
        r = self.run_("set", "--scope", "user", "--max-tier", "T1", "--catalog", CATALOG, rc=1)
        self.assertIn("第 5 行：profiles.codex.timeout_min 不认识", r.stderr)
        self.assertIn("timeout_min", self.read(cfg))
        self.run_("set", "--scope", "user", "--max-tier", "T1", "--catalog", CATALOG, "--force")
        self.assertIn("max_tier: T1", self.read(cfg))


if __name__ == "__main__":
    unittest.main()
