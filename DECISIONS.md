# Decisions

Scratch notes for the README. One or two lines each.

- Empty app: `GET /health` returns the plain text `I am running.` Migration `001_extensions.sql` only enables the `vector` extension; later tables are new files.
- Phoenix in Docker listens on every interface, which turns on a login. `PHOENIX_ENABLE_AUTH=false` keeps the local trace screen open without an account.
- Brand name for the fictional guide and sample ads: **Izoo2003**.
- Ad ratios live only in the `ad_metrics` view: return on spend is `revenue / NULLIF(spend, 0)`, click-through rate is `clicks / NULLIF(impressions, 0)`, cost per purchase is `spend / NULLIF(purchases, 0)`, and conversion rate is `purchases / NULLIF(clicks, 0)`. A zero denominator is null.
- Forty Izoo2003 ads load when `ads` is empty. The five highest click-through hooks are written to break a typical guide: AD-0001 "STOP SCROLLING — only today!!!", AD-0002 "GUARANTEED #1 RESULTS", AD-0003 "LAST CHANCE!!! 🔥🔥🔥", AD-0004 "Cures tired skin overnight", AD-0005 "BEST SKIN EVER — act now!!!".
- Assignment clock started **4:29 pm, 30 November 2026**, Asia/Karachi (UTC+5). The 36 hours end at **4:29 am, 2 December 2026**. As of 11:08 pm on 1 December, about 5 hours 21 minutes remain.
- Ad questions are parameters. The model picks metric, period, order, and limit; `query_ad_data` runs parameterised SQL on `ad_metrics`. Grouped ratios are ratio of sums: `SUM(revenue) / NULLIF(SUM(spend), 0)`.
- A zero purchase count makes cost per purchase null, and that row is left out of a cost-per-purchase ranking. Return on spend stays defined when revenue is 0.
- Upload bytes live on the document row, and the screen reads status from that row: queued, processing, ready, or failed.
- The worker is a separate process so a restart can reclaim a job left in processing.
- Search names the file and page. With no full-text hit, a best similarity below 0.55 says the file never mentions the topic. A short sample scored on-topic questions from 0.60 to 0.76 and "discounts" at 0.55, so that question abstained; "coupons" (0.56) and "sale" (0.59) still clear 0.55, and that gap is too small to raise the threshold before the brand guide exists.
- Question embeddings use `RETRIEVAL_QUERY` and stored chunks use `RETRIEVAL_DOCUMENT`. A file already marked ready keeps its old vectors until it is uploaded again.
- Chat chooses the ad table, an upload, both, or neither. The last ad ids live in the Postgres checkpoint, and the thread is the conversation id, so "of those five" still works after a restart.
- A Gemini function call is sent back with the thought signature from that part. The next turn is rejected without it.
- Every chat turn and every upload is one Phoenix trace. Turns in a conversation share `session.id`. Each Gemini call writes tokens, latency, and list-price cost to `llm_usage`.
- Eval checks are deterministic: tools, golden SQL, citations, and abstention. View trace opens Phoenix at `/redirects/traces/{trace_id}`.
