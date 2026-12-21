"""Python AST 解析：符号、签名、文档、调用点、导入与入口线索。"""
from __future__ import annotations

import ast
from pathlib import Path

from .walker import read_text

_ROUTE_ENDS = {
    "command", "route", "get", "post", "put", "delete", "patch", "head", "options",
    "websocket", "endpoint", "on_event", "middleware", "task", "hookimpl",
}
_ROUTE_HEADS = {
    "app", "router", "cli", "api", "bp", "blueprint", "server", "typer", "click",
    "web", "application", "graphql",
}
_NON_ROUTE_HEADS = {
    "mock", "pytest", "property", "staticmethod", "classmethod", "lru_cache",
    "cache", "validator", "field_validator", "model_validator", "unittest",
}


def _dotted_parts(node) -> list[str] | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        parts.reverse()
        return parts
    return None


class _CallVisitor(ast.NodeVisitor):
    """收集一个函数体内部的调用点（不进入嵌套函数/类）。"""

    def __init__(self):
        self.calls: list[dict] = []

    def visit_FunctionDef(self, node):
        return

    def visit_AsyncFunctionDef(self, node):
        return

    def visit_ClassDef(self, node):
        return

    def visit_Call(self, node):
        line = node.lineno
        parts = _dotted_parts(node.func)
        if parts:
            rec = {"raw": ".".join(parts), "tail": parts[-1], "line": line}
            # Foo().bar() 形式：记录接收者表达式，便于解析到类方法
            if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Call):
                base_parts = _dotted_parts(node.func.value.func)
                if base_parts:
                    rec["base"] = ".".join(base_parts)
            self.calls.append(rec)
        elif isinstance(node.func, ast.Attribute):
            # 更深层的链式调用，如 get_engine().run()；仅保留尾名
            base_parts = _dotted_parts(node.func.value.func) if (
                isinstance(node.func.value, ast.Call)
            ) else None
            rec = {"raw": None, "tail": node.func.attr, "line": line}
            if base_parts:
                rec["base"] = ".".join(base_parts)
            self.calls.append(rec)
        self.generic_visit(node)


def _collect_calls(body: list[ast.stmt]) -> list[dict]:
    v = _CallVisitor()
    for stmt in body:
        v.visit(stmt)
    return v.calls


