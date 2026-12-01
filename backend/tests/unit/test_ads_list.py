"""The ads screen reads ad_metrics and returns JSON the browser can render."""

from datetime import date
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient

from copilot.ads.query import LIST_ADS_SQL
from copilot.api.ads import register_ads_routes
from copilot.config import Settings


def test_ads_sql_reads_the_metrics_view() -> None:
    assert "FROM ad_metrics" in LIST_ADS_SQL
    assert "WHERE user_id = %(user_id)s" in LIST_ADS_SQL
    assert "ORDER BY ad_id" in LIST_ADS_SQL
    for column in ("ad_id", "hook", "cta", "spend", "roas", "ctr", "cost_per_purchase", "cvr"):
        assert column in LIST_ADS_SQL


def test_compose_database_url_uses_pghost(monkeypatch) -> None:
    from copilot.config import hosted_database_url

    monkeypatch.setenv("PGHOST", "postgres.railway.internal")
    monkeypatch.setenv("PGUSER", "postgres")
    monkeypatch.setenv("PGPASSWORD", "s 3")
    monkeypatch.setenv("PGDATABASE", "railway")
    monkeypatch.delenv("PGPORT", raising=False)

    assert hosted_database_url() == "postgresql://postgres:s%203@postgres.railway.internal:5432/railway"


def test_default_cors_includes_the_live_app() -> None:
    default = Settings.model_fields["cors_origins"].default
    assert "https://creative-copilot-project.vercel.app" in default


def test_ads_route_serializes_money_and_dates(monkeypatch) -> None:
    monkeypatch.setattr(
        "copilot.api.ads.list_ads",
        lambda conn, user_id: [
            {
                "ad_id": "AD-0001",
                "spend": Decimal("12.50"),
                "launched_on": date(2026, 11, 2),
                "cost_per_purchase": None,
                "ctr": Decimal("0.038"),
            }
        ],
    )
    app = FastAPI()
    register_ads_routes(app)
    app.state.pool = _Pool()

    response = TestClient(app).get("/api/ads")

    assert response.status_code == 200
    row = response.json()["ads"][0]
    assert row["ad_id"] == "AD-0001"
    assert row["spend"] == 12.5
    assert row["launched_on"] == "2026-11-02"
    assert row["cost_per_purchase"] is None
    assert row["ctr"] == 0.038


class _Pool:
    def connection(self):
        return self

    def __enter__(self):
        return object()

    def __exit__(self, *args):
        return False
