#!/usr/bin/env bash
# install.sh 自测：临时 HOME 和临时项目目录。
INST="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/install.sh"
pass=0; fail=0
unset DSH_HOME DSH_AGENTS_HOME   # 不受调用者环境影响
ok()  { echo "PASS: $1"; pass=$((pass+1)); }
bad() { echo "FAIL: $1 ($2)"; fail=$((fail+1)); }

T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fresh() { rm -rf "$T/h" "$T/p" "$T/ag"; mkdir -p "$T/h" "$T/p"; }
inst() { HOME="$T/h" CODEX_AGENTS_DIR="$T/ag" bash "$INST" "$@" >"$T/out" 2>&1; }

# 1-4. 宿主 x 范围
for h in claude codex; do for s in user project; do
  fresh
  [ $h = claude ] && sub=.claude/skills || sub=.agents/skills
  [ $s = user ] && base="$T/h/$sub" || base="$T/p/$sub"
  inst --host $h --scope $s --project-dir "$T/p"; rc=$?
  if [ $rc = 0 ] && [ -f "$base/hq/SKILL.md" ] && [ -f "$base/hq-retro/SKILL.md" ] && [ -f "$base/hq-plan/SKILL.md" ] && [ -f "$base/hq-prd/template.md" ] && [ -f "$base/hq-research/template.md" ] && [ -f "$base/hq-arch/diagram-style.md" ] && [ -f "$base/hq-design/prototype-starter/assets/app.js" ] && [ -f "$base/hq-launch/template-checklist.md" ] && [ -f "$base/hq-blueprint/SKILL.md" ]; then ok "$h/$s 装到正确目录"
  else bad "$h/$s" "rc=$rc"; fi
done; done

# 5. both
fresh; inst --host both; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.claude/skills/hq/SKILL.md" ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && ok "both 两处都装" || bad "both" "rc=$rc"

# 5b. dsh：个人范围 -> ${DSH_HOME:-~/.dsh}/skills，项目范围 -> <项目>/.dsh/skills
fresh; inst --host dsh; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.dsh/skills/hq/SKILL.md" ] && [ -f "$T/h/.dsh/skills/hq-retro/SKILL.md" ] && [ ! -e "$T/h/.agents" ] && ok "dsh/user 装到 ~/.dsh/skills" || bad "dsh/user" "rc=$rc"
fresh; HOME="$T/h" DSH_HOME="$T/dh" bash "$INST" --host dsh >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/dh/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.dsh" ] && ok "dsh/user 遵从 DSH_HOME" || bad "dsh DSH_HOME" "rc=$rc"; rm -rf "$T/dh"
fresh; HOME="$T/h" DSH_HOME="$T/dh" bash "$INST" --host dsh --scope project --project-dir "$T/p" >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/p/.dsh/skills/hq/SKILL.md" ] && [ ! -e "$T/dh" ] && ok "dsh/project 装到 <项目>/.dsh/skills" || bad "dsh/project" "rc=$rc"

# 5c. all（v0.4 起为全部登记宿主 + 最小目录集合）：只装 ~/.agents 和 ~/.claude 两处
fresh; inst --host all; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.claude/skills/hq/SKILL.md" ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.dsh" ] && [ ! -e "$T/h/.config" ] && [ ! -e "$T/h/.cursor" ] && ok "all 最小集合只装两处" || bad "all" "rc=$rc"
# 5c'. all --layout per-host：本机形态 B 装 5 处（codex 与 antigravity 统一用 ~/.agents/skills，不新建 ~/.gemini/skills）；形态 A 装 6 处（含 ~/.gemini/skills）
fresh; HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host all --layout per-host >"$T/out" 2>&1; rc=$?
n=0; for d in .claude/skills .agents/skills .dsh/skills .config/opencode/skills .cursor/skills; do [ -f "$T/h/$d/hq/SKILL.md" ] && n=$((n+1)); done
[ $rc = 0 ] && [ $n = 5 ] && [ ! -e "$T/h/.gemini/skills" ] && ok "all per-host 本机形态 B 装 5 处且不新建 ~/.gemini/skills" || bad "all per-host form B" "rc=$rc n=$n"
fresh; mkdir -p "$T/opt-agy"
HOME="$T/h" HQ_NO_CMD_DETECT=1 HQ_ANTIGRAVITY_OPT_DIR="$T/opt-agy" bash "$INST" --host all --layout per-host >"$T/out" 2>&1; rc=$?
n=0; for d in .claude/skills .agents/skills .gemini/skills .dsh/skills .config/opencode/skills .cursor/skills; do [ -f "$T/h/$d/hq/SKILL.md" ] && n=$((n+1)); done
[ $rc = 0 ] && [ $n = 6 ] && ok "all per-host 云端形态 A 装 6 处（含 ~/.gemini/skills）" || bad "all per-host form A" "rc=$rc n=$n"
rm -rf "$T/opt-agy"

# 5d. both 仍兼容：只装 claude + codex
fresh; inst --host both; rc=$?
[ $rc = 0 ] && [ ! -e "$T/h/.dsh" ] && ok "both 兼容且不装 dsh" || bad "both compat" "rc=$rc"

# 5e. usage 说明 dsh 读 ~/.agents/skills
inst --help; grep -q "dsh 也会读取 ~/.agents/skills" "$T/out" && ok "usage 说明 dsh 共享 ~/.agents/skills" || bad "usage dsh note" "missing"

# 6. dry-run 不写入
fresh; inst --host all --scope project --project-dir "$T/p" --dry-run --with-codex-agents; rc=$?
n=$(find "$T/h" "$T/p" "$T/ag" -type f 2>/dev/null | wc -l | tr -d ' ')
[ $rc = 0 ] && [ "$n" = 0 ] && [ ! -e "$T/ag" ] && ok "dry-run 不写入" || bad "dry-run" "rc=$rc files=$n"

# 7. 已存在无 --force => 3，且不覆盖
fresh; inst --host claude; echo keep >"$T/h/.claude/skills/hq/marker"
inst --host claude; rc=$?
[ $rc = 3 ] && [ -f "$T/h/.claude/skills/hq/marker" ] && ok "已存在退出码 3 且不覆盖" || bad "exists" "rc=$rc"

# 8. --force 覆盖
inst --host claude --force; rc=$?
[ $rc = 0 ] && [ ! -f "$T/h/.claude/skills/hq/marker" ] && [ -f "$T/h/.claude/skills/hq/SKILL.md" ] && ok "--force 覆盖成功" || bad "force" "rc=$rc"

