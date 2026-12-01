FROM python:3.13-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Dependencies first, to benefit from layer caching.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

COPY agent/ agent/
COPY backend/ backend/

# Shared image: the API runs by default; the future worker will use another command.
CMD ["uv", "run", "--no-sync", "uvicorn", "backend.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
