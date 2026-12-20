CREATE TABLE IF NOT EXISTS users (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 kind text NOT NULL CHECK(kind IN ('human','agent')),
 name text NOT NULL UNIQUE CHECK(length(trim(name))>0),
 role text NOT NULL DEFAULT 'member' CHECK(role IN ('owner','member')),
 active boolean NOT NULL DEFAULT true,
 profile jsonb NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS credentials (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid NOT NULL REFERENCES users,
 kind text NOT NULL DEFAULT 'token', secret_hash text NOT NULL UNIQUE,
 scope text NOT NULL CHECK(scope IN ('read','write','capture')),
 expires_at timestamptz, revoked_at timestamptz
);
CREATE TABLE IF NOT EXISTS objects (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), kind text NOT NULL,
 title text NOT NULL, description text NOT NULL DEFAULT '', body text,
 fields jsonb NOT NULL DEFAULT '{}' CHECK(jsonb_typeof(fields)='object'),
 revision integer NOT NULL DEFAULT 1 CHECK(revision>=0),
 CHECK (kind <> 'trace' OR coalesce(body,'')='')
);
CREATE INDEX IF NOT EXISTS objects_kind ON objects(kind,title);
CREATE INDEX IF NOT EXISTS objects_text ON objects USING gin(
 to_tsvector('simple',title||' '||description||' '||coalesce(body,'')));
CREATE TABLE IF NOT EXISTS runs (
 trace_id uuid PRIMARY KEY REFERENCES objects DEFERRABLE INITIALLY DEFERRED,
 contributor text NOT NULL, agent text NOT NULL, run_id text NOT NULL,
 events jsonb NOT NULL CHECK(jsonb_typeof(events)='array'), model text,
 total_tokens bigint CHECK(total_tokens>=0), synced_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE(contributor,agent,run_id)
);
CREATE INDEX IF NOT EXISTS run_order ON runs(synced_at DESC, trace_id);
CREATE OR REPLACE FUNCTION require_pair() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE k uuid;
BEGIN
 k := (coalesce(to_jsonb(NEW),to_jsonb(OLD))->>TG_ARGV[0])::uuid;
 IF EXISTS(SELECT FROM objects WHERE id=k AND kind='trace') <> EXISTS(SELECT FROM runs WHERE trace_id=k)
 THEN RAISE EXCEPTION 'Trace and run must share an ID' USING ERRCODE='23514'; END IF;
 RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS require_trace ON runs;
DROP TRIGGER IF EXISTS require_run ON objects;
CREATE CONSTRAINT TRIGGER require_trace AFTER INSERT OR DELETE OR UPDATE OF trace_id ON runs
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION require_pair('trace_id');
CREATE CONSTRAINT TRIGGER require_run AFTER INSERT OR DELETE OR UPDATE OF kind,id ON objects
 DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION require_pair('id');
CREATE TABLE IF NOT EXISTS links (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), from_ref jsonb NOT NULL,
 relation text NOT NULL, to_ref jsonb NOT NULL, explanation text,
 revision integer NOT NULL DEFAULT 1, UNIQUE(from_ref,relation,to_ref)
);
CREATE INDEX IF NOT EXISTS links_from ON links((from_ref->>'id'));
CREATE INDEX IF NOT EXISTS links_to ON links((to_ref->>'id'));
CREATE TABLE IF NOT EXISTS artifacts (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), object_id uuid NOT NULL REFERENCES objects,
 kind text NOT NULL, content_ref text, digest text,
 state text NOT NULL CHECK(state IN ('complete','incomplete','unavailable')),
 supersedes_id uuid REFERENCES artifacts DEFERRABLE INITIALLY DEFERRED,
 metadata jsonb NOT NULL DEFAULT '{}', CHECK(id<>supersedes_id),
 CHECK(state<>'complete' OR (content_ref IS NOT NULL AND digest IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS changes (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), target_ref jsonb NOT NULL, revision integer NOT NULL,
 actor_id uuid REFERENCES users, action text NOT NULL, occurred_at timestamptz NOT NULL DEFAULT now(),
 details jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS change_history ON changes((target_ref->>'id'), revision, occurred_at);
CREATE TABLE IF NOT EXISTS request_receipts (
 actor_id uuid REFERENCES users, request_key text, request_hash text NOT NULL, result_ref jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(actor_id,request_key)
);
CREATE OR REPLACE VIEW object_history AS
 SELECT o.*,first_edit.occurred_at created_at,first_edit.actor_id created_by,
 last_edit.occurred_at updated_at,last_edit.actor_id updated_by
 FROM objects o
 LEFT JOIN LATERAL (SELECT * FROM changes WHERE target_ref->>'id'=o.id::text ORDER BY revision,occurred_at LIMIT 1) first_edit ON true
 LEFT JOIN LATERAL (SELECT * FROM changes WHERE target_ref->>'id'=o.id::text ORDER BY revision DESC,occurred_at DESC LIMIT 1) last_edit ON true;
CREATE OR REPLACE VIEW notes AS
 SELECT (fields->>'legacy_trace_id')::uuid trace_id, body, fields->>'updated_at' updated_at FROM objects
 WHERE kind='note' AND fields ? 'legacy_trace_id' AND NOT fields ? '_deleted';
CREATE OR REPLACE VIEW visible AS
 SELECT * FROM objects WHERE NOT fields ? '_deleted' AND NOT fields ? '_historical';
CREATE OR REPLACE VIEW conversation_runs AS
 SELECT 'team'::text workspace,r.*,coalesce(fields->>'project','Unassigned') project,
 coalesce(fields->>'stage','inbox') stage, o.revision, fields->>'pinned_at' pinned_at
 FROM runs r JOIN visible o ON o.id=r.trace_id WHERE coalesce(o.fields->>'trace_type','') <> 'background';
CREATE OR REPLACE VIEW spans AS
 SELECT workspace, trace_id, n AS turn, e->>'role' AS role, e->>'content' AS content,
 e->>'tool' AS tool, e->>'call_id' AS call_id, e->>'timestamp' AS timestamp,
 (e->>'error')::boolean AS error, e->>'agent' AS agent,e->>'instance' AS instance,
 (e->>'own_input')::boolean AS own_input,(e->>'running')::boolean AS running,e->>'event_id' AS event_id
 FROM conversation_runs, jsonb_array_elements(events) WITH ORDINALITY AS x(e,n)
 WHERE e->>'role'<>'execution';
CREATE OR REPLACE VIEW traces AS
 SELECT r.workspace,r.contributor,r.agent,r.run_id,r.trace_id,r.model,r.synced_at,
 (SELECT count(*) FROM jsonb_array_elements(events) e WHERE e->>'role'<>'execution') n_turns,
 (SELECT string_agg(e->>'role'||': '||(e->>'content'), E'\n' ORDER BY n)
 FROM jsonb_array_elements(events) WITH ORDINALITY x(e,n) WHERE e->>'role' IN ('user','assistant')) AS transcript,
 r.project,r.stage,n.body AS notes,r.revision,r.pinned_at,r.total_tokens
 FROM conversation_runs r LEFT JOIN notes n USING(trace_id);
CREATE OR REPLACE VIEW visible_links AS
 SELECT l.* FROM links l WHERE NOT EXISTS (
 SELECT FROM (VALUES(l.from_ref),(l.to_ref)) AS endpoint(r)
 LEFT JOIN artifacts a ON r->>'kind'='artifact' AND a.id=(r->>'id')::uuid
 LEFT JOIN visible o ON o.id=coalesce(a.object_id,(r->>'id')::uuid)
 WHERE r->>'kind'<>'user' AND o.id IS NULL);
