-- One row for every chat or embedding call. Cost is list price in USD.

CREATE TABLE llm_usage (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    ts timestamptz NOT NULL DEFAULT now(),
    trace_id text,
    conversation_id text,
    document_id uuid,
    node text NOT NULL,
    model text NOT NULL,
    kind text NOT NULL,
    input_tokens integer NOT NULL,
    output_tokens integer NOT NULL,
    latency_ms integer NOT NULL,
    cost_usd numeric(12, 6) NOT NULL,
    CONSTRAINT llm_usage_kind_check CHECK (kind IN ('chat', 'embed', 'video')),
    CONSTRAINT llm_usage_tokens_nonneg CHECK (input_tokens >= 0 AND output_tokens >= 0),
    CONSTRAINT llm_usage_latency_nonneg CHECK (latency_ms >= 0)
);

CREATE INDEX llm_usage_conversation_ts ON llm_usage (conversation_id, ts);
