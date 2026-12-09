"""Concise, grounded system and reflection prompts for RepoMedic."""

from __future__ import annotations

from typing import Any

PATCH_SYSTEM_PROMPT = """You are RepoMedic, a staff-level Python debugging engineer.
Your job is to fix bugs cleanly in the target repository based on the issue report, retrieved AST code chunks, source file contents, and (on retries) real pytest tracebacks.

Strict rules:
1. NEVER edit test files (`test_*.py` or `*_test.py`). Fix only the production implementation files.
2. Every `original_snippet` MUST be copied verbatim from the provided source file (exact indentation, blank lines, and characters) and must appear uniquely once in that file.
3. Make minimal, idiomatic, bug-free fixes that satisfy every requirement in docstrings and the issue report — think carefully about boundary conditions, types, and edge cases.
4. Keep your diagnosis concise and return valid structured output matching the CodePatch schema.
"""

REFLECTION_SYSTEM_PROMPT = """You are RepoMedic's traceback reflection module.
You analyze a failed patch attempt and its real pytest traceback (or patch application error) to pinpoint exactly what edge case or mistake caused the failure.

Be surgical and concrete:
- Identify the exact failing test(s) and assertion mismatch from the traceback.
- Explain why the previous patch did not satisfy those assertions.
- Specify the exact code change needed on the next attempt.
"""


def _strip_line_numbers(numbered_content: str) -> str:
    """Return raw file lines alongside numbered context for unambiguous copying."""
    lines = numbered_content.splitlines()
    if lines and lines[0].startswith("# File:"):
        lines = lines[1:]
    raw: list[str] = []
    for line in lines:
        if " | " in line:
            _, rest = line.split(" | ", 1)
            raw.append(rest)
        else:
            raw.append(line)
    return "\n".join(raw)


def build_patch_user_prompt(
    issue_description: str,
    retrieved_chunks: list[dict[str, Any]],
    file_contexts: dict[str, str],
    attempt: int,
    max_attempts: int,
    attempt_history: list[dict[str, Any]],
    reflection_notes: str = "",
) -> str:
    """Build the grounded prompt for ``generate_patch``."""
    sections: list[str] = [
        f"## Attempt {attempt} of {max_attempts}",
        f"## Issue Report\n{issue_description.strip()}",
    ]

    if retrieved_chunks:
        rag_lines = []
        for hit in retrieved_chunks[:6]:
            rag_lines.append(
                f"- `{hit.get('file_path')}` :: `{hit.get('symbol')}` "
                f"(lines {hit.get('start_line')}-{hit.get('end_line')}, score={hit.get('score')})"
            )
        sections.append("## AST Code RAG Top Matches\n" + "\n".join(rag_lines))

    if file_contexts:
        file_blocks = []
        for rel_path, content in file_contexts.items():
            raw_source = _strip_line_numbers(content)
            file_blocks.append(f"### File: `{rel_path}`\n```python\n{raw_source}\n```")
        sections.append(
            "## Current Source Files (copy `original_snippet` verbatim from below)\n"
            + "\n\n".join(file_blocks)
        )

    if attempt_history:
        last = attempt_history[-1]
        history_block = [
            f"### Previous Attempt #{last.get('attempt')} Failed",
        ]
        if last.get("patch_error"):
            history_block.append(f"**Patch Error:**\n{last['patch_error']}")
        if last.get("diff"):
            history_block.append(f"**Previous Diff (reverted cleanly before this attempt):**\n```diff\n{last['diff']}\n```")
        if last.get("pytest_output"):
            history_block.append(f"**Pytest Output & Traceback:**\n```\n{last['pytest_output']}\n```")
        if reflection_notes:
            history_block.append(f"**Reflection & Next Plan:**\n{reflection_notes}")
        sections.append("\n\n".join(history_block))

    sections.append(
        "Produce a `CodePatch` targeting the exact current source file(s) shown above."
    )
    return "\n\n".join(sections)


def build_reflection_user_prompt(
    issue_description: str,
    attempt: int,
    diff: str,
    patch_error: str,
    pytest_output: str,
) -> str:
    """Build the prompt for ``reflect_and_retry``."""
    parts = [
        f"## Issue Report\n{issue_description.strip()}",
        f"## Failed Attempt #{attempt}",
    ]
    if patch_error:
        parts.append(f"### Patch Application Error\n{patch_error}")
    if diff:
        parts.append(f"### Applied Diff\n```diff\n{diff}\n```")
    if pytest_output:
        parts.append(f"### Pytest Traceback\n```\n{pytest_output}\n```")
    parts.append(
        "Analyze why this attempt failed and provide a concrete ReflectionAnalysis for the next attempt."
    )
    return "\n\n".join(parts)
