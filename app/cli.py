"""Rich CLI runner for RepoMedic autonomous code fixing and durable HITL review."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.syntax import Syntax
from rich.table import Table

from agent.graph import (
    DEFAULT_CHECKPOINT_DB,
    create_llm,
    resume_repomedic,
    run_repomedic,
)

BENCHMARKS_DIR = Path(__file__).resolve().parent.parent / "benchmarks" / "buggy_tasks"


def _resolve_target(target: str) -> tuple[Path, bool]:
    """Resolve a benchmark task name or local repository path.

    Returns ``(resolved_path, is_builtin_benchmark)``.
    """
    direct = Path(target)
    if direct.exists() and direct.is_dir():
        resolved = direct.resolve()
        is_bench = BENCHMARKS_DIR.resolve() in resolved.parents
        return resolved, is_bench

    candidate = BENCHMARKS_DIR / target
    if candidate.exists() and candidate.is_dir():
        return candidate.resolve(), True

    raise FileNotFoundError(
        f"Target '{target}' not found as a directory or built-in benchmark task in {BENCHMARKS_DIR}."
    )


def _cmd_list_tasks(console: Console) -> None:
    table = Table(title="RepoMedic Built-in Buggy Benchmark Tasks")
    table.add_column("Task ID", style="cyan", no_wrap=True)
    table.add_column("Summary")

    for task_dir in sorted(p for p in BENCHMARKS_DIR.glob("task_*") if p.is_dir()):
        issue_file = task_dir / "ISSUE.md"
        headline = ""
        if issue_file.is_file():
            for line in issue_file.read_text(encoding="utf-8").splitlines():
                stripped = line.strip().lstrip("#").strip()
                if stripped:
                    headline = stripped
                    break
        table.add_row(task_dir.name, headline)

    console.print(table)


async def _cmd_fix(args: argparse.Namespace, console: Console) -> int:
    repo_path, is_bench = _resolve_target(args.target)
    dry_run = args.dry_run or (is_bench and not args.allow_benchmark_overwrite)

    console.print(
        Panel.fit(
            f"[bold cyan]RepoMedic[/bold cyan] targeting [bold]{repo_path}[/bold]\n"
            f"Max Attempts: {args.max_attempts} | Dry-run (preserve source): {dry_run} | "
            f"MCP Server: {'stdio' if not args.direct else 'in-process'}",
            border_style="cyan",
        )
    )

    llm = create_llm(provider=args.provider, model=args.model)

    def on_node_update(node_name: str, node_output: dict[str, Any]) -> None:
        if node_name == "__interrupt__":
            console.print("[bold yellow]⏸  Paused at HITL interrupt() for diff approval[/bold yellow]")
            return
        events = node_output.get("trace_events") if isinstance(node_output, dict) else None
        summary = events[-1]["summary"] if events else "completed"
        console.print(f"  [bold green]●[/bold green] [cyan]{node_name}[/cyan]: {summary}")

    result = await run_repomedic(
        repo_path=repo_path,
        issue_description=args.issue or "",
        max_attempts=args.max_attempts,
        auto_approve=args.auto_approve,
        write_back_on_approve=not dry_run,
        thread_id=args.thread_id,
        checkpoint_db=args.checkpoint_db,
        llm=llm,
        use_mcp=not args.direct,
        on_node_update=on_node_update,
    )

    if result.status == "AWAITING_APPROVAL" and result.interrupt_payload:
        payload = result.interrupt_payload
        console.print()
        console.print(
            Panel(
                payload.get("diagnosis", "No diagnosis provided."),
                title=f"Diagnosis (Attempt {payload.get('attempt')})",
                border_style="blue",
            )
        )
        diff_text = payload.get("diff", "") or "(empty diff)"
        console.print(
            Panel(
                Syntax(diff_text, "diff", theme="monokai", line_numbers=False),
                title="Proposed Unified Diff",
                border_style="yellow",
            )
        )
        console.print(
            Panel(
                payload.get("pytest_output", ""),
                title="Verified Sandbox Pytest Output",
                border_style="green",
            )
        )

        choice = Prompt.ask(
            "Human-in-the-Loop Decision",
            choices=["approve", "reject", "later"],
            default="approve",
        )
        if choice == "later":
            console.print(
                f"\n[yellow]Session persisted to SQLite![/yellow] Resume anytime with:\n"
                f"  [bold]repomedic resume {result.thread_id} --decision approve "
                f"--checkpoint-db {args.checkpoint_db}[/bold]"
            )
            return 0

        resumed = await resume_repomedic(
            thread_id=result.thread_id,
            decision=choice,  # type: ignore[arg-type]
            checkpoint_db=args.checkpoint_db,
        )
        result = resumed

    if result.status == "RESOLVED":
        applied = result.state.get("applied_files") or []
        msg = (
            f"Applied verified patch to: {', '.join(applied)}"
            if applied
            else "Patch verified and approved (dry-run mode — source files unchanged)."
        )
        console.print(Panel(msg, title="RESOLVED", border_style="green"))
        return 0

    if result.status == "REJECTED":
        console.print(
            Panel("Patch rejected. Sandbox changes discarded.", title="REJECTED", border_style="yellow")
        )
        return 0

    report = result.state.get("failure_report", "Agent exhausted attempts without passing pytest.")
    console.print(Panel(report, title="FAILED", border_style="red"))
    return 1


async def _cmd_resume(args: argparse.Namespace, console: Console) -> int:
    result = await resume_repomedic(
        thread_id=args.thread_id,
        decision=args.decision,
        checkpoint_db=args.checkpoint_db,
    )
    style = "green" if result.status == "RESOLVED" else "yellow"
    console.print(
        Panel(
            f"Thread `{result.thread_id}` resumed with decision `{args.decision}` -> status: [bold]{result.status}[/bold]\n"
            f"Applied files: {result.state.get('applied_files') or []}",
            title=result.status,
            border_style=style,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="repomedic",
        description="RepoMedic — Autonomous Cyclic Code-Fixing Agent with Sandboxed Pytest MCP Server",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-tasks", help="List built-in buggy benchmark tasks.")

    fix_p = sub.add_parser("fix", help="Run RepoMedic on a benchmark task or local Python repo.")
    fix_p.add_argument("target", help="Task name (e.g. task_01_pagination) or path to local repo.")
    fix_p.add_argument("--issue", default="", help="Optional bug description (defaults to ISSUE.md).")
    fix_p.add_argument("--provider", default=None, help="LLM provider: gemini or ollama.")
    fix_p.add_argument("--model", default=None, help="Override LLM model name.")
    fix_p.add_argument("--max-attempts", type=int, default=3, help="Max cyclic attempts (default 3).")
    fix_p.add_argument("--auto-approve", action="store_true", help="Auto-approve without HITL pause.")
    fix_p.add_argument("--dry-run", action="store_true", help="Do not write changes back on approve.")
    fix_p.add_argument(
        "--allow-benchmark-overwrite",
        action="store_true",
        help="Allow writing patches into benchmarks/buggy_tasks/ (protected by default).",
    )
    fix_p.add_argument("--direct", action="store_true", help="Use in-process bridge instead of stdio MCP.")
    fix_p.add_argument("--thread-id", default=None, help="Custom LangGraph thread_id.")
    fix_p.add_argument("--checkpoint-db", default=DEFAULT_CHECKPOINT_DB, help="SQLite checkpoint DB path.")

    res_p = sub.add_parser("resume", help="Resume a paused HITL RepoMedic session from SQLite.")
    res_p.add_argument("thread_id", help="Paused LangGraph thread_id.")
    res_p.add_argument("--decision", choices=["approve", "reject"], required=True)
    res_p.add_argument("--checkpoint-db", default=DEFAULT_CHECKPOINT_DB, help="SQLite checkpoint DB path.")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    console = Console()

    if args.command == "list-tasks":
        _cmd_list_tasks(console)
        return
    if args.command == "fix":
        code = asyncio.run(_cmd_fix(args, console))
        raise SystemExit(code)
    if args.command == "resume":
        code = asyncio.run(_cmd_resume(args, console))
        raise SystemExit(code)


if __name__ == "__main__":
    main()
