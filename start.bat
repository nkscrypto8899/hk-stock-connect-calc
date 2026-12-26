@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  where py >nul 2>nul
  if errorlevel 1 (
    echo [ERROR] Python not found. Please install Python 3.11+ and add it to PATH.
    pause
    exit /b 1
  )
  set "PYEXE=py -3"
) else (
  set "PYEXE=python"
)

%PYEXE% -c "import fastapi, uvicorn, pandas, curl_cffi" >nul 2>nul
if errorlevel 1 (
  echo Installing dependencies from requirements.txt ...
  %PYEXE% -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [ERROR] pip install failed. Please check your network / Python installation.
    pause
    exit /b 1
  )
)

echo.
echo Starting HK Stock Connect Calculator (free Tencent data, no Futu API) ...
echo URL: http://127.0.0.1:8765
echo Browser will open automatically. Press Ctrl+C or run stop.bat to stop.
echo.

%PYEXE% -X utf8 backend\app.py --port 8765 %*

echo.
echo Server stopped. Press any key to close...
pause >nul
