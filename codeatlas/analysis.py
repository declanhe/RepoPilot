"""上层分析：符号定位、影响分析、学习路径、图谱子图与项目概览。"""
from __future__ import annotations

from collections import defaultdict, deque

from .retrieval.tokenizer import tokenize


# ---------------------------------------------------------------------------
# 符号查找
# ---------------------------------------------------------------------------

def _symbol_brief(s: dict, score: float | None = None) -> dict:
    out = {
        "symbol_id": s["id"],
        "title": s["qualname"] if s["kind"] != "module" else s["module"],
        "name": s["name"],
        "kind": s["kind"],
        "file": s["file"],
        "start_line": s["start_line"],
        "end_line": s["end_line"],
        "module": s.get("module", ""),
        "signature": s.get("signature", ""),
        "docstring": (s.get("docstring") or "").strip()[:240],
    }
    if score is not None:
        out["score"] = round(float(score), 3)
    return out


def find_symbols(index, query: str, limit: int = 12, include_modules: bool = False) -> list[dict]:
    q = (query or "").strip()
    if not q:
        return []
    ql = q.lower()
    qt = set(tokenize(q))
    scored: list[tuple[float, int, dict]] = []
    kind_prio = {"function": 3, "method": 3, "class": 2, "module": 1}
    for s in index.symbols:
        if s["kind"] == "module" and not include_modules:
            continue
        name = s["name"].lower()
        qual = s["qualname"].lower()
        sid = s["id"].lower()
        score = 0.0
        if sid == ql or sid == f"symbol:{ql}" or sid == f"module:{ql}":
            score = 100.0
        elif qual == ql or qual.endswith("." + ql) or s.get("module", "").lower() == ql:
            score = 92.0
        elif name == ql:
            score = 82.0
        elif qual.startswith(ql):
            score = 66.0
        elif ql in qual or ql in sid:
            score = 55.0
        elif qt:
            st = set(tokenize(s["name"])) | set(tokenize(s["qualname"].replace(".", " ")))
            overlap = len(qt & st)
            if overlap:
                score = 20.0 + 30.0 * overlap / max(1, len(st))
        if score > 0:
            scored.append((score, kind_prio.get(s["kind"], 0), s))
    scored.sort(key=lambda x: (-x[0], -x[1], x[2]["file"], x[2]["start_line"]))
    return [_symbol_brief(s, sc) for sc, _, s in scored[:limit]]


def symbol_detail(index, symbol_id: str) -> dict:
    s = index.symbol_by_id.get(symbol_id)
    if not s:
        raise KeyError(f"符号不存在: {symbol_id}")
    chunk = index.chunk_by_id.get(symbol_id)
    callers = []
    for e in sorted(index.callers_by_callee.get(symbol_id, []),
                    key=lambda x: (-x["confidence"], x["caller"])):
        c = index.symbol_by_id.get(e["caller"], {})
        callers.append({
            **(_symbol_brief(c) if c else {"symbol_id": e["caller"], "title": e["caller"]}),
            "call_raw": e["raw"], "call_line": e["line"], "confidence": e["confidence"],
        })
    callees = []
    for e in sorted(index.callees_by_caller.get(symbol_id, []),
                    key=lambda x: (-x["confidence"], x["callee"])):
        c = index.symbol_by_id.get(e["callee"], {})
        callees.append({
            **(_symbol_brief(c) if c else {"symbol_id": e["callee"], "title": e["callee"]}),
            "call_raw": e["raw"], "call_line": e["line"], "confidence": e["confidence"],
        })
    imports = []
    if s["kind"] == "module":
        for imp in index.module_imports.get(s["module"], []):
            if imp.get("module"):
                imports.append({"module": imp["module"], "line": imp.get("line"), "target": imp.get("target")})
    else:
        for imp in index.module_imports.get(s.get("module", ""), []):
            if imp.get("module"):
                imports.append({"module": imp["module"], "line": imp.get("line"), "target": imp.get("target")})
    imported_by = sorted(index.module_in.get(s.get("module", ""), set())) if s["kind"] != "module" else sorted(index.module_in.get(s["module"], set()))
    return {
        "symbol": {
            **_symbol_brief(s),
            "qualname": s["qualname"],
            "source": s.get("source", ""),
            "decorators": s.get("decorators", []),
            "bases": s.get("bases", []),
            "methods": s.get("methods", []),
            "loc": s.get("loc", 0),
            "is_async": s.get("is_async", False),
        },
        "chunk": {"id": chunk["id"], "kind": chunk["kind"], "text": chunk["text"]} if chunk else None,
        "callers": callers,
        "callees": callees,
        "module_imports": imports,
        "module_imported_by": imported_by,
    }


# ---------------------------------------------------------------------------
# 循环依赖
# ---------------------------------------------------------------------------

def _tarjan(nodes: list[str], adj: dict[str, set[str]]) -> list[list[str]]:
    idx_counter = [0]
    stack: list[str] = []
    on_stack: set[str] = set()
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    result: list[list[str]] = []

    def strong(v: str):
        index[v] = low[v] = idx_counter[0]
        idx_counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in adj.get(v, ()):
            if w not in index:
                strong(w)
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
            strong(v)
    return result


def call_cycles(index, max_cycles: int = 8) -> list[list[str]]:
    nodes = [s["id"] for s in index.symbols if s["kind"] in ("function", "method", "class")]
    adj: dict[str, set[str]] = defaultdict(set)
    for e in index.call_edges:
        adj[e["caller"]].add(e["callee"])
    comps = _tarjan(nodes, adj)
    comps = [c for c in comps if len(c) <= 30]
    comps.sort(key=lambda c: (len(c), c))
    return comps[:max_cycles]


