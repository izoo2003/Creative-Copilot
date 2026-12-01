-- Raw ad rows. Ratios live in ad_metrics, not here.

CREATE TABLE ads (
    ad_id text PRIMARY KEY,
    ad_name text NOT NULL,
    campaign text NOT NULL,
    format text NOT NULL,
    duration_s integer,
    hook text NOT NULL,
    cta text NOT NULL,
    launched_on date NOT NULL,
    spend numeric(12, 2) NOT NULL,
    impressions integer NOT NULL,
    clicks integer NOT NULL,
    purchases integer NOT NULL,
    revenue numeric(12, 2) NOT NULL,
    user_id text NOT NULL DEFAULT 'demo',
    CONSTRAINT ads_format_check CHECK (format IN ('video', 'image')),
    CONSTRAINT ads_spend_nonneg CHECK (spend >= 0),
    CONSTRAINT ads_impressions_nonneg CHECK (impressions >= 0),
    CONSTRAINT ads_clicks_nonneg CHECK (clicks >= 0),
    CONSTRAINT ads_purchases_nonneg CHECK (purchases >= 0),
    CONSTRAINT ads_revenue_nonneg CHECK (revenue >= 0),
    CONSTRAINT ads_duration_nonneg CHECK (duration_s IS NULL OR duration_s >= 0),
    CONSTRAINT ads_clicks_lte_impressions CHECK (clicks <= impressions),
    CONSTRAINT ads_purchases_lte_clicks CHECK (purchases <= clicks),
    CONSTRAINT ads_duration_matches_format CHECK (
        (format = 'video' AND duration_s IS NOT NULL)
        OR (format = 'image' AND duration_s IS NULL)
    )
);
