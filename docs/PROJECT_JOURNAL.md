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

---

## Milestone 3: Custom Sandboxed Pytest MCP Server (`mcp_server/`)

### 1. What Was Built
- `mcp_server/sandbox.py`:
  - `resolve_confined_path(workspace_root, target)`: Strict path-confinement guard that resolves paths and verifies `resolved.relative_to(root)`, rejecting `../` traversal, nested escapes, and absolute paths outside the sandbox with `PathConfinementError`.
  - `SandboxWorkspace`: Clones the target repo into an isolated temp directory (skipping `.git`, `.venv`, `__pycache__`, etc.), exposes `list_files`, `read_file` (with 1-indexed line numbers), `apply_patch` (verifying `original_snippet` exists uniquely before editing and returning a `difflib.unified_diff`), `run_pytest` (executing `pytest -q --tb=short` with a strict 15s subprocess timeout and 4,000-char output truncation), `reset()`, `diff_against_source()`, and `apply_to_target()` (used only after HITL approval).
  - Reward-hacking prevention: `protect_tests=True` blocks `apply_patch` from modifying `test_*.py` / `*_test.py` files so an autonomous agent cannot cheat by weakening assertions.
- `mcp_server/server.py`:
  - Custom **FastMCP** server (`repomedic-pytest-mcp`) running over **stdio JSON-RPC transport** (`python -m mcp_server.server --workspace <dir>`).
  - Exposes all 5 tools: `list_files`, `search_code` (backed by lazy-loaded AST Qdrant/FastEmbed `CodeIndex` that auto-reindexes after every `apply_patch`), `read_file`, `apply_patch`, and `run_pytest`.
- `tests/test_mcp_sandbox.py`: 4 comprehensive unit + live MCP stdio integration tests covering path-traversal rejection, sandbox isolation, unique-snippet & `protect_tests` guards, strict pytest timeout enforcement (`exit_code == 124`), and a live `ClientSession` + `stdio_client` handshake exercising all 5 MCP tools over JSON-RPC.

### 2. Core Concepts Explained Simply
- **Model Context Protocol (MCP):** Think of MCP as "USB-C for AI tools." Instead of hardcoding tool functions inside one agent framework, an MCP server exposes tools over a standardized **JSON-RPC 2.0** protocol (here via `stdio` pipes). Any MCP-compatible client (LangGraph via `langchain-mcp-adapters`, Claude Desktop, Cursor, or custom CLI) can discover tool schemas via `list_tools` and invoke them via `call_tool`.
- **Sandboxed Copy-on-Write Execution:** Running LLM-generated code edits directly on the user's repository risks corrupting working files or mutating benchmark fixtures. Cloning into a temp sandbox lets the agent experiment, retry, and run `pytest` freely; verified changes are written back to the target directory *only* after explicit human approval.
- **Unique-Snippet Patching vs. Full-File Overwrites:** Asking an LLM to rewrite an entire 400-line file wastes output tokens and risks accidental deletions. Requiring a unique `original_snippet` + `replacement_snippet` produces minimal, auditable unified diffs and fails fast with actionable errors if the snippet is missing or ambiguous.

### 3. Architecture & Design Trade-Offs
- **Stdio transport vs. HTTP/SSE MCP server:** Stdio requires zero port binding, works cleanly per sandbox invocation (1 ephemeral workspace = 1 dedicated server process), and avoids cross-session state leaks when evaluating multiple repositories concurrently.
- **Pre-loop RAG warmup + dirty-flag invalidation:** Pre-initializing `CodeIndex` inside `run_stdio()` right before starting the JSON-RPC stdio event loop keeps `mcp_server` imports lightweight for CLI/tests while preventing heavy native imports (`qdrant_client`/`grpc`/`onnxruntime`) from contending with active stdio pipes on Windows; setting `_index_dirty = True` inside `apply_patch` guarantees post-patch searches never return stale code.
- **Strict `protect_tests=True` enforcement at the MCP boundary:** Enforcing "don't edit tests" only in a prompt is fragile; enforcing it inside the MCP server's `apply_patch` tool provides a hard security guarantee against reward hacking.

