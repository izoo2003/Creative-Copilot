import type { Citation } from "./api";

export function CitationChip({ citation }: { citation: Citation }) {
  const name = citation.document_name || "Document";
  const pages = pageLabel(citation);
  const label = pages ? `${name} · ${pages}` : name;
  return (
    <span className="chip" title={citation.snippet || undefined}>
      {label}
    </span>
  );
}

function pageLabel(citation: Citation): string | null {
  if (citation.page_start == null) return null;
  if (citation.page_end == null || citation.page_end === citation.page_start) {
    return `p.${citation.page_start}`;
  }
  return `p.${citation.page_start}–${citation.page_end}`;
}
