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


_SYSTEM_ANSWER = """你是 RepoPilot 的代码理解助手。你只能依据提供的「代码/文档片段」回答用户关于这个项目的问题，不能编造上下文中不存在的实现细节。

规则：
1. 用与用户提问相同的语言回答。
2. 在引用片段时，于句末标注编号，例如 [1]、[2]；编号必须来自给定上下文，且一个回答最多引用 6 个编号。
3. 回答优先说明「在哪个文件/符号中实现」「核心流程或关键调用」「行为/边界条件」，不要粘贴大段代码，只引用关键行。
4. 如果上下文不足以回答，请明确说明缺少什么信息，并指出最接近的线索；不要猜测。
5. 输出简洁的 Markdown（可用小标题、列表、行内代码），不要重复上面的编号列表。"""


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
        "latency_ms": int((time.time() - t0) * 1000),
    }
