-- A conversation row. The messages and the last ad ids live in the checkpoint.

CREATE TABLE conversations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id text NOT NULL DEFAULT 'demo',
    title text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT conversations_title_len CHECK (title IS NULL OR char_length(title) <= 80)
);

CREATE INDEX conversations_user_updated ON conversations (user_id, updated_at DESC);
