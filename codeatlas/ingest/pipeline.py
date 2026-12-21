"""仓库解析与索引构建：AST 符号、调用图、模块依赖、入口点、向量。"""
from __future__ import annotations

import json
import re
import time
from collections import defaultdict
from pathlib import Path

from .. import config
from .docs import chunk_document
from .parser import build_module_overview, parse_python_file
from .walker import detect_src_layout, module_name_for, read_text, walk_repo


def slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff_-]+", "-", name.strip().lower()).strip("-")
    return s or "project"


# ---------------------------------------------------------------------------
# 图构建：调用解析、模块依赖、入口点
# ---------------------------------------------------------------------------

def _resolve_calls(modules: dict[str, dict], symbols: dict[str, dict],
                   symbol_by_dotted: dict[str, str]) -> tuple[list[dict], list[dict]]:
    module_set = set(modules.keys())
    # 模块属性 → 符号（含 from-import 重导出）
    module_attr_symbol: dict[tuple[str, str], str] = {}
    for mod, m in modules.items():
        for b in m["bindings"].values():
            if b["kind"] == "symbol":
                sid = symbol_by_dotted.get(b["target"])
                if sid:
                    module_attr_symbol[(mod, b["target"].rsplit(".", 1)[-1])] = sid
        for s in m["symbols"]:
            if "." not in s["qualname"] and s["kind"] != "module":
                module_attr_symbol[(mod, s["name"])] = s["id"]

    # 类继承关系
    class_bases: dict[str, list[str]] = {}
    for sid, s in symbols.items():
        if s["kind"] == "class":
            class_bases[sid] = s.get("bases", [])

    by_simple: dict[str, list[str]] = defaultdict(list)
    for sid, s in symbols.items():
        if s["kind"] in ("function", "method"):
            by_simple[s["name"]].append(sid)

    def method_lookup(class_sid: str, name: str, seen: set[str] | None = None) -> str | None:
        seen = seen or set()
        if class_sid in seen:
            return None
        seen.add(class_sid)
        cls = symbols.get(class_sid)
        if not cls:
            return None
        mod = cls["module"]
        cand = symbol_by_dotted.get(f"{mod}.{cls['qualname']}.{name}")
        if cand:
            return cand
        # 在基类中查找
        for base_raw in cls.get("bases", []):
            base_sid = _resolve_expr_to_symbol(base_raw, mod, modules, symbol_by_dotted,
                                               module_attr_symbol, module_set)
            if base_sid and symbols.get(base_sid, {}).get("kind") == "class":
                found = method_lookup(base_sid, name, seen)
                if found:
                    return found
        return None

    def resolve_class(base: str, caller_module: str) -> str | None:
        base = base.strip()
        mod = modules[caller_module]
        parts = base.split(".")
        target = None
        if len(parts) == 1:
            local = symbol_by_dotted.get(f"{caller_module}.{parts[0]}")
            if local and symbols.get(local, {}).get("kind") == "class":
                target = local
            else:
                bind = mod["bindings"].get(parts[0])
                if bind:
                    cand = symbol_by_dotted.get(bind["target"])
                    if cand and symbols.get(cand, {}).get("kind") == "class":
                        target = cand
                    elif bind["target"] in module_set:
                        cand2 = symbol_by_dotted.get(f"{bind['target']}.{parts[0]}")
                        if cand2 and symbols.get(cand2, {}).get("kind") == "class":
                            target = cand2
        else:
            cand = _expand_dotted(parts, caller_module, modules, symbol_by_dotted,
                                  module_attr_symbol, module_set)
            if cand and symbols.get(cand, {}).get("kind") == "class":
                target = cand
        return target

    def resolve_raw(raw: str, caller: dict, caller_module: str) -> tuple[str | None, float]:
        """把调用表达式解析为符号 id，返回 (symbol_id, confidence)。"""
        parts = [p for p in raw.split(".") if p]
        if not parts:
            return None, 0.0
        mod = modules[caller_module]
        cls_ctx = caller.get("class_name") or ""
        cls_sid = None
        if cls_ctx:
            cls_sid = symbol_by_dotted.get(f"{caller_module}.{cls_ctx}")

        # self.xxx / cls.xxx
        if parts[0] in ("self", "cls") and len(parts) >= 2:
            if cls_sid:
                if len(parts) == 2:
                    found = method_lookup(cls_sid, parts[1])
                    return (found, 0.92) if found else (None, 0.0)
                # self.attr.method() 无法静态确定类型，交给后续启发式
                return None, 0.0
            return None, 0.0

        # 局部变量类型推断：session = Session(); session.request(...)
        var_types = caller.get("var_types") or {}
        if len(parts) >= 2 and parts[0] in var_types:
            type_raw = var_types[parts[0]]
            cls_from_var = None
            if type_raw.startswith("self."):
                if cls_sid:
                    m_sid = method_lookup(cls_sid, type_raw.split(".", 1)[1])
                    if m_sid:
                        ret = symbols.get(m_sid, {}).get("returns_raw") or ""
                        if ret:
                            cls_from_var = resolve_class(ret, caller_module)
            else:
                cls_from_var = resolve_class(type_raw, caller_module)
            if cls_from_var and len(parts) == 2:
                found = method_lookup(cls_from_var, parts[1])
                if found:
                    return found, 0.82

        # 1) 同模块内的直接点分路径（含 SomeClass.method）
        cand = symbol_by_dotted.get(f"{caller_module}.{'.'.join(parts)}")
        if cand:
            return cand, 0.95

        # 2) 经 import 绑定展开
        bind = mod["bindings"].get(parts[0])
        if bind:
            target = bind["target"]
            if len(parts) == 1:
                cand = symbol_by_dotted.get(target)
                if cand:
                    return cand, 0.9
                if target in module_set and bind["kind"] == "symbol":
                    # from pkg import module
                    return None, 0.0
            else:
                rest = parts[1:]
                cand = symbol_by_dotted.get(f"{target}.{'.'.join(rest)}")
                if cand:
                    return cand, 0.9
                # 绑定到模块时的属性解析
                if target in module_set:
                    attr_sid = module_attr_symbol.get((target, rest[0]))
                    if attr_sid:
                        if len(rest) == 1:
                            return attr_sid, 0.88
                        rest_sid = symbol_by_dotted.get(f"{target}.{'.'.join(rest)}")
                        if rest_sid:
                            return rest_sid, 0.88
                # 绑定到类：Class.method
                if len(rest) >= 1:
                    cls_sid_local = symbol_by_dotted.get(target)
                    if cls_sid_local and symbols.get(cls_sid_local, {}).get("kind") == "class":
                        found = method_lookup(cls_sid_local, rest[0])
                        if found:
                            return found, 0.88

        # 3) 类的局部方法 / 继承方法
        if len(parts) == 1 and cls_sid:
            found = method_lookup(cls_sid, parts[0])
            if found:
                return found, 0.84
        if len(parts) == 1 and cls_sid and parts[0] == "__init__":
            return cls_sid, 0.8

        # 4) 类名.method（在调用方模块内可能通过未导入名）
        if len(parts) >= 2:
            cls_sid_local = resolve_class(parts[0], caller_module)
            if cls_sid_local:
                found = method_lookup(cls_sid_local, parts[1])
                if found:
                    return found, 0.84

        # 5) 全仓库唯一名称回退
        if len(parts) == 1:
            name = parts[0]
            cand_list = by_simple.get(name, [])
            if len(cand_list) == 1:
                return cand_list[0], 0.45
        return None, 0.0

    def _expand_dotted(parts, caller_module, modules, symbol_by_dotted,
                       module_attr_symbol, module_set):
        bind = modules[caller_module]["bindings"].get(parts[0])
        if not bind:
            return None
        target = bind["target"]
        if len(parts) == 1:
            return symbol_by_dotted.get(target)
        full = f"{target}.{'.'.join(parts[1:])}"
        sid = symbol_by_dotted.get(full)
        if sid:
            return sid
        if target in module_set:
            return module_attr_symbol.get((target, parts[1]))
        return None

    def _resolve_expr_to_symbol(raw, caller_module, modules, symbol_by_dotted,
                                module_attr_symbol, module_set):
        parts = [p for p in raw.split(".") if p]
        if not parts:
            return None
        sid, _ = resolve_raw(raw, {}, caller_module)
        if sid:
            return sid
        return _expand_dotted(parts, caller_module, modules, symbol_by_dotted,
                              module_attr_symbol, module_set)

    # 子类映射，用于多态派发推断（BaseAdapter.send → HTTPAdapter.send 等）
    subclasses: dict[str, list[str]] = defaultdict(list)
    for sid_, sym in symbols.items():
        if sym["kind"] != "class":
            continue
        for base_raw in sym.get("bases", []):
            base_sid_ = resolve_class(base_raw, sym["module"])
            if base_sid_ and base_sid_ != sid_:
                subclasses[base_sid_].append(sid_)

    def overrides_of(cls_sid: str, method_name: str, depth: int = 0) -> list[str]:
        if depth > 4:
            return []
        out: list[str] = []
        for child in subclasses.get(cls_sid, []):
            cs = symbols.get(child)
            if not cs:
                continue
            m = symbol_by_dotted.get(f"{cs['module']}.{cs['qualname']}.{method_name}")
            if m:
                out.append(m)
            out.extend(overrides_of(child, method_name, depth + 1))
        return out

    edges: list[dict] = []
    unresolved_count: dict[str, int] = defaultdict(int)
    for m in modules.values():
        mod = m["module"]
        for s in m["symbols"]:
            if s["kind"] not in ("function", "method"):
                continue
            for c in s.get("calls_raw", []):
                raw = c.get("raw")
                base = c.get("base")
                callee = None
                conf = 0.0
                label = raw or (f"{base}().{c['tail']}" if base else c["tail"])
                if raw:
                    # 类实例化：Foo() → 类符号
                    callee, conf = resolve_raw(raw, s, mod)
                    if not callee and raw in modules[mod]["bindings"]:
                        target = modules[mod]["bindings"][raw]["target"]
                        cand = symbol_by_dotted.get(target)
                        if cand and symbols.get(cand, {}).get("kind") == "class":
                            callee, conf = cand, 0.8
                if not callee and base:
                    cls_sid = resolve_class(base, mod)
                    if cls_sid:
                        found = method_lookup(cls_sid, c["tail"])
                        if found:
                            callee, conf = found, 0.82
                if not callee and raw and raw in symbols:
                    callee, conf = raw, 0.9
                if callee and callee != s["id"]:
                    edges.append({
                        "caller": s["id"], "callee": callee,
                        "raw": label, "line": c["line"], "confidence": conf,
                    })
                    csym = symbols.get(callee)
                    if csym and csym.get("kind") == "method" and csym.get("class_name"):
                        cls_of_callee = symbol_by_dotted.get(f"{csym['module']}.{csym['class_name']}")
                        if cls_of_callee:
                            for ov in overrides_of(cls_of_callee, csym["name"]):
                                if ov != s["id"] and ov != callee:
                                    edges.append({
                                        "caller": s["id"], "callee": ov,
                                        "raw": label + " [多态派发]",
                                        "line": c["line"],
                                        "confidence": round(min(0.55, conf * 0.65), 2),
                                    })
                elif not callee:
                    unresolved_count[s["id"]] += 1
    # 去重合并
    merged: dict[tuple[str, str], dict] = {}
    for e in edges:
        key = (e["caller"], e["callee"])
        if key not in merged:
            merged[key] = dict(e)
        else:
            merged[key]["confidence"] = max(merged[key]["confidence"], e["confidence"])
            if e["line"] < merged[key]["line"]:
                merged[key]["line"] = e["line"]
                merged[key]["raw"] = e["raw"]
    return list(merged.values()), [{"symbol_id": k, "count": v} for k, v in unresolved_count.items()]


