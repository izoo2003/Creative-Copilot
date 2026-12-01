"""Start a conversation and send a message."""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from copilot.agent.graph import run_turn, visible_messages
from copilot.agent.memory import (
    conversation_owned,
    conversation_title,
    create_conversation,
    list_conversations,
    touch_conversation,
)
from copilot.llm.pool import AllKeysRateLimited
from copilot.obs.usage import calls_for_traces, conversation_usage

log = logging.getLogger(__name__)

_MISSING = {"error": {"code": "not_found", "message": "That conversation is not here."}}
_BUSY = {
    "error": {
        "code": "unavailable",
        "message": "The model is busy. Try again in a minute.",
    }
}
_FAILED = {
    "error": {
        "code": "chat_failed",
        "message": "The answer could not be completed.",
    }
}
_MESSAGE_LIMIT = 8000


class MessageBody(BaseModel):
    message: str


def register_chat_routes(app: FastAPI) -> None:
    @app.post("/api/conversations", status_code=201, response_model=None)
    def create(request: Request) -> dict:
        with request.app.state.pool.connection() as conn:
            conversation_id = create_conversation(conn, _demo_user(request))
        return {"id": conversation_id}

    @app.get("/api/conversations", response_model=None)
    def list_user_conversations(request: Request) -> list[dict]:
        with request.app.state.pool.connection() as conn:
            return list_conversations(conn, _demo_user(request))

    @app.post("/api/conversations/{conversation_id}/messages", response_model=None)
    def send_message(conversation_id: str, body: MessageBody, request: Request) -> dict | JSONResponse:
        parsed = _parse_id(conversation_id)
        if parsed is None:
            return JSONResponse(status_code=404, content=_MISSING)
        text = body.message.strip()
        if not text:
            return JSONResponse(
                status_code=400,
                content={"error": {"code": "empty_message", "message": "The message is empty."}},
            )
        if len(text) > _MESSAGE_LIMIT:
            return JSONResponse(
                status_code=400,
                content={"error": {"code": "message_too_long", "message": "That message is too long."}},
            )
        user_id = _demo_user(request)
        with request.app.state.pool.connection() as conn:
            owned = touch_conversation(conn, parsed, user_id, conversation_title(text))
            if not owned:
                return JSONResponse(status_code=404, content=_MISSING)
            try:
                result = run_turn(
                    request.app.state.graph,
                    conn,
                    _client(request),
                    request.app.state.settings,
                    str(parsed),
                    text,
                    user_id,
                    pool=request.app.state.pool,
                )
            except (AllKeysRateLimited, TimeoutError):
                return JSONResponse(status_code=503, content=_BUSY)
            except Exception:
                log.exception("chat failed")
                return JSONResponse(status_code=500, content=_FAILED)
            result.pop("last_ad_result", None)
            _attach_calls(conn, [result])
        return result

    @app.get("/api/conversations/{conversation_id}/messages", response_model=None)
    def get_messages(conversation_id: str, request: Request) -> dict | JSONResponse:
        parsed = _parse_id(conversation_id)
        if parsed is None:
            return JSONResponse(status_code=404, content=_MISSING)
        user_id = _demo_user(request)
        with request.app.state.pool.connection() as conn:
            if not conversation_owned(conn, parsed, user_id):
                return JSONResponse(status_code=404, content=_MISSING)
            snapshot = request.app.state.graph.get_state(
                {"configurable": {"thread_id": str(parsed)}}
            )
            values = snapshot.values or {}
            messages = visible_messages(values.get("messages") or [])
            _attach_calls(conn, messages)
        return {"messages": messages}

    @app.get("/api/conversations/{conversation_id}/usage", response_model=None)
    def get_usage(conversation_id: str, request: Request) -> dict | JSONResponse:
        parsed = _parse_id(conversation_id)
        if parsed is None:
            return JSONResponse(status_code=404, content=_MISSING)
        user_id = _demo_user(request)
        with request.app.state.pool.connection() as conn:
            if not conversation_owned(conn, parsed, user_id):
                return JSONResponse(status_code=404, content=_MISSING)
            return conversation_usage(conn, str(parsed))


def _attach_calls(conn, messages: list[dict]) -> None:
    ids = [message.get("trace_id") for message in messages if message.get("trace_id")]
    grouped = calls_for_traces(conn, ids)
    for message in messages:
        trace_id = message.get("trace_id")
        message["calls"] = grouped.get(trace_id, []) if trace_id else []


def _client(request: Request):
    client = getattr(request.app.state, "client", None)
    if client is not None:
        return client
    from copilot.llm.client import GeminiClient

    client = GeminiClient(request.app.state.settings)
    request.app.state.client = client
    return client


def _demo_user(request: Request) -> str:
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        return "demo"
    return settings.demo_user_id


def _parse_id(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None