# ---------------------------------------------------------------------------
# 项目概览
# ---------------------------------------------------------------------------

def summary(index) -> dict:
    stats = dict(index.stats)
    module_fan_in = {m: len(index.module_in.get(m, set())) for m in index.module_node_by_id}
    module_fan_out = {m: len(index.module_out.get(m, set())) for m in index.module_node_by_id}
    core_modules = []
    for mid, node in index.module_node_by_id.items():
        core_modules.append({
            "module": mid,
            "file": node["file"],
            "loc": node.get("loc", 0),
            "symbol_count": node.get("symbol_count", 0),
            "fan_in": module_fan_in.get(mid, 0),
            "fan_out": module_fan_out.get(mid, 0),
            "doc": node.get("doc", ""),
        })
    core_modules.sort(key=lambda x: (-(x["fan_in"] * 2 + x["fan_out"]), x["module"]))

    entry_points = []
    for e in index.entry_points:
        s = index.symbol_by_id.get(e["symbol_id"])
        if not s:
            continue
        entry_points.append({
            **_symbol_brief(s),
            "reason": e["reason"],
        })

    fan_in = {e["callee"]: len({x["caller"] for x in index.callers_by_callee.get(e["callee"], [])})
              for e in index.call_edges}
    fan_out = {e["caller"]: len({x["callee"] for x in index.callees_by_caller.get(e["caller"], [])})
               for e in index.call_edges}
    top_symbols = []
    for s in index.symbols:
        if s["kind"] not in ("function", "method"):
            continue
        # 测试文件里的辅助函数被大量调用，但对「核心符号」没有参考价值
        if _is_test_path(s["file"]):
            continue
        fi = fan_in.get(s["id"], 0)
        fo = fan_out.get(s["id"], 0)
        if fi == 0 and fo == 0:
            continue
        top_symbols.append({
            **_symbol_brief(s),
            "fan_in": fi,
            "fan_out": fo,
        })
    top_symbols.sort(key=lambda x: (-x["fan_in"], -x["fan_out"], x["title"]))
    top_symbols = top_symbols[:8]

    cycles = (index.meta.get("cycles") or {}).get("modules", [])
    c_cycles = call_cycles(index)
    call_cycle_items = [
        {"size": len(c), "symbols": [index.title_of(sid) for sid in c[:10]]}
        for c in c_cycles
    ]
    arch = analyze_architecture(index)
    tech_stack = arch.pop("tech_stack", [])
    return {
        "stats": stats,
        "entry_points": entry_points,
        "core_modules": core_modules[:10],
        "top_symbols": top_symbols,
        "cycles": {"modules": cycles, "calls": call_cycle_items},
        "parse_errors": index.meta.get("parse_errors", []),
        "embed_model": index.meta.get("embed_model"),
        "embed_error": index.meta.get("embed_error"),
        "tech_stack": tech_stack,
        "architecture": arch,
    }


# ---------------------------------------------------------------------------
# 架构分析：技术栈识别与项目结构
# ---------------------------------------------------------------------------

