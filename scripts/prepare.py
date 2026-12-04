"""步驟 1：讀 Excel → 補缺漏 → 排放參數 → 學校 → 受體 → DEM → AERMAP 輸入"""
import json
import math
import subprocess
import sys
from datetime import datetime
import numpy as np
import pandas as pd
import requests
from common import (ROOT, WORK, INPUT_XLSX, STACK_COLUMNS, SCHOOL_COLUMNS, load_config, Coords,
                    stack_velocity, emission_rate_gs)
from moenv_fetch import fill_missing
from geocode import geocode_schools

cfg = load_config()
co = Coords(cfg)
WORK.mkdir(exist_ok=True)
log = []
REQ = [k for k, _, req, _ in STACK_COLUMNS if req and k not in ("use", "plant_id", "stack_no", "o2corr")]


def blank(v):
    return v is None or (isinstance(v, float) and math.isnan(v)) or str(v).strip() == ""


# ---------- 1. 排放源 ----------
def read_stacks():
    df = pd.read_excel(INPUT_XLSX, sheet_name="排放源資料", dtype=object)
    head2key = {h: k for k, h, *_ in STACK_COLUMNS}
    df = df.rename(columns=head2key)[[k for k, *_ in STACK_COLUMNS]]
    rows = []
    for _, r in df.iterrows():
        d = {k: (None if blank(v) else v) for k, v in r.items()}
        if str(d.get("use") or "").strip().upper() != "Y" or not d.get("plant_id"):
            continue
        for k in ("cno", "stack_no", "plant_id"):
            if d.get(k) is not None:
                d[k] = str(d[k]).strip()
        rows.append(d)
    return rows


def finalize_stacks(rows):
    plants = {p["id"]: p for p in cfg["plants"]}
    problems, recs = [], []
    for d in rows:
        tag = f"{d['plant_id']}/{d.get('stack_no')}"
        if d["plant_id"] not in plants:
            problems.append(f"{tag}: 廠區代碼不在 config.yaml")
            continue
        miss = [k for k in REQ if blank(d.get(k))]
        o2c = str(d.get("o2corr") or "否").strip() == "是"
        if o2c and (blank(d.get("o2_ref")) or blank(d.get("o2_meas"))):
            miss.append("o2_ref/o2_meas")
        if miss:
            problems.append(f"{tag}: 缺 {', '.join(miss)}")
            continue
        f = {k: float(d[k]) for k in ("conc", "temp_c", "flow_nm3", "height_m", "diam_m", "tm2e", "tm2n")}
        h2o = float(d["h2o_pct"]) if not blank(d.get("h2o_pct")) else 0.0
        vel = float(d["vel_meas"]) if not blank(d.get("vel_meas")) else \
            stack_velocity(f["flow_nm3"], f["temp_c"], h2o, f["diam_m"])
        q = emission_rate_gs(f["conc"], o2c, float(d.get("o2_ref") or 0), float(d.get("o2_meas") or 0), f["flow_nm3"])
        x, y = co.tm2_to_utm.transform(f["tm2e"], f["tm2n"])
        lon, lat = co.utm_to_ll.transform(x, y)
        recs.append(dict(plant_id=d["plant_id"], stack_no=d.get("stack_no") or "P?", cno=d.get("cno"),
                         test_date=str(d.get("test_date") or ""), conc=f["conc"], o2corr=o2c,
                         q_gs=q, h=f["height_m"], t_k=f["temp_c"] + 273.15, v=vel, d=f["diam_m"],
                         tm2e=f["tm2e"], tm2n=f["tm2n"], x=x, y=y, lon=lon, lat=lat,
                         vel_source="實測" if not blank(d.get("vel_meas")) else "由流量計算",
                         h2o_assumed_zero=blank(d.get("h2o_pct")), source=d.get("source") or "",
                         ))
        if blank(d.get("h2o_pct")) and blank(d.get("vel_meas")):
            log.append(f"{tag}: 未填含水率，流速以乾基計（偏低、抬升偏保守）")
    # 同管道多筆 → 依 emission_basis
    df = pd.DataFrame(recs)
    if df.empty:
        return df, problems
    basis = cfg.get("emission_basis", "max")
    out = []
    for (pid, sno), g in df.groupby(["plant_id", "stack_no"], sort=False):
        if basis == "latest":
            row = g.sort_values("test_date").iloc[-1].copy()
        elif basis == "mean":
            row = g.iloc[-1].copy()
            for k in ("q_gs", "t_k", "v", "conc"):
                row[k] = g[k].mean()
        else:
            row = g.loc[g["q_gs"].idxmax()].copy()
        row["n_tests"] = len(g)
        out.append(row)
    df = pd.DataFrame(out).reset_index(drop=True)
    df["src_id"] = [f"S{i + 1:02d}" for i in range(len(df))]
    return df, problems


