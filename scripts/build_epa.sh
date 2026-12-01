#!/usr/bin/env bash
# 下載 EPA AERMOD／AERMAP 原始碼並以 gfortran 編譯（結果放 bin/，由 Actions 快取）
# 編譯參數比照 EPA 原始碼所附 gfortran 批次檔：-O2 -fbounds-check -Wuninitialized（固定格式，不加行長或自由格式選項）
set -uo pipefail
AERMOD_URL="${AERMOD_URL:-https://gaftp.epa.gov/Air/aqmg/SCRAM/models/preferred/aermod/aermod_source.zip}"
AERMAP_URL="${AERMAP_URL:-https://gaftp.epa.gov/Air/aqmg/SCRAM/models/related/aermap/aermap_source.zip}"
# EPA 網站無法下載時的備援（第三方 GitHub 鏡像，非 EPA 官方；版本以執行紀錄顯示者為準）
AERMOD_MIRROR="${AERMOD_MIRROR:-https://codeload.github.com/attoloop/PermitForge/zip/refs/heads/main}"
AERMAP_MIRROR="${AERMAP_MIRROR:-https://codeload.github.com/sudo-KNO3/aermod-modernization/zip/refs/heads/master}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
FLAGS="-O2 -fbounds-check -Wuninitialized"
mkdir -p "$ROOT/bin" "$ROOT/build"

build () {  # $1=名稱 $2=官方URL $3=備援URL
  local name=$1 url=$2 mirror=${3:-}
  if [ -x "$ROOT/bin/$name" ]; then echo "$name 已存在（快取）"; return 0; fi
  local d="$ROOT/build/$name"; rm -rf "$d"; mkdir -p "$d"; cd "$d" || return 1
  echo "下載 $url"
  if ! curl -fsSL --retry 3 --retry-delay 5 --max-time 600 -o src.zip "$url"; then
    if [ -n "$mirror" ]; then
      echo "::warning::$name 官方下載失敗，改用第三方鏡像：$mirror"
      curl -fsSL --retry 3 --retry-delay 5 --max-time 600 -o src.zip "$mirror" \
        || { echo "::error::$name 原始碼下載失敗（官方與鏡像皆失敗）"; return 1; }
    else
      echo "::error::$name 原始碼下載失敗：$url"; return 1
    fi
  fi
  unzip -q -o src.zip || { echo "::error::$name 壓縮檔解壓失敗"; return 1; }
  # 找出含主程式 <名稱>.f 的資料夾
  local src
  src=$(find . -type f -iname "${name}.f" -printf '%h\n' | head -1)
  [ -n "$src" ] || { echo "::error::$name 壓縮檔內找不到 Fortran 原始碼"; return 1; }
  cd "$src" || return 1
  echo "原始碼資料夾：$src"

  # 1) 優先依 EPA 附的 gfortran 批次檔順序
  local -a order=()
  local bat
  bat=$(ls -1 | grep -i 'gfortran' | grep -i -E '64|\.bat$|\.sh$' | head -1 || true)
  if [ -n "$bat" ]; then
    mapfile -t order < <(tr -d '\r' < "$bat" | grep -i -- ' -c ' | grep -o -i -E '[A-Za-z0-9_]+\.f(90)?\b' | awk '!s[tolower($0)]++')
    echo "依 $bat 編譯順序（${#order[@]} 個檔）"
  fi
  # 2) 沒有批次檔：module 檔優先，其餘多輪重試解決相依
  if [ ${#order[@]} -eq 0 ]; then
    mapfile -t order < <( (ls -1 *.f *.f90 2>/dev/null | grep -i -E '^(mod|modules)'; ls -1 *.f *.f90 2>/dev/null | grep -v -i -E '^(mod|modules)') )
    echo "無批次檔，依 module 優先＋多輪重試（${#order[@]} 個檔）"
  fi

  local -a todo=("${order[@]}") fail=()
  local pass f
  for pass in 1 2 3 4 5 6; do
    fail=()
    for f in "${todo[@]}"; do
      gfortran $FLAGS -c "$f" > /dev/null 2>&1 || fail+=("$f")
    done
    [ ${#fail[@]} -eq 0 ] && break
    [ ${#fail[@]} -eq ${#todo[@]} ] && break      # 無進展
    todo=("${fail[@]}")
  done
  if [ ${#fail[@]} -gt 0 ]; then
    echo "::error::$name 編譯失敗：${fail[*]}"
    for f in "${fail[@]}"; do echo "----- $f -----"; gfortran $FLAGS -c "$f" 2>&1 | head -20; done
    return 1
  fi
  local -a objs=()
  for f in "${order[@]}"; do objs+=("${f%.*}.o"); done
  gfortran -O2 -o "$ROOT/bin/$name" "${objs[@]}" || { echo "::error::$name 連結失敗"; return 1; }
  echo "$name 編譯完成"
}

ok=0
build aermod "$AERMOD_URL" "$AERMOD_MIRROR" || ok=1
build aermap "$AERMAP_URL" "$AERMAP_MIRROR" || ok=1
exit $ok
