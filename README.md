# 入通價 · hk-stock-connect-calc

以**免費股票數據**計算港股「入通價」的改良版工具：給定目標日期、目標日均流通市值（億）及計算起始日，計出每隻股票要達到目標所需的**未來日均流通市值**、**所需股價**及**溢價**，並提供總覽表、個股明細、K 線圖、計算驗證、Telegram 每日通知及 GitHub Pages 唯讀 Dashboard。另附 **⚙️ Admin 股票管理頁**（<https://nkscrypto8899.github.io/hk-stock-connect-calc/admin.html>），用 GitHub Token 即可在瀏覽器直接加減 watchlist 股票，儲存後自動觸發 GitHub Actions 下載日線並更新 Dashboard。

> 本專案為全新改寫版本，**完全移除 Futu API／OpenD**，`requirements.txt` 不含 `futu-api`，程式碼內亦無任何 `futu` import。
> 原版 app（上位資料夾）完全未改動。

- GitHub repo：<https://github.com/nkscrypto8899/hk-stock-connect-calc>
- GitHub Pages（每日收市後自動更新）：<https://nkscrypto8899.github.io/hk-stock-connect-calc/>

---

## 1. 與原版 app 的主要分別

| 項目 | 原版 | 本版（hk-stock-connect-calc） |
|---|---|---|
| 數據來源 | Futu OpenD（需開牛牛／OpenD） | **騰訊財經免費行情**：即時快照＋未復權日線（備援騰訊 web kline／東方財富） |
| 日線價格 | Futu QFQ（前復權） | **未復權 raw 價**（市值＝真實收市價 × 流通股數） |
| 流通股數 | Futu 快照 | 騰訊快照 field 70 `h_shares`；總股數＝field 69 |
| 快取格式 | 舊 Futu 14 欄 CSV | 兼容舊 14 欄，另加 `date, amount, source, fetched_at` 共 18 欄 |
| 假日表 | 前端硬編碼 2026 年 | `data/config.csv` 的 2026–2031 完整假日表（前後端共用） |
| 運行方式 | 本機 Flask | 本機 FastAPI（`:8765`）＋ GitHub Actions 每日自動更新＋GitHub Pages 唯讀版 |
| 通知 | 無 | 可選 Telegram（環境變數／GitHub Secrets），以結果指紋去重 |
| 加減股票（GitHub 版） | 只可改本機 CSV | **⚙️ Admin 管理頁**（瀏覽器 + GitHub Token）直接改 repo 的 `data/watchlist.csv` 並觸發 Actions；或本機 Dashboard 加減 |
| 新上市前股票 | — | 騰訊報價 `[40]='U'` 會標記為 **⏳ 新上市（未有日線）**，唔算數據異常；上市後首次有日線會自動下載 |
| 自動更新可靠性 | — | GitHub Actions 每個交易日 **5 次排程**＋`--skip-if-fresh` 防重複；本機改為 **補跑式**（任何時間開機都會補回最新完成交易日）；Dashboard 會對照「應有最後交易日」顯示未更新警告 |
| 測試 | 無 | `backend/tests/test_core.py`（41 個 unittest，不需網絡） |

### 結果為何與原版略有不同？

1. **未復權 vs QFQ**：QFQ 會把歷史價格按派息／拆股調整，raw 價則保留當時真實收市價，因此日均價、所需股價、溢價會略有差異；這正是市值計算應用的價格。
2. **最後交易日不同**：本版會剔除未收市（HKT 16:10 前）的當日未完成 K 線，所以舊 QFQ CSV 停在 2026-12-22 時，本版已更新至 2026-12-28。
3. **股數來源**：以最新騰訊快照的流通股數套用全段歷史（與原版相同邏輯），如公司其後有配股／回購，舊日線的流通市值會以新股數重算。
4. **假日表**：2026-12-25 為公眾假期；以 2026-12-24 為最後交易日計至 2026-12-31 的 R = **4 日**（28–31）；以 2026-12-28 為最後交易日計 R = **3 日**（29、30、31）；舊基準（最後交易日 2026-12-22）R = **6 日**（12-23、24、28、29、30、31）。
5. **新上市前股票**：2026-12-26 在 Admin 加入的 6 隻（03257、03671、03917、06155、06678、09875）騰訊報價為 `U`（已招股／未開始交易），完全未有日線，因此標示為 **⏳ 新上市（未有日線）**，不計入「數據異常」；上市後會自動下載。