# 9. 模板不存在时跳过（用临时副本，缺 adapters 目录）
fresh; cp -r "$(dirname "$INST")/skills" "$T/repo_skills_tmp" 2>/dev/null
mkdir -p "$T/repo/adapters"; mv "$T/repo_skills_tmp" "$T/repo/skills"; cp "$INST" "$T/repo/install.sh"
cp "$(dirname "$INST")"/adapters/*.tsv "$T/repo/adapters/"
HOME="$T/h" CODEX_AGENTS_DIR="$T/ag" bash "$T/repo/install.sh" --host codex --with-codex-agents >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -q "跳过" "$T/out" && [ ! -e "$T/ag" ] && ok "agent 模板不存在时跳过" || bad "agents skip" "rc=$rc"

# 10. agent 模板存在时复制
mkdir -p "$T/repo/adapters/codex/agents"; echo 'x=1' >"$T/repo/adapters/codex/agents/hq-t0.toml"
fresh
HOME="$T/h" CODEX_AGENTS_DIR="$T/ag" bash "$T/repo/install.sh" --host codex --with-codex-agents >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/ag/hq-t0.toml" ] && ok "agent 模板复制到 CODEX_AGENTS_DIR" || bad "agents copy" "rc=$rc"

# 10b. 不设 CODEX_AGENTS_DIR：个人范围 -> ~/.codex/agents，项目范围 -> <项目>/.codex/agents
fresh
HOME="$T/h" bash "$INST" --host codex --with-codex-agents >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.codex/agents/hq-t2.toml" ] && [ ! -e "$T/p/.codex" ] && ok "个人范围 agent 装到 ~/.codex/agents" || bad "agents user dir" "rc=$rc"
fresh
HOME="$T/h" bash "$INST" --host codex --scope project --project-dir "$T/p" --with-codex-agents >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/p/.codex/agents/hq-t2.toml" ] && [ ! -e "$T/h/.codex" ] && ok "项目范围 agent 装到 <项目>/.codex/agents" || bad "agents project dir" "rc=$rc"

# 10c. agent 目标已存在 => 3，且技能也不装（不装一半）
fresh; mkdir -p "$T/p/.codex/agents"; echo keep >"$T/p/.codex/agents/hq-t0.toml"
HOME="$T/h" bash "$INST" --host codex --scope project --project-dir "$T/p" --with-codex-agents >"$T/out" 2>&1; rc=$?
[ $rc = 3 ] && [ ! -e "$T/p/.agents/skills/hq" ] && grep -q keep "$T/p/.codex/agents/hq-t0.toml" && ok "agent 已存在退出码 3 且不装一半" || bad "agents exists" "rc=$rc"

# 11. 非法参数 => 2
for args in "" "--host foo" "--host claude --scope x" "--host claude --bogus" "--host"; do
  fresh; inst $args; rc=$?
  [ $rc = 2 ] && ok "非法参数 '$args' 退出码 2" || bad "invalid '$args'" "rc=$rc"
done

# ---------- v0.4.0：新宿主、最小集合、auto、list/update/uninstall、引导下载 ----------
REPO="$(dirname "$INST")"
# 12. 新宿主单独安装到专属目录
fresh; inst --host opencode; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.config/opencode/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.agents" ] && ok "opencode/user 装到 ~/.config/opencode/skills" || bad "opencode/user" "rc=$rc"
fresh; inst --host cursor --scope project --project-dir "$T/p"; rc=$?
[ $rc = 0 ] && [ -f "$T/p/.cursor/skills/hq-retro/SKILL.md" ] && ok "cursor/project 装到 <项目>/.cursor/skills" || bad "cursor/project" "rc=$rc"
# gemini 已移除（v0.13.0 起）：--host gemini 退出码 2 且不写入，提示里说明原因
fresh; HOME="$T/h" bash "$INST" --host gemini >"$T/out" 2>&1; rc=$?
[ $rc = 2 ] && grep -q "已不支持 Gemini CLI" "$T/out" && [ -z "$(ls -A "$T/h")" ] && ok "--host gemini 退出码 2、提示已移除、不写入" || bad "gemini removed" "rc=$rc $(head -2 "$T/out")"
fresh; HOME="$T/h" bash "$INST" --host claude,gemini >"$T/out" 2>&1; rc=$?
[ $rc = 2 ] && [ -z "$(ls -A "$T/h")" ] && ok "--host claude,gemini 也被拒绝且不写入" || bad "gemini in list" "rc=$rc"

# 13. 最小集合：共享目录优先，不给同一工具装两份
fresh; inst --host opencode,codex; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.config" ] && ok "opencode,codex 只装 ~/.agents/skills" || bad "min opencode,codex" "rc=$rc"
fresh; inst --host claude,cursor,opencode; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.claude/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.agents" ] && [ ! -e "$T/h/.cursor" ] && [ ! -e "$T/h/.config" ] && ok "claude,cursor,opencode 只装 ~/.claude/skills" || bad "min claude,cursor,opencode" "rc=$rc"
fresh; inst --host codex,codex,dsh; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.dsh" ] && ok "codex,dsh 共用 ~/.agents/skills（重复宿主去重）" || bad "min codex,dsh" "rc=$rc"
# 各工具读到的副本数：每个登记宿主在 all 最小集合下 ≤ 2（opencode 同时读两处，会提示）
fresh; inst --host all; grep -q "注意: opencode 会从 2 个目录" "$T/out" && ! grep -q "注意: cursor" "$T/out" && ok "重复读取只对 opencode 提示" || bad "dup notice" "$(grep 注意 "$T/out")"

# 14. auto：按检测目录选宿主；HQ_NO_CMD_DETECT=1 屏蔽本机命令
fresh; mkdir -p "$T/h/.cursor" "$T/h/.dsh"
HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.cursor/skills/hq/SKILL.md" ] && [ -f "$T/h/.dsh/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.claude" ] && ok "auto 检测到 cursor、dsh 并安装" || bad "auto" "rc=$rc"
# 14b. antigravity（本机形态 B 统一落 ~/.agents/skills 不多建目录；云端形态 A 或已有 ~/.gemini/skills 时落 ~/.gemini/skills；项目范围 <项目>/.agents/skills）
fresh; HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host antigravity >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ -f "$T/h/.agents/skills/hq-plan/SKILL.md" ] && [ ! -e "$T/h/.gemini" ] && ok "antigravity/user 本机形态 B 装到 ~/.agents/skills 且不新建 ~/.gemini/skills" || bad "antigravity/user form B" "rc=$rc"
fresh; mkdir -p "$T/h/.gemini/skills"
HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host antigravity >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.gemini/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.agents" ] && ok "antigravity/user 已有 ~/.gemini/skills 时装到 ~/.gemini/skills" || bad "antigravity/user form A" "rc=$rc"
fresh; inst --host antigravity --scope project --project-dir "$T/p"; rc=$?
[ $rc = 0 ] && [ -f "$T/p/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/p/.gemini" ] && ok "antigravity/project 装到 <项目>/.agents/skills" || bad "antigravity/project" "rc=$rc"
fresh; inst --host antigravity --scope project --project-dir "$T/p" --layout per-host; rc=$?
[ $rc = 0 ] && [ -f "$T/p/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/p/.gemini" ] && ok "antigravity/project per-host 退回到 <项目>/.agents/skills" || bad "antigravity/project per-host" "rc=$rc"
fresh; HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host codex,antigravity >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.gemini" ] && [ ! -e "$T/h/.codex/skills" ] && grep -q "供 codex antigravity 读取" "$T/out" && ok "codex,antigravity 最小集合共用 ~/.agents/skills" || bad "min codex,antigravity" "rc=$rc"
fresh; HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host codex,antigravity --layout per-host >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.gemini" ] && ok "codex,antigravity 本机形态 B per-host 也只装 ~/.agents/skills（无重复目录）" || bad "per-host codex,antigravity form B" "rc=$rc"
fresh; mkdir -p "$T/opt-agy"
HOME="$T/h" HQ_NO_CMD_DETECT=1 HQ_ANTIGRAVITY_OPT_DIR="$T/opt-agy" bash "$INST" --host codex,antigravity --layout per-host >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ -f "$T/h/.gemini/skills/hq/SKILL.md" ] && grep -q "注意: antigravity 会从 2 个目录" "$T/out" && ok "codex,antigravity 形态 A per-host 两处都装并提示重复读取" || bad "per-host codex,antigravity form A" "rc=$rc"
rm -rf "$T/opt-agy"
fresh; mkdir -p "$T/h/.gemini/antigravity-cli"
HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.gemini/skills" ] && ok "auto 按 ~/.gemini/antigravity-cli 检测到 antigravity（形态 B -> ~/.agents/skills）" || bad "auto antigravity" "rc=$rc"
fresh; mkdir -p "$T/h/.gemini/antigravity"
HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.gemini/skills" ] && ok "auto 按 ~/.gemini/antigravity 检测到 antigravity（桌面端 -> ~/.agents/skills）" || bad "auto antigravity app" "rc=$rc"
fresh; mkdir -p "$T/h/.gemini/skills"
HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.gemini/skills/hq/SKILL.md" ] && ok "auto 按 ~/.gemini/skills 检测到 antigravity（形态 A/Customizations）" || bad "auto antigravity skills" "rc=$rc $(tail -2 "$T/out")"
fresh; mkdir -p "$T/h/.gemini/config/skills"
HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.gemini/skills" ] && ok "auto 按 ~/.gemini/config/skills 检测到 antigravity（形态 B -> ~/.agents/skills）" || bad "auto antigravity config skills" "rc=$rc"
fresh; mkdir -p "$T/opt-agy"
HOME="$T/h" HQ_NO_CMD_DETECT=1 HQ_ANTIGRAVITY_OPT_DIR="$T/opt-agy" bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.gemini/skills/hq/SKILL.md" ] && ok "auto 按 /opt/antigravity/bin（HQ_ANTIGRAVITY_OPT_DIR）检测到 antigravity（形态 A）" || bad "auto antigravity opt" "rc=$rc $(tail -2 "$T/out")"
rm -rf "$T/opt-agy"
# 14c. 命令探测：agy 与 agy-plugin-proxy（HQ_NO_CMD_DETECT=1 时跳过）
mkdir -p "$T/agbin"
printf '#!/bin/sh\nexit 0\n' >"$T/agbin/agy-plugin-proxy"; chmod +x "$T/agbin/agy-plugin-proxy"
fresh; HOME="$T/h" PATH="$T/agbin:/usr/bin:/bin" HQ_ANTIGRAVITY_OPT_DIR="$T/no-opt" bash "$INST" --list >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -q "✓ antigravity" "$T/out" && ok "detect 通过 agy-plugin-proxy 检测到 antigravity（形态 A）" || bad "detect proxy" "rc=$rc $(grep antigravity "$T/out")"
fresh; HOME="$T/h" PATH="$T/agbin:/usr/bin:/bin" HQ_NO_CMD_DETECT=1 bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 4 ] && ok "HQ_NO_CMD_DETECT=1 屏蔽 agy-plugin-proxy 命令探测" || bad "detect proxy suppressed" "rc=$rc"
rm -f "$T/agbin/agy-plugin-proxy"
printf '#!/bin/sh\nexit 0\n' >"$T/agbin/agy"; chmod +x "$T/agbin/agy"
fresh; HOME="$T/h" PATH="$T/agbin:/usr/bin:/bin" HQ_ANTIGRAVITY_OPT_DIR="$T/no-opt" bash "$INST" --list >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -q "✓ antigravity" "$T/out" && ok "detect 通过 agy 命令检测到 antigravity（形态 B）" || bad "detect agy" "rc=$rc"
fresh; HOME="$T/h" PATH="$T/agbin:/usr/bin:/bin" HQ_NO_CMD_DETECT=1 bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 4 ] && ok "HQ_NO_CMD_DETECT=1 屏蔽 agy 命令探测" || bad "detect agy suppressed" "rc=$rc"
rm -rf "$T/agbin"
fresh; mkdir -p "$T/h/.gemini"
HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 4 ] && ok "只有 ~/.gemini（Gemini CLI）不算 antigravity" || bad "auto gemini dir" "rc=$rc"
fresh; HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host auto >"$T/out" 2>&1; rc=$?
[ $rc = 4 ] && [ -z "$(ls -A "$T/h")" ] && ok "auto 什么都没检测到 => 4 且不写入" || bad "auto none" "rc=$rc"

# 15. 安装记录与 skill-path
fresh; inst --host codex
grep -q '"version":"'"$(sed -n 's/^HQ_VERSION=//p' "$INST")"'"' "$T/h/.agents/skills/hq/.hq-install.json" 2>/dev/null && grep -q '"hosts":\["codex"\]' "$T/h/.agents/skills/hq/.hq-install.json" && ok "写入 .hq-install.json" || bad "marker" "$(cat "$T/h/.agents/skills/hq/.hq-install.json" 2>&1)"
[ "$(cat "$T/h/.hq/skill-path" 2>/dev/null)" = "$T/h/.agents/skills/hq" ] && ok "写入 ~/.hq/skill-path" || bad "skill-path" "$(cat "$T/h/.hq/skill-path" 2>&1)"
fresh; inst --host codex --scope project --project-dir "$T/p"
[ ! -e "$T/h/.hq" ] && ok "项目范围不写 ~/.hq" || bad "project skill-path" "written"

# 16. --list 不写入
fresh; mkdir -p "$T/h/.cursor"; HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --list >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -q "✓ cursor" "$T/out" && grep -q "\.cursor/skills" "$T/out" && [ "$(find "$T/h" -type f | wc -l | tr -d ' ')" = 0 ] && ok "--list 显示检测和计划且不写入" || bad "--list" "rc=$rc"

# 17b. --update：旧版本没有的技能（hq-plan）补装到已更新 hq 的目录，沿用 hq 的宿主记录
fresh; inst --host claude; rm -rf "$T/h/.claude/skills/hq-plan"
inst --update; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.claude/skills/hq-plan/SKILL.md" ] && grep -q '"hosts":\["claude"' "$T/h/.claude/skills/hq-plan/.hq-install.json" && grep -q "新增 .*hq-plan" "$T/out" && ok "--update 补装新增的技能" || bad "--update new skill" "rc=$rc $(tail -3 "$T/out")"
inst --update; rc=$?
[ $rc = 0 ] && ! grep -q "新增" "$T/out" && ok "--update 再次运行不重复新增" || bad "--update idempotent" "rc=$rc"

# 17. --update：只更新有安装记录的副本。副本里多出的文件算本地改动：先列出、不改任何文件（退出码 3），
#     加 --force 才覆盖，旧副本另存到 ~/.hq-orchestrator/backup/（v0.24.6 及以前直接删掉 junk、退出码 0）
fresh; inst --host claude; inst --host codex
echo junk >"$T/h/.claude/skills/hq/junk"; sed -i.bak 's/"version":"[^"]*"/"version":"0.0.1"/' "$T/h/.claude/skills/hq/.hq-install.json"
rm -f "$T/h/.agents/skills/hq/.hq-install.json" "$T/h/.agents/skills/hq-retro/.hq-install.json"; echo old >"$T/h/.agents/skills/hq/old"
inst --update; rc=$?
[ $rc = 3 ] && [ -f "$T/h/.claude/skills/hq/junk" ] && grep -q "本地新增 junk" "$T/out" && grep -q '0.0.1' "$T/h/.claude/skills/hq/.hq-install.json" && ok "--update 遇到本地改动先列出、不改任何文件（退出码 3）" || bad "--update local change" "rc=$rc"
inst --update --force; rc=$?
[ $rc = 0 ] && [ ! -e "$T/h/.claude/skills/hq/junk" ] && grep -q "0.0.1 -> " "$T/out" && ! grep -q '0.0.1' "$T/h/.claude/skills/hq/.hq-install.json" && [ -f "$T/h/.agents/skills/hq/old" ] && grep -q "没有安装记录" "$T/out" \
  && [ -n "$(find "$T/h/.hq-orchestrator/backup" -path '*/.claude/skills/hq/junk' 2>/dev/null)" ] && ok "--update --force 只更新有记录的副本，旧副本另存" || bad "--update" "rc=$rc $(tail -3 "$T/out")"

