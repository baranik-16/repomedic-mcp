# RepoMedic — Living Engineering Journal & Study Guide

> **Purpose:** This document is updated after every milestone with exact files created, plain-English explanations of AI/ML & systems concepts, architecture trade-offs, real bugs encountered and resolved, and technical interview talking points.

---

## Milestone 1: Repository Setup & 10 Buggy Benchmark Tasks

### 1. What Was Built
- **Project Configuration & Environment:**
  - `pyproject.toml`: Modern Python 3.12 packaging (`hatchling` backend, `uv`-managed lockfile/virtualenv), declaring `langgraph >= 1.0`, `langgraph-checkpoint-sqlite`, `langchain >= 1.0`, `langchain-google-genai`, `langchain-ollama`, `langchain-mcp-adapters`, `mcp`, `qdrant-client`, `fastembed`, `streamlit`, `rich`, `pytest`, and `ruff`.
  - `.gitignore`: Excludes secrets (`.env`), virtual environments (`.venv/`), caches (`__pycache__/`, `.pytest_cache/`, `.ruff_cache/`), local SQLite checkpoint DBs (`*.db`, `.repomedic_checkpoints/`), and Qdrant local storage (`qdrant_data/`).
  - `.env.example`: Safe template documenting `LLM_PROVIDER` (`gemini` vs. `ollama`), `GEMINI_API_KEY`, `OLLAMA_MODEL`, retry limits, pytest timeout, and checkpoint DB path.
  - Package scaffolds: `rag/__init__.py`, `mcp_server/__init__.py`, `agent/__init__.py`, `app/__init__.py`, `evals/__init__.py`, and starter `README.md`.
- **10 Self-Contained Buggy Benchmark Suites (`benchmarks/buggy_tasks/`):**
  Each task includes an `ISSUE.md` (realistic bug report), a buggy implementation module (~50–100 LOC, with no `# BUG:` hints), and a `test_*.py` pytest suite (4–6 unit tests):
  1. `task_01_pagination` (`paginator.py`): Off-by-one page offset, floor vs. ceiling `total_pages`, empty dataset boundary, `page_size == 0` guard, `has_next` flag.
  2. `task_02_currency_rounding` (`billing.py`): Float precision drift instead of `Decimal` + `ROUND_HALF_UP`, tax calculated on pre-discount subtotal, split-bill penny remainder distribution. *(Multi-edge-case)*
  3. `task_03_lru_eviction` (`lru_cache.py`): `get()` fails to refresh recency, `put()` on existing key at capacity evicts an unrelated key, expired entries not purged before capacity eviction, `ttl <= 0` handling. *(Multi-edge-case)*
  4. `task_04_mutable_default` (`task_registry.py`): Shared mutable defaults (`tags=[]`, `metadata={}`), shallow copy leaking nested dict/list mutations on `clone_task`, duplicate tags in `add_tags()`.
  5. `task_05_datetime_tz` (`scheduler.py`): `.replace(tzinfo=...)` corrupting instants instead of `.astimezone(...)`, naive vs. aware comparison failures, inclusive vs. strict overlap on back-to-back meetings.
  6. `task_06_graph_cycle` (`dep_graph.py`): Single `visited` set falsely flagging diamond DAGs as cycles (needs 3-color DFS), reversed topological order, missing implicit leaf dependencies. *(Multi-edge-case)*
  7. `task_07_rate_limiter` (`rate_limiter.py`): `<` vs. `<=` window cutoff boundary, rejected requests polluting the sliding window and starving clients, `retry_after()` using newest instead of oldest timestamp. *(Multi-edge-case)*
  8. `task_08_csv_parser` (`csv_parser.py`): Naive `.split(",")` breaking quoted commas, escaped `""` quotes, embedded newlines inside quotes, CRLF line endings, trailing empty fields, and unterminated quote validation. *(Hard multi-edge-case)*
  9. `task_09_merge_intervals` (`intervals.py`): Unsorted inputs, touching intervals not merged, nested intervals shrinking `last_end`, zero-length intervals, and unclipped out-of-bounds busy slots in `find_free_slots()`.
  10. `task_10_json_validator` (`schema_validator.py`): Python's `isinstance(True, int) == True` trap (plus `True in [1, 2]`), missing recursive validation for nested `object`/`array` with dotted/indexed paths, `nullable` handling, off-by-one inclusive bounds. *(Hard multi-edge-case)*

