"""协同分支：发布 → 执行 → 同步 → 验收 → 合入 → 归档，返工、取消、接管、占用写界。"""
import json
import os
import re
import subprocess
import sys
import unittest

from dispatch_helper import BRANCH, SCRIPTS, DispatchBase, coord


class Flow(DispatchBase):
    def test_full_cycle_and_idempotent_sync(self):
        before = (self.git("status", "--porcelain", "--ignored"), self.git("rev-parse", "HEAD"), self.git("branch", "--show-current"))
        out = self.publish(self.batch(1), self.batch(2, model="gemini-helium", effort="medium"), pack="p1")
        self.assertEqual([t["id"] for t in out["tasks"]], ["p1-s1", "p1-s2"])
        self.assertEqual((out["locks"]["created"], sorted(out["locks"]["reserved"])), (True, ["p1-s1", "p1-s2"]))
        # 协同分支是独立历史，不含项目代码
        files = self.git("ls-tree", "-r", "--name-only", BRANCH, cwd=self.origin).splitlines()
        self.assertFalse([f for f in files if f.startswith("src/")])
        self.assertEqual(self.git("merge-base", "main", BRANCH, cwd=self.origin, ok=False), "")
        cand = self.execute("p1-s1", "src/m1/b.py")
        self.assertEqual(self.state("p1-s1")["state"], "delivered")
        s = self.coord("sync")
        self.assertEqual([(r["id"], r["candidate"], r["gate"]["ok"]) for r in s["review"]], [("p1-s1", cand, True)])
        self.assertEqual(s["review"][0]["gate"]["files"], ["src/m1/b.py"])
        self.coord("accept", "--id", "p1-s1", "--review", "none")
        self.assertEqual(self.coord("accept", "--id", "p1-s1", "--review", "none")["already"], "accepted")
        self.assertEqual(self.coord("premerge", "--id", "p1-s1")["merge"], cand)
        merged = self.merge(cand)
        done = self.coord("integrated", "--id", "p1-s1", "--commit", merged)
        self.assertEqual(done["locks"]["released"], ["p1-s1"])
        tip = self.tip()
        for _ in range(2):          # 重复同步不再写任何东西，不重复释锁
            s = self.coord("sync")
            self.assertEqual((s["review"], s["merge"], s["locks"]["released"], self.tip()), ([], [], [], tip))
        self.assertTrue(self.coord("integrated", "--id", "p1-s1", "--commit", merged)["already"])
        self.coord("cancel", "--id", "p1-s2", "--reason", "不要了")
        self.assertEqual(self.coord("status", "--all")["counts"], {})
        self.assertIn("archive/p1/p1-s1/a1/result.json", self.git("ls-tree", "-r", "--name-only", BRANCH, cwd=self.origin))
        self.assertEqual(self.state("p1-s1")["state"], "integrated")     # 归档后仍可查
        self.assertEqual(self.coord("validate")["ok"], True)
        after = (self.git("status", "--porcelain", "--ignored"), self.git("rev-parse", "HEAD"), self.git("branch", "--show-current"))
        self.assertEqual(before[1:], after[1:])
        self.assertEqual(after[0].replace("?? .hq/", "").strip(), before[0].strip())

    def test_prompt_is_neutral_and_pinned(self):
        self.publish(self.batch(1), pack="p1")
        text = self.show("packs/p1/p1-s1/a1/prompt.md")
        self.assertEqual([w for w in coord.fl.lint_pack_text(text)], [])
        for need in ("hq/p1-s1", "--task p1/p1-s1/a1", "src/m1/**", "tools/exec-", "git rebase origin/main"):
            self.assertIn(need, text)
        self.assertNotIn("【HQ 同步汇报卡片】", text)
        self.assertEqual(coord.fl.push_contradictions(text), [])
        boot = coord.bootstrap(BRANCH, self.tip(), "p1", "p1-s1", 1, 2)
        self.assertEqual(coord.fl.lint_pack_text(boot), [])
        self.assertIn("git show %s:packs/p1/p1-s1/a1/prompt.md" % self.tip(), boot)
        self.assertLess(len(boot), 700)

    def test_rework_makes_new_attempt(self):
        self.publish(self.batch(1), pack="p1")
        cand = self.execute("p1-s1", "src/m1/b.py")
        note = self.write(self.hq, ".hq/in/note.md", "少了测试，补上")
        out = self.coord("rework", "--id", "p1-s1", "--note-file", note, "--model", "gemini-helium", "--effort", "medium")
        self.assertEqual((out["attempt"], out["start_from"], out["model"]), (2, cand, "gemini-helium"))
        v = self.state("p1-s1")
        self.assertEqual((v["state"], v["attempt"], v["model"]), ("published", 2, "gemini-helium"))
        text = self.show("packs/p1/p1-s1/a2/prompt.md")
        self.assertIn("少了测试，补上", text)
        self.assertIn("git push origin HEAD:hq/p1-s1.a2", text)          # 每次尝试一个分支，上次的会话还活着也写不进来
        self.assertNotIn("HEAD:hq/p1-s1`", text)
        self.assertIn("HQ-Task: hq/p1-s1`", text)
        self.assertIn(cand, text)
        self.assertTrue(self.show("packs/p1/p1-s1/a1/result.json"))
        repo = self.executor("p1-s1")                                   # 旧会话的迟到结果写不进新尝试
        self.assertIn("closed", self.tool(repo, "p1-s1", "start", rc=1))
        cand2 = self.execute("p1-s1", "src/m1/c.py", attempt=2, start=cand)
        got = self.coord("sync")["review"][0]
        self.assertEqual((got["candidate"], got["code_branch"], got["gate"]["ok"]), (cand2, "hq/p1-s1.a2", True))

    def test_third_rework_is_refused_and_the_task_comes_back(self):
        self.publish(self.batch(1), pack="p1")
        note = self.write(self.hq, ".hq/in/note.md", "再改")
        cand = self.execute("p1-s1", "src/m1/b.py")
        out = self.coord("rework", "--id", "p1-s1", "--note-file", note, "--est-min", "4")
        self.assertNotIn("note", out)
        self.assertEqual(self.state("p1-s1")["est_min"], 4)
        self.assertIn("到 8 分钟（2 倍）", self.show("packs/p1/p1-s1/a2/prompt.md"))
        cand = self.execute("p1-s1", "src/m1/c.py", attempt=2, start=cand)
        out = self.coord("rework", "--id", "p1-s1", "--note-file", note)
        self.assertIn("--est-min", out["note"])
        self.assertNotIn("est_min", json.loads(self.show("packs/p1/p1-s1/a3/attempt.json")))        # 没给就不写，旧版本也认得
        cand = self.execute("p1-s1", "src/m1/d.py", attempt=3, start=cand)
        before = self.tip()
        self.assertEqual(self.coord("rework", "--id", "p1-s1", "--note-file", note, rc=1)["error"], "rework_limit")
        self.assertEqual(self.tip(), before)
        got = self.coord("reclaim", "--id", "p1-s1", "--reason", "第 2 次返工仍不过")
        self.assertEqual((got["start_from"], got["start_branch"], got["writes"]), (cand, "hq/p1-s1.a3", ["src/m1/**"]))
        self.assertNotIn("warning", got)
        self.assertEqual(self.state("p1-s1")["state"], "cancelled")
        again = self.coord("reclaim", "--id", "p1-s1", "--reason", "x")                             # 重复运行结果一样，不再写
        self.assertEqual((again["start_from"], again["hold"]), (cand, got["hold"]))
        self.assertTrue(self.coord("validate")["ok"])

    def test_user_may_allow_one_more_rework(self):
        self.publish(self.batch(1), pack="p1")
        note, cand = self.write(self.hq, ".hq/in/note.md", "再改"), None
        for n, f in enumerate("bcd", 1):
            cand = self.execute("p1-s1", "src/m1/%s.py" % f, attempt=n, start=cand)
            if n < 3:
                self.coord("rework", "--id", "p1-s1", "--note-file", note)
        self.assertEqual(self.coord("rework", "--id", "p1-s1", "--note-file", note, "--force")["attempt"], 4)

    def test_reclaim_a_running_task(self):
        """收回正在跑的：写界一步转给主会话，别人插不进来；原会话之后推的代码、报的结果都不算。"""
        self.publish(self.batch(1), self.batch(2), pack="p1")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        cand = self.work(repo, "p1-s1", "src/m1/b.py")
        got = self.coord("reclaim", "--id", "p1-s1", "--reason", "超时")
        self.assertEqual((got["start_from"], got["branch"]), (cand, "hq/p1-s1-hq"))
        self.assertIn("原会话可能还在跑", got["warning"])
        self.assertIn("closed", self.tool(repo, "p1-s1", "beat", rc=1))
        self.assertIn("closed", self.tool(repo, "p1-s1", "result", "--status", "DONE", "--done", "T-1", "--base", self.base, "--candidate", cand, rc=1))
        other = self.clone("hq2")
        self.assertEqual(self.publish(self.batch(9, writes=["src/m1/**"]), repo=other, pack="p2", rc=1)["error"], "conflict")
        self.coord("hold", "--id", got["hold"], "--writes", "src/m1/**,src/m7/**")                  # 收回后可以放宽自己的写界
        self.coord("release-hold", "--id", got["hold"])
        self.assertTrue(self.publish(self.batch(9, writes=["src/m1/**"]), repo=other, pack="p2")["ok"])

    def test_reclaim_without_any_push_starts_over(self):
        self.publish(self.batch(1), pack="p1")
        self.tool(self.executor("p1-s1"), "p1-s1", "start")
        got = self.coord("reclaim", "--id", "p1-s1", "--reason", "超时")
        self.assertEqual((got["start_from"], got["start_branch"]), (self.base, ""))
        self.assertIn("从头做", got["next"])
        self.assertEqual(self.coord("reclaim", "--id", "p1-s1", "--reason", "x", repo=self.clone("hq2"), rc=1)["error"], "not_owner")

    def test_prompt_caps_self_review(self):
        self.publish(self.batch(1), self.batch(2, risk=2), pack="p1")
        text = self.show("packs/p1/p1-s1/a1/prompt.md")
        self.assertIn("最多审 2 轮", text)
        self.assertIn("--review-round <第几轮>", text)
        self.assertIn("最多审 3 轮", self.show("packs/p1/p1-s2/a1/prompt.md"))
        self.execute("p1-s2", "src/m2/b.py")
        self.coord("rework", "--id", "p1-s2", "--note-file", self.write(self.hq, ".hq/in/n.md", "再改"))
        self.assertIn("最多审 3 轮", self.show("packs/p1/p1-s2/a2/prompt.md"))

    def test_run_record_takes_minutes_models_and_rounds_from_the_branch(self):
        """外派每次尝试的用时、模型、自审轮数自动进运行记录；失败算在第一次派的模型上。"""
        self.publish(self.batch(1), pack="p1")
        rec = os.path.join(SCRIPTS, "record.py")

        def record(cmd, *args, doc=None):
            r = subprocess.run([sys.executable, rec, cmd, "--run", "20261229-0100-x", "--runs", os.path.join(self.hq, ".hq", "runs")] + list(args),
                               input=json.dumps(doc) if doc else None, capture_output=True, text=True, cwd=self.hq)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        record("register", "--file", "-", "--repo", self.hq, doc={"project": "d", "host": "claude-code", "base": self.base, "tasks": [
            {"task_id": "p1-s1", "title": "t", "kind": "code", "risk": "low", "tier": "T2", "channel": "F", "verify_level": "code", "acceptance": "x",
             "model": "antigravity:gemini-4-carbon", "effort": "high", "est_min": 10, "owns": ["src/m1/**"]}]})
        done = ("--status", "DONE", "--done", "T-1", "--minutes")
        cand = self.execute("p1-s1", "src/m1/b.py", status=done + ("25", "--review", "[自审 2 轮] PASS"))
        self.coord("rework", "--id", "p1-s1", "--note-file", self.write(self.hq, ".hq/in/n.md", "再改"), "--model", "gemini-helium", "--effort", "xhigh", "--est-min", "5")
        record("register", "--retry", "p1-s1", "--model", "antigravity:gemini-helium", "--effort", "xhigh", "--reason", "换模型")
        self.execute("p1-s1", "src/m1/c.py", attempt=2, start=cand, status=done + ("7",))
        self.coord("sync")
        record("finish", "--file", "-", "--repo", self.hq, doc=[{"task_id": "p1-s1", "review_outcome": "rework", "verify_pass": True, "verify_evidence": "ok",
                                                                   "issues": {"review": 1, "integration": 0, "user": 0, "severity_max": "minor"},
                                                               "drift": False, "user_corrections": 0}])
        with open(os.path.join(self.hq, ".hq", "runs", "20261229-0100-x.jsonl"), encoding="utf-8") as fh:
            row = [json.loads(x) for x in fh if '"task_id"' in x][-1]
        self.assertEqual((row["actual_min"], row["attempts"], row["model"]), (32, 2, "antigravity:gemini-helium"))
        self.assertEqual([(x["model"], x["est_min"], x["minutes"], x["self_review_rounds"], x["decision"]) for x in row["dispatch_attempts"]],
                         [("antigravity:gemini-4-carbon", 10, 25, 2, "rework"), ("antigravity:gemini-helium", 5, 7, None, None)])
        self.assertEqual(row["model_changes"][0]["from"], "antigravity:gemini-4-carbon/high")

    def test_prompt_asks_for_a_push_after_every_step(self):
        self.publish(self.batch(1), pack="p1")
        text = self.show("packs/p1/p1-s1/a1/prompt.md")
        self.assertIn("到 20 分钟（2 倍）", text)
        self.assertIn("每做完一步就提交", text)

    def test_rework_starts_from_a_platform_branch(self):
        """The platform could only push its own branch: the next prompt must fetch that one, also in a single-branch clone."""
        self.publish(self.batch(1), pack="p1")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        cand = self.work(repo, "p1-s1", "src/m1/b.py", push="claude/x-1")
        self.tool(repo, "p1-s1", "result", "--status", "DONE", "--done", "T-1", "--base", self.base, "--candidate", cand, "--code-branch", "claude/x-1")
        out = self.coord("rework", "--id", "p1-s1", "--note-file", self.write(self.hq, ".hq/in/note.md", "补测试"))
        self.assertEqual(out["start_from"], cand)
        att = json.loads(self.show("packs/p1/p1-s1/a2/attempt.json"))
        self.assertEqual(att["start_branch"], "claude/x-1")
        text = self.show("packs/p1/p1-s1/a2/prompt.md")
        cmds = [c for c in re.findall(r"`(git [^`]*)`", text.split("取到目标分支和起点", 1)[1].split("\n", 1)[0]) if "shallow" not in c]
        fresh = os.path.join(self.tmp, "fresh")
        self.git("clone", "-q", "--single-branch", "--branch", "main", self.origin, fresh, cwd=self.tmp)
        for c in cmds:
            subprocess.run(["bash", "-c", c], cwd=fresh, check=True, capture_output=True)
        self.assertTrue(any("cat-file" in c for c in cmds))
        self.assertIn("已经在起点里", text)
        repo = self.executor("p1-s1")                                   # 第 2 次没交出东西：第 3 次仍从第 1 次的提交接着做
        self.tool(repo, "p1-s1", "start", attempt=2)
        self.tool(repo, "p1-s1", "fail", "--reason", "blocked", "--note", "x", attempt=2)
        note = self.write(self.hq, ".hq/in/note.md", "再来")
        self.assertEqual(self.coord("rework", "--id", "p1-s1", "--note-file", note)["start_from"], cand)
        self.assertEqual(json.loads(self.show("packs/p1/p1-s1/a3/attempt.json"))["start_branch"], "claude/x-1")
        self.git("push", "-q", "origin", ":claude/x-1", cwd=repo)       # 那个分支被删了：如实从头做
        self.tool(self.executor("p1-s1"), "p1-s1", "start", attempt=3)
        self.assertEqual(self.coord("rework", "--id", "p1-s1", "--note-file", note)["start_from"], self.base)
        self.assertIn("从头做", self.show("packs/p1/p1-s1/a4/prompt.md"))

    def test_rework_when_the_code_branch_holds_only_records(self):
        """Records that could not reach the coordination branch sit on hq/<id> as empty commits; they are not work."""
        self.publish(self.batch(1), pack="p1")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        cand = self.work(repo, "p1-s1", "src/m1/b.py", push="claude/x-1")
        self.tool(repo, "p1-s1", "result", "--status", "DONE", "--done", "T-1", "--base", self.base, "--candidate", cand, "--code-branch", "claude/x-1")
        note = self.write(self.hq, ".hq/in/note.md", "再改")
        self.coord("rework", "--id", "p1-s1", "--note-file", note)
        self.write(self.seed, "docs/other.md", "x\n")
        self.git("add", "-A", cwd=self.seed)
        self.git("commit", "-qm", "main moves", cwd=self.seed)
        self.git("push", "-q", "origin", "HEAD:main", "HEAD:hq/p1-s1", cwd=self.seed)
        self.tool(repo, "p1-s1", "start", attempt=2)
        self.tool(repo, "p1-s1", "fail", "--reason", "blocked", "--note", "x", attempt=2)
        self.assertEqual(self.coord("rework", "--id", "p1-s1", "--note-file", note)["start_from"], cand)
        self.assertIn("git push origin HEAD:hq/p1-s1.a3", self.show("packs/p1/p1-s1/a3/prompt.md"))

    def test_rework_keeps_a_rebased_later_attempt(self):
        """Attempt 1 is on the platform's branch, attempt 2 rebased it onto its own branch: attempt 2 is the newer work."""
        self.publish(self.batch(1), pack="p1")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        cand = self.work(repo, "p1-s1", "src/m1/b.py", push="claude/x-1")
        self.tool(repo, "p1-s1", "result", "--status", "DONE", "--done", "T-1", "--base", self.base, "--candidate", cand, "--code-branch", "claude/x-1")
        note = self.write(self.hq, ".hq/in/note.md", "再改")
        self.coord("rework", "--id", "p1-s1", "--note-file", note)
        self.write(self.seed, "docs/other.md", "x\n")
        self.git("add", "-A", cwd=self.seed)
        self.git("commit", "-qm", "main moves", cwd=self.seed)
        self.git("push", "-q", "origin", "HEAD:main", cwd=self.seed)
        self.tool(repo, "p1-s1", "start", attempt=2)
        self.git("fetch", "-q", "origin", "main", cwd=repo)
        self.git("rebase", "-q", "FETCH_HEAD", cwd=repo)
        self.write(repo, "src/m1/c.py", "z = 1\n")
        self.git("add", "-A", cwd=repo)
        self.git("commit", "-qm", "more", cwd=repo)
        self.git("push", "-q", "origin", "HEAD:hq/p1-s1.a2", cwd=repo)
        cand2 = self.git("rev-parse", "HEAD", cwd=repo)
        self.tool(repo, "p1-s1", "fail", "--reason", "blocked", "--note", "x", attempt=2)      # 推了一半没交付，也以它为准
        self.assertEqual(self.coord("rework", "--id", "p1-s1", "--note-file", note)["start_from"], cand2)
        self.tool(repo, "p1-s1", "start", attempt=3)
        self.git("push", "-q", "origin", "HEAD:hq/p1-s1.a3", cwd=repo)
        self.tool(repo, "p1-s1", "result", "--status", "DONE", "--done", "T-1", "--base", self.base, "--candidate", cand2, attempt=3)
        self.assertEqual(self.coord("rework", "--id", "p1-s1", "--note-file", note)["start_from"], cand2)

    def test_gate_blocks_out_of_scope_and_changed_candidate(self):
        self.publish(self.batch(1), self.batch(2), pack="p1")
        self.execute("p1-s1", "src/m3/evil.py")
        r = self.coord("sync")["review"][0]
        self.assertFalse(r["gate"]["ok"])
        self.assertIn("src/m3/evil.py", json.dumps(r["gate"]))
        self.assertEqual(self.coord("accept", "--id", "p1-s1", "--review", "ok", rc=1)["error"], "gate")
        repo = self.executor("x")
        self.tool(repo, "p1-s2", "start")
        cand = self.work(repo, "p1-s2", "src/m2/b.py")
        self.tool(repo, "p1-s2", "result", "--status", "DONE", "--done", "T-2", "--base", self.base, "--candidate", cand)
        self.coord("accept", "--id", "p1-s2", "--review", "PASS")
        self.write(repo, "src/m2/c.py", "z\n")
        self.git("add", "-A", cwd=repo)
        self.git("commit", "-qm", "late", cwd=repo)
        self.git("push", "-q", "origin", "HEAD:hq/p1-s2", cwd=repo)
        self.assertEqual(self.coord("premerge", "--id", "p1-s2", rc=1).get("message", self.err).count("不要合入"), 1)

    def test_review_required_for_hard_or_big(self):
        self.publish(self.batch(1, tier="T3", model="gemini-4-carbon", effort="high"), self.batch(2), pack="p1")
        self.execute("p1-s1", "src/m1/b.py")
        repo = self.executor("big")
        self.tool(repo, "p1-s2", "start")
        cand = self.work(repo, "p1-s2", "src/m2/b.py", "x\n" * 200)
        self.tool(repo, "p1-s2", "result", "--status", "DONE", "--base", self.base, "--candidate", cand)
        for sid in ("p1-s1", "p1-s2"):
            self.coord("accept", "--id", sid, "--review", "none", rc=1)
            self.assertIn("独立审核", self.err)
        self.coord("accept", "--id", "p1-s1", "--review", "VERDICT: FAIL 有问题", rc=1)
        self.coord("accept", "--id", "p1-s1", "--review", "VERDICT: PASS")

    def test_review_required_for_high_risk_even_when_small(self):
        out = self.publish(self.batch(1, risk=2), self.batch(2, risk=1), self.batch(3), pack="p1")
        self.assertEqual([w.split("：")[0] for w in out["warnings"] if "risk" in w], ["s3"])
        self.assertEqual(json.loads(self.show("packs/p1/p1-s1/task.json"))["risk"], 2)
        for n in (1, 2):
            self.assertNotIn("risk", json.loads(self.show("packs/p1/p1-s%d/task.json" % (n + 1))))
            self.execute("p1-s%d" % n, "src/m%d/b.py" % n)
        review = {x["id"]: x["independent_review"] for x in self.coord("sync")["review"]}
        self.assertEqual(review, {"p1-s1": ["风险 2"], "p1-s2": []})
        self.coord("accept", "--id", "p1-s1", "--review", "none", rc=1)
        self.assertIn("独立审核", self.err)
        self.coord("accept", "--id", "p1-s2", "--review", "none")
        self.coord("accept", "--id", "p1-s1", "--review", "VERDICT: PASS")

    def test_only_owner_may_decide_and_takeover_leaves_a_record(self):
        self.publish(self.batch(1), pack="p1")
        cand = self.execute("p1-s1", "src/m1/b.py")
        hq2 = self.clone("hq2")
        s = self.coord("sync", repo=hq2)
        self.assertEqual(([x["id"] for x in s["others"]], s["review"]), (["p1-s1"], []))
        for args in (("accept", "--id", "p1-s1", "--review", "ok"), ("cancel", "--id", "p1-s1", "--reason", "x"),
                     ("abandon", "--id", "p1-s1", "--reason", "x"), ("premerge", "--id", "p1-s1"),
                     ("integrated", "--id", "p1-s1", "--commit", cand)):
            self.coord(*args, repo=hq2, rc=1)
            self.assertIn("只有归属者", self.err)
        t = self.coord("takeover", "--pack", "p1", "--reason", "原主会话没了", repo=hq2)
        self.assertNotEqual(t["previous"], t["owner"])
        self.assertIn("原主会话没了", self.show("packs/p1/owners/0001.json"))
        self.coord("accept", "--id", "p1-s1", "--review", "PASS", repo=hq2)
        self.coord("premerge", "--id", "p1-s1", rc=1)

    def test_lost_lock_table_comes_back_and_never_expires(self):
        self.publish(self.batch(1), self.batch(2), pack="p1")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        path = os.path.join(self.hq, ".hq", "federated-locks.json")
        os.unlink(path)
        s = self.coord("sync")
        self.assertTrue(s["locks"]["created"])
        with open(path) as fh:
            t = json.load(fh)
        self.assertEqual((list(t["locks"]), list(t["pending"])), (["p1-s1"], ["p1-s2"]))
        self.assertNotIn("expires_at", t["pending"]["p1-s2"])
        other = self.clone("hq2")                                       # 别的克隆没有锁表，同样受保护
        self.publish(self.batch(1), pack="q1", repo=other, rc=1)
        self.assertIn("已发布且没结束", self.err)
        self.publish(self.batch(9, tasks=["T-x"], writes=["src/m2/a.py"]), pack="q1", repo=other, rc=1)
        self.assertIn("p1-s2", self.err)

    def test_append_batch_while_running_with_mixed_platforms(self):
        self.publish(self.batch(1), pack="p1")
        self.tool(self.executor("p1-s1"), "p1-s1", "start")
        out = self.publish(self.batch(2, model="gpt-5.5", effort="medium"), self.batch(3, model="opus", effort="medium"), pack="p2")
        self.assertEqual(out["in_flight_before"], {"started": 1})
        self.assertEqual([t["platform"] for t in out["tasks"]], ["codex", "claude"])
        st = self.coord("status")
        self.assertEqual((len(st["tasks"]), st["counts"]), (3, {"started": 1, "published": 2}))
        self.assertEqual([t["id"] for t in self.coord("status", "--platform", "codex")["tasks"]], ["p2-s2"])
        self.assertEqual([t["id"] for t in self.coord("status", "--pack", "p1")["tasks"]], ["p1-s1"])
        self.assertEqual([t["id"] for t in self.coord("status", "--state", "started")["tasks"]], ["p1-s1"])
        self.assertIn("| p1-s1 |", self.coord("status", text=True))

    def test_manual_locks_and_holds_are_seen_by_others(self):
        path = os.path.join(self.hq, ".hq", "federated-locks.json")
        self.publish(self.batch(1), pack="p1")
        subprocess.run(["python3", os.path.join(os.path.dirname(coord.__file__), "federated-locks.py"), "lock", "--file", path, "--id", "manual1",
                        "--writes", "src/m4/**"], check=True, capture_output=True)
        self.publish(self.batch(2), pack="p2")
        self.coord("hold", "--id", "own", "--writes", "src/m5/**")
        hq2 = self.clone("hq2")
        for n in (4, 5):
            self.publish(self.batch(n), pack="q%d" % n, repo=hq2, rc=1)
            self.assertIn("写界冲突", self.err)
        self.coord("hold", "--id", "mine", "--writes", "src/m1/a.py", repo=hq2, rc=1)
        self.coord("release-hold", "--id", "own")
        self.publish(self.batch(5), pack="q5", repo=hq2)

    def test_wait_reports_new_events_once(self):
        self.publish(self.batch(1), pack="p1")
        self.assertEqual(self.coord("wait", "--timeout", "0", rc=124)["event"], "timeout")
        repo = self.executor("p1-s1")
        self.tool(repo, "p1-s1", "start")
        e = self.coord("wait", "--timeout", "0")
        self.assertEqual([(x["id"], x["state"]) for x in e["events"]], [("p1-s1", "started")])
        self.coord("wait", "--timeout", "0", rc=124)
        self.tool(repo, "p1-s1", "fail", "--reason", "blocked", "--note", "缺依赖")
        e = self.coord("wait", "--timeout", "0")
        self.assertEqual([(x["state"], x["why"]) for x in e["events"]], [("failed", "blocked：缺依赖")])

    def test_auto_relay_brakes(self):
        self.publish(self.batch(1), pack="p1")
        os.makedirs(os.path.join(self.hq, ".hq"), exist_ok=True)
        self.publish(*[self.batch(n) for n in (2, 3, 4, 5, 6)], self.batch(7), pack="r0", args=["--auto"], rc=1)
        self.assertIn("一轮最多", self.err)
        self.publish(self.batch(2), self.batch(3), self.batch(4), pack="r1", args=["--auto"])
        self.coord("pause", "--reason", "先停")
        self.publish(self.batch(5), pack="r2", args=["--auto"], rc=1)
        self.assertIn("已暂停", self.err)
        self.coord("resume")
        for sid in ("r1-s2", "r1-s3", "r1-s4"):
            self.tool(self.executor(sid), sid, "fail", "--reason", "blocked", "--note", "x")
        self.publish(self.batch(5), pack="r2", args=["--auto"], rc=1)
        self.assertIn("连续 3 个", self.err)
        self.publish(self.batch(5), pack="r2")

    def test_result_via_code_branch_and_card(self):
        self.publish(self.batch(1), self.batch(2), pack="p1")
        hook = os.path.join(self.origin, "hooks", "update")
        with open(hook, "w") as fh:
            fh.write("#!/bin/sh\n[ \"$1\" = refs/heads/%s ] && { echo 'protected branch' >&2; exit 1; }\nexit 0\n" % BRANCH)
        os.chmod(hook, 0o755)
        repo = self.executor("p1-s1")
        self.assertIn("code_branch", self.tool(repo, "p1-s1", "start"))
        self.git("fetch", "-q", "origin", "hq/p1-s1", cwd=repo)
        self.assertEqual(self.state("p1-s1")["state"], "started")
        cand = self.work(repo, "p1-s1", "src/m1/b.py", start="FETCH_HEAD")
        self.tool(repo, "p1-s1", "result", "--status", "DONE", "--base", self.base, "--candidate", cand)
        os.unlink(hook)
        r = self.coord("sync")["review"][0]
        self.assertEqual((r["candidate"], r["via"], r["gate"]["ok"], r["gate"]["files"]), (cand, "card", True, ["src/m1/b.py"]))
        self.coord("accept", "--id", "p1-s1", "--review", "PASS")
        self.assertEqual(self.state("p1-s1")["state"], "accepted")
        # 贴卡片的退路
        c2 = self.work(self.executor("p1-s2"), "p1-s2", "src/m2/b.py")
        card = self.write(self.hq, ".hq/in/card.txt", "【HQ 同步汇报卡片】\n会话ID: p1-s2\n收口状态: DONE\n完成任务: T-2\n未完成任务: none\n"
                          "目标分支与提交: main @ %s..%s（实际推送的分支：hq/p1-s2）\n执行端: x\n执行模型: m / high\n用时: 3\n" % (self.base[:9], c2[:9]))
        self.coord("import-card", "--id", "p1-s2", "--card", card)
        self.assertEqual([x["id"] for x in self.coord("sync")["review"]], ["p1-s2"])


if __name__ == "__main__":
    unittest.main()
