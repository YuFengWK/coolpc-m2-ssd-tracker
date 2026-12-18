# 台灣 M.2 NVMe SSD 每日均價追蹤（原價屋）

自動透過 GitHub Actions 每天抓取**原價屋（CoolPC）** 2TB 與 4TB M.2 NVMe SSD 報價，計算每日平均價、中位數與最低價，記錄歷史變化並自動更新網頁趨勢圖表。

## 最新報價摘要

<!-- LATEST_PRICES_START -->
> 最後紀錄日期：**2026-12-18**（原價屋更新：2026年12月18日14:51）

| 規格（M.2 2280） | 品項數 | 平均價 | 最低價 |
| :--- | :---: | :---: | :---: |
| **2TB 全部** | 36 | NT$ 11,600（中位數 NT$ 11,144） | NT$ 7,799 |
| 2TB PCIe Gen4 | 18 | NT$ 10,425 | NT$ 7,799 |
| 2TB PCIe Gen5 | 18 | NT$ 12,775 | NT$ 7,990 |
| **4TB 全部** | 27 | NT$ 20,228（中位數 NT$ 20,400） | NT$ 13,500 |
| 4TB PCIe Gen4 | 16 | NT$ 18,730 | NT$ 13,500 |
| 4TB PCIe Gen5 | 11 | NT$ 22,407 | NT$ 17,880 |
<!-- LATEST_PRICES_END -->

## 檔案說明

- `scripts/track_coolpc_ssd.py`：抓取並解析原價屋報價的主程式（純 Python 標準函式庫，無需安裝套件）
- `.github/workflows/daily-track.yml`：GitHub Actions 每日排程（每天台灣時間 **10:00** 自動執行並 commit）
- `data/daily_summary.csv`：每日 2TB / 4TB（含 Gen4 / Gen5 細分）均價歷史紀錄
- `data/latest_items.json`：最新一日所有 2TB / 4TB M.2 SSD 明細
- `docs/index.html`：互動式走勢圖表與可搜尋報價表（可搭配 GitHub Pages 線上查看）

## 啟用步驟（3 步驟）

1. **推送到 GitHub**：將本專案推到你的 GitHub 儲存庫（Public 或 Private 皆可）。
2. **啟用 GitHub Pages（選用，看趨勢圖表用）**：
   - 到 Repo 的 **Settings → Pages**
   - Source 選擇 **Deploy from a branch**，Branch 選 `main`、資料夾選 `/docs`，按下 Save。
   - 之後就能用瀏覽器打開 `https://<你的帳號>.github.io/<專案名>/` 查看每日趨勢圖。
3. **設定每日通知（選用）**：
   - 若想每天收到 Discord 或 Slack 通知，在 **Settings → Secrets and variables → Actions** 新增 Secret：
     - Name：`WEBHOOK_URL`
     - Value：你的 Discord / Slack Webhook 網址

> 你也可以隨時到 Repo 的 **Actions → Daily M.2 SSD Price Tracker → Run workflow** 手動立即更新一次。
