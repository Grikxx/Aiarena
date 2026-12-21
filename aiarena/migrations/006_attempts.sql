CREATE TABLE daily_attempts (
    account_id uuid NOT NULL REFERENCES accounts(id),
    day date NOT NULL,
    used integer NOT NULL DEFAULT 0 CHECK (used >= 0),
    allowance integer CHECK (allowance >= 0),
    last_play timestamptz,
    PRIMARY KEY (account_id, day)
);

INSERT INTO daily_attempts (account_id, day, used, last_play)
SELECT owner_id, (created_at AT TIME ZONE 'UTC')::date, count(*), max(created_at)
FROM matches GROUP BY 1, 2;

CREATE TABLE attempt_changes (
    id bigint PRIMARY KEY GENERATED ALWAYS AS IDENTITY,
    account_id uuid NOT NULL REFERENCES accounts(id),
    changed_by uuid NOT NULL REFERENCES accounts(id),
    changed_at timestamptz NOT NULL DEFAULT now(),
    before_left integer NOT NULL CHECK (before_left >= 0),
    after_left integer NOT NULL CHECK (after_left >= 0)
);

CREATE INDEX changes_by_account ON attempt_changes (account_id, id DESC);
