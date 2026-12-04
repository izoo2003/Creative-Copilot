import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { EvidencePanel } from "./Evidence";

describe("EvidencePanel", () => {
  it("shows the period and a result without the SQL", () => {
    render(
      <EvidencePanel
        open
        calls={[]}
        evidence={{
          steps: [
            {
              tool: "query_ad_data",
              period: { kind: "last_30_days", start: "2026-11-05", end: "2026-12-04" },
              sql: "SELECT ad_id FROM ad_metrics",
              rows: [{ ad_id: "AD-0001" }],
            },
          ],
          unmatched_numbers: [],
        }}
      />,
    );

    expect(screen.queryByText(/SELECT ad_id/)).not.toBeInTheDocument();
    expect(screen.getByText(/last_30_days/)).toBeInTheDocument();
    expect(screen.getByText("AD-0001")).toBeInTheDocument();
  });
});
