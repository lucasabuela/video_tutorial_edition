# The API image and CI use these same files. The digest fixes their exact content.
FROM mwader/static-ffmpeg:8.0@sha256:415a41fa3167b890b9703d20bd0f00bf1e9dab8a4b6c27fef1445b2bf5f1ab4a AS static-ffmpeg

FROM scratch AS ffmpeg
COPY --from=static-ffmpeg /ffmpeg /ffprobe /

FROM python:3.13-slim AS backend

COPY --from=ffmpeg /ffmpeg /ffprobe /usr/local/bin/
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Dependencies first, to benefit from layer caching.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

COPY alembic.ini ./
COPY agent/ agent/
COPY backend/ backend/

CMD ["uv", "run", "--no-sync", "uvicorn", "backend.api.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM backend AS worker
COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker
COPY experiments/editing_agent/ experiments/editing_agent/
CMD ["uv", "run", "--no-sync", "python", "-m", "backend.worker.pilot"]

FROM backend AS api
