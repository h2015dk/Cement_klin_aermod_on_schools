# 宜花地區水泥業戴奧辛 AERMOD 最大著地濃度模擬

以 GitHub Actions 執行 US EPA AERMOD，模擬宜蘭縣、花蓮縣 6 家水泥廠戴奧辛之最大著地濃度，
受體為兩縣全部學校（254 所），結果發布為 GitHub Pages 互動地圖。

## 🌐 模擬結果網頁

**https://h2015dk.github.io/Cement_klin_aermod_on_schools/**

- 網址以 repo 的 **Settings → Pages** 頁面上方顯示者為準。
- 每次 workflow 執行成功後自動更新；瀏覽器若顯示舊結果請按 `Ctrl + F5`。

網頁功能：切換年份（111、112、113 年及綜合）、平均時間（1 小時最大、24 小時最大、1–2 月平均）、
各廠／全部廠；標示水泥廠、學校、最大濃度點與當時風向；學校濃度排名；下載 CSV 與靜態圖。

## 模擬範圍

| 項目 | 內容 |
|---|---|
| 排放源 | 亞泥花蓮、台泥和平、潤泰冬山、台泥蘇澳、信大南聖湖、幸福東澳 |
| 污染物 | 戴奧辛（輸出單位 pg-TEQ/m³） |
| 期間 | 111–113 年（2022–2024）各年 1～2 月逐時 |
| 氣象 | 環境部空氣品質模式支援中心 AERMOD 網格氣象檔（見 `data/met/README.md`） |
| 地形 | 環境部模式支援中心 .TER（`data/ter/`，免跑 AERMAP）；亦可改回 AERMAP＋DEM（`config.yaml` → `terrain.source`） |
| 受體 | 各廠周圍巢狀網格（200 m／500 m／1 km）＋兩縣全部學校 |

## 第一次設定

1. 推送本資料夾全部內容到 `main`。
   **注意隱藏資料夾**：`.github/workflows/aermod.yml` 與 `.gitignore` 以點開頭，網頁拖曳上傳容易漏掉，
   缺 `.github` 則 workflow 不會出現。
2. **Settings → Pages → Build and deployment → Source** 選 **GitHub Actions**。
3. （選用）**Settings → Secrets and variables → Actions** 新增 `MOENV_API_KEY`
   （環境部環境資料開放平臺 API 金鑰，缺戴奧辛濃度時查 EMS_S_10 檢測資料用）。
4. 放入氣象檔：見 `data/met/README.md`。
6. 填寫 `data/input/stack_data.xlsx`（樣板內附填寫說明）。

## 每次執行

- 推送 `data/input/`、`data/met/`、`config.yaml`、`scripts/`、`web/` 任一變更即自動執行；
  也可在 **Actions → AERMOD 戴奧辛模擬 → Run workflow** 手動執行。
- 執行約數十分鐘（首次需編譯 AERMOD／AERMAP，之後快取）。
- 原始 AERMOD 輸入／輸出檔在該次執行頁面下方 **Artifacts → aermod-work**（保存 30 天）。

## 上傳大量檔案

GitHub 網頁上傳限制單檔 25 MB、一次 100 個檔；超過或被拒時改用 push：

- **GitHub Desktop**（免指令）：Clone repository → 把檔案複製到本機 repo 資料夾 → Commit to main → Push origin。
- **命令提示字元**（需安裝 Git）：
  ```
  git clone https://github.com/h2015dk/Cement_klin_aermod_on_schools.git
  cd Cement_klin_aermod_on_schools
  copy "C:\Users\7162\Downloads\AERMOD_2018-2024\水泥窯使用\*.SFC" data\met\
  copy "C:\Users\7162\Downloads\AERMOD_2018-2024\水泥窯使用\*.PFL" data\met\
  git add data/met
  git commit -m "新增氣象檔"
  git push
  ```
- 批次刪除：網頁進入資料夾 →「⋯」→ **Delete directory**；只刪部分檔案用 `https://github.dev/h2015dk/Cement_klin_aermod_on_schools`。

