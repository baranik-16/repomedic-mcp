"""Sandboxed workspace management, path confinement, patching, and pytest runner."""

from __future__ import annotations

import difflib
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

IGNORED_NAMES: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "qdrant_data",
        ".repomedic_checkpoints",
    }
)


class PathConfinementError(PermissionError):
    """Raised when a requested path escapes the sandbox workspace root."""


class PatchError(ValueError):
    """Raised when a patch snippet cannot be uniquely located or applied."""


@dataclass(frozen=True)
class PytestResult:
    """Structured result of executing pytest inside the sandbox."""

    exit_code: int
    passed: bool
    timed_out: bool
    output: str
    duration_ms: int

    def to_dict(self) -> dict[str, object]:
        return {
            "exit_code": self.exit_code,
            "passed": self.passed,
            "timed_out": self.timed_out,
            "output": self.output,
            "duration_ms": self.duration_ms,
        }


def resolve_confined_path(workspace_root: str | Path, relative_or_target: str) -> Path:
    """Resolve ``relative_or_target`` strictly within ``workspace_root``.

    Rejects ``..`` traversal, absolute paths outside ``workspace_root``,
    drive-relative escapes on Windows, and symlinks pointing outside the sandbox.
    """
    root = Path(workspace_root).resolve()
    raw = relative_or_target.strip()
    if not raw or raw == ".":
        return root

    candidate = Path(raw)
    resolved = candidate.resolve() if candidate.is_absolute() else (root / candidate).resolve()

    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PathConfinementError(
            f"Access denied: '{relative_or_target}' resolves outside sandbox root '{root}'."
        ) from exc

    return resolved


def _copy_ignore(_directory: str, names: list[str]) -> set[str]:
    return {n for n in names if n in IGNORED_NAMES}


