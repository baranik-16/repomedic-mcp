"""Unit and stdio integration tests for the sandboxed Pytest MCP server."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_server.sandbox import (
    PatchError,
    PathConfinementError,
    SandboxWorkspace,
    resolve_confined_path,
)

BENCHMARKS_ROOT = Path(__file__).resolve().parent.parent / "benchmarks" / "buggy_tasks"


def test_path_confinement_rejects_traversal_and_escape(tmp_path: Path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("top secret", encoding="utf-8")

    # Valid path inside workspace
    inside = resolve_confined_path(workspace, "sub/file.py")
    assert inside == (workspace / "sub" / "file.py").resolve()

    # Relative parent traversal
    with pytest.raises(PathConfinementError):
        resolve_confined_path(workspace, "../secret.txt")

    # Nested traversal
    with pytest.raises(PathConfinementError):
        resolve_confined_path(workspace, "a/b/../../../secret.txt")

    # Absolute escape
    with pytest.raises(PathConfinementError):
        resolve_confined_path(workspace, str(outside))


def test_sandbox_isolation_patch_validation_and_apply_to_target(tmp_path: Path):
    src = tmp_path / "repo"
    src.mkdir()
    (src / "math_ops.py").write_text(
        "def add(a, b):\n    return a - b\n\ndef dup():\n    x = 1\n    x = 1\n",
        encoding="utf-8",
    )
    (src / "test_math_ops.py").write_text(
        "from math_ops import add\n\ndef test_add():\n    assert add(2, 3) == 5\n",
        encoding="utf-8",
    )

    sandbox = SandboxWorkspace(src, protect_tests=True)
    try:
        # Initially fails pytest
        res_before = sandbox.run_pytest()
        assert res_before.passed is False
        assert res_before.exit_code == 1

        # Refuses editing test files
        with pytest.raises(PathConfinementError):
            sandbox.apply_patch("test_math_ops.py", "assert add(2, 3) == 5", "assert True")

        # Missing snippet rejected
        with pytest.raises(PatchError):
            sandbox.apply_patch("math_ops.py", "nonexistent_line", "replacement")

        # Ambiguous duplicate snippet rejected
        with pytest.raises(PatchError):
            sandbox.apply_patch("math_ops.py", "x = 1", "x = 2")

        # Unique snippet succeeds and produces unified diff
        diff = sandbox.apply_patch("math_ops.py", "return a - b", "return a + b")
        assert "-    return a - b" in diff
        assert "+    return a + b" in diff

        # Source repo MUST remain untouched before approval
        assert "return a - b" in (src / "math_ops.py").read_text(encoding="utf-8")

        # Sandbox now passes pytest
        res_after = sandbox.run_pytest()
        assert res_after.passed is True
        assert res_after.exit_code == 0

        # Diff against source matches
        full_diff = sandbox.diff_against_source()
        assert "a/math_ops.py" in full_diff

        # Simulate HITL approval -> write back to target
        changed = sandbox.apply_to_target()
        assert changed == ["math_ops.py"]
        assert "return a + b" in (src / "math_ops.py").read_text(encoding="utf-8")
    finally:
        sandbox.cleanup()


def test_run_pytest_enforces_strict_timeout(tmp_path: Path):
    repo = tmp_path / "slow_repo"
    repo.mkdir()
    (repo / "test_hang.py").write_text(
        "import time\n\ndef test_infinite():\n    time.sleep(10)\n",
        encoding="utf-8",
    )

    sandbox = SandboxWorkspace(repo, pytest_timeout=1)
    try:
        res = sandbox.run_pytest()
        assert res.passed is False
        assert res.timed_out is True
        assert res.exit_code == 124
        assert "TIMEOUT" in res.output
    finally:
        sandbox.cleanup()


async def test_mcp_stdio_server_all_five_tools_and_security():
    sandbox = SandboxWorkspace(BENCHMARKS_ROOT / "task_01_pagination", protect_tests=True)
    try:
        env = os.environ.copy()
        env["REPOMEDIC_EMBEDDER"] = "hash"
        server_params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "mcp_server.server", "--workspace", str(sandbox.root)],
            env=env,
        )

        with open(os.devnull, "w", encoding="utf-8") as devnull:
            async with (
                stdio_client(server_params, errlog=devnull) as (read, write),
                ClientSession(read, write) as session,
            ):
                await session.initialize()

                # 1. Verify all 5 tools are advertised
                tools_resp = await session.list_tools()
                tool_names = {t.name for t in tools_resp.tools}
                assert tool_names == {
                    "list_files",
                    "search_code",
                    "read_file",
                    "apply_patch",
                    "run_pytest",
                }

                # 2. list_files
                files_res = await session.call_tool("list_files", {"subdir": "."})
                files_data = json.loads(files_res.content[0].text)
                assert "paginator.py" in files_data["files"]
                assert "test_paginator.py" in files_data["files"]

                # 3. search_code (AST Code RAG)
                search_res = await session.call_tool(
                    "search_code",
                    {"query": "paginate total_pages offset slice", "top_k": 3},
                )
                search_data = json.loads(search_res.content[0].text)
                assert any(r["symbol"] == "paginate" for r in search_data["results"])

                # 4. read_file
                read_res = await session.call_tool(
                    "read_file",
                    {"path": "paginator.py", "start_line": 1, "end_line": 30},
                )
                assert "def paginate" in read_res.content[0].text

                # 5. Path traversal rejected via MCP error
                escape_res = await session.call_tool(
                    "read_file",
                    {"path": "../../pyproject.toml", "start_line": 1, "end_line": 5},
                )
                assert escape_res.isError is True

                # 6. run_pytest reports initial failure
                pytest_res = await session.call_tool("run_pytest", {"target": "."})
                pytest_data = json.loads(pytest_res.content[0].text)
                assert pytest_data["passed"] is False
                assert pytest_data["exit_code"] == 1

                # 7. apply_patch edits paginator.py and returns diff
                patch_res = await session.call_tool(
                    "apply_patch",
                    {
                        "path": "paginator.py",
                        "original_snippet": "if page_size < 0:",
                        "replacement_snippet": "if page_size < 1:",
                    },
                )
                patch_data = json.loads(patch_res.content[0].text)
                assert patch_data["status"] == "applied"
                assert "+    if page_size < 1:" in patch_data["diff"]
    finally:
        sandbox.cleanup()
