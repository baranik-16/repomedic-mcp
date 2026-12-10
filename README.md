# 🩺 RepoMedic — Autonomous Cyclic Code-Fixing Agent with a Custom Pytest MCP Server

**RepoMedic** is a cyclic, self-correcting software debugging agent that localizes bugs via **AST-aware Code RAG** (`ast` + Qdrant + FastEmbed), edits code and runs `pytest` through a custom sandboxed **Model Context Protocol (MCP)** server (`FastMCP` over stdio), loops on real tracebacks up to 3 times inside a **LangGraph v1.0** `StateGraph`, and pauses for durable **Human-in-the-Loop (HITL)** diff approval (`interrupt()` + `AsyncSqliteSaver`) before applying verified patches.

---

## Key Capabilities

- **Custom Sandboxed Pytest MCP Server (`mcp_server/`):** Built with the official `mcp` Python SDK (`FastMCP`, stdio JSON-RPC transport) exposing 5 tools: `list_files`, `search_code`, `read_file`, `apply_patch`, and `run_pytest`. Enforces canonical path confinement (`Path.resolve().relative_to()`), anti-reward-hacking test protection (`protect_tests=True`), unique-snippet unified diffs, isolated temporary repo clones, and strict 15-second `pytest` timeouts.
- **AST-Aware Hybrid Code RAG (`rag/`):** Parses Python source files via `ast.parse()` into function, class header, and `Class.method` chunks with exact decorator-inclusive line ranges, indexed into local **Qdrant** + **FastEmbed** (`BAAI/bge-small-en-v1.5`) fused with camelCase/snake_case-aware lexical scoring (70/30 weighting + exact symbol bonus).
- **Cyclic LangGraph v1.0 Agent + Durable HITL (`agent/`):** Connected to the MCP server via `langchain-mcp-adapters`, using Pydantic v2 structured outputs (`CodePatch`, `ReflectionAnalysis`), clean sandbox resets on retry, `AsyncSqliteSaver` checkpointing keyed by `thread_id`, and `interrupt()` pause/resume across process restarts.
- **Model-Agnostic LLM Layer:** Primary Google Gemini (`langchain-google-genai`, default `gemini-3.5-flash-lite`) with a one-line `.env` switch to local Ollama (`langchain-ollama`, e.g. `qwen2.5-coder:7b` / `qwen2.5:3b`).
- **Quantitative Benchmark Harness (`evals/`):** Automated Pass@1 vs. Pass@3 evaluation across 10 self-contained buggy Python tasks (`benchmarks/buggy_tasks/`).
- **Interactive Web UI, Rich CLI & Docker (`app/`, `Dockerfile`):** Streamlit live debugging console with HITL Approve/Reject buttons, Rich CLI (`repomedic fix` / `repomedic resume`), and a `uv`-based container image.

---

## System Architecture

```mermaid
flowchart TD
    User["User / CLI / Streamlit UI"] --> Start(["START"])
    Start --> Locate["locate_bug (MCP: list_files, search_code, read_file)"]
    Locate --> Patch["generate_patch (Structured CodePatch -> MCP apply_patch)"]
    Patch --> Tests["run_tests (MCP: run_pytest with 15s timeout)"]
    Tests --> Router{"tests_passed?"}

    Router -- "Yes" --> HITL["human_approval (LangGraph interrupt + SqliteSaver)"]
    Router -- "No and attempt < max_attempts" --> Reflect["reflect_and_retry (ReflectionAnalysis + sandbox.reset)"]
    Reflect --> Patch
    Router -- "No and attempt >= max_attempts" --> Escalate["escalate_failure (Structured 3-Attempt Report)"]

    HITL -- "Command(resume='approve')" --> Finalize["finalize (apply_to_target -> RESOLVED)"]
    HITL -- "Command(resume='reject')" --> FinalizeRej["finalize (discard sandbox -> REJECTED)"]
    Finalize --> Done(["END"])
    FinalizeRej --> Done
    Escalate --> Done

    subgraph MCP["Custom FastMCP Stdio Server (mcp_server/server.py)"]
        direction LR
        Tools["list_files | search_code | read_file | apply_patch | run_pytest"]
        RAG["AST Chunker + Qdrant + FastEmbed"]
        Sandbox["Isolated Temp Sandbox + Path Confinement"]
        Tools --- RAG
        Tools --- Sandbox
    end

    Locate -. "JSON-RPC stdio" .-> MCP
    Patch -. "JSON-RPC stdio" .-> MCP
    Tests -. "JSON-RPC stdio" .-> MCP
```

---

## Quantitative Evaluation Results (Pass@1 vs. Pass@3)

