# Creative Copilot — Implementation Plan

> Companion docs: [Project Overview](01_PROJECT_OVERVIEW.md) · [Tech Stack](03_TECH_STACK.md) · [Requirements](04_REQUIREMENTS.md)

This is the build order. Each phase is small enough to finish, test and commit on its own, and each phase leaves the repo in a working state. The order is chosen so that the **riskiest, most-judged parts (retrieval, agent, tracing) get built early**, and polish (UI, README) comes last but is never skipped.

---

## 0. How to work with Cursor on this

The assignment says AI-written code is fine, but you must be able to **explain and defend every part** in the final round. So use Cursor as a fast pair, not an autopilot.

**Working rules**

1. **One phase at a time.** Paste the phase's "Cursor prompt" below, attach the three docs with `@` (Overview, Tech Stack, Requirements) so it never invents its own stack or schema.
2. **Plan mode first, then agent mode.** Ask Cursor to propose the file list and function signatures; approve; then let it write code.
3. **Tests before moving on.** Each phase has a "Done when" check. Run it yourself, don't trust "it should work".
4. **Commit per phase** with a meaningful message (`feat(ingestion): page-aware PDF parser`). A clean history also helps in the walkthrough.
5. **Read every diff.** For each file ask yourself: "Could I explain this on a call?" If not, ask Cursor to explain it, or simplify it.
6. **Keep a `DECISIONS.md` scratch file** as you go (1–2 lines per decision, plus what broke). It becomes 70% of your README.
7. **Add a `.cursor/rules/` file** (see Requirements doc §10) so Cursor follows the boundaries: `ads/` and `retrieval/` stay framework-free; no secrets in code; every model call goes through the traced client wrapper.

**Standing instruction to paste at the start of every Cursor chat:**

> You are helping build "Creative Copilot". Follow the attached Overview, Tech Stack and Requirements docs exactly. Do not add dependencies, services or features that are not in them. Keep modules framework-free where the docs say so. Write small functions, type hints, and a test for anything with logic. Ask me before changing the schema.

---

## 1. Time budget (36-hour window)

The 36 hours are wall-clock, including sleep and breaks. Plan for **~26 hours of focused work** and keep ~10 hours as buffer.

| Phase | What | Est. |
|---|---|---|
| 0 | Repo skeleton, Docker Compose with Postgres + Phoenix, config | 1.0 h |
| 1 | Schema, migrations, seed script, `ad_metrics` view | 1.5 h |
| 2 | Ad-data module + `query_ad_data` (framework-free) + tests | 2.0 h |
| 3 | Upload API, jobs table, worker, parse → chunk → embed → store | 4.0 h |
| 4 | Hybrid retrieval + citations + abstention | 2.5 h |
| 5 | LangGraph agent, Postgres checkpointer, chat API, verify node | 4.0 h |
| 6 | Observability: Phoenix tracing, `llm_usage`, cost, trace ids | 2.5 h |
| 7 | Eval set + `make eval` runner | 2.0 h |
| 8 | Minimal React UI | 2.5 h |
| 9 | Compose polish, Makefile, clean-clone test | 1.5 h |
| 10 | README, diagram, recording | 3.0 h |
| | **Core total** | **≈ 26.5 h** |
| S | Stretch (only if core is solid): video, SSE, cost-in-UI, deploy | up to 4 h |

**Rule:** if you are at hour 24 and phase 7 isn't done, stop adding anything and finish evals, README and recording. A smaller project built well counts more than a complete one built in a rush.

---

## 2. Target repository layout

