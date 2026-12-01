-- One row in, one row out. Zero denominators stay null, never infinity.

CREATE VIEW ad_metrics AS
SELECT
    ads.*,
    ads.revenue / NULLIF(ads.spend, 0) AS roas,
    ads.clicks::numeric / NULLIF(ads.impressions, 0) AS ctr,
    ads.spend / NULLIF(ads.purchases, 0) AS cost_per_purchase,
    ads.purchases::numeric / NULLIF(ads.clicks, 0) AS cvr
FROM ads;
