"""CodeAtlas 命令行入口。"""
from __future__ import annotations

import argparse
import json
import sys

from . import analysis, config, qa
from .ingest import ingest_repo
from .store import ProjectIndex, list_projects


def _out(obj):
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=2, default=str)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print(text)


def _resolve_symbol(idx, query: str) -> str:
    if query in idx.symbol_by_id:
        return query
    cands = analysis.find_symbols(idx, query, limit=1, include_modules=True)
    if not cands:
        raise SystemExit(f"找不到符号: {query}")
    return cands[0]["symbol_id"]


def cmd_serve(args):
    import uvicorn
    uvicorn.run("codeatlas.server:app", host=args.host, port=args.port, reload=False, log_level="info")


def cmd_ingest(args):
    meta = ingest_repo(args.repo, name=args.name, include_tests=not args.no_tests,
                       embed=not args.no_embed)
    summary = {
        "id": meta["id"], "name": meta["name"], "duration_sec": meta["duration_sec"],
        "embed_model": meta["embed_model"], "embed_error": meta["embed_error"],
        "stats": meta["stats"],
    }
    _out(summary)


def cmd_projects(args):
    _out(list_projects())


def cmd_ask(args):
    idx = ProjectIndex.load(args.project)
    res = qa.answer(idx, args.question, use_llm=not args.no_llm, top_k=args.top_k)
    print(f"\n=== 回答（{res['mode']}） ===")
    print(res["answer"])
    print("\n=== 证据 ===")
    for c in res["citations"]:
        print(f"[{c['number']}] {c['title']}  {c['path']}:{c['start_line']}-{c['end_line']}  ({c['kind_label']}, score={c['score']})")


def cmd_search(args):
    idx = ProjectIndex.load(args.project)
    hits = qa.search(idx, args.query, mode=args.mode, top_k=args.top_k)
    for h in hits:
        print(f"{h['number']}. {h['title']}  [{h['kind_label']}]  {h['path']}:{h['start_line']}-{h['end_line']}  score={h['score']}  {h['reasons']}")


def cmd_path(args):
    idx = ProjectIndex.load(args.project)
    target = _resolve_symbol(idx, args.target) if args.target else None
    res = analysis.learning_path(idx, args.goal, target_symbol_id=target, use_llm=not args.no_llm)
    print(f"\n学习目标：{res['goal']}\n目标符号：{res['target']['title']}  ({res['target']['file']}:{res['target']['start_line']})")
    print(f"路径方式：{res['method']} | LLM 增强：{res['enriched']}")
    for st in res["steps"]:
        print(f"\n{st['order']}. [{st['role']}] {st['title']}  —  {st['path']}:{st['start_line']}-{st['end_line']}")
        print(f"   要点：{st['reason']}")
        print(f"   自检：{st['key_question']}")


def cmd_impact(args):
    idx = ProjectIndex.load(args.project)
    sid = _resolve_symbol(idx, args.symbol)
    res = analysis.impact_analysis(idx, sid)
    if args.json:
        _out({**res, "target": {k: v for k, v in res["target"].items() if k != "source"}})
        return
    print(f"\n目标：{res['target']['title']}  ({res['target']['file']}:{res['target']['start_line']})")
    print(f"风险：{res['risk']['level']}（{res['risk']['score']}/100）")
    for r in res["risk"]["reasons"]:
        print(f"  - {r}")
    print(f"\n直接调用方（{res['counts']['direct']}）:")
    for it in res["direct_callers"][:15]:
        print(f"  - {it['title']}  {it['file']}:{it['start_line']}")
    print(f"\n间接调用方（{res['counts']['transitive']}）:")
    for it in res["transitive_callers"][:15]:
        print(f"  - {it['title']}  {it['file']}:{it['start_line']}  (depth {it['depth']})")
    print(f"\n受影响模块：{', '.join(m['module'] for m in res['impacted_modules'][:10])}")
    print(f"依赖该模块的上游模块：{', '.join(m['module'] for m in res['dependent_modules'][:10])}")
    print(f"受影响测试文件（{res['counts']['tests']}）：")
    for t in res["affected_tests"][:10]:
        print(f"  - {t['file']}  ({t['via']})")


