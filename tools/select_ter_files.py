"""
從模式支援中心 400 多個 .TER 地形檔中，挑出本案需要的網格，複製到輸出資料夾，
再把輸出資料夾內的 .TER 上傳到 repo 的 data/ter/。

需要的網格＝
  1. 各水泥廠周圍受體範圍（config.yaml receptors.rings 最大半徑＋2 km）
  2. Excel「學校清單」有座標的學校所在網格
  3. 有學校還沒有座標時，加入該縣範圍的全部網格（加 --no-county 可略過）

用法（命令提示字元）：
    python select_ter_files.py --src "C:\\Users\\7162\\Downloads\\TER" --xlsx "C:\\...\\stack_data.xlsx"
    python select_ter_files.py --src ... --xlsx ... --config "C:\\...\\config.yaml" --dry-run
"""
import argparse
import math
import re
import shutil
from pathlib import Path

import pandas as pd
from pyproj import Transformer

CELL = 10000
# 兩縣範圍（經緯度），只在有學校缺座標時使用
COUNTY_BBOX = {"宜蘭縣": (121.30, 24.30, 122.00, 24.99), "花蓮縣": (120.98, 23.08, 121.75, 24.40)}
to_tm2 = Transformer.from_crs(4326, 3826, always_xy=True)


def code(e, n):
    return f"{int(e // CELL) * 10:03d}{int(n // CELL) * 10:04d}"


def cells_in_circle(e0, n0, radius_m):
    out = set()
    step = 1000
    r = int(radius_m)
    for de in range(-r, r + step, step):
        for dn in range(-r, r + step, step):
            if de * de + dn * dn <= radius_m * radius_m:
                out.add(code(e0 + de, n0 + dn))
    return out


def cells_in_bbox(lon0, lat0, lon1, lat1):
    xs, ys = to_tm2.transform([lon0, lon1, lon0, lon1], [lat0, lat0, lat1, lat1])
    out = set()
    for e in range(int(min(xs) // CELL) * CELL, int(max(xs)) + CELL, CELL):
        for n in range(int(min(ys) // CELL) * CELL, int(max(ys)) + CELL, CELL):
            out.add(code(e, n))
    return out


def max_radius_km(config_path):
    try:
        import yaml
        cfg = yaml.safe_load(open(config_path, encoding="utf-8"))
        return max(r[0] for r in cfg["receptors"]["rings"])
    except Exception:  # noqa
        return 25


def blank(v):
    return v is None or (isinstance(v, float) and math.isnan(v)) or str(v).strip() == ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="400 多個 .TER 所在資料夾（含子資料夾）")
    ap.add_argument("--xlsx", required=True, help="stack_data.xlsx 路徑")
    ap.add_argument("--config", default=None, help="config.yaml 路徑（讀受體半徑，未給則用 25 km）")
    ap.add_argument("--dst", default=None, help="輸出資料夾（預設：src 旁的「水泥窯TER」）")
    ap.add_argument("--no-county", action="store_true", help="學校缺座標時不加入全縣網格")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    src = Path(a.src)
    dst = Path(a.dst) if a.dst else src.parent / "水泥窯TER"
    radius = (max_radius_km(a.config) if a.config else 25) * 1000 + 2000

    need, reason = set(), {}

    # 1. 廠址周圍
    st = pd.read_excel(a.xlsx, sheet_name="排放源資料", dtype=object)
    st = st[st["納入模擬(Y/N)"].astype(str).str.upper().str.strip() == "Y"]
    st = st[st["TM2E(m)"].notna() & st["TM2N(m)"].notna()]
    if st.empty:
        raise SystemExit("Excel「排放源資料」沒有填 TM2 座標的煙囪，無法判斷需要的網格")
    for pid, g in st.groupby("廠區代碼"):
        e0, n0 = g["TM2E(m)"].astype(float).mean(), g["TM2N(m)"].astype(float).mean()
        cs = cells_in_circle(e0, n0, radius)
        for c in cs:
            reason.setdefault(c, set()).add(f"{pid}周圍")
        need |= cs
        print(f"{pid}：廠址網格 {code(e0, n0)}，周圍 {radius / 1000:.0f} km 共 {len(cs)} 格")

    # 2. 學校
    sc = pd.read_excel(a.xlsx, sheet_name="學校清單", dtype=object)
    sc = sc[sc["學校名稱"].notna() & ~sc["學校名稱"].astype(str).str.startswith("範例")]
    no_xy = {}
    for _, r in sc.iterrows():
        if not blank(r.get("經度(WGS84)")) and not blank(r.get("緯度(WGS84)")):
            e, n = to_tm2.transform(float(r["經度(WGS84)"]), float(r["緯度(WGS84)"]))
        elif not blank(r.get("TM2E(m)")) and not blank(r.get("TM2N(m)")):
            e, n = float(r["TM2E(m)"]), float(r["TM2N(m)"])
        else:
            no_xy.setdefault(str(r["縣市"]), 0)
            no_xy[str(r["縣市"])] += 1
            continue
        c = code(e, n)
        need.add(c)
        reason.setdefault(c, set()).add("學校")
    print(f"學校：有座標 {len(sc) - sum(no_xy.values())} 所，缺座標 {sum(no_xy.values())} 所 {no_xy or ''}")

    # 3. 缺座標學校 → 全縣網格
    if no_xy and not a.no_county:
        for county in no_xy:
            if county in COUNTY_BBOX:
                cs = cells_in_bbox(*COUNTY_BBOX[county])
                for c in cs:
                    reason.setdefault(c, set()).add(f"{county}全縣（學校缺座標）")
                need |= cs
                print(f"{county}：有學校缺座標，加入全縣範圍 {len(cs)} 格")

    # 對照來源檔
    files = {}
    for p in src.rglob("*"):
        m = re.search(r"(\d{7})\.TER$", p.name, re.I)
        if m and p.is_file():
            files.setdefault(m.group(1), p)
    print(f"\n來源資料夾共 {len(files)} 個 .TER；本案需要 {len(need)} 格")

    found = sorted(c for c in need if c in files)
    missing = sorted(c for c in need if c not in files)
    if not a.dry_run:
        dst.mkdir(parents=True, exist_ok=True)
        for c in found:
            shutil.copy2(files[c], dst / files[c].name)
        pd.DataFrame([{"網格": c, "檔案": files[c].name if c in files else "",
                       "狀態": "已複製" if c in files else "無檔案（多為海域，程式以 0 m 計）",
                       "原因": "、".join(sorted(reason.get(c, [])))} for c in sorted(need)]
                     ).to_csv(dst / "_TER篩選紀錄.csv", index=False, encoding="utf-8-sig")
    print(f"{'[試跑] ' if a.dry_run else ''}複製 {len(found)} 個 → {dst}")
    if missing:
        print(f"無對應檔案 {len(missing)} 格（多為海域，模擬時以高程 0 m 計）：{'、'.join(missing)}")
    size_mb = sum(files[c].stat().st_size for c in found) / 1e6
    print(f"合計約 {size_mb:.0f} MB")


if __name__ == "__main__":
    main()
