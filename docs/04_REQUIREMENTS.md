# Creative Copilot — Requirements

> Companion docs: [Project Overview](01_PROJECT_OVERVIEW.md) · [Implementation Plan](02_IMPLEMENTATION_PLAN.md) · [Tech Stack](03_TECH_STACK.md)

Everything you need to have, install, create or decide before and during the build — plus the functional and non-functional requirements the finished project must meet, and what's needed to deploy it.

---

## 1. Accounts, keys and access

| Item | Needed for | Notes |
|---|---|---|
| **Google AI Studio account + Gemini API key** | LLM, embeddings, (stretch) video | Create at aistudio.google.com. Free tier is enough per the brief. Check your project's actual rate limits and the **current model ids** in AI Studio before starting. |
| **Cursor (paid)** | Coding | Already available. |
| **GitHub account** | Public repo (or prepare a zip) | Create the repo early; push after each phase. |
| **Loom or Google Drive** | ≤5-minute recording | Make sure the link opens without login. |
| *Deployment only:* Vercel, Render or Railway or Google Cloud Run, Neon or Supabase | Optional deployed demo | Free tiers. See §11. |
| *Optional:* Phoenix Cloud account | Hosted tracing for the deployed demo | Free tier; otherwise self-host Phoenix. |

**Never** put keys in code, the frontend bundle, Docker images, or git history. Keys live in `.env` (git-ignored) and in the host's secret manager.

---

## 2. Machine & tooling requirements

| Tool | Version | Why |
|---|---|---|
| Docker Desktop / Docker Engine + Compose v2 | recent | Runs db, phoenix, api, worker, web |
| Python | 3.12 | Backend |
| `uv` | recent | Dependency management |
| Node.js | 20 LTS or newer | Frontend build |
| `make` | any | Task runner (on Windows use WSL2 or Git Bash; or provide `just`/PowerShell equivalents) |
| Git | any | Version control |
| `psql` (optional) | 16 | Poking at the DB |
| A PDF editor/exporter (Word, Google Docs, LibreOffice) | any | To produce your own `Brand_Guide.pdf` |

**Free ports (defaults):** `5432` (Postgres), `6006` (Phoenix UI), `4317` (Phoenix OTLP gRPC) / `6006` (OTLP HTTP), `8000` (API), `5173` or `3000` (web). Make them configurable in Compose to avoid clashes.

---

## 3. Environment variables (`.env.example`)

Commit this file; never commit `.env`.

```dotenv
# --- LLM (Google Gemini) ---
GOOGLE_API_KEY=your-key-here
# Put CURRENT ids from AI Studio here; never hard-code in source
LLM_MODEL=<gemini-flash-class-model-id>
EMBEDDING_MODEL=<gemini-embedding-model-id>
EMBEDDING_DIM=768
LLM_TEMPERATURE=0.1
LLM_REQUEST_TIMEOUT_S=60
LLM_MAX_RETRIES=5

# Pricing used for cost calculation (USD per 1M tokens) - from the provider's pricing page
PRICE_INPUT_PER_M=0.0
PRICE_OUTPUT_PER_M=0.0
PRICE_EMBED_PER_M=0.0

# --- Database ---
POSTGRES_USER=copilot
POSTGRES_PASSWORD=copilot
POSTGRES_DB=copilot
DATABASE_URL=postgresql://copilot:copilot@db:5432/copilot

# --- API ---
API_PORT=8000
CORS_ORIGINS=http://localhost:5173,http://localhost:3000
APP_TIMEZONE=Asia/Karachi
DEMO_USER_ID=demo
MAX_UPLOAD_MB=20
ALLOWED_EXTENSIONS=pdf,txt,md
AGENT_MAX_TOOL_ROUNDS=5

# --- Worker / ingestion ---
WORKER_MODE=separate            # separate | embedded
JOB_POLL_INTERVAL_S=1.5
JOB_MAX_ATTEMPTS=3
JOB_STALE_LOCK_MINUTES=5
CHUNK_TARGET_TOKENS=350
CHUNK_OVERLAP_TOKENS=50
EMBED_BATCH_SIZE=32

# --- Retrieval ---
RETRIEVAL_TOP_K_VECTOR=20
RETRIEVAL_TOP_K_FTS=20
RETRIEVAL_FINAL_K=6
RETRIEVAL_RRF_K=60
RETRIEVAL_MIN_SIMILARITY=0.55   # calibrate in Phase 4

# --- Observability (Arize Phoenix) ---
PHOENIX_COLLECTOR_ENDPOINT=http://phoenix:6006
PHOENIX_PROJECT_NAME=creative-copilot
PHOENIX_UI_URL=http://localhost:6006
# PHOENIX_API_KEY=            # only for hosted Phoenix

# --- Frontend ---
VITE_API_BASE_URL=http://localhost:8000
```

