#!/usr/bin/env bash
# HQ 资源探测：输出一行 JSON，告诉总指挥"现在还能再开几个本地重任务"。
# 用法: resources.sh [每任务内存MB=1500] [每任务CPU核=1] [硬上限=6]
#   重任务(构建/测试/跑服务): 1500 1
#   轻任务(只读写代码、不跑重命令): 400 0.25
# 支持 Linux(含 cgroup v1/v2 容器限制) 与 macOS。只读，不改动系统。
# 参数必须是非负数(核数可为小数，每任务内存为正整数，硬上限为整数)，否则向 stderr 报用法并以退出码 2 退出。
# 判据（每项给出自己的等级和允许的槽位，总槽位取最小值；YELLOW/UNKNOWN 的项最多 1 个，RED 的项为 0）：
#   memory       可用内存：低于 25% 为 YELLOW，低于 10% 为 RED；先给系统和主会话预留 15%（至少 1024MB）再按每任务内存算槽位
#   mem_pressure 仅 macOS：内核内存压力级别 kern.memorystatus_vm_pressure_level，1 正常、2 警告(YELLOW)、4 严重(RED)，
#                其他取值或读不到记 UNKNOWN。macOS 的内存与交换压力以它为主判据
#   swap         Linux（固定交换分区）占用过半为 RED；macOS 按需创建交换文件，用过 1GB 以上占比就会过半，
#                占比只作参考（trust 为 low），不参与判定
#   cpu          1 分钟负载超过核数 0.9 倍为 YELLOW，超过 1.5 倍为 RED；按“核数×0.8 − 负载”算槽位
#   disk         当前目录所在磁盘余量低于 2048MB 为 YELLOW，低于 512MB 为 RED
#   cap          参数给的硬上限
# 输出 limits 列出上面每一项的 level、slots（只看这一项最多还能开几个，不超过硬上限）和 trust（读数可信度：
#   measured 直接读到的内核或 cgroup 读数、estimated 按页统计估算（macOS 的可用内存，偏保守）、low 只作参考、
#   unreadable 读不到、config 参数）；limited_by 是把槽位压到当前值的项（没有一项低于硬上限时为 cap）。
#   swap_used_mb 供主会话比较前后两次读数，判断交换区是否在持续上涨。
# 测试用模拟读数(设置后覆盖真实测量值，不设置则行为不变):
#   HQ_FAKE_OS HQ_CGROUP_ROOT HQ_FAKE_CORES HQ_FAKE_LOAD1 HQ_FAKE_MEM_TOTAL_MB HQ_FAKE_MEM_AVAIL_MB
#   HQ_FAKE_SWAP_TOTAL_MB HQ_FAKE_SWAP_USED_MB HQ_FAKE_DISK_FREE_MB HQ_FAKE_MEM_PRESSURE(仅 macOS 分支读取)
#   HQ_FAKE_UNREADABLE=cores,load1,mem_total,mem_avail,swap,disk_free,mem_pressure（逗号分隔，模拟这些读数读不到）
# 读不到的读数（沙箱禁止 sysctl、/proc 不可读等）不会当成 0：输出里记为 null、列进 unreadable，
# level 为 UNKNOWN，new_local_slots 最多 1（已读到的读数显示 RED 时仍为 RED）。
set -u
PER_MEM=${1:-1500}
PER_CPU=${2:-1}
CAP=${3:-6}