TECH_LIBRARY = {
    # Web 框架
    "fastapi": ("Web 框架", "高性能异步 Web API 框架"),
    "flask": ("Web 框架", "轻量级 Web 框架"),
    "django": ("Web 框架", "全栈 Web 框架"),
    "tornado": ("Web 框架", "异步 Web 框架"),
    "aiohttp": ("Web 框架", "异步 HTTP 客户端 / 服务端"),
    "starlette": ("Web 框架", "轻量 ASGI 框架"),
    # 服务器
    "uvicorn": ("ASGI / WSGI 服务器", "ASGI 服务器"),
    "gunicorn": ("ASGI / WSGI 服务器", "WSGI 服务器"),
    "hypercorn": ("ASGI / WSGI 服务器", "ASGI 服务器"),
    # HTTP
    "requests": ("HTTP 客户端", "常用的同步 HTTP 请求库"),
    "httpx": ("HTTP 客户端", "支持同步 / 异步的 HTTP 客户端"),
    "urllib3": ("HTTP 底层库", "连接池与 HTTP 传输"),
    "certifi": ("HTTP 底层库", "CA 证书包"),
    "idna": ("HTTP 底层库", "国际化域名编码"),
    "charset_normalizer": ("HTTP 底层库", "字符集检测"),
    "chardet": ("HTTP 底层库", "字符集检测"),
    "httpcore": ("HTTP 底层库", "httpx 的底层传输实现"),
    # 校验 / 配置
    "pydantic": ("数据校验", "基于类型注解的数据校验"),
    "pydantic_settings": ("数据校验", "配置管理"),
    "marshmallow": ("数据校验", "对象序列化与校验"),
    "typing_extensions": ("类型 / 基础工具", "类型注解兼容工具"),
    "cryptography": ("安全 / 加密", "加密与证书工具"),
    "openssl": ("安全 / 加密", "OpenSSL 绑定（可选）"),
    "dotenv": ("配置 / 工具", "读取 .env 环境变量"),
    "yaml": ("配置 / 工具", "YAML 解析"),
    "tomli": ("配置 / 工具", "TOML 解析"),
    "click": ("CLI 框架", "命令行应用框架"),
    "typer": ("CLI 框架", "基于类型注解的 CLI 框架"),
    "rich": ("CLI 框架", "终端富文本输出"),
    "tqdm": ("配置 / 工具", "进度条"),
    # 数据库
    "sqlalchemy": ("数据库 / ORM", "Python SQL 工具包与 ORM"),
    "sqlmodel": ("数据库 / ORM", "结合 Pydantic 的 ORM"),
    "sqlite3": ("数据库 / ORM", "内置 SQLite 驱动"),
    "pymysql": ("数据库 / ORM", "MySQL 驱动"),
    "psycopg2": ("数据库 / ORM", "PostgreSQL 驱动"),
    "pymongo": ("数据库 / ORM", "MongoDB 驱动"),
    "redis": ("数据库 / ORM", "Redis 客户端"),
    "alembic": ("数据库 / ORM", "数据库迁移工具"),
    "peewee": ("数据库 / ORM", "轻量 ORM"),
    # 数据 / ML
    "numpy": ("数据处理", "数值计算"),
    "pandas": ("数据处理", "表格数据分析"),
    "scipy": ("数据处理", "科学计算"),
    "polars": ("数据处理", "高性能 DataFrame"),
    "torch": ("深度学习", "PyTorch"),
    "tensorflow": ("深度学习", "TensorFlow"),
    "keras": ("深度学习", "高层神经网络 API"),
    "transformers": ("大模型 / NLP", "Hugging Face 模型库"),
    "sentence_transformers": ("大模型 / NLP", "句向量 / 嵌入模型"),
    "openai": ("大模型 / NLP", "OpenAI API 客户端"),
    "anthropic": ("大模型 / NLP", "Claude API 客户端"),
    "tiktoken": ("大模型 / NLP", "Token 计数"),
    "langchain": ("大模型 / NLP", "LLM 应用编排框架"),
    "llama_index": ("大模型 / NLP", "RAG 框架"),
    "chromadb": ("向量检索 / RAG", "向量数据库"),
    "faiss": ("向量检索 / RAG", "高效向量相似度检索"),
    "rank_bm25": ("向量检索 / RAG", "BM25 关键词检索"),
    "sklearn": ("数据处理", "机器学习工具包"),
    "scikit_learn": ("数据处理", "机器学习工具包"),
    # 任务 / 异步
    "celery": ("任务队列", "分布式任务队列"),
    "rq": ("任务队列", "Redis 任务队列"),
    "dramatiq": ("任务队列", "任务队列"),
    # 测试
    "pytest": ("测试框架", "Python 测试框架"),
    "hypothesis": ("测试框架", "基于属性的测试"),
    "mock": ("测试框架", "Mock 工具"),
    "responses": ("测试框架", "HTTP 请求 Mock"),
    "faker": ("测试框架", "测试数据生成"),
    # 前端 / 文档
    "streamlit": ("Web UI / 可视化", "快速构建数据应用"),
    "gradio": ("Web UI / 可视化", "机器学习 Demo UI"),
    "matplotlib": ("Web UI / 可视化", "绘图库"),
    "plotly": ("Web UI / 可视化", "交互式图表"),
    "jinja2": ("Web UI / 可视化", "模板引擎"),
    "sphinx": ("文档工具", "文档生成"),
    "mkdocs": ("文档工具", "Markdown 文档站点"),
}

_TECH_CATEGORY_ORDER = [
    "Web 框架", "ASGI / WSGI 服务器", "HTTP 客户端", "HTTP 底层库", "数据校验",
    "类型 / 基础工具", "安全 / 加密", "配置 / 工具", "CLI 框架", "数据库 / ORM",
    "数据处理", "深度学习", "大模型 / NLP", "向量检索 / RAG", "任务队列",
    "测试框架", "Web UI / 可视化", "文档工具", "其他依赖",
]

# Python 2 兼容分支、类型检查占位模块等噪声 import，不算项目技术栈
_IGNORED_IMPORTS = {
    "_typeshed", "basehttpserver", "cstringio", "cookie", "cookielib", "httplib",
    "queue", "stringio", "urllib2", "urlparse", "configparser", "simplehttpserver",
    "socketserver", "thread", "tkinter", "__builtin__", "pkg_resources",
}


