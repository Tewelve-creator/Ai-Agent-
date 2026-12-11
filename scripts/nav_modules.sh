#!/usr/bin/env bash
# ============================================================
#  AI 项目模块快捷导航
#  功能:
#   1) 列出 6 大模块, 终端里选择跳转
#   2) 展示每个模块的 前端页面 / 后端接口 / Agent / Service 路径
#   3) 一键打开对应目录(Windows 资源管理器)
#   4) 在线更新/维护路径(项目结构变更后可自行修正)
#  用法: bash scripts/nav_modules.sh
#  附:   bash scripts/nav_modules.sh <模块序号>   直接展示某模块
# ============================================================
set -u

# ---- 定位项目根目录(本脚本在 scripts/ 下) ----
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONF="$SCRIPT_DIR/nav_modules.conf"
ROOT="$(dirname "$SCRIPT_DIR")"

# ---- 颜色 ----
C_CYN=$'\e[36m'; C_GRN=$'\e[32m'; C_YEL=$'\e[33m'
C_RED=$'\e[31m'; C_BLU=$'\e[34m'; C_RST=$'\e[0m'; BOLD=$'\e[1m'

# ---- 读取配置到数组 ----
# 行数据结构: name frontend backend agent service
names=(); fe=(); be=(); ag=(); sv=()
load_conf() {
  names=(); fe=(); be=(); ag=(); sv=()
  [ -f "$CONF" ] || { echo "${C_RED}缺少配置文件: $CONF${C_RST}"; exit 1; }
  local line i=0
  while IFS= read -r line; do
    line="${line%$'\r'}"          # 去掉可能的 CRLF 结尾的 \r
    [ -z "$line" ] && continue
    case "$line" in \#*) continue ;; esac
    IFS='|' read -r n f b a s <<<"$line"
    names+=("$n"); fe+=("$f"); be+=("$b"); ag+=("$a"); sv+=("$s")
    i=$((i+1))
  done < "$CONF"
}

# ---- 转 WSL 路径为 Windows 路径(供 explorer 打开) ----
to_win() { wslpath -w "$1" 2>/dev/null || echo "$1"; }

# ---- 校验路径是否存在, 返回颜色标记 ----
mark() {
  local p="$1"
  [ -z "$p" ] && { printf "%s(未配置)%s" "$C_YEL" "$C_RST"; return; }
  if [ -e "$ROOT/$p" ]; then printf "%s✓%s %s" "$C_GRN" "$C_RST" "$p";
  else printf "%s✗ 失效:%s %s%s(请更新)%s" "$C_RED" "$C_RST" "$p" "$C_YEL" "$C_RST"; fi
}

# ---- 展示单个模块详情 ----
show_one() {
  local idx="$1"
  local n="${names[$idx]}" f="${fe[$idx]}" b="${be[$idx]}" a="${ag[$idx]}" s="${sv[$idx]}"
  echo "${BOLD}${C_CYN}== $((idx+1)). $n ==${C_RST}"
  printf "  ${BOLD}前端页面:%s " "$C_BLU"; mark "$f"; echo
  printf "  ${BOLD}后端接口:%s " "$C_BLU"; mark "$b"; echo
  printf "  ${BOLD}Agent逻辑:%s " "$C_BLU"; mark "$a"; echo
  printf "  ${BOLD}Service:  %s " "$C_BLU"; mark "$s"; echo
  echo "  绝对: $ROOT/$f"
  echo
}

# ---- 主菜单 ----
menu() {
  while true; do
    echo
    echo "${BOLD}${C_CYN}========== AI 项目模块导航 ==========${C_RST}"
    local i=1
    for n in "${names[@]}"; do printf "  ${C_YEL}%2d${C_RST}. %s\n" "$i" "$n"; i=$((i+1)); done
    echo "  ${C_YEL} a${C_RST}. 校验全部路径是否有效"
    echo "  ${C_YEL} u${C_RST}. 更新/维护路径"
    echo "  ${C_YEL} q${C_RST}. 退出"
    printf "${C_CYN}请选择 (1-%d / a / u / q): ${C_RST}" "${#names[@]}"
    read -r choice
    case "$choice" in
      q|Q) break ;;
      a|A) check_all ;;
      u|U) update_paths ;;
      ''|*[!0-9]*) echo "${C_RED}无效输入${C_RST}" ;;
      *) local num="$((10#$choice))"
         if [ "$num" -ge 1 ] && [ "$num" -le "${#names[@]}" ]; then
             sub_menu $((num-1))
         else echo "${C_RED}序号超出范围${C_RST}"; fi ;;
    esac
  done
}

