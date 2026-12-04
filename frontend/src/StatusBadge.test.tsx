import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StatusBadge } from "./StatusBadge";

describe("StatusBadge", () => {
  it("keeps a failed upload specific", () => {
    render(
      <StatusBadge
        upload={{
          document_id: "doc-1",
          filename: "notes.pdf",
          status: "failed",
          stage: null,
          progress: null,
          error: "That file is too large.",
          page_count: null,
          chunk_count: null,
        }}
      />,
    );
    expect(screen.getByText("Failed: That file is too large.")).toBeInTheDocument();
  });
});
