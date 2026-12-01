# 氣象資料放置說明

AERMOD 需要 AERMET 處理後的地面檔（.SFC）與剖面檔（.PFL），本 repo 不自動下載。
建議使用環境部空氣品質模式支援中心提供之各測站年檔（是否已有 115 年＝2026 年檔需查證）。

檔名規則（西元年）：

```
data/met/SUAO/2022.SFC     data/met/SUAO/2022.PFL
...
data/met/HUALIEN/2026.SFC  data/met/HUALIEN/2026.PFL
```

- 放整年檔即可，程式以 `ME STARTEND` 只取 1～2 月。
- 測站代碼會優先讀 SFC 檔頭（UA_ID／SF_ID），讀不到才用 config.yaml。
- `PROFBASE`（地面站海拔）請依模式中心說明修正 config.yaml。
- 缺某年檔案時該年該分區會略過，網頁會註記。
- 檔案較大時建議用 Git LFS：`git lfs track "data/met/**"`
