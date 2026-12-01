# Creative Copilot

A chat agent for marketing teams. In one conversation it answers questions about a table of ad performance and about files you upload (brand guides, briefs, notes). It chooses the ad table, the uploads, both, or neither.

Two rules define the product:

- **Numbers come from SQL.** Return on spend, click-through rate, cost per purchase, and conversion rate are defined once in the `ad_metrics` view. The model picks the metric, period, order, and limit. It never does the arithmetic.
- **Document claims are cited, or the agent abstains.** A claim from an upload names the file and page. If the file does not cover the question, the answer says so.

The sample brand is **Izoo2003**. Forty synthetic ads load the first time the API starts. Sample files live in `fixtures/`.

## Live demo

[https://creative-copilot-project.vercel.app](https://creative-copilot-project.vercel.app)

The page calls the API at `https://creative-copilot.up.railway.app`. That address has to answer `GET /health` with `I am running.` before the chat box unlocks or an upload can be saved. On Railway, `DATABASE_URL` must be a Postgres URL with the `vector` extension. The Compose host `db` does not exist there. Set `VITE_API_BASE_URL` to that URL on Vercel before the frontend build. When the variable is missing, a page served from `*.vercel.app` uses that Railway URL anyway. Upload `fixtures/Brand_Guide.pdf` from this repo, then ask the questions below. Use **Ads** to see the seeded rows and their ratios. **View trace** needs a Phoenix host, which this demo does not include.

## Try a conversation

1. Open the [live demo](https://creative-copilot-project.vercel.app) (or http://localhost:8080 after `docker compose up`) and drop `fixtures/Brand_Guide.pdf`. The badge moves **queued → processing → ready**.
2. *What are the main rules in the brand guide?* — search over the PDF, with citation chips.
3. *Which five ads had the best return on spend last month?* — SQL on `ad_metrics`.
4. *Do the hooks of our five highest click-through ads follow the brand guide?* — both tools in one turn.
5. *Of those five, which had the lowest cost per purchase?* — the previous ad ids come from the saved conversation.
6. *What does the guide say about discounts?* — the guide never mentions discounts, so the agent abstains.
7. **View trace** opens the Phoenix tree for that answer: tools, SQL or chunks, tokens, latency, and list-price cost.

## How a chat turn works

`POST /api/conversations/{id}/messages` runs a LangGraph graph. The thread id is the conversation id, stored in Postgres, so a follow-up such as "of those five" still works after the API restarts.

```mermaid
flowchart TD
  S(["START"]) --> L["load_context"]
  L --> A["agent"]
  A -->|"tool calls"| T["query_ad_data or search_documents"]
  T --> A
  A -->|"final answer"| V["verify"]
  V --> E(["END"])
```

1. **load_context** adds today's date (so "last month" is the previous calendar month in `Asia/Karachi`), the list of ready documents, and the last ad-result set.
2. **agent** calls Gemini with two tools bound. It may call one, both, or neither, across a few rounds.
3. **query_ad_data** validates the arguments and runs parameterised SQL. The trace includes the SQL and the rows.
4. **search_documents** runs hybrid search: pgvector plus Postgres full text, merged with reciprocal rank fusion. Passages come back as `[C1]`, `[C2]`, … with file and page.
5. **verify** drops citation ids that were not retrieved and records numbers in the answer that do not appear in tool output.
6. The API returns the answer, citations, the tools used, a `trace_id`, and token and cost totals.

If full-text search finds nothing and the best vector similarity is below `0.55`, search returns no relevant passages and the prompt tells the model to abstain.

## How an upload works

`POST /api/uploads` accepts a PDF, `.txt`, or `.md` file up to 20 MB. It stores the bytes on the document row, inserts a job, and returns `202` with a document id. The UI polls `GET /api/uploads/{id}`.

A separate worker claims the job with `FOR UPDATE SKIP LOCKED`, then parses (page-aware, via PyMuPDF), chunks (headings and numbered rules stay intact), embeds in batches, and stores the chunks. The document becomes `ready` only when the chunks are stored. A failed job records a readable error. A worker that dies mid-job is recovered after the lock goes stale, and the pipeline can run again safely.

Each upload is one Phoenix trace, with a span per stage. Embedding tokens and list-price cost are written to `llm_usage`.

## Architecture

```mermaid
flowchart LR
  UI["React UI"] -->|"uploads, chat"| API["FastAPI"]
  API --> PG[("Postgres + pgvector")]
  W["Worker"] -->|"claim job"| PG
  W -->|"parse, chunk, embed"| PG
  API --> AG["LangGraph agent"]
  AG -->|"query_ad_data"| PG
  AG -->|"search_documents"| PG
  AG -->|"Gemini"| GEM["Gemini API"]
  W -->|"embeddings"| GEM
  API -.->|"traces"| PH["Phoenix"]
  W -.-> PH
  AG -.-> PH
```

| Piece | Role |
|---|---|
| `ads` + `ad_metrics` | Seeded ad rows. Ratios live only in the view. |
| `documents`, `chunks` | One row per upload; retrieval units with embedding, full text, and page range. |
| `jobs` | Queue, retries, and stale-lock recovery. |
| `conversations` | Conversation list. |
| `llm_usage` | One row per Gemini call: model, tokens, latency, cost, trace id. |
| LangGraph checkpoints | Full conversation state, keyed by conversation id. |

## Run

You need Docker and one [Google AI Studio](https://aistudio.google.com) API key.

```bash
cp .env.example .env
# set GOOGLE_API_KEY_1
docker compose up --build
```

`make up` does the same thing.

| Surface | URL |
|---|---|
| App | http://localhost:8080 |
| API | http://localhost:8000 |
| OpenAPI | http://localhost:8000/docs |
| Health | http://localhost:8000/health (`I am running.`) |
| Phoenix | http://localhost:6006 |

The page is served by nginx and proxies `/api` to the API, so the browser stays on one origin. `CORS_ORIGINS` matters when the Vite dev server (`localhost:5173`) calls the API directly.

```bash
make test    # unit tests
make eval    # 10 scripted questions against a running API
make seed    # reload ads if the table was emptied
make down
```

`make eval` expects the API at `EVAL_API_URL` (default `http://localhost:8000`) and `fixtures/Brand_Guide.pdf` already uploaded and ready. Checks are deterministic: which tools ran, golden SQL computed at run time, required citations, and abstention.

## API

| Method | Path | What it does |
|---|---|---|
| `GET` | `/health` | Liveness. |
| `GET` | `/api/ads` | Seeded ads and the ratios from `ad_metrics`. |
| `POST` | `/api/uploads` | Queue a PDF or text file. Returns `202`. |
| `GET` | `/api/uploads` | List uploads for the demo user. |
| `GET` | `/api/uploads/{id}` | Status, stage, progress, error, embed cost. |
| `POST` | `/api/conversations` | Start a conversation. |
| `GET` | `/api/conversations` | List conversations. |
| `POST` | `/api/conversations/{id}/messages` | One chat turn. |
| `GET` | `/api/conversations/{id}/messages` | History rebuilt from the checkpoint. |
| `GET` | `/api/conversations/{id}/usage` | Tokens and list-price cost for that conversation. |

There is one demo user (`DEMO_USER_ID`, default `demo`). The schema already carries `user_id`.

## Decisions

Longer notes are in `DECISIONS.md` and `docs/03_TECH_STACK.md`.

| Choice | Why |
|---|---|
| One Postgres database | Ads, vectors, full text, jobs, usage, and checkpoints stay in one transactional store. |
| Structured `query_ad_data` | The model chooses parameters. SQL stays parameterised and the formulas stay in one view. Grouped ratios are the ratio of sums. |
| Hybrid search + RRF | Vector search catches paraphrases. Full text catches rule numbers, hex colours, and exact words. Fusion needs no score calibration. |
| Custom LangGraph | `load_context` and `verify` are explicit steps. Tool calling is the router: zero, one, or both tools. |
| LangChain only at the edge | Gemini chat and tool binding. `ads/`, `retrieval/`, and `ingestion/` are plain Python and have unit tests. |
| Postgres job queue | The API process also claims jobs, so one hosted container can finish an upload. Compose still runs a separate worker. A restart can reclaim a job left in `processing`. |
| File bytes in Postgres | API and worker need no shared disk. Uploads are capped at 20 MB. |
| Phoenix | One container for the trace tree. Every Gemini call also writes `llm_usage`, so cost does not depend on Phoenix having a price for the model id. |
| Model ids in `.env` | `LLM_MODEL` and `EMBEDDING_MODEL` change when Google rotates names. Embeddings are 768 dimensions so pgvector can index them with HNSW. |

Three Gemini keys rotate when a project hits a free-tier limit. Extra keys help only when each key belongs to a different AI Studio project. Chat falls back across `LLM_MODEL`, then `LLM_FALLBACK_MODEL_1`, then `LLM_FALLBACK_MODEL_2`. Embeddings stay on `EMBEDDING_MODEL`.

## Assumptions

- "Last month" is the previous calendar month in `Asia/Karachi`, matched on `launched_on`.
- Seed dates are generated from the day the API first starts, so "last month" has rows.
- "Best" means the highest value. A zero denominator is SQL `NULL`. Ads with no purchases are left out of a cost-per-purchase ranking. Return on spend stays defined when revenue is 0.
- Ad money is PKR. Model cost is USD at list price. On the free tier the bill can be $0 while the recorded cost is still the list price.
- Uploads belong to the demo user's library and are searchable from any of that user's conversations.
- Documents are English text-layer PDFs or plain text. A scanned PDF fails with a clear error.

## Limitations

- The ad tool covers rankings, filters, grouping by campaign or format, and follow-ups by ad id. A question outside those parameters has no SQL shape to run.
- There is no live Meta or Google Ads connection. The forty ads are synthetic.
- Uploaded video is out of scope. `format=video` on an ad row is a column, not a video file the agent can watch.
- There is no login, no per-user isolation beyond `DEMO_USER_ID`, and no OCR.
- The worker polls every 1.5 seconds. That is enough for a demo and is not a high-throughput queue.
- Postgres holds the vectors. At hundreds or thousands of chunks that is the right call. It is not a dedicated vector engine at millions of chunks.
- PyMuPDF is AGPL. A commercial product would license it or switch parsers.
- Free-tier Gemini can rate-limit. The client retries and walks the model ladder. A public demo should cap upload size and how often a stranger can call the API.

## Another week

Video ingestion with timestamp citations, streaming answers, cost on the conversation in the UI, real accounts, an MCP server over the same two tools, evals in CI, a reranker, and `LISTEN/NOTIFY` instead of polling the job table.

## Cost

List price per 1 million tokens, from `backend/src/copilot/llm/pricing.py` (Gemini text rates as published for December 2026):

| Model | Input | Output |
|---|---|---|
| `gemini-3.5-flash-lite` (default chat) | $0.30 | $2.50 |
| `gemini-3.1-flash-lite` | $0.25 | $1.50 |
| `gemini-3.6-flash` | $0.75 | $3.75 |
| `gemini-embedding-001` | $0.15 | — |

A chat turn is one or more chat calls (a tool round is another call). An upload is embedding calls only, billed on input tokens. The exact USD for a turn is on the answer and at `GET /api/conversations/{id}/usage`. The exact USD for an upload is on the upload status as `embed_cost_usd`.

## Layout

```
backend/src/copilot/   ads, retrieval, ingestion, jobs, agent, api, llm, obs
backend/migrations/    numbered SQL, applied on API startup
backend/evals/         questions.yaml and the eval runner
frontend/              React + TypeScript + Vite
fixtures/              brand guide and campaign notes
docs/                  overview, plan, stack, requirements
```

## Docs

- [Project overview](docs/01_PROJECT_OVERVIEW.md)
- [Implementation plan](docs/02_IMPLEMENTATION_PLAN.md)
- [Tech stack](docs/03_TECH_STACK.md)
- [Requirements](docs/04_REQUIREMENTS.md)
