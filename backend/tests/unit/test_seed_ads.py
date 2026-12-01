"""The sample ads are deterministic and the ratios stay in SQL."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from copilot.ads.seed import VIOLATING_HOOKS, Ad, build_ads

MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"
TODAY = date(2026, 12, 2)
NEW_YEAR = date(2026, 1, 15)


def test_forty_unique_ids() -> None:
    rows = build_ads(TODAY)

    assert len(rows) == 40
    assert [row.ad_id for row in rows] == [f"AD-{index:04d}" for index in range(1, 41)]
    assert all(row.user_id == "demo" for row in rows)
    assert all("Izoo2003" in row.ad_name for row in rows)
    assert all("Izoo2003" in row.campaign for row in rows)


def test_two_calls_match() -> None:
    assert build_ads(TODAY) == build_ads(TODAY)
    assert build_ads(NEW_YEAR) == build_ads(NEW_YEAR)


def test_video_and_image_duration() -> None:
    rows = build_ads(TODAY)
    videos = [row for row in rows if row.format == "video"]
    images = [row for row in rows if row.format == "image"]

    assert len(videos) == 24
    assert len(images) == 16
    assert all(row.duration_s is not None and 15 <= row.duration_s <= 90 for row in videos)
    assert all(row.duration_s is None for row in images)


def test_funnel_and_ranges() -> None:
    for row in build_ads(TODAY):
        assert row.impressions >= row.clicks >= row.purchases >= 0
        assert row.spend >= 0 and row.revenue >= 0
        assert Decimal("10000") <= row.spend <= Decimal("200000")
        ctr = Decimal(row.clicks) / Decimal(row.impressions)
        assert Decimal("0.005") <= ctr <= Decimal("0.04")
        if row.purchases == 0:
            assert row.revenue == 0
            continue
        cvr = Decimal(row.purchases) / Decimal(row.clicks)
        roas = row.revenue / row.spend
        assert Decimal("0.005") <= cvr <= Decimal("0.06")
        assert Decimal("0.4") <= roas <= Decimal("6")


def test_one_ad_has_no_purchases() -> None:
    zeros = [row for row in build_ads(TODAY) if row.purchases == 0]

    assert len(zeros) == 1
    assert zeros[0].revenue == 0
    assert zeros[0].hook not in VIOLATING_HOOKS


def test_dates_stay_in_the_previous_three_months() -> None:
    _assert_launch_window(build_ads(TODAY), TODAY)
    _assert_launch_window(build_ads(NEW_YEAR), NEW_YEAR)


def test_top_five_metrics_do_not_tie() -> None:
    rows = build_ads(TODAY)

    by_roas = sorted(rows, key=_roas, reverse=True)
    roas_values = [_roas(row) for row in by_roas[:5]]
    assert len(set(roas_values)) == 5
    assert roas_values[4] > _roas(by_roas[5])

    by_ctr = sorted(rows, key=_ctr, reverse=True)
    ctr_values = [_ctr(row) for row in by_ctr[:5]]
    assert len(set(ctr_values)) == 5
    assert ctr_values[4] > _ctr(by_ctr[5])


def test_violating_hooks_have_the_highest_click_through() -> None:
    rows = build_ads(TODAY)
    top = sorted(rows, key=_ctr, reverse=True)[:5]

    assert [row.ad_id for row in top] == [f"AD-{index:04d}" for index in range(1, 6)]
    assert [row.hook for row in top] == list(VIOLATING_HOOKS)


def test_metric_formulas_live_in_the_view() -> None:
    sql = (MIGRATIONS / "003_ad_metrics.sql").read_text(encoding="utf-8")

    assert "ads.revenue / NULLIF(ads.spend, 0) AS roas" in sql
    assert "ads.clicks::numeric / NULLIF(ads.impressions, 0) AS ctr" in sql
    assert "ads.spend / NULLIF(ads.purchases, 0) AS cost_per_purchase" in sql
    assert "ads.purchases::numeric / NULLIF(ads.clicks, 0) AS cvr" in sql


def _assert_launch_window(rows: list[Ad], today: date) -> None:
    months = {_shift(today, -1), _shift(today, -2), _shift(today, -3)}
    last_month = _shift(today, -1)
    current = (today.year, today.month)
    launched = [(row.launched_on.year, row.launched_on.month) for row in rows]

    assert current not in launched
    assert set(launched) == months
    assert sum(1 for month in launched if month == last_month) >= 12


def _shift(today: date, delta: int) -> tuple[int, int]:
    index = today.year * 12 + (today.month - 1) + delta
    return index // 12, index % 12 + 1


def _roas(row: Ad) -> Decimal:
    return row.revenue / row.spend


def _ctr(row: Ad) -> Decimal:
    return Decimal(row.clicks) / Decimal(row.impressions)