# ---------- 2. 學校 ----------
def school_level(name):
    for k in ("大學", "學院", "專科", "高中", "高級中學", "高職", "國中", "國小", "國民小學", "國民中學", "幼兒園", "幼稚園", "實驗"):
        if k in name:
            return {"國民小學": "國小", "國民中學": "國中", "高級中學": "高中", "幼稚園": "幼兒園"}.get(k, k)
    return "其他"


def read_schools():
    try:
        df = pd.read_excel(INPUT_XLSX, sheet_name="學校清單", dtype=object)
        df = df.rename(columns={h: k for k, h, _ in SCHOOL_COLUMNS})
        df = df[df["name"].notna() & ~df["name"].astype(str).str.startswith("範例")]
    except Exception:  # noqa
        df = pd.DataFrame()
    rows = []
    for _, r in df.iterrows():
        g = lambda k: None if blank(r.get(k)) else r.get(k)  # noqa
        lon = lat = None
        geo = ""
        if g("lon") is not None and g("lat") is not None:
            lon, lat, geo = float(r["lon"]), float(r["lat"]), "Excel經緯度"
        elif g("tm2e") is not None and g("tm2n") is not None:
            x, y = co.tm2_to_utm.transform(float(r["tm2e"]), float(r["tm2n"]))
            lon, lat = co.utm_to_ll.transform(x, y)
            geo = "Excel TM2"
        rows.append(dict(code=str(g("code") or ""), name=str(r["name"]),
                         level=g("level") or school_level(str(r["name"])), county=g("county") or "",
                         addr=g("addr") or "", lon=lon, lat=lat, geo=geo, src=g("source") or "Excel"))
    if not rows:
        return fetch_osm_schools()
    rows = geocode_schools(rows, log)
    bad = [s for s in rows if s["lon"] is None]
    if bad:
        log.append(f"下列 {len(bad)} 所學校定位失敗、未納入模擬，請在 Excel 補座標：" + "、".join(s["name"] for s in bad))
        pd.DataFrame([{"學校代碼": s["code"], "學校名稱": s["name"], "縣市": s["county"], "地址": s["addr"]}
                      for s in bad]).to_csv(WORK / "schools_failed.csv", index=False, encoding="utf-8-sig")
    rows = [s for s in rows if s["lon"] is not None]
    log.append(f"學校：採用 Excel 學校清單 {len(rows)} 所")
    return rows


def fetch_osm_schools():
    am = "|".join(cfg["schools"]["osm_amenity"])
    rows = []
    for county in cfg["schools"]["counties"]:
        q = f"""[out:json][timeout:180];
area["name"="{county}"]["boundary"="administrative"]->.a;
nwr["amenity"~"^({am})$"]["name"](area.a);
out center tags;"""
        for url in ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"):
            try:
                r = requests.post(url, data={"data": q}, timeout=240)
                r.raise_for_status()
                els = r.json()["elements"]
                break
            except Exception as e:  # noqa
                log.append(f"Overpass {url} 失敗：{e}")
                els = []
        for e in els:
            lat = e.get("lat") or e.get("center", {}).get("lat")
            lon = e.get("lon") or e.get("center", {}).get("lon")
            name = e["tags"].get("name", "")
            if lat and lon and name:
                rows.append(dict(code="", name=name, level=school_level(name), county=county, addr="",
                                 lon=lon, lat=lat, geo="OSM", src="OSM"))
    # 同名去重（OSM 常有校地多邊形＋點重複）
    seen, out = set(), []
    for r in rows:
        if r["name"] not in seen:
            seen.add(r["name"])
            out.append(r)
    log.append(f"學校：由 OpenStreetMap 取得 {len(out)} 所（覆蓋率與座標需抽查）")
    return out


