"""检索问答：查询扩展 + 混合检索 + GraphRerank + 基于上下文生成带引用回答。"""
from __future__ import annotations

import re
import time

from .llm import LLMClient, LLMError
from .retrieval.tokenizer import tokenize

KIND_LABEL = {
    "function": "函数", "method": "方法", "class": "类", "module": "模块", "doc": "文档",
}

_FALLBACK_KW = {"where", "what", "how", "which", "is", "the", "a", "an", "of", "to", "in", "for", "and", "or", "does", "do"}


def _heuristic_keywords(question: str, history: list[dict]) -> list[str]:
    text = question + " " + " ".join(str(m.get("content", "")) for m in history[-4:])
    seen: list[str] = []
    for t in tokenize(text):
        if len(t) < 3 or t in _FALLBACK_KW or t in seen:
            continue
        seen.append(t)
        if len(seen) >= 6:
            break
    return seen


def expand_query(question: str, history: list[dict] | None = None,
                 use_llm: bool = True) -> dict:
    """多轮问题重写 + 检索关键词扩展。LLM 不可用时退化为简单关键词。"""
    history = history or []
    fallback = {
        "rewritten_query": question,
        "keywords": _heuristic_keywords(question, history),
        "mode": "heuristic",
    }
    if not use_llm:
        return fallback
    client = LLMClient()
    if not client.available:
        return fallback
    hist_text = ""
    if history:
        lines = []
        for m in history[-6:]:
            role = "用户" if m.get("role") == "user" else "助手"
            lines.append(f"{role}: {str(m.get('content', ''))[:400]}")
        hist_text = "对话历史：\n" + "\n".join(lines) + "\n\n"
    messages = [
        {"role": "system", "content": (
            "你是代码检索查询分析器。根据用户问题（及对话历史）完成两件事：\n"
            "1) rewritten_query：把问题改写成不依赖上下文、语义完整的检索查询（保持用户语言）。\n"
            "2) keywords：3-8 个用于代码检索的关键词，包含可能的英文函数名/类名/模块名/标识符；"
            "如果用户用中文提问，尽量补充对应英文技术词。\n"
            '只输出 JSON：{"rewritten_query":"...","keywords":["...","..."]}'
        )},
        {"role": "user", "content": f"{hist_text}当前问题：{question}"},
    ]
    try:
        data = client.chat_json(messages, timeout=25)
        rewritten = str(data.get("rewritten_query") or question).strip() or question
        kws = []
        for k in data.get("keywords") or []:
            if isinstance(k, str):
                k = k.strip()
                if k and len(k) <= 80 and k not in kws:
                    kws.append(k)
        if not kws:
            kws = fallback["keywords"]
        return {"rewritten_query": rewritten, "keywords": kws[:8], "mode": "llm"}
    except Exception:
        return fallback


def format_hit(index, hit: dict | None = None, *, number: int | None = None,
               chunk_id: str | None = None) -> dict:
    """把检索命中整理成前端/评测通用的证据条目。"""
    if hit is None:
        ch = index.chunk_by_id[chunk_id]
        sym = index.symbol_by_id.get(ch.get("symbol_id") or "")
        score = 0.0
        scores: dict = {}
        reasons: list = []
        h = {
            "chunk_id": ch["id"], "title": ch["title"], "kind": ch["kind"],
            "path": ch["path"], "start_line": ch["start_line"], "end_line": ch["end_line"],
            "symbol_id": ch.get("symbol_id"), "module": ch.get("module"),
        }
    else:
        h = hit
        ch = index.chunk_by_id.get(h["chunk_id"])
        sym = index.symbol_by_id.get(h.get("symbol_id") or "")
        score = h.get("score", 0.0)
        scores = h.get("scores", {})
        reasons = h.get("reasons", [])
    text = (ch or {}).get("text", "")
    item = {
        "number": number,
        "chunk_id": h["chunk_id"],
        "title": h["title"],
        "kind": h["kind"],
        "kind_label": KIND_LABEL.get(h["kind"], h["kind"]),
        "path": h["path"],
        "start_line": h["start_line"],
        "end_line": h["end_line"],
        "symbol_id": h.get("symbol_id"),
        "module": h.get("module"),
        "signature": sym.get("signature", "") if sym else "",
        "docstring": (sym.get("docstring", "") if sym else ""),
        "score": round(float(score), 4),
        "scores": {k: round(float(v), 4) for k, v in scores.items()},
        "reasons": list(reasons),
        "snippet": text[:420],
    }
    return item


