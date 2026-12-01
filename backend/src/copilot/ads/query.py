"""Answer ad questions with parameterised SQL.

A caller picks a metric, a period, and a limit. Postgres computes the
figure from the ad_metrics view.
"""

from __future__ import annotations

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum, StrEnum
from typing import Any, TypeVar

import psycopg
from psycopg.rows import dict_row

from copilot.ads.seed import DEMO_USER, karachi_today

_LIMIT_MIN = 1
_LIMIT_MAX = 50
_FORMATS = frozenset({"video", "image"})

E = TypeVar("E", bound=Enum)


class Metric(StrEnum):
    ROAS = "roas"
    CTR = "ctr"
    CPA = "cpa"
    CVR = "cvr"
    SPEND = "spend"
    REVENUE = "revenue"
    PURCHASES = "purchases"
    CLICKS = "clicks"
    IMPRESSIONS = "impressions"


class PeriodKind(StrEnum):
    LAST_MONTH = "last_month"
    THIS_MONTH = "this_month"
    LAST_30_DAYS = "last_30_days"
    ALL_TIME = "all_time"


class SortOrder(StrEnum):
    DESC = "desc"
    ASC = "asc"


class GroupBy(StrEnum):
    CAMPAIGN = "campaign"
    FORMAT = "format"


# View column for each metric. cpa is cost_per_purchase in ad_metrics.
_METRIC_COLUMN: dict[Metric, str] = {
    Metric.ROAS: "roas",
    Metric.CTR: "ctr",
    Metric.CPA: "cost_per_purchase",
    Metric.CVR: "cvr",
    Metric.SPEND: "spend",
    Metric.REVENUE: "revenue",
    Metric.PURCHASES: "purchases",
    Metric.CLICKS: "clicks",
    Metric.IMPRESSIONS: "impressions",
}

_AD_COLUMNS = (
    "ad_id",
    "ad_name",
    "campaign",
    "format",
    "duration_s",
    "hook",
    "cta",
    "launched_on",
    "spend",
    "impressions",
    "clicks",
    "purchases",
    "revenue",
    "roas",
    "ctr",
    "cost_per_purchase",
    "cvr",
)

# Grouped ratios sum the raw counts first, then divide once.
_AGGREGATES: tuple[tuple[str, str], ...] = (
    ("spend", "SUM(spend)"),
    ("impressions", "SUM(impressions)"),
    ("clicks", "SUM(clicks)"),
    ("purchases", "SUM(purchases)"),
    ("revenue", "SUM(revenue)"),
    ("roas", "SUM(revenue) / NULLIF(SUM(spend), 0)"),
    ("ctr", "SUM(clicks)::numeric / NULLIF(SUM(impressions), 0)"),
    ("cost_per_purchase", "SUM(spend) / NULLIF(SUM(purchases), 0)"),
    ("cvr", "SUM(purchases)::numeric / NULLIF(SUM(clicks), 0)"),
)
_AGGREGATE_SQL = {alias: expr for alias, expr in _AGGREGATES}

_DIRECTION = {SortOrder.DESC: "DESC", SortOrder.ASC: "ASC"}


@dataclass(frozen=True)
class ResolvedPeriod:
    kind: str
    start: date | None
    end: date | None


@dataclass(frozen=True)
class AdQuery:
    sql: str
    params: dict[str, Any]
    period_resolved: ResolvedPeriod


@dataclass(frozen=True)
class AdQueryResult:
    rows: list[dict[str, Any]]
    sql: str
    params: dict[str, Any]
    period_resolved: ResolvedPeriod


