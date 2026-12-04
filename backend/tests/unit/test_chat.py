"""The agent picks ads, a file, both, or neither, and keeps the last ad ids."""

import re
from types import SimpleNamespace

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver

from copilot.agent.graph import compile_graph, run_turn
from copilot.agent.memory import CHAT_LIMIT, conversation_title, create_conversation, delete_conversation
from copilot.agent.prompts import QUERY_TOOL, SEARCH_TOOL, STEP_LIMIT
from copilot.agent.verify import review_answer
from copilot.api.chat import register_chat_routes
from copilot.api.visitor import COOKIE_NAME, read_visitor, sign_visitor
from copilot.llm.pool import PoolResult

_IDS = ["AD-0001", "AD-0002", "AD-0003", "AD-0004", "AD-0005"]


def test_a_greeting_calls_neither_tool(monkeypatch) -> None:
    calls = _patch(monkeypatch)
    client = _Client(lambda contents, system, tools_on: _text("Hello."))

    result = _ask(client, "Hello")

    assert calls == []
    assert result["tools_used"] == []
    assert result["answer"] == "Hello."
    assert result["trace_id"] is None
    assert result["usage"]["cost_usd"] is None


def test_an_ad_question_uses_only_the_ad_table(monkeypatch) -> None:
    calls = _patch(monkeypatch)
    client = _Client(_ad_then_answer)

    result = _ask(client, "Five best return on spend last month")

    assert [name for name, _args in calls] == ["query_ad_data"]
    assert result["tools_used"] == ["query_ad_data"]
    assert result["sql"] == ["SELECT ad_id FROM ad_metrics"]
    assert "2026-11-01" in result["answer"]


def test_a_file_question_uses_only_search(monkeypatch) -> None:
    calls = _patch(monkeypatch)
    client = _Client(_search_then_answer)

    result = _ask(client, "What does the guide say about voice?")

    assert [name for name, _args in calls] == ["search_documents"]
    assert result["tools_used"] == ["search_documents"]
    assert result["citations"][0]["document_name"] == "guide.txt"
    assert result["citations"][0]["page_start"] == 2
    assert result["citations"][0]["cite_id"] == "C1"
    assert "[C1]" in result["answer"]


def test_a_comparison_calls_both_tools(monkeypatch) -> None:
    calls = _patch(monkeypatch)
    client = _Client(_both_then_answer)

    result = _ask(client, "Do the hooks follow the guide?")

    assert [name for name, _args in calls] == ["query_ad_data", "search_documents"]
    assert result["tools_used"] == ["query_ad_data", "search_documents"]


def test_of_those_five_passes_the_stored_ad_ids(monkeypatch) -> None:
    calls = _patch(monkeypatch)
    client = _Client(_follow_up)
    graph = compile_graph(MemorySaver())
    settings = _settings()

    _ask(client, "Five best return on spend last month", graph=graph, settings=settings, thread="thread-1")
    result = _ask(
        client,
        "Of those five, which had the lowest cost per purchase?",
        graph=graph,
        settings=settings,
        thread="thread-1",
    )

    assert "AD-0001" in client.systems[-1]
    assert calls[1][0] == "query_ad_data"
    assert calls[1][1]["ad_ids"] == _IDS
    assert result["last_ad_result"]["ad_ids"] == ["AD-0001"]
    assert "of those" in QUERY_TOOL
    assert "together with query_ad_data" in SEARCH_TOOL


def test_unknown_citation_is_removed_and_a_real_one_stays() -> None:
    review = review_answer(
        "Spend was 85K and also 999. See [C1] and [C9].",
        [
            {
                "cite_id": "C1",
                "document_name": "guide.txt",
                "page_start": 1,
                "page_end": 3,
                "section_title": "Voice",
                "text": "Write in a calm voice.",
            }
        ],
        "spend 85000",
    )

    assert review.invalid_cites == ["C9"]
    assert "[C9]" not in review.answer
    assert "[C1]" in review.answer
    assert review.citations[0]["document_name"] == "guide.txt"
    assert review.citations[0]["page_end"] == 3
    assert review.citations[0]["snippet"] == "Write in a calm voice."
    assert review.citations[0]["text"] == "Write in a calm voice."
    assert review.citations[0]["section_title"] == "Voice"
    assert review.unmatched_numbers == ["999"]