```
creative-copilot/
├── README.md                    # written last, from DECISIONS.md
├── docker-compose.yml
├── Makefile
├── .env.example
├── .gitignore  .dockerignore
├── docs/                        # these planning docs + architecture diagram
├── backend/
│   ├── pyproject.toml           # uv-managed
│   ├── Dockerfile
│   ├── migrations/              # plain .sql files, applied in order
│   │   ├── 001_init.sql
│   │   ├── 002_ad_metrics_view.sql
│   │   └── ...
│   ├── scripts/
│   │   ├── seed_ads.py          # deterministic, dates relative to today
│   │   └── make_fixtures.py     # (optional) generates sample brand guide PDF
│   ├── src/copilot/
│   │   ├── config.py            # pydantic-settings, one place for env
│   │   ├── db.py                # psycopg pool, migration runner
│   │   ├── llm/                 # Gemini client wrapper, pricing table, usage logging
│   │   ├── ads/                 # PURE PYTHON: query builder + metric definitions
│   │   ├── retrieval/           # PURE PYTHON: hybrid search, RRF, thresholds
│   │   ├── ingestion/           # parse, chunk, embed, store, pipeline
│   │   ├── jobs/                # queue (claim/complete/fail/recover) + worker loop
│   │   ├── agent/               # LangGraph: state, nodes, tools (thin wrappers), prompts
│   │   ├── obs/                 # tracing setup, span helpers, trace-id utils
│   │   └── api/                 # FastAPI app, routes, schemas
│   ├── evals/
│   │   ├── questions.yaml       # 8–10 questions + expectations
│   │   └── run_evals.py
│   └── tests/
│       ├── unit/                # ads, chunking, rrf, job queue
│       └── integration/         # upload → ready → chat (marked, needs DB)
├── frontend/
│   ├── package.json  vite.config.ts  Dockerfile
│   └── src/ (UploadPanel, Chat, CitationChip, StatusBadge, api.ts)
└── fixtures/
    ├── Brand_Guide.pdf          # your own made-up guide (see Requirements §8)
    ├── campaign_notes.txt
    └── sample_ad.mp4            # (stretch)
```

**Boundary rule:** `ads/` and `retrieval/` import nothing from `agent/` or `api/`. `agent/tools.py` is a thin adapter that calls them. This is what lets you add an MCP server later in ~30 minutes, and it is exactly what the reviewers' "code structure" criterion asks for.

---

## 3. Phases

### Phase 0 — Skeleton & infrastructure (≈1 h)

**Goal:** `docker compose up` starts Postgres (with pgvector), Phoenix, and an API that answers `/health`.

**Tasks**
- [ ] Create repo, `.gitignore` (include `.env`, `node_modules`, `__pycache__`, `.venv`), `.env.example`.
- [ ] `backend/pyproject.toml` with `uv`; install core deps only (see Requirements §4).
- [ ] `config.py` using `pydantic-settings`; every env var read here and nowhere else.
- [ ] `docker-compose.yml`: `db` (pgvector image, healthcheck), `phoenix`, `api`, `worker`, `web`. At this stage `worker` and `web` can be stubs.
- [ ] `db.py`: connection pool + a tiny migration runner (apply `migrations/*.sql` in order, track in a `schema_migrations` table). Run on API startup.
- [ ] `Makefile` targets: `up`, `down`, `logs`, `seed`, `test`, `eval`.

**Cursor prompt**
> Phase 0. Create the repo skeleton from the layout in the Implementation Plan §2. Set up docker-compose with a pgvector Postgres 16 (with healthcheck), Arize Phoenix, and a FastAPI api container with `/health`. Add `config.py` with pydantic-settings and a SQL-file migration runner that executes on startup. No other features yet.

**Done when:** `docker compose up --build` is green; `curl localhost:8000/health` returns ok; Phoenix UI opens; `CREATE EXTENSION vector` succeeded (migration 001).

---

### Phase 1 — Schema, seed data, metrics view (≈1.5 h)

**Goal:** All tables exist; 40 deterministic synthetic ads are loaded; metric formulas live in exactly one place.