def resolve_period(
    period: PeriodKind | str | tuple[date, date] | list[date],
    today: date,
) -> ResolvedPeriod:
    """Resolve a period to inclusive dates on the seed calendar.

    ``last_month`` and ``this_month`` are whole calendar months.
    ``last_30_days`` is the 30 dates ending on ``today``.
    ``all_time`` has no bounds. A ``(start, end)`` pair is inclusive.
    """
    today = _require_date(today, "today")
    if isinstance(period, (tuple, list)):
        return _resolve_range(period)

    kind = _choice(PeriodKind, period, "period")
    if kind is PeriodKind.ALL_TIME:
        return ResolvedPeriod(kind.value, None, None)
    if kind is PeriodKind.LAST_30_DAYS:
        return ResolvedPeriod(kind.value, today - timedelta(days=29), today)
    if kind is PeriodKind.THIS_MONTH:
        start, end = _month_bounds(today.year, today.month)
        return ResolvedPeriod(kind.value, start, end)
    year, month = _shift_month(today.year, today.month, -1)
    start, end = _month_bounds(year, month)
    return ResolvedPeriod(kind.value, start, end)


def build_ad_query(
    *,
    metric: Metric | str,
    period: PeriodKind | str | tuple[date, date] | list[date],
    order: SortOrder | str = SortOrder.DESC,
    limit: int = 5,
    ad_ids: Sequence[str] | None = None,
    format: str | None = None,
    campaign: str | None = None,
    group_by: GroupBy | str | None = None,
    today: date | None = None,
    user_id: str = DEMO_USER,
) -> AdQuery:
    """Build the parameterised statement for one ad question."""
    chosen_metric = _choice(Metric, metric, "metric")
    chosen_order = _choice(SortOrder, order, "order")
    chosen_group = _optional_choice(GroupBy, group_by, "group_by")
    row_limit = _limit(limit)
    ids = _ad_ids(ad_ids)
    ad_format = _ad_format(format)
    ad_campaign = _campaign(campaign)
    owner = _user_id(user_id)
    if today is None:
        today = karachi_today()
    resolved = resolve_period(period, today)
    column = _METRIC_COLUMN[chosen_metric]

    params: dict[str, Any] = {"user_id": owner, "limit": row_limit}
    filters = _filters(resolved, ids, ad_format, ad_campaign, params)
    if chosen_group is None:
        sql = _detail_sql(column, chosen_order, filters)
    else:
        sql = _grouped_sql(column, chosen_order, chosen_group.value, filters)
    return AdQuery(sql, params, resolved)


LIST_ADS_SQL = (
    "SELECT\n    "
    + ",\n    ".join(_AD_COLUMNS)
    + "\nFROM ad_metrics\nWHERE user_id = %(user_id)s\nORDER BY ad_id"
)


def list_ads(conn: psycopg.Connection, user_id: str = DEMO_USER) -> list[dict[str, Any]]:
    """Return every ad for one user, with ratios from the view."""
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(LIST_ADS_SQL, {"user_id": user_id})
        return [dict(row) for row in cursor.fetchall()]


def query_ad_data(
    conn: psycopg.Connection,
    *,
    metric: Metric | str,
    period: PeriodKind | str | tuple[date, date] | list[date],
    order: SortOrder | str = SortOrder.DESC,
    limit: int = 5,
    ad_ids: Sequence[str] | None = None,
    format: str | None = None,
    campaign: str | None = None,
    group_by: GroupBy | str | None = None,
    today: date | None = None,
    user_id: str = DEMO_USER,
) -> AdQueryResult:
    """Run one whitelisted ad question and return the rows and the SQL."""
    built = build_ad_query(
        metric=metric,
        period=period,
        order=order,
        limit=limit,
        ad_ids=ad_ids,
        format=format,
        campaign=campaign,
        group_by=group_by,
        today=today,
        user_id=user_id,
    )
    with conn.cursor(row_factory=dict_row) as cursor:
        cursor.execute(built.sql, built.params)
        rows = [dict(row) for row in cursor.fetchall()]
    return AdQueryResult(rows, built.sql, dict(built.params), built.period_resolved)


def _detail_sql(column: str, order: SortOrder, filters: list[str]) -> str:
    columns = ",\n    ".join(_AD_COLUMNS)
    where = _where([*filters, f"{column} IS NOT NULL"])
    return (
        f"SELECT\n    {columns}\n"
        f"FROM ad_metrics\n"
        f"{where}\n"
        f"{_order_by(column, order, 'ad_id')}\n"
        f"LIMIT %(limit)s"
    )


