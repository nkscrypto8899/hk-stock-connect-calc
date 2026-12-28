# 部署到 GitHub 及 GitHub Pages

本文件記錄把 `hk-stock-connect-calc` 上 GitHub、開啟 GitHub Pages、啟用每日自動更新及可選 Telegram 通知的完整步驟。
以下指令以 Windows PowerShell 為例；`gh` CLI 需先登入（`gh auth login`，需要 `repo` 及 `workflow` scope）。

- Repo：<https://github.com/nkscrypto8899/hk-stock-connect-calc>
- Pages：<https://nkscrypto8899.github.io/hk-stock-connect-calc/>

---

## 0. 整體流程

```
GitHub Actions（週一至五收市後 5 次 cron：HKT 17:20 / 18:20 / 19:20 / 20:20 / 21:20；或 workflow_dispatch／repository_dispatch）
  └─ python -X utf8 backend/daily_job.py [--skip-if-fresh]
       - --skip-if-fresh：今日已成功更新到最新完成交易日就即刻略過（只限排程／dispatch；手動 Run workflow 一定完整執行）
       1. 騰訊免費快照：名稱、總股數、流通股數、每手
       2. 騰訊未復權日線（主：newfqkline；備援：web kline／東財），剔除未完成 K 線
       3. 寫 data/cache/HK_xxxxx.csv（18 欄）、data/snapshots.json
       4. 計算 N、R、現有日均流通市值、所需未來日均流通市值、所需股價、溢價、狀態
       5. 匯出 docs/：index.html、data/site.js、data/meta.json、data/kline/*.json、.nojekyll
       6. 以結果指紋去重後發 Telegram（如有設定 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID）
       7. 寫 data/state.json
  └─ commit + push：docs/、data/cache/、data/snapshots.json、data/watchlist.csv、data/config.csv、data/state.json
GitHub Pages（main 分支 /docs）
  ├─ https://nkscrypto8899.github.io/hk-stock-connect-calc/（Dashboard，唯讀、免伺服器）
  └─ https://nkscrypto8899.github.io/hk-stock-connect-calc/admin.html（⚙️ Admin：瀏覽器 + GitHub Token 加減 watchlist → 觸發上面 workflow）
```

- 不需要 Futu OpenD、不需要任何伺服器；本機亦可以 `start.bat` 啟動 FastAPI Dashboard。
- `data/cache/`、`docs/`、`data/state.json`、`data/snapshots.json` 都有 commit（`.gitignore` 沒有忽略它們），GitHub Actions 才能接續更新及部署 Pages。
- 如日後想縮小 repo：可改為在 Actions 用 `actions/cache` 快取 `data/cache`，但首次或 cache 失效時需重新下載；本 repo 的日線快取約 400KB，直接 commit 最簡單可靠。

---

## 1. 首次建立 repo 並 push

```powershell
cd "C:\Users\Admin\Desktop\股票研究\入通價\hk-stock-connect-calc"

# 確認 repo 未存在
gh repo view nkscrypto8899/hk-stock-connect-calc

# 初始化 git
git init -b main
git add .
git status            # 確認 docs/、data/cache/、data/state.json 有加入；output/、__pycache__ 被忽略
git commit -m "feat: 入通價 hk-stock-connect-calc — 免費騰訊數據、無 Futu API、GitHub Actions + Pages"

# 建立公開 repo 並 push
gh repo create nkscrypto8899/hk-stock-connect-calc --public --source . --remote origin --push
```

如 repo 已存在：

```powershell
git remote add origin https://github.com/nkscrypto8899/hk-stock-connect-calc.git
git push -u origin main
```

---

## 2. 開啟 GitHub Pages（main / docs）

```powershell
gh api -X POST repos/nkscrypto8899/hk-stock-connect-calc/pages `
  -f "source[branch]=main" -f "source[path]=/docs"

