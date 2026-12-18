"""纯 Python Okapi BM25 实现。"""
from __future__ import annotations

import math
from collections import Counter


class BM25Index:
    def __init__(self, docs_tokens: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.N = len(docs_tokens)
        self.tfs: list[Counter] = [Counter(tokens) for tokens in docs_tokens]
        self.doc_len = [len(tokens) for tokens in docs_tokens]
        total = sum(self.doc_len)
        self.avgdl = (total / self.N) if self.N and total else 1.0
        df: Counter = Counter()
        for tf in self.tfs:
            for term in tf:
                df[term] += 1
        self.df = df
        self.idf = {
            term: math.log(1.0 + (self.N - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    def search(self, query_tokens: list[str], top_k: int = 10) -> list[tuple[int, float]]:
        q = Counter(t for t in query_tokens if t in self.idf)
        if not q or self.N == 0:
            return []
        scores: list[tuple[int, float]] = []
        k1, b, avgdl = self.k1, self.b, self.avgdl
        for idx, tf in enumerate(self.tfs):
            norm = k1 * (1.0 - b + b * self.doc_len[idx] / avgdl)
            s = 0.0
            for term, qf in q.items():
                f = tf.get(term)
                if f:
                    s += self.idf[term] * (f * (k1 + 1.0) / (f + norm)) * (1.0 + 0.3 * (qf - 1))
            if s > 0:
                scores.append((idx, s))
        scores.sort(key=lambda x: (-x[1], x[0]))
        return scores[:top_k]