# ---------- 3. 受體 ----------
def tm2_box_points(stacks, pts):
    """同本機批次程式（aermod_batch.py）：每根煙囪 TM2 座標 ±half_m（取整到 spacing）之正方形網格，
    各煙囪聯集去重；網格點落在 TM2 整百公尺（與 .TER 格點一致），再轉 UTM 給 AERMOD"""
    box = cfg["receptors"].get("tm2_box") or {}
    half, dx = float(box.get("half_m", 5000)), float(box.get("spacing", 100))
    r = lambda v: math.floor(v / dx + 0.5) * dx          # 同 aermod_batch.round100（四捨五入到 spacing）
    tm2 = set()
    for e, n in zip(stacks["tm2e"].values, stacks["tm2n"].values):
        xs = np.arange(r(e - half), r(e + half) + dx / 2, dx)
        ys = np.arange(r(n - half), r(n + half) + dx / 2, dx)
        for xe in xs:
            for yn in ys:
                tm2.add((round(float(xe), 1), round(float(yn), 1)))
    tm2 = sorted(tm2)
    ux, uy = co.tm2_to_utm.transform([t[0] for t in tm2], [t[1] for t in tm2])
    for (e, n), x, y in zip(tm2, ux, uy):
        pts.setdefault((round(x, 1), round(y, 1)), {"type": "grid", "spacing": dx, "tm2e": e, "tm2n": n})
    log.append(f"受體網格：TM2 正方形 ±{half:.0f} m、間距 {dx:.0f} m（同本機批次程式），{len(tm2)} 點")


def build_receptors(stacks, schools):
    pts = {}
    mode = cfg["receptors"].get("mode", "rings")
    if mode == "tm2_box":
        tm2_box_points(stacks, pts)
    centers = stacks.groupby("plant_id")[["x", "y"]].mean().values
    rings = cfg["receptors"]["rings"] if mode != "tm2_box" else (cfg["receptors"].get("extra_rings") or [])
    for cx, cy in centers:
        for rad_km, dx in rings:
            R = rad_km * 1000.0
            xs = np.arange(math.floor((cx - R) / dx) * dx, cx + R + dx, dx)
            ys = np.arange(math.floor((cy - R) / dx) * dx, cy + R + dx, dx)
            gx, gy = np.meshgrid(xs, ys)
            m = (gx - cx) ** 2 + (gy - cy) ** 2 <= R * R
            for x, y in zip(gx[m], gy[m]):
                pts.setdefault((round(x, 1), round(y, 1)), {"type": "grid", "spacing": dx})
    # 避免受體落在煙囪 exclude_m 內（tm2_box 模式預設 0＝不排除，同本機批次程式）
    sx, sy = stacks["x"].values, stacks["y"].values
    ex = float(cfg["receptors"].get("exclude_m", 0 if mode == "tm2_box" else 50))
    for k in list(pts):
        if ex > 0 and np.min((sx - k[0]) ** 2 + (sy - k[1]) ** 2) < ex ** 2:
            pts.pop(k)
    for i, s in enumerate(schools):
        x, y = co.ll_to_utm.transform(s["lon"], s["lat"])
        key = (round(x, 1), round(y, 1))
        while key in pts and pts[key]["type"] == "school":
            key = (key[0] + 0.1, key[1])
        pts[key] = {"type": "school", "school_idx": i}
        s["x"], s["y"] = key
        d = np.sqrt((sx - key[0]) ** 2 + (sy - key[1]) ** 2)
        s["dist_km"] = float(d.min() / 1000)
        s["beyond_valid"] = s["dist_km"] > cfg["receptors"]["aermod_valid_km"]
    rec = pd.DataFrame([{"x": k[0], "y": k[1], **v} for k, v in pts.items()])
    log.append(f"受體：網格 {int((rec.type == 'grid').sum())} 點、學校 {int((rec.type == 'school').sum())} 點")
    return rec