def analyze_architecture(index) -> dict:
    """根据 import 与目录结构识别技术栈、项目布局和顶层目录。"""
    import sys

    stdlib = set(getattr(sys, "stdlib_module_names", ()) or ())
    local_roots = {mid.split(".")[0] for mid in index.module_node_by_id}
    counts: dict[str, int] = defaultdict(int)
    modules_by_root: dict[str, set[str]] = defaultdict(set)
    for mod, imports in (index.module_imports or {}).items():
        for imp in imports:
            if imp.get("module"):
                continue  # 已解析为本地模块
            target = (imp.get("target") or "").strip()
            if not target or target.startswith("."):
                continue
            root = target.split(".")[0]
            if not root or root in stdlib or root in local_roots:
                continue
            if root.lower() in _IGNORED_IMPORTS:
                continue
            counts[root] += 1
            modules_by_root[root].add(mod)

    items = []
    for root, cnt in counts.items():
        cat, desc = TECH_LIBRARY.get(root.lower(), ("其他依赖", ""))
        items.append({
            "name": root, "category": cat, "description": desc,
            "imports": cnt, "modules": len(modules_by_root[root]),
        })

    def _sort_key(it: dict):
        cat = it["category"]
        idx = _TECH_CATEGORY_ORDER.index(cat) if cat in _TECH_CATEGORY_ORDER else 99
        return (idx, -it["modules"], it["name"].lower())

    items.sort(key=_sort_key)
    shown = items[:16]
    if len(items) > 16:
        rest = items[16:]
        shown.append({
            "name": f"其他 {len(rest)} 个依赖", "category": "其他依赖", "description": "",
            "imports": sum(x["imports"] for x in rest), "modules": sum(x["modules"] for x in rest),
        })

    nodes = index.module_node_by_id
    test_mods = [m for m in nodes if _is_test_path(nodes[m]["file"])]
    doc_mods = [m for m in nodes
                if "/docs/" in nodes[m]["file"].lower() or nodes[m]["file"].lower().startswith("docs/")]
    src_mods = [m for m in nodes
                if m not in test_mods and m not in doc_mods
                and nodes[m]["file"].lower().rsplit("/", 1)[-1] != "setup.py"]
    src_layout = any(nodes[m]["file"].startswith("src/") for m in nodes)

    def _top_group(path: str) -> str:
        parts = [p for p in path.replace("\\", "/").split("/") if p]
        if not parts:
            return "根目录"
        if parts[0] == "src" and len(parts) > 1:
            return parts[1]
        return parts[0] if len(parts) > 1 else "根目录"

    groups: dict[str, dict] = defaultdict(lambda: {"modules": 0, "symbols": 0})
    for m, node in nodes.items():
        groups[_top_group(node["file"])]["modules"] += 1
    for s in index.symbols:
        if s["kind"] == "module":
            continue
        groups[_top_group(s["file"])]["symbols"] += 1
    group_list = [
        {"name": name, "modules": val["modules"], "symbols": val["symbols"]}
        for name, val in groups.items()
    ]
    group_list.sort(key=lambda x: (-x["modules"], x["name"]))

    return {
        "language": "Python",
        "layout": "src 布局" if src_layout else "平铺布局",
        "source_modules": len(src_mods),
        "test_modules": len(test_mods),
        "doc_modules": len(doc_mods),
        "docs_files": index.stats.get("files_doc", 0),
        "has_tests": bool(test_mods),
        "groups": group_list[:8],
        "tech_stack": shown,
    }


# ---------------------------------------------------------------------------
# 影响分析
# ---------------------------------------------------------------------------

def _is_test_path(path: str) -> bool:
    low = path.lower()
    name = low.rsplit("/", 1)[-1]
    return low.startswith(("tests/", "test/")) or "/tests/" in low or "/test/" in low or name.startswith("test_") or name.endswith("_test.py")


