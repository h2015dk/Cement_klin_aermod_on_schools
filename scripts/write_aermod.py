"""步驟 2：讀 AERMAP 結果，依（氣象站 × 年份）產生 AERMOD 輸入檔"""
import calendar
import glob
import json
import re
import shutil
import sys
import pandas as pd
from pathlib import Path
from common import ROOT, WORK, load_config

cfg = load_config()
stacks = pd.read_csv(WORK / "stacks.csv")
AM = WORK / "aermap"
RUNS = WORK / "runs"
RUNS.mkdir(exist_ok=True)

# 煙囪基地高程
src_z = {}
for line in (AM / "sources.sou").read_text(errors="ignore").splitlines():
    t = line.split()
    if len(t) >= 7 and t[0] == "SO" and t[1] == "LOCATION":
        src_z[t[2]] = float(t[6])
missing = set(stacks.src_id) - set(src_z)
if missing:
    sys.exit(f"AERMAP 未輸出排放源高程：{missing}")

plant_met = {p["id"]: p["met"] for p in cfg["plants"]}
stacks["met"] = stacks.plant_id.map(plant_met)
m1, m2 = min(cfg["months"]), max(cfg["months"])


def header_ids(sfc):
    h = open(sfc, errors="ignore").readline()
    ua = re.search(r"UA_ID:\s*(\S+)", h)
    sf = re.search(r"SF_ID:\s*(\S+)", h)
    return (sf.group(1) if sf else None), (ua.group(1) if ua else None)


def header_profbase(sfc):
    """SFC 第一行 **PROFBASE 數值（同本機批次 aermod_batch.sfc_header）；沒有則 None"""
    h = open(sfc, errors="ignore").readline().split()
    if "**PROFBASE" in h:
        try:
            return float(h[h.index("**PROFBASE") + 1])
        except (IndexError, ValueError):
            return None
    return None


def profbase_other_years(sfc, sf_id):
    """同圖幅其他年份 SFC 第一行、同地面站 SF_ID 的 PROFBASE，取最常見值（同 aermod_batch.profbase_fallback）"""
    tile = sfc.stem.rsplit("-", 1)[0].split("-")[-1]
    vals = []
    for f in sorted(sfc.parent.glob(f"*-{tile}-*.SFC")):
        if f == sfc:
            continue
        sf2, _ = header_ids(f)
        pb2 = header_profbase(f)
        if pb2 is not None and sf2 == sf_id:
            vals.append((pb2, f.name))
    if not vals:
        return None, None
    pbs = sorted({v[0] for v in vals})
    pb = max(pbs, key=lambda v: sum(1 for w in vals if w[0] == v))
    return pb, next(w[1] for w in vals if w[0] == pb)


def find_met(pattern, year):
    hits = sorted(glob.glob(str(ROOT / pattern.format(year=year))))
    hits = [h for h in hits if "_1." not in h] or hits   # 重複下載的 *_1 檔略過
    return Path(hits[0]) if hits else None


