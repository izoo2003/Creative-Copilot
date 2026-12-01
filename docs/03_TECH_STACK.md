# Creative Copilot — Tech Stack & Justifications

> Companion docs: [Project Overview](01_PROJECT_OVERVIEW.md) · [Implementation Plan](02_IMPLEMENTATION_PLAN.md) · [Requirements](04_REQUIREMENTS.md)

The assignment says: *"Choose what you can defend, not what looks impressive."* So this stack follows one rule: **every component must buy something we can name**. Where a simpler option exists, we take it, and we write down what we gave up.

---

## 1. At a glance

| Layer | Choice | One-line reason |
|---|---|---|
| Language | **Python 3.12** | Required by the brief; best ecosystem for agents |
| Package manager | **uv** | Fast, reproducible (`uv.lock`), simple in Docker |
| API | **FastAPI + Pydantic v2** | Typed, async, auto OpenAPI docs reviewers can click through |
| Agent framework | **LangGraph** | Required by the brief; checkpointing and tool loop built in |
| LLM provider | **Google Gemini API** | Free tier covers the project; same provider for text, embeddings and video |
| Database | **PostgreSQL 16 + pgvector** | One datastore for ads, chunks, vectors, jobs, usage, and agent checkpoints |
| Retrieval | **Hybrid: pgvector (HNSW) + Postgres full-text, fused with RRF** | Catches both meaning and exact terms; no extra service |
| Background jobs | **Postgres queue (`SKIP LOCKED`) + worker process** | Durable, crash-safe, zero extra infrastructure |
| PDF parsing | **PyMuPDF** | Fast, accurate page-aware text extraction |
| Observability | **Arize Phoenix (self-hosted) + OpenInference / OTLP** | One container; traces, sessions, tokens, latency, cost |
| Frontend | **React + TypeScript + Vite** | Matches the company's stack; minimal tooling |
| Packaging | **Docker Compose + Makefile** | One command to run everything |
| Quality | **pytest, ruff, mypy (light)** | Tests where logic lives; consistent style |

---

## 2. Language, runtime, packaging

**Python 3.12 + uv**
- *Why:* LangGraph, the Gemini SDK, OpenInference and PyMuPDF are all first-class in Python. `uv` gives a lockfile and very fast installs, which keeps the Docker build short.
- *Rejected:* Poetry (slower, more config), plain `pip` + `requirements.txt` (no lock/resolution guarantees).
- *Trade-off:* `uv` is newer than Poetry; mitigated by committing `uv.lock` and using the official `uv` image/binary.

---

## 3. API layer — FastAPI

