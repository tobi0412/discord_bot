# syntax=docker/dockerfile:1

# Runtime image for the Discord multi-agent assistant.
# Installs uv into a slim CPython 3.12 base so the container resolves exactly
# what `uv.lock` pins, matching the local `uv sync` developer workflow.
FROM python:3.12-slim-bookworm

# Install the same package manager used locally.
RUN pip install --no-cache-dir uv

# uv: compile bytecode for faster startup and copy files into the image layer
# (hardlinks do not work across the build cache mount).
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

# Install third-party dependencies first so this layer is cached until the
# lockfile changes, not on every source edit.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-install-project --no-dev

# Install the project itself (provides the discord-bot* console scripts).
COPY . .
RUN uv sync --frozen --no-dev

# Put the project venv on PATH so `discord-bot`, `discord-bot-migrate`, and
# `discord-bot-seed-subject` resolve without the `uv run` prefix.
ENV PATH="/app/.venv/bin:$PATH"

# Default process: the live Discord bot. The migrate/seed services override this.
CMD ["discord-bot"]