# 18. --uninstall：删有记录的，留无记录的；再次卸载 => 4
inst --uninstall; rc=$?
[ $rc = 0 ] && [ ! -e "$T/h/.claude/skills/hq" ] && [ -f "$T/h/.agents/skills/hq/old" ] && [ ! -e "$T/h/.hq/skill-path" ] && ok "--uninstall 只删有记录的副本" || bad "--uninstall" "rc=$rc"
inst --uninstall; rc=$?
[ $rc = 4 ] && ok "无可卸载副本 => 4" || bad "uninstall none" "rc=$rc"

# 19. 引导下载：脚本单独运行（无 skills/）时从 HQ_REPO_URL 克隆 HQ_REF 再安装
if command -v git >/dev/null 2>&1; then
  fresh; rm -rf "$T/src" "$T/boot" "$T/cache"; mkdir -p "$T/src" "$T/boot"
  (cd "$REPO" && tar cf - --exclude=.git .) | (cd "$T/src" && tar xf -)
  (cd "$T/src" && git init -q && git config gc.auto 0 && git config maintenance.auto false && git add -A && git -c user.email=t@t -c user.name=t commit -qm s && git tag v9.9.9) >/dev/null 2>&1
  cp "$INST" "$T/boot/install.sh"
  HOME="$T/h" HQ_REPO_URL="$T/src" HQ_REF=v9.9.9 HQ_CACHE_DIR="$T/cache" bash "$T/boot/install.sh" --host claude >"$T/out" 2>&1; rc=$?
  [ $rc = 0 ] && [ -f "$T/cache/v9.9.9/install.sh" ] && [ -f "$T/h/.claude/skills/hq/SKILL.md" ] && ok "引导下载后安装" || bad "bootstrap" "rc=$rc $(tail -2 "$T/out")"
  # 通过管道运行（curl | bash 的形态）
  fresh; HOME="$T/h" HQ_REPO_URL="$T/src" HQ_REF=v9.9.9 HQ_CACHE_DIR="$T/cache" bash -s -- --host codex <"$T/boot/install.sh" >"$T/out" 2>&1; rc=$?
  [ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && ok "管道运行（curl | bash）可用" || bad "bootstrap pipe" "rc=$rc $(tail -2 "$T/out")"
  fresh; HOME="$T/h" HQ_REPO_URL="$T/src" HQ_REF=v0.0.0-nope HQ_CACHE_DIR="$T/cache" bash "$T/boot/install.sh" --host claude >"$T/out" 2>&1; rc=$?
  [ $rc = 5 ] && [ ! -e "$T/h/.claude" ] && ok "下载失败 => 5 且不写入" || bad "bootstrap fail" "rc=$rc"
else
  echo "SKIP: 没有 git，跳过引导下载测试"
fi

# 19b. --latest：查仓库最新的 vX.Y.Z 标签，比本脚本新就下载那个版本执行，否则用本脚本
if command -v git >/dev/null 2>&1; then
  cur=$(sed -n 's/^HQ_VERSION=//p' "$INST")
  rm -rf "$T/src2" "$T/old" "$T/cache2"; mkdir -p "$T/src2" "$T/old"
  (cd "$REPO" && tar cf - --exclude=.git .) | (cd "$T/src2" && tar xf -)
  (cd "$T/old" && git init -q && echo x >f && git add f && git -c user.email=t@t -c user.name=t commit -qm o && git tag v0.0.1 && git tag v0.9.0-rc1) >/dev/null 2>&1
  (cd "$T/src2" && git init -q && git config gc.auto 0 && git config maintenance.auto false && git add -A && git -c user.email=t@t -c user.name=t commit -qm a && git tag v0.0.1 \
    && sed -i.bak 's/^HQ_VERSION=.*/HQ_VERSION=9.10.0/' install.sh && rm -f install.bak && git -c user.email=t@t -c user.name=t commit -qam b && git tag v9.10.0 \
    && git tag v9.9.0 HEAD~1) >/dev/null 2>&1
  lat() { HOME="$T/h" HQ_REPO_URL="$1" HQ_CACHE_DIR="$T/cache2" bash "$INST" "${@:2}" >"$T/out" 2>&1; }
  fresh; inst --host claude --scope project --project-dir "$T/p"
  lat "$T/src2" --update --latest --scope project --project-dir "$T/p"; rc=$?
  [ $rc = 0 ] && grep -q '"version":"9.10.0"' "$T/p/.claude/skills/hq/.hq-install.json" && grep -q 'v9.10.0' "$T/out" \
    && ok "--update --latest 按数字比较选最新标签（9.10.0 > 9.9.0）并升级" || bad "--latest newer" "rc=$rc $(tail -2 "$T/out")"
  fresh; inst --host claude --scope project --project-dir "$T/p"
  lat "$T/old" --update --latest --scope project --project-dir "$T/p"; rc=$?
  [ $rc = 0 ] && grep -q "\"version\":\"$cur\"" "$T/p/.claude/skills/hq/.hq-install.json" && grep -q '比最新发布版本 v0.0.1 还新' "$T/out" \
    && ok "--latest 不会降级，且忽略非 vX.Y.Z 标签" || bad "--latest older" "rc=$rc $(tail -2 "$T/out")"
  fresh; HOME="$T/h" HQ_REPO_URL="$T/src2" HQ_CACHE_DIR="$T/cache2" bash -s -- --host claude --latest <"$INST" >"$T/out" 2>&1; rc=$?
  [ $rc = 0 ] && grep -q '"version":"9.10.0"' "$T/h/.claude/skills/hq/.hq-install.json" && ok "管道运行加 --latest 装最新版本" || bad "--latest pipe" "rc=$rc $(tail -2 "$T/out")"
  fresh; lat "$T/nope" --list --latest; rc=$?
  [ $rc = 5 ] && ok "--latest 查不到版本 => 5" || bad "--latest unreachable" "rc=$rc"
  fresh; HOME="$T/h" HQ_REF=v1.0.0 HQ_REPO_URL="$T/src2" bash "$INST" --list --latest >"$T/out" 2>&1; rc=$?
  [ $rc = 2 ] && ok "--latest 与 HQ_REF 同用 => 2" || bad "--latest + HQ_REF" "rc=$rc"
else
  echo "SKIP: 没有 git，跳过 --latest 测试"
fi

# 19c. 重复安装提醒：个人 + 项目各一份、插件 + 副本
fresh; inst --host claude; inst --host claude --scope project --project-dir "$T/p"
inst --list --scope project --project-dir "$T/p"
grep -q '个人目录和项目里都装了 hq' "$T/out" && ok "--list 提醒个人与项目重复安装" || bad "dup personal+project" "$(tail -3 "$T/out")"
sed -i.bak 's/"version":"[^"]*"/"version":"0.1.0"/' "$T/h/.claude/skills/hq/.hq-install.json" && rm -f "$T/h/.claude/skills/hq/.hq-install.json.bak"
inst --update --scope project --project-dir "$T/p"
grep -q '本机实际跑的是个人副本 v0.1.0' "$T/out" && ok "--update 后提醒个人副本版本不同" || bad "dup version differ" "$(tail -3 "$T/out")"
fresh; inst --host claude --scope project --project-dir "$T/p"
inst --list --scope project --project-dir "$T/p"
! grep -q '注意:' "$T/out" && ok "只有一份时不提醒" || bad "dup false positive" "$(grep '注意' "$T/out")"
mkdir -p "$T/h/.claude/plugins/cache/hq-orchestrator-marketplace/hq-orchestrator/0.13.0/skills/hq" && touch "$T/h/.claude/plugins/cache/hq-orchestrator-marketplace/hq-orchestrator/0.13.0/skills/hq/SKILL.md"
inst --list --scope project --project-dir "$T/p"
grep -q '还装了 Claude Code 插件' "$T/out" && grep -q '/hq-orchestrator:hq' "$T/out" && ok "--list 提醒插件与副本并存" || bad "dup plugin" "$(tail -3 "$T/out")"

# 20. 版本号一致：install.sh 与 plugin.json、marketplace.json
v=$(sed -n 's/^HQ_VERSION=//p' "$INST")
grep -q "\"version\": \"$v\"" "$REPO/.claude-plugin/plugin.json" && grep -q "\"version\": \"$v\"" "$REPO/.claude-plugin/marketplace.json" && ok "版本号一致 ($v)" || bad "version" "install.sh=$v"

# 21. 登记表的每个宿主都有说明，读取目录都在 skill-dirs.tsv 里
okreg=1
while read -r id lv pr rd rest; do case "$id" in ''|\#*) continue;; esac
  for k in $(echo "$pr,$rd" | tr ',' ' '); do grep -Eq "^$k[[:space:]]" "$REPO/adapters/skill-dirs.tsv" || { okreg=0; echo "  $id: 未登记目录 $k"; }; done
  case "$lv" in native) [ -f "$REPO/skills/hq/references/hosts/$id.md" ] || [ "$id" = claude ] || { okreg=0; echo "  $id: 缺宿主文档"; };; basic) ;; *) okreg=0;; esac
