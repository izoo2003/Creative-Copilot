"""Ad data. Framework-free."""

from copilot.ads.query import (
    AdQuery,
    AdQueryResult,
    GroupBy,
    Metric,
    PeriodKind,
    ResolvedPeriod,
    SortOrder,
    build_ad_query,
    query_ad_data,
    resolve_period,
)

__all__ = [
    "AdQuery",
    "AdQueryResult",
    "GroupBy",
    "Metric",
    "PeriodKind",
    "ResolvedPeriod",
    "SortOrder",
    "build_ad_query",
    "query_ad_data",
    "resolve_period",
]
