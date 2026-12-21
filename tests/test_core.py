"""CodeAtlas 核心测试：解析、调用图、模块依赖、检索、影响分析、学习路径与 API。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from codeatlas import analysis, qa  # noqa: E402
from codeatlas.ingest import ingest_repo  # noqa: E402
from codeatlas.retrieval.tokenizer import tokenize  # noqa: E402
from codeatlas.store import ProjectIndex  # noqa: E402

FILES = {
    "pkg/__init__.py": '"""Fixture package."""\n\nfrom .core import Engine, run\n\n__all__ = ["Engine", "run"]\n',
    "pkg/core.py": '''"""Core module for fixture."""


class Engine:
    """Engine drives execution."""

    def __init__(self, name: str = "e"):
        self.name = name

    def start(self):
        """Start the engine."""
        return self._boot()

    def _boot(self):
        return helper()


def helper():
    """Helper returns 42."""
    return 42


def run():
    """Run the engine end to end."""
    eng = Engine()
    return eng.start()


if __name__ == "__main__":
    run()
''',
    "pkg/cli.py": '''import click

from .core import run


@click.command()
def main():
    """CLI entry point."""
    return run()
''',
    "pkg/a.py": '''from .b import bee


def alpha():
    """Alpha calls bee."""
    return bee()
''',
    "pkg/b.py": '''from .a import alpha


def bee():
    """Bee returns one."""
    return 1
''',
    "docs/README.md": '''# Fixture

## Install

Run `run()` to start the engine.

## Usage

Use `Engine.start()` to boot the engine and call `helper()`.
''',
    "tests/test_core.py": '''from pkg.core import Engine, helper, run


def test_helper():
    assert helper() == 42


def test_run():
    assert run() == 42


def test_engine_start():
    assert Engine().start() == 42
''',
}


class FixtureMixin:
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp = Path(cls._tmp.name)
        cls.repo = cls.tmp / "fixture_repo"
        for rel, content in FILES.items():
            p = cls.repo / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        cls.data_dir = cls.tmp / "data"
        cls.meta = ingest_repo(cls.repo, name="fixture", embed=False, data_dir=cls.data_dir)
        cls.index = ProjectIndex.load("fixture", data_dir=cls.data_dir)
        cls.sid = staticmethod(lambda dotted: cls.index.symbol_by_dotted[dotted])

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()


class TestTokenizer(unittest.TestCase):
    def test_camel_and_snake(self):
        toks = tokenize("SessionRedirectMixin resolve_redirects")
        self.assertIn("session", toks)
        self.assertIn("redirect", toks)
        self.assertIn("resolve", toks)
        # 复数归一
        self.assertIn("redirect", toks)
        self.assertIn("redirects", toks)

    def test_chinese_bigrams(self):
        toks = tokenize("重试逻辑")
        self.assertIn("重试", toks)
        self.assertIn("逻辑", toks)


class TestIngestAndGraph(FixtureMixin, unittest.TestCase):
    def test_symbols(self):
        idx = self.index
        run_sid = self.sid("pkg.core.run")
        self.assertEqual(idx.symbol_by_id[run_sid]["kind"], "function")
        self.assertIn("Run the engine", idx.symbol_by_id[run_sid]["docstring"])
        eng_sid = self.sid("pkg.core.Engine")
        self.assertEqual(idx.symbol_by_id[eng_sid]["kind"], "class")
        start_sid = self.sid("pkg.core.Engine.start")
        self.assertEqual(idx.symbol_by_id[start_sid]["kind"], "method")
        self.assertEqual(idx.symbol_by_id[start_sid]["class_name"], "Engine")
        self.assertEqual(idx.symbol_by_id[start_sid]["start_line"], 10)

    def test_var_type_call_resolution(self):
        idx = self.index
        run_sid = self.sid("pkg.core.run")
        start_sid = self.sid("pkg.core.Engine.start")
        # eng = Engine(); eng.start() → Engine.start
        self.assertIn(start_sid, idx.callees_set(run_sid))
        # self._boot() → 同类方法
        self.assertIn(self.sid("pkg.core.Engine._boot"), idx.callees_set(start_sid))
        self.assertIn(self.sid("pkg.core.helper"), idx.callees_set(self.sid("pkg.core.Engine._boot")))
        # 测试代码中 Engine().start() 也应解析
        test_engine = self.sid("tests.test_core.test_engine_start")
        engine_start = idx.callees_set(test_engine)
        self.assertTrue(start_sid in engine_start or self.sid("pkg.core.Engine") in engine_start)

    def test_entry_points(self):
        idx = self.index
        entries = {e["symbol_id"]: e for e in idx.entry_points}
        run_sid = self.sid("pkg.core.run")
        main_sid = self.sid("pkg.cli.main")
        self.assertIn(run_sid, entries)
        self.assertIn(main_sid, entries)
        self.assertTrue(any(k in entries[main_sid]["reason"] for k in ("click", "装饰器", "main")))

    def test_module_cycle(self):
        idx = self.index
        cycles = idx.meta["cycles"]["modules"]
        self.assertTrue(any(set(c) == {"pkg.a", "pkg.b"} for c in cycles))
        self.assertIn("pkg.b", idx.module_out["pkg.a"])
        self.assertIn("pkg.a", idx.module_out["pkg.b"])

    def test_docs_chunked(self):
        docs = [c for c in self.index.chunks if c["kind"] == "doc"]
        self.assertTrue(any("Install" in c["title"] or "Install" in c["text"] for c in docs))
        self.assertTrue(all(c["path"] == "docs/README.md" for c in docs))

    def test_bm25_retrieval_without_embeddings(self):
        idx = self.index
        self.assertIsNone(idx.embeddings)
        hits = idx.retriever().retrieve("helper returns 42", top_k=3, mode="bm25")
        self.assertTrue(hits)
        self.assertTrue(any(h["title"].endswith("helper") for h in hits))
        # 无向量时混合检索仍可用（退化为 BM25 + 重排）
        hits2 = idx.retriever().retrieve("Engine start boot helper", top_k=5, mode="hybrid_rerank")
        self.assertTrue(hits2)
        self.assertTrue(any("Engine" in h["title"] or "helper" in h["title"] for h in hits2))

    def test_exclude_tests_by_default(self):
        idx = self.index
        hits = idx.retriever().retrieve("helper returns 42", top_k=10, mode="bm25")
        self.assertTrue(all("tests/" not in h["path"] for h in hits))
        hits_test = idx.retriever().retrieve("test helper", top_k=10, mode="bm25")
        self.assertTrue(any("tests/" in h["path"] for h in hits_test))

    def test_rerank_word_boundary(self):
        idx = self.index
        # 查询包含 header 时，不应把名字 head 的符号当作“精确命中”
        hits = idx.retriever().retrieve("Location header redirect handling", top_k=5, mode="hybrid_rerank")
        for h in hits:
            self.assertNotIn("符号名精确命中", h["reasons"]) if h["title"] == "head" else None

    def test_search_hits(self):
        idx = self.index
        hits = qa.search(idx, "engine start helper", top_k=5, mode="bm25")
        self.assertTrue(hits)
        self.assertEqual(hits[0]["number"], 1)
        self.assertIn("kind_label", hits[0])
        self.assertIn("reasons", hits[0])

    def test_impact_direct_and_transitive(self):
        idx = self.index
        res = analysis.impact_analysis(idx, self.sid("pkg.core.Engine.start"))
        direct = {x["symbol_id"] for x in res["direct_callers"]}
        trans = {x["symbol_id"] for x in res["transitive_callers"]}
        run_sid = self.sid("pkg.core.run")
        self.assertIn(run_sid, direct)
        # run 被 CLI main / 测试 / 入口调用 → 间接影响
        self.assertTrue(self.sid("tests.test_core.test_run") in direct or self.sid("tests.test_core.test_run") in trans)
        self.assertIn("tests/test_core.py", [t["file"] for t in res["affected_tests"]])
        self.assertIn(res["risk"]["level"], ("低", "中", "高"))
        self.assertGreater(res["risk"]["score"], 0)

    def test_impact_class_includes_methods(self):
        idx = self.index
        res = analysis.impact_analysis(idx, self.sid("pkg.core.Engine"))
        members = {m["symbol_id"] for m in res["seed_members"]}
        self.assertIn(self.sid("pkg.core.Engine.start"), members)
        self.assertIn(self.sid("pkg.core.Engine._boot"), members)

    def test_impact_module(self):
        idx = self.index
        res = analysis.impact_analysis(idx, "module:pkg.core")
        self.assertGreater(res["counts"]["total"], 0)
        self.assertTrue(any(m["module"] == "pkg.core" for m in res["impacted_modules"]))
        self.assertTrue(any(m["module"] == "pkg" for m in res["dependent_modules"]))

    def test_learning_path_explicit_target(self):
        idx = self.index
        res = analysis.learning_path(idx, "how does run start the engine", target_symbol_id=self.sid("pkg.core.Engine.start"), use_llm=False)
        titles = [s["title"] for s in res["steps"]]
        self.assertEqual(res["method"], "call_graph")
        self.assertIn("Engine.start", titles)
        self.assertGreaterEqual(len(res["steps"]), 2)
        self.assertEqual(res["steps"][-1]["role"], "target")
        roles = [s["role"] for s in res["steps"]]
        self.assertIn("entry", roles)
        self.assertLess(roles.index("entry"), roles.index("target"))

    def test_learning_path_auto_target_skips_entry(self):
        idx = self.index
        res = analysis.learning_path(idx, "Engine start boot helper", use_llm=False)
        self.assertNotIn(res["target"]["symbol_id"], idx.entry_by_symbol)
        self.assertTrue(res["steps"])

    def test_graph_data(self):
        idx = self.index
        mods = analysis.graph_data(idx, kind="module")
        self.assertEqual(len(mods["nodes"]), idx.stats["modules"])
        self.assertTrue(mods["edges"])
        calls = analysis.graph_data(idx, kind="call", focus=self.sid("pkg.core.Engine.start"), depth=1)
        ids = {n["id"] for n in calls["nodes"]}
        self.assertIn(self.sid("pkg.core.run"), ids)
        self.assertTrue(calls["edges"])

    def test_symbol_detail_and_find(self):
        idx = self.index
        res = analysis.symbol_detail(idx, self.sid("pkg.core.run"))
        self.assertIn("source", res["symbol"])
        self.assertTrue(res["callees"])
        found = analysis.find_symbols(idx, "Engine.start")
        self.assertTrue(found)
        self.assertTrue(found[0]["title"].endswith("Engine.start"))

    def test_summary(self):
        s = analysis.summary(self.index)
        self.assertEqual(s["stats"]["chunks"], self.index.stats["chunks"])
        self.assertTrue(s["entry_points"])
        self.assertTrue(s["core_modules"])
        for sym in s["top_symbols"]:
            self.assertFalse(sym["file"].startswith("tests/"), "核心符号不应包含测试辅助函数")

    def test_architecture_and_tech_stack(self):
        s = analysis.summary(self.index)
        arch = s["architecture"]
        self.assertEqual(arch["language"], "Python")
        self.assertGreaterEqual(arch["source_modules"], 2)
        self.assertTrue(arch["has_tests"])
        self.assertTrue(any(g["name"] == "pkg" for g in arch["groups"]))
        tech_names = [t["name"] for t in s["tech_stack"]]
        self.assertIn("click", tech_names)
        self.assertEqual(
            next(t for t in s["tech_stack"] if t["name"] == "click")["category"], "CLI 框架"
        )

    def test_call_chain_and_provenance(self):
        idx = self.index
        start_sid = self.sid("pkg.core.Engine.start")
        chain = analysis.call_chain_from_entries(idx, start_sid)
        self.assertGreaterEqual(len(chain), 2)
        self.assertEqual(chain[0]["role"], "entry")
        self.assertEqual(chain[-1]["symbol_id"], start_sid)
        self.assertEqual(chain[-1]["role"], "target")
        res = qa.answer(idx, "Engine 的 start 方法会调用哪些函数？", use_llm=False)
        prov = res.get("provenance")
        self.assertIsNotNone(prov)
        self.assertTrue(prov["primary"]["path"])
        self.assertTrue(prov["why"])
        self.assertTrue(prov["primary"]["source"])


class TestAPI(FixtureMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._old_env = os.environ.get("CODEATLAS_DATA_DIR")
        os.environ["CODEATLAS_DATA_DIR"] = str(cls.data_dir)
        from fastapi.testclient import TestClient
        import codeatlas.server as server
        server._index_cache.clear()
        cls.client = TestClient(server.app)

    @classmethod
    def tearDownClass(cls):
        if cls._old_env is None:
            os.environ.pop("CODEATLAS_DATA_DIR", None)
        else:
            os.environ["CODEATLAS_DATA_DIR"] = cls._old_env
        super().tearDownClass()

    def test_health_projects_summary(self):
        c = self.client
        r = c.get("/api/health")
        self.assertEqual(r.status_code, 200)
        r = c.get("/api/projects")
        self.assertTrue(any(p["id"] == "fixture" for p in r.json()["projects"]))
        r = c.get("/api/projects/fixture/summary")
        self.assertEqual(r.status_code, 200)
        self.assertIn("entry_points", r.json())

    def test_index_page_and_ingest_validation(self):
        c = self.client
        r = c.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("rp-onboarding", r.text)
        self.assertIn("onboarding-demo", r.text)
        self.assertIn("rp-quickstart", r.text)
        self.assertIn("help-modal", r.text)
        r = c.post("/api/projects/ingest", json={})
        self.assertEqual(r.status_code, 400)
        r = c.get("/api/projects/missing/summary")
        self.assertEqual(r.status_code, 404)

    def test_demo_existing_meta_fast_path(self):
        from codeatlas.bootstrap import ensure_demo_project
        with tempfile.TemporaryDirectory() as td:
            project_dir = Path(td) / "requests"
            project_dir.mkdir(parents=True)
            meta = {"id": "requests", "name": "requests", "embed_model": "models/multilingual-e5-small", "stats": {}}
            (project_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
            got = ensure_demo_project(embed=True, data_dir=td)
            self.assertEqual(got["id"], "requests")
            self.assertEqual(got["embed_model"], "models/multilingual-e5-small")

    def test_portable_model_names(self):
        from codeatlas import config
        self.assertEqual(config.model_storage_name(str(config.LOCAL_EMBED_DIR)), "models/multilingual-e5-small")
        resolved = config.resolve_embed_model("models/multilingual-e5-small")
        self.assertIn(resolved, (str(config.LOCAL_EMBED_DIR), "models/multilingual-e5-small"))

    def test_search_and_ask_extractive(self):
        c = self.client
        r = c.get("/api/projects/fixture/search", params={"q": "helper", "mode": "bm25"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["hits"])
        r = c.post("/api/projects/fixture/ask", json={"question": "helper 返回什么？", "use_llm": False})
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["mode"], "extractive")
        self.assertTrue(data["citations"])
        self.assertEqual(data["citations"][0]["number"], 1)
        prov = data.get("provenance")
        self.assertTrue(prov and prov.get("primary"))
        self.assertTrue(prov["primary"].get("path"))

    def test_impact_path_graph_chunk(self):
        c = self.client
        sid = self.sid("pkg.core.Engine.start")
        r = c.post("/api/projects/fixture/impact", json={"symbol_id": sid})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["target"]["symbol_id"], sid)
        r = c.post("/api/projects/fixture/learning-path", json={"goal": "engine", "target_symbol_id": sid, "use_llm": False})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["steps"])
        r = c.get("/api/projects/fixture/graph", params={"kind": "call", "focus": sid, "depth": 1})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["nodes"])
        r = c.get("/api/projects/fixture/symbols/search", params={"q": "Engine", "include_modules": "true"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["symbols"])
        r = c.get("/api/projects/fixture/chunk/" + "symbol:pkg.core.Engine.start")
        self.assertEqual(r.status_code, 200)
        self.assertIn("def start", r.json()["symbol"]["source"])
        r = c.get("/api/projects/fixture/chunk/" + "doc:docs/README.md%230")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["chunk"]["kind"], "doc")
        r = c.get("/api/projects/nope/summary")
        self.assertEqual(r.status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
