"""FastAPI application."""

from __future__ import annotations

import logging
import os
import re
import socket
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import ValidationError

from copilot.ads.seed import seed_if_empty
from copilot.api.ads import register_ads_routes
from copilot.api.chat import register_chat_routes
from copilot.api.uploads import register_upload_routes
from copilot.config import cors_origin_list, get_settings
from copilot.db import apply_migrations, open_pool
from copilot.llm.client import GeminiClient

log = logging.getLogger("uvicorn.error")

HEALTH_TEXT = "I am running."


def health(request: Request) -> PlainTextResponse:
    error = getattr(request.app.state, "startup_error", None)
    if error:
        return PlainTextResponse(error, status_code=500)
    return PlainTextResponse(HEALTH_TEXT)


def register_routes(app: FastAPI) -> None:
    app.add_api_route(
        "/health",
        health,
        methods=["GET"],
        response_class=PlainTextResponse,
    )
    register_upload_routes(app)
    register_chat_routes(app)
    register_ads_routes(app)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.startup_error = None
    pool = None
    saver_cm = None
    stop_worker = None
    worker = None
    try:
        settings = get_settings()
        pool = open_pool(settings.database_url)
        with pool.connection() as conn:
            applied = apply_migrations(conn)
        if applied:
            log.info("applied migrations: %s", ", ".join(applied))
        with pool.connection() as conn:
            inserted = seed_if_empty(conn)
        if inserted:
            log.info("seeded %s ads", inserted)
        app.state.settings = settings
        app.state.pool = pool
        app.state.client = GeminiClient(settings)
        app.state.client.warm()
        from copilot.obs.tracing import setup_tracing

        setup_tracing(settings)
        from langgraph.checkpoint.postgres import PostgresSaver

        from copilot.agent.graph import compile_graph

        saver_cm = PostgresSaver.from_conn_string(settings.database_url)
        saver = saver_cm.__enter__()
        saver.setup()
        app.state.checkpointer = saver
        app.state.graph = compile_graph(saver)
        from copilot.jobs.worker import poll_until

        stop_worker = threading.Event()
        worker = threading.Thread(
            target=poll_until,
            args=(stop_worker, settings, app.state.client, pool),
            kwargs={"worker_id": f"{socket.gethostname()}:{os.getpid()}:api"},
            name="upload-worker",
            daemon=True,
        )
        worker.start()
    except Exception as exc:
        app.state.startup_error = _public_error(exc)
        log.exception("startup failed")
    try:
        yield
    finally:
        if stop_worker is not None:
            stop_worker.set()
        if worker is not None:
            worker.join(timeout=30)
        if saver_cm is not None:
            saver_cm.__exit__(None, None, None)
        if pool is not None:
            pool.close()


def _public_error(exc: Exception) -> str:
    text = re.sub(r"postgres(?:ql)?://\S+", "postgresql://***", str(exc))
    text = re.sub(r"(?i)(password|secret|api[_ ]?key)\s*[=:]\s*\S+", r"\1=***", text)
    if "host 'db'" in text or 'host "db"' in text:
        return (
            "Startup failed: DATABASE_URL is not set. "
            "Add Postgres on Railway and set DATABASE_URL to its connection string. "
            "The database has to provide the vector extension."
        )
    return f"Startup failed: {text[:400]}"


def create_app() -> FastAPI:
    app = FastAPI(title="Creative Copilot", lifespan=lifespan)

    @app.middleware("http")
    async def reject_until_ready(request: Request, call_next):
        error = getattr(request.app.state, "startup_error", None)
        if error and request.url.path != "/health":
            return JSONResponse(
                status_code=503,
                content={"error": {"code": "starting", "message": error}},
            )
        return await call_next(request)

    # Added last so it stays outside the startup guard and still stamps CORS on a 503.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["x-copilot-visitor"],
    )
    register_routes(app)
    return app


def _cors_origins() -> list[str]:
    default = (
        "http://localhost:5173,http://localhost:8080,https://creative-copilot-project.vercel.app"
    )
    try:
        raw = get_settings().cors_origins
    except ValidationError:
        raw = default
    return cors_origin_list(raw) or cors_origin_list(default)


app = create_app()