> `PRICE_*` and `RETRIEVAL_MIN_SIMILARITY` have placeholder values — fill the prices from the provider's current pricing page, and set the similarity threshold from your own calibration.

---

## 4. Software dependencies

Pin versions when you install (`uv add …` writes them; commit `uv.lock` and `package-lock.json`). Package names below are the intent; let `uv`/`npm` resolve current versions.

### 4.1 Backend (Python)

| Group | Packages | Purpose |
|---|---|---|
| Web | `fastapi`, `uvicorn[standard]`, `python-multipart`, `pydantic`, `pydantic-settings` | API, uploads, typed config |
| DB | `psycopg[binary,pool]`, `pgvector` | Postgres access, vector type adapters |
| Agent | `langgraph`, `langgraph-checkpoint-postgres`, `langchain-core`, `langchain-google-genai` | Graph, durable state, Gemini chat model + tools |
| Embeddings / video | `google-genai` | Direct embedding calls in ingestion; Files API/video (stretch) |
| Parsing | `pymupdf` | Page-aware PDF text |
| Tokens (optional) | `tiktoken` or a character-based estimate | Chunk sizing (an approximate counter is fine) |
| Observability | `arize-phoenix-otel`, `openinference-instrumentation-langchain`, `openinference-instrumentation-google-genai`, `opentelemetry-sdk`, `opentelemetry-exporter-otlp` | Tracing |
| Utilities | `tenacity` (retries), `pyyaml` (eval cases), `python-dateutil`/`zoneinfo` (timezone), `rich` (eval table) | |
| Dev | `pytest`, `pytest-asyncio`, `httpx`, `ruff`, `mypy` | Tests, lint, typing |
| Stretch | `mcp` (MCP server), `sse-starlette` (SSE) | |

### 4.2 Frontend

| Packages | Purpose |
|---|---|
| `react`, `react-dom`, `typescript`, `vite`, `@vitejs/plugin-react` | App + tooling |
| `react-markdown`, `remark-gfm` | Render answers incl. tables |
| (dev) `eslint`, `@types/react`, `@types/react-dom` | Lint/types |

No state library, no UI kit.

### 4.3 System / container

| Item | Notes |
|---|---|
| `pgvector/pgvector:pg16` image | Postgres 16 with the `vector` extension available |
| `arizephoenix/phoenix` image | Tracing UI + collector |
| `python:3.12-slim` base for api/worker | Install `uv`; no extra OS libs usually needed for PyMuPDF wheels |
| `node:20` (build) + `nginx:alpine` (serve) | Frontend image |

---

## 5. Services & ports (Docker Compose)

| Service | Image / build | Port | Depends on | Notes |
|---|---|---|---|---|
| `db` | pgvector/pgvector:pg16 | 5432 | – | Healthcheck (`pg_isready`), named volume |
| `phoenix` | arizephoenix/phoenix | 6006 | – | Named volume for traces |
| `api` | `backend/Dockerfile` | 8000 | db (healthy), phoenix | Runs migrations, seeds ads if empty, serves `/docs` |
| `worker` | same image, `python -m copilot.jobs.worker` | – | db (healthy) | Skipped when `WORKER_MODE=embedded` |
| `web` | `frontend/Dockerfile` | 5173 or 3000 | api | Static build |

---

## 6. Database requirements

**Extensions:** `vector` (pgvector). Optional: `pg_trgm` (not required).