# ---- 模块子菜单: 展示 + 打开 ----
sub_menu() {
  local idx="$1"
  show_one "$idx"
  while true; do
    echo "${C_YEL}  o${C_RST}. 打开前端目录    ${C_YEL}i${C_RST}. 打开后端目录"
    echo "${C_YEL}  r${C_RST}. 返回模块列表    ${C_YEL}q${C_RST}. 退出"
    printf "${C_CYN}>> ${C_RST}"
    read -r act
    case "$act" in
      o|O) open_dir "${fe[$idx]}" ;;
      i|I) open_dir "${be[$idx]}" ;;
      r|R|q|Q) break ;;
      *) echo "${C_RED}无效输入${C_RST}" ;;
    esac
  done
}

open_dir() {
  local p="$1"
  [ -z "$p" ] && { echo "${C_RED}该模块未配置此路径${C_RST}"; return; }
  if [ -d "$ROOT/$p" ]; then
    cmd.exe /c start "" "$(to_win "$ROOT/$p")" >/dev/null 2>&1
  elif [ -f "$ROOT/$p" ]; then
    cmd.exe /c start "" "$(to_win "$(dirname "$ROOT/$p")")" >/dev/null 2>&1
  else echo "${C_RED}路径不存在: $ROOT/$p${C_RST}"; fi
  echo "${C_GRN}已在资源管理器打开 ✓${C_RST}"
}

# ---- 校验所有路径 ----
check_all() {
  echo "${BOLD}${C_CYN}== 全部路径校验 ==${C_RST}"
  local i=0
  for n in "${names[@]}"; do
    printf "${BOLD}%2d. %s${C_RST}\n" "$((i+1))" "$n"
    printf "     前端: "; mark "${fe[$i]}"; echo
    printf "     后端: "; mark "${be[$i]}"; echo
    printf "     Agent:"; mark "${ag[$i]}"; echo
    printf "     Serv: "; mark "${sv[$i]}"; echo
    i=$((i+1))
  done
}

# ---- 更新路径(在线维护) ----
update_paths() {
  echo "${BOLD}${C_CYN}== 更新路径 ==${C_RST}"
  local i=1
  for n in "${names[@]}"; do printf "  ${C_YEL}%2d${C_RST}. %s\n" "$i" "$n"; i=$((i+1)); done
  printf "${C_CYN}选择要修改的模块:${C_RST} "
  read -r mi
  case "$mi" in ''|*[!0-9]*) echo "${C_RED}无效序号${C_RST}"; return;; esac
  local idx=$((10#$mi-1))
  [ "$idx" -lt 0 ] || [ "$idx" -ge "${#names[@]}" ] && { echo "${C_RED}超出范围${C_RST}"; return; }
  echo "${C_YEL}选择字段: 1前端 2后端 3Agent 4Service 5模块名 0取消${C_RST}"
  printf "${C_CYN}>> ${C_RST}"
  read -r fi_
  local field_def
  case "$fi_" in
    1) field_def="fe" ;;
    2) field_def="be" ;;
    3) field_def="ag" ;;
    4) field_def="sv" ;;
    5) field_def="nm" ;;
    0|*) echo "已取消"; return;;
  esac
  printf "${C_CYN}请输入新值(相对项目根目录; 留空=清空):${C_RST} "
  read -r newval
  # 同步到内存数组
  case "$field_def" in
    fe) fe[$idx]="$newval" ;; be) be[$idx]="$newval";;
    ag) ag[$idx]="$newval" ;; sv) sv[$idx]="$newval";;
    nm) names[$idx]="$newval";;
  esac
  save_conf
}

# ---- 将内存数组写回配置文件 ----
save_conf() {
  local tmp="$CONF.tmp"
  > "$tmp"
  echo "# 由 nav_modules.sh 更新, 格式见顶部说明" >> "$tmp"
  local i=0
  for n in "${names[@]}"; do
    printf '%s|%s|%s|%s|%s\n' "$n" "${fe[$i]}" "${be[$i]}" "${ag[$i]}" "${sv[$i]}" >> "$tmp"
    i=$((i+1))
  done
  mv "$tmp" "$CONF"
  echo "${C_GRN}已保存到 $CONF ✓${C_RST}"
}

# ---- 直接指定序号(非交互) ----
if [ "$#" -ge 1 ]; then
  load_conf
  num="$((10#$1))"
  if [ "$num" -ge 1 ] && [ "$num" -le "${#names[@]}" ]; then
    show_one $((num-1))
  else
    echo "无效序号: $1"
  fi
  exit 0
fi

# ---- 启动交互菜单 ----
load_conf
menu
echo "${C_GRN}再见~${C_RST}"