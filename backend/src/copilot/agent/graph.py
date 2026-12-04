"""LangGraph loop: load context, choose tools, then check the answer."""

from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from typing import Annotated, Any
from uuid import uuid4

from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict

from copilot.agent.memory import list_ready_documents
from copilot.agent.model import message_from_turn, messages_for_model, read_model_turn, to_contents
from copilot.agent.prompts import STEP_LIMIT, build_system_instruction, citation_feedback
from copilot.agent.tools import (
    execute_tool,
    gemini_tools,
    renumber_passages,
    search_tool_text,
    tool_json,
)
from copilot.agent.verify import review_answer
from copilot.ads.seed import karachi_today
from copilot.obs.spans import session_scope, span, trace_id_hex
from copilot.obs.tracing import tracing_enabled
from copilot.obs.usage import scope_cost, usage_scope


class AgentState(TypedDict, total=False):
    messages: Annotated[list, add_messages]
    today: str
    ready_documents: list[dict]
    last_ad_result: dict | None
    tool_rounds: int
    passages: list[dict]
    sql: list[str]
    tools_used: list[str]
    unmatched_numbers: list[str]
    input_tokens: int
    output_tokens: int
    citation_feedback: str | None
    citation_retried: bool
    answer: str
    citations: list[dict]
    steps: list[dict]
    evidence: dict


def compile_graph(checkpointer):
    """The compiled graph. The checkpointer is what survives a restart."""
    builder = StateGraph(AgentState)
    builder.add_node("load_context", load_context)
    builder.add_node("agent", agent)
    builder.add_node("tools", tools)
    builder.add_node("verify", verify)
    builder.add_edge(START, "load_context")
    builder.add_edge("load_context", "agent")
    builder.add_conditional_edges(
        "agent",
        route_after_agent,
        {"tools": "tools", "verify": "verify"},
    )
    builder.add_edge("tools", "agent")
    builder.add_conditional_edges(
        "verify",
        route_after_verify,
        {"agent": "agent", "end": END},
    )
    return builder.compile(checkpointer=checkpointer)


def load_context(state: AgentState, config: RunnableConfig) -> dict:
    """Refresh the date and the ready files. Keep the ad ids from the checkpoint."""
    with span("load_context"):
        configurable = config["configurable"]
        return {
            "today": karachi_today().isoformat(),
            "ready_documents": list_ready_documents(configurable["conn"], configurable["user_id"]),
            "last_ad_result": state.get("last_ad_result"),
            "tool_rounds": 0,
            "passages": [],
            "sql": [],
            "tools_used": [],
            "unmatched_numbers": [],
            "input_tokens": 0,
            "output_tokens": 0,
            "citation_feedback": None,
            "citation_retried": False,
            "answer": "",
            "citations": [],
            "steps": [],
        }


def agent(state: AgentState, config: RunnableConfig) -> dict:
    with span("agent"):
        configurable = config["configurable"]
        max_rounds = int(configurable.get("max_rounds", 5))
        allow_tools = state.get("tool_rounds", 0) < max_rounds and not state.get("citation_feedback")
        try:
            turn = _call_model(
                configurable["client"],
                state,
                allow_tools=allow_tools,
                history_turns=_history_turns(configurable.get("settings")),
            )
        except Exception:
            if allow_tools:
                raise
            return _tokens(
                state,
                {"messages": [AIMessage(content=STEP_LIMIT, id=str(uuid4()))]},
                input_tokens=0,
                output_tokens=0,
            )
        if not allow_tools and turn.calls:
            text = turn.text.strip() or STEP_LIMIT
            message = AIMessage(content=text, id=str(uuid4()))
        else:
            message = message_from_turn(turn)
        return _tokens(
            state,
            {"messages": [message]},
            input_tokens=turn.input_tokens,
            output_tokens=turn.output_tokens,
        )


def tools(state: AgentState, config: RunnableConfig) -> dict:
    with span("tools"):
        return _run_tools(state, config)


