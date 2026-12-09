"""AST-aware Python source code chunker for Code RAG."""

from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_EXCLUDE_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "node_modules",
        "dist",
        "build",
        "qdrant_data",
        ".repomedic_checkpoints",
    }
)


@dataclass(frozen=True)
class CodeChunk:
    """A semantically coherent AST unit (function, method, class, or module)."""

    chunk_id: str
    file_path: str
    symbol: str
    kind: str
    start_line: int
    end_line: int
    signature: str
    docstring: str
    source: str

    @property
    def embedding_text(self) -> str:
        """Rich text representation combining metadata, signature, docstring, and source."""
        parts = [
            f"file: {self.file_path}",
            f"kind: {self.kind}",
            f"symbol: {self.symbol}",
            f"signature: {self.signature}",
        ]
        if self.docstring:
            parts.append(f"docstring: {self.docstring}")
        parts.append(self.source)
        return "\n".join(parts)

    def to_dict(self) -> dict[str, object]:
        return {
            "chunk_id": self.chunk_id,
            "file_path": self.file_path,
            "symbol": self.symbol,
            "kind": self.kind,
            "start_line": self.start_line,
            "end_line": self.end_line,
            "signature": self.signature,
            "docstring": self.docstring,
            "source": self.source,
        }


def _make_chunk_id(file_path: str, symbol: str, start_line: int, end_line: int) -> str:
    raw = f"{file_path}::{symbol}::{start_line}-{end_line}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _node_start_line(node: ast.AST) -> int:
    """Return 1-indexed start line, including decorators when present."""
    decorators = getattr(node, "decorator_list", [])
    if decorators:
        return min(d.lineno for d in decorators)
    return int(getattr(node, "lineno", 1))


def _slice_lines(lines: list[str], start_line: int, end_line: int) -> str:
    return "\n".join(lines[start_line - 1 : end_line])


def _extract_signature(lines: list[str], node: ast.AST) -> str:
    lineno = int(getattr(node, "lineno", 1))
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1].strip()
    return ""


def _build_class_header(lines: list[str], node: ast.ClassDef) -> tuple[int, int, str]:
    """Build a compact class overview chunk up to the first method definition."""
    start_line = _node_start_line(node)
    end_line = int(getattr(node, "end_lineno", start_line))
    first_method_line: int | None = None
    for child in node.body:
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            first_method_line = _node_start_line(child)
            break
    if first_method_line is not None and first_method_line > start_line:
        header_end = first_method_line - 1
        return start_line, header_end, _slice_lines(lines, start_line, header_end)
    return start_line, end_line, _slice_lines(lines, start_line, end_line)


def chunk_python_source(source: str, file_path: str) -> list[CodeChunk]:
    """Parse Python ``source`` via ``ast`` into function, method, and class chunks.

    Falls back to a single ``module`` chunk if the file contains a syntax error or
    has no top-level function/class definitions.
    """
    normalized_path = file_path.replace("\\", "/")
    lines = source.splitlines()
    if not lines:
        return []

    try:
        tree = ast.parse(source, filename=normalized_path)
    except SyntaxError:
        return [
            CodeChunk(
                chunk_id=_make_chunk_id(normalized_path, "<module>", 1, len(lines)),
                file_path=normalized_path,
                symbol="<module>",
                kind="module",
                start_line=1,
                end_line=len(lines),
                signature=lines[0].strip(),
                docstring="",
                source=source.strip(),
            )
        ]

    chunks: list[CodeChunk] = []

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start_line = _node_start_line(node)
            end_line = int(getattr(node, "end_lineno", start_line))
            kind = "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function"
            chunks.append(
                CodeChunk(
                    chunk_id=_make_chunk_id(normalized_path, node.name, start_line, end_line),
                    file_path=normalized_path,
                    symbol=node.name,
                    kind=kind,
                    start_line=start_line,
                    end_line=end_line,
                    signature=_extract_signature(lines, node),
                    docstring=ast.get_docstring(node) or "",
                    source=_slice_lines(lines, start_line, end_line),
                )
            )
        elif isinstance(node, ast.ClassDef):
            methods = [
                child
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
            ]
            if methods:
                hdr_start, hdr_end, hdr_source = _build_class_header(lines, node)
                chunks.append(
                    CodeChunk(
                        chunk_id=_make_chunk_id(normalized_path, node.name, hdr_start, hdr_end),
                        file_path=normalized_path,
                        symbol=node.name,
                        kind="class",
                        start_line=hdr_start,
                        end_line=hdr_end,
                        signature=_extract_signature(lines, node),
                        docstring=ast.get_docstring(node) or "",
                        source=hdr_source,
                    )
                )
                for method in methods:
                    m_start = _node_start_line(method)
                    m_end = int(getattr(method, "end_lineno", m_start))
                    m_symbol = f"{node.name}.{method.name}"
                    m_kind = (
                        "async_method" if isinstance(method, ast.AsyncFunctionDef) else "method"
                    )
                    chunks.append(
                        CodeChunk(
                            chunk_id=_make_chunk_id(normalized_path, m_symbol, m_start, m_end),
                            file_path=normalized_path,
                            symbol=m_symbol,
                            kind=m_kind,
                            start_line=m_start,
                            end_line=m_end,
                            signature=_extract_signature(lines, method),
                            docstring=ast.get_docstring(method) or "",
                            source=_slice_lines(lines, m_start, m_end),
                        )
                    )
            else:
                start_line = _node_start_line(node)
                end_line = int(getattr(node, "end_lineno", start_line))
                chunks.append(
                    CodeChunk(
                        chunk_id=_make_chunk_id(normalized_path, node.name, start_line, end_line),
                        file_path=normalized_path,
                        symbol=node.name,
                        kind="class",
                        start_line=start_line,
                        end_line=end_line,
                        signature=_extract_signature(lines, node),
                        docstring=ast.get_docstring(node) or "",
                        source=_slice_lines(lines, start_line, end_line),
                    )
                )

    if not chunks:
        chunks.append(
            CodeChunk(
                chunk_id=_make_chunk_id(normalized_path, "<module>", 1, len(lines)),
                file_path=normalized_path,
                symbol="<module>",
                kind="module",
                start_line=1,
                end_line=len(lines),
                signature=lines[0].strip(),
                docstring=ast.get_docstring(tree) or "",
                source=source.strip(),
            )
        )

    return chunks


def chunk_repository(
    repo_path: str | Path,
    exclude_dirs: frozenset[str] | set[str] | None = None,
) -> list[CodeChunk]:
    """Recursively parse all ``.py`` files under ``repo_path`` into AST chunks."""
    root = Path(repo_path).resolve()
    if not root.exists():
        raise FileNotFoundError(f"Repository path does not exist: {root}")

    excluded = set(DEFAULT_EXCLUDE_DIRS) if exclude_dirs is None else set(exclude_dirs)
    all_chunks: list[CodeChunk] = []

    for py_file in sorted(root.rglob("*.py")):
        rel_parts = py_file.relative_to(root).parts
        if any(part in excluded for part in rel_parts[:-1]):
            continue
        try:
            source = py_file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            source = py_file.read_text(encoding="utf-8", errors="replace")
        rel_path = py_file.relative_to(root).as_posix()
        all_chunks.extend(chunk_python_source(source, rel_path))

    return all_chunks