def search(index, query: str, mode: str = "hybrid_rerank", top_k: int = 8,
           expansion: list[str] | None = None) -> list[dict]:
    hits = index.retriever().retrieve(query, top_k=top_k, mode=mode, expansion=expansion)
    return [format_hit(index, h, number=i) for i, h in enumerate(hits, start=1)]


def _build_context(index, hits: list[dict], max_chars: int = 2200) -> tuple[str, list[dict]]:
    parts = []
    citations = []
    for i, h in enumerate(hits, start=1):
        ch = index.chunk_by_id[h["chunk_id"]]
        text = ch.get("text") or ""
        if len(text) > max_chars:
            text = text[:max_chars] + "\n...（内容已截断）"
        label = KIND_LABEL.get(ch["kind"], ch["kind"])
        parts.append(
            f"[{i}] {h['title']} — {h['path']}:{h['start_line']}-{h['end_line']}（{label}）\n{text}"
        )
        citations.append(format_hit(index, h, number=i))
    return "\n\n".join(parts), citations


def _extractive_answer(citations: list[dict]) -> str:
    lines = ["（当前未启用或无法调用 LLM，以下是从索引中检索到的相关位置，按相关度排序）", ""]
    for c in citations:
        sig = f"\n   - 签名：`{c['signature']}`" if c.get("signature") else ""
        doc = (c.get("docstring") or "").strip().splitlines()[0][:140] if c.get("docstring") else ""
        desc = f"\n   - 说明：{doc}" if doc else f"\n   - 片段：{c['snippet'][:140].replace(chr(10), ' ')}"
        lines.append(f"{c['number']}. **`{c['title']}`** — `{c['path']}:{c['start_line']}-{c['end_line']}`（{c['kind_label']}）{sig}{desc}")
    return "\n".join(lines)


_SYSTEM_ANSWER = """你是 CodeAtlas 的代码理解助手，目标是给出「可追溯」的回答。你只能依据提供的「代码/文档片段」回答用户关于这个项目的问题，不能编造上下文中不存在的实现细节。

规则：
1. 用与用户提问相同的语言回答。
2. 先给结论：说明功能在哪个文件/符号中实现；如果是流程类问题，按「入口 → 核心函数 → 关键调用」组织。
3. 引用片段时在句末标注编号，例如 [1]、[2]；编号必须来自给定上下文，界面会把编号映射到真实文件路径与行号。不要编造文件名、函数名或行号。
4. 回答优先说明「核心流程或关键调用」「行为/边界条件」，不要粘贴大段代码，只引用关键行。
5. 如果上下文不足以回答，请明确说明缺少什么信息，并指出最接近的线索；不要猜测。
6. 输出简洁的 Markdown（可用小标题、列表、行内代码），不要重复上下文里的编号列表。"""


_REASON_TEXT = {
    "符号名精确命中": "函数 / 类名与问题中的关键词直接匹配",
    "符号名相关": "符号名中的单词与问题关键词相关",
    "语义向量": "代码语义与问题的向量表示相似",
    "BM25 关键词": "包含问题中的关键词（关键词检索命中）",
    "RRF 融合": "关键词与向量两路检索都排在前列",
    "调用图邻近": "与排名靠前的代码存在调用关系",
    "同模块上下文": "与排名靠前的代码位于同一模块",
    "文档意图": "命中了说明文档中的相关章节",
    "模块/架构意图": "命中了模块概览",
    "测试意图": "命中测试文件",
}


def _brief_symbol(index, sid: str) -> dict | None:
    s = index.symbol_by_id.get(sid)
    if not s or s["kind"] == "module":
        return None
    return {
        "symbol_id": sid, "title": index.title_of(sid), "kind": s["kind"],
        "path": s["file"], "start_line": s["start_line"], "end_line": s["end_line"],
        "signature": s.get("signature", ""),
    }