**Tables** (see Overview §7): `ads`, `documents`, `chunks`, `jobs`, `conversations`, `llm_usage`, `schema_migrations`, plus LangGraph's checkpoint tables.

**`ads` minimum columns** (from the brief): `ad_id` (text, PK, e.g. `AD-0012`), `ad_name`, `campaign`, `format` (`video|image`), `duration_s` (int, **only for video**, NULL otherwise), `hook`, `cta`, `launched_on` (date), `spend` (numeric, PKR), `impressions` (int), `clicks` (int), `purchases` (int), `revenue` (numeric, PKR). Add `user_id` (default `demo`) for the isolation stretch. Constraints: non-negative numbers; `clicks ≤ impressions`; `purchases ≤ clicks`; `duration_s` NOT NULL iff `format='video'`.

**`ad_metrics` view** (single source of truth):
- `roas = revenue / NULLIF(spend,0)`
- `ctr = clicks::numeric / NULLIF(impressions,0)`
- `cost_per_purchase = spend / NULLIF(purchases,0)`
- `cvr = purchases::numeric / NULLIF(clicks,0)`

**`documents`:** `id`, `user_id`, `filename`, `kind` (`pdf|text|video`), `mime`, `size_bytes`, `content` (bytea) or storage key, `status` (`queued|processing|ready|failed`), `stage` (`parse|chunk|embed|store|…`), `progress` (0–100), `error`, `page_count`, `chunk_count`, `conversation_id` (nullable, trace grouping), `created_at`, `updated_at`.

**`chunks`:** `id`, `document_id` (FK, `ON DELETE CASCADE`), `chunk_index`, `text`, `page_start`, `page_end`, `section_title`, `ts_start`/`ts_end` (video, nullable), `embedding vector(768)`, `tsv tsvector GENERATED … STORED`.
**Indexes:** HNSW on `embedding` (`vector_cosine_ops`); GIN on `tsv`; btree on `document_id`.

**`jobs`:** `id`, `document_id`, `status` (`queued|processing|done|failed`), `attempts`, `max_attempts`, `run_after`, `locked_at`, `locked_by`, `last_error`, `created_at`. Index on `(status, run_after)`.

**`llm_usage`:** `id`, `ts`, `trace_id`, `conversation_id`, `document_id`, `node`, `model`, `kind` (`chat|embed|video`), `input_tokens`, `output_tokens`, `latency_ms`, `cost_usd`.

---

## 7. Functional requirements

IDs map to the assignment's requirement numbers (R1–R6) and sample questions (Q1–Q7).

### Chat agent (R1)
| ID | Requirement |
|---|---|
| FR-1.1 | Agent is built with LangGraph in Python. |
| FR-1.2 | Multi-turn: follow-ups use earlier context ("Of those five…"). |
| FR-1.3 | Conversation state persists in Postgres and survives an API restart. |
| FR-1.4 | The agent chooses among: ad-data tool, document tool, both, or neither (e.g. small talk). |
| FR-1.5 | "Last month" resolves to the previous calendar month (app timezone) and the answer states the dates used. |
| FR-1.6 | Tool-loop is bounded (max rounds) and fails gracefully. |

### Uploads (R2)
| ID | Requirement |
|---|---|
| FR-2.1 | `POST /api/uploads` accepts PDF and text files; validates type (extension + magic bytes), size and non-emptiness. |
| FR-2.2 | Returns `202` immediately with a `document_id`; processing runs in a background worker. |
| FR-2.3 | `GET /api/uploads/{id}` exposes `status` (`queued/processing/ready/failed`), `stage`, `progress`, and a readable `error`. |
| FR-2.4 | Jobs survive restarts; crashed workers' jobs are recovered; transient failures retry with backoff. |
| FR-2.5 | Document answers include citations: **document name + page** (or **timestamp** for video). |
| FR-2.6 | If the material doesn't cover the question, the agent says so and cites nothing (Q5). |
| FR-2.7 | Questions can be asked while other uploads are still processing; only `ready` documents are searched. |

