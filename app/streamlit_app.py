"""Interactive Streamlit UI for RepoMedic with live LangGraph traces and HITL approval."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import streamlit as st
from dotenv import load_dotenv

from agent.graph import (
    DEFAULT_CHECKPOINT_DB,
    RunResult,
    create_llm,
    resume_repomedic,
    run_repomedic,
)

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BENCHMARKS_DIR = PROJECT_ROOT / "benchmarks" / "buggy_tasks"
RESULTS_JSON = PROJECT_ROOT / "evals" / "results.json"


def _list_benchmark_tasks() -> list[str]:
    if not BENCHMARKS_DIR.exists():
        return []
    return sorted(p.name for p in BENCHMARKS_DIR.glob("task_*") if p.is_dir())


def _read_issue(repo_dir: Path) -> str:
    issue_file = repo_dir / "ISSUE.md"
    if issue_file.is_file():
        return issue_file.read_text(encoding="utf-8")
    return ""


def _run_async(coro: Any) -> Any:
    return asyncio.run(coro)


def _render_result_view(result: RunResult, checkpoint_db: str) -> None:
    state = result.state
    status = result.status

    # Top KPI strip
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Status", status)
    c2.metric("Attempts Used", f"{state.get('attempt', 1)} / {state.get('max_attempts', 3)}")
    c3.metric("Elapsed", f"{result.elapsed_seconds:.2f}s")
    tokens = (state.get("token_usage") or {}).get("total_tokens", 0)
    c4.metric("Total Tokens", f"{tokens:,}")

    st.caption(f"Durable LangGraph `thread_id`: `{result.thread_id}` | SQLite DB: `{checkpoint_db}`")

    # HITL Approval Banner (LangGraph interrupt())
    if status == "AWAITING_APPROVAL" and result.interrupt_payload:
        payload = result.interrupt_payload
        st.warning(
            "⏸️ **Human-in-the-Loop Approval Required** — LangGraph paused at `human_approval` via `interrupt()` and persisted state to SQLite."
        )
        st.markdown("**Root-Cause Diagnosis**")
        st.info(payload.get("diagnosis", "No diagnosis available."))

        col_diff, col_test = st.columns([3, 2])
        with col_diff:
            st.markdown("**Proposed Unified Diff**")
            st.code(payload.get("diff", "(empty diff)"), language="diff")
        with col_test:
            st.markdown("**Verified Sandbox `pytest` Output**")
            st.code(payload.get("pytest_output", ""), language="text")

        b1, b2, _ = st.columns([1, 1, 3])
        if b1.button("✅ Approve & Apply Patch", type="primary", use_container_width=True):
            with st.spinner("Resuming LangGraph SQLite checkpoint (approve)..."):
                resumed = _run_async(
                    resume_repomedic(
                        thread_id=result.thread_id,
                        decision="approve",
                        checkpoint_db=checkpoint_db,
                    )
                )
            st.session_state["last_result"] = resumed
            st.rerun()

        if b2.button("❌ Reject & Discard", use_container_width=True):
            with st.spinner("Resuming LangGraph SQLite checkpoint (reject)..."):
                resumed = _run_async(
                    resume_repomedic(
                        thread_id=result.thread_id,
                        decision="reject",
                        checkpoint_db=checkpoint_db,
                    )
                )
            st.session_state["last_result"] = resumed
            st.rerun()

    elif status == "RESOLVED":
        applied = state.get("applied_files") or []
        if applied:
            st.success(f"✅ Patch approved and written back to: {', '.join(applied)}")
        else:
            st.success("✅ Patch verified and approved (dry-run mode — source benchmark preserved).")
        if state.get("current_diff"):
            st.code(state["current_diff"], language="diff")

    elif status == "REJECTED":
        st.info("🚫 Patch rejected by human reviewer. Sandbox changes were cleanly discarded.")

    elif status == "FAILED":
        st.error("❌ Agent exhausted all cyclic attempts without passing pytest.")
        st.markdown(state.get("failure_report", ""))

    # Detailed Inspection Tabs
    t_trace, t_rag, t_attempts = st.tabs(
        ["🔄 LangGraph Node Trace", "🔍 AST Code RAG Hits", "🧪 Attempt History & Tracebacks"]
    )

    with t_trace:
        events = state.get("trace_events") or []
        if not events:
            st.write("No trace events recorded.")
        for idx, ev in enumerate(events, start=1):
            st.markdown(
                f"**{idx}. `{ev.get('node')}`** *(Attempt {ev.get('attempt')})* — {ev.get('summary')}"
            )
            if ev.get("details"):
                with st.expander("Details", expanded=False):
                    st.json(ev["details"])

    with t_rag:
        hits = state.get("retrieved_chunks") or []
        if not hits:
            st.write("No AST RAG chunks retrieved.")
        else:
            st.dataframe(
                [
                    {
                        "File": h.get("file_path"),
                        "Symbol": h.get("symbol"),
                        "Kind": h.get("kind"),
                        "Lines": f"{h.get('start_line')}-{h.get('end_line')}",
                        "Score": h.get("score"),
                    }
                    for h in hits
                ],
                use_container_width=True,
                hide_index=True,
            )
            for h in hits:
                with st.expander(
                    f"{h.get('file_path')} :: {h.get('symbol')} (L{h.get('start_line')}-{h.get('end_line')})"
                ):
                    st.code(h.get("source", ""), language="python")

    with t_attempts:
        history = state.get("attempt_history") or []
        if not history:
            st.write("No attempts recorded yet.")
        for rec in history:
            icon = "✅" if rec.get("pytest_passed") else "❌"
            with st.expander(
                f"{icon} Attempt #{rec.get('attempt')} — pytest exit={rec.get('pytest_exit_code')}",
                expanded=True,
            ):
                st.markdown(f"**Diagnosis:**\n{rec.get('diagnosis', '')}")
                if rec.get("patch_error"):
                    st.error(f"Patch Error: {rec['patch_error']}")
                if rec.get("diff"):
                    st.code(rec["diff"], language="diff")
                st.markdown("**Pytest Output:**")
                st.code(rec.get("pytest_output", ""), language="text")


def _render_benchmarks_tab() -> None:
    st.subheader("Quantitative Pass@1 vs. Pass@3 Benchmark Results")
    if not RESULTS_JSON.is_file():
        st.info("No `evals/results.json` found yet. Run `python -m evals.run_eval` to generate results.")
        return

    data = json.loads(RESULTS_JSON.read_text(encoding="utf-8"))
    meta = data.get("metadata", {})
    summary = data.get("summary", {})

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Pass@1 (Single-Shot)", f"{summary.get('pass_at_1_rate_pct', 0)}%")
    c2.metric(
        f"Pass@{meta.get('max_attempts', 3)} (Cyclic Agent)",
        f"{summary.get('pass_at_k_rate_pct', 0)}%",
        delta=f"+{summary.get('cyclic_reflection_lift_pct', 0)}% lift",
    )
    c3.metric("Mean Attempts", str(summary.get("mean_attempts", 0)))
    c4.metric("Mean Latency", f"{summary.get('mean_latency_seconds', 0)}s")

    st.caption(
        f"Measured on `{meta.get('provider')}/{meta.get('model')}` | "
        f"MCP stdio: `{meta.get('use_mcp')}` | Total tokens: `{summary.get('total_tokens', 0):,}`"
    )

    rows = [
        {
            "Task": r["task"],
            "Pass@1": "✅" if r["passed_attempt_1"] else "❌",
            "Pass@3": "✅" if r["passed_within_k"] else "❌",
            "Attempts": r["attempts_used"],
            "Latency (s)": r["latency_seconds"],
            "Tokens": r["token_usage"].get("total_tokens", 0),
            "Status": r["status"],
        }
        for r in data.get("per_task", [])
    ]
    st.dataframe(rows, use_container_width=True, hide_index=True)


def main() -> None:
    st.set_page_config(
        page_title="RepoMedic — Autonomous Code-Fixing Agent",
        page_icon="🩺",
        layout="wide",
    )

    st.title("🩺 RepoMedic — Autonomous Cyclic Code-Fixing Agent")
    st.caption(
        "AST-Aware Code RAG (Qdrant + FastEmbed) • Custom Sandboxed Pytest MCP Server • LangGraph v1.0 Cyclic StateGraph • Durable SQLite HITL"
    )

    with st.sidebar:
        st.header("Configuration")
        mode = st.radio(
            "Target Repository",
            ["Built-in Benchmark Task", "Custom Local Path"],
            index=0,
        )

        if mode == "Built-in Benchmark Task":
            tasks = _list_benchmark_tasks()
            selected_task = st.selectbox("Select Buggy Task", tasks)
            target_dir = BENCHMARKS_DIR / selected_task if selected_task else BENCHMARKS_DIR
            default_dry_run = True
        else:
            custom_path = st.text_input("Local Repo Path", value=str(BENCHMARKS_DIR / "task_01_pagination"))
            target_dir = Path(custom_path)
            default_dry_run = False

        provider = st.selectbox(
            "LLM Provider",
            ["gemini", "ollama"],
            index=0 if os.environ.get("LLM_PROVIDER", "gemini") == "gemini" else 1,
        )
        default_model = (
            os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
            if provider == "gemini"
            else os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
        )
        model_name = st.text_input("Model Name", value=default_model)
        max_attempts = st.slider("Max Cyclic Attempts", min_value=1, max_value=5, value=3)
        use_mcp = st.checkbox("Use Custom FastMCP Stdio Server", value=True)
        dry_run = st.checkbox(
            "Dry-run mode (preserve source repo on Approve)",
            value=default_dry_run,
        )
        checkpoint_db = st.text_input("SQLite Checkpoint DB", value=DEFAULT_CHECKPOINT_DB)

    tab_agent, tab_bench = st.tabs(["🤖 Live Debugging Agent", "📊 Benchmark Results"])

    with tab_agent:
        default_issue = _read_issue(target_dir) if target_dir.is_dir() else ""
        issue_text = st.text_area(
            "Issue Description (auto-loaded from ISSUE.md if present)",
            value=default_issue,
            height=130,
        )

        if st.button("🚀 Run RepoMedic Agent", type="primary"):
            if not target_dir.is_dir():
                st.error(f"Directory does not exist: {target_dir}")
            else:
                live_box = st.status("Running cyclic LangGraph debugging agent...", expanded=True)

                def _on_update(node: str, output: dict[str, Any]) -> None:
                    if node == "__interrupt__":
                        live_box.write("⏸️ Paused at `human_approval` via LangGraph `interrupt()`")
                        return
                    events = output.get("trace_events") if isinstance(output, dict) else None
                    summary = events[-1]["summary"] if events else "completed"
                    live_box.write(f"● **{node}**: {summary}")

                try:
                    llm = create_llm(provider=provider, model=model_name)
                    result = _run_async(
                        run_repomedic(
                            repo_path=target_dir,
                            issue_description=issue_text,
                            max_attempts=max_attempts,
                            auto_approve=False,
                            write_back_on_approve=not dry_run,
                            checkpoint_db=checkpoint_db,
                            llm=llm,
                            use_mcp=use_mcp,
                            on_node_update=_on_update,
                        )
                    )
                    live_box.update(
                        label=f"Run finished with status: {result.status}",
                        state="complete",
                    )
                    st.session_state["last_result"] = result
                except Exception as exc:
                    live_box.update(label="Run encountered an error", state="error")
                    st.exception(exc)

        if "last_result" in st.session_state:
            st.divider()
            _render_result_view(st.session_state["last_result"], checkpoint_db)

    with tab_bench:
        _render_benchmarks_tab()


if __name__ == "__main__":
    main()
