-- A question could not say which pursuit it was asked for.
--
-- A pursuit's round puts a question about the execution the round observes,
-- and whoever answers it has to know what the pursuit allows and what its
-- earlier rounds did, or it chooses the next step blind. The inquiry cannot
-- say: Counsel knows nothing of Pursuit, and the round, which holds both
-- ids, lives in the pursuit's stream. So the only way from a question to its
-- loop was to read every pursuit and search its rounds.
--
-- One column, so the listing can be narrowed to the pursuit one of whose
-- rounds put a given question:
--
--   inquiry_ids   every inquiry the pursuit's rounds put, in the order they
--                 opened, each once. Written from the round-opened event,
--                 and only when it is not already there, so a redelivered
--                 round leaves it as it was.
--
-- The rounds themselves stay off the row for the reason they always were:
-- a pursuit gathers them without bound. The ids are here to find a pursuit
-- by, and nothing reads them back off a row.
--
-- Dropped and rebuilt rather than altered, for the reason every rebuild of a
-- projection here gives: it is derived, no existing row could supply the new
-- column, and the bookmark below starts at zero so the worker recomputes
-- every row from the log. No trigger hangs off this table, so there is
-- nothing to put back.
DROP TABLE IF EXISTS proj_pursuit_pursuit_summary;  -- atlas:safety:allow=projection table, rebuilt from the event log

CREATE TABLE proj_pursuit_pursuit_summary (
    pursuit_id  uuid        PRIMARY KEY,
    actor_id    uuid        NOT NULL,
    goal        text        NOT NULL,
    beamline    text        NOT NULL,
    status      text        NOT NULL,
    held_for    text,
    round_count integer     NOT NULL,
    inquiry_ids uuid[]      NOT NULL DEFAULT '{}',
    created_at  timestamptz NOT NULL,
    stopped_at  timestamptz
);

-- The beamline lookup, unchanged from the table this replaces.
CREATE INDEX proj_pursuit_pursuit_summary_beamline_idx
    ON proj_pursuit_pursuit_summary (beamline, created_at DESC, pursuit_id DESC);

-- The triage lookup, unchanged.
CREATE INDEX proj_pursuit_pursuit_summary_held_idx
    ON proj_pursuit_pursuit_summary (created_at DESC, pursuit_id DESC)
    WHERE status = 'Held';

-- The keyset-pagination sort key, unchanged.
CREATE INDEX proj_pursuit_pursuit_summary_keyset_idx
    ON proj_pursuit_pursuit_summary (created_at DESC, pursuit_id DESC);

-- The question-to-pursuit lookup. A GIN index because the question asked of
-- this column is whether an array holds one value, which a btree cannot
-- answer without reading every row.
CREATE INDEX proj_pursuit_pursuit_summary_inquiry_idx
    ON proj_pursuit_pursuit_summary USING GIN (inquiry_ids);

GRANT SELECT, INSERT, UPDATE, DELETE ON proj_pursuit_pursuit_summary TO keeper_app;

-- Recreated, so the bookmark goes too and starts at zero.
DELETE FROM projection_bookmarks WHERE name = 'proj_pursuit_pursuit_summary';
INSERT INTO projection_bookmarks (name)
VALUES ('proj_pursuit_pursuit_summary')
ON CONFLICT DO NOTHING;