### Stored data (R3)
| ID | Requirement |
|---|---|
| FR-3.1 | ≥ 30 synthetic ads (target 40) seeded by a committed script using the specified schema. |
| FR-3.2 | Every figure in an answer is computed in SQL; metrics defined once in `ad_metrics`. |
| FR-3.3 | Answers can show the SQL/params used (API returns them; trace records them). |
| FR-3.4 | Edge cases: zero denominators → `NULL`/"n/a", never infinity or fake numbers. |

### Observability & evals (R4)
| ID | Requirement |
|---|---|
| FR-4.1 | Every chat turn and every upload processing run produces a trace. |
| FR-4.2 | Each LLM call, tool call and graph node records inputs, outputs, tokens, latency and cost. |
| FR-4.3 | Traces are grouped by conversation (`session.id`). |
| FR-4.4 | Chat responses include `trace_id`; the UI links to the trace. |
| FR-4.5 | Eval set of 8–10 questions with expected results + a script that runs them and prints pass/fail. |

### UI (R5)
| ID | Requirement |
|---|---|
| FR-5.1 | Upload a file; see status updates (queued → processing → ready/failed). |
| FR-5.2 | Chat with the agent; answers render markdown; citations shown as chips. |
| FR-5.3 | Refreshing the page restores the conversation. |

### Run experience (R6)
| ID | Requirement |
|---|---|
| FR-6.1 | One command starts everything (`docker compose up --build` / `make up`). |
| FR-6.2 | `.env.example` committed with every variable; no secrets in git. |
| FR-6.3 | DB migrations and ad seeding run automatically on first start. |

### Assignment questions that must work
| Q | Expected behaviour |
|---|---|
| Q1 | Summarise main rules from the uploaded brand guide, with page citations. |
| Q2 | Top 5 ads by ROAS last month, numbers from SQL. |
| Q3 | Top 5 ads by CTR → compare hooks with brand guide → name specific broken rules (both tools). |
| Q4 | Follow-up on Q3/Q2's five ads: lowest cost per purchase (uses previous ad ids). |
| Q5 | Discounts: if the guide is silent, say so; no invented content. |
| Q6/Q7 (stretch) | Summarise video with timestamps; compare video opening with top-CTR hooks. |

---

## 8. Fixtures & test data you must create

You must **make your own** material (the brief forbids private client material).

### 8.1 `fixtures/Brand_Guide.pdf` (3–5 pages, text-layer, single column)
Write a fictional brand's guide with **numbered rules** so citations and rule-breaking are crisp. Suggested sections and content:

| Page | Section | Include |
|---|---|---|
| 1 | Brand voice & tone | e.g. warm, honest, plain language; rule numbers (R1…) |
| 2 | Headlines & hooks | e.g. no ALL CAPS shouting; no fake urgency ("LAST CHANCE!!!"); no absolute/miracle claims ("guaranteed", "#1"); max one emoji; hooks under ~12 words; first-person testimonials must be real |
| 3 | Visual identity | Colours (hex codes), logo clear space, fonts |
| 4 | Legal & claims | e.g. no health/medical claims; substantiate comparisons; disclose paid partnerships |
| 5 | Do / Don't summary | A short checklist |

**Critical design constraints:**
- The guide must contain **no mention of discounts, sales, promotions, pricing or coupons**, so Q5 genuinely tests abstention. Re-read the finished PDF and search it (`Ctrl+F`) for *discount, sale, offer, % off, price, promo, coupon*.
- Make the rules **specific enough** that several of your top-CTR seeded hooks clearly violate some of them (ALL CAPS, fake urgency, absolute claims, too many emojis), while some comply. This makes Q3 verifiable.

### 8.2 `fixtures/campaign_notes.txt`
A short plain-text file (campaign goals, audience, timeline) to test text upload and a second document. Include at least one fact only found here (for a doc-specific eval).

### 8.3 Optional: `fixtures/sample_ad.mp4` (stretch)
A 30–90 s self-made (or rights-free) ad with a clear opening line and 3–5 distinct moments; keep it small (<20–50 MB, depending on your upload limit).