### 4. Bugs/Issues Hit & How They Were Fixed
- **`runpy` `RuntimeWarning` on `python -m mcp_server.server`:** Eagerly importing `mcp_server.server` inside `mcp_server/__init__.py` caused Python's `runpy` to warn that the module was already in `sys.modules`. Removed the eager import from `__init__.py`.
- **`run_pytest` deadlocking MCP stdio on Windows (`stdin` handle inheritance):** Spawning `subprocess.run(["python", "-m", "pytest", ...])` without `stdin=subprocess.DEVNULL` caused the child pytest process on Windows to inherit the MCP server's JSON-RPC `stdin` pipe handle, stalling stdio tool responses. Adding `stdin=subprocess.DEVNULL` fixed `run_pytest` immediately.
- **Lazy `qdrant_client` import deadlocking inside active `FastMCP` stdio loop:** Importing `qdrant_client` inside the `search_code` tool handler while `anyio` was actively wrapping `sys.stdin` stalled `CallToolRequest` on Windows. Warming `self._ensure_index()` inside `run_stdio()` *before* entering `self.mcp.run(transport="stdio")` eliminated the deadlock and made `search_code` respond in ~10ms.
- **`pytest` captured stderr vs. `stdio_client`:** Passing `errlog=open(os.devnull, "w")` to `stdio_client` avoided clashes with pytest's `EncodedFile` capture wrapper.
- **`ruff` `SIM108` lint warning:** Simplified the `if/else` path resolution in `resolve_confined_path` to a concise ternary expression so `ruff check` passes with zero warnings.

### 5. Interview Talking Points
1. *"I built a custom FastMCP server over stdio that exposes five repo-debugging tools (`list_files`, `search_code`, `read_file`, `apply_patch`, `run_pytest`) with three defense-in-depth layers: canonical path confinement (`Path.resolve().relative_to()`), a `protect_tests` anti-reward-hacking guard, and a strict 15-second subprocess timeout."*
2. *"Instead of mutating the target repo during trial-and-error cycles, every run operates inside an isolated temporary clone with `reset()` and `diff_against_source()`; changes only touch the user's repo after HITL approval."*
3. *"While integration-testing MCP stdio on Windows, I debugged two subtle pipe-concurrency bugs: child `pytest` subprocesses inheriting the MCP server's JSON-RPC `stdin` pipe (fixed with `stdin=subprocess.DEVNULL`), and heavy native imports (`qdrant_client`) contending with `anyio`'s stdio wrapper (fixed by pre-warming the index before entering `mcp.run(transport='stdio')`)."*

---

## Milestone 4: Cyclic LangGraph Agent + Durable HITL (`agent/`)

### 1. What Was Built
- `agent/state.py`:
  - Pydantic v2 structured output schemas: `BugDiagnosis`, `PatchEdit`, `CodePatch`, and `ReflectionAnalysis`.
  - Typed `AgentState(TypedDict)` tracking repo/sandbox paths, RAG hits, source contexts, diffs, pytest results, attempt counter (`max_attempts=3`), `attempt_history`, `reflection_notes`, HITL decision, `final_status`, `trace_events`, and accumulated `token_usage`.
- `agent/prompts.py`:
  - Grounded `PATCH_SYSTEM_PROMPT` & `build_patch_user_prompt()` (feeding issue report, AST RAG hits, raw source files for verbatim snippet copying, and prior failed diff + traceback + reflection on retries).
  - `REFLECTION_SYSTEM_PROMPT` & `build_reflection_user_prompt()` for surgical traceback analysis.
