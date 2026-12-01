"""Forty deterministic Izoo2003 ads.

Dates are the previous three calendar months in Pakistan Standard Time
(Asia/Karachi, UTC+5, no daylight saving), counted from the day the
generator runs. Return on spend, click-through rate, cost per purchase,
and conversion rate are not stored here. The ad_metrics view computes them.
"""

from __future__ import annotations

import calendar
import math
import random
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

import psycopg

AD_COUNT = 40
DEMO_USER = "demo"
ZERO_PURCHASE_INDEX = 20
# Pakistan Standard Time. Asia/Karachi does not observe daylight saving.
KARACHI = timezone(timedelta(hours=5))

CAMPAIGNS = (
    "Izoo2003 Launch",
    "Izoo2003 Everyday",
    "Izoo2003 Night Reset",
    "Izoo2003 Travel Kit",
)

CTAS = ("Shop now", "Learn more", "Get yours")

# Highest click-through rate first. These are written to break a typical guide.
VIOLATING_HOOKS = (
    "STOP SCROLLING — only today!!!",
    "GUARANTEED #1 RESULTS",
    "LAST CHANCE!!! 🔥🔥🔥",
    "Cures tired skin overnight",
    "BEST SKIN EVER — act now!!!",
)

PLAIN_HOOKS = (
    "I almost returned it, then the second night",
    "Three things I wish I knew sooner",
    "The tin fits in a coat pocket",
    "A short wash, then I'm out the door",
    "My evening routine is two steps now",
    "I pack this before I pack shoes",
    "It smells like clean linen",
    "I use it on travel mornings",
    "The balm melts in, then settles",
    "I kept the tin in my bag all week",
    "One pump is enough for both hands",
    "I started it on a quiet Sunday",
    "The cream sits well under sunscreen",
    "I noticed softer skin by day four",
    "A small tin, a full week away",
    "I leave it by the sink",
    "Night balm, then lights out",
    "I share the travel tin with my sister",
    "The wash does not sting my eyes",
    "I rub it in while the kettle boils",
    "It replaced three bottles in my bag",
    "I use the balm on dry elbows",
    "A plain tin I actually finish",
    "I take it on the train",
    "The texture is light, not greasy",
    "I pat it on and get dressed",
    "My hands survive the cold office",
    "I keep a tin in the desk drawer",
    "Two minutes, then the day starts",
    "I bought a second tin for my mum",
    "The lid clicks shut in my pocket",
    "I use less than I expected",
    "It feels calm on tired skin",
    "I reach for it after a long flight",
    "A quiet routine that stuck",
)

NAMES = (
    "Izoo2003 Morning Cream",
    "Izoo2003 Night Balm",
    "Izoo2003 Travel Tin",
    "Izoo2003 Daily Wash",
    "Izoo2003 Pocket Balm",
    "Izoo2003 Elbow Cream",
    "Izoo2003 After Flight Tin",
    "Izoo2003 Desk Drawer Balm",
    "Izoo2003 Sunday Cream",
    "Izoo2003 Train Wash",
    "Izoo2003 Linen Mist",
    "Izoo2003 Soft Hands Cream",
    "Izoo2003 Two Step Night",
    "Izoo2003 Coat Pocket Tin",
    "Izoo2003 Sink Side Wash",
    "Izoo2003 Sister Tin",
    "Izoo2003 Kettle Cream",
    "Izoo2003 Cold Office Balm",
    "Izoo2003 Second Tin",
    "Izoo2003 Mum Balm",
    "Izoo2003 Quiet Sunday Wash",
    "Izoo2003 Light Texture Cream",
    "Izoo2003 Under Sunscreen",
    "Izoo2003 Day Four Balm",
    "Izoo2003 Full Week Tin",
    "Izoo2003 Less Pump Wash",
    "Izoo2003 Click Lid Tin",
    "Izoo2003 Long Flight Cream",
    "Izoo2003 Calm Evening Balm",
    "Izoo2003 Three Bottle Swap",
    "Izoo2003 Dry Elbow Balm",
    "Izoo2003 Plain Finish Tin",
    "Izoo2003 Office Hands Wash",
    "Izoo2003 Week Away Cream",
    "Izoo2003 Bag Week Tin",
    "Izoo2003 Pump Hands Wash",
    "Izoo2003 Routine Stick Balm",
    "Izoo2003 Out the Door Wash",
    "Izoo2003 Second Night Cream",
    "Izoo2003 Wish I Knew Balm",
)

_INSERT = """
INSERT INTO ads (
    ad_id, ad_name, campaign, format, duration_s, hook, cta,
    launched_on, spend, impressions, clicks, purchases, revenue, user_id
) VALUES (
    %(ad_id)s, %(ad_name)s, %(campaign)s, %(format)s, %(duration_s)s,
    %(hook)s, %(cta)s, %(launched_on)s, %(spend)s, %(impressions)s,
    %(clicks)s, %(purchases)s, %(revenue)s, %(user_id)s
)
"""


@dataclass(frozen=True)
class Ad:
    ad_id: str
    ad_name: str
    campaign: str
    format: str
    duration_s: int | None
    hook: str
    cta: str
    launched_on: date
    spend: Decimal
    impressions: int
    clicks: int
    purchases: int
    revenue: Decimal
    user_id: str = DEMO_USER


def karachi_today() -> date:
    return datetime.now(KARACHI).date()