def test_comma_grouped_numbers_match_the_tool_output() -> None:
    review = review_answer("The spend was 85,000.", [], "85000")

    assert review.unmatched_numbers == []


def test_the_round_cap_stops_the_loop(monkeypatch) -> None:
    calls = _patch(monkeypatch)
    client = _Client(lambda contents, system, tools_on: _calls(_Call("query_ad_data", {"metric": "roas", "period": "last_month"})))

    result = _ask(client, "Keep going", max_rounds=2)

    assert len(calls) == 2
    assert client.tools_offered == [True, True, False]
    assert result["answer"] == STEP_LIMIT


def test_a_bad_citation_is_rewritten_once(monkeypatch) -> None:
    _patch(monkeypatch)
    client = _Client(_bad_cite_then_fix)

    result = _ask(client, "What does the guide say about voice?")

    assert "[C9]" not in result["answer"]
    assert result["citations"][0]["cite_id"] == "C1"
    assert "not in this turn" in client.systems[-1]


def test_the_title_is_the_first_line() -> None:
    assert conversation_title("  hello   there ") == "hello there"
    assert len(conversation_title("word " * 40)) == 80


def test_a_blank_message_is_rejected() -> None:
    app = FastAPI()
    register_chat_routes(app)
    client = TestClient(app)

    empty = client.post(
        "/api/conversations/00000000-0000-0000-0000-000000000001/messages",
        json={"message": "   "},
    )
    missing = client.post("/api/conversations/not-an-id/messages", json={"message": "Hello"})

    assert empty.status_code == 400
    assert empty.json()["error"]["code"] == "empty_message"
    assert missing.status_code == 404


def test_delete_conversation_removes_only_the_owners_row() -> None:
    from uuid import UUID

    kept = _Conn(row=("id",))
    missing = _Conn(row=None)
    conversation_id = UUID("00000000-0000-0000-0000-000000000001")

    assert delete_conversation(kept, conversation_id, "demo") is True
    assert delete_conversation(missing, conversation_id, "other") is False
    assert "DELETE FROM conversations" in kept.sql
    assert "user_id = %(user_id)s" in kept.sql
    assert kept.params == {"id": conversation_id, "user_id": "demo"}


def test_deleting_a_conversation_clears_its_checkpoint(monkeypatch) -> None:
    seen: dict[str, str] = {}

    def _delete(conn, conversation_id, user_id):
        seen["user"] = user_id
        seen["id"] = str(conversation_id)
        return True

    monkeypatch.setattr("copilot.api.chat.delete_conversation", _delete)

    class _Saver:
        def delete_thread(self, thread_id: str) -> None:
            seen["thread"] = thread_id

    app = FastAPI()
    register_chat_routes(app)
    app.state.pool = _Pool()
    app.state.checkpointer = _Saver()
    app.state.settings = _visitor_settings()

    response = TestClient(app).delete(
        "/api/conversations/00000000-0000-0000-0000-000000000001",
        cookies=_visitor_cookie(),
    )

    assert response.status_code == 204
    assert seen["user"] == _VISITOR
    assert seen["id"] == "00000000-0000-0000-0000-000000000001"
    assert seen["thread"] == seen["id"]


def test_deleting_a_missing_conversation_leaves_the_checkpoint(monkeypatch) -> None:
    monkeypatch.setattr("copilot.api.chat.delete_conversation", lambda *args: False)
    called: list[str] = []

    class _Saver:
        def delete_thread(self, thread_id: str) -> None:
            called.append(thread_id)

    app = FastAPI()
    register_chat_routes(app)
    app.state.pool = _Pool()
    app.state.checkpointer = _Saver()
    client = TestClient(app)

    missing = client.delete("/api/conversations/00000000-0000-0000-0000-000000000001")
    bad = client.delete("/api/conversations/not-an-id")

    assert missing.status_code == 404
    assert bad.status_code == 404
    assert called == []


def test_a_signed_cookie_round_trips_and_a_forged_one_does_not() -> None:
    token = sign_visitor(_VISITOR, _VISITOR_SECRET)
    assert read_visitor(token, _VISITOR_SECRET) == _VISITOR
    forged = token[:-1] + ("a" if token[-1] != "a" else "b")
    assert read_visitor(forged, _VISITOR_SECRET) is None
    assert read_visitor(token, "other-secret") is None