def _collect_var_types(body: list[ast.stmt]) -> dict[str, str]:
    """粗略推断局部变量的类型：x = SomeClass() / with SomeClass() as x / x: Cls = ..."""
    types: dict[str, str] = {}

    class _V(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            return

        def visit_AsyncFunctionDef(self, node):
            return

        def visit_ClassDef(self, node):
            return

        def visit_Assign(self, node):
            if isinstance(node.value, ast.Call):
                parts = _dotted_parts(node.value.func)
                if parts:
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            types[t.id] = ".".join(parts)
            self.generic_visit(node)

        def visit_AnnAssign(self, node):
            parts = _dotted_parts(node.annotation)
            if isinstance(node.target, ast.Name) and parts:
                types[node.target.id] = ".".join(parts)
            self.generic_visit(node)

        def visit_With(self, node):
            for item in node.items:
                if isinstance(item.optional_vars, ast.Name) and isinstance(item.context_expr, ast.Call):
                    parts = _dotted_parts(item.context_expr.func)
                    if parts:
                        types[item.optional_vars.id] = ".".join(parts)
            self.generic_visit(node)

    v = _V()
    for stmt in body:
        v.visit(stmt)
    return types


def _is_main_guard(test) -> bool:
    if not isinstance(test, ast.Compare) or len(test.ops) != 1 or len(test.comparators) != 1:
        return False
    left, op, right = test.left, test.ops[0], test.comparators[0]
    if not isinstance(op, ast.Eq):
        return False

    def is_name(n):
        return isinstance(n, ast.Name) and n.id == "__name__"

    def is_main(n):
        return isinstance(n, ast.Constant) and n.value == "__main__"

    return (is_name(left) and is_main(right)) or (is_name(right) and is_main(left))


def _decorator_is_entry(dec) -> str | None:
    func = dec.func if isinstance(dec, ast.Call) else dec
    parts = _dotted_parts(func) or []
    if not parts:
        return None
    head, tail = parts[0], parts[-1]
    if head in _NON_ROUTE_HEADS:
        return None
    try:
        text = ast.unparse(dec)
    except Exception:
        text = tail
    if tail in _ROUTE_ENDS:
        if isinstance(dec, ast.Call) and (head in _ROUTE_HEADS or tail in {"command", "route"}):
            return f"装饰器 {text[:70]}"
    return None


def _resolve_from_base(module_name: str, is_package: bool, node: ast.ImportFrom) -> str | None:
    """把 from ... import 的相对/绝对模块基址解析为完整点分路径。"""
    if node.level and node.level > 0:
        parts = module_name.split(".")
        pkg = parts if is_package else parts[:-1]
        up = node.level - 1
        if up > len(pkg):
            return None
        base = pkg[:len(pkg) - up] if up else pkg[:]
        if node.module:
            base = base + node.module.split(".")
        return ".".join(base) if base else None
    return node.module or ""


def _collect_imports(tree: ast.Module, module_name: str, is_package: bool) -> tuple[list[dict], dict[str, dict]]:
    """返回 (imports 列表, 局部名 -> {target, kind: 'module'|'symbol', base})。"""
    imports: list[dict] = []
    bindings: dict[str, dict] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = alias.name
                local = alias.asname or alias.name.split(".")[0]
                if alias.asname:
                    bind = {"target": target, "kind": "module"}
                    bindings[local] = bind
                else:
                    # import a.b → 局部绑定 a，可访问 a.b
                    bindings.setdefault(local, {"target": local, "kind": "module"})
                imports.append({"local": local, "target": target, "kind": "module", "line": node.lineno})
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_from_base(module_name, is_package, node)
            if base is None:
                continue
            for alias in node.names:
                if alias.name == "*":
                    continue
                local = alias.asname or alias.name
                target = f"{base}.{alias.name}" if base else alias.name
                bindings[local] = {"target": target, "kind": "symbol", "base": base}
                imports.append({
                    "local": local, "target": target, "kind": "symbol",
                    "base": base, "line": node.lineno,
                })
    return imports, bindings


class _Parser:
    def __init__(self, source: str, rel_path: str, module_name: str):
        self.source = source
        self.rel_path = rel_path
        self.module_name = module_name
        self.lines = source.splitlines()
        self.symbols: list[dict] = []
        self.entry_hints: list[dict] = []
        self.main_guard_calls: list[dict] = []
        self.has_main_guard = False

    def _segment(self, node) -> tuple[str, int, int]:
        start = node.lineno
        end = getattr(node, "end_lineno", None) or start
        return "\n".join(self.lines[start - 1:end]), start, end

    def _func_record(self, node, qualname: str, class_stack: list[str], func_stack: list[str]) -> dict:
        text, start, end = self._segment(node)
        try:
            args = ast.unparse(node.args)
        except Exception:
            args = "..."
        ret = ""
        returns_raw = ""
        if getattr(node, "returns", None) is not None:
            try:
                returns_raw = ast.unparse(node.returns).strip()
                ret = " -> " + returns_raw
            except Exception:
                pass
        prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        decorators: list[str] = []
        for d in node.decorator_list:
            try:
                decorators.append(ast.unparse(d))
            except Exception:
                pass
        cls_name = ".".join(class_stack) if class_stack else ""
        is_method = bool(class_stack) and not func_stack
        rec = {
            "id": f"symbol:{self.module_name}.{qualname}",
            "kind": "method" if is_method else "function",
            "name": node.name,
            "qualname": qualname,
            "module": self.module_name,
            "class_name": cls_name,
            "file": self.rel_path,
            "start_line": start,
            "end_line": end,
            "signature": f"{prefix} {node.name}({args}){ret}",
            "docstring": ast.get_docstring(node) or "",
            "source": text,
            "decorators": decorators,
            "is_async": isinstance(node, ast.AsyncFunctionDef),
            "calls_raw": _collect_calls(node.body),
            "var_types": _collect_var_types(node.body),
            "returns_raw": returns_raw,
            "loc": end - start + 1,
        }
        if qualname == "main" and not class_stack and not func_stack:
            self.entry_hints.append({"symbol_id": rec["id"], "reason": "main() 函数"})
        for d in node.decorator_list:
            reason = _decorator_is_entry(d)
            if reason:
                self.entry_hints.append({"symbol_id": rec["id"], "reason": reason})
                break
        return rec

    def _class_record(self, node: ast.ClassDef, qualname: str, class_stack: list[str],
                      func_stack: list[str], methods_meta: list[dict]) -> dict:
        text, start, end = self._segment(node)
        bases: list[str] = []
        for b in node.bases:
            try:
                bases.append(ast.unparse(b))
            except Exception:
                pass
        decorators: list[str] = []
        for d in node.decorator_list:
            try:
                decorators.append(ast.unparse(d))
            except Exception:
                pass
        doc = ast.get_docstring(node) or ""
        cls_full = ".".join(class_stack + func_stack + [node.name])
        overview_parts = [f"class {node.name}({', '.join(bases)}):" if bases else f"class {node.name}:"]
        if doc:
            overview_parts.append('    """' + doc.strip().splitlines()[0][:300] + '"""')
        if doc and len(doc) > 300:
            overview_parts.append("    # " + doc.strip().replace("\n", " ")[:600])
        if methods_meta:
            overview_parts.append("    # 方法:")
            for m in methods_meta:
                overview_parts.append("    #   " + m["signature"].replace("\n", " ")[:160])
        return {
            "id": f"symbol:{self.module_name}.{qualname}",
            "kind": "class",
            "name": node.name,
            "qualname": qualname,
            "module": self.module_name,
            "class_name": cls_full,
            "file": self.rel_path,
            "start_line": start,
            "end_line": end,
            "signature": f"class {node.name}({', '.join(bases)})" if bases else f"class {node.name}",
            "docstring": doc,
            "source": text,
            "overview": "\n".join(overview_parts),
            "decorators": decorators,
            "bases": bases,
            "methods": [m["id"] for m in methods_meta],
            "loc": end - start + 1,
        }

    def walk_body(self, body: list[ast.stmt], class_stack: list[str], func_stack: list[str],
                  top_level: bool = False):
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # 跳过 @overload 类型存根，避免同名符号重复分块
                dec_tails = []
                for d in stmt.decorator_list:
                    node = d.func if isinstance(d, ast.Call) else d
                    parts = _dotted_parts(node) or []
                    if parts:
                        dec_tails.append(parts[-1])
                if "overload" in dec_tails:
                    continue
                qualname = ".".join(class_stack + func_stack + [stmt.name])
                rec = self._func_record(stmt, qualname, class_stack, func_stack)
                self.symbols.append(rec)
                self.walk_body(stmt.body, class_stack, func_stack + [stmt.name])
            elif isinstance(stmt, ast.ClassDef):
                prefix = class_stack + func_stack
                qualname = ".".join(prefix + [stmt.name])
                methods_meta: list[dict] = []
                class_symbol_index = len(self.symbols)
                # 先占位，方法解析完成后回填
                self.symbols.append({})
                self.walk_body(stmt.body, prefix + [stmt.name], [])
                for s in self.symbols[class_symbol_index + 1:]:
                    if s.get("class_name") == qualname and s.get("kind") == "method":
                        methods_meta.append({"id": s["id"], "signature": s["signature"]})
                rec = self._class_record(stmt, qualname, class_stack, func_stack, methods_meta)
                self.symbols[class_symbol_index] = rec
                for d in stmt.decorator_list:
                    reason = _decorator_is_entry(d)
                    if reason:
                        self.entry_hints.append({"symbol_id": rec["id"], "reason": reason})
                        break
            elif isinstance(stmt, ast.If):
                if top_level and _is_main_guard(stmt.test):
                    self.has_main_guard = True
                    v = _CallVisitor()
                    for s in stmt.body:
                        v.visit(s)
                    for c in v.calls:
                        self.main_guard_calls.append({"raw": c.get("raw") or c.get("tail"), "line": c["line"]})
                    # 仍要继续寻找内部定义（极少见）
                    self.walk_body(stmt.body, class_stack, func_stack, top_level=False)
                elif top_level:
                    self.walk_body(stmt.body, class_stack, func_stack, top_level=True)
                    for orelse in getattr(stmt, "orelse", []) or []:
                        pass
            elif isinstance(stmt, (ast.Try, ast.With)):
                if top_level:
                    self.walk_body(getattr(stmt, "body", []), class_stack, func_stack, top_level=True)
            elif isinstance(stmt, (ast.Import, ast.ImportFrom)):
                pass


def parse_python_file(path: Path, rel_path: str, module_name: str) -> dict:
    source = read_text(path)
    is_package = rel_path.replace("\\", "/").endswith("__init__.py")
    lines = source.splitlines()
    try:
        tree = ast.parse(source, filename=rel_path)
    except (SyntaxError, ValueError) as exc:
        return {
            "module": module_name, "path": rel_path, "parse_error": str(exc),
            "symbols": [], "imports": [], "bindings": {}, "entry_hints": [],
            "main_guard_calls": [], "has_main_guard": False,
            "docstring": "", "line_count": len(lines), "defines": [],
        }
    imports, bindings = _collect_imports(tree, module_name, is_package)
    parser = _Parser(source, rel_path, module_name)
    parser.walk_body(tree.body, [], [], top_level=True)
    module_doc = ast.get_docstring(tree) or ""
    returns_count = 0
    for s in parser.symbols:
        if s["kind"] in ("function", "method"):
            returns_count += 1
    return {
        "module": module_name,
        "path": rel_path,
        "is_package": is_package,
        "parse_error": None,
        "symbols": parser.symbols,
        "imports": imports,
        "bindings": bindings,
        "entry_hints": parser.entry_hints,
        "main_guard_calls": parser.main_guard_calls,
        "has_main_guard": parser.has_main_guard,
        "docstring": module_doc,
        "line_count": max(1, len(lines)),
    }


def build_module_overview(module_name: str, rel_path: str, doc: str, symbols: list[dict],
                          imports: list[dict]) -> str:
    parts = [f"module {module_name}  (file: {rel_path})"]
    if doc:
        parts.append('"""' + doc.strip()[:900] + '"""')
    top_defs = [s for s in symbols if "." not in s["qualname"]]
    if top_defs:
        parts.append("顶层定义:")
        for s in top_defs:
            first_doc = (s.get("docstring") or "").strip().splitlines()[0][:100] if s.get("docstring") else ""
            parts.append(f"- {s['signature'].splitlines()[0][:160]}" + (f"  # {first_doc}" if first_doc else ""))
    if imports:
        seen = []
        for imp in imports:
            t = imp.get("base") or imp.get("target") or ""
            if t and t not in seen:
                seen.append(t)
        if seen:
            parts.append("依赖: " + ", ".join(sorted(seen)[:40]))
    return "\n".join(parts)