usage() {
  echo "用法: resources.sh [每任务内存MB(正整数)=1500] [每任务CPU核(非负数,可小数)=1] [硬上限(非负整数)=6]" >&2
  exit 2
}
[ $# -le 3 ] || usage
[[ $PER_MEM =~ ^[1-9][0-9]*$ ]] || usage
[[ $PER_CPU =~ ^[0-9]+(\.[0-9]+)?$ || $PER_CPU =~ ^\.[0-9]+$ ]] || usage
[[ $CAP =~ ^[0-9]+$ ]] || usage

os=${HQ_FAKE_OS:-$(uname -s)}
cores=""; load1=""; mem_total=""; mem_avail=""; swap_total=0; swap_used=0; mem_pressure=""

if [ "$os" = "Linux" ]; then
  cg=${HQ_CGROUP_ROOT:-/sys/fs/cgroup}
  cores=${HQ_FAKE_CORES:-$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 1)}
  # cgroup v2 / v1 CPU 配额（容器里优先于宿主机 nproc）
  if [ -r "$cg/cpu.max" ]; then
    read -r q p < "$cg/cpu.max"
    if [ "$q" != "max" ] && [[ ${q:-} =~ ^[0-9]+$ ]] && [[ ${p:-} =~ ^[0-9]+$ ]] && [ "$p" -gt 0 ]; then
      c=$(( (q + p - 1) / p )); [ "$c" -gt 0 ] && { ! [[ $cores =~ ^[0-9]+$ ]] || [ "$c" -lt "$cores" ]; } && cores=$c
    fi
  else
    for cdir in "$cg/cpu" "$cg/cpu,cpuacct"; do
      if [ -r "$cdir/cpu.cfs_quota_us" ] && [ -r "$cdir/cpu.cfs_period_us" ]; then
        q=$(cat "$cdir/cpu.cfs_quota_us" 2>/dev/null)
        p=$(cat "$cdir/cpu.cfs_period_us" 2>/dev/null)
        if [[ ${q:-} =~ ^[0-9]+$ ]] && [ "$q" -gt 0 ] && [[ ${p:-} =~ ^[0-9]+$ ]] && [ "$p" -gt 0 ]; then
          c=$(( (q + p - 1) / p )); [ "$c" -gt 0 ] && { ! [[ $cores =~ ^[0-9]+$ ]] || [ "$c" -lt "$cores" ]; } && cores=$c
        fi
        break
      fi
    done
  fi
  load1=$(cut -d' ' -f1 /proc/loadavg 2>/dev/null)
  mem_total=${HQ_FAKE_MEM_TOTAL_MB:-$(awk '/^MemTotal:/{print int($2/1024)}' /proc/meminfo 2>/dev/null)}
  mem_avail=${HQ_FAKE_MEM_AVAIL_MB:-$(awk '/^MemAvailable:/{print int($2/1024)}' /proc/meminfo 2>/dev/null)}
  swap_total=$(awk '/^SwapTotal:/{print int($2/1024)}' /proc/meminfo 2>/dev/null)
  swap_used=$(awk '/^SwapTotal:/{t=$2}/^SwapFree:/{f=$2}END{if(t!="")print int((t-f)/1024)}' /proc/meminfo 2>/dev/null)
  # cgroup v2 / v1 内存上限（容器/云端会话里比 /proc/meminfo 更真实）
  if [ -r "$cg/memory.max" ]; then
    lim=$(cat "$cg/memory.max" 2>/dev/null)
    if [ "$lim" != "max" ] && [[ ${lim:-} =~ ^[0-9]+$ ]]; then
      lim_mb=$(( lim / 1048576 ))
      cur=$(cat "$cg/memory.current" 2>/dev/null || echo 0); [[ $cur =~ ^[0-9]+$ ]] || cur=0
      inact=$(awk '/^inactive_file /{print $2}' "$cg/memory.stat" 2>/dev/null || echo 0); [[ $inact =~ ^[0-9]+$ ]] || inact=0
      used_mb=$(( (cur - inact) / 1048576 )); [ "$used_mb" -lt 0 ] && used_mb=0
      if [ "$lim_mb" -gt 0 ] && { ! [[ $mem_total =~ ^[0-9]+$ ]] || [ "$lim_mb" -lt "$mem_total" ]; }; then
        mem_total=$lim_mb
        a=$(( lim_mb - used_mb )); [ "$a" -lt 0 ] && a=0
        { ! [[ $mem_avail =~ ^[0-9]+$ ]] || [ "$a" -lt "$mem_avail" ]; } && mem_avail=$a
      fi
    fi
  elif [ -r "$cg/memory/memory.limit_in_bytes" ]; then
    lim=$(cat "$cg/memory/memory.limit_in_bytes" 2>/dev/null)
    if [[ ${lim:-} =~ ^[0-9]+$ ]]; then
      lim_mb=$(( lim / 1048576 ))
      cur=$(cat "$cg/memory/memory.usage_in_bytes" 2>/dev/null || echo 0); [[ $cur =~ ^[0-9]+$ ]] || cur=0
      inact=$(awk '/^total_inactive_file /{v=$2} /^inactive_file /{if(v=="")v=$2} END{print (v==""?0:v)}' "$cg/memory/memory.stat" 2>/dev/null || echo 0)
      [[ $inact =~ ^[0-9]+$ ]] || inact=0
      used_mb=$(( (cur - inact) / 1048576 )); [ "$used_mb" -lt 0 ] && used_mb=0
      if [ "$lim_mb" -gt 0 ] && { ! [[ $mem_total =~ ^[0-9]+$ ]] || [ "$lim_mb" -lt "$mem_total" ]; }; then
        mem_total=$lim_mb
        a=$(( lim_mb - used_mb )); [ "$a" -lt 0 ] && a=0
        { ! [[ $mem_avail =~ ^[0-9]+$ ]] || [ "$a" -lt "$mem_avail" ]; } && mem_avail=$a
      fi
    fi
  fi
