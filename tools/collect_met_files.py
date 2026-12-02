"""
從模式支援中心 AERMOD 氣象檔（2018–2024 各年資料夾）挑出水泥窯模擬需要的網格，
複製到「水泥窯使用」資料夾，檔名統一為 <序號>-<網格代碼>-<西元年>.SFC/.PFL，
可直接上傳到 repo 的 data/met/。

用法（命令提示字元或 PowerShell）：
    python collect_met_files.py
    python collect_met_files.py --years 2022 2023 2024
    python collect_met_files.py --with-alternates      # 一併複製邊界鄰格備用
"""
import argparse
import csv
import re
import shutil
from pathlib import Path

SRC_ROOT = Path(r"C:\Users\7162\Downloads\AERMOD_2018-2024")
DST_DIR = SRC_ROOT / "水泥窯使用"

# 各廠所在網格（依約略廠址推估，Excel 填入實際 TM2 後請再核對）
GRIDS = {
    "3102660": "亞泥花蓮",
    "3202680": "台泥和平",
    "3202720": "潤泰冬山",
    "3302710": "台泥蘇澳、信大南聖湖、幸福東澳",
}
# 估計廠址離網格邊界不到 1 km 時的鄰格（加 --with-alternates 才複製）
ALTERNATES = {
    "3302720": "潤泰冬山（若實際 TM2E ≥ 330 km）",
    "3202710": "信大南聖湖（若實際 TM2E < 330 km）",
    "3102670": "亞泥花蓮（若實際 TM2N ≥ 2670 km）",
}
DEFAULT_YEARS = list(range(2018, 2025))
EXTS = (".SFC", ".PFL")


def find_files(year_dir: Path, grid: str, ext: str):
    """在該年資料夾（含子資料夾）找某網格的檔案；略過重複下載的 *_1 檔"""
    hits = []
    for p in year_dir.rglob("*"):
        if p.is_file() and p.suffix.upper() == ext and f"-{grid}" in p.stem:
            hits.append(p)
    primary = [p for p in hits if not re.search(r"_\d+$", p.stem)]
    return sorted(primary or hits)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", type=int, nargs="+", default=DEFAULT_YEARS)
    ap.add_argument("--with-alternates", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只列出、不複製")
    args = ap.parse_args()

    grids = dict(GRIDS)
    if args.with_alternates:
        grids.update(ALTERNATES)

    DST_DIR.mkdir(parents=True, exist_ok=True)
    log, missing = [], []

    for year in args.years:
        year_dir = SRC_ROOT / str(year)
        if not year_dir.is_dir():
            missing.append(f"{year}：找不到資料夾 {year_dir}")
            continue
        for grid, label in grids.items():
            for ext in EXTS:
                hits = find_files(year_dir, grid, ext)
                if not hits:
                    missing.append(f"{year} {grid}{ext}（{label}）")
                    continue
                src = hits[0]
                seq = src.stem.split("-")[0]
                dst = DST_DIR / f"{seq}-{grid}-{year}{ext}"
                note = f"另有 {len(hits) - 1} 個同網格檔未採用" if len(hits) > 1 else ""
                if not args.dry_run:
                    shutil.copy2(src, dst)
                # 檔頭（SFC）讀測站代碼供核對
                station = ""
                if ext == ".SFC":
                    head = src.open(errors="ignore").readline()
                    m1, m2 = re.search(r"SF_ID:\s*(\S+)", head), re.search(r"UA_ID:\s*(\S+)", head)
                    station = f"SF {m1.group(1) if m1 else '?'} / UA {m2.group(1) if m2 else '?'}"
                log.append([year, grid, label, ext, str(src), dst.name, station, note])
                print(f"{'[試跑] ' if args.dry_run else ''}{year} {grid} {ext} → {dst.name} {station} {note}")

    if not args.dry_run:
        with open(DST_DIR / "_複製紀錄.csv", "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["年份", "網格", "對應廠", "類型", "來源檔", "輸出檔名", "測站", "備註"])
            w.writerows(log)

    print(f"\n完成：{len(log)} 個檔案 → {DST_DIR}")
    if missing:
        print("\n⚠ 找不到下列檔案：")
        for m in missing:
            print("  -", m)


if __name__ == "__main__":
    main()
