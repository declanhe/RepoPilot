@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "NO_PAUSE="
if "%~1"=="--no-pause" set "NO_PAUSE=1"

echo ============================================
echo  RepoPilot 首次安装
echo ============================================

if not exist ".venv\Scripts\python.exe" (
  where uv >nul 2>nul
  if not errorlevel 1 (
    echo [1/3] 使用 uv 创建虚拟环境 ...
    uv venv .venv --python 3.12
    if errorlevel 1 uv venv .venv
    echo [2/3] 安装 Python 依赖 ...
    uv pip install --python .venv\Scripts\python.exe -r requirements.txt
  ) else (
    where python >nul 2>nul
    if errorlevel 1 (
      echo [错误] 未找到 Python 或 uv。请先安装 Python 3.10+，或安装 uv: https://docs.astral.sh/uv/
      if not defined NO_PAUSE pause
      exit /b 1
    )
    echo [1/3] 使用 python 创建虚拟环境 ...
    python -m venv .venv
    echo [2/3] 安装 Python 依赖 ...
    .venv\Scripts\python.exe -m pip install -U pip >nul
    .venv\Scripts\python.exe -m pip install -r requirements.txt
  )
  if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络或 Python 版本（建议 3.10 - 3.12）。
    if not defined NO_PAUSE pause
    exit /b 1
  )
) else (
  echo [1/3] 虚拟环境已存在，跳过创建
  echo [2/3] 依赖已安装（如需更新可执行: uv pip install -r requirements.txt）
)

echo [3/3] 准备嵌入模型（约 470MB，仅首次需要，从 ModelScope 镜像下载）...
.venv\Scripts\python.exe -m repopilot fetch-model
if errorlevel 1 (
  echo [警告] 嵌入模型下载失败。可稍后重试: .venv\Scripts\python.exe -m repopilot fetch-model
  echo        没有模型时仍可使用关键词检索（需要时在网页勾选「不计算向量」）。
)

echo.
echo [RepoPilot] 安装完成。双击 start.bat 启动，首次可在网页中一键加载示例项目或导入自己的仓库。
if not defined NO_PAUSE pause
