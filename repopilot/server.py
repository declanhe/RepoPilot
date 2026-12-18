"""FastAPI 服务：REST API + 静态前端。"""
from __future__ import annotations

from contextlib import asynccontextmanager
import json
import shutil
import subprocess
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analysis, config, qa
from .ingest import ingest_repo, slugify
from .llm import LLMClient
from .store import ProjectIndex, list_projects

STATIC_DIR = Path(__file__).resolve().parent / "static"
_index_cache: dict[str, ProjectIndex] = {}
_cache_lock = threading.Lock()


def _dataset() -> dict:
    path = config.PROJECT_ROOT / "eval" / "datasets.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def get_index(slug: str) -> ProjectIndex:
    with _cache_lock:
        if slug in _index_cache:
            return _index_cache[slug]
    try:
        idx = ProjectIndex.load(slug)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    with _cache_lock:
        _index_cache[slug] = idx
    return idx


class HistoryItem(BaseModel):
    role: str
    content: str


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    history: list[HistoryItem] = []
    use_llm: bool = True
    top_k: int = 6


class PathBody(BaseModel):
    goal: str = Field(min_length=1, max_length=2000)
    target_symbol_id: str | None = None
    use_llm: bool = True


class ImpactBody(BaseModel):
    symbol_id: str = Field(min_length=1)


