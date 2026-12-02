#!/usr/bin/env bash
# 平行執行各份 AERMAP，完成後合併成 work/aermap/receptors.rou 與 sources.sou
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/work/aermap" || exit 1
start=$(date +%s)
ls -d part*/ | xargs -P "$(nproc)" -I{} bash -c 'cd {} && "$0/bin/aermap" aermap.inp > run.log 2>&1 || "$0/bin/aermap" > run.log 2>&1; echo "完成 {}（$(grep -c DISCCART receptors.rou 2>/dev/null) 點）"' "$ROOT"
fail=0
for d in part*/; do
  if [ ! -s "$d/receptors.rou" ] || [ ! -s "$d/sources.sou" ]; then
    echo "::error::$d AERMAP 失敗"; grep -a -m10 " E[0-9][0-9][0-9]" "$d/aermap.out" 2>/dev/null; tail -n 5 "$d/run.log"; fail=1
  fi
done
[ $fail -eq 0 ] || exit 1
first=$(ls -d part*/ | head -1)
cp "${first}sources.sou" sources.sou
{ echo "RE ELEVUNIT METERS"; cat part*/receptors.rou | grep -a "DISCCART"; } > receptors.rou
echo "AERMAP 完成：$(grep -c DISCCART receptors.rou) 個受體，耗時 $(( $(date +%s) - start )) 秒"