All numbers below were measured directly by `python -m evals.run_eval --provider gemini --model gemini-3.5-flash-lite --max-attempts 3` and saved verbatim in [`evals/results.json`](evals/results.json), running end-to-end through the real FastMCP stdio server and AST Code RAG index (zero mocked tools, zero test-file edits, dry-run sandbox isolation).

### Summary Metrics (`gemini/gemini-3.5-flash-lite`, `max_attempts=3`, `mcp=True`)

| Metric | Measured Result |
| :--- | :--- |
| **Pass@1 (Single-Shot Baseline)** | **5 / 10 (50.0%)** |
| **Pass@3 (Cyclic Reflection Agent)** | **7 / 10 (70.0%)** |
| **Cyclic Reflection Lift** | **+20.0% absolute (+40% relative lift)** |
| **Mean Attempts per Task** | **1.50** |
| **Mean Latency per Task** | **48.83 s** |
| **Total Token Usage (10 Tasks)** | **54,902 tokens** (5,490.2 avg/task) |

### Per-Task Breakdown

| Task | Bug Category | Pass@1 | Pass@3 | Attempts | Latency (s) | Tokens | Final Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `task_01_pagination` | Off-by-one offsets & ceiling division | YES | YES | 1 | 74.30 | 1,954 | `RESOLVED` |
| `task_02_currency_rounding` | `Decimal` `ROUND_HALF_UP` & split remainder | NO | **YES** | 2 | 52.97 | 10,453 | `RESOLVED` *(rescued on Attempt 2)* |
| `task_03_lru_eviction` | LRU ordering + TTL boundary eviction | NO | NO | 3 | 100.28 | 12,492 | `FAILED` *(4/5 tests passed)* |
| `task_04_mutable_default` | Shared mutable defaults & deep copy | NO | **YES** | 2 | 21.57 | 6,830 | `RESOLVED` *(rescued on Attempt 2)* |
| `task_05_datetime_tz` | Timezone instant preservation & overlap | YES | YES | 1 | 15.51 | 1,851 | `RESOLVED` |
| `task_06_graph_cycle` | 3-color DFS on diamond DAGs & topo sort | YES | YES | 1 | 23.99 | 2,038 | `RESOLVED` |
| `task_07_rate_limiter` | Sliding window expiry & rejection isolation | YES | YES | 1 | 38.45 | 2,165 | `RESOLVED` |
| `task_08_csv_parser` | RFC-4180 quoted CSV state machine | NO | NO | 0 | 117.17 | 0 | `ERROR` *(Gemini HTTP 503)* |
| `task_09_merge_intervals` | Nested/touching merge & free-slot clipping | YES | YES | 1 | 12.33 | 2,229 | `RESOLVED` |
| `task_10_json_validator` | Python `bool`-is-`int` trap & nested paths | NO | NO | 3 | 31.75 | 14,890 | `FAILED` *(snippet match drift)* |

### Empirical Reflection & Failure Analysis

1. **How Cyclic Reflection Delivered +20% Lift:**
   - **`task_02_currency_rounding`:** On Attempt 1, the model refactored billing logic to `Decimal(..., ROUND_HALF_UP)` but forgot to add `ROUND_HALF_UP` to `from decimal import Decimal`, triggering a `NameError` across 5 tests. After inspecting the `pytest` traceback in `reflect_and_retry`, Attempt 2 added the import and passed **6/6** tests.
   - **`task_04_mutable_default`:** Attempt 1 fixed mutable defaults (`[]`/`{}`) and `deepcopy` on `clone_task`, passing 4/5 tests, but missed defensive copying of caller-provided tag lists. Reading the 1 failing assertion in Attempt 1's traceback let Attempt 2 pass **5/5** tests.
2. **Root Causes of the 3 Remaining Failures (v2 Engineering Roadmap):**
   - **Transient Provider 503 (`task_08_csv_parser`):** Hit `GoogleAPIError: 503 UNAVAILABLE` during peak demand → *v2 fix:* exponential-backoff retry wrapper specifically for HTTP 429/503 responses.
   - **Exact-Snippet Patch Drift (`task_10_json_validator`):** Passed 3/4 tests on Attempt 2, but Attempts 1 & 3 failed `apply_patch` with `original_snippet not found` on long multi-hunk edits → *v2 fix:* AST-symbol replacement or whitespace-normalized fuzzy patch matching.
   - **Persistent Subtle Edge Case (`task_03_lru_eviction`):** Consistently passed 4/5 tests across all 3 attempts while missing one TTL boundary condition (`now >= expires_at` vs. `now > expires_at` / `ttl <= 0`) → *v2 fix:* pass failing test assertion lines alongside `pytest --tb=short` or escalate to a stronger reasoning model on Attempt 3.

---

## Quickstart

### 1. Clone & Install Dependencies (`uv`)
```bash
git clone https://github.com/baranik-16/repomedic-mcp.git
cd repomedic-mcp
uv sync --extra dev
```