def impact_analysis(index, symbol_id: str) -> dict:
    target = index.symbol_by_id.get(symbol_id)
    if not target:
        raise KeyError(f"符号不存在: {symbol_id}")
    kind = target["kind"]

    # 1) 种子
    seeds: set[str] = set()
    if kind == "module":
        mod = target["module"]
        seeds = {s["id"] for s in index.symbols
                 if s["module"] == mod and s["kind"] in ("function", "method", "class")}
    elif kind == "class":
        seeds = {symbol_id}
        seeds |= set(target.get("methods", []))
    else:
        seeds = {symbol_id}

    # 2) 反向调用闭包
    depth: dict[str, int] = {sid: 0 for sid in seeds}
    queue = deque(sorted(seeds))
    while queue:
        cur = queue.popleft()
        for caller in index.callers_set(cur):
            if caller not in depth and caller in index.symbol_by_id:
                depth[caller] = depth[cur] + 1
                queue.append(caller)

    direct_ids = sorted([sid for sid, d in depth.items() if d == 1],
                        key=lambda sid: index.title_of(sid))
    trans_ids = sorted([sid for sid, d in depth.items() if d >= 2],
                       key=lambda sid: (depth[sid], index.title_of(sid)))
    all_ids = list(depth.keys())

    def item(sid: str) -> dict:
        s = index.symbol_by_id[sid]
        return {
            **_symbol_brief(s),
            "depth": depth[sid],
            "is_test": _is_test_path(s["file"]),
        }

    direct_items = [item(s) for s in direct_ids]
    trans_items = [item(s) for s in trans_ids]

    # 3) 受影响模块
    mod_counts: dict[str, int] = defaultdict(int)
    for sid in all_ids:
        s = index.symbol_by_id.get(sid)
        if s and s.get("module"):
            mod_counts[s["module"]] += 1
    target_mod = target.get("module", "")
    impacted_modules = [
        {
            "module": mod,
            "file": index.module_node_by_id.get(mod, {}).get("file", ""),
            "count": cnt,
            "is_target_module": mod == target_mod,
        }
        for mod, cnt in mod_counts.items()
    ]
    impacted_modules.sort(key=lambda x: (-x["count"], x["module"]))

    # 4) 模块依赖反向闭包（修改模块可能影响哪些上游模块）
    if kind == "module":
        dep_seed = [target["module"]]
    else:
        dep_seed = [target_mod] if target_mod else []
    dep_depth: dict[str, int] = {}
    dq = deque()
    for m in dep_seed:
        dep_depth[m] = 0
        dq.append(m)
    while dq:
        cur = dq.popleft()
        for up in index.module_in.get(cur, set()):
            if up not in dep_depth:
                dep_depth[up] = dep_depth[cur] + 1
                dq.append(up)
    dependent_modules = [
        {
            "module": m,
            "file": index.module_node_by_id.get(m, {}).get("file", ""),
            "depth": d,
            "is_test": _is_test_path(index.module_node_by_id.get(m, {}).get("file", "")),
        }
        for m, d in dep_depth.items() if d >= 1
    ]
    dependent_modules.sort(key=lambda x: (x["depth"], x["module"]))

    # 5) 受影响测试
    test_map: dict[str, dict] = {}
    for sid in all_ids:
        s = index.symbol_by_id.get(sid)
        if s and _is_test_path(s["file"]):
            entry = test_map.setdefault(s["file"], {"file": s["file"], "tests": [], "via": "call"})
            entry["tests"].append({"symbol_id": sid, "title": s["qualname"], "start_line": s["start_line"]})
    # 文本引用到的测试文件（补充）
    name = target["name"]
    if len(name) >= 3 and kind != "module":
        for c in index.chunks:
            if c.get("symbol_id") and _is_test_path(c["path"]) and name in (c.get("text") or ""):
                if c["path"] not in test_map:
                    test_map[c["path"]] = {"file": c["path"], "tests": [], "via": "reference"}
                elif test_map[c["path"]]["via"] == "call":
                    test_map[c["path"]]["via"] = "call+reference"
    affected_tests = sorted(test_map.values(), key=lambda x: x["file"])

    # 6) 受影响入口
    affected_entries = []
    for sid in all_ids:
        e = index.entry_by_symbol.get(sid)
        if e:
            s = index.symbol_by_id[sid]
            affected_entries.append({
                "symbol_id": sid, "title": s["qualname"], "file": s["file"],
                "start_line": s["start_line"], "reason": e["reason"],
                "depth": depth[sid],
            })
    affected_entries.sort(key=lambda x: (x["depth"], x["title"]))

    # 7) 风险评分
    n_direct = len(direct_ids)
    n_trans = len(trans_ids)
    reasons: list[str] = []
    score = 0
    if n_trans >= 20:
        score += 40
        reasons.append(f"间接影响 {n_trans} 个上游符号，波及面大")
    elif n_trans >= 8:
        score += 28
        reasons.append(f"间接影响 {n_trans} 个上游符号")
    elif n_trans >= 3:
        score += 16
        reasons.append(f"间接影响 {n_trans} 个上游符号")
    elif n_trans >= 1:
        score += 6
        reasons.append(f"间接影响 {n_trans} 个上游符号")
    if n_direct:
        score += min(20, n_direct * 2)
        reasons.append(f"直接调用方 {n_direct} 个")
    if not name.startswith("_") or kind in ("class", "module"):
        score += 10
        reasons.append("属于公开接口/类型" if kind in ("class", "module") else "属于公开符号（非下划线开头）")
    else:
        reasons.append("名称为私有约定（下划线开头）")
    if affected_entries:
        score += 12
        reasons.append(f"影响 {len(affected_entries)} 个入口点")
    if kind == "class":
        score += 5
        reasons.append("修改类定义会影响其所有方法")
    if (target.get("loc") or 0) > 120:
        score += 5
        reasons.append(f"目标代码较长（{target.get('loc')} 行）")
    score = min(100, score)
    level = "高" if score >= 45 else ("中" if score >= 20 else "低")

    return {
        "target": {
            **_symbol_brief(target),
            "source": target.get("source", ""),
        },
        "risk": {"level": level, "score": score, "reasons": reasons},
        "counts": {
            "direct": n_direct,
            "transitive": n_trans,
            "total": len(all_ids),
            "modules": len(impacted_modules),
            "dependent_modules": len(dependent_modules),
            "tests": len(affected_tests),
            "entry_points": len(affected_entries),
        },
        "direct_callers": direct_items[:80],
        "transitive_callers": trans_items[:80],
        "impacted_modules": impacted_modules[:40],
        "dependent_modules": dependent_modules[:40],
        "affected_tests": affected_tests[:30],
        "affected_entry_points": affected_entries[:20],
        "seed_members": [item(sid) for sid in sorted(seeds) if sid != symbol_id][:30],
    }


# ---------------------------------------------------------------------------
# 学习路径
# ---------------------------------------------------------------------------

def _step_from_symbol(index, sid: str, role: str, reason: str, question: str) -> dict:
    s = index.symbol_by_id[sid]
    return {
        "order": 0,
        "role": role,
        "symbol_id": sid,
        "chunk_id": sid,
        "title": s["qualname"] if s["kind"] != "module" else s["module"],
        "kind": s["kind"],
        "path": s["file"],
        "start_line": s["start_line"],
        "end_line": s["end_line"],
        "loc": s.get("loc", 0),
        "signature": s.get("signature", ""),
        "docstring": (s.get("docstring") or "")[:400],
        "source_excerpt": (s.get("source") or s.get("overview") or "")[:900],
        "reason": reason,
        "key_question": question,
    }


def _entry_rank(index, sid: str) -> tuple:
    s = index.symbol_by_id.get(sid, {})
    name = s.get("name", "")
    if name in ("request", "get", "main", "run", "start", "serve"):
        r = 0
    elif name.startswith("__"):
        r = 3
    else:
        r = 1
    return (r, s.get("module", ""), name)