done <"$REPO/adapters/hosts.tsv"
[ -f "$REPO/skills/hq/references/hosts/generic.md" ] || okreg=0
[ $okreg = 1 ] && ok "登记表自洽" || bad "registry" "见上"

# 22. 非法 --layout / 缺 --host
for args in "--host claude --layout x" "--force"; do
  fresh; inst $args; rc=$?
  [ $rc = 2 ] && ok "非法参数 '$args' 退出码 2" || bad "invalid '$args'" "rc=$rc"
done

# ---------- v0.4.1：模板生成器、--with-agents、OpenCode ----------
R="$REPO/adapters/render.sh"
# 23. 仓库里的模板与生成器输出一致（防止手改漂移）
bash "$R" --format codex --check "$REPO/adapters/codex/agents" >"$T/out" 2>&1 && ok "codex 模板与 tiers.tsv 一致" || bad "codex render check" "$(cat "$T/out")"
bash "$R" --format opencode --check "$REPO/adapters/opencode/agents" >"$T/out" 2>&1 && ok "opencode 模板与 tiers.tsv 一致" || bad "opencode render check" "$(cat "$T/out")"
# 24. opencode 模板是 V2 格式：mode: subagent，没有 V1 字段，默认不写 model
bad24=""
for f in "$REPO"/adapters/opencode/agents/hq-t*.md; do
  head -1 "$f" | grep -qx -- '---' || bad24="$bad24 $(basename "$f"):no-frontmatter"
  fm=$(awk 'NR==1{next} /^---$/{exit} {print}' "$f")
  echo "$fm" | grep -qx 'mode: subagent' || bad24="$bad24 $(basename "$f"):mode"
  echo "$fm" | grep -Eq '^(tools|permission|temperature|maxSteps|prompt|disable|name|model):' && bad24="$bad24 $(basename "$f"):v1-or-model"
done
[ -z "$bad24" ] && [ "$(ls "$REPO"/adapters/opencode/agents/hq-t*.md | wc -l | tr -d ' ')" = 5 ] && ok "opencode 模板为 V2 subagent 格式" || bad "opencode fmt" "$bad24"
# 25. --model-map：opencode 自动追加 #<思考深度>，显式 variant 保留；codex 填模型名
rm -rf "$T/r"; bash "$R" --format opencode --out "$T/r" --model-map 'T0=openai/m-small,T4=anthropic/m-big#max' >/dev/null 2>&1
grep -qx 'model: openai/m-small#low' "$T/r/hq-t0.md" && grep -qx 'model: anthropic/m-big#max' "$T/r/hq-t4.md" && ! grep -q '^model:' "$T/r/hq-t2.md" && ok "opencode --model-map 生成 provider/model#variant" || bad "opencode map" "$(grep -h model "$T/r"/*.md)"
rm -rf "$T/r"; bash "$R" --format codex --out "$T/r" --model-map 'T3=gpt-big' >/dev/null 2>&1
grep -qx 'model = "gpt-big"' "$T/r/hq-t3.toml" && grep -qx 'model_reasoning_effort = "high"' "$T/r/hq-t3.toml" && grep -q '^model = "<' "$T/r/hq-t0.toml" && ok "codex --model-map 填模型、其余保留占位符" || bad "codex map" "-"
for m in 'T9=a/b' 'T0=' 'T0=nomodelslash' 'T0=a/b c'; do
  bash "$R" --format opencode --out "$T/r2" --model-map "$m" >/dev/null 2>&1; rc=$?
  [ $rc = 2 ] && ok "非法 --model-map '$m' 退出码 2" || bad "bad map '$m'" "rc=$rc"
