# RepoMedic — Technical Interview Guide (10 Deep Questions & Ideal Answers)

> Every answer below is anchored directly to RepoMedic's actual source files, architecture decisions, debugging war stories, and measured Pass@1 vs. Pass@3 benchmark results (`evals/results.json`).

---

## Q1. Why did you build RepoMedic as a cyclic LangGraph `StateGraph` instead of a linear LangChain pipeline or an unconstrained ReAct agent loop?

**Ideal Answer:**
A linear LangChain LCEL chain (`Retrieve -> Prompt -> Patch`) is strictly single-shot: if the generated patch introduces a missing import or misses an edge case, the pipeline terminates with broken code. On the other hand, an unconstrained ReAct loop gives the LLM arbitrary tool freedom without explicit retry budgets, structured reflection phases, or durable approval boundaries—making it prone to aimless tool thrashing and non-deterministic costs.

In [`agent/graph.py`](../agent/graph.py), RepoMedic models debugging as an explicit **finite-state cyclic graph**:
`locate_bug -> generate_patch -> run_tests -> [conditional router]`:
- If `tests_passed == True`, route to `human_approval` (LangGraph `interrupt()`).
- If `tests_passed == False` and `attempt < max_attempts`, route to `reflect_and_retry` (structured `ReflectionAnalysis` + clean `sandbox.reset()`) and loop back to `generate_patch`.
- If `attempt >= max_attempts`, route to `escalate_failure` to emit a structured markdown failure report.

This architecture gave us a measurable **+20.0% absolute lift** (50% Pass@1 → 70% Pass@3 on `gemini-3.5-flash-lite`) while strictly capping worst-case spend at 3 attempts.

---

## Q2. How does your custom MCP server work under the hood, and what security boundaries does it enforce?

**Ideal Answer:**
[`mcp_server/server.py`](../mcp_server/server.py) implements a custom **FastMCP** server (`repomedic-pytest-mcp`) running over **JSON-RPC 2.0 stdio transport**, consumed by the LangGraph agent via `langchain-mcp-adapters` (`MultiServerMCPClient` + `load_mcp_tools(session)`). It exposes 5 tools: `list_files`, `search_code`, `read_file`, `apply_patch`, and `run_pytest`.

Because executing LLM-generated edits and tests is inherently untrusted, [`mcp_server/sandbox.py`](../mcp_server/sandbox.py) enforces **four defense-in-depth boundaries**:
1. **Isolated Copy-on-Write Sandbox (`SandboxWorkspace`):** Every run clones the target repo into a temporary directory (`repomedic_sandbox_*`); the real target repo is never mutated during trial-and-error cycles.
2. **Canonical Path Confinement (`resolve_confined_path`):** Resolves every requested path via `Path.resolve()` and asserts `resolved.relative_to(root)`, blocking `../` traversal, nested escapes, and absolute paths outside the sandbox with `PathConfinementError`.
3. **Anti-Reward-Hacking Guard (`protect_tests=True`):** Hard-blocks `apply_patch` from modifying `test_*.py` or `*_test.py` files at the tool layer rather than relying solely on prompt instructions.
4. **Strict Subprocess Timeout & Output Truncation (`run_pytest`):** Runs `pytest` with a hard 15-second timeout (`exit_code=124` on `TimeoutExpired`) and truncates stdout/stderr to 4,000 characters to prevent context-window flooding.

---

## Q3. Why did you choose AST-aware chunking + hybrid Qdrant/FastEmbed retrieval instead of standard fixed-size character chunking?

**Ideal Answer:**
Fixed-size chunking (e.g., 500 chars with 50-char overlap) routinely slices Python functions in half, separating a function's signature and docstring from its body and losing enclosing class names. In [`rag/ast_chunker.py`](../rag/ast_chunker.py), I used Python's stdlib `ast.parse()` to split code strictly along syntax boundaries:
- Top-level functions and async functions become standalone chunks starting at their earliest decorator line (`_node_start_line`).
- Classes emit a compact **class header chunk** plus individual **`ClassName.method_name`** chunks with exact 1-indexed `start_line` and `end_line` metadata.
- Malformed files with `SyntaxError` degrade gracefully to a `"module"` chunk instead of crashing indexing.

For retrieval in [`rag/code_index.py`](../rag/code_index.py), pure dense embeddings handle natural-language bug reports well (*"timezone conversion alters instant"*), while sparse lexical matching dominates exact identifiers (*`split_bill`*, *`TTLLRUCache.put`*). I fused Qdrant cosine similarity (using local ONNX `BAAI/bge-small-en-v1.5` via `FastEmbedder`, cached via `@lru_cache`) with a camelCase/snake_case-aware lexical scorer (`0.7 * semantic + 0.3 * lexical` + exact symbol match bonus).

