"""资源检测只提醒、不拦截：文档和派发器源码的接线检查。"""
import inspect
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "skills", "hq", "scripts")
sys.path.insert(0, SCRIPTS)
import dispatch  # noqa: E402


def read(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as fh:
        return fh.read()


class Advisory(unittest.TestCase):
    def test_skill_step5_only_reminds(self):
        t = read("skills", "hq", "SKILL.md")
        s5 = t[t.index("## 第 5 步"):t.index("## 第 6 步")]
        for bad in ("不再派发", "最多再开 1 个", "stop_worker 停掉"):
            self.assertNotIn(bad, s5, bad)
        self.assertIn("只提醒", s5)

    def test_local_gap_does_not_look_at_resources(self):
        self.assertNotIn("local_slots", inspect.getsource(dispatch.Dispatcher.local_gap))
        self.assertIn("local_slots", inspect.getsource(dispatch.Dispatcher.local_warning))


if __name__ == "__main__":
    unittest.main()