- `agent/graph.py`:
  - Model-agnostic `create_llm()` factory supporting `ChatGoogleGenerativeAI` (`gemini-2.5-flash`) as primary and `ChatOllama` (`qwen2.5-coder:7b`) via `.env` switch.
  - `MCPToolBridge` + `open_mcp_bridge()` built on **`langchain-mcp-adapters`** (`MultiServerMCPClient` + `load_mcp_tools(session)`), keeping a single warm stdio MCP session alive for the whole run.
  - `build_repomedic_graph()`: LangGraph v1.0 cyclic `StateGraph` with 7 nodes (`locate_bug`, `generate_patch`, `run_tests`, `reflect_and_retry`, `human_approval`, `finalize`, `escalate_failure`), conditional routing on `tests_passed` & `attempt < max_attempts`, and LangGraph `interrupt()` for Human-in-the-Loop approval.
  - Durable persistence via `AsyncSqliteSaver` keyed by `thread_id`, plus `run_repomedic()`, `resume_repomedic(thread_id, decision)`, and `get_thread_state(thread_id)`. Temp sandboxes are preserved while `AWAITING_APPROVAL` and cleaned up automatically after `approve`/`reject`.
- `tests/test_agent_graph.py`: 4 offline CI tests using a deterministic `FakeStructuredLLM` covering: (1) multi-attempt retry loop + durable SQLite HITL pause/approve verifying the target repo passes `pytest` after resume, (2) HITL reject discarding sandbox edits cleanly, (3) 3-attempt failure escalation generating a structured report, and (4) full end-to-end execution through real `langchain-mcp-adapters` + FastMCP stdio server in dry-run eval mode.

### 2. Core Concepts Explained Simply
- **Cyclic `StateGraph` vs. Linear Chains:** A linear LangChain pipeline (`Prompt -> LLM -> Output`) runs once and hopes for the best. A LangGraph `StateGraph` lets edges loop *backward* (`run_tests -> reflect_and_retry -> generate_patch`) conditioned on real execution state (`tests_passed == False` and `attempt < max_attempts`). That closed feedback loop turns a guesser into a self-correcting engineer.
- **Structured Outputs (`with_structured_output(..., include_raw=True)`):** Forces the LLM to return validated JSON conforming to Pydantic schemas (`CodePatch`, `ReflectionAnalysis`) rather than free-form markdown code blocks that break regex parsers — while `include_raw=True` lets us capture exact `usage_metadata` token counts for evaluation.
- **Durable Checkpointing (`AsyncSqliteSaver`) & `interrupt()` HITL:** When tests pass, the `human_approval` node calls LangGraph's `interrupt(payload)`. Execution suspends immediately and persists the entire graph state to SQLite under `thread_id`. Even if the CLI exits or Streamlit reruns, calling `graph.ainvoke(Command(resume="approve"), config)` restores the exact state and completes `finalize`.

### 3. Architecture & Design Trade-Offs
- **Clean sandbox reset on every retry (`sandbox.reset()`):** Stacking Attempt 2 edits on top of a partially broken Attempt 1 file frequently causes snippet-matching errors and compounding regressions. Resetting the sandbox to clean source while passing Attempt 1's diff + pytest traceback + reflection into Attempt 2 keeps snippet matching reliable and diffs clean.
- **Keeping `test_*.py` out of Attempt 1 context:** In `locate_bug`, RepoMedic intentionally retrieves only production source files and `ISSUE.md`. This prevents leaking unit-test answers on Attempt 1 and makes the `Pass@1 -> Pass@3` reflection lift an authentic measure of traceback-driven debugging.
- **Persistent MCP session vs. per-tool-call spawn:** Using `async with client.session("repomedic") as session: tools = await load_mcp_tools(session)` spawns our FastMCP server once per run instead of respawning Python + Qdrant on every tool call.

