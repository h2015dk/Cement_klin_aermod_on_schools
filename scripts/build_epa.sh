#!/usr/bin/env bash
# 下載 EPA AERMOD／AERMAP 原始碼並以 gfortran 編譯（結果放 bin/，由 Actions 快取）
# 1) zip 內若附 EPA 的 gfortran 批次檔，照其順序與參數編譯，第一個失敗即停並印出錯誤
# 2) 否則：module 檔先編、其餘多輪重試；報錯時優先列出「非 module 缺檔」的根因
set -euo pipefail
AERMOD_URL="${AERMOD_URL:-https://gaftp.epa.gov/Air/aqmg/SCRAM/models/preferred/aermod/aermod_source.zip}"
AERMAP_URL="${AERMAP_URL:-https://gaftp.epa.gov/Air/aqmg/SCRAM/models/related/aermap/aermap_source.zip}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/bin" "$ROOT/build"
gfortran --version | head -1

compile () {  # $1=檔名 $2=log目錄 ；其餘用全域 FLAGS
  gfortran $FLAGS -c "$1" >"$2/$1.log" 2>&1
}

build () {  # $1=名稱 $2=URL
  local name=$1 url=$2
  if [ -x "$ROOT/bin/$name" ]; then echo "$name 已存在（快取）"; return; fi
  local d="$ROOT/build/$name"; rm -rf "$d"; mkdir -p "$d/logs"
  curl -fsSL --retry 3 -o "$d/src.zip" "$url"
  unzip -q -o "$d/src.zip" -d "$d/src"

  # 以定義 MODULE MAIN1 的檔案所在目錄為原始碼目錄
  local modfile
  modfile=$(grep -rilE '^[[:space:]]*MODULE[[:space:]]+MAIN1([[:space:]]|$)' "$d/src" \
            --include='*.f' --include='*.F' --include='*.f90' --include='*.for' | head -1 || true)
  if [ -z "$modfile" ]; then
    echo "::error::$name：zip 內找不到定義 MODULE MAIN1 的檔案，下載內容可能不對"
    find "$d/src" -maxdepth 3 | head -60; exit 1
  fi
  local src; src=$(dirname "$modfile"); cd "$src"
  echo "$name 原始碼目錄：${src#$ROOT/}（MAIN1 定義於 $(basename "$modfile")）"

  # ---------- 方法 1：EPA 附的 gfortran 批次檔 ----------
  local bat; bat=$(ls -1 *.bat 2>/dev/null | grep -i gfortran | head -1 || true)
  local -a order=()
  if [ -n "$bat" ]; then
    local cl; cl=$(tr -d '\r' < "$bat" | grep -iE '^[[:space:]]*gfortran([[:space:]]|$)' | grep -E '(^|[[:space:]])-c([[:space:]]|$)' || true)
    mapfile -t order < <(echo "$cl" | grep -oiE '[A-Za-z0-9_]+\.(f|f90|for)\b' | awk '!s[$0]++')
    FLAGS=$(echo "$cl" | head -1 | tr ' ' '\n' | grep -E '^-' | grep -vE '^-(c|o|static)$' | tr '\n' ' ' || true)
  fi

  local f
  if [ ${#order[@]} -gt 0 ]; then
    echo "採用 $bat 的編譯順序（${#order[@]} 檔），參數：$FLAGS"
    for f in "${order[@]}"; do
      [ -f "$f" ] || f=$(ls -1 | grep -ix "$f" | head -1 || true)
      [ -n "$f" ] || { echo "::warning::批次檔列出的檔案不存在，略過"; continue; }
      if ! compile "$f" "$d/logs"; then
        echo "::error::$name：$f 編譯失敗（以下為 gfortran 原始訊息）"
        head -40 "$d/logs/$f.log"; exit 1
      fi
    done
  else
    # ---------- 方法 2：module 先編 + 多輪重試 ----------
    echo "zip 內無 gfortran 批次檔，改用自動相依重試"
    FLAGS="-O2 -std=legacy -fallow-argument-mismatch"
    local -a all mods rest todo
    mapfile -t all < <(ls -1 *.f *.F *.f90 *.for 2>/dev/null || true)
    mapfile -t mods < <(grep -liP '^\s*MODULE\s+(?!PROCEDURE\b)\w+' "${all[@]}" 2>/dev/null || true)
    mapfile -t rest < <(printf '%s\n' "${all[@]}" | grep -vxF -f <(printf '%s\n' "${mods[@]}") || true)
    todo=( "$(basename "$modfile")" $(printf '%s\n' "${mods[@]}" | grep -vx "$(basename "$modfile")" || true) "${rest[@]}" )
    local pass mode=0
    for pass in $(seq 1 12); do
      local -a fail=()
      for f in "${todo[@]}"; do compile "$f" "$d/logs" || fail+=("$f"); done
      [ ${#fail[@]} -eq 0 ] && { todo=(); break; }
      if [ ${#fail[@]} -eq ${#todo[@]} ]; then   # 無進展 → 換格式設定
        mode=$((mode + 1))
        case $mode in
          1) FLAGS="$FLAGS -ffixed-line-length-132"; echo "第 $pass 輪無進展，改用固定格式 132 欄" ;;
          2) FLAGS="${FLAGS/-ffixed-line-length-132/} -ffree-form -ffree-line-length-none"; echo "第 $pass 輪無進展，改用自由格式" ;;
          *) break ;;
        esac
      fi
      todo=("${fail[@]}")
    done
    if [ ${#todo[@]} -gt 0 ]; then
      echo "::error::$name：${#todo[@]} 個檔案編譯失敗，以下先列出根因（非 module 缺檔）："
      local shown=0
      for f in "${todo[@]}"; do
        if ! grep -q "Cannot open module file" "$d/logs/$f.log"; then
          echo "----- $f -----"; head -30 "$d/logs/$f.log"; shown=$((shown + 1))
          [ $shown -ge 3 ] && break
        fi
      done
      [ $shown -eq 0 ] && { echo "----- ${todo[0]} -----"; head -30 "$d/logs/${todo[0]}.log"; }
      exit 1
    fi
  fi

  gfortran $FLAGS -o "$ROOT/bin/$name" *.o
  echo "$name 編譯完成"
}
build aermod "$AERMOD_URL"
build aermap "$AERMAP_URL"
