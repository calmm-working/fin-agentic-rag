# syntax=docker/dockerfile:1
FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    HF_HOME=/app/.cache/huggingface \
    FIN_AGENT_CONFIG=configs/v3_optimized.yaml

WORKDIR /app

# Install Python dependencies first for better layer caching
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy application source, configs, and scripts
COPY src ./src
COPY configs ./configs
COPY scripts ./scripts
RUN uv sync --frozen --no-dev

# Create non-root user and writable data/cache directories
RUN useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/data/raw /app/data/processed /app/data/index /app/data/traces /app/.cache/huggingface \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000 8501

CMD ["uv", "run", "--no-sync", "uvicorn", "fin_agent.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