done
# 26. install --with-agents：opencode 模板进 ~/.config/opencode/agents / <项目>/.opencode/agents
fresh; HOME="$T/h" bash "$INST" --host opencode --with-agents >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ "$(ls "$T/h/.config/opencode/agents"/hq-t*.md 2>/dev/null | wc -l | tr -d ' ')" = 5 ] && [ ! -e "$T/h/.codex" ] && grep -q "档位不生效" "$T/out" && ok "opencode --with-agents 个人范围" || bad "opencode agents user" "rc=$rc"
fresh; HOME="$T/h" bash "$INST" --host opencode --scope project --project-dir "$T/p" --with-agents --model-map 'T0=x/y,T1=x/y,T2=x/y,T3=x/z,T4=x/z' >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -qx 'model: x/z#high' "$T/p/.opencode/agents/hq-t4.md" && [ ! -e "$T/h/.config/opencode/agents" ] && ok "opencode --with-agents --model-map 项目范围" || bad "opencode agents project" "rc=$rc $(tail -2 "$T/out")"
# 27. --with-agents 对多个宿主：codex + opencode 都装；对没有模板的宿主给提示
fresh; HOME="$T/h" bash "$INST" --host codex,opencode --with-agents >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.codex/agents/hq-t2.toml" ] && [ -f "$T/h/.config/opencode/agents/hq-t2.md" ] && ok "codex,opencode --with-agents 两种模板都装" || bad "multi agents" "rc=$rc"
fresh; HOME="$T/h" bash "$INST" --host codex,opencode --with-agents --model-map 'T0=a/b' >"$T/out" 2>&1; rc=$?
[ $rc = 2 ] && [ -z "$(ls -A "$T/h")" ] && ok "--model-map 对应多个宿主 => 2 且不写入" || bad "map multi" "rc=$rc"
fresh; HOME="$T/h" bash "$INST" --host claude --with-agents >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -q "没有子代理模板" "$T/out" && [ ! -e "$T/h/.codex" ] && ok "claude --with-agents 提示无模板" || bad "claude agents" "rc=$rc"
# 28. opencode 模板已存在 => 3 且不装一半；OPENCODE_AGENTS_DIR 覆盖
fresh; mkdir -p "$T/ag"; echo keep >"$T/ag/hq-t1.md"
HOME="$T/h" OPENCODE_AGENTS_DIR="$T/ag" bash "$INST" --host opencode --with-agents >"$T/out" 2>&1; rc=$?
[ $rc = 3 ] && grep -q keep "$T/ag/hq-t1.md" && [ ! -e "$T/h/.config/opencode/skills/hq" ] && ok "opencode 模板已存在 => 3 且不装一半" || bad "opencode agents exists" "rc=$rc"
# 29. dry-run + model-map 不写入
fresh; HOME="$T/h" bash "$INST" --host opencode --with-agents --model-map 'T0=a/b' --dry-run >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ -z "$(find "$T/h" -type f)" ] && ok "dry-run + --model-map 不写入" || bad "dry map" "rc=$rc"

# 32b. --model-map auto：读本机 codex 的模型目录推荐映射；读不到时退出码 2；只支持 codex 模板
mkdir -p "$T/fc"; CAT="$(dirname "$INST")/tests/fixtures/codex-models/catalog.json"
printf '#!/bin/sh\n[ "$1 $2" = "debug models" ] && cat "%s" && exit 0\nexit 1\n' "$CAT" >"$T/fc/codex"; chmod +x "$T/fc/codex"
fresh; PATH="$T/fc:$PATH" HOME="$T/h" CODEX_HOME="$T/h/.codex" bash "$INST" --host codex --with-agents --model-map auto >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -qx 'model = "m-small"' "$T/h/.codex/agents/hq-t0.toml" && grep -qx 'model = "m-big"' "$T/h/.codex/agents/hq-t4.toml" && grep -q "推荐的映射" "$T/out" && ok "codex --model-map auto 按模型目录填模型" || bad "codex map auto" "rc=$rc $(tail -2 "$T/out")"
printf '#!/bin/sh\nexit 1\n' >"$T/fc/codex"
fresh; PATH="$T/fc:$PATH" HOME="$T/h" CODEX_HOME="$T/h/.codex" bash "$INST" --host codex --with-agents --model-map auto >"$T/out" 2>&1; rc=$?
[ $rc = 2 ] && [ ! -e "$T/h/.codex/agents" ] && ok "读不到 codex 模型目录时 --model-map auto 退出码 2" || bad "codex map auto missing" "rc=$rc"
fresh; HOME="$T/h" bash "$INST" --host opencode --with-agents --model-map auto >"$T/out" 2>&1; rc=$?
[ $rc = 2 ] && ok "--model-map auto 只支持 codex" || bad "map auto opencode" "rc=$rc"

# 32c. --help：每个参数都出现在说明里，并且每个参数块带例子；参数错误时只提示看 --help，不刷整屏说明
bash "$INST" --help >"$T/help" 2>&1; rc=$?
opts=$(grep -oE '^    --[a-z-]+\)' "$INST" | tr -d ' )' | sort -u)
miss=""; for o in $opts; do grep -q -- "$o" "$T/help" || miss="$miss $o"; done
[ $rc = 0 ] && [ -z "$miss" ] && ok "--help 列出全部参数" || bad "help options" "rc=$rc 缺:$miss"
n_opt=$(grep -cE '^  --[a-z-]+' "$T/help"); n_ex=$(grep -c '例：' "$T/help")
[ "$n_ex" -ge "$n_opt" ] && ok "--help 每个参数都有例子（$n_opt 个参数，$n_ex 处例子）" || bad "help examples" "参数 $n_opt 例子 $n_ex"
bash "$INST" --bogus >"$T/out" 2>&1; rc=$?
[ $rc = 2 ] && grep -q -- "--help" "$T/out" && [ "$(wc -l <"$T/out")" -le 3 ] && ok "参数错误时只给简短提示" || bad "short error" "rc=$rc"

# 33. macOS 自带 bash 3.2 在 UTF-8 locale 下会把非 ASCII 字节当成变量名的一部分（如 $ 后跟 s 再跟全角括号，会被读成变量 s\xEF…，set -u 下报 unbound variable）；
#     所以紧跟非 ASCII 字符的变量必须写成 ${var}
ROOTD="$(dirname "$INST")"
# v0.23.0 --with-codex-rules：放行装好的 cli-worker.sh；不加不写；已存在需 --force；dry-run 不写
fresh; HOME="$T/h" bash "$INST" --host codex >"$T/out" 2>&1; [ ! -e "$T/h/.codex/rules" ] && ok "默认不写 Codex 规则" || bad "rules default" "written"
fresh; HOME="$T/h" bash "$INST" --host codex --with-codex-rules >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -qF "\"bash\", [\"$T/h/.agents/skills/hq/scripts/cli-worker.sh\"]" "$T/h/.codex/rules/hq.rules" && ok "--with-codex-rules 写 ~/.codex/rules/hq.rules 并放行装好的 cli-worker" || bad "rules user" "rc=$rc $(cat "$T/out")"
HOME="$T/h" bash "$INST" --host codex --with-codex-rules >"$T/out" 2>&1; rc=$?
[ $rc = 3 ] && ok "规则已存在不加 --force -> 3" || bad "rules exists" "rc=$rc"
fresh; HOME="$T/h" bash "$INST" --host codex --scope project --project-dir "$T/p" --with-codex-rules >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -qF "$T/p/.agents/skills/hq/scripts/cli-worker.sh" "$T/p/.codex/rules/hq.rules" && grep -q '信任' "$T/out" && ok "--with-codex-rules 项目范围写 <项目>/.codex/rules" || bad "rules project" "rc=$rc"
fresh; HOME="$T/h" bash "$INST" --host codex --with-codex-rules --dry-run >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && [ ! -e "$T/h/.codex/rules" ] && grep -q 'dry-run.*放行规则' "$T/out" && ok "--with-codex-rules --dry-run 不写" || bad "rules dry-run" "rc=$rc"

hits=$(cd "$ROOTD" && find install.sh adapters skills tests scripts -name '*.sh' -exec perl -ne 'print "$ARGV:$.: $_" if /(?<!\\)\$[A-Za-z_][A-Za-z0-9_]*[^\x00-\x7F]/; close ARGV if eof' {} +)
[ -z "$hits" ] && ok "紧跟非 ASCII 的变量都带花括号（兼容 bash 3.2）" || bad "bash 3.2 多字节变量名" "$hits"

# ===== F7 安装与升级（2026-12-15 交叉评审 CX-03、C-18～C-22、AG-07、AG-D04） =====
RD="$(dirname "$INST")"
mksrc() {  # 可改动的安装包副本 $T/src3（版本号 $1，默认不改）
  rm -rf "$T/src3"; mkdir -p "$T/src3"
  (cd "$RD" && cp -R install.sh skills adapters CHANGELOG.md "$T/src3/")
  find "$T/src3" -name __pycache__ -prune -exec rm -rf {} + 2>/dev/null
  [ -n "${1:-}" ] && sed -i.bak "s/^HQ_VERSION=.*/HQ_VERSION=$1/" "$T/src3/install.sh" && rm -f "$T/src3/install.sh.bak"
  return 0
}
inst3() { HOME="$T/h" CODEX_AGENTS_DIR="$T/ag" bash "$T/src3/install.sh" "$@" >"$T/out" 2>&1; }
ver_of() { sed -n 's/.*"version":"\([^"]*\)".*/\1/p' "$1/.hq-install.json" 2>/dev/null; }