def test_a_second_visitor_cannot_open_the_first_chat(monkeypatch) -> None:
    owner = _VISITOR

    def _owned(conn, conversation_id, user_id):
        return str(conversation_id) == "00000000-0000-0000-0000-000000000001" and user_id == owner

    monkeypatch.setattr("copilot.api.chat.conversation_owned", _owned)
    app = FastAPI()
    register_chat_routes(app)
    app.state.pool = _Pool()
    app.state.settings = _visitor_settings()
    app.state.graph = SimpleNamespace(get_state=lambda config: SimpleNamespace(values={"messages": []}))
    client = TestClient(app)
    path = "/api/conversations/00000000-0000-0000-0000-000000000001/messages"

    own = client.get(path, cookies=_visitor_cookie())
    other = client.get(path, cookies=_visitor_cookie("22222222-2222-2222-2222-222222222222"))

    assert own.status_code == 200
    assert other.status_code == 404


def test_a_tampered_cookie_is_replaced(monkeypatch) -> None:
    monkeypatch.setattr("copilot.api.chat.list_conversations", lambda conn, user_id: [])
    app = FastAPI()
    register_chat_routes(app)
    app.state.pool = _Pool()
    app.state.settings = _visitor_settings()
    client = TestClient(app)

    response = client.get(
        "/api/conversations",
        cookies={COOKIE_NAME: f"{_VISITOR}.deadbeef"},
    )

    minted = response.cookies.get(COOKIE_NAME)
    assert response.status_code == 200
    assert read_visitor(minted, _VISITOR_SECRET) not in {None, _VISITOR}
    assert response.headers["x-copilot-visitor"] == minted


def test_the_visitor_header_is_the_same_person(monkeypatch) -> None:
    seen: list[str] = []

    def _list(conn, user_id):
        seen.append(user_id)
        return []

    monkeypatch.setattr("copilot.api.chat.list_conversations", _list)
    app = FastAPI()
    register_chat_routes(app)
    app.state.pool = _Pool()
    app.state.settings = _visitor_settings()
    token = sign_visitor(_VISITOR, _VISITOR_SECRET)

    response = TestClient(app).get("/api/conversations", headers={"x-copilot-visitor": token})

    assert response.status_code == 200
    assert seen == [_VISITOR]
    assert "x-copilot-visitor" not in response.headers


def test_the_sixth_chat_is_refused(monkeypatch) -> None:
    monkeypatch.setattr("copilot.api.chat.create_conversation", lambda conn, user_id: None)
    app = FastAPI()
    register_chat_routes(app)
    app.state.pool = _Pool()
    app.state.settings = _visitor_settings()

    response = TestClient(app).post("/api/conversations", cookies=_visitor_cookie())

    assert response.status_code == 409
    assert response.json()["error"]["message"] == "Delete one first. Five is the maximum."


def test_create_stops_at_five_chats_for_one_visitor() -> None:
    full = _CountingConn(CHAT_LIMIT)
    room = _CountingConn(CHAT_LIMIT - 1)

    assert create_conversation(full, _VISITOR) is None
    assert len(full.statements) == 1
    assert create_conversation(room, _VISITOR) == "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    assert len(room.statements) == 2


def test_older_turns_keep_the_answer_and_drop_the_tool_payload() -> None:
    from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

    from copilot.agent.model import messages_for_model, to_contents

    bulky = "CHUNK " * 400
    thought = "thinking " * 80
    messages = [
        HumanMessage(content="What are the rules?"),
        AIMessage(
            content="",
            tool_calls=[{"id": "1", "name": "search_documents", "args": {"query": "rules"}}],
        ),
        ToolMessage(content=bulky, tool_call_id="1", name="search_documents"),
        AIMessage(
            content="Speak plainly [C1].",
            additional_kwargs={"model_parts": [{"text": thought, "thought": True}]},
        ),
        HumanMessage(content="What colour is the ink?"),
        AIMessage(content="The ink is #1B3A4B."),
        HumanMessage(content="And the voice?"),
        ToolMessage(content="[C2] guide page 2\nSpeak plainly.", tool_call_id="2", name="search_documents"),
    ]
    kept = messages_for_model(messages, history_turns=1)
    blob = "\n".join(str(part) for content in to_contents(kept) for part in content.parts)

    assert bulky not in blob
    assert thought not in blob
    assert "Speak plainly [C1]." not in blob
    assert "The ink is #1B3A4B." in blob
    assert "[C2] guide page 2" in blob
    assert "And the voice?" in blob


