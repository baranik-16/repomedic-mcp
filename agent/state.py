"""Typed LangGraph state and Pydantic structured output schemas for RepoMedic."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field


class BugDiagnosis(BaseModel):
    """Structured root-cause diagnosis produced before patching."""

    root_cause: str = Field(
        description="Concise technical explanation of the root cause(s) behind the bug."
    )
    affected_files: list[str] = Field(
        description="Relative file paths inside the repository that need changes."
    )
    fix_strategy: str = Field(
        description="Clear step-by-step plan describing how the patch resolves all edge cases."
    )


class PatchEdit(BaseModel):
    """A single unique snippet replacement inside one source file."""

    path: str = Field(
        description="Relative POSIX path to the source file (must NOT be a test_*.py file)."
    )
    original_snippet: str = Field(
        description="Exact verbatim substring from the current file that appears uniquely once."
    )
    replacement_snippet: str = Field(
        description="Corrected replacement code preserving indentation and syntax."
    )


class CodePatch(BaseModel):
    """Structured LLM output combining diagnosis and one or more code edits."""

    diagnosis: BugDiagnosis
    edits: list[PatchEdit] = Field(
        min_length=1,
        description="Ordered list of targeted snippet replacements to apply.",
    )


class ReflectionAnalysis(BaseModel):
    """Structured reflection analyzing why a previous patch attempt failed pytest."""

    why_previous_failed: str = Field(
        description="Direct explanation of what went wrong in the previous attempt based on the traceback or patch error."
    )
    remaining_bugs: list[str] = Field(
        description="Specific edge cases or failing assertions still unresolved."
    )
    next_plan: str = Field(
        description="Concrete adjustments to make on the next patch attempt."
    )


class AgentState(TypedDict, total=False):
    """Durable state carried across every node in the cyclic RepoMedic StateGraph."""

    repo_path: str
    sandbox_path: str
    issue_description: str
    workspace_files: list[str]
    retrieved_chunks: list[dict[str, Any]]
    file_contexts: dict[str, str]

    current_diagnosis: str
    current_diff: str
    patch_error: str

    pytest_output: str
    pytest_exit_code: int
    tests_passed: bool

    attempt: int
    max_attempts: int
    attempt_history: list[dict[str, Any]]
    reflection_notes: str

    auto_approve: bool
    write_back_on_approve: bool
    human_decision: Literal["approve", "reject", ""]
    final_status: Literal["PENDING", "AWAITING_APPROVAL", "RESOLVED", "REJECTED", "FAILED"]
    failure_report: str
    applied_files: list[str]

    trace_events: list[dict[str, Any]]
    token_usage: dict[str, int]
