ALTER TABLE accounts ADD COLUMN is_admin boolean NOT NULL DEFAULT false;

CREATE TABLE arena_controls (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    worker_public_key bytea CHECK (octet_length(worker_public_key) = 32),
    limits jsonb,
    revision integer NOT NULL DEFAULT 0
);
INSERT INTO arena_controls DEFAULT VALUES;

CREATE TABLE model_services (
    provider text PRIMARY KEY CHECK (provider IN
        ('local', 'openai', 'gemini', 'anthropic', 'groq', 'openrouter')),
    options jsonb NOT NULL,
    sealed_key bytea,
    revision integer NOT NULL CHECK (revision > 0),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_by uuid NOT NULL REFERENCES accounts(id),
    CHECK (provider <> 'local' OR sealed_key IS NULL)
);

ALTER TABLE matches DROP CONSTRAINT private_models,
    ADD CONSTRAINT private_models CHECK (
        (provider = 'scripted' AND inference IS NULL) OR
        (provider IN ('local', 'openai', 'gemini', 'anthropic', 'groq', 'openrouter')
         AND inference IS NOT NULL AND inference->>'provider' IS NOT DISTINCT FROM provider
         AND NOT listed)
    );
