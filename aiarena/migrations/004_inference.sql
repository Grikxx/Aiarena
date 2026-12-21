ALTER TABLE matches
    ADD COLUMN inference jsonb,
    ADD COLUMN model_calls smallint NOT NULL DEFAULT 0 CHECK (model_calls BETWEEN 0 AND 60),
    ADD CONSTRAINT private_models CHECK (
        (provider = 'scripted' AND inference IS NULL) OR
        (provider IN ('local', 'openai') AND inference IS NOT NULL
         AND inference->>'provider' IS NOT DISTINCT FROM provider AND NOT listed)
    ),
    ADD CONSTRAINT fixed_scores CHECK (NOT listed OR suite = 'fixed-v1');