def _run_tools(state: AgentState, config: RunnableConfig) -> dict:
    configurable = config["configurable"]
    last = state["messages"][-1]
    messages: list[ToolMessage] = []
    tools_used = list(state.get("tools_used") or [])
    sql = list(state.get("sql") or [])
    passages = list(state.get("passages") or [])
    steps = list(state.get("steps") or [])
    last_ad = state.get("last_ad_result")
    today = date.fromisoformat(state["today"])
    for call in last.tool_calls:
        name = call["name"]
        args = dict(call.get("args") or {})
        payload = execute_tool(
            name,
            args,
            conn=configurable["conn"],
            client=configurable["client"],
            settings=configurable["settings"],
            user_id=configurable["user_id"],
            today=today,
        )
        tools_used.append(name)
        if name == "query_ad_data":
            if payload.get("sql"):
                sql.append(payload["sql"])
            if payload.get("ad_ids"):
                last_ad = {
                    "ad_ids": list(payload["ad_ids"]),
                    "metric": payload.get("metric"),
                    "order": payload.get("order"),
                    "period": payload.get("period"),
                }
            steps.append(_ad_step(args, payload))
            content = tool_json({key: value for key, value in payload.items() if key != "sql"})
        elif name == "search_documents":
            numbered = renumber_passages(payload.get("passages") or [], len(passages) + 1)
            passages.extend(numbered)
            steps.append(_search_step(args, payload, numbered))
            content = search_tool_text(payload, numbered)
        else:
            steps.append({"tool": name, "arguments": _arguments(args), "error": payload.get("error")})
            content = tool_json(payload)
        messages.append(ToolMessage(content=content, tool_call_id=call["id"], name=name))
    update: dict[str, Any] = {
        "messages": messages,
        "tool_rounds": state.get("tool_rounds", 0) + 1,
        "tools_used": tools_used,
        "sql": sql,
        "passages": passages,
        "steps": steps,
    }
    if last_ad is not None:
        update["last_ad_result"] = last_ad
    return update


def verify(state: AgentState) -> dict:
    with span("verify") as current:
        last = state["messages"][-1]
        original = last.content if isinstance(last.content, str) else str(last.content or "")
        passages = list(state.get("passages") or [])
        review = review_answer(original, passages, _grounded(state))
        current.set_attribute("verify.invalid_cites", ", ".join(review.invalid_cites))
        current.set_attribute("verify.unmatched_numbers", ", ".join(review.unmatched_numbers))
        if review.invalid_cites and not state.get("citation_retried"):
            valid = [passage["cite_id"] for passage in passages]
            hidden = {
                "citation_retried": True,
                "citation_feedback": citation_feedback(review.invalid_cites, valid),
            }
            if getattr(last, "id", None):
                hidden["messages"] = [AIMessage(content="", id=last.id)]
            return hidden
        evidence = {
            "steps": list(state.get("steps") or []),
            "unmatched_numbers": review.unmatched_numbers,
        }
        turn = {
            "citations": review.citations,
            "tools_used": list(state.get("tools_used") or []),
            "sql": list(state.get("sql") or []),
            "trace_id": trace_id_hex(),
            "evidence": evidence,
        }
        update: dict[str, Any] = {
            "answer": review.answer,
            "citations": review.citations,
            "unmatched_numbers": review.unmatched_numbers,
            "evidence": evidence,
            "citation_feedback": None,
            "messages": [_stamped(last, review.answer, turn)],
        }
        return update


def route_after_agent(state: AgentState) -> str:
    last = state["messages"][-1]
    if getattr(last, "tool_calls", None):
        return "tools"
    return "verify"


def route_after_verify(state: AgentState) -> str:
    if state.get("citation_feedback"):
        return "agent"
    return "end"


def run_turn(
    graph,
    conn,
    client,
    settings,
    conversation_id: str,
    message: str,
    user_id: str,
    pool=None,
) -> dict:
    """One user message. The trace id and the cost cover this turn."""
    started = time.perf_counter()
    trace_id = None
    cost = None
    with _turn_scope(pool, conversation_id):
        with _turn_trace(conversation_id) as current:
            result = graph.invoke(
                {"messages": [("user", message)]},
                config={
                    "configurable": {
                        "thread_id": conversation_id,
                        "conn": conn,
                        "client": client,
                        "settings": settings,
                        "user_id": user_id,
                        "max_rounds": settings.agent_max_tool_rounds,
                    },
                    "recursion_limit": 40,
                },
            )
            cost = scope_cost()
            if current is not None and current.is_recording() and cost is not None:
                current.set_attribute("cost_usd", float(cost))
            if current is not None:
                trace_id = trace_id_hex()
    latency_ms = int((time.perf_counter() - started) * 1000)
    return {
        "answer": result.get("answer") or "",
        "citations": result.get("citations") or [],
        "tools_used": result.get("tools_used") or [],
        "sql": result.get("sql") or [],
        "trace_id": trace_id,
        "usage": {
            "input_tokens": result.get("input_tokens") or 0,
            "output_tokens": result.get("output_tokens") or 0,
            "latency_ms": latency_ms,
            "cost_usd": _money(cost),
        },
        "unmatched_numbers": result.get("unmatched_numbers") or [],
        "evidence": result.get("evidence") or {"steps": [], "unmatched_numbers": []},
        "last_ad_result": result.get("last_ad_result"),
    }