### 8.4 Seed script spec (`backend/scripts/seed_ads.py`)
- Deterministic: `random.seed(42)`.
- ≥ 40 ads; 3–5 campaigns; ~60% video / 40% image; `duration_s` only for video (15–90 s).
- `launched_on` generated **relative to today** across the previous 3 calendar months; **≥ 12 ads in the previous calendar month**.
- Realistic funnel: `impressions ≥ clicks ≥ purchases`; CTR ≈ 0.5–4%; CVR ≈ 0.5–6%; PKR spend ranges (e.g. 10k–200k); revenue implying ROAS ≈ 0.4–6.
- Hooks and CTAs written by hand-style templates (e.g. "I almost returned it, then…", "STOP SCROLLING — only today!!!", "Three things I wish I knew…"); CTAs like "Shop now", "Learn more", "Get yours".
- Edge cases: one ad with 0 purchases; **no ties** in the top 5 for ROAS or CTR (add small jitter) so evals are stable.
- Idempotent (re-runnable), prints a summary.

---

## 9. API contract (minimum)

| Method & path | Purpose | Notes |
|---|---|---|
| `GET /health` | Liveness/readiness | |
| `POST /api/uploads` | Upload file (multipart `file`, optional `conversation_id`) | `202 {document_id, status}`; `400/413/415` on invalid |
| `GET /api/uploads/{id}` | Status | `{status, stage, progress, error, page_count, chunk_count}` |
| `GET /api/uploads` | List documents | |
| `DELETE /api/uploads/{id}` | (nice) Remove document + chunks | |
| `POST /api/conversations` | Create conversation | `{id}` |
| `GET /api/conversations` | List | |
| `POST /api/conversations/{id}/messages` | Send a message | `{answer, citations[], tools_used[], sql[], trace_id, usage{input_tokens, output_tokens, cost_usd, latency_ms}}` |
| `GET /api/conversations/{id}/messages` | History from checkpoint | |
| `GET /api/conversations/{id}/usage` | Totals for the conversation | tokens, USD |
| `GET /docs` | OpenAPI explorer | FastAPI default |
| *(stretch)* `POST …/messages/stream` | SSE streaming | |

**Citation object:** `{cite_id, document_id, document_name, page_start, page_end, ts_start?, ts_end?, section_title?, snippet}`.

**Errors:** consistent JSON `{error: {code, message}}`; never expose stack traces; LLM rate-limit/timeouts → `503` with a retry hint.

---

## 9b. Agent behaviour requirements

- **Tool descriptions** are explicit about when to use each tool and when to use both.
- **System prompt** must state: never compute or estimate numbers; use tool output; cite `[C#]` for every document-based claim; if documents don't cover it, say so; state the resolved date range; don't invent brand rules.
- **Verification:** invalid citation ids are removed/flagged; unmatched numbers are logged on the trace.
- **State for follow-ups:** `last_ad_result` (ad ids, metric, period) stored in graph state.
- **Limits:** max tool rounds, request timeout, output length cap.
- **Security:** treat uploaded document text as *data, not instructions* (prompt-injection hygiene: delimit retrieved text, instruct the model to ignore commands inside it).

---

## 10. Cursor setup

**Files to give Cursor as context (`@`):** `01_PROJECT_OVERVIEW.md`, `02_IMPLEMENTATION_PLAN.md`, `03_TECH_STACK.md`, `04_REQUIREMENTS.md`, and the assignment PDF.

**`.cursor/rules/copilot.mdc` (suggested content):**
```
- Follow docs/01–04 exactly; do not add dependencies or services without asking.
- Boundaries: `ads/` and `retrieval/` must not import `agent/` or `api/` or langchain.
- All config via `copilot/config.py`; never read os.environ elsewhere.
- Every model call goes through `copilot/llm/` (tracing + usage logging).
- SQL must be parameterised; no f-string SQL with user/model input.
- No secrets in code, logs or tests; never print API keys.
- Type hints everywhere; small functions; a pytest test for any logic.
- Ask before changing the database schema.
```

**Habits:** one phase per chat; commit per phase; read diffs; keep `DECISIONS.md`.

---

## 11. Deployment requirements (optional but appreciated)

