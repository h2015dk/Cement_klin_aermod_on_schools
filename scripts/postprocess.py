"""步驟 3：解析 AERMOD PLOTFILE → 各情境濃度圖、最大值與風向、學校濃度 → site/"""
import json
import math
import shutil
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import colors
from scipy.interpolate import LinearNDInterpolator
from scipy.spatial import cKDTree
from common import ROOT, WORK, SITE, load_config, Coords

plt.rcParams["font.sans-serif"] = ["Noto Sans CJK TC", "Noto Sans CJK JP", "Microsoft JhengHei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

cfg = load_config()
co = Coords(cfg)
UNIT = cfg["conc_unit"]
runs = json.loads((WORK / "runs.json").read_text(encoding="utf-8"))
rec = pd.read_csv(WORK / "receptors.csv")
stacks = pd.read_csv(WORK / "stacks.csv")
schools = json.loads((WORK / "schools.json").read_text(encoding="utf-8"))
plants_cfg = {p["id"]: p for p in cfg["plants"]}
NREC = len(rec)
key2idx = {(round(x, 1), round(y, 1)): i for i, (x, y) in enumerate(zip(rec.x, rec.y))}
school_idx = np.array([key2idx[(round(s["x"], 1), round(s["y"], 1))] for s in schools], dtype=int)
grid_mask = (rec.type == "grid").values

# 受體所屬縣市（依 data/county_yilan_hualien.geojson 縣界；海面受體不屬任何縣）
from matplotlib.path import Path as MplPath
COUNTIES = []
rec_county = np.array([""] * NREC, dtype=object)
_gj = ROOT / "data" / "county_yilan_hualien.geojson"
if _gj.exists():
    _ll = np.c_[co.utm_to_ll.transform(rec.x.values, rec.y.values)]
    for _f in json.loads(_gj.read_text(encoding="utf-8"))["features"]:
        _n = _f["properties"]["name"]
        COUNTIES.append(_n)
        _in = np.zeros(NREC, dtype=bool)
        for _poly in _f["geometry"]["coordinates"]:
            _in |= MplPath(_poly[0]).contains_points(_ll)
        rec_county[_in & (rec_county == "")] = _n
# 學校受體以 Excel「縣市」欄為準（風向盤取各縣「學校」最大濃度）
school_county = np.array([""] * NREC, dtype=object)
for _i, _s in zip(school_idx, schools):
    school_county[_i] = _s.get("county") or rec_county[_i]
COUNTIES = COUNTIES or sorted({c for c in school_county if c})
AVGS = {"1": "1小時最大值", "24": "24小時最大值", "PER": "1–2月平均值"}
DIRS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
DIRS_ZH = ["北", "北北東", "東北", "東北東", "東", "東南東", "東南", "南南東", "南", "南南西", "西南", "西南西",
           "西", "西北西", "西北", "北北西"]


def roc(y):
    return int(y) - 1911


def fmt_date(d):
    return f"{2000 + int(d[:2]) - 1911}年{d[2:4]}/{d[4:6]} {d[6:8]}時" if d else ""


def dir16(wd):
    i = int((wd % 360) / 22.5 + 0.5) % 16
    return DIRS[i], DIRS_ZH[i]


# ---------- 讀檔 ----------
def read_plot(path, short):
    vals = np.full(NREC, np.nan)
    dates = np.array([""] * NREC, dtype=object)
    for line in open(path, errors="ignore"):
        if line.startswith("*") or not line.strip():
            continue
        t = line.split()
        try:
            x, y, c = float(t[0]), float(t[1]), float(t[2])
        except ValueError:
            continue
        i = key2idx.get((round(x, 1), round(y, 1)))
        if i is None:
            continue
        vals[i] = c
        if short and len(t[-1]) == 8 and t[-1].isdigit():
            dates[i] = t[-1]
    return vals, dates


_sfc_cache = {}


def sfc_winds(run_dir):
    if run_dir not in _sfc_cache:
        w = {}
        with open(WORK / "runs" / run_dir / "met.sfc", errors="ignore") as f:
            f.readline()
            for line in f:
                t = line.split()
                if len(t) < 17:
                    continue
                yy, mm, dd, hh = (int(t[i]) for i in (0, 1, 2, 4))
                w[f"{yy % 100:02d}{mm:02d}{dd:02d}{hh:02d}"] = (float(t[15]), float(t[16]))
        _sfc_cache[run_dir] = w
    return _sfc_cache[run_dir]


def wind_info(run_dir, date, avg):
    """回傳最大值發生時的風速風向（氣象慣例：風的來向）"""
    if not run_dir or not date:
        return None
    w = sfc_winds(run_dir)
    if avg == "1":
        ws, wd = w.get(date, (None, None))
        if ws is None or ws >= 900 or wd >= 900 or ws <= 0:
            return {"date": date, "note": "該時刻為靜風或缺測"}
        e, z = dir16(wd)
        return {"date": date, "ws": round(ws, 2), "wd": round(wd, 1), "dir": e, "dir_zh": z}
    # 24 小時：日向量平均＋逐時
    day = date[:6]
    hrs, u, v = [], 0.0, 0.0
    for h in range(1, 25):
        ws, wd = w.get(f"{day}{h:02d}", (999, 999))
        ok = ws < 900 and wd < 900 and ws > 0
        hrs.append({"h": h, "ws": round(ws, 2) if ok else None, "wd": round(wd, 1) if ok else None})
        if ok:
            u += -ws * math.sin(math.radians(wd))
            v += -ws * math.cos(math.radians(wd))
    if u == 0 and v == 0:
        return {"date": date, "note": "全日靜風或缺測", "hourly": hrs}
    wd = (math.degrees(math.atan2(-u, -v)) + 360) % 360
    n = sum(1 for x in hrs if x["ws"] is not None)
    e, z = dir16(wd)
    return {"date": date, "ws": round(math.hypot(u, v) / n, 2), "wd": round(wd, 1), "dir": e, "dir_zh": z,
            "hourly": hrs, "note": "24小時向量平均風"}


# ---------- 組合情境 ----------
raw = {}   # (year, avg, grp) -> dict(vals, dates, run)
for r in runs:
    for grp in r["groups"] + ["ALL"]:
        for avg in AVGS:
            p = WORK / "runs" / r["dir"] / (f"pper_{grp}.plt" if avg == "PER" else f"p{avg}_{grp}.plt")
            if not p.exists():
                print("缺輸出", p)
                continue
            vals, dates = read_plot(p, avg != "PER")
            key = (r["year"], avg, grp if grp != "ALL" else f"ALL@{r['met']}")
            raw[key] = {"vals": vals, "dates": dates, "run": np.array([r["dir"]] * NREC, dtype=object)}

years = sorted({r["year"] for r in runs})
ALL_LABEL = (f"{roc(years[0])}–{roc(years[-1])}年綜合" if len(years) > 1 else f"{roc(years[0])}年") if years else ""
plant_ids = [p["id"] for p in cfg["plants"] if p["id"] in set(stacks.plant_id)]
mets = sorted({r["met"] for r in runs})
scen = {}
notes = []
for y in years:
    for avg in AVGS:
        for pid in plant_ids:
            if (y, avg, pid) in raw:
                scen[(str(y), avg, pid)] = raw[(y, avg, pid)]
        parts = [raw[(y, avg, f"ALL@{m}")] for m in mets if (y, avg, f"ALL@{m}") in raw]
        if not parts:
            continue
        V = np.vstack([p["vals"] for p in parts])
        k = np.nanargmax(np.where(np.isnan(V), -1, V), axis=0)
        cols = np.arange(NREC)
        scen[(str(y), avg, "ALL")] = {
            "vals": np.nansum(V, axis=0),   # 期間平均：可直接相加；短期：各氣象群組最大值相加（保守上限）
            "dates": np.vstack([p["dates"] for p in parts])[k, cols],
            "run": np.vstack([p["run"] for p in parts])[k, cols]}
for y in years:
    covered = {p for r in runs if r["year"] == y for p in r["groups"]}
    lack = [p for p in plant_ids if p not in covered]
    if lack:
        notes.append(f"{roc(y)}年缺 {'、'.join(plants_cfg[p]['name'] for p in lack)} 之氣象檔，該年「全部廠」未含這些廠。")
if len(mets) > 1:
    notes.append("「全部廠」之短期（1小時、24小時）值為各氣象檔分組最大值相加之保守上限；"
                 "期間平均值為直接加總。（推論：不同氣象站之最大值未必同時發生）")
for avg in AVGS:
    for grp in plant_ids + ["ALL"]:
        items = [(y, scen[(str(y), avg, grp)]) for y in years if (str(y), avg, grp) in scen]
        if not items:
            continue
        V = np.vstack([it["vals"] for _, it in items])
        if avg == "PER":
            scen[("ALL", avg, grp)] = {"vals": np.nanmean(V, axis=0), "dates": np.array([""] * NREC, dtype=object),
                                      "run": np.array([""] * NREC, dtype=object)}
        else:
            k = np.nanargmax(np.where(np.isnan(V), -1, V), axis=0)
            cols = np.arange(NREC)
            scen[("ALL", avg, grp)] = {"vals": V[k, cols],
                                      "dates": np.vstack([it["dates"] for _, it in items])[k, cols],
                                      "run": np.vstack([it["run"] for _, it in items])[k, cols]}

# ---------- 圖層影像 ----------
if SITE.exists():
    shutil.rmtree(SITE)
(SITE / "data" / "scen").mkdir(parents=True)
(SITE / "img").mkdir()
(SITE / "maps").mkdir()
shutil.copy(ROOT / "web" / "index.html", SITE / "index.html")

gx_m, gy_m = co.utm_to_merc.transform(rec.x.values[grid_mask], rec.y.values[grid_mask])
pad = 500
X0, X1, Y0, Y1 = gx_m.min() - pad, gx_m.max() + pad, gy_m.min() - pad, gy_m.max() + pad
RES = 150.0
nx, ny = int((X1 - X0) / RES), int((Y1 - Y0) / RES)
PX, PY = np.meshgrid(X0 + (np.arange(nx) + 0.5) * RES, Y1 - (np.arange(ny) + 0.5) * RES)
tree = cKDTree(np.c_[gx_m, gy_m])
dist, _ = tree.query(np.c_[PX.ravel(), PY.ravel()])
OUTSIDE = (dist > 1600).reshape(PX.shape)
from scipy.spatial import Delaunay
TRI = Delaunay(np.c_[gx_m, gy_m])
lon0, lat0 = co.merc_to_ll.transform(X0, Y0)
lon1, lat1 = co.merc_to_ll.transform(X1, Y1)
BOUNDS = [[lat0, lon0], [lat1, lon1]]
CMAP = matplotlib.colormaps["turbo"]


def _round_up(v):
    return 10 ** math.ceil(math.log10(v)) if v > 0 else 1.0


# 圖例上下限：所有情境（年份 × 平均時間 × 排放源）共用一組，方便互相比較
# 上限＝所有情境最大值進位到 10 的次方；下限＝各情境「最大值進位÷10⁴」中最小者（各情境可上色範圍不會比各自圖例時少）
# config.yaml 的 legend.vmin／legend.vmax 有填數字時以設定為準
_scen_max = [float(np.nanmax(v["vals"][grid_mask])) for v in scen.values()]
_scen_max = [m for m in _scen_max if np.isfinite(m) and m > 0] or [1.0]
_leg = cfg.get("legend") or {}
G_VMAX = float(_leg["vmax"]) if _leg.get("vmax") else _round_up(max(_scen_max))
G_VMIN = float(_leg["vmin"]) if _leg.get("vmin") else min(_round_up(m) / 1e4 for m in _scen_max)
# 網頁圖層以「數值編碼 PNG」輸出：log10(濃度) 線性對應到 16 位元（R 高位、G 低位），由網頁依使用者選的上下限即時上色
ENC_LO, ENC_HI = -12.0, 3.0
print(f"圖例（全情境共用）：{G_VMIN:.0e} ～ {G_VMAX:.0e} {UNIT}")


def vscale(avg, grp):
    return G_VMIN, G_VMAX


def raster(vals, vmin, vmax):
    v = vals[grid_mask]
    lv = np.log10(np.clip(np.nan_to_num(v, nan=10 ** ENC_LO), 10 ** ENC_LO, None))   # 0 濃度視為 1e-12
    Z = LinearNDInterpolator(TRI, lv)(PX, PY)
    Z[OUTSIDE] = np.nan
    return Z


def save_encoded(Z, path):
    """透明＝計算範圍外；其餘像素 RGB 存 log10 濃度（16 位元），alpha 固定 255 以免瀏覽器預乘失真"""
    q = np.clip((np.nan_to_num(Z, nan=ENC_LO) - ENC_LO) / (ENC_HI - ENC_LO), 0, 1)
    q = np.rint(q * 65535).astype(np.uint32)
    img = np.zeros(Z.shape + (4,), dtype=np.uint8)
    img[..., 0] = q >> 8
    img[..., 1] = q & 255
    img[..., 3] = np.where(np.isnan(Z), 0, 255)
    plt.imsave(path, img)


def save_overlay(Z, vmin, vmax, path):
    norm = colors.Normalize(math.log10(vmin), math.log10(vmax))
    rgba = CMAP(norm(np.nan_to_num(Z, nan=-99)))
    alpha = np.where(np.isnan(Z) | (Z < math.log10(vmin)), 0, 0.62)
    rgba[..., 3] = alpha
    plt.imsave(path, rgba)


meta_scen = []
summary_rows = []
for (yk, avg, grp), s in scen.items():
    vmin, vmax = vscale(avg, grp)
    vals = s["vals"]
    i = int(np.nanargmax(vals))
    mx, my = rec.x[i], rec.y[i]
    lon, lat = co.utm_to_ll.transform(mx, my)
    run = s["run"][i] if s["run"][i] else None
    date = s["dates"][i] or None
    w = wind_info(run, date, avg) if avg != "PER" else None
    yr_of_max = int(run.split("_")[-1]) if run else None
    # 距最近排放源
    d = np.hypot(stacks.x - mx, stacks.y - my)
    near = stacks.loc[d.idxmin()]
    mxinfo = {"value": float(vals[i]), "lat": lat, "lon": lon, "receptor_type": rec.type[i],
              "nearest_plant": near.plant_id, "dist_km": round(float(d.min()) / 1000, 2),
              "year": yr_of_max, "year_roc": roc(yr_of_max) if yr_of_max else None, "wind": w}
    if rec.type[i] == "school":
        mxinfo["school"] = schools[int(rec.school_idx[i])]["name"]
    county_max = []
    for cn in COUNTIES:
        m_ = (school_county == cn) & ~np.isnan(vals)
        if not m_.any():
            continue
        j = int(np.flatnonzero(m_)[np.argmax(vals[m_])])
        lo_, la_ = co.utm_to_ll.transform(rec.x[j], rec.y[j])
        run_j = s["run"][j] or None
        date_j = s["dates"][j] or None
        dj = np.hypot(stacks.x - rec.x[j], stacks.y - rec.y[j])
        cm = {"county": cn, "value": float(vals[j]), "lat": la_, "lon": lo_,
              "nearest_plant": stacks.loc[dj.idxmin()].plant_id, "dist_km": round(float(dj.min()) / 1000, 2),
              "wind": wind_info(run_j, date_j, avg) if avg != "PER" else None}
        if rec.type[j] == "school":
            cm["school"] = schools[int(rec.school_idx[j])]["name"]
        county_max.append(cm)
        wj = cm["wind"] or {}
        summary_rows.append({"年份": ALL_LABEL if yk == "ALL" else f"{roc(yk)}年", "平均時間": AVGS[avg],
                             "排放源": ("全部廠" if grp == "ALL" else plants_cfg[grp]["name"]) + f"｜{cn}學校最大",
                             f"最大著地濃度({UNIT})": cm["value"], "發生位置經度": round(lo_, 5),
                             "發生位置緯度": round(la_, 5), "距最近排放源(km)": cm["dist_km"],
                             "發生時間(YYMMDDHH)": date_j or "", "風向(來向,度)": wj.get("wd", ""),
                             "風向": wj.get("dir_zh", ""), "風速(m/s)": wj.get("ws", "")})
    tag = f"{yk}_{avg}_{grp}"
    Z = raster(vals, vmin, vmax)
    save_encoded(Z, SITE / "img" / f"{tag}.png")
    sch_vals = vals[school_idx]
    sch_dates = s["dates"][school_idx]
    js = {"key": tag, "year": yk, "avg": avg, "grp": grp, "vmin": vmin, "vmax": vmax, "max": mxinfo,
          "image": f"img/{tag}.png", "bounds": BOUNDS, "county_max": county_max,
          "schools": [None if np.isnan(v) else float(v) for v in sch_vals],
          "school_dates": [str(x) for x in sch_dates]}
    (SITE / "data" / "scen" / f"{tag}.json").write_text(json.dumps(js, ensure_ascii=False), encoding="utf-8")
    meta_scen.append(tag)
    summary_rows.append({"年份": ALL_LABEL if yk == "ALL" else f"{roc(yk)}年", "平均時間": AVGS[avg],
                         "排放源": "全部廠" if grp == "ALL" else plants_cfg[grp]["name"],
                         f"最大著地濃度({UNIT})": vals[i], "發生位置經度": round(lon, 5), "發生位置緯度": round(lat, 5),
                         "距最近排放源(km)": mxinfo["dist_km"], "發生時間(YYMMDDHH)": date or "",
                         "風向(來向,度)": (w or {}).get("wd", ""), "風向": (w or {}).get("dir_zh", ""),
                         "風速(m/s)": (w or {}).get("ws", "")})

# ---------- 靜態圖（全部廠，每年 × 每種平均時間）----------
try:
    import contextily as cx
except ImportError:
    cx = None
pl_merc = {pid: co.utm_to_merc.transform(g.x.mean(), g.y.mean()) for pid, g in stacks.groupby("plant_id")}
sc_merc = np.array([co.utm_to_merc.transform(s["x"], s["y"]) for s in schools]) if schools else np.zeros((0, 2))
for (yk, avg, grp), s in scen.items():
    if grp != "ALL":
        continue
    vmin, vmax = vscale(avg, grp)
    Z = raster(s["vals"], vmin, vmax)
    fig, ax = plt.subplots(figsize=(8, 11), dpi=130)
    ax.set_xlim(X0, X1)
    ax.set_ylim(Y0, Y1)
    if cx:
        # CartoDB 已改為需 API 金鑰（圖面會出現 API KEY REQUIRED 浮水印），改用免金鑰的 Esri 灰階底圖，失敗再用 OSM
        for src in (cx.providers.Esri.WorldGrayCanvas, cx.providers.OpenStreetMap.Mapnik):
            try:
                cx.add_basemap(ax, crs="EPSG:3857", source=src, attribution_size=5)
                break
            except Exception as ex:  # noqa
                print("底圖下載失敗，改試下一個：", str(ex)[:100])
    norm = colors.Normalize(math.log10(vmin), math.log10(vmax))
    Zm = np.ma.masked_where(np.isnan(Z) | (Z < math.log10(vmin)), Z)
    im = ax.imshow(Zm, extent=[X0, X1, Y0, Y1], cmap=CMAP, norm=norm, alpha=0.65, zorder=2)
    inb = (sc_merc[:, 0] > X0) & (sc_merc[:, 0] < X1) & (sc_merc[:, 1] > Y0) & (sc_merc[:, 1] < Y1)
    ax.scatter(sc_merc[inb, 0], sc_merc[inb, 1], s=7, c="#1f4e79", marker="o", zorder=3, label="學校")
    for pid, (x, y) in pl_merc.items():
        ax.scatter([x], [y], s=110, marker="^", c="k", edgecolors="w", zorder=4)
        ax.annotate(plants_cfg[pid]["name"].replace("股份有限公司", ""), (x, y), xytext=(6, 4),
                    textcoords="offset points", fontsize=7, zorder=5,
                    bbox=dict(boxstyle="round,pad=0.2", fc="w", alpha=0.75, lw=0))
    i = int(np.nanargmax(s["vals"]))
    mx, my = co.utm_to_merc.transform(rec.x[i], rec.y[i])
    ax.scatter([mx], [my], s=220, marker="*", c="red", edgecolors="k", zorder=6, label="最大濃度點")
    js = json.loads((SITE / "data" / "scen" / f"{yk}_{avg}_{grp}.json").read_text(encoding="utf-8"))
    w = js["max"].get("wind")
    sub = ""
    if w and w.get("wd") is not None:
        L = 8000
        to = math.radians((w["wd"] + 180) % 360)          # 下風方向
        dx, dy = L * math.sin(to), L * math.cos(to)
        ax.annotate("", xy=(mx + dx / 2, my + dy / 2), xytext=(mx - dx / 2, my - dy / 2),
                    arrowprops=dict(arrowstyle="-|>", lw=2.5, color="crimson"), zorder=7)
        ax.annotate(f"風向 {w['dir_zh']}", (mx + dx / 2, my + dy / 2), xytext=(6, -10), textcoords="offset points",
                    fontsize=8, color="crimson", zorder=7)
        sub = f"｜風向 {w['dir_zh']}（{w['wd']:.0f}°）風速 {w['ws']} m/s｜{fmt_date(w['date'])}"
    cb = fig.colorbar(im, ax=ax, shrink=0.55, pad=0.02)
    ticks = np.arange(math.log10(vmin), math.log10(vmax) + 0.01)
    cb.set_ticks(ticks)
    cb.set_ticklabels([f"{10 ** t:.0e}" for t in ticks])
    cb.set_label(UNIT)
    ylab = ALL_LABEL if yk == "ALL" else f"{roc(yk)}年"
    ax.set_title(f"水泥業戴奧辛 {AVGS[avg]}｜{ylab} 1–2月｜全部廠\n最大 {js['max']['value']:.3e} {UNIT}{sub}",
                 fontsize=10)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.legend(loc="lower left", fontsize=8)
    fig.tight_layout()
    fig.savefig(SITE / "maps" / f"{yk}_{avg}_ALL.png")
    plt.close(fig)

# ---------- 學校總表 ----------
tab = pd.DataFrame([{"學校代碼": s.get("code", ""), "學校": s["name"], "學制": s["level"], "縣市": s["county"],
                     "地址": s.get("addr", ""), "經度": round(s["lon"], 5), "緯度": round(s["lat"], 5),
                     "定位方式": s.get("geo", ""), "距最近排放源(km)": round(s["dist_km"], 2),
                     "超出AERMOD建議範圍": "是" if s["beyond_valid"] else ""} for s in schools])
for (yk, avg, grp), s in sorted(scen.items(), key=lambda kv: (kv[0][2] != "ALL", kv[0][0], kv[0][1])):
    if grp != "ALL":
        continue
    lab = (ALL_LABEL if yk == "ALL" else f"{roc(yk)}年") + AVGS[avg]
    tab[f"{lab}({UNIT})"] = s["vals"][school_idx]
    if avg == "PER":
        continue
    # 短期最大值：附上發生時間與當時風向風速（1小時取該時刻；24小時取當日向量平均風）
    t_col, d_col, z_col, w_col = [], [], [], []
    for i in school_idx:
        run, date = s["run"][i] or None, s["dates"][i] or None
        w = wind_info(run, date, avg) or {}
        t_col.append(fmt_date(date) if date else "")
        d_col.append(w.get("wd", ""))
        z_col.append(w.get("dir_zh", "") or w.get("note", ""))
        w_col.append(w.get("ws", ""))
    tab[f"{lab}發生時間"] = t_col
    tab[f"{lab}風向(來向,度)"] = d_col
    tab[f"{lab}風向"] = z_col
    tab[f"{lab}風速(m/s)"] = w_col
tab.to_csv(SITE / "data" / "schools_all_plants.csv", index=False, encoding="utf-8-sig")
pd.DataFrame(summary_rows).to_csv(SITE / "data" / "max_summary.csv", index=False, encoding="utf-8-sig")

# ---------- meta ----------
filled = json.loads((WORK / "filled.json").read_text(encoding="utf-8")) if (WORK / "filled.json").exists() else []
logs = []
for f in ("prepare_log.txt", "write_log.txt"):
    if (WORK / f).exists():
        logs += (WORK / f).read_text(encoding="utf-8").splitlines()
meta = {
    "title": cfg["project_title"], "unit": UNIT, "avgs": AVGS,
    "legend": {"vmin": G_VMIN, "vmax": G_VMAX}, "enc": {"lo": ENC_LO, "hi": ENC_HI},
    "years": ([{"key": str(y), "label": f"{roc(y)}年"} for y in years] + [{"key": "ALL", "label": ALL_LABEL}])
             if len(years) > 1 else [{"key": str(years[0]), "label": f"{roc(years[0])}年"}],
    "groups": [{"key": "ALL", "label": "全部廠"}] + [{"key": p, "label": plants_cfg[p]["name"]} for p in plant_ids],
    "plants": [{"id": pid, "name": plants_cfg[pid]["name"], "met": cfg["met_stations"][plants_cfg[pid]["met"]]["name"],
                "stacks": [{k: (None if (isinstance(v, float) and math.isnan(v)) else v)
                            for k, v in r.items() if k in ("stack_no", "lat", "lon", "q_gs", "h", "t_k", "v", "d",
                                                           "conc", "o2corr", "test_date", "vel_source", "n_tests")}
                           for _, r in g.iterrows()]}
               for pid, g in stacks.groupby("plant_id", sort=False)],
    "schools": [{k: s.get(k, "") for k in ("code", "name", "level", "county", "addr", "lat", "lon", "geo",
                                         "dist_km", "beyond_valid")} for s in schools],
    "met_files": [{"run": r["dir"], "sfc": r.get("sfc_file"), "sf_id": r.get("sf_id"), "ua_id": r.get("ua_id"),
                   "profbase": r.get("profbase")} for r in runs],
    "scenarios": meta_scen, "filled": filled, "notes": notes, "logs": logs,
}
(SITE / "data" / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
print(f"完成：{len(meta_scen)} 個情境")
