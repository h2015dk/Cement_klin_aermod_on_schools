"""學校定位：Excel 未給座標的學校，先以校名比對 OpenStreetMap 學校圖徵，
失敗再用 Nominatim 查地址／校名。結果一律標示定位方式，供人工抽查。"""
import re
import time
import requests

TOWNS = ("宜蘭市 羅東鎮 蘇澳鎮 頭城鎮 礁溪鄉 壯圍鄉 員山鄉 冬山鄉 五結鄉 三星鄉 大同鄉 南澳鄉 "
         "花蓮市 鳳林鎮 玉里鎮 新城鄉 吉安鄉 壽豐鄉 光復鄉 豐濱鄉 瑞穗鄉 富里鄉 秀林鄉 萬榮鄉 卓溪鄉").split()
# 兩縣大致範圍（lon_min, lat_min, lon_max, lat_max），用來排除定位到外縣市的結果
BBOX = {"宜蘭縣": (121.30, 24.30, 122.00, 24.99), "花蓮縣": (120.98, 23.08, 121.75, 24.40)}
SUFFIX = [("國民中小學", "國中小"), ("國民小學", "國小"), ("國民中學", "國中"), ("女子高級中學", "女中"),
          ("高級中學", "高中"), ("高級中等學校", "高中"), ("高級工業職業學校", "高工"), ("高級商業職業學校", "高商"),
          ("高級農業職業學校", "高農"), ("高級商工職業學校", "商工"), ("高級工商職業學校", "工商"),
          ("高級海事水產職業學校", "海事"), ("高級家事商業職業學校", "家商"), ("中學", "中")]
UA = {"User-Agent": "aermod-cement-dioxin/1.0 (github actions; school geocoding)"}


def norm(name):
    n = re.sub(r"[（(].*?[)）]", "", str(name)).replace(" ", "")
    n = re.sub(r"^.*?財團法人", "", n)
    n = re.sub(r"^(花蓮縣|宜蘭縣)(?=立|私立|[^立])", "", n)
    n = re.sub(r"^立", "", n)
    n = re.sub(r"^(縣立|國立|私立|市立)", "", n)
    for t in TOWNS:
        if n.startswith(t) and len(n) > len(t) + 2:
            n = n[len(t):]
            break
    n = re.sub(r"附設(國中部|國小部)$", "", n)
    for a, b in SUFFIX:
        if n.endswith(a):
            n = n[: -len(a)] + b
            break
    return n


def inside(county, lon, lat):
    b = BBOX.get(county)
    return b is None or (b[0] <= lon <= b[2] and b[1] <= lat <= b[3])


def osm_schools(county, log):
    q = f"""[out:json][timeout:180];
area["name"="{county}"]["boundary"="administrative"]->.a;
nwr["amenity"~"^(school|kindergarten|college|university)$"]["name"](area.a);
out center tags;"""
    for url in ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"):
        try:
            print(f"  Overpass 查詢 {county}：{url}", flush=True)
            r = requests.post(url, data={"data": q}, timeout=150, headers=UA)
            r.raise_for_status()
            out = []
            for e in r.json()["elements"]:
                lat = e.get("lat") or e.get("center", {}).get("lat")
                lon = e.get("lon") or e.get("center", {}).get("lon")
                names = {e["tags"].get(k) for k in ("name", "name:zh", "official_name", "alt_name", "short_name")} - {None}
                if lat and lon:
                    out.append({"names": names, "lat": lat, "lon": lon})
            return out
        except Exception as ex:  # noqa
            log.append(f"Overpass {url} 失敗：{ex}")
    return []


NOMI = {"fail": 0, "off": False}


def nominatim(q, county):
    """單次查詢最多 20 秒；連續 5 次連線失敗或被拒就停用，避免整個前處理卡住"""
    if NOMI["off"]:
        return None
    b = BBOX[county]
    try:
        r = requests.get("https://nominatim.openstreetmap.org/search", headers=UA, timeout=20,
                         params={"q": q, "format": "json", "limit": 1, "countrycodes": "tw",
                                 "viewbox": f"{b[0]},{b[3]},{b[2]},{b[1]}", "bounded": 1})
        time.sleep(1.1)   # Nominatim 使用規範：每秒最多 1 次
        r.raise_for_status()
        NOMI["fail"] = 0
        js = r.json()
        if js:
            return float(js[0]["lon"]), float(js[0]["lat"])
    except Exception as ex:  # noqa
        NOMI["fail"] += 1
        print(f"  Nominatim 失敗（{NOMI['fail']}）：{ex}", flush=True)
        if NOMI["fail"] >= 5:
            NOMI["off"] = True
            print("  Nominatim 連續失敗 5 次，其餘學校不再查詢", flush=True)
    return None


def geocode_schools(schools, log):
    """schools: list of dict(name, county, addr, lon, lat)；就地補 lon/lat 與 geo 欄位"""
    todo = [s for s in schools if s.get("lon") is None]
    if not todo:
        return schools
    idx = {}
    for county in sorted({s["county"] for s in todo}):
        for f in osm_schools(county, log):
            for n in f["names"]:
                idx.setdefault((county, norm(n)), []).append(f)
    stat = {}
    print(f"學校定位：{len(todo)} 所需定位，OSM 校名索引 {len(idx)} 筆", flush=True)
    for k, s in enumerate(todo, 1):
        if k % 20 == 0:
            print(f"  定位進度 {k}/{len(todo)}", flush=True)
        key = (s["county"], norm(s["name"]))
        hit = [f for f in idx.get(key, []) if inside(s["county"], f["lon"], f["lat"])]
        if hit:
            s["lon"], s["lat"] = hit[0]["lon"], hit[0]["lat"]
            s["geo"] = "OSM校名比對" + ("（同名多筆，取第一筆）" if len({(h['lat'], h['lon']) for h in hit}) > 1 else "")
        else:
            res = None
            if s.get("addr"):
                res, s["geo"] = nominatim(s["addr"], s["county"]), "Nominatim地址"
            if not res:
                res, s["geo"] = nominatim(f"{s['name']} {s['county']}", s["county"]), "Nominatim校名"
            if res and inside(s["county"], *res):
                s["lon"], s["lat"] = res
            else:
                s["geo"] = "定位失敗"
        stat[s["geo"].split("（")[0]] = stat.get(s["geo"].split("（")[0], 0) + 1
    if NOMI["off"]:
        log.append("Nominatim 無法連線或被拒，部分學校未定位，請在 Excel 補座標")
    log.append("學校定位：" + "、".join(f"{k} {v} 所" for k, v in stat.items()) + "（請抽查，必要時把正確座標填回 Excel）")
    return schools
