"""Cyclic LangGraph v1.0 debugging agent connected to the custom Pytest MCP server."""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel

from agent.prompts import (
    PATCH_SYSTEM_PROMPT,
    REFLECTION_SYSTEM_PROMPT,
    build_patch_user_prompt,
    build_reflection_user_prompt,
)
from agent.state import AgentState, CodePatch, ReflectionAnalysis
from mcp_server.sandbox import SandboxWorkspace
from rag.code_index import CodeIndex, HashEmbedder

DEFAULT_CHECKPOINT_DB = ".repomedic_checkpoints/checkpoints.db"


def create_llm(
    provider: str | None = None,
    model: str | None = None,
    temperature: float = 0.0,
) -> Any:
    """Create a model-agnostic LangChain v1.0 chat model (Gemini primary, Ollama fallback)."""
    load_dotenv()
    selected_provider = (provider or os.environ.get("LLM_PROVIDER", "gemini")).strip().lower()

    if selected_provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        api_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not api_key or api_key == "your_gemini_api_key_here":
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Add a valid key to .env or switch LLM_PROVIDER=ollama."
            )
        selected_model = model or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        return ChatGoogleGenerativeAI(
            model=selected_model,
            google_api_key=api_key,
            temperature=temperature,
        )

    if selected_provider == "ollama":
        from langchain_ollama import ChatOllama

        selected_model = model or os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
        base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
        return ChatOllama(
            model=selected_model,
            base_url=base_url,
            temperature=temperature,
        )

    raise ValueError(f"Unsupported LLM_PROVIDER: {selected_provider!r}. Use 'gemini' or 'ollama'.")


def _extract_tool_text(raw_output: Any) -> str:
    """Normalize langchain-mcp-adapters tool outputs (str or content block list) to str."""
    if isinstance(raw_output, str):
        return raw_output
    if isinstance(raw_output, list):
        parts: list[str] = []
        for item in raw_output:
            if isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
            else:
                parts.append(str(item))
        return "\n".join(parts)
    return str(raw_output)


class MCPToolBridge:
    """Persistent stdio MCP client powered by ``langchain-mcp-adapters``."""

    def __init__(self, tools_by_name: dict[str, Any]) -> None:
        self._tools = tools_by_name

    @property
    def tool_names(self) -> list[str]:
        return sorted(self._tools.keys())

    async def call(self, name: str, args: dict[str, Any] | None = None) -> str:
        if name not in self._tools:
            raise KeyError(f"MCP tool '{name}' not found. Available: {self.tool_names}")
        raw = await self._tools[name].ainvoke(args or {})
        return _extract_tool_text(raw)


@asynccontextmanager
async def open_mcp_bridge(
    workspace_path: str | Path,
    pytest_timeout: int = 15,
    embedder_mode: str | None = None,
):
    """Spawn our custom FastMCP stdio server and expose its tools via langchain-mcp-adapters."""
    env = os.environ.copy()
    if embedder_mode is not None:
        env["REPOMEDIC_EMBEDDER"] = embedder_mode

    client = MultiServerMCPClient(
        {
            "repomedic": {
                "transport": "stdio",
                "command": sys.executable,
                "args": [
                    "-u",
                    "-m",
                    "mcp_server.server",
                    "--workspace",
                    str(Path(workspace_path).resolve()),
                    "--timeout",
                    str(pytest_timeout),
                ],
                "env": env,
            }
        }
    )
    async with client.session("repomedic") as session:
        tools = await load_mcp_tools(session)
        tools_by_name = {t.name: t for t in tools}
        yield MCPToolBridge(tools_by_name)


