#!/usr/bin/env bash
# 下載 EPA AERMOD／AERMAP 原始碼並以 gfortran 編譯（結果放 bin/，由 Actions 快取）
set -euo pipefail
AERMOD_URL="${AERMOD_URL:-https://gaftp.epa.gov/Air/aqmg/SCRAM/models/preferred/aermod/aermod_source.zip}"
AERMAP_URL="${AERMAP_URL:-https://gaftp.epa.gov/Air/aqmg/SCRAM/models/related/aermap/aermap_source.zip}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/bin" "$ROOT/build"

build () {  # $1=名稱 $2=URL
  local name=$1 url=$2
  if [ -x "$ROOT/bin/$name" ]; then echo "$name 已存在（快取）"; return; fi
  local d="$ROOT/build/$name"; rm -rf "$d"; mkdir -p "$d"; cd "$d"
  curl -fsSL --retry 3 -o src.zip "$url"
  unzip -q -o src.zip
  local src; src=$(dirname "$(find . -iname '*.f' -o -iname '*.f90' | head -1)")
  cd "$src"
  # 先編 module 檔，其餘多輪重試以自動解決相依順序
  local -a todo=( $(ls -1 *.f *.F *.f90 2>/dev/null | grep -i '^mod') $(ls -1 *.f *.F *.f90 2>/dev/null | grep -vi '^mod') )
  local flags="-O2 -std=legacy -fallow-argument-mismatch -ffixed-line-length-none -ffree-line-length-none"
  local pass
  for pass in $(seq 1 10); do
    local -a fail=()
    local f
    for f in "${todo[@]}"; do gfortran $flags -c "$f" 2>/dev/null || fail+=("$f"); done
    [ ${#fail[@]} -eq 0 ] && { todo=(); break; }
    if [ ${#fail[@]} -eq ${#todo[@]} ]; then
      if [[ "$flags" == *free-form* ]]; then break; fi
      echo "第 $pass 輪無進展，改用自由格式重試"; flags="$flags -ffree-form"
    fi
    todo=("${fail[@]}")
  done
  if [ ${#todo[@]} -gt 0 ]; then
    echo "以下檔案編譯失敗：${todo[*]}"; for f in "${todo[@]}"; do gfortran $flags -c "$f" || true; done; exit 1
  fi
  gfortran -O2 -o "$ROOT/bin/$name" *.o
  echo "$name 編譯完成"
}
build aermod "$AERMOD_URL"
build aermap "$AERMAP_URL"
