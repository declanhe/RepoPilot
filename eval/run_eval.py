"""检索消融评测：BM25 / Dense / Hybrid(RRF) / Hybrid + GraphRerank。"""
from __future__ import annotations

import json
import time
from pathlib import Path

from codeatlas.store import ProjectIndex

MODES = [
    ("bm25", "BM25（仅关键词）"),
    ("dense", "Dense（仅向量）"),
    ("hybrid", "Hybrid（BM25 + 向量，RRF 融合）"),
    ("hybrid_rerank", "Hybrid + GraphRerank（图感知重排）"),
    ("hybrid_rerank_exp", "Hybrid + GraphRerank + LLM 查询扩展（问答实际流程）"),
]


def _load_or_build_expansions(questions: list[dict], cache_path: Path) -> dict:
    cache = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            cache = {}
    changed = False
    for q in questions:
        if q["id"] in cache and cache[q["id"]].get("keywords") is not None:
            continue
        from codeatlas.qa import expand_query
        e = expand_query(q["question"], None, use_llm=True)
        cache[q["id"]] = {
            "rewritten_query": e.get("rewritten_query", q["question"]),
            "keywords": e.get("keywords", []),
            "mode": e.get("mode", "heuristic"),
        }
        changed = True
    if changed:
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return cache


def _match(index, hit: dict, gold: str) -> bool:
    sid = hit.get("symbol_id")
    if not sid:
        return False
    s = index.symbol_by_id.get(sid)
    if not s:
        return False
    q = s["qualname"]
    return q == gold or q.endswith("." + gold)


def evaluate_mode(index, questions: list[dict], mode: str, k: int = 5,
                  expansions: dict | None = None) -> dict:
    rows = []
    totals = {"hit@1": 0, "hit@3": 0, "hit@5": 0, "mrr": 0.0, "file_hit@5": 0}
    by_lang: dict[str, dict] = {}
    for q in questions:
        exp = (expansions or {}).get(q["id"])
        if exp:
            hits = index.retriever().retrieve(
                exp.get("rewritten_query") or q["question"], top_k=k, mode=mode,
                expansion=exp.get("keywords") or [],
            )
        else:
            hits = index.retriever().retrieve(q["question"], top_k=k, mode=mode)
        rank = None
        for r, h in enumerate(hits, start=1):
            if _match(index, h, q["gold"]):
                rank = r
                break
        file_rank = None
        for r, h in enumerate(hits, start=1):
            if q.get("gold_file") and h["path"] == q["gold_file"]:
                file_rank = r
                break
        row = {
            "id": q["id"], "lang": q.get("lang", "zh"), "question": q["question"],
            "gold": q["gold"], "rank": rank, "file_rank": file_rank,
            "top": [
                {"title": h["title"], "kind": h["kind"], "path": h["path"],
                 "score": h["score"], "reasons": h["reasons"]}
                for h in hits[:5]
            ],
        }
        rows.append(row)
        lang = q.get("lang", "zh")
        lang_acc = by_lang.setdefault(lang, {"n": 0, "hit@1": 0, "hit@3": 0, "hit@5": 0, "mrr": 0.0})
        lang_acc["n"] += 1
        if rank == 1:
            totals["hit@1"] += 1
            lang_acc["hit@1"] += 1
        if rank and rank <= 3:
            totals["hit@3"] += 1
            lang_acc["hit@3"] += 1
        if rank and rank <= 5:
            totals["hit@5"] += 1
            lang_acc["hit@5"] += 1
        if file_rank and file_rank <= 5:
            totals["file_hit@5"] += 1
        if rank:
            totals["mrr"] += 1.0 / rank
            lang_acc["mrr"] += 1.0 / rank
    n = max(1, len(questions))
    metrics = {
        "hit@1": round(totals["hit@1"] / n, 4),
        "hit@3": round(totals["hit@3"] / n, 4),
        "hit@5": round(totals["hit@5"] / n, 4),
        "mrr": round(totals["mrr"] / n, 4),
        "file_hit@5": round(totals["file_hit@5"] / n, 4),
        "counts": totals,
    }
    lang_metrics = {
        lang: {
            "n": acc["n"],
            "hit@1": round(acc["hit@1"] / max(1, acc["n"]), 4),
            "hit@3": round(acc["hit@3"] / max(1, acc["n"]), 4),
            "hit@5": round(acc["hit@5"] / max(1, acc["n"]), 4),
            "mrr": round(acc["mrr"] / max(1, acc["n"]), 4),
        }
        for lang, acc in by_lang.items()
    }
    return {"mode": mode, "metrics": metrics, "by_lang": lang_metrics, "rows": rows}


