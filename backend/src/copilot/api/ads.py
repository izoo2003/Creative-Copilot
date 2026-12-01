"""List the seeded ads and the ratios from ad_metrics."""

from __future__ import annotations

from fastapi import FastAPI, Request

from copilot.ads.query import list_ads
from copilot.agent.tools import _jsonable


def register_ads_routes(app: FastAPI) -> None:
    @app.get("/api/ads", response_model=None)
    def get_ads(request: Request) -> dict:
        with request.app.state.pool.connection() as conn:
            rows = list_ads(conn, _demo_user(request))
        return {"ads": [_jsonable(row) for row in rows]}


def _demo_user(request: Request) -> str:
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        return "demo"
    return settings.demo_user_id
