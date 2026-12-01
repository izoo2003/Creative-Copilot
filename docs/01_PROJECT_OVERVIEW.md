# Creative Copilot — Project Overview

> Companion docs: [Implementation Plan](02_IMPLEMENTATION_PLAN.md) · [Tech Stack](03_TECH_STACK.md) · [Requirements](04_REQUIREMENTS.md)

## 1. What it is

**Creative Copilot** is a chat agent for marketing teams. In a single conversation, a user can ask questions about:

1. **Stored data** — a table of ad performance (spend, impressions, clicks, purchases, revenue, hooks, CTAs…), and
2. **Uploaded material** — brand guides, campaign briefs, notes (PDF/text), and optionally a video ad.

The agent decides on its own whether to query the ad table, search the uploaded material, or do both, then answers. Two guarantees define the product:

- **Numbers are computed by code, never estimated by the model.** (ROAS = revenue ÷ spend, CTR = clicks ÷ impressions, cost per purchase = spend ÷ purchases — all calculated in SQL.)
- **Answers from uploads say where they came from** (document + page, or video timestamp) — and when the material doesn't cover a question, the agent says so instead of inventing an answer.

## 2. Why we are building it (context)

This is the take-home for an AI Engineer role at a company that builds chat-agent products for marketing teams. The reviewers state clearly that they judge **how well what we built is implemented, not how much we built**. They read the README before the code, and they will try to take one bad answer and trace why it happened. So the project is optimised for:

| They judge | So we optimise for |
|---|---|
| How you thought about it | A README with clear decisions, trade-offs, assumptions, limitations |
| Stack | Few, boring, defensible choices — each with a one-line reason |
| Code structure | Hard boundaries: ingestion / retrieval / ad-data / agent / API |
| LLM observability | Every turn and every upload traced; one click from answer → trace → cost |

## 3. Core objectives (what "done well" means)

| # | Objective | How we will know (acceptance) |
|---|---|---|
| O1 | **Correct routing** — agent picks ad-data tool, document tool, both, or neither | Eval set checks which tools were called per question |
| O2 | **Numbers from data** — no estimated figures | Eval compares answers to golden SQL; metric formulas live in one SQL view |
| O3 | **Grounded, cited answers from uploads** | Every document-based claim carries `[doc · page/timestamp]`; unknown → "the guide doesn't say" |
| O4 | **Durable multi-turn conversation** | Restart the API mid-chat; "Of those five…" still works (state in Postgres) |
| O5 | **Background ingestion with status** | Upload returns immediately; client polls `queued → processing → ready/failed`; crash-safe |
| O6 | **Full observability** | Every chat turn and upload traced; each LLM call, tool call, graph node has inputs/outputs/tokens/latency/cost; grouped by conversation |
| O7 | **Measurable quality** | 8–10 question eval set + `make eval` script with pass/fail report |
| O8 | **Easy to run & easy to read** | One command to start everything; `.env.example`; README with diagram |

**Stretch objectives** (only after O1–O8 are solid; ordered by value-for-effort in the plan): video ingestion with timestamp citations, streaming (SSE), cost shown per conversation in the UI, per-user data isolation, MCP server for the tools, evals in CI, deployed demo.

## 4. Scope

| In scope (must) | Stretch (if time) | Out of scope (say so in README) |
|---|---|---|
| LangGraph agent, Postgres-persisted state | Video ingestion + timestamps | Real ad-platform integrations (Meta/Google Ads APIs) |
| Seeded `ads` table (40 synthetic ads) | SSE streaming | Auth/accounts beyond a simple demo user |
| PDF + text upload, background processing, status endpoint | Tenant isolation | OCR-grade scanned-document pipeline |
| Hybrid retrieval with page-level citations | MCP server | Reranking models, fine-tuning |
| Phoenix tracing + cost + eval runner | CI running evals | Autoscaling / production hardening |
| Minimal React UI (upload, status, chat) | Deployed URL | Multi-language support |
| Docker Compose one-command start | Cost-in-UI | Charts/dashboards |

