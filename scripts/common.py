"""共用設定、欄位定義與座標工具"""
from pathlib import Path
import math
import yaml
from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
SITE = ROOT / "site"
INPUT_XLSX = ROOT / "data" / "input" / "stack_data.xlsx"

# (欄位鍵, Excel 表頭, 必填, 說明)
STACK_COLUMNS = [
    ("use",        "納入模擬(Y/N)",              True,  "Y 才會進入模擬；範例列請填 N"),
    ("plant_id",   "廠區代碼",                   True,  "下拉選單，對應 config.yaml plants.id"),
    ("plant_name", "公司及工廠名稱",             False, "參考用"),
    ("county",     "縣市",                       False, "宜蘭縣／花蓮縣"),
    ("cno",        "管制編號",                   False, "如 G3200778；缺資料時用來向環境部平台抓取"),
    ("stack_no",   "排放管道編號",               True,  "如 P101；同廠不可重複"),
    ("process",    "製程或設備",                 False, "如 水泥旋窯"),
    ("test_date",  "檢測日期",                   False, "YYYY-MM-DD（西元）"),
    ("conc",       "戴奧辛濃度(ng-TEQ/Nm³)",     True,  "檢測報告數值"),
    ("o2corr",     "濃度已含氧校正(是/否)",      True,  "「是」時須填校正基準 O2 與實測 O2"),
    ("o2_ref",     "含氧校正基準O2(%)",          False, "依該行業排放標準（需查證）"),
    ("o2_meas",    "實測O2(%)",                  False, "乾基"),
    ("temp_c",     "排氣溫度(°C)",               True,  ""),
    ("flow_nm3",   "排氣流量(Nm³/min,乾基)",     True,  "0°C、1 atm、乾基；換算排放率必需"),
    ("h2o_pct",    "排氣含水率(%)",              False, "未填以 0 計（計算流速會偏低）"),
    ("vel_meas",   "實測排氣流速(m/s)",          False, "有填則優先採用"),
    ("height_m",   "煙囪高度(m)",                True,  "離地高度"),
    ("diam_m",     "煙囪內徑(m)",                True,  "出口內徑"),
    ("tm2e",       "TM2E(m)",                    True,  "TWD97 二度分帶 E"),
    ("tm2n",       "TM2N(m)",                    True,  "TWD97 二度分帶 N"),
    ("source",     "資料來源",                   False, "如 115年定檢報告、許可證"),
    ("note",       "備註",                       False, ""),
]
SCHOOL_COLUMNS = [
    ("code", "學校代碼", False), ("name", "學校名稱", True), ("level", "學制", False), ("county", "縣市", True),
    ("addr", "地址", False), ("tm2e", "TM2E(m)", False), ("tm2n", "TM2N(m)", False),
    ("lon", "經度(WGS84)", False), ("lat", "緯度(WGS84)", False),
    ("source", "資料來源", False), ("note", "備註", False),
]


def load_config():
    with open(ROOT / "config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


class Coords:
    def __init__(self, cfg):
        ie, me = cfg["input_epsg"], cfg["model_epsg"]
        self.tm2_to_utm = Transformer.from_crs(ie, me, always_xy=True)
        self.utm_to_ll = Transformer.from_crs(me, 4326, always_xy=True)
        self.ll_to_utm = Transformer.from_crs(4326, me, always_xy=True)
        self.utm_to_merc = Transformer.from_crs(me, 3857, always_xy=True)
        self.merc_to_ll = Transformer.from_crs(3857, 4326, always_xy=True)


def stack_velocity(flow_nm3_min, temp_c, h2o_pct, diam_m, p_kpa=101.325):
    """由乾基標準流量換算出口實際流速 (m/s)"""
    q_dry_std = flow_nm3_min / 60.0
    q_wet_std = q_dry_std / (1 - (h2o_pct or 0) / 100.0)
    q_act = q_wet_std * (273.15 + temp_c) / 273.15 * 101.325 / p_kpa
    return q_act / (math.pi * diam_m ** 2 / 4.0)


def emission_rate_gs(conc_ng, o2corr, o2_ref, o2_meas, flow_nm3_min):
    """戴奧辛排放率 g-TEQ/s；含氧校正值先回推為實測濃度，再乘實測乾基流量"""
    c = conc_ng
    if o2corr:
        c = conc_ng * (21.0 - o2_meas) / (21.0 - o2_ref)
    return c * 1e-9 * flow_nm3_min / 60.0