class IngestBody(BaseModel):
    path: str | None = None
    url: str | None = None
    name: str | None = None
    include_tests: bool = True
    embed: bool = True


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        def _warm():
            try:
                projects = list_projects()
                if projects:
                    idx = get_index(projects[0]["id"])
                    idx.retriever().bm25()
                    if idx.embeddings is not None:
                        idx.retriever().embedder().encode_query("warmup")
            except Exception:
                pass
        threading.Thread(target=_warm, daemon=True).start()
        yield

    app = FastAPI(title="RepoPilot", version="1.0.0", docs_url="/api/docs", redoc_url=None,
                  lifespan=lifespan)

    # -- 静态页面 ------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def index_page():
        return FileResponse(STATIC_DIR / "index.html")

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # -- 基础 ----------------------------------------------------------------
    @app.get("/api/health")
    def health():
        client = LLMClient()
        return {
            "ok": True,
            "llm": {"available": client.available, "model": client.model if client.available else None},
            "projects": len(list_projects()),
        }

    @app.get("/api/projects")
    def projects():
        return {"projects": list_projects()}

    @app.post("/api/projects/demo")
    def demo_project():
        """一键加载示例项目 requests（不存在时自动克隆并索引）。"""
        from .bootstrap import ensure_demo_project
        try:
            meta = ensure_demo_project(embed=True)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"示例项目准备失败: {type(exc).__name__}: {exc}")
        with _cache_lock:
            _index_cache.pop(meta["id"], None)
        return {"ok": True, "project": {"id": meta["id"], "name": meta["name"], "stats": meta.get("stats", {})}}

    @app.post("/api/projects/ingest")
    def ingest(body: IngestBody):
        if not body.path and not body.url:
            raise HTTPException(status_code=400, detail="请提供本地仓库路径或 Git URL")
        clone_dir = None
        if body.url:
            name = body.name or body.url.rstrip("/").split("/")[-1].removesuffix(".git")
            clone_dir = config.PROJECT_ROOT / "data" / "clones" / slugify(name)
            if clone_dir.exists():
                shutil.rmtree(clone_dir, ignore_errors=True)
            clone_dir.parent.mkdir(parents=True, exist_ok=True)
            try:
                proc = subprocess.run(
                    ["git", "clone", "--depth", "1", "--", body.url, str(clone_dir)],
                    capture_output=True, text=True, timeout=180,
                )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"git clone 失败: {exc}")
            if proc.returncode != 0:
                raise HTTPException(status_code=400, detail=f"git clone 失败: {proc.stderr[-300:]}")
            repo_path = clone_dir
            name = body.name or name
        else:
            repo_path = Path(body.path).expanduser()
            if not repo_path.is_absolute():
                repo_path = (config.PROJECT_ROOT / repo_path).resolve()
            if not repo_path.is_dir():
                raise HTTPException(status_code=400, detail=f"目录不存在: {repo_path}")
            name = body.name or repo_path.name
        try:
            meta = ingest_repo(repo_path, name=name, include_tests=body.include_tests,
                               embed=body.embed)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"索引失败: {type(exc).__name__}: {exc}")
        with _cache_lock:
            _index_cache.pop(meta["id"], None)
        return {"ok": True, "project": {"id": meta["id"], "name": meta["name"], "stats": meta["stats"]}}

    # -- 概览 ----------------------------------------------------------------
    @app.get("/api/projects/{slug}/summary")
    def project_summary(slug: str):
        idx = get_index(slug)
        out = analysis.summary(idx)
        ds = _dataset().get(slug, {})
        out["sample_questions"] = [q["question"] for q in ds.get("questions", [])][:5]
        out["project"] = {
            "id": idx.meta.get("id", slug),
            "name": idx.meta.get("name", slug),
            "source": idx.meta.get("source", ""),
            "created_at": idx.meta.get("created_at", ""),
            "embed_model": idx.meta.get("embed_model") or None,
            "embed_error": idx.meta.get("embed_error"),
            "duration_sec": idx.meta.get("duration_sec"),
        }
        return out

    # -- 检索与问答 ----------------------------------------------------------
    @app.get("/api/projects/{slug}/search")
    def search(slug: str, q: str = Query(min_length=1), mode: str = "hybrid_rerank",
               top_k: int = Query(default=8, ge=1, le=30)):
        idx = get_index(slug)
        if mode not in ("bm25", "dense", "hybrid", "hybrid_rerank"):
            raise HTTPException(status_code=400, detail="不支持的检索模式")
        try:
            hits = qa.search(idx, q, mode=mode, top_k=top_k)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"检索失败: {type(exc).__name__}: {exc}")
        return {"query": q, "mode": mode, "hits": hits}

    @app.post("/api/projects/{slug}/ask")
    def ask(slug: str, body: AskBody):
        idx = get_index(slug)
        history = [{"role": h.role, "content": h.content} for h in body.history]
        try:
            return qa.answer(idx, body.question, history=history,
                             use_llm=body.use_llm, top_k=body.top_k)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"问答失败: {type(exc).__name__}: {exc}")

    # -- 符号与代码 ----------------------------------------------------------
    @app.get("/api/projects/{slug}/symbols/search")
    def symbols_search(slug: str, q: str = "", limit: int = Query(default=12, ge=1, le=50),
                       include_modules: bool = False):
        idx = get_index(slug)
        return {"query": q, "symbols": analysis.find_symbols(idx, q, limit=limit, include_modules=include_modules)}

    @app.get("/api/projects/{slug}/symbol/{symbol_id:path}")
    def symbol_detail(slug: str, symbol_id: str):
        idx = get_index(slug)
        try:
            return analysis.symbol_detail(idx, symbol_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @app.get("/api/projects/{slug}/chunk/{chunk_id:path}")
    def chunk_detail(slug: str, chunk_id: str):
        idx = get_index(slug)
        ch = idx.chunk_by_id.get(chunk_id)
        if not ch:
            raise HTTPException(status_code=404, detail=f"分块不存在: {chunk_id}")
        sym = idx.symbol_by_id.get(ch.get("symbol_id") or "")
        out_sym = None
        if sym:
            out_sym = {
                **sym,
                "title": sym["qualname"] if sym["kind"] != "module" else sym["module"],
            }
        return {"chunk": ch, "symbol": out_sym}

    # -- 图谱 ----------------------------------------------------------------
    @app.get("/api/projects/{slug}/graph")
    def graph(slug: str, kind: str = "module", focus: str | None = None,
              depth: int = Query(default=2, ge=1, le=4), limit: int = Query(default=180, ge=10, le=300)):
        idx = get_index(slug)
        if kind not in ("module", "call"):
            raise HTTPException(status_code=400, detail="kind 仅支持 module / call")
        return analysis.graph_data(idx, kind=kind, focus=focus, depth=depth, limit=limit)

    # -- 学习路径 / 影响分析 --------------------------------------------------
    @app.post("/api/projects/{slug}/learning-path")
    def learning_path(slug: str, body: PathBody):
        idx = get_index(slug)
        try:
            return analysis.learning_path(idx, body.goal, target_symbol_id=body.target_symbol_id,
                                          use_llm=body.use_llm)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"学习路径生成失败: {type(exc).__name__}: {exc}")

    @app.post("/api/projects/{slug}/impact")
    def impact(slug: str, body: ImpactBody):
        idx = get_index(slug)
        try:
            return analysis.impact_analysis(idx, body.symbol_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"影响分析失败: {type(exc).__name__}: {exc}")

    return app


app = create_app()
