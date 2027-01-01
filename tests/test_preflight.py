"""S5: preflight.py gathers the deterministic reads of step 1 in one call.

It only reads: PLAYBOOK (authorization with defaults), ledger mode, repository (remote, default branch,
uncommitted changes, whether .hq/ is ignored), CI triggers from workflow files, resources, assist settings and
the docs stage states. Tool availability, authorization decisions and live tests stay with the main session.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "hq", "scripts")
PREFLIGHT = os.path.join(SCRIPTS, "preflight.py")

PLAYBOOK = """# 项目经验手册

## 授权

```yaml
merge_default: hq         # 注释
runs_persist: branch
worker_clis: [codex, kimi]
ci:
  prefer: local
docs_root: design-docs
```
"""

WF_PUSH = """name: test
on: [push, pull_request]
jobs:
  t:
    runs-on: ubuntu-latest
"""

WF_MANUAL = """name: nightly
on:
  workflow_dispatch:
  schedule:
    - cron: '0 3 * * *'
jobs: {}
"""

WF_BRANCHES = """name: ci
"on":
  push:
    branches: [main]
jobs: {}
"""


def git(repo, *args):
    return subprocess.run(["git", "-C", repo] + list(args), check=True, capture_output=True, text=True).stdout


def snapshot(d):
    out = {}
    for base, dirs, files in os.walk(d):
        if ".git" in dirs and base == d:
            dirs.remove(".git")
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as fh:
                out[os.path.relpath(p, d)] = fh.read()
    return out


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "hqhome")
        os.makedirs(self.home)
        self.origin = os.path.join(self.tmp, "origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        self.repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "t")
        with open(os.path.join(self.repo, "README.md"), "w") as f:
            f.write("x\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "init")
        git(self.repo, "remote", "add", "origin", self.origin)
        git(self.repo, "push", "-q", "origin", "main")
        git(self.repo, "remote", "set-head", "origin", "main")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_pf(self, *extra, repo=None):
        env = dict(os.environ, HQ_HOME=self.home)
        p = subprocess.run([sys.executable, PREFLIGHT, "--repo", repo or self.repo] + list(extra),
                           capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def write(self, rel, text):
        p = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def test_playbook_auth_with_defaults(self):
        self.write(".hq/PLAYBOOK.md", PLAYBOOK)
        out = self.run_pf("--no-resources")
        pb = out["playbook"]
        self.assertTrue(pb["exists"])
        auth = pb["auth"]
        self.assertEqual(auth["merge_default"], "hq")
        self.assertEqual(auth["runs_persist"], "branch")
        self.assertEqual(auth["worker_clis"], ["codex", "kimi"])
        # missing keys take the documented defaults
        self.assertEqual(auth["open_pr"], "ask")
        self.assertEqual(auth["autonomy"], "auto")
        self.assertEqual(auth["remote_concurrency"], 4)
        self.assertEqual(auth["max_subtasks"], 12)
        self.assertEqual(auth["standing"], {"auto_continue": False})
        self.assertEqual(auth["federated"]["auto_watch"], "auto")
        self.assertEqual(auth["federated"]["relay_max_total"], 20)
        self.assertEqual(auth["federated"]["relay_max_failures"], 3)
        self.assertFalse(auth["federated"]["enabled"])
        self.assertTrue(auth["federated"]["auto_relay"])
        self.assertEqual(pb["set_nested"], {"ci": ["prefer"]})
        self.assertIn("merge_default", pb["set"])
        self.assertNotIn("open_pr", pb["set"])
        self.assertEqual(out["docs"]["docs_root"], "design-docs")

    def test_standing_and_federated_defaults_and_coercion(self):
        self.write(".hq/PLAYBOOK.md", """# P

## 授权

