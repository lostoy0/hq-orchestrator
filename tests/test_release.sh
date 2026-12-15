#!/usr/bin/env bash
# 发版脚本 scripts/bump-version.sh 自测（C-22：README 里的版本号、项目内副本没有测试守护），
# 以及 /hq-retro 反馈提示词与 CI 的测试入口一致、不让普通改动升版本号（CX-31、A-24）。
RD="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
B="$RD/scripts/bump-version.sh"
pass=0; fail=0
ok()  { echo "PASS: $1"; pass=$((pass+1)); }
bad() { echo "FAIL: $1 ($2)"; fail=$((fail+1)); }
T=$(mktemp -d); trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "$T"' EXIT
cur=$(sed -n 's/^HQ_VERSION=//p' "$RD/install.sh")

# 1. 本仓库各处版本号一致（install.sh、plugin.json、marketplace.json、两份 README 的版本指针、CHANGELOG 标题、.claude/skills 副本）
out=$(bash "$B" --check 2>&1); rc=$?
[ $rc = 0 ] && ok "本仓库版本号一致（v${cur}）" || bad "repo --check" "rc=$rc $out"

mkcopy() {  # 仓库的一份临时副本（不含 .git）
  rm -rf "$T/r"; mkdir -p "$T/r"
  (cd "$RD" && tar cf - --exclude=.git --exclude=__pycache__ .) | (cd "$T/r" && tar xf -)
}
chk() { HQ_RELEASE_ROOT="$T/r" bash "$B" --check >"$T/out" 2>&1; }