### 4. Bugs/Issues Hit & How They Were Fixed
- **Content-block normalization for `langchain-mcp-adapters >= 0.3`:** Newer versions of `langchain-mcp-adapters` can return tool outputs either as plain strings or as lists of content block dicts (`[{"type": "text", "text": "..."}]`). Adding `_extract_tool_text()` normalized both shapes seamlessly on the first test run.
- **Preserving sandboxes across HITL restarts:** A naive `finally: sandbox.cleanup()` would delete the temp directory as soon as `interrupt()` paused the run, leaving nothing to copy on `resume_repomedic()`. We track `keep_sandbox = bool(snapshot.interrupts)` and clean up the temp folder inside `resume_repomedic()` after `finalize` completes.

### 5. Interview Talking Points
1. *"I modeled debugging as a cyclic LangGraph v1.0 `StateGraph` (`locate_bug -> generate_patch -> run_tests -> reflect_and_retry -> human_approval -> finalize`) with an explicit `escalate_failure` terminal state after 3 retries so the agent never loops infinitely."*
2. *"Human-in-the-Loop isn't a blocking `input()` prompt — it uses LangGraph's native `interrupt()` backed by `AsyncSqliteSaver` keyed on `thread_id`, so a paused diff review survives process restarts and resumes cleanly from both CLI and Streamlit via `Command(resume=...)`."*
3. *"The entire agent graph is unit-tested offline in CI with a scripted `FakeStructuredLLM`, including an end-to-end test over real `langchain-mcp-adapters` and our stdio FastMCP server, so regressions in retry routing or HITL durability are caught without burning API credits."*

---

## Milestone 5: Quantitative Benchmark Evaluation (`evals/`)

### 1. What Was Built
- `evals/run_eval.py`:
  - Automated Pass@1 vs. Pass@3 evaluation harness discovering all 10 tasks under `benchmarks/buggy_tasks/`.
  - Runs each task end-to-end through the **real FastMCP stdio server**, **AST-aware Qdrant + FastEmbed Code RAG**, and **cyclic LangGraph `StateGraph`** with `auto_approve=True` and `write_back_on_approve=False` (keeping benchmark source files pristine).
  - Measures per-task and aggregate Pass@1, Pass@3, cyclic reflection lift (`+%`), mean attempts, mean latency, token usage (`input`/`output`/`total`), and per-attempt failure tails; renders a `rich` table and persists structured output to `evals/results.json`.
- `evals/results.json`: Real, unedited benchmark run on **`gemini/gemini-3.5-flash-lite`** across all 10 tasks:
  - **Pass@1 (single-shot):** `5 / 10` (**50.0%**) — `task_01`, `task_05`, `task_06`, `task_07`, `task_09`
  - **Pass@3 (cyclic reflection):** `7 / 10` (**70.0%**) — rescued `task_02_currency_rounding` and `task_04_mutable_default` on Attempt 2
  - **Cyclic Reflection Lift:** **`+20.0%` absolute** (**+40% relative lift** over single-shot)
  - **Mean Attempts:** `1.5` | **Mean Latency:** `48.83s` | **Total Tokens:** `54,902` (`5,490.2` avg/task)
- Default model alignment: Updated `.env.example`, `agent/graph.py`, and `evals/run_eval.py` default Gemini model to `gemini-3.5-flash-lite` after the Gemini API returned `404 NOT_FOUND` for `gemini-2.5-flash` on new keys.

### 2. Core Concepts Explained Simply
- **Pass@1 vs. Pass@k (Execution-Based Evaluation):** `Pass@1` measures how often the agent fixes a bug on its very first patch before seeing any test failure feedback. `Pass@3` measures how often it succeeds within 3 cyclic attempts after inspecting real `pytest` tracebacks and reflecting. The delta (`Pass@3 - Pass@1 = +20.0%`) directly isolates the value added by LangGraph's cyclic reflection loop over a one-shot LLM call.
- **Failure-Mode Taxonomy:** Not all failures are equal! Separating *reasoning/edge-case misses* (`task_03`), *tool/patch formatting errors* (`task_10`'s `original_snippet not found`), and *infrastructure/API errors* (`task_08`'s HTTP `503 UNAVAILABLE`) tells an engineering team exactly where to invest next.