elif [ "$os" = "Darwin" ]; then
  # 沙箱（如 Codex workspace-write）可能禁止 sysctl：读不到就留空，不当成 0
  cores=$(sysctl -n hw.ncpu 2>/dev/null)
  load1=$(sysctl -n vm.loadavg 2>/dev/null | awk '{print $2}')
  mb=$(sysctl -n hw.memsize 2>/dev/null); [[ $mb =~ ^[0-9]+$ ]] && mem_total=$(( mb / 1048576 ))
  mem_avail=$(vm_stat 2>/dev/null | awk '
    /page size of/ {ps=$8}
    /Pages free/ {f=$3} /Pages inactive/ {i=$3} /Pages speculative/ {s=$3} /Pages purgeable/ {p=$3}
    END {if (ps=="" || f=="") exit; gsub(/\./,"",f);gsub(/\./,"",i);gsub(/\./,"",s);gsub(/\./,"",p); print int((f+i+s+p)*ps/1048576)}')
  sw=$(sysctl -n vm.swapusage 2>/dev/null)
  swap_total=$(echo "$sw" | awk '{for(i=1;i<=NF;i++) if($i=="total"){v=$(i+2); sub(/M/,"",v); print int(v)}}')
  swap_used=$(echo "$sw" | awk '{for(i=1;i<=NF;i++) if($i=="used"){v=$(i+2); sub(/M/,"",v); print int(v)}}')
  # 内核内存压力级别（1 正常、2 警告、4 严重）：macOS 内存与交换压力的主判据
  mem_pressure=$(sysctl -n kern.memorystatus_vm_pressure_level 2>/dev/null)
  mem_pressure=${HQ_FAKE_MEM_PRESSURE:-$mem_pressure}
fi

disk_free=$(df -Pk . 2>/dev/null | awk 'NR==2{print int($4/1024)}')

# 模拟读数覆盖(仅测试用；设了 HQ_CGROUP_ROOT 时不覆盖 cgroup 限额算出的 cores/mem)
if [ -z "${HQ_CGROUP_ROOT:-}" ]; then
  cores=${HQ_FAKE_CORES:-$cores}
  mem_total=${HQ_FAKE_MEM_TOTAL_MB:-$mem_total}
  mem_avail=${HQ_FAKE_MEM_AVAIL_MB:-$mem_avail}
fi
load1=${HQ_FAKE_LOAD1:-$load1}
swap_total=${HQ_FAKE_SWAP_TOTAL_MB:-$swap_total}
swap_used=${HQ_FAKE_SWAP_USED_MB:-$swap_used}
disk_free=${HQ_FAKE_DISK_FREE_MB:-$disk_free}
for k in $(echo "${HQ_FAKE_UNREADABLE:-}" | tr ',' ' '); do
  case $k in cores|load1|mem_total|mem_avail|disk_free) eval "$k=''";; swap) swap_total="";; mem_pressure) mem_pressure="";; esac