class SandboxWorkspace:
    """Isolated temporary copy of a target repository with safe file/patch/pytest ops."""

    def __init__(
        self,
        source_repo: str | Path,
        sandbox_dir: str | Path | None = None,
        pytest_timeout: int = 15,
        protect_tests: bool = False,
    ) -> None:
        self.source_repo = Path(source_repo).resolve()
        if not self.source_repo.is_dir():
            raise FileNotFoundError(f"Source repository not found: {self.source_repo}")

        self.pytest_timeout = pytest_timeout
        self.protect_tests = protect_tests
        self._owns_temp_dir = sandbox_dir is None
        if sandbox_dir is None:
            self._temp_root = Path(tempfile.mkdtemp(prefix="repomedic_sandbox_")).resolve()
            self.root = self._temp_root / self.source_repo.name
            shutil.copytree(self.source_repo, self.root, ignore=_copy_ignore)
        else:
            self._temp_root = None
            self.root = Path(sandbox_dir).resolve()
            if not self.root.exists():
                shutil.copytree(self.source_repo, self.root, ignore=_copy_ignore)

    def reset(self) -> None:
        """Restore the sandbox to an exact clean copy of ``source_repo``."""
        if self.root.exists():
            shutil.rmtree(self.root)
        shutil.copytree(self.source_repo, self.root, ignore=_copy_ignore)

    def cleanup(self) -> None:
        """Remove temporary sandbox files if owned by this instance."""
        if self._owns_temp_dir and self._temp_root and self._temp_root.exists():
            shutil.rmtree(self._temp_root, ignore_errors=True)

    def resolve(self, path: str) -> Path:
        return resolve_confined_path(self.root, path)

    def list_files(self, subdir: str = ".") -> list[str]:
        """List all non-ignored files under ``subdir`` as POSIX relative paths."""
        target_dir = self.resolve(subdir)
        if not target_dir.exists():
            raise FileNotFoundError(f"Directory not found: {subdir}")
        if not target_dir.is_dir():
            raise NotADirectoryError(f"Not a directory: {subdir}")

        files: list[str] = []
        for entry in sorted(target_dir.rglob("*")):
            if not entry.is_file():
                continue
            rel_parts = entry.relative_to(self.root).parts
            if any(part in IGNORED_NAMES for part in rel_parts):
                continue
            files.append(entry.relative_to(self.root).as_posix())
        return files

    def read_file(self, path: str, start_line: int = 1, end_line: int = 200) -> str:
        """Read ``path`` safely with 1-indexed line numbers."""
        target = self.resolve(path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {path}")

        start = max(1, int(start_line))
        end = max(start, int(end_line))
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        total = len(lines)
        sliced = lines[start - 1 : min(end, total)]

        numbered = [f"{lineno:>4} | {line}" for lineno, line in enumerate(sliced, start=start)]
        header = f"# File: {target.relative_to(self.root).as_posix()} (lines {start}-{min(end, total)} of {total})"
        return header + "\n" + "\n".join(numbered)

    def apply_patch(
        self,
        path: str,
        original_snippet: str,
        replacement_snippet: str,
    ) -> str:
        """Replace a unique ``original_snippet`` in ``path`` and return a unified diff."""
        target = self.resolve(path)
        if not target.is_file():
            raise FileNotFoundError(f"File not found: {path}")

        rel_posix = target.relative_to(self.root).as_posix()
        if self.protect_tests and (
            target.name.startswith("test_") or target.name.endswith("_test.py")
        ):
            raise PathConfinementError(
                f"Refusing to modify test file '{rel_posix}' while protect_tests is enabled."
            )

        if not original_snippet:
            raise PatchError("original_snippet must be non-empty.")

        original_text = target.read_text(encoding="utf-8")
        # Normalize CRLF -> LF for matching while preserving clean LF output
        norm_text = original_text.replace("\r\n", "\n")
        norm_orig = original_snippet.replace("\r\n", "\n")
        norm_repl = replacement_snippet.replace("\r\n", "\n")

        match_count = norm_text.count(norm_orig)
        if match_count == 0:
            raise PatchError(
                f"original_snippet not found in '{rel_posix}'. "
                "Read the file first and copy the exact lines to replace."
            )
        if match_count > 1:
            raise PatchError(
                f"original_snippet matched {match_count} locations in '{rel_posix}'. "
                "Provide additional surrounding context so the match is unique."
            )

        updated_text = norm_text.replace(norm_orig, norm_repl, 1)
        target.write_text(updated_text, encoding="utf-8")

        diff_lines = list(
            difflib.unified_diff(
                norm_text.splitlines(keepends=True),
                updated_text.splitlines(keepends=True),
                fromfile=f"a/{rel_posix}",
                tofile=f"b/{rel_posix}",
                n=3,
            )
        )
        return "".join(diff_lines)

    def diff_against_source(self) -> str:
        """Compute full unified diff between ``source_repo`` and current sandbox files."""
        diffs: list[str] = []
        for rel_posix in self.list_files("."):
            sandbox_file = self.root / rel_posix
            source_file = self.source_repo / rel_posix
            new_text = sandbox_file.read_text(encoding="utf-8", errors="replace").replace(
                "\r\n", "\n"
            )
            old_text = (
                source_file.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
                if source_file.is_file()
                else ""
            )
            if old_text != new_text:
                diff = difflib.unified_diff(
                    old_text.splitlines(keepends=True),
                    new_text.splitlines(keepends=True),
                    fromfile=f"a/{rel_posix}",
                    tofile=f"b/{rel_posix}",
                    n=3,
                )
                diffs.append("".join(diff))
        return "\n".join(diffs)

    def apply_to_target(self, target_repo: str | Path | None = None) -> list[str]:
        """Copy modified files from the sandbox back to ``target_repo`` (or ``source_repo``).

        Call this ONLY after Human-in-the-Loop approval.
        """
        dest_root = Path(target_repo).resolve() if target_repo else self.source_repo
        changed_files: list[str] = []
        for rel_posix in self.list_files("."):
            sandbox_file = self.root / rel_posix
            dest_file = resolve_confined_path(dest_root, rel_posix)
            new_bytes = sandbox_file.read_bytes()
            old_bytes = dest_file.read_bytes() if dest_file.is_file() else None
            if old_bytes != new_bytes:
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                dest_file.write_bytes(new_bytes)
                changed_files.append(rel_posix)
        return changed_files

    def run_pytest(
        self,
        target: str = ".",
        timeout_seconds: int | None = None,
        max_output_chars: int = 4000,
    ) -> PytestResult:
        """Execute ``pytest -q --tb=short`` confined to the sandbox with a strict timeout."""
        resolved_target = self.resolve(target)
        rel_target = (
            "."
            if resolved_target == self.root
            else resolved_target.relative_to(self.root).as_posix()
        )
        timeout = self.pytest_timeout if timeout_seconds is None else timeout_seconds

        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = str(self.root)

        cmd = [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=short",
            "-W",
            "ignore::pytest.PytestDeprecationWarning",
            "-o",
            "addopts=",
            rel_target,
        ]
        started = time.perf_counter()
        try:
            proc = subprocess.run(
                cmd,
                cwd=self.root,
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            combined = (proc.stdout + ("\n" + proc.stderr if proc.stderr else "")).strip()
            if len(combined) > max_output_chars:
                combined = combined[:max_output_chars] + "\n... [output truncated]"
            return PytestResult(
                exit_code=proc.returncode,
                passed=proc.returncode == 0,
                timed_out=False,
                output=combined,
                duration_ms=elapsed_ms,
            )
        except subprocess.TimeoutExpired as exc:
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            err = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
            snippet = (out + "\n" + err).strip()[:max_output_chars]
            return PytestResult(
                exit_code=124,
                passed=False,
                timed_out=True,
                output=f"TIMEOUT: pytest exceeded {timeout}s limit.\n{snippet}".strip(),
                duration_ms=elapsed_ms,
            )