# 2. README 版本指针过期、项目内副本版本不同：--check 逐处指出（以前 14 处 README 版本号没有任何测试）
mkcopy; sed -i.bak '/raw.githubusercontent.com.*--update --latest/ s/v[0-9][0-9.]*[0-9]/v0.0.1/' "$T/r/README.md"; rm -f "$T/r/README.md.bak"
chk; rc=$?
[ $rc = 1 ] && grep -q "README.md:[0-9]* 的版本是 v0.0.1" "$T/out" && ok "README 版本指针过期 => --check 退出 1 并给出行号" || bad "stale README" "rc=$rc $(cat "$T/out")"
mkcopy; f=$(ls "$T"/r/.claude/skills/*/.hq-install.json 2>/dev/null | head -1)
if [ -n "$f" ]; then
  sed -i.bak 's/"version":"[^"]*"/"version":"0.0.1"/' "$f"; rm -f "$f.bak"; chk; rc=$?
  [ $rc = 1 ] && grep -q "hq-install.json 的版本是 0.0.1" "$T/out" && ok "项目内副本版本不同 => --check 退出 1" || bad "stale copy" "rc=$rc $(cat "$T/out")"
else ok "（没有项目内副本，跳过）"; fi
mkcopy; sed -i.bak 's/"version": "[^"]*"/"version": "0.0.1"/' "$T/r/.claude-plugin/marketplace.json"; rm -f "$T/r/.claude-plugin/marketplace.json.bak"
chk; rc=$?; [ $rc = 1 ] && grep -q "marketplace.json" "$T/out" && ok "marketplace.json 版本不同 => --check 退出 1" || bad "stale marketplace" "rc=$rc"

# 3. 发版：一次改齐各处；README 其他行的历史版本号不动；CHANGELOG 的“未发布”改成版本标题；项目内副本刷新到新版本
mkcopy
grep -q '^## 未发布' "$T/r/CHANGELOG.md" || printf '%s\n' '## 未发布' '' '### 测试条目' '' "$(cat "$T/r/CHANGELOG.md")" >"$T/r/CHANGELOG.md"
hist() { grep -vE 'raw\.githubusercontent\.com/[^/]+/hq-orchestrator/v[0-9]|\.hq-orchestrator/v[0-9]|HQ_REF|plugin\.json' "$1" | grep -oE 'v[0-9]+\.[0-9]+\.[0-9]+' | sort | uniq -c; }
hist "$T/r/README.md" >"$T/h0"
HOME="$T/home" HQ_RELEASE_ROOT="$T/r" bash "$B" 9.8.7 --date 2027-01-02 >"$T/out" 2>&1; rc=$?
hist "$T/r/README.md" >"$T/h1"
n_old=0; for f in README.md README.zh-CN.md; do
  n=$(grep -E 'raw\.githubusercontent\.com/[^/]+/hq-orchestrator/v[0-9]|\.hq-orchestrator/v[0-9]|HQ_REF|plugin\.json' "$T/r/$f" | grep -c "v$cur"); n_old=$((n_old+n)); done
n_new=$(cat "$T/r/README.md" "$T/r/README.zh-CN.md" | grep -c 'v9\.8\.7')
[ $rc = 0 ] && grep -qx 'HQ_VERSION=9.8.7' "$T/r/install.sh" && grep -q '"version": "9.8.7"' "$T/r/.claude-plugin/plugin.json" \
  && grep -q '"version": "9.8.7"' "$T/r/.claude-plugin/marketplace.json" && [ "$n_old" = 0 ] && [ "$n_new" -ge 10 ] && cmp -s "$T/h0" "$T/h1" \
  && grep -qx '## v9.8.7（2027-01-02）' "$T/r/CHANGELOG.md" && ! grep -q '^## 未发布' "$T/r/CHANGELOG.md" \
  && ok "发版脚本改齐 install.sh、两个清单、README 版本指针（$n_new 处）和 CHANGELOG 标题，历史版本号不动" || bad "bump" "rc=$rc old=$n_old new=$n_new $(tail -3 "$T/out")"
if [ -d "$T/r/.claude/skills/hq" ]; then
  [ "$(sed -n 's/.*"version":"\([^"]*\)".*/\1/p' "$T/r/.claude/skills/hq/.hq-install.json")" = 9.8.7 ] && [ -f "$T/r/.claude/skills/hq/.hq-install.sum" ] \
    && diff -rq -x .hq-install.json -x .hq-install.sum -x CHANGELOG.md "$T/r/skills/hq" "$T/r/.claude/skills/hq" >/dev/null && cmp -s "$T/r/CHANGELOG.md" "$T/r/.claude/skills/hq/CHANGELOG.md" \
    && ok "发版脚本刷新项目内副本（.claude/skills/）到新版本" || bad "bump copy" "$(tail -3 "$T/out")"
fi
chk; rc=$?; [ $rc = 0 ] && ok "发版后 --check 通过" || bad "check after bump" "rc=$rc $(cat "$T/out")"

# 4. 参数检查：格式不对、不升反降、没有“未发布”段 => 2，且不改任何文件
mkcopy; cp "$T/r/install.sh" "$T/i0"
for a in 1.2 "v9.9.9" "$cur"; do HQ_RELEASE_ROOT="$T/r" bash "$B" "$a" --no-copy >"$T/out" 2>&1; rc=$?
  [ $rc = 2 ] && cmp -s "$T/i0" "$T/r/install.sh" && ok "非法版本号 '$a' => 2 且不改文件" || bad "bad version $a" "rc=$rc"; done
sed -i.bak 's/^## 未发布/## 草稿/' "$T/r/CHANGELOG.md"; rm -f "$T/r/CHANGELOG.md.bak"
HQ_RELEASE_ROOT="$T/r" bash "$B" 9.8.7 --no-copy >"$T/out" 2>&1; rc=$?
[ $rc = 2 ] && cmp -s "$T/i0" "$T/r/install.sh" && ok "CHANGELOG 没有“未发布”段 => 2" || bad "no unreleased" "rc=$rc"

# 5. /hq-retro 反馈提示词：测试入口和 CI 一致；不让普通改动升版本号，发版指向本脚本
P=$(awk '/^## 提示词模板/{f=1} f&&/^## 注意/{exit} f' "$RD/skills/hq-retro/SKILL.md")
CI="$RD/.github/workflows/test.yml"
grep -qF 'for t in tests/test_*.sh' "$CI" && grep -qF 'python3 -m unittest discover tests' "$CI" \
  && printf '%s' "$P" | grep -qF 'for t in tests/test_*.sh' && printf '%s' "$P" | grep -qF 'python3 -m unittest discover tests' \
  && ok "复盘反馈提示词跑的测试入口与 CI 相同" || bad "retro prompt tests" "-"
! printf '%s' "$P" | grep -q '版本号加 1' && printf '%s' "$P" | grep -q 'scripts/bump-version.sh' && ok "复盘反馈提示词不升版本号，发版指向 scripts/bump-version.sh" || bad "retro prompt version" "-"
grep -q 'scripts/bump-version.sh' "$RD/CONTRIBUTING.md" && ok "CONTRIBUTING.md 的发版步骤用发版脚本" || bad "contributing" "-"

echo "----"
echo "SUMMARY: $pass passed, $fail failed"
[ $fail -eq 0 ]
