import type { Evidence as EvidenceBody, EvidenceStep, ModelCall } from "./api";

export function EvidencePanel({
  evidence,
  calls,
  open,
}: {
  evidence?: EvidenceBody;
  calls?: ModelCall[];
  open: boolean;
}) {
  const steps = evidence?.steps ?? [];
  const unmatched = evidence?.unmatched_numbers ?? [];
  const modelCalls = calls ?? [];
  if (!steps.length && !modelCalls.length && !unmatched.length) return null;
  return (
    <details className="evidence" open={open}>
      <summary>Evidence</summary>
      {modelCalls.length ? <CallTable calls={modelCalls} /> : null}
      {steps.map((step, index) => (
        <Step key={`${step.tool}-${index}`} step={step} />
      ))}
      {unmatched.length ? (
        <p className="unmatched">Numbers not found in the tool output: {unmatched.join(", ")}</p>
      ) : null}
    </details>
  );
}

function CallTable({ calls }: { calls: ModelCall[] }) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Call</th>
            <th>Model</th>
            <th>Tokens</th>
            <th>Latency</th>
            <th>Cost</th>
          </tr>
        </thead>
        <tbody>
          {calls.map((call, index) => (
            <tr key={`${call.node}-${index}`}>
              <td>
                {call.node} · {call.kind}
              </td>
              <td>{call.model}</td>
              <td>{call.input_tokens + call.output_tokens}</td>
              <td>{call.latency_ms} ms</td>
              <td>${call.cost_usd.toFixed(4)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Step({ step }: { step: EvidenceStep }) {
  if (step.tool === "query_ad_data") return <AdStep step={step} />;
  if (step.tool === "search_documents") return <SearchStep step={step} />;
  return (
    <section className="step">
      <h3>{step.tool}</h3>
      {step.error ? <p>{step.error}</p> : null}
    </section>
  );
}

function AdStep({ step }: { step: EvidenceStep }) {
  const period = periodLabel(step);
  const rows = step.rows ?? [];
  const columns = rows.length ? Object.keys(rows[0]) : [];
  return (
    <section className="step">
      <h3>Ad data</h3>
      {period ? <p>{period}</p> : null}
      {step.error ? <p>{step.error}</p> : null}
      {step.sql ? <pre>{step.sql}</pre> : null}
      {rows.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {columns.map((column) => (
                  <th key={column}>{column}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={index}>
                  {columns.map((column) => (
                    <td key={column}>{cell(row[column])}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}

function SearchStep({ step }: { step: EvidenceStep }) {
  const passages = step.passages ?? [];
  return (
    <section className="step">
      <h3>Documents</h3>
      {step.query ? <p>Query: {step.query}</p> : null}
      {step.error ? <p>{step.error}</p> : null}
      {step.abstained ? <p>The file does not mention this.</p> : null}
      {passages.map((passage) => (
        <article key={passage.cite_id} className="passage">
          <p className="passage-title">
            {passage.cite_id} · {passage.document_name || "Document"}
            {pageLabel(passage) ? ` · ${pageLabel(passage)}` : ""}
            {passage.section_title ? ` · ${passage.section_title}` : ""}
          </p>
          <p>{passage.text}</p>
        </article>
      ))}
    </section>
  );
}

function periodLabel(step: EvidenceStep): string | null {
  const period = step.period;
  if (!period) return null;
  if (period.start && period.end) return `${period.kind ?? "period"} · ${period.start} to ${period.end}`;
  return period.kind ?? null;
}

function pageLabel(passage: { page_start?: number | null; page_end?: number | null }): string | null {
  if (passage.page_start == null) return null;
  if (passage.page_end == null || passage.page_end === passage.page_start) return `p.${passage.page_start}`;
  return `p.${passage.page_start}–${passage.page_end}`;
}

function cell(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
  return String(value);
}