# F7-1 (CX-03) 安装包缺技能：--update 退出码 5，已装副本原样保留（以前先删后复制，缺的技能直接没了、还报成功）
fresh; inst --host claude; mksrc 9.0.0; rm -rf "$T/src3/skills/hq-plan"
inst3 --update; rc=$?
[ $rc = 5 ] && [ -f "$T/h/.claude/skills/hq-plan/SKILL.md" ] && [ "$(ver_of "$T/h/.claude/skills/hq")" != 9.0.0 ] && grep -q "安装包不完整" "$T/out" \
  && ok "安装包缺技能 => --update 退出码 5，已装副本不动" || bad "CX-03 missing source" "rc=$rc $(tail -2 "$T/out")"
fresh; inst3 --host claude; rc=$?
[ $rc = 5 ] && [ ! -e "$T/h/.claude" ] && ok "安装包缺技能 => 安装退出码 5 且不写入" || bad "CX-03 install" "rc=$rc"

# F7-2 (C-18) 复制失败（源文件读不了）、目录写不了：退出码 6，已装副本原样保留
fresh; inst --host claude; mksrc 9.0.0; chmod 000 "$T/src3/skills/hq/calibration.md"
if [ -r "$T/src3/skills/hq/calibration.md" ]; then echo "SKIP: 以 root 运行，chmod 不生效，跳过复制失败测试"
else
  inst3 --update; rc=$?
  [ $rc = 6 ] && [ "$(ver_of "$T/h/.claude/skills/hq")" != 9.0.0 ] && [ -s "$T/h/.claude/skills/hq/calibration.md" ] && [ -z "$(ls -A "$T/h/.claude/skills" | grep '^\.hq-stage')" ] \
    && ok "复制失败 => 退出码 6，已装副本不动、暂存目录已清理" || bad "C-18 copy fail" "rc=$rc $(tail -2 "$T/out")"
fi
chmod 644 "$T/src3/skills/hq/calibration.md"
fresh; inst --host claude; mksrc 9.0.0; chmod 555 "$T/h/.claude/skills"
if [ -w "$T/h/.claude/skills" ]; then echo "SKIP: 以 root 运行，跳过目录写不了测试"
else
  inst3 --update; rc=$?
  [ $rc = 6 ] && [ "$(ver_of "$T/h/.claude/skills/hq")" != 9.0.0 ] && ok "目录写不了 => 退出码 6，已装副本不动" || bad "C-18 readonly" "rc=$rc $(tail -2 "$T/out")"
fi
chmod 755 "$T/h/.claude/skills"

# F7-3 (C-19) --uninstall --host 只删这些工具的副本；与没选的工具共用的目录保留
fresh; inst --host claude; inst --host codex
inst --uninstall --host codex; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.claude/skills/hq/SKILL.md" ] && [ ! -e "$T/h/.agents/skills/hq" ] && ok "--uninstall --host codex 不删 claude 的副本" || bad "C-19 uninstall host" "rc=$rc"
fresh; inst --host opencode; inst --uninstall --host codex; rc=$?
[ $rc = 4 ] && [ -f "$T/h/.config/opencode/skills/hq/SKILL.md" ] && ok "--uninstall --host 没有匹配的副本 => 4" || bad "C-19 none" "rc=$rc"
fresh; inst --host dsh,codex --layout minimal
if grep -q '"dsh"' "$T/h/.agents/skills/hq/.hq-install.json" 2>/dev/null; then
  inst --uninstall --host codex; rc=$?
  [ $rc = 0 ] && [ -f "$T/h/.agents/skills/hq/SKILL.md" ] && grep -q "还供 dsh 读取" "$T/out" && ok "--uninstall --host 保留其他工具也在读的副本" || bad "C-19 shared" "rc=$rc $(tail -2 "$T/out")"
else ok "（dsh,codex 不共用目录，跳过共用副本检查）"; fi
fresh; inst --host claude; inst --host codex; echo mine >"$T/h/.claude/skills/hq/mine"; mksrc 9.0.0
inst3 --update --host codex; rc=$?
[ $rc = 0 ] && [ "$(ver_of "$T/h/.agents/skills/hq")" = 9.0.0 ] && [ "$(ver_of "$T/h/.claude/skills/hq")" != 9.0.0 ] && [ -f "$T/h/.claude/skills/hq/mine" ] \
  && ok "--update --host codex 只处理 codex 的副本（claude 副本的本地改动不挡、也不动）" || bad "update host" "rc=$rc $(tail -2 "$T/out")"

# F7-4 (C-20) 新版本去掉的技能、已不支持的目录（gemini）：--list 标为孤儿，--update 移到备份目录，--uninstall 删除
fresh; inst --host claude; mksrc 9.0.0
sed -i.bak 's/ hq-blueprint hq-launch)/ hq-blueprint)/' "$T/src3/install.sh"; rm -rf "$T/src3/skills/hq-launch" "$T/src3/install.sh.bak"
inst3 --list; grep -q "hq-launch.*孤儿" "$T/out" && ok "--list 标出孤儿副本" || bad "C-20 list" "$(grep launch "$T/out")"
inst3 --update; rc=$?
[ $rc = 0 ] && [ ! -e "$T/h/.claude/skills/hq-launch" ] && grep -q "移走孤儿副本.*hq-launch" "$T/out" && [ -n "$(find "$T/h/.hq-orchestrator/backup" -path '*/hq-launch/SKILL.md')" ] \
  && ok "--update 把孤儿副本移到备份目录" || bad "C-20 update orphan" "rc=$rc $(tail -3 "$T/out")"
# 原 Gemini CLI 项目级目录 <项目>/.gemini/skills 仍标孤儿；但个人 ~/.gemini/skills 归 Antigravity 管理，绝不当孤儿移走
fresh; mkdir -p "$T/p/.gemini/skills"
for s in hq hq-retro; do cp -R "$RD/skills/$s" "$T/p/.gemini/skills/$s"
  printf '{"name":"%s","version":"0.11.2","source":"/x","dir_key":"gemini","scope":"project","hosts":["gemini"],"installed_at":"2026-11-30T00:00:00Z"}\n' "$s" >"$T/p/.gemini/skills/$s/.hq-install.json"; done
inst --host claude --scope project --project-dir "$T/p"; inst --list --scope project --project-dir "$T/p"
[ "$(grep -c '\.gemini/skills/hq.*孤儿' "$T/out")" = 2 ] && ok "--list 标出项目级 .gemini/skills 里的孤儿副本" || bad "C-20 proj gemini list" "$(grep gemini "$T/out")"
inst --uninstall --scope project --project-dir "$T/p"; rc=$?
[ $rc = 0 ] && [ -z "$(ls -A "$T/p/.gemini/skills")" ] && ok "--uninstall 删除项目级 .gemini/skills 孤儿副本" || bad "C-20 proj gemini uninstall" "rc=$rc"

# Antigravity 形态 A ~/.gemini/skills 完整生命周期（安装 / --list / --update 不误判孤儿 / --uninstall）
fresh; mkdir -p "$T/h/.gemini/skills"; inst --host antigravity; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.gemini/skills/hq/SKILL.md" ] && grep -q '"dir_key":"gemini-skills"' "$T/h/.gemini/skills/hq/.hq-install.json" \
  && [ "$(cat "$T/h/.hq/skill-path" 2>/dev/null)" = "$T/h/.gemini/skills/hq" ] \
  && ok "antigravity 形态 A 安装写入 ~/.gemini/skills 与安装记录、skill-path" || bad "agy lifecycle install" "rc=$rc"
inst --list; rc=$?
[ $rc = 0 ] && grep -q '\.gemini/skills/hq  v' "$T/out" && ! grep -q '\.gemini/skills/hq.*孤儿' "$T/out" \
  && ok "--list 将 ~/.gemini/skills/hq* 识别为受管副本（非孤儿）" || bad "agy lifecycle list" "$(grep gemini "$T/out")"
mksrc 9.0.0; inst3 --update; rc=$?
[ $rc = 0 ] && [ "$(ver_of "$T/h/.gemini/skills/hq")" = 9.0.0 ] && [ -f "$T/h/.gemini/skills/hq-plan/SKILL.md" ] \
  && ! grep -q "移走孤儿副本.*\.gemini/skills" "$T/out" \
  && ok "~/.gemini/skills 有 .hq-install.json 时 --update 原地升级，不被误判为 orphan 移走" || bad "agy no orphan" "rc=$rc $(tail -4 "$T/out")"
inst --uninstall --host antigravity; rc=$?
[ $rc = 0 ] && [ ! -e "$T/h/.gemini/skills/hq" ] && [ ! -e "$T/h/.hq/skill-path" ] \
  && ok "--uninstall --host antigravity 卸载 ~/.gemini/skills 副本并清理 skill-path" || bad "agy uninstall" "rc=$rc"