# ---------- 4. DEM 與 AERMAP ----------
def prepare_dem(stacks, rec):
    """依受體範圍組一張涵蓋全域、無缺值的 DEM（WGS84 經緯度、3 秒網格、Int16、無壓縮）給 AERMAP。
    海域等無資料處以 0 m 補齊，避免 AERMAP 出現「Domain/受體不在 DEM 內」錯誤。"""
    out = WORK / "dem"
    out.mkdir(exist_ok=True)
    xs = np.r_[rec.x.values, stacks.x.values]
    ys = np.r_[rec.y.values, stacks.y.values]
    lons, lats = co.utm_to_ll.transform([xs.min() - 3000, xs.max() + 3000, xs.min() - 3000, xs.max() + 3000],
                                        [ys.min() - 3000, ys.min() - 3000, ys.max() + 3000, ys.max() + 3000])
    lon0, lon1 = min(lons) - 0.05, max(lons) + 0.05
    lat0, lat1 = min(lats) - 0.05, max(lats) + 0.05
    user = sorted((ROOT / "data" / "dem").glob("*.tif"))
    srcs = []
    if user:
        srcs, label = user, "使用者提供 DEM"
    else:
        label = "Copernicus GLO-90"
        for la in range(math.floor(lat0), math.floor(lat1) + 1):
            for lo in range(math.floor(lon0), math.floor(lon1) + 1):
                name = f"Copernicus_DSM_COG_30_N{la:02d}_00_E{lo:03d}_00_DEM"
                dst = out / f"{name}.tif"
                if not dst.exists():
                    r = requests.get(f"https://copernicus-dem-90m.s3.amazonaws.com/{name}/{name}.tif", timeout=300)
                    if r.status_code in (403, 404):     # 全為海域的圖幅不存在
                        log.append(f"DEM 圖幅 N{la}E{lo} 不存在（海域），以 0 m 補齊")
                        continue
                    r.raise_for_status()
                    dst.write_bytes(r.content)
                srcs.append(dst)
    final = out / "dem_aermap.tif"
    if final.exists():
        final.unlink()
    cmd = ["gdalwarp", "-q", "-t_srs", "EPSG:4326", "-te", f"{lon0:.4f}", f"{lat0:.4f}", f"{lon1:.4f}", f"{lat1:.4f}",
           "-tr", str(1 / 1200), str(1 / 1200), "-r", "bilinear", "-ot", "Int16",
           "-srcnodata", "None", "-dstnodata", "None", "-wo", "INIT_DEST=0",
           "-co", "COMPRESS=NONE", "-co", "TILED=NO"] + [str(s) for s in srcs] + [str(final)]
    subprocess.run(cmd, check=True)
    log.append(f"地形：{label}（{len(srcs)} 個來源檔），合併範圍 {lon0:.2f}–{lon1:.2f}E、{lat0:.2f}–{lat1:.2f}N")
    return [final]


def write_aermap(stacks, rec, dem_files, nparts=None):
    """AERMAP 單執行緒很慢：受體切成多份（預設＝CPU 核心數），各自一個資料夾平行執行，最後再合併"""
    import os
    nparts = nparts or max(1, os.cpu_count() or 1)
    d = WORK / "aermap"
    d.mkdir(exist_ok=True)
    xs = np.r_[rec.x.values, stacks.x.values]
    ys = np.r_[rec.y.values, stacks.y.values]
    z = cfg["utm_zone"]
    head = ["CO STARTING", "   TITLEONE  Cement dioxin AERMAP", "   DATATYPE  NED"]
    head += [f"   DATAFILE  ../../dem/{f.name}" for f in dem_files]
    head += [f"   DOMAINXY  {xs.min() - 2000:.0f} {ys.min() - 2000:.0f} {z} {xs.max() + 2000:.0f} {ys.max() + 2000:.0f} {z}",
             f"   ANCHORXY  0 0 0 0 {z} 4", "   RUNORNOT  RUN", "CO FINISHED", "", "SO STARTING"]
    for _, s in stacks.iterrows():
        head.append(f"   LOCATION  {s.src_id}  POINT  {s.x:.1f}  {s.y:.1f}")
    head += ["SO FINISHED", "", "RE STARTING"]
    tail = ["RE FINISHED", "", "OU STARTING", "   RECEPTOR  receptors.rou", "   SOURCLOC  sources.sou",
            "OU FINISHED", ""]
    pts = [f"   DISCCART  {x:.1f}  {y:.1f}" for x, y in zip(rec.x, rec.y)]
    for old in d.glob("part*"):
        import shutil
        shutil.rmtree(old)
    for k in range(nparts):
        pd_ = d / f"part{k:02d}"
        pd_.mkdir()
        (pd_ / "aermap.inp").write_text("\n".join(head + pts[k::nparts] + tail), encoding="ascii")
    # 供快取判斷用：完整輸入（內容變了才重跑 AERMAP）
    (d / "aermap.inp").write_text("\n".join(head + pts + tail), encoding="ascii")
    log.append(f"AERMAP：受體 {len(pts)} 點分成 {nparts} 份平行計算")


