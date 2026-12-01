"""產生 data/input/stack_data.xlsx 上傳樣板（重製樣板時執行）"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter
from openpyxl.comments import Comment
from common import STACK_COLUMNS, SCHOOL_COLUMNS, INPUT_XLSX, load_config

FONT = "微軟正黑體"
f_norm = Font(name=FONT, size=11)
f_bold = Font(name=FONT, size=11, bold=True)
f_head = Font(name=FONT, size=11, bold=True, color="FFFFFF")
f_ex = Font(name=FONT, size=11, italic=True, color="808080")
fill_head = PatternFill("solid", fgColor="1F4E78")
fill_req = PatternFill("solid", fgColor="C00000")
fill_calc_h = PatternFill("solid", fgColor="595959")
fill_input = PatternFill("solid", fgColor="FFF2CC")
fill_calc = PatternFill("solid", fgColor="EDEDED")
thin = Side(style="thin", color="BFBFBF")
border = Border(left=thin, right=thin, top=thin, bottom=thin)
wrap = Alignment(wrap_text=True, vertical="center", horizontal="center")

cfg = load_config()
plants = cfg["plants"]
N_ROWS = 40           # 預留可填列數（第 3 列起）
FIRST = 3             # 第 1 列表頭、第 2 列範例

wb = Workbook()

# ---------------- 填寫說明 ----------------
ws0 = wb.active
ws0.title = "填寫說明"
lines = [
    ("宜花水泥業戴奧辛 AERMOD 模擬 — 排放源資料上傳樣板", f_bold),
    ("", None),
    ("1. 檔案請存為 data/input/stack_data.xlsx 後推送到 repo，GitHub Actions 會自動執行模擬。", f_norm),
    ("2. 「排放源資料」工作表：一個排放管道一列；同一管道多次檢測可填多列（依 config.yaml emission_basis 取 max/latest/mean）。", f_norm),
    ("3. 淺黃色儲存格為填寫區；紅色表頭為必填；灰色欄為自動計算（供核對，模擬程式會重新計算）。", f_norm),
    ("4. 第 2 列為範例（灰色斜體、納入模擬=N），可保留或刪除，不會進入模擬。", f_norm),
    ("5. 座標請填 TWD97 二度分帶（TM2, 121 分帶）E、N，單位公尺。", f_norm),
    ("6. 排氣流量請填乾基標準狀態（0°C、1 atm）Nm³/min；排放率 = 實測濃度 × 乾基流量。", f_norm),
    ("7. 若濃度為含氧校正值，請填「是」並填校正基準 O2 與實測 O2，程式會回推實測濃度再計算排放率。", f_norm),
    ("8. 必填欄留空且有填管制編號時，程式會嘗試向環境部開放資料／固定污染源公開平台抓取；抓到的值一律標示「自動抓取待核」，請人工確認。", f_norm),
    ("9. 「學校清單」工作表：有填就用，留空才自動從 OpenStreetMap 抓。座標（TM2 或經緯度擇一）可留空，程式會依校名比對 OSM、再以地址查詢定位，並在網頁標示定位方式；定位有誤時把正確座標填回本表即可。", f_norm),
    ("", None),
    ("欄位說明", f_bold),
]
for i, (t, fnt) in enumerate(lines, 1):
    c = ws0.cell(row=i, column=1, value=t)
    if fnt:
        c.font = fnt
r0 = len(lines) + 1
for j, h in enumerate(["欄位", "必填", "說明"], 1):
    c = ws0.cell(row=r0, column=j, value=h)
    c.font, c.fill, c.border = f_head, fill_head, border
for k, (_, head, req, desc) in enumerate(STACK_COLUMNS, 1):
    for j, v in enumerate([head, "是" if req else "", desc], 1):
        c = ws0.cell(row=r0 + k, column=j, value=v)
        c.font, c.border = f_norm, border
ws0.column_dimensions["A"].width = 30
ws0.column_dimensions["B"].width = 8
ws0.column_dimensions["C"].width = 70

# ---------------- 排放源資料 ----------------
ws = wb.create_sheet("排放源資料")
calc_heads = ["[計算]實測濃度(ng/Nm³)", "[計算]排放率(g-TEQ/s)", "[計算]出口流速(m/s)", "[計算]採用流速(m/s)"]
ncol_in = len(STACK_COLUMNS)
for j, (_, head, req, desc) in enumerate(STACK_COLUMNS, 1):
    c = ws.cell(row=1, column=j, value=head)
    c.font, c.alignment, c.border = f_head, wrap, border
    c.fill = fill_req if req else fill_head
    if desc:
        c.comment = Comment(desc, "樣板")
for k, head in enumerate(calc_heads):
    c = ws.cell(row=1, column=ncol_in + 1 + k, value=head)
    c.font, c.alignment, c.border, c.fill = f_head, wrap, border, fill_calc_h
ws.row_dimensions[1].height = 48

col = {key: get_column_letter(i + 1) for i, (key, *_) in enumerate(STACK_COLUMNS)}
W, X, Y, Z = (get_column_letter(ncol_in + i) for i in range(1, 5))

example = {"use": "N", "plant_id": plants[0]["id"], "plant_name": "（範例）某水泥廠",
           "county": "花蓮縣", "cno": "X0000000", "stack_no": "P101", "process": "水泥旋窯",
           "test_date": "2026-03-15", "conc": 0.035, "o2corr": "否", "temp_c": 135,
           "flow_nm3": 5200, "h2o_pct": 9.5, "height_m": 85, "diam_m": 3.6,
           "tm2e": 312345, "tm2n": 2671234, "source": "範例", "note": "範例列，不納入模擬"}
prefill = {p["id"]: p for p in plants}

for r in range(2, FIRST + N_ROWS):
    for j, (key, *_) in enumerate(STACK_COLUMNS, 1):
        c = ws.cell(row=r, column=j)
        c.border = border
        c.font = f_ex if r == 2 else f_norm
        if r == 2:
            c.value = example.get(key)
        else:
            c.fill = fill_input
    # 預填 6 廠
    idx = r - FIRST
    if 0 <= idx < len(plants):
        p = plants[idx]
        ws.cell(row=r, column=1, value="Y")
        ws[f"{col['plant_id']}{r}"] = p["id"]
        ws[f"{col['plant_name']}{r}"] = p["name"]
        ws[f"{col['county']}{r}"] = p["county"]
        if p["id"] == "TCC_SA":
            ws[f"{col['cno']}{r}"] = "G3200778"   # 使用者提供
    I, J, K, L = col["conc"], col["o2corr"], col["o2_ref"], col["o2_meas"]
    M, N, O, P, R = col["temp_c"], col["flow_nm3"], col["h2o_pct"], col["vel_meas"], col["diam_m"]
    f = {
        W: f'=IF({I}{r}="","",IF({J}{r}="是",IF(OR({K}{r}="",{L}{r}=""),"缺O2",{I}{r}*(21-{L}{r})/(21-{K}{r})),{I}{r}))',
        X: f'=IF(OR({W}{r}="",{W}{r}="缺O2",{N}{r}=""),"",{W}{r}*1E-9*{N}{r}/60)',
        Y: f'=IF(OR({M}{r}="",{N}{r}="",{R}{r}=""),"",{N}{r}/60/(1-IF({O}{r}="",0,{O}{r})/100)*(273.15+{M}{r})/273.15/(PI()*{R}{r}^2/4))',
        Z: f'=IF({P}{r}<>"",{P}{r},{Y}{r})',
    }
    fmts = {W: "0.0000", X: "0.000E+00", Y: "0.00", Z: "0.00"}
    for cl, formula in f.items():
        c = ws[f"{cl}{r}"]
        c.value, c.fill, c.border, c.number_format = formula, fill_calc, border, fmts[cl]
        c.font = f_ex if r == 2 else f_norm
    ws[f"{col['test_date']}{r}"].number_format = "@"
    for k in ("tm2e", "tm2n"):
        ws[f"{col[k]}{r}"].number_format = "0"

last = FIRST + N_ROWS - 1
dv_yn = DataValidation(type="list", formula1='"Y,N"', allow_blank=True)
dv_sf = DataValidation(type="list", formula1='"是,否"', allow_blank=True)
dv_pid = DataValidation(type="list", formula1="=代碼!$A$2:$A$%d" % (len(plants) + 1), allow_blank=True)
dv_num = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True,
                        error="請輸入非負數值", showErrorMessage=True)
for dv in (dv_yn, dv_sf, dv_pid, dv_num):
    ws.add_data_validation(dv)
dv_yn.add(f"A2:A{last}")
dv_sf.add(f"{col['o2corr']}2:{col['o2corr']}{last}")
dv_pid.add(f"{col['plant_id']}2:{col['plant_id']}{last}")
for k in ("conc", "o2_ref", "o2_meas", "temp_c", "flow_nm3", "h2o_pct", "vel_meas", "height_m", "diam_m"):
    dv_num.add(f"{col[k]}2:{col[k]}{last}")

widths = {"use": 9, "plant_id": 10, "plant_name": 34, "county": 8, "cno": 11, "stack_no": 10,
          "process": 14, "test_date": 12, "source": 18, "note": 20}
for i, (key, *_) in enumerate(STACK_COLUMNS, 1):
    ws.column_dimensions[get_column_letter(i)].width = widths.get(key, 13)
for cl in (W, X, Y, Z):
    ws.column_dimensions[cl].width = 15
ws.freeze_panes = "C2"

# ---------------- 學校清單 ----------------
wsS = wb.create_sheet("學校清單")
for j, (_, head, req) in enumerate(SCHOOL_COLUMNS, 1):
    c = wsS.cell(row=1, column=j, value=head)
    c.font, c.border, c.alignment = f_head, border, wrap
    c.fill = fill_req if req else fill_head
ex = ["000000", "範例國小（範例列會被略過）", "國小", "宜蘭縣", "宜蘭縣某鄉某路1號", "", "", 121.7700, 24.6000, "範例", ""]
for j, v in enumerate(ex, 1):
    c = wsS.cell(row=2, column=j, value=v)
    c.font, c.border = f_ex, border
for r in range(3, 400):
    for j in range(1, len(SCHOOL_COLUMNS) + 1):
        c = wsS.cell(row=r, column=j)
        c.fill, c.border, c.font = fill_input, border, f_norm
for j, w in enumerate([10, 36, 10, 8, 34, 11, 11, 11, 11, 30, 30], 1):
    wsS.column_dimensions[get_column_letter(j)].width = w
wsS.freeze_panes = "A2"

# ---------------- 代碼 ----------------
wsC = wb.create_sheet("代碼")
for j, h in enumerate(["廠區代碼", "廠名", "縣市", "採用氣象站"], 1):
    c = wsC.cell(row=1, column=j, value=h)
    c.font, c.fill, c.border = f_head, fill_head, border
for i, p in enumerate(plants, 2):
    for j, v in enumerate([p["id"], p["name"], p["county"], cfg["met_stations"][p["met"]]["name"]], 1):
        c = wsC.cell(row=i, column=j, value=v)
        c.font, c.border = f_norm, border
wsC.cell(row=len(plants) + 3, column=1,
         value="廠區代碼與氣象站分派定義於 config.yaml；新增廠區請兩邊同步修改。").font = f_ex
for j, w in enumerate([10, 36, 8, 12], 1):
    wsC.column_dimensions[get_column_letter(j)].width = w

wb.active = 1
INPUT_XLSX.parent.mkdir(parents=True, exist_ok=True)
wb.save(INPUT_XLSX)
print("saved", INPUT_XLSX)
