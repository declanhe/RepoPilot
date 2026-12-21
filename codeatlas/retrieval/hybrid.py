"""混合检索：BM25 + 向量 + RRF + GraphRerank。"""
from __future__ import annotations

import numpy as np

from .bm25 import BM25Index
from .embedder import Embedder
from .rerank import rerank
from .tokenizer import tokenize

_TEST_INTENT_WORDS = ("test", "测试", "单测", "pytest", "unittest", "用例")


def is_test_path(path: str) -> bool:
    low = (path or "").lower()
    name = low.rsplit("/", 1)[-1]
    return low.startswith(("tests/", "test/")) or "/tests/" in low or "/test/" in low or name.startswith("test_") or name.endswith("_test.py")


class Retriever:
    def __init__(self, index):
        self.index = index
        self._bm25: BM25Index | None = None
        self._embedder: Embedder | None = None
        self._non_test_indices: set[int] | None = None

    # -- 基础检索 ------------------------------------------------------------
    def bm25(self) -> BM25Index:
        if self._bm25 is None:
            docs = [
                tokenize((c.get("title") or "") + "\n" + (c.get("text") or ""))
                for c in self.index.chunks
            ]
            self._bm25 = BM25Index(docs)
        return self._bm25

    def embedder(self) -> Embedder:
        if self._embedder is None:
            from .. import config
            model = config.resolve_embed_model(self.index.meta.get("embed_model"))
            self._embedder = Embedder(model)
        return self._embedder

    def _allowed_indices(self, query: str, expansion: list[str] | None,
                         include_tests: bool | None) -> set[int] | None:
        """默认剔除测试文件分块（除非查询显式在问测试）。"""
        if self._non_test_indices is None:
            self._non_test_indices = {
                i for i, c in enumerate(self.index.chunks) if not is_test_path(c["path"])
            }
        if include_tests is None:
            low = (query + " " + " ".join(expansion or [])).lower()
            include_tests = any(w in low for w in _TEST_INTENT_WORDS)
        if include_tests:
            return None
        return self._non_test_indices

    def bm25_search(self, query: str, expansion: list[str] | None = None,
                    top_k: int = 40, allowed: set[int] | None = None) -> list[tuple[int, float]]:
        exp = " ".join(expansion or [])
        tokens = tokenize(query + (" " + exp if exp else ""))
        n = len(self.index.chunks)
        raw = self.bm25().search(tokens, top_k=n if allowed is not None else min(top_k, max(1, n)))
        if allowed is not None:
            raw = [(i, s) for i, s in raw if i in allowed]
        return raw[:top_k]

    def dense_search(self, query: str, expansion: list[str] | None = None,
                     top_k: int = 40, allowed: set[int] | None = None) -> list[tuple[int, float]]:
        if self.index.embeddings is None or not len(self.index.chunks):
            return []
        exp = " ".join(expansion or [])
        # 有查询扩展时，向量检索只用扩展关键词（跨语言代码检索更准）
        q_text = exp if exp else query
        qvec = self.embedder().encode_query(q_text)
        scores = self.index.embeddings @ qvec
        n = len(scores)
        k = min(n, max(top_k, 1))
        if allowed is not None:
            allowed_arr = np.fromiter(allowed, dtype=np.int64)
            if allowed_arr.size == 0:
                return []
            vals = scores[allowed_arr]
            kk = min(len(vals), k)
            if kk < len(vals):
                sel = np.argpartition(-vals, kk - 1)[:kk]
            else:
                sel = np.arange(len(vals))
            idxs = allowed_arr[sel]
            order = np.argsort(-scores[idxs], kind="stable")
            return [(int(idxs[j]), float(scores[idxs[j]])) for j in order]
        if k < n:
            idxs = np.argpartition(-scores, k - 1)[:k]
        else:
            idxs = np.arange(n)
        idxs = sorted((int(i) for i in idxs), key=lambda i: -float(scores[i]))
        return [(i, float(scores[i])) for i in idxs]

    # -- 命中对象 ------------------------------------------------------------
    def _hit(self, idx: int, score: float, scores: dict, reasons: list[str]) -> dict:
        ch = self.index.chunks[idx]
        sym = None
        sid = ch.get("symbol_id")
        if sid:
            sym = self.index.symbol_by_id.get(sid)
        return {
            "chunk_id": ch["id"],
            "score": round(float(score), 6),
            "scores": {k: round(float(v), 6) for k, v in scores.items()},
            "reasons": reasons,
            "title": ch["title"],
            "kind": ch["kind"],
            "path": ch["path"],
            "start_line": ch["start_line"],
            "end_line": ch["end_line"],
            "symbol_id": sid,
            "module": ch.get("module"),
            "signature": sym.get("signature", "") if sym else "",
            "docstring": (sym.get("docstring", "") if sym else ""),
            "snippet": (ch.get("text") or "")[:320],
        }

    # -- 对外入口 ------------------------------------------------------------
    def retrieve(self, query: str, top_k: int = 8, mode: str = "hybrid_rerank",
                 expansion: list[str] | None = None,
                 include_tests: bool | None = None) -> list[dict]:
        """mode: bm25 | dense | hybrid | hybrid_rerank"""
        n_chunks = len(self.index.chunks)
        if n_chunks == 0:
            return []
        cand_k = max(60, top_k * 4)
        allowed = self._allowed_indices(query, expansion, include_tests)

        bm25_pairs = self.bm25_search(query, expansion, top_k=cand_k, allowed=allowed)
        dense_pairs = self.dense_search(query, expansion, top_k=cand_k, allowed=allowed)
        bm25_map = {i: s for i, s in bm25_pairs}
        dense_map = {i: s for i, s in dense_pairs}
        bm25_rank = {i: r for r, (i, _) in enumerate(bm25_pairs)}
        dense_rank = {i: r for r, (i, _) in enumerate(dense_pairs)}

        if mode == "bm25":
            hits = []
            for i, s in bm25_pairs[:top_k]:
                hits.append(self._hit(i, s, {"bm25": s}, ["BM25 关键词"]))
            return hits
        if mode == "dense":
            if not dense_pairs:
                return []
            return [
                self._hit(i, s, {"dense": s}, ["语义向量"])
                for i, s in dense_pairs[:top_k]
            ]

        # RRF 融合
        cand_ids = set(bm25_rank) | set(dense_rank)
        rrf_map: dict[int, float] = {}
        for i in cand_ids:
            rrf_map[i] = (
                1.0 / (60 + bm25_rank.get(i, 10 ** 6))
                + 1.0 / (60 + dense_rank.get(i, 10 ** 6))
            )
        ordered = sorted(cand_ids, key=lambda i: (-rrf_map[i], i))[:cand_k]

        if mode == "hybrid":
            return [
                self._hit(
                    i, rrf_map[i],
                    {"bm25": bm25_map.get(i, 0.0), "dense": dense_map.get(i, 0.0), "rrf": rrf_map[i]},
                    (["BM25 关键词"] if i in bm25_map else []) + (["语义向量"] if i in dense_map else []) + ["RRF 融合"],
                )
                for i in ordered[:top_k]
            ]

        # hybrid_rerank
        cands = [
            {"idx": i, "bm25": bm25_map.get(i, 0.0), "dense": dense_map.get(i, 0.0), "rrf": rrf_map[i]}
            for i in ordered
        ]
        ranked = rerank(self.index, query, cands, top_k=top_k, expansion=expansion)
        hits = []
        for r in ranked:
            i = r["idx"]
            hits.append(self._hit(
                i, r["score"],
                {"bm25": bm25_map.get(i, 0.0), "dense": dense_map.get(i, 0.0),
                 "rrf": rrf_map[i], "rerank": r["score"]},
                r["reasons"] or ["RRF 融合"],
            ))
        return hits