> 以 2026-12-28 為最後完成交易日的示範（實際數字隨市況及設定更新）：
>
> | 代碼 | 名稱 | N | R | 現價 | 所需股價 | 溢價 | 狀態 |
> |---|---|---:|---:|---:|---:|---:|---|
> | 00977 | 酷芯 | 14 | 3 | 316.000 | 186.746 | -40.9% | 🟢 已達標 |
> | 09621 | 远信储能 | 35 | 3 | 24.240 | 15.201 | -37.3% | 🟢 已達標 |
> | 02065 | 一微科技 | 32 | 3 | 38.000 | 34.178 | -10.1% | 🟢 已達標 |
> | 02546 | 智汇矿业 | 125 | 3 | 19.120 | 43.136 | +125.6% | 🔴 未達標 |
> | 03275 | 微亿智造 | 16 | 3 | 11.900 | 91.515 | +669.0% | 🔴 未達標 |
> | 01770 | 东方科脉 | 120 | 3 | 133.700 | 3298.791 | +2367.3% | 🔴 未達標 |
> | 00400 | 硬蛋创新 | 125 | 3 | 2.085 | 85.602 | +4005.6% | 🔴 未達標 |
> | 01851 | 银杏教育 | 125 | 3 | 8.210 | 470.530 | +5631.2% | 🔴 未達標 |
> | 03257、03671、03917、06155、06678、09875 | 精智測控等 6 隻 | — | — | — | — | — | ⏳ 新上市（未有日線） |
>
> 設定：起始日 2026-07-01、目標日 2026-12-31、目標日均流通市值 93 億。

---

## 2. 核心公式（與原版及 Excel 模板一致）

```
N  = 計算起始日 至 最後交易日 的日線筆數（交易日數）
R  = NETWORKDAYS.INTL(最後交易日 + 1, 目標日, 週末, 假日表)
現有日均流通市值(億)      = AVERAGE(每日收市價 × 流通股數) ÷ 100,000,000
現有流通市值(億)          = 最新收市價 × 流通股數 ÷ 100,000,000
所需未來日均流通市值(億)  = (目標市值 × (N + R) − 現有日均流通市值 × N) ÷ R
所需未來日均股價          = 所需未來日均流通市值 × 100,000,000 ÷ 流通股數
溢價(%)                   = (所需未來日均股價 ÷ 最新收市價 − 1) × 100
```

- 狀態分類：溢價 ≤ 0% → 🟢 已達標；0% < 溢價 ≤ 50% → 🟡 接近；> 50% → 🔴 未達標；新上市前未有日線 → ⏳ 新上市；其他無資料／錯誤 → ⚠️ 數據異常。
- 若 R = 0（目標日已過或等於最後交易日），所需市值及所需股價顯示 0。
- 若現有日均流通市值已高於目標，所需未來日均流通市值可為負，屬公式正常結果（代表已達標）。
- 計算驗證①–⑥（R、現有日均流通市值、目標市值、所需未來日均流通市值、所需股價、溢價）在個股明細右欄逐步列出公式及代入數字。

---

## 3. 免費數據源

| 用途 | 來源 | 說明 |
|---|---|---|
| 即時快照 | `https://qt.gtimg.cn/q=hk00700,hk01851,...`（每批 60 隻） | 名稱 field 1、現價 field 3、流通市值(億) field 44、總市值(億) field 45、每手 field 60、總股數 field 69、流通股數 field 70 |
| 日線（主） | `proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get` | `param=hk01851,day,start,end,800,`，最多 800 根；**raw 未復權**；field 8 = 換手率%、field 9 = 成交額（萬港元，程式 ×10000 轉港元） |
| 日線（備援 1） | `web.ifzq.gtimg.cn/appstock/app/kline/kline` | 無成交額欄位 → 以成交量 × (開＋高＋低＋收)/4 估算 |
| 日線（備援 2） | 東方財富 `push2his` | 常被限流，只作可選備援；連續失敗 2 次即打開斷路器（`FetchState.em_breaker=2`） |

### 最後完成交易日（避免未完成 K 線）

- 以騰訊 `00700` 日線的實際日期判斷；若今日日線已出現但 HKT 未到 16:10，會取前一個交易日。
- 若 00700 抓取失敗，用 HKT 時間推算：週一至五 16:10 後計當日，否則對上一個工作日（只作最後備援，未扣公眾假期）。
- 所有日線只保留 `date <= 最後完成交易日`，未完成／未來日期的 K 線會被剔除。

