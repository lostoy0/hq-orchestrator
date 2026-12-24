"""假的云端容器：全新单分支克隆，只按启动提示词和它指向的任务说明做事。"""
import os
import re
import subprocess
import sys
import tempfile

prompt = sys.argv[1]
work = tempfile.mkdtemp(dir=os.environ["FAKE_AGY_DIR"])


def run(cmd, **kw):
    r = subprocess.run(cmd, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
    print("$ %s\n%s" % (cmd, r.stdout), flush=True)
    if r.returncode:
        sys.exit("失败 %d" % r.returncode)
    return r.stdout


repo = None
run(["git", "clone", "-q", "--single-branch", "--branch", "main", "file://" + os.environ["FAKE_ORIGIN"], work + "/r"])
repo = work + "/r"
cmds = re.findall(r"`(git [^`]+)`", prompt)
run(cmds[0], shell=True)
text = run(cmds[1], shell=True)
claim = re.search(r"认领号 (\d+)", prompt).group(1)
env = dict(os.environ, TMPDIR=work)
get = re.search(r"`(TASK_TOOL=[^`]+)`", text).group(1)
fill = {"<认领号>": claim, "<你运行在哪个工具或平台>": "fake cloud", "<你的模型名>": "m", "<思考深度，不知道就写 unknown>": "high"}


def step(line):
    for k, v in fill.items():
        line = line.replace(k, v)
    return run(["bash", "-ec", get + "\n" + line], env=env)


for line in re.findall(r"`(git fetch origin \+refs/heads/[^`]+)`", text)[:1]:
    run(line, shell=True)
step(re.search(r"`(python3 -I \"\$TASK_TOOL\" start[^`]+)`", text).group(1))
if os.environ.get("FAKE_CLOUD_WORK") == "1":
    run(re.search(r"`(git switch -c hq/[^`]+)`", text).group(1), shell=True)
    scope = re.search(r"只允许修改：(\S+?)/\*\*", text).group(1)
    with open(os.path.join(repo, scope, "new.py"), "w") as fh:
        fh.write("done = True\n")
    run(["git", "add", "-A"])
    run(["git", "commit", "-qm", "feat: x"])
    br = re.search(r"推送：`git push origin HEAD:(\S+)`", text).group(1)
    run(["git", "push", "-q", "origin", "HEAD:" + br])
    fill["<OLD>"] = run(["git", "merge-base", "HEAD", "origin/main"]).strip()
    fill["<NEW>"] = run(["git", "rev-parse", "HEAD"]).strip()
    line = next(x for x in text.splitlines() if x.startswith("python3 -I") and " result " in x)
    step(re.sub(r"<从 (.+?) 里选已完成的>", r"\1", line))
