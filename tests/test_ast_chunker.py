"""Unit tests for AST-aware chunker and Qdrant Code RAG index."""

from __future__ import annotations

from pathlib import Path

from rag.ast_chunker import chunk_python_source, chunk_repository
from rag.code_index import CodeIndex, HashEmbedder

BENCHMARKS_ROOT = Path(__file__).resolve().parent.parent / "benchmarks" / "buggy_tasks"


def test_chunks_functions_decorators_and_classes_with_exact_lines():
    sample = '''"""Sample module."""

from dataclasses import dataclass


@dataclass
class Point:
    """2D point."""
    x: int
    y: int


def helper(val: int) -> int:
    """Double a number."""
    return val * 2


class Calculator:
    """Basic calculator."""

    @staticmethod
    def add(a: int, b: int) -> int:
        return a + b

    async def compute(self, x: int) -> int:
        return helper(x)
'''
    chunks = chunk_python_source(sample, "calc.py")
    by_symbol = {c.symbol: c for c in chunks}

    assert "Point" in by_symbol
    assert by_symbol["Point"].kind == "class"
    assert by_symbol["Point"].source.startswith("@dataclass")
    assert by_symbol["Point"].start_line == 6

    assert "helper" in by_symbol
    assert by_symbol["helper"].kind == "function"
    assert by_symbol["helper"].docstring == "Double a number."

    assert "Calculator" in by_symbol
    assert "Calculator.add" in by_symbol
    assert by_symbol["Calculator.add"].kind == "method"
    assert "@staticmethod" in by_symbol["Calculator.add"].source

    assert "Calculator.compute" in by_symbol
    assert by_symbol["Calculator.compute"].kind == "async_method"


def test_syntax_error_and_module_only_fallback():
    broken = "def oops(:\n    pass\n"
    chunks = chunk_python_source(broken, "broken.py")
    assert len(chunks) == 1
    assert chunks[0].kind == "module"
    assert chunks[0].symbol == "<module>"

    script = "CONST = 42\nVALUE = CONST * 2\n"
    script_chunks = chunk_python_source(script, "constants.py")
    assert len(script_chunks) == 1
    assert script_chunks[0].kind == "module"
    assert script_chunks[0].start_line == 1
    assert script_chunks[0].end_line == 2


def test_chunk_repository_skips_excluded_dirs(tmp_path: Path):
    (tmp_path / "app.py").write_text("def run():\n    return 1\n", encoding="utf-8")
    cache_dir = tmp_path / "__pycache__"
    cache_dir.mkdir()
    (cache_dir / "ignored.py").write_text("def ghost():\n    pass\n", encoding="utf-8")

    chunks = chunk_repository(tmp_path)
    assert [c.symbol for c in chunks] == ["run"]
    assert chunks[0].file_path == "app.py"


def test_code_index_retrieves_relevant_buggy_methods():
    repo = BENCHMARKS_ROOT / "task_03_lru_eviction"
    index = CodeIndex(embedder=HashEmbedder())
    count = index.index_repository(repo)
    assert count >= 6

    results = index.search(
        "put evicts capacity expired ttl entry in TTLLRUCache",
        top_k=3,
        exclude_tests=True,
    )
    assert results
    symbols = [r.chunk.symbol for r in results]
    assert "TTLLRUCache.put" in symbols
    assert all(not r.chunk.file_path.startswith("test_") for r in results)
    index.close()


def test_code_index_disk_persistence_and_empty_search(tmp_path: Path):
    persist_dir = tmp_path / "qdrant_local"
    repo = BENCHMARKS_ROOT / "task_02_currency_rounding"

    index = CodeIndex(embedder=HashEmbedder(), persist_path=persist_dir)
    assert index.search("anything") == []

    indexed = index.index_repository(repo)
    assert indexed >= 4
    hits = index.search("split_bill distribute leftover cents", top_k=3, exclude_tests=True)
    assert hits[0].chunk.symbol == "split_bill"
    index.close()