# 檢查設定（回傳 JSON 有 "html_url": "https://nkscrypto8899.github.io/hk-stock-connect-calc/"）
gh api repos/nkscrypto8899/hk-stock-connect-calc/pages
```

亦可在網頁操作：**Settings → Pages → Build and deployment → Source: Deploy from a branch → Branch: `main`／`/docs` → Save**。

第一次部署需 1–3 分鐘；亦可要求重建：

```powershell
gh api -X POST repos/nkscrypto8899/hk-stock-connect-calc/pages/builds
```

驗證：

```powershell
curl.exe -I https://nkscrypto8899.github.io/hk-stock-connect-calc/
curl.exe -I https://nkscrypto8899.github.io/hk-stock-connect-calc/data/site.js
curl.exe -s https://nkscrypto8899.github.io/hk-stock-connect-calc/data/meta.json
```

---

## 3. 啟用及手動測試 GitHub Actions

Workflow 檔案：`.github/workflows/daily.yml`（名稱 `HK Stock Connect Calc Daily`）。

```powershell
# 列出 workflow
gh workflow list

# 手動觸發（正式：刷新＋匯出＋通知，會 commit）
gh workflow run daily.yml

# 只演練（不發 Telegram、不 commit）
gh workflow run daily.yml -f dry_run=true

# 只用現有快取重新計算＋匯出（不抓網，會 commit）
gh workflow run daily.yml -f skip_refresh=true

# 查看最近執行結果
gh run list --workflow daily.yml --limit 5
gh run view --log-failed
```

Workflow 會在以下情況自動執行：

- 週一至五收市後 5 次：UTC `09:20 / 10:20 / 11:20 / 12:20 / 13:20`（HKT 17:20 / 18:20 / 19:20 / 20:20 / 21:20）。GitHub 免費 cron 只屬 best-effort，可能延遲數小時甚至漏跑（2026-12-28 當日 17:20 排程完全冇觸發，Pages 停留在 12-26 的 12-24 數據）。多重排程＋`--skip-if-fresh` 讓早段失敗時後段自動補上，成功後其餘排程快速略過（不重複 commit／通知）。
- **外部後備觸發（可選）**：workflow 亦接受 `repository_dispatch`（`event_type=daily`）。可用 cron-job.org 等外部 cron 定時呼叫，作 GitHub cron 漏跑時的後備：

```powershell
curl.exe -X POST "https://api.github.com/repos/nkscrypto8899/hk-stock-connect-calc/dispatches" `
  -H "Authorization: Bearer <你的 GitHub Token>" `
  -H "Accept: application/vnd.github+json" `
  -d '{\"event_type\":\"daily\"}'
```

  Token 需要 `Contents: Read and write`（classic：`repo`）。此呼叫唔會覆蓋 watchlist，只會叫 Actions 執行 `daily.yml`；如當日已更新，`--skip-if-fresh` 會令它快速略過。
- `workflow_dispatch` 手動觸發。

Commit 由 `github-actions[bot]` 進行，訊息格式 `chore(daily): 入通價更新 YYYY-MM-DD`。

---

## 4. 設定 Telegram 通知（可選）

1. Telegram 找 **@BotFather** → `/newbot` → 取得 bot token（格式 `123456789:AA...`）。
2. 把 bot 加入你的群組／channel，或直接與 bot 對話；取得 chat id（最簡單：把 bot 加入群組後查看 `https://api.telegram.org/bot<TOKEN>/getUpdates` 的 `chat.id`；個人 chat 為正數，群組為 `-100...`）。
3. GitHub repo → **Settings → Secrets and variables → Actions**：
   - **Secrets**：`TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID`（多個 chat id 用逗號分隔）。
   - **Variables（可選）**：`RT_SITE_URL`＝`https://nkscrypto8899.github.io/hk-stock-connect-calc/`（用於訊息底部連結；不設定亦會自動用 Pages URL）。
4. 手動觸發測試：

```powershell
gh workflow run daily.yml -f force_notify=true
gh run list --workflow daily.yml --limit 1
```

本機測試：

```powershell
$env:TELEGRAM_BOT_TOKEN = "123456:ABC..."
$env:TELEGRAM_CHAT_ID   = "987654321"
python -X utf8 backend\daily_job.py --test-send
python -X utf8 backend\daily_job.py --dry-run     # 印出訊息預覽，不發送
```

- 通知去重：同一「最後交易日＋設定＋各股計算結果」只發一次；`force_notify`／`--force-send` 可強制重發。
- 若在 GitHub 要用 `--force-send` 而 Telegram 發送失敗，state 不會更新 `last_sent_key`，下次會再試。
- 臨時停用通知：設定 repo Variable `RT_DISABLE_NOTIFY=1` 或 workflow 輸入 `dry_run=true`。

---

## 5. 更新設定或觀察名單

