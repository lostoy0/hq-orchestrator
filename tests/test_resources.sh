#!/usr/bin/env bash
# resources.sh 自测：用 HQ_FAKE_* 注入读数覆盖各分级分支。
SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/skills/hq/scripts/resources.sh"
pass=0; fail=0

ok()  { echo "PASS: $1"; pass=$((pass+1)); }
bad() { echo "FAIL: $1 ($2)"; fail=$((fail+1)); }

jget() { python3 -c 'import json,sys; print(json.loads(sys.argv[1])[sys.argv[2]])' "$1" "$2"; }

# run_case 名称 期望level 期望slots 参数... -- 环境变量(K=V)...
run_case() {
  local name=$1 want_level=$2 want_slots=$3; shift 3
  local args=() envs=()
  while [ $# -gt 0 ] && [ "$1" != "--" ]; do args+=("$1"); shift; done
  shift
  envs=("$@")
  local out lv sl
  out=$(env "${envs[@]}" bash "$SCRIPT" "${args[@]}" 2>&1)
  lv=$(jget "$out" level 2>/dev/null); sl=$(jget "$out" new_local_slots 2>/dev/null)
  if [ "$lv" = "$want_level" ] && [ "$sl" = "$want_slots" ]; then ok "$name"
  else bad "$name" "want $want_level/$want_slots got $lv/$sl: $out"; fi
}

# 基线 GREEN 读数: 8核 load1=1 总16000 可用12000 无swap 磁盘50000 内存压力正常(仅 macOS 分支读取)
G=(HQ_FAKE_CORES=8 HQ_FAKE_LOAD1=1 HQ_FAKE_MEM_TOTAL_MB=16000 HQ_FAKE_MEM_AVAIL_MB=12000
   HQ_FAKE_SWAP_TOTAL_MB=0 HQ_FAKE_SWAP_USED_MB=0 HQ_FAKE_DISK_FREE_MB=50000 HQ_FAKE_MEM_PRESSURE=1)
# over 数组名 KEY=VAL...: 基线并覆盖，结果写入数组（不用 local -n，兼容 macOS 自带的 bash 3.2）
over() {
  local _name=$1; shift
  local -a _r=("${G[@]}")
  local kv k i found
  for kv in "$@"; do k=${kv%%=*}; found=0
    for i in "${!_r[@]}"; do [ "${_r[$i]%%=*}" = "$k" ] && { _r[$i]=$kv; found=1; }; done
    [ $found = 1 ] || _r+=("$kv")
  done
  eval "$_name=(\"\${_r[@]}\")"
}

# 1. 真实运行输出合法 JSON 且字段齐全
out=$(env -u HQ_FAKE_OS -u HQ_FAKE_CORES -u HQ_FAKE_LOAD1 -u HQ_FAKE_MEM_TOTAL_MB -u HQ_FAKE_MEM_AVAIL_MB \
  -u HQ_FAKE_SWAP_TOTAL_MB -u HQ_FAKE_SWAP_USED_MB -u HQ_FAKE_DISK_FREE_MB -u HQ_FAKE_MEM_PRESSURE -u HQ_FAKE_UNREADABLE bash "$SCRIPT" 2>&1)
if python3 -c '
import json,sys
d=json.loads(sys.argv[1])
need="os cores load1 mem_total_mb mem_avail_mb mem_avail_pct swap_used_pct swap_used_mb mem_pressure_level disk_free_mb level new_local_slots reason unreadable limits limited_by".split()
miss=[k for k in need if k not in d]
assert not miss, miss
assert d["level"] in ("GREEN","YELLOW","RED","UNKNOWN")
assert isinstance(d["unreadable"], list)
assert isinstance(d["limits"], list) and d["limits"], d
assert min(x["slots"] for x in d["limits"]) == d["new_local_slots"], d
if d["os"] == "Darwin":   # macOS：压力级别要么读到（1/2/4），要么列进 unreadable
    assert d["mem_pressure_level"] in (1, 2, 4) or "mem_pressure" in d["unreadable"], d
else:
    assert d["mem_pressure_level"] is None and "mem_pressure" not in d["unreadable"], d
' "$out" 2>/dev/null; then ok "real run: valid JSON with all fields"
else bad "real run: valid JSON with all fields" "$out"; fi

# 2. GREEN: reserve=max(1024,2400)=2400; mem=int(9600/1500)=6; cpu=int((6.4-1)/1)=5 -> 5
run_case "GREEN slots=5 (cpu-bound)" GREEN 5 1500 1 6 -- "${G[@]}"
# 3. 硬上限
run_case "hard cap=2 applies" GREEN 2 1500 1 2 -- "${G[@]}"
over e HQ_FAKE_MEM_AVAIL_MB=6000   # mem=int(3600/1500)=2, 37.5% 仍 GREEN
run_case "GREEN memory-bound slots=2" GREEN 2 1500 1 6 -- "${e[@]}"

# 4. YELLOW 时 slots<=1
# 内存触发: 可用 3900(24.4%<25%, >10%); 轻任务 400/0.25: mem=int(1500/400)=3, cpu=int(5.4/.25)=21 -> 3 -> 限制为 1
over e HQ_FAKE_MEM_AVAIL_MB=3900
run_case "YELLOW by memory, slots capped to 1" YELLOW 1 400 0.25 6 -- "${e[@]}"
# CPU 触发: 16核 load1=14.5 (>14.4, <24); 可用内存充足; cpu_free=12.8-14.5<0 -> 0
over e HQ_FAKE_CORES=16 HQ_FAKE_LOAD1=14.5
run_case "YELLOW by cpu load, slots<=1" YELLOW 0 1500 1 6 -- "${e[@]}"
# 磁盘触发(其余充足, 未截断前为5): 验证上限截断到 1
over e HQ_FAKE_DISK_FREE_MB=1500
run_case "YELLOW by disk, slots capped to 1" YELLOW 1 1500 1 6 -- "${e[@]}"

# 5. RED 四种触发
over e HQ_FAKE_MEM_AVAIL_MB=1200
run_case "RED by memory <10%" RED 0 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_LOAD1=13
run_case "RED by load1 > cores*1.5" RED 0 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_OS=Linux HQ_FAKE_SWAP_TOTAL_MB=4000 HQ_FAKE_SWAP_USED_MB=2500
run_case "RED by swap >50% (linux)" RED 0 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_DISK_FREE_MB=300
run_case "RED by disk <512MB" RED 0 1500 1 6 -- "${e[@]}"

# 5b. 读不到读数（沙箱禁止 sysctl 等）：不当成 0，记 UNKNOWN，最多 1 个槽位；已读到的读数显示 RED 时仍为 RED
over e HQ_FAKE_UNREADABLE=cores,load1,mem_total
run_case "UNKNOWN when cpu/mem unreadable, slots capped to 1" UNKNOWN 1 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_UNREADABLE=disk_free
run_case "UNKNOWN when only disk unreadable" UNKNOWN 1 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_UNREADABLE=cores HQ_FAKE_CORES=8 HQ_FAKE_MEM_AVAIL_MB=6000
run_case "UNKNOWN caps memory-bound slots (2 -> 1)" UNKNOWN 1 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_UNREADABLE=cores,load1 HQ_FAKE_MEM_AVAIL_MB=1200
run_case "RED from readable mem wins over UNKNOWN" RED 0 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_UNREADABLE=mem_total,mem_avail HQ_FAKE_DISK_FREE_MB=300
run_case "RED from readable disk wins over UNKNOWN" RED 0 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_UNREADABLE=cores,mem_avail,swap
out=$(env "${e[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
python3 -c '
import json,sys
d=json.loads(sys.argv[1])
assert d["cores"] is None and d["mem_avail_mb"] is None and d["mem_avail_pct"] is None and d["swap_used_pct"] is None, d
assert d["load1"] is not None and d["mem_total_mb"] == 16000, d
assert d["unreadable"] == ["cores","mem_avail","swap"], d
assert "无法读取" in d["reason"], d
' "$out" 2>/dev/null && ok "unreadable fields are null and listed" || bad "unreadable fields null" "$out"
# 真实不可读：没有 sysctl/vm_stat/proc 的 PATH 下（只留 awk/df 等），macOS 也不能报出 0 当 RED
d=$(mktemp -d); for c in awk df uname tr cut cat; do p=$(command -v $c) && ln -s "$p" "$d/$c"; done
out=$(env -i PATH="$d" HOME="$HOME" /bin/bash "$SCRIPT" 1500 1 6 2>&1); rm -rf "$d"
lv=$(jget "$out" level 2>/dev/null)
if [ "$(uname -s)" = Darwin ]; then [ "$lv" = UNKNOWN ] && ok "darwin without sysctl/vm_stat -> UNKNOWN" || bad "darwin without sysctl" "$out"
else ok "darwin without sysctl/vm_stat (skipped: not Darwin)"; fi

# 6. 非法参数退出码 2
check_bad() {
  local name=$1; shift
  bash "$SCRIPT" "$@" >/dev/null 2>&1; local rc=$?
  if [ $rc -eq 2 ]; then ok "invalid args exit 2: $name"; else bad "invalid args exit 2: $name" "rc=$rc"; fi
}
check_bad "negative mem" -5 1 6
check_bad "non-numeric mem" abc 1 6
check_bad "non-numeric cpu" 1500 x 6
check_bad "negative cap" 1500 1 -1
check_bad "decimal cap" 1500 1 2.5
check_bad "too many args" 1 1 1 1
check_bad "zero mem" 0 1 6
if bash "$SCRIPT" 400 0.25 6 >/dev/null 2>&1; then ok "decimal cpu accepted"; else bad "decimal cpu accepted" "rejected"; fi

# 7. Linux 容器 cgroup v2 与 cgroup v1 限额探测（防止误读宿主机核数/内存）
T_CG=$(mktemp -d)
# 7a. cgroup v2: 2 vCPU (200000/100000), 7987 MiB total, 2500 MiB current - 500 MiB inactive = 2000 MiB used -> 5987 MiB avail
mkdir -p "$T_CG/v2"
echo "200000 100000" > "$T_CG/v2/cpu.max"
echo $((7987 * 1048576)) > "$T_CG/v2/memory.max"
echo $((2500 * 1048576)) > "$T_CG/v2/memory.current"
echo "inactive_file $((500 * 1048576))" > "$T_CG/v2/memory.stat"
out=$(HQ_FAKE_OS=Linux HQ_CGROUP_ROOT="$T_CG/v2" HQ_FAKE_CORES=64 HQ_FAKE_LOAD1=0.2 \
  HQ_FAKE_MEM_TOTAL_MB=128000 HQ_FAKE_MEM_AVAIL_MB=96000 HQ_FAKE_SWAP_TOTAL_MB=0 HQ_FAKE_SWAP_USED_MB=0 HQ_FAKE_DISK_FREE_MB=50000 \
  bash "$SCRIPT" 1500 1 6 2>&1)
python3 -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["cores"] == 2 and d["mem_total_mb"] == 7987 and d["mem_avail_mb"] == 5987 and d["level"] == "GREEN", d
' "$out" 2>/dev/null && ok "linux cgroup v2 clamps host 64c/128G to 2c/7987M" || bad "linux cgroup v2" "$out"

# 7b. cgroup v1: 2 vCPU (200000/100000), 8000 MiB limit, 2000 MiB usage - 500 MiB total_inactive_file = 1500 MiB used -> 6500 MiB avail
mkdir -p "$T_CG/v1/cpu" "$T_CG/v1/memory"
echo "200000" > "$T_CG/v1/cpu/cpu.cfs_quota_us"
echo "100000" > "$T_CG/v1/cpu/cpu.cfs_period_us"
echo $((8000 * 1048576)) > "$T_CG/v1/memory/memory.limit_in_bytes"
echo $((2000 * 1048576)) > "$T_CG/v1/memory/memory.usage_in_bytes"
echo "total_inactive_file $((500 * 1048576))" > "$T_CG/v1/memory/memory.stat"
out=$(HQ_FAKE_OS=Linux HQ_CGROUP_ROOT="$T_CG/v1" HQ_FAKE_CORES=32 HQ_FAKE_LOAD1=0.2 \
  HQ_FAKE_MEM_TOTAL_MB=64000 HQ_FAKE_MEM_AVAIL_MB=48000 HQ_FAKE_SWAP_TOTAL_MB=0 HQ_FAKE_SWAP_USED_MB=0 HQ_FAKE_DISK_FREE_MB=50000 \
  bash "$SCRIPT" 1500 1 6 2>&1)
python3 -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["cores"] == 2 and d["mem_total_mb"] == 8000 and d["mem_avail_mb"] == 6500 and d["level"] == "GREEN", d
' "$out" 2>/dev/null && ok "linux cgroup v1 clamps host 32c/64G to 2c/8000M" || bad "linux cgroup v1" "$out"

# 7c. cgroup v1 unlimited sentinel (9223372036854771712) does not override host mem_total
echo "9223372036854771712" > "$T_CG/v1/memory/memory.limit_in_bytes"
echo "-1" > "$T_CG/v1/cpu/cpu.cfs_quota_us"
out=$(HQ_FAKE_OS=Linux HQ_CGROUP_ROOT="$T_CG/v1" HQ_FAKE_CORES=8 HQ_FAKE_LOAD1=0.5 \
  HQ_FAKE_MEM_TOTAL_MB=16000 HQ_FAKE_MEM_AVAIL_MB=12000 HQ_FAKE_SWAP_TOTAL_MB=0 HQ_FAKE_SWAP_USED_MB=0 HQ_FAKE_DISK_FREE_MB=50000 \
  bash "$SCRIPT" 1500 1 6 2>&1)
python3 -c '
import json, sys
d = json.loads(sys.argv[1])
assert d["cores"] == 8 and d["mem_total_mb"] == 16000 and d["mem_avail_mb"] == 12000, d
' "$out" 2>/dev/null && ok "linux cgroup v1 unlimited sentinel keeps host values" || bad "linux cgroup v1 sentinel" "$out"
rm -rf "$T_CG"

# 8. D1：macOS 用内核内存压力级别（kern.memorystatus_vm_pressure_level：1 正常、2 警告、4 严重）作主判据，
#    不再用“交换区已用 ÷ 总量 > 50%”判 RED（交换文件按需创建，用过 1GB 以上占比必然过半）；
#    内存底线（预留 15%/1024MB、25%/10% 两档）不放宽；逐项输出限制项（limits / limited_by）。
# jcheck 名称 输出 断言(python 表达式，d 为解析后的输出)
jcheck() {
  if python3 -c '
import json,sys
d=json.loads(sys.argv[1])
L={x["item"]: x for x in d.get("limits", [])}
assert eval(sys.argv[2]), d
' "$2" "$3" 2>/dev/null; then ok "$1"; else bad "$1" "$2"; fi
}

# 8a. C-08 的模拟机器：16G、75% 可用、只换出过 600MB（此时系统只建了 1 个 1GiB 交换文件，占比 59%），压力正常
over e HQ_FAKE_OS=Darwin HQ_FAKE_SWAP_TOTAL_MB=1024 HQ_FAKE_SWAP_USED_MB=600
run_case "darwin: swap 59% with normal pressure is not RED" GREEN 5 1500 1 6 -- "${e[@]}"

# 8b. AG-03 评审机回放：14 核 load1=2.08、总 24576 可用 4906(20%)、swap 10192/11264(90%)、压力级别 2
#     只换判据不放宽内存底线：预留 15%=3686 后剩 1220MB，重任务(1500)装不下仍是 0 槽，轻任务(400)从 0 变 1
M=(HQ_FAKE_OS=Darwin HQ_FAKE_CORES=14 HQ_FAKE_LOAD1=2.08 HQ_FAKE_MEM_TOTAL_MB=24576 HQ_FAKE_MEM_AVAIL_MB=4906
   HQ_FAKE_SWAP_TOTAL_MB=11264 HQ_FAKE_SWAP_USED_MB=10192 HQ_FAKE_DISK_FREE_MB=101425 HQ_FAKE_MEM_PRESSURE=2)
run_case "darwin replay: heavy task stays at 0 slots (memory floor kept)" YELLOW 0 1500 1 6 -- "${M[@]}"
run_case "darwin replay: light task 0 -> 1 slot" YELLOW 1 400 0.25 6 -- "${M[@]}"
out=$(env "${M[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "darwin replay heavy: limited by memory only" "$out" \
  'd["limited_by"] == ["memory"] and L["memory"]["slots"] == 0 and L["mem_pressure"]["slots"] == 1 and "交换区" not in d["reason"]'
jcheck "darwin replay: readings reported (pressure level, swap MB)" "$out" \
  'd["mem_pressure_level"] == 2 and d["swap_used_mb"] == 10192 and d["swap_used_pct"] == 90 and "内存压力" in d["reason"]'
jcheck "darwin replay: every limit item listed with level/slots/trust" "$out" \
  '[x["item"] for x in d["limits"]] == ["memory","mem_pressure","swap","cpu","disk","cap"] and all(set(x) == {"item","level","slots","trust"} for x in d["limits"]) and min(x["slots"] for x in d["limits"]) == d["new_local_slots"]'
jcheck "darwin: swap ratio is low-trust and never limits; memory is an estimate" "$out" \
  'L["swap"]["trust"] == "low" and L["swap"]["level"] == "GREEN" and L["swap"]["slots"] == 6 and L["memory"]["trust"] == "estimated" and L["mem_pressure"]["trust"] == "measured"'
out=$(env "${M[@]}" bash "$SCRIPT" 400 0.25 6 2>&1)
jcheck "darwin replay light: limited by memory and pressure" "$out" 'd["limited_by"] == ["memory","mem_pressure"]'

# 8c. 压力级别各档
over e HQ_FAKE_OS=Darwin HQ_FAKE_MEM_PRESSURE=2
run_case "darwin: pressure warn(2) -> YELLOW, slots capped to 1" YELLOW 1 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_OS=Darwin HQ_FAKE_MEM_PRESSURE=4
run_case "darwin: pressure critical(4) -> RED" RED 0 1500 1 6 -- "${e[@]}"
out=$(env "${e[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "darwin: pressure critical names the limiting item" "$out" 'd["limited_by"] == ["mem_pressure"] and "内存压力" in d["reason"]'
over e HQ_FAKE_OS=Darwin HQ_FAKE_UNREADABLE=mem_pressure
run_case "darwin: pressure unreadable -> UNKNOWN, slots capped to 1" UNKNOWN 1 1500 1 6 -- "${e[@]}"
out=$(env "${e[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "darwin: unreadable pressure is null, listed, and marked" "$out" \
  'd["mem_pressure_level"] is None and d["unreadable"] == ["mem_pressure"] and L["mem_pressure"]["level"] == "UNKNOWN" and L["mem_pressure"]["trust"] == "unreadable"'
over e HQ_FAKE_OS=Darwin HQ_FAKE_MEM_PRESSURE=3   # 不认识的取值不当成正常
run_case "darwin: unrecognized pressure value -> UNKNOWN" UNKNOWN 1 1500 1 6 -- "${e[@]}"
# 压力严重时，交换区占比再低也是 RED；压力正常时，内存底线照旧生效
over e HQ_FAKE_OS=Darwin HQ_FAKE_MEM_PRESSURE=4 HQ_FAKE_SWAP_TOTAL_MB=4096 HQ_FAKE_SWAP_USED_MB=100
run_case "darwin: critical pressure is RED even with little swap" RED 0 400 0.25 6 -- "${e[@]}"
over e HQ_FAKE_OS=Darwin HQ_FAKE_MEM_AVAIL_MB=1200
run_case "darwin: memory <10% still RED with normal pressure" RED 0 1500 1 6 -- "${e[@]}"
over e HQ_FAKE_OS=Darwin HQ_FAKE_MEM_AVAIL_MB=3900
run_case "darwin: memory <25% still YELLOW with normal pressure" YELLOW 1 400 0.25 6 -- "${e[@]}"

# 8d. Linux 不变：固定交换分区占用过半仍是 RED；Linux 不读压力级别（不出现在 limits / unreadable 里）
over e HQ_FAKE_OS=Linux HQ_FAKE_MEM_PRESSURE=4 HQ_FAKE_UNREADABLE=mem_pressure
run_case "linux: memory pressure level is not consulted" GREEN 5 1500 1 6 -- "${e[@]}"
out=$(env "${e[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "linux: no pressure item, swap is a measured limit" "$out" \
  'd["mem_pressure_level"] is None and d["unreadable"] == [] and [x["item"] for x in d["limits"]] == ["memory","swap","cpu","disk","cap"] and L["swap"]["trust"] == "measured" and L["memory"]["trust"] == "measured"'
over e HQ_FAKE_OS=Linux HQ_FAKE_SWAP_TOTAL_MB=4000 HQ_FAKE_SWAP_USED_MB=2500
out=$(env "${e[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "linux: swap >50% is the limiting item" "$out" 'd["level"] == "RED" and d["limited_by"] == ["swap"] and L["swap"]["slots"] == 0'

# 8e. 限制项：谁把槽位压到当前值
out=$(env "${G[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "limits: cpu-bound GREEN names cpu" "$out" 'd["new_local_slots"] == 5 and d["limited_by"] == ["cpu"] and L["cpu"]["slots"] == 5 and L["cap"]["slots"] == 6'
out=$(env "${G[@]}" bash "$SCRIPT" 1500 1 2 2>&1)
jcheck "limits: hard cap names cap" "$out" 'd["new_local_slots"] == 2 and d["limited_by"] == ["cap"]'
over e HQ_FAKE_MEM_AVAIL_MB=4200   # 26% 仍 GREEN，但预留 2400 后只剩 1800，装不下 2000MB 的任务
out=$(env "${e[@]}" bash "$SCRIPT" 2000 1 6 2>&1)
jcheck "limits: GREEN with 0 slots says memory is the limit" "$out" 'd["level"] == "GREEN" and d["new_local_slots"] == 0 and d["limited_by"] == ["memory"] and L["memory"]["level"] == "GREEN"'
over e HQ_FAKE_DISK_FREE_MB=300
out=$(env "${e[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "limits: disk RED names disk" "$out" 'd["limited_by"] == ["disk"] and L["disk"]["level"] == "RED" and L["disk"]["slots"] == 0'
over e HQ_FAKE_UNREADABLE=cores,load1
out=$(env "${e[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "limits: unreadable cpu is UNKNOWN and limits to 1" "$out" 'd["limited_by"] == ["cpu"] and L["cpu"]["level"] == "UNKNOWN" and L["cpu"]["trust"] == "unreadable" and L["cpu"]["slots"] == 1'

# 9. D2：Linux 有限额但读不到用量时不按“全部可用”算；没有 cgroup 命名空间时从自己的 cgroup 路径逐级取限额
T_CG=$(mktemp -d)
NOCG="$T_CG/no-such-self-cgroup"   # 读不到 /proc/self/cgroup 时按根路径处理（与改动前相同）
H=(HQ_FAKE_OS=Linux HQ_FAKE_LOAD1=0.2 HQ_FAKE_SWAP_TOTAL_MB=0 HQ_FAKE_SWAP_USED_MB=0 HQ_FAKE_DISK_FREE_MB=50000)
# 9a. CX-19：cgroup v2 限额 8192MiB、宿主可用 16384MiB，缺 memory.current：改前 mem_avail=8192 GREEN 4 槽
mkdir -p "$T_CG/a"; echo $((8192 * 1048576)) > "$T_CG/a/memory.max"
out=$(env "${H[@]}" HQ_CGROUP_ROOT="$T_CG/a" HQ_PROC_SELF_CGROUP="$NOCG" HQ_FAKE_CORES=8 HQ_FAKE_MEM_TOTAL_MB=32768 HQ_FAKE_MEM_AVAIL_MB=16384 bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "cgroup v2 limit without memory.current: mem_avail unreadable, UNKNOWN, <=1 slot" "$out" \
  'd["mem_total_mb"] == 8192 and d["mem_avail_mb"] is None and "mem_avail" in d["unreadable"] and d["level"] == "UNKNOWN" and d["new_local_slots"] == 1 and L["memory"]["trust"] == "unreadable"'
# 9b. memory.current 不是数字
echo "garbage" > "$T_CG/a/memory.current"
out=$(env "${H[@]}" HQ_CGROUP_ROOT="$T_CG/a" HQ_PROC_SELF_CGROUP="$NOCG" HQ_FAKE_CORES=8 HQ_FAKE_MEM_TOTAL_MB=32768 HQ_FAKE_MEM_AVAIL_MB=16384 bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "cgroup v2 non-numeric memory.current: mem_avail unreadable" "$out" \
  'd["mem_avail_mb"] is None and "mem_avail" in d["unreadable"] and d["level"] == "UNKNOWN" and d["new_local_slots"] == 1'
# 9c. 已知的 RED 仍是 RED（磁盘不足）
out=$(env "${H[@]}" HQ_CGROUP_ROOT="$T_CG/a" HQ_PROC_SELF_CGROUP="$NOCG" HQ_FAKE_CORES=8 HQ_FAKE_MEM_TOTAL_MB=32768 HQ_FAKE_MEM_AVAIL_MB=16384 HQ_FAKE_DISK_FREE_MB=300 bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "cgroup usage unreadable: known RED (disk) still wins" "$out" 'd["level"] == "RED" and d["new_local_slots"] == 0 and "mem_avail" in d["unreadable"]'
# 9d. cgroup v1 有效限额但缺 memory.usage_in_bytes
mkdir -p "$T_CG/b/memory"; echo $((8000 * 1048576)) > "$T_CG/b/memory/memory.limit_in_bytes"
out=$(env "${H[@]}" HQ_CGROUP_ROOT="$T_CG/b" HQ_PROC_SELF_CGROUP="$NOCG" HQ_FAKE_CORES=8 HQ_FAKE_MEM_TOTAL_MB=32768 HQ_FAKE_MEM_AVAIL_MB=16384 bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "cgroup v1 limit without usage_in_bytes: mem_avail unreadable" "$out" \
  'd["mem_total_mb"] == 8000 and d["mem_avail_mb"] is None and "mem_avail" in d["unreadable"] and d["level"] == "UNKNOWN" and d["new_local_slots"] == 1'
# 9e. C-15（docker --cgroupns host 实测形态）：根上没有 cpu.max/memory.max，限额在自己的路径 /docker/<id> 上
mkdir -p "$T_CG/c/docker/abc"; : > "$T_CG/c/cgroup.controllers"
echo "200000 100000" > "$T_CG/c/docker/abc/cpu.max"
echo $((4096 * 1048576)) > "$T_CG/c/docker/abc/memory.max"
echo $((600 * 1048576)) > "$T_CG/c/docker/abc/memory.current"
echo "inactive_file $((100 * 1048576))" > "$T_CG/c/docker/abc/memory.stat"
printf '0::/docker/abc\n' > "$T_CG/self-c"
out=$(env "${H[@]}" HQ_CGROUP_ROOT="$T_CG/c" HQ_PROC_SELF_CGROUP="$T_CG/self-c" HQ_FAKE_CORES=14 HQ_FAKE_MEM_TOTAL_MB=7933 HQ_FAKE_MEM_AVAIL_MB=7324 bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "no cgroup namespace (v2): limits read from own cgroup path" "$out" \
  'd["cores"] == 2 and d["mem_total_mb"] == 4096 and d["mem_avail_mb"] == 3596 and d["unreadable"] == []'
# 9f. 逐级取最紧的一级：父级 /kubepods 限 2048MiB、用 1500MiB，自己这一级不限
mkdir -p "$T_CG/d/kubepods/pod1"
echo "max" > "$T_CG/d/kubepods/pod1/memory.max"; echo "max 100000" > "$T_CG/d/kubepods/pod1/cpu.max"
echo $((100 * 1048576)) > "$T_CG/d/kubepods/pod1/memory.current"
echo $((2048 * 1048576)) > "$T_CG/d/kubepods/memory.max"; echo "300000 100000" > "$T_CG/d/kubepods/cpu.max"
echo $((1500 * 1048576)) > "$T_CG/d/kubepods/memory.current"
printf '0::/kubepods/pod1\n' > "$T_CG/self-d"
out=$(env "${H[@]}" HQ_CGROUP_ROOT="$T_CG/d" HQ_PROC_SELF_CGROUP="$T_CG/self-d" HQ_FAKE_CORES=16 HQ_FAKE_MEM_TOTAL_MB=64000 HQ_FAKE_MEM_AVAIL_MB=60000 bash "$SCRIPT" 400 0.25 6 2>&1)
jcheck "cgroup v2: tightest ancestor limit applies (parent 3 cpu / 2048MiB)" "$out" \
  'd["cores"] == 3 and d["mem_total_mb"] == 2048 and d["mem_avail_mb"] == 548 and d["new_local_slots"] == 0 and d["limited_by"] == ["memory"]'
# 9g. cgroup v1 没有命名空间：/proc/self/cgroup 给出各控制器自己的路径
mkdir -p "$T_CG/e/memory/docker/abc" "$T_CG/e/cpu,cpuacct/docker/abc"
echo "9223372036854771712" > "$T_CG/e/memory/memory.limit_in_bytes"
echo $((3000 * 1048576)) > "$T_CG/e/memory/docker/abc/memory.limit_in_bytes"
echo $((1000 * 1048576)) > "$T_CG/e/memory/docker/abc/memory.usage_in_bytes"
echo "total_inactive_file 0" > "$T_CG/e/memory/docker/abc/memory.stat"
echo "100000" > "$T_CG/e/cpu,cpuacct/docker/abc/cpu.cfs_quota_us"; echo "100000" > "$T_CG/e/cpu,cpuacct/docker/abc/cpu.cfs_period_us"
printf '12:memory:/docker/abc\n4:cpu,cpuacct:/docker/abc\n0::/\n' > "$T_CG/self-e"
out=$(env "${H[@]}" HQ_CGROUP_ROOT="$T_CG/e" HQ_PROC_SELF_CGROUP="$T_CG/self-e" HQ_FAKE_CORES=32 HQ_FAKE_MEM_TOTAL_MB=64000 HQ_FAKE_MEM_AVAIL_MB=48000 bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "no cgroup namespace (v1): per-controller paths from /proc/self/cgroup" "$out" \
  'd["cores"] == 1 and d["mem_total_mb"] == 3000 and d["mem_avail_mb"] == 2000'
# 9h. /proc/self/cgroup 里带 .. 的路径不跟着走出根目录
mkdir -p "$T_CG/f/inner" "$T_CG/outside"; echo $((1024 * 1048576)) > "$T_CG/outside/memory.max"; echo 0 > "$T_CG/outside/memory.current"
printf '0::/../outside\n' > "$T_CG/self-f"
out=$(env "${H[@]}" HQ_CGROUP_ROOT="$T_CG/f/inner" HQ_PROC_SELF_CGROUP="$T_CG/self-f" HQ_FAKE_CORES=8 HQ_FAKE_MEM_TOTAL_MB=16000 HQ_FAKE_MEM_AVAIL_MB=12000 bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "self cgroup path with .. is not followed outside the cgroup root" "$out" 'd["mem_total_mb"] == 16000 and d["mem_avail_mb"] == 12000'
rm -rf "$T_CG"

# 10. D3：小数点为逗号的区域设置下输出仍是合法 JSON、负载读得到；GREEN 但 0 槽位时写明受限的是哪一项
DE=""; for l in de_DE.UTF-8 de_DE.utf8 fr_FR.UTF-8 fr_FR.utf8 ru_RU.UTF-8; do
  [ "$(LC_ALL=$l awk 'BEGIN{printf "%.1f", 1.5}' 2>/dev/null)" = "1,5" ] && { DE=$l; break; }; done
if [ -n "$DE" ]; then
  out=$(env "${G[@]}" HQ_FAKE_LOAD1=2.9 LC_ALL="$DE" bash "$SCRIPT" 1500 1 6 2>&1)
  jcheck "comma-decimal locale ($DE): output is valid JSON with load1=2.9" "$out" 'd["load1"] == 2.9 and d["new_local_slots"] == 3'
  out=$(env "${G[@]}" HQ_FAKE_LOAD1=2.9 LANG="$DE" LC_ALL= LC_NUMERIC="$DE" bash "$SCRIPT" 1500 1 6 2>&1)
  jcheck "comma-decimal LC_NUMERIC only: output is valid JSON" "$out" 'd["load1"] == 2.9'
  if [ "$(uname -s)" = Darwin ] && sysctl -n vm.loadavg >/dev/null 2>&1; then
    out=$(env -u HQ_FAKE_LOAD1 -u HQ_FAKE_OS LANG="$DE" LC_ALL= bash "$SCRIPT" 1500 1 6 2>&1)
    jcheck "comma-decimal locale on macOS: real load1 is readable" "$out" '"load1" not in d["unreadable"] and d["load1"] is not None'
  else ok "comma-decimal locale real load1 (skipped: not Darwin)"; fi
else
  ok "comma-decimal locale (skipped: no comma-decimal locale installed)"
  ok "comma-decimal LC_NUMERIC (skipped)"; ok "comma-decimal real load1 (skipped)"
fi
# C-17：8 核 load1=6.5 内存充足 → cpu 是 GREEN 但余量不够一个任务；8G 机器可用 2400MB（30%）→ 预留后装不下
over e HQ_FAKE_LOAD1=6.5
out=$(env "${e[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "GREEN with 0 slots: reason names the limiting item (cpu)" "$out" \
  'd["level"] == "GREEN" and d["new_local_slots"] == 0 and d["limited_by"] == ["cpu"] and "受限于:cpu" in d["reason"]'
over e HQ_FAKE_MEM_TOTAL_MB=8000 HQ_FAKE_MEM_AVAIL_MB=2400
out=$(env "${e[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "GREEN with 0 slots: reason names the limiting item (memory)" "$out" \
  'd["level"] == "GREEN" and d["new_local_slots"] == 0 and "受限于:memory" in d["reason"]'
out=$(env "${G[@]}" bash "$SCRIPT" 1500 1 6 2>&1)
jcheck "GREEN with free slots keeps an empty reason" "$out" 'd["new_local_slots"] == 5 and d["reason"] == ""'

echo "----"
echo "SUMMARY: $pass passed, $fail failed"
[ $fail -eq 0 ]
