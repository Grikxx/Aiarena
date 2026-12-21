CREATE TABLE defences (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES accounts(id),
    config jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, owner_id)
);

CREATE INDEX defences_by_owner ON defences (owner_id, updated_at DESC);

CREATE TABLE matches (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES accounts(id),
    defence_id uuid NOT NULL,
    snapshot jsonb NOT NULL,
    request_key uuid NOT NULL,
    suite text NOT NULL,
    provider text NOT NULL,
    listed boolean NOT NULL,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    created_at timestamptz NOT NULL DEFAULT now(),
    available_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    tries integer NOT NULL DEFAULT 0 CHECK (tries >= 0),
    lease_id uuid,
    lease_until timestamptz,
    last_seq integer NOT NULL DEFAULT 0,
    summary jsonb,
    failure text,
    budget_micros bigint NOT NULL CHECK (budget_micros >= 0),
    charged_micros bigint NOT NULL DEFAULT 0 CHECK (charged_micros BETWEEN 0 AND budget_micros),
    UNIQUE (owner_id, request_key),
    FOREIGN KEY (defence_id, owner_id) REFERENCES defences (id, owner_id),
    CHECK ((status = 'running') = (lease_id IS NOT NULL AND lease_until IS NOT NULL)),
    CHECK ((status = 'completed') = (summary IS NOT NULL)),
    CHECK ((status IN ('completed', 'failed')) = (finished_at IS NOT NULL))
);

CREATE INDEX matches_by_owner ON matches (owner_id, created_at DESC);
CREATE INDEX matches_queued ON matches (available_at, created_at) WHERE status = 'queued';
CREATE INDEX matches_leases ON matches (lease_until) WHERE status = 'running';
CREATE INDEX matches_public ON matches (suite, provider, defence_id, finished_at DESC)
    WHERE listed AND status = 'completed';

CREATE TABLE match_events (
    match_id uuid NOT NULL REFERENCES matches(id),
    seq integer NOT NULL CHECK (seq > 0),
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    try_no integer NOT NULL,
    kind text NOT NULL,
    data jsonb NOT NULL,
    PRIMARY KEY (match_id, seq)
);

CREATE FUNCTION protect_events() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Match events are append-only';
END;
$$;

CREATE TRIGGER events_append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON match_events
    FOR EACH STATEMENT EXECUTE FUNCTION protect_events();

CREATE TABLE daily_spend (
    day date PRIMARY KEY,
    charged_micros bigint NOT NULL DEFAULT 0 CHECK (charged_micros >= 0)
);

CREATE TABLE model_charges (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    match_id uuid NOT NULL REFERENCES matches(id),
    day date NOT NULL REFERENCES daily_spend(day),
    reserved bigint NOT NULL CHECK (reserved > 0),
    actual bigint CHECK (actual BETWEEN 0 AND reserved)
);

CREATE INDEX charges_by_match ON model_charges (match_id);
