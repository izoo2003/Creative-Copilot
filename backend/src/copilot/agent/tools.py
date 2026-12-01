"""Thin wrappers over the ad query and the upload search."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from copilot.ads.query import query_ad_data
from copilot.ingestion.parse import DocumentReadError
from copilot.obs.spans import span
from copilot.obs.usage import usage_scope
from copilot.retrieval.search import search_documents

AD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "metric": {
            "type": "string",
            "enum": [
                "roas",
                "ctr",
                "cpa",
                "cvr",
                "spend",
                "revenue",
                "purchases",
                "clicks",
                "impressions",
            ],
        },
        "period": {
            "type": "string",
            "enum": ["last_month", "this_month", "last_30_days", "all_time"],
        },
        "start": {"type": "string", "description": "Inclusive start date, YYYY-MM-DD."},
        "end": {"type": "string", "description": "Inclusive end date, YYYY-MM-DD."},
        "order": {"type": "string", "enum": ["desc", "asc"]},
        "limit": {"type": "integer"},
        "ad_ids": {"type": "array", "items": {"type": "string"}},
        "format": {"type": "string", "enum": ["video", "image"]},
        "campaign": {"type": "string"},
        "group_by": {"type": "string", "enum": ["campaign", "format"]},
    },
    "required": ["metric", "period"],
}

SEARCH_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "document_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "Optional upload ids. Omit to search every ready file.",
        },
    },
    "required": ["query"],
}


def execute_tool(
    name: str,
    args: dict[str, Any],
    *,
    conn,
    client,
    settings,
    user_id: str,
    today: date,
) -> dict[str, Any]:
    """Run one tool. A bad argument comes back as an error the model can read."""
    if name == "query_ad_data":
        return run_ad_query(conn, args, user_id=user_id, today=today)
    if name == "search_documents":
        return run_search(conn, client, settings, args, user_id=user_id)
    return {"error": f"Unknown tool {name}."}


def run_ad_query(conn, args: dict[str, Any], *, user_id: str, today: date) -> dict[str, Any]:
    with span("query_ad_data") as current:
        period = _period(args)
        try:
            result = query_ad_data(
                conn,
                metric=args.get("metric"),
                period=period,
                order=args.get("order") or "desc",
                limit=_limit(args.get("limit")),
                ad_ids=_strings(args.get("ad_ids")),
                format=args.get("format") or None,
                campaign=args.get("campaign") or None,
                group_by=args.get("group_by") or None,
                today=today,
                user_id=user_id,
            )
        except ValueError as exc:
            current.set_attribute("query.error", str(exc))
            return {"error": str(exc)}
        rows = [_jsonable(row) for row in result.rows]
        ad_ids = [row["ad_id"] for row in rows if row.get("ad_id")]
        resolved = result.period_resolved
        payload = {
            "rows": rows,
            "sql": result.sql,
            "metric": args.get("metric"),
            "order": args.get("order") or "desc",
            "period": {
                "kind": resolved.kind,
                "start": resolved.start.isoformat() if resolved.start else None,
                "end": resolved.end.isoformat() if resolved.end else None,
            },
            "ad_ids": ad_ids,
        }
        current.set_attribute("query.row_count", len(rows))
        current.set_attribute("query.sql", _clip(result.sql))
        current.set_attribute(
            "query.period",
            f"{payload['period']['kind']} {payload['period']['start']} {payload['period']['end']}",
        )
        return payload


def run_search(conn, client, settings, args: dict[str, Any], *, user_id: str) -> dict[str, Any]:
    document_ids = _strings(args.get("document_ids"))
    query = str(args.get("query") or "")
    with usage_scope(node="search", inherit=True):
        with span("search_documents") as current:
            current.set_attribute("search.query", _clip(query, 500))
            try:
                result = search_documents(
                    conn,
                    client,
                    query,
                    document_ids=document_ids,
                    user_id=user_id,
                    top_k_vector=settings.retrieval_top_k_vector,
                    top_k_fts=settings.retrieval_top_k_fts,
                    final_k=settings.retrieval_final_k,
                    rrf_k=settings.retrieval_rrf_k,
                    min_similarity=settings.retrieval_min_similarity,
                    dim=settings.embedding_dim,
                )
            except (ValueError, DocumentReadError) as exc:
                current.set_attribute("search.error", str(exc))
                return {
                    "error": str(exc),
                    "passages": [],
                    "no_relevant_passages": False,
                    "message": str(exc),
                }
            passages = [
                {
                    "cite_id": passage.cite_id,
                    "document_id": passage.document_id,
                    "document_name": passage.document_name,
                    "page_start": passage.page_start,
                    "page_end": passage.page_end,
                    "section_title": passage.section_title,
                    "text": passage.text,
                }
                for passage in result.passages
            ]
            current.set_attribute("search.abstained", bool(result.no_relevant_passages))
            current.set_attribute("search.passage_count", len(passages))
            if result.best_vector_score is not None:
                current.set_attribute("search.best_vector_score", float(result.best_vector_score))
            return {
                "passages": passages,
                "no_relevant_passages": result.no_relevant_passages,
                "message": result.message,
            }


def renumber_passages(passages: list[dict], start: int) -> list[dict]:
    """Cite ids are unique across every search in one turn."""
    numbered: list[dict] = []
    for offset, passage in enumerate(passages):
        item = dict(passage)
        item["cite_id"] = f"C{start + offset}"
        numbered.append(item)
    return numbered


def search_tool_text(payload: dict[str, Any], passages: list[dict]) -> str:
    if payload.get("error") and not passages:
        return str(payload["error"])
    if not passages:
        message = payload.get("message") or "This file never mentions that."
        return f"{message} Cite nothing."
    blocks = []
    for passage in passages:
        if passage["page_start"] == passage["page_end"]:
            pages = f"page {passage['page_start']}"
        else:
            pages = f"pages {passage['page_start']}-{passage['page_end']}"
        blocks.append(f"[{passage['cite_id']}] {passage['document_name']} {pages}\n{passage['text']}")
    return "\n\n".join(blocks)


def tool_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def gemini_tools() -> list:
    from google.genai import types

    from copilot.agent.prompts import QUERY_TOOL, SEARCH_TOOL

    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name="query_ad_data",
                    description=QUERY_TOOL,
                    parameters_json_schema=AD_SCHEMA,
                ),
                types.FunctionDeclaration(
                    name="search_documents",
                    description=SEARCH_TOOL,
                    parameters_json_schema=SEARCH_SCHEMA,
                ),
            ]
        )
    ]


def _period(args: dict[str, Any]) -> Any:
    start = _date(args.get("start"))
    end = _date(args.get("end"))
    if start is not None and end is not None:
        return (start, end)
    return args.get("period")


def _date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if type(value) is date:
        return value
    return date.fromisoformat(str(value))


def _limit(value: Any) -> int:
    if value is None or value == "":
        return 5
    return int(value)


def _clip(value: str, limit: int = 2000) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 1] + "…"


def _strings(value: Any) -> list[str] | None:
    if not value:
        return None
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value if item]


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value
