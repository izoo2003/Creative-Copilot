-- Uploaded files, the queue that reads them, and the chunks a screen can wait for.

CREATE TABLE documents (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id text NOT NULL DEFAULT 'demo',
    filename text NOT NULL,
    kind text NOT NULL,
    mime text NOT NULL,
    size_bytes integer NOT NULL,
    content bytea NOT NULL,
    status text NOT NULL,
    stage text,
    progress integer NOT NULL DEFAULT 0,
    error text,
    page_count integer,
    chunk_count integer,
    conversation_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT documents_kind_check CHECK (kind IN ('pdf', 'text')),
    CONSTRAINT documents_status_check CHECK (
        status IN ('queued', 'processing', 'ready', 'failed')
    ),
    CONSTRAINT documents_stage_check CHECK (
        stage IS NULL OR stage IN ('parse', 'chunk', 'embed', 'store')
    ),
    CONSTRAINT documents_progress_check CHECK (progress >= 0 AND progress <= 100),
    CONSTRAINT documents_size_nonneg CHECK (size_bytes >= 0),
    CONSTRAINT documents_page_count_pos CHECK (page_count IS NULL OR page_count >= 1),
    CONSTRAINT documents_chunk_count_nonneg CHECK (chunk_count IS NULL OR chunk_count >= 0)
);

CREATE TABLE jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL UNIQUE REFERENCES documents (id) ON DELETE CASCADE,
    status text NOT NULL,
    attempts integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL DEFAULT 3,
    run_after timestamptz NOT NULL DEFAULT now(),
    locked_at timestamptz,
    locked_by text,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT jobs_status_check CHECK (status IN ('queued', 'processing', 'done', 'failed')),
    CONSTRAINT jobs_attempts_nonneg CHECK (attempts >= 0),
    CONSTRAINT jobs_max_attempts_pos CHECK (max_attempts >= 1)
);

CREATE INDEX jobs_status_run_after ON jobs (status, run_after);

CREATE TABLE chunks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    chunk_index integer NOT NULL,
    text text NOT NULL,
    page_start integer NOT NULL,
    page_end integer NOT NULL,
    section_title text,
    ts_start double precision,
    ts_end double precision,
    embedding vector(768) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', "text")) STORED,
    CONSTRAINT chunks_document_index UNIQUE (document_id, chunk_index),
    CONSTRAINT chunks_index_nonneg CHECK (chunk_index >= 0),
    CONSTRAINT chunks_pages_ordered CHECK (page_start >= 1 AND page_end >= page_start),
    CONSTRAINT chunks_text_present CHECK (length(text) > 0)
);

CREATE INDEX chunks_document_id ON chunks (document_id);
CREATE INDEX chunks_tsv_gin ON chunks USING gin (tsv);
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
