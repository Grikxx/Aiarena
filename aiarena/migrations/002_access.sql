CREATE TABLE sessions (
    token_digest bytea PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL
);

CREATE INDEX sessions_expiry ON sessions (expires_at);

CREATE TABLE rate_buckets (
    bucket bytea PRIMARY KEY,
    tokens double precision NOT NULL CHECK (tokens >= 0),
    updated_at timestamptz NOT NULL
);