def build_provenance(index, citations: list[dict], question: str) -> dict | None:
    """根据检索证据构造「代码溯源」结构：位置、核心函数、调用链、相关函数与关联理由。

    这部分完全由代码解析与检索分数确定性生成，不依赖 LLM，方便用户核对。
    """
    if not citations:
        return None

    def is_code(c: dict) -> bool:
        sid = c.get("symbol_id")
        return bool(sid and sid in index.symbol_by_id
                    and index.symbol_by_id[sid]["kind"] in ("function", "method", "class"))

    prim = next((c for c in citations if is_code(c)), None)
    if prim is None:
        prim = citations[0]
        why = []
        for r in prim.get("reasons", []):
            text = _REASON_TEXT.get(r)
            if text and text not in why:
                why.append(text)
        return {
            "primary": {**prim, "signature": "", "docstring": "", "source": ""},
            "chain": [], "callers": [], "callees": [], "why": why,
        }

    sid = prim["symbol_id"]
    sym = index.symbol_by_id.get(sid, {})

    why: list[str] = []
    for r in prim.get("reasons", []):
        text = _REASON_TEXT.get(r)
        if text and text not in why:
            why.append(text)
    scores = prim.get("scores") or {}
    if scores.get("dense"):
        why.append(f"向量相似度 {scores['dense']:.2f}")

    def is_test_file(sid2: str) -> bool:
        f = index.symbol_by_id.get(sid2, {}).get("file", "").lower()
        name = f.rsplit("/", 1)[-1]
        return f.startswith(("tests/", "test/")) or "/tests/" in f or "/test/" in f or name.startswith("test_")

    def related(sids, limit: int) -> list[dict]:
        # 只展示与业务代码相关的调用方/被调用方，测试辅助调用不放在溯源卡片里
        pool = [x for x in sids if not is_test_file(x)]
        ordered = sorted(pool, key=lambda x: index.title_of(x))
        out: list[dict] = []
        for x in ordered:
            b = _brief_symbol(index, x)
            if b:
                out.append(b)
            if len(out) >= limit:
                break
        return out

    callers = related(index.callers_set(sid), 5)
    callees = related(index.callees_set(sid), 6)
    if callers:
        why.append(f"项目中有 {len(index.callers_set(sid))} 处代码调用它")
    if callees:
        why.append(f"它内部调用了 {len(index.callees_set(sid))} 个函数")

    try:
        from .analysis import call_chain_from_entries
        chain = call_chain_from_entries(index, sid)
    except Exception:
        chain = []

    source = (sym.get("source") or "").strip()
    if len(source) > 1600:
        source = source[:1600]

    return {
        "primary": {
            **prim,
            "symbol_id": sid,
            "kind": sym.get("kind", prim.get("kind")),
            "signature": sym.get("signature", ""),
            "docstring": (sym.get("docstring") or "").strip()[:260],
            "source": source,
        },
        "chain": chain,
        "callers": callers,
        "callees": callees,
        "why": why[:6],
    }


def answer(index, question: str, history: list[dict] | None = None,
           use_llm: bool = True, top_k: int = 6) -> dict:
    t0 = time.time()
    question = (question or "").strip()
    if not question:
        raise ValueError("问题不能为空")
    history = history or []
    exp = expand_query(question, history, use_llm=use_llm)
    hits = index.retriever().retrieve(
        exp["rewritten_query"], top_k=top_k, mode="hybrid_rerank", expansion=exp["keywords"]
    )
    context, citations = _build_context(index, hits)

    answer_text = ""
    mode = "extractive"
    llm_error = None
    if use_llm:
        try:
            client = LLMClient()
            if not client.available:
                raise LLMError("LLM 未配置或已关闭")
            messages = [{"role": "system", "content": _SYSTEM_ANSWER}]
            for m in history[-4:]:
                role = m.get("role")
                if role in ("user", "assistant"):
                    messages.append({"role": role, "content": str(m.get("content", ""))[:800]})
            user_msg = (
                f"用户问题：{question}\n\n"
                f"可引用的上下文片段：\n{context}\n\n"
                f"请基于上下文回答，并在引用处标注 [编号]。"
            )
            messages.append({"role": "user", "content": user_msg})
            answer_text = client.chat(messages, temperature=0.2, timeout=60)
            mode = "llm"
        except Exception as exc:
            llm_error = f"{type(exc).__name__}: {exc}"

    if not answer_text:
        answer_text = _extractive_answer(citations)

    used = sorted({int(n) for n in re.findall(r"\[(\d+)\]", answer_text)
                   if 1 <= int(n) <= len(citations)})
    return {
        "question": question,
        "answer": answer_text,
        "mode": mode,
        "llm_error": llm_error,
        "query": exp,
        "citations": citations,
        "used_citations": used,
        "provenance": build_provenance(index, citations, question),
        "latency_ms": int((time.time() - t0) * 1000),
    }