**Tasks**
- [ ] `001_init.sql`: `ads`, `documents`, `chunks`, `jobs`, `conversations`, `llm_usage` (+ `user_id` column on user-owned tables from day one).
- [ ] `chunks`: `embedding vector(768)`, `tsv tsvector` (generated column), HNSW index on embedding (cosine), GIN index on `tsv`, plus `(document_id)` index.
- [ ] `002_ad_metrics_view.sql`: view `ad_metrics` adding `roas`, `ctr`, `cpa` (cost per purchase), `cvr`, all with `NULLIF` denominators.
- [ ] `seed_ads.py`: `random.seed(42)`; **launched_on generated relative to today** so "last month" always has ≥ 12 ads; mix of video/image (`duration_s` only for video); campaigns (3–5); realistic hooks and CTAs; include a few edge cases (an ad with 0 purchases, a tie-free top-5 for ROAS and CTR). Make the script idempotent (truncate + insert, or upsert).
- [ ] Deliberately write some **top-CTR hooks that break typical brand rules** (ALL CAPS, fake urgency, medical/absolute claims, emojis) so Question 3 has something to find. Keep a short note of which ads are "designed to violate" in `DECISIONS.md` (don't mention it in the DB).

**Cursor prompt**
> Phase 1. Write migrations 001 and 002 and `scripts/seed_ads.py` per the Overview §7 and Requirements §6/§8. Metrics (roas, ctr, cpa, cvr) must be defined only in the `ad_metrics` view with NULLIF on denominators. The seed script must be deterministic (seed 42), idempotent, generate ≥40 ads, and set `launched_on` relative to today across the previous 3 calendar months, with at least 12 ads in the previous calendar month (timezone Asia/Karachi).

**Done when:** `make seed` prints counts; `SELECT * FROM ad_metrics ORDER BY roas DESC LIMIT 5` returns sensible numbers; re-running seed doesn't duplicate rows.

---

### Phase 2 — Ad-data module and `query_ad_data` (≈2 h)

**Goal:** A pure-Python function that turns a *structured request* into parameterised SQL and returns rows plus the SQL used.

**Design**
```
query_ad_data(
  metric:      roas | ctr | cpa | cvr | spend | revenue | purchases | clicks | impressions,
  period:      last_month | this_month | last_30_days | all_time | {start, end},
  order:       desc | asc,
  limit:       1..50,
  ad_ids:      optional list[str]       # enables "of those five…"
  filters:     optional {format, campaign}
  group_by:    optional none | campaign | format   # ratio-of-sums
)
→ { rows: [...], sql: "...", params: {...}, period_resolved: {start, end} }
```

**Tasks**
- [ ] Whitelist metrics/columns/group-bys in code (enums). **No free-form SQL from the model.** The model picks parameters; code builds the query.
- [ ] Period resolver: "last month" = previous calendar month in `Asia/Karachi`, based on `launched_on`. Return the resolved dates in the result so the answer (and the trace) can state them.
- [ ] Grouped queries compute ratios as **ratio of sums** (`SUM(revenue)/NULLIF(SUM(spend),0)`), not an average of ratios.
- [ ] Exclude `NULL` metric values when ranking (don't let `NULL` sort first).
- [ ] Return the executed SQL string + params for transparency (shows up in the trace and optionally in the UI).
- [ ] Unit tests: period boundaries (month start/end, year rollover), tie ordering (stable secondary sort on `ad_id`), NULL handling, `ad_ids` filter, grouped ratios.

**Cursor prompt**
> Phase 2. Implement `copilot/ads/` as framework-free Python: enums for metrics/periods, a query builder that produces parameterised SQL against the `ad_metrics` view (psycopg), a period resolver for Asia/Karachi, and a `query_ad_data` function returning rows + sql + params + resolved period. No LLM or LangGraph imports. Add pytest unit tests for period edge cases, NULL ranking, ad_ids filtering and ratio-of-sums grouping.

**Done when:** tests pass; calling the function for `roas / last_month / limit 5` returns 5 rows and the SQL string.

---

### Phase 3 — Upload API, job queue, worker, ingestion pipeline (≈4 h)

**Goal:** `POST /api/uploads` returns instantly; a separate worker turns a PDF/text file into embedded chunks with live status; crash-safe.

**3a. Upload endpoint (≈45 min)**
- [ ] `POST /api/uploads` (multipart): validate extension + magic bytes (`%PDF`), size ≤ `MAX_UPLOAD_MB`, non-empty. Store bytes (see Tech Stack: Postgres `bytea` behind a `FileStore` interface). Insert `documents(status='queued')` and `jobs(status='queued')` **in one transaction**. Return `202 {document_id, status}`.
- [ ] `GET /api/uploads/{id}` → `{status, stage, progress, error, page_count, chunk_count}`.
- [ ] `GET /api/uploads` → the user's documents.
- [ ] Optional `conversation_id` form field, stored only to group traces.

**3b. Job queue (≈1 h)**
- [ ] Claim with `UPDATE jobs SET status='processing', locked_at=now(), locked_by=:worker, attempts=attempts+1 WHERE id=(SELECT id FROM jobs WHERE status='queued' AND run_after<=now() ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING *`.
- [ ] Complete / fail / retry with exponential backoff (`run_after = now() + backoff`), `max_attempts=3`.
- [ ] **Stale-lock recovery:** jobs `processing` with `locked_at` older than N minutes go back to `queued` (run at worker start and periodically).
- [ ] Worker loop: poll every ~1–2 s; graceful shutdown on SIGTERM.
- [ ] Unit/integration test: two workers never claim the same job; a "killed" worker's job is recovered.

**3c. Pipeline stages (≈2 h)** — each stage updates `documents.stage` + `progress` so the UI can show real progress.
1. **parse** — PDF → list of `(page_number, text)` using a page-aware parser; text files → single "page" (or split by headings/line count). Detect empty text layer (scanned PDF) → fail with a clear message.
2. **chunk** — structure-aware: respect headings and **numbered/bulleted rules** so one rule isn't split across chunks; target ~250–450 tokens, small overlap; every chunk keeps `page_start`, `page_end`, `section_title`, `chunk_index`. Never merge text across a document boundary.
3. **embed** — batched calls to the embedding model with retry/backoff on 429/5xx; log each batch to `llm_usage`.
4. **store** — in one transaction: delete any existing chunks for this document (idempotent re-runs), insert new chunks, set `status='ready'`.
- [ ] On any exception: `status='failed'`, `error` = short human-readable message (full stack stays in logs/trace).
- [ ] Wrap the whole run in one trace with a child span per stage (Phase 6 hooks into this).

**Cursor prompt**
> Phase 3. Implement the upload endpoint, `jobs` queue and worker described in Implementation Plan §3 (3a–3c). Use psycopg with `FOR UPDATE SKIP LOCKED`; implement retry with backoff and stale-lock recovery. Pipeline stages: parse (page-aware, PyMuPDF), chunk (structure-aware, keep numbered rules intact, store page_start/page_end/section_title), embed (batched, 768 dims, retry on 429), store (transactional, idempotent). Update documents.stage/progress at each stage. Include tests for the queue and the chunker.

**Done when:** uploading `Brand_Guide.pdf` returns 202 in <1 s; polling shows `queued → processing(parse/chunk/embed/store) → ready`; `SELECT page_start, section_title, left(text,80) FROM chunks` looks right; killing the worker mid-embed and restarting it finishes the job; uploading a corrupt/empty file yields `failed` with a readable error.

---

### Phase 4 — Hybrid retrieval, citations, abstention (≈2.5 h)

**Goal:** `search_documents(query)` returns numbered, cited chunks — or an explicit "nothing relevant" signal.

**Tasks**
- [ ] Embed the query with the retrieval-query task type; **vector** top-k (e.g. 20) by cosine distance, restricted to the user's `ready` documents.
- [ ] **Full-text** top-k (e.g. 20) with `websearch_to_tsquery('english', …)` against `tsv`.
- [ ] Fuse with **Reciprocal Rank Fusion** (k=60) → top `N` (≈6) chunks. RRF needs no score calibration, which is why it is the default choice.
- [ ] Return per chunk: `cite_id` (`C1…`), `document_name`, `page_start/page_end` (or timestamps for video later), `section_title`, `text`, `vector_score`, `fts_hit`.
- [ ] **Abstention signal:** if there are zero FTS hits *and* the best vector similarity is below `RETRIEVAL_MIN_SIMILARITY`, return `{"no_relevant_passages": true, ...}` plus the top score. The tool description and system prompt instruct the model: "If `no_relevant_passages` or the passages don't actually answer the question, say the documents don't cover it. Never fill gaps from general knowledge."
- [ ] Optional `document_ids` filter so a question can target one upload.
- [ ] Calibrate the threshold empirically with 5–6 on-topic queries and the "discounts" query (expected: abstain). Record the numbers in `DECISIONS.md`.
- [ ] Unit tests: RRF ordering, de-duplication, filter by document.

**Cursor prompt**
> Phase 4. Implement `copilot/retrieval/` as framework-free Python: hybrid search (pgvector cosine + Postgres full-text) fused with RRF, returning numbered chunks with document/page metadata and a `no_relevant_passages` flag driven by a configurable similarity threshold. Include an `embed_query` call through the traced Gemini wrapper. Add pytest tests for RRF and the abstention logic.

**Done when:** a script that asks "main rules" returns the rules chunks with correct pages; "discounts" returns `no_relevant_passages: true`; both visible via a small CLI (`python -m copilot.retrieval.cli "query"`).

---

### Phase 5 — LangGraph agent, persistence, chat API (≈4 h)

**Goal:** Multi-turn chat that picks tools correctly, survives restarts, and cites sources.

**5a. State & graph (≈2 h)**
- [ ] `AgentState`: `messages` (with `add_messages`), `last_ad_result` (ids + metric + period), `ready_documents` (names), `today`.
- [ ] Nodes: `load_context` → `agent` → `tools` (loop) → `verify` → END (see Overview §6).
- [ ] `load_context`: inject today's date + timezone, list of ready documents, and a compact summary of the previous ad result (the ids), so "those five" resolves deterministically.
- [ ] Two tools exposed to the model with **excellent descriptions** (this is the router): `query_ad_data` (numbers, rankings, performance) and `search_documents` (brand guide, briefs, notes, video content). Include "use both for questions that compare ads with documents".
- [ ] Tool results update `last_ad_result` in state.
- [ ] System prompt rules: never compute numbers yourself; quote numbers from tool output; cite `[C#]` for every document claim; state the resolved period; if nothing relevant → say so; do not invent rules.
- [ ] Cap tool-loop iterations (e.g. 5) to avoid runaway loops.

**5b. Persistence (≈45 min)**
- [ ] `AsyncPostgresSaver` (LangGraph Postgres checkpointer), `thread_id = conversation_id`. Call `setup()` on startup.
- [ ] `conversations` table: create on first message; title from the first user message.

**5c. Chat API (≈45 min)**
- [ ] `POST /api/conversations` → id. `GET /api/conversations`.
- [ ] `POST /api/conversations/{id}/messages` → `{answer, citations[], tools_used[], sql[], trace_id, usage{tokens, cost_usd, latency_ms}}`.
- [ ] `GET /api/conversations/{id}/messages` → message history rebuilt from the checkpoint (so the UI reloads after a restart).
- [ ] Errors: LLM 429/timeouts → friendly `503` with retry hint; never leak stack traces.

**5d. `verify` node (≈30 min)**
- [ ] Parse `[C#]` markers in the final answer; ensure each exists in this turn's tool results. Strip/flag invalid ones.
- [ ] Extract numbers from the answer and check they appear in tool output (after normalising `85,000` / `85000` / `85K`); log unmatched numbers as a span attribute (`verify.unmatched_numbers`). Do **one** automatic retry with a corrective message if citation ids are invalid; otherwise log and return.
- [ ] Return structured citations by joining ids to chunk metadata.

**Cursor prompt**
> Phase 5. Build the LangGraph agent in `copilot/agent/` per the Overview §6/§8 and Implementation Plan §3 Phase 5: StateGraph with load_context → agent → tools (ToolNode loop) → verify. Tools are thin wrappers over `copilot.ads.query_ad_data` and `copilot.retrieval.search_documents`. Use Gemini via langchain-google-genai, AsyncPostgresSaver with thread_id = conversation_id, and add the FastAPI chat routes. The system prompt must forbid model arithmetic and require [C#] citations. Keep prompts in `agent/prompts.py`.

**Done when** (run the five assignment questions by hand):
1. "Main rules in the brand guide" → `search_documents`, cited pages.
2. "Five best ROAS last month" → `query_ad_data`, numbers match SQL.
3. "Do the hooks of our five highest-CTR ads follow the brand guide?" → **both** tools in one turn, names specific rules broken.
4. "Of those five, which had the lowest cost per purchase?" → `ad_ids` of previous result, correct.
5. "What does the guide say about discounts?" → says it doesn't mention them; no citation.
6. `docker compose restart api` mid-conversation → follow-up still works.

---

### Phase 6 — Observability (≈2.5 h)

**Goal:** Take any answer → open its trace → see every node, LLM call, tool call, tokens, latency, cost. Same for uploads.

**Tasks**
- [ ] Register Phoenix tracing at startup (API **and** worker) with OpenInference instrumentation for LangChain/LangGraph and the Gemini client; export via OTLP to the Phoenix container.
- [ ] **Sessions:** tag every chat-turn trace with `session.id = conversation_id` so Phoenix groups turns per conversation. Tag upload traces with `document.id` (and `session.id` if `conversation_id` was provided).
- [ ] Manual spans for what auto-instrumentation can't see: ingestion stages (`parse`, `chunk`, `embed`, `store`), `query_ad_data` (attributes: resolved period, row count, SQL), `search_documents` (attributes: query, top scores, abstained?), `verify`.
- [ ] **Cost:** a pricing table (`llm/pricing.py`, USD per 1M tokens per model, configurable). A callback/wrapper writes one `llm_usage` row per LLM/embedding call (`trace_id, conversation_id, document_id, node, model, input_tokens, output_tokens, latency_ms, cost_usd`). Add `cost_usd` as a span attribute too, because tracing UIs may not know the price of newer models.
- [ ] Return `trace_id` in the chat response; the UI builds a "View trace" link to Phoenix (`PHOENIX_UI_URL`).
- [ ] `GET /api/conversations/{id}/usage` → totals (tokens, USD) for the conversation. Useful for README cost figures and for the cost-in-UI stretch.
- [ ] Do a "bad answer drill": deliberately ask something that fails (e.g. a vague follow-up), and confirm you can find the reason in the trace in <1 minute. Screenshot it for the README — reviewers will do exactly this.

**Cursor prompt**
> Phase 6. Add Arize Phoenix tracing (OpenInference, OTLP) to both api and worker. Tag chat traces with session.id = conversation_id and upload traces with document.id. Add manual spans for ingestion stages, query_ad_data, search_documents and verify with useful attributes. Implement llm/pricing.py and an llm_usage logger that records tokens, latency and USD cost per LLM and embedding call. Return trace_id in the chat response.

**Done when:** Phoenix shows one tree per chat turn and per upload; the session view groups turns by conversation; `llm_usage` totals roughly match Phoenix token counts.

---

### Phase 7 — Evaluation set and runner (≈2 h)

**Goal:** `make eval` prints a pass/fail table in under ~3 minutes.

**Tasks**
- [ ] `evals/questions.yaml` with 8–10 entries. Each has: `id`, `turns` (so follow-ups are testable), `expected_tools`, and a **checker**:
  - `sql_golden`: expected values computed **at runtime** by running a golden SQL (never hard-coded, since dates are relative) and compared to numbers in the answer.
  - `must_cite`: expected document + page (or section keywords).
  - `must_abstain`: answer contains an "doesn't mention/cover" phrase **and** has zero citations.
  - `must_mention`: for brand-rule violations, ids/keywords of rules expected to be flagged.
- [ ] Suggested set (map to the assignment):
  1. Main rules of the brand guide (docs only, cites ≥1 page)
  2. Top 5 ROAS last month (ads only, golden SQL)
  3. Top 5 CTR hooks vs brand guide (both tools, names ≥1 broken rule)
  4. Follow-up: lowest cost per purchase of "those five" (ads only, golden SQL on prior ids)
  5. Discounts (docs, must abstain)
  6. Pure small talk, e.g. "hi, what can you do?" (no tools)
  7. Total spend by campaign (grouped, ratio-of-sums / sums, golden SQL)
  8. A doc-specific fact question (e.g. brand colours / tone) with page citation
  9. Ambiguous period ("recent ads") → agent states the assumption it made
  10. Question about a metric with edge case (ad with 0 purchases → cost per purchase is N/A, not infinity)
- [ ] Runner: creates a fresh conversation per case, calls the chat endpoint (or the graph directly), records tools used, answer, latency, cost, trace id; prints a table (`PASS/FAIL`, reason, trace link) and exits non-zero on failure. Wait for fixture upload to be `ready` before starting.
- [ ] Write results to `evals/last_run.json` so you can paste real numbers in the README.

**Cursor prompt**
> Phase 7. Create `evals/questions.yaml` and `evals/run_evals.py` per Implementation Plan §3 Phase 7. Support multi-turn cases, expected tool names, golden SQL computed at runtime, must_cite, must_abstain and must_mention checks. Print a pass/fail table with trace ids, write JSON results, and exit non-zero on failure. Wire it to `make eval`.

**Done when:** `make eval` runs end to end; you understand why each failure (if any) fails — and have fixed prompts/tools (not the test) where the agent was genuinely wrong.

---

### Phase 8 — Minimal UI (≈2.5 h)

**Goal:** Plain, clear UI: upload, see status, chat, see citations, open trace.

**Tasks**
- [ ] Vite + React + TypeScript; no state library, no UI kit (plain CSS or minimal Tailwind).
- [ ] `UploadPanel`: file input / drag-drop; list of documents with `StatusBadge` (Queued · Processing: parsing/chunking/embedding · Ready · Failed + error). Poll `GET /api/uploads/{id}` every ~1.5 s until terminal.
- [ ] `Chat`: message list, input, loading state; renders assistant answers as markdown (tables allowed); under each answer: **citation chips** (`Brand_Guide.pdf · p.3`, tooltip with snippet), **tools-used** tags, a **View trace** link, and token/cost line.
- [ ] Conversation id kept in `localStorage`; on load fetch history (`GET …/messages`) so a refresh/restart keeps the chat.
- [ ] Friendly error banners (upload failed, LLM busy).
- [ ] Don't build: auth screens, charts, settings.

**Cursor prompt**
> Phase 8. Build the minimal React + TypeScript UI in `frontend/` per Implementation Plan §3 Phase 8: UploadPanel with polling StatusBadge, Chat with markdown answers, citation chips with snippet tooltips, tools-used tags, a View trace link and a cost/tokens line. Persist the conversation id in localStorage and reload history on startup. API base URL comes from an env var.

**Done when:** the full user journey in Overview §5 works in the browser.

---

### Phase 9 — Packaging & clean-clone test (≈1.5 h)

- [ ] Compose: healthchecks, `depends_on: condition: service_healthy`, restart policies, named volumes for Postgres and Phoenix data.
- [ ] `make up` = build + start + migrate + seed. Seed runs automatically on first start if `ads` is empty.
- [ ] Optional `make demo-data` to upload `fixtures/Brand_Guide.pdf` through the API.
- [ ] **Clean-clone test:** clone the repo into a new folder, copy `.env.example` → `.env`, add only the Gemini key, run one command. If anything else is needed, fix it or document it. Reviewers will run this exactly once; make it boringly reliable.
- [ ] Scan for secrets: `git log -p | grep -i key`, check `.env` isn't tracked.

**Done when:** a fresh clone works with one command in <5 minutes on a clean machine (or clean Docker state).

---

### Phase 10 — README, diagram, recording (≈3 h) — do NOT skip or rush

**README sections (in this order — they read it before the code)**
1. One-paragraph pitch + 30-second quick start (the one command).
2. **Architecture diagram** (the mermaid from the Overview, cleaned up) + the agent graph.
3. **How I broke the problem down** (what I built, in what order, what I left out and why).
4. **Key decisions & trade-offs** (from `DECISIONS.md`; each with the alternative you rejected).
5. **Assumptions** (copy §12 of the Overview; add anything you learned).
6. **Evaluation**: how to run, latest results table, what failed and why.
7. **Observability**: how to open Phoenix, how to find a trace for an answer, the "bad answer drill" screenshot.
8. **Known limitations** (honest: scanned PDFs, single user, rate limits, threshold tuning on small data, etc.).
9. **What I'd do with another week.**
10. **Cost**: measured cost per chat turn (median, p90) and per upload, from `llm_usage` — in USD at list price, noting the free tier.
11. Repo map (the tree above).

**Recording (≤ 5 min), script**
1. (0:00) 10-second intro of what you built.
2. Upload the brand guide; show status moving to Ready.
3. Ask Q1 (rules) → show citation chip.
4. Ask Q2 → Q4 follow-up ("of those five…") → show numbers.
5. Ask Q3 (both sources) and Q5 (abstention).
6. Click **View trace** on Q3: show graph nodes, both tool calls, SQL, retrieved chunks, tokens, latency, cost. Stop at ~4:30.

**Submission email:** repo link, deployed link (if any), README is in the repo, recording link, **latest start date / notice period**.

---

## 4. If you're running late — the cut line

Drop in this order, never touching the items above the line:

**Never cut:** durable state, background ingestion + status, SQL-computed numbers, citations + abstention, tracing, eval runner, one-command start, README, recording.

**Cut first (in order):** deployed version → cost-in-UI → MCP → CI → SSE streaming → video → tenant isolation → conversation list sidebar → verify-node retry (keep the logging).

---

## 5. Stretch plan (only after phases 0–10 are green)

Ordered by value for effort:

1. **Video ingestion (~2.5 h).** Upload `.mp4` (size/duration validated) → worker sends it to Gemini's native video understanding → structured output: summary + key moments with `mm:ss` timestamps + opening-3-seconds description + on-screen text/spoken opening line. Store as chunks with `ts_start/ts_end`; one retrieval path. Citations show `video.mp4 · 0:12–0:18`. This unlocks assignment questions 6 and 7.
2. **Cost per conversation in the UI (~30 min).** Already have `llm_usage` + `/usage`; just render it.
3. **SSE streaming (~1.5 h).** Stream tokens and "tool started/finished" events; keep the non-streaming endpoint.
4. **Deployed demo (~1.5 h).** Frontend on Vercel; API (+ embedded worker) on Render/Cloud Run; managed Postgres with pgvector. See Tech Stack §10 and Requirements §11.
5. **Evals in CI (~45 min).** GitHub Action: compose up with a CI key, `make eval`, upload `last_run.json`.
6. **MCP server (~1 h).** Thin wrapper over `ads/` and `retrieval/` — easy because of the boundary rule.
7. **Tenant isolation (~1.5 h).** Every query filtered by `user_id`; add tests proving user B cannot see user A's ads/documents; simple header-based demo users.

---

## 6. Risk register

| Risk | Likelihood | Mitigation |
|---|---|---|
| Free-tier LLM rate limits (429) during evals/demo | High | Retry with backoff; keep the eval set to ≤10 cases; cache nothing that hides bugs; make model ids env-configurable; throttle the eval runner |
| Model names/pricing change or a model is unavailable | Medium | All model ids and prices in env/config; pricing table is data, not code |
| Agent picks the wrong tool | Medium | Strong tool descriptions; routing eval cases; check `tools_used` in the trace |
| Model does arithmetic or states unmatched numbers | Medium | Prompt rule + `verify` logging + golden-SQL evals |
| Abstention threshold too tight/loose | Medium | Calibrate on real queries; log scores in the span; keep FTS-zero-hits as a second signal |
| PDF parsing garbles layout (columns, tables) | Medium | Use your own simple, single-column brand guide as the fixture; document the limit |
| Worker crashes leave jobs stuck | Low | Stale-lock recovery + test |
| Scope creep | High | The cut line above; commit per phase; stop adding features at hour ~24 |
| Reviewer can't run the project | Medium | Clean-clone test in Phase 9; one `.env` var needed |
| Secrets leak into git | Low | `.gitignore` first, `.env.example` only, scan history before submitting |

---

## 7. Final 4 hours checklist (before the deadline)

- [ ] Clean-clone run works (fresh directory, only `GOOGLE_API_KEY` added)
- [ ] `make eval` passes; results pasted into README
- [ ] Restart test passes (restart `api`, continue a conversation)
- [ ] Failed upload shows a useful message
- [ ] Phoenix: one answer → trace → tokens, latency, cost visible
- [ ] README complete in the order above; diagram renders on GitHub
- [ ] No secrets in repo or history; `.env.example` complete
- [ ] Recording done (≤5 min) and link opens without login
- [ ] Email drafted: repo, deployed URL (if any), recording, README note, start date/notice period
- [ ] Submit **at least 1–2 hours early**