def build_ads(today: date | None = None) -> list[Ad]:
    """Return the 40 sample ads for the calendar around ``today``.

    ``random.Random(42)`` fixes the money, impressions, launch days, and
    video lengths. Click-through targets are spaced so rounding cannot tie
    the top five, and the five violating hooks sit on the highest rates.
    """
    if len(PLAIN_HOOKS) != AD_COUNT - len(VIOLATING_HOOKS):
        raise ValueError("plain hooks must cover every ad that is not a violator")
    if len(NAMES) != AD_COUNT:
        raise ValueError("every ad needs its own name")

    if today is None:
        today = karachi_today()
    rng = random.Random(42)

    spends: list[Decimal] = []
    impressions: list[int] = []
    launched: list[date] = []
    formats: list[str] = []
    durations: list[int | None] = []

    for index in range(AD_COUNT):
        cents = rng.randint(1_000_000, 20_000_000)
        spends.append((Decimal(cents) / Decimal(100)).quantize(Decimal("0.01")))
        impressions.append(rng.randint(8_000, 80_000))
        year, month = _launch_month(today, index)
        day = rng.randint(1, calendar.monthrange(year, month)[1])
        launched.append(date(year, month, day))
        if index % 5 < 3:
            formats.append("video")
            durations.append(rng.randint(15, 90))
        else:
            formats.append("image")
            durations.append(None)

    clicks = [_clicks_for(impressions[index], _target_ctr(index)) for index in range(AD_COUNT)]
    rows: list[Ad] = []
    for index in range(AD_COUNT):
        hook = VIOLATING_HOOKS[index] if index < len(VIOLATING_HOOKS) else PLAIN_HOOKS[index - 5]
        purchases = 0 if index == ZERO_PURCHASE_INDEX else _purchases(clicks[index], index)
        revenue = Decimal("0.00") if purchases == 0 else _revenue(spends[index], index)
        rows.append(
            Ad(
                ad_id=f"AD-{index + 1:04d}",
                ad_name=NAMES[index],
                campaign=CAMPAIGNS[index % len(CAMPAIGNS)],
                format=formats[index],
                duration_s=durations[index],
                hook=hook,
                cta=CTAS[index % len(CTAS)],
                launched_on=launched[index],
                spend=spends[index],
                impressions=impressions[index],
                clicks=clicks[index],
                purchases=purchases,
                revenue=revenue,
            )
        )
    return rows


def summary(rows: list[Ad], today: date | None = None) -> str:
    if today is None:
        today = karachi_today()
    year, month = _shift_month(today.year, today.month, -1)
    last_month = sum(
        1 for row in rows if row.launched_on.year == year and row.launched_on.month == month
    )
    videos = sum(1 for row in rows if row.format == "video")
    images = len(rows) - videos
    zeros = sum(1 for row in rows if row.purchases == 0)
    return (
        f"seeded {len(rows)} Izoo2003 ads ({videos} video, {images} image); "
        f"{last_month} in {year:04d}-{month:02d}; "
        f"{zeros} with 0 purchases"
    )


def seed_ads(conn: psycopg.Connection, today: date | None = None) -> list[Ad]:
    """Replace the demo user's ads with a fresh sample. Same ids, new dates."""
    if today is None:
        today = karachi_today()
    rows = build_ads(today)
    with conn.transaction():
        conn.execute("DELETE FROM ads WHERE user_id = %s", (DEMO_USER,))
        _insert(conn, rows)
    return rows


def seed_if_empty(conn: psycopg.Connection, today: date | None = None) -> int:
    """Insert the sample when the table has no rows. Return how many were inserted."""
    if today is None:
        today = karachi_today()
    with conn.transaction():
        found = conn.execute("SELECT count(*) FROM ads").fetchone()
        if found is None or found[0]:
            return 0
        rows = build_ads(today)
        _insert(conn, rows)
        return len(rows)


def main() -> None:
    from copilot.config import get_settings

    today = karachi_today()
    with psycopg.connect(get_settings().database_url) as conn:
        rows = seed_ads(conn, today)
    print(summary(rows, today))


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def _launch_month(today: date, index: int) -> tuple[int, int]:
    """16 ads in the previous month, then 12, then 12. None in the current month."""
    if index < 16:
        back = 1
    elif index < 28:
        back = 2
    else:
        back = 3
    return _shift_month(today.year, today.month, -back)


def _target_ctr(index: int) -> Decimal:
    """Violators 3.8% down to 3.0%. The rest stay between 0.7% and 2.7%."""
    if index < len(VIOLATING_HOOKS):
        return Decimal("0.038") - (Decimal("0.002") * index)
    span = Decimal(index - len(VIOLATING_HOOKS)) / Decimal(AD_COUNT - len(VIOLATING_HOOKS) - 1)
    return Decimal("0.007") + (Decimal("0.020") * span)


def _clicks_for(impressions: int, ctr: Decimal) -> int:
    raw = (Decimal(impressions) * ctr).to_integral_value(rounding=ROUND_HALF_UP)
    return min(impressions, max(1, int(raw)))


def _purchases(clicks: int, index: int) -> int:
    """Keep conversion between 0.5% and 6% with integer purchases."""
    low = max(1, math.ceil(clicks / 200))
    high = (clicks * 6) // 100
    if high > clicks:
        high = clicks
    if high < low:
        raise ValueError(f"AD-{index + 1:04d} has too few clicks for a realistic conversion")
    return low + (index % (high - low + 1))


def _revenue(spend: Decimal, index: int) -> Decimal:
    """Return on spend from 0.48 up by 0.12 each ad, so the top five cannot tie."""
    target = Decimal("0.48") + (Decimal("0.12") * index)
    return (spend * target).quantize(Decimal("0.01"))


def _insert(conn: psycopg.Connection, rows: list[Ad]) -> None:
    for row in rows:
        conn.execute(_INSERT, asdict(row))


if __name__ == "__main__":
    main()