### 抓取範圍

- 預設：`today − 730 曆日`（約 2 年、約 490 根日線）。
- 若 `config.csv` 的 `start_date − 60 日` 更早，會自動提前。
- `--days N` 可指定更長範圍；下限為 `today − 1090 曆日`（騰訊單次上限約 800 根 K 線，1090 曆日 ≈ 780 根交易日）。
- 騰訊日線 OHLC 會做 envelope 修正（高 ≥ max(開,收)、低 ≤ min(開,收)）。

### 快取 CSV 格式（`data/cache/HK_xxxxx.csv`）

18 欄：`code, name, time_key, open, close, high, low, volume, turnover, change_rate, issued_shares, outstanding_shares, market_val, circular_market_val, date, amount, source, fetched_at`

- 首 14 欄與舊 Futu CSV 相同；`turnover` 與 `amount` 同為成交額（港元）。
- `source`：`tencent_raw`（主來源）、`tencent_web`（備援）、`eastmoney`、`futu_legacy`（手動放入的舊 Futu 檔）。
- `change_rate` 為收市價相對上一交易日變化百分比（由程式計算，非換手率）。
- 本工具前端「匯入 CSV」同時接受舊 Futu 14 欄及新 18 欄 CSV（可多檔或整個資料夾拖放），只在本機瀏覽器計算，不會寫入伺服器。

---

## 4. 專案結構

```
hk-stock-connect-calc/
├─ backend/
│  ├─ config.py          路徑、常數、環境變數
│  ├─ free_data.py       騰訊快照／日線抓取、備援、快取正規化、最後完成交易日
│  ├─ calculator.py      核心公式（networkdays_intl、calc_stock、classify）
│  ├─ store.py           config.csv / watchlist.csv / 快取 / snapshots.json / 結果組裝
│  ├─ refresh.py         刷新流程（快照→過濾未完成 K 線→寫快取）
│  ├─ export_static.py   匯出 docs/ 靜態網站（單一 HTML＋site.js＋meta.json＋kline）
│  ├─ notify.py          Telegram 訊息格式化、切段、發送去重
│  ├─ daily_job.py       每日 job：刷新→計算→匯出 docs/→通知→寫 state
│  ├─ refresh_cli.py     命令列刷新工具
│  ├─ app.py             FastAPI 本機伺服器（API＋內建補跑式自動刷新）
│  └─ tests/
│     ├─ test_core.py    41 個單元測試（離線）
│     └─ fixtures/HK_01851_20261222_365.csv  舊 Futu 基準 fixture
├─ frontend/
│  ├─ index.html         版面（含 <!--RT_STATIC_INJECT--> marker）
│  ├─ admin.html         ⚙️ Admin 股票管理頁（單檔 HTML，以 GitHub Token 加減 data/watchlist.csv）
│  ├─ style.css          樣式（深／淺色、手機 responsive）
│  ├─ core.js            計算、CSV、總覽／摘要／明細／小圖
│  ├─ charts.js          陰陽燭＋成交量＋所需股價線＋起始日線
│  └─ app.js             本機 API／靜態雙模式、事件綁定
├─ data/
│  ├─ config.csv         起始日、目標日、目標市值、假日表、default_days
│  ├─ watchlist.csv      觀察名單（HK.xxxxx）
│  ├─ snapshots.json     最新行情快照（名稱、股數、每手、現價）
│  ├─ state.json         每日 job 狀態（通知去重指紋等）
│  └─ cache/HK_xxxxx.csv 日線快取
├─ docs/                 GitHub Pages 靜態網站（由 export_static.py／daily_job.py 產生）
├─ .github/workflows/daily.yml
├─ requirements.txt      fastapi、uvicorn、pandas、curl_cffi（無 futu）
├─ start.bat / stop.bat / refresh.bat / install_and_run.ps1
├─ README.md / DEPLOY_GITHUB.md
└─ .gitignore
```

---

## 5. 本機使用

### 一鍵啟動（Windows）

雙擊 **`start.bat`**（或 PowerShell 執行 `install_and_run.ps1`）：

