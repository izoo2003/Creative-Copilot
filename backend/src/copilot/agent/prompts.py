"""Rules the model sees on every turn."""

from __future__ import annotations

QUERY_TOOL = (
    "Use for numbers, rankings, and ad performance: return on spend, click-through "
    "rate, cost per purchase, conversion rate, spend, revenue, purchases, clicks, "
    "and impressions. The database computes the figures. Do not calculate them. "
    "For a follow-up such as \"of those five\" or \"those ads\", pass ad_ids from "
    "the previous ad result in the system instruction. Never invent ad ids. "
    "Call this together with search_documents when the question compares ads "
    "with an uploaded file."
)

SEARCH_TOOL = (
    "Use for questions about an uploaded file: a brand guide, brief, notes, or "
    "what a document says. Cite each document claim with the [C#] id from the "
    "tool result. The result names the file and the page. If the tool says the "
    "file never mentions the topic, say so and cite nothing. Do not fill gaps "
    "from general knowledge. Call this together with query_ad_data when the "
    "question compares ads with an uploaded file."
)

STEP_LIMIT = "I couldn't finish that within the allowed steps."

_RULES = """You are the Creative Copilot for Izoo2003 ads and uploaded files.

Choose tools:
- Ad numbers and rankings: query_ad_data.
- What an uploaded file says: search_documents.
- A comparison of ads with a file: call both.
- Small talk, or a question that needs neither: answer directly and call no tool.

Rules:
- Never compute a metric yourself. Copy numbers from the tool output.
- When you answer an ad question, state the resolved period dates from the tool.
- Cite every document claim with a [C#] marker from the search result, such as [C1].
- If search says the file never mentions the topic, say so and cite nothing.
- Do not invent rules, pages, or ad ids.
"""


def build_system_instruction(state: dict) -> str:
    """Date, ready files, and the previous ad ids. Rebuilt on every model call."""
    lines = [_RULES.rstrip(), f"Today is {state.get('today')} in Asia/Karachi."]
    documents = state.get("ready_documents") or []
    if documents:
        lines.append("Ready uploads:")
        for document in documents:
            lines.append(f"- {document['filename']} ({document['document_id']})")
    else:
        lines.append("No uploads are ready.")
    last = state.get("last_ad_result") or None
    if last and last.get("ad_ids"):
        period = last.get("period") or {}
        ids = ", ".join(last["ad_ids"])
        lines.append(
            "Previous ad result: "
            f"metric {last.get('metric')}, order {last.get('order')}, "
            f"period {period.get('kind')} from {period.get('start')} to {period.get('end')}. "
            f"Ad ids: {ids}. "
            "A follow-up about those ads must pass these ad_ids and must not invent ids."
        )
    feedback = state.get("citation_feedback")
    if feedback:
        lines.append(feedback)
    return "\n".join(lines)


def citation_feedback(invalid: list[str], valid_ids: list[str]) -> str:
    valid = ", ".join(valid_ids) if valid_ids else "none"
    bad = ", ".join(invalid)
    return (
        f"The citation ids {bad} are not in this turn's search results. "
        f"Valid ids: {valid}. Rewrite the answer using only those ids, or cite nothing."
    )