def _grouped_sql(column: str, order: SortOrder, group: str, filters: list[str]) -> str:
    expr = _AGGREGATE_SQL[column]
    selected = ",\n    ".join(
        [group, *(f"{aggregate} AS {alias}" for alias, aggregate in _AGGREGATES)]
    )
    return (
        f"SELECT\n    {selected}\n"
        f"FROM ad_metrics\n"
        f"{_where(filters)}\n"
        f"GROUP BY {group}\n"
        f"HAVING {expr} IS NOT NULL\n"
        f"{_order_by(column, order, group)}\n"
        f"LIMIT %(limit)s"
    )


def _filters(
    period: ResolvedPeriod,
    ad_ids: list[str] | None,
    ad_format: str | None,
    campaign: str | None,
    params: dict[str, Any],
) -> list[str]:
    clauses = ["user_id = %(user_id)s"]
    if period.start is not None and period.end is not None:
        clauses.append("launched_on >= %(start)s")
        clauses.append("launched_on <= %(end)s")
        params["start"] = period.start
        params["end"] = period.end
    if ad_ids is not None:
        clauses.append("ad_id = ANY(%(ad_ids)s)")
        params["ad_ids"] = ad_ids
    if ad_format is not None:
        clauses.append("format = %(format)s")
        params["format"] = ad_format
    if campaign is not None:
        clauses.append("campaign = %(campaign)s")
        params["campaign"] = campaign
    return clauses


def _where(clauses: list[str]) -> str:
    head, *rest = clauses
    lines = [f"WHERE {head}"]
    lines.extend(f"  AND {clause}" for clause in rest)
    return "\n".join(lines)


def _order_by(column: str, order: SortOrder, tie: str) -> str:
    return f"ORDER BY {column} {_DIRECTION[order]} NULLS LAST, {tie} ASC"


def _resolve_range(period: tuple[date, date] | list[date]) -> ResolvedPeriod:
    if len(period) != 2:
        raise ValueError("a custom period needs a start date and an end date")
    start = _require_date(period[0], "start")
    end = _require_date(period[1], "end")
    if start > end:
        raise ValueError("period start must be on or before period end")
    return ResolvedPeriod("range", start, end)


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def _choice(enum_cls: type[E], value: object, label: str) -> E:
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, str):
        try:
            return enum_cls(value)
        except ValueError:
            pass
    allowed = ", ".join(item.value for item in enum_cls)
    raise ValueError(f"{label} must be one of: {allowed}")


def _optional_choice(enum_cls: type[E], value: object, label: str) -> E | None:
    if value is None:
        return None
    return _choice(enum_cls, value, label)


def _limit(limit: int) -> int:
    in_range = isinstance(limit, int) and _LIMIT_MIN <= limit <= _LIMIT_MAX
    if isinstance(limit, bool) or not in_range:
        raise ValueError("limit must be an integer from 1 to 50")
    return limit


def _ad_ids(ad_ids: Sequence[str] | None) -> list[str] | None:
    if ad_ids is None:
        return None
    if isinstance(ad_ids, str) or not isinstance(ad_ids, Sequence):
        raise ValueError("ad_ids must be a list of ad id strings")
    ids = list(ad_ids)
    if not ids:
        raise ValueError("ad_ids must list at least one ad")
    if any(type(item) is not str or not item for item in ids):
        raise ValueError("ad_ids must be a list of ad id strings")
    return ids


def _ad_format(value: str | None) -> str | None:
    if value is None:
        return None
    if value not in _FORMATS:
        raise ValueError("format must be video or image")
    return value


def _campaign(value: str | None) -> str | None:
    if value is None:
        return None
    if type(value) is not str or not value.strip():
        raise ValueError("campaign must be a non-empty string")
    return value


def _user_id(value: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError("user_id must be a non-empty string")
    return value


def _require_date(value: object, label: str) -> date:
    if type(value) is not date:
        raise ValueError(f"{label} must be a date")
    return value