```yaml
standing:
  auto_continue: true
federated:
  auto_watch: on
  auto_relay: false
  relay_max_total: 0
```
""")
        out = self.run_pf("--no-resources")
        pb = out["playbook"]
        auth = pb["auth"]
        self.assertIs(auth["standing"]["auto_continue"], True)
        self.assertEqual(auth["federated"]["auto_watch"], "on")
        self.assertIs(auth["federated"]["auto_relay"], False)
        self.assertEqual(auth["federated"]["relay_max_total"], 0)
        # untouched keys retain defaults and are NOT listed in set_nested
        self.assertEqual(auth["federated"]["dispatch_branch"], "hq/dispatch")
        self.assertEqual(auth["federated"]["relay_max_round"], 5)
        self.assertEqual(auth["federated"]["relay_max_failures"], 3)
        self.assertEqual(sorted(pb["set_nested"]["standing"]), ["auto_continue"])
        self.assertEqual(sorted(pb["set_nested"]["federated"]), ["auto_relay", "auto_watch", "relay_max_total"])

    def test_missing_playbook_points_to_template(self):
        out = self.run_pf("--no-resources")
        self.assertFalse(out["playbook"]["exists"])
        self.assertTrue(out["playbook"]["template"].endswith("references/playbook-template.md"))
        self.assertTrue(os.path.isfile(out["playbook"]["template"]))
        self.assertEqual(out["playbook"]["auth"]["merge_default"], "ask")
        self.assertEqual(out["playbook"]["auth"]["standing"]["auto_continue"], False)
        self.assertEqual(out["playbook"]["auth"]["federated"]["auto_watch"], "auto")
        self.assertEqual(out["playbook"]["set_nested"], {})

    def test_repo_facts(self):
        self.write("new.txt", "u\n")
        with open(os.path.join(self.repo, "README.md"), "a") as f:
            f.write("y\n")
        out = self.run_pf("--no-resources")
        r = out["repo"]
        self.assertTrue(r["is_git"])
        self.assertEqual(r["default_branch"], "main")
        self.assertEqual(r["branch"], "main")
        self.assertEqual(len(r["head"]), 40)
        self.assertIn("origin", r["remotes"])
        self.assertIn("new.txt", r["untracked"])
        self.assertIn("README.md", r["modified"])
        self.assertEqual(r["unpushed"], 0)
        self.assertFalse(r["hq_ignored"])

    def test_unpushed_and_ignored(self):
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a") as f:
            f.write(".hq/\n")
        self.write("a.txt", "a\n")
        git(self.repo, "add", "a.txt")
        git(self.repo, "commit", "-qm", "a")
        out = self.run_pf("--no-resources")
        self.assertEqual(out["repo"]["unpushed"], 1)
        self.assertTrue(out["repo"]["hq_ignored"])

    def test_not_a_repo(self):
        d = os.path.join(self.tmp, "plain")
        os.makedirs(d)
        out = self.run_pf("--no-resources", repo=d)
        self.assertFalse(out["repo"]["is_git"])

    def test_ci_triggers(self):
        self.write(".github/workflows/test.yml", WF_PUSH)
        self.write(".github/workflows/nightly.yaml", WF_MANUAL)
        self.write(".github/workflows/ci.yml", WF_BRANCHES)
        out = self.run_pf("--no-resources")
        ci = {w["file"]: w for w in out["ci"]["workflows"]}
        self.assertEqual(sorted(ci[".github/workflows/test.yml"]["on"]), ["pull_request", "push"])
        self.assertEqual(sorted(ci[".github/workflows/nightly.yaml"]["on"]), ["schedule", "workflow_dispatch"])
        self.assertEqual(ci[".github/workflows/ci.yml"]["on"], ["push"])
        self.assertTrue(ci[".github/workflows/test.yml"]["automatic"])
        self.assertTrue(ci[".github/workflows/nightly.yaml"]["automatic"])  # schedule costs money too
        self.assertEqual(sorted(out["ci"]["automatic"]), sorted(ci))

    def test_manual_only_ci_is_not_automatic(self):
        self.write(".github/workflows/m.yml", "on: workflow_dispatch\njobs: {}\n")
        out = self.run_pf("--no-resources")
        self.assertEqual(out["ci"]["automatic"], [])

    def test_ledger_mode(self):
        self.write(".hq/LEDGER.md", "# HQ 台账 — x\nmode: standing | auto_continue: on | auto_watch: on | skill_path: /a/SKILL.md | batch: 3\n")
        out = self.run_pf("--no-resources")
        self.assertTrue(out["ledger"]["exists"])
        self.assertEqual(out["ledger"]["mode"], "standing")
        self.assertEqual(out["ledger"]["auto_continue"], "on")
        self.assertEqual(out["ledger"]["auto_watch"], "on")
        self.assertEqual(out["ledger"]["skill_path"], "/a/SKILL.md")

    def test_resources_run(self):
        out = self.run_pf()
        self.assertIn(out["resources"].get("level"), ("GREEN", "YELLOW", "RED", "UNKNOWN"))

    def test_assist_off_without_config(self):
        out = self.run_pf("--no-resources")
        self.assertFalse(out["assist"]["enabled"])

    def test_skill_root_and_docs(self):
        out = self.run_pf("--no-resources")
        self.assertEqual(os.path.realpath(out["skill_root"]), os.path.realpath(os.path.join(ROOT, "skills", "hq")))
        self.assertEqual(out["docs"]["docs_root"], "docs")
        self.assertFalse(out["docs"]["exists"])
        self.assertIn("tracked_files", out["repo"])

    def test_docs_stage_states(self):
        self.write("docs/product/prd.md", "# PRD\n")
        out = self.run_pf("--no-resources")
        self.assertTrue(out["docs"]["exists"])
        self.assertIn("prd", out["docs"]["stages"])
        self.assertEqual(out["docs"]["stages"]["arch"], "missing")

    def test_read_only(self):
        self.write(".hq/PLAYBOOK.md", PLAYBOOK)
        self.write(".github/workflows/test.yml", WF_PUSH)
        before = snapshot(self.repo)
        status = git(self.repo, "status", "--porcelain")
        self.run_pf()
        self.assertEqual(snapshot(self.repo), before)
        self.assertEqual(git(self.repo, "status", "--porcelain"), status)

    def test_leaves_judgement_to_main_session(self):
        out = self.run_pf("--no-resources")
        self.assertIn("main_session", out)
        joined = " ".join(out["main_session"])
        for word in ("工具", "授权", "实测"):
            self.assertIn(word, joined)


if __name__ == "__main__":
    unittest.main()