### 修改計算設定（起始日／目標日／目標市值／假日表）

- 本機：Dashboard 改日期／市值 →「💾 儲存為預設」→ commit push `data/config.csv`。
- 或直接編輯 GitHub 上 `data/config.csv`（`key,value` 格式）：

```csv
key,value
start_date,2026-07-01
target_date,2026-12-31
target_circ,93.0
holidays,2026-01-01;2026-02-17;...
default_days,365
```

### 新增／移除股票

#### 方法 A：⚙️ Admin 管理頁（推薦；免安裝、免改檔）

- 開啟 **<https://nkscrypto8899.github.io/hk-stock-connect-calc/admin.html>**（Dashboard 的免費數據工具列也有「⚙️ 管理股票 Admin」按鈕；本機則是 `http://127.0.0.1:8765/admin.html`）。
- 建立 GitHub Token（建議 **Fine-grained token**，只授權此 repo）：
  1. GitHub 右上角頭像 → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**。
  2. **Repository access**：Only select repositories → 只選 `nkscrypto8899/hk-stock-connect-calc`。
  3. **Permissions**：`Contents` = **Read and write**（讀寫 `data/watchlist.csv`）；`Actions` = **Read and write**（觸發 workflow）；其他保持 No access。
  4. 複製 token（`github_pat_...`）貼到 Admin 頁 →「🔌 連線並載入」。
  - 如用 classic token：需要 `repo` 及 `workflow` scope。
- 連線後列表會顯示目前 watchlist（名稱、最後交易日、溢價、狀態取自 `docs/data/meta.json`）：
  - 輸入代碼（逗號／分號／空格批量，例 `700, hk.01810; 02546`）→「➕ 加入清單」，新項目顯示「待儲存」。
  - 按某行「移除」標記移除，可在下方「↺ 復原」或按「取消」放棄新加入項目。
  - 「💾 儲存 watchlist 並更新」→ 確認 → GitHub API PUT 更新 `data/watchlist.csv`（單一 commit `chore(watchlist): add …; remove …`，含 SHA／409 自動重試）→ 如有勾選「儲存後立即觸發 GitHub Actions」，會呼叫 `daily.yml` 的 `workflow_dispatch`，約 1–2 分鐘後 Dashboard 更新；可按「⟳ 重新載入」查看最新預覽。
- 安全性：Admin 頁是純靜態 HTML，**沒有後端**；token 只存在你的瀏覽器（可選 `localStorage` 記住或只存 `sessionStorage`），只會直接送到 `api.github.com`，不會寫入 repo 或 `docs/`；頁面已設 `noindex`，但 Pages 本身公開——沒有 token 不能作任何修改，所有變更都有 GitHub commit 記錄。用完可按「清除 token」。

#### 方法 B：本機 Dashboard／手動改檔

- 本機 Dashboard 新增／刪除後 commit push（會更新 `data/watchlist.csv`、`data/cache/`、`data/snapshots.json`）。
- 或直接編輯 `data/watchlist.csv`：

```csv
code
HK.01851
HK.01770
HK.02546
```

- 或在 GitHub repo 用 `gh`：

```powershell
gh api repos/nkscrypto8899/hk-stock-connect-calc/contents/data/watchlist.csv --jq .content   # 只讀示範
```

最簡單是用 Admin 管理頁儲存（自動觸發 Actions）；或修改 `data/watchlist.csv` 後，手動觸發 `gh workflow run daily.yml`。Actions 會自動下載新股日線並更新 `docs/`。

> Admin 頁原始檔為 `frontend/admin.html`，`export_static.py`／`daily_job.py` 會自動複製成 `docs/admin.html`；修改 `frontend/admin.html` 後記得重新匯出並 push。

### 修改前端後重新匯出 docs/

```powershell
python -X utf8 backend\export_static.py        # 只重新匯出 docs/（用現有快取）
git add docs frontend && git commit -m "feat: update dashboard UI" && git push
```

> `docs/index.html` 是「內嵌 CSS／JS ＋ data/site.js」的單一檔案；改動 `frontend/*` 後必須重新執行 `export_static.py` 或 `daily_job.py`，Pages 才會更新。

---

## 6. 常見問題