@contextmanager
def _turn_scope(pool, conversation_id: str):
    if pool is None:
        yield
        return
    with usage_scope(pool=pool, conversation_id=conversation_id, document_id=None, node="agent"):
        yield


@contextmanager
def _turn_trace(conversation_id: str):
    if not tracing_enabled():
        yield None
        return
    with session_scope(conversation_id):
        with span("chat.turn", **{"session.id": conversation_id}) as current:
            yield current


def _money(cost: Decimal | None):
    if cost is None:
        return None
    return float(cost.quantize(Decimal("0.000001")))


def visible_messages(messages: list) -> list[dict]:
    """User and assistant text. Tool traffic stays in the checkpoint."""
    visible: list[dict] = []
    for message in messages:
        role = getattr(message, "type", None)
        if role == "human":
            visible.append({"role": "user", "content": _content(message)})
        elif role == "ai" and not getattr(message, "tool_calls", None):
            text = _content(message)
            if text:
                visible.append(_assistant_view(message, text))
    return visible


def _assistant_view(message, text: str) -> dict:
    item = {"role": "assistant", "content": text}
    turn = (getattr(message, "additional_kwargs", None) or {}).get("turn")
    if not isinstance(turn, dict):
        return item
    item["citations"] = list(turn.get("citations") or [])
    item["tools_used"] = list(turn.get("tools_used") or [])
    item["sql"] = list(turn.get("sql") or [])
    item["trace_id"] = turn.get("trace_id")
    evidence = turn.get("evidence")
    if isinstance(evidence, dict):
        item["evidence"] = evidence
    return item


_AD_ARGUMENTS = (
    "metric",
    "period",
    "start",
    "end",
    "order",
    "limit",
    "ad_ids",
    "format",
    "campaign",
    "group_by",
)


def _ad_step(args: dict, payload: dict) -> dict:
    return {
        "tool": "query_ad_data",
        "arguments": _arguments(args, _AD_ARGUMENTS),
        "period": payload.get("period"),
        "sql": payload.get("sql"),
        "rows": list(payload.get("rows") or []),
        "error": payload.get("error"),
    }


def _search_step(args: dict, payload: dict, passages: list[dict]) -> dict:
    return {
        "tool": "search_documents",
        "arguments": _arguments(args, ("query", "document_ids")),
        "query": str(args.get("query") or ""),
        "abstained": bool(payload.get("no_relevant_passages")),
        "message": payload.get("message"),
        "passages": [_passage_view(passage) for passage in passages],
        "error": payload.get("error"),
    }


def _passage_view(passage: dict) -> dict:
    return {
        "cite_id": passage.get("cite_id"),
        "document_name": passage.get("document_name"),
        "page_start": passage.get("page_start"),
        "page_end": passage.get("page_end"),
        "section_title": passage.get("section_title"),
        "text": passage.get("text") or "",
    }


def _arguments(args: dict, keys: tuple[str, ...] | None = None) -> dict:
    chosen = keys or tuple(args)
    kept: dict[str, Any] = {}
    for key in chosen:
        value = args.get(key)
        if value is None or value == "" or value == []:
            continue
        kept[key] = value
    return kept


def _stamped(last, answer: str, turn: dict) -> AIMessage:
    """Keep the thought signature and attach what the page shows under the answer."""
    extra = dict(getattr(last, "additional_kwargs", None) or {})
    extra["turn"] = turn
    message_id = getattr(last, "id", None)
    if message_id:
        return AIMessage(content=answer, id=message_id, additional_kwargs=extra)
    return AIMessage(content=answer, additional_kwargs=extra)


def _history_turns(settings) -> int:
    value = getattr(settings, "agent_history_turns", 4)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return 4
    return value


def _call_model(client, state: AgentState, *, allow_tools: bool, history_turns: int = 4):
    contents = to_contents(
        messages_for_model(state.get("messages") or [], history_turns=history_turns)
    )
    if not contents:
        from google.genai import types

        contents = [types.Content(role="user", parts=[types.Part(text="")])]
    result = client.generate(
        contents,
        system_instruction=build_system_instruction(state),
        tools=gemini_tools() if allow_tools else None,
    )
    return read_model_turn(result.value)


def _grounded(state: AgentState) -> str:
    chunks: list[str] = []
    for message in state.get("messages") or []:
        if isinstance(message, ToolMessage):
            chunks.append(_content(message))
    return "\n".join(chunks)


def _tokens(state: AgentState, update: dict, *, input_tokens: int, output_tokens: int) -> dict:
    update["input_tokens"] = (state.get("input_tokens") or 0) + input_tokens
    update["output_tokens"] = (state.get("output_tokens") or 0) + output_tokens
    return update


def _content(message) -> str:
    content = getattr(message, "content", "")
    if isinstance(content, str):
        return content
    return str(content or "")
