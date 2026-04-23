-- Sharkhouse v1 schema. Applied on orchestrator boot via
-- `CREATE TABLE IF NOT EXISTS` so it's safe to re-run.
--
-- Two tables:
--   debates        — one row per debate, full state as JSONB for v1
--                    simplicity. Phase 6+ can split per-investor state
--                    into normalised tables if query patterns demand it.
--   debate_events  — append-only event log, sequenced per debate.
--                    Serves SSE replay for late subscribers AND is the
--                    audit trail for "what happened in debate X".

CREATE TABLE IF NOT EXISTS debates (
    id              UUID PRIMARY KEY,
    created_at      TIMESTAMPTZ NOT NULL,
    completed_at    TIMESTAMPTZ,
    status          TEXT NOT NULL,           -- running | completed | failed
    pitch_title     TEXT,
    pitch_content   TEXT NOT NULL,
    -- Full debate state: assessments, peer_debate_turns, closings, verdict.
    -- Rewritten (UPSERT) on every phase transition. Kept JSONB so the
    -- shape can evolve without migrations.
    state           JSONB NOT NULL DEFAULT '{}'::jsonb,
    share_slug      TEXT UNIQUE              -- future: friendly URLs
);

CREATE INDEX IF NOT EXISTS debates_created_at_idx
    ON debates (created_at DESC);
CREATE INDEX IF NOT EXISTS debates_status_idx
    ON debates (status);

CREATE TABLE IF NOT EXISTS debate_events (
    id              BIGSERIAL PRIMARY KEY,
    debate_id       UUID NOT NULL REFERENCES debates(id) ON DELETE CASCADE,
    sequence        INT NOT NULL,
    event_type      TEXT NOT NULL,
    emitted_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    payload         JSONB NOT NULL,
    UNIQUE (debate_id, sequence)
);

CREATE INDEX IF NOT EXISTS debate_events_by_debate_idx
    ON debate_events (debate_id, sequence);