def test_a_function_call_keeps_its_thought_signature() -> None:
    from google.genai import types

    from copilot.agent.model import message_from_turn, read_model_turn, to_contents

    part = types.Part(
        function_call=types.FunctionCall(name="query_ad_data", args={"metric": "roas"}),
        thought_signature=b"sig-bytes",
    )
    response = SimpleNamespace(
        candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))],
        usage_metadata=SimpleNamespace(prompt_token_count=1, candidates_token_count=2),
    )

    message = message_from_turn(read_model_turn(response))
    echoed = to_contents([message])[0].parts[0]

    assert echoed.function_call.name == "query_ad_data"
    assert echoed.thought_signature == b"sig-bytes"


def test_the_same_ad_ids_are_there_after_the_saver_reopens(monkeypatch) -> None:
    url = "postgresql://copilot:copilot@localhost:5433/copilot"
    try:
        probe = psycopg.connect(url, connect_timeout=2)
        probe.close()
    except Exception:
        pytest.skip("postgres is not up")
    from uuid import uuid4

    from langgraph.checkpoint.postgres import PostgresSaver

    _patch(monkeypatch)
    client = _Client(_ad_then_answer)
    thread = f"checkpoint-{uuid4()}"
    settings = _settings()
    with PostgresSaver.from_conn_string(url) as saver:
        saver.setup()
        graph = compile_graph(saver)
        first = run_turn(
            graph,
            object(),
            client,
            settings,
            thread,
            "Five best return on spend last month",
            "demo",
        )
    with PostgresSaver.from_conn_string(url) as saver:
        graph = compile_graph(saver)
        snapshot = graph.get_state({"configurable": {"thread_id": thread}})
    assert first["last_ad_result"]["ad_ids"] == _IDS
    assert snapshot.values["last_ad_result"]["ad_ids"] == _IDS


def _ask(client, message, *, graph=None, settings=None, thread="thread", max_rounds=5):
    if graph is None:
        graph = compile_graph(MemorySaver())
    if settings is None:
        settings = _settings(max_rounds)
    return run_turn(graph, object(), client, settings, thread, message, "demo")


def _settings(max_rounds: int = 5) -> SimpleNamespace:
    return SimpleNamespace(agent_max_tool_rounds=max_rounds)


def _patch(monkeypatch) -> list:
    calls: list[tuple[str, dict]] = []

    def execute(name, args, **kwargs):
        calls.append((name, dict(args)))
        if name == "query_ad_data":
            chosen = list(args.get("ad_ids") or _IDS)
            limit = args.get("limit") or len(chosen)
            chosen = chosen[: int(limit)]
            return {
                "rows": [{"ad_id": ad_id, "roas": 1.5, "cost_per_purchase": 10} for ad_id in chosen],
                "sql": "SELECT ad_id FROM ad_metrics",
                "metric": args.get("metric"),
                "order": args.get("order") or "desc",
                "period": {"kind": "last_month", "start": "2026-11-01", "end": "2026-11-30"},
                "ad_ids": chosen,
            }
        return {
            "passages": [
                {
                    "cite_id": "C1",
                    "document_id": "doc-1",
                    "document_name": "guide.txt",
                    "page_start": 2,
                    "page_end": 2,
                    "section_title": "Voice",
                    "text": "Write in a calm voice.",
                }
            ],
            "no_relevant_passages": False,
            "message": "",
        }

    monkeypatch.setattr("copilot.agent.graph.execute_tool", execute)
    monkeypatch.setattr(
        "copilot.agent.graph.list_ready_documents",
        lambda conn, user_id: [{"document_id": "doc-1", "filename": "guide.txt"}],
    )
    return calls


def _ad_then_answer(contents, system, tools_on):
    if _last_is_tool(contents):
        return _text("The best return was 1.5 from 2026-11-01 to 2026-11-30.")
    return _calls(_Call("query_ad_data", {"metric": "roas", "period": "last_month", "limit": 5}))


def _search_then_answer(contents, system, tools_on):
    if _last_is_tool(contents):
        return _text("Write in a calm voice. [C1]")
    return _calls(_Call("search_documents", {"query": "voice"}))


