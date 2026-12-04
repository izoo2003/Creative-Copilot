import { useEffect, useState } from "react";

import { ApiError, listAds, type AdRow } from "./api";

export function AdsPanel() {
  const [ads, setAds] = useState<AdRow[]>([]);
  const [banner, setBanner] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [phase, setPhase] = useState<"loading" | "ready" | "error">("loading");

  useEffect(() => {
    let stopped = false;

    async function load() {
      try {
        const rows = await listAds();
        if (stopped) return;
        setAds(rows);
        setPhase("ready");
      } catch (error) {
        if (!stopped) {
          setBanner(error instanceof ApiError ? error.message : "The ads could not be loaded.");
          setPhase("error");
        }
      }
    }

    void load();
    return () => {
      stopped = true;
    };
  }, []);

  const shown = ads.filter((ad) => matches(ad, query));
  const ready = phase === "ready" && ads.length > 0;

  return (
    <section className="ads" aria-label="Ads" aria-busy={phase === "loading"}>
      {banner ? (
        <p className="banner" role="alert">
          {banner}
        </p>
      ) : null}
      {phase === "error" ? null : ready ? null : (
        <div className="ads-status" role="status">
          <p>{phase === "loading" ? "Loading ads…" : "No ads yet."}</p>
          {phase === "loading" ? (
            <div className="ads-bars" aria-hidden="true">
              <span />
              <span />
              <span />
            </div>
          ) : null}
        </div>
      )}
      {ready ? (
      <>
      <div className="ads-find">
        <label htmlFor="ad-find">Find an ad</label>
        <input
          id="ad-find"
          type="search"
          value={query}
          placeholder="Name, campaign, or hook"
          onChange={(event) => setQuery(event.target.value)}
        />
        <p className="muted" aria-live="polite">
          {matchLabel(shown.length, query)}
        </p>
      </div>
      <div className="table-wrap ads-table">
        <table>
          <thead>
            <tr>
              <th>Ad</th>
              <th className="col-name col-wrap">Name</th>
              <th>Campaign</th>
              <th>Format</th>
              <th>Duration</th>
              <th className="col-wrap">Hook</th>
              <th className="col-wrap">CTA</th>
              <th>Launched</th>
              <th className="col-num">Spend</th>
              <th className="col-num">Impressions</th>
              <th className="col-num">Clicks</th>
              <th className="col-num">Purchases</th>
              <th className="col-num">Revenue</th>
              <th className="col-num">ROAS</th>
              <th className="col-num">CTR</th>
              <th className="col-num">Cost / purchase</th>
              <th className="col-num">CVR</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((ad) => (
              <tr key={ad.ad_id}>
                <td>{ad.ad_id}</td>
                <td className="col-name col-wrap">{ad.ad_name}</td>
                <td>{ad.campaign}</td>
                <td>{ad.format}</td>
                <td>{ad.duration_s == null ? "—" : `${ad.duration_s}s`}</td>
                <td className="col-wrap">{ad.hook}</td>
                <td className="col-wrap">{ad.cta}</td>
                <td>{ad.launched_on}</td>
                <td className="col-num">{money(ad.spend)}</td>
                <td className="col-num">{count(ad.impressions)}</td>
                <td className="col-num">{count(ad.clicks)}</td>
                <td className="col-num">{count(ad.purchases)}</td>
                <td className="col-num">{money(ad.revenue)}</td>
                <td className="col-num">{ratio(ad.roas)}</td>
                <td className="col-num">{percent(ad.ctr)}</td>
                <td className="col-num">{ad.cost_per_purchase == null ? "—" : money(ad.cost_per_purchase)}</td>
                <td className="col-num">{percent(ad.cvr)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      </>
      ) : null}
    </section>
  );
}

function matches(ad: AdRow, query: string): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return [ad.ad_id, ad.ad_name, ad.campaign, ad.hook, ad.cta].join("\n").toLowerCase().includes(needle);
}

function matchLabel(shown: number, query: string): string {
  if (query.trim() && shown === 0) return "No ads match that.";
  return shown === 1 ? "1 ad" : `${shown} ads`;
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