class DirectSandboxToolBridge:
    """In-process tool bridge matching the MCP tool contract (for fast offline unit tests)."""

    def __init__(self, sandbox: SandboxWorkspace) -> None:
        self.sandbox = sandbox
        self._index = CodeIndex(embedder=HashEmbedder())
        self._index_dirty = True

    def _ensure_index(self) -> CodeIndex:
        if self._index_dirty:
            self._index.index_repository(self.sandbox.root)
            self._index_dirty = False
        return self._index

    async def call(self, name: str, args: dict[str, Any] | None = None) -> str:
        params = args or {}
        if name == "list_files":
            subdir = params.get("subdir", ".")
            return json.dumps({"subdir": subdir, "files": self.sandbox.list_files(subdir)})
        if name == "search_code":
            query = params["query"]
            top_k = int(params.get("top_k", 5))
            hits = self._ensure_index().search(query, top_k=top_k)
            return json.dumps(
                {
                    "query": query,
                    "results": [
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
                    ],
                }
            )
        if name == "read_file":
            return self.sandbox.read_file(
                path=params["path"],
                start_line=int(params.get("start_line", 1)),
                end_line=int(params.get("end_line", 200)),
            )
        if name == "apply_patch":
            diff = self.sandbox.apply_patch(
                path=params["path"],
                original_snippet=params["original_snippet"],
                replacement_snippet=params["replacement_snippet"],
            )
            self._index_dirty = True
            return json.dumps({"status": "applied", "path": params["path"], "diff": diff})
        if name == "run_pytest":
            result = self.sandbox.run_pytest(target=params.get("target", "."))
            return json.dumps(result.to_dict())
        raise KeyError(f"Unknown tool: {name}")


def _merge_token_usage(
    existing: dict[str, int] | None,
    raw_message: Any,
) -> dict[str, int]:
    totals = {
        "input_tokens": int((existing or {}).get("input_tokens", 0)),
        "output_tokens": int((existing or {}).get("output_tokens", 0)),
        "total_tokens": int((existing or {}).get("total_tokens", 0)),
    }
    meta = getattr(raw_message, "usage_metadata", None)
    if isinstance(meta, dict):
        totals["input_tokens"] += int(meta.get("input_tokens", 0) or 0)
        totals["output_tokens"] += int(meta.get("output_tokens", 0) or 0)
        totals["total_tokens"] += int(meta.get("total_tokens", 0) or 0)
    return totals


async def _invoke_structured(
    llm: Any,
    schema: type[BaseModel],
    system_prompt: str,
    user_prompt: str,
) -> tuple[Any, Any]:
    """Invoke ``llm`` with structured Pydantic output and return ``(parsed, raw_msg)``."""
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_prompt),
    ]
    structured = llm.with_structured_output(schema, include_raw=True)
    result = await structured.ainvoke(messages)
    if isinstance(result, dict) and "parsed" in result:
        parsed = result["parsed"]
        raw = result.get("raw")
        if parsed is None:
            raise ValueError(f"Structured output parsing failed: {result.get('parsing_error')}")
        return parsed, raw
    return result, None


def _is_test_file(rel_path: str) -> bool:
    name = Path(rel_path).name
    return name.startswith("test_") or name.endswith("_test.py")