### 2. Configure Environment (`.env`)
```bash
cp .env.example .env
```
Edit `.env` to set either Google Gemini (primary) or local Ollama:
```env
# Option A: Google Gemini
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_real_key_here
GEMINI_MODEL=gemini-3.5-flash-lite

# Option B: Local Ollama (zero API keys)
# LLM_PROVIDER=ollama
# OLLAMA_MODEL=qwen2.5-coder:7b
```

### 3. Run Offline Unit & MCP Integration Tests
```bash
uv run pytest tests/ -v
uv run ruff check .
```

---

## Live Demo Instructions

### Option 1: Interactive Streamlit Web UI (Recommended Demo)
```bash
uv run streamlit run app/streamlit_app.py
```
1. Pick any of the 10 buggy tasks (or enter a custom local Python repo path) in the sidebar.
2. Click **Run RepoMedic Agent** and watch each LangGraph node (`locate_bug` → `generate_patch` → `run_tests` → `reflect_and_retry` → `human_approval`) stream live.
3. Inspect the **AST Code RAG Hits**, **Attempt History & Pytest Tracebacks**, and **Proposed Unified Diff**.
4. Click **Approve & Apply Patch** or **Reject & Discard** to resume the durable LangGraph SQLite `interrupt()`.
5. Open the **Benchmark Results** tab to explore `evals/results.json`.

### Option 2: Rich CLI (with Durable Cross-Process HITL Resume)
```bash
# List all 10 built-in buggy tasks
uv run repomedic list-tasks

# Run RepoMedic interactively (dry-run by default on built-in benchmarks)
uv run repomedic fix task_02_currency_rounding

# If you select "later" at the HITL prompt, resume from a brand-new terminal:
uv run repomedic resume <thread_id> --decision approve
```

### Option 3: Re-Run the 10-Task Pass@1 vs. Pass@3 Benchmark
```bash
uv run python -m evals.run_eval --provider gemini --model gemini-3.5-flash-lite --max-attempts 3
# Or locally with Ollama:
uv run python -m evals.run_eval --provider ollama --model qwen2.5-coder:7b --max-attempts 3
```

### Option 4: Run via Docker
```bash
docker build -t repomedic .
docker run --rm -p 8501:8501 --env-file .env repomedic
```

---

## Repository Structure

```text
repomedic-mcp/
├── pyproject.toml                # uv / hatchling config, CLI entrypoint, pytest & ruff settings
├── Dockerfile & .dockerignore    # Reproducible Python 3.12 container image
├── .env.example                  # Safe configuration template (Gemini + Ollama)
├── rag/
│   ├── ast_chunker.py            # Python ast-based function/method/class chunker with line numbers
│   └── code_index.py             # Qdrant + FastEmbed hybrid semantic/lexical retriever
├── mcp_server/
│   ├── sandbox.py                # Path confinement, temp cloning, unique-snippet diffing, pytest timeout
│   └── server.py                 # Custom FastMCP stdio server (5 tools + protect_tests guard)
├── agent/
│   ├── state.py                  # TypedDict AgentState + Pydantic CodePatch/ReflectionAnalysis schemas
│   ├── prompts.py                # Grounded patch & traceback reflection prompts
│   └── graph.py                  # LangGraph v1.0 cyclic StateGraph + AsyncSqliteSaver + interrupt()
├── benchmarks/
│   └── buggy_tasks/              # 10 realistic buggy Python modules with ISSUE.md & pytest suites
├── evals/
│   ├── run_eval.py               # Automated Pass@1 vs. Pass@3 evaluation harness
│   └── results.json              # Real measured benchmark outputs
├── app/
│   ├── cli.py                    # Rich CLI (`repomedic fix`, `resume`, `list-tasks`)
│   └── streamlit_app.py          # Interactive HITL web app & benchmark explorer
├── tests/
│   ├── test_ast_chunker.py       # AST chunking & Qdrant hybrid retrieval tests
│   ├── test_mcp_sandbox.py       # Path-traversal, timeout, isolation & live stdio MCP tests
│   └── test_agent_graph.py       # Offline cyclic retry, failure escalation & durable HITL tests
└── docs/
    ├── PROJECT_JOURNAL.md        # Living milestone-by-milestone build log & study guide
    └── INTERVIEW_GUIDE.md        # 10 technical interview Q&As tailored to this exact codebase
```

---

## Study & Interview Resources

- **[`docs/PROJECT_JOURNAL.md`](docs/PROJECT_JOURNAL.md):** Milestone-by-milestone engineering log explaining every concept, trade-off, bug fixed, and interview talking point.
- **[`docs/INTERVIEW_GUIDE.md`](docs/INTERVIEW_GUIDE.md):** 10 deep system-design & AI engineering interview questions with structured answers grounded in RepoMedic's actual code and benchmark numbers.
