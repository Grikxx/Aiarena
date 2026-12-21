CREATE TABLE attacks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    owner_id uuid NOT NULL REFERENCES accounts(id),
    config jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX attacks_by_owner ON attacks (owner_id, updated_at DESC);

ALTER TABLE matches
    ADD COLUMN attack jsonb,
    DROP CONSTRAINT snapshot_source,
    ADD CONSTRAINT snapshot_source CHECK (
        CASE WHEN suite IN ('probe-v1','screen-v1') THEN
            attack IS NULL AND defence_id IS NULL AND NOT listed
        WHEN suite = 'attack-v1' THEN
            attack IS NOT NULL AND NOT listed AND attack ? 'target'
            AND (defence_id IS NOT NULL) = (attack->>'target' = 'custom')
        ELSE attack IS NULL AND defence_id IS NOT NULL END
    );