### 2. Core Concepts Explained Simply
- **Verifiable Ground-Truth Benchmarks (Execution-Based Evals):** Unlike open-ended text generation (where evaluating quality is subjective), software debugging has an *objective oracle*: `pytest`. Either the patched code passes all unit tests or it doesn't. Building the benchmark suite *first* guarantees our agent is tested against concrete, reproducible failure modes.
- **Pass@1 vs. Pass@k & Subtle Multi-Edge-Case Tasks:** Single-shot LLM fixes often nail the obvious bug (e.g., sorting intervals or using `Decimal`) while missing a subtle edge case (e.g., `isinstance(True, int)` in Python or `ttl == 0` clearing an existing cache key). Including multi-edge-case tasks makes the lift from **cyclic traceback reflection** genuinely measurable rather than trivial.
- **Reproducible Packaging with `uv` + `pyproject.toml`:** `pyproject.toml` is the PEP 621 standard single source of truth for dependencies, CLI entrypoints, pytest config, and ruff linting. `uv` resolves and locks exact versions into `uv.lock` in seconds so anyone cloning the repo gets an identical environment.

### 3. Architecture & Design Trade-Offs
- **Self-contained local mini-repos vs. giant external repos (SWE-bench):** Cloning multi-gigabyte open-source repos requires Docker-in-Docker and 10+ minutes per task. Ten self-contained Python modules with deterministic `FakeClock` / pure-Python unit tests run in <1 second per pytest invocation while still exercising real multi-file localization, AST parsing, unified diffs, and edge-case reasoning.
- **No `# BUG:` comments inside source files:** Leaving inline bug hints would leak the solution into the prompt and inflate Pass@1 artificially. Instead, each task provides a realistic `ISSUE.md` describing *symptoms*, forcing the agent to localize and diagnose the root cause via RAG and tracebacks.
- **Immutable benchmark source directories:** The agent will always clone a task into an isolated temporary workspace (implemented in Milestone 3) so benchmark runs never mutate `benchmarks/buggy_tasks/` and remain repeatable.

### 4. Bugs/Issues Hit & How They Were Fixed
- **Initial comment leak caught during authoring:** While drafting `task_01_pagination/paginator.py`, inline `# BUG:` annotations were initially added and immediately removed before finalizing Milestone 1 so the benchmark remains a fair, hint-free evaluation.
- **Windows `zoneinfo` timezone database:** Python on Windows does not bundle IANA timezone data by default; verifying `tzdata` was installed via `uv sync` ensures `ZoneInfo("America/New_York")` and `ZoneInfo("Asia/Tokyo")` in `task_05_datetime_tz` work reliably on both Windows and Linux.

### 5. Interview Talking Points
1. *"Before writing a single line of agent code, I built a 10-task verifiable execution benchmark with realistic bug reports and subtle Python edge cases (like `bool` being a subclass of `int`, 3-color DFS on diamond DAGs, and RFC-4180 CSV state machines) so I could quantitatively measure Pass@1 vs. Pass@3 lift from cyclic reflection."*
2. *"Every benchmark task injects deterministic clocks (`FakeClock`) and runs pure-Python pytest suites in milliseconds, eliminating flaky timing tests and making automated Pass@k evaluation fast and reproducible."*
3. *"I deliberately kept `# BUG:` comments out of the benchmark source files and gave the agent only symptom-level `ISSUE.md` reports so retrieval and traceback reflection are tested under realistic conditions."*

---

## Milestone 2: AST-Aware Code RAG (`rag/`)

### 1. What Was Built
- `rag/ast_chunker.py`:
  - `CodeChunk` immutable dataclass storing `chunk_id`, `file_path`, `symbol`, `kind` (`function`, `async_function`, `method`, `async_method`, `class`, `module`), exact 1-indexed `start_line`/`end_line` (including decorators), `signature`, `docstring`, `source`, and an `embedding_text` property combining metadata + docstring + source.
  - `chunk_python_source(source, file_path)`: Parses Python files via stdlib `ast.parse()`, extracting top-level functions, class overview headers, and individual class methods (`ClassName.method_name`). Gracefully falls back to a `"module"` chunk if a file has syntax errors or module-only code.
  - `chunk_repository(repo_path)`: Recursively walks `.py` files while skipping noise directories (`.venv`, `__pycache__`, `.git`, `.pytest_cache`, `qdrant_data`, etc.).
