"""图感知重排（GraphRerank）。

不依赖外部 Cross-Encoder：利用调用图邻近、符号名匹配、代码/文档意图等特征，
对混合检索候选做轻量重排，并给出可解释的加权理由。
"""
from __future__ import annotations

import re

from .tokenizer import tokenize


def _contains_word(text: str, word: str) -> bool:
    """整词匹配，避免 head 命中 header 这类误报。"""
    if not word:
        return False
    return re.search(r"(?<![a-z0-9_])" + re.escape(word) + r"(?![a-z0-9_])", text) is not None

_DOC_INTENT = (
    "readme", "安装", "使用", "怎么用", "用法", "示例", "教程", "文档", "说明文档",
    "install", "usage", "example", "guide", "getting started", "how to use", "documentation",
)
_IMPL_INTENT = (
    "实现", "在哪", "哪里", "函数", "方法", "类", "调用", "定义", "代码", "逻辑",
    "处理", "流程", "implement", "defined", "definition", "function", "method",
    "class", "call", "where", "locate", "source", "logic", "handled", "process",
)
_METHOD_INTENT = ("方法", "函数", "method", "function", "logic", "逻辑", "实现", "where")
_MODULE_INTENT = ("模块", "目录", "结构", "架构", "模块依赖", "overview", "architecture", "module", "structure", "layout")
_TEST_INTENT = ("测试", "单测", "test", "pytest", "unittest")
_CALL_INTENT = ("调用", "调用链", "谁调用", "caller", "call chain", "called by", "calls")


def _norm(values: list[float]) -> list[float]:
    if not values:
        return []
    lo, hi = min(values), max(values)
    if hi - lo < 1e-12:
        return [0.5 if hi > 0 else 0.0 for _ in values]
    return [(v - lo) / (hi - lo) for v in values]


def rerank(index, query: str, candidates: list[dict], top_k: int = 8,
           expansion: list[str] | None = None) -> list[dict]:
    """candidates: [{"idx", "bm25", "dense", "rrf"}] → [{"idx", "score", "reasons", "base"}]"""
    if not candidates:
        return []
    expansion = expansion or []
    q_text = (query + " " + " ".join(expansion)).lower()
    q_tokens = set(tokenize(query))
    if expansion:
        q_tokens |= set(tokenize(" ".join(expansion)))

    doc_intent = any(w in q_text for w in _DOC_INTENT)
    impl_intent = any(w in q_text for w in _IMPL_INTENT)
    method_intent = any(w in q_text for w in _METHOD_INTENT)
    module_intent = any(w in q_text for w in _MODULE_INTENT)
    test_intent = any(w in q_text for w in _TEST_INTENT)
    call_intent = any(w in q_text for w in _CALL_INTENT)

    n_bm25 = _norm([c.get("bm25", 0.0) for c in candidates])
    n_dense = _norm([c.get("dense", 0.0) for c in candidates])
    n_rrf = _norm([c.get("rrf", 0.0) for c in candidates])

    chunks = [index.chunks[c["idx"]] for c in candidates]
    base_scores = [
        0.40 * n_rrf[i] + 0.35 * n_bm25[i] + 0.25 * n_dense[i]
        for i in range(len(candidates))
    ]

    # 取基础分最高的若干个代码符号作为图扩展种子
    seed_order = sorted(range(len(candidates)), key=lambda i: -base_scores[i])
    seed_sids: list[str] = []
    seed_modules: set[str] = set()
    for i in seed_order:
        ch = chunks[i]
        if ch["kind"] in ("function", "method", "class") and ch.get("symbol_id"):
            sid = ch["symbol_id"]
            if sid not in seed_sids:
                seed_sids.append(sid)
                if ch.get("module"):
                    seed_modules.add(ch["module"])
        if len(seed_sids) >= 5:
            break
    neighbor_sids: set[str] = set()
    for sid in seed_sids:
        neighbor_sids |= index.callers_set(sid)
        neighbor_sids |= index.callees_set(sid)

    out: list[dict] = []
    for i, cand in enumerate(candidates):
        ch = chunks[i]
        base = base_scores[i]
        score = 0.55 * base
        reasons: list[str] = []
        if cand.get("bm25", 0.0) > 0:
            reasons.append("BM25 关键词")
        if cand.get("dense", 0.0) > 0.05:
            reasons.append("语义向量")
        if cand.get("rrf", 0.0) > 0:
            reasons.append("RRF 融合")

        kind = ch["kind"]
        path_lower = ch["path"].lower()
        if kind in ("function", "method", "class"):
            sym = index.symbol_by_id.get(ch.get("symbol_id") or "")
            name = sym["name"] if sym else ch["title"]
            qualname = sym["qualname"] if sym else ch["title"]
            name_tokens = set(tokenize(name)) | set(tokenize(qualname.replace(".", " ")))
            name_tokens.discard("")
            overlap = len(q_tokens & name_tokens)
            qual_exact = ("." in qualname and len(qualname) >= 5
                          and _contains_word(q_text, qualname.lower()))
            name_exact = len(name) >= 3 and _contains_word(q_text, name.lower())
            if qual_exact:
                score += 0.45
                reasons.append("符号名精确命中")
            elif name_exact:
                if kind == "class":
                    score += 0.16
                else:
                    score += 0.32
                reasons.append("符号名精确命中")
            elif overlap >= 1:
                score += min(0.18, 0.035 * overlap)
                reasons.append("符号名相关")
            sid = ch.get("symbol_id")
            if sid in neighbor_sids and sid not in seed_sids:
                score += 0.07 if call_intent else 0.055
                reasons.append("调用图邻近")
            elif ch.get("module") in seed_modules and sid not in seed_sids:
                score += 0.02
                reasons.append("同模块上下文")
            if doc_intent:
                score -= 0.05
            if impl_intent:
                score += 0.02
            if kind == "class" and method_intent:
                score -= 0.05
            if kind == "module":
                score -= 0.05
                if module_intent:
                    score += 0.09
                    reasons.append("模块/架构意图")
        elif kind == "module":
            score -= 0.05
            if module_intent:
                score += 0.11
                reasons.append("模块/架构意图")
        else:  # doc
            if doc_intent:
                score += 0.14
                reasons.append("文档意图")
            if impl_intent:
                score -= 0.03
            if "readme" in path_lower:
                score += 0.015

        if "test" in path_lower:
            if test_intent:
                score += 0.07
                reasons.append("测试意图")
            else:
                score -= 0.06

        out.append({"idx": cand["idx"], "score": float(score), "base": float(base), "reasons": reasons})

    out.sort(key=lambda x: (-x["score"], -x["base"], -x["idx"]))
    return out[:top_k]
