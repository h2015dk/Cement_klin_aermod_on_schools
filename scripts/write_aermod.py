"""步驟 2：讀 AERMAP 結果，依（氣象站 × 年份）產生 AERMOD 輸入檔"""
import calendar
import json
import re
import shutil
import sys
import pandas as pd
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


runs, log = [], []
for met, g in stacks.groupby("met"):
    st = cfg["met_stations"][met]
    for year in cfg["years"]:
        sfc = ROOT / st["sfc"].format(year=year)
        pfl = ROOT / st["pfl"].format(year=year)
        if not (sfc.exists() and pfl.exists()):
            log.append(f"缺 {st['name']} {year} 年氣象檔（{sfc.name}/{pfl.name}），略過")
            continue
        sf_id, ua_id = header_ids(sfc)
        sf_id, ua_id = sf_id or st["surf_id"], ua_id or st["ua_id"]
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
              f"   PROFBASE  {st['profbase_m']}  METERS",
              f"   STARTEND  {year} {m1:02d} 01 01  {year} {m2:02d} {lastday:02d} 24", "ME FINISHED", "",
              "OU STARTING"]
        for grp in list(groups) + ["ALL"]:
            L.append(f"   PLOTFILE  1  {grp}  1ST  p1_{grp}.plt")
            L.append(f"   PLOTFILE  24  {grp}  1ST  p24_{grp}.plt")
            L.append(f"   PLOTFILE  PERIOD  {grp}  pper_{grp}.plt")
        L += ["OU FINISHED", ""]
        (d / "aermod.inp").write_text("\n".join(L), encoding="ascii")
        runs.append({"dir": d.name, "met": met, "year": year, "groups": list(groups)})

(WORK / "runs.json").write_text(json.dumps(runs, ensure_ascii=False, indent=1), encoding="utf-8")
(WORK / "write_log.txt").write_text("\n".join(log), encoding="utf-8")
print("\n".join(log))
print(f"產生 {len(runs)} 組 AERMOD 輸入")
if not runs:
    sys.exit("沒有任何年份的氣象檔，請放入 data/met/")