---

## Q4. Walk me through how durable Human-in-the-Loop (HITL) works in LangGraph v1.0 and how it survives process restarts or Streamlit reruns.

**Ideal Answer:**
A naive HITL implementation uses `input("Approve? ")` inside a running loop, which breaks in web apps (like Streamlit, where every button click reruns the script) and loses all progress if the process restarts.

In [`agent/graph.py`](../agent/graph.py), the graph is compiled with **`AsyncSqliteSaver`** (`langgraph-checkpoint-sqlite`) keyed by a unique `thread_id`. When `run_tests` passes, the `human_approval` node calls LangGraph's `interrupt({...})` with a structured payload containing the diagnosis, unified diff, and verified `pytest` output.
- LangGraph immediately checkpoints the entire `AgentState` to SQLite and returns control to the caller (`status="AWAITING_APPROVAL"`).
- Crucially, `run_repomedic()` checks `bool(snapshot.interrupts)` and preserves the temporary sandbox directory (`keep_sandbox = True`) rather than deleting it in `finally`.
- Hours later—or in a brand-new CLI process (`repomedic resume <thread_id> --decision approve`) or Streamlit button callback—`resume_repomedic()` reopens the SQLite checkpointer and invokes `graph.ainvoke(Command(resume=decision), config)`. Only `human_approval -> finalize` runs (no LLM or MCP server needed), applying the verified sandbox patch to `repo_path` on approval (or discarding it on rejection) and cleaning up the temp directory.

---

## Q5. Why does `reflect_and_retry` reset the sandbox cleanly before Attempt 2 instead of patching on top of Attempt 1's modified files?

**Ideal Answer:**
In early agent designs, applying Attempt 2 edits on top of a partially broken Attempt 1 file causes two compounding failure modes:
1. **Regressive drift:** Broken helper edits from Attempt 1 stay behind and interfere with Attempt 2's reasoning.
2. **Diff & snippet complexity:** The agent has to track a moving baseline instead of producing one clean, minimal diff against the original repository.

In [`agent/graph.py`](../agent/graph.py), `reflect_and_retry` runs a dedicated structured `ReflectionAnalysis` on Attempt 1's diff + `pytest` traceback, calls `sandbox.reset()` to restore the clean original source, re-reads fresh source files via MCP `read_file`, and passes the prior failed diff + traceback + reflection into Attempt 2. That guarantees every retry produces a clean, self-contained patch against the true repository baseline.

---

## Q6. Tell me about the toughest real systems bug you hit while building RepoMedic and how you diagnosed it.

**Ideal Answer:**
While integration-testing our FastMCP stdio server on Windows (`tests/test_mcp_sandbox.py`), `list_tools`, `list_files`, and `read_file` succeeded in milliseconds, but `run_pytest` and `search_code` silently deadlocked inside `CallToolRequest`!

I isolated the two root causes systematically by tracing each tool call over stdio:
1. **Child subprocess `stdin` handle inheritance (`run_pytest`):** `subprocess.run(["python", "-m", "pytest", ...])` inherited the MCP server's JSON-RPC `stdin` pipe handle on Windows when `stdin` wasn't explicitly redirected. Adding `stdin=subprocess.DEVNULL` in [`mcp_server/sandbox.py`](../mcp_server/sandbox.py) fixed `run_pytest` immediately.
2. **Heavy native import contention inside `anyio` stdio (`search_code`):** Lazily importing `qdrant_client` inside the `search_code` tool handler while `anyio.wrap_file(sys.stdin)` was actively running contended with stdio pipes on Windows. Pre-warming `self._ensure_index()` inside `RepoMedicMCPServer.run_stdio()` right *before* entering `self.mcp.run(transport="stdio")` eliminated the deadlock completely and dropped `search_code` latency to ~10ms.

---

## Q7. How did you design your benchmark to make Pass@1 vs. Pass@3 genuinely meaningful instead of artificially inflated?

**Ideal Answer:**
Three deliberate evaluation choices kept [`benchmarks/buggy_tasks/`](../benchmarks/buggy_tasks/) and [`evals/run_eval.py`](../evals/run_eval.py) honest:
1. **No solution hints in source code:** None of the 10 buggy modules contain `# BUG:` comments; the agent receives only realistic symptom reports (`ISSUE.md`).
2. **Test isolation on Attempt 1:** `locate_bug` intentionally excludes `test_*.py` files from the initial context so Attempt 1 cannot read unit-test assertions directly—it must reason from source + docstrings + `ISSUE.md`, and only sees real `pytest` tracebacks if Attempt 1 fails.
3. **Subtle multi-edge-case tasks + deterministic clocks:** Tasks like `task_02_currency_rounding` (commercial `ROUND_HALF_UP` + penny remainder distribution), `task_03_lru_eviction` (LRU + TTL expiry via `FakeClock`), `task_06_graph_cycle` (diamond DAG 3-color DFS), `task_08_csv_parser` (RFC-4180 quotes/newlines), and `task_10_json_validator` (`isinstance(True, int)`) naturally expose single-shot blind spots while remaining deterministic and sub-second to execute.

