FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/

WORKDIR /app

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY backend/src ./src
COPY backend/migrations ./migrations
RUN uv sync --frozen --no-dev

# The public Railway domain targets 8080. Compose sets PORT=8000 so local stays on 8000.
ENV PORT=8080
EXPOSE 8080

CMD uv run --frozen --no-dev uvicorn copilot.api.app:app --host 0.0.0.0 --port ${PORT}
