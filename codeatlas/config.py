"""CodeAtlas 配置。所有路径/模型设置都可通过环境变量覆盖。"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=False)

# 源码检出（仓库）模式：数据与模型放在项目内；pip 安装模式：放到用户目录
_IS_SOURCE_CHECKOUT = (PROJECT_ROOT / "pyproject.toml").exists()
_DEFAULT_DATA_DIR = (PROJECT_ROOT / "data" / "projects") if _IS_SOURCE_CHECKOUT else (Path.home() / ".codeatlas" / "projects")
_DEFAULT_MODEL_DIR = ((PROJECT_ROOT / "models" / "multilingual-e5-small") if _IS_SOURCE_CHECKOUT
                      else (Path.home() / ".codeatlas" / "models" / "multilingual-e5-small"))


def _env(name: str, *fallbacks: str, default: str = "") -> str:
    """读取环境变量；兼容旧版本 REPOPILOT_* 名称。"""
    for key in (name,) + fallbacks:
        val = os.getenv(key)
        if val is not None and str(val).strip() != "":
            return val
    return default

DATA_DIR = Path(_env("CODEATLAS_DATA_DIR", "REPOPILOT_DATA_DIR", default=str(_DEFAULT_DATA_DIR)))

HF_CACHE_DIR = Path(_env("CODEATLAS_HF_CACHE", "REPOPILOT_HF_CACHE", default=str(PROJECT_ROOT / ".hf_cache")))
os.environ.setdefault("HF_HOME", str(HF_CACHE_DIR))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

DEFAULT_EMBED_MODEL = "intfloat/multilingual-e5-small"
EMBED_MODEL = _env("CODEATLAS_EMBED_MODEL", "REPOPILOT_EMBED_MODEL", default=DEFAULT_EMBED_MODEL)
LOCAL_EMBED_DIR = Path(_env("CODEATLAS_MODEL_DIR", "REPOPILOT_MODEL_DIR", default=str(_DEFAULT_MODEL_DIR)))


def get_data_dir() -> Path:
    """动态读取，便于测试时通过环境变量重定向。"""
    return Path(_env("CODEATLAS_DATA_DIR", "REPOPILOT_DATA_DIR", default=str(DATA_DIR)))


def llm_settings() -> dict:
    """在调用时读取环境变量，方便测试与运行时切换。"""
    base_url = (
        _env("CODEATLAS_LLM_BASE_URL", "REPOPILOT_LLM_BASE_URL", "LOCAL_LLM_BASE_URL", "OPENAI_BASE_URL")
        or ""
    ).strip()
    api_key = (
        _env("CODEATLAS_LLM_API_KEY", "REPOPILOT_LLM_API_KEY", "LOCAL_LLM_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY")
        or ""
    ).strip()
    model = (
        _env("CODEATLAS_LLM_MODEL", "REPOPILOT_LLM_MODEL", "LOCAL_LLM_MODEL", "LLM_MODEL")
        or ""
    ).strip()
    switch = _env("CODEATLAS_LLM", "REPOPILOT_LLM", default="on").strip().lower()
    enabled = switch not in ("off", "0", "false", "no") and bool(base_url and api_key and model)
    return {"base_url": base_url, "api_key": api_key, "model": model, "enabled": enabled}


def local_model_ready(model_dir: Path | None = None) -> bool:
    """本地多语言嵌入模型文件是否完整。"""
    d = Path(model_dir) if model_dir else LOCAL_EMBED_DIR
    required = ("config.json", "model.safetensors", "tokenizer.json", "sentencepiece.bpe.model")
    return all((d / name).exists() for name in required)


def embed_model_name() -> str:
    env = _env("CODEATLAS_EMBED_MODEL", "REPOPILOT_EMBED_MODEL")
    if env:
        return env
    return str(LOCAL_EMBED_DIR)


def model_storage_name(name: str) -> str:
    """写入索引 meta 的可移植名称（避免出现本机绝对路径）。"""
    try:
        if Path(name).resolve() == LOCAL_EMBED_DIR.resolve():
            return "models/multilingual-e5-small"
    except OSError:
        pass
    return name


def resolve_embed_model(value: str | None) -> str:
    """把 meta 中记录的模型名解析为当前机器可用的路径或 HF 名称。"""
    if not value:
        return embed_model_name()
    if value.startswith("local:"):
        return str(LOCAL_EMBED_DIR)
    if value in ("models/multilingual-e5-small", str(LOCAL_EMBED_DIR), "multilingual-e5-small"):
        if local_model_ready():
            return str(LOCAL_EMBED_DIR)
        return value
    p = Path(value)
    if p.is_absolute():
        if p.exists():
            return str(p)
        # 旧索引里可能是别的机器上的绝对路径
        if local_model_ready():
            return str(LOCAL_EMBED_DIR)
        return DEFAULT_EMBED_MODEL
    rel = PROJECT_ROOT / value
    if rel.exists():
        return str(rel)
    return value