def _module_graph(modules: dict[str, dict]) -> dict:
    module_set = set(modules.keys())
    nodes = []
    for mod, m in modules.items():
        nodes.append({
            "id": mod,
            "file": m["path"],
            "loc": m["line_count"],
            "symbol_count": sum(1 for s in m["symbols"] if s["kind"] in ("function", "class", "method")),
            "has_error": bool(m.get("parse_error")),
            "doc": (m.get("docstring") or "").strip().splitlines()[0][:140] if m.get("docstring") else "",
        })
    edges_set: set[tuple[str, str]] = set()
    imports_by_module: dict[str, list[dict]] = {}
    for mod, m in modules.items():
        raw_list = []
        for imp in m["imports"]:
            t = imp.get("target") or ""
            candidates = [t]
            if imp.get("kind") == "symbol" and imp.get("base"):
                candidates.append(imp["base"])
            matched = None
            for cand in candidates:
                parts = cand.split(".")
                for k in range(len(parts), 0, -1):
                    prefix = ".".join(parts[:k])
                    if prefix in module_set:
                        matched = prefix
                        break
                if matched:
                    break
            raw_list.append({"target": t, "local": imp.get("local"), "module": matched, "line": imp.get("line")})
            if matched and matched != mod:
                edges_set.add((mod, matched))
        imports_by_module[mod] = raw_list
    edges = [{"source": a, "target": b} for a, b in sorted(edges_set)]
    return {"nodes": nodes, "edges": edges, "imports": imports_by_module}


