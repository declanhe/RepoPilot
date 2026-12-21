"""首次使用辅助：下载嵌入模型、准备示例项目（requests）。

命令行入口：
    python -m codeatlas fetch-model   # 下载本地嵌入模型（ModelScope，约 470MB）
    python -m codeatlas demo          # 克隆并索引示例仓库 requests
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from . import config

DEMO_NAME = "requests"
DEMO_REPO_URL = "https://github.com/psf/requests.git"
DEMO_ZIP_URL = "https://github.com/psf/requests/archive/refs/heads/main.zip"

# ModelScope 上 intfloat/multilingual-e5-small 的文件（与 HF 布局一致）
MODEL_FILES = [
    "config.json",
    "modules.json",
    "sentence_bert_config.json",
    "sentencepiece.bpe.model",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "1_Pooling/config.json",
    "model.safetensors",
]
MODELSCOPE_BASE = (
    "https://modelscope.cn/api/v1/models/AI-ModelScope/multilingual-e5-small/repo"
    "?Revision=master&FilePath="
)


def _default_progress(message: str) -> None:
    try:
        print(f"[CodeAtlas] {message}", flush=True)
    except Exception:
        pass


def _download_file(url: str, dst: Path, progress=None, label: str = "", retries: int = 3) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "CodeAtlas/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp, open(tmp, "wb") as f:
                total = 0
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    total += len(chunk)
            os.replace(tmp, dst)
            if progress and label:
                progress(f"{label} 下载完成（{total / 1e6:.1f} MB）")
            return
        except Exception as exc:  # 网络抖动重试
            last_err = exc
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise RuntimeError(f"下载 {label or dst.name} 失败: {last_err}")


def download_model(force: bool = False, progress=None, target_dir: str | Path | None = None) -> Path:
    """下载本地嵌入模型（优先 ModelScope 镜像）。已存在则直接返回。"""
    progress = progress or _default_progress
    target = Path(target_dir) if target_dir else config.LOCAL_EMBED_DIR
    if config.local_model_ready(target) and not force:
        progress(f"嵌入模型已就绪：{target}")
        return target
    target.mkdir(parents=True, exist_ok=True)
    progress(f"正在下载嵌入模型 multilingual-e5-small 到 {target}（约 470MB，仅首次需要）…")
    for rel in MODEL_FILES:
        dst = target / rel
        url = MODELSCOPE_BASE + urllib.parse.quote(rel)
        _download_file(url, dst, progress=progress, label=rel)
    if not config.local_model_ready(target):
        raise RuntimeError("模型文件不完整，请检查网络后重新执行 `python -m codeatlas fetch-model`")
    progress("嵌入模型下载完成，可离线使用。")
    return target


def demo_repo_dir() -> Path:
    return config.PROJECT_ROOT / "sample_repo" / DEMO_NAME


def _clone_demo_repo(repo_dir: Path, progress) -> None:
    if repo_dir.exists():
        shutil.rmtree(repo_dir, ignore_errors=True)
    repo_dir.parent.mkdir(parents=True, exist_ok=True)
    progress(f"正在获取示例仓库 {DEMO_NAME} …")
    try:
        proc = subprocess.run(
            ["git", "clone", "--depth", "1", "--", DEMO_REPO_URL, str(repo_dir)],
            capture_output=True, text=True, timeout=300,
        )
        if proc.returncode == 0 and any(repo_dir.glob("*.py")):
            return
        last_err = (proc.stderr or "").strip()[-200:]
    except Exception as exc:  # git 不可用 / 网络问题 → 尝试 zip 下载
        last_err = str(exc)
    # 回退：下载 zip 并解压
    tmp_zip = repo_dir.parent / "_requests.zip"
    _download_file(DEMO_ZIP_URL, tmp_zip, progress=progress, label="requests.zip")
    extract_tmp = repo_dir.parent / "_requests_extract"
    if extract_tmp.exists():
        shutil.rmtree(extract_tmp, ignore_errors=True)
    with zipfile.ZipFile(tmp_zip) as zf:
        zf.extractall(extract_tmp)
    inner = next((p for p in extract_tmp.iterdir() if p.is_dir()), None)
    if inner is None:
        raise RuntimeError(f"无法获取示例仓库：{last_err}")
    shutil.move(str(inner), str(repo_dir))
    shutil.rmtree(extract_tmp, ignore_errors=True)
    try:
        tmp_zip.unlink()
    except OSError:
        pass


def ensure_demo_project(embed: bool = True, progress=None, data_dir: str | Path | None = None) -> dict:
    """返回已经索引好的 requests 示例项目 meta；不存在则自动克隆并索引。"""
    progress = progress or _default_progress
    out_root = Path(data_dir) if data_dir else config.get_data_dir()
    meta_path = out_root / DEMO_NAME / "meta.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            # 旧索引如果没有向量且本次要求向量，则重新构建
            if not embed or meta.get("embed_model"):
                return meta
        except Exception:
            pass

    repo_dir = demo_repo_dir()
    if not (repo_dir / ".git").exists() and not any(repo_dir.glob("*.py")):
        _clone_demo_repo(repo_dir, progress)
    else:
        progress(f"使用已有示例仓库：{repo_dir}")

    from .ingest import ingest_repo
    return ingest_repo(repo_dir, name=DEMO_NAME, embed=embed, data_dir=out_root, progress=progress)