1. 檢查 Python 及依賴，缺少時自動 `pip install -r requirements.txt`。
2. 啟動 FastAPI 於 <http://127.0.0.1:8765/>，並自動開啟瀏覽器。
3. 內建**補跑式**背景執行緒：每 30 秒對照騰訊 00700 日線的最新已完成交易日；只要 `data/state.json` 的 `last_completed_trade_date` 落後（包括錯過 17:30、當時未開機、隔日或週末才開機），就會自動執行 `daily_job`（刷新＋計算＋匯出 `docs/`）。watchlist 有加減亦會即時觸發；上次有股票失敗會 15 分鐘後重試；週末／假日因交易日未變不會重複刷新。
4. `stop.bat` 停止背景伺服器；`refresh.bat` 即時手動刷新＋匯出 `docs/`。

> 埠 8765 是可選的（避免與 hk-lowcap-breakout 常用的 8000 埠衝突）。如要改埠：`python -X utf8 backend\app.py --port 9000`，同時要用該埠開啟前端（`frontend/core.js` 的 `API_BASE`），或直接經由伺服器根路徑 `/` 使用。

### 手動啟動

```powershell
cd "C:\Users\Admin\Desktop\股票研究\入通價\hk-stock-connect-calc"
python -m pip install -r requirements.txt
python -X utf8 backend\app.py                 # http://127.0.0.1:8765/（自動開瀏覽器）
python -X utf8 backend\app.py --no-browser --no-scheduler   # 不自動開瀏覽器、停用自動刷新
```

前端檔案亦可經 `http://127.0.0.1:8765/` 直接提供；如直接用 `file://` 開啟 `frontend/index.html`，會連到 `http://127.0.0.1:8765` 的本機 API。

### 畫面功能

- **總覽列表**：可點欄頭排序、拖曳欄頭調整次序（存 `localStorage`）；顯示代碼、名稱、N、最後交易日、日均價、均流通市值、現有流通市值、R、所需市值、所需股價、現價、溢價、狀態、數據來源、走勢小圖。
- **摘要卡**：股票總數、已達標／接近／未達標／數據異常／未更新數目、剩餘交易日 R、目標日均流通市值；另有新上市股票時會在「數據異常」卡副標題顯示「另有 N 隻新上市（未有日線）」。
- **資料未更新警告**：前端會用 HKT 時間＋假日表計算「應該已有數據的最後完成交易日」，如頁面資料落後（例如 GitHub Actions 排程未觸發），資訊列會顯示 `🚨 資料未更新：應有 YYYY-MM-DD 收市數據，但頁面只到 …`。
- **個股明細**：左欄計算結果、中欄資料摘要／數據來源／參數覆寫（只存 `sessionStorage`，不影響全域）、右欄計算驗證①–⑥。
- **K 線圖**：未復權陰陽燭＋成交量、所需股價虛線、起始日垂直線、hover 提示。
- **本機工具**：新增股票（可逗號批量，例 `700, 1810, HK.02546`）、刷新全部、刷新此股、刪除、下載單股 18 欄 CSV、匯出總覽 CSV、儲存為預設（寫入 `data/config.csv`）、匯入／拖放 CSV。
- **靜態唯讀模式**：隱藏新增／刷新／刪除／儲存預設，顯示 GitHub Actions 自動更新提示；仍可改起始日／目標日／目標市值即時重算、匯出總覽 CSV、匯入本機 CSV。
- **⚙️ 管理股票 Admin**：Dashboard 的免費數據工具列有按鈕開啟 `admin.html`（本機 `http://127.0.0.1:8765/admin.html`／Pages `…/hk-stock-connect-calc/admin.html`）；亦可在 Dashboard 直接輸入網址進入。詳見下方「Admin 股票管理頁」。

### 環境變數

| 變數 | 用途 |
|---|---|
| `RT_DATA_DIR` | 改用其他資料目錄（測試／多資料集） |
| `RT_DOCS_DIR` | 改用其他靜態匯出目錄 |
| `RT_AUTO_REFRESH` | `0` 停用本機補跑式自動刷新 |
| `RT_AUTO_REFRESH_HOUR` / `RT_AUTO_REFRESH_MINUTE` | 只作資訊顯示（預設 17:30 HKT）；實際補跑式刷新以最新完成交易日為準 |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token（可選） |
| `TELEGRAM_CHAT_ID` | Telegram chat id，多個用逗號分隔（可選） |
| `RT_SITE_URL` | 通知訊息附上的 Dashboard 連結（可選） |
| `RT_DISABLE_NOTIFY` | `1` 強制停用所有通知（測試用） |

