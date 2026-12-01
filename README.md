# 宜花地區水泥業戴奧辛 AERMOD 最大著地濃度模擬

以 GitHub Actions 執行 US EPA AERMOD，模擬宜蘭縣、花蓮縣 6 家水泥廠戴奧辛之最大著地濃度，
評估兩縣全部學校受體，結果發布為 GitHub Pages 互動地圖。

## 一、第一次設定

1. 建立 repo，將本資料夾全部推上 `main`。
2. **Settings → Pages → Build and deployment → Source** 選 **GitHub Actions**。
3. （選用）**Settings → Secrets and variables → Actions** 新增 `MOENV_API_KEY`
   （環境部環境資料開放平臺 API 金鑰；用於缺戴奧辛濃度時查 EMS_S_10 檢測資料）。
4. 放入氣象檔（模式支援中心網格檔，原檔名即可）：見 `data/met/README.md`。
5. （選用）地形：`data/dem/` 放 WGS84 經緯度或 UTM 51N 的 GeoTIFF（例如內政部 20 m DEM 轉檔）；
   未放則自動下載 Copernicus GLO-90（90 m）。

## 二、每次執行

1. 填寫 `data/input/stack_data.xlsx`（樣板內有填寫說明）。
2. 推送後 Actions 自動執行；也可在 **Actions → AERMOD 戴奧辛模擬 → Run workflow** 手動執行。
3. 完成後到 Pages 網址查看地圖；原始 AERMOD 輸入／輸出檔在該次執行的 Artifacts（`aermod-work`）。

## 三、流程

| 步驟 | 腳本 | 內容 |
|---|---|---|
| 編譯 | `scripts/build_epa.sh` | 下載 EPA AERMOD、AERMAP 原始碼並以 gfortran 編譯（快取） |
| 前處理 | `scripts/prepare.py` | 讀 Excel → 缺資料向環境部抓取（標示待核）→ 排放率與流速 → 學校 → 受體網格 → DEM → AERMAP 輸入 |
| 地形 | AERMAP | 受體與煙囪基地高程、山丘高度尺度（結果快取） |
| 模擬 | `scripts/write_aermod.py` + AERMOD | 依「氣象站 × 年份」分組，各廠一個 SRCGROUP 加 ALL；1 小時、24 小時、期間平均 |
| 後處理 | `scripts/postprocess.py` | 解析 PLOTFILE → 濃度圖層、最大值位置與發生時刻風向、學校濃度表、靜態圖 |

## 四、計算方式

- 排放率（g-TEQ/s）＝ 實測濃度（ng-TEQ/Nm³）× 10⁻⁹ × 乾基排氣流量（Nm³/min）÷ 60
  - 濃度若為含氧校正值：實測濃度 ＝ 校正濃度 ×（21 − 實測O2）／（21 − 基準O2）
- 出口流速：未填實測值時，由乾基標準流量加回含水率、換算排氣溫度後除以出口截面積
- 輸出單位：`EMISUNIT 1.0E+12` → pg-TEQ/m³
- 同一管道多筆檢測：`config.yaml` 的 `emission_basis`（預設取排放率最大者）
- 「111–115年綜合」：短期值取五年最大、期間值取五年平均
- 「全部廠」跨氣象分區時：期間值直接加總；短期值為各分區最大值相加（保守上限）
- 風向：最大 1 小時值取該時刻 SFC 風向；最大 24 小時值取當日向量平均風並列逐時風

## 五、需查證／限制

- 模式支援中心氣象檔為 2018 年（107 年）代表年，與原規劃 111–115 年 1–2 月不同；若需逐年模擬須另以 AERMET 處理氣象資料。
- `config.yaml` 中各廠網格代碼為依約略廠址推估，PROFBASE 對照表數值需查證。
- 未納入建物下洗（無 BPIP 建物資料）；採鄉村模式。
- 距排放源超過 50 km 之學校仍計算，但已超出 AERMOD 一般建議適用距離，網頁會標註。
- 學校清單已填入 Excel（254 所）；未給座標者由程式依校名比對 OSM、再以 Nominatim 查地址或校名定位，定位方式顯示於網頁與學校總表，請抽查後把正確座標填回 Excel「學校清單」。
- aodmis 公開平台為 JavaScript 網頁，自動抓取採啟發式欄位對應，結果一律標示「自動抓取待核」。
- Copernicus 90 m DEM 在陡峭海岸山地解析度有限，正式成果建議改用 20 m DEM 並抽查 AERMAP 山丘高度。

## 六、重製 Excel 樣板

修改 `config.yaml` 的廠區後：`cd scripts && python make_template.py`