### 3. Architecture & Design Trade-Offs
- **Dry-run eval isolation (`write_back_on_approve=False`):** Eval runs verify full patch generation, MCP tool execution, and passing `pytest` inside isolated temp sandboxes without mutating `benchmarks/buggy_tasks/`, so repeated experiments remain apples-to-apples reproducible.
- **Real MCP + FastEmbed in evals vs. mocked shortcuts:** Running the benchmark through the actual stdio FastMCP server and ONNX embeddings captures realistic end-to-end latency and tool-interface failure modes (like exact snippet-matching failures on `task_10`) rather than an idealized harness.
- **Honest reporting over cherry-picking:** Recording the real `503 UNAVAILABLE` on `task_08` and the real snippet-matching error on `task_10` instead of hiding them provides concrete evidence for v2 improvements (exponential backoff for 503s and AST-symbol / fuzzy-indentation patch application).

### 4. Bugs/Issues Hit & How They Were Fixed
- **`gemini-2.5-flash` returned `404 NOT_FOUND` for new API keys:** Google's API error explicitly recommended `gemini-3.5-flash-lite` and warned that `temperature` is ignored for fixed-sampling models. Listed available Flash models via `google-genai`, updated the default to `gemini-3.5-flash-lite`, and removed the redundant `temperature` override for Gemini.
- **`ExceptionGroup` masking root cause in eval error reporting:** Because `anyio`/`mcp` wraps exceptions inside `BaseExceptionGroup`, printing `str(exc)` hid the underlying `GoogleModelNotFoundError`/`GoogleAPIError`. Added `_unwrap_exception()` in `evals/run_eval.py` so real root errors are surfaced cleanly in both console logs and `results.json`.
- **Empirical Failure Analysis from `results.json`:**
  - *Rescued by reflection (`+20%` lift):* On `task_02_currency_rounding`, Attempt 1 used `ROUND_HALF_UP` without importing it (`NameError`); Attempt 2 read the traceback, added the import, and passed 6/6. On `task_04_mutable_default`, Attempt 1 passed 4/5 tests; Attempt 2 read the 1 failing assertion (external list mutation) and passed 5/5.
  - *Remaining failures:* `task_03_lru_eviction` passed 4/5 tests on all 3 attempts (missed one subtle TTL boundary condition); `task_10_json_validator` hit `original_snippet not found` on Attempts 1 and 3 (3/4 passed on Attempt 2); `task_08_csv_parser` hit a transient Gemini `503 UNAVAILABLE` spike.

### 5. Interview Talking Points
1. *"On my 10-task benchmark with `gemini-3.5-flash-lite` running through the real FastMCP server and Qdrant Code RAG, cyclic traceback reflection lifted accuracy from 50% Pass@1 to 70% Pass@3 (+20 percentage points, a 40% relative gain) at an average of 1.5 attempts per task."*
2. *"A concrete example of reflection working: on `task_02_currency_rounding`, Attempt 1 introduced a `NameError` by forgetting to import `ROUND_HALF_UP`, and on `task_04_mutable_default`, Attempt 1 missed caller-side list aliasing — in both cases, inspecting the real `pytest` traceback inside `reflect_and_retry` produced a 100% passing fix on Attempt 2."*
3. *"Error analysis on the 3 failures pointed directly to high-leverage v2 engineering upgrades: (1) exponential backoff on LLM 503 spikes (`task_08`), (2) AST-symbol or whitespace-tolerant patching to eliminate `original_snippet not found` errors (`task_10`), and (3) richer traceback context for subtle boundary bugs (`task_03`)."*

---

## Milestone 6: Interactive Streamlit UI, Rich CLI & Docker (`app/` + `Dockerfile`)

