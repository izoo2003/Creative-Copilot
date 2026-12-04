import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, listAds, type AdRow } from "./api";
import { AdsPanel } from "./AdsPanel";

vi.mock("./api", () => {
  class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  }
  return { ApiError, listAds: vi.fn() };
});

function ad(name: string, id: string): AdRow {
  return {
    ad_id: id,
    ad_name: name,
    campaign: "Launch",
    format: "image",
    duration_s: null,
    hook: "hello",
    cta: "Shop",
    launched_on: "2026-11-01",
    spend: 10,
    impressions: 100,
    clicks: 5,
    purchases: 1,
    revenue: 20,
    roas: 2,
    ctr: 0.05,
    cost_per_purchase: 10,
    cvr: 0.2,
  };
}

describe("AdsPanel", () => {
  beforeEach(() => {
    vi.mocked(listAds).mockReset();
  });

  it("shows loading in place of the table", () => {
    vi.mocked(listAds).mockReturnValue(new Promise(() => {}));
    render(<AdsPanel />);
    expect(screen.getByRole("region", { name: "Ads" })).toHaveAttribute("aria-busy", "true");
    expect(screen.getByText("Loading ads…")).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Name" })).not.toBeInTheDocument();
    expect(screen.queryByRole("searchbox", { name: "Find an ad" })).not.toBeInTheDocument();
  });

  it("filters a loaded list and keeps the headers when nothing matches", async () => {
    vi.mocked(listAds).mockResolvedValue([ad("Night Balm", "AD-0001"), ad("Day Cream", "AD-0002")]);
    render(<AdsPanel />);
    expect(await screen.findByRole("columnheader", { name: "Name" })).toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox", { name: "Find an ad" }), { target: { value: "Night" } });
    expect(screen.getByText("Night Balm")).toBeInTheDocument();
    expect(screen.queryByText("Day Cream")).not.toBeInTheDocument();
    expect(screen.getByText("1 ad")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("searchbox", { name: "Find an ad" }), { target: { value: "zzzz" } });
    expect(screen.getByText("No ads match that.")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Name" })).toBeInTheDocument();
  });

  it("shows the alert and no table when the request fails", async () => {
    vi.mocked(listAds).mockRejectedValue(new ApiError(500, "The ads could not be loaded."));
    render(<AdsPanel />);
    expect(await screen.findByRole("alert")).toHaveTextContent("The ads could not be loaded.");
    expect(screen.queryByRole("columnheader", { name: "Name" })).not.toBeInTheDocument();
    expect(screen.queryByText("Loading ads…")).not.toBeInTheDocument();
  });

  it("says there are no ads when the catalog is empty", async () => {
    vi.mocked(listAds).mockResolvedValue([]);
    render(<AdsPanel />);
    expect(await screen.findByText("No ads yet.")).toBeInTheDocument();
    expect(screen.queryByRole("columnheader", { name: "Name" })).not.toBeInTheDocument();
  });
});
