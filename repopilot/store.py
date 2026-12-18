"""索引持久化与加载。"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from . import config


def _load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


class ProjectIndex:
    def __init__(self, slug: str, meta: dict, chunks: list[dict], symbols: list[dict],
                 call_edges: list[dict], module_graph: dict, module_imports: dict,
                 entry_points: list[dict], embeddings: np.ndarray | None = None,
                 embedding_ids: list[str] | None = None):
        self.slug = slug
        self.meta = meta
        self.chunks = chunks
        self.symbols = symbols
        self.call_edges = call_edges
        self.module_graph = module_graph
        self.module_imports = module_imports
        self.entry_points = entry_points
        self.embeddings = embeddings
        self.embedding_ids = embedding_ids or []
        self._bm25 = None
        self._retriever = None

        self.chunk_by_id = {c["id"]: c for c in chunks}
        self.symbol_by_id = {s["id"]: s for s in symbols}
        self.symbol_by_dotted = {
            f"{s['module']}.{s['qualname']}": s["id"]
            for s in symbols if s["kind"] not in ("module",)
        }
        self.module_symbol_by_name = {
            s["name"] if s["kind"] == "module" and s["name"] == s["module"] else s["module"]: s["id"]
            for s in symbols if s["kind"] == "module"
        }
        # 统一为 module name → symbol id
        for s in symbols:
            if s["kind"] == "module":
                self.module_symbol_by_name[s["module"]] = s["id"]

        # 调用图邻接
        self.callees_by_caller: dict[str, list[dict]] = defaultdict(list)
        self.callers_by_callee: dict[str, list[dict]] = defaultdict(list)
        for e in call_edges:
            self.callees_by_caller[e["caller"]].append(e)
            self.callers_by_callee[e["callee"]].append(e)

        # 模块依赖邻接
        self.module_out: dict[str, set[str]] = defaultdict(set)
        self.module_in: dict[str, set[str]] = defaultdict(set)
        self.module_node_by_id = {n["id"]: n for n in module_graph.get("nodes", [])}
        for e in module_graph.get("edges", []):
            self.module_out[e["source"]].add(e["target"])
            self.module_in[e["target"]].add(e["source"])
        self.entry_by_symbol = {e["symbol_id"]: e for e in entry_points}

        self._relation_atoms: dict[tuple[str, str], int] | None = None
        self._callers_index: dict[str, list[str]] | None = None
        self._callees_index: dict[str, list[str]] | None = None

    # -- 加载/列表 -----------------------------------------------------------
    @classmethod
    def load(cls, slug: str, data_dir: str | Path | None = None) -> "ProjectIndex":
        root = Path(data_dir) if data_dir else config.get_data_dir()
        d = root / slug
        if not (d / "meta.json").exists():
            raise FileNotFoundError(f"项目索引不存在: {slug} ({d})")
        meta = _load_json(d / "meta.json", {})
        chunks = _load_jsonl(d / "chunks.jsonl")
        symbols = _load_json(d / "symbols.json", [])
        call_edges = _load_json(d / "call_edges.json", [])
        module_graph = _load_json(d / "module_graph.json", {"nodes": [], "edges": []})
        module_imports = _load_json(d / "module_imports.json", {})
        entry_points = _load_json(d / "entry_points.json", [])
        embed_ids = _load_json(d / "embedding_ids.json", [])
        embeddings = None
        emb_path = d / "embeddings.npy"
        if emb_path.exists() and meta.get("embed_model"):
            try:
                arr = np.load(emb_path)
                if len(arr) == len(chunks) and arr.ndim == 2:
                    embeddings = arr.astype("float32")
            except Exception:
                embeddings = None
        return cls(slug=slug, meta=meta, chunks=chunks, symbols=symbols,
                   call_edges=call_edges, module_graph=module_graph,
                   module_imports=module_imports, entry_points=entry_points,
                   embeddings=embeddings, embedding_ids=embed_ids)

    # -- 辅助 ----------------------------------------------------------------
    @property
    def stats(self) -> dict:
        return self.meta.get("stats", {})

    def title_of(self, symbol_id: str) -> str:
        s = self.symbol_by_id.get(symbol_id)
        if not s:
            return symbol_id
        if s["kind"] == "module":
            return s["module"]
        return s["qualname"]

    def signature_of(self, symbol_id: str) -> str:
        s = self.symbol_by_id.get(symbol_id)
        return s.get("signature", "") if s else ""

    def callers_set(self, symbol_id: str) -> set[str]:
        if self._callers_index is None:
            self._callers_index = {k: sorted({e["caller"] for e in v})
                                   for k, v in self.callers_by_callee.items()}
        return set(self._callers_index.get(symbol_id, []))

    def callees_set(self, symbol_id: str) -> set[str]:
        if self._callees_index is None:
            self._callees_index = {k: sorted({e["callee"] for e in v})
                                   for k, v in self.callees_by_caller.items()}
        return set(self._callees_index.get(symbol_id, []))

    def module_symbol_id(self, module_name: str) -> str | None:
        return self.module_symbol_by_name.get(module_name)

    def relation_atom(self, a: str, b: str) -> int:
        """无向 1 跳关系等级：0 无关，1 弱（同模块），2 直接调用相邻。"""
        if a == b:
            return 3
        if b in self.callees_set(a) or b in self.callers_set(a):
            return 2
        sa, sb = self.symbol_by_id.get(a), self.symbol_by_id.get(b)
        if sa and sb and sa.get("module") and sa.get("module") == sb.get("module"):
            return 1
        return 0

    def retriever(self):
        if self._retriever is None:
            from .retrieval.hybrid import Retriever
            self._retriever = Retriever(self)
        return self._retriever


def list_projects(data_dir: str | Path | None = None) -> list[dict]:
    root = Path(data_dir) if data_dir else config.get_data_dir()
    if not root.exists():
        return []
    out = []
    for d in sorted(root.iterdir()):
        meta_path = d / "meta.json"
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                out.append({
                    "id": meta.get("id", d.name),
                    "name": meta.get("name", d.name),
                    "source": meta.get("source", ""),
                    "created_at": meta.get("created_at", ""),
                    "stats": meta.get("stats", {}),
                    "embed_model": meta.get("embed_model"),
                })
            except Exception:
                continue
    return out
