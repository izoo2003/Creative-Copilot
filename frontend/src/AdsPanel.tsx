import { useEffect, useState } from "react";

import { ApiError, listAds, type AdRow } from "./api";

export function AdsPanel() {
  const [ads, setAds] = useState<AdRow[]>([]);
  const [banner, setBanner] = useState<string | null>(null);

  useEffect(() => {
    let stopped = false;

    async function load() {
      try {
        const rows = await listAds();
        if (!stopped) setAds(rows);
      } catch (error) {
        if (!stopped) {
          setBanner(error instanceof ApiError ? error.message : "The ads could not be loaded.");
        }
      }
    }

    void load();
    return () => {
      stopped = true;
    };
  }, []);

  return (
    <section className="ads" aria-label="Ads">
      {banner ? (
        <p className="banner" role="alert">
          {banner}
        </p>
      ) : null}
      <div className="table-wrap ads-table">
        <table>
          <thead>
            <tr>
              <th>Ad</th>
              <th>Name</th>
              <th>Campaign</th>
              <th>Format</th>
              <th>Duration</th>
              <th>Hook</th>
              <th>CTA</th>
              <th>Launched</th>
              <th>Spend</th>
              <th>Impressions</th>
              <th>Clicks</th>
              <th>Purchases</th>
              <th>Revenue</th>
              <th>ROAS</th>
              <th>CTR</th>
              <th>Cost / purchase</th>
              <th>CVR</th>
            </tr>
          </thead>
          <tbody>
            {ads.map((ad) => (
              <tr key={ad.ad_id}>
                <td>{ad.ad_id}</td>
                <td>{ad.ad_name}</td>
                <td>{ad.campaign}</td>
                <td>{ad.format}</td>
                <td>{ad.duration_s == null ? "—" : `${ad.duration_s}s`}</td>
                <td>{ad.hook}</td>
                <td>{ad.cta}</td>
                <td>{ad.launched_on}</td>
                <td>{money(ad.spend)}</td>
                <td>{count(ad.impressions)}</td>
                <td>{count(ad.clicks)}</td>
                <td>{count(ad.purchases)}</td>
                <td>{money(ad.revenue)}</td>
                <td>{ratio(ad.roas)}</td>
                <td>{percent(ad.ctr)}</td>
                <td>{ad.cost_per_purchase == null ? "—" : money(ad.cost_per_purchase)}</td>
                <td>{percent(ad.cvr)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {ads.length === 0 && !banner ? <p className="muted">Loading ads…</p> : null}
    </section>
  );
}

function money(value: number): string {
  return value.toLocaleString("en-PK", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function count(value: number): string {
  return value.toLocaleString("en-PK");
}

function ratio(value: number | null): string {
  if (value == null) return "—";
  return value.toFixed(2);
}

function percent(value: number | null): string {
  if (value == null) return "—";
  return `${(value * 100).toFixed(2)}%`;
}
