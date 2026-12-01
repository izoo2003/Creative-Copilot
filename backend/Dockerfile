FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/

WORKDIR /app

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/src ./src
COPY backend/migrations ./migrations
RUN uv sync --frozen --no-dev

EXPOSE 8000

# Railway sets PORT (often 8080). Local Compose leaves it unset, so the API stays on 8000.
CMD uv run --frozen --no-dev uvicorn copilot.api.app:app --host 0.0.0.0 --port ${PORT:-8000}
