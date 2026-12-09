"""Unit and MCP integration tests for the cyclic LangGraph RepoMedic agent."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from agent.graph import get_thread_state, resume_repomedic, run_repomedic
from agent.state import BugDiagnosis, CodePatch, PatchEdit, ReflectionAnalysis


class _FakeRawMessage:
    def __init__(self, inp: int = 120, out: int = 45) -> None:
        self.usage_metadata = {
            "input_tokens": inp,
            "output_tokens": out,
            "total_tokens": inp + out,
        }


class _ScriptedStructuredRunner:
    def __init__(self, responses: list[Any]) -> None:
        self._responses = responses

    async def ainvoke(self, _messages: Any) -> dict[str, Any]:
        if not self._responses:
            raise AssertionError("FakeStructuredLLM ran out of scripted responses")
        item = self._responses.pop(0)
        return {"parsed": item, "raw": _FakeRawMessage(), "parsing_error": None}


class FakeStructuredLLM:
    """Offline mock LLM supporting `.with_structured_output(schema, include_raw=True)`."""

    def __init__(
        self,
        patches: list[CodePatch],
        reflections: list[ReflectionAnalysis] | None = None,
    ) -> None:
        self._patches = list(patches)
        self._reflections = list(reflections or [])

    def with_structured_output(self, schema: type, include_raw: bool = True) -> Any:
        if schema is CodePatch:
            return _ScriptedStructuredRunner(self._patches)
        if schema is ReflectionAnalysis:
            return _ScriptedStructuredRunner(self._reflections)
        raise ValueError(f"Unexpected schema: {schema}")


def _make_two_bug_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "mini_calc"
    repo.mkdir()
    (repo / "ISSUE.md").write_text(
        "Fix add() and multiply() in calc.py so both operations return exact sums/products.",
        encoding="utf-8",
    )
    (repo / "calc.py").write_text(
        "def add(a: int, b: int) -> int:\n"
        "    return a - b\n\n"
        "def multiply(a: int, b: int) -> int:\n"
        "    return a + b\n",
        encoding="utf-8",
    )
    (repo / "test_calc.py").write_text(
        "from calc import add, multiply\n\n"
        "def test_add():\n"
        "    assert add(2, 3) == 5\n\n"
        "def test_multiply():\n"
        "    assert multiply(3, 4) == 12\n",
        encoding="utf-8",
    )
    return repo


async def test_cyclic_retry_then_hitl_pause_and_approve(tmp_path: Path):
    repo = _make_two_bug_repo(tmp_path)
    db_path = tmp_path / "hitl.db"

    # Attempt 1 fixes only add() -> test_multiply still fails.
    # Reflection analyzes traceback -> Attempt 2 fixes both add() and multiply().
    fake_llm = FakeStructuredLLM(
        patches=[
            CodePatch(
                diagnosis=BugDiagnosis(
                    root_cause="add subtracts instead of adding",
                    affected_files=["calc.py"],
                    fix_strategy="Change a - b to a + b",
                ),
                edits=[
                    PatchEdit(
                        path="calc.py",
                        original_snippet="def add(a: int, b: int) -> int:\n    return a - b",
                        replacement_snippet="def add(a: int, b: int) -> int:\n    return a + b",
                    )
                ],
            ),
            CodePatch(
                diagnosis=BugDiagnosis(
                    root_cause="Both add and multiply use wrong operators",
                    affected_files=["calc.py"],
                    fix_strategy="Fix add to a + b and multiply to a * b",
                ),
                edits=[
                    PatchEdit(
                        path="calc.py",
                        original_snippet=(
                            "def add(a: int, b: int) -> int:\n"
                            "    return a - b\n\n"
                            "def multiply(a: int, b: int) -> int:\n"
                            "    return a + b"
                        ),
                        replacement_snippet=(
                            "def add(a: int, b: int) -> int:\n"
                            "    return a + b\n\n"
                            "def multiply(a: int, b: int) -> int:\n"
                            "    return a * b"
                        ),
                    )
                ],
            ),
        ],
        reflections=[
            ReflectionAnalysis(
                why_previous_failed="test_multiply failed because multiply() returned a + b (7) instead of a * b (12).",
                remaining_bugs=["multiply returns sum instead of product"],
                next_plan="Fix both add() and multiply() cleanly from the reset sandbox.",
            )
        ],
    )

    seen_nodes: list[str] = []
    res = await run_repomedic(
        repo,
        max_attempts=3,
        auto_approve=False,
        write_back_on_approve=True,
        checkpoint_db=db_path,
        llm=fake_llm,
        use_mcp=False,
        on_node_update=lambda node, _: seen_nodes.append(node),
    )

    assert res.status == "AWAITING_APPROVAL"
    assert res.interrupt_payload is not None
    assert "return a * b" in res.interrupt_payload["diff"]
    assert res.state["attempt"] == 2
    assert len(res.state["attempt_history"]) == 2
    assert res.state["attempt_history"][0]["pytest_passed"] is False
    assert res.state["attempt_history"][1]["pytest_passed"] is True
    assert "reflect_and_retry" in seen_nodes
    assert res.state["token_usage"]["total_tokens"] > 0

    # Source repo MUST remain untouched while paused for human review
    assert "return a - b" in (repo / "calc.py").read_text(encoding="utf-8")

    # Verify durable checkpoint exists in SQLite
    persisted = await get_thread_state(res.thread_id, checkpoint_db=db_path)
    assert persisted["interrupts"]

    # Resume from durable SQLite checkpoint with human approval
    resumed = await resume_repomedic(res.thread_id, "approve", checkpoint_db=db_path)
    assert resumed.status == "RESOLVED"
    assert resumed.state["applied_files"] == ["calc.py"]

    # Target repo should now genuinely pass pytest!
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0


async def test_hitl_reject_discards_sandbox_changes(tmp_path: Path):
    repo = _make_two_bug_repo(tmp_path)
    db_path = tmp_path / "reject.db"
    original_code = (repo / "calc.py").read_text(encoding="utf-8")

    fake_llm = FakeStructuredLLM(
        patches=[
            CodePatch(
                diagnosis=BugDiagnosis(
                    root_cause="Wrong arithmetic operators",
                    affected_files=["calc.py"],
                    fix_strategy="Fix both functions",
                ),
                edits=[
                    PatchEdit(
                        path="calc.py",
                        original_snippet=original_code.strip(),
                        replacement_snippet=(
                            "def add(a: int, b: int) -> int:\n"
                            "    return a + b\n\n"
                            "def multiply(a: int, b: int) -> int:\n"
                            "    return a * b"
                        ),
                    )
                ],
            )
        ]
    )

    paused = await run_repomedic(
        repo,
        auto_approve=False,
        checkpoint_db=db_path,
        llm=fake_llm,
        use_mcp=False,
    )
    assert paused.status == "AWAITING_APPROVAL"

    rejected = await resume_repomedic(paused.thread_id, "reject", checkpoint_db=db_path)
    assert rejected.status == "REJECTED"
    assert (repo / "calc.py").read_text(encoding="utf-8") == original_code


async def test_escalate_failure_after_max_attempts(tmp_path: Path):
    repo = _make_two_bug_repo(tmp_path)
    db_path = tmp_path / "fail.db"

    bad_patch = CodePatch(
        diagnosis=BugDiagnosis(
            root_cause="Bad guess",
            affected_files=["calc.py"],
            fix_strategy="Broken edit",
        ),
        edits=[
            PatchEdit(
                path="calc.py",
                original_snippet="return a - b",
                replacement_snippet="return a - b - 1",
            )
        ],
    )
    reflection = ReflectionAnalysis(
        why_previous_failed="Still failing both tests",
        remaining_bugs=["add", "multiply"],
        next_plan="Try again",
    )

    fake_llm = FakeStructuredLLM(
        patches=[bad_patch, bad_patch, bad_patch],
        reflections=[reflection, reflection],
    )

    result = await run_repomedic(
        repo,
        max_attempts=3,
        auto_approve=True,
        checkpoint_db=db_path,
        llm=fake_llm,
        use_mcp=False,
    )

    assert result.status == "FAILED"
    assert result.state["attempt"] == 3
    assert len(result.state["attempt_history"]) == 3
    assert "Failure Report" in result.state["failure_report"]
    assert "Attempt 3" in result.state["failure_report"]


async def test_end_to_end_with_real_mcp_stdio_and_auto_approve(tmp_path: Path):
    repo = _make_two_bug_repo(tmp_path)
    db_path = tmp_path / "mcp_e2e.db"
    original_code = (repo / "calc.py").read_text(encoding="utf-8")

    fake_llm = FakeStructuredLLM(
        patches=[
            CodePatch(
                diagnosis=BugDiagnosis(
                    root_cause="Wrong operators in add and multiply",
                    affected_files=["calc.py"],
                    fix_strategy="Use + for add and * for multiply",
                ),
                edits=[
                    PatchEdit(
                        path="calc.py",
                        original_snippet=original_code.strip(),
                        replacement_snippet=(
                            "def add(a: int, b: int) -> int:\n"
                            "    return a + b\n\n"
                            "def multiply(a: int, b: int) -> int:\n"
                            "    return a * b"
                        ),
                    )
                ],
            )
        ]
    )

    result = await run_repomedic(
        repo,
        max_attempts=3,
        auto_approve=True,
        write_back_on_approve=False,
        checkpoint_db=db_path,
        llm=fake_llm,
        use_mcp=True,
        embedder_mode="hash",
    )

    assert result.status == "RESOLVED"
    assert result.state["tests_passed"] is True
    assert result.state["attempt"] == 1
    # Dry-run / eval mode MUST NOT mutate the source repo
    assert (repo / "calc.py").read_text(encoding="utf-8") == original_code