def _both_then_answer(contents, system, tools_on):
    if _last_is_tool(contents):
        return _text("The hooks break the calm-voice rule. [C1]")
    return _calls(
        _Call("query_ad_data", {"metric": "ctr", "period": "last_month", "limit": 5}),
        _Call("search_documents", {"query": "voice rules"}),
    )


def _follow_up(contents, system, tools_on):
    user = _user_text(contents).lower()
    if "those five" in user:
        if _last_is_tool(contents) and "cpa" in _tool_text(contents):
            return _text("AD-0001 had the lowest cost per purchase.")
        ids = re.findall(r"AD-\d+", system)
        return _calls(
            _Call(
                "query_ad_data",
                {
                    "metric": "cpa",
                    "period": "last_month",
                    "order": "asc",
                    "limit": 1,
                    "ad_ids": ids,
                },
            )
        )
    if _last_is_tool(contents):
        return _text("The best return was 1.5 from 2026-11-01 to 2026-11-30.")
    return _calls(_Call("query_ad_data", {"metric": "roas", "period": "last_month", "limit": 5}))


def _bad_cite_then_fix(contents, system, tools_on):
    if "not in this turn" in system:
        return _text("Write in a calm voice. [C1]")
    if _last_is_tool(contents):
        return _text("See [C9].")
    return _calls(_Call("search_documents", {"query": "voice"}))


def _last_is_tool(contents) -> bool:
    if not contents:
        return False
    for part in getattr(contents[-1], "parts", []) or []:
        if getattr(part, "function_response", None) is not None:
            return True
    return False


def _tool_text(contents) -> str:
    chunks = []
    for content in contents:
        for part in getattr(content, "parts", []) or []:
            response = getattr(part, "function_response", None)
            if response is not None:
                chunks.append(str(getattr(response, "response", "")))
    return "\n".join(chunks)


def _user_text(contents) -> str:
    chunks = []
    for content in contents:
        if getattr(content, "role", None) != "user":
            continue
        for part in getattr(content, "parts", []) or []:
            if getattr(part, "text", None):
                chunks.append(part.text)
    return "\n".join(chunks)


class _Client:
    def __init__(self, handler) -> None:
        self.handler = handler
        self.systems: list[str] = []
        self.tools_offered: list[bool] = []

    def generate(self, contents, *, system_instruction=None, tools=None, temperature=None):
        self.systems.append(system_instruction or "")
        self.tools_offered.append(tools is not None)
        value = self.handler(contents, system_instruction or "", tools is not None)
        return PoolResult(value=value, key_index=0, model="fake")


class _Usage:
    prompt_token_count = 11
    candidates_token_count = 7


class _Call:
    def __init__(self, name: str, args: dict) -> None:
        self.name = name
        self.args = args
        self.id = None


class _Response:
    def __init__(self, text: str = "", calls: list | None = None) -> None:
        self.text = text
        self.function_calls = calls
        self.usage_metadata = _Usage()


def _text(text: str) -> _Response:
    return _Response(text=text)


def _calls(*calls: _Call) -> _Response:
    return _Response(calls=list(calls))


_VISITOR_SECRET = "test-visitor-secret"
_VISITOR = "11111111-1111-1111-1111-111111111111"


def _visitor_settings() -> SimpleNamespace:
    return SimpleNamespace(demo_user_id="demo", visitor_cookie_secret=_VISITOR_SECRET)


def _visitor_cookie(visitor_id: str = _VISITOR) -> dict[str, str]:
    return {COOKIE_NAME: sign_visitor(visitor_id, _VISITOR_SECRET)}


class _Pool:
    def connection(self):
        return self

    def __enter__(self):
        return object()

    def __exit__(self, *args):
        return False


class _Conn:
    def __init__(self, row) -> None:
        self.row = row
        self.sql = ""
        self.params: dict = {}

    def transaction(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params):
        self.sql = sql
        self.params = params
        return self

    def fetchone(self):
        return self.row


class _CountingConn:
    def __init__(self, count: int) -> None:
        self.count = count
        self.statements: list[str] = []

    def transaction(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, params):
        self.statements.append(sql)
        if "count(*)" in sql:
            return _Row((self.count,))
        return _Row(("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",))


class _Row:
    def __init__(self, row) -> None:
        self.row = row

    def fetchone(self):
        return self.row