### 1. What Was Built
- `app/cli.py` (wired as the `repomedic` console script in `pyproject.toml`):
  - `repomedic list-tasks`: Renders a formatted `rich` table of all 10 built-in buggy benchmark tasks and their issue headlines.
  - `repomedic fix <task_or_repo_path>`: Streams live LangGraph node updates (`locate_bug`, `generate_patch`, `run_tests`, `reflect_and_retry`, `human_approval`), renders syntax-highlighted unified diffs (`rich.syntax.Syntax`), diagnosis, and verified sandbox `pytest` output, and prompts for interactive HITL review (`approve` / `reject` / `later`). Choosing `later` leaves the session durably persisted in SQLite and prints the exact resume command.
  - `repomedic resume <thread_id> --decision approve|reject`: Resumes a paused LangGraph `interrupt()` checkpoint from a brand-new process.
  - Built-in safety guard: defaults to `--dry-run` when targeting `benchmarks/buggy_tasks/` unless `--allow-benchmark-overwrite` is explicitly passed.
- `app/streamlit_app.py`:
  - Full interactive web console with two primary tabs:
    - **Live Debugging Agent:** Choose any of the 10 benchmark tasks or a custom local repo path, configure LLM provider (`gemini`/`ollama`), model, max retries, MCP toggle, and dry-run safety; watch live LangGraph node streaming (`st.status`); inspect **LangGraph Node Trace**, **AST Code RAG Hits** (table + expandable code chunks), and **Attempt History & Pytest Tracebacks**; and click **Approve & Apply Patch** or **Reject & Discard** to resume the durable SQLite `interrupt()` checkpoint via `resume_repomedic()`.
    - **Benchmark Results:** Loads `evals/results.json` to display live KPI metrics (Pass@1, Pass@3, cyclic lift, mean attempts, latency) and the per-task breakdown table.
- `Dockerfile` & `.dockerignore`:
  - Slim Python 3.12 image using `uv sync --frozen --no-dev` for fast, reproducible container builds, exposing port `8501` for Streamlit and supporting CLI overrides via `docker run --env-file .env repomedic repomedic fix ...`.
- Minor hygiene improvement in `mcp_server/sandbox.py`: Added `-W ignore::pytest.PytestDeprecationWarning` to `run_pytest` so sandboxed pytest tracebacks remain crisp and free of plugin noise.

### 2. Core Concepts Explained Simply
- **Event Streaming (`graph.astream(..., stream_mode="updates")`):** Rather than freezing the UI for 30+ seconds while the agent loops, LangGraph streams each node's state delta as soon as that node completes. Both the Rich CLI and Streamlit subscribe to `on_node_update` so users watch `locate_bug -> generate_patch -> run_tests -> reflect_and_retry` unfold live.
- **Stateless Web UI + Stateful Graph Checkpointing:** Streamlit reruns the entire Python script from top to bottom on every button click. Because LangGraph persists the paused graph state inside SQLite (`AsyncSqliteSaver`) keyed by `thread_id`, clicking **Approve** or **Reject** simply invokes `Command(resume=decision)` against the SQLite DB without losing state or re-running the LLM.

### 3. Architecture & Design Trade-Offs
- **Protecting built-in benchmarks by default in both CLI and UI:** Letting a user casually demo RepoMedic on `task_01_pagination` and click "Approve" would permanently fix the benchmark task and break future evaluations unless protected. Defaulting `dry_run=True` for built-in benchmark tasks (while defaulting `dry_run=False` for custom user repositories) gives safe live demos out of the box.
- **Single-stage `python:3.12-slim` + `uv` Docker build:** Copying `uv` from the official `ghcr.io/astral-sh/uv` image and running `uv sync --frozen --no-dev` guarantees bit-for-bit parity with `uv.lock` while keeping the Dockerfile minimal and readable.

