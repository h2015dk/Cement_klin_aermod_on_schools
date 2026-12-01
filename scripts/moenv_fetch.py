"""向環境部抓取缺漏資料（自動抓取值一律標示待核）

1) 環境資料開放平臺 EMS_S_10「固定污染源戴奧辛、重金屬及氯化氫排放檢測資料」
   需 API 金鑰：GitHub repo → Settings → Secrets → MOENV_API_KEY
2) 固定污染源管理資訊公開平台 aodmis（前端為 JavaScript 單頁程式，以 Playwright
   渲染頁面並攔截背景 JSON；欄位對應為啟發式，結果必須人工確認）
"""
import json
import os
import re
import requests
from common import WORK

EMS_URL = "https://data.moenv.gov.tw/api/v2/ems_s_10"
AODMIS_URL = "https://aodmis.moenv.gov.tw/opendata/lv/{cno}/{lv}"

KEY_PATTERNS = {
    "height_m": [r"HEIGHT", r"高度"],
    "diam_m":   [r"DIAM", r"內徑", r"直徑", r"口徑"],
    "temp_c":   [r"TEMP", r"溫度"],
    "flow_nm3": [r"FLOW", r"流量"],
    "tm2e":     [r"TWD97_?X", r"TM2_?X", r"X_?97", r"座標X", r"X座標", r"橫座標"],
    "tm2n":     [r"TWD97_?Y", r"TM2_?Y", r"Y_?97", r"座標Y", r"Y座標", r"縱座標"],
    "stack_no": [r"CHIMNEY", r"^PNO$", r"POLNO", r"管道編號", r"煙道編號", r"排放管道"],
}


def fetch_ems_dioxin(cno, api_key, log):
    if not api_key:
        log.append(f"{cno}: 未設定 MOENV_API_KEY，略過 EMS_S_10")
        return []
    try:
        print(f"EMS_S_10 查詢 {cno}", flush=True)
        r = requests.get(EMS_URL, params={"api_key": api_key, "format": "json", "limit": 1000,
                                          "filters": f"ems_no,EQ,{cno}"}, timeout=30)
        r.raise_for_status()
        js = r.json()
        recs = js.get("records", js) if isinstance(js, dict) else js
    except Exception as e:  # noqa
        log.append(f"{cno}: EMS_S_10 讀取失敗 {e}")
        return []
    out = []
    for x in recs:
        low = {k.lower(): v for k, v in x.items()}
        if "戴奧辛" not in str(low.get("exam_item", "")) and "dioxin" not in str(low.get("exam_item", "")).lower():
            continue
        m = re.search(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", str(low.get("exam_value", "")))
        if not m:
            continue
        out.append({"cno": cno, "stack_no": str(low.get("emi_chimney", "")).strip(),
                    "test_date": str(low.get("exam_date", "")), "conc": float(m.group()),
                    "unit": low.get("exam_units", ""), "status": low.get("exam_status", "")})
    log.append(f"{cno}: EMS_S_10 取得戴奧辛檢測 {len(out)} 筆")
    return out


def _walk(obj, found, path=""):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                _walk(v, found, f"{path}/{k}")
            else:
                for field, pats in KEY_PATTERNS.items():
                    if any(re.search(p, str(k), re.I) for p in pats):
                        found.append({"field": field, "key": k, "value": v, "path": path})
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _walk(v, found, f"{path}[{i}]")


def fetch_aodmis(cno, log, levels=None):
    """回傳候選欄位列表；原始 JSON 與頁面文字存於 work/aodmis/ 供人工核對"""
    if os.environ.get("AODMIS_FETCH", "1") == "0":
        log.append("已設定 AODMIS_FETCH=0，略過 aodmis")
        return []
    levels = levels or [int(x) for x in os.environ.get("AODMIS_LEVELS", "1,2,3").split(",")]
    print(f"aodmis 抓取 {cno}（層級 {levels}，每頁最多 30 秒）", flush=True)
    outdir = WORK / "aodmis"
    outdir.mkdir(parents=True, exist_ok=True)
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log.append("未安裝 playwright，略過 aodmis")
        return []
    found = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        for lv in levels:
            captured = []

            def on_resp(resp):
                ct = resp.headers.get("content-type", "")
                if "json" in ct and "aodmis" in resp.url:
                    try:
                        captured.append({"url": resp.url, "json": resp.json()})
                    except Exception:  # noqa
                        pass
            page.on("response", on_resp)
            try:
                page.goto(AODMIS_URL.format(cno=cno, lv=lv), wait_until="domcontentloaded", timeout=30000)
                page.wait_for_timeout(5000)
                text = page.inner_text("body")
            except Exception as e:  # noqa
                log.append(f"{cno} lv{lv}: 頁面載入失敗 {e}")
                text = ""
            page.remove_listener("response", on_resp)
            (outdir / f"{cno}_lv{lv}.txt").write_text(text, encoding="utf-8")
            (outdir / f"{cno}_lv{lv}.json").write_text(json.dumps(captured, ensure_ascii=False, indent=1), encoding="utf-8")
            for c in captured:
                tmp = []
                _walk(c["json"], tmp)
                for t in tmp:
                    t.update(cno=cno, level=lv, url=c["url"])
                found += tmp
        browser.close()
    log.append(f"{cno}: aodmis 擷取候選欄位 {len(found)} 項（待核）")
    return found


def to_float(v):
    m = re.search(r"[-+]?\d*\.?\d+", str(v))
    return float(m.group()) if m else None


def fill_missing(stacks, need_cols, log):
    """stacks: list[dict]；對有缺欄且有管制編號的列嘗試補值，回傳 (stacks, 補值紀錄)"""
    api_key = os.environ.get("MOENV_API_KEY", "")
    filled = []
    by_cno = {}
    for s in stacks:
        miss = [c for c in need_cols if s.get(c) in (None, "")]
        if miss and s.get("cno"):
            by_cno.setdefault(s["cno"], []).append((s, miss))
    for cno, items in by_cno.items():
        ems = fetch_ems_dioxin(cno, api_key, log) if any("conc" in m for _, m in items) else []
        cand = fetch_aodmis(cno, log) if any(set(m) - {"conc"} for _, m in items) else []
        for s, miss in items:
            sno = str(s.get("stack_no") or "").upper()
            if "conc" in miss and ems:
                rows = [e for e in ems if not sno or e["stack_no"].upper() == sno] or ems
                best = max(rows, key=lambda e: e["test_date"])
                s["conc"], s["o2corr"] = best["conc"], "否"   # 公開資料多為校正值，需人工確認
                s["test_date"] = best["test_date"]
                filled.append({"cno": cno, "stack_no": sno, "field": "conc", "value": best["conc"],
                               "from": f"EMS_S_10 {best['test_date']} {best['unit']}", "status": "自動抓取待核"})
            for field in miss:
                if field == "conc":
                    continue
                vals = [c for c in cand if c["field"] == field]
                # 若候選帶有管道編號，優先同管道
                if sno:
                    same = [c for c in vals if sno in json.dumps(c, ensure_ascii=False).upper()]
                    vals = same or vals
                v = next((to_float(c["value"]) for c in vals if to_float(c["value"]) is not None), None)
                if v is not None:
                    s[field] = v
                    filled.append({"cno": cno, "stack_no": sno, "field": field, "value": v,
                                   "from": "aodmis 公開平台（啟發式對應）", "status": "自動抓取待核"})
    return stacks, filled