## 資料夾結構

```
.github/workflows/aermod.yml   GitHub Actions 流程
config.yaml                    年份、網格、受體、測站海拔等設定
data/input/stack_data.xlsx     排放源資料＋學校清單（使用者填寫）
data/met/                      模式支援中心 SFC／PFL（原檔名）
data/dem/                      （選用）自備 DEM GeoTIFF
scripts/                       前處理、AERMOD 輸入、後處理程式
tools/collect_met_files.py     本機整理氣象檔用（不在 workflow 中執行）
web/index.html                 結果網頁樣板
```

## 流程

| 步驟 | 腳本 | 內容 |
|---|---|---|
| 編譯 | `scripts/build_epa.sh` | 下載 EPA AERMOD、AERMAP 原始碼並以 gfortran 編譯（快取） |
| 前處理 | `scripts/prepare.py` | 讀 Excel → 缺資料向環境部抓取（標示待核）→ 排放率與流速 → 學校定位 → 受體 → DEM → AERMAP 輸入 |
| 地形 | AERMAP | 受體與煙囪基地高程、山丘高度尺度（結果快取） |
| 模擬 | `scripts/write_aermod.py` + AERMOD | 依「氣象檔 × 年份」分組，同網格的廠合併為一次模擬 |
| 後處理 | `scripts/postprocess.py` | 濃度圖層、最大值位置與發生時刻風向、學校濃度表、靜態圖 |

## 計算方式

- 排放率（g-TEQ/s）＝ 實測濃度（ng-TEQ/Nm³）× 10⁻⁹ × 乾基排氣流量（Nm³/min）÷ 60
  - 含氧校正值先回推：實測濃度 ＝ 校正濃度 ×（21 − 實測O2）／（21 − 基準O2）
- 出口流速：未填實測值時，由乾基標準流量加回含水率、換算排氣溫度後除以出口截面積
- 同一管道多筆檢測依 `emission_basis`（預設取排放率最大者）
- 多年「綜合」：短期值取各年最大、期間值取各年平均
- 「全部廠」跨不同氣象檔時：期間值直接加總；短期值為各組最大值相加（保守上限）
- 風向：1 小時最大值取該時刻 SFC 風向；24 小時最大值取當日向量平均風並列逐時風（風向為來向，地圖箭頭指向下風）

## 學校受體

Excel「學校清單」已填 254 所（宜蘭國中小依宜蘭縣教育網、高中職依國教署名錄、花蓮國中小依 115 學年度通訊資料、
花蓮高中職依 115 學年度完全免試簡章、大專依使用者提供清單）。未給座標者由程式依校名比對 OpenStreetMap，
再以 Nominatim 查地址或校名定位；定位方式顯示於網頁與學校總表，有誤時把正確座標填回 Excel。

## 需查證／限制

- 各廠網格代碼依約略廠址推估【待核】：Excel 填入實際 TM2 後依 `data/met/README.md` 規則核對。
- 測站 000002、000010 之 PROFBASE（地面站海拔）未知，目前暫用 0 m；其餘測站海拔亦需查證。
- 冬山、蘇澳一帶網格 111 年用蘇澳站（467060），112 年起改為 000010，年際比較須留意。
- 原規劃 111–115 年，模式中心檔案僅至 113 年（2024），114、115 年未模擬。
- 未納入建物下洗（無 BPIP 資料）；採鄉村模式。
- 距排放源超過 50 km 之學校仍計算，但已超出 AERMOD 一般建議適用距離，網頁會標註。
- aodmis 公開平台自動抓取採啟發式欄位對應，結果一律標示「自動抓取待核」。
- 地形採模式中心 .TER，受體與學校以 100 m 格點雙線性內插；無 .TER 檔之網格（外海）以高程 0 m 計，執行紀錄會列出。

## 重製 Excel 樣板

修改 `config.yaml` 的廠區後：`cd scripts && python make_template.py`（會清空已填資料，請先備份）