def cmd_graph(args):
    idx = ProjectIndex.load(args.project)
    res = analysis.graph_data(idx, kind=args.kind, focus=args.focus, depth=args.depth)
    if args.json:
        _out(res)
    else:
        print(f"{res['kind']} graph: {len(res['nodes'])} nodes, {len(res['edges'])} edges")
        for n in res["nodes"][:30]:
            print(" -", n.get("id") or n.get("symbol_id"), n.get("label"))


def cmd_fetch_model(args):
    from .bootstrap import download_model
    try:
        path = download_model(force=args.force)
        _out({"ok": True, "model_dir": str(path)})
    except Exception as exc:
        raise SystemExit(f"嵌入模型下载失败：{exc}")


def cmd_demo(args):
    from .bootstrap import ensure_demo_project
    try:
        meta = ensure_demo_project(embed=not args.no_embed)
    except Exception as exc:
        raise SystemExit(f"示例项目准备失败：{exc}")
    _out({
        "id": meta["id"], "name": meta["name"], "source": meta["source"],
        "stats": meta.get("stats", {}), "embed_model": meta.get("embed_model"),
    })


def cmd_setup(args):
    """首次安装：准备嵌入模型 +（可选）示例项目。"""
    from .bootstrap import download_model, ensure_demo_project
    download_model()
    if not args.no_demo and not list_projects():
        ensure_demo_project(embed=True)
    if list_projects():
        _out({"ok": True, "projects": [p["id"] for p in list_projects()]})
    else:
        _out({"ok": True, "projects": [], "next": "启动 serve 后在网页中导入项目"})


def cmd_eval(args):
    import sys
    from pathlib import Path
    root = str(config.PROJECT_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)
    from eval.run_eval import run_eval
    run_eval(args.project, args.dataset, args.out)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="codeatlas", description="CodeAtlas — AI-powered Codebase Intelligence")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="启动 Web UI 服务")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("ingest", help="索引一个本地仓库")
    s.add_argument("repo")
    s.add_argument("--name", default=None)
    s.add_argument("--no-tests", action="store_true")
    s.add_argument("--no-embed", action="store_true")
    s.set_defaults(func=cmd_ingest)

    s = sub.add_parser("projects", help="列出已索引项目")
    s.set_defaults(func=cmd_projects)

    s = sub.add_parser("fetch-model", help="下载本地嵌入模型（约 470MB，ModelScope 镜像）")
    s.add_argument("--force", action="store_true", help="强制重新下载")
    s.set_defaults(func=cmd_fetch_model)

    s = sub.add_parser("demo", help="克隆并索引示例仓库 requests")
    s.add_argument("--no-embed", action="store_true")
    s.set_defaults(func=cmd_demo)

    s = sub.add_parser("setup", help="首次安装：下载嵌入模型 + 准备示例项目")
    s.add_argument("--no-demo", action="store_true")
    s.set_defaults(func=cmd_setup)

    s = sub.add_parser("ask", help="对项目提问")
    s.add_argument("project")
    s.add_argument("question")
    s.add_argument("--no-llm", action="store_true")
    s.add_argument("--top-k", type=int, default=6)
    s.set_defaults(func=cmd_ask)

    s = sub.add_parser("search", help="纯检索查看命中")
    s.add_argument("project")
    s.add_argument("query")
    s.add_argument("--mode", default="hybrid_rerank", choices=["bm25", "dense", "hybrid", "hybrid_rerank"])
    s.add_argument("--top-k", type=int, default=8)
    s.set_defaults(func=cmd_search)

    s = sub.add_parser("path", help="生成学习路径")
    s.add_argument("project")
    s.add_argument("goal")
    s.add_argument("--target", default=None)
    s.add_argument("--no-llm", action="store_true")
    s.set_defaults(func=cmd_path)

    s = sub.add_parser("impact", help="影响分析")
    s.add_argument("project")
    s.add_argument("symbol")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_impact)

    s = sub.add_parser("graph", help="查看图谱")
    s.add_argument("project")
    s.add_argument("--kind", default="module", choices=["module", "call"])
    s.add_argument("--focus", default=None)
    s.add_argument("--depth", type=int, default=2)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_graph)

    s = sub.add_parser("eval", help="运行检索消融评测")
    s.add_argument("--project", default="requests")
    s.add_argument("--dataset", default=str(config.PROJECT_ROOT / "eval" / "datasets.json"))
    s.add_argument("--out", default=str(config.PROJECT_ROOT / "eval" / "report.md"))
    s.set_defaults(func=cmd_eval)
    return p


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