---

## 6. 命令列工具

```powershell
# 刷新 watchlist 全部（騰訊快照＋日線）
python -X utf8 backend\refresh_cli.py

# 刷新指定股票；--add 同時加入 watchlist；--export 順便匯出 docs/
python -X utf8 backend\refresh_cli.py --codes 01851,700,09621 --add --export
python -X utf8 backend\refresh_cli.py --days 1090 --workers 3

# 每日 job（正式）：刷新→計算→匯出 docs/→通知（如有設定）→寫 state
python -X utf8 backend\daily_job.py

# 演練：完整流程＋訊息預覽，但不發 Telegram（仍會寫 docs/、更新 state）
python -X utf8 backend\daily_job.py --dry-run

# 只用現有快取重新計算＋匯出（不抓網）
python -X utf8 backend\daily_job.py --skip-refresh --dry-run
python -X utf8 backend\daily_job.py --export-only

# Telegram 測試
$env:TELEGRAM_BOT_TOKEN = "123456:ABC..."
$env:TELEGRAM_CHAT_ID   = "987654321"
python -X utf8 backend\daily_job.py --test-send

# 只匯出 docs/
python -X utf8 backend\export_static.py
```

`daily_job.py` 退出碼：`0` 正常（部分股票失敗但保留舊快取時仍為 0）；`1` 未預期錯誤；`2` 全部刷新失敗且完全沒有任何日線資料。

### 新增／刪除股票

- **本機模式**：在 Dashboard 直接「新增並下載」／列表「刪除」（同時改 `data/watchlist.csv`、快取及 `snapshots.json`）。
- **GitHub Pages 版（免安裝）**：打開 **⚙️ Admin 管理頁** <https://nkscrypto8899.github.io/hk-stock-connect-calc/admin.html>（或 Dashboard 的「⚙️ 管理股票 Admin」按鈕），輸入 GitHub Token 後直接加減 `data/watchlist.csv`，儲存時自動 commit 並觸發 `daily.yml` 下載日線、更新 Dashboard（約 1–2 分鐘）。
- 亦可直接修改 repo 的 `data/watchlist.csv`（每行 `HK.xxxxx`）或本機用 CLI `--add` 後 commit push，GitHub Actions 下次運行會抓取新股票並更新 `docs/`。

### ⚙️ Admin 股票管理頁（`admin.html`）

- **位置**：GitHub Pages <https://nkscrypto8899.github.io/hk-stock-connect-calc/admin.html>；本機 `http://127.0.0.1:8765/admin.html`；原始檔 `frontend/admin.html`（單一檔案，無後端，亦已複製到 `docs/admin.html`）。
- **功能**：
  - 以 GitHub API 讀取 `data/watchlist.csv`，列表顯示代碼、名稱、最後交易日、溢價、狀態（取自 `docs/data/meta.json` 或本機 `/api/data`）。
  - 輸入代碼（可用逗號／分號／空格批量，例 `700, hk.01810; 02546`），自動正規化為 `HK.xxxxx`、略過重複及無效代碼；新增項目標示「待儲存」。
  - 「移除」先標記待儲存，可逐項「↺ 復原」或按「取消」移除新加入項目；儲存前上方顯示新增／移除摘要。
  - 確認後以單一 commit（`chore(watchlist): add …; remove …`）更新 `data/watchlist.csv`（含 SHA 檢查，遇 409 自動重試一次）。
  - 可勾選「儲存後立即觸發 GitHub Actions」（呼叫 `workflows/daily.yml/dispatches`），Actions 會下載新股日線、重新計算並更新 Pages；亦可按「⟳ 重新載入」查看最新預覽。
  - Token 可選只記住於此瀏覽器 `localStorage` 或只存 `sessionStorage`；「清除 token」一鍵刪除。頁面已設 `noindex`。
- **需要的 GitHub Token**（建議 Fine-grained，只授權此 repo）：
  - **Fine-grained token**：Repository access 只選 `nkscrypto8899/hk-stock-connect-calc`；Permissions：`Contents` = Read and write（讀寫 `data/watchlist.csv`）、`Actions` = Read and write（觸發 workflow）；其他 No access。
  - **Classic token**：`repo` + `workflow` scope。
