import { useId, useState } from "react";

import type { Citation } from "./api";

export function Citations({ citations }: { citations: Citation[] }) {
  const [openId, setOpenId] = useState<string | null>(null);
  const panelId = useId();
  const open = citations.find((citation) => citation.cite_id === openId && passageText(citation));

  return (
    <>
      <div className="chips">
        {citations.map((citation) => {
          const text = passageText(citation);
          const label = chipLabel(citation);
          if (!text) {
            return (
              <span key={citation.cite_id} className="chip">
                {label}
              </span>
            );
          }
          const expanded = citation.cite_id === openId;
          return (
            <button
              key={citation.cite_id}
              type="button"
              className={expanded ? "chip chip-on" : "chip"}
              aria-expanded={expanded}
              aria-controls={expanded ? panelId : undefined}
              onClick={() => setOpenId(expanded ? null : citation.cite_id)}
            >
              {label}
            </button>
          );
        })}
      </div>
      {open ? (
        <article id={panelId} className="passage">
          <p className="passage-title">{passageTitle(open)}</p>
          <p>{passageText(open)}</p>
        </article>
      ) : null}
    </>
  );
}

function chipLabel(citation: Citation): string {
  const name = citation.document_name || "Document";
  const pages = pageLabel(citation);
  return pages ? `${name} · ${pages}` : name;
}

function passageTitle(citation: Citation): string {
  const parts = [citation.document_name || "Document"];
  const pages = pageLabel(citation);
  if (pages) parts.push(pages);
  if (citation.section_title) parts.push(citation.section_title);
  return parts.join(" · ");
}

function passageText(citation: Citation): string {
  return citation.text?.trim() || citation.snippet?.trim() || "";
}

function pageLabel(citation: Citation): string | null {
  if (citation.page_start == null) return null;
  if (citation.page_end == null || citation.page_end === citation.page_start) {
    return `p.${citation.page_start}`;
  }
  return `p.${citation.page_start}–${citation.page_end}`;
}
