"""Custom FastMCP server exposing sandboxed codebase, Code RAG, and pytest tools.

Run via stdio transport:
    python -m mcp_server.server --workspace /path/to/sandbox
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from mcp_server.sandbox import SandboxWorkspace


def _build_embedder():
    from rag.code_index import FastEmbedder, HashEmbedder

    mode = os.environ.get("REPOMEDIC_EMBEDDER", "fastembed").strip().lower()
    if mode == "hash":
        return HashEmbedder()
    try:
        return FastEmbedder()
    except Exception:
        return HashEmbedder()


class RepoMedicMCPServer:
    """Encapsulates workspace state, Code RAG index, and FastMCP tool registrations."""

    def __init__(
        self,
        workspace_path: str | Path,
        pytest_timeout: int = 15,
        protect_tests: bool = True,
    ) -> None:
        self.workspace_path = Path(workspace_path).resolve()
        self.sandbox = SandboxWorkspace(
            source_repo=self.workspace_path,
            sandbox_dir=self.workspace_path,
            pytest_timeout=pytest_timeout,
            protect_tests=protect_tests,
        )
        self._index = None
        self._index_dirty = True
        self.mcp = FastMCP("repomedic-pytest-mcp")
        self._register_tools()

    def _ensure_index(self):
        from rag.code_index import CodeIndex

        if self._index is None:
            self._index = CodeIndex(embedder=_build_embedder())
        if self._index_dirty:
            self._index.index_repository(self.workspace_path)
            self._index_dirty = False
        return self._index

    def _register_tools(self) -> None:
        @self.mcp.tool()
        def list_files(subdir: str = ".") -> str:
            """List all source and test files inside the sandboxed workspace."""
            files = self.sandbox.list_files(subdir=subdir)
            return json.dumps({"subdir": subdir, "files": files}, indent=2)

        @self.mcp.tool()
        def search_code(query: str, top_k: int = 5) -> str:
            """Search the workspace using AST-aware Qdrant + FastEmbed Code RAG.

            Returns the top matching functions, methods, or classes with exact line spans.
            """
            index = self._ensure_index()
            hits = index.search(query=query, top_k=max(1, min(int(top_k), 20)))
            payload = [
                {
                    "file_path": h.chunk.file_path,
                    "symbol": h.chunk.symbol,
                    "kind": h.chunk.kind,
                    "start_line": h.chunk.start_line,
                    "end_line": h.chunk.end_line,
                    "score": round(h.score, 4),
                    "signature": h.chunk.signature,
                    "source": h.chunk.source,
                }
                for h in hits
            ]
            return json.dumps({"query": query, "results": payload}, indent=2)

        @self.mcp.tool()
        def read_file(path: str, start_line: int = 1, end_line: int = 200) -> str:
            """Safely read a line range from a file inside the sandboxed workspace."""
            return self.sandbox.read_file(path=path, start_line=start_line, end_line=end_line)

        @self.mcp.tool()
        def apply_patch(
            path: str,
            original_snippet: str,
            replacement_snippet: str,
        ) -> str:
            """Apply a unique snippet replacement to a source file and return a unified diff."""
            diff = self.sandbox.apply_patch(
                path=path,
                original_snippet=original_snippet,
                replacement_snippet=replacement_snippet,
            )
            self._index_dirty = True
            return json.dumps(
                {
                    "status": "applied",
                    "path": path,
                    "diff": diff,
                },
                indent=2,
            )

        @self.mcp.tool()
        def run_pytest(target: str = ".") -> str:
            """Execute pytest inside the sandboxed workspace with a strict timeout."""
            result = self.sandbox.run_pytest(target=target)
            return json.dumps(result.to_dict(), indent=2)

    def run_stdio(self) -> None:
        # Warm and index before entering the stdio JSON-RPC event loop so heavy
        # imports (qdrant_client / onnxruntime) never contend with stdio pipes.
        self._ensure_index()
        self.mcp.run(transport="stdio")


def create_server(
    workspace_path: str | Path,
    pytest_timeout: int = 15,
    protect_tests: bool = True,
) -> RepoMedicMCPServer:
    return RepoMedicMCPServer(
        workspace_path=workspace_path,
        pytest_timeout=pytest_timeout,
        protect_tests=protect_tests,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="RepoMedic Sandboxed Pytest MCP Server")
    parser.add_argument(
        "--workspace",
        default=os.environ.get("REPOMEDIC_WORKSPACE", "."),
        help="Active sandboxed workspace directory.",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=int(os.environ.get("REPOMEDIC_PYTEST_TIMEOUT", "15")),
        help="Strict pytest execution timeout in seconds.",
    )
    parser.add_argument(
        "--allow-test-edits",
        action="store_true",
        help="Allow apply_patch to edit test_*.py files (disabled by default).",
    )
    args = parser.parse_args()

    server = create_server(
        workspace_path=args.workspace,
        pytest_timeout=args.timeout,
        protect_tests=not args.allow_test_edits,
    )
    server.run_stdio()


if __name__ == "__main__":
    main()
