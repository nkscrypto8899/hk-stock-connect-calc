@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python not found. Please install Python 3.11+ and add it to PATH.
  pause
  exit /b 1
)

python -c "import pandas, curl_cffi" >nul 2>nul
if errorlevel 1 (
  echo Installing dependencies from requirements.txt ...
  python -m pip install -r requirements.txt
)

echo Refreshing free Tencent data, recalculating and exporting docs/ ...
python -X utf8 backend\daily_job.py %*

echo.
echo Done. Press any key to close...
pause >nul