## 5. User journey

1. Open the UI → empty chat, upload panel.
2. Drop `Brand_Guide.pdf` → badge goes **Queued → Processing (parsing / embedding) → Ready**.
3. Ask *"What are the main rules in the brand guide?"* → answer with citation chips (`Brand_Guide.pdf · p.3`).
4. Ask *"Which five ads had the best ROAS last month?"* → table-like answer; numbers come from SQL.
5. Ask *"Do the hooks of our five highest-CTR ads follow the brand guide?"* → agent uses **both** sources; points to the rules broken.
6. Ask *"Of those five, which had the lowest cost per purchase?"* → follow-up resolved from conversation state.
7. Ask *"What does the guide say about discounts?"* → "The guide doesn't mention discounts."
8. Click **View trace** → Phoenix shows the full tree for that answer, with tokens, latency, cost.

## 6. High-level architecture

```mermaid
flowchart LR
  UI["React UI (Vite + TS)"] -->|"POST /api/uploads"| API["FastAPI API"]
  UI -->|"GET /api/uploads/:id (poll)"| API
  UI -->|"POST /api/conversations/:id/messages"| API
  API -->|"insert document + job"| PG[("Postgres + pgvector")]
  W["Worker (same codebase)"] -->|"claim job (SKIP LOCKED)"| PG
  W -->|"parse, chunk, embed, store"| PG
  W -->|"embeddings / video analysis"| GEM["Gemini API"]
  API --> AG["LangGraph agent"]
  AG -->|"query_ad_data (SQL)"| PG
  AG -->|"search_documents (hybrid)"| PG
  AG -->|"LLM calls"| GEM
  AG -.->|"checkpoints (thread = conversation)"| PG
  API -.->|"OTLP traces"| PH["Phoenix"]
  W -.->|"OTLP traces"| PH
  AG -.->|"OTLP traces"| PH
```

### Agent graph (LangGraph)

```mermaid
flowchart TD
  S(["START"]) --> L["load_context (date, last results, doc list)"]
  L --> A["agent (LLM decides: tools or answer)"]
  A -->|"tool calls"| T["tools: query_ad_data, search_documents"]
  T --> A
  A -->|"final answer"| V["verify (citation ids valid, numbers grounded)"]
  V --> E(["END"])
```

The "decision" requirement is met by tool-calling: the model sees two well-described tools and chooses zero, one, or both (in parallel or in sequence). No separate router LLM call.

## 7. Data model (Postgres)

| Table | Purpose |
|---|---|
| `ads` + view `ad_metrics` | Seeded ad rows; the view defines ROAS, CTR, CPA, CVR **once** |
| `documents` | One row per upload: kind (pdf/text/video), status, stage, progress, error, owner |
| `chunks` | Retrieval units: text, embedding, full-text vector, page range / section / timestamps |
| `jobs` | Background queue (claimed with `FOR UPDATE SKIP LOCKED`, retries, stale-lock recovery) |
| `conversations` | Conversation list (id, title, owner) |
| `llm_usage` | One row per LLM/embedding call: node, model, tokens, latency, cost, trace id |
| LangGraph checkpoint tables | Created by the library; hold full conversation state per thread |

## 8. How a chat turn works

1. `POST /api/conversations/{id}/messages` with the user's text.
2. Graph loads state from the Postgres checkpointer (`thread_id = conversation id`).
3. `load_context` injects today's date (so "last month" is resolvable), the list of ready documents, and the previous ad-result set (so "those five" is resolvable).
4. `agent` calls the LLM with the tools bound. It may call `query_ad_data`, `search_documents`, or both, possibly in several rounds.
5. Tools return compact results: ad rows + the exact SQL used, or numbered chunks `[C1]…` with doc/page metadata.
6. `agent` writes the answer citing `[C#]`; `verify` checks that cited ids exist and logs numbers not found in tool output.
7. API returns: answer, structured citations, tools used, `trace_id`, token/cost summary. State is checkpointed.

