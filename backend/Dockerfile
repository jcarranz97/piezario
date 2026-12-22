# syntax=docker/dockerfile:1
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

# git clones a linked catalog repository (the worker's sync job);
# unsquashfs unpacks a slicer release an admin installs (FR-318).
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates squashfs-tools \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

ARG GIT_SHA=dev
ENV GIT_SHA=${GIT_SHA}

RUN useradd --system --uid 10001 --no-create-home piezario \
    && mkdir -p /data/files /work \
    && chown 10001:10001 /data/files /work
ENV MEDIA_ROOT=/data/files WORK_DIR=/work
USER 10001

EXPOSE 8000

# Migrations run separately (an init container in the chart, or
# `docker compose run backend alembic upgrade head` locally).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
