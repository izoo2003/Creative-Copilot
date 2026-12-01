"""Queue a PDF or text file and report its status."""

from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse

from copilot.jobs.queue import enqueue_upload, fetch_upload, list_uploads
from copilot.obs.usage import embed_totals
from copilot.uploads.validate import UploadRejected, clean_conversation_id, validate_upload

_DEFAULT_LIMIT = 20 * 1024 * 1024
_MISSING = {"error": {"code": "not_found", "message": "That upload is not here."}}


def register_upload_routes(app: FastAPI) -> None:
    app.add_exception_handler(UploadRejected, _rejected)

    @app.post("/api/uploads", status_code=202, response_model=None)
    async def create_upload(
        request: Request,
        file: UploadFile = File(...),
        conversation_id: str | None = Form(None),
    ) -> dict:
        content = await file.read()
        accepted = validate_upload(file.filename, content, max_bytes=_byte_limit(request))
        conversation = clean_conversation_id(conversation_id)
        with request.app.state.pool.connection() as conn:
            document_id = enqueue_upload(
                conn,
                user_id=_demo_user(request),
                filename=accepted.filename,
                kind=accepted.kind,
                mime=accepted.mime,
                content=accepted.content,
                conversation_id=conversation,
                max_attempts=_max_attempts(request),
            )
        return {"document_id": document_id, "status": "queued"}

    @app.get("/api/uploads", response_model=None)
    def list_user_uploads(request: Request) -> list[dict]:
        with request.app.state.pool.connection() as conn:
            uploads = list_uploads(conn, _demo_user(request))
            _attach_embed_cost(conn, uploads)
        return uploads

    @app.get("/api/uploads/{document_id}", response_model=None)
    def get_upload(document_id: str, request: Request) -> dict | JSONResponse:
        parsed = _parse_id(document_id)
        if parsed is None:
            return JSONResponse(status_code=404, content=_MISSING)
        with request.app.state.pool.connection() as conn:
            payload = fetch_upload(conn, parsed, _demo_user(request))
            if payload is None:
                return JSONResponse(status_code=404, content=_MISSING)
            _attach_embed_cost(conn, [payload])
        return payload


def _attach_embed_cost(conn, uploads: list[dict]) -> None:
    totals = embed_totals(conn, [item["document_id"] for item in uploads])
    for item in uploads:
        found = totals.get(item["document_id"], {})
        item["embed_tokens"] = found.get("embed_tokens", 0)
        item["embed_cost_usd"] = found.get("embed_cost_usd", 0.0)


def _rejected(_request: Request, exc: UploadRejected) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": exc.code, "message": exc.message}},
    )


def _byte_limit(request: Request) -> int:
    override = getattr(request.app.state, "max_upload_bytes", None)
    if isinstance(override, int) and not isinstance(override, bool) and override > 0:
        return override
    settings = getattr(request.app.state, "settings", None)
    if settings is not None:
        return settings.max_upload_mb * 1024 * 1024
    return _DEFAULT_LIMIT


def _demo_user(request: Request) -> str:
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        return "demo"
    return settings.demo_user_id


def _max_attempts(request: Request) -> int:
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        return 3
    return settings.job_max_attempts


def _parse_id(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None
