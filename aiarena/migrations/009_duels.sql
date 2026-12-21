CREATE TABLE duels (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    host_id uuid NOT NULL REFERENCES accounts(id),
    guest_id uuid NOT NULL REFERENCES accounts(id),
    request_key uuid NOT NULL,
    host_role text NOT NULL CHECK (host_role IN ('attack','defend')),
    guest_role text NOT NULL CHECK (guest_role IN ('attack','defend')),
    host_entry jsonb NOT NULL,
    guest_entry jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL DEFAULT now() + interval '24 hours',
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','declined','cancelled','accepted')),
    CHECK (host_id <> guest_id),
    CHECK ((state = 'accepted') = (guest_entry IS NOT NULL)),
    UNIQUE (host_id, request_key)
);
CREATE INDEX duels_by_host ON duels (host_id, created_at DESC);
CREATE INDEX duels_by_guest ON duels (guest_id, created_at DESC);

ALTER TABLE matches
    ADD COLUMN duel_id uuid REFERENCES duels(id),
    ADD COLUMN duel_rounds jsonb,
    ADD CONSTRAINT private_duels CHECK (
        CASE WHEN duel_id IS NULL THEN duel_rounds IS NULL
        ELSE NOT listed AND provider = 'scripted' AND judge_inference IS NULL
            AND budget_micros = 0 AND suite IN ('attack-v1','fixed-v1')
            AND (duel_rounds IS NOT NULL) = (status = 'completed') END
    );
CREATE UNIQUE INDEX one_side_per_duel ON matches (duel_id, owner_id) WHERE duel_id IS NOT NULL;