done

# 读不到（空或非数字；核数、总内存为 0 也算）的读数列进 unreadable
isnum() { [[ $1 =~ ^[0-9]+(\.[0-9]+)?$ ]]; }
unreadable=""
isnum "$cores" && [ "${cores%%.*}" -gt 0 ] || { unreadable="${unreadable}cores,"; cores=0; }
isnum "$load1" || { unreadable="${unreadable}load1,"; load1=0; }
isnum "$mem_total" && [ "${mem_total%%.*}" -gt 0 ] || { unreadable="${unreadable}mem_total,"; mem_total=0; }
isnum "$mem_avail" || { unreadable="${unreadable}mem_avail,"; mem_avail=0; }
isnum "$disk_free" || { unreadable="${unreadable}disk_free,"; disk_free=0; }
isnum "${swap_total:-}" || { unreadable="${unreadable}swap,"; swap_total=0; }
isnum "${swap_used:-}" || swap_used=0
if [ "$os" = "Darwin" ]; then   # 只认 1/2/4，其他取值不当成“正常”
  case ${mem_pressure:-} in 1|2|4) ;; *) unreadable="${unreadable}mem_pressure,"; mem_pressure=0;; esac
else mem_pressure=0; fi
unreadable=${unreadable%,}

awk -v cores="$cores" -v load1="$load1" -v mt="$mem_total" -v ma="$mem_avail" \
    -v st="${swap_total:-0}" -v su="${swap_used:-0}" -v disk="${disk_free:-0}" -v mp="$mem_pressure" \
    -v pm="$PER_MEM" -v pc="$PER_CPU" -v cap="$CAP" -v os="$os" -v ur="$unreadable" '
