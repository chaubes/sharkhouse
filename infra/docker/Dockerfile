# Generic image used by every Python service in the workspace.
# The actual command is passed by docker-compose; this image just
# installs the workspace and exposes uv as the runner.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install uv
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /uvx /usr/local/bin/

WORKDIR /app

# Copy workspace manifests first for layer caching.
COPY pyproject.toml uv.lock /app/
COPY packages/ /app/packages/
# Schema SQL is loaded at orchestrator boot via db.ensure_schema().
COPY infra/ /app/infra/

RUN uv sync --frozen --all-packages --no-dev

ENV PATH="/opt/venv/bin:${PATH}"
