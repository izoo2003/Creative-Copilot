import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Citations } from "./CitationChip";

describe("Citations", () => {
  it("opens one passage at a time and leaves an empty chip as text", () => {
    render(
      <Citations
        citations={[
          { cite_id: "C1", document_name: "Brand_Guide.pdf", page_start: 3, text: "Speak plainly." },
          { cite_id: "C2", document_name: "Brief.txt", page_start: 1, page_end: 2, snippet: "Only the snippet." },
          { cite_id: "C3", document_name: "Empty.pdf", page_start: 1 },
        ]}
      />,
    );

    expect(screen.getByText("Empty.pdf · p.1").closest("button")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Brand_Guide.pdf · p.3" }));
    expect(screen.getByText("Speak plainly.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Brief\.txt/ }));
    expect(screen.queryByText("Speak plainly.")).not.toBeInTheDocument();
    expect(screen.getByText("Only the snippet.")).toBeInTheDocument();
  });
});