def call_chain_from_entries(index, target_sid: str, max_nodes: int = 8) -> list[dict]:
    """从程序入口到目标符号的最短调用链（用于问答的代码溯源展示）。"""
    if target_sid not in index.symbol_by_id:
        return []
    target = index.symbol_by_id[target_sid]
    if target["kind"] == "module":
        return []
    entries = [e["symbol_id"] for e in index.entry_points if e["symbol_id"] in index.symbol_by_id]
    entries.sort(key=lambda sid: _entry_rank(index, sid))
    if not entries:
        return []
    parent: dict[str, str | None] = {}
    seen: set[str] = set()
    dq: deque[str] = deque()
    for e in entries:
        if e not in seen:
            seen.add(e)
            parent[e] = None
            dq.append(e)
    found = target_sid in seen
    while dq and not found:
        cur = dq.popleft()
        for nxt in sorted(index.callees_set(cur)):
            if nxt not in seen and nxt in index.symbol_by_id:
                seen.add(nxt)
                parent[nxt] = cur
                if nxt == target_sid:
                    found = True
                    break
                dq.append(nxt)
    if not found:
        return []
    path: list[str] = []
    cur: str | None = target_sid
    while cur is not None:
        path.append(cur)
        cur = parent.get(cur)
    path.reverse()
    if len(path) < 2:
        return []
    if len(path) > max_nodes:
        path = path[:1] + path[-(max_nodes - 1):]
    out = []
    for i, sid in enumerate(path):
        s = index.symbol_by_id[sid]
        role = "entry" if i == 0 else ("target" if i == len(path) - 1 else "path")
        out.append({
            "symbol_id": sid, "title": index.title_of(sid), "kind": s["kind"],
            "path": s["file"], "start_line": s["start_line"], "end_line": s["end_line"],
            "role": role,
        })
    return out