| 問題 | 處理 |
|---|---|
| Pages 顯示 404 | 確認 Settings → Pages 已設 `main`／`/docs`；等 1–3 分鐘；`docs/.nojekyll` 存在；`docs/index.html` 已 push |
| Actions 失敗：`pip install` | 檢查 `requirements.txt`；workflow 用 Python 3.12 |
| Actions 顯示部分股票失敗 | `daily_job` 以 0 退出並保留舊快取，Dashboard 標「⏳ 快取未更新」；稍後手動 `gh workflow run daily.yml` 重試 |
| 全部刷新失敗且無任何日線 | `daily_job` 退出碼 2、workflow 失敗；檢查騰訊網絡／API 欄位變動，或先 `skip_refresh=true` 用舊快取匯出 |
| GitHub 版某日冇更新（Pages 停留前幾日） | 先睇 repo **Actions** 有冇當日 `schedule` 執行；GitHub 免費 cron 可能延遲或漏跑（2026-12-28 就 0 次 schedule run）。2026-12-29 起已改 5 次排程＋`--skip-if-fresh`；如仍見未更新，到 Actions 手動 **Run workflow**，或設定外部 cron 用 `repository_dispatch`。Dashboard 資料落後時資訊列會顯示 `🚨 資料未更新：應有 … 收市數據，但頁面只到 …` |
| 新加入股票顯示 `⏳ 新上市（未有日線）`／`⏳ 新上市` | 正常：騰訊報價 `[40]='U'` 代表已招股但未開始交易，暫時未有日線，不計入數據異常；正式上市有成交後，下次刷新／Actions 會自動下載日線並計算，無需重新加入 |
| 本機錯過 17:30／當時未開機 | `start.bat` 的本機自動刷新已改為**補跑式**：開機後每 30 秒檢查騰訊 00700 的最新完成交易日，如落後就自動刷新＋匯出（週末／假日不會重複）；詳見 `/api/health` 的 `auto_refresh.mode = catch-up` |
| 靜態版看不到資料 | 打開 browser console 看 `data/site.js` 是否 404；`docs/index.html` 必須有 `window.__RT_STATIC__ = true` 及 `<script src="data/site.js">`；可 local 用 `start` 或雙擊 `docs/index.html`（site.js 經 file:// 亦可）測試 |
| 想改回 QFQ 數據 | 本版刻意用 raw 價；如需 QFQ 可自行在 `free_data.py` 改用騰訊 `qfq` 端點（`newfqkline` 已是 raw，需另接），並在 README 說明差異 |
| 本機 8765 埠被佔用 | `python backend\app.py --port 9000`；或 `stop.bat` 停止舊程序 |
| 通知重複／收不到 | 檢查 Secrets 名稱是否正確、bot 是否在群組；用 `--test-send` 測試；去重只針對相同結果指紋，市況變動會再發 |
| Admin 頁 404 | 確認 `docs/admin.html` 已 push（`python backend\export_static.py` 會自動複製）；本機用 `http://127.0.0.1:8765/admin.html` |
| Admin 連線 401／403／404 | 401 = token 無效或過期；403 = token 權限不足（需 `Contents: Read and write`；觸發 Actions 需 `Actions: Read and write`／classic `workflow` scope）或限流；404 = repo 名稱打錯或 token 沒有該 repo 權限 |
| Admin 儲存 409 | `watchlist.csv` 剛被其他人／Actions 更新，按「⟳ 重新載入」後再試（程式已自動重試一次） |
| Admin 儲存成功但 Dashboard 未更新 | 若未勾選「儲存後立即觸發 GitHub Actions」，請到 Actions 手動 Run workflow；或 Pages 仍在部署（等 1–2 分鐘再「重新載入」） |
| Admin 不想留 token | 取消勾選「記住 token」只存 `sessionStorage`（關閉分頁即清），或按「清除 token」 |

---

## 7. 安全及私隱

- 只使用公開市場數據及公開 GitHub Pages；不要把 Telegram token 寫入檔案或 commit（只用環境變數／GitHub Secrets）。
- 請勿把個人資料、付費數據或券商 API 密鑰放入 repo。
- Admin 管理頁（`admin.html`）不會儲存任何 token 到伺服器；token 只在使用者瀏覽器內，直接與 `api.github.com` 通訊。建議用只授權此 repo、只開 `Contents`＋`Actions` 權限的 Fine-grained token，並設定到期日；如在共用電腦使用，請勿勾選「記住 token」。