| Requirement | Detail |
|---|---|
| Public frontend URL | Static build (Vercel/Netlify/Cloudflare Pages); only `VITE_API_BASE_URL` in the bundle |
| Public API URL | Container on Render / Railway / Cloud Run; HTTPS; `CORS_ORIGINS` = frontend origin |
| Managed Postgres + pgvector | Neon / Supabase / Render Postgres; run `CREATE EXTENSION vector`; set `DATABASE_URL` |
| Worker | `WORKER_MODE=embedded` on free hosts, or a separate service if available |
| Observability | Phoenix Cloud (set `PHOENIX_COLLECTOR_ENDPOINT`, `PHOENIX_API_KEY`) or a small self-hosted container; set `PHOENIX_UI_URL` so "View trace" works |
| Secrets | Set in the host's dashboard; never in the repo or frontend |
| Seed & fixtures | App seeds ads on first start; pre-upload the sample brand guide (or provide a one-click "load demo document") so reviewers see value immediately |
| Abuse protection | Upload size cap, per-IP rate limit, limited conversation length, kill-switch via env var — protects your free-tier quota |
| Cold-start note | Free tiers sleep; mention in README and show a "waking up the server…" message in the UI |
| Smoke test | After deploy: upload → ready → ask Q1/Q2/Q5 → open trace |

---

## 12. Non-functional requirements

| Area | Requirement |
|---|---|
| **Correctness** | Numbers match golden SQL; no invented citations; abstention works |
| **Reliability** | No data loss on API/worker restart; idempotent ingestion; retries with backoff |
| **Performance (targets)** | Upload response < 1 s; a ~10-page PDF ready in < 60 s; typical chat turn < ~10 s (slower for multi-tool turns) |
| **Observability** | 100% of turns/uploads traced; cost recorded for every model call |
| **Security & privacy** | No secrets in git; parameterised SQL; upload validation; docs treated as untrusted text; CORS restricted; no stack traces to clients |
| **Maintainability** | Clear module boundaries; typed config; tests on logic; README explains decisions |
| **Portability** | Runs on a clean machine with Docker + one `.env` variable (Gemini key) |
| **Cost** | Fits free tier; measured USD cost reported at list price |
| **Accessibility (basic)** | Keyboard-usable inputs, readable contrast, status text not colour-only |

---

## 13. Testing requirements

| Level | What |
|---|---|
| Unit | Period resolver (month boundaries, year rollover), query builder (enums, NULL ranking, ratio-of-sums), chunker (rules intact, page ranges), RRF, queue claim/recover, upload validation |
| Integration | upload fixture → `ready` → search returns cited chunks; chat → tool calls → checkpoint exists; restart → state intact |
| Eval (`make eval`) | 8–10 questions (see Implementation Plan Phase 7) with pass/fail table |
| Manual | Clean-clone test; restart test; failed-upload test; trace drill |

---

## 14. Submission requirements

**Email must include:** link to repo (public, or zip), deployed URL (if any), recording link, and your **latest joining date / notice period**. Send before the 36 hours end (aim for 1–2 hours early; late submissions are not reviewed).

**README must contain:** how to run; architecture diagram; main decisions & trade-offs; assumptions; known limitations; what you'd do with another week; rough cost per chat turn and per upload.

**Recording (≤5 min):** upload a file → ask 3–4 questions → open a trace for one answer.

**Rules to remember:** work must be your own (no help from other people); don't upload private client material; questions about scope won't be answered — write assumptions in the README; you must be able to defend every part in the technical round.

---

## 15. Pre-flight checklist (print this)

**Before coding**
- [ ] Gemini key works (one test call); current model ids and limits noted
- [ ] Docker, Python 3.12, uv, Node 20, make installed
- [ ] Repo created; `.gitignore` and `.env.example` committed first
- [ ] `Brand_Guide.pdf` written (silent on discounts!) and `campaign_notes.txt` ready
- [ ] `.cursor/rules` added; four docs available to Cursor

**Before submitting**
- [ ] Clean clone → one command → healthy
- [ ] Q1–Q5 verified in the UI; restart test passed
- [ ] `make eval` passes and results are in the README
- [ ] Trace drill works; screenshot in README
- [ ] No secrets in repo/history
- [ ] Recording ≤ 5 min, link accessible
- [ ] (Optional) deployed URL smoke-tested from a different network
- [ ] Email drafted with all four required items
