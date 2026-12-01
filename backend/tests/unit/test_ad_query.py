"""Ad questions resolve dates in code and rank with the view's SQL."""

from datetime import date

import pytest

from copilot.ads.query import build_ad_query, resolve_period
from copilot.ads.seed import build_ads

TODAY = date(2026, 12, 2)


def test_best_return_last_month_binds_november() -> None:
    built = build_ad_query(
        metric="roas",
        period="last_month",
        order="desc",
        limit=1,
        today=TODAY,
    )

    assert built.period_resolved.kind == "last_month"
    assert built.period_resolved.start == date(2026, 11, 1)
    assert built.period_resolved.end == date(2026, 11, 30)
    assert built.params["start"] == date(2026, 11, 1)
    assert built.params["end"] == date(2026, 11, 30)
    assert built.params["limit"] == 1
    assert built.params["user_id"] == "demo"
    assert "FROM ad_metrics" in built.sql
    assert "roas IS NOT NULL" in built.sql
    assert "ORDER BY roas DESC NULLS LAST, ad_id ASC" in built.sql
    assert "LIMIT %(limit)s" in built.sql


def test_last_month_crosses_the_year() -> None:
    today = date(2026, 1, 15)
    period = resolve_period("last_month", today)
    built = build_ad_query(metric="roas", period="last_month", limit=1, today=today)

    assert period.start == date(2025, 12, 1)
    assert period.end == date(2025, 12, 31)
    assert built.params["start"] == period.start
    assert built.params["end"] == period.end


def test_last_month_uses_leap_day() -> None:
    leap = resolve_period("last_month", date(2024, 3, 1))
    common = resolve_period("last_month", date(2026, 3, 1))

    assert leap.start == date(2024, 2, 1)
    assert leap.end == date(2024, 2, 29)
    assert common.start == date(2026, 2, 1)
    assert common.end == date(2026, 2, 28)


def test_this_month_is_the_full_calendar_month() -> None:
    december = resolve_period("this_month", TODAY)
    common = resolve_period("this_month", date(2026, 2, 2))
    leap = resolve_period("this_month", date(2024, 2, 15))

    assert (december.start, december.end) == (date(2026, 12, 1), date(2026, 12, 31))
    assert (common.start, common.end) == (date(2026, 2, 1), date(2026, 2, 28))
    assert (leap.start, leap.end) == (date(2024, 2, 1), date(2024, 2, 29))


def test_last_30_days_cross_the_new_year() -> None:
    period = resolve_period("last_30_days", date(2026, 1, 10))

    assert period.start == date(2025, 12, 12)
    assert period.end == date(2026, 1, 10)


def test_all_time_has_no_date_bounds() -> None:
    built = build_ad_query(metric="spend", period="all_time", today=TODAY)

    assert built.period_resolved.start is None
    assert built.period_resolved.end is None
    assert "start" not in built.params
    assert "end" not in built.params
    assert "launched_on >=" not in built.sql
    assert "launched_on <=" not in built.sql


def test_custom_period_must_run_forward() -> None:
    window = resolve_period((date(2026, 11, 1), date(2026, 11, 30)), TODAY)

    assert window.kind == "range"
    assert window.start == date(2026, 11, 1)
    assert window.end == date(2026, 11, 30)
    with pytest.raises(ValueError):
        resolve_period((date(2026, 12, 2), date(2026, 11, 1)), TODAY)


def test_zero_purchases_drop_out_of_cost_ranking() -> None:
    zeros = [row for row in build_ads(TODAY) if row.purchases == 0]
    assert [row.ad_id for row in zeros] == ["AD-0021"]

    built = build_ad_query(metric="cpa", period="last_month", order="asc", today=TODAY)

    assert "FROM ad_metrics" in built.sql
    assert "cost_per_purchase IS NOT NULL" in built.sql
    assert "NULLIF" not in built.sql
    assert "/" not in built.sql
    assert "ORDER BY cost_per_purchase ASC NULLS LAST, ad_id ASC" in built.sql


def test_zero_purchase_ad_stays_eligible_for_return() -> None:
    zeros = [row for row in build_ads(TODAY) if row.purchases == 0]

    assert len(zeros) == 1
    assert zeros[0].revenue == 0
    assert zeros[0].spend > 0

    built = build_ad_query(metric="roas", period="last_month", limit=1, today=TODAY)
    where = built.sql.split("WHERE", 1)[1].split("ORDER BY", 1)[0]
    assert "roas IS NOT NULL" in where
    assert "purchases" not in where


def test_grouped_cost_drops_a_zero_purchase_total() -> None:
    built = build_ad_query(
        metric="cpa",
        period="last_month",
        order="asc",
        group_by="campaign",
        today=TODAY,
    )

    assert "SUM(spend) / NULLIF(SUM(purchases), 0)" in built.sql
    assert "HAVING SUM(spend) / NULLIF(SUM(purchases), 0) IS NOT NULL" in built.sql
    assert "GROUP BY campaign" in built.sql
    assert "ORDER BY cost_per_purchase ASC NULLS LAST, campaign ASC" in built.sql


def test_grouped_return_is_a_ratio_of_sums() -> None:
    built = build_ad_query(
        metric="roas",
        period="all_time",
        group_by="campaign",
        today=TODAY,
    )

    assert "SUM(revenue) / NULLIF(SUM(spend), 0) AS roas" in built.sql
    assert "AVG(roas)" not in built.sql
    assert "ORDER BY roas DESC NULLS LAST, campaign ASC" in built.sql


def test_ad_ids_stay_in_the_parameters() -> None:
    ids = ["AD-0003", "AD-0009"]
    built = build_ad_query(metric="roas", period="all_time", ad_ids=ids, today=TODAY)

    assert "ad_id = ANY(%(ad_ids)s)" in built.sql
    assert "AD-0003" not in built.sql
    assert "AD-0009" not in built.sql
    assert built.params["ad_ids"] == ids


def test_unknown_metric_is_rejected() -> None:
    with pytest.raises(ValueError):
        build_ad_query(metric="profit", period="all_time", today=TODAY)


def test_limit_must_be_from_1_to_50() -> None:
    for bad in (0, 51, True):
        with pytest.raises(ValueError):
            build_ad_query(metric="roas", period="all_time", limit=bad, today=TODAY)


def test_empty_ad_ids_are_rejected() -> None:
    with pytest.raises(ValueError):
        build_ad_query(metric="roas", period="all_time", ad_ids=[], today=TODAY)
