#!/usr/bin/env bash
# 下載 EPA AERMOD／AERMAP 原始碼並以 gfortran 編譯（結果放 bin/，由 Actions 快取）
# 編譯參數比照 EPA 所附 gfortran 批次檔：-O2 -fbounds-check -Wuninitialized
# 官方原始碼下載或編譯失敗時，自動改用第三方 GitHub 鏡像（執行紀錄會顯示警告）
set -uo pipefail
AERMOD_URL="${AERMOD_URL:-https://gaftp.epa.gov/Air/aqmg/SCRAM/models/preferred/aermod/aermod_source.zip}"
AERMAP_URL="${AERMAP_URL:-https://gaftp.epa.gov/Air/aqmg/SCRAM/models/related/aermap/aermap_source.zip}"
AERMOD_MIRROR="${AERMOD_MIRROR:-https://codeload.github.com/attoloop/PermitForge/zip/refs/heads/main}"
AERMAP_MIRROR="${AERMAP_MIRROR:-https://codeload.github.com/sudo-KNO3/aermod-modernization/zip/refs/heads/master}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FLAGS="-O2 -fbounds-check -Wuninitialized"
mkdir -p "$ROOT/bin" "$ROOT/build"

echo "gfortran：$(command -v gfortran || echo 未安裝)"; gfortran --version 2>&1 | head -1

compile_from () {  # $1=名稱 $2=URL $3=工作資料夾；成功回傳 0
  local name=$1 url=$2 d=$3
  rm -rf "$d"; mkdir -p "$d"; cd "$d" || return 1
  echo "下載 $url"
  curl -fsSL --retry 3 --retry-delay 5 --max-time 600 -o src.zip "$url" || { echo "下載失敗"; return 1; }
  unzip -q -o src.zip || { echo "解壓失敗"; return 1; }
  local src
  src=$(find . -type f -iname "${name}.f" -printf '%h\n' | head -1)
  [ -n "$src" ] || { echo "找不到 ${name}.f"; return 1; }
  echo "原始碼資料夾：$src"

  # 複製到乾淨資料夾：檔名轉小寫、去除 CR 與 DOS 檔尾字元（0x1A）
  local clean="$d/clean"; mkdir -p "$clean"
  local f
  for f in "$src"/*; do
    case "${f,,}" in *.f|*.f90|*.inc|*.bat|*.sh) tr -d '\r\032' < "$f" > "$clean/$(basename "${f,,}")";; esac
  done
  cd "$clean" || return 1

  local -a order=()
  local bat
  bat=$(ls -1 | grep -i gfortran | grep -E '\.(bat|sh)$' | sort -r | head -1 || true)
  if [ -n "$bat" ]; then
    mapfile -t order < <(grep -i -- ' -c ' "$bat" | grep -o -i -E '[a-z0-9_]+\.f(90)?\b' | tr 'A-Z' 'a-z' | awk '!s[$0]++')
    local -a keep=(); for f in "${order[@]}"; do [ -f "$f" ] && keep+=("$f"); done; order=("${keep[@]}")
    echo "依 $bat 編譯順序（${#order[@]} 個檔）"
  fi
  if [ ${#order[@]} -eq 0 ]; then
    mapfile -t order < <( (ls -1 *.f *.f90 2>/dev/null | grep -E '^(mod|modules)'; ls -1 *.f *.f90 2>/dev/null | grep -v -E '^(mod|modules)') )
    echo "無批次檔，module 優先＋多輪重試（${#order[@]} 個檔）"
  fi

  local -a todo=("${order[@]}") fail=()
  local pass
  for pass in 1 2 3 4 5 6; do
    fail=()
    for f in "${todo[@]}"; do gfortran $FLAGS -c "$f" > "${f}.log" 2>&1 || fail+=("$f"); done
    [ ${#fail[@]} -eq 0 ] && break
    [ ${#fail[@]} -eq ${#todo[@]} ] && break
    todo=("${fail[@]}")
  done
  if [ ${#fail[@]} -gt 0 ]; then
    echo "編譯失敗 ${#fail[@]} 個檔：${fail[*]}"
    for f in "${fail[@]:0:2}"; do echo "----- $f 錯誤訊息（前 25 行）-----"; head -25 "${f}.log"; done
    return 1
  fi
  local -a objs=(); for f in "${order[@]}"; do objs+=("${f%.*}.o"); done
  gfortran -O2 -o "$ROOT/bin/$name" "${objs[@]}" || { echo "連結失敗"; return 1; }
  return 0
}

build () {  # $1=名稱 $2=官方URL $3=鏡像URL
  local name=$1
  if [ -x "$ROOT/bin/$name" ]; then echo "$name 已存在（快取）"; return 0; fi
  echo "========== $name：EPA 官方原始碼 =========="
  if compile_from "$name" "$2" "$ROOT/build/${name}_official"; then
    echo "$name 編譯完成（EPA 官方原始碼）"; return 0
  fi
  echo "::warning::$name 以 EPA 官方原始碼編譯失敗，改用第三方鏡像（非官方來源，正式成果請另行確認）"
  echo "========== $name：第三方鏡像 =========="
  if compile_from "$name" "$3" "$ROOT/build/${name}_mirror"; then
    echo "$name 編譯完成（第三方鏡像）"; return 0
  fi
  echo "::error::$name 官方與鏡像原始碼皆編譯失敗，請把上方錯誤訊息貼出"
  return 1
}

ok=0
build aermod "$AERMOD_URL" "$AERMOD_MIRROR" || ok=1
build aermap "$AERMAP_URL" "$AERMAP_MIRROR" || ok=1
exit $ok