def _tarjan_scc(nodes: list[str], adj: dict[str, set[str]]) -> list[list[str]]:
    index_counter = [0]
    stack: list[str] = []
    on_stack: set[str] = set()
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    result: list[list[str]] = []

    def strongconnect(v: str):
        index[v] = low[v] = index_counter[0]
        index_counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in adj.get(v, ()):
            if w not in index:
                strongconnect(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on_stack.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                result.append(sorted(comp))

    for v in sorted(nodes):
        if v not in index:
            strongconnect(v)
    return result


def _cycles_module(module_graph: dict) -> list[list[str]]:
    adj: dict[str, set[str]] = defaultdict(set)
    nodes = [n["id"] for n in module_graph["nodes"]]
    for e in module_graph["edges"]:
        adj[e["source"]].add(e["target"])
    return _tarjan_scc(nodes, adj)


# ---------------------------------------------------------------------------
# 入口点收集
# ---------------------------------------------------------------------------

def _collect_entry_points(modules: dict[str, dict], symbols: dict[str, dict],
                          symbol_by_dotted: dict[str, str], module_graph: dict) -> list[dict]:
    priority = {
        "main_guard": 1, "main": 2, "decorator": 3, "main_module": 4,
        "reexport": 5, "api_module": 6, "dunder": 7,
    }
    entries: dict[str, dict] = {}

    def add(symbol_id: str, reason: str, kind: str):
        if symbol_id not in symbols:
            return
        if symbols[symbol_id]["kind"] not in ("function", "method"):
            return
        cur = entries.get(symbol_id)
        item = {"symbol_id": symbol_id, "reason": reason, "kind": kind}
        if cur is None or priority[kind] < priority[cur["kind"]]:
            entries[symbol_id] = item

    for mod, m in modules.items():
        rel = m["path"]
        base_name = rel.rsplit("/", 1)[-1]
        # main guard 中调用的函数
        for c in m.get("main_guard_calls", []):
            raw = c.get("raw") or ""
            parts = [p for p in raw.split(".") if p]
            if not parts:
                continue
            sid = None
            if len(parts) == 1:
                sid = symbol_by_dotted.get(f"{mod}.{parts[0]}")
                if not sid and parts[0] in m["bindings"]:
                    sid = symbol_by_dotted.get(m["bindings"][parts[0]]["target"])
            else:
                sid = symbol_by_dotted.get(f"{mod}.{raw}")
                if not sid and parts[0] in m["bindings"]:
                    sid = symbol_by_dotted.get(f"{m['bindings'][parts[0]]['target']}.{'.'.join(parts[1:])}")
            if sid:
                add(sid, f"__main__ 入口调用 {raw}() (L{c['line']})", "main_guard")
        # 解析出的装饰器 / main 线索
        for h in m.get("entry_hints", []):
            kind = "main" if "main" in h["reason"].lower() else "decorator"
            add(h["symbol_id"], h["reason"], kind)
        # __main__.py
        if base_name == "__main__.py":
            for s in m["symbols"]:
                if s["kind"] in ("function", "method") and "." not in s["qualname"]:
                    add(s["id"], "__main__.py 中的函数", "main_module")
        # 公共 API 模块
        if base_name in ("api.py",):
            for s in m["symbols"]:
                if s["kind"] == "function" and "." not in s["qualname"]:
                    add(s["id"], "公共 API 模块 api.py", "api_module")
        # __init__.py 中对外导出的函数
        if base_name == "__init__.py":
            for imp in m["imports"]:
                if imp["kind"] != "symbol":
                    continue
                tgt = imp["target"]
                sid = symbol_by_dotted.get(tgt)
                if sid and symbols[sid]["kind"] == "function":
                    add(sid, f"在 {rel} 中对外导出", "reexport")
    return sorted(entries.values(), key=lambda x: (priority[x["kind"]], x["symbol_id"]))


# ---------------------------------------------------------------------------
# 向量
# ---------------------------------------------------------------------------

def _embedding_text(chunk: dict) -> str:
    kind = chunk["kind"]
    if kind == "doc":
        return f"{chunk['title']}\n{chunk['text']}"[:3000]
    sym = chunk.get("symbol")
    head = f"{kind}: {chunk['title']}\nfile: {chunk['path']}\n"
    doc = (sym.get("docstring") or "")[:600] if sym else ""
    return (head + (doc + "\n" if doc else "") + chunk["text"])[:3000]


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def ingest_repo(repo_path: str | Path, name: str | None = None, include_tests: bool = True,
                embed: bool = True, embed_model: str | None = None,
                data_dir: str | Path | None = None, progress=None) -> dict:
    """解析仓库并写入 data/projects/<slug>/。返回项目 meta。"""
    t0 = time.time()
    repo = Path(repo_path).expanduser().resolve()
    if not repo.is_dir():
        raise FileNotFoundError(f"仓库目录不存在: {repo}")
    display_name = name or repo.name
    slug = slugify(display_name)
    out_root = Path(data_dir) if data_dir else config.get_data_dir()
    out_dir = out_root / slug
    out_dir.mkdir(parents=True, exist_ok=True)

    walked = walk_repo(repo, include_tests=include_tests)
    use_src = detect_src_layout(repo)

    modules: dict[str, dict] = {}
    parse_errors: list[dict] = []
    for item in walked["py"]:
        mod = module_name_for(item["rel"], use_src)
        res = parse_python_file(item["path"], item["rel"], mod)
        if res.get("parse_error"):
            parse_errors.append({"path": item["rel"], "error": res["parse_error"]})
        modules[mod] = res
        if progress:
            progress(f"解析 {item['rel']}")

    # 同名符号去重（如同一函数被重复定义 / property getter+setter），保留实现体最长的那份
    for m in modules.values():
        dedup: dict[str, dict] = {}
        for s in m["symbols"]:
            cur = dedup.get(s["id"])
            if cur is None or len(s.get("source", "")) > len(cur.get("source", "")):
                dedup[s["id"]] = s
        m["symbols"] = list(dedup.values())

    # 符号与分块
    symbols: dict[str, dict] = {}
    chunks: list[dict] = []
    def add_chunk(chunk: dict, sym: dict | None = None):
        if sym is not None:
            chunk["symbol"] = {
                "signature": sym.get("signature", ""),
                "docstring": sym.get("docstring", ""),
                "module": sym.get("module", ""),
            }
        chunks.append(chunk)

    for mod, m in modules.items():
        # 补全 module 字段的模块符号
        mod_sym = {
            "id": f"module:{mod}",
            "kind": "module",
            "name": mod.split(".")[-1],
            "qualname": mod,
            "module": mod,
            "class_name": "",
            "file": m["path"],
            "start_line": 1,
            "end_line": max(1, m["line_count"]),
            "signature": f"module {mod}",
            "docstring": m.get("docstring", ""),
            "source": "",
            "decorators": [],
            "calls_raw": [],
            "loc": m["line_count"],
        }
        overview = build_module_overview(mod, m["path"], m.get("docstring", ""), m["symbols"], m["imports"])
        mod_sym["overview"] = overview
        mod_sym["source"] = overview
        m["module_symbol"] = mod_sym
        symbols[mod_sym["id"]] = mod_sym
        for s in m["symbols"]:
            symbols[s["id"]] = s
        # 模块 chunk
        add_chunk({
            "id": mod_sym["id"], "kind": "module", "title": mod,
            "path": m["path"], "text": overview, "start_line": 1,
            "end_line": max(1, m["line_count"]), "symbol_id": mod_sym["id"],
            "module": mod, "section": None,
        }, mod_sym)
        for s in m["symbols"]:
            if s["kind"] == "class":
                text = s.get("overview") or s["source"]
            else:
                text = s["source"]
            add_chunk({
                "id": s["id"], "kind": s["kind"], "title": s["qualname"] if s["kind"] != "function" or "." in s["qualname"] else s["name"],
                "path": s["file"], "text": text, "start_line": s["start_line"],
                "end_line": s["end_line"], "symbol_id": s["id"],
                "module": s["module"], "section": None,
            }, s)

    # 文档分块
    for item in walked["docs"]:
        try:
            text = read_text(item["path"])
        except Exception:
            continue
        for idx, part in enumerate(chunk_document(item["rel"], text)):
            chunks.append({
                "id": f"doc:{item['rel']}#{idx}",
                "kind": "doc",
                "title": part["title"],
                "doc": part["doc"],
                "path": item["rel"],
                "text": part["text"],
                "start_line": part["start_line"],
                "end_line": part["end_line"],
                "symbol_id": None,
                "module": None,
                "section": part.get("section"),
            })

    # 索引映射
    symbol_by_dotted: dict[str, str] = {}
    for s in symbols.values():
        if s["kind"] == "module":
            continue
        symbol_by_dotted[f"{s['module']}.{s['qualname']}"] = s["id"]

    call_edges, unresolved = _resolve_calls(modules, symbols, symbol_by_dotted)
    module_graph = _module_graph(modules)
    entry_points = _collect_entry_points(modules, symbols, symbol_by_dotted, module_graph)
    cycles_modules = _cycles_module(module_graph)
    module_imports = module_graph.pop("imports", {})

    # 统计
    kinds = defaultdict(int)
    for c in chunks:
        kinds[c["kind"]] += 1
    kind_counts = defaultdict(int)
    for s in symbols.values():
        kind_counts[s["kind"]] += 1

    stats = {
        "files_py": len(walked["py"]),
        "files_doc": len(walked["docs"]),
        "parse_errors": len(parse_errors),
        "symbols": len(symbols),
        "functions": kind_counts.get("function", 0),
        "methods": kind_counts.get("method", 0),
        "classes": kind_counts.get("class", 0),
        "modules": len(modules),
        "chunks": len(chunks),
        "code_chunks": kinds.get("function", 0) + kinds.get("method", 0) + kinds.get("class", 0) + kinds.get("module", 0),
        "doc_chunks": kinds.get("doc", 0),
        "call_edges": len(call_edges),
        "module_edges": len(module_graph["edges"]),
        "entry_points": len(entry_points),
        "module_cycles": len(cycles_modules),
        "skipped_large": walked["skipped_large"][:20],
    }

    # 写入文件
    def dump_json(name_: str, obj):
        (out_dir / name_).write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")

    def dump_jsonl(name_: str, rows):
        with (out_dir / name_).open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 序列化时去掉 chunk 内嵌 symbol 冗余副本
    chunks_out = []
    for c in chunks:
        c2 = {k: v for k, v in c.items() if k != "symbol"}
        chunks_out.append(c2)
    dump_jsonl("chunks.jsonl", chunks_out)
    # symbols 不含 chunk 字段，直接写
    dump_json("symbols.json", list(symbols.values()))
    dump_json("call_edges.json", call_edges)
    dump_json("unresolved_calls.json", unresolved)
    dump_json("module_graph.json", module_graph)
    dump_json("module_imports.json", module_imports)
    dump_json("entry_points.json", entry_points)

    # 向量
    embed_model_used = None
    embed_error = None
    embedding_ids: list[str] = []
    if embed:
        try:
            from ..retrieval.embedder import Embedder
            model_name = embed_model or config.embed_model_name()
            # 未指定外部模型且本地模型缺失时，自动从 ModelScope 下载
            if model_name == str(config.LOCAL_EMBED_DIR) and not config.local_model_ready():
                from ..bootstrap import download_model
                if progress:
                    progress("首次使用：正在下载嵌入模型（约 470MB）…")
                download_model(progress=progress)
            embedder = Embedder(model_name)
            texts = [_embedding_text(c) for c in chunks]
            if progress:
                progress(f"计算向量 ({len(texts)} 块, {model_name}) ...")
            vecs = embedder.encode_passages(texts)
            import numpy as np
            np.save(out_dir / "embeddings.npy", vecs)
            embedding_ids = [c["id"] for c in chunks]
            embed_model_used = config.model_storage_name(model_name)
        except Exception as exc:  # 无网络/无模型时仍允许关键词检索
            embed_error = f"{type(exc).__name__}: {exc}"
            embedding_ids = [c["id"] for c in chunks]

    dump_json("embedding_ids.json", embedding_ids)

    try:
        source_display = repo.relative_to(config.PROJECT_ROOT.resolve()).as_posix()
    except ValueError:
        source_display = str(repo)
    doc = {
        "id": slug,
        "name": display_name,
        "source": source_display,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "include_tests": include_tests,
        "embed_model": embed_model_used,
        "embed_error": embed_error,
        "stats": stats,
        "parse_errors": parse_errors[:30],
        "cycles": {"modules": cycles_modules},
        "duration_sec": round(time.time() - t0, 2),
    }
    dump_json("meta.json", doc)
    return doc
