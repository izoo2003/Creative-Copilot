"""Run the known questions and print pass or fail.

Compose must already be up. Golden figures come from query_ad_data at run time.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import httpx
import psycopg
import yaml

from copilot.ads.query import query_ad_data
from copilot.config import REPO_ROOT, get_settings
from evals.checks import check_turn

QUESTIONS = Path(__file__).with_name("questions.yaml")
LAST_RUN = Path(__file__).with_name("last_run.json")
GUIDE = REPO_ROOT / "fixtures" / "Brand_Guide.pdf"
NOTES = REPO_ROOT / "fixtures" / "campaign_notes.txt"
READY_WAIT_S = 90
PAUSE_S = 1.5
CHAT_TIMEOUT_S = 180


def main() -> int:
    settings = get_settings()
    api_url = settings.eval_api_url.rstrip("/")
    cases = yaml.safe_load(QUESTIONS.read_text(encoding="utf-8"))
    try:
        connection = psycopg.connect(_localhost_url(settings.database_url, settings.postgres_port))
    except psycopg.OperationalError as exc:
        print(f"FAIL  postgres  {exc}", file=sys.stderr)
        print("Start compose so Postgres is on localhost, then run make eval.", file=sys.stderr)
        return 1
    client = httpx.Client(base_url=api_url, timeout=CHAT_TIMEOUT_S)
    try:
        health = client.get("/health")
        if health.status_code != 200:
            print(f"FAIL  api  /health returned {health.status_code}", file=sys.stderr)
            return 1
        try:
            _ensure_ready(client, GUIDE, "application/pdf")
            _ensure_ready(client, NOTES, "text/plain")
        except httpx.HTTPError as exc:
            print(f"FAIL  upload  {exc}", file=sys.stderr)
            return 1
        results = []
        for index, case in enumerate(cases):
            if index:
                time.sleep(PAUSE_S)
            result = _run_case(client, connection, settings.demo_user_id, settings.phoenix_ui_url, case)
            results.append(result)
            _print_result(result)
        passed = sum(1 for item in results if item["passed"])
        LAST_RUN.write_text(json.dumps({"passed": passed, "failed": len(results) - passed, "cases": results}, indent=2), encoding="utf-8")
        print(f"{passed} passed, {len(results) - passed} failed")
        return 0 if passed == len(results) else 1
    finally:
        client.close()
        connection.close()


def _run_case(client: httpx.Client, connection, user_id: str, phoenix_url: str, case: dict) -> dict:
    started = time.perf_counter()
    cost = 0.0
    reasons: list[str] = []
    turns_out: list[dict] = []
    trace_id = None
    try:
        client.cookies.clear()
        created = client.post("/api/conversations")
        created.raise_for_status()
        conversation_id = created.json()["id"]
    except httpx.HTTPError as exc:
        return _result(case["id"], False, f"could not start a conversation: {exc}", started, None, None, phoenix_url, [])
    for turn in case["turns"]:
        try:
            payload = _send(client, conversation_id, turn["text"])
        except httpx.HTTPError as exc:
            reasons.append(f"request failed: {exc}")
            break
        answer = payload.get("answer") or ""
        tools = list(payload.get("tools_used") or [])
        citations = list(payload.get("citations") or [])
        trace_id = payload.get("trace_id")
        usage = payload.get("usage") or {}
        if usage.get("cost_usd"):
            cost += float(usage["cost_usd"])
        spec = turn
        rows = None
        try:
            rows = _golden_rows(connection, user_id, turn.get("sql_golden"))
        except ValueError as exc:
            reasons.append(str(exc))
            spec = {key: value for key, value in turn.items() if key != "sql_golden"}
        reasons.extend(
            check_turn(
                spec,
                answer=answer,
                tools_used=tools,
                citations=citations,
                rows=rows,
            )
        )
        turns_out.append(
            {
                "text": turn["text"],
                "answer": answer,
                "tools_used": tools,
                "trace_id": trace_id,
            }
        )
        if reasons:
            break
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    return _result(
        case["id"],
        not reasons,
        "; ".join(reasons),
        started,
        trace_id,
        round(cost, 6),
        phoenix_url,
        turns_out,
        elapsed_ms=elapsed_ms,
    )


def _result(
    case_id: str,
    passed: bool,
    reason: str,
    started: float,
    trace_id: str | None,
    cost: float | None,
    phoenix_url: str,
    turns: list[dict],
    elapsed_ms: int | None = None,
) -> dict:
    latency_ms = elapsed_ms if elapsed_ms is not None else int((time.perf_counter() - started) * 1000)
    trace_url = None
    if trace_id:
        trace_url = f"{phoenix_url.rstrip('/')}/redirects/traces/{trace_id}"
    return {
        "id": case_id,
        "passed": passed,
        "reason": reason,
        "latency_ms": latency_ms,
        "cost_usd": cost,
        "trace_id": trace_id,
        "trace_url": trace_url,
        "turns": turns,
    }


def _send(client: httpx.Client, conversation_id: str, text: str) -> dict:
    response = None
    for attempt in range(3):
        response = client.post(
            f"/api/conversations/{conversation_id}/messages",
            json={"message": text},
        )
        if response.status_code != 503 or attempt == 2:
            break
        time.sleep(15)
    assert response is not None
    if response.status_code >= 400:
        raise httpx.HTTPStatusError(
            f"{response.status_code} {response.text}",
            request=response.request,
            response=response,
        )
    return response.json()


def _golden_rows(connection, user_id: str, spec: dict | None) -> list[dict] | None:
    if not spec:
        return None
    ad_ids = None
    source = spec.get("ids_from")
    if source:
        found = query_ad_data(connection, user_id=user_id, **_query_args(source))
        ad_ids = [row["ad_id"] for row in found.rows]
    result = query_ad_data(connection, user_id=user_id, ad_ids=ad_ids, **_query_args(spec))
    return result.rows


def _query_args(spec: dict) -> dict:
    args = {
        "metric": spec["metric"],
        "period": spec["period"],
        "order": spec.get("order") or "desc",
        "limit": spec.get("limit") or 5,
    }
    if spec.get("group_by"):
        args["group_by"] = spec["group_by"]
    return args


def _ensure_ready(client: httpx.Client, path: Path, mime: str) -> None:
    listed = client.get("/api/uploads")
    listed.raise_for_status()
    pending = None
    for item in listed.json():
        if item.get("filename") != path.name:
            continue
        if item.get("status") == "ready":
            print(f"ready  {path.name}")
            return
        if item.get("status") in {"queued", "processing"}:
            pending = item["document_id"]
    if pending is None:
        with path.open("rb") as handle:
            uploaded = client.post("/api/uploads", files={"file": (path.name, handle, mime)})
        uploaded.raise_for_status()
        pending = uploaded.json()["document_id"]
        print(f"upload {path.name}")
    deadline = time.monotonic() + READY_WAIT_S
    while time.monotonic() < deadline:
        status = client.get(f"/api/uploads/{pending}")
        status.raise_for_status()
        body = status.json()
        if body.get("status") == "ready":
            print(f"ready  {path.name}")
            return
        if body.get("status") == "failed":
            raise SystemExit(f"FAIL  {path.name}  {body.get('error')}")
        time.sleep(1.5)
    raise SystemExit(f"FAIL  {path.name}  still not ready after {READY_WAIT_S}s")


def _print_result(result: dict) -> None:
    mark = "PASS" if result["passed"] else "FAIL"
    seconds = result["latency_ms"] / 1000
    cost = result["cost_usd"]
    cost_text = "-" if cost is None else f"${cost:.4f}"
    link = result["trace_url"] or "-"
    reason = "" if result["passed"] else f"  {result['reason']}"
    print(f"{mark}  {result['id']:<16} {seconds:5.1f}s  {cost_text:>8}  {link}{reason}")


def _localhost_url(database_url: str, host_port: int) -> str:
    """The compose URL uses host db. This script runs on the host.

    ``host_port`` is the published Postgres port. Inside Compose the URL
    still says 5432, which is the port inside the database container.
    """
    parsed = urlparse(database_url)
    if parsed.hostname != "db":
        return database_url
    auth = parsed.username or ""
    if parsed.password:
        auth = f"{auth}:{parsed.password}"
    return urlunparse(parsed._replace(netloc=f"{auth}@localhost:{host_port}"))


if __name__ == "__main__":
    raise SystemExit(main())