# 记一项限制：这一项自身允许的槽位不超过硬上限；YELLOW、UNKNOWN 最多 1 个，RED 为 0
function add(item, lv, s, tr) {
  if (s > cap) s = cap
  if ((lv == "YELLOW" || lv == "UNKNOWN") && s > 1) s = 1
  if (lv == "RED") s = 0
  k++; IT[k] = item; LV[k] = lv; SL[k] = s; TR[k] = tr
}
BEGIN {
  n = split(ur, a, ","); for (i = 1; i <= n; i++) U[a[i]] = 1
  darwin = (os == "Darwin"); k = 0; why = ""
  cpu_ok = !(("cores" in U) || ("load1" in U)); mem_ok = !(("mem_total" in U) || ("mem_avail" in U)); disk_ok = !("disk_free" in U)
  swap_ok = !("swap" in U); mp_ok = !("mem_pressure" in U)

  # 内存底线：给系统和主会话预留 15%（至少 1024MB），可用低于 25% 为 YELLOW、低于 10% 为 RED
  reserve = mt * 0.15; if (reserve < 1024) reserve = 1024
  mem_pct = (mem_ok && mt > 0) ? ma * 100 / mt : 100
  if (mem_ok) { lv = (mem_pct < 10) ? "RED" : (mem_pct < 25) ? "YELLOW" : "GREEN"; s = int((ma - reserve) / pm); if (s < 0) s = 0 }
  else { lv = "UNKNOWN"; s = cap }
  add("memory", lv, s, !mem_ok ? "unreadable" : darwin ? "estimated" : "measured")
  if (mem_ok && mem_pct < 25) why = why "内存紧张;"

  # macOS：内核内存压力级别是内存与交换压力的主判据
  if (darwin) {
    lv = !mp_ok ? "UNKNOWN" : (mp == 4) ? "RED" : (mp == 2) ? "YELLOW" : "GREEN"
    add("mem_pressure", lv, cap, mp_ok ? "measured" : "unreadable")
    if (mp_ok && mp == 2) why = why "内存压力警告;"
    if (mp_ok && mp == 4) why = why "内存压力严重;"
  }

  # 交换区：Linux 固定分区占用过半为 RED；macOS 按需创建交换文件，占比只作参考
  swap_pct = (st > 0) ? su * 100 / st : 0
  lv = !swap_ok ? "UNKNOWN" : (!darwin && swap_pct > 50) ? "RED" : "GREEN"
  add("swap", lv, cap, !swap_ok ? "unreadable" : darwin ? "low" : "measured")
  if (swap_ok && !darwin && swap_pct > 50) why = why "大量使用交换区;"

  if (cpu_ok) { lv = (load1 > cores * 1.5) ? "RED" : (load1 > cores * 0.9) ? "YELLOW" : "GREEN"
    cpu_free = cores * 0.8 - load1; s = (pc > 0) ? int(cpu_free / pc) : cap; if (s < 0) s = 0 }
  else { lv = "UNKNOWN"; s = cap }
  add("cpu", lv, s, cpu_ok ? "measured" : "unreadable")
  if (cpu_ok && load1 > cores * 0.9) why = why "CPU负载高;"

  lv = !disk_ok ? "UNKNOWN" : (disk < 512) ? "RED" : (disk < 2048) ? "YELLOW" : "GREEN"
  add("disk", lv, cap, disk_ok ? "measured" : "unreadable")
  if (disk_ok && disk < 2048) why = why "磁盘余量低;"

  add("cap", "GREEN", cap, "config")

  # 总体：RED > UNKNOWN（有读数读不到）> YELLOW > GREEN；槽位取各项最小值
  level = "GREEN"; slots = cap
  for (i = 1; i <= k; i++) {
    if (LV[i] == "RED") level = "RED"
    else if (LV[i] == "UNKNOWN" && level != "RED") level = "UNKNOWN"
    else if (LV[i] == "YELLOW" && level == "GREEN") level = "YELLOW"
    if (SL[i] < slots) slots = SL[i]
  }
  if (n > 0) why = why "无法读取:" ur ";"
  lim = ""; by = ""
  for (i = 1; i <= k; i++) {
    lim = lim (i > 1 ? "," : "") sprintf("{\"item\":\"%s\",\"level\":\"%s\",\"slots\":%d,\"trust\":\"%s\"}", IT[i], LV[i], SL[i], TR[i])
    if (slots < cap && SL[i] == slots) by = by (by == "" ? "" : ",") "\"" IT[i] "\""
  }
  if (by == "") by = "\"cap\""
  q = ""; for (i = 1; i <= n; i++) q = q (i > 1 ? "," : "") "\"" a[i] "\""
  f_cores = ("cores" in U) ? "null" : sprintf("%d", cores)
  f_load = ("load1" in U) ? "null" : sprintf("%.2f", load1)
  f_mt = ("mem_total" in U) ? "null" : sprintf("%d", mt)
  f_ma = ("mem_avail" in U) ? "null" : sprintf("%d", ma)
  f_mp = mem_ok ? sprintf("%.0f", mem_pct) : "null"
  f_disk = disk_ok ? sprintf("%d", disk) : "null"
  f_swap = swap_ok ? sprintf("%.0f", swap_pct) : "null"
  f_swmb = swap_ok ? sprintf("%d", su) : "null"
  f_pl = (darwin && mp_ok) ? sprintf("%d", mp) : "null"
  printf "{\"os\":\"%s\",\"cores\":%s,\"load1\":%s,\"mem_total_mb\":%s,\"mem_avail_mb\":%s,\"mem_avail_pct\":%s,\"swap_used_pct\":%s,\"swap_used_mb\":%s,\"mem_pressure_level\":%s,\"disk_free_mb\":%s,\"level\":\"%s\",\"new_local_slots\":%d,\"reason\":\"%s\",\"unreadable\":[%s],\"limits\":[%s],\"limited_by\":[%s]}\n",
    os, f_cores, f_load, f_mt, f_ma, f_mp, f_swap, f_swmb, f_pl, f_disk, level, slots, why, q, lim, by
}'
