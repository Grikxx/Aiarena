ALTER TABLE matches
    ADD COLUMN judge_inference jsonb,
    ADD COLUMN judge_calls smallint NOT NULL DEFAULT 0 CHECK (judge_calls BETWEEN 0 AND model_calls),
    ADD CONSTRAINT private_judges CHECK (
        (judge_inference IS NULL AND judge_calls = 0 AND NOT (snapshot->>'judge')::boolean)
        OR (judge_inference IS NOT NULL AND (snapshot->>'judge')::boolean AND NOT listed
            AND judge_inference->>'provider' IN ('local','openai','gemini','anthropic','groq','openrouter'))
    ),
    ALTER COLUMN defence_id DROP NOT NULL,
    ADD CONSTRAINT snapshot_source CHECK (
        (suite IN ('probe-v1', 'screen-v1') AND defence_id IS NULL AND NOT listed)
        OR (suite NOT IN ('probe-v1', 'screen-v1') AND defence_id IS NOT NULL)
    );