## 9. How an upload works

1. `POST /api/uploads` validates type/size, stores the bytes, creates a `documents` row (`queued`) and a `jobs` row; returns `202` + `document_id` immediately.
2. Worker claims the job → **parse** (page-aware) → **chunk** (structure-aware, keeps numbered rules intact) → **embed** (batched) → **store** → mark `ready`. Each stage updates `documents.stage` so the UI can show progress.
3. Failures set `failed` with a human-readable error; transient errors retry with backoff; a crashed worker's job is recovered after a lock timeout.
4. The whole run is one trace (spans per stage), tagged with the document id.

## 10. How the assignment's questions map to the design

| # | Question | Path | Proof in the trace |
|---|---|---|---|
| 1 | Main rules in brand guide | `search_documents` | Retrieved chunks + page numbers |
| 2 | Top 5 ROAS last month | `query_ad_data(metric=roas, period=last_month, limit=5)` | SQL + rows |
| 3 | Hooks of top-5 CTR vs brand guide | `query_ad_data` → `search_documents` → LLM compares | Both tool spans in one turn |
| 4 | "Of those five, lowest cost per purchase?" | `query_ad_data(ad_ids = previous result)` | State from checkpoint, SQL with `ad_id IN (…)` |
| 5 | Guide on discounts (absent) | `search_documents` → no relevant passage → abstain | Low-score retrieval, no citation fabricated |
| 6* | Summarise uploaded video, key moments | `search_documents` over video chunks (+ summary chunk) | Timestamps from chunk metadata |
| 7* | Video opening vs top-CTR hooks | Both tools | Video chunk + SQL result |

\* only if video ingestion is built.

## 11. Design principles

1. **Code computes, model explains.** The LLM never does arithmetic on data.
2. **Cite or abstain.** Every document claim is traceable to a chunk; no chunk → say so.
3. **State lives in the database.** Process memory holds nothing that matters.
4. **One retrieval path for everything.** PDFs, text and (stretch) videos all become `chunks` with metadata.
5. **Domain logic is framework-free.** `ads/` and `retrieval/` are plain Python; LangGraph/MCP wrap them. Easier to test, reuse, defend.
6. **Trace everything, cost everything.** If it calls a model, it has a span and a `llm_usage` row.
7. **Small and boring.** Prefer one Postgres over four services. Complexity must buy something we can name.

## 12. Assumptions (copy these into the README)

- "Last month" = the **previous calendar month** relative to the current date (app timezone `Asia/Karachi`), matched on `launched_on` (the only date column).
- Seed dates are generated **relative to the run date**, so "last month" always has data when reviewers run it.
- "Best ROAS / highest CTR" = highest value; ads with zero spend/impressions/purchases are excluded or handled with `NULLIF` (cost per purchase is `NULL`, not infinity).
- When grouping (by campaign/format), ratios are **ratio of sums**, not average of ratios.
- Ad money is PKR; LLM cost is reported in USD at list price (free tier means actual spend may be $0).
- Uploaded documents belong to the user's library and are searchable across that user's conversations; the optional `conversation_id` on upload is used only to group traces.
- English-language documents; text-layer PDFs (scanned PDFs: best-effort / clear failure message).
- Single demo user unless the isolation stretch is built (schema carries `user_id` from day one).

## 13. Definition of done (project level)

- [ ] `docker compose up --build` on a clean clone + filled `.env` → everything healthy
- [ ] Questions 1–5 behave as specified, including abstention and follow-up
- [ ] Restarting the API container does not lose a conversation
- [ ] Upload shows live status; failed uploads show a useful error
- [ ] Any answer → one click to its trace with tokens, latency, cost
- [ ] `make eval` runs the 8–10 question set and prints a pass/fail table
- [ ] README covers: run steps, architecture diagram, decisions & trade-offs, assumptions, limitations, "another week", cost per turn / per upload
- [ ] No secrets in git history; `.env.example` complete
- [ ] ≤5-minute recording: upload → 3–4 questions → open a trace