- **安全**：token 只存在你的瀏覽器並直接送往 `api.github.com`，不經任何後端、不會寫入 repo 或 `docs/`；Admin 頁本身是公開靜態 HTML，但沒有 token 不能修改任何資料，所有改動都有 GitHub commit 記錄。
- **運作流程**：`admin.html` → GitHub API PUT `data/watchlist.csv` →（可選）POST workflow dispatch → GitHub Actions 執行 `daily_job.py`（下載新股、計算、匯出 `docs/`）→ commit & push → Pages 自動更新。

---

## 7. FastAPI 端點（本機）

| Method | Path | 說明 |
|---|---|---|
| GET | `/`、`/index.html`、`/style.css`、`/core.js`、`/charts.js`、`/app.js` | 前端頁面及資源（no-cache） |
| GET | `/admin`、`/admin.html` | ⚙️ Admin 股票管理頁（`frontend/admin.html`，no-cache） |
| GET | `/api/health` | 健康檢查、快取統計、最後完成交易日、自動刷新設定 |
| GET | `/api/data` | 完整 Dashboard 資料（config、summary、stocks 含 rows） |
| GET | `/api/stocks` | 觀察名單、快照、快取統計 |
| GET | `/api/config` | 目前設定（config.csv） |
| POST | `/api/config` | 更新 `start_date`、`target_date`、`target_circ`（可加 `holidays`、`default_days`） |
| GET | `/api/kline/{code}` | 單股日線（compact rows）及快照 |
| POST | `/api/add` | `{ "code": "700, 1810" }` 加入 watchlist 並下載；可選 `days` |
| POST / DELETE | `/api/remove` | `{ "code": "HK.00700" }` 移除 watchlist、快取及快照 |
| POST | `/api/refresh` | 刷新 watchlist 全部 |
| POST | `/api/refresh/{code}` | 刷新單股 |
| POST | `/api/export` | 重新匯出 `docs/` |

---

## 8. GitHub Actions 與 GitHub Pages

Workflow：`.github/workflows/daily.yml`（`HK Stock Connect Calc Daily`）

- **排程（2026-12-29 起加強）**：每個週一至五收市後 **5 次**：UTC `09:20 / 10:20 / 11:20 / 12:20 / 13:20`（＝HKT 17:20 / 18:20 / 19:20 / 20:20 / 21:20）。GitHub 免費 cron 只屬 best-effort，繁忙時可能延遲數小時甚至漏跑（2026-12-28 就完全沒有觸發）；多重排程＋`--skip-if-fresh` 令第一次成功後其他排程快速略過，早段被延遲或漏跑時後段會自動補上。
- **`--skip-if-fresh`**：排程／`repository_dispatch` 會帶此參數；如 `state.json` 顯示今日（HKT）已成功更新到最新完成交易日、watchlist 無變更、docs 存在、上次無失敗，就即刻略過（不重複 commit／通知）。`workflow_dispatch` 手動執行則一定完整跑。
- **手動**：Actions → Run workflow，可選 `dry_run`（不發通知、不 commit）、`force_notify`、`skip_refresh`。
- **外部後備觸發（可選）**：workflow 加了 `repository_dispatch`（`event_type=daily`）。可用 cron-job.org 等外部 cron 於 17:45 HKT POST `https://api.github.com/repos/nkscrypto8899/hk-stock-connect-calc/dispatches`（Header `Authorization: Bearer <token>`，body `{"event_type":"daily"}`）作後備；即使 GitHub 自家 cron 漏跑亦可補上。
- **步驟**：checkout → Python 3.12 → `pip install -r requirements.txt` → 單元測試 → 解析 Dashboard URL → `python -X utf8 backend/daily_job.py [--skip-if-fresh]` → 寫 Job Summary → commit & push `docs/`、`data/cache/`、`data/snapshots.json`、`data/watchlist.csv`、`data/config.csv`、`data/state.json`。
- **2026-12-28 事故**：當日 17:20 HKT 的排程完全沒有觸發（GitHub API 顯示 `workflow_dispatch` 2 次、`schedule` 0 次），所以 Pages 停在 2026-12-26 18:18 HKT 的 2026-12-24 數據；同日較早 Admin 加入的 6 隻新上市股票因未有日線被當作「數據異常」。兩者已於 2026-12-29 修正（多重排程、pending 狀態、Dashboard 未更新警告、本機補跑式刷新），詳細排查見 [`DEPLOY_GITHUB.md`](DEPLOY_GITHUB.md)。
- **Telegram（可選）**：repo Settings → Secrets and variables → Actions 新增 `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID`；可選 Variables `RT_SITE_URL`（預設自動用 `https://<owner>.github.io/<repo>/`）。
- **去重**：通知指紋 = SHA1(最後交易日＋起始日／目標日／目標市值＋各股 code、lastDate、所需股價、溢價、狀態) 前 16 位；同一結果不會重複發送，`--force-send` 可強制重發。
- **Pages**：Settings → Pages → Source = Deploy from a branch → Branch `main`、資料夾 `/docs`。`docs/.nojekyll` 已包含在匯出中。