def terrain_from_ter(stacks, rec):
    """用模式中心 .TER 取得高程，寫出與 AERMAP 相同格式的 receptors.rou／sources.sou"""
    from pyproj import Transformer
    from terrain_ter import TerSet
    ter_dir = ROOT / cfg.get("terrain", {}).get("ter_dir", "data/ter")
    ts = TerSet(ter_dir)
    if not ts.files:
        sys.exit(f"terrain.source 設為 ter，但 {ter_dir} 找不到任何 .TER 檔")
    to_tm2 = Transformer.from_crs(cfg["model_epsg"], 3826, always_xy=True)
    d = WORK / "aermap"
    d.mkdir(exist_ok=True)
    for f in d.glob("*"):
        if f.is_file():
            f.unlink()
    missing_rec, missing_src = set(), []
    lines = ["RE ELEVUNIT METERS"]
    e_all, n_all = to_tm2.transform(rec.x.values, rec.y.values)
    if "tm2e" in rec:   # tm2_box 網格點直接用原始 TM2（落在 .TER 格點上，與本機批次相同）
        m = rec["tm2e"].notna().values
        e_all, n_all = np.where(m, rec["tm2e"].values, e_all), np.where(m, rec["tm2n"].values, n_all)
    for (x, y, t), e, n in zip(zip(rec.x, rec.y, rec.type), e_all, n_all):
        zt, ht, code, ok = ts.sample(e, n)
        if not ok:
            missing_rec.add((code, t))
        lines.append(f"   DISCCART  {x:.2f}  {y:.2f}  {zt:.2f}  {ht:.2f}")
    (d / "receptors.rou").write_text("\n".join(lines) + "\n", encoding="ascii")
    src = ["SO ELEVUNIT METERS"]
    for _, s in stacks.iterrows():
        e, n = float(s.tm2e), float(s.tm2n)   # 直接用 Excel 的 TM2（避免 UTM 來回轉換誤差）
        zt, ht, code, ok = ts.sample(e, n)
        if not ok:
            missing_src.append(f"{s.plant_id}/{s.stack_no}（網格 {code}）")
        src.append(f"SO LOCATION  {s.src_id}  POINT  {s.x:.2f}  {s.y:.2f}  {zt:.2f}")
    if missing_src:
        sys.exit("煙囪所在網格缺 .TER 檔，請補上：" + "、".join(missing_src))
    (d / "sources.sou").write_text("\n".join(src) + "\n", encoding="ascii")
    (d / "use_ter").write_text("1", encoding="ascii")
    sea = sorted({c for c, t in missing_rec if t == "grid"})
    sch = sorted({c for c, t in missing_rec if t == "school"})
    log.append(f"地形：模式支援中心 .TER（{ter_dir.name} 內 {len(ts.files)} 檔，實際使用 "
               f"{sum(1 for v in ts.cache.values() if v is not None)} 格）")
    if sea:
        log.append(f"下列網格無 .TER 檔，視為海面（高程 0 m）：{'、'.join(sea)}")
    if sch:
        log.append(f"⚠ 有學校落在無 .TER 檔的網格（以 0 m 計，請確認）：{'、'.join(sch)}")
    (WORK / "ter_cells_missing.txt").write_text("\n".join(sorted({c for c, _ in missing_rec})), encoding="utf-8")


def step(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def main():
    step("1/5 讀取 Excel 排放源資料")
    rows = read_stacks()
    step(f"    讀到 {len(rows)} 列納入模擬；檢查缺漏並嘗試自動補值")
    rows, filled = fill_missing(rows, REQ, log)
    stacks, problems = finalize_stacks(rows)
    if problems:
        log.append("以下排放管道因缺資料未納入模擬：\n  - " + "\n  - ".join(problems))
    if stacks.empty:
        print("\n".join(log))
        sys.exit("沒有可模擬的排放源，請檢查 Excel。")
    step(f"2/5 排放源 {len(stacks)} 根煙囪；讀取學校清單並定位")
    schools = read_schools()
    step(f"3/5 建立受體（學校 {len(schools)} 所）")
    rec = build_receptors(stacks, schools)
    if cfg.get("terrain", {}).get("source", "aermap") == "ter":
        step(f"4/5 由模式中心 .TER 內插受體與煙囪高程（受體 {len(rec)} 點），不需執行 AERMAP")
        terrain_from_ter(stacks, rec)
        step("5/5 完成")
    else:
        step(f"4/5 準備地形 DEM（受體 {len(rec)} 點）")
        dem = prepare_dem(stacks, rec)
        step("5/5 寫出 AERMAP 輸入檔")
        write_aermap(stacks, rec, dem)
    stacks.to_csv(WORK / "stacks.csv", index=False, encoding="utf-8-sig")
    rec.to_csv(WORK / "receptors.csv", index=False)
    (WORK / "schools.json").write_text(json.dumps(schools, ensure_ascii=False), encoding="utf-8")
    (WORK / "filled.json").write_text(json.dumps(filled, ensure_ascii=False, indent=1), encoding="utf-8")
    (WORK / "prepare_log.txt").write_text(datetime.now().isoformat() + "\n" + "\n".join(log), encoding="utf-8")
    print("\n".join(log))


if __name__ == "__main__":
    main()
