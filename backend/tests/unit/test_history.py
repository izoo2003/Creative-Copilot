"""A refresh can still show the chips and the trace link."""

from langchain_core.messages import AIMessage, HumanMessage

from copilot.agent.graph import _run_tools, verify, visible_messages


def test_final_answer_keeps_model_parts_and_turn_details() -> None:
    message = AIMessage(
        content="The ink is #1B3A4B [C1].",
        id="m1",
        additional_kwargs={"model_parts": [{"text": "kept"}]},
    )
    update = verify(
        {
            "messages": [message],
            "passages": [
                {
                    "cite_id": "C1",
                    "document_name": "Brand_Guide.pdf",
                    "page_start": 3,
                    "page_end": 3,
                    "text": "Ink is #1B3A4B.",
                }
            ],
            "tools_used": ["search_documents"],
            "sql": [],
        }
    )
    stamped = update["messages"][0]
    assert stamped.additional_kwargs["model_parts"] == [{"text": "kept"}]
    assert stamped.additional_kwargs["turn"]["tools_used"] == ["search_documents"]
    assert stamped.additional_kwargs["turn"]["citations"][0]["document_name"] == "Brand_Guide.pdf"

    visible = visible_messages(
        [
            HumanMessage(content="What colour is the ink?"),
            stamped,
        ]
    )
    assert visible[1]["citations"][0]["cite_id"] == "C1"
    assert visible[1]["tools_used"] == ["search_documents"]
    assert "trace_id" in visible[1]
    assert visible[1]["evidence"]["steps"] == []


def test_ad_and_search_steps_survive_onto_the_message(monkeypatch) -> None:
    def fake(name, args, **_kwargs):
        if name == "query_ad_data":
            return {
                "sql": "SELECT 1",
                "rows": [{"ad_id": "AD-0001", "roas": 2.5}],
                "ad_ids": ["AD-0001"],
                "metric": "roas",
                "order": "desc",
                "period": {"kind": "last_month", "start": "2026-11-01", "end": "2026-11-30"},
            }
        return {
            "passages": [
                {
                    "cite_id": "C1",
                    "document_name": "Brand_Guide.pdf",
                    "page_start": 1,
                    "page_end": 1,
                    "section_title": "Voice",
                    "text": "R1. Speak plainly.",
                }
            ],
            "no_relevant_passages": False,
            "message": None,
        }

    monkeypatch.setattr("copilot.agent.graph.execute_tool", fake)
    called = AIMessage(
        content="",
        tool_calls=[
            {
                "id": "1",
                "name": "query_ad_data",
                "args": {"metric": "roas", "period": "last_month", "limit": 5},
            },
            {"id": "2", "name": "search_documents", "args": {"query": "main rules"}},
        ],
    )
    update = _run_tools(
        {
            "messages": [called],
            "today": "2026-12-02",
            "steps": [],
            "tools_used": [],
            "sql": [],
            "passages": [],
        },
        {"configurable": {"conn": None, "client": None, "settings": None, "user_id": "demo"}},
    )
    answer = AIMessage(
        content="AD-0001 returned 2.5 [C1].",
        id="m2",
        additional_kwargs={"model_parts": [{"text": "kept"}]},
    )
    verified = verify(
        {
            "messages": [answer],
            "passages": update["passages"],
            "steps": update["steps"],
            "tools_used": update["tools_used"],
            "sql": update["sql"],
        }
    )
    visible = visible_messages([verified["messages"][0]])
    steps = visible[0]["evidence"]["steps"]
    assert steps[0]["tool"] == "query_ad_data"
    assert steps[0]["rows"][0]["ad_id"] == "AD-0001"
    assert steps[0]["sql"] == "SELECT 1"
    assert "SELECT" not in update["messages"][0].content
    assert "AD-0001" in update["messages"][0].content
    assert steps[1]["tool"] == "search_documents"
    assert steps[1]["query"] == "main rules"
    assert steps[1]["passages"][0]["document_name"] == "Brand_Guide.pdf"
    assert steps[1]["passages"][0]["text"] == "R1. Speak plainly."