def learning_path(index, goal: str, target_symbol_id: str | None = None,
                  use_llm: bool = True) -> dict:
    expansion = None
    if use_llm and not target_symbol_id:
        try:
            from .qa import expand_query
            expansion = expand_query(goal, None, use_llm=True)
        except Exception:
            expansion = None
    if expansion:
        hits = index.retriever().retrieve(
            expansion.get("rewritten_query") or goal, top_k=6, mode="hybrid_rerank",
            expansion=expansion.get("keywords") or [],
        )
    else:
        hits = index.retriever().retrieve(goal, top_k=6, mode="hybrid_rerank")
    target_sid = target_symbol_id
    if target_sid:
        if target_sid not in index.symbol_by_id:
            raise ValueError(f"目标符号不存在: {target_sid}")
    else:
        cand_ids: list[str] = []
        for h in hits:
            sid = h.get("symbol_id")
            if not sid or sid not in index.symbol_by_id:
                continue
            if index.symbol_by_id[sid]["kind"] not in ("function", "method"):
                continue
            if sid not in cand_ids:
                cand_ids.append(sid)
        # 自动选目标时避开入口本身，并优先选从入口可达的符号（保证能给出真实调用链）
        entry_all = [e["symbol_id"] for e in index.entry_points if e["symbol_id"] in index.symbol_by_id]
        reachable_all: set[str] = set(entry_all)
        reach_q: deque[str] = deque(entry_all)
        while reach_q:
            cur = reach_q.popleft()
            for nxt in index.callees_set(cur):
                if nxt not in reachable_all and nxt in index.symbol_by_id:
                    reachable_all.add(nxt)
                    reach_q.append(nxt)
        non_entry = [sid for sid in cand_ids if sid not in index.entry_by_symbol]
        reachable_picks = [sid for sid in non_entry if sid in reachable_all]
        picks = reachable_picks or non_entry or cand_ids
        if not reachable_picks and entry_all:
            # 检索命中都不可达时：从入口向下 2-3 层，按查询词相关度挑一个真实调用链节点
            goal_text = goal + (" " + " ".join(expansion.get("keywords") or []) if expansion else "")
            goal_tokens = set(tokenize(goal_text))
            if goal_tokens:
                scored: list[tuple[int, int, str]] = []
                frontier = deque((e, 0) for e in entry_all)
                seen_b = set(entry_all)
                while frontier:
                    cur, d = frontier.popleft()
                    if 1 <= d <= 3 and cur in index.symbol_by_id and cur not in index.entry_by_symbol:
                        s = index.symbol_by_id[cur]
                        if s["kind"] in ("function", "method"):
                            tks = (set(tokenize(s["name"])) | set(tokenize(s.get("docstring") or ""))
                                   | set(tokenize(s["qualname"].replace(".", " "))))
                            overlap = len(goal_tokens & tks)
                            if overlap > 0:
                                scored.append((overlap, -d, cur))
                    if d >= 3:
                        continue
                    for nxt in index.callees_set(cur):
                        if nxt not in seen_b and nxt in index.symbol_by_id:
                            seen_b.add(nxt)
                            frontier.append((nxt, d + 1))
                if scored:
                    scored.sort(key=lambda x: (-x[0], -x[1], x[2]))
                    picks = [scored[0][2]]
        if picks:
            target_sid = picks[0]
    if not target_sid:
        raise ValueError("无法从目标描述定位到具体函数/类，请换一种描述或手动指定目标符号")

    target = index.symbol_by_id[target_sid]
    if target["kind"] == "module":
        cands = [s for s in index.symbols
                 if s["kind"] in ("function", "method") and s["module"] == target["module"]]
        if not cands:
            raise ValueError("目标模块中暂无可分析函数，请指定具体符号")
        cands.sort(key=lambda s: (-(len(index.callers_set(s["id"])) + (8 if not s["name"].startswith("_") else 0)), s["name"]))
        target_sid = cands[0]["id"]
        target = index.symbol_by_id[target_sid]

    entry_ids = [e["symbol_id"] for e in index.entry_points if e["symbol_id"] in index.symbol_by_id]
    entry_ids.sort(key=lambda sid: _entry_rank(index, sid))

    # 多源 BFS：从入口沿调用边走到目标
    parent: dict[str, str | None] = {}
    dist: dict[str, int] = {}
    dq: deque[str] = deque()
    for e in entry_ids:
        if e not in dist:
            dist[e] = 0
            parent[e] = None
            dq.append(e)
    reachable = target_sid in dist
    while dq and not reachable:
        cur = dq.popleft()
        for nxt in sorted(index.callees_set(cur)):
            if nxt not in dist and nxt in index.symbol_by_id:
                dist[nxt] = dist[cur] + 1
                parent[nxt] = cur
                if nxt == target_sid:
                    reachable = True
                    break
                dq.append(nxt)

    method = "call_graph"
    if reachable:
        path_ids: list[str] = []
        cur = target_sid
        while cur is not None:
            path_ids.append(cur)
            cur = parent.get(cur)
        path_ids.reverse()
    else:
        method = "dependency"
        same_mod_entries = [e for e in entry_ids
                            if index.symbol_by_id.get(e, {}).get("module") == target.get("module")]
        prereqs = sorted(index.callees_set(target_sid),
                         key=lambda sid: (-len(index.callers_set(sid)), index.title_of(sid)))
        prereqs = [p for p in prereqs if index.symbol_by_id.get(p, {}).get("kind") in ("function", "method")]
        path_ids = (same_mod_entries[:1] or []) + prereqs[:3] + [target_sid]

    # 目标的前置依赖（不在主路径上）
    on_path = set(path_ids)
    prereq_ids = []
    for sid in sorted(index.callees_set(target_sid),
                      key=lambda x: (-len(index.callers_set(x)), index.title_of(x))):
        if sid in on_path or sid not in index.symbol_by_id:
            continue
        if index.symbol_by_id[sid]["kind"] not in ("function", "method"):
            continue
        prereq_ids.append(sid)
        if len(prereq_ids) >= 2:
            break

    # 背景文档（检索 top3 中有相关文档时）
    background_steps: list[dict] = []
    for h in hits[:3]:
        if h["kind"] == "doc":
            c = index.chunk_by_id.get(h["chunk_id"])
            if c:
                background_steps.append({
                    "order": 0,
                    "role": "background",
                    "symbol_id": None,
                    "chunk_id": c["id"],
                    "title": c["title"],
                    "kind": "doc",
                    "path": c["path"],
                    "start_line": c["start_line"],
                    "end_line": c["end_line"],
                    "loc": c["end_line"] - c["start_line"] + 1,
                    "signature": "",
                    "docstring": "",
                    "source_excerpt": c["text"][:900],
                    "reason": f"文档背景：先读 {c['path']} 的相关章节，建立整体印象。",
                    "key_question": "这个功能对外提供什么能力？有哪些使用限制？",
                })
            break

    # 主路径
    path_steps: list[dict] = []
    for i, sid in enumerate(path_ids):
        s = index.symbol_by_id[sid]
        if len(path_ids) == 1:
            role = "target"
            reason = "目标符号本身就是入口点，可直接从这里开始阅读。"
            q = "它是如何对外暴露和被调用的？"
        elif i == 0:
            e = index.entry_by_symbol.get(sid)
            role = "entry"
            why = f"（{e['reason']}）" if e else ""
            reason = f"调用链入口{why}。从入口开始，顺着调用关系追踪到目标实现。"
            q = "这个入口接收什么输入？它把工作委托给了谁？"
        elif i == len(path_ids) - 1:
            role = "target"
            reason = "目标实现所在位置。理解它之前，先确认上一跳是如何调用它的。"
            q = "它完成了哪些核心步骤？关键分支和边界条件是什么？"
        else:
            prev_t = index.title_of(path_ids[i - 1])
            next_t = index.title_of(path_ids[i + 1])
            role = "path"
            reason = f"由 {prev_t} 调用，并继续调用 {next_t}，是调用链上的关键一跳。"
            q = "它在这条调用链中承担什么职责？输入输出是什么？"
        path_steps.append(_step_from_symbol(index, sid, role, reason, q))

    prereq_steps: list[dict] = []
    for sid in prereq_ids:
        s = index.symbol_by_id[sid]
        prereq_steps.append(_step_from_symbol(
            index, sid, "prerequisite",
            f"目标 {target['qualname']} 直接依赖的 {s['qualname']}，先看懂它再读目标会更轻松。",
            "它提供了什么能力？调用它会返回什么或产生什么影响？",
        ))

    # 前置知识排在目标之前，最后一步始终是目标实现
    steps = background_steps + path_steps[:-1] + prereq_steps + path_steps[-1:]

    for i, st in enumerate(steps, start=1):
        st["order"] = i

    enriched = False
    llm_error = None
    if use_llm:
        try:
            from .llm import LLMClient
            client = LLMClient()
            if client.available:
                compact = [
                    {
                        "order": st["order"], "role": st["role"], "title": st["title"],
                        "path": st["path"], "signature": st["signature"][:180],
                        "doc": st["docstring"][:160],
                    }
                    for st in steps
                ]
                messages = [
                    {"role": "system", "content": (
                        "你是资深开源项目导览导师。根据给定的阅读步骤，为每一步补充一句中文的『阅读要点』"
                        "和一个简短的『自检问题』。只输出 JSON："
                        '{"steps":[{"order":1,"why":"...","check_question":"..."}]}。'
                        "why 要具体到该步骤在调用链中的职责，不要空话；每个字段不超过 60 字。"
                    )},
                    {"role": "user", "content": f"学习目标：{goal}\n步骤：{compact}"},
                ]
                data = client.chat_json(messages, timeout=45)
                by_order = {}
                for item in data.get("steps", []) or []:
                    try:
                        by_order[int(item.get("order"))] = item
                    except Exception:
                        pass
                for st in steps:
                    item = by_order.get(st["order"])
                    if not item:
                        continue
                    why = str(item.get("why") or "").strip()
                    q = str(item.get("check_question") or "").strip()
                    if why:
                        st["reason"] = why
                    if q:
                        st["key_question"] = q
                enriched = any(st["order"] in by_order for st in steps)
        except Exception as exc:
            llm_error = f"{type(exc).__name__}: {exc}"

    return {
        "goal": goal,
        "method": method,
        "target": _symbol_brief(target),
        "steps": steps,
        "path_length": len(path_ids),
        "enriched": enriched,
        "llm_error": llm_error,
        "query": expansion,
        "alternatives": [
            {**_symbol_brief(index.symbol_by_id[h["symbol_id"]]), "score": h["score"]}
            for h in hits if h.get("symbol_id") and h["symbol_id"] in index.symbol_by_id
        ][:5],
    }