### 4. Bugs/Issues Hit & How They Were Fixed
- **Plugin deprecation noise in sandboxed pytest output:** During Milestone 5 evals, temp sandboxes lacked the root `pyproject.toml`, causing `pytest-asyncio` to append a 5-line `PytestDeprecationWarning` to every pytest run. Adding `-W ignore::pytest.PytestDeprecationWarning` in `SandboxWorkspace.run_pytest` keeps LLM traceback prompts and UI logs clean.

### 5. Interview Talking Points
1. *"Because Streamlit reruns the script on every interaction, naive in-memory agent loops break on HITL buttons. Pairing Streamlit with LangGraph's `interrupt()` + `AsyncSqliteSaver` makes Approve/Reject buttons stateless HTTP triggers that resume the exact persisted `thread_id`."*
2. *"Both the Rich CLI (`repomedic fix` / `repomedic resume`) and Streamlit UI share the exact same `run_repomedic` / `resume_repomedic` orchestration layer with `stream_mode='updates'`, demonstrating clean separation between agent core and presentation."*
3. *"The CLI supports leaving an HITL session paused (`later`) and resuming from a completely separate terminal process via `repomedic resume <thread_id> --decision approve`, proving durable execution end-to-end."*

---

## Milestone 7: Portfolio Polish (`README.md` & `docs/INTERVIEW_GUIDE.md`)

### 1. What Was Built
- `README.md`: Complete portfolio showcase featuring:
  - End-to-end Mermaid architecture diagram illustrating the cyclic LangGraph `StateGraph`, `AsyncSqliteSaver` HITL `interrupt()`, `langchain-mcp-adapters`, custom FastMCP stdio server, AST Code RAG, and isolated sandbox.
  - Real measured Pass@1 (`50.0%`) vs. Pass@3 (`70.0%`, `+20.0%` lift) benchmark summary and 10-task breakdown table sourced directly from `evals/results.json`.
  - Concrete empirical reflection & failure-mode analysis with a data-driven v2 engineering roadmap.
  - Quickstart, live demo commands (Streamlit, Rich CLI with cross-process HITL resume, Eval runner, Docker), and full repository layout.
- `docs/INTERVIEW_GUIDE.md`: 10 deep Senior/Staff AI Engineer interview questions and structured answers anchored directly to RepoMedic's files, design trade-offs, Windows MCP stdio debugging war stories, and measured benchmark metrics.

### 2. Core Concepts Explained Simply
- **Evidence-Driven Engineering Documentation:** Strong AI engineering portfolios don't just list buzzwords—they pair a clear architecture diagram with *reproducible commands*, *real quantitative metrics*, and *honest failure analysis* showing you understand where an agent breaks and how to engineer the next iteration.

### 3. Architecture & Design Trade-Offs
- **Honest failure taxonomy over vanity benchmarks:** Including the real `503 UNAVAILABLE`, `original_snippet not found`, and TTL boundary edge-case failures directly in `README.md` and `INTERVIEW_GUIDE.md` demonstrates staff-level systems maturity and naturally bridges into v2 architectural discussions during interviews.

### 4. Bugs/Issues Hit & How They Were Fixed
- Verified all repository file references, benchmark metrics, and CLI/Streamlit/Docker commands in `README.md` and `docs/INTERVIEW_GUIDE.md` match the actual codebase and `evals/results.json` 1:1.

### 5. Interview Talking Points
1. *"I maintain both a living build journal (`docs/PROJECT_JOURNAL.md`) and a codebase-grounded interview guide (`docs/INTERVIEW_GUIDE.md`) so every architecture choice—from AST chunking to `stdin=subprocess.DEVNULL` on Windows MCP stdio—is backed by reproducible code and real metrics."*
2. *"Every metric in the README (`50% Pass@1 -> 70% Pass@3`, `+20%` lift, `1.5` mean attempts) comes directly from `evals/results.json` and can be reproduced with one CLI command."*