runs, log, missing_met = [], [], []
pb_table = {str(k): v for k, v in (cfg.get("station_profbase") or {}).items()}
for year in cfg["years"]:
    # 同一份氣象檔的廠區合併為一次模擬（避免重複執行、「全部廠」被重複加總）
    bucket = {}
    for met, g in stacks.groupby("met"):
        st = cfg["met_stations"][met]
        sfc, pfl = find_met(st["sfc"], year), find_met(st["pfl"], year)
        if not (sfc and pfl):
            missing_met.append(f"{', '.join(sorted(set(g.plant_id)))}（{st['name']}）{year} 年："
                               f"找不到 {st['sfc'].format(year=year)} 或對應 .PFL")
            continue
        bucket.setdefault((sfc, pfl), []).append(g)
    for (sfc, pfl), gs in bucket.items():
        g = pd.concat(gs)
        met = re.sub(r"[^0-9A-Za-z]+", "_", sfc.stem.rsplit("-", 1)[0]).strip("_") or "MET"
        sf_id, ua_id = header_ids(sfc)
        if not sf_id or not ua_id:
            sys.exit(f"{sfc.name} 檔頭讀不到 SF_ID／UA_ID")
        # PROFBASE 以本機批次程式為準：①SFC 第一行 → ②同圖幅其他年份 → ③config 表 → ④default
        profbase = header_profbase(sfc)
        if profbase is None:
            profbase, src = profbase_other_years(sfc, sf_id)
            if profbase is not None:
                log.append(f"注意：{sfc.name} 第一行沒有 PROFBASE，改用 {src} 的 {profbase} m")
        if profbase is None and sf_id in pb_table:
            profbase = pb_table[sf_id]
            log.append(f"注意：{sfc.name} 與同圖幅其他年份都沒有 PROFBASE，改用 config.yaml 的 {profbase} m")
        if profbase is None:
            profbase = pb_table.get("default", 0.0)
            log.append(f"警告：{sfc.name} 找不到 PROFBASE，暫用 default {profbase} m")
        d = RUNS / f"{met}_{year}"
        d.mkdir(exist_ok=True)
        shutil.copy(sfc, d / "met.sfc")
        shutil.copy(pfl, d / "met.pfl")
        lastday = calendar.monthrange(year, m2)[1]
        groups = {pid: list(gg.src_id) for pid, gg in g.groupby("plant_id")}
        L = ["CO STARTING", f"   TITLEONE  Cement dioxin {met} {year} M{m1:02d}-{m2:02d}",
             "   MODELOPT  DFAULT CONC", "   AVERTIME  1 24 PERIOD", "   POLLUTID  OTHER",
             "   RUNORNOT  RUN", "   ERRORFIL  errors.out", "CO FINISHED", "", "SO STARTING",
             "   ELEVUNIT  METERS"]
        for _, s in g.iterrows():
            L.append(f"   LOCATION  {s.src_id}  POINT  {s.x:.1f}  {s.y:.1f}  {src_z[s.src_id]:.1f}")
        for _, s in g.iterrows():
            L.append(f"   SRCPARAM  {s.src_id}  {s.q_gs:.6E}  {s.h:.2f}  {s.t_k:.2f}  {s.v:.3f}  {s.d:.3f}")
        L.append(f"   EMISUNIT  {float(cfg['emis_unit_factor']):.1E}  GRAMS/SEC  PG/M**3")
        for pid, ids in groups.items():
            assert len(pid) <= 8, f"廠區代碼 {pid} 超過 8 字元（AERMOD 群組名限制）"
            L.append(f"   SRCGROUP  {pid:<8s} {' '.join(ids)}")
        L += ["   SRCGROUP  ALL", "SO FINISHED", "", "RE STARTING", "   INCLUDED  ../../aermap/receptors.rou",
              "RE FINISHED", "", "ME STARTING", "   SURFFILE  met.sfc", "   PROFFILE  met.pfl",
              f"   SURFDATA  {sf_id}  {year}", f"   UAIRDATA  {ua_id}  {year}",
              f"   PROFBASE  {profbase}  METERS",
              f"   STARTEND  {year} {m1:02d} 01 01  {year} {m2:02d} {lastday:02d} 24", "ME FINISHED", "",
              "OU STARTING", "   RECTABLE  ALLAVE  FIRST"]
        for grp in list(groups) + ["ALL"]:
            L.append(f"   PLOTFILE  1  {grp}  FIRST  p1_{grp}.plt")
            L.append(f"   PLOTFILE  24  {grp}  FIRST  p24_{grp}.plt")
            L.append(f"   PLOTFILE  PERIOD  {grp}  pper_{grp}.plt")
        L += ["OU FINISHED", ""]
        (d / "aermod.inp").write_text("\n".join(L), encoding="ascii")
        runs.append({"dir": d.name, "met": met, "year": year, "groups": list(groups),
                     "sfc_file": sfc.name, "sf_id": sf_id, "ua_id": ua_id, "profbase": profbase})
        log.append(f"{'、'.join(groups)} {year}：{sfc.name}（地面站 {sf_id}、探空站 {ua_id}、PROFBASE {profbase} m）")

(WORK / "runs.json").write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "write_log.txt").write_text("\n".join(log), encoding="utf-8")
print("\n".join(log))
if missing_met:
    sys.exit("以下廠區缺氣象檔，請放入 data/met/ 或修正 config.yaml 網格代碼：\n  - " + "\n  - ".join(missing_met))
print(f"產生 {len(runs)} 組 AERMOD 輸入")