- *Why:* Native async (the agent and DB calls are I/O-bound), Pydantic models double as request/response contracts, `/docs` gives reviewers a free interactive API explorer, and file upload + background-friendly patterns are straightforward.
- *Rejected:* Flask (no native async/typing), Django (too heavy for 8 endpoints), LangServe (adds a layer we don't need and hides routes).
- *Trade-off:* We write our own thin routes instead of using an agent-serving framework. That's a feature: reviewers see exactly what a "turn" does.

---

## 4. Agent — LangGraph (with Gemini via `langchain-google-genai`)

**Why LangGraph:** it is required, and it fits: explicit graph (`load_context → agent ⇄ tools → verify`), built-in tool node, and a **Postgres checkpointer** (`langgraph-checkpoint-postgres`) that makes conversations survive restarts with `thread_id = conversation_id`.

**Why tool-calling instead of a router node:** the model sees two well-described tools and picks zero, one or both, in parallel or in sequence. A separate classifier LLM would add a call (cost, latency, another failure point) for no gain, and tool-calling handles the "both sources in one question" case naturally. Routing correctness is then *measured* in the eval set (`tools_used`).

**Why a custom `StateGraph` rather than the prebuilt ReAct agent:** we need `load_context` (date, doc list, previous ad ids) and a `verify` node. A custom graph is ~100 lines and makes each step a visible span.

**Why LangChain only at the edges:** we use LangChain for the Gemini chat model and tool binding (it integrates cleanly with LangGraph and OpenInference). We do **not** use LangChain chains, retrievers, vector stores or agents. Domain logic (`ads/`, `retrieval/`, `ingestion/`) is plain Python, so it is unit-testable, reusable by an MCP server, and not hostage to framework churn.

- *Rejected:* CrewAI/AutoGen (not LangGraph; non-deterministic multi-agent overhead), LlamaIndex (second retrieval framework, overlaps with our own), LangChain `SQLDatabaseToolkit` (see §7).
- *Trade-off:* Some LangChain dependency is unavoidable; we keep it to one adapter module (`agent/`).

---

## 5. LLM provider & models — Gemini

| Use | Model class | Notes |
|---|---|---|
| Agent reasoning + tool calling + answers | A current **Gemini Flash**-class model | Good tool-calling, fast, low cost, free-tier eligible |
| Embeddings | **Gemini Embedding** model, output dimension **768** | See §6 for why 768 |
| Video understanding (stretch) | Same Flash-class model with native video input | No separate transcription/vision pipeline |

- *Why Gemini:* the assignment suggests free tiers such as Google's Gemini API; one provider covers chat, embeddings and (stretch) native video, so there is one key, one SDK, one price table.
- **Model ids are configuration, not code** (`LLM_MODEL`, `EMBEDDING_MODEL`, `EMBEDDING_DIM`). Google rotates model names, previews and free-tier limits frequently, so **check [Google AI Studio](https://aistudio.google.com) for the current model ids and your project's rate limits on the day you start**, and put them in `.env`. Don't hard-code a model name anywhere.
- *Privacy note:* free-tier Gemini usage may be used by Google to improve its products — which is exactly why the brief says to use material you made or have rights to. All fixtures in this project are self-authored.
- *Rejected:* OpenAI/Anthropic (no comparable free tier for a 36-hour take-home; costs money), local models via Ollama (slow tool calling, heavy for reviewers' machines, bad one-command story).
- *Trade-off:* single-provider lock-in. Mitigated by the thin `llm/` wrapper (one place to swap the client and price table).
- *Known risk:* free-tier rate limits (429s). Mitigation: retry with exponential backoff, small eval set, configurable model.

---

## 6. Database — one PostgreSQL with pgvector

Postgres holds **everything**: ads, documents, chunks (text + vector + full-text), jobs, conversations, LLM usage, and LangGraph checkpoints.

| Need | How Postgres covers it |
|---|---|
| Ad analytics | Plain SQL + one `ad_metrics` view (formulas defined once) |
| Vector search | `pgvector` with HNSW index, cosine distance |
| Keyword search | `tsvector` generated column + GIN index |
| Job queue | `jobs` table + `FOR UPDATE SKIP LOCKED` |
| Agent state | LangGraph Postgres checkpointer |
| Cost tracking | `llm_usage` table |

- *Why:* one service to start, back up, debug and deploy. Transactions let us say "document becomes `ready` only if all its chunks were stored" in one atomic step. Reviewers can run `psql` and see everything.
- *Image:* `pgvector/pgvector:pg16` in Compose; managed Postgres with pgvector (Neon/Supabase/Render, etc.) for deployment.
- **Embedding dimension 768:** Gemini embeddings can be truncated to smaller dimensions. pgvector's HNSW/IVFFlat indexes support up to 2,000 dimensions for the `vector` type, so a full-size 3,072-dim embedding could not be indexed without extra tricks. 768 gives a good quality/size balance and a small index. Verify the dimension options of the embedding model you select.
- *Rejected:* a dedicated vector DB (Qdrant/Pinecone/Chroma — second service, second consistency model, no benefit at this scale), SQLite (weak concurrency for api+worker, no pgvector), MongoDB (ads are relational/aggregate-heavy).
- *Trade-off:* Postgres is not the fastest vector engine at millions of chunks. We state that limit in the README; at our scale (hundreds–thousands of chunks) it is irrelevant.

**Driver:** `psycopg` v3 (+ `psycopg_pool`) with **plain SQL**. LangGraph's Postgres checkpointer uses psycopg too, so we have one driver. We don't use an ORM: the interesting logic is SQL (metrics, RRF, queue claim), and reviewers should be able to read it directly.
- *Rejected:* SQLAlchemy (extra abstraction over exactly the queries we want to show), asyncpg (second driver alongside the checkpointer's).

**Migrations:** numbered `.sql` files plus a ~30-line runner executed at startup.
- *Rejected:* Alembic (valuable at scale, but ceremony for ~3 migrations).

---

## 7. Ad data — structured tool, not text-to-SQL

The model **doesn't write SQL**. It calls `query_ad_data(metric, period, order, limit, ad_ids, filters, group_by)`; our code validates against enums and builds parameterised SQL against the `ad_metrics` view.

- *Why:* numbers are guaranteed to be computed by code with consistent formulas; no SQL injection or hallucinated columns; deterministic, testable, and the exact SQL is returned and traced. "Last month" and "those five" resolve in code, not in the model's head.
- *Rejected:* free-form text-to-SQL (LangChain SQL agent): flexible, but fragile (wrong joins, wrong date logic, inconsistent formulas) and a security surface. For a closed schema with a handful of query shapes, structured parameters are strictly more reliable.
- *Trade-off:* less flexible for exotic questions. Mitigation: the parameter set covers rankings, filters, per-campaign/format grouping and follow-ups; extend the enums when a new shape is needed. State this in the README.

---

## 8. Retrieval — hybrid search with RRF

1. **Vector** search (semantic: "tone rules" finds "voice and style guidelines").
2. **Full-text** search (exact terms: "discount", "CTA", "#FF5733", rule numbers).
3. **Reciprocal Rank Fusion** merges the two rankings with no score calibration.
4. **Abstention:** zero FTS hits *and* low best-vector-similarity → return `no_relevant_passages`. Model instruction: if nothing answers the question, say so.

- *Why hybrid:* brand guides mix prose with exact terms, rule numbers and codes. Pure vector search misses exact tokens; pure keyword misses paraphrases.
- *Why RRF:* it's simple, has one parameter (k=60), and needs no tuning of score scales.
- *Why no reranker / no query rewriting:* extra model call and latency; with a few documents the gain is small. Listed as "another week" in the README.
- **Chunking:** custom structure-aware splitter (~250–450 tokens, small overlap) that respects headings and numbered rules, storing `page_start/page_end`, `section_title`. Page numbers come from the parser, so citations are exact.
- *Rejected:* fixed-size character splitting (cuts rules in half → wrong or partial citations), LangChain text splitters (fine, but we need page-aware metadata and rule-aware boundaries anyway).

---

## 9. Background processing — Postgres-backed queue

- **Design:** `POST /uploads` inserts `documents` + `jobs` in one transaction → returns `202`. A separate **worker** process (same codebase, different entrypoint) claims jobs with `FOR UPDATE SKIP LOCKED`, runs parse → chunk → embed → store, updates `documents.stage/progress`, retries with backoff, and recovers jobs whose lock is stale.
- *Why:* durable (survives restarts), at-least-once with idempotent writes, concurrent-safe, and no Redis/Celery/RabbitMQ to run or explain. The queue tables are inspectable with SQL.
- *Rejected:* FastAPI `BackgroundTasks` (lost on restart, no retries — fails the "crash-safe" objective), Celery/RQ/arq (adds Redis and more moving parts than the problem needs), cloud task queues (not one-command local).
- *Trade-off:* polling every 1–2 s adds tiny latency and isn't a high-throughput design. `LISTEN/NOTIFY` is a drop-in improvement noted in "another week".
- **File storage:** bytes live in Postgres (`bytea`) behind a small `FileStore` interface. Why: api and worker can run in separate containers (and separate hosts when deployed) without a shared volume; files are capped (e.g. 20 MB). *Production swap:* S3/GCS implementing the same interface.

---

## 10. Document parsing — PyMuPDF

- *Why:* fast, reliable page-by-page text extraction with page indices, which citations need. Handles most text-layer PDFs well.
- *Licence note:* PyMuPDF is AGPL/commercial-licensed. Fine for a take-home; the README should mention that a commercial product would either license it or switch to a permissive parser (e.g. `pypdf`/`pdfplumber`) at some quality cost.
- *Rejected:* `pypdf` alone (weaker extraction on layout), Unstructured/Docling (heavy dependencies and slow Docker builds for no payoff here), OCR pipelines (out of scope — scanned PDFs fail with a clear message).
- Text files: decoded as UTF-8 (fallback `latin-1`), split by headings/blank lines, single logical "page".

---

## 11. Observability — Arize Phoenix + OpenInference

- **What we get:** a full trace tree per chat turn and per upload; each LLM call, tool call and graph node with inputs/outputs, token counts, latency; **sessions** to group turns by conversation; a UI the reviewers can open from a link.
- *Why Phoenix:* a **single container** (no ClickHouse/Redis/S3 stack), OTLP-native, auto-instrumentation for LangChain/LangGraph and Google GenAI via OpenInference, and sessions/cost views built in. Fits "one command to run everything".
- **Cost tracking, belt and braces:** we also write an `llm_usage` row for every LLM/embedding call using our own pricing table, and add `cost_usd` as a span attribute. Why: tracing UIs may not have price data for the newest model ids, and we want per-conversation and per-upload cost in our own API/README regardless.
- **Manual spans** for what auto-instrumentation can't see: ingestion stages, `query_ad_data` (SQL + resolved period), `search_documents` (scores, abstained?), `verify`.
- *Rejected:* Langfuse (excellent, but its self-hosted v3 stack is several services — too heavy for one-command), LangSmith (hosted SaaS tied to LangChain accounts; self-host is enterprise), raw OpenTelemetry + Jaeger (no LLM-aware views: tokens, prompts, sessions).
- *Trade-off:* Phoenix is less feature-rich than a full LLMOps platform for prompt management/datasets; we don't need those.

---

## 12. Evaluation

- **Custom runner** (`evals/run_evals.py`) + YAML cases. Checks are **deterministic first**: which tools were called, golden SQL computed at run time, required citations, abstention phrase + zero citations, rule keywords.
- *Why:* fast, free, explainable, and reviewers can read the checks. Dates in the seed are relative to today, so expectations must be computed, not hard-coded.
- *Rejected:* LLM-as-judge as the primary metric (non-deterministic, burns free-tier quota, hard to defend), RAGAS/DeepEval (heavy dependencies; their generic metrics don't check our specific guarantees: "numbers from SQL", "cite or abstain").
- *Optional later:* an LLM judge for the single subjective case (does the hook break the rule?), clearly labelled as such.

---

## 13. Frontend — React + TypeScript + Vite

- *Why:* matches the company's stack; Vite = instant dev server, tiny build; no framework overhead for a three-component app.
- **Libraries (keep minimal):** `react`, `react-dom`, `react-markdown` (+ `remark-gfm` for tables). Native `fetch`; polling with `setInterval`. No Redux/React Query/UI kit.
- **Styling:** plain CSS (or Tailwind if you already prefer it) — the brief says a plain UI is enough.
- *Rejected:* Next.js (SSR is irrelevant; extra deploy complexity), Streamlit/Gradio (fast, but not React/TS and weaker for citation chips/status polling UX — and reviewers said they use React/TS).
- **Deployment:** static build served by nginx in Compose; static hosting (Vercel) when deployed.

---

## 14. Infrastructure & run experience

| Piece | Choice | Reason |
|---|---|---|
| Local orchestration | **Docker Compose** | `docker compose up --build` starts db, phoenix, api, worker, web |
| Task runner | **Makefile** | `make up / seed / test / eval / down` — short, readable |
| Config | **`.env` + `pydantic-settings`** | One typed config module; `.env.example` committed, `.env` ignored |
| Ordering | Compose `healthcheck` + `depends_on: service_healthy` | No race conditions on first start |

---

## 15. Testing & code quality

| Tool | Where | Why |
|---|---|---|
| **pytest** | `ads` period/query builder, chunker, RRF, job queue (claim/recover), upload validation | Tests where the logic is |
| Integration test (needs DB) | upload → ready → chat → citation | Proves the pipeline end to end |
| **ruff** | lint + format | One fast tool |
| **mypy** (lenient) | `ads/`, `retrieval/`, `ingestion/` | Catches interface mistakes in framework-free code |
| `make eval` | Agent behaviour | The real quality bar for the product |

We deliberately **don't** mock the LLM in the eval; unit tests mock it, evals hit the real model.

---

## 16. Deployment (optional deliverable)

**Goal:** a URL where the reviewers can try it; API keys stay on the server.

| Piece | Option | Notes |
|---|---|---|
| Frontend | **Vercel** (static Vite build) | `VITE_API_BASE_URL` points to the API |
| API | **Render** web service or **Google Cloud Run** (container) | Set CORS to the frontend origin |
| Worker | Same image, `WORKER_MODE=embedded` (runs as a background task inside the API process) **or** a separate worker service if the host allows | Free tiers often don't include always-on workers; the queue is in Postgres, so embedded mode is still durable on restart |
| Postgres + pgvector | **Neon** or **Supabase** free tier (both support pgvector) | Run migrations on startup; keep connection pool small |
| Phoenix | Phoenix Cloud free tier **or** a small container on the same host | Set `PHOENIX_COLLECTOR_ENDPOINT` / `PHOENIX_UI_URL`; for a hosted instance also set the API key variable it requires |

- *Trade-offs:* free tiers sleep (cold start of ~30 s), have small DB limits, and shared rate limits on the Gemini key. Mention in README; add a rate limit/size cap on the public upload endpoint so a stranger can't burn your quota.
- *Security on the public demo:* never expose Phoenix write endpoints or the DB publicly; no secrets in the frontend bundle.

---

## 17. What we deliberately did *not* use (and why)

| Not used | Why not |
|---|---|
| Redis / Celery / RabbitMQ | Postgres queue is enough and is one fewer service |
| Dedicated vector DB | pgvector is enough at this scale |
| LangChain chains / retrievers / SQL agent | Opaque; we want explicit, testable domain code |
| ORM / Alembic | The SQL *is* the logic; 3 migrations don't need tooling |
| Reranker model / query rewriting | Marginal gain on small corpus; extra latency and cost — "another week" item |
| Separate router LLM | Tool-calling already routes; measured in evals |
| Auth system | Out of scope; `user_id` columns keep the door open for isolation |
| Kubernetes / IaC | Out of scope for a take-home |
| Multi-agent frameworks | One agent with two tools is the honest architecture |

---

## 18. Defence cheat-sheet (for the final-round walkthrough)

Be ready to answer each of these in two sentences:

1. **Why Postgres for everything?** One service, transactional guarantees across ads/chunks/jobs/state, inspectable with SQL. Not the fastest vector engine, but irrelevant at this scale.
2. **Why not text-to-SQL?** Reliability and safety: structured parameters mean formulas, dates and filters are computed by tested code; the model only chooses *what* to ask.
3. **How does the agent decide which source to use?** Tool-calling with precise tool descriptions; verified by routing checks in the eval set and visible in traces.
4. **How do you prevent invented answers?** Cite-or-abstain: retrieval returns an explicit `no_relevant_passages` signal; the prompt forbids gap-filling; `verify` checks citation ids and logs unmatched numbers.
5. **What happens if the worker dies mid-upload?** The job lock goes stale, is recovered and re-queued; the pipeline is idempotent (chunks replaced transactionally), so retry is safe.
6. **How does a conversation survive a restart?** LangGraph Postgres checkpointer keyed by `thread_id = conversation_id`; the UI rebuilds history from the checkpoint.
7. **Why hybrid retrieval and RRF?** Semantic + exact-term coverage, with no score calibration.
8. **How do you know it works?** `make eval`: deterministic checks on tool routing, golden SQL, citations and abstention.
9. **How would I debug a bad answer?** Open the trace: see which tools ran, the SQL / retrieved chunks and scores, prompts, tokens, latency, cost.
10. **What does it cost?** Measured from `llm_usage` (per turn, per upload), at list price; near zero on the free tier.