# 旧版遗留在 ~/.gemini/skills 带 dir_key=gemini 的副本也不再被误判为孤儿，--update 原地升级为 antigravity
fresh; mkdir -p "$T/h/.gemini/skills"
for s in hq hq-retro; do cp -R "$RD/skills/$s" "$T/h/.gemini/skills/$s"
  printf '{"name":"%s","version":"0.11.2","source":"/x","dir_key":"gemini","scope":"user","hosts":["gemini"],"installed_at":"2026-11-30T00:00:00Z"}\n' "$s" >"$T/h/.gemini/skills/$s/.hq-install.json"; done
mksrc 9.0.0; inst3 --update --host antigravity; rc=$?
[ $rc = 0 ] && [ "$(ver_of "$T/h/.gemini/skills/hq")" = 9.0.0 ] && [ -f "$T/h/.gemini/skills/hq-launch/SKILL.md" ] \
  && grep -q '"hosts":\["antigravity"\]' "$T/h/.gemini/skills/hq/.hq-install.json" && ! grep -q "移走孤儿副本" "$T/out" \
  && ok "~/.gemini/skills 遗留旧安装记录由 --update 原地升级为 antigravity，不移走" || bad "agy legacy marker" "rc=$rc $(tail -4 "$T/out")"

# Antigravity Customizations / update_skill 无 .hq-install.json 既有副本：识别、防误覆盖、--force 差异展示与备份接管
fresh; mkdir -p "$T/h/.gemini/skills"
for s in hq hq-retro; do cp -R "$RD/skills/$s" "$T/h/.gemini/skills/$s"; done
echo "| 自定义 Antigravity |" >>"$T/h/.gemini/skills/hq/calibration.md"
inst --list; rc=$?
[ $rc = 0 ] && grep -q '\.gemini/skills/hq  （无安装记录' "$T/out" && grep -q 'Antigravity' "$T/out" \
  && ok "--list 明确识别无 .hq-install.json 的 ~/.gemini/skills 副本" || bad "agy unmanaged list" "$(grep gemini "$T/out")"
mksrc 9.0.0; inst3 --update --host antigravity; rc=$?
[ $rc = 3 ] && grep -q "自定义 Antigravity" "$T/h/.gemini/skills/hq/calibration.md" && grep -q "无安装记录" "$T/out" \
  && grep -q "calibration.md" "$T/out" && grep -q -- "--force" "$T/out" \
  && ok "无 .hq-install.json 的 ~/.gemini/skills 副本默认不覆盖（退出码 3 并展示差异）" || bad "agy unmanaged guard" "rc=$rc $(tail -5 "$T/out")"
inst3 --update --host antigravity --force; rc=$?
[ $rc = 0 ] && [ "$(ver_of "$T/h/.gemini/skills/hq")" = 9.0.0 ] && [ -f "$T/h/.gemini/skills/hq-plan/SKILL.md" ] \
  && ! grep -q "自定义 Antigravity" "$T/h/.gemini/skills/hq/calibration.md" \
  && grep -rq "自定义 Antigravity" "$T/h/.hq-orchestrator/backup" \
  && ok "--update --host antigravity --force 备份旧副本并安全接管全部技能" || bad "agy unmanaged force" "rc=$rc $(tail -5 "$T/out")"
# 兼容 update_skill 剥离点文件与裁剪 SKILL.md 首尾空白的情况
fresh; mkdir -p "$T/h/.gemini/skills"; cp -R "$RD/skills/hq" "$T/h/.gemini/skills/hq"; cp "$RD/CHANGELOG.md" "$T/h/.gemini/skills/hq/CHANGELOG.md"
python3 -c 'p="'"$T/h/.gemini/skills/hq/SKILL.md"'"; s=open(p,encoding="utf-8").read().strip(); open(p,"w",encoding="utf-8").write(s)'
inst --update --host antigravity; rc=$?
[ $rc = 3 ] && grep -q "首尾空白" "$T/out" && [ ! -f "$T/h/.gemini/skills/hq/.hq-install.json" ] \
  && ok "兼容 update_skill 仅裁剪 SKILL.md 首尾空白的无记录副本（提示空白差异、默认不改）" || bad "agy update_skill ws" "rc=$rc $(tail -5 "$T/out")"
inst --update --host antigravity --force; rc=$?
[ $rc = 0 ] && [ -f "$T/h/.gemini/skills/hq/.hq-install.json" ] && [ -f "$T/h/.gemini/skills/hq/.hq-install.sum" ] \
  && [ -n "$(find "$T/h/.hq-orchestrator/backup" -path '*/.gemini/skills/hq/SKILL.md' 2>/dev/null)" ] \
  && ok "update_skill 同步的副本经 --force 备份接管并补全安装记录" || bad "agy update_skill force" "rc=$rc $(tail -4 "$T/out")"

# Antigravity 多目录并存 dup_notes 告警（云端形态 A ~/.gemini/skills 与项目 .claude/skills、~/.agents/skills；本机形态 B ~/.gemini/config/skills 与 ~/.agents/skills/项目 .agents/skills；不误报 ~/.agents/skills 与项目 .claude/skills）
fresh; inst --host claude --scope project --project-dir "$T/p"
mkdir -p "$T/h/.gemini/skills"; cp -R "$RD/skills/hq" "$T/h/.gemini/skills/hq"
inst --list --scope project --project-dir "$T/p"; rc=$?
[ $rc = 0 ] && grep -q "Antigravity 多目录并存" "$T/out" && grep -q '\.gemini/skills/hq' "$T/out" && grep -q '\.claude/skills/hq' "$T/out" \
  && ok "dup_notes 告警形态 A ~/.gemini/skills 与项目 .claude/skills 并存及优先级" || bad "dup agy proj-claude" "$(grep -A3 'Antigravity' "$T/out")"
fresh; inst --host claude --scope project --project-dir "$T/p"
HOME="$T/h" HQ_NO_CMD_DETECT=1 bash "$INST" --host antigravity >"$T/out" 2>&1
inst --list --scope project --project-dir "$T/p"; rc=$?
[ $rc = 0 ] && ! grep -q "Antigravity 多目录并存" "$T/out" \
  && ok "dup_notes 本机形态 B 不误报 ~/.agents/skills 与项目 .claude/skills 并存" || bad "dup agy no false positive" "$(grep -A3 'Antigravity' "$T/out")"
fresh; mkdir -p "$T/h/.gemini/skills"; inst --host antigravity; inst --host codex
inst --list; rc=$?
[ $rc = 0 ] && grep -q "Antigravity 多目录并存" "$T/out" && grep -q '\.gemini/skills/hq' "$T/out" && grep -q '\.agents/skills/hq' "$T/out" \
  && ok "dup_notes 告警 ~/.gemini/skills 与 ~/.agents/skills 并存" || bad "dup agy user-agents" "$(grep -A3 'Antigravity' "$T/out")"
fresh; mkdir -p "$T/h/.gemini/config/skills"; cp -R "$RD/skills/hq" "$T/h/.gemini/config/skills/hq"
inst --host antigravity --scope project --project-dir "$T/p"
inst --list --scope project --project-dir "$T/p"; rc=$?
[ $rc = 0 ] && grep -q "Antigravity 多目录并存" "$T/out" && grep -q '\.gemini/config/skills/hq' "$T/out" && grep -q '\.agents/skills/hq' "$T/out" \
  && ok "dup_notes 告警本机形态 B ~/.gemini/config/skills 与项目 .agents/skills 并存" || bad "dup agy config-proj" "$(grep -A3 'Antigravity' "$T/out")"

# F7-5 (C-21) 本地改过 calibration.md：--update 列出差异、不改（退出码 3）；--force 覆盖但另存；会降级时拒绝；同版本同内容不重写
fresh; inst --host claude; C="$T/h/.claude/skills/hq/calibration.md"; echo "| Claude Code | 我的自定义映射 |" >>"$C"
mksrc 9.0.0; inst3 --update; rc=$?
[ $rc = 3 ] && grep -q "我的自定义映射" "$C" && grep -q "+| Claude Code | 我的自定义映射 |" "$T/out" && grep -q "本地改过 calibration.md" "$T/out" \
  && ok "本地改过 calibration.md => 列出差异、不覆盖（退出码 3）" || bad "C-21 local change" "rc=$rc $(tail -3 "$T/out")"
inst3 --update --force; rc=$?
[ $rc = 0 ] && ! grep -q "我的自定义映射" "$C" && [ "$(ver_of "$T/h/.claude/skills/hq")" = 9.0.0 ] \
  && grep -rq "我的自定义映射" "$T/h/.hq-orchestrator/backup" && ok "--force 覆盖本地改动，改过的旧副本另存" || bad "C-21 force" "rc=$rc $(tail -3 "$T/out")"