def run_eval(project: str = "requests", dataset_path: str | None = None,
             out_path: str | None = None, top_k: int = 5) -> dict:
    root = Path(__file__).resolve().parent
    dataset_path = Path(dataset_path) if dataset_path else root / "datasets.json"
    out_path = Path(out_path) if out_path else root / "report.md"
    ds = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    if project not in ds:
        raise SystemExit(f"数据集里没有项目 {project}")
    questions = ds[project]["questions"]

    index = ProjectIndex.load(project)
    if index.embeddings is None:
        raise SystemExit("该项目没有向量索引，无法运行消融评测。请先带 embed 重新执行 ingest。")
    exp_cache_path = root / "expansions.json"
    expansions = _load_or_build_expansions(questions, exp_cache_path)
    run_meta = {
        "project": project,
        "project_name": index.meta.get("name", project),
        "n_questions": len(questions),
        "embed_model": index.meta.get("embed_model"),
        "stats": index.stats,
        "top_k": top_k,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "modes": {},
    }
    for mode, _ in MODES:
        qs_exp = expansions if mode.endswith("_exp") else None
        real_mode = "hybrid_rerank" if mode.endswith("_exp") else mode
        res = evaluate_mode(index, questions, real_mode, k=top_k, expansions=qs_exp)
        res["mode"] = mode
        run_meta["modes"][mode] = res

    lines: list[str] = []
    lines.append(f"# CodeAtlas 检索消融评测报告 — {run_meta['project_name']}")
    lines.append("")
    lines.append(f"- 生成时间：{run_meta['time']}")
    lines.append(f"- 项目索引：{run_meta['stats'].get('chunks')} 个分块（代码 {run_meta['stats'].get('code_chunks')}，文档 {run_meta['stats'].get('doc_chunks')}），"
                 f"{run_meta['stats'].get('symbols')} 个符号，{run_meta['stats'].get('call_edges')} 条调用边，{run_meta['stats'].get('module_edges')} 条模块依赖边")
    lines.append(f"- 嵌入模型：`{run_meta['embed_model']}`")
    lines.append(f"- 评测问题：{len(questions)} 道（人工标注目标符号与目标文件）")
    lines.append("- 指标：**Hit@k** = 正确目标符号出现在 Top-k；**MRR** = 首个正确命中名次倒数；**FileHit@5** = Top-5 中任一分块属于目标文件")
    lines.append("")
    lines.append("## 总体结果")
    lines.append("")
    lines.append("| 检索策略 | Hit@1 | Hit@3 | Hit@5 | MRR | FileHit@5 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
    for mode, label in MODES:
        m = run_meta["modes"][mode]["metrics"]
        lines.append(f"| {label} | {m['hit@1']:.1%} | {m['hit@3']:.1%} | {m['hit@5']:.1%} | {m['mrr']:.4f} | {m['file_hit@5']:.1%} |")
    lines.append("")
    lines.append("## 分语言结果")
    lines.append("")
    lines.append("| 检索策略 | 语言 | 题数 | Hit@1 | Hit@3 | MRR |")
    lines.append("| --- | --- | ---: | ---: | ---: | ---: |")
    for mode, label in MODES:
        for lang in ("zh", "en"):
            lm = run_meta["modes"][mode]["by_lang"].get(lang)
            if lm:
                lines.append(f"| {label} | {lang} | {lm['n']} | {lm['hit@1']:.1%} | {lm['hit@3']:.1%} | {lm['mrr']:.4f} |")
    lines.append("")

    base_m = run_meta["modes"]["hybrid"]["metrics"]
    rr_m = run_meta["modes"]["hybrid_rerank"]["metrics"]
    bm_m = run_meta["modes"]["bm25"]["metrics"]
    exp_m = run_meta["modes"]["hybrid_rerank_exp"]["metrics"]
    dense_m = run_meta["modes"]["dense"]["metrics"]
    lines.append("## 观察")
    lines.append("")
    lines.append(f"- 纯 BM25 的 MRR 为 {bm_m['mrr']:.4f}，纯向量为 {dense_m['mrr']:.4f}。")
    lines.append(f"- RRF 混合（Hybrid）MRR {base_m['mrr']:.4f}；加入 GraphRerank 后为 {rr_m['mrr']:.4f}"
                 f"（Δ {rr_m['mrr'] - base_m['mrr']:+.4f}），Hit@1 {base_m['hit@1']:.1%} → {rr_m['hit@1']:.1%}。")
    lines.append(f"- 接入 LLM 查询扩展（问答实际流程）后，Hit@1 {exp_m['hit@1']:.1%}、Hit@5 {exp_m['hit@5']:.1%}、MRR {exp_m['mrr']:.4f}。")
    lines.append("- GraphRerank 不依赖外部 Cross-Encoder，只用调用图邻近、符号名匹配与意图特征，针对「代码定位」场景做轻量重排。")
    lines.append("- 评测默认剔除测试文件分块（除非问题显式询问测试），避免测试代码干扰源码定位；LLM 查询扩展结果缓存于 `eval/expansions.json`，保证可复现。")
    lines.append("")

    lines.append("## 各题命中明细（Hybrid + GraphRerank + LLM 查询扩展）")
    lines.append("")
    lines.append("| 题号 | 语言 | 目标符号 | 命中名次 | 提问 |")
    lines.append("| --- | --- | --- | ---: | --- |")
    for row in run_meta["modes"]["hybrid_rerank_exp"]["rows"]:
        rank = f"@{row['rank']}" if row["rank"] else "未命中"
        lines.append(f"| {row['id']} | {row['lang']} | `{row['gold']}` | {rank} | {row['question']} |")
    lines.append("")
    misses = [r for r in run_meta["modes"]["hybrid_rerank_exp"]["rows"] if r["rank"] != 1]
    if misses:
        lines.append("## 未在 Top-1 命中的题目")
        lines.append("")
        for row in misses:
            top = "、".join(f"`{t['title']}`" for t in row["top"][:3])
            lines.append(f"- **{row['id']}**（目标 `{row['gold']}`，名次 {row['rank'] or '未命中'}）：Top-3 为 {top}")
        lines.append("")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    (out_path.parent / "results.json").write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"评测完成，报告写入 {out_path}")
    for mode, label in MODES:
        m = run_meta["modes"][mode]["metrics"]
        print(f"  {mode:14s} Hit@1={m['hit@1']:.1%} Hit@3={m['hit@3']:.1%} Hit@5={m['hit@5']:.1%} MRR={m['mrr']:.4f}")
    return run_meta


if __name__ == "__main__":
    run_eval()
