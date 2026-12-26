# 安裝依賴並啟動入通價本機 Dashboard（免費騰訊數據，無需 Futu API／OpenD）
# 用法：右鍵 → 使用 PowerShell 執行，或： powershell -ExecutionPolicy Bypass -File .\install_and_run.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$py = $null
if (Get-Command python -ErrorAction SilentlyContinue) { $py = "python" }
elseif (Get-Command py -ErrorAction SilentlyContinue) { $py = "py" }
if (-not $py) { throw "找不到 Python，請先安裝 Python 3.11+ 並加入 PATH。" }

Write-Host "1) 安裝依賴（requirements.txt）..." -ForegroundColor Cyan
& $py -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "pip install 失敗。" }

Write-Host "2) 啟動伺服器：http://127.0.0.1:8765/ （首次載入需數秒）" -ForegroundColor Cyan
Write-Host "   每個交易日 17:30 HKT 後會自動刷新一次；Ctrl+C 停止。" -ForegroundColor DarkGray
& $py -X utf8 (Join-Path $Root "backend\app.py") --port 8765