靜態匯出內容：

- `docs/index.html`：`frontend/index.html` 內嵌 CSS／JS＋注入 `window.__RT_STATIC__ = true` 及 `<script src="data/site.js">`（單一 HTML，`file://` 亦可直接開啟）。
- `docs/admin.html`：`frontend/admin.html` 原樣複製的 ⚙️ Admin 股票管理頁（以 GitHub Token 加減 watchlist 並觸發 Actions）。
- `docs/data/site.js`：`window.__RT_STATIC_DATA__` 完整資料（設定、結果、各股 compact rows）。
- `docs/data/meta.json`：不含 rows 的公開摘要（最後交易日、summary、results、`stock_files` 清單）。
- `docs/data/kline/HK_xxxxx.json`：每隻股票日線（compact rows 每行 10 欄：`date, open, close, high, low, volume, amount, change_rate, issued_shares, outstanding_shares`）。

詳細部署步驟見 [`DEPLOY_GITHUB.md`](DEPLOY_GITHUB.md)。

---

## 9. 測試

```powershell
cd "C:\Users\Admin\Desktop\股票研究\入通價\hk-stock-connect-calc"
python -X utf8 -m unittest discover -s backend/tests -v
```

41 個測試全部離線，涵蓋：代碼正規化、NETWORKDAYS.INTL（2026-12-25 假日 → R=4；舊基準 R=6）、calc_stock 公式與錯誤處理、舊 Futu CSV 兼容與基準（HK.01851：N=122、R=6、所需股價 239.431、溢價 +2627.0%）、快取建立／OHLC 修正／成交額估算／compact rows、未完成 K 線過濾、抓取起始日、config／watchlist 驗證、snapshots、build_results、新上市 pending 判定（meta／summary／refresh 不當失敗／通知格式）、`is_already_fresh` 多重排程防重、靜態匯出（HTML 內嵌、site.js、meta.json、kline）、Telegram 訊息／切段／憑證／去重指紋。

> 測試會把 `RT_DATA_DIR`／`RT_DOCS_DIR` 指向暫存目錄，不會改動真正資料。

---

## 10. 注意事項與限制

- 騰訊免費行情為非官方 API，欄位或格式可能隨時間改變；如某日抓取失敗，程式會保留舊快取並在 Dashboard／通知標示「⏳ 快取未更新」。
- GitHub Actions 免費排程並非保證準時：即使已設 5 次 cron，極端情況下仍可能全部延遲或漏跑。Dashboard 會在資料落後時顯示 `🚨 資料未更新`；可到 repo Actions 手動 **Run workflow**，或設定外部 cron 呼叫 `repository_dispatch` 作後備（見上）。
- 新上市前股票（騰訊報價 `U`）會顯示 ⏳ 新上市（未有日線）；上市後首次有成交，下一次刷新／Actions 會自動下載日線並計算。
- Windows 本機如日線快取檔被防毒／索引短暫鎖住，儲存會自動重試（最多 6 次）；仍失敗則該股保留舊快取，15 分鐘後背景排程再試。
- 日線為**未復權 raw 價**；與原版 QFQ 結果、以及不同數據商（Wind／Choice／AAStocks）的復權數據可能略有差異。
- 騰訊 `newfqkline` 單次最多約 800 根日線；需要更長歷史時，快取只會保留最新一批抓取範圍，請用較早的 `start_date` 或 `--days`。
- 流通股數以最新快照為準並套用全段歷史；如期間有股本變動，歷史流通市值會以新股數重算。
- 假日表以 `data/config.csv` 為準；新年度公眾假期請自行更新。
- 本工具只作研究參考，不構成任何投資建議。入通門檻、流通市值定義、股數及計算規則請以官方公布為準。