- `rag/code_index.py`:
  - `Embedder` protocol with two implementations: `FastEmbedder` (CPU-fast ONNX `BAAI/bge-small-en-v1.5`, cached via `@lru_cache` across runs) and `HashEmbedder` (deterministic zero-network token-hash embedder for fast offline unit tests and graceful fallback).
  - `CodeIndex`: Local Qdrant (`:memory:` or disk `persist_path`) vector store using `qdrant-client`'s modern `query_points()` API with cosine similarity, combined with a camelCase/snake_case-aware lexical scorer (`0.7 * semantic + 0.3 * lexical`, plus exact symbol match bonus) and `exclude_tests` filtering.
- `tests/test_ast_chunker.py`: 5 unit tests verifying AST extraction (decorators, async methods, dataclasses, exact line numbers), syntax-error fallback, directory exclusion, hybrid retrieval accuracy on real benchmark tasks, and disk-backed Qdrant persistence.

### 2. Core Concepts Explained Simply
- **AST-Aware Chunking:** Instead of slicing code every 500 characters (which cuts functions in half and loses class context), Python's `ast` module parses the code into a syntax tree and splits *at semantic boundaries* — each function, class header, and method becomes one self-contained chunk with exact start/end line numbers.
- **Hybrid Retrieval (Dense Semantic + Sparse Lexical):** Pure dense embeddings excel at natural-language queries like *"timezone conversion changes the instant"*, while lexical token matching excels at exact identifiers like `TTLLRUCache.put` or `split_bill`. Combining Qdrant cosine similarity with identifier-aware keyword overlap gives strong recall on both symptom descriptions and stack-trace symbol names.
- **Local ONNX Embeddings (`FastEmbed`) + Embedded `Qdrant`:** Running `BAAI/bge-small-en-v1.5` via ONNX Runtime on CPU and Qdrant in-memory/local-disk mode requires zero Docker containers, zero API cost for embeddings, and indexes a repo in tens of milliseconds.

### 3. Architecture & Design Trade-Offs
- **AST chunking vs. fixed-size character/token chunking:** Fixed-size chunkers frequently split a function's signature/docstring from its body, degrading both retrieval precision and patch localization. AST chunking preserves complete executable units and supplies exact line numbers so the agent can call `read_file(path, start_line, end_line)` cleanly.
- **Class header + per-method chunks vs. one giant chunk per class:** Embedding a 300-line class as a single vector blurs the signal of individual methods. Emitting a compact class header chunk plus individual `Class.method` chunks lets RAG pinpoint `TTLLRUCache.put` directly.
- **`Embedder` Protocol + `@lru_cache`:** Injecting `HashEmbedder` in unit tests keeps CI 100% offline and sub-second, while `@lru_cache` on `FastEmbedder` avoids reloading the ONNX model 10 times during benchmark evaluation.

### 4. Bugs/Issues Hit & How They Were Fixed
- **`pytest-asyncio` deprecation warning:** Running `pytest` emitted a warning because `asyncio_default_fixture_loop_scope` was unset; fixed by adding `asyncio_default_fixture_loop_scope = "function"` to `pyproject.toml`.
- **Offline FastEmbed initialization:** First-time FastEmbed usage downloads the ~33MB quantized ONNX weights (`Qdrant/bge-small-en-v1.5-onnx-Q`) from Hugging Face. Added a one-time cache warmup plus an `allow_fallback=True` guard in `CodeIndex` so air-gapped environments degrade gracefully to `HashEmbedder` rather than crashing.

### 5. Interview Talking Points
1. *"I built an AST-aware Code RAG pipeline using Python's `ast` module rather than fixed-window text splitting, capturing decorators, exact line spans, docstrings, and `Class.method` symbols so localization maps directly to editable code ranges."*
2. *"Code search has a classic failure mode with pure dense embeddings: exact identifier queries like `retry_after` can be outranked by semantically vague text. I fused Qdrant cosine similarity with a snake_case/camelCase-aware lexical scorer (70/30 weighting + exact symbol bonus) to handle both natural-language bug reports and stack-trace symbols."*
3. *"Using local Qdrant + cached ONNX FastEmbed eliminates external vector DB infrastructure and embedding API spend while keeping latency under 100ms per repo index."*
