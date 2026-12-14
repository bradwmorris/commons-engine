BEGIN;
CREATE TABLE IF NOT EXISTS runs (
    workspace text NOT NULL,
    contributor text NOT NULL,
    agent text NOT NULL CHECK(agent IN ('codex','pi','claude')),
    run_id text NOT NULL CHECK(length(run_id) BETWEEN 1 AND 512),
    trace_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    model text,
    events jsonb NOT NULL,
    synced_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(workspace, contributor, agent, run_id)
);

ALTER TABLE runs ADD COLUMN IF NOT EXISTS total_tokens bigint
    CHECK(total_tokens BETWEEN 0 AND 9007199254740991);
ALTER TABLE runs ADD COLUMN IF NOT EXISTS project text;
ALTER TABLE runs ADD COLUMN IF NOT EXISTS stage text NOT NULL DEFAULT 'inbox'
    CHECK(stage IN ('inbox','reviewed'));
ALTER TABLE runs ADD COLUMN IF NOT EXISTS pinned_at timestamptz;
ALTER TABLE runs ADD COLUMN IF NOT EXISTS revision integer NOT NULL DEFAULT 0;

CREATE TABLE IF NOT EXISTS notes (
    trace_id uuid PRIMARY KEY REFERENCES runs(trace_id) ON DELETE CASCADE,
    body text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE OR REPLACE VIEW spans AS
SELECT workspace, trace_id, n AS turn, e->>'role' AS role, e->>'content' AS content,
       e->>'tool' AS tool, e->>'call_id' AS call_id, e->>'timestamp' AS timestamp,
       (e->>'error')::boolean AS error, e->>'agent' AS agent, e->>'instance' AS instance,
       (e->>'own_input')::boolean AS own_input, (e->>'running')::boolean AS running
FROM runs, jsonb_array_elements(events) WITH ORDINALITY AS x(e,n);

CREATE OR REPLACE VIEW traces AS
SELECT r.workspace, r.contributor, r.agent, r.run_id, r.trace_id, r.model,
       r.synced_at, jsonb_array_length(events) AS n_turns,
       (SELECT string_agg(role || ': ' || content, E'\n' ORDER BY turn)
        FROM spans s WHERE s.trace_id=r.trace_id AND role IN ('user','assistant')) AS transcript,
       r.project, r.stage, n.body AS notes, r.revision, r.pinned_at, r.total_tokens
FROM runs r LEFT JOIN notes n USING(trace_id);

CREATE OR REPLACE FUNCTION sync_run(w text, who text, doc jsonb)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    prev runs;
    incoming jsonb := doc->'spans';
    tokens bigint := (doc->>'total_tokens')::bigint;
    added int;
BEGIN
    INSERT INTO runs(workspace,contributor,agent,run_id,model,events,project)
    VALUES(w,who,doc->>'agent',doc->>'run_id',doc->>'model','[]','Unassigned')
    ON CONFLICT DO NOTHING;
    SELECT * INTO STRICT prev FROM runs WHERE workspace=w AND contributor=who
        AND agent=doc->>'agent' AND run_id=doc->>'run_id' FOR UPDATE;
    IF EXISTS (SELECT FROM jsonb_array_elements(incoming) WITH ORDINALITY x(e,n)
               WHERE n<=jsonb_array_length(prev.events) AND prev.events->(n::int-1) <> e)
    THEN RETURN '{"conflict":true}'; END IF;
    added := greatest(0,jsonb_array_length(incoming)-jsonb_array_length(prev.events));
    IF added>0 THEN
        UPDATE runs SET events=incoming, total_tokens=tokens,
            synced_at=now(), model=coalesce(prev.model, doc->>'model')
        WHERE trace_id=prev.trace_id;
    -- Usage can arrive after the final response. Do not reorder traces on backfill
    -- or let a replay of an older snapshot reduce the recorded counter.
    ELSIF jsonb_array_length(incoming)=jsonb_array_length(prev.events)
          AND tokens > coalesce(prev.total_tokens,-1) THEN
        UPDATE runs SET total_tokens=tokens WHERE trace_id=prev.trace_id;
    END IF;
    RETURN jsonb_build_object('trace_id',prev.trace_id,'added',added);
END $$;

CREATE OR REPLACE FUNCTION review_trace(w text, doc jsonb)
RETURNS jsonb LANGUAGE plpgsql AS $$
DECLARE
    changed runs;
BEGIN
    UPDATE runs SET
        project=coalesce(doc->>'project',project),
        stage=coalesce(doc->>'stage',stage),
        pinned_at=CASE WHEN doc ? 'pinned' THEN
            CASE WHEN (doc->>'pinned')::boolean THEN now() END ELSE pinned_at END,
        revision=revision+1
    WHERE workspace=w AND trace_id=(doc->>'trace_id')::uuid
      AND revision=(doc->>'revision')::integer RETURNING * INTO changed;
    IF NOT FOUND THEN RETURN '{"conflict":true}'; END IF;
    IF doc ? 'notes' THEN
        IF doc->>'notes' = '' THEN
            DELETE FROM notes WHERE trace_id=changed.trace_id;
        ELSE
            INSERT INTO notes(trace_id,body) VALUES(changed.trace_id,doc->>'notes')
            ON CONFLICT(trace_id) DO UPDATE SET body=excluded.body,updated_at=now();
        END IF;
    END IF;
    RETURN jsonb_build_object('stage',changed.stage,'project',changed.project,
        'revision',changed.revision,'pinned_at',changed.pinned_at,'notes',(SELECT body FROM notes WHERE trace_id=changed.trace_id));
END $$;
COMMIT;
