@echo off
setlocal
chcp 65001 >nul
set "FOUND="
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8765" ^| findstr "LISTENING"') do (
  echo Stopping server process PID %%a ...
  taskkill /PID %%a /F >nul 2>&1
  set "FOUND=1"
)
if not defined FOUND (
  echo No server is listening on port 8765.
) else (
  echo Server stopped.
)