fresh; inst --host claude
for f in "$T"/h/.claude/skills/*/.hq-install.json; do sed -i.bak 's/"version":"[^"]*"/"version":"99.0.0"/' "$f"; rm -f "$f.bak"; done
inst --update; rc=$?
[ $rc = 3 ] && grep -q "不降级" "$T/out" && [ "$(ver_of "$T/h/.claude/skills/hq")" = 99.0.0 ] && ok "会降级 => 拒绝（退出码 3），副本不动" || bad "C-21 downgrade" "rc=$rc $(tail -2 "$T/out")"
fresh; inst --host claude; cp "$T/h/.claude/skills/hq/.hq-install.json" "$T/m0"; inst --update; rc=$?
[ $rc = 0 ] && cmp -s "$T/m0" "$T/h/.claude/skills/hq/.hq-install.json" && grep -q "已是最新" "$T/out" && ok "同版本同内容 --update 不重写" || bad "C-21 same version" "rc=$rc"
# 没有文件清单的旧副本（v0.24.6 及以前装的）：有同版本原件时据此判断；没有原件时更新并另存旧副本、给出提示
fresh; inst --host claude; rm -f "$T"/h/.claude/skills/*/.hq-install.sum; echo "| 自定义 |" >>"$T/h/.claude/skills/hq/calibration.md"
mkdir -p "$T/h/.hq-orchestrator/v$(sed -n 's/^HQ_VERSION=//p' "$INST")"; cp -R "$RD/skills" "$T/h/.hq-orchestrator/v$(sed -n 's/^HQ_VERSION=//p' "$INST")/"
mksrc 9.0.0; inst3 --update; rc=$?
[ $rc = 3 ] && grep -q "本地改过 calibration.md" "$T/out" && ok "没有文件清单时按下载缓存里的同版本原件判断本地改动" || bad "C-21 pristine" "rc=$rc $(tail -3 "$T/out")"
rm -rf "$T/h/.hq-orchestrator"; inst3 --update; rc=$?
[ $rc = 0 ] && grep -q "没有文件清单" "$T/out" && grep -rq "| 自定义 |" "$T/h/.hq-orchestrator/backup" && ok "没有清单也没有原件：更新并另存旧副本" || bad "C-21 nobase" "rc=$rc $(tail -3 "$T/out")"

# F7-6 (AG-07) CHANGELOG.md 随 hq 安装，并记进文件清单
fresh; inst --host claude
cmp -s "$RD/CHANGELOG.md" "$T/h/.claude/skills/hq/CHANGELOG.md" && grep -q ' ./CHANGELOG.md$' "$T/h/.claude/skills/hq/.hq-install.sum" && [ ! -e "$T/h/.claude/skills/hq-retro/CHANGELOG.md" ] \
  && ok "CHANGELOG.md 装进 hq 技能目录" || bad "AG-07 changelog" "-"

# F7-7 (AG-D04) 已装的子代理模板、Codex 放行规则与新版本不同：--update 提示差异和刷新命令；--with-agents / --with-codex-rules 刷新，保留模型
fresh; inst --host codex --with-agents --with-codex-rules --model-map 'T0=m-one#high,T3=m-three'
sed -i.bak '/^BLOCKERS:/d' "$T/ag/hq-t0.toml" "$T/ag/hq-t3.toml"; rm -f "$T/ag"/*.bak
echo '# 旧版本的规则' >>"$T/h/.codex/rules/hq.rules"
inst --update; rc=$?
[ $rc = 0 ] && grep -q "子代理模板与 v.* 不同（hq-t0.toml hq-t3.toml）" "$T/out" && grep -q "install.sh --update --with-agents" "$T/out" && ! grep -q '^BLOCKERS' "$T/ag/hq-t0.toml" \
  && grep -q "放行规则 .*不同" "$T/out" && ok "--update 提示模板和规则过期，不擅自改" || bad "D-04 notice" "rc=$rc $(tail -5 "$T/out")"
inst --update --with-agents --with-codex-rules; rc=$?
[ $rc = 0 ] && grep -q '^BLOCKERS' "$T/ag/hq-t0.toml" && grep -qx 'model = "m-one"' "$T/ag/hq-t0.toml" && grep -qx 'model_reasoning_effort = "high"' "$T/ag/hq-t0.toml" \
  && grep -qx 'model = "m-three"' "$T/ag/hq-t3.toml" && grep -q '^model = "<' "$T/ag/hq-t1.toml" && ! grep -q '旧版本的规则' "$T/h/.codex/rules/hq.rules" \
  && grep -qF "$T/h/.agents/skills/hq/scripts/cli-worker.sh" "$T/h/.codex/rules/hq.rules" && [ -n "$(find "$T/h/.hq-orchestrator/backup" -name hq-t0.toml)" ] \
  && ok "--update --with-agents 刷新模板（保留模型和思考深度）、--with-codex-rules 刷新规则，旧文件另存" || bad "D-04 refresh" "rc=$rc $(tail -5 "$T/out")"
inst --update --model-map 'T0=x'; rc=$?
[ $rc = 2 ] && ok "--update 不接受 --model-map" || bad "update model-map" "rc=$rc"

# ===== F11 子代理模板的交付块直接喂给 scale.py 的交付解析；F8 模型只支持的思考深度随模型一起渲染 =====
SCALE="$RD/skills/hq/scripts/scale.py"
fill() {  # 把模板里的交付块填成一份真实的交付
  sed -E -e 's/^STATUS: .*/STATUS: DONE/' -e 's/^VERIFY: .*/VERIFY: bash tests\/test_x.sh -> 3 passed, 0 failed/' \
      -e 's/^(BRANCH|CHANGES|CHECKPOINTS|DERIVED|RISKS|QUESTIONS|BLOCKERS): .*/\1: none/' "$1"
}
for f in "$RD"/adapters/codex/agents/hq-t*.toml "$RD"/adapters/opencode/agents/hq-t*.md; do
  b=$(basename "$f")
  grep -qx '## 交付' "$f" && grep -q '^BLOCKERS: ' "$f" || { bad "F11 template $b" "缺 ## 交付 或 BLOCKERS"; continue; }
  r1=$(fill "$f" | python3 -I "$SCALE" delivered); rc1=$?
  r0=$(python3 -I "$SCALE" delivered <"$f"); rc0=$?
  [ $rc1 = 0 ] && [ $rc0 = 1 ] && printf '%s' "$r0" | grep -q '"reason": *"section_' && ok "F11 ${b}：填好的交付块通过 scale.py delivered，没填的不算交付" \
    || bad "F11 delivery $b" "filled rc=$rc1 $r1 / raw rc=$rc0 $r0"
done
grep -q 'workdir' "$RD/adapters/codex/agents/hq-t2.toml" && grep -q 'git -C' "$RD/adapters/codex/agents/hq-t2.toml" && ok "codex 模板写明提交用 workdir 参数" || bad "F11 workdir" "-"
R="$RD/adapters/render.sh"
rm -rf "$T/r3"; bash "$R" --format codex --out "$T/r3" --model-map 'T3=gpt-big#xhigh,T0=gpt-small' >/dev/null 2>&1
grep -qx 'model = "gpt-big"' "$T/r3/hq-t3.toml" && grep -qx 'model_reasoning_effort = "xhigh"' "$T/r3/hq-t3.toml" && grep -qx 'model_reasoning_effort = "medium"' "$T/r3/hq-t0.toml" \
  && ok "codex --model-map 模型#深度 写进 model_reasoning_effort" || bad "F8 codex effort" "$(grep -E '^model' "$T/r3/hq-t3.toml" | tr '\n' ' ')"
bash "$R" --format codex --out "$T/r4" --model-map 'T0=m#bogus' >/dev/null 2>&1; rc=$?
[ $rc = 2 ] && ok "codex --model-map 不认识的深度 => 2" || bad "F8 bad effort" "rc=$rc"
mkdir -p "$T/fc2"; HO="$RD/tests/fixtures/codex-models/high-only.json"
printf '#!/bin/sh\n[ "$1 $2" = "debug models" ] && cat "%s" && exit 0\nexit 1\n' "$HO" >"$T/fc2/codex"; chmod +x "$T/fc2/codex"
fresh; PATH="$T/fc2:$PATH" HOME="$T/h" CODEX_HOME="$T/h/.codex" bash "$INST" --host codex --with-agents --model-map auto >"$T/out" 2>&1; rc=$?
[ $rc = 0 ] && grep -qx 'model = "high-only"' "$T/h/.codex/agents/hq-t0.toml" && grep -qx 'model_reasoning_effort = "high"' "$T/h/.codex/agents/hq-t0.toml" \
  && grep -qx 'model_reasoning_effort = "high"' "$T/h/.codex/agents/hq-t2.toml" && ok "只支持 high 的模型：--model-map auto 渲染成 high（以前是 low）" \
  || bad "F8 high-only render" "rc=$rc $(grep -h effort "$T/h/.codex/agents/hq-t0.toml" 2>/dev/null) $(tail -2 "$T/out")"

echo "----"
echo "SUMMARY: $pass passed, $fail failed"
[ $fail -eq 0 ]
