#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PORT="${1:-8765}"

if [ ! -x ".venv/bin/python" ]; then
  echo "[RepoPilot] 首次运行，创建虚拟环境并安装依赖 ..."
  if command -v uv >/dev/null 2>&1; then
    uv venv .venv --python 3.12 || uv venv .venv
    uv pip install --python .venv/bin/python -r requirements.txt
  else
    python3 -m venv .venv
    .venv/bin/python -m pip install -U pip >/dev/null
    .venv/bin/python -m pip install -r requirements.txt
  fi
  echo "[RepoPilot] 准备嵌入模型（约 470MB，仅首次需要）..."
  .venv/bin/python -m repopilot fetch-model || echo "[RepoPilot] 模型下载失败，可稍后重试 fetch-model"
fi

echo "[RepoPilot] 服务启动后请打开 http://127.0.0.1:${PORT}"
exec .venv/bin/python -m repopilot serve --port "${PORT}"