---

## Q8. Walk through your real benchmark results—where did cyclic reflection help, and where did the agent still fail?

**Ideal Answer:**
On `gemini/gemini-3.5-flash-lite` running through the live FastMCP stdio server (`evals/results.json`):
- **Pass@1:** `5/10 (50.0%)`
- **Pass@3:** `7/10 (70.0%)` (**+20.0% absolute / +40% relative lift**, `1.50` mean attempts, `48.83s` mean latency, `54,902` total tokens)

**Rescued by cyclic reflection:**
- `task_02_currency_rounding`: Attempt 1 forgot to import `ROUND_HALF_UP` from `decimal` (`NameError` on 5/6 tests); `reflect_and_retry` saw the traceback and Attempt 2 passed **6/6**.
- `task_04_mutable_default`: Attempt 1 passed 4/5 tests but missed defensive copying of caller-supplied lists; seeing the 1 failing assertion let Attempt 2 pass **5/5**.

**Failure taxonomy on the 3 unresolved tasks:**
- *Infrastructure failure (`task_08_csv_parser`):* Transient Gemini `503 UNAVAILABLE` spike during high demand.
- *Tool-interface failure (`task_10_json_validator`):* Passed 3/4 tests on Attempt 2, but Attempts 1 & 3 hit `original_snippet not found` due to whitespace/multi-hunk drift on a long function.
- *Reasoning edge-case failure (`task_03_lru_eviction`):* Passed 4/5 tests across all 3 attempts but missed one TTL boundary condition.

---

## Q9. How did you design the codebase for provider portability and fast offline CI testing?

**Ideal Answer:**
Two clean abstractions decouple RepoMedic from external cloud services:
1. **Model-Agnostic Factory (`create_llm` in [`agent/graph.py`](../agent/graph.py)):** Switching between `ChatGoogleGenerativeAI` and local `ChatOllama` is a single `.env` change (`LLM_PROVIDER=ollama`), and both work with LangChain's `.with_structured_output(schema, include_raw=True)` so token usage accounting and Pydantic validation behave identically.
2. **Protocol-Based Dependency Injection (`Embedder` + `FakeStructuredLLM`):**
   - [`rag/code_index.py`](../rag/code_index.py) accepts any `Embedder`, using `FastEmbedder` in production and a zero-network deterministic `HashEmbedder` in unit tests (plus `allow_fallback=True` for air-gapped environments).
   - [`tests/test_agent_graph.py`](../tests/test_agent_graph.py) injects a scripted `FakeStructuredLLM` to deterministically test the multi-attempt retry loop, `escalate_failure`, SQLite HITL pause/approve/reject durability, and real `langchain-mcp-adapters` + FastMCP stdio execution—all 13 tests pass offline in ~20s with zero API cost.

---

## Q10. Based on your empirical error analysis, what are the top 3 upgrades you would build for RepoMedic v2?

**Ideal Answer:**
Every v2 upgrade maps directly to a measured failure mode from `evals/results.json`:
1. **Resilient LLM Call Wrapper (fixes `task_08` 503 errors):** Wrap `_invoke_structured()` with `tenacity` exponential backoff + jitter specifically on transient HTTP `429` / `503` errors, with optional automatic fallback to a secondary model/provider.
2. **AST-Symbol & Fuzzy-Whitespace Patching (fixes `task_10` snippet drift):** Augment `apply_patch` with an `apply_symbol_patch(path, symbol_name, new_source)` tool leveraging our existing AST chunker's exact `(start_line, end_line)` spans—so the LLM doesn't have to reproduce 40 lines of verbatim context to replace a single function cleanly.
3. **Model Escalation & Enriched Failure Context on Final Retry (fixes `task_03` stubborn edge cases):** On Attempt 3 (only triggered for the ~30% of tasks that fail Attempts 1–2), run `pytest --tb=long -vv` for richer assertion diffs and route Attempt 3 to a stronger reasoning model (tiered routing: Flash-Lite for Attempts 1–2, Pro/Flash for Attempt 3) to maximize Pass@3 while keeping median cost low.
