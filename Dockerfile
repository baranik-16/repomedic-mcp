FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Install uv for fast, reproducible lockfile installs
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /usr/local/bin/

# Copy dependency manifests first to leverage Docker layer caching
COPY pyproject.toml uv.lock README.md ./
COPY rag/ ./rag/
COPY mcp_server/ ./mcp_server/
COPY agent/ ./agent/
COPY app/ ./app/
COPY evals/ ./evals/
COPY benchmarks/ ./benchmarks/

RUN uv sync --frozen --no-dev

EXPOSE 8501

# Default entrypoint launches the interactive Streamlit HITL web UI.
# Override for CLI usage:
#   docker run --env-file .env repomedic repomedic fix task_01_pagination
CMD ["streamlit", "run", "app/streamlit_app.py", "--server.address=0.0.0.0", "--server.port=8501"]
