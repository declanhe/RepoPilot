"""仓库文件遍历。"""
from __future__ import annotations

import os
from pathlib import Path

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv", "env",
    ".tox", ".nox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "build", "dist",
    ".eggs", "site-packages", "htmlcov", "_build", ".idea", ".vscode", ".github",
    "target", "vendor",
}

DOC_EXTS = {".md", ".markdown", ".rst", ".txt"}
DOC_SKIP_PREFIXES = (
    "history", "changelog", "changes", "license", "authors", "notice", "copying",
    "code_of_conduct", "governance", "security", "requirements", "constraints",
)

MAX_PY_BYTES = 500_000
MAX_DOC_BYTES = 350_000


def _is_doc(rel: str, name: str) -> bool:
    low = name.lower()
    if low.startswith(DOC_SKIP_PREFIXES):
        return False
    parts = rel.split("/")
    if any(p.lower() in ("tests", "test", "testing") for p in parts[:-1]):
        return False
    if low.startswith("readme"):
        return True
    if len(parts) > 1 and parts[0].lower() in ("docs", "doc", "documentation"):
        return True
    top = len(parts) == 1
    if top and low.endswith((".md", ".markdown", ".rst")):
        return True
    return False


def walk_repo(root: Path, include_tests: bool = True) -> dict:
    """返回 {"py": [{path, rel}], "docs": [{path, rel}], "skipped_large": [...]}。"""
    root = Path(root)
    py_files: list[dict] = []
    doc_files: list[dict] = []
    skipped_large: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        kept = []
        for d in sorted(dirnames):
            if d.startswith(".") or d in SKIP_DIRS or d.endswith(".egg-info"):
                continue
            if not include_tests and d.lower() in ("test", "tests", "testing"):
                continue
            if not include_tests and (d == "_build"):
                continue
            kept.append(d)
        dirnames[:] = kept
        for fname in sorted(filenames):
            path = Path(dirpath) / fname
            rel = fname if rel_dir == "." else f"{rel_dir}/{fname}"
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if size == 0:
                continue
            suffix = path.suffix.lower()
            if suffix == ".py":
                if size > MAX_PY_BYTES:
                    skipped_large.append(rel)
                    continue
                py_files.append({"path": path, "rel": rel})
            elif suffix in DOC_EXTS and _is_doc(rel, fname):
                if size > MAX_DOC_BYTES:
                    skipped_large.append(rel)
                    continue
                doc_files.append({"path": path, "rel": rel})
    py_files.sort(key=lambda x: x["rel"])
    doc_files.sort(key=lambda x: x["rel"])
    return {"py": py_files, "docs": doc_files, "skipped_large": skipped_large}


def read_text(path: Path) -> str:
    data = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def detect_src_layout(root: Path) -> bool:
    """判断是否为 src layout（src/<pkg>/__init__.py）。"""
    src = root / "src"
    if not src.is_dir():
        return False
    for init in src.glob("*/__init__.py"):
        if init.is_file():
            return True
    return False


def module_name_for(rel: str, use_src: bool) -> str:
    rel = rel.replace("\\", "/")
    if use_src and rel.startswith("src/"):
        rel = rel[4:]
    if rel.endswith(".py"):
        rel = rel[:-3]
    parts = [p for p in rel.split("/") if p]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else "__root__"