def _append_trace(
    state: AgentState,
    node: str,
    summary: str,
    details: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    events = list(state.get("trace_events") or [])
    events.append(
        {
            "timestamp": round(time.time(), 3),
            "node": node,
            "attempt": state.get("attempt", 1),
            "summary": summary,
            "details": details or {},
        }
    )
    return events


def build_repomedic_graph(
    llm: Any | None = None,
    tool_bridge: Any | None = None,
    checkpointer: Any | None = None,
):
    """Build and compile the cyclic RepoMedic LangGraph v1.0 ``StateGraph``.

    Topology:
        START -> locate_bug -> generate_patch -> run_tests
                                     ^               |
                                     |      [route_after_tests]
                                     |      |-- passed ------> human_approval -> finalize -> END
                                     |      |-- retry -------> reflect_and_retry -+
                                     +--------------------------------------------+
                                            |-- exhausted ---> escalate_failure -> END
    """

    def _require_bridge() -> Any:
        if tool_bridge is None:
            raise RuntimeError("MCP tool_bridge is required to execute debugging nodes.")
        return tool_bridge

    def _require_llm() -> Any:
        if llm is None:
            raise RuntimeError("LLM instance is required to execute reasoning nodes.")
        return llm

    async def locate_bug(state: AgentState) -> dict[str, Any]:
        bridge = _require_bridge()

        files_payload = json.loads(await bridge.call("list_files", {"subdir": "."}))
        workspace_files: list[str] = files_payload.get("files", [])

        issue_desc = (state.get("issue_description") or "").strip()
        if not issue_desc and "ISSUE.md" in workspace_files:
            raw_issue = await bridge.call(
                "read_file", {"path": "ISSUE.md", "start_line": 1, "end_line": 200}
            )
            # Strip numbered prefix lines
            issue_lines = [
                line.split(" | ", 1)[1] if " | " in line else line
                for line in raw_issue.splitlines()[1:]
            ]
            issue_desc = "\n".join(issue_lines).strip()
        if not issue_desc:
            issue_desc = "Fix all failing unit tests in this repository without modifying test files."

        rag_payload = json.loads(
            await bridge.call("search_code", {"query": issue_desc, "top_k": 8})
        )
        all_hits = rag_payload.get("results", [])
        source_hits = [h for h in all_hits if not _is_test_file(str(h.get("file_path", "")))]

        # Prioritize files returned by AST Code RAG, plus any non-test .py files in small repos
        candidate_files: list[str] = []
        for hit in source_hits:
            fp = str(hit.get("file_path", ""))
            if fp and fp not in candidate_files:
                candidate_files.append(fp)
        for fp in workspace_files:
            if fp.endswith(".py") and not _is_test_file(fp) and fp not in candidate_files:
                candidate_files.append(fp)

        file_contexts: dict[str, str] = {}
        for rel_path in candidate_files[:4]:
            file_contexts[rel_path] = await bridge.call(
                "read_file", {"path": rel_path, "start_line": 1, "end_line": 300}
            )

        trace = _append_trace(
            state,
            node="locate_bug",
            summary=f"Indexed repo via AST Code RAG ({len(source_hits)} hits, {len(file_contexts)} source files loaded)",
            details={
                "top_hits": [
                    f"{h.get('file_path')}:{h.get('symbol')}" for h in source_hits[:4]
                ],
                "files_loaded": list(file_contexts.keys()),
            },
        )
        return {
            "issue_description": issue_desc,
            "workspace_files": workspace_files,
            "retrieved_chunks": source_hits[:6],
            "file_contexts": file_contexts,
            "attempt": state.get("attempt", 1) or 1,
            "max_attempts": state.get("max_attempts", 3) or 3,
            "attempt_history": list(state.get("attempt_history") or []),
            "final_status": "PENDING",
            "trace_events": trace,
        }

    async def generate_patch(state: AgentState) -> dict[str, Any]:
        bridge = _require_bridge()
        model = _require_llm()
        attempt = int(state.get("attempt", 1))
        max_attempts = int(state.get("max_attempts", 3))

        user_prompt = build_patch_user_prompt(
            issue_description=state.get("issue_description", ""),
            retrieved_chunks=state.get("retrieved_chunks", []),
            file_contexts=state.get("file_contexts", {}),
            attempt=attempt,
            max_attempts=max_attempts,
            attempt_history=state.get("attempt_history", []),
            reflection_notes=state.get("reflection_notes", ""),
        )

        patch_obj, raw_msg = await _invoke_structured(
            model, CodePatch, PATCH_SYSTEM_PROMPT, user_prompt
        )
        token_usage = _merge_token_usage(state.get("token_usage"), raw_msg)

        diagnosis_text = (
            f"Root cause: {patch_obj.diagnosis.root_cause}\n"
            f"Strategy: {patch_obj.diagnosis.fix_strategy}"
        )

        patch_errors: list[str] = []
        applied_diffs: list[str] = []

        for edit in patch_obj.edits:
            try:
                raw_res = await bridge.call(
                    "apply_patch",
                    {
                        "path": edit.path,
                        "original_snippet": edit.original_snippet,
                        "replacement_snippet": edit.replacement_snippet,
                    },
                )
                try:
                    parsed = json.loads(raw_res)
                    if parsed.get("status") == "applied":
                        applied_diffs.append(parsed.get("diff", ""))
                    else:
                        patch_errors.append(f"{edit.path}: {raw_res}")
                except json.JSONDecodeError:
                    # MCP returned an error string (handle_tool_errors=True)
                    patch_errors.append(f"{edit.path}: {raw_res}")
            except Exception as exc:
                patch_errors.append(f"{edit.path}: {exc}")

        sandbox = SandboxWorkspace(
            source_repo=state["repo_path"],
            sandbox_dir=state["sandbox_path"],
        )
        cumulative_diff = sandbox.diff_against_source() or "\n".join(applied_diffs)
        patch_error_str = "\n".join(patch_errors)

        trace = _append_trace(
            state,
            node="generate_patch",
            summary=(
                f"Attempt {attempt}: applied {len(applied_diffs)} edit(s)"
                + (f" with {len(patch_errors)} error(s)" if patch_errors else "")
            ),
            details={
                "root_cause": patch_obj.diagnosis.root_cause,
                "edited_files": [e.path for e in patch_obj.edits],
                "patch_error": patch_error_str,
            },
        )
        return {
            "current_diagnosis": diagnosis_text,
            "current_diff": cumulative_diff,
            "patch_error": patch_error_str,
            "token_usage": token_usage,
            "trace_events": trace,
        }

    async def run_tests(state: AgentState) -> dict[str, Any]:
        bridge = _require_bridge()
        raw_res = await bridge.call("run_pytest", {"target": "."})
        pytest_data = json.loads(raw_res)

        passed = bool(pytest_data.get("passed", False)) and not state.get("patch_error")
        exit_code = int(pytest_data.get("exit_code", 1))
        output = str(pytest_data.get("output", ""))
        attempt = int(state.get("attempt", 1))

        history = list(state.get("attempt_history") or [])
        history.append(
            {
                "attempt": attempt,
                "diagnosis": state.get("current_diagnosis", ""),
                "diff": state.get("current_diff", ""),
                "patch_error": state.get("patch_error", ""),
                "pytest_passed": passed,
                "pytest_exit_code": exit_code,
                "pytest_output": output,
            }
        )

        trace = _append_trace(
            state,
            node="run_tests",
            summary=f"Attempt {attempt}: pytest {'PASSED' if passed else 'FAILED'} (exit={exit_code})",
            details={"passed": passed, "exit_code": exit_code},
        )
        return {
            "tests_passed": passed,
            "pytest_exit_code": exit_code,
            "pytest_output": output,
            "attempt_history": history,
            "trace_events": trace,
        }

    def route_after_tests(
        state: AgentState,
    ) -> Literal["human_approval", "reflect_and_retry", "escalate_failure"]:
        if state.get("tests_passed", False):
            return "human_approval"
        attempt = int(state.get("attempt", 1))
        max_attempts = int(state.get("max_attempts", 3))
        if attempt < max_attempts:
            return "reflect_and_retry"
        return "escalate_failure"

    async def reflect_and_retry(state: AgentState) -> dict[str, Any]:
        bridge = _require_bridge()
        model = _require_llm()
        attempt = int(state.get("attempt", 1))

        user_prompt = build_reflection_user_prompt(
            issue_description=state.get("issue_description", ""),
            attempt=attempt,
            diff=state.get("current_diff", ""),
            patch_error=state.get("patch_error", ""),
            pytest_output=state.get("pytest_output", ""),
        )
        reflection_obj, raw_msg = await _invoke_structured(
            model, ReflectionAnalysis, REFLECTION_SYSTEM_PROMPT, user_prompt
        )
        token_usage = _merge_token_usage(state.get("token_usage"), raw_msg)

        reflection_text = (
            f"Why attempt #{attempt} failed: {reflection_obj.why_previous_failed}\n"
            f"Remaining bugs: {', '.join(reflection_obj.remaining_bugs)}\n"
            f"Next plan: {reflection_obj.next_plan}"
        )

        # Reset sandbox cleanly to original source before the next attempt
        sandbox = SandboxWorkspace(
            source_repo=state["repo_path"],
            sandbox_dir=state["sandbox_path"],
        )
        sandbox.reset()

        # Re-read fresh source files via MCP so next attempt copies exact snippets
        refreshed_contexts: dict[str, str] = {}
        for rel_path in state.get("file_contexts", {}):
            refreshed_contexts[rel_path] = await bridge.call(
                "read_file", {"path": rel_path, "start_line": 1, "end_line": 300}
            )

        next_attempt = attempt + 1
        trace = _append_trace(
            state,
            node="reflect_and_retry",
            summary=f"Reflected on attempt {attempt} failure; reset sandbox for attempt {next_attempt}",
            details={
                "why_failed": reflection_obj.why_previous_failed,
                "next_plan": reflection_obj.next_plan,
            },
        )
        return {
            "attempt": next_attempt,
            "reflection_notes": reflection_text,
            "file_contexts": refreshed_contexts,
            "current_diff": "",
            "patch_error": "",
            "token_usage": token_usage,
            "trace_events": trace,
        }

    async def human_approval(state: AgentState) -> dict[str, Any]:
        if state.get("auto_approve", False):
            trace = _append_trace(
                state,
                node="human_approval",
                summary="Auto-approved patch (batch evaluation mode)",
                details={"decision": "approve", "auto_approve": True},
            )
            return {
                "human_decision": "approve",
                "trace_events": trace,
            }

        raw_decision = interrupt(
            {
                "action": "approve_patch",
                "repo_path": state["repo_path"],
                "sandbox_path": state["sandbox_path"],
                "attempt": state.get("attempt", 1),
                "diagnosis": state.get("current_diagnosis", ""),
                "diff": state.get("current_diff", ""),
                "pytest_output": state.get("pytest_output", ""),
            }
        )

        if isinstance(raw_decision, dict):
            val = str(raw_decision.get("decision", "")).strip().lower()
        elif isinstance(raw_decision, bool):
            val = "approve" if raw_decision else "reject"
        else:
            val = str(raw_decision).strip().lower()

        decision: Literal["approve", "reject"] = (
            "approve" if val in {"approve", "approved", "yes", "y", "true"} else "reject"
        )
        trace = _append_trace(
            state,
            node="human_approval",
            summary=f"Human reviewer selected: {decision.upper()}",
            details={"decision": decision},
        )
        return {
            "human_decision": decision,
            "trace_events": trace,
        }

    async def finalize(state: AgentState) -> dict[str, Any]:
        decision = state.get("human_decision", "reject")
        write_back = state.get("write_back_on_approve", True)
        applied_files: list[str] = []

        if decision == "approve":
            if write_back:
                sandbox = SandboxWorkspace(
                    source_repo=state["repo_path"],
                    sandbox_dir=state["sandbox_path"],
                )
                applied_files = sandbox.apply_to_target(state["repo_path"])
            final_status: Literal["RESOLVED", "REJECTED"] = "RESOLVED"
            summary = (
                f"Patch approved and applied to {len(applied_files)} file(s)"
                if write_back
                else "Patch verified and approved (dry-run / eval mode; source repo preserved)"
            )
        else:
            final_status = "REJECTED"
            summary = "Patch rejected by human reviewer; sandbox changes discarded"

        trace = _append_trace(
            state,
            node="finalize",
            summary=summary,
            details={"final_status": final_status, "applied_files": applied_files},
        )
        return {
            "final_status": final_status,
            "applied_files": applied_files,
            "trace_events": trace,
        }

    async def escalate_failure(state: AgentState) -> dict[str, Any]:
        history = state.get("attempt_history") or []
        lines = [
            f"# RepoMedic Failure Report (`{Path(state['repo_path']).name}`)",
            f"Exhausted {state.get('attempt', 0)}/{state.get('max_attempts', 3)} attempts without passing pytest.",
            "",
        ]
        for rec in history:
            lines.append(f"## Attempt {rec.get('attempt')}")
            lines.append(f"- **Diagnosis:** {rec.get('diagnosis', '').strip()}")
            if rec.get("patch_error"):
                lines.append(f"- **Patch Error:** {rec['patch_error']}")
            lines.append(f"- **Pytest Exit Code:** {rec.get('pytest_exit_code')}")
            lines.append(f"```\n{rec.get('pytest_output', '').strip()[:800]}\n```")
            lines.append("")

        report = "\n".join(lines)
        trace = _append_trace(
            state,
            node="escalate_failure",
            summary=f"Escalated failure after {len(history)} unsuccessful attempts",
            details={"attempts": len(history)},
        )
        return {
            "final_status": "FAILED",
            "failure_report": report,
            "trace_events": trace,
        }

    builder = StateGraph(AgentState)
    builder.add_node("locate_bug", locate_bug)
    builder.add_node("generate_patch", generate_patch)
    builder.add_node("run_tests", run_tests)
    builder.add_node("reflect_and_retry", reflect_and_retry)
    builder.add_node("human_approval", human_approval)
    builder.add_node("finalize", finalize)
    builder.add_node("escalate_failure", escalate_failure)

    builder.add_edge(START, "locate_bug")
    builder.add_edge("locate_bug", "generate_patch")
    builder.add_edge("generate_patch", "run_tests")
    builder.add_conditional_edges(
        "run_tests",
        route_after_tests,
        {
            "human_approval": "human_approval",
            "reflect_and_retry": "reflect_and_retry",
            "escalate_failure": "escalate_failure",
        },
    )
    builder.add_edge("reflect_and_retry", "generate_patch")
    builder.add_edge("human_approval", "finalize")
    builder.add_edge("finalize", END)
    builder.add_edge("escalate_failure", END)

    return builder.compile(checkpointer=checkpointer)


@dataclass
class RunResult:
    """High-level outcome of starting or resuming a RepoMedic session."""

    thread_id: str
    status: str
    state: dict[str, Any]
    interrupt_payload: dict[str, Any] | None = None
    elapsed_seconds: float = 0.0


def _ensure_checkpoint_parent(db_path: str | Path) -> str:
    if str(db_path) == ":memory:":
        return ":memory:"
    resolved = Path(db_path).resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    return str(resolved)


def _cleanup_temp_sandbox(sandbox_path: str | None) -> None:
    if not sandbox_path:
        return
    p = Path(sandbox_path)
    parent = p.parent
    if parent.name.startswith("repomedic_sandbox_") and parent.exists():
        shutil.rmtree(parent, ignore_errors=True)


async def run_repomedic(
    repo_path: str | Path,
    issue_description: str = "",
    *,
    max_attempts: int = 3,
    auto_approve: bool = False,
    write_back_on_approve: bool = True,
    thread_id: str | None = None,
    checkpoint_db: str | Path = DEFAULT_CHECKPOINT_DB,
    llm: Any | None = None,
    use_mcp: bool = True,
    embedder_mode: str | None = None,
    pytest_timeout: int = 15,
    on_node_update: Callable[[str, dict[str, Any]], Awaitable[None] | None] | None = None,
) -> RunResult:
    """Run RepoMedic on ``repo_path`` inside an isolated sandbox with SQLite checkpointing."""
    started = time.perf_counter()
    tid = thread_id or f"repomedic-{uuid.uuid4().hex[:10]}"
    model = llm if llm is not None else create_llm()
    sandbox = SandboxWorkspace(
        source_repo=repo_path,
        pytest_timeout=pytest_timeout,
        protect_tests=True,
    )
    db_conn = _ensure_checkpoint_parent(checkpoint_db)

    keep_sandbox = False
    try:
        async with AsyncExitStack() as stack:
            checkpointer = await stack.enter_async_context(
                AsyncSqliteSaver.from_conn_string(db_conn)
            )
            if use_mcp:
                bridge = await stack.enter_async_context(
                    open_mcp_bridge(
                        sandbox.root,
                        pytest_timeout=pytest_timeout,
                        embedder_mode=embedder_mode,
                    )
                )
            else:
                bridge = DirectSandboxToolBridge(sandbox)

            graph = build_repomedic_graph(
                llm=model,
                tool_bridge=bridge,
                checkpointer=checkpointer,
            )
            config = {"configurable": {"thread_id": tid}}
            initial_state: AgentState = {
                "repo_path": str(Path(repo_path).resolve()),
                "sandbox_path": str(sandbox.root),
                "issue_description": issue_description,
                "attempt": 1,
                "max_attempts": max_attempts,
                "auto_approve": auto_approve,
                "write_back_on_approve": write_back_on_approve,
                "attempt_history": [],
                "trace_events": [],
                "token_usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
            }

            async for chunk in graph.astream(initial_state, config=config, stream_mode="updates"):
                if on_node_update is not None:
                    for node_name, node_output in chunk.items():
                        maybe = on_node_update(node_name, node_output)
                        if maybe is not None:
                            await maybe

            snapshot = await graph.aget_state(config)
            elapsed = round(time.perf_counter() - started, 3)

            if snapshot.interrupts:
                keep_sandbox = True
                payload = snapshot.interrupts[0].value
                return RunResult(
                    thread_id=tid,
                    status="AWAITING_APPROVAL",
                    state=dict(snapshot.values),
                    interrupt_payload=payload if isinstance(payload, dict) else {"value": payload},
                    elapsed_seconds=elapsed,
                )

            final_state = dict(snapshot.values)
            return RunResult(
                thread_id=tid,
                status=str(final_state.get("final_status", "FAILED")),
                state=final_state,
                interrupt_payload=None,
                elapsed_seconds=elapsed,
            )
    finally:
        if not keep_sandbox:
            sandbox.cleanup()


async def resume_repomedic(
    thread_id: str,
    decision: Literal["approve", "reject"],
    *,
    checkpoint_db: str | Path = DEFAULT_CHECKPOINT_DB,
) -> RunResult:
    """Resume a paused HITL RepoMedic session from its durable SQLite checkpoint."""
    started = time.perf_counter()
    db_conn = _ensure_checkpoint_parent(checkpoint_db)

    async with AsyncSqliteSaver.from_conn_string(db_conn) as checkpointer:
        graph = build_repomedic_graph(checkpointer=checkpointer)
        config = {"configurable": {"thread_id": thread_id}}
        await graph.ainvoke(Command(resume=decision), config=config)
        snapshot = await graph.aget_state(config)
        final_state = dict(snapshot.values)

    _cleanup_temp_sandbox(final_state.get("sandbox_path"))
    elapsed = round(time.perf_counter() - started, 3)
    return RunResult(
        thread_id=thread_id,
        status=str(final_state.get("final_status", "FAILED")),
        state=final_state,
        interrupt_payload=None,
        elapsed_seconds=elapsed,
    )


async def get_thread_state(
    thread_id: str,
    checkpoint_db: str | Path = DEFAULT_CHECKPOINT_DB,
) -> dict[str, Any]:
    """Inspect persisted LangGraph state for ``thread_id`` from SQLite."""
    db_conn = _ensure_checkpoint_parent(checkpoint_db)
    async with AsyncSqliteSaver.from_conn_string(db_conn) as checkpointer:
        graph = build_repomedic_graph(checkpointer=checkpointer)
        snapshot = await graph.aget_state({"configurable": {"thread_id": thread_id}})
        return {
            "values": dict(snapshot.values),
            "next": list(snapshot.next),
            "interrupts": [i.value for i in snapshot.interrupts],
        }
