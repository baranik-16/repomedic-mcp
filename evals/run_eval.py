"""Automated quantitative benchmark runner measuring Pass@1 vs. Pass@3 on 10 buggy tasks."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from agent.graph import create_llm, run_repomedic

BENCHMARKS_DIR = Path(__file__).resolve().parent.parent / "benchmarks" / "buggy_tasks"
DEFAULT_RESULTS_PATH = Path(__file__).resolve().parent / "results.json"


def discover_tasks(task_filter: list[str] | None = None) -> list[Path]:
    """Return sorted benchmark task directories under ``benchmarks/buggy_tasks/``."""
    tasks = sorted(p for p in BENCHMARKS_DIR.glob("task_*") if p.is_dir())
    if task_filter:
        wanted = set(task_filter)
        tasks = [t for t in tasks if t.name in wanted or any(w in t.name for w in wanted)]
    return tasks


def _unwrap_exception(exc: BaseException) -> BaseException:
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def _summarize_attempts(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for rec in history:
        output = str(rec.get("pytest_output", "")).strip()
        tail_lines = output.splitlines()[-6:] if output else []
        summaries.append(
            {
                "attempt": rec.get("attempt"),
                "pytest_passed": bool(rec.get("pytest_passed", False)),
                "pytest_exit_code": rec.get("pytest_exit_code"),
                "patch_error": rec.get("patch_error", ""),
                "pytest_tail": "\n".join(tail_lines),
            }
        )
    return summaries


async def evaluate_all(
    *,
    provider: str | None = None,
    model: str | None = None,
    max_attempts: int = 3,
    task_filter: list[str] | None = None,
    output_path: Path = DEFAULT_RESULTS_PATH,
    use_mcp: bool = True,
    delay_seconds: float = 0.0,
) -> dict[str, Any]:
    """Run RepoMedic across benchmark tasks and compute Pass@1 vs. Pass@k metrics."""
    load_dotenv()
    console = Console()
    selected_provider = (provider or os.environ.get("LLM_PROVIDER", "gemini")).strip().lower()
    selected_model = model or (
        os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
        if selected_provider == "gemini"
        else os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:7b")
    )

    llm = create_llm(provider=selected_provider, model=selected_model, temperature=0.0)
    tasks = discover_tasks(task_filter)
    if not tasks:
        raise FileNotFoundError(f"No benchmark tasks found in {BENCHMARKS_DIR}")

    console.print(
        f"[bold cyan]RepoMedic Benchmark Evaluation[/bold cyan] | "
        f"provider=[bold]{selected_provider}[/bold] | model=[bold]{selected_model}[/bold] | "
        f"tasks={len(tasks)} | max_attempts={max_attempts} | mcp={use_mcp}"
    )

    per_task: list[dict[str, Any]] = []
    run_started = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix="repomedic_eval_ckpt_") as ckpt_dir:
        ckpt_db = Path(ckpt_dir) / "eval_checkpoints.db"

        for idx, task_dir in enumerate(tasks, start=1):
            console.print(f"\n[bold][{idx}/{len(tasks)}] Running {task_dir.name}...[/bold]")
            t0 = time.perf_counter()
            error_msg = ""
            try:
                res = await run_repomedic(
                    repo_path=task_dir,
                    max_attempts=max_attempts,
                    auto_approve=True,
                    write_back_on_approve=False,
                    thread_id=f"eval-{task_dir.name}-{int(time.time())}",
                    checkpoint_db=ckpt_db,
                    llm=llm,
                    use_mcp=use_mcp,
                )
                elapsed = round(time.perf_counter() - t0, 2)
                state = res.state
                history = list(state.get("attempt_history") or [])
                passed_1 = bool(history and history[0].get("pytest_passed"))
                passed_k = res.status == "RESOLVED" and bool(state.get("tests_passed"))
                attempts_used = len(history) or int(state.get("attempt", 1))
                token_usage = dict(
                    state.get("token_usage")
                    or {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
                )
                diagnosis = str(state.get("current_diagnosis", "")).splitlines()[0] if state.get("current_diagnosis") else ""

                entry = {
                    "task": task_dir.name,
                    "status": res.status,
                    "passed_attempt_1": passed_1,
                    "passed_within_k": passed_k,
                    "attempts_used": attempts_used,
                    "latency_seconds": elapsed,
                    "token_usage": token_usage,
                    "diagnosis_summary": diagnosis,
                    "attempt_summaries": _summarize_attempts(history),
                    "error": "",
                }
                badge = (
                    "[green]PASS@1[/green]"
                    if passed_1
                    else ("[yellow]PASS@RETRY[/yellow]" if passed_k else "[red]FAILED[/red]")
                )
                console.print(
                    f"  -> {badge} | attempts={attempts_used}/{max_attempts} | "
                    f"latency={elapsed:.2f}s | tokens={token_usage.get('total_tokens', 0)}"
                )
            except Exception as exc:
                root_exc = _unwrap_exception(exc)
                elapsed = round(time.perf_counter() - t0, 2)
                error_msg = f"{type(root_exc).__name__}: {root_exc}"
                entry = {
                    "task": task_dir.name,
                    "status": "ERROR",
                    "passed_attempt_1": False,
                    "passed_within_k": False,
                    "attempts_used": 0,
                    "latency_seconds": elapsed,
                    "token_usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
                    "diagnosis_summary": "",
                    "attempt_summaries": [],
                    "error": error_msg,
                }
                console.print(f"  -> [red]ERROR[/red] ({elapsed:.2f}s): {error_msg}")

            per_task.append(entry)
            if delay_seconds > 0 and idx < len(tasks):
                await asyncio.sleep(delay_seconds)

    total_tasks = len(per_task)
    pass_1_count = sum(1 for r in per_task if r["passed_attempt_1"])
    pass_k_count = sum(1 for r in per_task if r["passed_within_k"])
    pass_1_rate = round(100.0 * pass_1_count / total_tasks, 1)
    pass_k_rate = round(100.0 * pass_k_count / total_tasks, 1)
    lift_pct = round(pass_k_rate - pass_1_rate, 1)
    mean_attempts = round(sum(r["attempts_used"] for r in per_task) / total_tasks, 2)
    mean_latency = round(sum(r["latency_seconds"] for r in per_task) / total_tasks, 2)
    total_tokens = sum(int(r["token_usage"].get("total_tokens", 0)) for r in per_task)
    mean_tokens = round(total_tokens / total_tasks, 1)

    report: dict[str, Any] = {
        "metadata": {
            "timestamp_utc": datetime.now(UTC).isoformat(),
            "provider": selected_provider,
            "model": selected_model,
            "max_attempts": max_attempts,
            "use_mcp": use_mcp,
            "total_wall_seconds": round(time.perf_counter() - run_started, 2),
        },
        "summary": {
            "total_tasks": total_tasks,
            "pass_at_1_count": pass_1_count,
            "pass_at_1_rate_pct": pass_1_rate,
            "pass_at_k_count": pass_k_count,
            "pass_at_k_rate_pct": pass_k_rate,
            "cyclic_reflection_lift_pct": lift_pct,
            "mean_attempts": mean_attempts,
            "mean_latency_seconds": mean_latency,
            "total_tokens": total_tokens,
            "mean_tokens_per_task": mean_tokens,
        },
        "per_task": per_task,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    # Render summary table
    table = Table(title=f"RepoMedic Evaluation Results ({selected_provider}/{selected_model})")
    table.add_column("Task", style="cyan")
    table.add_column("Pass@1", justify="center")
    table.add_column(f"Pass@{max_attempts}", justify="center")
    table.add_column("Attempts", justify="right")
    table.add_column("Latency (s)", justify="right")
    table.add_column("Tokens", justify="right")
    table.add_column("Status")

    for row in per_task:
        table.add_row(
            row["task"],
            "YES" if row["passed_attempt_1"] else "NO",
            "YES" if row["passed_within_k"] else "NO",
            str(row["attempts_used"]),
            f"{row['latency_seconds']:.2f}",
            str(row["token_usage"].get("total_tokens", 0)),
            row["status"],
        )

    console.print("\n")
    console.print(table)
    console.print(
        f"\n[bold]Pass@1:[/bold] {pass_1_count}/{total_tasks} ({pass_1_rate}%) | "
        f"[bold]Pass@{max_attempts}:[/bold] {pass_k_count}/{total_tasks} ({pass_k_rate}%) | "
        f"[bold green]Cyclic Lift: +{lift_pct}%[/bold green] | "
        f"[bold]Mean Attempts:[/bold] {mean_attempts} | "
        f"[bold]Mean Latency:[/bold] {mean_latency}s"
    )
    console.print(f"Saved results to [underline]{output_path}[/underline]")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run RepoMedic Pass@1 vs. Pass@3 benchmark suite.")
    parser.add_argument("--provider", default=None, help="LLM provider: gemini or ollama.")
    parser.add_argument("--model", default=None, help="Override model name.")
    parser.add_argument("--max-attempts", type=int, default=3, help="Max cyclic attempts (default 3).")
    parser.add_argument("--tasks", nargs="*", default=None, help="Optional subset of task names.")
    parser.add_argument("--output", type=Path, default=DEFAULT_RESULTS_PATH, help="Output JSON path.")
    parser.add_argument("--direct", action="store_true", help="Use in-process bridge instead of stdio MCP.")
    parser.add_argument("--delay", type=float, default=0.0, help="Optional delay (seconds) between tasks.")
    args = parser.parse_args()

    asyncio.run(
        evaluate_all(
            provider=args.provider,
            model=args.model,
            max_attempts=args.max_attempts,
            task_filter=args.tasks,
            output_path=args.output,
            use_mcp=not args.direct,
            delay_seconds=args.delay,
        )
    )


if __name__ == "__main__":
    main()
