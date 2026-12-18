@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [RepoPilot] 首次运行，先执行安装脚本 setup.bat ...
  call "%~dp0setup.bat" --no-pause
  if not exist ".venv\Scripts\python.exe" (
    echo [RepoPilot] 安装未完成，请查看上方提示。
    pause
    exit /b 1
  )
)
echo [RepoPilot] 正在启动，2 秒后自动打开 http://127.0.0.1:8765
start "" /min cmd /c "timeout /t 2 /nobreak >nul & start "" http://127.0.0.1:8765"
.venv\Scripts\python.exe -m repopilot serve --port 8765
