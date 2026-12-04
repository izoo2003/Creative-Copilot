"""Turn a Gemini chat response into tool calls and contents."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ModelTurn:
    text: str
    calls: list[ToolCall]
    input_tokens: int
    output_tokens: int
    model_parts: list[dict[str, Any]]


def read_model_turn(response: Any) -> ModelTurn:
    """Read text, function calls, and token counts from a Gemini response."""
    parts = _candidate_parts(response)
    if parts:
        calls, model_parts = _from_parts(parts)
        text = _text_from_parts(parts)
    else:
        calls = _from_function_calls(response)
        model_parts = []
        text = _response_text(response)
    return ModelTurn(
        text=text,
        calls=calls,
        input_tokens=_token(response, "prompt_token_count"),
        output_tokens=_token(response, "candidates_token_count"),
        model_parts=model_parts,
    )


def messages_for_model(messages: list, *, history_turns: int = 4) -> list:
    """Current turn in full. Older turns keep the question and the answer only.

    Tool payloads, SQL, and thought text stay in the checkpoint for the page.
    Sending them again on the next question spends input tokens the model
    already turned into an answer. The current turn stays whole so a function
    call still carries its thought signature.
    """
    if history_turns < 1:
        history_turns = 1
    start = _last_human_index(messages)
    if start < 0:
        return list(messages)
    kept: list = []
    for human, answer in _answered_turns(messages[:start])[-history_turns:]:
        kept.append(human)
        kept.append(answer)
    kept.extend(messages[start:])
    return kept


def to_contents(messages: list) -> list:
    """LangGraph messages become Gemini contents. Tool results stay data."""
    from google.genai import types

    contents: list = []
    index = 0
    while index < len(messages):
        message = messages[index]
        if isinstance(message, HumanMessage):
            contents.append(
                types.Content(role="user", parts=[types.Part(text=_text(message.content))])
            )
            index += 1
            continue
        if isinstance(message, AIMessage):
            parts = _model_parts(types, message)
            if parts:
                contents.append(types.Content(role="model", parts=parts))
            index += 1
            continue
        if isinstance(message, ToolMessage):
            parts = []
            while index < len(messages) and isinstance(messages[index], ToolMessage):
                tool = messages[index]
                fields: dict[str, Any] = {
                    "name": tool.name or "tool",
                    "response": {"output": _text(tool.content)},
                }
                if tool.tool_call_id:
                    fields["id"] = tool.tool_call_id
                parts.append(types.Part(function_response=types.FunctionResponse(**fields)))
                index += 1
            contents.append(types.Content(role="user", parts=parts))
            continue
        index += 1
    return contents


def message_from_turn(turn: ModelTurn) -> AIMessage:
    extra: dict[str, Any] = {}
    if turn.model_parts:
        extra["model_parts"] = turn.model_parts
    return AIMessage(
        content=turn.text,
        tool_calls=[{"id": call.id, "name": call.name, "args": call.args} for call in turn.calls],
        additional_kwargs=extra,
        id=str(uuid4()),
    )


def _model_parts(types: Any, message: AIMessage) -> list:
    stored = (message.additional_kwargs or {}).get("model_parts")
    if stored:
        return [_part_from_stored(types, item) for item in stored]
    parts = []
    text = _text(message.content)
    if text:
        parts.append(types.Part(text=text))
    for call in message.tool_calls or []:
        parts.append(
            types.Part.from_function_call(name=call["name"], args=dict(call.get("args") or {}))
        )
    return parts


def _part_from_stored(types: Any, item: dict[str, Any]):
    signature = _decode_signature(item.get("thought_signature"))
    call = item.get("function_call")
    thought = True if item.get("thought") else None
    if call:
        fields: dict[str, Any] = {
            "name": call.get("name") or "",
            "args": dict(call.get("args") or {}),
        }
        if call.get("id"):
            fields["id"] = call["id"]
        return types.Part(
            function_call=types.FunctionCall(**fields),
            thought=thought,
            thought_signature=signature,
        )
    return types.Part(text=item.get("text") or "", thought=thought, thought_signature=signature)


def _candidate_parts(response: Any) -> list:
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return []
    content = getattr(candidates[0], "content", None)
    return list(getattr(content, "parts", None) or [])


def _from_parts(parts: list) -> tuple[list[ToolCall], list[dict[str, Any]]]:
    calls: list[ToolCall] = []
    stored: list[dict[str, Any]] = []
    for index, part in enumerate(parts, start=1):
        raw = getattr(part, "function_call", None)
        text = getattr(part, "text", None) or ""
        thought = bool(getattr(part, "thought", None))
        signature = _encode_signature(getattr(part, "thought_signature", None))
        if raw is not None:
            name, args, call_id = _call_parts(raw)
            if not name:
                continue
            call_id = call_id or f"call-{index}"
            calls.append(ToolCall(id=call_id, name=name, args=args))
            item = {
                "function_call": {"name": name, "args": args, "id": call_id},
            }
        elif text or thought or signature:
            item = {"text": text}
        else:
            continue
        if thought:
            item["thought"] = True
        if signature:
            item["thought_signature"] = signature
        stored.append(item)
    return calls, stored


def _from_function_calls(response: Any) -> list[ToolCall]:
    calls: list[ToolCall] = []
    for index, raw in enumerate(getattr(response, "function_calls", None) or [], start=1):
        name, args, call_id = _call_parts(raw)
        if not name:
            continue
        calls.append(ToolCall(id=call_id or f"call-{index}", name=name, args=args))
    return calls


def _text_from_parts(parts: list) -> str:
    chunks = []
    for part in parts:
        if getattr(part, "thought", None):
            continue
        if getattr(part, "function_call", None) is not None:
            continue
        text = getattr(part, "text", None)
        if text:
            chunks.append(text)
    return "".join(chunks)


def _encode_signature(value: Any) -> str | None:
    if isinstance(value, bytes) and value:
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, str) and value:
        return value
    return None


def _decode_signature(value: Any) -> bytes | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return base64.b64decode(value)
    except ValueError:
        return None


def _call_parts(raw: Any) -> tuple[str, dict[str, Any], str | None]:
    if isinstance(raw, dict):
        name = raw.get("name") or ""
        args = raw.get("args") or {}
        call_id = raw.get("id")
    else:
        name = getattr(raw, "name", "") or ""
        args = getattr(raw, "args", None) or {}
        call_id = getattr(raw, "id", None)
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {}
    if not isinstance(args, dict):
        args = {}
    return str(name), args, str(call_id) if call_id else None


def _response_text(response: Any) -> str:
    try:
        value = response.text
    except Exception:
        return ""
    return value or ""


def _token(response: Any, name: str) -> int:
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return 0
    if isinstance(usage, dict):
        value = usage.get(name)
    else:
        value = getattr(usage, name, None)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return int(value)


def _last_human_index(messages: list) -> int:
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], HumanMessage):
            return index
    return -1


def _answered_turns(messages: list) -> list[tuple[HumanMessage, AIMessage]]:
    pairs: list[tuple[HumanMessage, AIMessage]] = []
    human: HumanMessage | None = None
    for message in messages:
        if isinstance(message, HumanMessage):
            human = message
            continue
        if not isinstance(message, AIMessage) or message.tool_calls:
            continue
        text = _text(message.content).strip()
        if human is None or not text:
            continue
        pairs.append((human, AIMessage(content=text)))
        human = None
    return pairs


def _text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return str(content)