# ---------------------------------------------------------------------------
# 图谱子图
# ---------------------------------------------------------------------------

def graph_data(index, kind: str = "module", focus: str | None = None,
               depth: int = 2, limit: int = 180) -> dict:
    depth = max(1, min(int(depth or 2), 4))
    if kind == "call":
        focus_sid = None
        if focus:
            if focus in index.symbol_by_id:
                focus_sid = focus
            else:
                cands = find_symbols(index, focus, limit=1)
                focus_sid = cands[0]["symbol_id"] if cands else None
        selected: set[str]
        if focus_sid:
            selected = {focus_sid}
            frontier = deque([(focus_sid, 0)])
            while frontier:
                cur, d = frontier.popleft()
                if d >= depth:
                    continue
                for nxt in sorted(index.callers_set(cur) | index.callees_set(cur)):
                    if nxt not in selected and nxt in index.symbol_by_id:
                        if len(selected) >= limit:
                            break
                        selected.add(nxt)
                        frontier.append((nxt, d + 1))
        else:
            degree = sorted(
                {s["id"] for s in index.symbols if s["kind"] in ("function", "method", "class")},
                key=lambda sid: (-(len(index.callers_set(sid)) + len(index.callees_set(sid))), sid),
            )
            top_n = limit if focus_sid else min(limit, 46)
            selected = set(degree[:min(limit, top_n)])
        nodes = []
        for sid in sorted(selected):
            s = index.symbol_by_id.get(sid)
            if not s:
                continue
            nodes.append({
                "id": sid,
                **_symbol_brief(s),
                "label": s["qualname"] if s["kind"] != "module" else s["module"],
                "fan_in": len(index.callers_set(sid)),
                "fan_out": len(index.callees_set(sid)),
                "degree": len(index.callers_set(sid)) + len(index.callees_set(sid)),
            })
        edges = []
        seen = set()
        for e in index.call_edges:
            if e["caller"] in selected and e["callee"] in selected:
                key = (e["caller"], e["callee"])
                if key in seen:
                    continue
                seen.add(key)
                edges.append({"source": e["caller"], "target": e["callee"],
                              "confidence": e["confidence"], "raw": e["raw"]})
        total = len([s for s in index.symbols if s["kind"] in ("function", "method", "class")])
        return {"kind": "call", "focus": focus_sid, "depth": depth,
                "nodes": nodes, "edges": edges, "truncated": len(nodes) >= limit,
                "total_nodes": total}

    # module graph
    focus_mod = None
    if focus:
        if focus in index.module_node_by_id:
            focus_mod = focus
        else:
            cands = find_symbols(index, focus, limit=1, include_modules=True)
            if cands:
                sid = cands[0]["symbol_id"]
                s = index.symbol_by_id.get(sid)
                if s:
                    focus_mod = s["module"] if s["kind"] != "module" else s["module"]
    selected_mods: set[str]
    if focus_mod:
        selected_mods = {focus_mod}
        frontier = deque([(focus_mod, 0)])
        while frontier:
            cur, d = frontier.popleft()
            if d >= depth:
                continue
            for nxt in sorted(index.module_out.get(cur, set()) | index.module_in.get(cur, set())):
                if nxt not in selected_mods:
                    selected_mods.add(nxt)
                    frontier.append((nxt, d + 1))
    else:
        selected_mods = set(index.module_node_by_id.keys())
    nodes = []
    for mid in sorted(selected_mods):
        node = index.module_node_by_id.get(mid, {})
        nodes.append({
            "id": mid,
            "symbol_id": index.module_symbol_id(mid),
            "label": mid.split(".")[-1] or mid,
            "full": mid,
            "kind": "module",
            "file": node.get("file", ""),
            "loc": node.get("loc", 0),
            "symbol_count": node.get("symbol_count", 0),
            "fan_in": len(index.module_in.get(mid, set())),
            "fan_out": len(index.module_out.get(mid, set())),
            "doc": node.get("doc", ""),
        })
    edges = [{"source": a, "target": b} for a, b in sorted(
        {(s, t) for s in selected_mods for t in index.module_out.get(s, set()) if t in selected_mods}
    )]
    return {"kind": "module", "focus": focus_mod, "depth": depth,
            "nodes": nodes, "edges": edges, "truncated": False,
            "total_nodes": len(index.module_node_by_id)}
